"""Stops Windows from freezing the app while a title bar button is held down.

Windows handles a press on minimize, maximize or close in its own loop, which holds up
the app until the mouse is released. Here the press is taken before Windows sees it and
the action is done on release instead. Releasing somewhere else cancels, as usual."""
import ctypes
import sys
from ctypes import wintypes

NC_DOWN, NC_UP, NC_DOUBLE, SYSCOMMAND = 0x00A1, 0x00A2, 0x00A3, 0x0112
MINIMIZE, MAXIMIZE, CLOSE = 8, 9, 20            # which title bar button the mouse is on
pressed = None
kept = []                                       # keeps the filter and hook alive


def handle(msg):
    """True when the message was dealt with here and Windows must not act on it."""
    global pressed
    if msg.message not in (NC_DOWN, NC_UP, NC_DOUBLE):
        return False
    hit = msg.wParam
    if msg.message != NC_UP:
        pressed = (msg.hWnd, hit) if hit in (MINIMIZE, MAXIMIZE, CLOSE) else None
        return pressed is not None
    was, pressed = pressed, None
    if was != (msg.hWnd, hit):
        return False
    user32 = ctypes.windll.user32
    if hit == CLOSE:
        command = 0xF060
    elif hit == MINIMIZE:
        command = 0xF020
    else:                                       # maximize, or restore if already maximized
        command = 0xF120 if user32.IsZoomed(wintypes.HWND(msg.hWnd)) else 0xF030
    user32.PostMessageW(wintypes.HWND(msg.hWnd), SYSCOMMAND, wintypes.WPARAM(command), wintypes.LPARAM(0))
    return True


def install(app):
    """For the Qt windows."""
    if sys.platform != "win32":
        return
    from PySide6.QtCore import QAbstractNativeEventFilter

    class TitleButtons(QAbstractNativeEventFilter):
        def nativeEventFilter(self, kind, message):
            return handle(wintypes.MSG.from_address(int(message))), 0

    kept.append(TitleButtons())
    app.installNativeEventFilter(kept[-1])


def install_tk():
    """For the Tk windows. Call from the thread that runs mainloop."""
    if sys.platform != "win32":
        return
    user32, kernel32 = ctypes.WinDLL("user32"), ctypes.WinDLL("kernel32")
    hook_type = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)
    user32.SetWindowsHookExW.argtypes = [ctypes.c_int, hook_type, wintypes.HINSTANCE, wintypes.DWORD]
    user32.SetWindowsHookExW.restype = wintypes.HHOOK
    user32.CallNextHookEx.argtypes = [wintypes.HHOOK, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
    user32.CallNextHookEx.restype = ctypes.c_ssize_t

    def look(code, removed, address):
        if code >= 0 and removed == 1:          # the message is really being taken off the queue
            msg = wintypes.MSG.from_address(address)
            if handle(msg):
                msg.message = 0                 # WM_NULL: nothing happens
        return user32.CallNextHookEx(None, code, removed, address)

    proc = hook_type(look)
    hook = user32.SetWindowsHookExW(3, proc, None, kernel32.GetCurrentThreadId())    # WH_GETMESSAGE
    kept.extend((proc, hook))
