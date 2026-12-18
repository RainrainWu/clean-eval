"""Go's coverage profile (`go test -coverprofile`): each file's line rate, mapped back to the repository by go.mod."""

import posixpath
import re
from typing import Optional

from fathom.use_cases.interfaces import FileSystem

MODE = re.compile(r"\Amode: \w+\s*$", re.M)
BLOCK = re.compile(r"^(.+\.go):(\d+\.\d+,\d+\.\d+) (\d+) (\d+)$", re.M)
MODULE = re.compile(r"^module\s+(\S+)", re.M)
GO_MODS = ("go.mod", "*/go.mod", "*/*/go.mod")


def is_profile(
    text: str,
) -> bool:
    return bool(MODE.match(text))


def modules(
    fs: FileSystem,
    root: str,
) -> list[tuple[str, str]]:
    """The modules of the working tree `root`, (module path, its folder relative to `root`); the longest first."""
    found = []
    for pattern in GO_MODS:
        for path in fs.glob(root, pattern):
            match = None if fs.is_link(path) else MODULE.search(fs.read_text(path))
            if match:
                found.append((match.group(1), posixpath.dirname(fs.relative(path, root).replace(fs.sep, "/"))))
    return sorted(found, key=lambda module: -len(module[0]))


def repository_file(
    imported: str,
    known: list[tuple[str, str]],
) -> Optional[str]:
    """The repository path of the file a profile names by its import path; None when no module of the tree holds it."""
    for module, folder in known:
        if imported.startswith(module + "/"):
            return posixpath.normpath(posixpath.join(folder, imported[len(module) + 1 :]))
    return None


def statements(
    text: str,
) -> dict[str, tuple[int, int]]:
    """{file's import path: (statements, covered statements)}, each block counted once."""
    # Merged profiles repeat a block; it is covered if any run covered it.
    blocks = {}
    for file, span, count, runs in BLOCK.findall(text):
        key = (file, span)
        covered = int(runs) > 0 or blocks.get(key, (0, False))[1]
        blocks[key] = (int(count), covered)
    totals = {}
    for (file, _), (count, covered) in blocks.items():
        total, hit = totals.get(file, (0, 0))
        totals[file] = (total + count, hit + (count if covered else 0))
    return totals


def line_rates(
    fs: FileSystem,
    root: str,
    text: str,
) -> dict[str, float]:
    """{repository path: line rate} of the files of the working tree `root` that the profile `text` measured."""
    known, rates = modules(fs, root), {}
    for imported, (total, hit) in statements(text).items():
        path = repository_file(imported, known)
        if path is not None and total and fs.is_file(fs.join(root, path)):
            rates[path] = hit / total
    return rates
