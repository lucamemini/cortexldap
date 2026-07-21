import logging
from typing import Any, List

import structlog


def configure_logging(log_level: str, log_format: str) -> None:
    processors: List[Any] = [
        structlog.processors.add_log_level,
        structlog.processors.TimeStamper(fmt="iso", utc=True),
    ]

    if log_format == "json":
        processors.append(structlog.processors.JSONRenderer())
    else:
        processors.append(structlog.dev.ConsoleRenderer())

    logging.basicConfig(level=getattr(logging, log_level.upper(), logging.INFO), format="%(message)s")
    structlog.configure(
        processors=processors,
        wrapper_class=structlog.make_filtering_bound_logger(
            getattr(logging, log_level.upper(), logging.INFO)
        ),
        logger_factory=structlog.PrintLoggerFactory(),
        cache_logger_on_first_use=True,
    )


class AuditLogger:
    def __init__(self, debug_enabled: bool = False) -> None:
        self._logger = structlog.get_logger("cortexldap.audit")
        self._debug_enabled = debug_enabled

    async def log(self, event: str, **fields: Any) -> None:
        self._logger.info(event, **fields)

    async def monitor(self, event: str, **fields: Any) -> None:
        if not self._debug_enabled:
            return
        self._logger.info(event, **fields)
