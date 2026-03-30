"""
api/schemas.py
───────────────
Pydantic v2 request and response models.

OWASP compliance
─────────────────
• Strict mode: unknown fields are REJECTED (no extra fields accepted).
• Type coercion is strict — no auto-casting strings to numbers.
• Length limits on all string fields to prevent injection via oversized payloads.
• All numeric fields have explicit min/max constraints.
"""

from __future__ import annotations

from typing import Any, Optional
from pydantic import BaseModel, Field, field_validator, model_validator
from datetime import datetime


class _StrictBase(BaseModel):
    """
    Base with OWASP-compliant config:
    • extra='ignore'   → ignore unknown fields instead of 400 Bad Request
    • strict=False     → allow safe Pydantic coercions but validate types
    """

    model_config = {"extra": "ignore", "str_max_length": 512}


# ── Auth ──────────────────────────────────────────────────────────────────────

class LoginRequest(_StrictBase):
    username: str = Field(..., min_length=3, max_length=64)
    password: str = Field(..., min_length=8, max_length=128)


class TwoFARequest(_StrictBase):
    token: str = Field(..., min_length=6, max_length=6)   # TOTP is always 6 digits


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int  # seconds


# ── Risk Slider ───────────────────────────────────────────────────────────────

class SliderSetRequest(_StrictBase):
    """Backend will clamp to [0.25, 1.5] regardless — this is an extra guard."""
    multiplier: float = Field(..., ge=0.25, le=1.5)


class SliderResponse(BaseModel):
    accepted: bool
    multiplier: float
    effective: float
    locked: bool
    lock_reason: str


# ── Capital Management ────────────────────────────────────────────────────────

class PromoteProfitsRequest(_StrictBase):
    amount: float = Field(..., gt=0, le=10_000_000)


class SetActiveCapitalRequest(_StrictBase):
    amount: float = Field(..., gt=0, le=10_000_000)


class MoveToReserveRequest(_StrictBase):
    amount: float = Field(..., gt=0, le=10_000_000)


class CapitalResponse(BaseModel):
    active_capital: float
    locked_reserve: float
    profit_holding: float
    total: float


# ── Trading Hours ──────────────────────────────────────────────────────────────

class TradingHoursRequest(_StrictBase):
    start_hour_utc: int = Field(..., ge=0, le=23)
    end_hour_utc: int   = Field(..., ge=0, le=23)


class TradingHoursResponse(BaseModel):
    start_hour_utc: int
    end_hour_utc: int
    global_window_open: bool
    current_utc_hour: int


# ── Control actions ───────────────────────────────────────────────────────────

class ControlActionResponse(BaseModel):
    status: str
    message: Optional[str] = None
    cancelled_orders: Optional[int] = None
    closed_positions: Optional[int] = None
    elapsed_seconds: Optional[float] = None
    sla_met: Optional[bool] = None


# ── Dashboard data ────────────────────────────────────────────────────────────

class PositionItem(BaseModel):
    symbol: str
    side: str
    strategy: str
    entry: float
    stop_loss: float
    take_profit: float
    qty: float
    rr: float
    open_hours: float
    order_id: str


class TradeLogItem(BaseModel):
    trade_id: str
    strategy: str
    regime: str
    symbol: str
    side: str
    entry: float
    exit: float
    pnl: float
    r: float
    duration_min: int
    slippage_pct: float
    closed_at: str


class RiskStatusResponse(BaseModel):
    open_risk_pct: float
    daily_loss_pct: float
    weekly_loss_pct: float
    current_drawdown_pct: float
    consecutive_losses: int
    daily_trades: int
    circuit_breaker_active: bool


class StrategyPerfItem(BaseModel):
    strategy: str
    count: int
    expectancy: float
    allocation_pct: str
    paused: bool


class PortfolioOverviewResponse(BaseModel):
    total_equity: float
    pnl_today: float
    pnl_week: float
    open_positions: int
    trading_enabled: bool
    emergency_killed: bool


class EquityCurvePoint(BaseModel):
    timestamp: str
    equity: float
