"""What the tree-sitter languages share: parsing source text, walking its tree, and counting the lines of code of a
language whose comments are `//` and `/* */`."""

from collections.abc import Iterator
from typing import Optional

import tree_sitter

BOOLEAN_OPERATORS = frozenset({"&&", "||"})  # each adds a path, as a branch does


def parse(
    grammar: tree_sitter.Language,
    text: str,
) -> Optional[tree_sitter.Node]:
    """The syntax tree of a source file; None when it has errors."""
    parser = tree_sitter.Parser(
        grammar,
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


def code_lines(
    text: str,
) -> int:
    """Lines that are neither blank nor only a `//` or `/* */` comment."""
    count, in_comment = 0, False
    for line in (raw.strip() for raw in text.splitlines()):
        if in_comment:
            in_comment, line = "*/" not in line, line.partition("*/")[2].strip()
        while line.startswith("/*") and not in_comment:
            in_comment, line = "*/" not in line, line.partition("*/")[2].strip()
        count += 1 if line and not in_comment and not line.startswith("//") else 0
    return count
