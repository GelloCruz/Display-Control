"""Menu bar for Camera & Live and the Audio Mixer. Every item runs something the app already does."""
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QMenu, QMenuBar, QMessageBox, QPushButton

STYLE = ("QMenuBar{background:#1f2228;color:#e6e7ea;padding:2px}QMenuBar::item{padding:4px 10px}"
         "QMenuBar::item:selected{background:#3864c8}QMenu{background:#272a31;color:#e6e7ea;border:1px solid #40444f}"
         "QMenu::item{padding:5px 24px}QMenu::item:selected{background:#3864c8}QMenu::item:disabled{color:#777c86}")
# Header buttons that now live in the menus, so the mixer header has room for its status.
MOVED = ("Default", "Beta test")


def install(studio):
    mixer = studio.mixer_window
    buttons = {}
    for window in (studio, mixer):
        for button in window.findChildren(QPushButton):
            buttons.setdefault(button.text(), button)

    def press(menu, label, name=None):
        button = buttons.get(name or label)
        if button:
            menu.addAction(label, button.click)

    def show_mixer():
        mixer.show()
        mixer.raise_()
        mixer.activateWindow()

    def build(bar, window):
        bar.setStyleSheet(STYLE)
        file = bar.addMenu("File")
        press(file, "Record", "Record")
        press(file, "Go live on Facebook")
        file.addAction("Stop", studio.finish)
        file.addSeparator()
        press(file, "Recordings…", "Recordings")
        press(file, "Settings…", "Settings")
        file.addSeparator()
        file.addAction("Close window", window.window().close)

        view = bar.addMenu("View")
        view.addAction("Camera && Live", lambda: (studio.window().show(), studio.window().raise_(),
                                                  studio.window().activateWindow()))
        view.addAction("Audio Mixer", show_mixer)
        if studio.live_studio:
            view.addAction("Live Production Studio", lambda: studio.live_studio.open())
        view.addSeparator()
        narrow = buttons.get("Narrow")
        if narrow:
            item = QAction("Narrow mixer strips", view, checkable=True)
            item.triggered.connect(lambda _=False: narrow.click())
            view.addAction(item)
            view.aboutToShow.connect(lambda item=item: item.setChecked(narrow.isChecked()))

        docks = bar.addMenu("Docks")
        custom = buttons.get("Customize window")
        if custom and custom.menu():        # the same items: panels, Lock panels, Reset layout
            docks.addActions(custom.menu().actions())

        scenes = bar.addMenu("Scenes")

        def fill():
            scenes.clear()
            box = studio.scene_box
            for i in range(box.count()):
                name = box.itemText(i)
                item = scenes.addAction(name, lambda n=name: (box.setCurrentText(n), studio.recall_scene(n)))
                item.setCheckable(True)
                item.setChecked(name == box.currentText())
            scenes.addSeparator()
            scenes.addAction("New scene…", studio.new_scene)
            save = scenes.addAction("Save current scene", lambda: studio.save_scene(box.currentText()))
            delete = scenes.addAction("Delete current scene…", studio.delete_scene)
            save.setEnabled(bool(box.currentText()))
            delete.setEnabled(bool(box.currentText()))
        scenes.aboutToShow.connect(fill)
        fill()

        tools = bar.addMenu("Tools")
        press(tools, "Input Monitor")
        press(tools, "Audio Processing…", "Audio Processing · EQ / Gate / Compressor")
        press(tools, "Test Band")
        press(tools, "Beta test")
        tools.addSeparator()
        press(tools, "Refresh devices")
        tools.addAction("Reset mixer to default…", studio.confirm_default)

        helps = bar.addMenu("Help")
        helps.addAction("Mixer controls", lambda: QMessageBox.information(
            window, "Mixer controls", "Ctrl+M: Mute all (stream and recording)\nM and S buttons: mute or solo one strip"))

    top = QMenuBar()
    top.setNativeMenuBar(False)
    studio.layout().setMenuBar(top)
    build(top, studio)
    build(mixer.menuBar(), mixer)
    for name in MOVED:
        if name in buttons and buttons[name].window() is mixer:
            buttons[name].hide()
