"""Wording for evidence and notes: a count with its noun in the right number."""

from typing import Optional


def plural(
    count: int,
    noun: str,
    nouns: Optional[str] = None,
) -> str:
    """`count` and `noun`, or its plural (`nouns`, else `noun` + "s") for any count but one: "1 module", "2 modules"."""
    return f"{count} {noun if count == 1 else nouns or noun + 's'}"


def dependents(
    count: int,
) -> str:
    """How many modules depend on one, with the verb that agrees: "1 module depends", "2 modules depend"."""
    return f"{plural(count, 'module')} {'depends' if count == 1 else 'depend'}"
