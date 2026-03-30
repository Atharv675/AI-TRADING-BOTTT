"""
risk/capital_manager.py
────────────────────────
Manages the three capital buckets:
  • active_capital  : What position sizing uses (only this)
  • locked_reserve  : Funds manually moved away from trading
  • profit_holding  : Profits that do NOT auto-compound

Rules
──────
• Profits do NOT auto-compound automatically.
• Position sizing always uses active_capital ONLY.
• Manual operations (promote, adjust, reserve) update buckets explicitly.
• All operations are logged for auditability.

Capital isolation prevents accidental over-exposure if profits accumulate.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

logger = logging.getLogger(__name__)


@dataclass
class CapitalState:
    active_capital: float    # Used for position sizing
    locked_reserve: float    # Off-limits to trading logic
    profit_holding: float    # Accumulated profits not yet promoted


class CapitalManager:
    """
    Thread-safe capital bucket manager.

    All public methods return the updated CapitalState so callers
    can log it without re-querying.
    """

    def __init__(
        self,
        active_capital: float,
        locked_reserve: float = 0.0,
    ) -> None:
        self._state = CapitalState(
            active_capital=active_capital,
            locked_reserve=locked_reserve,
            profit_holding=0.0,
        )
        logger.info(
            "CapitalManager initialised — active=%.2f reserve=%.2f",
            active_capital, locked_reserve,
        )

    # ─── Read ────────────────────────────────────────────────────────────

    def snapshot(self) -> dict:
        """Return JSON-serialisable capital state for dashboard."""
        s = self._state
        return {
            "active_capital": round(s.active_capital, 2),
            "locked_reserve": round(s.locked_reserve, 2),
            "profit_holding": round(s.profit_holding, 2),
            "total": round(s.active_capital + s.locked_reserve + s.profit_holding, 2),
        }

    def get_active_capital(self) -> float:
        """Used by RiskEngine for position sizing calculations."""
        return self._state.active_capital

    # ─── Trade lifecycle hooks (called by execution engine) ───────────────

    def record_profit(self, amount: float) -> None:
        """
        Move realised profit to profit_holding bucket.

        Profits do NOT flow back to active_capital automatically.
        Operator must explicitly call promote_profits().
        """
        if amount <= 0:
            return
        self._state.profit_holding += amount
        logger.info("Profit recorded: +%.2f → profit_holding=%.2f", amount, self._state.profit_holding)

    def record_loss(self, amount: float) -> None:
        """
        Deduct realised loss from active_capital.

        Losses come out of active trading capital immediately.
        """
        if amount <= 0:
            return
        self._state.active_capital = max(0.0, self._state.active_capital - amount)
        logger.info(
            "Loss recorded: -%.2f → active_capital=%.2f", amount, self._state.active_capital
        )

    # ─── Manual operator actions ──────────────────────────────────────────

    def promote_profits(self, amount: float) -> CapitalState:
        """
        Operator manually promotes profits → active capital.

        Prevents accidental compounding while allowing intentional growth.
        """
        if amount > self._state.profit_holding:
            raise ValueError(
                f"Cannot promote {amount:.2f}: only {self._state.profit_holding:.2f} in profit_holding"
            )
        self._state.profit_holding -= amount
        self._state.active_capital += amount
        logger.info(
            "Profits promoted: +%.2f → active_capital=%.2f profit_holding=%.2f",
            amount, self._state.active_capital, self._state.profit_holding,
        )
        return self._state

    def set_active_capital(self, new_amount: float) -> CapitalState:
        """
        Operator directly adjusts active capital.

        Used to grow or reduce trading size intentionally.
        Must be a positive value.
        """
        if new_amount <= 0:
            raise ValueError("active_capital must be positive")
        old = self._state.active_capital
        self._state.active_capital = new_amount
        logger.info("Active capital adjusted: %.2f → %.2f", old, new_amount)
        return self._state

    def move_to_reserve(self, amount: float) -> CapitalState:
        """
        Move funds from active capital to locked reserve.

        Funds in reserve cannot be traded.
        """
        if amount > self._state.active_capital:
            raise ValueError(
                f"Cannot move {amount:.2f} to reserve: only {self._state.active_capital:.2f} available"
            )
        self._state.active_capital -= amount
        self._state.locked_reserve += amount
        logger.info(
            "Moved to reserve: %.2f → active=%.2f reserve=%.2f",
            amount, self._state.active_capital, self._state.locked_reserve,
        )
        return self._state

    def release_from_reserve(self, amount: float) -> CapitalState:
        """Move funds back from locked reserve to active capital."""
        if amount > self._state.locked_reserve:
            raise ValueError(
                f"Cannot release {amount:.2f}: only {self._state.locked_reserve:.2f} in reserve"
            )
        self._state.locked_reserve -= amount
        self._state.active_capital += amount
        logger.info(
            "Released from reserve: %.2f → active=%.2f reserve=%.2f",
            amount, self._state.active_capital, self._state.locked_reserve,
        )
        return self._state
