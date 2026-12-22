---
name: computer-use
description: Direct Windows and Linux (Wayland & X11) desktop GUI automation using the computer-use MCP server (fast JPEG/PNG screenshots, batched actions, mouse clicks/drags/scroll, Unicode/Turkish keyboard typing, hotkeys with hold_ms, window management, and UI Automation / AT-SPI2). Use when the user asks to operate native desktop apps directly (such as Autodesk Maya, Blender, editors, browsers, or dialogs) with mouse and keyboard.
---

# Desktop Computer Use (Windows & Linux)

You have direct access to the local desktop through the `computer-use` MCP tools (`cua_*`).

## Turbo / Low-Latency Workflow (Default — Fewest Turns)

- **Avoid unnecessary screenshots:** Each screenshot triggers a disk offload + an extra `read_file` turn. Set `screenshot_after: false` on `cua_batch` and action tools unless you genuinely need pixel coordinates.
- **Open URLs & apps in 1 call:**
  - Use `cua_open_url` to open any `http://` / `https://` URL directly in the default browser (~30–50 ms, zero screenshots).
  - Use `cua_launch_app` to focus a running app or launch a new one directly (~30–50 ms, zero screenshots).
- **Read UI as text first:**
  - Use `cua_snapshot_text` to grab both the visible window list AND the focused window's UI Automation tree (accelerated with `CacheRequest`) in one call.
  - Use `cua_ui_tree` + `cua_ui_click` (`use_invoke: true` first for left single-clicks) for buttons, menus, tabs, and inputs instead of guessing coordinates from screenshots. Pass opaque `window_id` from `cua_list_windows` when targeting a specific window (`hwnd` is still accepted on Windows).
- **Only take screenshots for visual/canvas UIs:** Reserve `cua_screenshot` for 3D viewports (Maya, Blender), video thumbnails, or custom-drawn controls absent from UI Automation.

## Fast Batching & Formats

1. **Try UI Automation First for Standard Controls:**
   - Use `cua_ui_tree` to read button, menu, tab, and text field names + exact center coordinates without taking a screenshot (~50–300 ms).
   - Use `cua_ui_click` to click directly by accessibility `query` / `control_type` (set `use_invoke: true` to try native `InvokePattern` first).
2. **Batch Actions to Save Turns:**
   - Use `cua_batch` to chain multiple steps (`focus_window`, `click`, `type`, `key`, `wait`, `drag`, `scroll`) in **one MCP call** and automatically capture the final screenshot (`screenshot_after: true`).
   - Individual action tools (`cua_mouse_click`, `cua_mouse_drag`, `cua_mouse_scroll`, `cua_type_text`, `cua_press_key`, `cua_focus_window`, `cua_ui_click`) also support `wait_ms` and `screenshot_after: true`.
3. **Smart Screenshot Format:**
   - Default `cua_screenshot` is fast **JPEG (`quality: 78`, `max_width: 1024`)** — 4–6× smaller than PNG for normal navigation.
   - For tiny icons, dense menus, or pixel-exact text, crop with `region: { x, y, width, height }`, `max_width: 0`, and `format: "png"`.
   - Use `coordinate_space: "image"` when clicking coordinates read from the most recent `cua_screenshot` (auto-mapped to physical desktop pixels).

## Maya & 3D Viewport Controls

- **Orbit (Tumble):** `cua_mouse_drag` with `modifiers: ["alt"]`, `button: "left"`.
- **Pan (Track):** `cua_mouse_drag` with `modifiers: ["alt"]`, `button: "middle"`.
- **Zoom (Dolly):** `cua_mouse_drag` with `modifiers: ["alt"]`, `button: "right"`, or `cua_mouse_scroll`.
- **Frame selection:** `cua_press_key` with `keys: "f"`.
- **Move / Rotate / Scale tools:** `w` / `e` / `r` keys.
- **Hold keys (e.g. hotbox / movement):** `cua_press_key` supports `hold_ms` (`10..5000`).

## Typing & Hotkeys

- `cua_type_text` uses `mode: "auto"` by default (layout-aware hardware keys + `KEYEVENTF_UNICODE` fallback), and also supports explicit `mode: "unicode"` or `mode: "paste"` so **Turkish characters (`ç, ğ, ı, İ, ö, ş, ü`)** work accurately regardless of keyboard layout.
- `cua_press_key` accepts `'enter'`, `'esc'`, `'ctrl+s'`, `'ctrl+shift+p'`, `'alt+tab'`, or key arrays.

## Safety & Failsafe

- **Emergency Stop:** Moving the physical mouse to the top-left corner `(0, 0)` triggers `FAILSAFE_TRIGGERED` and blocks all further mouse/keyboard actions until the user moves the cursor away. Stop immediately and report this to the user if triggered.
- **Ask Before Destructive Actions:** Never delete files, overwrite unsaved work, submit payments, or send messages without explicit user confirmation.
