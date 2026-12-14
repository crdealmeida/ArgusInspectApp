"""Gera o arquivo .env do Argus perguntando o mínimo necessário.

Chamado pelos instaladores (instalar.bat / instalar.sh); se o .env já existe, não faz nada,
para uma reinstalação não trocar a chave secreta nem a senha do banco.
"""

import getpass
import secrets
import socket
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
ARQUIVO = RAIZ / ".env"


def perguntar(texto, padrao=""):
    resposta = input(f"{texto} [{padrao}]: ").strip()
    return resposta or padrao


def pedir_senha():
    """Senha vai entre aspas simples no .env (sem expansão de $); por isso não pode conter aspas simples."""
    while True:
        senha = getpass.getpass("Senha do usuário do banco: ")
        if senha and "'" not in senha:
            return senha
        print("Senha vazia ou com aspas simples ('): informe outra.")


def main():
    if ARQUIVO.exists():
        print(".env já existe — mantido sem alterações.")
        return
    print("\n=== Configuração do Argus Inspect ===")
    print("Banco de dados: 1 = PostgreSQL (recomendado)   2 = SQLite (só para avaliação)")
    opcao = perguntar("Escolha", "1")
    linhas = [
        f"ARGUS_SECRET_KEY={secrets.token_urlsafe(50)}",
        "ARGUS_DEBUG=false",
    ]
    if opcao == "2":
        linhas += ["ARGUS_DB_ENGINE=sqlite", "ARGUS_DB_NAME=argus.sqlite3"]
    else:
        linhas += [
            "ARGUS_DB_ENGINE=postgres",
            f"ARGUS_DB_HOST={perguntar('Servidor PostgreSQL', 'localhost')}",
            f"ARGUS_DB_PORT={perguntar('Porta', '5432')}",
            f"ARGUS_DB_NAME={perguntar('Nome do banco', 'argus')}",
            f"ARGUS_DB_USER={perguntar('Usuário do banco', 'argus_app')}",
            f"ARGUS_DB_PASSWORD='{pedir_senha()}'",
        ]
    nome_maquina = socket.gethostname().lower()
    hosts = perguntar("Nomes/IPs pelos quais a intranet acessa o Argus (separados por vírgula)",
                      f"localhost,127.0.0.1,{nome_maquina}")
    porta = perguntar("Porta HTTP do Argus", "8000")
    linhas += [
        f"ARGUS_ALLOWED_HOSTS={hosts}",
        "ARGUS_CSRF_TRUSTED_ORIGINS=" + ",".join(f"http://{h.strip()}:{porta}" for h in hosts.split(",") if h.strip()),
        "ARGUS_HOST=0.0.0.0",
        f"ARGUS_PORT={porta}",
        "ARGUS_THREADS=8",
        "ARGUS_HTTPS=false",
        "ARGUS_TIME_ZONE=America/Sao_Paulo",
    ]
    ARQUIVO.write_text("\n".join(linhas) + "\n", encoding="utf-8")
    print(f".env criado em {ARQUIVO}")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(1)
