"""The command line (external/cli.py): its composition root; the CI commands run in-process over real files, with the
code host mocked (`host` is what cli.github() hands out); and `python -I clean_eval <command>` end to end, in a
subprocess (`run_cli`), on throwaway repositories (`repo`, holding `history`)."""

import datetime as dt
import json
import os
from pathlib import Path

import pytest
from pytest_lazy_fixtures import (
    lf,
    lfc,
)

from clean_eval.domain.errors import (
    InvalidRequest,
)
from clean_eval.domain.retro import ReviewThreads
from clean_eval.domain.review import (
    HostReview,
    ReviewPosting,
)
from clean_eval.external import cli
from clean_eval.external.filesystem import FileSystemGateway
from clean_eval.use_cases.review import lines_on_diff
from clean_eval.use_cases.rules.review import (
    combine_rule_packs,
    duplicate_rule_ids,
    parse_rules,
    redact,
)

pytestmark = pytest.mark.e2e  # the command line's tests: most run `python -I clean_eval ...` in a subprocess


class TestPeriod:
    """The Period the composition root builds from --since and --until: through the end of the last day; the dates
    must be YYYY-MM-DD."""

    def test_a_period_runs_through_its_last_day(
        self,
    ):
        period = cli.period("2026-01-01", "2026-01-31")
        assert period.until_ts == dt.datetime(2026, 1, 31, 23, 59, 59, tzinfo=dt.timezone.utc).timestamp()

    def test_a_date_that_is_not_yyyy_mm_dd_is_an_invalid_request(
        self,
    ):
        with pytest.raises(InvalidRequest):
            cli.period("2026-01-01", "soon")


class TestSecrets:
    """The values to redact are the secret-looking variables of this process's environment."""

    @pytest.mark.parametrize("environ", [{"SOME_SECRET": "hunter2-hunter2"}], indirect=True)
    def test_the_secrets_come_from_this_process_environment(
        self,
        process_env,
    ):
        assert redact("pw hunter2-hunter2", cli.secrets())[0] == "pw [REDACTED]"


class TestDefaultRulePacks:
    """clean-eval's rule files, as the command line reads them from the pr-review skill's references/rules/: the policy,
    then files of rule rows, every rule ID once. Nothing else belongs there, since every file in it is read as rules."""

    def test_every_file_is_the_policy_or_a_file_of_rules(
        self,
    ):
        packs = cli.default_rule_packs()
        assert parse_rules(packs.pop("policy.md")).rules == []
        assert [name for name, text in packs.items() if not parse_rules(text).rules] == []
        assert duplicate_rule_ids(combine_rule_packs(packs, {})) == []


class TestFinalizeRetro:
    """`finalize --skill retro` keeps the proposals the history backs, renders the report and writes the step outputs;
    when the agent's output or the history can't be trusted, it exits 2 and writes no result."""

    @pytest.mark.parametrize("agent_files", [{"result.json": lf("retro_proposal")}], indirect=True)
    def test_a_backed_proposal_is_kept(
        self,
        finalize_retro_args,
        cli_runner,
        ci_folders,
    ):
        result = cli_runner.invoke(cli.clean_eval, finalize_retro_args)
        assert result.exit_code == 0, result.stderr
        kept = json.loads(
            Path(
                ci_folders.out,
                "result.json",
            ).read_text()
        )
        assert [proposal["rule"] for proposal in kept["proposals"]] == ["Q-20"]
        assert kept["proposals"][0]["cases"][0]["quote"] == "please log retries"
        assert (
            "#### Q-20 (minor, Low)"
            in Path(
                ci_folders.out,
                "report.md",
            ).read_text()
        )
        assert Path(
            ci_folders.gh_output,
        ).read_text().splitlines() == ["rules-to-add=1", "rules-to-change=0"]

    @pytest.mark.parametrize(
        ("agent_files", "context_files"),
        [
            ({"result.json": "not json"}, {}),
            ({"result.json": {}}, {"retro-history.json": "{broken"}),
        ],
        indirect=True,
        ids=["an agent result that isn't JSON", "a history that isn't one"],
    )
    def test_untrusted_output_fails_closed(
        self,
        finalize_retro_args,
        cli_runner,
        ci_folders,
    ):
        result = cli_runner.invoke(cli.clean_eval, finalize_retro_args)
        assert result.exit_code == 2
        assert "::error::clean-eval: invalid agent output" in result.stderr
        assert not Path(
            ci_folders.out,
            "result.json",
        ).exists()


class TestFinalizeReview:
    """`finalize --skill pr-review` derives the verdict and the step outputs from the agent's findings and the rules,
    and sanitizes the agent's report; an output that doesn't validate writes nothing."""

    @pytest.mark.parametrize(  # CA-01 at a lower severity than its rule's
        "agent_files",
        [
            {
                "result.json": {
                    "findings": [lfc(lambda blocker: {**blocker, "severity": "minor"}, lf("blocker_finding"))]
                },
                "report.md": lf("unsanitized_report"),
            }
        ],
        indirect=True,
    )
    def test_outputs_are_derived_and_the_report_sanitized(
        self,
        finalize_review_args,
        risk_report,
        cli_runner,
        ci_folders,
    ):
        assert cli_runner.invoke(cli.clean_eval, finalize_review_args).exit_code == 0
        assert Path(
            ci_folders.gh_output,
        ).read_text().splitlines() == [
            "verdict=request_changes",  # CA-01 is a blocker, whatever severity the agent gave it
            "max-tier=%s" % risk_report.max_tier,
            "max-score=%d" % risk_report.max_score,
            "effort=high",
            "blockers=1",
        ]
        report = Path(
            ci_folders.out,
            "report.md",
        ).read_text()
        assert "clean-eval:" not in report
        assert "ghp_" not in report
        assert (
            json.loads(
                Path(
                    ci_folders.out,
                    "result.json",
                ).read_text()
            )["redactions"]
            == 1
        )

    @pytest.mark.parametrize("agent_files", [{"result.json": "[]"}], indirect=True)
    def test_invalid_output_writes_nothing(
        self,
        finalize_review_args,
        cli_runner,
        ci_folders,
    ):
        assert cli_runner.invoke(cli.clean_eval, finalize_review_args).exit_code == 2
        assert not Path(
            ci_folders.out,
            "result.json",
        ).exists()
        assert not Path(
            ci_folders.gh_output,
        ).exists()


@pytest.mark.parametrize("agent_review", [{"findings": [lf("blocker_finding"), lf("unplaced_finding")]}], indirect=True)
class TestPost:
    """`post` puts the validated review up as one review of the PR's head commit, of which the code host takes as much
    as it accepts, and logs each attempt; it fails only when nothing went up."""

    @pytest.mark.parametrize("host", [{"post_review.return_value": lf("posted_after_a_refusal")}], indirect=True)
    def test_the_review_goes_up(
        self,
        host,
        post_args,
        risk_report,
        cli_runner,
    ):
        result = cli_runner.invoke(cli.clean_eval, post_args)
        assert result.exit_code == 0
        number, post = host.post_review.call_args.args
        assert (number, post.commit) == (1, risk_report.head)
        assert [comment.line for comment in post.comments] == [3]  # no diff in the context: every line is tried
        assert "clean-eval:pr-review tier=%s" % risk_report.max_tier in post.body
        assert "rules=CA-01,Q-02" in post.body
        assert "score=%d " % risk_report.max_score in post.body  # scores are integers 0-100
        assert "::warning::review post failed (event=COMMENT, inline comments=1): " in result.stderr
        assert "posted review on #1: event=COMMENT, inline comments=0" in result.stdout

    @pytest.mark.parametrize("host", [{"post_review.return_value": lf("refused_every_time")}], indirect=True)
    def test_a_review_that_never_went_up_fails(
        self,
        host,
        post_args,
        cli_runner,
    ):
        result = cli_runner.invoke(cli.clean_eval, post_args)
        assert result.exit_code == 1
        assert "(the token needs pull-requests: write)" in result.stderr
        host.post_review.assert_called_once()

    @pytest.mark.parametrize(
        "host",
        [
            {
                "post_review.return_value": ReviewPosting(
                    review=HostReview(),
                ),
            }
        ],
        indirect=True,
    )
    def test_a_review_whose_reply_is_unread_still_went_up(
        self,
        host,
        post_args,
        cli_runner,
    ):
        assert cli_runner.invoke(cli.clean_eval, post_args).exit_code == 0
        host.post_review.assert_called_once()


@pytest.mark.parametrize(
    "agent_review",
    [
        {
            "findings": [
                lfc(lambda blocker: {**blocker, "line": 40}, lf("blocker_finding")),
                lf("unplaced_finding"),
                lfc(lambda blocker: {**blocker, "line": 2, "summary": "on diff"}, lf("blocker_finding")),
            ]
        }
    ],
    indirect=True,
)
@pytest.mark.parametrize("context_files", [lf("prepared_diff")], indirect=True)
@pytest.mark.parametrize(
    "host",
    [
        {
            "post_review.return_value": ReviewPosting(
                review=HostReview(
                    id=5,
                    author="x[bot]",
                ),
            ),
        }
    ],
    indirect=True,
)
class TestPostOnTheDiff:
    """With the diff in the context, `post` attaches inline only the findings on lines of the diff, where a code host
    takes them; the review's body is the comment `finalize` rendered, which lists every finding."""

    def test_only_on_diff_comments_attached(
        self,
        host,
        post_args,
        cli_runner,
        ci_folders,
    ):
        assert lines_on_diff(FileSystemGateway(), ci_folders.ctx) == {"a.py": {1, 2, 3}}
        assert cli_runner.invoke(cli.clean_eval, post_args).exit_code == 0
        host.post_review.assert_called_once()
        post = host.post_review.call_args.args[1]
        assert [comment.line for comment in post.comments] == [2]
        assert post.body.startswith("## Review\n\n<!-- clean-eval:pr-review ")


class TestCommands:
    """The commands of the command line, as its usage lists them."""

    def test_the_usage_lists_the_commands(
        self,
        run_cli,
        tmp_path,
        cli_commands,
    ):
        usage = run_cli("--help", cwd=tmp_path).stdout
        listed = [line.split()[0] for line in usage.split("Commands:\n", 1)[1].splitlines() if line.strip()]
        assert listed == cli_commands
        assert run_cli("-h", cwd=tmp_path).stdout == usage


class TestGuardCommand:
    """`guard` runs without loading the command line."""

    @pytest.mark.parametrize(
        ("tool_call", "status"),
        [
            pytest.param({"tool_name": "Read", "tool_input": {"file_path": "a.py"}}, 0, id="a read in the workspace"),
            pytest.param({"tool_name": "Bash", "tool_input": {"command": "env"}}, 2, id="a shell"),
        ],
    )
    def test_it_decides_without_the_command_line(
        self,
        run_cli,
        sandbox,
        tool_call,
        status,
    ):
        environment = dict(
            os.environ,
            CE_GUARD_READ_ROOTS=os.pathsep.join(sandbox.read_roots),
            CE_GUARD_WRITE_ROOTS=os.pathsep.join(sandbox.write_roots),
        )
        hook_input = json.dumps(dict(tool_call, cwd=sandbox.ws))
        result = run_cli(
            "guard",
            cwd=sandbox.ws,
            interpreter_options=("-X", "importtime"),
            input=hook_input,
            env=environment,
        )
        assert result.returncode == status
        imported = {
            line.split("|")[-1].strip() for line in result.stderr.splitlines() if line.startswith("import time:")
        }
        assert "clean_eval.external.agent_guard" in imported
        assert not imported & {"clean_eval.external.cli", "click"}


@pytest.mark.parametrize("history", [lf("billing_history")], indirect=True)
class TestRate:
    """`rate` rates the working tree, or a past revision read from git objects, into data.json; `report` summarizes
    it."""

    def test_rate_and_report(
        self,
        repo,
        run_cli,
        tmp_path,
    ):
        rated = run_cli("rate", "--depth", "2", "--out", str(tmp_path), cwd=repo.path)
        assert rated.returncode == 0, rated.stderr
        data = json.loads((tmp_path / "data.json").read_text())
        assert sorted(module["name"] for module in data["modules"]) == ["src/billing", "src/users"]
        assert "Policy: clean-eval default" in data["notes"]
        report = run_cli("report", str(tmp_path / "data.json"), cwd=repo.path)
        assert "| `src/" in report.stdout

    def test_rate_a_past_revision(
        self,
        repo,
        shas,
        run_cli,
        tmp_path,
    ):
        rated = run_cli("rate", "--rev", shas[0], "--out", str(tmp_path), cwd=repo.path)
        assert rated.returncode == 0, rated.stderr
        assert json.loads((tmp_path / "data.json").read_text())["ref"] == shas[0]

    @pytest.mark.parametrize(
        ("revision", "rated"),
        [(None, lf("billing_ratings")), (0, lf("billing_first_ratings"))],
        ids=["the working tree", "the first commit"],
    )
    def test_the_ratings_are_as_they_were_before_languages(
        self,
        repo,
        shas,
        run_cli,
        tmp_path,
        revision,
        rated,
    ):
        arguments = () if revision is None else ("--rev", shas[revision])
        assert run_cli("rate", *arguments, "--out", str(tmp_path), cwd=repo.path).returncode == 0
        status = tmp_path / "status.json"
        run_cli("readme", str(tmp_path / "data.json"), "--status-json", str(status), cwd=repo.path)
        modules = json.loads((tmp_path / "data.json").read_text())["modules"]
        assert (
            {m["name"]: (m["loc"], m["scores"]) for m in modules},
            json.loads(status.read_text())["fingerprint"],
        ) == rated


@pytest.mark.parametrize("history", [lf("go_shop_history")], indirect=True)
class TestRateGo:
    """`rate` on a Go repository: its packages are modules, read without the generated files; an import is a
    dependency; tests link in either style; and Go's coverage profile is read."""

    def test_a_go_repository_is_rated(
        self,
        repo,
        run_cli,
        tmp_path,
    ):
        assert run_cli("rate", "--out", str(tmp_path), cwd=repo.path).returncode == 0
        modules = {m["name"]: m for m in json.loads((tmp_path / "data.json").read_text())["modules"]}
        api, store = modules["api"], modules["store"]
        assert (api["files"], store["files"]) == (1, 1)  # the generated files are left out
        assert (store["facts"]["fan_in"], api["facts"]["fan_out"]) == (1, 1)  # api imports store
        assert (api["tests"]["tested"], store["tests"]["tested"]) == (1, 1)  # an external test package; an internal one
        assert store["facts"]["effect_counts"] == {"db_write": 2, "fs_destructive": 1}
        assert (store["facts"]["swallow"], api["facts"]["broad"], api["facts"]["typed_share"]) == (1, 1, 0.0)

    def test_its_coverage_profile_is_read(
        self,
        repo,
        run_cli,
        tmp_path,
        go_shop_profile,
    ):
        Path(
            repo.path,
            "coverage.out",
        ).write_text(go_shop_profile)
        assert run_cli("rate", "--out", str(tmp_path), cwd=repo.path).returncode == 0
        modules = {m["name"]: m for m in json.loads((tmp_path / "data.json").read_text())["modules"]}
        assert (modules["store"]["facts"]["line_rate"], modules["api"]["facts"]["line_rate"]) == (0.75, 0.0)


@pytest.mark.parametrize("history", [lf("rust_workspace_history")], indirect=True)
class TestRateRust:
    """`rate` on a Cargo workspace: test code, inline or under tests/, is kept out of the size and linked to the
    functions it names; a `use` across crates is a dependency; and cargo-llvm-cov's report is read."""

    def test_a_cargo_workspace_is_rated(
        self,
        repo,
        run_cli,
        tmp_path,
    ):
        assert run_cli("rate", "--out", str(tmp_path), cwd=repo.path).returncode == 0
        (crates,) = json.loads((tmp_path / "data.json").read_text())["modules"]
        facts = crates["facts"]
        # lib, orders, pricing, util (16 lines less its 8 of tests) and main; tests/orders.rs is test code
        assert (crates["files"], crates["loc"]) == (5, 30)
        # place, through tests/orders.rs; round, through util's own test module
        assert (facts["graph_functions"], facts["linked_functions"], facts["linked_test_files"]) == (4, 2, 2)
        assert facts["effect_counts"] == {"fs_destructive": 1, "http_write": 1}
        assert (facts["broad"], facts["swallow"], facts["typed_share"]) == (1, 1, 1.0)

    def test_its_llvm_cov_report_is_read(
        self,
        repo,
        run_cli,
        tmp_path,
        llvm_cov_report,
    ):
        Path(
            repo.path,
            "coverage.xml",
        ).write_text(llvm_cov_report)
        assert run_cli("rate", "--out", str(tmp_path), cwd=repo.path).returncode == 0
        (crates,) = json.loads((tmp_path / "data.json").read_text())["modules"]
        assert crates["facts"]["line_rate"] is not None


@pytest.mark.parametrize("history", [lf("polyglot_history")], indirect=True)
class TestRateTwoLanguages:
    """`rate` on a repository with Python, Go and Rust rates all three."""

    def test_every_language_is_rated(
        self,
        repo,
        run_cli,
        tmp_path,
    ):
        assert run_cli("rate", "--out", str(tmp_path), cwd=repo.path).returncode == 0
        modules = {m["name"]: m for m in json.loads((tmp_path / "data.json").read_text())["modules"]}
        assert (modules["go"]["files"], modules["src"]["files"]) == (2, 3)  # Go's api and store; Python's package
        assert modules["go"]["tests"]["tested"] == 2
        assert modules["rust"]["files"] == 5


@pytest.mark.parametrize("history", [lf("billing_history")], indirect=True)
class TestAssess:
    """`assess` rates the base of a change and gives the risk of each path it changes."""

    def test_assess_a_change_from_its_base(
        self,
        repo,
        shas,
        run_cli,
    ):
        assessed = run_cli("assess", "--base", shas[0], "--head", shas[1], cwd=repo.path)
        assert assessed.returncode == 0, assessed.stderr
        risk = json.loads(assessed.stdout)
        assert risk["files"]["src/users/api.py"] == "src/users"
        assert risk["ignored"] == ["docs/x.md"]
        modules = {module["module"]: module for module in risk["modules"]}
        assert not modules["infra"]["rated"]
        assert modules["infra"]["band"] == "Moderate"
        assert risk["max_band"] in ("Moderate", "High", "Critical")

    def test_with_a_readme_a_base_that_publishes_no_heat_map_is_refused(
        self,
        repo,
        shas,
        run_cli,
    ):
        refused = run_cli("assess", "--base", shas[0], "--head", shas[1], "--readme", "README.md", cwd=repo.path)
        assert refused.returncode == 1
        assert "clean_eval: no risk heat map in README.md at %s" % shas[0][:8] in refused.stderr


@pytest.mark.parametrize("history", [lf("house_rules_history")], indirect=True)
class TestRulesCommand:
    """`rules` prints the rules a review of a change based at a revision applies: clean-eval's packs, the repository's
    own packs over them, and the rules its review.json selects, or those --include and --exclude select instead. Notes
    go to stderr; a name that is no rule ID or glob is refused."""

    def test_the_rules_at_a_revision(
        self,
        repo,
        shas,
        run_cli,
        tmp_path,
    ):
        printed = run_cli("rules", "--rev", shas[0], cwd=repo.path)
        assert printed.returncode == 0, printed.stderr
        assert ("| H-01 |" in printed.stdout, "| CA-01 |" in printed.stdout, "| Q-01 |" in printed.stdout) == (
            True,
            True,
            False,
        )
        out = tmp_path / "rules.md"
        chosen = run_cli(
            "rules", "--rev", shas[0], "--include", "Q-01", "--include", "ZZ-9?", "--out", str(out), cwd=repo.path
        )
        assert chosen.stdout == "1 rules from .clean-eval/rules@%s -> %s\n" % (shas[0][:8], out)
        assert "clean_eval: no rule matches ZZ-9?" in chosen.stderr
        assert "| Q-01 |" in out.read_text()

    def test_a_name_that_is_no_rule_or_glob_is_refused(
        self,
        repo,
        run_cli,
    ):
        refused = run_cli("rules", "--exclude", "CA-01;rm", cwd=repo.path)
        assert refused.returncode == 1
        assert "clean_eval: the rule selection: exclude[0]:" in refused.stderr


@pytest.mark.parametrize("history", [lf("app_with_readme_history")], indirect=True)
class TestReadme:
    """`readme` writes the heat map into the README's section and the diagram once, then leaves them alone while the
    ratings stay the same."""

    def test_readme_is_written_once_then_left_alone(
        self,
        repo,
        run_cli,
        tmp_path,
    ):
        data, status = str(tmp_path / "data.json"), tmp_path / "status.json"
        assert run_cli("rate", "--out", str(tmp_path), cwd=repo.path).returncode == 0
        first = run_cli("readme", data, "--status-json", str(status), cwd=repo.path)
        assert first.returncode == 0, first.stderr
        assert json.loads(status.read_text())["readme_changed"]
        text = Path(
            repo.path,
            "README.md",
        ).read_text()
        assert text.startswith("# App\n\n## Risk Heat Map\n\n<!-- risk-heat-map:start -->")
        assert "](docs/risk-heatmap.svg)" in text
        assert Path(
            repo.path,
            "docs",
            "risk-heatmap.svg",
        ).exists()
        again = run_cli("readme", data, "--status-json", str(status), cwd=repo.path)
        assert "unchanged" in again.stdout
        assert not json.loads(status.read_text())["readme_changed"]

    def test_a_review_guide_is_written_beside_it(
        self,
        repo,
        run_cli,
        tmp_path,
    ):
        data = str(tmp_path / "data.json")
        assert run_cli("rate", "--out", str(tmp_path), cwd=repo.path).returncode == 0
        first = run_cli("readme", data, "--review-guide", "docs/review.md", cwd=repo.path)
        assert first.returncode == 0, first.stderr
        assert "wrote the review guide in docs/review.md" in first.stdout
        guide = Path(
            repo.path,
            "docs",
            "review.md",
        ).read_text()
        assert guide.startswith("<!-- clean-eval:review-guide fingerprint=")
        assert "\n## Review Rules\n" in guide
        again = run_cli("readme", data, "--review-guide", "docs/review.md", cwd=repo.path)
        assert "unchanged: the review guide in docs/review.md" in again.stdout

    def test_a_review_guide_cant_be_the_readme(
        self,
        repo,
        run_cli,
        tmp_path,
    ):
        assert run_cli("rate", "--out", str(tmp_path), cwd=repo.path).returncode == 0
        refused = run_cli("readme", str(tmp_path / "data.json"), "--review-guide", "README.md", cwd=repo.path)
        assert refused.returncode != 0
        assert "can't be the README or the diagram" in refused.stderr
        assert "Traceback" not in refused.stderr


@pytest.mark.parametrize("history", [lf("v1_policy_history")], indirect=True)
class TestAnInvalidPolicy:
    """A repository's risk-model.json that doesn't validate is reported, with a non-zero status, not raised."""

    def test_invalid_policy_is_reported_not_raised(
        self,
        repo,
        run_cli,
        tmp_path,
    ):
        rated = run_cli("rate", "--out", str(tmp_path), cwd=repo.path)
        assert rated.returncode != 0
        assert "v1 model" in rated.stderr
        assert "Traceback" not in rated.stderr


class TestHistoryCommand:
    """The retro skill runs `uv run ... python -I <checkout>/clean_eval history ...` from the repository it evaluates;
    it collects the merged PRs with their review conversations through the code host."""

    @pytest.mark.parametrize("history", [lf("fixed_feature_history")], indirect=True)
    @pytest.mark.parametrize(
        "host",
        [
            {
                "merged_pr.side_effect": lambda subject: 1 if "#1" in subject else 2,
                "review_threads.return_value": ReviewThreads(),
            }
        ],
        indirect=True,
    )
    def test_the_history_is_collected(
        self,
        repo,
        host,
        cli_runner,
        tmp_path,
        monkeypatch,
    ):
        monkeypatch.chdir(repo.path)
        out = tmp_path / "h.json"
        result = cli_runner.invoke(
            cli.clean_eval, ["history", "--since", "2026-01-15", "--until", "2026-02-28", "--out", str(out)]
        )
        assert result.exit_code == 0, result.stderr
        assert "2 PRs, 0 with comments by people" in result.stderr
        assert [pr["pr"] for pr in json.loads(out.read_text())["prs"]] == [1, 2]
        host.require_auth.assert_called_once_with()

    @pytest.mark.parametrize("history", [lf("fixed_feature_history")], indirect=True)
    @pytest.mark.parametrize(
        "host",
        [
            {
                "merged_pr.side_effect": lambda subject: 1 if "#1" in subject else 2,
                "review_threads.return_value": ReviewThreads.model_validate(
                    {"comments": [{"author": "claude[bot]", "by_app": True, "body": "unbounded", "id": "inline-7"}]},
                ),
            }
        ],
        indirect=True,
    )
    def test_ai_reviewers_comments_are_read_marked(
        self,
        repo,
        host,
        cli_runner,
        tmp_path,
        monkeypatch,
    ):
        monkeypatch.chdir(repo.path)
        out = tmp_path / "h.json"
        args = ["history", "--since", "2026-01-15", "--until", "2026-02-28", "--ai-reviewer", "claude[bot]"]
        result = cli_runner.invoke(cli.clean_eval, [*args, "--out", str(out)])
        assert result.exit_code == 0, result.stderr
        assert "2 PRs, 0 with comments by people" in result.stderr
        comments = [c for pr in json.loads(out.read_text())["prs"] for c in pr["conversation"]["comments"]]
        assert [(c["author"], c["by_ai_reviewer"]) for c in comments] == [("claude[bot]", True)] * 2

    @pytest.mark.parametrize(
        ("args", "message"),
        [([], "Missing option '--since'"), (["--since", "last week"], "YYYY-MM-DD")],
        ids=["no period", "not a date"],
    )
    def test_usage_errors_are_reported_not_raised(
        self,
        repo,
        run_cli,
        args,
        message,
    ):
        res = run_cli("history", *args, cwd=repo.path)
        assert res.returncode != 0
        assert message in res.stderr
        assert "Traceback" not in res.stderr
