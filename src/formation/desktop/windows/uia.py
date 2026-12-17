"""UI Automation client (comtypes), built for speed and for many threads.

One cached request fetches a window's whole control tree, with every property
the agents need, in a single cross-process call (20-100 ms for a typical app).
The client lives in the multithreaded apartment, so every jumper thread can
use it at the same time.
"""

from __future__ import annotations

import sys
import threading
import time
from typing import Any

if "comtypes" not in sys.modules:
    sys.coinit_flags = 0  # COINIT_MULTITHREADED for the importing thread

import comtypes  # noqa: E402
import comtypes.client  # noqa: E402
from _ctypes import COMError  # noqa: E402

from ...snapshot import Node  # noqa: E402

ROLES = {
    50000: "button",
    50001: "calendar",
    50002: "checkbox",
    50003: "combobox",
    50004: "edit",
    50005: "link",
    50006: "image",
    50007: "listitem",
    50008: "list",
    50009: "menu",
    50010: "menubar",
    50011: "menuitem",
    50012: "progressbar",
    50013: "radio",
    50014: "scrollbar",
    50015: "slider",
    50016: "spinner",
    50017: "statusbar",
    50018: "tab",
    50019: "tabitem",
    50020: "text",
    50021: "toolbar",
    50022: "tooltip",
    50023: "tree",
    50024: "treeitem",
    50025: "custom",
    50026: "group",
    50027: "thumb",
    50028: "datagrid",
    50029: "dataitem",
    50030: "document",
    50031: "splitbutton",
    50032: "window",
    50033: "pane",
    50034: "header",
    50035: "headeritem",
    50036: "table",
    50037: "titlebar",
    50038: "separator",
    50039: "semanticzoom",
    50040: "appbar",
}

_local = threading.local()


def ensure_com() -> None:
    if getattr(_local, "ready", False):
        return
    try:
        comtypes.CoInitializeEx(comtypes.COINIT_MULTITHREADED)
    except OSError:
        pass  # already initialized in this thread
    _local.ready = True


class UIAError(RuntimeError):
    pass


class UIA:
    _instance: "UIA | None" = None
    _lock = threading.Lock()

    @classmethod
    def get(cls) -> "UIA":
        ensure_com()
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    cls._instance = cls()
        return cls._instance

    def __init__(self) -> None:
        ensure_com()
        self.m = comtypes.client.GetModule("UIAutomationCore.dll")
        m = self.m
        try:
            self.auto = comtypes.client.CreateObject(m.CUIAutomation8, interface=m.IUIAutomation2)
            self.auto.ConnectionTimeout = 3000
            self.auto.TransactionTimeout = 8000
        except (COMError, OSError, AttributeError):
            self.auto = comtypes.client.CreateObject(m.CUIAutomation, interface=m.IUIAutomation)
        self.props: list[tuple[str, int]] = [
            ("name", m.UIA_NamePropertyId),
            ("type", m.UIA_ControlTypePropertyId),
            ("aid", m.UIA_AutomationIdPropertyId),
            ("cls", m.UIA_ClassNamePropertyId),
            ("rect", m.UIA_BoundingRectanglePropertyId),
            ("enabled", m.UIA_IsEnabledPropertyId),
            ("offscreen", m.UIA_IsOffscreenPropertyId),
            ("focus", m.UIA_HasKeyboardFocusPropertyId),
            ("password", m.UIA_IsPasswordPropertyId),
            ("hwnd", m.UIA_NativeWindowHandlePropertyId),
            ("framework", m.UIA_FrameworkIdPropertyId),
            ("p_invoke", m.UIA_IsInvokePatternAvailablePropertyId),
            ("p_value", m.UIA_IsValuePatternAvailablePropertyId),
            ("p_toggle", m.UIA_IsTogglePatternAvailablePropertyId),
            ("p_select", m.UIA_IsSelectionItemPatternAvailablePropertyId),
            ("p_expand", m.UIA_IsExpandCollapsePatternAvailablePropertyId),
            ("p_scroll", m.UIA_IsScrollPatternAvailablePropertyId),
            ("p_scrollitem", m.UIA_IsScrollItemPatternAvailablePropertyId),
            ("p_range", m.UIA_IsRangeValuePatternAvailablePropertyId),
            ("p_text", m.UIA_IsTextPatternAvailablePropertyId),
            ("p_legacy", m.UIA_IsLegacyIAccessiblePatternAvailablePropertyId),
            ("value", m.UIA_ValueValuePropertyId),
            ("readonly", m.UIA_ValueIsReadOnlyPropertyId),
            ("toggle", m.UIA_ToggleToggleStatePropertyId),
            ("expand", m.UIA_ExpandCollapseExpandCollapseStatePropertyId),
            ("selected", m.UIA_SelectionItemIsSelectedPropertyId),
            ("range", m.UIA_RangeValueValuePropertyId),
            ("default_action", m.UIA_LegacyIAccessibleDefaultActionPropertyId),
        ]
        self.cache = self._request(m.TreeScope_Subtree)
        self.cache_one = self._request(m.TreeScope_Element)

    def _request(self, scope: int) -> Any:
        req = self.auto.CreateCacheRequest()
        for _, pid in self.props:
            req.AddProperty(pid)
        req.TreeScope = scope
        req.TreeFilter = self.auto.ControlViewCondition
        req.AutomationElementMode = self.m.AutomationElementMode_Full
        return req

    # ------------------------------------------------------------ reading
    @staticmethod
    def _clean(value: Any) -> Any:
        if value is None or isinstance(value, (str, bool, int, float, tuple, list)):
            return value
        return None  # UIA's "not supported" sentinel and other COM objects

    def _values(self, el: Any) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for key, pid in self.props:
            try:
                out[key] = self._clean(el.GetCachedPropertyValue(pid))
            except (COMError, OSError, ValueError):
                out[key] = None
        return out

    @staticmethod
    def _rect(raw: Any) -> tuple[int, int, int, int] | None:
        if not raw or len(raw) != 4:
            return None
        left, top, width, height = (float(v) for v in raw)
        if width <= 0 or height <= 0:
            return None
        return int(left), int(top), int(left + width), int(top + height)

    def to_node(self, el: Any, values: dict[str, Any], depth: int, parent: int, window: int, root_title: str) -> Node:
        ctype = values.get("type") or 0
        role = ROLES.get(int(ctype), "custom") if isinstance(ctype, int) else "custom"
        name = (values.get("name") or "").strip()
        aid = (values.get("aid") or "").strip()
        if aid.lower() == "titlebar" or (values.get("cls") or "") == "TitleBar":
            role = "titlebar"  # UWP and WinUI title bars report themselves as windows or panes
        elif role == "window" and depth > 0:
            role = "dialog" if name and name != root_title else "pane"
        patterns = set()
        for key, label in (
            ("p_invoke", "invoke"),
            ("p_value", "value"),
            ("p_toggle", "toggle"),
            ("p_select", "select"),
            ("p_expand", "expand"),
            ("p_scroll", "scroll"),
            ("p_scrollitem", "scrollitem"),
            ("p_range", "range"),
            ("p_text", "text"),
        ):
            if values.get(key):
                patterns.add(label)
        if values.get("p_legacy") and (values.get("default_action") or "").strip():
            patterns.add("legacy")
        value: str | None = None
        if "value" in patterns:
            raw_value = values.get("value")
            value = raw_value if isinstance(raw_value, str) else None
        elif "range" in patterns and isinstance(values.get("range"), (int, float)):
            value = f"{values['range']:g}"
        toggle = None
        if "toggle" in patterns and isinstance(values.get("toggle"), int):
            toggle = {0: "off", 1: "on", 2: "mixed"}.get(values["toggle"])
        expanded = None
        if "expand" in patterns and isinstance(values.get("expand"), int) and values["expand"] != 3:
            expanded = values["expand"] in (1, 2)
        selected = bool(values.get("selected")) if "select" in patterns else None
        hwnd = values.get("hwnd")
        return Node(
            role=role,
            name=name,
            value=value,
            automation_id=(values.get("aid") or "").strip(),
            class_name=values.get("cls") or "",
            rect=self._rect(values.get("rect")),
            enabled=values.get("enabled") is not False,
            offscreen=bool(values.get("offscreen")),
            focused=bool(values.get("focus")),
            password=bool(values.get("password")),
            readonly=bool(values.get("readonly")) if "value" in patterns else False,
            patterns=frozenset(patterns),
            toggle=toggle,
            expanded=expanded,
            selected=selected or None,
            depth=depth,
            parent=parent,
            window=window,
            native=int(hwnd) if isinstance(hwnd, int) else 0,
            framework=values.get("framework") or "",
            handle=el,
        )

    def tree(self, hwnd: int, root_title: str, budget: int = 3000) -> tuple[list[Node], bool]:
        """All control elements of one top-level window, in tree order."""
        ensure_com()
        try:
            root = self.auto.ElementFromHandle(hwnd)
            cached = root.BuildUpdatedCache(self.cache)
        except (COMError, OSError, ValueError) as exc:
            raise UIAError(f"cannot read window {hwnd}: {exc}") from None
        nodes: list[Node] = []
        stack: list[tuple[Any, int, int]] = [(cached, 0, -1)]
        truncated = False
        while stack:
            el, depth, parent = stack.pop()
            if len(nodes) >= budget:
                truncated = True
                break
            values = self._values(el)
            node = self.to_node(el, values, depth, parent, hwnd, root_title)
            node.index = len(nodes)
            nodes.append(node)
            if node.role in {"titlebar", "scrollbar"}:
                continue
            try:
                kids = el.GetCachedChildren()
            except (COMError, ValueError):
                kids = None
            if kids:
                children = [kids.GetElement(i) for i in range(kids.Length)]
                for child in reversed(children):
                    stack.append((child, depth + 1, node.index))
        return nodes, truncated

    def refresh(self, el: Any) -> dict[str, Any]:
        """Fresh values for one element (live state after an action)."""
        ensure_com()
        try:
            return self._values(el.BuildUpdatedCache(self.cache_one))
        except (COMError, ValueError):
            return {}

    # ----------------------------------------------------------- patterns
    def pattern(self, el: Any, name: str) -> Any:
        """A live pattern interface, or None when the element lacks it."""
        ensure_com()
        m = self.m
        table = {
            "invoke": (m.UIA_InvokePatternId, m.IUIAutomationInvokePattern),
            "value": (m.UIA_ValuePatternId, m.IUIAutomationValuePattern),
            "toggle": (m.UIA_TogglePatternId, m.IUIAutomationTogglePattern),
            "select": (m.UIA_SelectionItemPatternId, m.IUIAutomationSelectionItemPattern),
            "expand": (m.UIA_ExpandCollapsePatternId, m.IUIAutomationExpandCollapsePattern),
            "scroll": (m.UIA_ScrollPatternId, m.IUIAutomationScrollPattern),
            "scrollitem": (m.UIA_ScrollItemPatternId, m.IUIAutomationScrollItemPattern),
            "range": (m.UIA_RangeValuePatternId, m.IUIAutomationRangeValuePattern),
            "text": (m.UIA_TextPatternId, m.IUIAutomationTextPattern),
            "legacy": (m.UIA_LegacyIAccessiblePatternId, m.IUIAutomationLegacyIAccessiblePattern),
        }
        pid, iface = table[name]
        try:
            unknown = el.GetCurrentPattern(pid)
            if not unknown:
                return None
            return unknown.QueryInterface(iface)
        except (COMError, ValueError, OSError):
            return None

    def find_named(self, el: Any, name: str, scope: str = "descendants") -> Any:
        """First descendant whose name matches (exact, then case-insensitive contains)."""
        ensure_com()
        m = self.m
        tree_scope = m.TreeScope_Descendants if scope == "descendants" else m.TreeScope_Children
        try:
            found = el.FindFirst(tree_scope, self.auto.CreatePropertyCondition(m.UIA_NamePropertyId, name))
            if found:
                return found
            everything = el.FindAll(tree_scope, self.auto.ControlViewCondition)
        except (COMError, ValueError):
            return None
        wanted = name.strip().lower()
        best = None
        for i in range(everything.Length if everything else 0):
            item = everything.GetElement(i)
            try:
                item_name = (item.CurrentName or "").strip().lower()
            except COMError:
                continue
            if item_name == wanted:
                return item
            if best is None and wanted and wanted in item_name:
                best = item
        return best

    def element_from_handle(self, hwnd: int) -> Any:
        ensure_com()
        return self.auto.ElementFromHandle(hwnd)

    def wait_ready(self, hwnd: int, title: str, timeout: float = 6.0) -> int:
        """Wait until a new window has content (UWP apps paint their tree late)."""
        deadline = time.time() + timeout
        count = 0
        while time.time() < deadline:
            try:
                nodes, _ = self.tree(hwnd, title, budget=400)
            except UIAError:
                nodes = []
            count = sum(1 for n in nodes if n.actionable() and n.role not in {"titlebar"})
            if count >= 3:
                return count
            time.sleep(0.25)
        return count
