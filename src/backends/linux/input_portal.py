"""Wayland fallback input backend via xdg-desktop-portal RemoteDesktop (D-Bus).

Used automatically on Wayland systems where /dev/uinput is not writable (e.g. fresh
GNOME/Fedora/Ubuntu installations). Caches restore_token with 0600 permissions so the
user only grants permission once.
"""

from __future__ import annotations

import atexit
import os
import threading
import time
import uuid
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from .common import ClipboardManager, clamp, log_err, parse_key_spec, predict_portal_request_path
from .keymap import KEY_ENTER, KEY_LEFTCTRL, KEY_V, XkbKeyMapper, char_to_keysym, key_name_to_keysym


PORTAL_BUS = "org.freedesktop.portal.Desktop"
PORTAL_PATH = "/org/freedesktop/portal/desktop"
PORTAL_RD = "org.freedesktop.portal.RemoteDesktop"
PORTAL_SC = "org.freedesktop.portal.ScreenCast"
PORTAL_REQ = "org.freedesktop.portal.Request"

BTN_LEFT = 272
BTN_RIGHT = 273
BTN_MIDDLE = 274
BUTTON_MAP = {"left": BTN_LEFT, "right": BTN_RIGHT, "middle": BTN_MIDDLE}


def is_portal_remote_desktop_available() -> bool:
    try:
        from gi.repository import Gio, GLib

        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        res = bus.call_sync(
            PORTAL_BUS,
            PORTAL_PATH,
            "org.freedesktop.DBus.Properties",
            "Get",
            GLib.Variant("(ss)", (PORTAL_RD, "AvailableDeviceTypes")),
            GLib.VariantType("(v)"),
            Gio.DBusCallFlags.NONE,
            1000,
            None,
        )
        return int(res.unpack()[0]) > 0
    except Exception:
        return False


class PortalInputBackend:
    """xdg-desktop-portal RemoteDesktop input backend for restricted Wayland hosts."""

    def __init__(
        self,
        get_virtual_screen: Callable[[], Dict[str, int]],
        keymap: XkbKeyMapper,
        clipboard: ClipboardManager,
    ) -> None:
        self.name = "portal"
        self._get_virtual_screen = get_virtual_screen
        self._keymap = keymap
        self._clipboard = clipboard
        self._bus = None
        self._session_path: Optional[str] = None
        self._stream_node_id: Optional[int] = None
        self._held_keys: Set[int] = set()
        self._held_keysyms: Set[int] = set()
        self._held_buttons: Set[str] = set()
        self._last_cursor: Tuple[int, int] = (0, 0)
        self._token_path = os.path.expanduser("~/.cache/fast-computer-use-mcp/portal-token")
        atexit.register(self.close)

    @property
    def can_clipboard_paste(self) -> bool:
        return self._clipboard.available

    @property
    def last_cursor(self) -> Dict[str, int]:
        return {"x": self._last_cursor[0], "y": self._last_cursor[1]}

    def _load_token(self) -> Optional[str]:
        try:
            with open(self._token_path, "r", encoding="utf-8") as f:
                tok = f.read().strip()
                return tok or None
        except OSError:
            return None

    def _save_token(self, token: str) -> None:
        try:
            os.makedirs(os.path.dirname(self._token_path), exist_ok=True)
            fd = os.open(self._token_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(token.strip())
        except OSError as ex:
            log_err(f"Could not save portal restore_token: {ex}")

    def _portal_request(self, iface: str, method: str, args_variant: Any, handle_token: str, timeout_s: float = 60.0) -> Tuple[int, Dict[str, Any]]:
        from gi.repository import Gio, GLib

        assert self._bus is not None
        predicted_path = predict_portal_request_path(self._bus.get_unique_name(), handle_token)
        done = threading.Event()
        holder: Dict[str, Any] = {"code": 2, "results": {}}

        def _on_response(_conn, _sender, _path, _iface, _sig, params):
            code, results = params.unpack()
            holder["code"] = int(code)
            holder["results"] = dict(results)
            done.set()

        # Subscribe BEFORE calling the portal method to eliminate Response signal race.
        sub_id = self._bus.signal_subscribe(
            PORTAL_BUS,
            PORTAL_REQ,
            "Response",
            predicted_path,
            None,
            Gio.DBusSignalFlags.NONE,
            _on_response,
        )
        try:
            res_var = self._bus.call_sync(
                PORTAL_BUS,
                PORTAL_PATH,
                iface,
                method,
                args_variant,
                GLib.VariantType("(o)"),
                Gio.DBusCallFlags.NONE,
                5000,
                None,
            )
            req_path = res_var.unpack()[0]
            if req_path != predicted_path:
                self._bus.signal_unsubscribe(sub_id)
                sub_id = self._bus.signal_subscribe(
                    PORTAL_BUS,
                    PORTAL_REQ,
                    "Response",
                    req_path,
                    None,
                    Gio.DBusSignalFlags.NONE,
                    _on_response,
                )
            ctx = GLib.MainContext.default()
            deadline = time.monotonic() + timeout_s
            while not done.is_set() and time.monotonic() < deadline:
                ctx.iteration(False)
                if not done.is_set():
                    time.sleep(0.01)
            if not done.is_set():
                raise TimeoutError(f"Portal request {iface}.{method} timed out.")
            return holder["code"], holder["results"]
        finally:
            self._bus.signal_unsubscribe(sub_id)

    def _ensure_session(self) -> None:
        if self._session_path is not None:
            return
        from gi.repository import Gio, GLib

        self._bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        tok = uuid.uuid4().hex
        sess_tok = f"cua_{uuid.uuid4().hex[:12]}"
        code, results = self._portal_request(
            PORTAL_RD,
            "CreateSession",
            GLib.Variant("(a{sv})", ({
                "handle_token": GLib.Variant("s", tok),
                "session_handle_token": GLib.Variant("s", sess_tok),
            },)),
            handle_token=tok,
        )
        if code != 0 or "session_handle" not in results:
            raise RuntimeError("xdg-desktop-portal RemoteDesktop CreateSession denied or failed.")
        session_path = str(results["session_handle"])

        sel_tok = uuid.uuid4().hex
        sel_opts: Dict[str, Any] = {
            "handle_token": GLib.Variant("s", sel_tok),
            "types": GLib.Variant("u", 3),  # keyboard (1) | pointer (2)
            "persist_mode": GLib.Variant("u", 2),  # persist until revoked
        }
        saved_token = self._load_token()
        if saved_token:
            sel_opts["restore_token"] = GLib.Variant("s", saved_token)

        code, _ = self._portal_request(
            PORTAL_RD,
            "SelectDevices",
            GLib.Variant("(oa{sv})", (session_path, sel_opts)),
            handle_token=sel_tok,
        )
        if code != 0:
            raise RuntimeError("xdg-desktop-portal RemoteDesktop SelectDevices failed.")

        # Request ScreenCast monitor source so NotifyPointerMotionAbsolute has a stream id.
        try:
            sc_tok = uuid.uuid4().hex
            self._portal_request(
                PORTAL_SC,
                "SelectSources",
                GLib.Variant("(oa{sv})", (session_path, {
                    "handle_token": GLib.Variant("s", sc_tok),
                    "types": GLib.Variant("u", 1),  # monitor
                    "multiple": GLib.Variant("b", False),
                })),
                handle_token=sc_tok,
                timeout_s=10.0,
            )
        except Exception as ex:
            log_err(f"ScreenCast SelectSources optional step failed: {ex}")

        start_tok = uuid.uuid4().hex
        code, start_res = self._portal_request(
            PORTAL_RD,
            "Start",
            GLib.Variant("(osa{sv})", (session_path, "", {
                "handle_token": GLib.Variant("s", start_tok),
            })),
            handle_token=start_tok,
            timeout_s=120.0,
        )
        if code != 0:
            raise RuntimeError("xdg-desktop-portal RemoteDesktop permission denied or cancelled.")
        if "restore_token" in start_res:
            self._save_token(str(start_res["restore_token"]))
        streams = start_res.get("streams")
        if streams and isinstance(streams, list):
            self._stream_node_id = int(streams[0][0])
        self._session_path = session_path

    def close(self) -> None:
        if self._bus and self._session_path:
            try:
                self.release_all()
            except Exception:
                pass
            try:
                from gi.repository import Gio

                self._bus.call_sync(
                    PORTAL_BUS,
                    self._session_path,
                    "org.freedesktop.portal.Session",
                    "Close",
                    None,
                    None,
                    Gio.DBusCallFlags.NONE,
                    1000,
                    None,
                )
            except Exception:
                pass
        self._session_path = None

    def _call_rd(self, method: str, variant: Any) -> None:
        from gi.repository import Gio

        self._ensure_session()
        assert self._bus is not None
        self._bus.call_sync(
            PORTAL_BUS,
            PORTAL_PATH,
            PORTAL_RD,
            method,
            variant,
            None,
            Gio.DBusCallFlags.NONE,
            2000,
            None,
        )

    def move(self, x: int, y: int) -> Dict[str, int]:
        from gi.repository import GLib

        self._ensure_session()
        if self._stream_node_id is not None:
            vs = self._get_virtual_screen()
            rx = float(x - int(vs.get("x", 0)))
            ry = float(y - int(vs.get("y", 0)))
            self._call_rd(
                "NotifyPointerMotionAbsolute",
                GLib.Variant("(oa{sv}udd)", (self._session_path, {}, self._stream_node_id, rx, ry)),
            )
        else:
            dx = float(x - self._last_cursor[0])
            dy = float(y - self._last_cursor[1])
            self._call_rd(
                "NotifyPointerMotion",
                GLib.Variant("(oa{sv}dd)", (self._session_path, {}, dx, dy)),
            )
        self._last_cursor = (int(x), int(y))
        return {"x": int(x), "y": int(y)}

    def _send_button(self, button: str, down: bool) -> None:
        from gi.repository import GLib

        b = (button or "left").strip().lower()
        if b not in BUTTON_MAP:
            raise ValueError(f"Unsupported mouse button: {button}")
        self._call_rd(
            "NotifyPointerButton",
            GLib.Variant("(oa{sv}iu)", (self._session_path, {}, BUTTON_MAP[b], 1 if down else 0)),
        )
        if down:
            self._held_buttons.add(b)
        else:
            self._held_buttons.discard(b)

    def _send_keycode(self, kc: int, down: bool) -> None:
        from gi.repository import GLib

        self._call_rd(
            "NotifyKeyboardKeycode",
            GLib.Variant("(oa{sv}iu)", (self._session_path, {}, int(kc), 1 if down else 0)),
        )
        if down:
            self._held_keys.add(int(kc))
        else:
            self._held_keys.discard(int(kc))

    def _send_keysym(self, ks: int, down: bool) -> None:
        from gi.repository import GLib

        self._call_rd(
            "NotifyKeyboardKeysym",
            GLib.Variant("(oa{sv}iu)", (self._session_path, {}, int(ks), 1 if down else 0)),
        )
        if down:
            self._held_keysyms.add(int(ks))
        else:
            self._held_keysyms.discard(int(ks))

    def mouse_down(self, button: str = "left", x: Optional[int] = None, y: Optional[int] = None) -> Dict[str, Any]:
        if x is not None and y is not None:
            self.move(int(x), int(y))
            time.sleep(0.01)
        self._send_button(button, True)
        return {"button": button, "action": "down", "x": self._last_cursor[0], "y": self._last_cursor[1]}

    def mouse_up(self, button: str = "left", x: Optional[int] = None, y: Optional[int] = None) -> Dict[str, Any]:
        if x is not None and y is not None:
            self.move(int(x), int(y))
            time.sleep(0.01)
        self._send_button(button, False)
        return {"button": button, "action": "up", "x": self._last_cursor[0], "y": self._last_cursor[1]}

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
        mod_codes = self._resolve_key_codes(modifiers)
        try:
            for kc in mod_codes:
                self._send_keycode(kc, True)
            for c in range(clicks):
                self._send_button(button, True)
                time.sleep(0.015)
                self._send_button(button, False)
                if c < clicks - 1:
                    time.sleep(0.06)
        finally:
            for kc in reversed(mod_codes):
                self._send_keycode(kc, False)
        return {"button": button, "clicks": clicks, "x": self._last_cursor[0], "y": self._last_cursor[1]}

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
        mod_codes = self._resolve_key_codes(modifiers)
        pressed = False
        try:
            self.move(int(from_x), int(from_y))
            time.sleep(0.015)
            for kc in mod_codes:
                self._send_keycode(kc, True)
            self._send_button(button, True)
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
                self._send_button(button, False)
            for kc in reversed(mod_codes):
                self._send_keycode(kc, False)
        return {
            "from": {"x": int(from_x), "y": int(from_y)},
            "to": {"x": int(to_x), "y": int(to_y)},
            "button": button,
            "steps": steps,
        }

    def scroll(
        self,
        delta: int,
        horizontal: bool = False,
        x: Optional[int] = None,
        y: Optional[int] = None,
    ) -> Dict[str, Any]:
        from gi.repository import GLib

        if x is not None and y is not None:
            self.move(int(x), int(y))
            time.sleep(0.01)
        d = int(delta)
        axis = 1 if horizontal else 0
        # Portal discrete axis: negative vertical scrolls up, positive scrolls down (opposite of protocol delta).
        steps = d if horizontal else -d
        if steps != 0:
            self._call_rd(
                "NotifyPointerAxisDiscrete",
                GLib.Variant("(oa{sv}ui)", (self._session_path, {}, axis, steps)),
            )
        return {"delta": d, "horizontal": bool(horizontal), "x": self._last_cursor[0], "y": self._last_cursor[1]}

    def _resolve_key_codes(self, keys: Any) -> List[int]:
        if not keys:
            return []
        tokens = parse_key_spec(keys)
        codes: List[int] = []
        for tok in tokens:
            kc = self._keymap.key_name_to_evdev(tok)
            if kc is None:
                ks = key_name_to_keysym(tok)
                if ks is None:
                    raise ValueError(f"Unknown key name: {tok}")
                raise ValueError(f"Key '{tok}' has no evdev mapping for portal combo.")
            codes.append(kc)
        return codes

    def press_key(
        self,
        keys: Any,
        repeat: int = 1,
        hold_ms: int = 15,
        check_failsafe: Optional[Callable[[], None]] = None,
    ) -> Dict[str, Any]:
        codes = self._resolve_key_codes(keys)
        if not codes:
            raise ValueError("No valid keys provided.")
        repeat = clamp(int(repeat), 1, 50)
        hold_ms = clamp(int(hold_ms), 10, 5000)
        for r in range(repeat):
            if check_failsafe:
                check_failsafe()
            try:
                for i, kc in enumerate(codes):
                    self._send_keycode(kc, True)
                    if len(codes) > 1 and i < len(codes) - 1:
                        time.sleep(0.01)
                time.sleep(hold_ms / 1000.0)
            finally:
                for i in range(len(codes) - 1, -1, -1):
                    self._send_keycode(codes[i], False)
            if r < repeat - 1:
                time.sleep(0.035)
        return {"keyCount": len(codes), "repeat": repeat, "holdMs": hold_ms}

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
        if mode not in ("auto", "keys", "unicode", "paste"):
            mode = "auto"

        if mode == "paste":
            if not self._clipboard.available:
                raise RuntimeError("Clipboard paste unavailable on this system.")
            prev = self._clipboard.get_text()
            if not self._clipboard.set_text(text):
                raise RuntimeError("Failed to set clipboard contents.")
            time.sleep(0.03)
            try:
                self._send_keycode(KEY_LEFTCTRL, True)
                self._send_keycode(KEY_V, True)
                time.sleep(0.015)
                self._send_keycode(KEY_V, False)
                self._send_keycode(KEY_LEFTCTRL, False)
                time.sleep(0.06)
            finally:
                if prev is not None:
                    self._clipboard.set_text(prev)
            if press_enter:
                self._send_keycode(KEY_ENTER, True)
                self._send_keycode(KEY_ENTER, False)
            return {"typedLength": len(text), "pressEnter": bool(press_enter), "mode": mode}

        typed_count = 0
        delay_s = interval_ms / 1000.0
        for i, ch in enumerate(text):
            if check_failsafe:
                try:
                    check_failsafe()
                except Exception as ex:
                    raise RuntimeError(f"{ex} (typed {typed_count}/{len(text)} characters before abort)")
            if ch == "\r" and i + 1 < len(text) and text[i + 1] == "\n":
                continue
            ks = char_to_keysym(ch)
            self._send_keysym(ks, True)
            time.sleep(0.002)
            self._send_keysym(ks, False)
            if delay_s > 0:
                time.sleep(delay_s)
            typed_count += 1

        if press_enter:
            time.sleep(0.015)
            self._send_keycode(KEY_ENTER, True)
            time.sleep(0.002)
            self._send_keycode(KEY_ENTER, False)

        return {"typedLength": len(text), "pressEnter": bool(press_enter), "mode": mode}

    def release_all(self) -> Dict[str, Any]:
        rk: List[int] = []
        rb: List[str] = []
        for kc in list(self._held_keys):
            try:
                self._send_keycode(kc, False)
                rk.append(kc)
            except Exception:
                self._held_keys.discard(kc)
        for ks in list(self._held_keysyms):
            try:
                self._send_keysym(ks, False)
                rk.append(ks)
            except Exception:
                self._held_keysyms.discard(ks)
        for b in list(self._held_buttons):
            try:
                self._send_button(b, False)
                rb.append(b)
            except Exception:
                self._held_buttons.discard(b)
        return {"released": True, "releasedKeys": rk, "releasedButtons": rb}
