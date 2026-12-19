"""The code read from a repository, its knowledge graph, the rated modules and heat map, and a judgement."""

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


class Scale(StrEnum):
    """How widely a test file's tests reach, read from its path and its tests' marks."""

    UNIT = "unit"
    INTEGRATION = "integration"
    E2E = "e2e"
    OTHER = "other"


class Language(StrEnum):
    """A programming language whose source the heat map reads."""

    PYTHON = "python"
    GO = "go"
    RUST = "rust"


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
    test_loc: Count = 0
    blob: str = ""  # when known, to reuse per-file analysis across revisions
    has_code: bool = True  # False for a file of only comments and string literals (an empty `__init__.py`)


class Sources(BaseModel):
    """What a rating reads of a snapshot: its source files."""

    snapshot: Snapshot
    files: list[SourceFile]


class FunctionStat(BaseModel):
    """One function of a source file: name, first line (from 1), length in lines and complexity."""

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
    marks: frozenset[str] = frozenset()  # the marks its tests carry ("e2e", "parametrize")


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
    # (module, levels up for a relative import (0: absolute), names taken), as the file's language writes them
    imports: tuple[tuple[str, int, tuple[str, ...]], ...] = ()
    refs: frozenset[str] = frozenset()  # identifiers, attribute names and imported names used
    test_refs: frozenset[str] = frozenset()  # the names its own test code uses, when it holds any
    calls: dict[str, frozenset[str]] = {}  # each function's name -> the file's other functions its body names
    paths: frozenset[str] = frozenset()  # source file paths its string literals name ("scripts/check.py")
    words: frozenset[str] = frozenset()  # the single words its string literals hold ("rate", "--depth")
    commands: dict[str, str] = {}  # a command's name as typed ("max-turns") -> the function it runs


class LineCoverage(BaseModel):
    """A working tree's coverage report: its path (None without one) and each file's share of lines covered."""

    report: Optional[str] = None
    line_rates: dict[str, Fraction] = Field(
        default_factory=dict,
    )


class Graph(BaseModel):
    nodes: dict[str, tuple[str, str, bool]]  # qualified name -> (kind, repo-relative file, is_test)
    links: dict[str, set[str]]  # file -> files it imports or calls into (resolved edges only)
    tested: dict[str, set[str]]  # function qualified name -> test files linked to it
    stats: dict[str, Any]


# Assignments are validated too, so no rule can push a score out of 0-100.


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
    """What a module does that makes it risky to change, from the terms of an aspect's formula (TERM_LABELS)."""

    WRITES_DATA = "writes-data"
    MUTATES_RESOURCES = "mutates-resources"
    CALLS_SERVICES = "calls-services"
    LAUNCHES_JOBS = "launches-jobs"
    BYPASSES_SAFETY = "bypasses-safety"
    SCHEMA = "schema"
    CORE_DEPENDENCY = "core-dependency"
    BUSINESS_CRITICAL = "business-critical"
    LARGE_MODULE = "large-module"
    LONG_FUNCTIONS = "long-functions"
    INTRICATE_LOGIC = "intricate-logic"
    SILENT_FAILURES = "silent-failures"
    UNTYPED = "untyped"
    TANGLED = "tangled"
    BIG_FILES = "big-files"
    TECH_DEBT = "tech-debt"
    UNTESTED = "untested"
    NARROW_TESTS = "narrow-tests"
    NO_INTEGRATION_TESTS = "no-integration-tests"


# Each aspect-rule term (an effect kind, or a policy weight's key) and its label.
TERM_LABELS = frozendict(
    {
        (Aspect.BUSINESS, "dependents"): Label.CORE_DEPENDENCY,
        (Aspect.BUSINESS, "keyword"): Label.BUSINESS_CRITICAL,
        (Aspect.BUSINESS, "size"): Label.LARGE_MODULE,
        (Aspect.EFFECTS, "db_write"): Label.WRITES_DATA,
        (Aspect.EFFECTS, "aws_write"): Label.MUTATES_RESOURCES,
        (Aspect.EFFECTS, "aws_data_write"): Label.WRITES_DATA,
        (Aspect.EFFECTS, "aws_call"): Label.CALLS_SERVICES,
        (Aspect.EFFECTS, "es_write"): Label.WRITES_DATA,
        (Aspect.EFFECTS, "http_write"): Label.CALLS_SERVICES,
        (Aspect.EFFECTS, "fs_destructive"): Label.WRITES_DATA,
        (Aspect.EFFECTS, "fs_write"): Label.WRITES_DATA,
        (Aspect.EFFECTS, "subprocess"): Label.CALLS_SERVICES,
        (Aspect.EFFECTS, "job_launch"): Label.LAUNCHES_JOBS,
        (Aspect.EFFECTS, "unsafe"): Label.BYPASSES_SAFETY,
        (Aspect.EFFECTS, "migrations"): Label.SCHEMA,
        (Aspect.EFFECTS, "dependents"): Label.CORE_DEPENDENCY,
        (Aspect.ENTROPY, "long_funcs"): Label.LONG_FUNCTIONS,
        (Aspect.ENTROPY, "longest_func"): Label.LONG_FUNCTIONS,
        (Aspect.ENTROPY, "complex_funcs"): Label.INTRICATE_LOGIC,
        (Aspect.ENTROPY, "avg_complexity"): Label.INTRICATE_LOGIC,
        (Aspect.ENTROPY, "exceptions"): Label.SILENT_FAILURES,
        (Aspect.ENTROPY, "untyped"): Label.UNTYPED,
        (Aspect.ENTROPY, "coupling"): Label.TANGLED,
        (Aspect.ENTROPY, "big_files"): Label.BIG_FILES,
        (Aspect.ENTROPY, "todo"): Label.TECH_DEBT,
        (Aspect.UNVERIFIED, "links"): Label.UNTESTED,
        (Aspect.UNVERIFIED, "ratio"): Label.UNTESTED,
        (Aspect.UNVERIFIED, "line_rate"): Label.UNTESTED,
        (Aspect.UNVERIFIED, "single_scale"): Label.NARROW_TESTS,
        (Aspect.UNVERIFIED, "no_integration"): Label.NO_INTEGRATION_TESTS,
    }
)


class ModuleLabel(BaseModel):
    """One label of a module: its points per aspect, its share of the overall score (`weight`), count and places."""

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
    depends_on: list[str] = []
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


class RatingCache(BaseModel):
    """What rating many revisions shares, so each file version is read once: blob texts and per-content analysis."""

    blobs: dict[str, str] = {}
    syntax: dict[str, FileSyntax] = {}
    signals: dict[str, FileSignals] = {}


# A level runs from 0, the most severe, to 3, the least.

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


# Agents read AGENTS.md as instructions: a summary can't make a link, an image, HTML or fathom's markers.
MAX_SUMMARY = 300
MAX_SUMMARY_LINES = 3
SUMMARY_TEXT = re.compile(r"(?:\w|[ .,;:'\"()/&`?!-])+")


class FolderSummary(BaseModel):
    """What a folder does: one plain sentence of SUMMARY_TEXT's characters, within MAX_SUMMARY(_LINES)."""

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
    """An agent's levels per module and aspect, and a sentence per folder; an invalid entry is dropped, not fatal."""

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
