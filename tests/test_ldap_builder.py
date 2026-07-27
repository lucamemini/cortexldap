from ldaptor.protocols.pureldap import LDAPSearchResultEntry

from cortexldap.ldap_builder import build_user_search_entry


def test_build_user_search_entry_maps_fields() -> None:
    entry = build_user_search_entry(
        {
            "id": "42",
            "login": "alice",
            "email": "alice@example.local",
            "name": "Alice",
        },
        "dc=cortex,dc=local",
    )

    assert isinstance(entry, LDAPSearchResultEntry)
    assert entry.objectName == b"cn=alice,dc=cortex,dc=local"

    attributes = {key.decode("utf-8"): [v.decode("utf-8") for v in values] for key, values in entry.attributes}
    assert attributes["cn"] == ["alice"]
    assert attributes["uid"] == ["42"]
    assert attributes["mail"] == ["Alice"]
    assert attributes["userPrincipalName"] == ["Alice"]
    assert attributes["displayName"] == ["Alice"]
    assert attributes["objectClass"] == ["inetOrgPerson"]
