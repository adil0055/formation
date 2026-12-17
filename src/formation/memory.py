"""Muscle memory: a job done once replays without the model.

After a jumper finishes a job, its steps are saved with a locator for every
element it touched (role, name, automation id, path). Next time the same job
comes in for the same app, the steps replay directly: each element is found
again in the fresh view and acted on, no model call. If the screen ends up
exactly as it did last time, the saved answer is reused: zero tokens. If not,
or if any element cannot be found, the model takes over from there.
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from .snapshot import normalize_task

REPLAYABLE = frozenset(
    {"click", "double", "right", "type", "append", "clear", "select", "check", "uncheck", "toggle", "expand", "collapse", "scroll", "reveal", "focus", "key", "launch", "close", "wait"}
)


@dataclass
class Routine:
    key: str
    task: str
    app: str
    steps: list[dict[str, Any]]
    answer: str = ""
    final_view: str = ""  # hash of the last view of the original run
    ms: float = 0.0
    tokens: int = 0
    created: float = field(default_factory=time.time)
    uses: int = 0
    last_used: float = 0.0


def view_hash(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:16]


def routine_key(task: str, app: str) -> str:
    return hashlib.sha1(f"{normalize_task(task)}|{app.strip().lower()}".encode("utf-8")).hexdigest()[:16]


class MuscleMemory:
    def __init__(self, path: Path, enabled: bool = True) -> None:
        self.path = path
        self.enabled = enabled
        self._lock = threading.Lock()
        self._data: dict[str, Routine] | None = None

    def _load(self) -> dict[str, Routine]:
        if self._data is None:
            self._data = {}
            if self.path.exists():
                try:
                    raw = json.loads(self.path.read_text(encoding="utf-8"))
                    for key, item in raw.get("routines", {}).items():
                        self._data[key] = Routine(**item)
                except (OSError, ValueError, TypeError):
                    self._data = {}
        return self._data

    def _flush(self) -> None:
        assert self._data is not None
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        payload = {"version": 1, "routines": {k: asdict(v) for k, v in self._data.items()}}
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, self.path)

    def get(self, task: str, app: str) -> Routine | None:
        if not self.enabled:
            return None
        with self._lock:
            return self._load().get(routine_key(task, app))

    def save(self, routine: Routine) -> None:
        if not self.enabled or not routine.steps:
            return
        with self._lock:
            data = self._load()
            old = data.get(routine.key)
            if old:
                routine.uses = old.uses
                routine.created = old.created
            data[routine.key] = routine
            self._flush()

    def used(self, key: str) -> None:
        with self._lock:
            routine = self._load().get(key)
            if routine:
                routine.uses += 1
                routine.last_used = time.time()
                self._flush()

    def forget(self, key: str) -> bool:
        with self._lock:
            data = self._load()
            matches = [k for k in data if k.startswith(key)]
            for k in matches:
                del data[k]
            if matches:
                self._flush()
            return bool(matches)

    def clear(self) -> int:
        with self._lock:
            data = self._load()
            count = len(data)
            data.clear()
            self._flush()
            return count

    def all(self) -> list[Routine]:
        with self._lock:
            return sorted(self._load().values(), key=lambda r: r.last_used or r.created, reverse=True)

    # Plans: the same request flies the same formation, so its jobs (and their
    # routines) match exactly, and the planner call is skipped too. Only plans
    # whose jumpers all open their own apps are kept: open windows change.
    def _plans_path(self) -> Path:
        return self.path.with_name("plans.json")

    def get_plan(self, request: str) -> dict[str, Any] | None:
        if not self.enabled:
            return None
        with self._lock:
            try:
                plans = json.loads(self._plans_path().read_text(encoding="utf-8"))
            except (OSError, ValueError):
                return None
            return plans.get(routine_key(request, "plan"))

    def save_plan(self, request: str, plan: dict[str, Any]) -> None:
        if not self.enabled or not plan.get("jumpers"):
            return
        if any(j.get("window") is not None or not j.get("launch") for j in plan["jumpers"]):
            return
        with self._lock:
            path = self._plans_path()
            try:
                plans = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                plans = {}
            plans[routine_key(request, "plan")] = {"jumpers": plan["jumpers"], "reply": plan.get("reply", "")}
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(plans, ensure_ascii=False, indent=1), encoding="utf-8")
            os.replace(tmp, path)

    def clear_plans(self) -> None:
        with self._lock:
            try:
                self._plans_path().unlink()
            except OSError:
                pass
