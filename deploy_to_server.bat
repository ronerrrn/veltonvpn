@echo off
chcp 65001 > nul
cd /d "%~dp0"
python deploy.py %*
set "result=%errorlevel%"
if not defined VELTON_NO_PAUSE pause
exit /b %result%
