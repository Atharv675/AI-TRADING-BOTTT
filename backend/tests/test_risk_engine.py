"""
tests/test_risk_engine.py
─────────────────────────
Unit tests for the Risk Engine.

Tests all 10 blocking rules + circuit breaker logic.
"""

import pytest
from unittest.mock import MagicMock

from risk.risk_engine import RiskEngine, MAX_DAILY_LOSS_PCT, MAX_DRAWDOWN_PCT, MAX_CONSECUTIVE_LOSSES
from strategies.base import Signal


def _make_signal(rr: float = 2.0, symbol: str = "BTC/USDT") -> Signal:
    return Signal(
        strategy="TrendPullback",
        symbol=symbol,
        side="buy",
        entry=30000.0,
        stop_loss=29700.0,
        take_profit=30600.0,
        rr_ratio=rr,
        regime="trend",
        timeframe="1h",
    )


class TestRiskEngine:

    def test_initial_trade_approved(self):
        """Fresh engine with no prior losses should approve a good trade."""
        engine = RiskEngine(initial_equity=10_000)
        signal = _make_signal(rr=2.0)
        decision = engine.evaluate(signal, active_capital=10_000, risk_multiplier=1.0,
                                   bid=29999, ask=30001)
        assert decision.approved is True
        assert decision.effective_risk_pct == pytest.approx(0.01)

    def test_daily_loss_limit_blocks_trade(self):
        """After daily loss ≥ 3%, all new trades must be blocked."""
        engine = RiskEngine(initial_equity=10_000)
        # Simulate 3% daily loss
        engine._state.daily_loss_pct = 0.031
        signal = _make_signal()
        decision = engine.evaluate(signal, 10_000, 1.0, 29999, 30001)
        assert decision.approved is False
        assert "Daily loss" in decision.reason

    def test_consecutive_losses_blocks_trade(self):
        """≥5 consecutive losses must block new trades."""
        engine = RiskEngine(initial_equity=10_000)
        engine._state.consecutive_losses = MAX_CONSECUTIVE_LOSSES
        decision = engine.evaluate(_make_signal(), 10_000, 1.0, 29999, 30001)
        assert decision.approved is False
        assert "Consecutive" in decision.reason

    def test_max_drawdown_triggers_circuit_breaker(self):
        """Drawdown ≥ 12% must trigger circuit breaker and block trade."""
        engine = RiskEngine(initial_equity=10_000)
        engine._state.equity_peak = 10_000
        engine._state.current_equity = 8_700   # 13% drawdown
        decision = engine.evaluate(_make_signal(), 10_000, 1.0, 29999, 30001)
        assert decision.approved is False
        assert engine._state.circuit_breaker_active is True

    def test_spread_too_wide_blocks_trade(self):
        """Spread > 0.1% of mid should block trade."""
        engine = RiskEngine(initial_equity=10_000)
        # Spread = (30050 - 29950) / 30000 = 0.33% > 0.1%
        decision = engine.evaluate(_make_signal(), 10_000, 1.0, bid=29950, ask=30050)
        assert decision.approved is False
        assert "Spread" in decision.reason

    def test_low_rr_blocks_trade(self):
        """R:R < 1.5 must be blocked regardless of regime."""
        engine = RiskEngine(initial_equity=10_000)
        signal = _make_signal(rr=1.2)
        decision = engine.evaluate(signal, 10_000, 1.0, 29999, 30001)
        assert decision.approved is False
        assert "R:R" in decision.reason

    def test_circuit_breaker_blocks_all_trades(self):
        """Once circuit breaker is active, ALL trades blocked until manual reset."""
        engine = RiskEngine(initial_equity=10_000)
        engine._state.circuit_breaker_active = True
        decision = engine.evaluate(_make_signal(), 10_000, 1.0, 29999, 30001)
        assert decision.approved is False
        assert "Circuit breaker" in decision.reason

    def test_manual_reactivation_clears_circuit_breaker(self):
        """Operator manual reactivation must reset circuit breaker and consecutive losses."""
        engine = RiskEngine(initial_equity=10_000)
        engine._state.circuit_breaker_active = True
        engine._state.consecutive_losses = 5
        engine.manually_reactivate()
        assert engine._state.circuit_breaker_active is False
        assert engine._state.consecutive_losses == 0

    def test_max_daily_trades_blocks(self):
        """After 8 total daily trades, new trades must be blocked."""
        engine = RiskEngine(initial_equity=10_000)
        engine._state.daily_trades = 8
        decision = engine.evaluate(_make_signal(), 10_000, 1.0, 29999, 30001)
        assert decision.approved is False
        assert "Daily trade count" in decision.reason

    def test_max_asset_trades_blocks(self):
        """After 3 trades on the same asset today, block further trades on that asset."""
        engine = RiskEngine(initial_equity=10_000)
        engine._state.asset_trade_counts["BTC/USDT"] = 3
        decision = engine.evaluate(_make_signal(symbol="BTC/USDT"), 10_000, 1.0, 29999, 30001)
        assert decision.approved is False
        assert "BTC/USDT" in decision.reason

    def test_risk_slider_multiplier_applied(self):
        """Effective risk = 1% × slider multiplier."""
        engine = RiskEngine(initial_equity=10_000)
        decision = engine.evaluate(_make_signal(), 10_000, 0.5, 29999, 30001)
        assert decision.approved is True
        assert decision.effective_risk_pct == pytest.approx(0.005)

    def test_open_risk_accumulates_and_blocks(self):
        """Sum of open risks approaching 4% caps should block new trades."""
        engine = RiskEngine(initial_equity=10_000)
        engine._state.open_risk_pct = 0.038   # 3.8% already open
        # New 1% trade would push to 4.8% > 4% max
        decision = engine.evaluate(_make_signal(), 10_000, 1.0, 29999, 30001)
        assert decision.approved is False
        assert "Simultaneous risk" in decision.reason
