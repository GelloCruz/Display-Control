"""Live Production Studio: Preview and Program, several cameras, picture-in-picture,
lower thirds, overlays and transitions.

The studio draws inside the Camera & Live picture, which is exactly what gets recorded and sent
to Facebook, so whatever is on Program is what viewers see. Until the studio is opened,
Camera & Live works as before."""
import json
import time

from PySide6.QtCore import QByteArray, Qt, QObject, QPointF, QRectF, QTimer
from PySide6.QtGui import (QColor, QFont, QFontMetricsF, QImage, QKeySequence, QPainter, QPen, QPainterPath,
                           QPixmap, QShortcut)
from PySide6.QtMultimedia import QCamera, QMediaCaptureSession, QMediaDevices, QVideoSink
from PySide6.QtWidgets import (QDockWidget, QCheckBox, QComboBox, QFileDialog, QFrame, QGraphicsItem, QHBoxLayout, QLabel,
                               QLineEdit, QListWidget, QMainWindow, QMessageBox, QPushButton, QScrollArea,
                               QSlider, QTabWidget, QVBoxLayout, QWidget)

TRANSITIONS = ("Fade", "Cut", "Fade through black", "Slide", "Wipe", "Zoom")
PLACES = {"Top left": (0, 0), "Top right": (1, 0), "Bottom left": (0, 1), "Bottom right": (1, 1)}
FULL_FRAME = "Full frame"
MAX_CAMERAS = 8


def device_key(device):
    return bytes(device.id()).hex()


def new_state(main=""):
    """What one screen (Preview or Program) shows."""
    return {"main": main, "pip": None, "lower": None, "graphic": None}
    # pip = (camera, x, y, width share)   lower = (name, line two, colour)   graphic = (file, place, size %)


class Feed(QObject):
    """One open camera. The newest picture is converted only when somebody draws it."""

    def __init__(self, device, changed):
        super().__init__()
        self.device, self.key, self.changed = device, device_key(device), changed
        self.name = device.description()
        self.camera = self.session = self.sink = None
        self.frame = None
        self._image, self._stale = QImage(), False
        self.last = 0.0
        self.error = ""
        self.tries = 0
        self.retry = QTimer(self, singleShot=True, timeout=self.start)

    def start(self):
        self.stop()
        self.error = ""
        camera = self.camera = QCamera(self.device)
        good = [f for f in self.device.videoFormats()
                if f.maxFrameRate() >= 29 and f.resolution().height() <= 720]
        if good:
            camera.setCameraFormat(max(good, key=lambda f: (f.resolution().height(), f.resolution().width())))
        camera.errorOccurred.connect(self.failed)
        self.session, self.sink = QMediaCaptureSession(), QVideoSink()
        self.sink.videoFrameChanged.connect(self.receive)
        self.session.setVideoSink(self.sink)
        self.session.setCamera(camera)
        camera.start()

    def receive(self, frame):
        if frame.isValid():
            self.frame, self._stale, self.last, self.error, self.tries = frame, True, time.monotonic(), "", 0
            self.changed()

    def failed(self, *details):
        self.error = str(details[-1] or "Camera error")
        self.tries += 1
        self.retry.start(min(1500 * 2 ** min(self.tries - 1, 4), 15000))

    def image(self):
        if self._stale:
            picture = self.frame.toImage()
            if not picture.isNull():
                self._image = picture          # a bad frame keeps the previous picture on air
            self._stale = False
        return self._image

    def status(self):
        if self.error:
            return "Error, retrying"
        if not self.last:
            return "Starting…"
        return "No signal" if time.monotonic() - self.last > 3 else "Ready"

    def stop(self):
        self.retry.stop()
        if self.camera:
            self.camera.stop()
            self.session.setCamera(None)
        self.camera = self.session = self.sink = None


# ---------- drawing ----------
def draw_fit(painter, image, box, fill):
    """Fit the whole picture inside box, or fill the box and crop the sides."""
    if image.isNull():
        return
    scale = (max if fill else min)(box.width() / image.width(), box.height() / image.height())
    w, h = image.width() * scale, image.height() * scale
    target = QRectF(box.center().x() - w / 2, box.center().y() - h / 2, w, h)
    painter.save()
    painter.setClipRect(box, Qt.IntersectClip)
    painter.drawImage(target, image)
    painter.restore()


def pip_rect(frame, image, x, y, share):
    ratio = image.width() / image.height() if not image.isNull() else 16 / 9
    gap = frame.width() * 0.02
    w = min(frame.width() * share, (frame.height() - 2 * gap) * ratio)
    h = w / ratio
    return QRectF(gap + x * max(0, frame.width() - w - 2 * gap), gap + y * max(0, frame.height() - h - 2 * gap), w, h)


LAYOUTS = ("Bar", "Centered", "Full-width banner", "Two-tone", "Minimal")


def lower_parts(frame, title, line, colour, layout="Bar", x=None, y=None, scale=100):
    """Fonts, fitted text and the box of the lower third. x, y are None until it is moved."""
    unit = min(frame.width(), frame.height()) / 720 * scale / 100
    big, small = QFont("Segoe UI"), QFont("Segoe UI")
    big.setPixelSize(max(8, round(40 * unit)))
    big.setBold(True)
    small.setPixelSize(max(6, round(26 * unit)))
    room = min(frame.width() * 0.78, frame.width() - 56 * unit)
    title = QFontMetricsF(big).elidedText(title, Qt.ElideRight, room)
    line = QFontMetricsF(small).elidedText(line, Qt.ElideRight, room)
    width = max(QFontMetricsF(big).horizontalAdvance(title), QFontMetricsF(small).horizontalAdvance(line),
                260 * unit) + 48 * unit
    if layout == "Full-width banner":
        width = frame.width()
    width = min(width, frame.width())
    height = (100 if line else 66) * unit
    if x is None:                                     # default place for the layout
        left = {"Centered": (frame.width() - width) / 2, "Full-width banner": 0}.get(layout, frame.width() * 0.04)
        top = frame.height() * 0.84 - height          # stays above the lyric line
    else:
        left, top = x * (frame.width() - width), y * (frame.height() - height)
    return unit, big, small, title, line, QRectF(frame.x() + left, frame.y() + top, width, height)


def draw_lower_third(painter, frame, title, line, colour, layout="Bar", x=None, y=None, scale=100):
    unit, big, small, title, line, box = lower_parts(frame, title, line, colour, layout, x, y, scale)
    dark, accent = QColor(10, 12, 18, 215), QColor(colour)
    first = "#ffffff"
    if layout == "Two-tone":
        split = (66 if line else box.height() / unit) * unit
        painter.fillRect(QRectF(box.x(), box.y(), box.width(), split), accent)
        painter.fillRect(QRectF(box.x(), box.y() + split, box.width(), box.height() - split), dark)
        first = "#101115" if accent.lightness() > 120 else "#ffffff"
    elif layout != "Minimal":
        painter.fillRect(box, dark)
    if layout == "Bar":
        painter.fillRect(QRectF(box.x(), box.y(), 10 * unit, box.height()), accent)
    elif layout in ("Centered", "Full-width banner", "Minimal"):
        painter.fillRect(QRectF(box.x(), box.bottom() - 6 * unit, box.width(), 6 * unit), accent)
    # drawn as shapes, like the lyric line: the same on the graphics card, on Preview and in the live picture
    for text, font, colour_of_text, offset in ((title, big, first, 8), (line, small, "#d5d9e2", 56)):
        if not text:
            continue
        metrics = QFontMetricsF(font)
        room_high = (52 if font is big else 36) * unit
        left = box.x() + 28 * unit
        if layout in ("Centered", "Full-width banner"):
            left = box.center().x() - metrics.horizontalAdvance(text) / 2
        path = QPainterPath()
        path.addText(left, box.y() + offset * unit + (room_high + metrics.ascent() - metrics.descent()) / 2,
                     font, text)
        if layout == "Minimal":                       # shadow keeps the text readable without a box
            painter.fillPath(path.translated(2 * unit, 2 * unit), QColor(0, 0, 0, 200))
        painter.fillPath(path, QColor(colour_of_text))


def lower_third_image(width, height, *value):
    """The lower third as a see-through picture, made with the processor. The graphics card then only
    has to copy it, which is light while live."""
    image = QImage(width, height, QImage.Format_ARGB32_Premultiplied)
    image.fill(Qt.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.Antialiasing)
    draw_lower_third(painter, QRectF(0, 0, width, height), *value)
    painter.end()
    return image


def graphic_rect(frame, image, place, size):
    w = frame.width() * size / 100
    h = w * image.height() / image.width()
    if h > frame.height() * 0.9:
        w, h = w * frame.height() * 0.9 / h, frame.height() * 0.9
    x, y = place if isinstance(place, tuple) else PLACES.get(place, (1, 0))      # tuple = dragged
    gap = frame.width() * 0.02
    return QRectF(gap + x * (frame.width() - w - 2 * gap), gap + y * (frame.height() - h - 2 * gap), w, h)


STYLE = """
QMainWindow, QWidget#studio { background:#0f1116; }
QWidget { color:#e6e8ee; }
QFrame#card { background:#181b22; border:1px solid #2a2f3a; border-radius:12px; }
QLabel#previewTag, QLabel#programTag { color:white; font-weight:700; padding:4px 12px; border-radius:6px; }
QLabel#previewTag { background:#15803d; }
QLabel#programTag { background:#c62828; }
QPushButton { background:#2b303b; border:1px solid #3a404d; border-radius:8px; padding:8px 14px; }
QPushButton:hover { border-color:#6b8cff; }
QPushButton:disabled { color:#777d8a; }
QComboBox, QLineEdit, QListWidget { background:#12141a; border:1px solid #343a46; border-radius:8px; padding:6px; }
QScrollArea, QScrollArea > QWidget > QWidget { background:#181b22; border:none; }
QTabWidget::pane { border:1px solid #2a2f3a; border-radius:10px; background:#181b22; }
QDockWidget { font-weight:700; }
QDockWidget::title { background:#222733; padding:6px 10px; border-radius:6px; }
QMainWindow::separator { background:#0f1116; width:7px; height:7px; }
QMainWindow::separator:hover { background:#4f7cff; }
QTabBar::tab { background:transparent; padding:9px 14px; border-bottom:2px solid transparent; }
QTabBar::tab:selected { border-bottom:2px solid #4f7cff; font-weight:700; }
"""


PRESETS = {
    "Default": None,
    "Big Program": ((("preview", "sources"), ("program", "controls", "tools")), (600, 1300),
                    ((400, 500), (600, 130, 260))),
    "Big Preview": ((("preview", "controls", "tools"), ("program", "sources")), (1300, 600),
                    ((600, 130, 260), (400, 500))),
    "Tools on the side": ((("preview", "controls", "sources"), ("program",), ("tools",)), (700, 700, 380),
                          ((500, 130, 250), (900,), (900,))),
    "Cameras on top": ((("sources", "preview", "controls"), ("tools", "program")), (900, 900),
                       ((260, 450, 130), (320, 500))),
}


class Painter:
    """Draws a state. Used by the live picture and by the Preview screen, so both look the same."""

    def __init__(self, studio):
        self.studio = studio
        self.graphics = {}
        self.titles = {}

    def lower(self, frame, value):
        key = (round(frame.width()), round(frame.height()), *value)
        if key not in self.titles:
            if len(self.titles) > 12:              # typing makes many; keep only a few
                self.titles.clear()
            self.titles[key] = lower_third_image(*key)
        return self.titles[key]

    def graphic(self, path):
        if path not in self.graphics:
            self.graphics[path] = QImage(path)
        return self.graphics[path]

    def camera(self, painter, frame, key, fill):
        painter.fillRect(frame, Qt.black)
        feed = self.studio.feeds.get(key)
        if feed:
            draw_fit(painter, feed.image(), frame, fill)

    def element(self, painter, frame, name, value):
        if value is None:
            return
        if name == "pip":
            key, x, y, share = value
            feed = self.studio.feeds.get(key)
            if feed and not feed.image().isNull():
                box = pip_rect(frame, feed.image(), x, y, share)
                painter.fillRect(box.adjusted(-3, -3, 3, 3), Qt.white)
                painter.drawImage(box, feed.image())
        elif name == "lower":
            painter.drawImage(frame, self.lower(frame, value))
        else:
            path, place, size = value
            image = self.graphic(path)
            if image.isNull():
                return
            if place == FULL_FRAME:
                draw_fit(painter, image, frame, False)
            else:
                painter.drawImage(graphic_rect(frame, image, place, size), image)

    def back(self, painter, frame, old, new, t, kind, fill):
        """The main camera, with the transition."""
        if t >= 1 or old["main"] == new["main"]:
            return self.camera(painter, frame, new["main"], fill)
        painter.save()
        painter.setClipRect(frame, Qt.IntersectClip)
        if kind == "Fade through black":
            self.camera(painter, frame, (old if t < 0.5 else new)["main"], fill)
            painter.fillRect(frame, QColor(0, 0, 0, round(255 * (1 - abs(2 * t - 1)))))
        elif kind == "Slide":
            for key, offset in ((old["main"], -t), (new["main"], 1 - t)):
                self.camera(painter, frame.translated(offset * frame.width(), 0), key, fill)
        else:
            self.camera(painter, frame, old["main"], fill)
            if kind == "Wipe":
                painter.setClipRect(QRectF(frame.x(), frame.y(), frame.width() * t, frame.height()), Qt.IntersectClip)
            else:
                painter.setOpacity(painter.opacity() * t)
                if kind == "Zoom":
                    k = 0.6 + 0.4 * t
                    frame = QRectF(frame.center().x() - frame.width() * k / 2,
                                   frame.center().y() - frame.height() * k / 2, frame.width() * k, frame.height() * k)
            self.camera(painter, frame, new["main"], fill)
        painter.restore()

    def front(self, painter, frame, old, new, t):
        """Picture-in-picture, overlay and lower third: whatever changes fades out and in."""
        for name in ("pip", "graphic", "lower"):
            if t >= 1 or old[name] == new[name]:
                self.element(painter, frame, name, new[name])
                continue
            for value, strength in ((old[name], 1 - t), (new[name], t)):
                painter.save()
                painter.setOpacity(painter.opacity() * strength)
                self.element(painter, frame, name, value)
                painter.restore()


class Layer(QGraphicsItem):
    """A part of the studio inside the live picture."""

    def __init__(self, studio, front, z):
        super().__init__(studio.main.frame)
        self.studio, self.is_front = studio, front
        self.setZValue(z)
        self.setAcceptedMouseButtons(Qt.NoButton)

    def boundingRect(self):
        return self.parentItem().rect()

    def paint(self, painter, option, widget=None):
        s = self.studio
        frame, t = self.boundingRect(), s.progress()
        painter.save()
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        painter.setClipRect(frame, Qt.IntersectClip)
        if self.is_front:
            s.painter.front(painter, frame, s.before, s.program, t)
        else:
            s.painter.back(painter, frame, s.before, s.program, t, s.kind, s.fill())
        painter.restore()


class Monitor(QWidget):
    """The Preview or the Program screen in the studio window."""

    def __init__(self, studio, program):
        super().__init__()
        self.studio, self.program = studio, program
        self.target = QRectF()
        self.drag = None
        self.setMinimumSize(320, 180)

    def paintEvent(self, _):
        s, main = self.studio, self.studio.main
        frame = main.frame.rect()
        k = min((self.width() - 8) / frame.width(), (self.height() - 8) / frame.height())
        self.target = QRectF((self.width() - frame.width() * k) / 2, (self.height() - frame.height() * k) / 2,
                             frame.width() * k, frame.height() * k)
        p = QPainter(self)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.fillRect(self.rect(), QColor("#181b22"))
        if self.program:
            if main.proc and len(main.latest) == main.size[0] * main.size[1] * 4:
                # the very picture being sent
                p.drawImage(self.target, QImage(main.latest, main.size[0], main.size[1], QImage.Format_ARGB32))
            else:
                main.handles.suppress_output = True
                main.view.scene().render(p, self.target, frame)
                main.handles.suppress_output = False
        elif s.on:
            p.translate(self.target.topLeft())
            p.scale(k, k)
            p.setClipRect(frame)
            s.painter.camera(p, frame, s.preview["main"], s.fill())
            if main.overlay.isVisible():                    # the pinned screen, if any
                shot = main.overlay.video.videoSink().videoFrame().toImage()
                draw_fit(p, shot, main.overlay.box(), False)
            s.painter.front(p, frame, s.preview, s.preview, 1)
            path = main.caption.path()
            if not path.isEmpty():                          # the lyric line
                p.translate(main.caption.pos())
                p.scale(main.caption.scale(), main.caption.scale())
                p.setPen(main.caption.pen())
                p.setBrush(main.caption.brush())
                p.drawPath(path)
        if not self.program and s.on:                     # resize squares, on Preview only
            p.setClipping(False)
            for _, box in self.boxes():
                p.setPen(QColor("#22a55a"))
                p.setBrush(Qt.NoBrush)
                p.drawRect(box)
                p.fillRect(self.handle(box), QColor("#ffffff"))
        p.resetTransform()
        p.setClipping(False)
        p.setPen(QColor("#e5484d" if self.program else "#22a55a"))
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor("#e5484d" if self.program else "#22a55a"), 2))
        p.drawRect(self.target.adjusted(-2, -2, 2, 2))

    # move and resize what is shown on Preview: drag the box, or its bottom-right square
    def point(self, event):
        frame = self.studio.main.frame.rect()
        k = self.target.width() / frame.width()
        return (event.position() - self.target.topLeft()) / k

    def boxes(self):
        """What can be adjusted, topmost first."""
        s = self.studio
        frame, state, found = s.main.frame.rect(), s.preview, []
        if state["lower"]:
            found.append(("lower", lower_parts(frame, *state["lower"])[-1]))
        if state["graphic"] and state["graphic"][1] != FULL_FRAME:
            image = s.painter.graphic(state["graphic"][0])
            if not image.isNull():
                found.append(("graphic", graphic_rect(frame, image, *state["graphic"][1:])))
        pip = state["pip"]
        if pip and pip[0] in s.feeds and not s.feeds[pip[0]].image().isNull():
            found.append(("pip", pip_rect(frame, s.feeds[pip[0]].image(), *pip[1:])))
        return found

    def handle(self, box):
        size = 14 * self.studio.main.frame.rect().width() / max(1, self.target.width())
        return QRectF(box.right() - size, box.bottom() - size, size, size)

    def mousePressEvent(self, e):
        if self.program or self.target.isEmpty() or not self.studio.on:
            return
        at = self.point(e)
        for name, box in self.boxes():
            if box.contains(at):
                self.drag = (name, self.handle(box).contains(at), at, QRectF(box))
                return

    def mouseMoveEvent(self, e):
        s = self.studio
        if self.drag is None or not s.preview[self.drag[0]]:
            return
        name, resizing, start, box = self.drag
        frame, moved = s.main.frame.rect(), self.point(e) - start
        if resizing:
            ratio = max(0.1, (box.width() + moved.x()) / box.width())
            slider = {"pip": s.pip_size, "graphic": s.graphic_size, "lower": s.lower_size}[name]
            if not hasattr(self, "from_size"):
                self.from_size = slider.value()
            slider.blockSignals(True)
            slider.setValue(round(self.from_size * ratio))
            slider.blockSignals(False)
            left, top = box.x(), box.y()              # the top-left corner stays put
        else:
            left, top = box.x() + moved.x(), box.y() + moved.y()
        s.preview[name] = s.element_value(name)
        now = dict(self.boxes()).get(name)
        if now is None:
            return
        gap = 0 if name == "lower" else frame.width() * 0.02
        x = min(1, max(0, (left - gap) / max(1, frame.width() - now.width() - 2 * gap)))
        y = min(1, max(0, (top - gap) / max(1, frame.height() - now.height() - 2 * gap)))
        if name == "pip":
            s.pip_at = [x, y]
        else:
            s.saved[name + "_at"] = [x, y]
        s.preview[name] = s.element_value(name)
        self.update()

    def mouseReleaseEvent(self, _):
        if self.drag is not None:
            self.drag = None
            self.__dict__.pop("from_size", None)
            self.studio.save()


class Tile(QFrame):
    """One camera source with its buttons."""

    def __init__(self, studio, number, key, name):
        super().__init__(objectName="tile")
        self.key, self.number = key, number
        self.setFixedWidth(180)
        column = QVBoxLayout(self)
        column.setContentsMargins(6, 6, 6, 6)
        self.use = QCheckBox(f"{number}. {name}"[:24])
        self.use.setToolTip(name)
        self.use.setChecked(key not in studio.unused)
        self.use.toggled.connect(lambda on: studio.use_camera(key, on))
        self.picture = QLabel(alignment=Qt.AlignCenter)
        self.picture.setFixedSize(166, 94)
        self.picture.setStyleSheet("background:black;color:#aaa")
        self.note = QLabel()
        keys = QHBoxLayout()
        self.preview, self.cut = QPushButton("Preview"), QPushButton("Cut")
        self.cut.setToolTip("Put this camera on air immediately")
        self.preview.clicked.connect(lambda: studio.to_preview(key))
        self.cut.clicked.connect(lambda: studio.cut_to(key))
        keys.addWidget(self.preview)
        keys.addWidget(self.cut)
        for widget in (self.use, self.picture, self.note):
            column.addWidget(widget)
        column.addLayout(keys)


class Controller(QObject):
    """The studio: its cameras, its two states and its window."""

    def __init__(self, main):
        super().__init__(main)
        self.main = main
        try:
            self.saved = json.loads(main.store.value("studio_v1", "{}"))
        except (TypeError, ValueError):
            self.saved = {}
        self.on = False
        self.window = None
        self.feeds, self.tiles, self.layers = {}, {}, []
        self.unused = set(self.saved.get("unused", []))
        self.docks = []
        self.pip_at = self.saved.get("pip_at", [1, 1])
        self.preview, self.program, self.before = new_state(), new_state(), new_state()
        self.kind, self.began, self.length = "Cut", 0.0, 0.5
        self.painter = Painter(self)
        self.dirty = False
        self.ticks = 0
        self.timer = QTimer(self, timeout=self.tick, interval=33)
        self.devices = QMediaDevices(self)
        self.devices.videoInputsChanged.connect(self.sync_cameras)

    def fill(self):
        return self.main.store.value("aspect", "16:9") != "16:9"

    def progress(self):
        if self.kind == "Cut":
            return 1.0
        return min(1.0, (time.monotonic() - self.began) / self.length)

    # ----- turning the studio on and off -----
    def open(self):
        if not self.on and not self.turn_on():
            return
        if self.window is None:
            self.build()
        self.window.show()
        self.window.raise_()
        self.window.activateWindow()

    def turn_on(self):
        main = self.main
        if main.proc:
            QMessageBox.information(main, "Live Studio", "Open the studio before you go live or record.\n"
                                    "Press Stop first: the cameras have to be reopened.")
            return False
        devices = QMediaDevices.videoInputs()
        if not devices:
            QMessageBox.information(main, "Live Studio", "No camera was found. Connect a camera first.")
            return False
        chosen = main.selected_camera_id
        first = bytes(chosen).hex() if chosen else device_key(devices[0])
        self.unused.discard(first)
        self.on = True
        main.camera_retry_timer.stop()
        if main.camera:                     # a camera can only be opened once
            main.camera.stop()
            main.camera = None
            main.session.setCamera(None)
        main.video.hide()
        main.camera_box.setEnabled(False)
        main.camera_box.setToolTip("Cameras are switched in the Live Studio")
        self.preview, self.program = new_state(first), new_state(first)
        self.before = dict(self.program)
        self.layers = [Layer(self, False, -1), Layer(self, True, 4)]
        if self.window:                     # opened before: start with nothing switched on
            for check in self.checks.values():
                check.blockSignals(True)
                check.setChecked(False)
                check.blockSignals(False)
        self.sync_cameras()
        self.timer.start()
        return True

    def turn_off(self):
        if not self.on:
            return
        if self.main.proc:
            QMessageBox.information(self.window, "Live Studio", "Press Stop before turning the studio off.")
            return
        self.shutdown()
        main = self.main
        for layer in self.layers:
            main.view.scene().removeItem(layer)
        self.layers = []
        main.video.show()
        main.camera_box.setEnabled(True)
        main.camera_box.setToolTip("")
        main.set_camera(main.camera_box.currentIndex())
        if self.window:
            self.window.close()

    def shutdown(self):
        self.timer.stop()
        for feed in self.feeds.values():
            feed.stop()
        self.feeds = {}
        self.on = False

    def aspect_changed(self):
        for layer in self.layers:
            layer.prepareGeometryChange()
            layer.update()

    # ----- cameras -----
    def cameras(self):
        """[(key, name, device)], with numbers added to cameras of the same model."""
        found, seen = [], {}
        for device in QMediaDevices.videoInputs()[:MAX_CAMERAS]:
            name = device.description()
            seen[name] = seen.get(name, 0) + 1
            found.append((device_key(device), name if seen[name] == 1 else f"{name} ({seen[name]})", device))
        return found

    def sync_cameras(self):
        if not self.on:
            return
        found = self.cameras()
        present = {key for key, _, _ in found}
        kept = (self.program["main"], self.preview["main"])
        for key in [k for k in self.feeds if k not in present]:     # unplugged
            self.feeds[key].stop()
            if key not in kept:             # on air it freezes on the last picture instead of going black
                del self.feeds[key]
        for key, name, device in found:
            feed = self.feeds.get(key)
            if feed and not feed.camera:    # plugged back in
                feed.device = device
                feed.start()
            elif not feed and key not in self.unused:
                feed = self.feeds[key] = Feed(device, self.mark_dirty)
                feed.name = name
                feed.start()
        if self.window:
            self.build_tiles()

    def use_camera(self, key, on):
        if not on and key in (self.program["main"], (self.program["pip"] or ("",))[0]):
            self.message("That camera is on air. Switch to another one first.")
            self.tiles[key].use.blockSignals(True)
            self.tiles[key].use.setChecked(True)
            self.tiles[key].use.blockSignals(False)
            return
        if on:
            self.unused.discard(key)
        else:
            self.unused.add(key)
            if key in self.feeds:
                self.feeds.pop(key).stop()
        self.save()
        self.sync_cameras()

    def mark_dirty(self):
        self.dirty = True

    # ----- switching -----
    def put_on_air(self, state, kind):
        """The one place where Program changes."""
        self.before = dict(self.program)
        self.program = dict(state)
        self.kind, self.began = kind, time.monotonic()
        self.length = self.saved.get("length", 500) / 1000
        self.redraw()

    def ready(self, key):
        feed = self.feeds.get(key)
        if feed and not feed.image().isNull():
            return True
        self.message("That camera has no picture yet.")
        return False

    def to_preview(self, key):
        if key in self.feeds:
            self.preview["main"] = key
            self.redraw()

    def cut_to(self, key):
        if self.ready(key):
            self.put_on_air(dict(self.program, main=key), "Cut")

    def take(self, kind=None):
        """Preview goes on air. The camera that was on air moves to Preview, so Take switches back."""
        if self.preview["main"] != self.program["main"] and not self.ready(self.preview["main"]):
            return
        old = self.program["main"]
        changed = self.preview["main"] != old
        self.put_on_air(self.preview, kind or self.transition_box.currentText())
        if changed:
            self.preview["main"] = old

    # ----- picture-in-picture, lower third, overlay -----
    def element_value(self, name):
        if name == "pip":
            key = self.pip_camera.currentData()
            return (key, self.pip_at[0], self.pip_at[1], self.pip_size.value() / 100) if key else None
        if name == "lower":
            title = self.title.text().strip()
            if not title:
                return None
            x, y = self.saved.get("lower_at") or (None, None)
            return (title, self.line.text().strip(), self.colour.currentData(), self.layout_box.currentText(),
                    x, y, self.lower_size.value())
        path = self.saved.get("graphic", "")
        at = self.saved.get("graphic_at")
        place = self.place.currentText()
        if at and place != FULL_FRAME:
            place = tuple(at)
        return (path, place, self.graphic_size.value()) if path else None

    def set_preview(self, name, on):
        value = self.element_value(name) if on else None
        if on and value is None:
            self.message({"pip": "Choose a camera for the small picture.", "lower": "Type a name or title first.",
                          "graphic": "Choose an image first."}[name])
            self.checks[name].setChecked(False)
            return
        self.preview[name] = value
        self.redraw()

    def on_air(self, name, show):
        """Show or hide one item on air right away, with a short fade."""
        value = self.element_value(name) if show else None
        if show and value is None:
            self.set_preview(name, True)           # explains what is missing
            return
        self.checks[name].blockSignals(True)
        self.checks[name].setChecked(show)
        self.checks[name].blockSignals(False)
        self.preview[name] = value
        self.put_on_air(dict(self.program, **{name: value}), "Fade")

    def edited(self, name):
        """A setting changed: update Preview. What is on air stays until Take or 'Show on air'."""
        self.save()
        if self.checks[name].isChecked():
            self.preview[name] = self.element_value(name)
            self.redraw()

    def choose_graphic(self):
        path, _ = QFileDialog.getOpenFileName(self.window, "Choose an overlay or logo", "",
                                              "Images (*.png *.jpg *.jpeg *.bmp *.webp)")
        if not path:
            return
        if QImage(path).isNull():
            self.message("That image could not be opened.")
            return
        self.saved["graphic"] = path
        self.painter.graphics.pop(path, None)
        self.graphic_name.setText(path.replace("\\", "/").rsplit("/", 1)[-1])
        self.edited("graphic")

    def save_title(self):
        title = self.title.text().strip()
        if not title:
            return
        entry = [title, self.line.text().strip()]
        titles = [t for t in self.saved.get("titles", []) if t != entry]
        self.saved["titles"] = titles + [entry]
        self.list_titles()
        self.save()

    def delete_title(self):
        row = self.titles.currentRow()
        if row >= 0:
            del self.saved["titles"][row]
            self.list_titles()
            self.save()

    def list_titles(self):
        self.titles.clear()
        self.titles.addItems([f"{t}  —  {line}" if line else t for t, line in self.saved.get("titles", [])])

    def load_title(self, row):
        titles = self.saved.get("titles", [])
        if 0 <= row < len(titles):
            self.title.setText(titles[row][0])
            self.line.setText(titles[row][1])
            self.edited("lower")

    def save(self):
        self.saved.update(unused=sorted(self.unused), pip_at=self.pip_at)
        if self.window:
            self.saved.update(transition=self.transition_box.currentText(), length=self.duration.value(),
                              pip_size=self.pip_size.value(), colour=self.colour.currentData(),
                              place=self.place.currentText(), graphic_size=self.graphic_size.value(),
                              layout=self.layout_box.currentText(), lower_size=self.lower_size.value())
            if self.docks:
                self.saved["dock_state"] = bytes(self.window.saveState().toHex()).decode()
        self.main.store.setValue("studio_v1", json.dumps(self.saved))

    # ----- live -----
    def go_live(self):
        main = self.main
        if main.proc:
            return
        if not main.key.text().strip():
            self.message("Paste your Facebook stream key in the Controls panel of Camera & Live first.")
            return
        if QMessageBox.question(self.window, "Go live", "Start sending Program to Facebook?") == QMessageBox.Yes:
            main.start(True, ask=False)

    def record(self):
        self.main.start(False)

    # ----- the window -----
    def build(self):
        w = self.window = QMainWindow(self.main, Qt.Window)
        w.setWindowTitle("TanghalDeck · Live Production Studio")
        room = self.main.screen().availableGeometry()
        w.resize(min(1200, room.width()), min(800, room.height() - 40))
        w.setMinimumSize(860, 560)
        w.setStyleSheet(self.main.styleSheet() +
                        "QFrame#tile{border:2px solid #40444f;border-radius:6px}" + STYLE)
        self.docks = []
        w.setDockNestingEnabled(True)

        def button(text, action, style=""):
            b = QPushButton(text)
            b.clicked.connect(lambda _=False: action())
            b.setAutoDefault(False)
            b.setStyleSheet(style)
            return b
        red = "background:#d32f2f;color:white;font-weight:700"

        cards = []
        self.preview_screen, self.program_screen = Monitor(self, False), Monitor(self, True)
        for title, monitor in (("PREVIEW", self.preview_screen), ("PROGRAM  (on air)", self.program_screen)):
            card = QFrame(objectName="card")
            column = QVBoxLayout(card)
            column.setContentsMargins(10, 10, 10, 10)
            tag = QLabel(title, objectName="previewTag" if title == "PREVIEW" else "programTag")
            column.addWidget(tag, 0, Qt.AlignLeft)
            column.addWidget(monitor, 1)
            cards.append(card)

        controls = QFrame(objectName="card")
        rows = QVBoxLayout(controls)
        bar = QHBoxLayout()
        bar.addStretch()
        bar.addWidget(QLabel("Transition"))
        self.transition_box = QComboBox()
        self.transition_box.addItems(TRANSITIONS)
        self.transition_box.setCurrentText(self.saved.get("transition", "Fade"))
        bar.addWidget(self.transition_box)
        self.duration = QSlider(Qt.Horizontal)
        self.duration.setRange(200, 2000)
        self.duration.setValue(self.saved.get("length", 500))
        self.duration.setFixedWidth(120)
        seconds = QLabel(f"{self.duration.value() / 1000:.1f} s")
        self.duration.valueChanged.connect(lambda v: (seconds.setText(f"{v / 1000:.1f} s"), self.save()))
        self.transition_box.currentTextChanged.connect(lambda _: self.save())
        bar.addWidget(self.duration)
        bar.addWidget(seconds)
        bar.addWidget(button("CUT", lambda: self.take("Cut")))
        bar.addWidget(button("TAKE  ▶", self.take, "background:#315fbd;color:white;font-weight:700;padding:8px 26px"))
        bar.addStretch()
        rows.addLayout(bar)
        bar = QHBoxLayout()
        bar.addStretch()
        self.live_button = button("Go live on Facebook", self.go_live)
        self.record_button = button("Record", self.record)
        self.stop_button = button("Stop", self.main.finish)
        self.preset_box = QComboBox()
        self.preset_box.addItems(["Layout presets…", *PRESETS, "My layout", "Save as My layout"])
        self.record_button.setMinimumWidth(180)      # room for "Recording 00:00:00"
        self.stop_button.setMinimumWidth(100)
        for b in (self.live_button, self.record_button, self.stop_button,
                  button("Show Recording", self.main.show_recordings),
                  button("Studio off", self.turn_off),
                  self.preset_box):
            bar.addWidget(b)
        bar.addStretch()
        rows.addLayout(bar)
        self.status = QLabel()
        self.status.setWordWrap(True)
        rows.addWidget(self.status)

        strip = QScrollArea()
        strip.setWidgetResizable(True)
        holder = QWidget()
        self.tile_row = QHBoxLayout(holder)
        self.tile_row.setAlignment(Qt.AlignLeft | Qt.AlignTop)
        strip.setWidget(holder)
        strip.setMinimumHeight(220)

        tabs = QTabWidget()
        tabs.setMinimumWidth(340)
        self.checks, self.air = {}, {}

        def tab(name, title):
            page = QWidget()
            column = QVBoxLayout(page)
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setWidget(page)
            tabs.addTab(scroll, title)
            check = self.checks[name] = QCheckBox("Show in Preview")
            check.toggled.connect(lambda on: self.set_preview(name, on))
            return column, check

        def footer(column, name, check):
            column.addStretch()
            row = QHBoxLayout()
            row.addWidget(check)
            row.addStretch()
            row.addWidget(button("Show on air", lambda: self.on_air(name, True), red))
            row.addWidget(button("Hide", lambda: self.on_air(name, False)))
            column.addLayout(row)

        def slider(low, high, value):
            s = QSlider(Qt.Horizontal)
            s.setRange(low, high)
            s.setValue(value)
            return s

        column, check = tab("pip", "Picture-in-picture")
        column.addWidget(QLabel("Small picture camera"))
        self.pip_camera = QComboBox()
        column.addWidget(self.pip_camera)
        column.addWidget(QLabel("Size"))
        self.pip_size = slider(15, 60, self.saved.get("pip_size", 28))
        column.addWidget(self.pip_size)
        row = QHBoxLayout()

        def corner(x, y):
            self.pip_at = [x, y]
            self.edited("pip")
        for name, (x, y) in PLACES.items():
            row.addWidget(button(name, lambda x=x, y=y: corner(x, y), "padding:4px 2px"))
        column.addLayout(row)
        column.addWidget(QLabel("You can also drag it on Preview."))
        self.pip_camera.currentIndexChanged.connect(lambda _: self.edited("pip"))
        self.pip_size.valueChanged.connect(lambda _: self.edited("pip"))
        footer(column, "pip", check)

        column, check = tab("lower", "Lower third")
        self.title, self.line, self.colour = QLineEdit(), QLineEdit(), QComboBox()
        self.title.setPlaceholderText("Name or title, e.g. Ptr. Juan Dela Cruz")
        self.line.setPlaceholderText("Second line, e.g. Senior Pastor")
        for name, value in (("Blue", "#3b82f6"), ("Red", "#ef4444"), ("Gold", "#f5b301"), ("Green", "#22c55e"),
                            ("Purple", "#a855f7"), ("White", "#ffffff")):
            self.colour.addItem(name, value)
        self.colour.setCurrentIndex(max(0, self.colour.findData(self.saved.get("colour"))))
        for widget in (self.title, self.line, self.colour):
            column.addWidget(widget)
        self.layout_box = QComboBox()
        self.layout_box.addItems(LAYOUTS)
        self.layout_box.setCurrentText(self.saved.get("layout", "Bar"))
        self.lower_size = slider(50, 200, self.saved.get("lower_size", 100))

        def default_place():
            self.saved.pop("lower_at", None)
            self.edited("lower")

        column.addWidget(QLabel("Layout"))
        column.addWidget(self.layout_box)
        column.addWidget(QLabel("Size (or drag the white square on Preview)"))
        column.addWidget(self.lower_size)
        column.addWidget(button("Reset position", default_place))
        self.layout_box.currentIndexChanged.connect(lambda _: default_place())
        self.lower_size.valueChanged.connect(lambda _: self.edited("lower"))
        self.titles = QListWidget()
        self.titles.currentRowChanged.connect(self.load_title)
        column.addWidget(self.titles, 1)
        row = QHBoxLayout()
        row.addWidget(button("Save to list", self.save_title))
        row.addWidget(button("Delete", self.delete_title))
        column.addLayout(row)
        self.title.textChanged.connect(lambda _: self.edited("lower"))
        self.line.textChanged.connect(lambda _: self.edited("lower"))
        self.colour.currentIndexChanged.connect(lambda _: self.edited("lower"))
        self.list_titles()
        footer(column, "lower", check)

        column, check = tab("graphic", "Overlay / logo")
        column.addWidget(button("Choose image… (PNG keeps transparency)", self.choose_graphic))
        saved_path = self.saved.get("graphic", "")
        self.graphic_name = QLabel(saved_path.replace("\\", "/").rsplit("/", 1)[-1] or "No image chosen")
        self.graphic_name.setWordWrap(True)
        column.addWidget(self.graphic_name)
        self.place = QComboBox()
        self.place.addItems([*PLACES, FULL_FRAME])
        self.place.setCurrentText(self.saved.get("place", "Top right"))
        column.addWidget(self.place)
        column.addWidget(QLabel("Size (corner positions)"))
        self.graphic_size = slider(5, 60, self.saved.get("graphic_size", 18))
        column.addWidget(self.graphic_size)
        def corner_place(_):                           # picking a corner forgets the dragged place
            self.saved.pop("graphic_at", None)
            self.edited("graphic")
        self.place.activated.connect(corner_place)
        self.graphic_size.valueChanged.connect(lambda _: self.edited("graphic"))
        footer(column, "graphic", check)

        # every part is a panel: drag its title to move it, drag the gaps to resize
        def dock(name, title, widget):
            d = QDockWidget(title, w, objectName=name)
            d.setFeatures(QDockWidget.DockWidgetMovable)      # no close or float, so nothing gets lost
            d.setWidget(widget)
            return d
        preview, program = dock("preview", "Preview", cards[0]), dock("program", "Program", cards[1])
        panel, sources = dock("controls", "Controls", controls), dock("sources", "Cameras", strip)
        tools = dock("tools", "Tools", tabs)
        def default_layout():
            for d in (preview, program, panel, sources, tools):
                w.removeDockWidget(d)
            w.addDockWidget(Qt.TopDockWidgetArea, preview)
            w.splitDockWidget(preview, panel, Qt.Vertical)
            w.splitDockWidget(panel, sources, Qt.Vertical)
            w.splitDockWidget(preview, program, Qt.Horizontal)
            w.splitDockWidget(sources, tools, Qt.Horizontal)
            for d in (preview, program, panel, sources, tools):
                d.show()

            def sizes():                               # after Qt has placed the panels
                w.layout().activate()
                w.resizeDocks([preview, panel, sources], [420, 130, 260], Qt.Vertical)
                w.resizeDocks([preview, program], [900, 900], Qt.Horizontal)
                w.resizeDocks([sources, tools], [800, 380], Qt.Horizontal)
            sizes()
            QTimer.singleShot(0, w, sizes)
        default_layout()
        if self.saved.get("dock_state"):
            w.restoreState(QByteArray.fromHex(self.saved["dock_state"].encode()))
        self.docks = [preview, program, panel, sources, tools]
        by_name = {d.objectName(): d for d in self.docks}

        def preset(choice):
            if choice == "Save as My layout":
                self.saved["my_layout"] = bytes(w.saveState().toHex()).decode()
                self.message("Saved. Choose My layout to bring it back.")
            elif choice == "My layout":
                if self.saved.get("my_layout"):
                    w.restoreState(QByteArray.fromHex(self.saved["my_layout"].encode()))
                else:
                    self.message("Arrange the panels, then choose Save as My layout.")
            elif choice == "Default":
                default_layout()
            elif choice in PRESETS:
                self.arrange(by_name, *PRESETS[choice])
            self.preset_box.setCurrentIndex(0)
            self.save()
        self.preset_box.textActivated.connect(preset)

        # number keys choose the Preview camera, Ctrl+number cuts to it, Enter takes
        for n in range(1, MAX_CAMERAS + 1):
            QShortcut(QKeySequence(str(n)), w, activated=lambda n=n: self.by_number(n, self.to_preview))
            QShortcut(QKeySequence(f"Ctrl+{n}"), w, activated=lambda n=n: self.by_number(n, self.cut_to))
        for key in (Qt.Key_Return, Qt.Key_Enter):
            QShortcut(QKeySequence(key), w, activated=self.enter_pressed)
        self.build_tiles()

    def enter_pressed(self):
        if not isinstance(self.window.focusWidget(), QLineEdit):     # Enter while typing is not a Take
            self.take()

    def by_number(self, number, action):
        for key, tile in self.tiles.items():
            if tile.number == number and self.on:
                action(key)

    def build_tiles(self):
        for tile in self.tiles.values():
            self.tile_row.removeWidget(tile)
            tile.hide()
            tile.deleteLater()
        self.tiles = {}
        chosen = self.pip_camera.currentData()
        self.pip_camera.blockSignals(True)
        self.pip_camera.clear()
        for number, (key, name, _device) in enumerate(self.cameras(), 1):
            tile = self.tiles[key] = Tile(self, number, key, name)
            self.tile_row.addWidget(tile)
            if key not in self.unused:
                self.pip_camera.addItem(name, key)
        index = self.pip_camera.findData(chosen)
        self.pip_camera.setCurrentIndex(index if index >= 0 else min(1, self.pip_camera.count() - 1))
        self.pip_camera.blockSignals(False)
        self.thumbnails()

    def thumbnails(self):
        for key, tile in self.tiles.items():
            feed = self.feeds.get(key)
            picture = feed.image() if feed else QImage()
            if picture.isNull():
                tile.picture.setText(feed.status() if feed else "Off")
            else:
                small = picture.scaled(tile.picture.size(), Qt.KeepAspectRatio, Qt.FastTransformation)
                tile.picture.setPixmap(QPixmap.fromImage(small))
            state = feed.status() if feed else "Not used"
            where = "  ● ON AIR" if key == self.program["main"] else \
                "  ● PREVIEW" if key == self.preview["main"] else ""
            tile.note.setText(state + where)
            colour = "#e5484d" if key == self.program["main"] else \
                "#22a55a" if key == self.preview["main"] else "#40444f"
            tile.setStyleSheet(f"QFrame#tile{{border:2px solid {colour};border-radius:6px}}")

    def message(self, text):
        if self.window:
            self.status.setText(text)
            self.note_until = time.monotonic() + 4

    note_until = 0.0

    def redraw(self):
        self.dirty = True
        for layer in self.layers:
            layer.update()

    def arrange(self, docks, columns, widths, heights):
        """columns: panel names from left to right, each column listed from top to bottom."""
        w = self.window
        for d in docks.values():
            w.removeDockWidget(d)
        tops = [docks[column[0]] for column in columns]
        w.addDockWidget(Qt.TopDockWidgetArea, tops[0])
        for left, right in zip(tops, tops[1:]):
            w.splitDockWidget(left, right, Qt.Horizontal)
        for column in columns:
            for upper, lower in zip(column, column[1:]):
                w.splitDockWidget(docks[upper], docks[lower], Qt.Vertical)
        for d in docks.values():
            d.show()
        w.resizeDocks(tops, widths, Qt.Horizontal)
        for column, sizes in zip(columns, heights):
            w.resizeDocks([docks[n] for n in column], sizes, Qt.Vertical)

    def mirror_buttons(self):
        """Record and Stop look exactly like the ones in Camera & Live: red, timer, Saving…"""
        for mine, theirs in zip((self.record_button, self.stop_button), self.main.buttons[1:3]):
            if mine.text() != theirs.text():
                mine.setText(theirs.text())
            if mine.styleSheet() != theirs.styleSheet():
                mine.setStyleSheet(theirs.styleSheet())

    def tick(self):
        self.ticks += 1
        moving = time.monotonic() - self.began < self.length + 0.1
        if self.dirty or moving:
            self.dirty = False
            for layer in self.layers:
                layer.update()
        if not (self.window and self.window.isVisible()):
            return
        self.mirror_buttons()
        if moving or self.ticks % 2 == 0:
            self.preview_screen.update()
            self.program_screen.update()
        if self.ticks % 15 == 0:
            self.thumbnails()
            main = self.main
            live = bool(main.proc)
            self.live_button.setEnabled(not live)
            self.live_button.setStyleSheet("background:#d32f2f;color:white" if live and main.mode == "LIVE" else "")
            if time.monotonic() > self.note_until:
                self.status.setText(main.status.text())
