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
