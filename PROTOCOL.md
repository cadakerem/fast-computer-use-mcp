# Backend Daemon Protocol v1

`src/server.mjs` is a platform-independent MCP (stdio JSON-RPC) bridge. It delegates all OS desktop interactions to a persistent backend daemon speaking **Protocol v1** over UTF-8 newline-delimited JSON pipes.

This separation allows Windows (`src/WinCuaHelper.cs`), Linux (`src/backends/linux/` — Wayland/X11 + AT-SPI2), and automated regression tests (`tests/mock-helper.mjs`) to share the exact same MCP tool surface.

## 1. Transport & Process Lifecycle

- **Launch arguments:** Backend is spawned with `--daemon` by default.
- **Encoding:** `stdin` and `stdout` MUST use **UTF-8** with `\n`-delimited JSON lines (one JSON object per line).
- **Diagnostics:** Free-form logs go to `stderr` only (never `stdout`).
- **Serialization:** `server.mjs` serializes requests in a FIFO queue and starts each command's timeout timer only when it is written to `stdin`.
- **Protocol handshake & capabilities:** On every newly started backend process, `server.mjs` calls `backend_info` once and requires `protocolVersion === 1` (killing incompatible daemons with a clear error). Before running gated tools (`screenshot`, `uiTree`, `uiInvoke`, `mouseDrag`, `openUrl`, `launchApp`, `clipboardPaste`), `server.mjs` checks `capabilities.<feature>` and rejects calls when explicitly `false`.
- **Timeout recovery:** On timeout, `server.mjs` kills the stuck daemon, guards stale `line`/`error`/`exit` handlers with process identity checks, and automatically sends `release_all` to the freshly spawned daemon before the next command.

## 2. Envelope Format

**Request (server → daemon):**
```json
{ "id": 1, "cmd": "screen_info" }
```

**Success response (daemon → server):**
```json
{ "id": 1, "ok": true, "result": { ... } }
```

**Error response (daemon → server):**
```json
{ "id": 1, "ok": false, "error": "Human-readable message" }
```

## 3. Pluggable Backend Resolution

`resolveBackendSpec()` in `src/server.mjs` selects a backend in this order:

1. **Explicit override:** `CUA_HELPER_CMD` (optional `CUA_HELPER_ARGS` as a JSON string array or whitespace-separated list; defaults to `["--daemon"]`).
2. **Windows (`win32`):** `src/WinCuaHelper.exe --daemon`.
3. **Linux (`linux`):**
   - `src/backends/linux/cua-linux-helper --daemon` (if present), otherwise
   - `python3 src/backends/linux/helper.py --daemon` (if present), otherwise
   - Throws a clear error referencing `PROTOCOL.md` (lazy: `initialize` and `tools/list` still succeed without a backend installed).
4. **Other platforms:** Throws until `CUA_HELPER_CMD` is configured.

## 4. Platform-Neutral Conventions

- **Opaque window identifiers (`windowId`):** Backends MUST return a string `windowId` for every window (for example `"1442912"` on Windows, `"x11:0x0400001"` on X11, or `"wayland:..."` on Wayland). Backends SHOULD accept `windowId` on `focus_window`, `ui_tree`, `ui_click`, and `snapshot_text`. Linux and other non-Windows backends MUST read `windowId` only and MUST NOT expect `hwnd`, even when X11 window IDs are numeric; `server.mjs` only mirrors numeric `window_id` values to `hwnd` on `win32`. When `windowId` (or `hwnd`) is provided, matching uses ID only; otherwise when both `title` and `process` are provided, **both must match (AND)**.
- **Coordinates:** Physical/logical virtual-desktop pixels with `(0, 0)` at the primary monitor top-left. Multi-monitor negative coordinates (e.g., monitor to the left of primary) MUST be supported.
- **Screenshot coordinate mapping:** `screenshot` returns `{ captureRect, imageWidth, imageHeight, scaleX, scaleY }` so `server.mjs` can map `coordinate_space: "image"` back to desktop coordinates.
- **Canonical key names:** `ctrl`, `alt`, `shift`, `super`/`meta`, `enter`, `esc`, `tab`, `backspace`, `space`, `+` (maps to add key so `ctrl++` does not collide with shifted digits on international layouts such as Turkish Q).
- **Safe capture path (`savePath`):** Custom `savePath` values MUST be confined to the private capture directory: `%TEMP%\antigravity-cua\` on Windows, and `$XDG_RUNTIME_DIR/antigravity-cua` (`0700`, owner-verified; fallback `<tempdir>/antigravity-cua-<uid>`) on Linux with `0600` file permissions. Backends MUST resolve symlinks (`realpath` / `Path.GetFullPath` + target check) before writing and reject paths outside that directory.
- **Failsafe:** Physical cursor at top-left `(0, 0)` triggers `FAILSAFE_TRIGGERED` at command start and inside long typing/drag/repeat loops. Typing aborts SHOULD report how many characters were already emitted (`typed X/Y characters before abort`). On Wayland (where global cursor polling is unavailable), backends SHOULD set `capabilities.failsafe = false` or implement a compositor-level emergency stop hotkey (e.g., long-press `Esc`).
- **Safe `release_all`:** Check OS key/button state (e.g. `GetAsyncKeyState` on Windows) before sending `UP` events so unpressed keys or right-clicks are not synthesized spuriously.
- **Locale-aware matching:** Window title and accessibility query filters SHOULD match Turkish `I/ı/i/İ` correctly (`tr-TR` fallback alongside ordinal ignore-case). Required test vectors for all backends: `IŞIK` ↔ `Işık`, `indir` ↔ `İndir`, and `KÜÇÜLT` ↔ `Küçült`.

## 5. Command Reference (19 Daemon Commands)

*(Note: `cua_wait` and `cua_batch` orchestration live in `src/server.mjs`.)*

| Command | Purpose / Key Fields |
| :--- | :--- |
| `backend_info` | Returns `{ protocolVersion: 1, platform, displayServer, accessibilityEngine, capabilities }` |
| `screen_info` | Returns `protocolVersion`, `platform`, `displayServer`, `accessibilityEngine`, `primary`, `virtualScreen`, `monitors[]`, `cursor` |
| `list_windows` | Returns array of `{ windowId, title, process, pid, x, y, width, height, minimized, focused }` (plus optional `hwnd` on Windows) |
| `focus_window` | Restores and focuses matching window (`windowId` / `hwnd` / `title` / `process`). MUST throw if focus fails. |
| `screenshot` | Captures primary/monitor/region/window as JPEG or PNG; returns base64 + `captureRect`, `imageWidth`, `imageHeight`, `scaleX`, `scaleY`, `mimeType`, `bytes`, `cursor`, `savedPath`, plus optional `timings` (`{ captureMs, resizeMs, encodeMs, totalMs }`). Note: `imageHash` (SHA-256 of encoded bytes) and `if_changed_from` / `unchanged: true` are handled statelessly in `server.mjs` — backends do not need changes. |
| `mouse_move` | Moves cursor to `{ x, y }` |
| `mouse_click` | Clicks `{ button, clicks, x?, y?, modifiers? }` |
| `mouse_down` | Presses and holds `{ button, x?, y? }` |
| `mouse_up` | Releases `{ button, x?, y? }` |
| `mouse_drag` | Drags `{ fromX, fromY, toX, toY, button, steps, durationMs, modifiers? }` with loop failsafe |
| `mouse_scroll` | Scrolls `{ delta, horizontal, x?, y? }` |
| `type_text` | Types `{ text, intervalMs, pressEnter, mode }` (`auto`/`keys`/`unicode`/`paste`) with loop failsafe |
| `press_key` | Presses key or combo `{ keys, repeat, holdMs }` with loop failsafe |
| `ui_tree` | Walks native accessibility tree (`windowId` / `title` / `process` / `query` / `controlType` / `maxDepth` / `maxNodes` / `onlyInteractive` / `includeValue` / `maxValueLength` / `timeoutMs`). Optional diagnostic `nodesVisited` and `valueTruncated`. `maxDepth` supports `1..20` (defaults: `4` for `ui_tree`/`snapshot_text`, `6` for `ui_click`). On Windows, `depth`/`maxDepth` reflect effective depth (unnamed, `AutomationId`-less single-child `Pane`/`Group` wrappers are collapsed). On Linux, when `onlyInteractive` is true and the root window reports `SHOWING`, non-`SHOWING` subtrees are pruned early (except offscreen `menu bar` containers, which are traversed without emitting so open popup menus remain reachable); Linux does not collapse wrappers (Qt6 populates dotted `accessible_id` on containers) and instead relies on `maxDepth` up to `20`. `includeValue` is opt-in (default `false`), caps each element at `maxValueLength` (default `200`, max `2000`) and total response values at `8000` chars, and skips password fields (`IsPassword` / `password text`). On Windows, when `ValuePattern` is absent on `Document`/`Edit` controls, a bounded `TextPattern` fallback reads `GetVisibleRanges()` with `GetText(limit + 1)` (never `DocumentRange` or `-1`), capped at 3 reads per walk and sharing the `8000`-char total budget (`IsPassword` checked first and fail-closed). |
| `ui_click` | Focuses target window (if coordinate click or minimized), finds element, optionally runs native invoke when `useInvoke && button === "left" && clicks === 1`, else clicks center |
| `snapshot_text` | 1-shot compact window list + accessibility tree for target/focused window (`targetWindowId`, `windows[]`, `elements[]`, `elapsedMs`, optional `nodesVisited`, optional `includeValue` / `maxValueLength` / `valueTruncated`) |
| `open_url` | Opens `http://` or `https://` URL in default browser |
| `launch_app` | Focuses running app or launches executable (`app`, `args?`, `focusIfRunning`) |
| `release_all` | Releases only currently held modifier keys and mouse buttons; returns `{ released: true, releasedKeys[], releasedButtons[] }` |

## 6. Linux Backend Implementation Notes

The universal Linux backend lives in `src/backends/linux/`:

- **`helper.py`:** Protocol v1 daemon entrypoint (`--daemon` / `--once`), auto-selecting display, input, and accessibility adapters.
- **`common.py`:** `tr-TR` case-insensitive matching, `realpath`-safe `savePath` confinement, Pillow screenshot processing, key combo parser (`ctrl++`), clipboard manager (Klipper / `wl-clipboard` / `xclip` / `xsel`).
- **`keymap.py`:** `ctypes` `libxkbcommon.so.0` reverse layout mapper with active layout detection (KDE, Hyprland, GNOME, X11, `localectl`) and pure-Python `tr`/`us` fallback.
- **`input_uinput.py`:** Zero-popup kernel `/dev/uinput` backend with 3 persistent devices (`cua-abs-pointer`, `cua-rel-mouse`, `cua-keyboard`).
- **`input_portal.py`:** Automatic Wayland fallback via `xdg-desktop-portal` (`RemoteDesktop`) with cached `restore_token` (`0600`).
- **`display_kde.py`:** KDE Plasma 6 Wayland (`kscreen-doctor -j`, ephemeral KWin D-Bus scripts with guaranteed `unloadScript` cleanup, `spectacle -b -n -f` with Portal fallback).
- **`display_x11.py`:** Pure `ctypes` `libX11.so.6` + `libXtst.so.6` + `xrandr` backend (zero external tools like `xdotool`).
- **`display_wayland.py`:** Hyprland (`hyprctl` + `grim`), Sway (`swaymsg` + `grim`), and GNOME/generic Wayland (`Mutter.DisplayConfig` + Portal Screenshot + AT-SPI2 window listing).
- **`a11y_atspi.py`:** AT-SPI2 tree walker & native `Action` invoke with Wayland origin offset correction.
- **Cross-platform testing:** Run `node --test tests/server.test.mjs` and `python3 tests/linux_backend.test.py -v`.
