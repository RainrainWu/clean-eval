"""The abstract classes of every external utility the business logic uses, in its own terms. The use-case functions
take them as parameters and call only their abstract methods, so they never know (or import) what is behind them; the
outer layers inherit and implement them:

  Git, FileSystem, CoverageReport,                the external layer's gateways (external/*.py)
  SourceLanguage, Agent, Environment, Clock,
  Runner
  DiagramPresenter, ReportPresenter               the adaptor layer's presenters (rendering only)
  RunLog                                          the command line's console (external/cli.py)
"""

from abc import (
    ABC,
    abstractmethod,
)
from typing import Optional

from fathom.domain.atlas import (
    AgentsSection,
    AtlasIndex,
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

    sep: str  # the path separator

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
        """The LineCoverage of the working tree `root`: from `report` (a path relative to `root`) when given, else from
        the report found at or one level below `root` (none: an empty LineCoverage). Each file is named by its path
        relative to `root`, whatever folder the report measured it from; a file the report names but the tree doesn't
        hold is left out. A given `report` that isn't a file inside `root`, or is a symlink, raises
        MissingCoverageReport."""


class SourceLanguage(ABC):
    """A programming language whose source the heat map reads, from its text alone: nothing is imported, built or run.
    Paths are repository-relative and "/"-separated."""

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
        """Whether the file at `path` is source in this language that people write: generated or vendored code is
        not."""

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
    def test_loc(
        self,
        text: str,
    ) -> int:
        """How many of those lines are test code inside the source file itself (0 when tests live in files of their
        own)."""

    @abstractmethod
    def stats(
        self,
        text: str,
    ) -> Optional[SourceStats]:
        """The SourceStats of a source file: each function's name, first line, lines and complexity (one, plus one per branch, loop,
        handler and extra boolean operand), how many are fully typed, and its error handlers that catch any error or
        drop the error, from its code outside its own test code. None when the text can't be read."""

    @abstractmethod
    def effects(
        self,
        text: str,
    ) -> dict[str, tuple[int, int]]:
        """The calls in a source file that write outside the process, by kind (`db_write`, `aws_write`, `es_write`,
        `http_write`, `fs_destructive`, `fs_write`, `subprocess`): {kind: (how many, the line of the first)}, a kind
        left out when there are none. A call counts only where the file uses the library it belongs to."""

    @abstractmethod
    def syntax(
        self,
        text: str,
    ) -> FileSyntax:
        """The FileSyntax of a source file: its functions and methods in source order (by name, or qualified by what
        encloses them: `Class.method`), its own test code's left out; what it imports; and the names it uses, and those
        its own test code uses. Empty when the text can't be read."""

    @abstractmethod
    def links(
        self,
        syntax: dict[str, FileSyntax],
    ) -> dict[str, set[str]]:
        """The repository files each of the source files `syntax` names ({path: FileSyntax}) reaches through its
        imports, among those files. An import that reaches no repository file (the standard library, a dependency)
        reaches nothing; a file never reaches itself. It may be approximate: it only needs to place a module."""

    @abstractmethod
    def reexports(
        self,
        path: str,
    ) -> bool:
        """Whether the file at `path` makes what it imports its own, so that importing it reaches those files too (a
        package's entry file)."""


class Agent(ABC):
    """The coding agent a CI run hands its task to. It runs sandboxed: no shell, no network and no token; it reads the
    workspace and the context folder, writes only to the folders it is given, and follows its own skills, never
    instructions from the checkout."""

    @abstractmethod
    def require(
        self,
    ) -> None:
        """Make sure the agent can run (installing it when it is missing); HeatmapError when it can't, such as without
        credentials in CI."""

    @abstractmethod
    def run(
        self,
        task: AgentTask,
        folders: RunFolders,
        writable: list[str],
    ) -> AgentRun:
        """Run the agent on `task`, following its skill, in `folders.workspace`: it may read the workspace and
        `folders.context`, and write only under `folders.agent` and the folders in `writable`. Its exit status and its
        transcript."""


class Environment(ABC):
    """The process environment, as a whole: every variable (what the agent may be passed), the secrets it holds, and
    path lists (the guard's roots). A run's settings, each read from its own variable, are Settings
    (fathom/settings.py)."""

    @abstractmethod
    def variables(
        self,
    ) -> dict[str, str]:
        """A copy of every variable, as {name: value}."""

    @abstractmethod
    def secrets(
        self,
    ) -> Secrets:
        """The secrets to clean from text that leaves the runner: the values of the secret-looking variables, in every
        form the runner uses them, and the patterns of well-known credentials."""

    @abstractmethod
    def paths(
        self,
        name: str,
    ) -> list[str]:
        """The paths an os.pathsep-separated variable lists."""

    @abstractmethod
    def home(
        self,
    ) -> str: ...


class Clock(ABC):
    @abstractmethod
    def today(
        self,
    ) -> str:
        """Today, as YYYY-MM-DD."""


class Runner(ABC):
    """The CI runner a run is on, which keeps what the run reports after it ends: the outputs of its step, which later
    steps read, and the job summary, which people read."""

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


class DiagramPresenter(ABC):
    @abstractmethod
    def svg(
        self,
        heatmap: Heatmap,
    ) -> str:
        """The static treemap for a README."""

    @abstractmethod
    def readme_block(
        self,
        heatmap: Heatmap,
        image_link: str,
        fingerprint: str,
    ) -> str:
        """The README block, between the heat-map markers, that shows the treemap."""


class ReportPresenter(ABC):
    @abstractmethod
    def report(
        self,
        heatmap: Heatmap,
    ) -> str:
        """A short Markdown summary: the riskiest modules and what drives them."""


class AtlasPresenter(ABC):
    """The atlas as pages: a module's card and the index. Each card starts with the card marker
    (`use_cases/rules/atlas.py`), and the index carries its fingerprint, so a later run knows what it wrote."""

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
        """The atlas index: every module as a folder tree, linking to its card."""

    @abstractmethod
    def agents_section(
        self,
        section: AgentsSection,
    ) -> str:
        """A folder's risk map, the section fathom keeps in its AGENTS.md: between the two AGENTS_MARKERS
        (`use_cases/rules/agents.py`), ending with a newline: the folder's summary when there is one, a blank line, and
        the table of its rows, holding only their bands, numbers, labels and names. Agents read it as instructions."""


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
