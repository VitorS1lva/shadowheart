@echo off
cd /d "%~dp0"
title Shadowheart
rem Primeira vez neste PC (ou pasta copiada de outro PC): prepara o ambiente sozinho.
set "NEED_SETUP="
if not exist ".venv\Scripts\python.exe" set "NEED_SETUP=1"
if not defined NEED_SETUP (
  ".venv\Scripts\python.exe" -c "import PIL, pystray" >nul 2>&1 || set "NEED_SETUP=1"
)
if defined NEED_SETUP (
  call "%~dp0setup.bat"
  if errorlevel 1 exit /b 1
  cls
)
".venv\Scripts\python.exe" -m shadowheart.console %*
