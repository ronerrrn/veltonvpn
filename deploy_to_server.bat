@echo off
setlocal
chcp 65001 > nul
cd /d "%~dp0" || exit /b 1
set "PYTHON=python"
if exist "venv\Scripts\python.exe" set "PYTHON=venv\Scripts\python.exe"
if exist ".venv\Scripts\python.exe" set "PYTHON=.venv\Scripts\python.exe"
"%PYTHON%" deploy.py %*
set "result=%errorlevel%"
if not defined VELTON_NO_PAUSE pause
exit /b %result%
