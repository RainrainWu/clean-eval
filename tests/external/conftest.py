"""Fixtures of tests/external: real gateways over temporary folders, and mocks of what they call out to."""

import base64
import datetime as dt
import io
import json
import os
import subprocess
import urllib.parse
import urllib.request
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import (
    MagicMock,
    create_autospec,
)

import pytest
from click.testing import CliRunner

from fathom.domain.run import (
    RunFolders,
)
from fathom.external.claude_code import ClaudeCodeGateway
from fathom.external.filesystem import FileSystemGateway
from fathom.external.git import GitGateway
from fathom.external.language_profiles import (
    GO,
    PYTHON,
    RUST,
)
from fathom.external.languages import LanguageGateway
from fathom.external.templates import TemplateGateway
from fathom.use_cases.interfaces import Environment
from tests.external.fakes import (
    ClaudeProcess,
    TokenEndpoint,
)
from tests.helpers import (
    ROOT,
    CommandLine,
    Contents,
    Dates,
)
from tests.use_cases.fakes import (
    MemoryFileSystem,
    MemoryGit,
    MemoryLanguage,
)

PACKAGE = os.path.join(ROOT, "fathom")  # what `python -I` runs: the checkout's package, as the skills and the action
SANDBOX_FOLDERS = ("base", "ws", "ctx", "agent")


@pytest.fixture
def process_env(
    environ,
    monkeypatch,
):
    """This process's environment, with `environ`'s variables set and its None ones unset."""
    for name, value in environ.items():
        if value is None:
            monkeypatch.delenv(name, raising=False)
        else:
            monkeypatch.setenv(name, value)
    return os.environ


@pytest.fixture
def github_app_token():
    """A GitHub App's token, ghs_, as a runner's GH_TOKEN holds one (not a real one)."""
    return "ghs_" + "z" * 36


@pytest.fixture
def github_app_token_basic(
    github_app_token,
):
    """The base64 authorization value actions/checkout persists in .git/config for the app token."""
    return base64.b64encode(("x-access-token:" + github_app_token).encode()).decode()


@pytest.fixture
def variables_of_each_kind():
    """Variables of each kind the environment gateway reads: a path list, empty, plain and unset."""
    return {
        "FATHOM_ROOTS": os.pathsep.join(["/a", "", "/b c"]),
        "FATHOM_EMPTY": "",
        "FATHOM_X": "1",
        "FATHOM_UNSET": None,
    }


@pytest.fixture
def history(
    request,
):
    """The commits of the repository under test, oldest first, as MemoryGit.commit's arguments; none by default."""
    return list(getattr(request, "param", []))


@pytest.fixture
def repo(
    repo,
    history,
):
    """The throwaway repository of tests/conftest.py, holding the commits of `history`."""
    for commit in history:
        for removed in commit.get("remove", ()):
            Path(
                repo.path,
                removed,
            ).unlink()
        repo.commit(commit["subject"], commit.get("files"), commit.get("when"))
    return repo


@pytest.fixture
def git(
    request,
    history,
):
    """A Git holding `history`: GitGateway on `repo`, or MemoryGit with `request.param` "MemoryGit"."""
    if getattr(request, "param", "GitGateway") == "MemoryGit":
        fake = MemoryGit()
        for commit in history:
            fake.commit(**commit)
        return fake
    return GitGateway(
        request.getfixturevalue("repo").path,
    )


@pytest.fixture
def shas(
    request,
    git,
    history,
):
    """The shas of the commits of `history`, oldest first, as `git` holds them."""
    if isinstance(git, MemoryGit):
        return [commit["sha"] for commit in git.commits]
    if not history:
        return []
    return request.getfixturevalue("repo").git("rev-list", "--reverse", "HEAD").split()


@pytest.fixture
def python_language(
    request,
):
    """A Python SourceLanguage: the gateway, or MemoryLanguage with `request.param` "MemoryLanguage"."""
    if getattr(request, "param", "LanguageGateway") == "MemoryLanguage":
        return MemoryLanguage()
    return LanguageGateway(
        PYTHON,
    )


@pytest.fixture
def aws_clients():
    """A Python file that writes S3 objects twice, publishes once and creates then deletes a bucket."""
    return (
        "import boto3\n"
        "s3 = boto3.client('s3')\n"
        "s3.put_object(Bucket='b')\n"
        "s3.delete_object(Bucket='b')\n"
        "sns.publish(TopicArn='t')\n"
        "s3.create_bucket(Bucket='b')\n"
        "s3.delete_bucket(Bucket='b')\n"
    )


@pytest.fixture
def background_jobs():
    """A Python file that runs a command to completion, then starts a process, a Celery task and a Step Function."""
    return (
        "import boto3, subprocess\n"
        "from celery import shared_task\n"
        "subprocess.run(['git', 'status'])\n"
        "subprocess.Popen(['worker'])\n"
        "report.delay(7)\n"
        "sfn.start_execution(stateMachineArn='m')\n"
    )


@pytest.fixture
def flat_package():
    """A package that re-exports its core, with imports by full dotted name or relative, and a test."""
    return {
        "app/__init__.py": "from .core import run\n",
        "app/core.py": "import json\nfrom app import util\n\ndef run():\n    return util.helper()\n",
        "app/util.py": "def helper():\n    return 1\n",
        "tests/test_core.py": "import app.core\n\ndef test_run():\n    assert app.core.run()\n",
    }


@pytest.fixture
def nested_definitions():
    """The text of a Python file that defines a function, a class with a method, and a function inside a function."""
    return "def top():\n    def inner():\n        pass\n\nclass Svc:\n    def go(self, x):\n        return len(x)\n"


@pytest.fixture
def go_shop():
    """A Go module example.com/shop: package store (database, files), package api, tests and generated files."""
    return {
        "go.mod": "module example.com/shop\n\ngo 1.22\n",
        "store/store.go": (
            'package store\n\nimport (\n\t"database/sql"\n\t"os"\n)\n\n// Save writes an order.\n'
            "func Save(db *sql.DB, id int) error {\n"
            '\t_, err := db.Exec("INSERT INTO orders VALUES (?)", id)\n'
            "\tif err != nil && id > 0 {\n\t\treturn err\n\t}\n\treturn nil\n}\n\n"
            "func Purge(path string) {\n\t_ = os.Remove(path)\n}\n"
        ),
        "store/store_test.go": (
            'package store\n\nimport "testing"\n\nfunc TestSave(t *testing.T) {\n'
            '\tif Save(nil, 0) == nil {\n\t\tt.Log("ok")\n\t}\n}\n'
        ),
        "store/order.pb.go": "package store\n\ntype Order struct{}\n",
        "api/api.go": (
            'package api\n\nimport (\n\t"fmt"\n\n\t"example.com/shop/store"\n)\n\ntype Handler struct{}\n\n'
            "func (h *Handler) Order(id any) string {\n\tdefer func() {\n\t\tif r := recover(); r != nil {\n\t\t}\n"
            '\t}()\n\tswitch id.(type) {\n\tcase int:\n\t\treturn fmt.Sprint(store.Save(nil, 1))\n\t}\n\treturn ""\n}\n'
        ),
        "api/api_test.go": (
            'package api_test\n\nimport (\n\t"testing"\n\n\t"example.com/shop/api"\n)\n\n'
            "func TestOrder(t *testing.T) {\n\th := &api.Handler{}\n\th.Order(1)\n}\n"
        ),
        "api/kind_string.go": '// Code generated by stringer. DO NOT EDIT.\n\npackage api\n\nfunc (k Kind) String() string { return "" }\n',
    }


@pytest.fixture
def go_shop_history(
    go_shop,
):
    """`go_shop` in one commit, as `history` takes it."""
    return [{"subject": "init", "files": go_shop}]


@pytest.fixture
def go_shop_profile():
    """Go's coverage profile of `go_shop`: store.go 3 of 4 statements, api.go none, one foreign file."""
    return (
        "mode: set\n"
        "example.com/shop/store/store.go:9.38,11.25 2 1\n"
        "example.com/shop/store/store.go:11.25,13.3 1 0\n"
        "example.com/shop/store/store.go:11.25,13.3 1 1\n"
        "example.com/shop/store/store.go:17.25,19.2 1 0\n"
        "example.com/shop/api/api.go:11.41,13.3 2 0\n"
        "example.com/other/x.go:1.1,2.2 5 5\n"
    )


@pytest.fixture
def go_workspace():
    """A go.work of two modules: services/billing, which imports libs/money."""
    return {
        "go.work": "go 1.22\n\nuse (\n\t./services/billing\n\t./libs/money\n)\n",
        "services/billing/go.mod": "module example.com/billing\n\ngo 1.22\n",
        "services/billing/charge.go": (
            'package billing\n\nimport "example.com/money"\n\nfunc Charge(a money.Amount) money.Amount {\n'
            "\treturn a\n}\n"
        ),
        "libs/money/go.mod": "module example.com/money\n\ngo 1.22\n",
        "libs/money/money.go": "package money\n\ntype Amount int\n",
    }


@pytest.fixture
def go_workspace_profile():
    """Go's coverage profile of `go_workspace` (coverage.out): charge.go fully covered, money.go half."""
    return (
        "mode: count\n"
        "example.com/billing/charge.go:5.48,7.2 1 3\n"
        "example.com/money/money.go:3.1,3.10 1 1\n"
        "example.com/money/money.go:4.1,4.10 1 0\n"
    )


@pytest.fixture
def polyglot_history(
    go_shop,
    package_repository,
    rust_workspace,
):
    """One commit holding Python, Go (under go/) and Rust (under rust/), as `history` takes it."""
    go = {"go/" + path: text for path, text in go_shop.items()}
    go["go/go.mod"] = "module example.com/shop\n"
    rust = {"rust/" + path: text for path, text in rust_workspace.items()}
    return [{"subject": "init", "files": {**package_repository, **go, **rust}}]


@pytest.fixture
def go_signals():
    """A Go file with one of each signal: branches, `any`, panic and recover, and swallowed errors."""
    return (
        "package a\n\n"
        "func Typed(n int, c chan int) (int, error) {\n\tif n > 0 && n < 9 {\n\t\tfor i := 0; i < n; i++ {\n\t\t}\n\t}\n"
        "\tselect {\n\tcase <-c:\n\tcase c <- 1:\n\t}\n\treturn n, nil\n}\n\n"
        "func (s *Svc) Loose(x any) {\n\tdefer func() { recover() }()\n\tpanic(x)\n}\n\n"
        "func Empty() interface{} {\n\t_ = f()\n\tv, _ := g()\n\terr := h(v)\n\tif err != nil {\n\t\t// ignored\n\t}\n"
        "\treturn nil\n}\n"
    )


# How the command line rated `billing_history` before it read source through a language.


@pytest.fixture
def billing_ratings():
    """The working tree of `billing_history` as rated before languages."""
    return {
        "src/billing/core.py": (123, {"biz": 45, "effects": 3, "entropy": 12, "unverified": 100, "overall": 75}),
        "src/billing/models.py": (80, {"biz": 45, "effects": 0, "entropy": 16, "unverified": 20, "overall": 37}),
        "src/users": (2, {"biz": 1, "effects": 0, "entropy": 12, "unverified": 100, "overall": 54}),
    }


@pytest.fixture
def billing_first_ratings():
    """The first commit of `billing_history` as rated before languages."""
    return {
        "src/billing/core.py": (123, {"biz": 55, "effects": 8, "entropy": 12, "unverified": 100, "overall": 78}),
        "src/users": (90, {"biz": 27, "effects": 0, "entropy": 13, "unverified": 100, "overall": 70}),
        "src/billing/models.py": (80, {"biz": 45, "effects": 0, "entropy": 16, "unverified": 20, "overall": 37}),
    }


@pytest.fixture
def odd_names_history():
    """A commit of a.py, then one adding names that need quoting: src/résumé.py and src/we"ird.py."""
    return [
        {"subject": "init", "files": {"a.py": "1\n"}, "when": Dates.days_ago(2)},
        {"subject": "odd names", "files": {"src/résumé.py": "2\n", 'src/we"ird.py': "3\n"}, "when": Dates.days_ago(1)},
    ]


@pytest.fixture
def contract_history():
    """Two commits by Test: src/a.py and docs/n.md, then PR #2 changing, adding and removing files."""
    return [
        {
            "subject": "init",
            "files": {"src/a.py": "a\n", "docs/n.md": "n\n"},
            "when": dt.datetime(2026, 3, 1, 12, tzinfo=dt.timezone.utc),
            "author": "Test",
        },
        {
            "subject": "feat: b (#2)",
            "files": {"src/a.py": "a2\n", "src/b.py": "b\n"},
            "when": dt.datetime(2026, 3, 2, 12, tzinfo=dt.timezone.utc),
            "author": "Test",
            "remove": ["docs/n.md"],
        },
    ]


@pytest.fixture
def coverage_report():
    """A Cobertura coverage report (coverage.xml): src/a.py has 75% of its lines covered."""
    return '<coverage><class name="a" filename="src/a.py" line-rate="0.75"/></coverage>'


@pytest.fixture
def source_relative_report(
    root,
):
    """A pytest-cov report with --cov=src: pkg/x.py 60% covered, and gone.py, not in the tree."""
    return (
        "<coverage><sources><source>%s/src</source></sources><packages><package><classes>"
        '<class name="x.py" filename="pkg/x.py" line-rate="0.6"/><class name="gone.py" filename="gone.py" line-rate="1"/>'
        "</classes></package></packages></coverage>" % root
    )


@pytest.fixture
def other_machine_report():
    """A Cobertura report from another machine's /home/runner/.../src/pkg: x.py 90% covered."""
    return (
        "<coverage><sources><source>/home/runner/work/app/app/src/pkg</source></sources><packages><package><classes>"
        '<class name="x.py" filename="x.py" line-rate="0.9"/></classes></package></packages></coverage>'
    )


@pytest.fixture
def deeper_coverage_report():
    """Another coverage.xml, put deeper than `coverage_report`: src/a.py 10% covered."""
    return '<coverage><class name="a" filename="src/a.py" line-rate="0.1"/></coverage>'


@pytest.fixture
def root(
    tmp_path,
):
    """A temporary folder for file-system tests, as its real path (no symlink on the way)."""
    return str(tmp_path.resolve())


@pytest.fixture
def files(
    request,
):
    """The files `fs` starts with: {path under `root`: text}, from `request.param`; none when not parametrized."""
    return dict(getattr(request, "param", {}))


@pytest.fixture
def links(
    request,
):
    """The symlinks `fs` starts with, {path: target} under `root`; none by default; a target may dangle."""
    return dict(getattr(request, "param", {}))


@pytest.fixture
def fs(
    request,
    root,
    files,
    links,
):
    """A FileSystem of `files` and `links`: FileSystemGateway, or MemoryFileSystem by `request.param`."""
    if getattr(request, "param", "FileSystemGateway") == "MemoryFileSystem":
        fake = MemoryFileSystem()
        for path, text in files.items():
            fake.write_text(os.path.join(root, path), text)
        for path, target in links.items():
            fake.link(os.path.join(root, path), os.path.join(root, target))
        return fake
    Contents.write(root, files)
    for path, target in links.items():
        link = Path(
            root,
            path,
        )
        link.parent.mkdir(parents=True, exist_ok=True)
        link.symlink_to(os.path.join(root, target))
    return FileSystemGateway()


@pytest.fixture
def sandbox(
    tmp_path,
):
    """The CI agent's real folders under `base`: workspace `ws`, context `ctx`, output `agent`, and their roots."""
    base = tmp_path.resolve()
    for folder in ("ws/.git", "ctx", "agent"):
        Path(
            base,
            folder,
        ).mkdir(parents=True)
    Path(
        base,
        "secret.txt",
    ).write_text("")
    Path(
        base,
        "ws",
        "link.txt",
    ).symlink_to(
        Path(
            base,
            "secret.txt",
        )
    )
    return SimpleNamespace(
        base=str(base),
        ws=str(base / "ws"),
        ctx=str(base / "ctx"),
        agent=str(base / "agent"),
        read_roots=[str(base / "ws"), str(base / "ctx")],
        write_roots=[str(base / "agent")],
    )


@pytest.fixture
def tool_input(
    request,
    sandbox,
):
    """A tool call's input from `request.param`, with "<base>", "<ws>", "<ctx>", "<agent>" resolved; {}."""
    text = json.dumps(getattr(request, "param", {}))
    for name in SANDBOX_FOLDERS:
        text = text.replace("<%s>" % name, getattr(sandbox, name))
    return json.loads(text)


@pytest.fixture
def stdin(
    request,
    sandbox,
):
    """The hook's stdin in memory: `request.param` as JSON (or a str as is), sandbox names resolved; empty."""
    param = getattr(request, "param", "")
    text = param if isinstance(param, str) else json.dumps(param)
    for name in SANDBOX_FOLDERS:
        text = text.replace("<%s>" % name, getattr(sandbox, name))
    return io.StringIO(
        text,
    )


@pytest.fixture
def stderr():
    """The hook's stderr, in memory (read it with getvalue())."""
    return io.StringIO()


@pytest.fixture
def guard_env(
    request,
    sandbox,
):
    """The mocked Environment the hook reads its roots from; `request.param` replaces a variable's folders."""
    roots = {
        "FATHOM_GUARD_READ_ROOTS": ["ws", "ctx"],
        "FATHOM_GUARD_WRITE_ROOTS": ["agent"],
        **getattr(request, "param", {}),
    }
    mock = create_autospec(Environment, instance=True)
    mock.paths.side_effect = lambda name: [getattr(sandbox, folder) for folder in roots.get(name, [])]
    return mock


@pytest.fixture
def cli_runner():
    """Runs the command line in-process through click; uncaught exceptions propagate."""
    return CliRunner(
        catch_exceptions=False,
    )


@pytest.fixture
def run_cli():
    """Runs `python -I <checkout>/fathom <arguments>` in a subprocess; returns the CompletedProcess."""
    return CommandLine(
        PACKAGE,
    ).run


@pytest.fixture
def cli_commands():
    """The commands of the command line, in the order its usage (`fathom --help`) lists them."""
    return [
        "action",
        "guard",
        "publish",
        "rate",
        "report",
    ]


@pytest.fixture
def billing_history():
    """A tested billing module and a users module on it; then a users change adding docs and infra."""
    return [
        {
            "subject": "init",
            "files": {
                "src/billing/core.py": "import requests\n\ndef charge(x):\n    return requests.post('u', json=x)\n"
                + "\n".join("def f%d(a):\n    return a\n" % number for number in range(60)),
                "src/billing/models.py": "class Invoice:\n    pass\n" * 40,
                "src/users/api.py": (
                    "from src.billing.core import charge\n\ndef sign_up(u):\n    return charge(u)\n" * 30
                ),
                "tests/test_core.py": "from src.billing.core import charge\n\ndef test_charge():\n    assert charge\n",
            },
            "when": Dates.days_ago(4),
        },
        {
            "subject": "feat: users",
            "files": {
                "src/users/api.py": "def sign_up(u):\n    return u\n",
                "docs/x.md": "doc\n",
                "infra/main.tf": "resource {}\n",
            },
            "when": Dates.days_ago(2),
        },
    ]


@pytest.fixture
def app_with_readme_history():
    """An app module and the owner's README and AGENTS.md, committed two days ago."""
    return [
        {
            "subject": "init",
            "files": {"app/a.py": "def a():\n    return 1\n", "README.md": "# App\n", "AGENTS.md": "# Rules\n"},
            "when": Dates.days_ago(2),
        }
    ]


@pytest.fixture
def v1_policy_history():
    """A module and a .fathom/risk-model.json of the v1 model, which doesn't validate, committed a day ago."""
    return [
        {
            "subject": "init",
            "files": {"a/b.py": "x = 1\n", ".fathom/risk-model.json": '{"window_days": 30}'},
            "when": Dates.days_ago(1),
        }
    ]


GUARD = "python -I /action/fathom guard || exit 2"  # the PreToolUse hook the composition root passes


@pytest.fixture
def agent_variables(
    anthropic_api_key,
):
    """A runner's environment the agent could inherit: PATH and the API key, and tokens it must not see."""
    return {
        "PATH": "/usr/bin:/bin",
        "ANTHROPIC_API_KEY": anthropic_api_key,
        "GH_TOKEN": "ghs_" + "t" * 36,
        "SOME_RUNNER_TOKEN": "x" * 20,
    }


@pytest.fixture
def ci_without_credentials():
    """A CI runner's variables, without Claude credentials."""
    return {"PATH": "/usr/bin", "GITHUB_ACTIONS": "true"}


@pytest.fixture
def ci_with_a_key(
    ci_without_credentials,
    anthropic_api_key,
):
    """A CI runner's variables, with an Anthropic API key."""
    return {**ci_without_credentials, "ANTHROPIC_API_KEY": anthropic_api_key}


@pytest.fixture
def token_request():
    """What the runner sets for a job with `id-token: write`: the OIDC endpoint and its bearer token."""
    return {
        "ACTIONS_ID_TOKEN_REQUEST_URL": "https://token.actions.example/idtoken?api-version=2.0",
        "ACTIONS_ID_TOKEN_REQUEST_TOKEN": "request-" + "r" * 32,
    }


@pytest.fixture
def federated_job(
    ci_without_credentials,
    token_request,
):
    """A CI job that signs in keyless: the federation rule, the organization and its OIDC token request."""
    return {
        **ci_without_credentials,
        "ANTHROPIC_FEDERATION_RULE_ID": "fdrl_example",
        "ANTHROPIC_ORGANIZATION_ID": "00000000-0000-4000-8000-000000000000",
        **token_request,
    }


@pytest.fixture
def federated_job_without_id_token(
    federated_job,
):
    """`federated_job` without `id-token: write`: the runner sets no means to request the OIDC token (None: unset)."""
    return {**federated_job, "ACTIONS_ID_TOKEN_REQUEST_URL": None, "ACTIONS_ID_TOKEN_REQUEST_TOKEN": None}


@pytest.fixture
def npm_installs(
    request,
):
    """A mock subprocess.run for npm installs; each call ends as `request.param` says (exit, out, err)."""
    reply = getattr(request, "param", {})
    run = create_autospec(subprocess.run)
    run.return_value = subprocess.CompletedProcess(
        ["npm"],
        reply.get("exit", 0),
        reply.get("out", "added 1 package"),
        reply.get("err", ""),
    )
    return run


@pytest.fixture
def claude_runs(
    request,
    monkeypatch,
    npm_installs,
):
    """A mock subprocess.Popen for claude, its run shaped by `request.param` (exit, out, timeouts, interrupted)."""
    outcome = getattr(request, "param", {})
    popen = create_autospec(subprocess.Popen)
    popen.identity_tokens = []
    if isinstance(outcome, BaseException):
        popen.side_effect = outcome
    else:
        process = popen.return_value
        process.communicate.side_effect = ClaudeProcess(
            popen,
            outcome,
        ).communicate
        process.returncode = process.poll.return_value = None  # running, until the wait ends
    monkeypatch.setattr(
        "fathom.external.claude_code.subprocess",
        SimpleNamespace(
            **{**vars(subprocess), "run": npm_installs, "Popen": popen},
        ),
    )
    return popen


@pytest.fixture
def oidc_tokens(
    request,
    monkeypatch,
):
    """A mock urlopen for GitHub's OIDC endpoint: `request.param` replies in turn, then "jwt-<n>"."""
    endpoint = TokenEndpoint(
        getattr(request, "param", []),
    )
    urlopen = create_autospec(urllib.request.urlopen, side_effect=endpoint.respond)
    monkeypatch.setattr(
        "fathom.external.claude_code.urllib",
        SimpleNamespace(
            parse=urllib.parse,
            request=SimpleNamespace(
                **{**vars(urllib.request), "urlopen": urlopen},
            ),
        ),
    )
    return urlopen


@pytest.fixture
def claude_installed(
    request,
    monkeypatch,
):
    """Whether `claude` is on the PATH (`request.param`, True by default), as a mock shutil.which."""
    which = MagicMock(
        return_value="/usr/bin/claude" if getattr(request, "param", True) else None,
    )
    monkeypatch.setattr(
        "fathom.external.claude_code.shutil",
        SimpleNamespace(
            which=which,
        ),
    )
    return which


@pytest.fixture
def run_folders(
    request,
    tmp_path,
):
    """A CI run's folders under tmp_path; the output folder is `request.param` ("out" by default)."""
    base = tmp_path.resolve()
    out = base / getattr(request, "param", "out")
    folders = RunFolders(
        workspace=str(base / "ws"),
        out=str(out),
        context=str(out / "context"),
        agent=str(out / "agent"),
    )
    for folder in (folders.workspace, folders.context, folders.agent):
        Path(
            folder,
        ).mkdir(parents=True)
    return folders


@pytest.fixture
def skills_folder(
    tmp_path,
):
    """The skills the agent follows: a folder beside the run's holding the fathom skill's SKILL.md."""
    folder = str(tmp_path.resolve() / "skills")
    Contents.write(folder, {"fathom/SKILL.md": "# Fathom\n"})
    return folder


@pytest.fixture
def claude_code(
    environ,
    settings,
    run_folders,
    skills_folder,
    claude_runs,
    claude_installed,
    oidc_tokens,
):
    """The Claude Code gateway of a run in `run_folders`, with its CLI, PATH and OIDC endpoint mocked."""
    variables = {name: value for name, value in environ.items() if value is not None}
    return ClaudeCodeGateway(
        FileSystemGateway(),
        settings,
        variables,
        GUARD,
        run_folders.out,
        skills_folder,
    )


@pytest.fixture
def rust_workspace():
    """A Cargo workspace: crate shop-core (modules, inline and outside tests) and binary shop-api."""
    return {
        "Cargo.toml": '[workspace]\nmembers = ["crates/*"]\n',
        "crates/core/Cargo.toml": '[package]\nname = "shop-core"\nversion = "0.1.0"\n',
        "crates/core/src/lib.rs": "pub mod orders;\nmod util;\n",
        "crates/core/src/orders.rs": (
            "mod pricing;\nuse crate::util::round;\nuse self::pricing::total;\n\n"
            "pub fn place(items: &[u32]) -> u32 {\n    let sum = total(items);\n"
            "    if sum > 100 && items.len() > 1 {\n        round(sum)\n    } else {\n        sum\n    }\n}\n"
        ),
        "crates/core/src/orders/pricing.rs": "pub fn total(items: &[u32]) -> u32 {\n    items.iter().sum()\n}\n",
        "crates/core/src/util.rs": (
            "use std::fs;\n\npub fn round(value: u32) -> u32 {\n"
            '    let _ = fs::remove_file("/tmp/cache");\n'
            "    match value.checked_div(10) {\n        Some(v) => v * 10,\n        None => 0,\n    }\n}\n\n"
            "#[cfg(test)]\nmod tests {\n    use super::*;\n\n    #[test]\n    fn rounds_down() {\n"
            "        assert_eq!(round(123), 120);\n    }\n}\n"
        ),
        "crates/core/tests/orders.rs": (
            "use shop_core::orders::place;\n\n#[test]\nfn places_an_order() {\n    assert_eq!(place(&[1, 2]), 3);\n}\n"
        ),
        "crates/api/Cargo.toml": '[package]\nname = "shop-api"\nversion = "0.1.0"\n',
        "crates/api/src/main.rs": (
            "use shop_core::orders::place;\n\nfn main() {\n    let client = reqwest::Client::new();\n"
            "    let total = place(&[1, 2, 3]);\n"
            '    client.post("http://x").body(total.to_string()).send().unwrap();\n}\n'
        ),
    }


@pytest.fixture
def rust_workspace_history(
    rust_workspace,
):
    """`rust_workspace` in one commit, as `history` takes it."""
    return [{"subject": "init", "files": rust_workspace}]


@pytest.fixture
def llvm_cov_report():
    """cargo-llvm-cov's report of `rust_workspace`: orders.rs half covered, util.rs fully, a dependency's."""
    return (
        '<?xml version="1.0" ?>\n<coverage line-rate="0.6">\n<sources></sources>\n<packages><package name="shop">'
        "<classes>"
        '<class name="orders" filename="/home/runner/work/shop/shop/crates/core/src/orders.rs" line-rate="0.5"/>'
        '<class name="util" filename="/home/runner/work/shop/shop/crates/core/src/util.rs" line-rate="1"/>'
        '<class name="dep" filename="/home/runner/.cargo/registry/src/serde/lib.rs" line-rate="0.9"/>'
        "</classes></package></packages>\n</coverage>\n"
    )


@pytest.fixture
def rust_signals():
    """A Rust file with one of each signal: branches, unwrap, expect, panic, swallowed errors, a test module."""
    return (
        "fn typed(n: u32) -> u32 {\n    if n > 0 && n < 9 {\n        for _i in 0..n {}\n    }\n"
        "    match n {\n        0 => 1,\n        1 => 2,\n        _ => 3,\n    }\n}\n\n"
        "impl<T> Store<T> {\n    fn load(&self) -> String {\n        let text = read().unwrap();\n"
        '        let v = parse(&text).expect("valid");\n        if v.is_empty() {\n            panic!("empty");\n'
        "        }\n        loop {\n            break;\n        }\n        text\n    }\n}\n\n"
        "fn careless() {\n    let _ = save();\n    match save() {\n        Ok(_) => {}\n        Err(_) => {}\n"
        "    }\n    while false {}\n}\n\n"
        "#[cfg(test)]\nmod tests {\n    use super::*;\n\n    #[test]\n    fn checks() {\n"
        "        typed(1);\n        let _ = careless();\n        read().unwrap();\n    }\n}\n"
    )


@pytest.fixture
def rust_nested_modules():
    """A crate whose a/inner.rs reaches b through `super::super`, with a.rs and b/mod.rs."""
    return {
        "Cargo.toml": '[package]\nname = "x"\n',
        "src/lib.rs": "mod a;\nmod b;\n",
        "src/a.rs": "mod inner;\nuse inner::f;\n",
        "src/a/inner.rs": "use super::super::b::g;\npub fn f() {}\n",
        "src/b/mod.rs": "pub fn g() {}\n",
    }


@pytest.fixture
def renderer():
    """The real TemplateGateway, over fathom's own template files."""
    return TemplateGateway()


@pytest.fixture
def python_helper_calls():
    """Python source: `run` calls `step`, and `orphan` calls nothing."""
    return "def run():\n    return step()\n\n\ndef step():\n    return 1\n\n\ndef orphan():\n    return 2\n"


@pytest.fixture
def go_helper_calls():
    """Go source: `run` calls `step`, and `orphan` calls nothing."""
    return "func run() int {\n\treturn step()\n}\n\nfunc step() int {\n\treturn 1\n}\n\nfunc orphan() int {\n\treturn 2\n}\n"


@pytest.fixture
def rust_helper_calls():
    """Rust source: `run` calls `step`, and `orphan` calls nothing."""
    return "fn run() -> i32 {\n    step()\n}\n\nfn step() -> i32 {\n    1\n}\n\nfn orphan() -> i32 {\n    2\n}\n"


@pytest.fixture
def python_classes():
    """Python source: `Store` with a constructor and `add`, `Empty` with a constructor alone, and a `build` function."""
    return (
        "class Store:\n"
        "    def __init__(self):\n"
        "        self.items = []\n\n"
        "    def add(self, item):\n"
        "        self.items.append(item)\n\n\n"
        "class Empty:\n"
        "    def __init__(self):\n"
        "        pass\n\n\n"
        "def build():\n"
        "    return Store()\n"
    )


@pytest.fixture
def python_commands():
    """A click group with commands: one named after its function, one named in its decorator, over several lines."""
    return (
        "@click.group()\n"
        "def cli():\n"
        "    pass\n\n\n"
        "def options(command):\n"
        "    return command\n\n\n"
        "def usage():\n"
        "    return 'help'\n\n\n"
        "@cli.command(\n"
        "    help=usage(),\n"
        ")\n"
        "@options\n"
        "def max_turns():\n"
        "    pass\n\n\n"
        "@cli.command(name='publish')\n"
        "def write():\n"
        "    pass\n\n\n"
        "def plain():\n"
        "    pass\n"
    )


@pytest.fixture
def python_word_strings():
    """Python source whose strings hold single words, a phrase and a path."""
    return 'ARGS = ["rate", "--depth", \'2\', "two words", "src/a.py"]\n'


@pytest.fixture
def marked_tests():
    """A pytest module marked e2e, with a parametrized test and a string that only spells a mark."""
    return (
        "import pytest\n\n"
        "pytestmark = pytest.mark.e2e\n\n\n"
        "@pytest.mark.parametrize('case', [1])\n"
        "def test_a(case):\n"
        "    assert 'pytest.mark.smoke'\n"
    )


@pytest.fixture
def python_program_strings():
    """Python source whose strings name a package folder to run, another by its path, a flag and a phrase."""
    return 'PROGRAM = Path(ROOT) / "fathom"\nOTHER = "tools/cli/"\nFLAG = "--depth"\nTEXT = "two words"\n'


@pytest.fixture
def python_hooks():
    """Python source: `Failure`, a subclass whose `show` a base calls; `Plain`, a class without a base; and two users."""
    return (
        "class Failure(click.ClickException):\n"
        "    def show(self):\n"
        "        pass\n\n\n"
        "class Plain:\n"
        "    def warning(self):\n"
        "        pass\n\n"
        "    def __init__(self):\n"
        "        pass\n\n\n"
        "def fail():\n"
        "    raise Failure()\n\n\n"
        "def log():\n"
        "    return Plain()\n"
    )


@pytest.fixture
def python_path_strings():
    """Python source whose strings name a Python file, a nested one in a docstring, and a Go file."""
    return '"""Tests of fathom/external/git.py."""\n\nSCRIPT = "scripts/check.py"\nOTHER = "main.go"\n'


@pytest.fixture
def python_subclasses():
    """Python source: `Child` extends `Base`, which has the constructor; `Loose` extends a class from elsewhere."""
    return (
        "class Base:\n"
        "    def __init__(self, x):\n"
        "        self.x = x\n\n\n"
        "class Child(base.Mixin, Base):\n"
        "    def run(self):\n"
        "        return self.x\n\n\n"
        "class Loose(object):\n"
        "    def go(self):\n"
        "        pass\n"
    )


@pytest.fixture
def explained_swallows(
    request,
):
    """(profile, source with one swallowed error explained by a comment and one not), by `request.param`'s language."""
    sources = {
        "python": (
            PYTHON,
            "def a():\n    try:\n        f()\n    except KeyError:  # a missing key means none\n        pass\n"
            "    try:\n        g()\n    except KeyError:\n        pass\n",
        ),
        "go": (GO, 'package a\n\nfunc a() {\n\t_ = f() // the error is logged by f\n\t_ = g()\n\tprint("#")\n}\n'),
        "rust": (RUST, "fn a() {\n    let _ = f(); // f only fails when closed\n    let _ = g();\n}\n"),
    }
    return sources[request.param]
