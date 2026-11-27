from __future__ import annotations

from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.routers import ALL_ROUTERS
from app.core.config import settings
from app.core.errors import INSUFFICIENT_EVIDENCE_MESSAGE, PlatformError
from app.core.logging import configure_logging, get_logger
from app.jobs.scheduler import shutdown_scheduler, start_scheduler

log = get_logger(__name__)

DESCRIPTION = """
Evidence-driven analysis of Indian Mainboard IPOs.

What this service will not do:

* It will not publish a listing-gain number without a calibration fitted on verified
  listing outcomes. Until enough outcomes exist it returns
  "Insufficient verified evidence to generate a reliable listing gain estimate."
* It will not store a figure without provenance, and it will not fill a missing input
  with a default.
* It will not treat a grey market premium as exchange data, and it uses that signal in
  a prediction only while a backtest shows it lowers out-of-sample error.
* It will not train on an unverified outcome, and it will not use any input dated after
  a prediction's timestamp.
"""


@asynccontextmanager
async def lifespan(app: FastAPI):
    configure_logging()
    log.info("Starting %s in %s mode", settings.app_name, settings.environment)
    start_scheduler()
    try:
        yield
    finally:
        shutdown_scheduler()


app = FastAPI(
    title=settings.app_name,
    description=DESCRIPTION,
    version="0.1.0",
    lifespan=lifespan,
    docs_url="/docs",
    openapi_url="/openapi.json",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(PlatformError)
async def platform_error_handler(request: Request, exc: PlatformError) -> JSONResponse:
    """Map a domain error to a structured response that names what was missing."""
    payload: dict[str, Any] = {"error": exc.code, "message": exc.message, "detail": exc.detail}
    if exc.code == "insufficient_evidence":
        payload["message"] = INSUFFICIENT_EVIDENCE_MESSAGE
    return JSONResponse(status_code=exc.status_code, content=payload)


for router in ALL_ROUTERS:
    app.include_router(router, prefix=settings.api_prefix)


@app.get("/", tags=["meta"])
def root() -> dict[str, Any]:
    return {
        "name": settings.app_name,
        "version": "0.1.0",
        "api_prefix": settings.api_prefix,
        "docs": "/docs",
        "insufficient_evidence_message": INSUFFICIENT_EVIDENCE_MESSAGE,
    }


@app.get("/health", tags=["meta"])
def health() -> dict[str, str]:
    return {"status": "ok"}
