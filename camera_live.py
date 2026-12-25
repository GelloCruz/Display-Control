"""Camera & Live window: preview a camera and microphone, record, and stream to Facebook Live."""
import atexit, collections, json, math, os, re, socket, subprocess, sys, threading, time
import tkinter as tk
from tkinter import ttk, messagebox
from pathlib import Path
import asio_capture
from PIL import Image, ImageDraw, ImageFont, ImageOps, ImageTk

PW, PH = 960, 540
FB_SERVER = "rtmps://live-api-s.facebook.com:443/rtmp/"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_window = None
# keeps Windows from slowing the video down when another window is in front
BUSY_PRIORITY = getattr(subprocess, "ABOVE_NORMAL_PRIORITY_CLASS", 0)
NO_MIC, NO_SOUND, NO_DISPLAY = "(no microphone)", "(off)", "(none)"
CAMERA_ONLY, FULL, CORNER = "(camera only)", "Full screen", "Small, over the camera"
SOUND_ON = "(on)"                               # record the default speaker or earphones
CHUNK = 1024
FOLDER = Path.home() / "Videos" / "Display Control"
SIZES = {"480p": (854, 480), "720p": (1280, 720), "1080p": (1920, 1080),
         "1440p (recording only)": (2560, 1440)}
# aspect ratio -> preview size sent back to this window
ASPECTS = {"16:9": (PW, PH), "4:3": (720, 540), "1:1": (720, 720), "9:16": (406, 720)}
DEFAULTS = dict(aspect="16:9", pipx="1", pipy="1", pipw="", cam="", mic="", speaker=SOUND_ON, soundver="2", mode="Auto", profile="Facebook Live - Stable",
                size="720p", fps="30", stream_fps="30", vbitrate="3500", preset="ultrafast",
                recording_format="MP4", abitrate="128", rate="48000", channels="Stereo",
                micdb="0", spkdb="-8", micmute="", spkmute="", out="", source=CAMERA_ONLY, layout=FULL, keep=True)

FB_PROFILES = {
    "Custom": {},
    "Facebook Live - Stable": dict(size="720p", stream_fps="30", vbitrate="3500",
                                   preset="ultrafast", abitrate="128", rate="48000", channels="Stereo"),
    "Facebook Live - Full HD": dict(size="1080p", stream_fps="30", vbitrate="5500",
                                    preset="veryfast", abitrate="128", rate="48000", channels="Stereo"),
    "Facebook Live - 1080p60": dict(size="1080p", stream_fps="60", vbitrate="8000",
                                    preset="ultrafast", abitrate="128", rate="48000", channels="Stereo"),
}


def output_size(size, aspect):
    """Width and height of the live / recorded picture. The resolution sets the shorter side."""
    if aspect == "16:9" or aspect not in ASPECTS:
        return SIZES[size]
    short = SIZES[size][1]
    w, h = map(int, aspect.split(":"))
    long = round(short * max(w, h) / min(w, h) / 2) * 2             # H.264 needs even numbers
    return (long, short) if w >= h else (short, long)


def ffmpeg_exe():
    import imageio_ffmpeg
    return imageio_ffmpeg.get_ffmpeg_exe()


def list_devices():
    out = subprocess.run([ffmpeg_exe(), "-hide_banner", "-list_devices", "true", "-f", "dshow", "-i", "dummy"],
                         capture_output=True, encoding="utf-8", errors="replace",
                         creationflags=NO_WINDOW, timeout=20).stderr
    found = re.findall(r'"([^"]+)" \((video|audio)\)', out)
    return [n for n, k in found if k == "video"], [n for n, k in found if k == "audio"]


def camera_modes(cam):
    """The picture sizes and frame rates this camera says it can deliver."""
    out = subprocess.run([ffmpeg_exe(), "-hide_banner", "-list_options", "true", "-f", "dshow", "-i", "video=" + cam],
                         capture_output=True, encoding="utf-8", errors="replace",
                         creationflags=NO_WINDOW, timeout=20).stderr
    modes = {"Auto": []}
    for kind, name, size, fps in re.findall(
            r"(vcodec|pixel_format)=(\S+)\s+min s=\S+ fps=\S+ max s=(\d+x\d+) fps=([\d.]+)", out):
        modes[f"{size} @ {float(fps):g} fps, {name}"] = [
            "-vcodec" if kind == "vcodec" else "-pixel_format", name, "-video_size", size, "-framerate", fps]
    return modes


def net_bytes():
    """Total (received, sent) bytes of this PC, from Windows' own counters."""
    out = subprocess.run(["netstat", "-e"], capture_output=True, encoding="utf-8", errors="replace",
                         creationflags=NO_WINDOW, timeout=10).stdout
    found = re.search(r"(\d+)[ \t]+(\d+)", out)          # the first row of numbers is bytes
    return int(found[1]), int(found[2])


def clock(seconds):
    t = int(seconds)
    return f"{t // 3600:02}:{t // 60 % 60:02}:{t % 60:02}"


def preview_retry_delay(attempt):
    """Bounded camera-preview retry delay in seconds (1.5, 3, 6, 12, then 15)."""
    return min(1.5 * (2 ** max(0, int(attempt))), 15.0)


# both pictures are stamped with the same PC clock, so neither one can fall behind the other
CLOCK = "settb=1/1000000,setpts=RTCTIME"


def small_rect(picture, width, height, at, share):
    """Where the small display goes. at = position (0 to 1), share = its part of the frame width."""
    gap = width // 50
    share = share or (0.6 if height > width else 0.4)
    ratio = picture[0] / picture[1]
    w = min(width * share, width - 2 * gap, (height - 2 * gap) * ratio)
    w, h = max(1, round(w)), max(1, round(w / ratio))
    return (gap + round(at[0] * max(0, width - w - 2 * gap)),
            gap + round(at[1] * max(0, height - h - 2 * gap)), w, h)


def draw_caption(canvas, text):
    """White lyric line with a dark edge, centred near the bottom of the picture."""
    width, height = canvas.size
    draw, size = ImageDraw.Draw(canvas), min(width, height) // 20
    while True:
        for name in ("seguisb.ttf", "segoeui.ttf", "arial.ttf", "DejaVuSans.ttf"):
            try:
                font = ImageFont.truetype(name, size)
                break
            except OSError:
                font = ImageFont.load_default(size)
        if size <= 16 or draw.textlength(text, font=font) <= width * 0.92:
            break
        size -= 2                                    # shrink long lines until they fit
    draw.text((width / 2, height * 0.92), text, font=font, anchor="mm", fill="white",
              stroke_width=max(2, size // 12), stroke_fill=(0, 0, 0, 220))


def com_init():
    if os.name == "nt":
        import ctypes
        ctypes.windll.ole32.CoInitializeEx(None, 0)


def speakers():
    """Speakers and earphones, the default first. Runs on its own thread so Windows COM does not clash."""
    result = []
    def work():
        try:
            import soundcard                      # first: it fails if COM was already started
            com_init()
            first = soundcard.default_speaker().name
            result.append(sorted((d.name for d in soundcard.all_speakers()), key=lambda n: n != first))
        except Exception as e:
            result.append(e)
    t = threading.Thread(target=work, daemon=True)
    t.start()
    t.join(10)
    if not result or isinstance(result[0], Exception):
        raise RuntimeError(result[0] if result else "Windows did not answer")
    return result[0]


def port_free(name):
    """Windows may rename a device moved to another USB port: "Line (2- USB Audio)" is "Line (USB Audio)"."""
    return re.sub(r"\(\s*\d+\s*-\s*", "(", name)


def microphones():
    """Recording devices, listed the same way as Input Monitor. DirectShow names if that fails."""
    result = []
    def work():
        try:
            import soundcard                      # first: it fails if COM was already started
            com_init()
            result.extend(m.name for m in soundcard.all_microphones(include_loopback=False))
        except Exception:
            pass
    t = threading.Thread(target=work, daemon=True)
    t.start()
    t.join(10)
    return list(result) or list_devices()[1]


# name: (drive, [(Hz, dB) points of the speaker/tone curve])
AMPS = {
    "Clean: Sparkle": (1.0, [(40, -24), (100, 0), (500, -3), (2000, 1), (4000, 4), (7000, -8), (12000, -30)]),
    "Clean: Warm jazz": (1.2, [(40, -18), (120, 3), (800, 0), (2500, -4), (5000, -16), (10000, -36)]),
    "Crunch: British": (4.0, [(50, -30), (120, -3), (500, 0), (1500, 4), (3000, 3), (6000, -14), (10000, -36)]),
    "Crunch: Blues": (3.0, [(50, -24), (120, 0), (600, 3), (2000, 1), (4500, -10), (9000, -34)]),
    "High gain: Modern": (10.0, [(50, -30), (110, 2), (600, -6), (2500, 3), (5000, -12), (9000, -40)]),
    "Clean: American combo": (1.4, [(50, -20), (110, 1), (500, -5), (2000, 0), (4000, 5), (6500, -4), (11000, -30)]),
    "Clean: American big stage": (0.8, [(40, -12), (90, 2), (600, -6), (2500, 2), (5000, 3), (8000, -10), (13000, -30)]),
    "Crunch: American tweed": (3.5, [(60, -20), (150, 2), (700, 2), (2500, 1), (4000, -6), (8000, -30)]),
    "Bass: Vintage warm": (2.5, [(30, -10), (80, 4), (300, 1), (1200, -5), (3000, -18), (8000, -40)]),
    "Bass: Modern punch": (1.2, [(30, -10), (70, 3), (400, -5), (1500, 2), (3500, 1), (9000, -24)]),
    "Keys: Warm piano": (0.5, [(30, -6), (150, 1), (1000, 0), (4000, -3), (10000, -10), (16000, -24)]),
    "Keys: Bright piano": (0.5, [(30, -8), (200, -2), (1000, 0), (4000, 3), (10000, 2), (16000, -10)]),
    "Keys: Electric piano": (1.5, [(40, -10), (200, 2), (1500, 0), (3000, 1), (6000, -10), (12000, -30)]),
    "Drums: Punchy": (0.5, [(30, -8), (80, 3), (400, -5), (2000, 0), (5000, 3), (10000, 1), (16000, -10)]),
    "Drums: Warm vintage": (1.2, [(30, -6), (90, 3), (500, 0), (2500, -2), (6000, -5), (12000, -18)]),
    "Drums: Bright open": (0.5, [(30, -10), (100, 0), (600, -3), (3000, 1), (8000, 4), (16000, -4)]),
    "Bass: Full": (1.8, [(30, -8), (80, 4), (400, -2), (1500, 0), (4000, -18), (8000, -40)]),
}


def amp_filter(numpy, name):
    hz, db = zip(*AMPS[name][1])
    freqs = numpy.fft.rfftfreq(1024, 1 / 48000)
    gain = 10 ** (numpy.interp(freqs, hz, db) / 20)
    impulse = numpy.roll(numpy.fft.irfft(gain), 127)[:255]
    return (impulse * numpy.hamming(255)).astype("float32")


class Channel:
    amp, amp_state = "", None
    sources = {}                # strip's device name -> the Windows device picked for it with "Use device…"

    @property
    def source(self):
        """The Windows device to open. self.name stays the same, so the strip keeps its settings."""
        return self.name if self.loopback else self.sources.get(self.name, self.name)


    def apply_amp(self, numpy, data):
        """Soft distortion followed by a speaker-style tone curve."""
        if self.amp not in AMPS:
            return data
        if not self.amp_state or self.amp_state[0] != self.amp:
            self.amp_state = [self.amp, amp_filter(numpy, self.amp), numpy.zeros((254, 2), dtype="float32")]
        _name, impulse, tail = self.amp_state
        drive = AMPS[self.amp][0]
        shaped = numpy.tanh(data * drive) * (0.2 / math.tanh(0.2 * drive))
        joined = numpy.concatenate((tail, shaped))
        self.amp_state[2] = joined[-254:]
        return numpy.column_stack([numpy.convolve(joined[:, i], impulse, "valid") for i in (0, 1)]).astype("float32")

    """Reads one sound device all the time. Microphones go through FFmpeg, desktop audio through soundcard."""
    def __init__(self, name, loopback, errors):
        self.name, self.loopback, self.errors = name, loopback, errors
        self.gain, self.levels, self.ready, self.proc = 1.0, [-60.0, -60.0], False, None
        # Buffer short Windows/WASAPI scheduling delays without unbounded latency.
        self.chunks = collections.deque(maxlen=32)
        self.alive = bool(name)
        self.count, self.pick, self.trim = 0, (0, 1), None   # inputs, streamed pair (None: all), volume per input
        self.input_levels = []
        self.muted, self.solo, self.pan = False, False, 0.0
        # Per-channel DSP controls. Defaults are neutral / bypassed so existing
        # projects sound exactly as before until the user enables processing.
        self.eq_bass_db = 0.0
        self.eq_mid_db = 0.0
        self.eq_treble_db = 0.0
        self.gate_threshold_db = -60.0  # -60 dB = gate disabled
        self.comp_threshold_db = 0.0   # 0 dB = compressor disabled
        self.comp_ratio = 1.0
        self.highpass, self.clipped = 0.0, False
        self.delay_ms, self.reverb = 0.0, 0.0
        self._held, self._combs = None, None
        self.effect, self._fx, self._fx_on = 0.0, {}, 0
        for attr, value in SOUND_DEFAULTS.items():
            setattr(self, attr, value)
        self._hp = [[0.0, 0.0], [0.0, 0.0]]
        self._lp_low = None
        self._lp_high = None
        self._gate_gain = 1.0
        self._comp_gain = 1.0
        self.thread = None
        self._stop_event = threading.Event()
        self.reconnect_attempts = 0
        self._recovering = False
        if self.alive:
            self.thread = threading.Thread(target=self.run, name=f"audio-capture-{'desktop' if loopback else 'mic'}", daemon=True)
            self.thread.start()

    rig = None                  # guitar pedalboard (guitar_rig.Rig)

    heard_at = None             # when the device last delivered sound
    feeds = ()                  # (input number, channel): one capture shared by one strip per input

    def take(self, numpy, data):
        self.heard_at = time.monotonic()
        if self._recovering:
            source = "Desktop audio" if self.loopback else "Microphone"
            self.errors.append(f"{source} reconnected ({self.name}).")
            self._recovering = False
            self.reconnect_attempts = 0
        if self.feeds:
            if not self.alive:
                return
            data = numpy.asarray(data, dtype="float32")
            data = data.reshape(len(data), -1)
            self.count = data.shape[1]      # the app gives any new input its own strip
            for index, child in self.feeds:
                # An input the device no longer has goes quiet. It must never carry a neighbour's sound.
                child.alive = index < data.shape[1]     # alive only once sound really arrives
                if child.alive:
                    child.take(numpy, data[:, index])
            return
        # Some Windows audio drivers return mono even when stereo was requested.
        # Normalize every source to two channels before the mixer combines it.
        data = numpy.asarray(data, dtype="float32")
        if data.ndim == 2 and data.shape[1] >= 2:
            self.count = data.shape[1]
            if self.trim:
                data = data * numpy.array((self.trim + [1.0] * self.count)[:self.count], dtype="float32")
            self.input_levels = [max(-60.0, 20 * math.log10(float(p) + 1e-9))
                                 for p in numpy.abs(data).max(axis=0)]
            if self.pick is None:
                data = data.sum(axis=1)             # every input mixed together
            else:
                data = data[:, [min(p, self.count - 1) for p in self.pick]]
        if data.ndim == 1:
            data = numpy.column_stack((data, data))
        elif data.ndim == 2 and data.shape[1] == 1:
            data = numpy.repeat(data, 2, axis=1)
        elif data.ndim == 2 and data.shape[1] > 2:
            data = data[:, :2]
        if data.ndim != 2 or data.shape[1] != 2:
            raise RuntimeError(f"Unsupported audio format from {self.name}: {data.shape}")
        if not self.loopback and len(data):
            # A one-sided mic (signal on only one input) is sent to both ears.
            left, right = numpy.abs(data).max(axis=0)
            if min(left, right) < 1e-4 and max(left, right) > 0.003:
                data = numpy.repeat(data[:, [0 if left > right else 1]], 2, axis=1)
        if self.rig and len(data):
            data = self.rig.process(numpy, data)
        data = self.apply_amp(numpy, data) * self.gain
        # Constant-power style balance control; zero is bit-for-bit neutral.
        pan = max(-1.0, min(1.0, float(self.pan)))
        if pan < 0.0:
            data[:, 1] *= 1.0 + pan
        elif pan > 0.0:
            data[:, 0] *= 1.0 - pan
        if len(data):
            data = self.process_audio(numpy, data)
            data = self.apply_effect(numpy, data)
            data = self.apply_reverb(numpy, data)
            data = self.apply_delay(numpy, data)
            peaks = numpy.abs(data).max(axis=0)
            if peaks.max() >= 0.99:
                self.clipped = True
            self.levels = [max(-60.0, 20 * math.log10(float(p) + 1e-9)) for p in peaks]
        self.chunks.append(data)

    # repeats: (milliseconds, how much feeds back, how loud)
    REPEATS = {"Echo": (300, 0.45, 0.5), "Big hall echo": (450, 0.6, 0.55),
               "Voice delay": (180, 0.0, 0.7), "Worship delay": (625, 0.4, 0.45), "Double voice": (30, 0.0, 0.8)}

    def apply_effect(self, numpy, data):
        index = int(self.effect)
        if index != self._fx_on:                            # start fresh after a change
            self._fx, self._fx_on = {}, index
        if not 0 < index < len(VOICE_EFFECTS):
            return data
        name = VOICE_EFFECTS[index]
        level = float(self.fx_level)
        if name in ADDED_EFFECTS:
            wet = self.render_effect(numpy, data, name) - data      # only the repeats
            return (data + self.shelves(numpy, wet) * 2 * (0.5 if level < 0 else level)).astype("float32")
        mix = 1.0 if level < 0 else level
        wet = self.shelves(numpy, self.render_effect(numpy, data, name))
        return (data * (1 - mix) + wet * mix).astype("float32")

    def shelves(self, numpy, x):
        """Low and High knobs of the effect, in dB."""
        if not (self.fx_low or self.fx_high):
            return x
        lows = self._fx.setdefault("eq", [[0.0, 0.0], [0.0, 0.0]])
        low = one_pole(numpy, x, math.exp(-2 * math.pi * 250 / 48000), lows[0])
        high = x - one_pole(numpy, x, math.exp(-2 * math.pi * 3000 / 48000), lows[1])
        return x + (10 ** (self.fx_low / 20) - 1) * low + (10 ** (self.fx_high / 20) - 1) * high

    def render_effect(self, numpy, data, name):
        fx, p1, p2 = self._fx, float(self.fx_p1), float(self.fx_p2)
        if name in self.REPEATS:
            ms, feedback, level = self.REPEATS[name]
            samples = max(1100, int(48 * ms * (0.5 + p1)))
            feedback = max(0.0, min(0.8, feedback + (p2 - 0.5) * 0.7))
            line = fx.get("line")
            if line is None or len(line) != samples:
                line = numpy.zeros((samples, 2), dtype="float32")
            out = data.copy()
            for start in range(0, len(data), 1024):         # shorter than every repeat time
                x = data[start:start + 1024]
                n = len(x)
                old = line[:n].copy()
                line = numpy.concatenate((line[n:], x + feedback * old))
                out[start:start + n] += level * old
            fx["line"] = line
            return out
        if name == "Robot":
            t = fx.get("t", 0) + numpy.arange(len(data))
            fx["t"] = (int(t[-1]) + 1) % 48000
            return (data * numpy.sin(2 * numpy.pi * 60 * 8 ** (p1 - 0.5) * t / 48000)[:, None]).astype("float32")
        if name in ("Telephone", "Megaphone"):
            states = fx.setdefault("states", [[0.0, 0.0] for _ in range(4)])
            for state in states[:2]:                        # cut below 300 Hz
                data = data - one_pole(numpy, data, math.exp(-2 * math.pi * 300 * 4 ** (p1 - 0.5) / 48000), state)
            for state in states[2:]:                        # cut above 3000 Hz
                data = one_pole(numpy, data, math.exp(-2 * math.pi * 3000 / 48000), state)
            if name == "Megaphone":
                data = numpy.tanh(data * 6.0 * 8 ** (p1 - 0.5)) * 0.5
            return data.astype("float32")
        if name == "Warm and bright":                       # soft saturation, fuller lows, airy highs
            lows = fx.setdefault("warm", [[0.0, 0.0], [0.0, 0.0]])
            low = one_pole(numpy, data, math.exp(-2 * math.pi * 250 / 48000), lows[0])
            air = data - one_pole(numpy, data, math.exp(-2 * math.pi * 5000 / 48000), lows[1])
            body = data + low * p1 * 0.8 + air * p2 * 1.6
            return (numpy.tanh(body * 1.5) / 1.5).astype("float32")
        if name == "Chorus":                                # a second voice that drifts slightly in time
            n, keep = len(data), 2400
            history = fx.get("chorus")
            if history is None:
                history = numpy.zeros((keep, 2), dtype="float32")
            joined = numpy.concatenate((history, data))
            fx["chorus"] = joined[-keep:]
            step = 2 * math.pi * 0.8 * 4 ** (p1 - 0.5) / 48000
            phase = fx.get("lfo", 0.0) + numpy.arange(n) * step
            fx["lfo"] = float((phase[-1] + step) % (2 * math.pi))
            at = keep + numpy.arange(n) - (960 + 576 * p2 * numpy.sin(phase))
            left = at.astype(int)
            frac = (at - left)[:, None]
            copy = joined[left] * (1 - frac) + joined[left + 1] * frac
            return (data + 0.7 * copy).astype("float32")
        if name in ("Ambient swell", "Shimmer"):            # long wash; Shimmer adds an octave above
            source = data
            if name == "Shimmer":
                source = data * (1 - p2 * 0.7) + self.pitch(numpy, data, 2.0) * p2 * 0.7
            lines = fx.get("wash")
            if lines is None:
                lines = [numpy.zeros((k, 2), dtype="float32") for k in (2399, 2909, 3449, 4093)]
            feedback = 0.72 + 0.22 * p1                     # Decay knob
            wet = numpy.zeros_like(data)
            for start in range(0, len(data), 1024):
                x = source[start:start + 1024]
                n = len(x)
                for i, line in enumerate(lines):
                    out = line[:n].copy()
                    lines[i] = numpy.concatenate((line[n:], x + feedback * out)).astype("float32")
                    wet[start:start + n] += out * 0.2
            fx["wash"] = lines
            return data + wet
        ratio = (0.75 if name == "Deep voice" else 1.5) * 2 ** (p1 - 0.5)
        return self.pitch(numpy, data, ratio)

    def pitch(self, numpy, data, ratio):
        """Two read points sweep through recent sound and fade into each other."""
        fx, size, n = self._fx, 2048, len(data)
        history = fx.get("history")
        if history is None:
            history = numpy.zeros((size + 2, 2), dtype="float32")
        joined = numpy.concatenate((history, data))
        fx["history"] = joined[-len(history):]
        phase = fx.get("phase", 0.0) + numpy.arange(n) * (1.0 - ratio) / size
        fx["phase"] = float((phase[-1] + (1.0 - ratio) / size) % 1.0)
        out = numpy.zeros((n, 2))
        for offset in (0.0, 0.5):
            p = (phase + offset) % 1.0
            at = len(history) + numpy.arange(n) - p * size - 1
            left = at.astype(int)
            frac = (at - left)[:, None]
            out += (joined[left] * (1 - frac) + joined[left + 1] * frac) * (numpy.sin(numpy.pi * p) ** 2)[:, None]
        return out.astype("float32")

    def apply_reverb(self, numpy, data):
        """Small room reverb: four feedback echoes of different lengths, worked in blocks."""
        if not self.reverb:
            self._combs = None
            return data
        room = max(0, min(2, int(self.rv_type)))
        if self._combs is None or self._room != room:
            self._room, self._tone = room, [0.0, 0.0]
            self._combs = [numpy.zeros((n, 2), dtype="float32") for n in REVERB_SIZES[room]]
        feedback = 0.6 + 0.3 * float(self.rv_time)
        wet = numpy.zeros_like(data)
        for start in range(0, len(data), 1024):                 # never longer than the shortest echo
            x = data[start:start + 1024]
            n = len(x)
            for i, line in enumerate(self._combs):
                out = line[:n].copy()
                self._combs[i] = numpy.concatenate((line[n:], x + feedback * out))
                wet[start:start + n] += out * 0.25
        cutoff = 800 * 25 ** float(self.rv_tone)                # Tone: dark to bright
        wet = one_pole(numpy, wet, math.exp(-2 * math.pi * cutoff / 48000), self._tone)
        return (data + wet * float(self.reverb)).astype("float32")

    def apply_delay(self, numpy, data):
        """Holds this input back by delay_ms so it lines up with the others."""
        samples = int(48 * max(0.0, min(500.0, float(self.delay_ms))))
        if not samples:
            self._held = None
            return data
        if self._held is None:
            self._held = numpy.zeros((samples, 2), dtype="float32")
        elif len(self._held) != samples:                        # setting changed while running
            pad = numpy.zeros((max(0, samples - len(self._held)), 2), dtype="float32")
            self._held = numpy.concatenate((pad, self._held))[-samples:]
        joined = numpy.concatenate((self._held, data))
        self._held = joined[len(data):]
        return joined[:len(data)].astype("float32")

    def process_audio(self, numpy, data):
        """Lightweight 48 kHz stereo gate, 3-band EQ and compressor.

        Processing runs on the capture thread before samples enter the mixer,
        so the master bus, stream encoder and recording all receive the same
        processed signal. Neutral defaults add no intentional coloration.
        """
        frames = len(data)
        if not frames:
            return data
        duration = frames / 48000.0

        # Three-band EQ using two stateful one-pole low-pass filters. The
        # recursive filter work is limited to the small audio capture block.
        bass_db = float(self.eq_bass_db)
        mid_db = float(self.eq_mid_db)
        treble_db = float(self.eq_treble_db)
        if bass_db or mid_db or treble_db:
            if self._lp_low is None:
                self._lp_low = numpy.zeros(2)
                self._lp_high = numpy.zeros(2)
            low = one_pole(numpy, data, math.exp(-2.0 * math.pi * 180.0 / 48000.0), self._lp_low)
            upper = one_pole(numpy, data, math.exp(-2.0 * math.pi * 3200.0 / 48000.0), self._lp_high)
            mid = upper - low
            high = data - upper
            gb, gm, gh = (10.0 ** (v / 20.0) for v in (bass_db, mid_db, treble_db))
            data = low * gb + mid * gm + high * gh

        # Low cut (high-pass near 90 Hz, 12 dB per octave) for rumble and handling noise.
        if self.highpass:
            a = math.exp(-2.0 * math.pi * 90.0 / 48000.0)
            for state in self._hp:
                data = data - one_pole(numpy, data, a, state)

        # Noise gate: block RMS with smoothed attenuation to avoid abrupt cuts.
        gate_db = float(self.gate_threshold_db)
        if gate_db > -60.0:
            rms = float(numpy.sqrt(numpy.mean(data * data) + 1e-12))
            level_db = 20.0 * math.log10(rms + 1e-9)
            target = 1.0 if level_db >= gate_db else 0.08
            coeff = 1.0 - math.exp(-duration / (0.035 if target < self._gate_gain else 0.16))
            self._gate_gain += (target - self._gate_gain) * coeff
            data = data * self._gate_gain
        else:
            self._gate_gain = 1.0

        # Compressor: linked stereo detector and smoothed gain reduction.
        threshold = float(self.comp_threshold_db)
        ratio = max(1.0, float(self.comp_ratio))
        if threshold < 0.0 and ratio > 1.0:
            peak = float(numpy.sqrt(numpy.mean(data * data) + 1e-12))
            level_db = 20.0 * math.log10(peak + 1e-9)
            over = max(0.0, level_db - threshold)
            reduction_db = over * (1.0 - 1.0 / ratio)
            target = 10.0 ** (-reduction_db / 20.0)
            coeff = 1.0 - math.exp(-duration / (0.025 if target < self._comp_gain else 0.18))
            self._comp_gain += (target - self._comp_gain) * coeff
            data = data * self._comp_gain
        else:
            self._comp_gain = 1.0
        return numpy.asarray(data, dtype=numpy.float32)

    @staticmethod
    def retry_delay(attempt):
        """Bounded reconnect backoff: 1, 2, 4, 8, then 10 seconds."""
        return min(10.0, 2.0 ** max(0, int(attempt)))

    def run(self):
        """Keep a selected audio source alive across transient device/driver failures.

        The selected device name is retained; recovery never silently switches to a
        different microphone or speaker. Closing the channel cancels the retry loop.
        """
        while self.alive:
            try:
                self._capture_once()
                if not self.alive:
                    break
                # A capture backend returned unexpectedly while the channel is active.
                raise RuntimeError("Audio capture ended unexpectedly")
            except Exception as e:
                if not self.alive:
                    break
                self.reconnect_attempts += 1
                self._recovering = True
                source = "Desktop audio" if self.loopback else "Microphone"
                self.errors.append(
                    f"{source} disconnected ({self.name}); retry {self.reconnect_attempts}: {e}"
                )
                self.ready = False
                self.levels = [-60.0, -60.0]
                self.chunks.clear()
                delay = self.retry_delay(self.reconnect_attempts - 1)
                # Event.wait makes shutdown responsive during the backoff period.
                if self._stop_event.wait(delay):
                    break
            finally:
                self._cleanup_process()

    def _capture_once(self):
        import numpy
        if self.loopback:
            import soundcard                      # first: it fails if COM was already started
            com_init()
            device = soundcard.get_microphone(self.name, include_loopback=True)
            with device.recorder(samplerate=48000, channels=2) as rec:
                while self.alive:
                    self.take(numpy, rec.record(numframes=CHUNK))
            return
        if self.source.startswith(asio_capture.PREFIX):
            asio_capture.capture(self.source, lambda: self.alive, lambda data: self.take(numpy, data))
            return
        # Prefer WASAPI via SoundCard for microphones. Unlike DirectShow, this
        # captures from Windows' shared audio engine and avoids many USB/headset
        # driver timestamp and buffer glitches. Capture small, steady 48 kHz blocks
        # matching the mixer clock; keep DirectShow as a compatibility fallback.
        import soundcard
        com_init()
        devices = soundcard.all_microphones(include_loopback=False)
        wanted = self.source.casefold().strip()
        device = next((d for d in devices if d.name.casefold().strip() == wanted), None)
        if device is None:
            # Device names can differ slightly between DirectShow and WASAPI.
            # Use a unique normalized-name match only; never silently choose another mic.
            normalize = lambda value: re.sub(r"[^a-z0-9]", "", port_free(value).casefold())
            matches = [d for d in devices if normalize(d.name) == normalize(self.source)]
            if len(matches) == 1:
                device = matches[0]
        if device is not None:
            try:
                with device.recorder(samplerate=48000, channels=max(2, device.channels)) as rec:
                    while self.alive:
                        data = rec.record(numframes=CHUNK)
                        if data is None or len(data) == 0:
                            continue
                        self.take(numpy, data)
                return
            except Exception as wasapi_error:
                if not self.alive:
                    return
                self.errors.append(f"WASAPI microphone fallback ({self.name}): {wasapi_error}")
        # DirectShow fallback for devices not exposed by WASAPI/SoundCard.
        self.proc = subprocess.Popen(
            [ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-thread_queue_size", "512",
             "-f", "dshow", "-rtbufsize", "128M", "-audio_buffer_size", "50",
             "-i", "audio=" + self.source, "-vn", "-ac", "2", "-ar", "48000",
             "-f", "f32le", "pipe:1"],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=NO_WINDOW)
        while self.alive:
            raw = self.proc.stdout.read(CHUNK * 8)
            if len(raw) < CHUNK * 8:
                break
            self.take(numpy, numpy.frombuffer(raw, "<f4").reshape(-1, 2))
        if self.alive:
            code = self.proc.poll()
            reason = ""
            if code is not None and self.proc.stderr:
                reason = self.proc.stderr.read().decode("utf-8", "replace").strip()
            raise RuntimeError(f"DirectShow capture ended (exit={code}): {reason[-200:]}")

    def _cleanup_process(self):
        proc, self.proc = self.proc, None
        if not proc:
            return
        try:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=2)
        except Exception:
            pass
        for stream in (proc.stdout, proc.stderr):
            try:
                if stream:
                    stream.close()
            except Exception:
                pass

    def close(self):
        self.alive = False
        self._stop_event.set()
        self._cleanup_process()
        thread = self.thread
        if thread and thread.is_alive() and threading.current_thread() is not thread:
            thread.join(timeout=1.5)


def one_pole(numpy, x, a, state):
    """y[n] = a*y[n-1] + (1-a)*x[n] for a stereo block, without a per-sample loop. Updates state."""
    n = len(x)
    powers = a ** numpy.arange(n + 1)
    kernel = (1.0 - a) * powers[:n]
    y = numpy.column_stack([numpy.convolve(x[:, i], kernel)[:n] + powers[1:] * state[i] for i in (0, 1)])
    state[0], state[1] = y[-1]
    return y


VOICE_EFFECTS = ("Effect: off", "Echo", "Big hall echo", "Voice delay", "Double voice",
                 "Deep voice", "Chipmunk", "Robot", "Telephone", "Megaphone",
                 "Worship delay", "Ambient swell", "Shimmer", "Chorus", "Warm and bright")
# these are added on top of the voice; the others replace it
ADDED_EFFECTS = ("Echo", "Big hall echo", "Voice delay", "Double voice", "Worship delay",
                 "Ambient swell", "Shimmer", "Chorus")


REVERB_TYPES = ("Room", "Hall", "Plate")
REVERB_SIZES = ((1063, 1151, 1277, 1361), (1423, 1559, 1693, 1867), (1031, 1093, 1171, 1249))
SOUND_DEFAULTS = {"rv_type": 1.0, "rv_tone": 0.8, "rv_time": 0.5,
                  "fx_level": -1.0, "fx_p1": 0.5, "fx_p2": 0.5, "fx_low": 0.0, "fx_high": 0.0}


class Headphones(threading.Thread):
    """Plays the listening mix on its own output. It never feeds the stream or the recording."""
    def __init__(self, name, errors):
        super().__init__(daemon=True)
        self.name_, self.errors, self.alive = name, errors, True
        self.blocks = collections.deque(maxlen=10)         # room to absorb uneven timing
        self.start()

    def run(self):
        try:
            import soundcard
            com_init()
        except Exception as e:
            self.errors.append(f"Headphone output failed: {e}")
            return
        reported = False
        while self.alive:                                   # reopen after an unplug or driver error
            try:
                device = next(d for d in soundcard.all_speakers() if d.name == self.name_)
                with device.player(samplerate=48000, channels=2, blocksize=CHUNK * 4) as player:
                    filling, last = True, time.monotonic()
                    while self.alive:
                        if filling and len(self.blocks) < 4:
                            time.sleep(0.005)
                        elif self.blocks:
                            filling, last = False, time.monotonic()
                            player.play(self.blocks.popleft())
                        else:
                            filling = time.monotonic() - last > 0.1
                            time.sleep(0.005)
            except Exception as e:
                if not reported:
                    self.errors.append(f"Headphone output failed ({self.name_}): {e}")
                    reported = True
                time.sleep(1)


class Mixer:
    phones, mute_all = None, False
    bus = None                  # shared reverb and loudness meter (mixer_view.Bus)

    """Adds the channels together at a steady pace and sends the result to FFmpeg."""
    def __init__(self):
        self.channels, self.sink, self.alive = {}, None, True
        self.channel_lock = threading.RLock()
        self.levels, self.heard, self.limit = [-60.0, -60.0], 0.0, 1.0   # the final mix
        self.volume = 1.0                                                  # master fader
        self.delay, self.backlog = 0, collections.deque()                  # delay is in 20 ms blocks
        threading.Thread(target=self.run, daemon=True).start()

    def channel_snapshot(self):
        with self.channel_lock:
            return list(self.channels.items())

    def set_channel(self, key, channel):
        with self.channel_lock:
            self.channels[key] = channel

    def remove_channel(self, key):
        with self.channel_lock:
            channel = self.channels.pop(key, None)
        if channel:
            channel.close()
        return channel

    def run(self):
        import numpy
        period = CHUNK / 48000
        due = time.monotonic()
        while self.alive:
            due += period
            time.sleep(max(0, due - time.monotonic()))
            # Do not emit catch-up bursts after Windows briefly deschedules this
            # thread; those bursts can sound like crackles in a live encoder.
            now = time.monotonic()
            if now - due > period:
                due = now
            total = numpy.zeros((CHUNK, 2), dtype="float32")
            channels = self.channel_snapshot()
            send = numpy.zeros((CHUNK, 2), dtype="float32")
            cue, any_solo = numpy.zeros((CHUNK, 2), dtype="float32"), False
            for _key, ch in channels:
                inactive = getattr(ch, "muted", False)
                solo = getattr(ch, "solo", False)
                any_solo = any_solo or solo
                # Pre-buffer four blocks to absorb small capture-thread delays.
                if not ch.ready:
                    if len(ch.chunks) >= 4:
                        ch.ready = True
                    else:
                        continue
                if ch.chunks:
                    # Keep a safety buffer; trim only after a longer capture stall.
                    if len(ch.chunks) > 8:
                        while len(ch.chunks) > 6:
                            ch.chunks.popleft()
                    part = ch.chunks.popleft()  # drain even while muted; never replay stale audio
                    if not inactive:
                        if len(part) < CHUNK:
                            padded = numpy.zeros((CHUNK, 2), dtype="float32")
                            padded[:len(part)] = part
                            part = padded
                        elif len(part) > CHUNK:
                            part = part[:CHUNK]
                        total += part
                        send += part * getattr(ch, "send", 0.0)
                        if solo:                    # headphones only, the live mix is unchanged
                            cue += part
            # Limiter: turn down at once when the sum is too loud, then recover slowly.
            if self.bus:
                total += self.bus.reverb(numpy, send)
            self.auto_level(numpy, total)
            total *= self.volume
            peak = float(numpy.abs(total).max())
            self.limit = min(0.97 / peak if peak > 0.97 else 1.0, self.limit + 0.01)
            total *= self.limit
            self.levels = [max(-60.0, 20 * math.log10(float(p) + 1e-9)) for p in numpy.abs(total).max(axis=0)]
            if max(self.levels) > -50:
                self.heard = time.monotonic()
            self.backlog.append(total)
            while len(self.backlog) > self.delay + 1:
                self.backlog.popleft()
            total = self.backlog[0] if len(self.backlog) > self.delay else numpy.zeros_like(total)
            if self.mute_all:
                total = numpy.zeros_like(total)
                self.levels = [-60.0, -60.0]
            if self.bus:
                self.bus.measure(numpy, total)
            phones = self.phones
            if phones:
                program = self.backlog[-1]          # the mix before the stream delay
                phones.blocks.append(numpy.clip(cue if any_solo else program, -1, 1))
            sink = self.sink
            if sink:
                try:
                    sink.sendall((numpy.clip(total, -1, 1) * 32767).astype("<i2").tobytes())
                except OSError:
                    self.sink = None

    auto, auto_gain = False, 1.0

    def auto_level(self, numpy, total):
        """Slowly bring the mix toward -18 dB average, within -6 to +12 dB."""
        if not self.auto:
            self.auto_gain = 1.0
            return
        rms = float(numpy.sqrt(numpy.mean(total ** 2)))
        if rms > 0.0056:                        # below -45 dB: hold, so room noise is not raised
            wanted = max(0.5, min(4.0, 0.126 / rms))
            speed = 0.08 if wanted < self.auto_gain else 0.005      # down fast, up gently
            self.auto_gain += (wanted - self.auto_gain) * speed
        total *= self.auto_gain

    def accept(self, server):
        try:
            self.sink = server.accept()[0]
        except OSError:
            pass
        finally:
            server.close()


def system_specs():
    """Processor name, processor threads and memory (GB) of this computer."""
    name, memory = "Unknown processor", 0
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as key:
            name = winreg.QueryValueEx(key, "ProcessorNameString")[0].strip()
    except (ImportError, OSError):
        pass
    try:
        import ctypes

        class Status(ctypes.Structure):
            _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [
                (field, ctypes.c_ulonglong) for field in
                ("total", "free", "page_total", "page_free", "virtual_total", "virtual_free", "extended")]

        status = Status(length=ctypes.sizeof(Status))
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            memory = round(status.total / 1024 ** 3)
    except (AttributeError, OSError):
        pass
    return name, os.cpu_count() or 2, memory


# best first: size, video bitrate, encoder speed
LEVELS = (("1080p", "5500", "veryfast"), ("1080p", "5500", "ultrafast"), ("720p", "3500", "veryfast"),
          ("720p", "3500", "ultrafast"), ("480p", "2000", "ultrafast"))


def encode_speed(size, bitrate, preset):
    """How many times faster than real time this computer encodes 3 seconds of test video."""
    width, height = SIZES[size]
    command = [ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i",
               f"testsrc2=size={width}x{height}:rate=30", "-t", "3", "-c:v", "libx264", "-preset", preset,
               "-tune", "zerolatency", "-pix_fmt", "yuv420p", "-b:v", bitrate + "k", "-f", "null", "-"]
    began = time.monotonic()
    subprocess.run(command, check=True, capture_output=True, creationflags=NO_WINDOW, timeout=60)
    return 3 / max(0.01, time.monotonic() - began)


def recommend(camera_height, hardware=False):
    """Pick the best level that fits the specifications and passes a short speed test."""
    name, threads, memory = system_specs()
    specs = f"{name}\n{threads} threads" + (f", {memory} GB RAM" if memory else "")
    if hardware and threads >= 12 and not 0 < memory < 8:
        # a strong processor plus the graphics card's encoder: full HD, whatever the camera size,
        # because the displays shown in the video are full HD
        return dict(profile="Custom", size="1080p", vbitrate="5500", preset="ultrafast", fps="30",
                    stream_fps="30", abitrate="128", rate="48000", channels="Stereo"), specs
    limit = 1080
    if threads <= 4 or 0 < memory < 8:
        limit = 720
    if threads <= 2 or 0 < memory < 4:
        limit = 480
    if camera_height:                              # enlarging the camera picture adds no detail
        limit = min(limit, max(480, camera_height))
    for size, bitrate, preset in LEVELS:
        # needs spare power for the preview, the other displays and the rest of the app
        if SIZES[size][1] <= limit and encode_speed(size, bitrate, preset) >= 2.5:
            break
    values = dict(profile="Custom", size=size, vbitrate=bitrate, preset=preset, fps="30", stream_fps="30",
                  abitrate="128", rate="48000", channels="Stereo")
    return values, specs


def recording_format(cfg):
    """Return a known FFmpeg muxer and extension for the selected recording format."""
    formats = {"MP4": ("mp4", ".mp4"), "MKV": ("matroska", ".mkv"), "MOV": ("mov", ".mov")}
    name = str(cfg.get("recording_format", "MP4")).strip().upper()
    if name not in formats:
        name = "MP4"                         # recover safely from old/edited settings files
    muxer, extension = formats[name]
    return name, muxer, extension


def build_command(source, cfg, record=None, url=None, port=None, vport=None):
    """One FFmpeg process does everything, because a camera can only be opened once."""
    aspect = cfg.get("aspect") if cfg.get("aspect") in ASPECTS else "16:9"
    width, height = output_size(cfg["size"], aspect)
    pw, ph = ASPECTS[aspect]
    # 16:9 shows the whole camera picture; the other shapes crop it to fill the frame
    if aspect == "16:9":
        shape = (f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
                 f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2")
    else:
        shape = f"scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height}"
    encode = bool(record or url)
    if encode:
        graph = (f"[0:v]{shape},setsar=1,{CLOCK},fps={cfg['fps']},format=yuv420p,split[cam][p];"
                 f"[2:v]{CLOCK}[scr];"
                 f"[cam][scr]overlay=eof_action=pass,setpts=PTS-STARTPTS,fps={cfg.get('stream_fps', '30')},"
                 f"format=yuv420p[enc];"
                 f"[p]setpts=PTS-STARTPTS,scale={pw}:{ph}[pv]")
    else:
        # nothing to wait for: every camera frame is shown as soon as it arrives
        if aspect == "16:9":
            shape = f"scale={pw}:{ph}:force_original_aspect_ratio=decrease,pad={pw}:{ph}:(ow-iw)/2:(oh-ih)/2"
        else:
            shape = f"scale={pw}:{ph}:force_original_aspect_ratio=increase,crop={pw}:{ph}"
        graph = f"[0:v]{shape},setsar=1[pv]"
    inputs = list(source)
    if encode:
        inputs += ["-thread_queue_size", "1024", "-f", "s16le",
                   "-ar", "48000", "-ac", "2", "-i", f"tcp://127.0.0.1:{port}"]
        inputs += ["-thread_queue_size", "1", "-probesize", "32", "-analyzeduration", "0", "-f", "rawvideo",
                   "-pix_fmt", "rgba", "-video_size", f"{width}x{height}",
                   "-framerate", "30", "-i", f"tcp://127.0.0.1:{vport}"]
    cmd = [ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-nostats", "-y", *inputs, "-filter_complex", graph]
    if encode:
        rate = int(cfg["vbitrate"])
        stream_fps = int(cfg.get("stream_fps", "30"))
        cmd += ["-map", "[enc]", "-map", "1:a", "-c:v", "libx264", "-preset", cfg["preset"],
                # Zero-latency encoding prevents B-frame/lookahead buffering from
                # making the live picture trail the local preview.
                "-tune", "zerolatency", "-bf", "0", "-refs", "1",
                "-pix_fmt", "yuv420p", "-b:v", f"{rate}k", "-minrate", f"{rate}k",
                "-maxrate", f"{rate}k", "-bufsize", f"{rate}k", "-r", str(stream_fps),
                "-g", str(stream_fps * 2), "-keyint_min", str(stream_fps * 2), "-sc_threshold", "0",
                "-c:a", "aac", "-b:a", f"{cfg['abitrate']}k", "-ar", cfg["rate"],
                "-ac", "1" if cfg["channels"] == "Mono" else "2", "-flags", "+global_header"]
        if record and url:
            # The tee muxer is needed only when saving and streaming at the same time.
            # Keep each destination's container explicit so MP4/MKV/MOV are not
            # accidentally written using the stream's FLV container.
            _, muxer, _ = recording_format(cfg)
            record_path = re.sub(r"([\[\]|'])", r"\\\1", Path(record).as_posix())
            live_url = re.sub(r"([\[\]|'])", r"\\\1", url)
            cmd += ["-flush_packets", "1", "-muxdelay", "0", "-muxpreload", "0",
                    "-f", "tee", f"[f={muxer}]{record_path}|[f=flv]{live_url}"]
        elif record:
            # For a normal recording, write directly to the selected container.
            # This avoids unnecessary tee-muxer parsing and makes MP4 seekable
            # immediately after FFmpeg finalizes the file.
            _, muxer, _ = recording_format(cfg)
            if muxer in ("mp4", "mov"):
                # Explicit ISO-BMFF H.264 tag improves compatibility with Windows players.
                cmd += ["-tag:v", "avc1", "-movflags", "+faststart"]
            # Matroska keeps the same broadly supported H.264/AAC streams.
            cmd += ["-f", muxer, str(record)]
        elif url:
            # Flush FLV/RTMP packets promptly instead of accumulating muxer delay.
            cmd += ["-flush_packets", "1", "-muxdelay", "0", "-muxpreload", "0",
                    "-f", "flv", url]
    return cmd + ["-map", "[pv]", "-fps_mode", "passthrough", "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1"]


class CameraWindow:
    def __init__(self, app, c, settings_file):
        self.app, self.btn, self.c, self.file = app, app.btn, c, Path(settings_file)
        self.modes = {"Auto": []}
        try:
            saved = json.loads(self.file.read_text(encoding="utf-8"))
        except Exception:
            saved = {}
        if "soundver" not in saved:                  # older settings had desktop audio forced off
            saved.pop("speaker", None)
        self.proc = self.frame = self.screen = None
        self.starting = False
        self.caption, self.songs, self.lines, self.line = "", {}, [], -1
        self.source = (None, False)                 # (display sent to Facebook, small in the corner)
        self.mode, self.key, self.since = "", "", 0
        self.errors = collections.deque(maxlen=6)
        self.dragging = None                         # the resize bar being dragged, if any
        w = self.win = tk.Toplevel(app.root)
        w.title("Camera & Live")
        w.configure(bg=c["BG"])
        w.geometry("1400x820")
        # Keep enough room for the four control panels so they do not collapse
        # into narrow columns when the user resizes the window.
        w.minsize(1100, 650)
        try:
            w.state("zoomed")                      # fill the screen
        except tk.TclError:
            w.attributes("-zoomed", True)
        w.bind("<F11>", lambda e: w.attributes("-fullscreen", not w.attributes("-fullscreen")))
        w.protocol("WM_DELETE_WINDOW", self.close)
        self.v = {k: (tk.BooleanVar if k == "keep" else tk.StringVar)(w, value=saved.get(k, d))
                  for k, d in DEFAULTS.items()}
        try:                                        # where the small display sits, 0 to 1
            self.pip_at = (float(self.v["pipx"].get()), float(self.v["pipy"].get()))
        except ValueError:
            self.pip_at = (1.0, 1.0)
        try:
            self.pip_share = float(self.v["pipw"].get())
        except ValueError:
            self.pip_share = None                    # not resized yet: the usual size
        self.pip = self.grab = self.photo = self.shot = self.picture = None
        self.redrawing, self.watching = False, True
        self.frames, self.counted = 0, time.monotonic()
        self.ticked, self.stall, self.grab_cost = time.monotonic(), 0.0, 0.0
        threading.Thread(target=self.capture_display, daemon=True).start()
        self.meters_due = 0
        self.cam, self.mic, self.stream_key = self.v["cam"], self.v["mic"], tk.StringVar(w)
        self.server = tk.StringVar(w, value=FB_SERVER)

        bar = tk.Frame(w, bg=c["CARD"], padx=10, pady=4)     # timers and internet speed
        bar.pack(side="bottom", fill="x")
        def indicator(text):
            label = tk.Label(bar, text=text, bg=c["CARD"], fg=c["MUTED"], font=("Segoe UI", 11), padx=12)
            label.pack(side="right")
            return label
        self.fps_label = indicator("Camera -- fps")
        self.net_label = indicator("↑ -- Mbps   ↓ -- Mbps")
        self.rec_label = indicator("● REC 00:00:00")
        self.live_label = indicator("◉ LIVE 00:00:00")
        self.seen, self.retries, self.note = set(), 0, ""
        self.preview_retry_attempt, self.preview_retry_job = 0, None
        self.closing = False
        self.recording = self.living = False
        self.speed = None
        self.watching = True
        threading.Thread(target=self.watch_network, daemon=True).start()

        self.status = tk.Label(w, bg=c["BG"], fg=c["FG"], anchor="w", justify="left", wraplength=1000)
        self.status.pack(side="bottom", fill="x", padx=10, pady=4)
        def paned(parent, orient):
            return tk.PanedWindow(parent, orient=orient, bg=c["BG"], bd=0, sashwidth=8, sashrelief="flat",
                                  sashcursor="sb_v_double_arrow" if orient == "vertical" else "sb_h_double_arrow")
        rows = paned(w, "vertical")                # drag the bars to resize the panels
        rows.pack(fill="both", expand=True, padx=6, pady=6)
        stage = tk.Frame(rows, bg="black")
        docks = paned(rows, "horizontal")
        self.smooth_sashes(rows)
        self.smooth_sashes(docks)
        rows.add(stage, minsize=160, stretch="always")
        rows.add(docks, minsize=230, height=370, stretch="never")
        stage.pack_propagate(False)
        self.view = tk.Label(stage, bg="black", fg="white", text="Opening the camera…")
        self.view.pack(expand=True, fill="both")
        self.view.bind("<Motion>", self.pip_hover)
        self.view.bind("<Button-1>", self.pip_press)
        self.view.bind("<B1-Motion>", self.pip_move)
        self.view.bind("<ButtonRelease-1>", self.pip_release)
        for wheel in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            self.view.bind(wheel, self.pip_wheel)

        def dock(title, width, expand=False):
            f = tk.Frame(docks, bg=c["CARD"])
            # Let every dock share available width. Fixed-width panes caused
            # the mixer, lyrics and controls to get clipped during resizing.
            minimum = 170 if title == "Controls" else 190
            docks.add(f, width=width, minsize=minimum, stretch="always")
            tk.Label(f, text=title, bg=c["PANEL"], fg=c["FG"], anchor="w", padx=8, pady=4).pack(fill="x")
            body = tk.Frame(f, bg=c["CARD"], padx=8, pady=6)
            body.pack(fill="both", expand=True)
            return body

        mixer = dock("Audio Mixer", 300)
        mixer.rowconfigure(0, weight=1)
        self.mixer, self.strips = Mixer(), {}
        for col, (kind, title) in enumerate((("spk", "Desktop Audio"), ("mic", "Mic/Aux"))):
            self.add_strip(mixer, col, kind, title)

        src = dock("Sources", 500, expand=True)
        src.columnconfigure(1, weight=1)
        entry = dict(bg=c["INPUT"], fg=c["FG"], insertbackground=c["FG"], relief="flat")
        self.boxes = {}
        def dismiss_combo_popup(event=None):
            # ttk.Combobox uses a separate native popdown window. Escape closes it
            # reliably when this Camera & Live window loses focus or is hidden.
            for combo in self.boxes.values():
                try:
                    combo.event_generate("<Escape>")
                except tk.TclError:
                    pass
        for row, (text, key) in enumerate((("Camera", "cam"), ("Microphone", "mic"),
                                           ("Desktop audio", "speaker"), ("Live display", "source"),
                                           ("Display layout", "layout"), ("Show live on", "out"))):
            box = ttk.Combobox(src, textvariable=self.v[key], state="readonly")
            box.bind("<<ComboboxSelected>>", lambda e, k=key: self.changed(k))
            self.boxes[key] = box
            self.row(src, row, text, box)
        # Only close native dropdown popups when the Camera & Live window is
        # actually unmapped. Do not close on FocusOut: ttk's own popdown can
        # trigger FocusOut while opening, which causes the open/close flicker.
        self.win.bind("<Unmap>", dismiss_combo_popup, add="+")
        self.boxes["source"].configure(postcommand=self.list_displays)
        self.boxes["layout"].configure(values=[FULL, CORNER])
        self.row(src, 6, "Server URL", tk.Entry(src, textvariable=self.server, **entry))
        self.row(src, 7, "Stream key", tk.Entry(src, textvariable=self.stream_key, show="•", **entry))

        self.build_lyrics(dock("Lyrics", 330))

        ctl = dock("Controls", 280)
        ctl.columnconfigure((0, 1), weight=1, uniform="ctl")
        for row, col, span, text, cmd, primary in (
                (0, 0, 2, "Go live on Facebook", lambda: self.start("live"), True),
                (1, 0, 1, "● Record", lambda: self.start("record"), False),
                (1, 1, 1, "■ Stop", self.stop_to_preview, False),
                (2, 0, 1, "Settings", self.settings, False),
                (2, 1, 1, "Recordings", self.show_recordings, False),
                (3, 0, 2, "Refresh devices", self.reload, False)):
            button = self.btn(ctl, text, cmd, primary=primary, small=True)
            button.grid(row=row, column=col, columnspan=span, sticky="ew", padx=2, pady=3)
            if row == 1:
                setattr(self, "record_button" if col == 0 else "stop_button", button)
        tk.Checkbutton(ctl, text="Record while live", variable=self.v["keep"], bg=c["CARD"], fg=c["FG"],
                       selectcolor=c["INPUT"], activebackground=c["CARD"], activeforeground=c["FG"]
                       ).grid(row=4, column=0, columnspan=2, sticky="w")
        atexit.register(self.stop)
        self.win.after(33, self.tick)              # meters keep running even if a device fails
        self.reload()

    def smooth_sashes(self, pane):
        """Resize live, but at a steady pace with a full repaint after every step."""
        def press(event):
            found = pane.identify(event.x, event.y)
            if found:
                index = int(found[0])
                x, y = pane.sash_coord(index)
                self.dragging = {"index": index, "dx": event.x - x, "dy": event.y - y,
                                 "to": None, "job": None}
            return "break"                           # replaces Tk's own dragging

        def motion(event):
            d = self.dragging
            if d:
                d["to"] = (event.x - d["dx"], event.y - d["dy"])
                if d["job"] is None:                 # many mouse moves become one resize
                    d["job"] = pane.after(15, move)
            return "break"

        def move():
            d = self.dragging
            if d and d["to"]:
                d["job"] = None
                pane.sash_place(d["index"], *d["to"])
                self.repaint()

        def release(event):
            d = self.dragging
            if d:
                if d["job"] is not None:
                    pane.after_cancel(d["job"])
                move()
                self.dragging = None
            return "break"

        pane.bind("<Button-1>", press)
        pane.bind("<B1-Motion>", motion)
        pane.bind("<ButtonRelease-1>", release)

    def repaint(self):
        """Lay out now, then make Windows redraw every panel so no old copies stay behind."""
        self.win.update_idletasks()
        if sys.platform == "win32":
            import ctypes
            from ctypes import wintypes
            redraw = ctypes.windll.user32.RedrawWindow
            redraw.argtypes = [wintypes.HWND, ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT]
            # invalidate + erase + include child windows + draw immediately
            redraw(self.win.winfo_id(), None, None, 0x0001 | 0x0004 | 0x0080 | 0x0100)

    def build_lyrics(self, body):
        self.song = tk.StringVar(self.win)
        self.song_box = ttk.Combobox(body, textvariable=self.song, state="readonly", postcommand=self.list_songs)
        self.song_box.pack(fill="x")
        self.song_box.bind("<<ComboboxSelected>>", lambda e: self.load_song())
        buttons = tk.Frame(body, bg=self.c["CARD"])
        buttons.pack(side="bottom", fill="x")
        for col, (text, cmd) in enumerate((("◀ Previous", lambda: self.show_line(self.line - 1)),
                                           ("Next ▶", lambda: self.show_line(self.line + 1)),
                                           ("Hide", self.hide_line))):
            buttons.columnconfigure(col, weight=1, uniform="lyric")
            self.btn(buttons, text, cmd, primary=col == 1, small=True).grid(row=0, column=col, sticky="ew", padx=2)
        # Explicit high-contrast colors: ttk/theme palettes can resolve FG to black
        # on a dark panel, making saved lyric lines appear invisible.
        self.line_list = tk.Listbox(body, bg="#151922", fg="#F5F7FF", relief="flat", highlightthickness=1,
                                    highlightbackground="#343B49", highlightcolor="#557BEA",
                                    selectbackground="#476bd7", selectforeground="#FFFFFF", activestyle="none",
                                    exportselection=False, font=("Segoe UI", 10), height=5)
        self.line_list.pack(fill="both", expand=True, pady=6)
        self.line_list.bind("<ButtonRelease-1>",
                            lambda e: self.show_line(self.line_list.nearest(e.y)))
        for key, step in (("<Right>", 1), ("<Next>", 1), ("<Left>", -1), ("<Prior>", -1)):
            self.win.bind(key, lambda e, s=step: self.key_step(e, s))       # arrows or a presenter clicker
        self.list_songs()

    def list_songs(self):
        # Refresh from the main Saved Lyrics library every time the dropdown opens.
        # Camera & Live can be opened before/after the lyrics manager, so do not
        # rely only on the initial list created when this window was constructed.
        self.songs = {}
        for number, song in enumerate(getattr(self.app, "lyrics_songs", []) or [], 1):
            if not isinstance(song, dict):
                continue
            title = str(song.get("title") or f"Song {number}")
            key = title if title not in self.songs else f"{title} ({number})"
            self.songs[key] = song
        values = list(self.songs)
        self.song_box.configure(values=values)
        # Make the first saved song visible immediately instead of leaving the
        # lyrics panel blank until the user happens to re-select a dropdown item.
        if values and self.song.get() not in self.songs:
            self.song.set(values[0])
            self.load_song()
        elif not values:
            self.song.set("")
            self.lines = []
            self.line_list.delete(0, "end")
            self.line_list.insert("end", "No saved lyrics found.")
            self.line_list.itemconfigure(0, foreground="#F5F7FF", background="#252B36")

    def load_song(self):
        song = self.songs.get(self.song.get(), {})
        text = song.get("lyrics", song.get("text", song.get("content", ""))) if isinstance(song, dict) else ""
        text = str(text or "").replace("\\r\\n", "\\n").replace("\\r", "\\n")
        self.lines = [line.strip() for line in text.splitlines() if line.strip()]
        self.line_list.delete(0, "end")
        if self.lines:
            self.line_list.insert("end", *self.lines)
            # Explicitly apply foreground/background to every row as well as
            # the Listbox defaults, avoiding theme/state color inheritance.
            for index in range(len(self.lines)):
                self.line_list.itemconfigure(index, foreground="#F5F7FF", background="#151922")
        else:
            self.line_list.insert("end", "This saved song has no lyric text.")
            self.line_list.itemconfigure(0, foreground="#F5F7FF", background="#252B36")
        self.line, self.caption = -1, ""
        self.win.focus_set()

    def show_line(self, number):
        if not self.lines:
            return
        self.line = max(0, min(number, len(self.lines) - 1))
        self.caption = self.lines[self.line]
        self.line_list.selection_clear(0, "end")
        self.line_list.selection_set(self.line)
        self.line_list.see(self.line)

    def hide_line(self):
        self.caption = ""                            # the place in the song is kept
        self.line_list.selection_clear(0, "end")

    def key_step(self, event, step):
        if event.widget.winfo_class() not in ("Entry", "TCombobox"):
            self.show_line(self.line + step)

    def row(self, parent, row, text, field):
        tk.Label(parent, text=text, bg=self.c["CARD"], fg=self.c["FG"]).grid(row=row, column=0, sticky="w")
        field.grid(row=row, column=1, sticky="ew", padx=(8, 0), pady=2)

    def add_strip(self, parent, col, kind, title):
        c = self.c
        parent.columnconfigure(col, weight=1, uniform="strip")
        f = tk.Frame(parent, bg=c["CARD"], highlightthickness=1, highlightbackground=c["BTN"])
        f.grid(row=0, column=col, sticky="nsew")
        tk.Label(f, text="Global", bg="#1c357a", fg="white", font=("Segoe UI", 8)).pack(fill="x")
        tk.Label(f, text=title, bg=c["CARD"], fg=c["FG"]).pack()
        readout = tk.Label(f, bg=c["CARD"], fg=c["MUTED"])
        readout.pack()
        button = tk.Button(f, bg=c["CARD"], fg=c["FG"], activebackground=c["BTN"], relief="flat", bd=0,
                           cursor="hand2", font=("Segoe UI", 13), command=lambda: self.mute(kind))
        button.pack(side="bottom", pady=2)
        area = tk.Canvas(f, width=100, height=120, bg=c["CARD"], highlightthickness=0, cursor="hand2")
        area.pack(fill="both", expand=True)
        for event in ("<Button-1>", "<B1-Motion>"):
            area.bind(event, lambda e, k=kind: self.drag(k, e.y))
        area.bind("<Configure>", lambda e, k=kind: self.draw_strip(k))
        self.strips[kind] = [float(self.v[kind + "db"].get()), readout, area, button]

    def draw_strip(self, kind):
        db, _readout, area, _button = self.strips[kind]
        h = area.winfo_height()
        top, bottom = 10, max(40, h - 10)
        y = lambda value, high=0: bottom - (value + 60) * (bottom - top) / (60 + high)
        area.delete("all")
        knob = y(db, 6)                                    # the fader goes up to +6 dB
        area.create_line(18, top, 18, bottom, fill="#15161a", width=5)
        area.create_line(18, knob, 18, bottom, fill="#476bd7", width=5)
        area.create_rectangle(11, knob - 10, 25, knob + 10, fill="white", outline="#9aa0ac")
        ch = self.mixer.channels.get(kind)
        levels = ch.levels if ch else [-60, -60]
        for x, level in zip((38, 49), levels):             # left and right
            for low, high, dim, lit in ((-60, -20, "#1d5c25", "#3fd14f"), (-20, -9, "#6b5214", "#f2c230"),
                                        (-9, 0, "#6e1620", "#ff4052")):
                area.create_rectangle(x, y(high), x + 9, y(low), fill=dim, width=0)
                if level > low:
                    area.create_rectangle(x, y(min(level, high)), x + 9, y(low), fill=lit, width=0)
        for mark in range(0, -61, -6):
            if mark % 12 == 0 or bottom - top > 150:
                area.create_line(61, y(mark), 65, y(mark), fill=self.c["MUTED"])
                area.create_text(68, y(mark), text=str(mark), anchor="w", fill=self.c["MUTED"], font=("Segoe UI", 7))

    def drag(self, kind, pos):
        h = max(40, self.strips[kind][2].winfo_height() - 10)
        value = (h - pos) * 66 / (h - 10) - 60
        self.strips[kind][0] = max(-60.0, min(6.0, value))
        self.set_gain(kind)

    def mute(self, kind):
        self.v[kind + "mute"].set("" if self.v[kind + "mute"].get() else "1")
        self.set_gain(kind)

    def set_gain(self, kind):
        value, readout, _area, button = self.strips[kind]
        muted = bool(self.v[kind + "mute"].get())
        self.v[kind + "db"].set(str(round(value)))
        readout.config(text="-inf dB" if value <= -60 else f"{value:.1f} dB")
        button.config(text="🔇" if muted else "🔊", fg="#ff6b6b" if muted else self.c["FG"])
        if kind in self.mixer.channels:
            self.mixer.channels[kind].gain = 0.0 if muted or value <= -60 else 10 ** (value / 20)
        self.draw_strip(kind)

    def open_channel(self, kind):
        old = self.mixer.channels.get(kind)
        if old:
            old.close()
        name = self.v["mic" if kind == "mic" else "speaker"].get()
        name = "" if name in (NO_MIC, NO_SOUND) else name
        if name == SOUND_ON:
            name = self.outs[0] if self.outs else ""
        self.mixer.channels[kind] = Channel(name, kind == "spk", self.errors)
        self.set_gain(kind)

    def monitors(self):
        return {self.app.display_name(m) + (" (test)" if m.virtual else ""): m for m in self.app.mons}

    def list_displays(self):
        """Fill the display lists again, so screens added by Test mode show up."""
        screens = self.monitors()
        self.boxes["source"].configure(values=[CAMERA_ONLY, *screens])
        self.boxes["out"].configure(values=[NO_DISPLAY, *(n for n, m in screens.items() if not m.virtual)])
        self.pick_source()

    def pick_source(self):
        self.source = (self.monitors().get(self.v["source"].get()), self.v["layout"].get() == CORNER)

    def pip_point(self, event):
        """The mouse position on the picture, and what it is over: "size", "move" or nothing."""
        if not (self.pip and self.proc):
            return 0, 0, ""
        left, top, w, h, width, height = self.pip
        x = event.x - (self.view.winfo_width() - width) / 2
        y = event.y - (self.view.winfo_height() - height) / 2
        near = 24
        if min(abs(x - left), abs(x - left - w)) <= near and min(abs(y - top), abs(y - top - h)) <= near:
            return x, y, "size"
        return x, y, "move" if left <= x <= left + w and top <= y <= top + h else ""

    def pip_hover(self, event):
        kind = self.pip_point(event)[2]
        self.view.config(cursor={"size": "sizing", "move": "fleur"}.get(kind, ""))

    def pip_press(self, event):
        x, y, kind = self.pip_point(event)
        if kind:
            left, top, w, h = self.pip[:4]
            # moving keeps the grabbed point under the mouse; resizing keeps the opposite corner still
            self.grab = ((kind, x - left, y - top) if kind == "move" else
                         (kind, left + w if x < left + w / 2 else left, top + h if y < top + h / 2 else top))

    def pip_move(self, event):
        if not (self.grab and self.pip):
            return
        x, y, _ = self.pip_point(event)
        left, top, w, h, width, height = self.pip
        kind, a, b = self.grab
        if kind == "move":
            self.pip_put(x - a, y - b, w, h)
        else:
            ratio = w / h
            self.pip_resize(max(abs(x - a), abs(y - b) * ratio) / width,
                            lambda nw, nh: (a - nw if x < a else a, b - nh if y < b else b))
        self.redraw_soon()

    def pip_resize(self, share, corner):
        """Make the small display this wide; corner(w, h) says where its top left goes."""
        left, top, w, h, width, height = self.pip
        self.pip_share = max(0.15, min(0.95, share))
        _, _, nw, nh = small_rect((w, h), width, height, (0, 0), self.pip_share)
        self.pip_put(*corner(nw, nh), nw, nh)

    def pip_put(self, left, top, w, h):
        width, height = self.pip[4:]
        gap = width // 50
        def part(value, free):
            return max(0.0, min(1.0, (value - gap) / free)) if free > 0 else 1.0
        self.pip_at = (part(left, width - w - 2 * gap), part(top, height - h - 2 * gap))
        self.pip = (gap + round(self.pip_at[0] * max(0, width - w - 2 * gap)),
                    gap + round(self.pip_at[1] * max(0, height - h - 2 * gap)), w, h, width, height)

    def pip_wheel(self, event):
        if not self.pip_point(event)[2]:
            return
        left, top, w, h, width, _height = self.pip
        up = getattr(event, "delta", 0) > 0 or getattr(event, "num", 0) == 4
        self.pip_resize(w / width * (1.08 if up else 1 / 1.08),
                        lambda nw, nh: (left + (w - nw) / 2, top + (h - nh) / 2))     # about the centre
        self.pip_save()
        self.redraw_soon()
        return "break"

    def pip_save(self):
        self.v["pipx"].set(f"{self.pip_at[0]:.4f}")
        self.v["pipy"].set(f"{self.pip_at[1]:.4f}")
        self.v["pipw"].set(f"{self.pip_share:.4f}" if self.pip_share else "")
        self.save()                                  # remembered for next time

    def pip_release(self, _event):
        if self.grab:
            self.grab = None
            self.pip_save()

    def capture_display(self):
        """Screenshots of the chosen display, on their own thread so nothing ever waits for them."""
        sct = None
        cost = 0.0
        while self.watching:
            # A test display is redrawn by the app itself for every picture, so a slow grab
            # must leave the window enough time to stay responsive.
            time.sleep(max(0.005, 1 / 30 - cost, 3 * cost))
            m = self.source[0]
            if not m or not self.proc:
                self.shot = None
                continue
            began = time.monotonic()
            try:
                if m.virtual:
                    picture = self.app.test_frame(m).copy()
                else:
                    if not sct:
                        import mss
                        sct = (getattr(mss, "MSS", None) or mss.mss)()
                    grab = sct.grab({"left": m.left, "top": m.top, "width": m.w, "height": m.h})
                    picture = Image.frombytes("RGB", grab.size, grab.bgra, "raw", "BGRX")
                picture.thumbnail((1920, 1920), Image.Resampling.BILINEAR)
                self.shot = picture if m == self.source[0] else None
                cost = self.grab_cost = time.monotonic() - began
            except Exception as e:
                self.errors.append(f"Display capture: {e}")

    def compose(self, canvas, shot):
        """Put the display and the lyric line on a picture. Returns where the small display is."""
        width, height = canvas.size
        rect = None
        if shot:
            if self.source[1]:
                rect = small_rect(shot.size, width, height, self.pip_at, self.pip_share)
                canvas.paste(shot.resize(rect[2:], Image.Resampling.BILINEAR), rect[:2])
                rect = (*rect, width, height)
            else:
                canvas.paste((0, 0, 0), (0, 0, width, height))
                full = ImageOps.contain(shot, (width, height), Image.Resampling.BILINEAR)
                canvas.paste(full, ((width - full.width) // 2, (height - full.height) // 2))
        if self.caption:
            try:
                draw_caption(canvas, self.caption)
            except Exception as e:
                self.errors.append(f"Lyrics: {e}")
        return rect

    def feed_display(self, server, proc, width, height):
        """Recording and live only: send the display and lyrics layer to FFmpeg at a steady 30 FPS."""
        try:
            sock = server.accept()[0]
        except OSError:
            return
        finally:
            server.close()
        last, data = None, bytes(width * height * 4)     # see-through: only the camera shows
        due = time.monotonic()
        with sock:
            while proc.poll() is None:
                time.sleep(max(0, due - time.monotonic()))
                shot = self.shot
                now = (shot, self.source[1], self.pip_at, self.pip_share, self.caption)
                if last is None or shot is not last[0] or now[1:] != last[1:]:
                    last = now
                    canvas = Image.new("RGBA", (width, height), (0, 0, 0, 0))
                    self.compose(canvas, shot)
                    data = canvas.tobytes()
                try:
                    sock.sendall(data)
                except OSError:
                    return
                due = max(due + 1 / 30, time.monotonic())

    def reload(self):
        if self.proc and self.mode in ("record", "live"):
            self.status.config(text="Press Stop first.")
            return
        self.stop()
        problems = []
        cams, mics, outs = [], [], []
        try:
            cams, mics = list_devices()
        except Exception as e:
            problems.append(f"Camera and microphone list failed: {e}")
        try:
            outs = speakers()
        except Exception as e:
            problems.append(f"Desktop audio unavailable: {e}")
        try:
            import numpy  # noqa: F401  (the mixer needs it)
        except ImportError:
            problems.append("No sound until you run: python -m pip install numpy")
        screens = self.monitors()
        before = self.cam.get()
        new = [n for n in cams if self.seen and n not in self.seen]
        self.seen = set(cams)
        if new:
            self.cam.set(new[0])                     # a camera that was just plugged in
        spare = [n for n, m in screens.items() if (m.left, m.top) != (0, 0)]   # not the main screen
        for key, names, fallback in (("cam", cams, cams[:1]), ("mic", [NO_MIC, *mics], mics[:1]),
                                     ("speaker", [SOUND_ON, NO_SOUND, *outs], [SOUND_ON]),
                                     ("source", [CAMERA_ONLY, *screens], [CAMERA_ONLY]),
                                     ("layout", [FULL, CORNER], [FULL]),
                                     ("out", [NO_DISPLAY, *(n for n, m in screens.items() if not m.virtual)], [])):
            self.boxes[key].configure(values=names)
            if self.v[key].get() not in names:
                self.v[key].set(fallback[0] if fallback else (names[0] if names else ""))
        if self.cam.get() != before:
            self.modes = {"Auto": []}
            self.v["mode"].set("Auto")
            self.match_mic()
        self.pick_source()
        self.outs = outs                             # the default speaker is first
        self.open_channel("spk")
        self.open_channel("mic")
        self.retries = 3
        self.preview_retry_attempt = 0
        if self.preview_retry_job is not None:
            try:
                self.win.after_cancel(self.preview_retry_job)
            except tk.TclError:
                pass
            self.preview_retry_job = None
        if cams:
            self.start("preview")                    # the camera opens by itself
        else:
            self.view.config(image="", text="No camera found. Connect one, then press Refresh devices.")
        if problems or not cams:
            self.status.config(text="  |  ".join(problems) or "No camera found.")

    def match_mic(self):
        """Use the microphone built into the chosen camera, when it has one."""
        cam = self.cam.get().lower()
        found = next((m for m in self.boxes["mic"].cget("values") if cam and cam in m.lower()), None)
        if found:
            self.mic.set(found)
        return found

    def changed(self, key):
        if key in ("source", "layout"):
            self.pick_source()                       # changes at once, also while live
        elif key in ("mic", "speaker"):
            self.open_channel("mic" if key == "mic" else "spk")
        elif key == "cam":
            self.preview_retry_attempt = 0
            if self.preview_retry_job is not None:
                try:
                    self.win.after_cancel(self.preview_retry_job)
                except tk.TclError:
                    pass
                self.preview_retry_job = None
            if self.mode in ("record", "live") and self.proc:
                self.status.config(text="The new camera is used after you press Stop.")
            else:
                self.modes = {"Auto": []}
                self.v["mode"].set("Auto")
                if self.match_mic():
                    self.open_channel("mic")
                self.start("preview")
        elif key == "out" and self.mode == "live" and self.proc:
            self.open_screen()

    def open_screen(self):
        """Fill the chosen display with the live picture."""
        self.close_screen()
        m = self.monitors().get(self.v["out"].get())
        if not m or m.virtual or self.v["out"].get() == self.v["source"].get():
            return
        t = self.screen = tk.Toplevel(self.win)
        t.overrideredirect(True)
        t.geometry(f"{m.w}x{m.h}+{m.left}+{m.top}")
        t.attributes("-topmost", True)
        t.configure(bg="black", cursor="none")
        t.picture = tk.Label(t, bg="black", bd=0)
        t.picture.pack(expand=True, fill="both")
        t.size = (m.w, m.h)
        t.bind("<Escape>", lambda e: self.close_screen())

    def close_screen(self):
        if self.screen:
            self.screen.destroy()
            self.screen = None

    def save(self):
        try:
            self.file.parent.mkdir(parents=True, exist_ok=True)
            self.file.write_text(json.dumps({k: v.get() for k, v in self.v.items()}), encoding="utf-8")
        except OSError as e:
            self.status.config(text=f"Could not save camera settings: {e}")

    def show_recordings(self):
        try:
            FOLDER.mkdir(parents=True, exist_ok=True)
            os.startfile(FOLDER)
        except Exception as e:
            self.status.config(text=f"Recordings are in {FOLDER} ({e})")

    def settings(self):
        if self.proc and self.mode in ("record", "live"):
            self.status.config(text="Press Stop before changing settings.")
            return
        try:
            self.modes = camera_modes(self.cam.get())
        except Exception as e:
            self.status.config(text=f"Could not read the camera modes: {e}")
        d = tk.Toplevel(self.win)
        d.title("Video and audio settings")
        d.configure(bg=self.c["BG"], padx=12, pady=10)
        d.transient(self.win)
        d.grab_set()
        # Keep the codec variable alive for the lifetime of this settings dialog.
        self.audio_codec_var = tk.StringVar(d, value="AAC")
        rows = (("Recommended configuration", "profile", list(FB_PROFILES)),
                ("Camera mode", "mode", list(self.modes)), ("Output resolution", "size", list(SIZES)),
                ("Aspect ratio", "aspect", list(ASPECTS)),
                ("Camera capture FPS", "fps", ["24", "30", "50", "60"]),
                ("Live / recording output FPS", "stream_fps", ["24", "30", "50", "60"]),
                ("Video bitrate (kbps)", "vbitrate", ["1500", "2000", "2500", "3000", "3500", "4000", "4500", "5000", "5500", "6000", "8000", "9000", "12000"]),
                ("Encoder speed", "preset", ["ultrafast", "superfast", "veryfast", "faster"]),
                ("Recording format", "recording_format", ["MP4", "MKV", "MOV"]),
                ("Audio bitrate (kbps)", "abitrate", ["96", "128", "160", "192", "256"]),
                ("Audio codec", "audio_codec", ["AAC"]),
                ("Sample rate (Hz)", "rate", ["44100", "48000"]), ("Channels", "channels", ["Stereo", "Mono"]))
        for row, (label_text, key, values) in enumerate(rows):
            tk.Label(d, text=label_text, bg=self.c["BG"], fg=self.c["FG"]).grid(row=row, column=0, sticky="w", pady=2)
            widget = ttk.Combobox(d, textvariable=self.audio_codec_var if key == "audio_codec" else self.v[key],
                                  values=values, state="readonly", width=34)
            widget.grid(row=row, column=1, padx=(10, 0))
            if key == "audio_codec":
                widget.set("AAC")
                # Explicitly set readable colors for the dark ttk theme.
                try:
                    style = ttk.Style(d)
                    style.configure("AudioCodec.TCombobox",
                                    foreground="#F5F7FF",
                                    fieldbackground="#252932",
                                    background="#343A46")
                    style.map("AudioCodec.TCombobox",
                              foreground=[("readonly", "#F5F7FF")],
                              fieldbackground=[("readonly", "#252932")])
                    widget.configure(style="AudioCodec.TCombobox")
                except tk.TclError:
                    pass
            if key == "profile":
                def apply_profile(_event=None):
                    for setting, value in FB_PROFILES.get(self.v["profile"].get(), {}).items():
                        self.v[setting].set(value)
                widget.bind("<<ComboboxSelected>>", apply_profile)
            if key == "aspect":
                def apply_aspect(_event=None):        # shows at once, no Save needed
                    self.save()
                    self.start("preview")
                widget.bind("<<ComboboxSelected>>", apply_aspect)

        note = ("Facebook profiles use H.264 video, AAC audio, CBR-style bitrate limits, "
                "and a 2-second keyframe interval. MP4 is recommended for everyday recordings.")
        tk.Label(d, text=note, bg=self.c["BG"], fg=self.c["MUTED"], wraplength=430,
                 justify="left").grid(row=len(rows), column=0, columnspan=2, sticky="w", pady=(8, 0))

        found = tk.Label(d, bg=self.c["BG"], fg=self.c["FG"], wraplength=430, justify="left")
        found.grid(row=len(rows) + 1, column=0, columnspan=2, sticky="w", pady=(8, 0))
        result = []

        def check_result():
            if not result:
                d.after(200, check_result)
                return
            recommended.config(state="normal")
            if isinstance(result[0], Exception):
                found.config(text=f"Could not test this computer: {result[0]}")
                return
            values, specs = result[0]
            for setting, value in values.items():
                self.v[setting].set(value)
            found.config(text=f"{specs}\nApplied {values['size']} at {values['stream_fps']} FPS, "
                              f"{values['vbitrate']} kbps, {values['preset']}. Click Save to keep it.\n"
                              f"For going live, your upload speed should be at least "
                              f"{int(values['vbitrate']) * 1.5 / 1000:.0f} Mbps.")

        def use_recommended():
            height = max((int(h) for h in re.findall(r"\d+x(\d+) @", " ".join(self.modes))), default=0)
            result.clear()
            recommended.config(state="disabled")
            found.config(text="Checking your computer, please wait…")

            def work():
                try:
                    result.append(recommend(height))
                except Exception as e:
                    result.append(e)

            threading.Thread(target=work, daemon=True).start()
            check_result()

        recommended = self.btn(d, "Recommended Setting", use_recommended, small=True)
        recommended.grid(row=len(rows) + 2, column=0, sticky="w", pady=(10, 0))

        def done():
            self.save()
            d.destroy()
            if self.proc:
                self.start("preview")
        self.btn(d, "Save", done, primary=True, small=True).grid(row=len(rows) + 2, column=1, sticky="e", pady=(10, 0))

    def start(self, mode):
        if self.starting:
            return
        # Release the preview camera off the Tk thread before opening the encoder.
        if self.proc and self.mode == "preview":
            self.starting = True
            self.status.config(text="Starting…")
            self._stop_process_async(lambda: self._resume_start(mode))
            return
        if self.proc and self.mode in ("record", "live"):
            self.status.config(text="Press Stop first.")
            return
        if not self.cam.get():
            self.status.config(text="Choose a camera first.")
            return
        cfg = {k: v.get() for k, v in self.v.items()}
        if mode == "live" and SIZES[cfg["size"]][1] > 1080:
            self.status.config(text="Facebook accepts up to 1080p. Lower the resolution in Settings.")
            return
        if cfg["mode"] != "Auto" and cfg["mode"] not in self.modes:
            try:
                self.modes = camera_modes(cfg["cam"])
            except Exception:
                pass
        record = url = None
        self.key = self.stream_key.get().strip()
        if mode == "live":
            if not self.key:
                self.status.config(text="Paste the stream key from Facebook Live Producer.")
                return
            if not messagebox.askyesno("Go live", "Start sending camera and sound to Facebook?", parent=self.win):
                return
            url = self.server.get().strip().rstrip("/") + "/" + self.key
        self.stop()
        saved = ""
        try:
            if mode == "record" or (mode == "live" and self.v["keep"].get()):
                folder = FOLDER
                folder.mkdir(parents=True, exist_ok=True)
                _, _, extension = recording_format(cfg)
                record = folder / (time.strftime("%Y-%m-%d_%H-%M-%S") + extension)
                saved = f"\nSaving to {record}"
            source = ["-fflags", "nobuffer", "-flags", "low_delay", "-threads", "1", "-f", "dshow", "-rtbufsize", "64M", *self.modes.get(cfg["mode"], []), "-i", "video=" + cfg["cam"]]
            self.errors.clear()
            port = None
            if mode != "preview":
                server = socket.create_server(("127.0.0.1", 0))
                server.settimeout(20)
                port = server.getsockname()[1]
                threading.Thread(target=self.mixer.accept, args=(server,), daemon=True).start()
            screen_server = vport = None
            if mode != "preview":
                screen_server = socket.create_server(("127.0.0.1", 0))
                screen_server.settimeout(20)
                vport = screen_server.getsockname()[1]
            self.pick_source()
            self.save()
            self.proc = subprocess.Popen(build_command(source, cfg, record, url, port, vport), stdin=subprocess.PIPE,
                                         stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                         creationflags=NO_WINDOW | BUSY_PRIORITY)
        except Exception as e:
            self.status.config(text=f"Could not start: {e}")
            if mode == "preview" and not self.closing:
                self.mode = "preview"
                self._schedule_preview_retry()
            return
        self.mode, self.since = mode, time.monotonic()
        self.pip = self.grab = self.picture = self.frame = None
        if screen_server:
            threading.Thread(target=self.feed_display,
                             args=(screen_server, self.proc, *output_size(cfg["size"], cfg["aspect"])),
                             daemon=True).start()
        self.recording, self.living = bool(record), mode == "live"
        if mode != "preview":
            self.paint(self.stop_button, "■ Stop", self.c["BTN"])
            self.rec_label.config(text="● REC 00:00:00")
            self.live_label.config(text="◉ LIVE 00:00:00")
        threading.Thread(target=self.read_video, args=(self.proc, ASPECTS.get(cfg["aspect"], (PW, PH))),
                         daemon=True).start()
        threading.Thread(target=self.read_errors, args=(self.proc,), daemon=True).start()
        if mode == "live":
            self.open_screen()
        self.note = saved
        self.status.config(text="Camera ready." if mode == "preview" else saved.strip())

    def _resume_start(self, mode):
        self.starting = False
        if self.win.winfo_exists():
            self.start(mode)

    def read_video(self, proc, size):
        length = size[0] * size[1] * 3
        while True:
            data = proc.stdout.read(length)
            if len(data) < length:
                return
            self.frames += 1
            self.frame = (data, size)

    def read_errors(self, proc):
        for line in proc.stderr:
            text = line.decode("utf-8", "replace").strip()
            if self.key:
                text = text.replace(self.key, "<stream key>")   # never show the key
            self.errors.append(text)

    def tick(self):
        if not self.win.winfo_exists():
            return
        now = time.monotonic()
        self.stall, self.ticked = max(self.stall, now - self.ticked), now
        if self.frame:
            data, size = self.frame
            self.preview_retry_attempt = 0
            self.frame = None
            self.picture = Image.frombytes("RGB", size, data)
            self.redraw()
            if self.screen:
                picture = self.picture.copy()
                self.compose(picture, self.shot)
                # 16:9 fills the monitor. Other shapes keep the whole picture, with black bars.
                method = ImageOps.fit if size == (PW, PH) else ImageOps.pad
                self.screen_photo = ImageTk.PhotoImage(
                    method(picture, self.screen.size, method=Image.Resampling.BILINEAR), master=self.win)
                self.screen.picture.config(image=self.screen_photo)
        if self.proc and time.monotonic() - self.counted >= 1:    # how fast the camera really is
            self.fps_label.config(text=f"Camera {self.frames / (time.monotonic() - self.counted):.0f} fps   "
                                       f"Freeze {self.stall * 1000:.0f} ms   "
                                       f"Screen grab {self.grab_cost * 1000 if self.shot else 0:.0f} ms")
            self.stall = 0.0
            self.frames, self.counted = 0, time.monotonic()
        meters = time.monotonic() >= self.meters_due
        if meters:
            self.meters_due = time.monotonic() + 0.05
        for kind in self.strips if meters else ():
            if not self.dragging:
                self.draw_strip(kind)
            ch = self.mixer.channels.get(kind)
            if ch:
                ch.levels = [max(-60, v - 2) for v in ch.levels]      # fall back when the sound stops
        if self.errors and self.proc:
            latest = self.errors[-1]
            lower = latest.lower()
            if "disconnected" in lower or "capture failed" in lower or "microphone stopped" in lower:
                self.status.config(text="Audio warning: " + latest[:180])
            elif "reconnected" in lower:
                self.status.config(text="Audio restored: " + latest[:180])
        if meters:
            self.show_progress()
        if self.proc and self.proc.poll() is not None:
            self.proc = self.picture = self.pip = None
            self.mixer.sink = None
            self.close_screen()
            self.view.config(image="", text="Camera stopped")
            self.status.config(text="The camera or stream stopped: " + " ".join(list(self.errors)[-3:]))
            if self.mode == "preview" and not self.closing:
                self._schedule_preview_retry()
        self.win.after(10, self.tick)

    def _schedule_preview_retry(self):
        if self.closing or self.preview_retry_job is not None or self.proc:
            return
        delay = preview_retry_delay(self.preview_retry_attempt)
        self.preview_retry_attempt += 1
        self.status.config(text=f"Camera unavailable. Retrying in {delay:g} seconds…")
        self.preview_retry_job = self.win.after(int(delay * 1000), self._retry_preview)

    def _retry_preview(self):
        self.preview_retry_job = None
        if not self.closing and not self.proc and self.mode == "preview":
            self.start("preview")

    def redraw_soon(self):
        """Follow the mouse at once, without waiting for the next camera frame."""
        if not self.redrawing:
            self.redrawing = True
            self.win.after_idle(self.redraw)

    def redraw(self):
        self.redrawing = False
        if not self.picture or self.dragging or self.win.state() == "iconic":
            return
        pw, ph = self.picture.size
        scale = min(self.view.winfo_width() / pw, self.view.winfo_height() / ph)
        size = (max(1, int(pw * scale)), max(1, int(ph * scale)))
        shown = self.picture.resize(size, Image.Resampling.BILINEAR)
        self.pip = self.compose(shown, self.shot)
        if self.pip:                                         # handles: drag a corner to resize
            left, top, w, h = self.pip[:4]
            draw = ImageDraw.Draw(shown)
            draw.rectangle((left, top, left + w - 1, top + h - 1), outline=(255, 70, 70), width=2)
            for x in (left, left + w - 1):
                for y in (top, top + h - 1):
                    draw.rectangle((x - 7, y - 7, x + 7, y + 7), fill="white", outline=(255, 70, 70))
        if self.photo and (self.photo.width(), self.photo.height()) == size:
            self.photo.paste(shown)                          # much cheaper than a new image
        else:
            self.photo = ImageTk.PhotoImage(shown, master=self.win)
        if str(self.view.cget("image")) != str(self.photo):
            self.view.config(image=self.photo, text="")

    def paint(self, button, text, color):
        """Change a button's label and colour, and keep the colour when the mouse moves over it."""
        fg = "white" if color != self.c["BTN"] else self.c["FG"]
        button.config(text=text, bg=color, fg=fg, activebackground=color, activeforeground=fg)
        button.bind("<Enter>", lambda e: button.config(bg=color))
        button.bind("<Leave>", lambda e: button.config(bg=color))

    def show_progress(self):
        running = bool(self.proc) and self.mode != "preview" and self.proc.poll() is None
        now = time.monotonic()
        for on, label, name, color in ((self.recording, self.rec_label, "● REC", "#ff4052"),
                                       (self.living, self.live_label, "◉ LIVE", "#3fd14f")):
            if running and on:
                label.config(text=f"{name} {clock(now - self.since)}", fg=color)
            else:
                label.config(fg=self.c["MUTED"])     # the last time stays visible
        red = running and self.recording
        if red != (self.record_button.cget("bg") == "#d32f2f"):
            self.paint(self.record_button, "● Recording" if red else "● Record",
                       "#d32f2f" if red else self.c["BTN"])
        if self.speed:
            self.net_label.config(text="↑ {1:.1f} Mbps   ↓ {0:.1f} Mbps".format(*self.speed))

    def watch_network(self):
        last = None
        while True:
            try:
                now, data = time.monotonic(), net_bytes()
                if last and all(a >= b for a, b in zip(data, last[1])):
                    self.speed = [(a - b) * 8 / 1e6 / (now - last[0]) for a, b in zip(data, last[1])]
                last = now, data
            except Exception:
                return                               # no counters: the label stays "--"
            time.sleep(2)
            if not getattr(self, "watching", True):
                return

    def stop(self):
        proc, self.proc = self.proc, None
        self.mixer.sink = None
        if proc:
            try:
                proc.stdin.write(b"q")          # lets FFmpeg finish the recording properly
                proc.stdin.close()
                proc.wait(timeout=5)
            except Exception:
                try:
                    proc.kill()
                    proc.wait(timeout=2)
                except Exception:
                    pass
        try:
            self.close_screen()
        except tk.TclError:
            pass

    def _stop_process_async(self, callback=None):
        """Finalize FFmpeg in a worker; never wait on it from the UI thread."""
        proc, self.proc = self.proc, None
        self.mixer.sink = None
        if not proc:
            if callback:
                self.win.after(0, callback)
            return

        def finish():
            try:
                if proc.stdin:
                    proc.stdin.write(b"q")
                    proc.stdin.close()
                proc.wait(timeout=20)  # MP4 needs time to write its final index.
            except Exception:
                try:
                    proc.kill()
                    proc.wait(timeout=2)
                except Exception:
                    pass
            if callback:
                try:
                    self.win.after(0, callback)
                except tk.TclError:
                    pass

        threading.Thread(target=finish, daemon=True).start()

    def stop_to_preview(self):
        busy = bool(self.proc) and self.mode in ("record", "live")
        recorded, note = self.recording, self.note
        length = clock(time.monotonic() - self.since) if busy else ""
        if busy:
            self.paint(self.stop_button, "Saving…" if self.recording else "Stopping…", "#d32f2f")
            self.status.config(text="Finalizing recording…" if recorded else "Stopping live stream…")

        def resume_preview():
            if not self.win.winfo_exists():
                return
            self.close_screen()
            self.start("preview")
            if busy:
                self.paint(self.stop_button, "■ Stopped", "#476bd7")
                self.win.after(3000, lambda: self.win.winfo_exists() and
                               self.paint(self.stop_button, "■ Stop", self.c["BTN"]))
                done = f"Saved after {length}.{note}".replace("Saving to", "File:") if recorded \
                    else f"Live stream ended after {length}."
                self.status.config(text=done)

        self._stop_process_async(resume_preview)

    def close(self):
        if self.proc and self.mode in ("record", "live") and not messagebox.askyesno(
                "Camera & Live", "Stop the recording or live stream?", parent=self.win):
            return
        self.closing = True
        if self.preview_retry_job is not None:
            try:
                self.win.after_cancel(self.preview_retry_job)
            except tk.TclError:
                pass
            self.preview_retry_job = None
        self.stop()
        self.save()
        self.mixer.alive = self.watching = False
        for ch in self.mixer.channels.values():
            ch.close()
        self.win.destroy()


def open_window(app, colors, settings_file):
    global _window
    if _window and _window.win.winfo_exists():
        _window.win.deiconify()
        _window.win.lift()
    else:
        _window = CameraWindow(app, colors, settings_file)
