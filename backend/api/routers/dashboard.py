"""
api/routers/dashboard.py
─────────────────────────
Dashboard data REST endpoints:
  GET /dashboard/portfolio         → Portfolio overview
  GET /dashboard/positions         → Open positions
  GET /dashboard/risk-status       → Risk engine state
  GET /dashboard/strategy-perf     → Per-strategy rolling performance
  GET /dashboard/trade-log         → Recent trade history
  GET /dashboard/equity-curve      → Equity curve data for chart
  GET /dashboard/drawdown          → Drawdown series for chart
"""

from __future__ import annotations

from fastapi import APIRouter, Depends

from api.auth import get_current_user
from api.schemas import (
    PortfolioOverviewResponse,
    RiskStatusResponse,
    StrategyPerfItem,
)

router = APIRouter(prefix="/dashboard", tags=["dashboard"])

# Injected singletons
_risk_engine = None
_capital_manager = None
_order_manager = None
_tracker = None
_allocator = None
_control_layer = None


def set_dependencies(risk_engine, capital_manager, order_manager, tracker, allocator, control_layer) -> None:
    global _risk_engine, _capital_manager, _order_manager, _tracker, _allocator, _control_layer
    _risk_engine = risk_engine
    _capital_manager = capital_manager
    _order_manager = order_manager
    _tracker = tracker
    _allocator = allocator
    _control_layer = control_layer


@router.get("/portfolio", response_model=PortfolioOverviewResponse)
async def portfolio_overview(current_user: dict = Depends(get_current_user)) -> dict:
    """Top-level portfolio snapshot for the main dashboard header."""
    capital = _capital_manager.snapshot()
    risk = _risk_engine.get_state_snapshot()
    ctrl = _control_layer.snapshot()
    stats = _tracker.compute_rolling_stats()

    return PortfolioOverviewResponse(
        total_equity=capital["total"],
        pnl_today=round(-risk["daily_loss_pct"] * capital["active_capital"] / 100, 2),
        pnl_week=round(-risk["weekly_loss_pct"] * capital["active_capital"] / 100, 2),
        open_positions=len(_order_manager.get_open_positions()),
        trading_enabled=ctrl["trading_enabled"],
        emergency_killed=ctrl["emergency_killed"],
    )


@router.get("/positions")
async def open_positions(current_user: dict = Depends(get_current_user)) -> list:
    """All currently open managed positions with SL/TP and duration."""
    return _order_manager.get_open_positions()


@router.get("/risk-status", response_model=RiskStatusResponse)
async def risk_status(current_user: dict = Depends(get_current_user)) -> dict:
    """Live risk engine state: open risk, daily/weekly loss, drawdown, circuit breaker."""
    return _risk_engine.get_state_snapshot()


@router.get("/strategy-perf")
async def strategy_performance(current_user: dict = Depends(get_current_user)) -> list[dict]:
    """Rolling performance stats broken down by strategy with current allocation."""
    overall = _tracker.compute_rolling_stats()
    alloc_snapshot = _allocator.snapshot()

    result = []
    for strategy_name, breakdown in overall.strategy_breakdown.items():
        alloc_info = alloc_snapshot.get(strategy_name, {"allocation": "100%", "paused": False})
        result.append({
            "strategy": strategy_name,
            "count": breakdown["count"],
            "expectancy": breakdown["expectancy"],
            "allocation": alloc_info["allocation"],
            "paused": alloc_info["paused"],
        })
    return result


@router.get("/trade-log")
async def trade_log(
    limit: int = 50,
    current_user: dict = Depends(get_current_user),
) -> list[dict]:
    """Recent trade history. Max 50 trades per request."""
    limit = min(limit, 200)  # Hard cap to prevent large payload
    return _tracker.get_recent_trades(limit=limit)


@router.get("/equity-curve")
async def equity_curve(current_user: dict = Depends(get_current_user)) -> list[dict]:
    """Cumulative PnL time series for the equity chart."""
    return _tracker.get_equity_curve()


@router.get("/drawdown")
async def drawdown_series(current_user: dict = Depends(get_current_user)) -> dict:
    """Current drawdown metrics for the drawdown chart panel."""
    risk = _risk_engine.get_state_snapshot()
    return {
        "current_drawdown_pct": risk["current_drawdown_pct"],
        "max_allowed_pct": 12.0,
        "circuit_breaker_at_pct": 12.0,
        "slider_lock_at_pct": 5.0,
    }
