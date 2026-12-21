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

function createMockClient(extraEnv = {}) {
  return new HelperClient({
    command: process.execPath,
    args: [MOCK_HELPER_PATH],
    platform: "mock",
    env: extraEnv,
  });
}

function spawnMcpServer(extraEnv = {}) {
  const proc = spawn(process.execPath, [SERVER_PATH], {
    stdio: ["pipe", "pipe", "pipe"],
    env: {
      ...process.env,
      CUA_HELPER_CMD: process.execPath,
      CUA_HELPER_ARGS: JSON.stringify([MOCK_HELPER_PATH]),
      ...extraEnv,
    },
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
    // Queued immediately with a timeout shorter than the first command's runtime.
    const second = client.call("slow_echo", { value: "second", delayMs: 0 }, 100);

    const [r1, r2] = await Promise.all([first, second]);
    assert.equal(r1.echo, "first");
    assert.equal(r2.echo, "second");
    assert.equal(r1.pid, r2.pid, "helper should not have been restarted");
  } finally {
    client.close();
  }
});

test("timeout kills old helper, ignores stale exit, and triggers release_all before next call", async () => {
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

    // Wait briefly so the old process exit event fires before/during the next call.
    await new Promise((r) => setTimeout(r, 80));

    const after = await client.call("screen_info", {}, 2000);
    assert.notEqual(after.pid, before.pid, "fresh helper process must be spawned after timeout");
    assert.ok(sentCmds.includes("release_all"), "release_all must be sent after timeout restart");
  } finally {
    client.close();
  }
});

test("resolveBackendSpec handles CUA_HELPER_CMD, win32, and missing linux backend", () => {
  const custom = resolveBackendSpec("linux", {
    CUA_HELPER_CMD: "/opt/custom-cua",
    CUA_HELPER_ARGS: '["--daemon","--debug"]',
  });
  assert.equal(custom.command, "/opt/custom-cua");
  assert.deepEqual(custom.args, ["--daemon", "--debug"]);

  const win = resolveBackendSpec("win32", {});
  assert.ok(win.command.endsWith("WinCuaHelper.exe"));
  assert.deepEqual(win.args, ["--daemon"]);

  assert.throws(
    () => resolveBackendSpec("linux", {}),
    /Linux backend not installed yet.*PROTOCOL\.md/
  );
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

test("MCP server enforces backend capabilities flags", async () => {
  const server = spawnMcpServer({ MOCK_DISABLE_CAPS: "uiTree,uiInvoke" });
  try {
    await server.send("initialize", { protocolVersion: "2024-11-05" });
    const res = await server.send("tools/call", {
      name: "cua_ui_tree",
      arguments: {},
    });
    assert.equal(res.result.isError, true);
    assert.match(res.result.content[0].text, /does not support uiTree/);
  } finally {
    server.close();
  }
});

test("MCP server preserves action and batch results when screenshot_after fails, and forwards window_id", async () => {
  const server = spawnMcpServer({ MOCK_FAIL_SCREENSHOT: "1" });
  try {
    const init = await server.send("initialize", { protocolVersion: "2024-11-05" });
    assert.equal(init.result.serverInfo.version, "1.3.0");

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
