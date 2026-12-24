"""MIDI input support for Tanghal Deck (built-in Windows MIDI, no extra packages)."""
import ctypes
import json
import threading
from collections import namedtuple
from pathlib import Path

Message = namedtuple("Message", "type channel note velocity control")
MIM_DATA = 0x3C3
CALLBACK_FUNCTION = 0x30000


class MIDIINCAPS(ctypes.Structure):
    _fields_ = [("wMid", ctypes.c_ushort), ("wPid", ctypes.c_ushort),
                ("vDriverVersion", ctypes.c_uint), ("szPname", ctypes.c_wchar * 32),
                ("dwSupport", ctypes.c_uint32)]


def parse(data):
    """Turn a packed Windows MIDI value into a Message (or None)."""
    status, d1, d2 = data & 0xFF, (data >> 8) & 0x7F, (data >> 16) & 0x7F
    kind, channel = status & 0xF0, status & 0x0F
    if kind == 0x90:
        return Message("note_on", channel, d1, d2, None)
    if kind == 0xB0:
        return Message("control_change", channel, None, None, d1)
    return None


class MIDIController:
    def __init__(self, callback, config_path):
        self.callback = callback
        self.config_path = Path(config_path)
        self.port = None
        self.port_name = None
        self.learner = None
        self._proc = None
        self.error = ""
        self.lock = threading.Lock()
        self.mappings = self.load()

    def load(self):
        try:
            data = json.loads(self.config_path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def save(self):
        self.config_path.parent.mkdir(parents=True, exist_ok=True)
        temp = self.config_path.with_suffix(".tmp")
        temp.write_text(json.dumps(self.mappings, indent=2), encoding="utf-8")
        temp.replace(self.config_path)

    @staticmethod
    def available_ports():
        try:
            winmm = ctypes.windll.winmm
            names = []
            for i in range(winmm.midiInGetNumDevs()):
                caps = MIDIINCAPS()
                if winmm.midiInGetDevCapsW(i, ctypes.byref(caps), ctypes.sizeof(caps)) == 0:
                    names.append(f"{caps.szPname} [{i}]")
            return names
        except Exception:
            return []

    @staticmethod
    def key_for(message):
        if message.type == "note_on" and message.velocity > 0:
            return f"note:{message.channel}:{message.note}"
        if message.type == "control_change":
            return f"cc:{message.channel}:{message.control}"
        return None

    def connect(self, name):
        self.disconnect()
        try:
            winmm = ctypes.windll.winmm
            device = int(name.rsplit("[", 1)[1].rstrip("]"))
            proc_type = ctypes.WINFUNCTYPE(None, ctypes.c_void_p, ctypes.c_uint,
                                           ctypes.c_size_t, ctypes.c_size_t, ctypes.c_size_t)

            def on_midi(handle, msg, instance, param1, param2):
                if msg == MIM_DATA:
                    message = parse(param1)
                    if message:
                        self._receive(message)

            self._proc = proc_type(on_midi)  # keep a reference while the port is open
            handle = ctypes.c_void_p()
            result = winmm.midiInOpen(ctypes.byref(handle), device, self._proc,
                                      ctypes.c_size_t(0), CALLBACK_FUNCTION)
            if result:
                raise OSError(f"Could not open the device (code {result}). Close other apps using it.")
            winmm.midiInStart(handle)
            self.port, self.port_name, self.error = handle, name, ""
            return True, "Connected to " + name
        except Exception as exc:
            self.port = None
            self.port_name = None
            self.error = str(exc)
            return False, self.error

    def _receive(self, message):
        key = self.key_for(message)
        if not key:
            return
        if self.learner:
            self.learner(key)
            return
        action = self.mappings.get(key)
        if action and self.callback:
            self.callback(action)

    def assign(self, key, action):
        if action:
            self.mappings[key] = action
        else:
            self.mappings.pop(key, None)
        self.save()

    def disconnect(self):
        port, self.port = self.port, None
        self.port_name = None
        if port:
            try:
                winmm = ctypes.windll.winmm
                winmm.midiInStop(port)
                winmm.midiInReset(port)
                winmm.midiInClose(port)
            except Exception:
                pass

    def stop(self):
        self.disconnect()
