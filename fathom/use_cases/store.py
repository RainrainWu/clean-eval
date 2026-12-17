"""The files of a run, through the FileSystem interface: JSON, the policy overrides a checkout keeps, the rated heat
map, a reviewer's judgement, and the report a CI run writes out."""

import json
from typing import Optional

from pydantic import ValidationError

from fathom.domain.errors import HeatmapError
from fathom.domain.policy import (
    REPO_POLICY,
    Policy,
)
from fathom.domain.rating import (
    Heatmap,
    Judgement,
)
from fathom.domain.run import Secrets
from fathom.use_cases.interfaces import FileSystem
from fathom.use_cases.rules.run import sanitize_report


def read_json(
    fs: FileSystem,
    path: str,
) -> object:
    """The parsed JSON file (to validate before use); HeatmapError when it can't be read or parsed."""
    try:
        return json.loads(fs.read_text(path))
    except ValueError as e:
        raise HeatmapError(
            "cannot read %s: %s" % (path, e),
        )


def load_policy(
    fs: FileSystem,
    repo_root: Optional[str] = None,
    path: Optional[str] = None,
) -> tuple[Policy, str]:
    """(Policy, source): `path`, else <repo>/.fathom/risk-model.json when present, else the defaults."""
    if path:
        return Policy.from_text(fs.read_text(path), path), path
    local = fs.join(repo_root or ".", REPO_POLICY)
    if fs.is_file(local) and not fs.is_link(local):
        return Policy.from_text(fs.read_text(local), REPO_POLICY), REPO_POLICY
    return Policy(), "fathom default"


def save_heatmap(
    fs: FileSystem,
    heatmap: Heatmap,
    path: str,
) -> None:
    fs.write_text(path, heatmap.model_dump_json(indent=1))


def load_heatmap(
    fs: FileSystem,
    path: str,
) -> Heatmap:
    try:
        return Heatmap.model_validate_json(fs.read_text(path))
    except ValidationError as e:
        raise HeatmapError.from_validation(e, "%s is not a heat map" % path)


def load_judgement(
    fs: FileSystem,
    path: str,
) -> Judgement:
    """The levels in a judgement file; entries that don't validate are dropped (see Judgement)."""
    return Judgement.model_validate(read_json(fs, path))


def write_run_output(
    fs: FileSystem,
    out: str,
    report_path: str,
    secrets: Secrets,
) -> None:
    """report.md into `out`: `report_path` redacted, or a note that there is none."""
    report, _ = sanitize_report(fs.read_text(report_path) if fs.exists(report_path) else "_no report written_", secrets)
    fs.write_text(fs.join(out, "report.md"), report)


def clear_path(
    fs: FileSystem,
    path: str,
) -> None:
    """Remove what is at `path`, if anything: a folder with all it holds, or a file or a symlink (never what it points
    to)."""
    if fs.is_dir(path) and not fs.is_link(path):
        fs.remove_tree(path)
    elif fs.lexists(path):
        fs.remove(path)
