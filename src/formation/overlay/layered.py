"""Per-pixel-alpha sprites on the Windows desktop.

Each sprite is a tiny layered popup window: click-through, never activated,
invisible to Alt+Tab. Its pixels come from a Pillow RGBA image pushed with
UpdateLayeredWindow, so edges are anti-aliased and glows are real alpha, not
a color key. Moving or fading a sprite only repositions what DWM already has.

A sprite can be glued to another app's window: it then sits directly above
that window in the z-order, so when you cover the agent's window with your
own, its frame and cursor are covered too.

All calls must come from the one thread that created the sprites.
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes as wt
from typing import Iterable

user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)

WS_POPUP = 0x80000000
WS_EX_LAYERED = 0x00080000
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_NOACTIVATE = 0x08000000
WS_EX_TOPMOST = 0x00000008
ULW_ALPHA = 0x00000002
SW_HIDE = 0
SW_SHOWNOACTIVATE = 4
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOACTIVATE = 0x0010
SWP_NOOWNERZORDER = 0x0200
HWND_TOP = 0
HWND_TOPMOST = -1
GW_HWNDPREV = 3
GWL_EXSTYLE = -20
PM_REMOVE = 0x0001


class POINT(ctypes.Structure):
    _fields_ = [("x", wt.LONG), ("y", wt.LONG)]


class SIZE(ctypes.Structure):
    _fields_ = [("cx", wt.LONG), ("cy", wt.LONG)]


class BLENDFUNCTION(ctypes.Structure):
    _fields_ = [
        ("BlendOp", ctypes.c_ubyte),
        ("BlendFlags", ctypes.c_ubyte),
        ("SourceConstantAlpha", ctypes.c_ubyte),
        ("AlphaFormat", ctypes.c_ubyte),
    ]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wt.DWORD),
        ("biWidth", wt.LONG),
        ("biHeight", wt.LONG),
        ("biPlanes", wt.WORD),
        ("biBitCount", wt.WORD),
        ("biCompression", wt.DWORD),
        ("biSizeImage", wt.DWORD),
        ("biXPelsPerMeter", wt.LONG),
        ("biYPelsPerMeter", wt.LONG),
        ("biClrUsed", wt.DWORD),
        ("biClrImportant", wt.DWORD),
    ]


class WNDCLASSEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wt.UINT),
        ("style", wt.UINT),
        ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wt.HINSTANCE),
        ("hIcon", wt.HICON),
        ("hCursor", wt.HANDLE),
        ("hbrBackground", wt.HBRUSH),
        ("lpszMenuName", wt.LPCWSTR),
        ("lpszClassName", wt.LPCWSTR),
        ("hIconSm", wt.HICON),
    ]


class MSG(ctypes.Structure):
    _fields_ = [
        ("hwnd", wt.HWND),
        ("message", wt.UINT),
        ("wParam", wt.WPARAM),
        ("lParam", wt.LPARAM),
        ("time", wt.DWORD),
        ("pt", POINT),
        ("lPrivate", wt.DWORD),
    ]


user32.DefWindowProcW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
user32.DefWindowProcW.restype = LRESULT
user32.RegisterClassExW.argtypes = [ctypes.POINTER(WNDCLASSEXW)]
user32.RegisterClassExW.restype = wt.ATOM
user32.CreateWindowExW.argtypes = [
    wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    wt.HWND, wt.HMENU, wt.HINSTANCE, wt.LPVOID,
]
user32.CreateWindowExW.restype = wt.HWND
user32.DestroyWindow.argtypes = [wt.HWND]
user32.ShowWindow.argtypes = [wt.HWND, ctypes.c_int]
user32.UpdateLayeredWindow.argtypes = [
    wt.HWND, wt.HDC, ctypes.POINTER(POINT), ctypes.POINTER(SIZE), wt.HDC, ctypes.POINTER(POINT),
    wt.COLORREF, ctypes.POINTER(BLENDFUNCTION), wt.DWORD,
]
user32.UpdateLayeredWindow.restype = wt.BOOL
user32.SetWindowPos.argtypes = [wt.HWND, wt.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.UINT]
user32.GetWindow.argtypes = [wt.HWND, wt.UINT]
user32.GetWindow.restype = wt.HWND
user32.GetWindowLongPtrW.argtypes = [wt.HWND, ctypes.c_int]
user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
user32.PeekMessageW.argtypes = [ctypes.POINTER(MSG), wt.HWND, wt.UINT, wt.UINT, wt.UINT]
user32.TranslateMessage.argtypes = [ctypes.POINTER(MSG)]
user32.DispatchMessageW.argtypes = [ctypes.POINTER(MSG)]
user32.DispatchMessageW.restype = LRESULT
gdi32.CreateCompatibleDC.argtypes = [wt.HDC]
gdi32.CreateCompatibleDC.restype = wt.HDC
gdi32.CreateDIBSection.argtypes = [wt.HDC, ctypes.c_void_p, wt.UINT, ctypes.POINTER(ctypes.c_void_p), wt.HANDLE, wt.DWORD]
gdi32.CreateDIBSection.restype = wt.HBITMAP
gdi32.SelectObject.argtypes = [wt.HDC, wt.HGDIOBJ]
gdi32.SelectObject.restype = wt.HGDIOBJ
gdi32.DeleteObject.argtypes = [wt.HGDIOBJ]
gdi32.DeleteDC.argtypes = [wt.HDC]
kernel32.GetModuleHandleW.argtypes = [wt.LPCWSTR]
kernel32.GetModuleHandleW.restype = wt.HMODULE

_CLASS = "FormationSprite"
_registered = False


@WNDPROC
def _wndproc(hwnd: int, msg: int, wparam: int, lparam: int) -> int:
    return user32.DefWindowProcW(hwnd, msg, wparam, lparam)


def _register() -> None:
    global _registered
    if _registered:
        return
    wc = WNDCLASSEXW()
    wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
    wc.lpfnWndProc = _wndproc
    wc.hInstance = kernel32.GetModuleHandleW(None)
    wc.lpszClassName = _CLASS
    user32.RegisterClassExW(ctypes.byref(wc))  # fails harmlessly if already registered
    _registered = True


def pump() -> None:
    """Handle pending messages for this thread's sprites (keeps them responsive)."""
    msg = MSG()
    while user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, PM_REMOVE):
        user32.TranslateMessage(ctypes.byref(msg))
        user32.DispatchMessageW(ctypes.byref(msg))


def is_topmost(hwnd: int) -> bool:
    return bool(user32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE) & WS_EX_TOPMOST)


class Sprite:
    """One layered window showing one RGBA image."""

    def __init__(self, topmost: bool = True) -> None:
        _register()
        ex = WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE
        if topmost:
            ex |= WS_EX_TOPMOST
        self.hwnd = user32.CreateWindowExW(ex, _CLASS, "Formation", WS_POPUP, 0, 0, 1, 1, None, None, kernel32.GetModuleHandleW(None), None)
        if not self.hwnd:
            raise OSError(ctypes.get_last_error(), "could not create an overlay window")
        self.topmost = topmost
        self.dc = gdi32.CreateCompatibleDC(None)
        self.bitmap = None
        self.bits = ctypes.c_void_p()
        self.size = (0, 0)
        self.x, self.y = 0, 0
        self.alpha = 255
        self.visible = False
        self.has_image = False
        self.key: object = None  # what the current image shows; callers skip re-renders

    # ----------------------------------------------------------- content
    def set_image(self, image, x: int | None = None, y: int | None = None) -> None:  # noqa: ANN001 - PIL.Image
        if image.mode != "RGBA":
            image = image.convert("RGBA")
        w, h = image.size
        if (w, h) != self.size:
            self._allocate(w, h)
        data = image.tobytes("raw", "BGRa")  # premultiplied BGRA, what UpdateLayeredWindow wants
        ctypes.memmove(self.bits, data, len(data))
        if x is not None and y is not None:
            self.x, self.y = int(x), int(y)
        self.has_image = True
        self._update(source=True)

    def _allocate(self, w: int, h: int) -> None:
        header = BITMAPINFOHEADER()
        header.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        header.biWidth = w
        header.biHeight = -h  # top-down rows
        header.biPlanes = 1
        header.biBitCount = 32
        bits = ctypes.c_void_p()
        bitmap = gdi32.CreateDIBSection(self.dc, ctypes.byref(header), 0, ctypes.byref(bits), None, 0)
        if not bitmap:
            raise OSError(ctypes.get_last_error(), "could not allocate overlay pixels")
        gdi32.SelectObject(self.dc, bitmap)
        if self.bitmap:
            gdi32.DeleteObject(self.bitmap)
        self.bitmap, self.bits, self.size = bitmap, bits, (w, h)

    def _update(self, source: bool) -> None:
        blend = BLENDFUNCTION(0, 0, max(0, min(255, int(self.alpha))), 1)
        pos = POINT(self.x, self.y)
        if source:
            size = SIZE(*self.size)
            src = POINT(0, 0)
            user32.UpdateLayeredWindow(self.hwnd, None, ctypes.byref(pos), ctypes.byref(size), self.dc, ctypes.byref(src), 0, ctypes.byref(blend), ULW_ALPHA)
        else:
            user32.UpdateLayeredWindow(self.hwnd, None, ctypes.byref(pos), None, None, None, 0, ctypes.byref(blend), ULW_ALPHA)

    # ------------------------------------------------------------ placing
    def move(self, x: float, y: float) -> None:
        x, y = int(round(x)), int(round(y))
        if (x, y) != (self.x, self.y) and self.has_image:
            self.x, self.y = x, y
            self._update(source=False)

    def fade(self, alpha: float) -> None:
        alpha = max(0, min(255, int(alpha)))
        if alpha != self.alpha:
            self.alpha = alpha
            if self.has_image:
                self._update(source=False)

    def show(self) -> None:
        if not self.visible and self.has_image:
            user32.ShowWindow(self.hwnd, SW_SHOWNOACTIVATE)
            self.visible = True

    def hide(self) -> None:
        if self.visible:
            user32.ShowWindow(self.hwnd, SW_HIDE)
            self.visible = False

    def raise_topmost(self) -> None:
        user32.SetWindowPos(self.hwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)

    def destroy(self) -> None:
        if self.hwnd:
            user32.DestroyWindow(self.hwnd)
            self.hwnd = 0
        if self.bitmap:
            gdi32.DeleteObject(self.bitmap)
            self.bitmap = None
        if self.dc:
            gdi32.DeleteDC(self.dc)
            self.dc = None


def glue(target: int, sprites: Iterable[Sprite], ours: set[int]) -> None:
    """Keep sprites directly above target in the z-order, below everything
    that is above target. `ours` holds every overlay hwnd, so a stack of our
    own sprites right above target counts as already in place."""
    run: set[int] = set()
    above = user32.GetWindow(target, GW_HWNDPREV) or 0
    guard = 0
    while above and above in ours and guard < 200:
        run.add(above)
        above = user32.GetWindow(above, GW_HWNDPREV) or 0
        guard += 1
    for sprite in sprites:
        if not sprite.visible or sprite.hwnd in run:
            continue
        if not above or (is_topmost(above) and not is_topmost(target)):
            after = HWND_TOP
        else:
            after = above
        user32.SetWindowPos(sprite.hwnd, after, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_NOOWNERZORDER)
        run.add(sprite.hwnd)
