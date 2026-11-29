@echo off
REM One-time setup on Windows. Needs Python 3.10 or 3.11 installed.
py -3.11 -m venv venv || py -3.10 -m venv venv
call venv\Scripts\activate
python -m pip install --upgrade pip
pip install -r requirements.txt
echo.
echo Setup done. Next time, run: venv\Scripts\activate
