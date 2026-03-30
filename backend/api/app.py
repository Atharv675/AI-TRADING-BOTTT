"""
api/app.py
───────────
FastAPI application factory.

Wires together:
  • All middleware (security headers, rate limiting, CORS, CSRF)
  • All routers (auth, control, capital, dashboard, config, websocket)
  • All shared singletons (risk engine, capital manager, etc.)
  • Startup / shutdown lifecycle hooks

Security decisions
──────────────────
• CORS allows only explicitly listed origins (from settings).
• Trusted host middleware rejects Host-header spoofing.
• All routes except /health and /auth/* require JWT authentication.
• API key is NEVER passed to or through this layer.
"""

from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager

import redis.asyncio as aioredis
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware

from api.middleware.rate_limiter import RateLimiterMiddleware
from api.middleware.security_headers import SecurityHeadersMiddleware
from api import auth, websocket
from api.routers import capital, config, control, dashboard

from config.settings import get_settings
from control.control_layer import ControlLayer
from execution.order_manager import OrderManager
from exchange.binance_adapter import BinanceAdapter
from performance.allocator import AdaptiveAllocator
from performance.asset_memory import AssetMemory
from performance.tracker import PerformanceTracker
from risk.capital_manager import CapitalManager
from risk.kill_switch import KillSwitch
from risk.risk_engine import RiskEngine
from risk.risk_slider import RiskSlider
from risk.session_filter import SessionFilter
from worker import TradingWorker

logger = logging.getLogger(__name__)

# ── Shared singletons (created at startup, injected into routers) ─────────────
# These live for the life of the application process.
_adapter: BinanceAdapter | None = None
_control_layer: ControlLayer | None = None
_risk_engine: RiskEngine | None = None
_capital_manager: CapitalManager | None = None
_risk_slider: RiskSlider | None = None
_session_filter: SessionFilter | None = None
_kill_switch: KillSwitch | None = None
_order_manager: OrderManager | None = None
_tracker: PerformanceTracker | None = None
_allocator: AdaptiveAllocator | None = None
_asset_memory: AssetMemory | None = None
_redis: aioredis.Redis | None = None
_trading_worker: TradingWorker | None = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    FastAPI lifespan context manager.
    Startup: initialise all singletons.
    Shutdown: cleanly close exchange connections.
    """
    global _adapter, _control_layer, _risk_engine, _capital_manager
    global _risk_slider, _session_filter, _kill_switch, _order_manager
    global _tracker, _allocator, _asset_memory, _redis, _trading_worker

    cfg = get_settings()
    
    # Configure logging to ensure INFO logs show up in Docker console
    logging.basicConfig(
        level=getattr(logging, cfg.log_level.upper(), logging.INFO),
        format="%(levelname)s:     %(message)s",
        force=True,
    )
    
    logger.info("AI Trading System starting up — testnet=%s", cfg.binance_testnet)

    # Redis client
    _redis = await aioredis.from_url(cfg.redis_url, decode_responses=True)

    # Exchange adapter
    _adapter = BinanceAdapter()
    await _adapter.load_markets()

    # Risk & capital singletons
    _control_layer  = ControlLayer()
    _capital_manager= CapitalManager(active_capital=10_000.0)   # Override via /capital/set-active
    _risk_engine    = RiskEngine(initial_equity=10_000.0)
    _risk_slider    = RiskSlider()
    _session_filter = SessionFilter()

    # Kill switch (independent asyncio task)
    _kill_switch = KillSwitch(exchange_adapter=_adapter, control_layer=_control_layer)

    # Execution & performance
    _order_manager  = OrderManager(adapter=_adapter)
    _tracker        = PerformanceTracker()
    _allocator      = AdaptiveAllocator(tracker=_tracker)
    _asset_memory   = AssetMemory()

    # ── Inject singletons into routers ───────────────────────────────────
    control.set_dependencies(_control_layer, _kill_switch, _adapter)
    capital.set_dependencies(_capital_manager, _risk_slider)
    dashboard.set_dependencies(
        _risk_engine, _capital_manager, _order_manager,
        _tracker, _allocator, _control_layer,
    )
    config.set_dependencies(_session_filter)
    websocket.set_dependencies(
        _risk_engine, _capital_manager, _order_manager, _tracker,
        _control_layer, _session_filter, _risk_slider,
    )

    # ── Start WebSocket broadcast loop ────────────────────────────────────
    asyncio.create_task(websocket.broadcast_loop(interval_seconds=1.0))
    logger.info("WebSocket broadcast loop started")

    # ── Start the Trading Engine Worker ──────────────────────────────────
    _trading_worker = TradingWorker(
        adapter=_adapter,
        risk_engine=_risk_engine,
        capital_manager=_capital_manager,
        order_manager=_order_manager,
        control_layer=_control_layer,
        session_filter=_session_filter,
        risk_slider=_risk_slider,
    )
    asyncio.create_task(_trading_worker.run())
    logger.info("TradingWorker background loop started — bot is now scanning the market")

    yield  # App runs here

    # ── Shutdown ──────────────────────────────────────────────────────────
    logger.info("AI Trading System shutting down")
    if _trading_worker:
        _trading_worker.stop()
    await _adapter.close()
    await _redis.aclose()


def create_app() -> FastAPI:
    """
    FastAPI application factory.

    Adds OWASP middleware stack in order (outermost to innermost):
    1. TrustedHost  → blocks Host-header spoofing
    2. SecurityHeaders → injects OWASP response headers
    3. RateLimiter  → IP + user sliding-window limits
    4. CORS         → restricted to allowed-origins list
    """
    cfg = get_settings()

    app = FastAPI(
        title="AI Trading System API",
        description="Production-grade rule-based adaptive trading system",
        version="1.0.0",
        docs_url="/docs" if cfg.binance_testnet else None,  # Disable docs in production
        redoc_url="/redoc" if cfg.binance_testnet else None,
        lifespan=lifespan,
    )

    # ── Middleware stack ───────────────────────────────────────────────────
    # Note: Starlette applies middleware in reverse-add order,
    # so the last-added is the outermost.

    # CORS – explicit allowlist only (no wildcards)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.allowed_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "DELETE"],
        allow_headers=["Authorization", "Content-Type", "X-CSRF-Token"],
    )

    # OWASP security response headers
    app.add_middleware(SecurityHeadersMiddleware)

    # Trusted host guard (prevent Host-spoofing attacks)
    app.add_middleware(
        TrustedHostMiddleware,
        allowed_hosts=["localhost", "127.0.0.1", "trading.local", "*.trading.local", "backend", "0.0.0.0"],
    )

    # ── Routers ────────────────────────────────────────────────────────────
    app.include_router(auth.router)
    app.include_router(control.router)
    app.include_router(capital.router)
    app.include_router(dashboard.router)
    app.include_router(config.router)
    app.include_router(websocket.router)

    # ── Health check (no auth required) ───────────────────────────────────
    @app.get("/health", tags=["system"])
    async def health() -> dict:
        return {"status": "ok", "testnet": cfg.binance_testnet}

    return app


# Rate limiter is added post-factory so it has access to Redis
# (called in main.py after Redis is available)
def attach_rate_limiter(app: FastAPI, redis_client) -> None:
    cfg = get_settings()
    app.add_middleware(
        RateLimiterMiddleware,
        redis_client=redis_client,
        ip_limit_per_min=cfg.rate_limit_per_ip_per_min,
        user_limit_per_min=cfg.rate_limit_per_user_per_min,
    )

from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi import Request

app = create_app()

@app.middleware("http")
async def log_unparseable_requests(request: Request, call_next):
    body_bytes = await request.body()
    try:
        response = await call_next(request)
        if response.status_code in (400, 422):
            logger.error(f"{response.status_code} Error Payload: {body_bytes.decode('utf-8')}")
            # To read the response body from middleware we have to consume the async generator
            from fastapi.concurrency import iterate_in_threadpool
            response_body = [section async for section in response.body_iterator]
            response.body_iterator = iterate_in_threadpool(iter(response_body))
            logger.error(f"Response Detail: {response_body[0].decode('utf-8')}")
        return response
    except Exception as e:
        logger.error(f"Error during request: {e}")
        return JSONResponse(status_code=500, content={"detail": "Internal Server Error"})
