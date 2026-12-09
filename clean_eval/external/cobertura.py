"""The coverage report: the line coverage a working tree's tests measured. It is the use cases' CoverageReport
interface, and reads through the FileSystem gateway: the report is read as text, from the path it is given or found at
the working tree's root or one level below it (coverage.xml, then Go's coverage.out and cover.out), never through a
symlink. A report is Cobertura's XML (as coverage.py, pytest-cov, cargo-llvm-cov and cargo-tarpaulin write it), or Go's coverage profile, told apart by
its content: coverprofile.py reads the profile.

In Cobertura's report, a class's `filename` is relative to one of the report's `<source>` folders, not to the repository: `--cov=src` names
src/pkg/x.py `pkg/x.py` under the source `<repo>/src`. And a `<source>` is an absolute path of the machine that ran the
tests, which may not be this one. So each file is mapped to the first repository path that holds it: the source's
place in the working tree, else the source's trailing folders (the report came from another machine), else the
filename as it is. An absolute `filename` is mapped the same way, its folder taken as its source."""

import posixpath
import re
from typing import Optional

from clean_eval.domain.errors import MissingCoverageReport
from clean_eval.domain.rating import LineCoverage
from clean_eval.external import coverprofile
from clean_eval.use_cases.interfaces import (
    CoverageReport,
    FileSystem,
)

CLASS = re.compile(r'<class [^>]*filename="([^"]+)"[^>]*line-rate="([0-9.]+)"')  # a source file's line rate
SOURCE = re.compile(r"<source>([^<]*)</source>")  # a folder the report's filenames are relative to
REPORT_NAMES = ("coverage.xml", "coverage.out", "cover.out")


def posix(
    path: str,
) -> str:
    return path.strip().replace("\\", "/")


def found_report(
    fs: FileSystem,
    root: str,
) -> Optional[str]:
    """The first report of REPORT_NAMES at `root`, else one level below it; never a symlink, which could point outside
    the working tree."""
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
    """The repository paths `filename` may be, most likely first: under each source's place in the tree, else under
    the source's trailing folders, longest first; then `filename` itself. None leaves the tree."""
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
        self.fs = fs  # finds and reads the report, and checks which files it names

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
