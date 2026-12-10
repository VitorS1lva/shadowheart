@echo off
setlocal
cd /d "%~dp0"
title Shadowheart - preparando o ambiente

rem O .venv guarda o caminho do Python do PC onde foi criado. Copiado para outro PC, ele quebra:
rem por isso testamos se ele roda de verdade e, se nao rodar, criamos de novo.
if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" -c "import sys" >nul 2>&1
  if errorlevel 1 (
    echo O ambiente do Python veio de outro PC. Recriando...
    rmdir /s /q ".venv"
  )
)

if not exist ".venv\Scripts\python.exe" (
  set "PY="
  py -3 -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1 && set "PY=py -3"
  if not defined PY python -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1 && set "PY=python"
  if not defined PY (
    echo.
    echo Python 3.10 ou mais novo nao foi encontrado.
    echo Instale pelo site https://www.python.org/downloads/ ^(marque "Add python.exe to PATH"^)
    echo ou rode no PowerShell:  winget install Python.Python.3.13
    echo Depois abra o Shadowheart.bat de novo.
    pause
    exit /b 1
  )
  call %%PY%% -m venv .venv
  if errorlevel 1 (
    echo Nao foi possivel criar o ambiente do Python.
    pause
    exit /b 1
  )
)

".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -q -r requirements.txt
if errorlevel 1 (
  echo Falha ao instalar as dependencias. Confira a internet e rode de novo.
  pause
  exit /b 1
)
if not exist "assets\ninja_white.ico" ".venv\Scripts\python.exe" tools\make_icon.py
echo.
echo Ambiente pronto.
exit /b 0
