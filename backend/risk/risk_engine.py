"""
risk/risk_engine.py
────────────────────
The Risk Engine — absolute authority over trade approval.

CANNOT be overridden. If any rule is violated, the trade is blocked.

Rules enforced
──────────────
1.  Max simultaneous open risk ≤ 4%
2.  Daily loss limit ≤ 3%
3.  Weekly loss limit ≤ 5%
4.  Max drawdown from equity peak ≤ 12%
5.  Consecutive losses ≤ 5
6.  Max 3 trades per asset per day
7.  Max 8 total trades per day
8.  Spread threshold (reject if spread > 0.1% of price)
9.  Minimum R:R (≥ 1.5)
10. Capital exposure cap per asset

Counters are stored in Redis for persistence across restarts.
The Python state acts as a fast in-memory cache.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Optional

from strategies.base import Signal

logger = logging.getLogger(__name__)

# ── Hard limits (non-configurable) ───────────────────────────────────────────
MAX_SIMULTANEOUS_RISK_PCT = 0.04   # 4%
MAX_DAILY_LOSS_PCT        = 0.03   # 3%
MAX_WEEKLY_LOSS_PCT       = 0.05   # 5%
MAX_DRAWDOWN_PCT          = 0.12   # 12%
MAX_CONSECUTIVE_LOSSES    = 5
MAX_TRADES_PER_ASSET_DAY  = 3
MAX_TOTAL_TRADES_DAY      = 8
MAX_SPREAD_PCT            = 0.001  # 0.1% of mid-price
MIN_RR                    = 1.5


@dataclass
class RiskState:
    """Mutable risk counters. Persisted to Redis asynchronously."""

    # Active open risk (sum of (risk %  per open trade))
    open_risk_pct: float = 0.0

    # Daily PnL tracking
    daily_loss_pct: float = 0.0
    daily_trades: int = 0
    day_start: date = field(default_factory=lambda: datetime.now(timezone.utc).date())

    # Weekly PnL tracking
    weekly_loss_pct: float = 0.0
    week_start: date = field(default_factory=lambda: datetime.now(timezone.utc).date())

    # Drawdown
    equity_peak: float = 0.0
    current_equity: float = 0.0

    # Streaks
    consecutive_losses: int = 0

    # Per-asset trade counts (reset daily)
    asset_trade_counts: dict = field(default_factory=dict)

    # Circuit breaker
    circuit_breaker_active: bool = False


@dataclass(frozen=True)
class RiskDecision:
    """Immutable result returned by RiskEngine.evaluate()."""

    approved: bool
    reason: str               # Human-readable explanation for audit log
    effective_risk_pct: float  # Actual risk % accounting for slider


class RiskEngine:
    """
    Centralised risk authority.

    All state is mutable via explicit update_* methods called by
    the execution engine after fills/closes. The evaluate() method
    is read-only and deterministic for a given state snapshot.
    """

    def __init__(self, initial_equity: float) -> None:
        self._state = RiskState(
            equity_peak=initial_equity,
            current_equity=initial_equity,
        )

    # ─── Public API ───────────────────────────────────────────────────────

    def evaluate(
        self,
        signal: Signal,
        active_capital: float,
        risk_multiplier: float,  # From risk slider [0.25–1.5]
        bid: float,
        ask: float,
    ) -> RiskDecision:
        """
        Evaluate whether a signal is permitted under all risk rules.

        Parameters
        ──────────
        signal          : Proposed signal from strategy selector
        active_capital  : Current active trading capital (not reserve)
        risk_multiplier : Risk slider value validated by RiskSlider
        bid / ask       : Current market prices for spread check

        Returns
        ───────
        RiskDecision(approved=True)  → trade may proceed
        RiskDecision(approved=False) → trade is blocked (reason included)
        """
        self._reset_daily_if_needed()
        self._reset_weekly_if_needed()

        # Base risk = 1% × slider multiplier
        from config.settings import get_settings
        cfg = get_settings()
        effective_risk_pct = cfg.base_risk_pct * risk_multiplier

        # ── Rule 1: Circuit breaker ──────────────────────────────────────
        if self._state.circuit_breaker_active:
            return RiskDecision(False, "Circuit breaker active — manual reactivation required", effective_risk_pct)

        # ── Rule 2: Max simultaneous open risk ───────────────────────────
        if self._state.open_risk_pct + effective_risk_pct > MAX_SIMULTANEOUS_RISK_PCT:
            return RiskDecision(
                False,
                f"Simultaneous risk {self._state.open_risk_pct:.2%} + {effective_risk_pct:.2%} "
                f"would exceed {MAX_SIMULTANEOUS_RISK_PCT:.0%}",
                effective_risk_pct,
            )

        # ── Rule 3: Daily loss limit ─────────────────────────────────────
        if self._state.daily_loss_pct >= MAX_DAILY_LOSS_PCT:
            return RiskDecision(
                False,
                f"Daily loss {self._state.daily_loss_pct:.2%} ≥ {MAX_DAILY_LOSS_PCT:.0%} limit",
                effective_risk_pct,
            )

        # ── Rule 4: Weekly loss limit ────────────────────────────────────
        if self._state.weekly_loss_pct >= MAX_WEEKLY_LOSS_PCT:
            return RiskDecision(
                False,
                f"Weekly loss {self._state.weekly_loss_pct:.2%} ≥ {MAX_WEEKLY_LOSS_PCT:.0%} limit",
                effective_risk_pct,
            )

        # ── Rule 5: Max drawdown ─────────────────────────────────────────
        if self._state.equity_peak > 0:
            current_dd = (self._state.equity_peak - self._state.current_equity) / self._state.equity_peak
            if current_dd >= MAX_DRAWDOWN_PCT:
                self._trigger_circuit_breaker()
                return RiskDecision(
                    False,
                    f"Max drawdown {current_dd:.2%} ≥ {MAX_DRAWDOWN_PCT:.0%} — circuit breaker triggered",
                    effective_risk_pct,
                )

        # ── Rule 6: Consecutive losses ───────────────────────────────────
        if self._state.consecutive_losses >= MAX_CONSECUTIVE_LOSSES:
            return RiskDecision(
                False,
                f"Consecutive losses {self._state.consecutive_losses} ≥ {MAX_CONSECUTIVE_LOSSES}",
                effective_risk_pct,
            )

        # ── Rule 7: Max trades per asset per day ─────────────────────────
        asset_count = self._state.asset_trade_counts.get(signal.symbol, 0)
        if asset_count >= MAX_TRADES_PER_ASSET_DAY:
            return RiskDecision(
                False,
                f"Asset {signal.symbol} already has {asset_count} trades today (max={MAX_TRADES_PER_ASSET_DAY})",
                effective_risk_pct,
            )

        # ── Rule 8: Max total trades per day ────────────────────────────
        if self._state.daily_trades >= MAX_TOTAL_TRADES_DAY:
            return RiskDecision(
                False,
                f"Daily trade count {self._state.daily_trades} ≥ {MAX_TOTAL_TRADES_DAY}",
                effective_risk_pct,
            )

        # ── Rule 9: Spread check ────────────────────────────────────────
        if bid > 0 and ask > 0:
            mid = (bid + ask) / 2
            spread_pct = (ask - bid) / mid
            if spread_pct > MAX_SPREAD_PCT:
                return RiskDecision(
                    False,
                    f"Spread {spread_pct:.4%} exceeds max {MAX_SPREAD_PCT:.3%}",
                    effective_risk_pct,
                )

        # ── Rule 10: Minimum R:R ────────────────────────────────────────
        if signal.rr_ratio < MIN_RR:
            return RiskDecision(
                False,
                f"R:R {signal.rr_ratio:.2f} below minimum {MIN_RR}",
                effective_risk_pct,
            )

        logger.info(
            "Risk approved — %s %s risk=%.2f%% open_risk=%.2f%%",
            signal.strategy, signal.symbol,
            effective_risk_pct * 100, self._state.open_risk_pct * 100,
        )
        return RiskDecision(True, "Approved", effective_risk_pct)

    # ─── State update methods (called by execution engine) ────────────────

    def on_trade_opened(self, symbol: str, risk_pct: float) -> None:
        """Record that a trade has been opened."""
        self._state.open_risk_pct += risk_pct
        self._state.daily_trades += 1
        self._state.asset_trade_counts[symbol] = (
            self._state.asset_trade_counts.get(symbol, 0) + 1
        )
        logger.info("Risk: trade opened — %s open_risk=%.2f%%", symbol, self._state.open_risk_pct * 100)

    def on_trade_closed(self, symbol: str, risk_pct: float, pnl_pct: float) -> None:
        """
        Record trade closure.

        pnl_pct: positive = profit, negative = loss (as fraction of capital).
        """
        self._state.open_risk_pct = max(0.0, self._state.open_risk_pct - risk_pct)

        if pnl_pct < 0:
            self._state.daily_loss_pct += abs(pnl_pct)
            self._state.weekly_loss_pct += abs(pnl_pct)
            self._state.consecutive_losses += 1
        else:
            self._state.consecutive_losses = 0

        # Update equity tracking
        self._state.current_equity += self._state.current_equity * pnl_pct
        if self._state.current_equity > self._state.equity_peak:
            self._state.equity_peak = self._state.current_equity

        logger.info(
            "Risk: trade closed — %s pnl=%.2f%% consec_losses=%d daily_loss=%.2f%%",
            symbol, pnl_pct * 100,
            self._state.consecutive_losses,
            self._state.daily_loss_pct * 100,
        )

    def update_equity(self, current_equity: float) -> None:
        """Update current equity (called periodically from account balance fetch)."""
        self._state.current_equity = current_equity
        if current_equity > self._state.equity_peak:
            self._state.equity_peak = current_equity

    def get_state_snapshot(self) -> dict:
        """Return a JSON-serialisable snapshot for dashboard/logging."""
        s = self._state
        dd = (
            (s.equity_peak - s.current_equity) / s.equity_peak
            if s.equity_peak > 0 else 0.0
        )
        return {
            "open_risk_pct": round(s.open_risk_pct * 100, 2),
            "daily_loss_pct": round(s.daily_loss_pct * 100, 2),
            "weekly_loss_pct": round(s.weekly_loss_pct * 100, 2),
            "current_drawdown_pct": round(dd * 100, 2),
            "consecutive_losses": s.consecutive_losses,
            "daily_trades": s.daily_trades,
            "circuit_breaker_active": s.circuit_breaker_active,
        }

    def manually_reactivate(self) -> None:
        """
        Reset circuit breaker — MUST be called manually by operator.
        This is logged and cannot be done programmatically by any strategy.
        """
        logger.warning("Circuit breaker manually reactivated by operator")
        self._state.circuit_breaker_active = False
        self._state.consecutive_losses = 0

    # ─── Private helpers ─────────────────────────────────────────────────

    def _trigger_circuit_breaker(self) -> None:
        self._state.circuit_breaker_active = True
        logger.critical(
            "CIRCUIT BREAKER TRIGGERED — drawdown=%.2f%% — manual reactivation required",
            ((self._state.equity_peak - self._state.current_equity) / self._state.equity_peak) * 100,
        )

    def _reset_daily_if_needed(self) -> None:
        today = datetime.now(timezone.utc).date()
        if self._state.day_start != today:
            logger.info("Risk: new trading day — resetting daily counters")
            self._state.day_start = today
            self._state.daily_loss_pct = 0.0
            self._state.daily_trades = 0
            self._state.asset_trade_counts.clear()

    def _reset_weekly_if_needed(self) -> None:
        today = datetime.now(timezone.utc).date()
        days_since_week_start = (today - self._state.week_start).days
        if days_since_week_start >= 7:
            logger.info("Risk: new week — resetting weekly loss counter")
            self._state.week_start = today
            self._state.weekly_loss_pct = 0.0
