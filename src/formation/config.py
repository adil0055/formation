"""Settings: defaults, then ~/.formation/config.json, then FORMATION_* variables, then flags."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Any, Iterable


def data_dir() -> Path:
    base = os.environ.get("FORMATION_HOME")
    return Path(base).expanduser() if base else Path.home() / ".formation"


@dataclass
class Settings:
    model: str = ""  # "" picks one: an API key you have, else Claude Code, else Ollama, else the demo brain
    planner_model: str = ""  # "" = same as model
    max_jumpers: int = 4
    max_steps: int = 24
    dry_run: bool = False
    confirm: str = "ask"  # ask | yes | no: what happens to send/delete/pay/... actions
    focus: str = "polite"  # polite: may borrow focus for a moment when an app needs real keys; never: background only
    overlay: bool = True  # ghost cursors over the windows agents work in
    memory: bool = True  # muscle memory: replay jobs done before
    tile: bool = False  # arrange the formation's windows side by side
    pace_ms: int = 0  # pause after each action, so people can follow (the demo uses 350)
    record: bool = True  # write every run to ~/.formation/runs/*.jsonl
    vision: str = "auto"  # auto: screenshot when the accessibility tree is empty; never; always
    prewarm: bool = True  # start model sessions before they are needed (Claude Code CLI processes)
    prelaunch: bool = True  # open the apps a request names while the planner thinks
    fast_path: bool = True  # one app, one job: skip the planner
    off_limits: str = ""  # apps agents never touch, comma-separated: "bank.exe, keepass"
    always_ask: str = ""  # apps where every action waits for your yes: "outlook, sap"
    summon: bool = True  # formation ui: Ctrl+Alt+Space brings the app forward from any app
    browser: str = "formation"  # formation: Formation's own browser profile (sign in once); private: InPrivate; own: your profile
    home: Path = field(default_factory=data_dir)

    @property
    def runs_dir(self) -> Path:
        return self.home / "runs"

    @property
    def memory_path(self) -> Path:
        return self.home / "memory.json"

    @property
    def skills_dir(self) -> Path:
        return self.home / "skills"

    def to_dict(self) -> dict[str, Any]:
        out = asdict(self)
        out["home"] = str(self.home)
        return out


_ENV = {
    "model": "FORMATION_MODEL",
    "planner_model": "FORMATION_PLANNER_MODEL",
    "max_jumpers": "FORMATION_MAX_JUMPERS",
    "max_steps": "FORMATION_MAX_STEPS",
    "confirm": "FORMATION_CONFIRM",
    "focus": "FORMATION_FOCUS",
    "overlay": "FORMATION_OVERLAY",
    "memory": "FORMATION_MEMORY",
    "vision": "FORMATION_VISION",
    "prewarm": "FORMATION_PREWARM",
    "prelaunch": "FORMATION_PRELAUNCH",
    "fast_path": "FORMATION_FAST_PATH",
    "off_limits": "FORMATION_OFF_LIMITS",
    "always_ask": "FORMATION_ALWAYS_ASK",
    "summon": "FORMATION_SUMMON",
    "browser": "FORMATION_BROWSER",
}

# What the app's Gear tab may change (and save to config.json).
EDITABLE = (
    "model",
    "planner_model",
    "max_jumpers",
    "max_steps",
    "confirm",
    "focus",
    "overlay",
    "memory",
    "tile",
    "vision",
    "off_limits",
    "always_ask",
    "summon",
    "browser",
)
CHOICES = {"confirm": {"ask", "yes", "no"}, "focus": {"polite", "never"}, "vision": {"auto", "never", "always"}, "browser": {"formation", "private", "own"}}


def app_names(value: str) -> set[str]:
    """'Bank.exe, keepass' -> {'bank.exe', 'keepass.exe'}: process names, lowercased."""
    names = set()
    for part in str(value or "").replace(";", ",").replace("\n", ",").split(","):
        name = part.strip().strip('"').lower()
        if not name:
            continue
        name = name.rsplit("\\", 1)[-1].rsplit("/", 1)[-1]
        names.add(name if name.endswith(".exe") else name + ".exe")
    return names


def _coerce(name: str, value: Any) -> Any:
    kind = {f.name: f.type for f in fields(Settings)}[name]
    if kind in ("bool", bool):
        if isinstance(value, bool):
            return value
        return str(value).strip().lower() in {"1", "true", "yes", "on"}
    if kind in ("int", int):
        return int(value)
    if kind in ("Path", Path):
        return Path(str(value)).expanduser()
    return str(value)


def load_settings(**overrides: Any) -> Settings:
    settings = Settings()
    if overrides.get("home") is not None:  # read the config of the folder asked for
        settings.home = Path(overrides["home"]).expanduser()
    path = settings.home / "config.json"
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            for key, value in data.items():
                if hasattr(settings, key) and key != "home":
                    setattr(settings, key, _coerce(key, value))
        except (OSError, ValueError, TypeError):
            pass
    for key, var in _ENV.items():
        if os.environ.get(var):
            try:
                setattr(settings, key, _coerce(key, os.environ[var]))
            except ValueError:
                pass
    for key, value in overrides.items():
        if value is not None and hasattr(settings, key):
            setattr(settings, key, _coerce(key, value) if key != "home" else Path(value))
    _clamp(settings)
    return settings


def _clamp(settings: Settings) -> None:
    settings.max_jumpers = max(1, min(settings.max_jumpers, 8))
    settings.max_steps = max(2, min(settings.max_steps, 80))
    for key, allowed in CHOICES.items():
        if getattr(settings, key) not in allowed:
            setattr(settings, key, Settings.__dataclass_fields__[key].default)


def apply_changes(settings: Settings, changes: dict[str, Any]) -> list[str]:
    """Apply the editable settings in changes; returns the keys that changed."""
    changed = []
    for key, value in changes.items():
        if key not in EDITABLE or value is None:
            continue
        try:
            new = _coerce(key, value)
        except (TypeError, ValueError):
            continue
        if key in CHOICES and new not in CHOICES[key]:
            continue
        if isinstance(new, str):
            new = new.strip()[:400]
        if getattr(settings, key) != new:
            setattr(settings, key, new)
            changed.append(key)
    _clamp(settings)
    return changed


def save_settings(settings: Settings, keys: Iterable[str]) -> Path:
    """Write these settings into ~/.formation/config.json, keeping what else is there."""
    path = settings.home / "config.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        if not isinstance(data, dict):
            data = {}
    except (OSError, ValueError):
        data = {}
    for key in keys:
        if key in EDITABLE:
            data[key] = getattr(settings, key)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, path)
    return path
