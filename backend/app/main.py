"""OraRaksha v2 FastAPI application factory."""
from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import admin, auth, downloads, health, jobs, projects, standalone, system, uploads, viewer
from app.api import license as license_api
from app.config import ensure_runtime_dirs, settings
from app.db.base import Base
from app.db.session import engine


@asynccontextmanager
async def lifespan(_app: FastAPI):
    ensure_runtime_dirs()
    if settings.auto_create_tables:
        Base.metadata.create_all(bind=engine)
    yield
    engine.dispose()


def create_app() -> FastAPI:
    prefix = settings.resolved_api_prefix()
    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        lifespan=lifespan,
        max_body_size=settings.upload_chunk_size + 1024 * 1024,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.allowed_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    api_router = APIRouter(prefix=prefix)
    api_router.include_router(health.router)
    api_router.include_router(auth.router)
    api_router.include_router(admin.router)
    api_router.include_router(projects.router)
    api_router.include_router(uploads.router)
    api_router.include_router(jobs.router)
    api_router.include_router(viewer.router)
    api_router.include_router(downloads.router)
    api_router.include_router(standalone.router)
    api_router.include_router(system.router)
    api_router.include_router(license_api.router)
    app.include_router(api_router)
    return app


app = create_app()
