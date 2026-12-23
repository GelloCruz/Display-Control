"""Timer looks, drawn on a Tk canvas. Used by the control window preview and the display windows."""
import math
import tkinter as tk
from tkinter import font as tkfont

STYLES = ("Classic digital", "Circle ring", "Analog clock", "Flip clock", "Progress bar",
          "Neon glow", "Pulse", "Hourglass", "Water fill",
          "LED digital", "Dot ring", "Rainbow ring", "Radar sweep", "Battery", "Starfield", "Equalizer")
EFFECTS = ("Flash numbers", "Static red", "Slow fade", "Red screen", "Flashing screen", "Blinking border",
           "Shake", "Time's up message", "Count up with + sign")
SEGMENTS = dict(zip("0123456789", ("abcdef", "bc", "abged", "abgcd", "fgbc", "afgcd", "afgedc", "abc",
                                   "abcdefg", "abfgcd")))
COLORS = {"White": "#ffffff", "Theme color": None, "Gold": "#ffd400", "Green": "#3ddc84",
          "Cyan": "#33d6ff", "Pink": "#ff5fa2", "Orange": "#ff8a3d",
          "Purple": "#b388ff", "Lime": "#c6ff3d", "Sky blue": "#8fb0ff"}
ALERT = "#ff4d4f"


def shade(color, amount):
    """The colour dimmed towards black."""
    return "#" + "".join(f"{int(int(color[i:i + 2], 16) * amount):02x}" for i in (1, 3, 5))


class TimerFace(tk.Canvas):
    def __init__(self, parent, family, **kw):
        super().__init__(parent, bg="black", highlightthickness=0, bd=0, **kw)
        self.family, self.key = family, None
        self.measure = tkfont.Font(family=family, size=-100)

    def size_for(self, text, width, height):
        tw = max(1, self.measure.measure(text))
        th = max(1, self.measure.metrics("linespace"))
        return -max(8, int(100 * min(width / tw, height / th)))

    def words(self, x, y, text, width, height, color):
        self.create_text(x, y, text=text, fill=color, font=(self.family, self.size_for(text, width, height)))

    def arc_ring(self, x, y, r, thick, fraction, color):
        box = (x - r, y - r, x + r, y + r)
        self.create_oval(box, outline=shade(color, 0.18), width=thick)
        if fraction > 0:
            self.create_arc(box, start=90, extent=-min(359.9, 360 * fraction), style="arc", outline=color, width=thick)

    def led(self, text, width, height, color):
        """Seven-segment digits, like a sports scoreboard."""
        units = sum(0.35 if ch in ":+-" else 0.78 for ch in text)
        unit = min(width * 0.92 / units, height * 0.75 / 1.25)
        x, top = (width - units * unit) / 2, height / 2 - unit * 0.6
        a, b, m = unit * 0.6, unit * 1.2, unit * 0.11
        lines = dict(a=(0, 0, a, 0), b=(a, 0, a, b / 2), c=(a, b / 2, a, b), d=(0, b, a, b),
                     e=(0, b / 2, 0, b), f=(0, 0, 0, b / 2), g=(0, b / 2, a, b / 2))
        for ch in text:
            if ch == ":":
                for y in (b * 0.3, b * 0.7):
                    self.create_oval(x + m * 0.6, top + y - m / 2, x + m * 1.6, top + y + m / 2, fill=color, width=0)
            elif ch in "+-":
                self.create_line(x, top + b / 2, x + m * 2, top + b / 2, fill=color, width=m * 0.6)
                if ch == "+":
                    self.create_line(x + m, top + b / 2 - m, x + m, top + b / 2 + m, fill=color, width=m * 0.6)
            else:
                for name, (x1, y1, x2, y2) in lines.items():
                    lit = name in SEGMENTS.get(ch, "")
                    self.create_line(x + x1, top + y1, x + x2, top + y2, width=m, capstyle="round",
                                     fill=color if lit else shade(color, 0.1))
            x += unit * (0.35 if ch in ":+-" else 0.78)

    def show(self, style, text, left, total, color, done, now, effect=EFFECTS[0]):
        w, h = self.winfo_width(), self.winfo_height()
        if w < 20 or h < 20:
            return
        left = max(0.0, left)
        part = min(1.0, left / total) if total else 0.0
        if done or (total > 20 and left <= 10):
            color = ALERT
        beat = int(now * 2) % 2 == 1
        flash = done and effect == "Flash numbers" and beat
        back = "black"
        if done:
            if effect == "Slow fade":
                color = shade(ALERT, 0.65 + 0.35 * math.sin(now * 2.5))
            elif effect == "Red screen" or (effect == "Flashing screen" and beat):
                back, color = "#c4161c", "#ffffff"
        moving = style in ("Analog clock", "Pulse", "Hourglass", "Water fill", "Circle ring", "Progress bar",
                           "Radar sweep", "Starfield", "Equalizer", "Rainbow ring")
        key = (style, effect, text, color, back, flash, done, w, h,
               int(now * 20) if moving or (done and effect in ("Blinking border", "Shake")) else 0)
        if key == self.key:
            return                                  # nothing changed: do not redraw
        self.key = key
        # Keep the animated media background on the canvas. Timer graphics are
        # redrawn on each animation tick, but deleting every item also removes
        # the video image and forces it to be recreated on the next draw. That
        # causes visible flicker on large external-display canvases.
        for item in self.find_all():
            if "movingbg" not in self.gettags(item):
                self.delete(item)
        self.config(bg=back)
        x, y, r = w / 2, h / 2, min(w, h) * 0.44
        ink = back if flash else color
        if done and effect == "Time's up message":
            self.words(x, y, "TIME'S UP", w * 0.92, h * 0.7, color)
            return
        self.paint(style, text, left, part, color, ink, done, now, w, h, x, y, r)
        if done and effect == "Blinking border" and beat:
            edge = max(6, min(w, h) * 0.06)
            self.create_rectangle(edge / 2, edge / 2, w - edge / 2, h - edge / 2, outline=ALERT, width=edge)
        if done and effect == "Shake":
            self.move("all", math.sin(now * 38) * w * 0.012, 0)

    def paint(self, style, text, left, part, color, ink, done, now, w, h, x, y, r):
        white = color if done else "#ffffff"
        if style == "Circle ring":
            self.arc_ring(x, y, r, max(4, r * 0.11), part, color)
            self.words(x, y, text, r * 1.45, r * 0.8, ink)
        elif style == "Analog clock":
            r = min(w * 0.45, h * 0.37)
            y = h * 0.40
            self.arc_ring(x, y, r, max(3, r * 0.05), part, color)
            for i in range(60):
                a, inner = math.radians(i * 6), 0.80 if i % 5 == 0 else 0.88
                self.create_line(x + math.sin(a) * r * inner, y - math.cos(a) * r * inner,
                                 x + math.sin(a) * r * 0.93, y - math.cos(a) * r * 0.93,
                                 fill=color if i % 5 == 0 else shade(color, 0.4), width=max(1, r * 0.012))
            for turns, length, thick, tint in ((left / 43200, 0.45, 0.06, color), (left / 3600, 0.66, 0.04, color),
                                               (left / 60, 0.76, 0.015, ALERT)):
                a = turns % 1 * math.tau
                self.create_line(x, y, x + math.sin(a) * r * length, y - math.cos(a) * r * length,
                                 fill=tint, width=max(2, r * thick), capstyle="round")
            self.create_oval(x - r * 0.05, y - r * 0.05, x + r * 0.05, y + r * 0.05, fill=color, width=0)
            self.words(x, h * 0.88, text, w * 0.9, h * 0.18, ink)
        elif style == "Flip clock":
            gap = 0.12
            units = sum(0.35 if c == ":" else 0.72 + gap for c in text)
            unit = min(w * 0.94 / units, h * 0.8 / 1.15)
            cx, top, bottom = x - units * unit / 2, y - unit * 0.575, y + unit * 0.575
            for c in text:
                step = unit * (0.35 if c == ":" else 0.72 + gap)
                if c != ":":
                    a, b = cx + unit * gap / 2, cx + step - unit * gap / 2
                    self.create_rectangle(a, top, b, y, fill="#2a2c33", width=0)
                    self.create_rectangle(a, y, b, bottom, fill="#1d1f25", width=0)
                self.words(cx + step / 2, y, c, unit * 0.62, unit * 1.05, ink)
                if c != ":":
                    self.create_line(a, y, b, y, fill="black", width=max(1, unit * 0.025))
                cx += step
        elif style == "Progress bar":
            self.words(x, h * 0.42, text, w * 0.9, h * 0.68, ink)
            thick = max(6, h * 0.07)
            a, b, bar = w * 0.07, w * 0.93, h * 0.85
            self.create_line(a, bar, b, bar, width=thick, capstyle="round", fill=shade(color, 0.18))
            if part > 0:
                self.create_line(a, bar, a + (b - a) * part, bar, width=thick, capstyle="round", fill=color)
        elif style == "Neon glow":
            size = self.size_for(text, w * 0.86, h * 0.8)
            for spread, amount in ((0.045, 0.16), (0.028, 0.28), (0.014, 0.5)):
                d = max(1, -size * spread)
                for i in range(12):
                    a = i * math.tau / 12
                    self.create_text(x + math.cos(a) * d, y + math.sin(a) * d, text=text,
                                     fill=shade(color, amount), font=(self.family, size))
            self.create_text(x, y, text=text, fill="black" if ink != color else white, font=(self.family, size))
        elif style == "Pulse":
            for i in range(3):
                beat = (now * 0.6 + i / 3) % 1
                rr = r * (0.86 + beat * 0.27)
                self.create_oval(x - rr, y - rr, x + rr, y + rr, width=max(2, r * 0.035),
                                 outline=shade(color, (1 - beat) * 0.7))
            self.words(x, y, text, r * 1.45, r * 0.8, ink)
        elif style == "Hourglass":
            half, wide, cx = h * 0.40, min(w * 0.13, h * 0.26), w * 0.18
            self.create_polygon(cx - wide * part, y - half * part, cx + wide * part, y - half * part, cx, y,
                                fill=color)                                        # sand still to fall
            gone = 1 - part
            if gone > 0:
                top = 1 - gone
                self.create_polygon(cx - wide, y + half, cx + wide, y + half, cx + wide * top, y + half - half * gone,
                                    cx - wide * top, y + half - half * gone, fill=color)
            if 0 < part < 1:
                self.create_line(cx, y, cx, y + half * part, fill=color, width=2, dash=(4, 4),
                                 dashoffset=int(-now * 30) % 8)
            self.create_polygon(cx - wide, y - half, cx + wide, y - half, cx, y, cx + wide, y + half,
                                cx - wide, y + half, cx, y, outline="#c9ccd4", fill="", width=3)
            self.words(w * 0.62, y, text, w * 0.66, h * 0.7, ink)
        elif style == "Water fill":
            level = h - h * part
            for speed, lift, amount in ((2.2, 1.0, 0.28), (-1.6, 0.6, 0.45)):
                wave = min(12, h * 0.04) * lift
                points = [0, h]
                for i in range(41):
                    points += [w * i / 40, level + math.sin(i / 40 * math.tau * 2 + now * speed) * wave]
                self.create_polygon(points + [w, h], fill=shade(color, amount), width=0)
            self.words(x, y, text, w * 0.9, h * 0.75, "black" if ink != color else white)
        elif style == "LED digital":
            self.led(text, w, h, shade(color, 0.1) if ink != color else color)
        elif style == "Dot ring":
            d = r * 0.055
            for i in range(60):
                a = math.radians(i * 6)
                cx, cy = x + math.sin(a) * r, y - math.cos(a) * r
                self.create_oval(cx - d, cy - d, cx + d, cy + d, width=0,
                                 fill=color if i < part * 60 else shade(color, 0.15))
            self.words(x, y, text, r * 1.4, r * 0.8, ink)
        elif style == "Rainbow ring":
            hues = ("#ff5c5c", "#ffa63d", "#ffe14d", "#4ee07a", "#3dd6ff", "#6c8cff", "#c77dff")
            spin = now * 40
            for i in range(int(part * 72 + 0.999)):
                self.create_arc(x - r, y - r, x + r, y + r, start=90 - i * 5 - spin % 360, extent=-6,
                                style="arc", width=max(5, r * 0.12),
                                outline=hues[int(i / 72 * len(hues))])
            self.words(x, y, text, r * 1.4, r * 0.8, ink)
        elif style == "Radar sweep":
            for k in (1, 0.72):
                self.create_oval(x - r * k, y - r * k, x + r * k, y + r * k, outline=shade(color, 0.3), width=2)
            for i in range(14):
                self.create_arc(x - r, y - r, x + r, y + r, start=(-now * 90 + i * 4) % 360, extent=5, width=0,
                                fill=shade(color, 0.5 * (1 - i / 14)), outline="")
            self.words(x, y, text, r * 1.4, r * 0.75, ink)
        elif style == "Battery":
            a, b, top, bottom = w * 0.08, w * 0.88, h * 0.18, h * 0.82
            self.create_rectangle(a, top, b, bottom, outline=shade(color, 0.7), width=max(3, h * 0.025))
            self.create_rectangle(b, h * 0.38, b + w * 0.035, h * 0.62, fill=shade(color, 0.7), width=0)
            cell = (b - a - w * 0.03) / 10
            for i in range(math.ceil(part * 10)):
                left_edge = a + w * 0.018 + i * cell
                self.create_rectangle(left_edge, top + h * 0.05, left_edge + cell * 0.85, bottom - h * 0.05,
                                      fill=shade(color, 0.35), width=0)
            self.words((a + b) / 2, y, text, (b - a) * 0.85, (bottom - top) * 0.9, "black" if ink != color else white)
        elif style == "Starfield":
            for i in range(70):
                a, far = i * 2.39996, (i * 0.137 + now * 0.12) % 1
                px, py = x + math.cos(a) * far * w * 0.6, y + math.sin(a) * far * h * 0.8
                d = 0.5 + far * 3
                self.create_oval(px - d, py - d, px + d, py + d, width=0, fill=shade("#ffffff", 0.2 + far * 0.6))
            self.words(x, y, text, w * 0.85, h * 0.7, ink)
        elif style == "Equalizer":
            step = w / 32
            for i in range(32):
                level = abs(math.sin(now * (2 + i % 5 * 0.6) + i * 0.9))
                self.create_rectangle(i * step + step * 0.15, h - h * 0.28 * (0.1 + level * 0.9),
                                      (i + 1) * step - step * 0.15, h, fill=shade(color, 0.55), width=0)
            self.words(x, h * 0.38, text, w * 0.9, h * 0.66, ink)
        else:
            self.words(x, y, text, w * 0.95, h * 0.9, ink)
