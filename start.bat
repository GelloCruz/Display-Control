@echo off
cd /d "%~dp0"

rem Prefer Python 3.13 / 3.12 / 3.11 (they have ready-made video packages), then any other Python.
set "PY="
for %%v in (3.13 3.12 3.11 3.14) do if not defined PY (py -%%v -c "import tkinter" >nul 2>nul && set "PY=py -%%v")
if not defined PY (
  where python >nul 2>nul
  if not errorlevel 1 set "PY=python"
)
if not defined PY (
  echo Python was not found.
  echo Install it from https://www.python.org/downloads/ and tick "Add python.exe to PATH", then run this again.
  pause
  exit /b
)
echo Using:
%PY% --version
%PY% -c "import tkinter" >nul 2>nul
if errorlevel 1 (
  echo.
  echo This Python has no Tkinter, which the app needs.
  echo Reinstall Python and keep "tcl/tk and IDLE" ticked, or install Python 3.12 or 3.13.
  pause
  exit /b
)
echo.
echo Installing required packages...
%PY% -m pip install mss pillow pywin32 qrcode
if errorlevel 1 (
  echo.
  echo Package install FAILED. Read the error above.
  echo If you use a very new Python version ^(3.14 or newer^), install Python 3.13 and try again.
  pause
  exit /b
)
echo.
echo Installing the video fallback player ^(optional^)...
%PY% -m pip install --only-binary :all: ffpyplayer
if errorlevel 1 (
  echo.
  echo Could not install ffpyplayer for this Python version. The app still works, but some video
  echo files ^(for example H.265^) may not play. To fix it, install Python 3.13 from python.org
  echo or run: winget install Python.Python.3.13   then run this file again.
  echo.
)
echo Installing camera and sound packages...
%PY% -m pip install numpy imageio-ffmpeg "soundcard>=0.4.4" PySide6
if errorlevel 1 echo Could not install them. Camera ^& Live will have no sound until this works.
echo Installing NDI output package...
%PY% -m pip install cyndilib==0.1.4
if errorlevel 1 echo Could not install cyndilib. NDI output will not work.
echo Starting Display Control...
%PY% display_control.py
if errorlevel 1 (
  echo.
  echo The app stopped with an error. Read the message above, or open error_log.txt in this folder.
)
pause
