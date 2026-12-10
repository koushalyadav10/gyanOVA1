@echo off
cd /d "%~dp0"

REM Clean up any old process on port 8080
for /f "tokens=5" %%a in ('netstat -aon ^| findstr :8080 ^| findstr LISTENING') do (
    taskkill /F /PID %%a >nul 2>&1
)

REM Silently launch LMS Portal in background with 0 CMD window
start "" "PrahaarTube_LMS.vbs"
exit
