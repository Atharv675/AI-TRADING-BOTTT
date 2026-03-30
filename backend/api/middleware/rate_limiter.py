"""
api/middleware/rate_limiter.py
──────────────────────────────
Redis-backed sliding-window rate limiter middleware.

OWASP compliance
─────────────────
• IP-based limiting: prevents brute-force and DDoS from single IP.
• User-based limiting: prevents authenticated users from API abuse.
• Graceful 429 response with Retry-After header.
• Does NOT reveal internal rate-limit counts in response body.
• Limits are configured in settings — not hardcoded here (except defaults).

Algorithm: sliding window log (Redis ZSET per key).
"""

from __future__ import annotations

import time
import logging
from typing import Optional

from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse

logger = logging.getLogger(__name__)

# Endpoints that are always exempt from rate limiting
_EXEMPT_PATHS = {"/health", "/metrics", "/docs", "/openapi.json", "/redoc"}


class RateLimiterMiddleware(BaseHTTPMiddleware):
    """
    Sliding-window rate limiter using Redis sorted sets.

    For each request, two windows are checked:
    1. IP-based  : limits per client IP
    2. User-based: limits per authenticated user (extracted from JWT sub)

    If either limit is exceeded → 429 Too Many Requests.
    """

    def __init__(
        self,
        app,
        redis_client,
        ip_limit_per_min: int = 60,
        user_limit_per_min: int = 120,
    ) -> None:
        super().__init__(app)
        self._redis = redis_client
        self._ip_limit = ip_limit_per_min
        self._user_limit = user_limit_per_min
        self._window_seconds = 60

    async def dispatch(self, request: Request, call_next) -> Response:
        # Skip exempt paths
        if request.url.path in _EXEMPT_PATHS:
            return await call_next(request)

        client_ip = self._get_client_ip(request)
        now = time.time()
        window_start = now - self._window_seconds

        # ── IP rate limit ─────────────────────────────────────────────────
        ip_key = f"rl:ip:{client_ip}"
        ip_exceeded, ip_retry_after = await self._check_limit(
            ip_key, now, window_start, self._ip_limit
        )
        if ip_exceeded:
            logger.warning("Rate limit exceeded for IP: %s", client_ip)
            return self._too_many_requests(ip_retry_after)

        # ── User rate limit (if JWT present) ──────────────────────────────
        user_id = self._extract_user_id(request)
        if user_id:
            user_key = f"rl:user:{user_id}"
            user_exceeded, user_retry_after = await self._check_limit(
                user_key, now, window_start, self._user_limit
            )
            if user_exceeded:
                logger.warning("Rate limit exceeded for user: %s", user_id)
                return self._too_many_requests(user_retry_after)

        return await call_next(request)

    async def _check_limit(
        self,
        key: str,
        now: float,
        window_start: float,
        limit: int,
    ) -> tuple[bool, int]:
        """
        Sliding-window check via Redis ZSET.

        Returns (exceeded, retry_after_seconds).
        """
        pipe = self._redis.pipeline()
        # Remove timestamps outside the window
        pipe.zremrangebyscore(key, 0, window_start)
        # Count remaining timestamps in the window
        pipe.zcard(key)
        # Add current request timestamp
        pipe.zadd(key, {str(now): now})
        # Set TTL so key auto-expires
        pipe.expire(key, self._window_seconds + 5)

        results = await pipe.execute()
        count = results[1]  # Count BEFORE adding current request

        if count >= limit:
            # Calculate when the oldest request will drop out of the window
            oldest = await self._redis.zrange(key, 0, 0, withscores=True)
            if oldest:
                retry_after = int(self._window_seconds - (now - oldest[0][1])) + 1
            else:
                retry_after = self._window_seconds
            return True, max(1, retry_after)

        return False, 0

    @staticmethod
    def _get_client_ip(request: Request) -> str:
        """Extract real client IP, respecting X-Forwarded-For (nginx proxy)."""
        forwarded = request.headers.get("X-Forwarded-For")
        if forwarded:
            # First address in the chain is the true client IP
            return forwarded.split(",")[0].strip()
        return request.client.host if request.client else "unknown"

    @staticmethod
    def _extract_user_id(request: Request) -> Optional[str]:
        """
        Attempt to extract user ID from Bearer token WITHOUT full validation.

        This is a best-effort decode — full validation happens in the auth
        dependency. Here we just need a stable key for rate-limit bucketing.
        """
        auth = request.headers.get("Authorization", "")
        if not auth.startswith("Bearer "):
            return None
        try:
            from jose import jwt
            from config.settings import get_settings
            cfg = get_settings()
            token = auth.split(" ", 1)[1]
            payload = jwt.decode(
                token,
                cfg.get_jwt_secret(),
                algorithms=[cfg.jwt_algorithm],
            )
            return payload.get("sub")
        except Exception:  # noqa: BLE001
            return None

    @staticmethod
    def _too_many_requests(retry_after: int) -> JSONResponse:
        """Standard OWASP 429 response."""
        return JSONResponse(
            status_code=429,
            content={"detail": "Too many requests. Please retry later."},
            headers={"Retry-After": str(retry_after)},
        )
