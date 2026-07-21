from __future__ import annotations

from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    cortex_url: str = Field(alias="CORTEX_URL")
    cortex_service_api_key: str = Field(alias="CORTEX_SERVICE_API_KEY")
    cortex_verify_tls: bool = Field(default=True, alias="CORTEX_VERIFY_TLS")
    cortex_http_timeout_seconds: float = Field(default=5.0, alias="CORTEX_HTTP_TIMEOUT_SECONDS")

    ldap_bind_host: str = Field(default="127.0.0.1", alias="LDAP_BIND_HOST")
    ldap_bind_port: int = Field(default=389, alias="LDAP_BIND_PORT")
    ldap_base_dn: str = Field(default="dc=cortex,dc=local", alias="LDAP_BASE_DN")

    cache_ttl_seconds: int = Field(default=60, alias="CACHE_TTL_SECONDS")
    cache_max_size: int = Field(default=200, alias="CACHE_MAX_SIZE")

    log_level: str = Field(default="INFO", alias="LOG_LEVEL")
    log_format: str = Field(default="json", alias="LOG_FORMAT")


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
