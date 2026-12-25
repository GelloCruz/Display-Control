# Display Control

Run every screen from one Windows app. Send a PowerPoint, a countdown timer, a message, a black screen or a video to any monitor or projector, and control it all from a single window.

**Download:** go to [Releases](../../releases/latest) and get `TanghalDeck_Setup.exe`, then double-click it and choose Next and Install.

## Features
- PowerPoint remote: next, previous, jump to any slide from thumbnails, with a current and next slide preview; **Show Current PPT** restores the presentation and remote without choosing the file again
- Saved Lyrics: keep a searchable song library with titles and lyrics, edit songs, and present each blank-line-separated verse/chorus as its own slide
- Lyrics presentation: 48 entrance effects and 48 exit effects; 50 additional animated background themes available in both Praise and Worship palettes, plus the original effects; custom background image, colors, font and text size; configurable entrance/exit duration and delay; navigate with the remote buttons, arrow keys or Space
- Facebook Live camera streaming with separate microphone and desktop-audio mixer channels, live audio meters and capture warnings\n- Live preview of every display; rename displays
- Countdown timer with alarm sound
- Black screen and text messages
- Video, audio and image playback with a seek bar, 10 second back and forward, pause and resume from the same spot, loop, mute and volume
- Dark, light or "Match Windows" theme, any installed font, and adjustable text size (Settings, Appearance)
- Copy (mirror) one display onto another
- Unified browser/mobile remote: connect from a computer, phone or tablet and use dedicated Lyrics, Bible, Timer and PowerPoint controls; the responsive interface supports touch input and can be added to a phone home screen
- Remote permissions: the browser remote controls presentation content, timer and PowerPoint; Camera & Live and streaming controls are intentionally not exposed remotely and must be operated on the main TanghalDeck PC
- Control another PC: on the PC to be controlled, click **Remote access** and turn it on; on the other, click **Control another PC** and paste the address and access key (both PCs need Tailscale)

Lyrics and lyrics-background preferences are stored locally in `%APPDATA%\DisplayControl` when installed (`saved_lyrics.json` and `lyrics_style.json`), so they remain writable even when the app is installed under Program Files and survive app upgrades. When running from source, the files are stored beside the Python script. Existing files beside an older installed executable are read as a migration fallback.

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
On Windows with Python 3.12 or 3.13, double-click `build_exe.bat`. It produces `installer_output\TanghalDeck_Setup.exe` and `TanghalDeck_Portable.zip`.

## In-app updates

The installed Windows app checks GitHub Releases for a newer version at startup. The update prompt includes the release notes, and **Update Now** downloads the installer with a live byte/percentage indicator. The download is verified against the release SHA-256 checksum before installation. The existing Inno Setup installation progress window remains visible while the update is applied in place; the app then reopens automatically. After a successful update, a **What's New** window displays that release's notes once, on the next launch. You can also use **Check for Updates** in the main window. Saved lyrics, lyrics styles and settings are stored in `%APPDATA%\DisplayControl` and are not removed by an update.

Publish releases with version tags (for example `v1.1.5`) so the updater can detect them. The release must include `TanghalDeck_Setup.exe`.

## Publish a new version
1. Update `APP_VERSION` in `app_version.py` and write the user-facing changes in `RELEASE_NOTES.md`.
2. Commit and push the changes to `main`.
3. Create and push a new version tag (the next release after v1.1.4 is `v1.1.5`):
```
git tag v1.1.27
git push origin main
git push origin v1.1.27
```
The **Build Windows installer** workflow builds the installer, packages the release notes, generates a SHA-256 checksum, and attaches the installer, checksum, and portable ZIP to the GitHub Release. The website in `docs/` always links to the newest release.

## Website
`docs/index.html` is the landing page. Turn it on in **Settings, Pages**: Source = *Deploy from a branch*, Branch = `main`, Folder = `/docs`.

## Video playback
Videos play with the Windows built-in player first. If Windows cannot open a file (for example H.265/HEVC or AV1), the app automatically switches to its built-in FFmpeg player (`ffpyplayer`).

## Optional timer sound
Put an audio file named `undertaker_entrance.mp3` next to the program, or choose any file in **Settings**. Without one, the timer uses a Windows beep.


### Praise and Worship presentation styles

The Saved Lyrics background settings include two selectable visual styles: **Praise** (energetic purple, red and gold motion palettes) and **Worship** (calmer blue atmospheric palettes). Both support Aurora, moving waves, floating particles, starfield and light-beam effects. The selected style and visual settings are saved in the user data folder and are rendered in both the live projector output and the lyrics preview.


### Expanded lyrics effects library

The Lyrics Background & Effects window now includes:
- **48 entrance animations** and **48 exit animations**, including fades, slides, zooms, flips, spins, cascades, curtains, ripples, glows and more.
- **50 additional animated background themes**, selectable for either Praise or Worship. The chosen presentation style automatically uses its own energetic or atmospheric colour palette.
- Separate entrance and exit durations, plus separate delays before entrance and exit. Existing saved settings continue to load; the new exit delay defaults to zero.
- The original background effects and existing controls remain available.


### Per-effect presets and color tools

- Background brightness, contrast, saturation, softness, opacity and motion speed are now stored independently for each selected moving background effect.
- Entrance and exit effects each retain their own duration and delay settings; changing the selected effect loads its saved values instead of reusing the previous effect's adjustments.
- Both Background Visual Adjustments and Lyrics Animation & Timing include a **Default Settings** button to reset the current controls.
- The color palette offers curated swatches inspired by the supplied color-wheel reference, a custom color dialog, and complementary/triadic/analogous color suggestions.
- Font size includes quick presets from 24 to 120 while keeping the editable size field.


## MIDI controller support

Tanghal Deck supports MIDI input devices for hands-free control. Install dependencies with `pip install -r requirements.txt`, connect a MIDI controller, then open **MIDI Control** from the navigation panel. Choose the input device, click **Connect**, select an action, and click **Learn MIDI button** before pressing the physical MIDI button/key. Mappings are saved in `data/midi.json` (or the app data folder used by the installation).

Available actions: next lyrics slide, previous lyrics slide, start/pause timer, and reset timer. MIDI sends control messages; it does not carry your instrument's audio.


## Diagnostics and support reports

TanghalDeck writes local rotating logs to `%APPDATA%\DisplayControl\diagnostics` when installed (or the project folder's `diagnostics` directory when run from source). Unhandled main-thread, worker-thread and Tkinter callback exceptions are captured as local crash reports. No telemetry or crash report is uploaded automatically.

To create a support report, open **Settings** and choose **Export diagnostics report…** under **Diagnostics & support**. The report includes application/runtime information, detected dependencies, active thread names, recent application logs and recent crash reports. It does not intentionally include settings files, song lyrics or media files. Review the report before sharing it.


### Stability Batch 02

- Fixed the Displays menu Refresh callback.
- Added bounded shutdown waits for the main preview worker and audio input meter/listener workers.
- Prevented duplicate main-window shutdown sequences.
- Added source-level regression tests for these lifecycle and menu fixes.


### Audio device recovery
Microphone and desktop-audio capture workers retry the selected device after a capture failure, with a bounded backoff. The app keeps the selected device name and does not silently switch to a different input. Disconnect and reconnect messages appear in the Camera & Live status area. If a device remains unavailable, reconnect attempts continue until the channel is closed or the device becomes available again.


### Camera and live-production recovery

Camera & Live watches for camera-device changes in the Qt preview. If the selected camera is unplugged or reports a capture error, TanghalDeck retries that same camera when it becomes available again; it does not silently switch to a different camera. The legacy FFmpeg preview also retries capture failures with an increasing delay capped at 15 seconds. Retry timers are cancelled when their window closes. Encoder startup failures release the temporary local audio socket, and forced shutdown waits briefly for FFmpeg to exit.


### Remote access security (Batch 05)

- Remote access remains restricted to loopback and Tailscale IP addresses; it is not exposed as a public Internet service.
- Access keys are 256-bit random values. Older shorter keys are upgraded automatically; existing remote devices must use the newly displayed key.
- Five failed key attempts from one client address within five minutes trigger a ten-minute lockout.
- Security audit events are stored locally in `remote_audit.log` (with rotation). The audit records event type, client address and limited action metadata; it does not record access keys, passwords, song lyrics or request bodies.
- Use **Remote access → New key** to revoke the previous key on all browser and Windows remote clients.
- Browser access is responsive and can be opened from a phone connected to the same Tailscale network. The browser and Windows remote client share the same administrator key.
- The remote web page and Windows client currently expose the remote operations implemented by TanghalDeck's remote API. Camera/live-studio controls and other local-only functions are not all remotely exposed yet.
- The HTTP address shown by TanghalDeck is intended for use only over Tailscale. Tailscale encrypts traffic between tailnet devices; do not port-forward this service or expose port 8765 directly to the Internet.
