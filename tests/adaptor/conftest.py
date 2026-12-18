"""Fixtures for the presenters' tests: the heat maps they present, as `ratings` specs."""

import pytest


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
                {"label": "writes-storage", "weight": 30.0, "points": {"effects": 60.0}},
                {"label": "untested", "weight": 20.0, "points": {"unverified": 70.0}},
                {"label": "core-dependency", "weight": 10.0, "points": {"business": 50.0}},
                {"label": "known-debt", "weight": 0.5, "points": {"entropy": 2.0}},
            ),
        },
        {"name": "src/<x>&y|z", "loc": 500, "biz": 10, "effects": 5, "entropy": 5, "unverified": 20},
        {"name": "terraform/lambda", "loc": 700, "biz": 20, "effects": 20, "entropy": 10, "unverified": None},
    ]
