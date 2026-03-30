"""
api/routers/capital.py
───────────────────────
Capital management REST endpoints:
  GET  /capital/status            → Current capital snapshot
  POST /capital/promote-profits   → Move profits → active capital
  POST /capital/set-active        → Set active capital amount
  POST /capital/move-to-reserve   → Move funds to locked reserve
  POST /capital/release-reserve   → Move funds from reserve → active
  POST /capital/risk-slider       → Set risk multiplier
  GET  /capital/risk-slider       → Get current slider state
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status

from api.auth import get_current_user
from api.schemas import (
    CapitalResponse,
    MoveToReserveRequest,
    PromoteProfitsRequest,
    SetActiveCapitalRequest,
    SliderResponse,
    SliderSetRequest,
)

router = APIRouter(prefix="/capital", tags=["capital"])

_capital_manager = None
_risk_slider = None


def set_dependencies(capital_manager, risk_slider) -> None:
    """Called from app.py to inject shared singletons."""
    global _capital_manager, _risk_slider
    _capital_manager = capital_manager
    _risk_slider = risk_slider


# ── Capital endpoints ─────────────────────────────────────────────────────────

@router.get("/status", response_model=CapitalResponse)
async def capital_status(current_user: dict = Depends(get_current_user)) -> dict:
    """Return current capital bucket snapshot."""
    return _capital_manager.snapshot()


@router.post("/promote-profits", response_model=CapitalResponse)
async def promote_profits(
    request: PromoteProfitsRequest,
    current_user: dict = Depends(get_current_user),
) -> dict:
    """Move realised profits into active trading capital."""
    try:
        _capital_manager.promote_profits(request.amount)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
    return _capital_manager.snapshot()


@router.post("/set-active", response_model=CapitalResponse)
async def set_active_capital(
    request: SetActiveCapitalRequest,
    current_user: dict = Depends(get_current_user),
) -> dict:
    """Directly set active trading capital (operator action)."""
    try:
        _capital_manager.set_active_capital(request.amount)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
    return _capital_manager.snapshot()


@router.post("/move-to-reserve", response_model=CapitalResponse)
async def move_to_reserve(
    request: MoveToReserveRequest,
    current_user: dict = Depends(get_current_user),
) -> dict:
    """Move funds from active capital to locked reserve."""
    try:
        _capital_manager.move_to_reserve(request.amount)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
    return _capital_manager.snapshot()


@router.post("/release-reserve", response_model=CapitalResponse)
async def release_reserve(
    request: MoveToReserveRequest,
    current_user: dict = Depends(get_current_user),
) -> dict:
    """Move funds from locked reserve back to active capital."""
    try:
        _capital_manager.release_from_reserve(request.amount)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
    return _capital_manager.snapshot()


# ── Risk Slider endpoints ──────────────────────────────────────────────────────

@router.get("/risk-slider", response_model=SliderResponse)
async def get_risk_slider(current_user: dict = Depends(get_current_user)) -> dict:
    """Return current risk slider state."""
    return _risk_slider.snapshot()


@router.post("/risk-slider", response_model=SliderResponse)
async def set_risk_slider(
    request: SliderSetRequest,
    current_user: dict = Depends(get_current_user),
) -> dict:
    """
    Set the risk multiplier (backend-enforced clamp to [0.25, 1.5]).
    Returns error if slider is currently locked.
    """
    result = _risk_slider.set(request.multiplier)
    if not result.get("accepted"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=result.get("reason", "Slider locked"),
        )
    return _risk_slider.snapshot()
