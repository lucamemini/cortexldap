from types import SimpleNamespace
from typing import Dict, List, Tuple

import pytest
from ldaptor.protocols.ldap import ldaperrors
from ldaptor.protocols.pureldap import LDAPSearchResultDone, LDAPSearchResultEntry

from cortexldap.handler import CortexLDAPServer


class FakeAuditLogger:
    def __init__(self) -> None:
        self.events: List[Tuple[str, dict]] = []

    async def log(self, event: str, **fields) -> None:
        self.events.append((event, fields))


class SuccessfulClient:
    async def authenticate(self, username: str, password: str) -> bool:
        assert username == "alice"
        assert password == "secret"
        return True


class RejectingClient:
    async def authenticate(self, username: str, password: str) -> bool:
        return False


class ListingClient:
    def __init__(self) -> None:
        self.list_calls = 0

    async def authenticate(self, username: str, password: str) -> bool:
        return True

    async def list_users(self):
        self.list_calls += 1
        return [
            {"id": "42", "login": "alice", "email": "alice@example.local", "name": "Alice"},
            {"id": "43", "login": "bob", "email": "bob@example.local", "name": "Bob"},
        ]


class ScopedThenCrossScopeClient:
    def __init__(self) -> None:
        self.list_calls = 0
        self.cross_calls = 0

    async def authenticate(self, username: str, password: str) -> bool:
        return True

    async def list_users(self):
        self.list_calls += 1
        return [
            {"id": "42", "login": "alice", "email": "alice@example.local", "name": "Alice"},
        ]

    async def list_users_cross_scope(self):
        self.cross_calls += 1
        return [
            {"id": "42", "login": "alice", "email": "alice@example.local", "name": "Alice"},
            {"id": "99", "login": "lmemini", "email": "lmemini@example.local", "name": "Luca"},
        ]


def test_extract_cn_from_bind_dn() -> None:
    server = CortexLDAPServer(cortex_client=SuccessfulClient(), audit_logger=FakeAuditLogger())
    assert server._extract_cn(b"cn=alice,dc=cortex,dc=local") == "alice"


def test_extract_cn_from_simple_bind_username() -> None:
    server = CortexLDAPServer(cortex_client=SuccessfulClient(), audit_logger=FakeAuditLogger())
    assert server._extract_cn(b"alice") == "alice"


@pytest.mark.asyncio
async def test_bind_success_replies_with_success_response() -> None:
    replies = []
    audit = FakeAuditLogger()
    server = CortexLDAPServer(cortex_client=SuccessfulClient(), audit_logger=audit)
    request = SimpleNamespace(dn=b"cn=alice,dc=cortex,dc=local", auth=b"secret")

    await server._handle_bind(request, replies.append)

    assert len(replies) == 1
    assert replies[0].resultCode == 0
    assert audit.events == [("bind_success", {"user": "alice"})]


@pytest.mark.asyncio
async def test_bind_success_with_simple_username() -> None:
    replies = []
    audit = FakeAuditLogger()
    server = CortexLDAPServer(cortex_client=SuccessfulClient(), audit_logger=audit)
    request = SimpleNamespace(dn=b"alice", auth=b"secret")

    await server._handle_bind(request, replies.append)

    assert len(replies) == 1
    assert replies[0].resultCode == 0
    assert audit.events == [("bind_success", {"user": "alice"})]


@pytest.mark.asyncio
async def test_bind_failure_raises_invalid_credentials() -> None:
    audit = FakeAuditLogger()
    server = CortexLDAPServer(cortex_client=RejectingClient(), audit_logger=audit)
    request = SimpleNamespace(dn=b"cn=alice,dc=cortex,dc=local", auth=b"wrong")

    with pytest.raises(ldaperrors.LDAPInvalidCredentials):
        await server._handle_bind(request, lambda _: None)

    assert audit.events == [("bind_failure", {"user": "alice"})]


@pytest.mark.asyncio
async def test_bind_invalid_dn_is_logged() -> None:
    audit = FakeAuditLogger()
    server = CortexLDAPServer(cortex_client=RejectingClient(), audit_logger=audit)
    request = SimpleNamespace(dn=b"ou=people", auth=b"wrong")

    with pytest.raises(ldaperrors.LDAPInvalidDNSyntax):
        await server._handle_bind(request, lambda _: None)

    assert audit.events == [("bind_failure", {"dn": "ou=people", "reason": "invalid_dn"})]


def _extract_entry_attributes(entry: LDAPSearchResultEntry) -> Dict[str, List[str]]:
    attrs: Dict[str, List[str]] = {}
    for key, values in entry.attributes:
        attrs[key.decode("utf-8")] = [item.decode("utf-8") for item in values]
    return attrs


@pytest.mark.asyncio
async def test_search_returns_filtered_user_and_done_message() -> None:
    replies = []
    audit = FakeAuditLogger()
    client = ListingClient()
    server = CortexLDAPServer(cortex_client=client, audit_logger=audit)
    request = SimpleNamespace(filter="(uid=42)", baseObject=b"dc=cortex,dc=local")

    await server._handle_search(request, replies.append)

    assert len(replies) == 2
    assert isinstance(replies[0], LDAPSearchResultEntry)
    assert isinstance(replies[1], LDAPSearchResultDone)

    attrs = _extract_entry_attributes(replies[0])
    assert attrs["cn"] == ["alice"]
    assert attrs["uid"] == ["42"]
    assert attrs["mail"] == ["Alice"]
    assert attrs["userPrincipalName"] == ["Alice"]
    assert attrs["displayName"] == ["Alice"]

    assert audit.events[-1] == ("search_success", {"filter": "(uid=42)", "count": 1})


@pytest.mark.asyncio
async def test_search_cn_matches_email_local_part() -> None:
    replies = []
    client = ListingClient()
    server = CortexLDAPServer(cortex_client=client, audit_logger=FakeAuditLogger())
    request = SimpleNamespace(filter="(cn=alice)", baseObject=b"dc=cortex,dc=local")

    await server._handle_search(request, replies.append)

    entries = [item for item in replies if isinstance(item, LDAPSearchResultEntry)]
    assert len(entries) == 1


@pytest.mark.asyncio
async def test_search_uid_matches_login_when_id_differs() -> None:
    replies = []
    client = ListingClient()
    server = CortexLDAPServer(cortex_client=client, audit_logger=FakeAuditLogger())
    request = SimpleNamespace(filter="(uid=alice)", baseObject=b"dc=cortex,dc=local")

    await server._handle_search(request, replies.append)

    entries = [item for item in replies if isinstance(item, LDAPSearchResultEntry)]
    assert len(entries) == 1


@pytest.mark.asyncio
async def test_search_mail_matches_full_name() -> None:
    replies = []
    client = ListingClient()
    server = CortexLDAPServer(cortex_client=client, audit_logger=FakeAuditLogger())
    request = SimpleNamespace(filter="(mail=Alice)", baseObject=b"dc=cortex,dc=local")

    await server._handle_search(request, replies.append)

    entries = [item for item in replies if isinstance(item, LDAPSearchResultEntry)]
    assert len(entries) == 1


@pytest.mark.asyncio
async def test_search_user_principal_name_matches_full_name() -> None:
    replies = []
    client = ListingClient()
    server = CortexLDAPServer(cortex_client=client, audit_logger=FakeAuditLogger())
    request = SimpleNamespace(
        filter="(userPrincipalName=Alice)",
        baseObject=b"dc=cortex,dc=local",
    )

    await server._handle_search(request, replies.append)

    entries = [item for item in replies if isinstance(item, LDAPSearchResultEntry)]
    assert len(entries) == 1


@pytest.mark.asyncio
async def test_search_uses_cache_between_requests() -> None:
    replies_first = []
    replies_second = []
    client = ListingClient()
    server = CortexLDAPServer(cortex_client=client, audit_logger=FakeAuditLogger())
    request = SimpleNamespace(filter="(objectClass=*)", baseObject=b"dc=cortex,dc=local")

    await server._handle_search(request, replies_first.append)
    await server._handle_search(request, replies_second.append)

    assert client.list_calls == 1
    assert isinstance(replies_first[-1], LDAPSearchResultDone)
    assert isinstance(replies_second[-1], LDAPSearchResultDone)


@pytest.mark.asyncio
async def test_search_fallbacks_to_cross_scope_when_no_match() -> None:
    replies = []
    client = ScopedThenCrossScopeClient()
    server = CortexLDAPServer(cortex_client=client, audit_logger=FakeAuditLogger())
    request = SimpleNamespace(filter="(cn=lmemini)", baseObject=b"dc=cortex,dc=local")

    await server._handle_search(request, replies.append)

    entries = [item for item in replies if isinstance(item, LDAPSearchResultEntry)]
    assert len(entries) == 1
    attrs = _extract_entry_attributes(entries[0])
    assert attrs["cn"] == ["lmemini"]
    assert client.list_calls == 1
    assert client.cross_calls == 1
