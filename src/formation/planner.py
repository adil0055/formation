"""The base: turns one request into parallel jobs for the jumpers."""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from typing import Any

from .llm import Message, Provider
from .prompts import PLANNER_USER, planner_system
from .snapshot import WindowInfo


@dataclass
class JumperSpec:
    id: str
    title: str
    task: str
    window: int | None = None  # an open window to take over
    launch: str | None = None  # or an app to open
    after: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {"id": self.id, "title": self.title, "task": self.task, "window": self.window, "launch": self.launch, "after": self.after}


@dataclass
class Plan:
    jumpers: list[JumperSpec]
    reply: str = ""
    ms: float = 0.0
    tokens_in: int = 0
    tokens_out: int = 0
    raw: str = ""
    fallback: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {"jumpers": [j.to_dict() for j in self.jumpers], "reply": self.reply, "ms": round(self.ms), "fallback": self.fallback}


def extract_json(text: str) -> Any:
    """The first JSON object in a reply, tolerating code fences and chatter."""
    text = re.sub(r"```(?:json)?", "", text)
    start = text.find("{")
    while start != -1:
        depth, in_str, esc = 0, False, False
        for i in range(start, len(text)):
            ch = text[i]
            if in_str:
                if esc:
                    esc = False
                elif ch == "\\":
                    esc = True
                elif ch == '"':
                    in_str = False
                continue
            if ch == '"':
                in_str = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    candidate = text[start : i + 1]
                    try:
                        return json.loads(candidate)
                    except json.JSONDecodeError:
                        try:
                            return json.loads(re.sub(r",\s*([}\]])", r"\1", candidate))
                        except json.JSONDecodeError:
                            break
        start = text.find("{", start + 1)
    raise ValueError("no JSON object in the planner reply")


def window_listing(windows: list[WindowInfo]) -> str:
    if not windows:
        return "(none)"
    rows = []
    for i, w in enumerate(windows, 1):
        flags = " (minimized)" if w.minimized else ""
        flags += " (in front)" if w.foreground else ""
        rows.append(f"w{i}: {w.short()}{flags}")
    return "\n".join(rows)


def solo_plan(request: str) -> Plan:
    return Plan([JumperSpec("j1", request[:48], request)], fallback=True)


class Planner:
    def __init__(self, provider: Provider, max_jumpers: int = 4) -> None:
        self.provider = provider
        self.max_jumpers = max_jumpers

    def plan(self, request: str, windows: list[WindowInfo]) -> Plan:
        started = time.perf_counter()
        prompt = PLANNER_USER.format(request=request.strip(), windows=window_listing(windows), max_jumpers=self.max_jumpers)
        reply = self.provider.chat(planner_system(self.max_jumpers), [Message("user", prompt)], max_tokens=1200)
        try:
            data = extract_json(reply.text)
            plan = self.normalize(data, request, windows)
        except (ValueError, TypeError, AttributeError):
            plan = solo_plan(request)
        plan.raw = reply.text
        plan.ms = (time.perf_counter() - started) * 1000
        plan.tokens_in, plan.tokens_out = reply.input_tokens, reply.output_tokens
        return plan

    def normalize(self, data: Any, request: str, windows: list[WindowInfo]) -> Plan:
        if not isinstance(data, dict):
            raise ValueError("plan is not an object")
        reply = str(data.get("reply") or "").strip()
        raw_jumpers = data.get("jumpers") or []
        if not isinstance(raw_jumpers, list):
            raise ValueError("jumpers is not a list")
        specs: list[JumperSpec] = []
        by_window: dict[int, JumperSpec] = {}
        seen_ids: set[str] = set()
        for n, item in enumerate(raw_jumpers, 1):
            if not isinstance(item, dict):
                continue
            task = str(item.get("task") or "").strip()
            if not task:
                continue
            jid = re.sub(r"[^A-Za-z0-9_-]", "", str(item.get("id") or f"j{n}")) or f"j{n}"
            while jid in seen_ids:
                jid += "x"
            window = self._window_id(item.get("window"), windows)
            launch = item.get("launch")
            launch = str(launch).strip() if launch and str(launch).strip().lower() not in {"null", "none"} else None
            title = str(item.get("title") or task[:40]).strip()[:60]
            after = [str(a) for a in (item.get("after") or []) if isinstance(a, (str, int))]
            if window is not None and window in by_window:
                # One window, one jumper: fold the work into the jumper that has it.
                owner = by_window[window]
                owner.task = f"{owner.task}\nThen: {task}"
                owner.after = sorted(set(owner.after) | set(after))
                continue
            spec = JumperSpec(jid, title, task, window, None if window is not None else launch, after)
            seen_ids.add(jid)
            specs.append(spec)
            if window is not None:
                by_window[window] = spec
        if not specs:
            if reply:
                return Plan([], reply=reply)
            raise ValueError("plan has no jumpers")
        while len(specs) > self.max_jumpers:
            extra = specs.pop()
            specs[-1].task += f"\nAlso: {extra.task}"
        ids = {s.id for s in specs}
        for spec in specs:
            spec.after = [a for a in spec.after if a in ids and a != spec.id]
        self._break_cycles(specs)
        return Plan(specs, reply=reply)

    @staticmethod
    def _window_id(value: Any, windows: list[WindowInfo]) -> int | None:
        if value is None:
            return None
        text = str(value).strip().lower()
        m = re.fullmatch(r"w?(\d+)", text)
        if m:
            index = int(m.group(1)) - 1
            if 0 <= index < len(windows):
                return windows[index].id
            for w in windows:  # a raw window handle
                if w.id == int(m.group(1)):
                    return w.id
        return None

    @staticmethod
    def _break_cycles(specs: list[JumperSpec]) -> None:
        by_id = {s.id: s for s in specs}
        state: dict[str, int] = {}

        def visit(sid: str) -> None:
            state[sid] = 1
            spec = by_id[sid]
            for dep in list(spec.after):
                if state.get(dep) == 1:
                    spec.after.remove(dep)  # a cycle: drop the back edge
                elif state.get(dep) is None:
                    visit(dep)
            state[sid] = 2

        for spec in specs:
            if state.get(spec.id) is None:
                visit(spec.id)
