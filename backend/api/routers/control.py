"""
api/routers/control.py
───────────────────────
Control layer REST endpoints:
  POST /control/soft-pause        → Stop new signals
  POST /control/resume            → Resume signal generation
  POST /control/close-all-pause   → Cancel orders + close positions + pause
  POST /control/kill              → Emergency kill switch (CRITICAL)
  POST /control/reactivate        → Manual reactivation after kill
  GET  /control/status            → Current control state
"""

from __future__ import annotations

from fastapi import APIRouter, Depends

from api.auth import get_current_user
from api.schemas import ControlActionResponse

router = APIRouter(prefix="/control", tags=["control"])

# These are injected from app.py via router inclusion
_control_layer = None
_kill_switch = None
_adapter = None


def set_dependencies(control_layer, kill_switch, adapter) -> None:
    """Called from app.py to inject shared singletons."""
    global _control_layer, _kill_switch, _adapter
    _control_layer = control_layer
    _kill_switch = kill_switch
    _adapter = adapter


@router.post("/soft-pause", response_model=ControlActionResponse)
async def soft_pause(current_user: dict = Depends(get_current_user)) -> dict:
    """
    SOFT PAUSE:
    • Stop new signal generation
    • Keep SL/TP and open-position management active
    • Risk monitoring stays active
    """
    result = _control_layer.soft_pause()
    return ControlActionResponse(status=result["status"], message=result.get("message"))


@router.post("/resume", response_model=ControlActionResponse)
async def resume(current_user: dict = Depends(get_current_user)) -> dict:
    """Resume signal generation. Blocked if emergency kill is active."""
    result = _control_layer.resume()
    return ControlActionResponse(status=result["status"], message=result.get("message"))


@router.post("/close-all-pause", response_model=ControlActionResponse)
async def close_all_and_pause(current_user: dict = Depends(get_current_user)) -> dict:
    """
    CLOSE ALL & PAUSE:
    • Cancel all pending orders
    • Close all open positions at market
    • Set trading_enabled = false
    """
    result = await _control_layer.close_all_and_pause(adapter=_adapter)
    return ControlActionResponse(
        status=result["status"],
        cancelled_orders=result.get("cancelled_orders"),
        closed_positions=result.get("closed_positions"),
    )


@router.post("/kill", response_model=ControlActionResponse)
async def emergency_kill(current_user: dict = Depends(get_current_user)) -> dict:
    """
    EMERGENCY KILL SWITCH:
    • Independent process with 10-second SLA
    • Cancels all orders + closes all positions
    • Disables trading globally (manual reactivation required)
    """
    result = await _kill_switch.arm_and_execute()
    return ControlActionResponse(
        status=result["status"],
        elapsed_seconds=result.get("elapsed_seconds"),
        sla_met=result.get("sla_met"),
    )


@router.post("/reactivate", response_model=ControlActionResponse)
async def manual_reactivate(current_user: dict = Depends(get_current_user)) -> dict:
    """Manual reactivation after kill switch. Requires conscious operator decision."""
    result = _control_layer.manually_reactivate()
    return ControlActionResponse(status=result["status"], message=result.get("message"))


@router.get("/status")
async def get_status(current_user: dict = Depends(get_current_user)) -> dict:
    """Returns current control layer state for dashboard display."""
    return _control_layer.snapshot()
