@echo off
REM SiteGuard with the web console (one command for the exhibition):
REM   1. starts the detector (main.py) in its own window (no video window: the console shows the video)
REM   2. starts the web console here and opens http://localhost:8000 in the browser
REM Usage:  run_console.bat                    (videos\demo.mp4 in a loop if it exists, otherwise the webcam)
REM         run_console.bat videos\other.mp4   (that video, in a loop)
REM         run_console.bat 0                  (webcam)
REM Stop: press Ctrl+C here, and close the "SiteGuard detector" window.
cd /d "%~dp0"

if not exist venv\Scripts\activate.bat (
    echo venv not found. Run setup.bat first.
    pause
    exit /b 1
)
call venv\Scripts\activate.bat

set "SOURCE=%~1"
if "%SOURCE%"=="" if exist videos\demo.mp4 set "SOURCE=videos\demo.mp4"
if "%SOURCE%"=="" set "SOURCE=0"

set "LOOP=--loop"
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
