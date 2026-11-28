"""HTTP routes only. Business logic lives in the modules under app/."""

from fastapi import FastAPI

from app.config import settings
from app.intake.router import router as ingest_router

app = FastAPI(title=settings.app_name, version=settings.app_version)
app.include_router(ingest_router)


@app.get("/health")
def health() -> dict[str, str]:
    """Liveness probe used by Docker HEALTHCHECK and by CI smoke tests."""
    return {"status": "ok", "version": settings.app_version}
