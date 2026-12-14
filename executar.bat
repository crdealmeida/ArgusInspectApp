@echo off
REM Inicia o Argus Inspect (Waitress). Deixe esta janela aberta enquanto o sistema estiver em uso.
chcp 65001 >nul
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Execute instalar.bat primeiro.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" servir.py
pause
