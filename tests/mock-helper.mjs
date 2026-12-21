import readline from "node:readline";

const rl = readline.createInterface({
  input: process.stdin,
  crlfDelay: Infinity,
});

function reply(id, ok, payload) {
  const msg = ok ? { id, ok: true, result: payload } : { id, ok: false, error: payload };
  process.stdout.write(JSON.stringify(msg) + "\n");
}

rl.on("line", (line) => {
  if (!line || !line.trim()) {
    return;
  }
  let req;
  try {
    req = JSON.parse(line);
  } catch (err) {
    return;
  }

  const { id, cmd } = req;
  const delayMs = Number(req.delayMs || 0);

  const respond = () => {
    switch (cmd) {
      case "backend_info":
        return reply(id, true, {
          protocolVersion: 1,
          platform: "mock",
          displayServer: "mock",
          accessibilityEngine: "mock",
          capabilities: {
            screenshot: true,
            uiTree: true,
            uiInvoke: true,
            unicodeTyping: true,
            clipboardPaste: true,
            mouseDrag: true,
            openUrl: true,
            launchApp: true,
            failsafe: true,
            releaseAll: true,
          },
        });
      case "screen_info":
        return reply(id, true, {
          protocolVersion: 1,
          platform: "mock",
          displayServer: "mock",
          accessibilityEngine: "mock",
          primary: { x: 0, y: 0, width: 1920, height: 1080 },
          virtualScreen: { x: 0, y: 0, width: 1920, height: 1080 },
          monitors: [{ index: 0, name: "mock-0", primary: true, x: 0, y: 0, width: 1920, height: 1080 }],
          cursor: { x: 100, y: 100 },
          pid: process.pid,
        });
      case "release_all":
        if (process.env.MOCK_HELPER_LOG) {
          process.stderr.write("RELEASE_ALL_CALLED\n");
        }
        return reply(id, true, {
          released: true,
          releasedKeys: [],
          releasedButtons: [],
          pid: process.pid,
        });
      case "slow_echo":
        return reply(id, true, { echo: req.value, pid: process.pid });
      case "hang":
        // Intentionally never respond to trigger client timeout + kill.
        return;
      case "mouse_click":
        return reply(id, true, {
          button: req.button || "left",
          clicks: req.clicks || 1,
          x: req.x ?? 100,
          y: req.y ?? 100,
        });
      case "focus_window":
        return reply(id, true, {
          windowId: req.windowId ?? null,
          hwnd: req.hwnd ?? null,
          focused: true,
        });
      case "screenshot":
        if (process.env.MOCK_FAIL_SCREENSHOT === "1") {
          return reply(id, false, "simulated screenshot failure");
        }
        return reply(id, true, {
          captureRect: { x: 0, y: 0, width: 100, height: 100 },
          imageWidth: 100,
          imageHeight: 100,
          scaleX: 1,
          scaleY: 1,
          mimeType: "image/jpeg",
          bytes: 4,
          cursor: { x: 0, y: 0 },
          savedPath: "/tmp/antigravity-cua/latest.jpg",
          base64: "AAAA",
        });
      default:
        return reply(id, false, `Unknown mock command: ${cmd}`);
    }
  };

  if (delayMs > 0) {
    setTimeout(respond, delayMs);
  } else {
    respond();
  }
});

rl.on("close", () => process.exit(0));
process.on("SIGINT", () => process.exit(0));
process.on("SIGTERM", () => process.exit(0));
