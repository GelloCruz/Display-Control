"""Input Monitor: live meters for any Windows recording device, one row per channel it reports.

Listens in shared mode and changes nothing in the stream, recording or mixer."""
import collections, math, threading, time

from PySide6.QtCore import Qt, QRectF, QTimer
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QComboBox, QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

import camera_live as cl

RATE, BLOCK, FLOOR, SIGNAL = 48000, 960, -60.0, -50.0


def db(value):
    return max(FLOOR, 20 * math.log10(float(value) + 1e-9))


class Reader:
    """One background thread: lists the inputs, or records one of them."""
    def __init__(self, device_id=None):
        self.device_id, self.alive, self.error = device_id, True, ""
        self.devices, self.done = [], False             # [(id, name, channels)]
        self.peaks, self.rms, self.history = [], [], []
        self.clipped, self.updated = [], time.monotonic()
        self.lock = threading.Lock()
        self.thread = threading.Thread(target=self.run, name="audio-input-meter", daemon=True)
        self.thread.start()

    def stop(self, timeout=1.0):
        """Stop recording and wait briefly for the recorder loop to release its device."""
        self.alive = False
        if self.thread.is_alive() and threading.current_thread() is not self.thread:
            self.thread.join(timeout=max(0.0, float(timeout)))
        return not self.thread.is_alive()

    def run(self):
        try:
            import numpy
            import soundcard                            # first: it fails if COM was already started
            cl.com_init()
            if self.device_id is None:
                self.devices = [(m.id, m.name, m.channels)
                                for m in soundcard.all_microphones(include_loopback=False)]
                return
            device = soundcard.get_microphone(self.device_id)
            count = device.channels
            with device.recorder(samplerate=RATE, channels=count, blocksize=BLOCK) as rec:
                while self.alive:
                    data = rec.record(numframes=BLOCK)
                    if len(data):
                        self.take(numpy, data.reshape(len(data), -1))
        except Exception as e:
            self.error = str(e) or type(e).__name__
        finally:
            self.done = True

    def take(self, numpy, data):
        if data.shape[1] == 2:                          # third row: the stereo mix
            data = numpy.column_stack((data, data.mean(axis=1)))
        peaks = numpy.abs(data).max(axis=0)
        rms = numpy.sqrt(numpy.square(data).mean(axis=0))
        with self.lock:
            if not self.history:
                self.history = [collections.deque(maxlen=200) for _ in peaks]
                self.clipped = [0.0] * len(peaks)
            now = self.updated = time.monotonic()
            self.peaks, self.rms = [db(p) for p in peaks], [db(r) for r in rms]
            for i, p in enumerate(peaks):
                self.history[i].append(self.peaks[i])
                if p >= 0.999:
                    self.clipped[i] = now

    def snapshot(self):
        with self.lock:
            return [(p, r, list(h), time.monotonic() - c < 2)
                    for p, r, h, c in zip(self.peaks, self.rms, self.history, self.clipped)]


class Meters(QWidget):
    def __init__(self):
        super().__init__()
        self.rows, self.names, self.only = [], [], -1
        self.setMinimumSize(520, 260)

    def paintEvent(self, _):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#111418"))
        shown = [i for i in range(len(self.rows)) if self.only in (-1, i)]
        if not shown:
            return
        height, width = self.height() / len(shown), self.width() - 12
        part = lambda level: (level - FLOOR) / -FLOOR
        for n, i in enumerate(shown):
            peak, rms, history, clipped = self.rows[i]
            y = n * height
            state = "CLIPPING" if clipped else "signal" if peak > SIGNAL else "silent"
            color = QColor("#e5484d" if clipped else "#3dd68c" if peak > SIGNAL else "#697177")
            p.setPen(color)
            p.drawText(QRectF(6, y, width, 16), Qt.AlignLeft,
                       f"{self.names[i]}   peak {peak:.1f} dB   RMS {rms:.1f} dB   {state}")
            p.fillRect(QRectF(6, y + 17, width * part(rms), 7), color)
            p.fillRect(QRectF(6 + width * part(peak) - 2, y + 17, 2, 7), color)
            tall, step = max(0, height - 30), width / 200
            for x, level in enumerate(history):
                h = tall * part(level)
                p.fillRect(QRectF(6 + x * step, y + 27 + tall - h, step, h), QColor("#2b6cb0"))


class InputMonitor(QDialog):
    def __init__(self, parent, store):
        super().__init__(parent)
        self.setWindowTitle("Input Monitor")
        self.resize(720, 520)
        self.store, self.reader, self.lister = store, None, None
        self.device_box, self.view_box, self.info = QComboBox(), QComboBox(), QLabel()
        self.info.setWordWrap(True)
        self.meters = Meters()
        refresh = QPushButton("Refresh")
        refresh.clicked.connect(self.refresh)
        top = QHBoxLayout()
        top.addWidget(self.device_box, 1)
        top.addWidget(self.view_box)
        top.addWidget(refresh)
        layout = QVBoxLayout(self)
        layout.addLayout(top)
        layout.addWidget(self.meters, 1)
        layout.addWidget(self.info)
        self.device_box.activated.connect(self.select)
        self.view_box.currentIndexChanged.connect(lambda i: setattr(self.meters, "only", i - 1))
        self.timer = QTimer(self, timeout=self.tick, interval=33)

    def showEvent(self, e):
        super().showEvent(e)
        if not e.spontaneous():
            self.refresh()
            self.timer.start()

    def hideEvent(self, e):
        super().hideEvent(e)
        if not e.spontaneous():
            self.stop()

    def stop(self):
        self.timer.stop()
        if self.reader:
            self.reader.stop()
        if self.lister:
            self.lister.stop()
        self.reader = self.lister = None

    def refresh(self):
        self.info.setText("Looking for audio inputs…")
        self.lister = Reader()

    def select(self, _=None):
        if self.reader:
            self.reader.stop()
        self.reader, self.meters.rows = None, []
        self.view_box.clear()
        data = self.device_box.currentData()
        if data:
            device_id, count = data
            names = ["Left", "Right", "Stereo mix"] if count == 2 else [f"Channel {i + 1}" for i in range(count)]
            self.meters.names = names
            self.view_box.addItems(["All channels"] + names)
            self.store.setValue("monitor_device", device_id)
            self.reader = Reader(device_id)
        self.meters.update()

    def tick(self):
        if self.lister and self.lister.done:
            found, error, self.lister = self.lister.devices, self.lister.error, None
            self.device_box.clear()
            for device_id, name, count in found:
                self.device_box.addItem(f"{name}  ({count} ch)", (device_id, count))
            saved = self.store.value("monitor_device", "")
            ids = [d[0] for d in found]
            if saved in ids:
                self.device_box.setCurrentIndex(ids.index(saved))
            self.select()
            if not found:
                self.info.setText(f"No audio input found. {error}")
        if self.reader:
            self.meters.rows = self.reader.snapshot()
            stale = time.monotonic() - self.reader.updated > 2
            if self.reader.error:
                self.meters.rows, text = [], f"Cannot read this device: {self.reader.error}"
            elif stale:
                self.meters.rows, text = [], "No audio data. Check the connection, then press Refresh."
            else:
                text = "Live input. Channels shown are the ones Windows reports for this device."
            self.info.setText(text)
            self.meters.update()
