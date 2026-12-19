@echo off
cd /d "%~dp0"
where python >nul 2>nul
if errorlevel 1 (
  echo Python was not found.
  echo Install it from https://www.python.org/downloads/ and tick "Add python.exe to PATH", then run this again.
  pause
  exit /b
)
echo Using:
python --version
python -c "import tkinter" >nul 2>nul
if errorlevel 1 (
  echo.
  echo This Python has no Tkinter, which the app needs.
  echo Reinstall Python and keep "tcl/tk and IDLE" ticked, or install Python 3.12 or 3.13.
  pause
  exit /b
)
echo.
echo Installing required packages...
python -m pip install mss pillow pywin32
if errorlevel 1 (
  echo.
  echo Package install FAILED. Read the error above.
  echo If you use a very new Python version ^(3.14 or newer^), install Python 3.13 and try again.
  pause
  exit /b
)
echo.
echo Starting Display Control...
python display_control.py
if errorlevel 1 (
  echo.
  echo The app stopped with an error. Read the message above, or open error_log.txt in this folder.
)
pause
