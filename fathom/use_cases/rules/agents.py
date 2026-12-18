"""The AGENTS.md risk maps: which folders get one at a depth, each folder's rows riskiest first, and the section fathom
keeps between its markers in a folder's AGENTS.md: the folder's summary, then its table. Agents read AGENTS.md as
instructions, so a section holds only what can't carry any: a summary of plain prose (a FolderSummary), bands, numbers,
labels from the closed vocabulary and module paths that pass `SAFE_PATH`."""

import re
from collections.abc import (
    Collection,
    Mapping,
)
from typing import Optional

from pydantic import ValidationError

from fathom.domain.atlas import (
    AgentsRow,
    AgentsSection,
)
from fathom.domain.errors import HeatmapError
from fathom.domain.policy import Policy
from fathom.domain.rating import (
    FolderSummary,
    ModuleRating,
)
from fathom.use_cases.rules.atlas import (
    INDEX,
    card_link,
    card_path,
    folder_row,
)
from fathom.use_cases.rules.heatmap import band
from fathom.use_cases.rules.labels import (
    TOP_LABELS,
    driving_labels,
)

AGENTS_FILE = "AGENTS.md"
AGENTS_MARKERS = ("<!-- fathom:agents:start -->", "<!-- fathom:agents:end -->")
MARKER_LINES = tuple(re.compile("^%s$" % re.escape(marker), re.MULTILINE) for marker in AGENTS_MARKERS)
SAFE_PATH = re.compile(r"[A-Za-z0-9_()-][A-Za-z0-9._()-]*(/[A-Za-z0-9_()-][A-Za-z0-9._()-]*)*")
SAFE_DOTFILE = re.compile(r"\.[A-Za-z0-9_()-][A-Za-z0-9._()-]*")  # a segment like `.github`
MAX_PATH_LENGTH = 200
ROOT_KEY = "."  # the root folder's key in a judgement's summaries


def safe_path(
    name: str,
) -> bool:
    """Whether a module path may go into an AGENTS.md: letters, digits, `.`, `_`, `-` and parentheses in "/"-separated
    segments, none of them `.` or `..`, and no longer than MAX_PATH_LENGTH."""
    if len(name) > MAX_PATH_LENGTH:
        return False
    segments = name.split("/")
    return all(
        segment not in (".", "..")
        and (SAFE_PATH.fullmatch(segment) is not None or SAFE_DOTFILE.fullmatch(segment) is not None)
        for segment in segments
    )


def agents_depth(
    setting: str,
    policy: Policy,
) -> Optional[int]:
    """How many folder levels below the root get a risk map: the `setting` (a whole number, or `off` for none) when it
    is given, else the policy's. HeatmapError when the setting is neither."""
    value = setting.strip()
    if not value:
        return policy.agents_md_depth
    if value == "off":
        return None
    if not value.isdigit():
        raise HeatmapError(
            "agents-md-depth takes a whole number or off, not %r" % value,
        )
    return int(value)


def folder_level(
    folder: str,
) -> int:
    """How many folders below the repository's root `folder` is: 0 for the root ("")."""
    return folder.count("/") + 1 if folder else 0


def ancestor_folders(
    paths: Collection[str],
) -> set[str]:
    """Every folder that holds one of `paths`, the root ("") included."""
    folders = {""}
    for path in paths:
        parts = path.split("/")
        folders.update("/".join(parts[:depth]) for depth in range(1, len(parts)))
    return folders


def section_folders(
    modules: Collection[ModuleRating],
    depth: Optional[int],
) -> list[str]:
    """The folders that get a risk map: those holding a module, at most `depth` levels below the root (none when
    `depth` is None)."""
    if depth is None:
        return []
    return sorted(
        folder for folder in ancestor_folders([module.name for module in modules]) if folder_level(folder) <= depth
    )


def agents_path(
    folder: str,
) -> str:
    """The AGENTS.md of `folder`, relative to the repository."""
    return "%s/%s" % (folder, AGENTS_FILE) if folder else AGENTS_FILE


def inside(
    folder: str,
    name: str,
) -> str:
    """`name` relative to `folder` ("" is the root)."""
    return name[len(folder) + 1 :] if folder else name


def module_agents_row(
    module: ModuleRating,
    folder: str,
    atlas: str,
) -> AgentsRow:
    """A module's row in `folder`'s risk map, linking to its card in the `atlas` folder (none without an atlas)."""
    target = "%s/%s" % (atlas, card_path(module.name)) if atlas else None
    return AgentsRow(
        name=inside(folder, module.name),
        band=band(module.scores.overall),
        overall=module.scores.overall,
        labels=[(module_label.label, 1) for module_label in driving_labels(module)[:TOP_LABELS]],
        link=card_link(agents_path(folder), target) if target else None,
    )


def subfolder_agents_row(
    subfolder: str,
    modules: list[ModuleRating],
    folder: str,
    depth: int,
    atlas: str,
) -> AgentsRow:
    """A subfolder's row in `folder`'s risk map: its riskiest module's score and the labels that drive the most of its
    `modules`, linking to its own AGENTS.md when it is within `depth`, else to the atlas index."""
    rolled = folder_row(subfolder, modules)
    if folder_level(subfolder) <= depth:
        target: Optional[str] = agents_path(subfolder)
    else:
        target = "%s/%s" % (atlas, INDEX) if atlas else None
    return AgentsRow(
        name=inside(folder, subfolder) + "/",
        band=rolled.band,
        overall=max(module.scores.overall for module in modules),
        modules=len(modules),
        labels=rolled.labels[:TOP_LABELS],
        link=card_link(agents_path(folder), target) if target else None,
    )


def agents_section(
    folder: str,
    modules: Collection[ModuleRating],
    depth: int,
    atlas: str,
    summary: Optional[str] = None,
) -> AgentsSection:
    """`folder`'s risk map: its `summary`, and a row for each module or subfolder it holds directly, riskiest first."""
    groups: dict[str, list[ModuleRating]] = {}
    for module in modules:
        if module.name.startswith(folder + "/") or not folder:
            child = inside(folder, module.name).split("/")[0]
            groups.setdefault(child, []).append(module)
    rows = []
    for child, group in groups.items():
        full = "%s/%s" % (folder, child) if folder else child
        if len(group) == 1 and group[0].name == full:
            rows.append(module_agents_row(group[0], folder, atlas.strip("/")))
        else:
            rows.append(subfolder_agents_row(full, group, folder, depth, atlas.strip("/")))
    return AgentsSection(
        folder=folder,
        summary=summary,
        rows=sorted(rows, key=lambda row: (-row.overall, row.name)),
    )


def summary_key(
    folder: str,
) -> str:
    """The key of `folder`'s sentence in a judgement's summaries: its path, ROOT_KEY for the root."""
    return folder or ROOT_KEY


def section_summary(
    text: Optional[str],
) -> Optional[str]:
    """The summary of fathom's section in an AGENTS.md `text`: the paragraph after the start marker, when it is plain
    prose (a FolderSummary) and a blank line ends it; None without one."""
    span = section_span(text) if text else None
    if text is None or span is None:
        return None
    paragraph, blank, _ = text[span[0] : span[1]].partition("\n")[2].partition("\n\n")
    if not blank:
        return None
    try:
        return FolderSummary(
            text=paragraph,
        ).text
    except ValidationError:
        return None


def folder_summary(
    folder: str,
    summaries: Mapping[str, str],
    existing: Optional[str],
) -> Optional[str]:
    """`folder`'s summary: the judgement's new sentence (`summaries`, by summary_key) when it has a valid one, else the
    one its `existing` AGENTS.md text holds, checked again; None when neither."""
    sentence = summaries.get(summary_key(folder))
    if sentence is not None:
        try:
            return FolderSummary(
                text=sentence,
            ).text
        except ValidationError:
            pass
    return section_summary(existing)


def section_span(
    text: str,
) -> Optional[tuple[int, int]]:
    """Where fathom's section is in `text`: from its start marker to the end of its end marker's line, each marker on a
    line of its own (prose that quotes one is not a section); None without one."""
    start = MARKER_LINES[0].search(text)
    end = MARKER_LINES[1].search(text, start.end()) if start else None
    if start is None or end is None:
        return None
    return start.start(), end.end() + 1 if text[end.end() : end.end() + 1] == "\n" else end.end()


def merge_section(
    existing: Optional[str],
    section: str,
) -> str:
    """The AGENTS.md text with `section` (markers included, ending with a newline) in it: in place of fathom's earlier
    section, else appended after a blank line, else alone in a new file. Every byte outside the markers is kept."""
    if existing is None:
        return section
    span = section_span(existing)
    if span is not None:
        return existing[: span[0]] + section + existing[span[1] :]
    if not existing:
        return section
    return existing + ("\n" if existing.endswith("\n") else "\n\n") + section


def without_section(
    text: str,
) -> str:
    """`text` without fathom's section. When the section ended the file, the blank lines it was appended after go too."""
    span = section_span(text)
    if span is None:
        return text
    rest = text[span[1] :]
    head = text[: span[0]]
    if not rest:
        head = head.rstrip("\n")
        return head + "\n" if head else ""
    return head + rest
