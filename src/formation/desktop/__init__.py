"""Pick the desktop backend for this machine."""

from __future__ import annotations

import sys

from .base import ActionResult, Capture, Desktop, DesktopError, ForegroundRefused, WindowClaims


def get_desktop(kind: str = "auto", focus: str = "polite") -> Desktop:
    if kind == "fake":
        from .fake import FakeDesktop

        return FakeDesktop()
    if sys.platform == "win32":
        from .windows import WindowsDesktop

        return WindowsDesktop(focus=focus)
    raise DesktopError(
        "Formation drives Windows desktops today (UI Automation). On this system, use `formation demo --fake` "
        "to try it on the simulated desktop; macOS (AX) and Linux (AT-SPI) backends are on the roadmap."
    )


__all__ = ["ActionResult", "Capture", "Desktop", "DesktopError", "ForegroundRefused", "WindowClaims", "get_desktop"]
