"""FastAPI application for LLM Observatory."""

from __future__ import annotations

import logging
import os
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from slowapi.errors import RateLimitExceeded

from app import build_info
from app.api import agent as agent_api
from app.api import alerts as alerts_api
from app.api import analytics, evaluations, manitos_ingest, providers, traces
from app.api import costs as costs_api
from app.api import dataset_runs as dataset_runs_api
from app.api import datasets as datasets_api
from app.api import event_ingest as event_ingest_api
from app.api import governance as governance_api
from app.api import ingest_health as ingest_health_api
from app.api import otlp as otlp_api
from app.api import privacy as privacy_api
from app.api import project_config as project_config_api
from app.api import vcs as vcs_api
from app.auth import API_KEY, require_api_key
from app.db.postgres import engine
from app.limits import BodyLimitMiddleware
from app.ratelimit import limiter
from app.websocket import manager


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """Application lifespan handler."""
    import asyncio

    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

    from app.alerts import alerts_loop
    from app.auto_eval import auto_eval_loop
    from app.retention import retention_loop

    if not API_KEY:
        logging.getLogger("observatory").warning(
            "OBSERVATORY_API_KEY is not set: the API is open to anyone who can reach it. "
            "Keep it on loopback, or set a key before exposing it on a network."
        )
    retention = asyncio.create_task(
        retention_loop(engine)
    )  # returns at once unless OBSERVATORY_RETENTION_DAYS > 0
    alerting = asyncio.create_task(
        alerts_loop(async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False))
    )  # returns at once when OBSERVATORY_ALERTS=0
    scoring = asyncio.create_task(
        auto_eval_loop(async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False))
    )  # returns at once when OBSERVATORY_AUTO_EVAL=0
    try:
        yield
    finally:
        retention.cancel()
        alerting.cancel()
        scoring.cancel()
        import asyncio as _asyncio

        # a pass mid-commit used to race engine.dispose()
        await _asyncio.gather(retention, alerting, scoring, return_exceptions=True)
        await engine.dispose()


app = FastAPI(
    title="LLM Observatory",
    description="Open-source observability and telemetry platform for LLMs",
    version="0.3.0",
    lifespan=lifespan,
    # With a key configured the schema (delete, import and enforce routes) stayed public (audit
    # 2026-10-17).
    docs_url=None if API_KEY else "/docs",
    redoc_url=None if API_KEY else "/redoc",
    openapi_url=None if API_KEY else "/openapi.json",
)

# Rate limiter
app.state.limiter = limiter


def _rate_limit_handler(request: Request, exc: RateLimitExceeded) -> JSONResponse:
    return JSONResponse(
        status_code=429,
        content={
            "detail": "Rate limit exceeded",
            "retry_after": exc.detail,
        },
    )


app.add_exception_handler(RateLimitExceeded, _rate_limit_handler)  # type: ignore[arg-type]

app.add_middleware(BodyLimitMiddleware)

# CORS middleware - configurable via CORS_ORIGINS env var (comma-separated)
_cors_origins = os.getenv(
    "CORS_ORIGINS",
    "http://localhost:5173,http://localhost:3000",
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in _cors_origins.split(",")],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Include routers with authentication
_app_auth = Depends(require_api_key)
app.include_router(traces.router, prefix="/v1/traces", tags=["traces"], dependencies=[_app_auth])
app.include_router(
    evaluations.router,
    prefix="/v1/evaluations",
    tags=["evaluations"],
    dependencies=[_app_auth],
)
app.include_router(
    analytics.router,
    prefix="/v1/analytics",
    tags=["analytics"],
    dependencies=[_app_auth],
)
app.include_router(
    alerts_api.router,
    prefix="/v1/alerts",
    tags=["alerts"],
    dependencies=[_app_auth],
)
app.include_router(
    costs_api.router,
    prefix="/v1/costs",
    tags=["costs"],
    dependencies=[_app_auth],
)
app.include_router(
    vcs_api.router,
    prefix="/v1/vcs",
    tags=["vcs"],
    dependencies=[_app_auth],
)
app.include_router(
    dataset_runs_api.router,
    prefix="/v1/datasets",
    tags=["datasets"],
    dependencies=[_app_auth],
)
app.include_router(
    privacy_api.router,
    prefix="/v1/privacy",
    tags=["privacy"],
    dependencies=[_app_auth],
)
app.include_router(
    ingest_health_api.router,
    prefix="/v1/ingest",
    tags=["ingest"],
    dependencies=[_app_auth],
)
app.include_router(
    otlp_api.router,
    prefix="/v1/otlp",
    tags=["otlp"],
    dependencies=[_app_auth],
)
app.include_router(
    datasets_api.router,
    prefix="/v1/datasets",
    tags=["datasets"],
    dependencies=[_app_auth],
)
app.include_router(
    providers.router,
    prefix="/v1/providers",
    tags=["providers"],
    dependencies=[_app_auth],
)
app.include_router(
    governance_api.router,
    prefix="/v1/governance",
    tags=["governance"],
    dependencies=[_app_auth],
)
app.include_router(agent_api.router, prefix="/v1/agent", tags=["agent"], dependencies=[_app_auth])
app.include_router(
    manitos_ingest.router,
    prefix="/v1/ingest/manitos",
    tags=["manitos-ingest"],
    dependencies=[_app_auth],
)
app.include_router(
    event_ingest_api.router,
    prefix="/v1/ingest/events",
    tags=["event-ingest"],
    dependencies=[_app_auth],
)
app.include_router(
    project_config_api.router,
    prefix="/v1/projects",
    tags=["project-config"],
    dependencies=[_app_auth],
)


@app.get("/health")
async def health_check() -> dict:
    """Health check endpoint with database status."""
    from sqlalchemy import text

    from app.db import async_session

    db_status = "ok"
    try:
        async with async_session() as session:
            await session.execute(text("SELECT 1"))
    except Exception:
        db_status = "error"

    if db_status != "ok":
        # 200 "healthy" with db=error hid a broken database from systemd and monitors (audit
        # 2026-10-17)
        degraded = {
            "status": "degraded",
            "db": db_status,
            "version": "0.3.0",
            "build": build_info.BUILD_COMMIT,
        }
        return JSONResponse(status_code=503, content=degraded)
    return {
        "status": "healthy",
        "db": db_status,
        "version": "0.3.0",
        "build": build_info.BUILD_COMMIT,
    }


@app.get("/")
async def root() -> dict[str, str | None]:
    """Root endpoint. `build` is the short commit this process runs from, or null when unknown."""
    return {
        "name": "LLM Observatory",
        "version": "0.3.0",
        "docs": "/docs",
        "build": build_info.BUILD_COMMIT,
    }


@app.websocket("/ws/live")
async def websocket_endpoint(websocket: WebSocket) -> None:
    """WebSocket endpoint for real-time trace streaming."""
    from app.auth import websocket_authorized

    if not websocket_authorized(websocket):
        await websocket.close(code=1008)
        return
    await manager.connect(websocket)
    try:
        while True:
            data = await websocket.receive_text()
            await manager.send_personal(websocket, {"type": "pong", "data": data})
    except WebSocketDisconnect:
        await manager.disconnect(websocket)
