from twisted.internet import reactor
from twisted.internet.protocol import Factory

from .audit import AuditLogger, configure_logging
from .config import get_settings
from .cortex_client import CortexClient
from .handler import CortexLDAPServer


class LDAPServerFactory(Factory):
    protocol = CortexLDAPServer

    def __init__(self, cortex_client: CortexClient, audit_logger: AuditLogger) -> None:
        self._cortex_client = cortex_client
        self._audit_logger = audit_logger

    def buildProtocol(self, addr):
        return self.protocol(cortex_client=self._cortex_client, audit_logger=self._audit_logger)


def main() -> None:
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_format)

    audit_logger = AuditLogger(debug_enabled=settings.debug)
    cortex_client = CortexClient(settings=settings, audit_logger=audit_logger)
    factory = LDAPServerFactory(cortex_client=cortex_client, audit_logger=audit_logger)

    reactor.listenTCP(settings.ldap_bind_port, factory, interface=settings.ldap_bind_host)
    reactor.run()


if __name__ == "__main__":
    main()
