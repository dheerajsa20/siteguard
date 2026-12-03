@echo off
REM SiteGuard exhibition demo (older Streamlit dashboard):
REM   1. closes a SiteGuard detector still running from before
REM   2. opens the dashboard in a new window (http://localhost:8501)
REM   3. runs main.py on the video, replaying it forever (--loop)
REM Usage:  run_demo.bat                 (the NEWEST video in videos\)
REM         run_demo.bat videos\other.mp4
REM         run_demo.bat 0               (webcam)
REM         run_demo.bat "rtsp://USER:PASSWORD@CAMERA-IP:554/..."   (live CCTV camera, in quotes)
cd /d "%~dp0"

if not exist venv\Scripts\activate.bat (
    echo venv not found. Run setup.bat first.
    pause
    exit /b 1
)
REM (rename this window first, so a terminal reused from an earlier run does not close itself)
title SiteGuard starting
taskkill /FI "WINDOWTITLE eq SiteGuard detector*" /T /F >nul 2>&1
taskkill /FI "WINDOWTITLE eq SiteGuard console*" /T /F >nul 2>&1
call venv\Scripts\activate.bat

set "VIDEO=%~1"
if "%VIDEO%"=="" for /f "delims=" %%f in ('dir /b /o-d /a-d videos\*.mp4 2^>nul') do if not defined VIDEO set "VIDEO=videos\%%f"
if "%VIDEO%"=="" (
    echo No video in the videos folder. Copy one there, or give a path: run_demo.bat videos\other.mp4
    pause
    exit /b 1
)
set "LIVE="
if "%VIDEO%"=="0" set "LIVE=1"
if "%VIDEO%"=="1" set "LIVE=1"
if /i "%VIDEO:~0,7%"=="rtsp://" set "LIVE=1"
if /i "%VIDEO:~0,7%"=="http://" set "LIVE=1"
if /i "%VIDEO:~0,8%"=="https://" set "LIVE=1"
set "SITEGUARD_SOURCE=%VIDEO%"
set "LOOP="
if defined LIVE goto start
set "LOOP=--loop"
if exist "%VIDEO%" goto start
echo The video file was not found: "%VIDEO%"
echo Copy the video there, or give a path: run_demo.bat videos\other.mp4
pause
exit /b 1

:start
title SiteGuard detector
if defined LIVE (echo Live camera) else (echo Playing "%VIDEO%")
start "SiteGuard Dashboard" cmd /k "call venv\Scripts\activate.bat && streamlit run dashboard.py"
echo Waiting 5 seconds for the dashboard to start...
timeout /t 5 /nobreak >nul
REM main.py reads the video / camera address from SITEGUARD_SOURCE (safe for & ? and passwords)
python main.py %LOOP%
echo.
echo main.py stopped. The dashboard keeps running in its own window - close it when done.
pause
