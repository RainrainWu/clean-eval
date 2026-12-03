"""The retro's rules (use_cases/rules/retro.py): what a retro keeps of a PR's review conversation, and which of the
agent's rule proposals CI keeps, with the comments behind them quoted from the history."""

import pytest

from clean_eval.domain.errors import InvalidOutput
from clean_eval.domain.retro import (
    RetroHistory,
    Reviewers,
)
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


class TestConversationWithAIReviewers:
    """The comments of the AI reviewers a repository names are kept and marked, and aren't people's; unnamed, they are
    left out like any other app's. A login that posted clean-eval's marker stays clean-eval's."""

    def test_unnamed_they_are_left_out(
        self,
        ai_review_threads,
    ):
        kept = conversation(ai_review_threads)
        assert [comment.id for comment in kept.comments] == [
            "review-1",
            "inline-2",
            "inline-3",
            "conversation-4",
            "inline-8",
        ]
        assert not any(comment.by_ai_reviewer for comment in kept.comments)

    def test_named_they_are_kept_and_marked(
        self,
        ai_review_threads,
    ):
        kept = conversation(
            ai_review_threads,
            Reviewers(
                ai=("claude[bot]",),
            ),
        )
        assert [comment.id for comment in kept.comments if comment.by_ai_reviewer] == ["inline-7"]
        assert len(kept.comments) == 6
        assert kept.human_comments == 3

    def test_clean_evals_marker_wins(
        self,
        ai_review_threads,
    ):
        kept = conversation(
            ai_review_threads,
            Reviewers(
                ai=("clean-eval[bot]",),
            ),
        )
        assert [comment.id for comment in kept.comments][:2] == ["review-1", "inline-2"]
        assert not any(comment.by_ai_reviewer for comment in kept.comments)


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

    def test_ai_reviewers_comments_are_context_not_evidence(
        self,
        ai_reviewed_history,
        ai_cited_proposals,
        review_rules,
    ):
        result, _ = retro_result(
            RetroHistory.model_validate(ai_reviewed_history), ai_cited_proposals, review_rules, Secrets()
        )
        assert [proposal.rule for proposal in result.proposals] == ["Q-22"]
        assert [case.author for case in result.proposals[0].cases] == ["claude[bot]", "dev"]
        assert result.dropped == ["add Q-21: it cites only AI reviewers' comments, which are context, not evidence"]
        assert result.prs_with_human_comments == 2
