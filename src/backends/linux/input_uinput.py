"""Pure-stdlib Linux /dev/uinput input backend (zero popups on Wayland & X11).

Creates three separate persistent virtual devices lazily on first input event:
  1. cua-abs-pointer  (EV_ABS ABS_X/ABS_Y + buttons)
  2. cua-rel-mouse    (EV_REL REL_X/REL_Y/REL_WHEEL/REL_HWHEEL + buttons)
  3. cua-keyboard     (EV_KEY 1..248)
"""

from __future__ import annotations

import atexit
import fcntl
import os
import struct
import time
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from .common import ClipboardManager, clamp, log_err, parse_key_spec, scale_to_uinput_abs
from .keymap import KEY_ENTER, KEY_LEFTCTRL, KEY_LEFTSHIFT, KEY_V, XkbKeyMapper


# Linux uinput ioctl constants (x86_64 / generic Linux ABI)
_IOC_NRBITS = 8
_IOC_TYPEBITS = 8
_IOC_SIZEBITS = 14
_IOC_NRSHIFT = 0
_IOC_TYPESHIFT = _IOC_NRSHIFT + _IOC_NRBITS
_IOC_SIZESHIFT = _IOC_TYPESHIFT + _IOC_TYPEBITS
_IOC_DIRSHIFT = _IOC_SIZESHIFT + _IOC_SIZEBITS
_IOC_WRITE = 1


def _ioc(direction: int, ioc_type: int, nr: int, size: int) -> int:
    return (
        (direction << _IOC_DIRSHIFT)
        | (ioc_type << _IOC_TYPESHIFT)
        | (nr << _IOC_NRSHIFT)
        | (size << _IOC_SIZESHIFT)
    )


def _iow(ioc_type: str, nr: int, size: int) -> int:
    return _ioc(_IOC_WRITE, ord(ioc_type), nr, size)


def _io(ioc_type: str, nr: int) -> int:
    return _ioc(0, ord(ioc_type), nr, 0)


UI_SET_EVBIT = _iow("U", 100, 4)
UI_SET_KEYBIT = _iow("U", 101, 4)
UI_SET_RELBIT = _iow("U", 102, 4)
UI_SET_ABSBIT = _iow("U", 103, 4)
UI_DEV_CREATE = _io("U", 1)
UI_DEV_DESTROY = _io("U", 2)
UI_ABS_SETUP = _iow("U", 4, 28)  # struct uinput_abs_setup = __u16 code + 2 pad + struct input_absinfo (6 * s32)

# Event types
EV_SYN = 0x00
EV_KEY = 0x01
EV_REL = 0x02
EV_ABS = 0x03

SYN_REPORT = 0

# Relative axes
REL_X = 0x00
REL_Y = 0x01
REL_HWHEEL = 0x06
REL_WHEEL = 0x08

# Absolute axes
ABS_X = 0x00
ABS_Y = 0x01

# Mouse buttons
BTN_LEFT = 0x110
BTN_RIGHT = 0x111
BTN_MIDDLE = 0x112

BUS_USB = 0x03

BUTTON_MAP: Dict[str, int] = {
    "left": BTN_LEFT,
    "right": BTN_RIGHT,
    "middle": BTN_MIDDLE,
}

# struct input_event on 64-bit Linux: timeval (16 bytes) + type (u16) + code (u16) + value (s32)
# Use platform 'llHHi' or 'qqHHi' — on 64-bit Linux timeval is two 64-bit ints, on 32-bit two 32-bit ints.
_EVENT_FMT = "qqHHi" if struct.calcsize("l") == 8 else "iiHHi"
_EVENT_STRUCT = struct.Struct(_EVENT_FMT)

# Legacy uinput_user_dev (1116 bytes) for maximum kernel compatibility
_ABS_MAX = 64
_UINPUT_USER_DEV_FMT = f"80sHHHHI{4 * _ABS_MAX}i"


def is_uinput_writable() -> bool:
    return os.path.exists("/dev/uinput") and os.access("/dev/uinput", os.W_OK)


def _pack_event(ev_type: int, code: int, value: int) -> bytes:
    return _EVENT_STRUCT.pack(0, 0, ev_type, code, value)


def _emit(fd: int, events: List[Tuple[int, int, int]]) -> None:
    payload = b"".join(_pack_event(t, c, v) for t, c, v in events)
    payload += _pack_event(EV_SYN, SYN_REPORT, 0)
    os.write(fd, payload)


class UinputInputBackend:
    """Persistent /dev/uinput backend supporting Wayland and X11 without popups."""

    def __init__(
        self,
        get_virtual_screen: Callable[[], Dict[str, int]],
        keymap: XkbKeyMapper,
        clipboard: ClipboardManager,
    ) -> None:
        self.name = "uinput"
        self._get_virtual_screen = get_virtual_screen
        self._keymap = keymap
        self._clipboard = clipboard
        self._abs_fd: Optional[int] = None
        self._rel_fd: Optional[int] = None
        self._kbd_fd: Optional[int] = None
        self._held_keys: Set[int] = set()
        self._held_buttons: Set[str] = set()
        self._last_cursor: Tuple[int, int] = (0, 0)
        atexit.register(self.close)

    @property
    def can_clipboard_paste(self) -> bool:
        return self._clipboard.available

    @property
    def last_cursor(self) -> Dict[str, int]:
        return {"x": self._last_cursor[0], "y": self._last_cursor[1]}

    def _create_user_dev(self, fd: int, name: str, abs_max: Optional[Dict[int, int]] = None) -> None:
        absmax = [0] * _ABS_MAX
        absmin = [0] * _ABS_MAX
        absfuzz = [0] * _ABS_MAX
        absflat = [0] * _ABS_MAX
        if abs_max:
            for code, maximum in abs_max.items():
                absmax[code] = maximum
                absmin[code] = 0
                try:
                    setup = struct.pack("Hxxiiiiii", code, 0, 0, maximum, 0, 0, 0)
                    fcntl.ioctl(fd, UI_ABS_SETUP, setup)
                except OSError:
                    pass
        dev = struct.pack(
            _UINPUT_USER_DEV_FMT,
            name.encode("utf-8")[:79],
            BUS_USB,
            0x1234,
            0x5678,
            1,
            0,
            *(absmax + absmin + absfuzz + absflat),
        )
        os.write(fd, dev)
        fcntl.ioctl(fd, UI_DEV_CREATE)

    def _ensure_devices(self) -> None:
        if self._abs_fd is not None and self._rel_fd is not None and self._kbd_fd is not None:
            return
        try:
            # 1. Absolute pointer (tablet-style) for accurate pixel positioning
            abs_fd = os.open("/dev/uinput", os.O_WRONLY | os.O_NONBLOCK)
            fcntl.ioctl(abs_fd, UI_SET_EVBIT, EV_SYN)
            fcntl.ioctl(abs_fd, UI_SET_EVBIT, EV_KEY)
            fcntl.ioctl(abs_fd, UI_SET_EVBIT, EV_ABS)
            for btn in (BTN_LEFT, BTN_RIGHT, BTN_MIDDLE):
                fcntl.ioctl(abs_fd, UI_SET_KEYBIT, btn)
            fcntl.ioctl(abs_fd, UI_SET_ABSBIT, ABS_X)
            fcntl.ioctl(abs_fd, UI_SET_ABSBIT, ABS_Y)
            self._create_user_dev(abs_fd, "cua-abs-pointer", {ABS_X: 32767, ABS_Y: 32767})
            self._abs_fd = abs_fd

            # 2. Relative mouse for clean wheel/hwheel scrolling
            rel_fd = os.open("/dev/uinput", os.O_WRONLY | os.O_NONBLOCK)
            fcntl.ioctl(rel_fd, UI_SET_EVBIT, EV_SYN)
            fcntl.ioctl(rel_fd, UI_SET_EVBIT, EV_KEY)
            fcntl.ioctl(rel_fd, UI_SET_EVBIT, EV_REL)
            for btn in (BTN_LEFT, BTN_RIGHT, BTN_MIDDLE):
                fcntl.ioctl(rel_fd, UI_SET_KEYBIT, btn)
            for rel in (REL_X, REL_Y, REL_WHEEL, REL_HWHEEL):
                fcntl.ioctl(rel_fd, UI_SET_RELBIT, rel)
            self._create_user_dev(rel_fd, "cua-rel-mouse")
            self._rel_fd = rel_fd

            # 3. Virtual keyboard
            kbd_fd = os.open("/dev/uinput", os.O_WRONLY | os.O_NONBLOCK)
            fcntl.ioctl(kbd_fd, UI_SET_EVBIT, EV_SYN)
            fcntl.ioctl(kbd_fd, UI_SET_EVBIT, EV_KEY)
            for kc in range(1, 249):
                fcntl.ioctl(kbd_fd, UI_SET_KEYBIT, kc)
            self._create_user_dev(kbd_fd, "cua-keyboard")
            self._kbd_fd = kbd_fd

            # Give udev/libinput one brief settle delay after device creation.
            time.sleep(0.18)
        except Exception:
            self.close()
            raise

    def close(self) -> None:
        try:
            self.release_all()
        except Exception:
            pass
        for attr in ("_abs_fd", "_rel_fd", "_kbd_fd"):
            fd = getattr(self, attr, None)
            if fd is not None:
                setattr(self, attr, None)
                try:
                    fcntl.ioctl(fd, UI_DEV_DESTROY)
                except OSError:
                    pass
                try:
                    os.close(fd)
                except OSError:
                    pass

    def _btn_code(self, button: str) -> int:
        b = (button or "left").strip().lower()
        if b not in BUTTON_MAP:
            raise ValueError(f"Unsupported mouse button: {button}")
        return BUTTON_MAP[b]

    def _send_key(self, ev_code: int, down: bool) -> None:
        self._ensure_devices()
        assert self._kbd_fd is not None
        _emit(self._kbd_fd, [(EV_KEY, ev_code, 1 if down else 0)])
        if down:
            self._held_keys.add(ev_code)
        else:
            self._held_keys.discard(ev_code)

    def _send_button(self, button: str, down: bool) -> None:
        self._ensure_devices()
        assert self._abs_fd is not None
        b = (button or "left").strip().lower()
        code = self._btn_code(b)
        _emit(self._abs_fd, [(EV_KEY, code, 1 if down else 0)])
        if down:
            self._held_buttons.add(b)
        else:
            self._held_buttons.discard(b)

    def move(self, x: int, y: int) -> Dict[str, int]:
        self._ensure_devices()
        assert self._abs_fd is not None
        vs = self._get_virtual_screen()
        ax, ay = scale_to_uinput_abs(int(x), int(y), vs)
        _emit(self._abs_fd, [(EV_ABS, ABS_X, ax), (EV_ABS, ABS_Y, ay)])
        self._last_cursor = (int(x), int(y))
        return {"x": int(x), "y": int(y)}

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
                self._send_key(kc, True)
            if mod_codes:
                time.sleep(0.015)
            for c in range(clicks):
                self._send_button(button, True)
                time.sleep(0.015)
                self._send_button(button, False)
                if c < clicks - 1:
                    time.sleep(0.06)
        finally:
            for kc in reversed(mod_codes):
                self._send_key(kc, False)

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
        button_pressed = False

        try:
            self.move(int(from_x), int(from_y))
            time.sleep(0.015)
            for kc in mod_codes:
                self._send_key(kc, True)
            if mod_codes:
                time.sleep(0.015)
            self._send_button(button, True)
            button_pressed = True
            time.sleep(0.02)

            for s in range(1, steps + 1):
                if check_failsafe:
                    check_failsafe()
                t = s / steps
                cx = round(from_x + (to_x - from_x) * t)
                cy = round(from_y + (to_y - from_y) * t)
                self.move(cx, cy)
                if step_sleep > 0:
                    time.sleep(step_sleep)
            time.sleep(0.02)
        finally:
            if button_pressed:
                self._send_button(button, False)
            for kc in reversed(mod_codes):
                self._send_key(kc, False)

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
        self._ensure_devices()
        assert self._rel_fd is not None
        if x is not None and y is not None:
            self.move(int(x), int(y))
            time.sleep(0.01)
        d = int(delta)
        axis = REL_HWHEEL if horizontal else REL_WHEEL
        if d != 0:
            _emit(self._rel_fd, [(EV_REL, axis, d)])
        return {"delta": d, "horizontal": bool(horizontal), "x": self._last_cursor[0], "y": self._last_cursor[1]}

    def _resolve_key_codes(self, keys: Any) -> List[int]:
        if not keys:
            return []
        tokens = parse_key_spec(keys)
        codes: List[int] = []
        for tok in tokens:
            kc = self._keymap.key_name_to_evdev(tok)
            if kc is None:
                raise ValueError(f"Unknown key name: {tok}")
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
                    self._send_key(kc, True)
                    if len(codes) > 1 and i < len(codes) - 1:
                        time.sleep(0.01)
                time.sleep(hold_ms / 1000.0)
            finally:
                for i in range(len(codes) - 1, -1, -1):
                    self._send_key(codes[i], False)
                    if len(codes) > 1 and i > 0:
                        time.sleep(0.01)
            if r < repeat - 1:
                time.sleep(0.035)

        return {"keyCount": len(codes), "repeat": repeat, "holdMs": hold_ms}

    def _paste_via_clipboard(self, text: str) -> None:
        if not self._clipboard.available:
            raise RuntimeError("Clipboard paste unavailable on this system.")
        prev = self._clipboard.get_text()
        if not self._clipboard.set_text(text):
            raise RuntimeError("Failed to set clipboard contents.")
        time.sleep(0.03)
        try:
            self._send_key(KEY_LEFTCTRL, True)
            time.sleep(0.01)
            self._send_key(KEY_V, True)
            time.sleep(0.015)
            self._send_key(KEY_V, False)
            time.sleep(0.01)
            self._send_key(KEY_LEFTCTRL, False)
            time.sleep(0.06)
        finally:
            if KEY_V in self._held_keys:
                self._send_key(KEY_V, False)
            if KEY_LEFTCTRL in self._held_keys:
                self._send_key(KEY_LEFTCTRL, False)
            if prev is not None:
                self._clipboard.set_text(prev)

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
            if text:
                self._paste_via_clipboard(text)
            if press_enter:
                time.sleep(0.03)
                self._send_key(KEY_ENTER, True)
                time.sleep(0.005)
                self._send_key(KEY_ENTER, False)
            return {"typedLength": len(text), "pressEnter": bool(press_enter), "mode": mode}

        typed_count = 0
        delay_s = interval_ms / 1000.0
        for i, ch in enumerate(text):
            if check_failsafe:
                try:
                    check_failsafe()
                except Exception as ex:
                    raise RuntimeError(f"{ex} (typed {typed_count}/{len(text)} characters before abort)")
            if ch == "\r":
                if i + 1 < len(text) and text[i + 1] == "\n":
                    continue
                self._send_key(KEY_ENTER, True)
                time.sleep(0.002)
                self._send_key(KEY_ENTER, False)
                if delay_s > 0:
                    time.sleep(delay_s)
                typed_count += 1
                continue

            if ord(ch) < 0x20 or ord(ch) == 0x7F:
                if ch not in ("\n", "\t"):
                    log_err(f"Skipping control character U+{ord(ch):04X}")
                    typed_count += 1
                    continue

            mapping = self._keymap.char_to_evdev(ch)
            if mapping is not None and mode != "unicode":
                kc, mods = mapping
                try:
                    for m in mods:
                        self._send_key(m, True)
                    self._send_key(kc, True)
                    time.sleep(0.002)
                    self._send_key(kc, False)
                finally:
                    for m in reversed(mods):
                        self._send_key(m, False)
                if delay_s > 0:
                    time.sleep(delay_s)
            elif mapping is not None and mode == "unicode":
                # uinput cannot inject arbitrary UTF-8 codepoints without XKB mapping;
                # use mapped key if present, else clipboard fallback for unmapped glyphs.
                kc, mods = mapping
                try:
                    for m in mods:
                        self._send_key(m, True)
                    self._send_key(kc, True)
                    time.sleep(0.002)
                    self._send_key(kc, False)
                finally:
                    for m in reversed(mods):
                        self._send_key(m, False)
                if delay_s > 0:
                    time.sleep(delay_s)
            elif self._clipboard.available:
                self._paste_via_clipboard(ch)
            else:
                log_err(f"Skipping unmapped character U+{ord(ch):04X} (no clipboard helper available)")
            typed_count += 1

        if press_enter:
            time.sleep(0.015)
            self._send_key(KEY_ENTER, True)
            time.sleep(0.002)
            self._send_key(KEY_ENTER, False)

        return {"typedLength": len(text), "pressEnter": bool(press_enter), "mode": mode}

    def release_all(self) -> Dict[str, Any]:
        released_keys: List[int] = []
        released_buttons: List[str] = []
        if self._kbd_fd is not None and self._held_keys:
            for kc in list(self._held_keys):
                try:
                    _emit(self._kbd_fd, [(EV_KEY, kc, 0)])
                    released_keys.append(kc)
                except OSError:
                    pass
                self._held_keys.discard(kc)
        if self._abs_fd is not None and self._held_buttons:
            for b in list(self._held_buttons):
                try:
                    _emit(self._abs_fd, [(EV_KEY, BUTTON_MAP[b], 0)])
                    released_buttons.append(b)
                except OSError:
                    pass
                self._held_buttons.discard(b)
        return {"released": True, "releasedKeys": released_keys, "releasedButtons": released_buttons}
