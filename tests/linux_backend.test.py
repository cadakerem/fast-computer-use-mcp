"""Unit and Protocol v1 contract tests for the universal Linux backend."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC_DIR = os.path.join(REPO_ROOT, "src")
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)

from unittest import mock

from backends.linux.common import (
    ClipboardManager,
    contains_ignore_case,
    create_exclusive_private_file,
    get_paste_restore_delay_s,
    get_safe_capture_dir,
    match_window,
    parse_key_spec,
    parse_layout_from_qdbus_literal,
    predict_portal_request_path,
    process_screenshot_image,
    resolve_safe_save_path,
    scale_to_uinput_abs,
)
from backends.linux.input_uinput import UinputInputBackend
from backends.linux.display_kde import parse_kscreen_doctor_json
from backends.linux.display_wayland import (
    GenericWaylandDisplay,
    parse_hyprctl_monitors,
    parse_mutter_display_state,
    parse_sway_outputs,
)
from backends.linux.a11y_atspi import AtspiAdapter
from backends.linux.display_x11 import X11DisplayAndInput, parse_xrandr_output
from backends.linux.helper import LinuxCuaDaemon, _process_line
from backends.linux.keymap import KEY_KPPLUS, XkbKeyMapper, _parse_xkb_layout_name


REQUIRED_CAPS = (
    "screenshot",
    "uiTree",
    "uiInvoke",
    "unicodeTyping",
    "clipboardPaste",
    "mouseDrag",
    "openUrl",
    "launchApp",
    "failsafe",
    "releaseAll",
)


class CommonTests(unittest.TestCase):
    def test_turkish_case_insensitive_vectors(self):
        self.assertTrue(contains_ignore_case("IŞIK", "Işık"))
        self.assertTrue(contains_ignore_case("Işık", "IŞIK"))
        self.assertTrue(contains_ignore_case("indir", "İndir"))
        self.assertTrue(contains_ignore_case("İndir", "indir"))
        self.assertTrue(contains_ignore_case("KÜÇÜLT", "Küçült"))
        self.assertTrue(contains_ignore_case("Küçült", "KÜÇÜLT"))
        self.assertFalse(contains_ignore_case("Kapat", "Aç"))

    def test_parse_key_spec_ctrl_plus_plus(self):
        self.assertEqual(parse_key_spec("ctrl++"), ["ctrl", "+"])
        self.assertEqual(parse_key_spec("ctrl+shift+p"), ["ctrl", "shift", "p"])
        self.assertEqual(parse_key_spec("+"), ["+"])
        self.assertEqual(parse_key_spec(["Ctrl", "A"]), ["ctrl", "a"])

    def test_resolve_safe_save_path_confines_and_blocks_symlinks(self):
        safe_dir = get_safe_capture_dir()
        default_jpg = resolve_safe_save_path(None, use_png=False)
        self.assertTrue(default_jpg.startswith(safe_dir + os.sep))
        self.assertTrue(default_jpg.endswith("latest.jpg"))

        sub = resolve_safe_save_path(os.path.join(safe_dir, "nested", "shot.png"), use_png=True)
        self.assertTrue(sub.startswith(safe_dir + os.sep))

        with self.assertRaises(ValueError):
            resolve_safe_save_path(os.path.join(safe_dir, "..", "escape.png"), use_png=True)

        with self.assertRaises(ValueError):
            resolve_safe_save_path("/etc/passwd", use_png=False)

        with tempfile.TemporaryDirectory() as outside:
            link_path = os.path.join(safe_dir, "evil_link")
            try:
                os.symlink(outside, link_path)
                with self.assertRaises(ValueError):
                    resolve_safe_save_path(os.path.join(link_path, "out.png"), use_png=True)
            finally:
                if os.path.islink(link_path):
                    os.unlink(link_path)

    def test_multi_monitor_negative_scaling(self):
        vs = {"x": -1920, "y": 0, "width": 3840, "height": 1080}
        self.assertEqual(scale_to_uinput_abs(-1920, 0, vs), (0, 0))
        self.assertEqual(scale_to_uinput_abs(1919, 1079, vs), (32767, 32767))
        mx, my = scale_to_uinput_abs(0, 540, vs)
        self.assertGreater(mx, 16300)
        self.assertLess(mx, 16500)
        self.assertGreater(my, 16300)
        self.assertLess(my, 16500)

    def test_screenshot_processing_negative_origin_crop(self):
        from PIL import Image

        # Virtual screen: left monitor (-100,0,100x80) + right monitor (0,0,100x80)
        img = Image.new("RGB", (200, 80), (10, 20, 30))
        for x in range(100, 200):
            for y in range(80):
                img.putpixel((x, y), (200, 100, 50))
        vs = {"x": -100, "y": 0, "width": 200, "height": 80}
        cap = {"x": 0, "y": 0, "width": 100, "height": 80}
        res = process_screenshot_image(
            img, vs, cap, {"x": 50, "y": 40},
            max_width=0, fmt="png", draw_cursor=True, draw_grid=True,
        )
        self.assertEqual(res["imageWidth"], 100)
        self.assertEqual(res["imageHeight"], 80)
        self.assertEqual(res["mimeType"], "image/png")
        self.assertGreater(res["bytes"], 100)
        self.assertIn("timings", res)
        for key in ("captureMs", "resizeMs", "encodeMs", "totalMs"):
            self.assertIn(key, res["timings"])
            self.assertIsInstance(res["timings"][key], (int, float))
            self.assertGreaterEqual(res["timings"][key], 0)
        # Saved screenshot must be private (0600)
        mode = os.stat(res["savedPath"]).st_mode & 0o777
        self.assertEqual(mode, 0o600)

    def test_private_capture_dir_and_exclusive_file(self):
        safe_dir = get_safe_capture_dir()
        st = os.lstat(safe_dir)
        self.assertEqual(st.st_uid, os.getuid())
        self.assertEqual(st.st_mode & 0o077, 0)

        p = os.path.join(safe_dir, "test-excl.tmp")
        if os.path.exists(p):
            os.unlink(p)
        try:
            create_exclusive_private_file(p, b"secret")
            self.assertEqual(os.stat(p).st_mode & 0o777, 0o600)
            with self.assertRaises(FileExistsError):
                create_exclusive_private_file(p, b"overwrite")
        finally:
            if os.path.exists(p):
                os.unlink(p)

    def test_huge_region_is_clamped_to_virtual_screen(self):
        from PIL import Image

        img = Image.new("RGB", (200, 100), (10, 20, 30))
        vs = {"x": 0, "y": 0, "width": 200, "height": 100}
        res = process_screenshot_image(
            img, vs, {"x": -500, "y": -500, "width": 40000, "height": 40000},
            {"x": 10, "y": 10}, max_width=0, fmt="png", draw_cursor=False,
        )
        self.assertEqual(res["captureRect"], vs)
        self.assertEqual(res["imageWidth"], 200)
        self.assertEqual(res["imageHeight"], 100)

        with self.assertRaises(ValueError):
            process_screenshot_image(
                img, vs, {"x": 500, "y": 500, "width": 100, "height": 100},
                {"x": 0, "y": 0}, max_width=0, fmt="png",
            )

    def test_x11_capture_region_image_clamps_and_calls_xgetimage(self):
        import ctypes
        from backends.linux.display_x11 import _XImage

        disp = X11DisplayAndInput.__new__(X11DisplayAndInput)
        disp._dpy = 1
        disp._root = 2
        disp._screen = 0
        calls = []

        def fake_get_image(_dpy, _root, x, y, w, h, _plane, _fmt):
            calls.append((x, y, w, h))
            raw = (ctypes.c_ubyte * (w * h * 4))()
            xim = _XImage(width=w, height=h, bytes_per_line=w * 4, data=ctypes.cast(raw, ctypes.c_void_p).value)
            # Keep raw alive while fake_ptr is consumed inside capture_region_image.
            fake_get_image._keep = (raw, xim)
            return ctypes.pointer(xim)

        fake_x11 = mock.MagicMock()
        fake_x11.XDisplayWidth.return_value = 1280
        fake_x11.XDisplayHeight.return_value = 800
        fake_x11.XGetImage.side_effect = fake_get_image
        disp._x11 = fake_x11
        disp.get_virtual_screen = lambda: {"x": 0, "y": 0, "width": 1280, "height": 800}

        img, rect = disp.capture_region_image({"x": 100, "y": 80, "width": 320, "height": 220})
        self.assertEqual(calls[-1], (100, 80, 320, 220))
        self.assertEqual(rect, {"x": 100, "y": 80, "width": 320, "height": 220})
        self.assertEqual(img.size, (320, 220))

        img2, rect2 = disp.capture_region_image({"x": -50, "y": -20, "width": 5000, "height": 5000})
        self.assertEqual(calls[-1], (0, 0, 1280, 800))
        self.assertEqual(rect2, {"x": 0, "y": 0, "width": 1280, "height": 800})
        self.assertEqual(img2.size, (1280, 800))

        n_before = len(calls)
        with self.assertRaises(ValueError):
            disp.capture_region_image({"x": 2000, "y": 2000, "width": 100, "height": 100})
        self.assertEqual(len(calls), n_before)

    def test_predict_portal_request_path(self):
        self.assertEqual(
            predict_portal_request_path(":1.42", "abc123"),
            "/org/freedesktop/portal/desktop/request/1_42/abc123",
        )

    def test_clipboard_set_text_returns_false_on_nonzero_exit(self):
        cm = ClipboardManager.__new__(ClipboardManager)
        cm._backend = "xclip"
        fake_proc = mock.MagicMock()
        fake_proc.stdin = mock.MagicMock()
        fake_proc.wait.return_value = 1
        with mock.patch("backends.linux.common.subprocess.Popen", return_value=fake_proc):
            self.assertFalse(cm.set_text("secret"))
        fake_proc.wait.return_value = 0
        with mock.patch("backends.linux.common.subprocess.Popen", return_value=fake_proc):
            self.assertTrue(cm.set_text("ok"))

    def test_generic_wayland_uses_screenshot_size_when_mutter_unavailable(self):
        from PIL import Image

        disp = GenericWaylandDisplay()
        disp.can_screenshot = True
        disp._screen_cache = (0.0, ([], {"x": 0, "y": 0, "width": 1920, "height": 1080}, {"x": 0, "y": 0, "width": 1920, "height": 1080}))
        with mock.patch.object(disp, "capture_desktop_image", return_value=Image.new("RGB", (2560, 1440))):
            vs = disp.get_virtual_screen()
            self.assertEqual(vs, {"x": 0, "y": 0, "width": 2560, "height": 1440})

    def test_refresh_layout_preserves_existing_on_detection_failure(self):
        km = XkbKeyMapper(layout="tr", variant="")
        km._explicit_layout = False
        km._last_refresh = 0.0
        with mock.patch("backends.linux.keymap.detect_active_xkb_layout", return_value=None):
            km.maybe_refresh_layout(ttl_s=0.0)
        self.assertEqual(km.layout, "tr")
        self.assertIsNotNone(km.char_to_evdev("ı"))

    def test_ui_tree_strips_bounds_when_window_geometry_unavailable(self):
        d = LinuxCuaDaemon.__new__(LinuxCuaDaemon)
        fake_display = mock.MagicMock()
        fake_display.has_window_geometry = False
        fake_display.list_windows.return_value = [
            {"windowId": "atspi:1:0", "title": "App", "process": "app", "focused": True, "minimized": False}
        ]
        d.display = fake_display
        fake_a11y = mock.MagicMock()
        fake_a11y.is_enabled = True
        fake_a11y.walk_tree.return_value = (
            [{"name": "Save", "controlType": "Button", "bounds": {"x": 10, "y": 10, "width": 50, "height": 20}, "center": {"x": 35, "y": 20}}],
            [object()],
            False,
            "App",
            5,
        )
        d.a11y = fake_a11y
        res = d.dispatch("ui_tree", {})
        self.assertNotIn("bounds", res["elements"][0])
        self.assertNotIn("center", res["elements"][0])
        snap = d.dispatch("snapshot_text", {})
        self.assertNotIn("bounds", snap["elements"][0])
        self.assertNotIn("center", snap["elements"][0])

    def test_match_window_and_semantics(self):
        wins = [
            {"windowId": "x11:1", "title": "Alpha Doc", "process": "chrome"},
            {"windowId": "x11:2", "title": "Alpha Doc", "process": "kate"},
            {"windowId": "x11:3", "title": "Beta Doc", "process": "kate"},
        ]
        # Title only -> first matching title
        self.assertEqual(match_window(wins, {"title": "Alpha"})["windowId"], "x11:1")
        # Process only -> first matching process
        self.assertEqual(match_window(wins, {"process": "kate"})["windowId"], "x11:2")
        # Both title and process -> AND
        self.assertEqual(match_window(wins, {"title": "Beta", "process": "kate"})["windowId"], "x11:3")
        self.assertIsNone(match_window(wins, {"title": "Beta", "process": "chrome"}))
        # windowId takes precedence strictly by ID
        self.assertEqual(match_window(wins, {"windowId": "x11:1", "title": "Nope", "process": "nope"})["windowId"], "x11:1")
        self.assertIsNone(match_window(wins, {"windowId": "x11:999", "title": "Alpha"}))
        # Empty criteria returns None
        self.assertIsNone(match_window(wins, {}))

    def test_atspi_include_value_bounded_password_skip_and_budget(self):
        class _FakeExt:
            x = 10
            y = 10
            width = 100
            height = 30

        class _FakeStateSet:
            def __init__(self, showing=True, enabled=True):
                self._showing = showing
                self._enabled = enabled

            def contains(self, state):
                if state == "SHOWING":
                    return self._showing
                if state in ("ENABLED", "SENSITIVE"):
                    return self._enabled
                return False

        class _FakeTextIface:
            def __init__(self, content):
                self.content = content
                self.calls = []

            def _char_count(self):
                return len(self.content)

            def _text_range(self, start, end):
                self.calls.append((start, end))
                return self.content[start:end]

            def get_character_count(self):
                return self._char_count()

            def get_text(self, *_args):
                # Mirror PyGObject Atspi.Accessible.get_text() shadowing Text.get_text().
                raise TypeError("Atspi.Accessible.get_text() takes exactly 1 argument (3 given)")

        class _FakeValueIface:
            def __init__(self, num):
                self.num = num
                self.calls = 0

            def _current_value(self):
                self.calls += 1
                return self.num

        class _FakeNode:
            def __init__(self, name, role, children=None, text=None, num=None, auto_id="", role_raises=False):
                self._name = name
                self._role = role
                self._children = children or []
                self._auto_id = auto_id
                self._role_raises = role_raises
                self.text_iface = _FakeTextIface(text) if text is not None else None
                self.value_iface = _FakeValueIface(num) if num is not None else None
                self.text_iface_requested = False
                self.value_iface_requested = False

            def get_name(self):
                return self._name

            def get_role_name(self):
                return self._role

            def get_role(self):
                if self._role_raises:
                    raise RuntimeError("AT-SPI role IPC failure")
                return self._role

            def get_accessible_id(self):
                return self._auto_id

            def get_state_set(self):
                return _FakeStateSet()

            def get_extents(self, _coord):
                return _FakeExt()

            def get_child_count(self):
                return len(self._children)

            def get_child_at_index(self, idx):
                return self._children[idx]

            def get_text_iface(self):
                self.text_iface_requested = True
                return self.text_iface

            def get_value_iface(self):
                self.value_iface_requested = True
                return self.value_iface

        normal = _FakeNode("Note", "text", text="A" * 50)
        secret = _FakeNode("Password", "password text", text="TopSecret99")
        slider = _FakeNode("Volume", "slider", num=75.0)
        empty = _FakeNode("Cleared", "text", text="")
        broken_role = _FakeNode("UnknownRole", "text", text="DoNotLeak", role_raises=True)
        root = _FakeNode("App", "frame", children=[normal, secret, slider, empty, broken_role])

        adapter = AtspiAdapter.__new__(AtspiAdapter)
        adapter.available = True
        adapter.is_enabled = True
        fake_atspi = mock.MagicMock()
        fake_atspi.StateType.ENABLED = "ENABLED"
        fake_atspi.StateType.SENSITIVE = "SENSITIVE"
        fake_atspi.StateType.FOCUSED = "FOCUSED"
        fake_atspi.StateType.SHOWING = "SHOWING"
        fake_atspi.Role.PASSWORD_TEXT = "password text"
        fake_atspi.Text.get_character_count.side_effect = lambda iface: iface._char_count()
        fake_atspi.Text.get_text.side_effect = lambda iface, start, end: iface._text_range(start, end)
        fake_atspi.Value.get_current_value.side_effect = lambda iface: iface._current_value()
        adapter._Atspi = fake_atspi

        with mock.patch.object(adapter, "_find_target_accessible", return_value=(root, "App", False)):
            # include_value=False must not request text/value interfaces at all
            els_off, _, _, _, _ = adapter.walk_tree(None, max_depth=2, include_value=False)
            self.assertEqual(len(els_off), 5)
            self.assertFalse(normal.text_iface_requested)
            self.assertFalse(secret.text_iface_requested)
            self.assertFalse(slider.value_iface_requested)
            self.assertFalse(empty.text_iface_requested)
            self.assertFalse(broken_role.text_iface_requested)
            for el in els_off:
                self.assertNotIn("value", el)
                self.assertNotIn("valueTruncated", el)

            # include_value=True calls Atspi.Text.get_text upfront, skips password/fail-closed role, reads numeric & empty
            els_on, _, _, _, _ = adapter.walk_tree(None, max_depth=2, include_value=True, max_value_length=12)
            self.assertEqual(normal.text_iface.calls, [(0, 12)])
            self.assertEqual(els_on[0]["value"], "A" * 12)
            self.assertTrue(els_on[0]["valueTruncated"])
            self.assertFalse(secret.text_iface_requested)
            self.assertFalse(secret.value_iface_requested)
            self.assertNotIn("value", els_on[1])
            self.assertEqual(els_on[2]["value"], "75")
            self.assertNotIn("valueTruncated", els_on[2])
            self.assertEqual(els_on[3]["value"], "")
            self.assertNotIn("valueTruncated", els_on[3])
            self.assertFalse(broken_role.text_iface_requested)
            self.assertFalse(broken_role.value_iface_requested)
            self.assertNotIn("value", els_on[4])

            # query must match only name/automationId, never value
            els_q, _, _, _, _ = adapter.walk_tree(None, max_depth=2, query="AAAA", include_value=True)
            self.assertEqual(els_q, [])

            # Total response cap (8000 chars)
            big_nodes = [_FakeNode(f"Big{i}", "text", text="B" * 2000) for i in range(5)]
            big_root = _FakeNode("BigApp", "frame", children=big_nodes)
            with mock.patch.object(adapter, "_find_target_accessible", return_value=(big_root, "BigApp", False)):
                els_big, _, _, _, _ = adapter.walk_tree(None, max_depth=2, include_value=True, max_value_length=2000)
                total_len = sum(len(el.get("value", "")) for el in els_big)
                self.assertEqual(total_len, 8000)
                self.assertNotIn("value", els_big[4])
                self.assertTrue(els_big[4]["valueTruncated"])

    def test_atspi_early_showing_pruning_and_safety_guards(self):
        class _FakeExt:
            x = 10
            y = 10
            width = 100
            height = 30

        class _FakeStateSet:
            def __init__(self, showing=True, enabled=True):
                self._showing = showing
                self._enabled = enabled

            def contains(self, state):
                if state == "SHOWING":
                    return self._showing
                if state in ("ENABLED", "SENSITIVE"):
                    return self._enabled
                return False

        class _TrackedNode:
            def __init__(self, name, role, *, showing=True, state_mode="ok", children=None):
                self._name = name
                self._role = role
                self._showing = showing
                self._state_mode = state_mode
                self._children = children or []
                self.calls = []

            def get_state_set(self):
                self.calls.append("state")
                if self._state_mode == "raise":
                    raise RuntimeError("state IPC failure")
                if self._state_mode == "none":
                    return None
                return _FakeStateSet(showing=self._showing)

            def get_name(self):
                self.calls.append("name")
                return self._name

            def get_role_name(self):
                self.calls.append("role_name")
                return self._role

            def get_accessible_id(self):
                self.calls.append("id")
                return ""

            def get_extents(self, _coord):
                self.calls.append("extents")
                return _FakeExt()

            def get_child_count(self):
                self.calls.append("child_count")
                return len(self._children)

            def get_child_at_index(self, idx):
                return self._children[idx]

        def _make_adapter():
            adapter = AtspiAdapter.__new__(AtspiAdapter)
            adapter.available = True
            adapter.is_enabled = True
            adapter.last_nodes_visited = 0
            fake_atspi = mock.MagicMock()
            fake_atspi.StateType.ENABLED = "ENABLED"
            fake_atspi.StateType.SENSITIVE = "SENSITIVE"
            fake_atspi.StateType.FOCUSED = "FOCUSED"
            fake_atspi.StateType.SHOWING = "SHOWING"
            adapter._Atspi = fake_atspi
            return adapter

        def _build_tree(root_showing=True):
            hidden_child_showing = _TrackedNode("GhostRow", "list item", showing=True)
            hidden_parent = _TrackedNode("ClosedPane", "panel", showing=False, children=[hidden_child_showing])
            err_child = _TrackedNode("ErrChild", "push button", showing=True)
            err_node = _TrackedNode("ErrPane", "panel", state_mode="raise", children=[err_child])
            none_child = _TrackedNode("NoneChild", "push button", showing=True)
            none_node = _TrackedNode("NonePane", "panel", state_mode="none", children=[none_child])
            visible = _TrackedNode("VisibleBtn", "push button", showing=True)
            root = _TrackedNode("Kate", "frame", showing=root_showing, children=[hidden_parent, err_node, none_node, visible])
            return root, hidden_parent, hidden_child_showing, err_node, err_child, none_node, none_child, visible

        # 1-3: pruning ON (root SHOWING=True, only_interactive=True)
        root, hidden_parent, hidden_child, _err_n, _err_c, _none_n, _none_c, _vis = _build_tree(root_showing=True)
        adapter = _make_adapter()
        with mock.patch.object(adapter, "_find_target_accessible", return_value=(root, "Kate", False)):
            els, _, _, _, _ = adapter.walk_tree(None, max_depth=4, only_interactive=True)
        names = [e["name"] for e in els]
        self.assertNotIn("ClosedPane", names)
        self.assertNotIn("GhostRow", names, "SHOWING child under hidden parent must be pruned")
        # Hidden non-exempt node: checks state + role_name only; skips name/id/extents/child_count
        self.assertEqual(hidden_parent.calls, ["state", "role_name"])
        self.assertEqual(hidden_child.calls, [])
        # Fail-open on state error & None
        self.assertIn("ErrPane", names)
        self.assertIn("ErrChild", names)
        self.assertIn("NonePane", names)
        self.assertIn("NoneChild", names)
        self.assertIn("VisibleBtn", names)
        pruned_visited = adapter.last_nodes_visited
        self.assertEqual(pruned_visited, 6)  # hidden_parent + err(2) + none(2) + visible

        # 4: only_interactive=False disables pruning
        root2, _hp2, _hc2, _en2, _ec2, _nn2, _nc2, _v2 = _build_tree(root_showing=True)
        with mock.patch.object(adapter, "_find_target_accessible", return_value=(root2, "Kate", False)):
            els_all, _, _, _, _ = adapter.walk_tree(None, max_depth=4, only_interactive=False)
        names_all = [e["name"] for e in els_all]
        self.assertIn("ClosedPane", names_all)
        self.assertIn("GhostRow", names_all)
        self.assertGreater(adapter.last_nodes_visited, pruned_visited)

        # 5: root without SHOWING disables pruning for the entire walk
        root3, hp3, _hc3, _en3, _ec3, _nn3, _nc3, _v3 = _build_tree(root_showing=False)
        with mock.patch.object(adapter, "_find_target_accessible", return_value=(root3, "Kate", False)):
            els_noroot, _, _, _, _ = adapter.walk_tree(None, max_depth=4, only_interactive=True)
        names_noroot = [e["name"] for e in els_noroot]
        self.assertNotIn("ClosedPane", names_noroot)
        self.assertIn("GhostRow", names_noroot, "root lacking SHOWING must disable pruning")
        self.assertIn("child_count", hp3.calls)

        # 6: helper.py forwards nodesVisited in ui_tree and snapshot_text
        d = LinuxCuaDaemon.__new__(LinuxCuaDaemon)
        fake_display = mock.MagicMock()
        fake_display.has_window_geometry = True
        fake_display.list_windows.return_value = [
            {"windowId": "kwin:1", "title": "Kate", "process": "kate", "focused": True, "minimized": False}
        ]
        d.display = fake_display
        fake_a11y = mock.MagicMock()
        fake_a11y.is_enabled = True
        fake_a11y.last_nodes_visited = 113
        fake_a11y.walk_tree.return_value = ([], [], False, "Kate", 10)
        d.a11y = fake_a11y
        self.assertEqual(d.dispatch("ui_tree", {})["nodesVisited"], 113)
        self.assertEqual(d.dispatch("snapshot_text", {})["nodesVisited"], 113)

        # 7: offscreen menu bar (GTK3 Wayland open menu) traverses open children,
        # skips emitting itself, and still prunes closed submenu subtrees
        open_item = _TrackedNode("MenuAction_1", "menu item", showing=True)
        open_menu = _TrackedNode("TestMenu", "menu", showing=True, children=[open_item])
        closed_subitem = _TrackedNode("ClosedAction", "menu item", showing=True)
        closed_menu = _TrackedNode("ClosedMenu", "menu", showing=False, children=[closed_subitem])
        offscreen_menubar = _TrackedNode("MainMenuBar", "menu bar", showing=False, children=[open_menu, closed_menu])
        role_err_node = _TrackedNode("BrokenOffscreen", "panel", showing=False, children=[_TrackedNode("NeverVisited", "push button", showing=True)])
        role_err_node.get_role_name = mock.MagicMock(side_effect=RuntimeError("role IPC failure"))
        gtk_root = _TrackedNode("GtkWin", "frame", showing=True, children=[offscreen_menubar, role_err_node])
        with mock.patch.object(adapter, "_find_target_accessible", return_value=(gtk_root, "GtkWin", False)):
            els_menu, _, _, _, _ = adapter.walk_tree(None, max_depth=5, only_interactive=True)
        menu_names = [e["name"] for e in els_menu]
        self.assertNotIn("MainMenuBar", menu_names, "offscreen menu bar itself must not be emitted")
        self.assertIn("TestMenu", menu_names)
        self.assertIn("MenuAction_1", menu_names, "open menu item under offscreen menu bar must be discovered")
        self.assertNotIn("ClosedMenu", menu_names)
        self.assertNotIn("ClosedAction", menu_names)
        self.assertEqual(offscreen_menubar.calls, ["state", "role_name", "child_count"])
        self.assertEqual(closed_subitem.calls, [], "closed submenu children must still be pruned")
        self.assertNotIn("NeverVisited", menu_names, "offscreen node whose role lookup fails must still prune")

    def test_atspi_max_depth_cap_20_reaches_d14_and_clamps_50(self):
        class _FakeExt:
            x = 10
            y = 10
            width = 100
            height = 30

        class _FakeStateSet:
            def contains(self, state):
                return state in ("SHOWING", "ENABLED", "SENSITIVE")

        class _ChainNode:
            def __init__(self, name, role, child=None):
                self._name = name
                self._role = role
                self._child = child

            def get_state_set(self):
                return _FakeStateSet()

            def get_name(self):
                return self._name

            def get_role_name(self):
                return self._role

            def get_accessible_id(self):
                return ""

            def get_extents(self, _coord):
                return _FakeExt()

            def get_child_count(self):
                return 1 if self._child is not None else 0

            def get_child_at_index(self, idx):
                return self._child if idx == 0 else None

        # Build chain d1..d25 with named nodes at d14, d20, d21, and d25.
        cur = _ChainNode("TooDeep25", "push button", None)
        for depth in range(24, 0, -1):
            if depth == 21:
                cur = _ChainNode("TooDeep21", "push button", cur)
            elif depth == 20:
                cur = _ChainNode("Deep20", "push button", cur)
            elif depth == 14:
                cur = _ChainNode("SearchInput", "text", cur)
            else:
                cur = _ChainNode(f"Node{depth}", "panel", cur)
        root = _ChainNode("DeepWin", "frame", cur)

        adapter = AtspiAdapter.__new__(AtspiAdapter)
        adapter.available = True
        adapter.is_enabled = True
        adapter.last_nodes_visited = 0
        fake_atspi = mock.MagicMock()
        fake_atspi.StateType.ENABLED = "ENABLED"
        fake_atspi.StateType.SENSITIVE = "SENSITIVE"
        fake_atspi.StateType.FOCUSED = "FOCUSED"
        fake_atspi.StateType.SHOWING = "SHOWING"
        adapter._Atspi = fake_atspi

        with mock.patch.object(adapter, "_find_target_accessible", return_value=(root, "DeepWin", False)):
            els10, _, _, _, _ = adapter.walk_tree(None, max_depth=10, only_interactive=True)
            names10 = [e["name"] for e in els10]
            self.assertNotIn("SearchInput", names10)

            els20, _, _, _, _ = adapter.walk_tree(None, max_depth=20, only_interactive=True)
            by_name20 = {e["name"]: e for e in els20}
            self.assertIn("SearchInput", by_name20)
            self.assertEqual(by_name20["SearchInput"]["depth"], 14)
            self.assertIn("Deep20", by_name20)
            self.assertEqual(by_name20["Deep20"]["depth"], 20)
            self.assertNotIn("TooDeep21", by_name20)

            els50, _, _, _, _ = adapter.walk_tree(None, max_depth=50, only_interactive=True)
            names50 = [e["name"] for e in els50]
            self.assertIn("Deep20", names50)
            self.assertNotIn("TooDeep21", names50)
            self.assertNotIn("TooDeep25", names50)


class KeymapTests(unittest.TestCase):
    def test_turkish_q_layout_mapping(self):
        km = XkbKeyMapper(layout="tr", variant="")
        for ch in ("ç", "ğ", "ı", "i", "İ", "ö", "ş", "ü", "Ç", "Ğ", "Ö", "Ş", "Ü"):
            hit = km.char_to_evdev(ch)
            self.assertIsNotNone(hit, f"Turkish char {ch!r} must map to evdev keycode")
        self.assertEqual(km.key_name_to_evdev("+"), KEY_KPPLUS)

    def test_us_layout_mapping(self):
        km = XkbKeyMapper(layout="us", variant="")
        for ch in ("a", "Z", "0", " ", "\n"):
            self.assertIsNotNone(km.char_to_evdev(ch))
        self.assertEqual(km.key_name_to_evdev("+"), KEY_KPPLUS)

    def test_german_and_turkish_key_102nd_and_no_control_chars(self):
        for layout in ("de", "tr"):
            km = XkbKeyMapper(layout=layout, variant="")
            if km.engine != "libxkbcommon":
                continue
            for ch in ("<", ">", "|"):
                self.assertIsNotNone(km.char_to_evdev(ch), f"{layout}: {ch!r} must map")
            for ctrl in ("\x1b", "\x08", "\x7f", "\x01"):
                self.assertIsNone(km.char_to_evdev(ctrl), f"{layout}: control char {ctrl!r} must not map")

    def test_us_layout_shift_symbols(self):
        km = XkbKeyMapper(layout="us", variant="")
        if km.engine == "libxkbcommon":
            for ch in ("@", "!", ":", "_"):
                hit = km.char_to_evdev(ch)
                self.assertIsNotNone(hit, f"us: {ch!r} must map")
                self.assertTrue(len(hit[1]) > 0, f"us: {ch!r} must require Shift modifier")

    def test_sway_layout_switch_turkish_to_english_variants(self):
        import backends.linux.keymap as km_mod

        def _fake_sway(layout_name: str):
            cp = mock.MagicMock()
            cp.returncode = 0
            cp.stdout = json.dumps([{"type": "keyboard", "xkb_active_layout_name": layout_name}]).encode("utf-8")
            return cp

        with mock.patch.dict(os.environ, {"SWAYSOCK": "/tmp/fake-sway.sock", "CUA_XKB_LAYOUT": ""}, clear=False), \
             mock.patch.object(km_mod.shutil, "which", side_effect=lambda c: "/usr/bin/swaymsg" if c == "swaymsg" else None):
            with mock.patch.object(km_mod, "run_cmd", return_value=_fake_sway("Turkish")):
                km = XkbKeyMapper()
                self.assertEqual((km.layout, km.variant), ("tr", ""))
            with mock.patch.object(km_mod, "run_cmd", return_value=_fake_sway("English (US)")):
                km._last_refresh = 0.0
                km.maybe_refresh_layout(ttl_s=0.0)
                self.assertEqual((km.layout, km.variant), ("us", ""))
            with mock.patch.object(km_mod, "run_cmd", return_value=_fake_sway("English (Dvorak)")):
                km._last_refresh = 0.0
                km.maybe_refresh_layout(ttl_s=0.0)
                self.assertEqual((km.layout, km.variant), ("us", "dvorak"))
            with mock.patch.object(km_mod, "run_cmd", return_value=_fake_sway("English (UK)")):
                km._last_refresh = 0.0
                km.maybe_refresh_layout(ttl_s=0.0)
                self.assertEqual((km.layout, km.variant), ("gb", ""))
            # Unknown name must NOT falsely return 'us' or abort; falls through cleanly.
            with mock.patch.object(km_mod, "run_cmd", return_value=_fake_sway("Klingon")):
                self.assertIsNone(km_mod.detect_active_xkb_layout())

    def test_paste_restore_delay_and_uinput_coalesce_unmapped(self):
        with mock.patch.dict(os.environ, {"CUA_PASTE_RESTORE_MS": "420"}, clear=False):
            self.assertAlmostEqual(get_paste_restore_delay_s(), 0.42)
        with mock.patch.dict(os.environ, {"CUA_PASTE_RESTORE_MS": "99999"}, clear=False):
            self.assertAlmostEqual(get_paste_restore_delay_s(), 2.0)

        pasted = []
        inp = UinputInputBackend.__new__(UinputInputBackend)
        fake_km = mock.MagicMock()
        fake_km.char_to_evdev.return_value = None
        inp._keymap = fake_km
        fake_cb = mock.MagicMock()
        fake_cb.available = True
        inp._clipboard = fake_cb
        inp._paste_via_clipboard = lambda s: pasted.append(s)
        inp._send_key = lambda *a, **kw: None
        inp.type_text("🚀🔥✨", interval_ms=0, press_enter=False, mode="auto")
        self.assertEqual(pasted, ["🚀🔥✨"], "consecutive unmapped chars must be pasted as one chunk")

    def test_extra_layout_names_x11_paste_error_and_atspi_deadline(self):
        import time

        self.assertEqual(_parse_xkb_layout_name("Turkish (Alt-Q)"), ("tr", "alt"))
        self.assertEqual(_parse_xkb_layout_name("English (Colemak)"), ("us", "colemak"))

        x11 = X11DisplayAndInput.__new__(X11DisplayAndInput)
        fake_km = mock.MagicMock()
        fake_km.char_to_evdev.return_value = None
        x11._keymap = fake_km
        fake_cb = mock.MagicMock()
        fake_cb.available = True
        fake_cb.get_text.return_value = "old"
        fake_cb.set_text.return_value = False
        x11._clipboard = fake_cb
        with self.assertRaises(RuntimeError):
            x11.type_text("🚀", interval_ms=0, press_enter=False, mode="auto")

        adapter = AtspiAdapter.__new__(AtspiAdapter)
        adapter.available = True
        fake_desktop = mock.MagicMock()
        fake_desktop.get_child_count.return_value = 5
        fake_atspi = mock.MagicMock()
        fake_atspi.get_desktop.return_value = fake_desktop
        adapter._Atspi = fake_atspi
        node, _title, timed_out = adapter._find_target_accessible(None, deadline=time.monotonic() - 1.0)
        self.assertIsNone(node)
        self.assertTrue(timed_out)
        fake_desktop.get_child_at_index.assert_not_called()

        with mock.patch.object(adapter, "_find_target_accessible", return_value=(None, "", True)):
            with self.assertRaises(TimeoutError) as ctx:
                adapter.walk_tree({"title": "SlowApp"}, timeout_ms=100)
            self.assertIn("timeout", str(ctx.exception).lower())

    def test_process_line_formats_keyerror_readably(self):
        class _BoomDaemon:
            def dispatch(self, _cmd, _req):
                raise KeyError("missing_field")

        out = json.loads(_process_line(_BoomDaemon(), json.dumps({"id": 9, "cmd": "boom"})))
        self.assertFalse(out["ok"])
        self.assertIn("KeyError", out["error"])
        self.assertIn("missing_field", out["error"])

    def test_qdbus_layout_parser(self):
        raw = '[Argument: a(sss) {[Argument: (sss) "us", "", "English"], [Argument: (sss) "tr", "", "Turkish"]}]'
        self.assertEqual(parse_layout_from_qdbus_literal(raw, "1"), ("tr", ""))


class DisplayParserTests(unittest.TestCase):
    def test_kscreen_doctor_parser(self):
        raw = json.dumps({
            "outputs": [
                {"name": "DP-1", "connected": True, "enabled": True, "priority": 2, "pos": {"x": -1920, "y": 0}, "size": {"width": 1920, "height": 1080}},
                {"name": "LVDS-1", "connected": True, "enabled": True, "priority": 1, "pos": {"x": 0, "y": 0}, "size": {"width": 1366, "height": 768}},
                {"name": "HDMI-1", "connected": False, "enabled": False, "priority": 3, "pos": {"x": 0, "y": 0}, "size": {"width": 1920, "height": 1080}},
            ]
        })
        mons, prim, vs = parse_kscreen_doctor_json(raw)
        self.assertEqual(len(mons), 2)
        self.assertEqual(prim["width"], 1366)
        self.assertEqual(vs, {"x": -1920, "y": 0, "width": 3286, "height": 1080})

    def test_xrandr_parser(self):
        raw = """Screen 0: minimum 8 x 8
DP-1 connected primary 1920x1080+0+0 (normal left inverted right) 527mm x 296mm
HDMI-1 connected 1280x720+1920+0 500mm x 300mm
VGA-1 disconnected (normal left inverted right)
"""
        mons, prim, vs = parse_xrandr_output(raw)
        self.assertEqual(len(mons), 2)
        self.assertEqual(prim, {"x": 0, "y": 0, "width": 1920, "height": 1080})
        self.assertEqual(vs, {"x": 0, "y": 0, "width": 3200, "height": 1080})

    def test_hyprctl_parser(self):
        raw = json.dumps([
            {"name": "eDP-1", "x": 0, "y": 0, "width": 2560, "height": 1600, "scale": 2.0, "focused": True},
        ])
        mons, prim, vs = parse_hyprctl_monitors(raw)
        self.assertEqual(len(mons), 1)
        self.assertEqual(prim, {"x": 0, "y": 0, "width": 1280, "height": 800})
        self.assertEqual(vs, prim)

    def test_sway_parser(self):
        raw = json.dumps([
            {"name": "DP-2", "active": True, "focused": True, "rect": {"x": 0, "y": 0, "width": 1920, "height": 1080}},
            {"name": "DP-3", "active": False, "focused": False, "rect": {"x": 1920, "y": 0, "width": 1920, "height": 1080}},
        ])
        mons, prim, _vs = parse_sway_outputs(raw)
        self.assertEqual(len(mons), 1)
        self.assertEqual(prim["width"], 1920)

    def test_mutter_parser(self):
        state = (
            1,
            [
                (("eDP-1", "BOE", "0x1", "0"), [("1920x1080@60", 1920, 1080, 60.0, 1.0, [1.0, 1.5], {"is-current": True})], {}),
            ],
            [
                (0, 0, 1.0, 0, True, [("eDP-1", "BOE", "0x1", "0")], {}),
            ],
            {},
        )
        mons, prim, vs = parse_mutter_display_state(state)
        self.assertEqual(len(mons), 1)
        self.assertEqual(prim, {"x": 0, "y": 0, "width": 1920, "height": 1080})
        self.assertEqual(vs, prim)


class ProtocolContractTests(unittest.TestCase):
    def test_helper_once_backend_info_contract(self):
        helper_py = os.path.join(REPO_ROOT, "src", "backends", "linux", "helper.py")
        proc = subprocess.run(
            [sys.executable, helper_py, "--once", json.dumps({"id": 7, "cmd": "backend_info"})],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        msg = json.loads(proc.stdout.strip())
        self.assertEqual(msg["id"], 7)
        self.assertTrue(msg["ok"])
        info = msg["result"]
        self.assertEqual(info["protocolVersion"], 1)
        self.assertEqual(info["platform"], "linux")
        self.assertIn("displayServer", info)
        self.assertIn("accessibilityEngine", info)
        caps = info["capabilities"]
        for k in REQUIRED_CAPS:
            self.assertIn(k, caps)
            self.assertIsInstance(caps[k], bool)
        self.assertIn("windowGeometry", caps)
        self.assertIsInstance(caps["windowGeometry"], bool)


if __name__ == "__main__":
    unittest.main()
