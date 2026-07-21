from typing import Any, Dict, List, Optional

import httpx
from twisted.internet.threads import deferToThread

from .config import Settings, get_settings


class CortexUnavailableError(Exception):
    """Raised when Cortex cannot be reached or is unavailable."""


class CortexUnexpectedResponseError(Exception):
    """Raised when Cortex returns an unexpected non-auth response."""


class CortexClient:
    def __init__(self, settings: Optional[Settings] = None, http_client: Optional[httpx.Client] = None) -> None:
        self._settings = settings or get_settings()
        self._http = http_client or httpx.Client(
            base_url=self._settings.cortex_url,
            verify=self._settings.cortex_verify_tls,
            timeout=self._settings.cortex_http_timeout_seconds,
        )
        self._owns_client = http_client is None

    async def authenticate(self, username: str, password: str) -> bool:
        return await deferToThread(self._authenticate_sync, username, password)

    def _authenticate_sync(self, username: str, password: str) -> bool:
        try:
            response = self._http.post(
                "/api/login",
                json={"user": username, "password": password},
            )
        except httpx.HTTPError as exc:
            raise CortexUnavailableError("Unable to reach Cortex login endpoint") from exc

        if response.status_code == 200:
            return True
        if response.status_code in {401, 403}:
            return False
        if response.status_code >= 500:
            raise CortexUnavailableError(f"Cortex login failed with status {response.status_code}")
        raise CortexUnexpectedResponseError(
            f"Unexpected Cortex login response: {response.status_code} {response.text}"
        )

    async def list_users(self) -> List[Dict[str, Any]]:
        return await deferToThread(self._list_users_sync)

    def _list_users_sync(self) -> List[Dict[str, Any]]:
        try:
            response = self._http.get(
                "/api/user",
                headers={"Authorization": f"Bearer {self._settings.cortex_service_api_key}"},
            )
        except httpx.HTTPError as exc:
            raise CortexUnavailableError("Unable to reach Cortex user endpoint") from exc

        if response.status_code >= 500:
            raise CortexUnavailableError(f"Cortex user API failed with status {response.status_code}")

        response.raise_for_status()
        return response.json()

    async def close(self) -> None:
        if self._owns_client:
            self._http.close()
