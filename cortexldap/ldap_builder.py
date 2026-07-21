from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from ldaptor.protocols.pureldap import LDAPSearchResultEntry


def build_user_search_entry(user: Mapping[str, Any], base_dn: str) -> LDAPSearchResultEntry:
    login = _to_string(user.get("login") or user.get("id"))
    uid = _to_string(user.get("id") or login)
    mail = _to_string(user.get("email"))
    display_name = _to_string(user.get("name") or login)

    if not login:
        raise ValueError("User record must include login or id")

    object_name = f"cn={login},{base_dn}".encode("utf-8")
    attributes: list[tuple[bytes, list[bytes]]] = [
        (b"cn", [login.encode("utf-8")]),
        (b"uid", [uid.encode("utf-8")]),
        (b"objectClass", [b"inetOrgPerson"]),
    ]

    if mail:
        attributes.append((b"mail", [mail.encode("utf-8")]))
    if display_name:
        attributes.append((b"displayName", [display_name.encode("utf-8")]))

    return LDAPSearchResultEntry(objectName=object_name, attributes=attributes)


def _to_string(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8")
    return str(value)

