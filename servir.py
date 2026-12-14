"""Sobe o Argus Inspect na intranet com o Waitress (funciona igual no Windows e no Linux).

Uso: python servir.py  — host/porta/threads vêm do .env (ARGUS_HOST, ARGUS_PORT, ARGUS_THREADS).
"""

import os

from dotenv import load_dotenv

load_dotenv()
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

from waitress import serve  # noqa: E402

from config.wsgi import application  # noqa: E402

if __name__ == "__main__":
    host = os.getenv("ARGUS_HOST", "0.0.0.0")
    porta = int(os.getenv("ARGUS_PORT", "8000"))
    print(f"Argus Inspect em http://{host}:{porta}/  (Ctrl+C para parar)")
    serve(application, host=host, port=porta, threads=int(os.getenv("ARGUS_THREADS", "8")))
