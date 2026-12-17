"""A CI run's models (domain/run.py): its step outputs."""

import pytest
from pydantic import ValidationError

from fathom.domain.run import StepOutputs


class TestStepOutputs:
    """Step outputs: names and one-line texts that fathom built (enums and numbers), never agent text."""

    def test_step_outputs_are_names_and_values(
        self,
    ):
        assert StepOutputs(
            {"readme-changed": "true", "result": ""},
        ).root == {"readme-changed": "true", "result": ""}

    @pytest.mark.parametrize(
        "outputs",
        [{"readme-changed": "true\nresult=/etc/passwd"}, {"Bad Name": "x"}, {"result": 0.5}],
        ids=repr,
    )
    def test_step_outputs_are_single_lines(
        self,
        outputs,
    ):
        with pytest.raises(ValidationError):
            StepOutputs(
                outputs,
            )
