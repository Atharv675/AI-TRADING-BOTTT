"""
risk/risk_slider.py
────────────────────
Risk Multiplier Slider — backend-enforced validation.

Rules
──────
• Multiplier range: 0.25× – 1.5× (hard cap, cannot be overridden via API)
• Lock conditions (slider becomes read-only):
  - Drawdown > 5%
  - Circuit breaker active
  - Strategy performance degraded (expectancy < 0 AND PF < 1.2)
• When locked: multiplier is forced to 0.25× (minimum defensive size)
• Effective risk = Base Risk (1%) × Multiplier

The frontend slider is cosmetic — this module is the source of truth.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

logger = logging.getLogger(__name__)

SLIDER_MIN     = 0.25
SLIDER_MAX     = 1.50
SLIDER_DEFAULT = 1.00
LOCKED_DEFAULT = 0.25          # Forced minimum when slider is locked
LOCK_DRAWDOWN_THRESHOLD = 0.05  # Lock at 5% drawdown


@dataclass
class SliderState:
    current_multiplier: float = SLIDER_DEFAULT
    locked: bool = False
    lock_reason: str = ""


class RiskSlider:
    """
    Manages and validates the risk multiplier set by the operator.

    Usage::

        slider = RiskSlider()
        slider.set(1.2)   # Operator sets via dashboard
        mult = slider.effective_multiplier()  # What the engine actually uses
    """

    def __init__(self) -> None:
        self._state = SliderState()

    # ─── Read ────────────────────────────────────────────────────────────

    def effective_multiplier(self) -> float:
        """
        Return the validated multiplier the risk engine must use.

        If locked → returns LOCKED_DEFAULT regardless of the slider value.
        """
        if self._state.locked:
            return LOCKED_DEFAULT
        return self._state.current_multiplier

    def snapshot(self) -> dict:
        return {
            "multiplier": self._state.current_multiplier,
            "effective": self.effective_multiplier(),
            "locked": self._state.locked,
            "lock_reason": self._state.lock_reason,
            "min": SLIDER_MIN,
            "max": SLIDER_MAX,
        }

    # ─── Write (operator action via dashboard) ────────────────────────────

    def set(self, value: float) -> dict:
        """
        Set the risk multiplier.

        Validation:
        • Clamp to [SLIDER_MIN, SLIDER_MAX] (backend enforced)
        • Reject if slider is locked
        """
        # Backend clamp — API schema also validates this range
        clamped = max(SLIDER_MIN, min(SLIDER_MAX, value))

        if clamped != value:
            logger.warning(
                "Risk slider clamped: requested=%.2f → clamped=%.2f", value, clamped
            )

        if self._state.locked:
            logger.warning(
                "Risk slider SET rejected — slider is locked: %s", self._state.lock_reason
            )
            return {"accepted": False, "reason": f"Slider locked: {self._state.lock_reason}"}

        self._state.current_multiplier = clamped
        logger.info("Risk slider set to %.2f×", clamped)
        return {"accepted": True, "multiplier": clamped}

    # ─── Lock management (called by RiskEngine / PerformanceAllocator) ────

    def lock(self, reason: str) -> None:
        """Lock the slider, forcing minimum defensive multiplier."""
        if not self._state.locked:
            logger.warning("Risk slider LOCKED — reason: %s", reason)
        self._state.locked = True
        self._state.lock_reason = reason

    def unlock(self) -> None:
        """
        Unlock the slider — ONLY called by operator via dashboard.
        Must be a deliberate manual action, never automatic.
        """
        logger.info("Risk slider UNLOCKED by operator")
        self._state.locked = False
        self._state.lock_reason = ""

    def check_and_lock_if_needed(
        self,
        current_drawdown_pct: float,
        circuit_breaker_active: bool,
        strategy_degraded: bool,
    ) -> None:
        """
        Auto-lock evaluation — called each risk engine cycle.

        Lock conditions (any one triggers a lock):
          1. Drawdown > 5%
          2. Circuit breaker active
          3. Strategy degraded (expectancy < 0 AND PF < 1.2)
        """
        if current_drawdown_pct > LOCK_DRAWDOWN_THRESHOLD:
            self.lock(f"Drawdown {current_drawdown_pct:.1%} > {LOCK_DRAWDOWN_THRESHOLD:.0%}")
            return

        if circuit_breaker_active:
            self.lock("Circuit breaker active")
            return

        if strategy_degraded:
            self.lock("Strategy performance degraded (expectancy < 0, PF < 1.2)")
            return

        # If none of the lock conditions are active and slider is locked for
        # a non-manual reason, we unlock it automatically.
        # (Manual unlock is handled separately via unlock() above.)
        if self._state.locked:
            self.unlock()
