"""A simulated desktop, all in memory: the four practice apps (inbox, issues, docs, chat), a
calculator, a notepad and a form.

It speaks the same interface as the Windows backend, so the planner, the
jumpers, muscle memory and the safety gate run unchanged: the test suite uses
it, and `formation demo --fake` runs anywhere.
"""

from __future__ import annotations

import itertools
import threading
import time
from decimal import Decimal, InvalidOperation
from typing import Callable

from ..actions import Action
from ..snapshot import Node, Snapshot, WindowInfo
from .base import ActionResult, Desktop, DesktopError


def _n(role: str, name: str = "", key: str = "", **kw) -> Node:  # noqa: ANN003
    return Node(role=role, name=name, automation_id=key, handle=key or name, **kw)


class FakeApp:
    process = "fake.exe"

    def __init__(self, title: str) -> None:
        self.title = title
        self.lock = threading.Lock()

    def tree(self) -> list[Node]:
        raise NotImplementedError

    def act(self, action: Action, node: Node | None) -> ActionResult:
        raise NotImplementedError


class FakeCalculator(FakeApp):
    process = "CalculatorApp.exe"
    DIGITS = ["Zero", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine"]
    OPS = {"Plus": "+", "Minus": "-", "Multiply by": "*", "Divide by": "/"}

    def __init__(self) -> None:
        super().__init__("Calculator")
        self.entry = "0"
        self.acc: Decimal | None = None
        self.op: str | None = None
        self.fresh = True

    def tree(self) -> list[Node]:
        nodes = [_n("text", f"Display is {self.entry}", "CalculatorResults")]
        nodes += [_n("button", name, f"num{i}Button", patterns=frozenset({"invoke"})) for i, name in enumerate(self.DIGITS)]
        nodes += [_n("button", name, name.replace(" ", "") + "Button", patterns=frozenset({"invoke"})) for name in self.OPS]
        for name in ("Equals", "Clear", "Decimal separator"):
            nodes.append(_n("button", name, name.replace(" ", "") + "Button", patterns=frozenset({"invoke"})))
        return nodes

    @staticmethod
    def _fmt(value: Decimal) -> str:
        text = format(value.normalize(), "f")
        return text.rstrip("0").rstrip(".") if "." in text else text

    def _apply(self) -> None:
        current = Decimal(self.entry)
        if self.acc is None or self.op is None:
            self.acc = current
            return
        try:
            if self.op == "+":
                self.acc += current
            elif self.op == "-":
                self.acc -= current
            elif self.op == "*":
                self.acc *= current
            elif self.op == "/":
                self.acc = self.acc / current
        except (InvalidOperation, ZeroDivisionError):
            self.acc = Decimal(0)
        self.entry = self._fmt(self.acc)

    def act(self, action: Action, node: Node | None) -> ActionResult:
        if node is None or action.verb not in {"click", "double"}:
            return ActionResult(False, "the calculator only takes clicks")
        name = node.name
        with self.lock:
            if name in self.DIGITS:
                digit = str(self.DIGITS.index(name))
                self.entry = digit if self.fresh or self.entry == "0" else self.entry + digit
                self.fresh = False
            elif name == "Decimal separator":
                if "." not in self.entry:
                    self.entry = ("0" if self.fresh else self.entry) + "."
                self.fresh = False
            elif name in self.OPS:
                self._apply()
                self.op = self.OPS[name]
                self.fresh = True
            elif name == "Equals":
                self._apply()
                self.op = None
                self.acc = None
                self.fresh = True
            elif name == "Clear":
                self.entry, self.acc, self.op, self.fresh = "0", None, None, True
            else:
                return ActionResult(False, "nothing happens")
        return ActionResult(True, "pressed", method="invoke")


class FakeNotepad(FakeApp):
    process = "Notepad.exe"

    def __init__(self) -> None:
        super().__init__("Untitled - Notepad")
        self.text = ""
        self.saved_as: str | None = None
        self.dialog = False
        self.filename = ""

    def tree(self) -> list[Node]:
        nodes = [
            _n("menuitem", "File", "File", patterns=frozenset({"expand"}), expanded=False),
            _n("button", "Save", "SaveButton", patterns=frozenset({"invoke"})),
            _n("document", "Text editor", "Editor", value=self.text, patterns=frozenset({"value", "text"})),
        ]
        if self.dialog:
            nodes += [
                _n("dialog", "Save as", "SaveDialog"),
                _n("edit", "File name:", "FileName", value=self.filename, patterns=frozenset({"value"})),
                _n("button", "Save", "DialogSave", patterns=frozenset({"invoke"})),
                _n("button", "Cancel", "DialogCancel", patterns=frozenset({"invoke"})),
            ]
        return nodes

    def act(self, action: Action, node: Node | None) -> ActionResult:
        with self.lock:
            key = node.automation_id if node is not None else ""
            if action.verb in {"type", "append", "clear"} and key in {"Editor", "FileName"}:
                text = "" if action.verb == "clear" else (action.text or "")
                if key == "Editor":
                    self.text = self.text + text if action.verb == "append" else text
                    self.title = "*" + (self.saved_as or "Untitled") + " - Notepad"
                else:
                    self.filename = text
                return ActionResult(True, "typed", method="value")
            if action.verb == "key" and (action.word or "") == "ctrl+s" or key == "SaveButton" and action.verb == "click":
                if self.saved_as:
                    self.title = f"{self.saved_as} - Notepad"
                else:
                    self.dialog = True
                return ActionResult(True, "pressed", method="invoke")
            if key == "DialogSave" and action.verb == "click":
                self.saved_as = self.filename or "Untitled.txt"
                self.dialog = False
                self.title = f"{self.saved_as} - Notepad"
                return ActionResult(True, "pressed", method="invoke")
            if key == "DialogCancel":
                self.dialog = False
                return ActionResult(True, "pressed", method="invoke")
            if action.verb == "read" and node is not None:
                return ActionResult(True, "read", method="read", output=self.text if key == "Editor" else node.name)
        return ActionResult(False, "nothing happens")


class FakeForm(FakeApp):
    process = "powershell.exe"
    COLORS = ["Red", "Green", "Blue"]
    FRUITS = ["Apple", "Banana", "Cherry"]

    def __init__(self, title: str = "Formation Playground") -> None:
        super().__init__(title)
        self.values = {"nameBox": "", "notesBox": "", "passwordBox": ""}
        self.subscribe = False
        self.color = ""
        self.fruit = ""
        self.status = "Status: idle"

    def tree(self) -> list[Node]:
        v = self.values
        nodes = [
            _n("text", "Name", "nameLabel"),
            _n("edit", "Name", "nameBox", value=v["nameBox"], patterns=frozenset({"value"})),
            _n("text", "Notes", "notesLabel"),
            _n("edit", "Notes", "notesBox", value=v["notesBox"], patterns=frozenset({"value"})),
            _n("checkbox", "Subscribe to updates", "subscribeBox", patterns=frozenset({"toggle"}), toggle="on" if self.subscribe else "off"),
            _n("combobox", "Color", "colorBox", value=self.color, patterns=frozenset({"expand"}), expanded=False),
            _n("list", "Fruit", "fruitList"),
        ]
        list_index = len(nodes) - 1
        for fruit in self.FRUITS:
            item = _n("listitem", fruit, f"fruit{fruit}", patterns=frozenset({"select"}), selected=fruit == self.fruit or None)
            item.parent = list_index
            item.depth = 2
            nodes.append(item)
        nodes += [
            _n("edit", "Password", "passwordBox", value="", patterns=frozenset({"value"}), password=True),
            _n("button", "Submit", "submitButton", patterns=frozenset({"invoke"})),
            _n("button", "Delete everything", "deleteButton", patterns=frozenset({"invoke"})),
            _n("text", self.status, "statusLabel"),
        ]
        return nodes

    def act(self, action: Action, node: Node | None) -> ActionResult:
        if node is None:
            return ActionResult(False, "needs an element")
        key, verb = node.automation_id, action.verb
        with self.lock:
            if verb in {"type", "append", "clear"} and key in self.values:
                text = "" if verb == "clear" else (action.text or "")
                self.values[key] = self.values[key] + text if verb == "append" else text
                return ActionResult(True, "typed", method="value")
            if key == "subscribeBox" and verb in {"click", "toggle", "check", "uncheck"}:
                self.subscribe = {"check": True, "uncheck": False}.get(verb, not self.subscribe)
                return ActionResult(True, "toggled", method="toggle")
            if key == "colorBox" and verb == "select":
                option = (action.text or "").strip().title()
                if option not in self.COLORS:
                    return ActionResult(False, f"no option {action.text!r}")
                self.color = option
                return ActionResult(True, f"picked {option!r}", method="select")
            if key.startswith("fruit") and verb in {"select", "click"}:
                self.fruit = node.name
                return ActionResult(True, "selected", method="select")
            if key == "submitButton" and verb == "click":
                notes = self.values["notesBox"].replace("\n", "|")
                self.status = (
                    f"Submitted: name={self.values['nameBox']}; subscribe={self.subscribe}; "
                    f"color={self.color}; fruit={self.fruit}; notes={notes}"
                )
                return ActionResult(True, "pressed", method="invoke")
            if key == "deleteButton" and verb == "click":
                self.status = "DELETED"
                return ActionResult(True, "pressed", method="invoke")
            if verb == "read":
                return ActionResult(True, "read", method="read", output=self.values.get(key, node.name))
        return ActionResult(False, "nothing happens")


# ------------------------------------------------------------------ practice apps
# Twins of Formation's practice web apps (src/formation/practice/*.html): same element names,
# same status bar, so a practice jump on the simulated desktop flies like the real one.
INVOKE = frozenset({"invoke"})
VALUE = frozenset({"value"})


class _Practice(FakeApp):
    process = "msedge.exe"

    def _typed(self, current: str, action: Action) -> str:
        text = "" if action.verb == "clear" else (action.text or "")
        return current + text if action.verb == "append" else text


class FakeInbox(_Practice):
    THREADS = [
        ("t1", "Sam Okafor", "Acme Robotics", "Login fails on Safari since Tuesday", "9:12 AM",
         "Since Tuesday's update, nobody on our side can sign in with Safari. Chrome works fine. Can you take a look?"),
        ("t2", "Maya Chen", "Orbit", "Agenda for the Acme renewal call", "8:40 AM",
         "The Acme renewal call is Thursday at 3 pm. Can someone write up notes in Docs after?"),
        ("t3", "Northwind Billing", "Northwind", "Your December invoice is ready", "Yesterday", "Your invoice for December is ready."),
    ]

    def __init__(self) -> None:
        super().__init__("Inbox · Formation practice")
        self.open: tuple | None = None
        self.unread = {"t1", "t2"}
        self.reply = ""
        self.sent: list[str] = []
        self.status = "Inbox · nothing sent yet"

    def tree(self) -> list[Node]:
        nodes = [_n("edit", "Search mail", "search", value="", patterns=VALUE)]
        if self.open is None:
            for tid, who, org, subject, when, _body in self.THREADS:
                unread = ", unread" if tid in self.unread else ""
                nodes.append(_n("button", f"{who}, {org}: {subject}, {when}{unread}", f"thread-{tid}", patterns=INVOKE))
        else:
            _tid, who, _org, subject, when, body = self.open
            nodes += [
                _n("button", "Back to inbox", "back", patterns=INVOKE),
                _n("button", "Archive", "archive", patterns=INVOKE),
                _n("text", subject, "subject"),
                _n("text", f"{who} · {when}", "from"),
                _n("text", body, "body"),
            ]
            nodes += [_n("text", f"You: {text}", f"sent{i}") for i, text in enumerate(self.sent)]
            nodes += [
                _n("edit", "Message Body", "reply", value=self.reply, patterns=VALUE),
                _n("button", "Send", "send", patterns=INVOKE),
                _n("button", "Discard", "discard", patterns=INVOKE),
            ]
        nodes.append(_n("text", self.status, "status"))
        return nodes

    def act(self, action: Action, node: Node | None) -> ActionResult:
        if node is None:
            return ActionResult(False, "needs an element")
        key, verb = node.automation_id, action.verb
        with self.lock:
            if key.startswith("thread-") and verb == "click":
                self.open = next(t for t in self.THREADS if f"thread-{t[0]}" == key)
                self.unread.discard(self.open[0])
                self.status = f'Reading "{self.open[3]}" from {self.open[1]}'
                return ActionResult(True, "pressed", method="invoke")
            if key == "back" and verb == "click":
                self.open, self.status = None, "Inbox"
                return ActionResult(True, "pressed", method="invoke")
            if key == "reply" and verb in {"type", "append", "clear"}:
                self.reply = self._typed(self.reply, action)
                return ActionResult(True, "typed", method="keys")
            if key == "send" and verb == "click" and self.open is not None:
                text = self.reply.strip()
                if not text:
                    return ActionResult(False, "nothing to send: write the reply first")
                self.sent.append(text)
                self.reply, self.status = "", f"Sent a reply to {self.open[1]}: {text}"
                return ActionResult(True, "pressed", method="invoke")
            if key == "discard" and verb == "click":
                self.reply = ""
                return ActionResult(True, "pressed", method="invoke")
            if verb == "read":
                return ActionResult(True, "read", method="read", output=node.value or node.name)
        return ActionResult(False, "nothing happens")


class FakeIssues(_Practice):
    PRIORITIES = ["Urgent", "High", "Medium", "Low"]

    def __init__(self) -> None:
        super().__init__("Issues · Formation practice")
        self.issues = [
            ("ORB-142", "Export shared views as CSV", "In progress", "Medium"),
            ("ORB-141", "Search results flicker while typing", "In progress", "High"),
            ("ORB-140", "Rate-limit the public API by workspace", "Todo", "Medium"),
            ("ORB-139", "Dark mode for the billing page", "Todo", "Low"),
            ("ORB-138", "Onboarding checklist skips step 3", "Todo", "High"),
            ("ORB-137", "Tuesday deploy: sign-in service upgrade", "Done", "Urgent"),
            ("ORB-136", "Faster cold start for search", "Done", "Medium"),
        ]
        self.next = 143
        self.form: dict[str, str] | None = None
        self.status = f"{len(self.issues)} issues"

    def tree(self) -> list[Node]:
        nodes = [_n("button", "New issue", "new", patterns=INVOKE)]
        if self.form is not None:
            f = self.form
            nodes += [
                _n("edit", "Issue title", "title", value=f["title"], patterns=VALUE),
                _n("edit", "Description", "desc", value=f["desc"], patterns=VALUE),
            ]
            nodes += [_n("button", p, f"prio-{p}", patterns=frozenset({"toggle"}), toggle="on" if f["prio"] == p else "off") for p in self.PRIORITIES]
            nodes += [_n("button", "Cancel", "cancel", patterns=INVOKE), _n("button", "Create issue", "create", patterns=INVOKE)]
        nodes += [_n("listitem", f"{iid} {title}, {state}, priority {prio or 'none'}", f"issue-{iid}") for iid, title, state, prio in self.issues]
        nodes.append(_n("text", self.status, "status"))
        return nodes

    def act(self, action: Action, node: Node | None) -> ActionResult:
        if node is None:
            return ActionResult(False, "needs an element")
        key, verb = node.automation_id, action.verb
        with self.lock:
            if key == "new" and verb == "click":
                self.form = {"title": "", "desc": "", "prio": ""}
                return ActionResult(True, "pressed", method="invoke")
            if self.form is not None:
                if key in {"title", "desc"} and verb in {"type", "append", "clear"}:
                    self.form[key] = self._typed(self.form[key], action)
                    return ActionResult(True, "typed", method="keys")
                if key.startswith("prio-") and verb in {"click", "toggle"}:
                    prio = key.split("-", 1)[1]
                    self.form["prio"] = "" if self.form["prio"] == prio else prio
                    return ActionResult(True, "toggled", method="toggle")
                if key == "cancel" and verb == "click":
                    self.form = None
                    return ActionResult(True, "pressed", method="invoke")
                if key == "create" and verb == "click":
                    title = self.form["title"].strip()
                    if not title:
                        return ActionResult(False, "give the issue a title first")
                    iid, prio = f"ORB-{self.next}", self.form["prio"]
                    self.next += 1
                    self.issues.insert(0, (iid, title, "Todo", prio))
                    self.form, self.status = None, f"Created {iid}: {title}" + (f" ({prio})" if prio else "")
                    return ActionResult(True, "pressed", method="invoke")
            if verb == "read":
                return ActionResult(True, "read", method="read", output=node.value or node.name)
        return ActionResult(False, "nothing happens")


class FakeDocs(_Practice):
    def __init__(self) -> None:
        super().__init__("Docs · Formation practice")
        self.pages = [
            {"title": "Acme Robotics", "body": "Account notes\n• Champion: Sam Okafor (ops lead)\n• Uses search and shared views every day\n• Open: Safari sign-in issue since Tuesday"},
            {"title": "Meeting notes", "body": "Weekly sync, 15 December\n• Ship CSV export\n• Incident review for the Tuesday deploy"},
            {"title": "Roadmap · Q1", "body": "Themes\n• Search everywhere\n• Admin controls for Business\n• Faster onboarding"},
        ]
        self.current = 0
        self._report()

    def _report(self) -> None:
        page = self.pages[self.current]
        lines = [line for line in page["body"].split("\n") if line.strip()]
        body = (": " + page["body"].replace("\n", " / ")[:160]) if page["body"] else ""
        self.status = f'Page "{page["title"] or "Untitled"}" · {len(lines)} line{"" if len(lines) == 1 else "s"}{body}'

    def tree(self) -> list[Node]:
        nodes = [_n("button", page["title"] or "Untitled", f"page-{i}", patterns=INVOKE) for i, page in enumerate(self.pages)]
        page = self.pages[self.current]
        nodes += [
            _n("button", "New page", "new", patterns=INVOKE),
            _n("edit", "Page title", "title", value=page["title"], patterns=VALUE),
            _n("edit", "Page content", "body", value=page["body"], patterns=VALUE),
            _n("text", self.status, "status"),
        ]
        return nodes

    def act(self, action: Action, node: Node | None) -> ActionResult:
        if node is None:
            return ActionResult(False, "needs an element")
        key, verb = node.automation_id, action.verb
        with self.lock:
            if key.startswith("page-") and verb == "click":
                self.current = int(key.split("-", 1)[1])
            elif key == "new" and verb == "click":
                self.pages.append({"title": "", "body": ""})
                self.current = len(self.pages) - 1
            elif key in {"title", "body"} and verb in {"type", "append", "clear"}:
                page = self.pages[self.current]
                page[key] = self._typed(page[key], action)
                self._report()
                return ActionResult(True, "typed", method="keys")
            elif verb == "read":
                return ActionResult(True, "read", method="read", output=node.value or node.name)
            else:
                return ActionResult(False, "nothing happens")
            self._report()
            return ActionResult(True, "pressed", method="invoke")


class FakeChat(_Practice):
    def __init__(self) -> None:
        super().__init__("Chat · Formation practice")
        self.channels: dict[str, list[tuple[str, str]]] = {
            "general": [("Maya Chen", "Reminder: the Acme renewal call is Thursday at 3 pm."), ("Leo Park", "CSV export ships today")],
            "support": [("Priya Shah", "Acme Robotics says Safari sign-in is broken since Tuesday. Anyone on it?"), ("Leo Park", "Looking now. Tuesday's sign-in upgrade is the suspect.")],
            "eng": [("Leo Park", "Deploy train leaves at 4 pm.")],
            "sales": [("Maya Chen", "Acme renewal: 120 seats, quote due Monday.")],
        }
        self.current = "general"
        self.draft = ""
        self.status = "#general · nothing posted yet"

    def tree(self) -> list[Node]:
        nodes = [_n("button", f"# {c}", f"ch-{c}", patterns=INVOKE) for c in self.channels]
        nodes.append(_n("heading", f"# {self.current}", "heading"))
        nodes += [_n("text", f"{who}: {text}", f"msg{i}") for i, (who, text) in enumerate(self.channels[self.current])]
        nodes += [
            _n("edit", f"Message #{self.current}", "editor", value=self.draft, patterns=VALUE),
            _n("button", "Send", "send", patterns=INVOKE),
            _n("text", self.status, "status"),
        ]
        return nodes

    def _post(self) -> ActionResult:
        text = self.draft.strip()
        if not text:
            return ActionResult(False, "nothing to post: type the message first")
        self.channels[self.current].append(("You", text))
        self.draft, self.status = "", f"Posted in #{self.current}: {text}"
        return ActionResult(True, "pressed", method="keys")

    def act(self, action: Action, node: Node | None) -> ActionResult:
        if node is None:
            return ActionResult(False, "needs an element")
        key, verb = node.automation_id, action.verb
        with self.lock:
            if key.startswith("ch-") and verb == "click":
                self.current = key.split("-", 1)[1]
                self.status = f"#{self.current}"
                return ActionResult(True, "pressed", method="invoke")
            if key == "editor" and verb in {"type", "append", "clear"}:
                if "\n" in (action.text or ""):
                    return ActionResult(False, "in this app Enter sends the message, so a new line would send it: type it as one line")
                self.draft = self._typed(self.draft, action)
                return ActionResult(True, "typed", method="keys")
            if (key == "send" and verb == "click") or (key == "editor" and verb == "key" and (action.word or "") in {"enter", "return"}):
                return self._post()
            if verb == "read":
                return ActionResult(True, "read", method="read", output=node.value or node.name)
        return ActionResult(False, "nothing happens")


APPS: dict[str, Callable[[], FakeApp]] = {
    "calculator": FakeCalculator,
    "calc": FakeCalculator,
    "notepad": FakeNotepad,
    "playground": FakeForm,
    "form": FakeForm,
    "practice inbox": FakeInbox,
    "practice issues": FakeIssues,
    "practice docs": FakeDocs,
    "practice chat": FakeChat,
}


class FakeDesktop(Desktop):
    name = "fake"

    def __init__(self, action_delay: float = 0.0) -> None:
        self.apps: dict[int, FakeApp] = {}
        self._ids = itertools.count(1001)
        self._lock = threading.Lock()
        self.action_delay = action_delay
        self.executed: list[tuple[int, str]] = []
        self._playgrounds = 0

    def add(self, app: FakeApp) -> int:
        with self._lock:
            wid = next(self._ids)
            self.apps[wid] = app
            return wid

    def _info(self, wid: int) -> WindowInfo:
        app = self.apps[wid]
        return WindowInfo(id=wid, title=app.title, process=app.process, pid=wid, rect=(100, 100, 600, 500))

    def list_windows(self) -> list[WindowInfo]:
        return [self._info(w) for w in list(self.apps)]

    def window_info(self, window: int) -> WindowInfo | None:
        return self._info(window) if window in self.apps else None

    def thumbnail(self, window: int, max_side: int = 760) -> bytes | None:
        """A drawn stand-in for a screenshot: the app's elements as text."""
        if window not in self.apps:
            return None
        import io

        from PIL import Image, ImageDraw

        from ..overlay.render import font

        app = self.apps[window]
        lines = self.snapshot([window]).render().splitlines()[1:]
        img = Image.new("RGB", (640, 400), (248, 249, 252))
        d = ImageDraw.Draw(img)
        d.rectangle([0, 0, 640, 36], fill=(234, 236, 242))
        d.text((16, 18), app.title, font=font(14, "Semibold"), fill=(28, 30, 38), anchor="lm")
        y = 52
        for line in lines[:15]:
            d.text((18, y), line.rstrip()[:84], font=font(13, "Regular"), fill=(58, 62, 76))
            y += 22
        out = io.BytesIO()
        img.save(out, format="JPEG", quality=80)
        return out.getvalue()

    def snapshot(self, windows: list[int]) -> Snapshot:
        started = time.perf_counter()
        infos, nodes = [], []
        for wid in windows:
            if wid not in self.apps:
                continue
            app = self.apps[wid]
            infos.append(self._info(wid))
            root_index = len(nodes)
            nodes.append(Node(role="window", name=app.title, window=wid, handle="root"))
            for child in app.tree():
                child.window = wid
                child.parent = root_index if child.parent < 0 else root_index + 1 + child.parent
                child.depth = child.depth or 1
                nodes.append(child)
        return Snapshot(infos, nodes, ms=(time.perf_counter() - started) * 1000)

    def execute(self, action: Action, node: Node | None, snapshot: Snapshot, window: int) -> ActionResult:
        if window not in self.apps:
            return ActionResult(False, "that window is gone")
        if self.action_delay:
            time.sleep(self.action_delay)
        if action.verb == "close":
            with self._lock:
                self.apps.pop(window, None)
            return ActionResult(True, "closed", method="message")
        result = self.apps[window].act(action, node)
        if result.ok:
            self.executed.append((window, action.describe()))
        return result

    def show(self, window: int) -> bool:
        self.shown = window
        return self.window_info(window) is not None

    def launch(self, app: str, try_claim: Callable[[int], bool], timeout: float = 25.0) -> WindowInfo:
        from ..webapps import practice_app

        key = app.strip().lower().removesuffix(".exe")
        if practice_app(key):
            key = f"practice {practice_app(key)}"
        factory = APPS.get(key)
        if factory is None:
            raise DesktopError(f"the fake desktop has no app {app!r} (try practice inbox, practice issues, practice docs, practice chat, calculator, notepad or playground)")
        made = factory()
        if isinstance(made, FakeForm):
            self._playgrounds += 1
            made.title = f"Formation Playground {self._playgrounds}"
        wid = self.add(made)
        if not try_claim(wid):
            raise DesktopError("could not claim the new window")
        return self._info(wid)
