import httpx
import pytest

from cortexldap.config import Settings
from cortexldap.cortex_client import CortexClient, CortexUnavailableError


def build_settings(cortex_organization=None) -> Settings:
    return Settings(
        cortex_url="https://cortex.example.local:9001",
        cortex_service_api_key="test-key",
        cortex_organization=cortex_organization,
        cortex_verify_tls=True,
        cortex_http_timeout_seconds=5.0,
        cortex_user_page_size=100,
    )


@pytest.mark.asyncio
async def test_authenticate_returns_true_on_success() -> None:
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json={"id": "alice"}))
    with httpx.Client(transport=transport, base_url="https://cortex.example.local:9001") as http_client:
        client = CortexClient(settings=build_settings(), http_client=http_client)
        assert await client.authenticate("alice", "secret") is True


@pytest.mark.asyncio
async def test_authenticate_returns_false_on_invalid_credentials() -> None:
    transport = httpx.MockTransport(
        lambda request: httpx.Response(401, json={"type": "AuthenticationError"})
    )
    with httpx.Client(transport=transport, base_url="https://cortex.example.local:9001") as http_client:
        client = CortexClient(settings=build_settings(), http_client=http_client)
        assert await client.authenticate("alice", "wrong") is False


@pytest.mark.asyncio
async def test_authenticate_raises_when_cortex_is_unreachable() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("boom", request=request)

    transport = httpx.MockTransport(handler)
    with httpx.Client(transport=transport, base_url="https://cortex.example.local:9001") as http_client:
        client = CortexClient(settings=build_settings(), http_client=http_client)
        with pytest.raises(CortexUnavailableError):
            await client.authenticate("alice", "secret")


@pytest.mark.asyncio
async def test_list_users_uses_service_api_key() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"] == "Bearer test-key"
        return httpx.Response(200, json=[{"id": "alice", "name": "Alice"}])

    transport = httpx.MockTransport(handler)
    with httpx.Client(transport=transport, base_url="https://cortex.example.local:9001") as http_client:
        client = CortexClient(settings=build_settings(), http_client=http_client)
        users = await client.list_users()
        assert users == [{"id": "alice", "name": "Alice"}]


@pytest.mark.asyncio
async def test_list_users_uses_org_endpoint_for_orgadmin_key() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/organization/demo/user"
        return httpx.Response(200, json=[{"id": "alice", "name": "Alice"}])

    transport = httpx.MockTransport(handler)
    with httpx.Client(transport=transport, base_url="https://cortex.example.local:9001") as http_client:
        client = CortexClient(settings=build_settings(cortex_organization="demo"), http_client=http_client)
        users = await client.list_users()
        assert users == [{"id": "alice", "name": "Alice"}]


@pytest.mark.asyncio
async def test_list_users_raises_unavailable_on_forbidden() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/user":
            return httpx.Response(403, json={"message": "forbidden"})
        if request.url.path == "/api/organization":
            return httpx.Response(403, json={"message": "forbidden"})
        return httpx.Response(404, json={"message": "unexpected"})

    transport = httpx.MockTransport(handler)
    with httpx.Client(transport=transport, base_url="https://cortex.example.local:9001") as http_client:
        client = CortexClient(settings=build_settings(), http_client=http_client)
        with pytest.raises(CortexUnavailableError):
            await client.list_users()


@pytest.mark.asyncio
async def test_list_users_fallbacks_to_orgs_on_forbidden_global_endpoint() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/user":
            return httpx.Response(403, json={"message": "forbidden"})
        if request.url.path == "/api/organization":
            return httpx.Response(200, json=[{"name": "Corporate"}])
        if request.url.path == "/api/organization/Corporate/user":
            return httpx.Response(200, json=[{"id": "ldapuser", "name": "Ldap Bind User"}])
        return httpx.Response(404, json={"message": "unexpected"})

    transport = httpx.MockTransport(handler)
    with httpx.Client(transport=transport, base_url="https://cortex.example.local:9001") as http_client:
        client = CortexClient(settings=build_settings(), http_client=http_client)
        users = await client.list_users()
        assert users == [{"id": "ldapuser", "name": "Ldap Bind User"}]


@pytest.mark.asyncio
async def test_list_users_fallbacks_to_orgs_on_empty_global_result() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/user":
            return httpx.Response(200, json=[])
        if request.url.path == "/api/organization":
            return httpx.Response(200, json=[{"name": "Corporate"}])
        if request.url.path == "/api/organization/Corporate/user":
            return httpx.Response(200, json=[{"id": "ldapuser", "name": "Ldap Bind User"}])
        return httpx.Response(404, json={"message": "unexpected"})

    transport = httpx.MockTransport(handler)
    with httpx.Client(transport=transport, base_url="https://cortex.example.local:9001") as http_client:
        client = CortexClient(settings=build_settings(), http_client=http_client)
        users = await client.list_users()
        assert users == [{"id": "ldapuser", "name": "Ldap Bind User"}]


@pytest.mark.asyncio
async def test_list_users_pages_through_all_results() -> None:
    requests_seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests_seen.append(str(request.url))
        if request.url.path == "/api/user":
            return httpx.Response(200, json=[])
        if request.url.path == "/api/organization":
            return httpx.Response(200, json=[{"name": "Corporate"}])
        if request.url.path == "/api/organization/Corporate/user":
            if request.url.params.get("range") == "0-99":
                return httpx.Response(
                    200,
                    json=[{"id": str(i), "login": f"user{i}"} for i in range(100)],
                )
            if request.url.params.get("range") == "100-199":
                return httpx.Response(200, json=[{"id": "101", "login": "lmemini"}])
            return httpx.Response(200, json=[])
        return httpx.Response(404, json={"message": "unexpected"})

    transport = httpx.MockTransport(handler)
    settings = build_settings()
    settings.cortex_user_page_size = 100
    with httpx.Client(transport=transport, base_url="https://cortex.example.local:9001") as http_client:
        client = CortexClient(settings=settings, http_client=http_client)
        users = await client.list_users()
        assert any(user.get("login") == "lmemini" for user in users)
        assert any("range=0-99" in url for url in requests_seen)
        assert any("range=100-199" in url for url in requests_seen)
