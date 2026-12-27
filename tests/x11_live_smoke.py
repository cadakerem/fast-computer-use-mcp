#!/usr/bin/env python3
"""Live X11 smoke test executed under Xvfb + openbox + xterm in CI."""

from __future__ import annotations

import base64
import io
import json
import os
import stat
import subprocess
import sys
import tempfile
import time

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SERVER_MJS = os.path.join(REPO_ROOT, "src", "server.mjs")
HELPER_PY = os.path.join(REPO_ROOT, "src", "backends", "linux", "helper.py")


class McpClient:
    def __init__(self, extra_env: dict[str, str] | None = None) -> None:
        env = {**os.environ, **(extra_env or {})} if extra_env else None
        self.proc = subprocess.Popen(
            ["node", SERVER_MJS],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
            env=env,
        )
        self._id = 1

    def send(self, method: str, params: dict) -> dict:
        rid = self._id
        self._id += 1
        assert self.proc.stdin and self.proc.stdout
        self.proc.stdin.write(json.dumps({"jsonrpc": "2.0", "id": rid, "method": method, "params": params}) + "\n")
        self.proc.stdin.flush()
        line = self.proc.stdout.readline()
        if not line:
            err = self.proc.stderr.read() if self.proc.stderr else ""
            raise RuntimeError(f"MCP server closed unexpectedly: {err}")
        return json.loads(line)

    def call_tool(self, name: str, args: dict | None = None) -> dict:
        resp = self.send("tools/call", {"name": name, "arguments": args or {}})
        result = resp["result"]
        if result.get("isError"):
            raise RuntimeError(f"Tool {name} failed: {result.get('content')}")
        return result

    def close(self) -> None:
        if self.proc.stdin:
            self.proc.stdin.close()
        try:
            self.proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            self.proc.kill()


def _stop_proc(proc: subprocess.Popen | None) -> None:
    if proc is None:
        return
    proc.terminate()
    try:
        proc.wait(timeout=3)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=2)


def wait_for_window(
    client: McpClient,
    title_substr: str,
    procs: list[tuple[str, subprocess.Popen]],
    timeout_s: float = 10.0,
    poll_s: float = 0.15,
) -> list[dict]:
    deadline = time.monotonic() + timeout_s
    last_wins: list[dict] = []
    needle = title_substr.lower()
    while True:
        for name, proc in procs:
            if proc.poll() is not None:
                raise RuntimeError(f"{name} exited early with code {proc.returncode}")
        wins = json.loads(client.call_tool("cua_list_windows")["content"][0]["text"])["windows"]
        last_wins = wins
        if any(needle in str(w.get("title") or "").lower() for w in wins):
            return wins
        rem = deadline - time.monotonic()
        if rem <= 0:
            break
        time.sleep(min(poll_s, rem))
    raise AssertionError(
        f"Timed out after {timeout_s}s waiting for X11 window {title_substr!r}; last windows: {json.dumps(last_wins)}"
    )


def main() -> int:
    wm = subprocess.Popen(["openbox"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    term = None
    tr_term = None
    client = None
    tr_client = None
    marker_fd, marker_path = tempfile.mkstemp(prefix="cua-x11-typed-", suffix=".txt")
    os.close(marker_fd)
    os.unlink(marker_path)
    marker_tr_fd, marker_tr_path = tempfile.mkstemp(prefix="cua-x11-typed-tr-", suffix=".txt")
    os.close(marker_tr_fd)
    os.unlink(marker_tr_path)

    try:
        term = subprocess.Popen(
            [
                "xterm",
                "-geometry", "80x24+100+80",
                "-xrm", "XTerm*allowTitleOps: false",
                "-xrm", "XTerm*cursorBlink: false",
                "-title", "cua-smoke-xterm",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

        client = McpClient()
        init = client.send("initialize", {"protocolVersion": "2024-11-05"})
        assert init["result"]["serverInfo"]["name"] == "computer-use"
        tools = client.send("tools/list", {})
        assert len(tools["result"]["tools"]) == 19, f"Expected 19 tools, got {len(tools['result']['tools'])}"

        scr = json.loads(client.call_tool("cua_screen_info")["content"][0]["text"])
        assert scr["displayServer"] == "x11", f"Expected x11, got {scr}"
        assert scr["primary"]["width"] == 1280 and scr["primary"]["height"] == 800, scr

        wins = wait_for_window(client, "cua-smoke-xterm", [("openbox", wm), ("xterm", term)], timeout_s=10.0)
        print("DISCOVERED X11 WINDOWS:", json.dumps(wins), flush=True)
        assert len(wins) >= 1, "Expected at least one X11 window"
        assert all(w["windowId"].startswith("x11:0x") and "hwnd" not in w for w in wins), wins

        focused = json.loads(client.call_tool("cua_focus_window", {"title": "cua-smoke-xterm"})["content"][0]["text"])
        assert focused["focused"] is True, focused

        from PIL import Image

        shot_res = client.call_tool("cua_screenshot", {"format": "png", "max_width": 0, "draw_cursor": False})
        shot_meta = json.loads(shot_res["content"][1]["text"])
        assert shot_meta["imageWidth"] == 1280 and shot_meta["imageHeight"] == 800, shot_meta
        assert shot_meta["bytes"] > 0
        assert "timings" in shot_meta, shot_meta
        for tk in ("captureMs", "resizeMs", "encodeMs", "totalMs"):
            assert tk in shot_meta["timings"] and shot_meta["timings"][tk] >= 0, shot_meta["timings"]
        saved = shot_meta["savedPath"]
        assert (stat.S_IMODE(os.stat(saved).st_mode) & 0o077) == 0, f"Screenshot not private: {saved}"
        assert (stat.S_IMODE(os.stat(os.path.dirname(saved)).st_mode) & 0o077) == 0, "Capture dir not 0700"

        # Pixel-for-pixel check: direct XGetImage region capture must match cropping the full capture.
        reg_rect = {"x": 100, "y": 80, "width": 320, "height": 220}
        reg_res = client.call_tool("cua_screenshot", {"region": reg_rect, "format": "png", "max_width": 0, "draw_cursor": False})
        reg_meta = json.loads(reg_res["content"][1]["text"])
        assert reg_meta["imageWidth"] == 320 and reg_meta["imageHeight"] == 220, reg_meta
        assert reg_meta["captureRect"] == reg_rect, reg_meta
        assert "timings" in reg_meta, reg_meta
        full_img = Image.open(io.BytesIO(base64.b64decode(shot_res["content"][0]["data"]))).convert("RGB")
        reg_img = Image.open(io.BytesIO(base64.b64decode(reg_res["content"][0]["data"]))).convert("RGB")
        full_crop = full_img.crop((100, 80, 420, 300))
        assert full_crop.tobytes() == reg_img.tobytes(), "X11 region capture did not match cropped full screenshot pixel-for-pixel"

        client.call_tool("cua_mouse_move", {"x": 300, "y": 250})
        time.sleep(0.05)
        scr2 = json.loads(client.call_tool("cua_screen_info")["content"][0]["text"])
        assert scr2["cursor"] == {"x": 300, "y": 250}, f"Unexpected cursor: {scr2['cursor']}"

        # Verify cross-daemon release_all detects OS-level held mouse button via XQueryPointer.
        client.call_tool("cua_mouse_down", {"button": "left", "x": 300, "y": 250})
        time.sleep(0.05)
        rel_proc = subprocess.run(
            [sys.executable, HELPER_PY, "--once", json.dumps({"id": 99, "cmd": "release_all"})],
            capture_output=True,
            text=True,
            timeout=10,
            check=True,
        )
        rel_msg = json.loads(rel_proc.stdout.strip())
        assert rel_msg["ok"] is True, rel_msg
        assert "left" in rel_msg["result"]["releasedButtons"], f"Expected left button released: {rel_msg}"

        # Click inside xterm and type Shift symbols to verify XkbKeyMapper (evdev+8) on live X11.
        client.call_tool("cua_mouse_click", {"x": 220, "y": 180, "button": "left"})
        time.sleep(0.1)
        cmd_str = f"printf 'OK_@!:' > {marker_path}"
        client.call_tool("cua_type_text", {"text": cmd_str, "press_enter": True, "interval_ms": 5})

        for _ in range(30):
            if os.path.exists(marker_path):
                break
            time.sleep(0.1)
        assert os.path.exists(marker_path), "xterm did not execute typed command"
        with open(marker_path, "r", encoding="utf-8") as f:
            content = f.read()
        assert content == "OK_@!:", f"Expected 'OK_@!:', got {content!r}"

        client.close()
        client = None
        _stop_proc(term)
        term = None

        # Switch X11 keyboard layout to Turkish Q and verify UTF-8 Turkish typing via xterm -u8.
        subprocess.run(["setxkbmap", "tr"], check=True)
        qres = subprocess.run(["setxkbmap", "-query"], capture_output=True, text=True, check=False)
        print("SETXKBMAP QUERY:", qres.stdout.strip(), flush=True)

        tr_env = {**os.environ, "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8"}
        tr_term = subprocess.Popen(
            [
                "xterm", "-u8",
                "-geometry", "80x24+100+80",
                "-xrm", "XTerm*allowTitleOps: false",
                "-title", "cua-smoke-xterm-tr",
                "-e", "sh", "-c", 'IFS= read -r line && printf "%s" "$line" > "$1"', "_", marker_tr_path,
            ],
            env=tr_env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

        tr_client = McpClient(extra_env={"CUA_XKB_LAYOUT": "tr", "CUA_XKB_VARIANT": ""})
        tr_client.send("initialize", {"protocolVersion": "2024-11-05"})
        wait_for_window(tr_client, "cua-smoke-xterm-tr", [("openbox", wm), ("xterm-tr", tr_term)], timeout_s=10.0)
        focused_tr = json.loads(tr_client.call_tool("cua_focus_window", {"title": "cua-smoke-xterm-tr"})["content"][0]["text"])
        assert focused_tr["focused"] is True, focused_tr

        tr_client.call_tool("cua_mouse_click", {"x": 220, "y": 180, "button": "left"})
        time.sleep(0.15)
        expected_tr = "ışğüöç İ"
        tr_client.call_tool("cua_type_text", {"text": expected_tr, "press_enter": True, "interval_ms": 10})

        for _ in range(30):
            if os.path.exists(marker_tr_path):
                break
            time.sleep(0.1)
        assert os.path.exists(marker_tr_path), "Turkish xterm -u8 did not write typed line"
        with open(marker_tr_path, "r", encoding="utf-8") as f:
            content_tr = f.read()
        assert content_tr == expected_tr, f"Expected {expected_tr!r}, got {content_tr!r}"

        print("X11 LIVE SMOKE PASSED:", json.dumps({
            "displayServer": scr["displayServer"],
            "windows": len(wins),
            "screenshotBytes": shot_meta["bytes"],
            "cursor": scr2["cursor"],
            "releasedButtons": rel_msg["result"]["releasedButtons"],
            "typed": content,
            "typedTr": content_tr,
        }, ensure_ascii=False))
        return 0
    finally:
        if tr_client:
            tr_client.close()
        if client:
            client.close()
        _stop_proc(tr_term)
        _stop_proc(term)
        _stop_proc(wm)
        if os.path.exists(marker_tr_path):
            os.unlink(marker_tr_path)
        if os.path.exists(marker_path):
            os.unlink(marker_path)


if __name__ == "__main__":
    raise SystemExit(main())
