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
    """A module a card names, and the link to its card (None for a file outside every module)."""

    name: str
    link: Optional[str] = None


class ModuleCard(BaseModel):
    """One module's card: scores, labels, files, dependencies both ways, tests, untested functions and hot spots."""

    module: str
    path: str  # the card's path in the atlas folder
    band: Band
    scores: Scores
    labels: list[ModuleLabel] = []
    files: list[ModuleFile] = []  # largest first
    more_files: Count = 0
    depends_on: list[CardLink] = []
    dependents: list[CardLink] = []
    tests: ModuleTests
    untested: list[ModuleFunction] = []  # largest first
    more_untested: Count = 0
    hot_spots: list[ModuleFunction] = []  # the longest and most complex, worst first


class IndexRow(BaseModel):
    """One row of the atlas index: a folder's worst band and label counts, or a module's score and card."""

    path: str
    depth: Count  # how many folders it is in
    band: Band
    modules: Count = 1
    # a folder's, with how many modules each drives; a module's, once each
    labels: list[tuple[Label, Count]] = []
    overall: Optional[Score] = None  # a module's
    card: Optional[str] = None  # a module's card, relative to the index


class AtlasIndex(BaseModel):
    """The atlas index: the rating it shows, a fingerprint of its content, and its rows in folder-tree order."""

    repo: str
    ref: str
    sha: str
    generated_at: str
    fingerprint: str
    rows: list[IndexRow] = []


class AgentsRow(BaseModel):
    """One row of a folder's AGENTS.md risk map: a module or a subfolder, its risk, its labels and a link to more."""

    name: str  # relative to the folder; a subfolder's ends with "/"
    band: Band
    overall: Score  # a subfolder's is its riskiest module's
    modules: Count = 1
    labels: list[tuple[Label, Count]] = []  # a module's, once each; a subfolder's, with how many modules each drives
    link: Optional[str] = None  # relative to the folder's AGENTS.md


class AgentsSection(BaseModel):
    """A folder's AGENTS.md risk map: an optional summary, then its modules and subfolders, riskiest first."""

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
    """The files a refresh wrote and removed, relative to the folder it refreshed."""

    written: list[str] = []
    removed: list[str] = []

    @property
    def changed(
        self,
    ) -> bool:
        return bool(self.written or self.removed)
