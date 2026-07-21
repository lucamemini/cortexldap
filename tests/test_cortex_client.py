import httpx
import pytest

from cortexldap.config import Settings
from cortexldap.cortex_client import CortexClient, CortexUnavailableError


def build_settings() -> Settings:
    return Settings(
        CORTEX_URL="https://cortex.example.local:9001",
        CORTEX_SERVICE_API_KEY="test-key",
        CORTEX_VERIFY_TLS=True,
        CORTEX_HTTP_TIMEOUT_SECONDS=5.0,
    )


@pytest.mark.asyncio
async def test_authenticate_returns_true_on_success() -> None:
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json={"id": "alice"}))
    async with httpx.AsyncClient(transport=transport, base_url="https://cortex.example.local:9001") as http_client:
        client = CortexClient(settings=build_settings(), http_client=http_client)
        assert await client.authenticate("alice", "secret") is True


@pytest.mark.asyncio
async def test_authenticate_returns_false_on_invalid_credentials() -> None:
    transport = httpx.MockTransport(
        lambda request: httpx.Response(401, json={"type": "AuthenticationError"})
    )
    async with httpx.AsyncClient(transport=transport, base_url="https://cortex.example.local:9001") as http_client:
        client = CortexClient(settings=build_settings(), http_client=http_client)
        assert await client.authenticate("alice", "wrong") is False


@pytest.mark.asyncio
async def test_authenticate_raises_when_cortex_is_unreachable() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("boom", request=request)

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport, base_url="https://cortex.example.local:9001") as http_client:
        client = CortexClient(settings=build_settings(), http_client=http_client)
        with pytest.raises(CortexUnavailableError):
            await client.authenticate("alice", "secret")


@pytest.mark.asyncio
async def test_list_users_uses_service_api_key() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"] == "Bearer test-key"
        return httpx.Response(200, json=[{"id": "alice", "name": "Alice"}])

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport, base_url="https://cortex.example.local:9001") as http_client:
        client = CortexClient(settings=build_settings(), http_client=http_client)
        users = await client.list_users()
        assert users == [{"id": "alice", "name": "Alice"}]
