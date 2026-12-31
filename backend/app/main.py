from __future__ import annotations

import asyncio
import json
import logging
import re
import time
import uuid
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from app.api.router import api_router
from app.core.cache import cache
from app.core.config import get_settings
from app.core.db import Base, dispose_engine, get_engine, get_session_factory
from app.core.deps import get_optional_user, permissions_for
from app.models import User
from app.services import checkout, rates
from app.services.worker import worker_loop

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("hoshcard")
# Provider request URLs can contain API keys.
logging.getLogger("httpx").setLevel(logging.WARNING)


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    settings.validate_startup()
    await cache.connect()
    if settings.database_url.startswith("sqlite"):
        async with get_engine().begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
    stop_event = asyncio.Event()
    worker_task: asyncio.Task | None = None
    if settings.enable_embedded_worker:
        worker_task = asyncio.create_task(worker_loop(stop_event, max(1, settings.worker_interval_seconds)))
    try:
        yield
    finally:
        stop_event.set()
        if worker_task is not None:
            try:
                await asyncio.wait_for(worker_task, timeout=15)
            except TimeoutError:
                worker_task.cancel()
                try:
                    await worker_task
                except (asyncio.CancelledError, Exception):  # noqa: BLE001
                    pass
            except (asyncio.CancelledError, Exception):  # noqa: BLE001
                pass
        await cache.close()
        await dispose_engine()


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title=f"{settings.store.name} API",
        version="1.0.0",
        docs_url=None if settings.is_production else "/docs",
        openapi_url=None if settings.is_production else "/openapi.json",
        redoc_url=None,
        lifespan=lifespan,
    )
    allowed_origins = settings.cors_origin_list or (
        [] if settings.is_production else ["http://localhost:3000"]
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=allowed_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=[
            "Authorization",
            "Content-Type",
            "Idempotency-Key",
            "X-Guest-Token",
            "X-Request-ID",
            "X-Store-Profile",
            "X-Cart-Revision",
        ],
    )
    @app.middleware("http")
    async def correlate(request, call_next):
        supplied = request.headers.get("x-request-id","")
        uid = supplied if re.fullmatch(r"[a-zA-Z0-9._-]{8,80}",supplied) else uuid.uuid4().hex
        request.state.request_id = uid
        start = time.perf_counter()
        status = 500
        try:
            response = await call_next(request)
            status = response.status_code
            response.headers["X-Request-ID"] = uid
            response.headers.setdefault("X-Content-Type-Options", "nosniff")
            response.headers.setdefault("Referrer-Policy", "no-referrer")
            response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
            return response
        finally:
            # Use route templates only. Never log query strings, tokens, addresses or payment identifiers.
            logger.info(json.dumps(dict(event="request", request_id=uid, method=request.method,
                route=getattr(request.scope.get("route"),"path","unknown"), status=status,
                elapsed_ms=round((time.perf_counter()-start)*1000,1))))

    app.include_router(api_router)

    @app.get("/healthz")
    async def healthz() -> dict:
        return {"status": "ok", "service": f"{settings.store.id}-api"}

    @app.get("/readyz")
    async def readyz() -> dict:
        try:
            async with asyncio.timeout(4), get_session_factory()() as session:
                await session.execute(text("SELECT session_version FROM users LIMIT 1"))
                if not await cache.ping():
                    raise RuntimeError("cache unavailable")
        except Exception:
            raise HTTPException(503, "not ready") from None
        return {"status": "ready"}

    @app.get("/healthz/deep")
    @app.get("/api/healthz/deep")
    async def healthz_deep(user: User | None = Depends(get_optional_user)) -> dict:
        if settings.is_production and (user is None or "settings" not in permissions_for(user)):
            raise HTTPException(404, "Not found")
        checks: dict[str, dict] = {}
        try:
            async with get_session_factory()() as session:
                await session.execute(text("SELECT 1"))
            checks["database"] = {"ok": True}
        except Exception:  # noqa: BLE001
            logger.exception("Deep healthcheck DB error")
            checks["database"] = {"ok": False}

        cache_ok = await cache.ping()
        checks["cache"] = {"ok": cache_ok, "backend": "redis" if cache._redis is not None else "memory"}

        if "ai" in settings.store.features:
            try:
                rate_info = await rates.get_rate()
                checks["rates"] = {"ok": True, "source": rate_info.source, "stale": rate_info.stale}
            except Exception:  # noqa: BLE001
                checks["rates"] = {"ok": False}

        live = settings.is_production and (checkout.rial_enabled() or checkout.crypto_enabled())
        checks["payments"] = {
            "ok": live, "mode": "configured" if live else ("wallet_only" if settings.is_production else "development"),
        }
        checks["email"] = {"ok": settings.email_enabled}

        all_ok = all(item.get("ok", False) for item in checks.values())
        return {
            "status": "ok" if all_ok else "degraded",
            "service": f"{settings.store.id}-api",
            "checks": checks,
        }

    return app


app = create_app()
