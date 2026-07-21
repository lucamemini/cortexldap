from typing import Any, Dict, List, Optional

import httpx
from twisted.internet.threads import deferToThread

from .audit import AuditLogger
from .config import Settings, get_settings


class CortexUnavailableError(Exception):
    """Raised when Cortex cannot be reached or is unavailable."""


class CortexUnexpectedResponseError(Exception):
    """Raised when Cortex returns an unexpected non-auth response."""


class CortexClient:
    def __init__(
        self,
        settings: Optional[Settings] = None,
        http_client: Optional[httpx.Client] = None,
        audit_logger: Optional[AuditLogger] = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._audit = audit_logger
        self._http = http_client or httpx.Client(
            base_url=self._settings.cortex_url,
            verify=self._settings.cortex_verify_tls,
            timeout=self._settings.cortex_http_timeout_seconds,
        )
        self._owns_client = http_client is None

    async def authenticate(self, username: str, password: str) -> bool:
        if self._audit is not None:
            await self._audit.monitor(
                "monitor_auth_start",
                user=username,
                cortex_url=self._settings.cortex_url,
                verify_tls=self._settings.cortex_verify_tls,
            )
        try:
            result = await deferToThread(self._authenticate_sync, username, password)
        except Exception as exc:
            if self._audit is not None:
                await self._audit.monitor(
                    "monitor_auth_exception",
                    user=username,
                    error_type=exc.__class__.__name__,
                    error=str(exc),
                )
            raise

        if self._audit is not None:
            await self._audit.monitor("monitor_auth_result", user=username, authenticated=result)
        return result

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
        endpoint = self._users_endpoint()
        if self._audit is not None:
            await self._audit.monitor(
                "monitor_list_users_start",
                cortex_url=self._settings.cortex_url,
                verify_tls=self._settings.cortex_verify_tls,
                endpoint=endpoint,
            )
        try:
            users = await deferToThread(self._list_users_sync_with_endpoint, endpoint)
        except Exception as exc:
            if self._audit is not None:
                await self._audit.monitor(
                    "monitor_list_users_exception",
                    error_type=exc.__class__.__name__,
                    error=str(exc),
                )
            raise

        if self._audit is not None:
            await self._audit.monitor("monitor_list_users_result", count=len(users))
        return users

    def _list_users_sync(self) -> List[Dict[str, Any]]:
        endpoint = self._users_endpoint()
        return self._list_users_sync_with_endpoint(endpoint)

    def _list_users_sync_with_endpoint(self, endpoint: str) -> List[Dict[str, Any]]:
        try:
            response = self._http.get(
                endpoint,
                headers={"Authorization": f"Bearer {self._settings.cortex_service_api_key}"},
            )
        except httpx.HTTPError as exc:
            raise CortexUnavailableError("Unable to reach Cortex user endpoint") from exc

        # For LDAP consumers, any failure on user listing is treated as upstream
        # unavailability/misconfiguration rather than protocol errors.
        if response.status_code in {401, 403}:
            raise CortexUnavailableError(
                "Cortex user API unauthorized (check CORTEX_SERVICE_API_KEY permissions and endpoint scope)"
            )

        if response.status_code >= 400:
            raise CortexUnavailableError(f"Cortex user API failed with status {response.status_code}")

        return response.json()

    def _users_endpoint(self) -> str:
        org = self._settings.cortex_organization
        if org:
            return "/api/organization/{}/user".format(org)
        return "/api/user"

    async def close(self) -> None:
        if self._owns_client:
            self._http.close()
