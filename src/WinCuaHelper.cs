using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Imaging;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;
using System.Web.Script.Serialization;
using System.Windows.Automation;
using System.Windows.Forms;

namespace WinCuaHelper
{
    internal static class Native
    {
        public const int INPUT_MOUSE = 0;
        public const int INPUT_KEYBOARD = 1;

        public const uint MOUSEEVENTF_LEFTDOWN = 0x0002;
        public const uint MOUSEEVENTF_LEFTUP = 0x0004;
        public const uint MOUSEEVENTF_RIGHTDOWN = 0x0008;
        public const uint MOUSEEVENTF_RIGHTUP = 0x0010;
        public const uint MOUSEEVENTF_MIDDLEDOWN = 0x0020;
        public const uint MOUSEEVENTF_MIDDLEUP = 0x0040;
        public const uint MOUSEEVENTF_WHEEL = 0x0800;
        public const uint MOUSEEVENTF_HWHEEL = 0x01000;

        public const uint KEYEVENTF_EXTENDEDKEY = 0x0001;
        public const uint KEYEVENTF_KEYUP = 0x0002;
        public const uint KEYEVENTF_UNICODE = 0x0004;

        public const uint MAPVK_VK_TO_VSC = 0;
        public const uint CF_UNICODETEXT = 13;
        public const uint GMEM_MOVEABLE = 0x0002;

        public const int SW_RESTORE = 9;
        public const int DWMWA_CLOAKED = 14;
        public const uint CREATE_WAITABLE_TIMER_HIGH_RESOLUTION = 0x00000002;
        public const uint TIMER_ALL_ACCESS = 0x1F0003;
        public const uint PROCESS_QUERY_LIMITED_INFORMATION = 0x1000;

        public static readonly IntPtr DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = new IntPtr(-4);

        [StructLayout(LayoutKind.Sequential)]
        public struct POINT
        {
            public int X;
            public int Y;
        }

        [StructLayout(LayoutKind.Sequential)]
        public struct RECT
        {
            public int Left;
            public int Top;
            public int Right;
            public int Bottom;
        }

        [StructLayout(LayoutKind.Sequential)]
        public struct INPUT
        {
            public uint type;
            public InputUnion u;
        }

        [StructLayout(LayoutKind.Explicit)]
        public struct InputUnion
        {
            [FieldOffset(0)]
            public MOUSEINPUT mi;
            [FieldOffset(0)]
            public KEYBDINPUT ki;
            [FieldOffset(0)]
            public HARDWAREINPUT hi;
        }

        [StructLayout(LayoutKind.Sequential)]
        public struct MOUSEINPUT
        {
            public int dx;
            public int dy;
            public uint mouseData;
            public uint dwFlags;
            public uint time;
            public IntPtr dwExtraInfo;
        }

        [StructLayout(LayoutKind.Sequential)]
        public struct KEYBDINPUT
        {
            public ushort wVk;
            public ushort wScan;
            public uint dwFlags;
            public uint time;
            public IntPtr dwExtraInfo;
        }

        [StructLayout(LayoutKind.Sequential)]
        public struct HARDWAREINPUT
        {
            public uint uMsg;
            public ushort wParamL;
            public ushort wParamH;
        }

        public delegate bool EnumWindowsProc(IntPtr hWnd, IntPtr lParam);

        [DllImport("user32.dll", SetLastError = true)]
        public static extern bool SetProcessDpiAwarenessContext(IntPtr dpiContext);

        [DllImport("user32.dll", SetLastError = true)]
        public static extern bool SetProcessDPIAware();

        [DllImport("user32.dll", SetLastError = true)]
        public static extern bool GetCursorPos(out POINT lpPoint);

        [DllImport("user32.dll", SetLastError = true)]
        public static extern bool SetCursorPos(int x, int y);

        [DllImport("user32.dll", SetLastError = true)]
        public static extern uint SendInput(uint nInputs, INPUT[] pInputs, int cbSize);

        [DllImport("user32.dll")]
        public static extern short VkKeyScanW(char ch);

        [DllImport("user32.dll")]
        public static extern IntPtr GetKeyboardLayout(uint idThread);

        [DllImport("user32.dll")]
        public static extern short VkKeyScanExW(char ch, IntPtr dwhkl);

        [DllImport("user32.dll")]
        public static extern uint MapVirtualKeyExW(uint uCode, uint uMapType, IntPtr dwhkl);

        [DllImport("user32.dll")]
        public static extern short GetKeyState(int nVirtKey);

        [DllImport("user32.dll")]
        public static extern short GetAsyncKeyState(int vKey);

        [DllImport("user32.dll", SetLastError = true)]
        public static extern bool OpenClipboard(IntPtr hWndNewOwner);

        [DllImport("user32.dll", SetLastError = true)]
        public static extern bool CloseClipboard();

        [DllImport("user32.dll", SetLastError = true)]
        public static extern bool EmptyClipboard();

        [DllImport("user32.dll")]
        public static extern bool IsClipboardFormatAvailable(uint format);

        [DllImport("user32.dll")]
        public static extern IntPtr GetClipboardData(uint uFormat);

        [DllImport("user32.dll", SetLastError = true)]
        public static extern IntPtr SetClipboardData(uint uFormat, IntPtr hMem);

        [DllImport("user32.dll", CharSet = CharSet.Unicode)]
        public static extern uint RegisterClipboardFormatW(string lpszFormat);

        [DllImport("kernel32.dll", SetLastError = true)]
        public static extern IntPtr GlobalAlloc(uint uFlags, UIntPtr dwBytes);

        [DllImport("kernel32.dll", SetLastError = true)]
        public static extern IntPtr GlobalLock(IntPtr hMem);

        [DllImport("kernel32.dll", SetLastError = true)]
        public static extern bool GlobalUnlock(IntPtr hMem);

        [DllImport("kernel32.dll", SetLastError = true)]
        public static extern IntPtr GlobalFree(IntPtr hMem);

        [DllImport("user32.dll")]
        public static extern bool EnumWindows(EnumWindowsProc lpEnumFunc, IntPtr lParam);

        [DllImport("user32.dll")]
        public static extern bool IsWindowVisible(IntPtr hWnd);

        [DllImport("user32.dll")]
        public static extern bool IsIconic(IntPtr hWnd);

        [DllImport("user32.dll", CharSet = CharSet.Unicode)]
        public static extern int GetWindowText(IntPtr hWnd, StringBuilder lpString, int nMaxCount);

        [DllImport("user32.dll")]
        public static extern int GetWindowTextLength(IntPtr hWnd);

        [DllImport("user32.dll")]
        public static extern bool GetWindowRect(IntPtr hWnd, out RECT lpRect);

        [DllImport("user32.dll")]
        public static extern IntPtr GetForegroundWindow();

        [DllImport("user32.dll")]
        public static extern uint GetWindowThreadProcessId(IntPtr hWnd, out uint lpdwProcessId);

        [DllImport("kernel32.dll")]
        public static extern uint GetCurrentThreadId();

        [DllImport("user32.dll")]
        public static extern bool AttachThreadInput(uint idAttach, uint idAttachTo, bool fAttach);

        [DllImport("user32.dll")]
        public static extern bool ShowWindow(IntPtr hWnd, int nCmdShow);

        [DllImport("user32.dll")]
        public static extern bool SetForegroundWindow(IntPtr hWnd);

        [DllImport("user32.dll")]
        public static extern bool BringWindowToTop(IntPtr hWnd);

        [DllImport("dwmapi.dll")]
        public static extern int DwmGetWindowAttribute(IntPtr hwnd, int dwAttribute, out int pvAttribute, int cbAttribute);

        [DllImport("kernel32.dll", SetLastError = true, CharSet = CharSet.Unicode)]
        public static extern IntPtr CreateWaitableTimerExW(IntPtr lpTimerAttributes, string lpTimerName, uint dwFlags, uint dwDesiredAccess);

        [DllImport("kernel32.dll", SetLastError = true)]
        public static extern bool SetWaitableTimer(IntPtr hTimer, ref long pDueTime, int lPeriod, IntPtr pfnCompletionRoutine, IntPtr lpArgToCompletionRoutine, bool fResume);

        [DllImport("kernel32.dll", SetLastError = true)]
        public static extern uint WaitForSingleObject(IntPtr hHandle, uint dwMilliseconds);

        [DllImport("kernel32.dll", SetLastError = true)]
        public static extern bool CloseHandle(IntPtr hObject);

        [DllImport("kernel32.dll", SetLastError = true)]
        public static extern IntPtr OpenProcess(uint dwDesiredAccess, bool bInheritHandle, uint dwProcessId);

        [DllImport("kernel32.dll", SetLastError = true, CharSet = CharSet.Unicode)]
        public static extern bool QueryFullProcessImageNameW(IntPtr hProcess, uint dwFlags, StringBuilder lpExeName, ref uint lpdwSize);
    }

    internal static class Program
    {
        private static readonly JavaScriptSerializer Json = new JavaScriptSerializer
        {
            MaxJsonLength = 64 * 1024 * 1024
        };

        private static readonly Dictionary<string, ushort> KeyMap = BuildKeyMap();
        private static readonly HashSet<ushort> ExtendedKeys = new HashSet<ushort>
        {
            0x21, // PageUp
            0x22, // PageDown
            0x23, // End
            0x24, // Home
            0x25, // Left
            0x26, // Up
            0x27, // Right
            0x28, // Down
            0x2C, // PrintScreen
            0x2D, // Insert
            0x2E, // Delete
            0x5B, // LWin
            0x5C, // RWin
            0x5D, // Apps
            0xA3, // RControl
            0xA5  // RMenu (RAlt)
        };

        private static IntPtr _highResTimer = IntPtr.Zero;
        private static bool _highResTimerInit = false;

        private static void PreciseSleep(int ms)
        {
            if (ms <= 0)
            {
                return;
            }
            if (!_highResTimerInit)
            {
                _highResTimerInit = true;
                try
                {
                    _highResTimer = Native.CreateWaitableTimerExW(
                        IntPtr.Zero,
                        null,
                        Native.CREATE_WAITABLE_TIMER_HIGH_RESOLUTION,
                        Native.TIMER_ALL_ACCESS
                    );
                }
                catch
                {
                    _highResTimer = IntPtr.Zero;
                }
            }
            if (_highResTimer != IntPtr.Zero)
            {
                long dueTime = -((long)ms * 10000L);
                if (Native.SetWaitableTimer(_highResTimer, ref dueTime, 0, IntPtr.Zero, IntPtr.Zero, false))
                {
                    Native.WaitForSingleObject(_highResTimer, unchecked((uint)(ms + 500)));
                    return;
                }
            }
            Thread.Sleep(ms);
        }

        private static void ClosePreciseTimer()
        {
            if (_highResTimer != IntPtr.Zero)
            {
                try
                {
                    Native.CloseHandle(_highResTimer);
                }
                catch
                {
                }
                _highResTimer = IntPtr.Zero;
            }
        }

        private static string GetProcessNameFast(uint pid, Dictionary<uint, string> cache)
        {
            if (pid == 0)
            {
                return "";
            }
            string cached;
            if (cache.TryGetValue(pid, out cached))
            {
                return cached;
            }
            string name = "";
            IntPtr hProc = Native.OpenProcess(Native.PROCESS_QUERY_LIMITED_INFORMATION, false, pid);
            if (hProc != IntPtr.Zero)
            {
                try
                {
                    var sb = new StringBuilder(512);
                    uint size = (uint)sb.Capacity;
                    if (Native.QueryFullProcessImageNameW(hProc, 0, sb, ref size) && size > 0)
                    {
                        name = Path.GetFileNameWithoutExtension(sb.ToString(0, (int)size)) ?? "";
                    }
                }
                catch
                {
                }
                finally
                {
                    Native.CloseHandle(hProc);
                }
            }
            if (name.Length == 0)
            {
                try
                {
                    using (Process proc = Process.GetProcessById((int)pid))
                    {
                        name = proc.ProcessName ?? "";
                    }
                }
                catch
                {
                }
            }
            cache[pid] = name;
            return name;
        }

        private static void Main(string[] args)
        {
            Console.InputEncoding = Encoding.UTF8;
            Console.OutputEncoding = new UTF8Encoding(false);

            EnableDpiAwareness();

            try
            {
                if (args.Length >= 2 && args[0] == "--once")
                {
                    string responseLine = ProcessLine(args[1]);
                    Console.Out.WriteLine(responseLine);
                    Console.Out.Flush();
                    return;
                }

                if (args.Length >= 1 && args[0] == "--daemon")
                {
                    string line;
                    while ((line = Console.In.ReadLine()) != null)
                    {
                        if (string.IsNullOrWhiteSpace(line))
                        {
                            continue;
                        }
                        string responseLine = ProcessLine(line);
                        Console.Out.WriteLine(responseLine);
                        Console.Out.Flush();
                    }
                    return;
                }

                var usage = new Dictionary<string, object>();
                usage["ok"] = false;
                usage["error"] = "Usage: WinCuaHelper.exe --daemon | --once <json>";
                Console.Out.WriteLine(Json.Serialize(usage));
                Console.Out.Flush();
            }
            finally
            {
                ClosePreciseTimer();
            }
        }

        private static void EnableDpiAwareness()
        {
            try
            {
                Native.SetProcessDpiAwarenessContext(Native.DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);
            }
            catch
            {
                try
                {
                    Native.SetProcessDPIAware();
                }
                catch
                {
                }
            }
        }

        private static string ProcessLine(string line)
        {
            object id = null;
            try
            {
                Dictionary<string, object> req = Json.Deserialize<Dictionary<string, object>>(line);
                if (req == null)
                {
                    throw new Exception("Invalid JSON request.");
                }
                if (req.ContainsKey("id"))
                {
                    id = req["id"];
                }
                string cmd = GetString(req, "cmd", "");
                object result = Dispatch(cmd, req);

                var resp = new Dictionary<string, object>();
                resp["id"] = id;
                resp["ok"] = true;
                resp["result"] = result;
                return Json.Serialize(resp);
            }
            catch (Exception ex)
            {
                var err = new Dictionary<string, object>();
                err["id"] = id;
                err["ok"] = false;
                err["error"] = ex.Message;
                return Json.Serialize(err);
            }
        }

        private static object Dispatch(string cmd, Dictionary<string, object> req)
        {
            switch (cmd)
            {
                case "screen_info":
                    return CmdScreenInfo();
                case "list_windows":
                    return CmdListWindows();
                case "focus_window":
                    return CmdFocusWindow(req);
                case "screenshot":
                    return CmdScreenshot(req);
                case "mouse_move":
                    CheckFailsafe(req);
                    return CmdMouseMove(req);
                case "mouse_click":
                    CheckFailsafe(req);
                    return CmdMouseClick(req);
                case "mouse_down":
                    CheckFailsafe(req);
                    return CmdMouseButton(req, true);
                case "mouse_up":
                    CheckFailsafe(req);
                    return CmdMouseButton(req, false);
                case "mouse_drag":
                    CheckFailsafe(req);
                    return CmdMouseDrag(req);
                case "mouse_scroll":
                    CheckFailsafe(req);
                    return CmdMouseScroll(req);
                case "type_text":
                    CheckFailsafe(req);
                    return CmdTypeText(req);
                case "press_key":
                    CheckFailsafe(req);
                    return CmdPressKey(req);
                case "ui_tree":
                    return CmdUiTree(req);
                case "ui_click":
                    CheckFailsafe(req);
                    return CmdUiClick(req);
                case "snapshot_text":
                    return CmdSnapshotText(req);
                case "open_url":
                    CheckFailsafe(req);
                    return CmdOpenUrl(req);
                case "launch_app":
                    CheckFailsafe(req);
                    return CmdLaunchApp(req);
                case "backend_info":
                    return CmdBackendInfo();
                case "release_all":
                    return CmdReleaseAll();
                default:
                    throw new Exception("Unknown command: " + cmd);
            }
        }

        private static void CheckFailsafe(Dictionary<string, object> req)
        {
            if (GetBool(req, "ignoreFailsafe", false))
            {
                return;
            }
            Native.POINT p;
            if (Native.GetCursorPos(out p))
            {
                if (p.X <= 2 && p.Y <= 2)
                {
                    throw new Exception("FAILSAFE_TRIGGERED: Cursor is at top-left corner (0,0). Move cursor away to resume.");
                }
            }
        }

        private static Dictionary<string, object> CmdBackendInfo()
        {
            var caps = new Dictionary<string, object>();
            caps["screenshot"] = true;
            caps["uiTree"] = true;
            caps["uiInvoke"] = true;
            caps["unicodeTyping"] = true;
            caps["clipboardPaste"] = true;
            caps["mouseDrag"] = true;
            caps["openUrl"] = true;
            caps["launchApp"] = true;
            caps["failsafe"] = true;
            caps["releaseAll"] = true;

            var info = new Dictionary<string, object>();
            info["protocolVersion"] = 1;
            info["platform"] = "win32";
            info["displayServer"] = "win32";
            info["accessibilityEngine"] = "ui-automation";
            info["capabilities"] = caps;
            return info;
        }

        private static Dictionary<string, object> CmdScreenInfo()
        {
            Screen primary = Screen.PrimaryScreen;
            Rectangle virt = SystemInformation.VirtualScreen;
            Screen[] all = Screen.AllScreens;
            var monitors = new List<object>();

            for (int i = 0; i < all.Length; i++)
            {
                Screen s = all[i];
                var m = new Dictionary<string, object>();
                m["index"] = i;
                m["name"] = s.DeviceName;
                m["primary"] = s.Primary;
                m["x"] = s.Bounds.X;
                m["y"] = s.Bounds.Y;
                m["width"] = s.Bounds.Width;
                m["height"] = s.Bounds.Height;
                monitors.Add(m);
            }

            Native.POINT cur;
            Native.GetCursorPos(out cur);

            var result = new Dictionary<string, object>();
            result["protocolVersion"] = 1;
            result["platform"] = "win32";
            result["displayServer"] = "win32";
            result["accessibilityEngine"] = "ui-automation";
            result["primary"] = RectToDict(primary.Bounds);
            result["virtualScreen"] = RectToDict(virt);
            result["monitors"] = monitors;
            result["cursor"] = PointToDict(cur.X, cur.Y);
            return result;
        }

        private static List<Dictionary<string, object>> EnumerateAppWindows()
        {
            IntPtr fg = Native.GetForegroundWindow();
            var list = new List<Dictionary<string, object>>();
            var pidCache = new Dictionary<uint, string>();

            Native.EnumWindows(delegate (IntPtr hWnd, IntPtr lParam)
            {
                if (!Native.IsWindowVisible(hWnd))
                {
                    return true;
                }

                int len = Native.GetWindowTextLength(hWnd);
                if (len <= 0)
                {
                    return true;
                }

                try
                {
                    int cloaked = 0;
                    int hr = Native.DwmGetWindowAttribute(hWnd, Native.DWMWA_CLOAKED, out cloaked, Marshal.SizeOf(typeof(int)));
                    if (hr == 0 && cloaked != 0)
                    {
                        return true;
                    }
                }
                catch
                {
                }

                var sb = new StringBuilder(len + 1);
                Native.GetWindowText(hWnd, sb, sb.Capacity);
                string title = sb.ToString().Trim();
                if (title.Length == 0)
                {
                    return true;
                }

                Native.RECT r;
                if (!Native.GetWindowRect(hWnd, out r))
                {
                    return true;
                }

                int w = r.Right - r.Left;
                int h = r.Bottom - r.Top;
                if (w <= 0 || h <= 0)
                {
                    return true;
                }

                uint pid = 0;
                Native.GetWindowThreadProcessId(hWnd, out pid);
                string procName = GetProcessNameFast(pid, pidCache);

                var item = new Dictionary<string, object>();
                long hwndVal = hWnd.ToInt64();
                item["windowId"] = hwndVal.ToString();
                item["hwnd"] = hwndVal;
                item["title"] = title;
                item["process"] = procName;
                item["pid"] = (int)pid;
                item["x"] = r.Left;
                item["y"] = r.Top;
                item["width"] = w;
                item["height"] = h;
                item["minimized"] = Native.IsIconic(hWnd);
                item["focused"] = (hWnd == fg);
                list.Add(item);
                return true;
            }, IntPtr.Zero);

            return list;
        }

        private static object CmdListWindows()
        {
            return EnumerateAppWindows();
        }

        private static readonly System.Globalization.CompareInfo TrCompare =
            new System.Globalization.CultureInfo("tr-TR").CompareInfo;

        private static bool ContainsIgnoreCase(string haystack, string needle)
        {
            if (string.IsNullOrEmpty(needle)) return true;
            if (string.IsNullOrEmpty(haystack)) return false;
            return haystack.IndexOf(needle, StringComparison.OrdinalIgnoreCase) >= 0 ||
                   TrCompare.IndexOf(haystack, needle, System.Globalization.CompareOptions.IgnoreCase) >= 0;
        }

        private static long TryGetTargetHwnd(Dictionary<string, object> req)
        {
            if (HasValue(req, "windowId"))
            {
                string raw = Convert.ToString(req["windowId"]).Trim();
                long parsed;
                if (long.TryParse(raw, out parsed) && parsed != 0)
                {
                    return parsed;
                }
            }
            if (HasValue(req, "hwnd"))
            {
                return GetLong(req, "hwnd", 0);
            }
            return 0;
        }

        private static Dictionary<string, object> FindWindowMatch(Dictionary<string, object> req, string titleOverride)
        {
            List<Dictionary<string, object>> windows = EnumerateAppWindows();
            long targetHwnd = TryGetTargetHwnd(req);
            string targetTitle = (titleOverride != null ? titleOverride : GetString(req, "title", "")).Trim();
            string targetProcess = GetString(req, "process", "").Trim();

            if (targetHwnd != 0)
            {
                for (int i = 0; i < windows.Count; i++)
                {
                    if (Convert.ToInt64(windows[i]["hwnd"]) == targetHwnd)
                    {
                        return windows[i];
                    }
                }
                return null;
            }

            if (targetTitle.Length == 0 && targetProcess.Length == 0)
            {
                return null;
            }

            for (int i = 0; i < windows.Count; i++)
            {
                string t = Convert.ToString(windows[i]["title"]);
                string p = Convert.ToString(windows[i]["process"]);
                bool titleOk = (targetTitle.Length == 0) || ContainsIgnoreCase(t, targetTitle);
                bool procOk = (targetProcess.Length == 0) || ContainsIgnoreCase(p, targetProcess);
                if (titleOk && procOk)
                {
                    return windows[i];
                }
            }

            return null;
        }

        private static object CmdFocusWindow(Dictionary<string, object> req)
        {
            Dictionary<string, object> match = FindWindowMatch(req, null);
            if (match == null)
            {
                throw new Exception("No matching visible window found.");
            }

            IntPtr hwnd = new IntPtr(Convert.ToInt64(match["hwnd"]));
            if (Native.GetForegroundWindow() == hwnd && !Native.IsIconic(hwnd))
            {
                match["focused"] = true;
                match["minimized"] = false;
                return match;
            }

            if (Native.IsIconic(hwnd))
            {
                Native.ShowWindow(hwnd, Native.SW_RESTORE);
                PreciseSleep(60);
            }

            IntPtr fg = Native.GetForegroundWindow();
            uint unusedPid;
            uint fgThread = fg != IntPtr.Zero ? Native.GetWindowThreadProcessId(fg, out unusedPid) : 0;
            uint curThread = Native.GetCurrentThreadId();
            bool attached = false;
            try
            {
                if (fgThread != 0 && fgThread != curThread)
                {
                    attached = Native.AttachThreadInput(curThread, fgThread, true);
                }
                Native.BringWindowToTop(hwnd);
                Native.SetForegroundWindow(hwnd);
            }
            finally
            {
                if (attached)
                {
                    Native.AttachThreadInput(curThread, fgThread, false);
                }
            }

            PreciseSleep(40);
            bool isFocused = (Native.GetForegroundWindow() == hwnd);
            match["focused"] = isFocused;
            match["minimized"] = Native.IsIconic(hwnd);
            if (!isFocused)
            {
                throw new Exception("Failed to focus window: " + Convert.ToString(match["title"]));
            }
            return match;
        }

        private static object CmdScreenshot(Dictionary<string, object> req)
        {
            var swTotal = Stopwatch.StartNew();
            Rectangle captureRect;
            string windowTitle = GetString(req, "windowTitle", "");

            if (windowTitle.Length > 0)
            {
                Dictionary<string, object> win = FindWindowMatch(req, windowTitle);
                if (win == null)
                {
                    throw new Exception("Window not found for screenshot: " + windowTitle);
                }
                captureRect = new Rectangle(
                    Convert.ToInt32(win["x"]),
                    Convert.ToInt32(win["y"]),
                    Convert.ToInt32(win["width"]),
                    Convert.ToInt32(win["height"])
                );
            }
            else if (req.ContainsKey("region") && req["region"] is Dictionary<string, object>)
            {
                Dictionary<string, object> reg = (Dictionary<string, object>)req["region"];
                captureRect = new Rectangle(
                    GetInt(reg, "x", 0),
                    GetInt(reg, "y", 0),
                    GetInt(reg, "width", 1),
                    GetInt(reg, "height", 1)
                );
            }
            else if (HasValue(req, "monitor"))
            {
                int monIdx = GetInt(req, "monitor", 0);
                Screen[] screens = Screen.AllScreens;
                if (monIdx < 0 || monIdx >= screens.Length)
                {
                    throw new Exception("Monitor index out of range: " + monIdx);
                }
                captureRect = screens[monIdx].Bounds;
            }
            else
            {
                captureRect = Screen.PrimaryScreen.Bounds;
            }

            if (captureRect.Width <= 0 || captureRect.Height <= 0)
            {
                throw new Exception("Invalid capture rectangle dimensions.");
            }

            int maxWidth = GetInt(req, "maxWidth", 1024);
            string format = GetString(req, "format", "jpeg").Trim().ToLowerInvariant();
            bool usePng = (format == "png");
            int quality = Clamp(GetInt(req, "quality", 78), 10, 100);
            bool drawCursor = GetBool(req, "drawCursor", true);
            bool drawGrid = GetBool(req, "drawGrid", false);
            string safeDir = Path.GetFullPath(Path.Combine(Path.GetTempPath(), "antigravity-cua"));
            Directory.CreateDirectory(safeDir);
            string savePath = GetString(req, "savePath", "");
            if (savePath.Length == 0)
            {
                savePath = Path.Combine(safeDir, usePng ? "latest.png" : "latest.jpg");
            }
            else
            {
                string resolved = Path.GetFullPath(savePath);
                string prefix = safeDir.TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar) + Path.DirectorySeparatorChar;
                if (!resolved.StartsWith(prefix, StringComparison.OrdinalIgnoreCase))
                {
                    throw new Exception("save_path must be inside: " + safeDir);
                }
                string parent = Path.GetDirectoryName(resolved);
                if (!string.IsNullOrEmpty(parent))
                {
                    Directory.CreateDirectory(parent);
                }
                savePath = resolved;
            }

            Native.POINT cur;
            Native.GetCursorPos(out cur);

            Bitmap rawBmp = null;
            Bitmap outBmp = null;
            try
            {
                var swCapture = Stopwatch.StartNew();
                rawBmp = new Bitmap(captureRect.Width, captureRect.Height, PixelFormat.Format32bppArgb);
                using (Graphics g = Graphics.FromImage(rawBmp))
                {
                    g.CopyFromScreen(captureRect.X, captureRect.Y, 0, 0, new Size(captureRect.Width, captureRect.Height), CopyPixelOperation.SourceCopy);

                    if (drawGrid)
                    {
                        DrawGrid(g, captureRect);
                    }

                    if (drawCursor && captureRect.Contains(cur.X, cur.Y))
                    {
                        DrawCursorMarker(g, cur.X - captureRect.X, cur.Y - captureRect.Y);
                    }
                }
                swCapture.Stop();

                int targetW = captureRect.Width;
                int targetH = captureRect.Height;
                double resizeMs = 0.0;
                if (maxWidth > 0 && captureRect.Width > maxWidth)
                {
                    var swResize = Stopwatch.StartNew();
                    targetW = maxWidth;
                    targetH = Math.Max(1, (int)Math.Round((double)captureRect.Height * maxWidth / captureRect.Width));
                    outBmp = new Bitmap(targetW, targetH, PixelFormat.Format32bppArgb);
                    using (Graphics g = Graphics.FromImage(outBmp))
                    {
                        g.InterpolationMode = InterpolationMode.HighQualityBicubic;
                        g.CompositingQuality = CompositingQuality.HighQuality;
                        g.SmoothingMode = SmoothingMode.HighQuality;
                        g.PixelOffsetMode = PixelOffsetMode.HighQuality;
                        g.DrawImage(rawBmp, new Rectangle(0, 0, targetW, targetH));
                    }
                    swResize.Stop();
                    resizeMs = Math.Round(swResize.Elapsed.TotalMilliseconds, 1);
                }
                else
                {
                    outBmp = rawBmp;
                    rawBmp = null;
                }

                var swEncode = Stopwatch.StartNew();
                byte[] imgBytes;
                string mimeType;
                if (usePng)
                {
                    using (var ms = new MemoryStream())
                    {
                        outBmp.Save(ms, ImageFormat.Png);
                        imgBytes = ms.ToArray();
                    }
                    mimeType = "image/png";
                }
                else
                {
                    imgBytes = EncodeJpeg(outBmp, quality);
                    mimeType = "image/jpeg";
                }
                swEncode.Stop();

                File.WriteAllBytes(savePath, imgBytes);

                var result = new Dictionary<string, object>();
                result["captureRect"] = RectToDict(captureRect);
                result["imageWidth"] = targetW;
                result["imageHeight"] = targetH;
                result["scaleX"] = (double)captureRect.Width / targetW;
                result["scaleY"] = (double)captureRect.Height / targetH;
                result["cursor"] = PointToDict(cur.X, cur.Y);
                result["savedPath"] = savePath;
                result["mimeType"] = mimeType;
                result["bytes"] = imgBytes.Length;
                result["base64"] = Convert.ToBase64String(imgBytes);
                swTotal.Stop();
                var timings = new Dictionary<string, object>();
                timings["captureMs"] = Math.Round(swCapture.Elapsed.TotalMilliseconds, 1);
                timings["resizeMs"] = resizeMs;
                timings["encodeMs"] = Math.Round(swEncode.Elapsed.TotalMilliseconds, 1);
                timings["totalMs"] = Math.Round(swTotal.Elapsed.TotalMilliseconds, 1);
                result["timings"] = timings;
                return result;
            }
            finally
            {
                if (outBmp != null)
                {
                    outBmp.Dispose();
                }
                if (rawBmp != null)
                {
                    rawBmp.Dispose();
                }
            }
        }

        private static byte[] EncodeJpeg(Bitmap bmp, int quality)
        {
            ImageCodecInfo jpegCodec = null;
            ImageCodecInfo[] codecs = ImageCodecInfo.GetImageEncoders();
            for (int i = 0; i < codecs.Length; i++)
            {
                if (codecs[i].FormatID == ImageFormat.Jpeg.Guid)
                {
                    jpegCodec = codecs[i];
                    break;
                }
            }

            using (var ms = new MemoryStream())
            {
                if (jpegCodec != null)
                {
                    using (var encParams = new EncoderParameters(1))
                    {
                        encParams.Param[0] = new EncoderParameter(System.Drawing.Imaging.Encoder.Quality, (long)quality);
                        bmp.Save(ms, jpegCodec, encParams);
                    }
                }
                else
                {
                    bmp.Save(ms, ImageFormat.Jpeg);
                }
                return ms.ToArray();
            }
        }

        private static void DrawCursorMarker(Graphics g, int x, int y)
        {
            g.SmoothingMode = SmoothingMode.AntiAlias;
            using (Pen whitePen = new Pen(Color.FromArgb(230, 255, 255, 255), 3f))
            using (Pen redPen = new Pen(Color.FromArgb(245, 255, 45, 45), 1.5f))
            {
                g.DrawEllipse(whitePen, x - 9, y - 9, 18, 18);
                g.DrawLine(whitePen, x - 14, y, x + 14, y);
                g.DrawLine(whitePen, x, y - 14, x, y + 14);
                g.DrawEllipse(redPen, x - 9, y - 9, 18, 18);
                g.DrawLine(redPen, x - 14, y, x + 14, y);
                g.DrawLine(redPen, x, y - 14, x, y + 14);
            }
        }

        private static void DrawGrid(Graphics g, Rectangle rect)
        {
            int step = rect.Width >= 1400 ? 200 : 100;
            using (Pen linePen = new Pen(Color.FromArgb(90, 0, 220, 255), 1f))
            using (Font font = new Font("Consolas", 11f, FontStyle.Bold))
            using (Brush bgBrush = new SolidBrush(Color.FromArgb(170, 0, 0, 0)))
            using (Brush textBrush = new SolidBrush(Color.FromArgb(255, 0, 240, 255)))
            {
                for (int dx = step; dx < rect.Width; dx += step)
                {
                    g.DrawLine(linePen, dx, 0, dx, rect.Height);
                    string label = (rect.X + dx).ToString();
                    g.FillRectangle(bgBrush, dx + 2, 2, 46, 18);
                    g.DrawString(label, font, textBrush, dx + 3, 2);
                }
                for (int dy = step; dy < rect.Height; dy += step)
                {
                    g.DrawLine(linePen, 0, dy, rect.Width, dy);
                    string label = (rect.Y + dy).ToString();
                    g.FillRectangle(bgBrush, 2, dy + 2, 46, 18);
                    g.DrawString(label, font, textBrush, 3, dy + 2);
                }
            }
        }

        private static object CmdMouseMove(Dictionary<string, object> req)
        {
            int x = GetInt(req, "x", 0);
            int y = GetInt(req, "y", 0);
            if (!Native.SetCursorPos(x, y))
            {
                throw new Exception("SetCursorPos failed.");
            }
            return PointToDict(x, y);
        }

        private static object CmdMouseButton(Dictionary<string, object> req, bool isDown)
        {
            if (HasValue(req, "x") && HasValue(req, "y"))
            {
                Native.SetCursorPos(GetInt(req, "x", 0), GetInt(req, "y", 0));
                PreciseSleep(10);
            }
            string button = GetString(req, "button", "left");
            uint flag = GetMouseButtonFlag(button, isDown);
            SendMouseFlag(flag, 0);

            Native.POINT cur;
            Native.GetCursorPos(out cur);
            var res = new Dictionary<string, object>();
            res["button"] = button;
            res["action"] = isDown ? "down" : "up";
            res["x"] = cur.X;
            res["y"] = cur.Y;
            return res;
        }

        private static object CmdMouseClick(Dictionary<string, object> req)
        {
            if (HasValue(req, "x") && HasValue(req, "y"))
            {
                Native.SetCursorPos(GetInt(req, "x", 0), GetInt(req, "y", 0));
                PreciseSleep(15);
            }

            string button = GetString(req, "button", "left");
            int clicks = Clamp(GetInt(req, "clicks", 1), 1, 3);
            List<ushort> modVks = ParseKeyList(req, "modifiers");

            uint downFlag = GetMouseButtonFlag(button, true);
            uint upFlag = GetMouseButtonFlag(button, false);

            try
            {
                for (int i = 0; i < modVks.Count; i++)
                {
                    SendVirtualKey(modVks[i], false);
                }
                if (modVks.Count > 0)
                {
                    PreciseSleep(15);
                }

                for (int c = 0; c < clicks; c++)
                {
                    SendMouseFlag(downFlag, 0);
                    PreciseSleep(15);
                    SendMouseFlag(upFlag, 0);
                    if (c < clicks - 1)
                    {
                        PreciseSleep(60);
                    }
                }
            }
            finally
            {
                for (int i = modVks.Count - 1; i >= 0; i--)
                {
                    SendVirtualKey(modVks[i], true);
                }
            }

            Native.POINT cur;
            Native.GetCursorPos(out cur);
            var res = new Dictionary<string, object>();
            res["button"] = button;
            res["clicks"] = clicks;
            res["x"] = cur.X;
            res["y"] = cur.Y;
            return res;
        }

        private static object CmdMouseDrag(Dictionary<string, object> req)
        {
            int fromX = GetInt(req, "fromX", 0);
            int fromY = GetInt(req, "fromY", 0);
            int toX = GetInt(req, "toX", 0);
            int toY = GetInt(req, "toY", 0);
            string button = GetString(req, "button", "left");
            int steps = Clamp(GetInt(req, "steps", 15), 1, 200);
            int durationMs = Clamp(GetInt(req, "durationMs", 300), 0, 5000);
            List<ushort> modVks = ParseKeyList(req, "modifiers");

            uint downFlag = GetMouseButtonFlag(button, true);
            uint upFlag = GetMouseButtonFlag(button, false);
            int stepSleep = steps > 0 ? durationMs / steps : 0;
            bool buttonPressed = false;

            try
            {
                Native.SetCursorPos(fromX, fromY);
                PreciseSleep(15);

                for (int i = 0; i < modVks.Count; i++)
                {
                    SendVirtualKey(modVks[i], false);
                }
                if (modVks.Count > 0)
                {
                    PreciseSleep(15);
                }

                SendMouseFlag(downFlag, 0);
                buttonPressed = true;
                PreciseSleep(20);

                for (int s = 1; s <= steps; s++)
                {
                    CheckFailsafe(req);
                    double t = (double)s / steps;
                    int cx = (int)Math.Round(fromX + (toX - fromX) * t);
                    int cy = (int)Math.Round(fromY + (toY - fromY) * t);
                    Native.SetCursorPos(cx, cy);
                    if (stepSleep > 0)
                    {
                        PreciseSleep(stepSleep);
                    }
                }

                PreciseSleep(20);
            }
            finally
            {
                if (buttonPressed)
                {
                    SendMouseFlag(upFlag, 0);
                }
                for (int i = modVks.Count - 1; i >= 0; i--)
                {
                    SendVirtualKey(modVks[i], true);
                }
            }

            var res = new Dictionary<string, object>();
            res["from"] = PointToDict(fromX, fromY);
            res["to"] = PointToDict(toX, toY);
            res["button"] = button;
            res["steps"] = steps;
            return res;
        }

        private static object CmdMouseScroll(Dictionary<string, object> req)
        {
            if (HasValue(req, "x") && HasValue(req, "y"))
            {
                Native.SetCursorPos(GetInt(req, "x", 0), GetInt(req, "y", 0));
                PreciseSleep(10);
            }

            int delta = GetInt(req, "delta", 0);
            bool horizontal = GetBool(req, "horizontal", false);
            int wheelAmount = delta * 120;
            uint flag = horizontal ? Native.MOUSEEVENTF_HWHEEL : Native.MOUSEEVENTF_WHEEL;
            SendMouseFlag(flag, unchecked((uint)wheelAmount));

            Native.POINT cur;
            Native.GetCursorPos(out cur);
            var res = new Dictionary<string, object>();
            res["delta"] = delta;
            res["horizontal"] = horizontal;
            res["x"] = cur.X;
            res["y"] = cur.Y;
            return res;
        }

        private static object CmdReleaseAll()
        {
            ushort[] mods = new ushort[] { 0x10, 0xA0, 0xA1, 0x11, 0xA2, 0xA3, 0x12, 0xA4, 0xA5, 0x5B, 0x5C };
            var releasedKeys = new List<int>();
            for (int i = 0; i < mods.Length; i++)
            {
                if ((Native.GetAsyncKeyState(mods[i]) & 0x8000) != 0)
                {
                    try
                    {
                        SendVirtualKey(mods[i], true);
                        releasedKeys.Add(mods[i]);
                    }
                    catch { }
                }
            }

            var releasedButtons = new List<string>();
            if ((Native.GetAsyncKeyState(0x01) & 0x8000) != 0)
            {
                try
                {
                    SendMouseFlag(Native.MOUSEEVENTF_LEFTUP, 0);
                    releasedButtons.Add("left");
                }
                catch { }
            }
            if ((Native.GetAsyncKeyState(0x02) & 0x8000) != 0)
            {
                try
                {
                    SendMouseFlag(Native.MOUSEEVENTF_RIGHTUP, 0);
                    releasedButtons.Add("right");
                }
                catch { }
            }
            if ((Native.GetAsyncKeyState(0x04) & 0x8000) != 0)
            {
                try
                {
                    SendMouseFlag(Native.MOUSEEVENTF_MIDDLEUP, 0);
                    releasedButtons.Add("middle");
                }
                catch { }
            }

            var res = new Dictionary<string, object>();
            res["released"] = true;
            res["releasedKeys"] = releasedKeys;
            res["releasedButtons"] = releasedButtons;
            return res;
        }

        private static object CmdTypeText(Dictionary<string, object> req)
        {
            string text = GetString(req, "text", "");
            int intervalMs = Clamp(GetInt(req, "intervalMs", 5), 0, 500);
            bool pressEnter = GetBool(req, "pressEnter", false);
            string mode = GetString(req, "mode", "auto").Trim().ToLowerInvariant();
            if (mode != "auto" && mode != "keys" && mode != "unicode" && mode != "paste")
            {
                mode = "auto";
            }

            if (mode == "paste")
            {
                if (text.Length > 0)
                {
                    PasteTextViaClipboard(text);
                }
                if (pressEnter)
                {
                    PreciseSleep(30);
                    SendVirtualKey(0x0D, false);
                    PreciseSleep(5);
                    SendVirtualKey(0x0D, true);
                }
            }
            else
            {
                IntPtr hkl = GetForegroundKeyboardLayout();
                int unicodeDelay = Math.Max(intervalMs, 10);

                int typedCount = 0;
                for (int i = 0; i < text.Length; i++)
                {
                    try
                    {
                        CheckFailsafe(req);
                    }
                    catch (Exception ex)
                    {
                        throw new Exception(ex.Message + " (typed " + typedCount + "/" + text.Length + " characters before abort)");
                    }
                    char ch = text[i];
                    if (ch == '\r')
                    {
                        if (i + 1 < text.Length && text[i + 1] == '\n')
                        {
                            continue;
                        }
                        SendVirtualKey(0x0D, false);
                        PreciseSleep(2);
                        SendVirtualKey(0x0D, true);
                        if (intervalMs > 0) PreciseSleep(intervalMs);
                    }
                    else if (ch == '\n')
                    {
                        SendVirtualKey(0x0D, false);
                        PreciseSleep(2);
                        SendVirtualKey(0x0D, true);
                        if (intervalMs > 0) PreciseSleep(intervalMs);
                    }
                    else if (ch == '\t')
                    {
                        SendVirtualKey(0x09, false);
                        PreciseSleep(2);
                        SendVirtualKey(0x09, true);
                        if (intervalMs > 0) PreciseSleep(intervalMs);
                    }
                    else if (char.IsHighSurrogate(ch) && i + 1 < text.Length && char.IsLowSurrogate(text[i + 1]))
                    {
                        SendUnicodeSurrogatePair(ch, text[i + 1]);
                        i++;
                        PreciseSleep(unicodeDelay);
                    }
                    else if (mode != "unicode" && TrySendCharViaKeyboardLayout(ch, hkl))
                    {
                        if (intervalMs > 0) PreciseSleep(intervalMs);
                    }
                    else
                    {
                        SendUnicodeChar(ch);
                        PreciseSleep(unicodeDelay);
                    }
                    typedCount++;
                }

                if (pressEnter)
                {
                    PreciseSleep(15);
                    SendVirtualKey(0x0D, false);
                    PreciseSleep(2);
                    SendVirtualKey(0x0D, true);
                }
            }

            var res = new Dictionary<string, object>();
            res["typedLength"] = text.Length;
            res["pressEnter"] = pressEnter;
            res["mode"] = mode;
            return res;
        }

        private static object CmdPressKey(Dictionary<string, object> req)
        {
            List<ushort> vks = ParseKeyList(req, "keys");
            if (vks.Count == 0)
            {
                throw new Exception("No valid keys provided.");
            }
            int repeat = Clamp(GetInt(req, "repeat", 1), 1, 50);
            int holdMs = Clamp(GetInt(req, "holdMs", 15), 10, 5000);

            for (int r = 0; r < repeat; r++)
            {
                CheckFailsafe(req);
                try
                {
                    for (int i = 0; i < vks.Count; i++)
                    {
                        SendVirtualKey(vks[i], false);
                        if (vks.Count > 1 && i < vks.Count - 1)
                        {
                            PreciseSleep(10);
                        }
                    }
                    PreciseSleep(holdMs);
                }
                finally
                {
                    for (int i = vks.Count - 1; i >= 0; i--)
                    {
                        SendVirtualKey(vks[i], true);
                        if (vks.Count > 1 && i > 0)
                        {
                            PreciseSleep(10);
                        }
                    }
                }
                if (r < repeat - 1)
                {
                    PreciseSleep(35);
                }
            }

            var res = new Dictionary<string, object>();
            res["keyCount"] = vks.Count;
            res["repeat"] = repeat;
            res["holdMs"] = holdMs;
            return res;
        }

        private class UiQueueItem
        {
            public AutomationElement Element;
            public int Depth;
            public int CollapseCount;
            public UiQueueItem(AutomationElement element, int depth, int collapseCount = 0)
            {
                Element = element;
                Depth = depth;
                CollapseCount = collapseCount;
            }
        }

        private const int MaxTotalValueChars = 8000;
        private const int MaxUiTreeDepth = 20;
        private const int MaxTextPatternReadsPerWalk = 3;
        private const int MaxVisibleRangesPerRead = 100;

        private static int TrimHighSurrogateBoundary(string text, int maxLen)
        {
            int cut = Math.Min(maxLen, text.Length);
            if (cut > 0 && char.IsHighSurrogate(text[cut - 1]))
            {
                cut--;
            }
            return cut;
        }

        private static bool TryReadTextPatternValue(
            TextPattern tp,
            int limit,
            Stopwatch sw,
            int timeoutMs,
            out string value,
            out bool wasTruncated)
        {
            value = null;
            wasTruncated = false;
            if (tp == null || limit <= 0 || sw.ElapsedMilliseconds >= timeoutMs)
            {
                return false;
            }

            System.Windows.Automation.Text.TextPatternRange[] ranges;
            try
            {
                ranges = tp.GetVisibleRanges();
            }
            catch
            {
                return false;
            }

            if (ranges == null || ranges.Length == 0)
            {
                return false;
            }

            var sb = new StringBuilder();
            int remaining = limit;
            int maxRanges = Math.Min(ranges.Length, MaxVisibleRangesPerRead);
            bool anyRangeRead = false;
            for (int i = 0; i < maxRanges; i++)
            {
                if (ranges[i] == null)
                {
                    continue;
                }
                if (sw.ElapsedMilliseconds >= timeoutMs)
                {
                    if (sb.Length > 0)
                    {
                        wasTruncated = true;
                        break;
                    }
                    return false;
                }

                string chunk;
                try
                {
                    int requestLen = remaining > 0 ? remaining + 1 : 1;
                    chunk = ranges[i].GetText(requestLen);
                    anyRangeRead = true;
                }
                catch
                {
                    continue;
                }

                if (string.IsNullOrEmpty(chunk))
                {
                    continue;
                }

                if (remaining <= 0)
                {
                    wasTruncated = true;
                    break;
                }

                if (chunk.Length > remaining)
                {
                    int cut = TrimHighSurrogateBoundary(chunk, remaining);
                    if (cut > 0)
                    {
                        sb.Append(chunk, 0, cut);
                    }
                    remaining = 0;
                    wasTruncated = true;
                    break;
                }

                sb.Append(chunk);
                remaining -= chunk.Length;
            }

            if (!anyRangeRead)
            {
                return false;
            }
            if (!wasTruncated && ranges.Length > maxRanges)
            {
                wasTruncated = true;
            }

            value = sb.ToString();
            return true;
        }

        private static IntPtr ResolveTargetWindowHwnd(Dictionary<string, object> req, out string windowTitle)
        {
            windowTitle = "";
            bool hasTarget = HasValue(req, "windowId") || HasValue(req, "hwnd") || GetString(req, "title", "").Trim().Length > 0 || GetString(req, "process", "").Trim().Length > 0;
            if (hasTarget)
            {
                Dictionary<string, object> match = FindWindowMatch(req, null);
                if (match == null)
                {
                    throw new Exception("No matching visible window found for UI Automation.");
                }
                windowTitle = Convert.ToString(match["title"]);
                return new IntPtr(Convert.ToInt64(match["hwnd"]));
            }

            IntPtr fg = Native.GetForegroundWindow();
            if (fg == IntPtr.Zero)
            {
                throw new Exception("No foreground window available.");
            }
            int len = Native.GetWindowTextLength(fg);
            if (len > 0)
            {
                var sb = new StringBuilder(len + 1);
                Native.GetWindowText(fg, sb, sb.Capacity);
                windowTitle = sb.ToString().Trim();
            }
            return fg;
        }

        private static List<Dictionary<string, object>> WalkUiTree(
            AutomationElement root,
            int maxDepth,
            int maxNodes,
            int timeoutMs,
            string query,
            string controlTypeFilter,
            bool onlyInteractive,
            bool includeValue,
            int maxValueLength,
            out bool truncated,
            out bool anyValueTruncated,
            out List<AutomationElement> matchedElements,
            out int nodesVisited)
        {
            var results = new List<Dictionary<string, object>>();
            matchedElements = new List<AutomationElement>();
            truncated = false;
            anyValueTruncated = false;
            nodesVisited = 0;

            maxValueLength = Clamp(maxValueLength, 1, 2000);
            int remainingValueBudget = MaxTotalValueChars;
            int textPatternReads = 0;

            string qTrim = (query ?? "").Trim();
            string typeLower = (controlTypeFilter ?? "").Trim().ToLowerInvariant();
            var sw = Stopwatch.StartNew();
            var walker = TreeWalker.ControlViewWalker;
            var cacheReq = new CacheRequest();
            cacheReq.Add(AutomationElement.NameProperty);
            cacheReq.Add(AutomationElement.AutomationIdProperty);
            cacheReq.Add(AutomationElement.ControlTypeProperty);
            cacheReq.Add(AutomationElement.IsEnabledProperty);
            cacheReq.Add(AutomationElement.HasKeyboardFocusProperty);
            cacheReq.Add(AutomationElement.IsOffscreenProperty);
            cacheReq.Add(AutomationElement.BoundingRectangleProperty);
            if (includeValue)
            {
                cacheReq.Add(AutomationElement.IsPasswordProperty);
                cacheReq.Add(ValuePattern.Pattern);
                cacheReq.Add(ValuePattern.ValueProperty);
                cacheReq.Add(TextPattern.Pattern);
            }
            cacheReq.TreeScope = TreeScope.Element;
            cacheReq.AutomationElementMode = AutomationElementMode.Full;

            var queue = new Queue<UiQueueItem>();
            queue.Enqueue(new UiQueueItem(root, 0));

            while (queue.Count > 0)
            {
                if (sw.ElapsedMilliseconds >= timeoutMs || results.Count >= maxNodes)
                {
                    truncated = true;
                    break;
                }

                UiQueueItem current = queue.Dequeue();
                if (current.Depth > 0)
                {
                    nodesVisited++;
                }
                AutomationElement el = current.Element;

                string name = "";
                string automationId = "";
                string ctrlType = "";
                bool enabled = true;
                bool focused = false;
                bool offscreen = false;
                int bx = 0, by = 0, bw = 0, bh = 0;
                bool hasValidBounds = false;
                bool usedCache = false;

                if (current.Depth > 0)
                {
                    try
                    {
                        object rawName = el.Cached.Name;
                        if (rawName != null) name = rawName.ToString().Trim();
                        object rawId = el.Cached.AutomationId;
                        if (rawId != null) automationId = rawId.ToString().Trim();
                        ControlType ct = el.Cached.ControlType;
                        if (ct != null && ct.ProgrammaticName != null)
                        {
                            ctrlType = ct.ProgrammaticName;
                            if (ctrlType.StartsWith("ControlType."))
                            {
                                ctrlType = ctrlType.Substring("ControlType.".Length);
                            }
                        }
                        enabled = el.Cached.IsEnabled;
                        focused = el.Cached.HasKeyboardFocus;
                        offscreen = el.Cached.IsOffscreen;
                        System.Windows.Rect rect = el.Cached.BoundingRectangle;
                        if (!rect.IsEmpty &&
                            !double.IsInfinity(rect.Left) && !double.IsInfinity(rect.Top) &&
                            !double.IsInfinity(rect.Width) && !double.IsInfinity(rect.Height) &&
                            !double.IsNaN(rect.Left) && !double.IsNaN(rect.Top) &&
                            !double.IsNaN(rect.Width) && !double.IsNaN(rect.Height))
                        {
                            bx = (int)Math.Round(rect.Left);
                            by = (int)Math.Round(rect.Top);
                            bw = (int)Math.Round(rect.Width);
                            bh = (int)Math.Round(rect.Height);
                            hasValidBounds = (bw > 0 && bh > 0);
                        }
                        usedCache = true;
                    }
                    catch
                    {
                    }

                    if (!usedCache)
                    {
                        try
                        {
                            object rawName = el.Current.Name;
                            if (rawName != null) name = rawName.ToString().Trim();
                        }
                        catch { }
                        try
                        {
                            object rawId = el.Current.AutomationId;
                            if (rawId != null) automationId = rawId.ToString().Trim();
                        }
                        catch { }
                        try
                        {
                            ControlType ct = el.Current.ControlType;
                            if (ct != null && ct.ProgrammaticName != null)
                            {
                                ctrlType = ct.ProgrammaticName;
                                if (ctrlType.StartsWith("ControlType."))
                                {
                                    ctrlType = ctrlType.Substring("ControlType.".Length);
                                }
                            }
                        }
                        catch { }
                        try { enabled = el.Current.IsEnabled; } catch { }
                        try { focused = el.Current.HasKeyboardFocus; } catch { }
                        try { offscreen = el.Current.IsOffscreen; } catch { }
                        try
                        {
                            System.Windows.Rect rect = el.Current.BoundingRectangle;
                            if (!rect.IsEmpty &&
                                !double.IsInfinity(rect.Left) && !double.IsInfinity(rect.Top) &&
                                !double.IsInfinity(rect.Width) && !double.IsInfinity(rect.Height) &&
                                !double.IsNaN(rect.Left) && !double.IsNaN(rect.Top) &&
                                !double.IsNaN(rect.Width) && !double.IsNaN(rect.Height))
                            {
                                bx = (int)Math.Round(rect.Left);
                                by = (int)Math.Round(rect.Top);
                                bw = (int)Math.Round(rect.Width);
                                bh = (int)Math.Round(rect.Height);
                                hasValidBounds = (bw > 0 && bh > 0);
                            }
                        }
                        catch { }
                    }
                }

                bool skip = false;
                if (onlyInteractive)
                {
                    if (offscreen || !hasValidBounds || (name.Length == 0 && automationId.Length == 0))
                    {
                        skip = true;
                    }
                }

                if (!skip && qTrim.Length > 0)
                {
                    bool nameHit = ContainsIgnoreCase(name, qTrim);
                    bool idHit = ContainsIgnoreCase(automationId, qTrim);
                    if (!nameHit && !idHit)
                    {
                        skip = true;
                    }
                }

                if (!skip && typeLower.Length > 0)
                {
                    if (ctrlType.ToLowerInvariant() != typeLower)
                    {
                        skip = true;
                    }
                }

                if (!skip && current.Depth > 0)
                {
                    var node = new Dictionary<string, object>();
                    node["name"] = name;
                    node["controlType"] = ctrlType;
                    node["automationId"] = automationId;
                    node["enabled"] = enabled;
                    node["focused"] = focused;
                    node["depth"] = current.Depth;
                    if (hasValidBounds)
                    {
                        var bounds = new Dictionary<string, object>();
                        bounds["x"] = bx;
                        bounds["y"] = by;
                        bounds["width"] = bw;
                        bounds["height"] = bh;
                        node["bounds"] = bounds;
                        node["center"] = PointToDict(bx + bw / 2, by + bh / 2);
                    }
                    if (includeValue)
                    {
                        bool isPassword = true;
                        try
                        {
                            isPassword = el.Cached.IsPassword;
                        }
                        catch
                        {
                            try
                            {
                                isPassword = el.Current.IsPassword;
                            }
                            catch
                            {
                                isPassword = true;
                            }
                        }

                        if (!isPassword)
                        {
                            string rawVal = null;
                            bool hasValuePattern = false;
                            bool vpCacheChecked = false;
                            object patObj;
                            if (usedCache)
                            {
                                try
                                {
                                    if (el.TryGetCachedPattern(ValuePattern.Pattern, out patObj) && patObj != null)
                                    {
                                        hasValuePattern = true;
                                        ValuePattern vp = (ValuePattern)patObj;
                                        try
                                        {
                                            rawVal = vp.Cached.Value;
                                        }
                                        catch
                                        {
                                            rawVal = vp.Current.Value;
                                        }
                                    }
                                    vpCacheChecked = true;
                                }
                                catch (InvalidOperationException)
                                {
                                    vpCacheChecked = false;
                                }
                                catch
                                {
                                    vpCacheChecked = true;
                                }
                            }

                            if (!hasValuePattern && !vpCacheChecked)
                            {
                                try
                                {
                                    if (el.TryGetCurrentPattern(ValuePattern.Pattern, out patObj) && patObj != null)
                                    {
                                        hasValuePattern = true;
                                        rawVal = ((ValuePattern)patObj).Current.Value;
                                    }
                                }
                                catch
                                {
                                    rawVal = null;
                                }
                            }

                            if (rawVal != null)
                            {
                                if (rawVal.Length == 0)
                                {
                                    node["value"] = "";
                                }
                                else if (remainingValueBudget <= 0)
                                {
                                    node["valueTruncated"] = true;
                                    anyValueTruncated = true;
                                }
                                else
                                {
                                    int limit = Math.Min(maxValueLength, remainingValueBudget);
                                    if (rawVal.Length > limit)
                                    {
                                        int cut = TrimHighSurrogateBoundary(rawVal, limit);
                                        if (cut > 0)
                                        {
                                            node["value"] = rawVal.Substring(0, cut);
                                            remainingValueBudget -= cut;
                                        }
                                        node["valueTruncated"] = true;
                                        anyValueTruncated = true;
                                    }
                                    else
                                    {
                                        node["value"] = rawVal;
                                        remainingValueBudget -= rawVal.Length;
                                    }
                                }
                            }
                            else if (!hasValuePattern && (ctrlType == "Document" || ctrlType == "Edit"))
                            {
                                TextPattern tp = null;
                                object tpObj;
                                bool cachedCheckDone = false;
                                if (usedCache)
                                {
                                    try
                                    {
                                        if (el.TryGetCachedPattern(TextPattern.Pattern, out tpObj) && tpObj != null)
                                        {
                                            tp = (TextPattern)tpObj;
                                        }
                                        cachedCheckDone = true;
                                    }
                                    catch (InvalidOperationException)
                                    {
                                        cachedCheckDone = false;
                                    }
                                    catch
                                    {
                                        cachedCheckDone = true;
                                    }
                                }

                                if (tp == null && !cachedCheckDone && sw.ElapsedMilliseconds < timeoutMs)
                                {
                                    try
                                    {
                                        if (el.TryGetCurrentPattern(TextPattern.Pattern, out tpObj) && tpObj != null)
                                        {
                                            tp = (TextPattern)tpObj;
                                        }
                                    }
                                    catch
                                    {
                                        tp = null;
                                    }
                                }

                                if (tp != null)
                                {
                                    if (remainingValueBudget <= 0 || textPatternReads >= MaxTextPatternReadsPerWalk || sw.ElapsedMilliseconds >= timeoutMs)
                                    {
                                        node["valueTruncated"] = true;
                                        anyValueTruncated = true;
                                    }
                                    else
                                    {
                                        textPatternReads++;
                                        int tpLimit = Math.Min(maxValueLength, remainingValueBudget);
                                        string tpVal;
                                        bool tpTrunc;
                                        if (TryReadTextPatternValue(tp, tpLimit, sw, timeoutMs, out tpVal, out tpTrunc))
                                        {
                                            if (tpVal.Length == 0)
                                            {
                                                if (tpTrunc)
                                                {
                                                    node["valueTruncated"] = true;
                                                    anyValueTruncated = true;
                                                }
                                                else
                                                {
                                                    node["value"] = "";
                                                }
                                            }
                                            else
                                            {
                                                node["value"] = tpVal;
                                                remainingValueBudget -= tpVal.Length;
                                                if (tpTrunc)
                                                {
                                                    node["valueTruncated"] = true;
                                                    anyValueTruncated = true;
                                                }
                                            }
                                        }
                                    }
                                }
                            }
                        }
                    }
                    results.Add(node);
                    matchedElements.Add(el);
                }

                if (current.Depth < maxDepth && sw.ElapsedMilliseconds < timeoutMs)
                {
                    try
                    {
                        var children = new List<AutomationElement>();
                        AutomationElement child = walker.GetFirstChild(el, cacheReq);
                        while (child != null && sw.ElapsedMilliseconds < timeoutMs)
                        {
                            children.Add(child);
                            child = walker.GetNextSibling(child, cacheReq);
                        }

                        bool isUnnamedWrapper =
                            current.Depth > 0 &&
                            name.Length == 0 &&
                            automationId.Length == 0 &&
                            (ctrlType == "Pane" || ctrlType == "Group") &&
                            children.Count == 1 &&
                            current.CollapseCount < 32;

                        if (isUnnamedWrapper)
                        {
                            queue.Enqueue(new UiQueueItem(children[0], current.Depth, current.CollapseCount + 1));
                        }
                        else
                        {
                            for (int ci = 0; ci < children.Count; ci++)
                            {
                                queue.Enqueue(new UiQueueItem(children[ci], current.Depth + 1, 0));
                            }
                        }
                    }
                    catch { }
                }
            }

            return results;
        }

        private static object CmdUiTree(Dictionary<string, object> req)
        {
            string windowTitle;
            IntPtr hwnd = ResolveTargetWindowHwnd(req, out windowTitle);
            int maxDepth = Clamp(GetInt(req, "maxDepth", 4), 1, MaxUiTreeDepth);
            int maxNodes = Clamp(GetInt(req, "maxNodes", 120), 1, 400);
            int timeoutMs = Clamp(GetInt(req, "timeoutMs", 2000), 100, 5000);
            string query = GetString(req, "query", "");
            string controlType = GetString(req, "controlType", "");
            bool onlyInteractive = GetBool(req, "onlyInteractive", true);
            bool includeValue = GetBool(req, "includeValue", false);
            int maxValueLength = Clamp(GetInt(req, "maxValueLength", 200), 1, 2000);

            var sw = Stopwatch.StartNew();
            AutomationElement root = AutomationElement.FromHandle(hwnd);
            if (root == null)
            {
                throw new Exception("Unable to obtain AutomationElement for window.");
            }

            bool truncated;
            bool anyValueTruncated;
            List<AutomationElement> ignored;
            int nodesVisited;
            List<Dictionary<string, object>> elements = WalkUiTree(
                root, maxDepth, maxNodes, timeoutMs, query, controlType, onlyInteractive, includeValue, maxValueLength, out truncated, out anyValueTruncated, out ignored, out nodesVisited);
            sw.Stop();

            var res = new Dictionary<string, object>();
            long hwndVal = hwnd.ToInt64();
            res["windowId"] = hwndVal.ToString();
            res["hwnd"] = hwndVal;
            res["windowTitle"] = windowTitle;
            res["count"] = elements.Count;
            res["nodesVisited"] = nodesVisited;
            res["truncated"] = truncated;
            if (anyValueTruncated)
            {
                res["valueTruncated"] = true;
            }
            res["elapsedMs"] = (int)sw.ElapsedMilliseconds;
            res["elements"] = elements;
            return res;
        }

        private static object CmdUiClick(Dictionary<string, object> req)
        {
            string query = GetString(req, "query", "").Trim();
            string controlType = GetString(req, "controlType", "").Trim();
            if (query.Length == 0 && controlType.Length == 0)
            {
                throw new Exception("ui_click requires 'query' or 'controlType'.");
            }

            string windowTitle;
            IntPtr hwnd = ResolveTargetWindowHwnd(req, out windowTitle);
            bool useInvoke = GetBool(req, "useInvoke", false);

            // Restore & focus before scanning UI tree so minimized windows expose valid elements and fresh bounds.
            if (!useInvoke || Native.IsIconic(hwnd))
            {
                if (Native.GetForegroundWindow() != hwnd || Native.IsIconic(hwnd))
                {
                    var focusReq = new Dictionary<string, object>();
                    focusReq["hwnd"] = hwnd.ToInt64();
                    CmdFocusWindow(focusReq);
                }
            }

            int maxDepth = Clamp(GetInt(req, "maxDepth", 6), 1, MaxUiTreeDepth);
            int maxNodes = Clamp(GetInt(req, "maxNodes", 200), 1, 400);
            int timeoutMs = Clamp(GetInt(req, "timeoutMs", 2500), 100, 5000);
            int index = Math.Max(0, GetInt(req, "index", 0));
            string button = GetString(req, "button", "left");
            int clicks = Clamp(GetInt(req, "clicks", 1), 1, 3);

            AutomationElement root = AutomationElement.FromHandle(hwnd);
            if (root == null)
            {
                throw new Exception("Unable to obtain AutomationElement for window.");
            }

            bool truncated;
            bool ignoredValueTruncated;
            List<AutomationElement> matched;
            int nodesVisited;
            List<Dictionary<string, object>> elements = WalkUiTree(
                root, maxDepth, maxNodes, timeoutMs, query, controlType, true, false, 200, out truncated, out ignoredValueTruncated, out matched, out nodesVisited);

            if (elements.Count == 0 || index >= elements.Count)
            {
                throw new Exception("No matching UI element found for query='" + query + "', controlType='" + controlType + "', index=" + index + ".");
            }

            Dictionary<string, object> targetInfo = elements[index];
            AutomationElement targetEl = matched[index];

            if (useInvoke && button.Equals("left", StringComparison.OrdinalIgnoreCase) && clicks == 1)
            {
                object patObj;
                if (targetEl.TryGetCurrentPattern(InvokePattern.Pattern, out patObj))
                {
                    InvokePattern invoke = (InvokePattern)patObj;
                    invoke.Invoke();
                    var invRes = new Dictionary<string, object>();
                    invRes["method"] = "invoke";
                    invRes["element"] = targetInfo;
                    return invRes;
                }
            }

            if (!targetInfo.ContainsKey("center"))
            {
                throw new Exception("Target UI element does not have clickable screen bounds.");
            }

            // Ensure the target window is still in the foreground before clicking screen coordinates.
            if (Native.GetForegroundWindow() != hwnd || Native.IsIconic(hwnd))
            {
                var focusReq = new Dictionary<string, object>();
                focusReq["hwnd"] = hwnd.ToInt64();
                CmdFocusWindow(focusReq);
            }

            Dictionary<string, object> center = (Dictionary<string, object>)targetInfo["center"];
            int cx = Convert.ToInt32(center["x"]);
            int cy = Convert.ToInt32(center["y"]);

            Native.SetCursorPos(cx, cy);
            PreciseSleep(15);
            uint downFlag = GetMouseButtonFlag(button, true);
            uint upFlag = GetMouseButtonFlag(button, false);
            for (int c = 0; c < clicks; c++)
            {
                SendMouseFlag(downFlag, 0);
                PreciseSleep(15);
                SendMouseFlag(upFlag, 0);
                if (c < clicks - 1)
                {
                    PreciseSleep(60);
                }
            }

            var res = new Dictionary<string, object>();
            res["method"] = "mouse_click";
            res["button"] = button;
            res["clicks"] = clicks;
            res["x"] = cx;
            res["y"] = cy;
            res["element"] = targetInfo;
            return res;
        }

        private static object CmdSnapshotText(Dictionary<string, object> req)
        {
            var sw = Stopwatch.StartNew();
            List<Dictionary<string, object>> allWindows = EnumerateAppWindows();
            var compactWindows = new List<object>();
            Dictionary<string, object> fgWindow = null;

            for (int i = 0; i < allWindows.Count; i++)
            {
                Dictionary<string, object> w = allWindows[i];
                var cw = new Dictionary<string, object>();
                cw["windowId"] = w["windowId"];
                cw["hwnd"] = w["hwnd"];
                cw["title"] = w["title"];
                cw["process"] = w["process"];
                cw["focused"] = w["focused"];
                cw["minimized"] = w["minimized"];
                compactWindows.Add(cw);
                if (fgWindow == null && Convert.ToBoolean(w["focused"]))
                {
                    fgWindow = cw;
                }
            }

            string windowTitle;
            IntPtr hwnd = ResolveTargetWindowHwnd(req, out windowTitle);
            int maxDepth = Clamp(GetInt(req, "maxDepth", 4), 1, MaxUiTreeDepth);
            int maxNodes = Clamp(GetInt(req, "maxNodes", 80), 1, 400);
            int timeoutMs = Clamp(GetInt(req, "timeoutMs", 1200), 100, 5000);
            string query = GetString(req, "query", "");
            string controlType = GetString(req, "controlType", "");
            bool includeValue = GetBool(req, "includeValue", false);
            int maxValueLength = Clamp(GetInt(req, "maxValueLength", 200), 1, 2000);

            AutomationElement root = AutomationElement.FromHandle(hwnd);
            if (root == null)
            {
                throw new Exception("Unable to obtain AutomationElement for window.");
            }

            bool truncated;
            bool anyValueTruncated;
            List<AutomationElement> ignored;
            int nodesVisited;
            List<Dictionary<string, object>> elements = WalkUiTree(
                root, maxDepth, maxNodes, timeoutMs, query, controlType, true, includeValue, maxValueLength, out truncated, out anyValueTruncated, out ignored, out nodesVisited);
            sw.Stop();

            var res = new Dictionary<string, object>();
            res["foreground"] = fgWindow;
            long targetVal = hwnd.ToInt64();
            res["targetWindowId"] = targetVal.ToString();
            res["targetHwnd"] = targetVal;
            res["targetTitle"] = windowTitle;
            res["windows"] = compactWindows;
            res["count"] = elements.Count;
            res["nodesVisited"] = nodesVisited;
            res["truncated"] = truncated;
            if (anyValueTruncated)
            {
                res["valueTruncated"] = true;
            }
            res["elapsedMs"] = (int)sw.ElapsedMilliseconds;
            res["elements"] = elements;
            return res;
        }

        private static object CmdOpenUrl(Dictionary<string, object> req)
        {
            var sw = Stopwatch.StartNew();
            string url = GetString(req, "url", "").Trim();
            if (url.Length == 0)
            {
                throw new Exception("open_url requires a non-empty 'url'.");
            }
            if (!url.StartsWith("http://", StringComparison.OrdinalIgnoreCase) &&
                !url.StartsWith("https://", StringComparison.OrdinalIgnoreCase))
            {
                throw new Exception("open_url only allows http:// or https:// URLs.");
            }

            var psi = new ProcessStartInfo(url);
            psi.UseShellExecute = true;
            Process.Start(psi);
            sw.Stop();

            var res = new Dictionary<string, object>();
            res["opened"] = true;
            res["url"] = url;
            res["elapsedMs"] = (int)sw.ElapsedMilliseconds;
            return res;
        }

        private static object CmdLaunchApp(Dictionary<string, object> req)
        {
            var sw = Stopwatch.StartNew();
            string app = GetString(req, "app", "").Trim();
            if (app.Length == 0)
            {
                throw new Exception("launch_app requires a non-empty 'app'.");
            }
            string args = GetString(req, "args", "");
            bool focusIfRunning = GetBool(req, "focusIfRunning", true);

            if (focusIfRunning)
            {
                string key = app;
                if (key.EndsWith(".exe", StringComparison.OrdinalIgnoreCase))
                {
                    key = key.Substring(0, key.Length - 4);
                }
                List<Dictionary<string, object>> windows = EnumerateAppWindows();
                for (int i = 0; i < windows.Count; i++)
                {
                    string proc = Convert.ToString(windows[i]["process"]);
                    string title = Convert.ToString(windows[i]["title"]);
                    if (ContainsIgnoreCase(proc, key) || ContainsIgnoreCase(title, key))
                    {
                        var focusReq = new Dictionary<string, object>();
                        focusReq["hwnd"] = windows[i]["hwnd"];
                        object focusedWin = CmdFocusWindow(focusReq);
                        sw.Stop();
                        var fres = new Dictionary<string, object>();
                        fres["action"] = "focused_existing";
                        fres["app"] = app;
                        fres["window"] = focusedWin;
                        fres["elapsedMs"] = (int)sw.ElapsedMilliseconds;
                        return fres;
                    }
                }
            }

            var psi = new ProcessStartInfo(app, args);
            psi.UseShellExecute = true;
            Process.Start(psi);
            sw.Stop();

            var res = new Dictionary<string, object>();
            res["action"] = "launched";
            res["app"] = app;
            res["elapsedMs"] = (int)sw.ElapsedMilliseconds;
            return res;
        }

        private static uint GetMouseButtonFlag(string button, bool isDown)
        {
            string b = (button ?? "left").ToLowerInvariant();
            if (b == "left")
            {
                return isDown ? Native.MOUSEEVENTF_LEFTDOWN : Native.MOUSEEVENTF_LEFTUP;
            }
            if (b == "right")
            {
                return isDown ? Native.MOUSEEVENTF_RIGHTDOWN : Native.MOUSEEVENTF_RIGHTUP;
            }
            if (b == "middle")
            {
                return isDown ? Native.MOUSEEVENTF_MIDDLEDOWN : Native.MOUSEEVENTF_MIDDLEUP;
            }
            throw new Exception("Unsupported mouse button: " + button);
        }

        private static void SendMouseFlag(uint flags, uint mouseData)
        {
            Native.INPUT[] inputs = new Native.INPUT[1];
            inputs[0].type = Native.INPUT_MOUSE;
            inputs[0].u.mi.dx = 0;
            inputs[0].u.mi.dy = 0;
            inputs[0].u.mi.mouseData = mouseData;
            inputs[0].u.mi.dwFlags = flags;
            inputs[0].u.mi.time = 0;
            inputs[0].u.mi.dwExtraInfo = IntPtr.Zero;
            uint sent = Native.SendInput(1, inputs, Marshal.SizeOf(typeof(Native.INPUT)));
            if (sent != 1)
            {
                throw new Exception("SendInput (mouse) failed with error " + Marshal.GetLastWin32Error());
            }
        }

        private static IntPtr GetForegroundKeyboardLayout()
        {
            IntPtr fg = Native.GetForegroundWindow();
            uint fgThread = 0;
            if (fg != IntPtr.Zero)
            {
                uint unusedPid;
                fgThread = Native.GetWindowThreadProcessId(fg, out unusedPid);
            }
            return Native.GetKeyboardLayout(fgThread);
        }

        private static void SendVirtualKey(ushort vk, bool keyUp)
        {
            uint flags = 0;
            if (ExtendedKeys.Contains(vk))
            {
                flags |= Native.KEYEVENTF_EXTENDEDKEY;
            }
            if (keyUp)
            {
                flags |= Native.KEYEVENTF_KEYUP;
            }

            IntPtr hkl = GetForegroundKeyboardLayout();
            ushort scan = (ushort)(Native.MapVirtualKeyExW(vk, Native.MAPVK_VK_TO_VSC, hkl) & 0xFF);

            Native.INPUT[] inputs = new Native.INPUT[1];
            inputs[0].type = Native.INPUT_KEYBOARD;
            inputs[0].u.ki.wVk = vk;
            inputs[0].u.ki.wScan = scan;
            inputs[0].u.ki.dwFlags = flags;
            inputs[0].u.ki.time = 0;
            inputs[0].u.ki.dwExtraInfo = IntPtr.Zero;
            uint sent = Native.SendInput(1, inputs, Marshal.SizeOf(typeof(Native.INPUT)));
            if (sent != 1)
            {
                throw new Exception("SendInput (key) failed with error " + Marshal.GetLastWin32Error());
            }
        }

        private static bool TrySendCharViaKeyboardLayout(char ch, IntPtr hkl)
        {
            if (ch == '^' || ch == '`' || ch == '~' || ch == '´' || ch == '¨')
            {
                return false;
            }

            short vkAndShift = Native.VkKeyScanExW(ch, hkl);
            if (vkAndShift == -1)
            {
                return false;
            }

            ushort vk = (ushort)(vkAndShift & 0xFF);
            int shiftState = (vkAndShift >> 8) & 0xFF;
            if (shiftState != 0 && shiftState != 1)
            {
                return false;
            }

            bool capsOn = (Native.GetKeyState(0x14) & 1) != 0;
            bool needShift = (shiftState == 1);
            if (char.IsLetter(ch) && capsOn)
            {
                needShift = !needShift;
            }

            try
            {
                if (needShift)
                {
                    SendVirtualKey(0xA0, false); // VK_LSHIFT
                    PreciseSleep(10);
                }
                SendVirtualKey(vk, false);
                PreciseSleep(3);
                SendVirtualKey(vk, true);
                if (needShift)
                {
                    PreciseSleep(10);
                }
            }
            finally
            {
                if (needShift)
                {
                    SendVirtualKey(0xA0, true);
                }
            }
            return true;
        }

        private static void SendUnicodeChar(char ch)
        {
            int cbSize = Marshal.SizeOf(typeof(Native.INPUT));
            Native.INPUT[] down = new Native.INPUT[1];
            down[0].type = Native.INPUT_KEYBOARD;
            down[0].u.ki.wVk = 0;
            down[0].u.ki.wScan = ch;
            down[0].u.ki.dwFlags = Native.KEYEVENTF_UNICODE;
            down[0].u.ki.time = 0;
            down[0].u.ki.dwExtraInfo = IntPtr.Zero;

            if (Native.SendInput(1, down, cbSize) != 1)
            {
                throw new Exception("SendInput (unicode down) failed with error " + Marshal.GetLastWin32Error());
            }

            PreciseSleep(2);

            Native.INPUT[] up = new Native.INPUT[1];
            up[0].type = Native.INPUT_KEYBOARD;
            up[0].u.ki.wVk = 0;
            up[0].u.ki.wScan = ch;
            up[0].u.ki.dwFlags = Native.KEYEVENTF_UNICODE | Native.KEYEVENTF_KEYUP;
            up[0].u.ki.time = 0;
            up[0].u.ki.dwExtraInfo = IntPtr.Zero;

            if (Native.SendInput(1, up, cbSize) != 1)
            {
                throw new Exception("SendInput (unicode up) failed with error " + Marshal.GetLastWin32Error());
            }
        }

        private static void SendUnicodeSurrogatePair(char high, char low)
        {
            int cbSize = Marshal.SizeOf(typeof(Native.INPUT));
            Native.INPUT[] down = new Native.INPUT[2];
            down[0].type = Native.INPUT_KEYBOARD;
            down[0].u.ki.wVk = 0;
            down[0].u.ki.wScan = high;
            down[0].u.ki.dwFlags = Native.KEYEVENTF_UNICODE;
            down[1].type = Native.INPUT_KEYBOARD;
            down[1].u.ki.wVk = 0;
            down[1].u.ki.wScan = low;
            down[1].u.ki.dwFlags = Native.KEYEVENTF_UNICODE;

            if (Native.SendInput(2, down, cbSize) != 2)
            {
                throw new Exception("SendInput (unicode surrogate down) failed with error " + Marshal.GetLastWin32Error());
            }

            PreciseSleep(2);

            Native.INPUT[] up = new Native.INPUT[2];
            up[0].type = Native.INPUT_KEYBOARD;
            up[0].u.ki.wVk = 0;
            up[0].u.ki.wScan = high;
            up[0].u.ki.dwFlags = Native.KEYEVENTF_UNICODE | Native.KEYEVENTF_KEYUP;
            up[1].type = Native.INPUT_KEYBOARD;
            up[1].u.ki.wVk = 0;
            up[1].u.ki.wScan = low;
            up[1].u.ki.dwFlags = Native.KEYEVENTF_UNICODE | Native.KEYEVENTF_KEYUP;

            if (Native.SendInput(2, up, cbSize) != 2)
            {
                throw new Exception("SendInput (unicode surrogate up) failed with error " + Marshal.GetLastWin32Error());
            }
        }

        private static bool OpenClipboardWithRetry()
        {
            for (int i = 0; i < 10; i++)
            {
                if (Native.OpenClipboard(IntPtr.Zero))
                {
                    return true;
                }
                PreciseSleep(15);
            }
            return false;
        }

        private static void SetClipboardDwordFormat(string formatName, int value)
        {
            uint fmt = Native.RegisterClipboardFormatW(formatName);
            if (fmt == 0)
            {
                return;
            }
            IntPtr hMem = Native.GlobalAlloc(Native.GMEM_MOVEABLE, new UIntPtr(4));
            if (hMem == IntPtr.Zero)
            {
                return;
            }
            IntPtr ptr = Native.GlobalLock(hMem);
            if (ptr == IntPtr.Zero)
            {
                Native.GlobalFree(hMem);
                return;
            }
            try
            {
                Marshal.WriteInt32(ptr, value);
            }
            finally
            {
                Native.GlobalUnlock(hMem);
            }
            if (Native.SetClipboardData(fmt, hMem) == IntPtr.Zero)
            {
                Native.GlobalFree(hMem);
            }
        }

        private static void SetClipboardUnicodeText(string text)
        {
            if (!Native.EmptyClipboard())
            {
                throw new Exception("EmptyClipboard failed with error " + Marshal.GetLastWin32Error());
            }
            byte[] bytes = Encoding.Unicode.GetBytes(text + "\0");
            IntPtr hMem = Native.GlobalAlloc(Native.GMEM_MOVEABLE, new UIntPtr((uint)bytes.Length));
            if (hMem == IntPtr.Zero)
            {
                throw new Exception("GlobalAlloc failed with error " + Marshal.GetLastWin32Error());
            }
            IntPtr ptr = Native.GlobalLock(hMem);
            if (ptr == IntPtr.Zero)
            {
                Native.GlobalFree(hMem);
                throw new Exception("GlobalLock failed with error " + Marshal.GetLastWin32Error());
            }
            try
            {
                Marshal.Copy(bytes, 0, ptr, bytes.Length);
            }
            finally
            {
                Native.GlobalUnlock(hMem);
            }
            if (Native.SetClipboardData(Native.CF_UNICODETEXT, hMem) == IntPtr.Zero)
            {
                Native.GlobalFree(hMem);
                throw new Exception("SetClipboardData failed with error " + Marshal.GetLastWin32Error());
            }
            SetClipboardDwordFormat("ExcludeClipboardContentFromMonitorProcessing", 0);
            SetClipboardDwordFormat("CanIncludeInClipboardHistory", 0);
        }

        private static void PasteTextViaClipboard(string text)
        {
            bool hadPrevious = false;
            string previousText = null;

            if (!OpenClipboardWithRetry())
            {
                throw new Exception("OpenClipboard failed with error " + Marshal.GetLastWin32Error());
            }
            try
            {
                if (Native.IsClipboardFormatAvailable(Native.CF_UNICODETEXT))
                {
                    IntPtr hData = Native.GetClipboardData(Native.CF_UNICODETEXT);
                    if (hData != IntPtr.Zero)
                    {
                        IntPtr ptr = Native.GlobalLock(hData);
                        if (ptr != IntPtr.Zero)
                        {
                            try
                            {
                                previousText = Marshal.PtrToStringUni(ptr);
                                hadPrevious = (previousText != null);
                            }
                            finally
                            {
                                Native.GlobalUnlock(hData);
                            }
                        }
                    }
                }
                SetClipboardUnicodeText(text);
            }
            finally
            {
                Native.CloseClipboard();
            }

            try
            {
                SendVirtualKey(0x11, false); // VK_CONTROL
                PreciseSleep(15);
                SendVirtualKey((ushort)'V', false);
                PreciseSleep(15);
                SendVirtualKey((ushort)'V', true);
                PreciseSleep(15);
            }
            finally
            {
                SendVirtualKey(0x11, true);
            }

            PreciseSleep(120);

            if (hadPrevious)
            {
                if (OpenClipboardWithRetry())
                {
                    try
                    {
                        SetClipboardUnicodeText(previousText);
                    }
                    catch
                    {
                    }
                    finally
                    {
                        Native.CloseClipboard();
                    }
                }
            }
        }

        private static List<ushort> ParseKeyList(Dictionary<string, object> req, string keyName)
        {
            var vks = new List<ushort>();
            if (!HasValue(req, keyName))
            {
                return vks;
            }

            object raw = req[keyName];
            var tokens = new List<string>();
            if (raw is string)
            {
                string s = ((string)raw).Trim();
                if (s.Length > 0)
                {
                    if (s == "+")
                    {
                        tokens.Add("+");
                    }
                    else
                    {
                        bool endsWithPlusKey = s.EndsWith("++");
                        string work = endsWithPlusKey ? s.Substring(0, s.Length - 1) : s;
                        string[] parts = work.Split('+');
                        for (int i = 0; i < parts.Length; i++)
                        {
                            string t = parts[i].Trim();
                            if (t.Length > 0)
                            {
                                tokens.Add(t);
                            }
                        }
                        if (endsWithPlusKey)
                        {
                            tokens.Add("+");
                        }
                    }
                }
            }
            else if (raw is System.Collections.IEnumerable)
            {
                foreach (object item in (System.Collections.IEnumerable)raw)
                {
                    if (item != null)
                    {
                        string t = item.ToString().Trim();
                        if (t.Length > 0)
                        {
                            tokens.Add(t);
                        }
                    }
                }
            }

            for (int i = 0; i < tokens.Count; i++)
            {
                vks.Add(ResolveVirtualKey(tokens[i]));
            }
            return vks;
        }

        private static ushort ResolveVirtualKey(string token)
        {
            string k = token.Trim().ToLowerInvariant();
            ushort vk;
            if (KeyMap.TryGetValue(k, out vk))
            {
                return vk;
            }
            if (k.Length == 1)
            {
                char ch = k[0];
                if (ch >= 'a' && ch <= 'z')
                {
                    return (ushort)char.ToUpperInvariant(ch);
                }
                if (ch >= '0' && ch <= '9')
                {
                    return (ushort)ch;
                }
                short scan = Native.VkKeyScanW(token[0]);
                if (scan != -1)
                {
                    return (ushort)(scan & 0xFF);
                }
            }
            throw new Exception("Unknown key name: " + token);
        }

        private static Dictionary<string, ushort> BuildKeyMap()
        {
            var m = new Dictionary<string, ushort>();
            // Modifiers
            m["ctrl"] = 0x11;
            m["control"] = 0x11;
            m["lctrl"] = 0xA2;
            m["rctrl"] = 0xA3;
            m["shift"] = 0x10;
            m["lshift"] = 0xA0;
            m["rshift"] = 0xA1;
            m["alt"] = 0x12;
            m["menu"] = 0x12;
            m["lalt"] = 0xA4;
            m["ralt"] = 0xA5;
            m["altgr"] = 0xA5;
            m["win"] = 0x5B;
            m["windows"] = 0x5B;
            m["lwin"] = 0x5B;
            m["rwin"] = 0x5C;
            m["meta"] = 0x5B;
            m["super"] = 0x5B;
            m["apps"] = 0x5D;
            m["+"] = 0x6B; // VK_ADD avoids Shift+4 -> Ctrl+4 on Turkish Q layouts

            // Control & editing
            m["enter"] = 0x0D;
            m["return"] = 0x0D;
            m["tab"] = 0x09;
            m["space"] = 0x20;
            m["backspace"] = 0x08;
            m["bksp"] = 0x08;
            m["esc"] = 0x1B;
            m["escape"] = 0x1B;
            m["capslock"] = 0x14;
            m["numlock"] = 0x90;
            m["scrolllock"] = 0x91;
            m["printscreen"] = 0x2C;
            m["prtsc"] = 0x2C;
            m["pause"] = 0x13;

            // Navigation
            m["insert"] = 0x2D;
            m["ins"] = 0x2D;
            m["delete"] = 0x2E;
            m["del"] = 0x2E;
            m["home"] = 0x24;
            m["end"] = 0x23;
            m["pageup"] = 0x21;
            m["pgup"] = 0x21;
            m["pagedown"] = 0x22;
            m["pgdn"] = 0x22;
            m["left"] = 0x25;
            m["up"] = 0x26;
            m["right"] = 0x27;
            m["down"] = 0x28;

            // Function keys F1-F24
            for (int i = 1; i <= 24; i++)
            {
                m["f" + i] = (ushort)(0x6F + i);
            }

            // Numpad
            for (int i = 0; i <= 9; i++)
            {
                m["num" + i] = (ushort)(0x60 + i);
                m["numpad" + i] = (ushort)(0x60 + i);
            }
            m["multiply"] = 0x6A;
            m["add"] = 0x6B;
            m["subtract"] = 0x6D;
            m["decimal"] = 0x6E;
            m["divide"] = 0x6F;

            // Common punctuation aliases
            m["plus"] = 0xBB;
            m["equal"] = 0xBB;
            m["equals"] = 0xBB;
            m["minus"] = 0xBD;
            m["comma"] = 0xBC;
            m["period"] = 0xBE;
            m["dot"] = 0xBE;
            m["slash"] = 0xBF;
            m["backslash"] = 0xDC;
            m["semicolon"] = 0xBA;
            m["quote"] = 0xDE;
            m["backtick"] = 0xC0;
            m["grave"] = 0xC0;
            m["lbracket"] = 0xDB;
            m["rbracket"] = 0xDD;

            return m;
        }

        private static Dictionary<string, object> RectToDict(Rectangle r)
        {
            var d = new Dictionary<string, object>();
            d["x"] = r.X;
            d["y"] = r.Y;
            d["width"] = r.Width;
            d["height"] = r.Height;
            return d;
        }

        private static Dictionary<string, object> PointToDict(int x, int y)
        {
            var d = new Dictionary<string, object>();
            d["x"] = x;
            d["y"] = y;
            return d;
        }

        private static bool HasValue(Dictionary<string, object> dict, string key)
        {
            return dict != null && dict.ContainsKey(key) && dict[key] != null;
        }

        private static string GetString(Dictionary<string, object> dict, string key, string fallback)
        {
            if (!HasValue(dict, key))
            {
                return fallback;
            }
            return Convert.ToString(dict[key]);
        }

        private static int GetInt(Dictionary<string, object> dict, string key, int fallback)
        {
            if (!HasValue(dict, key))
            {
                return fallback;
            }
            return Convert.ToInt32(dict[key]);
        }

        private static long GetLong(Dictionary<string, object> dict, string key, long fallback)
        {
            if (!HasValue(dict, key))
            {
                return fallback;
            }
            return Convert.ToInt64(dict[key]);
        }

        private static bool GetBool(Dictionary<string, object> dict, string key, bool fallback)
        {
            if (!HasValue(dict, key))
            {
                return fallback;
            }
            return Convert.ToBoolean(dict[key]);
        }

        private static int Clamp(int value, int min, int max)
        {
            if (value < min)
            {
                return min;
            }
            if (value > max)
            {
                return max;
            }
            return value;
        }
    }
}
