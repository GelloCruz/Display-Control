"""Lets the main app read and set the camera scene. Camera & Live is a separate process,
so the two talk through small files in the data folder."""
import json
import time

from PySide6.QtCore import QTimer

import safe_store


def attach(studio):
    state, command = studio.data / "camera_state.json", studio.data / "camera_command.json"
    memory = {"id": None, "db": None, "sent": None, "beat": 0.0}

    def step():
        try:
            live = studio.live_studio
            shown = {"program": live.program if live.program.get("main") else None,
                     "camera": studio.camera_box.currentText(),
                     "output": studio.mode if getattr(studio, "proc", None) else ""}
            now = json.dumps(shown, default=str)
            if now != memory["sent"] or time.time() - memory["beat"] > 2:
                safe_store.write_text(state, json.dumps(dict(shown, time=time.time()), default=str), False)
                memory.update(sent=now, beat=time.time())
            if not command.exists():
                return
            c = json.loads(command.read_text(encoding="utf-8"))
            if c["id"] == memory["id"]:
                return
            fader = studio.master_fader
            if c.get("mute") is True and memory["db"] is None:
                memory["db"] = fader.value()
                fader.setValue(fader.minimum())              # silences the stream and recording
            elif c.get("mute") is False and memory["db"] is not None:
                fader.setValue(memory["db"])
                memory["db"] = None
            if c.get("camera"):
                index = studio.camera_box.findText(c["camera"])
                if index >= 0 and index != studio.camera_box.currentIndex():
                    studio.camera_box.setCurrentIndex(index)
            if c.get("program"):
                wanted = {k: tuple(v) if isinstance(v, list) else v for k, v in c["program"].items()}
                if wanted["main"] not in live.feeds:
                    live.sync_cameras()
                if not live.ready(wanted["main"]):
                    return                                   # try again when the camera has a picture
                live.put_on_air(wanted, "Cut")
            memory["id"] = c["id"]
        except Exception as e:
            print("camera bridge:", e)

    studio.bridge = QTimer(studio, timeout=step, interval=400)
    studio.bridge.start()
