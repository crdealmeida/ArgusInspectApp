@echo off
REM Instalador do Argus Inspect para Windows (servidor ou estacao da intranet).
REM Requisitos: Python 3.12+ instalado; PostgreSQL acessivel (ou SQLite para avaliacao).
setlocal
chcp 65001 >nul
cd /d "%~dp0"
echo ============================================
echo   Argus Inspect - instalacao
echo ============================================

set "PY="
py -3 -c "import sys; sys.exit(0 if sys.version_info >= (3, 12) else 1)" >nul 2>nul
if %errorlevel%==0 set "PY=py -3"
if defined PY goto achou_python
python -c "import sys; sys.exit(0 if sys.version_info >= (3, 12) else 1)" >nul 2>nul
if %errorlevel%==0 set "PY=python"
if defined PY goto achou_python
echo [ERRO] Python 3.12 ou superior nao encontrado. Instale em https://www.python.org/downloads/
echo        marcando "Add python.exe to PATH" e execute este arquivo de novo.
goto falha

:achou_python
echo Python encontrado: %PY%
if not exist ".venv\Scripts\python.exe" (
  echo Criando ambiente virtual .venv ...
  %PY% -m venv .venv || goto falha
)
set "VPY=.venv\Scripts\python.exe"

echo Instalando dependencias ...
"%VPY%" -m pip install --upgrade pip -q || goto falha
"%VPY%" -m pip install -r requirements.txt -q || goto falha

"%VPY%" scripts\configurar_env.py || goto falha

echo Criando/atualizando tabelas do banco ...
"%VPY%" manage.py migrate || goto falha_banco
"%VPY%" manage.py inicializar_argus || goto falha
"%VPY%" manage.py collectstatic --noinput -v 0 || goto falha

echo.
set "RESP=S"
set /p "RESP=Criar um usuario administrador agora? (S/N) [S]: "
if /i "%RESP%"=="S" "%VPY%" manage.py createsuperuser

set "RESP=N"
set /p "RESP=Carregar dados de DEMONSTRACAO (somente para avaliacao)? (S/N) [N]: "
if /i "%RESP%"=="S" "%VPY%" manage.py carregar_exemplo

echo.
echo Instalacao concluida. Para iniciar o Argus execute: executar.bat
echo Cadastre os sistemas (siglas) em Administracao antes de incluir modulos.
pause
exit /b 0

:falha_banco
echo [ERRO] Nao foi possivel acessar o banco. Confira o PostgreSQL e os dados do arquivo .env
echo        (para criar o banco: psql -U postgres -v senha="SUA_SENHA" -f scripts\criar_banco_postgres.sql)
:falha
echo [ERRO] A instalacao foi interrompida. Leia a mensagem acima.
pause
exit /b 1
