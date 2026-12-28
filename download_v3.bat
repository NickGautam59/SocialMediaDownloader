@echo off
setlocal
cd /d "%~dp0"
title SocialMediaDownloader V3
if not exist ".venv\v3\Scripts\python.exe" (
    echo Run setup_v3.bat first.
    pause
    exit /b 1
)
".venv\v3\Scripts\python.exe" -m v3
if errorlevel 1 (
    echo V3 ended with an error.
    pause
    exit /b 1
)
exit /b 0
