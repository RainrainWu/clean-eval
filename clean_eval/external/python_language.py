"""Python, read from source text with the standard library's `ast`: nothing is imported or run. Imports resolve by path,
as Python's import system would find them in the repository: relative imports against the importer's package,
absolute ones by dotted name, or by a dotted suffix whose root is the importer's folder, an ancestor of it, or a
top-level source folder such as `src` (installed-package layout). The standard library resolves to nothing."""

import ast
import re
import sys
from collections import defaultdict
from collections.abc import Iterable
from typing import (
    Optional,
    Union,
)

from clean_eval.domain.rating import (
    FileSyntax,
    Language,
    SourceStats,
)
from clean_eval.use_cases.interfaces import SourceLanguage
from clean_eval.use_cases.rules.analysis import (
    WritePattern,
    write_calls,
)

GENERATED = re.compile(r"(_pb2(_grpc)?\.py$|/generated/|/vendor/|/site-packages/)")
STDLIB = frozenset(sys.stdlib_module_names)
PACKAGE_ENTRY = "__init__"
# The calls that write outside the process, by kind, with the library a file must use for each to count.
PYTHON_WRITES: tuple[WritePattern, ...] = (
    (
        "db_write",
        re.compile(
            r"\b(INSERT\s+INTO|UPDATE\s+\w+\s+SET|DELETE\s+FROM|DROP\s+(TABLE|COLUMN|INDEX)|ALTER\s+TABLE|TRUNCATE)\b"
            r"|\bsession\.(add|delete|merge)\(|\.commit\(\)|bulk_insert",
            re.I,
        ),
        None,
    ),
    (
        "aws_write",
        re.compile(
            r"\.(put_object|delete_object|delete_objects|put_item|update_item|delete_item|send_message"
            r"|send_message_batch|publish|start_execution|invoke|put_parameter|delete_parameter|put_record"
            r"|terminate_\w+|create_\w+|delete_\w+|update_\w+)\("
        ),
        re.compile(r"boto3|botocore"),
    ),
    (
        "es_write",
        re.compile(r"\.(bulk|index|delete_by_query|update_by_query|delete)\("),
        re.compile(r"elasticsearch|opensearch", re.I),
    ),
    (
        "http_write",
        re.compile(r"\b(requests|httpx|client|session)\.(post|put|patch|delete)\("),
        re.compile(r"requests|httpx|aiohttp"),
    ),
    ("fs_destructive", re.compile(r"\b(os\.remove|os\.unlink|shutil\.rmtree|rmtree)\(|\.unlink\("), None),
    ("fs_write", re.compile(r"open\([^)]*['\"][wa]b?['\"]|\.write_text\(|\.write_bytes\("), None),
    ("subprocess", re.compile(r"\b(subprocess\.(run|Popen|call|check_output)|os\.system)\("), None),
)

# Where an import name can come from: (dotted name -> path, dotted suffix -> paths).
type ModuleIndex = tuple[dict[str, str], dict[str, list[str]]]


def parse(
    text: str,
) -> Optional[ast.Module]:
    try:
        return ast.parse(text)
    except SyntaxError, ValueError, RecursionError:
        return None


def complexity(
    function: Union[ast.FunctionDef, ast.AsyncFunctionDef],
) -> int:
    """One, plus one per branch, loop and handler, plus one per extra operand of a boolean operator."""
    count = 1
    for sub in ast.walk(function):
        if isinstance(sub, (ast.If, ast.For, ast.While, ast.AsyncFor, ast.ExceptHandler, ast.IfExp)):
            count += 1
        elif isinstance(sub, ast.BoolOp):
            count += len(sub.values) - 1
    return count


def fully_typed(
    function: Union[ast.FunctionDef, ast.AsyncFunctionDef],
) -> bool:
    arguments = [a for a in function.args.args + function.args.kwonlyargs if a.arg not in ("self", "cls")]
    return function.returns is not None and all(a.annotation is not None for a in arguments)


def count_handler(
    stats: SourceStats,
    handler: ast.ExceptHandler,
) -> None:
    caught = handler.type
    if caught is None or (isinstance(caught, ast.Name) and caught.id in ("Exception", "BaseException")):
        stats.broad += 1
    if all(isinstance(statement, (ast.Pass, ast.Continue)) for statement in handler.body):
        stats.swallow += 1


def qualified_definitions(
    node: ast.AST,
    prefix: str = "",
) -> list[str]:
    """The qualified names of the functions and methods under `node`, in source order: `Class.method`, `outer.inner`."""
    found = []
    for child in ast.iter_child_nodes(node):
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
            found.append(prefix + child.name)
            found += qualified_definitions(child, prefix + child.name + ".")
        elif isinstance(child, ast.ClassDef):
            found += qualified_definitions(child, prefix + child.name + ".")
        else:
            found += qualified_definitions(child, prefix)
    return found


def imports_and_names(
    tree: ast.Module,
) -> tuple[list[tuple[str, int, tuple[str, ...]]], set[str]]:
    """What a module imports, as (module, level, names), and the names it uses."""
    imports, refs = [], set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imports.append((alias.name, 0, ()))
                refs.add(alias.asname or alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            names = tuple(alias.name for alias in node.names if alias.name != "*")
            imports.append((node.module or "", node.level or 0, names))
            refs.update(names)
            refs.update(alias.asname for alias in node.names if alias.asname)
        elif isinstance(node, ast.Name):
            refs.add(node.id)
        elif isinstance(node, ast.Attribute):
            refs.add(node.attr)
    return imports, refs


def dotted_name(
    path: str,
) -> str:
    dotted = path[:-3]
    if dotted == PACKAGE_ENTRY or dotted.endswith("/" + PACKAGE_ENTRY):
        dotted = dotted[: -len(PACKAGE_ENTRY)].rstrip("/")
    return dotted.replace("/", ".")


def folder_of(
    path: str,
) -> str:
    return path.rsplit("/", 1)[0] if "/" in path else ""


def module_index(
    paths: Iterable[str],
) -> ModuleIndex:
    """Where an import name can come from in this repository: (dotted name -> path, dotted suffix -> paths)."""
    full, suffix = {}, defaultdict(list)
    for path in paths:
        dotted = dotted_name(path)
        if not dotted:
            continue
        full.setdefault(dotted, path)
        parts = dotted.split(".")
        for i in range(1, len(parts)):
            suffix[".".join(parts[i:])].append(path)
    return full, suffix


def is_import_root(
    candidate: str,
    dotted: str,
    importer: str,
) -> bool:
    """A suffix match counts when its import root (the folder the dotted name hangs from) is the importer's folder or an
    ancestor of it, or a top-level source folder such as `src` (installed-package layout)."""
    segments = candidate.split("/")
    covered = dotted.count(".") + 1 + (1 if segments[-1] == PACKAGE_ENTRY + ".py" else 0)  # `pkg`: pkg/__init__.py
    root = "/".join(segments[:-covered])
    folder = folder_of(importer)
    return root.count("/") == 0 or folder == root or folder.startswith(root + "/")


def shared_segments(
    first: str,
    second: str,
) -> int:
    """How many leading path segments two repository paths share."""
    count = 0
    for mine, theirs in zip(first.split("/"), second.split("/")):
        if mine != theirs:
            break
        count += 1
    return count


def lookup(
    index: ModuleIndex,
    dotted: str,
    importer: str,
) -> Optional[str]:
    full, suffix = index
    if dotted in full:
        return full[dotted]
    candidates = [c for c in suffix.get(dotted, ()) if is_import_root(c, dotted, importer)]
    if not candidates:
        return None
    return max(candidates, key=lambda candidate: (shared_segments(importer, candidate), -len(candidate)))


def resolve_relative(
    index: ModuleIndex,
    importer: str,
    module: str,
    level: int,
    names: tuple[str, ...],
) -> set[str]:
    """The repository files a relative import reaches: exactly, against the importer's package."""
    full, _ = index
    package = folder_of(importer).split("/") if folder_of(importer) else []
    package = package[: max(len(package) - (level - 1), 0)]
    base = ".".join(package + (module.split(".") if module else []))
    out, unresolved = set(), False
    for name in names:
        hit = full.get(base + "." + name if base else name)
        if hit:
            out.add(hit)
        else:
            unresolved = True
    if (unresolved or not names) and base in full:
        out.add(full[base])
    return out


def resolve(
    index: ModuleIndex,
    importer: str,
    module: str,
    level: int,
    names: tuple[str, ...],
) -> set[str]:
    """The repository files an import of `importer` reaches."""
    if level:
        return resolve_relative(index, importer, module, level, names)
    full, _ = index
    top = module.split(".")[0]
    out = set()
    if top in STDLIB and top not in full:
        return out
    unresolved = False
    for name in names:
        hit = lookup(index, module + "." + name, importer)
        if hit:
            out.add(hit)
        else:
            unresolved = True
    if unresolved or not names:
        hit = lookup(index, module, importer)
        if hit:
            out.add(hit)
    return out


class PythonGateway(SourceLanguage):
    def language(
        self,
    ) -> Language:
        return Language.PYTHON

    def is_source(
        self,
        path: str,
    ) -> bool:
        return path.endswith(".py") and not GENERATED.search("/" + path)

    def generated(
        self,
        text: str,
    ) -> bool:
        return False

    def is_manifest(
        self,
        path: str,
    ) -> bool:
        return False

    def loc(
        self,
        text: str,
    ) -> int:
        return sum(1 for line in text.splitlines() if line.strip() and not line.strip().startswith("#"))

    def test_loc(
        self,
        text: str,
    ) -> int:
        return 0

    def stats(
        self,
        text: str,
    ) -> Optional[SourceStats]:
        tree = parse(text)
        if tree is None:
            return None
        stats = SourceStats()
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                end = getattr(node, "end_lineno", node.lineno)
                stats.funcs.append((end - node.lineno + 1, complexity(node)))
                stats.typed += 1 if fully_typed(node) else 0
            elif isinstance(node, ast.ExceptHandler):
                count_handler(stats, node)
        return stats

    def effects(
        self,
        text: str,
    ) -> dict[str, tuple[int, int]]:
        return write_calls(text, PYTHON_WRITES)

    def syntax(
        self,
        text: str,
    ) -> FileSyntax:
        tree = parse(text)
        if tree is None:
            return FileSyntax()
        imports, refs = imports_and_names(tree)
        return FileSyntax(
            defs=tuple(qualified_definitions(tree)),
            imports=tuple(imports),
            refs=frozenset(refs),
        )

    def links(
        self,
        syntax: dict[str, FileSyntax],
        manifests: dict[str, str],
    ) -> dict[str, set[str]]:
        index, out = module_index(syntax), {}
        for path, file_syntax in syntax.items():
            reached = set()
            for module, level, names in file_syntax.imports:
                reached |= resolve(index, path, module, level, names)
            reached.discard(path)
            if reached:
                out[path] = reached
        return out

    def reexports(
        self,
        path: str,
    ) -> bool:
        return path.rsplit("/", 1)[-1] == PACKAGE_ENTRY + ".py"
