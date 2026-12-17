"""Screenshots of one window, even when it is behind other windows (PrintWindow)."""

from __future__ import annotations

import ctypes
import io
from ctypes import wintypes as wt

from ..base import Capture
from . import win32

gdi32 = ctypes.WinDLL("gdi32")
user32 = win32.user32

gdi32.CreateCompatibleDC.argtypes = [wt.HDC]
gdi32.CreateCompatibleDC.restype = wt.HDC
gdi32.CreateCompatibleBitmap.argtypes = [wt.HDC, ctypes.c_int, ctypes.c_int]
gdi32.CreateCompatibleBitmap.restype = wt.HBITMAP
gdi32.SelectObject.argtypes = [wt.HDC, wt.HGDIOBJ]
gdi32.SelectObject.restype = wt.HGDIOBJ
gdi32.DeleteObject.argtypes = [wt.HGDIOBJ]
gdi32.DeleteDC.argtypes = [wt.HDC]
gdi32.GetDIBits.argtypes = [wt.HDC, wt.HBITMAP, wt.UINT, wt.UINT, ctypes.c_void_p, ctypes.c_void_p, wt.UINT]
user32.GetDC.argtypes = [wt.HWND]
user32.GetDC.restype = wt.HDC
user32.ReleaseDC.argtypes = [wt.HWND, wt.HDC]
user32.PrintWindow.argtypes = [wt.HWND, wt.HDC, wt.UINT]

PW_RENDERFULLCONTENT = 2
MAX_SIDE = 1280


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


def _awareness(hwnd: int) -> int:
    """0 = DPI unaware (bitmap-stretched by Windows), 1 = system, 2 = per monitor."""
    try:
        user32.GetWindowDpiAwarenessContext.argtypes = [wt.HWND]
        user32.GetWindowDpiAwarenessContext.restype = ctypes.c_void_p
        user32.GetAwarenessFromDpiAwarenessContext.argtypes = [ctypes.c_void_p]
        ctx = user32.GetWindowDpiAwarenessContext(hwnd)
        return int(user32.GetAwarenessFromDpiAwarenessContext(ctx))
    except (AttributeError, OSError):
        return 2


def _monitor_scale(hwnd: int) -> float:
    try:
        shcore = ctypes.WinDLL("shcore")
        monitor = user32.MonitorFromWindow(hwnd, 2)
        dx, dy = wt.UINT(96), wt.UINT(96)
        if shcore.GetDpiForMonitor(monitor, 0, ctypes.byref(dx), ctypes.byref(dy)) == 0:
            return dx.value / 96.0
    except (AttributeError, OSError):
        pass
    return 1.0


def grab(hwnd: int):  # noqa: ANN201 - (PIL.Image, origin, scale) or None
    """The window's own pixels (PrintWindow: works while it is covered), cropped to
    its visible frame. Returns (image, origin, scale) with screen = origin + pixel * scale."""
    from PIL import Image

    left, top, right, bottom = win32.window_rect(hwnd)
    width, height = right - left, bottom - top
    if width <= 0 or height <= 0:
        return None
    screen_dc = user32.GetDC(None)
    mem_dc = gdi32.CreateCompatibleDC(screen_dc)
    bitmap = gdi32.CreateCompatibleBitmap(screen_dc, width, height)
    old = gdi32.SelectObject(mem_dc, bitmap)
    try:
        if not user32.PrintWindow(hwnd, mem_dc, PW_RENDERFULLCONTENT):
            return None
        header = BITMAPINFOHEADER()
        header.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        header.biWidth = width
        header.biHeight = -height  # top-down rows
        header.biPlanes = 1
        header.biBitCount = 32
        buf = ctypes.create_string_buffer(width * height * 4)
        if not gdi32.GetDIBits(mem_dc, bitmap, 0, height, buf, ctypes.byref(header), 0):
            return None
    finally:
        gdi32.SelectObject(mem_dc, old)
        gdi32.DeleteObject(bitmap)
        gdi32.DeleteDC(mem_dc)
        user32.ReleaseDC(None, screen_dc)

    image = Image.frombuffer("RGB", (width, height), buf, "raw", "BGRX", 0, 1)
    origin = (left, top)
    scale = 1.0
    if _awareness(hwnd) == 0:
        # Windows stretches DPI-unaware apps; PrintWindow returns their unstretched pixels.
        factor = _monitor_scale(hwnd)
        if factor > 1.01:
            image = image.crop((0, 0, max(1, round(width / factor)), max(1, round(height / factor))))
            scale = factor
    else:
        fl, ft, fr, fb = win32.frame_rect(hwnd)
        crop = (max(0, fl - left), max(0, ft - top), min(width, fr - left), min(height, fb - top))
        if crop[2] > crop[0] and crop[3] > crop[1]:
            image = image.crop(crop)
            origin = (left + crop[0], top + crop[1])
    return image, origin, scale


def capture_window(hwnd: int) -> Capture | None:
    from PIL import Image

    grabbed = grab(hwnd)
    if grabbed is None:
        return None
    image, origin, scale = grabbed
    side = max(image.size)
    if side > MAX_SIDE:
        shrink = MAX_SIDE / side
        image = image.resize((max(1, int(image.width * shrink)), max(1, int(image.height * shrink))), Image.LANCZOS)
        scale /= shrink
    out = io.BytesIO()
    image.save(out, format="PNG")
    return Capture(png=out.getvalue(), window=hwnd, origin=origin, scale=scale, size=image.size)


def thumbnail_jpeg(hwnd: int, max_side: int = 760, quality: int = 76) -> bytes | None:
    """A small JPEG of the window for the dashboard's live view."""
    from PIL import Image

    grabbed = grab(hwnd)
    if grabbed is None:
        return None
    image = grabbed[0]
    side = max(image.size)
    if side > max_side:
        shrink = max_side / side
        image = image.resize((max(1, int(image.width * shrink)), max(1, int(image.height * shrink))), Image.BILINEAR)
    out = io.BytesIO()
    image.convert("RGB").save(out, format="JPEG", quality=quality, optimize=False)
    return out.getvalue()
