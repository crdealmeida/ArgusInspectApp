#!/usr/bin/env bash
# Aplica uma nova versão do Argus: dependências, migrações e arquivos estáticos.
set -euo pipefail
cd "$(dirname "$0")"
VPY=.venv/bin/python
"$VPY" -m pip install -r requirements.txt -q
"$VPY" manage.py migrate
"$VPY" manage.py inicializar_argus
"$VPY" manage.py collectstatic --noinput -v 0
echo "Atualização concluída. Reinicie o serviço (sudo systemctl restart argus)."
