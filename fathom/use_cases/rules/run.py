"""What may leave the CI runner. Agent text and tool output can carry secrets (read from the environment or the
checkout) and hidden instructions, so everything written out is cleaned first: the secrets the environment names
(values, and the patterns of well-known credentials) become [REDACTED], and HTML comments are defanged."""

import re

from fathom.domain.run import Secrets

REDACTED = "[REDACTED]"
MARKER_RE = re.compile(r"<!--\s*fathom:[^>]*-->")
MAX_REPORT_CHARS = 60_000  # a longer report is cut, so that it fits in a job summary


def neutralize_comments(
    text: str,
) -> str:
    """Report text may not carry HTML comments: strip fathom markers until none reassemble from nested input, then
    defang every remaining `<!--`, so nothing hidden (or marker-like) reaches the job summary."""
    while True:
        stripped = MARKER_RE.sub("", text)
        if stripped == text:
            break
        text = stripped
    return text.replace("<!--", "&lt;!--")


def masked(
    found: re.Match[str],
) -> str:
    """What a secret pattern's match becomes: REDACTED in place of the pattern's group when it has one (the secret the
    rest frames), else in place of all of it."""
    if not found.re.groups or found.start(1) < 0:
        return REDACTED
    whole, offset = found.group(0), found.start()
    return whole[: found.start(1) - offset] + REDACTED + whole[found.end(1) - offset :]


def redact(
    text: str,
    secrets: Secrets,
) -> tuple[str, int]:
    """(text with the `secrets` replaced, number of replacements): their values, longest first so a secret that holds
    another is replaced whole, then the matches of their patterns."""
    n = 0
    for v in sorted(secrets.values, key=len, reverse=True):
        if v in text:
            n += text.count(v)
            text = text.replace(v, REDACTED)
    for pattern in secrets.patterns:
        text, k = pattern.subn(masked, text)
        n += k
    return text, n


def sanitize_report(
    text: str,
    secrets: Secrets,
) -> tuple[str, int]:
    """(report safe to publish, redactions): no comments, no secrets, within MAX_REPORT_CHARS."""
    text, n = redact(neutralize_comments(text or ""), secrets)
    if len(text) > MAX_REPORT_CHARS:
        text = text[:MAX_REPORT_CHARS] + "\n\n_[report truncated]_\n"
    return text.strip() + "\n", n
