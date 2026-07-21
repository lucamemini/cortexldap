#!/usr/bin/env bash

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENV_DIR="${ROOT_DIR}/.venv"
BOOTSTRAP_MARKER="${VENV_DIR}/.cortexldap_bootstrapped"

find_python() {
  local candidate
  for candidate in python3.11 python3.12 python3.10 python3.9 python3; do
    if command -v "${candidate}" >/dev/null 2>&1; then
      echo "${candidate}"
      return 0
    fi
  done
  return 1
}

PYTHON_BIN="$(find_python || true)"

if [[ -z "${PYTHON_BIN}" ]]; then
  echo "Nessun interprete Python compatibile trovato nel PATH" >&2
  exit 1
fi

if [[ ! -d "${VENV_DIR}" ]]; then
  "${PYTHON_BIN}" -m venv "${VENV_DIR}"
fi

source "${VENV_DIR}/bin/activate"

if [[ ! -f "${BOOTSTRAP_MARKER}" || "${CORTEXLDAP_FORCE_REINSTALL:-0}" == "1" ]]; then
  python -m pip install --upgrade pip

  if [[ "${CORTEXLDAP_INSTALL_DEV:-0}" == "1" ]]; then
    python -m pip install -e ".[dev]"
  else
    python -m pip install -e .
  fi

  touch "${BOOTSTRAP_MARKER}"
fi

exec python -m cortexldap.server
