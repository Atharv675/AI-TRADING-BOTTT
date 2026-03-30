"""
analytics/volatility.py
─────────────────────────
Volatility Ratio normalizer.

Computes Current ATR ÷ 90-day median ATR and applies mandatory
position-size reduction rules:

  Ratio > 2.0  → reduce size by 40%
  Ratio > 1.5  → reduce size by 25%
  Ratio < 0.7  → cap size (prevent over-sizing in unusually low vol)
  Otherwise    → no adjustment (multiplier = 1.0)

Rules are fixed numeric thresholds. No mutation allowed.
"""

from __future__ import annotations

import logging

import pandas as pd

from analytics.indicators import atr

logger = logging.getLogger(__name__)

# ── Hard-coded thresholds (not configurable at runtime) ─────────────────────
HIGH_VOL_EXTREME   = 2.0     # Reduce size by 40 %
HIGH_VOL_ELEVATED  = 1.5     # Reduce size by 25 %
LOW_VOL_CAP        = 0.7     # Cap at base size (do not inflate in quiet market)

MULT_EXTREME       = 0.60    # 40 % reduction → keep 60 %
MULT_ELEVATED      = 0.75    # 25 % reduction → keep 75 %
MULT_CAP           = 1.00    # Low-vol cap keeps size at 100 % (no inflation)


def compute_volatility_ratio(df: pd.DataFrame, atr_period: int = 14) -> float:
    """
    Compute Current ATR ÷ 90-day median ATR.

    Requires at least 90 bars of data.
    Returns 1.0 (neutral) if insufficient data.
    """
    atr_series = atr(df, period=atr_period)

    if len(atr_series) < 91:
        logger.warning("Insufficient bars for 90-day ATR median — using ratio 1.0")
        return 1.0

    current_atr = atr_series.iloc[-1]
    median_90 = atr_series.iloc[-91:-1].median()

    if median_90 == 0:
        return 1.0  # Guard against zero division (e.g. illiquid market)

    ratio = current_atr / median_90
    logger.debug("Volatility ratio: current_atr=%.6f median_90=%.6f ratio=%.3f",
                 current_atr, median_90, ratio)
    return float(ratio)


def size_multiplier(df: pd.DataFrame) -> float:
    """
    Return the position-size multiplier based on volatility ratio.

    Apply this multiplier to calculated position size BEFORE placing order.
    It can only reduce or cap size — never inflate it.

    Example::

        base_size = 1000  # USDT notional
        adjusted  = base_size * size_multiplier(df)
    """
    ratio = compute_volatility_ratio(df)

    if ratio > HIGH_VOL_EXTREME:
        mult = MULT_EXTREME
        logger.info("Vol ratio %.2f > %.1f → size reduced by 40%% (mult=%.2f)",
                    ratio, HIGH_VOL_EXTREME, mult)
    elif ratio > HIGH_VOL_ELEVATED:
        mult = MULT_ELEVATED
        logger.info("Vol ratio %.2f > %.1f → size reduced by 25%% (mult=%.2f)",
                    ratio, HIGH_VOL_ELEVATED, mult)
    elif ratio < LOW_VOL_CAP:
        mult = MULT_CAP
        logger.info("Vol ratio %.2f < %.1f → size capped at 100%% (mult=%.2f)",
                    ratio, LOW_VOL_CAP, mult)
    else:
        mult = 1.0

    return mult
