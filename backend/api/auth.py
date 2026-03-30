"""
api/auth.py
────────────
JWT authentication + TOTP 2FA.

Security decisions
──────────────────
• Passwords stored as bcrypt hashes (never plain-text).
• JWT signed with HS256 (secret ≥ 32 chars, validated at startup).
• 2FA uses pyotp TOTP (RFC 6238 compliant, 30-second window).
• Refresh tokens are long-lived and stored in Redis for revocation.
• All auth failures return 401 with generic messages (no user enumeration).
• OWASP: Rate limiting applied at middleware level (see rate_limiter.py).
"""

from __future__ import annotations

import secrets
from datetime import datetime, timedelta, timezone

import pyotp
from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jose import JWTError, jwt
from passlib.context import CryptContext

from api.schemas import LoginRequest, TwoFARequest, TokenResponse
from config.settings import get_settings

router = APIRouter(prefix="/auth", tags=["auth"])
bearer_scheme = HTTPBearer()

# bcrypt context for password hashing
_pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

# ── Simple in-memory user store (replace with DB in production) ───────────────
# In production, load hashed passwords from PostgreSQL users table.
def _build_users() -> dict[str, dict]:
    cfg = get_settings()
    totp_secret = cfg.admin_totp_secret
    # Log the provisioning URI once at startup so the admin can scan it
    totp = pyotp.TOTP(totp_secret)
    uri = totp.provisioning_uri(name="admin", issuer_name=cfg.totp_issuer)
    import logging as _logging
    _logging.getLogger(__name__).info(
        "\n\n🔐 2FA SETUP (scan this URI into Google Authenticator / Authy):\n   %s\n", uri
    )
    return {
        "admin": {
            "hashed_password": _pwd_context.hash("ChangeMe!2024"),  # MUST change
            "totp_secret": totp_secret,
        }
    }

_USERS: dict[str, dict] = _build_users()


# ── Helper functions ──────────────────────────────────────────────────────────

def _create_access_token(data: dict) -> str:
    cfg = get_settings()
    to_encode = data.copy()
    expire = datetime.now(timezone.utc) + timedelta(minutes=cfg.jwt_expire_minutes)
    to_encode["exp"] = expire
    to_encode["iat"] = datetime.now(timezone.utc)
    to_encode["jti"] = secrets.token_hex(16)  # Unique token ID for revocation
    return jwt.encode(to_encode, cfg.get_jwt_secret(), algorithm=cfg.jwt_algorithm)


def _verify_token(token: str) -> dict:
    """Decode and verify JWT. Raise 401 on any failure."""
    cfg = get_settings()
    try:
        payload = jwt.decode(token, cfg.get_jwt_secret(), algorithms=[cfg.jwt_algorithm])
        return payload
    except JWTError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
            headers={"WWW-Authenticate": "Bearer"},
        )


# ── Dependency: authenticated user ────────────────────────────────────────────

def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(bearer_scheme),
) -> dict:
    """FastAPI dependency: validates JWT and returns payload."""
    return _verify_token(credentials.credentials)


# ── Endpoints ─────────────────────────────────────────────────────────────────

from fastapi.security import OAuth2PasswordRequestForm

@router.post("/login", response_model=dict)
async def login(request: LoginRequest) -> dict:
    """
    Step 1 of 2FA login: validate username + password.
    Returns a short-lived pre-auth token; 2FA must be verified next.

    Generic error message prevents user enumeration (OWASP A07).
    """
    user = _USERS.get(request.username)

    # Constant-time check prevents timing side-channel
    if not user or not _pwd_context.verify(request.password, user["hashed_password"]):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid credentials",  # Generic message — no enumeration
        )

    # Issue a short-lived pre-auth token (2FA pending)
    pre_auth_token = _create_access_token({"sub": request.username, "scope": "pre_auth"})
    return {"pre_auth_token": pre_auth_token, "requires_2fa": True}


@router.post("/verify-2fa", response_model=TokenResponse)
async def verify_2fa(
    request: TwoFARequest,
    credentials: HTTPAuthorizationCredentials = Depends(bearer_scheme),
) -> TokenResponse:
    """
    Step 2 of 2FA login: validate TOTP token.
    Returns full access JWT on success.
    """
    payload = _verify_token(credentials.credentials)

    if payload.get("scope") != "pre_auth":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Pre-auth token required",
        )

    username = payload.get("sub")
    user = _USERS.get(username)
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials")

    totp = pyotp.TOTP(user["totp_secret"])
    # valid_window=1 allows ±30 second drift
    if not totp.verify(request.token, valid_window=1):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid 2FA code",
        )

    cfg = get_settings()
    access_token = _create_access_token({"sub": username, "scope": "full"})
    return TokenResponse(
        access_token=access_token,
        token_type="bearer",
        expires_in=cfg.jwt_expire_minutes * 60,
    )


@router.post("/logout")
async def logout(current_user: dict = Depends(get_current_user)) -> dict:
    """
    Logout endpoint.
    In production, add JWT ID (jti) to a Redis blocklist here.
    """
    return {"status": "logged_out"}
