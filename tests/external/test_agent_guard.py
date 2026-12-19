"""The CI agent's PreToolUse guard (external/agent_guard.py), over the real folders of `sandbox`."""

from pathlib import Path
from unittest.mock import call

import pytest
from pydantic import ValidationError

from fathom.external import agent_guard as guard


class TestReads:
    """Read, Grep, Glob and LS reach only real paths under a read root or the write root, and never inside .git."""

    @pytest.mark.parametrize(
        ("tool", "tool_input"),
        [
            pytest.param("Read", {"file_path": "<ws>/a.py"}, id="a workspace file"),
            pytest.param("Read", {"file_path": "<ctx>/diff.patch"}, id="a context file"),
            pytest.param("Read", {"file_path": "relative/b.py"}, id="relative to the cwd"),
            pytest.param("Grep", {"pattern": "TODO"}, id="grep in the cwd by default"),
            pytest.param("Glob", {"pattern": "**/*.py", "path": "<ws>"}, id="glob in the workspace"),
            pytest.param("Read", {"file_path": "<agent>/report.md"}, id="the agent's output"),
        ],
        indirect=["tool_input"],
    )
    def test_a_path_under_a_root_is_allowed(
        self,
        sandbox,
        tool,
        tool_input,
        fs,
    ):
        assert guard.decide(tool, tool_input, sandbox.ws, sandbox.read_roots, sandbox.write_roots, fs) is None

    @pytest.mark.parametrize(
        ("tool", "tool_input", "expected"),
        [
            pytest.param("Read", {"file_path": "/etc/hosts"}, "outside", id="elsewhere"),
            pytest.param("Read", {"file_path": "<ws>/../secret.txt"}, "outside", id="up out of the workspace"),
            pytest.param("Grep", {"pattern": "KEY", "path": "/proc/self"}, "outside", id="grep elsewhere"),
            pytest.param("Read", {"file_path": "<ws>/link.txt"}, "outside", id="a symlink out of the workspace"),
            pytest.param("Read", {"file_path": "<ws>/.git/config"}, ".git", id="a file in .git"),
            pytest.param("Grep", {"pattern": "AUTHORIZATION", "path": "<ws>/.git"}, ".git", id="grep in .git"),
        ],
        indirect=["tool_input"],
    )
    def test_a_path_outside_the_roots_or_in_git_is_denied(
        self,
        sandbox,
        tool,
        tool_input,
        expected,
        fs,
    ):
        reason = guard.decide(tool, tool_input, sandbox.ws, sandbox.read_roots, sandbox.write_roots, fs)
        assert reason is not None
        assert expected in reason


class TestGlobs:
    """A glob that could escape its folder or targets .git is denied; a regex is no glob."""

    @pytest.mark.parametrize(
        ("tool", "tool_input", "expected"),
        [
            pytest.param("Glob", {"pattern": "/proc/*/environ"}, "relative", id="absolute"),
            pytest.param("Glob", {"pattern": "../../*"}, "relative", id="up"),
            pytest.param("Glob", {"pattern": "{..,a}/secret.txt"}, "relative", id="braces"),
            pytest.param("Glob", {"pattern": "a/..x/../../b"}, "relative", id="up behind a name"),
            pytest.param("Grep", {"pattern": "x", "glob": "/etc/*"}, "relative", id="grep with an absolute glob"),
            pytest.param(
                "Grep", {"pattern": "AUTHORIZATION", "glob": ".git/config"}, ".git", id="grep with a glob into .git"
            ),
            pytest.param("Glob", {"pattern": "**/.git/**"}, ".git", id="into any .git"),
        ],
        indirect=["tool_input"],
    )
    def test_an_escaping_glob_is_denied(
        self,
        sandbox,
        tool,
        tool_input,
        expected,
        fs,
    ):
        reason = guard.decide(tool, tool_input, sandbox.ws, sandbox.read_roots, sandbox.write_roots, fs)
        assert reason is not None
        assert expected in reason

    def test_a_regex_pattern_is_fine(
        self,
        sandbox,
        fs,
    ):
        tool_input = {"pattern": "(a|b)", "glob": "**/*.py"}
        assert guard.decide("Grep", tool_input, sandbox.ws, sandbox.read_roots, sandbox.write_roots, fs) is None


class TestRoots:
    """The roots the guard is given, as real paths; a symlinked root is dropped (fail closed)."""

    def test_a_symlinked_root_is_dropped(
        self,
        sandbox,
        fs,
    ):
        Path(
            sandbox.base,
            "agent-link",
        ).symlink_to(sandbox.base)
        assert guard.roots(
            [
                str(
                    Path(
                        sandbox.base,
                        "agent-link",
                    )
                ),
                sandbox.agent,
            ],
            fs,
        ) == [sandbox.agent]


class TestWrites:
    """Write, Edit and MultiEdit reach only real paths under a write root."""

    @pytest.mark.parametrize(
        ("tool", "tool_input"),
        [
            pytest.param("Write", {"file_path": "<agent>/result.json"}, id="write"),
            pytest.param("Edit", {"file_path": "<agent>/report.md"}, id="edit"),
        ],
        indirect=["tool_input"],
    )
    def test_a_path_under_the_write_root_is_allowed(
        self,
        sandbox,
        tool,
        tool_input,
        fs,
    ):
        assert guard.decide(tool, tool_input, sandbox.ws, sandbox.read_roots, sandbox.write_roots, fs) is None

    @pytest.mark.parametrize(
        ("tool", "tool_input", "expected"),
        [
            pytest.param("Write", {"file_path": "<ws>/fathom/domain/rating.py"}, "outside", id="into the workspace"),
            pytest.param("Edit", {"file_path": "<ctx>/risk.json"}, "outside", id="into the context"),
            pytest.param("Write", {}, "missing", id="no path"),
        ],
        indirect=["tool_input"],
    )
    def test_any_other_path_is_denied(
        self,
        sandbox,
        tool,
        tool_input,
        expected,
        fs,
    ):
        reason = guard.decide(tool, tool_input, sandbox.ws, sandbox.read_roots, sandbox.write_roots, fs)
        assert reason is not None
        assert expected in reason


class TestOtherTools:
    """Every other tool is denied; the tools without file access are allowed."""

    @pytest.mark.parametrize(
        "tool", ["Bash", "WebFetch", "WebSearch", "Task", "NotebookEdit", "Skill", "mcp__github__create_issue"]
    )
    def test_every_other_tool_is_denied(
        self,
        sandbox,
        tool,
        fs,
    ):
        assert (
            guard.decide(tool, {"command": "echo hi"}, sandbox.ws, sandbox.read_roots, sandbox.write_roots, fs)
            is not None
        )

    @pytest.mark.parametrize("tool", ["TodoWrite", "ToolSearch"])
    def test_a_tool_without_file_access_is_allowed(
        self,
        sandbox,
        tool,
        fs,
    ):
        assert guard.decide(tool, {}, sandbox.ws, sandbox.read_roots, sandbox.write_roots, fs) is None


class TestHook:
    """The hook protocol: a tool call as JSON on stdin; exit 0 allows it, exit 2 denies it with a reason."""

    @pytest.mark.parametrize(
        "stdin", [{"tool_name": "Read", "tool_input": {"file_path": "<ws>/a"}, "cwd": "<ws>"}], indirect=True
    )
    def test_an_allowed_call_exits_0(
        self,
        stdin,
        stderr,
        guard_env,
    ):
        assert guard.hook(stdin, stderr, guard_env) == 0
        assert stderr.getvalue() == ""
        guard_env.paths.assert_has_calls([call("FATHOM_GUARD_READ_ROOTS"), call("FATHOM_GUARD_WRITE_ROOTS")])

    @pytest.mark.parametrize(
        "stdin", [{"tool_name": "Bash", "tool_input": {"command": "env"}, "cwd": "<ws>"}], indirect=True
    )
    def test_a_denied_call_exits_2_with_the_reason_on_stderr(
        self,
        stdin,
        stderr,
        guard_env,
    ):
        assert guard.hook(stdin, stderr, guard_env) == 2
        assert "not available" in stderr.getvalue()


class TestHookFailsClosed:
    """What the hook can't read is denied, and so is everything when no roots are configured."""

    @pytest.mark.parametrize(
        "stdin",
        [
            pytest.param("not json", id="not JSON"),
            pytest.param({"tool_name": "Read", "tool_input": "x"}, id="an input that is not an object"),
            pytest.param([1, 2], id="not an object"),
            pytest.param({"tool_name": ["Read"], "tool_input": {}}, id="a name that is not a string"),
        ],
        indirect=True,
    )
    def test_an_unreadable_input_is_denied(
        self,
        stdin,
        stderr,
        guard_env,
    ):
        assert guard.hook(stdin, stderr, guard_env) == 2
        assert "unreadable hook input" in stderr.getvalue()

    @pytest.mark.parametrize("stdin", [{"tool_name": "Read", "tool_input": {"file_path": "<ws>/a"}}], indirect=True)
    @pytest.mark.parametrize(
        "guard_env", [{"FATHOM_GUARD_READ_ROOTS": [], "FATHOM_GUARD_WRITE_ROOTS": []}], indirect=True
    )
    def test_without_roots_nothing_is_readable(
        self,
        stdin,
        stderr,
        guard_env,
    ):
        assert guard.hook(stdin, stderr, guard_env) == 2
        assert "outside" in stderr.getvalue()


class TestNullFields:
    """A null tool name or input reads as empty: no tool is denied, and so is a write without a path."""

    @pytest.mark.parametrize(
        ("stdin", "status", "reason"),
        [
            pytest.param(
                {"tool_name": None, "tool_input": {"file_path": "<ws>/a"}, "cwd": "<ws>"},
                2,
                " is not available",
                id="a null name: no tool",
            ),
            pytest.param(
                {"tool_name": "Write", "tool_input": None, "cwd": "<ws>"},
                2,
                "Write: missing file_path",
                id="a null input to write: no path",
            ),
            pytest.param(
                {"tool_name": "Read", "tool_input": None, "cwd": "<ws>"}, 0, "", id="a null input to read: the cwd"
            ),
        ],
        indirect=["stdin"],
    )
    def test_a_null_name_or_input_reads_as_empty(
        self,
        stdin,
        stderr,
        guard_env,
        status,
        reason,
    ):
        assert guard.hook(stdin, stderr, guard_env) == status
        assert reason in stderr.getvalue()
        assert bool(stderr.getvalue()) is bool(status)


class TestToolCall:
    """A tool call as Claude Code hands it to the hook: missing reads as empty, malformed JSON is refused."""

    def test_a_null_input_is_empty_and_unknown_keys_are_ignored(
        self,
    ):
        call = guard.ToolCall.model_validate_json('{"tool_name": "Read", "tool_input": null, "session_id": "s"}')
        assert (call.tool_name, call.tool_input, call.cwd) == ("Read", {}, None)

    def test_a_null_name_is_empty(
        self,
    ):
        call = guard.ToolCall.model_validate_json('{"tool_name": null, "tool_input": {"file_path": "a"}}')
        assert (call.tool_name, call.tool_input) == ("", {"file_path": "a"})

    @pytest.mark.parametrize(
        "text",
        ['{"tool_name": ["Read"]}', '{"tool_input": "x"}', "[1, 2]", "not json"],
        ids=["a list for a name", "a string for an input", "not an object", "not JSON"],
    )
    def test_malformed_tool_calls_are_refused(
        self,
        text,
    ):
        with pytest.raises(ValidationError):
            guard.ToolCall.model_validate_json(text)
