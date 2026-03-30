"""
performance/allocator.py
─────────────────────────
Adaptive allocation reducer.

Monitors rolling performance and adjusts strategy allocation fractions.

Rules (NO parameter mutation)
───────────────────────────────
If rolling expectancy < 0 AND profit factor < 1.2:
  → Reduce that strategy's allocation fraction by 50%
  → If persistent beyond PAUSE_PERSISTENCE_THRESHOLD trades: pause strategy

Allocation changes ONLY affect how much of active_capital is available
to a strategy. Thresholds (SL, TP, R:R) are NEVER changed.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

from performance.tracker import PerformanceTracker

logger = logging.getLogger(__name__)

PAUSE_PERSISTENCE_THRESHOLD = 5  # Consecutive degraded evaluations before pause
ALLOCATION_REDUCTION_FACTOR = 0.5   # Reduce allocation by 50% on first degradation
MIN_ALLOCATION_FRACTION = 0.1       # Floor: never go below 10% of normal allocation


@dataclass
class StrategyAllocation:
    """Allocation state for a single strategy."""

    strategy_name: str
    allocation_fraction: float = 1.0   # 1.0 = full, 0.5 = half, 0.0 = paused
    degraded_count: int = 0
    paused: bool = False


class AdaptiveAllocator:
    """
    Periodically evaluates trading performance and reduces allocation
    for underperforming strategies.

    Does NOT mutate any strategy rules or thresholds.
    """

    def __init__(self, tracker: PerformanceTracker) -> None:
        self._tracker = tracker
        self._allocations: dict[str, StrategyAllocation] = {}

    def get_allocation(self, strategy_name: str) -> float:
        """
        Return the current allocation fraction for a strategy.

        1.0 = trade normal size
        0.5 = trade half size
        0.0 = strategy paused (no new trades)
        """
        alloc = self._allocations.get(strategy_name)
        if alloc is None:
            return 1.0  # Default: full allocation for new strategies
        if alloc.paused:
            return 0.0
        return alloc.allocation_fraction

    def is_strategy_paused(self, strategy_name: str) -> bool:
        """Return True if strategy has been paused due to poor performance."""
        alloc = self._allocations.get(strategy_name)
        return alloc.paused if alloc else False

    def evaluate(self) -> dict:
        """
        Run evaluation cycle. Called periodically (e.g. after each trade close).

        Returns a report of actions taken.
        """
        stats = self._tracker.compute_rolling_stats()
        report: dict[str, str] = {}

        # Evaluate overall portfolio performance
        if stats.is_degraded:
            logger.warning(
                "Portfolio performance degraded — expectancy=%.3f PF=%.3f",
                stats.expectancy, stats.profit_factor,
            )

        # Evaluate per-strategy
        for strategy_name, breakdown in stats.strategy_breakdown.items():
            s_stats = self._tracker.compute_rolling_stats(strategy=strategy_name)
            alloc = self._allocations.setdefault(
                strategy_name,
                StrategyAllocation(strategy_name=strategy_name),
            )

            if s_stats.is_degraded:
                alloc.degraded_count += 1
                # Reduce allocation
                old_frac = alloc.allocation_fraction
                new_frac = max(MIN_ALLOCATION_FRACTION, old_frac * ALLOCATION_REDUCTION_FACTOR)
                alloc.allocation_fraction = new_frac

                logger.warning(
                    "%s degraded (count=%d) — allocation %.2f → %.2f",
                    strategy_name, alloc.degraded_count, old_frac, new_frac,
                )
                report[strategy_name] = f"Reduced to {new_frac:.0%}"

                # Pause if persistently degraded
                if alloc.degraded_count >= PAUSE_PERSISTENCE_THRESHOLD:
                    alloc.paused = True
                    report[strategy_name] = "PAUSED — persistent degradation"
                    logger.critical(
                        "%s PAUSED — degraded for %d consecutive evaluations",
                        strategy_name, alloc.degraded_count,
                    )
            else:
                # Recovering strategy: slowly restore allocation
                if alloc.degraded_count > 0:
                    alloc.degraded_count = max(0, alloc.degraded_count - 1)

                if not alloc.paused and alloc.allocation_fraction < 1.0:
                    # Gradual recovery: restore 10% of allocation per evaluation
                    alloc.allocation_fraction = min(1.0, alloc.allocation_fraction + 0.1)
                    report[strategy_name] = f"Recovering: {alloc.allocation_fraction:.0%}"

        return report

    def resume_strategy(self, strategy_name: str) -> None:
        """
        Operator manually resumes a paused strategy.
        Required when a strategy has been auto-paused.
        """
        alloc = self._allocations.get(strategy_name)
        if alloc:
            alloc.paused = False
            alloc.degraded_count = 0
            alloc.allocation_fraction = 0.5  # Start at half allocation after pause
            logger.info("Strategy %s manually resumed at 50%% allocation", strategy_name)

    def snapshot(self) -> dict:
        """Return current allocation state for dashboard display."""
        return {
            name: {
                "allocation": f"{alloc.allocation_fraction:.0%}",
                "paused": alloc.paused,
                "degraded_count": alloc.degraded_count,
            }
            for name, alloc in self._allocations.items()
        }
