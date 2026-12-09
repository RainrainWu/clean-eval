"""Reading code, from its text alone: classifying paths, splitting a repository into modules, queries over a
knowledge graph, what one file says about risk, and the built-in knowledge graph."""

import fnmatch
import functools
import re
from collections import defaultdict
from collections.abc import (
    Collection,
    Container,
    Iterable,
)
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


def folders_of(
    paths: Iterable[str],
) -> set[str]:
    """Every folder that holds one of `paths`, at any depth."""
    return {"/".join(parts[:i]) for parts in (path.split("/") for path in paths) for i in range(1, len(parts))}


def placement(
    path: str,
    folders: Container[str],
) -> str:
    """Where the module split places a file: in the folder of its own name beside it, when there is one (`a.rs` beside
    `a/`, one module), else where it is."""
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
    """Level 1 is the top-level folders. Each further level splits every module of `split_min_loc`+ lines into its
    sub-folders (a single-child chain counts as one step) or, in a flat folder of 2-`split_max_files` files, into one
    module per file. Largest modules split first, and no split may take the total past `max_modules`.
    Returns ({name: files}, notes)."""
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
                new, what = {f.path: [f] for f in files}, "one module per file, %d files" % len(files)
            elif len(kids) >= 2:
                new = child_modules(files, base, d, place)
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
    names: Collection[str],
) -> Optional[str]:
    """The rated module a path belongs to, or None: the file itself when it is a module, else the deepest folder module
    that contains it (`<dir>/(files)` for files directly in a split folder; a file is in the folder of its own name
    beside it, as the split places it), else `(root)` for a top-level file."""
    if path in names:
        return path
    path = placement(path, folders_of(name.removesuffix(FILES_SUFFIX) + "/" for name in names))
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


# What one file says about risk beyond its syntax: its TODO markers, and its write calls, found by the patterns of its
# language's libraries.

TODO = re.compile(r"\b(TODO|FIXME|HACK|XXX)\b")
# A write-call pattern: (kind, the call, a pattern the file must also match for the call to count, or None). The points
# per kind are business policy (Policy.effect_points).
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
    """The FileSignals of a source file's `text`, given what its language reads in it: the SourceStats (function sizes,
    complexity, typing and error handling) and the write calls (`effects`); plus its TODOs."""
    return FileSignals(
        stats=stats,
        todo=len(TODO.findall(text)),
        effects=effects,
    )


# The built-in knowledge graph, from what each file's language reads in its text, for any revision and with nothing to
# install. Links are imports between repository files; functions and methods are nodes; a test file is linked to a
# function when it reaches the function's file (also through one file that re-exports what it imports) and names the
# function. A source file whose own test code names one of its functions is linked to it as a test file.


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
    for f in files:
        for qual in syntax[f.path].defs:
            if not f.is_test and qual.split(".")[-1] in syntax[f.path].test_refs:
                tested["%s::%s" % (f.path, qual)].add(f.path)
    stats = {"source": "built-in", "nodes": len(nodes), "edges": sum(len(v) for v in links.values())}
    return Graph(
        nodes=nodes,
        links=links,
        tested=dict(tested),
        stats=stats,
    )
