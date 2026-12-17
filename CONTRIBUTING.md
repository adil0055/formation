# Contributing to Formation

Thanks for helping. The fastest way in:

```powershell
git clone https://github.com/adil0055/formation; cd formation
python -m venv .venv; .venv\Scripts\activate
pip install -e ".[dev]"
pytest
```

`pytest` runs everything on the simulated desktop (any OS). On Windows it also runs `tests/test_windows.py`,
which opens and drives Formation's own practice and playground windows only. Use `pytest -m "not windows"` to skip
those.

## Map of the code

| Path | What lives there |
| --- | --- |
| `src/formation/formation.py` | the orchestrator: plan, then fly every jumper in parallel |
| `src/formation/planner.py` | the base: one request → independent jobs |
| `src/formation/jumper.py` | one agent's loop: observe → think → act, ownership, safety, muscle memory |
| `src/formation/snapshot.py` | the accessibility view and its text rendering (`[12] button "Save"`) |
| `src/formation/actions.py` | the command language and its parser |
| `src/formation/safety.py` | the risk gate and approvals |
| `src/formation/memory.py` | muscle memory: routines and remembered plans |
| `src/formation/llm/` | model providers, one small file each, standard library HTTP only |
| `src/formation/desktop/windows/` | the Windows backend: UI Automation, Win32, capture, launching, executor |
| `src/formation/desktop/fake.py` | the simulated desktop used by tests and `--fake` |
| `src/formation/overlay/` | ghost cursors |
| `src/formation/server/` | the app, `formation ui` (standard library HTTP + server-sent events; the page is `dashboard.html`) |
| `src/formation/mcp/` | the MCP server |
| `src/formation/app_skills/` | built-in app notes |

## Good first contributions

- **An app skill.** A short Markdown file in `src/formation/app_skills/` that tells agents how an app's
  accessibility tree is laid out (button names, where results appear, which dialogs to expect). Test it by
  running `formation look <window>` on the app and reading what an agent would see.
- **A provider.** Copy `llm/gemini.py`, keep it to the standard library, add it to `make_provider`.
- **An executor fallback.** If a control type does not respond to UI Automation in the background, add
  a strategy to `desktop/windows/executor.py`, with a test window that shows the problem.

## A new platform

A backend is one class implementing `desktop/base.py:Desktop`: list windows, build a `Snapshot` of
some windows, execute an `Action` on a `Node`, launch an app, optionally capture a window. macOS (AX via
pyobjc) and Linux (AT-SPI) are the most wanted. Everything else (planner, jumpers, memory, safety, MCP,
app) works unchanged; `desktop/fake.py` is a complete, small example.

## Style

- Plain words in everything a person or a model reads: prompts, errors, README.
- No new runtime dependencies without a strong reason. Providers and the app use the standard library.
- Every behavior change comes with a test on the simulated desktop.
