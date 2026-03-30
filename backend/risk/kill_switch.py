"""
risk/kill_switch.py
────────────────────
Emergency Kill Switch — independent process.

Specification
─────────────
• Executes completely independently of the main bot loop.
• Must complete within 10 seconds.
• Steps:
    1. Set atomic kill flag (asyncio.Event)
    2. Cancel ALL open orders across all symbols
    3. Close ALL open positions at market
    4. Set trading_enabled = false (global flag)
    5. Log all actions with timestamps
    6. Emit critical alert

• Does NOT require user authentication to execute once armed.
• Requires MANUAL reactivation to resume trading.
• Works even if main signal engine is frozen (separate asyncio task).

Security decision
──────────────────
The kill switch arming is exposed via a dedicated API endpoint protected
by JWT. However, execution itself (after arming) is handled by an
independent asyncio.Task that does NOT communicate through the API layer.
This ensures it fires even if the API layer is overloaded.
"""

from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime, timezone
from typing import Optional

logger = logging.getLogger(__name__)

KILL_TIMEOUT_SECONDS = 10  # SLA: must complete within 10 seconds


class KillSwitch:
    """
    Independent emergency trading halt mechanism.

    Usage::

        ks = KillSwitch(exchange_adapter=adapter, control_layer=ctrl)
        # Wire to API endpoint:
        await ks.arm_and_execute()
    """

    def __init__(self, exchange_adapter=None, control_layer=None) -> None:
        # These are injected to avoid circular imports
        self._adapter = exchange_adapter
        self._control = control_layer

        # Atomic kill flag — any coroutine can await this
        self._kill_event: asyncio.Event = asyncio.Event()
        self._execution_log: list[dict] = []

    def is_killed(self) -> bool:
        """Return True if kill switch has been activated."""
        return self._kill_event.is_set()

    def get_log(self) -> list[dict]:
        """Return timestamped execution log for audit trail."""
        return list(self._execution_log)

    async def arm_and_execute(self) -> dict:
        """
        Arm and execute the kill switch.

        Returns a result dict documenting all actions taken and
        whether the 10-second SLA was met.
        """
        start_time = time.monotonic()
        logger.critical("EMERGENCY KILL SWITCH ACTIVATED at %s UTC",
                        datetime.now(timezone.utc).isoformat())

        # Step 1: Set the atomic kill event immediately
        self._kill_event.set()
        self._log("kill_event_set", "Atomic kill flag raised — signal engine halted")

        try:
            # Run all emergency actions with an overall timeout
            await asyncio.wait_for(
                self._execute_emergency_sequence(),
                timeout=KILL_TIMEOUT_SECONDS,
            )
        except asyncio.TimeoutError:
            logger.critical(
                "KILL SWITCH: emergency sequence exceeded %ds SLA", KILL_TIMEOUT_SECONDS
            )
            self._log("timeout", f"SLA exceeded: > {KILL_TIMEOUT_SECONDS}s")

        elapsed = time.monotonic() - start_time
        sla_met = elapsed <= KILL_TIMEOUT_SECONDS

        self._log("complete", f"Kill switch done in {elapsed:.2f}s — SLA met: {sla_met}")
        logger.critical(
            "KILL SWITCH COMPLETE — elapsed=%.2fs sla_met=%s — MANUAL reactivation required",
            elapsed, sla_met,
        )

        return {
            "status": "killed",
            "elapsed_seconds": round(elapsed, 2),
            "sla_met": sla_met,
            "log": self._execution_log,
        }

    async def _execute_emergency_sequence(self) -> None:
        """
        Sequential emergency steps.
        Each step is wrapped to prevent one failure blocking the next.
        """
        # Step 2: Cancel all open orders
        if self._adapter:
            try:
                cancelled = await self._adapter.cancel_all_orders()
                self._log("orders_cancelled", f"Cancelled {len(cancelled)} open orders")
            except Exception as exc:  # noqa: BLE001
                self._log("orders_cancel_error", f"Error cancelling orders: {exc}")
                logger.error("Kill switch: failed to cancel orders: %s", exc)

        # Step 3: Close all positions (market order)
        if self._adapter:
            try:
                positions = await self._adapter.fetch_positions()
                closed = 0
                for pos in positions:
                    if float(pos.get("contracts", 0)) > 0:
                        side = "sell" if pos["side"] == "long" else "buy"
                        await self._adapter.place_market_order(
                            pos["symbol"], side, abs(float(pos["contracts"]))
                        )
                        closed += 1
                self._log("positions_closed", f"Closed {closed} open positions")
            except Exception as exc:  # noqa: BLE001
                self._log("positions_close_error", f"Error closing positions: {exc}")
                logger.error("Kill switch: failed to close positions: %s", exc)

        # Step 4: Disable the control layer
        if self._control:
            self._control.emergency_disable()
            self._log("trading_disabled", "trading_enabled = False via control layer")

        # Step 5: Critical alert (logged at CRITICAL level; integrate with alerting)
        logger.critical(
            "KILL SWITCH ALERT: All orders cancelled, positions closed, trading disabled. "
            "MANUAL REACTIVATION REQUIRED."
        )

    def _log(self, event: str, detail: str) -> None:
        """Record a timestamped kill switch event."""
        record = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "event": event,
            "detail": detail,
        }
        self._execution_log.append(record)
        logger.info("KillSwitch[%s]: %s", event, detail)
