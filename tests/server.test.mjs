import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import { spawn } from "node:child_process";
import readline from "node:readline";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { HelperClient, resolveBackendSpec, applyWindowTarget, isMainEntry } from "../src/server.mjs";

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const SERVER_PATH = path.join(__dirname, "..", "src", "server.mjs");
const MOCK_HELPER_PATH = path.join(__dirname, "mock-helper.mjs");
const LINUX_HELPER_PATH = path.join(__dirname, "..", "src", "backends", "linux", "helper.py");

const REQUIRED_CAPABILITY_FLAGS = [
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
];

function createMockClient(extraEnv = {}) {
  return new HelperClient({
    command: process.execPath,
    args: [MOCK_HELPER_PATH],
    platform: "mock",
    env: extraEnv,
  });
}

function spawnMcpServer(extraEnv = {}, useDefaultBackend = false) {
  const env = { ...process.env, ...extraEnv };
  if (!useDefaultBackend) {
    env.CUA_HELPER_CMD = process.execPath;
    env.CUA_HELPER_ARGS = JSON.stringify([MOCK_HELPER_PATH]);
  }
  const proc = spawn(process.execPath, [SERVER_PATH], {
    stdio: ["pipe", "pipe", "pipe"],
    env,
  });
  const rl = readline.createInterface({ input: proc.stdout, crlfDelay: Infinity });
  const pending = new Map();
  rl.on("line", (line) => {
    if (!line.trim()) return;
    const msg = JSON.parse(line);
    const resolve = pending.get(msg.id);
    if (resolve) {
      pending.delete(msg.id);
      resolve(msg);
    }
  });
  let nextId = 1;
  return {
    send(method, params) {
      const id = nextId++;
      return new Promise((resolve) => {
        pending.set(id, resolve);
        proc.stdin.write(JSON.stringify({ jsonrpc: "2.0", id, method, params }) + "\n");
      });
    },
    close() {
      rl.close();
      proc.stdin.end();
      proc.kill();
    },
  };
}

test("FIFO queue prevents a short queued command from killing a running slow command", async () => {
  const client = createMockClient();
  try {
    const first = client.call("slow_echo", { value: "first", delayMs: 250 }, 1000);
    const second = client.call("slow_echo", { value: "second", delayMs: 0 }, 100);

    const [r1, r2] = await Promise.all([first, second]);
    assert.equal(r1.echo, "first");
    assert.equal(r2.echo, "second");
    assert.equal(r1.pid, r2.pid, "helper should not have been restarted");
  } finally {
    client.close();
  }
});

test("timeout kills old helper, verifies backend_info before release_all, and ignores stale exit", async () => {
  const client = createMockClient();
  const sentCmds = [];
  const origSendNow = client._sendNow.bind(client);
  client._sendNow = (cmd, params, timeoutMs) => {
    sentCmds.push(cmd);
    return origSendNow(cmd, params, timeoutMs);
  };

  try {
    const before = await client.call("screen_info", {}, 2000);
    await assert.rejects(
      () => client.call("hang", {}, 80),
      /timed out after 80ms/
    );

    await new Promise((r) => setTimeout(r, 80));

    sentCmds.length = 0;
    const after = await client.call("screen_info", {}, 2000);
    assert.notEqual(after.pid, before.pid, "fresh helper process must be spawned after timeout");
    const biIdx = sentCmds.indexOf("backend_info");
    const raIdx = sentCmds.indexOf("release_all");
    assert.ok(biIdx >= 0, "backend_info must be sent after timeout restart");
    assert.ok(raIdx >= 0, "release_all must be sent after timeout restart");
    assert.ok(biIdx < raIdx, "backend_info must be verified BEFORE release_all");
  } finally {
    client.close();
  }
});

test("backend_info.capabilities explicitly defines all 10 boolean flags", async () => {
  const client = createMockClient();
  try {
    const info = await client.getBackendInfo();
    assert.equal(info.protocolVersion, 1);
    assert.ok(info.capabilities && typeof info.capabilities === "object");
    for (const flag of REQUIRED_CAPABILITY_FLAGS) {
      assert.equal(
        typeof info.capabilities[flag],
        "boolean",
        `capability '${flag}' must be an explicit boolean`
      );
    }
  } finally {
    client.close();
  }
});

test("resolveBackendSpec handles CUA_HELPER_CMD, win32, and linux auto-detection", () => {
  const custom = resolveBackendSpec("linux", {
    CUA_HELPER_CMD: "/opt/custom-cua",
    CUA_HELPER_ARGS: '["--daemon","--debug"]',
  });
  assert.equal(custom.command, "/opt/custom-cua");
  assert.deepEqual(custom.args, ["--daemon", "--debug"]);

  const win = resolveBackendSpec("win32", {});
  assert.ok(win.command.endsWith("WinCuaHelper.exe"));
  assert.deepEqual(win.args, ["--daemon"]);

  if (fs.existsSync(LINUX_HELPER_PATH)) {
    const lin = resolveBackendSpec("linux", {});
    assert.equal(lin.command, "python3");
    assert.deepEqual(lin.args, [LINUX_HELPER_PATH, "--daemon"]);
  } else {
    assert.throws(
      () => resolveBackendSpec("linux", {}),
      /Linux backend not installed yet.*PROTOCOL\.md/
    );
  }
});

test("applyWindowTarget supports opaque window_id, Linux hygiene, and legacy hwnd", () => {
  const p1 = applyWindowTarget({}, { window_id: "x11:0x0400001" }, "win32");
  assert.equal(p1.windowId, "x11:0x0400001");
  assert.equal(p1.hwnd, undefined);

  const p2 = applyWindowTarget({}, { window_id: "1442912" }, "win32");
  assert.equal(p2.windowId, "1442912");
  assert.equal(p2.hwnd, 1442912);

  const pLinux = applyWindowTarget({}, { window_id: "12345" }, "linux");
  assert.equal(pLinux.windowId, "12345");
  assert.equal(pLinux.hwnd, undefined, "numeric window_id must not leak hwnd on Linux");

  const p3 = applyWindowTarget({}, { hwnd: 9876 }, "win32");
  assert.equal(p3.windowId, "9876");
  assert.equal(p3.hwnd, 9876);
});

test("isMainEntry resolves symlinks safely", (t) => {
  assert.equal(isMainEntry(SERVER_PATH, SERVER_PATH), true);
  assert.equal(isMainEntry(MOCK_HELPER_PATH, SERVER_PATH), false);

  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), "cua-symlink-test-"));
  const linkPath = path.join(tmpDir, "server-link.mjs");
  try {
    try {
      fs.symlinkSync(SERVER_PATH, linkPath);
    } catch (err) {
      if (err && (err.code === "EPERM" || err.code === "EACCES")) {
        t.skip("symlink creation requires elevated permissions on this Windows host");
        return;
      }
      throw err;
    }
    assert.equal(isMainEntry(linkPath, SERVER_PATH), true);
  } finally {
    fs.rmSync(tmpDir, { recursive: true, force: true });
  }
});

test("MCP server rejects incompatible backend protocolVersion", async () => {
  const server = spawnMcpServer({ MOCK_PROTOCOL_VERSION: "99" });
  try {
    await server.send("initialize", { protocolVersion: "2024-11-05" });
    const res = await server.send("tools/call", {
      name: "cua_screen_info",
      arguments: {},
    });
    assert.equal(res.result.isError, true);
    assert.match(res.result.content[0].text, /Incompatible backend protocolVersion: expected 1, got 99/);
  } finally {
    server.close();
  }
});

test("MCP server enforces backend capabilities flags including inside cua_batch", async () => {
  const server = spawnMcpServer({ MOCK_DISABLE_CAPS: "uiTree,uiInvoke,mouseDrag,clipboardPaste" });
  try {
    await server.send("initialize", { protocolVersion: "2024-11-05" });
    const uiRes = await server.send("tools/call", {
      name: "cua_ui_tree",
      arguments: {},
    });
    assert.equal(uiRes.result.isError, true);
    assert.match(uiRes.result.content[0].text, /does not support uiTree/);

    const batchDrag = await server.send("tools/call", {
      name: "cua_batch",
      arguments: {
        actions: [{ action: "drag", from_x: 0, from_y: 0, to_x: 10, to_y: 10 }],
        screenshot_after: false,
      },
    });
    const dragBody = JSON.parse(batchDrag.result.content[0].text);
    assert.equal(dragBody.ok, false);
    assert.match(dragBody.steps[0].error, /does not support mouseDrag/);

    const batchPaste = await server.send("tools/call", {
      name: "cua_batch",
      arguments: {
        actions: [{ action: "type", text: "merhaba", mode: "paste" }],
        screenshot_after: false,
      },
    });
    const pasteBody = JSON.parse(batchPaste.result.content[0].text);
    assert.equal(pasteBody.ok, false);
    assert.match(pasteBody.steps[0].error, /does not support clipboardPaste/);
  } finally {
    server.close();
  }
});

test("MCP server preserves action and batch results when screenshot_after fails, and forwards window_id", async () => {
  const server = spawnMcpServer({ MOCK_FAIL_SCREENSHOT: "1" });
  try {
    const init = await server.send("initialize", { protocolVersion: "2024-11-05" });
    assert.equal(init.result.serverInfo.version, "1.4.1");

    const click = await server.send("tools/call", {
      name: "cua_mouse_click",
      arguments: { x: 42, y: 84, screenshot_after: true },
    });
    assert.equal(click.result.isError, undefined);
    const clickBody = JSON.parse(click.result.content[0].text);
    assert.equal(clickBody.action.x, 42);
    assert.equal(clickBody.action.y, 84);
    assert.match(clickBody.screenshotError, /simulated screenshot failure/);

    const batch = await server.send("tools/call", {
      name: "cua_batch",
      arguments: {
        actions: [{ action: "focus_window", window_id: "x11:0x0400001" }],
        screenshot_after: true,
      },
    });
    assert.equal(batch.result.isError, undefined);
    const batchBody = JSON.parse(batch.result.content[0].text);
    assert.equal(batchBody.batch.ok, true);
    assert.equal(batchBody.batch.steps[0].result.windowId, "x11:0x0400001");
    assert.match(batchBody.screenshotError, /simulated screenshot failure/);
  } finally {
    server.close();
  }
});

test("MCP server forwards optional screenshot timings metadata", async () => {
  const server = spawnMcpServer();
  try {
    await server.send("initialize", { protocolVersion: "2024-11-05" });
    const shot = await server.send("tools/call", {
      name: "cua_screenshot",
      arguments: { format: "jpeg" },
    });
    assert.equal(shot.result.isError, undefined);
    const meta = JSON.parse(shot.result.content[1].text);
    assert.deepEqual(meta.timings, {
      captureMs: 12.5,
      resizeMs: 3.1,
      encodeMs: 4.2,
      totalMs: 20.0,
    });
  } finally {
    server.close();
  }
});

test("tools/list keeps tool count at 19 after cua_batch extensions", async () => {
  const server = spawnMcpServer();
  try {
    await server.send("initialize", { protocolVersion: "2024-11-05" });
    const list = await server.send("tools/list", {});
    assert.equal(list.result.tools.length, 19);
  } finally {
    server.close();
  }
});

test("cua_batch supports new actions, wait_for_* polling, bounded snapshot, and snapshot_text_after", async () => {
  const server = spawnMcpServer({ MOCK_WINDOW_AFTER_POLLS: "2", MOCK_UI_AFTER_POLLS: "2" });
  try {
    await server.send("initialize", { protocolVersion: "2024-11-05" });
    const res = await server.send("tools/call", {
      name: "cua_batch",
      arguments: {
        actions: [
          { action: "launch_app", app: "notepad", args: "a.txt" },
          { action: "open_url", url: "https://example.com" },
          { action: "wait_for_window", title: "indir", poll_ms: 50, timeout_ms: 1000 },
          { action: "wait_for_ui", query: "Save", poll_ms: 50, timeout_ms: 1000 },
          { action: "ui_click", query: "Save", use_invoke: true },
          { action: "snapshot_text", max_nodes: 120 },
        ],
        snapshot_text_after: true,
      },
    });
    assert.equal(res.result.isError, undefined);
    // snapshot_text_after suppresses screenshot when screenshot_after is omitted -> only text content block
    assert.equal(res.result.content.length, 1);
    const body = JSON.parse(res.result.content[0].text);
    assert.equal(body.batch.ok, true);
    assert.equal(body.batch.executed, 6);
    assert.equal(body.batch.steps[2].result.polls, 2);
    assert.equal(body.batch.steps[3].result.polls, 2);
    assert.equal(body.batch.steps[4].result.method, "invoke");
    assert.ok(body.batch.steps[5].result.elements.length <= 60, "batch snapshot_text must cap elements to 60");
    assert.ok(body.snapshot && Array.isArray(body.snapshot.elements));
    assert.equal(body.screenshot, undefined);

    // Explicit screenshot_after: true + snapshot_text_after: true returns both
    const both = await server.send("tools/call", {
      name: "cua_batch",
      arguments: {
        actions: [{ action: "open_url", url: "https://example.com" }],
        screenshot_after: true,
        snapshot_text_after: true,
      },
    });
    assert.equal(both.result.content.length, 2);
    const bothBody = JSON.parse(both.result.content[1].text);
    assert.ok(bothBody.screenshot);
    assert.ok(bothBody.snapshot);
  } finally {
    server.close();
  }
});

test("cua_batch handles wait_for_* timeout, batch time budget skipped steps, and capability checks", async () => {
  const server = spawnMcpServer({ MOCK_WINDOW_AFTER_POLLS: "99", MOCK_DISABLE_CAPS: "openUrl,launchApp,uiTree" });
  try {
    await server.send("initialize", { protocolVersion: "2024-11-05" });

    // Timeout returns ok:false and respects stop_on_error
    const timedOut = await server.send("tools/call", {
      name: "cua_batch",
      arguments: {
        actions: [
          { action: "wait_for_window", title: "never", poll_ms: 50, timeout_ms: 150 },
          { action: "wait", ms: 50 },
        ],
        stop_on_error: true,
        screenshot_after: false,
      },
    });
    const toBody = JSON.parse(timedOut.result.content[0].text);
    assert.equal(toBody.ok, false);
    assert.equal(toBody.executed, 1);
    assert.match(toBody.steps[0].error, /timed out/i);

    // Capability enforcement for new batch actions
    const capRes = await server.send("tools/call", {
      name: "cua_batch",
      arguments: {
        actions: [
          { action: "open_url", url: "https://example.com" },
          { action: "launch_app", app: "calc" },
          { action: "ui_click", query: "OK" },
        ],
        stop_on_error: false,
        screenshot_after: false,
      },
    });
    const capBody = JSON.parse(capRes.result.content[0].text);
    assert.equal(capBody.ok, false);
    assert.match(capBody.steps[0].error, /does not support openUrl/);
    assert.match(capBody.steps[1].error, /does not support launchApp/);
    assert.match(capBody.steps[2].error, /does not support uiTree/);

    // Total budget marks remaining steps as skipped: "batch time budget"
    const budgetRes = await server.send("tools/call", {
      name: "cua_batch",
      arguments: {
        actions: [
          { action: "wait", ms: 650 },
          { action: "wait", ms: 650 },
          { action: "wait", ms: 650 },
        ],
        max_duration_ms: 1000,
        screenshot_after: false,
      },
    });
    const bBody = JSON.parse(budgetRes.result.content[0].text);
    assert.equal(bBody.ok, false);
    const skipped = bBody.steps.filter((s) => s.skipped === "batch time budget");
    assert.ok(skipped.length >= 1, "expected at least one step skipped for batch time budget");
  } finally {
    server.close();
  }
});
