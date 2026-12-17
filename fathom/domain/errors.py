"""Failures the user can act on. The message is shown as it is."""

from typing import (
    Optional,
    Self,
)

from pydantic import ValidationError


class HeatmapError(Exception):
    @classmethod
    def from_validation(
        cls,
        error: ValidationError,
        subject: Optional[str] = None,
    ) -> Self:
        """This error, telling what a pydantic ValidationError found: one `where: what` per problem."""
        problems = []
        for e in error.errors():
            where = "".join(
                "[%d]" % p if isinstance(p, int) else ("." if i else "") + str(p) for i, p in enumerate(e["loc"])
            )
            what = "unknown key" if e["type"] == "extra_forbidden" else e["msg"]
            for prefix in ("Value error, ", "Assertion failed, "):
                what = what[len(prefix) :] if what.startswith(prefix) else what
            problems.append("%s: %s" % (where, what) if where else what)
        text = "; ".join(problems)
        return cls("%s: %s" % (subject, text) if subject else text)


class NoSourceFiles(HeatmapError):
    pass


class InvalidPolicy(HeatmapError):
    pass


class MissingCoverageReport(HeatmapError):
    """The coverage report a run was told to read is not a file of the working tree."""


class RunFailed(HeatmapError):
    """A CI run that must fail: a bad input, or a checkout it can't run on."""
