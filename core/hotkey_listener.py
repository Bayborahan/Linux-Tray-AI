import ctypes
import ctypes.util
import os
import select
from PyQt6.QtCore import QThread, pyqtSignal


# X11 constants for Ctrl+Alt+A global hotkey
_KEY_PRESS = 2
_CONTROL_MASK = 1 << 2
_MOD1_MASK = 1 << 3      # Alt
_LOCK_MASK = 1 << 1      # CapsLock
_MOD2_MASK = 1 << 4      # NumLock
_GRAB_MODE_ASYNC = 1


class _XKeyEvent(ctypes.Structure):
    _fields_ = [
        ("type", ctypes.c_int),
        ("serial", ctypes.c_ulong),
        ("send_event", ctypes.c_int),
        ("display", ctypes.c_void_p),
        ("window", ctypes.c_ulong),
        ("root", ctypes.c_ulong),
        ("subwindow", ctypes.c_ulong),
        ("time", ctypes.c_ulong),
        ("x", ctypes.c_int),
        ("y", ctypes.c_int),
        ("x_root", ctypes.c_int),
        ("y_root", ctypes.c_int),
        ("state", ctypes.c_uint),
        ("keycode", ctypes.c_uint),
        ("same_screen", ctypes.c_int),
    ]


class _XEvent(ctypes.Union):
    _fields_ = [
        ("type", ctypes.c_int),
        ("xkey", _XKeyEvent),
        ("pad", ctypes.c_long * 24),
    ]


class X11GlobalHotkeyListener(QThread):
    """
    Lightweight, zero-dependency X11 global hotkey listener (default: Ctrl+Alt+A).
    Uses its own XOpenDisplay connection and select() loop so it never blocks Qt or hangs on exit.
    Cleanly stays inactive on Wayland or headless/offscreen sessions.
    """
    triggered = pyqtSignal()

    def __init__(self, key_name: str = "a", parent=None):
        super().__init__(parent)
        self.key_name = key_name
        self._running = False
        self.active_backend = "none"

    def stop(self):
        self._running = False
        self.wait(600)

    def run(self):
        if os.environ.get("QT_QPA_PLATFORM") == "offscreen":
            return
        if not os.environ.get("DISPLAY"):
            return

        lib_path = ctypes.util.find_library("X11") or "libX11.so.6"
        try:
            x11 = ctypes.cdll.LoadLibrary(lib_path)
        except OSError:
            return

        x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
        x11.XOpenDisplay.restype = ctypes.c_void_p
        x11.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
        x11.XDefaultRootWindow.restype = ctypes.c_ulong
        x11.XStringToKeysym.argtypes = [ctypes.c_char_p]
        x11.XStringToKeysym.restype = ctypes.c_ulong
        x11.XKeysymToKeycode.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        x11.XKeysymToKeycode.restype = ctypes.c_int
        x11.XGrabKey.argtypes = [
            ctypes.c_void_p, ctypes.c_int, ctypes.c_uint,
            ctypes.c_ulong, ctypes.c_int, ctypes.c_int, ctypes.c_int
        ]
        x11.XUngrabKey.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_uint, ctypes.c_ulong]
        x11.XConnectionNumber.argtypes = [ctypes.c_void_p]
        x11.XConnectionNumber.restype = ctypes.c_int
        x11.XPending.argtypes = [ctypes.c_void_p]
        x11.XPending.restype = ctypes.c_int
        x11.XNextEvent.argtypes = [ctypes.c_void_p, ctypes.POINTER(_XEvent)]
        x11.XFlush.argtypes = [ctypes.c_void_p]
        x11.XCloseDisplay.argtypes = [ctypes.c_void_p]

        # Swallow benign BadAccess X11 errors if another app already grabbed the hotkey
        err_cb_type = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)
        _err_handler = err_cb_type(lambda _d, _e: 0)
        x11.XSetErrorHandler.argtypes = [err_cb_type]
        x11.XSetErrorHandler(_err_handler)

        display = x11.XOpenDisplay(None)
        if not display:
            return

        root = x11.XDefaultRootWindow(display)
        keysym = x11.XStringToKeysym(self.key_name.encode("ascii"))
        keycode = x11.XKeysymToKeycode(display, keysym)
        if not keycode:
            x11.XCloseDisplay(display)
            return

        base_mod = _CONTROL_MASK | _MOD1_MASK
        mod_variants = (
            base_mod,
            base_mod | _MOD2_MASK,
            base_mod | _LOCK_MASK,
            base_mod | _MOD2_MASK | _LOCK_MASK,
        )

        for mods in mod_variants:
            x11.XGrabKey(display, keycode, mods, root, 0, _GRAB_MODE_ASYNC, _GRAB_MODE_ASYNC)
        x11.XFlush(display)

        self.active_backend = "x11"
        self._running = True
        x11_fd = x11.XConnectionNumber(display)
        ev = _XEvent()

        try:
            while self._running:
                rlist, _, _ = select.select([x11_fd], [], [], 0.25)
                if not rlist:
                    continue
                while x11.XPending(display) > 0:
                    x11.XNextEvent(display, ctypes.byref(ev))
                    if ev.type == _KEY_PRESS and ev.xkey.keycode == keycode:
                        clean_state = ev.xkey.state & ~(_LOCK_MASK | _MOD2_MASK)
                        if (clean_state & base_mod) == base_mod:
                            self.triggered.emit()
        except Exception:
            pass
        finally:
            try:
                for mods in mod_variants:
                    x11.XUngrabKey(display, keycode, mods, root)
                x11.XFlush(display)
                x11.XCloseDisplay(display)
            except Exception:
                pass
