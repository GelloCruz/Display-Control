# Display Control

Run every screen from one Windows app. Send a PowerPoint, a countdown timer, a message, a black screen or a video to any monitor or projector, and control it all from a single window.

**Download:** go to [Releases](../../releases/latest) and get `DisplayControl_Setup.exe`, then double-click it and choose Next and Install.

## Features
- PowerPoint remote: next, previous, jump to any slide from thumbnails, with a current and next slide preview
- Live preview of every display; rename displays
- Countdown timer with alarm sound
- Black screen and text messages
- Video, audio and image playback with play, pause, loop, mute and volume
- Copy (mirror) one display onto another

## Requirements
- Windows 10 or 11
- Microsoft PowerPoint (desktop, activated) for the PowerPoint feature only

Windows may show "Windows protected your PC" because the app is not code-signed. Select **More info**, then **Run anyway**.

## Run from source
```
python -m pip install -r requirements.txt
python display_control.py
```
or just double-click `start.bat`.

## Build the installer
On Windows with Python 3.12 or 3.13, double-click `build_exe.bat`. It produces `installer_output\DisplayControl_Setup.exe` and `DisplayControl_Portable.zip`.

## Publish a new version
GitHub builds the installer for you:
```
git tag v1.0.0
git push origin v1.0.0
```
The **Build Windows installer** action (Actions tab) builds it and attaches `DisplayControl_Setup.exe` to a new Release. The website in `docs/` always links to the newest release.

## Website
`docs/index.html` is the landing page. Turn it on in **Settings, Pages**: Source = *Deploy from a branch*, Branch = `main`, Folder = `/docs`.

## Video playback
Videos play with the Windows built-in player first. If Windows cannot open a file (for example H.265/HEVC or AV1), the app automatically switches to its built-in FFmpeg player (`ffpyplayer`).

## Optional timer sound
Put an audio file named `undertaker_entrance.mp3` next to the program, or choose any file in **Settings**. Without one, the timer uses a Windows beep.
