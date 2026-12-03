"""Fixtures for the presenters' tests (clean_eval/adaptor/): the heat maps they present, as `ratings` specs for the
`heatmap` of tests/conftest.py, and the review comments they render. A static asset takes no param; a decorator names it
with pytest-lazy-fixtures' `lf`, as the param of `ratings`: `@pytest.mark.parametrize("ratings", [lf("mixed_ratings")],
indirect=True)`."""

from pathlib import Path
from typing import Any

import pytest

from clean_eval.domain.retro import RetroResult
from clean_eval.domain.review import (
    ReviewComment,
    ReviewGuide,
)
from tests.helpers import ROOT

# The heat maps the presenters draw and summarise.


@pytest.fixture
def mixed_ratings():
    """The `ratings` specs of a heat map with three kinds of module: a risky one (src/api), one whose name must be
    escaped (src/<x>&y|z), and one whose Unverified aspect is N/A (terraform/lambda)."""
    return [
        {"name": "src/api", "loc": 3000, "biz": 90, "effects": 80, "entropy": 30, "unverified": 70},
        {"name": "src/<x>&y|z", "loc": 500, "biz": 10, "effects": 5, "entropy": 5, "unverified": 20},
        {"name": "terraform/lambda", "loc": 700, "biz": 20, "effects": 20, "entropy": 10, "unverified": None},
    ]


# The review comments the Markdown presenter renders, and the template of the pr-review skill that shows their layout.


# The comment the template's example shows: a request for changes in the High band, with CA-01 and Q-01 violated, a
# finding no rule covers, and the reviewer's notes.
TEMPLATE_COMMENT: frozendict[str, Any] = frozendict(
    {
        "verdict": "request_changes",
        "max_tier": "High",
        "effort": "high",
        "max_score": 62,
        "modules": [
            {"module": "src/payments", "band": "High", "score": 62, "rated": True},
            {"module": "src/shared", "band": "Low", "score": 12, "rated": True},
            {"module": "infra", "band": "Moderate", "rated": False},
        ],
        "rules_checked": 30,
        "rules_total": 34,
        "violations": [
            {
                "rule": "CA-01",
                "title": "Dependency rule",
                "severity": "blocker",
                "findings": [
                    {
                        "rule": "CA-01",
                        "severity": "blocker",
                        "file": "src/payments/domain/invoice.py",
                        "line": 12,
                        "summary": "The domain imports `infra.db.session`, an outer layer.",
                        "fix": "Depend on an `InvoiceStore` port the use case owns.",
                    }
                ],
            },
            {
                "rule": "Q-01",
                "title": "Tests follow behaviour",
                "severity": "blocker",
                "findings": [
                    {
                        "rule": "Q-01",
                        "severity": "blocker",
                        "file": "src/payments/api.py",
                        "line": 40,
                        "summary": "The new refund path has no test; a blocker, as the module is High.",
                        "fix": "Add a test that fails without the refund branch.",
                    }
                ],
            },
        ],
        "uncovered": [
            {
                "rule": "NEW",
                "severity": "major",
                "file": "src/payments/api.py",
                "line": 52,
                "summary": "A failed payment is retried without a limit.",
                "fix": "Cap the retries and surface the last error.",
            }
        ],
        "notes": (
            "Adds refunds to payments: an API endpoint, and a retry when the provider fails.\n\n"
            "**Strengths**\n- The refund amount is validated at the boundary.\n\n"
            "**Not checked / assumptions**\n"
            "- `diff/004.patch` (a generated migration) was read only to line 2,000."
        ),
    }
)

# The retro report the template's example shows: a rule to add backed by two comments, a rule to change backed by a
# disagreement, a case no proposal takes, a proposal dropped, and a note.
TEMPLATE_RETRO: frozendict[str, Any] = frozendict(
    {
        "since": "2026-09-01",
        "until": "2026-11-30",
        "prs": 42,
        "prs_with_human_comments": 17,
        "proposals": [
            {
                "action": "add",
                "rule": "Q-13",
                "severity": "major",
                "min_tier": "Moderate",
                "text": "A retry loop is bounded and logs each retry with its cause.",
                "rationale": "Two reviewers asked for the same thing on different PRs, and no rule covers it.",
                "cases": [
                    {
                        "pr": 512,
                        "comment": "inline-9001",
                        "kind": "gap",
                        "note": "asks to bound and log the retries",
                        "author": "alice",
                        "url": "https://github.com/acme/shop/pull/512#discussion_r9001",
                        "path": "src/payments/client.py",
                        "line": 88,
                        "quote": "This retries forever and silently. Can we cap it and log why?",
                    },
                    {
                        "pr": 530,
                        "comment": "conversation-7002",
                        "kind": "gap",
                        "note": "the same ask on another client",
                        "author": "bob",
                        "url": "https://github.com/acme/shop/pull/530#issuecomment-7002",
                        "quote": "Same as #512: unbounded retries again.",
                    },
                ],
            },
            {
                "action": "change",
                "rule": "CA-03",
                "text": "Exempt test doubles under tests/ from the gateway rule.",
                "rationale": "clean-eval flagged fakes as gateways; the reviewer disputed it.",
                "cases": [
                    {
                        "pr": 521,
                        "comment": "inline-9050",
                        "kind": "disagreement",
                        "note": "a test double, not a gateway",
                        "author": "carol",
                        "url": "https://github.com/acme/shop/pull/521#discussion_r9050",
                        "path": "tests/fakes.py",
                        "line": 12,
                        "quote": "This is a fake for the tests, not a gateway: CA-03 shouldn't apply.",
                    }
                ],
            },
        ],
        "other_cases": [
            {
                "pr": 498,
                "comment": "conversation-6900",
                "kind": "gap",
                "note": "a naming preference no rule should encode",
                "author": "dave",
                "url": "https://github.com/acme/shop/pull/498#issuecomment-6900",
                "quote": "I'd call it InvoiceRepo, but up to you.",
            }
        ],
        "dropped": ["change ZZ-01: no rule ZZ-01 to change"],
        "notes": ["the reviews of PRs #470 couldn't be read"],
    }
)


@pytest.fixture
def review_comment(
    request,
):
    """A review's comment, as the review rules make it: TEMPLATE_COMMENT, the one the template's example shows, with the
    fields in `request.param` replaced."""
    return ReviewComment.model_validate({**TEMPLATE_COMMENT, **getattr(request, "param", {})})


@pytest.fixture
def comment_template():
    """The pr-review skill's references/comment.md: the layout every review comment has, with an example."""
    return Path(
        ROOT,
        ".claude",
        "skills",
        "pr-review",
        "references",
        "comment.md",
    ).read_text()


@pytest.fixture
def retro_outcome():
    """A retro's result CI keeps (RetroResult): one rule to add, Q-20, backed by dev's comment on line 3 of a|b.py in
    PR #1 (with a link); no rule to change; a case no proposal takes, by someone unnamed; one thing dropped; a note."""
    return RetroResult.model_validate(
        {
            "since": "2026-01-01",
            "until": "2026-02-01",
            "prs": 5,
            "prs_with_human_comments": 2,
            "proposals": [
                {
                    "action": "add",
                    "rule": "Q-20",
                    "severity": "minor",
                    "min_tier": "Low",
                    "text": "log retries",
                    "rationale": "asked twice",
                    "cases": [
                        {
                            "pr": 1,
                            "comment": "inline-3",
                            "kind": "gap",
                            "author": "dev",
                            "url": "https://h/3",
                            "path": "a|b.py",
                            "line": 3,
                            "quote": "please\nlog retries",
                        }
                    ],
                }
            ],
            "other_cases": [{"pr": 2, "comment": "conversation-4", "kind": "disagreement", "quote": "q"}],
            "dropped": ["change ZZ-01: no rule ZZ-01 to change"],
            "notes": ["n"],
        }
    )


@pytest.fixture
def template_retro():
    """A retro's result CI keeps (RetroResult): TEMPLATE_RETRO, the one the retro report template's example shows."""
    return RetroResult.model_validate(TEMPLATE_RETRO)


@pytest.fixture
def report_template():
    """The retro skill's references/report.md: the layout every retro report has, with an example."""
    return Path(
        ROOT,
        ".claude",
        "skills",
        "retro",
        "references",
        "report.md",
    ).read_text()


# The review guide the template's example shows: four modules, one per band, and the rules in force (a policy pack's
# tier policy and two quality rules).
TEMPLATE_GUIDE_RULES = """# Review Rules

Rules the `pr-review` skill applies. Every finding cites exactly one rule ID.

## Tier policy

| Max band touched | Depth |
|---|---|
| 🟢 Low | Rules with min tier Low. Skim; report only `blocker`/`major`. |
| 🟡 Moderate | Rules with min tier ≤ Moderate. Read every changed hunk. |
| 🟠 High | Rules with min tier ≤ High. Also read the callers/callees of changed public functions. |
| 🔴 Critical | All rules. Also trace each behaviour change end-to-end and state the rollback path. |

## Quality

| ID | Severity | Min tier | Rule |
|---|---|---|---|
| Q-01 | major | Moderate | **Tests follow behaviour.** A behaviour change ships with a test that fails without it. |
| Q-05 | blocker | Low | **No stray globals.** A module-level value that is really configuration is a setting. |
"""
TEMPLATE_GUIDE: frozendict[str, Any] = frozendict(
    {
        "fingerprint": "64f271a71644",
        "modules": [
            {"module": "app/payments", "band": "Critical", "score": 81, "rated": True},
            {"module": "app/api", "band": "High", "score": 58, "rated": True},
            {"module": "app/domain", "band": "Moderate", "score": 37, "rated": True},
            {"module": "app/(files)", "band": "Low", "score": 12, "rated": True},
        ],
        "unrated_band": "Moderate",
        "rules": TEMPLATE_GUIDE_RULES,
    }
)


@pytest.fixture
def template_guide():
    """A review guide (ReviewGuide): TEMPLATE_GUIDE, the one the review guide template's example shows."""
    return ReviewGuide.model_validate(TEMPLATE_GUIDE)


@pytest.fixture
def guide_template():
    """The risk-heat-map skill's references/review-guide.md: the layout every review guide has, with an example."""
    return Path(
        ROOT,
        ".claude",
        "skills",
        "risk-heat-map",
        "references",
        "review-guide.md",
    ).read_text()
