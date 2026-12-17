"""What an agent sees: a compact, numbered accessibility view of its windows.

A platform backend fills a Snapshot with Nodes (one per UI element, in tree
order). `render()` turns it into the text the model reads, like a screen
reader would, and numbers every element the model can act on: `[12] button
"Save"`. A typical app window is 300-900 tokens, a fraction of a screenshot.
"""

from __future__ import annotations

import json
import re
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any

ACTIONABLE_ROLES = frozenset(
    {
        "button",
        "checkbox",
        "combobox",
        "edit",
        "link",
        "listitem",
        "menuitem",
        "radio",
        "slider",
        "spinner",
        "tabitem",
        "treeitem",
        "dataitem",
        "splitbutton",
        "document",
        "headeritem",
    }
)
INFO_ROLES = frozenset({"text", "statusbar", "progressbar", "header", "image", "tooltip"})
CONTAINER_ROLES = frozenset(
    {
        "window",
        "pane",
        "group",
        "custom",
        "list",
        "tree",
        "table",
        "datagrid",
        "menu",
        "menubar",
        "toolbar",
        "tab",
        "appbar",
        "semanticzoom",
        "calendar",
        "header",
    }
)
SKIP_SUBTREE_ROLES = frozenset({"titlebar", "scrollbar"})
# Big command areas shown as one line; find still reaches everything inside.
FOLD_NAMES = frozenset({"Lower Ribbon", "Quick Access Toolbar"})
GRID_ROLES = frozenset({"datagrid"})
SKIP_ROLES = frozenset({"thumb", "separator"})
_CELL = re.compile(r"^[A-Z]{1,3}[1-9][0-9]{0,6}$")
ACTION_PATTERNS = frozenset({"invoke", "toggle", "select", "expand", "value", "range"})
HEADING_ROLES = frozenset({"list", "tree", "table", "datagrid", "menu", "menubar", "toolbar", "tab", "group", "dialog"})

MAX_SIBLINGS = 40
SHOWN_WHEN_CAPPED = 30


ITEM_ROLES = frozenset({"listitem", "treeitem", "dataitem", "tabitem", "menuitem", "headeritem"})


def quote(text: str, limit: int = 100) -> str:
    text = str(text).replace("\r\n", "\n").replace("\r", "\n")
    text = " ".join(text.split(" ")) if "\n" in text else " ".join(text.split())
    if len(text) > limit:
        text = text[: limit - 1] + "…"
    return json.dumps(text, ensure_ascii=False)


@dataclass
class WindowInfo:
    id: int
    title: str
    process: str = ""
    pid: int = 0
    rect: tuple[int, int, int, int] = (0, 0, 0, 0)
    minimized: bool = False
    foreground: bool = False
    class_name: str = ""

    def short(self) -> str:
        proc = f" - {self.process}" if self.process else ""
        return f"{quote(self.title, 80)}{proc}"

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "process": self.process,
            "pid": self.pid,
            "rect": list(self.rect),
            "minimized": self.minimized,
            "foreground": self.foreground,
        }


@dataclass
class Node:
    role: str
    name: str = ""
    value: str | None = None
    automation_id: str = ""
    class_name: str = ""
    rect: tuple[int, int, int, int] | None = None  # left, top, right, bottom in screen pixels
    enabled: bool = True
    offscreen: bool = False
    focused: bool = False
    password: bool = False
    readonly: bool = False
    patterns: frozenset[str] = frozenset()
    toggle: str | None = None  # "on" | "off" | "mixed"
    expanded: bool | None = None
    selected: bool | None = None
    depth: int = 0
    parent: int = -1
    window: int = 0
    native: int = 0
    framework: str = ""
    handle: Any = field(default=None, repr=False, compare=False)
    index: int = -1
    ref: int | None = None

    @property
    def center(self) -> tuple[int, int] | None:
        if not self.rect:
            return None
        left, top, right, bottom = self.rect
        if right <= left or bottom <= top:
            return None
        return (left + right) // 2, (top + bottom) // 2

    def label(self) -> str:
        name = self.name or self.automation_id or ""
        return f"{self.role} {quote(name, 60)}" if name else self.role

    def actionable(self) -> bool:
        if self.role in SKIP_ROLES or self.role in SKIP_SUBTREE_ROLES:
            return False
        if self.role in ACTIONABLE_ROLES:
            return True
        return bool(self.patterns & ACTION_PATTERNS)

    def informative(self) -> bool:
        return self.role in INFO_ROLES and bool((self.name or "").strip() or (self.value or "").strip())


def describe(node: Node) -> str:
    parts = [node.role]
    if node.name:
        parts.append(quote(node.name, 90))
    extras: list[str] = []
    if node.password:
        extras.append("(password)")
    elif node.value is not None and (node.role in {"edit", "combobox", "document", "spinner", "slider"} or "value" in node.patterns):
        value = node.value
        if node.role == "document" and len(value) > 200:
            extras.append(f"= {quote(value[:200], 201)} ({len(value)} chars)")
        elif value == "":
            if node.role in {"edit", "document"}:
                extras.append("(empty)")
        elif value != node.name:
            extras.append("= " + quote(value, 120))
    if node.toggle == "on":
        extras.append("(checked)")
    elif node.toggle == "off":
        extras.append("(unchecked)")
    elif node.toggle == "mixed":
        extras.append("(mixed)")
    if node.expanded is not None and node.role in {"combobox", "menuitem", "treeitem", "splitbutton", "button", "group"}:
        extras.append("(expanded)" if node.expanded else "(collapsed)")
    if node.selected:
        extras.append("(selected)")
    if node.readonly and node.role == "edit":
        extras.append("(read-only)")
    if not node.enabled:
        extras.append("(disabled)")
    if node.focused:
        extras.append("(focused)")
    if node.offscreen:
        extras.append("(offscreen)")
    return " ".join(parts + extras)


@dataclass
class Snapshot:
    windows: list[WindowInfo]
    nodes: list[Node]
    ms: float = 0.0
    truncated: bool = False
    _text: str | None = field(default=None, repr=False)
    _refs: dict[int, Node] = field(default_factory=dict, repr=False)
    _next_ref: int = field(default=1, repr=False)

    def __post_init__(self) -> None:
        for i, node in enumerate(self.nodes):
            node.index = i

    # ------------------------------------------------------------------ refs
    def by_ref(self, ref: int | None) -> Node | None:
        if ref is None:
            return None
        if self._text is None:
            self.render()
        return self._refs.get(ref)

    def ensure_ref(self, node: Node) -> int:
        if node.ref is None:
            node.ref = self._next_ref
            self._next_ref += 1
            self._refs[node.ref] = node
        return node.ref

    def virtual_cell(self, name: str, windows: "set[int] | list[int] | None" = None) -> Node | None:
        """A spreadsheet cell by address (B12) that is scrolled out of the view:
        Excel only lists the cells on screen, but its object model reaches them all."""
        address = name.strip().upper().replace("$", "")
        if not _CELL.match(address):
            return None
        for win in self.windows:
            if win.process.lower() == "excel.exe" and (windows is None or win.id in windows):
                node = Node(role="dataitem", name=address, window=win.id, patterns=frozenset({"value"}), parent=0, depth=1)
                node.index = len(self.nodes)
                self.nodes.append(node)
                self.ensure_ref(node)
                return node
        return None

    def by_name(self, name: str, windows: "set[int] | list[int] | None" = None) -> Node | None:
        """The element an agent named in quotes (click "Equals", type "B2" "120").

        Exact name or automation id first (case and spacing ignored); a
        partial match only when exactly one actionable element has it."""
        if self._text is None:
            self.render()
        want = " ".join(name.split()).lower()
        if not want:
            return None
        pool = [
            n
            for n in self.nodes
            if n.parent >= 0 and n.role not in SKIP_ROLES and (windows is None or n.window in windows)
        ]
        exact = [n for n in pool if " ".join((n.name or "").split()).lower() == want or (n.automation_id or "").lower() == want]
        exact.sort(key=lambda n: (not n.actionable(), bool(n.offscreen), n.index))
        if exact:
            self.ensure_ref(exact[0])
            return exact[0]
        partial = [n for n in pool if n.actionable() and want in (n.name or "").lower()]
        if len(partial) == 1:
            self.ensure_ref(partial[0])
            return partial[0]
        return None

    def window_of(self, node: Node) -> WindowInfo | None:
        for win in self.windows:
            if win.id == node.window:
                return win
        return None

    # ---------------------------------------------------------------- render
    def render(self, max_lines: int = 350) -> str:
        if self._text is not None:
            return self._text
        nodes = self.nodes
        children: dict[int, list[int]] = defaultdict(list)
        for node in nodes:
            children[node.parent].append(node.index)

        skipped: set[int] = set()
        folded: set[int] = set()
        for node in nodes:
            if node.parent in skipped or node.role in SKIP_SUBTREE_ROLES:
                skipped.add(node.index)
            elif node.parent >= 0 and node.role in {"pane", "toolbar", "group"} and (node.name or "") in FOLD_NAMES:
                folded.add(node.index)
                skipped.add(node.index)

        kind: dict[int, str] = {}
        for node in nodes:
            if node.index in skipped or node.role in SKIP_ROLES:
                continue
            if node.offscreen and node.parent >= 0 and node.role not in ITEM_ROLES:
                continue  # hidden panels and the inner parts of closed controls
            if node.parent < 0:
                kind[node.index] = "window"
            elif node.role in GRID_ROLES:
                kind[node.index] = "grid"
            elif node.role == "dataitem" and nodes[node.parent].role in GRID_ROLES and not (node.value or "").strip():
                continue  # an empty spreadsheet cell or a header: reachable by its address
            elif node.actionable():
                kind[node.index] = "act"
            elif node.informative():
                parent = nodes[node.parent]
                if parent.actionable() and (node.name or "").strip() == (parent.name or "").strip():
                    continue  # Button "Save" > Text "Save"
                kind[node.index] = "info"
            elif node.role in HEADING_ROLES and (node.name or "").strip():
                kind[node.index] = "head"
            elif "scroll" in node.patterns and node.role in CONTAINER_ROLES:
                kind[node.index] = "head"  # a scrollable area: it needs a ref for `scroll`

        # Every ancestor of a shown element has something to show below it.
        # Chains stop at the first ancestor already marked: its own ancestors
        # were marked when it was.
        for index in folded:
            kind[index] = "fold"
        visible_below: set[int] = set()
        for node in nodes:
            if kind.get(node.index) in {"act", "info", "fold", "grid"}:
                p = node.parent
                while p >= 0 and p not in visible_below:
                    visible_below.add(p)
                    p = nodes[p].parent

        lines: list[str] = []
        hidden_count = 0

        def walk(index: int, depth: int) -> None:
            nonlocal hidden_count
            node = nodes[index]
            k = kind.get(index)
            child_depth = depth
            if k == "window":
                win = self.window_of(node)
                title = win.short() if win else quote(node.name)
                lines.append(f"## window {title}")
                child_depth = 0
            elif k == "fold":
                lines.append("  " * depth + f'{node.role} {quote(node.name)}: folded, find "words" reaches its buttons')
                return
            elif k == "grid":
                title = f"{node.role} {quote(node.name, 70)}" if node.name else node.role
                lines.append("  " * depth + f'{title}: empty cells hidden; type "B2" "100" fills any cell by its address')
                child_depth = depth + 1
            elif k == "head":
                if index not in visible_below:
                    return
                title = f"{node.role} {quote(node.name, 70)}" if node.name else node.role
                if "scroll" in node.patterns:
                    ref = self.ensure_ref(node)
                    lines.append("  " * depth + f"[{ref}] {title} (scrollable):")
                else:
                    lines.append("  " * depth + f"{title}:")
                child_depth = depth + 1
            elif k in {"act", "info"}:
                if len(lines) >= max_lines:
                    hidden_count += 1
                else:
                    if k == "act":
                        ref = self.ensure_ref(node)
                        lines.append("  " * depth + f"[{ref}] {describe(node)}")
                    else:
                        lines.append("  " * depth + describe(node))
                child_depth = depth + 1
            kids = [c for c in children.get(index, []) if c not in skipped or c in folded]
            shown = 0
            capped = len(kids) > MAX_SIBLINGS
            for c in kids:
                if capped and shown >= SHOWN_WHEN_CAPPED and kind.get(c) in {"act", "info"}:
                    hidden_count += 1
                    continue
                before = len(lines)
                walk(c, child_depth)
                if len(lines) > before:
                    shown += 1
            if capped and shown >= SHOWN_WHEN_CAPPED:
                more = sum(1 for c in kids[SHOWN_WHEN_CAPPED:] if kind.get(c) in {"act", "info"})
                if more:
                    lines.append("  " * child_depth + f"… {more} more items here (use find \"text\" to reach them)")

        for root in children.get(-1, []):
            walk(root, 0)
        if hidden_count and len(lines) >= max_lines:
            lines.append(f"… {hidden_count} more elements not shown. Use find \"text\" to search them.")
        if not lines:
            lines.append("(no accessible elements: the app may still be loading; use wait, or look for a screenshot)")
        self._text = "\n".join(lines)
        return self._text

    # ------------------------------------------------------------------ find
    def find(self, query: str, limit: int = 12) -> list[Node]:
        q = query.strip().lower()
        if not q:
            return []
        if self._text is None:
            self.render()
        scored: list[tuple[int, Node]] = []
        for node in self.nodes:
            if node.parent < 0 or node.role in SKIP_ROLES:
                continue
            hay = [node.name or "", node.automation_id or "", node.value or ""]
            best = None
            for h in hay:
                hl = h.lower()
                if not hl:
                    continue
                if hl == q:
                    best = 0
                    break
                if hl.startswith(q):
                    best = 1 if best is None else min(best, 1)
                elif q in hl:
                    best = 2 if best is None else min(best, 2)
            if best is not None:
                scored.append((best + (0 if node.actionable() else 3), node))
        scored.sort(key=lambda s: (s[0], s[1].index))
        found = [n for _, n in scored[:limit]]
        for node in found:
            if node.actionable():
                self.ensure_ref(node)
        return found

    def render_found(self, query: str, nodes: list[Node]) -> str:
        if not nodes:
            return f'find {quote(query)}: nothing matches.'
        rows = [f'find {quote(query)}: {len(nodes)} match(es)']
        for node in nodes:
            ref = f"[{node.ref}] " if node.ref is not None else ""
            rows.append(f"  {ref}{describe(node)}")
        return "\n".join(rows)

    # --------------------------------------------------------------- memory
    def path_of(self, node: Node) -> str:
        chain: list[Node] = []
        i = node.index
        while i >= 0:
            chain.append(self.nodes[i])
            i = self.nodes[i].parent
        chain.reverse()
        return "/".join(f"{n.role}:{n.automation_id or n.name}" for n in chain[1:])

    def locator(self, node: Node) -> dict[str, Any]:
        win = self.window_of(node)
        win_index = next((i for i, w in enumerate(self.windows) if w.id == node.window), 0)
        return {
            "role": node.role,
            "name": node.name,
            "aid": node.automation_id,
            "path": self.path_of(node),
            "process": win.process if win else "",
            "win": win_index,
        }

    def resolve(self, loc: dict[str, Any]) -> Node | None:
        role = loc.get("role")
        candidates = [n for n in self.nodes if n.role == role and n.parent >= 0]
        if not candidates:
            return None
        win_index = loc.get("win", 0)
        if 0 <= win_index < len(self.windows):
            in_win = [n for n in candidates if n.window == self.windows[win_index].id]
            if in_win:
                candidates = in_win
        path = loc.get("path")
        exact = [n for n in candidates if self.path_of(n) == path]
        if len(exact) == 1:
            return self._with_ref(exact[0])
        aid = loc.get("aid")
        if aid:
            by_aid = [n for n in candidates if n.automation_id == aid]
            if len(by_aid) == 1:
                return self._with_ref(by_aid[0])
        name = loc.get("name")
        if name:
            by_name = [n for n in candidates if n.name == name]
            if len(by_name) == 1:
                return self._with_ref(by_name[0])
        if exact:
            return self._with_ref(exact[0])
        return None

    def _with_ref(self, node: Node) -> Node:
        if self._text is None:
            self.render()
        self.ensure_ref(node)
        return node

    def stats(self) -> dict[str, Any]:
        if self._text is None:
            self.render()
        return {
            "elements": len(self.nodes),
            "refs": len(self._refs),
            "chars": len(self._text or ""),
            "ms": round(self.ms, 1),
            "windows": [w.title for w in self.windows],
        }


_SPACE = re.compile(r"\s+")


def normalize_task(task: str) -> str:
    """Lowercase, single spaces, no trailing punctuation: the muscle-memory key."""
    return _SPACE.sub(" ", task.strip().lower()).rstrip(".!? ")
