import re
from typing import Any, Dict, Optional, Union

from ldaptor.protocols.ldap import ldaperrors, ldapserver
from ldaptor.protocols.pureldap import LDAPBindResponse, LDAPSearchResultDone
from twisted.internet.defer import ensureDeferred

from .audit import AuditLogger
from .config import Settings, get_settings
from .cortex_client import CortexClient, CortexUnavailableError
from .ldap_builder import build_user_search_entry
from .user_cache import UserCache


class CortexLDAPServer(ldapserver.BaseLDAPServer):
    def __init__(
        self,
        cortex_client: Optional[CortexClient] = None,
        audit_logger: Optional[AuditLogger] = None,
        user_cache: Optional[UserCache] = None,
        settings: Optional[Settings] = None,
    ) -> None:
        super().__init__()
        if settings is not None:
            resolved_settings = settings
        elif cortex_client is None:
            resolved_settings = get_settings()
        else:
            resolved_settings = None

        self.settings = resolved_settings
        self.audit = audit_logger or AuditLogger()
        self.cortex_client = cortex_client or CortexClient(settings=resolved_settings, audit_logger=self.audit)
        if user_cache is not None:
            self.user_cache = user_cache
        elif resolved_settings is not None:
            self.user_cache = UserCache(settings=resolved_settings)
        else:
            self.user_cache = UserCache(ttl_seconds=60, max_size=200)

    def handle_LDAPBindRequest(self, request: Any, controls: Any, reply: Any):
        return ensureDeferred(self._handle_bind(request, reply))

    def handle_LDAPSearchRequest(self, request: Any, controls: Any, reply: Any):
        return ensureDeferred(self._handle_search(request, reply))

    async def _handle_bind(self, request: Any, reply: Any) -> None:
        await self._monitor("monitor_bind_request_received", dn=self._decode_secret(request.dn))
        try:
            username = self._extract_cn(request.dn)
        except ldaperrors.LDAPInvalidDNSyntax:
            dn_text = self._decode_secret(request.dn)
            await self._monitor("monitor_bind_invalid_dn", dn=dn_text)
            await self.audit.log("bind_failure", dn=dn_text, reason="invalid_dn")
            raise
        password = self._decode_secret(request.auth)
        await self._monitor("monitor_bind_parsed", user=username, password_length=len(password))

        try:
            is_authenticated = await self.cortex_client.authenticate(username, password)
        except CortexUnavailableError:
            await self._monitor("monitor_bind_cortex_unavailable", user=username)
            await self.audit.log("bind_error", user=username, reason="cortex_unavailable")
            raise ldaperrors.LDAPUnavailable()

        if is_authenticated:
            await self._monitor("monitor_bind_success", user=username)
            await self.audit.log("bind_success", user=username)
            reply(LDAPBindResponse(resultCode=0))
            return

        await self._monitor("monitor_bind_invalid_credentials", user=username)
        await self.audit.log("bind_failure", user=username)
        raise ldaperrors.LDAPInvalidCredentials()

    async def _handle_search(self, request: Any, reply: Any) -> None:
        await self._monitor("monitor_search_request_received")
        filter_text = self._normalize_filter(request.filter)
        base_dn = self._resolve_base_dn(getattr(request, "baseObject", None))
        await self._monitor("monitor_search_parsed", filter=filter_text, base_dn=base_dn)

        try:
            users = await self.user_cache.get_or_load("users", self.cortex_client.list_users)
        except CortexUnavailableError:
            await self._monitor("monitor_search_cortex_unavailable", filter=filter_text)
            await self.audit.log("search_error", reason="cortex_unavailable", filter=filter_text)
            raise ldaperrors.LDAPUnavailable()
        except Exception as exc:
            await self._monitor(
                "monitor_search_unexpected_exception",
                filter=filter_text,
                error_type=exc.__class__.__name__,
                error=str(exc),
            )
            await self.audit.log(
                "search_error", reason="unexpected_exception", filter=filter_text, error=str(exc)
            )
            raise ldaperrors.LDAPUnavailable()

        filtered_users = [user for user in users if self._matches_filter(user, filter_text)]

        if not filtered_users:
            fallback_loader = getattr(self.cortex_client, "list_users_cross_scope", None)
            if callable(fallback_loader):
                try:
                    fallback_users = await fallback_loader()
                    filtered_users = [
                        user for user in fallback_users if self._matches_filter(user, filter_text)
                    ]
                    await self._monitor(
                        "monitor_search_cross_scope_fallback",
                        total_users=len(fallback_users),
                        matched_users=len(filtered_users),
                        filter=filter_text,
                    )
                except CortexUnavailableError:
                    await self._monitor(
                        "monitor_search_cross_scope_unavailable",
                        filter=filter_text,
                    )

        await self._monitor(
            "monitor_search_filter_result",
            total_users=len(users),
            matched_users=len(filtered_users),
            filter=filter_text,
        )
        for user in filtered_users:
            reply(build_user_search_entry(user, base_dn))

        reply(LDAPSearchResultDone(resultCode=0))
        await self.audit.log("search_success", filter=filter_text, count=len(filtered_users))

    async def _monitor(self, event: str, **fields: Any) -> None:
        if hasattr(self.audit, "monitor"):
            await self.audit.monitor(event, **fields)

    def _extract_cn(self, dn: Union[bytes, str]) -> str:
        dn_text = dn.decode("utf-8") if isinstance(dn, bytes) else dn
        normalized_dn = dn_text.strip()
        if normalized_dn and "," not in normalized_dn and "=" not in normalized_dn:
            return normalized_dn
        for part in dn_text.split(","):
            normalized = part.strip()
            if normalized.lower().startswith("cn="):
                value = normalized[3:]
                if value:
                    return value
                break
        raise ldaperrors.LDAPInvalidDNSyntax(dn_text)

    def _resolve_base_dn(self, base_object: Optional[Union[bytes, str]]) -> str:
        if base_object:
            return base_object.decode("utf-8") if isinstance(base_object, bytes) else base_object
        if self.settings is not None:
            return self.settings.ldap_base_dn
        return "dc=cortex,dc=local"

    def _normalize_filter(self, ldap_filter: Any) -> str:
        if isinstance(ldap_filter, bytes):
            return ldap_filter.decode("utf-8")
        if isinstance(ldap_filter, str):
            return ldap_filter

        if hasattr(ldap_filter, "asText"):
            try:
                text = ldap_filter.asText()
                if isinstance(text, bytes):
                    return text.decode("utf-8")
                return str(text)
            except Exception:
                pass

        class_name = ldap_filter.__class__.__name__.lower()
        if "present" in class_name and hasattr(ldap_filter, "value"):
            return f"({self._normalize_filter_attr(self._decode_secret(ldap_filter.value))}=*)"

        if "equality" in class_name and hasattr(ldap_filter, "attributeDesc") and hasattr(
            ldap_filter, "assertionValue"
        ):
            attribute = self._decode_secret(ldap_filter.attributeDesc.value)
            value = self._decode_secret(ldap_filter.assertionValue.value)
            return f"({self._normalize_filter_attr(attribute)}={value})"

        return str(ldap_filter)

    def _matches_filter(self, user: Dict[str, Any], filter_text: str) -> bool:
        normalized = filter_text.strip()
        if normalized in {"(objectClass=*)", "objectClass=*", "*"}:
            return True

        match = re.match(r"^\(([^=]+)=([^\)]*)\)$", normalized)
        if not match:
            return False

        attr = match.group(1).strip().lower()
        value = match.group(2).strip()

        if attr == "objectclass":
            if value == "*":
                return True
            return value.lower() == "inetorgperson"

        if attr in {"cn", "uid"}:
            # Some clients search user input against cn/uid interchangeably.
            # Accept common Cortex identity fields to improve interoperability.
            candidates = [user.get("login"), user.get("id"), user.get("email"), user.get("name")]
            if value == "*":
                return any(candidate is not None and str(candidate).strip() for candidate in candidates)

            lookup = value.lower()
            for candidate in candidates:
                if candidate is None:
                    continue
                candidate_text = str(candidate).strip()
                if not candidate_text:
                    continue

                if candidate_text.lower() == lookup:
                    return True

                if "@" in candidate_text and candidate_text.split("@", 1)[0].lower() == lookup:
                    return True
            return False

        if attr in {"mail", "userprincipalname"}:
            candidate = user.get("name") or user.get("login") or user.get("id")
            if candidate is None:
                return False

            candidate_text = str(candidate).strip()
            if not candidate_text:
                return False

            if value == "*":
                return True

            return candidate_text.lower() == value.lower()

        field_map = {
            "displayname": "name",
        }

        field = field_map.get(attr)
        if field is None:
            return False

        candidate = user.get(field)
        if candidate is None:
            return False

        if value == "*":
            return True

        return str(candidate).lower() == value.lower()

    @staticmethod
    def _decode_secret(secret: Union[bytes, str]) -> str:
        return secret.decode("utf-8") if isinstance(secret, bytes) else secret

    @staticmethod
    def _normalize_filter_attr(value: str) -> str:
        token = value.strip()
        if token.startswith("b'") and token.endswith("'"):
            return token[2:-1]
        if token.startswith('b"') and token.endswith('"'):
            return token[2:-1]
        return token
