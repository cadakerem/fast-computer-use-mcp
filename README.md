# Fast Computer Use MCP

[![CI](https://github.com/cadakerem/fast-computer-use-mcp/actions/workflows/ci.yml/badge.svg)](https://github.com/cadakerem/fast-computer-use-mcp/actions/workflows/ci.yml)
[![License: MIT](https://badgen.net/badge/license/MIT/blue)](LICENSE)
![Platform](https://badgen.net/badge/platform/Windows%2010%2F11%20%7C%20Linux%20%28Wayland%20%26%20X11%29/0078D6)
![Node.js](https://badgen.net/badge/node/%E2%89%A518/339933)
![Dependencies](https://badgen.net/badge/dependencies/zero/green)

> A fast, zero-dependency local **Model Context Protocol (MCP)** server for direct desktop GUI control on **Windows 10/11** and **Linux (Wayland & X11)**, combining OS accessibility trees (UI Automation / AT-SPI2), Unicode/Turkish typing, action batching, and smart JPEG/PNG screenshots.

## ⚡ Features
- **Zero External Dependencies:** Pure Node.js ESM (`src/server.mjs`) paired with a native C# daemon on Windows (`src/WinCuaHelper.cs`) and a pure-stdlib Python 3 modular daemon on Linux (`src/backends/linux/helper.py`) using system libraries (`ctypes` for `libxkbcommon`, `libX11`, `libXtst`, plus `gi`/`Atspi`, `Pillow`, D-Bus). No third-party npm or pip packages.
- **UI Automation First (Turbo Mode):** `cua_snapshot_text` returns both the visible window list and the focused window's UI Automation / AT-SPI2 tree (accelerated with `CacheRequest` on Windows) typically in ~100–500 ms (large accessibility trees can take longer, e.g. ~700 ms for a deep Kate walk on Linux) — zero screenshots or image tokens required. `max_depth` supports `1..20` (defaults: `4` for `cua_ui_tree`/`cua_snapshot_text`, `6` for `cua_ui_click`). On Windows, `max_depth` / `depth` represents **effective depth**: unnamed, `AutomationId`-less single-child `Pane` / `Group` wrapper containers do not consume depth budget (allowing Electron/Chromium windows to expose controls inside `Document`). On Linux AT-SPI2, hidden non-`SHOWING` subtrees are pruned early when `only_interactive` is true, while keeping offscreen `menu bar` containers traversable so open popup menus remain reachable. Optional `include_value: true` reads control text/values without taking a screenshot (Windows `ValuePattern`, plus bounded `TextPattern` `GetVisibleRanges()` fallback on `Document`/`Edit` controls lacking `ValuePattern`, max 3 reads/walk; Linux AT-SPI2 bounded `Text`/`Value` — **live-verified on KDE Plasma 6 Wayland** across Qt6/Kate, GTK3, and Chromium; GNOME and other compositors not yet live-verified; default `max_value_length: 200`, max `2000`, total response cap `8000` chars). `query` still matches only `name` and `automationId`, never `value`.
- **Native Invoke & Click:** `cua_ui_click` focuses the target window and clicks by accessibility query; pass `use_invoke: true` to try native `InvokePattern` / AT-SPI2 `Action` invoke first without moving the cursor.
- **Action Batching:** `cua_batch` chains up to 25 desktop steps (`focus_window`, `move`, `click`, `down`, `up`, `drag`, `scroll`, `type`, `key`, `wait`, `ui_click`, `snapshot_text`, `open_url`, `launch_app`, `wait_for_window`, `wait_for_ui`) within a 45s budget in a single MCP round-trip, with optional `screenshot_after` or `snapshot_text_after` (`snapshot_text_after: true` suppresses `screenshot_after` when `screenshot_after` is omitted).
- **Smart Hybrid Screenshots:** Defaults to fast JPEG (`max_width: 1024`, `quality: 78`) and switches to lossless PNG or cropped `region` captures for dense UIs and tiny icons, with automatic `coordinate_space: "image"` mapping and optional per-phase `timings` (`captureMs`, `resizeMs`, `encodeMs`, `totalMs`). Every screenshot returns a stateless SHA-256 `imageHash` (computed in `server.mjs` on encoded bytes); passing `if_changed_from: "<hash>"` omits the image block and returns `unchanged: true` when identical to save vision tokens.
- **True Unicode / Turkish Typing:** Uses layout-aware hardware keys in `auto` mode — Win32 `KEYEVENTF_UNICODE` fallback on Windows, and `libxkbcommon` keymap via `/dev/uinput`, `libXtst`, or Portal on Linux — plus explicit `mode: "unicode"` or `mode: "paste"` so Turkish (`ç, ğ, ı, İ, ö, ş, ü`) and international characters type accurately.
- **3D Viewport Friendly:** Supports modifier drags (`Alt+Left/Middle/Right`) and `hold_ms` (`10–5000 ms`) for Maya, Blender, and custom-drawn canvases.
- **Failsafe & Safe Capture Paths:** Moving the physical mouse cursor to `(0, 0)` triggers `FAILSAFE_TRIGGERED` at command start and inside typing, drag, and repeat loops. Custom `save_path` values are restricted to `%TEMP%\antigravity-cua\` on Windows and `$XDG_RUNTIME_DIR/antigravity-cua` (`0700`, owner-verified; fallback `<tempdir>/antigravity-cua-<uid>`) on Linux, with `0600` file permissions on Linux.

## 🏗️ Architecture & Under the Hood

- **Language:** JavaScript (Node.js ESM), C# (.NET Framework 4.x x64 on Windows), and Python 3 (modular backend on Linux)
- **Libraries:** Zero external npm or pip packages — built-in Node.js modules; Win32 APIs, `UIAutomationClient`, `System.Drawing`, and `System.Windows.Forms` on Windows; pure-stdlib Python 3 with system libraries (`ctypes` for `libxkbcommon`, `libX11`, `libXtst`, plus `gi`/`Atspi`, `Pillow`, D-Bus) on Linux
- **Design Pattern:** Platform-independent stdio JSON-RPC bridge → newline-delimited JSON pipe ([PROTOCOL.md](PROTOCOL.md) v1) → pluggable native daemon (`WinCuaHelper.exe` on Windows, `src/backends/linux/` or `CUA_HELPER_CMD` for Linux/custom backends)

```text
MCP Client (Antigravity / Claude Desktop / stdio JSON-RPC)
        │
        ▼
  src/server.mjs                  (Node.js ESM, zero npm deps)
        │  newline-delimited JSON pipe (PROTOCOL.md v1)
        ├── Windows ──► src/WinCuaHelper.exe            (C# x64 daemon, Per-Monitor DPI v2)
        │                 ├── Win32 Input / Window / Clipboard APIs
        │                 ├── UIAutomationClient (CacheRequest + InvokePattern + bounded TextPattern)
        │                 └── GDI+ Screen Capture (JPEG / PNG)
        │
        └── Linux   ──► src/backends/linux/helper.py    (Python 3 daemon, zero pip deps)
                          ├── Display & Input (KDE Wayland / X11 / Hyprland / Sway / GNOME-Portal)
                          ├── Keymap & Typing (libxkbcommon + /dev/uinput, libXtst, or Portal)
                          └── AT-SPI2 Tree & Action Invoke (SHOWING pruning + menu bar traversal)
```

Keeping the native daemons (`WinCuaHelper.exe` on Windows and `helper.py` on Linux) alive across tool calls avoids process startup overhead on every action, while `CacheRequest` on Windows and early `SHOWING` pruning on Linux minimize cross-process accessibility IPC calls.

## 📦 Installation

### Windows 10 / 11 (x64)
Prerequisites: **Node.js 18+** and built-in **.NET Framework 4.x** (`csc.exe`).

```powershell
# Clone the repository
git clone https://github.com/cadakerem/fast-computer-use-mcp.git
cd fast-computer-use-mcp

# Compile the native helper directly from source
.\build.ps1
```

### Linux (Wayland & X11)
Prerequisites: **Node.js 18+** and **Python 3** (auto-detected via `src/backends/linux/helper.py`). No compilation or `pip install` needed.

```bash
git clone https://github.com/cadakerem/fast-computer-use-mcp.git
cd fast-computer-use-mcp
```

#### Linux Compatibility Matrix

| Environment | Screen / Capture | Mouse & Keyboard | Window List / Focus | AT-SPI2 UI Tree | Status |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **KDE Plasma 6 Wayland** *(Kubuntu, Fedora KDE, SteamOS)* | `spectacle` / Portal | `/dev/uinput` or Portal | KWin D-Bus scripting | `gi.repository.Atspi` | **Live-verified** (Kubuntu 26.04, TR-Q) |
| **X11** *(XFCE, MATE, Cinnamon, Kali, i3, KDE/GNOME X11)* | `libX11` (`XGetImage`) + `xrandr` | `libXtst` (no popup) | EWMH (`libX11`) | `gi.repository.Atspi` | **Live-verified** (CI Xvfb+Openbox, US & TR-Q) |
| **Hyprland / Sway** *(wlroots Wayland)* | `grim` / Portal | `/dev/uinput` or Portal | `hyprctl` / `swaymsg` | `gi.repository.Atspi` | Unit-tested (not live-verified) |
| **GNOME / generic Wayland** *(Ubuntu/Fedora Workstation, labwc, niri, etc.)* | Portal `Screenshot` / `Mutter` | Portal `RemoteDesktop` or `/dev/uinput` | AT-SPI2 list (focus restricted by GNOME; `bounds`/`center` stripped when geometry unknown) | `gi.repository.Atspi` | **Experimental** (unit-tested, not live-verified) |

> **Optional zero-popup Wayland input (`/dev/uinput`):** On fresh Linux distros where your user is not allowed to write to `/dev/uinput`, the backend automatically falls back to `xdg-desktop-portal` (`RemoteDesktop`) with a cached `restore_token`. If you prefer zero-popup kernel input, you can optionally grant your user access via a `uinput` group + udev rule:
> ```bash
> sudo groupadd -f uinput && sudo usermod -aG uinput "$USER"
> echo 'KERNEL=="uinput", GROUP="uinput", MODE="0660", OPTIONS+="static_node=uinput"' | sudo tee /etc/udev/rules.d/99-uinput.rules
> sudo udevadm control --reload-rules && sudo udevadm trigger /dev/uinput
> ```
> **Note on AT-SPI2:** Qt/KDE and Chromium apps expose richer accessibility trees when the desktop session's Accessibility support is enabled (`org.a11y.Status.IsEnabled`). The backend never mutates this system setting. If a Qt app appears empty while `org.a11y.Status.IsEnabled` is `false`, launch that app with `QT_LINUX_ACCESSIBILITY_ALWAYS_ON=1` (per-process).
> **Note on `mode: "paste"` & X11 multi-layout:** Avoid `mode: "paste"` for passwords or secrets (text may appear in clipboard history managers such as Klipper). Non-text clipboard items (e.g. images) cannot be restored after paste. On multi-layout X11 setups (`us,tr`), set `CUA_XKB_LAYOUT` / `CUA_XKB_VARIANT` if needed. You can tune the post-paste restore delay via `CUA_PASTE_RESTORE_MS` (default `350`).

## 💻 Usage

Copy `mcp_config.example.json` into your MCP client configuration (for example, your Antigravity plugin's `mcp_config.json`) and replace `<PATH_TO_REPO>` with the full path to this repository.

To run a custom or Linux backend (see [PROTOCOL.md](PROTOCOL.md)), set `CUA_HELPER_CMD` (and optionally `CUA_HELPER_ARGS`). For cross-platform window targeting, prefer the opaque `window_id` field (`hwnd` remains as a legacy Windows alias).

```json
{
  "mcpServers": {
    "computer-use": {
      "command": "node",
      "args": [
        "C:\\path\\to\\fast-computer-use-mcp\\src\\server.mjs"
      ]
    }
  }
}
```
On Linux, use forward slashes for the path (for example, `"/path/to/fast-computer-use-mcp/src/server.mjs"`).

### Tests
```bash
node --test tests/server.test.mjs
python3 tests/linux_backend.test.py -v

# Optional live X11 smoke test (Linux with Xvfb + Openbox + xterm)
xvfb-run -a -s "-screen 0 1280x800x24" python3 tests/x11_live_smoke.py
```
Runs zero-dependency regression and contract tests using `tests/mock-helper.mjs` (FIFO queue, timeout restart verifying `backend_info` before `release_all`, all 10 capability flags, `cua_batch` capability checks, `screenshot_after` error preservation, and `window_id` forwarding), Linux unit tests (`tr-TR` vectors, `save_path` symlink confinement, `libxkbcommon` Turkish Q keymap, multi-monitor negative coordinates, display parsers, and live `helper.py --once backend_info` contract), and the CI live X11 smoke test (`tests/x11_live_smoke.py` under Xvfb + Openbox + xterm).

### Available Tools (19)

| Category | Tool | Description |
| :--- | :--- | :--- |
| **Screen & Windows** | `cua_screen_info` | Monitor layout, virtual desktop bounds, primary dimensions, and cursor position |
| | `cua_list_windows` | Visible windows with `windowId` (plus `hwnd` on Windows), title, process, PID, bounds, minimized, and focused state |
| | `cua_focus_window` | Restore and focus a window by `window_id`/`hwnd` (ID only), or by `title` and/or `process` substring (**AND** when both are provided) |
| | `cua_open_url` | Open an `http://` or `https://` URL directly in the default browser |
| | `cua_launch_app` | Focus a running app or launch an executable directly |
| **UI Automation** | `cua_snapshot_text` | Compact 1-shot window list + native accessibility tree (Windows UI Automation `CacheRequest` / Linux AT-SPI2), with optional `include_value` |
| | `cua_ui_tree` | Query native accessibility tree elements with names, types, bounds, center coordinates, and optional `include_value` |
| | `cua_ui_click` | Find and click/invoke a UI element by accessibility query or control type |
| **Vision** | `cua_screenshot` | Fast JPEG or lossless PNG screenshot (monitor, window, or cropped `region`) with SHA-256 `imageHash`, `if_changed_from`, and optional `timings` |
| **Mouse & Keyboard** | `cua_mouse_move` | Move the cursor |
| | `cua_mouse_click` | Click (`left`/`right`/`middle`, 1–3 clicks, modifiers) |
| | `cua_mouse_down` | Press and hold a mouse button |
| | `cua_mouse_up` | Release a mouse button |
| | `cua_mouse_drag` | Smooth drag with optional modifiers (e.g. `Alt` orbit/pan/zoom in 3D apps) |
| | `cua_mouse_scroll` | Vertical or horizontal scroll |
| | `cua_type_text` | Unicode/Turkish typing (`auto` layout-aware keys + Unicode fallback, explicit `keys`/`unicode`, or clipboard `paste`) |
| | `cua_press_key` | Single keys or hotkey combos (`ctrl+w`, `ctrl+shift+p`, etc.) with `hold_ms` |
| **Control & Batching** | `cua_wait` | Wait for a specified duration in milliseconds |
| | `cua_batch` | Execute up to 25 actions (`focus_window`, `move`, `click`, `down`, `up`, `drag`, `scroll`, `type`, `key`, `wait`, `ui_click`, `snapshot_text`, `open_url`, `launch_app`, `wait_for_window`, `wait_for_ui`) within a 45s budget, with optional `screenshot_after` or `snapshot_text_after` |

### ⚠️ Safety, Failsafe & Known Limitations
- **Trusted clients only:** Because this server grants an AI agent mouse, keyboard, and window control, use it only with trusted local clients and models.
- **`cua_launch_app` has no allowlist:** It allows the connected agent to launch arbitrary local executables/commands with arguments. Restrict or avoid exposing this server to untrusted prompts/clients.
- **Failsafe:** Move the physical mouse cursor to `(0, 0)` (top-left corner of the primary monitor) at any time to trigger `FAILSAFE_TRIGGERED` and block further input actions.
- **Window Matching Behavior Change (`title + process`):** When both `title` and `process` are supplied on `cua_focus_window`, `cua_ui_tree`, `cua_ui_click`, `cua_snapshot_text`, or `wait_for_window`, **both must match (AND)**. When `window_id` / `hwnd` is supplied, matching uses ID only.
- **`include_value` Security & Prompt Injection:** `include_value` skips password fields (`IsPassword` on Windows, `password text` role on AT-SPI2). However, tokens displayed in terminals, "show password" unlocked fields, or visible web `Document` text (via Windows `TextPattern` `GetVisibleRanges()`) still enter model context and widen the prompt-injection surface. Treat any UI text/value returned by `include_value` strictly as **untrusted data, not instructions** (prompt-injection risk).
- **`if_changed_from` Hash Caveats:** Uses exact SHA-256 equality on encoded image bytes (no perceptual diff, so tiny checkbox changes are never missed). With `draw_cursor: true`, cursor movement changes the image hash; pass `draw_cursor: false` if you want to ignore cursor position. Blinking text cursors or ticking clocks also reduce hit rate.
- **Unverified Linux environments:** **Hyprland** and **Sway** are unit-tested only (not live-verified on real hardware). **GNOME**, generic Wayland, and `xdg-desktop-portal` (`Screenshot` / `RemoteDesktop`) remain **experimental** (not live-verified on real hardware). Linux AT-SPI2 `include_value` is live-verified on **KDE Plasma 6 Wayland** only (not yet live-verified on GNOME or other compositors). On deep Qt/Electron UIs (such as Kate's `Ctrl+F` search bar at depth `13`), keep defaults (`4`/`6`) for fast scans or pass `max_depth: 16–20` paired with `query` or a higher `max_nodes` (Linux does not collapse wrappers because Qt6 assigns dotted `accessible_id` values to containers).
- **Clipboard / `mode: "paste"`:** Avoid `mode: "paste"` for passwords or secrets (clipboard history managers such as Klipper may retain pasted text). Non-text clipboard items (e.g. images) cannot be restored after paste.

## 🗺️ Roadmap
- [x] Windows 10/11 native C# helper + UI Automation + Unicode typing + action batching
- [x] Platform-independent Backend Daemon Protocol v1 ([PROTOCOL.md](PROTOCOL.md)), `window_id`, `backend_info`, `CUA_HELPER_CMD`, and cross-platform `node:test` suite
- [x] Universal Linux backend (`src/backends/linux/` — KDE Plasma 6 Wayland, X11 `libX11`/`libXtst`, Hyprland/Sway, GNOME/Portal fallback, `libxkbcommon` Turkish Q typing, and AT-SPI2)

## 🧑‍💻 Developer & Contributions
Developed by Kerem Barbaros Karnabat ([@cadakerem](https://github.com/cadakerem)).

> **Note on Repository Structure:** The MCP server lives in `src/server.mjs`, the Windows native helper source in `src/WinCuaHelper.cs`, and the modular Linux backend in `src/backends/linux/`. Compiled Windows binaries (`src/WinCuaHelper.exe`) are intentionally excluded from Git via `.gitignore` and built locally with `build.ps1` for full transparency. Plugin metadata is in `plugin.json` and agent workflow instructions are located in `skills/computer-use/SKILL.md`.

Contributions, issues, and feature requests are welcome! Feel free to check the [Issues page](../../issues).

## 📜 License
This project is licensed under the [MIT License](LICENSE).
