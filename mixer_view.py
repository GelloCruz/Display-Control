"""Studio One style view tools for the Audio Mixer: Narrow, Channels, groups,
shared reverb, inspector, loudness, strip order and colour, and scene fades.

Hidden channels stay live on the stream."""
import collections, json, math, time
import safe_store
from types import SimpleNamespace

from PySide6.QtCore import (QAbstractAnimation, QEasingCurve, QEvent, QObject, QPropertyAnimation, Qt, QTimer,
                            QVariantAnimation)
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (QColorDialog, QComboBox, QDockWidget, QDoubleSpinBox, QFormLayout, QFrame,
                               QGraphicsOpacityEffect, QHBoxLayout, QLabel, QMenu, QPushButton, QSlider, QSpinBox, QStyle,
                               QStyleOptionSlider, QStylePainter, QVBoxLayout, QWidget)

import camera_live as cl
import guitar_rig

KEEP = {"mute", "solo", "clip", "use"}   # "use" is shown and hidden by the disconnect check


class Bus:
    """Runs on the mixer thread: one reverb fed by every send, and a loudness reading."""
    def __init__(self, level):
        self.fx = SimpleNamespace(reverb=level, rv_type=1, rv_time=0.5, rv_tone=0.5,
                                  _combs=None, _room=None, _tone=[0.0, 0.0])
        self.power = collections.deque(maxlen=150)      # 3 s of 20 ms blocks
        self.weight = None

    def reverb(self, numpy, send):
        return cl.Channel.apply_reverb(self.fx, numpy, send) - send

    def measure(self, numpy, data):
        n = len(data)
        if self.weight is None or len(self.weight) != n // 2 + 1:
            z = numpy.exp(-2j * math.pi * numpy.fft.rfftfreq(n))
            def response(b, a):                         # ITU-R BS.1770 K-weighting at 48 kHz
                return numpy.abs(numpy.polyval(b[::-1], z) / numpy.polyval(a[::-1], z)) ** 2
            self.weight = (response((1.53512486, -2.69169619, 1.19839281), (1.0, -1.69065929, 0.73248077))
                           * response((1.0, -2.0, 1.0), (1.0, -1.99004745, 0.99007225)))
            self.weight[1:(n + 1) // 2] *= 2
        spectrum = numpy.abs(numpy.fft.rfft(data, axis=0)) ** 2
        self.power.append(float((spectrum * self.weight[:, None]).sum()) / n ** 2)

    def lufs(self):
        values = list(self.power)
        mean = sum(values) / len(values) if values else 0.0
        return -0.691 + 10 * math.log10(mean) if mean > 1e-7 else None


class Drag(QObject):
    """Click a strip name to inspect it; drag it sideways to move the strip.

    While dragging, a copy of the strip follows the mouse, a highlighted slot shows where it
    will land and the other strips slide out of the way."""
    def __init__(self, parent, click, strips, movable):
        super().__init__(parent)
        self.click, self.strips, self.movable = click, strips, movable
        self.start = self.grab = 0
        self.panel = self.ghost = self.slot = None      # panel is set only while a strip is being dragged
        self.slides = {}

    def eventFilter(self, head, event):
        kind = event.type()
        if kind == QEvent.MouseButtonPress and event.button() == Qt.LeftButton:
            self.start = event.globalPosition().x()
            self.grab = event.position().toPoint().x() + head.x()
            return True
        if kind == QEvent.MouseMove and event.buttons() & Qt.LeftButton:
            panel = head.parentWidget()
            if self.panel is None:
                if abs(event.globalPosition().x() - self.start) < 12 or panel not in self.movable():
                    return True
                self.lift(panel)
            self.follow(event.globalPosition().toPoint())
            return True
        if kind == QEvent.MouseButtonRelease and event.button() == Qt.LeftButton:
            if self.panel is None:
                self.click(head.parentWidget())
            else:
                self.land()
            return True
        return False

    def lift(self, panel):
        self.panel = panel
        body = self.strips.parentWidget()
        self.ghost = QLabel(body)
        self.ghost.setPixmap(panel.grab())
        self.ghost.setAttribute(Qt.WA_TransparentForMouseEvents)
        see_through = QGraphicsOpacityEffect(self.ghost)
        see_through.setOpacity(0.85)
        self.ghost.setGraphicsEffect(see_through)
        self.ghost.resize(panel.size())
        self.ghost.move(panel.pos())
        self.ghost.show()
        self.slot = QFrame(panel, objectName="dropSlot")       # covers the strip: "it goes here"
        self.slot.setStyleSheet("QFrame#dropSlot{background:#134e4a;border:2px dashed #2dd4bf;border-radius:6px}")
        self.slot.setGeometry(panel.rect())
        self.slot.show()
        self.slot.raise_()

    def follow(self, where):
        body = self.strips.parentWidget()
        x = body.mapFromGlobal(where).x()
        self.ghost.move(x - self.grab, self.panel.y() + 8)
        self.ghost.raise_()
        area = body.parentWidget().parentWidget()               # scroll along near the edges
        edge = area.viewport().mapFromGlobal(where).x()
        step = -15 if edge < 30 else 15 if edge > area.viewport().width() - 30 else 0
        if step:
            area.horizontalScrollBar().setValue(area.horizontalScrollBar().value() + step)

        current = self.movable()
        others = [p for p in current if p is not self.panel]

        def middle(p):                                          # where it is going, not where it is mid-slide
            slide = self.slides.get(p)
            left = slide.endValue().x() if slide and slide.state() == QAbstractAnimation.Running else p.x()
            return left + p.width() / 2
        others.insert(sum(1 for p in others if p.isVisible() and middle(p) < x), self.panel)
        if others != current:
            self.reorder(current, others)

    def reorder(self, current, wanted):
        before = {p: p.pos() for p in current}
        for slide in self.slides.values():
            slide.stop()
        places = [self.strips.indexOf(p) for p in current]
        for p in current:
            self.strips.removeWidget(p)
        for place, p in zip(places, wanted):
            self.strips.insertWidget(place, p)
        self.strips.activate()                                  # work out the new positions now
        for p in wanted:
            end = p.pos()
            if p is self.panel or end == before[p]:
                continue
            slide = self.slides.get(p)
            if slide is None:
                slide = self.slides[p] = QPropertyAnimation(p, b"pos", self)
                slide.setDuration(160)
                slide.setEasingCurve(QEasingCurve.OutCubic)
            slide.setStartValue(before[p])
            slide.setEndValue(end)
            p.move(before[p])
            slide.start()

    def land(self):
        self.ghost.deleteLater()
        self.slot.deleteLater()
        order = [head_text for head_text in map(self.title, self.movable())]
        self.panel = self.ghost = self.slot = None
        self.dropped(order)


class Glide(QObject):
    """While a scene fades, draws the fader knob between the whole dB steps so it moves evenly."""
    def eventFilter(self, fader, event):
        at = fader.property("glide")
        if event.type() != QEvent.Paint or at is None:
            return False
        option = QStyleOptionSlider()
        fader.initStyleOption(option)
        option.subControls = QStyle.SC_SliderGroove | QStyle.SC_SliderHandle
        option.minimum, option.maximum = option.minimum * 100, option.maximum * 100
        option.sliderPosition = option.sliderValue = round(at * 100)
        QStylePainter(fader).drawComplexControl(QStyle.CC_Slider, option)
        return True


class Scale(QWidget):
    """dB marks beside a group fader, lined up with the knob."""
    def __init__(self, fader):
        super().__init__()
        self.fader = fader
        self.setFixedWidth(22)

    def paintEvent(self, _event):
        painter = QPainter(self)
        font = painter.font()
        font.setPixelSize(9)
        painter.setFont(font)
        low, high, knob = self.fader.minimum(), self.fader.maximum(), 36     # knob height in the strip style
        for db in (12, 6, 0, -6, -12, -18, -24, -30):
            y = round(knob / 2 + (high - db) / (high - low) * (self.height() - knob))
            painter.setPen(QColor("#2dd4bf" if db == 0 else "#8b93a1"))
            painter.drawText(0, y + 3, f"{db:+d}" if db else "0")
            painter.drawLine(17, y, 21, y)


class EqKnob(QWidget):
    """Small console knob, -12 to +12 dB. Drag up or down, or scroll. Double-click for 0."""
    def __init__(self, title, color, changed):
        super().__init__()
        self.title, self.color, self.changed = title, QColor(color), changed
        self.value = self.last = 0.0
        self.setFixedSize(30, 52)
        self.setCursor(Qt.SizeVerCursor)

    def show_value(self, value):            # display only, the sound is not touched
        value = max(-12.0, min(12.0, float(value)))
        if value != self.value:
            self.value = value
            self.update()
        self.setToolTip(f"{self.title} {value:+.0f} dB")

    def turn(self, value):
        value = max(-12.0, min(12.0, value))
        self.show_value(value)
        self.changed(round(value))

    def mousePressEvent(self, event):
        self.last = event.position().y()

    def mouseMoveEvent(self, event):
        y = event.position().y()
        self.turn(self.value + (self.last - y) / 5)
        self.last = y

    def mouseDoubleClickEvent(self, _event):
        self.turn(0)

    def wheelEvent(self, event):
        self.turn(self.value + (1 if event.angleDelta().y() > 0 else -1))

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        font = p.font()
        font.setPixelSize(8)
        font.setBold(True)
        p.setFont(font)
        p.setPen(QColor("#cbd5e1"))
        p.drawText(0, 0, 30, 10, Qt.AlignCenter, self.title)
        p.drawText(0, 41, 30, 11, Qt.AlignCenter, f"{self.value:+.0f}" if round(self.value) else "0")
        p.setPen(QPen(QColor("#3a3f47"), 2))
        p.drawArc(2, 12, 26, 26, 225 * 16, -270 * 16)
        p.setPen(QPen(self.color, 2))           # arc grows from 12 o'clock
        p.drawArc(2, 12, 26, 26, 90 * 16, int(-135 * 16 * self.value / 12))
        p.setPen(QPen(QColor("#000000"), 1))
        p.setBrush(QColor("#2b2f36"))
        p.drawEllipse(6, 16, 18, 18)
        p.translate(15, 25)
        p.rotate(135 * self.value / 12)
        p.setPen(QPen(QColor("#ffffff"), 2))
        p.drawLine(0, -3, 0, -8)


class Eq(QWidget):
    """HIGH, MID and LOW knobs on top of a channel strip."""
    BANDS = (("HIGH", "eq_treble_db", "#38bdf8"), ("MID", "eq_mid_db", "#facc15"),
             ("LOW", "eq_bass_db", "#fb7185"))

    def __init__(self, read, write):
        super().__init__()
        self.read = read
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(1)
        row = QHBoxLayout()
        row.setSpacing(0)
        column.addLayout(row)
        self.knobs = {}
        for title, attr, color in self.BANDS:
            self.knobs[attr] = EqKnob(title, color, lambda v, a=attr: write(a, v))
            row.addWidget(self.knobs[attr])
        reset = QPushButton("Reset EQ", autoDefault=False)
        reset.setToolTip("Put HIGH, MID and LOW of this channel back to 0")
        reset.setStyleSheet("font-size:10px;padding:1px")
        reset.clicked.connect(lambda _=False: [knob.turn(0) for knob in self.knobs.values()])
        column.addWidget(reset)

    def sync(self):                             # follows scenes, Default and the EQ / Dyn window
        for attr, knob in self.knobs.items():
            knob.show_value(self.read(attr))


class Inserts(QWidget):
    """Effect slots and reverb send shown on a channel strip."""
    SHOWN = 5

    def __init__(self, settings, open_fx, send, set_send, changed):
        super().__init__()
        self.settings, self.changed = settings, changed       # settings() is None until FX is first opened
        self.send = send
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 2, 0, 2)
        column.setSpacing(1)

        def button(text, checkable=True):
            made = QPushButton(text, checkable=checkable, autoDefault=False)
            made.setStyleSheet("QPushButton{font-size:10px;padding:1px;border:1px solid #555;border-radius:2px;"
                               "background:#22252a;color:#9ca3af}"
                               "QPushButton:checked{background:#0f766e;color:white}")
            column.addWidget(made)
            return made
        self.power = button("FX off")
        self.power.clicked.connect(lambda on: self.switch(None, on))
        self.slots = {}
        for name, _knobs in guitar_rig.PEDALS:
            self.slots[name] = button(name)
            self.slots[name].clicked.connect(lambda on, n=name: self.switch(n, on))
        self.more = button("+ Insert", False)
        self.more.clicked.connect(lambda _=False: open_fx())
        column.addWidget(QLabel("Reverb send", alignment=Qt.AlignCenter))
        self.slider = QSlider(Qt.Horizontal)
        self.slider.setRange(0, 100)
        self.slider.valueChanged.connect(set_send)
        column.addWidget(self.slider)
        self.sync()

    def switch(self, pedal, on):
        s = self.settings()
        if s is None:
            return self.sync()
        if pedal is None:
            s["on"] = on
        else:                                   # stays on the board while switched off
            s["board"] = [*dict.fromkeys([*s.get("board", []), pedal])]
            s["pedals"][pedal][0] = on
        self.sync()
        self.changed()

    def sync(self):
        s = self.settings()
        self.power.setEnabled(s is not None)
        self.power.setChecked(bool(s and s["on"]))
        self.power.setText("FX on" if s and s["on"] else "FX off")
        used = []
        if s:
            used = [n for n in self.slots if s["pedals"].get(n, [False])[0] or n in s.get("board", [])]
        for name, slot in self.slots.items():
            slot.setVisible(name in used[:self.SHOWN])
            slot.setChecked(bool(s and s["pedals"].get(name, [False])[0]))
        extra = len(used) - self.SHOWN
        self.more.setText(f"+{extra} more" if extra > 0 else "+ Insert")
        self.slider.blockSignals(True)
        self.slider.setValue(int(self.send()))
        self.slider.blockSignals(False)


def install(studio, header, strips):
    cfg = studio.cfg
    window = studio.mixer_window

    def panels():
        found = (strips.itemAt(i).widget() for i in range(strips.count()))
        return [w for w in found if isinstance(w, QFrame) and w.objectName() == "strip"]

    def head_of(panel):                 # Desktop Audio and Mic/Aux have a "Global" label above their name
        items = (panel.layout().itemAt(i).widget() for i in range(panel.layout().count()))
        labels = [w for w in items if isinstance(w, QLabel)]
        return next((w for w in labels if w.objectName() != "global"), labels[0])    # Test Band has one label

    def title(panel):
        return head_of(panel).text()

    # Both strips used to be saved as "Global" and shared one Guitar FX: keep that setup on Mic/Aux.
    for store in ("rigs", "sends", "colors", "groups"):
        if "Global" in cfg.get(store, {}):
            cfg[store].setdefault("Mic/Aux", cfg[store].pop("Global"))

    def is_advanced(child):
        if isinstance(child, QSpinBox):                  # delay
            return True
        if isinstance(child, QComboBox):
            first = child.itemText(0)
            return first.startswith(("Reverb:", "Amp:")) or any(child is e[4] for e in studio.extras.values())
        return isinstance(child, QPushButton) and child.text() in ("Knobs…", "＋ Preset", "Rename", "Remove")

    # Desktop Audio and Mic/Aux show their EQ knobs and effects only while a mixer is connected.
    MIXER_NAMES = ("mackie", "profx", "behringer", "xenyx", "yamaha", "soundcraft", "allen & heath", "presonus",
                   "focusrite", "scarlett", "mixer", "usb audio")

    def mixer_detected():
        choice = cfg.get("mixer_connected")             # "on" or "off" overrides the automatic check
        if choice in ("on", "off"):
            return choice == "on"
        inputs = [(studio.pickers["mic"].currentText(), "mic")]
        inputs += [(item["device"], key) for key, item in studio.dynamic_audio_strips.items()]
        for device, key in inputs:
            # Strips split from one device share its capture, which is what knows the number of inputs.
            channel = studio.split_sources.get(device) or studio.mixer.channels.get(key)
            if not (channel and channel.alive and channel.count):
                continue
            name = device.lower()
            if channel.count > 2 or name.startswith("asio") or any(word in name for word in MIXER_NAMES):
                return True
        return False

    def is_effect(child):
        if isinstance(child, QComboBox):
            return (child.objectName() == "preset" or child.itemText(0).startswith("Reverb:")
                    or any(child is e[4] for e in studio.extras.values()))
        return isinstance(child, QPushButton) and child.text() in ("EQ / Dyn", "Low cut", "Knobs…", "＋ Preset")

    def apply():
        global_strips = [fader.parentWidget() for fader, *_ in studio.faders.values()]
        no_mixer = not mixer_detected()
        narrow = bool(cfg.get("mixer_narrow"))
        simple = not cfg.get("mixer_advanced")
        hidden = cfg.get("mixer_hidden", [])
        for panel in panels():
            panel.setVisible(title(panel) not in hidden)
            for child in [c for kind in (QComboBox, QSpinBox, QPushButton, QLabel) for c in panel.findChildren(kind)]:
                extra = (child.wordWrap() if isinstance(child, QLabel)
                         else child.objectName() not in KEEP)
                plain = no_mixer and panel in global_strips
                hide = (narrow and extra) or (simple and is_advanced(child)) or (plain and is_effect(child))
                if hide and not child.isHidden():
                    child.setProperty("narrowed", True)
                    child.hide()
                elif not hide and child.property("narrowed"):
                    child.setProperty("narrowed", False)
                    child.show()
            plain = no_mixer and panel in global_strips
            if getattr(panel, "inserts", None):
                panel.inserts.setVisible(not narrow and not simple and not plain)
                panel.eq.setVisible(not narrow and not plain)

    narrow = QPushButton("Narrow")
    narrow.setCheckable(True)
    narrow.setChecked(bool(cfg.get("mixer_narrow")))
    narrow.setToolTip("Show only fader, meter, pan, Mute, Solo and Clip")

    def set_narrow(on):
        cfg["mixer_narrow"] = bool(on)
        apply()
    narrow.toggled.connect(set_narrow)

    channels = QPushButton("Channels")
    channels.setToolTip("Show or hide strips. A hidden channel is still heard.")
    menu = QMenu(channels)

    def toggle(name, shown):
        hidden = set(cfg.get("mixer_hidden", []))
        hidden.discard(name) if shown else hidden.add(name)
        cfg["mixer_hidden"] = sorted(hidden)
        apply()

    def fill():
        menu.clear()
        for panel in panels():
            name = title(panel)
            if name == "MASTER":
                continue
            action = menu.addAction(name)
            action.setCheckable(True)
            action.setChecked(name not in cfg.get("mixer_hidden", []))
            action.toggled.connect(lambda shown, n=name: toggle(n, shown))
    menu.aboutToShow.connect(fill)
    channels.setMenu(menu)

    bus = Bus(cfg.get("bus_level", 0.3))
    studio.mixer.bus = bus
    saved = lambda key: cfg.setdefault(key, {})

    def members():                      # (strip, channel key, fader)
        found = [(f.parentWidget(), kind, f) for kind, (f, *_) in studio.faders.items()]
        return found + [(i["panel"], key, i["fader"]) for key, i in studio.dynamic_audio_strips.items()]

    # Groups: moving a group fader moves its channels by the same amount.
    groups = {}

    counts = {}

    def group_strip(letter, label, color):
        panel, column = studio.make_strip(label, color)
        panel.setObjectName("group")        # same look as the channel strips, without being one
        panel.setStyleSheet(panel.styleSheet().replace("QFrame#strip", "QFrame#group"))
        panel.setFixedWidth(92)
        counts[letter] = QLabel(alignment=Qt.AlignCenter)
        column.addWidget(counts[letter])
        readout = QLabel("+0 dB", alignment=Qt.AlignCenter)
        readout.setStyleSheet(f"font-size:14px;font-weight:bold;background:#15171b;color:white;"
                              f"border:1px solid {color};border-radius:4px;padding:3px")
        fader = QSlider(Qt.Vertical)
        fader.setRange(-30, 12)
        last = [0]

        def move(value):
            delta, last[0] = value - last[0], value
            readout.setText(f"{value:+d} dB")
            saved("vca")[letter] = value
            for strip, _key, f in members():
                if saved("groups").get(title(strip)) != letter:
                    continue
                true = f.property("vca")
                if true is None or max(f.minimum(), min(f.maximum(), true)) != f.value():
                    true = f.value()
                f.setProperty("vca", true + delta)
                f.setValue(true + delta)
        fader.valueChanged.connect(move)

        def place(value):               # set the group fader without moving its channels
            fader.blockSignals(True)
            fader.setValue(value)
            fader.blockSignals(False)
            last[0] = saved("vca")[letter] = fader.value()
            readout.setText(f"{last[0]:+d} dB")
        groups[letter] = (fader, place)
        column.addWidget(readout)
        middle = QHBoxLayout()
        middle.addStretch()
        middle.addWidget(Scale(fader))
        middle.addWidget(fader)
        middle.addStretch()
        column.addLayout(middle, 1)
        zero = QPushButton("0 dB")
        zero.setToolTip("Put the group fader back to 0 dB (double-clicking the fader does the same)")
        zero.clicked.connect(lambda _=False: fader.setValue(0))
        column.addWidget(zero)
        strips.insertWidget(strips.count() - 1, panel)
    group_strip("A", "VOCALS", "#7c3aed")
    group_strip("B", "BAND", "#c2680c")

    # The channel faders come back as you left them, so VOCALS and BAND must too.
    kept = cfg.get("vca") or cfg.get("scenes", {}).get(cfg.get("last_scene"), {}).get("_mix", {}).get("vca", {})
    for letter, (_f, place) in groups.items():
        place(kept.get(letter, 0))

    def count_members():
        for letter, label in counts.items():
            names = [title(s) for s, _key, _f in members() if saved("groups").get(title(s)) == letter]
            label.setText(f"{len(names)} channel{'' if len(names) == 1 else 's'}")
            label.setToolTip("\n".join(names) or
                             "Click a channel's name, then choose this group in the Inspector.")

    # Inspector
    dock = QDockWidget("Inspector", window)
    dock.setFeatures(QDockWidget.DockWidgetClosable)
    window.addDockWidget(Qt.RightDockWidgetArea, dock)
    dock.hide()

    def paint(panel):
        color = saved("colors").get(title(panel))
        if color:
            head_of(panel).setStyleSheet(
                f"background:{color};color:white;font-weight:bold;padding:3px")

    def inspect(panel):
        entry = next((m for m in members() if m[0] is panel), None)
        if not entry:
            return
        key, name = entry[1], title(panel)
        body = QWidget()
        form = QFormLayout(body)
        form.addRow(QLabel(f"<b>{name}</b>"))
        channel = studio.mixer.channels.get(key)

        def number(label, low, high, value, change):
            box = QDoubleSpinBox()
            box.setRange(low, high)
            box.setValue(value)
            box.valueChanged.connect(change)
            form.addRow(label, box)

        def dsp(attr, value):
            studio.audio_processing_settings.setdefault(key, {})[attr] = value
            ch = studio.mixer.channels.get(key)
            if ch:
                setattr(ch, attr, value)
        if channel:
            for label, attr, low, high in (("Bass dB", "eq_bass_db", -12, 12), ("Mid dB", "eq_mid_db", -12, 12),
                    ("Treble dB", "eq_treble_db", -12, 12), ("Gate dB", "gate_threshold_db", -60, 0),
                    ("Comp threshold", "comp_threshold_db", -40, 0), ("Comp ratio", "comp_ratio", 1, 10)):
                number(label, low, high, getattr(channel, attr), lambda v, a=attr: dsp(a, v))

        def send(value):
            saved("sends")[name] = value
        number("Reverb send %", 0, 100, saved("sends").get(name, 0), send)

        def level(value):
            cfg["bus_level"] = bus.fx.reverb = value / 100
        number("Reverb return % (all)", 0, 100, bus.fx.reverb * 100, level)
        group = QComboBox()
        for text, data in (("No group", ""), ("Vocals", "A"), ("Band", "B")):
            group.addItem(text, data)
        group.setCurrentIndex(group.findData(saved("groups").get(name, "")))
        group.currentIndexChanged.connect(lambda _: saved("groups").update({name: group.currentData()}))
        form.addRow("Group", group)
        color = QPushButton("Colour…")

        def pick():
            chosen = QColorDialog.getColor(parent=window)
            if chosen.isValid():
                saved("colors")[name] = chosen.name()
                paint(panel)
        color.clicked.connect(lambda _=False: pick())
        form.addRow(color)
        dock.setWidget(body)
        dock.show()

    def movable():
        return [p for p in panels() if title(p) != "MASTER"]

    def dropped(order):
        cfg["mixer_order"] = order
        arrange()
        sync_beta()

    def arrange():
        if drag.panel is not None:      # a strip is in the hand: leave the order alone
            return
        order = cfg.get("mixer_order", [])
        current = [p for p in panels() if title(p) != "MASTER"]
        wanted = sorted(current, key=lambda p: order.index(title(p)) if title(p) in order else len(order))
        if wanted != current:
            slots = [strips.indexOf(p) for p in current]
            for p in current:
                strips.removeWidget(p)
            for slot, p in zip(slots, wanted):
                strips.insertWidget(slot, p)
    drag = Drag(window, inspect, strips, movable)
    drag.title, drag.dropped = title, dropped
    beta_drags = {}                     # Beta test window -> its own drag and drop

    def wire(panel, handler):
        head = head_of(panel)
        if not head.property("wired"):
            head.setProperty("wired", True)
            head.installEventFilter(handler)
            head.setCursor(Qt.OpenHandCursor)
            head.setToolTip("Drag to move")

    def beta_dropped(beta):
        """Moved in the Beta test window: the mixer's copies take the same order."""
        moved = iter([title(p) for p in beta.movable()])
        mine = {title(p) for p in beta.movable()}
        order = [title(p) for p in movable()]
        cfg["mixer_order"] = [next(moved) if name in mine else name for name in order]
        arrange()
        sync_beta()

    def sync_beta():                    # same drag and drop, and one order, for the Beta test strips
        beta = getattr(studio, "beta_dialog", None)
        if not beta or not beta.strips:
            return
        own = beta_drags.get(beta)
        if own is None:
            own = beta_drags[beta] = Drag(beta, lambda _panel: None, beta.row, beta.movable)
            own.title, own.dropped = title, lambda _order, b=beta: beta_dropped(b)
        for strip in beta.strips:
            wire(strip["views"][0]["panel"], own)
            wire(strip["views"][1]["panel"], drag)
        if own.panel is None and drag.panel is None:
            arrange()
            beta.sort([title(p) for p in movable()])

    # Loudness under the Master strip
    loudness = QLabel("-- LUFS", alignment=Qt.AlignCenter)
    loudness.setToolTip("Short-term loudness (3 s). About -16 to -14 suits online streams.")
    master = next((p for p in panels() if title(p) == "MASTER"), None)
    if master:
        master.layout().addWidget(loudness)

    rigs, dialogs = {}, {}

    def rig_for(name):
        store = saved("rigs")
        if name not in store:
            store[name] = dict(guitar_rig.preset("Clean"), on=False)
        rig = rigs.get(name)
        if rig is None or rig.settings is not store[name]:
            rig = rigs[name] = guitar_rig.Rig(store[name])
        return rig

    def open_rig(panel):
        name = title(panel)
        if name in dialogs:
            dialogs[name].close()
        dialogs[name] = guitar_rig.RigDialog(window, name, rig_for(name))
        dialogs[name].show()

    def refresh():
        value = bus.lufs()
        loudness.setText("-- LUFS" if value is None else f"{value:.1f} LUFS")
        arrange()
        sync_beta()
        count_members()
        studio.paint_mutes()                # strips added while Mute all is on turn red too
        for strip, key, _fader in members():
            head = head_of(strip)
            if not head.property("wired"):
                head.setProperty("wired", True)
                head.installEventFilter(drag)
                head.setToolTip("Click to inspect, drag to move")
                paint(strip)
                button = QPushButton("FX")
                button.clicked.connect(lambda _=False, p=strip: open_rig(p))
                strip.layout().insertWidget(strip.layout().indexOf(head) + 1, button)
                button.setVisible(key not in ("spk", "mic"))      # not on Desktop Audio and Mic/Aux
                strip.inserts = Inserts(
                    lambda p=strip: saved("rigs").get(title(p)),
                    lambda p=strip: open_rig(p),
                    lambda p=strip: saved("sends").get(title(p), 0),
                    lambda v, p=strip: saved("sends").__setitem__(title(p), v),
                    lambda p=strip: title(p) in dialogs and dialogs[title(p)].load())
                strip.layout().insertWidget(strip.layout().indexOf(head) + 2, strip.inserts)
                strip.eq = eq_for(key)
                strip.layout().insertWidget(strip.layout().indexOf(head) + 1, strip.eq, 0, Qt.AlignHCenter)
            if getattr(strip, "inserts", None):
                strip.inserts.sync()
                strip.inserts.setVisible(not cfg.get("mixer_narrow") and bool(cfg.get("mixer_advanced")))
                strip.eq.sync()
                strip.eq.setVisible(not cfg.get("mixer_narrow"))
        attach()

    def eq_for(key):
        def read(attr):
            channel = studio.mixer.channels.get(key)
            return (getattr(channel, attr) if channel
                    else studio.audio_processing_settings.get(key, {}).get(attr, 0))

        def write(attr, value):
            studio.audio_processing_settings.setdefault(key, {})[attr] = float(value)
            channel = studio.mixer.channels.get(key)
            if channel:
                setattr(channel, attr, float(value))
        return Eq(read, write)

    def attach():                       # gives each channel its reverb send and FX
        for strip, key, _fader in members():
            channel = studio.mixer.channels.get(key)
            if channel:
                channel.send = saved("sends").get(title(strip), 0) / 100
                channel.rig = rig_for(title(strip)) if title(strip) in saved("rigs") else None

    # Scene fade
    fade = QDoubleSpinBox()
    fade.setRange(0, 5)
    fade.setSingleStep(0.5)
    fade.setPrefix("Fade ")
    fade.setSuffix(" s")
    fade.setValue(cfg.get("scene_fade", 1.5))
    fade.valueChanged.connect(lambda v: cfg.update(scene_fade=v))
    recall, running = studio.recall_scene, []
    glide = Glide(window)

    def smooth(fader, start, end, mirrors=(), put=None):
        """Fades one fader. mirrors are other faders that follow it and should glide too."""
        shown = (fader, *mirrors)
        put = put or fader.setValue
        for one in shown:
            one.installEventFilter(glide)
            one.setProperty("glide", float(start))
        put(start)
        animation = QVariantAnimation(window)
        animation.setStartValue(float(start))
        animation.setEndValue(float(end))
        animation.setDuration(int(fade.value() * 1000))
        animation.setEasingCurve(QEasingCurve.InOutSine)

        def move(value):
            put(round(value))
            for one in shown:
                one.setProperty("glide", value)
                one.update()

        def rest(state, _old):
            if state == QAbstractAnimation.Stopped:
                for one in shown:
                    one.setProperty("glide", None)
                    one.update()
        animation.valueChanged.connect(move)
        animation.stateChanged.connect(rest)
        for one in shown:
            one.actionTriggered.connect(animation.stop)     # your hand wins over the fade
        animation.start()
        running.append(animation)

    def apply_band(slot=None):          # puts the scene's Test Band levels on the band
        band = getattr(studio, "test_band", None)
        stored = cfg.get("scenes", {}).get(str(slot or current[0]), {}).get("_band", {})
        if not band:
            return []
        moved = []
        for name, (level, muted) in stored.items():
            track = band.tracks.get(name)
            if not track:
                continue
            start = track.slider.value()
            track.slider.setValue(level)
            strip = band.strips.get(name)
            if strip:
                strip[2].setChecked(muted)
            track.muted = bool(muted)
            mirror = strip[0].findChildren(QSlider) if strip else []
            moved.append((track.slider, start, mirror))
        return moved
    studio.apply_band = apply_band

    def test_faders():                  # Beta test strips, while it is turned on
        beta = getattr(studio, "beta_dialog", None)
        return [s["views"][0]["fader"] for s in beta.strips] if beta else []

    save = studio.save_scene
    current = [None, False]             # scene in use this session, and was Beta test on for it

    def beta_on():
        beta = getattr(studio, "beta_dialog", None)
        return bool(beta and beta.switch.isChecked())

    def write():
        safe_store.write_text(studio.data / "camera_settings.json", json.dumps(cfg, indent=2))
        studio.store_scenes()

    def remember(slot):                 # keeps your changes when you leave a scene without pressing Save
        name, had_beta = current
        old = cfg.get("scenes", {}).get(name)
        fading = any(a.state() == QAbstractAnimation.Running for a in running)
        if old is None or name == str(slot) or fading:
            return
        studio.save_scene(name)
        new = cfg["scenes"][name]
        for key, value in old.items():          # keep strips that are not here right now
            if key not in new or (key == "_trims" and not new[key]) or (key == "_beta" and not had_beta):
                new[key] = value
        try:
            write()
        except OSError as exc:
            studio.mixer_status.setText(f"{name} not saved: {exc}")

    def save_with_inputs(slot):         # IN 1, IN 2… were not part of scenes before
        kept = cfg.get("scenes", {}).get(str(slot), {}).get("_band")
        save(slot)
        scene = cfg.get("scenes", {}).get(str(slot))
        if scene is None:
            return
        current[:] = str(slot), beta_on()
        scene["_trims"] = [[f.value(), m.isChecked()]
                           for f, m in zip(getattr(studio, "trims", []), getattr(studio, "trim_mutes", []))]
        band = getattr(studio, "test_band", None)
        if band:
            scene["_band"] = {name: [t.slider.value(), t.muted] for name, t in band.tracks.items()}
        elif kept:                      # Test Band not opened yet: leave its saved levels alone
            scene["_band"] = kept
        scene["_mix"] = {"groups": dict(saved("groups")), "sends": dict(saved("sends")), "bus": bus.fx.reverb,
                         "rigs": json.loads(json.dumps(saved("rigs"))),
                         "vca": {letter: f.value() for letter, (f, _) in groups.items()}}
        try:
            write()
        except OSError as exc:
            studio.mixer_status.setText(f"{slot} not saved: {exc}")
    studio.save_scene = save_with_inputs

    def faded(slot):
        remember(slot)
        if str(slot) in cfg.get("scenes", {}):
            current[:] = str(slot), beta_on()
        for animation in running:
            animation.stop()
            animation.deleteLater()
        running.clear()
        faders = [m[2] for m in members()] + [studio.master_fader]
        before = [f.value() for f in faders]
        group_before = {letter: f.value() for letter, (f, _) in groups.items()}
        test_before = [f.value() for f in test_faders()]
        inputs = list(getattr(studio, "trims", []))
        input_before = [f.value() for f in inputs]
        recall(slot)
        mix = cfg.get("scenes", {}).get(str(slot), {}).get("_mix")
        if mix:                         # scenes saved before this keep the current settings
            cfg["groups"], cfg["sends"] = dict(mix["groups"]), dict(mix["sends"])
            cfg["bus_level"] = bus.fx.reverb = mix["bus"]
            for name, settings in mix.get("rigs", {}).items():
                saved("rigs").setdefault(name, {}).update(json.loads(json.dumps(settings)))
            for dialog in dialogs.values():
                dialog.close()
            dock.hide()                 # it may show the old values
            refresh()
        if str(slot) in cfg.get("scenes", {}):      # older scenes have no group levels: 0 dB
            for letter, (_f, place) in groups.items():
                place(mix.get("vca", {}).get(letter, 0) if mix else 0)
            for _strip, _key, f in members():
                f.setProperty("vca", None)
        stored = cfg.get("scenes", {}).get(str(slot), {}).get("_trims", [])
        for f, m, (level, muted) in zip(inputs, getattr(studio, "trim_mutes", []), stored):
            f.setValue(level)
            m.setChecked(muted)
        band_moves = apply_band(slot)
        if not fade.value():
            return
        for letter, (f, place) in groups.items():     # glide with the channels, without moving them again
            end = f.value()
            if end != group_before[letter]:
                smooth(f, group_before[letter], end, put=place)
        for slider, start, mirrors in band_moves:
            if slider.value() != start:
                smooth(slider, start, slider.value(), mirrors)
        tests = test_faders()           # recall rebuilds these, so match them by position
        test_before += [0] * (len(tests) - len(test_before))
        beta = getattr(studio, "beta_dialog", None)     # the mixer's copy of each Beta test fader
        copies = {s["views"][0]["fader"]: [s["views"][1]["fader"]] for s in beta.strips} if beta else {}
        for f, start in zip(faders + tests + inputs, before + test_before + input_before):
            end = f.value()
            if end != start:
                smooth(f, start, end, copies.get(f, ()))
    studio.recall_scene = faded

    reset = getattr(studio, "reset_mixer", None)

    def reset_without_saving():         # Default must not overwrite the scene you were on
        current[0] = None
        reset()
        for _f, place in groups.values():
            place(0)
    studio.reset_mixer = reset_without_saving

    rename = getattr(studio, "rename_channel", None)

    def rename_keeping(head, key, default):
        old = head.text()
        rename(head, key, default)
        new = head.text()
        if new == old:
            return
        if any(title(p) == new for p in panels() if head_of(p) is not head):
            return                      # two strips with one name: leave the other's settings alone
        for name in ("groups", "sends", "colors", "rigs"):
            if old in saved(name):
                saved(name)[new] = saved(name).pop(old)
        for name in ("mixer_order", "mixer_hidden"):
            cfg[name] = [new if n == old else n for n in cfg.get(name, [])]
    studio.rename_channel = rename_keeping

    seen = [0]

    def log_errors():                   # the on-screen list is cleared on every Record or Live
        errors = getattr(studio, "errors", None)
        if errors is None:
            return
        entries = list(errors)
        if len(entries) < seen[0]:
            seen[0] = 0
        new, seen[0] = entries[seen[0]:], len(entries)
        if not new:
            return
        key = studio.key.text().strip() if hasattr(studio, "key") else ""
        try:
            with open(studio.data / "tanghaldeck_errors.log", "a", encoding="utf-8") as log:
                for entry in new:
                    text = str(entry).replace(key, "***") if key else str(entry)
                    log.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')}  {text}\n")
        except (OSError, AttributeError):
            pass
    log_timer = QTimer(window)          # runs even when the mixer window is closed
    log_timer.timeout.connect(log_errors)
    log_timer.start(500)

    header.insertWidget(2, fade)
    header.insertWidget(0, narrow)
    header.insertWidget(1, channels)

    advanced = QPushButton("Advanced", checkable=True)
    advanced.setChecked(bool(cfg.get("mixer_advanced")))
    advanced.setToolTip("Show effects, delay, reverb, rename and other extra controls")

    def set_advanced(on):
        cfg["mixer_advanced"] = bool(on)
        apply()
    advanced.toggled.connect(set_advanced)
    header.insertWidget(2, advanced)

    connected = QComboBox()
    for text, value in (("My mixer: Auto", "auto"), ("My mixer: On", "on"), ("My mixer: Off", "off")):
        connected.addItem(text, value)
    connected.setCurrentIndex(max(0, connected.findData(cfg.get("mixer_connected", "auto"))))
    connected.setToolTip("Effects and knobs on Desktop Audio and Mic/Aux.\nAuto: shown when a mixer is recognised. "
                         "On: always shown. Off: always hidden.")

    def set_connected(_index):
        cfg["mixer_connected"] = connected.currentData()
        apply()
        try:
            safe_store.write_text(studio.data / "camera_settings.json", json.dumps(cfg, indent=2))
        except OSError as exc:
            studio.mixer_status.setText(f"Choice not saved: {exc}")
    connected.currentIndexChanged.connect(set_connected)
    header.insertWidget(3, connected)

    default = QPushButton("Reset all")
    default.setToolTip("Put all levels, pan and processing back to default (asks first)")
    default.clicked.connect(lambda _=False: studio.confirm_default())
    header.insertWidget(3, default)

    timer = QTimer(window)                  # picks up strips added later
    timer.timeout.connect(lambda: (refresh(), apply()) if window.isVisible() else attach())
    timer.start(500)
    refresh()
    apply()
