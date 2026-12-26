"""Shared utilities for the fast-computer-use-mcp universal Linux backend."""

from __future__ import annotations

import base64
import io
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unicodedata
from typing import Any, Dict, List, Optional, Tuple


PROTOCOL_VERSION = 1

_TURKISH_FOLD_MAP = str.maketrans({
    "I": "ı",
    "İ": "i",
})


def log_err(msg: str) -> None:
    """Write diagnostic message to stderr only (never stdout)."""
    sys.stderr.write(f"[cua-linux] {msg}\n")
    sys.stderr.flush()


def _turkish_lower(text: str) -> str:
    nfc = unicodedata.normalize("NFC", text)
    mapped = nfc.translate(_TURKISH_FOLD_MAP).lower()
    # Collapse combining dot above if present (e.g. decomposed İ).
    return mapped.replace("i\u0307", "i")


def contains_ignore_case(haystack: Optional[str], needle: Optional[str]) -> bool:
    """Match substring using both standard casefold and Turkish I/ı/i/İ folding."""
    if not needle:
        return True
    if not haystack:
        return False
    h_nfc = unicodedata.normalize("NFC", haystack)
    n_nfc = unicodedata.normalize("NFC", needle)
    if n_nfc.casefold() in h_nfc.casefold():
        return True
    return _turkish_lower(n_nfc) in _turkish_lower(h_nfc)


def get_safe_capture_dir() -> str:
    """Return a private (0700, owner-verified) capture directory for the current user."""
    uid = os.getuid()
    xdg_runtime = os.environ.get("XDG_RUNTIME_DIR", "").strip()
    if xdg_runtime and os.path.isabs(xdg_runtime) and os.path.isdir(xdg_runtime) and not os.path.islink(xdg_runtime):
        try:
            st_rt = os.lstat(xdg_runtime)
            if st_rt.st_uid == uid:
                safe_dir = os.path.join(os.path.realpath(xdg_runtime), "antigravity-cua")
            else:
                safe_dir = os.path.join(os.path.realpath(tempfile.gettempdir()), f"antigravity-cua-{uid}")
        except OSError:
            safe_dir = os.path.join(os.path.realpath(tempfile.gettempdir()), f"antigravity-cua-{uid}")
    else:
        safe_dir = os.path.join(os.path.realpath(tempfile.gettempdir()), f"antigravity-cua-{uid}")

    if os.path.islink(safe_dir):
        raise PermissionError(f"Unsafe symlink capture directory: {safe_dir}")
    if not os.path.exists(safe_dir):
        os.makedirs(safe_dir, mode=0o700, exist_ok=True)
    st = os.lstat(safe_dir)
    if not os.path.isdir(safe_dir) or os.path.islink(safe_dir):
        raise PermissionError(f"Capture path is not a real directory: {safe_dir}")
    if st.st_uid != uid:
        raise PermissionError(f"Capture directory is not owned by current user (uid={uid}): {safe_dir}")
    if (st.st_mode & 0o077) != 0:
        os.chmod(safe_dir, 0o700)
    return os.path.realpath(safe_dir)


def write_private_file(path: str, data: bytes) -> None:
    """Write bytes to path with 0600 permissions, refusing symlinks."""
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(path, flags, 0o600)
    # os.fdopen takes ownership of fd immediately and closes it on both success and error.
    with os.fdopen(fd, "wb") as f:
        f.write(data)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def create_exclusive_private_file(path: str, data: bytes) -> None:
    """Atomically create a brand-new file with 0600 permissions (O_EXCL | O_NOFOLLOW)."""
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(path, flags, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(data)


def has_pillow() -> bool:
    try:
        from PIL import Image  # noqa: F401
        return True
    except Exception:
        return False


def predict_portal_request_path(unique_name: str, handle_token: str) -> str:
    """Compute xdg-desktop-portal Request object path before calling the portal method."""
    sender = (unique_name or "").lstrip(":").replace(".", "_")
    return f"/org/freedesktop/portal/desktop/request/{sender}/{handle_token}"


def _resolve_with_nonexistent_tail(target: str) -> str:
    """Resolve symlinks walking up to deepest existing ancestor."""
    expanded = os.path.abspath(os.path.expanduser(target))
    tail: List[str] = []
    cur = expanded
    while not os.path.exists(cur) and not os.path.islink(cur):
        parent, name = os.path.split(cur)
        if parent == cur:
            break
        if name:
            tail.append(name)
        cur = parent
    real_base = os.path.realpath(cur)
    if tail:
        return os.path.normpath(os.path.join(real_base, *reversed(tail)))
    return os.path.normpath(real_base)


def resolve_safe_save_path(save_path: Optional[str], use_png: bool) -> str:
    """Confine screenshot output paths strictly inside <tempdir>/antigravity-cua/."""
    safe_dir = get_safe_capture_dir()
    if not save_path or not str(save_path).strip():
        return os.path.join(safe_dir, "latest.png" if use_png else "latest.jpg")

    raw = str(save_path).strip()
    if os.path.isabs(raw):
        candidate = raw
    else:
        candidate = os.path.join(safe_dir, raw)

    # Reject explicit traversal outside safe_dir after resolving symlinks on existing ancestors.
    resolved = _resolve_with_nonexistent_tail(candidate)
    try:
        common = os.path.commonpath([safe_dir, resolved])
    except ValueError:
        raise ValueError(f"save_path must be inside: {safe_dir}")
    if common != safe_dir or resolved == safe_dir:
        raise ValueError(f"save_path must be inside: {safe_dir}")

    # Double-check realpath of the existing parent to guard against symlinked subdirectories.
    parent = os.path.dirname(resolved)
    if os.path.exists(parent) or os.path.islink(parent):
        real_parent = os.path.realpath(parent)
        if os.path.commonpath([safe_dir, real_parent]) != safe_dir:
            raise ValueError(f"save_path must be inside: {safe_dir}")
    os.makedirs(parent, exist_ok=True)
    return resolved


def clamp(val: int, lo: int, hi: int) -> int:
    return max(lo, min(hi, val))


def get_paste_restore_delay_s() -> float:
    """Delay before restoring prior clipboard text after Ctrl+V (default 350ms)."""
    raw = os.environ.get("CUA_PASTE_RESTORE_MS", "").strip()
    try:
        ms = int(raw) if raw else 350
    except ValueError:
        ms = 350
    return clamp(ms, 50, 2000) / 1000.0


def get_process_name(pid: int) -> str:
    """Read short executable name from /proc/<pid>/comm."""
    if not pid or pid <= 0:
        return ""
    try:
        with open(f"/proc/{pid}/comm", "r", encoding="utf-8", errors="replace") as f:
            return f.read().strip()
    except OSError:
        return ""


def parse_key_spec(keys: Any) -> List[str]:
    """Parse key string ('ctrl+shift+p', 'ctrl++', 'enter') or list into canonical key tokens."""
    if isinstance(keys, list):
        raw_tokens = [str(k) for k in keys]
    elif isinstance(keys, str):
        s = keys.strip()
        if not s:
            return []
        if s == "+":
            return ["+"]
        # Handle trailing '+' combos like 'ctrl++' or 'ctrl+shift++'.
        if s.endswith("++"):
            prefix = s[:-2]
            parts = [p for p in prefix.split("+") if p]
            parts.append("+")
            raw_tokens = parts
        else:
            raw_tokens = [p for p in s.split("+") if p]
    else:
        return []

    out: List[str] = []
    for tok in raw_tokens:
        t = tok.strip()
        if not t:
            continue
        out.append(t.lower() if len(t) > 1 or t.isalpha() else t)
    return out


def compute_virtual_screen(monitors: List[Dict[str, Any]]) -> Dict[str, int]:
    if not monitors:
        return {"x": 0, "y": 0, "width": 1920, "height": 1080}
    min_x = min(int(m["x"]) for m in monitors)
    min_y = min(int(m["y"]) for m in monitors)
    max_x = max(int(m["x"]) + int(m["width"]) for m in monitors)
    max_y = max(int(m["y"]) + int(m["height"]) for m in monitors)
    return {
        "x": min_x,
        "y": min_y,
        "width": max(1, max_x - min_x),
        "height": max(1, max_y - min_y),
    }


def scale_to_uinput_abs(x: int, y: int, virtual_screen: Dict[str, int]) -> Tuple[int, int]:
    """Map virtual desktop (x, y) including negative origins to uinput ABS range [0, 32767]."""
    vx = int(virtual_screen.get("x", 0))
    vy = int(virtual_screen.get("y", 0))
    vw = max(1, int(virtual_screen.get("width", 1920)))
    vh = max(1, int(virtual_screen.get("height", 1080)))
    denom_x = max(1, vw - 1)
    denom_y = max(1, vh - 1)
    ax = clamp(round((x - vx) * 32767 / denom_x), 0, 32767)
    ay = clamp(round((y - vy) * 32767 / denom_y), 0, 32767)
    return ax, ay


def _draw_grid(img: Any, capture_rect: Dict[str, int]) -> None:
    from PIL import ImageDraw

    draw = ImageDraw.Draw(img, "RGBA")
    w = capture_rect["width"]
    h = capture_rect["height"]
    rx = capture_rect["x"]
    ry = capture_rect["y"]
    step = 200 if w >= 1400 else 100

    for dx in range(step, w, step):
        draw.line([(dx, 0), (dx, h)], fill=(0, 220, 255, 95), width=1)
        label = str(rx + dx)
        draw.rectangle([dx + 2, 2, dx + 48, 18], fill=(0, 0, 0, 170))
        draw.text((dx + 4, 4), label, fill=(0, 240, 255, 255))

    for dy in range(step, h, step):
        draw.line([(0, dy), (w, dy)], fill=(0, 220, 255, 95), width=1)
        label = str(ry + dy)
        draw.rectangle([2, dy + 2, 48, dy + 18], fill=(0, 0, 0, 170))
        draw.text((4, dy + 4), label, fill=(0, 240, 255, 255))


def _draw_cursor(img: Any, rel_x: int, rel_y: int) -> None:
    from PIL import ImageDraw

    draw = ImageDraw.Draw(img, "RGBA")
    # White outer crosshair
    draw.ellipse([rel_x - 9, rel_y - 9, rel_x + 9, rel_y + 9], outline=(255, 255, 255, 230), width=3)
    draw.line([(rel_x - 14, rel_y), (rel_x + 14, rel_y)], fill=(255, 255, 255, 230), width=3)
    draw.line([(rel_x, rel_y - 14), (rel_x, rel_y + 14)], fill=(255, 255, 255, 230), width=3)
    # Red inner crosshair
    draw.ellipse([rel_x - 9, rel_y - 9, rel_x + 9, rel_y + 9], outline=(255, 45, 45, 245), width=2)
    draw.line([(rel_x - 14, rel_y), (rel_x + 14, rel_y)], fill=(255, 45, 45, 245), width=1)
    draw.line([(rel_x, rel_y - 14), (rel_x, rel_y + 14)], fill=(255, 45, 45, 245), width=1)


def process_screenshot_image(
    virtual_img: Any,
    virtual_screen: Dict[str, int],
    capture_rect: Dict[str, int],
    cursor: Dict[str, int],
    *,
    max_width: int = 1024,
    fmt: str = "jpeg",
    quality: int = 78,
    draw_cursor: bool = True,
    draw_grid: bool = False,
    save_path: Optional[str] = None,
    capture_ms: float = 0.0,
    total_start: Optional[float] = None,
) -> Dict[str, Any]:
    """Crop, annotate, resize, encode, save, and format a Protocol v1 screenshot response."""
    from PIL import Image

    t_total0 = total_start if total_start is not None else time.monotonic()
    resize_s = 0.0

    use_png = str(fmt or "jpeg").strip().lower() == "png"
    q = clamp(int(quality), 10, 100)
    resolved_path = resolve_safe_save_path(save_path, use_png)

    cw = int(capture_rect["width"])
    ch = int(capture_rect["height"])
    if cw <= 0 or ch <= 0:
        raise ValueError("Invalid capture rectangle dimensions.")

    vx = int(virtual_screen.get("x", 0))
    vy = int(virtual_screen.get("y", 0))
    vw = max(1, int(virtual_screen.get("width", virtual_img.size[0])))
    vh = max(1, int(virtual_screen.get("height", virtual_img.size[1])))
    cx = int(capture_rect["x"])
    cy = int(capture_rect["y"])

    # Clamp requested capture rect inside virtual screen bounds to avoid MemoryError on huge regions.
    clamped_l = max(vx, cx)
    clamped_t = max(vy, cy)
    clamped_r = min(vx + vw, cx + cw)
    clamped_b = min(vy + vh, cy + ch)
    if clamped_r <= clamped_l or clamped_b <= clamped_t:
        raise ValueError("Capture region lies outside virtual screen bounds.")
    cx, cy = clamped_l, clamped_t
    cw, ch = clamped_r - clamped_l, clamped_b - clamped_t
    capture_rect = {"x": cx, "y": cy, "width": cw, "height": ch}

    resample_lanczos = getattr(getattr(Image, "Resampling", Image), "LANCZOS")

    img = virtual_img.convert("RGB")
    img_w, img_h = img.size

    # Crop relative to virtual screen origin (handles negative multi-monitor coordinates).
    left = cx - vx
    top = cy - vy
    right = left + cw
    bottom = top + ch

    if left != 0 or top != 0 or right != img_w or bottom != img_h:
        t_rs0 = time.monotonic()
        # Handle scale mismatches (e.g. fractional HiDPI screenshot buffer).
        sx_buf = img_w / vw
        sy_buf = img_h / vh
        box_l = max(0, min(img_w - 1, round(left * sx_buf)))
        box_t = max(0, min(img_h - 1, round(top * sy_buf)))
        box_r = max(box_l + 1, min(img_w, round(right * sx_buf)))
        box_b = max(box_t + 1, min(img_h, round(bottom * sy_buf)))
        cropped = img.crop((box_l, box_t, box_r, box_b))
        if cropped.size != (cw, ch):
            cropped = cropped.resize((cw, ch), resample_lanczos)
        img = cropped
        resize_s += time.monotonic() - t_rs0

    if draw_grid:
        _draw_grid(img, capture_rect)

    cur_x = int(cursor.get("x", 0))
    cur_y = int(cursor.get("y", 0))
    if draw_cursor and (cx <= cur_x < cx + cw) and (cy <= cur_y < cy + ch):
        _draw_cursor(img, cur_x - cx, cur_y - cy)

    target_w, target_h = cw, ch
    if max_width > 0 and cw > max_width:
        t_rs1 = time.monotonic()
        target_w = int(max_width)
        target_h = max(1, round(ch * max_width / cw))
        img = img.resize((target_w, target_h), resample_lanczos)
        resize_s += time.monotonic() - t_rs1

    t_enc0 = time.monotonic()
    buf = io.BytesIO()
    if use_png:
        img.save(buf, format="PNG")
        mime_type = "image/png"
    else:
        img.save(buf, format="JPEG", quality=q)
        mime_type = "image/jpeg"
    encode_ms = round((time.monotonic() - t_enc0) * 1000.0, 1)

    img_bytes = buf.getvalue()
    write_private_file(resolved_path, img_bytes)
    b64 = base64.b64encode(img_bytes).decode("ascii")
    total_ms = round((time.monotonic() - t_total0) * 1000.0, 1)

    return {
        "captureRect": {"x": cx, "y": cy, "width": cw, "height": ch},
        "imageWidth": target_w,
        "imageHeight": target_h,
        "scaleX": cw / target_w,
        "scaleY": ch / target_h,
        "cursor": {"x": cur_x, "y": cur_y},
        "savedPath": resolved_path,
        "mimeType": mime_type,
        "bytes": len(img_bytes),
        "base64": b64,
        "timings": {
            "captureMs": round(float(capture_ms), 1),
            "resizeMs": round(resize_s * 1000.0, 1),
            "encodeMs": encode_ms,
            "totalMs": total_ms,
        },
    }


def run_cmd(args: List[str], timeout: float = 5.0, input_bytes: Optional[bytes] = None) -> subprocess.CompletedProcess:
    return subprocess.run(
        args,
        input=input_bytes,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=timeout,
        check=False,
    )


class ClipboardManager:
    """Zero-dependency clipboard helper supporting Klipper (KDE), wl-clipboard, xclip, and xsel."""

    def __init__(self) -> None:
        self._backend = self._detect()

    def _detect(self) -> Optional[str]:
        # Check KDE Klipper via qdbus6 or Gio
        if shutil.which("qdbus6"):
            try:
                res = run_cmd(["qdbus6", "org.kde.klipper", "/klipper", "org.freedesktop.DBus.Peer.Ping"], timeout=1.0)
                if res.returncode == 0:
                    return "klipper"
            except Exception:
                pass
        if os.environ.get("WAYLAND_DISPLAY") and shutil.which("wl-copy") and shutil.which("wl-paste"):
            return "wl-clipboard"
        if os.environ.get("DISPLAY") and shutil.which("xclip"):
            return "xclip"
        if os.environ.get("DISPLAY") and shutil.which("xsel"):
            return "xsel"
        if shutil.which("wl-copy") and shutil.which("wl-paste"):
            return "wl-clipboard"
        return None

    @property
    def available(self) -> bool:
        return self._backend is not None

    @property
    def backend_name(self) -> str:
        return self._backend or "none"

    def get_text(self) -> Optional[str]:
        if self._backend == "klipper":
            res = run_cmd(["qdbus6", "org.kde.klipper", "/klipper", "getClipboardContents"], timeout=1.5)
            if res.returncode == 0:
                text = res.stdout.decode("utf-8", errors="replace")
                return text[:-1] if text.endswith("\n") else text
            return None
        if self._backend == "wl-clipboard":
            res = run_cmd(["wl-paste", "--no-newline"], timeout=1.5)
            return res.stdout.decode("utf-8", errors="replace") if res.returncode == 0 else None
        if self._backend == "xclip":
            res = run_cmd(["xclip", "-selection", "clipboard", "-o"], timeout=1.5)
            return res.stdout.decode("utf-8", errors="replace") if res.returncode == 0 else None
        if self._backend == "xsel":
            res = run_cmd(["xsel", "--clipboard", "--output"], timeout=1.5)
            return res.stdout.decode("utf-8", errors="replace") if res.returncode == 0 else None
        return None

    def set_text(self, text: str) -> bool:
        if self._backend == "klipper":
            res = run_cmd(["qdbus6", "org.kde.klipper", "/klipper", "setClipboardContents", text], timeout=1.5)
            return res.returncode == 0
        if self._backend in ("wl-clipboard", "xclip", "xsel"):
            if self._backend == "wl-clipboard":
                cmd = ["wl-copy"]
            elif self._backend == "xclip":
                cmd = ["xclip", "-selection", "clipboard", "-i"]
            else:
                cmd = ["xsel", "--clipboard", "--input"]
            try:
                # Close stdout/stderr so backgrounded clipboard forks never block pipe reads.
                proc = subprocess.Popen(
                    cmd,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    start_new_session=True,
                )
                assert proc.stdin is not None
                proc.stdin.write(text.encode("utf-8"))
                proc.stdin.close()
                try:
                    rc = proc.wait(timeout=0.5)
                    return rc == 0
                except subprocess.TimeoutExpired:
                    # Clipboard daemons often stay alive serving requests until overwritten.
                    return True
            except Exception:
                return False
        return False


def match_window(windows: List[Dict[str, Any]], req: Dict[str, Any], title_override: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """Find matching window by opaque windowId, or by title AND process substrings."""
    target_id = str(req.get("windowId") or "").strip()
    if target_id:
        for w in windows:
            if str(w.get("windowId", "")) == target_id:
                return w
        return None

    title = (title_override if title_override is not None else str(req.get("title") or "")).strip()
    proc = str(req.get("process") or "").strip()
    if not title and not proc:
        return None

    for w in windows:
        title_ok = (not title) or contains_ignore_case(str(w.get("title", "")), title)
        proc_ok = (not proc) or contains_ignore_case(str(w.get("process", "")), proc)
        if title_ok and proc_ok:
            return w

    return None


def parse_layout_from_qdbus_literal(layouts_output: str, index_output: str) -> Tuple[str, str]:
    """Parse KDE qdbus6 --literal org.kde.keyboard /Layouts getLayoutsList output."""
    pairs = re.findall(r'\(sss\)\s*"([^"]*)"\s*,\s*"([^"]*)"\s*,\s*"[^"]*"', layouts_output or "")
    if not pairs:
        return ("us", "")
    try:
        idx = int((index_output or "0").strip())
    except ValueError:
        idx = 0
    if 0 <= idx < len(pairs):
        return (pairs[idx][0] or "us", pairs[idx][1] or "")
    return (pairs[0][0] or "us", pairs[0][1] or "")
