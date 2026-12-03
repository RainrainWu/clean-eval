"""The retro's use cases (use_cases/retro.py), with their dependencies mocked: collecting the PRs merged in a period
with their review conversations, preparing the agent's context, keeping what the agent proposes that the history backs,
and the CI run."""

import json
from unittest.mock import call

import pytest
from pytest_lazy_fixtures import (
    lf,
    lfc,
)

from clean_eval.domain.errors import (
    HeatmapError,
    InvalidOutput,
    RemoteError,
    RemoteFailure,
    RunFailed,
)
from clean_eval.domain.retro import (
    Conversation,
    FetchFailure,
    Reviewers,
)
from clean_eval.use_cases.retro import (
    collect_history,
    finalize_retro,
    prepare_retro,
    review_of,
    run_retro_action,
)


@pytest.mark.parametrize("history", [lf("two_prs_history")], indirect=True)
class TestCollectHistory:
    """The history of a period: the PRs merged on the default branch, numbered by the code host, each with its review's
    conversation; a fetch that fails is recorded per PR, and noted."""

    @pytest.mark.parametrize("host", [{"review_threads.return_value": lf("review_threads")}], indirect=True)
    def test_every_pr_has_its_conversation(
        self,
        git,
        host,
        period,
    ):
        history = collect_history(git, host, period)
        assert (history.branch, [u.pr for u in history.prs], history.notes) == ("main", [1, 2], [])
        assert [u.pr for u in history.reviewed] == [1, 2]
        assert host.review_threads.call_args_list == [call(2), call(1)]  # the most recent first

    @pytest.mark.parametrize(
        "host",
        [
            {
                "review_threads.side_effect": RemoteError(
                    "HTTP 403: rate limit exceeded",
                )
            }
        ],
        indirect=True,
    )
    def test_a_failed_fetch_is_recorded_and_noted(
        self,
        git,
        host,
        period,
    ):
        history = collect_history(git, host, period)
        assert all(isinstance(u.conversation, FetchFailure) for u in history.prs)
        assert history.notes == ["the reviews of PRs #1, #2 couldn't be read"]

    @pytest.mark.parametrize(
        "host",
        [
            {
                "require_auth.side_effect": HeatmapError(
                    "not logged in",
                )
            }
        ],
        indirect=True,
    )
    def test_collecting_needs_the_code_hosts_auth(
        self,
        git,
        host,
        period,
    ):
        with pytest.raises(HeatmapError, match="not logged in"):
            collect_history(git, host, period)
        git.first_parent_log.assert_not_called()  # nothing is read before the auth is checked


class TestReviewOf:
    """One PR's conversation, from its review threads on the code host: people's comments and clean-eval's own review
    (an app's comments carrying its marker); other apps' and empty comments are left out. A failed fetch is recorded
    instead."""

    @pytest.mark.parametrize("host", [{"review_threads.return_value": lf("review_threads")}], indirect=True)
    def test_people_and_clean_eval_are_kept(
        self,
        host,
    ):
        read = review_of(host, 7)
        assert isinstance(read, Conversation)
        assert [comment.id for comment in read.comments] == ["review-1", "inline-2", "inline-3", "conversation-4"]
        assert (read.human_comments, read.left_out) == (2, 0)
        host.review_threads.assert_called_once_with(7)

    @pytest.mark.parametrize("host", [{"review_threads.return_value": lf("review_threads")}], indirect=True)
    def test_the_trusted_reviewers_can_be_named(
        self,
        host,
    ):
        read = review_of(
            host,
            7,
            Reviewers(
                clean_eval=("someone-else",),
            ),
        )  # then clean-eval[bot] is just another app
        assert isinstance(read, Conversation)
        assert [comment.id for comment in read.comments] == ["inline-3", "conversation-4"]

    @pytest.mark.parametrize(
        "host",
        [
            {
                "review_threads.side_effect": RemoteError(
                    "no PR 8",
                    RemoteFailure.NOT_FOUND,
                )
            }
        ],
        indirect=True,
    )
    def test_a_failed_fetch_is_recorded_with_its_kind(
        self,
        host,
    ):
        assert review_of(host, 8) == FetchFailure(
            error="not_found",
            message="no PR 8",
        )


@pytest.mark.parametrize("history", [lf("two_prs_history")], indirect=True)
@pytest.mark.parametrize("host", [{"review_threads.return_value": lf("review_threads")}], indirect=True)
class TestPrepareRetro:
    """The agent's context: the history, the rules in force (clean-eval's packs with the repository's own over them),
    the diff of the files people commented on inline, per PR, and the counts."""

    @pytest.mark.parametrize(
        "files", [{"/repo/.clean-eval/rules/quality.md": "| Q-09 | minor | Low | own |\n"}], indirect=True
    )
    def test_the_context_holds_the_history_rules_and_diffs(
        self,
        git,
        fs,
        memory_fs,
        host,
        period,
        rule_packs,
    ):
        context = prepare_retro(git, fs, host, "/ctx", "/repo", period, rule_packs)
        assert (context.prs, context.prs_with_human_comments, context.human_comments) == (2, 2, 4)
        assert (context.patches, context.repo_rule_packs, context.fetch_failed) == (2, ["quality.md"], [])
        rules = memory_fs.read_text("/ctx/rules.md")
        assert "CA-01" in rules
        assert "Q-09" in rules
        assert "Q-02" not in rules  # the repository's quality.md replaces clean-eval's
        assert "src/a/x.py" in memory_fs.read_text("/ctx/patches/pr-1.patch")
        assert json.loads(memory_fs.read_text("/ctx/retro-history.json"))["branch"] == "main"


@pytest.mark.parametrize(
    ("files", "report_presenter"),
    [
        (
            {
                "/ctx/retro-history.json": lfc(json.dumps, lf("collected_history")),
                "/ctx/rules.md": lf("review_rules"),
                "/agent/result.json": lfc(json.dumps, lf("retro_proposals")),
            },
            {"retro_report.return_value": "the report"},
        )
    ],
    indirect=True,
)
class TestFinalizeRetro:
    """CI keeps the proposals the history backs, quotes the comments from it, renders the report and writes the
    result."""

    def test_only_backed_proposals_are_kept(
        self,
        fs,
        memory_fs,
        env,
        report_presenter,
    ):
        result, outputs = finalize_retro(fs, env, report_presenter, "/ctx", "/agent", "/out")
        assert [(proposal.action, proposal.rule) for proposal in result.proposals] == [
            ("change", "CA-01"),
            ("add", "Q-20"),
        ]
        assert [case.comment for case in result.proposals[1].cases] == ["conversation-4"]
        assert result.proposals[0].cases[0].quote.startswith("this is a test double")
        assert [(case.pr, case.comment) for case in result.other_cases] == [(2, "inline-3")]
        assert len(result.dropped) == 3
        assert outputs.root == {"rules-to-add": "1", "rules-to-change": "1"}
        assert memory_fs.read_text("/out/report.md") == "the report\n"
        assert json.loads(memory_fs.read_text("/out/result.json"))["prs_with_human_comments"] == 2
        report_presenter.retro_report.assert_called_once_with(result)


@pytest.mark.parametrize(
    "files",
    [
        {
            "/ctx/retro-history.json": lfc(json.dumps, lf("collected_history")),
            "/ctx/rules.md": "",
            "/agent/result.json": "[1]",
        }
    ],
    indirect=True,
)
class TestFinalizeRetroRefusesAnInvalidResult:
    """An agent result that isn't one is refused."""

    def test_it_is_refused(
        self,
        fs,
        env,
        report_presenter,
    ):
        with pytest.raises(InvalidOutput, match="result.json"):
            finalize_retro(fs, env, report_presenter, "/ctx", "/agent", "/out")


class TestRunRetroAction:
    """The retro's CI run refuses what it can't run on before it reads the reviews or runs the agent. (The settings
    refuse a date that isn't one: tests/test_settings.py.)"""

    @pytest.mark.parametrize("environ", [{"CE_SINCE": "2026-02-01", "CE_UNTIL": "2026-01-01"}], indirect=True)
    def test_a_period_that_ends_before_it_starts_is_refused(
        self,
        git,
        fs,
        clock,
        env,
        host,
        agent,
        report_presenter,
        runner,
        run_log,
        settings,
        run_folders,
    ):
        with pytest.raises(RunFailed, match=r"the retro's period: since \(2026-02-01\) is after until"):
            run_retro_action(
                git, fs, clock, env, host, agent, report_presenter, runner, run_log, run_folders, settings, {}
            )
        host.require_auth.assert_not_called()

    @pytest.mark.parametrize(
        "host",
        [
            {
                "require_auth.side_effect": HeatmapError(
                    "not logged in",
                )
            }
        ],
        indirect=True,
    )
    def test_a_code_host_that_isnt_signed_in_is_refused(
        self,
        git,
        fs,
        clock,
        env,
        host,
        agent,
        report_presenter,
        runner,
        run_log,
        settings,
        run_folders,
    ):
        with pytest.raises(RunFailed, match="must be signed in"):
            run_retro_action(
                git, fs, clock, env, host, agent, report_presenter, runner, run_log, run_folders, settings, {}
            )
        agent.run.assert_not_called()

    @pytest.mark.parametrize("history", [lf("two_prs_history")], indirect=True)
    @pytest.mark.parametrize("host", [{"review_threads.return_value": lf("ai_review_threads")}], indirect=True)
    @pytest.mark.parametrize(
        "environ",
        [{"CE_SINCE": "2026-01-15", "CE_UNTIL": "2026-02-28", "CE_AI_REVIEWERS": "claude[bot]\n"}],
        indirect=True,
    )
    def test_the_settings_ai_reviewers_are_read(
        self,
        git,
        fs,
        memory_fs,
        clock,
        env,
        host,
        agent,
        report_presenter,
        runner,
        run_log,
        settings,
        run_folders,
    ):
        with pytest.raises(RunFailed):  # the mocked agent writes no result
            run_retro_action(
                git, fs, clock, env, host, agent, report_presenter, runner, run_log, run_folders, settings, {}
            )
        history = json.loads(memory_fs.read_text("/out/context/retro-history.json"))
        marked = [c["id"] for u in history["prs"] for c in u["conversation"]["comments"] if c["by_ai_reviewer"]]
        assert marked == ["inline-7", "inline-7"]
