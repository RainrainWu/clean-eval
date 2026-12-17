"""A module's labels: what it does that makes it risky to change. Each term of the four aspect rules
(rules/heatmap.py) adds points to its aspect; a label gathers the terms TERM_LABELS gives it, and is weighed by how many
points of the overall score those aspect points account for."""

from typing import Optional

from fathom.domain.policy import (
    Aspect,
    Policy,
)
from fathom.domain.rating import (
    TERM_LABELS,
    AspectScores,
    Facts,
    Label,
    ModuleLabel,
    ModuleRating,
)
from fathom.use_cases.rules.heatmap import (
    business_terms,
    effects_terms,
    entropy_terms,
    function_shape,
    overall_value,
    test_ratio,
    unverified_terms,
)

LABEL_FLOOR = 1.0  # a label adding fewer aspect points than this is left out
DRIVING_WEIGHT = 1.0  # a label accounting for fewer overall points doesn't drive the module's risk
TOP_LABELS = 3  # the labels a summary shows for a module: what most drives its risk
# Entropy terms that take a neutral value when a module has no functions, and so say nothing about it then.
FUNCTION_TERMS = frozenset(("longest_func", "complex_funcs", "avg_complexity"))


def aspect_weights(
    scores: AspectScores,
    peak_share: float,
) -> dict[Aspect, float]:
    """How many points of the overall score one more point of each aspect adds, at `scores`: the overall score mixes
    the worst aspect with a geometric mean, so an aspect's weight depends on where the module stands."""
    values = {aspect: getattr(scores, aspect.score_key) for aspect in Aspect}
    base = overall_value(*values.values(), peak_share)
    weights = {}
    for aspect, value in values.items():
        if value is None:
            weights[aspect] = 0.0
            continue
        raised = {**values, aspect: value + 1}
        weights[aspect] = overall_value(*raised.values(), peak_share) - base
    return weights


def term_points(
    facts: Facts,
    policy: Policy,
) -> dict[Aspect, dict[str, float]]:
    """The points of every term of the four aspects, without the terms that only hold a neutral value."""
    effects = effects_terms(facts, policy)
    entropy = entropy_terms(facts, policy)
    if not facts.funcs:
        entropy = {key: value for key, value in entropy.items() if key not in FUNCTION_TERMS}
    if facts.typed_share is None:
        entropy.pop("untyped", None)
    return {
        Aspect.BUSINESS: business_terms(facts, policy),
        Aspect.EFFECTS: effects,
        Aspect.ENTROPY: entropy,
        Aspect.UNVERIFIED: unverified_terms(facts, sum(effects.values()), policy) or {},
    }


def kept_to_score(
    terms: dict[str, float],
) -> dict[str, float]:
    """Unverified's terms scaled down to the 100 points the aspect is kept to."""
    total = sum(terms.values())
    return {key: value * 100 / total for key, value in terms.items()} if total > 100 else terms


def label_points(
    points: dict[Aspect, dict[str, float]],
) -> dict[Label, dict[Aspect, float]]:
    """The aspect points of each label, its terms added up."""
    gathered: dict[Label, dict[Aspect, float]] = {}
    for aspect, terms in points.items():
        for key, value in (kept_to_score(terms) if aspect is Aspect.UNVERIFIED else terms).items():
            label = TERM_LABELS.get((aspect, key))
            if label is not None and value > 0:
                by_aspect = gathered.setdefault(label, {})
                by_aspect[aspect] = by_aspect.get(aspect, 0.0) + value
    return gathered


def effect_detail(
    facts: Facts,
    label: Label,
) -> Optional[tuple[Optional[int], list[str]]]:
    """(count, evidence) of a label of an effect kind, or None for another label."""
    for (aspect, kind), named in TERM_LABELS.items():
        if aspect is Aspect.EFFECTS and named is label and kind in facts.effect_counts:
            example = facts.effect_examples.get(kind)
            return facts.effect_counts[kind], [example] if example else []
    return None


def structure_detail(
    facts: Facts,
    policy: Policy,
    label: Label,
) -> tuple[Optional[int], list[str]]:
    """(count, evidence) of a label of the module's place, size and code."""
    n, longest, long_share, cx_share, avg_cx = function_shape(facts, policy)
    details = {
        Label.CORE_DEPENDENCY: (facts.fan_in, ["%d modules depend on it" % facts.fan_in]),
        Label.BUSINESS_KEYWORD: (None, ["its name matches a core-flow keyword"]),
        Label.LARGE_MODULE: (facts.loc, ["%d%% of the repository's code" % round(facts.share * 100)]),
        Label.SCHEMA_MIGRATIONS: (facts.migrations, ["%d migration files" % facts.migrations]),
        Label.LONG_FUNCTIONS: (
            round(long_share * n),
            [
                "%d of %d functions over %d lines, longest %d"
                % (round(long_share * n), n, policy.long_func_lines, longest)
            ],
        ),
        Label.COMPLEX_FUNCTIONS: (
            round(cx_share * n),
            [
                "%d of %d functions over complexity %d, mean %.1f"
                % (round(cx_share * n), n, policy.complex_func, avg_cx)
            ],
        ),
        Label.SWALLOWED_ERRORS: (
            facts.broad + facts.swallow,
            ["%d broad and %d swallowed exception handlers" % (facts.broad, facts.swallow)],
        ),
        Label.UNTYPED: (None, ["%d%% of functions fully typed" % round((facts.typed_share or 0) * 100)]),
        Label.TANGLED: (facts.fan_out, ["depends on %d modules" % facts.fan_out]),
        Label.BIG_FILES: (facts.big_files, ["%d files over %d lines" % (facts.big_files, policy.big_file_lines)]),
        Label.TODOS: (facts.todo, ["%d TODO markers" % facts.todo]),
    }
    return details.get(label, (None, []))


def test_detail(
    facts: Facts,
    label: Label,
) -> tuple[Optional[int], list[str]]:
    """(count, evidence) of a label of the module's tests."""
    _, coverage = test_ratio(facts)
    untested = facts.graph_functions - facts.linked_functions
    evidence = ["%d of %d functions linked to tests" % (facts.linked_functions, facts.graph_functions)]
    if facts.line_rate is not None:
        evidence.append("%d%% line rate" % round(facts.line_rate * 100))
    details = {
        Label.UNTESTED: (untested if coverage is not None else None, evidence),
        Label.SINGLE_SCALE_TESTS: (None, ["its linked tests reach one scale at most"]),
        Label.NO_INTEGRATION_TESTS: (None, ["it writes or is widely depended on, with no integration or e2e test"]),
    }
    return details.get(label, (None, []))


def label_detail(
    facts: Facts,
    policy: Policy,
    label: Label,
) -> tuple[Optional[int], list[str]]:
    """(count, evidence) of `label` in the module."""
    effect = effect_detail(facts, label)
    if effect is not None:
        return effect
    count, evidence = structure_detail(facts, policy, label)
    return (count, evidence) if evidence else test_detail(facts, label)


def module_labels(
    facts: Facts,
    policy: Policy,
    scores: AspectScores,
) -> list[ModuleLabel]:
    """The labels of a module rated `scores` from its `facts`, most weight first: those adding at least LABEL_FLOOR
    aspect points, each weighed by the overall points its aspect points account for at `scores`."""
    weights = aspect_weights(scores, policy.overall_peak_share)
    gathered = label_points(term_points(facts, policy))
    labels = []
    for label, points in gathered.items():
        if sum(points.values()) < LABEL_FLOOR:
            continue
        count, evidence = label_detail(facts, policy, label)
        labels.append(
            ModuleLabel(
                label=label,
                weight=round(sum(value * weights[aspect] for aspect, value in points.items()), 1),
                points={aspect: round(value, 1) for aspect, value in points.items()},
                count=count,
                evidence=evidence,
            )
        )
    return sorted(labels, key=lambda module_label: (-module_label.weight, module_label.label.value))


def with_labels(
    rating: ModuleRating,
    policy: Policy,
) -> ModuleRating:
    """`rating` with the labels of its facts and static scores (none without facts)."""
    if rating.facts is not None:
        rating.labels = module_labels(rating.facts, policy, rating.baseline)
    return rating


def driving_labels(
    module: ModuleRating,
) -> list[ModuleLabel]:
    """The labels that drive a module's risk: those accounting for at least DRIVING_WEIGHT overall points, most first."""
    return [module_label for module_label in module.labels if module_label.weight >= DRIVING_WEIGHT]
