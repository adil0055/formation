"""The `formation` command.

    formation "work out 18% of 86.40 and draft a packing list for Goa in notepad"
    formation ui                      dashboard with push-to-talk voice
    formation demo                    watch four jumpers work the practice apps, no model needed
    formation mcp                     MCP server for Claude Code, Codex, Cursor ...
    formation windows | look W | act W "click 3"
    formation bench | doctor | memory | install
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import sys
import threading
import time
from pathlib import Path
from typing import Any

from . import __version__
from .config import Settings, load_settings
from .events import Event, EventBus, RunRecorder

COMMANDS = {"run", "ui", "mcp", "demo", "windows", "look", "act", "bench", "doctor", "memory", "install", "signin", "version"}


# =============================================================== terminal view
def _enable_ansi() -> bool:
    if not sys.stdout.isatty():
        return False
    if sys.platform == "win32":
        try:
            import ctypes

            kernel32 = ctypes.windll.kernel32
            handle = kernel32.GetStdHandle(-11)
            mode = ctypes.c_ulong()
            if kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
                kernel32.SetConsoleMode(handle, mode.value | 0x0004)
        except Exception:  # noqa: BLE001
            return False
    return os.environ.get("NO_COLOR") is None


class TerminalView:
    """Prints the formation as it flies, one colored lane prefix per jumper."""

    def __init__(self, color: bool, verbose: bool = False) -> None:
        self.color = color
        self.verbose = verbose
        self.lock = threading.Lock()
        self.colors: dict[str, str] = {}

    def paint(self, text: str, hex_color: str | None = None, bold: bool = False, dim: bool = False) -> str:
        if not self.color:
            return text
        codes = []
        if bold:
            codes.append("1")
        if dim:
            codes.append("2")
        if hex_color:
            h = hex_color.lstrip("#")
            r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
            codes.append(f"38;2;{r};{g};{b}")
        return f"\033[{';'.join(codes)}m{text}\033[0m" if codes else text

    def out(self, text: str) -> None:
        with self.lock:
            print(text, flush=True)

    def lane(self, jid: str, text: str) -> None:
        color = self.colors.get(jid, "#4EA8FF")
        self.out(f" {self.paint(jid.ljust(3), color, bold=True)} {self.paint('│', color)} {text}")

    def __call__(self, ev: Event) -> None:  # noqa: C901 - a flat switch reads best here
        d, j = ev.data, ev.jumper
        k = ev.kind
        if k == "formation.start":
            self.out("")
            badge = "\033[1;38;2;11;12;16;48;2;255;193;69m FORMATION \033[0m" if self.color else "[FORMATION]"
            self.out(f" {badge}  {d['request']}")
            mode = " · dry run" if d.get("dry_run") else ""
            self.out(self.paint(f" model {d['model']} · planner {d['planner']} · up to {d['max_jumpers']} jumpers{mode}", dim=True))
        elif k == "plan.start":
            self.out(self.paint(" ◆ planning…", "#FFC145"))
        elif k == "plan.memory":
            self.out(self.paint(" ◆ same request as before: plan from muscle memory, no planner call", "#FFC145"))
        elif k == "plan.done":
            jumpers = d.get("jumpers") or []
            palette = ["#FF5C7A", "#3DDC97", "#4EA8FF", "#FFC145", "#B78CFF", "#FF9F45", "#5CE1E6", "#F06BD3"]
            for i, spec in enumerate(jumpers):
                self.colors[spec["id"]] = palette[i % len(palette)]
            if jumpers:
                self.out(self.paint(f" ◆ plan in {d.get('ms', 0) / 1000:.1f} s: {len(jumpers)} jumper(s)", "#FFC145"))
                for spec in jumpers:
                    where = spec.get("launch") or (f"window {spec['window']}" if spec.get("window") else "")
                    after = f" after {', '.join(spec['after'])}" if spec.get("after") else ""
                    self.lane(spec["id"], f"{self.paint(spec['title'], bold=True)}  {self.paint('→ ' + where + after, dim=True)}")
            elif d.get("reply"):
                self.out(f" {d['reply']}")
        elif k == "jumper.start" and j:
            self.colors.setdefault(j, d.get("color") or "#4EA8FF")
        elif k == "jumper.launch" and j:
            self.lane(j, self.paint(f"opening {d['app']}", dim=True))
        elif k == "jumper.window" and j:
            self.lane(j, self.paint(f"window {d.get('title')!r}", dim=True))
        elif k == "jumper.thought" and j:
            for thought in d.get("thoughts") or []:
                self.lane(j, self.paint("# " + thought, dim=True))
            if self.verbose:
                self.lane(j, self.paint(f"model {d.get('ms', 0)} ms · {d.get('tokens_in', 0)}+{d.get('tokens_out', 0)} tok", dim=True))
        elif k == "jumper.action" and j:
            self._pending = getattr(self, "_pending", {})
            self._pending[j] = d.get("human") or d.get("command") or d.get("verb", "")
        elif k == "jumper.acted" and j:
            text = getattr(self, "_pending", {}).pop(j, d.get("verb", ""))
            mark = self.paint("✓", "#3DDC97") if d.get("ok") else self.paint("✗", "#FF4D5E")
            how = d.get("method") or ""
            fg = " · borrowed focus" if d.get("foreground") else ""
            detail = "" if d.get("ok") else "  " + str(d.get("detail"))
            timing = "{} {:.0f} ms{}".format(how, d.get("ms", 0), fg)
            self.lane(j, f"{mark} {text} {self.paint(timing, dim=True)}{detail}")
        elif k == "jumper.memory" and j:
            phase = d.get("phase")
            if phase == "start":
                self.lane(j, self.paint(f"⚡ muscle memory: replaying {d.get('steps')} steps, no model", "#FFC145"))
            elif phase == "hit":
                self.lane(j, self.paint(f"⚡ same screen as last time: answer reused, 0 tokens ({d.get('ms')} ms vs {d.get('saved_ms')} ms)", "#FFC145"))
            elif phase == "check":
                self.lane(j, self.paint("⚡ replayed; the model checks the result", "#FFC145"))
            elif phase == "miss":
                self.lane(j, self.paint(f"⚡ memory lost its way at step {d.get('step')}: the model takes over", "#FFC145"))
        elif k == "jumper.say" and j and not d.get("final"):
            self.lane(j, "» " + str(d.get("text")))
        elif k == "jumper.wait" and j:
            self.colors.setdefault(j, d.get("color") or "#4EA8FF")
            self.lane(j, self.paint(f"waiting for {', '.join(d.get('after') or [])}", dim=True))
        elif k == "jumper.done" and j:
            status = d.get("status")
            color = {"done": "#3DDC97", "asked": "#B78CFF"}.get(status, "#FF4D5E")
            mark = {"done": "✓", "failed": "✗", "asked": "?", "stopped": "■"}.get(status, "!")
            memo = " ⚡" if d.get("from_memory") else ""
            self.lane(j, self.paint(f"{mark} {status} in {d.get('ms', 0) / 1000:.1f} s{memo}: ", color, bold=True) + str(d.get("answer")))
        elif k == "confirm.response":
            pass
        elif k == "formation.stopping":
            self.out(self.paint(f" ■ stopping: {d.get('reason')}", "#FF4D5E", bold=True))
        elif k == "formation.done":
            results = d.get("results") or []
            if not results:
                return
            ok = sum(1 for r in results if r["status"] == "done")
            speed = f" · {d.get('speedup')}× faster than one at a time" if len(results) > 1 else ""
            color = "#3DDC97" if ok == len(results) else "#FFC145"
            self.out("")
            self.out(self.paint(f" {ok}/{len(results)} jumpers done in {d.get('ms', 0) / 1000:.1f} s{speed} · {d.get('tokens', 0):,} tokens", color, bold=True))


def _cli_confirm(view: TerminalView):  # noqa: ANN202
    def ask(req) -> bool:  # noqa: ANN001
        if not sys.stdin.isatty():
            view.out(f" ? {req.jumper} wanted to {req.action} ({req.reason}): refused, nobody to ask")
            return False
        view.out("")
        view.out(view.paint(f" ? {req.jumper} wants to: {req.action} on {req.target}", "#FFC145", bold=True))
        view.out(view.paint(f"   {req.reason}", dim=True))
        try:
            answer = input("   Allow? [y/N] ").strip().lower()
        except EOFError:
            return False
        return answer in {"y", "yes"}

    return ask


# ===================================================================== helpers
def _desktop(args: argparse.Namespace, settings: Settings):  # noqa: ANN202
    from .desktop import get_desktop

    return get_desktop("fake" if getattr(args, "fake", False) else "auto", focus=settings.focus)


def _settings(args: argparse.Namespace, **extra: Any) -> Settings:
    confirm = None
    if getattr(args, "yes", False):
        confirm = "yes"
    elif getattr(args, "no", False):
        confirm = "no"
    values: dict[str, Any] = {
        "model": getattr(args, "model", None),
        "planner_model": getattr(args, "planner_model", None),
        "max_jumpers": getattr(args, "max_jumpers", None),
        "max_steps": getattr(args, "max_steps", None),
        "dry_run": True if getattr(args, "dry_run", False) else None,
        "confirm": confirm,
        "focus": getattr(args, "focus", None),
        "browser": getattr(args, "browser", None),
        "overlay": False if getattr(args, "no_overlay", False) else None,
        "memory": False if getattr(args, "no_memory", False) else None,
        "tile": True if getattr(args, "tile", False) else None,
        "pace_ms": getattr(args, "pace", None),
        "vision": getattr(args, "vision", None),
    }
    for key, value in extra.items():
        if value is not None and values.get(key) is None:
            values[key] = value
    return load_settings(**values)


def _fly(args: argparse.Namespace, settings: Settings, request: str, solo: bool = False, provider_factory=None) -> int:  # noqa: ANN001
    from .formation import Formation

    color = _enable_ansi()
    bus = EventBus()
    view = TerminalView(color, verbose=getattr(args, "verbose", False))
    if not getattr(args, "json", False):
        bus.subscribe(view)
    recorder = None
    if settings.record:
        recorder = RunRecorder(settings.runs_dir)
        bus.subscribe(recorder)
    desktop = _desktop(args, settings)
    formation = Formation(desktop, settings, bus, provider_factory=provider_factory)
    formation.broker.handler = _cli_confirm(view) if settings.confirm == "ask" else None
    overlay = None
    killer = None
    if desktop.name == "windows":
        if settings.overlay:
            from .overlay import GhostOverlay

            overlay = GhostOverlay(bus).start()
        from .desktop.windows.hotkey import EscEsc

        killer = EscEsc(lambda: formation.stop("Esc Esc")).start()
    box: dict[str, Any] = {}

    def target() -> None:
        try:
            box["result"] = formation.run(request, solo=solo)
        except Exception as exc:  # noqa: BLE001
            box["error"] = exc

    worker = threading.Thread(target=target, daemon=True)
    worker.start()
    try:
        while worker.is_alive():
            worker.join(0.2)
    except KeyboardInterrupt:
        formation.stop("Ctrl+C")
        worker.join(20)
    finally:
        if killer:
            killer.stop()
        if overlay:
            if box.get("result"):
                overlay.linger(3.5)  # let the island show how it went
            overlay.stop()
        if recorder:
            recorder.close()
    if "error" in box:
        print(f"formation: {box['error']}", file=sys.stderr)
        return 2
    result = box.get("result")
    if result is None:
        return 130
    if getattr(args, "json", False):
        print(json.dumps(result.to_dict(), ensure_ascii=False, indent=2))
    elif not result.results and result.reply:
        print(f" {result.reply}")
    return 0 if result.ok or not result.results else 1


# ==================================================================== commands
def cmd_run(args: argparse.Namespace) -> int:
    request = " ".join(args.request).strip()
    if not request:
        print('formation: say what to do, e.g. formation "open calculator and work out 12*7"', file=sys.stderr)
        return 2
    return _fly(args, _settings(args), request, solo=args.solo)


def cmd_ui(args: argparse.Namespace) -> int:
    from .formation import Formation
    from .server import Dashboard

    # The dashboard docks left and the agents' windows tile beside it.
    settings = _settings(args, tile=not args.fake and not args.no_tile and not args.no_browser)
    bus = EventBus()
    if settings.record:
        bus.subscribe(RunRecorder(settings.runs_dir))
    desktop = _desktop(args, settings)
    formation = Formation(desktop, settings, bus)
    if desktop.name == "windows":
        if settings.overlay:
            from .overlay import GhostOverlay

            GhostOverlay(bus).start()
        from .desktop.windows.hotkey import EscEsc

        EscEsc(lambda: formation.stop("Esc Esc")).start()
    dash = Dashboard(formation, port=args.port)
    if args.token:
        dash.token = args.token
    if desktop.name == "windows" and settings.summon:
        from .desktop.windows.hotkey import Summon, bring_forward
        from .server.app import TITLE

        def summon() -> None:
            bring_forward(TITLE)
            dash.summon()

        if Summon(summon).start().ok:
            dash.summon_key = Summon.label
    print(f" Formation: {dash.url}")
    keys = "Esc Esc stops every agent" + (f" · {dash.summon_key} brings Formation forward" if dash.summon_key else "")
    print(f" model {formation.model_spec} · {keys} · Ctrl+C quits")
    if not args.no_browser:
        from .server.appwindow import open_app_window

        open_app_window(dash.url, settings.home / "dashboard-window")
    try:
        dash.serve()
    except KeyboardInterrupt:
        formation.stop("quit")
        dash.shutdown()
    except OSError as exc:
        print(f"formation: cannot listen on port {args.port}: {exc}", file=sys.stderr)
        return 2
    return 0


def cmd_mcp(args: argparse.Namespace) -> int:
    from .mcp import main as mcp_main

    settings = _settings(args)
    return mcp_main(settings, overlay=not args.no_overlay, fake=args.fake)


from .demo import DEMO_REQUEST  # noqa: E402 - kept here for callers that import it from the CLI


def cmd_demo(args: argparse.Namespace) -> int:
    from .llm.scripted import DemoBrain

    settings = _settings(args, tile=not args.fake and not args.no_tile, memory=False)
    if not args.pace:
        settings.pace_ms = 0 if args.fake else 250
    settings.confirm = "yes"  # the practice apps are a sandbox: their Send buttons are safe to press
    if args.model:
        from .demo import MODEL_REQUEST

        request = MODEL_REQUEST
        return _fly(args, settings, request)
    settings.model = settings.planner_model = "demo"
    delay = 0.05 if args.fake else 0.8
    print(" Scripted demo: a rule-based stand-in plays the model, so no key is needed.")
    print(" Real runs use your model: formation demo --model claude-cli:haiku (or any vendor:model).")
    return _fly(args, settings, DEMO_REQUEST, provider_factory=lambda spec: DemoBrain(delay=delay))


def _resolve_window(desktop, ref: str) -> int:  # noqa: ANN001
    windows = desktop.list_windows()
    text = ref.strip()
    if text.isdigit() and int(text) > 10_000:
        return int(text)
    if text.lower().startswith("w") and text[1:].isdigit():
        index = int(text[1:]) - 1
        if 0 <= index < len(windows):
            return windows[index].id
    if text.isdigit():
        index = int(text) - 1
        if 0 <= index < len(windows):
            return windows[index].id
    for w in windows:
        if text.lower() in w.title.lower() or text.lower() in w.process.lower():
            return w.id
    raise SystemExit(f"formation: no window matches {ref!r} (see formation windows)")


def cmd_windows(args: argparse.Namespace) -> int:
    from .planner import window_listing

    desktop = _desktop(args, load_settings())
    windows = desktop.list_windows()
    for line, w in zip(window_listing(windows).splitlines(), windows):
        print(f" {line}  [id {w.id}]")
    if not windows:
        print(" (no windows)")
    return 0


def cmd_look(args: argparse.Namespace) -> int:
    desktop = _desktop(args, load_settings())
    wid = _resolve_window(desktop, args.window)
    snap = desktop.snapshot(desktop.related([wid]))
    view = snap.render()
    print(view)
    stats = snap.stats()
    print(f"\n {stats['elements']} elements · {stats['refs']} actionable · {stats['chars']} chars (~{stats['chars'] // 4} tokens) · read in {stats['ms']} ms", file=sys.stderr)
    if args.find:
        print(snap.render_found(args.find, snap.find(args.find)))
    return 0


def cmd_act(args: argparse.Namespace) -> int:
    from .actions import parse
    from .safety import RiskGate

    settings = load_settings(focus=args.focus)
    desktop = _desktop(args, settings)
    wid = _resolve_window(desktop, args.window)
    snap = desktop.snapshot(desktop.related([wid]))
    snap.render()
    parsed = parse("\n".join(args.commands))
    for error in parsed.errors:
        print(f" ✗ {error}")
    gate = RiskGate()
    for action in parsed.actions:
        if action.ref is None and action.target is not None:
            named = snap.by_name(action.target)
            action.ref = named.ref if named is not None else -1
        node = snap.by_ref(action.ref) if action.ref is not None else None
        if action.ref is not None and node is None:
            print(f" ✗ {action.describe()}: not in the view (run formation look first)")
            return 1
        verdict = gate.assess(action, node, snap.window_of(node) if node else desktop.window_info(wid))
        if not verdict.allowed or (verdict.needs_confirmation and not args.yes):
            print(f" ✗ {action.describe()}: {verdict.reason or 'refused'}{'' if verdict.allowed else ''} (add --yes to allow)")
            return 1
        result = desktop.execute(action, node, snap, node.window if node else wid)
        mark = "✓" if result.ok else "✗"
        print(f" {mark} {action.describe()} {('(' + node.label() + ')') if node else ''}: {result.detail} [{result.method} {result.ms:.0f} ms{' · borrowed focus' if result.foreground else ''}]")
        if result.output:
            print(result.output)
        if not result.ok:
            return 1
    return 0


def cmd_bench(args: argparse.Namespace) -> int:
    from .bench import run_bench

    return run_bench(args)


def cmd_doctor(args: argparse.Namespace) -> int:
    from .llm import KEY_VARS, auto_spec, make_provider
    from .llm.claude_cli import claude_path

    ok = True
    print(f" Formation {__version__} · Python {platform.python_version()} · {platform.system()} {platform.release()}")
    settings = load_settings()
    try:
        settings.home.mkdir(parents=True, exist_ok=True)
        print(f" ✓ data folder {settings.home}")
    except OSError as exc:
        ok = False
        print(f" ✗ data folder {settings.home}: {exc}")
    if sys.platform == "win32":
        try:
            started = time.perf_counter()
            from .desktop import get_desktop

            desktop = get_desktop()
            windows = desktop.list_windows()
            print(f" ✓ UI Automation ready in {(time.perf_counter() - started) * 1000:.0f} ms · {len(windows)} windows open")
            if windows:
                snap = desktop.snapshot([windows[0].id])
                print(f" ✓ read {windows[0].title[:40]!r}: {len(snap.nodes)} elements in {snap.ms:.0f} ms")
        except Exception as exc:  # noqa: BLE001
            ok = False
            print(f" ✗ UI Automation: {exc}")
    else:
        print(" · not Windows: only the simulated desktop works here (formation demo --fake)")
    found = [var for var, _ in KEY_VARS if os.environ.get(var)]
    print(f" {'✓' if found else '·'} API keys found: {', '.join(found) if found else 'none'} (names only)")
    path = claude_path()
    print(f" {'✓' if path else '·'} Claude Code CLI: {path or 'not found'}")
    spec, why = auto_spec()
    print(f" → model: {settings.model or spec}  ({'from settings' if settings.model else why})")
    if args.ping:
        from .llm import Message

        try:
            provider = make_provider(settings.model or spec)
            started = time.perf_counter()
            reply = provider.chat("Reply with the single word: ready", [Message("user", "ping")], max_tokens=20)
            provider.close()
            print(f" ✓ model answered {reply.text.strip()[:40]!r} in {(time.perf_counter() - started) * 1000:.0f} ms")
        except Exception as exc:  # noqa: BLE001
            ok = False
            print(f" ✗ model: {exc}")
    return 0 if ok else 1


def cmd_memory(args: argparse.Namespace) -> int:
    from .memory import MuscleMemory
    from .skills import routine_to_skill

    settings = load_settings()
    memory = MuscleMemory(settings.memory_path)
    if args.action == "clear":
        count = memory.clear()
        memory.clear_plans()
        print(f" forgot {count} routines and every remembered plan")
        return 0
    if args.action == "forget":
        print(" forgotten" if memory.forget(args.key or "") else " no such routine")
        return 0
    routines = memory.all()
    if args.action == "export":
        match = [r for r in routines if r.key.startswith(args.key or "")]
        if not match:
            print(" no such routine", file=sys.stderr)
            return 1
        print(routine_to_skill(match[0]))
        return 0
    if not routines:
        print(" Muscle memory is empty. Jobs that finish well are remembered and replay without the model next time.")
        return 0
    for r in routines:
        print(f" {r.key[:8]}  {r.app:<14} {len(r.steps):>2} steps · used {r.uses}× · saves ~{r.tokens:,} tok/{r.ms / 1000:.1f} s  {r.task[:60]}")
    return 0


SKILL_TARGETS = {
    "claude": Path.home() / ".claude" / "skills" / "formation",
    "codex": Path.home() / ".codex" / "skills" / "formation",
}


def cmd_signin(args: argparse.Namespace) -> int:
    if sys.platform != "win32":
        print("Formation's browser runs on Windows.")
        return 1
    from .desktop.windows import apps

    apps.open_signin()
    print("Formation's browser is open. Sign in to the apps your jumpers may use (Gmail, Notion, Slack, Linear ...).")
    print("Jumpers browse only there; your own browser is never touched. Its profile: " + str(apps.browser_profile()))
    if not apps.keeps_signins():
        print("Note: Google Chrome isn't installed, so Formation's browser is Edge in InPrivate windows (Edge signs every")
        print("new profile in to your Windows account, so Formation never uses a signed-in one). Sign-ins there last only")
        print("until its windows close. Install Google Chrome to keep them.")
    return 0


def cmd_install(args: argparse.Namespace) -> int:
    exe = shutil.which("formation")
    command = f'"{exe}" mcp' if exe else f'"{sys.executable}" -m formation mcp'
    print(" Add Formation's MCP server to your agent:\n")
    print(f"   Claude Code   claude mcp add formation -- {command}")
    print(f"   Codex         codex mcp add formation -- {command}")
    cmd_json = json.dumps({"mcpServers": {"formation": {"command": exe or sys.executable, "args": ["mcp"] if exe else ["-m", "formation", "mcp"]}}})
    print(f"   Cursor & co.  add to mcp.json: {cmd_json}")
    source = Path(__file__).with_name("agent_skill") / "SKILL.md"
    if args.skill:
        for name, folder in SKILL_TARGETS.items():
            folder.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, folder / "SKILL.md")
            print(f"\n ✓ skill installed for {name}: {folder / 'SKILL.md'}")
    else:
        print("\n Add --skill to also install the Formation skill for Claude Code and Codex.")
    return 0


# ======================================================================= parser
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="formation", description="Parallel computer use for Windows: a squad of AI agents works your apps at the same time, in the background.")
    parser.add_argument("--version", action="version", version=f"formation {__version__}")
    sub = parser.add_subparsers(dest="command")

    def flight(p: argparse.ArgumentParser) -> None:
        p.add_argument("--model", help="vendor:model for the agents, e.g. anthropic:claude-haiku-5-5, claude-cli:haiku, openai:gpt-6-luna, ollama:qwen3-vl:8b")
        p.add_argument("--planner-model", help="vendor:model for the planner (default: --model)")
        p.add_argument("--max-jumpers", type=int, help="agents flying at once (1-8, default 4)")
        p.add_argument("--max-steps", type=int, help="turns per agent (default 24)")
        p.add_argument("--dry-run", action="store_true", help="plan and decide, but do nothing to the apps")
        p.add_argument("--yes", action="store_true", help="approve send/delete/pay/... actions without asking (passwords stay refused)")
        p.add_argument("--no", action="store_true", help="refuse every send/delete/pay/... action")
        p.add_argument("--focus", choices=["polite", "never"], help="polite: may borrow focus for a moment when an app needs real keys; never: background only")
        p.add_argument("--browser", choices=["formation", "private", "own"], help="where jumpers browse: formation (default: Formation's own profile, sign in once with `formation signin`), private (InPrivate, no accounts), own (your own profile)")
        p.add_argument("--no-overlay", action="store_true", help="no ghost cursors")
        p.add_argument("--no-memory", action="store_true", help="do not replay or save muscle memory")
        p.add_argument("--tile", action="store_true", help="arrange the formation's windows side by side")
        p.add_argument("--pace", type=int, help="pause in ms after each action, to follow along")
        p.add_argument("--vision", choices=["auto", "never", "always"], help="screenshots: auto (when the accessibility tree is empty), never, always")
        p.add_argument("--fake", action="store_true", help="use the simulated desktop")
        p.add_argument("--json", action="store_true", help="print the result as JSON")
        p.add_argument("-v", "--verbose", action="store_true")

    run = sub.add_parser("run", help="fly a request (the default command)")
    run.add_argument("request", nargs="*")
    run.add_argument("--solo", action="store_true", help="skip planning: one agent does everything")
    flight(run)

    ui = sub.add_parser("ui", help="the Formation app: dive bar, live lanes, gear checks, logbook")
    ui.add_argument("--port", type=int, default=7777)
    ui.add_argument("--no-browser", action="store_true")
    ui.add_argument("--token", help="use this session token instead of a random one (for scripts)")
    ui.add_argument("--no-tile", action="store_true", help="leave the agents' windows where they open")
    flight(ui)

    mcp = sub.add_parser("mcp", help="MCP server (stdio) for Claude Code, Codex, Cursor ...")
    flight(mcp)

    demo = sub.add_parser("demo", help="watch four jumpers work the practice apps at once (scripted, no model needed)")
    demo.add_argument("--no-tile", action="store_true")
    flight(demo)

    sub.add_parser("windows", help="list open windows").add_argument("--fake", action="store_true")
    look = sub.add_parser("look", help="print what an agent sees in a window")
    look.add_argument("window", help="number from `formation windows`, w-number, id or part of the title")
    look.add_argument("--find")
    look.add_argument("--fake", action="store_true")
    act = sub.add_parser("act", help='run commands on a window: formation act notepad "type 3 \\"hi\\""')
    act.add_argument("window")
    act.add_argument("commands", nargs="+")
    act.add_argument("--yes", action="store_true")
    act.add_argument("--focus", choices=["polite", "never"], default=None)
    act.add_argument("--fake", action="store_true")

    bench = sub.add_parser("bench", help="measure read speed, parallel speedup and muscle memory")
    bench.add_argument("--jumpers", type=int, default=3)
    bench.add_argument("--think", type=float, default=1.0, help="simulated model time per turn, seconds")
    bench.add_argument("--fake", action="store_true")

    doctor = sub.add_parser("doctor", help="check this machine and the model")
    doctor.add_argument("--ping", action="store_true", help="send one tiny request to the model")

    memory = sub.add_parser("memory", help="list, export or clear muscle memory")
    memory.add_argument("action", nargs="?", choices=["list", "export", "forget", "clear"], default="list")
    memory.add_argument("key", nargs="?")

    install = sub.add_parser("install", help="connect Formation to Claude Code, Codex, Cursor")
    install.add_argument("--skill", action="store_true", help="also install the Agent Skill")
    sub.add_parser("signin", help="open Formation's browser to sign in to the apps jumpers may use (Gmail, Notion, Slack ...)")
    sub.add_parser("version")
    return parser


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    try:
        sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
        sys.stderr.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    except (AttributeError, ValueError):
        pass
    if argv and argv[0] not in COMMANDS and not argv[0].startswith("-"):
        argv = ["run", *argv]
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command is None:
        parser.print_help()
        return 0
    if args.command == "version":
        print(f"formation {__version__}")
        return 0
    handler = globals()[f"cmd_{args.command}"]
    return int(handler(args) or 0)
