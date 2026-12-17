import pytest
from fastapi import HTTPException

from app.security import WINDOW_SECONDS, RateLimiter


def test_limiter_window_slides_and_is_per_client():
    limiter = RateLimiter()
    limiter.check("detect", "1.1.1.1", 2, now=0)
    limiter.check("detect", "1.1.1.1", 2, now=10)
    limiter.check("detect", "2.2.2.2", 2, now=10)
    with pytest.raises(HTTPException) as error:
        limiter.check("detect", "1.1.1.1", 2, now=20)
    assert error.value.status_code == 429
    limiter.check("detect", "1.1.1.1", 2, now=WINDOW_SECONDS + 1)


def test_zero_limit_disables_checks():
    limiter = RateLimiter()
    for i in range(100):
        limiter.check("reports", "ip", 0, now=i)
