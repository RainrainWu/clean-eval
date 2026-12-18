"""A CI run: its folders, the agent's task and run, the step outputs, and the secrets cleaned from what leaves it."""

import re
from typing import Annotated

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    RootModel,
)

OutputName = Annotated[
    str,
    Field(
        pattern=r"^[a-z][a-z0-9-]*$",
    ),
]
OutputValue = Annotated[
    str,
    Field(
        pattern=r"^[^\r\n]*$",
    ),
]  # one `name=value` line: a line break would start another


class StepOutputs(RootModel[dict[OutputName, OutputValue]]):
    """A CI step's outputs, one line each: enums and numbers fathom built, never agent text."""


class Secrets(BaseModel):
    """Secret values and credential patterns to clean from text that leaves the runner; a group stands for its match."""

    model_config = ConfigDict(
        frozen=True,
    )

    values: tuple[str, ...] = ()
    patterns: tuple[re.Pattern[str], ...] = ()


class RunFolders(BaseModel):
    """A CI run's real absolute folders: the rated checkout, the output, the agent's read-only context and its own."""

    model_config = ConfigDict(
        frozen=True,
    )

    workspace: str
    out: str
    context: str
    agent: str


class AgentTask(BaseModel):
    """What a CI run asks of its agent: a goal, context files to read and files to write in its folder."""

    model_config = ConfigDict(
        frozen=True,
    )

    goal: str
    inputs: tuple[str, ...]
    outputs: tuple[str, ...]


class AgentRun(BaseModel):
    """What running the agent gave: its exit status, and its transcript (what it printed)."""

    status: int
    transcript: str
