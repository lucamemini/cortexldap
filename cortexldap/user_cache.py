from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from cachetools import TTLCache

from .config import Settings, get_settings


DEFAULT_CACHE_TTL_SECONDS = 60
DEFAULT_CACHE_MAX_SIZE = 200


class UserCache:
    def __init__(
        self,
        settings: Settings | None = None,
        ttl_seconds: int | None = None,
        max_size: int | None = None,
    ) -> None:
        if settings is not None:
            resolved_ttl = ttl_seconds if ttl_seconds is not None else settings.cache_ttl_seconds
            resolved_max = max_size if max_size is not None else settings.cache_max_size
        elif ttl_seconds is not None or max_size is not None:
            resolved_ttl = ttl_seconds if ttl_seconds is not None else DEFAULT_CACHE_TTL_SECONDS
            resolved_max = max_size if max_size is not None else DEFAULT_CACHE_MAX_SIZE
        else:
            current_settings = get_settings()
            resolved_ttl = current_settings.cache_ttl_seconds
            resolved_max = current_settings.cache_max_size

        self._cache: TTLCache[str, list[dict[str, Any]]] = TTLCache(
            maxsize=resolved_max,
            ttl=resolved_ttl,
        )

    async def get_or_load(self, key: str, loader: Callable[[], Awaitable[Any]]) -> Any:
        if key in self._cache:
            return self._cache[key]

        value = await loader()
        self._cache[key] = value
        return value
