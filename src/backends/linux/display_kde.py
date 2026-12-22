"""KDE Plasma 6 Wayland display adapter (KWin D-Bus scripting + kscreen-doctor + spectacle)."""

from __future__ import annotations

import atexit
import json
import os
import shutil
import tempfile
import threading
import time
import uuid
from typing import Any, Dict, List, Optional, Tuple

from .common import (
    compute_virtual_screen,
    create_exclusive_private_file,
    get_process_name,
    get_safe_capture_dir,
    has_pillow,
    log_err,
    match_window,
    predict_portal_request_path,
    run_cmd,
)


KWIN_BRIDGE_PATH = "/org/antigravity/cua/KWinBridge"
KWIN_BRIDGE_IFACE = "org.antigravity.cua.KWinBridge"
KWIN_BRIDGE_XML = f"""
<node>
  <interface name="{KWIN_BRIDGE_IFACE}">
    <method name="Report">
      <arg type="s" name="reqId" direction="in"/>
      <arg type="s" name="payload" direction="in"/>
    </method>
  </interface>
</node>
"""


def parse_kscreen_doctor_json(raw_json: str) -> Tuple[List[Dict[str, Any]], Dict[str, int], Dict[str, int]]:
    """Parse `kscreen-doctor -j` output into (monitors, primary, virtualScreen)."""
    data = json.loads(raw_json)
    outputs = data.get("outputs", [])
    monitors: List[Dict[str, Any]] = []
    primary_idx = 0
    best_priority = 999999

    for out in outputs:
        if not out.get("connected") or not out.get("enabled"):
            continue
        pos = out.get("pos") or {}
        size = out.get("size") or {}
        w = int(size.get("width", 0))
        h = int(size.get("height", 0))
        if w <= 0 or h <= 0:
            continue
        prio = int(out.get("priority", 999))
        idx = len(monitors)
        is_primary = False
        if prio < best_priority:
            best_priority = prio
            primary_idx = idx
        monitors.append({
            "index": idx,
            "name": str(out.get("name", f"output-{idx}")),
            "primary": is_primary,
            "x": int(pos.get("x", 0)),
            "y": int(pos.get("y", 0)),
            "width": w,
            "height": h,
        })

    if monitors:
        monitors[primary_idx]["primary"] = True
        p = monitors[primary_idx]
        primary = {"x": p["x"], "y": p["y"], "width": p["width"], "height": p["height"]}
    else:
        primary = {"x": 0, "y": 0, "width": 1920, "height": 1080}

    return monitors, primary, compute_virtual_screen(monitors)


def capture_portal_screenshot_image() -> Any:
    """Fallback screenshot via org.freedesktop.portal.Screenshot (non-interactive)."""
    from gi.repository import Gio, GLib
    from PIL import Image
    import urllib.parse

    bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    tok = uuid.uuid4().hex
    predicted_path = predict_portal_request_path(bus.get_unique_name(), tok)
    done = threading.Event()
    holder: Dict[str, Any] = {"code": 2, "results": {}}

    def _on_response(_conn, _sender, _path, _iface, _sig, params):
        code, results = params.unpack()
        holder["code"] = int(code)
        holder["results"] = dict(results)
        done.set()

    # Subscribe BEFORE calling Screenshot so fast responses cannot race and be lost.
    sub_id = bus.signal_subscribe(
        "org.freedesktop.portal.Desktop",
        "org.freedesktop.portal.Request",
        "Response",
        predicted_path,
        None,
        Gio.DBusSignalFlags.NONE,
        _on_response,
    )
    try:
        res_var = bus.call_sync(
            "org.freedesktop.portal.Desktop",
            "/org/freedesktop/portal/desktop",
            "org.freedesktop.portal.Screenshot",
            "Screenshot",
            GLib.Variant("(sa{sv})", ("", {
                "handle_token": GLib.Variant("s", tok),
                "interactive": GLib.Variant("b", False),
            })),
            GLib.VariantType("(o)"),
            Gio.DBusCallFlags.NONE,
            5000,
            None,
        )
        req_path = res_var.unpack()[0]
        if req_path != predicted_path:
            bus.signal_unsubscribe(sub_id)
            sub_id = bus.signal_subscribe(
                "org.freedesktop.portal.Desktop",
                "org.freedesktop.portal.Request",
                "Response",
                req_path,
                None,
                Gio.DBusSignalFlags.NONE,
                _on_response,
            )
        ctx = GLib.MainContext.default()
        deadline = time.monotonic() + 15.0
        while not done.is_set() and time.monotonic() < deadline:
            ctx.iteration(False)
            if not done.is_set():
                time.sleep(0.01)
        if not done.is_set():
            raise TimeoutError("Portal Screenshot timed out.")
        if holder["code"] != 0 or "uri" not in holder["results"]:
            raise RuntimeError("Portal Screenshot denied or failed.")
        uri = str(holder["results"]["uri"])
        parsed = urllib.parse.urlparse(uri)
        file_path = urllib.parse.unquote(parsed.path)
        try:
            with Image.open(file_path) as im:
                return im.copy()
        finally:
            try:
                if file_path.startswith(tempfile.gettempdir()) and os.path.exists(file_path):
                    os.unlink(file_path)
            except OSError:
                pass
    finally:
        bus.signal_unsubscribe(sub_id)


class KWinBridge:
    """Private session D-Bus callback receiver for ephemeral Plasma 6 KWin JS scripts."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._pending: Dict[str, Tuple[threading.Event, List[str]]] = {}
        self._bus = None
        self._loop = None
        self._thread: Optional[threading.Thread] = None
        self._reg_id: Optional[int] = None
        self._unique_name: Optional[str] = None
        self._started = False
        atexit.register(self.close)

    def _ensure_started(self) -> None:
        with self._lock:
            if self._started:
                return
            from gi.repository import Gio, GLib

            self._bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
            self._unique_name = self._bus.get_unique_name()
            node_info = Gio.DBusNodeInfo.new_for_xml(KWIN_BRIDGE_XML)
            iface_info = node_info.lookup_interface(KWIN_BRIDGE_IFACE)

            def _method_call(_conn, _sender, _path, _iface, method_name, params, invocation):
                if method_name == "Report":
                    req_id, payload = params.unpack()
                    with self._lock:
                        entry = self._pending.get(req_id)
                        if entry is not None:
                            entry[1].append(payload)
                            entry[0].set()
                    invocation.return_value(None)
                else:
                    invocation.return_dbus_error("org.freedesktop.DBus.Error.UnknownMethod", method_name)

            self._reg_id = self._bus.register_object(
                KWIN_BRIDGE_PATH,
                iface_info,
                _method_call,
                None,
                None,
            )
            self._loop = GLib.MainLoop()
            self._thread = threading.Thread(target=self._loop.run, name="cua-kwin-bridge", daemon=True)
            self._thread.start()
            self._started = True

    def run_script(self, js_body: str, timeout_s: float = 1.8) -> str:
        """Execute an ephemeral KWin JS script and return the JSON payload reported back."""
        from gi.repository import Gio, GLib

        self._ensure_started()
        assert self._bus is not None and self._unique_name is not None

        req_id = uuid.uuid4().hex
        plugin_name = f"cua_tmp_{req_id[:12]}"
        safe_dir = get_safe_capture_dir()
        script_path = os.path.join(safe_dir, f"kwin-{req_id}.js")

        wrapped_js = (
            f"var __cuaReqId = {json.dumps(req_id)};\n"
            f"var __cuaBus = {json.dumps(self._unique_name)};\n"
            "function __cuaReport(obj) {\n"
            f"  callDBus(__cuaBus, {json.dumps(KWIN_BRIDGE_PATH)}, {json.dumps(KWIN_BRIDGE_IFACE)}, 'Report', __cuaReqId, JSON.stringify(obj));\n"
            "}\n"
            "try {\n"
            f"{js_body}\n"
            "} catch (e) {\n"
            "  __cuaReport({ error: String(e) });\n"
            "}\n"
        )

        event = threading.Event()
        bucket: List[str] = []
        with self._lock:
            self._pending[req_id] = (event, bucket)

        loaded = False
        try:
            create_exclusive_private_file(script_path, wrapped_js.encode("utf-8"))

            res = self._bus.call_sync(
                "org.kde.KWin",
                "/Scripting",
                "org.kde.kwin.Scripting",
                "loadScript",
                GLib.Variant("(ss)", (script_path, plugin_name)),
                GLib.VariantType("(i)"),
                Gio.DBusCallFlags.NONE,
                2000,
                None,
            )
            script_id = int(res.unpack()[0])
            if script_id < 0:
                raise RuntimeError("KWin loadScript rejected ephemeral script.")
            loaded = True

            self._bus.call_sync(
                "org.kde.KWin",
                f"/Scripting/Script{script_id}",
                "org.kde.kwin.Script",
                "run",
                None,
                None,
                Gio.DBusCallFlags.NONE,
                2000,
                None,
            )

            if not event.wait(timeout=timeout_s):
                raise TimeoutError("Timed out waiting for KWin script callback.")
            return bucket[0] if bucket else "{}"
        finally:
            with self._lock:
                self._pending.pop(req_id, None)
            if loaded and self._bus is not None:
                try:
                    self._bus.call_sync(
                        "org.kde.KWin",
                        "/Scripting",
                        "org.kde.kwin.Scripting",
                        "unloadScript",
                        GLib.Variant("(s)", (plugin_name,)),
                        GLib.VariantType("(b)"),
                        Gio.DBusCallFlags.NONE,
                        1500,
                        None,
                    )
                except Exception as ex:
                    log_err(f"unloadScript cleanup warning: {ex}")
            try:
                if os.path.exists(script_path):
                    os.unlink(script_path)
            except OSError:
                pass

    def close(self) -> None:
        with self._lock:
            if not self._started:
                return
            self._started = False
            if self._bus is not None and self._reg_id is not None:
                try:
                    self._bus.unregister_object(self._reg_id)
                except Exception:
                    pass
                self._reg_id = None
            if self._loop is not None:
                try:
                    self._loop.quit()
                except Exception:
                    pass
                self._loop = None


class KdeWaylandDisplay:
    """KDE Plasma 6 Wayland display/window/cursor/screenshot adapter."""

    def __init__(self) -> None:
        self.display_server = "wayland"
        self.compositor = "kde-plasma6"
        self._bridge = KWinBridge()
        self._cursor_cache: Tuple[float, Dict[str, int]] = (0.0, {"x": 0, "y": 0})
        self._screen_cache: Tuple[float, Tuple[List[Dict[str, Any]], Dict[str, int], Dict[str, int]]] = (
            0.0, ([], {"x": 0, "y": 0, "width": 1920, "height": 1080}, {"x": 0, "y": 0, "width": 1920, "height": 1080})
        )
        self.can_screenshot = has_pillow() and (bool(shutil.which("spectacle")) or self._has_portal_screenshot())
        self.can_failsafe = True
        self.has_window_geometry = True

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
        if shutil.which("kscreen-doctor"):
            res = run_cmd(["kscreen-doctor", "-j"], timeout=2.5)
            if res.returncode == 0 and res.stdout:
                parsed = parse_kscreen_doctor_json(res.stdout.decode("utf-8", errors="replace"))
                self._screen_cache = (now, parsed)
                return parsed
        img = self.capture_desktop_image()
        w, h = img.size
        mon = [{"index": 0, "name": "default", "primary": True, "x": 0, "y": 0, "width": w, "height": h}]
        prim = {"x": 0, "y": 0, "width": w, "height": h}
        parsed = (mon, prim, dict(prim))
        self._screen_cache = (now, parsed)
        return parsed

    def get_virtual_screen(self) -> Dict[str, int]:
        return self.get_monitors(cache_ms=2000)[2]

    def get_cursor(self, cache_ms: int = 0) -> Dict[str, int]:
        now = time.monotonic()
        if cache_ms > 0 and self._cursor_cache[0] > 0 and (now - self._cursor_cache[0]) * 1000.0 < cache_ms:
            return dict(self._cursor_cache[1])
        js = "var p = workspace.cursorPos; __cuaReport({ x: Math.round(p.x), y: Math.round(p.y) });"
        raw = self._bridge.run_script(js, timeout_s=1.5)
        data = json.loads(raw)
        if "error" in data:
            raise RuntimeError(f"KWin cursor query failed: {data['error']}")
        cur = {"x": int(data.get("x", 0)), "y": int(data.get("y", 0))}
        self._cursor_cache = (now, cur)
        return dict(cur)

    def list_windows(self) -> List[Dict[str, Any]]:
        js = """
var active = workspace.activeWindow;
var activeId = active ? String(active.internalId) : "";
var arr = [];
var wins = workspace.windowList();
for (var i = 0; i < wins.length; i++) {
  var w = wins[i];
  if (!w || w.deleted) continue;
  if (w.desktopWindow || w.dock || w.popupWindow || w.splash || w.notification || w.tooltip) continue;
  var title = String(w.caption || "").trim();
  if (title.length === 0) continue;
  var g = w.frameGeometry;
  var cg = w.clientGeometry || g;
  var gw = Math.round(g.width);
  var gh = Math.round(g.height);
  if (gw <= 0 || gh <= 0) continue;
  var idStr = String(w.internalId);
  arr.push({
    internalId: idStr,
    title: title,
    resourceClass: String(w.resourceClass || ""),
    pid: Number(w.pid || 0),
    x: Math.round(g.x),
    y: Math.round(g.y),
    width: gw,
    height: gh,
    clientX: Math.round(cg.x),
    clientY: Math.round(cg.y),
    minimized: Boolean(w.minimized),
    focused: (idStr === activeId)
  });
}
__cuaReport({ windows: arr });
"""
        raw = self._bridge.run_script(js, timeout_s=2.0)
        data = json.loads(raw)
        if "error" in data:
            raise RuntimeError(f"KWin list_windows failed: {data['error']}")
        out: List[Dict[str, Any]] = []
        for w in data.get("windows", []):
            pid = int(w.get("pid", 0))
            proc = get_process_name(pid) or str(w.get("resourceClass", ""))
            out.append({
                "windowId": f"kwin:{w['internalId']}",
                "title": str(w.get("title", "")),
                "process": proc,
                "pid": pid,
                "x": int(w.get("x", 0)),
                "y": int(w.get("y", 0)),
                "width": int(w.get("width", 0)),
                "height": int(w.get("height", 0)),
                "clientX": int(w.get("clientX", w.get("x", 0))),
                "clientY": int(w.get("clientY", w.get("y", 0))),
                "minimized": bool(w.get("minimized", False)),
                "focused": bool(w.get("focused", False)),
            })
        return out

    def focus_window(self, req: Dict[str, Any]) -> Dict[str, Any]:
        windows = self.list_windows()
        target = match_window(windows, req)
        if not target:
            raise RuntimeError("No matching visible window found.")
        wid = target["windowId"]
        raw_id = wid[5:] if wid.startswith("kwin:") else wid
        js = f"""
var targetId = {json.dumps(raw_id)};
var wins = workspace.windowList();
var found = null;
for (var i = 0; i < wins.length; i++) {{
  if (wins[i] && String(wins[i].internalId) === targetId) {{
    found = wins[i];
    break;
  }}
}}
if (!found) {{
  __cuaReport({{ found: false, focused: false }});
}} else {{
  if (found.minimized) found.minimized = false;
  workspace.activeWindow = found;
  var ok = (workspace.activeWindow && String(workspace.activeWindow.internalId) === targetId);
  __cuaReport({{ found: true, focused: Boolean(ok), minimized: Boolean(found.minimized) }});
}}
"""
        raw = self._bridge.run_script(js, timeout_s=2.0)
        data = json.loads(raw)
        if "error" in data:
            raise RuntimeError(f"KWin focus_window failed: {data['error']}")
        if not data.get("found"):
            raise RuntimeError(f"Window disappeared before focus: {target['title']}")
        target["focused"] = bool(data.get("focused", False))
        target["minimized"] = bool(data.get("minimized", False))
        if not target["focused"]:
            raise RuntimeError(f"Failed to focus window: {target['title']}")
        return target

    def capture_desktop_image(self) -> Any:
        from PIL import Image

        if shutil.which("spectacle"):
            safe_dir = get_safe_capture_dir()
            tmp_path = os.path.join(safe_dir, f"cap-{uuid.uuid4().hex}.png")
            try:
                res = run_cmd(["spectacle", "-b", "-n", "-f", "-o", tmp_path], timeout=8.0)
                if res.returncode == 0 and os.path.exists(tmp_path) and os.path.getsize(tmp_path) > 0:
                    with Image.open(tmp_path) as im:
                        return im.copy()
                err = res.stderr.decode("utf-8", errors="replace").strip()
                log_err(f"spectacle failed (rc={res.returncode}): {err}")
            finally:
                try:
                    if os.path.exists(tmp_path):
                        os.unlink(tmp_path)
                except OSError:
                    pass
        return capture_portal_screenshot_image()

    def close(self) -> None:
        self._bridge.close()
