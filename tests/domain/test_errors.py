"""The domain's errors (domain/errors.py): what a failed validation reads like."""

import pytest
from pydantic import ValidationError

from fathom.domain.errors import HeatmapError
from fathom.domain.rating import Scores


class TestFromValidation:
    """An error made from a pydantic ValidationError: the subject, then `where: what` for each problem."""

    @pytest.mark.parametrize("scores", [{"biz": 101}], indirect=True, ids=["a score above 100"])
    def test_validation_errors_read_as_where_and_what(
        self,
        scores,
    ):
        with pytest.raises(ValidationError) as raised:
            Scores.model_validate(scores)
        message = str(HeatmapError.from_validation(raised.value, "data.json"))
        assert message.startswith("data.json: biz: Input should be less than or equal to 100"), message
