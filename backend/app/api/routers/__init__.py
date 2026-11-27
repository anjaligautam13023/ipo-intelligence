from app.api.routers import (
    admin,
    dashboard,
    ingest,
    ipos,
    learning,
    models,
    predictions,
    sources,
)

ALL_ROUTERS = (
    dashboard.router,
    ipos.router,
    predictions.router,
    ingest.router,
    sources.router,
    models.router,
    learning.router,
    admin.router,
)

__all__ = ["ALL_ROUTERS"]
