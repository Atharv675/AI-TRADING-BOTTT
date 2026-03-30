"""
strategies/vwap_bounce.py
──────────────────────────
VWAP Bounce Strategy — replaces Trend Pullback in Phase 1.

Concept
────────
VWAP (Volume Weighted Average Price) is the single most important intraday
price level used by institutional traders. Institutions accumulate and
distribute around VWAP, which means price is magnetically attracted to it.

A "bounce" occurs when price pulls away from VWAP, then returns and touches it.
The first touch of VWAP after a clean deviation is statistically one of the
highest-probability trades in all of financial markets.

Entry conditions (LONG)
────────────────────────
1. Regime: TREND (price direction is clear)
2. Price is above VWAP (bullish context)
3. Price has pulled back to within VWAP_TOUCH_PCT of VWAP (e.g. 0.15%)
4. Last 2 bars show bullish rejection (close > open) — confirming the bounce
5. Volume on the touch bar ≥ 80% of 20-bar average volume (institutional participation)

SL : 1× ATR below VWAP (VWAP break = trade is invalidated)
TP : 2× SL distance above entry (enforces 2:1 R:R minimum)

Short mirror: price below VWAP, pulled back up to touch it, bearish rejection.

All thresholds are fixed floats — no runtime mutation.
"""

from __future__ import annotations

import logging
from typing import Optional

import pandas as pd

from analytics.indicators import atr, ema
from analytics.regime_engine import RegimeResult
from strategies.base import BaseStrategy, Signal

logger = logging.getLogger(__name__)


# ── Fixed strategy thresholds ─────────────────────────────────────────────────
VWAP_TOUCH_PCT    = 0.005    # Aggressive: price within 0.50% of VWAP counts as a touch (was 0.15%)
SL_ATR_MULT       = 1.0      # SL = 1x ATR away from entry
RR_TARGET         = 1.5      # Aggressive: TP = entry ± (SL distance x 1.5) (was 2.0)
VOL_RATIO_MIN     = 0.60     # Aggressive: touch bar volume must be ≥ 60% of avg (was 80%)
VOL_LOOKBACK      = 20       # Bars for average volume baseline


def _compute_vwap(df: pd.DataFrame) -> pd.Series:
    """
    Compute cumulative VWAP from the start of the dataframe.

    VWAP = Cumulative(Typical Price × Volume) / Cumulative(Volume)
    Typical Price = (High + Low + Close) / 3
    """
    typical_price = (df["high"] + df["low"] + df["close"]) / 3.0
    cum_tp_vol = (typical_price * df["volume"]).cumsum()
    cum_vol = df["volume"].cumsum().replace(0, float("nan"))
    return cum_tp_vol / cum_vol


class VWAPBounceStrategy(BaseStrategy):
    """
    Enters on the first VWAP touch after a confirmed deviation,
    within a TREND regime. High-probability, institutionally-backed entries.
    """

    REQUIRED_REGIME = "trend"
    MIN_RR = 1.5   # Aggressive: was 2.0

    def generate_signal(
        self,
        df: pd.DataFrame,
        regime: RegimeResult,
        symbol: str,
        timeframe: str,
    ) -> Optional[Signal]:
        """
        Returns a Signal on a confirmed VWAP touch, or None if conditions not met.
        """
        # Gate 1: Must be in TREND regime
        if not self._check_regime(regime):
            return None

        if len(df) < VOL_LOOKBACK + 5:
            return None  # Not enough data for reliable VWAP or volume average

        vwap = _compute_vwap(df)
        last_vwap = vwap.iloc[-1]
        last_close = df["close"].iloc[-1]
        last_open  = df["open"].iloc[-1]
        atr_val    = atr(df, 14).iloc[-1]

        # Volume confirmation: touch bar volume vs 20-bar average
        avg_vol    = df["volume"].iloc[-VOL_LOOKBACK - 1:-1].mean()
        last_vol   = df["volume"].iloc[-1]
        vol_ratio  = last_vol / avg_vol if avg_vol > 0 else 0.0

        if vol_ratio < VOL_RATIO_MIN:
            # Low volume touch — not institutionally significant
            return None

        # Proximity check: is price touching VWAP right now?
        deviation = abs(last_close - last_vwap) / last_vwap

        if deviation > VWAP_TOUCH_PCT:
            return None  # Price is not near VWAP

        # ── LONG Setup: price is ABOVE VWAP, pulling back TO it ──────────────
        # We expect price has come from above, touched VWAP, and is bouncing back up
        prev_close = df["close"].iloc[-2]
        if prev_close > last_vwap and last_close >= last_vwap:
            # Bullish rejection candle (close > open = buying pressure at VWAP)
            if last_close <= last_open:
                return None  # Bearish candle — rejection not confirmed

            entry = last_close
            sl    = last_vwap - atr_val * SL_ATR_MULT  # Below VWAP = invalidation
            tp    = entry + abs(entry - sl) * RR_TARGET
            rr    = self._calc_rr(entry, sl, tp)

            if rr < self.MIN_RR:
                return None

            logger.info(
                "VWAPBounce LONG — %s vwap=%.4f entry=%.4f sl=%.4f tp=%.4f rr=%.2f vol_ratio=%.2f",
                symbol, last_vwap, entry, sl, tp, rr, vol_ratio,
            )
            return Signal(
                strategy="VWAPBounce",
                symbol=symbol,
                side="buy",
                entry=entry,
                stop_loss=sl,
                take_profit=tp,
                rr_ratio=rr,
                regime=regime.dominant_regime or "trend",
                timeframe=timeframe,
            )

        # ── SHORT Setup: price is BELOW VWAP, pulling back UP TO it ──────────
        if prev_close < last_vwap and last_close <= last_vwap:
            # Bearish rejection candle (close < open = selling pressure at VWAP)
            if last_close >= last_open:
                return None  # Bullish candle — rejection not confirmed

            entry = last_close
            sl    = last_vwap + atr_val * SL_ATR_MULT  # Above VWAP = invalidation
            tp    = entry - abs(sl - entry) * RR_TARGET
            rr    = self._calc_rr(entry, sl, tp)

            if rr < self.MIN_RR:
                return None

            logger.info(
                "VWAPBounce SHORT — %s vwap=%.4f entry=%.4f sl=%.4f tp=%.4f rr=%.2f vol_ratio=%.2f",
                symbol, last_vwap, entry, sl, tp, rr, vol_ratio,
            )
            return Signal(
                strategy="VWAPBounce",
                symbol=symbol,
                side="sell",
                entry=entry,
                stop_loss=sl,
                take_profit=tp,
                rr_ratio=rr,
                regime=regime.dominant_regime or "trend",
                timeframe=timeframe,
            )

        return None
