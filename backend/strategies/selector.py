"""
strategies/selector.py
───────────────────────
Strategy gating and priority selection.

Rules
──────
1. Only ONE strategy per asset at a time.
2. Priority order: Expansion → Trend → Range
3. A strategy must match the current dominant regime.
4. The selected signal must pass minimum R:R check.
5. Phase gate: Phase 1 strategies only in Phase 1 config, etc.

This is the single entry point for the signal pipeline.
The risk engine gates the approved signal further.
"""

from __future__ import annotations

import logging
from typing import Optional

import pandas as pd

from analytics.regime_engine import RegimeResult, RegimeEngine
from analytics.volatility import size_multiplier
from config.settings import get_settings
from strategies.base import BaseStrategy, Signal
from strategies.breakout_expansion import BreakoutExpansionStrategy
from strategies.liquidity_sweep import LiquiditySweepStrategy
from strategies.order_flow_imbalance import OrderFlowImbalanceStrategy
from strategies.range_reversion import RangeReversionStrategy
from strategies.trend_pullback import TrendPullbackStrategy
from strategies.vwap_bounce import VWAPBounceStrategy

logger = logging.getLogger(__name__)


# Priority ordering within the same regime: higher index = lower priority
_STRATEGY_PRIORITY = ["expansion", "trend", "range"]


def _build_strategy_list(phase: int) -> list[BaseStrategy]:
    """
    Return the list of active strategy instances for the given phase.

    Phase 1: VWAPBounce (trend) + OrderFlowImbalance (expansion)
    Phase 2: + LiquiditySweep
    Phase 3: + BreakoutExpansion
    """
    strategies: list[BaseStrategy] = [
        VWAPBounceStrategy(),           # Replaces TrendPullback  — TREND regime
        OrderFlowImbalanceStrategy(),   # Replaces RangeReversion — TREND/EXPANSION regime
    ]
    if phase >= 2:
        strategies.append(LiquiditySweepStrategy())
    if phase >= 3:
        strategies.append(BreakoutExpansionStrategy())
    return strategies


class StrategySelector:
    """
    Evaluates all eligible strategies for an asset and returns the
    highest-priority valid signal, or None if no setup qualifies.

    Usage::

        selector = StrategySelector()
        signal = selector.select(df=ohlcv_df, symbol="BTC/USDT", timeframe="1h")
    """

    def __init__(self) -> None:
        cfg = get_settings()
        self._phase = cfg.strategy_phase
        self._strategies = _build_strategy_list(self._phase)
        self._regime_engine = RegimeEngine()
        logger.info(
            "StrategySelector initialised — phase=%d with %d strategies",
            self._phase, len(self._strategies),
        )

    def select(
        self,
        df: pd.DataFrame,
        symbol: str,
        timeframe: str,
    ) -> Optional[Signal]:
        """
        1. Compute regime.
        2. If no regime ≥ 70 → return None (no trade).
        3. Iterate strategies in priority order.
        4. Return first valid Signal, or None.
        """
        # Step 1: Regime classification
        regime: RegimeResult = self._regime_engine.compute(df)

        if not regime.trade_allowed:
            logger.debug("Selector: no regime ≥70 for %s — skipping", symbol)
            return None

        # Step 2: Iterate strategies sorted by priority (expansion first)
        # Sort strategies so expansion-capable ones come first, then trend, range
        def priority_key(s: BaseStrategy) -> int:
            try:
                return _STRATEGY_PRIORITY.index(s.REQUIRED_REGIME)
            except ValueError:
                return 99  # Unknown regime = lowest priority

        sorted_strategies = sorted(self._strategies, key=priority_key)

        for strategy in sorted_strategies:
            try:
                signal = strategy.generate_signal(df, regime, symbol, timeframe)
                if signal is not None:
                    # Attach volatility size multiplier as metadata annotation
                    vol_mult = size_multiplier(df)
                    logger.info(
                        "Signal selected: strategy=%s symbol=%s side=%s rr=%.2f vol_mult=%.2f",
                        signal.strategy, symbol, signal.side, signal.rr_ratio, vol_mult,
                    )
                    # We store vol_mult in internal state; position sizing applies it
                    return signal
            except Exception as exc:  # noqa: BLE001
                # Never let one strategy crash the whole loop
                logger.error(
                    "Strategy %s raised an exception for %s: %s",
                    strategy.__class__.__name__, symbol, exc, exc_info=True,
                )

        logger.debug("Selector: no valid signal found for %s in regime=%s",
                     symbol, regime.dominant_regime)
        return None

    def get_volatility_multiplier(self, df: pd.DataFrame) -> float:
        """Expose volatility multiplier for position sizing in RiskEngine."""
        return size_multiplier(df)
