@echo off
title ATC365 PTFS Flight Tracker
cd /d "%~dp0"

where python >nul 2>nul
if errorlevel 1 (
    echo Python was not found. Install Python 3.10+ and try again.
    pause
    exit /b 1
)

echo Installing or checking required Python packages...
python -m pip install -r requirements.txt
if errorlevel 1 (
    echo.
    echo Package installation failed. Check your Python version and internet connection.
    pause
    exit /b 1
)

echo.
echo Starting ATC365 PTFS Flight Tracker...
python main.py
if errorlevel 1 (
    echo.
    echo The tracker closed with an error.
    pause
)
