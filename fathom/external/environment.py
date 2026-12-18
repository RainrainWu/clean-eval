"""The process environment (its variables, secrets and home folder) and the clock."""

import base64
import datetime as dt
import os
import re

from fathom.domain.run import Secrets
from fathom.use_cases.interfaces import (
    Clock,
    Environment,
)

SECRET_NAME = re.compile(r"TOKEN|SECRET|PASSWORD|PASSWD|API_KEY|PRIVATE_KEY|CREDENTIAL", re.I)
TOKEN_PATTERNS = tuple(
    re.compile(p)
    for p in (
        r"gh[pousr]_[A-Za-z0-9]{30,}",
        r"github_pat_[A-Za-z0-9_]{40,}",
        r"sk-ant-[A-Za-z0-9_\-]{20,}",
        r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b",
        r"xox[abpr]-[A-Za-z0-9-]{10,}",
        r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----",
    )
)
AUTH_HEADER = re.compile(r"(?i)authorization:\s*(?:basic|bearer|token)\s+([A-Za-z0-9+/=._\-]{8,})")


def secret_values(
    variables: dict[str, str],
) -> tuple[str, ...]:
    """The values to redact: every secret-looking variable's value and its base64 forms, longest first."""
    # Base64 of "x-access-token:<token>" is how actions/checkout persists its token in .git/config.
    values = {v for k, v in variables.items() if SECRET_NAME.search(k) and v and len(v) >= 8}
    encoded = {base64.b64encode(raw.encode()).decode() for v in values for raw in (v, "x-access-token:" + v)}
    return tuple(sorted(values | encoded, key=len, reverse=True))


class EnvironmentGateway(Environment):
    def variables(
        self,
    ) -> dict[str, str]:
        """A copy of every variable, as {name: value}."""
        return dict(os.environ)

    def secrets(
        self,
    ) -> Secrets:
        return Secrets(
            values=secret_values(dict(os.environ)),
            patterns=(*TOKEN_PATTERNS, AUTH_HEADER),
        )

    def paths(
        self,
        name: str,
    ) -> list[str]:
        """The paths an os.pathsep-separated variable lists (empty entries left out)."""
        return [p for p in os.environ.get(name, "").split(os.pathsep) if p.strip()]

    def home(
        self,
    ) -> str:
        return os.path.expanduser("~")


class ClockGateway(Clock):
    def today(
        self,
    ) -> str:
        """Today, as YYYY-MM-DD."""
        return dt.date.today().isoformat()
