"""The Windows desktop: UI Automation for eyes and hands, Win32 for windows."""

from __future__ import annotations

import math
import threading
import time
from typing import Callable

from ...actions import Action
from ...snapshot import Node, Snapshot, WindowInfo
from ..base import ActionResult, Capture, Desktop
from . import apps, win32
from .capture import capture_window, thumbnail_jpeg
from .executor import Executor
from .uia import UIA, UIAError

POPUP_CLASSES = {"#32768", "#32770", "ComboLBox", "DropDown", "Net UI Tool Window"}


def grid(n: int, x: int, y: int, width: int, height: int) -> list[tuple[int, int, int, int]]:
    """Tiles for n windows: the column count that keeps tiles widest without
    getting too flat; a short last row stretches to the full width."""
    if n <= 0:
        return []
    best, best_cols = -1.0, 1
    for cols in range(1, n + 1):
        rows = math.ceil(n / cols)
        score = min(width / cols, height / rows * 1.4)
        if score > best + 1e-6:
            best, best_cols = score, cols
    cols = best_cols
    rows = math.ceil(n / cols)
    tiles = []
    for i in range(n):
        r, c = divmod(i, cols)
        in_row = cols if r < rows - 1 else n - cols * (rows - 1)
        w = width // in_row
        h = height // rows
        tiles.append((x + c * w, y + r * h, w if c < in_row - 1 else width - c * w, h if r < rows - 1 else height - r * h))
    return tiles


class WindowsDesktop(Desktop):
    name = "windows"

    def __init__(self, focus: str = "polite") -> None:
        win32.set_dpi_aware()
        self.uia = UIA.get()
        self.focus = win32.FocusBroker(focus)
        self.executor = Executor(self.uia, self.focus)
        self.user_window = 0

    # ------------------------------------------------------------ windows
    def _info(self, hwnd: int) -> WindowInfo:
        pid, exe = win32.app_process(hwnd)
        return WindowInfo(
            id=hwnd,
            title=win32.title(hwnd),
            process=exe,
            pid=pid,
            rect=win32.frame_rect(hwnd),
            minimized=win32.is_minimized(hwnd),
            foreground=hwnd == win32.foreground(),
            class_name=win32.class_name(hwnd),
        )

    def list_windows(self) -> list[WindowInfo]:
        return [self._info(h) for h in win32.enum_windows() if win32.is_app_window(h)]

    def window_info(self, window: int) -> WindowInfo | None:
        if not win32.is_window(window) or not win32.is_visible(window):
            return None
        return self._info(window)

    def related(self, windows: list[int]) -> list[int]:
        owned = set(windows)
        pids = {win32.pid_of(w) for w in windows}
        out = list(windows)
        for hwnd in win32.enum_windows():
            if hwnd in owned or not win32.is_visible(hwnd) or win32.is_cloaked(hwnd):
                continue
            if win32.owner(hwnd) in owned or win32.root_owner(hwnd) in owned:
                out.append(hwnd)
            elif win32.pid_of(hwnd) in pids and win32.class_name(hwnd) in POPUP_CLASSES:
                out.append(hwnd)
        return out

    # ----------------------------------------------------------- snapshot
    def snapshot(self, windows: list[int]) -> Snapshot:
        started = time.perf_counter()
        infos: list[WindowInfo] = []
        nodes: list[Node] = []
        truncated = False
        for hwnd in windows:
            info = self.window_info(hwnd)
            if info is None:
                continue
            infos.append(info)
            try:
                tree, cut = self.uia.tree(hwnd, info.title)
            except UIAError:
                tree, cut = [Node(role="window", name=info.title, window=hwnd)], False
            truncated = truncated or cut
            offset = len(nodes)
            for node in tree:
                if node.parent >= 0:
                    node.parent += offset
                nodes.append(node)
        return Snapshot(infos, nodes, ms=(time.perf_counter() - started) * 1000, truncated=truncated)

    # ------------------------------------------------------------ actions
    def execute(self, action: Action, node: Node | None, snapshot: Snapshot, window: int) -> ActionResult:
        return self.executor.run(action, node, snapshot, window)

    def launch(self, app: str, try_claim: Callable[[int], bool], timeout: float = 25.0) -> WindowInfo:
        return apps.launch(app, try_claim, timeout, give_back=self.user_window)

    def capture(self, window: int) -> Capture | None:
        try:
            return capture_window(window)
        except (OSError, ValueError):
            return None

    def thumbnail(self, window: int, max_side: int = 760) -> bytes | None:
        try:
            return thumbnail_jpeg(window, max_side) if win32.is_window(window) else None
        except (OSError, ValueError):
            return None

    def frame(self, window: int) -> tuple[int, int, int, int] | None:
        return win32.frame_rect(window) if win32.is_window(window) else None

    def close_window(self, window: int) -> None:
        if win32.is_window(window):
            win32.close_window(window)

    def show(self, window: int) -> bool:
        return win32.force_foreground(window) if win32.is_window(window) else False

    def prepare(self, window: int) -> None:
        if win32.is_minimized(window):
            win32.show_no_activate(window)
            time.sleep(0.3)

    def arrange(self, windows: list[int], avoid: str | None = None) -> None:
        live = [w for w in windows if win32.is_window(w)]
        if not live:
            return
        left, top, right, bottom = win32.work_area()
        if avoid:
            # Leave the dashboard where it is: tile in the wider space beside it.
            for hwnd in win32.enum_windows():
                if hwnd in live or win32.title(hwnd) != avoid or not win32.is_visible(hwnd) or win32.is_minimized(hwnd):
                    continue
                fl, _, fr, _ = win32.frame_rect(hwnd)
                if fr - fl < (right - left) * 0.7:
                    if fl - left >= right - fr:
                        right = max(left + 200, fl)
                    else:
                        left = min(right - 200, fr)
                break
        tiles = grid(len(live), left, top, right - left, bottom - top)
        self._place(live, tiles)
        # Some apps cannot shrink to their tile (Calculator has a minimum height) and
        # would cover the window below: move them to the bottom row, where the extra
        # height runs off the screen instead.
        last_row = max(t[1] for t in tiles)
        tall = [i for i, (hwnd, tile) in enumerate(zip(live, tiles)) if tile[1] < last_row and win32.frame_rect(hwnd)[3] > tile[1] + tile[3] + 8]
        bottom_slots = [i for i, tile in enumerate(tiles) if tile[1] == last_row and i not in tall]
        order = list(live)
        if tall and bottom_slots:
            for i in tall:
                if not bottom_slots:
                    break
                j = bottom_slots.pop(0)
                order[i], order[j] = order[j], order[i]
            self._place(order, tiles)
        # A Store app resized while still on its splash screen can keep its old
        # layout: once it has loaded, nudge it so it lays itself out again.
        uwp = [(h, t) for h, t in zip(order, tiles) if win32.class_name(h) == "ApplicationFrameWindow"]
        if uwp:
            threading.Timer(1.6, self._relayout, args=(uwp,)).start()

    def _relayout(self, windows: list[tuple[int, tuple[int, int, int, int]]]) -> None:
        for hwnd, (x, y, w, h) in windows:
            if win32.is_window(hwnd) and not win32.is_minimized(hwnd):
                self._place([hwnd], [(x, y, w - 1, h)])
                self._place([hwnd], [(x, y, w, h)])

    @staticmethod
    def _place(windows: list[int], tiles: list[tuple[int, int, int, int]]) -> None:
        for hwnd, (x, y, w, h) in zip(windows, tiles):
            if win32.is_minimized(hwnd) or win32.is_maximized(hwnd):
                win32.show_no_activate(hwnd)
            # Windows 10/11 frames carry invisible resize borders: size the
            # visible frame, so tiles meet edge to edge with no gaps.
            wl, wt, wr, wb = win32.window_rect(hwnd)
            fl, ft, fr, fb = win32.frame_rect(hwnd)
            pad_l, pad_t, pad_r, pad_b = max(0, fl - wl), max(0, ft - wt), max(0, wr - fr), max(0, wb - fb)
            win32.move_window(hwnd, x - pad_l, y - pad_t, w + pad_l + pad_r, h + pad_t + pad_b)

    def remember_user_window(self) -> None:
        fg = win32.foreground()
        if fg and win32.pid_of(fg) != win32._own_pid:
            self.user_window = fg
