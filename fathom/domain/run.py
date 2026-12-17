"""A CI run of the atlas: its folders, the task it gives the agent and what running the agent gave, the step outputs,
and the secrets cleaned from everything that leaves the runner."""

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
    """What text that leaves the CI runner is cleaned of: secret values, and the patterns of well-known credentials. A
    pattern with a group stands for the group alone (an authorization header's credential, not the header)."""

    model_config = ConfigDict(
        frozen=True,
    )

    values: tuple[str, ...] = ()
    patterns: tuple[re.Pattern[str], ...] = ()


class RunFolders(BaseModel):
    """The folders of a CI run, as real absolute paths: the workspace (the checkout the run rates), the output folder,
    and in it the context the agent reads (precomputed, read-only to it) and the agent's own folder, the only one it
    may write."""

    model_config = ConfigDict(
        frozen=True,
    )

    workspace: str
    out: str
    context: str
    agent: str


class AgentTask(BaseModel):
    """What a CI run asks of its agent: what to do (`goal`, a sentence), the context to read (`inputs`, paths in the
    context folder, with a note in parentheses where needed) and the files to write (`outputs`, paths in the agent's
    folder). How the task is put to the agent is the agent's business."""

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
