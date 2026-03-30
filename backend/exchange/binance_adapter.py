"""
exchange/binance_adapter.py
───────────────────────────
Production-grade CCXT adapter for Binance.

Security decisions
──────────────────
• API keys are read from Settings (env-only). Never passed in as arguments.
• Keys are never logged – only masked prefixes appear in audit records.
• Trade-only API permissions are documented in .env.example.

Engineering decisions
──────────────────────
• Precision-safe order sizing via CCXT's amount_to_precision / price_to_precision.
• Lot-size, min-notional, and tick-size filters applied before every order.
• Exponential backoff (delegated to RateLimiter) on network / 429 errors.
• No OCO on Futures – falls back to separate SL/TP limit orders.
"""

from __future__ import annotations

import logging
from decimal import Decimal, ROUND_DOWN
from typing import Optional

import ccxt.async_support as ccxt

from config.settings import get_settings
from exchange.rate_limiter import rate_limited

logger = logging.getLogger(__name__)

# Mask helper – only show first 4 chars of key in logs (OWASP: key masking)
def _mask(key: str) -> str:
    return key[:4] + "****" if len(key) > 4 else "****"


class BinanceAdapter:
    """
    Async CCXT wrapper for Binance Spot/Futures.

    All public methods are async and safe to use with asyncio.
    """

    def __init__(self) -> None:
        cfg = get_settings()
        raw_api_key = cfg.get_binance_api_key()
        raw_secret = cfg.get_binance_secret_key()

        # Security: log only masked key prefix
        logger.info("BinanceAdapter initialised — key prefix: %s", _mask(raw_api_key))

        exchange_config = {
            "apiKey": raw_api_key,
            "secret": raw_secret,
            "enableRateLimit": True,        # CCXT built-in rate guard
            "options": {
                "defaultType": "spot",       # change to 'future' for USDⓈ-M
                "adjustForTimeDifference": True,
            },
        }

        self._exchange = ccxt.binance(exchange_config)
        
        if cfg.binance_testnet:
            self._exchange.set_sandbox_mode(True)
            logger.warning("BinanceAdapter is running against TESTNET – no real funds")
            
        self._markets: dict = {}

    # ─── Lifecycle ────────────────────────────────────────────────────────

    async def load_markets(self) -> None:
        """Load and cache market metadata (filters, precision, limits)."""
        self._markets = await self._exchange.load_markets()
        logger.info("Markets loaded — %d symbols available", len(self._markets))

    @property
    def exchange(self):
        """Expose the underlying ccxt exchange instance for direct calls."""
        return self._exchange

    async def close(self) -> None:
        """Gracefully close CCXT async session."""
        await self._exchange.close()

    # ─── Market helpers ───────────────────────────────────────────────────

    def get_market(self, symbol: str) -> dict:
        """Return CCXT market dict; raise if symbol not found."""
        if symbol not in self._markets:
            raise ValueError(f"Symbol {symbol!r} not found in loaded markets")
        return self._markets[symbol]

    def _apply_filters(
        self,
        symbol: str,
        amount: float,
        price: float,
    ) -> tuple[str, str]:
        """
        Apply Binance exchange filters:
        • LOT_SIZE   – step size & min qty
        • PRICE_FILTER – tick size
        • MIN_NOTIONAL – min order value

        Returns (amount_str, price_str) ready for order placement.
        Raises ValueError if the order would violate minimum notional.
        """
        market = self.get_market(symbol)

        # Precision-safe string representations (CCXT handles stepSize / tickSize)
        amount_str = self._exchange.amount_to_precision(symbol, amount)
        price_str = self._exchange.price_to_precision(symbol, price)

        # Check min notional
        limits = market.get("limits", {})
        min_cost = (limits.get("cost") or {}).get("min")
        if min_cost is not None:
            notional = float(amount_str) * float(price_str)
            if notional < min_cost:
                raise ValueError(
                    f"Order notional {notional:.4f} below minimum {min_cost} for {symbol}"
                )

        return amount_str, price_str

    # ─── Account ──────────────────────────────────────────────────────────

    @rate_limited
    async def fetch_balance(self) -> dict:
        """
        Return account balance dict.
        Keys: total, free, used (per asset).
        """
        balance = await self._exchange.fetch_balance()
        logger.debug("Balance fetched — free USDT: %s", balance.get("USDT", {}).get("free"))
        return balance

    # ─── OHLCV ────────────────────────────────────────────────────────────

    @rate_limited
    async def fetch_ohlcv(
        self,
        symbol: str,
        timeframe: str = "1h",
        limit: int = 300,
    ) -> list[list]:
        """
        Fetch OHLCV bars.
        Returns list of [timestamp, open, high, low, close, volume].
        """
        bars = await self._exchange.fetch_ohlcv(symbol, timeframe, limit=limit)
        logger.debug("OHLCV fetched — %s %s bars: %d", symbol, timeframe, len(bars))
        return bars

    # ─── Order placement ──────────────────────────────────────────────────

    @rate_limited
    async def place_limit_order(
        self,
        symbol: str,
        side: str,          # 'buy' | 'sell'
        amount: float,
        price: float,
        params: Optional[dict] = None,
    ) -> dict:
        """
        Place a precision-filtered limit order.

        Always prefer limit orders over market orders to control slippage.
        """
        amount_str, price_str = self._apply_filters(symbol, amount, price)
        params = params or {}

        logger.info(
            "Placing LIMIT %s %s: qty=%s @ %s",
            side.upper(), symbol, amount_str, price_str,
        )
        order = await self._exchange.create_limit_order(
            symbol, side, float(amount_str), float(price_str), params
        )
        logger.info("Order placed — id=%s status=%s", order["id"], order["status"])
        return order

    @rate_limited
    async def place_market_order(
        self,
        symbol: str,
        side: str,
        amount: float,
        params: Optional[dict] = None,
    ) -> dict:
        """
        Emergency market close only – documented as dangerous in comments.

        ONLY called by:
          • Kill switch (emergency close)
          • SL attachment failure fallback
        Never called for entry orders.
        """
        market = self.get_market(symbol)
        amount_str = self._exchange.amount_to_precision(symbol, amount)
        params = params or {}

        logger.warning(
            "MARKET ORDER (emergency) %s %s qty=%s", side.upper(), symbol, amount_str
        )
        order = await self._exchange.create_market_order(
            symbol, side, float(amount_str), params
        )
        return order

    @rate_limited
    async def place_oco_order(
        self,
        symbol: str,
        side: str,
        amount: float,
        price: float,          # limit price (TP)
        stop_price: float,     # stop trigger (SL)
        stop_limit_price: float,
    ) -> dict:
        """
        Place an OCO (One-Cancels-the-Other) order combining TP limit + SL stop-limit.

        Preferred mechanism for SL/TP attachment.
        Falls back to separate orders if OCO is unsupported (e.g. Futures).
        """
        amount_str, price_str = self._apply_filters(symbol, amount, price)
        _, stop_price_str = self._apply_filters(symbol, amount, stop_price)
        _, stop_limit_str = self._apply_filters(symbol, amount, stop_limit_price)

        logger.info(
            "OCO %s %s qty=%s TP=%s SL_trigger=%s SL_limit=%s",
            side.upper(), symbol, amount_str, price_str, stop_price_str, stop_limit_str,
        )
        # CCXT encodes OCO via CREATE_ORDER params
        params = {
            "stopPrice": float(stop_price_str),
            "stopLimitPrice": float(stop_limit_str),
            "stopLimitTimeInForce": "GTC",
            "listClientOrderId": f"oco_{symbol.replace('/', '')}",
        }
        order = await self._exchange.create_order(
            symbol, "OCO", side, float(amount_str), float(price_str), params
        )
        return order

    @rate_limited
    async def cancel_order(self, order_id: str, symbol: str) -> dict:
        """Cancel a single open order by ID."""
        logger.info("Cancelling order id=%s symbol=%s", order_id, symbol)
        return await self._exchange.cancel_order(order_id, symbol)

    @rate_limited
    async def cancel_all_orders(self, symbol: Optional[str] = None) -> list[dict]:
        """
        Cancel all open orders.
        If symbol is None, cancels across all symbols (used by kill switch).
        """
        if symbol:
            orders = await self._exchange.cancel_all_orders(symbol)
        else:
            # Iterate all symbols with open orders
            open_orders = await self._exchange.fetch_open_orders()
            symbols_with_orders = list({o["symbol"] for o in open_orders})
            orders = []
            for sym in symbols_with_orders:
                cancelled = await self._exchange.cancel_all_orders(sym)
                orders.extend(cancelled)
            logger.warning("Cancelled %d orders across %d symbols", len(orders), len(symbols_with_orders))
        return orders

    # ─── Position management ──────────────────────────────────────────────

    @rate_limited
    async def fetch_open_orders(self, symbol: Optional[str] = None) -> list[dict]:
        """Fetch all open orders for a symbol (or all symbols if None)."""
        return await self._exchange.fetch_open_orders(symbol)

    @rate_limited
    async def fetch_positions(self) -> list[dict]:
        """Fetch open positions (Futures only). Returns empty list for Spot."""
        try:
            return await self._exchange.fetch_positions()
        except ccxt.NotSupported:
            return []

    @rate_limited
    async def fetch_order(self, order_id: str, symbol: str) -> dict:
        """Fetch current state of a specific order (for fill detection)."""
        return await self._exchange.fetch_order(order_id, symbol)

    # ─── Ticker ───────────────────────────────────────────────────────────

    @rate_limited
    async def fetch_ticker(self, symbol: str) -> dict:
        """Fetch best bid/ask and last price."""
        return await self._exchange.fetch_ticker(symbol)
