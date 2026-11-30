"""The retro's models (domain/retro.py): comments, periods, merged PRs and their review conversations, the agent's
proposals and the result CI keeps of them."""

import datetime as dt

import pytest
from pydantic import ValidationError
from pytest_lazy_fixtures import (
    lf,
    lfc,
)

from clean_eval.domain.retro import (
    AgentRetroResult,
    Conversation,
    FetchFailure,
    HostComment,
    MergedPR,
    Period,
    RetroResult,
    RuleProposal,
)


class TestHostComment:
    """A comment as stored before it had its place in the conversation (author, app, text) still loads, with none."""

    def test_a_comment_without_structure_loads(
        self,
    ):
        comment = HostComment.model_validate({"author": "dev", "by_app": False, "body": "x"})
        assert (comment.id, comment.kind, comment.in_reply_to, comment.path, comment.line) == (None,) * 5


class TestPeriod:
    """The PRs merged from `since` to `until` (inclusive days)."""

    def test_a_period_ends_with_its_last_day(
        self,
        period,
    ):
        assert (
            Period.model_validate(period).until_ts
            == dt.datetime(2026, 1, 31, 23, 59, 59, tzinfo=dt.timezone.utc).timestamp()
        )

    @pytest.mark.parametrize(
        "period",
        [
            {"since": "2026-02-01", "until": "2026-01-01"},
            {"since": "last week", "until": "2026-01-01"},
            {"since": "2026-01-01", "until": "2026-02-30"},
        ],
        indirect=True,
        ids=["ends before it starts", "not a date", "no such day"],
    )
    def test_an_invalid_period_is_refused(
        self,
        period,
    ):
        with pytest.raises(ValidationError):
            Period.model_validate(period)


class TestMergedPR:
    """One merged PR: a review that couldn't be fetched never passes for a conversation, and a conversation counts the
    comments people made."""

    @pytest.mark.parametrize(
        ("merged_pr", "kind"),
        [
            ({"conversation": {"error": "not_found", "message": "gone"}}, FetchFailure),
            ({"conversation": {"comments": [{"author": "dev", "body": "x"}]}}, Conversation),
        ],
        indirect=["merged_pr"],
        ids=["a fetch failure", "a conversation"],
    )
    def test_a_fetch_failure_never_passes_for_a_conversation(
        self,
        merged_pr,
        kind,
    ):
        assert isinstance(MergedPR.model_validate(merged_pr).conversation, kind)

    def test_a_conversation_counts_the_comments_people_made(
        self,
    ):
        conversation = Conversation.model_validate(
            {"comments": [{"author": "dev", "body": "x"}, {"author": "clean-eval[bot]", "by_app": True, "body": "y"}]}
        )
        assert conversation.human_comments == 1


class TestAgentRetroResult:
    """The retro agent's result.json: its proposals and other cases, objects only, at most 30 proposals and 100 cases
    each, and their text cut to size; whatever else it writes is ignored."""

    def test_proposals_and_cases_are_kept_to_size(
        self,
    ):
        case = {"pr": 7, "comment": "inline-8", "kind": "gap", "note": "n" * 3000}
        result = AgentRetroResult.model_validate(
            {
                "proposals": [{"action": "add", "rule": 1, "text": None, "cases": [case, "junk"] * 60}, "junk"]
                + [{"action": "change", "rule": "Q-01"}] * 40,
                "other_cases": [case] * 120,
                "rules_to_add": 99,
            }
        )
        first = result.proposals[0]
        assert (len(result.proposals), len(result.other_cases), len(first.cases)) == (30, 100, 60)
        assert (first.rule, first.text, len(first.cases[0].note)) == ("1", "", 2000)

    def test_a_case_of_an_unknown_kind_is_refused(
        self,
    ):
        with pytest.raises(ValidationError):
            AgentRetroResult.model_validate({"other_cases": [{"pr": 7, "comment": "c", "kind": "hunch"}]})


class TestRuleProposal:
    """A rule change CI keeps: a rule ID, at least one comment behind it, and for a new rule its severity, minimum tier
    and text."""

    def test_a_complete_proposal_is_kept(
        self,
        rule_proposal,
    ):
        assert RuleProposal.model_validate(rule_proposal).min_tier == "Moderate"

    @pytest.mark.parametrize(
        "rule_proposal",
        [{"cases": []}, {"rule": "quality"}, {"severity": None}, {"min_tier": "Huge"}, {"text": ""}],
        indirect=True,
        ids=["no comment behind it", "not a rule ID", "a new rule without severity", "no such tier", "no text"],
    )
    def test_an_incomplete_proposal_is_refused(
        self,
        rule_proposal,
    ):
        with pytest.raises(ValidationError):
            RuleProposal.model_validate(rule_proposal)

    @pytest.mark.parametrize("rule_proposal", [{"action": "change", "severity": None, "text": ""}], indirect=True)
    def test_a_change_may_name_only_what_changes(
        self,
        rule_proposal,
    ):
        assert RuleProposal.model_validate(rule_proposal).severity is None


class TestRetroResult:
    """The retro CI trusts: how many rules it proposes to add and to change is counted from the proposals it kept."""

    @pytest.mark.parametrize(
        "retro_result",
        [
            {
                "proposals": [
                    lf("rule_proposal"),
                    lfc(lambda proposal: {**proposal, "action": "change", "rule": "Q-01"}, lf("rule_proposal")),
                    lfc(lambda proposal: {**proposal, "rule": "Q-21"}, lf("rule_proposal")),
                ]
            }
        ],
        indirect=True,
    )
    def test_the_rules_to_add_and_to_change_are_counted(
        self,
        retro_result,
    ):
        result = RetroResult.model_validate(retro_result)
        assert (result.rules_to_add, result.rules_to_change) == (2, 1)
