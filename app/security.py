"""Protection for a public demo: admin token for mutations and per-IP rate limits."""

import secrets
import threading
import time
from collections import defaultdict, deque
from collections.abc import Callable
from typing import Annotated

from fastapi import Header, HTTPException, Request

from app.config import settings

WINDOW_SECONDS = 3600
DAY_SECONDS = 24 * 3600
EVERYONE = "*"
MAX_TRACKED = 5000


def require_admin(x_admin_token: Annotated[str | None, Header()] = None) -> None:
    """Allow the request when no token is configured or the header matches it."""
    expected = settings.admin_token
    if not expected:
        return
    if not x_admin_token or not secrets.compare_digest(x_admin_token, expected):
        raise HTTPException(401, "Это действие в демо-версии доступно только администратору")


def is_admin(token: str | None) -> bool:
    """True when the request may see admin-only data (always true without a token set)."""
    expected = settings.admin_token
    return not expected or bool(token and secrets.compare_digest(token, expected))


class RateLimiter:
    """Sliding window per client IP, kept in memory of a single process."""

    def __init__(self) -> None:
        self._hits: dict[tuple[str, str], deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def check(
        self,
        bucket: str,
        client: str,
        limit: int,
        now: float | None = None,
        window: int = WINDOW_SECONDS,
        message: str = "Слишком много запросов. Попробуйте снова через {minutes} мин.",
    ) -> None:
        if limit <= 0:
            return
        moment = time.monotonic() if now is None else now
        with self._lock:
            if len(self._hits) > MAX_TRACKED:  # visitors who left long ago
                gone = moment - DAY_SECONDS
                for key in [k for k, h in self._hits.items() if not h or h[-1] <= gone]:
                    del self._hits[key]
            hits = self._hits[(bucket, client)]
            while hits and hits[0] <= moment - window:
                hits.popleft()
            if len(hits) >= limit:
                retry = int(hits[0] + window - moment) + 1
                raise HTTPException(
                    429,
                    message.format(minutes=max(1, retry // 60)),
                    headers={"Retry-After": str(retry)},
                )
            hits.append(moment)

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


limiter = RateLimiter()


def rate_limit(bucket: str, limit: Callable[[], int]):
    """FastAPI dependency; ``limit`` is read at request time so settings can change."""

    def dependency(request: Request) -> None:
        client = request.client.host if request.client else "unknown"
        limiter.check(bucket, client, limit())

    return dependency


def ai_day_limit() -> None:
    """One budget of AI requests for the whole site: the keys and their quota are shared."""
    limiter.check(
        "ai",
        EVERYONE,
        settings.ai_limit_per_day,
        window=DAY_SECONDS,
        message="На сегодня лимит распознаваний на сайте исчерпан",
    )
