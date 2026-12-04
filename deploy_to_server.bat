@echo off
chcp 65001 > nul
cd /d "%~dp0"
python deploy.py root@your-server-ip 48192 root@your-jump-ip
pause
