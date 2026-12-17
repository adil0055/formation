"""Safety: what agents may do on their own, what needs you, what never happens.

- Agents only touch windows they own (checked for every action).
- Typing into password fields is refused, always.
- Sending, deleting, paying, buying, posting, submitting and the like wait for
  your yes (CLI prompt, dashboard dialog, or an MCP caller passing confirm).
- Apps you mark off-limits are never touched; apps you mark always-ask wait for
  your yes on every action.
- A jumper that leaves its dive plan (opens an app the plan did not give it)
  waits for your yes: the approved plan is a boundary, not a blank check.
- Esc twice, the dashboard Stop button or Ctrl+C stops every agent at once.
"""

from __future__ import annotations

import itertools
import re
import threading
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Callable

from .actions import Action
from .events import EventBus
from .snapshot import Node, WindowInfo

if TYPE_CHECKING:
    from .config import Settings

RISKY_WORDS = re.compile(
    r"\b("
    r"send|sent|reply all|forward|delete|del|remove|erase|wipe|format|uninstall|discard|"
    r"pay|payment|purchase|buy|order|place order|checkout|check out|subscribe now|"
    r"transfer|wire|withdraw|sell|trade|donate|tip|"
    r"post|publish|tweet|share|submit|"
    r"sign out|log out|logout|reset|factory|empty recycle bin|empty trash|"
    r"deactivate|close account|cancel subscription|unsubscribe|"
    r"overwrite|replace all|permanently"
    r")\b",
    re.I,
)
CONFIRM_BUTTONS = re.compile(r"^(ok|yes|continue|confirm|proceed|allow|agree|accept|i agree|apply)$", re.I)
CHAT_PROCESSES = frozenset(
    {
        "ms-teams.exe",
        "teams.exe",
        "slack.exe",
        "discord.exe",
        "whatsapp.exe",
        "whatsapp.root.exe",
        "telegram.exe",
        "signal.exe",
        "outlook.exe",
        "olk.exe",
        "hxoutlook.exe",
        "thunderbird.exe",
    }
)
SEND_KEYS = frozenset({"enter", "return", "ctrl+enter", "ctrl+return", "alt+s", "ctrl+shift+enter"})
# Web apps where Enter sends what was typed (chat and AI apps), matched in the window title like the
# processes above; in mail, Enter is a new line and Ctrl+Enter sends.
ENTER_SENDS_TITLES = ("slack", "discord", "whatsapp", "messenger", "microsoft teams", "telegram", "linkedin", "chatgpt", "claude", "gemini", "perplexity", "chat · formation practice")
MAIL_TITLES = ("gmail", "outlook", "proton mail", "inbox · formation practice")
MESSAGE_BOX = re.compile(r"\b(message|reply|comment|compose|chat|prompt|ask|write a|type a)\b", re.I)
CHAT_BOX = re.compile(r"\bmessage\s*[#@]|\b(type|write|send) a message\b|\bask\b|\bprompt\b|\bchat\b", re.I)
SEARCH_BOX = re.compile(r"\b(search|find|filter|address|url|go to)\b", re.I)


def enter_sends(process: str, title: str, name: str) -> bool:
    """Whether Enter in this box likely sends what was typed: chat apps and AI chats, where a new
    line is Shift+Enter. Search boxes never send."""
    if SEARCH_BOX.search(name or ""):
        return False
    t = (title or "").lower()
    return (process or "").lower() in CHAT_PROCESSES or any(w in t for w in ENTER_SENDS_TITLES) or bool(CHAT_BOX.search(name or ""))
TYPING_VERBS = frozenset({"type", "append", "clear"})
ACTING_VERBS = frozenset({"click", "double", "right", "select", "check", "uncheck", "toggle", "key", "click_at", "close"})


CANON = {"calc": "calculator", "microsoft excel": "excel", "ms excel": "excel", "microsoft word": "word", "ms word": "word", "winword": "word", "mspaint": "paint"}
BROWSERS = {"edge", "msedge", "microsoft edge", "chrome", "google chrome", "firefox", "brave", "browser", "web browser", "internet"}
WEB_TARGET = re.compile(r"^(https?://|www\.)|\.(com|org|net|io|dev|ai|app|edu|gov|in|co|uk|de)(/|$)", re.I)


def canonical_app(name: str | None) -> str:
    key = (name or "").strip().lower().removesuffix(".exe")
    return CANON.get(key, key)


def app_family(name: str | None) -> str:
    """What a launch target is, for comparing against the plan. A web app people sign in to (Gmail,
    Notion, Slack ...) is its own app, by name or address; any other address and any browser are
    'browser'."""
    from .webapps import canonical as web_app, practice_app

    raw = (name or "").strip()
    practice = practice_app(raw)
    if practice:
        return f"practice {practice}"
    web = web_app(raw)
    if web:
        return web
    key = canonical_app(name)
    if key in BROWSERS or WEB_TARGET.search(key):
        return "browser"
    return key


def _exe(name: str) -> str:
    key = canonical_app(name)
    aliases = {"word": "winword.exe", "calculator": "calculatorapp.exe", "paint": "mspaint.exe", "powerpoint": "powerpnt.exe", "edge": "msedge.exe", "outlook": "outlook.exe"}
    return aliases.get(key, key + ".exe")


@dataclass
class Verdict:
    allowed: bool
    needs_confirmation: bool = False
    reason: str = ""


class RiskGate:
    """Decides, per action, whether it runs, needs a yes, or is refused.

    Reads the off-limits and always-ask app lists from settings on every call, so
    changes made in the app's Gear tab apply to the next action."""

    def __init__(self, settings: "Settings | None" = None) -> None:
        self.settings = settings

    def _apps(self, which: str) -> set[str]:
        if self.settings is None:
            return set()
        from .config import app_names

        return app_names(getattr(self.settings, which, ""))

    def launch(self, app: str) -> Verdict:
        """May a jumper open this app at all?"""
        off = self._apps("off_limits")
        if off and (_exe(app) in off or canonical_app(app) + ".exe" in off):
            return Verdict(False, reason=f"{app} is off-limits (Gear > Safety): agents never touch it")
        return Verdict(True)

    def assess(self, action: Action, node: Node | None, window: WindowInfo | None) -> Verdict:
        verb = action.verb
        process = (window.process if window else "").lower()
        if process and process in self._apps("off_limits"):
            return Verdict(False, reason=f"{window.process if window else process} is off-limits (Gear > Safety): agents never touch it")
        if verb in TYPING_VERBS and node is not None and node.password:
            return Verdict(False, reason="Formation never types into password fields: ask the user to enter it")
        if process and process in self._apps("always_ask") and verb in ACTING_VERBS | TYPING_VERBS:
            return Verdict(True, True, f"you asked to approve every action in {window.process if window else process}")
        if verb not in ACTING_VERBS:
            return Verdict(True)
        title = window.title if window else ""
        if verb == "key":
            keys = (action.word or "").lower()
            name = node.name if node is not None else ""
            mail_send = keys != "enter" and keys != "return" and any(w in title.lower() for w in MAIL_TITLES)
            boxed = bool(MESSAGE_BOX.search(name or "")) and not SEARCH_BOX.search(name or "")
            if keys in SEND_KEYS and (process in CHAT_PROCESSES or enter_sends(process, title, name) or mail_send or boxed):
                where = (title.split(" - ")[0] or window.process) if window else "this app"
                return Verdict(True, True, f"pressing {keys} in {where} may send a message")
            if keys in {"shift+delete", "shift+del"}:
                return Verdict(True, True, "shift+delete deletes permanently")
            return Verdict(True)
        if verb == "close":
            return Verdict(True)
        label = " ".join(filter(None, [node.name if node else "", node.automation_id if node else ""]))
        if verb == "select" and action.text:
            label += " " + action.text
        if RISKY_WORDS.search(label):
            word = RISKY_WORDS.search(label).group(0)
            return Verdict(True, True, f'"{(node.name if node else "") or word}" looks like a {word.lower()} action')
        if node is not None and CONFIRM_BUTTONS.match((node.name or "").strip()) and RISKY_WORDS.search(title):
            return Verdict(True, True, f'confirms "{title}"')
        return Verdict(True)


@dataclass
class ConfirmRequest:
    cid: int
    jumper: str
    action: str
    target: str
    reason: str
    context: dict[str, Any] = field(default_factory=dict)


ConfirmHandler = Callable[[ConfirmRequest], bool]


class ConfirmBroker:
    """Routes confirmations to whoever is watching: terminal, dashboard or nobody.

    mode "ask" asks the handler (and refuses when there is none), "yes"
    approves everything (passwords stay refused) and "no" refuses everything.
    """

    def __init__(self, bus: EventBus, mode: str = "ask") -> None:
        self.bus = bus
        self.mode = mode
        self.handler: ConfirmHandler | None = None
        self._ids = itertools.count(1)
        self._lock = threading.Lock()
        self._pending: dict[int, tuple[threading.Event, list[bool]]] = {}

    def request(self, jumper: str, action: str, target: str, reason: str, stop: threading.Event | None = None, **context: Any) -> bool:
        """Ask whoever is watching. context carries the evidence shown with the question:
        the jumper's title and job, the app and window, and its last steps."""
        cid = next(self._ids)
        req = ConfirmRequest(cid, jumper, action, target, reason, dict(context))
        auto = self.mode if self.mode in {"yes", "no"} else None  # answered by settings, nobody is asked
        self.bus.emit("confirm.request", jumper, cid=cid, action=action, target=target, reason=reason, auto=auto, **context)
        if self.mode == "yes":
            allowed = True
        elif self.mode == "no":
            allowed = False
        elif self.handler is not None:
            with self._lock:  # one question at a time, even with many jumpers
                allowed = bool(self.handler(req))
        else:
            allowed = self._wait_for_response(cid, stop)
        self.bus.emit("confirm.response", jumper, cid=cid, allow=allowed, auto=auto)
        return allowed

    # Dashboard flow: the request event goes out, an answer comes back through respond().
    def _wait_for_response(self, cid: int, stop: threading.Event | None, timeout: float = 180.0) -> bool:
        if not getattr(self, "remote", False):
            return False
        done = threading.Event()
        box: list[bool] = []
        with self._lock:
            self._pending[cid] = (done, box)
        waited = 0.0
        while waited < timeout and not done.is_set():
            if stop is not None and stop.is_set():
                break
            done.wait(0.25)
            waited += 0.25
        with self._lock:
            self._pending.pop(cid, None)
        return bool(box and box[0])

    def respond(self, cid: int, allow: bool) -> bool:
        with self._lock:
            entry = self._pending.get(cid)
        if not entry:
            return False
        done, box = entry
        box.append(bool(allow))
        done.set()
        return True
