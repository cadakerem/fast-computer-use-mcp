"""Generic Wayland display adapters for Hyprland, Sway, and GNOME / generic Wayland."""

from __future__ import annotations

import json
import os
import shutil
import time
import uuid
from typing import Any, Callable, Dict, List, Optional, Tuple

from .common import compute_virtual_screen, get_process_name, get_safe_capture_dir, has_pillow, log_err, match_window, run_cmd
from .display_kde import capture_portal_screenshot_image


def parse_hyprctl_monitors(raw_json: str) -> Tuple[List[Dict[str, Any]], Dict[str, int], Dict[str, int]]:
    data = json.loads(raw_json)
    monitors: List[Dict[str, Any]] = []
    prim_idx = 0
    for i, m in enumerate(data):
        if m.get("disabled"):
            continue
        w = int(m.get("width", 0))
        h = int(m.get("height", 0))
        if w <= 0 or h <= 0:
            continue
        scale = float(m.get("scale", 1.0) or 1.0)
        lw = round(w / scale)
        lh = round(h / scale)
        if m.get("focused"):
            prim_idx = len(monitors)
        monitors.append({
            "index": len(monitors),
            "name": str(m.get("name", f"output-{i}")),
            "primary": False,
            "x": int(m.get("x", 0)),
            "y": int(m.get("y", 0)),
            "width": lw,
            "height": lh,
        })
    if monitors:
        monitors[prim_idx]["primary"] = True
        p = monitors[prim_idx]
        primary = {"x": p["x"], "y": p["y"], "width": p["width"], "height": p["height"]}
    else:
        primary = {"x": 0, "y": 0, "width": 1920, "height": 1080}
    return monitors, primary, compute_virtual_screen(monitors)


def parse_sway_outputs(raw_json: str) -> Tuple[List[Dict[str, Any]], Dict[str, int], Dict[str, int]]:
    data = json.loads(raw_json)
    monitors: List[Dict[str, Any]] = []
    prim_idx = 0
    for i, o in enumerate(data):
        if not o.get("active"):
            continue
        rect = o.get("rect") or {}
        w = int(rect.get("width", 0))
        h = int(rect.get("height", 0))
        if w <= 0 or h <= 0:
            continue
        if o.get("focused"):
            prim_idx = len(monitors)
        monitors.append({
            "index": len(monitors),
            "name": str(o.get("name", f"output-{i}")),
            "primary": False,
            "x": int(rect.get("x", 0)),
            "y": int(rect.get("y", 0)),
            "width": w,
            "height": h,
        })
    if monitors:
        monitors[prim_idx]["primary"] = True
        p = monitors[prim_idx]
        primary = {"x": p["x"], "y": p["y"], "width": p["width"], "height": p["height"]}
    else:
        primary = {"x": 0, "y": 0, "width": 1920, "height": 1080}
    return monitors, primary, compute_virtual_screen(monitors)


def parse_mutter_display_state(state_tuple: Tuple[Any, ...]) -> Tuple[List[Dict[str, Any]], Dict[str, int], Dict[str, int]]:
    """Parse org.gnome.Mutter.DisplayConfig.GetCurrentState return tuple."""
    # (serial, monitors, logical_monitors, properties)
    if not state_tuple or len(state_tuple) < 3:
        return [], {"x": 0, "y": 0, "width": 1920, "height": 1080}, {"x": 0, "y": 0, "width": 1920, "height": 1080}
    raw_monitors = state_tuple[1]
    logical_monitors = state_tuple[2]

    mode_lookup: Dict[str, Tuple[int, int]] = {}
    for mon in raw_monitors:
        # mon = ((connector, vendor, product, serial), modes, props)
        connector = str(mon[0][0])
        for mode in mon[1]:
            props = mode[6] if len(mode) > 6 else {}
            if props.get("is-current"):
                mode_lookup[connector] = (int(mode[1]), int(mode[2]))
                break

    monitors: List[Dict[str, Any]] = []
    for lm in logical_monitors:
        # lm = (x, y, scale, transform, primary, [(connector, ...)], props)
        x, y, scale, _transform, is_primary, assigned, _props = lm
        connector = str(assigned[0][0]) if assigned else f"output-{len(monitors)}"
        mw, mh = mode_lookup.get(connector, (1920, 1080))
        sc = float(scale or 1.0)
        monitors.append({
            "index": len(monitors),
            "name": connector,
            "primary": bool(is_primary),
            "x": int(x),
            "y": int(y),
            "width": max(1, round(mw / sc)),
            "height": max(1, round(mh / sc)),
        })
    if monitors and not any(m["primary"] for m in monitors):
        monitors[0]["primary"] = True
    p = next((m for m in monitors if m["primary"]), None)
    primary = {"x": p["x"], "y": p["y"], "width": p["width"], "height": p["height"]} if p else {"x": 0, "y": 0, "width": 1920, "height": 1080}
    return monitors, primary, compute_virtual_screen(monitors)


def _capture_with_grim() -> Any:
    from PIL import Image

    safe_dir = get_safe_capture_dir()
    tmp_path = os.path.join(safe_dir, f"grim-{uuid.uuid4().hex}.png")
    try:
        res = run_cmd(["grim", tmp_path], timeout=5.0)
        if res.returncode == 0 and os.path.exists(tmp_path) and os.path.getsize(tmp_path) > 0:
            with Image.open(tmp_path) as im:
                return im.copy()
        raise RuntimeError(f"grim failed: {res.stderr.decode('utf-8', errors='replace').strip()}")
    finally:
        if os.path.exists(tmp_path):
            os.unlink(tmp_path)


class HyprlandDisplay:
    def __init__(self) -> None:
        self.display_server = "wayland"
        self.compositor = "hyprland"
        self.can_screenshot = has_pillow() and bool(shutil.which("grim"))
        self.can_failsafe = bool(shutil.which("hyprctl"))
        self.has_window_geometry = True
        self._screen_cache: Tuple[float, Tuple[List[Dict[str, Any]], Dict[str, int], Dict[str, int]]] = (
            0.0, ([], {"x": 0, "y": 0, "width": 1920, "height": 1080}, {"x": 0, "y": 0, "width": 1920, "height": 1080})
        )

    def get_monitors(self, cache_ms: int = 0) -> Tuple[List[Dict[str, Any]], Dict[str, int], Dict[str, int]]:
        now = time.monotonic()
        if cache_ms > 0 and self._screen_cache[1][0] and (now - self._screen_cache[0]) * 1000.0 < cache_ms:
            return self._screen_cache[1]
        res = run_cmd(["hyprctl", "monitors", "-j"], timeout=2.0)
        if res.returncode == 0 and res.stdout:
            parsed = parse_hyprctl_monitors(res.stdout.decode("utf-8", errors="replace"))
            self._screen_cache = (now, parsed)
            return parsed
        img = self.capture_desktop_image()
        w, h = img.size
        m = [{"index": 0, "name": "default", "primary": True, "x": 0, "y": 0, "width": w, "height": h}]
        p = {"x": 0, "y": 0, "width": w, "height": h}
        parsed = (m, p, dict(p))
        self._screen_cache = (now, parsed)
        return parsed

    def get_virtual_screen(self) -> Dict[str, int]:
        return self.get_monitors(cache_ms=2000)[2]

    def get_cursor(self, cache_ms: int = 0) -> Dict[str, int]:
        res = run_cmd(["hyprctl", "cursorpos", "-j"], timeout=1.0)
        if res.returncode == 0 and res.stdout:
            data = json.loads(res.stdout.decode("utf-8", errors="replace"))
            return {"x": int(data.get("x", 0)), "y": int(data.get("y", 0))}
        return {"x": 0, "y": 0}

    def list_windows(self) -> List[Dict[str, Any]]:
        active_addr = ""
        ra = run_cmd(["hyprctl", "activewindow", "-j"], timeout=1.0)
        if ra.returncode == 0 and ra.stdout:
            try:
                active_addr = str(json.loads(ra.stdout.decode("utf-8", errors="replace")).get("address", ""))
            except Exception:
                pass
        res = run_cmd(["hyprctl", "clients", "-j"], timeout=2.0)
        if res.returncode != 0:
            return []
        data = json.loads(res.stdout.decode("utf-8", errors="replace"))
        out: List[Dict[str, Any]] = []
        for c in data:
            if not c.get("mapped"):
                continue
            title = str(c.get("title", "")).strip()
            if not title:
                continue
            at = c.get("at") or [0, 0]
            sz = c.get("size") or [0, 0]
            pid = int(c.get("pid", 0))
            addr = str(c.get("address", ""))
            out.append({
                "windowId": f"hypr:{addr}",
                "title": title,
                "process": get_process_name(pid) or str(c.get("class", "")),
                "pid": pid,
                "x": int(at[0]),
                "y": int(at[1]),
                "width": int(sz[0]),
                "height": int(sz[1]),
                "minimized": bool(c.get("hidden", False)),
                "focused": (addr == active_addr and bool(addr)),
            })
        return out

    def focus_window(self, req: Dict[str, Any]) -> Dict[str, Any]:
        target = match_window(self.list_windows(), req)
        if not target:
            raise RuntimeError("No matching visible window found.")
        addr = target["windowId"].split("hypr:", 1)[1]
        res = run_cmd(["hyprctl", "dispatch", "focuswindow", f"address:{addr}"], timeout=2.0)
        if res.returncode != 0:
            raise RuntimeError(f"Failed to focus window: {target['title']}")
        time.sleep(0.05)
        ra = run_cmd(["hyprctl", "activewindow", "-j"], timeout=1.0)
        focused = False
        if ra.returncode == 0 and ra.stdout:
            try:
                focused = str(json.loads(ra.stdout.decode("utf-8", errors="replace")).get("address", "")) == addr
            except Exception:
                pass
        target["focused"] = focused
        if not focused:
            raise RuntimeError(f"Failed to focus window: {target['title']}")
        return target

    def capture_desktop_image(self) -> Any:
        if shutil.which("grim"):
            return _capture_with_grim()
        return capture_portal_screenshot_image()

    def close(self) -> None:
        pass


class SwayDisplay:
    def __init__(self) -> None:
        self.display_server = "wayland"
        self.compositor = "sway"
        self.can_screenshot = has_pillow() and bool(shutil.which("grim"))
        self.can_failsafe = False
        self.has_window_geometry = True
        self._screen_cache: Tuple[float, Tuple[List[Dict[str, Any]], Dict[str, int], Dict[str, int]]] = (
            0.0, ([], {"x": 0, "y": 0, "width": 1920, "height": 1080}, {"x": 0, "y": 0, "width": 1920, "height": 1080})
        )

    def get_monitors(self, cache_ms: int = 0) -> Tuple[List[Dict[str, Any]], Dict[str, int], Dict[str, int]]:
        now = time.monotonic()
        if cache_ms > 0 and self._screen_cache[1][0] and (now - self._screen_cache[0]) * 1000.0 < cache_ms:
            return self._screen_cache[1]
        res = run_cmd(["swaymsg", "-t", "get_outputs"], timeout=2.0)
        if res.returncode == 0 and res.stdout:
            parsed = parse_sway_outputs(res.stdout.decode("utf-8", errors="replace"))
            self._screen_cache = (now, parsed)
            return parsed
        img = self.capture_desktop_image()
        w, h = img.size
        m = [{"index": 0, "name": "default", "primary": True, "x": 0, "y": 0, "width": w, "height": h}]
        p = {"x": 0, "y": 0, "width": w, "height": h}
        parsed = (m, p, dict(p))
        self._screen_cache = (now, parsed)
        return parsed

    def get_virtual_screen(self) -> Dict[str, int]:
        return self.get_monitors(cache_ms=2000)[2]

    def get_cursor(self, cache_ms: int = 0) -> Dict[str, int]:
        return {"x": 0, "y": 0}

    def list_windows(self) -> List[Dict[str, Any]]:
        res = run_cmd(["swaymsg", "-t", "get_tree"], timeout=2.0)
        if res.returncode != 0:
            return []
        tree = json.loads(res.stdout.decode("utf-8", errors="replace"))
        out: List[Dict[str, Any]] = []

        def _walk(node: Dict[str, Any]) -> None:
            if node.get("type") in ("con", "floating_con") and node.get("pid") and node.get("name"):
                rect = node.get("rect") or {}
                pid = int(node.get("pid", 0))
                out.append({
                    "windowId": f"sway:{node.get('id')}",
                    "title": str(node.get("name", "")),
                    "process": get_process_name(pid) or str(node.get("app_id", "")),
                    "pid": pid,
                    "x": int(rect.get("x", 0)),
                    "y": int(rect.get("y", 0)),
                    "width": int(rect.get("width", 0)),
                    "height": int(rect.get("height", 0)),
                    "minimized": False,
                    "focused": bool(node.get("focused", False)),
                })
            for ch in node.get("nodes", []) + node.get("floating_nodes", []):
                _walk(ch)

        _walk(tree)
        return out

    def focus_window(self, req: Dict[str, Any]) -> Dict[str, Any]:
        target = match_window(self.list_windows(), req)
        if not target:
            raise RuntimeError("No matching visible window found.")
        cid = target["windowId"].split("sway:", 1)[1]
        res = run_cmd(["swaymsg", f"[con_id={cid}]", "focus"], timeout=2.0)
        if res.returncode != 0:
            raise RuntimeError(f"Failed to focus window: {target['title']}")
        target["focused"] = True
        return target

    def capture_desktop_image(self) -> Any:
        if shutil.which("grim"):
            return _capture_with_grim()
        return capture_portal_screenshot_image()

    def close(self) -> None:
        pass


class GenericWaylandDisplay:
    """GNOME Wayland / generic Wayland adapter using Mutter DisplayConfig + Portal Screenshot + AT-SPI2."""

    def __init__(self, get_atspi_windows: Optional[Callable[[], List[Dict[str, Any]]]] = None) -> None:
        self.display_server = "wayland"
        self.compositor = os.environ.get("XDG_CURRENT_DESKTOP", "wayland").lower()
        self._get_atspi_windows = get_atspi_windows
        self.can_screenshot = has_pillow() and bool(shutil.which("grim") or shutil.which("gnome-screenshot") or self._has_portal_screenshot())
        self.can_failsafe = False
        self.has_window_geometry = False
        self._screen_cache: Tuple[float, Tuple[List[Dict[str, Any]], Dict[str, int], Dict[str, int]]] = (
            0.0, ([], {"x": 0, "y": 0, "width": 1920, "height": 1080}, {"x": 0, "y": 0, "width": 1920, "height": 1080})
        )

    def _has_portal_screenshot(self) -> bool:
        try:
            from gi.repository import Gio, GLib

            bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
            bus.call_sync(
                "org.freedesktop.portal.Desktop",
                "/org/freedesktop/portal/desktop",
                "org.freedesktop.DBus.Properties",
                "Get",
                GLib.Variant("(ss)", ("org.freedesktop.portal.Screenshot", "version")),
                GLib.VariantType("(v)"),
                Gio.DBusCallFlags.NONE,
                1000,
                None,
            )
            return True
        except Exception:
            return False

    def get_monitors(self, cache_ms: int = 0) -> Tuple[List[Dict[str, Any]], Dict[str, int], Dict[str, int]]:
        now = time.monotonic()
        if cache_ms > 0 and self._screen_cache[1][0] and (now - self._screen_cache[0]) * 1000.0 < cache_ms:
            return self._screen_cache[1]
        try:
            from gi.repository import Gio

            bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
            res = bus.call_sync(
                "org.gnome.Mutter.DisplayConfig",
                "/org/gnome/Mutter/DisplayConfig",
                "org.gnome.Mutter.DisplayConfig",
                "GetCurrentState",
                None,
                None,
                Gio.DBusCallFlags.NONE,
                1500,
                None,
            )
            monitors, primary, vs = parse_mutter_display_state(res.unpack())
            if monitors:
                parsed = (monitors, primary, vs)
                self._screen_cache = (now, parsed)
                return parsed
        except Exception:
            pass
        if self.can_screenshot:
            try:
                img = self.capture_desktop_image()
                w, h = img.size
                m = [{"index": 0, "name": "default", "primary": True, "x": 0, "y": 0, "width": w, "height": h}]
                p = {"x": 0, "y": 0, "width": w, "height": h}
                parsed = (m, p, dict(p))
                self._screen_cache = (now, parsed)
                return parsed
            except Exception as ex:
                log_err(f"GenericWayland monitor fallback failed: {ex}")
        log_err("GenericWayland falling back to default 1920x1080 virtual screen; coordinates may be inaccurate.")
        p = {"x": 0, "y": 0, "width": 1920, "height": 1080}
        return [{"index": 0, "name": "default", "primary": True, **p}], dict(p), dict(p)

    def get_virtual_screen(self) -> Dict[str, int]:
        return self.get_monitors(cache_ms=60000)[2]

    def get_cursor(self, cache_ms: int = 0) -> Dict[str, int]:
        return {"x": 0, "y": 0}

    def list_windows(self) -> List[Dict[str, Any]]:
        if self._get_atspi_windows:
            return self._get_atspi_windows()
        return []

    def focus_window(self, req: Dict[str, Any]) -> Dict[str, Any]:
        raise RuntimeError(
            f"focus_window is not supported directly by compositor '{self.compositor}' on Wayland without an extension."
        )

    def capture_desktop_image(self) -> Any:
        from PIL import Image

        if shutil.which("grim"):
            return _capture_with_grim()
        if shutil.which("gnome-screenshot"):
            safe_dir = get_safe_capture_dir()
            tmp = os.path.join(safe_dir, f"gs-{uuid.uuid4().hex}.png")
            try:
                res = run_cmd(["gnome-screenshot", "-f", tmp], timeout=6.0)
                if res.returncode == 0 and os.path.exists(tmp):
                    with Image.open(tmp) as im:
                        return im.copy()
            finally:
                if os.path.exists(tmp):
                    os.unlink(tmp)
        return capture_portal_screenshot_image()

    def close(self) -> None:
        pass
