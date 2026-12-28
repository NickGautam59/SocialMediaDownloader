@echo off
setlocal
cd /d "%~dp0"
title SocialMediaDownloader V3 - Setup

where py >nul 2>&1
if errorlevel 1 (
    set "PYTHON_CMD=python"
) else (
    set "PYTHON_CMD=py -3"
)
%PYTHON_CMD% -c "import sys; assert sys.version_info >= (3,11), 'Python 3.11 or newer required'"
if errorlevel 1 goto fail

if not exist ".venv\v3\Scripts\python.exe" (
    %PYTHON_CMD% -m venv ".venv\v3"
    if errorlevel 1 goto fail
)
".venv\v3\Scripts\python.exe" -m pip install -r requirements-v3.txt
if errorlevel 1 goto fail
".venv\v3\Scripts\python.exe" -m gallery_dl --version
if errorlevel 1 goto fail
".venv\v3\Scripts\python.exe" -m yt_dlp --version
if errorlevel 1 goto fail
".venv\v3\Scripts\python.exe" -m unittest discover -s tests -v
if errorlevel 1 goto fail

where ffmpeg >nul 2>&1
if errorlevel 1 goto noffmpeg
where ffprobe >nul 2>&1
if errorlevel 1 goto noffmpeg
goto success

:noffmpeg
echo.
echo FFmpeg / FFprobe not found. Images can still be downloaded.
echo For highest-quality videos, install FFmpeg and add it to PATH.
echo Open a fresh terminal after installation.

:success
echo.
echo V3 setup complete. Run download_v3.bat.
pause
exit /b 0

:fail
echo.
echo Setup failed. Check the error above before starting the application.
pause
exit /b 1
