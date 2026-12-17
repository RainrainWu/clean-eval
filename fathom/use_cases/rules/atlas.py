"""The atlas's rules: a card for each rated module, and the index that lists the modules as a folder tree, with what
each folder's modules roll up to. Cards hold nothing that changes from one rating to the next but the module itself."""

import hashlib
import json
import re
from collections import Counter
from collections.abc import (
    Collection,
    Mapping,
)

from fathom.domain.atlas import (
    AtlasIndex,
    CardLink,
    IndexRow,
    ModuleCard,
)
from fathom.domain.policy import Policy
from fathom.domain.rating import (
    Heatmap,
    ModuleFunction,
    ModuleRating,
)
from fathom.use_cases.rules.heatmap import band
from fathom.use_cases.rules.labels import (
    TOP_LABELS,
    driving_labels,
)

CARD_MARKER = "<!-- fathom:card -->"  # every card's first line: only a file that starts with it is ever deleted
INDEX = "README.md"  # the index, at the top of the atlas folder
INDEX_FINGERPRINT = re.compile(r"<!-- fathom:atlas fingerprint=([0-9a-f]{12}) -->")
CARD_FILES = 20  # the files a card lists
CARD_UNTESTED = 20  # the untested functions a card lists
HOT_SPOTS = 5  # the functions a card shows as hot spots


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
    """The longest and most complex `functions`, worst first: each one's length and complexity measured against the
    policy's long and complex limits, added."""
    return sorted(
        functions,
        key=lambda function: (
            -(function.lines / policy.long_func_lines + function.complexity / policy.complex_func),
            function.file,
            function.line,
        ),
    )[:HOT_SPOTS]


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
        labels=module.labels,
        files=module.source_files[:CARD_FILES],
        more_files=max(len(module.source_files) - CARD_FILES, 0),
        depends_on=linked(module.depends_on, path, carded),
        dependents=linked(module.dependents, path, carded),
        tests=module.tests,
        untested=untested[:CARD_UNTESTED],
        more_untested=max(len(untested) - CARD_UNTESTED, 0),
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
    cards: Mapping[str, str],
    rows: list[IndexRow],
) -> str:
    """Stable id of what the atlas holds, its cards' texts (`{path: text}`) and its index rows, independent of the
    rating's commit and date."""
    shown = [sorted(cards.items()), [row.model_dump(mode="json") for row in rows]]
    return hashlib.sha1(json.dumps(shown).encode()).hexdigest()[:12]


def atlas_index(
    heatmap: Heatmap,
    cards: Mapping[str, str],
) -> AtlasIndex:
    """The atlas index of `heatmap`, whose cards' texts are `cards` ({path: text})."""
    rows = index_rows(heatmap)
    return AtlasIndex(
        repo=heatmap.repo,
        ref=heatmap.ref,
        sha=heatmap.sha,
        generated_at=heatmap.generated_at,
        fingerprint=atlas_fingerprint(cards, rows),
        rows=rows,
    )


def stale_cards(
    listed: list[str],
    texts: Mapping[str, str],
    kept: Collection[str],
) -> list[str]:
    """Which of the files `listed` under the atlas folder (paths relative to it, with their `texts`) are cards an
    earlier run wrote that the atlas no longer holds: a file that doesn't start with the card marker is never one."""
    return sorted(
        path
        for path in listed
        if path.endswith(".md") and path not in kept and texts.get(path, "").startswith(CARD_MARKER)
    )
