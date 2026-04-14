@echo off
title Dianping Auto Reply
cd /d "c:\ai_worker\dianping"
echo ========================================
echo   Dianping Auto Reply Bot
echo ========================================
echo.
echo 1. login   - first time login
echo 2. start   - start auto reply bot
echo.
set /p CMD="Enter command (login/start, default=start): "
if "%CMD%"=="" set CMD=start
if "%CMD%"=="login" goto login
goto start
:login
python dianping_login.py
goto end
:start
python dianping_autoreply.py
:end
echo.
echo Done. Press any key to close...
pause >nul
