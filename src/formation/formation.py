"""The formation: plan once, then every jumper flies at the same time."""

from __future__ import annotations

import os

import dataclasses
import re
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from .config import Settings
from .desktop.base import Desktop, WindowClaims
from .events import Event, EventBus
from .jumper import Jumper, JumperResult
from .llm import Provider, auto_spec, make_provider
from .memory import MuscleMemory
from .planner import JumperSpec, Plan, Planner, solo_plan
from .prompts import jumper_system, planner_system
from .safety import CANON, ConfirmBroker, RiskGate, canonical_app  # noqa: F401 - canonical_app is re-exported
from .skills import SkillBook

# Jumpers A to H: vermilion, sun, pink, white, sky, mint, lilac, orange (the brand's smoke colors).
COLORS = ["#FF4B1F", "#FFC425", "#FF7CC6", "#FFFFFF", "#6FA8FF", "#5EE6A0", "#B9A4FF", "#FF9A3D"]
LETTERS = "ABCDEFGH"
MARKS = {"done": "✓", "failed": "✗", "asked": "?", "stopped": "■", "error": "!"}


# Apps a request names in so many words, so they can open while the planner thinks.
APP_WORDS = [
    ("calculator", r"\bcalculator\b|\bcalc\b"),
    ("excel", r"\bexcel\b|\bspreadsheet\b"),
    ("word", r"\b(?:in|into|with|using|open|microsoft|ms)\s+word\b|\bword\s+(?:doc|docs|document|file)\b"),
    ("notepad", r"\bnotepad\b"),
    ("paint", r"\bms\s?paint\b|\bin paint\b|\bopen paint\b"),
    ("powerpoint", r"\bpowerpoint\b"),
    # web apps, in Formation's browser (signed in once with `formation signin`)
    ("gmail", r"\bgmail\b"),
    ("google calendar", r"\bgoogle calendar\b|\bgcal\b"),
    ("google docs", r"\bgoogle docs?\b"),
    ("google sheets", r"\bgoogle sheets?\b"),
    ("notion", r"\b(?:in|into|to|on|from|open)\s+notion\b|\bnotion\s+(?:page|doc|docs|database|wiki|workspace)\b"),
    ("slack", r"\b(?:in|into|to|on|from|open)\s+slack\b|\bslack\s+(?:channel|message|thread|dm)\b"),
    ("linear", r"\b(?:in|into|to|on|from|open)\s+linear\b|\blinear\s+(?:issue|ticket|project|cycle|board)s?\b"),
    ("github", r"\bgithub\b"),
    ("figma", r"\bfigma\b"),
    ("hubspot", r"\bhubspot\b"),
    # Formation's practice apps
    ("practice inbox", r"\bpractice inbox\b"),
    ("practice issues", r"\bpractice issues\b|\bpractice (?:issue )?tracker\b"),
    ("practice docs", r"\bpractice docs?\b"),
    ("practice chat", r"\bpractice chat\b"),
]
WEB_WORDS = re.compile(r"https?://|www\.|wikipedia|\bwebsite\b|\bweb ?page\b|\bgoogle\b|\bbrowser\b|\bedge\b|\bchrome\b|\.com\b", re.I)
MULTI_JOB = re.compile(r"\n|;|\b\d\)|\bat the same time\b|\bmeanwhile\b|\bsimultaneously\b|\bin parallel\b|\balso\b|\band then\b", re.I)


def mentioned_apps(request: str) -> list[str]:
    found: list[str] = []
    for app, pattern in APP_WORDS:
        if re.search(pattern, request, re.I) and app not in found:
            found.append(app)
    return found


class Busy(RuntimeError):
    """A formation is already planning or flying."""


class Controls:
    """Hold, take over or stop one jumper while the rest keep flying.

    Every jumper gets its own stop event (set by Stop all too) and a "free"
    event: cleared while it is held. A held jumper finishes the step in hand,
    drops the commands it had not run yet, and waits; when it resumes it looks
    at its window again, told that the user may have changed it.
    """

    def __init__(self, bus: EventBus) -> None:
        self.bus = bus
        self._lock = threading.Lock()
        self._stops: dict[str, threading.Event] = {}
        self._free: dict[str, threading.Event] = {}
        self._taken: set[str] = set()
        self._was_taken: set[str] = set()
        self._all = threading.Event()

    def reset(self, stop_all: threading.Event, ids: list[str]) -> None:
        with self._lock:
            self._all = stop_all
            self._stops = {jid: threading.Event() for jid in ids}
            self._free = {jid: threading.Event() for jid in ids}
            for ev in self._free.values():
                ev.set()
            self._taken.clear()
            self._was_taken.clear()

    def ids(self) -> list[str]:
        with self._lock:
            return list(self._stops)

    def stop_event(self, jid: str) -> threading.Event:
        with self._lock:
            ev = self._stops.get(jid)
            if ev is None:
                ev = self._stops[jid] = threading.Event()
                self._free.setdefault(jid, threading.Event()).set()
            if self._all.is_set():
                ev.set()
            return ev

    def stop_all(self) -> None:
        with self._lock:
            stops, frees = list(self._stops.values()), list(self._free.values())
        for ev in stops:
            ev.set()
        for ev in frees:
            ev.set()  # wake held jumpers so they can stop

    def pull(self, jid: str) -> bool:
        """Stop one jumper; the others keep flying."""
        with self._lock:
            stop, free = self._stops.get(jid), self._free.get(jid)
        if stop is None or stop.is_set():
            return False
        stop.set()
        if free is not None:
            free.set()
        self.bus.emit("jumper.pulled", jid)
        return True

    def hold(self, jid: str, on: bool, takeover: bool = False) -> list[str]:
        """Hold (on) or resume (off) one jumper, or every jumper with jid "*". Returns who changed."""
        with self._lock:
            ids = list(self._stops) if jid == "*" else ([jid] if jid in self._stops else [])
            changed = []
            for j in ids:
                if self._stops[j].is_set():
                    continue
                free = self._free[j]
                if on:
                    was = not free.is_set()
                    if takeover:
                        self._taken.add(j)
                        self._was_taken.add(j)
                    if was and not takeover:
                        continue
                    free.clear()
                else:
                    if free.is_set():
                        continue
                    self._taken.discard(j)
                    free.set()
                changed.append(j)
        for j in changed:
            self.bus.emit("jumper.hold", j, on=on, takeover=bool(on and takeover))
        return changed

    def held(self, jid: str) -> bool:
        free = self._free.get(jid)
        return free is not None and not free.is_set()

    def taken(self, jid: str) -> bool:
        return jid in self._taken

    def wait(self, jid: str) -> bool:
        """Block while jid is held. Returns True if it waited, and whether the user
        took the controls is then available from consume_taken()."""
        free = self._free.get(jid)
        if free is None or free.is_set():
            return False
        stop = self.stop_event(jid)
        while not free.wait(0.2):
            if stop.is_set():
                break
        return True

    def consume_taken(self, jid: str) -> bool:
        with self._lock:
            was = jid in self._was_taken
            self._was_taken.discard(jid)
            return was


def plan_from_dict(data: dict[str, Any], max_jumpers: int = 8) -> Plan:
    """A plan sent back by the app after you reviewed (and maybe edited) it."""
    jumpers: list[JumperSpec] = []
    seen: set[str] = set()
    for raw in list(data.get("jumpers") or [])[: max(1, max_jumpers)]:
        if not isinstance(raw, dict):
            continue
        jid = str(raw.get("id") or f"j{len(jumpers) + 1}").strip()[:16] or f"j{len(jumpers) + 1}"
        task = str(raw.get("task") or "").strip()[:2000]
        if jid in seen or not task:
            continue
        seen.add(jid)
        title = str(raw.get("title") or task[:48]).strip()[:80]
        window = raw.get("window")
        window = int(window) if isinstance(window, (int, float)) or (isinstance(window, str) and window.isdigit()) else None
        launch = str(raw["launch"]).strip()[:80] if raw.get("launch") else None
        after = [str(a) for a in (raw.get("after") or []) if isinstance(a, (str, int))]
        jumpers.append(JumperSpec(jid, title, task, window, launch, after))
    ids = {j.id for j in jumpers}
    for j in jumpers:
        j.after = [a for a in j.after if a in ids and a != j.id]
    return Plan(jumpers, reply=str(data.get("reply") or "")[:2000])


@dataclass
class FormationResult:
    request: str
    reply: str
    plan: Plan
    results: list[JumperResult]
    ms: float

    @property
    def ok(self) -> bool:
        return bool(self.results) and all(r.status == "done" for r in self.results)

    @property
    def tokens(self) -> int:
        return self.plan.tokens_in + self.plan.tokens_out + sum(r.tokens_in + r.tokens_out for r in self.results)

    @property
    def speedup(self) -> float:
        """How much faster than the same jumpers flying one after another."""
        if len(self.results) < 2 or self.ms <= 0:
            return 1.0
        serial = self.plan.ms + sum(r.ms for r in self.results)
        return serial / self.ms

    def summary(self) -> str:
        if not self.results:
            return self.reply or "Nothing to do."
        lines = []
        for r in self.results:
            memo = " (from muscle memory)" if r.from_memory else ""
            lines.append(f"{MARKS.get(r.status, '·')} {r.title}: {r.answer}{memo}")
        return "\n".join(lines)

    def to_dict(self) -> dict[str, Any]:
        return {
            "request": self.request,
            "reply": self.reply,
            "ok": self.ok,
            "ms": round(self.ms),
            "speedup": round(self.speedup, 2),
            "tokens": self.tokens,
            "plan": self.plan.to_dict(),
            "results": [r.to_dict() for r in self.results],
            "summary": self.summary(),
        }


class Formation:
    def __init__(
        self,
        desktop: Desktop,
        settings: Settings,
        bus: EventBus | None = None,
        broker: ConfirmBroker | None = None,
        provider_factory: Callable[[str], Provider] | None = None,
    ) -> None:
        self.desktop = desktop
        self.settings = settings
        self.bus = bus or EventBus()
        self.broker = broker or ConfirmBroker(self.bus, settings.confirm)
        self.gate = RiskGate(settings)
        os.environ["FORMATION_BROWSER"] = settings.browser  # the launcher reads it (desktop/windows/apps.py)
        self.controls = Controls(self.bus)
        self.memory = MuscleMemory(settings.memory_path, settings.memory)
        self.skills = SkillBook([settings.skills_dir, Path.cwd() / ".formation" / "skills"])
        self.claims = WindowClaims()
        self.stop_event = threading.Event()
        self.model_spec = settings.model or auto_spec()[0]
        self.planner_spec = settings.planner_model or self.model_spec
        self._factory = provider_factory or make_provider
        self._run_lock = threading.Lock()
        self.running = False
        self.planning = False  # a plan-first request is with the planner
        self.tile_avoid: str | None = None  # title of a window tiling must leave alone (the dashboard)
        self._prelaunched: dict[str, dict] = {}
        self._prelaunch_lock = threading.Lock()

    def stop(self, reason: str = "stopped") -> None:
        if not self.stop_event.is_set():
            self.stop_event.set()
            self.controls.stop_all()
            self.bus.emit("formation.stopping", reason=reason)

    def apply_settings(self) -> None:
        """Settings changed (the app's Gear tab): update what copied them at start."""
        self.model_spec = self.settings.model or auto_spec()[0]
        self.planner_spec = self.settings.planner_model or self.model_spec
        self.broker.mode = self.settings.confirm
        self.memory.enabled = self.settings.memory
        os.environ["FORMATION_BROWSER"] = self.settings.browser
        focus = getattr(self.desktop, "focus", None)
        if focus is not None and hasattr(focus, "mode"):
            focus.mode = self.settings.focus

    # ---------------------------------------------------------------- plan
    def plan_only(self, request: str) -> Plan:
        """Plan first: the jobs, without flying them. The app shows the plan for
        review; run(request, plan=...) flies it as approved."""
        if not self._run_lock.acquire(blocking=False):
            raise Busy("a formation is already flying")
        try:
            self.planning = True
            self.prewarm()
            return self._plan(request)
        finally:
            self.planning = False
            self._run_lock.release()

    # ---------------------------------------------------------------- run
    def run(
        self,
        request: str,
        *,
        solo: bool = False,
        plan: Plan | None = None,
        factory: Callable[[str], Provider] | None = None,
        overrides: dict[str, Any] | None = None,
        model_label: str | None = None,
    ) -> FormationResult:
        """Plan (unless a plan is given) and fly. factory, overrides and model_label
        change the brain and settings for this run only (the practice jump uses them)."""
        with self._run_lock:
            saved = {key: getattr(self.settings, key) for key in (overrides or {})}
            saved_brain = (self._factory, self.model_spec, self.planner_spec, self.broker.mode, self.memory.enabled)
            for key, value in (overrides or {}).items():
                setattr(self.settings, key, value)
            if overrides and "confirm" in overrides:
                self.broker.mode = overrides["confirm"]
            if overrides and "memory" in overrides:
                self.memory.enabled = bool(overrides["memory"])
            if factory is not None:
                self._factory = factory
            if model_label:
                self.model_spec = self.planner_spec = model_label
            try:
                return self._run(request, solo, plan)
            finally:
                for key, value in saved.items():
                    setattr(self.settings, key, value)
                self._factory, self.model_spec, self.planner_spec, self.broker.mode, self.memory.enabled = saved_brain

    def _run(self, request: str, solo: bool, plan: Plan | None) -> FormationResult:
        self.running = True
        self.stop_event.clear()
        self.controls.reset(self.stop_event, [])
        started = time.perf_counter()
        tiler = self._tiler() if self.settings.tile else None
        try:
            self.desktop.remember_user_window()
            self.bus.emit(
                "formation.start",
                request=request,
                model=self.model_spec,
                planner=self.planner_spec,
                dry_run=self.settings.dry_run,
                max_jumpers=self.settings.max_jumpers,
            )
            self.prewarm()
            if plan is None and not solo:
                self._prelaunch(request)
            if plan is None:
                plan = solo_plan(request) if solo else self._plan(request)
            self.bus.emit("plan.done", **plan.to_dict(), tokens_in=plan.tokens_in, tokens_out=plan.tokens_out)
            results = self._fly(plan) if plan.jumpers else []
            result = FormationResult(request, plan.reply, plan, results, (time.perf_counter() - started) * 1000)
            if result.ok and not plan.fallback and request.strip():
                self.memory.save_plan(request, plan.to_dict())
            self.bus.emit("formation.done", **result.to_dict())
            return result
        finally:
            self._close_prelaunched()
            if tiler:
                tiler()
            self.running = False

    def _plan(self, request: str) -> Plan:
        cached = self.memory.get_plan(request)
        if cached:
            specs = [
                JumperSpec(
                    id=str(j["id"]),
                    title=str(j.get("title") or j["id"]),
                    task=str(j["task"]),
                    window=None,
                    launch=j.get("launch"),
                    after=list(j.get("after") or []),
                )
                for j in cached["jumpers"]
            ]
            self.bus.emit("plan.memory", jumpers=len(specs))
            return Plan(specs, reply=cached.get("reply", ""))
        fast = self._fast_plan(request)
        if fast is not None:
            self.bus.emit("plan.fast", jumpers=1)
            return fast
        claimed = self.claims.claimed()
        windows = [w for w in self.desktop.list_windows() if w.id not in claimed]
        self.bus.emit("plan.start", windows=len(windows))
        provider = self._factory(self.planner_spec)
        try:
            return Planner(provider, self.settings.max_jumpers).plan(request, windows)
        finally:
            provider.close()

    # ------------------------------------------------------------ speed
    def prewarm(self) -> None:
        """Start model sessions before they are needed: the planner's, and one per
        jumper while the planner thinks. Only the Claude Code CLI needs it."""
        if not self.settings.prewarm:
            return
        try:
            self._factory(self.planner_spec).warm(planner_system(self.settings.max_jumpers), 1)
            self._factory(self.model_spec).warm(jumper_system(), self.settings.max_jumpers)
        except Exception:  # noqa: BLE001 - warming is best effort
            pass

    def _fast_plan(self, request: str) -> Plan | None:
        """One app, one job: no planner call needed."""
        if not self.settings.fast_path:
            return None
        apps = mentioned_apps(request)
        if len(apps) != 1 or MULTI_JOB.search(request) or WEB_WORDS.search(request):
            return None
        words = request.strip().split()
        title = " ".join(words[:5]).rstrip(".,;:!?") + ("…" if len(words) > 5 else "")
        spec = JumperSpec(id="j1", title=title[:1].upper() + title[1:], task=request.strip(), window=None, launch=apps[0], after=[])
        return Plan([spec], reply="")

    def _prelaunch(self, request: str) -> None:
        """Open the apps the request names while the planner thinks; the jumpers that
        need them take them over, and the rest close when the run ends."""
        self._prelaunched = {}
        if not self.settings.prelaunch or self.settings.dry_run or self.desktop.name != "windows":
            return
        for app in mentioned_apps(request):
            slot: dict = {"windows": []}

            def open_app(app: str = app, slot: dict = slot) -> None:
                try:
                    info = self.desktop.launch(app, lambda w: self.claims.claim(w, "prelaunch"))
                    with self._prelaunch_lock:
                        slot["windows"].append(info)
                except Exception:  # noqa: BLE001 - the jumper will open it itself
                    pass

            slot["thread"] = threading.Thread(target=open_app, name=f"prelaunch-{app}", daemon=True)
            self._prelaunched[app] = slot
            slot["thread"].start()

    def _adopt_prelaunched(self, spec: JumperSpec) -> JumperSpec:
        slot = self._prelaunched.get(canonical_app(spec.launch)) if spec.launch else None
        if not slot:
            return spec
        slot["thread"].join(30)  # it may still be opening
        with self._prelaunch_lock:
            if not slot["windows"]:
                return spec
            info = slot["windows"].pop(0)
        if not self.claims.transfer(info.id, "prelaunch", spec.id):
            return spec
        return dataclasses.replace(spec, window=info.id, launch=None)

    def _close_prelaunched(self) -> None:
        for slot in self._prelaunched.values():
            slot["thread"].join(10)
            with self._prelaunch_lock:
                unused, slot["windows"] = list(slot["windows"]), []
            for info in unused:
                if self.claims.owner(info.id) == "prelaunch":
                    self.desktop.close_window(info.id)
        self.claims.release_all("prelaunch")
        self._prelaunched = {}

    def _fly(self, plan: Plan) -> list[JumperResult]:
        specs = self._ordered(plan.jumpers)
        colors = {spec.id: COLORS[i % len(COLORS)] for i, spec in enumerate(plan.jumpers)}
        self.controls.reset(self.stop_event, [spec.id for spec in plan.jumpers])
        futures: dict[str, Future[JumperResult]] = {}
        with ThreadPoolExecutor(max_workers=len(specs), thread_name_prefix="jumper") as pool:
            for spec in specs:
                deps = [futures[d] for d in spec.after if d in futures]
                futures[spec.id] = pool.submit(self._jump, spec, deps, colors[spec.id])
            done = {sid: fut.result() for sid, fut in futures.items()}
        return [done[spec.id] for spec in plan.jumpers]

    def _jump(self, spec: JumperSpec, deps: list[Future[JumperResult]], color: str) -> JumperResult:
        context = ""
        if deps:
            self.bus.emit("jumper.wait", spec.id, title=spec.title, color=color, after=spec.after)
            earlier = [f.result() for f in deps]
            rows = [f"- {r.id} ({r.title}): {r.status}: {r.answer}" for r in earlier]
            context = "Results from the jumpers you waited for:\n" + "\n".join(rows)
        if self.stop_event.is_set() or self.controls.stop_event(spec.id).is_set():
            result = JumperResult(spec.id, spec.title, "stopped", "stopped before it started", color=color)
            self.bus.emit("jumper.done", spec.id, **{k: v for k, v in result.to_dict().items() if k != "id"})
            return result
        spec = self._adopt_prelaunched(spec)
        try:
            provider = self._factory(self.model_spec)
        except Exception as exc:  # noqa: BLE001
            result = JumperResult(spec.id, spec.title, "error", f"model: {exc}", color=color)
            self.bus.emit("jumper.done", spec.id, **{k: v for k, v in result.to_dict().items() if k != "id"})
            return result
        jumper = Jumper(
            spec,
            desktop=self.desktop,
            provider=provider,
            bus=self.bus,
            gate=self.gate,
            broker=self.broker,
            memory=self.memory,
            skills=self.skills,
            claims=self.claims,
            stop=self.controls.stop_event(spec.id),
            settings=self.settings,
            color=color,
            context=context,
            controls=self.controls,
        )
        return jumper.run()

    @staticmethod
    def _ordered(specs: list[JumperSpec]) -> list[JumperSpec]:
        by_id = {s.id: s for s in specs}
        out: list[JumperSpec] = []
        seen: set[str] = set()

        def visit(spec: JumperSpec) -> None:
            if spec.id in seen:
                return
            seen.add(spec.id)
            for dep in spec.after:
                if dep in by_id:
                    visit(by_id[dep])
            out.append(spec)

        for spec in specs:
            visit(spec)
        return out

    def _tiler(self) -> Callable[[], None]:
        """Arrange the formation's windows side by side as jumpers take them."""
        windows: list[int] = []
        lock = threading.Lock()

        def on_event(event: Event) -> None:
            if event.kind == "jumper.window":
                with lock:
                    if event.data["window"] not in windows:
                        windows.append(event.data["window"])
                    current = list(windows)
                self.desktop.arrange(current, avoid=self.tile_avoid)

        return self.bus.subscribe(on_event)
