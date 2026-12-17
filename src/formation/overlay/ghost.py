"""See your squad work: a cursor, a glowing frame and a name tag per agent.

Every agent gets its own color. Its cursor glides along a curve to each
element it uses, leaves a short dotted trail and ripples where it acts; a
pill under the cursor says what it is doing. The windows it owns glow in its
color with a tag on top. An island at the bottom of the screen shows what you
asked, who is flying and the clock.

All of it is drawn with real per-pixel alpha (layered windows, see
layered.py), never takes focus, and lets every click through. Frames and
cursors sit right above their own window in the z-order, so a window you
put on top of an agent's window covers its glow too.
"""

from __future__ import annotations

import math
import queue
import sys
import threading
import time
from dataclasses import dataclass, field
from typing import Any

from ..events import Event, EventBus

FPS_ACTIVE = 60
FPS_IDLE = 12
GREEN = "#3DDC97"
AMBER = "#FFB830"
RED = "#FF5468"
ACTING_VERBS = {
    "click", "double", "right", "type", "append", "clear", "select", "check", "uncheck", "toggle",
    "expand", "collapse", "scroll", "reveal", "focus", "click_at", "close",
}
STATUS = {
    "click": "clicking", "double": "double-clicking", "right": "right-clicking", "type": "typing",
    "append": "typing", "clear": "clearing", "select": "choosing", "check": "ticking", "uncheck": "unticking",
    "toggle": "switching", "expand": "opening", "collapse": "closing", "scroll": "scrolling", "reveal": "scrolling",
    "focus": "focusing", "read": "reading", "find": "searching", "key": "pressing keys", "launch": "opening",
    "close": "closing", "wait": "waiting", "look": "looking", "click_at": "clicking",
}


def _ease_in_out(t: float) -> float:
    return 4 * t * t * t if t < 0.5 else 1 - (-2 * t + 2) ** 3 / 2


@dataclass
class Frame:
    hwnd: int
    jid: str
    halo: Any = None
    badge: Any = None
    rect: tuple[int, int, int, int] | None = None
    halo_key: Any = None
    badge_key: Any = None
    gone_at: float | None = None


@dataclass
class Agent:
    jid: str
    color: str
    name: str
    index: int
    state: str = "start"
    label: str = ""
    status: str = "getting ready"
    windows: list[int] = field(default_factory=list)
    window: int = 0
    x: float = 0.0
    y: float = 0.0
    sx: float = 0.0
    sy: float = 0.0
    tx: float = 0.0
    ty: float = 0.0
    cx: float = 0.0
    cy: float = 0.0
    t0: float = 0.0
    dur: float = 0.0
    flying: bool = False
    placed: bool = False
    ripple_on_land: bool = False
    alpha: float = 0.0
    target_alpha: float = 255.0
    fade_out_at: float | None = None
    shake_t0: float | None = None
    cursor: Any = None
    hotspot: tuple[int, int] = (0, 0)
    frames_cache: dict = field(default_factory=dict)
    cursor_key: Any = None
    trail: list[list[Any]] = field(default_factory=list)  # [sprite, born]
    trail_pool: list[Any] = field(default_factory=list)
    last_drop: tuple[float, float] | None = None
    ripple: Any = None
    ripple_t0: float | None = None
    ripple_xy: tuple[float, float] = (0.0, 0.0)


class GhostOverlay:
    def __init__(self, bus: EventBus, scale: float | None = None, show_hud: bool = True) -> None:
        self.bus = bus
        self.queue: "queue.Queue[Event]" = queue.Queue()
        self._scale = scale
        self.scale = scale or 1.0
        self.show_hud = show_hud
        self._thread: threading.Thread | None = None
        self._unsub = None
        self._stop = threading.Event()
        self.ok = sys.platform == "win32"
        self.agents: dict[str, Agent] = {}
        self.frames: dict[int, Frame] = {}
        self.order: list[str] = []
        self.hud_sprite: Any = None
        self.hud_key: Any = None
        self.hud = {"request": "", "state": "idle", "status": "", "t0": 0.0, "t_end": None, "hide_at": None, "alpha": 0.0}
        self.ripples: dict[str, list[Any]] = {}
        self.dots: dict[str, Any] = {}
        self.error: str | None = None

    # ---------------------------------------------------------- lifecycle
    def start(self) -> "GhostOverlay":
        if not self.ok or self._thread is not None:
            return self
        self._unsub = self.bus.subscribe(self.queue.put)
        self._thread = threading.Thread(target=self._run, name="ghost-overlay", daemon=True)
        self._thread.start()
        return self

    def linger(self, seconds: float) -> None:
        """Keep the overlay up a little after a run: the island shows the outcome."""
        if self._thread is None or not self._thread.is_alive() or not self.show_hud:
            return
        end = time.monotonic() + seconds
        while time.monotonic() < end and self.hud.get("state") not in {"idle"}:
            time.sleep(0.05)

    def stop(self, wait: float = 1.0) -> None:
        self._stop.set()
        if self._unsub:
            self._unsub()
            self._unsub = None
        if self._thread is not None and self._thread is not threading.current_thread():
            self._thread.join(wait)

    def _run(self) -> None:
        try:
            from ..desktop.windows import win32
            from . import layered, render

            win32.set_dpi_aware()
            self.win32, self.layered, self.render = win32, layered, render
            if self._scale is None:
                try:
                    self.scale = max(1.0, layered.user32.GetDpiForSystem() / 96)
                except (AttributeError, OSError):
                    self.scale = 1.0
            self._loop()
        except Exception as exc:  # noqa: BLE001 - the overlay must never break a run
            self.error = f"{type(exc).__name__}: {exc}"
            print(f"[formation] ghost overlay stopped: {self.error}", file=sys.stderr)
        finally:
            self._destroy_all()

    def _loop(self) -> None:
        last_glue = 0.0
        while not self._stop.is_set():
            started = time.perf_counter()
            self.layered.pump()
            while True:
                try:
                    event = self.queue.get_nowait()
                except queue.Empty:
                    break
                try:
                    self._handle(event, time.perf_counter())
                except Exception as exc:  # noqa: BLE001
                    print(f"[formation] overlay skipped {event.kind}: {exc}", file=sys.stderr)
            now = time.perf_counter()
            busy = self._animate(now)
            if now - last_glue > (0.03 if busy else 0.08):
                self._follow_windows(now)
                last_glue = now
            budget = 1 / (FPS_ACTIVE if busy else FPS_IDLE)
            rest = budget - (time.perf_counter() - started)
            if rest > 0:
                self._stop.wait(rest)

    # ------------------------------------------------------------- events
    def _agent(self, jid: str, data: dict, kind: str = "") -> Agent:
        named = kind in {"jumper.start", "jumper.wait"}  # other events carry window titles, not job titles
        agent = self.agents.get(jid)
        if agent is None:
            color = data.get("color") or ["#FF4B1F", "#FFC425", "#FF7CC6", "#FFFFFF"][len(self.agents) % 4]
            name = (data.get("title") if named else None) or ("Agent" if jid == "mcp" else jid)
            name = self._lettered(jid, str(name))
            agent = Agent(jid=jid, color=color, name=str(name), index=len(self.order))
            self.agents[jid] = agent
            self.order.append(jid)
        if data.get("color"):
            agent.color = data["color"]
        if named and data.get("title"):
            agent.name = self._lettered(jid, str(data["title"]))
        return agent

    def _lettered(self, jid: str, title: str) -> str:
        """'A · Calculate 18%': the same letter the app shows for this jumper."""
        letter = getattr(self, "letters", {}).get(jid)
        return f"{letter} · {title}" if letter and not title.startswith(f"{letter} · ") else title

    def _handle(self, event: Event, now: float) -> None:
        kind, data, jid = event.kind, event.data, event.jumper
        if kind == "formation.start":
            self._reset()
            self.hud.update(request=str(data.get("request") or ""), state="planning", status="Planning the jobs…", t0=now, t_end=None, hide_at=None)
            return
        if kind == "plan.done":
            jobs = data.get("jumpers") or []
            self.letters = {str(j.get("id")): "ABCDEFGH"[i % 8] for i, j in enumerate(jobs)}
            if self.hud["state"] == "planning":
                self.hud.update(state="flying" if jobs else "done", status="" if jobs else (data.get("reply") or "Nothing to do"))
                if not jobs:
                    self.hud.update(t_end=now, hide_at=now + 5)
            return
        if kind == "plan.memory":
            self.hud["status"] = "Plan from muscle memory"
            return
        if kind in {"formation.stopping"}:
            self.hud.update(state="stopped", status="Stopping…")
            return
        if kind == "formation.error":
            self.hud.update(state="failed", status=str(data.get("message") or "error"), t_end=now, hide_at=now + 6)
            return
        if kind == "formation.done":
            self._formation_done(data, now)
            return
        if kind == "confirm.request" and jid:
            if data.get("auto"):
                return  # settled by --yes / --no: nobody is being asked
            agent = self._agent(jid, data)
            agent.state, agent.label, agent.status = "ask", f"needs your OK: {data.get('action', '')}", "needs your OK"
            self.hud.update(state="ask", status=f"{agent.name} needs your OK: {data.get('action', '')}")
            return
        if kind == "confirm.response" and jid:
            if data.get("auto"):
                return
            agent = self._agent(jid, data)
            agent.state = "act"
            agent.label = "approved" if data.get("allow") else "declined"
            if self.hud["state"] == "ask":
                self.hud.update(state="flying", status="")
            return
        if not jid or not kind.startswith("jumper."):
            return
        agent = self._agent(jid, data, kind)
        if kind == "jumper.hold":
            if data.get("on"):
                agent.state, agent.status = "wait", "on hold"
                agent.label = "you have the controls" if data.get("takeover") else "on hold"
            else:
                agent.state, agent.status, agent.label = "think", "back at it", "looking again"
            return
        if kind == "jumper.pulled":
            agent.label = "stopped by you"
            return
        if kind == "jumper.wait":
            names = [self.agents[a].name if a in self.agents else a for a in data.get("after") or []]
            agent.state, agent.status = "wait", "waiting"
            agent.label = "waiting for " + ", ".join(names) if names else "waiting"
        elif kind == "jumper.start":
            agent.state, agent.label, agent.status = "think", "", "getting ready"
        elif kind == "jumper.launch":
            agent.state, agent.status = "act", f"opening {data.get('app', '')}"
            agent.label = f"opening {data.get('app', '')}"
        elif kind == "jumper.window":
            self._own(agent, int(data["window"]), now)
        elif kind == "jumper.think":
            if agent.state not in {"done", "fail"}:
                agent.state, agent.status = "think", "thinking"
                agent.label = ""
        elif kind == "jumper.thought":
            thoughts = data.get("thoughts") or []
            if thoughts and agent.state == "think":
                agent.label = str(thoughts[0])
        elif kind == "jumper.action":
            self._action(agent, data, now)
        elif kind == "jumper.acted":
            if not data.get("ok") and data.get("method") != "refused":
                agent.shake_t0 = now
        elif kind == "jumper.memory":
            phase = data.get("phase")
            if phase in {"start", "check"}:
                agent.state, agent.label, agent.status = "act", "replaying from muscle memory", "muscle memory"
            elif phase == "hit":
                agent.label, agent.status = "replayed from memory, 0 tokens", "muscle memory"
        elif kind == "jumper.say" and data.get("final"):
            text = str(data.get("text") or "")
            if text:
                agent.label = text
        elif kind == "jumper.done":
            status = data.get("status")
            ok = status == "done"
            agent.state = "done" if ok else "fail"
            answer = str(data.get("answer") or "")
            agent.label = answer if ok and answer else ("done" if ok else (status or "stopped"))
            agent.status = "Done" if ok else (status or "stopped").capitalize()
            if ok:
                self._ripple(agent, agent.x, agent.y, now, GREEN)
            agent.fade_out_at = now + 2.6
            for hwnd in agent.windows:
                frame = self.frames.get(hwnd)
                if frame:
                    frame.gone_at = now + 2.6

    def _own(self, agent: Agent, hwnd: int, now: float) -> None:
        if hwnd not in agent.windows:
            agent.windows.append(hwnd)
        if hwnd not in self.frames:
            self.frames[hwnd] = Frame(hwnd=hwnd, jid=agent.jid)
        if not agent.window:
            agent.window = hwnd
        if not agent.placed:
            rect = self._rect(hwnd)
            if rect:
                l, t, r, b = rect
                agent.x = agent.tx = (l + r) / 2
                agent.y = agent.ty = t + min(140 * self.scale, (b - t) / 3)
                agent.placed = True

    def _action(self, agent: Agent, data: dict, now: float) -> None:
        verb = str(data.get("verb") or "")
        window = data.get("window")
        if window:
            self._own(agent, int(window), now)
            agent.window = int(window)
        agent.state = "act"
        agent.label = str(data.get("human") or data.get("command") or verb)
        agent.status = STATUS.get(verb, verb)
        point = None
        if data.get("point"):
            point = (float(data["point"][0]), float(data["point"][1]))
        elif data.get("rect"):
            l, t, r, b = data["rect"]
            if r > l and b > t:
                point = ((l + r) / 2, (t + b) / 2)
        if point is None:
            return
        if data.get("win_rect") and window:
            now_rect = self._rect(int(window))
            if now_rect:  # the view was read before the window moved (tiling): follow it
                point = (point[0] + now_rect[0] - data["win_rect"][0], point[1] + now_rect[1] - data["win_rect"][1])
        if not agent.placed:
            agent.x, agent.y, agent.placed = point[0], point[1] - 60 * self.scale, True
        self._fly(agent, point[0], point[1], now)
        agent.ripple_on_land = verb in ACTING_VERBS

    def _fly(self, agent: Agent, x: float, y: float, now: float) -> None:
        agent.sx, agent.sy = agent.x, agent.y
        agent.tx, agent.ty = x, y
        dx, dy = x - agent.sx, y - agent.sy
        dist = math.hypot(dx, dy)
        if dist < 2:
            agent.flying = False
            agent.x, agent.y = x, y
            return
        bend = min(0.2 * dist, 110 * self.scale) * (1 if agent.index % 2 == 0 else -1)
        nx, ny = -dy / dist, dx / dist
        agent.cx = (agent.sx + x) / 2 + nx * bend
        agent.cy = (agent.sy + y) / 2 + ny * bend
        agent.t0, agent.dur = now, max(0.12, min(0.36, dist / (2600 * self.scale) + 0.06))
        agent.flying = True
        agent.last_drop = (agent.sx, agent.sy)

    def _formation_done(self, data: dict, now: float) -> None:
        jumpers = data.get("results") or []
        done = sum(1 for j in jumpers if j.get("status") == "done")
        total = len(jumpers)
        secs = (data.get("ms") or 0) / 1000
        speed = data.get("speedup") or 0
        if total == 0:
            status, state = (data.get("reply") or "Nothing to do"), "done"
        elif done == total:
            status = f"All {total} done in {secs:.1f} s" if total > 1 else f"Done in {secs:.1f} s"
            if speed and speed >= 1.15:
                status += f"  ·  {speed:.1f}× faster than one at a time"
            tokens = data.get("tokens") or 0
            if tokens == 0 and any(j.get("from_memory") for j in jumpers):
                status += "  ·  0 tokens, from muscle memory"
            state = "done"
        else:
            status, state = f"{done} of {total} done in {secs:.1f} s", "failed"
        self.hud.update(state=state, status=status, t_end=now, hide_at=now + 6.5)

    def _reset(self) -> None:
        for agent in list(self.agents.values()):
            self._drop_agent(agent)
        for frame in list(self.frames.values()):
            self._drop_frame(frame)
        self.agents.clear()
        self.frames.clear()
        self.order.clear()
        self.letters = {}

    # -------------------------------------------------------------- frames
    def _rect(self, hwnd: int) -> tuple[int, int, int, int] | None:
        try:
            if not self.win32.is_window(hwnd):
                return None
            return self.win32.frame_rect(hwnd)
        except Exception:  # noqa: BLE001
            return None

    def _window_shown(self, hwnd: int) -> bool:
        w = self.win32
        try:
            return w.is_window(hwnd) and w.is_visible(hwnd) and not w.is_minimized(hwnd) and not w.is_cloaked(hwnd)
        except Exception:  # noqa: BLE001
            return False

    def _follow_windows(self, now: float) -> None:
        ours = self._our_hwnds()
        for hwnd, frame in list(self.frames.items()):
            agent = self.agents.get(frame.jid)
            if agent is None:
                self._drop_frame(frame)
                self.frames.pop(hwnd, None)
                continue
            shown = self._window_shown(hwnd)
            rect = self._rect(hwnd) if shown else None
            if not rect or rect[2] - rect[0] < 40 or rect[3] - rect[1] < 30:
                for sprite in (frame.halo, frame.badge):
                    if sprite:
                        sprite.hide()
                if agent.window == hwnd and agent.cursor:
                    agent.cursor.hide()
                if not self.win32.is_window(hwnd):
                    self._drop_frame(frame)
                    self.frames.pop(hwnd, None)
                continue
            self._paint_frame(frame, agent, rect, now)
            glued = [s for s in (frame.halo, frame.badge) if s]
            if agent.window == hwnd:
                glued += [s for s in (agent.cursor, agent.ripple) if s] + [d[0] for d in agent.trail]
            self.layered.glue(hwnd, glued, ours)

    def _frame_color(self, agent: Agent) -> str:
        return {"ask": AMBER, "fail": RED}.get(agent.state, agent.color)

    def _paint_frame(self, frame: Frame, agent: Agent, rect: tuple[int, int, int, int], now: float) -> None:
        R, L = self.render, self.layered
        l, t, r, b = rect
        w, h = r - l, b - t
        color = self._frame_color(agent)
        if frame.halo is None:
            frame.halo = L.Sprite(topmost=False)
        key = (w, h, color)
        if frame.halo_key != key:
            img, margin = R.halo(w, h, color, self.scale)
            frame.halo.set_image(img, l - margin, t - margin)
            frame.halo_key = key
            frame.halo.margin = margin
        else:
            frame.halo.move(l - frame.halo.margin, t - frame.halo.margin)
        if frame.badge is None:
            frame.badge = L.Sprite(topmost=False)
        bstate = {"done": "done", "fail": "fail", "ask": "ask", "wait": "wait"}.get(agent.state, "act")
        if agent.status == "muscle memory":
            bstate = "memory"
        bkey = (agent.name, agent.status, bstate, color)
        if frame.badge_key != bkey:
            frame.badge.set_image(R.badge(color, self.scale, agent.name, agent.status, bstate))
            frame.badge_key = bkey
        bw, bh = frame.badge.size
        # Inside the window's top edge: a tag hanging over the edge would be cut by
        # the neighbor window above it (tags sit right above their own window).
        bx = (l + r) / 2 - bw / 2
        by = t + 4 * self.scale - 12 * self.scale
        frame.badge.move(bx, by)
        # life: breathe while thinking, dim while waiting, fade when gone
        alpha = 255.0
        if agent.state == "think":
            alpha = 170 + 85 * (0.5 + 0.5 * math.sin(now * 2 * math.pi * 0.7))
        elif agent.state == "wait":
            alpha = 110
        if frame.gone_at is not None and now > frame.gone_at:
            alpha *= max(0.0, 1 - (now - frame.gone_at) / 0.6)
        if alpha <= 1 and frame.gone_at is not None:
            frame.halo.hide()
            frame.badge.hide()
            return
        frame.halo.fade(alpha)
        frame.badge.fade(min(255, alpha + 60))
        frame.halo.show()
        frame.badge.show()

    # ------------------------------------------------------------ animate
    def _animate(self, now: float) -> bool:
        busy = False
        for agent in list(self.agents.values()):
            busy |= self._animate_agent(agent, now)
        busy |= self._animate_hud(now)
        if any(f.gone_at is not None and now < f.gone_at + 0.7 for f in self.frames.values()):
            busy = True
        if any(self.agents[a].state == "think" for a in self.agents):
            busy = True
        return busy

    def _animate_agent(self, agent: Agent, now: float) -> bool:
        busy = False
        if not agent.placed:
            return False
        if agent.flying:
            t = min(1.0, (now - agent.t0) / agent.dur)
            e = _ease_in_out(t)
            u = 1 - e
            agent.x = u * u * agent.sx + 2 * u * e * agent.cx + e * e * agent.tx
            agent.y = u * u * agent.sy + 2 * u * e * agent.cy + e * e * agent.ty
            self._drop_trail(agent, now)
            busy = True
            if t >= 1:
                agent.flying = False
                if agent.ripple_on_land:
                    self._ripple(agent, agent.tx, agent.ty, now, agent.color)
                    agent.ripple_on_land = False
        # fade in / out
        target = 0.0 if (agent.fade_out_at is not None and now > agent.fade_out_at) else agent.target_alpha
        if abs(agent.alpha - target) > 0.5:
            step = 255 * (1 / FPS_ACTIVE) / 0.25
            agent.alpha = min(target, agent.alpha + step) if agent.alpha < target else max(target, agent.alpha - step)
            busy = True
        # cursor image
        phase = (now * 1.6) % 1.0
        q = int(phase * 8) if agent.state == "think" else 0
        key = (agent.state, agent.label, agent.name, agent.color, q)
        if agent.cursor is None:
            agent.cursor = self.layered.Sprite(topmost=False)
        if key != agent.cursor_key:
            cache_key = key
            img = agent.frames_cache.get(cache_key)
            if img is None:
                img = self.render.cursor(agent.color, self.scale, agent.name if agent.state in {"think", "wait"} else "", agent.label, agent.state, q / 8)
                if len(agent.frames_cache) > 40:
                    agent.frames_cache.clear()
                agent.frames_cache[cache_key] = img
            image, agent.hotspot = img
            agent.cursor.set_image(image)
            agent.cursor_key = key
        ox = oy = 0.0
        if agent.shake_t0 is not None:
            st = now - agent.shake_t0
            if st < 0.45:
                ox = math.sin(st * 48) * 5 * self.scale * (1 - st / 0.45)
                busy = True
            else:
                agent.shake_t0 = None
        if agent.state == "think" and not agent.flying:
            oy = math.sin(now * 2 * math.pi * 0.9) * 2.2 * self.scale
        hx, hy = agent.hotspot
        agent.cursor.move(agent.x + ox - hx, agent.y + oy - hy)
        agent.cursor.fade(agent.alpha)
        window_ok = bool(agent.window) and self._window_shown(agent.window) if agent.window else True
        if agent.alpha > 1 and window_ok:
            agent.cursor.show()
        else:
            agent.cursor.hide()
        busy |= self._animate_trail(agent, now)
        busy |= self._animate_ripple(agent, now)
        if agent.fade_out_at is not None and now > agent.fade_out_at + 0.5 and agent.alpha <= 1:
            agent.cursor.hide()
        return busy

    def _drop_trail(self, agent: Agent, now: float) -> None:
        if agent.last_drop is None:
            agent.last_drop = (agent.x, agent.y)
            return
        lx, ly = agent.last_drop
        if math.hypot(agent.x - lx, agent.y - ly) < 18 * self.scale:
            return
        agent.last_drop = (agent.x, agent.y)
        sprite = agent.trail_pool.pop() if agent.trail_pool else None
        if sprite is None:
            if len(agent.trail) >= 14:
                sprite = agent.trail.pop(0)[0]
            else:
                sprite = self.layered.Sprite(topmost=False)
                dot = self.dots.get(agent.color)
                if dot is None:
                    dot = self.dots[agent.color] = self.render.trail_dot(agent.color, self.scale)
                sprite.set_image(dot)
        sprite.move(agent.x - sprite.size[0] / 2, agent.y - sprite.size[1] / 2)
        sprite.fade(0)
        sprite.show()
        agent.trail.append([sprite, now])

    def _animate_trail(self, agent: Agent, now: float) -> bool:
        keep = []
        for item in agent.trail:
            sprite, born = item
            age = now - born
            if age > 0.5:
                sprite.hide()
                agent.trail_pool.append(sprite)
                continue
            sprite.fade(190 * (1 - age / 0.5) * (agent.alpha / 255))
            keep.append(item)
        agent.trail = keep
        return bool(keep)

    def _ripple(self, agent: Agent, x: float, y: float, now: float, color: str) -> None:
        frames = self.ripples.get(color)
        if frames is None:
            frames = self.ripples[color] = self.render.ripple_frames(color, self.scale)
        if agent.ripple is None:
            agent.ripple = self.layered.Sprite(topmost=False)
        agent.ripple_t0, agent.ripple_xy = now, (x, y)
        agent.ripple.frames = frames
        agent.ripple.frame_i = -1

    def _animate_ripple(self, agent: Agent, now: float) -> bool:
        sprite = agent.ripple
        if sprite is None or agent.ripple_t0 is None:
            return False
        frames = sprite.frames
        t = (now - agent.ripple_t0) / 0.42
        if t >= 1:
            sprite.hide()
            agent.ripple_t0 = None
            return False
        i = min(len(frames) - 1, int(t * len(frames)))
        if i != sprite.frame_i:
            img = frames[i]
            sprite.set_image(img, agent.ripple_xy[0] - img.width / 2, agent.ripple_xy[1] - img.height / 2)
            sprite.frame_i = i
        sprite.fade(255 if agent.alpha > 1 else 0)
        sprite.show()
        return True

    # ---------------------------------------------------------------- HUD
    def _animate_hud(self, now: float) -> bool:
        if not self.show_hud:
            return False
        h = self.hud
        if h["state"] == "idle":
            return False
        target = 255.0
        if h["hide_at"] is not None and now > h["hide_at"]:
            target = 0.0
        step = 255 * (1 / FPS_ACTIVE) / 0.3
        h["alpha"] = min(target, h["alpha"] + step) if h["alpha"] < target else max(target, h["alpha"] - step)
        if h["alpha"] <= 0 and target == 0:
            if self.hud_sprite:
                self.hud_sprite.hide()
            h["state"] = "idle"
            return False
        end = h["t_end"] if h["t_end"] is not None else now
        secs = max(0.0, end - h["t0"])
        agents = [
            {"name": self.agents[j].name, "color": self.agents[j].color, "state": self.agents[j].state}
            for j in self.order
            if j in self.agents
        ]
        phase = (now * 1.2) % 1.0 if h["state"] == "planning" else None
        key = (h["request"], h["state"], h["status"], tuple((a["name"], a["color"], a["state"]) for a in agents), int(secs * 5) if h["t_end"] is None else round(secs, 1), int(phase * 10) if phase is not None else None)
        if self.hud_sprite is None:
            self.hud_sprite = self.layered.Sprite(topmost=True)
        if key != self.hud_key:
            img = self.render.hud(self.scale, h["request"], agents, h["status"], h["state"], round(secs * 5) / 5, phase=phase)
            x = (self._work()[0] + self._work()[2]) / 2 - img.width / 2
            y = self._hud_bottom() - img.height
            self.hud_sprite.set_image(img, x, y + (1 - h["alpha"] / 255) * 14 * self.scale)
            self.hud_key = key
        else:
            img_h = self.hud_sprite.size[1]
            self.hud_sprite.move(self.hud_sprite.x, self._hud_bottom() - img_h + (1 - h["alpha"] / 255) * 14 * self.scale)
        self.hud_sprite.fade(h["alpha"])
        self.hud_sprite.show()
        return True

    def _work(self) -> tuple[int, int, int, int]:
        return self.win32.work_area()

    def _hud_bottom(self) -> float:
        """Where the island's bottom goes: above the taskbar, even an auto-hiding one."""
        work = self._work()
        screen_bottom = self.layered.user32.GetSystemMetrics(1)  # SM_CYSCREEN
        gap = 6 * self.scale
        if work[3] >= screen_bottom - 2:  # the taskbar hides and pops up over this edge
            gap += 50 * self.scale
        return work[3] - gap

    # ------------------------------------------------------------ cleanup
    def _our_hwnds(self) -> set[int]:
        out: set[int] = set()
        for agent in self.agents.values():
            for sprite in (agent.cursor, agent.ripple):
                if sprite:
                    out.add(sprite.hwnd)
            out.update(d[0].hwnd for d in agent.trail)
            out.update(s.hwnd for s in agent.trail_pool)
        for frame in self.frames.values():
            for sprite in (frame.halo, frame.badge):
                if sprite:
                    out.add(sprite.hwnd)
        if self.hud_sprite:
            out.add(self.hud_sprite.hwnd)
        return out

    def _drop_agent(self, agent: Agent) -> None:
        for sprite in [agent.cursor, agent.ripple] + [d[0] for d in agent.trail] + list(agent.trail_pool):
            if sprite:
                sprite.destroy()
        agent.cursor = agent.ripple = None
        agent.trail, agent.trail_pool = [], []

    def _drop_frame(self, frame: Frame) -> None:
        for sprite in (frame.halo, frame.badge):
            if sprite:
                sprite.destroy()
        frame.halo = frame.badge = None

    def _destroy_all(self) -> None:
        try:
            for agent in list(self.agents.values()):
                self._drop_agent(agent)
            for frame in list(self.frames.values()):
                self._drop_frame(frame)
            if self.hud_sprite:
                self.hud_sprite.destroy()
                self.hud_sprite = None
        except Exception:  # noqa: BLE001
            pass
