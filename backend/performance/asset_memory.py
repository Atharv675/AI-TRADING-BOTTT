"""
performance/asset_memory.py
────────────────────────────
Per-asset rolling performance tracking.

Stores and computes:
  • Expectancy per asset over rolling window
  • Profit factor per asset
  • Average slippage per asset
  • Volatility-adjusted return metric

Assets with sustained underperformance are flagged for:
  • Allocation reduction (50% initially)
  • Full disabling (if persistently degraded)
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from statistics import mean
from typing import Optional

logger = logging.getLogger(__name__)

ASSET_ROLLING_WINDOW  = 20   # Trades per asset in rolling stats
DEGRADATION_THRESHOLD = 3    # Degraded evaluation count to disable asset
MIN_TRADES_FOR_EVAL   = 5    # Need at least 5 trades to evaluate

@dataclass
class AssetStats:
    """Rolling statistics for a single trading asset."""

    symbol: str
    r_multiples: list[float] = field(default_factory=list)
    pnl_usdt: list[float] = field(default_factory=list)
    slippages: list[float] = field(default_factory=list)
    degraded_count: int = 0
    disabled: bool = False
    allocation_fraction: float = 1.0


class AssetMemory:
    """
    Per-asset performance tracking.

    Usage::

        memory = AssetMemory()
        memory.record(symbol="BTC/USDT", r=1.5, pnl=250, slippage=0.001)
        memory.evaluate()
        if memory.is_asset_disabled("BTC/USDT"):
            skip_signal()
    """

    def __init__(self) -> None:
        self._assets: dict[str, AssetStats] = {}

    def record(
        self,
        symbol: str,
        r_multiple: float,
        pnl_usdt: float,
        slippage_pct: float,
    ) -> None:
        """Record a completed trade for an asset."""
        stats = self._assets.setdefault(symbol, AssetStats(symbol=symbol))

        stats.r_multiples.append(r_multiple)
        stats.pnl_usdt.append(pnl_usdt)
        stats.slippages.append(slippage_pct)

        # Trim to rolling window
        if len(stats.r_multiples) > ASSET_ROLLING_WINDOW:
            stats.r_multiples = stats.r_multiples[-ASSET_ROLLING_WINDOW:]
            stats.pnl_usdt = stats.pnl_usdt[-ASSET_ROLLING_WINDOW:]
            stats.slippages = stats.slippages[-ASSET_ROLLING_WINDOW:]

    def evaluate(self) -> dict:
        """
        Evaluate all tracked assets.

        Reduces allocation or disables assets with sustained poor performance.
        Returns a report of actions taken.
        """
        report = {}
        for symbol, stats in self._assets.items():
            if len(stats.r_multiples) < MIN_TRADES_FOR_EVAL:
                continue

            expectancy = mean(stats.r_multiples)
            gross_profit = sum(p for p in stats.pnl_usdt if p > 0)
            gross_loss = abs(sum(p for p in stats.pnl_usdt if p <= 0))
            profit_factor = gross_profit / max(gross_loss, 1e-9)

            is_degraded = expectancy < 0 and profit_factor < 1.2

            if is_degraded:
                stats.degraded_count += 1
                old_frac = stats.allocation_fraction
                stats.allocation_fraction = max(0.1, old_frac * 0.5)
                report[symbol] = f"Degraded ({stats.degraded_count}x): allocation → {stats.allocation_fraction:.0%}"

                logger.warning(
                    "Asset %s degraded (count=%d) — expectancy=%.3f PF=%.3f — allocation=%.0f%%",
                    symbol, stats.degraded_count, expectancy, profit_factor,
                    stats.allocation_fraction * 100,
                )

                if stats.degraded_count >= DEGRADATION_THRESHOLD:
                    stats.disabled = True
                    report[symbol] = f"DISABLED — persistent degradation ({stats.degraded_count}x)"
                    logger.critical("Asset %s DISABLED — manual reactivation required", symbol)
            else:
                if stats.degraded_count > 0:
                    stats.degraded_count = max(0, stats.degraded_count - 1)
                if stats.allocation_fraction < 1.0 and not stats.disabled:
                    stats.allocation_fraction = min(1.0, stats.allocation_fraction + 0.1)
                    report[symbol] = f"Recovering: allocation → {stats.allocation_fraction:.0%}"

        return report

    def is_asset_disabled(self, symbol: str) -> bool:
        """Return True if asset is disabled due to persistent underperformance."""
        stats = self._assets.get(symbol)
        return stats.disabled if stats else False

    def get_allocation(self, symbol: str) -> float:
        """Return current allocation fraction for asset (1.0 = full)."""
        stats = self._assets.get(symbol)
        if not stats or stats.disabled:
            return 0.0
        return stats.allocation_fraction

    def enable_asset(self, symbol: str) -> None:
        """Operator manually re-enables a disabled asset."""
        stats = self._assets.get(symbol)
        if stats:
            stats.disabled = False
            stats.degraded_count = 0
            stats.allocation_fraction = 0.5
            logger.info("Asset %s manually re-enabled at 50%% allocation", symbol)

    def snapshot(self) -> list[dict]:
        """Return per-asset performance dashboard data."""
        result = []
        for symbol, stats in self._assets.items():
            if not stats.r_multiples:
                continue
            gross_profit = sum(p for p in stats.pnl_usdt if p > 0)
            gross_loss = abs(sum(p for p in stats.pnl_usdt if p <= 0))
            result.append({
                "symbol": symbol,
                "trades": len(stats.r_multiples),
                "expectancy": round(mean(stats.r_multiples), 3),
                "profit_factor": round(gross_profit / max(gross_loss, 1e-9), 3),
                "avg_slippage_pct": round(mean(stats.slippages) * 100, 4),
                "allocation": f"{stats.allocation_fraction:.0%}",
                "disabled": stats.disabled,
            })
        return result
