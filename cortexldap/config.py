from functools import lru_cache

from pydantic import Field

try:
    from pydantic_settings import BaseSettings, SettingsConfigDict

    HAS_PYDANTIC_V2_SETTINGS = True
except ImportError:
    from pydantic import BaseSettings

    HAS_PYDANTIC_V2_SETTINGS = False


class Settings(BaseSettings):
    if HAS_PYDANTIC_V2_SETTINGS:
        model_config = SettingsConfigDict(
            env_file="cortexldap.config", env_file_encoding="utf-8", extra="ignore"
        )

    cortex_url: str = Field(..., env="CORTEX_URL")
    cortex_service_api_key: str = Field(..., env="CORTEX_SERVICE_API_KEY")
    cortex_verify_tls: bool = Field(True, env="CORTEX_VERIFY_TLS")
    cortex_http_timeout_seconds: float = Field(5.0, env="CORTEX_HTTP_TIMEOUT_SECONDS")

    ldap_bind_host: str = Field("127.0.0.1", env="LDAP_BIND_HOST")
    ldap_bind_port: int = Field(389, env="LDAP_BIND_PORT")
    ldap_base_dn: str = Field("dc=cortex,dc=local", env="LDAP_BASE_DN")

    cache_ttl_seconds: int = Field(60, env="CACHE_TTL_SECONDS")
    cache_max_size: int = Field(200, env="CACHE_MAX_SIZE")

    log_level: str = Field("INFO", env="LOG_LEVEL")
    log_format: str = Field("json", env="LOG_FORMAT")

    if not HAS_PYDANTIC_V2_SETTINGS:
        class Config:
            env_file = "cortexldap.config"
            env_file_encoding = "utf-8"


@lru_cache(maxsize=1)
def get_settings():
    return Settings()
