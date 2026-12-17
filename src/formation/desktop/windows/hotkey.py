"""The kill switch: press Esc twice, quickly, and every agent stops.

A low-level keyboard hook on its own thread. It only watches for Esc from a
real keyboard (injected keys, including the agents' own, are ignored) and
never blocks or changes any key.
"""

from __future__ import annotations

import ctypes
import threading
import time
from ctypes import wintypes as wt
from typing import Callable

from . import win32

WH_KEYBOARD_LL = 13
WM_KEYDOWN = 0x0100
WM_SYSKEYDOWN = 0x0104
WM_QUIT = 0x0012
VK_ESCAPE = 0x1B
LLKHF_INJECTED = 0x10


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [("vkCode", wt.DWORD), ("scanCode", wt.DWORD), ("flags", wt.DWORD), ("time", wt.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


HOOKPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int, wt.WPARAM, wt.LPARAM)
user32 = win32.user32
user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, wt.HINSTANCE, wt.DWORD]
user32.SetWindowsHookExW.restype = wt.HHOOK
user32.CallNextHookEx.argtypes = [wt.HHOOK, ctypes.c_int, wt.WPARAM, wt.LPARAM]
user32.CallNextHookEx.restype = ctypes.c_ssize_t
user32.UnhookWindowsHookEx.argtypes = [wt.HHOOK]
user32.GetMessageW.argtypes = [ctypes.POINTER(wt.MSG), wt.HWND, wt.UINT, wt.UINT]
user32.PostThreadMessageW.argtypes = [wt.DWORD, wt.UINT, wt.WPARAM, wt.LPARAM]
win32.kernel32.GetModuleHandleW.argtypes = [wt.LPCWSTR]
win32.kernel32.GetModuleHandleW.restype = wt.HMODULE


class EscEsc:
    def __init__(self, on_trigger: Callable[[], None], window_s: float = 0.6) -> None:
        self.on_trigger = on_trigger
        self.window_s = window_s
        self._last = 0.0
        self._tid = 0
        self._thread: threading.Thread | None = None
        self._proc = HOOKPROC(self._hook)

    def start(self) -> "EscEsc":
        self._thread = threading.Thread(target=self._run, name="esc-esc", daemon=True)
        self._thread.start()
        return self

    def stop(self) -> None:
        if self._tid:
            user32.PostThreadMessageW(self._tid, WM_QUIT, 0, 0)

    def _hook(self, code: int, wparam: int, lparam: int) -> int:
        if code == 0 and wparam in (WM_KEYDOWN, WM_SYSKEYDOWN):
            info = ctypes.cast(lparam, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
            if info.vkCode == VK_ESCAPE and not info.flags & LLKHF_INJECTED:
                now = time.monotonic()
                if now - self._last <= self.window_s:
                    self._last = 0.0
                    threading.Thread(target=self.on_trigger, daemon=True).start()
                else:
                    self._last = now
        return user32.CallNextHookEx(None, code, wparam, lparam)

    def _run(self) -> None:
        self._tid = win32.kernel32.GetCurrentThreadId()
        hook = user32.SetWindowsHookExW(WH_KEYBOARD_LL, self._proc, win32.kernel32.GetModuleHandleW(None), 0)
        if not hook:
            return
        msg = wt.MSG()
        try:
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                pass
        finally:
            user32.UnhookWindowsHookEx(hook)


# ------------------------------------------------------------------ summon
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_NOREPEAT = 0x4000
VK_SPACE = 0x20
WM_HOTKEY = 0x0312
user32.RegisterHotKey.argtypes = [wt.HWND, ctypes.c_int, wt.UINT, wt.UINT]
user32.RegisterHotKey.restype = wt.BOOL
user32.UnregisterHotKey.argtypes = [wt.HWND, ctypes.c_int]


class Summon:
    """Ctrl+Alt+Space from any app brings Formation forward.

    Registered with Windows (RegisterHotKey), so the keys reach Formation only:
    nothing is hooked or swallowed, and if another app already owns the
    combination, registering fails and `ok` says so.
    """

    label = "Ctrl+Alt+Space"

    def __init__(self, on_trigger: Callable[[], None], mods: int = MOD_CONTROL | MOD_ALT, vk: int = VK_SPACE) -> None:
        self.on_trigger = on_trigger
        self.mods, self.vk = mods, vk
        self.ok: bool | None = None
        self._ready = threading.Event()
        self._tid = 0
        self._thread: threading.Thread | None = None

    def start(self, wait: float = 1.0) -> "Summon":
        self._thread = threading.Thread(target=self._run, name="summon", daemon=True)
        self._thread.start()
        self._ready.wait(wait)
        return self

    def stop(self) -> None:
        if self._tid:
            user32.PostThreadMessageW(self._tid, WM_QUIT, 0, 0)

    def _run(self) -> None:
        self._tid = win32.kernel32.GetCurrentThreadId()
        self.ok = bool(user32.RegisterHotKey(None, 1, self.mods | MOD_NOREPEAT, self.vk))
        self._ready.set()
        if not self.ok:
            return
        msg = wt.MSG()
        try:
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                if msg.message == WM_HOTKEY:
                    threading.Thread(target=self.on_trigger, daemon=True).start()
        finally:
            user32.UnregisterHotKey(None, 1)


def bring_forward(title: str) -> bool:
    """Bring the visible top-level window with exactly this title to the front."""
    for hwnd in win32.enum_windows():
        if win32.title(hwnd) == title and win32.is_visible(hwnd):
            return win32.force_foreground(hwnd)
    return False
