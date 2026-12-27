"""Universal AT-SPI2 accessibility adapter using gi.repository.Atspi 2.0.

Never mutates system accessibility settings. Handles Wayland coordinate offset
correction when AT-SPI reports window-relative extents at (0, 0).
"""

from __future__ import annotations

import collections
import math
import time
from typing import Any, Dict, List, Optional, Tuple

from .common import clamp, contains_ignore_case, get_process_name, log_err

MAX_TOTAL_VALUE_CHARS = 8000


# Map AT-SPI role names to UIA-compatible canonical control type names.
ROLE_MAP: Dict[str, str] = {
    "push button": "Button",
    "toggle button": "Button",
    "button": "Button",
    "text": "Edit",
    "entry": "Edit",
    "password text": "Edit",
    "menu item": "MenuItem",
    "check menu item": "MenuItem",
    "radio menu item": "MenuItem",
    "menu": "Menu",
    "menu bar": "MenuBar",
    "page tab": "TabItem",
    "page tab list": "Tab",
    "list item": "ListItem",
    "list": "List",
    "check box": "CheckBox",
    "radio button": "RadioButton",
    "combo box": "ComboBox",
    "link": "Hyperlink",
    "label": "Text",
    "static": "Text",
    "heading": "Text",
    "paragraph": "Text",
    "tree item": "TreeItem",
    "tree table": "Tree",
    "slider": "Slider",
    "spin button": "Spinner",
    "tool bar": "ToolBar",
    "panel": "Pane",
    "document web": "Document",
    "document frame": "Document",
    "frame": "Window",
    "dialog": "Window",
    "window": "Window",
    "table cell": "DataItem",
    "table": "Table",
    "scroll bar": "ScrollBar",
    "image": "Image",
}

_INVOKE_ACTION_PRIORITY = ("click", "press", "activate", "jump", "open", "toggle")
# Containers that some toolkits (e.g. GTK3 on Wayland) mark SHOWING=False while
# their open popup children remain SHOWING=True.
_PRUNE_EXEMPT_CONTAINER_ROLES = frozenset({"menu bar"})


def normalize_role(role_name: str) -> str:
    low = (role_name or "").strip().lower()
    if low in ROLE_MAP:
        return ROLE_MAP[low]
    return role_name.title().replace(" ", "") if role_name else "Custom"


class AtspiAdapter:
    """Read and invoke native Linux desktop UI elements via AT-SPI2."""

    def __init__(self) -> None:
        self._Atspi = None
        self.available = False
        self.can_invoke = False
        self.is_enabled = False
        self.last_nodes_visited: int = 0
        self._init()

    def _read_a11y_enabled(self) -> bool:
        try:
            from gi.repository import Gio, GLib

            bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
            res = bus.call_sync(
                "org.a11y.Bus",
                "/org/a11y/bus",
                "org.freedesktop.DBus.Properties",
                "Get",
                GLib.Variant("(ss)", ("org.a11y.Status", "IsEnabled")),
                GLib.VariantType("(v)"),
                Gio.DBusCallFlags.NONE,
                1000,
                None,
            )
            return bool(res.unpack()[0])
        except Exception:
            return False

    def _init(self) -> None:
        try:
            import gi

            gi.require_version("Atspi", "2.0")
            from gi.repository import Atspi

            desktop = Atspi.get_desktop(0)
            if desktop is not None:
                self._Atspi = Atspi
                self.available = True
                self.can_invoke = True
                self.is_enabled = self._read_a11y_enabled()
        except Exception as ex:
            log_err(f"AT-SPI2 unavailable: {ex}")

    def list_windows_fallback(self) -> List[Dict[str, Any]]:
        """Enumerate top-level AT-SPI frames for compositors without native window list APIs."""
        if not self.available or self._Atspi is None:
            return []
        Atspi = self._Atspi
        out: List[Dict[str, Any]] = []
        try:
            desktop = Atspi.get_desktop(0)
            for i in range(desktop.get_child_count()):
                app = desktop.get_child_at_index(i)
                if app is None:
                    continue
                app_name = app.get_name() or ""
                try:
                    pid = int(app.get_process_id())
                except Exception:
                    pid = 0
                proc = get_process_name(pid) or app_name
                for j in range(app.get_child_count()):
                    win = app.get_child_at_index(j)
                    if win is None:
                        continue
                    title = (win.get_name() or "").strip()
                    if not title:
                        continue
                    try:
                        ext = win.get_extents(Atspi.CoordType.SCREEN)
                        x, y, w, h = int(ext.x), int(ext.y), int(ext.width), int(ext.height)
                    except Exception:
                        x, y, w, h = 0, 0, 0, 0
                    if w <= 0 or h <= 0:
                        continue
                    focused = False
                    try:
                        ss = win.get_state_set()
                        focused = bool(ss and ss.contains(Atspi.StateType.ACTIVE))
                    except Exception:
                        pass
                    out.append({
                        "windowId": f"atspi:{pid}:{j}",
                        "title": title,
                        "process": proc,
                        "pid": pid,
                        "x": x,
                        "y": y,
                        "width": w,
                        "height": h,
                        "minimized": False,
                        "focused": focused,
                    })
        except Exception as ex:
            log_err(f"AT-SPI list_windows_fallback error: {ex}")
        return out

    def _find_target_accessible(self, target_window: Optional[Dict[str, Any]], deadline: Optional[float] = None) -> Tuple[Optional[Any], str, bool]:
        """Locate the AT-SPI root accessible matching target_window (or active frame).

        Returns (accessible_node, matched_title, timed_out).
        """
        if not self.available or self._Atspi is None:
            return None, "", False
        Atspi = self._Atspi
        desktop = Atspi.get_desktop(0)
        want_pid = int(target_window.get("pid", 0)) if target_window else 0
        want_title = str(target_window.get("title", "")).strip() if target_window else ""
        want_proc = str(target_window.get("process", "")).strip() if target_window else ""

        best_node = None
        best_score = -1
        best_title = ""
        timed_out = False

        n_apps = desktop.get_child_count()
        for i in range(n_apps):
            if deadline is not None and time.monotonic() >= deadline:
                timed_out = True
                break
            app = desktop.get_child_at_index(i)
            if app is None:
                continue
            try:
                app_pid = int(app.get_process_id())
            except Exception:
                app_pid = 0
            app_name = (app.get_name() or "").strip()

            n_wins = app.get_child_count()
            for j in range(n_wins):
                if deadline is not None and time.monotonic() >= deadline:
                    timed_out = True
                    break
                win = app.get_child_at_index(j)
                if win is None:
                    continue
                w_title = (win.get_name() or "").strip()
                score = 0

                if target_window:
                    if want_pid > 0 and app_pid == want_pid:
                        score += 50
                    if want_title and w_title and contains_ignore_case(w_title, want_title):
                        score += 40
                    if want_title and w_title and contains_ignore_case(want_title, w_title):
                        score += 20
                    if want_proc and app_name and contains_ignore_case(app_name, want_proc):
                        score += 15
                    if score == 0:
                        continue
                else:
                    try:
                        ss = win.get_state_set()
                        if ss and ss.contains(Atspi.StateType.ACTIVE):
                            score += 100
                    except Exception:
                        pass
                    if w_title:
                        score += 10

                if score > best_score:
                    best_score = score
                    best_node = win
                    best_title = w_title or app_name
            if timed_out:
                break

        return best_node, best_title, timed_out

    def _compute_wayland_offset(self, root: Any, target_window: Optional[Dict[str, Any]]) -> Tuple[int, int]:
        """Apply compositor client origin when AT-SPI reports root extents at (0, 0) on Wayland."""
        if not target_window or self._Atspi is None:
            return (0, 0)
        wx = int(target_window.get("clientX", target_window.get("x", 0)))
        wy = int(target_window.get("clientY", target_window.get("y", 0)))
        if wx == 0 and wy == 0:
            return (0, 0)
        try:
            ext = root.get_extents(self._Atspi.CoordType.SCREEN)
            if int(ext.x) == 0 and int(ext.y) == 0:
                return (wx, wy)
        except Exception:
            pass
        return (0, 0)

    def _is_password_node(self, node: Any, raw_role: str) -> bool:
        if (raw_role or "").strip().lower() == "password text":
            return True
        try:
            role_enum = getattr(getattr(self._Atspi, "Role", None), "PASSWORD_TEXT", None)
            if role_enum is not None and node.get_role() == role_enum:
                return True
        except Exception:
            return True
        return False

    def _read_node_value(
        self,
        node: Any,
        raw_role: str,
        max_len: int,
        remaining_budget: int,
    ) -> Tuple[Optional[str], bool]:
        if self._is_password_node(node, raw_role):
            return None, False

        has_empty_text = False
        try:
            text_iface = node.get_text_iface()
        except Exception:
            text_iface = None
        if text_iface is not None:
            char_count = -1
            try:
                char_count = int(self._Atspi.Text.get_character_count(text_iface))
            except Exception:
                char_count = -1
            if char_count == 0:
                has_empty_text = True
            elif char_count > 0:
                if remaining_budget <= 0:
                    return None, True
                limit = min(max_len, remaining_budget)
                end_offset = min(char_count, limit)
                try:
                    # Call via Atspi.Text to avoid PyGObject Atspi.Accessible.get_text() shadowing.
                    val = self._Atspi.Text.get_text(text_iface, 0, end_offset) or ""
                except Exception:
                    return None, False
                was_truncated = char_count > limit or len(val) > limit
                if len(val) > limit:
                    val = val[:limit]
                return (val, was_truncated) if val else (None, was_truncated)

        try:
            val_iface = node.get_value_iface()
        except Exception:
            val_iface = None
        if val_iface is not None:
            try:
                num = self._Atspi.Value.get_current_value(val_iface)
                if num is not None:
                    f = float(num)
                    if math.isfinite(f):
                        val = str(int(f)) if f.is_integer() else f"{f:g}"
                        if val:
                            if remaining_budget <= 0:
                                return None, True
                            limit = min(max_len, remaining_budget)
                            if len(val) > limit:
                                return val[:limit], True
                            return val, False
            except Exception:
                pass

        if has_empty_text:
            return "", False

        return None, False

    def walk_tree(
        self,
        target_window: Optional[Dict[str, Any]],
        *,
        max_depth: int = 4,
        max_nodes: int = 120,
        timeout_ms: int = 2000,
        query: str = "",
        control_type: str = "",
        only_interactive: bool = True,
        include_value: bool = False,
        max_value_length: int = 200,
    ) -> Tuple[List[Dict[str, Any]], List[Any], bool, str, int]:
        """BFS walk AT-SPI tree. Returns (elements, accessible_nodes, truncated, matched_title, elapsed_ms)."""
        if not self.available or self._Atspi is None:
            raise RuntimeError("AT-SPI2 accessibility engine is unavailable.")
        Atspi = self._Atspi
        self.last_nodes_visited = 0
        t0 = time.monotonic()
        timeout_s = clamp(int(timeout_ms), 100, 5000) / 1000.0
        deadline = t0 + timeout_s

        root, matched_title, find_timed_out = self._find_target_accessible(target_window, deadline=deadline)
        if root is None:
            if find_timed_out:
                label = (target_window.get("title") or target_window.get("process") or "target window") if target_window else "active window"
                raise TimeoutError(f"AT-SPI2 timeout after {round((time.monotonic() - t0) * 1000)}ms while locating target window ({label}).")
            self.is_enabled = self._read_a11y_enabled()
            return [], [], False, matched_title or (target_window.get("title", "") if target_window else ""), round((time.monotonic() - t0) * 1000)

        off_x, off_y = self._compute_wayland_offset(root, target_window)
        max_depth = clamp(int(max_depth), 1, 20)
        max_nodes = clamp(int(max_nodes), 1, 400)
        max_value_length = clamp(int(max_value_length), 1, 2000)
        remaining_value_budget = MAX_TOTAL_VALUE_CHARS
        q_trim = (query or "").strip()
        type_low = (control_type or "").strip().lower()

        # Disable hidden-subtree pruning when the root window itself lacks SHOWING (e.g. toolkits that omit it).
        prune_hidden = False
        if only_interactive:
            try:
                root_ss = root.get_state_set()
                if root_ss is not None and bool(root_ss.contains(Atspi.StateType.SHOWING)):
                    prune_hidden = True
            except Exception:
                prune_hidden = False

        elements: List[Dict[str, Any]] = []
        matched_nodes: List[Any] = []
        truncated = find_timed_out
        nodes_visited = 0

        queue = collections.deque([(root, 0)])
        while queue:
            if (time.monotonic() - t0) >= timeout_s or len(elements) >= max_nodes:
                truncated = True
                break

            node, depth = queue.popleft()
            if depth > 0:
                nodes_visited += 1
                name = ""
                raw_role = ""
                auto_id = ""
                enabled = True
                focused = False
                offscreen = False
                bx = by = bw = bh = 0
                has_bounds = False

                # Check state/SHOWING first to avoid costly D-Bus calls on hidden subtrees.
                try:
                    ss = node.get_state_set()
                    if ss is not None:
                        enabled = bool(ss.contains(Atspi.StateType.ENABLED) or ss.contains(Atspi.StateType.SENSITIVE))
                        focused = bool(ss.contains(Atspi.StateType.FOCUSED))
                        offscreen = not bool(ss.contains(Atspi.StateType.SHOWING))
                except Exception:
                    pass

                traverse_only = False
                if prune_hidden and offscreen:
                    try:
                        raw_role = (node.get_role_name() or "").strip()
                    except Exception:
                        raw_role = ""
                    if raw_role.lower() not in _PRUNE_EXEMPT_CONTAINER_ROLES:
                        continue
                    traverse_only = True

                if not traverse_only:
                    try:
                        name = (node.get_name() or "").strip()
                    except Exception:
                        pass
                    try:
                        raw_role = (node.get_role_name() or "").strip()
                    except Exception:
                        pass
                    try:
                        auto_id = (node.get_accessible_id() or "").strip()
                    except Exception:
                        pass
                    try:
                        ext = node.get_extents(Atspi.CoordType.SCREEN)
                        if ext.width > 0 and ext.height > 0:
                            bx = int(ext.x) + off_x
                            by = int(ext.y) + off_y
                            bw = int(ext.width)
                            bh = int(ext.height)
                            has_bounds = True
                    except Exception:
                        pass

                    ctrl_type = normalize_role(raw_role)
                    skip = False
                    if only_interactive:
                        if offscreen or not has_bounds or (not name and not auto_id):
                            skip = True
                    if not skip and q_trim:
                        if not (contains_ignore_case(name, q_trim) or contains_ignore_case(auto_id, q_trim)):
                            skip = True
                    if not skip and type_low:
                        if ctrl_type.lower() != type_low and raw_role.lower() != type_low:
                            skip = True

                    if not skip:
                        item: Dict[str, Any] = {
                            "name": name,
                            "controlType": ctrl_type,
                            "automationId": auto_id,
                            "enabled": enabled,
                            "focused": focused,
                            "depth": depth,
                        }
                        if has_bounds:
                            item["bounds"] = {"x": bx, "y": by, "width": bw, "height": bh}
                            item["center"] = {"x": bx + bw // 2, "y": by + bh // 2}
                        if include_value:
                            val, val_trunc = self._read_node_value(node, raw_role, max_value_length, remaining_value_budget)
                            if val is not None:
                                item["value"] = val
                                remaining_value_budget -= len(val)
                            if val_trunc:
                                item["valueTruncated"] = True
                        elements.append(item)
                        matched_nodes.append(node)

            if depth < max_depth and (time.monotonic() - t0) < timeout_s:
                try:
                    count = node.get_child_count()
                    # Cap runaway DOM subtrees gently
                    for ci in range(min(count, 250)):
                        if (time.monotonic() - t0) >= timeout_s:
                            truncated = True
                            break
                        ch = node.get_child_at_index(ci)
                        if ch is not None:
                            queue.append((ch, depth + 1))
                except Exception:
                    pass

        elapsed_ms = round((time.monotonic() - t0) * 1000)
        self.last_nodes_visited = nodes_visited
        if not elements:
            self.is_enabled = self._read_a11y_enabled()
        return elements, matched_nodes, truncated, matched_title, elapsed_ms

    def invoke_element(self, node: Any) -> bool:
        """Invoke a known safe action via AT-SPI Action interface (never blindly runs action 0)."""
        try:
            action_iface = node.get_action_iface()
            if action_iface is None:
                return False
            n = int(action_iface.get_n_actions())
            if n <= 0:
                return False
            chosen = -1
            for idx in range(n):
                aname = (action_iface.get_action_name(idx) or "").strip().lower()
                if aname in _INVOKE_ACTION_PRIORITY:
                    chosen = idx
                    break
            if chosen < 0:
                return False
            return bool(action_iface.do_action(chosen))
        except Exception as ex:
            log_err(f"AT-SPI invoke failed: {ex}")
            return False
