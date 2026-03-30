"""
worker.py
──────────
Background trading engine loop.

This is the "engine under the hood" that was missing.
It runs as a persistent asyncio task started at app startup.

Responsibilities
─────────────────
1. Periodically fetch OHLCV candles for each configured symbol.
2. Pass candles through the Regime Engine + Strategy Selector pipeline.
3. If a valid signal is produced, pass it to the Risk Engine for approval.
4. If approved, calculate position size and execute via the Order Manager.
5. Log everything — every decision, every rejection, every trade.

Design rules
─────────────
• Runs as a background asyncio coroutine — never blocks the FastAPI event loop.
• One signal per symbol per candle close (can only process a new bar once).
• All errors are caught per-symbol so one bad symbol never stops the whole loop.
• Controlled by ControlLayer (respects Soft Pause / Kill Switch / Session Filter).
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from typing import Optional

import pandas as pd

from config.settings import get_settings
from control.control_layer import ControlLayer
from exchange.binance_adapter import BinanceAdapter
from execution.order_manager import OrderManager
from risk.capital_manager import CapitalManager
from risk.risk_engine import RiskEngine
from risk.risk_slider import RiskSlider
from risk.session_filter import SessionFilter
from strategies.selector import StrategySelector

logger = logging.getLogger(__name__)

# ── Constants ────────────────────────────────────────────────────────────────
OHLCV_TIMEFRAME   = "30m"       # Candle resolution: 30-minute for more frequent signals
OHLCV_LIMIT       = 250         # Number of bars to fetch (≥210 for EMA200)
LOOP_INTERVAL_S   = 30          # Poll every 30 seconds (two opportunities per candle close)
MAX_POSITION_HOURS = 48         # Auto-close positions older than this
BASE_RISK_PCT     = 0.01        # Fallback if settings unavailable

# Default watchlist — override via SYMBOLS env var in .env
DEFAULT_SYMBOLS = [
    "BTC/USDT",
    "ETH/USDT",
    "BNB/USDT",
    "SOL/USDT",
    "XRP/USDT",
]


def _get_symbols() -> list[str]:
    """Read SYMBOLS from settings or fall back to DEFAULT_SYMBOLS."""
    try:
        cfg = get_settings()
        raw = getattr(cfg, "symbols", None)
        if raw:
            return [s.strip() for s in raw.split(",") if s.strip()]
    except Exception:
        pass
    return DEFAULT_SYMBOLS


def _calculate_position_qty(
    signal,
    active_capital: float,
    effective_risk_pct: float,
) -> float:
    """
    Calculate position size so that hitting the Stop Loss
    loses exactly (effective_risk_pct × active_capital).

    qty = (capital × risk_pct) / |entry − stop_loss|
    """
    risk_amount = active_capital * effective_risk_pct
    price_risk = abs(signal.entry - signal.stop_loss)
    if price_risk <= 0:
        return 0.0
    return round(risk_amount / price_risk, 6)


class TradingWorker:
    """
    The core background trading loop.

    Instantiated once at startup, injected with all shared singletons,
    then run via asyncio.create_task(worker.run()).
    """

    def __init__(
        self,
        adapter: BinanceAdapter,
        risk_engine: RiskEngine,
        capital_manager: CapitalManager,
        order_manager: OrderManager,
        control_layer: ControlLayer,
        session_filter: SessionFilter,
        risk_slider: RiskSlider,
    ) -> None:
        self._adapter        = adapter
        self._risk_engine    = risk_engine
        self._capital_manager= capital_manager
        self._order_manager  = order_manager
        self._control_layer  = control_layer
        self._session_filter = session_filter
        self._risk_slider    = risk_slider
        self._selector       = StrategySelector()
        self._symbols        = _get_symbols()
        self._running        = False

        logger.info(
            "TradingWorker initialised — symbols=%s timeframe=%s",
            self._symbols, OHLCV_TIMEFRAME,
        )

    # ── Lifecycle ─────────────────────────────────────────────────────────────

    async def run(self) -> None:
        """
        Main loop. Runs every LOOP_INTERVAL_S seconds.
        Designed to run indefinitely as an asyncio background task.
        """
        self._running = True
        logger.warning("TRADING ENGINE HEARTBEAT: Worker process started and scanning market...")
        logger.info("TradingWorker started — scanning every %ds", LOOP_INTERVAL_S)

        while self._running:
            try:
                await self._tick()
            except asyncio.CancelledError:
                logger.info("TradingWorker cancelled — exiting cleanly")
                break
            except Exception as exc:
                # Top-level catch: never let a crash stop the whole loop
                logger.error("TradingWorker unhandled error: %s", exc, exc_info=True)

            await asyncio.sleep(LOOP_INTERVAL_S)

        logger.info("TradingWorker stopped")

    def stop(self) -> None:
        """Signal the loop to exit on the next iteration."""
        self._running = False

    # ── Tick ─────────────────────────────────────────────────────────────────

    async def _tick(self) -> None:
        """Process one round of market scanning across all symbols."""

        # ── Gate 1: Control layer (Soft Pause / Kill Switch) ─────────────────
        ctrl_snapshot = self._control_layer.snapshot()
        if not ctrl_snapshot.get("trading_enabled", True):
            logger.info("Worker: trading disabled by ControlLayer — skipping tick")
            return

        # ── Gate 2: Session filter (trading hours) ───────────────────────────
        session_snap = self._session_filter.snapshot()
        if not session_snap.get("global_window_open", True):
            logger.info(
                "Worker: session window closed (UTC hour=%s) — skipping tick",
                session_snap.get("current_utc_hour"),
            )
            return

        # ── Expire old positions (time-based exit) ────────────────────────────
        expired = await self._order_manager.close_expired_positions(MAX_POSITION_HOURS)
        if expired:
            logger.info("Worker: closed %d expired positions", len(expired))

        # ── Scan each symbol ──────────────────────────────────────────────────
        logger.info("Worker: starting market scan for %d symbols...", len(self._symbols))
        for symbol in self._symbols:
            try:
                # Skip if we already have an open position for this symbol
                if self._order_manager.has_open_position(symbol):
                    logger.info("Worker: skipping %s — position already open", symbol)
                    continue
                await self._process_symbol(symbol)

            except Exception as exc:
                # Per-symbol error: log and continue to next symbol
                logger.error(
                    "Worker: error processing %s: %s", symbol, exc, exc_info=True
                )

    async def _process_symbol(self, symbol: str) -> None:
        """
        Full signal pipeline for one symbol:
        Fetch → Regime → Strategy → Risk → Execute
        """
        # Step 1: Fetch OHLCV candles
        df = await self._fetch_ohlcv(symbol)
        if df is None or len(df) < 210:
            logger.debug("Worker: insufficient data for %s — skipping", symbol)
            return

        # Step 2: Run strategy selector (Regime Engine + Strategies)
        signal = self._selector.select(df=df, symbol=symbol, timeframe=OHLCV_TIMEFRAME)

        if signal is None:
            logger.info("Worker: scan complete for %s — no valid setup found", symbol)
            return

        logger.info(
            "Worker: signal — %s %s %s entry=%.4f sl=%.4f tp=%.4f rr=%.2f",
            signal.strategy, signal.side.upper(), symbol,
            signal.entry, signal.stop_loss, signal.take_profit, signal.rr_ratio,
        )

        # Step 3: Fetch current bid/ask for spread check
        bid, ask = await self._get_bid_ask(symbol)

        # Step 4: Risk Engine evaluation
        active_capital   = self._capital_manager.get_active_capital()  # ✅ Use the public getter method
        risk_multiplier  = self._risk_slider.effective_multiplier()  # ✅ Correct method name (no get_ prefix)

        decision = self._risk_engine.evaluate(
            signal=signal,
            active_capital=active_capital,
            risk_multiplier=risk_multiplier,
            bid=bid,
            ask=ask,
        )

        if not decision.approved:
            logger.info(
                "Worker: Risk REJECTED %s %s — %s",
                signal.strategy, symbol, decision.reason,
            )
            return

        # Step 5: Calculate position size
        qty = _calculate_position_qty(
            signal=signal,
            active_capital=active_capital,
            effective_risk_pct=decision.effective_risk_pct,
        )

        if qty <= 0:
            logger.warning(
                "Worker: position qty=0 for %s — SL too close to entry, skipping",
                symbol,
            )
            return

        logger.info(
            "Worker: Risk APPROVED — %s qty=%.6f risk=%.2f%%",
            symbol, qty, decision.effective_risk_pct * 100,
        )

        # Step 6: Execute the trade
        position = await self._order_manager.execute_signal(
            signal=signal,
            qty=qty,
            risk_pct=decision.effective_risk_pct,
        )

        if position is not None:
            # Notify the Risk Engine that a trade was opened
            self._risk_engine.on_trade_opened(symbol, decision.effective_risk_pct)
            logger.info(
                "Worker: trade OPENED — %s %s qty=%.6f entry=%.4f order_id=%s",
                signal.side.upper(), symbol, position.filled_qty,
                position.entry_price, position.order_id,
            )
        else:
            logger.warning(
                "Worker: execute_signal returned None for %s — order may have expired",
                symbol,
            )

    # ── Helpers ───────────────────────────────────────────────────────────────

    async def _fetch_ohlcv(self, symbol: str) -> Optional[pd.DataFrame]:
        """
        Fetch OHLCV candles from Binance and return as a DataFrame.
        Returns None on any error.
        """
        try:
            raw = await self._adapter.fetch_ohlcv(
                symbol=symbol,
                timeframe=OHLCV_TIMEFRAME,
                limit=OHLCV_LIMIT,
            )
            if not raw:
                return None
            df = pd.DataFrame(
                raw, columns=["timestamp", "open", "high", "low", "close", "volume"]
            )
            df["timestamp"] = pd.to_datetime(df["timestamp"], unit="ms", utc=True)
            df = df.set_index("timestamp").astype(float)
            return df

        except Exception as exc:
            logger.warning("Worker: OHLCV fetch failed for %s: %s", symbol, exc)
            return None

    async def _get_bid_ask(self, symbol: str) -> tuple[float, float]:
        """
        Fetch current bid/ask prices for the spread check.
        Falls back to (0, 0) which bypasses the spread rule safely.
        """
        try:
            ticker = await self._adapter.exchange.fetch_ticker(symbol)
            bid = float(ticker.get("bid") or 0)
            ask = float(ticker.get("ask") or 0)
            return bid, ask
        except Exception as exc:
            logger.warning("Worker: bid/ask fetch failed for %s: %s — using 0,0", symbol, exc)
            return 0.0, 0.0
