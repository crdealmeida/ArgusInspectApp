#!/usr/bin/env bash
# Instalador do Argus Inspect para Linux/WSL (Ubuntu/Debian).
# Uso: ./instalar.sh            -> instala o app
#      ./instalar.sh --criar-banco  -> também cria usuário e banco no PostgreSQL local (via sudo)
set -euo pipefail
cd "$(dirname "$0")"

PY=""
for candidato in python3.13 python3.12 python3; do
  if command -v "$candidato" >/dev/null 2>&1 && "$candidato" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 12) else 1)'; then
    PY="$candidato"; break
  fi
done
[ -n "$PY" ] || { echo "[ERRO] Python 3.12+ não encontrado (sudo apt install python3 python3-venv)."; exit 1; }
echo "Python: $($PY --version)"

if [ "${1:-}" = "--criar-banco" ]; then
  read -rsp "Senha para o usuário argus_app do PostgreSQL: " SENHA; echo
  sudo -u postgres psql -v ON_ERROR_STOP=1 -v senha="$SENHA" -f scripts/criar_banco_postgres.sql
fi

[ -x .venv/bin/python ] || "$PY" -m venv .venv
VPY=.venv/bin/python
"$VPY" -m pip install --upgrade pip -q
"$VPY" -m pip install -r requirements.txt -q
"$VPY" scripts/configurar_env.py
chmod 600 .env
"$VPY" manage.py migrate
"$VPY" manage.py inicializar_argus
"$VPY" manage.py collectstatic --noinput -v 0

read -rp "Criar um usuário administrador agora? (S/N) [S]: " R || R=""; R=${R:-S}
[[ "$R" =~ ^[Ss]$ ]] && "$VPY" manage.py createsuperuser
read -rp "Carregar dados de DEMONSTRAÇÃO (somente avaliação)? (S/N) [N]: " R || R=""; R=${R:-N}
[[ "$R" =~ ^[Ss]$ ]] && "$VPY" manage.py carregar_exemplo

echo
echo "Instalação concluída. Inicie com: ./executar.sh"
echo "Para subir como serviço: veja scripts/argus.service"
