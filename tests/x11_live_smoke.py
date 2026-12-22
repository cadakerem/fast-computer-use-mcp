#!/usr/bin/env python3
"""Live X11 smoke test executed under Xvfb + openbox + xterm in CI."""

from __future__ import annotations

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
    def __init__(self) -> None:
        self.proc = subprocess.Popen(
            ["node", SERVER_MJS],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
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


def main() -> int:
    wm = subprocess.Popen(["openbox"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    term = None
    client = None
    marker_fd, marker_path = tempfile.mkstemp(prefix="cua-x11-typed-", suffix=".txt")
    os.close(marker_fd)
    os.unlink(marker_path)

    try:
        time.sleep(0.8)
        term = subprocess.Popen(
            ["xterm", "-geometry", "80x24+100+80", "-xrm", "XTerm*allowTitleOps: false", "-title", "cua-smoke-xterm"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        time.sleep(1.0)

        client = McpClient()
        init = client.send("initialize", {"protocolVersion": "2024-11-05"})
        assert init["result"]["serverInfo"]["name"] == "computer-use"
        tools = client.send("tools/list", {})
        assert len(tools["result"]["tools"]) == 19, f"Expected 19 tools, got {len(tools['result']['tools'])}"

        scr = json.loads(client.call_tool("cua_screen_info")["content"][0]["text"])
        assert scr["displayServer"] == "x11", f"Expected x11, got {scr}"
        assert scr["primary"]["width"] == 1280 and scr["primary"]["height"] == 800, scr

        wins = json.loads(client.call_tool("cua_list_windows")["content"][0]["text"])["windows"]
        print("DISCOVERED X11 WINDOWS:", json.dumps(wins), flush=True)
        assert len(wins) >= 1, "Expected at least one X11 window"
        assert all(w["windowId"].startswith("x11:0x") and "hwnd" not in w for w in wins), wins

        focused = json.loads(client.call_tool("cua_focus_window", {"title": "cua-smoke-xterm"})["content"][0]["text"])
        assert focused["focused"] is True, focused

        shot_res = client.call_tool("cua_screenshot", {"format": "png", "max_width": 0})
        shot_meta = json.loads(shot_res["content"][1]["text"])
        assert shot_meta["imageWidth"] == 1280 and shot_meta["imageHeight"] == 800, shot_meta
        assert shot_meta["bytes"] > 0
        saved = shot_meta["savedPath"]
        assert (stat.S_IMODE(os.stat(saved).st_mode) & 0o077) == 0, f"Screenshot not private: {saved}"
        assert (stat.S_IMODE(os.stat(os.path.dirname(saved)).st_mode) & 0o077) == 0, "Capture dir not 0700"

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

        print("X11 LIVE SMOKE PASSED:", json.dumps({
            "displayServer": scr["displayServer"],
            "windows": len(wins),
            "screenshotBytes": shot_meta["bytes"],
            "cursor": scr2["cursor"],
            "releasedButtons": rel_msg["result"]["releasedButtons"],
            "typed": content,
        }))
        return 0
    finally:
        if client:
            client.close()
        if term:
            term.terminate()
            term.wait(timeout=3)
        wm.terminate()
        wm.wait(timeout=3)
        if os.path.exists(marker_path):
            os.unlink(marker_path)


if __name__ == "__main__":
    raise SystemExit(main())
