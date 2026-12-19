"""Fixtures for the presenters' tests: a renderer that records the views it is handed."""

from unittest.mock import create_autospec

import pytest

from fathom.use_cases.interfaces import Renderer


@pytest.fixture
def renderer():
    """A Renderer that answers "rendered" and records each view it is handed."""
    mock = create_autospec(Renderer, instance=True)
    mock.render.return_value = "rendered"
    return mock
