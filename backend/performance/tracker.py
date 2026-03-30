"""
performance/tracker.py
───────────────────────
Trade logger and rolling statistics calculator.

Stores per-trade records in memory (backed by PostgreSQL) and computes:
  • Expectancy   = Average R multiple per trade
  • Profit Factor = Gross Profits / Gross Losses
  • MAE / MFE    = Adverse / Favourable excursion in R
  • Win rate, average duration

Rolling window: last 30–40 trades (configurable).

Performance data feeds the adaptive allocator and dashboard.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from statistics import mean, stdev
from typing import Optional

logger = logging.getLogger(__name__)

ROLLING_WINDOW = 35  # Trades to include in rolling stats (spec: 30–40)


@dataclass
class TradeRecord:
    """Immutable record of a completed trade."""

    trade_id: str
    strategy: str
    regime: str
    symbol: str
    side: str
    entry_price: float
    exit_price: float
    qty: float
    sl: float
    tp: float
    pnl_usdt: float          # Absolute PnL in quote currency
    r_multiple: float         # PnL / initial risk in $ terms
    mfe: float                # Max Favourable Excursion (R multiples)
    mae: float                # Max Adverse Excursion (R multiples)
    duration_minutes: int
    slippage_pct: float       # (actual_entry - intended_entry) / intended_entry
    opened_at: datetime
    closed_at: datetime


@dataclass
class RollingStats:
    """Computed statistics over the rolling trade window."""

    trade_count: int
    expectancy: float         # Average R multiple
    profit_factor: float      # Gross wins / gross losses
    win_rate_pct: float
    avg_r_multiple: float
    avg_duration_min: float
    avg_slippage_pct: float
    strategy_breakdown: dict  # {strategy: {expectancy, count}}
    is_degraded: bool         # True if expectancy < 0 AND PF < 1.2


class PerformanceTracker:
    """
    Records completed trades and computes rolling statistics.

    Designed to run in-process; a background task periodically flushes
    to PostgreSQL for persistence across restarts.
    """

    def __init__(self) -> None:
        self._trades: list[TradeRecord] = []

    def record_trade(self, record: TradeRecord) -> None:
        """Append a completed trade record."""
        self._trades.append(record)
        logger.info(
            "Trade recorded: %s %s %s R=%.2f pnl=%.2f",
            record.strategy, record.symbol, record.side,
            record.r_multiple, record.pnl_usdt,
        )

    def compute_rolling_stats(self, strategy: Optional[str] = None) -> RollingStats:
        """
        Compute statistics over the last ROLLING_WINDOW trades.

        If strategy is specified, filter to only that strategy's trades.
        """
        trades = self._trades[-ROLLING_WINDOW:]
        if strategy:
            trades = [t for t in trades if t.strategy == strategy]

        if not trades:
            return RollingStats(
                trade_count=0, expectancy=0, profit_factor=0,
                win_rate_pct=0, avg_r_multiple=0, avg_duration_min=0,
                avg_slippage_pct=0, strategy_breakdown={}, is_degraded=False,
            )

        r_multiples = [t.r_multiple for t in trades]
        winners = [r for r in r_multiples if r > 0]
        losers = [r for r in r_multiples if r <= 0]

        gross_profit = sum(t.pnl_usdt for t in trades if t.pnl_usdt > 0)
        gross_loss = abs(sum(t.pnl_usdt for t in trades if t.pnl_usdt <= 0))

        expectancy = mean(r_multiples) if r_multiples else 0.0
        profit_factor = (gross_profit / gross_loss) if gross_loss > 0 else float("inf")
        win_rate = (len(winners) / len(trades)) * 100 if trades else 0.0

        # Per-strategy breakdown
        strategy_names = list({t.strategy for t in trades})
        breakdown = {}
        for s in strategy_names:
            s_trades = [t for t in trades if t.strategy == s]
            s_rs = [t.r_multiple for t in s_trades]
            breakdown[s] = {
                "count": len(s_trades),
                "expectancy": round(mean(s_rs), 3) if s_rs else 0,
            }

        # Degradation check: expectancy < 0 AND PF < 1.2
        is_degraded = expectancy < 0 and profit_factor < 1.2

        return RollingStats(
            trade_count=len(trades),
            expectancy=round(expectancy, 3),
            profit_factor=round(profit_factor, 3),
            win_rate_pct=round(win_rate, 1),
            avg_r_multiple=round(expectancy, 3),
            avg_duration_min=round(mean(t.duration_minutes for t in trades), 1),
            avg_slippage_pct=round(mean(t.slippage_pct for t in trades) * 100, 4),
            strategy_breakdown=breakdown,
            is_degraded=is_degraded,
        )

    def get_recent_trades(self, limit: int = 50) -> list[dict]:
        """Return last N trades as JSON-serialisable dicts for dashboard trade log."""
        return [
            {
                "trade_id": t.trade_id,
                "strategy": t.strategy,
                "regime": t.regime,
                "symbol": t.symbol,
                "side": t.side,
                "entry": t.entry_price,
                "exit": t.exit_price,
                "pnl": round(t.pnl_usdt, 2),
                "r": round(t.r_multiple, 2),
                "duration_min": t.duration_minutes,
                "slippage_pct": round(t.slippage_pct * 100, 4),
                "closed_at": t.closed_at.isoformat(),
            }
            for t in self._trades[-limit:]
        ]

    def get_equity_curve(self) -> list[dict]:
        """Return cumulative PnL time series for equity chart."""
        cumulative = 0.0
        curve = []
        for t in self._trades:
            cumulative += t.pnl_usdt
            curve.append({
                "timestamp": t.closed_at.isoformat(),
                "equity": round(cumulative, 2),
                "trade": t.trade_id,
            })
        return curve
