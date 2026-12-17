"""App skills: short notes an agent gets when it works in a given app.

A skill is a Markdown file with front matter naming the apps it is for:

    ---
    name: excel
    apps: [excel.exe, excel]
    ---
    - The formula bar is the edit "Formula Bar"; type into it, then key enter.

Built-in skills ship in formation/app_skills/. Add your own in
~/.formation/skills/ or .formation/skills/ in the folder you run from; Agent
Skills folders (SKILL.md) work too when their front matter has `apps:`.
A routine from muscle memory can be exported as a skill (`formation memory export`).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from .memory import Routine

_FRONT = re.compile(r"^---\s*\n(.*?)\n---\s*\n?(.*)$", re.S)


@dataclass
class AppSkill:
    name: str
    apps: list[str]
    text: str
    source: str = ""


def parse_skill(raw: str, source: str = "") -> AppSkill | None:
    m = _FRONT.match(raw.lstrip("﻿"))
    if not m:
        return None
    meta: dict[str, str] = {}
    for line in m.group(1).splitlines():
        if ":" in line:
            key, value = line.split(":", 1)
            meta[key.strip().lower()] = value.strip()
    apps_raw = meta.get("apps", "")
    if not apps_raw:
        return None
    apps = [a.strip().strip("'\"").lower() for a in apps_raw.strip("[]").split(",") if a.strip()]
    body = m.group(2).strip()
    name = meta.get("name") or (Path(source).stem if source else "skill")
    return AppSkill(name=name, apps=apps, text=body, source=source)


class SkillBook:
    def __init__(self, folders: list[Path] | None = None) -> None:
        self.skills: list[AppSkill] = []
        builtin = Path(__file__).with_name("app_skills")
        for folder in [builtin, *(folders or [])]:
            self._load_folder(folder)

    def _load_folder(self, folder: Path) -> None:
        if not folder.is_dir():
            return
        for path in sorted(folder.rglob("*.md")):
            try:
                skill = parse_skill(path.read_text(encoding="utf-8"), str(path))
            except OSError:
                continue
            if skill:
                self.skills.append(skill)

    def for_apps(self, names: list[str], limit: int = 2500) -> str:
        wanted = {n.strip().lower() for n in names if n}
        wanted |= {n.removesuffix(".exe") for n in wanted}
        chunks: list[str] = []
        seen: set[str] = set()
        for skill in self.skills:
            if skill.name in seen:
                continue
            if any(app in wanted or app.removesuffix(".exe") in wanted for app in skill.apps):
                chunks.append(f"[{skill.name}]\n{skill.text}")
                seen.add(skill.name)
        text = "\n\n".join(chunks)
        return text[:limit]


def routine_to_skill(routine: Routine) -> str:
    """Write a routine as a portable skill any agent can follow."""
    lines = [
        "---",
        f"name: {re.sub(r'[^a-z0-9]+', '-', routine.task.lower()).strip('-')[:48] or 'routine'}",
        f"description: How to {routine.task.rstrip('.')} (recorded by Formation)",
        f"apps: [{routine.app}]",
        "---",
        "",
        f"# {routine.task}",
        "",
        "Steps that worked, in order (elements by role and name):",
        "",
    ]
    for i, step in enumerate(routine.steps, 1):
        action = step.get("action", {})
        loc = step.get("loc") or {}
        verb = action.get("verb", "")
        target = f'{loc.get("role", "")} "{loc.get("name") or loc.get("aid") or ""}"'.strip() if loc else ""
        extra = ""
        if action.get("text") is not None:
            extra = f' with "{action["text"]}"'
        elif action.get("word"):
            extra = f" {action['word']}"
        lines.append(f"{i}. {verb} {target}{extra}".rstrip())
    if routine.answer:
        lines += ["", f"Expected result: {routine.answer}"]
    return "\n".join(lines) + "\n"
