"""
strategies/order_flow_imbalance.py
────────────────────────────────────
Phase 3 — Order Flow Imbalance Strategy (Crypto-only).

Concept
────────
Order flow imbalance occurs when buying volume significantly dominates
selling volume (or vice versa) across multiple consecutive bars. This
reveals institutional accumulation / distribution that precedes a move.

Proxy metric (without L2 book): Delta = (Close - Low) / (High - Low)
  • Delta ≈ 1.0 → buyers dominated the bar (bullish pressure)
  • Delta ≈ 0.0 → sellers dominated the bar (bearish pressure)

Entry conditions (LONG)
────────────────────────
1. Regime: TREND or EXPANSION
2. Average Delta over last 5 bars > 0.70 (strong buy pressure)
3. ADX > 25
4. Volume rising over last 3 bars (absorption confirmation)

SL: 1.0× ATR below entry
TP: 1.8× SL distance above entry
"""

from __future__ import annotations

import logging
from typing import Optional

import pandas as pd

from analytics.indicators import adx, atr
from analytics.regime_engine import RegimeResult
from strategies.base import BaseStrategy, Signal

logger = logging.getLogger(__name__)

OFI_LOOKBACK     = 5       # Bars to average order flow delta over
DELTA_BUY_MIN    = 0.60    # Aggressive: min avg delta for buy signal (was 0.70)
DELTA_SELL_MAX   = 0.40    # Aggressive: max avg delta for sell signal (was 0.30)
ADX_THRESHOLD    = 20.0    # Aggressive: accept lower-trend markets (was 25)
SL_ATR_MULT      = 1.0
RR_TARGET        = 1.5     # Aggressive: relax profit target (was 1.8)
MAX_SL_PCT       = 0.025   # Hard cap: SL can never be more than 2.5% from entry
                            # Prevents inflated ATR on Testnet triggering PERCENT_PRICE_BY_SIDE filter


def _compute_delta(df: pd.DataFrame, n: int) -> float:
    """
    Compute average Candlestick Delta over last n bars.

    Delta = (close - low) / (high - low)  [0..1]
    Returns 0.5 if high == low (doji).
    """
    recent = df.iloc[-n:]
    hl = recent["high"] - recent["low"]
    cl = recent["close"] - recent["low"]
    delta_series = cl / hl.replace(0, float("nan"))
    return float(delta_series.mean())


def _volume_rising(df: pd.DataFrame, n: int = 3) -> bool:
    """Return True if volume is monotonically rising over last n bars."""
    vols = df["volume"].iloc[-n:].values
    return all(vols[i] < vols[i + 1] for i in range(len(vols) - 1))


class OrderFlowImbalanceStrategy(BaseStrategy):
    """
    Crypto-only strategy entering on confirmed order-flow dominance.
    Only active in TREND or EXPANSION regime.
    """

    # Can fire in either trending or expanding market
    REQUIRED_REGIME = "trend"   # Also checked in selector for expansion
    MIN_RR = 1.5   # Aggressive: was 1.8

    def generate_signal(
        self,
        df: pd.DataFrame,
        regime: RegimeResult,
        symbol: str,
        timeframe: str,
    ) -> Optional[Signal]:

        # Accept both trend and expansion regimes
        if not regime.trade_allowed or regime.dominant_regime not in ("trend", "expansion"):
            return None

        adx_val = adx(df, 14).iloc[-1]
        if adx_val < ADX_THRESHOLD:
            return None

        atr_val = atr(df, 14).iloc[-1]
        avg_delta = _compute_delta(df, OFI_LOOKBACK)
        entry = df["close"].iloc[-1]

        # ── LONG: buy-side dominance ─────────────────────────────────────
        if avg_delta > DELTA_BUY_MIN and _volume_rising(df):
            raw_sl_dist = atr_val * SL_ATR_MULT
            # Cap SL distance at MAX_SL_PCT of entry to satisfy exchange price filters
            sl_dist = min(raw_sl_dist, entry * MAX_SL_PCT)
            sl  = entry - sl_dist
            tp  = entry + sl_dist * RR_TARGET
            rr  = self._calc_rr(entry, sl, tp)

            if rr < self.MIN_RR:
                return None

            logger.info("OFI LONG — %s avg_delta=%.3f adx=%.1f rr=%.2f sl_dist=%.4f (atr=%.4f cap=%.4f)",
                        symbol, avg_delta, adx_val, rr, sl_dist, raw_sl_dist, entry * MAX_SL_PCT)
            return Signal(
                strategy="OrderFlowImbalance",
                symbol=symbol,
                side="buy",
                entry=entry,
                stop_loss=sl,
                take_profit=tp,
                rr_ratio=rr,
                regime=regime.dominant_regime or "trend",
                timeframe=timeframe,
            )

        # ── SHORT: sell-side dominance ────────────────────────────────────
        if avg_delta < DELTA_SELL_MAX and _volume_rising(df):
            raw_sl_dist = atr_val * SL_ATR_MULT
            # Cap SL distance at MAX_SL_PCT of entry to satisfy exchange price filters
            sl_dist = min(raw_sl_dist, entry * MAX_SL_PCT)
            sl  = entry + sl_dist
            tp  = entry - sl_dist * RR_TARGET
            rr  = self._calc_rr(entry, sl, tp)

            if rr < self.MIN_RR:
                return None

            logger.info("OFI SHORT — %s avg_delta=%.3f adx=%.1f rr=%.2f sl_dist=%.4f (atr=%.4f cap=%.4f)",
                        symbol, avg_delta, adx_val, rr, sl_dist, raw_sl_dist, entry * MAX_SL_PCT)
            return Signal(
                strategy="OrderFlowImbalance",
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
