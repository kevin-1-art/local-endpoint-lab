@echo off
setlocal
set "LOCAL_APP_PORT=8765"
cd /d "%~dp0"
py -3 server.py
if errorlevel 1 python server.py
pause
