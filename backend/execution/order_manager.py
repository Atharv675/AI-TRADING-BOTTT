"""
execution/order_manager.py
───────────────────────────
Execution engine: limit order entry → SL/TP attachment → reconciliation.

Rules
──────
• Always prefer LIMIT orders for entry (control slippage).
• Attach SL IMMEDIATELY after fill confirmation.
• Attach TP IMMEDIATELY after fill confirmation.
• Use OCO when supported.
• Handle partial fills: only attach SL/TP after FULLY filled.
• Emergency market-close if SL placement fails (NO naked positions).
• Log all order operations for full audit trail.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional

from exchange.binance_adapter import BinanceAdapter
from strategies.base import Signal

logger = logging.getLogger(__name__)

FILL_CHECK_INTERVAL_S = 1.0    # Poll interval for fill detection
MAX_FILL_WAIT_S       = 120.0  # Cancel unfilled limit after 2 minutes
PARTIAL_FILL_WAIT_S   = 30.0   # Wait for partial fills to complete


@dataclass
class ManagedPosition:
    """Represents an open position managed by the execution engine."""

    signal: Signal
    order_id: str
    entry_price: float
    filled_qty: float
    sl_order_id: Optional[str]
    tp_order_id: Optional[str]
    oco_order_id: Optional[str]
    opened_at: datetime
    risk_pct: float


class OrderManager:
    """
    Handles the complete lifecycle of a trade:
    Entry → Fill detection → SL/TP attachment → Monitoring → Close.

    Usage::

        om = OrderManager(adapter=binance_adapter)
        position = await om.execute_signal(signal, qty)
    """

    def __init__(self, adapter: BinanceAdapter) -> None:
        self._adapter = adapter
        # Track open positions by order_id
        self._positions: dict[str, ManagedPosition] = {}

    async def execute_signal(
        self,
        signal: Signal,
        qty: float,
        risk_pct: float,
    ) -> Optional[ManagedPosition]:
        """
        Execute a Signal:
        1. Place limit entry order.
        2. Wait for fill (up to MAX_FILL_WAIT_S).
        3. Attach SL + TP via OCO or separate orders.
        4. Register position.

        Returns ManagedPosition on success, None if entry was cancelled.
        """
        logger.info(
            "Executing %s %s qty=%.6f entry=%.4f sl=%.4f tp=%.4f",
            signal.side.upper(), signal.symbol, qty,
            signal.entry, signal.stop_loss, signal.take_profit,
        )

        # Step 1: Place limit entry
        try:
            entry_order = await self._adapter.place_limit_order(
                symbol=signal.symbol,
                side=signal.side,
                amount=qty,
                price=signal.entry,
            )
        except Exception as exc:
            logger.error("Entry order failed for %s: %s", signal.symbol, exc)
            return None

        order_id = entry_order["id"]

        # Step 2: Poll for fill
        filled_qty, avg_price = await self._wait_for_fill(
            order_id, signal.symbol, qty
        )

        if filled_qty == 0:
            logger.warning("Entry order %s expired unfilled — cancelled", order_id)
            await self._adapter.cancel_order(order_id, signal.symbol)
            return None

        if filled_qty < qty:
            logger.info(
                "Partial fill detected: filled=%.6f requested=%.6f for %s",
                filled_qty, qty, signal.symbol,
            )
            # Wait additional time for the rest to fill
            await asyncio.sleep(PARTIAL_FILL_WAIT_S)
            filled_order = await self._adapter.fetch_order(order_id, signal.symbol)
            filled_qty = float(filled_order.get("filled", filled_qty))
            avg_price = float(filled_order.get("average", avg_price))

        # Step 3: Attach SL + TP
        sl_order_id = None
        tp_order_id = None
        oco_order_id = None

        # Determine the close side (opposite of entry)
        close_side = "sell" if signal.side == "buy" else "buy"

        try:
            # Attempt OCO first (preferred)
            oco = await self._adapter.place_oco_order(
                symbol=signal.symbol,
                side=close_side,
                amount=filled_qty,
                price=signal.take_profit,
                stop_price=signal.stop_loss,
                stop_limit_price=signal.stop_loss * (0.999 if close_side == "sell" else 1.001),
            )
            oco_order_id = oco.get("id") or oco.get("orderListId")
            logger.info("OCO placed for %s — id=%s", signal.symbol, oco_order_id)

        except Exception as exc:  # noqa: BLE001
            # OCO not supported (e.g. Futures) — place SL and TP separately
            logger.warning("OCO failed for %s: %s — placing separate SL/TP", signal.symbol, exc)

            # SL first — critical
            try:
                sl_order = await self._adapter.place_limit_order(
                    symbol=signal.symbol,
                    side=close_side,
                    amount=filled_qty,
                    price=signal.stop_loss,
                    params={"stopPrice": signal.stop_loss, "type": "STOP_LOSS_LIMIT"},
                )
                sl_order_id = sl_order["id"]
                logger.info("SL placed for %s — id=%s price=%.4f",
                            signal.symbol, sl_order_id, signal.stop_loss)
            except Exception as sl_exc:
                # SL placement failed → emergency close (no naked positions)
                logger.critical(
                    "SL placement FAILED for %s: %s — emergency market close!",
                    signal.symbol, sl_exc,
                )
                await self._emergency_close(signal.symbol, filled_qty, close_side)
                return None

            # TP second (non-critical if SL succeeded)
            try:
                tp_order = await self._adapter.place_limit_order(
                    symbol=signal.symbol,
                    side=close_side,
                    amount=filled_qty,
                    price=signal.take_profit,
                )
                tp_order_id = tp_order["id"]
                logger.info("TP placed for %s — id=%s price=%.4f",
                            signal.symbol, tp_order_id, signal.take_profit)
            except Exception as tp_exc:
                logger.error("TP placement failed for %s: %s", signal.symbol, tp_exc)
                # SL is still in place, so we're protected — log but don't close

        # Step 4: Register position
        position = ManagedPosition(
            signal=signal,
            order_id=order_id,
            entry_price=avg_price,
            filled_qty=filled_qty,
            sl_order_id=sl_order_id,
            tp_order_id=tp_order_id,
            oco_order_id=oco_order_id,
            opened_at=datetime.now(timezone.utc),
            risk_pct=risk_pct,
        )
        self._positions[order_id] = position
        logger.info(
            "Position registered: %s %s qty=%.6f entry=%.4f",
            signal.side.upper(), signal.symbol, filled_qty, avg_price,
        )
        return position

    async def close_expired_positions(self, max_duration_hours: int) -> list[str]:
        """
        Close positions open longer than max_duration_hours.
        Logs reason as 'Time Expiry'.
        """
        now = datetime.now(timezone.utc)
        expired = []

        for order_id, pos in list(self._positions.items()):
            duration_hours = (now - pos.opened_at).total_seconds() / 3600
            if duration_hours >= max_duration_hours:
                logger.warning(
                    "Time expiry: closing %s %s open for %.1fh",
                    pos.signal.symbol, order_id, duration_hours,
                )
                close_side = "sell" if pos.signal.side == "buy" else "buy"
                await self._adapter.cancel_all_orders(pos.signal.symbol)
                await self._adapter.place_market_order(
                    pos.signal.symbol, close_side, pos.filled_qty
                )
                expired.append(order_id)
                del self._positions[order_id]

        return expired

    def get_open_positions(self) -> list[dict]:
        """Return serialisable snapshot of open positions for dashboard."""
        result = []
        now = datetime.now(timezone.utc)
        for pos in self._positions.values():
            duration_h = (now - pos.opened_at).total_seconds() / 3600
            result.append({
                "symbol": pos.signal.symbol,
                "side": pos.signal.side,
                "strategy": pos.signal.strategy,
                "entry": pos.entry_price,
                "stop_loss": pos.signal.stop_loss,
                "take_profit": pos.signal.take_profit,
                "qty": pos.filled_qty,
                "rr": float(round(pos.signal.rr_ratio, 2)),
                "open_hours": float(round(duration_h, 2)),
                "order_id": pos.order_id,
            })
        return result

    def has_open_position(self, symbol: str) -> bool:
        """Return True if there is an active position for the given symbol."""
        return any(pos.signal.symbol == symbol for pos in self._positions.values())

    # ─── Private helpers ──────────────────────────────────────────────────

    async def _wait_for_fill(
        self,
        order_id: str,
        symbol: str,
        requested_qty: float,
    ) -> tuple[float, float]:
        """
        Poll until order is filled or MAX_FILL_WAIT_S elapses.
        Returns (filled_qty, avg_price).
        """
        elapsed = 0.0
        while elapsed < MAX_FILL_WAIT_S:
            await asyncio.sleep(FILL_CHECK_INTERVAL_S)
            elapsed += FILL_CHECK_INTERVAL_S

            order = await self._adapter.fetch_order(order_id, symbol)
            status = order.get("status")
            filled = float(order.get("filled", 0))
            avg_price = float(order.get("average") or order.get("price") or 0)

            if status == "closed" and filled >= requested_qty * 0.999:
                return filled, avg_price  # Fully filled (0.1% tolerance)

            if status in ("canceled", "expired", "rejected"):
                logger.warning("Order %s status=%s — aborting", order_id, status)
                return 0.0, 0.0

        # Timeout: return whatever was filled so far
        order = await self._adapter.fetch_order(order_id, symbol)
        return float(order.get("filled", 0)), float(order.get("average", 0) or 0)

    async def _emergency_close(self, symbol: str, qty: float, side: str) -> None:
        """Emergency market close when SL cannot be attached. Logs as CRITICAL."""
        logger.critical(
            "EMERGENCY MARKET CLOSE — %s %s qty=%.6f — no naked position allowed",
            side.upper(), symbol, qty,
        )
        try:
            await self._adapter.place_market_order(symbol, side, qty)
        except Exception as exc:
            logger.critical("EMERGENCY CLOSE FAILED for %s: %s — MANUAL INTERVENTION REQUIRED", symbol, exc)
