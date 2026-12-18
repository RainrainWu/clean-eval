"""Fixtures for the use cases' tests: a mock per interface, the models only use cases take, and static assets."""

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
    """The in-memory file system behind `fs`, holding `files` and `links`; relative paths resolve against /work."""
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
    """A FileSystem MagicMock answering through `memory_fs`; `request.param` holds configure_mock's keywords."""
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
    """The commits `git` holds, oldest first: MemoryGit.commit's arguments per commit, from `request.param`."""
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
    """A Git MagicMock answering through `memory_git`; `request.param` holds configure_mock's keywords."""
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
    """A SourceLanguage MagicMock reading Python through a MemoryLanguage; `request.param` configures it."""
    mock = MagicMock(
        spec=SourceLanguage,
        wraps=MemoryLanguage(),
    )
    mock.configure_mock(**getattr(request, "param", {}))
    return mock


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
    """An Environment answering from `environ`'s set variables, every value a secret; its home is /home/user."""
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
    """A CoverageReport whose coverage.xml holds the line rates in `request.param`; no report by default."""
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
    """An AtlasPresenter rendering cards, the index and AGENTS.md sections as plain text; configurable."""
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


@pytest.fixture
def graph(
    request,
):
    """A knowledge Graph validated from `request.param` over EMPTY_GRAPH; empty by default."""
    return Graph.model_validate({**EMPTY_GRAPH, **getattr(request, "param", {})})


@pytest.fixture
def rating_cache(
    request,
):
    """A RatingCache: empty, or validated from `request.param` (`blobs`, `syntax`, `signals`)."""
    return RatingCache.model_validate(getattr(request, "param", {}))


@pytest.fixture
def agent(
    request,
):
    """An Agent finishing with status 0 and an empty transcript; `request.param` holds configure_mock's keywords."""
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


@pytest.fixture
def run_folders():
    """The folders of a CI run on /repo: the workspace /repo, and /out with the context and the agent's folder."""
    return RunFolders(
        workspace="/repo",
        out="/out",
        context="/out/context",
        agent="/out/agent",
    )


@pytest.fixture
def files_before_a_run():
    """An earlier run's output folder, as `files` takes it, plus a file that isn't the run's."""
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
    """A fake GH_TOKEN: a secret nothing the agent leaves may keep."""
    return "ghs_" + "t" * 36


@pytest.fixture
def empty_agent_folder():
    """The files of a run whose agent wrote nothing: a .keep file in the agent's folder."""
    return {"/out/agent/.keep": ""}


@pytest.fixture
def first_commit_files():
    """The files of the first commit of `sources_history`, "init" ({path: text}): a module and its test."""
    return {"src/a.py": "def f():\n    return 1\n", "tests/test_a.py": "from src.a import f\n"}


@pytest.fixture
def second_commit_files():
    """The files the "change" commit writes: an edit, a generated file, one later lost, a huge one, a document."""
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
    """Two commits, as `history` takes them: "init" and "change"."""
    return [{"subject": "init", "files": first_commit_files}, {"subject": "change", "files": second_commit_files}]


@pytest.fixture
def tracked_paths(
    first_commit_files,
    second_commit_files,
):
    """What git tracks in the working tree of `sources_history`, sorted, the staged symlink included."""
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
    """The working tree of `sources_history` at /repo: src/gone.py lost, src/a.py edited, one untracked file."""
    tree = {**first_commit_files, **second_commit_files, "src/a.py": edited_source, "src/untracked.py": "U = 1\n"}
    return {"/repo/" + path: text for path, text in tree.items() if path != "src/gone.py"}


@pytest.fixture
def staged_symlink():
    """The staged symlink src/link.py, as `links` takes it, to a file outside the repository."""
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
    """The `source_files` of `demo_snapshot`: src/api/a.py and b.py, src/core/c.py and `unit_test_file`."""
    return [
        {"path": "src/api/a.py", "loc": 300, "text": "def f(x: int) -> int:\n    return x\n"},
        {"path": "src/api/b.py", "loc": 300},
        {"path": "src/core/c.py", "loc": 100, "text": core_source},
        unit_test_file,
    ]


@pytest.fixture
def api_and_core_graph():
    """The graph of `api_and_core_sources`: src/api/a.py links to src/core/c.py, and its f is tested."""
    return {
        "nodes": {
            "src/api/a.py::f": ("Function", "src/api/a.py", False),
            "src/core/c.py::g": ("Function", "src/core/c.py", False),
        },
        "links": {"src/api/a.py": {"src/core/c.py"}},
        "tested": {"src/api/a.py::f": {"tests/unit/test_a.py"}},
        "stats": {"source": "fake", "nodes": 2, "edges": 1},
    }


@pytest.fixture
def core_test_source():
    """The source of tests/test_c.py, which tests src/core/c.py (`core_source`)."""
    return "from src.core.c import g\n"


@pytest.fixture
def core_history(
    core_source,
    core_test_source,
):
    """One commit, "init": src/core/c.py and its test."""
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
    """`core_history`, then a commit "more" adding src/core/d.py."""
    return [*core_history, {"subject": "more", "files": {"src/core/d.py": added_module_source}}]


@pytest.fixture
def docs_only_history():
    """A history without Python source, as `history` takes it: one commit, "docs", of a README."""
    return [{"subject": "docs", "files": {"README.md": "# r\n"}}]


@pytest.fixture
def docs_only_checkout():
    """The working tree of `docs_only_history` at /repo, as `files` takes it."""
    return {"/repo/README.md": "# r\n"}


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
    """The `files` of a repository whose AGENTS.md files an earlier run touched."""
    stale = AGENTS_MARKERS[0] + "\nstale\n" + AGENTS_MARKERS[1] + "\n"
    return {
        "/repo/AGENTS.md": "# Rules\n\nKeep it  tidy.\n\n" + stale + "\n## After\n",
        "/repo/src/core/AGENTS.md": stale,
        "/repo/src/api/AGENTS.md": "# The API\n",
    }


@pytest.fixture
def folder_summaries():
    """A judgement's folder summaries: the root's, src's, and one deeper than any map (src/core)."""
    return {".": "Rates the shop.", "src": "Serves the shop.", "src/core": "The core."}


@pytest.fixture
def stale_atlas_files():
    """An earlier run's atlas folder: a removed module's card, a hand-written page and a card that isn't Markdown."""
    return {
        "/repo/docs/atlas/src/gone.md": CARD_MARKER + "\n# src/gone\n",
        "/repo/docs/atlas/notes.md": "# Our notes\n",
        "/repo/docs/atlas/src/old.txt": CARD_MARKER + "\n",
    }


@pytest.fixture
def diagram_replies():
    """What the DiagramPresenter answers: an SVG, and a README block that str.format fills from the call."""
    block = MARKERS[0] + "\n![map]({1})\n<!-- fathom:fingerprint={2} -->\n" + MARKERS[1] + "\n"
    return {"svg.return_value": "<svg/>", "readme_block.side_effect": block.format}


@pytest.fixture
def agent_levels(
    gh_token,
):
    """judgement.json as the agent may write it: a level whose reason quotes `gh_token`, and a non-aspect entry."""
    return '{"modules": {"m": {"business": {"level": 0, "reason": "read %s"}, "nope": {"level": 9}}}}' % gh_token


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
    """Two rated modules: "a", with the facts behind its scores, and "b", whose Unverified doesn't apply."""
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
