from datetime import timedelta

import pytest

from forecast_anything.contracts import DomainError
from forecast_anything.providers.base import frequency_step


@pytest.mark.parametrize(
    "frequency,step",
    [
        ("1w", timedelta(days=7)),
        ("1mo", timedelta(days=30)),
        ("10min", timedelta(minutes=10)),
    ],
)
def test_fixed_grid_frequency_steps_cover_phase1c_calendars(frequency, step):
    assert frequency_step(frequency) == step


def test_unknown_frequency_remains_a_structured_error():
    with pytest.raises(DomainError) as error:
        frequency_step("1q")
    assert error.value.code == "unsupported_frequency"
