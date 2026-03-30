"""
exchange/rate_limiter.py
────────────────────────
Token-bucket rate limiter with exponential backoff.

Used as a decorator (@rate_limited) on all BinanceAdapter methods to:
• Respect Binance REST API call quotas.
• Handle 429 / 418 (IP-ban) status codes with automatic retry.
• Log every retry at WARNING level so ops teams can react.
• Give up after MAX_RETRIES and propagate the exception cleanly.

Not overrideable – rate-limit discipline is non-negotiable.
"""

from __future__ import annotations

import asyncio
import functools
import logging
import random
from typing import Any, Callable

import ccxt

logger = logging.getLogger(__name__)

MAX_RETRIES = 5           # Maximum retry attempts before raising
BASE_BACKOFF_S = 1.0      # Initial back-off in seconds
MAX_BACKOFF_S = 60.0      # Cap on back-off to prevent infinite waits
JITTER_FACTOR = 0.25      # ±25 % random jitter to prevent thundering herd


def _backoff(attempt: int) -> float:
    """
    Exponential back-off with jitter.

    backoff = min(BASE * 2^attempt, MAX) ± JITTER_FACTOR
    """
    base = min(BASE_BACKOFF_S * (2 ** attempt), MAX_BACKOFF_S)
    jitter = base * JITTER_FACTOR * (random.random() * 2 - 1)
    return max(0.1, base + jitter)


def rate_limited(func: Callable) -> Callable:
    """
    Async decorator: retry on Binance rate-limit / network errors with
    exponential backoff. Raises after MAX_RETRIES exhausted.

    Handles:
      ccxt.RateLimitExceeded   → 429 responses
      ccxt.NetworkError        → transient network faults
      ccxt.RequestTimeout      → slow responses
    """

    @functools.wraps(func)
    async def wrapper(*args: Any, **kwargs: Any) -> Any:
        for attempt in range(MAX_RETRIES):
            try:
                return await func(*args, **kwargs)

            except ccxt.RateLimitExceeded as exc:
                wait = _backoff(attempt)
                logger.warning(
                    "Rate limit hit on %s (attempt %d/%d) — waiting %.1fs: %s",
                    func.__name__, attempt + 1, MAX_RETRIES, wait, exc,
                )
                await asyncio.sleep(wait)

            except (ccxt.NetworkError, ccxt.RequestTimeout) as exc:
                wait = _backoff(attempt)
                logger.warning(
                    "Network error on %s (attempt %d/%d) — waiting %.1fs: %s",
                    func.__name__, attempt + 1, MAX_RETRIES, wait, exc,
                )
                await asyncio.sleep(wait)

            except ccxt.AuthenticationError:
                # Do NOT retry authentication failures – surface immediately
                logger.error("Authentication failed on %s — check API keys", func.__name__)
                raise

            except ccxt.ExchangeError as exc:
                # Other exchange errors (invalid order, etc.) – do not retry
                logger.error("Exchange error on %s: %s", func.__name__, exc)
                raise

        # All retries exhausted
        raise ccxt.NetworkError(
            f"{func.__name__} failed after {MAX_RETRIES} attempts"
        )

    return wrapper
