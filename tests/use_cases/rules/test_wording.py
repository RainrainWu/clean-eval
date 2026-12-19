"""Wording (use_cases/rules/wording.py): a count with its noun, and its verb, in the right number."""

import pytest

from fathom.use_cases.rules.wording import (
    dependents,
    plural,
)


class TestPlural:
    """One takes the singular; any other count, zero included, the plural."""

    @pytest.mark.parametrize(
        ("count", "nouns", "expected"),
        [(1, None, "1 file"), (0, None, "0 files"), (2, None, "2 files"), (2, "filez", "2 filez")],
        ids=["one", "zero", "two", "irregular"],
    )
    def test_the_noun_agrees_with_the_count(
        self,
        count,
        nouns,
        expected,
    ):
        assert plural(count, "file", nouns) == expected

    @pytest.mark.parametrize(
        ("count", "expected"),
        [(1, "1 module depends"), (3, "3 modules depend")],
        ids=["one", "three"],
    )
    def test_the_verb_agrees_with_its_dependents(
        self,
        count,
        expected,
    ):
        assert dependents(count) == expected
