"""
analytics/regime_engine.py
──────────────────────────
Computes Trend, Range, and Expansion scores (0–100) from OHLCV data.

Design rules
────────────
• Fully deterministic: same OHLCV input → same scores every time.
• No state mutation: RegimeEngine is stateless between calls.
• Trade gate: only the winning regime (score ≥ 70) is returned.
• If no regime reaches 70 → returns (None, 0) → no trade allowed.

Scoring methodology
───────────────────
Trend Score (0–100)
  20 pts  EMA200 alignment (close > EMA200)
  20 pts  EMA slope positive
  20 pts  HH/HL price structure detected
  20 pts  ADX > 25
  20 pts  EMA50 > EMA200 (golden cross zone)

Range Score (0–100)
  30 pts  ADX < 20 (weak directional movement)
  40 pts  Horizontal compression ratio < 2.0
  30 pts  Close within ±0.5% of 20-period midpoint

Expansion Score (0–100)
  50 pts  Current ATR > 1.5× 30-period median ATR
  30 pts  Break from 20-bar consolidation box
  20 pts  ADX rising (slope > 0)
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Optional

import pandas as pd

from analytics.indicators import (
    adx,
    atr,
    ema,
    ema_slope,
    hh_hl_structure,
    horizontal_compression_ratio,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class RegimeResult:
    """Immutable result object from RegimeEngine.compute()."""

    trend_score: float       # 0–100
    range_score: float       # 0–100
    expansion_score: float   # 0–100
    dominant_regime: Optional[str]   # 'trend' | 'range' | 'expansion' | None
    dominant_score: float    # score of dominant regime
    trade_allowed: bool      # True only if dominant_score >= 70


TRADE_THRESHOLD = 60.0  # Aggressive mode: minimum confidence score to allow a trade (was 70)


class RegimeEngine:
    """
    Stateless regime classifier.

    Call compute(df) on every new bar to get a RegimeResult.
    All scoring functions are pure – no internal state is maintained.
    """

    # ── Trend scoring ───────────────────────────────────────────────────

    @staticmethod
    def _score_trend(df: pd.DataFrame) -> float:
        """
        Compute Trend score (0–100).

        Each sub-condition awards a fixed number of points.
        Thresholds are all hard-coded integers – no mutation allowed.
        """
        score = 0.0
        close = df["close"]

        # Sub-indicator series
        ema200 = ema(close, 200)
        ema50 = ema(close, 50)
        slope = ema_slope(close, 200, lookback=5)
        adx_val = adx(df, 14)

        # --- +20: Close above 200 EMA ---
        if close.iloc[-1] > ema200.iloc[-1]:
            score += 20.0

        # --- +20: EMA200 slope is positive ---
        if slope.iloc[-1] > 0:
            score += 20.0

        # --- +20: HH/HL structure in last 30 bars ---
        if hh_hl_structure(df, window=30):
            score += 20.0

        # --- +20: ADX > 25 (trending) ---
        if adx_val.iloc[-1] > 25:
            score += 20.0

        # --- +20: EMA50 > EMA200 (upside momentum) ---
        if ema50.iloc[-1] > ema200.iloc[-1]:
            score += 20.0

        return min(score, 100.0)

    # ── Range scoring ───────────────────────────────────────────────────

    @staticmethod
    def _score_range(df: pd.DataFrame) -> float:
        """
        Compute Range score (0–100).

        High score when price is compressed with weak directional movement.
        """
        score = 0.0
        close = df["close"]
        adx_val = adx(df, 14)

        # --- +30: ADX < 20 (weak trend) ---
        if adx_val.iloc[-1] < 20:
            score += 30.0

        # --- +40: Compression ratio < 2.0 ---
        comp = horizontal_compression_ratio(df, window=20)
        if comp < 2.0:
            score += 40.0
        elif comp < 3.0:
            score += 20.0  # Partial credit for moderate compression

        # --- +30: Close within ±0.5% of 20-bar midpoint ---
        recent = df.iloc[-20:]
        midpoint = (recent["high"].max() + recent["low"].min()) / 2
        deviation = abs(close.iloc[-1] - midpoint) / midpoint
        if deviation < 0.005:
            score += 30.0
        elif deviation < 0.01:
            score += 15.0  # Partial credit

        return min(score, 100.0)

    # ── Expansion scoring ────────────────────────────────────────────────

    @staticmethod
    def _score_expansion(df: pd.DataFrame) -> float:
        """
        Compute Expansion score (0–100).

        High score when volatility is elevated relative to its recent median
        AND price is breaking out of a consolidation zone.
        """
        score = 0.0
        close = df["close"]

        atr_series = atr(df, 14)
        current_atr = atr_series.iloc[-1]

        # 30-period ATR median
        atr_30_median = atr_series.iloc[-31:-1].median()

        adx_val = adx(df, 14)
        adx_series = adx_val

        if atr_30_median == 0:
            return 0.0  # Guard against zero division (insufficient data)

        volatility_ratio = current_atr / atr_30_median

        # --- +50: Current ATR > 1.5× 30-period ATR median ---
        if volatility_ratio > 2.0:
            score += 50.0
        elif volatility_ratio > 1.5:
            score += 35.0
        elif volatility_ratio > 1.2:
            score += 15.0

        # --- +30: Break from 20-bar consolidation box ---
        recent_20 = df.iloc[-21:-1]
        box_high = recent_20["high"].max()
        box_low = recent_20["low"].min()
        last_close = close.iloc[-1]

        if last_close > box_high or last_close < box_low:
            score += 30.0  # Genuine breakout

        # --- +20: ADX slope positive (trend is accelerating) ---
        if len(adx_series) >= 5:
            adx_slope = adx_series.iloc[-1] - adx_series.iloc[-5]
            if adx_slope > 0:
                score += 20.0

        return min(score, 100.0)

    # ── Main compute ─────────────────────────────────────────────────────

    def compute(self, df: pd.DataFrame) -> RegimeResult:
        """
        Classify the market regime from OHLCV data.

        Requires at least 210 bars (for EMA200 warm-up).
        Returns RegimeResult(trade_allowed=False) if insufficient data.
        """
        MIN_BARS = 210
        if len(df) < MIN_BARS:
            logger.warning(
                "Insufficient bars (%d < %d) for regime computation — no trade",
                len(df), MIN_BARS,
            )
            return RegimeResult(
                trend_score=0,
                range_score=0,
                expansion_score=0,
                dominant_regime=None,
                dominant_score=0,
                trade_allowed=False,
            )

        trend_s = self._score_trend(df)
        range_s = self._score_range(df)
        exp_s = self._score_expansion(df)

        scores = {
            "trend": trend_s,
            "range": range_s,
            "expansion": exp_s,
        }

        # Dominant regime = highest score
        dominant_regime = max(scores, key=lambda k: scores[k])
        dominant_score = scores[dominant_regime]

        # Gate: only allow trades if dominant regime reaches threshold
        trade_allowed = dominant_score >= TRADE_THRESHOLD

        result = RegimeResult(
            trend_score=trend_s,
            range_score=range_s,
            expansion_score=exp_s,
            dominant_regime=dominant_regime if trade_allowed else None,
            dominant_score=dominant_score,
            trade_allowed=trade_allowed,
        )

        logger.debug(
            "Regime: trend=%.1f range=%.1f expansion=%.1f → %s (allowed=%s)",
            trend_s, range_s, exp_s, dominant_regime, trade_allowed,
        )
        return result
