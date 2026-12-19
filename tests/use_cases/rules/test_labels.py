"""A module's labels (use_cases/rules/labels.py), weighed by the overall points they account for."""

import pytest
from pytest_lazy_fixtures import (
    lf,
    lfc,
)

from fathom.domain.policy import Aspect
from fathom.domain.rating import (
    AspectScores,
    Label,
)
from fathom.use_cases.rules.heatmap import (
    overall,
    rate_module,
)
from fathom.use_cases.rules.labels import (
    aspect_weights,
    module_labels,
    structure_detail,
    with_labels,
)


@pytest.mark.parametrize("facts", [lf("every_label_facts")], indirect=True, ids=["every label"])
class TestEveryLabel:
    """A module with every risky trait: every label is reachable, and the labels account for its scores."""

    def test_every_label_is_given(
        self,
        facts,
        policy,
    ):
        rating = rate_module(facts, [], policy)
        assert {label.label for label in module_labels(facts, policy, rating.baseline)} == set(Label)

    def test_the_points_of_an_aspect_add_up_to_its_score(
        self,
        facts,
        policy,
    ):
        rating = rate_module(facts, [], policy)
        labels = module_labels(facts, policy, rating.baseline)
        for aspect in Aspect:
            added = sum(label.points.get(aspect, 0) for label in labels)
            assert added == pytest.approx(getattr(rating.baseline, aspect.score_key), abs=1.5), aspect

    def test_the_weights_add_up_to_about_the_overall_score(
        self,
        facts,
        policy,
    ):
        rating = rate_module(facts, [], policy)
        weights = sum(label.weight for label in module_labels(facts, policy, rating.baseline))
        assert weights == pytest.approx(rating.scores.overall, rel=0.15)

    def test_labels_come_most_weight_first(
        self,
        facts,
        policy,
    ):
        rating = rate_module(facts, [], policy)
        weights = [label.weight for label in module_labels(facts, policy, rating.baseline)]
        assert weights == sorted(weights, reverse=True)

    def test_a_label_says_how_often_and_where(
        self,
        facts,
        policy,
    ):
        rating = rate_module(facts, [], policy)
        labels = {label.label: label for label in module_labels(facts, policy, rating.baseline)}
        assert (labels[Label.WRITES_DATA].count, labels[Label.WRITES_DATA].evidence) == (
            8,
            ["src/x/repo.py:88"],
        )
        assert labels[Label.CORE_DEPENDENCY].points.keys() == {Aspect.BUSINESS, Aspect.EFFECTS}
        assert labels[Label.LONG_FUNCTIONS].evidence == ["5 of 20 functions over 60 lines, longest 120"]


@pytest.mark.parametrize("facts", [lf("untested_facts")], indirect=True, ids=["untested"])
class TestUntestedModule:
    """A module no test reaches: Unverified drives it, and a trait adding under a point is no label."""

    def test_untested_comes_first(
        self,
        facts,
        policy,
    ):
        rating = rate_module(facts, [], policy)
        labels = module_labels(facts, policy, rating.baseline)
        assert labels[0].label is Label.UNTESTED
        assert labels[0].count == 20

    def test_a_trait_under_the_floor_is_left_out(
        self,
        facts,
        policy,
    ):
        rating = rate_module(facts, [], policy)
        assert Label.TECH_DEBT not in {label.label for label in module_labels(facts, policy, rating.baseline)}


class TestNeutralTerms:
    """Terms that only hold a neutral value say nothing about the module, so they give no label."""

    @pytest.mark.parametrize(
        "facts",
        [{"funcs": [], "typed_share": None, "graph_functions": 0, "linked_functions": 0}],
        indirect=True,
        ids=["no functions"],
    )
    def test_a_module_without_functions_has_no_function_labels(
        self,
        facts,
        policy,
    ):
        rating = rate_module(facts, [], policy)
        given = {label.label for label in module_labels(facts, policy, rating.baseline)}
        assert given.isdisjoint({Label.LONG_FUNCTIONS, Label.INTRICATE_LOGIC, Label.UNTYPED, Label.UNTESTED})

    @pytest.mark.parametrize(
        "facts",
        [lfc(lambda overrides: {**overrides, "na_reason": "infrastructure"}, lf("untested_facts"))],
        indirect=True,
        ids=["not applicable"],
    )
    def test_an_aspect_that_doesnt_apply_gives_no_labels(
        self,
        facts,
        policy,
    ):
        rating = rate_module(facts, [], policy)
        assert all(Aspect.UNVERIFIED not in label.points for label in module_labels(facts, policy, rating.baseline))


class TestAspectWeights:
    """How many overall points one more point of each aspect adds."""

    @pytest.mark.parametrize(
        ("scores", "counted", "uncounted"),
        [
            ({"biz": 20, "effects": 10, "entropy": 10, "unverified": 80}, Aspect.UNVERIFIED, Aspect.EFFECTS),
            ({"biz": 10, "effects": 60, "entropy": 30, "unverified": None}, Aspect.EFFECTS, Aspect.UNVERIFIED),
        ],
        ids=["untested", "not applicable"],
    )
    def test_the_driving_aspect_outweighs_the_others(
        self,
        scores,
        counted,
        uncounted,
    ):
        weights = aspect_weights(AspectScores.model_validate(scores), 0.5)
        assert weights[counted] == max(weights.values())
        assert weights[uncounted] == 0

    def test_the_weights_match_the_overall_score_near_a_module(
        self,
    ):
        scores = AspectScores(
            biz=40,
            effects=30,
            entropy=20,
            unverified=50,
        )
        weights = aspect_weights(scores, 0.5)
        raised = scores.model_copy(update={"unverified": 60})
        assert overall(raised) - overall(scores) == pytest.approx(10 * weights[Aspect.UNVERIFIED], abs=1)


class TestWithLabels:
    """A rating gets the labels of its facts; one without facts keeps none."""

    @pytest.mark.parametrize("facts", [lf("untested_facts")], indirect=True, ids=["untested"])
    def test_a_rating_gets_its_labels(
        self,
        facts,
        policy,
    ):
        assert with_labels(rate_module(facts, [], policy), policy).labels[0].label is Label.UNTESTED

    def test_a_rating_without_facts_keeps_none(
        self,
        rating,
        policy,
    ):
        assert with_labels(rating, policy).labels == []


@pytest.mark.parametrize("facts", [{"fan_in": 1, "fan_out": 1}], indirect=True, ids=["one each way"])
class TestOneDependency:
    """A count of one reads in the singular."""

    def test_one_module_each_way(
        self,
        facts,
        policy,
    ):
        assert structure_detail(facts, policy, Label.CORE_DEPENDENCY) == (1, ["1 module depends on it"])
        assert structure_detail(facts, policy, Label.TANGLED) == (1, ["depends on 1 module"])
