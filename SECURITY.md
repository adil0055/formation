# Security

Formation lets AI models operate apps on your computer. These are the guarantees it tries to keep, and
how to report a way around them.

## What Formation enforces

- **Ownership.** A jumper can only act on windows it opened or was given, and their dialogs. Every
  action is checked against that list before it runs.
- **Passwords.** Typing into a field the app marks as a password is refused, always, whatever the
  model or the caller asks.
- **Approvals (gear checks).** Actions that look like sending, deleting, paying, buying, posting,
  submitting, signing out, uninstalling and the like wait for a human yes (a terminal prompt, a gear check
  in the app, or an MCP caller passing `confirm: true` after asking its user). The app's gear check shows
  which jumper asks, in which window, why, and the last three things it did. With nobody to ask, they are
  refused.
- **The plan is a boundary.** Each jumper may use the app its plan gives it. Launching any other app
  waits for a yes.
- **Off-limits and always-ask apps.** `off_limits` names apps agents may never launch or act in;
  `always_ask` names apps where every click and keystroke waits for a yes. Both live in
  `~/.formation/config.json` (or the app's Gear tab) and are read live by the safety gate.
- **Steering.** Any jumper can be held, taken over or stopped on its own. A held jumper drops the commands
  it had not run, and reads its window again before it continues.
- **Kill switch.** Esc pressed twice on a physical keyboard stops every jumper. Agents' own key presses
  are ignored by the kill switch, so a model cannot block it.
- **Prompt injection.** Window text is given to models as untrusted data, with instructions to ignore
  commands found in it. The approval gate is the backstop: on-screen text cannot approve anything.
- **The app (`formation ui`).** Binds 127.0.0.1, rejects foreign Host headers (DNS rebinding), requires a per-session
  token on every request and a custom header on every POST (so web pages cannot drive it), and sends
  `X-Frame-Options: DENY`.
- **No telemetry.** Formation sends nothing anywhere except requests to the model provider you chose.

## What leaves your computer

The accessibility text of the windows the jumpers work in goes to your model provider, and a screenshot
of such a window only when an agent asks for one. With a local model (Ollama, LM Studio, vLLM) nothing
leaves the machine. Run logs stay in `~/.formation/runs/`.

## Known limits

- The risky-action detector reads element names; an app with misleading labels can hide a risky action.
  Use `--dry-run`, always-ask apps or a separate machine with untrusted apps or models.
- Agents can read anything visible in the windows they own. Do not give a jumper a window with secrets
  you would not show the model provider.

## Reporting

Please report vulnerabilities privately through GitHub's "Report a vulnerability" (Security tab) rather
than a public issue. Include steps to reproduce, the model you used, and the Formation version.

## Agents' own browser and files

- **Formation's browser.** Web apps open in a Chrome profile of Formation's own
  (`~/.formation/browser/chrome`), a separate browser process from yours. It starts with no accounts;
  you sign in there to the apps agents may use (`formation signin`). Your own browser profile, its
  cookies and its accounts are never touched. Delete that folder to make it forget everything.
- **Not an Edge profile.** Where Windows is signed in with a Microsoft account, Edge signs every new
  profile in to that account and starts syncing it, so a separate Edge profile is not separate. On a PC without Chrome,
  Formation's Edge windows are InPrivate with `--disable-sync`: none of your accounts, but sign-ins last
  only until those windows close. `FORMATION_BROWSER=private` gives Incognito windows with no accounts at
  all; `FORMATION_BROWSER=own` uses your own profile, at your choice.
- **Keys go to the page.** In a web page, an agent focuses the field through UI Automation, checks that
  it really has the keyboard focus (a stray key in a web app can be a shortcut: in Gmail with keyboard shortcuts on, `#` deletes), then
  posts the keys to the page's own window. A Chromium browser takes keys in one window at a time and
  drops the rest, so agents in one browser take turns, and each checks that the start and the end of
  what it typed arrived.
- **Sending in chat.** Enter in a chat or AI app (Slack, Teams, Discord, WhatsApp, ChatGPT, Claude) or in
  a message box counts as sending and waits for a yes. Where Enter sends, an agent cannot type a line
  break, so a new line can never post a message without the gear check.
- **Agents never sign in.** A jumper that finds a sign-in page stops and says so. Password fields are
  refused whatever the caller asks.
- Notepad, Excel and Word open a brand-new file in `%TEMP%\Formation` for each agent, so an agent never
  edits one of your documents. Windows 11 Notepad still restores your other open tabs into the same
  window: the agent never switches to them, but their tab names are part of what it reads.
- The app's live views (`/api/frame`, `/api/view`) serve only windows that agents are working in,
  and only to the holder of the session token.

