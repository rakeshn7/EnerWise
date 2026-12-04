import json
import os
from functools import lru_cache
from pathlib import Path
from typing import List

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


ROOT_DIR = Path(__file__).resolve().parents[3]
BACKEND_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=[str(ROOT_DIR / ".env"), str(BACKEND_DIR / ".env")],
        env_file_encoding="utf-8",
        extra="ignore",
    )

    APP_NAME: str = "Smart Energy Optimization Agent"
    APP_ENV: str = "development"
    LOG_LEVEL: str = "INFO"

    JWT_SECRET_KEY: str = "dev-only-change-before-production-use-64-chars-minimum-secret"
    JWT_ALGORITHM: str = "HS256"
    JWT_ACCESS_TOKEN_EXPIRE_MINUTES: int = 720

    DATABASE_URL: str = f"sqlite:///{(BACKEND_DIR / 'enerwise.db').as_posix()}"
    DB_FALLBACK_TO_SQLITE: bool = True
    SQLITE_FALLBACK_URL: str = f"sqlite:///{(BACKEND_DIR / 'enerwise.db').as_posix()}"

    REDIS_URL: str = ""
    REDIS_ENABLED: bool = False

    ENABLE_DEMO_SEED: bool = True
    DEMO_USER_EMAIL: str = "facility.manager@enerwise.io"
    DEMO_USER_PASSWORD: str = "EnerWiseDemo2026!"
    DEFAULT_SIMULATION_SPEED: float = 1.0

    RL_MODELS_DIR: str = str((BACKEND_DIR / "data" / "rl_models").as_posix())
    RL_DEFAULT_TIMESTEPS: int = 3000
    OPEN_METEO_ENABLED: bool = False
    OPEN_METEO_LATITUDE: float = 12.9716
    OPEN_METEO_LONGITUDE: float = 77.5946

    CORS_ORIGINS: List[str] = ["http://localhost:5173", "http://127.0.0.1:5173"]

    @field_validator("CORS_ORIGINS", mode="before")
    @classmethod
    def parse_cors_origins(cls, value: object) -> List[str]:
        if isinstance(value, str):
            stripped = value.strip()
            if not stripped:
                return []
            if stripped.startswith("["):
                return json.loads(stripped)
            return [origin.strip() for origin in stripped.split(",") if origin.strip()]
        if isinstance(value, list):
            return [str(v) for v in value]
        return ["http://localhost:5173"]


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    if settings.APP_ENV.lower() == "production":
        if (
            "dev-only" in settings.JWT_SECRET_KEY
            or len(settings.JWT_SECRET_KEY.strip()) < 32
        ):
            raise RuntimeError(
                "JWT_SECRET_KEY must be at least 32 characters and non-default in production."
            )
        if "*" in settings.CORS_ORIGINS:
            raise RuntimeError(
                "Wildcard CORS origins are disallowed when credentials are enabled in production."
            )
    return settings
