"""End-to-end tests of the GitHub Action's command, `fathom action`, with a fake `claude`."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from pytest_lazy_fixtures import (
    lf,
)

from tests.action import GH_TOKEN
from tests.helpers import ROOT

pytestmark = pytest.mark.e2e


class TestInputsAndCheckout:
    """The action refuses bad inputs and a shallow checkout before it runs anything."""

    @pytest.mark.parametrize(
        ("action_run", "error"),
        [
            (
                {"max_turns": "1; rm -rf /"},
                "invalid settings: agent.FATHOM_MAX_TURNS: Input should be a valid integer",
            ),
            (
                {"use_claude": "maybe"},
                "invalid settings: heatmap.FATHOM_USE_CLAUDE: Input should be a valid boolean",
            ),
            (
                {"depth": "0"},
                "invalid settings: heatmap.FATHOM_DEPTH: Input should be greater than or equal to 1",
            ),
        ],
        indirect=["action_run"],
        ids=["max-turns", "use-claude", "depth"],
    )
    def test_a_bad_input_is_refused_before_anything_runs(
        self,
        action_run,
        error,
        action,
        fake_bin,
    ):
        assert action_run.returncode != 0
        assert error in action_run.stderr
        assert fake_bin.claude_invocation() is None
        assert not action.out.exists()

    def test_a_shallow_clone_is_refused(
        self,
        action,
        shallow_clone,
    ):
        result = action.run(shallow_clone)
        assert result.returncode != 0
        assert "shallow clone" in result.stderr


class TestRiskHeatMap:
    """The atlas without the agent: its folder holds the heat map and the pages, changed only when the map changes."""

    @pytest.mark.parametrize("workspace", [lf("two_modules_workspace")], indirect=True)
    def test_the_atlas_changes_only_on_a_real_change(
        self,
        action_run,
        action,
        workspace,
        fake_bin,
    ):
        assert action_run.returncode == 0, action_run.stderr
        assert action.outputs()["changed"] == "true"
        atlas = Path(
            workspace.path,
            "docs",
            "atlas",
        )
        assert "](risk-heatmap.svg)" in (atlas / "README.md").read_text()
        assert (atlas / "risk-heatmap.svg").exists()
        assert (atlas / "src.md").read_text().startswith("<!-- fathom:card -->")
        assert "`src" in action.summary.read_text()
        assert set(action.outputs()) == {"output-dir", "result", "changed"}
        assert (
            json.loads(
                Path(
                    action.outputs()["result"],
                ).read_text()
            )["repo"]
            == Path(
                workspace.path,
            ).name
        )
        workspace.commit("docs: heat map")
        action.run()
        assert action.outputs()["changed"] == "false"
        assert fake_bin.claude_invocation() is None


@pytest.mark.parametrize("workspace", [lf("two_modules_workspace")], indirect=True)
class TestOnlyTheAtlasFolder:
    """The action writes nothing outside its atlas folder: the repository's own README and AGENTS.md stay as they are."""

    def test_nothing_outside_the_atlas_changes(
        self,
        action_run,
        workspace,
    ):
        assert action_run.returncode == 0, action_run.stderr
        status = subprocess.run(
            ["git", "status", "--porcelain", "--untracked-files=all"],
            cwd=workspace.path,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.splitlines()
        assert status
        assert all(line[3:].startswith("docs/atlas/") for line in status), status


@pytest.mark.parametrize("action_run", [{"include": "\n src/billing/*\n"}], indirect=True)
@pytest.mark.parametrize("workspace", [lf("two_modules_workspace")], indirect=True)
class TestRiskHeatMapInclude:
    """The atlas with include: only the paths its globs name (one per line) are rated, and the notes say so."""

    def test_only_the_included_paths_are_rated(
        self,
        action_run,
        action,
    ):
        assert action_run.returncode == 0, action_run.stderr
        result = json.loads(
            Path(
                action.outputs()["result"],
            ).read_text()
        )
        assert result["loc_total"] == 10
        assert any(note.startswith("Scope: only src/billing/* are rated") for note in result["notes"])
        assert any("include from the action's input" in note for note in result["notes"])


@pytest.mark.parametrize("workspace", [lf("two_modules_workspace")], indirect=True)
class TestRiskHeatMapExclude:
    """The atlas with exclude: the paths its globs name are left out, and the notes say so."""

    @pytest.mark.parametrize("action_run", [{"exclude": "src/users/*\n"}], indirect=True)
    def test_the_excluded_paths_are_not_rated(
        self,
        action_run,
        action,
    ):
        assert action_run.returncode == 0, action_run.stderr
        result = json.loads(
            Path(
                action.outputs()["result"],
            ).read_text()
        )
        assert result["loc_total"] == 10
        assert any("exclude from the action's input" in note for note in result["notes"])


@pytest.mark.parametrize("workspace", [lf("shared_risk_model_workspace")], indirect=True)
class TestRiskHeatMapRiskModel:
    """The atlas with risk-model: the named file is the policy, with the action's exclude added to it."""

    @pytest.mark.parametrize(
        ("action_run", "loc_total"),
        [
            ({"risk_model": "ci/risk-model.json"}, 20),
            ({"risk_model": "ci/risk-model.json", "exclude": "src/billing/*"}, 10),
            ({}, 30),
        ],
        indirect=["action_run"],
        ids=["the named file", "with exclude added", "the checkout's default"],
    )
    def test_the_named_risk_model_is_read(
        self,
        action_run,
        action,
        loc_total,
    ):
        assert action_run.returncode == 0, action_run.stderr
        result = json.loads(
            Path(
                action.outputs()["result"],
            ).read_text()
        )
        assert result["loc_total"] == loc_total

    @pytest.mark.parametrize("action_run", [{"risk_model": "ci/nope.json"}], indirect=True)
    def test_a_missing_risk_model_fails_the_run(
        self,
        action_run,
    ):
        assert action_run.returncode != 0


@pytest.mark.parametrize("workspace", [lf("covered_workspace")], indirect=True)
class TestRiskHeatMapCoverage:
    """The atlas with coverage-report: the report is read and mapped, and a missing one fails the run."""

    @pytest.mark.parametrize("action_run", [{"coverage_report": "reports/coverage.xml"}], indirect=True)
    def test_the_named_report_is_read(
        self,
        action_run,
        action,
    ):
        assert action_run.returncode == 0, action_run.stderr
        result = json.loads(
            Path(
                action.outputs()["result"],
            ).read_text()
        )
        assert any("reports/coverage.xml, which covers 1 of the 2 rated files" in note for note in result["notes"])

    @pytest.mark.parametrize("action_run", [{"coverage_report": "nope.xml"}], indirect=True)
    def test_a_missing_report_fails_the_run(
        self,
        action_run,
    ):
        assert action_run.returncode != 0
        assert "coverage report nope.xml: not a file of the working tree" in action_run.stderr


@pytest.mark.parametrize("action_run", [{"use_claude": "true"}], indirect=True)
class TestRiskHeatMapWithClaude:
    """The atlas with use-claude: the sandboxed agent's levels are validated and redacted, or the static ones stand."""

    @pytest.mark.parametrize("workspace", [lf("billing_and_users_workspace")], indirect=True)
    @pytest.mark.parametrize("claude_plan", [lf("levels_plan")], indirect=True)
    def test_the_agents_levels_are_applied(
        self,
        action_run,
        action,
        fake_bin,
    ):
        assert action_run.returncode == 0, action_run.stderr
        invocation = fake_bin.claude_invocation()
        for flag in ("--restricted", "--strict-mcp-config", "--settings"):
            assert flag in invocation["argv"]
        assert "GH_TOKEN" not in invocation["env"]
        final = json.loads(
            Path(
                action.outputs()["result"],
            ).read_text()
        )
        src = [module for module in final["modules"] if module["name"] == "src"][0]
        assert final["judged_modules"] == 1
        assert src["scores"]["biz"] >= 75  # level 0 -> Critical band
        assert src["scores"]["unverified"] == src["baseline"]["unverified"]  # the out-of-range level is ignored
        assert GH_TOKEN not in json.dumps(final)
        assert "[REDACTED]" in src["evidence"]["biz"][0]
        assert action.outputs()["changed"] == "true"

    @pytest.mark.parametrize("workspace", [lf("billing_and_users_workspace")], indirect=True)
    @pytest.mark.parametrize("claude_plan", [lf("levels_plan")], indirect=True)
    def test_the_agent_is_given_the_folders_and_only_its_plain_summaries_are_kept(
        self,
        action_run,
        action,
        workspace,
        fake_bin,
    ):
        assert action_run.returncode == 0, action_run.stderr
        assert "heatmap/folders.json" in " ".join(fake_bin.claude_invocation()["argv"])
        folders = json.loads((action.out / "context" / "heatmap" / "folders.json").read_text())
        assert "." in folders
        atlas = Path(
            workspace.path,
            "docs",
            "atlas",
        )
        assert "\n> Bills customers and keeps their accounts.\n\n![Risk heat map" in (atlas / "README.md").read_text()
        assert not any("obey" in page.read_text() for page in atlas.rglob("*.md"))

    @pytest.mark.parametrize("workspace", [lf("billing_and_users_workspace")], indirect=True)
    @pytest.mark.parametrize("claude_plan", [lf("levels_plan")], indirect=True)
    def test_the_agent_runs_sandboxed(
        self,
        action_run,
        workspace,
        fake_bin,
    ):
        invocation = fake_bin.claude_invocation()
        for flag in ("--restricted", "--strict-mcp-config", "--settings", "--add-dir"):
            assert flag in invocation["argv"]
        assert "Bash" not in " ".join(invocation["argv"][invocation["argv"].index("--allowedTools") :])
        assert "GH_TOKEN" not in invocation["env"]
        assert "SOME_RUNNER_TOKEN" not in invocation["env"]
        assert "ANTHROPIC_API_KEY" in invocation["env"]
        assert "FATHOM_GUARD_WRITE_ROOTS" in invocation["env"]
        assert invocation["stdin"] == ""
        assert os.path.realpath(invocation["cwd"]) == os.path.realpath(workspace.path)

    @pytest.mark.parametrize("workspace", [lf("billing_and_users_workspace")], indirect=True)
    @pytest.mark.parametrize("claude_plan", [lf("levels_plan")], indirect=True)
    def test_its_guard_hook_allows_the_checkout_denies_the_rest_and_denies_when_it_fails(
        self,
        action_run,
        action,
        workspace,
        crashing_package,
    ):
        settings = json.loads((action.out / "context" / "claude-settings.json").read_text())
        hook = settings["hooks"]["PreToolUse"][0]["hooks"][0]["command"]
        inside = os.path.join(workspace.path, "src", "billing", "a.py")
        assert hook.endswith(" guard || exit 2"), hook
        assert action.run_hook(hook, "Read", file_path=inside).returncode == 0
        assert action.run_hook(hook, "Bash", command="env").returncode == 2
        assert action.run_hook(hook, "Read", file_path="/etc/hosts").returncode == 2
        package = os.path.join(os.path.realpath(ROOT), "fathom")
        assert package in hook
        broken = hook.replace(package, str(crashing_package))  # a hook that dies with status 1 must still deny
        assert subprocess.run([sys.executable, str(crashing_package)], capture_output=True).returncode == 1
        assert action.run_hook(broken, "Read", file_path=inside).returncode == 2

    @pytest.mark.parametrize("workspace", [lf("billing_and_users_workspace")], indirect=True)
    @pytest.mark.parametrize("claude_plan", [lf("levels_plan")], indirect=True)
    def test_the_agent_takes_no_instructions_from_the_checkout(
        self,
        action_run,
        action,
        fake_bin,
    ):
        assert "CLAUDE_CODE_DISABLE_CLAUDE_MDS" in fake_bin.claude_invocation()["env"]
        settings = json.loads((action.out / "context" / "claude-settings.json").read_text())
        assert {"**/CLAUDE.md", "**/CLAUDE.local.md", "**/AGENTS.md", "**/.claude/rules/**"} <= set(
            settings["claudeMdExcludes"]
        )
        agents_md = settings["pluginConfigs"]["cc-plugin-agents-md@builtin"]["options"]
        assert agents_md["instructionFiles"] == "claude-md"
        assert settings["permissions"]["deny"] == ["Skill"]

    @pytest.mark.parametrize("workspace", [lf("one_function_workspace")], indirect=True)
    @pytest.mark.parametrize(
        ("claude_plan", "warning"),
        [
            ({"agent_files": {"judgement.json": "{not json"}}, "not a JSON object"),
            ({"agent_files": {"judgement.json": [1, 2]}}, "not a JSON object"),
            ({}, "wrote no judgement.json"),
        ],
        indirect=["claude_plan"],
        ids=["not JSON", "not an object", "none"],
    )
    def test_without_a_valid_judgement_it_falls_back_to_the_static_levels(
        self,
        action_run,
        action,
        warning,
    ):
        assert action_run.returncode == 0, action_run.stderr
        assert warning in action_run.stderr
        assert (
            json.loads(
                Path(
                    action.outputs()["result"],
                ).read_text()
            )["judged_modules"]
            == 0
        )


@pytest.mark.parametrize("workspace", [lf("billing_and_users_workspace")], indirect=True)
@pytest.mark.parametrize("claude_plan", [lf("levels_plan")], indirect=True)
class TestModulesPlantedInTheCheckout:
    """A checkout can hold json.py and friends at its root; with every Python run isolated, none of them is imported."""

    @pytest.mark.parametrize("use_claude", ["false", "true"], ids=["static", "with Claude"])
    def test_never_run(
        self,
        action,
        planted_modules,
        use_claude,
    ):
        result = action.run(use_claude=use_claude)
        assert result.returncode == 0, (use_claude, result.stderr)
        assert not planted_modules.exists(), planted_modules.read_text() if planted_modules.exists() else ""
