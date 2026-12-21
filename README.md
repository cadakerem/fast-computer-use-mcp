# Windows Computer Use MCP

Fast, zero-dependency Windows desktop GUI automation via a local **Model Context Protocol (MCP)** server backed by a native C# daemon (`WinCuaHelper.exe`).

Designed for AI agents (Antigravity, Claude Desktop, or any stdio MCP client) that need low-latency, token-efficient control over native Windows applications, browsers, and 3D viewports.

## Key Features

- **Zero external dependencies:** Pure Node.js ESM (`src/server.mjs`) + native C# (`src/WinCuaHelper.cs`) compiled with Windows' built-in .NET Framework `csc.exe`.
- **UI Automation first (turbo mode):** `cua_snapshot_text` returns the visible window list + UI Automation tree (accelerated with `CacheRequest`) in ~100–300 ms — no screenshot or image tokens required.
- **Native invoke & click:** `cua_ui_click` triggers `InvokePattern` directly when supported, falling back to exact center coordinates.
- **Action batching:** `cua_batch` chains up to 25 steps (`focus_window`, `click`, `drag`, `scroll`, `type`, `key`, `wait`) in one MCP round-trip.
- **Smart screenshots:** Defaults to fast JPEG (`max_width: 1024`, `quality: 78`); supports lossless PNG, `region` cropping, coordinate grids, and automatic `coordinate_space: "image"` mapping for pixel-accurate clicks.
- **True Unicode typing:** Uses Win32 `KEYEVENTF_UNICODE` so Turkish (`ç, ğ, ı, İ, ö, ş, ü`) and international characters type accurately regardless of keyboard layout.
- **3D viewport friendly:** Supports modifier drags (`Alt+Left/Middle/Right`) and `hold_ms` (`10–5000 ms`) for Maya, Blender, and similar apps.
- **Built-in failsafe:** Moving the physical cursor to the top-left corner `(0, 0)` immediately blocks further input (`FAILSAFE_TRIGGERED`).

## Architecture

```text
MCP Client (stdio JSON-RPC)
        │
        ▼
  src/server.mjs          (Node.js ESM, zero npm deps)
        │  newline-delimited JSON pipe
        ▼
  src/WinCuaHelper.exe    (C# .NET Framework x64 daemon, Per-Monitor DPI v2)
        ├── Win32 Input / Window / Clipboard APIs
        ├── UIAutomationClient (CacheRequest + InvokePattern)
        └── GDI+ Screen Capture (JPEG / PNG)
```

## Prerequisites

- **Windows 10 / 11 (x64)**
- **Node.js 18+**
- **.NET Framework 4.x Developer/Runtime** (built into Windows; `csc.exe` at `C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe`)

## Quick Start

1. **Clone the repository:**
   ```powershell
   git clone https://github.com/cadakerem/windows-computer-use-mcp.git
   cd windows-computer-use-mcp
   ```

2. **Compile the native helper:**
   ```powershell
   .\build.ps1
   ```
   This builds `src\WinCuaHelper.exe` directly from `src\WinCuaHelper.cs` so you never have to trust a prebuilt binary.

3. **Register with your MCP client:**
   Copy `mcp_config.example.json` to your client's MCP configuration (e.g., Antigravity plugin `mcp_config.json`) and replace `<PATH_TO_REPO>` with the full path to this repository:
   ```json
   {
     "mcpServers": {
       "computer-use": {
         "command": "node",
         "args": [
           "C:\\path\\to\\windows-computer-use-mcp\\src\\server.mjs"
         ]
       }
     }
   }
   ```

## Available Tools (19)

| Category | Tool | Description |
| :--- | :--- | :--- |
| **Screen & Windows** | `cua_screen_info` | Monitor layout, virtual desktop bounds, primary dimensions, and cursor position |
| | `cua_list_windows` | Visible windows with `hwnd`, title, process, PID, bounds, minimized, and focused state |
| | `cua_focus_window` | Restore and focus a window by `hwnd`, title substring, or process name |
| | `cua_open_url` | Open an `http://` or `https://` URL directly in the default browser |
| | `cua_launch_app` | Focus a running app or launch a new executable directly |
| **UI Automation** | `cua_snapshot_text` | Compact 1-shot window list + UI Automation tree (`CacheRequest`) |
| | `cua_ui_tree` | Query accessibility tree elements with names, types, bounds, and center coordinates |
| | `cua_ui_click` | Find and click/invoke a UI element by accessibility query or control type |
| **Vision** | `cua_screenshot` | Fast JPEG or lossless PNG screenshot (monitor, window, or cropped `region`) |
| **Mouse & Keyboard** | `cua_mouse_move` | Move the cursor |
| | `cua_mouse_click` | Click (`left`/`right`/`middle`, 1–3 clicks, modifiers) |
| | `cua_mouse_down` | Press and hold a mouse button |
| | `cua_mouse_up` | Release a mouse button |
| | `cua_mouse_drag` | Smooth drag with optional modifiers (e.g. `Alt` orbit/pan/zoom in 3D apps) |
| | `cua_mouse_scroll` | Vertical or horizontal scroll |
| | `cua_type_text` | Layout-independent Unicode typing (`KEYEVENTF_UNICODE`) |
| | `cua_press_key` | Single keys or hotkey combos (`ctrl+w`, `ctrl+shift+p`, etc.) with `hold_ms` |
| **Control & Batching** | `cua_wait` | Wait for a specified duration in milliseconds |
| | `cua_batch` | Execute up to 25 actions sequentially in a single MCP call |

## Security & Safety

- Because this server grants an AI agent mouse, keyboard, and window control, run it only with trusted local clients and models.
- **Emergency stop:** Move the physical mouse cursor to `(0, 0)` (top-left corner of the primary monitor) to trigger `FAILSAFE_TRIGGERED` and halt further input actions.
- Source code is intentionally self-contained with zero third-party packages for easy auditing.

## Roadmap

- [x] Windows 10/11 native C# helper + UI Automation + Unicode typing
- [ ] Optional Linux backend (X11 / Wayland + AT-SPI accessibility bridge)

## License

[MIT](LICENSE)
