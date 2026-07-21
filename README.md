# CortexLDAP Wrapper

Wrapper Python che espone un listener LDAP minimale e inoltra autenticazione e ricerca utenti verso le API REST di Cortex.

## Requisiti

- Linux target: RHEL 7.9
- Python supportato: 3.6+
- Python raccomandato: 3.11+
- OpenSSL e toolchain di compilazione necessari per alcune dipendenze Python

> Nota: Python 3.6.8 e' supportato in modalita' legacy, ma e' fuori supporto upstream (EOL).
> Usalo solo se obbligato dal sistema e con compensazioni di sicurezza (isolamento rete, patching OS, TLS rigoroso).
> Il loader di configurazione e' nativo (nessuna dipendenza da python-dotenv/pydantic per leggere `cortexldap.config`).

## Configurazione

1. Copiare `cortexldap.config.example` in `cortexldap.config`
2. Impostare `CORTEX_URL` e `CORTEX_SERVICE_API_KEY`
3. Se la key Cortex e' `orgadmin`, impostare anche `CORTEX_ORGANIZATION=<nome_org>`
4. Avviare con `./run.sh`

## Troubleshooting rapido

- Se il server termina subito all'avvio, verifica che esista `cortexldap.config` nella root del progetto.
- Variabili minime obbligatorie: `CORTEX_URL`, `CORTEX_SERVICE_API_KEY`.
- Per tracciare dove si blocca il demone, imposta `DEBUG=true` in `cortexldap.config`.
- Con `DEBUG=true` vedrai eventi `monitor_*` (bind/search/chiamate Cortex) nei log.

## Avvio manuale

```bash
python3.6 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -e .[dev]
python -m cortexldap.server
```

## run.sh

- crea `.venv` se assente
- installa dipendenze solo al primo avvio (o con `CORTEXLDAP_FORCE_REINSTALL=1` / `CORTEX_LDAP_FORCE_REINSTALL=1`)
- su ambienti legacy dove l'installazione editable non e' disponibile, fa fallback automatico a installazione standard
- se rileva dipendenze runtime mancanti (es. `twisted`), forza automaticamente un bootstrap di riparazione
- con Python 3.6 esegue bootstrap legacy installando dipendenze runtime esplicite (senza dipendere da PEP 660)
- forza l'esecuzione dalla root del repository e imposta `PYTHONPATH` per garantire l'import di `cortexldap.server`
- avvia il listener LDAP

## Test

```bash
source .venv/bin/activate
pytest
```

## Filtri SEARCH supportati

- `(uid=VALORE)`
- `(mail=VALORE)`
- `(cn=VALORE)`
- `(displayName=VALORE)`
- `(objectClass=*)`

## Deploy systemd (RHEL 7.9)

1. Copiare il progetto in `/opt/cortexldap`
2. Copiare `deploy/systemd/cortexldap.config.example` in `/etc/cortexldap/cortexldap.config`
3. Copiare `deploy/systemd/cortexldap.service` in `/etc/systemd/system/cortexldap.service`
4. Creare utente di servizio e directory log:

```bash
sudo useradd --system --home /opt/cortexldap --shell /sbin/nologin cortexldap
sudo mkdir -p /var/log/cortexldap /etc/cortexldap
sudo chown -R cortexldap:cortexldap /opt/cortexldap /var/log/cortexldap
sudo chmod 750 /opt/cortexldap
```

5. Abilitare e avviare:

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now cortexldap
sudo systemctl status cortexldap
```

## Terminazione SSL (LDAPS :636)

Il wrapper espone LDAP in chiaro su loopback (`127.0.0.1:389`).
Per la produzione va pubblicato solo tramite terminazione TLS su `:636`.

### Opzione A: stunnel (consigliata per LDAP puro)

1. Installare stunnel:

```bash
sudo yum install -y stunnel
```

2. Preparare certificato e chiave (esempio self-signed per staging):

```bash
sudo mkdir -p /etc/stunnel
sudo openssl req -new -x509 -days 365 \
	-nodes -out /etc/stunnel/cortexldap.crt \
	-keyout /etc/stunnel/cortexldap.key
sudo sh -c 'cat /etc/stunnel/cortexldap.key /etc/stunnel/cortexldap.crt > /etc/stunnel/cortexldap.pem'
sudo chmod 600 /etc/stunnel/cortexldap.pem
```

3. Configurare `/etc/stunnel/cortexldap-ldaps.conf`:

```ini
pid = /var/run/stunnel-cortexldap.pid
setuid = stunnel
setgid = stunnel
foreground = no

[ldaps]
accept = 636
connect = 127.0.0.1:389
cert = /etc/stunnel/cortexldap.pem
```

4. Avviare stunnel e verificare:

```bash
sudo systemctl enable --now stunnel
sudo systemctl status stunnel
sudo ss -lntp | grep :636
```

### Opzione B: nginx stream

1. Installare nginx con modulo stream:

```bash
sudo yum install -y nginx
```

2. Configurare certificato server in:

- `/etc/nginx/certs/cortexldap.crt`
- `/etc/nginx/certs/cortexldap.key`

3. Aggiungere in `/etc/nginx/nginx.conf`:

```nginx
stream {
	server {
		listen 636 ssl;
		proxy_pass 127.0.0.1:389;

		ssl_certificate     /etc/nginx/certs/cortexldap.crt;
		ssl_certificate_key /etc/nginx/certs/cortexldap.key;
		ssl_protocols TLSv1.2 TLSv1.3;
		ssl_session_cache shared:SSL:20m;
		ssl_session_timeout 10m;
	}
}
```

4. Avviare nginx e verificare:

```bash
sudo nginx -t
sudo systemctl enable --now nginx
sudo systemctl status nginx
sudo ss -lntp | grep :636
```

### Verifica funzionale LDAPS

```bash
ldapsearch -H ldaps://127.0.0.1:636 -x \
	-D "cn=testuser,dc=cortex,dc=local" -w 'password' \
	-b "dc=cortex,dc=local" "(objectClass=*)"
```

Se usi certificati self-signed in staging, aggiungi `-ZZ` solo per StartTLS su LDAP plain oppure configura la trust CA locale del client LDAP.

## Note operative

- `run.sh` preferisce Python piu' recente ma accetta `3.6+` (con warning sotto `3.11`)
- l'applicazione ascolta di default su `127.0.0.1:389`
- il listener LDAP va esposto dietro terminazione TLS esterna in produzione
