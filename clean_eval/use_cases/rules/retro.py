"""The retro's rules: what a retro reads of a PR's review conversation (the people's comments and clean-eval's own
review), and which of the rule changes the agent proposes CI keeps, each with the comments behind it quoted from the
history."""

from collections.abc import Collection
from typing import Optional

from pydantic import ValidationError

from clean_eval.domain.errors import InvalidOutput
from clean_eval.domain.retro import (
    AgentCase,
    AgentProposal,
    AgentRetroResult,
    CitedComment,
    Conversation,
    HostComment,
    MergedPR,
    Period,
    ProposalAction,
    RetroHistory,
    RetroResult,
    Reviewers,
    ReviewThreads,
    RuleProposal,
)
from clean_eval.domain.review import (
    Secrets,
    StepOutputs,
)
from clean_eval.use_cases.rules.review import (
    REVIEW_MARKER,
    redact,
    rule_rows,
)

# A PR's review conversation, as a retro reads it: what people said, and clean-eval's own review, which they may answer.
# clean-eval's review is recognised by its marker, and only from a trusted login (any app, or the given logins), so a
# commenter can't pass for it. The comments of the AI reviewers a repository names are kept too, marked: people may
# answer them as well. Other apps and bots (dependency updaters, CI reporters) are left out.

MAX_COMMENTS_PER_PR = 200  # a conversation longer than this keeps its first comments, and says how many it left out
MAX_QUOTE = 300  # how much of a comment's text a cited comment quotes


def is_reviewer(
    comment: HostComment,
    reviewers: Reviewers,
) -> bool:
    """Whose clean-eval markers count: the given logins', else any app's (an app's account can't be registered by a
    user, so a commenter can't pass as one)."""
    if not comment.author:
        return False
    return comment.author in reviewers.clean_eval if reviewers.clean_eval else comment.by_app


def clean_eval_authors(
    threads: ReviewThreads,
    reviewers: Reviewers,
) -> set[str]:
    """The trusted logins that posted clean-eval's review marker on a PR: their comments are clean-eval's review."""
    return {
        comment.author
        for comment in threads.comments
        if comment.author and is_reviewer(comment, reviewers) and REVIEW_MARKER.search(comment.body)
    }


def read_comment(
    comment: HostComment,
    ours: Collection[str],
    reviewers: Reviewers,
) -> Optional[HostComment]:
    """The comment as a retro reads it, given clean-eval's logins on its PR (`ours`): a person's or clean-eval's as it
    is, an AI reviewer's marked, and None when it has no text or is another app's."""
    if not comment.body.strip() or not comment.author:
        return None
    if comment.author in ours:
        return comment
    if comment.author in reviewers.ai:
        return comment.model_copy(update={"by_ai_reviewer": True})
    return None if comment.by_app else comment


def conversation(
    threads: ReviewThreads,
    reviewers: Optional[Reviewers] = None,
) -> Conversation:
    """What a retro reads of a PR's review: the comments with text by people (not apps), by clean-eval's review and by
    the AI reviewers `reviewers` names, at most MAX_COMMENTS_PER_PR of them."""
    reviewers = reviewers or Reviewers()
    ours = clean_eval_authors(threads, reviewers)
    read = [read_comment(comment, ours, reviewers) for comment in threads.comments]
    kept = [comment for comment in read if comment is not None]
    return Conversation(
        url=threads.url,
        comments=kept[:MAX_COMMENTS_PER_PR],
        left_out=max(0, len(kept) - MAX_COMMENTS_PER_PR),
    )


def in_period(
    units: list[MergedPR],
    period: Period,
) -> list[MergedPR]:
    return [u for u in units if u.ts <= period.until_ts]


# Which of the agent's proposals CI keeps. A proposal names a rule and the review comments that call for it; it is kept
# when its rule fits its action (a rule to change exists, a rule to add has a new ID, a valid severity and tier, and a
# text) and at least one comment it cites exists in the history. Every comment is quoted from the history, so a quote can
# never be made up; the agent's own words (its notes, the rule text, the rationale) are redacted.


def comment_index(
    history: RetroHistory,
) -> dict[tuple[int, str], tuple[HostComment, MergedPR]]:
    """{(PR number, comment id): (the comment, its PR)} of every comment the history holds."""
    index = {}
    for u in history.prs:
        if u.pr is not None and isinstance(u.conversation, Conversation):
            for comment in u.conversation.comments:
                if comment.id:
                    index[(u.pr, comment.id)] = (comment, u)
    return index


def cited_comment(
    case: AgentCase,
    index: dict[tuple[int, str], tuple[HostComment, MergedPR]],
    secrets: Secrets,
) -> Optional[CitedComment]:
    """The comment `case` cites, quoted from the history; None when the history holds no such comment."""
    found = index.get((case.pr, case.comment))
    if found is None:
        return None
    comment = found[0]
    return CitedComment(
        pr=case.pr,
        comment=case.comment,
        kind=case.kind,
        note=redact(case.note, secrets)[0],
        author=comment.author,
        url=comment.url,
        path=comment.path,
        line=comment.line,
        quote=redact(comment.body[:MAX_QUOTE], secrets)[0],
    )


def cited_comments(
    cases: list[AgentCase],
    index: dict[tuple[int, str], tuple[HostComment, MergedPR]],
    secrets: Secrets,
    dropped: list[str],
) -> list[CitedComment]:
    """The comments `cases` cite that the history holds; each one it doesn't is noted in `dropped`."""
    kept = []
    for case in cases:
        cited = cited_comment(case, index, secrets)
        if cited is None:
            dropped.append("PR #%d comment %s: no such comment in the history" % (case.pr, case.comment))
        else:
            kept.append(cited)
    return kept


def kept_proposal(
    proposal: AgentProposal,
    rule_ids: set[str],
    index: dict[tuple[int, str], tuple[HostComment, MergedPR]],
    secrets: Secrets,
    dropped: list[str],
) -> Optional[RuleProposal]:
    """The RuleProposal CI keeps of `proposal`, given the IDs of the rules in force; None, with the reason noted in
    `dropped`, when its rule doesn't fit its action or none of the comments it cites exists."""
    what = "%s %s" % (proposal.action, proposal.rule)
    if proposal.action == ProposalAction.CHANGE and proposal.rule not in rule_ids:
        dropped.append("%s: no rule %s to change" % (what, proposal.rule))
        return None
    if proposal.action == ProposalAction.ADD and proposal.rule in rule_ids:
        dropped.append("%s: rule %s already exists" % (what, proposal.rule))
        return None
    cases = cited_comments(proposal.cases, index, secrets, dropped)
    if not cases:
        dropped.append("%s: none of the comments it cites is in the history" % what)
        return None
    if all(index[(case.pr, case.comment)][0].by_ai_reviewer for case in cases):
        dropped.append("%s: it cites only AI reviewers' comments, which are context, not evidence" % what)
        return None
    try:
        return RuleProposal(
            action=proposal.action,
            rule=proposal.rule,
            severity=proposal.severity or None,
            min_tier=proposal.min_tier or None,
            text=redact(proposal.text, secrets)[0],
            rationale=redact(proposal.rationale, secrets)[0],
            cases=cases,
        )
    except ValidationError as e:
        dropped.append("%s: %s" % (what, InvalidOutput.from_validation(e)))
        return None


def retro_result(
    history: RetroHistory,
    raw: object,
    rules: str,
    secrets: Secrets,
) -> tuple[RetroResult, StepOutputs]:
    """(the RetroResult CI trusts, its step outputs) from the agent's result.json `raw`, judged against the collected
    `history` and the `rules` in force (as one text). Counts come from the history, never from agent text.
    InvalidOutput when the result isn't one."""
    try:
        agent = AgentRetroResult.model_validate(raw)
    except ValidationError as e:
        raise InvalidOutput.from_validation(e, "result.json")
    index, rule_ids, dropped = comment_index(history), {rule.id for rule in rule_rows(rules)}, []
    proposals = [kept_proposal(proposal, rule_ids, index, secrets, dropped) for proposal in agent.proposals]
    result = RetroResult(
        since=history.since,
        until=history.until,
        prs=len(history.prs),
        prs_with_human_comments=len(history.reviewed),
        proposals=[proposal for proposal in proposals if proposal is not None],
        other_cases=cited_comments(agent.other_cases, index, secrets, dropped),
        dropped=dropped,
        notes=history.notes,
    )
    return result, StepOutputs(
        {"rules-to-add": str(result.rules_to_add), "rules-to-change": str(result.rules_to_change)},
    )
