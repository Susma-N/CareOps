"""
CareOps — Unified Operations Platform
FastAPI Backend
"""
from contextlib import asynccontextmanager
import logging
import time
import uuid

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.api.v1 import (
    auth,
    automation,
    bookings,
    contacts,
    dashboard,
    forms,
    inbox,
    inventory,
    public,
    workspace,
)
from app.core.config import settings
from app.core.database import engine

logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info(f"Starting {settings.PROJECT_NAME} v{settings.VERSION} ({settings.ENVIRONMENT})")
    # Schema is managed exclusively via Alembic migrations (`alembic upgrade head`).
    yield
    await engine.dispose()
    logger.info("Shutdown complete")


app = FastAPI(
    title="CareOps API",
    version=settings.VERSION,
    description="Unified Business Operations Platform API",
    lifespan=lifespan,
    docs_url="/api/docs",
    redoc_url="/api/redoc",
    openapi_url="/api/openapi.json",
)

cors_kwargs = {
    "allow_origins": settings.ALLOWED_ORIGINS,
    "allow_credentials": True,
    "allow_methods": ["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    "allow_headers": ["Authorization", "Content-Type", "Accept", "X-Request-ID"],
    "expose_headers": ["X-Request-ID", "X-Response-Time"],
}
if settings.ALLOWED_ORIGIN_REGEX:
    cors_kwargs["allow_origin_regex"] = settings.ALLOWED_ORIGIN_REGEX

app.add_middleware(CORSMiddleware, **cors_kwargs)


@app.middleware("http")
async def request_context_middleware(request, call_next):
    req_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex[:16]
    request.state.request_id = req_id
    t0 = time.perf_counter()
    response = await call_next(request)
    ms = (time.perf_counter() - t0) * 1000
    logger.info(
        f"[{req_id}] {request.method} {request.url.path} -> {response.status_code} ({ms:.1f}ms)"
    )
    response.headers["X-Request-ID"] = req_id
    response.headers["X-Response-Time"] = f"{ms:.1f}ms"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    return response


@app.exception_handler(Exception)
async def global_handler(request, exc):
    req_id = getattr(request.state, "request_id", "unknown")
    logger.error(f"[{req_id}] Unhandled error on {request.url.path}: {type(exc).__name__}", exc_info=True)
    return JSONResponse(
        status_code=500,
        content={"detail": "Internal server error", "request_id": req_id},
    )


@app.get("/health", tags=["Health"])
async def health():
    db_ok = True
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception:
        db_ok = False
    return {
        "status": "healthy" if db_ok else "degraded",
        "database": "connected" if db_ok else "unavailable",
        "version": settings.VERSION,
        "service": "CareOps API",
        "integrations": {
            "email": settings.email_configured,
            "sms": settings.sms_configured,
            "ai": settings.ai_configured,
            "redis": bool(settings.REDIS_URL),
        },
    }


@app.get("/", tags=["Root"])
async def root():
    return {"message": "CareOps API", "docs": "/api/docs", "health": "/health"}


app.include_router(auth.router, prefix="/api/v1/auth", tags=["Auth"])
app.include_router(workspace.router, prefix="/api/v1/workspace", tags=["Workspace"])
app.include_router(contacts.router, prefix="/api/v1/contacts", tags=["Contacts"])
app.include_router(bookings.router, prefix="/api/v1/bookings", tags=["Bookings"])
app.include_router(inbox.router, prefix="/api/v1/inbox", tags=["Inbox"])
app.include_router(forms.router, prefix="/api/v1/forms", tags=["Forms"])
app.include_router(inventory.router, prefix="/api/v1/inventory", tags=["Inventory"])
app.include_router(dashboard.router, prefix="/api/v1/dashboard", tags=["Dashboard"])
app.include_router(automation.router, prefix="/api/v1/automation", tags=["Automation"])
app.include_router(public.router, prefix="/api/v1/public", tags=["Public"])
