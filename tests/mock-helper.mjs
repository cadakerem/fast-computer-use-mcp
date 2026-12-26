import readline from "node:readline";

const rl = readline.createInterface({
  input: process.stdin,
  crlfDelay: Infinity,
});

let listWindowPolls = 0;
let uiTreePolls = 0;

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
      case "backend_info": {
        const disabled = new Set(
          (process.env.MOCK_DISABLE_CAPS || "")
            .split(",")
            .map((s) => s.trim())
            .filter(Boolean)
        );
        const protocolVersion = process.env.MOCK_PROTOCOL_VERSION
          ? Number(process.env.MOCK_PROTOCOL_VERSION)
          : 1;
        return reply(id, true, {
          protocolVersion,
          platform: "mock",
          displayServer: "mock",
          accessibilityEngine: "mock",
          capabilities: {
            screenshot: !disabled.has("screenshot"),
            uiTree: !disabled.has("uiTree"),
            uiInvoke: !disabled.has("uiInvoke"),
            unicodeTyping: !disabled.has("unicodeTyping"),
            clipboardPaste: !disabled.has("clipboardPaste"),
            mouseDrag: !disabled.has("mouseDrag"),
            openUrl: !disabled.has("openUrl"),
            launchApp: !disabled.has("launchApp"),
            failsafe: !disabled.has("failsafe"),
            releaseAll: !disabled.has("releaseAll"),
          },
        });
      }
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
      case "list_windows": {
        listWindowPolls++;
        const after = Number(process.env.MOCK_WINDOW_AFTER_POLLS || 0);
        if (after > 0 && listWindowPolls < after) {
          return reply(id, true, []);
        }
        if (process.env.MOCK_MULTI_WINDOWS === "1") {
          return reply(id, true, [
            {
              windowId: "mock:1",
              title: "Alpha Window",
              process: "chrome",
              pid: 1001,
              x: 0,
              y: 0,
              width: 800,
              height: 600,
              minimized: false,
              focused: false,
            },
            {
              windowId: "mock:2",
              title: "Alpha Window",
              process: "notepad",
              pid: 1002,
              x: 10,
              y: 10,
              width: 800,
              height: 600,
              minimized: false,
              focused: true,
            },
            {
              windowId: "mock:3",
              title: "Beta Window",
              process: "notepad",
              pid: 1003,
              x: 20,
              y: 20,
              width: 800,
              height: 600,
              minimized: false,
              focused: false,
            },
          ]);
        }
        return reply(id, true, [
          {
            windowId: "mock:1",
            title: "Delayed İndir App",
            process: "mockapp",
            pid: 1234,
            x: 0,
            y: 0,
            width: 800,
            height: 600,
            minimized: false,
            focused: true,
          },
        ]);
      }
      case "ui_tree": {
        uiTreePolls++;
        const after = Number(process.env.MOCK_UI_AFTER_POLLS || 0);
        if (after > 0 && uiTreePolls < after) {
          return reply(id, true, { windowId: "mock:1", count: 0, truncated: false, elapsedMs: 1, elements: [] });
        }
        if (req.includeValue) {
          const maxLen = Math.max(1, Math.min(2000, Number(req.maxValueLength || 200)));
          const fullVal = "Hello-World-Value-1234567890-ABCDEFGHIJKLMNOPQRSTUVWXYZ";
          const valTruncated = fullVal.length > maxLen;
          const normalEl = {
            name: req.query || "NormalInput",
            controlType: req.controlType || "Edit",
            depth: 1,
            value: valTruncated ? fullVal.slice(0, maxLen) : fullVal,
          };
          if (valTruncated) normalEl.valueTruncated = true;
          const secretEl = {
            name: "SecretInput",
            controlType: "Edit",
            depth: 1,
          };
          const out = {
            windowId: "mock:1",
            count: 2,
            truncated: false,
            elapsedMs: 2,
            elements: [normalEl, secretEl],
          };
          if (valTruncated) out.valueTruncated = true;
          return reply(id, true, out);
        }
        return reply(id, true, {
          windowId: "mock:1",
          count: 1,
          truncated: false,
          elapsedMs: 2,
          elements: [{ name: req.query || "Submit", controlType: req.controlType || "Button", depth: 1 }],
        });
      }
      case "ui_click":
        return reply(id, true, {
          method: req.useInvoke ? "invoke" : "mouse_click",
          element: { name: req.query || "Submit", controlType: req.controlType || "Button" },
        });
      case "snapshot_text": {
        if (req.includeValue) {
          const maxLen = Math.max(1, Math.min(2000, Number(req.maxValueLength || 200)));
          const fullVal = "Snapshot-Value-1234567890-ABCDEFGHIJKLMNOPQRSTUVWXYZ";
          const valTruncated = fullVal.length > maxLen;
          const normalEl = {
            name: "NormalInput",
            controlType: "Edit",
            depth: 1,
            value: valTruncated ? fullVal.slice(0, maxLen) : fullVal,
          };
          if (valTruncated) normalEl.valueTruncated = true;
          const secretEl = {
            name: "SecretInput",
            controlType: "Edit",
            depth: 1,
          };
          const out = {
            targetWindowId: "mock:1",
            windows: [{ windowId: "mock:1", title: "Mock", process: "mockapp", focused: true, minimized: false }],
            count: 2,
            truncated: false,
            elapsedMs: 3,
            elements: [normalEl, secretEl],
          };
          if (valTruncated) out.valueTruncated = true;
          return reply(id, true, out);
        }
        const count = Number(req.maxNodes || 80);
        const elements = Array.from({ length: count }, (_, i) => ({
          name: `El-${i}`,
          controlType: "Button",
          depth: 1,
        }));
        return reply(id, true, {
          targetWindowId: "mock:1",
          windows: [{ windowId: "mock:1", title: "Mock", process: "mockapp", focused: true, minimized: false }],
          count: elements.length,
          truncated: false,
          elapsedMs: 3,
          elements,
        });
      }
      case "open_url":
        return reply(id, true, { opened: true, url: req.url, elapsedMs: 1 });
      case "launch_app":
        return reply(id, true, { action: "launched", app: req.app, args: req.args || "", elapsedMs: 1 });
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
          timings: { captureMs: 12.5, resizeMs: 3.1, encodeMs: 4.2, totalMs: 20.0 },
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
