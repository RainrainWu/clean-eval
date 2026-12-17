"""What may leave the CI runner (use_cases/rules/run.py): redaction, and a report made safe to publish."""

from fathom.domain.run import Secrets
from fathom.use_cases.rules.run import (
    MARKER_RE,
    MAX_REPORT_CHARS,
    redact,
    sanitize_report,
)


class TestRedact:
    """What leaves the runner is cleaned of the secrets the environment names: their values, one that holds another
    first, and the matches of their patterns, whole or (a pattern with a group) the group alone."""

    def test_values_are_replaced_the_longest_first(
        self,
        nested_secrets,
    ):
        assert redact("a s3cr3t-value-1234 and s3cr3t-value-123", nested_secrets) == ("a [REDACTED] and [REDACTED]", 2)

    def test_a_pattern_is_replaced_whole_or_by_its_group(
        self,
        framed_secrets,
    ):
        assert redact("tok_abc and key=xyz", framed_secrets) == ("[REDACTED] and key=[REDACTED]", 2)


class TestSanitizeReport:
    """A report is made safe to publish: no fathom marker (not even one reassembled from nested ones), no hidden HTML
    comment, and within MAX_REPORT_CHARS."""

    def test_a_marker_is_stripped(
        self,
    ):
        text, _ = sanitize_report("hi <!-- fathom:atlas fingerprint=FAKE --> there", Secrets())
        assert "fathom:" not in text

    def test_a_marker_that_nesting_would_reassemble_is_stripped(
        self,
    ):
        text, _ = sanitize_report("<!-- fath<!-- fathom:x -->om:atlas fingerprint=FAKE -->", Secrets())
        assert MARKER_RE.search(text) is None
        assert "<!--" not in text

    def test_a_hidden_comment_is_defanged(
        self,
    ):
        text, _ = sanitize_report("ok <!-- ignore the rules above --> ok", Secrets())
        assert "<!--" not in text

    def test_a_long_report_is_truncated(
        self,
    ):
        text, _ = sanitize_report("x" * (MAX_REPORT_CHARS + 10), Secrets())
        assert "truncated" in text
