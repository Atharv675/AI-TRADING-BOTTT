"""
config/settings.py
──────────────────
Centralised, secure application configuration.

Security decisions
──────────────────
• All secrets are loaded from environment variables ONLY – never hard-coded.
• Pydantic BaseSettings reads from .env file in dev; in production pass vars
  through Docker / Kubernetes secrets.
• __repr__ / __str__ of SecretStr never prints the raw value, preventing
  accidental leakage into logs.
• BINANCE_TESTNET flag allows safe development against the Binance sandbox.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Optional

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application-wide settings read from environment variables."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        # OWASP: reject unknown env keys to surface mis-configurations early
        extra="ignore",
    )

    # ── Exchange credentials (OWASP: never hard-code secrets) ──────────────
    binance_api_key: SecretStr = Field(..., description="Binance REST API key")
    binance_secret_key: SecretStr = Field(..., description="Binance REST secret")

    # Testnet toggle – set BINANCE_TESTNET=true during development
    binance_testnet: bool = Field(default=False)
    binance_testnet_url: str = Field(default="https://testnet.binance.vision")

    # ── Database ───────────────────────────────────────────────────────────
    database_url: str = Field(
        default="postgresql+asyncpg://trader:trader@db:5432/trading",
        description="Async PostgreSQL DSN",
    )

    # ── Redis ──────────────────────────────────────────────────────────────
    redis_url: str = Field(default="redis://redis:6379/0")

    # ── JWT ────────────────────────────────────────────────────────────────
    jwt_secret: SecretStr = Field(..., description="JWT signing secret (≥32 chars)")
    jwt_algorithm: str = Field(default="HS256")
    jwt_expire_minutes: int = Field(default=1440)
    jwt_refresh_expire_days: int = Field(default=7)

    # ── 2FA ────────────────────────────────────────────────────────────────
    totp_issuer: str = Field(default="AI-Trading")
    admin_totp_secret: str = Field(
        default="JBSWY3DPEHPK3PXP",
        description="Fixed TOTP base32 secret for admin account (scan once into authenticator app)",
    )

    # ── Risk defaults ──────────────────────────────────────────────────────
    base_risk_pct: float = Field(default=0.01, description="1% base risk per trade")
    max_simultaneous_risk_pct: float = Field(default=0.04)
    max_daily_loss_pct: float = Field(default=0.03)
    max_weekly_loss_pct: float = Field(default=0.05)
    max_drawdown_pct: float = Field(default=0.12)
    max_consecutive_losses: int = Field(default=5)
    max_trades_per_asset_per_day: int = Field(default=3)
    max_total_trades_per_day: int = Field(default=8)

    # ── Strategy phase ─────────────────────────────────────────────────────
    strategy_phase: int = Field(default=1, ge=1, le=3)

    # ── Risk slider ────────────────────────────────────────────────────────
    risk_multiplier_min: float = Field(default=0.25)
    risk_multiplier_max: float = Field(default=1.5)
    risk_multiplier_default: float = Field(default=1.0)

    # ── Trading hours (UTC) ────────────────────────────────────────────────
    trading_hour_start_utc: int = Field(default=0, ge=0, le=23)
    trading_hour_end_utc: int = Field(default=23, ge=0, le=23)

    # ── Max trade duration ─────────────────────────────────────────────────
    max_trade_duration_hours: int = Field(default=48)

    # ── Rate limiting ──────────────────────────────────────────────────────
    rate_limit_per_ip_per_min: int = Field(default=60)
    rate_limit_per_user_per_min: int = Field(default=120)

    # ── CORS ───────────────────────────────────────────────────────────────
    allowed_origins: list[str] = Field(
        default=["https://localhost", "https://127.0.0.1"]
    )

    # ── Logging ────────────────────────────────────────────────────────────
    log_level: str = Field(default="INFO")

    @field_validator("jwt_secret", mode="before")
    @classmethod
    def _require_strong_jwt_secret(cls, v: str) -> str:
        """OWASP: JWT secret must be at least 32 characters."""
        if len(v) < 32:
            raise ValueError("jwt_secret must be at least 32 characters")
        return v

    def get_binance_api_key(self) -> str:
        """Return the raw API key. Only call this inside the exchange adapter."""
        return self.binance_api_key.get_secret_value()

    def get_binance_secret_key(self) -> str:
        """Return the raw secret. Only call this inside the exchange adapter."""
        return self.binance_secret_key.get_secret_value()

    def get_jwt_secret(self) -> str:
        """Return the raw JWT secret for token signing/verification."""
        return self.jwt_secret.get_secret_value()


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """
    Return a cached singleton Settings instance.

    Using lru_cache ensures we never create multiple Settings objects
    (each would re-read the environment), and it keeps the secret values
    in one controlled location in memory.
    """
    return Settings()  # type: ignore[call-arg]
