import os
from functools import lru_cache
from typing import Dict, Optional


def _to_bool(value: str) -> bool:
    normalized = value.strip().lower()
    return normalized in {"1", "true", "yes", "on"}


def _read_config_file(path: str) -> Dict[str, str]:
    data = {}
    if not os.path.exists(path):
        return data

    with open(path, "r", encoding="utf-8") as handle:
        for raw_line in handle:
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            if "=" not in line:
                continue

            key, value = line.split("=", 1)
            data[key.strip()] = value.strip()
    return data


class Settings:
    def __init__(
        self,
        cortex_url: str,
        cortex_service_api_key: str,
        cortex_organization: Optional[str] = None,
        cortex_verify_tls: bool = True,
        cortex_http_timeout_seconds: float = 5.0,
        cortex_user_page_size: int = 100,
        ldap_bind_host: str = "127.0.0.1",
        ldap_bind_port: int = 389,
        ldap_base_dn: str = "dc=cortex,dc=local",
        cache_ttl_seconds: int = 60,
        cache_max_size: int = 200,
        log_level: str = "INFO",
        log_format: str = "json",
        debug: bool = False,
    ) -> None:
        self.cortex_url = cortex_url
        self.cortex_service_api_key = cortex_service_api_key
        self.cortex_organization = cortex_organization
        self.cortex_verify_tls = cortex_verify_tls
        self.cortex_http_timeout_seconds = cortex_http_timeout_seconds
        self.cortex_user_page_size = cortex_user_page_size
        self.ldap_bind_host = ldap_bind_host
        self.ldap_bind_port = ldap_bind_port
        self.ldap_base_dn = ldap_base_dn
        self.cache_ttl_seconds = cache_ttl_seconds
        self.cache_max_size = cache_max_size
        self.log_level = log_level
        self.log_format = log_format
        self.debug = debug

        if not self.cortex_url:
            raise ValueError("CORTEX_URL is required")
        if not self.cortex_service_api_key:
            raise ValueError("CORTEX_SERVICE_API_KEY is required")

    @classmethod
    def from_sources(cls, config_path: str = "cortexldap.config"):
        file_values = _read_config_file(config_path)

        def get(name: str, default: Optional[str] = None) -> Optional[str]:
            return os.environ.get(name, file_values.get(name, default))

        cortex_url = get("CORTEX_URL")
        cortex_service_api_key = get("CORTEX_SERVICE_API_KEY")

        if not cortex_url:
            raise ValueError("CORTEX_URL is required")
        if not cortex_service_api_key:
            raise ValueError("CORTEX_SERVICE_API_KEY is required")

        return cls(
            cortex_url=cortex_url,
            cortex_service_api_key=cortex_service_api_key,
            cortex_organization=get("CORTEX_ORGANIZATION"),
            cortex_verify_tls=_to_bool(get("CORTEX_VERIFY_TLS", "true") or "true"),
            cortex_http_timeout_seconds=float(get("CORTEX_HTTP_TIMEOUT_SECONDS", "5.0") or "5.0"),
            cortex_user_page_size=int(get("CORTEX_USER_PAGE_SIZE", "100") or "100"),
            ldap_bind_host=get("LDAP_BIND_HOST", "127.0.0.1") or "127.0.0.1",
            ldap_bind_port=int(get("LDAP_BIND_PORT", "389") or "389"),
            ldap_base_dn=get("LDAP_BASE_DN", "dc=cortex,dc=local") or "dc=cortex,dc=local",
            cache_ttl_seconds=int(get("CACHE_TTL_SECONDS", "60") or "60"),
            cache_max_size=int(get("CACHE_MAX_SIZE", "200") or "200"),
            log_level=(get("LOG_LEVEL", "INFO") or "INFO").upper(),
            log_format=(get("LOG_FORMAT", "json") or "json").lower(),
            debug=_to_bool(get("DEBUG", "false") or "false"),
        )


@lru_cache(maxsize=1)
def get_settings():
    return Settings.from_sources()
