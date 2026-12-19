"""The command line (external/cli.py): in-process through click, and `python -I fathom` in a subprocess."""

import json
import os
from pathlib import Path

import pytest
from pytest_lazy_fixtures import (
    lf,
)

from fathom.external import cli
from fathom.settings import Settings

pytestmark = pytest.mark.e2e


class TestCommands:
    """The commands of the command line, as its usage lists them; and the variables `action` reads, every setting's."""

    def test_the_usage_lists_the_commands(
        self,
        cli_runner,
        cli_commands,
    ):
        usage = cli_runner.invoke(cli.fathom, ["--help"]).output
        listed = [line.split()[0] for line in usage.split("Commands:\n", 1)[1].splitlines() if line.strip()]
        assert listed == cli_commands
        assert cli_runner.invoke(cli.fathom, ["-h"]).output == usage

    def test_the_actions_help_lists_every_settings_variable(
        self,
        cli_runner,
    ):
        shown = cli_runner.invoke(cli.fathom, ["action", "--help"])
        assert shown.exit_code == 0
        listed = {line.split()[0] for line in shown.output.splitlines() if line.startswith("    ")}
        assert {Settings.variables(setting)[0] for setting in Settings.fields()} <= listed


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
            FATHOM_GUARD_READ_ROOTS=os.pathsep.join(sandbox.read_roots),
            FATHOM_GUARD_WRITE_ROOTS=os.pathsep.join(sandbox.write_roots),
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
        assert "fathom.external.agent_guard" in imported
        assert not imported & {"fathom.external.cli", "click"}


@pytest.mark.parametrize("history", [lf("billing_history")], indirect=True)
class TestRate:
    """`rate` rates the working tree or a past revision into data.json; `report` summarizes it."""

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
        assert "Policy: fathom default" in data["notes"]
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
        modules = json.loads((tmp_path / "data.json").read_text())["modules"]
        assert {m["name"]: (m["loc"], m["scores"]) for m in modules} == rated


@pytest.mark.parametrize("history", [lf("go_shop_history")], indirect=True)
class TestRateGo:
    """`rate` on a Go repository: packages, generated files, imports, test links and the coverage profile."""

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
    """`rate` on a Cargo workspace: test code, cross-crate `use` and cargo-llvm-cov's report."""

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
class TestRateARemote:
    """`rate --repo <git URL>` clones it into <out>/checkout and rates that; `publish --atlas` takes any folder."""

    def test_a_remote_is_cloned_rated_and_published_elsewhere(
        self,
        repo,
        run_cli,
        tmp_path,
    ):
        out, atlas = tmp_path / "out", tmp_path / "atlases" / "billing"
        rated = run_cli("rate", "--repo", "file://" + repo.path, "--out", str(out), cwd=str(tmp_path))
        assert rated.returncode == 0, rated.stderr
        data = json.loads((out / "data.json").read_text())
        assert "Cloned from file://%s into %s" % (repo.path, out / "checkout") in data["notes"]
        again = run_cli("rate", "--repo", "file://" + repo.path, "--out", str(out), cwd=str(tmp_path))
        assert again.returncode == 0, again.stderr
        published = run_cli(
            "publish", str(out / "data.json"), "--repo", str(out / "checkout"), "--atlas", str(atlas), cwd=repo.path
        )
        assert published.returncode == 0, published.stderr
        assert (atlas / "README.md").read_text().startswith("<!-- fathom:atlas")
        assert not (out / "checkout" / "docs" / "atlas").exists()


@pytest.mark.parametrize("history", [lf("app_with_readme_history")], indirect=True)
class TestPublish:
    """`publish` writes the atlas folder once, then leaves it while the ratings hold; nothing outside it changes."""

    def test_a_summary_is_kept_by_a_run_without_a_judgement(
        self,
        repo,
        run_cli,
        tmp_path,
    ):
        data, judgement = str(tmp_path / "data.json"), tmp_path / "judgement.json"
        judgement.write_text(json.dumps({"summaries": {".": "An app."}}))
        assert run_cli("rate", "--out", str(tmp_path), cwd=repo.path).returncode == 0
        assert run_cli("publish", data, "--judgement", str(judgement), cwd=repo.path).returncode == 0
        page = Path(
            repo.path,
            "docs",
            "atlas",
            "README.md",
        )
        first = page.read_text()
        assert "\n> An app.\n" in first
        assert run_cli("publish", data, cwd=repo.path).returncode == 0
        assert page.read_text() == first

    def test_the_atlas_is_written_once_then_left_alone(
        self,
        repo,
        run_cli,
        tmp_path,
    ):
        data, status = str(tmp_path / "data.json"), tmp_path / "status.json"
        assert run_cli("rate", "--out", str(tmp_path), cwd=repo.path).returncode == 0
        first = run_cli("publish", data, "--status-json", str(status), cwd=repo.path)
        assert first.returncode == 0, first.stderr
        written = json.loads(status.read_text())
        assert (written["changed"], written["removed"], written["modules"]) == (True, [], 1)
        assert json.loads((tmp_path / "folders.json").read_text()) == ["."]
        atlas = Path(
            repo.path,
            "docs",
            "atlas",
        )
        assert "](risk-heatmap.svg)" in (atlas / "README.md").read_text()
        assert (atlas / "risk-heatmap.svg").exists()
        again = run_cli("publish", data, "--status-json", str(status), cwd=repo.path)
        assert "unchanged" in again.stdout
        assert json.loads(status.read_text()) == {"changed": False, "written": [], "removed": [], "modules": 1}
        root = Path(
            repo.path,
        )
        assert ((root / "README.md").read_text(), (root / "AGENTS.md").read_text()) == ("# App\n", "# Rules\n")

    def test_an_empty_atlas_option_fails(
        self,
        repo,
        run_cli,
        tmp_path,
    ):
        assert run_cli("rate", "--out", str(tmp_path), cwd=repo.path).returncode == 0
        result = run_cli("publish", str(tmp_path / "data.json"), "--atlas", "", cwd=repo.path)
        assert result.returncode == 1
        assert "fathom: --atlas takes a folder" in result.stderr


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
