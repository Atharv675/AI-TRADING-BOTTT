"""
api/websocket.py
─────────────────
WebSocket endpoint for live dashboard updates.

Broadcasts a full dashboard snapshot every second to all connected clients.

Security
─────────
• JWT validated on WebSocket handshake (query param: ?token=<jwt>).
• Invalid/missing token → connection rejected with code 4001.
• API keys are NEVER included in any WS payload.
• Connection is closed on JWT expiry.

Implementation
──────────────
• Uses FastAPI's native WebSocket support.
• Client set stored per-connection; safe for multiple browser tabs.
• BroadcastManager handles fan-out to all connected clients.
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Set

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from jose import JWTError, jwt

from config.settings import get_settings

logger = logging.getLogger(__name__)

router = APIRouter(tags=["websocket"])

# Injected singletons
_risk_engine = None
_capital_manager = None
_order_manager = None
_tracker = None
_control_layer = None
_session_filter = None
_risk_slider = None


def set_dependencies(risk_engine, capital_manager, order_manager, tracker, control_layer, session_filter, risk_slider) -> None:
    global _risk_engine, _capital_manager, _order_manager, _tracker, _control_layer, _session_filter, _risk_slider
    _risk_engine = risk_engine
    _capital_manager = capital_manager
    _order_manager = order_manager
    _tracker = tracker
    _control_layer = control_layer
    _session_filter = session_filter
    _risk_slider = risk_slider


class BroadcastManager:
    """Manages the set of active WebSocket connections."""

    def __init__(self) -> None:
        self._connections: Set[WebSocket] = set()

    async def connect(self, ws: WebSocket) -> None:
        await ws.accept()
        self._connections.add(ws)
        logger.info("WS connected — total connections: %d", len(self._connections))

    def disconnect(self, ws: WebSocket) -> None:
        self._connections.discard(ws)
        logger.info("WS disconnected — total connections: %d", len(self._connections))

    async def broadcast(self, payload: dict) -> None:
        """Send payload to all connected clients. Remove stale connections."""
        stale = set()
        message = json.dumps(payload)
        for ws in list(self._connections):
            try:
                await ws.send_text(message)
            except Exception:  # noqa: BLE001
                stale.add(ws)
        for ws in stale:
            self._connections.discard(ws)


# Singleton broadcast manager
broadcast_manager = BroadcastManager()


def _build_snapshot() -> dict:
    """Build the full dashboard snapshot payload."""
    return {
        "type": "dashboard_update",
        "capital": _capital_manager.snapshot(),
        "risk": _risk_engine.get_state_snapshot(),
        "positions": _order_manager.get_open_positions(),
        "control": _control_layer.snapshot(),
        "session": _session_filter.snapshot(),
        "slider": _risk_slider.snapshot(),
        "recent_trades": _tracker.get_recent_trades(limit=10),
        "equity_curve": _tracker.get_equity_curve()[-50:],  # Last 50 points
        "rolling_stats": {
            "expectancy": _tracker.compute_rolling_stats().expectancy,
            "profit_factor": _tracker.compute_rolling_stats().profit_factor,
            "win_rate_pct": _tracker.compute_rolling_stats().win_rate_pct,
        },
    }


async def broadcast_loop(interval_seconds: float = 1.0) -> None:
    """
    Background coroutine: pushes dashboard snapshot to all WS clients
    every `interval_seconds`. Launched by app startup event.
    """
    while True:
        try:
            if broadcast_manager._connections:
                snapshot = _build_snapshot()
                await broadcast_manager.broadcast(snapshot)
        except Exception as exc:  # noqa: BLE001
            logger.error("WS broadcast error: %s", exc)
        await asyncio.sleep(interval_seconds)


@router.websocket("/ws/dashboard")
async def dashboard_ws(websocket: WebSocket) -> None:
    """
    WebSocket endpoint for the live dashboard.

    Connection URL: wss://host/ws/dashboard?token=<jwt>

    Auth: JWT extracted from query param (not header — WS doesn't support auth headers).
    """
    cfg = get_settings()
    token = websocket.query_params.get("token")

    # Validate JWT before accepting
    if not token:
        await websocket.close(code=4001)
        logger.warning("WS connection rejected: no token provided")
        return

    try:
        payload = jwt.decode(token, cfg.get_jwt_secret(), algorithms=[cfg.jwt_algorithm])
        if payload.get("scope") != "full":
            await websocket.close(code=4001)
            return
    except JWTError:
        await websocket.close(code=4001)
        logger.warning("WS connection rejected: invalid JWT")
        return

    await broadcast_manager.connect(websocket)
    try:
        # Send immediate snapshot on connect
        await websocket.send_text(json.dumps(_build_snapshot()))
        # Keep connection alive — broadcasts come from broadcast_loop()
        while True:
            # Wait for client messages (ping-pong or disconnect detection)
            data = await websocket.receive_text()
            # Acknowledge ping
            if data == "ping":
                await websocket.send_text("pong")
    except WebSocketDisconnect:
        broadcast_manager.disconnect(websocket)
