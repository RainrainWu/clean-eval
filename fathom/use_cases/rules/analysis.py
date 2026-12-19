"""Reading code from its text alone: paths, the module split, the knowledge graph, what a file says about risk."""

import fnmatch
import functools
import re
from collections import defaultdict
from collections.abc import (
    Container,
    Iterable,
)
from typing import Optional

from fathom.domain.policy import Policy
from fathom.domain.rating import (
    FileSignals,
    FileSyntax,
    Graph,
    Scale,
    SourceFile,
    SourceStats,
)
from fathom.use_cases.rules.wording import plural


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
    marks: Iterable[str] = (),
) -> Scale:
    """How widely the tests of the test file at `path` reach, read from its path and its tests' `marks`."""
    cues = [path.lower(), *(mark.lower() for mark in marks)]
    if any("e2e" in cue or "end_to_end" in cue for cue in cues):
        return Scale.E2E
    if any("integration" in cue or "live" in cue or "smoke" in cue for cue in cues):
        return Scale.INTEGRATION
    p = cues[0]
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
    """Source the policy leaves out: what its `include` doesn't name (when it has any) and what its `exclude` names."""
    if policy.include and not any(fnmatch.fnmatch(path, g) for g in policy.include):
        return True
    return any(fnmatch.fnmatch(path, g) for g in policy.exclude)


ROOT_MODULE = "(root)"
FILES_SUFFIX = "/(files)"


def folders_of(
    paths: Iterable[str],
) -> set[str]:
    """Every folder that holds one of `paths`, at any depth."""
    return {"/".join(parts[:i]) for parts in (path.split("/") for path in paths) for i in range(1, len(parts))}


def placement(
    path: str,
    folders: Container[str],
) -> str:
    """Where the module split places a file: in its same-named folder beside it (`a.rs`, `a/`), else where it is."""
    head, _, name = path.rpartition("/")
    stem = name.rpartition(".")[0]
    folder = "%s/%s" % (head, stem) if head else stem
    return "%s/%s" % (folder, name) if stem and folder in folders else path


def descend_single_chains(
    name: str,
    files: list[SourceFile],
    place: dict[str, str],
) -> tuple[str, int, set[str]]:
    depth = name.count("/") + 1
    while True:
        kids = {place[f.path].split("/")[depth] for f in files if place[f.path].count("/") > depth}
        direct = [f for f in files if place[f.path].count("/") == depth]
        if len(kids) == 1 and not direct:
            depth += 1
            name = "/".join(place[files[0].path].split("/")[:depth])
            continue
        return name, depth, kids


def child_modules(
    files: list[SourceFile],
    name: str,
    depth: int,
    place: dict[str, str],
) -> dict[str, list[SourceFile]]:
    out = {}
    for f in files:
        parts = place[f.path].split("/")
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
    """({name: files}, notes): the modules, split level by level, largest first, up to `max_modules`."""
    depth = policy.depth if depth is None else depth
    max_modules = policy.max_modules if max_modules is None else max_modules
    folders = folders_of(f.path for f in src)
    place = {f.path: placement(f.path, folders) for f in src}
    mods = {}
    for f in src:
        parts = place[f.path].split("/")
        mods.setdefault(parts[0] if len(parts) > 1 else ROOT_MODULE, []).append(f)
    notes = []
    for level in range(2, depth + 1):
        out, count = {}, len(mods)
        for name, files in sorted(mods.items(), key=lambda name_and_files: -total_loc(name_and_files[1])):
            if name == ROOT_MODULE or name.endswith(FILES_SUFFIX) or total_loc(files) < policy.split_min_loc:
                out[name] = files
                continue
            base, d, kids = descend_single_chains(name, files, place)
            if not kids and 2 <= len(files) <= policy.split_max_files:
                new, what = {f.path: [f] for f in files}, "one module per file, %s" % plural(len(files), "file")
            elif len(kids) >= 2:
                new = child_modules(files, base, d, place)
                what = plural(len(new), "module")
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


def dependents(
    graph: Graph,
    file_mod: dict[str, str],
    outside: Optional[dict[str, str]] = None,
) -> tuple[defaultdict[str, set[str]], defaultdict[str, set[str]]]:
    """(fan_in, fan_out) per module; files `outside` ({file: name}) depend on modules but count in no fan_out."""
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


TODO = re.compile(r"\b(TODO|FIXME|HACK|XXX)\b")
# (kind, the call, a pattern the file must also match for the call to count, or None)
type WritePattern = tuple[str, re.Pattern[str], Optional[re.Pattern[str]]]


def write_calls(
    text: str,
    patterns: Iterable[WritePattern],
) -> dict[str, tuple[int, int]]:
    """{kind: (count, first line)} of the write calls the `patterns` find in one file."""
    out = {}
    for kind, call, gate in patterns:
        if gate and not gate.search(text):
            continue
        matches = list(call.finditer(text))
        if matches:
            count, line = out.get(kind, (0, None))
            first = text.count("\n", 0, matches[0].start()) + 1
            out[kind] = (count + len(matches), first if line is None else min(line, first))
    return out


def file_signals(
    text: str,
    stats: Optional[SourceStats],
    effects: dict[str, tuple[int, int]],
) -> FileSignals:
    """The FileSignals of a source file's `text`: its SourceStats, its write calls (`effects`) and its TODOs."""
    return FileSignals(
        stats=stats,
        todo=len(TODO.findall(text)),
        effects=effects,
    )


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
            for command, function in syntax[target].commands.items():
                if command in syntax[test].words:
                    tested["%s::%s" % (target, function)].add(test)
    return tested


def reach_through_calls(
    tested: defaultdict[str, set[str]],
    syntax: dict[str, FileSyntax],
) -> None:
    """Gives every function a reached function of its own file names the tests that reach it, until nothing changes."""
    for path, file_syntax in syntax.items():
        pending = [name for name in file_syntax.calls if tested.get("%s::%s" % (path, name))]
        while pending:
            caller = pending.pop()
            tests = tested["%s::%s" % (path, caller)]
            for callee in file_syntax.calls.get(caller, ()):
                reached = tested["%s::%s" % (path, callee)]
                if not tests <= reached:
                    reached |= tests
                    pending.append(callee)


def names_path(
    named: Iterable[str],
    path: str,
) -> bool:
    """Whether one of the `named` paths is the repository `path`: the same, or ending in it, or a folder and file of it."""
    return any(
        name == path or name.endswith("/" + path) or ("/" in name and path.endswith("/" + name)) for name in named
    )


def with_helpers(
    files: list[SourceFile],
    syntax: dict[str, FileSyntax],
    links: dict[str, set[str]],
) -> dict[str, FileSyntax]:
    """`syntax` where each test file also names the paths and words of the test files it imports, its helpers."""
    tests = {f.path for f in files if f.is_test}
    merged = dict(syntax)
    for test in tests:
        helpers = [syntax[helper] for helper in links.get(test, ()) if helper in tests and helper in syntax]
        if helpers:
            merged[test] = syntax[test].model_copy(
                update={
                    "paths": syntax[test].paths.union(*(helper.paths for helper in helpers)),
                    "words": syntax[test].words.union(*(helper.words for helper in helpers)),
                },
            )
    return merged


def knowledge_graph(
    files: list[SourceFile],
    syntax: dict[str, FileSyntax],
    links: dict[str, set[str]],
    reexports: Container[str],
) -> Graph:
    """The Graph of the source `files`: imports as links, functions as nodes, and the test files that name them."""
    nodes = {"%s::%s" % (f.path, qual): ("Function", f.path, f.is_test) for f in files for qual in syntax[f.path].defs}
    links = {path: set(targets) for path, targets in links.items() if targets}
    sources = [f.path for f in files if not f.is_test]
    syntax = with_helpers(files, syntax, links)
    for f in files:
        named = {source for source in sources if names_path(syntax[f.path].paths, source)} if f.is_test else set()
        if named:
            links.setdefault(f.path, set()).update(named)
    tested = tested_functions([f.path for f in files if f.is_test], syntax, links, reexports)
    for f in files:
        for qual in syntax[f.path].defs:
            if not f.is_test and qual.split(".")[-1] in syntax[f.path].test_refs:
                tested["%s::%s" % (f.path, qual)].add(f.path)
    reach_through_calls(tested, syntax)
    stats = {"source": "built-in", "nodes": len(nodes), "edges": sum(len(v) for v in links.values())}
    return Graph(
        nodes=nodes,
        links=links,
        tested=dict(tested),
        stats=stats,
    )
