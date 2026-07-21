#!/usr/bin/env bash

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENV_DIR="${ROOT_DIR}/.venv"
BOOTSTRAP_MARKER="${VENV_DIR}/.cortexldap_bootstrapped"
FORCE_REINSTALL="${CORTEXLDAP_FORCE_REINSTALL:-${CORTEX_LDAP_FORCE_REINSTALL:-0}}"
INSTALL_DEV="${CORTEXLDAP_INSTALL_DEV:-${CORTEX_LDAP_INSTALL_DEV:-0}}"
ENV_FILE="${ROOT_DIR}/cortexldap.config"

cd "${ROOT_DIR}"

find_python() {
  local candidate
  for candidate in python3.12 python3.11 python3.10 python3.9 python3.8 python3.7 python3.6 python3; do
    if command -v "${candidate}" >/dev/null 2>&1; then
      echo "${candidate}"
      return 0
    fi
  done
  return 1
}

PYTHON_BIN="$(find_python || true)"

if [[ -z "${PYTHON_BIN}" ]]; then
  echo "Nessun interprete Python trovato nel PATH" >&2
  exit 1
fi

PYTHON_VERSION="$(${PYTHON_BIN} -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')"
if ! ${PYTHON_BIN} -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 6) else 1)'; then
  echo "Python ${PYTHON_VERSION} non supportato. Questo progetto richiede Python >= 3.6." >&2
  exit 1
fi

if ! ${PYTHON_BIN} -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)'; then
  echo "ATTENZIONE: Python ${PYTHON_VERSION} e' supportato in modalita' legacy ma e' EOL." >&2
  echo "Per produzione e sicurezza e' fortemente consigliato Python >= 3.11." >&2
fi

if [[ ! -d "${VENV_DIR}" ]]; then
  "${PYTHON_BIN}" -m venv "${VENV_DIR}"
fi

if [[ ! -f "${ENV_FILE}" ]]; then
  echo "File cortexldap.config non trovato in ${ROOT_DIR}." >&2
  echo "Copia cortexldap.config.example in cortexldap.config e configura almeno CORTEX_URL e CORTEX_SERVICE_API_KEY." >&2
  exit 1
fi

source "${VENV_DIR}/bin/activate"

deps_healthy() {
  python - <<'PY'
import importlib.util
import sys

required = ["twisted", "httpx", "ldaptor", "cachetools", "structlog"]
missing = [name for name in required if importlib.util.find_spec(name) is None]
if missing:
    print("Missing runtime dependencies: {}".format(", ".join(missing)), file=sys.stderr)
    raise SystemExit(1)
raise SystemExit(0)
PY
}

NEEDS_BOOTSTRAP=0
if [[ ! -f "${BOOTSTRAP_MARKER}" || "${FORCE_REINSTALL}" == "1" ]]; then
  NEEDS_BOOTSTRAP=1
elif ! deps_healthy; then
  NEEDS_BOOTSTRAP=1
fi

if [[ "${NEEDS_BOOTSTRAP}" == "1" ]]; then
  python -m pip install --upgrade pip

  is_legacy_python() {
    python - <<'PY'
import sys
raise SystemExit(0 if sys.version_info < (3, 8) else 1)
PY
  }

  install_legacy_runtime_deps() {
    echo "Bootstrap legacy Python: installo dipendenze runtime esplicite." >&2
    python -m pip install "setuptools>=40,<60" wheel
    python -m pip install \
      "cachetools>=4.2,<5.0" \
      "httpx>=0.22,<0.23" \
      "ldaptor>=19.1,<22.0" \
      "pydantic>=1.8,<1.10" \
      "structlog>=21.5,<22.0" \
      "pyOpenSSL>=22,<24" \
      "cryptography>=38,<40" \
      "twisted[tls]>=21.2,<22.5"

    if [[ "${INSTALL_DEV}" == "1" ]]; then
      python -m pip install "pytest>=6.2,<7.0" "pytest-asyncio>=0.16,<0.17"
    fi
  }

  install_project() {
    local extra="$1"
    if python -m pip install -e ".${extra}"; then
      return 0
    fi

    echo "Installazione editable non supportata in questo ambiente, uso installazione standard." >&2
    python -m pip install ".${extra}"
  }

  if is_legacy_python; then
    install_legacy_runtime_deps
  else
    if [[ "${INSTALL_DEV}" == "1" ]]; then
      install_project "[dev]"
    else
      install_project ""
    fi
  fi

  if ! deps_healthy; then
    echo "Bootstrap completato ma dipendenze runtime ancora mancanti." >&2
    exit 1
  fi

  touch "${BOOTSTRAP_MARKER}"
fi

if ! python - <<'PY'
import importlib.util
import os
import sys

repo_root = os.getcwd()
if repo_root not in sys.path:
    sys.path.insert(0, repo_root)

if importlib.util.find_spec("cortexldap.server") is None:
    raise SystemExit(1)
raise SystemExit(0)
PY
then
  echo "Impossibile importare cortexldap.server. Verifica struttura progetto e dipendenze." >&2
  exit 1
fi

export PYTHONPATH="${ROOT_DIR}${PYTHONPATH:+:${PYTHONPATH}}"
echo "Avvio CortexLDAP da ${ROOT_DIR} con Python ${PYTHON_VERSION}" >&2
exec python -m cortexldap.server
