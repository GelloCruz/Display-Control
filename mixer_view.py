"""Studio One style view tools for the Audio Mixer: Narrow, Channels, groups,
shared reverb, inspector, loudness, strip order and colour, and scene fades.

Hidden channels stay live on the stream."""
import collections, json, math, time
from types import SimpleNamespace

from PySide6.QtCore import QEvent, QObject, Qt, QTimer, QVariantAnimation
from PySide6.QtWidgets import (QColorDialog, QComboBox, QDockWidget, QDoubleSpinBox, QFormLayout, QFrame,
                               QLabel, QMenu, QPushButton, QSlider, QSpinBox, QVBoxLayout, QWidget)

import camera_live as cl

KEEP = {"mute", "solo", "clip"}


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
    """Click a strip name to inspect it; drag it sideways to move the strip."""
    def __init__(self, parent, click, drop):
        super().__init__(parent)
        self.click, self.drop, self.start = click, drop, 0

    def eventFilter(self, head, event):
        if event.type() == QEvent.MouseButtonPress:
            self.start = event.globalPosition().x()
            return True
        if event.type() == QEvent.MouseButtonRelease:
            panel = head.parentWidget()
            if abs(event.globalPosition().x() - self.start) < 12:
                self.click(panel)
            else:
                self.drop(panel, panel.parentWidget().mapFromGlobal(event.globalPosition().toPoint()).x())
            return True
        return False


def install(studio, header, strips):
    cfg = studio.cfg
    window = studio.mixer_window

    def panels():
        found = (strips.itemAt(i).widget() for i in range(strips.count()))
        return [w for w in found if isinstance(w, QFrame) and w.objectName() == "strip"]

    def title(panel):
        return panel.layout().itemAt(0).widget().text()

    def apply():
        narrow = bool(cfg.get("mixer_narrow"))
        hidden = cfg.get("mixer_hidden", [])
        for panel in panels():
            panel.setVisible(title(panel) not in hidden)
            for child in [c for kind in (QComboBox, QSpinBox, QPushButton, QLabel) for c in panel.findChildren(kind)]:
                extra = (child.wordWrap() if isinstance(child, QLabel)
                         else child.objectName() not in KEEP)
                if not extra:
                    continue
                if narrow and not child.isHidden():
                    child.setProperty("narrowed", True)
                    child.hide()
                elif not narrow and child.property("narrowed"):
                    child.setProperty("narrowed", False)
                    child.show()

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

    def group_strip(letter, label):
        panel, column = studio.make_strip(label, "#555b66")
        panel.setObjectName("group")
        panel.setStyleSheet("")
        panel.setFixedWidth(70)
        readout = QLabel("+0 dB", alignment=Qt.AlignCenter)
        fader = QSlider(Qt.Vertical)
        fader.setRange(-30, 12)
        last = [0]

        def move(value):
            delta, last[0] = value - last[0], value
            readout.setText(f"{value:+d} dB")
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
            last[0] = fader.value()
            readout.setText(f"{last[0]:+d} dB")
        groups[letter] = (fader, place)
        column.addWidget(readout)
        column.addWidget(fader, 1, Qt.AlignHCenter)
        strips.insertWidget(strips.count() - 1, panel)
    group_strip("A", "VOCALS")
    group_strip("B", "BAND")

    # Inspector
    dock = QDockWidget("Inspector", window)
    dock.setFeatures(QDockWidget.DockWidgetClosable)
    window.addDockWidget(Qt.RightDockWidgetArea, dock)
    dock.hide()

    def paint(panel):
        color = saved("colors").get(title(panel))
        if color:
            panel.layout().itemAt(0).widget().setStyleSheet(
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

    def drop(panel, x):
        order = [p for p in panels() if title(p) != "MASTER" and p is not panel]
        at = next((i for i, p in enumerate(order) if x < p.geometry().center().x()), len(order))
        order.insert(at, panel)
        cfg["mixer_order"] = [title(p) for p in order]
        arrange()

    def arrange():
        order = cfg.get("mixer_order", [])
        current = [p for p in panels() if title(p) != "MASTER"]
        wanted = sorted(current, key=lambda p: order.index(title(p)) if title(p) in order else len(order))
        if wanted != current:
            slots = [strips.indexOf(p) for p in current]
            for p in current:
                strips.removeWidget(p)
            for slot, p in zip(slots, wanted):
                strips.insertWidget(slot, p)
    drag = Drag(window, inspect, drop)

    # Loudness under the Master strip
    loudness = QLabel("-- LUFS", alignment=Qt.AlignCenter)
    loudness.setToolTip("Short-term loudness (3 s). About -16 to -14 suits online streams.")
    master = next((p for p in panels() if title(p) == "MASTER"), None)
    if master:
        master.layout().addWidget(loudness)

    def refresh():
        value = bus.lufs()
        loudness.setText("-- LUFS" if value is None else f"{value:.1f} LUFS")
        arrange()
        for strip, key, _fader in members():
            head = strip.layout().itemAt(0).widget()
            if not head.property("wired"):
                head.setProperty("wired", True)
                head.installEventFilter(drag)
                head.setToolTip("Click to inspect, drag to move")
                paint(strip)
            channel = studio.mixer.channels.get(key)
            if channel:
                channel.send = saved("sends").get(title(strip), 0) / 100

    # Scene fade
    fade = QDoubleSpinBox()
    fade.setRange(0, 5)
    fade.setSingleStep(0.5)
    fade.setPrefix("Fade ")
    fade.setSuffix(" s")
    fade.setValue(cfg.get("scene_fade", 1.5))
    fade.valueChanged.connect(lambda v: cfg.update(scene_fade=v))
    recall, running = studio.recall_scene, []

    def test_faders():                  # Beta test strips, while it is turned on
        beta = getattr(studio, "beta_dialog", None)
        return [s["views"][0]["fader"] for s in beta.strips] if beta else []

    save = studio.save_scene

    def save_with_inputs(slot):         # IN 1, IN 2… were not part of scenes before
        save(slot)
        scene = cfg.get("scenes", {}).get(str(slot))
        if scene is None:
            return
        scene["_trims"] = [[f.value(), m.isChecked()]
                           for f, m in zip(getattr(studio, "trims", []), getattr(studio, "trim_mutes", []))]
        scene["_mix"] = {"groups": dict(saved("groups")), "sends": dict(saved("sends")), "bus": bus.fx.reverb,
                         "vca": {letter: f.value() for letter, (f, _) in groups.items()}}
        try:
            (studio.data / "camera_settings.json").write_text(json.dumps(cfg, indent=2), encoding="utf-8")
        except OSError as exc:
            studio.mixer_status.setText(f"{slot} not saved: {exc}")
    studio.save_scene = save_with_inputs

    def faded(slot):
        for animation in running:
            animation.stop()
            animation.deleteLater()
        running.clear()
        faders = [m[2] for m in members()] + [studio.master_fader]
        before = [f.value() for f in faders]
        test_before = [f.value() for f in test_faders()]
        inputs = list(getattr(studio, "trims", []))
        input_before = [f.value() for f in inputs]
        recall(slot)
        mix = cfg.get("scenes", {}).get(str(slot), {}).get("_mix")
        if mix:                         # scenes saved before this keep the current settings
            cfg["groups"], cfg["sends"] = dict(mix["groups"]), dict(mix["sends"])
            cfg["bus_level"] = bus.fx.reverb = mix["bus"]
            for letter, (_f, place) in groups.items():
                place(mix["vca"].get(letter, 0))
            dock.hide()                 # it may show the old values
            refresh()
        stored = cfg.get("scenes", {}).get(str(slot), {}).get("_trims", [])
        for f, m, (level, muted) in zip(inputs, getattr(studio, "trim_mutes", []), stored):
            f.setValue(level)
            m.setChecked(muted)
        if not fade.value():
            return
        tests = test_faders()           # recall rebuilds these, so match them by position
        test_before += [0] * (len(tests) - len(test_before))
        for f, start in zip(faders + tests + inputs, before + test_before + input_before):
            end = f.value()
            if end != start:
                f.setValue(start)
                animation = QVariantAnimation(window)
                animation.setStartValue(start)
                animation.setEndValue(end)
                animation.setDuration(int(fade.value() * 1000))
                animation.valueChanged.connect(f.setValue)
                f.actionTriggered.connect(animation.stop)   # your hand wins over the fade
                animation.start()
                running.append(animation)
    studio.recall_scene = faded

    rename = getattr(studio, "rename_channel", None)

    def rename_keeping(head, key, default):
        old = head.text()
        rename(head, key, default)
        new = head.text()
        if new == old:
            return
        if any(title(p) == new for p in panels() if p.layout().itemAt(0).widget() is not head):
            return                      # two strips with one name: leave the other's settings alone
        for name in ("groups", "sends", "colors"):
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

    timer = QTimer(window)                  # picks up strips added later
    timer.timeout.connect(lambda: window.isVisible() and (refresh(), apply()))
    timer.start(500)
    refresh()
    apply()
