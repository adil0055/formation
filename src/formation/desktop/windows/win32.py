"""Win32 through ctypes: windows, processes, messages, input, focus."""

from __future__ import annotations

import ctypes
import os
import threading
import time
from ctypes import wintypes as wt

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
dwmapi = ctypes.WinDLL("dwmapi")
shell32 = ctypes.WinDLL("shell32")

LRESULT = ctypes.c_ssize_t
ULONG_PTR = ctypes.c_size_t
FORMATION_TAG = 0x464F524D  # "FORM": marks our own injected input

# ------------------------------------------------------------------ prototypes
WNDENUMPROC = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
user32.EnumWindows.argtypes = [WNDENUMPROC, wt.LPARAM]
user32.EnumChildWindows.argtypes = [wt.HWND, WNDENUMPROC, wt.LPARAM]
user32.GetWindowTextLengthW.argtypes = [wt.HWND]
user32.GetWindowTextW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
user32.GetClassNameW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
user32.IsWindowVisible.argtypes = [wt.HWND]
user32.IsWindow.argtypes = [wt.HWND]
user32.IsIconic.argtypes = [wt.HWND]
user32.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
user32.GetWindowThreadProcessId.restype = wt.DWORD
user32.GetForegroundWindow.restype = wt.HWND
user32.SetForegroundWindow.argtypes = [wt.HWND]
user32.BringWindowToTop.argtypes = [wt.HWND]
user32.ShowWindow.argtypes = [wt.HWND, ctypes.c_int]
user32.GetWindow.argtypes = [wt.HWND, wt.UINT]
user32.GetWindow.restype = wt.HWND
user32.GetAncestor.argtypes = [wt.HWND, wt.UINT]
user32.GetAncestor.restype = wt.HWND
user32.GetParent.argtypes = [wt.HWND]
user32.GetParent.restype = wt.HWND
user32.GetWindowRect.argtypes = [wt.HWND, ctypes.POINTER(wt.RECT)]
user32.GetWindowLongPtrW.argtypes = [wt.HWND, ctypes.c_int]
user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
user32.SetWindowLongPtrW.argtypes = [wt.HWND, ctypes.c_int, ctypes.c_ssize_t]
user32.SetWindowLongPtrW.restype = ctypes.c_ssize_t
user32.SetWindowPos.argtypes = [wt.HWND, wt.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.UINT]
user32.PostMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
user32.SendMessageTimeoutW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM, wt.UINT, wt.UINT, ctypes.POINTER(ULONG_PTR)]
user32.SendMessageTimeoutW.restype = LRESULT
user32.AttachThreadInput.argtypes = [wt.DWORD, wt.DWORD, wt.BOOL]
user32.ScreenToClient.argtypes = [wt.HWND, ctypes.POINTER(wt.POINT)]
user32.ClientToScreen.argtypes = [wt.HWND, ctypes.POINTER(wt.POINT)]
user32.RealChildWindowFromPoint.argtypes = [wt.HWND, wt.POINT]
user32.RealChildWindowFromPoint.restype = wt.HWND
user32.GetCursorPos.argtypes = [ctypes.POINTER(wt.POINT)]
user32.SetCursorPos.argtypes = [ctypes.c_int, ctypes.c_int]
user32.GetSystemMetrics.argtypes = [ctypes.c_int]
user32.GetDlgCtrlID.argtypes = [wt.HWND]
user32.MapVirtualKeyW.argtypes = [wt.UINT, wt.UINT]
user32.VkKeyScanW.argtypes = [wt.WCHAR]
user32.VkKeyScanW.restype = ctypes.c_short
user32.GetGUIThreadInfo.argtypes = [wt.DWORD, ctypes.c_void_p]
user32.SystemParametersInfoW.argtypes = [wt.UINT, wt.UINT, ctypes.c_void_p, wt.UINT]
user32.MonitorFromWindow.argtypes = [wt.HWND, wt.DWORD]
user32.MonitorFromWindow.restype = wt.HMONITOR
user32.GetMonitorInfoW.argtypes = [wt.HMONITOR, ctypes.c_void_p]
kernel32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
kernel32.OpenProcess.restype = wt.HANDLE
kernel32.QueryFullProcessImageNameW.argtypes = [wt.HANDLE, wt.DWORD, wt.LPWSTR, ctypes.POINTER(wt.DWORD)]
kernel32.CloseHandle.argtypes = [wt.HANDLE]
kernel32.GetCurrentThreadId.restype = wt.DWORD
kernel32.GetTickCount.restype = wt.DWORD
user32.GetLastInputInfo.argtypes = [ctypes.c_void_p]
user32.GetLastInputInfo.restype = wt.BOOL
dwmapi.DwmGetWindowAttribute.argtypes = [wt.HWND, wt.DWORD, ctypes.c_void_p, wt.DWORD]
shell32.ShellExecuteW.argtypes = [wt.HWND, wt.LPCWSTR, wt.LPCWSTR, wt.LPCWSTR, wt.LPCWSTR, ctypes.c_int]
shell32.ShellExecuteW.restype = wt.HINSTANCE

# ------------------------------------------------------------------ constants
GW_OWNER = 4
GA_ROOTOWNER = 3
GWL_EXSTYLE = -20
GWL_STYLE = -16
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_APPWINDOW = 0x00040000
WS_EX_NOACTIVATE = 0x08000000
WS_EX_LAYERED = 0x00080000
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOPMOST = 0x00000008
WS_CHILD = 0x40000000
SW_RESTORE = 9
SW_SHOWNOACTIVATE = 4
SW_SHOWNORMAL = 1
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
DWMWA_EXTENDED_FRAME_BOUNDS = 9
DWMWA_CLOAKED = 14
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
SMTO_ABORTIFHUNG = 0x0002

WM_SETTEXT = 0x000C
WM_CLOSE = 0x0010
WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
WM_CHAR = 0x0102
WM_COMMAND = 0x0111
WM_MOUSEMOVE = 0x0200
WM_LBUTTONDOWN = 0x0201
WM_LBUTTONUP = 0x0202
WM_LBUTTONDBLCLK = 0x0203
WM_RBUTTONDOWN = 0x0204
WM_RBUTTONUP = 0x0205
WM_MOUSEWHEEL = 0x020A
MK_LBUTTON = 0x0001
MK_RBUTTON = 0x0002
EM_SETSEL = 0x00B1
EM_REPLACESEL = 0x00C2
CB_FINDSTRINGEXACT = 0x0158
CB_FINDSTRING = 0x014C
CB_SETCURSEL = 0x014E
CBN_SELCHANGE = 1
LB_FINDSTRINGEXACT = 0x01A2
LB_SETCURSEL = 0x0186
LBN_SELCHANGE = 1
SPI_GETWORKAREA = 0x0030

SHELL_CLASSES = {
    "Progman",
    "WorkerW",
    "Shell_TrayWnd",
    "Shell_SecondaryTrayWnd",
    "NotifyIconOverflowWindow",
    "Windows.UI.Core.CoreWindow",
    "XamlExplorerHostIslandWindow",
    "TopLevelWindowForOverflowXamlIsland",
    "ForegroundStaging",
    "MultitaskingViewFrame",
}
SHELL_TITLES = {"Program Manager", "Windows Input Experience", "Task Switching", "Start", "Search"}

_own_pid = os.getpid()


# ------------------------------------------------------------------ DPI
_dpi_done = False


def set_dpi_aware() -> None:
    """Per-monitor DPI awareness, so UI Automation and screen pixels agree."""
    global _dpi_done
    if _dpi_done:
        return
    _dpi_done = True
    try:
        user32.SetProcessDpiAwarenessContext.argtypes = [ctypes.c_void_p]
        if user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):
            return
    except AttributeError:
        pass
    try:
        ctypes.WinDLL("shcore").SetProcessDpiAwareness(2)
    except (AttributeError, OSError):
        user32.SetProcessDPIAware()


# ------------------------------------------------------------------ windows
def enum_windows() -> list[int]:
    out: list[int] = []

    def cb(hwnd: int, _: int) -> bool:
        out.append(hwnd)
        return True

    user32.EnumWindows(WNDENUMPROC(cb), 0)
    return [h for h in out if h]


def enum_children(hwnd: int) -> list[int]:
    out: list[int] = []

    def cb(child: int, _: int) -> bool:
        out.append(child)
        return True

    user32.EnumChildWindows(hwnd, WNDENUMPROC(cb), 0)
    return [h for h in out if h]


def title(hwnd: int) -> str:
    n = user32.GetWindowTextLengthW(hwnd)
    if n <= 0:
        return ""
    buf = ctypes.create_unicode_buffer(n + 1)
    user32.GetWindowTextW(hwnd, buf, n + 1)
    return buf.value


def class_name(hwnd: int) -> str:
    buf = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, buf, 256)
    return buf.value


def is_window(hwnd: int) -> bool:
    return bool(hwnd) and bool(user32.IsWindow(hwnd))


def is_visible(hwnd: int) -> bool:
    return bool(user32.IsWindowVisible(hwnd))


def is_minimized(hwnd: int) -> bool:
    return bool(user32.IsIconic(hwnd))


def is_maximized(hwnd: int) -> bool:
    return bool(user32.IsZoomed(hwnd))


def is_cloaked(hwnd: int) -> bool:
    value = ctypes.c_int(0)
    if dwmapi.DwmGetWindowAttribute(hwnd, DWMWA_CLOAKED, ctypes.byref(value), ctypes.sizeof(value)) == 0:
        return value.value != 0
    return False


def pid_of(hwnd: int) -> int:
    pid = wt.DWORD(0)
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return int(pid.value)


def thread_of(hwnd: int) -> int:
    return int(user32.GetWindowThreadProcessId(hwnd, None))


_proc_names: dict[int, str] = {}


def process_name(pid: int) -> str:
    if not pid:
        return ""
    cached = _proc_names.get(pid)
    if cached is not None:
        return cached
    name = ""
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if handle:
        try:
            size = wt.DWORD(1024)
            buf = ctypes.create_unicode_buffer(1024)
            if kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
                name = os.path.basename(buf.value)
        finally:
            kernel32.CloseHandle(handle)
    if len(_proc_names) > 512:
        _proc_names.clear()
    _proc_names[pid] = name
    return name


def app_process(hwnd: int) -> tuple[int, str]:
    """(pid, exe) of the app behind a window; looks through UWP frame hosts."""
    pid = pid_of(hwnd)
    name = process_name(pid)
    if name.lower() == "applicationframehost.exe":
        for child in enum_children(hwnd):
            if class_name(child) == "Windows.UI.Core.CoreWindow":
                cpid = pid_of(child)
                if cpid and cpid != pid:
                    return cpid, process_name(cpid)
    return pid, name


def ex_style(hwnd: int) -> int:
    return int(user32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE))


def owner(hwnd: int) -> int:
    return int(user32.GetWindow(hwnd, GW_OWNER) or 0)


def root_owner(hwnd: int) -> int:
    return int(user32.GetAncestor(hwnd, GA_ROOTOWNER) or 0)


def frame_rect(hwnd: int) -> tuple[int, int, int, int]:
    rect = wt.RECT()
    if dwmapi.DwmGetWindowAttribute(hwnd, DWMWA_EXTENDED_FRAME_BOUNDS, ctypes.byref(rect), ctypes.sizeof(rect)) != 0:
        user32.GetWindowRect(hwnd, ctypes.byref(rect))
    return rect.left, rect.top, rect.right, rect.bottom


def window_rect(hwnd: int) -> tuple[int, int, int, int]:
    rect = wt.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(rect))
    return rect.left, rect.top, rect.right, rect.bottom


def foreground() -> int:
    return int(user32.GetForegroundWindow() or 0)


def is_app_window(hwnd: int) -> bool:
    """A window a person would call a window: visible, titled, not shell or tool chrome, not ours."""
    if not is_visible(hwnd) or is_cloaked(hwnd):
        return False
    if pid_of(hwnd) == _own_pid:
        return False
    cls = class_name(hwnd)
    if cls in SHELL_CLASSES:
        return False
    text = title(hwnd)
    if not text or text in SHELL_TITLES:
        return False
    style = ex_style(hwnd)
    if style & WS_EX_TOOLWINDOW and not style & WS_EX_APPWINDOW:
        return False
    left, top, right, bottom = frame_rect(hwnd)
    if right - left < 40 or bottom - top < 30:
        return False
    return True


def work_area() -> tuple[int, int, int, int]:
    rect = wt.RECT()
    user32.SystemParametersInfoW(SPI_GETWORKAREA, 0, ctypes.byref(rect), 0)
    return rect.left, rect.top, rect.right, rect.bottom


def virtual_screen() -> tuple[int, int, int, int]:
    return (
        user32.GetSystemMetrics(76),
        user32.GetSystemMetrics(77),
        user32.GetSystemMetrics(78),
        user32.GetSystemMetrics(79),
    )


def move_window(hwnd: int, x: int, y: int, w: int, h: int) -> None:
    if is_minimized(hwnd):
        user32.ShowWindow(hwnd, SW_SHOWNOACTIVATE)
    user32.SetWindowPos(hwnd, None, x, y, w, h, SWP_NOZORDER | SWP_NOACTIVATE)


def show_no_activate(hwnd: int) -> None:
    user32.ShowWindow(hwnd, SW_SHOWNOACTIVATE)


# ------------------------------------------------------------------ messages
def post(hwnd: int, msg: int, wparam: int = 0, lparam: int = 0) -> bool:
    return bool(user32.PostMessageW(hwnd, msg, wparam, lparam))


def send(hwnd: int, msg: int, wparam: int = 0, lparam: int | ctypes.c_wchar_p = 0, timeout_ms: int = 2000) -> int | None:
    result = ULONG_PTR(0)
    if isinstance(lparam, str):
        buf = ctypes.create_unicode_buffer(lparam)
        lp = ctypes.cast(buf, ctypes.c_void_p).value or 0
    else:
        lp = lparam
    ok = user32.SendMessageTimeoutW(hwnd, msg, wparam, lp, SMTO_ABORTIFHUNG, timeout_ms, ctypes.byref(result))
    return int(result.value) if ok else None


def make_lparam(lo: int, hi: int) -> int:
    return ((hi & 0xFFFF) << 16) | (lo & 0xFFFF)


def to_client(hwnd: int, x: int, y: int) -> tuple[int, int]:
    pt = wt.POINT(x, y)
    user32.ScreenToClient(hwnd, ctypes.byref(pt))
    return pt.x, pt.y


def deepest_child_at(hwnd: int, x: int, y: int) -> int:
    """The innermost child window under a screen point, even if covered by other windows."""
    current = hwnd
    for _ in range(32):
        cx, cy = to_client(current, x, y)
        child = user32.RealChildWindowFromPoint(current, wt.POINT(cx, cy))
        if not child or child == current:
            return current
        current = int(child)
    return current


class GUITHREADINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wt.DWORD),
        ("flags", wt.DWORD),
        ("hwndActive", wt.HWND),
        ("hwndFocus", wt.HWND),
        ("hwndCapture", wt.HWND),
        ("hwndMenuOwner", wt.HWND),
        ("hwndMoveSize", wt.HWND),
        ("hwndCaret", wt.HWND),
        ("rcCaret", wt.RECT),
    ]


def focused_child(hwnd: int) -> int:
    info = GUITHREADINFO()
    info.cbSize = ctypes.sizeof(GUITHREADINFO)
    if user32.GetGUIThreadInfo(thread_of(hwnd), ctypes.byref(info)) and info.hwndFocus:
        return int(info.hwndFocus)
    return hwnd


def close_window(hwnd: int) -> bool:
    if is_minimized(hwnd):
        # Minimized Store apps are suspended and ignore WM_CLOSE until shown again.
        show_no_activate(hwnd)
        time.sleep(0.5)
    return post(hwnd, WM_CLOSE)


# ------------------------------------------------------------------ input
INPUT_MOUSE = 0
INPUT_KEYBOARD = 1
KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004
MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_WHEEL = 0x0800
MOUSEEVENTF_ABSOLUTE = 0x8000
MOUSEEVENTF_VIRTUALDESK = 0x4000


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wt.LONG), ("dy", wt.LONG), ("mouseData", wt.DWORD), ("dwFlags", wt.DWORD), ("time", wt.DWORD), ("dwExtraInfo", ULONG_PTR)]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wt.WORD), ("wScan", wt.WORD), ("dwFlags", wt.DWORD), ("time", wt.DWORD), ("dwExtraInfo", ULONG_PTR)]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wt.DWORD), ("wParamL", wt.WORD), ("wParamH", wt.WORD)]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", wt.DWORD), ("u", _INPUTUNION)]


user32.SendInput.argtypes = [wt.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
user32.SendInput.restype = wt.UINT

VK = {
    "backspace": 0x08, "tab": 0x09, "enter": 0x0D, "return": 0x0D, "shift": 0x10, "ctrl": 0x11, "control": 0x11,
    "alt": 0x12, "menu": 0x12, "pause": 0x13, "capslock": 0x14, "esc": 0x1B, "escape": 0x1B, "space": 0x20,
    "pageup": 0x21, "pgup": 0x21, "pagedown": 0x22, "pgdn": 0x22, "end": 0x23, "home": 0x24, "left": 0x25,
    "up": 0x26, "right": 0x27, "down": 0x28, "printscreen": 0x2C, "insert": 0x2D, "ins": 0x2D, "delete": 0x2E,
    "del": 0x2E, "win": 0x5B, "cmd": 0x5B, "meta": 0x5B, "super": 0x5B, "apps": 0x5D, "contextmenu": 0x5D,
    "numlock": 0x90, "scrolllock": 0x91, "volumemute": 0xAD, "volumedown": 0xAE, "volumeup": 0xAF,
    "nexttrack": 0xB0, "prevtrack": 0xB1, "playpause": 0xB3, "plus": 0xBB, "=": 0xBB, "comma": 0xBC, ",": 0xBC,
    "minus": 0xBD, "-": 0xBD, "period": 0xBE, ".": 0xBE, "/": 0xBF, "slash": 0xBF, "`": 0xC0, ";": 0xBA,
    "[": 0xDB, "\\": 0xDC, "]": 0xDD, "'": 0xDE,
}
for _i in range(1, 25):
    VK[f"f{_i}"] = 0x6F + _i
for _c in "abcdefghijklmnopqrstuvwxyz":
    VK[_c] = ord(_c.upper())
for _c in "0123456789":
    VK[_c] = ord(_c)
MODIFIERS = {"shift", "ctrl", "control", "alt", "menu", "win", "cmd", "meta", "super"}
EXTENDED = {0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2D, 0x2E, 0x5B, 0x5D, 0x90}


def parse_keys(spec: str) -> list[int]:
    keys = [k for k in spec.lower().replace(" ", "").split("+") if k]
    if spec.endswith("++"):
        keys.append("plus")
    out = []
    for key in keys:
        if key not in VK:
            raise ValueError(f"unknown key {key!r}")
        out.append(VK[key])
    if not out:
        raise ValueError("no keys")
    return out


def _key(vk: int, up: bool) -> INPUT:
    inp = INPUT()
    inp.type = INPUT_KEYBOARD
    flags = KEYEVENTF_KEYUP if up else 0
    if vk in EXTENDED:
        flags |= KEYEVENTF_EXTENDEDKEY
    inp.ki = KEYBDINPUT(vk, user32.MapVirtualKeyW(vk, 0) & 0xFF, flags, 0, FORMATION_TAG)
    return inp


def _unicode(code: int, up: bool) -> INPUT:
    inp = INPUT()
    inp.type = INPUT_KEYBOARD
    inp.ki = KEYBDINPUT(0, code, KEYEVENTF_UNICODE | (KEYEVENTF_KEYUP if up else 0), 0, FORMATION_TAG)
    return inp


def _dispatch(inputs: list[INPUT]) -> None:
    if not inputs:
        return
    array = (INPUT * len(inputs))(*inputs)
    sent = user32.SendInput(len(inputs), array, ctypes.sizeof(INPUT))
    if sent != len(inputs):
        raise OSError("SendInput was blocked (the target may run as administrator)")


def send_chord(spec: str) -> None:
    vks = parse_keys(spec)
    downs = [_key(vk, False) for vk in vks]
    ups = [_key(vk, True) for vk in reversed(vks)]
    _dispatch(downs + ups)


def send_text(text: str) -> None:
    inputs: list[INPUT] = []
    for ch in text.replace("\r\n", "\n"):
        if ch == "\n":
            inputs += [_key(0x0D, False), _key(0x0D, True)]
            continue
        if ch == "\t":
            inputs += [_key(0x09, False), _key(0x09, True)]
            continue
        data = ch.encode("utf-16-le")
        for i in range(0, len(data), 2):
            unit = data[i] | (data[i + 1] << 8)
            inputs += [_unicode(unit, False), _unicode(unit, True)]
    for i in range(0, len(inputs), 200):
        _dispatch(inputs[i : i + 200])
        time.sleep(0.004)


def _mouse(flags: int, dx: int = 0, dy: int = 0, data: int = 0) -> INPUT:
    inp = INPUT()
    inp.type = INPUT_MOUSE
    inp.mi = MOUSEINPUT(dx, dy, data & 0xFFFFFFFF, flags, 0, FORMATION_TAG)
    return inp


def send_click(x: int, y: int, button: str = "left", count: int = 1) -> None:
    vx, vy, vw, vh = virtual_screen()
    nx = int((x - vx) * 65535 / max(vw - 1, 1))
    ny = int((y - vy) * 65535 / max(vh - 1, 1))
    down, up = (MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP) if button == "right" else (MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP)
    inputs = [_mouse(MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK, nx, ny)]
    for _ in range(count):
        inputs += [_mouse(down), _mouse(up)]
    _dispatch(inputs)


def send_wheel(x: int, y: int, notches: int) -> None:
    vx, vy, vw, vh = virtual_screen()
    nx = int((x - vx) * 65535 / max(vw - 1, 1))
    ny = int((y - vy) * 65535 / max(vh - 1, 1))
    _dispatch([_mouse(MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK, nx, ny), _mouse(MOUSEEVENTF_WHEEL, data=notches * 120)])


def cursor_pos() -> tuple[int, int]:
    pt = wt.POINT()
    user32.GetCursorPos(ctypes.byref(pt))
    return pt.x, pt.y


class LASTINPUTINFO(ctypes.Structure):
    _fields_ = [("cbSize", wt.UINT), ("dwTime", wt.DWORD)]


def user_idle_ms() -> int:
    info = LASTINPUTINFO()
    info.cbSize = ctypes.sizeof(LASTINPUTINFO)
    if not user32.GetLastInputInfo(ctypes.byref(info)):
        return 10_000
    return (kernel32.GetTickCount() - info.dwTime) & 0xFFFFFFFF


# ------------------------------------------------------------------ focus
def force_foreground(hwnd: int) -> bool:
    if not is_window(hwnd):
        return False
    if is_minimized(hwnd):
        user32.ShowWindow(hwnd, SW_RESTORE)
    fg = foreground()
    if fg == hwnd:
        return True
    me = kernel32.GetCurrentThreadId()
    other = thread_of(fg) if fg else 0
    attached = False
    if other and other != me:
        attached = bool(user32.AttachThreadInput(me, other, True))
    try:
        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)
    finally:
        if attached:
            user32.AttachThreadInput(me, other, False)
    if foreground() != hwnd:
        # The foreground lock gives way to a process that just sent input.
        _dispatch([_key(0x12, False), _key(0x12, True)])
        user32.SetForegroundWindow(hwnd)
    return foreground() == hwnd


class FocusBroker:
    """Lends the real keyboard and mouse to one agent at a time, politely.

    Waits for a pause in the user's own typing or mouse movement, brings the
    agent's window forward, runs the action, then puts the user's window and
    pointer back. mode "never" refuses instead.
    """

    def __init__(self, mode: str = "polite") -> None:
        self.mode = mode
        self.lock = threading.Lock()

    def run(self, hwnd: int, fn, restore: bool = True, idle_ms: int = 300):  # noqa: ANN001
        if self.mode == "never":
            from ..base import ForegroundRefused

            raise ForegroundRefused("this needs real keyboard or mouse input, and focus borrowing is off (--focus never)")
        with self.lock:
            deadline = time.time() + 4.0
            while user_idle_ms() < idle_ms and time.time() < deadline:
                time.sleep(0.04)
            prev = foreground()
            pointer = cursor_pos()
            force_foreground(hwnd)
            time.sleep(0.06)
            try:
                return fn()
            finally:
                time.sleep(0.08)
                if restore and prev and prev != hwnd and is_window(prev):
                    force_foreground(prev)
                if cursor_pos() != pointer:
                    user32.SetCursorPos(*pointer)


# ------------------------------------------------------------------ launch
def shell_open(target: str, args: str | None = None, show: int = SW_SHOWNORMAL) -> bool:
    result = shell32.ShellExecuteW(None, "open", target, args, None, show)
    return (ctypes.cast(result, ctypes.c_void_p).value or 0) > 32
