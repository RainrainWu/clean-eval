"""The rating models (domain/rating.py): score ranges, assignments that are validated, facts that survive JSON, and
a reviewer's judgement, whose levels and summaries that don't validate are dropped, not raised, and a folder's summary."""

import pytest
from pydantic import ValidationError
from pytest_lazy_fixtures import lf

from fathom.domain.rating import (
    Facts,
    FolderSummary,
    Label,
    ModuleLabel,
    ModuleRating,
    Scores,
)


class TestScores:
    """Scores are 0 to 100, and only Unverified may be N/A (None)."""

    @pytest.mark.parametrize(
        "scores",
        [{"biz": 0, "effects": 100, "entropy": 5, "unverified": None, "overall": 60}],
        indirect=True,
        ids=["0, 100 and N/A"],
    )
    def test_scores_are_0_to_100_and_only_unverified_may_be_na(
        self,
        scores,
    ):
        assert Scores.model_validate(scores).unverified is None

    @pytest.mark.parametrize(
        "scores",
        [{"biz": 101}, {"entropy": -1}, {"biz": None}, {"overall": "high"}],
        indirect=True,
        ids=repr,
    )
    def test_out_of_range_or_missing_scores_are_refused(
        self,
        scores,
    ):
        with pytest.raises(ValidationError):
            Scores.model_validate(scores)


class TestModuleRating:
    """A rated module validates assignments too, so no rule can push a score or a count out of range."""

    def test_assignments_are_validated(
        self,
        rating,
    ):
        with pytest.raises(ValidationError):
            rating.scores.biz = 140
        with pytest.raises(ValidationError):
            rating.loc = -5

    def test_labels_survive_json(
        self,
        rating,
    ):
        rating.labels = [
            ModuleLabel.model_validate(
                {"label": "untested", "weight": 12.5, "points": {"unverified": 40.0}, "count": 3}
            ),
        ]
        again = ModuleRating.model_validate_json(rating.model_dump_json())
        assert again.labels == rating.labels
        assert again.labels[0].label is Label.UNTESTED

    def test_a_rating_stored_before_labels_has_none(
        self,
        rating,
    ):
        stored = rating.model_dump(mode="json", exclude={"labels"})
        assert ModuleRating.model_validate(stored).labels == []

    def test_a_rating_stored_before_the_atlas_has_no_detail(
        self,
        rating,
    ):
        stored = rating.model_dump(mode="json", exclude={"depends_on", "dependents", "source_files", "functions"})
        again = ModuleRating.model_validate(stored)
        assert (again.depends_on, again.dependents, again.source_files, again.functions) == ([], [], [], [])

    @pytest.mark.parametrize("ratings", [lf("atlas_ratings")], indirect=True)
    def test_the_detail_survives_json(
        self,
        rating,
    ):
        again = ModuleRating.model_validate_json(rating.model_dump_json())
        assert again.functions == rating.functions
        assert (again.depends_on, again.source_files[0].path) == (["src/core"], "src/api/f00.py")

    def test_a_label_outside_the_vocabulary_is_refused(
        self,
    ):
        with pytest.raises(ValidationError):
            ModuleLabel.model_validate({"label": "haunted", "weight": 1.0, "points": {}})


class TestFacts:
    """The facts behind a module's scores survive JSON, counters and all, and stay in range."""

    def test_facts_keep_their_counters_through_json(
        self,
        facts,
    ):
        back = Facts.model_validate_json(facts.model_dump_json())
        assert back == facts
        assert back.test_scales.most_common(1) == [("unit", 2)]

    def test_a_share_of_the_code_above_one_is_refused(
        self,
        facts,
    ):
        with pytest.raises(ValidationError):
            Facts.model_validate({**facts.model_dump(), "share": 1.5})


class TestJudgement:
    """A reviewer's judgement is untrusted: an entry that doesn't validate is dropped rather than failing it all."""

    @pytest.mark.parametrize("judgement", [lf("untidy_judgement")], indirect=True, ids=["untidy"])
    def test_invalid_entries_are_dropped_not_fatal(
        self,
        judgement,
    ):
        assert list(judgement.modules) == ["a"]
        assert list(judgement.modules["a"]) == ["business"]
        assert len(judgement.modules["a"]["business"].reason) == 240

    @pytest.mark.parametrize("judgement", ["not an object"], indirect=True)
    def test_a_judgement_that_is_not_an_object_has_no_levels(
        self,
        judgement,
    ):
        assert judgement.modules == {}

    @pytest.mark.parametrize("judgement", [lf("hostile_summaries")], indirect=True, ids=["hostile"])
    def test_only_plain_summaries_are_kept(
        self,
        judgement,
    ):
        assert judgement.summaries == {".": "Rates how risky each module is, and maps it for people and agents."}


class TestFolderSummary:
    """A folder's summary is plain prose of at most 3 lines and 300 characters, its whitespace collapsed."""

    @pytest.mark.parametrize(
        ("text", "kept"),
        [
            ("Rates risk.", "Rates risk."),
            ("Lit le rôle: «»", None),
            ("Le rôle d'un dossier (ses modules) & tests? Oui!", "Le rôle d'un dossier (ses modules) & tests? Oui!"),
            ("Runs `fathom action`; see a/b.", "Runs `fathom action`; see a/b."),
            ("one\ntwo\nthree", "one two three"),
            ("x" * 300, "x" * 300),
            ("x" * 301, None),
            ("snake_case", "snake_case"),
            ("a\u200bb", None),
        ],
        ids=[
            "plain",
            "guillemets",
            "unicode letters",
            "backticks",
            "three lines",
            "300",
            "301",
            "underscore",
            "zero width",
        ],
    )
    def test_the_text(
        self,
        text,
        kept,
    ):
        if kept is None:
            with pytest.raises(ValidationError):
                FolderSummary.model_validate({"text": text})
        else:
            assert FolderSummary.model_validate({"text": text}).text == kept
