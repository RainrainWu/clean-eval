"""The atlas: a card for every rated module, and the index that lists the modules as a folder tree."""

from typing import Optional

from pydantic import BaseModel

from fathom.domain.policy import (
    Band,
    Count,
    Score,
)
from fathom.domain.rating import (
    Label,
    ModuleFile,
    ModuleFunction,
    ModuleLabel,
    ModuleTests,
    Scores,
)


class CardLink(BaseModel):
    """A module a card names, and the link to its card from the card that names it (None when it has no card: a file
    outside every module)."""

    name: str
    link: Optional[str] = None


class ModuleCard(BaseModel):
    """What one module's card shows: its scores and every label, its files, the modules it depends on and those that
    depend on it, its tests and the functions no test reaches, and its hot spots."""

    module: str
    path: str  # the card's path in the atlas folder
    band: Band
    scores: Scores
    labels: list[ModuleLabel] = []
    files: list[ModuleFile] = []  # largest first
    more_files: Count = 0  # files left off the list
    depends_on: list[CardLink] = []
    dependents: list[CardLink] = []
    tests: ModuleTests
    untested: list[ModuleFunction] = []  # largest first
    more_untested: Count = 0  # untested functions left off the list
    hot_spots: list[ModuleFunction] = []  # the longest and most complex, worst first


class IndexRow(BaseModel):
    """One row of the atlas index: a folder, with the worst band of its modules and how many of them each label drives,
    or a module, with its overall score, the labels that drive it and its card."""

    path: str
    depth: Count  # how many folders it is in
    band: Band
    modules: Count = 1  # the modules a folder holds
    # a folder's labels, each with how many of its modules it drives; a module's, once each
    labels: list[tuple[Label, Count]] = []
    overall: Optional[Score] = None  # a module's
    card: Optional[str] = None  # a module's card, relative to the index


class AtlasIndex(BaseModel):
    """The atlas index: which rating it shows, a fingerprint of everything the atlas holds but that rating's commit and
    date, and its rows in folder-tree order."""

    repo: str
    ref: str
    sha: str
    generated_at: str
    fingerprint: str
    rows: list[IndexRow] = []


class AtlasUpdate(BaseModel):
    """What refreshing the atlas folder did: the files it wrote and the stale cards it removed, relative to the folder."""

    written: list[str] = []
    removed: list[str] = []

    @property
    def changed(
        self,
    ) -> bool:
        return bool(self.written or self.removed)
