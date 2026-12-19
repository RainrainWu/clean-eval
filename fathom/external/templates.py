"""The template files fathom fills, read from the folder beside this module and filled with `string.Template`."""

from functools import cache
from pathlib import Path
from string import Template as TextTemplate
from typing import Union

from fathom.domain.view import View
from fathom.use_cases.interfaces import Renderer

TEMPLATES = Path(
    __file__,
).parent.joinpath("templates")


@cache
def load(
    path: Path,
) -> TextTemplate:
    return TextTemplate(
        path.read_text(encoding="utf-8"),
    )


def fill(
    folder: Path,
    view: View,
) -> str:
    """The text of `view`: its template file in `folder`, every field filled, nested views first."""
    template = load(folder / view.template)
    expected = set(template.get_identifiers())
    if expected != view.fields.keys():
        raise ValueError(
            f"{view.template} takes {sorted(expected)}, not {sorted(view.fields)}",
        )
    return template.substitute({name: text(folder, value) for name, value in view.fields.items()})


def text(
    folder: Path,
    value: Union[str, View, list[View]],
) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, View):
        return fill(folder, value)
    return "".join(fill(folder, item) for item in value)


class TemplateGateway(Renderer):
    def __init__(
        self,
        folder: Path = TEMPLATES,
    ) -> None:
        self.folder = folder

    def render(
        self,
        view: View,
    ) -> str:
        return fill(self.folder, view)
