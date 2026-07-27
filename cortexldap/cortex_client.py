import asyncio
from typing import Any, Dict, List, Optional

import httpx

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
            result = await self._run_in_thread(self._authenticate_sync, username, password)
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
            users = await self._run_in_thread(self._list_users_sync_with_endpoint, endpoint)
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

    async def list_users_cross_scope(self) -> List[Dict[str, Any]]:
        if self._audit is not None:
            await self._audit.monitor(
                "monitor_list_users_cross_scope_start",
                cortex_url=self._settings.cortex_url,
                verify_tls=self._settings.cortex_verify_tls,
            )
        try:
            users = await self._run_in_thread(self._list_users_cross_scope_sync)
        except Exception as exc:
            if self._audit is not None:
                await self._audit.monitor(
                    "monitor_list_users_cross_scope_exception",
                    error_type=exc.__class__.__name__,
                    error=str(exc),
                )
            raise

        if self._audit is not None:
            await self._audit.monitor("monitor_list_users_cross_scope_result", count=len(users))
        return users

    def _list_users_sync(self) -> List[Dict[str, Any]]:
        endpoint = self._users_endpoint()
        return self._list_users_sync_with_endpoint(endpoint)

    def _list_users_sync_with_endpoint(self, endpoint: str) -> List[Dict[str, Any]]:
        page_size = max(1, int(getattr(self._settings, "cortex_user_page_size", 100)))

        try:
            users = self._fetch_users_paged(endpoint, page_size)
        except CortexUnavailableError:
            if endpoint == "/api/user":
                return self._list_users_from_organizations()
            raise

        if users:
            return users

        if endpoint == "/api/user":
            # Some org-scoped keys can return 200 + [] on /api/user.
            return self._list_users_from_organizations(fallback_if_empty=True)

        return users

    def _fetch_users(self, endpoint: str) -> List[Dict[str, Any]]:
        return self._parse_users_response(self._fetch_users_response(endpoint))

    def _fetch_users_paged(self, endpoint: str, page_size: int) -> List[Dict[str, Any]]:
        users: List[Dict[str, Any]] = []
        start = 0

        while True:
            end = start + page_size - 1
            response = self._fetch_users_response(
                "{}?range={}-{}".format(endpoint, start, end)
            )
            page_users = self._parse_users_response(response)
            if not page_users:
                break

            users.extend(page_users)
            if len(page_users) < page_size:
                break

            start += page_size

        return users

    def _fetch_users_response(self, endpoint: str) -> httpx.Response:
        try:
            response = self._http.get(
                endpoint,
                headers={"Authorization": f"Bearer {self._settings.cortex_service_api_key}"},
            )
        except httpx.HTTPError as exc:
            raise CortexUnavailableError("Unable to reach Cortex user endpoint") from exc

        return response

    def _parse_users_response(self, response: httpx.Response) -> List[Dict[str, Any]]:
        if response.status_code in {401, 403}:
            raise CortexUnavailableError(
                "Cortex user API unauthorized (check CORTEX_SERVICE_API_KEY permissions and endpoint scope)"
            )

        if response.status_code >= 400:
            raise CortexUnavailableError(f"Cortex user API failed with status {response.status_code}")

        payload = response.json()
        if isinstance(payload, list):
            return payload
        return []

    def _list_users_from_organizations(self, fallback_if_empty: bool = False) -> List[Dict[str, Any]]:
        organization_names = self._list_organization_names()
        if not organization_names:
            if fallback_if_empty:
                return []
            raise CortexUnavailableError(
                "Cortex user API unauthorized (check CORTEX_SERVICE_API_KEY permissions and endpoint scope)"
            )

        merged: Dict[str, Dict[str, Any]] = {}
        page_size = max(1, int(getattr(self._settings, "cortex_user_page_size", 100)))
        for org in organization_names:
            endpoint = "/api/organization/{}/user".format(org)
            users = self._fetch_users_paged(endpoint, page_size)
            for user in users:
                key = str(user.get("id") or user.get("login") or user.get("name") or "")
                if key:
                    merged[key] = user

        return list(merged.values())

    def _list_users_cross_scope_sync(self) -> List[Dict[str, Any]]:
        merged: Dict[str, Dict[str, Any]] = {}
        page_size = max(1, int(getattr(self._settings, "cortex_user_page_size", 100)))

        for user in self._list_users_sync():
            key = str(user.get("id") or user.get("login") or user.get("name") or "")
            if key:
                merged[key] = user

        organization_names = self._list_organization_names()
        for org in organization_names:
            endpoint = "/api/organization/{}/user".format(org)
            try:
                users = self._fetch_users_paged(endpoint, page_size)
            except CortexUnavailableError:
                continue

            for user in users:
                key = str(user.get("id") or user.get("login") or user.get("name") or "")
                if key:
                    merged[key] = user

        return list(merged.values())

    def _list_organization_names(self) -> List[str]:
        try:
            response = self._http.get(
                "/api/organization",
                headers={"Authorization": f"Bearer {self._settings.cortex_service_api_key}"},
            )
        except httpx.HTTPError as exc:
            raise CortexUnavailableError("Unable to reach Cortex organization endpoint") from exc

        if response.status_code in {401, 403}:
            return []
        if response.status_code >= 400:
            raise CortexUnavailableError(
                f"Cortex organization API failed with status {response.status_code}"
            )

        payload = response.json()
        if not isinstance(payload, list):
            return []

        organizations: List[str] = []
        for item in payload:
            if not isinstance(item, dict):
                continue
            name = item.get("name") or item.get("id")
            if isinstance(name, str) and name:
                organizations.append(name)
        return organizations

    def _users_endpoint(self) -> str:
        org = self._settings.cortex_organization
        if org:
            return "/api/organization/{}/user".format(org)
        return "/api/user"

    async def _run_in_thread(self, func, *args):
        if hasattr(asyncio, "to_thread"):
            return await asyncio.to_thread(func, *args)

        # Python 3.6/3.7 compatibility: use the active event loop executor.
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, func, *args)

    async def close(self) -> None:
        if self._owns_client:
            self._http.close()
