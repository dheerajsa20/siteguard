@echo off
REM SiteGuard with the web console (one command for the exhibition):
REM   1. closes a SiteGuard detector / console still running from before (otherwise the OLD video
REM      keeps playing into the console)
REM   2. starts the detector (main.py) in its own window (no video window: the console shows the video)
REM   3. starts the web console here and opens http://localhost:8000 in the browser
REM Usage:  run_console.bat                    (the NEWEST video in videos\, in a loop; webcam if none)
REM         run_console.bat videos\other.mp4   (that video, in a loop)
REM         run_console.bat 0                  (webcam)
REM Stop: press Ctrl+C here, and close the "SiteGuard detector" window.
cd /d "%~dp0"

if not exist venv\Scripts\activate.bat (
    echo venv not found. Run setup.bat first.
    pause
    exit /b 1
)

REM --- close what is left from an earlier start (no message if nothing is running)
REM (rename this window first, so a terminal reused from an earlier run does not close itself)
title SiteGuard starting
taskkill /FI "WINDOWTITLE eq SiteGuard detector*" /T /F >nul 2>&1
taskkill /FI "WINDOWTITLE eq SiteGuard console*" /T /F >nul 2>&1
title SiteGuard console
call venv\Scripts\activate.bat

set "SOURCE=%~1"
if not "%SOURCE%"=="" goto chosen
if exist videos\*.mp4 (
    echo Videos in the videos folder ^(newest first^):
    for /f "delims=" %%f in ('dir /b /o-d /a-d videos\*.mp4') do (
        echo    videos\%%f
        if not defined SOURCE set "SOURCE=videos\%%f"
    )
    echo To play another one:  run_console.bat videos\NAME.mp4
    echo.
)
if "%SOURCE%"=="" set "SOURCE=0"

:chosen
set "LOOP=--loop --realtime"
if "%SOURCE%"=="0" set "LOOP="
if "%SOURCE%"=="1" set "LOOP="
if not "%LOOP%"=="" if not exist "%SOURCE%" (
    echo %SOURCE% not found. Give a video file, or 0 for the webcam: run_console.bat 0
    pause
    exit /b 1
)

echo Starting the detector on %SOURCE% ...
start "SiteGuard detector" cmd /k "call venv\Scripts\activate.bat && python main.py --source "%SOURCE%" %LOOP% --no-display"
echo Starting the web console (the browser opens by itself) ...
python -m console
echo.
echo The console stopped. Close the "SiteGuard detector" window to stop detection too.
pause
