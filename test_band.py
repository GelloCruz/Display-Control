"""Practice band for trying amps and effects. Plays on the speakers only; it is not part of the live mixer."""
import json, math, subprocess, threading
from types import SimpleNamespace

import numpy as np
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QFileDialog, QFrame, QGridLayout, QHBoxLayout,
                               QInputDialog, QLabel, QMessageBox, QPushButton, QSlider, QVBoxLayout)

import camera_live as cl
import guitar_rig as g
import mixer_view as mv
import safe_store

RATE, BLOCK, BEAT = 48000, 960, 22500                       # 128 BPM
ROOTS = (38, 35, 43, 45)                                    # D, Bm, G, A (MIDI notes)
CHORDS = ((62, 66, 69), (59, 62, 66), (55, 59, 62), (57, 61, 64))
LEADS = ((74, 78, 81, 78), (73, 74, 71, 66), (71, 74, 79, 78), (76, 73, 69, 73))   # original melody
START = {"Guitar": "Rock", "Keyboard": "Swirl Clean", "Bass": "Bass Rock", "Drums": "No effect",
         "Microphone": "No effect"}


def hz(note):
    return 440 * 2 ** ((note - 69) / 12)


def string(note, n, rnd):
    """Plucked string (Karplus-Strong)."""
    size = int(RATE / hz(note))
    out = np.zeros(n + size, dtype="float32")
    out[:size] = rnd.uniform(-1, 1, size)
    for i in range(size, n):
        out[i] = 0.498 * (out[i - size] + out[i - size + 1])
    return out[:n] * np.linspace(1, 0.6, n)


def make_song():
    rnd, half, bar = np.random.default_rng(7), BEAT // 2, BEAT * 4
    parts = {name: np.zeros(bar * 4, dtype="float32") for name in ("Guitar", "Keyboard", "Bass", "Drums")}

    def add(name, at, sound):
        room = parts[name][at:at + len(sound)]
        room += sound[:len(room)]

    def tone(note, n, harmonics):
        t = np.arange(n) / RATE
        wave = sum(a * np.sin(2 * np.pi * hz(note) * (i + 1) * t) for i, a in enumerate(harmonics))
        return (wave * np.minimum(1, np.minimum(t * 100, (n / RATE - t) * 30))).astype("float32")

    t = np.arange(half) / RATE
    kick = np.sin(2 * np.pi * (50 * t - 2.5 * np.exp(-t * 35))) * np.exp(-t * 14)
    snare = (rnd.uniform(-1, 1, half) * 0.6 + np.sin(2 * np.pi * 190 * t) * 0.4) * np.exp(-t * 22)
    hat = np.diff(rnd.uniform(-1, 1, half + 1)) * np.exp(-t * 70)
    for b, (root, chord, lead) in enumerate(zip(ROOTS, CHORDS, LEADS)):
        strum = [string(n, half, rnd) for n in (root + 12, root + 19, root + 24)]
        low = tone(root, half, (0.6, 0.25, 0.1))
        for e in range(8):                                  # eighth notes
            at = b * bar + e * half
            add("Guitar", at, sum(strum) * (0.16 if e % 2 == 0 else 0.11))
            add("Bass", at, low * 0.5)
            add("Drums", at, (hat * 0.15).astype("float32"))
            if e in (0, 4, 5):
                add("Drums", at, (kick * 0.7).astype("float32"))
            if e in (2, 6):
                add("Drums", at, (snare * 0.45).astype("float32"))
        add("Keyboard", b * bar, sum(tone(n, bar, (0.5, 0.2, 0.1)) for n in chord) * 0.09)
        for i, note in enumerate(lead):
            add("Keyboard", b * bar + i * BEAT, tone(note, BEAT, (0.6, 0.15)) * 0.18)
    return parts


class Track:
    def __init__(self, preset):
        self.rig = g.Rig(g.default_settings())
        self.on, self.volume = True, 0.8
        self.muted, self.levels = False, [-60.0, -60.0]
        self.choose(preset)
        self.new_dsp()

    def new_dsp(self):
        """EQ, dynamics, effect and reverb: the same processing as a live channel, with no sound device."""
        self.dsp, self.settings, self.send = cl.Channel("", False, []), {}, 0

    def set(self, attr, value):
        self.settings[attr] = float(value)
        setattr(self.dsp, attr, float(value))

    def choose(self, name):
        self.rig.settings.update(g.preset(name) if name in g.PRESETS else g.default_settings())

    def render(self, mono):
        data = np.column_stack((mono, mono)).astype("float32")
        dsp = self.dsp
        data = dsp.process_audio(np, self.rig.process(np, data))
        data = dsp.apply_reverb(np, dsp.apply_effect(np, data))
        return dsp.apply_delay(np, data) * self.volume


class TestBand(QDialog):
    def __init__(self, parent=None, console=None, after=None, meter=None, style="",
                 studio=None, dialogs=()):
        super().__init__(parent)
        self.studio, self.dialog_types = studio, dialogs
        self.bus = mv.Bus(studio.cfg.get("bus_level", 0.3) if studio else 0.3)
        self.console, self.after, self.meter, self.style_text = console, after, meter, style
        self.strips, self.tone = {}, 0
        self.silent = False                                 # Mute all
        self.setWindowTitle("Test Band (speakers only, not on air)")
        self.song, self.backing, self.running, self.thread = None, None, False, None
        self.error, self.pos, self.tracks, self.dialogs = "", 0, {}, {}
        root, grid = QVBoxLayout(self), QGridLayout()
        root.addWidget(QLabel("Original worship-rock loop. Use headphones for the microphone. "
                              "Do not play it while you are live."))
        root.addLayout(grid)
        for row, (name, preset) in enumerate(START.items()):
            track = self.tracks[name] = Track(preset)
            check, box = QCheckBox(name), QComboBox()
            track.on = name != "Microphone"
            check.setChecked(track.on)
            check.toggled.connect(lambda value, t=track: setattr(t, "on", value))
            box.addItems(["No effect", *g.PRESETS])
            box.setCurrentText(preset)
            box.textActivated.connect(track.choose)
            edit = QPushButton("Edit FX and amp", autoDefault=False)
            edit.clicked.connect(lambda _=False, n=name: self.edit(n))
            volume = QSlider(Qt.Horizontal)
            volume.setRange(0, 100)
            volume.setValue(80)
            volume.valueChanged.connect(lambda v, t=track: setattr(t, "volume", v / 100))
            track.check, track.box, track.slider = check, box, volume
            for col, widget in enumerate((check, box, edit, volume)):
                grid.addWidget(widget, row, col)
        self.play = QPushButton("▶ Play test band", autoDefault=False)
        self.play.clicked.connect(lambda: self.stop() if self.running else self.start())
        load = QPushButton("Use my own backing track…", autoDefault=False)
        load.clicked.connect(self.load_file)
        default = QPushButton("Default", autoDefault=False)
        default.clicked.connect(self.reset)
        sides = QPushButton("Check left / right speaker", autoDefault=False)
        sides.clicked.connect(self.check_sides)
        self.status = QLabel()
        for widget in (self.play, default, sides, load, self.status):
            root.addWidget(widget)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.check)
        self.timer.start(60)
        # Closing this window leaves the band playing and its strips in the mixer. Only Stop ends it.

    def edit(self, name):
        self.dialogs[name] = g.RigDialog(self, name, self.tracks[name].rig)
        self.dialogs[name].show()

    def load_file(self):
        path, _ = QFileDialog.getOpenFileName(self, "Backing track", "", "Audio (*.mp3 *.wav *.m4a *.flac *.ogg)")
        if not path:
            return
        try:
            raw = subprocess.run([cl.ffmpeg_exe(), "-v", "error", "-i", path, "-t", "600", "-f", "f32le",
                                  "-ac", "2", "-ar", str(RATE), "-"], capture_output=True, check=True,
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
            self.backing = np.frombuffer(raw, "float32").reshape(-1, 2)
        except Exception as e:
            self.status.setText(f"Could not open the file: {e}")
            return
        for name in ("Guitar", "Keyboard", "Bass", "Drums"):     # the file replaces the built-in band
            self.tracks[name].check.setChecked(False)
        self.pos = 0
        self.status.setText("Backing track loaded. Press Play.")

    def block(self, mic=None):
        """The next 20 ms of the whole band."""
        if self.tone > 0:                                   # 1 second left, then 1 second right
            t = (np.arange(BLOCK) + (2 * RATE - self.tone)) / RATE
            beep = np.zeros((BLOCK, 2), dtype="float32")
            beep[:, 0 if self.tone > RATE else 1] = 0.25 * np.sin(2 * np.pi * 440 * t)
            self.tone -= BLOCK
            return beep
        total = np.zeros((BLOCK, 2), dtype="float32")
        send = np.zeros((BLOCK, 2), dtype="float32")        # to the shared reverb
        length = len(self.song["Drums"])
        for name, track in self.tracks.items():
            source = mic if name == "Microphone" else self.song[name][self.pos % length:][:BLOCK]
            track.levels = [-60.0, -60.0]
            if track.on and source is not None:
                part = track.render(source)
                if not track.muted:
                    track.levels = [max(-60.0, 20 * math.log10(float(p) + 1e-9)) for p in np.abs(part).max(axis=0)]
                    total += part
                    send += part * (track.send / 100)
        total += self.bus.reverb(np, send)
        if self.backing is not None and len(self.backing):
            part = self.backing[self.pos % len(self.backing):][:BLOCK]
            total[:len(part)] += part * 0.8
        self.pos += BLOCK
        if self.silent:
            for track in self.tracks.values():
                track.levels = [-60.0, -60.0]
            return np.zeros((BLOCK, 2), dtype="float32")
        return np.clip(total * 0.7, -1, 1)

    def run(self):
        try:
            import soundcard
            cl.com_init()
            recorder = None
            with soundcard.default_speaker().player(samplerate=RATE, channels=2, blocksize=BLOCK * 4) as player:
                try:
                    while self.running:
                        mic = None
                        if self.tracks["Microphone"].on:
                            if recorder is None:
                                recorder = soundcard.default_microphone().recorder(samplerate=RATE, channels=1,
                                                                                   blocksize=BLOCK)
                                recorder.__enter__()
                            mic = recorder.record(numframes=BLOCK)[:, 0]
                        elif recorder:
                            recorder.__exit__(None, None, None)
                            recorder = None
                        player.play(self.block(mic))
                finally:
                    if recorder:
                        recorder.__exit__(None, None, None)
        except Exception as e:
            self.error = f"Sound failed: {e}"
        self.running = False

    def start(self):
        if self.song is None:
            self.song = make_song()
        self.running, self.error, self.pos = True, "", 0
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()

    def stop(self):
        self.running, self.tone = False, 0
        if self.thread:
            self.thread.join(1)
        self.sync_strips()

    def reset(self):
        for name, track in self.tracks.items():
            track.check.setChecked(name != "Microphone")
            track.box.setCurrentText(START[name])
            track.choose(START[name])
            track.slider.setValue(80)
            if name in self.strips:
                self.strips[name][2].setChecked(False)
            track.muted = False
            track.new_dsp()
        for name in list(self.strips):                      # rebuilt with the default controls
            self.drop_strip(name)
        for dialog in self.dialogs.values():
            dialog.close()
        self.backing, self.pos = None, 0
        self.status.setText("Test band is back to default.")

    def check_sides(self):
        if not self.running:
            self.start()
        self.tone = 2 * RATE
        self.status.setText("You should hear a beep on the LEFT first, then on the RIGHT.")

    def make_strip(self, name):
        """A mixer strip for one test instrument. It is for show and control only, never on air."""
        track = self.tracks[name]
        panel = QFrame(objectName="strip")
        panel.setFixedWidth(116)
        panel.setStyleSheet(self.style_text)
        column, middle = QVBoxLayout(panel), QHBoxLayout()
        column.addWidget(QLabel(f"TEST {name}", objectName="global", alignment=Qt.AlignCenter))
        fader, meter = QSlider(Qt.Vertical), self.meter(f"test/{name}")
        fader.setRange(0, 100)
        fader.setValue(track.slider.value())
        fader.valueChanged.connect(track.slider.setValue)
        track.slider.valueChanged.connect(fader.setValue)
        middle.addWidget(fader)
        middle.addWidget(meter)
        column.addLayout(middle, 1)
        mute = QPushButton("M", objectName="mute", checkable=True)
        mute.setChecked(track.muted)
        mute.toggled.connect(lambda value: setattr(track, "muted", value))
        edit = QPushButton("FX", autoDefault=False)
        edit.clicked.connect(lambda _=False: self.edit(name))
        column.addWidget(mute)
        column.addWidget(edit)
        if self.studio:
            self.add_controls(panel, column, name)
        return panel, meter, mute

    def add_controls(self, panel, column, name):
        """The controls of a live channel strip, working on this test instrument only."""
        track = self.tracks[name]
        panel.eq = mv.Eq(lambda attr: getattr(track.dsp, attr), track.set)
        panel.inserts = mv.Inserts(lambda: track.rig.settings, lambda: self.edit(name),
                                   lambda: track.send, lambda v: setattr(track, "send", v), lambda: None)
        column.insertWidget(1, panel.eq, 0, Qt.AlignHCenter)
        column.insertWidget(2, panel.inserts)

        def button(text, action, **options):
            made = QPushButton(text, autoDefault=False, **options)
            made.clicked.connect(lambda _=False: action())
            column.addWidget(made)
            return made
        button("EQ / Dyn", lambda: self.open_processing(name))
        low = button("Low cut", lambda: track.set("highpass", low.isChecked()), objectName="lowcut")
        low.setCheckable(True)
        low.setChecked(bool(track.dsp.highpass))

        reverb, effect = QComboBox(), QComboBox()
        for text, amount in (("Reverb: off", 0.0), ("Reverb: light", 0.15),
                             ("Reverb: medium", 0.3), ("Reverb: heavy", 0.5)):
            reverb.addItem(text, amount)
        effect.addItems(list(cl.VOICE_EFFECTS))

        def choose_effect(index):
            track.set("effect", index)
            for attr in ("fx_level", "fx_p1", "fx_p2", "fx_low", "fx_high"):
                track.set(attr, cl.SOUND_DEFAULTS[attr])
        reverb.currentIndexChanged.connect(lambda _: track.set("reverb", reverb.currentData()))
        effect.currentIndexChanged.connect(choose_effect)
        for box in (reverb, effect):
            box.setMinimumContentsLength(4)
            box.view().setMinimumWidth(160)
            column.addWidget(box)
        button("Knobs…", lambda: self.open_knobs(name, effect))

        presets = QComboBox(objectName="preset")
        presets.addItems(["Preset…", *self.studio.all_presets()])
        presets.setMinimumContentsLength(4)
        presets.view().setMinimumWidth(150)

        def apply_preset(index):
            if not index:
                return
            for attr, value in zip(self.studio.DSP, self.studio.all_presets()[presets.itemText(index)]):
                track.set(attr, value)
        presets.activated.connect(apply_preset)
        column.addWidget(presets)
        button("＋ Preset", lambda: self.save_preset(name))

        def follow():                                       # shows changes made by presets and dialogs
            panel.eq.sync()
            panel.inserts.sync()
            low.setChecked(bool(track.dsp.highpass))
            nearest = min(range(reverb.count()), key=lambda i: abs(reverb.itemData(i) - track.dsp.reverb))
            for box, index in ((reverb, nearest), (effect, int(track.dsp.effect))):
                box.blockSignals(True)
                box.setCurrentIndex(index)
                box.blockSignals(False)
        panel.follow = follow
        follow()

    def open_processing(self, name):
        track = self.tracks[name]
        track.dsp.label = f"TEST {name}"
        self.dialog_types[0](self.window_of_mixer(), lambda: {name: track.dsp}, {name: track.settings}).exec()

    def open_knobs(self, name, effect):
        track = self.tracks[name]
        holder = SimpleNamespace(audio_processing_settings={name: track.settings})
        self.knobs = self.dialog_types[1](self.window_of_mixer(), holder, name, track.set, effect)
        self.knobs.show()

    def window_of_mixer(self):
        return self.studio.mixer_window

    def save_preset(self, name):
        studio, dsp = self.studio, self.tracks[name].dsp
        text, ok = QInputDialog.getText(self.window_of_mixer(), "New preset", "Preset name:")
        title = text.strip()
        if not ok or not title or title in studio.PRESETS or title == "Preset…":
            return
        presets = studio.cfg.setdefault("presets", {})
        if title in presets and QMessageBox.question(
                self.window_of_mixer(), "New preset", f"Replace {title}?") != QMessageBox.Yes:
            return
        presets[title] = [getattr(dsp, attr) for attr in studio.DSP]
        for box in self.window_of_mixer().findChildren(QComboBox, "preset"):
            if box.findText(title) < 0:
                box.addItem(title)
        try:
            safe_store.write_text(studio.data / "camera_settings.json", json.dumps(studio.cfg, indent=2))
        except OSError as e:
            self.status.setText(f"Preset not saved: {e}")

    def drop_strip(self, name):
        panel = self.strips.pop(name)[0]
        self.console.removeWidget(panel)
        panel.setParent(None)
        panel.deleteLater()

    def sync_strips(self):
        """Shows a strip for each ticked instrument while the band plays, and removes the others."""
        if self.console is None:
            return
        for name, track in self.tracks.items():
            wanted = self.running and track.on
            if wanted and name not in self.strips:
                self.strips[name] = self.make_strip(name)
                self.console.insertWidget(self.console.indexOf(self.after) + len(self.strips), self.strips[name][0])
            elif not wanted and name in self.strips:
                self.drop_strip(name)
        for name, (panel, meter, _mute) in self.strips.items():
            if hasattr(panel, "follow"):
                panel.follow()
            meter.set_levels(self.tracks[name].levels)

    def check(self):
        self.sync_strips()
        self.play.setText("■ Stop" if self.running else "▶ Play test band")
        if self.error:
            self.status.setText(self.error)
