#!/usr/bin/env bash
# Inicia o Argus Inspect com o Waitress (Ctrl+C para parar).
set -euo pipefail
cd "$(dirname "$0")"
exec .venv/bin/python servir.py
