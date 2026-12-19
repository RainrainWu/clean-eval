"""The atlas: a card for every rated module, a page for every folder, and the root page with the heat map."""

from typing import (
    Annotated,
    Optional,
)

from pydantic import (
    BaseModel,
    BeforeValidator,
)

from fathom.domain.policy import (
    Band,
    Count,
    Score,
)
from fathom.domain.rating import (
    FolderSummary,
    Label,
    ModuleFunction,
    ModuleLabel,
    ModuleTests,
    Scores,
)

Summary = Annotated[
    Optional[str],
    BeforeValidator(
        lambda summary: (
            None
            if summary is None
            else FolderSummary(
                text=summary,
            ).text
        ),
    ),
]


class CardLink(BaseModel):
    """A module a card names, and the link to its card (None for a file outside every module)."""

    name: str
    link: Optional[str] = None


class ModuleCard(BaseModel):
    """One module's card: scores, size, labels, dependencies both ways, tests, untested functions and hot spots."""

    module: str
    path: str  # the card's path in the atlas folder
    band: Band
    scores: Scores
    loc: Count
    file_count: Count
    labels: list[ModuleLabel] = []  # most points first
    minor: list[ModuleLabel] = []  # under the policy's card_minor_share of the label points; none without points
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
    page: Optional[str] = None  # a folder's page, relative to the index


class AtlasIndex(BaseModel):
    """The atlas's root page: the rating, the root's summary, the heat map, the riskiest modules and the folder tree."""

    repo: str
    ref: str
    sha: str
    generated_at: str
    fingerprint: str
    summary: Summary = None
    diagram: str  # the heat map's file, relative to the page
    riskiest: list[IndexRow] = []  # the modules at High or above, riskiest first
    rows: list[IndexRow] = []


class PageRow(BaseModel):
    """One row of a folder's page: a module or a subfolder, its risk, its labels and a link to its card or page."""

    name: str  # relative to the folder; a subfolder's ends with "/"
    band: Band
    overall: Score  # a subfolder's is its riskiest module's
    modules: Count = 1
    labels: list[tuple[Label, Count]] = []  # a module's, once each; a subfolder's, with how many modules each drives
    link: str  # relative to the folder's page


class FolderPage(BaseModel):
    """A folder's page in the atlas: an optional summary, then its modules and subfolders, riskiest first."""

    folder: str  # relative to the repository
    summary: Summary = None
    index: str  # the atlas's root page, relative to this page
    rows: list[PageRow] = []


class AtlasUpdate(BaseModel):
    """The files a refresh wrote and removed, relative to the folder it refreshed."""

    written: list[str] = []
    removed: list[str] = []

    @property
    def changed(
        self,
    ) -> bool:
        return bool(self.written or self.removed)
