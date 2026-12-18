"""The CI agent's PreToolUse hook (`fathom guard`): an allowlist of tools and real paths that fails closed."""

import sys
from typing import (
    Any,
    Optional,
    TextIO,
)

from pydantic import (
    BaseModel,
    field_validator,
)

from fathom.external.environment import EnvironmentGateway
from fathom.external.filesystem import FileSystemGateway
from fathom.use_cases.interfaces import (
    Environment,
    FileSystem,
)

READ_TOOLS = frozendict({"Read": "file_path", "Grep": "path", "Glob": "path", "LS": "path"})
WRITE_TOOLS = frozendict({"Write": "file_path", "Edit": "file_path", "MultiEdit": "file_path"})
SAFE_TOOLS = frozenset({"TodoWrite", "ToolSearch"})
ALLOW, DENY = 0, 2


class ToolCall(BaseModel):
    """One tool call the CI agent wants to make, as Claude Code hands it to the PreToolUse hook."""

    tool_name: str = ""
    tool_input: dict[str, Any] = {}
    cwd: Optional[str] = None

    @field_validator("tool_name", mode="before")
    @classmethod
    def none_name_is_empty(
        cls,
        name: object,
    ) -> object:
        return "" if name is None else name

    @field_validator("tool_input", mode="before")
    @classmethod
    def none_input_is_empty(
        cls,
        tool_input: object,
    ) -> object:
        return {} if tool_input is None else tool_input


def roots(
    paths: list[str],
    fs: FileSystem,
) -> list[str]:
    """The real paths of the given roots, dropping a symlinked root, whose target it would make reachable."""
    return [fs.real_path(p) for p in paths if not fs.is_link(p.rstrip(fs.sep))]


def is_within(
    path: str,
    allowed: list[str],
    sep: str,
) -> bool:
    return any(path == r or path.startswith(r.rstrip(sep) + sep) for r in allowed)


def decide(
    tool: str,
    tool_input: dict[str, Any],
    cwd: str,
    read_roots: list[str],
    write_roots: list[str],
    fs: FileSystem,
) -> Optional[str]:
    """Return None to allow, or a reason string to deny."""
    if tool in SAFE_TOOLS:
        return None
    if tool in READ_TOOLS or tool in WRITE_TOOLS:
        key = READ_TOOLS.get(tool) or WRITE_TOOLS[tool]
        raw = tool_input.get(key) or (cwd if tool in READ_TOOLS else None)
        if not raw or not isinstance(raw, str):
            return "%s: missing %s" % (tool, key)
        path = fs.real_path(fs.join(cwd, fs.expand_user(raw)))
        if ".git" in path.split(fs.sep):
            return "%s: %s is inside a .git directory" % (tool, raw)
        for k in ("pattern", "glob") if tool in ("Glob", "Grep") else ():
            v = tool_input.get(k)
            # Absolute, parent or brace globs could escape `path`; .git may hold the token actions/checkout persists.
            if (tool == "Glob" or k == "glob") and isinstance(v, str):
                if v.startswith(("/", "~")) or ".." in v or "{" in v:
                    return "%s: %s must be a plain relative glob (no '/', '~', '..' or braces)" % (tool, k)
                if ".git" in v.replace("\\", "/").split("/"):
                    return "%s: %s may not target .git" % (tool, k)
        allowed = write_roots if tool in WRITE_TOOLS else read_roots + write_roots
        if not is_within(path, allowed, fs.sep):
            kind = "write" if tool in WRITE_TOOLS else "read"
            return "%s: %s (resolves to %s) is outside the allowed %s directories" % (tool, raw, path, kind)
        return None
    return "%s is not available to the fathom CI agent" % tool


def hook(
    stdin: Optional[TextIO] = None,
    stderr: Optional[TextIO] = None,
    env: Optional[Environment] = None,
    fs: Optional[FileSystem] = None,
) -> int:
    """Decide one tool call read from stdin, and return the hook's exit status: 0 allows it, 2 denies it."""
    stdin, stderr = stdin or sys.stdin, stderr or sys.stderr
    env, fs = env or EnvironmentGateway(), fs or FileSystemGateway()
    try:
        call = ToolCall.model_validate_json(stdin.read())
        reason = decide(
            call.tool_name,
            call.tool_input,
            call.cwd or fs.cwd(),
            roots(env.paths("FATHOM_GUARD_READ_ROOTS"), fs),
            roots(env.paths("FATHOM_GUARD_WRITE_ROOTS"), fs),
            fs,
        )
    except Exception as e:  # fail closed
        reason = "unreadable hook input (%s)" % str(e).splitlines()[0]
    if reason:
        print("fathom guard: %s" % reason, file=stderr)
        return DENY
    return ALLOW
