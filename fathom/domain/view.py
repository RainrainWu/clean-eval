"""A view: a template to fill and its fields, each a text, a nested view or a list of views."""

from enum import StrEnum
from typing import Union

from pydantic import (
    BaseModel,
    ConfigDict,
)


class Template(StrEnum):
    """The templates fathom fills, by their file name."""

    HEATMAP = "heatmap.svg"
    TILE = "tile.svg"
    TILE_CAPTION = "tile-caption.svg"
    README_BLOCK = "readme-block.md"
    RISKIEST = "riskiest.md"
    REPORT = "report.md"
    EMPTY_REPORT = "empty-report.md"
    CARD = "card.md"
    UNTESTED_FUNCTIONS = "untested-functions.md"
    ATLAS_INDEX = "atlas-index.md"
    AGENTS_SECTION = "agents-section.md"


class View(BaseModel):
    """A template and the values of its fields; a list of views renders as their texts put together."""

    model_config = ConfigDict(
        frozen=True,
    )

    template: Template
    fields: dict[str, Union[str, "View", list["View"]]]
