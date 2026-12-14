@echo off
REM Aplica uma nova versao do Argus: dependencias, migracoes e arquivos estaticos.
chcp 65001 >nul
cd /d "%~dp0"
set "VPY=.venv\Scripts\python.exe"
"%VPY%" -m pip install -r requirements.txt -q || goto falha
"%VPY%" manage.py migrate || goto falha
"%VPY%" manage.py inicializar_argus || goto falha
"%VPY%" manage.py collectstatic --noinput -v 0 || goto falha
echo Atualizacao concluida. Reinicie o executar.bat.
pause
exit /b 0
:falha
echo [ERRO] Atualizacao interrompida.
pause
exit /b 1
