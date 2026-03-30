"""
strategies/breakout_expansion.py
─────────────────────────────────
Phase 3 — Breakout Expansion Strategy.

Setup
──────
In an EXPANSION regime (ATR spike + price breaking from consolidation),
enter in the direction of the breakout with momentum confirmation.

Entry conditions (LONG)
────────────────────────
1. Regime: EXPANSION (score ≥ 70)
2. Current ATR > 1.5× 30-period median ATR
3. Close breaks above 20-bar consolidation box high
4. Volume on breakout bar ≥ 1.5× 20-bar average volume
5. ADX rising (current > 5-bar-ago)

SL: Inside consolidation box (just below box high → now support)
TP: Entry + 2.5× ATR (momentum continuation target)
"""

from __future__ import annotations

import logging
from typing import Optional

import pandas as pd

from analytics.indicators import adx, atr
from analytics.regime_engine import RegimeResult
from strategies.base import BaseStrategy, Signal

logger = logging.getLogger(__name__)

VOL_RATIO_MIN     = 1.5     # Breakout bar volume vs. 20 bar avg
ATR_RATIO_MIN     = 1.5     # Current ATR / 30-period ATR median
SL_BOX_BUFFER     = 0.2     # SL buffer as fraction of box size
TP_ATR_MULT       = 2.5     # TP distance in ATR multiples from entry


class BreakoutExpansionStrategy(BaseStrategy):
    """Enters breakouts from consolidation in EXPANSION regime."""

    REQUIRED_REGIME = "expansion"
    MIN_RR = 2.0

    def generate_signal(
        self,
        df: pd.DataFrame,
        regime: RegimeResult,
        symbol: str,
        timeframe: str,
    ) -> Optional[Signal]:

        if not self._check_regime(regime):
            return None

        atr_series = atr(df, 14)
        current_atr = atr_series.iloc[-1]
        median_30_atr = atr_series.iloc[-31:-1].median()

        # Gate: volatility must be elevated
        if median_30_atr == 0 or (current_atr / median_30_atr) < ATR_RATIO_MIN:
            return None

        # Consolidation box from last 20 bars (excluding current)
        box = df.iloc[-21:-1]
        box_high = box["high"].max()
        box_low  = box["low"].min()
        box_size = box_high - box_low

        last_bar = df.iloc[-1]
        close    = last_bar["close"]

        # Volume confirmation
        avg_vol_20 = df["volume"].iloc[-21:-1].mean()
        current_vol = last_bar["volume"]
        vol_ok = (avg_vol_20 > 0) and (current_vol >= avg_vol_20 * VOL_RATIO_MIN)

        # ADX must be rising
        adx_series = adx(df, 14)
        adx_rising = adx_series.iloc[-1] > adx_series.iloc[-5]

        # ── LONG: close above box high ─────────────────────────────────
        if close > box_high and vol_ok and adx_rising:
            entry = close
            sl    = box_high - box_size * SL_BOX_BUFFER  # Inside box (now support)
            tp    = entry + current_atr * TP_ATR_MULT
            rr    = self._calc_rr(entry, sl, tp)

            if rr < self.MIN_RR:
                return None

            logger.info("BreakoutExpansion LONG — %s box_high=%.4f entry=%.4f rr=%.2f",
                        symbol, box_high, entry, rr)
            return Signal(
                strategy="BreakoutExpansion",
                symbol=symbol,
                side="buy",
                entry=entry,
                stop_loss=sl,
                take_profit=tp,
                rr_ratio=rr,
                regime="expansion",
                timeframe=timeframe,
            )

        # ── SHORT: close below box low ─────────────────────────────────
        if close < box_low and vol_ok and adx_rising:
            entry = close
            sl    = box_low + box_size * SL_BOX_BUFFER  # Inside box (now resistance)
            tp    = entry - current_atr * TP_ATR_MULT
            rr    = self._calc_rr(entry, sl, tp)

            if rr < self.MIN_RR:
                return None

            logger.info("BreakoutExpansion SHORT — %s box_low=%.4f entry=%.4f rr=%.2f",
                        symbol, box_low, entry, rr)
            return Signal(
                strategy="BreakoutExpansion",
                symbol=symbol,
                side="sell",
                entry=entry,
                stop_loss=sl,
                take_profit=tp,
                rr_ratio=rr,
                regime="expansion",
                timeframe=timeframe,
            )

        return None
