"""Run one command on one element, in the background whenever the app allows.

Order of attempts for every command:
1. UI Automation patterns (Invoke, Value, Toggle, SelectionItem, ExpandCollapse,
   Scroll ...): no focus, no pointer, works in covered windows.
2. Window messages to the control (WM_SETTEXT, CB_SETCURSEL, posted clicks):
   still in the background, for classic Win32 controls.
3. Borrowed focus: the FocusBroker waits for a pause in the user's input,
   brings the window forward for a moment, sends real input, and puts the
   user's window and pointer back. Off with --focus never.
"""

from __future__ import annotations

import re

import ctypes
import math
import threading
import time
from typing import Any, Callable

from _ctypes import COMError

from ...actions import PASSIVE as PASSIVE_VERBS, Action
from ...snapshot import Node, Snapshot
from ..base import ActionResult, ForegroundRefused
from . import office, win32
from .uia import UIA, ensure_com

# A Chromium browser (Edge, Chrome, Electron apps) takes keys only in the window that got the focus
# last: keys posted to any of its other windows are dropped. So jumpers act in Chromium windows one
# at a time: focus, keys, and the check that they all arrived. Each turn takes milliseconds; the
# jumpers still think and look in parallel.
CHROMIUM_TURN = threading.RLock()
UIA_E_ELEMENTNOTAVAILABLE = 0x80040201

MODERN_CLASSES = (
    "Chrome_WidgetWin",
    "Chrome_RenderWidgetHostHWND",
    "Windows.UI.Core.CoreWindow",
    "ApplicationFrameWindow",
    "Microsoft.UI.Content",
    "DesktopWindowXamlSource",
    "Intermediate D3D Window",
    "MozillaWindowClass",
    "HwndWrapper",
)
MODERN_FRAMEWORKS = {"XAML", "DirectUI", "Chrome", "WPF", "Gecko"}
SMALL, LARGE = 4, 3  # ScrollAmount increments
SMALL_DEC, LARGE_DEC, NO_AMOUNT = 1, 0, 2


def _signed(value: int | None) -> int:
    if value is None:
        return -1
    return value - (1 << 64) if value >= (1 << 63) else value


class Executor:
    def __init__(self, uia: UIA, focus: win32.FocusBroker) -> None:
        self.uia = uia
        self.focus = focus

    # ------------------------------------------------------------ helpers
    @staticmethod
    def ok(method: str, detail: str = "", foreground: bool = False, output: str | None = None) -> ActionResult:
        return ActionResult(True, detail or method, method=method, foreground=foreground, output=output)

    @staticmethod
    def fail(detail: str) -> ActionResult:
        return ActionResult(False, detail)

    def _call(self, fn: Callable[[], Any], timeout: float = 2.5) -> str:
        """Run a UIA call that may block (an app opening a modal dialog) with a time limit."""
        box: list[Any] = []

        def target() -> None:
            ensure_com()
            try:
                fn()
                box.append("ok")
            except (COMError, OSError, ValueError) as exc:
                box.append(exc)

        thread = threading.Thread(target=target, daemon=True)
        thread.start()
        thread.join(timeout)
        if not box:
            return "busy"  # still running: usually a dialog opened from the click
        if box[0] == "ok":
            return "ok"
        raise box[0]

    def _try(self, el: Any, pattern: str, method: str, *args: Any) -> str | None:
        pat = self.uia.pattern(el, pattern)
        if pat is None:
            return None
        try:
            return self._call(lambda: getattr(pat, method)(*args))
        except COMError as exc:
            # The element was there a moment ago (its pattern answered) and vanished during the call:
            # pressing it changed the page (a list row that opens a view). The press happened.
            code = getattr(exc, "hresult", None) or (exc.args[0] if exc.args else None)
            if code in (UIA_E_ELEMENTNOTAVAILABLE, UIA_E_ELEMENTNOTAVAILABLE - (1 << 32)) and method in {"Invoke", "Toggle", "Select"}:
                return "gone"
            return None
        except (OSError, ValueError):
            return None

    @staticmethod
    def _edit_like(node: Node) -> bool:
        cls = node.class_name.lower()
        return "edit" in cls or "richedit" in cls

    @staticmethod
    def _win32_text(node: Node, text: str) -> str:
        if node.framework in {"Win32", "WinForm"} or "edit" in node.class_name.lower():
            return text.replace("\r\n", "\n").replace("\n", "\r\n")
        return text

    def _postable(self, target: int, node: Node | None) -> bool:
        if node is not None and node.framework in MODERN_FRAMEWORKS:
            return False
        cls = win32.class_name(target)
        return not any(cls.startswith(m) for m in MODERN_CLASSES)

    def _post_mouse(self, x: int, y: int, window: int, node: Node | None, button: str = "left", count: int = 1) -> bool:
        target = node.native if node is not None and node.native else win32.deepest_child_at(window, x, y)
        if not target or not self._postable(target, node):
            return False
        cx, cy = win32.to_client(target, x, y)
        lp = win32.make_lparam(cx, cy)
        if button == "right":
            win32.post(target, win32.WM_RBUTTONDOWN, win32.MK_RBUTTON, lp)
            win32.post(target, win32.WM_RBUTTONUP, 0, lp)
            return True
        for i in range(count):
            win32.post(target, win32.WM_LBUTTONDBLCLK if i == 1 else win32.WM_LBUTTONDOWN, win32.MK_LBUTTON, lp)
            win32.post(target, win32.WM_LBUTTONUP, 0, lp)
        return True

    def _fg_click(self, x: int, y: int, window: int, button: str = "left", count: int = 1) -> ActionResult:
        self.focus.run(window, lambda: win32.send_click(x, y, button, count))
        return self.ok("mouse", "clicked with the real mouse (borrowed focus)", foreground=True)

    def _point(self, node: Node) -> tuple[int, int] | None:
        if node.offscreen:
            self._try(node.handle, "scrollitem", "ScrollIntoView")
            fresh = self.uia.refresh(node.handle)
            rect = UIA._rect(fresh.get("rect")) if fresh else None
            if rect:
                return (rect[0] + rect[2]) // 2, (rect[1] + rect[3]) // 2
        return node.center

    # --------------------------------------------------------------- run
    def run(self, action: Action, node: Node | None, snapshot: Snapshot, window: int) -> ActionResult:
        handler = getattr(self, f"do_{action.verb}", None)
        if handler is None:
            return self.fail(f"{action.verb} is not supported on Windows")
        needs_node = action.verb not in {"key", "click_at", "close"}
        if needs_node and node is None:
            return self.fail(f"{action.verb} needs an element number")
        started = time.perf_counter()
        target = node.window if node is not None else window
        turn = CHROMIUM_TURN if action.verb not in PASSIVE_VERBS and self._chromium_widget(target) else None
        try:
            if turn is not None:
                with turn:
                    result = handler(action, node, snapshot, window)
            else:
                result = handler(action, node, snapshot, window)
        except ForegroundRefused:
            raise
        except ValueError as exc:
            result = self.fail(str(exc))
        except (COMError, OSError) as exc:
            result = self.fail(f"the app refused: {exc}")
        result.ms = (time.perf_counter() - started) * 1000
        return result

    # ------------------------------------------------------------ verbs
    def do_click(self, a: Action, node: Node, snap: Snapshot, window: int) -> ActionResult:
        el, p = node.handle, node.patterns
        if "invoke" in p and (r := self._try(el, "invoke", "Invoke")):
            return self.ok("invoke", {"ok": "pressed", "gone": "pressed: it went away as the page changed (look at the new view)"}.get(r, "pressed (the app is busy: a dialog may have opened)"))
        if "toggle" in p and self._try(el, "toggle", "Toggle"):
            return self.ok("toggle", "toggled")
        if "select" in p and self._try(el, "select", "Select"):
            return self.ok("select", "selected")
        if "expand" in p:
            if self._try(el, "expand", "Collapse" if node.expanded else "Expand"):
                return self.ok("expand", "collapsed" if node.expanded else "expanded")
        if "legacy" in p and self._try(el, "legacy", "DoDefaultAction"):
            return self.ok("default-action", "pressed")
        point = self._point(node)
        if point is None:
            return self.fail("this element has no position on screen")
        if self._post_mouse(*point, window, node):
            return self.ok("message", "clicked (window message)")
        return self._fg_click(*point, window)

    def do_double(self, a: Action, node: Node, snap: Snapshot, window: int) -> ActionResult:
        point = self._point(node)
        if point is None:
            return self.fail("this element has no position on screen")
        if self._post_mouse(*point, window, node, count=2):
            return self.ok("message", "double-clicked (window message)")
        return self._fg_click(*point, window, count=2)

    def do_right(self, a: Action, node: Node, snap: Snapshot, window: int) -> ActionResult:
        point = self._point(node)
        if point is None:
            return self.fail("this element has no position on screen")
        if self._post_mouse(*point, window, node, button="right"):
            return self.ok("message", "right-clicked (window message)")
        return self._fg_click(*point, window, button="right")

    def do_click_at(self, a: Action, node: Node | None, snap: Snapshot, window: int) -> ActionResult:
        x, y = int(a.x or 0), int(a.y or 0)
        left, top, right, bottom = win32.window_rect(window)
        if not (left <= x < right and top <= y < bottom):
            return self.fail("that point is outside your window")
        if self._post_mouse(x, y, window, None):
            return self.ok("message", "clicked (window message)")
        return self._fg_click(x, y, window)

    def _office(self, node: Node, snap: Snapshot) -> tuple[str, str] | None:
        """("excel", "B5") for a cell of an Excel window, ("word", "") for a Word page."""
        info = snap.window_of(node)
        process = info.process if info else ""
        if office.is_excel(process) and node.role == "dataitem":
            address = office.cell_address(node.name)
            if address:
                return "excel", address
        if office.is_word(process) and office.word_page(node.role, node.name):
            return "word", ""
        return None

    def do_type(self, a: Action, node: Node, snap: Snapshot, window: int, append: bool = False) -> ActionResult:
        text = a.text or ""
        el, p = node.handle, node.patterns
        target = self._office(node, snap)
        if target is not None:
            # UI Automation "sets" an Excel cell without changing the workbook, and
            # Word's page only takes real keys: use the app's own object model.
            app, address = target
            try:
                if app == "excel":
                    shown = office.excel_write(node.window, address, text, append)
                    return self.ok("excel", f"{address} shows {shown!r}")
                length = office.word_write(node.window, text, append)
                return self.ok("word", f"the document has {length} characters")
            except (COMError, OSError, ValueError, AttributeError) as exc:
                if app == "excel":
                    return self.fail(f"Excel did not take the value (finish any cell being edited, close dialogs): {exc}")
                # Keystrokes do not reach Word's page reliably either: say what is wrong.
                return self.fail(f"Word is not taking text right now (a dialog may be open in Word; look, or wait): {exc}")
        if not node.readonly and node.role in {"edit", "combobox"} and self._in_page(node, snap) and self._chromium_widget(node.window):
            if "\n" in text:
                from ...safety import enter_sends

                win = next((w for w in snap.windows if w.id == node.window), None)
                if enter_sends(win.process if win else "", win.title if win else "", node.name):
                    return self.fail("in this app Enter sends the message, so a new line would send it: type it as one line")
            posted = self._post_text(node, text, append)
            if posted:
                vpat = self.uia.pattern(el, "value") if "value" in p else None
                if vpat is None or self._took(vpat, text, tries=30):
                    return self.ok("keys", ("appended" if append else "typed") + " (keys posted to the page, in the background)")
                return self.fail("posted the keys, but the field does not show the text yet: look again before retrying")
        ignored = False
        if "value" in p and not node.readonly:
            pat = self.uia.pattern(el, "value")
            if pat is not None:
                try:
                    current = (pat.CurrentValue or "") if append else ""
                    self._call(lambda: pat.SetValue(self._win32_text(node, current + text)))
                    if self._took(pat, text):
                        return self.ok("value", "appended" if append else "typed")
                    # The control said yes and kept its old text: rich web editors (Notion pages,
                    # Gmail and Slack message boxes) ignore programmatic values. Use real keys.
                    ignored = True
                except (COMError, OSError, ValueError):
                    pass
        if node.native and self._edit_like(node):
            native_text = self._win32_text(node, text)
            if append:
                length = win32.send(node.native, 0x000E) or 0  # WM_GETTEXTLENGTH
                win32.send(node.native, win32.EM_SETSEL, length, length)
                if win32.send(node.native, win32.EM_REPLACESEL, 1, native_text) is not None:
                    return self.ok("message", "appended (window message)")
            elif win32.send(node.native, win32.WM_SETTEXT, 0, native_text) is not None:
                return self.ok("message", "typed (window message)")

        def keyboard() -> None:
            try:
                node.handle.SetFocus()
            except COMError:
                pass
            time.sleep(0.05)
            win32.send_chord("ctrl+end" if append else "ctrl+a")
            if not append:
                win32.send_chord("delete")
            if text:
                win32.send_text(text)

        why = "this editor ignores typed values and needs real keys" if ignored else "this needs real keys"
        try:
            self.focus.run(window, keyboard)
        except ForegroundRefused as exc:
            raise ForegroundRefused(f"{why}, and focus borrowing is off (--focus never)") from exc
        detail = "typed with the real keyboard (borrowed focus): the editor ignored the value" if ignored else "typed with the real keyboard (borrowed focus)"
        return self.ok("keyboard", detail, foreground=True)

    @staticmethod
    def _took(pat: Any, text: str, tries: int = 6) -> bool:
        """Did the control really take the text, to its last letter? Compares letters and digits
        only, so a control that formats what it gets (42000 -> 42,000) still counts."""
        letters = re.sub(r"\W+", "", text).lower()
        head, tail = letters[:40], letters[-40:]
        if not letters:
            return True
        for _ in range(tries):
            try:
                got = re.sub(r"\W+", "", pat.CurrentValue or "").lower()
            except (COMError, OSError, ValueError):
                return True  # cannot tell: trust the control
            if head in got and tail in got:
                return True
            time.sleep(0.05)
        return False

    # ------------------------------------------- Chromium: Edge, Chrome and Electron apps
    @staticmethod
    def _chromium_widget(window: int) -> int | None:
        """The window a Chromium page takes its keys from (Slack, Notion, Discord and other
        Electron apps have one too); None for other apps."""
        if not win32.class_name(window).startswith("Chrome_WidgetWin"):
            return None
        for child in win32.enum_children(window):
            if win32.class_name(child) == "Chrome_RenderWidgetHostHWND" and win32.is_visible(child):
                return child
        return None

    @staticmethod
    def _in_page(node: Node, snap: Snapshot) -> bool:
        """Inside a web page (under a document), not the browser's own address bar or menus:
        keys posted to the page's window reach only the page."""
        i, steps = node.parent, 0
        while i is not None and 0 <= i < len(snap.nodes) and steps < 400:
            parent = snap.nodes[i]
            if parent.role == "document":
                return True
            i, steps = parent.parent, steps + 1
        return False

    @staticmethod
    def _has_focus(node: Node) -> bool:
        try:
            return bool(node.handle.GetCurrentPropertyValue(30008))  # UIA_HasKeyboardFocusPropertyId
        except (COMError, OSError, ValueError, AttributeError):
            return False

    def _post_text(self, node: Node, text: str, append: bool) -> bool:
        """Type into a page in the background: focus the element, select what it holds (or go to
        its end), and post the characters to the page's window, which handles them like real
        typing, rich editors included. Returns False unless the element surely has the focus:
        in a web app, stray keys are shortcuts (in Gmail, # deletes and e archives)."""
        widget = self._chromium_widget(node.window)
        if widget is None:
            return False
        try:
            node.handle.SetFocus()
        except (COMError, OSError, ValueError, AttributeError):
            return False
        for _ in range(16):
            if self._has_focus(node):
                break
            time.sleep(0.025)
        else:
            return False
        tp = self.uia.pattern(node.handle, "text")
        if tp is None:
            return False
        try:
            rng = tp.DocumentRange
            if append:
                rng.MoveEndpointByRange(0, rng, 1)  # collapse to the end: Start <- End
            rng.Select()
        except (COMError, OSError, ValueError, AttributeError):
            return False
        for ch in text.replace("\r\n", "\n"):
            if ch == "\n":
                # a new line is a real Enter: Chromium drops a lone carriage return without its key-down
                self._post_key(widget, 0x0D, "\r")
                continue
            code = ord(ch)
            units = [code] if code < 0x10000 else [0xD800 + ((code - 0x10000) >> 10), 0xDC00 + ((code - 0x10000) & 0x3FF)]
            for unit in units:
                win32.post(widget, win32.WM_CHAR, unit, 1)
        return True

    @staticmethod
    def _post_key(widget: int, vk: int, char: str | None = None) -> None:
        """One key press posted to a page's window: key down, its character, key up."""
        scan = win32.user32.MapVirtualKeyW(vk, 0) & 0xFF
        down = 1 | (scan << 16)
        win32.post(widget, win32.WM_KEYDOWN, vk, down)
        if char is not None:
            win32.post(widget, win32.WM_CHAR, ord(char), down)
        win32.post(widget, win32.WM_KEYUP, vk, down | 0xC0000000)

    def do_append(self, a: Action, node: Node, snap: Snapshot, window: int) -> ActionResult:
        return self.do_type(a, node, snap, window, append=True)

    def do_clear(self, a: Action, node: Node, snap: Snapshot, window: int) -> ActionResult:
        return self.do_type(Action(verb="type", text=""), node, snap, window)

    def _select_item(self, item: Any) -> bool:
        for pattern, method in (("select", "Select"), ("invoke", "Invoke"), ("legacy", "DoDefaultAction")):
            if self._try(item, pattern, method):
                return True
        return False

    def _popup_item(self, window: int, option: str) -> Any:
        pid = win32.pid_of(window)
        for hwnd in win32.enum_windows():
            if hwnd == window or not win32.is_visible(hwnd) or win32.pid_of(hwnd) != pid:
                continue
            try:
                found = self.uia.find_named(self.uia.element_from_handle(hwnd), option)
            except (COMError, ValueError):
                continue
            if found:
                return found
        return None

    def do_select(self, a: Action, node: Node, snap: Snapshot, window: int) -> ActionResult:
        el, p = node.handle, node.patterns
        option = (a.text or "").strip()
        if not option:
            if "select" in p and self._try(el, "select", "Select"):
                return self.ok("select", "selected")
            return self.do_click(a, node, snap, window)
        item = self.uia.find_named(el, option)
        if item is not None and self._select_item(item):
            if node.expanded:
                self._try(el, "expand", "Collapse")
            return self.ok("select", f"picked {option!r}")
        if "expand" in p and self._try(el, "expand", "Expand"):
            time.sleep(0.25)
            item = self.uia.find_named(el, option) or self._popup_item(window, option)
            picked = item is not None and self._select_item(item)
            self._try(el, "expand", "Collapse")
            if picked:
                return self.ok("select", f"picked {option!r}")
        cls = node.class_name.lower()
        if node.native and ("combobox" in cls or "listbox" in cls):
            is_combo = "combobox" in cls
            find_exact = win32.CB_FINDSTRINGEXACT if is_combo else win32.LB_FINDSTRINGEXACT
            set_cur = win32.CB_SETCURSEL if is_combo else win32.LB_SETCURSEL
            minus_one = ctypes.c_size_t(-1).value
            index = _signed(win32.send(node.native, find_exact, minus_one, option))
            if index < 0 and is_combo:
                index = _signed(win32.send(node.native, win32.CB_FINDSTRING, minus_one, option))
            if index >= 0:
                win32.send(node.native, set_cur, index, 0)
                parent = int(win32.user32.GetParent(node.native) or 0)
                if parent:
                    ctrl_id = win32.user32.GetDlgCtrlID(node.native) & 0xFFFF
                    notify = win32.CBN_SELCHANGE if is_combo else win32.LBN_SELCHANGE
                    win32.send(parent, win32.WM_COMMAND, (notify << 16) | ctrl_id, node.native)
                return self.ok("message", f"picked {option!r} (window message)")
        if "value" in p and not node.readonly:
            pat = self.uia.pattern(el, "value")
            if pat is not None:
                try:
                    self._call(lambda: pat.SetValue(option))
                    return self.ok("value", f"set to {option!r}")
                except (COMError, OSError, ValueError):
                    pass

        def keyboard() -> None:
            try:
                el.SetFocus()
            except COMError:
                pass
            time.sleep(0.05)
            win32.send_text(option)
            win32.send_chord("enter")

        self.focus.run(window, keyboard)
        return self.ok("keyboard", f"typed {option!r} and pressed enter (borrowed focus)", foreground=True)

    def _set_toggle(self, node: Node, want_on: bool, window: int, snap: Snapshot) -> ActionResult:
        el, p = node.handle, node.patterns
        if "toggle" in p:
            pat = self.uia.pattern(el, "toggle")
            if pat is not None:
                for _ in range(3):
                    state = pat.CurrentToggleState
                    if (state == 1) == want_on:
                        return self.ok("toggle", "checked" if want_on else "unchecked")
                    self._call(pat.Toggle)
                    time.sleep(0.05)
                return self.fail("the checkbox did not change")
        if "select" in p:
            if not want_on:
                return self.fail("a radio button cannot be unchecked: select another option")
            if self._try(el, "select", "Select"):
                return self.ok("select", "selected")
        if (node.toggle == "on") == want_on:
            return self.ok("none", "already " + ("checked" if want_on else "unchecked"))
        return self.do_click(Action(verb="click"), node, snap, window)

    def do_check(self, a: Action, node: Node, snap: Snapshot, window: int) -> ActionResult:
        return self._set_toggle(node, True, window, snap)

    def do_uncheck(self, a: Action, node: Node, snap: Snapshot, window: int) -> ActionResult:
        return self._set_toggle(node, False, window, snap)

    def do_toggle(self, a: Action, node: Node, snap: Snapshot, window: int) -> ActionResult:
        if "toggle" in node.patterns and self._try(node.handle, "toggle", "Toggle"):
            return self.ok("toggle", "toggled")
        return self.do_click(a, node, snap, window)

    def do_expand(self, a: Action, node: Node, snap: Snapshot, window: int) -> ActionResult:
        if "expand" in node.patterns and self._try(node.handle, "expand", "Expand"):
            time.sleep(0.15)
            return self.ok("expand", "expanded")
        return self.do_click(a, node, snap, window)

    def do_collapse(self, a: Action, node: Node, snap: Snapshot, window: int) -> ActionResult:
        if "expand" in node.patterns and self._try(node.handle, "expand", "Collapse"):
            return self.ok("expand", "collapsed")
        return self.do_click(a, node, snap, window)

    def do_scroll(self, a: Action, node: Node, snap: Snapshot, window: int) -> ActionResult:
        direction = a.word or "down"
        n = max(1, a.number or 3)
        target = node
        while target is not None and "scroll" not in target.patterns:
            target = snap.nodes[target.parent] if target.parent >= 0 else None
        if target is not None:
            pat = self.uia.pattern(target.handle, "scroll")
            if pat is not None:
                big = n >= 4
                steps = max(1, math.ceil(n / 4)) if big else n
                inc = LARGE if big else SMALL
                dec = LARGE_DEC if big else SMALL_DEC
                horizontal = {"left": dec, "right": inc}.get(direction, NO_AMOUNT)
                vertical = {"up": dec, "down": inc}.get(direction, NO_AMOUNT)
                try:
                    for _ in range(steps):
                        pat.Scroll(horizontal, vertical)
                    return self.ok("scroll", f"scrolled {direction}")
                except COMError:
                    pass
        point = node.center
        if point is None:
            return self.fail("nothing to scroll here")
        notches = n if direction in {"up", "left"} else -n
        child = win32.deepest_child_at(window, *point)
        if direction in {"up", "down"} and self._postable(child, node):
            wparam = (notches * 120 & 0xFFFF) << 16
            win32.post(child, win32.WM_MOUSEWHEEL, wparam, win32.make_lparam(*point))
            return self.ok("message", f"scrolled {direction} (window message)")
        self.focus.run(window, lambda: win32.send_wheel(point[0], point[1], notches))
        return self.ok("mouse", f"scrolled {direction} with the real wheel (borrowed focus)", foreground=True)

    def do_reveal(self, a: Action, node: Node, snap: Snapshot, window: int) -> ActionResult:
        if self._try(node.handle, "scrollitem", "ScrollIntoView"):
            return self.ok("scrollitem", "scrolled into view")
        return self.fail("this element cannot be scrolled into view; try scroll on its list")

    def do_focus(self, a: Action, node: Node, snap: Snapshot, window: int) -> ActionResult:
        self.focus.run(window, lambda: node.handle.SetFocus())
        return self.ok("focus", "focused (borrowed focus)", foreground=True)

    def do_read(self, a: Action, node: Node, snap: Snapshot, window: int) -> ActionResult:
        el = node.handle
        text = ""
        target = self._office(node, snap)
        if target is not None:
            try:
                text = office.excel_read(node.window, target[1]) if target[0] == "excel" else office.word_read(node.window)
                return self.ok("read", f"{len(text)} characters", output=text)
            except (COMError, OSError, ValueError, AttributeError):
                text = ""
        pat = self.uia.pattern(el, "value") if "value" in node.patterns else None
        if pat is not None:
            try:
                text = pat.CurrentValue or ""
            except COMError:
                text = ""
        if not text and "text" in node.patterns:
            tp = self.uia.pattern(el, "text")
            if tp is not None:
                try:
                    text = tp.DocumentRange.GetText(200_000) or ""
                except COMError:
                    text = ""
        if not text:
            legacy = self.uia.pattern(el, "legacy")
            if legacy is not None:
                try:
                    text = legacy.CurrentValue or legacy.CurrentName or ""
                except COMError:
                    text = ""
        if not text:
            try:
                text = el.CurrentName or ""
            except COMError:
                text = node.name
        return self.ok("read", f"{len(text)} characters", output=text)

    def do_key(self, a: Action, node: Node | None, snap: Snapshot, window: int) -> ActionResult:
        keys = (a.word or "").strip().lower()
        vks = win32.parse_keys(keys)  # raises ValueError for unknown keys
        widget = self._chromium_widget(node.window) if node is not None and self._in_page(node, snap) else None
        if widget is not None and len(vks) == 1 and vks[0] not in {0x10, 0x11, 0x12, 0x5B}:
            # a key on an element of a page: focus it, make sure, then post the key to the page
            try:
                node.handle.SetFocus()
            except (COMError, OSError, ValueError, AttributeError):
                pass
            if not any(self._has_focus(node) or time.sleep(0.025) for _ in range(16)):
                return self.fail(f"could not put the focus on that element to press {keys}")
            self._post_key(widget, vks[0], {0x0D: "\r", 0x09: "\t", 0x1B: "\x1b", 0x08: "\b"}.get(vks[0]))
            time.sleep(0.12)  # the page takes it before another jumper's turn moves the focus
            return self.ok("keys", f"pressed {keys} (posted to the page, in the background)")
        if self.focus.mode == "never":
            modifiers = {0x10, 0x11, 0x12, 0x5B}
            if len(vks) == 1 and vks[0] not in modifiers:
                target = win32.focused_child(window)
                win32.post(target, win32.WM_KEYDOWN, vks[0], 1)
                win32.post(target, win32.WM_KEYUP, vks[0], 0xC0000001)
                return self.ok("message", f"pressed {keys} (window message)")
            raise ForegroundRefused(f"{keys} needs the real keyboard, and focus borrowing is off (--focus never)")

        def press() -> None:
            if node is not None:
                try:
                    node.handle.SetFocus()
                    time.sleep(0.03)
                except COMError:
                    pass
            win32.send_chord(keys)

        self.focus.run(window, press)
        return self.ok("keyboard", f"pressed {keys} (borrowed focus)", foreground=True)

    def do_close(self, a: Action, node: Node | None, snap: Snapshot, window: int) -> ActionResult:
        target = node.window if node is not None else window
        if not win32.close_window(target):
            return self.fail("could not close the window")
        time.sleep(0.3)
        return self.ok("message", "asked the window to close")
