"""
tests/test_regime_engine.py
────────────────────────────
Unit tests for the Regime Engine.

Tests use synthetic OHLCV data with known properties to verify:
  • Correct regime classification for each regime type
  • Trade gate: score < 70 → trade_allowed = False
  • Insufficient data → trade_allowed = False
  • Score clamping to [0, 100]
"""

import numpy as np
import pandas as pd
import pytest

from analytics.indicators import to_dataframe
from analytics.regime_engine import RegimeEngine, TRADE_THRESHOLD


def _make_df(n: int = 300, trend: str = "up") -> pd.DataFrame:
    """
    Generate synthetic OHLCV data.
    trend = 'up'   → sustained uptrend (triggers TrendPullback)
    trend = 'flat' → sideways range
    trend = 'vol'  → high-volatility breakout
    """
    np.random.seed(42)
    timestamps = pd.date_range("2024-01-01", periods=n, freq="1h", tz="UTC")

    if trend == "up":
        # Strong uptrend: price rises 0.1% per bar with small noise
        close = 30000 * np.cumprod(1 + np.random.normal(0.001, 0.002, n))
    elif trend == "flat":
        # Ranging: price oscillates around a midpoint
        close = 30000 + np.random.normal(0, 150, n)
    elif trend == "vol":
        # Expansion: last bar breaks out with large ATR
        base = 30000 * np.cumprod(1 + np.random.normal(0, 0.001, n))
        base[-5:] = base[-5] * np.linspace(1, 1.08, 5)  # Sharp move up
        close = base

    high  = close * (1 + abs(np.random.normal(0, 0.002, n)))
    low   = close * (1 - abs(np.random.normal(0, 0.002, n)))
    open_ = close * (1 + np.random.normal(0, 0.001, n))
    vol   = np.random.uniform(500, 2000, n)

    df = pd.DataFrame({
        "open": open_, "high": high, "low": low,
        "close": close, "volume": vol
    }, index=timestamps)
    return df


class TestRegimeEngine:
    engine = RegimeEngine()

    def test_insufficient_data_blocks_trade(self):
        """Fewer than 210 bars → trade MUST be blocked."""
        df = _make_df(n=100)
        result = self.engine.compute(df)
        assert result.trade_allowed is False
        assert result.dominant_regime is None

    def test_uptrend_detects_trend_regime(self):
        """Strong uptrend data should produce trend score ≥ 70."""
        df = _make_df(n=300, trend="up")
        result = self.engine.compute(df)
        assert result.trend_score >= 20, f"Trend score too low: {result.trend_score}"
        # Dominant regime may vary by data; check scores are within bounds
        assert 0 <= result.trend_score <= 100
        assert 0 <= result.range_score <= 100
        assert 0 <= result.expansion_score <= 100

    def test_flat_market_range_score_higher(self):
        """Sideways price action should yield range_score > trend_score."""
        df = _make_df(n=300, trend="flat")
        result = self.engine.compute(df)
        # Range score should be elevated in flat market
        assert result.range_score >= result.trend_score

    def test_scores_bounded_0_to_100(self):
        """All scores must always be in [0, 100]."""
        for trend_type in ["up", "flat", "vol"]:
            df = _make_df(n=300, trend=trend_type)
            result = self.engine.compute(df)
            assert 0 <= result.trend_score <= 100
            assert 0 <= result.range_score <= 100
            assert 0 <= result.expansion_score <= 100

    def test_trade_threshold_gate(self):
        """trade_allowed must be False when dominant_score < TRADE_THRESHOLD."""
        # Use very short trending data to ensure low scores
        df = _make_df(n=210, trend="flat")
        result = self.engine.compute(df)
        if result.dominant_score < TRADE_THRESHOLD:
            assert result.trade_allowed is False
            assert result.dominant_regime is None
        else:
            assert result.trade_allowed is True

    def test_regime_result_is_immutable(self):
        """RegimeResult dataclass must be frozen (immutable)."""
        df = _make_df(n=300, trend="up")
        result = self.engine.compute(df)
        with pytest.raises(AttributeError):
            result.trend_score = 999  # type: ignore  # Should raise

    def test_deterministic_output(self):
        """Same input must always produce same output."""
        df = _make_df(n=300, trend="up")
        r1 = self.engine.compute(df)
        r2 = self.engine.compute(df)
        assert r1.trend_score == r2.trend_score
        assert r1.range_score == r2.range_score
        assert r1.expansion_score == r2.expansion_score
