@echo off
REM SiteGuard one-time setup on Windows.
REM Python 3.11 is recommended; 3.12 and 3.13 also work (see README, "Fall detection").
REM Needs internet ONCE: it downloads the packages and the models, so the demo can run offline.
cd /d "%~dp0"

if exist venv\Scripts\python.exe (
    echo venv already exists - reusing it. Delete the venv folder to start fresh.
) else (
    py -3.11 -m venv venv 2>nul || py -3.12 -m venv venv 2>nul || py -3.13 -m venv venv 2>nul || python -m venv venv
)
if not exist venv\Scripts\python.exe (
    echo Could not create the venv. Install Python 3.11 from python.org and tick "Add Python to PATH".
    pause
    exit /b 1
)

call venv\Scripts\activate.bat
python --version
python -m pip install --upgrade pip
pip install -r requirements.txt
if errorlevel 1 echo WARNING: some packages failed to install - read the messages above.

echo.
echo Downloading the models and making placeholder sounds...
python -c "import detector; detector.load_model()"
python fall.py --download-model
python scripts\make_placeholder_audio.py

echo.
echo Health check:
python config.py
echo.
echo Setup done. Next time, activate the venv with:  venv\Scripts\activate
pause
