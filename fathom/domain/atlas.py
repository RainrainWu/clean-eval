"""The atlas: a card for every rated module, and the index that lists the modules as a folder tree."""

from typing import Optional

from pydantic import (
    BaseModel,
    field_validator,
)

from fathom.domain.policy import (
    Band,
    Count,
    Score,
)
from fathom.domain.rating import (
    FolderSummary,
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


class AgentsRow(BaseModel):
    """One row of a folder's risk map in its AGENTS.md: a module it holds, with its overall score and the labels that
    drive it, or a subfolder, with the worst of its modules and how many of them each label drives. Each links to more:
    a module to its card, a subfolder to its own AGENTS.md or the atlas index (None when there is no atlas)."""

    name: str  # relative to the folder; a subfolder's ends with "/"
    band: Band
    overall: Score  # a subfolder's is its riskiest module's
    modules: Count = 1  # the modules a subfolder holds
    labels: list[tuple[Label, Count]] = []  # a module's, once each; a subfolder's, with how many modules each drives
    link: Optional[str] = None  # relative to the folder's AGENTS.md


class AgentsSection(BaseModel):
    """A folder's risk map, the section fathom keeps in its AGENTS.md: what the folder does in one sentence (a
    FolderSummary's text, when there is one), and the modules and subfolders it holds, riskiest first."""

    folder: str  # relative to the repository; "" is its root
    summary: Optional[str] = None
    rows: list[AgentsRow] = []

    @field_validator("summary", mode="before")
    @classmethod
    def plain_summary(
        cls,
        summary: object,
    ) -> Optional[str]:
        return (
            None
            if summary is None
            else FolderSummary(
                text=summary,
            ).text
        )


class AtlasUpdate(BaseModel):
    """What refreshing the atlas did: the files it wrote and those it removed, relative to the folder it refreshed (the
    atlas folder for the cards, the repository for the AGENTS.md files)."""

    written: list[str] = []
    removed: list[str] = []

    @property
    def changed(
        self,
    ) -> bool:
        return bool(self.written or self.removed)
