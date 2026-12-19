"""The abstract classes of every external utility, which the use cases take and the outer layers implement."""

from abc import (
    ABC,
    abstractmethod,
)
from typing import Optional

from fathom.domain.atlas import (
    AtlasIndex,
    FolderPage,
    ModuleCard,
)
from fathom.domain.rating import (
    FileSyntax,
    Heatmap,
    Language,
    LineCoverage,
    SourceStats,
)
from fathom.domain.run import (
    AgentRun,
    AgentTask,
    RunFolders,
    Secrets,
    StepOutputs,
)
from fathom.domain.view import View


class Git(ABC):
    """A git repository: the sources of its working tree and revisions, and the ids it gives files' contents."""

    @abstractmethod
    def toplevel(
        self,
    ) -> str:
        """The repository's root folder."""

    @abstractmethod
    def is_shallow(
        self,
    ) -> bool:
        """Whether the repository is a shallow clone, missing the history before its oldest commit."""

    @abstractmethod
    def rev_parse(
        self,
        rev: str,
        short: bool = False,
    ) -> str:
        """The commit `rev` names (short: abbreviated)."""

    @abstractmethod
    def branch(
        self,
    ) -> str:
        """The checked-out branch ("" when detached)."""

    @abstractmethod
    def repo_name(
        self,
    ) -> str:
        """The repository's name (from its origin, else its folder)."""

    @abstractmethod
    def origin(
        self,
    ) -> str:
        """The URL the repository at the root folder was cloned from ("" when the folder is no repository's root)."""

    @abstractmethod
    def clone(
        self,
        url: str,
        history: bool = False,
    ) -> None:
        """Clone `url` into the root folder, as data: its latest commit, or every commit with `history`."""

    @abstractmethod
    def ls_files(
        self,
    ) -> list[str]:
        """The tracked paths of the working tree."""

    @abstractmethod
    def ls_tree(
        self,
        rev: str,
    ) -> list[tuple[str, str, int]]:
        """[(path, blob id, size)] of the files at `rev`."""

    @abstractmethod
    def read_blobs(
        self,
        blob_ids: list[str],
    ) -> dict[str, str]:
        """{blob id: text} of the given blobs."""

    @abstractmethod
    def blob_id(
        self,
        text: str,
    ) -> str:
        """The id git gives `text` as a file's content (what `git hash-object` prints for a file holding it)."""


class FileSystem(ABC):
    """Files and folders, and the path strings that name them."""

    sep: str

    @abstractmethod
    def join(
        self,
        *parts: str,
    ) -> str: ...

    @abstractmethod
    def parent(
        self,
        path: str,
    ) -> str: ...

    @abstractmethod
    def name(
        self,
        path: str,
    ) -> str: ...

    @abstractmethod
    def relative(
        self,
        path: str,
        start: str,
    ) -> str: ...

    @abstractmethod
    def absolute(
        self,
        path: str,
    ) -> str: ...

    @abstractmethod
    def real_path(
        self,
        path: str,
    ) -> str:
        """The path with every symlink resolved."""

    @abstractmethod
    def expand_user(
        self,
        path: str,
    ) -> str: ...

    @abstractmethod
    def cwd(
        self,
    ) -> str: ...

    @abstractmethod
    def exists(
        self,
        path: str,
    ) -> bool: ...

    @abstractmethod
    def lexists(
        self,
        path: str,
    ) -> bool:
        """Whether anything is at `path`, a dangling symlink included."""

    @abstractmethod
    def is_file(
        self,
        path: str,
    ) -> bool: ...

    @abstractmethod
    def is_dir(
        self,
        path: str,
    ) -> bool: ...

    @abstractmethod
    def is_link(
        self,
        path: str,
    ) -> bool: ...

    @abstractmethod
    def size(
        self,
        path: str,
    ) -> int: ...

    @abstractmethod
    def files_under(
        self,
        top: str,
    ) -> list[str]:
        """Every file below `top`, as paths relative to it."""

    @abstractmethod
    def glob(
        self,
        folder: str,
        pattern: str,
    ) -> list[str]:
        """The paths in `folder` that match `pattern`, sorted."""

    @abstractmethod
    def find_executable(
        self,
        name: str,
        search_path: Optional[str] = None,
    ) -> Optional[str]: ...

    @abstractmethod
    def read_text(
        self,
        path: str,
    ) -> str:
        """The file's text; HeatmapError when it can't be read."""

    @abstractmethod
    def write_text(
        self,
        path: str,
        text: str,
    ) -> None:
        """Write the file, making its folders."""

    @abstractmethod
    def append_text(
        self,
        path: str,
        text: str,
    ) -> None: ...

    @abstractmethod
    def same_content(
        self,
        first_path: str,
        second_path: str,
    ) -> bool: ...

    @abstractmethod
    def make_dirs(
        self,
        path: str,
    ) -> None: ...

    @abstractmethod
    def copy_file(
        self,
        src: str,
        dst: str,
    ) -> None: ...

    @abstractmethod
    def copy_tree(
        self,
        src: str,
        dst: str,
    ) -> None:
        """Copy a folder, keeping symlinks as links."""

    @abstractmethod
    def remove(
        self,
        path: str,
    ) -> None:
        """Remove a file or a link."""

    @abstractmethod
    def remove_tree(
        self,
        path: str,
    ) -> None: ...


class CoverageReport(ABC):
    """The line coverage a working tree's tests measured, from the coverage report they left in it."""

    @abstractmethod
    def line_rates(
        self,
        root: str,
        report: Optional[str] = None,
    ) -> LineCoverage:
        """The LineCoverage of `root`, from `report` or one found at or below it; MissingCoverageReport if invalid."""


class SourceLanguage(ABC):
    """A language whose source is read as text alone, never imported, built or run; paths are `/`-separated."""

    @abstractmethod
    def language(
        self,
    ) -> Language:
        """Which language it reads."""

    @abstractmethod
    def is_source(
        self,
        path: str,
    ) -> bool:
        """Whether the file at `path` is source people write in this language, not generated or vendored."""

    @abstractmethod
    def generated(
        self,
        text: str,
    ) -> bool:
        """Whether a source file's text says a tool generated it (left out, as a generated path is)."""

    @abstractmethod
    def loc(
        self,
        text: str,
    ) -> int:
        """How many lines of code a source file holds, its test code included: neither blank nor only a comment."""

    @abstractmethod
    def has_code(
        self,
        text: str,
    ) -> bool:
        """Whether a source file holds code: more than blank lines, comments and string literals."""

    @abstractmethod
    def test_loc(
        self,
        text: str,
    ) -> int:
        """How many of those lines are test code inside the source file itself."""

    @abstractmethod
    def stats(
        self,
        text: str,
    ) -> Optional[SourceStats]:
        """The SourceStats of a source file outside its own test code, or None when the text can't be read."""

    @abstractmethod
    def effects(
        self,
        text: str,
    ) -> dict[str, tuple[int, int]]:
        """{kind: (count, first line)} of the calls writing outside the process, where the file uses their library."""

    @abstractmethod
    def syntax(
        self,
        text: str,
    ) -> FileSyntax:
        """The FileSyntax of a source file: its functions, imports and used names; empty when unreadable."""

    @abstractmethod
    def links(
        self,
        syntax: dict[str, FileSyntax],
    ) -> dict[str, set[str]]:
        """The repository files each of the files `syntax` names reaches through its imports, never itself."""

    @abstractmethod
    def reexports(
        self,
        path: str,
    ) -> bool:
        """Whether the file at `path` re-exports what it imports, as a package's entry file does."""


class Agent(ABC):
    """The sandboxed coding agent a CI run hands its task to: no shell, network, token or checkout instructions."""

    @abstractmethod
    def require(
        self,
    ) -> None:
        """Make sure the agent can run, installing it if missing; HeatmapError when it can't."""

    @abstractmethod
    def run(
        self,
        task: AgentTask,
        folders: RunFolders,
        writable: list[str],
    ) -> AgentRun:
        """Run the agent on `task` in `folders.workspace`, writing only under its folders: its status and transcript."""


class Environment(ABC):
    """The process environment as a whole: every variable, the secrets it holds, and path lists."""

    @abstractmethod
    def variables(
        self,
    ) -> dict[str, str]:
        """A copy of every variable, as {name: value}."""

    @abstractmethod
    def secrets(
        self,
    ) -> Secrets:
        """The secrets to clean from text leaving the runner: secret variables' values and credential patterns."""

    @abstractmethod
    def paths(
        self,
        name: str,
    ) -> list[str]:
        """The paths an os.pathsep-separated variable lists."""


class Clock(ABC):
    @abstractmethod
    def today(
        self,
    ) -> str:
        """Today, as YYYY-MM-DD."""


class Runner(ABC):
    """The CI runner, which keeps the run's step outputs and job summary after it ends."""

    @abstractmethod
    def set_outputs(
        self,
        outputs: StepOutputs,
    ) -> None:
        """Set these outputs of the step, beside those it already has."""

    @abstractmethod
    def add_summary(
        self,
        title: str,
        report: str,
    ) -> None:
        """Add `report` (Markdown) to the job summary, under `title`."""


class Renderer(ABC):
    """Fills templates: a view's template with its fields, nested views rendered first."""

    @abstractmethod
    def render(
        self,
        view: View,
    ) -> str:
        """The text of `view`."""


class DiagramPresenter(ABC):
    @abstractmethod
    def svg(
        self,
        heatmap: Heatmap,
    ) -> str:
        """The heat map as a static treemap."""


class ReportPresenter(ABC):
    @abstractmethod
    def report(
        self,
        heatmap: Heatmap,
    ) -> str:
        """A short Markdown summary: the riskiest modules and what drives them."""


class AtlasPresenter(ABC):
    """The atlas as pages: a module's card and a folder's page, each starting with its marker, and the root page."""

    @abstractmethod
    def card(
        self,
        card: ModuleCard,
    ) -> str:
        """One module's card."""

    @abstractmethod
    def index(
        self,
        index: AtlasIndex,
    ) -> str:
        """The root page: its fingerprint, the summary, the heat map, the riskiest modules and the whole folder tree."""

    @abstractmethod
    def folder_page(
        self,
        page: FolderPage,
    ) -> str:
        """A folder's page: its summary, then the table of the modules and subfolders it holds."""


class RunLog(ABC):
    """Where a CI run reports its progress: the runner's log, which people read while it runs."""

    @abstractmethod
    def step(
        self,
        title: str,
    ) -> None:
        """Start a step of the run: what it does next."""

    @abstractmethod
    def warning(
        self,
        message: str,
    ) -> None:
        """Report something that went wrong without failing the run."""

    @abstractmethod
    def show(
        self,
        text: str,
    ) -> None:
        """Show a block of text in the current step, such as the agent's transcript."""
