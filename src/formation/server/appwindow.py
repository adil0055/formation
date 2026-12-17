"""Open the dashboard as its own app window (no tabs, no address bar).

Chrome and Edge can both show a page as a standalone app window (--app). A
separate browser profile keeps the window out of your everyday browsing (no
extensions, no sign-in) and lets Formation choose where it goes: docked on the
left, so the agents' windows tile beside it.

Chrome first: Edge signs every new profile in to the Microsoft account you use
on Windows and starts syncing it, so with Edge the window opens InPrivate.
"""

from __future__ import annotations

import os
import subprocess
import sys
import webbrowser
from pathlib import Path


def find_browser() -> str | None:
    if sys.platform != "win32":
        return None
    env = os.environ.get
    roots = [env("ProgramFiles(x86)"), env("ProgramFiles"), env("LOCALAPPDATA")]
    names = [r"Google\Chrome\Application\chrome.exe", r"Microsoft\Edge\Application\msedge.exe"]
    for name in names:
        for root in roots:
            if root and Path(root, name).is_file():
                return str(Path(root, name))
    try:
        import winreg

        for exe in ("chrome.exe", "msedge.exe"):
            for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
                try:
                    with winreg.OpenKey(hive, rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{exe}") as key:
                        path = winreg.QueryValue(key, None)
                        if path and Path(path).is_file():
                            return path
                except OSError:
                    continue
    except ImportError:
        pass
    return None


def dock_left() -> tuple[int, int, int, int]:
    """Where the dashboard goes, in DIPs (browser units): x, y, width, height."""
    try:
        from ..desktop.windows import win32

        win32.set_dpi_aware()
        left, top, right, bottom = win32.work_area()
        scale = max(1.0, win32.user32.GetDpiForSystem() / 96)
    except Exception:  # noqa: BLE001
        return 0, 0, 560, 900
    width_dip = (right - left) / scale
    width = int(max(480, min(620, width_dip * 0.3)))
    return int(left / scale), int(top / scale), width, int((bottom - top) / scale)


def open_app_window(url: str, profile: Path) -> subprocess.Popen | None:
    """Open url as an app window docked left; fall back to the default browser."""
    exe = find_browser()
    if exe is None:
        webbrowser.open(url)
        return None
    profile.mkdir(parents=True, exist_ok=True)
    x, y, w, h = dock_left()
    args = [
        exe,
        f"--app={url}",
        f"--user-data-dir={profile}",
        f"--window-position={x},{y}",
        f"--window-size={w},{h}",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-sync",
        "--disable-features=Translate,msEdgeSidebarV2,msHubApps,msUndersideButton",
    ]
    if Path(exe).name.lower() == "msedge.exe":
        args.insert(1, "--inprivate")  # a new Edge profile would be signed in to the Windows account
    try:
        return subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True)
    except OSError:
        webbrowser.open(url)
        return None
