<p align="center">
  <img src="docs/assets/logo.svg" width="88" alt="The Formation mark: four dots in a ring, a formation seen from below">
</p>

<h1 align="center">Formation</h1>

<p align="center"><b>One request, a whole formation.</b><br>
A team of AI agents works your apps (Gmail, Slack, Notion, Linear, GitHub, and the desktop tools<br>
your team lives in) at the same time, in the background. You watch every one, steer any one,<br>
and nothing risky happens without your yes.</p>

<p align="center">
  <img alt="Windows 10 and 11" src="https://img.shields.io/badge/Windows-10%20%7C%2011-0078D4?logo=windows&logoColor=white">
  <img alt="Python 3.10+" src="https://img.shields.io/badge/python-3.10%2B-3776AB?logo=python&logoColor=white">
  <img alt="MIT license" src="https://img.shields.io/badge/license-MIT-111111">
  <img alt="MCP server" src="https://img.shields.io/badge/MCP-server-8A2BE2">
  <img alt="Any model, or no API key" src="https://img.shields.io/badge/model-any%20%C2%B7%20or%20no%20API%20key-1640C4">
</p>

<p align="center">
  <img src="docs/assets/formation-app.webp" width="1000" alt="The Formation app. A four-line request is typed into the dive bar: reply to Sam in the practice inbox, file an issue, write call notes, post in #support. A first look names the practice inbox, issues, docs and chat. After the jump, four lanes show live pictures of the practice apps while the jumpers work; one is held for a moment. The reply's Send stops at a gear check, 1 of 2, listing what the jumper did just before, and is allowed; so is the chat post. The landing report reads: All 4 landed, 2.6 times faster than one at a time.">
</p>

<p align="center"><sub>The practice jump, recorded from the app on a Windows 11 laptop: Formation's practice apps (an inbox, an issue tracker, docs and team chat, made-up data) in real windows, flown by the scripted practice brain (no model, nothing sent anywhere). The time includes both gear checks.</sub></p>

## Try it in two minutes

Windows 10 or 11, Python 3.10 or later.

```powershell
pip install git+https://github.com/adil0055/formation
```

```powershell
formation ui
```

If PowerShell says `formation` is not recognized, Python's `Scripts` folder isn't on your PATH: run
`py -m formation ui` instead (every command works that way).

The app opens on the left of your screen and offers a **practice jump**: a customer reports a bug, and
four jumpers handle it at once in Formation's practice apps (reply in the inbox, file the issue, write
the call notes, tell #support). A scripted brain flies it, so you need no model and no key. Hold a jumper
while it flies, open its Agent's view, and answer the two gear checks.

Then put it to work in your own apps. Sign in once, in Formation's own browser, to the apps you want help
with:

```powershell
formation signin
```

Formation finds a model by itself ([how](#pick-a-model)); with [Claude Code](https://claude.com/claude-code)
installed it uses your login, no API key. From any app, **Ctrl+Alt+Space** brings Formation back.

## You stay the pilot in command

Computer-use agents today fly solo: one agent, one task at a time, usually on your own mouse and keyboard
while you wait. Formation sends a team, so the app is built for supervising one.

<table>
<tr>
<td width="33%" valign="top"><img src="docs/assets/app-dive-bar.webp" alt="The dive bar with a three-line request for the practice apps, and the first look underneath: jumper A in the practice inbox, B in practice issues, C in practice chat."></td>
<td width="33%" valign="top"><img src="docs/assets/app-plan.webp" alt="A dive plan with three jumpers, each with its job and the app it may use, every job editable."></td>
<td width="33%" valign="top"><img src="docs/assets/app-hold.webp" alt="Lanes with live pictures of their windows: A has landed after replying to Maya Chen in the practice inbox, B is on hold behind a cover that says B is waiting."></td>
</tr>
<tr>
<td valign="top"><b>Ask.</b> Type, or hold Space and talk. A <i>first look</i> shows the jumpers your words point to before any model is asked.</td>
<td valign="top"><b>Plan first.</b> Ctrl+Enter shows the dive plan. Rewrite a job or drop a jumper, then jump with exactly that plan.</td>
<td valign="top"><b>Steer.</b> Every jumper gets a lane with a live picture of its window. Hold one, take its controls, or stop just that one.</td>
</tr>
<tr>
<td valign="top"><img src="docs/assets/app-gear-check.webp" alt="A gear check, 1 of 2: A wants to click Send in the practice inbox, with what it did just before and the buttons Don't allow, Take the controls and Allow once."></td>
<td valign="top"><img src="docs/assets/app-landed.webp" alt="The landing report: every jumper landed, with the time, the speed-up and the answers to copy."></td>
<td valign="top"><img src="docs/assets/app-logbook.webp" alt="The logbook: past jumps with their times and tokens, and what muscle memory saved."></td>
</tr>
<tr>
<td valign="top"><b>Gear checks.</b> Send, post, pay, delete or submit waits for you, with what the jumper did just before. Allow once, don't, or take over.</td>
<td valign="top"><b>Landing.</b> Time, speed-up, tokens, answers to copy, and anything that couldn't be done, with the reason.</td>
<td valign="top"><b>Logbook.</b> Every jump, and every routine in muscle memory with the time and tokens it saved.</td>
</tr>
</table>

## Why it is different

1. **A team, not a soloist.** A planner splits your request into independent jobs. Each job gets its own
   agent (a *jumper*) and its own windows, and every jumper flies at the same time. Four jobs finish in
   about the time of the slowest one.
2. **Your apps, signed in once.** Web apps (Gmail, Google Calendar and Docs, Notion, Slack, Linear,
   GitHub, Figma, HubSpot …) open in Formation's own browser: a separate Chrome profile where you sign in
   once. Your own browser, and everything you're signed in to there, is never touched.
3. **Background, for real.** Jumpers read each window's accessibility tree and act through it: UI
   Automation's Invoke, Value, Toggle and Selection. In a web page they post keys straight to the page,
   so rich text editors (the kind Gmail, Notion and Slack use) get real typing while the window sits
   behind yours. No pointer moves, no focus is stolen, and you keep typing in your own app.
4. **Desktop apps too.** Windows' own tools, line-of-business apps from 2009, and Excel and Word through
   Office's own object model (UI Automation "sets" an Excel cell and reports success while the
   workbook never changes; Formation found that out so you don't have to).
5. **Muscle memory.** When a job finishes, its steps are saved with a locator for every element. The same
   job later replays without the model; if the screen ends up exactly as before, the answer is reused.
6. **Yours.** It runs on your PC, with any model, including one on your own machine. It sends nothing to
   us. MIT licensed.

## Measured

### The practice jump, on a Windows 11 laptop

```powershell
formation demo
```

```text
 ◆ plan in 0.8 s: 4 jumper(s)
 j1  │ Reply to Sam Okafor  → practice inbox
 j2  │ File: Login fails on Safari  → practice issues
 j3  │ Notes: Acme renewal call  → practice docs
 j4  │ Post in #support  → practice chat
 j4  │ ✓ click "# support" invoke 26 ms
 j1  │ ✓ click "Sam Okafor, Acme Robotics: Logi…" invoke 11 ms
 j3  │ ✓ click "New page" invoke 9 ms
 j2  │ ✓ click "New issue" invoke 11 ms
 j4  │ ✓ type "Acme's Safari sign-in bug i…" → Message #support keys 146 ms
 j1  │ ✓ type "Thanks Sam, we're on it. A …" → Message Body keys 209 ms
 j3  │ ✓ type "Acme renewal call" → Page title keys 256 ms
 j2  │ ✓ type "Login fails on Safari" → Issue title keys 278 ms
 j4  │ ✓ press enter keys 130 ms
 j1  │ ✓ click "Send" invoke 47 ms
 j3  │ ✓ type "Safari bug: fix ships Frida…" → Page content keys 73 ms
 …
 j4  │ ✓ done in 3.7 s: Posted in #support: Acme's Safari sign-in bug is filed, fix ships Friday
 j1  │ ✓ done in 3.7 s: Replied to Sam Okafor: Thanks Sam, we're on it. A fix ships Friday
 j3  │ ✓ done in 3.8 s: Page "Acme renewal call" · 3 lines: Safari bug: fix ships Friday / …
 j2  │ ✓ done in 4.4 s: Created ORB-143: Login fails on Safari (High)

 4/4 jumpers done in 5.8 s · 2.82× faster than one at a time · 11,826 tokens
```

A real run in real windows, lightly trimmed (…), with the scripted practice brain standing in for a model:
it thinks for a fixed 0.8 s a step, so this measures Formation itself, and its tokens are what a model
would read. The terminal demo approves the two sends by itself, because the practice apps are a sandbox;
`formation ui` asks you. Every typed word went to the page in the background, rich editor included.

| What | Result |
| --- | --- |
| The practice jump: 4 jumpers in 4 practice apps, scripted brain (5 runs) | **5.4–6.0 s, 2.8–3× faster** than one at a time |
| Filing an issue in the practice tracker, first time, scripted brain | 4.6 s · 3 model calls |
| The same request again, from muscle memory | **1.2 s · 0 tokens** |
| Read a whole practice inbox window (42 elements, median of 10 reads) | **25 ms**, ~280 tokens |

### With Claude Haiku: our first benchmark

Before the practice apps, we measured Formation with Claude Haiku (through a Claude Code login) on four
desktop apps at once: Calculator, Excel, Edge and Word.

| What | Result |
| --- | --- |
| The 4 jobs, end to end, before the speed work | 36.2 s · 659,179 tokens |
| The same 4 jobs after it (sessions started early, apps opened while planning, short history) | **16.8 s · 61,470 tokens** |
| One job on its own (a Word document), no planner call | 6.9 s · 7,137 tokens |
| A job the second time, from muscle memory | **1.1 s · 0 tokens** (8.9 s first) |

Real-model runs in real web apps (Gmail, Notion, Slack, Linear) are next. One honest caveat: a long web
page is big. A long article reads in about 0.5 s as ~4,500 tokens, more than a screenshot, though every
link on it is then directly clickable.

## Pick a model

Formation finds one by itself, in this order: an API key in your environment, then
[Claude Code](https://claude.com/claude-code) (your existing login, no key), then a running
[Ollama](https://ollama.com), then the practice brain. Choose in the app (Gear > Brain) or with
`--model vendor:model`:

| Spec | Needs |
| --- | --- |
| `claude-cli:haiku` (or `sonnet`, `opus`) | Claude Code installed and signed in. No API key. |
| `anthropic:claude-haiku-5-5` | `ANTHROPIC_API_KEY` |
| `openai:gpt-6-luna` | `OPENAI_API_KEY` |
| `gemini:gemini-3.1-flash-lite` | `GEMINI_API_KEY` |
| `openrouter:anthropic/claude-haiku-5.5` | `OPENROUTER_API_KEY` |
| `ollama:qwen3-vl:8b`, `lmstudio:...`, `vllm:...` | a local server; nothing leaves your PC |
| `groq:`, `deepseek:`, `xai:`, `mistral:`, `together:`, `fireworks:` | that vendor's key |
| `openai-compatible:MODEL@http://host:port/v1` | any OpenAI-compatible endpoint |

`--planner-model` (or Gear > Model the planner uses) sets a stronger model for the planner.
`formation doctor --ping` checks the setup.

## Your apps

Web apps open in **Formation's browser**, a Chrome profile of its own on your PC. Sign in there once:
`formation signin`, or Gear > Browser > Sign in to your apps. Where a jumper finds a sign-in page, it
stops and tells you; it never signs in by itself.

- **Why Chrome, not Edge.** On a PC where you sign in to Windows with a Microsoft account, Edge signs
  every new profile in to that account and syncs it, so an Edge profile is never really separate. Without Chrome, Formation's Edge windows are InPrivate with sync
  off: still none of your accounts, but sign-ins last only until those windows close.
- **One keyboard per browser.** A Chromium browser takes keys in one of its windows at a time, so jumpers
  in the same browser take turns of a few milliseconds, and check that what they typed arrived.
- **Windows told apart by title.** Several apps opening at once in one browser can't swap windows: each
  launch waits for the window whose title shows its app.
- **Other modes** (Gear > Browser, or `"browser"` in the config): `private` (no accounts at all) and `own`
  (your own profile, everything you're signed in to; gear checks still apply).

App names the planner knows: `gmail`, `google calendar`, `google docs`, `google sheets`, `notion`,
`slack`, `linear`, `github`, `figma`, `hubspot`, `chatgpt`, `claude`, and any address (a deep link like
`https://linear.app/acme/issue/ACME-12` is best). Practice apps: `practice inbox`, `practice issues`,
`practice docs`, `practice chat`.

## How it works

```mermaid
flowchart LR
    U[You: voice or text] --> B[Base: planner]
    B -->|job 1| J1[Jumper A]
    B -->|job 2| J2[Jumper B]
    B -->|job 3| J3[Jumper C]
    subgraph each jumper, in parallel
      O[Read its windows<br/>UI Automation, one cached call] --> M[Model writes commands<br/>click 12 · type 7 "…"]
      M --> G[Safety gate<br/>ownership · plan · passwords · gear checks]
      G --> X[Executor<br/>patterns → keys to the page → window messages → borrowed focus]
      X --> O
    end
    J1 & J2 & J3 --> R[Lanes, cursors, landing report,<br/>logbook, run log]
```

- **Eyes.** One UI Automation cache request fetches a window's entire control tree with every property
  the agent needs, in a single cross-process call. It is rendered like a screen reader would read it, and
  every element the agent can use gets a number: `[12] button "Send"`, `[7] edit "Message Body" (empty)`.
- **Language.** Agents answer with plain command lines (`click 12`, `type 7 "hello"`, `key 7 enter`,
  `select 4 "Green"`, `done "…"`). Small models get it right, and every line is checked before it runs.
- **Hands.** Each command tries the background ways first: UI Automation patterns; in web pages, keys
  posted to the page's own window (after making sure the field has the focus, since a
  stray key in a web app is a shortcut); window messages for classic Win32 controls. Only when an app
  accepts nothing else does the *focus broker* borrow the real keyboard or mouse: it waits for a pause in
  your own typing, brings the window forward for about 150 ms, then puts your window and pointer back.
  Never with `--focus never`.
- **Eyes, plan B.** When an app has no accessibility tree (games, canvases), the jumper asks for a
  screenshot of *its own window* (`PrintWindow`, works behind other windows) and can click by
  coordinates.
- **Ownership.** Every window belongs to one jumper. A jumper can only act on its own windows and their
  dialogs; two jumpers never fight over one window.
- **Steering.** Hold, take-over and stop reach a jumper between steps. A held jumper drops the commands
  it had not run yet, and reads its window again before it carries on, so it picks up from whatever you
  changed.

## Use it from Claude Code, Codex, Cursor (MCP)

Formation is also an MCP server. Your coding agent becomes the brain and gets a pair of hands for every
window, with no API key at all.

```powershell
formation install --skill
```

This prints the exact commands for your machine and installs the Formation Agent Skill for Claude Code
and Codex. For Claude Code it is:

```powershell
claude mcp add formation -- formation mcp
```

Tools: `desktop_windows`, `app_open`, `window_view`, `window_act`, `window_screenshot`, `formation_run`.
Call `window_act` on several windows in one turn and they run in parallel. Risky actions come back as
`needs_confirmation`, so the agent has to ask you first.

## Muscle memory

```powershell
formation memory
formation memory export 3f2a9c1d > SKILL.md
```

The first command lists what Formation remembers (the app's Logbook shows the same); the second turns a
remembered routine into a portable Agent Skill any agent can follow. Remembered requests skip the planner
too, so a repeated request makes zero model calls when the screen ends up the same as last time (a web
app gets a moment to finish drawing first). If an element cannot be found on replay, the model takes over
from that step.

## App skills

Jumpers get short notes for the app they are in: Gmail's compose fields, Slack's message box, Linear's
issue form, Notion's blocks, GitHub's deep links, Excel's Name Box, Settings pages. They are hints the
jumper checks against what it sees, since web apps change. Built-in skills live in
[`src/formation/app_skills`](src/formation/app_skills). Add your own Markdown files to
`~/.formation/skills/`:

```markdown
---
name: my-crm
apps: [mycrm.exe]
---
- New contact: click "Add", fill "First name" and "Last name", then click "Save".
```

## Safety

- Jumpers only touch windows they own, and their dialogs.
- **The plan is a boundary.** A jumper that wants to open an app its plan didn't give it stops and asks.
- **Gear checks.** Sending, deleting, paying, buying, posting, submitting and similar actions wait for
  your yes, shown with which jumper, which window, why it is asking, and the last three things it did.
  **Enter in a chat box counts as sending** (Slack, Teams, Discord, WhatsApp, ChatGPT), and where Enter
  sends, a jumper can only type one line, so a new line can't sneak a message out. In the terminal it is
  a prompt; an MCP caller must pass `confirm: true` after asking you. `--yes` approves them, `--no`
  refuses them all.
- **A browser of its own.** Formation's browser is a separate Chrome profile with only the sign-ins you
  gave it; your own browser is never touched. It never signs in by itself and never types passwords.
- **Off-limits and always-ask apps.** Name apps agents must never open or touch (a banking app, a
  password manager), and apps where every click and keystroke waits for you: Gear > Safety in the app, or
  `off_limits` and `always_ask` in `~/.formation/config.json`.
- **Never passwords.** Formation never types into password fields, whatever the model or the caller asks.
- **Hold, take over, stop.** Any jumper can be held, taken over or stopped on its own. **Esc twice**,
  from any app, stops every agent at once; so do Ctrl+C and the app's Stop button.
- Text on screen is treated as untrusted data, never as instructions, to blunt prompt injection; the gear
  checks are the backstop, since on-screen text can never approve a risky action.
- `--dry-run` plans and decides but changes nothing; `--focus never` keeps everything in the background.
- The app listens on 127.0.0.1 only, checks the Host header, needs a per-session token, and refuses to be
  framed. Its live views show only the windows agents are working in.
- Agents work in **files of their own**: Notepad, Excel and Word open a new file in a temp folder, never
  one of yours.

**What leaves your computer:** the accessibility text of the windows the jumpers work in (and a screenshot
of such a window, only when an agent asks for one) goes to the model you picked. With a local model
(Ollama, LM Studio, vLLM), nothing leaves. Formation has no telemetry. Every run is logged locally to
`~/.formation/runs/`. Details: [SECURITY.md](SECURITY.md).

## Keyboard

| Keys | Where | Does |
| --- | --- | --- |
| Ctrl+Alt+Space | anywhere in Windows | bring Formation forward |
| Esc Esc | anywhere in Windows | stop every jumper |
| Enter / Ctrl+Enter | dive bar | jump / plan first |
| Space (hold) | outside a text box | talk |
| H / T / X | a focused lane | hold / take the controls / stop this one |
| Enter / Esc / T | a gear check | allow once / don't allow / take the controls |
| Ctrl+1 / 2 / 3 | the app | Jump, Logbook, Gear |

## Commands

| Command | What it does |
| --- | --- |
| `formation ui` | the app: dive bar, live lanes, gear checks, logbook, gear |
| `formation "…"` | plan and fly a request in the terminal (`--solo` skips planning, `--tile` arranges the windows) |
| `formation signin` | open Formation's browser to sign in to the apps jumpers may use |
| `formation demo` | the practice jump in the terminal, no model needed (`--model …` to use a real one) |
| `formation mcp` | MCP server over stdio |
| `formation windows` | list open windows |
| `formation look <window>` | print exactly what an agent sees in a window |
| `formation act <window> "click 3"` | run commands on a window yourself |
| `formation bench` | read speed, parallel speedup, muscle memory, on your machine |
| `formation memory [list\|export\|forget\|clear]` | manage muscle memory |
| `formation doctor [--ping]` | check UI Automation, models and keys |
| `formation install [--skill]` | connect Claude Code, Codex, Cursor |

## Limits, today

- Windows only. The core (planner, jumpers, memory, safety, MCP, app) is platform-neutral, and a macOS
  (AX) or Linux (AT-SPI) backend is one `Desktop` class: see [CONTRIBUTING.md](CONTRIBUTING.md).
- Flown end to end in Formation's practice apps, which are built like Gmail, Linear, Notion and Slack;
  real web apps change their pages often, so app notes are hints and jumpers trust what they see. Tell us
  where it trips.
- Where Enter sends a message, a jumper can't type a line break (it can't hold Shift in the background).
- Apps with a poor accessibility tree fall back to screenshots and coordinate clicks, which borrow focus.
- Keyboard shortcuts with Ctrl or Alt borrow focus for a moment. Agents are told to prefer element
  commands.
- A normal process cannot drive windows of an app running as administrator (Windows UIPI).
- The risky-action check reads element names, so an app with misleading labels can hide a risky action.
  Use dry runs, always-ask apps or a separate machine for apps and models you don't trust.
- Muscle memory replays exact jobs. Routines with blanks ("the same, with a different name") are next.

## Roadmap

- A signed installer and a tray app
- Scheduled jumps, and routines with blanks
- A shared team logbook
- A Chrome DevTools backend for many browser tabs at once
- Realtime voice (speech in and out)
- macOS and Linux backends

## Development

```powershell
git clone https://github.com/adil0055/formation; cd formation
python -m venv .venv; .venv\Scripts\activate
pip install -e ".[dev]"
pytest
```

The suite runs the whole pipeline on a simulated desktop, with twins of the practice apps, and on Windows
it also drives real windows (only Formation's own practice windows). See [CONTRIBUTING.md](CONTRIBUTING.md).

## License

MIT. Formation is an independent open-source project, not affiliated with OpenAI, Anthropic, Google,
Microsoft or the makers of the apps named here.
