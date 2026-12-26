"""Universal X11 display and input adapter via ctypes libX11.so.6 + libXtst.so.6.

Zero external packages (no xdotool, wmctrl, scrot, or python-xlib required).
"""

from __future__ import annotations

import atexit
import ctypes
import ctypes.util
import os
import re
import shutil
import tempfile
import time
import uuid
from typing import Any, Callable, Dict, List, Optional, Tuple

from .common import (
    ClipboardManager,
    clamp,
    compute_virtual_screen,
    get_paste_restore_delay_s,
    get_process_name,
    has_pillow,
    log_err,
    match_window,
    parse_key_spec,
    run_cmd,
)
from .keymap import XkbKeyMapper, char_to_keysym, key_name_to_keysym


def parse_xrandr_output(text: str) -> Tuple[List[Dict[str, Any]], Dict[str, int], Dict[str, int]]:
    """Parse `xrandr --query` output into (monitors, primary, virtualScreen)."""
    monitors: List[Dict[str, Any]] = []
    pattern = re.compile(
        r"^(\S+)\s+connected\s+(primary\s+)?(\d+)x(\d+)\+(-?\d+)\+(-?\d+)",
        re.MULTILINE,
    )
    for m in pattern.finditer(text or ""):
        name, prim_flag, w_s, h_s, x_s, y_s = m.groups()
        monitors.append({
            "index": len(monitors),
            "name": name,
            "primary": bool(prim_flag),
            "x": int(x_s),
            "y": int(y_s),
            "width": int(w_s),
            "height": int(h_s),
        })
    if monitors and not any(mon["primary"] for mon in monitors):
        monitors[0]["primary"] = True
    primary_mon = next((mon for mon in monitors if mon["primary"]), None)
    primary = (
        {"x": primary_mon["x"], "y": primary_mon["y"], "width": primary_mon["width"], "height": primary_mon["height"]}
        if primary_mon
        else {"x": 0, "y": 0, "width": 1920, "height": 1080}
    )
    return monitors, primary, compute_virtual_screen(monitors)


class _XWindowAttributes(ctypes.Structure):
    _fields_ = [
        ("x", ctypes.c_int),
        ("y", ctypes.c_int),
        ("width", ctypes.c_int),
        ("height", ctypes.c_int),
        ("border_width", ctypes.c_int),
        ("depth", ctypes.c_int),
        ("visual", ctypes.c_void_p),
        ("root", ctypes.c_ulong),
        ("c_class", ctypes.c_int),
        ("bit_gravity", ctypes.c_int),
        ("win_gravity", ctypes.c_int),
        ("backing_store", ctypes.c_int),
        ("backing_planes", ctypes.c_ulong),
        ("backing_pixel", ctypes.c_ulong),
        ("save_under", ctypes.c_int),
        ("colormap", ctypes.c_ulong),
        ("map_installed", ctypes.c_int),
        ("map_state", ctypes.c_int),
        ("all_event_masks", ctypes.c_long),
        ("your_event_mask", ctypes.c_long),
        ("do_not_propagate_mask", ctypes.c_long),
        ("override_redirect", ctypes.c_int),
        ("screen", ctypes.c_void_p),
    ]


class _XImage(ctypes.Structure):
    _fields_ = [
        ("width", ctypes.c_int),
        ("height", ctypes.c_int),
        ("xoffset", ctypes.c_int),
        ("format", ctypes.c_int),
        ("data", ctypes.c_void_p),
        ("byte_order", ctypes.c_int),
        ("bitmap_unit", ctypes.c_int),
        ("bitmap_bit_order", ctypes.c_int),
        ("bitmap_pad", ctypes.c_int),
        ("depth", ctypes.c_int),
        ("bytes_per_line", ctypes.c_int),
        ("bits_per_pixel", ctypes.c_int),
        ("red_mask", ctypes.c_ulong),
        ("green_mask", ctypes.c_ulong),
        ("blue_mask", ctypes.c_ulong),
    ]


class _XClientMessageEvent(ctypes.Structure):
    _fields_ = [
        ("type", ctypes.c_int),
        ("serial", ctypes.c_ulong),
        ("send_event", ctypes.c_int),
        ("display", ctypes.c_void_p),
        ("window", ctypes.c_ulong),
        ("message_type", ctypes.c_ulong),
        ("format", ctypes.c_int),
        ("data", ctypes.c_long * 5),
    ]


class X11DisplayAndInput:
    """Combined X11 display, window manager (EWMH), screenshot, and XTest input backend."""

    def __init__(self, clipboard: ClipboardManager, keymap: Optional[XkbKeyMapper] = None) -> None:
        self.display_server = "x11"
        self.compositor = "x11"
        self.name = "xtest"
        self._clipboard = clipboard
        self._keymap = keymap or XkbKeyMapper()
        self._x11 = None
        self._xtst = None
        self._dpy = None
        self._root = 0
        self._atoms: Dict[bytes, int] = {}
        self._error_handler_cb = None
        self._held_keys: set[int] = set()
        self._held_buttons: set[int] = set()
        self._screen_cache: Tuple[float, Tuple[List[Dict[str, Any]], Dict[str, int], Dict[str, int]]] = (
            0.0, ([], {"x": 0, "y": 0, "width": 1920, "height": 1080}, {"x": 0, "y": 0, "width": 1920, "height": 1080})
        )
        self.can_screenshot = False
        self.can_input = False
        self.can_failsafe = False
        self.has_window_geometry = True
        self._init_libs()
        atexit.register(self.close)

    @property
    def can_clipboard_paste(self) -> bool:
        return self._clipboard.available

    @property
    def last_cursor(self) -> Dict[str, int]:
        return self.get_cursor()

    def _init_libs(self) -> None:
        x11_path = ctypes.util.find_library("X11") or "libX11.so.6"
        try:
            x11 = ctypes.CDLL(x11_path)
        except OSError as ex:
            log_err(f"libX11 unavailable: {ex}")
            return

        x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
        x11.XOpenDisplay.restype = ctypes.c_void_p
        x11.XCloseDisplay.argtypes = [ctypes.c_void_p]
        x11.XDefaultScreen.argtypes = [ctypes.c_void_p]
        x11.XDefaultScreen.restype = ctypes.c_int
        x11.XRootWindow.argtypes = [ctypes.c_void_p, ctypes.c_int]
        x11.XRootWindow.restype = ctypes.c_ulong
        x11.XDisplayWidth.argtypes = [ctypes.c_void_p, ctypes.c_int]
        x11.XDisplayHeight.argtypes = [ctypes.c_void_p, ctypes.c_int]
        x11.XFlush.argtypes = [ctypes.c_void_p]
        x11.XInternAtom.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
        x11.XInternAtom.restype = ctypes.c_ulong
        x11.XGetWindowProperty.argtypes = [
            ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_long, ctypes.c_long,
            ctypes.c_int, ctypes.c_ulong, ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.c_int),
            ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.c_void_p),
        ]
        x11.XGetWindowProperty.restype = ctypes.c_int
        x11.XFree.argtypes = [ctypes.c_void_p]
        x11.XQueryPointer.argtypes = [
            ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.c_ulong),
            ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_int),
            ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_uint),
        ]
        x11.XQueryPointer.restype = ctypes.c_int
        x11.XGetWindowAttributes.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(_XWindowAttributes)]
        x11.XGetWindowAttributes.restype = ctypes.c_int
        x11.XTranslateCoordinates.argtypes = [
            ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_int, ctypes.c_int,
            ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_ulong),
        ]
        x11.XTranslateCoordinates.restype = ctypes.c_int
        x11.XGetImage.argtypes = [
            ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_int,
            ctypes.c_uint, ctypes.c_uint, ctypes.c_ulong, ctypes.c_int,
        ]
        x11.XGetImage.restype = ctypes.POINTER(_XImage)
        x11.XDestroyImage.argtypes = [ctypes.POINTER(_XImage)]
        x11.XSendEvent.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_long, ctypes.c_void_p]
        x11.XMapRaised.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        x11.XKeysymToKeycode.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        x11.XKeysymToKeycode.restype = ctypes.c_ubyte
        x11.XQueryKeymap.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
        x11.XSetErrorHandler.argtypes = [ctypes.c_void_p]
        x11.XSetErrorHandler.restype = ctypes.c_void_p

        # Install non-fatal Xlib error handler so BadWindow during window close never exits the daemon.
        err_handler_t = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)
        self._error_handler_cb = err_handler_t(lambda _dpy, _ev: 0)
        x11.XSetErrorHandler(self._error_handler_cb)

        dpy = x11.XOpenDisplay(None)
        if not dpy:
            log_err("XOpenDisplay failed.")
            return

        self._x11 = x11
        self._dpy = dpy
        self._screen = x11.XDefaultScreen(dpy)
        self._root = x11.XRootWindow(dpy, self._screen)
        self.can_screenshot = has_pillow()
        self.can_failsafe = True

        xtst_path = ctypes.util.find_library("Xtst") or "libXtst.so.6"
        try:
            xtst = ctypes.CDLL(xtst_path)
            xtst.XTestFakeMotionEvent.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_ulong]
            xtst.XTestFakeButtonEvent.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_int, ctypes.c_ulong]
            xtst.XTestFakeKeyEvent.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_int, ctypes.c_ulong]
            self._xtst = xtst
            self.can_input = True
        except OSError as ex:
            log_err(f"libXtst unavailable: {ex}")

    def close(self) -> None:
        if self._x11 and self._dpy:
            try:
                self._x11.XCloseDisplay(self._dpy)
            except Exception:
                pass
            self._dpy = None

    def _intern_atom(self, atom_name: bytes) -> int:
        cached = self._atoms.get(atom_name)
        if cached is not None:
            return cached
        atom = int(self._x11.XInternAtom(self._dpy, atom_name, 0))
        if atom:
            self._atoms[atom_name] = atom
        return atom

    def _get_prop(self, wid: int, atom_name: bytes, req_type: int = 0) -> Tuple[int, int, bytes]:
        if not self._x11 or not self._dpy:
            return (0, 0, b"")
        atom = self._intern_atom(atom_name)
        actual_type = ctypes.c_ulong()
        actual_fmt = ctypes.c_int()
        nitems = ctypes.c_ulong()
        bytes_after = ctypes.c_ulong()
        prop = ctypes.c_void_p()
        rc = self._x11.XGetWindowProperty(
            self._dpy, wid, atom, 0, 1024 * 64, 0, req_type,
            ctypes.byref(actual_type), ctypes.byref(actual_fmt),
            ctypes.byref(nitems), ctypes.byref(bytes_after), ctypes.byref(prop),
        )
        if rc != 0 or not prop.value:
            return (0, 0, b"")
        try:
            n = int(nitems.value)
            fmt = int(actual_fmt.value)
            if fmt == 8:
                size = n
            elif fmt == 16:
                size = n * 2
            elif fmt == 32:
                size = n * ctypes.sizeof(ctypes.c_long)
            else:
                size = 0
            raw = ctypes.string_at(prop.value, size) if size > 0 else b""
            return (fmt, n, raw)
        finally:
            self._x11.XFree(prop)

    def _get_ulong_list(self, wid: int, atom_name: bytes) -> List[int]:
        fmt, n, raw = self._get_prop(wid, atom_name)
        if fmt != 32 or n <= 0:
            return []
        arr = (ctypes.c_ulong * n).from_buffer_copy(raw)
        return [int(x) for x in arr]

    def _get_window_title(self, wid: int) -> str:
        fmt, _, raw = self._get_prop(wid, b"_NET_WM_NAME")
        if fmt == 8 and raw:
            return raw.decode("utf-8", errors="replace").strip("\x00 ").strip()
        fmt, _, raw = self._get_prop(wid, b"WM_NAME")
        if fmt == 8 and raw:
            return raw.decode("latin-1", errors="replace").strip("\x00 ").strip()
        return ""

    def get_monitors(self, cache_ms: int = 0) -> Tuple[List[Dict[str, Any]], Dict[str, int], Dict[str, int]]:
        now = time.monotonic()
        if cache_ms > 0 and self._screen_cache[1][0] and (now - self._screen_cache[0]) * 1000.0 < cache_ms:
            return self._screen_cache[1]
        if shutil.which("xrandr"):
            res = run_cmd(["xrandr", "--query"], timeout=2.0)
            if res.returncode == 0 and res.stdout:
                monitors, primary, vs = parse_xrandr_output(res.stdout.decode("utf-8", errors="replace"))
                if monitors:
                    parsed = (monitors, primary, vs)
                    self._screen_cache = (now, parsed)
                    return parsed
        w = self._x11.XDisplayWidth(self._dpy, self._screen) if self._x11 and self._dpy else 1920
        h = self._x11.XDisplayHeight(self._dpy, self._screen) if self._x11 and self._dpy else 1080
        mon = [{"index": 0, "name": "default", "primary": True, "x": 0, "y": 0, "width": int(w), "height": int(h)}]
        prim = {"x": 0, "y": 0, "width": int(w), "height": int(h)}
        parsed = (mon, prim, dict(prim))
        self._screen_cache = (now, parsed)
        return parsed

    def get_virtual_screen(self) -> Dict[str, int]:
        return self.get_monitors(cache_ms=2000)[2]

    def get_cursor(self, cache_ms: int = 0) -> Dict[str, int]:
        if not self._x11 or not self._dpy:
            return {"x": 0, "y": 0}
        root_ret = ctypes.c_ulong()
        child_ret = ctypes.c_ulong()
        rx = ctypes.c_int()
        ry = ctypes.c_int()
        wx = ctypes.c_int()
        wy = ctypes.c_int()
        mask = ctypes.c_uint()
        self._x11.XQueryPointer(
            self._dpy, self._root,
            ctypes.byref(root_ret), ctypes.byref(child_ret),
            ctypes.byref(rx), ctypes.byref(ry),
            ctypes.byref(wx), ctypes.byref(wy),
            ctypes.byref(mask),
        )
        return {"x": int(rx.value), "y": int(ry.value)}

    def list_windows(self) -> List[Dict[str, Any]]:
        if not self._x11 or not self._dpy:
            return []
        active_list = self._get_ulong_list(self._root, b"_NET_ACTIVE_WINDOW")
        active_wid = active_list[0] if active_list else 0
        hidden_atom = self._intern_atom(b"_NET_WM_STATE_HIDDEN")
        client_list = self._get_ulong_list(self._root, b"_NET_CLIENT_LIST")

        windows: List[Dict[str, Any]] = []
        for wid in client_list:
            title = self._get_window_title(wid)
            if not title:
                continue
            attrs = _XWindowAttributes()
            if not self._x11.XGetWindowAttributes(self._dpy, wid, ctypes.byref(attrs)):
                continue
            if attrs.width <= 0 or attrs.height <= 0:
                continue
            rx = ctypes.c_int()
            ry = ctypes.c_int()
            child = ctypes.c_ulong()
            self._x11.XTranslateCoordinates(self._dpy, wid, self._root, 0, 0, ctypes.byref(rx), ctypes.byref(ry), ctypes.byref(child))
            pids = self._get_ulong_list(wid, b"_NET_WM_PID")
            pid = pids[0] if pids else 0
            states = self._get_ulong_list(wid, b"_NET_WM_STATE")
            minimized = (hidden_atom in states) or (attrs.map_state != 2)
            windows.append({
                "windowId": f"x11:0x{wid:08x}",
                "title": title,
                "process": get_process_name(pid),
                "pid": pid,
                "x": int(rx.value),
                "y": int(ry.value),
                "width": int(attrs.width),
                "height": int(attrs.height),
                "minimized": bool(minimized),
                "focused": (wid == active_wid),
            })
        return windows

    def focus_window(self, req: Dict[str, Any]) -> Dict[str, Any]:
        windows = self.list_windows()
        target = match_window(windows, req)
        if not target:
            raise RuntimeError("No matching visible window found.")
        wid = int(target["windowId"].split("x11:", 1)[1], 16)
        assert self._x11 and self._dpy

        atom = self._intern_atom(b"_NET_ACTIVE_WINDOW")
        ev = _XClientMessageEvent()
        ev.type = 33  # ClientMessage
        ev.window = wid
        ev.message_type = atom
        ev.format = 32
        ev.data[0] = 2  # pager source indication
        ev.data[1] = 0
        self._x11.XMapRaised(self._dpy, wid)
        # SubstructureRedirectMask | SubstructureNotifyMask
        self._x11.XSendEvent(self._dpy, self._root, 0, (1 << 20) | (1 << 19), ctypes.byref(ev))
        self._x11.XFlush(self._dpy)

        time.sleep(0.06)
        active_list = self._get_ulong_list(self._root, b"_NET_ACTIVE_WINDOW")
        focused = bool(active_list and active_list[0] == wid)
        target["focused"] = focused
        if not focused:
            raise RuntimeError(f"Failed to focus window: {target['title']}")
        return target

    def capture_region_image(self, capture_rect: Dict[str, int]) -> Tuple[Any, Dict[str, int]]:
        from PIL import Image

        cw = int(capture_rect["width"])
        ch = int(capture_rect["height"])
        if cw <= 0 or ch <= 0:
            raise ValueError("Invalid capture rectangle dimensions.")

        vs = self.get_virtual_screen()
        vx = int(vs.get("x", 0))
        vy = int(vs.get("y", 0))
        vw = max(1, int(vs.get("width", 1920)))
        vh = max(1, int(vs.get("height", 1080)))
        if self._x11 and self._dpy:
            dw = int(self._x11.XDisplayWidth(self._dpy, self._screen))
            dh = int(self._x11.XDisplayHeight(self._dpy, self._screen))
            if dw > 0:
                vw = min(vw, dw)
            if dh > 0:
                vh = min(vh, dh)

        cx = int(capture_rect["x"])
        cy = int(capture_rect["y"])
        clamped_l = max(vx, cx)
        clamped_t = max(vy, cy)
        clamped_r = min(vx + vw, cx + cw)
        clamped_b = min(vy + vh, cy + ch)
        if clamped_r <= clamped_l or clamped_b <= clamped_t:
            raise ValueError("Capture region lies outside virtual screen bounds.")

        rw = clamped_r - clamped_l
        rh = clamped_b - clamped_t
        rx = clamped_l - vx
        ry = clamped_t - vy
        clamped_rect = {"x": clamped_l, "y": clamped_t, "width": rw, "height": rh}

        if self._x11 and self._dpy:
            img_ptr = self._x11.XGetImage(self._dpy, self._root, rx, ry, rw, rh, 0xFFFFFFFF, 2)  # ZPixmap
            if img_ptr:
                try:
                    xim = img_ptr.contents
                    nbytes = xim.bytes_per_line * xim.height
                    buf = ctypes.string_at(xim.data, nbytes)
                    im = Image.frombuffer("RGB", (xim.width, xim.height), buf, "raw", "BGRX", xim.bytes_per_line, 1).copy()
                    return im, clamped_rect
                finally:
                    self._x11.XDestroyImage(img_ptr)

        return self.capture_desktop_image(), vs

    def capture_desktop_image(self) -> Any:
        from PIL import Image

        if self._x11 and self._dpy:
            vs = self.get_virtual_screen()
            w, h = int(vs["width"]), int(vs["height"])
            img_ptr = self._x11.XGetImage(self._dpy, self._root, 0, 0, w, h, 0xFFFFFFFF, 2)  # ZPixmap
            if img_ptr:
                try:
                    xim = img_ptr.contents
                    nbytes = xim.bytes_per_line * xim.height
                    buf = ctypes.string_at(xim.data, nbytes)
                    return Image.frombuffer("RGB", (xim.width, xim.height), buf, "raw", "BGRX", xim.bytes_per_line, 1).copy()
                finally:
                    self._x11.XDestroyImage(img_ptr)

        # CLI fallback
        tmp = os.path.join(tempfile.gettempdir(), f"cua-x11-{uuid.uuid4().hex}.png")
        try:
            for cmd in (["scrot", tmp], ["import", "-window", "root", tmp]):
                if shutil.which(cmd[0]):
                    res = run_cmd(cmd, timeout=5.0)
                    if res.returncode == 0 and os.path.exists(tmp):
                        with Image.open(tmp) as im:
                            return im.copy()
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)
        raise RuntimeError("X11 screenshot capture failed.")

    # --- XTest input methods ---

    def _btn_num(self, button: str) -> int:
        b = (button or "left").strip().lower()
        if b == "left":
            return 1
        if b == "middle":
            return 2
        if b == "right":
            return 3
        raise ValueError(f"Unsupported mouse button: {button}")

    def _keysym_to_keycode(self, ks: int) -> int:
        if not self._x11 or not self._dpy:
            return 0
        return int(self._x11.XKeysymToKeycode(self._dpy, ks))

    def move(self, x: int, y: int) -> Dict[str, int]:
        if not self._xtst or not self._dpy:
            raise RuntimeError("libXtst unavailable for X11 mouse_move.")
        self._xtst.XTestFakeMotionEvent(self._dpy, -1, int(x), int(y), 0)
        self._x11.XFlush(self._dpy)
        return {"x": int(x), "y": int(y)}

    def _x_button_event(self, btn: int, down: bool) -> None:
        self._xtst.XTestFakeButtonEvent(self._dpy, btn, 1 if down else 0, 0)
        self._x11.XFlush(self._dpy)
        if down:
            self._held_buttons.add(btn)
        else:
            self._held_buttons.discard(btn)

    def _x_key_event(self, kc: int, down: bool) -> None:
        self._xtst.XTestFakeKeyEvent(self._dpy, kc, 1 if down else 0, 0)
        self._x11.XFlush(self._dpy)
        if down:
            self._held_keys.add(kc)
        else:
            self._held_keys.discard(kc)

    def mouse_down(self, button: str = "left", x: Optional[int] = None, y: Optional[int] = None) -> Dict[str, Any]:
        if x is not None and y is not None:
            self.move(int(x), int(y))
            time.sleep(0.01)
        self._x_button_event(self._btn_num(button), True)
        cur = self.get_cursor()
        return {"button": button, "action": "down", "x": cur["x"], "y": cur["y"]}

    def mouse_up(self, button: str = "left", x: Optional[int] = None, y: Optional[int] = None) -> Dict[str, Any]:
        if x is not None and y is not None:
            self.move(int(x), int(y))
            time.sleep(0.01)
        self._x_button_event(self._btn_num(button), False)
        cur = self.get_cursor()
        return {"button": button, "action": "up", "x": cur["x"], "y": cur["y"]}

    def click(
        self,
        button: str = "left",
        clicks: int = 1,
        x: Optional[int] = None,
        y: Optional[int] = None,
        modifiers: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        clicks = clamp(int(clicks), 1, 3)
        if x is not None and y is not None:
            self.move(int(x), int(y))
            time.sleep(0.015)
        mod_kcs = [self._keysym_to_keycode(key_name_to_keysym(m) or 0) for m in (modifiers or [])]
        mod_kcs = [kc for kc in mod_kcs if kc]
        btn = self._btn_num(button)
        try:
            for kc in mod_kcs:
                self._xtst.XTestFakeKeyEvent(self._dpy, kc, 1, 0)
            self._x11.XFlush(self._dpy)
            for c in range(clicks):
                self._xtst.XTestFakeButtonEvent(self._dpy, btn, 1, 0)
                self._x11.XFlush(self._dpy)
                time.sleep(0.015)
                self._xtst.XTestFakeButtonEvent(self._dpy, btn, 0, 0)
                self._x11.XFlush(self._dpy)
                if c < clicks - 1:
                    time.sleep(0.06)
        finally:
            for kc in reversed(mod_kcs):
                self._xtst.XTestFakeKeyEvent(self._dpy, kc, 0, 0)
            self._x11.XFlush(self._dpy)
        cur = self.get_cursor()
        return {"button": button, "clicks": clicks, "x": cur["x"], "y": cur["y"]}

    def drag(
        self,
        from_x: int,
        from_y: int,
        to_x: int,
        to_y: int,
        button: str = "left",
        steps: int = 15,
        duration_ms: int = 300,
        modifiers: Optional[List[str]] = None,
        check_failsafe: Optional[Callable[[], None]] = None,
    ) -> Dict[str, Any]:
        steps = clamp(int(steps), 1, 200)
        duration_ms = clamp(int(duration_ms), 0, 5000)
        step_sleep = (duration_ms / 1000.0) / steps if steps > 0 else 0.0
        btn = self._btn_num(button)
        mod_kcs = [self._keysym_to_keycode(key_name_to_keysym(m) or 0) for m in (modifiers or [])]
        mod_kcs = [kc for kc in mod_kcs if kc]
        pressed = False
        try:
            self.move(int(from_x), int(from_y))
            for kc in mod_kcs:
                self._xtst.XTestFakeKeyEvent(self._dpy, kc, 1, 0)
            self._xtst.XTestFakeButtonEvent(self._dpy, btn, 1, 0)
            self._x11.XFlush(self._dpy)
            pressed = True
            for s in range(1, steps + 1):
                if check_failsafe:
                    check_failsafe()
                t = s / steps
                self.move(round(from_x + (to_x - from_x) * t), round(from_y + (to_y - from_y) * t))
                if step_sleep > 0:
                    time.sleep(step_sleep)
        finally:
            if pressed:
                self._xtst.XTestFakeButtonEvent(self._dpy, btn, 0, 0)
            for kc in reversed(mod_kcs):
                self._xtst.XTestFakeKeyEvent(self._dpy, kc, 0, 0)
            self._x11.XFlush(self._dpy)
        return {"from": {"x": int(from_x), "y": int(from_y)}, "to": {"x": int(to_x), "y": int(to_y)}, "button": button, "steps": steps}

    def scroll(self, delta: int, horizontal: bool = False, x: Optional[int] = None, y: Optional[int] = None) -> Dict[str, Any]:
        if x is not None and y is not None:
            self.move(int(x), int(y))
            time.sleep(0.01)
        d = clamp(int(delta), -100, 100)
        btn = (6 if d < 0 else 7) if horizontal else (4 if d > 0 else 5)
        for _ in range(abs(d)):
            self._x_button_event(btn, True)
            self._x_button_event(btn, False)
        cur = self.get_cursor()
        return {"delta": d, "horizontal": bool(horizontal), "x": cur["x"], "y": cur["y"]}

    def press_key(self, keys: Any, repeat: int = 1, hold_ms: int = 15, check_failsafe: Optional[Callable[[], None]] = None) -> Dict[str, Any]:
        tokens = parse_key_spec(keys)
        kcs = []
        for tok in tokens:
            ks = key_name_to_keysym(tok)
            kc = self._keysym_to_keycode(ks) if ks else 0
            if not kc:
                raise ValueError(f"Unknown X11 key: {tok}")
            kcs.append(kc)
        repeat = clamp(int(repeat), 1, 50)
        hold_ms = clamp(int(hold_ms), 10, 5000)
        for r in range(repeat):
            if check_failsafe:
                check_failsafe()
            try:
                for kc in kcs:
                    self._xtst.XTestFakeKeyEvent(self._dpy, kc, 1, 0)
                    self._x11.XFlush(self._dpy)
                    time.sleep(0.008)
                time.sleep(hold_ms / 1000.0)
            finally:
                for kc in reversed(kcs):
                    self._xtst.XTestFakeKeyEvent(self._dpy, kc, 0, 0)
                self._x11.XFlush(self._dpy)
            if r < repeat - 1:
                time.sleep(0.035)
        return {"keyCount": len(kcs), "repeat": repeat, "holdMs": hold_ms}

    def type_text(
        self,
        text: str,
        interval_ms: int = 5,
        press_enter: bool = False,
        mode: str = "auto",
        check_failsafe: Optional[Callable[[], None]] = None,
    ) -> Dict[str, Any]:
        interval_ms = clamp(int(interval_ms), 0, 500)
        mode = str(mode or "auto").strip().lower()
        if mode == "paste":
            prev = self._clipboard.get_text()
            if not self._clipboard.set_text(text):
                raise RuntimeError("Failed to set clipboard contents.")
            time.sleep(0.03)
            try:
                self.press_key(["ctrl", "v"])
                time.sleep(get_paste_restore_delay_s())
            finally:
                if prev is not None and self._clipboard.get_text() == text:
                    self._clipboard.set_text(prev)
            if press_enter:
                self.press_key(["enter"])
            return {"typedLength": len(text), "pressEnter": bool(press_enter), "mode": mode}

        self._keymap.maybe_refresh_layout()
        typed_count = 0
        delay_s = interval_ms / 1000.0
        unmapped_buf: List[str] = []

        def _flush_unmapped() -> None:
            nonlocal typed_count
            if not unmapped_buf:
                return
            chunk = "".join(unmapped_buf)
            unmapped_buf.clear()
            if self._clipboard.available:
                prev = self._clipboard.get_text()
                if not self._clipboard.set_text(chunk):
                    raise RuntimeError("Failed to set clipboard contents.")
                time.sleep(0.02)
                try:
                    self.press_key(["ctrl", "v"])
                    time.sleep(get_paste_restore_delay_s())
                finally:
                    if prev is not None and self._clipboard.get_text() == chunk:
                        self._clipboard.set_text(prev)
                typed_count += len(chunk)
            else:
                log_err(f"Skipping {len(chunk)} unmapped character(s) (no clipboard helper available)")

        for i, ch in enumerate(text):
            if check_failsafe:
                try:
                    check_failsafe()
                except Exception as ex:
                    raise RuntimeError(f"{ex} (typed {typed_count}/{len(text)} characters before abort)")
            if ch == "\r":
                _flush_unmapped()
                if i + 1 < len(text) and text[i + 1] == "\n":
                    continue
                self.press_key(["enter"])
                typed_count += 1
                if delay_s > 0:
                    time.sleep(delay_s)
                continue
            if ord(ch) < 0x20 or ord(ch) == 0x7F:
                if ch not in ("\n", "\t"):
                    continue
            # Prefer layout-aware XkbKeyMapper (X11 keycode = evdev + 8) so Shift & AltGr work.
            mapped = self._keymap.char_to_evdev(ch)
            if mapped is not None:
                _flush_unmapped()
                ev_kc, mod_ev_kcs = mapped
                x_kc = ev_kc + 8
                mod_x_kcs = [m + 8 for m in mod_ev_kcs]
                try:
                    for mkc in mod_x_kcs:
                        self._x_key_event(mkc, True)
                    self._x_key_event(x_kc, True)
                    time.sleep(0.002)
                    self._x_key_event(x_kc, False)
                finally:
                    for mkc in reversed(mod_x_kcs):
                        self._x_key_event(mkc, False)
                if delay_s > 0:
                    time.sleep(delay_s)
                typed_count += 1
            else:
                unmapped_buf.append(ch)
        _flush_unmapped()
        if press_enter:
            self.press_key(["enter"])
        return {"typedLength": len(text), "pressEnter": bool(press_enter), "mode": mode}

    def release_all(self) -> Dict[str, Any]:
        released_keys: List[int] = []
        released_buttons: List[str] = []
        if not self._x11 or not self._xtst or not self._dpy:
            return {"released": True, "releasedKeys": [], "releasedButtons": []}
        # Release any keys/buttons tracked as held by this daemon.
        for kc in list(self._held_keys):
            try:
                self._x_key_event(kc, False)
                released_keys.append(kc)
            except Exception:
                self._held_keys.discard(kc)
        rev_btn = {1: "left", 2: "middle", 3: "right"}
        for btn in list(self._held_buttons):
            try:
                self._x_button_event(btn, False)
                released_buttons.append(rev_btn.get(btn, str(btn)))
            except Exception:
                self._held_buttons.discard(btn)
        # Query OS-level pressed keys across all 256 keycodes (handles post-timeout restart).
        keymap = ctypes.create_string_buffer(32)
        self._x11.XQueryKeymap(self._dpy, keymap)
        raw = keymap.raw
        for kc in range(8, 256):
            if raw[kc >> 3] & (1 << (kc & 7)):
                self._xtst.XTestFakeKeyEvent(self._dpy, kc, 0, 0)
                if kc not in released_keys:
                    released_keys.append(kc)
        # Query OS-level pressed mouse buttons via XQueryPointer mask.
        root_ret = ctypes.c_ulong()
        child_ret = ctypes.c_ulong()
        rx = ctypes.c_int()
        ry = ctypes.c_int()
        wx = ctypes.c_int()
        wy = ctypes.c_int()
        mask = ctypes.c_uint()
        if self._x11.XQueryPointer(
            self._dpy, self._root,
            ctypes.byref(root_ret), ctypes.byref(child_ret),
            ctypes.byref(rx), ctypes.byref(ry),
            ctypes.byref(wx), ctypes.byref(wy),
            ctypes.byref(mask),
        ):
            mval = int(mask.value)
            for bit, btn, name in ((1 << 8, 1, "left"), (1 << 9, 2, "middle"), (1 << 10, 3, "right")):
                if mval & bit:
                    self._xtst.XTestFakeButtonEvent(self._dpy, btn, 0, 0)
                    if name not in released_buttons:
                        released_buttons.append(name)
        self._x11.XFlush(self._dpy)
        return {"released": True, "releasedKeys": released_keys, "releasedButtons": released_buttons}
