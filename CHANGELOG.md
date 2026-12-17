# Changelog

## 0.2.0 (not released yet)

### The apps people use now

- **Formation's browser.** Web apps open in a Chrome profile of Formation's own, where you sign in once:
  `formation signin`, or Gear > Browser. Gmail, Google Calendar, Docs and Sheets, Notion, Slack, Linear,
  GitHub, Figma, HubSpot, ChatGPT and Claude are known by name and by address; any URL works, and deep
  links keep their path. Not Edge: Edge signs every new profile in to the Windows Microsoft account and syncs it,
  so without Chrome, Formation's Edge windows are InPrivate with sync off. Setting `browser`
  (`formation`, `private`, `own`), `--browser`, `FORMATION_BROWSER`.
- **Typing that rich editors feel.** In web pages, keys are posted to the page's own window after UI
  Automation puts the focus on the field and confirms it, so contenteditable editors (the kind Gmail,
  Notion and Slack use) get real input events, in the background. A new line is a real Enter. UI
  Automation's SetValue reported success on contenteditable editors while the page saw nothing.
- **One keyboard per browser.** A Chromium browser takes keys in the window that got the focus last and
  drops the rest, so jumpers take turns of a few milliseconds and check that the text arrived (its first
  and last 40 letters).
- **Windows told apart by title.** Apps opening at once in one browser no longer swap windows: a launch
  claims the window whose title shows its app; launches of other addresses take turns.
- **Keys on an element**: `key 14 enter` presses Enter on that field, in the background in a web page.
- **Sending in chat is a gear check.** Enter in a chat or AI app, or in a message box, waits for a yes;
  in mail, Ctrl+Enter does. Where Enter sends, a jumper can't type a line break.
- **The practice apps.** An inbox, an issue tracker, docs and team chat with made-up data
  (`src/formation/practice/`), built like Gmail, Linear, Notion and Slack. The practice jump now handles
  a customer's bug in all four at once; `formation demo` too. The simulated desktop has twins of them.
- **App notes** for Gmail, Google Calendar, Notion, Slack, Linear, GitHub and the practice apps.
- **Muscle memory waits for web apps** to finish drawing before it compares the final view.
- **A press that removes its own element counts**: clicking a list row that opens a view no longer
  reports a failure.
- The app names web apps in lanes and gear checks by their window title ("Gmail", not "Edge"), and its
  sample requests and first look speak Gmail, Linear, Notion and Slack.

### The Formation app (`formation ui`)

A new app, rebuilt around how people supervise a team of agents.

- **Dive bar.** One box to ask in, by typing or by holding Space to talk. A *first look* shows the
  jumpers your words point to before any model is asked. Enter jumps; Ctrl+Enter shows the plan first.
- **Plan first.** The dive plan lists every jumper with its job and the app it may use. Rewrite a job,
  remove a jumper, then jump with exactly that plan (`POST /api/plan`, then `/api/run` with `plan`).
- **Steer any jumper.** Hold one (it finishes the step in hand, drops the commands it had not run, and
  looks again when it resumes), take the controls (its window comes to you; give it back when you're
  done), or stop just that one while the rest keep flying. Hold all and Esc Esc still work.
- **Gear checks with evidence.** An approval says who wants to do what, in which window, why it is
  asking, and the last three things the jumper did, so you can see the content that is about to go.
  Allow once, don't allow, or take the controls to fix it first.
- **The dive plan is a boundary.** A jumper that wants to open an app its plan did not give it waits for
  your yes ("not in the dive plan").
- **Off-limits and always-ask apps** (Gear > Safety, or `off_limits` / `always_ask` in config.json).
- **Landing report.** Time, speed-up, tokens, jobs from muscle memory, what could not be done and why,
  copy answers, show any jumper's window, jump again.
- **Logbook.** Every jump from the run logs, and every routine in muscle memory with what it saved.
- **Gear.** Model and planner model (with what was found on this PC), most jumpers at once, tiling,
  safety, memory, sounds and Windows notifications; saved to `~/.formation/config.json`.
- **First jump.** A welcome on first open and a practice jump in the practice apps, with a scripted
  brain, no model needed.
- **Summon.** Ctrl+Alt+Space brings Formation forward from any app (registered with Windows, so it never
  swallows keys elsewhere).
- Four short synthesized sounds (jump, gear check, landing, stop) and Windows notifications when the app
  is behind other windows. Works offline: no fonts or scripts from the internet.

### Also

- New look on the desktop: jumpers A to H in the brand's colors (vermilion, sun, pink, white, sky, mint,
  lilac, orange); light cursors and frames get a dark outline so they show on white apps; cursors carry
  the same letter as the app; the island shows the four-dot mark.
- The practice brain understands numbered requests ("1) ... 2) ...").
- On wide screens, lanes follow the size of the formation: three, five or six jumpers sit three to a row,
  seven or eight four to a row, instead of leaving one lane alone on a row.
- With the practice brain, the landing shows its token count as an estimate ("~2,651 tokens a real
  model would read"): the practice brain sends nothing anywhere.
- The first look recognizes practice forms.
- `load_settings(home=...)` reads the config file of that folder.

### Earlier in this cycle: speed, Office and the first dashboard

- Speed: the same four jobs went from 36.2 s and 659,179 tokens to 16.8 s and 61,470 tokens.
  - Claude Code CLI turns run on processes started ahead of time (while the planner thinks), each with a
    short history instead of every view so far; a turn slower than 9 s is asked again on a second
    process and the first answer wins.
  - Apps a request names (Calculator, Excel, Word, Notepad, Paint, PowerPoint) open while the planner
    thinks; jumpers take them over and unused ones close (`prelaunch`). One-app requests skip the
    planner (`fast_path`).
  - One static system prompt for every agent (job, name and app notes come with each view), so model
    sessions can start before the plan exists.
  - Agents do exactly their job: no saving, closing or tidying up unless asked, and done in the first
    turn that shows it. A Word agent no longer saves on its own and fights the Save dialog.
  - A web page's text comes with the view when it opens, and a Word document's text when it changes, so
    agents answer without scrolling. Browsers opened on a URL wait for the page before the first view.
  - Office calls retry briefly while Office is busy; Word no longer falls back to keystrokes that miss.
  - Cursor flights take 0.12 to 0.36 s instead of up to 0.62 s.
- New overlay: anti-aliased multiplayer cursors with curved flights, dotted trails and ripples; glowing
  frames and name tags on each agent's windows; a status island with the request, every agent and the clock.
  Frames and cursors sit right above their own window, so your windows cover them.
- New dashboard ("mission control"): opens as its own window docked on the left, agents tile beside it;
  live views of every agent's window, the agent's text view, a timeline and an outcome summary.
- Excel and Word through Office's object model: cells (with formulas) and documents are written in the
  background. UI Automation's ValuePattern reported success on Excel cells without changing the workbook.
- Elements can be named instead of numbered: `type "B2" "120"`, `click "Equals"`; any Excel cell by address.
- Office views fold the ribbon and hide empty cells (an Excel window reads as ~500 tokens instead of ~1,600).
- Agents get files of their own in Excel and Word, and private browser windows by default.
- Tiling picks a grid that keeps windows wide, moves apps that cannot shrink to the bottom row, and leaves
  room for the dashboard.

## 0.1.0 (2026-12-17)

First release.

- Parallel computer use on Windows: a planner splits a request into jobs; jumpers fly them at the same
  time, each in its own windows.
- Background actions through UI Automation patterns and window messages; polite focus borrowing as a
  last resort (`--focus never` turns it off).
- Accessibility view rendered for models (`[12] button "Save"`), one cached UI Automation call per window.
- Screenshots of a single window, even behind others, for apps without an accessibility tree.
- Ghost-cursor overlay, colored window frames, tiling (`--tile`).
- Muscle memory: routines and plans replay without the model; zero tokens when the screen matches.
- Providers: Anthropic, OpenAI, Gemini, OpenRouter, Groq, DeepSeek, xAI, Mistral, Together, Fireworks,
  Ollama, LM Studio, vLLM, any OpenAI-compatible endpoint, and the Claude Code CLI (no API key).
- Safety: window ownership, password refusal, approvals for risky actions, Esc-Esc kill switch, dry run.
- Dashboard with push-to-talk voice (`formation ui`), MCP server (`formation mcp`), Agent Skill,
  `demo`, `bench`, `doctor`, `look`, `act`, `memory`.
