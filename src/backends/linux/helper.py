#!/usr/bin/env python3
"""Universal Linux Backend Daemon (Protocol v1) for fast-computer-use-mcp.

Auto-selects the best display, input, and accessibility adapters for:
  - KDE Plasma 6 Wayland (KWin D-Bus scripting + kscreen-doctor + spectacle)
  - X11 (libX11 EWMH + libXtst + xrandr — zero external tools)
  - Hyprland / Sway (hyprctl / swaymsg + grim)
  - GNOME / generic Wayland (Mutter DisplayConfig + Portal Screenshot/RemoteDesktop)
  - /dev/uinput (zero-popup Wayland/X11 input) with Portal RemoteDesktop fallback
  - AT-SPI2 native accessibility tree & Action invoke
"""

from __future__ import annotations

import json
import os
import shlex
import shutil
import signal
import subprocess
import sys
import time
from typing import Any, Dict, List, Optional

# Ensure package imports work when invoked as `python3 src/backends/linux/helper.py --daemon`
_THIS_DIR = os.path.dirname(os.path.abspath(__file__))
_SRC_DIR = os.path.dirname(os.path.dirname(_THIS_DIR))
if _SRC_DIR not in sys.path:
    sys.path.insert(0, _SRC_DIR)

from backends.linux.a11y_atspi import AtspiAdapter
from backends.linux.common import (
    PROTOCOL_VERSION,
    ClipboardManager,
    clamp,
    contains_ignore_case,
    log_err,
    match_window,
    process_screenshot_image,
)
from backends.linux.display_kde import KdeWaylandDisplay
from backends.linux.display_wayland import GenericWaylandDisplay, HyprlandDisplay, SwayDisplay
from backends.linux.display_x11 import X11DisplayAndInput
from backends.linux.input_portal import PortalInputBackend, is_portal_remote_desktop_available
from backends.linux.input_uinput import UinputInputBackend, is_uinput_writable
from backends.linux.keymap import XkbKeyMapper


_APP_ALIASES: Dict[str, List[str]] = {
    "notepad": ["kate", "gedit", "gnome-text-editor", "kwrite", "mousepad"],
    "calc": ["kcalc", "gnome-calculator", "galculator"],
    "calculator": ["kcalc", "gnome-calculator", "galculator"],
    "explorer": ["dolphin", "nautilus", "thunar", "nemo"],
    "files": ["dolphin", "nautilus", "thunar", "nemo"],
    "chrome": ["google-chrome", "chromium", "chromium-browser"],
    "firefox": ["firefox"],
    "code": ["code", "codium"],
    "terminal": ["konsole", "gnome-terminal", "ptyxis", "alacritty", "kitty", "xfce4-terminal"],
}


class LinuxCuaDaemon:
    def __init__(self) -> None:
        self.clipboard = ClipboardManager()
        self.keymap = XkbKeyMapper()
        self.a11y = AtspiAdapter()
        self.display: Any = None
        self.input: Any = None
        self._select_adapters()

    def _select_adapters(self) -> None:
        session_type = os.environ.get("XDG_SESSION_TYPE", "").strip().lower()
        desktop = os.environ.get("XDG_CURRENT_DESKTOP", "").strip().upper()
        has_wayland = bool(os.environ.get("WAYLAND_DISPLAY")) or session_type == "wayland"
        has_x11 = bool(os.environ.get("DISPLAY")) and not has_wayland

        if has_x11 or session_type == "x11":
            x11 = X11DisplayAndInput(self.clipboard, keymap=self.keymap)
            self.display = x11
            if x11.can_input:
                self.input = x11
            elif is_uinput_writable():
                self.input = UinputInputBackend(x11.get_virtual_screen, self.keymap, self.clipboard)
            return

        # Wayland compositors
        if "KDE" in desktop or os.environ.get("KDE_FULL_SESSION") == "true":
            self.display = KdeWaylandDisplay()
        elif os.environ.get("HYPRLAND_INSTANCE_SIGNATURE") and shutil.which("hyprctl"):
            self.display = HyprlandDisplay()
        elif os.environ.get("SWAYSOCK") and shutil.which("swaymsg"):
            self.display = SwayDisplay()
        else:
            self.display = GenericWaylandDisplay(get_atspi_windows=self.a11y.list_windows_fallback)

        # Input backend: prefer zero-popup /dev/uinput, fallback to xdg-desktop-portal RemoteDesktop
        if is_uinput_writable():
            self.input = UinputInputBackend(self.display.get_virtual_screen, self.keymap, self.clipboard)
        elif is_portal_remote_desktop_available():
            self.input = PortalInputBackend(self.display.get_virtual_screen, self.keymap, self.clipboard)
        else:
            self.input = None

    def _get_cursor(self, cache_ms: int = 0) -> Dict[str, int]:
        if getattr(self.display, "can_failsafe", False):
            try:
                return self.display.get_cursor(cache_ms=cache_ms)
            except Exception as ex:
                log_err(f"get_cursor fallback: {ex}")
        if self.input is not None:
            return dict(self.input.last_cursor)
        return {"x": 0, "y": 0}

    def _check_failsafe(self, req: Dict[str, Any], *, cache_ms: int = 0) -> None:
        if req.get("ignoreFailsafe"):
            return
        if not getattr(self.display, "can_failsafe", False):
            return
        cur = self._get_cursor(cache_ms=cache_ms)
        if cur["x"] <= 2 and cur["y"] <= 2:
            raise RuntimeError("FAILSAFE_TRIGGERED: Cursor is at top-left corner (0,0). Move cursor away to resume.")

    def _capabilities(self) -> Dict[str, bool]:
        has_input = self.input is not None
        return {
            "screenshot": bool(getattr(self.display, "can_screenshot", False)),
            "uiTree": bool(self.a11y.available),
            "uiInvoke": bool(self.a11y.can_invoke),
            "unicodeTyping": bool(has_input and (self.keymap.engine == "libxkbcommon" or getattr(self.input, "name", "") == "portal" or self.clipboard.available)),
            "clipboardPaste": bool(has_input and self.clipboard.available),
            "mouseDrag": bool(has_input),
            "openUrl": bool(shutil.which("xdg-open")),
            "launchApp": True,
            "failsafe": bool(getattr(self.display, "can_failsafe", False)),
            "releaseAll": bool(has_input),
            "windowGeometry": bool(getattr(self.display, "has_window_geometry", False)),
        }

    def _backend_info(self) -> Dict[str, Any]:
        return {
            "protocolVersion": PROTOCOL_VERSION,
            "platform": "linux",
            "displayServer": str(getattr(self.display, "display_server", "unknown")),
            "accessibilityEngine": "at-spi2" if self.a11y.available else "none",
            "capabilities": self._capabilities(),
        }

    def _require_input(self) -> Any:
        if self.input is None:
            raise RuntimeError(
                "No Linux input backend available. Grant read/write access to /dev/uinput or ensure xdg-desktop-portal RemoteDesktop is running."
            )
        return self.input

    def _resolve_target_window(self, req: Dict[str, Any], title_override: Optional[str] = None) -> Optional[Dict[str, Any]]:
        windows = self.display.list_windows()
        has_target = bool(
            str(req.get("windowId") or "").strip()
            or str(title_override or req.get("title") or "").strip()
            or str(req.get("process") or "").strip()
        )
        if has_target:
            hit = match_window(windows, req, title_override=title_override)
            if hit is None:
                raise RuntimeError("No matching visible window found.")
            return hit
        # Prefer focused window
        for w in windows:
            if w.get("focused"):
                return w
        return windows[0] if windows else None

    def dispatch(self, cmd: str, req: Dict[str, Any]) -> Any:
        if cmd == "backend_info":
            return self._backend_info()

        if cmd == "screen_info":
            monitors, primary, vs = self.display.get_monitors()
            info = self._backend_info()
            return {
                "protocolVersion": PROTOCOL_VERSION,
                "platform": "linux",
                "displayServer": info["displayServer"],
                "accessibilityEngine": info["accessibilityEngine"],
                "primary": primary,
                "virtualScreen": vs,
                "monitors": monitors,
                "cursor": self._get_cursor(),
            }

        if cmd == "list_windows":
            return self.display.list_windows()

        if cmd == "focus_window":
            return self.display.focus_window(req)

        if cmd == "screenshot":
            t_total0 = time.monotonic()
            monitors, primary, vs = self.display.get_monitors()
            window_title = str(req.get("windowTitle") or "").strip()
            if window_title:
                win = self._resolve_target_window(req, title_override=window_title)
                if not win:
                    raise RuntimeError(f"Window not found for screenshot: {window_title}")
                capture_rect = {
                    "x": int(win["x"]),
                    "y": int(win["y"]),
                    "width": int(win["width"]),
                    "height": int(win["height"]),
                }
            elif isinstance(req.get("region"), dict):
                reg = req["region"]
                capture_rect = {
                    "x": int(reg.get("x", 0)),
                    "y": int(reg.get("y", 0)),
                    "width": int(reg.get("width", 1)),
                    "height": int(reg.get("height", 1)),
                }
            elif req.get("monitor") is not None:
                idx = int(req["monitor"])
                if idx < 0 or idx >= len(monitors):
                    raise RuntimeError(f"Monitor index out of range: {idx}")
                m = monitors[idx]
                capture_rect = {"x": m["x"], "y": m["y"], "width": m["width"], "height": m["height"]}
            else:
                capture_rect = dict(primary)

            t_cap0 = time.monotonic()
            img_bounds = vs
            if hasattr(self.display, "capture_region_image"):
                img, img_bounds = self.display.capture_region_image(capture_rect)
            else:
                img = self.display.capture_desktop_image()
            capture_ms = (time.monotonic() - t_cap0) * 1000.0
            cur = self._get_cursor()
            return process_screenshot_image(
                img,
                img_bounds,
                capture_rect,
                cur,
                max_width=int(req.get("maxWidth", 1024)),
                fmt=str(req.get("format", "jpeg")),
                quality=int(req.get("quality", 78)),
                draw_cursor=bool(req.get("drawCursor", True)),
                draw_grid=bool(req.get("drawGrid", False)),
                save_path=req.get("savePath"),
                capture_ms=capture_ms,
                total_start=t_total0,
            )

        if cmd == "mouse_move":
            self._check_failsafe(req)
            inp = self._require_input()
            return inp.move(int(req.get("x", 0)), int(req.get("y", 0)))

        if cmd == "mouse_down":
            self._check_failsafe(req)
            inp = self._require_input()
            return inp.mouse_down(
                button=str(req.get("button", "left")),
                x=int(req["x"]) if req.get("x") is not None else None,
                y=int(req["y"]) if req.get("y") is not None else None,
            )

        if cmd == "mouse_up":
            self._check_failsafe(req)
            inp = self._require_input()
            return inp.mouse_up(
                button=str(req.get("button", "left")),
                x=int(req["x"]) if req.get("x") is not None else None,
                y=int(req["y"]) if req.get("y") is not None else None,
            )

        if cmd == "mouse_click":
            self._check_failsafe(req)
            inp = self._require_input()
            return inp.click(
                button=str(req.get("button", "left")),
                clicks=int(req.get("clicks", 1)),
                x=int(req["x"]) if req.get("x") is not None else None,
                y=int(req["y"]) if req.get("y") is not None else None,
                modifiers=req.get("modifiers"),
            )

        if cmd == "mouse_drag":
            self._check_failsafe(req)
            inp = self._require_input()
            return inp.drag(
                from_x=int(req.get("fromX", 0)),
                from_y=int(req.get("fromY", 0)),
                to_x=int(req.get("toX", 0)),
                to_y=int(req.get("toY", 0)),
                button=str(req.get("button", "left")),
                steps=int(req.get("steps", 15)),
                duration_ms=int(req.get("durationMs", 300)),
                modifiers=req.get("modifiers"),
                check_failsafe=lambda: self._check_failsafe(req, cache_ms=150),
            )

        if cmd == "mouse_scroll":
            self._check_failsafe(req)
            inp = self._require_input()
            return inp.scroll(
                delta=int(req.get("delta", 0)),
                horizontal=bool(req.get("horizontal", False)),
                x=int(req["x"]) if req.get("x") is not None else None,
                y=int(req["y"]) if req.get("y") is not None else None,
            )

        if cmd == "type_text":
            self._check_failsafe(req)
            inp = self._require_input()
            self.keymap.maybe_refresh_layout()
            return inp.type_text(
                text=str(req.get("text", "")),
                interval_ms=int(req.get("intervalMs", 5)),
                press_enter=bool(req.get("pressEnter", False)),
                mode=str(req.get("mode", "auto")),
                check_failsafe=lambda: self._check_failsafe(req, cache_ms=150),
            )

        if cmd == "press_key":
            self._check_failsafe(req)
            inp = self._require_input()
            return inp.press_key(
                keys=req.get("keys"),
                repeat=int(req.get("repeat", 1)),
                hold_ms=int(req.get("holdMs", 15)),
                check_failsafe=lambda: self._check_failsafe(req, cache_ms=150),
            )

        if cmd == "release_all":
            if self.input is None:
                return {"released": True, "releasedKeys": [], "releasedButtons": []}
            return self.input.release_all()

        if cmd == "ui_tree":
            target = self._resolve_target_window(req)
            include_value = bool(req.get("includeValue", False))
            max_value_length = clamp(int(req.get("maxValueLength", 200)), 1, 2000)
            elements, _nodes, truncated, matched_title, elapsed_ms = self.a11y.walk_tree(
                target,
                max_depth=int(req.get("maxDepth", 4)),
                max_nodes=int(req.get("maxNodes", 120)),
                timeout_ms=int(req.get("timeoutMs", 2000)),
                query=str(req.get("query", "")),
                control_type=str(req.get("controlType", "")),
                only_interactive=bool(req.get("onlyInteractive", True)),
                include_value=include_value,
                max_value_length=max_value_length,
            )
            if not getattr(self.display, "has_window_geometry", False):
                for el in elements:
                    el.pop("bounds", None)
                    el.pop("center", None)
            out_tree: Dict[str, Any] = {
                "windowId": target["windowId"] if target else "",
                "windowTitle": target["title"] if target else matched_title,
                "count": len(elements),
                "truncated": truncated,
                "elapsedMs": elapsed_ms,
                "elements": elements,
            }
            nodes_visited = getattr(self.a11y, "last_nodes_visited", None)
            if isinstance(nodes_visited, int) and not isinstance(nodes_visited, bool):
                out_tree["nodesVisited"] = nodes_visited
            if include_value and any(el.get("valueTruncated") for el in elements):
                out_tree["valueTruncated"] = True
            if not self.a11y.is_enabled:
                out_tree["warning"] = "org.a11y.Status.IsEnabled is false; Qt/Chromium apps may expose empty accessibility trees."
            return out_tree

        if cmd == "ui_click":
            self._check_failsafe(req)
            query = str(req.get("query", "")).strip()
            control_type = str(req.get("controlType", "")).strip()
            if not query and not control_type:
                raise RuntimeError("ui_click requires 'query' or 'controlType'.")
            target = self._resolve_target_window(req)
            use_invoke = bool(req.get("useInvoke", False))
            if target and (not use_invoke or target.get("minimized")):
                if not target.get("focused") or target.get("minimized"):
                    target = self.display.focus_window({"windowId": target["windowId"]})

            elements, nodes, trunc, _mtitle, _elapsed = self.a11y.walk_tree(
                target,
                max_depth=int(req.get("maxDepth", 6)),
                max_nodes=int(req.get("maxNodes", 200)),
                timeout_ms=int(req.get("timeoutMs", 2500)),
                query=query,
                control_type=control_type,
                only_interactive=True,
            )
            index = max(0, int(req.get("index", 0)))
            if not elements and trunc:
                raise TimeoutError(f"AT-SPI2 timeout while searching UI element for query='{query}', controlType='{control_type}'.")
            if not elements or index >= len(elements):
                raise RuntimeError(f"No matching UI element found for query='{query}', controlType='{control_type}', index={index}.")

            target_info = elements[index]
            target_node = nodes[index]
            button = str(req.get("button", "left"))
            clicks = clamp(int(req.get("clicks", 1)), 1, 3)

            if use_invoke and button.lower() == "left" and clicks == 1:
                if self.a11y.invoke_element(target_node):
                    return {"method": "invoke", "element": target_info}

            if "center" not in target_info:
                raise RuntimeError("Target UI element does not have clickable screen bounds.")
            if not getattr(self.display, "has_window_geometry", False):
                msg = (
                    "Element invoke failed or is unsupported, and coordinate-based ui_click is refused because compositor window geometry is unavailable on this Wayland session."
                    if use_invoke
                    else "Coordinate-based ui_click refused because compositor window geometry is unavailable on this Wayland session (use use_invoke: true)."
                )
                raise RuntimeError(msg)
            if target and not target.get("focused"):
                self.display.focus_window({"windowId": target["windowId"]})
            cx, cy = int(target_info["center"]["x"]), int(target_info["center"]["y"])
            inp = self._require_input()
            inp.click(button=button, clicks=clicks, x=cx, y=cy)
            return {"method": "mouse_click", "button": button, "clicks": clicks, "x": cx, "y": cy, "element": target_info}

        if cmd == "snapshot_text":
            t0 = time.monotonic()
            all_wins = self.display.list_windows()
            compact = []
            fg_win = None
            for w in all_wins:
                cw = {
                    "windowId": w["windowId"],
                    "title": w["title"],
                    "process": w["process"],
                    "focused": bool(w.get("focused", False)),
                    "minimized": bool(w.get("minimized", False)),
                }
                compact.append(cw)
                if fg_win is None and cw["focused"]:
                    fg_win = cw

            has_target = bool(
                str(req.get("windowId") or "").strip()
                or str(req.get("title") or "").strip()
                or str(req.get("process") or "").strip()
            )
            target = match_window(all_wins, req) if has_target else (next((w for w in all_wins if w.get("focused")), all_wins[0] if all_wins else None))
            if has_target and target is None:
                raise RuntimeError("No matching visible window found.")

            include_value = bool(req.get("includeValue", False))
            max_value_length = clamp(int(req.get("maxValueLength", 200)), 1, 2000)
            elements, _nodes, truncated, matched_title, _el_ms = self.a11y.walk_tree(
                target,
                max_depth=int(req.get("maxDepth", 4)),
                max_nodes=int(req.get("maxNodes", 80)),
                timeout_ms=int(req.get("timeoutMs", 1200)),
                query=str(req.get("query", "")),
                control_type=str(req.get("controlType", "")),
                only_interactive=True,
                include_value=include_value,
                max_value_length=max_value_length,
            )
            elapsed_ms = round((time.monotonic() - t0) * 1000)
            if not getattr(self.display, "has_window_geometry", False):
                for el in elements:
                    el.pop("bounds", None)
                    el.pop("center", None)
            snap_out: Dict[str, Any] = {
                "foreground": fg_win,
                "targetWindowId": target["windowId"] if target else "",
                "targetTitle": target["title"] if target else matched_title,
                "windows": compact,
                "count": len(elements),
                "truncated": truncated,
                "elapsedMs": elapsed_ms,
                "elements": elements,
            }
            nodes_visited = getattr(self.a11y, "last_nodes_visited", None)
            if isinstance(nodes_visited, int) and not isinstance(nodes_visited, bool):
                snap_out["nodesVisited"] = nodes_visited
            if include_value and any(el.get("valueTruncated") for el in elements):
                snap_out["valueTruncated"] = True
            if not self.a11y.is_enabled:
                snap_out["warning"] = "org.a11y.Status.IsEnabled is false; Qt/Chromium apps may expose empty accessibility trees."
            return snap_out

        if cmd == "open_url":
            self._check_failsafe(req)
            t0 = time.monotonic()
            url = str(req.get("url", "")).strip()
            if not url:
                raise RuntimeError("open_url requires a non-empty 'url'.")
            low = url.lower()
            if not (low.startswith("http://") or low.startswith("https://")):
                raise RuntimeError("open_url only allows http:// or https:// URLs.")
            opener = shutil.which("xdg-open")
            if not opener:
                raise RuntimeError("xdg-open not found.")
            subprocess.Popen(
                [opener, url],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
            return {"opened": True, "url": url, "elapsedMs": round((time.monotonic() - t0) * 1000)}

        if cmd == "launch_app":
            self._check_failsafe(req)
            t0 = time.monotonic()
            app = str(req.get("app", "")).strip()
            if not app:
                raise RuntimeError("launch_app requires a non-empty 'app'.")
            raw_args = str(req.get("args", "") or "").strip()
            focus_if_running = bool(req.get("focusIfRunning", True))

            if focus_if_running:
                key = app[:-4] if app.lower().endswith(".exe") else app
                for w in self.display.list_windows():
                    if contains_ignore_case(str(w.get("process", "")), key) or contains_ignore_case(str(w.get("title", "")), key):
                        focused = self.display.focus_window({"windowId": w["windowId"]})
                        return {
                            "action": "focused_existing",
                            "app": app,
                            "window": focused,
                            "elapsedMs": round((time.monotonic() - t0) * 1000),
                        }

            candidates = [app]
            if app.lower() in _APP_ALIASES:
                candidates.extend(_APP_ALIASES[app.lower()])
            exe = None
            for cand in candidates:
                if os.path.isabs(cand) and os.access(cand, os.X_OK):
                    exe = cand
                    break
                found = shutil.which(cand)
                if found:
                    exe = found
                    break
            if not exe:
                raise RuntimeError(f"Executable not found for app: {app}")
            cmd_list = [exe] + (shlex.split(raw_args) if raw_args else [])
            subprocess.Popen(
                cmd_list,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
            return {"action": "launched", "app": app, "executable": exe, "elapsedMs": round((time.monotonic() - t0) * 1000)}

        raise RuntimeError(f"Unknown command: {cmd}")

    def close(self) -> None:
        if self.input is not None and self.input is not self.display:
            try:
                self.input.close()
            except Exception:
                pass
        if self.display is not None:
            try:
                self.display.close()
            except Exception:
                pass


def _process_line(daemon: LinuxCuaDaemon, line: str) -> str:
    req_id: Any = None
    try:
        req = json.loads(line)
        if not isinstance(req, dict):
            raise RuntimeError("Invalid JSON request.")
        req_id = req.get("id")
        cmd = str(req.get("cmd", ""))
        result = daemon.dispatch(cmd, req)
        return json.dumps({"id": req_id, "ok": True, "result": result}, ensure_ascii=False)
    except Exception as ex:
        msg = f"{type(ex).__name__}: {ex}" if isinstance(ex, KeyError) or not str(ex) else str(ex)
        return json.dumps({"id": req_id, "ok": False, "error": msg}, ensure_ascii=False)


def main(argv: List[str]) -> int:
    for stream in (sys.stdin, sys.stdout):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass
    daemon = LinuxCuaDaemon()

    def _shutdown(_signum: int, _frame: Any) -> None:
        # Avoid acquiring locks inside signal handler; finally block performs daemon.close().
        raise SystemExit(0)

    signal.signal(signal.SIGINT, _shutdown)
    signal.signal(signal.SIGTERM, _shutdown)

    try:
        if len(argv) >= 2 and argv[0] == "--once":
            sys.stdout.write(_process_line(daemon, argv[1]) + "\n")
            sys.stdout.flush()
            return 0

        if len(argv) >= 1 and argv[0] == "--daemon":
            for raw_line in sys.stdin:
                line = raw_line.strip()
                if not line:
                    continue
                sys.stdout.write(_process_line(daemon, line) + "\n")
                sys.stdout.flush()
            return 0

        sys.stdout.write(json.dumps({"ok": False, "error": "Usage: helper.py --daemon | --once <json>"}) + "\n")
        sys.stdout.flush()
        return 1
    finally:
        daemon.close()


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
