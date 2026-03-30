"""
exchange/ws_feed.py
───────────────────
WebSocket price and order-update feed using ccxt.pro (async).

Architecture
────────────
• WsFeed runs as a long-lived asyncio background task.
• It streams ticker and user-data events into asyncio.Queue objects.
• Consumers (regime engine tick loop, dashboard WS) pull from these queues.
• Reconnect logic is handled by ccxt.pro's built-in watchdog.

Security
─────────
• API keys supplied by BinanceAdapter (env-only, never hard-coded here).
• No raw order data printed to logs – only redacted summaries.
"""

from __future__ import annotations

import asyncio
import logging
from typing import AsyncIterator, Optional

try:
    import ccxt.pro as ccxtpro  # ccxt.pro for WebSocket
except ImportError:
    ccxtpro = None  # Graceful degradation – REST polling fallback

from config.settings import get_settings

logger = logging.getLogger(__name__)


class WsFeed:
    """
    Manages live WebSocket streams for price tickers and user order events.

    Usage::

        feed = WsFeed()
        await feed.start(symbols=["BTC/USDT", "ETH/USDT"])

        async for tick in feed.ticks():
            # tick = {"symbol": ..., "bid": ..., "ask": ..., "last": ...}
            ...
    """

    def __init__(self) -> None:
        cfg = get_settings()
        if ccxtpro is None:
            raise ImportError(
                "ccxt[pro] is required for WebSocket support. "
                "Install with: pip install ccxt[pro]"
            )

        self._exchange = ccxtpro.binance(
            {
                "apiKey": cfg.get_binance_api_key(),
                "secret": cfg.get_binance_secret_key(),
                "enableRateLimit": True,
                "options": {"defaultType": "spot"},
            }
        )
        if cfg.binance_testnet:
            self._exchange.set_sandbox_mode(True)

        self._symbols: list[str] = []
        self._tick_queue: asyncio.Queue[dict] = asyncio.Queue(maxsize=500)
        self._order_queue: asyncio.Queue[dict] = asyncio.Queue(maxsize=200)
        self._running = False

    # ─── Lifecycle ────────────────────────────────────────────────────────

    async def start(self, symbols: list[str]) -> None:
        """Start streaming for the given symbols."""
        self._symbols = symbols
        self._running = True
        # Launch independent coroutines for price ticks and order updates
        asyncio.create_task(self._stream_tickers())
        asyncio.create_task(self._stream_orders())
        logger.info("WsFeed started for %d symbols", len(symbols))

    async def stop(self) -> None:
        """Stop streaming and close the ccxt.pro connection."""
        self._running = False
        await self._exchange.close()
        logger.info("WsFeed stopped")

    # ─── Ticker stream ────────────────────────────────────────────────────

    async def _stream_tickers(self) -> None:
        """
        Subscribe to ticker updates for all symbols.
        ccxt.pro watch_tickers reconnects automatically on disconnect.
        """
        while self._running:
            try:
                tickers = await self._exchange.watch_tickers(self._symbols)
                for symbol, ticker in tickers.items():
                    tick = {
                        "symbol": symbol,
                        "bid": ticker.get("bid"),
                        "ask": ticker.get("ask"),
                        "last": ticker.get("last"),
                        "timestamp": ticker.get("timestamp"),
                    }
                    # Non-blocking put: drop oldest item if queue is full
                    if self._tick_queue.full():
                        try:
                            self._tick_queue.get_nowait()
                        except asyncio.QueueEmpty:
                            pass
                    await self._tick_queue.put(tick)

            except Exception as exc:  # noqa: BLE001
                logger.warning("WsFeed ticker error (retrying): %s", exc)
                await asyncio.sleep(2)

    # ─── Order stream ─────────────────────────────────────────────────────

    async def _stream_orders(self) -> None:
        """
        Subscribe to user-data stream (order fills, cancellations).
        Critical for detecting partial fills and SL/TP execution.
        """
        while self._running:
            try:
                orders = await self._exchange.watch_orders()
                for order in orders:
                    event = {
                        "id": order.get("id"),
                        "symbol": order.get("symbol"),
                        "status": order.get("status"),
                        "filled": order.get("filled"),
                        "remaining": order.get("remaining"),
                        "side": order.get("side"),
                        "type": order.get("type"),
                        "average": order.get("average"),
                        "timestamp": order.get("timestamp"),
                    }
                    logger.debug(
                        "Order event — id=%s symbol=%s status=%s",
                        event["id"], event["symbol"], event["status"],
                    )
                    if self._order_queue.full():
                        try:
                            self._order_queue.get_nowait()
                        except asyncio.QueueEmpty:
                            pass
                    await self._order_queue.put(event)

            except Exception as exc:  # noqa: BLE001
                logger.warning("WsFeed order error (retrying): %s", exc)
                await asyncio.sleep(2)

    # ─── Consumer interfaces ──────────────────────────────────────────────

    async def ticks(self) -> AsyncIterator[dict]:
        """Async generator yielding ticker events as they arrive."""
        while self._running:
            try:
                tick = await asyncio.wait_for(self._tick_queue.get(), timeout=5.0)
                yield tick
            except asyncio.TimeoutError:
                continue

    async def order_events(self) -> AsyncIterator[dict]:
        """Async generator yielding order-update events as they arrive."""
        while self._running:
            try:
                event = await asyncio.wait_for(self._order_queue.get(), timeout=5.0)
                yield event
            except asyncio.TimeoutError:
                continue

    async def get_latest_price(self, symbol: str) -> Optional[float]:
        """
        REST fallback: fetch last price for a symbol without needing the WS queue.
        Used for initial position sizing before the stream warms up.
        """
        try:
            ticker = await self._exchange.fetch_ticker(symbol)
            return ticker.get("last")
        except Exception as exc:  # noqa: BLE001
            logger.error("Failed to fetch price for %s: %s", symbol, exc)
            return None
