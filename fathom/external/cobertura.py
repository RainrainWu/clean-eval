"""The coverage report, Cobertura XML or a Go profile: the line rate of each file of the working tree."""

import posixpath
import re
from typing import Optional

from fathom.domain.errors import MissingCoverageReport
from fathom.domain.rating import LineCoverage
from fathom.external import coverprofile
from fathom.use_cases.interfaces import (
    CoverageReport,
    FileSystem,
)

CLASS = re.compile(r'<class [^>]*filename="([^"]+)"[^>]*line-rate="([0-9.]+)"')
SOURCE = re.compile(r"<source>([^<]*)</source>")
REPORT_NAMES = ("coverage.xml", "coverage.out", "cover.out")


def posix(
    path: str,
) -> str:
    return path.strip().replace("\\", "/")


def found_report(
    fs: FileSystem,
    root: str,
) -> Optional[str]:
    """The first report of REPORT_NAMES at `root`, else one level below it, never a symlink."""
    for name in REPORT_NAMES:
        for report in fs.glob(root, name) + fs.glob(root, "*/" + name):
            if not fs.is_link(report):
                return report
    return None


def given_report(
    fs: FileSystem,
    root: str,
    report: str,
) -> str:
    """The path of `report` (relative to `root`), when it is a file inside `root` and not a symlink."""
    path = fs.join(root, report)
    inside = fs.relative(fs.real_path(path), fs.real_path(root))
    if fs.is_link(path) or not fs.is_file(path) or inside == ".." or inside.startswith("../"):
        raise MissingCoverageReport(
            "coverage report %s: not a file of the working tree" % report,
        )
    return path


def source_in_tree(
    root: str,
    source: str,
) -> Optional[str]:
    """Where the folder `source` is in the working tree `root`, relative to it; None when it is outside."""
    source, root = posixpath.normpath(posix(source)), posixpath.normpath(posix(root))
    if source == root:
        return "."
    return source[len(root) + 1 :] if source.startswith(root + "/") else None


def candidates(
    root: str,
    sources: list[str],
    filename: str,
) -> list[str]:
    """The repository paths `filename` may be, most likely first; none leaves the tree."""
    # A <source> is an absolute path on the machine that ran the tests, which may not be this one.
    out = []
    for source in sources:
        place = source_in_tree(root, source)
        if place is not None:
            out.append(posixpath.join(place, filename))
            continue
        folders = [folder for folder in posix(source).split("/") if folder]
        out += [posixpath.join(*folders[start:], filename) for start in range(len(folders))]
    out.append(filename)
    paths = [posixpath.normpath(path) for path in out]
    return [path for path in paths if not path.startswith(("../", "/")) and path != ".."]


def repository_path(
    fs: FileSystem,
    root: str,
    sources: list[str],
    filename: str,
) -> Optional[str]:
    """The first of `filename`'s candidates that is a file of the working tree (not a symlink); None when none is."""
    for path in candidates(root, sources, posix(filename)):
        full = fs.join(root, path)
        if fs.is_file(full) and not fs.is_link(full):
            return path
    return None


def cobertura_rates(
    fs: FileSystem,
    root: str,
    text: str,
) -> dict[str, float]:
    """{repository path: line rate} of the files of the working tree `root` that the Cobertura report `text` names."""
    sources = SOURCE.findall(text)
    rates = {}
    for match in CLASS.finditer(text):
        filename = posix(match.group(1))
        if posixpath.isabs(filename):
            folder, filename = posixpath.split(filename)
            found = repository_path(fs, root, [folder], filename)
        else:
            found = repository_path(fs, root, sources, filename)
        if found is not None:
            rates.setdefault(found, float(match.group(2)))
    return rates


class CoberturaGateway(CoverageReport):
    def __init__(
        self,
        fs: FileSystem,
    ) -> None:
        self.fs = fs

    def line_rates(
        self,
        root: str,
        report: Optional[str] = None,
    ) -> LineCoverage:
        fs = self.fs
        path = given_report(fs, root, report) if report else found_report(fs, root)
        if path is None:
            return LineCoverage()
        text = fs.read_text(path)
        if coverprofile.is_profile(text):
            rates = coverprofile.line_rates(fs, root, text)
        else:
            rates = cobertura_rates(fs, root, text)
        return LineCoverage(
            report=fs.relative(path, root),
            line_rates=rates,
        )
