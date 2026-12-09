"""Reading code, from its text alone: classifying paths, splitting a repository into modules, queries over a
knowledge graph, what one file says about risk, and the built-in knowledge graph."""

import fnmatch
import functools
import re
from collections import defaultdict
from collections.abc import Container
from typing import Optional

from clean_eval.domain.policy import Policy
from clean_eval.domain.rating import (
    FileSignals,
    FileSyntax,
    Graph,
    Scale,
    SourceFile,
    SourceStats,
)

# Rules that classify paths and names: tests, test scales, manifests, tooling, core-flow names, ignored paths.


@functools.lru_cache(maxsize=128)
def compiled(
    pattern: str,
) -> re.Pattern[str]:
    return re.compile(pattern)


def is_test(
    path: str,
    policy: Policy,
) -> bool:
    parts = path.split("/")
    return any(x in policy.test_dirs for x in parts[:-1]) or bool(compiled(policy.test_file).match(parts[-1]))


def classify_scale(
    path: str,
) -> Scale:
    """How widely the tests of the test file at `path` reach, read from its path."""
    p = path.lower()
    if "e2e" in p or "end_to_end" in p:
        return Scale.E2E
    if "integration" in p or "live" in p or "smoke" in p:
        return Scale.INTEGRATION
    if "unit" in p or "/tests/" in "/" + p or "/test/" in "/" + p:
        return Scale.UNIT
    return Scale.OTHER


def not_applicable(
    module_name: str,
    policy: Policy,
) -> Optional[str]:
    """Reason a module is not rated for Unverified (manifest or test code), else None."""
    for reason, pattern in policy.not_applicable:
        if compiled(pattern).search(module_name.lower()):
            return reason
    return None


def has_core_keyword(
    module_name: str,
    policy: Policy,
) -> bool:
    return bool(compiled(policy.keywords).search(module_name.lower()))


def looks_like_tooling(
    module_name: str,
    first_path: str,
    policy: Policy,
) -> bool:
    rx = compiled(policy.tooling)
    return bool(rx.search(module_name.lower()) or rx.search(first_path.lower()))


def is_migration(
    path: str,
    policy: Policy,
) -> bool:
    return bool(compiled(policy.migration_path).search(path))


def excluded(
    path: str,
    policy: Policy,
) -> bool:
    """Source the policy leaves out of the ratings: what its `include` doesn't name (when it has any), and what its
    `exclude` names (vendored or generated code)."""
    if policy.include and not any(fnmatch.fnmatch(path, g) for g in policy.include):
        return True
    return any(fnmatch.fnmatch(path, g) for g in policy.exclude)


def ignored(
    path: str,
    policy: Policy,
) -> bool:
    """A changed path that carries no risk of its own (documentation, images)."""
    return any(fnmatch.fnmatch(path, g) for g in policy.ignore_paths)


# Group source files into sub-modules (top-level folders, split level by level down to a depth), and find the module a
# path belongs to.

ROOT_MODULE = "(root)"
FILES_SUFFIX = "/(files)"


def descend_single_chains(
    name: str,
    files: list[SourceFile],
) -> tuple[str, int, set[str]]:
    depth = name.count("/") + 1
    while True:
        kids = {f.path.split("/")[depth] for f in files if f.path.count("/") > depth}
        direct = [f for f in files if f.path.count("/") == depth]
        if len(kids) == 1 and not direct:
            depth += 1
            name = "/".join(files[0].path.split("/")[:depth])
            continue
        return name, depth, kids


def child_modules(
    files: list[SourceFile],
    name: str,
    depth: int,
) -> dict[str, list[SourceFile]]:
    out = {}
    for f in files:
        parts = f.path.split("/")
        key = "/".join(parts[: depth + 1]) if len(parts) > depth + 1 else name + FILES_SUFFIX
        out.setdefault(key, []).append(f)
    return out


def total_loc(
    files: list[SourceFile],
) -> int:
    return sum(f.loc for f in files)


def split_modules(
    src: list[SourceFile],
    policy: Policy,
    depth: Optional[int] = None,
    max_modules: Optional[int] = None,
) -> tuple[dict[str, list[SourceFile]], list[str]]:
    """Level 1 is the top-level folders. Each further level splits every module of `split_min_loc`+ lines into its
    sub-folders (a single-child chain counts as one step) or, in a flat folder of 2-`split_max_files` files, into one
    module per file. Largest modules split first, and no split may take the total past `max_modules`.
    Returns ({name: files}, notes)."""
    depth = policy.depth if depth is None else depth
    max_modules = policy.max_modules if max_modules is None else max_modules
    mods = {}
    for f in src:
        parts = f.path.split("/")
        mods.setdefault(parts[0] if len(parts) > 1 else ROOT_MODULE, []).append(f)
    notes = []
    for level in range(2, depth + 1):
        out, count = {}, len(mods)
        for name, files in sorted(mods.items(), key=lambda name_and_files: -total_loc(name_and_files[1])):
            if name == ROOT_MODULE or name.endswith(FILES_SUFFIX) or total_loc(files) < policy.split_min_loc:
                out[name] = files
                continue
            base, d, kids = descend_single_chains(name, files)
            if not kids and 2 <= len(files) <= policy.split_max_files:
                new, what = {f.path: [f] for f in files}, "one module per file, %d files" % len(files)
            elif len(kids) >= 2:
                new = child_modules(files, base, d)
                what = "%d modules" % len(new)
            else:
                out[name] = files
                continue
            if count - 1 + len(new) > max_modules:
                out[name] = files
                continue
            out.update(new)
            count += len(new) - 1
            notes.append("level %d: split %s (%s)" % (level, name, what))
        mods = out
    return mods, notes


def module_of(
    path: str,
    names: Container[str],
) -> Optional[str]:
    """The rated module a path belongs to, or None: the file itself when it is a module, else the deepest folder module
    that contains it (`<dir>/(files)` for files directly in a split folder), else `(root)` for a top-level file."""
    if path in names:
        return path
    parts = path.split("/")
    if len(parts) == 1:
        return ROOT_MODULE if ROOT_MODULE in names else None
    for i in range(len(parts) - 1, 0, -1):
        prefix = "/".join(parts[:i])
        if i == len(parts) - 1 and prefix + FILES_SUFFIX in names:
            return prefix + FILES_SUFFIX
        if prefix in names:
            return prefix
    return None


# What the knowledge graph says about modules: who depends on whom, their functions, and the tests linked to them.
# `file_mod` maps each source file to its module.


def dependents(
    graph: Graph,
    file_mod: dict[str, str],
    outside: Optional[dict[str, str]] = None,
) -> tuple[defaultdict[str, set[str]], defaultdict[str, set[str]]]:
    """(fan_in, fan_out): for each module, the modules that depend on it and the modules it depends on.
    `outside` ({file: name}) names the source files no module holds (out of the policy's `include`): each still depends on
    the modules it imports, under its name, though no module's fan_out counts it."""
    outside = outside or {}
    fan_in, fan_out = defaultdict(set), defaultdict(set)
    for sf, targets in graph.links.items():
        for tf in targets:
            ms, mt = file_mod.get(sf), file_mod.get(tf)
            if ms and mt and ms != mt:
                fan_out[ms].add(mt)
            source = ms or outside.get(sf)
            if source and mt and source != mt:
                fan_in[mt].add(source)
    return fan_in, fan_out


def functions_by_module(
    graph: Graph,
    file_mod: dict[str, str],
) -> defaultdict[str, list[str]]:
    out = defaultdict(list)
    for qn, (kind, fp, is_test) in graph.nodes.items():
        if kind == "Function" and not is_test and fp in file_mod:
            out[file_mod[fp]].append(qn)
    return out


def test_files_to_modules(
    graph: Graph,
    file_mod: dict[str, str],
) -> defaultdict[str, set[str]]:
    out = defaultdict(set)
    for qn, test_files in graph.tested.items():
        kind, fp, _ = graph.nodes[qn]
        if kind == "Function" and fp in file_mod:
            for tf in test_files:
                out[tf].add(file_mod[fp])
    return out


# What one file says about risk beyond its syntax: write-call patterns and TODO markers, read from its text.

TODO = re.compile(r"\b(TODO|FIXME|HACK|XXX)\b")
# kind -> (call pattern, pattern the file must also match). The points per kind are business policy
# (Policy.effect_points).
WRITE_CALLS = frozendict(
    {
        "db_write": (
            re.compile(
                r"\b(INSERT\s+INTO|UPDATE\s+\w+\s+SET|DELETE\s+FROM|DROP\s+(TABLE|COLUMN|INDEX)|ALTER\s+TABLE|TRUNCATE)\b"
                r"|\bsession\.(add|delete|merge)\(|\.commit\(\)|bulk_insert",
                re.I,
            ),
            None,
        ),
        "aws_write": (
            re.compile(
                r"\.(put_object|delete_object|delete_objects|put_item|update_item|delete_item|send_message"
                r"|send_message_batch|publish|start_execution|invoke|put_parameter|delete_parameter|put_record"
                r"|terminate_\w+|create_\w+|delete_\w+|update_\w+)\("
            ),
            re.compile(r"boto3|botocore"),
        ),
        "es_write": (
            re.compile(r"\.(bulk|index|delete_by_query|update_by_query|delete)\("),
            re.compile(r"elasticsearch|opensearch", re.I),
        ),
        "http_write": (
            re.compile(r"\b(requests|httpx|client|session)\.(post|put|patch|delete)\("),
            re.compile(r"requests|httpx|aiohttp"),
        ),
        "fs_destructive": (re.compile(r"\b(os\.remove|os\.unlink|shutil\.rmtree|rmtree)\(|\.unlink\("), None),
        "fs_write": (re.compile(r"open\([^)]*['\"][wa]b?['\"]|\.write_text\(|\.write_bytes\("), None),
        "subprocess": (re.compile(r"\b(subprocess\.(run|Popen|call|check_output)|os\.system)\("), None),
    }
)


def write_calls(
    text: str,
) -> dict[str, tuple[int, int]]:
    """{kind: (count, first line)} of write-call patterns in one file."""
    out = {}
    for kind, (call, gate) in WRITE_CALLS.items():
        if gate and not gate.search(text):
            continue
        matches = list(call.finditer(text))
        if matches:
            out[kind] = (len(matches), text.count("\n", 0, matches[0].start()) + 1)
    return out


def file_signals(
    text: str,
    stats: Optional[SourceStats],
) -> FileSignals:
    """The FileSignals of a source file's `text`, given the SourceStats its language reads in it: function sizes,
    complexity, typing and error handling, plus its TODOs and write calls."""
    return FileSignals(
        stats=stats,
        todo=len(TODO.findall(text)),
        effects=write_calls(text),
    )


# The built-in knowledge graph, from what each file's language reads in its text, for any revision and with nothing to
# install. Links are imports between repository files; functions and methods are nodes; a test file is linked to a
# function when it reaches the function's file (also through one file that re-exports what it imports) and names the
# function.


def tested_functions(
    tests: list[str],
    syntax: dict[str, FileSyntax],
    links: dict[str, set[str]],
    reexports: Container[str],
) -> defaultdict[str, set[str]]:
    """{function's qualified name: the `tests` (paths) that reach its file and name it}."""
    tested = defaultdict(set)
    for test in tests:
        targets = set(links.get(test, ()))
        for target in list(targets):
            if target in reexports:
                targets |= links.get(target, set())
        for target in targets:
            for qual in syntax[target].defs:
                if qual.split(".")[-1] in syntax[test].refs:
                    tested["%s::%s" % (target, qual)].add(test)
    return tested


def knowledge_graph(
    files: list[SourceFile],
    syntax: dict[str, FileSyntax],
    links: dict[str, set[str]],
    reexports: Container[str],
) -> Graph:
    """The Graph of the source `files`, from each one's FileSyntax ({path: FileSyntax}), the files each one's imports
    reach (`links`, {path: paths}) and the files that re-export what they import: imports as links, functions as
    nodes, and the test files that use them."""
    nodes = {"%s::%s" % (f.path, qual): ("Function", f.path, f.is_test) for f in files for qual in syntax[f.path].defs}
    links = {path: set(targets) for path, targets in links.items() if targets}
    tested = tested_functions([f.path for f in files if f.is_test], syntax, links, reexports)
    stats = {"source": "built-in", "nodes": len(nodes), "edges": sum(len(v) for v in links.values())}
    return Graph(
        nodes=nodes,
        links=links,
        tested=dict(tested),
        stats=stats,
    )
