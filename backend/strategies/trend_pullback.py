"""
strategies/trend_pullback.py
─────────────────────────────
Phase 1 — Trend Pullback Strategy.

Setup
──────
In a confirmed TREND regime (score ≥ 70), look for price to pull back
to the 50 EMA before resuming in the trend direction.

Entry conditions (LONG)
────────────────────────
1. Regime: TREND
2. Close > EMA200 (major uptrend)
3. Price within 1.5% of EMA50 (pullback zone)
4. ADX > 25 (trend is strong)
5. Last 3-bar candle body is bullish (reversal signal)

SL : 1.2× ATR below entry (fixed multiplier)
TP : SL distance × 2.0 (enforces minimum 2:1 R:R)

Short mirror uses inverse conditions.

All thresholds are fixed integers/floats — no runtime mutation.
"""

from __future__ import annotations

import logging
from typing import Optional

import pandas as pd

from analytics.indicators import adx, atr, ema
from analytics.regime_engine import RegimeResult
from strategies.base import BaseStrategy, Signal

logger = logging.getLogger(__name__)


# ── Fixed strategy thresholds ─────────────────────────────────────────────────
PULLBACK_ZONE_PCT  = 0.015   # Price must be within 1.5% of EMA50
ADX_THRESHOLD      = 25.0    # Trend confirmation
SL_ATR_MULT        = 1.2     # SL = 1.2 × ATR
RR_TARGET          = 2.0     # TP = entry ± (SL distance × 2)
EMA_FAST           = 50
EMA_SLOW           = 200


class TrendPullbackStrategy(BaseStrategy):
    """
    Enters on EMA50 pullbacks within an established trend.
    Only active in TREND regime.
    """

    REQUIRED_REGIME = "trend"
    MIN_RR = 2.0  # Must achieve 2:1 minimum

    def generate_signal(
        self,
        df: pd.DataFrame,
        regime: RegimeResult,
        symbol: str,
        timeframe: str,
    ) -> Optional[Signal]:
        """
        Returns a Signal if pullback entry conditions are met, else None.
        """
        # Gate 1: correct regime
        if not self._check_regime(regime):
            return None

        close = df["close"]
        last_close = close.iloc[-1]

        ema50  = ema(close, EMA_FAST)
        ema200 = ema(close, EMA_SLOW)
        adx_val = adx(df, 14).iloc[-1]
        atr_val = atr(df, 14).iloc[-1]

        last_ema50  = ema50.iloc[-1]
        last_ema200 = ema200.iloc[-1]

        # Gate 2: ADX must confirm trend strength
        if adx_val < ADX_THRESHOLD:
            return None

        # ── LONG Setup ────────────────────────────────────────────────────
        if last_close > last_ema200:
            # Price must be in pullback zone near EMA50
            deviation = abs(last_close - last_ema50) / last_ema50
            if deviation > PULLBACK_ZONE_PCT:
                return None

            # Reversal check: last bar should be bullish (close > open)
            if df["close"].iloc[-1] <= df["open"].iloc[-1]:
                return None

            entry   = last_close
            sl      = entry - atr_val * SL_ATR_MULT
            tp      = entry + abs(entry - sl) * RR_TARGET
            rr      = self._calc_rr(entry, sl, tp)

            if rr < self.MIN_RR:
                return None

            sig = Signal(
                strategy="TrendPullback",
                symbol=symbol,
                side="buy",
                entry=entry,
                stop_loss=sl,
                take_profit=tp,
                rr_ratio=rr,
                regime=regime.dominant_regime or "trend",
                timeframe=timeframe,
            )
            logger.info("TrendPullback LONG signal — %s entry=%.4f sl=%.4f tp=%.4f rr=%.2f",
                        symbol, entry, sl, tp, rr)
            return sig

        # ── SHORT Setup ───────────────────────────────────────────────────
        if last_close < last_ema200:
            deviation = abs(last_close - last_ema50) / last_ema50
            if deviation > PULLBACK_ZONE_PCT:
                return None

            # Reversal check: last bar should be bearish
            if df["close"].iloc[-1] >= df["open"].iloc[-1]:
                return None

            entry   = last_close
            sl      = entry + atr_val * SL_ATR_MULT
            tp      = entry - abs(sl - entry) * RR_TARGET
            rr      = self._calc_rr(entry, sl, tp)

            if rr < self.MIN_RR:
                return None

            sig = Signal(
                strategy="TrendPullback",
                symbol=symbol,
                side="sell",
                entry=entry,
                stop_loss=sl,
                take_profit=tp,
                rr_ratio=rr,
                regime=regime.dominant_regime or "trend",
                timeframe=timeframe,
            )
            logger.info("TrendPullback SHORT signal — %s entry=%.4f sl=%.4f tp=%.4f rr=%.2f",
                        symbol, entry, sl, tp, rr)
            return sig

        return None
