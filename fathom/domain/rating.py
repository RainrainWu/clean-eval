"""What a rating reads and produces: the code read from a repository (snapshot, files, per-file signals and
syntax), its knowledge graph, the rated modules and heat map, and a reviewer's judgement of them."""

import re
from collections import Counter
from enum import StrEnum
from typing import (
    Annotated,
    Any,
    Optional,
)

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    field_validator,
    model_validator,
)

from fathom.domain.policy import (
    Aspect,
    Count,
    Fraction,
    Level,
    Score,
)

# What is read from the code: a snapshot of a repository, its source files, and the signals one file gives.


class Scale(StrEnum):
    """How widely a test file's tests reach, read from its path."""

    UNIT = "unit"
    INTEGRATION = "integration"
    E2E = "e2e"
    OTHER = "other"


class Language(StrEnum):
    """A programming language whose source the heat map reads."""

    PYTHON = "python"
    GO = "go"
    RUST = "rust"


class ReadmeAction(StrEnum):
    """What updating the README did to its heat-map section: added it, or updated it."""

    ADD = "ADD"
    UPDATE = "UPDATE"


class Snapshot(BaseModel):
    """The code being rated: a working tree, or a revision read straight from git."""

    model_config = ConfigDict(
        frozen=True,
    )

    repo: str
    ref: str
    sha: str
    root: str


class SourceFile(BaseModel):
    model_config = ConfigDict(
        frozen=True,
    )

    path: Annotated[
        str,
        Field(
            min_length=1,
        ),
    ]  # repo-relative, "/"-separated
    text: str
    loc: Count  # lines of code, test code inside it aside
    is_test: bool
    language: Language
    test_loc: Count = 0  # lines of test code inside it
    blob: str = ""  # content id (git blob sha) when known, so per-file analysis can be reused across revisions


class Sources(BaseModel):
    """What a rating reads of a snapshot: its source files."""

    snapshot: Snapshot
    files: list[SourceFile]


class FunctionStat(BaseModel):
    """One function of a source file: its name, the line it starts on (from 1), its length in lines and its
    complexity."""

    name: str
    line: Count
    lines: Count
    complexity: Count


class SourceStats(BaseModel):
    """What the syntax of one source file shows."""

    functions: list[FunctionStat] = []  # in source order
    typed: Count = 0  # functions with every parameter and the result typed
    broad: Count = 0  # handlers that catch any error
    swallow: Count = 0  # handlers that drop the error and carry on


class FileSignals(BaseModel):
    """What one file says about risk, computed once per file content."""

    stats: Optional[SourceStats]  # None when the file cannot be parsed
    todo: Count
    effects: dict[str, tuple[Count, Count]]  # write-call kind -> (count, first line)


class FileSyntax(BaseModel):
    """What the syntax of one source file says about its links: its functions, imports and the names it uses."""

    model_config = ConfigDict(
        frozen=True,
    )

    defs: tuple[str, ...] = ()  # functions and methods: "f", "Class.method"
    # (what it imports, how many levels up from the file's own package a relative import starts (0: not relative), the
    # names it takes from it), as the file's language writes them
    imports: tuple[tuple[str, int, tuple[str, ...]], ...] = ()
    refs: frozenset[str] = frozenset()  # identifiers, attribute names and imported names used
    test_refs: frozenset[str] = frozenset()  # the names its own test code uses, when it holds any


# The knowledge graph as the business rules see it: relationships between files, functions and tests.


class LineCoverage(BaseModel):
    """What a working tree's coverage report says: the report read (its path relative to the tree, None when there is
    none) and each file's share of lines covered, by its path relative to the tree."""

    report: Optional[str] = None
    line_rates: dict[str, Fraction] = Field(
        default_factory=dict,
    )


class Graph(BaseModel):
    nodes: dict[str, tuple[str, str, bool]]  # qualified name -> (kind, repo-relative file, is_test)
    links: dict[str, set[str]]  # file -> files it imports or calls into (resolved edges only)
    tested: dict[str, set[str]]  # function qualified name -> test files linked to it
    stats: dict[str, Any]


# A rating: the facts the four aspect rules read about one module, the scores they give, and a repository's heat map.
# Scores are 0-100 wherever they appear, and assignments are validated too, so no rule can push one out of range.


class Facts(BaseModel):
    """Everything the four aspect rules need to know about one module."""

    name: str
    loc: Count
    files: Count
    share: Fraction  # share of the repo's source lines
    funcs: list[tuple[Count, Count]]  # (lines, complexity) per function
    typed_share: Optional[Fraction]  # None when the module has no functions
    broad: Count  # broad exception handlers
    swallow: Count  # handlers that only pass or continue
    todo: Count
    big_files: Count
    fan_in: Count  # modules that import or call it
    fan_out: Count  # modules it imports or calls
    effect_counts: Counter[str]
    effect_examples: dict[str, str]
    migrations: Count
    keyword: bool
    tooling: bool
    graph_functions: Count
    linked_functions: Count  # functions with a resolved test link
    linked_test_files: Count
    linked_test_loc: float
    test_scales: Counter[Scale]
    line_rate: Optional[float]  # from a coverage report when the repo has one
    na_reason: Optional[str] = None  # set when the module is not rated for Unverified

    @property
    def kloc(
        self,
    ) -> float:
        return max(self.loc / 1000.0, 0.3)


class AspectScores(BaseModel):
    """The four aspect scores of a module; unverified is None when the aspect doesn't apply (N/A)."""

    model_config = ConfigDict(
        validate_assignment=True,
    )

    biz: Score
    effects: Score
    entropy: Score
    unverified: Optional[Score]


class Scores(AspectScores):
    """The aspect scores and the overall score that combines them."""

    overall: Score


class Evidence(BaseModel):
    """Why each aspect scored what it did, one line per reason."""

    biz: list[str] = []
    effects: list[str] = []
    entropy: list[str] = []
    unverified: list[str] = []


class Label(StrEnum):
    """What a module does that makes it risky to change: a closed vocabulary, so labels compare across modules and
    repositories. Each comes from one or more terms of an aspect's formula (TERM_LABELS)."""

    WRITES_DATABASE = "writes-database"
    WRITES_CLOUD = "writes-cloud"
    WRITES_SEARCH_INDEX = "writes-search-index"
    SENDS_HTTP_WRITES = "sends-http-writes"
    DELETES_FILES = "deletes-files"
    WRITES_FILES = "writes-files"
    RUNS_COMMANDS = "runs-commands"
    UNSAFE_CODE = "unsafe-code"
    SCHEMA_MIGRATIONS = "schema-migrations"
    CORE_DEPENDENCY = "core-dependency"
    BUSINESS_KEYWORD = "business-keyword"
    LARGE_MODULE = "large-module"
    LONG_FUNCTIONS = "long-functions"
    COMPLEX_FUNCTIONS = "complex-functions"
    SWALLOWED_ERRORS = "swallowed-errors"
    UNTYPED = "untyped"
    TANGLED = "tangled"
    BIG_FILES = "big-files"
    TODOS = "todos"
    UNTESTED = "untested"
    SINGLE_SCALE_TESTS = "single-scale-tests"
    NO_INTEGRATION_TESTS = "no-integration-tests"


# The label of each term of the aspect rules (use_cases/rules/heatmap.py): an effect kind, or a policy weight's key.
TERM_LABELS = frozendict(
    {
        (Aspect.BUSINESS, "dependents"): Label.CORE_DEPENDENCY,
        (Aspect.BUSINESS, "keyword"): Label.BUSINESS_KEYWORD,
        (Aspect.BUSINESS, "size"): Label.LARGE_MODULE,
        (Aspect.EFFECTS, "db_write"): Label.WRITES_DATABASE,
        (Aspect.EFFECTS, "aws_write"): Label.WRITES_CLOUD,
        (Aspect.EFFECTS, "es_write"): Label.WRITES_SEARCH_INDEX,
        (Aspect.EFFECTS, "http_write"): Label.SENDS_HTTP_WRITES,
        (Aspect.EFFECTS, "fs_destructive"): Label.DELETES_FILES,
        (Aspect.EFFECTS, "fs_write"): Label.WRITES_FILES,
        (Aspect.EFFECTS, "subprocess"): Label.RUNS_COMMANDS,
        (Aspect.EFFECTS, "unsafe"): Label.UNSAFE_CODE,
        (Aspect.EFFECTS, "migrations"): Label.SCHEMA_MIGRATIONS,
        (Aspect.EFFECTS, "dependents"): Label.CORE_DEPENDENCY,
        (Aspect.ENTROPY, "long_funcs"): Label.LONG_FUNCTIONS,
        (Aspect.ENTROPY, "longest_func"): Label.LONG_FUNCTIONS,
        (Aspect.ENTROPY, "complex_funcs"): Label.COMPLEX_FUNCTIONS,
        (Aspect.ENTROPY, "avg_complexity"): Label.COMPLEX_FUNCTIONS,
        (Aspect.ENTROPY, "exceptions"): Label.SWALLOWED_ERRORS,
        (Aspect.ENTROPY, "untyped"): Label.UNTYPED,
        (Aspect.ENTROPY, "coupling"): Label.TANGLED,
        (Aspect.ENTROPY, "big_files"): Label.BIG_FILES,
        (Aspect.ENTROPY, "todo"): Label.TODOS,
        (Aspect.UNVERIFIED, "links"): Label.UNTESTED,
        (Aspect.UNVERIFIED, "ratio"): Label.UNTESTED,
        (Aspect.UNVERIFIED, "line_rate"): Label.UNTESTED,
        (Aspect.UNVERIFIED, "single_scale"): Label.SINGLE_SCALE_TESTS,
        (Aspect.UNVERIFIED, "no_integration"): Label.NO_INTEGRATION_TESTS,
    }
)


class ModuleLabel(BaseModel):
    """One label of a module: the points it adds to each aspect, the points of the overall score it accounts for
    (`weight`, what a module's labels are ranked by), how many times it occurs, and where."""

    label: Label
    weight: float
    points: dict[Aspect, float]
    count: Optional[Count] = None
    evidence: list[str] = []


class ModuleTests(BaseModel):
    """The tests linked to one module."""

    functions: Count  # functions in the graph
    tested: Count  # ... with a resolved test link
    coverage: Optional[Score]  # tested / functions, in percent; None without functions
    files: Count  # linked test files
    loc: Count  # their lines, shared across the modules they cover
    ratio: float  # those lines per source line
    scales: dict[str, Count] = {}  # linked test files by scale (unit, integration, e2e, other)


class ModuleFile(BaseModel):
    """One source file of a module, and its lines of code."""

    path: str
    loc: Count


class ModuleFunction(FunctionStat):
    """One function of a module: the file it is in, and whether a test reaches it."""

    file: str
    tested: bool


class TopFile(BaseModel):
    path: str
    loc: Count
    max_fn: Optional[Count]  # lines of its longest function; None when it can't be parsed


class ModuleRating(BaseModel):
    model_config = ConfigDict(
        validate_assignment=True,
    )

    name: str
    loc: Count
    files: Count
    scores: Scores
    baseline: AspectScores  # the four static aspect scores, before any level judgement
    tests: ModuleTests
    evidence: Evidence
    top_files: list[TopFile] = []
    labels: list[ModuleLabel] = []  # most weight first
    depends_on: list[str] = []  # the modules it imports or calls, by name
    dependents: list[str] = []  # the modules and outside files that import or call it, by name
    source_files: list[ModuleFile] = []  # largest first
    functions: list[ModuleFunction] = []  # by file, in source order
    facts: Optional[Facts] = None  # the facts behind the scores, so a calibration can re-score under another policy


class Heatmap(BaseModel):
    model_config = ConfigDict(
        validate_assignment=True,
    )

    repo: str
    ref: str
    sha: str
    generated_at: str
    loc_total: Count
    modules: list[ModuleRating] = Field(
        default_factory=list,
    )
    notes: list[str] = Field(
        default_factory=list,
    )
    judged_modules: Count = 0
    policy_version: Optional[int] = None


class ReadmeUpdate(BaseModel):
    """What refreshing the README's heat-map section did."""

    heatmap: Heatmap
    changed: bool
    action: Optional[ReadmeAction] = None  # when changed
    fingerprint: str


class RatingCache(BaseModel):
    """What rating many revisions of one repository shares, so each version of a file is read and analysed once: blob
    texts by id, and the syntax and signals of each file content in its language."""

    blobs: dict[str, str] = {}
    syntax: dict[str, FileSyntax] = {}
    signals: dict[str, FileSignals] = {}


# A reviewer's judgement of a heat map: one level (0 most severe ... 3 least) per module and aspect, with a reason.

MAX_REASON = 240


class AspectLevel(BaseModel):
    level: Level
    reason: str = ""

    @field_validator("reason", mode="before")
    @classmethod
    def shorten_reason(
        cls,
        reason: object,
    ) -> str:
        return ("" if reason is None else str(reason))[:MAX_REASON]


# A folder's summary goes into its AGENTS.md, which agents read as instructions: plain prose of letters, digits and a
# few punctuation marks, nothing that makes a link, an image, HTML or fathom's markers.
MAX_SUMMARY = 300
MAX_SUMMARY_LINES = 3
SUMMARY_TEXT = re.compile(r"(?:[^\W_]|[ .,;:'\"()/&`?!-])+")


class FolderSummary(BaseModel):
    """What a folder does, in one plain sentence: whitespace collapsed to single spaces, at most MAX_SUMMARY_LINES
    lines and MAX_SUMMARY characters, and only SUMMARY_TEXT's characters."""

    text: str

    @field_validator("text", mode="before")
    @classmethod
    def plain_prose(
        cls,
        text: object,
    ) -> str:
        lines = len([line for line in text.splitlines() if line.strip()]) if isinstance(text, str) else 0
        prose = " ".join(text.split()) if isinstance(text, str) else ""
        if not (1 <= lines <= MAX_SUMMARY_LINES and len(prose) <= MAX_SUMMARY and SUMMARY_TEXT.fullmatch(prose)):
            raise ValueError(
                "a summary is plain prose: 1 to %d lines, at most %d characters, of letters, digits, spaces and "
                ". , ; : ' \" - ( ) / & ` ? !" % (MAX_SUMMARY_LINES, MAX_SUMMARY),
            )
        return prose


class Judgement(BaseModel):
    """{"modules": {name: {aspect: {"level": 0-3, "reason": ...}}}, "summaries": {folder: sentence}}, the root folder
    "."; a summary is a FolderSummary. The levelling agent's output is untrusted: an entry that doesn't validate is
    dropped rather than failing the whole judgement, as the skill documents."""

    modules: dict[str, dict[Aspect, AspectLevel]] = {}
    summaries: dict[str, str] = {}

    @model_validator(mode="before")
    @classmethod
    def keep_valid_entries(
        cls,
        data: object,
    ) -> dict[str, dict[str, Any]]:
        modules = data.get("modules") if isinstance(data, dict) else None
        kept = {}
        for name, aspects in modules.items() if isinstance(modules, dict) else ():
            if not isinstance(name, str) or not isinstance(aspects, dict):
                continue
            levels = {}
            for aspect, entry in aspects.items():
                if aspect not in set(Aspect):
                    continue
                try:
                    levels[aspect] = AspectLevel.model_validate(entry)
                except ValidationError:
                    continue
            if levels:
                kept[name] = levels
        summaries = data.get("summaries") if isinstance(data, dict) else None
        sentences = {}
        for folder, text in summaries.items() if isinstance(summaries, dict) else ():
            if not isinstance(folder, str):
                continue
            try:
                sentences[folder] = FolderSummary(
                    text=text,
                ).text
            except ValidationError:
                continue
        return {"modules": kept, "summaries": sentences}
