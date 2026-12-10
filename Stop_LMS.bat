@echo off
title Stop PrahaarTube LMS
color 0C
echo Stopping PrahaarTube LMS server...
for /f "tokens=5" %%a in ('netstat -aon ^| findstr :8080 ^| findstr LISTENING') do (
    taskkill /F /PID %%a >nul 2>&1
)
taskkill /F /IM cloudflared.exe >nul 2>&1
echo [OK] LMS Server has been stopped.
timeout /t 2 >nul
exit
