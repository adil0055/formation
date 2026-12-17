"""The command language agents write, one command per line.

    click 12
    type 7 "Quarterly totals\\nQ1: 4,210"
    select 4 "Green"
    key ctrl+s
    done "Saved the report"

Small models get it right, it streams, and every line is checked before it
runs. Refs ([12]) always come from the agent's latest view.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

# verb -> argument spec. ref: element number, text: quoted string, word: bare
# token, int: integer; a trailing ? marks an optional argument.
SPEC: dict[str, tuple[str, ...]] = {
    "click": ("ref",),
    "double": ("ref",),
    "right": ("ref",),
    "type": ("ref", "text"),
    "append": ("ref", "text"),
    "clear": ("ref",),
    "select": ("ref", "text?"),
    "check": ("ref",),
    "uncheck": ("ref",),
    "toggle": ("ref",),
    "expand": ("ref",),
    "collapse": ("ref",),
    "scroll": ("ref", "word?", "int?"),
    "reveal": ("ref",),
    "focus": ("ref",),
    "read": ("ref",),
    "find": ("text",),
    "key": ("keys",),
    "launch": ("text",),
    "close": ("ref?",),
    "wait": ("int?",),
    "look": (),
    "click_at": ("int", "int"),
    "say": ("text",),
    "done": ("text?",),
    "fail": ("text?",),
    "ask": ("text",),
}

ALIASES = {
    "press": "key",
    "hotkey": "key",
    "keys": "key",
    "set": "type",
    "fill": "type",
    "write": "type",
    "invoke": "click",
    "tap": "click",
    "open": "launch",
    "start": "launch",
    "choose": "select",
    "pick": "select",
    "sleep": "wait",
    "screenshot": "look",
    "search": "find",
    "finish": "done",
    "complete": "done",
    "doubleclick": "double",
    "double_click": "double",
    "rightclick": "right",
    "right_click": "right",
    "scroll_into_view": "reveal",
    "clickat": "click_at",
}

# Verbs that end the agent's turn (and maybe the job).
TERMINAL = frozenset({"done", "fail", "ask"})
# Verbs that only read; they never change an app.
PASSIVE = frozenset({"read", "find", "look", "say", "wait"})
# Verbs after which the rest of a batch is not run: the screen changed a lot.
BARRIERS = frozenset({"launch", "close", "expand"})

DIRECTIONS = frozenset({"up", "down", "left", "right"})

_REF = re.compile(r"^[\[#(]?(?:e|ref)?(\d{1,5})[\])]?[:,.]?$", re.I)
_LIST_PREFIX = re.compile(r"^\s*(?:[-*•>]+|\d{1,3}[.)])\s+")
_QUOTES = {'"': '"', "'": "'", "“": "”", "‘": "’", "`": "`"}
_ESCAPES = {"n": "\n", "t": "\t", '"': '"', "'": "'", "\\": "\\", "r": ""}


@dataclass
class Action:
    verb: str
    ref: int | None = None
    text: str | None = None
    word: str | None = None
    number: int | None = None
    x: int | None = None
    y: int | None = None
    target: str | None = None  # an element named in quotes instead of a number: type "B2" "120"
    raw: str = ""

    def describe(self) -> str:
        bits = [self.verb]
        if self.ref is not None:
            bits.append(str(self.ref))
        elif self.target is not None:
            bits.append('"' + self.target + '"')
        if self.word:
            bits.append(self.word)
        if self.x is not None and self.y is not None:
            bits.append(f"{self.x} {self.y}")
        if self.number is not None and self.verb not in {"click_at"}:
            bits.append(str(self.number))
        if self.text is not None:
            text = self.text if len(self.text) <= 60 else self.text[:57] + "..."
            bits.append('"' + text.replace("\n", "\\n") + '"')
        return " ".join(bits)

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"verb": self.verb}
        for key in ("ref", "text", "word", "number", "x", "y", "target"):
            value = getattr(self, key)
            if value is not None:
                out[key] = value
        return out

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Action":
        return cls(**{k: data.get(k) for k in ("verb", "ref", "text", "word", "number", "x", "y", "target")})


@dataclass
class Parsed:
    actions: list[Action] = field(default_factory=list)
    thoughts: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


def tokenize(line: str) -> list[tuple[str, bool]]:
    """Split on spaces, keeping quoted strings whole. Returns (token, quoted)."""
    out: list[tuple[str, bool]] = []
    i, n = 0, len(line)
    while i < n:
        ch = line[i]
        if ch.isspace():
            i += 1
            continue
        if ch in _QUOTES:
            close = _QUOTES[ch]
            i += 1
            buf: list[str] = []
            while i < n:
                c = line[i]
                if c == "\\" and i + 1 < n:
                    nxt = line[i + 1]
                    buf.append(_ESCAPES.get(nxt, "\\" + nxt))
                    i += 2
                    continue
                if c == close:
                    i += 1
                    break
                buf.append(c)
                i += 1
            out.append(("".join(buf), True))
            continue
        j = i
        while j < n and not line[j].isspace():
            j += 1
        out.append((line[i:j], False))
        i = j
    return out


def _ref(token: str) -> int | None:
    m = _REF.match(token.strip())
    return int(m.group(1)) if m else None


def _needs_text_after(spec: tuple[str, ...], rest: list[tuple[str, bool]], pos: int) -> bool:
    """A quoted token in the element slot is an element name, unless the verb
    takes text and this is the only quoted token left (then it is that text)."""
    takes_text = any(slot.startswith("text") for slot in spec[1:])
    if not takes_text:
        return True
    required = any(slot == "text" for slot in spec[1:])
    later_quoted = any(q for _, q in rest[pos + 1 :])
    return later_quoted or not required


def parse_line(line: str) -> Action | None:
    """Parse one command line. Raises ValueError with a readable reason."""
    raw = line.strip()
    tokens = tokenize(raw)
    if not tokens:
        return None
    verb = tokens[0][0].lower().rstrip(":")
    verb = ALIASES.get(verb, verb)
    if verb not in SPEC:
        raise ValueError(f"unknown command {tokens[0][0]!r}")
    action = Action(verb=verb, raw=raw)
    rest = tokens[1:]
    spec = SPEC[verb]

    if verb == "key":
        # "key 12 enter" presses on element 12 (a field of a web page: in the background);
        # "key enter" presses on whatever has the focus
        if len(rest) >= 2 and not rest[0][1] and rest[0][0].strip("[]").isdigit():
            action.ref = int(rest[0][0].strip("[]"))
            rest = rest[1:]
        elif len(rest) >= 2 and rest[0][1]:
            action.target = rest[0][0]  # key "Message #general" enter
            rest = rest[1:]
        parts = [t for t, _ in rest if t != "+"]
        if not parts:
            raise ValueError("key needs keys, e.g. key ctrl+s")
        action.word = re.sub(r"\++", "+", "+".join(parts)).strip("+").lower() or "plus"
        return action
    if verb == "click_at":
        nums = [t for t, q in rest if not q]
        try:
            action.x, action.y = int(float(nums[0])), int(float(nums[1]))
        except (IndexError, ValueError):
            raise ValueError("click_at needs X Y") from None
        return action

    pos = 0
    for slot in spec:
        optional = slot.endswith("?")
        kind = slot.rstrip("?")
        token = rest[pos] if pos < len(rest) else None
        if kind == "ref":
            if token is not None and token[1] and _needs_text_after(spec, rest, pos):
                action.target = token[0]  # element by name: click "Equals", type "B2" "120"
                pos += 1
                continue
            value = _ref(token[0]) if token and not token[1] else None
            if value is None:
                if optional:
                    continue
                raise ValueError(f"{verb} needs an element number or name, e.g. {verb} 12")
            action.ref = value
            pos += 1
        elif kind == "text":
            if token is None:
                if optional:
                    continue
                raise ValueError(f'{verb} needs quoted text, e.g. {verb} "..."')
            if token[1]:
                action.text = token[0]
                pos += 1
            else:
                # Unquoted: take the rest of the line as the text.
                action.text = " ".join(t for t, _ in rest[pos:])
                pos = len(rest)
        elif kind == "word":
            if token is not None and not token[1] and not token[0].lstrip("-").isdigit():
                action.word = token[0].lower()
                pos += 1
            elif not optional:
                raise ValueError(f"{verb} needs a word")
        elif kind == "int":
            if token is not None and not token[1]:
                try:
                    action.number = int(float(token[0]))
                    pos += 1
                except ValueError:
                    if not optional:
                        raise ValueError(f"{verb} needs a number") from None
            elif not optional:
                raise ValueError(f"{verb} needs a number")

    if verb == "scroll":
        action.word = action.word or "down"
        if action.word not in DIRECTIONS:
            raise ValueError("scroll direction must be up, down, left or right")
        action.number = max(1, min(action.number or 3, 50))
    if verb == "wait":
        action.number = max(50, min(action.number or 500, 5000))
    return action


def parse(text: str) -> Parsed:
    """Parse a model reply: command lines, # thoughts, and anything else."""
    out = Parsed()
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("```"):
            continue
        if stripped.startswith(("#", "//")):
            thought = stripped.lstrip("#/ ").strip()
            if thought:
                out.thoughts.append(thought)
            continue
        stripped = _LIST_PREFIX.sub("", stripped)
        try:
            action = parse_line(stripped)
        except ValueError as exc:
            out.errors.append(f"{stripped[:80]}: {exc}")
            continue
        if action:
            out.actions.append(action)
            if action.verb in TERMINAL:
                break
    return out


GRAMMAR = """click REF                 press a button, link, menu item, tab, list item or checkbox
double REF | right REF    double-click or right-click an element (briefly takes focus)
type REF "text"           replace the text in a field (\\n for a new line)
append REF "text"         add text at the end of a field or document
clear REF                 empty a field
select REF "option"       pick an option in a dropdown; select REF alone selects a list item
check REF | uncheck REF   set a checkbox
expand REF | collapse REF open or close a menu, tree item or dropdown
scroll REF down [N]       scroll an area (up, down, left, right)
reveal REF                scroll an element into view
read REF                  get the full text of an element next turn
find "text"               search all elements by name, including ones not shown
key KEYS                  press keys in your window: key ctrl+s, key enter, key alt+f4
key REF KEYS              press keys on one element: key 14 enter (in a web page: in the background)
launch "app"              open an app (notepad, calculator, paint, explorer, settings, edge, a URL ...); its window becomes yours
close REF                 close the window that holds element REF
wait MS                   let the app catch up (max 5000)
look                      get a screenshot of your windows next turn
click_at X Y              click a point of the last screenshot (only after look)
say "text"                tell the user something short
done "answer"             finish: the answer is what the user sees, with any result they asked for
fail "reason"             stop: the job cannot be done
ask "question"            stop and ask the user (passwords, missing details, decisions)
Any REF can also be an element's exact name in quotes: click "Equals", type "B2" "1200" (spreadsheet cells)."""
