"""Fixtures for the business rules' tests (fathom/use_cases/rules/): the domain models the rules read, beyond the
cross-layer ones of tests/conftest.py (`environ`, `policy`, `facts`, `source_files`, `ratings`, `heatmap`,
`judgement`), and the static assets the tests feed them.

The rules are pure functions over domain models and take no interfaces, so these are all data fixtures.
- A model fixture has a default, and reads its customisation from `request.param`; a test sets it with
  `@pytest.mark.parametrize("<fixture>", [<value>], indirect=True)`, on the test or on its whole class.
- A static asset (source files, a repository, a file's text, a README, secrets) takes no param.
  A test takes it as an argument, or a decorator names it with pytest-lazy-fixtures' `lf`, mostly as the param of a
  model fixture: `@pytest.mark.parametrize("source_files", [lf("src_layout_files")], indirect=True)`."""

import re
from typing import Any

import pytest

from fathom.domain.rating import AspectScores
from fathom.domain.run import Secrets
from fathom.use_cases.rules.agents import AGENTS_MARKERS
from fathom.use_cases.rules.heatmap import (
    MARKERS,
    SECTION_HEADING,
)

# The aspect scores of the module the `ratings` fixture rates by default.
ASPECT_SCORES: frozendict[str, Any] = frozendict({"biz": 40, "effects": 10, "entropy": 20, "unverified": 30})


# A rated module: its aspect scores, and aspect scores with one outstanding aspect.


@pytest.fixture
def aspect_scores(
    request,
):
    """A module's AspectScores: ASPECT_SCORES (those of the `rating` fixture's module: biz 40, effects 10, entropy 20,
    unverified 30) with the fields in `request.param` replaced; `{"unverified": None}` makes Unverified not
    applicable."""
    return AspectScores.model_validate({**ASPECT_SCORES, **getattr(request, "param", {})})


@pytest.fixture
def business_only_scores():
    """Aspect scores (an `aspect_scores` param) with one outstanding aspect, Business Impact at 95; the others at 0."""
    return {"biz": 95, "effects": 0, "entropy": 0, "unverified": 0}


@pytest.fixture
def unverified_only_scores():
    """Aspect scores (an `aspect_scores` param) with one outstanding aspect, Unverified at 100; the others at 0."""
    return {"biz": 0, "effects": 0, "entropy": 0, "unverified": 100}


# The code read from a repository: its source files (`source_files` specs), its knowledge graph and a file's text.


@pytest.fixture
def large_and_small_module_files():
    """A large module, a, with two sub-folders (400 lines each), and a small one, z (100 lines): `source_files`
    specs."""
    return [
        {"path": "a/b/x.py", "loc": 400},
        {"path": "a/c/y.py", "loc": 400},
        {"path": "z/w.py", "loc": 100},
    ]


@pytest.fixture
def file_beside_its_folder_files():
    """A large module, crate, whose file orders.rs sits beside the folder orders/ (Rust's way to write one module), and
    a folder util/: `source_files` specs."""
    return [
        {"path": "crate/orders.rs", "loc": 150},
        {"path": "crate/orders/pricing.rs", "loc": 150},
        {"path": "crate/util/round.rs", "loc": 150},
    ]


@pytest.fixture
def src_layout_files():
    """A package in a src layout, whose two sub-packages sit at the end of a single-child chain (pkg/src/pkg), and a
    small module beside it: `source_files` specs."""
    return [
        {"path": "pkg/src/pkg/one/a.py", "loc": 300},
        {"path": "pkg/src/pkg/two/b.py", "loc": 300},
        {"path": "other/c.py", "loc": 50},
    ]


@pytest.fixture
def ext_and_dom_files():
    """src/, holding ext (three files, 300 lines) and dom (two files, 120 lines): `source_files` specs."""
    return [
        {"path": "src/ext/a.py", "loc": 100},
        {"path": "src/ext/b.py", "loc": 100},
        {"path": "src/ext/c.py", "loc": 100},
        {"path": "src/dom/d.py", "loc": 60},
        {"path": "src/dom/e.py", "loc": 60},
    ]


@pytest.fixture
def three_files_graph():
    """A knowledge graph's fields (a `graph` param) over three files of three modules (`three_files_modules`): a.py
    imports b.py, c.py is test code, and tests/test_a.py is linked to a.py's function f."""
    return {
        "nodes": {
            "a.py::f": ("Function", "a.py", False),
            "b.py::g": ("Function", "b.py", False),
            "c.py::t": ("Function", "c.py", True),
        },
        "links": {"a.py": {"b.py"}},
        "tested": {"a.py::f": {"tests/test_a.py"}},
    }


@pytest.fixture
def three_files_modules():
    """The module each file of `three_files_graph` belongs to, {file: module}: A, B and C."""
    return {"a.py": "A", "b.py": "B", "c.py": "C"}


@pytest.fixture
def aws_writes():
    """The text of a Python file whose AWS client writes twice, first on line 3."""
    return "import boto3\nc = boto3.client('s3')\nc.put_object(Bucket='b')\nc.delete_object(Bucket='b')\n"


# The heat map's block as `readme` writes it, and the READMEs it goes in.


@pytest.fixture
def readme_block():
    """The heat map's block as `readme` writes it: between its markers, the fingerprint 0123456789ab and a table,
    `new`."""
    return MARKERS[0] + "\n<!-- fathom:fingerprint=0123456789ab -->\nnew\n" + MARKERS[1] + "\n"


@pytest.fixture
def readme_without_the_section():
    """A README without the heat map's section: a title and an intro."""
    return "# Title\n\nIntro.\n"


@pytest.fixture
def readme_with_the_block():
    """A README whose heat map section holds the block between its markers (an old table), followed by a section,
    Next."""
    return "# T\n" + SECTION_HEADING + "\n\n" + MARKERS[0] + "\nold table\n" + MARKERS[1] + "\n\n## Next\nkeep\n"


@pytest.fixture
def readme_without_markers():
    """A README whose heat map section holds a stale table but no markers, followed by a section, Next."""
    return "# T\n\n## Risk Heat Map\nstale table\n\n## Next\nkeep\n"


# The secrets a run's report is cleaned of.


@pytest.fixture
def nested_secrets():
    """Secrets of two values, one of which holds the other: s3cr3t-value-123 and s3cr3t-value-1234."""
    return Secrets(
        values=("s3cr3t-value-123", "s3cr3t-value-1234"),
    )


@pytest.fixture
def framed_secrets():
    """Secrets of two patterns, as an environment names the credentials it knows: a token's whole shape (tok_ and
    lowercase letters), and a key framed by `key=`, whose group is the key alone."""
    return Secrets(
        patterns=(re.compile(r"tok_[a-z]+"), re.compile(r"key=([a-z]+)")),
    )


# Modules whose facts give labels.


@pytest.fixture
def every_label_facts():
    """`facts` overrides that give a module every label: it is depended on, named for a core flow and large; it makes
    every kind of write and has migrations; its functions are long, complex, loosely typed and swallow errors; it
    depends on many modules and has big files and TODOs; and half its functions have only unit tests."""
    return {
        "share": 0.3,
        "keyword": True,
        "fan_in": 8,
        "fan_out": 12,
        "effect_counts": {
            "db_write": 3,
            "aws_write": 2,
            "es_write": 2,
            "http_write": 2,
            "fs_destructive": 1,
            "fs_write": 2,
            "subprocess": 2,
            "unsafe": 2,
        },
        "effect_examples": {"db_write": "src/x/repo.py:88"},
        "migrations": 2,
        "funcs": [(120, 25)] * 5 + [(10, 2)] * 15,
        "typed_share": 0.5,
        "broad": 3,
        "swallow": 2,
        "big_files": 2,
        "todo": 12,
        "linked_functions": 10,
        "linked_test_loc": 200.0,
        "test_scales": {"unit": 2},
    }


@pytest.fixture
def untested_facts():
    """`facts` overrides of a small module no test reaches, with one TODO: Unverified drives it, and its TODO is too
    small to be a label."""
    return {"linked_functions": 0, "linked_test_files": 0, "linked_test_loc": 0.0, "test_scales": {}, "todo": 1}


@pytest.fixture
def deep_ratings():
    """The `ratings` specs of a tree three folders deep: src/api (90), src/core.py (60) and src/lib/deep/x (50) under
    src, and tools (5) at the root."""
    return [
        {"name": "src/api", "biz": 90},
        {"name": "src/lib/deep/x", "biz": 50},
        {"name": "src/core.py", "biz": 60},
        {"name": "tools", "biz": 5, "effects": 5, "entropy": 5, "unverified": 5},
    ]


@pytest.fixture
def agents_sections():
    """fathom's section of a folder's AGENTS.md as str.format fills it into a test's text: `s` the section, `n` an
    earlier one, `bare` the earlier one without its newline."""
    new = AGENTS_MARKERS[0] + "\nthe earlier map\n" + AGENTS_MARKERS[1]
    return {"s": AGENTS_MARKERS[0] + "\nthe map\n" + AGENTS_MARKERS[1] + "\n", "n": new + "\n", "bare": new}
