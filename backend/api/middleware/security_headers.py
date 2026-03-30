"""
api/middleware/security_headers.py
────────────────────────────────────
OWASP-compliant HTTP security header middleware.

Headers applied
────────────────
• Strict-Transport-Security  : Force HTTPS, 1 year, include subdomains
• X-Frame-Options            : Deny clickjacking
• X-Content-Type-Options     : Prevent MIME sniffing
• Content-Security-Policy    : Restrict resource loading to self
• Referrer-Policy            : Minimal referrer leakage
• Permissions-Policy         : Disable dangerous browser features
• X-XSS-Protection           : Legacy XSS filter (browsers)
• Cache-Control              : Prevent caching of API responses
"""

from __future__ import annotations

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

_SECURITY_HEADERS = {
    "Strict-Transport-Security": "max-age=31536000; includeSubDomains; preload",
    "X-Frame-Options": "DENY",
    "X-Content-Type-Options": "nosniff",
    "Content-Security-Policy": (
        "default-src 'self'; "
        "script-src 'self'; "
        "style-src 'self' 'unsafe-inline'; "   # Required for some UI frameworks
        "img-src 'self' data:; "
        "connect-src 'self' wss:; "             # Allow WebSocket connections
        "font-src 'self'; "
        "frame-ancestors 'none';"
    ),
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
    "X-XSS-Protection": "1; mode=block",
    "Cache-Control": "no-store, no-cache, must-revalidate",
    "Pragma": "no-cache",
}


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """Inject OWASP security headers into every API response."""

    async def dispatch(self, request: Request, call_next) -> Response:
        response = await call_next(request)
        for header, value in _SECURITY_HEADERS.items():
            response.headers[header] = value
        # Remove server fingerprinting headers
        if "server" in response.headers:
            del response.headers["server"]
        if "x-powered-by" in response.headers:
            del response.headers["x-powered-by"]
        return response
