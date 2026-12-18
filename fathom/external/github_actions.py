"""GitHub Actions, the runner of a CI run: the step's outputs and the job summary."""

from typing import Optional

from fathom.domain.run import StepOutputs
from fathom.use_cases.interfaces import (
    FileSystem,
    Runner,
)


class GitHubActionsGateway(Runner):
    def __init__(
        self,
        fs: FileSystem,
        outputs_file: str,
        summary_file: Optional[str] = None,
    ) -> None:
        self.fs = fs
        self.outputs_file = outputs_file
        self.summary_file = summary_file

    def set_outputs(
        self,
        outputs: StepOutputs,
    ) -> None:
        # StepOutputs keeps each value to one line, so no value can start an output of its own.
        self.fs.append_text(
            self.outputs_file, "".join("%s=%s\n" % (name, value) for name, value in outputs.root.items())
        )

    def add_summary(
        self,
        title: str,
        report: str,
    ) -> None:
        if self.summary_file is not None:
            self.fs.append_text(self.summary_file, "## fathom · %s\n\n%s" % (title, report))
