# 1.1.33

### Audio Mixer
- New My mixer switch: Auto, On or Off.

# 1.1.32

### Audio Mixer
- Fixed: a mixer split into several input strips is now detected.

# 1.1.31

### Control window
- Larger display previews, so slides are easier to read.

### Audio Mixer
- Desktop Audio and Mic/Aux now show their EQ knobs and effects only when a mixer is detected.

### Test Band
- Each test instrument now has EQ, FX, reverb, effect, knobs and preset controls.

# 1.1.30

### Video backgrounds and performance
- Video lyrics backgrounds now play on the graphics card, including in Test mode.
- New Performance window: PC specs, speed test and quality modes.
- Smoother test screen preview while presenting.
- Fixed: with a graphics card video, Emergency black now stays black.

### Live events
- Emergency black, pre-event check and cue list.
- Live Production Studio: Preview and Program, multiple cameras, overlays and transitions.
- Media Library and Recently deleted songs.
- Safer saving of data files.

### Remote access: access control and activity log
- Each person signs in with their own 6-digit PIN, with their own permissions. The old shared access key no longer works.
- People can choose their own PIN at first sign-in.
- New activity log, signed-in device list and sign-in lockout.
- Fixed: Bible search in the browser remote did not work.
- Fixed: "Go to slide" with an empty box jumped to slide 1.
- Fixed: the PIN of a newly added person was not shown.

# 1.1.29

### Mixer FX
- Introduced Mixer FX improvements and enhanced audio processing controls.
- Improved mixer channel-level effects and audio management.

### Browser-Based Remote Control
- Enhanced browser-based remote control for Lyrics, Bible, Timer and PowerPoint.
- Improved responsive controls for desktop and mobile browsers.
- Added convenient remote presentation navigation and control.
- Maintained remote authentication and security protections.

# 1.1.28

### Remote Control UI Refresh — Batch 06
- Rebuilt the browser remote as a responsive, touch-friendly TanghalDeck control center with dedicated Lyrics, Bible, Timer and PowerPoint sections.
- Lyrics: retain the searchable song library, slide preview, presentation navigation, song editing and background/effect settings.
- Bible: search bundled and user-imported Bible versions, select a verse, present it to the chosen output, and navigate the chapter from the phone or browser.
- Timer: set minutes/seconds, start/pause, reset, view live countdown status and show the timer on the selected output.
- PowerPoint: view the running presentation status, move previous/next, jump to a slide number and end the show.
- The browser remote does not expose Camera & Live controls. Camera and live-streaming operations remain available only on the main TanghalDeck computer.
- Preserved the existing Tailscale-only access and Batch 05 authentication/audit protections. The Windows remote client remains a separate interface.
- Added regression checks for the four remote sections, responsive layout, excluded Camera & Live controls and remote action wiring.


### Stability Batch 04
- Qt Camera & Live now watches Windows camera-device changes and refreshes the camera picker automatically.
- The selected camera is tracked by its device ID; when it disconnects, TanghalDeck waits for that same camera instead of silently switching to another camera.
- Camera capture errors trigger automatic reconnect attempts with a bounded backoff, and retry timers are cancelled when the camera window closes.
- The legacy Camera & Live preview now retries indefinitely with a capped delay after FFmpeg camera-capture failures; retry backoff resets when frames resume.
- Encoder startup failures close the temporary local audio socket, and forced encoder termination now waits briefly for process exit.
- Added regression tests for camera hot-plug recovery, preview retry timing, retry cancellation and encoder cleanup.

### Stability Batch 03
- Added bounded automatic retry for microphone and desktop-audio capture after device or driver errors.
- Reconnect attempts keep the originally selected device; the app does not silently switch to another input.
- Added disconnect/reconnect status messages and reset stale audio buffers while waiting for recovery.
- Closing a channel cancels its retry wait and cleans up any DirectShow FFmpeg capture process.
- Corrected the audio-processing return statement and made retry backoff callable from capture workers; added regression tests for both.


## Stability Batch 02

- Fixed **Displays → Refresh** to call the existing `App.refresh()` method; the previous menu callback referenced a nonexistent method and raised an AttributeError.
- Preview worker shutdown now waits briefly for an in-progress capture to finish.
- Audio input meter/listener workers now have an explicit stop-and-join lifecycle when the monitor is hidden or the selected input changes.
- Main application shutdown is guarded against duplicate close requests.

## Stability foundation

- Added local rotating application logs and crash reports for uncaught main-thread, worker-thread and Tkinter callback exceptions.
- Added credential redaction for common access keys, tokens, passwords and authorization headers in diagnostic output.
- Added **Settings → Diagnostics & support → Export diagnostics report** with runtime/dependency information, active thread names and recent logs.
- Diagnostics remain on the local computer; no automatic telemetry or crash upload is performed.


- Audio Mixer: Narrow view, Channels list, peak hold, groups, shared reverb, Inspector, LUFS meter, drag to reorder, strip colours.
- Scenes: fade between scenes, including IN strips and Beta test.
- Errors are now saved to a log file.

# 1.1.27

- Updater: corrected GitHub release lookup to use the TanghalDeck repository.
- Updater: publishes the complete release notes to GitHub so the in-app What's New window shows the actual changes after updating.

# 1.1.26

- Navigation: Hide panel / Open panel button, remembered between sessions.
- Camera & Live: uses NVIDIA hardware encoding when available.
- Smoother output frame rendering while streaming or recording.
- Fixed the status message after choosing a layout preset.

# 1.1.25

- Saved Lyrics: Import and Export a song, a folder, or everything to move it to another PC, including backgrounds, text style and transitions.

# 1.1.24

- Modern Navigation: improved access to dashboard sections and application controls.
- PowerPoint Remote: added Main + Slide Cards presentation layout.
- PowerPoint Remote: responsive slide thumbnail grid with five cards per row by default.
- PowerPoint Remote: fixed preview initialization and layout panel errors.
- Timer: improved background rendering and fixed timer display flickering.
- Improved application stability and interface consistency.
- Updated release and installer configuration.

# 1.1.21

- Audio Mixer: console-style channel strips, input names, master volume and limiter.
- Input Monitor for Windows audio inputs.
- Choose which mixer inputs to stream, with an audio delay setting.
- No-audio warning and automatic reconnect for live streams.

# 1.1.18

- Improved Facebook Live microphone capture buffering and normalized mono/stereo capture before mixing.
- Increased live audio input buffering and removed the forced no-buffer mode from the PCM audio input.
- Added audio-capture failure messages for microphone and desktop-audio sources while streaming.
- Added **Show Current PPT** to bring back the active PowerPoint remote and restore/reopen its slideshow without selecting the file again.


## Stability Batch 05 — Remote access security

- Upgraded remote access keys to 256-bit random values, automatically replacing legacy shorter keys.
- Added per-client failed-key throttling and a temporary lockout after repeated failures.
- Added rotating local security audit logs for denied connections, authentication failures, key rotation, media uploads and remote actions. Sensitive request contents and credentials are not recorded.
- Added browser security response headers and explicit Tailscale-only access checks.
- Documented mobile browser access, Windows remote client access, key revocation and the current remote API scope.
