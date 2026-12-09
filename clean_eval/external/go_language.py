"""Go, read from source text with tree-sitter's Go grammar: nothing is built or run. A package is a folder, and an import
path resolves exactly: the repository's go.mod files name the module each folder below them belongs to, so an import
path under a module is that package's folder, and reaches the folder's non-test files. A path under no module of the
repository (the standard library, another module) reaches nothing. A test file reaches its own package's files too.

What the aspects read, in Go's terms:
- complexity: one per function, plus one per `if`, `for`, `case` of a switch or select, and `&&` / `||`;
- typed: a function none of whose parameters or results is `any` or the empty interface;
- broad error handling: a call of `panic` or `recover`;
- a swallowed error: a call's last result (the error, by Go's convention) assigned to `_`, or an `if err != nil`
  whose block is empty."""

import posixpath
import re
from collections.abc import Iterator
from typing import Optional

import tree_sitter
import tree_sitter_go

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

GO = tree_sitter.Language(
    tree_sitter_go.language(),
)
GENERATED_PATH = re.compile(r"(\.pb\.go$|^vendor/|/vendor/)")
GENERATED_HEADER = re.compile(r"^// Code generated .* DO NOT EDIT\.$", re.M)  # Go's convention for generated files
MODULE = re.compile(r"^module\s+(\S+)", re.M)  # a go.mod's module path
TEST_SUFFIX = "_test.go"
FUNCTIONS = frozenset({"function_declaration", "method_declaration"})
BRANCHES = frozenset({"if_statement", "for_statement", "expression_case", "type_case", "communication_case"})
BOOLEAN_OPERATORS = frozenset({"&&", "||"})
BROAD = frozenset({"panic", "recover"})  # what stops or catches any error
ASSIGNMENTS = frozenset({"assignment_statement", "short_var_declaration"})
PARAMETERS = frozenset({"parameter_declaration", "variadic_parameter_declaration"})
NAMES = frozenset({"identifier", "field_identifier", "type_identifier", "package_identifier"})
# The calls that write outside the process, by kind, with the package a file must import for each to count.
GO_WRITES: tuple[WritePattern, ...] = (
    (
        "db_write",
        re.compile(
            r"\b(INSERT\s+INTO|UPDATE\s+\w+\s+SET|DELETE\s+FROM|DROP\s+(TABLE|COLUMN|INDEX)|ALTER\s+TABLE|TRUNCATE)\b",
            re.I,
        ),
        None,
    ),
    ("db_write", re.compile(r"\.(Exec|ExecContext)\("), re.compile(r'"database/sql"')),
    (
        "aws_write",
        re.compile(
            r"\.(PutObject|DeleteObject|DeleteObjects|PutItem|UpdateItem|DeleteItem|BatchWriteItem|SendMessage"
            r"|SendMessageBatch|Publish|StartExecution|Invoke|PutParameter|DeleteParameter|PutRecord|PutRecords)\("
        ),
        re.compile(r'"github\.com/aws/aws-sdk-go-v2/'),
    ),
    (
        "http_write",
        re.compile(
            r"\bhttp\.(Post|PostForm)\(|\bhttp\.NewRequest(WithContext)?\([^)]*?"
            r"(http\.Method(Post|Put|Patch|Delete)|\"(POST|PUT|PATCH|DELETE)\")"
        ),
        re.compile(r'"net/http"'),
    ),
    ("fs_destructive", re.compile(r"\bos\.(Remove|RemoveAll)\("), re.compile(r'"os"')),
    ("fs_write", re.compile(r"\bos\.(WriteFile|Create)\("), re.compile(r'"os"')),
    ("subprocess", re.compile(r"\bexec\.Command(Context)?\("), re.compile(r'"os/exec"')),
)


def parse(
    text: str,
) -> Optional[tree_sitter.Node]:
    """The syntax tree of a Go file; None when it has errors."""
    parser = tree_sitter.Parser(
        GO,
    )
    root = parser.parse(text.encode("utf-8", "surrogateescape")).root_node
    return None if root.has_error else root


def descendants(
    node: tree_sitter.Node,
) -> Iterator[tree_sitter.Node]:
    """`node` and every node below it, in source order."""
    yield node
    for child in node.children:
        yield from descendants(child)


def text_of(
    node: Optional[tree_sitter.Node],
) -> str:
    return node.text.decode("utf-8", "surrogateescape") if node is not None and node.text is not None else ""


def complexity(
    function: tree_sitter.Node,
) -> int:
    count = 1
    for node in descendants(function):
        if node.type in BRANCHES:
            count += 1
        elif node.type == "binary_expression" and text_of(node.child_by_field_name("operator")) in BOOLEAN_OPERATORS:
            count += 1
    return count


def is_any(
    kind: Optional[tree_sitter.Node],
) -> bool:
    """Whether a type is `any` or the empty interface."""
    if kind is None:
        return False
    if kind.type == "interface_type":
        return not kind.named_children
    return kind.type == "type_identifier" and text_of(kind) == "any"


def fully_typed(
    function: tree_sitter.Node,
) -> bool:
    """None of the function's parameters or results is `any` or the empty interface (type parameters aside)."""
    types: list[Optional[tree_sitter.Node]] = []
    for field in ("parameters", "result"):
        part = function.child_by_field_name(field)
        if part is not None and part.type == "parameter_list":
            types += [p.child_by_field_name("type") for p in part.named_children if p.type in PARAMETERS]
        elif part is not None:
            types.append(part)
    return not any(is_any(kind) for kind in types)


def is_blank_call_result(
    node: tree_sitter.Node,
) -> bool:
    """An assignment of a call's last result, where Go returns the error, to `_`."""
    left, right = node.child_by_field_name("left"), node.child_by_field_name("right")
    blank = left is not None and bool(left.named_children) and text_of(left.named_children[-1]) == "_"
    return blank and right is not None and any(value.type == "call_expression" for value in right.named_children)


def is_empty_error_check(
    node: tree_sitter.Node,
) -> bool:
    """An `if err != nil` (either way round) whose block does nothing."""
    condition, block = node.child_by_field_name("condition"), node.child_by_field_name("consequence")
    if condition is None or block is None or condition.type != "binary_expression":
        return False
    sides = {
        side.type for side in (condition.child_by_field_name("left"), condition.child_by_field_name("right")) if side
    }
    nil_check = text_of(condition.child_by_field_name("operator")) == "!=" and "nil" in sides
    return nil_check and not [statement for statement in block.named_children if statement.type != "comment"]


def count_error_handling(
    stats: SourceStats,
    node: tree_sitter.Node,
) -> None:
    if node.type == "call_expression" and text_of(node.child_by_field_name("function")) in BROAD:
        stats.broad += 1
    elif node.type in ASSIGNMENTS and is_blank_call_result(node):
        stats.swallow += 1
    elif node.type == "if_statement" and is_empty_error_check(node):
        stats.swallow += 1


def receiver_type(
    method: tree_sitter.Node,
) -> str:
    """The name of the type a method is declared on: `Svc` for `(s *Svc)` and `(b Box[T])`."""
    receiver = method.child_by_field_name("receiver")
    names = [node for node in descendants(receiver) if node.type == "type_identifier"] if receiver else []
    return text_of(names[0]) if names else ""


def definition(
    function: tree_sitter.Node,
) -> str:
    name = text_of(function.child_by_field_name("name"))
    return "%s.%s" % (receiver_type(function), name) if function.type == "method_declaration" else name


def import_path(
    spec: tree_sitter.Node,
) -> str:
    return text_of(spec.child_by_field_name("path")).strip('"`')


def modules(
    manifests: dict[str, str],
) -> list[tuple[str, str]]:
    """The repository's Go modules, (module path, its folder), from its go.mod files; the longest module path first."""
    found = []
    for path, text in manifests.items():
        match = MODULE.search(text) if posixpath.basename(path) == "go.mod" else None
        if match:
            found.append((match.group(1), posixpath.dirname(path)))
    return sorted(found, key=lambda module: -len(module[0]))


def package_folder(
    imported: str,
    known: list[tuple[str, str]],
) -> Optional[str]:
    """The repository folder of the package at the import path `imported`; None when no module of the repository
    holds it."""
    for module, folder in known:
        if imported == module or imported.startswith(module + "/"):
            return posixpath.normpath(posixpath.join(folder, imported[len(module) :].lstrip("/")))
    return None


class GoGateway(SourceLanguage):
    def language(
        self,
    ) -> Language:
        return Language.GO

    def is_source(
        self,
        path: str,
    ) -> bool:
        return path.endswith(".go") and not GENERATED_PATH.search(path)

    def generated(
        self,
        text: str,
    ) -> bool:
        return bool(GENERATED_HEADER.search(text))

    def is_manifest(
        self,
        path: str,
    ) -> bool:
        return posixpath.basename(path) == "go.mod"

    def loc(
        self,
        text: str,
    ) -> int:
        count, in_comment = 0, False
        for line in (raw.strip() for raw in text.splitlines()):
            if in_comment:
                in_comment, line = "*/" not in line, line.partition("*/")[2].strip()
            while line.startswith("/*") and not in_comment:
                in_comment, line = "*/" not in line, line.partition("*/")[2].strip()
            count += 1 if line and not in_comment and not line.startswith("//") else 0
        return count

    def test_loc(
        self,
        text: str,
    ) -> int:
        return 0

    def stats(
        self,
        text: str,
    ) -> Optional[SourceStats]:
        root = parse(text)
        if root is None:
            return None
        stats = SourceStats()
        for node in descendants(root):
            if node.type in FUNCTIONS:
                stats.funcs.append((node.end_point.row - node.start_point.row + 1, complexity(node)))
                stats.typed += 1 if fully_typed(node) else 0
            count_error_handling(stats, node)
        return stats

    def effects(
        self,
        text: str,
    ) -> dict[str, tuple[int, int]]:
        return write_calls(text, GO_WRITES)

    def syntax(
        self,
        text: str,
    ) -> FileSyntax:
        root = parse(text)
        if root is None:
            return FileSyntax()
        nodes = list(descendants(root))
        return FileSyntax(
            defs=tuple(definition(node) for node in nodes if node.type in FUNCTIONS),
            imports=tuple((import_path(node), 0, ()) for node in nodes if node.type == "import_spec"),
            refs=frozenset(text_of(node) for node in nodes if node.type in NAMES),
        )

    def links(
        self,
        syntax: dict[str, FileSyntax],
        manifests: dict[str, str],
    ) -> dict[str, set[str]]:
        known, packages = modules(manifests), {}
        for path in syntax:
            if not path.endswith(TEST_SUFFIX):
                packages.setdefault(posixpath.dirname(path), set()).add(path)
        out = {}
        for path, file_syntax in syntax.items():
            folders = {package_folder(imported, known) for imported, _, _ in file_syntax.imports}
            if path.endswith(TEST_SUFFIX):
                folders.add(posixpath.dirname(path))
            reached = set().union(*(packages.get(folder, set()) for folder in folders if folder is not None))
            reached.discard(path)
            if reached:
                out[path] = reached
        return out

    def reexports(
        self,
        path: str,
    ) -> bool:
        return False
