from typing import Any, List, Mapping, Tuple

from ldaptor.protocols.pureldap import LDAPSearchResultEntry


def build_user_search_entry(user: Mapping[str, Any], base_dn: str) -> LDAPSearchResultEntry:
    login = _to_string(user.get("login") or user.get("id"))
    uid = _to_string(user.get("id") or login)
    display_name = _to_string(user.get("name") or login)

    if not login:
        raise ValueError("User record must include login or id")

    object_name = f"cn={login},{base_dn}".encode("utf-8")
    attributes: List[Tuple[bytes, List[bytes]]] = [
        (b"cn", [login.encode("utf-8")]),
        (b"uid", [uid.encode("utf-8")]),
        (b"objectClass", [b"inetOrgPerson"]),
        (b"mail", [display_name.encode("utf-8")]),
        (b"userPrincipalName", [display_name.encode("utf-8")]),
    ]

    if display_name:
        attributes.append((b"displayName", [display_name.encode("utf-8")]))

    return LDAPSearchResultEntry(objectName=object_name, attributes=attributes)


def _to_string(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8")
    return str(value)

