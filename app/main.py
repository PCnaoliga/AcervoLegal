from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.api import health, items, reviews, sync
from app.config import Settings, get_settings
from app.services.reviews_git import ReviewsGit
from app.services.storage.base import StorageError
from app.services.storage.gdrive import GoogleDriveDriver
from app.web import router as web


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        engine = create_async_engine(settings.database_url, pool_pre_ping=True)
        app.state.session_factory = async_sessionmaker(engine, expire_on_commit=False)
        app.state.drive = GoogleDriveDriver(settings)
        app.state.reviews = ReviewsGit(settings.reviews_repo_path, settings.reviews_auto_commit)
        try:
            yield
        finally:
            await engine.dispose()

    app = FastAPI(title="AcervoLegal", version="0.1.0", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["GET", "POST", "PUT", "PATCH"],
        allow_headers=["Content-Type"],
    )

    @app.exception_handler(StorageError)
    async def storage_error(_: Request, error: StorageError) -> JSONResponse:
        return JSONResponse(status_code=502, content={"detail": str(error)})

    app.include_router(health.router)
    app.include_router(items.router)
    app.include_router(reviews.router)
    app.include_router(sync.router)
    app.include_router(web.router)
    app.mount("/ui/static", StaticFiles(directory=web.WEB_ROOT / "static"), name="ui_static")
    return app


app = create_app()
