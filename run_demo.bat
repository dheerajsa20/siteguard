@echo off
REM SiteGuard exhibition demo:
REM   1. opens the dashboard in a new window (http://localhost:8501)
REM   2. runs main.py on videos\demo.mp4, replaying it forever (--loop)
REM Usage:  run_demo.bat                 (videos\demo.mp4)
REM         run_demo.bat videos\other.mp4
REM         run_demo.bat 0               (webcam)
cd /d "%~dp0"

if not exist venv\Scripts\activate.bat (
    echo venv not found. Run setup.bat first.
    pause
    exit /b 1
)
call venv\Scripts\activate.bat

set "VIDEO=videos\demo.mp4"
if not "%~1"=="" set "VIDEO=%~1"
if "%VIDEO%"=="0" goto start
if not exist "%VIDEO%" (
    echo %VIDEO% not found. Copy the demo video there, or give a path: run_demo.bat videos\other.mp4
    pause
    exit /b 1
)

:start
start "SiteGuard Dashboard" cmd /k "call venv\Scripts\activate.bat && streamlit run dashboard.py"
echo Waiting 5 seconds for the dashboard to start...
timeout /t 5 /nobreak >nul
python main.py --source "%VIDEO%" --loop
echo.
echo main.py stopped. The dashboard keeps running in its own window - close it when done.
pause
