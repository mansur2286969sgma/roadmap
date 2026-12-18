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
    """Sliding one-hour window per client IP, kept in memory of a single process."""

    def __init__(self) -> None:
        self._hits: dict[tuple[str, str], deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def check(self, bucket: str, client: str, limit: int, now: float | None = None) -> None:
        if limit <= 0:
            return
        moment = time.monotonic() if now is None else now
        with self._lock:
            hits = self._hits[(bucket, client)]
            while hits and hits[0] <= moment - WINDOW_SECONDS:
                hits.popleft()
            if len(hits) >= limit:
                retry = int(hits[0] + WINDOW_SECONDS - moment) + 1
                raise HTTPException(
                    429,
                    f"Слишком много запросов. Попробуйте снова через {max(1, retry // 60)} мин.",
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
