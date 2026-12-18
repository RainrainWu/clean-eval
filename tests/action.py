"""Support for tests/test_action.py: the action's command, run as action.yml runs it, with a fake `claude`."""

import json
import os
import re
import subprocess
import sys
from pathlib import Path

from tests.helpers import ROOT

PACKAGE = (
    Path(
        ROOT,
    )
    / "fathom"
)
RUN_LINE = re.findall(
    r"^ +run: '(.+)'$",
    Path(
        ROOT,
        "action.yml",
    ).read_text(),
    re.MULTILINE,
)[-1]
# What the machine running the tests must not pass on to a run.
NOT_INHERITED = ("FATHOM_", "GITHUB_", "CLAUDE", "ANTHROPIC_", "ACTIONS_", "RUNNER_")
FAKE_KEY = "sk-ant-api03-" + "k" * 40
GH_TOKEN = "ghs_" + "t" * 36  # the agent must never see it, and no report may leak it
RUNNER_TOKEN = "x" * 20


class Action:
    """The action's command on `workspace`, run as a GitHub runner runs it, with the fake `claude` of `fake_bin`."""

    def __init__(
        self,
        folder,
        fake_bin,
        workspace,
        claude_plan,
    ):
        self.folder = Path(
            folder,
        )
        self.out = self.folder / "out"
        self.gh_out = self.folder / "gh_out"
        self.summary = self.folder / "summary.md"
        self.fake_bin = fake_bin
        self.workspace = workspace
        self.claude_plan = claude_plan

    def run(
        self,
        checkout=None,
        **inputs,
    ):
        """Run the action's command in `checkout` with `inputs` as the action's inputs; the finished process."""
        self.fake_bin.claude(self.claude_plan)
        where = str(checkout or self.workspace.path)
        env = {name: value for name, value in os.environ.items() if not name.startswith(NOT_INHERITED)}
        env.update(self.fake_bin.env())
        env.update(
            {
                "FATHOM_PYTHON": sys.executable,
                "GITHUB_ACTION_PATH": str(
                    Path(
                        ROOT,
                    )
                ),
                "FATHOM_WORKSPACE": where,
                "FATHOM_OUTPUT_DIR": str(self.out),
                "GITHUB_OUTPUT": str(self.gh_out),
                "GITHUB_STEP_SUMMARY": str(self.summary),
                "ANTHROPIC_API_KEY": FAKE_KEY,
                "GH_TOKEN": GH_TOKEN,
                "SOME_RUNNER_TOKEN": RUNNER_TOKEN,
            }
        )
        env.update({"FATHOM_" + name.upper(): value for name, value in inputs.items()})
        self.gh_out.write_text("")
        return subprocess.run(["bash", "-c", RUN_LINE], capture_output=True, text=True, env=env, cwd=where)

    def outputs(
        self,
    ):
        """The step outputs of the last run: {name: value}."""
        return dict(line.split("=", 1) for line in self.gh_out.read_text().splitlines() if "=" in line)

    def run_hook(
        self,
        hook,
        tool,
        **tool_input,
    ):
        """Run the PreToolUse `hook` as Claude Code runs it on a call of `tool`; status 0 allows, 2 denies."""
        env = {
            "PATH": os.environ["PATH"],
            "FATHOM_GUARD_READ_ROOTS": self.workspace.path,
            "FATHOM_GUARD_WRITE_ROOTS": str(self.out / "agent"),
        }
        payload = json.dumps({"tool_name": tool, "tool_input": tool_input, "cwd": self.workspace.path})
        return subprocess.run(
            ["sh", "-c", hook], input=payload, capture_output=True, text=True, env=env, cwd=self.workspace.path
        )
