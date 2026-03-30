"""
api/routers/config.py
──────────────────────
Configuration REST endpoints:
  GET  /config/trading-hours      → Current trading hours config
  POST /config/trading-hours      → Update global trading hours
  GET  /config/session-filter     → Full session filter snapshot
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status

from api.auth import get_current_user
from api.schemas import TradingHoursRequest, TradingHoursResponse

router = APIRouter(prefix="/config", tags=["config"])

_session_filter = None


def set_dependencies(session_filter) -> None:
    global _session_filter
    _session_filter = session_filter


@router.get("/trading-hours", response_model=TradingHoursResponse)
async def get_trading_hours(current_user: dict = Depends(get_current_user)) -> dict:
    """Return current global trading hours configuration."""
    snap = _session_filter.snapshot()
    return TradingHoursResponse(
        start_hour_utc=snap["global_start_utc"],
        end_hour_utc=snap["global_end_utc"],
        global_window_open=snap["global_window_open"],
        current_utc_hour=snap["current_utc_hour"],
    )


@router.post("/trading-hours", response_model=TradingHoursResponse)
async def set_trading_hours(
    request: TradingHoursRequest,
    current_user: dict = Depends(get_current_user),
) -> dict:
    """Update global trading hours. Validated to be in range [0-23]."""
    try:
        _session_filter.update_global_hours(
            request.start_hour_utc, request.end_hour_utc
        )
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
    snap = _session_filter.snapshot()
    return TradingHoursResponse(
        start_hour_utc=snap["global_start_utc"],
        end_hour_utc=snap["global_end_utc"],
        global_window_open=snap["global_window_open"],
        current_utc_hour=snap["current_utc_hour"],
    )


@router.get("/session-filter")
async def session_filter_status(current_user: dict = Depends(get_current_user)) -> dict:
    """Full session filter snapshot including per-strategy sessions."""
    return _session_filter.snapshot()
