"""Layout-aware evdev/keysym keyboard mapper using libxkbcommon.so.0 (ctypes).

Zero third-party Python dependencies. Supports active desktop layout detection
(KDE Plasma, Hyprland, GNOME, X11, localectl) including Turkish Q (ç, ğ, ı, i, İ, ö, ş, ü).
"""

from __future__ import annotations

import ast
import ctypes
import ctypes.util
import json
import os
import re
import shutil
import time
from typing import Dict, List, Optional, Tuple

from .common import log_err, parse_layout_from_qdbus_literal, run_cmd


# Standard Linux evdev keycodes (from linux/input-event-codes.h)
KEY_ESC = 1
KEY_1 = 2
KEY_2 = 3
KEY_3 = 4
KEY_4 = 5
KEY_5 = 6
KEY_6 = 7
KEY_7 = 8
KEY_8 = 9
KEY_9 = 10
KEY_0 = 11
KEY_MINUS = 12
KEY_EQUAL = 13
KEY_BACKSPACE = 14
KEY_TAB = 15
KEY_Q = 16
KEY_W = 17
KEY_E = 18
KEY_R = 19
KEY_T = 20
KEY_Y = 21
KEY_U = 22
KEY_I = 23
KEY_O = 24
KEY_P = 25
KEY_LEFTBRACE = 26
KEY_RIGHTBRACE = 27
KEY_ENTER = 28
KEY_LEFTCTRL = 29
KEY_A = 30
KEY_S = 31
KEY_D = 32
KEY_F = 33
KEY_G = 34
KEY_H = 35
KEY_J = 36
KEY_K = 37
KEY_L = 38
KEY_SEMICOLON = 39
KEY_APOSTROPHE = 40
KEY_GRAVE = 41
KEY_LEFTSHIFT = 42
KEY_BACKSLASH = 43
KEY_Z = 44
KEY_X = 45
KEY_C = 46
KEY_V = 47
KEY_B = 48
KEY_N = 49
KEY_M = 50
KEY_COMMA = 51
KEY_DOT = 52
KEY_SLASH = 53
KEY_RIGHTSHIFT = 54
KEY_KPASTERISK = 55
KEY_LEFTALT = 56
KEY_SPACE = 57
KEY_CAPSLOCK = 58
KEY_F1 = 59
KEY_F2 = 60
KEY_F3 = 61
KEY_F4 = 62
KEY_F5 = 63
KEY_F6 = 64
KEY_F7 = 65
KEY_F8 = 66
KEY_F9 = 67
KEY_F10 = 68
KEY_NUMLOCK = 69
KEY_SCROLLLOCK = 70
KEY_KP7 = 71
KEY_KP8 = 72
KEY_KP9 = 73
KEY_KPMINUS = 74
KEY_KP4 = 75
KEY_KP5 = 76
KEY_KP6 = 77
KEY_KPPLUS = 78
KEY_KP1 = 79
KEY_KP2 = 80
KEY_KP3 = 81
KEY_KP0 = 82
KEY_KPDOT = 83
KEY_102ND = 86
KEY_F11 = 87
KEY_F12 = 88
KEY_KPENTER = 96
KEY_RIGHTCTRL = 97
KEY_KPSLASH = 98
KEY_SYSRQ = 99
KEY_RIGHTALT = 100
KEY_HOME = 102
KEY_UP = 103
KEY_PAGEUP = 104
KEY_LEFT = 105
KEY_RIGHT = 106
KEY_END = 107
KEY_DOWN = 108
KEY_PAGEDOWN = 109
KEY_INSERT = 110
KEY_DELETE = 111
KEY_PAUSE = 119
KEY_LEFTMETA = 125
KEY_RIGHTMETA = 126
KEY_COMPOSE = 127
KEY_F13 = 183
KEY_F14 = 184
KEY_F15 = 185
KEY_F16 = 186
KEY_F17 = 187
KEY_F18 = 188
KEY_F19 = 189
KEY_F20 = 190
KEY_F21 = 191
KEY_F22 = 192
KEY_F23 = 193
KEY_F24 = 194

CANONICAL_EVDEV_KEYS: Dict[str, int] = {
    # Modifiers
    "ctrl": KEY_LEFTCTRL,
    "control": KEY_LEFTCTRL,
    "lctrl": KEY_LEFTCTRL,
    "rctrl": KEY_RIGHTCTRL,
    "shift": KEY_LEFTSHIFT,
    "lshift": KEY_LEFTSHIFT,
    "rshift": KEY_RIGHTSHIFT,
    "alt": KEY_LEFTALT,
    "menu": KEY_LEFTALT,
    "lalt": KEY_LEFTALT,
    "ralt": KEY_RIGHTALT,
    "altgr": KEY_RIGHTALT,
    "win": KEY_LEFTMETA,
    "windows": KEY_LEFTMETA,
    "lwin": KEY_LEFTMETA,
    "rwin": KEY_RIGHTMETA,
    "meta": KEY_LEFTMETA,
    "super": KEY_LEFTMETA,
    "apps": KEY_COMPOSE,
    "+": KEY_KPPLUS,  # Avoids Shift+4 collision on Turkish Q
    "add": KEY_KPPLUS,
    "multiply": KEY_KPASTERISK,
    "subtract": KEY_KPMINUS,
    "decimal": KEY_KPDOT,
    "divide": KEY_KPSLASH,
    # Control & editing
    "enter": KEY_ENTER,
    "return": KEY_ENTER,
    "tab": KEY_TAB,
    "space": KEY_SPACE,
    "backspace": KEY_BACKSPACE,
    "bksp": KEY_BACKSPACE,
    "esc": KEY_ESC,
    "escape": KEY_ESC,
    "capslock": KEY_CAPSLOCK,
    "numlock": KEY_NUMLOCK,
    "scrolllock": KEY_SCROLLLOCK,
    "printscreen": KEY_SYSRQ,
    "prtsc": KEY_SYSRQ,
    "pause": KEY_PAUSE,
    # Navigation
    "insert": KEY_INSERT,
    "ins": KEY_INSERT,
    "delete": KEY_DELETE,
    "del": KEY_DELETE,
    "home": KEY_HOME,
    "end": KEY_END,
    "pageup": KEY_PAGEUP,
    "pgup": KEY_PAGEUP,
    "pagedown": KEY_PAGEDOWN,
    "pgdn": KEY_PAGEDOWN,
    "left": KEY_LEFT,
    "up": KEY_UP,
    "right": KEY_RIGHT,
    "down": KEY_DOWN,
    # Function keys
    "f1": KEY_F1, "f2": KEY_F2, "f3": KEY_F3, "f4": KEY_F4,
    "f5": KEY_F5, "f6": KEY_F6, "f7": KEY_F7, "f8": KEY_F8,
    "f9": KEY_F9, "f10": KEY_F10, "f11": KEY_F11, "f12": KEY_F12,
    "f13": KEY_F13, "f14": KEY_F14, "f15": KEY_F15, "f16": KEY_F16,
    "f17": KEY_F17, "f18": KEY_F18, "f19": KEY_F19, "f20": KEY_F20,
    "f21": KEY_F21, "f22": KEY_F22, "f23": KEY_F23, "f24": KEY_F24,
    # Numpad
    "num0": KEY_KP0, "numpad0": KEY_KP0,
    "num1": KEY_KP1, "numpad1": KEY_KP1,
    "num2": KEY_KP2, "numpad2": KEY_KP2,
    "num3": KEY_KP3, "numpad3": KEY_KP3,
    "num4": KEY_KP4, "numpad4": KEY_KP4,
    "num5": KEY_KP5, "numpad5": KEY_KP5,
    "num6": KEY_KP6, "numpad6": KEY_KP6,
    "num7": KEY_KP7, "numpad7": KEY_KP7,
    "num8": KEY_KP8, "numpad8": KEY_KP8,
    "num9": KEY_KP9, "numpad9": KEY_KP9,
    # Punctuation aliases
    "plus": KEY_EQUAL,
    "equal": KEY_EQUAL,
    "equals": KEY_EQUAL,
    "minus": KEY_MINUS,
    "comma": KEY_COMMA,
    "period": KEY_DOT,
    "dot": KEY_DOT,
    "slash": KEY_SLASH,
    "backslash": KEY_BACKSLASH,
    "semicolon": KEY_SEMICOLON,
    "quote": KEY_APOSTROPHE,
    "backtick": KEY_GRAVE,
    "grave": KEY_GRAVE,
    "lbracket": KEY_LEFTBRACE,
    "rbracket": KEY_RIGHTBRACE,
}

# Standard US fallback keycodes for single ASCII letters/digits
_US_ALNUM_EVDEV: Dict[str, int] = {
    "a": KEY_A, "b": KEY_B, "c": KEY_C, "d": KEY_D, "e": KEY_E, "f": KEY_F,
    "g": KEY_G, "h": KEY_H, "i": KEY_I, "j": KEY_J, "k": KEY_K, "l": KEY_L,
    "m": KEY_M, "n": KEY_N, "o": KEY_O, "p": KEY_P, "q": KEY_Q, "r": KEY_R,
    "s": KEY_S, "t": KEY_T, "u": KEY_U, "v": KEY_V, "w": KEY_W, "x": KEY_X,
    "y": KEY_Y, "z": KEY_Z,
    "1": KEY_1, "2": KEY_2, "3": KEY_3, "4": KEY_4, "5": KEY_5,
    "6": KEY_6, "7": KEY_7, "8": KEY_8, "9": KEY_9, "0": KEY_0,
}

# Canonical key names to X11 keysyms (for portal NotifyKeyboardKeysym & X11)
CANONICAL_KEYSYMS: Dict[str, int] = {
    "ctrl": 0xFFE3, "control": 0xFFE3, "lctrl": 0xFFE3, "rctrl": 0xFFE4,
    "shift": 0xFFE1, "lshift": 0xFFE1, "rshift": 0xFFE2,
    "alt": 0xFFE9, "menu": 0xFFE9, "lalt": 0xFFE9, "ralt": 0xFFEA, "altgr": 0xFE03,
    "win": 0xFFEB, "windows": 0xFFEB, "lwin": 0xFFEB, "rwin": 0xFFEC, "meta": 0xFFEB, "super": 0xFFEB,
    "apps": 0xFF67,
    "+": 0xFFAB, "add": 0xFFAB, "multiply": 0xFFAA, "subtract": 0xFFAD, "decimal": 0xFFAE, "divide": 0xFFAF,
    "enter": 0xFF0D, "return": 0xFF0D, "tab": 0xFF09, "space": 0x0020,
    "backspace": 0xFF08, "bksp": 0xFF08, "esc": 0xFF1B, "escape": 0xFF1B,
    "capslock": 0xFFE5, "numlock": 0xFF7F, "scrolllock": 0xFF14,
    "printscreen": 0xFF61, "prtsc": 0xFF61, "pause": 0xFF13,
    "insert": 0xFF63, "ins": 0xFF63, "delete": 0xFFFF, "del": 0xFFFF,
    "home": 0xFF50, "end": 0xFF57, "pageup": 0xFF55, "pgup": 0xFF55,
    "pagedown": 0xFF56, "pgdn": 0xFF56,
    "left": 0xFF51, "up": 0xFF52, "right": 0xFF53, "down": 0xFF54,
    **{f"f{i}": 0xFFBD + i for i in range(1, 25)},
    **{f"num{i}": 0xFFB0 + i for i in range(10)},
    **{f"numpad{i}": 0xFFB0 + i for i in range(10)},
    "plus": 0x002B, "equal": 0x003D, "equals": 0x003D, "minus": 0x002D,
    "comma": 0x002C, "period": 0x002E, "dot": 0x002E, "slash": 0x002F,
    "backslash": 0x005C, "semicolon": 0x003B, "quote": 0x0027,
    "backtick": 0x0060, "grave": 0x0060, "lbracket": 0x005B, "rbracket": 0x005D,
}

# Pure-Python fallback table for Turkish Q (used only if libxkbcommon is unavailable).
_FALLBACK_TR_MAP: Dict[str, Tuple[int, Tuple[int, ...]]] = {
    "ğ": (KEY_LEFTBRACE, ()), "Ğ": (KEY_LEFTBRACE, (KEY_LEFTSHIFT,)),
    "ü": (KEY_RIGHTBRACE, ()), "Ü": (KEY_RIGHTBRACE, (KEY_LEFTSHIFT,)),
    "ş": (KEY_SEMICOLON, ()), "Ş": (KEY_SEMICOLON, (KEY_LEFTSHIFT,)),
    "i": (KEY_APOSTROPHE, ()), "İ": (KEY_APOSTROPHE, (KEY_LEFTSHIFT,)),
    "ı": (KEY_I, ()), "I": (KEY_I, (KEY_LEFTSHIFT,)),
    "ö": (KEY_COMMA, ()), "Ö": (KEY_COMMA, (KEY_LEFTSHIFT,)),
    "ç": (KEY_DOT, ()), "Ç": (KEY_DOT, (KEY_LEFTSHIFT,)),
    ".": (KEY_SLASH, ()), ":": (KEY_SLASH, (KEY_LEFTSHIFT,)),
    ",": (KEY_BACKSLASH, ()), ";": (KEY_BACKSLASH, (KEY_LEFTSHIFT,)),
    "*": (KEY_MINUS, ()), "?": (KEY_MINUS, (KEY_LEFTSHIFT,)),
    "-": (KEY_EQUAL, ()), "_": (KEY_EQUAL, (KEY_LEFTSHIFT,)),
    "\"": (KEY_GRAVE, ()), "é": (KEY_GRAVE, (KEY_LEFTSHIFT,)),
    " ": (KEY_SPACE, ()),
    "\n": (KEY_ENTER, ()),
    "\t": (KEY_TAB, ()),
}
for _ch, _kc in _US_ALNUM_EVDEV.items():
    if _ch != "i":
        _FALLBACK_TR_MAP[_ch] = (_kc, ())
        if _ch.isalpha():
            _FALLBACK_TR_MAP[_ch.upper()] = (_kc, (KEY_LEFTSHIFT,))


def char_to_keysym(ch: str) -> int:
    if ch == "\n" or ch == "\r":
        return 0xFF0D
    if ch == "\t":
        return 0xFF09
    cp = ord(ch)
    if 0x20 <= cp <= 0x7E or 0xA0 <= cp <= 0xFF:
        return cp
    # Standard X11 Unicode keysym encoding
    return 0x01000000 | cp


def key_name_to_keysym(name: str) -> Optional[int]:
    if not name:
        return None
    low = name.lower()
    if low in CANONICAL_KEYSYMS:
        return CANONICAL_KEYSYMS[low]
    if len(name) == 1:
        return char_to_keysym(name)
    return None


def _parse_xkb_layout_name(name: str) -> Optional[Tuple[str, str]]:
    """Map human-readable Sway/Hyprland keymap names to (layout, variant), or None if unknown."""
    low = (name or "").strip().lower()
    if not low:
        return None
    if "turkish" in low and "alt-q" in low:
        return ("tr", "alt")
    if "turkish" in low:
        return ("tr", "f" if "(f)" in low else "")
    if "colemak" in low:
        return ("us", "colemak")
    if "dvorak" in low:
        return ("us", "dvorak")
    if "english (uk)" in low or "united kingdom" in low or "british" in low:
        return ("gb", "")
    if "english" in low and "intl" in low:
        return ("us", "intl")
    if "english" in low:
        return ("us", "")
    if "german" in low:
        return ("de", "")
    if "french" in low:
        return ("fr", "")
    return None


def detect_active_xkb_layout() -> Optional[Tuple[str, str]]:
    """Detect active (layout, variant) across KDE, Sway, Hyprland, GNOME, X11, and localectl.

    Returns None when no method succeeds so callers can preserve their existing layout.
    """
    env_layout = os.environ.get("CUA_XKB_LAYOUT", "").strip()
    if env_layout:
        return (env_layout, os.environ.get("CUA_XKB_VARIANT", "").strip())

    # 1. KDE Plasma (Wayland or X11)
    if shutil.which("qdbus6"):
        try:
            r_list = run_cmd(["qdbus6", "--literal", "org.kde.keyboard", "/Layouts", "getLayoutsList"], timeout=1.0)
            if r_list.returncode == 0 and r_list.stdout:
                r_idx = run_cmd(["qdbus6", "org.kde.keyboard", "/Layouts", "getLayout"], timeout=1.0)
                return parse_layout_from_qdbus_literal(
                    r_list.stdout.decode("utf-8", errors="replace"),
                    r_idx.stdout.decode("utf-8", errors="replace") if r_idx.returncode == 0 else "0",
                )
        except Exception:
            pass

    # 2. Sway
    if os.environ.get("SWAYSOCK") and shutil.which("swaymsg"):
        try:
            res = run_cmd(["swaymsg", "-t", "get_inputs"], timeout=1.0)
            if res.returncode == 0:
                data = json.loads(res.stdout.decode("utf-8", errors="replace"))
                for inp in data:
                    if inp.get("type") == "keyboard" and inp.get("xkb_active_layout_name"):
                        parsed = _parse_xkb_layout_name(str(inp.get("xkb_active_layout_name", "")))
                        if parsed is not None:
                            return parsed
        except Exception:
            pass

    # 3. Hyprland
    if os.environ.get("HYPRLAND_INSTANCE_SIGNATURE") and shutil.which("hyprctl"):
        try:
            res = run_cmd(["hyprctl", "devices", "-j"], timeout=1.0)
            if res.returncode == 0:
                data = json.loads(res.stdout.decode("utf-8", errors="replace"))
                for kb in data.get("keyboards", []):
                    if kb.get("main") and kb.get("active_keymap"):
                        parsed = _parse_xkb_layout_name(str(kb.get("active_keymap", "")))
                        if parsed is not None:
                            return parsed
                        break
        except Exception:
            pass

    # 3. GNOME
    if shutil.which("gsettings") and "GNOME" in os.environ.get("XDG_CURRENT_DESKTOP", "").upper():
        try:
            res = run_cmd(["gsettings", "get", "org.gnome.desktop.input-sources", "mru-sources"], timeout=1.0)
            if res.returncode != 0 or b"@a" in res.stdout or res.stdout.strip() == b"[]":
                res = run_cmd(["gsettings", "get", "org.gnome.desktop.input-sources", "sources"], timeout=1.0)
            if res.returncode == 0:
                raw = res.stdout.decode("utf-8", errors="replace").strip()
                items = ast.literal_eval(raw)
                for typ, val in items:
                    if typ == "xkb":
                        if "+" in val:
                            l, v = val.split("+", 1)
                            return (l, v)
                        return (val, "")
        except Exception:
            pass

    # 4. X11 setxkbmap
    if os.environ.get("DISPLAY") and shutil.which("setxkbmap"):
        try:
            res = run_cmd(["setxkbmap", "-query"], timeout=1.0)
            if res.returncode == 0:
                txt = res.stdout.decode("utf-8", errors="replace")
                m_l = re.search(r"^layout:\s*(\S+)", txt, re.M)
                m_v = re.search(r"^variant:\s*(\S+)", txt, re.M)
                if m_l:
                    layout = m_l.group(1).split(",")[0]
                    variant = m_v.group(1).split(",")[0] if m_v else ""
                    return (layout, variant)
        except Exception:
            pass

    # 5. localectl
    if shutil.which("localectl"):
        try:
            res = run_cmd(["localectl", "status"], timeout=1.0)
            if res.returncode == 0:
                txt = res.stdout.decode("utf-8", errors="replace")
                m_l = re.search(r"X11 Layout:\s*(\S+)", txt)
                m_v = re.search(r"X11 Variant:\s*(\S+)", txt)
                if m_l and m_l.group(1) != "(unset)":
                    return (m_l.group(1).split(",")[0], m_v.group(1).split(",")[0] if m_v else "")
        except Exception:
            pass

    return None


class _XkbRuleNames(ctypes.Structure):
    _fields_ = [
        ("rules", ctypes.c_char_p),
        ("model", ctypes.c_char_p),
        ("layout", ctypes.c_char_p),
        ("variant", ctypes.c_char_p),
        ("options", ctypes.c_char_p),
    ]


class XkbKeyMapper:
    """Reverse-maps Unicode characters and key names to evdev keycodes for the active layout."""

    def __init__(self, layout: Optional[str] = None, variant: Optional[str] = None) -> None:
        if layout is None:
            detected = detect_active_xkb_layout()
            det_layout, det_variant = detected if detected is not None else ("us", "")
            self.layout = det_layout
            self.variant = det_variant if variant is None else variant
        else:
            self.layout = layout
            self.variant = variant or ""

        self._char_map: Dict[str, Tuple[int, Tuple[int, ...]]] = {}
        self._explicit_layout = layout is not None
        self._last_refresh = time.monotonic()
        self._lib_loaded = self._build_from_libxkbcommon()
        if not self._lib_loaded:
            self._build_fallback()

    def maybe_refresh_layout(self, ttl_s: float = 10.0) -> None:
        """Re-detect active layout periodically if not explicitly pinned."""
        if self._explicit_layout:
            return
        now = time.monotonic()
        if (now - self._last_refresh) < ttl_s:
            return
        self._last_refresh = now
        detected = detect_active_xkb_layout()
        if detected is None:
            return
        new_layout, new_variant = detected
        if (new_layout, new_variant) != (self.layout, self.variant):
            self.layout = new_layout
            self.variant = new_variant
            self._char_map = {}
            self._lib_loaded = self._build_from_libxkbcommon()
            if not self._lib_loaded:
                self._build_fallback()

    @property
    def engine(self) -> str:
        return "libxkbcommon" if self._lib_loaded else "fallback"

    def _build_from_libxkbcommon(self) -> bool:
        lib_path = ctypes.util.find_library("xkbcommon") or "libxkbcommon.so.0"
        try:
            lib = ctypes.CDLL(lib_path)
        except OSError:
            return False

        try:
            lib.xkb_context_new.argtypes = [ctypes.c_int]
            lib.xkb_context_new.restype = ctypes.c_void_p
            lib.xkb_context_unref.argtypes = [ctypes.c_void_p]
            lib.xkb_keymap_new_from_names.argtypes = [ctypes.c_void_p, ctypes.POINTER(_XkbRuleNames), ctypes.c_int]
            lib.xkb_keymap_new_from_names.restype = ctypes.c_void_p
            lib.xkb_keymap_unref.argtypes = [ctypes.c_void_p]
            lib.xkb_keymap_mod_get_index.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
            lib.xkb_keymap_mod_get_index.restype = ctypes.c_uint32
            lib.xkb_state_new.argtypes = [ctypes.c_void_p]
            lib.xkb_state_new.restype = ctypes.c_void_p
            lib.xkb_state_unref.argtypes = [ctypes.c_void_p]
            lib.xkb_state_update_mask.argtypes = [
                ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint32,
                ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint32,
            ]
            lib.xkb_state_update_mask.restype = ctypes.c_int
            lib.xkb_state_key_get_utf8.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_char_p, ctypes.c_size_t]
            lib.xkb_state_key_get_utf8.restype = ctypes.c_int
        except AttributeError:
            return False

        ctx = lib.xkb_context_new(0)
        if not ctx:
            return False

        keymap = None
        state = None
        try:
            names = _XkbRuleNames(
                rules=b"evdev",
                model=b"pc105",
                layout=self.layout.encode("utf-8"),
                variant=self.variant.encode("utf-8") if self.variant else b"",
                options=b"",
            )
            keymap = lib.xkb_keymap_new_from_names(ctx, ctypes.byref(names), 0)
            if not keymap:
                log_err(f"libxkbcommon failed to load layout={self.layout!r} variant={self.variant!r}")
                return False
            state = lib.xkb_state_new(keymap)
            if not state:
                return False

            shift_idx = lib.xkb_keymap_mod_get_index(keymap, b"Shift")
            mod5_idx = lib.xkb_keymap_mod_get_index(keymap, b"Mod5")
            shift_mask = (1 << shift_idx) if shift_idx < 32 else 0
            altgr_mask = (1 << mod5_idx) if mod5_idx < 32 else 0

            # Order prefers fewest modifiers (none < Shift < AltGr < Shift+AltGr)
            combos: List[Tuple[int, Tuple[int, ...]]] = [(0, ())]
            if shift_mask:
                combos.append((shift_mask, (KEY_LEFTSHIFT,)))
            if altgr_mask:
                combos.append((altgr_mask, (KEY_RIGHTALT,)))
            if shift_mask and altgr_mask:
                combos.append((shift_mask | altgr_mask, (KEY_LEFTSHIFT, KEY_RIGHTALT)))

            buf = ctypes.create_string_buffer(32)
            # Prefer main keyboard block over numpad so digits/operators don't hit numpad unnecessarily.
            key_order = list(range(1, 58)) + [KEY_102ND] + [kc for kc in range(58, 249) if kc != KEY_102ND]
            for mask, mods in combos:
                lib.xkb_state_update_mask(state, mask, 0, 0, 0, 0, 0)
                for ev_code in key_order:
                    xkb_kc = ev_code + 8
                    n = lib.xkb_state_key_get_utf8(state, xkb_kc, buf, len(buf))
                    if n <= 0:
                        continue
                    try:
                        s = buf.value.decode("utf-8")
                    except UnicodeDecodeError:
                        continue
                    if len(s) != 1:
                        continue
                    cp = ord(s)
                    if cp < 0x20 or cp == 0x7F:
                        continue
                    if s not in self._char_map:
                        self._char_map[s] = (ev_code, mods)

            self._char_map.setdefault("\n", (KEY_ENTER, ()))
            self._char_map.setdefault("\t", (KEY_TAB, ()))
            self._char_map.setdefault(" ", (KEY_SPACE, ()))
            return True
        finally:
            if state:
                lib.xkb_state_unref(state)
            if keymap:
                lib.xkb_keymap_unref(keymap)
            lib.xkb_context_unref(ctx)

    def _build_fallback(self) -> None:
        if self.layout.lower().startswith("tr"):
            self._char_map = dict(_FALLBACK_TR_MAP)
        else:
            self._char_map = {
                " ": (KEY_SPACE, ()),
                "\n": (KEY_ENTER, ()),
                "\t": (KEY_TAB, ()),
                "-": (KEY_MINUS, ()),
                "=": (KEY_EQUAL, ()),
                ",": (KEY_COMMA, ()),
                ".": (KEY_DOT, ()),
                "/": (KEY_SLASH, ()),
                ";": (KEY_SEMICOLON, ()),
                "'": (KEY_APOSTROPHE, ()),
                "[": (KEY_LEFTBRACE, ()),
                "]": (KEY_RIGHTBRACE, ()),
                "\\": (KEY_BACKSLASH, ()),
                "`": (KEY_GRAVE, ()),
            }
            for ch, kc in _US_ALNUM_EVDEV.items():
                self._char_map[ch] = (kc, ())
                if ch.isalpha():
                    self._char_map[ch.upper()] = (kc, (KEY_LEFTSHIFT,))

    def char_to_evdev(self, ch: str) -> Optional[Tuple[int, Tuple[int, ...]]]:
        """Return (evdev_keycode, modifier_evdev_tuple) for a character, or None."""
        return self._char_map.get(ch)

    def key_name_to_evdev(self, name: str) -> Optional[int]:
        """Map canonical key name or single character to an evdev keycode."""
        if not name:
            return None
        low = name.lower()
        if low in CANONICAL_EVDEV_KEYS:
            return CANONICAL_EVDEV_KEYS[low]
        if len(name) == 1:
            # Prefer unshifted physical key matching active layout (important for Turkish Q ctrl+i).
            hit = self._char_map.get(name.lower())
            if hit and not hit[1]:
                return hit[0]
            hit_exact = self._char_map.get(name)
            if hit_exact:
                return hit_exact[0]
            if low in _US_ALNUM_EVDEV:
                return _US_ALNUM_EVDEV[low]
        return None
