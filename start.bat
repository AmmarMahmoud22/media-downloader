@echo off
setlocal enabledelayedexpansion
title Media Downloader - محمّل الوسائط
cd /d "%~dp0"
chcp 65001 >nul 2>nul

echo ============================================================
echo   Media Downloader - starting up
echo ============================================================

set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY (
  where python >nul 2>nul && set "PY=python"
)
if not defined PY (
  echo.
  echo [!] Python is not installed.
  echo     Install Python 3.10 or newer from https://www.python.org/downloads/
  echo     During setup tick: "Add python.exe to PATH"
  echo.
  pause
  exit /b 1
)

%PY% -c "import yt_dlp" >nul 2>nul
if errorlevel 1 (
  echo Installing yt-dlp and gallery-dl for the first time ...
  %PY% -m pip install --upgrade --quiet yt-dlp gallery-dl
)

%PY% -c "import yt_dlp, gallery_dl" >nul 2>nul
if errorlevel 1 (
  echo.
  echo [!] Could not install yt-dlp / gallery-dl automatically.
  echo     Run this manually:  %PY% -m pip install yt-dlp gallery-dl
  echo.
  pause
  exit /b 1
)

where ffmpeg >nul 2>nul
if errorlevel 1 (
  if not exist "%~dp0ffmpeg.exe" (
    if not exist "%~dp0bin\ffmpeg.exe" (
      echo.
      echo [!] ffmpeg was not found.
      echo     Without it: no video+audio merging, no MP3 conversion.
      echo     Fast fix in a new terminal:  winget install --id Gyan.FFmpeg -e
      echo     Or drop ffmpeg.exe next to this file.
      echo.
    )
  )
)

start "" http://127.0.0.1:8756
%PY% app.py %*

echo.
echo Server stopped.
pause
