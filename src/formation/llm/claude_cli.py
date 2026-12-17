"""Claude through the Claude Code CLI you are already signed in to: no API key.

Each turn is one short-lived `claude -p` process speaking stream-json, taken
from a pool of processes started ahead of time: starting the CLI costs a
second or two, so Formation pays it while the planner thinks or the previous
turn runs, never while an agent waits. Every turn gets a compact history (the
agent's last replies and the newest view), so turns stay fast and cheap
instead of growing with every view. Tools are off (`--tools ""`), MCP servers
and user settings are not loaded, and nothing is saved (`--no-session-persistence`).
"""

from __future__ import annotations

import atexit
import hashlib
import json
import os
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

from .base import Message, Provider, ProviderError, Reply, b64

_CREATE_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0
_TMP = Path(tempfile.gettempdir()) / "formation-claude"


def claude_path() -> str | None:
    return os.environ.get("FORMATION_CLAUDE_PATH") or shutil.which("claude")


def _prompt_file(system: str) -> Path:
    """One file per distinct system prompt, reused across agents and runs."""
    _TMP.mkdir(exist_ok=True)
    digest = hashlib.sha1(system.encode("utf-8")).hexdigest()[:16]
    path = _TMP / f"system-{digest}.txt"
    if not path.exists():
        tmp = path.with_suffix(f".{os.getpid()}.{threading.get_ident()}.tmp")
        tmp.write_text(system, encoding="utf-8")
        try:
            os.replace(tmp, path)
        except OSError:
            tmp.unlink(missing_ok=True)
    return path


class _Session:
    """One claude process, started ahead of time, answering one turn."""

    def __init__(self, exe: str, model: str, system: str) -> None:
        cmd = [
            exe, "-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
            "--tools", "", "--model", model, "--system-prompt-file", str(_prompt_file(system)),
            "--no-session-persistence", "--strict-mcp-config", "--setting-sources", "project",
        ]  # fmt: skip
        env = dict(os.environ)
        env.pop("CLAUDECODE", None)
        env.pop("CLAUDE_CODE_ENTRYPOINT", None)
        try:
            self.proc = subprocess.Popen(
                cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=str(_TMP), env=env,
                creationflags=_CREATE_NO_WINDOW, bufsize=1, text=True, encoding="utf-8", errors="replace",
            )  # fmt: skip
        except OSError as exc:
            raise ProviderError(f"cannot start claude: {exc}") from None
        self.lines: queue.Queue[str | None] = queue.Queue()
        self.stderr: list[str] = []
        self.born = time.monotonic()
        threading.Thread(target=self._pump, daemon=True).start()
        threading.Thread(target=self._drain, daemon=True).start()

    def alive(self) -> bool:
        return self.proc.poll() is None

    def _pump(self) -> None:
        assert self.proc.stdout is not None
        for line in self.proc.stdout:
            self.lines.put(line)
        self.lines.put(None)

    def _drain(self) -> None:
        assert self.proc.stderr is not None
        for line in self.proc.stderr:
            self.stderr.append(line.rstrip())
            del self.stderr[:-20]

    def ask(self, message: Message, timeout: float = 180.0) -> tuple[str, dict, str]:
        content: list[dict] = [
            {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": b64(png)}} for png in message.images
        ]
        content.append({"type": "text", "text": message.text or "."})
        line = json.dumps({"type": "user", "message": {"role": "user", "content": content}}, ensure_ascii=False)
        try:
            assert self.proc.stdin is not None
            self.proc.stdin.write(line + "\n")
            self.proc.stdin.flush()
        except OSError as exc:
            raise ProviderError(f"claude process ended: {exc}; {' '.join(self.stderr[-3:])}") from None
        deadline = time.time() + timeout
        texts: list[str] = []
        model = ""
        while True:
            remaining = deadline - time.time()
            if remaining <= 0:
                raise ProviderError("claude did not answer in time")
            try:
                raw = self.lines.get(timeout=remaining)
            except queue.Empty:
                continue
            if raw is None:
                raise ProviderError(f"claude exited: {' '.join(self.stderr[-3:]) or 'no error output'}")
            try:
                event = json.loads(raw)
            except json.JSONDecodeError:
                continue
            kind = event.get("type")
            if kind == "assistant":
                msg = event.get("message", {})
                model = msg.get("model", model)
                for block in msg.get("content", []):
                    if block.get("type") == "text":
                        texts.append(block.get("text", ""))
            elif kind == "result":
                if event.get("is_error") or event.get("subtype") not in (None, "success"):
                    raise ProviderError(f"claude: {event.get('result') or event.get('subtype')}")
                return "".join(texts) or str(event.get("result") or ""), event.get("usage") or {}, model

    def close(self) -> None:
        if self.proc.poll() is None:
            try:
                if self.proc.stdin:
                    self.proc.stdin.close()
                self.proc.terminate()
                self.proc.wait(timeout=3)
            except Exception:  # noqa: BLE001
                self.proc.kill()


class _Pool:
    """Idle claude processes per (model, system prompt), refilled in the background."""

    MAX_AGE = 600.0  # an idle process older than this is replaced (its login may have refreshed)

    def __init__(self) -> None:
        self.idle: dict[tuple[str, str, str], list[_Session]] = {}
        self.target: dict[tuple[str, str, str], int] = {}
        self.starting: dict[tuple[str, str, str], int] = {}
        self.lock = threading.Lock()
        atexit.register(self.close_all)

    def want(self, key: tuple[str, str, str], n: int) -> None:
        with self.lock:
            self.target[key] = max(self.target.get(key, 0), n)
        self.refill(key)

    def refill(self, key: tuple[str, str, str]) -> None:
        with self.lock:
            missing = self.target.get(key, 0) - len(self.idle.get(key, [])) - self.starting.get(key, 0)
            if missing <= 0:
                return
            self.starting[key] = self.starting.get(key, 0) + missing
        for _ in range(missing):
            threading.Thread(target=self._start, args=(key,), daemon=True).start()

    def _start(self, key: tuple[str, str, str]) -> None:
        try:
            session = _Session(*key)
        except ProviderError:
            session = None
        with self.lock:
            self.starting[key] = max(0, self.starting.get(key, 0) - 1)
            if session is not None:
                self.idle.setdefault(key, []).append(session)

    def take(self, key: tuple[str, str, str]) -> _Session:
        stale: list[_Session] = []
        session = None
        with self.lock:
            sessions = self.idle.get(key, [])
            while sessions:
                candidate = sessions.pop(0)
                if candidate.alive() and time.monotonic() - candidate.born < self.MAX_AGE:
                    session = candidate
                    break
                stale.append(candidate)
        for s in stale:
            s.close()
        if session is None:
            session = _Session(*key)  # nothing warm: start one now
        self.refill(key)
        return session

    def close_all(self) -> None:
        with self.lock:
            sessions = [s for group in self.idle.values() for s in group]
            self.idle.clear()
            self.target.clear()
        for s in sessions:
            s.close()


POOL = _Pool()


class ClaudeCLIProvider(Provider):
    vendor = "claude-cli"
    stateful = False  # every turn sends a compact history to a fresh, pre-started process

    def __init__(self, model: str = "haiku") -> None:
        super().__init__(model or "haiku")
        self.exe = claude_path()
        if not self.exe:
            raise ProviderError("the claude command was not found (install Claude Code, or set FORMATION_CLAUDE_PATH)")

    def warm(self, system: str, n: int = 1) -> None:
        """Start n processes for this prompt now, so later turns do not wait for one."""
        POOL.want((self.exe, self.model, system), n)

    def close(self) -> None:
        pass  # sessions are single-use; idle ones belong to the pool

    HEDGE_AFTER = 9.0  # seconds: a turn slower than this is asked again on a second session

    def chat(self, system: str, messages: list[Message], max_tokens: int = 700) -> Reply:
        """One turn. If the service is slow to answer (it retries overloaded requests
        quietly), the same question goes to a second session and the first answer wins."""
        key = (self.exe, self.model, system)
        message = self._collapse(messages)[0]
        answers: queue.Queue = queue.Queue()
        sessions: list[_Session] = []

        def ask(session: _Session) -> None:
            try:
                answers.put((True, session.ask(message)))
            except Exception as exc:  # noqa: BLE001
                answers.put((False, exc))

        started = time.perf_counter()
        try:
            for attempt in range(2):
                session = POOL.take(key)
                sessions.append(session)
                threading.Thread(target=ask, args=(session,), daemon=True).start()
                try:
                    ok, value = answers.get(timeout=self.HEDGE_AFTER if attempt == 0 else 180.0)
                except queue.Empty:
                    continue  # slow: hedge with a second session
                if not ok and len(sessions) == 2:
                    try:  # one failed: the other may still answer
                        ok, value = answers.get(timeout=180.0)
                    except queue.Empty:
                        pass
                break
            else:
                raise ProviderError("claude did not answer in time")
        finally:
            for session in sessions:
                session.close()
        if not ok:
            raise value if isinstance(value, ProviderError) else ProviderError(str(value))
        text, usage, model = value
        return Reply(
            text=text,
            input_tokens=int(usage.get("input_tokens", 0))
            + int(usage.get("cache_read_input_tokens", 0))
            + int(usage.get("cache_creation_input_tokens", 0)),
            output_tokens=int(usage.get("output_tokens", 0)),
            ms=(time.perf_counter() - started) * 1000,
            model=model or self.model,
        )

    @staticmethod
    def _collapse(messages: list[Message]) -> list[Message]:
        """A process takes one user message: fold the short history into it."""
        if len(messages) <= 1:
            return list(messages)
        history = []
        for m in messages[:-1]:
            if m.role == "assistant":
                history.append(f"--- You replied:\n{m.text}")
            elif m.text and m.text != "(earlier view omitted)":
                history.append(f"--- Earlier:\n{m.text}")
        last = messages[-1]
        text = "Your earlier turns in this job:\n" + "\n".join(history[-6:]) + "\n\n--- Now:\n" + last.text
        return [Message("user", text, last.images)]
