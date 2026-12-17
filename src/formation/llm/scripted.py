"""Scripted models: no network, fully predictable.

`ScriptedProvider` replays canned replies (tests). `DemoBrain` is a tiny
rule-based agent that solves the built-in demo jobs by reading the view the
way a model would, so anyone can watch a formation fly without a key.
"""

from __future__ import annotations

import json
import re
import time
from typing import Callable

from .base import Message, Provider, Reply


class ScriptedProvider(Provider):
    vendor = "scripted"
    supports_images = False

    def __init__(self, model: str = "default", replies: list[str] | None = None, fn: Callable[[str, list[Message]], str] | None = None) -> None:
        super().__init__(model)
        self.replies = list(replies or [])
        self.fn = fn
        self.calls: list[list[Message]] = []

    def fork(self) -> "ScriptedProvider":
        return ScriptedProvider(self.model, list(self.replies), self.fn)

    def chat(self, system: str, messages: list[Message], max_tokens: int = 700) -> Reply:
        self.calls.append(list(messages))
        if self.fn is not None:
            text = self.fn(system, messages)
        elif self.replies:
            text = self.replies.pop(0)
        else:
            text = 'fail "script ran out of replies"'
        return Reply(text=text, input_tokens=len(messages[-1].text) // 4, output_tokens=len(text) // 4, ms=1.0, model=self.spec)


_LINE = re.compile(r'^\s*(?:\[(\d+)\]\s+)?(\w+)(?:\s+"((?:[^"\\]|\\.)*)")?(.*)$')


def _elements(view: str) -> list[tuple[int | None, str, str, str]]:
    """(ref, role, name, rest) for every line of a rendered view."""
    out = []
    for line in view.splitlines():
        m = _LINE.match(line)
        if m:
            ref = int(m.group(1)) if m.group(1) else None
            out.append((ref, m.group(2), (m.group(3) or "").replace('\\"', '"'), m.group(4) or ""))
    return out


def _ref(view: str, role: str | None = None, name: str | None = None, aid_hint: str | None = None) -> int | None:
    for ref, r, n, _rest in _elements(view):
        if ref is None:
            continue
        if role and r != role:
            continue
        if name is not None and n.lower() != name.lower():
            continue
        return ref
    return None


def _ref_like(view: str, role: str, words: str) -> int | None:
    """The first element of this role whose name starts with these words."""
    for ref, r, n, _rest in _elements(view):
        if ref is not None and r == role and n.lower().startswith(words.lower()):
            return ref
    return None


def _q(text: str) -> str:
    """Text as a quoted command argument."""
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'


def _status(view: str, pattern: str) -> str | None:
    """The app's status line that starts with these words. A short toast can say the same
    ("Created ORB-143"): the status bar says it in full, so the longest line wins."""
    found = re.findall(r'text "(' + pattern + r'(?:[^"\\]|\\.)*)"', view)
    return max(found, key=len).replace('\\"', '"') if found else None


# The practice apps' jobs, by the words a request line starts with or names.
PRACTICE_JOB = [
    ("inbox", re.compile(r"practice inbox|^reply\b", re.I)),
    ("issues", re.compile(r"practice issues|^(file|create|open)\b.*\b(issue|bug)\b", re.I)),
    ("docs", re.compile(r"practice docs|^write\b.*\bnotes\b", re.I)),
    ("chat", re.compile(r"practice chat|^(post|tell)\b", re.I)),
]


def _practice_job(text: str) -> str | None:
    return next((app for app, pattern in PRACTICE_JOB if pattern.search(text.strip())), None)


def _after_colon(text: str) -> str:
    return text.split(":", 1)[1].strip() if ":" in text else text.strip()


def _issue_parts(task: str) -> tuple[str, str, str]:
    """'File an issue in practice issues: Title (High). Description' -> (title, priority, description)."""
    body = _after_colon(task)
    m = re.match(r"(.+?)\s*\((urgent|high|medium|low)\)\.?\s*(.*)$", body, re.I | re.S)
    if m:
        return m.group(1).strip(), m.group(2).title(), m.group(3).strip()
    title, _, rest = body.partition(". ")
    return title.strip(" ."), "", rest.strip()


def _notes_parts(task: str) -> tuple[str, str]:
    """'Write call notes in practice docs: Title. line / line' -> (title, body with new lines)."""
    title, _, rest = _after_colon(task).partition(". ")
    return title.strip(" ."), "\n".join(part.strip() for part in rest.split(" / ") if part.strip())


def _holds(view: str, ref: int, text: str) -> bool:
    """Does this field already hold the start of this text?"""
    want = re.sub(r"\W+", "", text).lower()[:16]
    for r, _role, _name, rest in _elements(view):
        if r == ref:
            return bool(want) and want in re.sub(r"\W+", "", rest).lower()
    return False


DIGITS = ["Zero", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine"]
OPS = {"+": "Plus", "-": "Minus", "*": "Multiply by", "x": "Multiply by", "/": "Divide by", ".": "Decimal separator"}


class DemoBrain(Provider):
    """Rule-based stand-in for a model, for the offline demo jobs.

    It flies the practice apps (reply in the inbox, file an issue, write notes in docs, post in
    chat: see demo.DEMO_REQUEST) and three older shapes the benchmark uses: calculator arithmetic
    ("calculate 18*7"), filling the form ("fill the form: name=Ada; color=Green; subscribe"), and
    writing into its text area ("write: ...").
    """

    vendor = "demo"
    supports_images = False

    def __init__(self, model: str = "brain", delay: float = 0.6) -> None:
        super().__init__(model)
        self.delay = delay
        self.state: dict[str, object] = {}

    def fork(self) -> "DemoBrain":
        return DemoBrain(self.model, self.delay)

    def chat(self, system: str, messages: list[Message], max_tokens: int = 700) -> Reply:
        time.sleep(self.delay)  # think time, so parallelism is visible
        view = messages[-1].text
        if "Split this request" in system or '"jumpers"' in system:
            text = self._plan(view)
        else:
            text = self._act(view)
        return Reply(text=text, input_tokens=len(view) // 4, output_tokens=len(text) // 4, ms=self.delay * 1000, model="demo-brain")

    # ------------------------------------------------------------ planner
    @staticmethod
    def _plan(view: str) -> str:
        m = re.search(r"Request:\s*(.+?)(?:\n\n|\Z)", view, re.S)
        request = (m.group(1) if m else view).strip()
        jumpers = []
        parts = [p.strip(" ;:.") for p in re.split(r"\n|\s\|\s|(?:^|[\s;])\(?\d{1,2}\)\s+", request)]
        parts = [p for p in parts if p and not re.search(r"\bat the same time\s*$|\bthese\s*$", p, re.I)]
        for i, part in enumerate(parts):
            expr = re.search(r"([\d.]+\s*(?:[-+*/x]\s*[\d.]+\s*)+)", part)
            practice = _practice_job(part)
            if practice == "inbox":
                who = re.search(r"reply to (.+?)(?:\s+in\b|\s+on\b|:)", part, re.I)
                app, title = "practice inbox", f"Reply to {who.group(1).strip()}" if who else "Reply"
            elif practice == "issues":
                app, title = "practice issues", f"File: {_issue_parts(part)[0]}"
            elif practice == "docs":
                app, title = "practice docs", f"Notes: {_notes_parts(part)[0]}"
            elif practice == "chat":
                channel = re.search(r"#([\w-]+)", part)
                app, title = "practice chat", f"Post in #{channel.group(1)}" if channel else "Post in chat"
            elif re.search(r"calculat", part, re.I) or expr:
                app, title = "calculator", f"Calculate {expr.group(1).strip() if expr else ''}".strip()
            elif part.lower().startswith("write"):
                app, title = "playground", "Write a note"
            else:
                app, title = "playground", "Fill in the form"
            jumpers.append({"id": f"j{i + 1}", "title": title, "task": part, "launch": app, "window": None, "after": []})
        return json.dumps({"jumpers": jumpers})

    # -------------------------------------------------------------- agent
    def _act(self, view: str) -> str:
        task_m = re.search(r"^Job:\s*(.+)$", view, re.M)
        task = task_m.group(1).strip() if task_m else ""
        step_m = re.search(r"^Step (\d+)", view, re.M)
        step = int(step_m.group(1)) if step_m else 1
        practice = _practice_job(task)
        if practice:
            return getattr(self, f"_{practice}")(task, view, step)
        if re.search(r"calculat|\d\s*[-+*/x]\s*\d", task, re.I):
            return self._calc(task, view, step)
        if task.lower().startswith("write"):
            return self._write(task, view, step)
        return self._form(task, view, step)

    # ----------------------------------------------------- the practice apps
    # Each looks at the view first, like a model would: a page still loading gets a short wait,
    # and a message still sitting in its box after a send means the person said no.
    def _inbox(self, task: str, view: str, step: int) -> str:
        sent = _status(view, "Sent a reply to ")
        if sent:
            return f"done {_q('Replied to ' + sent.removeprefix('Sent a reply to '))}"
        message = _after_colon(task)
        body = _ref(view, "edit", "Message Body")
        if body is not None and _holds(view, body, message):
            return 'done "The reply is written but not sent."'
        if step > 6:
            return 'fail "could not reply"'
        if body is None:
            who = re.search(r"reply to (.+?)(?:\s+in\b|\s+on\b|:)", task, re.I)
            thread = _ref_like(view, "button", who.group(1).strip() if who else "")
            return f"# open the thread\nclick {thread}" if thread else "# the inbox is still loading\nwait 500"
        send = _ref(view, "button", "Send")
        return f"# write the reply, then send it (a gear check)\ntype {body} {_q(message)}\nclick {send}"

    def _issues(self, task: str, view: str, step: int) -> str:
        created = _status(view, "Created ORB-")
        if created:
            return f"done {_q(created)}"
        if step > 6:
            return 'fail "the issue was not created"'
        title_box = _ref(view, "edit", "Issue title")
        if title_box is None:
            new = _ref(view, "button", "New issue")
            return f"# open a new issue\nclick {new}" if new else "# the tracker is still loading\nwait 500"
        title, priority, description = _issue_parts(task)
        lines = ["# fill in the issue, then create it", f"type {title_box} {_q(title)}"]
        desc = _ref(view, "edit", "Description")
        if desc and description:
            lines.append(f"type {desc} {_q(description)}")
        prio = _ref(view, "button", priority) if priority else None
        if prio:
            lines.append(f"click {prio}")
        lines.append(f"click {_ref(view, 'button', 'Create issue')}")
        return "\n".join(lines)

    def _docs(self, task: str, view: str, step: int) -> str:
        title, body = _notes_parts(task)
        page = _status(view, "Page ") or ""
        if title and page.startswith(f'Page "{title}"'):
            return f"done {_q(page)}"
        if step > 6:
            return 'fail "the notes are not written"'
        if page.startswith('Page "Untitled"'):
            title_box, content = _ref(view, "edit", "Page title"), _ref(view, "edit", "Page content")
            if title_box is None or content is None:
                return "# the page is still opening\nwait 500"
            return f"# the title, then the notes\ntype {title_box} {_q(title)}\ntype {content} {_q(body)}"
        new = _ref(view, "button", "New page")
        return f"# start a new page\nclick {new}" if new else "# docs are still loading\nwait 500"

    def _chat(self, task: str, view: str, step: int) -> str:
        posted = _status(view, "Posted in #")
        if posted:
            return f"done {_q(posted)}"
        channel = re.search(r"#([\w-]+)", task)
        name = channel.group(1) if channel else "general"
        message = _after_colon(task)
        box = _ref(view, "edit", f"Message #{name}")
        if box is not None and _holds(view, box, message):
            return 'done "The message is written but not posted."'
        if step > 6:
            return 'fail "could not post"'
        if box is None:
            button = _ref(view, "button", f"# {name}")
            return f"# open #{name}\nclick {button}" if button else "# chat is still loading\nwait 500"
        return f"# write it, then press enter on the box to post (a gear check)\ntype {box} {_q(message)}\nkey {box} enter"

    def _calc(self, task: str, view: str, step: int) -> str:
        display = re.search(r'Display is ([\-\d.,]+)', view)
        if step > 1 and display:
            return f'done "{task.split(":")[-1].strip()} = {display.group(1)}"'
        expr = re.search(r"([\d.]+\s*(?:[-+*/x]\s*[\d.]+\s*)+)", task)
        if not expr:
            return 'fail "no arithmetic in the job"'
        lines = ["# press the keys in order"]
        clear = _ref(view, "button", "Clear")
        if clear:
            lines.append(f"click {clear}")
        for ch in expr.group(1).replace(" ", ""):
            name = DIGITS[int(ch)] if ch.isdigit() else OPS.get(ch)
            ref = _ref(view, "button", name) if name else None
            if ref is None:
                return f'fail "no {name} button"'
            lines.append(f"click {ref}")
        eq = _ref(view, "button", "Equals")
        lines.append(f"click {eq}")
        return "\n".join(lines)

    def _write(self, task: str, view: str, step: int) -> str:
        body = task.split(":", 1)[1].strip() if ":" in task else task
        if step > 1:
            return f'done "wrote {len(body)} characters"'
        target = _ref(view, "edit", "Notes") or _ref(view, "document") or _ref(view, "edit")
        if target is None:
            return 'fail "no text area"'
        return f'type {target} "{body}"'

    def _form(self, task: str, view: str, step: int) -> str:
        if step > 1:
            status = re.search(r'text "(Submitted:[^"]*)"', view)
            return f'done "{status.group(1) if status else "form sent"}"'
        lines = ["# fill each field, then submit"]
        fields = task.split(":", 1)[1] if ":" in task else task
        for part in (p.strip() for p in fields.split(";") if p.strip()):
            if "=" in part:
                key, value = (s.strip() for s in part.split("=", 1))
                ref = _ref(view, None, key)
                if ref is None:
                    continue
                role = next((r for rf, r, _n, _rest in _elements(view) if rf == ref), "")
                if role == "combobox":
                    lines.append(f'select {ref} "{value}"')
                elif role == "list":
                    item = _ref(view, "listitem", value)
                    if item:
                        lines.append(f"select {item}")
                else:
                    lines.append(f'type {ref} "{value}"')
            else:
                box = next((rf for rf, r, n, _ in _elements(view) if rf and r == "checkbox" and part.lower() in n.lower()), None)
                item = _ref(view, "listitem", part)
                if box:
                    lines.append(f"check {box}")
                elif item:
                    lines.append(f"select {item}")
        submit = _ref(view, "button", "Submit")
        if submit:
            lines.append(f"click {submit}")
        return "\n".join(lines)
