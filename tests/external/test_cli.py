"""The command line (external/cli.py): its usage, in-process through click (`cli_runner`); and `python -I fathom
<command>` end to end, in a subprocess (`run_cli`), on throwaway repositories (`repo`, holding `history`)."""

import json
import os
from pathlib import Path

import pytest
from pytest_lazy_fixtures import (
    lf,
)

from fathom.external import cli
from fathom.settings import Settings

pytestmark = pytest.mark.e2e  # the command line's tests: most run `python -I fathom ...` in a subprocess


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


@pytest.mark.parametrize("history", [lf("app_with_readme_history")], indirect=True)
class TestReadme:
    """`readme` writes the heat map into the README's section and the diagram once, then leaves them alone while the
    ratings stay the same; an AGENTS.md keeps the summary a judgement gave it."""

    def test_a_summary_is_kept_by_a_run_without_a_judgement(
        self,
        repo,
        run_cli,
        tmp_path,
    ):
        data, judgement = str(tmp_path / "data.json"), tmp_path / "judgement.json"
        judgement.write_text(json.dumps({"summaries": {".": "An app."}}))
        assert run_cli("rate", "--out", str(tmp_path), cwd=repo.path).returncode == 0
        assert run_cli("readme", data, "--judgement", str(judgement), cwd=repo.path).returncode == 0
        agents = Path(
            repo.path,
            "AGENTS.md",
        )
        first = agents.read_text()
        assert first.startswith("<!-- fathom:agents:start -->\nAn app.\n\n| Module |")
        assert run_cli("readme", data, cwd=repo.path).returncode == 0
        assert agents.read_text() == first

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
        assert json.loads(status.read_text())["atlas_changed"]
        assert json.loads(status.read_text())["agents_changed"]
        assert json.loads((tmp_path / "folders.json").read_text()) == ["."]
        assert (
            "| Module | Risk | What drives it |"
            in Path(
                repo.path,
                "AGENTS.md",
            ).read_text()
        )
        text = Path(
            repo.path,
            "README.md",
        ).read_text()
        assert text.startswith("# App\n\n## Risk Heat Map\n\n<!-- fathom:start -->")
        assert "](docs/risk-heatmap.svg)" in text
        assert Path(
            repo.path,
            "docs",
            "risk-heatmap.svg",
        ).exists()
        again = run_cli("readme", data, "--status-json", str(status), cwd=repo.path)
        assert "unchanged" in again.stdout
        assert not json.loads(status.read_text())["readme_changed"]
        assert not json.loads(status.read_text())["atlas_changed"]
        assert not json.loads(status.read_text())["agents_changed"]
        assert Path(
            repo.path,
            "docs",
            "atlas",
            "README.md",
        ).exists()

    def test_an_empty_atlas_option_writes_no_atlas(
        self,
        repo,
        run_cli,
        tmp_path,
    ):
        assert run_cli("rate", "--out", str(tmp_path), cwd=repo.path).returncode == 0
        assert run_cli("readme", str(tmp_path / "data.json"), "--atlas", "", cwd=repo.path).returncode == 0
        assert not Path(
            repo.path,
            "docs",
            "atlas",
        ).exists()

    def test_agents_md_depth_off_writes_no_risk_map(
        self,
        repo,
        run_cli,
        tmp_path,
    ):
        assert run_cli("rate", "--out", str(tmp_path), cwd=repo.path).returncode == 0
        result = run_cli("readme", str(tmp_path / "data.json"), "--agents-md-depth", "off", cwd=repo.path)
        assert result.returncode == 0, result.stderr
        assert not Path(
            repo.path,
            "AGENTS.md",
        ).exists()

    def test_an_invalid_agents_md_depth_fails(
        self,
        repo,
        run_cli,
        tmp_path,
    ):
        assert run_cli("rate", "--out", str(tmp_path), cwd=repo.path).returncode == 0
        result = run_cli("readme", str(tmp_path / "data.json"), "--agents-md-depth", "deep", cwd=repo.path)
        assert result.returncode == 1
        assert "fathom: agents-md-depth takes a whole number or off" in result.stderr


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
