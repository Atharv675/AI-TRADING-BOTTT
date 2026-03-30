"""
risk/session_filter.py
────────────────────────
Trading hours and per-strategy session filter.

Rules
──────
• Global trading window: configurable UTC start/end hours (inclusive).
• Per-strategy session: optional allowed hours list per strategy name.
• If current UTC time is outside global window → block NEW trades.
• Open positions continue to be managed regardless of session.
• Session filter has NO effect on SL/TP monitoring or position closures.

Note: The filter uses the system clock. In production, ensure the host
is synchronised to an NTP server so UTC time is accurate.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Optional

from config.settings import get_settings

logger = logging.getLogger(__name__)


class SessionFilter:
    """
    Determines whether new signal generation is allowed at the current
    UTC time for a given strategy.

    Usage::

        sf = SessionFilter()
        if sf.is_trade_allowed(strategy_name="TrendPullback"):
            # proceed with signal evaluation
    """

    def __init__(self) -> None:
        cfg = get_settings()
        self._global_start = cfg.trading_hour_start_utc  # 0–23
        self._global_end   = cfg.trading_hour_end_utc    # 0–23

        # Per-strategy allowed hours: add entries below for Phase-specific sessions
        # Format: { "StrategyName": [allowed_hour_list] }
        # Empty list or missing key → no restriction (uses global window only)
        self._strategy_sessions: dict[str, list[int]] = {
            # Example: Liquidity sweeps are best in London/NY overlap (13–17 UTC)
            "LiquiditySweep": list(range(13, 18)),
            # OFI benefits from high-volume hours
            "OrderFlowImbalance": list(range(8, 22)),
            # Breakout catches US/Asian opens – no restriction needed
            "BreakoutExpansion": [],
            # Core strategies: no restriction
            "TrendPullback": [],
            "RangeReversion": [],
        }

    def current_utc_hour(self) -> int:
        """Return current UTC hour (0–23)."""
        return datetime.now(timezone.utc).hour

    def is_global_window_open(self) -> bool:
        """
        Return True if the current UTC hour falls within global trading hours.

        Handles wrap-around (e.g. 22–06 UTC overnight windows).
        """
        h = self.current_utc_hour()
        start = self._global_start
        end = self._global_end

        if start <= end:
            # Normal window e.g. 08–20
            return start <= h <= end
        else:
            # Overnight window e.g. 22–06
            return h >= start or h <= end

    def is_strategy_session_open(self, strategy_name: str) -> bool:
        """
        Return True if the current hour is within the strategy's allowed session.

        If the strategy has no defined session → returns True (no restriction).
        """
        allowed = self._strategy_sessions.get(strategy_name, [])
        if not allowed:
            return True  # No restriction
        return self.current_utc_hour() in allowed

    def is_trade_allowed(self, strategy_name: str) -> bool:
        """
        Combined gate: global window AND strategy session must be open.
        """
        if not self.is_global_window_open():
            logger.debug(
                "Session filter: global window closed (hour=%d start=%d end=%d)",
                self.current_utc_hour(), self._global_start, self._global_end,
            )
            return False

        if not self.is_strategy_session_open(strategy_name):
            logger.debug(
                "Session filter: %s not in allowed session (hour=%d)",
                strategy_name, self.current_utc_hour(),
            )
            return False

        return True

    def update_global_hours(self, start: int, end: int) -> None:
        """
        Operator update via dashboard (validated by API schema before reaching here).
        """
        if not (0 <= start <= 23 and 0 <= end <= 23):
            raise ValueError("Trading hours must be in range 0–23 UTC")
        self._global_start = start
        self._global_end = end
        logger.info("Global trading hours updated: %02d:00–%02d:00 UTC", start, end)

    def snapshot(self) -> dict:
        """Return current session filter state for dashboard display."""
        return {
            "global_start_utc": self._global_start,
            "global_end_utc": self._global_end,
            "current_utc_hour": self.current_utc_hour(),
            "global_window_open": self.is_global_window_open(),
            "strategy_sessions": self._strategy_sessions,
        }
