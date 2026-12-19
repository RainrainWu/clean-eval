"""Go's coverage profile (external/coverprofile.py): telling a profile from other text."""

import pytest

from fathom.external.coverprofile import is_profile


class TestIsProfile:
    """A coverprofile starts with its `mode:` line; anything else isn't one."""

    @pytest.mark.parametrize(
        ("text", "profile"),
        [
            ("mode: set\nshop/a.go:3.10,5.2 1 1\n", True),
            ("mode: atomic\n", True),
            ('<?xml version="1.0"?>\n<coverage line-rate="0.5"/>\n', False),
            ("shop/a.go:3.10,5.2 1 1\nmode: set\n", False),
            ("mode: set extra\n", False),
            ("", False),
        ],
        ids=["set", "atomic", "cobertura", "mode not first", "a malformed mode", "empty"],
    )
    def test_is_profile(
        self,
        text,
        profile,
    ):
        assert is_profile(text) is profile
