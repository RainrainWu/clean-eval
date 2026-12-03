"""The files of a run, through the FileSystem interface: JSON, the policy overrides and the review rules a checkout
keeps, the rated heat map, a reviewer's judgement, and the agent's output CI trusts."""

import json
from collections.abc import Mapping
from typing import (
    Optional,
    Union,
)

from pydantic import (
    BaseModel,
    ValidationError,
)
from pydantic_core import to_jsonable_python

from clean_eval.domain.errors import (
    HeatmapError,
    InvalidOutput,
    InvalidRequest,
)
from clean_eval.domain.policy import (
    REPO_POLICY,
    REPO_REVIEW,
    REPO_RULE_PACKS,
    Policy,
)
from clean_eval.domain.rating import (
    Heatmap,
    Judgement,
)
from clean_eval.domain.retro import RetroResult
from clean_eval.domain.review import (
    Review,
    RuleSelection,
    Secrets,
)
from clean_eval.use_cases.interfaces import FileSystem
from clean_eval.use_cases.rules.review import (
    is_rule_pack,
    rules_in_force,
    sanitize_report,
)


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


def write_json(
    fs: FileSystem,
    path: str,
    obj: object,
) -> None:
    """Write models (or plain data holding them) as JSON."""
    fs.write_text(path, json.dumps(to_jsonable_python(obj), indent=2))


def load_policy(
    fs: FileSystem,
    repo_root: Optional[str] = None,
    path: Optional[str] = None,
) -> tuple[Policy, str]:
    """(Policy, source): `path`, else <repo>/.clean-eval/risk-model.json when present, else the defaults."""
    if path:
        return Policy.from_text(fs.read_text(path), path), path
    local = fs.join(repo_root or ".", REPO_POLICY)
    if fs.is_file(local) and not fs.is_link(local):
        return Policy.from_text(fs.read_text(local), REPO_POLICY), REPO_POLICY
    return Policy(), "clean-eval default"


def rule_packs_in(
    fs: FileSystem,
    folder: str,
) -> dict[str, str]:
    """{file name: text} of the rule packs in `folder` (<name>.md). Symlinks are skipped: one could point outside the
    checkout."""
    if fs.is_link(folder) or not fs.is_dir(folder):
        return {}
    names = [fs.name(path) for path in fs.glob(folder, "*.md")]
    return {
        name: fs.read_text(fs.join(folder, name))
        for name in names
        if is_rule_pack(name) and fs.is_file(fs.join(folder, name)) and not fs.is_link(fs.join(folder, name))
    }


def selection_in(
    fs: FileSystem,
    workspace: str,
) -> tuple[RuleSelection, Optional[str]]:
    """The rule selection the checkout `workspace` keeps (.clean-eval/review.json), else every rule, and a note when the
    file is invalid: it is ignored then, as at a commit."""
    path = fs.join(workspace, REPO_REVIEW)
    if fs.is_link(path) or not fs.is_file(path):
        return RuleSelection(), None
    try:
        return RuleSelection.model_validate_json(fs.read_text(path)), None
    except ValidationError as error:
        return RuleSelection(), "ignored %s: %s" % (REPO_REVIEW, InvalidRequest.from_validation(error))


def rules_in(
    fs: FileSystem,
    workspace: str,
    default_packs: Mapping[str, str],
) -> tuple[str, list[str]]:
    """The review rules in force in the checkout `workspace`, as one text: clean-eval's packs `default_packs` with the
    checkout's own over them, keeping the rules its review.json selects (rules_in_force); and notes on them."""
    selection, note = selection_in(fs, workspace)
    rules, notes = rules_in_force(default_packs, rule_packs_in(fs, fs.join(workspace, REPO_RULE_PACKS)), selection)
    return rules, ([note] if note else []) + notes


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


# What judging a malformed agent output (or edit) can raise: it then counts as invalid and is restored, never a crash.
JUDGING_ERRORS = (HeatmapError, ArithmeticError, ValueError, KeyError, TypeError, AttributeError)


def invalid(
    error: Exception,
    suffix: str = "",
) -> InvalidOutput:
    """The InvalidOutput that a failure to judge the CI agent's output becomes."""
    if isinstance(error, ValidationError):
        return InvalidOutput(
            str(InvalidOutput.from_validation(error)) + suffix,
        )
    return InvalidOutput(
        (str(error) if isinstance(error, HeatmapError) else "%s: %s" % (type(error).__name__, error)) + suffix
    )


def validated[M: BaseModel](
    model: type[M],
    fs: FileSystem,
    folder: str,
    name: str,
) -> M:
    """`name` in `folder`, validated as `model`; InvalidOutput says which file and what is wrong."""
    try:
        return model.model_validate(read_json(fs, fs.join(folder, name)))
    except ValidationError as e:
        raise InvalidOutput.from_validation(e, name)


def write_run_output(
    fs: FileSystem,
    out: str,
    report_path: str,
    result: Optional[Union[Review, RetroResult]],
    secrets: Secrets,
) -> None:
    """report.md (`report_path` redacted, or a note that there is none) and, when there is a result, result.json into
    `out`. The result counts the report's redactions too."""
    report, n = sanitize_report(fs.read_text(report_path) if fs.exists(report_path) else "_no report written_", secrets)
    fs.write_text(fs.join(out, "report.md"), report)
    if result is not None:
        result.redactions += n
        write_json(fs, fs.join(out, "result.json"), result)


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
