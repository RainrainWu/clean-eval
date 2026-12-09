"""Rust, read from source text with tree-sitter's Rust grammar: nothing is built or run.

A crate is what a Cargo.toml's package holds: its library (`src/lib.rs`, or its `[lib] path`), binaries (`src/main.rs`,
`src/bin/`), integration tests (`tests/`), examples and benches, each the root of a module tree. The tree follows the
`mod x;` declarations (`x.rs`, or `x/mod.rs`); a `#[path]` module or one a macro makes is not followed. A `use` path
that starts with `crate`, `self`, `super`, a module of the file's own, or the name of a crate of the repository reaches
the file of the longest module it names; what follows is an item in that module. Any other path is another crate's.

Test code is the items marked `#[cfg(test)]` or `#[test]`: it is not the module's code, its functions are not the
module's, and a source file whose test code names one of its functions is linked to it as its test.

What the aspects read, in Rust's terms:
- complexity: one per function, plus one per `if`, `while`, `for`, `loop`, `match` arm past the first, and `&&` / `||`;
- typed: every function (Rust types them all);
- broad error handling: `.unwrap()`, `.expect(...)` and `panic!`;
- a swallowed error: `let _ = <call>`, and an `Err(_)` arm that does nothing."""

import posixpath
import re
import tomllib
from collections.abc import Iterator
from typing import Optional

import tree_sitter
import tree_sitter_rust

from clean_eval.domain.rating import (
    FileSyntax,
    Language,
    SourceStats,
)
from clean_eval.external.syntax_tree import (
    BOOLEAN_OPERATORS,
    code_lines,
    descendants,
    parse,
    text_of,
)
from clean_eval.use_cases.interfaces import SourceLanguage
from clean_eval.use_cases.rules.analysis import (
    WritePattern,
    write_calls,
)

RUST = tree_sitter.Language(
    tree_sitter_rust.language(),
)
BUILD_PATH = re.compile(r"(^|/)target/")  # cargo's build output
GENERATED_MARK = re.compile(r"^//\s*@generated\b|^// Code generated .* DO NOT EDIT\.$", re.M)
TEST_ATTRIBUTE = re.compile(r"^#\[\s*(cfg\s*\(\s*test\s*\)|test)\s*\]$")
PATH_ATTRIBUTE = re.compile(r"^#\[\s*path\s*=")
LOOPS_AND_BRANCHES = frozenset({"if_expression", "while_expression", "for_expression", "loop_expression"})
PANICKING_METHODS = frozenset({"unwrap", "expect"})
SWALLOWED_ERROR = re.compile(r"^Err\(\s*_\s*\)$")
IDENTIFIERS = frozenset({"identifier", "field_identifier", "type_identifier"})
# The root files of a package's binaries, integration tests, examples and benches, relative to its folder.
CRATE_TARGET = re.compile(r"^(src/bin|tests|examples|benches)/[^/]+\.rs$|^(src/bin|examples)/[^/]+/main\.rs$")
ROOT_FILES = frozenset({"lib.rs", "main.rs", "mod.rs"})  # files whose modules' files are beside them
# The calls that write outside the process, by kind, with the crate a file must use for each to count.
RUST_WRITES: tuple[WritePattern, ...] = (
    (
        "db_write",
        re.compile(
            r"\b(INSERT\s+INTO|UPDATE\s+\w+\s+SET|DELETE\s+FROM|DROP\s+(TABLE|COLUMN|INDEX)|ALTER\s+TABLE|TRUNCATE)\b",
            re.I,
        ),
        None,
    ),
    ("db_write", re.compile(r"\.execute\("), re.compile(r"\b(sqlx|diesel)::")),
    (
        "aws_write",
        re.compile(
            r"\.(put_object|delete_object|delete_objects|put_item|update_item|delete_item|batch_write_item"
            r"|send_message|send_message_batch|publish|start_execution|invoke|put_parameter|delete_parameter"
            r"|put_record|put_records)\(\)"
        ),
        re.compile(r"\baws_sdk_\w+"),
    ),
    ("http_write", re.compile(r"\.(post|put|patch|delete)\("), re.compile(r"\breqwest\b")),
    ("fs_destructive", re.compile(r"\bfs::(remove_file|remove_dir|remove_dir_all)\("), None),
    ("fs_write", re.compile(r"\bfs::(write|create_dir|create_dir_all|rename|copy)\(|\bFile::create\("), None),
    ("subprocess", re.compile(r"\bCommand::new\("), re.compile(r"\b(std|tokio)::process\b")),
    ("unsafe", re.compile(r"\bunsafe\s*\{"), None),
)


def attributes(
    item: tree_sitter.Node,
) -> list[str]:
    """The attributes written just before an item, as their text."""
    found, sibling = [], item.prev_named_sibling
    while sibling is not None and sibling.type == "attribute_item":
        found.append(re.sub(r"\s+", "", text_of(sibling)))
        sibling = sibling.prev_named_sibling
    return found


def is_test_item(
    node: tree_sitter.Node,
) -> bool:
    return node.type in ("mod_item", "function_item") and any(TEST_ATTRIBUTE.match(a) for a in attributes(node))


def code_nodes(
    node: tree_sitter.Node,
) -> Iterator[tree_sitter.Node]:
    """`node` and every node below it, in source order, test code left out."""
    if is_test_item(node):
        return
    yield node
    for child in node.children:
        yield from code_nodes(child)


def test_items(
    root: tree_sitter.Node,
) -> list[tree_sitter.Node]:
    """The outermost items of test code."""
    return [node for node in descendants(root) if is_test_item(node) and not enclosed_in_test(node)]


def enclosed_in_test(
    node: tree_sitter.Node,
) -> bool:
    parent = node.parent
    while parent is not None and not is_test_item(parent):
        parent = parent.parent
    return parent is not None


def complexity(
    function: tree_sitter.Node,
) -> int:
    count = 1
    for node in descendants(function):
        if node.type in LOOPS_AND_BRANCHES:
            count += 1
        elif node.type == "match_block":
            count += max(len([arm for arm in node.named_children if arm.type == "match_arm"]) - 1, 0)
        elif node.type == "binary_expression" and text_of(node.child_by_field_name("operator")) in BOOLEAN_OPERATORS:
            count += 1
    return count


def is_broad(
    node: tree_sitter.Node,
) -> bool:
    """A call that panics on any error: `.unwrap()`, `.expect(...)` or `panic!`."""
    if node.type == "macro_invocation":
        return text_of(node.child_by_field_name("macro")) == "panic"
    callee = node.child_by_field_name("function") if node.type == "call_expression" else None
    return (
        callee is not None
        and callee.type == "field_expression"
        and (text_of(callee.child_by_field_name("field")) in PANICKING_METHODS)
    )


def is_swallowed(
    node: tree_sitter.Node,
) -> bool:
    """`let _ = <call>`, or an `Err(_)` arm whose block does nothing."""
    if node.type == "let_declaration":
        value = node.child_by_field_name("value")
        calls = value is not None and any(part.type == "call_expression" for part in descendants(value))
        return text_of(node.child_by_field_name("pattern")) == "_" and calls
    if node.type != "match_arm":
        return False
    value = node.child_by_field_name("value")
    empty = (
        value is not None and value.type == "block" and not [s for s in value.named_children if "comment" not in s.type]
    )
    return empty and bool(SWALLOWED_ERROR.match(re.sub(r"\s+", "", text_of(node.child_by_field_name("pattern")))))


def definition(
    function: tree_sitter.Node,
) -> str:
    """A function's name, qualified by the type an `impl` or the trait it is in is for: `Type.method`."""
    name = text_of(function.child_by_field_name("name"))
    owner = function.parent.parent if function.parent is not None else None
    if owner is None or owner.type not in ("impl_item", "trait_item"):
        return name
    field = owner.child_by_field_name("type" if owner.type == "impl_item" else "name")
    types = [node for node in descendants(field) if node.type == "type_identifier"] if field else []
    return "%s.%s" % (text_of(types[0]), name) if types else name


def use_paths(
    node: tree_sitter.Node,
    prefix: str,
) -> Iterator[str]:
    """The paths a `use` tree names, as `a::b::c`; a glob names its module, and `self` in a list the list's path."""
    if node.type == "scoped_use_list":
        path, items = text_of(node.child_by_field_name("path")), node.child_by_field_name("list")
        for child in items.named_children if items is not None else ():
            yield from use_paths(child, prefix + path + "::")
    elif node.type == "use_list":
        for child in node.named_children:
            yield from use_paths(child, prefix)
    elif node.type == "use_as_clause":
        yield prefix + text_of(node.child_by_field_name("path"))
    elif node.type == "use_wildcard":
        yield (prefix + text_of(node).removesuffix("*")).removesuffix("::")
    elif node.type == "self":
        yield prefix.removesuffix("::")
    elif node.type != "attribute_item":
        yield prefix + text_of(node)


def inline_modules(
    node: tree_sitter.Node,
) -> list[str]:
    """The names of the inline modules (`mod x { ... }`) around a node, outermost first."""
    names, parent = [], node.parent
    while parent is not None:
        if parent.type == "mod_item":
            names.insert(0, text_of(parent.child_by_field_name("name")))
        parent = parent.parent
    return names


def file_relative(
    path: str,
    enclosing: list[str],
) -> str:
    """A `use` path inside the inline modules `enclosing`, made relative to the file's own module: `self::...` or
    `super::...` (up from the file's module), else as written."""
    segments = path.split("::")
    if segments[0] not in ("self", "super"):
        return path
    stack = list(enclosing)
    if segments[0] == "self":
        segments = segments[1:]
    while segments and segments[0] == "super" and stack:
        stack.pop()
        segments = segments[1:]
    if segments and segments[0] == "super":
        return "::".join(segments)
    return "::".join(["self", *stack, *segments])


def imports_of(
    root: tree_sitter.Node,
) -> tuple[tuple[str, int, tuple[str, ...]], ...]:
    found = []
    for node in descendants(root):
        argument = node.child_by_field_name("argument") if node.type == "use_declaration" else None
        if argument is not None:
            enclosing = inline_modules(node)
            found += [(file_relative(path, enclosing), 0, ()) for path in use_paths(argument, "")]
    return tuple(found)


def declared_modules(
    root: tree_sitter.Node,
) -> tuple[str, ...]:
    """The modules the file declares in files of their own (`mod x;`, `inner::x` inside `mod inner { ... }`), those with
    a `#[path]` left out."""
    found = []
    for node in code_nodes(root):
        if node.type == "mod_item" and node.child_by_field_name("body") is None:
            if not any(PATH_ATTRIBUTE.match(a) for a in attributes(node)):
                found.append("::".join([*inline_modules(node), text_of(node.child_by_field_name("name"))]))
    return tuple(found)


# A package of the repository's: (its name as code writes it, its library's file, the root files of its crates).
type Crate = tuple[str, str, list[str]]


def manifest_of(
    text: str,
) -> dict:
    try:
        return tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        return {}


def in_folder(
    folder: str,
    path: str,
) -> str:
    return posixpath.normpath(posixpath.join(folder, path))


def crate_roots(
    folder: str,
    manifest: dict,
    files: list[str],
) -> tuple[str, list[str]]:
    """A package's library file and every root file of its crates, among the crate's `files`."""
    library = in_folder(folder, str(manifest.get("lib", {}).get("path", "src/lib.rs")))
    bins = [b for b in manifest.get("bin", []) if isinstance(b, dict) and "path" in b]
    named = {library, in_folder(folder, "src/main.rs")} | {in_folder(folder, str(b["path"])) for b in bins}
    relative = [(path, path[len(folder) + 1 :] if folder else path) for path in files]
    return library, [path for path, inside in relative if path in named or CRATE_TARGET.match(inside)]


def crates(
    manifests: dict[str, str],
    files: list[str],
) -> list[Crate]:
    """The repository's packages, from its Cargo.toml files, each with the source `files` of its folder that no nested
    package holds; the deepest folder first."""
    packages = []
    for path, text in manifests.items():
        manifest = manifest_of(text) if posixpath.basename(path) == "Cargo.toml" else {}
        package = manifest.get("package")
        if isinstance(package, dict) and isinstance(package.get("name"), str):
            packages.append((posixpath.dirname(path), package["name"].replace("-", "_"), manifest))
    packages.sort(key=lambda package: -len(package[0]))
    found, claimed = [], set()
    for folder, name, manifest in packages:
        inside = [p for p in files if p not in claimed and (not folder or p.startswith(folder + "/"))]
        claimed |= set(inside)
        found.append((name, *crate_roots(folder, manifest, inside)))
    return found


def module_tree(
    root: str,
    syntax: dict[str, tuple[str, ...]],
) -> dict[str, str]:
    """{module path: file} of the crate whose root file is `root`, from each file's declared modules (`syntax`)."""
    tree, pending = {"crate": root}, [("crate", root, True)]
    while pending:
        module, path, is_root = pending.pop()
        here = posixpath.dirname(path)
        folder = here if is_root or posixpath.basename(path) in ROOT_FILES else posixpath.join(here, stem(path))
        for declared in syntax.get(path, ()):
            parts = declared.split("::")
            base = posixpath.join(folder, *parts[:-1])
            for candidate in (posixpath.join(base, parts[-1] + ".rs"), posixpath.join(base, parts[-1], "mod.rs")):
                child = "%s::%s" % (module, declared)
                if candidate in syntax and child not in tree:
                    tree[child] = candidate
                    pending.append((child, candidate, False))
                    break
    return tree


def stem(
    path: str,
) -> str:
    return posixpath.basename(path).removesuffix(".rs")


def resolve(
    path: str,
    module: str,
    tree: dict[str, str],
    libraries: dict[str, dict[str, str]],
) -> Optional[str]:
    """The file a `use` path (as `file_relative` writes it) of a file at the module `module` of the crate `tree`
    reaches; None outside the repository."""
    segments = path.split("::")
    ups = next((i for i, segment in enumerate(segments) if segment != "super"), len(segments))
    if segments[0] == "crate":
        base, rest = "crate", segments[1:]
    elif segments[0] == "self":
        base, rest = module, segments[1:]
    elif ups:
        parts = module.split("::")
        base, rest = "::".join(parts[: max(len(parts) - ups, 1)]), segments[ups:]
    elif "%s::%s" % (module, segments[0]) in tree:
        base, rest = module, segments
    elif segments[0] in libraries:
        tree, base, rest = libraries[segments[0]], "crate", segments[1:]
    else:
        return None
    for size in range(len(rest), -1, -1):
        candidate = "::".join([base, *rest[:size]])
        if candidate in tree:
            return tree[candidate]
    return None


def module_places(
    manifests: dict[str, str],
    syntax: dict[str, FileSyntax],
) -> tuple[dict[str, tuple[dict[str, str], str]], dict[str, dict[str, str]]]:
    """Where each file of a crate's module tree is ({path: (the tree, its module path)}, a library's first), and each
    library's tree by its crate's name."""
    declared = {path: file_syntax.declares for path, file_syntax in syntax.items()}
    places, libraries = {}, {}
    for name, library, roots in crates(manifests, list(syntax)):
        for root in sorted(roots, key=lambda path: path != library):
            tree = module_tree(root, declared)
            if root == library:
                libraries[name] = tree
            for module, path in tree.items():
                places.setdefault(path, (tree, module))
    return places, libraries


class RustGateway(SourceLanguage):
    def language(
        self,
    ) -> Language:
        return Language.RUST

    def is_source(
        self,
        path: str,
    ) -> bool:
        return path.endswith(".rs") and not BUILD_PATH.search(path)

    def generated(
        self,
        text: str,
    ) -> bool:
        return bool(GENERATED_MARK.search(text))

    def is_manifest(
        self,
        path: str,
    ) -> bool:
        return posixpath.basename(path) == "Cargo.toml"

    def loc(
        self,
        text: str,
    ) -> int:
        return code_lines(text)

    def test_loc(
        self,
        text: str,
    ) -> int:
        root = parse(RUST, text)
        if root is None:
            return 0
        lines = text.splitlines()
        total = 0
        for item in test_items(root):
            first = item
            while first.prev_named_sibling is not None and first.prev_named_sibling.type == "attribute_item":
                first = first.prev_named_sibling
            total += code_lines("\n".join(lines[first.start_point.row : item.end_point.row + 1]))
        return total

    def stats(
        self,
        text: str,
    ) -> Optional[SourceStats]:
        root = parse(RUST, text)
        if root is None:
            return None
        stats = SourceStats()
        for node in code_nodes(root):
            if node.type == "function_item":
                stats.funcs.append((node.end_point.row - node.start_point.row + 1, complexity(node)))
                stats.typed += 1
            stats.broad += 1 if is_broad(node) else 0
            stats.swallow += 1 if is_swallowed(node) else 0
        return stats

    def effects(
        self,
        text: str,
    ) -> dict[str, tuple[int, int]]:
        return write_calls(text, RUST_WRITES)

    def syntax(
        self,
        text: str,
    ) -> FileSyntax:
        root = parse(RUST, text)
        if root is None:
            return FileSyntax()
        tests = [node for item in test_items(root) for node in descendants(item)]
        return FileSyntax(
            defs=tuple(definition(node) for node in code_nodes(root) if node.type == "function_item"),
            imports=imports_of(root),
            refs=frozenset(text_of(node) for node in descendants(root) if node.type in IDENTIFIERS),
            test_refs=frozenset(text_of(node) for node in tests if node.type in IDENTIFIERS),
            declares=declared_modules(root),
        )

    def links(
        self,
        syntax: dict[str, FileSyntax],
        manifests: dict[str, str],
    ) -> dict[str, set[str]]:
        places, libraries = module_places(manifests, syntax)
        out = {}
        for path, file_syntax in syntax.items():
            if path not in places:
                continue
            tree, module = places[path]
            reached = {resolve(imported, module, tree, libraries) for imported, _, _ in file_syntax.imports}
            reached = {target for target in reached if target is not None and target != path}
            if reached:
                out[path] = reached
        return out

    def reexports(
        self,
        path: str,
    ) -> bool:
        return posixpath.basename(path) in ("lib.rs", "mod.rs")
