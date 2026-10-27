import pytest

from app.services.reports import validate_transition


@pytest.mark.parametrize(
    "old,new", [("new", "confirmed"), ("confirmed", "in_progress"), ("in_progress", "fixed")]
)
def test_valid(old, new):
    validate_transition(old, new)


@pytest.mark.parametrize(
    "old,new", [("new", "fixed"), ("fixed", "new"), ("new", "new"), ("confirmed", "new")]
)
def test_invalid(old, new):
    with pytest.raises(ValueError):
        validate_transition(old, new)
