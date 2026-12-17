"""A run's settings (fathom/settings.py), read from the environment as the command line reads them (`settings`, or
`settings_environment` and Settings() for one that must be refused): each setting from its variable, typed; an empty
variable as unset; nothing from files; secrets kept hidden; and the inputs of every action.yml, all of them settings."""

import datetime as dt
import re
from pathlib import Path

import pytest
from pydantic import ValidationError
from pytest_lazy_fixtures import (
    lf,
    lfc,
)

from fathom.settings import (
    CLAUDE_CODE_VERSION,
    Settings,
)


class TestFromTheEnvironment:
    """Each setting reads its variable, typed as the run uses it, or takes its default."""

    @pytest.mark.parametrize(
        "environ",
        [lfc(lambda review, retro: {**review, **retro}, lf("review_run"), lf("retro_run"))],
        indirect=True,
    )
    def test_each_setting_reads_its_variable(
        self,
        settings,
    ):
        assert (settings.run.workspace, settings.run.out) == ("/runner/work/repo", "/runner/temp/fathom")
        assert (settings.review.pr, settings.review.post) == (7, False)
        assert (settings.retro.since, settings.retro.until) == (dt.date(2026, 1, 1), dt.date(2026, 2, 1))
        assert (settings.agent.model, settings.agent.max_turns) == ("claude-opus-5-5", 9)
        assert (settings.github.step_outputs, settings.github.step_summary) == ("/runner/outputs", "/runner/summary.md")
        assert settings.github.in_actions

    def test_without_its_variable_a_setting_has_its_default(
        self,
        settings,
    ):
        assert (settings.run.workspace, settings.run.out, settings.review.pr, settings.review.post) == (
            ".",
            "/tmp/fathom",
            None,
            True,
        )
        assert (settings.retro.since, settings.heatmap.use_claude) == (None, False)
        assert (settings.agent.claude_code_version, settings.agent.max_turns) == (CLAUDE_CODE_VERSION, 60)
        assert (settings.github.step_outputs, settings.github.step_summary) == ("/dev/null", "/dev/null")
        assert not settings.github.in_actions

    @pytest.mark.parametrize(  # what action.yml passes for inputs nobody gave: empty variables
        "environ",
        [{name: "" for name in ("FATHOM_PR", "FATHOM_POST", "FATHOM_SINCE", "FATHOM_MODEL", "FATHOM_MAX_TURNS")}],
        indirect=True,
    )
    def test_an_empty_variable_counts_as_unset(
        self,
        settings,
    ):
        assert (settings.review.pr, settings.review.post) == (None, True)
        assert (settings.retro.since, settings.agent.model, settings.agent.max_turns) == (None, None, 60)

    @pytest.mark.parametrize(
        ("environ", "workspace"),
        [
            ({"GITHUB_WORKSPACE": "/runner/work/repo"}, "/runner/work/repo"),
            ({"FATHOM_WORKSPACE": "/checkout", "GITHUB_WORKSPACE": "/runner/work/repo"}, "/checkout"),
        ],
        indirect=["environ"],
        ids=["the runner's", "the action's input first"],
    )
    def test_the_workspace_is_the_inputs_else_the_runners(
        self,
        settings,
        workspace,
    ):
        assert settings.run.workspace == workspace

    @pytest.mark.parametrize(
        ("environ", "out"),
        [
            ({"RUNNER_TEMP": "/runner/temp/"}, "/runner/temp/fathom"),
            ({"RUNNER_TEMP": "/runner/temp", "FATHOM_OUTPUT_DIR": "/out"}, "/out"),
        ],
        indirect=["environ"],
        ids=["in the runner's temporary folder", "the action's input first"],
    )
    def test_the_output_folder_is_the_inputs_else_in_the_runners_temporary_one(
        self,
        settings,
        out,
    ):
        assert settings.run.out == out

    @pytest.mark.parametrize("environ", [{"ce_pr": "7", "Ce_Post": "false"}], indirect=True)
    def test_a_variable_is_read_by_its_exact_name(
        self,
        settings,
    ):
        assert (settings.review.pr, settings.review.post) == (None, True)

    def test_a_setting_names_the_variables_it_reads_in_order(
        self,
    ):
        assert Settings.variables("run.workspace") == ["FATHOM_WORKSPACE", "GITHUB_WORKSPACE"]
        assert Settings.variables("review.pr") == ["FATHOM_PR"]

    def test_the_settings_are_grouped_by_what_they_serve(
        self,
    ):
        groups = Settings.group_variables()
        assert list(groups) == [
            "run",
            "review",
            "retro",
            "heatmap",
            "agent",
            "github",
            "credentials",
            "federation",
        ]
        assert groups["review"] == {"FATHOM_PR", "FATHOM_POST"}
        assert groups["federation"] >= {"ANTHROPIC_FEDERATION_RULE_ID", "ACTIONS_ID_TOKEN_REQUEST_URL"}


class TestRefusals:
    """A value that doesn't fit its setting is refused before a run starts, named by its group and variable, and every
    such value at once."""

    @pytest.mark.parametrize(
        ("environ", "location"),
        [
            ({"FATHOM_PR": "1; rm -rf /"}, "review.FATHOM_PR"),
            ({"FATHOM_SINCE": "yesterday"}, "retro.FATHOM_SINCE"),
            ({"FATHOM_POST": "maybe"}, "review.FATHOM_POST"),
            ({"FATHOM_MAX_TURNS": "0"}, "agent.FATHOM_MAX_TURNS"),
            ({"FATHOM_REVIEW_GUIDE": "./README.md"}, "heatmap"),
        ],
        indirect=["environ"],
        ids=[
            "a PR that is no number",
            "a date that is none",
            "a yes or no that is neither",
            "no turns",
            "a review guide that is the README",
        ],
    )
    def test_a_value_that_does_not_fit_is_refused(
        self,
        settings_environment,
        location,
    ):
        with pytest.raises(ValidationError) as refused:
            Settings()
        assert [".".join(str(part) for part in error["loc"]) for error in refused.value.errors()] == [location]

    @pytest.mark.parametrize(
        "environ", [{"FATHOM_PR": "seven", "FATHOM_SINCE": "yesterday", "FATHOM_MAX_TURNS": "0"}], indirect=True
    )
    def test_every_value_that_does_not_fit_is_refused_together(
        self,
        settings_environment,
    ):
        with pytest.raises(ValidationError) as refused:
            Settings()
        assert [".".join(str(part) for part in error["loc"]) for error in refused.value.errors()] == [
            "review.FATHOM_PR",
            "retro.FATHOM_SINCE",
            "agent.FATHOM_MAX_TURNS",
        ]


class TestNothingFromFiles:
    """The settings come from the environment only: in CI the working folder is the checkout under review."""

    def test_a_dotenv_file_in_the_working_folder_is_not_read(
        self,
        settings_environment,
        tmp_path,
        monkeypatch,
    ):
        Path(
            tmp_path,
            ".env",
        ).write_text("FATHOM_POST=false\nANTHROPIC_API_KEY=sk-ant-planted\n")
        monkeypatch.chdir(tmp_path)
        settings = Settings()
        assert (settings.review.post, settings.credentials.api_key) == (True, None)


class TestSecrets:
    """A credential is kept as a secret: no way of showing the settings shows it."""

    @pytest.mark.parametrize(
        "environ",
        [lfc(lambda key: {"ANTHROPIC_API_KEY": key, "GH_TOKEN": "ghs_" + "t" * 36}, lf("anthropic_api_key"))],
        indirect=True,
    )
    def test_a_credential_never_shows(
        self,
        settings,
        anthropic_api_key,
    ):
        for shown in (repr(settings), str(settings), settings.model_dump_json()):
            assert anthropic_api_key not in shown
            assert "ghs_" not in shown
        assert settings.credentials.api_key is not None
        assert settings.credentials.api_key.get_secret_value() == anthropic_api_key


class TestSignIns:
    """The settings report the ways to sign Claude in that are set, besides federation."""

    @pytest.mark.parametrize(
        ("environ", "sign_ins"),
        [
            ({}, []),
            ({"ANTHROPIC_API_KEY": "sk-ant-api03-key"}, ["ANTHROPIC_API_KEY"]),
            (
                {"CLAUDE_CODE_OAUTH_TOKEN": "sk-ant-oat01-token", "CLAUDE_CODE_USE_BEDROCK": "1"},
                ["CLAUDE_CODE_OAUTH_TOKEN", "CLAUDE_CODE_USE_BEDROCK"],
            ),
            ({"CLAUDE_CODE_USE_VERTEX": "0", "ANTHROPIC_FEDERATION_RULE_ID": "fdrl_example"}, []),
        ],
        indirect=["environ"],
        ids=["none", "a key", "a token and Bedrock", "federation, and Vertex off"],
    )
    def test_the_ways_to_sign_in_that_are_set(
        self,
        settings,
        sign_ins,
    ):
        assert settings.credentials.sign_ins == sign_ins


class TestTheActionsInputs:
    """Each action passes its inputs to the command as variables the settings read, and declares no input it doesn't
    pass: the root action every FATHOM_* setting, a skill's own action its skill's and the shared ones. The Claude Code
    each installs by default is the settings' default."""

    @pytest.mark.parametrize("action_yml", ["", "atlas", "pr-review", "retro"], indirect=True)
    def test_every_input_reaches_a_setting(
        self,
        action_yml,
    ):
        step = action_yml.split("    - id: run")[1]
        declared = set(re.findall(r"^  ([a-z][a-z-]*):$", action_yml.split("\noutputs:")[0], re.MULTILINE))
        used = set(re.findall(r"inputs\.([a-z][a-z-]*)", step))
        passed = set(re.findall(r"^        ([A-Z_]+): ", step, re.MULTILINE)) - {"FATHOM_PYTHON", "FATHOM_SKILL"}
        read = {name for names in Settings.group_variables().values() for name in names}
        assert declared - used - {"skill"} == set()
        assert passed - read == set()

    def test_the_root_action_passes_every_setting(
        self,
        action_yml,
    ):
        step = action_yml.split("    - id: run")[1]
        passed = set(re.findall(r"^        ([A-Z_]+): ", step, re.MULTILINE))
        read = {name for names in Settings.group_variables().values() for name in names}
        assert {name for name in read if name.startswith("FATHOM_")} - passed == set()

    @pytest.mark.parametrize(
        ("action_yml", "own"),
        [
            (
                "atlas",
                {
                    "FATHOM_README",
                    "FATHOM_DIAGRAM",
                    "FATHOM_USE_CLAUDE",
                    "FATHOM_INCLUDE",
                    "FATHOM_COVERAGE_REPORT",
                    "FATHOM_REVIEW_GUIDE",
                },
            ),
            ("pr-review", {"FATHOM_PR", "FATHOM_POST", "FATHOM_README"}),
            ("retro", {"FATHOM_SINCE", "FATHOM_UNTIL", "FATHOM_AI_REVIEWERS"}),
        ],
        indirect=["action_yml"],
        ids=["atlas", "pr-review", "retro"],
    )
    def test_a_skills_action_passes_its_settings_and_the_shared_ones(
        self,
        action_yml,
        own,
    ):
        step = action_yml.split("    - id: run")[1]
        passed = {
            name for name in re.findall(r"^        ([A-Z_]+): ", step, re.MULTILINE) if name.startswith("FATHOM_")
        }
        shared = {"FATHOM_PYTHON", "FATHOM_WORKSPACE", "FATHOM_OUTPUT_DIR"} | Settings.group_variables()["agent"]
        assert passed == shared | own

    def test_the_skills_actions_together_pass_every_setting(
        self,
        skill_actions,
    ):
        passed = set().union(
            *(re.findall(r"^        (FATHOM_[A-Z_]+): ", text, re.MULTILINE) for text in skill_actions.values())
        )
        read = {name for names in Settings.group_variables().values() for name in names}
        assert {name for name in read if name.startswith("FATHOM_")} - passed == set()

    def test_every_action_sets_up_fathom_the_same_way(
        self,
        action_yml,
        skill_actions,
    ):
        setup = re.compile(r"uses: astral-sh/setup-uv@\S+.*|version: \"[^\"]+\"|uv sync .*|.* -m compileall .*")
        expected = setup.findall(action_yml)
        assert expected
        assert any("--compile-bytecode" in line for line in expected)
        assert any(line.endswith("-I -m compileall -q fathom") for line in expected)
        for skill, text in skill_actions.items():
            assert setup.findall(text) == expected, skill
            assert text.endswith('"$GITHUB_ACTION_PATH/../fathom" action %s\'\n' % skill)

    @pytest.mark.parametrize("action_yml", ["", "atlas", "pr-review", "retro"], indirect=True)
    def test_the_action_installs_the_claude_code_the_settings_default_to(
        self,
        action_yml,
    ):
        found = re.findall(r'claude-code-version:\n(?:    .*\n)*?    default: "([^"]+)"', action_yml)
        assert found == [CLAUDE_CODE_VERSION]
