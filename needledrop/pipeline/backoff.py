"""Retry helper with exponential backoff and jitter."""

from __future__ import annotations

import random
import time
from typing import Callable, TypeVar

from needledrop.providers.base import ProviderRateLimitError

T = TypeVar("T")

DEFAULT_RETRY_EXCEPTIONS: tuple[type[BaseException], ...] = (
    OSError,
    ConnectionError,
    TimeoutError,
    ProviderRateLimitError,
)


def retry_with_backoff(
    fn: Callable[[], T],
    *,
    max_attempts: int = 3,
    base_delay: float = 0.5,
    max_delay: float = 10.0,
    jitter: float = 0.2,
    retry_exceptions: tuple[type[BaseException], ...] = DEFAULT_RETRY_EXCEPTIONS,
    sleep_fn: Callable[[float], None] = time.sleep,
    rand_fn: Callable[[], float] = random.random,
) -> tuple[T, int]:
    """Invoke ``fn`` with exponential backoff on transient failures.

    Returns ``(result, attempts)`` on success, or re-raises the final error.
    """
    attempts = 0
    total_attempts = max(1, max_attempts)
    while True:
        attempts += 1
        try:
            return fn(), attempts
        except retry_exceptions:
            if attempts >= total_attempts:
                raise
            delay = min(max_delay, base_delay * (2 ** (attempts - 1)))
            if jitter > 0:
                delay *= 1.0 + (rand_fn() * jitter)
            if delay > 0:
                sleep_fn(delay)
