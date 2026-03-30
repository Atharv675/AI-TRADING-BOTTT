"""
control/control_layer.py
─────────────────────────
Operational control layer — soft pause, close all, and emergency kill.

The trading_enabled flag is the single gate checked by the main
signal loop before generating any new signal. It is private and
can only be changed through the explicitly-named methods below.

Design decisions
────────────────
• Singleton pattern: only one ControlLayer instance should exist.
• All state changes are logged with timestamps for full auditability.
• SOFT PAUSE vs KILL:
    - Soft pause: stop NEW signals, continue managing open positions.
    - Kill switch: cancel all orders, close all positions, halt everything.
• Once emergency_disable() is called, ONLY operator can re-enable.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone

logger = logging.getLogger(__name__)


class ControlLayer:
    """
    Manages the operational state of the trading system.

    Methods
    ───────
    soft_pause()          : Stop new signals; keep SL/TP and monitoring active.
    resume()              : Resume signal generation (operator action).
    close_all_and_pause() : Cancel pending orders, close positions, then pause.
    emergency_disable()   : Called by KillSwitch — disables trading unconditionally.
    is_trading_enabled()  : Checked by signal loop on every bar.
    """

    def __init__(self) -> None:
        self._trading_enabled: bool = True      # Default: active
        self._manually_paused: bool = False
        self._emergency_killed: bool = False
        self._state_history: list[dict] = []

    def is_trading_enabled(self) -> bool:
        """
        Returns True if new signals may be generated.
        This is the ONLY check the signal loop makes.
        """
        return self._trading_enabled

    def is_emergency_killed(self) -> bool:
        """True if kill switch has been activated (requires manual reactivation)."""
        return self._emergency_killed

    # ─── Soft Pause ──────────────────────────────────────────────────────

    def soft_pause(self) -> dict:
        """
        Stop new signal generation.
        Open positions continue to be managed (SL/TP active).
        Risk monitoring remains active.
        """
        if not self._trading_enabled:
            return {"status": "already_paused", "emergency": self._emergency_killed}

        self._trading_enabled = False
        self._manually_paused = True
        self._record_event("soft_pause", "Signal generation paused — open positions continue")
        return {"status": "paused", "message": "New signal generation stopped. Open positions managed."}

    def resume(self) -> dict:
        """
        Resume signal generation.
        Only available if NOT emergency-killed.
        """
        if self._emergency_killed:
            return {
                "status": "blocked",
                "message": "Cannot resume: emergency kill switch is active. Manual reactivation required.",
            }

        self._trading_enabled = True
        self._manually_paused = False
        self._record_event("resume", "Signal generation resumed by operator")
        return {"status": "active", "message": "Trading resumed."}

    # ─── Close All & Pause ───────────────────────────────────────────────

    async def close_all_and_pause(self, adapter=None) -> dict:
        """
        1. Cancel all pending orders.
        2. Close all open positions at market.
        3. Set trading_enabled = false.

        This is the 'Safe Stop' — preserves capital while halting activity.
        """
        self._record_event("close_all_start", "Close All & Pause initiated")

        cancelled_count = 0
        closed_count = 0

        if adapter:
            try:
                cancelled = await adapter.cancel_all_orders()
                cancelled_count = len(cancelled)
                self._record_event("orders_cancelled", f"Cancelled {cancelled_count} orders")
            except Exception as exc:  # noqa: BLE001
                logger.error("Close All: failed to cancel orders: %s", exc)

            try:
                positions = await adapter.fetch_positions()
                for pos in positions:
                    contracts = float(pos.get("contracts", 0))
                    if contracts > 0:
                        side = "sell" if pos.get("side") == "long" else "buy"
                        await adapter.place_market_order(pos["symbol"], side, contracts)
                        closed_count += 1
                self._record_event("positions_closed", f"Closed {closed_count} positions")
            except Exception as exc:  # noqa: BLE001
                logger.error("Close All: failed to close positions: %s", exc)

        # Pause regardless of success/failure of order operations
        self._trading_enabled = False
        self._manually_paused = True
        self._record_event("paused", "trading_enabled = False")

        logger.warning(
            "CLOSE ALL & PAUSE complete — cancelled=%d closed=%d",
            cancelled_count, closed_count,
        )
        return {
            "status": "paused",
            "cancelled_orders": cancelled_count,
            "closed_positions": closed_count,
        }

    # ─── Emergency Disable (called by KillSwitch) ─────────────────────────

    def emergency_disable(self) -> None:
        """
        Hard disable — cannot be undone by resume().
        Only operator can re-enable via manually_reactivate().
        """
        self._trading_enabled = False
        self._emergency_killed = True
        self._record_event("emergency_kill", "EMERGENCY KILL — trading_enabled = False permanently until manual reactivation")
        logger.critical("ControlLayer: EMERGENCY DISABLE — manual reactivation required")

    def manually_reactivate(self) -> dict:
        """
        Operator manually re-enables trading after a kill switch event.
        Must be called explicitly and intentionally.
        """
        if not self._emergency_killed:
            return {"status": "not_killed", "message": "System was not in emergency-killed state."}

        self._emergency_killed = False
        self._trading_enabled = True
        self._record_event("manual_reactivation", "Operator manually reactivated trading after kill switch")
        logger.warning("ControlLayer: MANUAL REACTIVATION by operator")
        return {"status": "active", "message": "Trading manually reactivated."}

    # ─── Status & audit ───────────────────────────────────────────────────

    def snapshot(self) -> dict:
        return {
            "trading_enabled": self._trading_enabled,
            "manually_paused": self._manually_paused,
            "emergency_killed": self._emergency_killed,
            "recent_events": self._state_history[-10:],  # Last 10 events only
        }

    def _record_event(self, event: str, detail: str) -> None:
        record = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "event": event,
            "detail": detail,
        }
        self._state_history.append(record)
        logger.info("ControlLayer[%s]: %s", event, detail)
