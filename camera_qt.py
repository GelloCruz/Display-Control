"""Camera & Live window (Qt): GPU preview, screen overlay, lyrics, audio, recording and Facebook Live."""
import hashlib, json, socket, subprocess, sys, threading, time
import safe_store
from string import Template
from pathlib import Path
import asio_capture
import camera_bridge
import camera_live as cl
import random
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QSpinBox
from PySide6.QtWidgets import QInputDialog
from audio_monitor import InputMonitor
import menu_bar
import live_studio
import mixer_view
import test_band
from PySide6.QtCore import Qt, QEvent, Signal, QObject, QSize, QRect, QRectF, QPointF, QSizeF, QSettings, QTimer, QUrl
from PySide6.QtGui import (QColor, QPen, QBrush, QPainter, QImage, QFont, QPainterPath, QShortcut,
                           QKeySequence, QPixmap, QDesktopServices, QPalette)
from PySide6.QtMultimedia import QCamera, QMediaCaptureSession, QMediaDevices, QScreenCapture, QWindowCapture, QVideoFrame
from PySide6.QtMultimediaWidgets import QGraphicsVideoItem
from PySide6.QtOpenGLWidgets import QOpenGLWidget
from PySide6.QtWidgets import (QApplication, QComboBox, QGraphicsRectItem, QSpinBox, QGraphicsScene, QGraphicsView,
                               QHBoxLayout, QLabel, QVBoxLayout, QWidget, QCheckBox, QGraphicsPathItem,
                               QLineEdit, QListWidget, QMessageBox, QProgressBar, QPushButton, QSlider, QDialog, QFormLayout, QFrame, QMainWindow,
                               QDockWidget, QColorDialog, QGridLayout, QToolButton, QScrollArea, QMenu, QListWidgetItem, QSizePolicy)

ASPECTS = {"16:9": (1280, 720), "4:3": (960, 720), "1:1": (720, 720), "9:16": (405, 720)}
HANDLE = 28


class Overlay(QGraphicsRectItem):
    """The small screen picture. Drag to move, drag a corner or use the wheel to resize."""
    def __init__(self, parent):
        super().__init__(parent)
        self.video = QGraphicsVideoItem(self)
        self.video.setAcceptedMouseButtons(Qt.NoButton)
        self.setPen(QPen(QColor(255, 70, 70), 3))
        self.setAcceptHoverEvents(True)
        self.grab = None
        self.resize(QRectF(747, 418, 512, 288))

    full = False

    def resize(self, box):
        if self.full:
            f = self.parentItem().rect()
            self.setPos(0, 0)
            self.setRect(f)
            self.video.setSize(f.size())
            return
        frame = self.parentItem().rect()
        w = max(160.0, min(box.width(), frame.width(), frame.height() * 16 / 9))
        h = w * 9 / 16
        x = max(0.0, min(box.x(), frame.width() - w))
        y = max(0.0, min(box.y(), frame.height() - h))
        self.setPos(x, y)
        self.setRect(0, 0, w, h)
        self.video.setSize(QSizeF(w, h))

    def box(self):
        return QRectF(self.pos(), self.rect().size())

    def corner(self, p):
        r = self.rect()
        for c in (r.topLeft(), r.topRight(), r.bottomLeft(), r.bottomRight()):
            if abs(p.x() - c.x()) <= HANDLE and abs(p.y() - c.y()) <= HANDLE:
                return c
        return None

    def hoverMoveEvent(self, e):
        self.setCursor(Qt.SizeAllCursor if self.corner(e.pos()) is None else Qt.CrossCursor)

    def mousePressEvent(self, e):
        c, b = self.corner(e.pos()), self.box()
        if c is None:
            self.grab = ("move", e.scenePos() - self.pos())
        else:                                   # the opposite corner stays where it is
            self.grab = ("size", QPointF(b.right() if c.x() == 0 else b.left(),
                                         b.bottom() if c.y() == 0 else b.top()))

    def mouseMoveEvent(self, e):
        if not self.grab:
            return
        kind, point = self.grab
        p, b = e.scenePos(), self.box()
        if kind == "move":
            self.resize(QRectF(p - point, b.size()))
        else:
            w = max(160.0, abs(p.x() - point.x()), abs(p.y() - point.y()) * 16 / 9)
            h = w * 9 / 16
            self.resize(QRectF(point.x() - w if p.x() < point.x() else point.x(),
                               point.y() - h if p.y() < point.y() else point.y(), w, h))

    def mouseReleaseEvent(self, e):
        self.grab = None

    def wheelEvent(self, e):
        b = self.box()
        k = 1.08 if e.delta() > 0 else 1 / 1.08
        size = b.size() * k
        self.resize(QRectF(b.center() - QPointF(size.width() / 2, size.height() / 2), size))
        e.accept()

    def paint(self, painter, option, widget=None):
        pass

    def shape(self):                            # the whole area can be clicked
        path = super().shape()
        path.addRect(self.rect())
        return path


class Handles(QGraphicsRectItem):
    """Red border and white corner squares, drawn above the screen picture."""
    def paint(self, painter, option, widget=None):
        # Keep the interactive handles visible in the preview, but omit them
        # from the encoded frame without toggling visibility (which invalidates
        # the graphics scene on every frame).
        if getattr(self, "suppress_output", False):
            return
        r = self.parentItem().rect()
        painter.setPen(QPen(QColor(255, 70, 70), 3))
        painter.drawRect(r)
        painter.setBrush(QBrush(Qt.white))
        for c in (r.topLeft(), r.topRight(), r.bottomLeft(), r.bottomRight()):
            painter.drawRect(QRectF(c.x() - 7, c.y() - 7, 14, 14))

    def boundingRect(self):
        return self.parentItem().rect().adjusted(-9, -9, 9, 9)


class View(QGraphicsView):
    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.fitInView(self.sceneRect(), Qt.KeepAspectRatio)


class Window(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Camera (Qt preview)")
        self.resize(1200, 760)
        self.store = QSettings("DisplayControl", "CameraQt")
        scene = QGraphicsScene(self)
        self.view = View(scene)
        self.view.setViewport(QOpenGLWidget())              # drawn by the graphics card
        self.view.setViewportUpdateMode(QGraphicsView.FullViewportUpdate)
        self.view.setRenderHint(QPainter.SmoothPixmapTransform)
        self.view.setBackgroundBrush(QColor(C["PANEL"]))

        self.frame = QGraphicsRectItem()                    # the output picture
        self.frame.setBrush(QBrush(Qt.black))
        self.frame.setFlag(QGraphicsRectItem.ItemClipsChildrenToShape)
        scene.addItem(self.frame)
        self.video = QGraphicsVideoItem(self.frame)
        self.frame.setRect(0, 0, 1280, 720)
        self.overlay = Overlay(self.frame)
        self.handles = Handles(self.overlay)

        self.cameras = QMediaDevices.videoInputs()
        self.screens = QApplication.screens()
        self.camera = None
        self.selected_camera_id = None
        self.camera_retry_attempt = 0
        self.camera_retry_timer = QTimer(self)
        self.camera_retry_timer.setSingleShot(True)
        self.camera_retry_timer.timeout.connect(self._retry_camera)
        self.media_devices = QMediaDevices(self)
        self.media_devices.videoInputsChanged.connect(self.refresh_camera_devices)
        self.session, self.screen_session = QMediaCaptureSession(), QMediaCaptureSession()
        self.session.setVideoOutput(self.video)
        self.capture = QScreenCapture()
        self.screen_session.setScreenCapture(self.capture)
        self.screen_session.setVideoOutput(self.overlay.video)

        bar, layout = QHBoxLayout(), QVBoxLayout(self)
        def combo(title, items, changed):
            box = QComboBox()
            box.addItems(items)
            box.currentIndexChanged.connect(changed)
            bar.addWidget(QLabel(title))
            bar.addWidget(box, 1)
            return box
        self.window_capture = QWindowCapture()
        self.find_sources()
        self.camera_box = combo("Camera", [c.description() for c in self.cameras], self.set_camera)
        for i, device in enumerate(self.cameras):
            self.camera_box.setItemData(i, device.id())
        screen = self.screen_box = combo("Screen", ["(none)"] + list(self.sources), self.set_screen)
        aspect = combo("Aspect ratio", list(ASPECTS), lambda i: self.set_aspect(list(ASPECTS)[i]))
        layout.addLayout(bar)
        layout.addWidget(self.view, 1)

        aspect.setCurrentText(self.store.value("aspect", "16:9"))
        self.set_aspect(aspect.currentText())
        if self.store.contains("box"):
            self.overlay.resize(self.store.value("box"))
        self.set_camera(0)
        screen.setCurrentIndex(0)
        self.set_screen(0)

    def set_camera(self, index):
        """Open the selected camera and retain its stable device ID for hot-plug recovery."""
        self.camera_retry_timer.stop()
        if self.camera:
            try:
                self.camera.stop()
            except Exception:
                pass
        if not 0 <= index < len(self.cameras):
            self.camera = None
            self.session.setCamera(None)
            return
        device = self.cameras[index]
        self.selected_camera_id = device.id()
        camera = self.camera = QCamera(device)
        camera.errorOccurred.connect(
            lambda error, description, current=camera: self._camera_error(current, error, description))
        camera.activeChanged.connect(
            lambda active, current=camera: self._camera_active_changed(current, active))
        # smooth first: 30 FPS or better, then the largest size up to 720p
        good = [f for f in device.videoFormats()
                if f.maxFrameRate() >= 29 and f.resolution().height() <= 720]
        if good:
            camera.setCameraFormat(max(good, key=lambda f: (f.resolution().height(),
                                                            f.resolution().width())))
        self.session.setCamera(camera)
        camera.start()

    def _camera_status(self, message):
        status = getattr(self, "status", None)
        if status is not None and hasattr(status, "setText"):
            status.setText(message)

    def _camera_active_changed(self, camera, active):
        if camera is self.camera and active:
            self.camera_retry_attempt = 0
            self.camera_retry_timer.stop()
            self._camera_status("Camera connected.")

    def _camera_error(self, camera, error, description=""):
        if camera is not self.camera:
            return
        message = str(description or error or "Camera capture failed")
        self._camera_status(f"Camera unavailable: {message}. Reconnecting…")
        try:
            camera.stop()
        except Exception:
            pass
        self.camera = None
        self.session.setCamera(None)
        self._schedule_camera_retry()

    def _schedule_camera_retry(self):
        if self.camera_retry_timer.isActive():
            return
        delay = min(1500 * (2 ** min(self.camera_retry_attempt, 4)), 15000)
        self.camera_retry_attempt += 1
        self.camera_retry_timer.start(delay)

    def _retry_camera(self):
        self.refresh_camera_devices()
        if self.camera is None:
            self._schedule_camera_retry()

    def refresh_camera_devices(self):
        """Refresh the picker and reconnect the same camera after USB/device changes."""
        old_id = self.selected_camera_id
        cameras = QMediaDevices.videoInputs()
        self.cameras = cameras
        self.camera_box.blockSignals(True)
        self.camera_box.clear()
        for device in cameras:
            self.camera_box.addItem(device.description(), device.id())
        index = self.camera_box.findData(old_id) if old_id is not None else -1
        if index >= 0:
            self.camera_box.setCurrentIndex(index)
        self.camera_box.blockSignals(False)
        if index >= 0:
            if self.camera is None:
                self.set_camera(index)
        elif old_id is not None:
            if self.camera:
                try:
                    self.camera.stop()
                except Exception:
                    pass
                self.camera = None
                self.session.setCamera(None)
            self._camera_status("Camera disconnected. Waiting for the selected camera to return…")
            self._schedule_camera_retry()
        elif cameras and self.camera is None:
            self.set_camera(0)

    def find_sources(self):
        """Real screens, plus open windows (for the app's test displays)."""
        self.screens = QApplication.screens()
        self.sources = {s.name(): s for s in self.screens}
        for w in QWindowCapture.capturableWindows():
            if w.description():
                self.sources.setdefault("Window: " + w.description(), w)
        for t in self.test_screens():
            self.sources["Test: " + t["name"]] = t["name"]

    data = grab = test_name = None
    grabbing = False

    def test_screens(self):
        try:
            return json.loads((self.data / "test_screens.json").read_text(encoding="utf-8"))
        except Exception:
            return []

    def grab_test(self):
        """Picture of the chosen test screen; rests after a slow grab so the main app stays responsive."""
        if not self.test_name:
            return
        began = time.monotonic()
        t = next((t for t in self.test_screens() if t["name"] == self.test_name), None)
        image = QImage()
        try:
            if t and t["image"]:
                image = QImage(t["image"])
            elif t and t["hwnd"] and self.grab:
                shot = self.grab(t["hwnd"], t["w"], t["h"])
                if shot:
                    image = QImage(shot.convert("RGBX").tobytes(), shot.width, shot.height,
                                   QImage.Format_RGBX8888).copy()
        except Exception as e:
            print("test screen:", e)
        if image.isNull():
            image = QImage(16, 9, QImage.Format_RGB32)
            image.fill(Qt.black)
        self.overlay.video.videoSink().setVideoFrame(QVideoFrame(image))
        cost = time.monotonic() - began
        QTimer.singleShot(int(1000 * max(1 / 15, 3 * cost)), self.grab_test)

    def set_screen(self, index):
        self.capture.stop()
        self.window_capture.stop()
        source = self.sources.get(self.screen_box.currentText())
        self.overlay.setVisible(source is not None)
        running, self.test_name = self.test_name, None
        if source is None:
            return
        if self.screen_box.currentText().startswith("Test: "):
            self.screen_session.setScreenCapture(None)
            self.screen_session.setWindowCapture(None)
            self.test_name = source
            if not running:
                self.grab_test()
        elif self.screen_box.currentText().startswith("Window: "):
            self.screen_session.setScreenCapture(None)
            self.screen_session.setWindowCapture(self.window_capture)
            self.window_capture.setWindow(source)
            self.window_capture.start()
        else:
            self.screen_session.setWindowCapture(None)
            self.screen_session.setScreenCapture(self.capture)
            self.capture.setScreen(source)
            self.capture.start()

    def set_aspect(self, name):
        w, h = ASPECTS[name]
        self.store.setValue("aspect", name)
        self.frame.setRect(0, 0, w, h)
        self.video.setSize(QSizeF(w, h))
        self.video.setAspectRatioMode(Qt.KeepAspectRatio if name == "16:9" else Qt.KeepAspectRatioByExpanding)
        self.overlay.resize(self.overlay.box())
        self.view.setSceneRect(self.frame.rect())
        self.view.fitInView(self.frame.rect(), Qt.KeepAspectRatio)

    def closeEvent(self, e):
        self.camera_retry_timer.stop()
        self.store.setValue("box", self.overlay.box())
        if self.camera:
            self.camera.stop()
        self.capture.stop()
        e.accept()


class Meter(QWidget):
    """OBS-style left and right level bars with a dB scale."""
    def __init__(self, key=None):
        super().__init__()
        self.key = f"meter_color/{key}" if key else None          # no key: color is not saved
        self.color = QColor(str(QSettings("DisplayControl", "CameraQt").value(self.key, ""))) if key else QColor()
        self.levels = [-60.0, -60.0]
        self.peaks = [-60.0, -60.0]
        self.hold = -60.0
        self.setToolTip("The number is the highest peak. Click to reset. Right-click to change color.")
        self.setMinimumSize(44, 70)
        self.setFixedWidth(44)

    def set_levels(self, levels):
        self.levels = list(levels)
        self.peaks = [max(v, p - 0.6) for v, p in zip(self.levels, self.peaks)]
        self.hold = max([self.hold, *self.levels])
        self.update()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.hold = -60.0
            self.update()

    def contextMenuEvent(self, event):
        menu = QMenu(self)
        pick = menu.addAction("Change channel color…")
        reset = menu.addAction("Reset to default color")
        chosen = menu.exec(event.globalPos())
        if chosen == pick:
            start = self.color if self.color.isValid() else QColor("#3fd14f")
            color = QColorDialog.getColor(start, self.window(), "Meter color")
            if color.isValid():
                self.set_color(color)
        elif chosen == reset:
            self.set_color(QColor())

    def showEvent(self, event):
        super().showEvent(event)
        QTimer.singleShot(0, self.tint_strip)

    def tint_strip(self):
        """Gives the whole channel strip the meter's color."""
        panel = self.parentWidget()
        while panel and panel.objectName() != "strip":
            panel = panel.parentWidget()
        if not panel:
            return
        base = panel.property("plain_style")
        if base is None:
            if not self.color.isValid():
                return
            base = panel.styleSheet()
            panel.setProperty("plain_style", base)
        extra = ""
        if self.color.isValid():
            c = self.color
            ink = "#111111" if c.lightness() > 140 else "#ffffff"
            extra = (f"QFrame#strip {{ background: rgba({c.red()},{c.green()},{c.blue()},80); border: 2px solid {c.name()}; }}"
                     f"QFrame#strip QLabel#global {{ background: {c.name()}; color: {ink}; }}")
        panel.setStyleSheet(base + extra)

    def set_color(self, color):
        self.color = color
        self.tint_strip()
        if self.key:
            store = QSettings("DisplayControl", "CameraQt")
            if color.isValid():
                store.setValue(self.key, color.name())
            else:
                store.remove(self.key)
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        top, height = 16, self.height() - 22
        y = lambda db: top + height * -max(-60, min(0, db)) / 60
        count = max(10, int(height // 5))                  # one LED every 5 px or so
        step, size = 60 / count, height / count
        for x, level, peak in zip((2, 11), self.levels, self.peaks):
            p.fillRect(QRectF(x - 1, top - 1, 9, height + 2), QColor("#050607"))
            for i in range(count):
                low = -60 + i * step
                if low >= -9:
                    lit = QColor("#ff4052")
                elif self.color.isValid():
                    lit = QColor(self.color)
                else:
                    lit = QColor("#f2c230" if low >= -20 else "#3fd14f")
                held = peak > -60 and low <= peak < low + step      # the peak LED stays on
                p.fillRect(QRectF(x, y(low + step) + 0.5, 7, max(1.0, size - 1.5)),
                           lit if level > low or held else lit.darker(430))
        p.setFont(QFont("Segoe UI", 7))
        p.setPen(QColor("#ff4052" if self.hold >= -0.1 else C["MUTED"]))
        p.drawText(QPointF(2, 10), f"{self.hold:.1f}" if self.hold > -60 else "-inf")
        p.setPen(QColor(C["MUTED"]))
        for db in range(0, -61, -6 if height >= 110 else -12 if height >= 60 else -30):
            p.drawText(QPointF(23, y(db) + 3), str(db))


class FaderReset(QObject):
    """Double-clicking a fader in the mixer window puts it back to 0 dB."""
    def eventFilter(self, obj, event):
        if (event.type() == QEvent.MouseButtonDblClick and isinstance(obj, QSlider)
                and obj.orientation() == Qt.Vertical and obj.window() is self.parent() and obj.isEnabled()):
            obj.setValue(0)
            return True
        return False


class PresetRightClick(QObject):
    """Right-clicking a saved preset in its dropdown list offers to delete it."""
    def __init__(self, studio, box):
        super().__init__(box)
        self.studio, self.box = studio, box

    def eventFilter(self, obj, event):
        kinds = (QEvent.MouseButtonPress, QEvent.MouseButtonRelease)
        if event.type() not in kinds or event.button() != Qt.RightButton:
            return False
        if event.type() == QEvent.MouseButtonRelease:
            name = self.box.view().indexAt(event.position().toPoint()).data()
            if name in self.studio.cfg.get("presets", {}):
                menu = QMenu(self.box)
                delete = menu.addAction(f"Delete {name}")
                if menu.exec(event.globalPosition().toPoint()) == delete:
                    self.box.hidePopup()
                    self.studio.delete_preset(name)
        return True                     # a right click never applies a preset


class BetaTestDialog(QDialog):
    """Pretend channels for practice. No sound, nothing saved, never sent to the stream."""

    def __init__(self, parent, console, before):
        super().__init__(parent)
        self.silent = False                 # Mute all
        self.console, self.before = console, before      # the Audio Mixer's row of strips
        self.setWindowTitle("Beta test (simulated, not on air)")
        self.resize(760, 460)
        root, top = QVBoxLayout(self), QHBoxLayout()
        self.strips, self.names = [], {}
        top.addWidget(QLabel("Test channels"))
        self.count = QSpinBox()
        self.count.setRange(1, 24)
        self.count.setValue(4)
        self.count.valueChanged.connect(lambda _: self.switch.isChecked() and self.build())
        top.addWidget(self.count)
        self.switch = QPushButton("Turn on")
        self.switch.setCheckable(True)
        self.switch.toggled.connect(self.set_on)
        top.addWidget(self.switch)
        top.addStretch()
        root.addLayout(top)
        area, body = QScrollArea(), QWidget()
        self.row = QHBoxLayout(body)
        self.row.addStretch()
        area.setWidget(body)
        area.setWidgetResizable(True)
        root.addWidget(area, 1)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.animate)

    def set_on(self, on):
        self.switch.setText("Turn off" if on else "Turn on")
        if on:
            self.build()
            self.timer.start(80)
        else:
            self.timer.stop()
            self.clear()
            self.names = {}

    def clear(self):
        for strip in self.strips:
            for view in strip["views"]:
                view["panel"].setParent(None)
                view["panel"].deleteLater()
        self.strips = []

    def make_view(self, number):
        panel = QFrame(objectName="strip")
        panel.setStyleSheet(themed(STRIP_STYLE))
        panel.setFixedWidth(116)
        column, middle = QVBoxLayout(panel), QHBoxLayout()
        column.addWidget(QLabel("TEST", objectName="global", alignment=Qt.AlignCenter))
        title = QLabel(self.names.get(number, f"Test {number}"), alignment=Qt.AlignCenter)
        readout, fader, meter = QLabel("+0 dB", alignment=Qt.AlignCenter), QSlider(Qt.Vertical), Meter()
        fader.setRange(-60, 12)
        fader.valueChanged.connect(lambda v: readout.setText(f"{v:+d} dB"))
        mute = QPushButton("M", objectName="mute")
        mute.setCheckable(True)
        middle.addWidget(fader)
        middle.addWidget(meter)
        column.addWidget(title)
        column.addWidget(readout)
        column.addLayout(middle, 1)
        column.addWidget(mute)
        return {"panel": panel, "title": title, "fader": fader, "mute": mute, "meter": meter}

    def build(self):
        self.clear()
        for number in range(1, self.count.value() + 1):
            here, there = self.make_view(number), self.make_view(number)
            for one, other in ((here, there), (there, here)):   # both windows move together
                one["fader"].valueChanged.connect(other["fader"].setValue)
                one["mute"].toggled.connect(other["mute"].setChecked)
            self.row.insertWidget(self.row.count() - 1, here["panel"])
            self.console.insertWidget(self.console.indexOf(self.before), there["panel"])
            self.strips.append({"views": (here, there)})

    def movable(self):
        """This window's strips, from left to right."""
        panels = (self.row.itemAt(i).widget() for i in range(self.row.count()))
        mine = {s["views"][0]["panel"] for s in self.strips}
        return [p for p in panels if p in mine]

    def sort(self, order):
        """Puts the strips in the same order as in the Audio Mixer."""
        place = {name: i for i, name in enumerate(order)}
        wanted = sorted(self.strips, key=lambda s: place.get(s["views"][0]["title"].text(), len(place)))
        if wanted == self.strips and self.movable() == [s["views"][0]["panel"] for s in wanted]:
            return
        self.strips = wanted
        for index, strip in enumerate(wanted):
            self.row.removeWidget(strip["views"][0]["panel"])
            self.row.insertWidget(index, strip["views"][0]["panel"])

    def snapshot(self):
        return [{"name": v["title"].text(), "fader": v["fader"].value(), "mute": v["mute"].isChecked()}
                for v in (strip["views"][0] for strip in self.strips)]

    def restore(self, saved):
        self.names = {i: c["name"] for i, c in enumerate(saved, 1)}
        self.count.blockSignals(True)
        self.count.setValue(len(saved))
        self.count.blockSignals(False)
        if len(self.strips) != len(saved):      # rebuilding every time made the strips jump
            self.build()
        # Match by name, so the order you dragged them into stays. Older names are taken by position.
        named = {c["name"]: c for c in saved}
        if set(named) != {s["views"][0]["title"].text() for s in self.strips}:
            for strip, channel in zip(self.strips, saved):
                for view in strip["views"]:
                    view["title"].setText(channel["name"])
            named = {c["name"]: c for c in saved}
        for strip in self.strips:
            channel = named.get(strip["views"][0]["title"].text())
            if not channel:
                continue
            strip["views"][0]["fader"].setValue(channel["fader"])
            strip["views"][0]["mute"].setChecked(channel["mute"])

    def animate(self):
        for strip in self.strips:
            first = strip["views"][0]
            db = -60 if self.silent or first["mute"].isChecked() or first["fader"].value() <= -60 else (
                -15 + first["fader"].value() + random.uniform(-6, 3))
            for view in strip["views"]:
                view["meter"].set_levels([max(-60, min(0, db))] * 2)


class LoudChannel(cl.Channel):
    """A sound source whose boosted peaks are turned down instead of crackling."""
    def take(self, numpy, data):
        super().take(numpy, data)
        if self.chunks:
            peak = float(numpy.abs(self.chunks[-1]).max(initial=0))
            if peak > 0.97:
                self.chunks[-1] = self.chunks[-1] * (0.97 / peak)
                self.levels = [min(v, -0.3) for v in self.levels]


# Replaced by the app's active theme in main(); these are the Dark values.
C = dict(BG="#1c1d21", CARD="#272a31", FG="#e6e7ea", MUTED="#b0b5c0", ACCENT="#3864c8", ACCENT_TXT="#8fb0ff",
         BTN="#3b3f4a", BTN_HOVER="#4a4f5c", INPUT="#191a1e", BORDER="#40444f", ON_ACCENT="#ffffff", PANEL="#20222a")


def themed(text):
    return Template(text).substitute(C)


STRIP_STYLE = """
QFrame#strip { background: $CARD; border: 1px solid $BORDER; border-radius: 3px; }
QFrame#strip QLabel { color: $FG; font-size: 11px; }
QFrame#strip QLabel#global { background: $ACCENT; color: $ON_ACCENT; font-weight: bold; padding: 3px; }
QFrame#strip QComboBox, QFrame#strip QSpinBox { background: $INPUT; color: $FG; border: 1px solid $BORDER; border-radius: 2px; padding: 2px; }
QFrame#strip QPushButton { background: $BTN; color: $FG; border: 1px solid $BORDER; border-radius: 2px; padding: 4px 2px; font-weight: bold; }
QFrame#strip QPushButton#mute:checked { background: #d94848; color: white; }
QFrame#strip QPushButton#lowcut:checked { background: $ACCENT; color: $ON_ACCENT; }
QFrame#strip QPushButton#solo:checked { background: #e8b92e; color: #15171b; }
QFrame#strip QSlider::groove:vertical { width: 4px; background: $INPUT; border-radius: 2px; }
QFrame#strip QSlider::handle:vertical { background: qlineargradient(x1:0,y1:0,x2:0,y2:1, stop:0 #f2f4f7, stop:0.45 #b9bfc9, stop:0.5 #22252a, stop:0.55 #b9bfc9, stop:1 #7d848f); height: 34px; margin: 0 -10px; border: 1px solid #0c0d10; border-radius: 3px; }
QFrame#strip QSlider::handle:vertical:disabled { background: #5d626b; }
"""


THEME = """
QWidget { font-family: "Segoe UI"; }
Studio { background: $BG; }
QMainWindow { background: $BG; }
QMainWindow::separator { background: $BG; width: 6px; height: 6px; }
QDockWidget { color: $FG; font-weight: 600; }
QDockWidget::title { background: $PANEL; padding: 8px 10px; border-top-left-radius: 8px; border-top-right-radius: 8px; }
QDockWidget QScrollArea, QDockWidget QScrollArea > QWidget > QWidget { background: $CARD; }
QPushButton, QToolButton { background: $BTN; border: 1px solid $BORDER; border-radius: 6px; padding: 6px 12px; }
QPushButton:hover, QToolButton:hover { border-color: $ACCENT; }
QToolButton:checked { background: $ACCENT; color: $ON_ACCENT; }
QComboBox, QLineEdit, QSpinBox, QListWidget { background: $INPUT; border: 1px solid $BORDER; border-radius: 6px; padding: 5px; }
"""


class Knob(QWidget):
    """A round dial. Drag up or down, or use the mouse wheel. Double-click resets."""
    def __init__(self, title, value, default, changed):
        super().__init__()
        self.title, self.value, self.default, self.changed = title, value, default, changed
        self.setFixedSize(92, 112)
        self.setCursor(Qt.SizeVerCursor)
        self.setToolTip("Drag up or down. Double-click to reset.")

    def set(self, value):
        self.value = max(0.0, min(1.0, value))
        self.changed(self.value)
        self.update()

    def mousePressEvent(self, e):
        self.last = e.position().y()

    def mouseMoveEvent(self, e):
        self.set(self.value + (self.last - e.position().y()) / 150)
        self.last = e.position().y()

    def wheelEvent(self, e):
        self.set(self.value + e.angleDelta().y() / 2400)

    def mouseDoubleClickEvent(self, _):
        self.set(self.default)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QColor("#f2f2f2"))
        p.setFont(QFont("Segoe UI", 9, QFont.Bold))
        p.drawText(QRectF(0, 0, 92, 18), Qt.AlignCenter, self.title)
        p.drawText(QRectF(0, 94, 92, 18), Qt.AlignCenter, f"{round(self.value * 100)}")
        p.setPen(QPen(QColor("#22a55a"), 3))                    # ring shows how far it is turned
        p.drawArc(QRectF(12, 22, 68, 68), 225 * 16, int(-270 * 16 * self.value))
        p.setPen(QPen(QColor("#000000"), 2))
        p.setBrush(QColor("#1b1b1d"))
        p.drawEllipse(QRectF(19, 29, 54, 54))
        p.translate(46, 56)
        p.rotate(-135 + 270 * self.value)
        p.setPen(QPen(QColor("#ffffff"), 4, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(0, -10, 0, -23)


class Pedals(QDialog):
    """Effect and reverb of one channel, laid out as two pedals."""
    # name of the two special knobs for each effect
    SPECIAL = {"Echo": ("TIME", "REPEAT"), "Big hall echo": ("TIME", "REPEAT"),
               "Voice delay": ("TIME", "REPEAT"), "Double voice": ("TIME", "REPEAT"),
               "Deep voice": ("PITCH",), "Chipmunk": ("PITCH",), "Robot": ("METAL",),
               "Telephone": ("THINNESS",), "Megaphone": ("DRIVE",),
               "Worship delay": ("TIME", "REPEAT"), "Ambient swell": ("DECAY",), "Shimmer": ("DECAY", "SPARKLE"),
               "Chorus": ("RATE", "DEPTH"), "Warm and bright": ("WARMTH", "AIR")}

    def __init__(self, parent, studio, key, store, strip_box):
        super().__init__(parent)
        self.setWindowTitle("Voice knobs")
        self.studio, self.key, self.store, self.strip_box = studio, key, store, strip_box
        outer = QVBoxLayout(self)
        self.row = QHBoxLayout()
        outer.addLayout(self.row)
        default = QPushButton("Default")
        default.setToolTip("Put every knob back to its starting position (reverb goes off)")
        default.setAutoDefault(False)
        default.clicked.connect(lambda _=False: self.restore())
        outer.addWidget(default, alignment=Qt.AlignRight)
        self.build()

    def restore(self):
        """Keeps the chosen effect; resets its knobs and the reverb."""
        for attr, value in cl.SOUND_DEFAULTS.items():
            self.store(attr, value)
        self.store("reverb", 0.0)
        self.build()

    def get(self, attr, default=0.0):
        return float(self.studio.audio_processing_settings.get(self.key, {}).get(attr, default))

    def pedal(self, title, choices, current, chosen, knobs, lit):
        frame = QFrame(objectName="pedal")
        frame.setStyleSheet("QFrame#pedal{background:#3a3d42;border:2px solid #6b7078;border-radius:14px}"
                            "QLabel{color:white}QComboBox{background:#111;color:white;padding:5px}")
        column = QVBoxLayout(frame)
        head = QLabel(f"<span style='color:{'#ff4052' if lit else '#555'}'>●</span>  {title}")
        head.setStyleSheet("font-size:22px;font-weight:700")
        column.addWidget(head, alignment=Qt.AlignCenter)
        box = QComboBox()
        box.addItems(choices)
        box.setCurrentIndex(current)
        box.currentIndexChanged.connect(chosen)
        column.addWidget(box)
        line = QHBoxLayout()
        for knob in knobs:
            line.addWidget(knob)
        column.addLayout(line)
        column.addStretch()
        self.row.addWidget(frame)

    def knob(self, title, attr, low, high, default, start=None):
        value = self.get(attr, cl.SOUND_DEFAULTS.get(attr, 0.0))
        if attr == "fx_level" and value < 0:
            value = start
        norm = lambda v: (v - low) / (high - low)
        return Knob(title, norm(value), norm(default), lambda x: self.store(attr, low + x * (high - low)))

    def build(self):
        while self.row.count():
            self.row.takeAt(0).widget().deleteLater()
        index = int(self.get("effect"))
        name = cl.VOICE_EFFECTS[index]
        knobs = []
        if index:
            repeat = name in cl.ADDED_EFFECTS
            start = 0.5 if repeat else 1.0
            knobs = [self.knob("LEVEL", "fx_level", 0, 1, start, start)]
            knobs += [self.knob(t, f"fx_p{n}", 0, 1, 0.5) for n, t in enumerate(self.SPECIAL[name], 1)]
            knobs += [self.knob("LOW", "fx_low", -12, 12, 0), self.knob("HIGH", "fx_high", -12, 12, 0)]

        def choose(i):
            self.strip_box.setCurrentIndex(i)               # also resets the knobs
            QTimer.singleShot(0, self.build)
        self.pedal("EFFECT", cl.VOICE_EFFECTS, index, choose, knobs, bool(index))

        def room(i):
            self.store("rv_type", i)
        level = self.knob("E.LEVEL", "reverb", 0, 0.8, 0)
        self.pedal("REVERB", cl.REVERB_TYPES, int(self.get("rv_type", 1)), room,
                   [level, self.knob("TONE", "rv_tone", 0, 1, 0.8), self.knob("TIME", "rv_time", 0, 1, 0.5)],
                   self.get("reverb") > 0)
        QTimer.singleShot(0, self.adjustSize)


class Switch(QCheckBox):
    """A check box drawn as an on/off switch."""
    on_color = None                              # set to override the theme colour when on

    def minimumSizeHint(self):
        return self.sizeHint()

    def sizeHint(self):
        return QSize(self.fontMetrics().horizontalAdvance(self.text()) + 52, 28)

    def hitButton(self, pos):
        return self.rect().contains(pos)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QColor(C["FG"]))
        p.drawText(self.rect().adjusted(0, 0, -44, 0), Qt.AlignVCenter | Qt.AlignLeft, self.text())
        x, y = self.width() - 38, (self.height() - 18) / 2
        p.setPen(QPen(QColor(C["ACCENT_TXT"]), 1) if self.hasFocus() else Qt.NoPen)
        p.setBrush(QColor((self.on_color or C["ACCENT"]) if self.isChecked() else C["BORDER"]))
        p.drawRoundedRect(QRectF(x, y, 36, 18), 9, 9)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("white" if self.on_color or not self.isChecked() else C["ON_ACCENT"]))
        p.drawEllipse(QRectF(x + (20 if self.isChecked() else 2), y + 2, 14, 14))


class Thumb(QLabel):
    """A screen picture that shrinks and grows with its card."""
    shot = None
    def setPixmap(self, shot):
        self.shot = shot
        self.setText("")
        self.update()

    def setText(self, text):
        if text:
            self.shot = None
        super().setText(text)

    def paintEvent(self, e):
        if not self.shot:
            return super().paintEvent(e)
        p = QPainter(self)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.fillRect(self.rect(), Qt.black)
        size = self.shot.size().scaled(self.size(), Qt.KeepAspectRatio)
        p.drawPixmap(QRect((self.width() - size.width()) // 2, (self.height() - size.height()) // 2,
                           size.width(), size.height()), self.shot)




class AudioDeviceWatcher(QObject):
    """Enumerates Windows audio endpoints off the UI thread and reports hot-plug changes."""
    devices_found = Signal(object, object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._lock = threading.Lock()
        self._running = False
        self._last = None

    def request_scan(self):
        with self._lock:
            if self._running:
                return
            self._running = True

        def scan():
            try:
                try:
                    microphones = cl.microphones()
                except Exception:
                    microphones = []
                try:
                    speakers = cl.speakers()
                except Exception:
                    speakers = []
                result = (tuple(microphones), tuple(speakers), tuple(asio_capture.names()))
                if result != self._last:
                    self._last = result
                    self.devices_found.emit(list(microphones), list(speakers))
            finally:
                with self._lock:
                    self._running = False

        threading.Thread(target=scan, name="TanghalDeck-AudioDeviceScan", daemon=True).start()

class AudioProcessingDialog(QDialog):
    """Live per-source gate, EQ and compressor controls for the audio bus."""
    def __init__(self, parent, channels, settings):
        super().__init__(parent)
        self.setWindowTitle("Audio Processing")
        self.setMinimumWidth(430)
        self.channels = channels
        self.settings = settings
        root = QVBoxLayout(self)
        root.addWidget(QLabel("Choose an input, then adjust its processing. Changes are applied live."))
        self.source = QComboBox()
        for key, channel in self.channels().items():
            label = getattr(channel, "label", "") or getattr(channel, "name", "") or ("Desktop Audio" if key == "spk" else "Mic / Aux" if key == "mic" else str(key))
            self.source.addItem(label, key)
        root.addWidget(QLabel("Input channel"))
        root.addWidget(self.source)
        self.controls = {}
        specs = [
            ("Noise gate threshold", "gate_threshold_db", -60, -20, -60, " dB"),
            ("Bass", "eq_bass_db", -12, 12, 0, " dB"),
            ("Mid", "eq_mid_db", -12, 12, 0, " dB"),
            ("Treble", "eq_treble_db", -12, 12, 0, " dB"),
            ("Compressor threshold", "comp_threshold_db", -36, 0, 0, " dB"),
            ("Compressor ratio", "comp_ratio", 1, 10, 1, ":1"),
        ]
        for title, attr, lo, hi, default, suffix in specs:
            row = QVBoxLayout()
            line = QHBoxLayout()
            label = QLabel(title)
            value = QLabel()
            line.addWidget(label)
            line.addStretch()
            line.addWidget(value)
            slider = QSlider(Qt.Horizontal)
            slider.setRange(lo, hi)
            slider.setValue(default)
            row.addLayout(line)
            row.addWidget(slider)
            root.addLayout(row)
            self.controls[attr] = (slider, value, suffix)
            slider.valueChanged.connect(lambda v, a=attr: self.apply_value(a, v))
        self.source.currentIndexChanged.connect(self.load_channel)
        self.default_button = QPushButton("Default")
        self.default_button.setToolTip("Turn off EQ, gate and compressor for this input")
        self.default_button.clicked.connect(self.reset_channel)
        root.addWidget(self.default_button)
        close = QPushButton("Close")
        close.clicked.connect(self.accept)
        root.addWidget(close)
        self.load_channel()

    def reset_channel(self, *_):
        for attr, (slider, _label, _suffix) in self.controls.items():
            value = {"gate_threshold_db": -60, "comp_ratio": 1}.get(attr, 0)
            slider.blockSignals(True)
            slider.setValue(value)
            slider.blockSignals(False)
            self.apply_value(attr, value)

    def load_channel(self, *_):
        key = self.source.currentData()
        channel = self.channels().get(key)
        saved = self.settings.setdefault(key, {})
        for attr, (slider, value, suffix) in self.controls.items():
            current = getattr(channel, attr, None) if channel else None
            if current is None:
                current = saved.get(attr)
            if current is None:
                current = -60 if attr == "gate_threshold_db" else (1 if attr == "comp_ratio" else 0)
            slider.blockSignals(True)
            slider.setValue(int(round(float(current))))
            slider.blockSignals(False)
            self.show_value(attr, slider.value())

    def show_value(self, attr, value):
        slider, label, suffix = self.controls[attr]
        if attr == "comp_ratio":
            label.setText(f"{value}{suffix}")
        elif attr == "gate_threshold_db" and value <= -60:
            label.setText("Off")
        elif attr == "comp_threshold_db" and value >= 0:
            label.setText("Off")
        else:
            label.setText(f"{value:+d}{suffix}")

    def apply_value(self, attr, value):
        self.show_value(attr, value)
        key = self.source.currentData()
        self.settings.setdefault(key, {})[attr] = value
        channel = self.channels().get(key)
        if channel:
            setattr(channel, attr, float(value))


class Studio(Window):
    """Adds sound, lyrics, recording and live to the preview."""
    proc = None
    live_studio = None
    def __init__(self, data, grab=None):
        self.data, self.grab = data, grab
        super().__init__()
        self.setWindowTitle("Camera & Live")
        self.setStyleSheet(themed(THEME))
        self.proc, self.latest, self.errors = None, b"", []
        try:                                        # same settings as the old window
            saved = safe_store.read_json((data / "camera_settings.json"))
        except Exception:
            saved = {}
        self.cfg = dict(cl.DEFAULTS, **saved)
        cl.Channel.sources = self.cfg.setdefault("device_sources", {})
        # Scenes have their own file, so saving other settings can never wipe them.
        try:
            stored = safe_store.read_json(data / "mixer_scenes.json")
            self.cfg["scenes"], self.cfg["last_scene"] = stored["scenes"], stored.get("last", "")
        except Exception:                                   # first run: move the old ones over
            if not self.cfg.get("scenes"):
                try:
                    old = safe_store.read_json(data / "camera_settings.json.bak")
                    self.cfg["scenes"] = old.get("scenes", {})
                except Exception:
                    pass
        side = QVBoxLayout()
        row = QHBoxLayout()
        self.layout().removeWidget(self.view)
        row.addWidget(self.view, 1)
        row.addLayout(side)
        self.layout().addLayout(row, 1)

        def pick(title, items, value):
            box = QComboBox()
            box.addItems(items)
            box.setCurrentText(str(value))
            side.addWidget(QLabel(title))
            side.addWidget(box)
            return box
        try:
            mics = cl.microphones()
        except Exception:
            mics = []
        try:
            outs = cl.speakers()
        except Exception:
            outs = []
        # Keep the initial device snapshot on the Studio instance. build_docks()
        # runs later and must not depend on the local `mics` variable.
        self.available_audio_inputs = list(dict.fromkeys(self.same_devices(mics)))
        self.available_audio_outputs = list(dict.fromkeys(outs))
        self.mixer = cl.Mixer()
        self.audio_processing_settings = self.cfg.setdefault("audio_processing", {})
        self.meters = []
        left, strips = QVBoxLayout(), QHBoxLayout()
        row.removeWidget(self.view)
        row.insertLayout(0, left, 1)
        left.addWidget(self.view, 1)
        left.addLayout(strips)
        self.pickers, self.faders, self.extras = {}, {}, {}
        strips.setSpacing(2)
        self.strips_layout = strips
        for kind, title, names in (("spk", "Desktop Audio", outs), ("mic", "Mic/Aux", mics)):
            panel = QFrame(objectName="strip")
            panel.setFixedWidth(116)
            panel.setStyleSheet(themed(STRIP_STYLE))
            column, middle = QVBoxLayout(panel), QHBoxLayout()
            column.setContentsMargins(3, 0, 3, 3)
            column.setSpacing(2)
            column.addWidget(QLabel("Global", objectName="global", alignment=Qt.AlignCenter))
            head = QLabel(title, alignment=Qt.AlignCenter)
            column.addWidget(head)
            box = self.pickers[kind] = QComboBox()
            box.addItems(["(off)"] + names)
            box.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
            box.setMinimumContentsLength(4)
            box.view().setMinimumWidth(280)
            box.currentTextChanged.connect(box.setToolTip)
            readout, meter, fader = QLabel(alignment=Qt.AlignCenter), Meter(kind), QSlider(Qt.Vertical)
            fader.setRange(-60, 6)
            fader.setValue(int(float(self.cfg[kind + "db"])))
            mute = QPushButton("M", objectName="mute")
            mute.setCheckable(True)
            mute.setChecked(bool(self.cfg[kind + "mute"]))
            solo = QPushButton("S", objectName="solo")
            solo.setCheckable(True)
            solo.setToolTip("Listen in headphones only (the live sound does not change)")
            column.addWidget(box)
            column.addWidget(readout)
            middle.addStretch()
            middle.addWidget(fader)
            middle.addWidget(meter)
            middle.addStretch()
            column.addLayout(middle, 1)
            boost = QComboBox()
            if kind == "mic":
                for db in (0, 6, 12, 18, 24, 30):
                    boost.addItem(f"Boost +{db}", db)
                boost.setCurrentIndex(max(0, boost.findData(int(self.cfg.get("micboost", 12)))))
                column.addWidget(boost)
            else:
                column.addSpacing(boost.sizeHint().height() + 2)
            keys = QHBoxLayout()
            keys.addWidget(mute)
            keys.addWidget(solo)
            column.addLayout(keys)
            fx = QPushButton("EQ / Dyn")
            fx.clicked.connect(lambda _=False, k=kind: self.open_processing(k))
            column.addWidget(fx)
            self.add_extras(column, kind)
            column.addWidget(self.preset_box(kind))
            column.addWidget(self.new_preset_button(kind))
            column.addWidget(self.rename_button(head, kind, title))
            strips.addWidget(panel)
            self.meters.append((kind, meter))
            self.faders[kind] = (fader, mute, boost)
            def change(_=None, kind=kind, box=box, fader=fader, mute=mute, boost=boost, readout=readout, solo=solo):
                old = self.mixer.channels.get(kind)
                name = box.currentText()
                name = "" if name == "(off)" else name
                if not old or old.name != name or (name and not old.alive):
                    if old:
                        old.close()
                    previous = old
                    old = LoudChannel(name, kind == "spk", self.errors)
                    if previous:                    # keep Guitar FX and reverb send on from the first block
                        old.rig, old.send = previous.rig, getattr(previous, "send", 0.0)
                    self.mixer.set_channel(kind, old)
                for attr, value in self.audio_processing_settings.get(kind, {}).items():
                    if hasattr(old, attr):
                        setattr(old, attr, float(value))
                old.solo = solo.isChecked()
                db = fader.value() + (boost.currentData() or 0)
                on = kind != "mic" or self.cfg.get("pcvol", "1") == "1"
                for widget in (fader, mute, boost):
                    widget.setEnabled(on)
                old.gain = 1.0 if not on else 0.0 if mute.isChecked() or fader.value() <= -60 else 10 ** (db / 20)
                readout.setText("-inf dB" if fader.value() <= -60 else f"{fader.value():+d} dB")
                mute.setToolTip("Unmute" if mute.isChecked() else "Mute")
            solo.toggled.connect(lambda value, kind=kind: setattr(self.mixer.channels[kind], "solo", bool(value))
                                 if kind in self.mixer.channels else None)
            # Remember the pick at once, or the device scan puts the old one back over "(off)".
            box.activated.connect(lambda _=0, k="mic" if kind == "mic" else "speaker", box=box:
                                  self.cfg.__setitem__(k, box.currentText()))
            for signal in (box.currentIndexChanged, fader.valueChanged, mute.toggled, boost.currentIndexChanged):
                signal.connect(change)
            if names:
                wanted = self.cfg["mic"] if kind == "mic" else self.cfg["speaker"]
                box.setCurrentText(wanted if wanted in names else
                                   ("(off)" if wanted in (cl.NO_MIC, cl.NO_SOUND, "(off)") else names[0]))
            change()

        try:
            songs = json.loads((data / "saved_lyrics.json").read_text(encoding="utf-8"))
        except Exception:
            songs = []
        self.songs = songs
        search, results = QLineEdit(), QListWidget()
        search.setPlaceholderText("🔍  Search saved lyrics (title or words)")
        search.setClearButtonEnabled(True)
        search.setStyleSheet(themed("QLineEdit{padding:7px 9px;border:1px solid $BORDER;border-radius:6px;"
                                    "background:$INPUT}QLineEdit:focus{border-color:$ACCENT}"))
        results.setMaximumHeight(130)
        results.hide()
        side.addWidget(search)
        side.addWidget(results)
        song = pick("Lyrics", [str(x.get("title", "Song")) for x in songs], "")
        self.lines = QListWidget()
        side.addWidget(self.lines, 1)
        self.caption = QGraphicsPathItem(self.frame)
        self.caption.setBrush(QBrush(Qt.white))
        self.caption.setPen(QPen(Qt.black, 2))
        self.caption.setZValue(5)
        def load(i):
            self.lines.clear()
            if 0 <= i < len(self.songs):
                self.lines.addItems([t.strip() for t in str(self.songs[i].get("lyrics", "")).splitlines() if t.strip()])
            self.show_line(-1)
        song.currentIndexChanged.connect(load)
        def find(text):
            words = text.casefold().split()
            results.clear()
            results.setVisible(bool(words))
            if not words:
                return
            found = []
            for i, x in enumerate(self.songs):
                title = str(x.get("title", "Song"))
                everything = f"{title} {x.get('folder', '')} {x.get('lyrics', '')}".casefold()
                if all(w in everything for w in words):
                    found.append((not all(w in title.casefold() for w in words), i, title))
            for _, i, title in sorted(found):          # title matches first
                item = QListWidgetItem(title, results)
                item.setData(Qt.UserRole, i)
            if not found:
                results.addItem("No matching songs")
        def choose(item):
            i = item.data(Qt.UserRole) if item else None
            if i is None:
                return
            song.setCurrentIndex(i)
            search.clear()
            self.lines.setFocus()
        search.textChanged.connect(find)
        search.returnPressed.connect(lambda: choose(results.item(0)))
        results.itemClicked.connect(choose)
        self.lines.currentRowChanged.connect(self.show_line)
        step = lambda d: self.lines.setCurrentRow(max(0, min(self.lines.count() - 1, self.lines.currentRow() + d)))
        nav = QHBoxLayout()
        for text, action in (("Previous", lambda: step(-1)), ("Next", lambda: step(1)),
                             ("Hide", lambda: self.lines.setCurrentRow(-1))):
            button = QPushButton(text)
            button.clicked.connect(action)
            nav.addWidget(button)
        side.addLayout(nav)
        for key, d in ((Qt.Key_PageDown, 1), (Qt.Key_PageUp, -1), (Qt.Key_Right, 1), (Qt.Key_Left, -1)):
            QShortcut(QKeySequence(key), self, activated=lambda d=d: step(d))
        load(0)

        self.layout_box = pick("Display layout", [cl.CORNER, cl.FULL], self.store.value("layout", cl.CORNER))
        self.layout_box.currentTextChanged.connect(self.set_layout)
        self.out = pick("Show live on", ["(none)"] + [x.name() for x in self.screens], self.store.value("out", "(none)"))
        self.out.currentTextChanged.connect(lambda t: (self.store.setValue("out", t), self.open_output()))
        self.output, self.small_box, self.recommended = None, self.overlay.box(), []
        self.mic_boxes = []
        self.server = QLineEdit(cl.FB_SERVER)
        self.key = QLineEdit()
        self.key.setEchoMode(QLineEdit.Password)
        self.key.setPlaceholderText("Facebook stream key")
        self.keep = Switch("Record while live")
        self.keep.on_color = "#22a55a"
        self.keep.setChecked(bool(self.cfg["keep"]))
        for widget in (self.server, self.key, self.keep):
            side.addWidget(widget)
        self.buttons = []
        for text, action in (("Go live on Facebook", lambda: self.start(True)),
                             ("Record", lambda: self.start(False)), ("Stop", self.finish)):
            button = QPushButton(text)
            button.clicked.connect(action)
            side.addWidget(button)
            self.buttons.append(button)
        for text, action in (("Settings", self.settings), ("Recordings", self.show_recordings),
                             ("Refresh devices", self.refresh)):
            button = QPushButton(text)
            button.clicked.connect(action)
            side.addWidget(button)
        self.status = QLabel("Ready")
        self.status.setWordWrap(True)
        side.addWidget(self.status)
        self.frames = QTimer(self, timeout=self.grab_frame, interval=33)
        self.frames.setTimerType(Qt.PreciseTimer)
        QTimer(self, timeout=self.tick, interval=60).start()
        threading.Thread(target=video_encoder, daemon=True).start()
        self.set_layout(self.layout_box.currentText())
        self.set_camera(self.camera_box.currentIndex())
        self.screen_box.setCurrentText(self.store.value("screen", "(none)"))
        self.build_docks(side)
        self.audio_device_watcher = AudioDeviceWatcher(self)
        self.audio_device_watcher.devices_found.connect(self.apply_audio_devices)
        self.audio_device_timer = QTimer(self, timeout=self.audio_device_watcher.request_scan, interval=5000)
        self.audio_device_timer.start()
        self.audio_device_watcher.request_scan()

    def apply_audio_devices(self, microphones, speakers):
        """Update endpoints without interrupting a running stream; keep the universal input picker current."""
        microphones = self.same_devices(microphones)
        # ASIO drivers can be added by hand only, so they are not offered as Mic/Aux.
        self.available_audio_inputs = list(dict.fromkeys([*microphones, *asio_capture.names()]))
        if hasattr(self, "add_input_device"):
            current_add = self.add_input_device.currentText()
            self.add_input_device.blockSignals(True)
            self.add_input_device.clear()
            self.add_input_device.addItems(self.available_audio_inputs)
            self.add_input_device.setCurrentText(current_add)
            self.add_input_device.blockSignals(False)
        for kind, devices in (("mic", microphones), ("spk", speakers)):
            box = self.pickers[kind]
            current = box.currentText()
            saved = self.cfg.get("mic" if kind == "mic" else "speaker", "")
            follow_default = (kind == "spk" and saved != "(off)" and
                              getattr(self, "follow_default_playback", None) is not None and
                              self.follow_default_playback.isChecked())
            # cl.speakers() deliberately returns the current Windows default endpoint first.
            # When follow-default is enabled, select that endpoint even if the previously
            # selected endpoint is still present (e.g. Speakers remains listed after
            # Windows switches the default to Headphones). Changing the combo emits the
            # existing channel callback, which closes and reopens only Desktop Audio.
            wanted = (devices[0] if follow_default and devices else
                      current if current in devices else saved if saved in devices else "(off)")
            values = ["(off)"] + list(devices)
            if [box.itemText(i) for i in range(box.count())] == values and current == wanted:
                continue
            box.blockSignals(True)
            box.clear()
            box.addItems(values)
            box.setCurrentText(wanted)
            box.blockSignals(False)
            box.currentIndexChanged.emit(box.currentIndex())
        self.status.setText("Audio devices detected automatically.")
        if hasattr(self, "trim_panel") and microphones:
            known = self.cfg.get("known_inputs") or []       # empty on a first run: add every input
            in_use = (self.pickers["mic"].currentText(), self.cfg.get("mic"))
            for name in self.available_audio_inputs:
                if name not in known and name not in in_use and not name.startswith(asio_capture.PREFIX):
                    # added muted so nothing unexpected goes on air
                    self.cfg.setdefault("universal_audio_settings", {}).setdefault(name, {})["muted"] = True
                    self.add_universal_audio_input(name)
                    self.status.setText(f"New input detected: {name}. Press M in the Mixer to unmute.")
            self.cfg["known_inputs"] = sorted(set(known) | set(self.available_audio_inputs))
        if hasattr(self, "trim_panel"):
            for name in list(self.cfg.get("universal_audio_inputs", [])):
                self.add_universal_audio_input(name, restore=True)

    def build_docks(self, side):
        """Move everything into panels that can be dragged, resized, floated and hidden."""
        outer = self.layout()
        bar, row = outer.takeAt(0).layout(), outer.takeAt(0).layout()
        host = self.host = QMainWindow()
        host.setWindowFlags(Qt.Widget)
        self.view.setStyleSheet("QGraphicsView { border: 2px solid #e5484d; border-radius: 4px; }")
        self.view.setMinimumSize(420, 260)
        host.setCentralWidget(self.view)
        def dock(name, area):
            d = QDockWidget(name, host)
            d.setObjectName(name)
            body, scroll = QWidget(), QScrollArea()
            layout = QVBoxLayout(body)
            layout.setContentsMargins(4, 4, 4, 4)
            scroll.setWidget(body)
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QFrame.NoFrame)
            d.setWidget(scroll)
            host.addDockWidget(area, d)
            return d, layout
        screens, screens_in = dock("Screens", Qt.LeftDockWidgetArea)
        sources, sources_in = dock("Sources", Qt.BottomDockWidgetArea)
        controls, controls_in = dock("Controls", Qt.BottomDockWidgetArea)
        lyrics, lyrics_in = dock("Lyrics", Qt.BottomDockWidgetArea)
        mixer, mixer_in = dock("Audio Mixer", Qt.BottomDockWidgetArea)
        host.tabifyDockWidget(controls, lyrics)        # drag a tab out to separate them
        controls.raise_()
        self.docks = [mixer, sources, controls, lyrics, screens]
        # Keep the old dock slot for saved-layout compatibility, but move the
        # actual console into its own workstation window.
        mixer.hide()
        mixer.setFeatures(QDockWidget.NoDockWidgetFeatures)

        self.mixer_window = QMainWindow(self, Qt.Window)
        self.mixer_window.setWindowTitle("TanghalDeck · Audio Mixer")
        self.mixer_window.setMinimumSize(820, 480)
        self.mixer_window.resize(1180, 700)
        mixer_root = QWidget()
        mixer_root_layout = QVBoxLayout(mixer_root)
        mixer_root_layout.setContentsMargins(10, 8, 10, 10)
        mixer_root_layout.setSpacing(8)

        mixer_header = QWidget(objectName="mixerHeader")
        mixer_header_layout = QHBoxLayout(mixer_header)
        mixer_header_layout.setContentsMargins(12, 8, 12, 8)
        mixer_title = QLabel("AUDIO CONSOLE")
        mixer_title.setStyleSheet("font-size:16px;font-weight:700;letter-spacing:1px")
        mixer_subtitle = QLabel("Live input · channel processing · master output")
        mixer_subtitle.setStyleSheet(themed("color:$MUTED"))
        mixer_header_layout.addWidget(mixer_title)
        mixer_title.hide()
        mixer_header_layout.addSpacing(14)
        mixer_subtitle.hide()
        mixer_header_layout.addStretch()
        self.mixer_status = QLabel("MASTER BUS · READY")
        self.mixer_status.setStyleSheet("color:#72d69a;font-weight:600")
        mixer_header_layout.addWidget(self.mixer_status)
        mixer_header.setStyleSheet(themed("QWidget#mixerHeader{background:$PANEL;border:1px solid $BORDER;border-radius:7px}"))
        mixer_root_layout.addWidget(mixer_header)

        console_scroll = QScrollArea()
        console_scroll.setWidgetResizable(True)
        console_scroll.setFrameShape(QFrame.NoFrame)
        console_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        console_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        console_body = QWidget()
        console = self.strips_layout
        console.setParent(None)
        console.setSpacing(5)
        console.setContentsMargins(4, 4, 4, 4)
        console_body.setLayout(console)
        console_scroll.setWidget(console_body)
        console_scroll.setStyleSheet(themed("QScrollArea{background:$BG;border:1px solid $BORDER;border-radius:7px}"))
        mixer_root_layout.addWidget(console_scroll, 1)

        utility_panel = QFrame()
        utility_panel.setObjectName("mixerUtility")
        utility_panel.setStyleSheet(themed("QFrame#mixerUtility{background:$PANEL;border:1px solid $BORDER;border-radius:7px}"))
        utility_layout = QVBoxLayout(utility_panel)
        utility_layout.setContentsMargins(8, 6, 8, 6)
        utility_layout.setSpacing(8)
        mixer_root_layout.addWidget(utility_panel)
        self.mixer_window.setCentralWidget(mixer_root)
        QApplication.instance().installEventFilter(FaderReset(self.mixer_window))
        self.dynamic_audio_strips = {}
        self.split_sources = {}                 # device name -> the capture feeding its IN strips
        self.available_audio_inputs = list(getattr(self, "available_audio_inputs", []))
        self.trim_panel = QWidget()
        self.trim_panel.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Preferred)
        self.trim_layout = QHBoxLayout(self.trim_panel)
        self.trim_layout.setContentsMargins(0, 0, 0, 0)
        master, column = self.make_strip("MASTER", "#c0392b")
        self.master = Meter("master")
        readout, fader = QLabel(alignment=Qt.AlignCenter), QSlider(Qt.Vertical)
        fader.setRange(-60, 6)
        def set_master(db):
            self.mixer.volume = 0.0 if db <= -60 else 10 ** (db / 20)
            self.cfg["masterdb"] = str(db)
            readout.setText("off" if db <= -60 else f"{db:+d} dB")
        fader.valueChanged.connect(set_master)
        self.master_fader = fader
        fader.setValue(int(self.cfg.get("masterdb") or 0))
        set_master(fader.value())
        middle = QHBoxLayout()
        middle.addWidget(fader)
        middle.addWidget(self.master)
        column.addWidget(readout)
        column.addLayout(middle, 1)
        self.limit_light = QLabel("LIMIT", alignment=Qt.AlignCenter)
        column.addWidget(self.limit_light)
        master.setFixedWidth(116)
        console.addWidget(self.trim_panel)
        self.trim_meters = []
        options = QHBoxLayout()
        console.addStretch()
        console.addWidget(master)
        self.monitor = InputMonitor(self, self.store)
        monitor_button = QPushButton("Input Monitor")
        monitor_button.clicked.connect(lambda: (self.monitor.show(), self.monitor.raise_()))
        options.addWidget(QLabel("TOOLS", styleSheet="font-weight:bold;color:#2dd4bf"))
        options.addWidget(monitor_button)
        band_button = QPushButton("Test Band")
        band_button.setToolTip("Try amps and effects with a practice band (speakers only, not on air)")
        def open_band():
            if not getattr(self, "test_band", None):
                self.test_band = test_band.TestBand(self.mixer_window, console, self.trim_panel, Meter, themed(STRIP_STYLE),
                                                     studio=self, dialogs=(AudioProcessingDialog, Pedals))
                self.apply_band()           # start with the levels of the scene in use
                self.paint_mutes()
            self.test_band.show()
            self.test_band.raise_()
        band_button.clicked.connect(open_band)
        options.addWidget(band_button)
        self.audio_processing_settings = self.cfg.setdefault("audio_processing", {})
        def open_processing(key=None):
            dialog = AudioProcessingDialog(self, lambda: self.mixer.channels,
                                           self.audio_processing_settings)
            if isinstance(key, str):
                dialog.source.setCurrentIndex(max(0, dialog.source.findData(key)))
            dialog.exec()
            # Persist settings using the same camera settings file as the rest
            # of the mixer controls.
            try:
                safe_store.write_text(self.data / "camera_settings.json", json.dumps(self.cfg, indent=2))
            except Exception as exc:
                self.errors.append(f"Could not save audio processing settings: {exc}")
        processing_button = QPushButton("EQ / Gate / Compressor")
        processing_button.clicked.connect(lambda _=False: open_processing())
        self.open_processing = open_processing
        scenes = self.cfg.setdefault("scenes", {})
        for old in ("1", "2", "3"):                 # scenes saved by the earlier version
            if old in scenes:
                scenes[f"Scene {old}"] = scenes.pop(old)
        self.scene_box = QComboBox()
        self.scene_box.setMinimumContentsLength(14)
        self.scene_box.addItems(list(scenes))
        self.scene_box.setPlaceholderText("No scene yet")
        if self.cfg.get("last_scene") in scenes:
            self.scene_box.setCurrentText(self.cfg["last_scene"])
        if scenes:
            self.store_scenes()
        mixer_header_layout.addWidget(self.scene_box)
        self.scene_box.setToolTip("Choosing a scene applies it immediately")
        self.scene_box.activated.connect(lambda i: self.recall_scene(self.scene_box.itemText(i)))
        for text, action in (("Save", lambda: self.scene_box.currentText() and self.save_scene(self.scene_box.currentText())),
                             ("New scene", self.new_scene), ("Delete", self.delete_scene)):
            button = QPushButton(text)
            button.clicked.connect(lambda _=False, run=action: run())
            mixer_header_layout.addWidget(button)
        auto = QCheckBox("Auto Level")
        auto.setToolTip("Gently raises a quiet mix and lowers a loud one")
        def set_auto(on):
            self.mixer.auto = bool(on)
            self.cfg["autolevel"] = bool(on)
        auto.toggled.connect(set_auto)
        auto.setChecked(bool(self.cfg.get("autolevel", False)))
        mixer_header_layout.addWidget(auto)
        default = QPushButton("Default")
        default.setToolTip("Reset levels, pan, solo, EQ and dynamics")
        default.clicked.connect(lambda _=False: self.confirm_default())
        mixer_header_layout.addWidget(default)
        beta = QPushButton("Beta test")
        self.beta_dialog = None
        def show_beta():
            self.beta_dialog = self.beta_dialog or BetaTestDialog(self.mixer_window, self.strips_layout, self.trim_panel)
            self.beta_dialog.show()
            self.beta_dialog.raise_()
        beta.clicked.connect(lambda _=False: show_beta())
        mixer_header_layout.addWidget(beta)
        clear = QPushButton("Clear solo")
        clear.clicked.connect(lambda _=False: [c["solo"].setChecked(False) for c in self.scene_controls().values()])
        mixer_header_layout.addWidget(clear)
        mute_all = QPushButton("Mute all")
        mute_all.setToolTip("Mute everything in the mixer, the recording and Facebook Live (Ctrl+M)")
        mute_all.setCheckable(True)
        mute_all.setStyleSheet("QPushButton:checked{background:#d32f2f;color:white}")
        def set_mute_all(on):
            self.mixer.mute_all = on
            self.paint_mutes()
        mute_all.toggled.connect(set_mute_all)
        mixer_header_layout.addWidget(mute_all)
        hotkey = QShortcut(QKeySequence("Ctrl+M"), self.mixer_window, activated=mute_all.toggle)
        hotkey.setContext(Qt.ApplicationShortcut)
        mixer_view.install(self, mixer_header_layout, console)
        options.addWidget(processing_button)
        self.add_input_device = QComboBox()
        self.add_input_device.setMinimumContentsLength(18)
        self.add_input_device.addItems(self.available_audio_inputs)
        self.add_input_device.setToolTip("Select a detected physical or virtual audio input")
        add_input_button = QPushButton("＋ Add")
        add_input_button.clicked.connect(lambda: self.add_universal_audio_input(self.add_input_device.currentText()))
        divider = QFrame()
        divider.setFrameShape(QFrame.VLine)
        options.addSpacing(8)
        options.addWidget(divider)
        options.addSpacing(8)
        options.addWidget(QLabel("ADD INPUT", styleSheet="font-weight:bold;color:#2dd4bf"))
        options.addWidget(self.add_input_device)
        options.addWidget(add_input_button)
        self.retry_at, self.tries = 0.0, 0
        self.input_box, self.input_count = QComboBox(), None
        self.input_box.activated.connect(lambda _: self.cfg.update(micpick=self.input_box.currentData()))
        delay = QSpinBox()
        delay.setRange(0, 2000)
        delay.setSingleStep(20)
        delay.setSuffix(" ms")
        def set_delay(ms):
            self.mixer.delay, self.cfg["delay"] = ms // 20, str(ms)
        delay.valueChanged.connect(set_delay)
        delay.setValue(int(self.cfg.get("delay") or 0))
        pc = Switch("Adjust PC volume")
        pc.on_color = "#22a55a"                      # green when on
        pc.setMinimumWidth(pc.sizeHint().width())    # keeps the whole label visible
        pc.setChecked(self.cfg.get("pcvol", "1") == "1")
        self.trim_panel.setVisible(pc.isChecked())
        def set_pc(on):
            self.cfg["pcvol"] = "1" if on else ""
            self.trim_panel.setVisible(on)
            fader = self.faders["mic"][0]
            fader.valueChanged.emit(fader.value())      # applies the gain again
        pc.toggled.connect(set_pc)
        options2 = QHBoxLayout()                     # second row, so nothing is squeezed
        options2.addWidget(QLabel("STREAM", styleSheet="font-weight:bold;color:#2dd4bf"))
        for text, widget in (("Mic/Aux inputs to stream", self.input_box), ("Audio delay", delay)):
            options2.addWidget(QLabel(text))
            options2.addWidget(widget)
        self.follow_default_playback = QCheckBox("Follow Windows default playback")
        self.follow_default_playback.setToolTip(
            "Automatically switch Desktop Audio loopback when Windows changes between speakers, headphones, or another default output.")
        self.follow_default_playback.setChecked(bool(self.cfg.get("follow_default_playback", True)))
        def set_follow_default_playback(enabled):
            self.cfg["follow_default_playback"] = bool(enabled)
            try:
                safe_store.write_text(self.data / "camera_settings.json", json.dumps(self.cfg, indent=2))
            except Exception as exc:
                self.errors.append(f"Could not save playback-follow setting: {exc}")
            if hasattr(self, "audio_device_watcher"):
                self.audio_device_watcher.request_scan()
        self.follow_default_playback.toggled.connect(set_follow_default_playback)
        options2.addWidget(self.follow_default_playback)
        options2.addSpacing(16)
        options2.addWidget(QLabel("PC", styleSheet="font-weight:bold;color:#2dd4bf"))
        options2.addWidget(pc)
        options.addStretch()
        options2.addStretch()
        utility_layout.addLayout(options)
        utility_layout.addLayout(options2)

        def move(item, target):
            if item.widget():
                target.addWidget(item.widget())
            elif item.layout():
                item.layout().setParent(None)
                target.addLayout(item.layout())
        while bar.count():
            move(bar.takeAt(0), sources_in)
        target = lyrics_in
        while side.count():
            item = side.takeAt(0)
            if item.widget() is self.server:
                target = controls_in
            move(item, target)
            if target is lyrics_in and item.layout():      # Previous / Next / Hide ends the lyrics
                target = sources_in
        sources_in.addStretch()
        bar.deleteLater()
        row.deleteLater()

        panels = QPushButton("Customize window")
        menu = QMenu(panels)
        for d in self.docks[1:]:
            menu.addAction(d.toggleViewAction())
        menu.addSeparator()
        lock = menu.addAction("Lock panels")
        lock.setCheckable(True)
        def set_lock(on):
            free = QDockWidget.DockWidgetMovable | QDockWidget.DockWidgetClosable | QDockWidget.DockWidgetFloatable
            for d in self.docks[1:]:
                d.setFeatures(QDockWidget.NoDockWidgetFeatures if on else free)
            self.store.setValue("locked", int(on))
        lock.toggled.connect(set_lock)
        menu.addAction("Reset layout", lambda: (lock.setChecked(False), host.restoreState(self.default_state),
                                                self.default_sizes()))
        panels.setMenu(menu)
        show_screens = QToolButton()
        show_screens.setDefaultAction(screens.toggleViewAction())
        open_mixer = QPushButton("🎚  Mixer")
        open_mixer.setToolTip("Open the separate audio mixer workstation")
        open_mixer.setCursor(Qt.PointingHandCursor)
        open_mixer.setStyleSheet("QPushButton{background:#315fbd;color:white;border:0;border-radius:5px;padding:7px 16px;font-weight:600}QPushButton:hover{background:#3d70d4}")
        def show_mixer():
            self.mixer_window.show()
            self.mixer_window.raise_()
            self.mixer_window.activateWindow()
        open_mixer.clicked.connect(show_mixer)
        self.open_mixer_button = open_mixer
        self.live_studio = live_studio.Controller(self)
        camera_bridge.attach(self)
        open_studio = QPushButton("🎬  Live Studio")
        open_studio.setToolTip("Preview and Program, camera switching, picture-in-picture, lower thirds, transitions")
        open_studio.setStyleSheet("QPushButton{background:#b4232a;color:white;border:0;border-radius:5px;"
                                  "padding:7px 16px;font-weight:600}QPushButton:hover{background:#d32f2f}")
        open_studio.clicked.connect(lambda _=False: self.live_studio.open())
        top = QHBoxLayout()
        for button in (panels, show_screens, open_mixer, open_studio):
            button.setCursor(Qt.PointingHandCursor)
            top.addWidget(button)
        top.addStretch()
        outer.addLayout(top)
        self.build_strip(screens_in)
        outer.addWidget(host, 1)
        self.make_responsive()
        self.default_sizes()
        self.default_state = host.saveState()
        if self.store.contains("docks_v2"):
            host.restoreState(self.store.value("docks_v2"))
        mixer.hide()  # older saved layouts may have shown the former embedded mixer dock
        lock.setChecked(bool(int(self.store.value("locked", 0))))
        if self.store.contains("mixer_geometry"):
            self.mixer_window.restoreGeometry(self.store.value("mixer_geometry"))
        menu_bar.install(self)

    # ----- panels that follow their own size -----
    def make_responsive(self):
        """Fit the contents to each panel's width, instead of cutting them off at the edge."""
        mixer, sources, controls, lyrics, screens = self.docks
        for d, narrowest in ((sources, 188), (controls, 210), (lyrics, 210), (screens, 180)):
            d.setMinimumWidth(narrowest)            # stops dragging before anything gets unreadable
            d.widget().setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            body = d.widget().widget()
            for box in body.findChildren(QComboBox):    # long device names no longer force a width
                box.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
                box.setMinimumContentsLength(1)
                box.setMinimumWidth(0)
                box.view().setMinimumWidth(240)         # the open list stays readable
                box.currentTextChanged.connect(box.setToolTip)
                box.setToolTip(box.currentText())
            for edit in body.findChildren(QLineEdit):
                edit.setMinimumWidth(0)
            for label in body.findChildren(QLabel):
                if not isinstance(label, Thumb):
                    label.setWordWrap(True)
            for button in body.findChildren(QPushButton):
                button.setMinimumWidth(0)
                button.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        screens.widget().installEventFilter(self)

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Resize and watched is self.docks[4].widget():
            self.arrange_cards()                        # right away, while the bar is being dragged
        return super().eventFilter(watched, event)

    # ----- live screens strip: every display inside this window -----
    def build_strip(self, outer):
        self.strip = QWidget()
        self.cards_grid = QGridLayout(self.strip)
        self.cards_grid.setContentsMargins(2, 2, 2, 2)
        self.cards_grid.setSpacing(8)
        self.cards_grid.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        outer.addWidget(self.strip)
        outer.addStretch()
        self.cards, self.armed = {}, None
        QTimer(self, timeout=self.update_strip, interval=1200).start()

    def arrange_cards(self):
        """As many columns as the panel is wide, with each card sized to fill its column."""
        scroll = self.docks[4].widget()
        # room left beside the scroll bar, so the size does not jump when the bar appears
        room = scroll.width() - scroll.verticalScrollBar().sizeHint().width() - 12
        columns = max(1, (room + 8) // 224)
        width = max(140, min(320, (room - 8 * (columns - 1)) // columns))
        for i, (card, _title, picture, _button) in enumerate(self.cards.values()):
            card.setFixedWidth(width)
            picture.setFixedHeight((width - 20) * 9 // 16)
            self.cards_grid.addWidget(card, i // columns, i % columns)

    def all_screens(self):
        found = {s.name(): s for s in QApplication.screens()}
        found.update({"Test: " + t["name"]: t for t in self.test_screens()})
        return found

    def make_card(self, key):
        card = QFrame(objectName="card")
        column = QVBoxLayout(card)
        column.setContentsMargins(8, 8, 8, 8)
        title, picture, button = QLabel(), Thumb(alignment=Qt.AlignCenter), QPushButton()
        title.setWordWrap(True)
        button.setMinimumWidth(0)
        button.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        picture.setStyleSheet("background:black")
        button.setCursor(Qt.PointingHandCursor)
        button.clicked.connect(lambda: self.live_screen(key))
        for widget in (title, picture, button):
            column.addWidget(widget)
        return card, title, picture, button

    def update_strip(self):
        if not self.strip.isVisible() or self.isMinimized():
            return
        found = self.all_screens()                    # follows displays plugged in or test mode changes
        for key in [k for k in self.cards if k not in found]:
            self.cards.pop(key)[0].deleteLater()
        if self.armed and time.monotonic() > self.armed[1]:
            self.armed = None
        # A screenshot of every display is slow and pauses the preview, so take them less often,
        # and much less often while recording or live (about every 10 seconds instead of 1).
        self.thumb_tick = getattr(self, "thumb_tick", -1) + 1
        refresh = self.thumb_tick % (8 if self.proc else 3) == 0
        for key, source in found.items():
            new = key not in self.cards
            if new:
                self.cards[key] = self.make_card(key)
            card, title, picture, button = self.cards[key]
            shot = QPixmap()
            take = new or refresh
            if isinstance(source, dict):
                label = key[6:] + "  ·  TEST"
                if not take:
                    pass
                elif source.get("image"):
                    shot = QPixmap(source["image"])
                elif source.get("hwnd") and self.grab:
                    image = self.grab(source["hwnd"], source["w"], source["h"])
                    if image:
                        shot = QPixmap.fromImage(QImage(image.convert("RGBX").tobytes(), image.width,
                                                        image.height, QImage.Format_RGBX8888).copy())
            else:
                main = source == QApplication.primaryScreen()
                label = key.replace("\\\\.\\", "") + ("  ·  MAIN" if main else "")
                if take:
                    shot = source.grabWindow(0)
            if not take:
                pass        # keep the last thumbnail
            elif shot.isNull():
                picture.setText("Nothing shown yet")
            else:
                picture.setPixmap(shot.scaled(640, 360, Qt.KeepAspectRatio, Qt.SmoothTransformation))
            pinned = self.screen_box.currentText() == key
            on_air = pinned and self.proc and self.mode == "LIVE"
            armed = bool(self.armed) and self.armed[0] == key
            title.setText(("● ON AIR  " if on_air else "📌 PINNED  " if pinned else "") + label)
            title.setStyleSheet("font-weight:600")
            card.setStyleSheet("QFrame#card{background:" + C["PANEL"] + ";border-radius:8px;border:2px solid %s}"
                               % ("#e5484d" if pinned else C["BORDER"]))
            button.setText("Click again to GO LIVE" if armed else "Unpin" if pinned else "Live this Screen")
            button.setStyleSheet("padding:6px;border:none;border-radius:5px;font-weight:600;color:%s;background:%s"
                                 % (("white", "#d32f2f") if armed else (C["FG"], C["BTN"]) if pinned else (C["ON_ACCENT"], C["ACCENT"])))

        self.arrange_cards()

    def live_screen(self, key):
        """Pin a display as the picture. A second click starts Facebook Live, without a pop-up."""
        confirm = bool(self.armed) and self.armed[0] == key and time.monotonic() <= self.armed[1]
        self.armed = None
        unpin = self.screen_box.currentText() == key and not confirm
        if unpin:
            self.screen_box.setCurrentText("(none)")
            message = "Unpinned. Showing the camera only."
        else:
            if self.screen_box.findText(key) < 0:      # plugged in or added after this window opened
                source = self.all_screens().get(key)
                if source is None:
                    return
                self.sources[key] = source["name"] if isinstance(source, dict) else source
                self.screen_box.addItem(key)
            self.screen_box.setCurrentText(key)
            self.layout_box.setCurrentText(cl.FULL)
            message = "Screen pinned."
        self.open_output()
        if confirm:
            self.start(True, ask=False)
        else:
            if not unpin and not self.proc:
                if self.key.text().strip():
                    self.armed = (key, time.monotonic() + 6)
                    message += " Click the red button to go live on Facebook."
                else:
                    message += " Paste your Facebook stream key to go live."
            self.status.setText(message)
        self.update_strip()

    def default_sizes(self):
        mixer, sources, controls, lyrics, screens = self.docks
        self.host.resizeDocks([screens], [470], Qt.Horizontal)
        self.host.resizeDocks([sources, controls, mixer], [300, 320, 700], Qt.Horizontal)
        self.host.resizeDocks([mixer], [360], Qt.Vertical)

    def _schedule_camera_retry(self):
        if not (self.live_studio and self.live_studio.on):      # the studio looks after its own cameras
            super()._schedule_camera_retry()

    def set_camera(self, index):
        if self.live_studio and self.live_studio.on:            # opening it here would take it from the studio
            self.camera_retry_timer.stop()
            self.live_studio.sync_cameras()
            return
        super().set_camera(index)
        mode = getattr(self, "cfg", {}).get("qt_mode")
        if self.camera and mode:
            for f in self.cameras[index].videoFormats():
                if mode_name(f) == mode:
                    self.camera.stop()
                    self.camera.setCameraFormat(f)
                    self.camera.start()
                    break

    def set_screen(self, index):
        super().set_screen(index)
        if index > 0:
            self.store.setValue("screen", self.screen_box.currentText())
        elif hasattr(self, "status"):
            self.store.setValue("screen", "(none)")

    def set_layout(self, name):
        if not self.overlay.full:
            self.small_box = self.overlay.box()
        self.overlay.full = name == cl.FULL
        self.handles.setVisible(not self.overlay.full)
        self.overlay.setAcceptedMouseButtons(Qt.NoButton if self.overlay.full else Qt.LeftButton)
        self.overlay.resize(self.small_box)
        self.store.setValue("layout", name)

    def open_output(self):
        if self.output:
            self.output.close()
            self.output = None
        screen = next((x for x in self.screens if x.name() == self.out.currentText()), None)
        if not (screen and self.proc and self.mode == "LIVE") or screen.name() == self.screen_box.currentText():
            return
        self.output = QLabel(alignment=Qt.AlignCenter)
        self.output.setStyleSheet("background:black")
        self.output.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.output.setGeometry(screen.geometry())
        QShortcut(QKeySequence(Qt.Key_Escape), self.output, activated=self.output.close)
        self.output.showFullScreen()

    def settings(self):
        if self.proc:
            self.status.setText("Press Stop before changing settings.")
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("Video and audio settings")
        form, boxes = QFormLayout(dialog), {}
        index = self.camera_box.currentIndex()
        modes = ["Auto"]
        if 0 <= index < len(self.cameras):
            modes += list(dict.fromkeys(mode_name(f) for f in self.cameras[index].videoFormats()))
        for title, key, values in (
                ("Recommended configuration", "profile", list(cl.FB_PROFILES)), ("Camera mode", "qt_mode", modes),
                ("Output resolution", "size", ["480p", "720p", "1080p"]),
                ("Output FPS", "stream_fps", ["24", "30", "50", "60"]),
                ("Video bitrate (kbps)", "vbitrate", ["1500", "2500", "3500", "4500", "5500", "8000", "9000"]),
                ("Encoder speed", "preset", ["ultrafast", "superfast", "veryfast", "faster"]),
                ("Recording format", "recording_format", ["MP4", "MKV", "MOV"]),
                ("Audio bitrate (kbps)", "abitrate", ["96", "128", "160", "192", "256"]),
                ("Sample rate (Hz)", "rate", ["44100", "48000"]), ("Channels", "channels", ["Stereo", "Mono"])):
            box = boxes[key] = QComboBox()
            box.addItems(values)
            box.setCurrentText(str(self.cfg.get(key, values[0])))
            form.addRow(title, box)
        def apply(values):
            for key, value in values.items():
                if key in boxes:
                    boxes[key].setCurrentText(str(value))
        boxes["profile"].currentTextChanged.connect(lambda name: apply(cl.FB_PROFILES[name]))
        recommend, save = QPushButton("Recommended Setting"), QPushButton("Save")
        def check():
            if not self.recommended:
                QTimer.singleShot(200, dialog, check)
                return
            result = self.recommended[0]
            recommend.setEnabled(True)
            if isinstance(result, Exception):
                recommend.setText(f"Test failed: {result}")
            else:
                apply(result[0])
                used = "NVIDIA graphics" if video_encoder() == "h264_nvenc" else "processor"
                recommend.setText(f"Applied ({used} encoding). Click Save to keep it.")
        def test():
            self.recommended.clear()
            recommend.setEnabled(False)
            recommend.setText("Checking your computer…")
            height = self.camera.cameraFormat().resolution().height() if self.camera else 0
            def work():
                try:
                    self.recommended.append(cl.recommend(height, video_encoder() == "h264_nvenc"))
                except Exception as e:
                    self.recommended.append(e)
            threading.Thread(target=work, daemon=True).start()
            check()
        recommend.clicked.connect(test)
        save.clicked.connect(dialog.accept)
        form.addRow(recommend, save)
        if dialog.exec():
            self.cfg.update({k: b.currentText() for k, b in boxes.items()})
            self.save()
            self.set_camera(index)

    def save(self):
        try:
            self.cfg.update(keep=self.keep.isChecked(), micboost=self.faders["mic"][2].currentData())
            for kind, key in (("mic", "mic"), ("spk", "speaker")):
                saved = self.cfg.get(key, "")       # a device that is only unplugged stays chosen
                if self.pickers[kind].count() > 1 and (not saved or self.pickers[kind].findText(saved) >= 0):
                    self.cfg[key] = self.pickers[kind].currentText()
            for kind, (fader, mute, _boost) in self.faders.items():
                self.cfg[kind + "db"], self.cfg[kind + "mute"] = str(fader.value()), "1" if mute.isChecked() else ""
            safe_store.write_text(self.data / "camera_settings.json", json.dumps(self.cfg))
        except OSError as e:
            self.status.setText(f"Could not save settings: {e}")

    def show_recordings(self):
        cl.FOLDER.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(cl.FOLDER)))

    def refresh(self):
        # Audio endpoints can be refreshed safely while streaming. Camera/display
        # reconfiguration remains stop-only to avoid interrupting the live output.
        if hasattr(self, "audio_device_watcher"):
            asio_capture.rescan_wanted = True
            self.audio_device_watcher._last = None
            self.audio_device_watcher.request_scan()
        if self.proc:
            self.status.setText("Checking audio devices; video devices will refresh after Stop.")
            return
        def fill(box, items):
            old = box.currentText()
            if box.count() == 1:            # no device was found before: go back to the saved one
                old = self.cfg["mic" if box is self.pickers.get("mic") else "speaker"] or old
            box.blockSignals(True)
            box.clear()
            box.addItems(items)
            box.setCurrentText(old)
            box.blockSignals(False)
        self.cameras = QMediaDevices.videoInputs()
        fill(self.camera_box, [c.description() for c in self.cameras])
        self.set_camera(self.camera_box.currentIndex())
        self.find_sources()
        fill(self.screen_box, ["(none)"] + list(self.sources))
        self.set_screen(self.screen_box.currentIndex())
        fill(self.out, ["(none)"] + [x.name() for x in self.screens])
        if hasattr(self, "audio_device_watcher"):
            self.audio_device_watcher.request_scan()

    def show_line(self, row):
        item = self.lines.item(row) if row >= 0 else None
        path = QPainterPath()
        if item:
            path.addText(0, 0, QFont("Segoe UI", 28, QFont.Bold), item.text())
            frame, box = self.frame.rect(), path.boundingRect()
            k = min(1.0, frame.width() * 0.92 / box.width())
            self.caption.setScale(k)
            self.caption.setPos(frame.width() / 2 - box.center().x() * k, frame.height() * 0.92)
        self.caption.setPath(path)

    def set_aspect(self, name):
        if self.proc:
            return
        super().set_aspect(name)
        if self.live_studio:
            self.live_studio.aspect_changed()
        if hasattr(self, "caption"):
            self.show_line(self.lines.currentRow())

    def grab_frame(self):
        """Render one output frame without invalidating the scene's handle visibility."""
        image = QImage(*self.size, QImage.Format_ARGB32)
        image.fill(Qt.black)
        self.handles.suppress_output = True
        painter = QPainter(image)
        try:
            painter.setRenderHint(QPainter.SmoothPixmapTransform)
            self.view.scene().render(painter, QRectF(image.rect()), self.frame.rect())
        finally:
            painter.end()
            self.handles.suppress_output = False
        # Copy once so the encoder thread owns immutable bytes while Qt prepares
        # the next frame. QImage's native ARGB32 byte order is BGRA on Windows.
        self.latest = bytes(image.constBits())
        if self.output and self.output.isVisible():
            self.output.setPixmap(QPixmap.fromImage(image).scaled(self.output.size(), Qt.KeepAspectRatio))

    def short_name(self, name, device, index):
        """"Microphone (Realtek(R) Audio)" becomes "Mic"; a second one becomes "Mic 2"."""
        plain = device.removeprefix(asio_capture.PREFIX)
        old = name[:18] if index is None else f"IN{index + 1} {plain}"[:18]
        base = plain.split(" (")[0].replace("Microphone", "Mic").strip()[:14] or old
        if index is not None:
            base = f"IN{index + 1} {base}"
        labels = self.cfg.get("labels", {})
        taken = {labels.get(i["name"], i.get("short")) for i in self.dynamic_audio_strips.values()}
        short, number = base, 2
        while short in taken:
            short, number = f"{base} {number}", number + 1
        if name not in labels and short != old:         # settings are saved under the shown name
            mixes = [scene.get("_mix", {}) for scene in self.cfg.get("scenes", {}).values()]
            for store in (self.cfg, *mixes):
                for part in ("groups", "sends", "colors", "rigs"):
                    if old in store.get(part, {}):
                        store[part].setdefault(short, store[part].pop(old))
            for part in ("mixer_order", "mixer_hidden"):
                if old in self.cfg.get(part, []):
                    self.cfg[part] = [short if n == old else n for n in self.cfg[part]]
        return short

    def add_universal_audio_input(self, device_name, restore=False, index=None):
        """Add one real Windows/WASAPI input endpoint as an independent stream channel."""
        device = str(device_name or "").strip()
        if not device:
            return
        # "name" identifies the strip in settings and scenes; "device" is what gets recorded.
        name = device if index is None else f"{device} · IN {index + 1}"
        short = self.short_name(name, device, index)
        if index is None and device in self.split_sources:
            if not restore:
                self.status.setText(f"{device} is already in the mixer.")
            return
        if any(item.get("name", "").casefold() == name.casefold() for item in self.dynamic_audio_strips.values()):
            if not restore:
                self.status.setText(f"{name} is already in the mixer.")
            return
        legacy_mic = self.mixer.channels.get("mic")
        if index is None and legacy_mic and legacy_mic.name.casefold() == name.casefold():
            # Avoid capturing the same endpoint twice through the legacy Mic/Aux strip
            # and the new independent channel strip.
            self.pickers["mic"].setCurrentText("(off)")
        key = "input:" + hashlib.sha1(device.casefold().encode("utf-8", "replace")).hexdigest()[:12]
        if index is not None:
            key += f":{index + 1}"
        if key in self.mixer.channels:
            return
        settings = self.cfg.setdefault("universal_audio_settings", {})
        if index is None:
            # A device that is not here gets a silent strip, so it can be reconnected or replaced.
            missing = restore and device not in self.available_audio_inputs
            channel = LoudChannel("" if missing else device, False, self.errors)
            channel.name = device
            saved = settings.get(name, {})
        else:                                   # fed by the shared capture, so no thread of its own
            channel = LoudChannel("", False, self.errors)
            channel.name, channel.label, channel.alive = device, name, True
            known = self.cfg.get("input_counts", {}).get(device)
            if known and index >= known:        # a new input: muted so nothing unexpected goes on air
                settings.setdefault(name, {})["muted"] = True
            saved = {"muted": settings.get(device, {}).get("muted", False), **settings.get(name, {})}
        processing = self.audio_processing_settings.get(key, {})
        for attr, default in (("gain", 1.0), ("pan", 0.0), ("muted", False), ("solo", False),
                              ("eq_bass_db", 0.0), ("eq_mid_db", 0.0), ("eq_treble_db", 0.0),
                              ("gate_threshold_db", -60.0), ("comp_threshold_db", 0.0), ("comp_ratio", 1.0), ("highpass", 0.0), ("delay_ms", 0.0), ("reverb", 0.0), ("effect", 0.0), *cl.SOUND_DEFAULTS.items()):
            try:
                value = processing.get(attr, saved.get(attr, default))
                setattr(channel, attr, type(default)(value))
            except (TypeError, ValueError):
                setattr(channel, attr, default)
        self.mixer.set_channel(key, channel)

        panel, column = self.make_strip(short, ("#2f8f83", "#7a5bb5", "#b06a2c", "#4f7f3a")[len(self.dynamic_audio_strips) % 4])
        panel.setFixedWidth(116)
        panel.setToolTip(name)
        device_label = QLabel(device if index is None else f"Input {index + 1}", alignment=Qt.AlignCenter)
        device_label.setWordWrap(True)
        device_label.setToolTip(name)
        column.addWidget(device_label)
        pair = QComboBox()
        pair.addItem("Stereo 1 + 2", (0, 1))
        pair.setToolTip("Select an available stereo pair when the device exposes multiple channels")
        pair.currentIndexChanged.connect(lambda _i, k=key, box=pair: setattr(self.mixer.channels[k], "pick", box.currentData()))
        column.addWidget(pair)
        pair.setVisible(index is None)
        readout = QLabel("0 dB", alignment=Qt.AlignCenter)
        meter = Meter(f"device/{name}")
        fader = QSlider(Qt.Vertical)
        fader.setRange(-60, 12)
        fader.setValue(int(round(20 * __import__("math").log10(max(1e-6, channel.gain)))) if channel.gain > 0 else -60)
        pan_label = QLabel("C", alignment=Qt.AlignCenter)
        pan = QSlider(Qt.Horizontal)
        pan.setRange(-100, 100)
        pan.setValue(int(channel.pan * 100))
        mute = QPushButton("M", objectName="mute")
        mute.setToolTip("Mute")
        mute.setCheckable(True)
        mute.setChecked(bool(channel.muted))
        solo = QPushButton("S", objectName="solo")
        solo.setToolTip("Solo")
        solo.setCheckable(True)
        solo.setChecked(bool(channel.solo))
        remove = QPushButton("Remove")
        def set_gain(db):
            self.mixer.channels[key].gain = 0.0 if db <= -60 else 10 ** (db / 20)
            readout.setText("off" if db <= -60 else f"{db:+d} dB")
            self.cfg.setdefault("universal_audio_settings", {}).setdefault(name, {})["gain"] = self.mixer.channels[key].gain
        def set_pan(value):
            self.mixer.channels[key].pan = value / 100.0
            pan_label.setText("L" + str(abs(value)) if value < 0 else "R" + str(value) if value > 0 else "C")
            self.cfg.setdefault("universal_audio_settings", {}).setdefault(name, {})["pan"] = self.mixer.channels[key].pan
        def set_mute(value):
            self.mixer.channels[key].muted = bool(value)
            self.cfg.setdefault("universal_audio_settings", {}).setdefault(name, {})["muted"] = bool(value)
        def set_solo(value):
            self.mixer.channels[key].solo = bool(value)
            self.cfg.setdefault("universal_audio_settings", {}).setdefault(name, {})["solo"] = bool(value)
        fader.valueChanged.connect(set_gain)
        pan.valueChanged.connect(set_pan)
        mute.toggled.connect(set_mute)
        solo.toggled.connect(set_solo)
        mid = QHBoxLayout()
        mid.addWidget(fader)
        mid.addWidget(meter)
        column.addWidget(readout)
        column.addLayout(mid, 1)
        column.addWidget(pan_label)
        column.addWidget(pan)
        keys = QHBoxLayout()
        keys.addWidget(mute)
        keys.addWidget(solo)
        column.addLayout(keys)
        fx = QPushButton("EQ / Dyn")
        fx.clicked.connect(lambda _=False, k=key: self.open_processing(k))
        column.addWidget(fx)
        self.add_extras(column, key)
        amp = QComboBox()
        amp.addItems(["Amp: off"] + list(cl.AMPS))
        amp.setMinimumContentsLength(4)
        amp.view().setMinimumWidth(170)
        amp.setToolTip("Guitar / bass amp style. Use only when this input carries that instrument alone.")
        def set_amp(text):
            self.mixer.channels[key].amp = text if text in cl.AMPS else ""
            amp.setToolTip(text)
            self.cfg.setdefault("universal_audio_settings", {}).setdefault(name, {})["amp"] = text
        amp.currentTextChanged.connect(set_amp)
        amp.setCurrentText(saved.get("amp", "Amp: off"))
        column.addWidget(amp)
        column.addWidget(self.preset_box(name))
        column.addWidget(self.new_preset_button(name))
        column.addWidget(self.rename_button(column.itemAt(0).widget(), name, short))
        use = QPushButton("Use device…")
        use.setObjectName("use")
        use.setToolTip("This input is disconnected. Pick the device it should use.")
        use.clicked.connect(lambda _=False, d=device: self.use_device(d))
        use.setVisible(False)
        column.addWidget(use)
        column.addWidget(remove)
        remove.clicked.connect(lambda _=False, k=key: self.remove_universal_audio_input(k))
        self.strips_layout.insertWidget(self.strips_layout.indexOf(self.trim_panel), panel)
        self.dynamic_audio_strips[key] = {"device": device, "index": index, "name": name, "channel": channel, "panel": panel, "meter": meter, "short": short,
                                          "pair": pair, "use": use, "amp": amp, "fader": fader, "pan": pan, "mute": mute, "solo": solo}
        wanted = self.cfg.setdefault("universal_audio_inputs", [])
        if device not in wanted:
            wanted.append(device)
        self.status.setText(f"Added audio input: {name}. Check its meter before going live.")

    def remove_universal_audio_input(self, key):
        item = self.dynamic_audio_strips.pop(key, None)
        if not item:
            return
        device = item["device"]
        self.drop_strip(key, item)
        source = self.split_sources.pop(device, None)
        if source:                              # the IN strips of one device are removed together
            source.close()
            for other, its in list(self.dynamic_audio_strips.items()):
                if its["device"] == device:
                    self.drop_strip(other, self.dynamic_audio_strips.pop(other))
        self.cfg["universal_audio_inputs"] = [n for n in self.cfg.get("universal_audio_inputs", []) if n != device]

    def drop_strip(self, key, item):
        self.mixer.remove_channel(key)
        self.extras.pop(key, None)
        self.strips_layout.removeWidget(item["panel"])
        item["panel"].hide()
        item["panel"].deleteLater()

    def split_inputs(self, key):
        """A device with more than two inputs gets one strip for each of them."""
        item = self.dynamic_audio_strips.pop(key)
        device, source = item["device"], item["channel"]
        count = source.count
        with self.mixer.channel_lock:           # taken out of the mix, but it keeps recording
            self.mixer.channels.pop(key, None)
        self.extras.pop(key, None)
        self.strips_layout.removeWidget(item["panel"])
        item["panel"].hide()
        item["panel"].deleteLater()
        self.split_sources[device] = source
        self.add_input_strips(device, source, range(count))
        self.status.setText(f"{device}: {count} inputs, one strip each.")

    def add_input_strips(self, device, source, indexes):
        for index in indexes:
            self.add_universal_audio_input(device, restore=True, index=index)
        source.feeds = [(its["index"], its["channel"]) for its in self.dynamic_audio_strips.values()
                        if its["device"] == device]
        self.remember_inputs(device, source.count)

    def remember_inputs(self, device, count):
        """The most inputs seen on a device. Anything above this is new."""
        counts = self.cfg.setdefault("input_counts", {})
        counts[device] = max(count, counts.get(device, 0))

    def add_new_inputs(self):
        """A mixer that came back with more inputs gets strips for the extra ones."""
        for device, source in list(self.split_sources.items()):
            have = {its["index"] for its in self.dynamic_audio_strips.values() if its["device"] == device}
            new = [index for index in range(source.count) if index not in have]
            if source.alive and new:
                self.add_input_strips(device, source, new)
                self.status.setText(f"{device}: {len(new)} new input(s) added. Press M in the Mixer to unmute.")

    def use_device(self, device):
        """Points a disconnected strip at the device the user picks. Name and settings stay."""
        asio = device.startswith(asio_capture.PREFIX)
        mic = self.pickers["mic"].currentText()
        choices = [n for n in self.available_audio_inputs
                   if n not in (device, mic) and n.startswith(asio_capture.PREFIX) == asio]
        if not choices:
            self.mixer_status.setText("No other input found. Plug the device in, then try again.")
            return
        used = self.cfg.get("universal_audio_inputs", [])
        labels = [n + ("   (replaces its current strip)" if n in used else "") for n in choices]
        text, ok = QInputDialog.getItem(self.mixer_window, "Use device",
                                        f"Device to use for {device}:", labels, 0, False)
        if ok:
            self.assign_device(device, choices[labels.index(text)])

    def assign_device(self, device, other):
        if other not in self.available_audio_inputs:            # unplugged while the list was open
            self.mixer_status.setText(f"{other} is no longer connected.")
            return
        for key, item in list(self.dynamic_audio_strips.items()):
            if item["device"] == other:
                self.remove_universal_audio_input(key)
                break
        self.cfg["universal_audio_inputs"] = [n for n in self.cfg.get("universal_audio_inputs", []) if n != other]
        # Swap the two, so the old device is listed under the other name if it comes back.
        sources = self.cfg.setdefault("device_sources", {})
        real_device, real_other = sources.get(device, device), sources.get(other, other)
        for name, real in ((device, real_other), (other, real_device)):
            if name == real:
                sources.pop(name, None)
            else:
                sources[name] = real
        cl.Channel.sources = sources
        self.cfg["known_inputs"] = [n for n in self.cfg.get("known_inputs", []) if n != other]
        self.available_audio_inputs = list(dict.fromkeys(
            device if n == other else n for n in self.available_audio_inputs))
        self.sound_retry = 0
        self.reconnect_sound()                                  # opens the picked device now
        try:
            safe_store.write_text(self.data / "camera_settings.json", json.dumps(self.cfg, indent=2))
            self.status.setText(f"{device} now uses the device you picked. Check its meter.")
        except OSError as exc:
            self.mixer_status.setText(f"Choice not saved: {exc}")

    def update_universal_audio_strips(self):
        for key, item in list(self.dynamic_audio_strips.items()):
            ch = self.mixer.channels.get(key)
            if not ch:
                continue
            if item["index"] is None and ch.count > 2:
                self.split_inputs(key)
                continue
            if item["index"] is None and ch.count:
                self.remember_inputs(item["device"], 2)
            source = self.split_sources.get(item["device"], ch)
            item["use"].setVisible(not source.alive and item["device"] not in self.available_audio_inputs)
            item["meter"].set_levels(ch.levels)
            ch.levels = [max(-60.0, value - 4.0) for value in ch.levels]
            if ch.count > 2:
                box = item["pair"]
                existing = [box.itemData(i) for i in range(box.count())]
                for left in range(0, ch.count - 1, 2):
                    pair = (left, left + 1)
                    if pair not in existing:
                        box.addItem(f"Stereo {left + 1} + {left + 2}", pair)
            elif ch.count == 1 and item["pair"].count() > 1:
                item["pair"].setCurrentIndex(0)
        self.add_new_inputs()

    def scene_controls(self):
        found = {}
        for kind, (fader, mute, _boost) in self.faders.items():
            solo = fader.parentWidget().findChild(QPushButton, "solo")
            found[kind] = {"fader": fader, "mute": mute, "solo": solo}
        for item in self.dynamic_audio_strips.values():
            found[item["name"]] = {k: item[k] for k in ("fader", "mute", "solo", "pan", "amp")}
        return found

    DSP = (*cl.SOUND_DEFAULTS, "eq_bass_db", "eq_mid_db", "eq_treble_db", "gate_threshold_db", "comp_threshold_db", "comp_ratio", "highpass", "delay_ms", "reverb", "effect")

    def add_extras(self, column, key):
        low = QPushButton("Low cut", objectName="lowcut")
        low.setCheckable(True)
        low.setChecked(bool(self.audio_processing_settings.get(key, {}).get("highpass")))
        low.setToolTip("Removes rumble, handling noise and hum below about 90 Hz")
        def set_low(on):
            self.audio_processing_settings.setdefault(key, {})["highpass"] = float(on)
            if key in self.mixer.channels:
                self.mixer.channels[key].highpass = float(on)
        low.toggled.connect(set_low)
        clip = QPushButton("CLIP", objectName="clip")
        clip.setToolTip("Turns red when this input is too loud. Click to clear.")
        clip.clicked.connect(lambda _=False: setattr(self.mixer.channels[key], "clipped", False)
                             if key in self.mixer.channels else None)
        column.addWidget(low)
        column.addWidget(clip)

        def store(attr, value):
            self.audio_processing_settings.setdefault(key, {})[attr] = float(value)
            if key in self.mixer.channels:
                setattr(self.mixer.channels[key], attr, float(value))
        saved = self.audio_processing_settings.get(key, {})
        delay = QSpinBox()
        delay.setRange(0, 500)
        delay.setSingleStep(10)
        delay.setPrefix("Delay ")
        delay.setSuffix(" ms")
        delay.setValue(int(saved.get("delay_ms", 0)))
        delay.valueChanged.connect(lambda ms: store("delay_ms", ms))
        reverb = QComboBox()
        for text, amount in (("Reverb: off", 0.0), ("Reverb: light", 0.15),
                             ("Reverb: medium", 0.3), ("Reverb: heavy", 0.5)):
            reverb.addItem(text, amount)
        reverb.setMinimumContentsLength(4)
        reverb.view().setMinimumWidth(150)
        reverb.setCurrentIndex(max(0, reverb.findData(saved.get("reverb", 0.0))))
        reverb.currentIndexChanged.connect(lambda _: store("reverb", reverb.currentData()))
        column.addWidget(delay)
        column.addWidget(reverb)
        effect = QComboBox()
        for index, text in enumerate(cl.VOICE_EFFECTS):
            effect.addItem(text, float(index))
        effect.setMinimumContentsLength(4)
        effect.view().setMinimumWidth(160)
        effect.setCurrentIndex(int(saved.get("effect", 0)))
        def choose_effect(i):
            store("effect", i)
            for attr in ("fx_level", "fx_p1", "fx_p2", "fx_low", "fx_high"):
                store(attr, cl.SOUND_DEFAULTS[attr])
        effect.currentIndexChanged.connect(choose_effect)
        column.addWidget(effect)
        knobs = QPushButton("Knobs…")
        knobs.setToolTip("Adjust the effect and reverb")

        def open_knobs(_=False):
            if getattr(self, "pedals", None):
                self.pedals.close()
            self.pedals = Pedals(self.mixer_window, self, key, store, effect)
            self.pedals.show()
        knobs.clicked.connect(open_knobs)
        column.addWidget(knobs)
        self.extras[key] = (low, clip, delay, reverb, effect)

    def update_extras(self):
        for key, (low, clip, delay, reverb, effect) in self.extras.items():
            channel = self.mixer.channels.get(key)
            if channel:
                low.setChecked(bool(channel.highpass))          # follows scenes and Default
                clip.setStyleSheet("background:#d32f2f;color:white" if channel.clipped else "")
                if not delay.hasFocus():
                    delay.setValue(int(channel.delay_ms))
                nearest = min(range(reverb.count()), key=lambda i: abs(reverb.itemData(i) - channel.reverb))
                for box, index in ((reverb, nearest), (effect, int(channel.effect))):
                    box.blockSignals(True)                  # display only, never overwrite a knob
                    box.setCurrentIndex(index)
                    box.blockSignals(False)
    def paint_mutes(self):
        """While Mute all is on, every M button turns red. Their own settings are left as they were."""
        on = bool(self.mixer.mute_all)
        trims = getattr(self, "trim_mutes", [])
        red = "QPushButton{background:#d32f2f;color:white}" if on else ""
        for button in self.mixer_window.findChildren(QPushButton):
            if (button.objectName() == "mute" or button in trims) and button.styleSheet() != red:
                button.setStyleSheet(red)
        for practice in (getattr(self, "test_band", None), getattr(self, "beta_dialog", None)):
            if practice:
                practice.silent = on        # they are not in the stream mix, so they are told too

    def rename_button(self, head, key, default):
        head.setText(self.cfg.get("labels", {}).get(key, default))
        button = QPushButton("Rename")
        button.clicked.connect(lambda _=False: self.rename_channel(head, key, default))
        return button

    def rename_channel(self, head, key, default):
        text, ok = QInputDialog.getText(self.mixer_window, "Rename channel",
                                        "Channel name (leave empty for the original):", text=head.text())
        if not ok:
            return
        labels = self.cfg.setdefault("labels", {})
        text = text.strip()[:18]
        if text:
            labels[key] = text
        else:
            labels.pop(key, None)
        head.setText(text or default)
        for preset, words in self.PRESET_WORDS:
            if any(word in text.lower() for word in words):
                self.apply_preset(key, preset)
                break
        try:
            safe_store.write_text(self.data / "camera_settings.json", json.dumps(self.cfg, indent=2))
        except OSError as exc:
            self.mixer_status.setText(f"Name not saved: {exc}")

    def confirm_default(self):
        answer = QMessageBox.question(self.mixer_window, "Default",
                                      "Reset all levels and processing? This is heard immediately if you are live.")
        if answer == QMessageBox.Yes:
            self.reset_mixer()

    def reset_mixer(self):
        for controls in self.scene_controls().values():
            controls["fader"].setValue(0)
            controls["solo"].setChecked(False)
            if "pan" in controls:
                controls["pan"].setValue(0)
                controls["amp"].setCurrentIndex(0)
        self.master_fader.setValue(0)
        boost = self.faders["mic"][2]
        boost.setCurrentIndex(max(0, boost.findData(12)))
        neutral = {a: -60.0 if a == "gate_threshold_db" else 1.0 if a == "comp_ratio" else 0.0 for a in self.DSP}
        neutral.update(cl.SOUND_DEFAULTS)
        for key, channel in self.mixer.channel_snapshot():
            self.audio_processing_settings[key] = dict(neutral)
            for attr, value in neutral.items():
                setattr(channel, attr, value)
        for box in self.mixer_window.findChildren(QCheckBox):
            if box.text() == "Auto Level":
                box.setChecked(False)
        self.mixer_status.setText("Default settings restored")

    # bass, mid, treble, gate, compressor threshold, ratio: gentle starting points
    PRESETS = {"Vocal / Speech": (-3, 2, 2, -50, -18, 3), "Electric guitar": (-3, 1, 1, -60, -14, 2),
               "Bass": (3, -2, -1, -60, -18, 4), "Keyboard": (-1, 0, 1, -60, -12, 2),
               "Drums": (2, -2, 2, -60, -12, 3)}
    PRESET_WORDS = (("Bass", ("bass",)), ("Electric guitar", ("guitar", "electric")),
                    ("Keyboard", ("key", "piano")), ("Drums", ("drum",)),
                    ("Vocal / Speech", ("vocal", "singer", "leader", "pastor", "preacher", "choir")))

    def preset_box(self, key):
        box = QComboBox(objectName="preset")
        box.addItems(["Preset…"] + list(self.all_presets()))
        box.setMinimumContentsLength(4)
        box.view().setMinimumWidth(150)
        box.activated.connect(lambda i: i and self.apply_preset(key, box.itemText(i)))
        box.view().viewport().installEventFilter(PresetRightClick(self, box))
        return box

    def apply_preset(self, name, preset):
        key = self.scene_keys().get(name, name)
        channel = self.mixer.channels.get(key)
        if not channel:
            return
        values = dict(zip(self.DSP, map(float, self.all_presets()[preset])))
        self.audio_processing_settings[key] = values
        for attr, value in values.items():
            setattr(channel, attr, value)
        self.mixer_status.setText(f"{preset} preset applied")

    def all_presets(self):
        return {**self.PRESETS, **self.cfg.get("presets", {})}

    def new_preset_button(self, key):
        button = QPushButton("＋ Preset")
        button.setToolTip("Save this strip's EQ / gate / compressor as a new preset")
        button.clicked.connect(lambda _=False: self.new_preset(key))
        return button

    def new_preset(self, key):
        channel = self.mixer.channels.get(self.scene_keys().get(key, key))
        if not channel:
            self.mixer_status.setText("Choose an input first.")
            return
        text, ok = QInputDialog.getText(self.mixer_window, "New preset", "Preset name:")
        name = text.strip()
        if not ok or not name:
            return
        if name in self.PRESETS or name == "Preset…":
            self.mixer_status.setText("That name is built in. Use another name.")
            return
        presets = self.cfg.setdefault("presets", {})
        if name in presets and QMessageBox.question(self.mixer_window, "New preset", f"Replace {name}?") != QMessageBox.Yes:
            return
        presets[name] = [getattr(channel, attr) for attr in self.DSP]
        for box in self.mixer_window.findChildren(QComboBox, "preset"):
            if box.findText(name) < 0:
                box.addItem(name)
        try:
            safe_store.write_text(self.data / "camera_settings.json", json.dumps(self.cfg, indent=2))
            self.mixer_status.setText(f"Preset saved: {name}")
        except OSError as exc:
            self.mixer_status.setText(f"Preset not saved: {exc}")

    def delete_preset(self, name):
        if QMessageBox.question(self.mixer_window, "Delete preset", f"Delete {name}?") != QMessageBox.Yes:
            return
        self.cfg.get("presets", {}).pop(name, None)
        for box in self.mixer_window.findChildren(QComboBox, "preset"):
            index = box.findText(name)
            if index >= 0:
                if box.currentIndex() == index:
                    box.setCurrentIndex(0)
                box.removeItem(index)
        try:
            safe_store.write_text(self.data / "camera_settings.json", json.dumps(self.cfg, indent=2))
            self.mixer_status.setText(f"Preset deleted: {name}")
        except OSError as exc:
            self.mixer_status.setText(f"Could not delete: {exc}")

    def new_scene(self):
        text, ok = QInputDialog.getText(self.mixer_window, "New scene", "Scene name (saves the current mix):")
        name = text.strip()
        if not ok or not name:
            return
        if self.scene_box.findText(name) < 0:
            self.scene_box.addItem(name)
        elif QMessageBox.question(self.mixer_window, "New scene", f"Replace {name}?") != QMessageBox.Yes:
            return
        self.scene_box.setCurrentText(name)
        self.save_scene(name)

    def delete_scene(self):
        name = self.scene_box.currentText()
        if not name or QMessageBox.question(self.mixer_window, "Delete", f"Delete {name}?") != QMessageBox.Yes:
            return
        self.cfg["scenes"].pop(name, None)
        self.scene_box.removeItem(self.scene_box.currentIndex())
        self.store_scenes()
        try:
            safe_store.write_text(self.data / "camera_settings.json", json.dumps(self.cfg, indent=2))
        except OSError as exc:
            self.mixer_status.setText(f"Could not delete: {exc}")

    def store_scenes(self, last=None):
        if last is not None:
            self.cfg["last_scene"] = last
        try:
            safe_store.write_text(self.data / "mixer_scenes.json", json.dumps(
                {"scenes": self.cfg.get("scenes", {}), "last": self.cfg.get("last_scene", "")}, indent=2))
        except OSError as exc:
            self.mixer_status.setText(f"Scenes not saved: {exc}")

    def scene_keys(self):
        keys = {kind: kind for kind in self.faders}
        keys.update({item["name"]: key for key, item in self.dynamic_audio_strips.items()})
        return keys

    def save_scene(self, slot):
        scene = {name: {k: w.value() if isinstance(w, QSlider) else w.currentText() if isinstance(w, QComboBox) else w.isChecked()
                        for k, w in c.items()}
                 for name, c in self.scene_controls().items()}
        for name, key in self.scene_keys().items():
            channel = self.mixer.channels.get(key)
            if channel and name in scene:
                scene[name]["dsp"] = {a: getattr(channel, a) for a in self.DSP}
        scene["_master"] = self.master_fader.value()
        scene["_boost"] = self.faders["mic"][2].currentData()
        beta = getattr(self, "beta_dialog", None)
        if beta and beta.switch.isChecked():
            scene["_beta"] = beta.snapshot()
        elif "_beta" in self.cfg.get("scenes", {}).get(str(slot), {}):
            scene["_beta"] = self.cfg["scenes"][str(slot)]["_beta"]   # keep while Beta test is off
        self.cfg.setdefault("scenes", {})[str(slot)] = scene
        self.store_scenes(str(slot))
        try:
            safe_store.write_text(self.data / "camera_settings.json", json.dumps(self.cfg, indent=2))
            self.mixer_status.setText(f"Saved: {slot}")
        except OSError as exc:
            self.mixer_status.setText(f"{slot} not saved: {exc}")

    def recall_scene(self, slot):
        scene = self.cfg.get("scenes", {}).get(str(slot))
        if scene:
            self.store_scenes(str(slot))
        if not scene:
            self.mixer_status.setText("Choose a scene, or press New scene.")
            return
        for name, controls in self.scene_controls().items():
            for k, value in scene.get(name, {}).items():
                if k == "dsp":
                    continue
                widget = controls[k]
                if isinstance(widget, QComboBox):
                    widget.setCurrentText(value)
                else:
                    widget.setValue(value) if isinstance(widget, QSlider) else widget.setChecked(value)
        if "_master" in scene:
            self.master_fader.setValue(scene["_master"])
            boost = self.faders["mic"][2]
            boost.setCurrentIndex(max(0, boost.findData(scene["_boost"])))
        for name, key in self.scene_keys().items():
            dsp = scene.get(name, {}).get("dsp")
            channel = self.mixer.channels.get(key)
            if dsp and channel:
                self.audio_processing_settings[key] = dict(dsp)
                for attr, value in dsp.items():
                    setattr(channel, attr, value)
        beta = getattr(self, "beta_dialog", None)
        if beta and beta.switch.isChecked() and scene.get("_beta"):
            beta.restore(scene["_beta"])
        self.mixer_status.setText(f"Recalled: {slot}")

    def make_strip(self, title, color):
        panel = QFrame(objectName="strip")
        panel.setMinimumWidth(62)
        panel.setMaximumWidth(84)
        panel.setStyleSheet(themed(STRIP_STYLE))
        column = QVBoxLayout(panel)
        column.setContentsMargins(3, 0, 3, 3)
        head = QLabel(title, alignment=Qt.AlignCenter)
        head.setStyleSheet(f"background:{color}; color:{C['ON_ACCENT'] if color == C['ACCENT'] else 'white'}; font-weight:bold; padding:3px")
        column.addWidget(head)
        return panel, column

    def build_trims(self, device, count):
        """One channel strip (fader, meter, mute) for each input of the mixer."""
        while self.trim_layout.count():
            self.trim_layout.takeAt(0).widget().deleteLater()
        saved = [int(v) for v in self.cfg.get("trims", "").split(",") if v]
        muted = self.cfg.get("trimmutes", "").split(",")
        self.trims, self.trim_mutes, self.trim_meters = [], [], []
        names = self.cfg.setdefault("inputnames", {}).setdefault(device, {})
        def store(_=None):
            self.cfg["trims"] = ",".join(str(f.value()) for f in self.trims)
            self.cfg["trimmutes"] = ",".join("1" if m.isChecked() else "" for m in self.trim_mutes)
        for i in range(count):
            panel, column = self.make_strip(f"IN {i + 1}", C["ACCENT"])
            name = QLineEdit(names.get(str(i), ""))
            name.setPlaceholderText("Name")
            name.setMaxLength(14)
            name.setAlignment(Qt.AlignCenter)
            name.setToolTip("Type a name, for example Mic 1 or Guitar")
            name.textChanged.connect(lambda text, i=i: names.__setitem__(str(i), text))
            column.addWidget(name)
            readout, fader, meter = QLabel(alignment=Qt.AlignCenter), QSlider(Qt.Vertical), Meter(f"input/{device}/{i}")
            fader.setRange(-60, 12)
            fader.setValue(saved[i] if i < len(saved) else 0)
            mute = QPushButton("MUTE")
            mute.setCheckable(True)
            mute.setChecked(i < len(muted) and muted[i] == "1")
            def show(db, readout=readout):
                readout.setText("off" if db <= -60 else f"{db:+d} dB")
            show(fader.value())
            fader.valueChanged.connect(show)
            fader.valueChanged.connect(store)
            mute.toggled.connect(store)
            middle = QHBoxLayout()
            middle.addWidget(fader)
            middle.addWidget(meter)
            column.addWidget(readout)
            column.addLayout(middle, 1)
            column.addWidget(mute)
            self.trim_layout.addWidget(panel)
            self.trims.append(fader)
            self.trim_mutes.append(mute)
            self.trim_meters.append(meter)

    def start(self, live, retry=False, ask=True):
        if self.proc:
            return
        if not retry:
            self.retry_at, self.tries = 0.0, 0
        key = self.key.text().strip()
        if live and not key:
            self.status.setText("Paste the stream key from Facebook Live Producer.")
            return
        if live and ask and not retry and QMessageBox.question(self, "Go live", "Start sending to Facebook?") != QMessageBox.Yes:
            return
        self.cfg.update(keep=self.keep.isChecked(), aspect=self.store.value("aspect", "16:9"))
        self.size = cl.output_size(self.cfg["size"], self.cfg["aspect"])
        record = None
        server = None
        try:
            if not live or self.cfg["keep"]:
                cl.FOLDER.mkdir(parents=True, exist_ok=True)
                record = cl.FOLDER / (time.strftime("%Y-%m-%d_%H-%M-%S") + cl.recording_format(self.cfg)[2])
            server = socket.create_server(("127.0.0.1", 0))
            server.settimeout(20)
            port = server.getsockname()[1]
            threading.Thread(target=self.mixer.accept, args=(server,), daemon=True).start()
            url = self.server.text().strip().rstrip("/") + "/" + key if live else None
            self.errors.clear()
            self.grab_frame()
            self.proc = subprocess.Popen(encoder(self.cfg, self.size, port, record, url), stdin=subprocess.PIPE,
                                         stderr=subprocess.PIPE, creationflags=cl.NO_WINDOW | cl.BUSY_PRIORITY)
        except Exception as e:
            if server is not None:
                try:
                    server.close()
                except OSError:
                    pass
            self.status.setText(f"Could not start: {e}")
            return
        threading.Thread(target=self.send, args=(self.proc,), daemon=True).start()
        threading.Thread(target=self.read_errors, args=(self.proc, key), daemon=True).start()
        self.since, self.mode = time.monotonic(), "LIVE" if live else "REC"
        self.note = f"Saved to {record}" if record else "Live ended."
        self.paint(self.buttons[2], "Stop")
        if record:
            self.paint(self.buttons[1], "Starting…", True)
        self.ready, self.finishing = False, False
        self.frames.start(1000 // int(self.cfg["stream_fps"]))
        self.open_output()

    def send(self, proc):
        due = time.monotonic()
        try:
            while self.proc is proc:
                proc.stdin.write(self.latest)        # steady 30 FPS keeps sound and picture together
                due += 1 / int(self.cfg["stream_fps"])
                time.sleep(max(0, due - time.monotonic()))
            proc.stdin.close()
        except (OSError, ValueError):
            pass

    def read_errors(self, proc, key):
        for line in proc.stderr:
            text = line.decode("utf-8", "replace").strip()
            self.errors.append(text.replace(key, "<key>") if key else text)

    def finish(self):
        """The Stop button: keep going for a moment so the last words are not cut off."""
        if not (self.proc and self.ready):
            return self.stop()
        if self.finishing:
            return
        self.finishing = True
        self.paint(self.buttons[2], "Finishing…", True)
        wait = 1000 + int(self.mixer.delay * 1024 / 48)          # plus the Audio delay setting
        QTimer.singleShot(wait, lambda proc=self.proc: self.proc is proc and self.stop())

    def stop(self):
        self.retry_at = 0.0                        # Stop also cancels a waiting reconnect
        proc, self.proc = self.proc, None
        if not proc:
            return
        self.frames.stop()
        if self.output:
            self.output.close()
            self.output = None
        sink, self.mixer.sink = self.mixer.sink, None
        if sink:
            sink.close()
        def finish():                               # lets FFmpeg finish the file
            try:
                proc.wait(timeout=20)
            except subprocess.TimeoutExpired:
                proc.kill()
                try:
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    pass
        threading.Thread(target=finish, daemon=True).start()
        self.paint(self.buttons[1], "Record")
        self.paint(self.buttons[2], "Saving…" if self.note.startswith("Saved") else "Stopping…", True)
        def done():                                 # red until the file is finished, at least 1.5 s
            if self.proc:                           # a new recording has started
                return
            if proc.poll() is None:
                QTimer.singleShot(200, self, done)
            else:
                self.paint(self.buttons[2], "Stop")
        QTimer.singleShot(1500, self, done)
        self.status.setText(self.note)

    def paint(self, button, text, red=False):
        button.setText(text)
        button.setStyleSheet("background:#d32f2f; color:white; padding:4px" if red else "")

    def same_devices(self, microphones):
        """A device in use that came back under a new port number keeps its old name, strips and settings."""
        wanted = [*self.cfg.get("universal_audio_inputs", []), self.cfg.get("mic", "")]
        sources = self.cfg.get("device_sources", {})
        picked = {real: name for name, real in sources.items()}
        found = [picked.get(m, m) for m in microphones]     # devices chosen with "Use device…"
        microphones_shown = set(found)
        for name in wanted:
            if name and name not in found:
                same = [m for m in found if m not in wanted and cl.port_free(m) == cl.port_free(sources.get(name, name))]
                twins = [n for n in wanted if n and n not in microphones_shown
                         and cl.port_free(sources.get(n, n)) == cl.port_free(sources.get(name, name))]
                if len(same) == 1 and len(set(twins)) == 1:     # two of the same model: never guess
                    found[found.index(same[0])] = name
        return found

    def drop_silent_devices(self):
        """A driver can hang without an error: gone from Windows and no sound means disconnected."""
        here = getattr(self, "available_audio_inputs", [])
        if not here:
            return
        channels = [c for key, c in self.mixer.channel_snapshot() if key != "spk"]
        for channel in [*channels, *self.split_sources.values()]:
            if (channel.alive and channel.heard_at and channel.name not in here
                    and time.monotonic() - channel.heard_at > 3):
                channel.close()

    def reconnect_sound(self):
        """A device that stopped (unplugged, driver change) is opened again every 3 seconds."""
        self.drop_silent_devices()
        if time.monotonic() < getattr(self, "sound_retry", 0):
            return
        self.sound_retry = time.monotonic() + 3
        for kind, box in self.pickers.items():
            channel = self.mixer.channels.get(kind)
            if channel and channel.name and not channel.alive:
                box.currentIndexChanged.emit(box.currentIndex())    # makes a new channel
        for device, source in list(self.split_sources.items()):
            if source.alive:
                continue
            children = [child for _i, child in source.feeds]
            for child in children:
                child.alive = False
            if device in getattr(self, "available_audio_inputs", []):
                replacement = LoudChannel(device, False, self.errors)
                replacement.feeds = source.feeds
                self.split_sources[device] = replacement
        for key, item in list(self.dynamic_audio_strips.items()):
            channel = self.mixer.channels.get(key)
            if item["index"] is None and channel and not channel.alive and item["name"] in getattr(self, "available_audio_inputs", []):
                old = channel
                replacement = LoudChannel(item["name"], False, self.errors)
                for attr in ("amp", "gain", "pan", "muted", "solo", "eq_bass_db", "eq_mid_db", "eq_treble_db",
                             "gate_threshold_db", "comp_threshold_db", "comp_ratio", "highpass", "delay_ms", "reverb", "effect", *cl.SOUND_DEFAULTS):
                    setattr(replacement, attr, getattr(old, attr, getattr(replacement, attr)))
                replacement.pick = old.pick
                replacement.rig, replacement.send = old.rig, getattr(old, "send", 0.0)
                self.mixer.set_channel(key, replacement)
                item["channel"] = replacement

    def warn_disconnected(self):
        here = getattr(self, "available_audio_inputs", [])
        wanted = list(self.cfg.get("universal_audio_inputs", [])) + [self.cfg.get("mic", "")]
        lost = {n for n in wanted if n and not n.startswith("(") and n not in here}
        lost |= {c.name for _k, c in self.mixer.channel_snapshot() if c.name and not c.alive}
        now = time.monotonic()
        if not hasattr(self, "watch_start"):
            self.watch_start = now
        if self.mixer.limit < 0.8:                  # limiter is cutting about 2 dB or more
            self.loud_until = now + 3
        if lost:
            state, text = "lost", "⚠ DISCONNECTED: " + ", ".join(sorted(lost))
        elif now - max(self.mixer.heard, self.watch_start) > 10:
            state, text = "silent", "⚠ NO SOUND for 10 seconds. Check the mixer, cable and MASTER fader."
        elif now < getattr(self, "loud_until", 0):
            state, text = "loud", "⚠ TOO LOUD. Lower the input or MASTER level."
        else:
            state, text = "ok", "Audio OK"
        if (state, text) == getattr(self, "sound_state", ("ok", "Audio OK")):
            return
        self.sound_state = (state, text)
        for label in (self.mixer_status, self.status):
            label.setText(text)
        color = {"lost": "#c62828", "silent": "#c62828", "loud": "#b26a00", "ok": "#1f7a45"}[state]
        self.mixer_status.setStyleSheet(f"background:{color};color:white;font-weight:700;padding:5px")
        self.open_mixer_button.setText("🎚  Mixer" if state == "ok" else "⚠  Mixer")

    def sound_problem(self):
        mic = self.mixer.channels.get("mic")
        fader, mute, _boost = self.faders["mic"]
        if not mic or not mic.name:
            return "Mic/Aux is OFF. Choose your microphone."
        if not mic.alive:
            return "The microphone stopped. Reconnecting, check its cable."
        if self.mixer.volume == 0:
            return "The MASTER fader is all the way down."
        if self.cfg.get("pcvol", "1") == "1" and (mute.isChecked() or fader.value() <= -60):
            return "Mic/Aux is muted or turned all the way down."
        return "Check the mic, mixer volume and cable."

    def tick(self):
        for kind, meter in self.meters:
            channel = self.mixer.channels.get(kind)
            if channel:
                meter.set_levels(channel.levels)
                channel.levels = [max(-60, v - 4) for v in channel.levels]
        self.master.set_levels(self.mixer.levels)
        self.update_universal_audio_strips()
        self.update_extras()
        self.reconnect_sound()
        self.warn_disconnected()
        mic = self.mixer.channels.get("mic")
        if mic and mic.count:
            if (mic.name, mic.count) != self.input_count:
                self.input_count = (mic.name, mic.count)
                self.input_box.clear()
                for i in range(0, mic.count - 1, 2):
                    self.input_box.addItem(f"Inputs {i + 1} + {i + 2}", f"{i},{i + 1}")
                for i in range(mic.count):
                    self.input_box.addItem(f"Input {i + 1} only", f"{i},{i}")
                if mic.count > 2:
                    self.input_box.addItem("All inputs mixed", "all")
                self.build_trims(mic.name, mic.count)
                wanted = self.cfg.get("micpick") or ("all" if mic.count > 2 else "0,1")
                self.input_box.setCurrentIndex(max(0, self.input_box.findData(wanted)))
            chosen = self.input_box.currentData()
            mic.pick = None if chosen == "all" else tuple(int(n) for n in chosen.split(","))
            mic.trim = [0.0 if m.isChecked() or f.value() <= -60 else 10 ** (f.value() / 20)
                        for f, m in zip(self.trims, self.trim_mutes)] \
                if self.cfg.get("pcvol", "1") == "1" else None
        levels = mic.input_levels if mic else []
        for i, meter in enumerate(self.trim_meters):
            meter.set_levels([levels[i] if i < len(levels) else -60.0] * 2)
        if mic:
            mic.input_levels = [max(-60.0, v - 4) for v in levels]      # fall back when sound stops
        self.limit_light.setStyleSheet("background:#d32f2f; color:white" if self.mixer.limit < 0.99
                                       else "color:#666")
        if self.retry_at and time.monotonic() >= self.retry_at:
            self.retry_at = 0.0
            self.start(True, retry=True)
        quiet = bool(self.proc) and time.monotonic() - max(self.since, self.mixer.heard) > 10
        self.status.setStyleSheet("background:#d32f2f; color:white; padding:4px" if quiet else "")
        if self.proc:
            if self.proc.poll() is not None:
                # Retry a live that had been running; a bad key fails at once and is not retried.
                ran = time.monotonic() - self.since
                if ran > 60:
                    self.tries = 0
                again = self.mode == "LIVE" and (ran > 30 or self.tries > 0) and self.tries < 5
                self.stop()
                self.status.setText("Stopped: " + " ".join(self.errors[-3:]))
                if again:
                    self.tries += 1
                    self.retry_at = time.monotonic() + 5 * self.tries
                    self.status.setText(f"Connection lost. Reconnecting, try {self.tries} of 5. Press Stop to cancel.")
            elif not self.ready and self.mixer.sink is None:
                self.status.setText("Starting… wait for Recording before you talk.")
            else:
                if not self.ready:                          # FFmpeg now receives the sound
                    self.ready, self.since = True, time.monotonic()
                if self.note.startswith("Saved"):
                    self.paint(self.buttons[1], f"● Recording {cl.clock(time.monotonic() - self.since)}", True)
                self.status.setText(f"{self.mode} {cl.clock(time.monotonic() - self.since)}"
                                    + ("\nMic/Aux is OFF. Choose your microphone in the mixer."
                                       if self.pickers["mic"].currentText() == "(off)" else "")
                                    + ("\nNO AUDIO for 10 seconds. " + self.sound_problem() if quiet else ""))

    def closeEvent(self, e):
        if self.proc and QMessageBox.question(self, "Camera & Live", "Stop recording / live?") != QMessageBox.Yes:
            e.ignore()
            return
        self.monitor.close()
        if hasattr(self, "audio_device_timer"):
            self.audio_device_timer.stop()
        self.stop()
        self.save()
        if self.live_studio:
            self.live_studio.save()
            self.live_studio.shutdown()
        self.store.setValue("docks_v2", self.host.saveState())
        if hasattr(self, "mixer_window"):
            self.store.setValue("mixer_geometry", self.mixer_window.saveGeometry())
        if self.overlay.full:                       # keep the small position for next time
            self.overlay.full = False
            self.overlay.resize(self.small_box)
        self.mixer.alive = False
        if self.mixer.phones:
            self.mixer.phones.alive = False
        for _key, channel in self.mixer.channel_snapshot():
            channel.close()
        for source in self.split_sources.values():
            source.close()
        super().closeEvent(e)
        if e.isAccepted() and getattr(self, "test_band", None):
            self.test_band.stop()           # it now keeps playing with its own window closed


_VIDEO_ENCODER = None


def video_encoder():
    """Prefer NVIDIA NVENC when this FFmpeg build and its driver can actually use it."""
    global _VIDEO_ENCODER
    if _VIDEO_ENCODER is not None:
        return _VIDEO_ENCODER
    exe = cl.ffmpeg_exe()
    try:
        probe = subprocess.run(
            [exe, "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i",
             "color=c=black:s=256x256:r=30", "-frames:v", "1", "-an",
             "-c:v", "h264_nvenc", "-f", "null", "-"],
            capture_output=True, timeout=10, creationflags=cl.NO_WINDOW)
        _VIDEO_ENCODER = "h264_nvenc" if probe.returncode == 0 else "libx264"
    except Exception:
        _VIDEO_ENCODER = "libx264"
    return _VIDEO_ENCODER


def encoder(cfg, size, port, record, url):
    """FFmpeg command: pictures arrive on stdin, mixed sound on a local socket."""
    rate = int(cfg["vbitrate"])
    codec = video_encoder()
    cmd = [cl.ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-y",
           "-thread_queue_size", "64", "-probesize", "32", "-analyzeduration", "0", "-f", "rawvideo",
           "-pix_fmt", "bgra", "-video_size", f"{size[0]}x{size[1]}", "-framerate", "30", "-i", "pipe:0",
           "-thread_queue_size", "1024", "-f", "s16le", "-ar", "48000", "-ac", "2", "-i", f"tcp://127.0.0.1:{port}",
           "-map", "0:v", "-map", "1:a", "-c:v", codec]
    if codec == "h264_nvenc":
        # Low-latency CBR NVENC: keep lookahead/AQ off to minimize frame delay.
        cmd += ["-preset", "p4", "-tune", "ll", "-rc", "cbr", "-rc-lookahead", "0",
                "-bf", "0", "-spatial-aq", "0", "-temporal-aq", "0"]
    else:
        cmd += ["-preset", cfg.get("preset", "ultrafast"), "-tune", "zerolatency"]
    cmd += ["-pix_fmt", "yuv420p", "-b:v", f"{rate}k", "-maxrate", f"{rate}k", "-bufsize", f"{rate}k",
            "-g", "60", "-c:a", "aac", "-b:a", f"{cfg['abitrate']}k", "-flags", "+global_header", "-shortest"]
    fps = cfg["stream_fps"]
    cmd[cmd.index("-framerate") + 1] = fps
    cmd[cmd.index("-g") + 1] = str(int(fps) * 2)
    cmd += ["-ar", cfg["rate"], "-ac", "1" if cfg["channels"] == "Mono" else "2"]
    muxer = cl.recording_format(cfg)[1]
    if record and url:
        safe = lambda text: "".join("\\" + ch if ch in "[]|'" else ch for ch in text)
        return cmd + ["-f", "tee", f"[f={muxer}]{safe(Path(record).as_posix())}|[f=flv]{safe(url)}"]
    return cmd + (["-f", muxer, str(record)] if record else ["-f", "flv", url])


def mode_name(f):
    size = f.resolution()
    return f"{size.width()}x{size.height()} @ {f.maxFrameRate():.0f} fps, {f.pixelFormat().name.split('_')[-1]}"


def dark(app):
    """Colours of the active theme, for dialogs, menus and lists."""
    app.setStyle("Fusion")
    colors = QPalette(QColor(C["BTN"]), QColor(C["BG"]))     # buttons, window
    for role, key in ((QPalette.Base, "INPUT"), (QPalette.AlternateBase, "CARD"), (QPalette.WindowText, "FG"),
                      (QPalette.Text, "FG"), (QPalette.ButtonText, "FG"), (QPalette.PlaceholderText, "MUTED"),
                      (QPalette.Highlight, "ACCENT"), (QPalette.HighlightedText, "ON_ACCENT")):
        colors.setColor(role, QColor(C[key]))
    app.setPalette(colors)


def main(data_dir=None, grab=None, colors=None):
    C.update(colors or {})
    app = QApplication(sys.argv[:1])
    dark(app)
    import window_buttons
    window_buttons.install(app)
    window = Studio(Path(data_dir or Path(__file__).parent), grab)
    window.showMaximized()
    sys.exit(app.exec())


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else None)
