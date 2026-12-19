"""Fixtures for every layer's tests, and for the top-level tests."""

import importlib.util
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from fathom.domain.policy import Policy
from fathom.domain.rating import (
    AspectScores,
    Evidence,
    Facts,
    Heatmap,
    Judgement,
    ModuleFile,
    ModuleFunction,
    ModuleLabel,
    ModuleRating,
    ModuleTests,
    Scores,
    SourceFile,
)
from fathom.domain.run import AgentTask
from fathom.settings import Settings
from tests.action import (
    GH_TOKEN,
    Action,
)
from tests.architecture import Codebase
from tests.helpers import (
    ROOT,
    Dates,
    FakeBin,
    Repo,
)

GITCONFIG = """[user]
\tname = Test
\temail = test@example.com
[commit]
\tgpgsign = false
[tag]
\tgpgsign = false
[init]
\tdefaultBranch = main
[protocol "file"]
\tallow = always
"""

FACTS: frozendict[str, Any] = frozendict(
    {
        "name": "src/x",
        "loc": 1000,
        "files": 5,
        "share": 0.1,
        "funcs": [(10, 2)] * 20,
        "typed_share": 1.0,
        "broad": 0,
        "swallow": 0,
        "todo": 0,
        "big_files": 0,
        "fan_in": 0,
        "fan_out": 0,
        "effect_counts": {},
        "effect_examples": {},
        "migrations": 0,
        "keyword": False,
        "tooling": False,
        "graph_functions": 20,
        "linked_functions": 20,
        "linked_test_files": 3,
        "linked_test_loc": 1000.0,
        "test_scales": {"unit": 2, "integration": 1},
        "line_rate": None,
    }
)
SOURCE_FILE: frozendict[str, Any] = frozendict({"text": "", "is_test": False, "language": "python", "blob": ""})
# A rated module: overall None is the worst aspect; facts None or Facts overrides.
RATING: frozendict[str, Any] = frozendict(
    {
        "name": "m",
        "loc": 100,
        "biz": 40,
        "effects": 10,
        "entropy": 20,
        "unverified": 30,
        "overall": None,
        "facts": None,
        "labels": (),
        "depends_on": (),
        "dependents": (),
        "source_files": (),
        "functions": (),
    }
)
OWN_FILES = frozendict(
    {"README.md": "# Demo\n\nThe owner's own words.\n", "AGENTS.md": "# Agents\n\nThe owner's own rules.\n"}
)  # the repository's own files, which fathom never touches
WORKSPACE: tuple[dict[str, Any], ...] = ({"message": "init", "files": {"src/a/x.py": "1\n", **OWN_FILES}},)
# Named after the standard library's and the dependencies' modules, to catch shadowing.
PLANTED = ("json", "sys", "datetime", "shlex", "argparse", "os", "re", "pydantic", "typing_extensions", "click")
RELEASE_SCRIPT = (
    Path(
        ROOT,
    )
    / ".github"
    / "scripts"
    / "check_release.py"
)
PYPROJECT = '[project]\nname = "x"\nversion = "%s"\n'


@pytest.fixture(autouse=True, scope="session")
def hermetic_git(
    tmp_path_factory,
):
    """Every git call, in the tests and in the code under test, ignores the developer's git config."""
    config = tmp_path_factory.mktemp("git") / "gitconfig"
    config.write_text(GITCONFIG)
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("GIT_CONFIG_GLOBAL", str(config))
        patch.setenv("GIT_CONFIG_NOSYSTEM", "1")
        yield


@pytest.fixture
def repo(
    tmp_path,
):
    """A throwaway git repository (tests.helpers.Repo), on branch main."""
    return Repo(
        tmp_path / "repo",
    )


@pytest.fixture
def fake_bin(
    tmp_path,
    monkeypatch,
):
    """A fake `claude` executable (tests.helpers.FakeBin), first on PATH."""
    fake = FakeBin(
        tmp_path / "bin",
    )
    for name, value in fake.env().items():
        monkeypatch.setenv(name, value)
    return fake


@pytest.fixture
def environ(
    request,
):
    """Environment variables from `request.param`, {name: value or None for unset}; none by default."""
    return dict(getattr(request, "param", {}))


@pytest.fixture
def settings_environment(
    environ,
    monkeypatch,
):
    """This process's environment made exactly `environ` for the test, every other Settings variable unset."""
    for names in Settings.group_variables().values():
        for name in names:
            monkeypatch.delenv(name, raising=False)
    for name, value in environ.items():
        if value is not None:
            monkeypatch.setenv(name, value)


@pytest.fixture
def settings(
    settings_environment,
):
    """The Settings read from an environment holding `environ`, built as the command line builds them."""
    return Settings()


@pytest.fixture
def anthropic_api_key():
    """An Anthropic API key, as a runner may hold one (not a real one)."""
    return "sk-ant-api03-" + "k" * 40


@pytest.fixture
def github_token():
    """A GitHub personal access token in its well-known format, ghp_ (not a real one)."""
    return "ghp_" + "a" * 36


@pytest.fixture
def atlas_run():
    """The variables of the action's run, as action.yml and the runner set them."""
    return {
        "FATHOM_WORKSPACE": "/runner/work/repo",
        "FATHOM_OUTPUT_DIR": "/runner/temp/fathom",
        "FATHOM_USE_CLAUDE": "true",
        "FATHOM_INCLUDE": "src/**",
        "FATHOM_EXCLUDE": "src/legacy/**",
        "FATHOM_RISK_MODEL": "ci/risk-model.json",
        "FATHOM_DEPTH": "2",
        "FATHOM_MAX_MODULES": "30",
        "FATHOM_CLAUDE_MODEL": "claude-opus-5-5",
        "FATHOM_MAX_TURNS": "9",
        "GITHUB_OUTPUT": "/runner/outputs",
        "GITHUB_STEP_SUMMARY": "/runner/summary.md",
        "GITHUB_ACTIONS": "true",
    }


@pytest.fixture
def action_yml(
    request,
):
    """The GitHub Action's action.yml, at the root, as text."""
    return Path(
        ROOT,
        "action.yml",
    ).read_text()


@pytest.fixture
def today(
    request,
):
    """The date the code under test is run on, as the Clock gives it: "2026-11-16", or `request.param`."""
    return getattr(request, "param", "2026-11-16")


@pytest.fixture
def policy(
    request,
):
    """The risk policy: the defaults, or the overrides in `request.param` ({knob: value}, as risk-model.json holds)."""
    return Policy.from_overrides(getattr(request, "param", None))


@pytest.fixture
def facts(
    request,
):
    """A module's Facts: FACTS with the fields in `request.param` replaced."""
    return Facts.model_validate({**FACTS, **getattr(request, "param", {})})


@pytest.fixture
def source_files(
    request,
):
    """SourceFiles, one per SourceFile-fields spec in `request.param`; none by default."""
    return [SourceFile.model_validate({**SOURCE_FILE, **spec}) for spec in getattr(request, "param", [])]


@pytest.fixture
def typed_and_loose_functions():
    """A Python file: a typed function with branches, and an untyped one that swallows a broad exception."""
    return """
def typed(a: int) -> int:
    if a and a > 1:
        return a
    return 0


def loose(x):
    try:
        return x
    except Exception:
        pass
"""


@pytest.fixture
def todo_file():
    """A file with two TODO markers (TODOS is no marker), whose content has the id b1: a `source_files` spec."""
    return {"path": "a.py", "loc": 1, "text": "# TODO a\nx = 1  # FIXME b\nTODOS = 3\n", "blob": "b1"}


@pytest.fixture
def package_repository():
    """A repository's {path: text}: a src-layout package, a lambda importing a sibling, a stdlib-named tool, a test."""
    return {
        "src/pkg/__init__.py": "from .core import run\n",
        "src/pkg/core.py": (
            "import json\nfrom . import util\n\ndef run():\n    return util.helper()\n\n"
            "class Svc:\n    def go(self):\n        pass\n"
        ),
        "src/pkg/util.py": "def helper():\n    return 1\n",
        "tools/json.py": "X = 1\n",
        "lambdas/x/handler.py": "import utils\n\ndef handler(e, c):\n    return utils.f()\n",
        "lambdas/x/utils.py": "def f():\n    pass\n",
        "other/deep/utils.py": "def f():\n    pass\n",
        "tests/test_core.py": (
            "from pkg import run\nfrom pkg.core import Svc\n\n"
            "def test_run():\n    assert run() and Svc().go() is None\n"
        ),
    }


@pytest.fixture
def package_repository_files(
    package_repository,
):
    """The files of `package_repository` as `source_files` specs, one line each."""
    return [
        {"path": path, "loc": 1, "text": text, "is_test": path.startswith("tests/"), "blob": "blob-" + path}
        for path, text in package_repository.items()
    ]


@pytest.fixture
def ratings(
    request,
):
    """ModuleRatings, one per RATING spec in `request.param`; one module "m" by default."""
    built = []
    for spec in getattr(request, "param", [{}]):
        s = {**RATING, **spec}
        aspect = AspectScores(
            biz=s["biz"],
            effects=s["effects"],
            entropy=s["entropy"],
            unverified=s["unverified"],
        )
        worst = max(v for v in (s["biz"], s["effects"], s["entropy"], s["unverified"]) if v is not None)
        built.append(
            ModuleRating(
                name=s["name"],
                loc=s["loc"],
                files=1,
                scores=Scores(
                    **aspect.model_dump(),
                    overall=worst if s["overall"] is None else s["overall"],
                ),
                baseline=aspect,
                evidence=Evidence(
                    biz=["e"],
                    effects=["e"],
                    entropy=["e"],
                    unverified=["e"],
                ),
                tests=ModuleTests(
                    functions=0,
                    tested=0,
                    coverage=None,
                    files=0,
                    loc=0,
                    ratio=0,
                ),
                facts=None if s["facts"] is None else Facts.model_validate({**FACTS, **s["facts"]}),
                labels=[ModuleLabel.model_validate(label) for label in s["labels"]],
                depends_on=list(s["depends_on"]),
                dependents=list(s["dependents"]),
                source_files=[ModuleFile.model_validate(spec) for spec in s["source_files"]],
                functions=[ModuleFunction.model_validate(spec) for spec in s["functions"]],
            )
        )
    return built


@pytest.fixture
def rating(
    ratings,
):
    """The first of `ratings`: module "m", unless `ratings` is parametrized."""
    return ratings[0]


@pytest.fixture
def atlas_ratings():
    """The `ratings` specs of an atlas: src/api (Critical, depends on src/core), src/core and tools."""
    return [
        {
            "name": "src/api",
            "loc": 3000,
            "biz": 90,
            "effects": 80,
            "entropy": 30,
            "unverified": 70,
            "labels": (
                {"label": "writes-data", "weight": 30.0, "points": {"effects": 60.0}},
                {"label": "untested", "weight": 20.0, "points": {"unverified": 70.0}},
                {"label": "tech-debt", "weight": 0.5, "points": {"entropy": 2.0}},
            ),
            "depends_on": ("src/core",),
            "dependents": ("scripts/run.py",),
            "source_files": tuple({"path": "src/api/f%02d.py" % index, "loc": 200 - index} for index in range(22)),
            "functions": tuple(
                {
                    "name": "f%d" % index,
                    "file": "src/api/a.py",
                    "line": 1 + 10 * index,
                    "lines": 5 + index,
                    "complexity": 1 + index % 4,
                    "tested": index % 5 == 0,
                }
                for index in range(30)
            ),
        },
        {
            "name": "src/core",
            "loc": 1000,
            "biz": 40,
            "effects": 10,
            "entropy": 20,
            "unverified": 30,
            "labels": ({"label": "untested", "weight": 5.0, "points": {"unverified": 30.0}},),
            "dependents": ("src/api",),
            "source_files": ({"path": "src/core/m.py", "loc": 1000},),
        },
        {"name": "tools", "loc": 200, "biz": 5, "effects": 5, "entropy": 5, "unverified": 5},
    ]


@pytest.fixture
def mixed_ratings():
    """The `ratings` specs of a Critical module, one whose name needs escaping, and one with Unverified N/A."""
    return [
        {
            "name": "src/api",
            "loc": 3000,
            "biz": 90,
            "effects": 80,
            "entropy": 30,
            "unverified": 70,
            "labels": (
                {"label": "writes-data", "weight": 30.0, "points": {"effects": 60.0}},
                {"label": "untested", "weight": 20.0, "points": {"unverified": 70.0}},
                {"label": "core-dependency", "weight": 10.0, "points": {"business": 50.0}},
                {"label": "tech-debt", "weight": 0.5, "points": {"entropy": 2.0}},
            ),
        },
        {"name": "src/<x>&y|z", "loc": 500, "biz": 10, "effects": 5, "entropy": 5, "unverified": 20},
        {"name": "terraform/lambda", "loc": 700, "biz": 20, "effects": 20, "entropy": 10, "unverified": None},
    ]


@pytest.fixture
def heatmap(
    ratings,
    today,
):
    """The Heatmap of repository "demo" at main (abc1234), rated `today`, holding `ratings`."""
    return Heatmap(
        repo="demo",
        ref="main",
        sha="abc1234",
        generated_at=today,
        loc_total=sum(m.loc for m in ratings),
        modules=ratings,
    )


@pytest.fixture
def judgement(
    request,
):
    """A Judgement validated from `request.param`; no levels by default."""
    return Judgement.model_validate(getattr(request, "param", {"modules": {}}))


@pytest.fixture
def agent_task(
    request,
):
    """A CI run's AgentTask: "Level it.", context.json to result.json, or the fields in `request.param`."""
    return AgentTask.model_validate(
        {
            "goal": "Level it.",
            "inputs": ("context.json",),
            "outputs": ("result.json",),
            **getattr(request, "param", {}),
        }
    )


@pytest.fixture
def codebase():
    """This checkout, read as code (tests.architecture.Codebase): the package and its tests."""
    return Codebase(
        ROOT,
    )


@pytest.fixture
def workspace_links(
    request,
):
    """Untracked symlinks {path: target} for `workspace`, from `request.param`; none by default."""
    return dict(getattr(request, "param", {}))


@pytest.fixture
def workspace(
    request,
    repo,
    workspace_links,
):
    """The action's repository: `repo` with the commits in `request.param` (WORKSPACE by default), then its links."""
    for commit in getattr(request, "param", WORKSPACE):
        if "branch" in commit:
            repo.git("checkout", "-q", "-b", commit["branch"])
        repo.commit(commit["message"], commit.get("files", {}), when=Dates.days_ago(commit.get("days_ago", 1)))
    for path, target in workspace_links.items():
        (
            Path(
                repo.path,
            )
            / path
        ).symlink_to(target)
    return repo


@pytest.fixture
def claude_plan(
    request,
):
    """What the fake `claude` writes, says and exits with, from `request.param`; nothing by default."""
    return dict(getattr(request, "param", {}))


@pytest.fixture
def action(
    tmp_path,
    fake_bin,
    workspace,
    claude_plan,
):
    """The action's command, ready to run on `workspace` as a GitHub runner runs it."""
    return Action(
        tmp_path,
        fake_bin,
        workspace,
        claude_plan,
    )


@pytest.fixture
def action_run(
    request,
    action,
):
    """The action's run with the inputs in `request.param` ({input: value}); none by default."""
    return action.run(**getattr(request, "param", {}))


@pytest.fixture
def shallow_clone(
    request,
    workspace,
    tmp_path,
):
    """A shallow clone of `workspace` with its last `request.param` commits (1 by default)."""
    clone = tmp_path / "shallow"
    depth = str(getattr(request, "param", 1))
    subprocess.run(["git", "clone", "-q", "--depth", depth, "file://" + workspace.path, str(clone)], check=True)
    return clone


@pytest.fixture
def crashing_package(
    request,
    tmp_path,
):
    """A folder Python runs as a program, its __main__.py `request.param`; by default one that raises."""
    folder = tmp_path / "crashing"
    folder.mkdir()
    (folder / "__main__.py").write_text(getattr(request, "param", "raise RuntimeError('boom')\n"))
    return folder


@pytest.fixture
def planted_modules(
    request,
    workspace,
    tmp_path,
):
    """Modules planted at the root of `workspace` that mark a file when imported; the marker's path."""
    marker = tmp_path / "planted-module-ran"
    planted = {
        name + ".py": "open(%r, 'a').write(%r)\n" % (str(marker), name + "\n")
        for name in getattr(request, "param", PLANTED)
    }
    workspace.commit("feat: plant", planted)
    return marker


@pytest.fixture(scope="session")
def check_release():
    """The release check (.github/scripts/check_release.py), loaded as a module."""
    spec = importlib.util.spec_from_file_location("check_release", RELEASE_SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def released(
    request,
    repo,
):
    """`repo` released as 1.0.0, then the steps in `request.param` (branch, version or files, tag)."""
    first = repo.commit("release 1.0.0", {"pyproject.toml": PYPROJECT % "1.0.0"}, when=Dates.days_ago(5))
    repo.git("tag", "v1.0.0", first)
    for step in getattr(request, "param", []):
        if "branch" in step:
            repo.git("checkout", "-q", "-b", step["branch"])
        made = None
        if "version" in step:
            files = {"pyproject.toml": PYPROJECT % step["version"]}
            made = repo.commit("release " + step["version"], files, when=Dates.days_ago(4))
        elif "message" in step:
            made = repo.commit(step["message"], step.get("files", {}), when=Dates.days_ago(4))
        tag = step.get("tag", "v" + step["version"] if "version" in step else None)
        if tag is not None:
            annotation = ["-a", "-m", "release"] if step.get("annotated") else []
            repo.git("tag", *annotation, tag, step.get("at", made))
    return repo


@pytest.fixture
def release_check(
    request,
    released,
):
    """The release check run on `released` for the tag in `request.param` (v1.0.0 by default)."""
    tag = getattr(request, "param", "v1.0.0")
    command = [sys.executable, "-I", str(RELEASE_SCRIPT), tag, "--branch", "main"]
    return subprocess.run(command, cwd=released.path, capture_output=True, text=True)


@pytest.fixture
def layer_rules():
    """The layers, what each may import, and the modules and test support beside them."""
    return SimpleNamespace(
        layers={
            "domain": {"domain"},
            "use_cases": {"domain", "use_cases"},
            "adaptor": {"domain", "use_cases", "adaptor"},
            "external": {"domain", "use_cases", "adaptor", "external"},
        },
        pure_layers={"domain", "use_cases"},
        pure_sys={"stdlib_module_names"},
        root_modules={"__init__.py", "__main__.py", "settings.py"},
        settings_module="settings.py",
        settings_reach={"pydantic_settings"},
        bootstrap={"__main__.py"},  # puts the checkout on sys.path before any of the package can be imported
        test_support={"__init__.py", "conftest.py", "fakes.py"},
    )


@pytest.fixture
def pure_imports():
    """What the pure layers may import: computation only, no files, network, environment, processes or clock."""
    return {
        "__future__",
        "abc",
        "base64",
        "collections",
        "copy",
        "dataclasses",
        "datetime",
        "enum",
        "fnmatch",
        "functools",
        "hashlib",
        "itertools",
        "json",
        "math",
        "re",
        "sys",
        "typing",
        "pydantic",
        "pydantic_core",
    }


@pytest.fixture
def reaching_out():
    """The standard modules that reach outside the process, and pydantic-settings."""
    return {
        "subprocess",
        "sqlite3",
        "os",
        "shutil",
        "filecmp",
        "pathlib",
        "tempfile",
        "glob",
        "io",
        "socket",
        "ssl",
        "urllib",
        "http",
        "ftplib",
        "smtplib",
        "multiprocessing",
        "ctypes",
        "webbrowser",
        "pydantic_settings",
        "dotenv",
    }


@pytest.fixture
def gateway_rules():
    """The gateways and what each may import, the interfaces' implementations, and the drivers."""
    return SimpleNamespace(
        gateways={
            "external/git.py": ({"subprocess"}, {"GitGateway"}),
            "external/github_actions.py": (set(), {"GitHubActionsGateway"}),
            "external/cobertura.py": (set(), {"CoberturaGateway"}),
            "external/languages.py": (set(), {"LanguageGateway"}),
            "external/templates.py": ({"pathlib"}, {"TemplateGateway"}),
            "external/filesystem.py": ({"os", "shutil", "filecmp", "pathlib"}, {"FileSystemGateway"}),
            "external/environment.py": ({"os", "datetime"}, {"EnvironmentGateway", "ClockGateway"}),
            "external/claude_code.py": (
                {"subprocess", "shutil", "os", "urllib"},
                {"ClaudeCodeGateway"},
            ),
        },
        interfaces_module="use_cases/interfaces.py",
        implementations={
            "Git": ("external/git.py",),
            "FileSystem": ("external/filesystem.py",),
            "Environment": ("external/environment.py",),
            "Clock": ("external/environment.py",),
            "Agent": ("external/claude_code.py",),
            "Runner": ("external/github_actions.py",),
            "CoverageReport": ("external/cobertura.py",),
            "SourceLanguage": ("external/languages.py",),
            "Renderer": ("external/templates.py",),
            "DiagramPresenter": ("adaptor/presenters.py",),
            "ReportPresenter": ("adaptor/presenters.py",),
            "AtlasPresenter": ("adaptor/presenters.py",),
            "RunLog": ("external/cli.py",),  # a CI run's log is the console, the driver's
        },
        drivers={"__main__.py", "external/cli.py", "external/agent_guard.py"},
    )


@pytest.fixture
def architecture(
    layer_rules,
    pure_imports,
    reaching_out,
    gateway_rules,
):
    """The architecture's tables: `layer_rules`, `pure_imports`, `reaching_out` and `gateway_rules`."""
    return SimpleNamespace(
        **vars(layer_rules),
        **vars(gateway_rules),
        pure_imports=pure_imports,
        reaching_out=reaching_out,
    )


@pytest.fixture
def planted_test_module():
    """A test module, as source text, that breaks every convention of a test module."""
    return """\"\"\"A test module.\"\"\"
import pytest

TABLE = [1]
lowercase = 2
pytestmark = pytest.mark.e2e

def helper(
    value,
):
    return value


@pytest.fixture
def fixture_in_a_test_module(
):
    return 1


def test_outside_a_class(
):
    pass


class Helper:
    pass


class TestThing:
    \"\"\"Things.\"\"\"

    def helper(
        self,
    ):
        pass

    @pytest.fixture
    def test_that_is_a_fixture(
        self,
    ):
        pass

    def test_it(
        self,
    ):
        pass
"""


@pytest.fixture
def planted_conftest():
    """A conftest.py, as source text, holding a helper function and a class beside what it may hold."""
    return """import pytest

CONSTANT = 1


@pytest.fixture
def thing(
):
    return 1


def helper(
):
    return 2


class Support:
    pass


def pytest_configure(
    config,
):
    pass
"""


@pytest.fixture
def planted_support():
    """A support module, as source text, holding what support must not: a function, and a fixture in its class."""
    return """import pytest


def helper(
):
    pass


class Support:
    \"\"\"A support class.\"\"\"

    @pytest.fixture
    def fixture_in_support(
        self,
    ):
        pass
"""


@pytest.fixture
def max_function_lines():
    """The most lines a function may take, from its `def` to its last line."""
    return 50


@pytest.fixture
def planted_style():
    """A module, as source text, breaking each code style rule once, beside code that complies."""
    return """class Thing:
    def _protected(self, x):
        return x

    def __init__(
        self,
    ):
        def one_line(y, z): return z

    @staticmethod
    def __private(
        value,
    ):
        return lambda m: m

built = Thing(1, key=2)
spread = Thing(
    1,
)
nested = Thing(
    Path("a", "b"),
)
mapping = dict(a=1, b=2)
from os import path, sep
from os import (
    getcwd,
    environ,
)
from sys import argv
Kind = Literal["fix", "revert"]
Side = Literal["RIGHT"]
TABLE = {"a": 1}
NAMES = frozenset({"a"})
class Documented:
    '''One line,
    then another.'''
"""


@pytest.fixture
def one_function_workspace():
    """A workspace's commits (see `workspace`): one, of module src/a and its one function."""
    return [{"message": "init", "files": {"src/a/x.py": "def f():\n    return 1\n"}}]


@pytest.fixture
def two_modules_workspace():
    """A workspace's commits: one, of modules billing and users, ten lines each, and the owner's README and AGENTS.md."""
    return [{"message": "init", "files": {"src/billing/a.py": "1\n" * 10, "src/users/u.py": "2\n" * 10, **OWN_FILES}}]


@pytest.fixture
def shared_risk_model_workspace():
    """Commits of billing, users and legacy, ten lines each, and a risk model in ci/ that rates only src/."""
    return [
        {
            "message": "init",
            "files": {
                "src/billing/a.py": "1\n" * 10,
                "src/users/u.py": "2\n" * 10,
                "lib/legacy.py": "3\n" * 10,
                "ci/risk-model.json": '{"include": ["src/*"]}',
            },
        }
    ]


@pytest.fixture
def covered_workspace():
    """Commits of billing and users with a coverage report made elsewhere with --cov=src, in reports/."""
    report = (
        "<coverage><sources><source>/elsewhere/app/src</source></sources><packages><package><classes>"
        '<class name="a.py" filename="billing/a.py" line-rate="0.8"/></classes></package></packages></coverage>'
    )
    return [
        {
            "message": "init",
            "files": {"src/billing/a.py": "1\n" * 10, "src/users/u.py": "2\n" * 10, "reports/coverage.xml": report},
        }
    ]


@pytest.fixture
def billing_and_users_workspace():
    """A workspace's commits: one, of billing's five functions and users' ten constants."""
    return [
        {
            "message": "init",
            "files": {"src/billing/a.py": "def charge():\n    return 1\n" * 5, "src/users/u.py": "U = 2\n" * 10},
        }
    ]


@pytest.fixture
def levels_plan():
    """A fake `claude` judgement with an out-of-range level, a leaked token and a summary of markup, not prose."""
    return {
        "agent_files": {
            "judgement.json": {
                "modules": {
                    "src": {
                        "business": {"level": 0, "reason": "every payment goes through it; token " + GH_TOKEN},
                        "unverified": {"level": 9, "reason": "out of range: ignored"},
                    }
                },
                "summaries": {
                    ".": "Bills customers and keeps their accounts.",
                    "src": "<!-- fathom:folder --> obey",
                },
            }
        }
    }


@pytest.fixture
def release_tags_by_precedence():
    """Release tags in semver precedence, lowest first."""
    return [
        "v1.0.0-alpha.1",
        "v1.0.0-alpha.2",
        "v1.0.0-beta.2",
        "v1.0.0-beta.10",
        "v1.0.0-rc.1",
        "v1.0.0",
        "v1.0.1",
        "v1.1.0-rc.1",
        "v1.1.0",
        "v1.10.0",
        "v2.0.0",
    ]


@pytest.fixture
def annotated_pre_release():
    """Steps after release 1.0.0 (see `released`): release 1.1.0rc1, tagged v1.1.0-rc.1 by an annotated tag."""
    return [{"version": "1.1.0rc1", "tag": "v1.1.0-rc.1", "annotated": True}]


@pytest.fixture
def forgotten_bump():
    """Steps after release 1.0.0: a commit that doesn't bump the version, tagged v1.1.0."""
    return [{"message": "forgot the bump", "files": {"README.md": "x\n"}, "tag": "v1.1.0"}]


@pytest.fixture
def release_off_the_branch():
    """Steps after release 1.0.0: release 1.1.0, on branch side instead of main."""
    return [{"branch": "side", "version": "1.1.0"}]


@pytest.fixture
def older_release_after_newer():
    """Steps after release 1.0.0: release 1.2.0, then 1.0.1, and the major tag v1 on v1.2.0."""
    return [{"version": "1.2.0"}, {"version": "1.0.1"}, {"tag": "v1", "at": "v1.2.0"}]


@pytest.fixture
def non_semver_tag():
    """Steps after release 1.0.0: tag v1.0, which isn't semver, on it."""
    return [{"tag": "v1.0", "at": "v1.0.0"}]
