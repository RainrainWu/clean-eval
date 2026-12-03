"""Use cases of the retro: collect the PRs merged in a period with their review conversations, prepare the agent's
context, keep what the agent proposes that the history backs, and run the retro in CI."""

import datetime as dt
from collections.abc import (
    Mapping,
)
from typing import (
    Optional,
    Union,
)

from pydantic import ValidationError

from clean_eval.domain.errors import (
    HeatmapError,
    InvalidOutput,
    RemoteError,
    RunFailed,
)
from clean_eval.domain.policy import REPO_RULE_PACKS
from clean_eval.domain.retro import (
    CommentKind,
    Conversation,
    FetchFailure,
    MergedPR,
    Period,
    RetroContext,
    RetroHistory,
    RetroResult,
    Reviewers,
)
from clean_eval.domain.review import (
    AgentTask,
    RunFolders,
    Skill,
    StepOutputs,
)
from clean_eval.settings import (
    LOOKBACK_DAYS,
    Settings,
)
from clean_eval.use_cases.ci import (
    MAX_PATCH_CHARS,
    input_lines,
    report_run,
    run_agent,
)
from clean_eval.use_cases.interfaces import (
    Agent,
    Clock,
    CodeHost,
    Environment,
    FileSystem,
    Git,
    ReportPresenter,
    RunLog,
    Runner,
)
from clean_eval.use_cases.rules.retro import (
    conversation,
    in_period,
    retro_result,
)
from clean_eval.use_cases.rules.review import (
    combine_rule_packs,
    is_rule_pack,
    truncate,
)
from clean_eval.use_cases.store import (
    JUDGING_ERRORS,
    invalid,
    read_json,
    validated,
    write_json,
    write_run_output,
)

# Use case: collect the PRs merged in a period with their review conversations, through the Git and CodeHost
# interfaces. Each first-parent commit of the branch is one merged PR (merge or squash), whose number the code host
# reads from its subject. The most recent PRs are read first, up to MAX_COMMENTS comments in all; a fetch failure is
# recorded per PR.

MAX_COMMENTS = 3000  # comments read in all, most recent PRs first: beyond it, older PRs' conversations aren't read


def review_of(
    host: CodeHost,
    pr: int,
    reviewers: Optional[Reviewers] = None,
) -> Union[Conversation, FetchFailure]:
    """The Conversation of one PR's review, or a FetchFailure when it couldn't be fetched."""
    try:
        threads = host.review_threads(pr)
    except RemoteError as e:
        return FetchFailure(
            error=e.kind,
            message=str(e),
        )
    return conversation(threads, reviewers)


def merged_prs(
    git: Git,
    host: CodeHost,
    branch: str,
    period: Period,
) -> list[MergedPR]:
    """The PRs merged on `branch` in `period`, oldest first, each numbered as the code host reads its subject."""
    log = git.first_parent_log(branch, period.since.isoformat(), period.until.isoformat())
    units = [
        MergedPR(
            sha=sha,
            author=author,
            ts=ts,
            subject=subject,
            pr=host.merged_pr(subject),
        )
        for sha, parents, author, ts, subject in log
        if parents
    ]
    return in_period(sorted(units, key=lambda merged_pr: merged_pr.ts), period)


def read_conversations(
    host: CodeHost,
    prs: list[MergedPR],
    reviewers: Optional[Reviewers] = None,
) -> list[str]:
    """Give each numbered PR its review's Conversation, most recent first, until MAX_COMMENTS comments are read; notes
    on what was left out or couldn't be read."""
    read, skipped, failed, cut = 0, 0, [], 0
    for u in reversed(prs):
        if u.pr is None:
            continue
        if read >= MAX_COMMENTS:
            skipped += 1
            continue
        u.conversation = review_of(host, u.pr, reviewers)
        if isinstance(u.conversation, FetchFailure):
            failed.append(u.pr)
        else:
            read += len(u.conversation.comments)
            cut += u.conversation.left_out
    notes = (
        ["the reviews of PRs %s couldn't be read" % ", ".join("#%d" % pr for pr in sorted(failed))] if failed else []
    )
    if cut:
        notes.append("%d comments left out of PRs with more than the limit each" % cut)
    if skipped:
        notes.append(
            "the reviews of the %d oldest PRs weren't read: %d comments is the limit" % (skipped, MAX_COMMENTS)
        )
    return notes


def collect_history(
    git: Git,
    host: CodeHost,
    period: Period,
    branch: Optional[str] = None,
    reviewers: Optional[Reviewers] = None,
) -> RetroHistory:
    """The RetroHistory of the PRs merged in `period` on `branch` (default: the repository's default branch), each with
    its review's conversation. The code host must be signed in: the reviews are what a retro reads."""
    host.require_auth()
    branch = branch or git.default_branch()
    prs = merged_prs(git, host, branch, period)
    notes = read_conversations(host, prs, reviewers)
    return RetroHistory(
        since=period.since,
        until=period.until,
        branch=branch,
        prs=prs,
        notes=notes,
    )


# Use case: precompute everything the CI retro needs into the context folder `ctx`: the period's history with its review
# conversations, the rules in force (clean-eval's packs with the repository's own over them), and the diff of the files
# people commented on inline, per PR. Through the Git, FileSystem and CodeHost interfaces.

MAX_PATCHES = 60  # PRs whose commented files' diff the context holds, most recent first
RULES_FILE = "rules.md"  # in the context folder: the rules in force, as one text


def rule_packs_in(
    fs: FileSystem,
    folder: str,
) -> dict[str, str]:
    """{file name: text} of the rule packs in `folder` (<name>.md). Symlinks are skipped: one could point outside the
    checkout."""
    if fs.is_link(folder) or not fs.is_dir(folder):
        return {}
    names = [fs.name(path) for path in fs.glob(folder, "*.md")]
    return {
        name: fs.read_text(fs.join(folder, name))
        for name in names
        if is_rule_pack(name) and fs.is_file(fs.join(folder, name)) and not fs.is_link(fs.join(folder, name))
    }


def write_comment_patches(
    git: Git,
    fs: FileSystem,
    ctx: str,
    history: RetroHistory,
) -> int:
    """Write, for the most recent PRs people commented on inline (at most MAX_PATCHES), the diff of the files they
    commented on, into `ctx`/patches/pr-<number>.patch; how many were written."""
    written = 0
    for u in reversed(history.reviewed):
        comments = u.conversation.comments if isinstance(u.conversation, Conversation) else []
        paths = sorted({c.path for c in comments if c.kind == CommentKind.INLINE and c.path and not c.by_app})
        if not paths or u.pr is None or written >= MAX_PATCHES:
            continue
        patch, _ = truncate(git.commit_patch(u.sha, paths), MAX_PATCH_CHARS)
        fs.write_text(fs.join(ctx, "patches", "pr-%d.patch" % u.pr), patch)
        written += 1
    return written


def prepare_retro(
    git: Git,
    fs: FileSystem,
    host: CodeHost,
    ctx: str,
    workspace: str,
    period: Period,
    default_packs: Mapping[str, str],
    branch: Optional[str] = None,
    reviewers: Optional[Reviewers] = None,
) -> RetroContext:
    """Write the retro context of `period` into `ctx`: the history with its review conversations, the rules in force
    (clean-eval's packs `default_packs`, {file name: text}, with the workspace's own over them) and the commented
    files' diffs; its RetroContext."""
    history = collect_history(git, host, period, branch, reviewers)
    packs = rule_packs_in(fs, fs.join(workspace, REPO_RULE_PACKS))
    write_json(fs, fs.join(ctx, "retro-history.json"), history)
    fs.write_text(fs.join(ctx, RULES_FILE), combine_rule_packs(default_packs, packs))
    conversations = [u.conversation for u in history.reviewed if isinstance(u.conversation, Conversation)]
    context = RetroContext(
        since=period.since,
        until=period.until,
        branch=history.branch,
        prs=len(history.prs),
        prs_with_human_comments=len(conversations),
        human_comments=sum(c.human_comments for c in conversations),
        fetch_failed=[u.pr for u in history.prs if u.pr is not None and isinstance(u.conversation, FetchFailure)],
        patches=write_comment_patches(git, fs, ctx, history),
        repo_rule_packs=sorted(packs),
        notes=history.notes,
    )
    write_json(fs, fs.join(ctx, "context.json"), context)
    return context


def finalize_retro(
    fs: FileSystem,
    env: Environment,
    presenter: ReportPresenter,
    ctx: str,
    agent: str,
    out: str,
) -> tuple[RetroResult, StepOutputs]:
    """(the RetroResult CI trusts, its StepOutputs) from what the CI agent proposed in `agent`, judged against the
    history and the rules in the context `ctx`; its report, rendered in the retro's one layout, and result.json go to
    `out`, redacted. InvalidOutput when the agent's output can't be trusted."""
    secrets = env.secrets()
    try:
        history = validated(RetroHistory, fs, ctx, "retro-history.json")
        rules = fs.read_text(fs.join(ctx, RULES_FILE))
        result, outputs = retro_result(history, read_json(fs, fs.join(agent, "result.json")), rules, secrets)
    except JUDGING_ERRORS as e:
        raise invalid(e)
    report = fs.join(ctx, "report.md")
    fs.write_text(report, presenter.retro_report(result))
    write_run_output(fs, out, report, result, secrets)
    return result, outputs


# Use case: the retro's CI run (the action's retro skill): collect the history of a period, let the agent find the rule
# changes the review conversations call for, then keep what the history backs. Through the Git, FileSystem, Clock,
# Environment, CodeHost, Agent, ReportPresenter, Runner and RunLog interfaces.


def retro_task(
    period: Period,
) -> AgentTask:
    """What the agent is asked to do for the retro of `period`: find, in the review conversations, the rules to add or
    change and the comments that call for each, from the precomputed context."""
    return AgentTask(
        skill=Skill.RETRO,
        goal="Find the rule changes the reviews of the PRs merged from %s to %s call for."
        % (period.since, period.until),
        inputs=(
            "context.json",
            "retro-history.json",
            "%s (the rules in force)" % RULES_FILE,
            "patches/pr-<number>.patch (the files people commented on inline)",
        ),
        outputs=("result.json",),
    )


def retro_period(
    clock: Clock,
    settings: Settings,
) -> Period:
    """The period a retro's run reads: from the settings' `since` (default: LOOKBACK_DAYS ago) to their `until`
    (default: today). RunFailed when it ends before it starts."""
    today = dt.date.fromisoformat(clock.today())
    try:
        return Period(
            since=settings.retro.since or today - dt.timedelta(days=LOOKBACK_DAYS),
            until=settings.retro.until or today,
        )
    except ValidationError as error:
        raise RunFailed.from_validation(error, "the retro's period")


def report_retro(
    fs: FileSystem,
    env: Environment,
    presenter: ReportPresenter,
    runner: Runner,
    log: RunLog,
    folders: RunFolders,
    period: Period,
) -> None:
    """Finalize what the retro's agent proposed, keeping what the history backs, and report the result's step outputs
    and its report in the job summary to the runner. RunFailed on agent output that can't be trusted."""
    try:
        result, outputs = finalize_retro(fs, env, presenter, folders.context, folders.agent, folders.out)
    except InvalidOutput as error:
        raise RunFailed(
            "invalid agent output: %s" % error,
        )
    if result.dropped:
        log.warning("clean-eval dropped %d of the agent's citations or proposals: see the report" % len(result.dropped))
    if result.redactions:
        log.warning("clean-eval redacted %d secret-looking value(s) from agent output" % result.redactions)
    report_run(fs, runner, folders, "Retro %s → %s" % (period.since, period.until), outputs)


def run_retro_action(
    git: Git,
    fs: FileSystem,
    clock: Clock,
    env: Environment,
    host: CodeHost,
    agent: Agent,
    presenter: ReportPresenter,
    runner: Runner,
    log: RunLog,
    folders: RunFolders,
    settings: Settings,
    default_packs: Mapping[str, str],
) -> None:
    """The retro's CI run over the PRs merged in the settings' period (retro_period): collect their review
    conversations, with clean-eval's rule packs `default_packs`, let the agent propose the rule changes they call for,
    then report what the history backs (report_retro). RunFailed on a period that ends before it starts, when the code
    host isn't signed in, or on agent output that can't be trusted."""
    period = retro_period(clock, settings)
    log.step("Collect the reviews from %s to %s" % (period.since, period.until))
    try:
        host.require_auth()
    except HeatmapError as error:
        raise RunFailed(
            "the retro reads the PRs' reviews, so the code host must be signed in (github-token): %s" % error,
        )
    reviewers = Reviewers(
        ai=input_lines(settings.retro.ai_reviewers),
    )
    prepare_retro(git, fs, host, folders.context, folders.workspace, period, default_packs, reviewers=reviewers)
    agent.require()
    run_agent(agent, fs, env, log, folders, retro_task(period), [])
    report_retro(fs, env, presenter, runner, log, folders, period)
