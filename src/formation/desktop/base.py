"""The desktop interface the agents use. Windows implements it with UI
Automation; the fake desktop implements it in memory for tests and demos."""

from __future__ import annotations

import threading
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Callable

from ..actions import Action
from ..snapshot import Node, Snapshot, WindowInfo


class DesktopError(RuntimeError):
    pass


class ForegroundRefused(DesktopError):
    """The action needs real input focus, and focus borrowing is off."""


@dataclass
class ActionResult:
    ok: bool
    detail: str = ""
    method: str = ""  # how it was done: invoke, value, message, sendinput ...
    foreground: bool = False  # True when it borrowed the keyboard or mouse
    ms: float = 0.0
    output: str | None = None  # text returned by read
    new_window: WindowInfo | None = None


@dataclass
class Capture:
    png: bytes
    window: int
    # screenshot pixel -> screen pixel: screen = origin + pixel * scale
    origin: tuple[int, int] = (0, 0)
    scale: float = 1.0
    size: tuple[int, int] = (0, 0)


class WindowClaims:
    """Which jumper owns which window. One window, one owner."""

    def __init__(self) -> None:
        self._owner: dict[int, str] = {}
        self._lock = threading.Lock()

    def claim(self, window: int, jumper: str) -> bool:
        with self._lock:
            owner = self._owner.get(window)
            if owner is None or owner == jumper:
                self._owner[window] = jumper
                return True
            return False

    def owner(self, window: int) -> str | None:
        with self._lock:
            return self._owner.get(window)

    def release(self, window: int, jumper: str) -> None:
        with self._lock:
            if self._owner.get(window) == jumper:
                del self._owner[window]

    def transfer(self, window: int, old: str, new: str) -> bool:
        with self._lock:
            if self._owner.get(window) != old:
                return False
            self._owner[window] = new
            return True

    def release_all(self, jumper: str) -> None:
        with self._lock:
            for window in [w for w, j in self._owner.items() if j == jumper]:
                del self._owner[window]

    def claimed(self) -> set[int]:
        with self._lock:
            return set(self._owner)


class Desktop(ABC):
    name = "desktop"

    @abstractmethod
    def list_windows(self) -> list[WindowInfo]: ...

    @abstractmethod
    def window_info(self, window: int) -> WindowInfo | None: ...

    @abstractmethod
    def snapshot(self, windows: list[int]) -> Snapshot: ...

    @abstractmethod
    def execute(self, action: Action, node: Node | None, snapshot: Snapshot, window: int) -> ActionResult: ...

    @abstractmethod
    def launch(self, app: str, try_claim: Callable[[int], bool], timeout: float = 25.0) -> WindowInfo: ...

    def related(self, windows: list[int]) -> list[int]:
        """The windows plus their dialogs and popups."""
        return list(windows)

    def capture(self, window: int) -> Capture | None:
        return None

    def thumbnail(self, window: int, max_side: int = 760) -> bytes | None:
        """A small JPEG of the window for the dashboard (optional)."""
        return None

    def frame(self, window: int) -> tuple[int, int, int, int] | None:
        """The window's visible rectangle on screen right now (optional)."""
        info = self.window_info(window)
        return tuple(info.rect) if info is not None else None  # type: ignore[return-value]

    def is_alive(self, window: int) -> bool:
        return self.window_info(window) is not None

    def prepare(self, window: int) -> None:
        """Make a window workable without stealing focus (e.g. restore if minimized)."""

    def close_window(self, window: int) -> None:
        """Ask a window Formation opened to close (optional)."""

    def show(self, window: int) -> bool:
        """Bring a window to the front for the user: Show window, Take the controls (optional)."""
        return False

    def arrange(self, windows: list[int], avoid: str | None = None) -> None:
        """Tile windows side by side, beside the window titled `avoid` (optional)."""

    def remember_user_window(self) -> None:
        """Note the window the user is in, to hand focus back after launches."""

    def stop(self) -> None:
        """Release native resources."""
