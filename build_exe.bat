@echo off
setlocal
cd /d "%~dp0"
echo ==============================================
echo   Display Control - build exe and installer
echo ==============================================
set "PY="
for %%v in (3.12 3.11 3.13) do if not defined PY (py -%%v -c "import tkinter" >nul 2>nul && set "PY=py -%%v")
if not defined PY (
  where python >nul 2>nul
  if not errorlevel 1 set "PY=python"
)
if not defined PY goto nopython
echo Using:
%PY% --version
for /f %%V in ('%PY% -c "from app_version import APP_VERSION; print(APP_VERSION)"') do set "APP_VERSION=%%V"
if not defined APP_VERSION set "APP_VERSION=1.1.5"
%PY% -c "import tkinter" >nul 2>nul
if errorlevel 1 goto notk

echo.
echo [1/4] Installing build tools and packages...
%PY% -m pip install --upgrade pip
%PY% -m pip install mss pillow pywin32 ffpyplayer imageio-ffmpeg numpy "soundcard>=0.4.4" "sounddevice>=0.5.1" PySide6 cyndilib==0.1.4 pyinstaller
if errorlevel 1 goto pipfail

echo.
echo [2/4] Building DisplayControl.exe (a few minutes)...
if exist build rmdir /s /q build
if exist dist rmdir /s /q dist
%PY% -m PyInstaller --noconfirm --clean --onedir --windowed --name DisplayControl --icon icon.ico ^
  --collect-all cyndilib --collect-all imageio_ffmpeg --collect-all soundcard --collect-all sounddevice --collect-all _sounddevice_data --hidden-import pythoncom --hidden-import pywintypes ^
  --hidden-import win32com --hidden-import win32com.client ^
  --hidden-import win32gui --hidden-import win32con ^
  --collect-submodules win32com --collect-all ffpyplayer ^
  display_control.py
if errorlevel 1 goto buildfail
if exist undertaker_entrance.mp3 copy /y undertaker_entrance.mp3 "dist\DisplayControl\undertaker_entrance.mp3" >nul
copy /y README.md "dist\DisplayControl\README.md" >nul
copy /y RELEASE_NOTES.md "dist\DisplayControl\RELEASE_NOTES.md" >nul
copy /y icon.ico "dist\DisplayControl\icon.ico" >nul
xcopy /e /i /y bibles "dist\DisplayControl\_internal\bibles" >nul

echo.
echo [3/4] Making the portable zip...
powershell -NoProfile -Command "Compress-Archive -Path 'dist\DisplayControl\*' -DestinationPath 'TanghalDeck_Portable.zip' -Force"

echo.
echo [4/4] Making the installer (Inno Setup)...
set "ISCC="
if exist "%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe" set "ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if exist "%ProgramFiles%\Inno Setup 6\ISCC.exe" set "ISCC=%ProgramFiles%\Inno Setup 6\ISCC.exe"
if exist "%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe" set "ISCC=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"
if defined ISCC goto haveiscc
echo Inno Setup not found. Trying to install it with winget...
winget install -e --id JRSoftware.InnoSetup --silent --accept-package-agreements --accept-source-agreements
if exist "%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe" set "ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if exist "%ProgramFiles%\Inno Setup 6\ISCC.exe" set "ISCC=%ProgramFiles%\Inno Setup 6\ISCC.exe"
if exist "%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe" set "ISCC=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"
if defined ISCC goto haveiscc
echo.
echo Could not install Inno Setup automatically.
echo Install it from https://jrsoftware.org/isdl.php then run this file again.
echo The portable version was still built: TanghalDeck_Portable.zip
goto done

:haveiscc
"%ISCC%" "/DAppVersion=%APP_VERSION%" installer.iss
if errorlevel 1 goto isfail
echo.
echo ==============================================
echo  DONE
echo  Installer : installer_output\TanghalDeck_Setup.exe
echo  Portable  : TanghalDeck_Portable.zip
echo  Share the Setup.exe. On any Windows PC: double-click, Next, Install.
echo  The PC needs Microsoft PowerPoint for the PowerPoint feature.
echo ==============================================
goto done

:nopython
echo Python was not found. Install Python 3.12 or 3.13 from https://www.python.org/downloads/
echo and tick "Add python.exe to PATH", then run this again.
goto done
:notk
echo This Python has no Tkinter. Reinstall Python and keep "tcl/tk and IDLE" ticked.
goto done
:pipfail
echo Package install FAILED. Read the error above.
goto done
:buildfail
echo BUILD FAILED. Read the error above.
goto done
:isfail
echo The installer step FAILED. Read the error above.
goto done

:done
echo.
pause
endlocal
