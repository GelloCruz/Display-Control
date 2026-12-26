"""Video background lyrics drawn by the graphics card.

Tk paints every video picture with the processor (about 34 ms for one full screen on a fast laptop),
so a 30 FPS video cannot stay smooth. Here a small separate Qt process plays the video and the words
on top of the Tk display window. On a test screen it draws off the desktop, or in a window on the laptop when
"show the smooth view window" is on; the small preview and the live stream copy that window. If it cannot start, the Tk drawing simply carries on."""
import json
import logging
import os
import subprocess
import sys
import threading
import time

import performance

VIDEO_EXTS = (".mp4", ".m4v", ".mov", ".wmv", ".avi", ".mpg", ".mpeg", ".mkv", ".webm")

QML = """
import QtQuick
import QtMultimedia

Window {
    id: win
    objectName: "win"
    visible: false
    color: "black"
    flags: Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.WindowDoesNotAcceptFocus | Qt.Tool

    property string msg: ""
    property bool windowed: false
    property bool userClosed: false
    onClosing: userClosed = true
    property string error: ""
    property bool black: false      // Emergency black
    property var now: ({})
    property var next: ({})
    property real shiftX: 0
    property real shiftY: 0

    onMsgChanged: {
        var s = JSON.parse(msg)
        win.black = !!s.black
        if (player.path !== s.path) { player.path = s.path; player.source = s.url; player.play() }
        player.playbackRate = s.speed
        if (now.text === undefined) { now = s; words.opacity = 0; change.stop(); appear.restart() }
        else if (now.text !== s.text) { next = s; change.restart() }
        else { now = s }
    }

    function kind(name) {
        if (name === "None") return "cut"
        if (/Fly|Slide/.test(name)) return "slide"
        if (/Zoom|Shrink|Pop/.test(name)) return "zoom"
        return "fade"
    }
    // where a sliding line starts from (coming in) or goes to (leaving)
    function away(s, axis) {
        if (kind(s.effect) !== "slide") return 0
        if (axis === "x") return s.direction === "Left" ? -width * 0.6 : s.direction === "Right" ? width * 0.6 : 0
        return s.direction === "Top" ? -height * 0.4 : s.direction === "Bottom" ? height * 0.4 : 0
    }

    SequentialAnimation {
        id: change
        ScriptAction { script: { var s = win.next; leave.dx = win.away({effect: s.out, direction: s.direction}, "x")
                                 leave.dy = win.away({effect: s.out, direction: s.direction}, "y") } }
        ParallelAnimation {
            id: leave
            property real dx: 0
            property real dy: 0
            NumberAnimation { target: words; property: "opacity"; to: 0
                              duration: win.kind(win.next.out || "") === "cut" ? 0 : win.next.outMs || 0 }
            NumberAnimation { target: win; property: "shiftX"; to: leave.dx; duration: win.next.outMs || 0 }
            NumberAnimation { target: win; property: "shiftY"; to: leave.dy; duration: win.next.outMs || 0 }
            NumberAnimation { target: words; property: "scale"; to: win.kind(win.next.out || "") === "zoom" ? 0.2 : 1
                              duration: win.next.outMs || 0 }
        }
        ScriptAction { script: { win.now = win.next; appear.restart() } }
    }
    SequentialAnimation {
        id: appear
        ScriptAction { script: {
            var s = { effect: win.now["in"], direction: win.now.direction }
            win.shiftX = win.away(s, "x"); win.shiftY = win.away(s, "y")
            words.scale = win.kind(win.now["in"]) === "zoom" ? 0.2 : 1
            words.opacity = win.kind(win.now["in"]) === "cut" ? 1 : 0 } }
        ParallelAnimation {
            NumberAnimation { target: words; property: "opacity"; to: 1; duration: win.now.inMs || 0 }
            NumberAnimation { target: win; property: "shiftX"; to: 0; duration: win.now.inMs || 0; easing.type: Easing.OutCubic }
            NumberAnimation { target: win; property: "shiftY"; to: 0; duration: win.now.inMs || 0; easing.type: Easing.OutCubic }
            NumberAnimation { target: words; property: "scale"; to: 1; duration: win.now.inMs || 0; easing.type: Easing.OutCubic }
        }
    }

    MediaPlayer {
        id: player
        property string path: ""
        videoOutput: screen
        loops: MediaPlayer.Infinite
        onErrorOccurred: (code, text) => win.error = text || "Could not play this video."
    }
    VideoOutput { id: screen; objectName: "screen"; anchors.fill: parent; fillMode: VideoOutput.PreserveAspectCrop }
    Rectangle { x: parent.width * 0.06; y: parent.height * 0.22; width: parent.width * 0.88
                height: parent.height * 0.58; color: "#40000000" }
    Item {
        id: words
        width: parent.width; height: parent.height
        x: win.shiftX; y: win.shiftY
        Repeater {
            model: 2          // the shadow, then the words
            Text {
                width: win.width * 0.84
                x: (win.width - width) / 2 + (index === 0 ? 2 : 0)
                y: win.height * 0.51 - height / 2 + (index === 0 ? 2 : 0)
                text: win.now.text || ""
                color: index === 0 ? "#101522" : (win.now.color || "white")
                font.family: win.now.font || "Segoe UI"
                font.pixelSize: Math.max(1, Math.round((win.now.size || 42) * win.height / (win.now.ref || win.height)))
                font.bold: true
                textFormat: Text.PlainText
                horizontalAlignment: Text.AlignHCenter
                wrapMode: Text.WordWrap
            }
        }
    }
    MouseArea { anchors.fill: parent; cursorShape: win.windowed ? Qt.ArrowCursor : Qt.BlankCursor
                acceptedButtons: Qt.NoButton }
    Rectangle { objectName: "blackout"; anchors.fill: parent; color: "black"; visible: win.black }
    // no close button drawn on the picture (the live stream copies it): use the title bar's X
}
"""


def wanted(app, mon, cfg):
    """Only what the graphics card path draws the same way: a plain video file."""
    path = cfg.get("bg_media", "")
    if not app.settings.get("gpu_video") or not path.lower().endswith(VIDEO_EXTS):
        return False
    try:
        plain = all(int(float(cfg.get(key, default))) == default for key, default in (
            ("brightness", 100), ("contrast", 100), ("saturation", 100), ("softness", 0), ("effect_opacity", 100)))
    except (TypeError, ValueError):
        return False
    return plain and os.path.isfile(path)


def state_for(cfg, text, height):
    def number(key, default):
        try:
            return float(cfg.get(key, default))
        except (TypeError, ValueError):
            return float(default)
    path = os.path.abspath(cfg["bg_media"])
    return {"path": path, "ref": height, "text": text, "color": cfg.get("text_color", "#ffffff"),
            "font": cfg.get("font", "Segoe UI"), "size": max(28, int(number("font_size", 42) * height / 720)),
            "speed": max(0.25, min(3.0, number("motion_speed", 100) / 100.0)),
            "in": cfg.get("lyrics_in_effect", "Fade In"), "out": cfg.get("lyrics_out_effect", "Fade Out"),
            "inMs": max(80, int(number("lyrics_in_duration", 650))),
            "outMs": max(80, int(number("lyrics_out_duration", 350))),
            "direction": cfg.get("lyrics_direction", "Left")}


class Player:
    """The app's side: starts the process and tells it what to show."""

    def __init__(self, mon, view=False):
        self.ready, self.error, self.sent = False, "", None
        self.hwnd = 0       # the picture window, for copying a test screen
        self.user_closed = False
        script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "display_control.py")
        command = [sys.executable] if getattr(sys, "frozen", False) else [sys.executable, script]
        command += ["--lyrics-gpu", str(mon.left), str(mon.top), str(mon.w), str(mon.h)]
        self.window = view      # False on a test screen: the window stays off the desktop
        if self.window:
            command.append("window")
        performance.state.gpu = "starting"
        self.started = time.monotonic()
        try:
            self.proc = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                         stderr=subprocess.DEVNULL, text=True, encoding="utf-8",
                                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except Exception as e:
            self.proc = None
            self.fail(str(e))
            return
        threading.Thread(target=self._read, name="gpu-lyrics", daemon=True).start()

    @property
    def label(self):
        return "active (test screen window)" if self.window else "active"

    def fail(self, why):
        self.error, self.ready = why, False
        logging.getLogger("tanghaldeck").warning("Graphics card video off: %s", why)
        performance.state.gpu = f"off ({why}); using the normal drawing"

    def _read(self):
        for line in self.proc.stdout:
            word, _, rest = line.strip().partition(" ")
            if word == "hwnd":
                self.hwnd = int(rest)
            elif word == "ready":
                self.ready = True
                performance.state.stats = {}
                performance.state.gpu = self.label
                logging.getLogger("tanghaldeck").info("Graphics card video %s", self.label)
            elif word == "fps":
                performance.state.gpu = f"{self.label}, video at {rest} FPS"
            elif word == "error":
                self.fail(rest)
            elif word == "userclosed":
                self.user_closed = True
        if not self.error:
            self.fail("closed" if self.ready else "did not start")

    def update(self, state):
        """True once the graphics card picture covers the screen."""
        if self.proc is None or self.error:
            return False
        if not self.ready and time.monotonic() - self.started > 12:
            self.fail("no picture after 12 seconds")
            self.close()
            return False
        if state != self.sent:
            try:
                self.proc.stdin.write(json.dumps(state) + "\n")
                self.proc.stdin.flush()
                self.sent = state
            except (OSError, ValueError):
                self.fail("stopped")
                return False
        return self.ready

    def close(self):
        proc, self.proc = self.proc, None
        if proc is None:
            return
        if not self.error:
            self.error = "closed"
            performance.state.gpu = ""

        def end():
            try:
                proc.stdin.close()
                proc.wait(timeout=2)
            except Exception:
                proc.kill()
        threading.Thread(target=end, daemon=True).start()


def main(args):
    """The separate process: `display_control.py --lyrics-gpu left top width height`."""
    os.environ["QT_ENABLE_HIGHDPI_SCALING"] = "0"      # the app gives real pixels
    left, top, width, height = map(int, args[:4])
    windowed = "window" in args[4:]

    def say(line):
        try:
            print(line, flush=True)
        except OSError:
            pass
    try:
        from PySide6.QtCore import QObject, QTimer, QUrl, Signal
        from PySide6.QtGui import QGuiApplication
        from PySide6.QtQml import QQmlApplicationEngine
        from PySide6 import QtMultimedia, QtQuick          # noqa: F401  (the installer must include them)
    except ImportError as e:
        say(f"error PySide6 is not available: {e}")
        return
    qt = QGuiApplication(sys.argv[:1])
    engine = QQmlApplicationEngine()
    engine.loadData(QML.encode("utf-8"))
    if not engine.rootObjects():
        say("error the picture window could not be made")
        return
    win = engine.rootObjects()[0]
    screen = win.findChild(QObject, "screen")
    if windowed:                       # test screen: a movable window, half the laptop screen wide
        from PySide6.QtCore import Qt
        area = qt.primaryScreen().availableGeometry()
        shown_width = max(480, area.width() // 2)
        shown_height = shown_width * height // width
        left, top = area.right() - shown_width - 16, area.bottom() - shown_height - 16
        width, height = shown_width, shown_height
        win.setTitle("Test screen (smooth view)")
        win.setFlags(Qt.Window | Qt.CustomizeWindowHint | Qt.WindowTitleHint | Qt.WindowCloseButtonHint
                     | Qt.WindowStaysOnTopHint | Qt.WindowDoesNotAcceptFocus)
        win.setProperty("windowed", True)
        qt.setQuitOnLastWindowClosed(False)      # tick() reports the X to the app first
    count = {"frames": 0, "since": time.monotonic(), "shown": False, "error": ""}

    def frame(_):
        count["frames"] += 1
        if not count["shown"]:
            count["shown"] = True
            win.setX(left), win.setY(top), win.setWidth(width), win.setHeight(height)
            win.show()
            win.raise_()
            say(f"hwnd {int(win.winId())}")
            say("ready")
    screen.property("videoSink").videoFrameChanged.connect(frame)

    class Input(QObject):
        line = Signal(str)
        closed = Signal()
    box = Input()

    def take(line):
        state = json.loads(line)
        state["url"] = QUrl.fromLocalFile(state["path"]).toString()
        win.setProperty("msg", json.dumps(state))
    box.line.connect(take)
    box.closed.connect(qt.quit)

    def read():
        for line in sys.stdin:
            box.line.emit(line)
        box.closed.emit()

    def tick():
        if win.property("error") and not count["error"]:
            count["error"] = win.property("error")
            say("error " + count["error"].replace("\n", " "))
            qt.quit()
        length = time.monotonic() - count["since"]
        if count["shown"]:
            if windowed and win.property("userClosed"):
                say("userclosed")
                qt.quit()
                return
            if not windowed:
                win.raise_()             # stays above the Tk window that is behind it
            if length >= 3:
                say(f"fps {count['frames'] / length:.0f}")
                count.update(frames=0, since=time.monotonic())
    timer = QTimer()
    timer.timeout.connect(tick)
    timer.start(200)
    threading.Thread(target=read, daemon=True).start()
    qt.exec()
