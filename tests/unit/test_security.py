import pytest
from fastapi import HTTPException

from app.config import settings
from app.security import WINDOW_SECONDS, RateLimiter, ai_day_limit, limiter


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


def test_ai_budget_is_shared_by_everyone_and_lasts_a_day(monkeypatch):
    monkeypatch.setattr(settings, "ai_limit_per_day", 2)
    clock = [0.0]
    monkeypatch.setattr("app.security.time.monotonic", lambda: clock[0])
    limiter.reset()
    ai_day_limit()
    ai_day_limit()
    clock[0] = 23 * 3600
    with pytest.raises(HTTPException) as error:
        ai_day_limit()
    assert error.value.status_code == 429 and "сегодня" in error.value.detail
    clock[0] = 24 * 3600 + 1
    ai_day_limit()
    limiter.reset()
