"""The atlas's rules: a card per rated module, a page per folder, and the root page with the heat map."""

import hashlib
import json
import re
from collections import Counter
from collections.abc import (
    Collection,
    Mapping,
)
from typing import Optional

from pydantic import ValidationError

from fathom.domain.atlas import (
    AtlasIndex,
    CardLink,
    FolderPage,
    IndexRow,
    ModuleCard,
    PageRow,
)
from fathom.domain.policy import (
    Band,
    Policy,
)
from fathom.domain.rating import (
    FolderSummary,
    Heatmap,
    ModuleFunction,
    ModuleLabel,
    ModuleRating,
)
from fathom.use_cases.rules.heatmap import band
from fathom.use_cases.rules.labels import (
    TOP_LABELS,
    driving_labels,
)

CARD_MARKER = "<!-- fathom:card -->"
FOLDER_MARKER = "<!-- fathom:folder -->"
PAGE_MARKERS = (CARD_MARKER, FOLDER_MARKER)  # only a file that starts with one is ever rewritten or deleted
INDEX = "README.md"
DIAGRAM = "risk-heatmap.svg"
INDEX_FINGERPRINT = re.compile(r"<!-- fathom:atlas fingerprint=([0-9a-f]{12}) -->")
SUMMARY_LINE = re.compile(r"^> (.+)$", re.MULTILINE)
ROOT_KEY = "."


def card_path(
    module: str,
) -> str:
    """A module's card, in the atlas folder: its name, with `.md` (`a/b.py` is `a/b.py.md`)."""
    return module + ".md"


def card_link(
    source: str,
    target: str,
) -> str:
    """The relative link from the card (or index) at `source` to the card at `target`, both in the atlas folder."""
    folders = source.split("/")[:-1]
    parts = target.split("/")
    shared = 0
    while shared < min(len(folders), len(parts) - 1) and folders[shared] == parts[shared]:
        shared += 1
    return "/".join([".."] * (len(folders) - shared) + parts[shared:])


def linked(
    names: list[str],
    source: str,
    carded: Collection[str],
) -> list[CardLink]:
    """`names` as links from the card at `source`: a name with a card links to it."""
    return [
        CardLink(
            name=name,
            link=card_link(source, card_path(name)) if name in carded else None,
        )
        for name in names
    ]


def hot_spots(
    functions: list[ModuleFunction],
    policy: Policy,
) -> list[ModuleFunction]:
    """The longest and most complex `functions`, worst first, measured against the policy's limits."""
    return sorted(
        functions,
        key=lambda function: (
            -(function.lines / policy.long_func_lines + function.complexity / policy.complex_func),
            function.file,
            function.line,
        ),
    )[: policy.card_functions]


def minor(
    module_label: ModuleLabel,
    labels: list[ModuleLabel],
    policy: Policy,
) -> bool:
    """Whether `module_label` holds under the policy's card_minor_share of the points of all `labels`."""
    total = sum(label.weight for label in labels)
    return module_label.weight < policy.card_minor_share * total


def module_card(
    module: ModuleRating,
    carded: Collection[str],
    policy: Policy,
) -> ModuleCard:
    """The card of `module`, linking to the cards of the `carded` modules it names."""
    path = card_path(module.name)
    untested = sorted(
        (function for function in module.functions if not function.tested),
        key=lambda function: (-function.lines, function.file, function.line),
    )
    return ModuleCard(
        module=module.name,
        path=path,
        band=band(module.scores.overall),
        scores=module.scores,
        loc=module.loc,
        file_count=len(module.source_files),
        labels=[label for label in module.labels if label.weight > 0 and not minor(label, module.labels, policy)],
        minor=[label for label in module.labels if label.weight > 0 and minor(label, module.labels, policy)],
        depends_on=linked(module.depends_on, path, carded),
        dependents=linked(module.dependents, path, carded),
        tests=module.tests,
        untested=untested[: policy.card_functions],
        more_untested=max(len(untested) - policy.card_functions, 0),
        hot_spots=hot_spots(module.functions, policy),
    )


def folder_row(
    folder: str,
    modules: list[ModuleRating],
) -> IndexRow:
    """A folder's index row: the worst band of the `modules` under it, and how many of them each label drives."""
    counts = Counter(
        [module_label.label for module in modules for module_label in driving_labels(module)],
    )
    return IndexRow(
        path=folder,
        depth=folder.count("/"),
        band=band(max(module.scores.overall for module in modules)),
        modules=len(modules),
        labels=sorted(counts.items(), key=lambda item: (-item[1], item[0].value)),
        page=card_link(INDEX, page_path(folder)),
    )


def module_row(
    module: ModuleRating,
) -> IndexRow:
    """A module's index row: its overall score, the labels that most drive it, and its card."""
    return IndexRow(
        path=module.name,
        depth=module.name.count("/"),
        band=band(module.scores.overall),
        labels=[(module_label.label, 1) for module_label in driving_labels(module)[:TOP_LABELS]],
        overall=module.scores.overall,
        card=card_link(INDEX, card_path(module.name)),
    )


def index_rows(
    heatmap: Heatmap,
) -> list[IndexRow]:
    """The index's rows in folder-tree order: each folder, before the modules and folders it holds."""
    modules = sorted(heatmap.modules, key=lambda module: module.name.split("/"))
    rows, seen = [], set()
    for module in modules:
        parts = module.name.split("/")
        for depth in range(1, len(parts)):
            folder = "/".join(parts[:depth])
            if folder not in seen:
                seen.add(folder)
                under = [other for other in modules if other.name.startswith(folder + "/")]
                rows.append(folder_row(folder, under))
        rows.append(module_row(module))
    return rows


def atlas_fingerprint(
    heatmap: Heatmap,
    cards: Mapping[str, str],
    summary: Optional[str],
) -> str:
    """Stable id of the root page and its heat map: the repository, its ref, the modules, the cards and the summary."""
    modules = sorted(
        (module.name, module.loc, sorted(module.scores.model_dump().items()), [label.label for label in module.labels])
        for module in heatmap.modules
    )
    shown = [heatmap.repo, heatmap.ref, modules, sorted(cards.items()), summary]
    return hashlib.sha1(json.dumps(shown).encode()).hexdigest()[:12]


def atlas_index(
    heatmap: Heatmap,
    cards: Mapping[str, str],
    summary: Optional[str] = None,
) -> AtlasIndex:
    """The atlas's root page for `heatmap`, whose cards' texts are `cards` ({path: text})."""
    rows = index_rows(heatmap)
    riskiest = [row for row in rows if row.overall is not None and row.band in (Band.HIGH, Band.CRITICAL)]
    return AtlasIndex(
        repo=heatmap.repo,
        ref=heatmap.ref,
        sha=heatmap.sha,
        generated_at=heatmap.generated_at,
        fingerprint=atlas_fingerprint(heatmap, cards, summary),
        summary=summary,
        diagram=DIAGRAM,
        riskiest=sorted(riskiest, key=lambda row: (-(row.overall or 0), row.path)),
        rows=rows,
    )


def stale_pages(
    listed: list[str],
    texts: Mapping[str, str],
    kept: Collection[str],
) -> list[str]:
    """The `listed` cards and folder pages the atlas no longer holds (only files that start with a page marker)."""
    return sorted(
        path
        for path in listed
        if path.endswith(".md") and path not in kept and texts.get(path, "").startswith(PAGE_MARKERS)
    )


def page_folders(
    heatmap: Heatmap,
) -> list[str]:
    """The folders that get a page: every folder above a module, the root left out (its page is the index)."""
    folders = set()
    for module in heatmap.modules:
        parts = module.name.split("/")
        folders.update("/".join(parts[:depth]) for depth in range(1, len(parts)))
    return sorted(folders)


def page_path(
    folder: str,
) -> str:
    """A folder's page in the atlas folder; the root's is the index."""
    return "%s/%s" % (folder, INDEX) if folder else INDEX


def inside(
    folder: str,
    name: str,
) -> str:
    """`name` relative to `folder` ("" is the root)."""
    return name[len(folder) + 1 :] if folder else name


def module_page_row(
    module: ModuleRating,
    folder: str,
) -> PageRow:
    """A module's row on `folder`'s page, linking to its card."""
    return PageRow(
        name=inside(folder, module.name),
        band=band(module.scores.overall),
        overall=module.scores.overall,
        labels=[(module_label.label, 1) for module_label in driving_labels(module)[:TOP_LABELS]],
        link=card_link(page_path(folder), card_path(module.name)),
    )


def subfolder_page_row(
    subfolder: str,
    modules: list[ModuleRating],
    folder: str,
) -> PageRow:
    """A subfolder's row on `folder`'s page, linking to the subfolder's page."""
    rolled = folder_row(subfolder, modules)
    return PageRow(
        name=inside(folder, subfolder) + "/",
        band=rolled.band,
        overall=max(module.scores.overall for module in modules),
        modules=len(modules),
        labels=rolled.labels[:TOP_LABELS],
        link=card_link(page_path(folder), page_path(subfolder)),
    )


def folder_page(
    folder: str,
    modules: Collection[ModuleRating],
    summary: Optional[str] = None,
) -> FolderPage:
    """`folder`'s page: its `summary`, and a row for each module or subfolder it holds directly, riskiest first."""
    groups: dict[str, list[ModuleRating]] = {}
    for module in modules:
        if module.name.startswith(folder + "/"):
            groups.setdefault(inside(folder, module.name).split("/")[0], []).append(module)
    rows = []
    for child, group in groups.items():
        full = "%s/%s" % (folder, child)
        if len(group) == 1 and group[0].name == full:
            rows.append(module_page_row(group[0], folder))
        else:
            rows.append(subfolder_page_row(full, group, folder))
    return FolderPage(
        folder=folder,
        summary=summary,
        index=card_link(page_path(folder), INDEX),
        rows=sorted(rows, key=lambda row: (-row.overall, row.name)),
    )


def summary_key(
    folder: str,
) -> str:
    """The key of `folder`'s sentence in a judgement's summaries: its path, ROOT_KEY for the root."""
    return folder or ROOT_KEY


def page_summary(
    text: Optional[str],
) -> Optional[str]:
    """The summary a generated page shows: its first quoted line, when it is valid plain prose, else None."""
    found = SUMMARY_LINE.search(text) if text else None
    if found is None:
        return None
    try:
        return FolderSummary(
            text=found.group(1),
        ).text
    except ValidationError:
        return None


def folder_summary(
    folder: str,
    summaries: Mapping[str, str],
    existing: Optional[str],
) -> Optional[str]:
    """`folder`'s summary: the judgement's valid new one, else the one its `existing` page shows, or None."""
    sentence = summaries.get(summary_key(folder))
    if sentence is not None:
        try:
            return FolderSummary(
                text=sentence,
            ).text
        except ValidationError:
            pass
    return page_summary(existing)
