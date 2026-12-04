from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.router import api_router
from app.core.config import get_settings
from app.core.logging import logger
from app.database.base import Base
from app.database.seed import seed_database
from app.database.session import SessionLocal, engine
import app.models  # noqa: F401


def initialize_database() -> None:
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        seed_database(db)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    logger.info("Initializing Smart Energy Optimization Agent backend...")
    initialize_database()
    yield
    logger.info("Shutting down Smart Energy Optimization Agent backend.")


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title=settings.APP_NAME,
        version="1.0.0",
        description=(
            "Hardware-agnostic building energy demand forecasting, Rule-Based Control (RBC), "
            "and Model Predictive Control (MPC) platform for Airports and Commercial Hotels."
        ),
        docs_url="/docs",
        redoc_url="/redoc",
        openapi_url="/openapi.json",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.CORS_ORIGINS,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(api_router)
    return app


app = create_app()
