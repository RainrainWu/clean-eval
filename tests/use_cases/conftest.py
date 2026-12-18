"""Fixtures for the use cases' tests: the external dependencies, one MagicMock per interface of
fathom/use_cases/interfaces.py, which a test passes to the use case under test; the domain models that only the
use cases take; and the static assets the tests feed the use cases or check against.

- The mocks are specced to their interface, so a use case can only use what the interface declares.
- `git` and `fs` are stateful: they answer through an in-memory repository and file system (tests/use_cases/fakes.py,
  contract-tested against the real gateways in tests/external/) and record every call. Their contents come from the
  data fixtures `history`, `files` and `links`.
- The others (`clock`, `env`, `coverage`, `agent`, `runner`, `run_log`, `diagram_presenter`,
  `report_presenter`) are autospecced: a call that doesn't match the interface's signature fails. `clock`, `env` and
  `coverage` answer from data (`today`, `environ`, their param); `request.param` configures the rest, as
  `configure_mock`'s keywords (`{"run.return_value": AgentRun(...), "readme_block.return_value": "..."}`).
- The data fixtures `graph` and `rating_cache` add the models the use cases take to the cross-layer ones of
  tests/conftest.py.
- The static assets (a CI run's folders and files, the sources and histories a rating reads, a run's files,
  ...) take no param; each sits under a section comment naming what it serves. A test names
  one in its decorators with pytest-lazy-fixtures' `lf`, as a whole param or inside one
  (`@pytest.mark.parametrize("history", [lf("core_history")], indirect=True)`, `{"GH_TOKEN": lf("gh_token")}`), and
  derives a variant with `lfc`.

A test can still change one call of any mock (`fs.read_text.side_effect = HeatmapError("...")`) and assert on the calls
(`runner.set_outputs.assert_called_once_with(...)`)."""

import json
import os
from typing import Any
from unittest.mock import (
    MagicMock,
    create_autospec,
)

import pytest

from fathom.domain.rating import (
    Graph,
    LineCoverage,
    RatingCache,
    Snapshot,
    Sources,
)
from fathom.domain.run import (
    AgentRun,
    RunFolders,
    Secrets,
)
from fathom.use_cases.heatmap import MAX_FILE_BYTES
from fathom.use_cases.interfaces import (
    Agent,
    AtlasPresenter,
    Clock,
    CoverageReport,
    DiagramPresenter,
    Environment,
    FileSystem,
    Git,
    ReportPresenter,
    RunLog,
    Runner,
    SourceLanguage,
)
from fathom.use_cases.rules.agents import AGENTS_MARKERS
from fathom.use_cases.rules.atlas import CARD_MARKER
from fathom.use_cases.rules.heatmap import MARKERS
from tests.use_cases.fakes import (
    MemoryFileSystem,
    MemoryGit,
    MemoryLanguage,
)

EMPTY_GRAPH: frozendict[str, Any] = frozendict({"nodes": {}, "links": {}, "tested": {}, "stats": {}})

# The file system, the repository and the source language: in memory, recording every call.


@pytest.fixture
def files(
    request,
):
    """The files `fs` starts with: {path: text}, from `request.param`; none when not parametrized."""
    return dict(getattr(request, "param", {}))


@pytest.fixture
def links(
    request,
):
    """The symlinks `fs` starts with: {path: target}, from `request.param`; none when not parametrized."""
    return dict(getattr(request, "param", {}))


@pytest.fixture
def memory_fs(
    files,
    links,
):
    """The in-memory file system behind `fs`, holding `files` and `links` (POSIX paths; relative ones resolve against
    /work). Read it to check what the code under test left behind without recording a call on `fs`."""
    store = MemoryFileSystem(
        files,
    )
    for path, target in links.items():
        store.link(path, target)
    return store


@pytest.fixture
def fs(
    request,
    memory_fs,
):
    """A FileSystem: a MagicMock that answers through `memory_fs`. `request.param` configures it (configure_mock's
    keywords), e.g. to make one method fail."""
    mock = MagicMock(
        spec=FileSystem,
        wraps=memory_fs,
    )
    mock.sep = memory_fs.sep
    mock.configure_mock(**getattr(request, "param", {}))
    return mock


@pytest.fixture
def history(
    request,
):
    """The commits `git` holds, oldest first: one dict of MemoryGit.commit's arguments per commit (`subject`, `files`
    {path: text}, `when` (a datetime or an ISO date), `author`, `remove`), from `request.param`; none when not
    parametrized."""
    return list(getattr(request, "param", []))


@pytest.fixture
def memory_git(
    history,
):
    """The in-memory repository behind `git`: "demo" at /repo, on branch main, with the commits of `history`."""
    store = MemoryGit()
    for commit in history:
        store.commit(**commit)
    return store


@pytest.fixture
def shas(
    memory_git,
):
    """The shas of the commits of `history`, oldest first."""
    return [c["sha"] for c in memory_git.commits]


@pytest.fixture
def git(
    request,
    memory_git,
):
    """A Git: a MagicMock that answers through `memory_git`. `request.param` configures it (configure_mock's
    keywords), e.g. to make one method answer otherwise."""
    mock = MagicMock(
        spec=Git,
        wraps=memory_git,
    )
    mock.configure_mock(**getattr(request, "param", {}))
    return mock


@pytest.fixture
def language(
    request,
):
    """A SourceLanguage: a MagicMock that reads Python through a MemoryLanguage. `request.param` configures it
    (configure_mock's keywords), e.g. `{"generated.side_effect": ...}` for a language that marks generated files."""
    mock = MagicMock(
        spec=SourceLanguage,
        wraps=MemoryLanguage(),
    )
    mock.configure_mock(**getattr(request, "param", {}))
    return mock


# The other dependencies: autospecced, configured by `request.param`.


@pytest.fixture
def clock(
    today,
):
    """A Clock whose today() is the `today` fixture."""
    mock = create_autospec(Clock, instance=True)
    mock.today.return_value = today
    return mock


@pytest.fixture
def env(
    environ,
):
    """An Environment answering from `environ` (tests/conftest.py), without its None (unset) variables, every value of
    which is a secret (a test's environment holds only what it means); its home is /home/user."""
    variables = {name: value for name, value in environ.items() if value is not None}
    mock = create_autospec(Environment, instance=True)
    mock.variables.side_effect = lambda: dict(variables)
    mock.secrets.side_effect = lambda: Secrets(
        values=tuple(variables.values()),
    )
    mock.paths.side_effect = lambda name: [path for path in variables.get(name, "").split(os.pathsep) if path.strip()]
    mock.home.return_value = "/home/user"
    return mock


@pytest.fixture
def coverage(
    request,
):
    """A CoverageReport whose report, coverage.xml, holds the line rates ({path: share of lines covered}) in
    `request.param`; no report when not parametrized."""
    rates = dict(getattr(request, "param", {}))
    mock = create_autospec(CoverageReport, instance=True)
    mock.line_rates.return_value = LineCoverage(
        report="coverage.xml" if rates else None,
        line_rates=rates,
    )
    return mock


@pytest.fixture
def diagram_presenter(
    request,
):
    """A DiagramPresenter; `request.param` configures it (configure_mock's keywords)."""
    mock = create_autospec(DiagramPresenter, instance=True)
    mock.configure_mock(**getattr(request, "param", {}))
    return mock


@pytest.fixture
def report_presenter(
    request,
):
    """A ReportPresenter; `request.param` configures it (configure_mock's keywords)."""
    mock = create_autospec(ReportPresenter, instance=True)
    mock.configure_mock(**getattr(request, "param", {}))
    return mock


@pytest.fixture
def atlas_presenter(
    request,
):
    """An AtlasPresenter: a card is the card marker and its module's name, the index its fingerprint's comment, an
    AGENTS.md section its summary and a blank line (when it has one), then each row's name and link; `request.param` configures it (configure_mock's keywords)."""
    mock = create_autospec(AtlasPresenter, instance=True)
    mock.configure_mock(
        **{
            "card.side_effect": lambda card: "%s\n# %s\n" % (CARD_MARKER, card.module),
            "index.side_effect": lambda index: "<!-- fathom:atlas fingerprint=%s -->\n" % index.fingerprint,
            "agents_section.side_effect": lambda section: (
                "%s\n%s%s\n%s\n"
                % (
                    AGENTS_MARKERS[0],
                    section.summary + "\n\n" if section.summary else "",
                    " ".join("%s=%s" % (row.name, row.link) for row in section.rows),
                    AGENTS_MARKERS[1],
                )
            ),
            **getattr(request, "param", {}),
        }
    )
    return mock


# The domain models that only the use cases take.


@pytest.fixture
def graph(
    request,
):
    """A knowledge Graph, validated from `request.param` (Graph fields over EMPTY_GRAPH: `nodes`, `links`, `tested`,
    and `stats` when it matters); an empty graph when not parametrized."""
    return Graph.model_validate({**EMPTY_GRAPH, **getattr(request, "param", {})})


@pytest.fixture
def rating_cache(
    request,
):
    """What rating many revisions shares (a RatingCache): empty, or validated from `request.param` (`blobs`, `syntax`,
    `signals`)."""
    return RatingCache.model_validate(getattr(request, "param", {}))


# A CI run's agent, runner and log.


@pytest.fixture
def agent(
    request,
):
    """An Agent, which finishes (status 0) with an empty transcript unless `request.param` configures it
    (configure_mock's keywords), e.g. `{"run.return_value": AgentRun(status=1, transcript="...")}` or
    `{"require.side_effect": ...}`."""
    mock = create_autospec(Agent, instance=True)
    mock.run.return_value = AgentRun(
        status=0,
        transcript="",
    )
    mock.configure_mock(**getattr(request, "param", {}))
    return mock


@pytest.fixture
def runner():
    """A Runner, recording the step outputs and the job summary a CI run reports."""
    return create_autospec(Runner, instance=True)


@pytest.fixture
def run_log():
    """A RunLog, recording the steps, warnings and texts a CI run reports."""
    return create_autospec(RunLog, instance=True)


# A CI run (use_cases/ci.py, and the action's run of the heat map): its folders, what the
# runner holds before it, its environment, and the secret nothing the agent leaves may keep.


@pytest.fixture
def run_folders():
    """The folders of a CI run on /repo (RunFolders): the workspace /repo, and the output folder /out with the context
    and the agent's folder in it."""
    return RunFolders(
        workspace="/repo",
        out="/out",
        context="/out/context",
        agent="/out/agent",
    )


@pytest.fixture
def files_before_a_run():
    """What a runner holds before a run, as `files` takes it: an earlier run's output folder (its context, the agent's
    result, the report, the transcript, and a file that isn't the run's)."""
    return {
        "/out/context/old.json": "{}",
        "/out/agent/result.json": "{}",
        "/out/report.md": "old",
        "/out/claude.log": "old",
        "/out/keep.txt": "not the run's",
    }


@pytest.fixture
def run_environment():
    """The variables of a CI run on /repo with its outputs in /out (the folders of `run_folders`)."""
    return {"FATHOM_WORKSPACE": "/repo", "FATHOM_OUTPUT_DIR": "/out"}


@pytest.fixture
def gh_token():
    """The GitHub token a runner holds as GH_TOKEN (not a real one): a secret that no transcript, and nothing else the
    agent leaves, may keep."""
    return "ghs_" + "t" * 36


@pytest.fixture
def empty_agent_folder():
    """The files of a run whose agent wrote nothing, as `files` takes them: a .keep file, which makes the output folder
    and the agent's folder in it."""
    return {"/out/agent/.keep": ""}


# The sources a rating reads (use_cases/heatmap.py): a history of two commits, the second adding a generated file, a
# huge one and one the working tree has lost; and the working tree, which differs from it.


@pytest.fixture
def first_commit_files():
    """The files of the first commit of `sources_history`, "init" ({path: text}): a module and its test."""
    return {"src/a.py": "def f():\n    return 1\n", "tests/test_a.py": "from src.a import f\n"}


@pytest.fixture
def second_commit_files():
    """The files the second commit of `sources_history`, "change", writes ({path: text}): src/a.py changed, a generated
    file, src/gone.py (which the working tree has lost), a file too big to read, and a document."""
    return {
        "src/a.py": "def f():\n    return 2\n",
        "src/x_pb2.py": "X = 1\n",
        "src/gone.py": "G = 1\n",
        "src/huge.py": "#\n" * (MAX_FILE_BYTES // 2 + 1),
        "docs/n.md": "n\n",
    }


@pytest.fixture
def sources_history(
    first_commit_files,
    second_commit_files,
):
    """A history of two commits, as `history` takes it: "init" (`first_commit_files`), then "change"
    (`second_commit_files`)."""
    return [{"subject": "init", "files": first_commit_files}, {"subject": "change", "files": second_commit_files}]


@pytest.fixture
def tracked_paths(
    first_commit_files,
    second_commit_files,
):
    """What git tracks in the working tree of `sources_history`, sorted: its last commit's files, and a symlink that is
    staged (`staged_symlink`)."""
    return sorted({*first_commit_files, *second_commit_files, "src/link.py"})


@pytest.fixture
def edited_source():
    """src/a.py as the working tree of `sources_history` holds it: edited since the last commit."""
    return "def f():\n    return 3\n"


@pytest.fixture
def working_tree_files(
    first_commit_files,
    second_commit_files,
    edited_source,
):
    """The working tree of `sources_history` at /repo, as `files` takes it: the last commit without src/gone.py, with
    src/a.py edited (`edited_source`) and an untracked file."""
    tree = {**first_commit_files, **second_commit_files, "src/a.py": edited_source, "src/untracked.py": "U = 1\n"}
    return {"/repo/" + path: text for path, text in tree.items() if path != "src/gone.py"}


@pytest.fixture
def staged_symlink():
    """The symlink in the working tree of `sources_history`, as `links` takes it: src/link.py, which git has staged, to
    a file outside the repository."""
    return {"/repo/src/link.py": "/etc/hosts"}


@pytest.fixture
def demo_snapshot():
    """The snapshot rated: repository "demo" at main (abc1234), read from /r."""
    return Snapshot(
        repo="demo",
        ref="main",
        sha="abc1234",
        root="/r",
    )


@pytest.fixture
def demo_sources(
    demo_snapshot,
    source_files,
):
    """The Sources rated: `source_files`, of `demo_snapshot`, with no manifest."""
    return Sources(
        snapshot=demo_snapshot,
        files=source_files,
    )


@pytest.fixture
def core_source():
    """The source of src/core/c.py: a function that writes to a database (an INSERT, then a commit)."""
    return "def g(con):\n    con.execute('INSERT INTO t VALUES (1)')\n    con.commit()\n"


@pytest.fixture
def unit_test_file():
    """A unit test, as `source_files` takes a file: tests/unit/test_a.py, of 50 lines."""
    return {"path": "tests/unit/test_a.py", "loc": 50, "is_test": True}


@pytest.fixture
def api_and_core_sources(
    core_source,
    unit_test_file,
):
    """The files of `demo_snapshot`, as `source_files` takes them: src/api/a.py (a typed function) and b.py, of 300
    lines each; src/core/c.py (`core_source`), of 100; and `unit_test_file`."""
    return [
        {"path": "src/api/a.py", "loc": 300, "text": "def f(x: int) -> int:\n    return x\n"},
        {"path": "src/api/b.py", "loc": 300},
        {"path": "src/core/c.py", "loc": 100, "text": core_source},
        unit_test_file,
    ]


@pytest.fixture
def api_and_core_graph():
    """The knowledge graph of `api_and_core_sources`, as `graph` takes it: src/api/a.py links to src/core/c.py, and its
    function f is tested by tests/unit/test_a.py."""
    return {
        "nodes": {
            "src/api/a.py::f": ("Function", "src/api/a.py", False),
            "src/core/c.py::g": ("Function", "src/core/c.py", False),
        },
        "links": {"src/api/a.py": {"src/core/c.py"}},
        "tested": {"src/api/a.py::f": {"tests/unit/test_a.py"}},
        "stats": {"source": "fake", "nodes": 2, "edges": 1},
    }


# Rating a repository: one commit of a module that writes to a database and its test, its working tree, and a second
# commit; and a repository without Python source.


@pytest.fixture
def core_test_source():
    """The source of tests/test_c.py, which tests src/core/c.py (`core_source`)."""
    return "from src.core.c import g\n"


@pytest.fixture
def core_history(
    core_source,
    core_test_source,
):
    """A history of one commit, "init", as `history` takes it: src/core/c.py (`core_source`) and its test
    (`core_test_source`)."""
    return [{"subject": "init", "files": {"src/core/c.py": core_source, "tests/test_c.py": core_test_source}}]


@pytest.fixture
def core_checkout(
    core_source,
    core_test_source,
):
    """The working tree of `core_history` at /repo, as `files` takes it."""
    return {"/repo/src/core/c.py": core_source, "/repo/tests/test_c.py": core_test_source}


@pytest.fixture
def core_line_rates():
    """The line rates the coverage report of `core_checkout` holds: src/core/c.py has half its lines covered."""
    return {"src/core/c.py": 0.5}


@pytest.fixture
def added_module_source():
    """The source of src/core/d.py, the module file the second commit of `two_commit_core_history` adds."""
    return "def h():\n    pass\n"


@pytest.fixture
def two_commit_core_history(
    core_history,
    added_module_source,
):
    """`core_history`, then a second commit, "more", which adds one module file, src/core/d.py
    (`added_module_source`)."""
    return [*core_history, {"subject": "more", "files": {"src/core/d.py": added_module_source}}]


@pytest.fixture
def docs_only_history():
    """A history without Python source, as `history` takes it: one commit, "docs", of a README."""
    return [{"subject": "docs", "files": {"README.md": "# r\n"}}]


@pytest.fixture
def docs_only_checkout():
    """The working tree of `docs_only_history` at /repo, as `files` takes it."""
    return {"/repo/README.md": "# r\n"}


# Summarizing a heat map and refreshing the README: a reviewer's levels, the README's and the diagram's paths, and what
# the DiagramPresenter answers; and in a CI run, the levels the agent writes.


@pytest.fixture
def critical_business_levels():
    """A reviewer's levels, as `judgement` takes them: module "m"'s Business Impact at level 0, the Critical band."""
    return {"modules": {"m": {"business": {"level": 0, "reason": "r"}}}}


@pytest.fixture
def readme_path():
    """The README whose heat-map section is refreshed."""
    return "/repo/README.md"


@pytest.fixture
def svg_path():
    """The heat map's diagram, beside the README in its docs/ folder."""
    return "/repo/docs/risk-heatmap.svg"


@pytest.fixture
def atlas_folder():
    """The atlas folder, beside the README in its docs/ folder."""
    return "/repo/docs/atlas"


@pytest.fixture
def agents_md_files():
    """The `files` of a repository whose AGENTS.md files an earlier run touched: the root's holds its own rules and a
    stale section; src/core's holds only a section, and src/api's only its own text."""
    stale = AGENTS_MARKERS[0] + "\nstale\n" + AGENTS_MARKERS[1] + "\n"
    return {
        "/repo/AGENTS.md": "# Rules\n\nKeep it  tidy.\n\n" + stale + "\n## After\n",
        "/repo/src/core/AGENTS.md": stale,
        "/repo/src/api/AGENTS.md": "# The API\n",
    }


@pytest.fixture
def folder_summaries():
    """A judgement's summaries of the atlas ratings' folders: the root's (by its key ".") and src's, plus one of a
    folder deeper than any map (src/core)."""
    return {".": "Rates the shop.", "src": "Serves the shop.", "src/core": "The core."}


@pytest.fixture
def stale_atlas_files():
    """The `files` of an atlas folder an earlier run left: the card of a module since removed, a page of the
    repository's own beside it, and a card that is not Markdown."""
    return {
        "/repo/docs/atlas/src/gone.md": CARD_MARKER + "\n# src/gone\n",
        "/repo/docs/atlas/notes.md": "# Our notes\n",
        "/repo/docs/atlas/src/old.txt": CARD_MARKER + "\n",
    }


@pytest.fixture
def diagram_replies():
    """What the DiagramPresenter answers, as `diagram_presenter` takes it (configure_mock's keywords): an SVG, and a
    README block between the markers that holds the image link and the fingerprint it is given (str.format fills them
    in from the call's arguments)."""
    block = MARKERS[0] + "\n![map]({1})\n<!-- fathom:fingerprint={2} -->\n" + MARKERS[1] + "\n"
    return {"svg.return_value": "<svg/>", "readme_block.side_effect": block.format}


@pytest.fixture
def agent_levels(
    gh_token,
):
    """judgement.json as the agent may write it: module "m"'s Business Impact at level 0, with a reason that quotes
    `gh_token`, and an entry that is no aspect, at level 9."""
    return '{"modules": {"m": {"business": {"level": 0, "reason": "read %s"}, "nope": {"level": 9}}}}' % gh_token


# A run's files (use_cases/store.py): text that isn't JSON, a heat map's modules, a file that is no heat map, a
# judgement, and a policy in a checkout.


@pytest.fixture
def policy_file():
    """Where a repository keeps its policy's overrides, risk-model.json, relative to its root."""
    return ".fathom/risk-model.json"


@pytest.fixture
def not_json():
    """Text that is not JSON."""
    return "{nope"


@pytest.fixture
def two_rated_modules():
    """Two rated modules, as `ratings` takes them: "a", with the facts behind its scores, and "b", whose Unverified
    aspect doesn't apply."""
    return [{"name": "a", "loc": 10, "facts": {"name": "a"}}, {"name": "b", "loc": 20, "unverified": None}]


@pytest.fixture
def not_a_heatmap():
    """JSON that is no heat map: a repository with one module that has nothing but a name."""
    return json.dumps({"repo": "x", "modules": [{"name": "m"}]})


@pytest.fixture
def partly_valid_judgement():
    """A judgement file's text: module "m"'s Business Impact at a valid level, and its Entropy at one out of range."""
    return json.dumps({"modules": {"m": {"business": {"level": 1, "reason": "core"}, "entropy": {"level": 7}}}})


@pytest.fixture
def checkout_policy_file(
    policy_file,
):
    """`policy_file` in the checkout at /repo."""
    return "/repo/" + policy_file


@pytest.fixture
def deeper_policy():
    """A risk-model.json that splits modules four folders deep."""
    return json.dumps({"depth": 4})
