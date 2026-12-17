"""The app's server: standard library only, localhost only, token-guarded.

GET  /?token=...          the app (dive bar, live lanes, gear checks, logbook, gear)
GET  /events?token=...    server-sent events: every Formation event, live
GET  /api/state           model, running or planning, version, summon key
GET  /api/windows         open windows
GET  /api/frame?w=ID      live JPEG of a window an agent is flying (rect in X-Window-Rect)
GET  /api/view?w=ID       what the agent sees in that window, as text
GET  /api/runs            the logbook: past jumps, newest first
GET  /api/memory          the logbook: muscle-memory routines and what they saved
GET  /api/settings        the Gear tab: editable settings and what was found on this PC
POST /api/run             {"text": "...", "plan": {...}?} start a formation (with a reviewed plan)
POST /api/plan            {"text": "..."} plan first: the jobs, without flying them
POST /api/demo            the practice jump: a scripted brain, practice windows
POST /api/stop            stop every jumper
POST /api/confirm         {"cid": 3, "allow": true} answer a gear check
POST /api/hold            {"jumper": "j2" | "*", "on": true} hold or resume
POST /api/takeover        {"jumper": "j2", "on": true} hold and bring its window to you
POST /api/pull            {"jumper": "j2"} stop one jumper, the rest keep flying
POST /api/show            {"window": ID} bring an agent's window to the front
POST /api/memory/forget   {"key": "3f2a9c1d"} forget a routine
POST /api/settings        {"changes": {...}} change settings (saved to config.json)

Anything else on this machine or any web page cannot drive it: the server
binds 127.0.0.1, checks the Host header (DNS rebinding), and needs the
session token on every call (custom header for POSTs, so browsers refuse
cross-site requests).
"""

from __future__ import annotations

import json
import os
import queue
import secrets
import sys
import threading
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from .. import __version__
from ..config import EDITABLE, apply_changes, save_settings
from ..events import Event
from ..formation import Busy, Formation, plan_from_dict

PAGE = Path(__file__).with_name("dashboard.html")
TITLE = "Formation"  # the page title, so tiling and the summon key can find the app's window


def run_summaries(folder: Path, limit: int = 40) -> list[dict[str, Any]]:
    """Past jumps from the run logs (one JSON event per line; `formation ui` keeps one
    file per session, so a file can hold many jumps)."""
    runs: list[dict[str, Any]] = []
    try:
        files = sorted(folder.glob("*.jsonl"), key=lambda f: f.name, reverse=True)[:80]
    except OSError:
        return runs
    for f in files:
        try:
            lines = f.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        current: dict[str, Any] | None = None
        for line in lines:
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            kind = ev.get("kind")
            if kind == "formation.start":
                current = {"id": f"{f.stem}:{len(runs)}", "request": str(ev.get("request") or ""), "t": ev.get("t"), "model": ev.get("model")}
            elif current is not None and kind == "formation.done":
                results = ev.get("results") or []
                current.update(
                    ms=ev.get("ms"),
                    ok=bool(ev.get("ok")),
                    tokens=ev.get("tokens"),
                    speedup=ev.get("speedup"),
                    reply=str(ev.get("reply") or "")[:300],
                    jumpers=[
                        {
                            "title": r.get("title"),
                            "status": r.get("status"),
                            "color": r.get("color"),
                            "from_memory": r.get("from_memory"),
                            "ms": r.get("ms"),
                            "answer": str(r.get("answer") or "")[:240],
                        }
                        for r in results
                    ],
                )
                runs.append(current)
                current = None
            elif current is not None and kind == "formation.error":
                current.update(ok=False, error=str(ev.get("message") or ""), jumpers=[], ms=None, tokens=None)
                runs.append(current)
                current = None
    runs.sort(key=lambda r: r.get("t") or 0, reverse=True)
    return runs[:limit]


def found_models() -> dict[str, Any]:
    """What this PC offers as a brain (names only: key values never leave the server)."""
    from ..llm import DEFAULT_MODELS, KEY_VARS, _ollama_model, auto_spec, claude_path

    keys = sorted({vendor for var, vendor in KEY_VARS if os.environ.get(var)})
    ollama = _ollama_model()
    options = [{"spec": "", "label": "Pick for me"}]
    if claude_path():
        options += [
            {"spec": "claude-cli:haiku", "label": "Claude Haiku, through your Claude Code login"},
            {"spec": "claude-cli:sonnet", "label": "Claude Sonnet, through your Claude Code login"},
        ]
    for vendor in keys:
        options.append({"spec": f"{vendor}:{DEFAULT_MODELS[vendor]}", "label": f"{vendor}:{DEFAULT_MODELS[vendor]} (your API key)"})
    if ollama:
        options.append({"spec": f"ollama:{ollama}", "label": f"{ollama} on Ollama (nothing leaves this PC)"})
    options.append({"spec": "demo", "label": "Practice brain (scripted, for the practice windows only)"})
    spec, why = auto_spec()
    return {"keys": keys, "claude_cli": bool(claude_path()), "ollama": ollama, "auto": {"spec": spec, "why": why}, "options": options}


class Dashboard:
    def __init__(self, formation: Formation, host: str = "127.0.0.1", port: int = 7777) -> None:
        self.formation = formation
        self.host, self.port = host, port
        self.token = secrets.token_urlsafe(18)
        self.clients: list[queue.Queue[str | None]] = []
        self.history: deque[str] = deque(maxlen=800)
        self.lock = threading.Lock()
        self.run_thread: threading.Thread | None = None
        formation.broker.remote = True  # gear checks wait for the app
        formation.bus.subscribe(self._on_event)
        self.httpd: ThreadingHTTPServer | None = None
        self.agent_windows: set[int] = set()  # only these can be viewed or shown through the app
        self.jumper_windows: dict[str, list[int]] = {}
        self.summon_key: str | None = None  # "Ctrl+Alt+Space" once registered
        formation.tile_avoid = TITLE  # agents tile beside the app's window, not over it

    @property
    def url(self) -> str:
        return f"http://{self.host}:{self.port}/?token={self.token}"

    def _on_event(self, event: Event) -> None:
        line = event.to_json()
        with self.lock:
            if event.kind == "formation.start":
                self.history.clear()
                self.jumper_windows = {}
            if event.kind in {"jumper.window", "jumper.action"} and event.data.get("window"):
                wid = int(event.data["window"])
                self.agent_windows.add(wid)
                if event.jumper:
                    owned = self.jumper_windows.setdefault(event.jumper, [])
                    if wid in owned:
                        owned.remove(wid)
                    owned.append(wid)  # the latest window it worked in is last
            if event.kind != "app.summon":
                self.history.append(line)
            clients = list(self.clients)
        for q in clients:
            q.put(line)

    def summon(self) -> None:
        """The summon key was pressed: the page puts the cursor in the dive bar."""
        self.formation.bus.emit("app.summon")

    # ------------------------------------------------------------- runs
    def busy(self) -> bool:
        f = self.formation
        return f.running or f.planning or bool(self.run_thread and self.run_thread.is_alive())

    def run(self, text: str, plan: dict[str, Any] | None = None) -> bool:
        with self.lock:
            if self.busy():
                return False
            reviewed = plan_from_dict(plan, self.formation.settings.max_jumpers) if plan else None
            if reviewed is not None and not reviewed.jumpers:
                reviewed = None
            self.run_thread = threading.Thread(target=self._run, args=(text, {"plan": reviewed}), daemon=True)
            self.run_thread.start()
            return True

    def demo(self) -> bool:
        from ..demo import DEMO_REQUEST
        from ..llm.scripted import DemoBrain

        fake = self.formation.desktop.name == "fake"
        delay = 0.05 if fake else 0.8
        kwargs = {
            "factory": lambda spec: DemoBrain(delay=delay),
            "overrides": {"memory": False, "pace_ms": 0 if fake else 250},
            "model_label": "practice brain",
        }
        with self.lock:
            if self.busy():
                return False
            self.run_thread = threading.Thread(target=self._run, args=(DEMO_REQUEST, kwargs), daemon=True)
            self.run_thread.start()
            return True

    def _run(self, text: str, kwargs: dict[str, Any]) -> None:
        try:
            self.formation.run(text, **kwargs)
        except Exception as exc:  # noqa: BLE001
            self.formation.bus.emit("formation.error", message=f"{type(exc).__name__}: {exc}")

    def window_of(self, jumper: str) -> int | None:
        with self.lock:
            owned = self.jumper_windows.get(jumper) or []
            return owned[-1] if owned else None

    # ------------------------------------------------------------ state
    def state(self) -> dict[str, Any]:
        f = self.formation
        runs_dir = f.settings.runs_dir
        try:
            logged = any(p.stat().st_size > 0 for p in runs_dir.glob("*.jsonl"))
        except OSError:
            logged = False
        return {
            "running": f.running,
            "planning": f.planning,
            "model": f.model_spec,
            "planner": f.planner_spec,
            "version": __version__,
            "desktop": f.desktop.name,
            "summon": self.summon_key,
            "logged": logged,
            "settings": f.settings.to_dict(),
        }

    def memory(self) -> dict[str, Any]:
        routines = self.formation.memory.all()
        items = [
            {
                "key": r.key,
                "task": r.task,
                "app": r.app,
                "steps": len(r.steps),
                "uses": r.uses,
                "tokens": r.tokens,
                "ms": round(r.ms),
                "created": r.created,
                "last_used": r.last_used,
                "answer": r.answer[:240],
            }
            for r in routines
        ]
        return {
            "enabled": self.formation.memory.enabled,
            "routines": items,
            "totals": {
                "routines": len(items),
                "replays": sum(r.uses for r in routines),
                "tokens_saved": sum(r.uses * r.tokens for r in routines),
                "model_ms_saved": round(sum(r.uses * r.ms for r in routines)),
            },
        }

    def settings_view(self) -> dict[str, Any]:
        s = self.formation.settings
        return {
            "settings": {key: getattr(s, key) for key in EDITABLE},
            "model": self.formation.model_spec,
            "found": found_models(),
            "config": str(s.home / "config.json"),
            "home": str(s.home),
            "runs": str(s.runs_dir),
        }

    # ------------------------------------------------------------ serve
    def serve(self) -> None:
        dashboard = self

        class Handler(BaseHTTPRequestHandler):
            server_version = "Formation"

            def log_message(self, *args: Any) -> None:  # quiet
                pass

            def _allowed_host(self) -> bool:
                host = (self.headers.get("Host") or "").lower()
                return host in {f"127.0.0.1:{dashboard.port}", f"localhost:{dashboard.port}"}

            def _token_ok(self) -> bool:
                query = parse_qs(urlparse(self.path).query)
                given = self.headers.get("X-Formation-Token") or (query.get("token") or [""])[0]
                return secrets.compare_digest(given, dashboard.token)

            def _send(self, code: int, body: bytes, kind: str = "application/json") -> None:
                self.send_response(code)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Frame-Options", "DENY")
                self.send_header("Referrer-Policy", "no-referrer")
                self.end_headers()
                self.wfile.write(body)

            def _json(self, code: int, data: Any) -> None:
                self._send(code, json.dumps(data, default=str).encode("utf-8"))

            def _guard(self) -> bool:
                if not self._allowed_host():
                    self._send(421, b"wrong host", "text/plain")
                    return False
                if not self._token_ok():
                    self._send(403, b"missing or wrong token: open the link that `formation ui` printed", "text/plain")
                    return False
                return True

            def _query(self, name: str, default: str = "") -> str:
                return (parse_qs(urlparse(self.path).query).get(name) or [default])[0]

            def do_GET(self) -> None:  # noqa: N802
                if not self._guard():
                    return
                path = urlparse(self.path).path
                if path == "/":
                    html = PAGE.read_text(encoding="utf-8").replace("__FORMATION_TOKEN__", dashboard.token)
                    self._send(200, html.encode("utf-8"), "text/html; charset=utf-8")
                elif path == "/events":
                    self._events()
                elif path == "/api/windows":
                    self._json(200, [w.to_dict() for w in dashboard.formation.desktop.list_windows()])
                elif path in {"/api/frame", "/api/view"}:
                    try:
                        wid = int(self._query("w", "0"))
                    except ValueError:
                        wid = 0
                    if wid not in dashboard.agent_windows:
                        self._send(404, b"not an agent window", "text/plain")
                    elif path == "/api/frame":
                        self._frame(wid)
                    else:
                        self._view(wid)
                elif path == "/api/state":
                    self._json(200, dashboard.state())
                elif path == "/api/runs":
                    self._json(200, {"runs": run_summaries(dashboard.formation.settings.runs_dir)})
                elif path == "/api/memory":
                    self._json(200, dashboard.memory())
                elif path == "/api/settings":
                    self._json(200, dashboard.settings_view())
                else:
                    self._send(404, b"not found", "text/plain")

            def do_POST(self) -> None:  # noqa: N802, C901 - one flat switch reads best
                if not self._guard():
                    return
                if not self.headers.get("X-Formation-Token"):
                    self._send(403, b"token header required", "text/plain")
                    return
                origin = self.headers.get("Origin")
                if origin and origin.rstrip("/") not in {f"http://127.0.0.1:{dashboard.port}", f"http://localhost:{dashboard.port}"}:
                    self._send(403, b"cross-site request refused", "text/plain")
                    return
                length = min(int(self.headers.get("Content-Length") or 0), 64_000)
                try:
                    body = json.loads(self.rfile.read(length) or b"{}")
                    if not isinstance(body, dict):
                        body = {}
                except ValueError:
                    body = {}
                path = urlparse(self.path).path
                f = dashboard.formation
                jumper = str(body.get("jumper") or "")
                if path == "/api/run":
                    text = str(body.get("text") or "").strip()
                    plan = body.get("plan") if isinstance(body.get("plan"), dict) else None
                    if not text:
                        self._json(400, {"error": "empty request"})
                    elif dashboard.run(text, plan):
                        self._json(202, {"started": True})
                    else:
                        self._json(409, {"error": "a formation is already flying"})
                elif path == "/api/plan":
                    text = str(body.get("text") or "").strip()
                    if not text:
                        self._json(400, {"error": "empty request"})
                        return
                    if dashboard.busy():
                        self._json(409, {"error": "a formation is already flying"})
                        return
                    try:
                        plan = f.plan_only(text)
                    except Busy:
                        self._json(409, {"error": "a formation is already flying"})
                    except Exception as exc:  # noqa: BLE001
                        self._json(502, {"error": f"{type(exc).__name__}: {exc}"})
                    else:
                        self._json(200, {"plan": plan.to_dict(), "ms": round(plan.ms), "tokens": plan.tokens_in + plan.tokens_out, "model": f.planner_spec})
                elif path == "/api/demo":
                    if dashboard.demo():
                        self._json(202, {"started": True})
                    else:
                        self._json(409, {"error": "a formation is already flying"})
                elif path == "/api/stop":
                    f.stop("stopped from the app")
                    self._json(200, {"stopped": True})
                elif path == "/api/confirm":
                    ok = f.broker.respond(int(body.get("cid", 0) or 0), bool(body.get("allow")))
                    self._json(200 if ok else 404, {"ok": ok})
                elif path == "/api/hold":
                    changed = f.controls.hold(jumper or "*", bool(body.get("on", True)))
                    self._json(200, {"changed": changed})
                elif path == "/api/takeover":
                    on = bool(body.get("on", True))
                    changed = f.controls.hold(jumper, on, takeover=on)
                    shown = False
                    if on and jumper in f.controls.ids():
                        window = dashboard.window_of(jumper)
                        shown = bool(window and f.desktop.show(window))
                    self._json(200, {"changed": changed, "shown": shown})
                elif path == "/api/pull":
                    self._json(200, {"stopped": f.controls.pull(jumper)})
                elif path == "/api/show":
                    try:
                        wid = int(body.get("window") or 0)
                    except (TypeError, ValueError):
                        wid = 0
                    if wid not in dashboard.agent_windows:
                        self._json(404, {"error": "not an agent window"})
                    else:
                        self._json(200, {"shown": bool(f.desktop.show(wid))})
                elif path == "/api/signin":
                    # Formation's own browser, unclaimed, on the sign-in page (Windows only)
                    if getattr(f.desktop, "name", "") == "fake" or sys.platform != "win32":
                        self._json(200, {"opened": False, "why": "Formation's browser runs on Windows"})
                    else:
                        from ..desktop.windows import apps

                        try:
                            apps.open_signin()
                            self._json(200, {"opened": True, "profile": str(apps.browser_profile()), "keeps_signins": apps.keeps_signins()})
                        except Exception as exc:  # noqa: BLE001
                            self._json(500, {"error": str(exc)})
                elif path == "/api/memory/forget":
                    key = str(body.get("key") or "").strip()
                    self._json(200, {"forgot": bool(key) and f.memory.forget(key)})
                elif path == "/api/settings":
                    if dashboard.busy():
                        self._json(409, {"error": "change settings after the landing"})
                        return
                    changes = body.get("changes") if isinstance(body.get("changes"), dict) else {}
                    changed = apply_changes(f.settings, changes)
                    f.apply_settings()
                    if changed:
                        try:
                            save_settings(f.settings, changed)
                        except OSError as exc:
                            self._json(500, {"error": f"could not save: {exc}"})
                            return
                    view = dashboard.settings_view()
                    view["changed"] = changed
                    self._json(200, view)
                else:
                    self._send(404, b"not found", "text/plain")

            def _frame(self, wid: int) -> None:
                desktop = dashboard.formation.desktop
                jpeg = desktop.thumbnail(wid)
                if jpeg is None:
                    self._send(410, b"window gone", "text/plain")
                    return
                rect = desktop.frame(wid) or (0, 0, 0, 0)
                self.send_response(200)
                self.send_header("Content-Type", "image/jpeg")
                self.send_header("Content-Length", str(len(jpeg)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Window-Rect", ",".join(str(int(v)) for v in rect))
                self.end_headers()
                self.wfile.write(jpeg)

            def _view(self, wid: int) -> None:
                desktop = dashboard.formation.desktop
                try:
                    snap = desktop.snapshot(desktop.related([wid]) if hasattr(desktop, "related") else [wid])
                    text = snap.render()
                    body = f"{text}\n\n— {len(snap.nodes)} elements read in {snap.ms:.0f} ms, about {len(text) // 4} tokens".encode("utf-8")
                except Exception as exc:  # noqa: BLE001
                    body = f"could not read this window: {exc}".encode("utf-8")
                self._send(200, body, "text/plain; charset=utf-8")

            def _events(self) -> None:
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Connection", "keep-alive")
                self.end_headers()
                q: queue.Queue[str | None] = queue.Queue()
                with dashboard.lock:
                    backlog = list(dashboard.history)
                    dashboard.clients.append(q)
                try:
                    for line in backlog:
                        self.wfile.write(f"data: {line}\n\n".encode("utf-8"))
                    self.wfile.write(b'data: {"kind": "app.synced"}\n\n')  # the backlog is over: animations may run
                    self.wfile.flush()
                    while True:
                        try:
                            line = q.get(timeout=15)
                        except queue.Empty:
                            self.wfile.write(b": keep-alive\n\n")
                            self.wfile.flush()
                            continue
                        if line is None:
                            break
                        self.wfile.write(f"data: {line}\n\n".encode("utf-8"))
                        self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
                    pass
                finally:
                    with dashboard.lock:
                        if q in dashboard.clients:
                            dashboard.clients.remove(q)

        self.httpd = ThreadingHTTPServer((self.host, self.port), Handler)
        self.httpd.daemon_threads = True
        self.httpd.serve_forever()

    def shutdown(self) -> None:
        with self.lock:
            for q in self.clients:
                q.put(None)
        if self.httpd:
            self.httpd.shutdown()
