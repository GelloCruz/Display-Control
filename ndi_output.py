"""NDI output: publish what a display shows as a network video source."""
import threading
from fractions import Fraction
from tkinter import messagebox

import mss
import numpy as np

class NdiOutput(threading.Thread):
    def __init__(self, mon, fps=30):
        super().__init__(daemon=True)
        self.mon, self.fps, self.error = mon, fps, ""
        self.source = f"Tanghal Deck - Display {mon.idx}"
        self.done = threading.Event()

    def run(self):
        try:
            from cyndilib.sender import Sender          # loaded on first use
            from cyndilib.video_frame import VideoSendFrame
            from cyndilib.wrapper.ndi_structs import FourCC
            region = dict(left=self.mon.left, top=self.mon.top, width=self.mon.w, height=self.mon.h)
            with (getattr(mss, "MSS", None) or mss.mss)() as screen:     # one per thread
                shot = screen.grab(region)
                frame = VideoSendFrame()
                frame.set_resolution(shot.width, shot.height)
                frame.set_fourcc(FourCC.BGRX)
                frame.set_frame_rate(Fraction(self.fps, 1))
                sender = Sender(self.source, clock_video=True)      # NDI paces the loop
                sender.set_video_frame(frame)
                with sender:
                    while not self.done.is_set():
                        sender.write_video_async(np.frombuffer(screen.grab(region).raw, dtype=np.uint8))
        except Exception as e:
            self.error = str(e) or type(e).__name__

    def stop(self):
        self.done.set()
        if self.is_alive():
            self.join(timeout=2)

def toggle(app, mon):
    out = app.ndi.pop(mon.idx, None)
    if out:
        out.stop()
    elif mon.virtual:
        messagebox.showinfo("NDI output", "NDI needs a real display; test screens are not supported.", parent=app.root)
        return
    else:
        out = app.ndi[mon.idx] = NdiOutput(mon)
        out.start()

        def check():
            if out.error and app.ndi.get(mon.idx) is out:
                del app.ndi[mon.idx]
                app.build_panels()
                messagebox.showerror("NDI output", f"Could not start NDI.\n\n{out.error}", parent=app.root)
        app.root.after(1500, check)
    app.build_panels()

def stop_all(app):
    for out in app.ndi.values():
        out.stop()
    app.ndi.clear()
