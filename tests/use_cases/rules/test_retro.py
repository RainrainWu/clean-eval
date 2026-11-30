"""The retro's rules (use_cases/rules/retro.py): what a retro keeps of a PR's review conversation, and which of the
agent's rule proposals CI keeps, with the comments behind them quoted from the history."""

import pytest

from clean_eval.domain.errors import InvalidOutput
from clean_eval.domain.retro import RetroHistory
from clean_eval.domain.review import Secrets
from clean_eval.use_cases.rules.retro import (
    MAX_COMMENTS_PER_PR,
    conversation,
    retro_result,
)


class TestConversation:
    """A long conversation keeps its first comments, and says how many it left out."""

    def test_a_long_conversation_is_cut(
        self,
        long_review_threads,
    ):
        kept = conversation(long_review_threads)
        assert (len(kept.comments), kept.left_out) == (MAX_COMMENTS_PER_PR, 5)
        assert kept.comments[0].id == "conversation-0"


class TestRetroResult:
    """A proposal is kept when its rule fits its action and a comment it cites exists; each comment is quoted from the
    history, never from the agent, and what is dropped is said."""

    def test_backed_proposals_are_kept_and_the_rest_dropped(
        self,
        collected_history,
        retro_proposals,
        review_rules,
    ):
        result, outputs = retro_result(
            RetroHistory.model_validate(collected_history), retro_proposals, review_rules, Secrets()
        )
        assert [(proposal.action, proposal.rule) for proposal in result.proposals] == [
            ("change", "CA-01"),
            ("add", "Q-20"),
        ]
        assert result.dropped == [
            "PR #1 comment conversation-99: no such comment in the history",
            "change ZZ-01: no rule ZZ-01 to change",
            "add CA-01: rule CA-01 already exists",
        ]
        assert (result.prs, result.prs_with_human_comments, result.notes) == (2, 2, ["n"])
        assert outputs.root == {"rules-to-add": "1", "rules-to-change": "1"}

    def test_comments_are_quoted_from_the_history(
        self,
        collected_history,
        retro_proposals,
        review_rules,
    ):
        result, _ = retro_result(
            RetroHistory.model_validate(collected_history), retro_proposals, review_rules, Secrets()
        )
        cited = result.proposals[0].cases[0]
        assert (cited.author, cited.url, cited.path, cited.line, cited.note) == (
            "dev",
            "https://h/3",
            "src/a/x.py",
            1,
            "a test double",
        )
        assert cited.quote == "this is a test double, not a gateway: CA-01 shouldn't apply"

    def test_the_agents_words_are_redacted(
        self,
        collected_history,
        retro_proposals,
        review_rules,
    ):
        result, _ = retro_result(
            RetroHistory.model_validate(collected_history),
            retro_proposals,
            review_rules,
            Secrets(
                values=("test doubles",),
            ),
        )
        assert "test doubles" not in result.proposals[0].text

    def test_a_result_that_isnt_one_is_refused(
        self,
        collected_history,
        review_rules,
    ):
        with pytest.raises(InvalidOutput, match="result.json"):
            retro_result(RetroHistory.model_validate(collected_history), {"proposals": "all"}, review_rules, Secrets())
