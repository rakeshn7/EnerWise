import json
from typing import Any, Optional

from app.core.config import get_settings
from app.core.logging import logger

try:
    import redis  # type: ignore
except ImportError:
    redis = None  # type: ignore


class CacheService:
    """Optional Redis cache with graceful in-process fallback."""

    def __init__(self) -> None:
        settings = get_settings()
        self._client = None
        self._enabled = False
        if settings.REDIS_ENABLED and settings.REDIS_URL and redis is not None:
            try:
                client = redis.Redis.from_url(
                    settings.REDIS_URL,
                    decode_responses=True,
                    socket_connect_timeout=1.0,
                    socket_timeout=1.0,
                )
                client.ping()
                self._client = client
                self._enabled = True
                logger.info("Connected to Redis cache at %s", settings.REDIS_URL)
            except Exception as exc:
                logger.warning(
                    "Redis unavailable (%s); continuing without Redis cache.", exc
                )

    @property
    def is_redis_connected(self) -> bool:
        return self._enabled and self._client is not None

    def get_json(self, key: str) -> Optional[Any]:
        if not self.is_redis_connected:
            return None
        try:
            raw = self._client.get(key)  # type: ignore[union-attr]
            return json.loads(raw) if raw else None
        except Exception as exc:
            logger.debug("Redis get failed for %s: %s", key, exc)
            return None

    def set_json(self, key: str, value: Any, ttl_seconds: int = 30) -> None:
        if not self.is_redis_connected:
            return
        try:
            self._client.setex(key, ttl_seconds, json.dumps(value, default=str))  # type: ignore[union-attr]
        except Exception as exc:
            logger.debug("Redis set failed for %s: %s", key, exc)

    def delete(self, key: str) -> None:
        if not self.is_redis_connected:
            return
        try:
            self._client.delete(key)  # type: ignore[union-attr]
        except Exception as exc:
            logger.debug("Redis delete failed for %s: %s", key, exc)


cache_service = CacheService()
