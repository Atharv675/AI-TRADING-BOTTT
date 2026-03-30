"""
strategies/range_reversion.py
──────────────────────────────
Phase 1 — Range Reversion Strategy.

Setup
──────
In a confirmed RANGE regime, buy near the bottom of the range and
sell near the top, expecting mean-reversion.

Entry conditions (LONG)
────────────────────────
1. Regime: RANGE
2. ADX < 20 (weak trend)
3. Price near 20-bar range low (within 0.8% buffer)
4. RSI < 35 (oversold)

SL : 0.8× ATR below entry
TP : Midpoint of 20-bar range (natural mean-reversion target)

Short mirror uses top-of-range / RSI > 65 conditions.

All thresholds are fixed — no runtime mutation.
"""

from __future__ import annotations

import logging
from typing import Optional

import pandas as pd

from analytics.indicators import adx, atr, ema
from analytics.regime_engine import RegimeResult
from strategies.base import BaseStrategy, Signal

logger = logging.getLogger(__name__)


# ── Fixed thresholds ──────────────────────────────────────────────────────────
RANGE_BUFFER_PCT  = 0.008    # Must be within 0.8% of range extremes
ADX_MAX           = 20.0     # Range confirmation: weak trend
RSI_OVERSOLD      = 35.0
RSI_OVERBOUGHT    = 65.0
SL_ATR_MULT       = 0.8
RSI_PERIOD        = 14


def _rsi(close: pd.Series, period: int = 14) -> pd.Series:
    """Classic Wilder RSI via ewm."""
    delta = close.diff()
    gain = delta.clip(lower=0).ewm(alpha=1 / period, adjust=False).mean()
    loss = (-delta.clip(upper=0)).ewm(alpha=1 / period, adjust=False).mean()
    rs = gain / (loss + 1e-9)
    return 100 - (100 / (1 + rs))


class RangeReversionStrategy(BaseStrategy):
    """
    Fades extremes of a trading range.
    Only active in RANGE regime.
    """

    REQUIRED_REGIME = "range"
    MIN_RR = 1.5

    def generate_signal(
        self,
        df: pd.DataFrame,
        regime: RegimeResult,
        symbol: str,
        timeframe: str,
    ) -> Optional[Signal]:

        if not self._check_regime(regime):
            return None

        close  = df["close"]
        adx_val = adx(df, 14).iloc[-1]
        atr_val = atr(df, 14).iloc[-1]
        rsi_val = _rsi(close, RSI_PERIOD).iloc[-1]
        last_close = close.iloc[-1]

        # Gate: ADX must confirm ranging conditions
        if adx_val >= ADX_MAX:
            return None

        # Identify 20-bar range boundaries
        recent = df.iloc[-20:]
        range_high = recent["high"].max()
        range_low  = recent["low"].min()
        midpoint   = (range_high + range_low) / 2

        # ── LONG: near range low + oversold ─────────────────────────────
        if rsi_val < RSI_OVERSOLD:
            near_low = abs(last_close - range_low) / range_low <= RANGE_BUFFER_PCT
            if not near_low:
                return None

            entry = last_close
            sl    = entry - atr_val * SL_ATR_MULT
            tp    = midpoint  # Target: midpoint of range

            rr = self._calc_rr(entry, sl, tp)
            if rr < self.MIN_RR:
                return None

            sig = Signal(
                strategy="RangeReversion",
                symbol=symbol,
                side="buy",
                entry=entry,
                stop_loss=sl,
                take_profit=tp,
                rr_ratio=rr,
                regime=regime.dominant_regime or "range",
                timeframe=timeframe,
            )
            logger.info("RangeReversion LONG — %s rsi=%.1f entry=%.4f rr=%.2f",
                        symbol, rsi_val, entry, rr)
            return sig

        # ── SHORT: near range high + overbought ──────────────────────────
        if rsi_val > RSI_OVERBOUGHT:
            near_high = abs(last_close - range_high) / range_high <= RANGE_BUFFER_PCT
            if not near_high:
                return None

            entry = last_close
            sl    = entry + atr_val * SL_ATR_MULT
            tp    = midpoint

            rr = self._calc_rr(entry, sl, tp)
            if rr < self.MIN_RR:
                return None

            sig = Signal(
                strategy="RangeReversion",
                symbol=symbol,
                side="sell",
                entry=entry,
                stop_loss=sl,
                take_profit=tp,
                rr_ratio=rr,
                regime=regime.dominant_regime or "range",
                timeframe=timeframe,
            )
            logger.info("RangeReversion SHORT — %s rsi=%.1f entry=%.4f rr=%.2f",
                        symbol, rsi_val, entry, rr)
            return sig

        return None
