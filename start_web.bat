@echo off
setlocal
chcp 65001 > nul
cd /d "%~dp0" || exit /b 1
set "PYTHON=python"
if exist "venv\Scripts\python.exe" set "PYTHON=venv\Scripts\python.exe"
if exist ".venv\Scripts\python.exe" set "PYTHON=.venv\Scripts\python.exe"
echo ========================================================
echo   Запуск веб-сайта и панели управления VelTon VPN...
echo ========================================================
"%PYTHON%" run_web.py
set "result=%errorlevel%"
if not defined VELTON_NO_PAUSE pause
exit /b %result%
