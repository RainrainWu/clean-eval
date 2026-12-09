"""Fixtures for the external layer's tests (clean_eval/external/): the real things the gateways wrap, made in temporary
folders (throwaway repositories, files and links, the CI agent's folders), MagicMocks of what the gateways
call out to, and the CI commands' arguments over real folders.

- `git` and `fs` are the real gateways, holding `history` and `files` / `links`. The contract tests parametrize them
  with the in-memory fakes of tests/use_cases/fakes.py too, so each check runs on each.
- `gh` replaces subprocess.run where the GitHub gateway calls it. For the Claude Code gateway, `claude_runs` replaces
  subprocess.Popen (claude), `npm_installs` subprocess.run (npm) and `oidc_tokens` urllib's urlopen (the job's OIDC
  token). `host` is the CodeHost the command line's cli.github() hands out, and `guard_env` the Environment the
  guard's hook reads.
- `run_cli` runs `python -I <checkout>/clean_eval ...` in a subprocess, for the end-to-end tests, and `cli_runner`
  runs a command in-process through click, with the CI commands' arguments (argv lists) over real folders.

A fixture reads its customisation from `request.param` and has a default without one. A test sets the param with
`@pytest.mark.parametrize("<fixture>", [<value>], indirect=True)`, on the test or on its whole class. The fixtures built
from it follow: `repo`, `git` and `shas` from `history`; `fs` from `files` and `links`; the CI commands' arguments from
the data of their run (`retro_history`, `agent_files`, `context_files`, `agent_review`, `risk_report`, ...)."""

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

from clean_eval.domain.review import (
    HostReview,
    InlineComment,
    PostAttempt,
    ReviewPost,
    ReviewPosting,
    RunFolders,
    Secrets,
)
from clean_eval.external import cli
from clean_eval.external.claude_code import ClaudeCodeGateway
from clean_eval.external.filesystem import FileSystemGateway
from clean_eval.external.git import GitGateway
from clean_eval.external.language_profiles import PYTHON
from clean_eval.external.languages import LanguageGateway
from clean_eval.use_cases.interfaces import (
    CodeHost,
    Environment,
)
from clean_eval.use_cases.rules.review import (
    finalize_review,
    parse_rules,
)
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

PACKAGE = os.path.join(
    ROOT, "clean_eval"
)  # what `python -I` runs: the checkout's package, as the skills and the action
# The CI agent's folders a tool call names: "<ws>" in it stands for the sandbox's workspace, and so on.
SANDBOX_FOLDERS = ("base", "ws", "ctx", "agent")


# The process environment.


@pytest.fixture
def process_env(
    environ,
    monkeypatch,
):
    """This process's environment (os.environ), with the variables of `environ` set and its None ones unset, for the
    test."""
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
    """The base64 of the authorization header's value that actions/checkout persists in .git/config for
    `github_app_token`."""
    return base64.b64encode(("x-access-token:" + github_app_token).encode()).decode()


@pytest.fixture
def variables_of_each_kind():
    """Variables of each kind the environment gateway reads ({name: value}, for `environ`): a path list with an empty
    entry (CE_ROOTS), an empty one (CE_EMPTY, how the guard gets no roots), a plain one (CE_X) and one that is not set
    (CE_UNSET)."""
    return {"CE_ROOTS": os.pathsep.join(["/a", "", "/b c"]), "CE_EMPTY": "", "CE_X": "1", "CE_UNSET": None}


# Repositories: real throwaway ones, and the in-memory fake.


@pytest.fixture
def history(
    request,
):
    """The commits of the repository under test, oldest first: one dict of MemoryGit.commit's arguments per commit
    (`subject`, `files` {path: text}, `when` a datetime, and `remove` [path] or `author` when they matter), from
    `request.param`; none when not parametrized. A real repository's author is always Test (the hermetic git config)."""
    return list(getattr(request, "param", []))


@pytest.fixture
def repo(
    repo,
    history,
):
    """The throwaway repository of tests/conftest.py (a tests.helpers.Repo on branch main), holding the commits of
    `history`."""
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
    """A Git holding the commits of `history`: GitGateway on the throwaway `repo`; or, with `request.param` "MemoryGit",
    the use cases' in-memory fake. The contract tests parametrize it with both ("MemoryGit", "GitGateway")."""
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
    """A SourceLanguage reading Python: the gateway with Python's profile; or, with `request.param` "MemoryLanguage", the
    use cases' in-memory fake. The contract tests parametrize it with both ("MemoryLanguage", "LanguageGateway")."""
    if getattr(request, "param", "LanguageGateway") == "MemoryLanguage":
        return MemoryLanguage()
    return LanguageGateway(
        PYTHON,
    )


@pytest.fixture
def flat_package():
    """A repository's files, {path: text}, whose imports name repository modules by their full dotted name or relative
    to the importer: a package that re-exports its core, which imports a sibling and the standard library, and a test
    of it."""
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
    """A Go repository's files, {path: text}: module example.com/shop, whose package store writes to a database and
    removes a file (and is tested from inside the package), and whose package api calls store, recovers from panics and
    takes `any` (and is tested from an external api_test package); plus two generated files, by name and by header."""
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
    """Go's coverage profile of `go_shop`'s tests (coverage.out): store.go has 3 of its 4 statements covered, one block
    twice (as merged profiles hold it, run once and not at all); api.go none of its 2; and a file of another module."""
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
    """A multi-module Go repository's files, {path: text}: a go.work that uses two modules, services/billing
    (example.com/billing), which imports libs/money (example.com/money)."""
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
    """A repository with Python (`package_repository`), Go (`go_shop` under go/) and Rust (`rust_workspace` under
    rust/) in one commit, as `history` takes it."""
    go = {"go/" + path: text for path, text in go_shop.items()}
    go["go/go.mod"] = "module example.com/shop\n"
    rust = {"rust/" + path: text for path, text in rust_workspace.items()}
    return [{"subject": "init", "files": {**package_repository, **go, **rust}}]


@pytest.fixture
def go_signals():
    """The text of a Go file with one of each signal: a typed function with an if, a for, an && and a select of two
    cases; a method that takes `any`, panics and recovers; an untyped function returning the empty interface; and the
    swallowed errors: a call's result assigned to `_` (twice) and an empty `if err != nil`."""
    return (
        "package a\n\n"
        "func Typed(n int, c chan int) (int, error) {\n\tif n > 0 && n < 9 {\n\t\tfor i := 0; i < n; i++ {\n\t\t}\n\t}\n"
        "\tselect {\n\tcase <-c:\n\tcase c <- 1:\n\t}\n\treturn n, nil\n}\n\n"
        "func (s *Svc) Loose(x any) {\n\tdefer func() { recover() }()\n\tpanic(x)\n}\n\n"
        "func Empty() interface{} {\n\t_ = f()\n\tv, _ := g()\n\terr := h(v)\n\tif err != nil {\n\t\t// ignored\n\t}\n"
        "\treturn nil\n}\n"
    )


# What the command line rated in `billing_history` before it read source through a language (as main rated it then):
# each module's (lines, scores), and the README's fingerprint.


@pytest.fixture
def billing_ratings():
    """The working tree of `billing_history` as rated before languages."""
    return (
        {
            "src/billing/core.py": (123, {"biz": 45, "effects": 3, "entropy": 12, "unverified": 100, "overall": 75}),
            "src/billing/models.py": (80, {"biz": 45, "effects": 0, "entropy": 16, "unverified": 20, "overall": 37}),
            "src/users": (2, {"biz": 1, "effects": 0, "entropy": 12, "unverified": 100, "overall": 54}),
        },
        "c205b5c22c06",
    )


@pytest.fixture
def billing_first_ratings():
    """The first commit of `billing_history` as rated before languages."""
    return (
        {
            "src/billing/core.py": (123, {"biz": 55, "effects": 8, "entropy": 12, "unverified": 100, "overall": 78}),
            "src/users": (90, {"biz": 27, "effects": 0, "entropy": 13, "unverified": 100, "overall": 70}),
            "src/billing/models.py": (80, {"biz": 45, "effects": 0, "entropy": 16, "unverified": 20, "overall": 37}),
        },
        "234dc77eb794",
    )


# The histories the git gateway's tests give `history` (test_git.py).


@pytest.fixture
def odd_names_history():
    """A commit of a.py two days ago, then one a day ago that adds files whose names need quoting: src/résumé.py and
    src/we"ird.py."""
    return [
        {"subject": "init", "files": {"a.py": "1\n"}, "when": Dates.days_ago(2)},
        {"subject": "odd names", "files": {"src/résumé.py": "2\n", 'src/we"ird.py': "3\n"}, "when": Dates.days_ago(1)},
    ]


@pytest.fixture
def merged_pr_history():
    """A commit of a.py three days ago, then the merge of PR #2 two days ago, which adds b.py."""
    return [
        {"subject": "init", "files": {"a.py": "1\n"}, "when": Dates.days_ago(3)},
        {"subject": "feat: b (#2)", "files": {"b.py": "2\n"}, "when": Dates.days_ago(2)},
    ]


@pytest.fixture
def contract_history():
    """The history of the contract checks, both commits by Test at noon UTC: src/a.py and docs/n.md on 2026-03-01; then,
    on 2026-03-02, the merge of PR #2, which changes src/a.py, adds src/b.py and removes docs/n.md."""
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
def rename_history():
    """A commit of old.py, then one that renames it to new.py, unchanged (git sees a rename)."""
    return [
        {"subject": "init", "files": {"old.py": "x\n"}, "when": Dates.days_ago(2)},
        {"subject": "rename", "files": {"new.py": "x\n"}, "remove": ["old.py"], "when": Dates.days_ago(1)},
    ]


# A diff as `git diff` prints it, which the gateway splits per file.


@pytest.fixture
def patch_of_x():
    """The patch of file x, as `git diff` writes it: a line added."""
    return "diff --git a/x b/x\n+1\n"


@pytest.fixture
def patch_of_y():
    """The patch of file y, as `git diff` writes it: a line removed."""
    return "diff --git a/y b/y\n-2\n"


@pytest.fixture
def diff_of_x_and_y(
    patch_of_x,
    patch_of_y,
):
    """A `git diff` of files x and y: `patch_of_x` followed by `patch_of_y`."""
    return patch_of_x + patch_of_y


# Coverage reports, as the Cobertura gateway reads them (test_cobertura.py).


@pytest.fixture
def coverage_report():
    """A Cobertura coverage report (coverage.xml): src/a.py has 75% of its lines covered."""
    return '<coverage><class name="a" filename="src/a.py" line-rate="0.75"/></coverage>'


@pytest.fixture
def source_relative_report(
    root,
):
    """A Cobertura report as pytest-cov writes it with --cov=src: its source is the working tree's src folder, so it
    names src/pkg/x.py pkg/x.py (60% covered), and a file the tree doesn't hold, gone.py."""
    return (
        "<coverage><sources><source>%s/src</source></sources><packages><package><classes>"
        '<class name="x.py" filename="pkg/x.py" line-rate="0.6"/><class name="gone.py" filename="gone.py" line-rate="1"/>'
        "</classes></package></packages></coverage>" % root
    )


@pytest.fixture
def other_machine_report():
    """A Cobertura report made on another machine with --cov=src/pkg: its source is that machine's
    /home/runner/work/app/app/src/pkg, so it names src/pkg/x.py x.py (90% covered)."""
    return (
        "<coverage><sources><source>/home/runner/work/app/app/src/pkg</source></sources><packages><package><classes>"
        '<class name="x.py" filename="x.py" line-rate="0.9"/></classes></package></packages></coverage>'
    )


@pytest.fixture
def deeper_coverage_report():
    """Another Cobertura coverage report (coverage.xml), which a test puts deeper than `coverage_report`: src/a.py has
    10% of its lines covered."""
    return '<coverage><class name="a" filename="src/a.py" line-rate="0.1"/></coverage>'


# Files and folders: real temporary ones, and the in-memory fake.


@pytest.fixture
def root(
    tmp_path,
):
    """The folder a file-system test works under: a temporary folder, as its real path (no symlink on the way to it,
    so the real file system resolves the paths in it to themselves)."""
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
    """The symlinks `fs` starts with: {path under `root`: its target under `root`}, from `request.param`; none when not
    parametrized. A target need not exist (a dangling link)."""
    return dict(getattr(request, "param", {}))


@pytest.fixture
def fs(
    request,
    root,
    files,
    links,
):
    """A FileSystem holding `files` and `links` under `root`: FileSystemGateway on the real file system; or, with
    `request.param` "MemoryFileSystem", the use cases' in-memory fake. The contract tests parametrize it with both
    ("MemoryFileSystem", "FileSystemGateway")."""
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


# The CLI the GitHub gateway runs, mocked.


@pytest.fixture
def gh(
    request,
    monkeypatch,
):
    """The `gh` CLI as GitHubGateway runs it: an autospecced MagicMock of subprocess.run, patched into
    clean_eval.external.github only (the module's `subprocess` becomes the real one with `run` mocked, so git and the
    rest of the process still run for real). `request.param` lists its replies to successive calls, each {"out": stdout
    (a str, or anything else as JSON), "err": stderr, "exit": status}, any of them left out ("", "", 0); unparametrized,
    every call succeeds with {}. Each call holds the argv and the stdin (`input`) the gateway passed."""
    run = create_autospec(subprocess.run)
    replies = []
    for reply in getattr(request, "param", []):
        out = reply.get("out", "")
        replies.append(
            subprocess.CompletedProcess(
                ["gh"],
                reply.get("exit", 0),
                out if isinstance(out, str) else json.dumps(out),
                reply.get("err", ""),
            )
        )
    if replies:
        run.side_effect = replies
    else:
        run.return_value = subprocess.CompletedProcess(
            ["gh"],
            0,
            "{}",
            "",
        )
    monkeypatch.setattr(
        "clean_eval.external.github.subprocess",
        SimpleNamespace(
            **{**vars(subprocess), "run": run},
        ),
    )
    return run


# What gh prints to the GitHub gateway, and the reviews the gateway posts (test_github.py).


@pytest.fixture
def review_threads_view():
    """A PR as `gh pr view --json labels,additions,deletions,url` prints it (a dict): a label "bug" (and one gh printed
    without a name), a line added and one removed, at url "u"."""
    return {
        "url": "u",
        "labels": [{"name": "bug"}, {}],
        "additions": 1,
        "deletions": 1,
    }


@pytest.fixture
def thread_reviews():
    """A PR's reviews as `gh api --paginate` prints them: review 5 by the app clean-eval[bot], at "r5"."""
    return [{"id": 5, "user": {"login": "clean-eval[bot]", "type": "Bot"}, "body": "r", "html_url": "r5"}]


@pytest.fixture
def conversation_comments():
    """A PR's conversation comments as `gh api --paginate` prints them: comment 6 by dev, with no body, and comment 7
    by an account of type Bot whose login has no [bot] suffix."""
    return [
        {"id": 6, "user": {"login": "dev", "type": "User"}, "body": None, "html_url": "c6"},
        {"id": 7, "user": {"login": "renovate", "type": "Bot"}, "body": "bump"},
    ]


@pytest.fixture
def structured_review_threads():
    """The ReviewThreads' fields the GitHub gateway reads from `review_threads_view`, `thread_reviews`,
    `conversation_comments` and `inline_comment_pages`: each comment with its id, kind and link, and the inline ones with
    the comment they reply to, their file, line and review."""
    return {
        "url": "u",
        "labels": ["bug"],
        "size": 2,
        "comments": [
            {
                "author": "clean-eval[bot]",
                "by_app": True,
                "body": "r",
                "id": "review-5",
                "kind": "review",
                "url": "r5",
            },
            {"author": "dev", "body": "", "id": "conversation-6", "kind": "conversation", "url": "c6"},
            {
                "author": "renovate",
                "by_app": True,
                "body": "bump",
                "id": "conversation-7",
                "kind": "conversation",
            },
            {
                "author": "a",
                "body": "x",
                "id": "inline-8",
                "kind": "inline",
                "path": "a.py",
                "line": 3,
                "url": "i8",
                "review": "review-5",
            },
            {
                "author": "b",
                "body": "y",
                "id": "inline-9",
                "kind": "inline",
                "in_reply_to": "inline-8",
                "path": "a.py",
                "line": 3,
                "review": "review-6",
            },
        ],
    }


@pytest.fixture
def inline_comment_pages():
    """A PR's inline comments as `gh api --paginate` prints them: two pages, one JSON document each. Comment 8, "x" by
    a, on line 3 of a.py in review 5; then comment 9, "y" by b, replying to it on the same line, which the diff has
    since moved past (outdated: no line, only its original one)."""
    return (
        '[{"id":8,"user":{"login":"a"},"body":"x","path":"a.py","line":3,"pull_request_review_id":5,"html_url":"i8"}]'
        '[{"id":9,"user":{"login":"b"},"body":"y","path":"a.py","line":null,"original_line":3,"in_reply_to_id":8,'
        '"pull_request_review_id":6}]'
    )


@pytest.fixture
def review_with_comments():
    """A review the GitHub gateway posts (a ReviewPost): on commit "c" * 40, with one inline comment, a CA-01 blocker
    on line 2 of a.py."""
    return ReviewPost(
        commit="c" * 40,
        body="b",
        comments=[
            InlineComment(
                path="a.py",
                line=2,
                body="[CA-01][blocker] s",
            )
        ],
    )


@pytest.fixture
def review_without_comments(
    review_with_comments,
):
    """`review_with_comments` as a plain comment, without inline comments (`comments` left at its default)."""
    return ReviewPost(
        commit=review_with_comments.commit,
        body=review_with_comments.body,
    )


# The CI agent's guard: its folders (real, since resolving real paths is what it guards with), the tool call it
# decides, the hook's stdin and stderr, and the environment it reads its roots from.


@pytest.fixture
def sandbox(
    tmp_path,
):
    """The CI agent's folders on the real file system, as a CI run lays them out in one folder `base` (resolved): the
    workspace `ws` (the checkout under review, with a .git folder, and link.txt, a symlink out of it to secret.txt in
    `base`), the context `ctx` and the agent's output `agent`. A SimpleNamespace of their paths, and of the roots the
    guard is given: `read_roots` [ws, ctx] and `write_roots` [agent]."""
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
    """The input of a tool call the guard decides: `request.param` ({key: value}), where "<base>", "<ws>", "<ctx>" and
    "<agent>" stand for the `sandbox` folders; {} when not parametrized."""
    text = json.dumps(getattr(request, "param", {}))
    for name in SANDBOX_FOLDERS:
        text = text.replace("<%s>" % name, getattr(sandbox, name))
    return json.loads(text)


@pytest.fixture
def stdin(
    request,
    sandbox,
):
    """The hook's stdin, in memory: `request.param`, a tool call as Claude Code hands it (JSON-able data, written as
    JSON; or a str, written as is), where "<base>", "<ws>", "<ctx>" and "<agent>" stand for the `sandbox` folders;
    empty when not parametrized."""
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
    """The Environment the hook reads its roots from: an autospecced mock whose paths() gives the `sandbox` folders
    a CI run sets, ws and ctx for CE_GUARD_READ_ROOTS and agent for CE_GUARD_WRITE_ROOTS. `request.param` replaces
    a variable's folders, by name: {"CE_GUARD_READ_ROOTS": []} for no read roots."""
    roots = {"CE_GUARD_READ_ROOTS": ["ws", "ctx"], "CE_GUARD_WRITE_ROOTS": ["agent"], **getattr(request, "param", {})}
    mock = create_autospec(Environment, instance=True)
    mock.paths.side_effect = lambda name: [getattr(sandbox, folder) for folder in roots.get(name, [])]
    return mock


# The command line: run in a subprocess, or driven in-process with its code host mocked.


@pytest.fixture
def cli_runner():
    """Runs the command line in-process, through click: `cli_runner.invoke(cli.clean_eval, args)` returns the result,
    with its `exit_code` and what the command printed (`stdout`, `stderr`). An exception the command line doesn't turn
    into an exit status propagates, so a test fails on it with its traceback."""
    return CliRunner(
        catch_exceptions=False,
    )


@pytest.fixture
def run_cli():
    """Runs the command line as the skills and the action do, `python -I <checkout>/clean_eval <arguments>`, in a
    subprocess: call it with the arguments and the folder to run in (`cwd`), and any other keyword of subprocess.run;
    it returns the CompletedProcess, with text output (tests.helpers.CommandLine, on this checkout's package)."""
    return CommandLine(
        PACKAGE,
    ).run


@pytest.fixture
def host(
    request,
    monkeypatch,
):
    """The code host behind the command line: an autospecced CodeHost, which cli.github() hands out for the test.
    `request.param` configures it (configure_mock's keywords), e.g. `{"post_review.side_effect": RemoteError("...")}`;
    unconfigured, its methods return MagicMocks."""
    mock = create_autospec(CodeHost, instance=True)
    mock.configure_mock(**getattr(request, "param", {}))
    monkeypatch.setattr(cli, "github", lambda: mock)
    return mock


@pytest.fixture
def write_files():
    """Writes files into a folder: call it with the folder and {path in it: content}. A str is written as is, None
    removes the file, and anything else is written as JSON; folders are made as needed (tests.helpers.Contents)."""
    return Contents.write


@pytest.fixture
def ci_folders(
    tmp_path,
):
    """The folders of a CI run, as the action lays them out (under tmp_path): `ctx`, the context `prepare` precomputes;
    `agent`, the agent's output; `out`, the results CI trusts; `ws`, the workspace (the checkout); and `gh_output`, the
    step-outputs file ($GITHUB_OUTPUT). A SimpleNamespace of their paths: ctx, agent and ws exist, out and gh_output
    are the commands' to write."""
    folders = SimpleNamespace(
        ctx=str(tmp_path / "ctx"),
        agent=str(tmp_path / "agent"),
        out=str(tmp_path / "out"),
        ws=str(tmp_path / "ws"),
        gh_output=str(tmp_path / "gh_output"),
    )
    for folder in (folders.ctx, folders.agent, folders.ws):
        Path(
            folder,
        ).mkdir()
    return folders


@pytest.fixture
def agent_files(
    request,
):
    """What the CI agent wrote to its output folder: {name: content} from `request.param` (a str is written as is,
    anything else as JSON); a result.json that proposes nothing ({}) when not parametrized."""
    return dict(getattr(request, "param", {"result.json": {}}))


@pytest.fixture
def context_files(
    request,
):
    """More files in the CI run's context folder: {path in it: content} from `request.param` (a str is written as is,
    anything else as JSON), written after the ones `prepare` writes, so one can replace them
    (`{"retro-history.json": "{broken"}`); none when not parametrized."""
    return dict(getattr(request, "param", {}))


# The command line end to end (test_cli.py): the commands it has, and the repositories it runs on, as histories for
# `history`.


@pytest.fixture
def cli_commands():
    """The commands of the command line, in the order its usage (`clean_eval --help`) lists them."""
    return [
        "action",
        "assess",
        "finalize",
        "guard",
        "history",
        "post",
        "prepare",
        "rate",
        "readme",
        "redact",
        "report",
        "rules",
    ]


@pytest.fixture
def house_rules_history():
    """A repository that keeps a rule pack of its own (house.md, holding H-01) and skips the Q rules (review.json); then
    a commit that empties the pack."""
    return [
        {
            "subject": "init",
            "files": {
                "a.py": "x = 1\n",
                ".clean-eval/rules/house.md": "| H-01 | blocker | Low | house rule |\n",
                ".clean-eval/review.json": '{"exclude": ["Q-*"]}',
            },
        },
        {"subject": "empty the house rules", "files": {".clean-eval/rules/house.md": "nothing\n"}},
    ]


@pytest.fixture
def billing_history():
    """A billing module (one with tests) and a users module that depends on it, four days ago; then a change of the
    users module two days ago, which also adds docs and infrastructure."""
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
    """An app module and a README, committed two days ago."""
    return [
        {
            "subject": "init",
            "files": {"app/a.py": "def a():\n    return 1\n", "README.md": "# App\n"},
            "when": Dates.days_ago(2),
        }
    ]


@pytest.fixture
def v1_policy_history():
    """A module and a .clean-eval/risk-model.json of the v1 model, which doesn't validate, committed a day ago."""
    return [
        {
            "subject": "init",
            "files": {"a/b.py": "x = 1\n", ".clean-eval/risk-model.json": '{"window_days": 30}'},
            "when": Dates.days_ago(1),
        }
    ]


@pytest.fixture
def fixed_feature_history():
    """A module made on 2026-01-01; then a feature PR (#1) changes it on 2026-02-01, and a fix of it (#2) the next day,
    each at noon UTC."""
    return [
        {
            "subject": "init",
            "files": {"src/a/x.py": "1\n"},
            "when": dt.datetime(2026, 1, 1, 12, tzinfo=dt.timezone.utc),
        },
        {
            "subject": "feat: a (#1)",
            "files": {"src/a/x.py": "2\n"},
            "when": dt.datetime(2026, 2, 1, 12, tzinfo=dt.timezone.utc),
        },
        {
            "subject": "fix: a (#2)",
            "files": {"src/a/x.py": "3\n"},
            "when": dt.datetime(2026, 2, 2, 12, tzinfo=dt.timezone.utc),
        },
    ]


# The data of a PR review: the rules, what the agent proposed, the change's risk, and the review CI trusts.


@pytest.fixture
def review(
    agent_review,
    risk_report,
    review_rules,
):
    """The Review CI trusts, as `finalize` writes it to result.json: `agent_review` finalized against `risk_report` and
    `review_rules`."""
    return finalize_review(
        agent_review,
        risk_report,
        parse_rules(review_rules),
        Secrets(),
    )


# What `finalize --skill pr-review` and `post` are given (test_cli.py): the agent's findings and report, the diff in the
# context, and the reviews already on the PR.


@pytest.fixture
def blocker_finding(
    finding,
):
    """`finding` as a blocker of rule CA-01 (on line 3 of a.py)."""
    return {**finding, "rule": "CA-01", "severity": "blocker"}


@pytest.fixture
def unplaced_finding(
    finding,
):
    """`finding` (a major one of rule Q-02) on no file and no line, so never attached inline."""
    return {**finding, "file": None, "line": None}


@pytest.fixture
def unsanitized_report():
    """A report.md as the review agent may write it, before CI sanitizes it: with a clean-eval marker of its own and a
    GitHub token."""
    return "## Review\n<!-- clean-eval:pr-review tier=Low -->\nghp_" + "x" * 36


@pytest.fixture
def prepared_diff():
    """The diff of a.py as `prepare pr-review` writes it to the context ({path in it: content}, for `context_files`):
    its index and its patch, which changes line 2 in a hunk that shows lines 1-3, so they take inline comments."""
    return {
        "diff/index.json": [
            {
                "file": "a.py",
                "module": None,
                "patch": "diff/001.patch",
                "patch_lines": 8,
                "added": 1,
                "removed": 1,
                "truncated": False,
                "hunks": [[1, 3]],
            }
        ],
        "diff/001.patch": "diff --git a/a.py b/a.py\n--- a/a.py\n+++ b/a.py\n@@ -1,3 +1,3 @@\n x\n-y\n+Y\n z\n",
    }


@pytest.fixture
def posted_after_a_refusal():
    """What posting a review did (a ReviewPosting) when the code host refused its inline comments and then took it
    without them, as github-actions[bot]'s review 50."""
    return ReviewPosting(
        attempts=[
            PostAttempt(
                tried="event=COMMENT, inline comments=1",
                error="gh api -X failed: HTTP 422: line must be part of the diff",
            ),
            PostAttempt(
                tried="event=COMMENT, inline comments=0",
            ),
        ],
        review=HostReview(
            id=50,
            author="github-actions[bot]",
        ),
    )


@pytest.fixture
def refused_every_time():
    """What posting a review did (a ReviewPosting) when the code host refused every attempt: the token may not write."""
    return ReviewPosting(
        attempts=[
            PostAttempt(
                tried="event=COMMENT, inline comments=0",
                error="gh api -X failed: HTTP 403 (the token needs pull-requests: write)",
            )
        ],
    )


# The data of a retro: the history `prepare retro` collects, and what the agent proposes from it.


@pytest.fixture
def retro_history():
    """A retro-history.json as `prepare retro` writes it (a dict): one PR, #1, on whose review dev commented
    "please log retries" (conversation-4)."""
    comment = {"author": "dev", "body": "please log retries", "id": "conversation-4", "kind": "conversation"}
    return {
        "since": "2026-01-01",
        "until": "2026-02-01",
        "branch": "main",
        "prs": [
            {
                "sha": "1" * 40,
                "author": "a",
                "ts": 1,
                "subject": "s (#1)",
                "pr": 1,
                "conversation": {"comments": [comment]},
            }
        ],
    }


@pytest.fixture
def retro_proposal():
    """What the retro agent writes in result.json (a dict): to add Q-20, backed by dev's comment on #1."""
    return {
        "proposals": [
            {
                "action": "add",
                "rule": "Q-20",
                "severity": "minor",
                "min_tier": "Low",
                "text": "log retries",
                "cases": [{"pr": 1, "comment": "conversation-4", "kind": "gap"}],
            }
        ]
    }


# The CI commands' arguments (argv lists for `cli_runner`), over the folders their steps leave.


@pytest.fixture
def finalize_retro_args(
    ci_folders,
    retro_history,
    review_rules,
    context_files,
    agent_files,
    write_files,
):
    """The arguments of `finalize --skill retro` over `ci_folders`, as `prepare retro` and the agent leave them: the
    context holds `retro_history`, the rules in force (`review_rules`, as rules.md) and `context_files`; the agent
    wrote `agent_files`."""
    write_files(ci_folders.ctx, {"retro-history.json": retro_history, "rules.md": review_rules, **context_files})
    write_files(ci_folders.agent, agent_files)
    return [
        "finalize",
        "--skill",
        "retro",
        "--ctx",
        ci_folders.ctx,
        "--agent",
        ci_folders.agent,
        "--out",
        ci_folders.out,
        "--gh-output",
        ci_folders.gh_output,
    ]


@pytest.fixture
def finalize_review_args(
    ci_folders,
    risk_report,
    review_rules,
    context_files,
    agent_files,
    write_files,
):
    """The arguments of `finalize --skill pr-review` over `ci_folders`, as `prepare pr-review` and the agent leave
    them: the context holds `risk_report` (risk.json), `review_rules` (review-rules.md) and `context_files`, and the
    agent wrote `agent_files`."""
    write_files(
        ci_folders.ctx,
        {"risk.json": risk_report.model_dump(mode="json"), "review-rules.md": review_rules, **context_files},
    )
    write_files(ci_folders.agent, agent_files)
    return [
        "finalize",
        "--skill",
        "pr-review",
        "--ctx",
        ci_folders.ctx,
        "--agent",
        ci_folders.agent,
        "--out",
        ci_folders.out,
        "--gh-output",
        ci_folders.gh_output,
    ]


@pytest.fixture
def post_args(
    ci_folders,
    risk_report,
    review,
    context_files,
    write_files,
):
    """The arguments of `post` for the PR and head commit of `risk_report`, over `ci_folders` as `finalize` leaves them:
    the results folder holds `review` (result.json) and its report.md. With `context_files` (the diff `prepare
    pr-review` writes: diff/index.json and a patch per file) the context holds them and the command gets --ctx, as the
    action passes it; without them it runs without --ctx."""
    write_files(ci_folders.out, {"result.json": review.model_dump(mode="json"), "report.md": "## Review\n"})
    write_files(ci_folders.ctx, context_files)
    context = ["--ctx", ci_folders.ctx] if context_files else []
    return ["post", "--pr", str(risk_report.pr), "--out", ci_folders.out, "--head", risk_report.head, *context]


# Claude Code, the CI agent: its gateway over real folders, with its CLI and npm mocked.

GUARD = "python -I /action/clean_eval guard || exit 2"  # the PreToolUse hook the composition root passes


@pytest.fixture
def agent_variables(
    anthropic_api_key,
):
    """A runner's environment as the agent's process could inherit it: what it may see (PATH, the Anthropic API key) and
    what it must not (a GitHub token, another runner token)."""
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
    """What the runner sets for a job with `id-token: write`, to request its OIDC token: the endpoint, and the request's
    bearer token."""
    return {
        "ACTIONS_ID_TOKEN_REQUEST_URL": "https://token.actions.example/idtoken?api-version=2.0",
        "ACTIONS_ID_TOKEN_REQUEST_TOKEN": "request-" + "r" * 32,
    }


@pytest.fixture
def federated_job(
    ci_without_credentials,
    token_request,
):
    """A CI job that signs in keyless, by workload identity federation: the rule, the organization, and the job's means
    to request its OIDC token."""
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
    """subprocess.run as the Claude Code gateway calls it to install the CLI with npm: an autospecced MagicMock, which
    `claude_runs` patches in. Every call finishes with `request.param`: {"exit": status, "out": stdout, "err": stderr}
    (by default 0, "added 1 package", "")."""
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
    """subprocess.Popen as the Claude Code gateway starts claude: an autospecced MagicMock, patched into
    clean_eval.external.claude_code only, with `npm_installs` as its subprocess.run. `request.param` is how the run
    goes: {"exit": status, "out": its transcript, "timeouts": how many of the gateway's waits for it time out first,
    "interrupted": an exception the wait then raises instead, claude still running} (by default 0, "done", 0, None); or
    an exception, which starting claude raises. The process is `claude_runs.return_value`, and
    `claude_runs.identity_tokens` collects what the identity-token file held at each wait (nothing without one)."""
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
        "clean_eval.external.claude_code.subprocess",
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
    """GitHub's OIDC token endpoint as the Claude Code gateway calls it (urllib.request.urlopen): an autospecced
    MagicMock patched into clean_eval.external.claude_code only. `request.param` lists its replies to successive calls,
    each a token it issues (a str), a raw body (bytes) or an exception it raises; past them, or unparametrized, the
    n-th call issues "jwt-<n>" (tests.external.fakes.TokenEndpoint). Each call holds the Request the gateway made."""
    endpoint = TokenEndpoint(
        getattr(request, "param", []),
    )
    urlopen = create_autospec(urllib.request.urlopen, side_effect=endpoint.respond)
    monkeypatch.setattr(
        "clean_eval.external.claude_code.urllib",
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
    """Whether `claude` is on the PATH the gateway looks on: `request.param`, True by default. shutil.which is mocked in
    clean_eval.external.claude_code only; the mock is returned."""
    which = MagicMock(
        return_value="/usr/bin/claude" if getattr(request, "param", True) else None,
    )
    monkeypatch.setattr(
        "clean_eval.external.claude_code.shutil",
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
    """The folders of a CI run, made under tmp_path (resolved): the workspace `ws`, and the output folder with the
    context and the agent's folder in it. The output folder is `request.param`, relative to tmp_path: "out" by default,
    "ws/out" for one inside the workspace."""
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
    """The skills the Claude Code gateway's agent follows: a folder beside the run's (under tmp_path) holding the
    pr-review skill's SKILL.md, "# PR review"."""
    folder = str(tmp_path.resolve() / "skills")
    Contents.write(folder, {"pr-review/SKILL.md": "# PR review\n"})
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
    """The Claude Code gateway of a run in `run_folders` whose environment holds `environ`: its `settings`, the
    variables it passes on to the agent, and the skills of `skills_folder`. It writes Claude Code's settings with
    FileSystemGateway, with `claude_runs` (and its `npm_installs`), `claude_installed` and `oidc_tokens` in place of the
    CLI, the PATH and GitHub's token endpoint."""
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
    """A Cargo workspace's files, {path: text}: crate shop-core, whose library declares orders (orders.rs beside the
    folder orders/, which holds pricing.rs) and util (with an inline test module, and a file it removes), and is tested
    from tests/orders.rs; and crate shop-api, a binary that uses shop_core and posts with reqwest."""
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
    """A Cobertura report of `rust_workspace` as cargo-llvm-cov writes it on a CI runner: absolute filenames of another
    machine; orders.rs half covered, util.rs fully, and a file of a dependency's."""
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
    """The text of a Rust file with one of each signal: a function with an if, an &&, a for and a match of three arms;
    a method that unwraps, expects and panics, with an if and a loop; a function that swallows errors with `let _ =` and
    an empty `Err(_)` arm (an empty `Ok(_)` arm swallows none), with a while; and an inline test module, which
    unwraps and swallows too."""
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
    """A Rust crate's files, {path: text}: the library declares a (a.rs, which declares inner and uses it by its bare
    name) and b (b/mod.rs); a/inner.rs reaches b through `super::super`."""
    return {
        "Cargo.toml": '[package]\nname = "x"\n',
        "src/lib.rs": "mod a;\nmod b;\n",
        "src/a.rs": "mod inner;\nuse inner::f;\n",
        "src/a/inner.rs": "use super::super::b::g;\npub fn f() {}\n",
        "src/b/mod.rs": "pub fn g() {}\n",
    }
