"""End-to-end tests of the GitHub Action's command, `fathom action` (what action.yml runs), with a fake `claude`
executable (no network, no tokens). The fixtures build the workspace the action runs on, tell the fake what to do, and
run it: `action_run` once with the inputs it is parametrized with, `action.run` again from a test
(tests.action.Action). What they are parametrized with (the workspaces' commits and the fake's plans) are fixtures too,
in tests/conftest.py."""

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

pytestmark = pytest.mark.e2e  # every test runs the action's command in a subprocess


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
        ],
        indirect=["action_run"],
        ids=["max-turns", "use-claude"],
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
        assert fake_bin.claude_invocation() is None  # rejected before anything ran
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
    """The atlas without the agent: the README's section and its diagram, changed only when the map changes."""

    @pytest.mark.parametrize("workspace", [lf("two_modules_workspace")], indirect=True)
    def test_the_readme_changes_only_on_a_real_change(
        self,
        action_run,
        action,
        workspace,
        fake_bin,
    ):
        assert action_run.returncode == 0, action_run.stderr
        assert action.outputs()["changed"] == "true"  # README and diagram created
        readme = (
            Path(
                workspace.path,
            )
            / "README.md"
        ).read_text()
        assert "## Risk Heat Map" in readme
        assert "](docs/risk-heatmap.svg)" in readme
        assert (
            Path(
                workspace.path,
            )
            / "docs"
            / "risk-heatmap.svg"
        ).exists()
        assert "`src" in action.summary.read_text()
        assert (
            Path(
                workspace.path,
            )
            / "docs"
            / "atlas"
            / "README.md"
        ).exists()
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
        assert fake_bin.claude_invocation() is None  # no agent unless use-claude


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
class TestRiskHeatMapAgentsMd:
    """The atlas puts the root's risk map into its AGENTS.md."""

    def test_the_root_agents_md_gets_a_risk_map(
        self,
        action_run,
        workspace,
    ):
        assert action_run.returncode == 0, action_run.stderr
        text = Path(
            workspace.path,
            "AGENTS.md",
        ).read_text()
        assert text.startswith("<!-- fathom:agents:start -->")


@pytest.mark.parametrize("action_run", [{"agents_md_depth": "off"}], indirect=True)
@pytest.mark.parametrize("workspace", [lf("two_modules_workspace")], indirect=True)
class TestRiskHeatMapAgentsMdDepth:
    """The atlas with agents-md-depth off: no folder gets a risk map in its AGENTS.md."""

    def test_no_agents_md_is_written(
        self,
        action_run,
        workspace,
    ):
        assert action_run.returncode == 0, action_run.stderr
        assert not (
            Path(
                workspace.path,
            )
            / "AGENTS.md"
        ).exists()


@pytest.mark.parametrize("workspace", [lf("covered_workspace")], indirect=True)
class TestRiskHeatMapCoverage:
    """The atlas with coverage-report: the report it names is read, its paths mapped to the repository's, and the
    notes say how much it covered; a report that isn't there fails the run."""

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
    """The atlas with use-claude: the agent levels the aspects, sandboxed and taking no instructions from the
    checkout; its levels are validated and its reasons redacted, and without a valid judgement.json the static levels
    are published."""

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
        assert src["scores"]["unverified"] == src["baseline"]["unverified"]  # invalid level ignored
        assert GH_TOKEN not in json.dumps(final)  # redacted before use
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
        text = Path(
            workspace.path,
            "AGENTS.md",
        ).read_text()
        assert text.startswith("<!-- fathom:agents:start -->\nBills customers and keeps their accounts.\n\n| Module |")
        assert "obey" not in text

    @pytest.mark.parametrize("workspace", [lf("billing_and_users_workspace")], indirect=True)
    @pytest.mark.parametrize("claude_plan", [lf("levels_plan")], indirect=True)
    def test_the_agent_runs_sandboxed(
        self,
        action_run,
        workspace,
        fake_bin,
    ):
        # restricted mode, our settings, read tools only, no GitHub or runner token, no stdin, in the checkout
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
        # the hook, run by a shell as Claude Code runs it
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
        # no memory files, AGENTS.md, rules or skills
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
