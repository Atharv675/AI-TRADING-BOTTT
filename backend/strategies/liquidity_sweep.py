"""
strategies/liquidity_sweep.py
──────────────────────────────
Phase 2 — Liquidity Sweep Strategy.

Concept
────────
Markets often sweep (false break) above swing highs or below swing lows
to trigger stop-loss orders, before reversing. This strategy enters after
the sweep (fake-out) when price closes back inside the prior range.

Entry conditions (LONG)
────────────────────────
1. Regime: TREND (uptrend continuation after sweep)
2. Price swept below last significant swing low (by ≤ 0.5× ATR)
3. Recovery: close back above the swept level within the same bar
4. ADX > 20 (moderate trend to confirm recovery direction)

SL : Below the sweep wick low (outside attack zone)
TP : 2× SL distance above entry

Short mirror: sweep above swing high, close back below.
"""

from __future__ import annotations

import logging
from typing import Optional

import pandas as pd

from analytics.indicators import adx, atr, swing_highs, swing_lows
from analytics.regime_engine import RegimeResult
from strategies.base import BaseStrategy, Signal

logger = logging.getLogger(__name__)

SWEEP_BUFFER_MULT = 0.5    # Sweep must be within 0.5× ATR of swing level
ADX_MIN           = 20.0
SL_BUFFER_MULT    = 0.3    # SL placed 0.3× ATR beyond sweep low/high
RR_TARGET         = 2.0


class LiquiditySweepStrategy(BaseStrategy):
    """Trades false breakouts (liquidity sweeps) in trending markets."""

    REQUIRED_REGIME = "trend"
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

        adx_val  = adx(df, 14).iloc[-1]
        if adx_val < ADX_MIN:
            return None

        atr_val   = atr(df, 14).iloc[-1]
        close     = df["close"]
        low_series = df["low"]
        high_series = df["high"]

        # Identify last swing low from bars [-30:-1] (exclude current bar)
        lookback = df.iloc[-31:-1]
        sl_mask  = swing_lows(lookback, lookaround=3)
        sh_mask  = swing_highs(lookback, lookaround=3)
        swing_low_prices  = lookback.loc[sl_mask, "low"].values
        swing_high_prices = lookback.loc[sh_mask, "high"].values

        last_bar = df.iloc[-1]

        # ── LONG: sweep below swing low then recover ─────────────────────
        if len(swing_low_prices) >= 1:
            last_swing_low = swing_low_prices[-1]
            swept_below = last_bar["low"] < last_swing_low
            within_buffer = (last_swing_low - last_bar["low"]) <= atr_val * SWEEP_BUFFER_MULT
            recovered = last_bar["close"] > last_swing_low  # Closed back above

            if swept_below and within_buffer and recovered:
                entry = last_bar["close"]
                sl    = last_bar["low"] - atr_val * SL_BUFFER_MULT
                tp    = entry + abs(entry - sl) * RR_TARGET
                rr    = self._calc_rr(entry, sl, tp)

                if rr < self.MIN_RR:
                    return None

                logger.info("LiquiditySweep LONG — %s swept_low=%.4f entry=%.4f rr=%.2f",
                            symbol, last_swing_low, entry, rr)
                return Signal(
                    strategy="LiquiditySweep",
                    symbol=symbol,
                    side="buy",
                    entry=entry,
                    stop_loss=sl,
                    take_profit=tp,
                    rr_ratio=rr,
                    regime=regime.dominant_regime or "trend",
                    timeframe=timeframe,
                )

        # ── SHORT: sweep above swing high then recover ───────────────────
        if len(swing_high_prices) >= 1:
            last_swing_high = swing_high_prices[-1]
            swept_above = last_bar["high"] > last_swing_high
            within_buffer = (last_bar["high"] - last_swing_high) <= atr_val * SWEEP_BUFFER_MULT
            recovered = last_bar["close"] < last_swing_high

            if swept_above and within_buffer and recovered:
                entry = last_bar["close"]
                sl    = last_bar["high"] + atr_val * SL_BUFFER_MULT
                tp    = entry - abs(sl - entry) * RR_TARGET
                rr    = self._calc_rr(entry, sl, tp)

                if rr < self.MIN_RR:
                    return None

                logger.info("LiquiditySweep SHORT — %s swept_high=%.4f entry=%.4f rr=%.2f",
                            symbol, last_swing_high, entry, rr)
                return Signal(
                    strategy="LiquiditySweep",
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
