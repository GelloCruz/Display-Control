"""Digital guitar pedalboard and amp for one mixer channel."""
import json
import math
import random
import threading
import weakref
from types import SimpleNamespace

import numpy as np
from PySide6.QtCore import QPointF, QRectF, QSettings, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QPixmap, QLinearGradient, QPainter, QPainterPath, QPen, QRadialGradient
from PySide6.QtWidgets import (QAbstractButton, QCheckBox, QComboBox, QDial, QDialog, QFrame, QGridLayout,
                               QHBoxLayout, QInputDialog, QLabel, QMenu, QMessageBox, QPushButton, QScrollArea, QVBoxLayout, QWidget)

import camera_live as cl

RATE = 48000
# name: (gain multiplier, low cut Hz, speaker cut Hz)
AMPS = {"Clean Combo": (1.0, 70, 7000), "Warm Tweed": (4.0, 90, 5000),
        "Brit Crunch": (10.0, 110, 5500), "High Gain": (35.0, 130, 4800),
        "Jazz Clean": (1.0, 60, 9000), "Chime 30": (6.0, 100, 7000), "Plexi Stack": (18.0, 90, 5200),
        "Modern Metal": (60.0, 100, 5000), "Acoustic Amp": (1.0, 80, 12000),
        "Bass Studio": (1.0, 30, 6000), "Bass Vintage Tube": (3.0, 35, 3500),
        "Bass 8x10 Rock": (8.0, 40, 4500), "Bass Modern": (14.0, 35, 7000),
        "Studio Clean": (1.0, 50, 10000), "Indie Jangle": (3.0, 140, 8000), "Hot Rod Lead": (24.0, 110, 5200),
        "Doom Stack": (45.0, 60, 3800), "Bass Jazz Clean": (1.0, 28, 8000),
        "Bass Soul Tube": (2.0, 40, 2800), "Bass Metal": (30.0, 45, 5000)}
AMP_KNOBS = ("Gain", "Bass", "Middle", "Treble", "Presence", "Master")
# in signal order: pedal name, knobs (all 0-100)
PEDALS = [("Noise Gate", ("Threshold",)), ("Compressor", ("Amount",)), ("Octaver", ("Sub", "Up", "Dry")),
          ("Auto Wah", ("Sens", "Range")), ("Boost", ("Level",)), ("Bass Driver", ("Drive", "Blend")), ("Overdrive", ("Drive", "Level")),
          ("Distortion", ("Drive", "Level")), ("Fuzz", ("Fuzz", "Level")),
          ("Bit Crusher", ("Crush", "Mix")), ("EQ", ("Low", "Mid", "High")), ("Ring Mod", ("Freq", "Mix")),
          ("Phaser", ("Depth", "Speed")), ("Flanger", ("Depth", "Speed")), ("Vibrato", ("Depth", "Speed")), ("Chorus", ("Depth", "Speed")), ("Tremolo", ("Depth", "Speed")),
          ("Delay", ("Time", "Repeats", "Mix")), ("Reverb", ("Mix", "Size")), ("Limiter", ("Ceiling",))]
PRESETS = {
    "Clean": ("Clean Combo", 40, {"Compressor": [40], "Reverb": [25, 40]}),
    "Worship Ambient": ("Clean Combo", 40, {"Compressor": [50], "Chorus": [30, 25],
                                            "Delay": [62, 45, 35], "Reverb": [45, 75]}),
    "Blues": ("Warm Tweed", 45, {"Overdrive": [35, 60], "Reverb": [20, 35]}),
    "Rock": ("Brit Crunch", 55, {"Noise Gate": [30], "Overdrive": [45, 55], "Reverb": [15, 30]}),
    "Lead Solo": ("High Gain", 60, {"Noise Gate": [40], "Delay": [42, 35, 25], "Reverb": [20, 45]}),
    "Metal Rhythm": ("Modern Metal", 60, {"Noise Gate": [55], "Boost": [30]}),
    "Classic Stack": ("Plexi Stack", 55, {"Boost": [40], "Reverb": [15, 35]}),
    "Funk Wah": ("Jazz Clean", 40, {"Compressor": [55], "Auto Wah": [60, 60]}),
    "Vintage Fuzz": ("Chime 30", 40, {"Noise Gate": [35], "Fuzz": [70, 45]}),
    "Swirl Clean": ("Jazz Clean", 40, {"Phaser": [60, 25], "Reverb": [30, 50]}),
    "Acoustic": ("Acoustic Amp", 25, {"Compressor": [35], "Reverb": [25, 50]}),
    "Bass Clean": ("Bass Studio", 30, {"Compressor": [45]}),
    "Bass Worship": ("Bass Vintage Tube", 40, {"Compressor": [55], "Reverb": [10, 35]}),
    "Bass Rock": ("Bass 8x10 Rock", 50, {"Compressor": [45], "Overdrive": [30, 60]}),
    "Bass Fuzz": ("Bass Modern", 40, {"Noise Gate": [35], "Fuzz": [55, 45]}),
    "Bass Synth Octave": ("Bass Studio", 35, {"Compressor": [50], "Octaver": [70, 0, 60], "Auto Wah": [55, 40]}),
    "Doom": ("Doom Stack", 65, {"Noise Gate": [45], "Fuzz": [60, 40], "Reverb": [20, 60]}),
    "Lo-Fi": ("Indie Jangle", 35, {"Bit Crusher": [45, 60], "Vibrato": [30, 25]}),
    "Sci-Fi": ("Studio Clean", 30, {"Ring Mod": [35, 50], "Delay": [50, 50, 35]}),
    "Hot Lead": ("Hot Rod Lead", 55, {"Noise Gate": [40], "EQ": [50, 65, 55], "Delay": [40, 30, 22]}),
    "Bass Slap": ("Bass Jazz Clean", 30, {"Compressor": [60], "EQ": [65, 35, 68], "Limiter": [70]}),
    "Bass Grit": ("Bass Soul Tube", 40, {"Bass Driver": [55, 60], "Limiter": [75]}),
    "Bass Metal": ("Bass Metal", 55, {"Noise Gate": [35], "Bass Driver": [65, 70], "Limiter": [70]}),
}


def preset(name):
    amp, gain, on = PRESETS[name]
    return {"on": True, "amp": amp, "knobs": [gain, 50, 50, 50, 50, 50],
            "pedals": {p: [p in on, list(on.get(p, [50] * len(k)))] for p, k in PEDALS}}


def fill(settings):
    """Adds pedals that settings saved by an older version do not have."""
    for name, knobs in PEDALS:
        settings["pedals"].setdefault(name, [False, [50] * len(knobs)])


def biquad(kind, freq, db=0.0, q=0.707):
    w = 2 * math.pi * freq / RATE
    c, al, A = math.cos(w), math.sin(w) / (2 * q), 10 ** (db / 40)
    if kind == "lp":
        b, a = ((1 - c) / 2, 1 - c, (1 - c) / 2), (1 + al, -2 * c, 1 - al)
    elif kind == "hp":
        b, a = ((1 + c) / 2, -1 - c, (1 + c) / 2), (1 + al, -2 * c, 1 - al)
    elif kind == "peak":
        b, a = (1 + al * A, -2 * c, 1 - al * A), (1 + al / A, -2 * c, 1 - al / A)
    else:                                               # low or high shelf
        s, r = (1 if kind == "low" else -1), 2 * math.sqrt(A) * al
        b = (A * ((A + 1) - s * (A - 1) * c + r), s * 2 * A * ((A - 1) - s * (A + 1) * c),
             A * ((A + 1) - s * (A - 1) * c - r))
        a = ((A + 1) + s * (A - 1) * c + r, s * -2 * ((A - 1) + s * (A + 1) * c),
             (A + 1) + s * (A - 1) * c - r)
    return [v / a[0] for v in b] + [a[1] / a[0], a[2] / a[0]]


def default_settings():
    return dict(preset("Clean"), on=False)


def user_presets():
    try:
        return json.loads(str(QSettings("DisplayControl", "CameraQt").value("fx_presets", "{}")))
    except ValueError:
        return {}


def keep_presets(presets):
    QSettings("DisplayControl", "CameraQt").setValue("fx_presets", json.dumps(presets))


class Rig:
    live = weakref.WeakSet()            # every channel's rig, for "reset all"

    def __init__(self, settings):
        fill(settings)
        Rig.live.add(self)
        self.settings = settings
        self.state = {}
        self.flange = np.zeros(2400, dtype="float32")       # flanger memory
        self.vib = np.zeros(2400, dtype="float32")          # vibrato memory
        self.limit = 1.0
        self.env, self.flip, self.was_up = 0.0, 1.0, False  # wah level, octave-down state
        self.line = np.zeros(RATE * 2, dtype="float32")     # delay memory
        self.past = np.zeros(2400, dtype="float32")         # chorus memory
        self.pos, self.clock, self.gate, self.comp = 0, 0, 1.0, 1.0
        self.verb = SimpleNamespace(reverb=0.0, rv_type=1, rv_time=0.5, rv_tone=0.5,
                                    _combs=None, _room=None, _tone=[0.0, 0.0])

    def filt(self, name, x, coef):
        b0, b1, b2, a1, a2 = coef
        z1, z2 = self.state.get(name, (0.0, 0.0))
        out = x.tolist()
        for i, v in enumerate(out):
            y = b0 * v + z1
            z1, z2 = b1 * v - a1 * y + z2, b2 * v - a2 * y
            out[i] = y
        self.state[name] = (z1, z2)
        return np.array(out, dtype="float32")

    def swept_delay(self, past, x, seconds):
        both = np.concatenate((past, x))
        at = len(past) + np.arange(len(x)) - seconds * RATE
        wet = np.interp(at, np.arange(len(both)), both).astype("float32")
        return wet, both[-len(past):]

    def process(self, numpy, data):
        s = self.settings
        if not s.get("on"):
            return data
        def on(name):
            enabled, values = s["pedals"][name]
            return [v / 100 for v in values] if enabled else None
        x = data.mean(axis=1).astype("float32")             # a guitar is one mono signal
        n = len(x)
        t = (self.clock + np.arange(n)) / RATE
        self.clock += n
        if v := on("Noise Gate"):
            target = 1.0 if np.abs(x).max() > 10 ** ((-70 + v[0] * 45) / 20) else 0.0
            new = max(target, self.gate * 0.8)
            x *= np.linspace(self.gate, new, n)
            self.gate = new
        if v := on("Compressor"):
            limit, peak = 0.5 - 0.4 * v[0], float(np.abs(x).max()) + 1e-9
            target = min(1.0, (limit + (peak - limit) * 0.25) / peak) if peak > limit else 1.0
            new = target if target < self.comp else self.comp + (target - self.comp) * 0.15
            x *= np.linspace(self.comp, new, n) * (1 + v[0])
            self.comp = new
        if v := on("Octaver"):
            low = self.filt("oct_in", x, biquad("lp", 250))
            up = low > 0
            rises = up & ~np.concatenate(([self.was_up], up[:-1]))
            flips = self.flip * np.where(np.cumsum(rises) % 2, -1.0, 1.0)
            if n:
                self.flip, self.was_up = float(flips[-1]), bool(up[-1])
            sub = self.filt("oct_sub", (low * flips).astype("float32"), biquad("lp", 300))
            high = self.filt("oct_up", np.abs(x), biquad("hp", 120))
            x = (x * v[2] + sub * v[0] * 1.5 + high * v[1]).astype("float32")
        if v := on("Auto Wah"):
            parts = []
            for start in range(0, n, 256):
                part = x[start:start + 256]
                self.env = max(float(np.abs(part).max()), self.env * 0.85)
                freq = 300 + min(1.0, self.env * (1 + 8 * v[0])) * (800 + 2200 * v[1])
                parts.append(self.filt("wah", part, biquad("peak", freq, 18, 3.0)) * 0.45)
            x = np.concatenate(parts) if parts else x
        if v := on("Boost"):
            x = x * 10 ** (v[0] * 18 / 20)
        if v := on("Bass Driver"):                            # keeps the clean lows, dirties the rest
            lows = self.filt("bd_low", x, biquad("lp", 200))
            dirt = np.tanh(self.filt("bd_high", x, biquad("hp", 200)) * (2 + v[0] * 40)) * 0.4
            x = (x * (1 - v[1]) + (lows + dirt) * v[1]).astype("float32")
        if v := on("Overdrive"):
            x = np.tanh(x * (1 + v[0] * 20)) * v[1] * 0.8
        if v := on("Distortion"):
            x = np.clip(x * (3 + v[0] * 60), -0.7, 0.7) * v[1]
        if v := on("Fuzz"):
            shaped = np.tanh(x * (5 + v[0] * 150) + 0.3) - math.tanh(0.3)
            x = self.filt("fuzz", shaped, biquad("hp", 40)) * v[1] * 0.6
        if v := on("Bit Crusher"):
            step = 1 + int(v[0] * 11)                        # hold samples, then use fewer levels
            levels = 2 ** (10 - int(v[0] * 7))
            held = x[np.arange(n) // step * step]
            x = (x * (1 - v[1]) + np.round(held * levels) / levels * v[1]).astype("float32")
        mult, low, speaker = AMPS[s["amp"]]
        gain, bass, mid, treble, presence, master = (k / 100 for k in s["knobs"])
        x = self.filt("hp", x, biquad("hp", low))
        drive = 1 + gain * gain * mult * 4
        x = np.tanh(x * drive) / math.sqrt(drive) * 1.2
        for name, kind, freq, knob in (("bass", "low", 150, bass), ("mid", "peak", 750, mid),
                                       ("treble", "high", 2500, treble), ("presence", "peak", 4000, presence)):
            x = self.filt(name, x, biquad(kind, freq, (knob - 0.5) * 24))
        x = self.filt("cab1", x, biquad("lp", speaker))
        x = self.filt("cab2", x, biquad("lp", speaker)) * master * 2
        if v := on("EQ"):
            for name, kind, freq, level in (("eq_l", "low", 100, v[0]), ("eq_m", "peak", 800, v[1]),
                                            ("eq_h", "high", 3200, v[2])):
                x = self.filt(name, x, biquad(kind, freq, (level - 0.5) * 30))
        if v := on("Ring Mod"):
            x = (x * (1 - v[1] + v[1] * np.sin(2 * math.pi * (30 + 1200 * v[0]) * t))).astype("float32")
        if v := on("Phaser"):
            parts = []
            for start in range(0, n, 256):
                part = x[start:start + 256]
                sweep = 2 ** (2 * v[0] * math.sin(2 * math.pi * (0.1 + 2 * v[1]) * t[start]))
                part = self.filt("ph1", part, biquad("peak", 500 * sweep, -18, 1.2))
                parts.append(self.filt("ph2", part, biquad("peak", 1800 * sweep, -18, 1.2)))
            x = np.concatenate(parts) if parts else x
        if v := on("Flanger"):
            seconds = 0.003 + 0.0025 * v[0] * np.sin(2 * math.pi * (0.05 + v[1]) * t)
            wet, self.flange = self.swept_delay(self.flange, x, seconds)
            x = (x + wet) * 0.6
        if v := on("Vibrato"):
            seconds = 0.006 + 0.004 * v[0] * np.sin(2 * math.pi * (1 + 6 * v[1]) * t)
            x, self.vib = self.swept_delay(self.vib, x, seconds)
        if v := on("Chorus"):
            seconds = 0.012 + 0.006 * v[0] * np.sin(2 * math.pi * (0.2 + 3 * v[1]) * t)
            wet, self.past = self.swept_delay(self.past, x, seconds)
            x = (x + wet) * 0.6
        if v := on("Tremolo"):
            x *= 1 - v[0] * 0.5 * (1 + np.sin(2 * math.pi * (1 + 9 * v[1]) * t))
        if v := on("Delay"):
            size = len(self.line)
            back = int(RATE * (0.08 + 0.92 * v[0]))
            echo = self.line[(self.pos + np.arange(n) - back) % size]
            self.line[(self.pos + np.arange(n)) % size] = x + echo * v[1] * 0.85
            self.pos = (self.pos + n) % size
            x = x + echo * v[2]
        out = np.column_stack((x, x)).astype("float32")
        if v := on("Reverb"):
            self.verb.reverb, self.verb.rv_time = v[0], v[1]
            out = cl.Channel.apply_reverb(self.verb, np, out)
        if (v := on("Limiter")) and n:
            top, peak = 0.15 + 0.83 * v[0], float(np.abs(out).max()) + 1e-9
            target = min(1.0, top / peak)
            self.limit = target if target < self.limit else self.limit + (target - self.limit) * 0.1
            out = np.clip(out * self.limit, -top, top).astype("float32")
        return np.clip(out, -1.0, 1.0)


COLORS = {"Noise Gate": "#4b5563", "Compressor": "#14344f", "Octaver": "#7c2d12", "Auto Wah": "#3f6212",
          "Boost": "#d4d4d8", "Overdrive": "#15803d", "Distortion": "#ea580c", "Fuzz": "#b91c1c",
          "Phaser": "#f59e0b", "Flanger": "#6d28d9", "Chorus": "#76b5e4", "Tremolo": "#db2777",
          "Bass Driver": "#1e293b", "Bit Crusher": "#365314", "EQ": "#505258", "Ring Mod": "#831843",
          "Vibrato": "#0e7490", "Limiter": "#e5e7eb", "Delay": "#a8673a", "Reverb": "#62c2b0"}


# name color where it differs from the knob labels
TITLES = {"Compressor": "#f5a04a", "EQ": "#b99cff"}


def text(p, rect, value, size, color, align=Qt.AlignCenter):
    font = QFont(p.font())
    font.setPixelSize(size)
    font.setBold(True)
    p.setFont(font)
    p.setPen(QColor(color))
    p.drawText(rect, align, value)


def disc(p, center, radius, top, bottom):
    """Circle lit from the upper left."""
    shade = QLinearGradient(center - QPointF(radius, radius), center + QPointF(radius, radius))
    shade.setColorAt(0, QColor(top))
    shade.setColorAt(1, QColor(bottom))
    p.setPen(Qt.NoPen)
    p.setBrush(shade)
    p.drawEllipse(center, radius, radius)


def glow(p, center, radius, color):
    halo = QRadialGradient(center, radius)
    inner, outer = QColor(color), QColor(color)
    inner.setAlpha(190)
    outer.setAlpha(0)
    halo.setColorAt(0, inner)
    halo.setColorAt(1, outer)
    p.setPen(Qt.NoPen)
    p.setBrush(halo)
    p.drawEllipse(center, radius, radius)


class Knob(QDial):
    """Ridged knob: drag up or down, or use the mouse wheel. The value shows while dragging."""

    def __init__(self, name, ink="white", size=50):
        super().__init__()
        self.name, self.ink, self.grab, self.size_px = name, ink, None, size
        self.setRange(0, 100)
        self.setFixedSize(max(70, size + 14), size + 28)
        self.valueChanged.connect(lambda v: self.setToolTip(f"{name}: {v}%"))

    def mousePressEvent(self, e):
        self.grab = (e.position().y(), self.value())
        self.update()

    def mouseMoveEvent(self, e):
        if self.grab:
            self.setValue(round(self.grab[1] + (self.grab[0] - e.position().y()) * 0.7))

    def mouseReleaseEvent(self, e):
        self.grab = None
        self.update()

    cache = {}

    def paintEvent(self, _):
        r = self.size_px / 2
        c = QPointF(self.width() / 2, r + 3)
        ratio = self.devicePixelRatioF()
        key = (self.width(), self.height(), ratio)
        if key not in Knob.cache:
            image = QPixmap(round(self.width() * ratio), round(self.height() * ratio))
            image.setDevicePixelRatio(ratio)
            image.fill(Qt.transparent)
            self.draw_body(image, c, r)
            Knob.cache[key] = image
        p = QPainter(self)
        p.drawPixmap(0, 0, Knob.cache[key])
        p.setRenderHint(QPainter.Antialiasing)
        a = math.radians(-135 + 2.7 * self.value())
        way = QPointF(math.sin(a), -math.cos(a))
        p.setPen(QPen(QColor("#f4f4f5"), 2.6, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(c + way * (r * 0.2), c + way * (r * 0.86))
        label = f"{self.value()}%" if self.grab else self.name.upper()
        text(p, QRectF(0, self.size_px + 9, self.width(), 14), label, 10, self.ink)

    def draw_body(self, image, c, r):
        p = QPainter(image)
        p.setFont(self.font())
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(0, 0, 0, 100))
        p.drawEllipse(c + QPointF(3, 5), r, r)
        disc(p, c, r, "#4a4b50", "#050506")
        for i in range(36):                                   # ridges around the edge
            a = math.radians(i * 10)
            way = QPointF(math.cos(a), math.sin(a))
            p.setPen(QPen(QColor(255, 255, 255, 45), 1.4))
            p.drawLine(c + way * (r * 0.8), c + way * (r * 0.98))
        disc(p, c, r * 0.74, "#0c0c0e", "#55565c")
        disc(p, c, r * 0.66, "#3c3d42", "#111214")
        p.end()


class Pedal(QAbstractButton):
    """Stomp box in a rack slot. Only the switch at the bottom turns it on or off."""
    BODY = QRectF(8, 24, 170, 264)

    def __init__(self, name, knobs):
        super().__init__()
        self.name, self.color = name, QColor(COLORS[name])
        self.ink = "#14181c" if self.color.lightness() > 135 else "#f1f5f9"
        self.setCheckable(True)
        self.setAttribute(Qt.WA_OpaquePaintEvent)
        self.setFixedSize(186, 312)
        self.knobs = []
        for i, label in enumerate(knobs):
            knob = Knob(label, self.ink, 66 if len(knobs) == 1 else 50)
            knob.setParent(self)
            alone = i == len(knobs) - 1 and len(knobs) % 2
            x = 93 - knob.width() // 2 if alone else 20 + 76 * (i % 2)
            knob.move(x, 66 + 82 * (i // 2))
            self.knobs.append(knob)

    def switch(self):
        return QRectF(62, 242, 62, 28)

    def hitButton(self, pos):
        return self.switch().contains(QPointF(pos))

    def texture(self, p):
        rnd = random.Random(self.name)                        # same pattern on every repaint
        body = self.BODY
        def spot():
            return QPointF(body.left() + rnd.random() * body.width(), body.top() + rnd.random() * body.height())
        for _ in range(1100):                                 # powder coat grain
            p.setPen(QPen(QColor(255, 255, 255, 28) if rnd.random() < 0.5 else QColor(0, 0, 0, 38), 1.3))
            p.drawPoint(spot())
        if self.name == "Delay":                              # worn, cracked copper
            for _ in range(26):
                glow(p, spot(), rnd.uniform(8, 30), rnd.choice(("#4a2412", "#d99a5b", "#6b3a1c")))
            for _ in range(16):
                at = spot()
                for _ in range(7):
                    to = at + QPointF(rnd.uniform(-14, 14), rnd.uniform(-14, 14))
                    p.setPen(QPen(QColor(55, 25, 10, 150), 0.9))
                    p.drawLine(at, to)
                    at = to
        if self.name == "EQ":                                 # brushed metal
            for y in range(int(body.top()), int(body.bottom()), 2):
                p.setPen(QPen(QColor(255, 255, 255, rnd.randint(5, 40)), 1))
                p.drawLine(QPointF(body.left(), y), QPointF(body.right(), y))

    cache = {}

    def chassis(self):
        """Rails, jacks and textured body: drawn once per pedal, so scrolling stays smooth."""
        ratio = self.devicePixelRatioF()
        key = (self.name, ratio)
        if key in Pedal.cache:
            return Pedal.cache[key]
        image = Pedal.cache[key] = QPixmap(round(186 * ratio), round(312 * ratio))
        image.setDevicePixelRatio(ratio)
        p = QPainter(image)
        p.setFont(self.font())
        p.setRenderHint(QPainter.Antialiasing)
        body = self.BODY
        p.fillRect(self.rect(), QColor("#1a1b1e"))
        for y in (0, 292):                                    # rack rails and screws
            rail = QLinearGradient(0, y, 0, y + 20)
            rail.setColorAt(0, QColor("#4a4c52"))
            rail.setColorAt(1, QColor("#17181b"))
            p.fillRect(QRectF(0, y, 186, 20), rail)
            for x in (14, 172):
                disc(p, QPointF(x, y + 10), 6, "#b9bcc2", "#2b2d31")
                p.setPen(QPen(QColor("#111111"), 1.6))
                p.drawLine(QPointF(x - 3, y + 7), QPointF(x + 3, y + 13))
        for x in (0, 176):                                    # side jacks
            jack = QLinearGradient(0, 140, 0, 172)
            for stop, color in ((0, "#3f4146"), (0.4, "#e4e6ea"), (1, "#303236")):
                jack.setColorAt(stop, QColor(color))
            p.setPen(QPen(QColor("#101113"), 1))
            p.setBrush(jack)
            p.drawRoundedRect(QRectF(x, 140, 10, 32), 3, 3)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(0, 0, 0, 140))
        p.drawRoundedRect(body.translated(3, 4), 13, 13)
        shade = QLinearGradient(body.topLeft(), body.bottomRight())
        shade.setColorAt(0, self.color.lighter(122))
        shade.setColorAt(0.45, self.color)
        shade.setColorAt(1, self.color.darker(128))
        p.setBrush(shade)
        p.drawRoundedRect(body, 13, 13)
        clip = QPainterPath()
        clip.addRoundedRect(body, 13, 13)
        p.save()
        p.setClipPath(clip)
        self.texture(p)
        p.restore()
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(255, 255, 255, 60), 1.5))        # bevel
        p.drawRoundedRect(body.adjusted(2, 2, -2, -2), 11, 11)
        p.setPen(QPen(QColor("#0b0b0c"), 2))
        p.drawRoundedRect(body, 13, 13)
        text(p, QRectF(20, 34, 128, 22), self.name.upper(), 14, TITLES.get(self.name, self.ink),
             Qt.AlignLeft | Qt.AlignVCenter)
        p.end()
        return image

    def paintEvent(self, _):
        p = QPainter(self)
        p.drawPixmap(0, 0, self.chassis())
        p.setRenderHint(QPainter.Antialiasing)
        on = self.isChecked()
        light = self.color.lighter(170) if self.color.saturation() > 90 else QColor("#c4a1ff")
        if self.name in ("Compressor", "Delay"):
            light = QColor("#ffc23d")
        if self.name in ("Chorus", "Reverb"):
            light = QColor("#38bdf8" if self.name == "Chorus" else "#34d399")
        lamp = QPointF(160, 45)
        if on:
            glow(p, lamp, 15, light)
        disc(p, lamp, 6, "#ffffff" if on else "#777a80", light if on else "#26272a")
        track = self.switch()
        if on:
            glow(p, QPointF(track.left() + 16, track.center().y()), 34, light)
        p.setPen(QPen(QColor(0, 0, 0, 170), 2))
        p.setBrush(light if on else QColor("#141518"))
        p.drawRoundedRect(track, 14, 14)
        lever = QRectF(track.left() + (24 if on else 2), track.top() + 2, 36, 24)
        cap = QLinearGradient(lever.topLeft(), lever.bottomLeft())
        cap.setColorAt(0, QColor("#ffffff"))
        cap.setColorAt(1, QColor("#b4b6bb"))
        p.setPen(Qt.NoPen)
        p.setBrush(cap)
        p.drawRoundedRect(lever, 12, 12)


def sample_phrase(bass):
    """A short original riff to hear a sound with, then silence so echoes can ring out."""
    from test_band import string            # imported here because test_band imports this file
    rnd, step = np.random.default_rng(3), RATE // 4
    notes = ((28, 28, 40, 31, 33, 33, 35, 31) if bass else
             ((45, 52, 57), (45, 52, 57), 64, 67, (43, 50, 55), 62, 64, (40, 47, 52)))
    out = np.zeros(step * 16 + RATE * 2, dtype="float32")
    for i, note in enumerate(notes * 2):
        for n in note if isinstance(note, tuple) else (note,):
            sound = string(n, step * 2, rnd) * np.linspace(1, 0, step * 2) * (0.5 if bass else 0.25)
            room = out[i * step:i * step + len(sound)]
            room += sound[:len(room)].astype("float32")
    return out


class RigDialog(QDialog):
    live = weakref.WeakSet()

    def __init__(self, parent, title, rig):
        super().__init__(parent)
        RigDialog.live.add(self)
        self.setWindowTitle(f"Guitar / Bass FX - {title}")
        self.rig = rig
        self.setWindowFlags(Qt.Window | Qt.WindowMinMaxButtonsHint | Qt.WindowCloseButtonHint)
        self.row = None
        root = QVBoxLayout(self)
        top = QHBoxLayout()
        root.addLayout(top)
        self.power = QCheckBox("Guitar / Bass FX ON")
        self.amp = QComboBox()
        self.amp.addItems(AMPS)
        presets = self.presets = QComboBox()
        self.list_presets()
        save = QPushButton("Save preset", autoDefault=False)
        save.clicked.connect(lambda _=False: self.save_preset())
        remove = QPushButton("Delete preset", autoDefault=False)
        remove.clicked.connect(self.delete_preset)
        self.add = QPushButton("+ Add pedal", autoDefault=False)
        self.add.clicked.connect(self.add_menu)
        for widget in (self.power, QLabel("Preset"), presets, save, remove, QLabel("Amp"), self.amp, self.add):
            top.addWidget(widget)
        default = QPushButton("Default")
        default.setToolTip("Put the effects back to how they were at the start")
        default.clicked.connect(self.ask_default)
        self.full = QPushButton("Full screen (F11)")
        self.full.setAutoDefault(False)
        self.full.clicked.connect(self.toggle_full)
        top.addWidget(self.full)
        top.addStretch(1)
        top.addWidget(default)
        head = QFrame(objectName="amp")
        row = QHBoxLayout(head)
        row.addWidget(QLabel("AMPLIFIER", objectName="brand"))
        row.addStretch(1)
        self.knobs = [Knob(name) for name in AMP_KNOBS]
        for knob in self.knobs:
            row.addWidget(knob)
        root.addWidget(head)
        row = QHBoxLayout()
        row.setSpacing(0)                                   # rack slots touch each other
        row.setAlignment(Qt.AlignLeft | Qt.AlignTop)
        self.row = row
        board = QWidget()
        board.setObjectName("board")
        board.setLayout(row)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(board)
        scroll.verticalScrollBar().setSingleStep(40)
        root.addWidget(scroll, 1)
        self.pedals = {}
        for i, (name, knobs) in enumerate(PEDALS):
            box = Pedal(name, knobs)
            self.pedals[name] = (box, box.knobs)
            box.setContextMenuPolicy(Qt.CustomContextMenu)
            box.customContextMenuRequested.connect(lambda pos, n=name: self.pedal_menu(n, pos))
            box.setToolTip("Right-click to remove from the board")
            row.addWidget(box)
        self.setStyleSheet(
            "QDialog,QScrollArea,QWidget#board{background:#0d0f12} QScrollArea{border:none}"
            "QLabel,QCheckBox{color:#e5e7eb}"
            "QFrame#amp{background:#1f1d1b;border:3px solid #a8894f;border-radius:12px}"
            "QLabel#brand{color:#d6b36a;font-size:22px;font-weight:bold;border:none}")
        bar = QHBoxLayout()
        root.insertLayout(1, bar)
        self.test = QPushButton("▶ Test Sound", autoDefault=False)
        self.test.clicked.connect(lambda _=False: self.test_sound())
        self.test_all = QPushButton("▶ Play all my presets", autoDefault=False)
        self.test_all.clicked.connect(lambda _=False: self.test_sound(every=True))
        self.now = QLabel("Plays on your computer's speakers or earphones. Do not use while live.")
        for widget in (self.test, self.test_all, self.now):
            bar.addWidget(widget)
        bar.addStretch(1)
        self.stop_flag, self.player_thread, self.playing_name, self.failed = threading.Event(), None, "", ""
        self.watch = QTimer(self)
        self.watch.timeout.connect(self.show_playing)
        self.finished.connect(lambda _: self.stop_flag.set())
        self.resize(1150, 600)
        self.load()
        presets.textActivated.connect(self.choose_preset)
        self.power.toggled.connect(self.store)
        self.amp.currentTextChanged.connect(self.store)
        for box, sliders in self.pedals.values():
            box.toggled.connect(self.store)
            for slider in sliders:
                slider.valueChanged.connect(self.store)
        for slider in self.knobs:
            slider.valueChanged.connect(self.store)

    def toggle_full(self):
        full = not self.isFullScreen()
        self.showFullScreen() if full else self.showNormal()
        self.full.setText("Exit full screen (Esc)" if full else "Full screen (F11)")

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_F11 or (event.key() == Qt.Key_Escape and self.isFullScreen()):
            self.toggle_full()
        else:
            super().keyPressEvent(event)

    def test_sound(self, every=False):
        if self.player_thread and self.player_thread.is_alive():     # a second press stops it
            self.stop_flag.set()
            return
        sounds = list(user_presets().items()) if every else [("this sound", self.rig.settings)]
        if not sounds:
            self.now.setText("You have no saved presets yet. Press Save preset first.")
            return
        jobs = []
        for name, settings in sounds:       # copies, so testing never changes the channel
            copy = dict(json.loads(json.dumps(settings)), on=True)
            jobs.append((name, Rig(copy), sample_phrase(copy["amp"].startswith("Bass"))))
        self.stop_flag.clear()
        self.failed = ""
        self.player_thread = threading.Thread(target=self.play_jobs, args=(jobs,), daemon=True)
        self.player_thread.start()
        self.watch.start(100)

    def play_jobs(self, jobs):
        try:
            import soundcard
            cl.com_init()
            with soundcard.default_speaker().player(samplerate=RATE, channels=2, blocksize=3840) as player:
                for name, rig, phrase in jobs:
                    self.playing_name = name
                    for at in range(0, len(phrase), 960):
                        if self.stop_flag.is_set():
                            return
                        block = phrase[at:at + 960]
                        player.play(rig.process(np, np.column_stack((block, block))) * 0.7)
        except Exception as e:
            self.failed = f"Sound failed: {e}"

    def show_playing(self):
        busy = self.player_thread.is_alive()
        self.test.setText("■ Stop" if busy else "▶ Test Sound")
        self.test_all.setEnabled(not busy)
        self.now.setText(f"Playing {self.playing_name}" if busy else self.failed or "Finished.")
        if not busy:
            self.watch.stop()

    def list_presets(self, current=None):
        self.presets.clear()
        self.presets.addItems(["Choose a preset…", *PRESETS])
        for name in user_presets():
            self.presets.addItem(f"★ {name}", name)         # your own presets
        if current:
            self.presets.setCurrentText(f"★ {current}")

    def choose_preset(self, label):
        name = self.presets.currentData()
        if name and name in user_presets():
            self.apply(json.loads(json.dumps(user_presets()[name])))
        elif label in PRESETS:
            self.apply(preset(label))

    def save_preset(self, name=None):
        if not name:
            name, ok = QInputDialog.getText(self, "Save preset", "Name of your sound:")
            name = name.strip()
            if not (ok and name):
                return
            if name in user_presets() and QMessageBox.question(
                    self, "Save preset", f"Replace {name}?") != QMessageBox.Yes:
                return
        saved = user_presets()
        saved[name] = json.loads(json.dumps(self.rig.settings))
        keep_presets(saved)
        self.list_presets(name)

    def delete_preset(self):
        saved, name = user_presets(), self.presets.currentData()
        if name not in saved:
            QMessageBox.information(self, "Delete preset", "First choose one of your ★ presets in the list.")
            return
        if QMessageBox.question(self, "Delete preset", f"Delete {name}?") == QMessageBox.Yes:
            del saved[name]
            keep_presets(saved)
            self.list_presets()

    def add_menu(self):
        menu = QMenu(self)
        for name, (box, _sliders) in self.pedals.items():
            if box.isHidden():
                menu.addAction(name)
        if chosen := menu.exec(self.add.mapToGlobal(self.add.rect().bottomLeft())):
            self.add_pedal(chosen.text())

    def add_pedal(self, name):
        s = self.rig.settings
        s["board"] = [*s.get("board", []), name]
        s["pedals"][name][0] = True
        self.load()

    def pedal_menu(self, name, pos):
        menu = QMenu(self)
        menu.addAction(f"Remove {name}")
        if menu.exec(self.pedals[name][0].mapToGlobal(pos)):
            self.remove_pedal(name)

    def remove_pedal(self, name):
        s = self.rig.settings
        s["board"] = [n for n in s.get("board", []) if n != name]
        s["pedals"][name][0] = False
        self.load()

    def ask_default(self):
        box = QMessageBox(QMessageBox.Question, "Default effects",
                          "Reset your effect settings to default? This cannot be undone.", parent=self)
        one = box.addButton("This channel", QMessageBox.AcceptRole)
        every = box.addButton("All channels", QMessageBox.DestructiveRole)
        box.setDefaultButton(box.addButton(QMessageBox.Cancel))
        box.exec()
        if box.clickedButton() in (one, every):
            self.reset(box.clickedButton() is every)

    def reset(self, every=False):
        for rig in list(Rig.live) if every else [self.rig]:
            rig.settings.pop("board", None)
            rig.settings.update(default_settings())
        for dialog in list(RigDialog.live):       # so an open window does not save old values again
            dialog.load()

    def load(self):
        s = self.rig.settings
        fill(s)
        widgets = [self.power, self.amp, *self.knobs]
        for box, sliders in self.pedals.values():
            widgets += [box, *sliders]
        for w in widgets:
            w.blockSignals(True)
        self.power.setChecked(s["on"])
        self.amp.setCurrentText(s["amp"])
        for slider, value in zip(self.knobs, s["knobs"]):
            slider.setValue(value)
        s["board"] = [n for n, _k in PEDALS if s["pedals"][n][0] or n in s.get("board", [])]
        for name, (box, sliders) in self.pedals.items():
            box.setVisible(name in s["board"])
            box.setChecked(s["pedals"][name][0])
            for slider, value in zip(sliders, s["pedals"][name][1]):
                slider.setValue(value)
        for w in widgets:
            w.blockSignals(False)

    def apply(self, settings):
        self.rig.settings.pop("board", None)
        self.rig.settings.update(settings)
        self.load()

    def store(self, *_):
        self.rig.settings.update(
            on=self.power.isChecked(), amp=self.amp.currentText(), knobs=[k.value() for k in self.knobs],
            pedals={n: [b.isChecked(), [x.value() for x in xs]] for n, (b, xs) in self.pedals.items()})
