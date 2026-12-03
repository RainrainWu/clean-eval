"""The retro: the PRs merged in a period with the review conversation on each, and the rule changes the agent proposes
from what people said in those reviews, each backed by the comments behind it."""

import datetime as dt
from enum import StrEnum
from typing import (
    Optional,
    Self,
    Union,
)

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

from clean_eval.domain.errors import RemoteFailure
from clean_eval.domain.policy import (
    Band,
    Count,
    Severity,
    Sha,
)
from clean_eval.domain.review import RuleId

# A review conversation, as the code host keeps it: its comments, each with its place in the conversation.


class CommentKind(StrEnum):
    """Where a comment on a PR was made."""

    REVIEW = "review"  # a review's summary
    INLINE = "inline"  # an inline review comment, on a line of the diff
    CONVERSATION = "conversation"  # a comment on the PR's conversation


class HostComment(BaseModel):
    """A review, comment or inline review comment on a PR: its author, whether that is an app (an account no user can
    register, so no commenter can pass as one), and its text; and where it sits in the conversation, when the code host
    says: its id (unique within the PR), its kind, the id of the comment it replies to, the file and line of the diff it
    is on, a link to it, and the id of the review it belongs to. A retro marks the comments of another AI reviewer
    (`by_ai_reviewer`): they are context, not a person's words."""

    author: Optional[str] = None
    by_app: bool = False
    by_ai_reviewer: bool = False
    body: str = ""
    id: Optional[str] = None
    kind: Optional[CommentKind] = None
    in_reply_to: Optional[str] = None
    path: Optional[str] = None
    line: Optional[Count] = None
    url: Optional[str] = None
    review: Optional[str] = None


class ReviewThreads(BaseModel):
    """What was said on a PR: its URL, labels and size (lines added and removed), and its reviews and comments."""

    url: Optional[str] = None
    labels: list[str] = []
    size: Count = 0
    comments: list[HostComment] = []


class Reviewers(BaseModel):
    """Whose comments a retro reads besides people's: the logins whose clean-eval review markers count (none: any
    app's), and the logins of other AI reviewers (such as Claude Code Review), whose comments it reads as context."""

    model_config = ConfigDict(
        frozen=True,
    )

    clean_eval: tuple[str, ...] = ()
    ai: tuple[str, ...] = ()


# Merged-PR history: the period looked back over, and each PR merged in it with the conversation its review had: the
# people's comments, and clean-eval's own review (recognised by its marker from a trusted login) that they may answer.


class Period(BaseModel):
    """The PRs merged from `since` to `until` (inclusive days)."""

    since: dt.date
    until: dt.date

    @model_validator(mode="after")
    def check_in_order(
        self,
    ) -> Self:
        if self.since > self.until:
            raise ValueError(
                "since (%s) is after until (%s)" % (self.since, self.until),
            )
        return self

    @property
    def until_ts(
        self,
    ) -> float:
        """The end of `until` (23:59:59 UTC), unix time."""
        return dt.datetime.combine(self.until, dt.time(23, 59, 59), tzinfo=dt.timezone.utc).timestamp()


class Conversation(BaseModel):
    """What a retro reads of one PR's review: the comments of people and of clean-eval's own review, in the order the
    code host gives them, and how many more there were beyond what it keeps."""

    model_config = ConfigDict(
        extra="forbid",
    )  # so a fetch failure can never pass for a conversation

    url: Optional[str] = None
    comments: list[HostComment] = []
    left_out: Count = 0

    @property
    def human_comments(
        self,
    ) -> int:
        return sum(1 for comment in self.comments if not comment.by_app and not comment.by_ai_reviewer)


class FetchFailure(BaseModel):
    """A PR whose reviews couldn't be fetched: `not_found` (no such PR) or `error`."""

    model_config = ConfigDict(
        extra="forbid",
    )

    error: RemoteFailure
    message: str


class MergedPR(BaseModel):
    """One merged PR: the first-parent commit that merged it, its number, and its review's conversation."""

    sha: Sha
    author: str
    ts: int
    subject: str
    pr: Optional[int] = None
    conversation: Optional[Union[Conversation, FetchFailure]] = None


class RetroHistory(BaseModel):
    """retro-history.json: the PRs merged in a period on a branch, each with its review's conversation, and notes on
    what could not be read or was left out."""

    since: dt.date
    until: dt.date
    branch: str
    prs: list[MergedPR] = []
    notes: list[str] = []

    @property
    def reviewed(
        self,
    ) -> list[MergedPR]:
        """The PRs whose conversation holds at least one person's comment."""
        return [u for u in self.prs if isinstance(u.conversation, Conversation) and u.conversation.human_comments]


class RetroContext(BaseModel):
    """context.json of a retro: the period and its counts, the PRs whose reviews couldn't be read, the rule packs the
    repository keeps of its own (the rest are clean-eval's), and notes on what was left out."""

    since: dt.date
    until: dt.date
    branch: str
    prs: Count
    prs_with_human_comments: Count
    human_comments: Count
    fetch_failed: list[int] = []
    patches: Count = 0
    repo_rule_packs: list[str] = []
    notes: list[str] = []


# A retro's outcome: the rule changes the retro agent proposes (untrusted), and what CI keeps of them. A proposal is
# kept only when the comments it cites exist and the rule it names fits the action; the comments are then quoted from
# the history, never from the agent's text.

MAX_PROPOSALS = 30
MAX_CASES = 100  # per list: a proposal's cases, and the cases no proposal takes
MAX_TEXT = 2000


class CaseKind(StrEnum):
    """What a review comment shows about the rules."""

    GAP = "gap"  # a person raised a problem no rule covers, or clean-eval didn't flag one a rule covers
    DISAGREEMENT = "disagreement"  # a person disputed a finding, or reviewers read a rule differently


class ProposalAction(StrEnum):
    """What a proposal does to the rules."""

    ADD = "add"
    CHANGE = "change"


class AgentText(BaseModel):
    """What the agent writes: text cut to MAX_TEXT, and lists that keep only its objects, up to a limit."""

    @classmethod
    def capped(
        cls,
        value: object,
    ) -> str:
        return ("" if value is None else value if isinstance(value, str) else str(value))[:MAX_TEXT]

    @classmethod
    def objects(
        cls,
        value: object,
        limit: int,
    ) -> object:
        if not value:
            return []
        return [item for item in value if isinstance(item, dict)][:limit] if isinstance(value, list) else value


class AgentCase(AgentText):
    """A review comment the agent cites: its PR and id, what it shows (a gap or a disagreement), and why."""

    pr: int
    comment: str
    kind: CaseKind
    note: str = ""

    @field_validator("comment", "note", mode="before")
    @classmethod
    def as_text(
        cls,
        value: object,
    ) -> str:
        return cls.capped(value)


class AgentProposal(AgentText):
    """A rule change the agent proposes: add a rule (its ID, severity, minimum tier and text) or change one (its ID,
    and the severity, tier or text it should have), why, and the review comments that call for it. IDs and values are
    checked when CI keeps it, so one bad proposal doesn't void the others."""

    action: ProposalAction
    rule: str
    severity: Optional[str] = None
    min_tier: Optional[str] = None
    text: str = ""
    rationale: str = ""
    cases: list[AgentCase] = []

    @field_validator("rule", "text", "rationale", mode="before")
    @classmethod
    def as_text(
        cls,
        value: object,
    ) -> str:
        return cls.capped(value)

    @field_validator("severity", "min_tier", mode="before")
    @classmethod
    def as_text_or_none(
        cls,
        value: object,
    ) -> Optional[str]:
        return None if value is None else cls.capped(value)

    @field_validator("cases", mode="before")
    @classmethod
    def keep_objects_only(
        cls,
        cases: object,
    ) -> object:
        return cls.objects(cases, MAX_CASES)


class AgentRetroResult(AgentText):
    """The retro agent's result.json: its proposals, and the cases it found that back none."""

    proposals: list[AgentProposal] = []
    other_cases: list[AgentCase] = []

    @field_validator("proposals", mode="before")
    @classmethod
    def keep_proposal_objects(
        cls,
        proposals: object,
    ) -> object:
        return cls.objects(proposals, MAX_PROPOSALS)

    @field_validator("other_cases", mode="before")
    @classmethod
    def keep_case_objects(
        cls,
        cases: object,
    ) -> object:
        return cls.objects(cases, MAX_CASES)


class CitedComment(BaseModel):
    """A review comment a kept proposal or case cites, as the history holds it: its PR and id, author, link, file and
    line, and the start of its text; with what the agent says it shows."""

    pr: int
    comment: str
    kind: CaseKind
    note: str = ""
    author: Optional[str] = None
    url: Optional[str] = None
    path: Optional[str] = None
    line: Optional[Count] = None
    quote: str = ""


class RuleProposal(BaseModel):
    """A rule change CI keeps: a new rule with its severity and minimum tier, or a change of an existing one; backed by
    at least one review comment that exists."""

    action: ProposalAction
    rule: RuleId
    severity: Optional[Severity] = None
    min_tier: Optional[Band] = None
    text: str = ""
    rationale: str = ""
    cases: list[CitedComment] = Field(
        min_length=1,
    )

    @model_validator(mode="after")
    def check_a_new_rule_is_complete(
        self,
    ) -> Self:
        if self.action == ProposalAction.ADD and (self.severity is None or self.min_tier is None or not self.text):
            raise ValueError(
                "a new rule needs its severity, minimum tier and text",
            )
        return self


class RetroResult(BaseModel):
    """The retro CI trusts: counts from the collected history, the proposals kept with the comments they cite, the
    cases no proposal takes, and why anything the agent wrote was dropped."""

    since: dt.date
    until: dt.date
    prs: Count
    prs_with_human_comments: Count
    proposals: list[RuleProposal] = []
    other_cases: list[CitedComment] = []
    dropped: list[str] = []
    notes: list[str] = []
    redactions: Count = 0

    @property
    def rules_to_add(
        self,
    ) -> int:
        return sum(1 for proposal in self.proposals if proposal.action == ProposalAction.ADD)

    @property
    def rules_to_change(
        self,
    ) -> int:
        return sum(1 for proposal in self.proposals if proposal.action == ProposalAction.CHANGE)
