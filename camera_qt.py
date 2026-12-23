"""Camera & Live window (Qt): GPU preview, screen overlay, lyrics, audio, recording and Facebook Live."""
import json, socket, subprocess, sys, threading, time
from pathlib import Path
import camera_live as cl
from PySide6.QtCore import Qt, QRectF, QPointF, QSizeF, QSettings, QTimer, QUrl
from PySide6.QtGui import (QColor, QPen, QBrush, QPainter, QImage, QFont, QPainterPath, QShortcut,
                           QKeySequence, QPixmap, QDesktopServices, QPalette)
from PySide6.QtMultimedia import QCamera, QMediaCaptureSession, QMediaDevices, QScreenCapture, QWindowCapture, QVideoFrame
from PySide6.QtMultimediaWidgets import QGraphicsVideoItem
from PySide6.QtOpenGLWidgets import QOpenGLWidget
from PySide6.QtWidgets import (QApplication, QComboBox, QGraphicsRectItem, QGraphicsScene, QGraphicsView,
                               QHBoxLayout, QLabel, QVBoxLayout, QWidget, QCheckBox, QGraphicsPathItem,
                               QLineEdit, QListWidget, QMessageBox, QProgressBar, QPushButton, QSlider, QDialog, QFormLayout, QFrame, QMainWindow,
                               QDockWidget, QScrollArea, QMenu)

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
        self.view.setBackgroundBrush(QColor("#111318"))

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
        if self.camera:
            self.camera.stop()
        if not 0 <= index < len(self.cameras):
            return
        device = self.cameras[index]
        self.camera = QCamera(device)
        # smooth first: 30 FPS or better, then the largest size up to 720p
        good = [f for f in device.videoFormats()
                if f.maxFrameRate() >= 29 and f.resolution().height() <= 720]
        if good:
            self.camera.setCameraFormat(max(good, key=lambda f: (f.resolution().height(),
                                                                 f.resolution().width())))
        self.session.setCamera(self.camera)
        self.camera.start()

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
        self.store.setValue("box", self.overlay.box())
        if self.camera:
            self.camera.stop()
        self.capture.stop()
        e.accept()


class Meter(QWidget):
    """OBS-style left and right level bars with a dB scale."""
    def __init__(self):
        super().__init__()
        self.levels = [-60.0, -60.0]
        self.setMinimumSize(44, 125)
        self.setFixedWidth(44)

    def set_levels(self, levels):
        self.levels = list(levels)
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        top, height = 6, self.height() - 12
        y = lambda db: top + height * -max(-60, min(0, db)) / 60
        for x, level in zip((2, 11), self.levels):
            for low, high, dim, lit in ((-60, -20, "#1d5c25", "#3fd14f"), (-20, -9, "#6b5214", "#f2c230"),
                                        (-9, 0, "#6e1620", "#ff4052")):
                p.fillRect(QRectF(x, y(high), 7, y(low) - y(high)), QColor(dim))
                if level > low:
                    top_db = min(level, high)
                    p.fillRect(QRectF(x, y(top_db), 7, y(low) - y(top_db)), QColor(lit))
        p.setFont(QFont("Segoe UI", 7))
        p.setPen(self.palette().windowText().color())
        for db in range(0, -61, -6):
            p.drawText(QPointF(23, y(db) + 3), str(db))


class LoudChannel(cl.Channel):
    """A sound source whose boosted peaks are turned down instead of crackling."""
    def take(self, numpy, data):
        super().take(numpy, data)
        if self.chunks:
            peak = float(numpy.abs(self.chunks[-1]).max(initial=0))
            if peak > 0.97:
                self.chunks[-1] = self.chunks[-1] * (0.97 / peak)
                self.levels = [min(v, -0.3) for v in self.levels]


STRIP_STYLE = """
QFrame#strip { border: 1px solid #3a3f4d; }
QLabel#global { background: #1c357a; color: white; }
QSlider::groove:vertical { width: 5px; background: #15161a; border-radius: 2px; }
QSlider::add-page:vertical { background: #476bd7; border-radius: 2px; }
QSlider::handle:vertical { background: white; height: 22px; margin: 0 -5px; border-radius: 5px; }
"""


class Studio(Window):
    """Adds sound, lyrics, recording and live to the preview."""
    proc = None
    def __init__(self, data, grab=None):
        self.data, self.grab = data, grab
        super().__init__()
        self.setWindowTitle("Camera & Live")
        self.proc, self.latest, self.errors = None, b"", []
        try:                                        # same settings as the old window
            saved = json.loads((data / "camera_settings.json").read_text(encoding="utf-8"))
        except Exception:
            saved = {}
        self.cfg = dict(cl.DEFAULTS, **saved)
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
            mics = cl.list_devices()[1]
        except Exception:
            mics = []
        try:
            outs = cl.speakers()
        except Exception:
            outs = []
        self.mixer = cl.Mixer()
        self.meters = []
        left, strips = QVBoxLayout(), QHBoxLayout()
        row.removeWidget(self.view)
        row.insertLayout(0, left, 1)
        left.addWidget(self.view, 1)
        left.addLayout(strips)
        self.pickers, self.faders = {}, {}
        strips.setSpacing(2)
        self.strips_layout = strips
        for kind, title, names in (("spk", "Desktop Audio", outs), ("mic", "Mic/Aux", mics)):
            panel = QFrame(objectName="strip")
            panel.setFixedWidth(104)
            panel.setStyleSheet(STRIP_STYLE)
            column, middle = QVBoxLayout(panel), QHBoxLayout()
            column.setContentsMargins(3, 0, 3, 3)
            column.setSpacing(2)
            column.addWidget(QLabel("Global", objectName="global", alignment=Qt.AlignCenter))
            column.addWidget(QLabel(title, alignment=Qt.AlignCenter))
            box = self.pickers[kind] = QComboBox()
            box.addItems(["(off)"] + names)
            box.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
            box.setMinimumContentsLength(4)
            box.view().setMinimumWidth(280)
            box.currentTextChanged.connect(box.setToolTip)
            readout, meter, fader = QLabel(alignment=Qt.AlignCenter), Meter(), QSlider(Qt.Vertical)
            fader.setRange(-60, 6)
            fader.setValue(int(float(self.cfg[kind + "db"])))
            mute = QPushButton()
            mute.setCheckable(True)
            mute.setChecked(bool(self.cfg[kind + "mute"]))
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
            column.addWidget(mute)
            strips.addWidget(panel)
            self.meters.append((kind, meter))
            self.faders[kind] = (fader, mute, boost)
            def change(_=None, kind=kind, box=box, fader=fader, mute=mute, boost=boost, readout=readout):
                old = self.mixer.channels.get(kind)
                name = box.currentText()
                name = "" if name == "(off)" else name
                if not old or old.name != name:
                    if old:
                        old.close()
                    old = self.mixer.channels[kind] = LoudChannel(name, kind == "spk", self.errors)
                db = fader.value() + (boost.currentData() or 0)
                old.gain = 0.0 if mute.isChecked() or fader.value() <= -60 else 10 ** (db / 20)
                readout.setText("-inf dB" if fader.value() <= -60 else f"{fader.value():+d} dB")
                mute.setText("🔇" if mute.isChecked() else "🔊")
                mute.setToolTip("Unmute" if mute.isChecked() else "Mute")
            for signal in (box.currentIndexChanged, fader.valueChanged, mute.toggled, boost.currentIndexChanged):
                signal.connect(change)
            if names:
                wanted = self.cfg["mic"] if kind == "mic" else self.cfg["speaker"]
                box.setCurrentText(wanted if wanted in names else
                                   ("(off)" if wanted in (cl.NO_MIC, cl.NO_SOUND) else names[0]))
            change()

        try:
            songs = json.loads((data / "saved_lyrics.json").read_text(encoding="utf-8"))
        except Exception:
            songs = []
        self.songs = songs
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
        self.keep = QCheckBox("Record while live")
        self.keep.setChecked(bool(self.cfg["keep"]))
        for widget in (self.server, self.key, self.keep):
            side.addWidget(widget)
        self.buttons = []
        for text, action in (("Go live on Facebook", lambda: self.start(True)),
                             ("Record", lambda: self.start(False)), ("Stop", self.stop)):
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
        self.set_layout(self.layout_box.currentText())
        self.set_camera(self.camera_box.currentIndex())
        self.screen_box.setCurrentText(self.store.value("screen", "(none)"))
        self.build_docks(side)

    def build_docks(self, side):
        """Move everything into panels that can be dragged, resized, floated and hidden."""
        outer = self.layout()
        bar, row = outer.takeAt(0).layout(), outer.takeAt(0).layout()
        host = self.host = QMainWindow()
        host.setWindowFlags(Qt.Widget)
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
        mixer, mixer_in = dock("Audio Mixer", Qt.BottomDockWidgetArea)
        sources, sources_in = dock("Sources", Qt.BottomDockWidgetArea)
        controls, controls_in = dock("Controls", Qt.BottomDockWidgetArea)
        lyrics, lyrics_in = dock("Lyrics", Qt.RightDockWidgetArea)
        self.docks = [mixer, sources, controls, lyrics]
        self.strips_layout.setParent(None)
        self.strips_layout.addStretch()
        mixer_in.addLayout(self.strips_layout)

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
        for d in self.docks:
            menu.addAction(d.toggleViewAction())
        menu.addSeparator()
        lock = menu.addAction("Lock panels")
        lock.setCheckable(True)
        def set_lock(on):
            free = QDockWidget.DockWidgetMovable | QDockWidget.DockWidgetClosable | QDockWidget.DockWidgetFloatable
            for d in self.docks:
                d.setFeatures(QDockWidget.NoDockWidgetFeatures if on else free)
            self.store.setValue("locked", int(on))
        lock.toggled.connect(set_lock)
        menu.addAction("Reset layout", lambda: (lock.setChecked(False), host.restoreState(self.default_state),
                                                self.default_sizes()))
        panels.setMenu(menu)
        outer.addWidget(panels, 0, Qt.AlignLeft)
        outer.addWidget(host, 1)
        self.default_sizes()
        self.default_state = host.saveState()
        if self.store.contains("docks"):
            host.restoreState(self.store.value("docks"))
        lock.setChecked(bool(int(self.store.value("locked", 0))))

    def default_sizes(self):
        mixer, sources, controls, lyrics = self.docks
        self.host.resizeDocks([mixer, sources, controls], [240, 420, 320], Qt.Horizontal)
        self.host.resizeDocks([mixer], [300], Qt.Vertical)
        self.host.resizeDocks([lyrics], [320], Qt.Horizontal)

    def set_camera(self, index):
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
                recommend.setText("Applied. Click Save to keep it.")
        def test():
            self.recommended.clear()
            recommend.setEnabled(False)
            recommend.setText("Checking your computer…")
            height = self.camera.cameraFormat().resolution().height() if self.camera else 0
            def work():
                try:
                    self.recommended.append(cl.recommend(height))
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
            self.cfg.update(keep=self.keep.isChecked(), mic=self.pickers["mic"].currentText(),
                            speaker=self.pickers["spk"].currentText(),
                            micboost=self.faders["mic"][2].currentData())
            for kind, (fader, mute, _boost) in self.faders.items():
                self.cfg[kind + "db"], self.cfg[kind + "mute"] = str(fader.value()), "1" if mute.isChecked() else ""
            (self.data / "camera_settings.json").write_text(json.dumps(self.cfg), encoding="utf-8")
        except OSError as e:
            self.status.setText(f"Could not save settings: {e}")

    def show_recordings(self):
        cl.FOLDER.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(cl.FOLDER)))

    def refresh(self):
        if self.proc:
            self.status.setText("Press Stop first.")
            return
        def fill(box, items):
            old = box.currentText()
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
        for kind, finder in (("mic", lambda: cl.list_devices()[1]), ("spk", cl.speakers)):
            try:
                fill(self.pickers[kind], ["(off)"] + finder())
                self.pickers[kind].currentIndexChanged.emit(self.pickers[kind].currentIndex())
            except Exception as e:
                self.status.setText(f"Audio devices: {e}")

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
        if hasattr(self, "caption"):
            self.show_line(self.lines.currentRow())

    def grab_frame(self):
        """Draw what you see, without the red handles, at the output size for the encoder."""
        image = QImage(*self.size, QImage.Format_ARGB32)
        image.fill(Qt.black)
        self.handles.setVisible(False)
        painter = QPainter(image)
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        self.view.scene().render(painter, QRectF(image.rect()), self.frame.rect())
        painter.end()
        self.handles.setVisible(not self.overlay.full)
        self.latest = bytes(image.constBits())
        if self.output and self.output.isVisible():
            self.output.setPixmap(QPixmap.fromImage(image).scaled(self.output.size(), Qt.KeepAspectRatio))

    def start(self, live):
        if self.proc:
            return
        key = self.key.text().strip()
        if live and not key:
            self.status.setText("Paste the stream key from Facebook Live Producer.")
            return
        if live and QMessageBox.question(self, "Go live", "Start sending to Facebook?") != QMessageBox.Yes:
            return
        self.cfg.update(keep=self.keep.isChecked(), aspect=self.store.value("aspect", "16:9"))
        self.size = cl.output_size(self.cfg["size"], self.cfg["aspect"])
        record = None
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
            self.status.setText(f"Could not start: {e}")
            return
        threading.Thread(target=self.send, args=(self.proc,), daemon=True).start()
        threading.Thread(target=self.read_errors, args=(self.proc, key), daemon=True).start()
        self.since, self.mode = time.monotonic(), "LIVE" if live else "REC"
        self.note = f"Saved to {record}" if record else "Live ended."
        self.paint(self.buttons[2], "Stop")
        if record:
            self.paint(self.buttons[1], "● Recording", True)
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
        except OSError:
            pass

    def read_errors(self, proc, key):
        for line in proc.stderr:
            text = line.decode("utf-8", "replace").strip()
            self.errors.append(text.replace(key, "<key>") if key else text)

    def stop(self):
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
        threading.Thread(target=finish).start()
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

    def tick(self):
        for kind, meter in self.meters:
            channel = self.mixer.channels.get(kind)
            if channel:
                meter.set_levels(channel.levels)
                channel.levels = [max(-60, v - 4) for v in channel.levels]
        if self.proc:
            if self.proc.poll() is not None:
                self.stop()
                self.status.setText("Stopped: " + " ".join(self.errors[-3:]))
            else:
                self.status.setText(f"{self.mode} {cl.clock(time.monotonic() - self.since)}")

    def closeEvent(self, e):
        if self.proc and QMessageBox.question(self, "Camera & Live", "Stop recording / live?") != QMessageBox.Yes:
            e.ignore()
            return
        self.stop()
        self.save()
        self.store.setValue("docks", self.host.saveState())
        if self.overlay.full:                       # keep the small position for next time
            self.overlay.full = False
            self.overlay.resize(self.small_box)
        self.mixer.alive = False
        for channel in self.mixer.channels.values():
            channel.close()
        super().closeEvent(e)


def encoder(cfg, size, port, record, url):
    """FFmpeg command: pictures arrive on stdin, mixed sound on a local socket."""
    rate = int(cfg["vbitrate"])
    cmd = [cl.ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-y",
           "-thread_queue_size", "64", "-probesize", "32", "-analyzeduration", "0", "-f", "rawvideo",
           "-pix_fmt", "bgra", "-video_size", f"{size[0]}x{size[1]}", "-framerate", "30", "-i", "pipe:0",
           "-thread_queue_size", "1024", "-f", "s16le", "-ar", "48000", "-ac", "2", "-i", f"tcp://127.0.0.1:{port}",
           "-map", "0:v", "-map", "1:a", "-c:v", "libx264", "-preset", cfg["preset"], "-tune", "zerolatency",
           "-pix_fmt", "yuv420p", "-b:v", f"{rate}k", "-maxrate", f"{rate}k", "-bufsize", f"{rate}k",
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
    """OBS-like dark colours."""
    app.setStyle("Fusion")
    colors = QPalette(QColor("#2b2e38"), QColor("#1f212a"))     # buttons, window
    colors.setColor(QPalette.Base, QColor("#161820"))
    for role in (QPalette.WindowText, QPalette.Text, QPalette.ButtonText):
        colors.setColor(role, QColor("#e6e8ee"))
    colors.setColor(QPalette.Highlight, QColor("#476bd7"))
    app.setPalette(colors)


def main(data_dir=None, grab=None):
    app = QApplication(sys.argv[:1])
    dark(app)
    window = Studio(Path(data_dir or Path(__file__).parent), grab)
    window.showMaximized()
    sys.exit(app.exec())


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else None)
