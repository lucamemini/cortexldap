# CortexLDAP Wrapper — Piano di sviluppo

## Panoramica

Wrapper Python che espone un server LDAP minimale verso i consumer interni (TheHive, Grafana, ecc.) traducendo ogni operazione di autenticazione e ricerca utenti in chiamate REST verso le API di Cortex. Nessun dato utente è persistito localmente: il wrapper è stateless per le credenziali e usa una cache breve solo per le risposte di ricerca.

---

## Architettura

```
[TheHive / Grafana / altri]
         │  LDAPS :636
         ▼
 ┌───────────────────────┐
 │   CortexLDAP Wrapper  │
 │  ┌────────────────┐   │
 │  │  LDAP Handler  │──►│──► Auth Bridge ──► POST /api/login
 │  │  BIND / SEARCH │   │                   GET  /api/user
 │  └────────────────┘   │        ▲
 │  ┌────────────────┐   │        │ service API key (read-only)
 │  │   User Cache   │   │
 │  │    TTL 60s     │   │
 │  └────────────────┘   │
 │  ┌────────────────┐   │
 │  │  Audit Logger  │   │
 │  └────────────────┘   │
 └───────────────────────┘
         │  HTTPS
         ▼
   [Cortex Server]
```

Il TLS in ingresso è gestito da un reverse proxy (nginx o stunnel) che fa terminazione SSL e forward su loopback verso il listener LDAP in chiaro del wrapper.

---

## Stack tecnico

| Componente | Libreria | Note |
|---|---|---|
| Server LDAP | `ldaptor` (Twisted) | Unica lib Python matura per server LDAP custom |
| HTTP client | `httpx` (async) | Per le chiamate a Cortex; supporto nativo asyncio/Twisted |
| Cache | `cachetools.TTLCache` | In-memory, TTL configurabile, no Redis |
| Configurazione | `pydantic-settings` | `.env` + validazione |
| Logging | `structlog` | Output JSON per SIEM/Elastic |
| TLS frontend | `nginx` o `stunnel` | Esterno al processo Python |

---

## Operazioni LDAP implementate

### BIND (autenticazione)

Flusso:

1. Il client invia `BIND` con `cn=user,dc=cortex,dc=local` + password
2. Il wrapper estrae `cn` come username
3. Chiama `POST /api/login` con `{ "user": "username", "password": "..." }`
4. Se Cortex risponde 200 → `LDAP_SUCCESS`
5. Se 401/403 → `LDAP_INVALID_CREDENTIALS`
6. Se Cortex è irraggiungibile → `LDAP_UNAVAILABLE`

> **Nota sicurezza**: la password arriva in chiaro al wrapper solo se il canale LDAP è protetto da TLS. Senza LDAPS questo flusso non va messo in produzione.

### SEARCH (elenco utenti)

Molti consumer LDAP fanno una ricerca utenti subito dopo il BIND (per popolare un dropdown, verificare i ruoli, ecc.).

Flusso:

1. Il wrapper riceve una `SEARCH` request con filtro arbitrario
2. Chiama `GET /api/user` usando la service API key (non le credenziali dell'utente)
3. Costruisce risposte LDAP sintetiche, mappando i campi Cortex sugli attributi standard:

| Attributo LDAP | Campo Cortex |
|---|---|
| `cn` | `login` |
| `mail` | `email` |
| `displayName` | `name` |
| `uid` | `id` |
| `objectClass` | `inetOrgPerson` (fisso) |

4. Filtra lato wrapper i risultati in base al filtro LDAP ricevuto (supporto base: `(uid=X)`, `(mail=X)`, `(objectClass=*)`)

---

## Struttura del progetto

```
cortexldap/
├── cortexldap/
│   ├── __init__.py
│   ├── server.py          # entry point Twisted/ldaptor
│   ├── handler.py         # LDAPServer subclass, dispatch BIND/SEARCH
│   ├── cortex_client.py   # wrapper async httpx → Cortex API
│   ├── user_cache.py      # TTLCache wrapper
│   ├── ldap_builder.py    # costruisce LDAPEntry sintetiche
│   ├── audit.py           # structlog, emette eventi JSON
│   └── config.py          # pydantic-settings
├── tests/
│   ├── test_handler.py
│   ├── test_cortex_client.py
│   └── test_ldap_builder.py
├── docker/
│   ├── Dockerfile
│   └── nginx.conf         # LDAPS termination → loopback :389
├── .env.example
├── pyproject.toml
└── README.md
```

---

## Configurazione (`.env`)

```env
# Cortex
CORTEX_URL=https://cortex.interno.lan
CORTEX_SERVICE_API_KEY=<api-key-read-only>
CORTEX_VERIFY_TLS=true

# LDAP listener
LDAP_BIND_HOST=127.0.0.1
LDAP_BIND_PORT=389
LDAP_BASE_DN=dc=cortex,dc=local

# Cache
CACHE_TTL_SECONDS=60
CACHE_MAX_SIZE=200

# Log
LOG_LEVEL=INFO
LOG_FORMAT=json
```

---

## Snippet implementativi chiave

### `handler.py` — BIND handler

```python
from ldaptor.protocols.ldap import ldaperrors
from ldaptor.protocols.pureldap import LDAPBindRequest, LDAPBindResponse
from twisted.internet.defer import inlineCallbacks

class CortexLDAPServer(ldaptor.protocols.ldap.ldapserver.BaseLDAPServer):

    @inlineCallbacks
    def handle_LDAPBindRequest(self, request, controls, reply):
        username = self._extract_cn(request.dn)
        password = request.auth.decode()

        try:
            ok = yield self.cortex_client.authenticate(username, password)
        except CortexUnavailableError:
            yield self.audit.log("bind_error", user=username, reason="cortex_unavailable")
            raise ldaperrors.LDAPUnavailable()

        if ok:
            yield self.audit.log("bind_success", user=username)
            reply(LDAPBindResponse(resultCode=0))
        else:
            yield self.audit.log("bind_failure", user=username)
            raise ldaperrors.LDAPInvalidCredentials()

    def _extract_cn(self, dn: bytes) -> str:
        # "cn=alice,dc=cortex,dc=local" → "alice"
        dn_str = dn.decode()
        for part in dn_str.split(","):
            if part.strip().lower().startswith("cn="):
                return part.strip()[3:]
        raise ldaperrors.LDAPInvalidDNSyntax()
```

### `cortex_client.py` — chiamate API

```python
import httpx
from .config import settings

class CortexClient:
    def __init__(self):
        self._http = httpx.AsyncClient(
            base_url=settings.CORTEX_URL,
            verify=settings.CORTEX_VERIFY_TLS,
            timeout=5.0,
        )

    async def authenticate(self, username: str, password: str) -> bool:
        resp = await self._http.post(
            "/api/login",
            json={"user": username, "password": password},
        )
        return resp.status_code == 200

    async def list_users(self) -> list[dict]:
        resp = await self._http.get(
            "/api/user",
            headers={"Authorization": f"Bearer {settings.CORTEX_SERVICE_API_KEY}"},
        )
        resp.raise_for_status()
        return resp.json()
```

---

## Fasi di sviluppo

### Fase 1 — Scaffolding e BIND base (1–2 giorni)

- Setup progetto, `pyproject.toml`, ambienti
- Implementazione server ldaptor minimale su loopback
- BIND handler con chiamata reale a Cortex
- Test manuale con `ldapsearch -H ldap://127.0.0.1 -x -D "cn=testuser,dc=cortex,dc=local" -w password`
- Logging strutturato operativo

### Fase 2 — SEARCH e cache (1 giorno)

- Implementazione SEARCH handler
- Mappatura attributi Cortex → LDAP
- Filtri base (`uid=`, `mail=`, `objectClass=*`)
- TTLCache per `GET /api/user`

### Fase 3 — TLS e hardening (1 giorno)

- Configurazione nginx/stunnel per LDAPS :636
- Test con TheHive in staging
- Health-check endpoint HTTP (`:8080/health`) che verifica raggiungibilità Cortex
- Gestione graceful shutdown

### Fase 4 — Container e deploy (1 giorno)

- Dockerfile multi-stage (build + runtime)
- `docker-compose.yml` con nginx sidecar
- Documentazione ops: rotazione API key, monitoraggio

### Fase 5 — Test e validazione (1–2 giorni)

- Test unitari handler, client, builder
- Test integrazione con Cortex in staging
- Verifica con tutti i consumer LDAP previsti
- Revisione threat model

**Stima totale: 5–7 giorni lavorativi**

---

## Threat model sintetico

| Vettore | Rischio | Mitigazione |
|---|---|---|
| LDAP in chiaro | Password intercettabili | LDAPS obbligatorio in produzione |
| Password in transito a Cortex | Esposizione sul wire | Tutto su loopback o rete segmentata |
| API key di servizio esposta | Accesso alla lista utenti | API key read-only, rotazione periodica, no commit in repo |
| Cortex API change | Wrapper smette di funzionare silenziosamente | Health-check + alert su failure |
| Brute force via BIND | Attacchi a dizionario | Rate limiting lato nginx (limit_req), account lockout delegato a Cortex |
| Log con credenziali | Leak password nei log | Audit logger logga solo username e esito, mai la password |

---

## Note operative

- **Rotazione API key**: aggiornare `CORTEX_SERVICE_API_KEY` in `.env` e riavviare il container; il wrapper non ha stato persistente.
- **Monitoring**: esporre le metriche di BIND success/failure verso il SIEM. Il log JSON di structlog è già ingestibile da Elastic/Splunk.
- **Scalabilità**: il wrapper è single-process ma Twisted è event-loop; regge facilmente decine di BIND concorrenti per un SOC. Non c'è bisogno di clustering.
- **Fallback**: se Cortex è down il wrapper risponde `LDAP_UNAVAILABLE`, non `LDAP_INVALID_CREDENTIALS`, così i consumer possono distinguere un'interruzione di servizio da credenziali errate.
