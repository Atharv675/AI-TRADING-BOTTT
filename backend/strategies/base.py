"""
strategies/base.py
──────────────────
Abstract base class for all trading strategies.

Design rules
────────────
• Every strategy must inherit from BaseStrategy.
• generate_signal() is the ONLY entry point – never call internals directly.
• Strategies are stateless: signal depends only on df + regime + config.
• All thresholds MUST be fixed integers/floats in the subclass.
  No dynamic mutation of thresholds is permitted.
• A strategy returns None if no signal is found → gating layer skips it.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Optional

import pandas as pd

from analytics.regime_engine import RegimeResult


@dataclass(frozen=True)
class Signal:
    """
    Immutable trading signal produced by a strategy.

    Fields
    ──────
    strategy   : Strategy name (for audit trail)
    symbol     : Trading pair, e.g. 'BTC/USDT'
    side       : 'buy' or 'sell'
    entry      : Suggested limit entry price
    stop_loss  : Hard SL price (must be set IMMEDIATELY on fill)
    take_profit: Hard TP price (must be set IMMEDIATELY on fill)
    rr_ratio   : Calculated R:R = |TP - entry| / |entry - SL|
    regime     : Regime that approved the signal
    timeframe  : OHLCV timeframe used (e.g. '1h')
    """

    strategy: str
    symbol: str
    side: str             # 'buy' | 'sell'
    entry: float
    stop_loss: float
    take_profit: float
    rr_ratio: float
    regime: str
    timeframe: str

    def is_valid(self, min_rr: float = 1.5) -> bool:
        """
        Gate: a signal is only valid if R:R ≥ min_rr (default 1.5).
        Below minimum R:R → signal is discarded by selector.
        """
        return self.rr_ratio >= min_rr


class BaseStrategy(ABC):
    """
    Abstract trading strategy interface.

    All concrete strategies must implement:
    • REQUIRED_REGIME : the regime name this strategy is designed for
    • generate_signal() : returns Signal or None
    """

    # Subclasses declare which regime they serve
    REQUIRED_REGIME: str = ""

    # Minimum R:R for a signal to be considered
    MIN_RR: float = 1.5

    @abstractmethod
    def generate_signal(
        self,
        df: pd.DataFrame,
        regime: RegimeResult,
        symbol: str,
        timeframe: str,
    ) -> Optional[Signal]:
        """
        Analyse OHLCV data and production regime classification.

        Parameters
        ──────────
        df       : DataFrame with ≥210 bars (post-indicator warm-up)
        regime   : Result from RegimeEngine.compute()
        symbol   : Trading pair string for the signal
        timeframe: OHLCV timeframe ('1h', '4h', etc.)

        Returns
        ───────
        Signal   : if a valid setup is found with R:R ≥ MIN_RR
        None     : if no setup found, or regime mismatch, or R:R too low
        """

    def _check_regime(self, regime: RegimeResult) -> bool:
        """Guard: only generate signals in the correct regime."""
        return (
            regime.trade_allowed
            and regime.dominant_regime == self.REQUIRED_REGIME
        )

    @staticmethod
    def _calc_rr(entry: float, sl: float, tp: float) -> float:
        """Calculate Risk:Reward ratio. Returns 0 if SL == entry."""
        risk = abs(entry - sl)
        reward = abs(tp - entry)
        return round(reward / risk, 3) if risk > 0 else 0.0
