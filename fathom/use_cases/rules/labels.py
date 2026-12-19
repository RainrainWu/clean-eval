"""A module's labels: what makes it risky to change, weighed by the overall points they account for."""

from collections.abc import Mapping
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
from fathom.use_cases.rules.wording import (
    dependents,
    plural,
)

LABEL_FLOOR = 1.0
DRIVING_WEIGHT = 1.0  # fewer overall points than this don't drive the risk
TOP_LABELS = 3
# Neutral for a module without functions, so they say nothing about it then.
FUNCTION_TERMS = frozenset(("longest_func", "complex_funcs", "avg_complexity"))


def aspect_weights(
    scores: AspectScores,
    peak_share: float,
    weights: Optional[Mapping[Aspect, float]] = None,
) -> dict[Aspect, float]:
    """How many overall points one more point of each aspect adds, at `scores`."""
    values = {aspect: getattr(scores, aspect.score_key) for aspect in Aspect}
    base = overall_value(*values.values(), peak_share, weights)
    points = {}
    for aspect, value in values.items():
        if value is None:
            points[aspect] = 0.0
            continue
        raised = {**values, aspect: value + 1}
        points[aspect] = overall_value(*raised.values(), peak_share, weights) - base
    return points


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
    """(count, evidence) of a label of effect kinds, summed over its kinds, or None for another label."""
    kinds = [
        kind
        for (aspect, kind), named in TERM_LABELS.items()
        if aspect is Aspect.EFFECTS and named is label and kind in facts.effect_counts
    ]
    if not kinds:
        return None
    examples = [facts.effect_examples[kind] for kind in kinds if facts.effect_examples.get(kind)]
    return sum(facts.effect_counts[kind] for kind in kinds), examples


def structure_detail(
    facts: Facts,
    policy: Policy,
    label: Label,
) -> tuple[Optional[int], list[str]]:
    """(count, evidence) of a label of the module's place, size and code."""
    n, longest, long_share, cx_share, avg_cx = function_shape(facts, policy)
    details = {
        Label.CORE_DEPENDENCY: (facts.fan_in, ["%s on it" % dependents(facts.fan_in)]),
        Label.BUSINESS_CRITICAL: (None, ["its name matches a core-flow keyword"]),
        Label.LARGE_MODULE: (facts.loc, ["%d%% of the repository's code" % round(facts.share * 100)]),
        Label.SCHEMA: (facts.migrations, [plural(facts.migrations, "migration file")]),
        Label.LONG_FUNCTIONS: (
            round(long_share * n),
            [
                "%d of %s over %d lines, longest %d"
                % (round(long_share * n), plural(n, "function"), policy.long_func_lines, longest)
            ],
        ),
        Label.INTRICATE_LOGIC: (
            round(cx_share * n),
            [
                "%d of %s over complexity %d, mean %.1f"
                % (round(cx_share * n), plural(n, "function"), policy.complex_func, avg_cx)
            ],
        ),
        Label.SILENT_FAILURES: (
            facts.broad + facts.swallow,
            ["%d broad and %d swallowed exception handlers" % (facts.broad, facts.swallow)],
        ),
        Label.UNTYPED: (None, ["%d%% of functions fully typed" % round((facts.typed_share or 0) * 100)]),
        Label.TANGLED: (facts.fan_out, ["depends on %s" % plural(facts.fan_out, "module")]),
        Label.BIG_FILES: (
            facts.big_files,
            ["%s over %d lines" % (plural(facts.big_files, "file"), policy.big_file_lines)],
        ),
        Label.TECH_DEBT: (facts.todo, [plural(facts.todo, "TODO marker")]),
    }
    return details.get(label, (None, []))


def test_detail(
    facts: Facts,
    label: Label,
) -> tuple[Optional[int], list[str]]:
    """(count, evidence) of a label of the module's tests."""
    _, coverage = test_ratio(facts)
    untested = facts.graph_functions - facts.linked_functions
    evidence = ["%d of %s linked to tests" % (facts.linked_functions, plural(facts.graph_functions, "function"))]
    if facts.line_rate is not None:
        evidence.append("%d%% line rate" % round(facts.line_rate * 100))
    details = {
        Label.UNTESTED: (untested if coverage is not None else None, evidence),
        Label.NARROW_TESTS: (None, ["its linked tests reach one scale at most"]),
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
    """The labels of a module rated `scores` from its `facts`, most weight first, from LABEL_FLOOR aspect points."""
    weights = aspect_weights(scores, policy.overall_peak_share, policy.aspect_weights)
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
