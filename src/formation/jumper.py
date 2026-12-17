"""A jumper: one agent, one job, its own windows.

Loop: look at its windows (accessibility view) -> ask the model -> run the
commands it wrote, each one checked against ownership and the safety gate ->
repeat until done. Jobs done before replay from muscle memory first.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Any

from .actions import BARRIERS, TERMINAL, Action, parse
from .config import Settings
from .desktop.base import ActionResult, Capture, Desktop, DesktopError, ForegroundRefused, WindowClaims
from .events import EventBus
from .llm import Message, Provider, ProviderError
from .memory import REPLAYABLE, MuscleMemory, Routine, routine_key, view_hash
from .planner import JumperSpec
from .prompts import jumper_system
from .safety import ConfirmBroker, RiskGate, Verdict, app_family
from .skills import SkillBook
from .snapshot import Node, Snapshot, WindowInfo


class Stopped(Exception):
    pass


@dataclass
class JumperResult:
    id: str
    title: str
    status: str  # done | failed | asked | stopped | error
    answer: str = ""
    steps: int = 0
    actions: int = 0
    ms: float = 0.0
    tokens_in: int = 0
    tokens_out: int = 0
    from_memory: bool = False
    windows: list[int] = field(default_factory=list)
    color: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "status": self.status,
            "answer": self.answer,
            "steps": self.steps,
            "actions": self.actions,
            "ms": round(self.ms),
            "tokens_in": self.tokens_in,
            "tokens_out": self.tokens_out,
            "from_memory": self.from_memory,
            "windows": self.windows,
            "color": self.color,
        }


@dataclass
class Note:
    ok: bool
    text: str


def humanize(action: Action, node: Node | None, limit: int = 28) -> str:
    """'click "Equals"' rather than 'click 26': what people see on the overlay and dashboard."""
    verb = action.verb
    name = (node.name or node.automation_id or node.role) if node is not None else ""
    name = name if len(name) <= 32 else name[:31] + "…"
    if verb in {"type", "append"}:
        text = (action.text or "").replace("\n", " ")
        text = text if len(text) <= limit else text[: limit - 1] + "…"
        return f'{verb} "{text}" → {name}'
    if verb == "select" and action.text:
        return f'pick "{action.text}" in {name}'
    if verb == "scroll":
        return f"scroll {action.word} {name}"
    if verb == "key":
        return f"press {action.word}"
    if verb == "click_at":
        return f"click at {action.x},{action.y}"
    return f'{verb} "{name}"' if name else action.describe()


def _stable(view: str) -> str:
    """The view without what changes between identical runs: titles, focus."""
    return "\n".join(line for line in view.replace(" (focused)", "").splitlines() if not line.startswith("## window"))


class Jumper:
    def __init__(
        self,
        spec: JumperSpec,
        *,
        desktop: Desktop,
        provider: Provider,
        bus: EventBus,
        gate: RiskGate,
        broker: ConfirmBroker,
        memory: MuscleMemory,
        skills: SkillBook,
        claims: WindowClaims,
        stop: threading.Event,
        settings: Settings,
        color: str = "#4EA8FF",
        context: str = "",
        controls: Any = None,
    ) -> None:
        self.spec = spec
        self.id = spec.id
        self.desktop = desktop
        self.provider = provider
        self.bus = bus
        self.gate = gate
        self.broker = broker
        self.memory = memory
        self.skills = skills
        self.claims = claims
        self.stop = stop
        self.settings = settings
        self.color = color
        self.context = context
        self.controls = controls  # hold, take over, stop this one (formation.Controls)

        self.windows: list[int] = []
        self.trail: list[str] = []  # what it did, in plain words: evidence for gear checks
        self.planned_app = ""  # the app family its dive plan gave it ("" = any)
        self.allowed_apps: set[str] = set()  # apps outside the plan the user said yes to
        self.visible: set[int] = set()
        self.focus_window: int | None = None
        self.history: list[Message] = []
        self.notes: list[Note] = []
        self.finds: list[str] = []
        self.reads: list[str] = []
        self.want_look = False
        self.capture_info: Capture | None = None
        self.last_capture: Capture | None = None
        self.recorded: list[dict[str, Any]] = []
        self.used_coordinates = False
        self.status = "running"
        self.answer = ""
        self.final_view = ""
        self.step = 0
        self.actions_done = 0
        self.tokens_in = 0
        self.tokens_out = 0
        self.app_key = ""
        self.from_memory = False
        self.last_view = ""
        self.acted_last_turn = False
        self._system: str | None = None
        self._last_page = ""
        self._last_doc = ""

    # ================================================================ run
    def run(self) -> JumperResult:
        started = time.perf_counter()
        self.bus.emit(
            "jumper.start",
            self.id,
            title=self.spec.title,
            task=self.spec.task,
            color=self.color,
            launch=self.spec.launch,
            model=self.provider.spec,
        )
        try:
            self._take_windows()
            if not self._replay():
                self._loop()
        except Stopped:
            self.status, self.answer = "stopped", self.answer or "stopped by the user"
        except ProviderError as exc:
            self.status, self.answer = "error", f"model error: {exc}"
        except ForegroundRefused as exc:
            self.status, self.answer = "failed", str(exc)
        except DesktopError as exc:
            self.status, self.answer = "failed", str(exc)
        except Exception as exc:  # noqa: BLE001 - one jumper's crash must not take down the formation
            self.status, self.answer = "error", f"{type(exc).__name__}: {exc}"
        finally:
            try:
                self.provider.close()
            except Exception:  # noqa: BLE001
                pass
        ms = (time.perf_counter() - started) * 1000
        if self.status == "done" and not self.from_memory:
            self._remember(ms)
        result = JumperResult(
            id=self.id,
            title=self.spec.title,
            status=self.status,
            answer=self.answer,
            steps=self.step,
            actions=self.actions_done,
            ms=ms,
            tokens_in=self.tokens_in,
            tokens_out=self.tokens_out,
            from_memory=self.from_memory,
            windows=list(self.windows),
            color=self.color,
        )
        self.bus.emit("jumper.done", self.id, **{k: v for k, v in result.to_dict().items() if k != "id"})
        self.claims.release_all(self.id)
        return result

    # ============================================================ windows
    def _take_windows(self) -> None:
        if self.spec.window is not None:
            window = self.spec.window
            if not self.claims.claim(window, self.id):
                raise DesktopError("that window belongs to another jumper")
            info = self.desktop.window_info(window)
            if info is None:
                raise DesktopError("that window is gone")
            self.desktop.prepare(window)
            self._add_window(info)
            self.app_key = info.process.lower() or info.title.lower()
            self.planned_app = app_family(info.process)
        elif self.spec.launch:
            self.planned_app = app_family(self.spec.launch)
            info = self._launch(self.spec.launch)
            self.app_key = self.spec.launch.strip().lower()
        else:
            self.app_key = "desktop"

    def _launch(self, app: str) -> WindowInfo:
        self._check_stop()
        verdict = self.gate.launch(app)
        if not verdict.allowed:
            raise DesktopError(verdict.reason)
        self.bus.emit("jumper.launch", self.id, app=app)
        info = self.desktop.launch(app, lambda w: self.claims.claim(w, self.id))
        self._add_window(info)
        return info

    def _add_window(self, info: WindowInfo) -> None:
        if info.id not in self.windows:
            self.windows.append(info.id)
        self.focus_window = self.focus_window or info.id
        self.bus.emit(
            "jumper.window",
            self.id,
            window=info.id,
            title=info.title,
            process=info.process,
            rect=list(info.rect),
            color=self.color,
        )

    # ======================================================== observation
    def _check_stop(self) -> bool:
        """Raise Stopped when stopped. While held, wait; returns True when it waited,
        so the caller drops commands planned before the hold and looks again."""
        if self.stop.is_set():
            raise Stopped()
        if self.controls is None or not self.controls.held(self.id):
            return False
        self.controls.wait(self.id)
        if self.stop.is_set():
            raise Stopped()
        if self.controls.consume_taken(self.id):
            self.notes.append(Note(True, "the user took the controls of your window and gave it back: it may have changed, so read the view again and do not redo what is already done"))
        else:
            self.notes.append(Note(True, "the user held you for a moment: read the view again before acting"))
        self.acted_last_turn = False
        return True

    def _observe(self) -> Snapshot:
        self._check_stop()
        alive = [w for w in self.windows if self.desktop.is_alive(w)]
        for gone in [w for w in self.windows if w not in alive]:
            self.windows.remove(gone)
            self.claims.release(gone, self.id)
            if self.focus_window == gone:
                self.focus_window = alive[0] if alive else None
        ids = self.desktop.related(alive) if alive else []
        for extra in ids:
            if extra not in alive:
                self.claims.claim(extra, self.id)
        self.visible = set(ids)
        snap = self.desktop.snapshot(ids) if ids else Snapshot([], [])
        self.bus.emit("jumper.observe", self.id, step=self.step, ms=round(snap.ms, 1), elements=len(snap.nodes))
        return snap

    def _observation(self, snap: Snapshot, view: str) -> str:
        parts = [f"Job: {self.spec.task}"]
        if self.context:
            parts.append(self.context)
        parts.append(f"Step {self.step} of {self.settings.max_steps}. You are {self.id} ({self.spec.title}).")
        notes = self._app_notes(snap)
        if notes:
            parts.append("App notes:\n" + notes)
        page = self._page_text(snap)
        if page:
            parts.append(page)
        if self.notes:
            parts.append("Last commands:\n" + "\n".join(f"  {'ok' if n.ok else 'FAILED'}: {n.text}" for n in self.notes))
        if self.acted_last_turn and _stable(view) == _stable(self.last_view):
            parts.append("Note: the view did not change after your last commands.")
        for query in self.finds:
            parts.append(snap.render_found(query, snap.find(query)))
        parts.extend(self.reads)
        if self.capture_info is not None:
            w, h = self.capture_info.size
            parts.append(f"Screenshot attached: {w}x{h} pixels of your window. click_at X Y uses these pixels.")
        if not snap.windows:
            parts.append('You have no windows yet. Use launch "app" to open the app your job needs.')
        else:
            parts.append("Your windows:\n" + view)
        return "\n\n".join(parts)

    BROWSERS = frozenset({"msedge.exe", "chrome.exe", "firefox.exe", "brave.exe"})

    def _page_text(self, snap: Snapshot) -> str:
        """Text the accessibility tree does not show comes with the view: a web page when
        it opens (agents answer from it instead of scrolling), and a Word document when it
        changes (its page element shows no value, so agents could not see their own text)."""
        word = self._word_text(snap)
        if word:
            return word
        for node in snap.nodes:
            if node.role != "document" or not node.name:
                continue
            info = snap.window_of(node)
            if info is None or info.process.lower() not in self.BROWSERS or node.window not in self.visible:
                continue
            if node.name == self._last_page:
                return ""
            self._last_page = node.name
            try:
                result = self.desktop.execute(Action(verb="read"), node, snap, node.window)
            except Exception:  # noqa: BLE001
                return ""
            text = " ".join((result.output or "").split())
            if len(text) < 200:
                return ""
            ref = snap.ensure_ref(node)
            cut = text[:2500]
            more = f" (first 2,500 of {len(text):,} characters; read {ref} gives all of it)" if len(text) > 2500 else ""
            return f"Text of the page {node.name!r}{more}:\n{cut}"
        return ""

    def _word_text(self, snap: Snapshot) -> str:
        for node in snap.nodes:
            name = (node.name or "").lower()
            if node.role not in {"edit", "document"} or not (name.startswith("page ") and name.endswith(" content")):
                continue
            info = snap.window_of(node)
            if info is None or info.process.lower() != "winword.exe" or node.window not in self.visible:
                continue
            try:
                result = self.desktop.execute(Action(verb="read"), node, snap, node.window)
            except Exception:  # noqa: BLE001
                return ""
            text = (result.output or "").strip()
            if text == self._last_doc:
                return ""
            self._last_doc = text
            if not text:
                return "The Word document is empty."
            cut = text[:1500]
            more = f" (first 1,500 of {len(text):,} characters)" if len(text) > 1500 else ""
            return f"Text of the Word document{more}:\n{cut}"
        return ""

    def _images(self, snap: Snapshot) -> list[bytes]:
        self.capture_info = None
        mode = self.settings.vision
        if mode == "never" or not snap.windows:
            self.want_look = False
            return []
        sparse = len([n for n in snap.nodes if n.actionable()]) < 2
        want = self.want_look or mode == "always" or (mode == "auto" and sparse)
        self.want_look = False
        if not want:
            return []
        if not self.provider.supports_images:
            self.notes.append(Note(False, "look: this model cannot see screenshots"))
            return []
        target = self.focus_window if self.focus_window in self.visible else snap.windows[0].id
        cap = self.desktop.capture(target)
        if cap is None:
            return []
        self.capture_info = cap
        self.last_capture = cap
        return [cap.png]

    def _system_prompt(self, snap: Snapshot) -> str:
        return jumper_system()

    def _app_notes(self, snap: Snapshot) -> str:
        from .webapps import names_in_title

        names = [self.app_key] + [w.process for w in snap.windows]
        for w in snap.windows:
            names += names_in_title(w.title)  # web apps (Gmail, Notion ...) and practice apps, by title
        return self.skills.for_apps(names).strip()

    def _messages(self, current: Message) -> list[Message]:
        if self.provider.stateful:
            return self.history + [current]
        # Stateless models: the newest view in full, the last replies for continuity.
        recent = [m for m in self.history if m.role == "assistant"][-3:]
        out: list[Message] = []
        for reply in recent:
            out += [Message("user", "(earlier view omitted)"), reply]
        return out + [current]

    # =============================================================== loop
    def _loop(self) -> None:
        empty = 0
        while self.status == "running":
            self.step += 1
            if self.step > self.settings.max_steps:
                self.status, self.answer = "failed", f"ran out of steps ({self.settings.max_steps})"
                self.step -= 1
                break
            snap = self._observe()
            view = snap.render()
            images = self._images(snap)
            text = self._observation(snap, view)
            self.last_view = view
            self.notes, self.finds, self.reads = [], [], []
            current = Message("user", text, images)
            self.bus.emit("jumper.think", self.id, step=self.step)
            reply = self.provider.chat(self._system_prompt(snap), self._messages(current), max_tokens=700)
            held = self._check_stop()
            self.tokens_in += reply.input_tokens
            self.tokens_out += reply.output_tokens
            self.history += [Message("user", text), Message("assistant", reply.text)]
            parsed = parse(reply.text)
            self.bus.emit(
                "jumper.thought",
                self.id,
                step=self.step,
                ms=round(reply.ms),
                tokens_in=reply.input_tokens,
                tokens_out=reply.output_tokens,
                thoughts=parsed.thoughts,
                commands=[a.describe() for a in parsed.actions],
            )
            if held:
                self.notes.append(Note(False, "none of those commands ran: you were held before they could"))
                continue
            for error in parsed.errors:
                self.notes.append(Note(False, error))
            if not parsed.actions:
                empty += 1
                if empty >= 3:
                    self.status, self.answer = "failed", "the model stopped giving commands"
                    break
                self.notes.append(Note(False, "no commands in your reply: answer with command lines only"))
                self.acted_last_turn = False
                continue
            empty = 0
            self._run_batch(parsed.actions, snap)

    def _run_batch(self, actions: list[Action], snap: Snapshot) -> None:
        self.acted_last_turn = False
        for i, action in enumerate(actions):
            if self._check_stop():
                left = len([a for a in actions[i:] if a.verb not in TERMINAL])
                if left:
                    self.notes.append(Note(False, f"you were held: the {left} command(s) from here on were not run"))
                return
            if action.verb in TERMINAL:
                if action.verb == "done" and self.acted_last_turn:
                    # Never "done" on faith: look at what the commands did first.
                    self.notes.append(Note(True, "you wrote done before seeing the result of your commands: check the view, then write done again"))
                    return
                self._finish(action)
                return
            result = self._do(action, snap)
            self.acted_last_turn = self.acted_last_turn or (result.ok and action.verb not in {"say", "find", "look", "read", "wait"})
            left = len([a for a in actions[i + 1 :] if a.verb not in TERMINAL])
            if not result.ok:
                if left:
                    self.notes.append(Note(False, f"skipped the {left} command(s) after it"))
                return
            if action.verb in BARRIERS or result.new_window is not None:
                if left:
                    self.notes.append(Note(True, f"stopped the batch here (the screen changed); {left} command(s) not run"))
                return
            if self.settings.pace_ms:
                self._sleep(self.settings.pace_ms / 1000)

    def _finish(self, action: Action) -> None:
        text = (action.text or "").strip()
        if action.verb == "done":
            self.status, self.answer = "done", text or "done"
            if self.recorded:
                self._sleep(0.15)
                try:
                    self.final_view = view_hash(_stable(self._observe().render()))
                except Exception:  # noqa: BLE001
                    self.final_view = ""
        elif action.verb == "fail":
            self.status, self.answer = "failed", text or "could not do it"
        else:
            self.status, self.answer = "asked", text or "needs your input"
        self.bus.emit("jumper.say", self.id, text=self.answer, final=True)

    def _sleep(self, seconds: float) -> None:
        if self.stop.wait(seconds):
            raise Stopped()

    # ============================================================ actions
    def _note(self, action: Action, node: Node | None, result: ActionResult) -> None:
        target = f" ({node.label()})" if node is not None else ""
        detail = result.detail or ("done" if result.ok else "failed")
        self.notes.append(Note(result.ok, f"{action.describe()}{target}: {detail}"))

    def _do(self, action: Action, snap: Snapshot) -> ActionResult:
        verb = action.verb
        if verb == "say":
            self.bus.emit("jumper.say", self.id, text=action.text or "")
            return ActionResult(True, "said")
        if verb == "wait":
            self._sleep((action.number or 500) / 1000)
            self.recorded.append({"action": action.to_dict(), "loc": None})
            return ActionResult(True, "waited")
        if verb == "look":
            self.want_look = True
            self.notes.append(Note(True, "look: a screenshot comes with the next view"))
            return ActionResult(True, "screenshot next turn")
        if verb == "find":
            self.finds.append(action.text or "")
            return ActionResult(True, "results next turn")
        if verb == "launch":
            refused = self._watch_launch(action)
            if refused is not None:
                self._note(action, None, refused)
                return refused
            try:
                info = self._launch(action.text or "")
            except DesktopError as exc:
                result = ActionResult(False, str(exc))
                self._note(action, None, result)
                return result
            self.recorded.append({"action": action.to_dict(), "loc": None})
            result = ActionResult(True, f"opened {info.title!r}", new_window=info)
            self._note(action, None, result)
            return result

        node: Node | None = None
        window: int | None = None
        if verb == "click_at":
            cap = self.last_capture
            if cap is None:
                result = ActionResult(False, "click_at needs a screenshot first: use look")
                self._note(action, None, result)
                return result
            sx = int(cap.origin[0] + (action.x or 0) * cap.scale)
            sy = int(cap.origin[1] + (action.y or 0) * cap.scale)
            action = Action(verb="click_at", x=sx, y=sy, raw=action.raw)
            window = cap.window
            self.used_coordinates = True
        elif action.ref is not None or action.target is not None:
            if action.ref is None:
                named = snap.by_name(action.target or "", set(self.visible)) or snap.virtual_cell(action.target or "", set(self.visible))
                if named is None:
                    result = ActionResult(False, f'no element named "{action.target}" in your windows: use find "{action.target}" or a number from the view')
                    self._note(action, None, result)
                    return result
                action.ref = named.ref
            node = snap.by_ref(action.ref)
            if node is None:
                result = ActionResult(False, f"there is no [{action.ref}] in your latest view")
                self._note(action, None, result)
                return result
            if node.window not in self.visible:
                result = ActionResult(False, "that element is not in your windows")
                self._note(action, node, result)
                return result
            window = node.window
        else:
            window = self.focus_window if self.focus_window in self.visible else (self.windows[0] if self.windows else None)
        if window is None:
            result = ActionResult(False, 'you have no window yet: launch "app" first')
            self._note(action, None, result)
            return result

        self.bus.emit(
            "jumper.action",
            self.id,
            verb=verb,
            command=action.describe(),
            human=humanize(action, node),
            target=node.label() if node is not None else "",
            rect=list(node.rect) if node is not None and node.rect else None,
            point=[action.x, action.y] if verb == "click_at" else None,
            window=window,
            # where the window was when the view was read: it may have moved since
            win_rect=list(snap.window_of(node).rect) if node is not None and snap.window_of(node) is not None else None,
            color=self.color,
        )
        win_info = snap.window_of(node) if node is not None else self.desktop.window_info(window)
        verdict = self.gate.assess(action, node, win_info)
        started = time.perf_counter()
        if not verdict.allowed:
            result = ActionResult(False, verdict.reason, method="refused")
        elif verdict.needs_confirmation and not self.settings.dry_run and not self.broker.request(
            self.id,
            action.describe(),
            node.label() if node is not None else (win_info.title if win_info else ""),
            verdict.reason,
            self.stop,
            **self._evidence(humanize(action, node, 120), win_info),
        ):
            self._check_stop()
            result = ActionResult(False, f"the user did not approve ({verdict.reason}). Do not retry it; use ask or fail.", method="refused")
        elif self.settings.dry_run and verb not in {"read"}:
            result = ActionResult(True, "dry run: not done", method="dry-run")
        else:
            try:
                result = self.desktop.execute(action, node, snap, window)
            except ForegroundRefused as exc:
                result = ActionResult(False, str(exc))
            except DesktopError as exc:
                result = ActionResult(False, str(exc))
        result.ms = result.ms or (time.perf_counter() - started) * 1000
        self.bus.emit(
            "jumper.acted",
            self.id,
            verb=verb,
            ok=result.ok,
            detail=result.detail,
            method=result.method,
            foreground=result.foreground,
            ms=round(result.ms, 1),
        )
        self._note(action, node, result)
        if not result.ok:
            return result
        self.trail = (self.trail + [humanize(action, node, 120)])[-6:]
        self.actions_done += 1
        self.focus_window = window
        if verb == "read":
            text = result.output or ""
            if len(text) > 6000:
                text = text[:6000] + f"\n… ({len(text)} chars in all)"
            self.reads.append(f"read [{action.ref}] {node.label() if node else ''}:\n{text}")
        elif verb in REPLAYABLE:
            self.recorded.append({"action": action.to_dict(), "loc": snap.locator(node) if node is not None else None})
        if verb == "close" and window in self.windows:
            self.windows.remove(window)
            self.claims.release(window, self.id)
        if result.new_window is not None:
            if self.claims.claim(result.new_window.id, self.id):
                self._add_window(result.new_window)
        return result

    def _evidence(self, doing: str, window: WindowInfo | None) -> dict[str, Any]:
        """What a gear check shows besides the action: who asks, where, and what led up to it."""
        return {
            "title": self.spec.title,
            "task": self.spec.task[:300],
            "doing": doing,
            "app": window.process if window else "",
            "window_title": (window.title if window else "")[:120],
            "steps": self.trail[-3:],
            "color": self.color,
        }

    def _watch_launch(self, action: Action) -> ActionResult | None:
        """The dive plan is a boundary: opening an app it did not give this jumper waits
        for a yes. Returns a refusal, or None when the launch may go ahead."""
        app = (action.text or "").strip()
        verdict = self.gate.launch(app)
        if not verdict.allowed:
            return ActionResult(False, verdict.reason, method="refused")
        family = app_family(app)
        if not self.planned_app or not family or family == self.planned_app or family in self.allowed_apps:
            return None
        verdict = Verdict(True, True, f"not in the dive plan: this job was planned for {self.planned_app}")
        if self.settings.dry_run:
            return None
        if self.broker.request(self.id, f'open "{app}"', app, verdict.reason, self.stop, **self._evidence(f"open {app}", None)):
            self.allowed_apps.add(family)
            return None
        self._check_stop()
        return ActionResult(False, f"the user did not approve ({verdict.reason}). Do not retry it; use ask or fail.", method="refused")

    # ============================================================= memory
    def _replay(self) -> bool:
        routine = self.memory.get(self.spec.task, self.app_key) if self.app_key else None
        if routine is None:
            return False
        started = time.perf_counter()
        self.bus.emit("jumper.memory", self.id, phase="start", steps=len(routine.steps))
        for n, step in enumerate(routine.steps, 1):
            if self._check_stop():
                self.bus.emit("jumper.memory", self.id, phase="miss", step=n)
                return False
            action = Action.from_dict(step.get("action", {}))
            if action.verb == "wait":
                self._sleep((action.number or 300) / 1000)
                continue
            if action.verb == "launch":
                if not self._do(action, Snapshot([], [])).ok:
                    self.bus.emit("jumper.memory", self.id, phase="miss", step=n)
                    return False
                continue
            snap = self._observe()
            node = None
            if step.get("loc"):
                node = snap.resolve(step["loc"])
                if node is None:
                    self.notes.append(Note(False, f"muscle memory lost its way at step {n} ({step['loc'].get('role')} {step['loc'].get('name')!r}); continue the job from here"))
                    self.bus.emit("jumper.memory", self.id, phase="miss", step=n)
                    return False
                action.ref = node.ref
            result = self._do(action, snap)
            if not result.ok:
                self.bus.emit("jumper.memory", self.id, phase="miss", step=n)
                return False
            if action.verb in BARRIERS:
                self._sleep(0.25)
        self._sleep(0.15)
        settle = time.perf_counter() + 1.2  # a web app may still be drawing the result: look again a few times
        while True:
            final = self._observe()
            view = final.render()
            if not (routine.final_view and routine.answer) or view_hash(_stable(view)) == routine.final_view:
                break
            if time.perf_counter() >= settle or self._check_stop():
                break
            self._sleep(0.25)
        ms = (time.perf_counter() - started) * 1000
        if routine.final_view and routine.answer and view_hash(_stable(view)) == routine.final_view:
            self.status, self.answer, self.from_memory = "done", routine.answer, True
            self.memory.used(routine.key)
            self.bus.emit("jumper.memory", self.id, phase="hit", steps=len(routine.steps), ms=round(ms), saved_tokens=routine.tokens, saved_ms=round(routine.ms))
            self.bus.emit("jumper.say", self.id, text=self.answer, final=True)
            return True
        self.memory.used(routine.key)
        self.bus.emit("jumper.memory", self.id, phase="check", steps=len(routine.steps), ms=round(ms))
        self.notes.append(Note(True, f"replayed {len(routine.steps)} steps from muscle memory: check the result in the view and finish with done"))
        self.last_view = view
        self.acted_last_turn = True
        return False

    def _remember(self, ms: float) -> None:
        if self.used_coordinates or not self.recorded or not self.app_key or not self.final_view:
            return
        if not any(step["action"]["verb"] not in {"wait", "launch"} for step in self.recorded):
            return
        self.memory.save(
            Routine(
                key=routine_key(self.spec.task, self.app_key),
                task=self.spec.task,
                app=self.app_key,
                steps=self.recorded,
                answer=self.answer,
                final_view=self.final_view,
                ms=ms,
                tokens=self.tokens_in + self.tokens_out,
            )
        )
