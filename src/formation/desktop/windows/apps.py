"""Opening apps and finding the window each launch produced.

Two jumpers may launch apps at the same moment, so a new window goes to the
first jumper whose app it belongs to and who claims it; nobody gets a window
that is already claimed.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Callable

from ... import webapps
from ...config import data_dir
from ...snapshot import WindowInfo
from ..base import DesktopError
from . import win32

# name -> (target, args, expected processes of the window)
APPS: dict[str, tuple[str, str | None, set[str]]] = {
    "calculator": ("calc.exe", None, {"calculatorapp.exe", "calculator.exe", "applicationframehost.exe"}),
    "notepad": ("notepad.exe", None, {"notepad.exe"}),
    "paint": ("mspaint.exe", None, {"mspaint.exe"}),
    "explorer": ("explorer.exe", None, {"explorer.exe"}),
    "settings": ("ms-settings:", None, {"systemsettings.exe", "applicationframehost.exe"}),
    "edge": ("msedge.exe", "--new-window", {"msedge.exe"}),
    "chrome": ("chrome.exe", "--new-window", {"chrome.exe"}),
    "firefox": ("firefox.exe", "-new-window", {"firefox.exe"}),
    "terminal": ("wt.exe", None, {"windowsterminal.exe"}),
    "cmd": ("cmd.exe", None, {"cmd.exe", "conhost.exe", "windowsterminal.exe", "openconsole.exe"}),
    "powershell": ("powershell.exe", None, {"powershell.exe", "conhost.exe", "windowsterminal.exe", "openconsole.exe"}),
    "word": ("winword.exe", None, {"winword.exe"}),
    "excel": ("excel.exe", None, {"excel.exe"}),
    "powerpoint": ("powerpnt.exe", None, {"powerpnt.exe"}),
    "outlook": ("outlook.exe", None, {"outlook.exe", "olk.exe"}),
    "onenote": ("onenote.exe", None, {"onenote.exe"}),
    "task manager": ("taskmgr.exe", None, {"taskmgr.exe"}),
    "control panel": ("control.exe", None, {"explorer.exe"}),
    "character map": ("charmap.exe", None, {"charmap.exe"}),
    "snipping tool": ("snippingtool.exe", None, {"snippingtool.exe"}),
    "clock": ("ms-clock:", None, {"time.exe", "applicationframehost.exe"}),
    "photos": ("ms-photos:", None, {"photos.exe", "applicationframehost.exe"}),
    "store": ("ms-windows-store:", None, {"winstore.app.exe", "applicationframehost.exe"}),
    "teams": ("ms-teams:", None, {"ms-teams.exe"}),
    "spotify": ("spotify:", None, {"spotify.exe"}),
}
ALIASES = {
    "calc": "calculator",
    "mspaint": "paint",
    "file explorer": "explorer",
    "files": "explorer",
    "windows explorer": "explorer",
    "microsoft edge": "edge",
    "msedge": "edge",
    "browser": "edge",
    "web browser": "edge",
    "google chrome": "chrome",
    "windows terminal": "terminal",
    "command prompt": "cmd",
    "windows settings": "settings",
    "ms word": "word",
    "microsoft word": "word",
    "microsoft excel": "excel",
    "taskmgr": "task manager",
    "alarms": "clock",
}
BROWSERS = {"edge", "chrome", "firefox"}
_URL = re.compile(r"^(https?://|www\.)\S+$", re.I)
_playgrounds = 0


def fixture_path() -> Path:
    return Path(__file__).resolve().parents[2] / "demo" / "playground.ps1"


def fresh_file(stem: str, ext: str, content: bytes = b"") -> Path:
    """A new file of its own for a jumper's document (in %TEMP%\\Formation), so it
    never works in one of the user's files and the app skips its start screen."""
    import tempfile

    folder = Path(tempfile.gettempdir()) / "Formation"
    folder.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    n = 1
    while (folder / f"{stem}-{stamp}-{n}{ext}").exists():
        n += 1
    path = folder / f"{stem}-{stamp}-{n}{ext}"
    path.write_bytes(content)
    return path


def fresh_note() -> Path:
    return fresh_file("formation-note", ".txt")


def blank_xlsx() -> bytes:
    """The smallest workbook Excel opens as a normal, empty sheet."""
    import io
    import zipfile

    parts = {
        "[Content_Types].xml": '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/></Types>',
        "_rels/.rels": '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>',
        "xl/workbook.xml": '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="Sheet1" sheetId="1" r:id="rId1"/></sheets></workbook>',
        "xl/_rels/workbook.xml.rels": '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/></Relationships>',
        "xl/worksheets/sheet1.xml": '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData/></worksheet>',
    }
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name, xml in parts.items():
            z.writestr(name, xml)
    return out.getvalue()


# The jumpers' browser (setting `browser`, variable FORMATION_BROWSER):
#   formation (default)  Chrome in Formation's own profile: a separate browser process, so it can run
#                        with page accessibility on and occlusion tracking off (pages read and work
#                        while covered). It starts with no accounts; `formation signin` opens it so you
#                        can sign in to the apps jumpers may use. Your own browser is never touched.
#                        Not Edge: Edge signs every new profile in to the person's Windows account
#                        (and syncs it), so an Edge profile is never really separate. Without Chrome,
#                        Formation's Edge profile opens InPrivate windows with sync off: still no
#                        account, but sign-ins last only until those windows close.
#   private              Formation's profile, Incognito or InPrivate: no accounts at all.
#   own                  your own browser profile, with everything you are signed in to.
BROWSER_MODES = ("formation", "private", "own")
BROWSER_FLAGS = (
    "--no-first-run",
    "--no-default-browser-check",
    "--force-renderer-accessibility",
    "--disable-features=CalculateNativeWinOcclusion",
    "--disable-backgrounding-occluded-windows",
    "--disable-renderer-backgrounding",
)
PRIVATE_FLAG = {"edge": "--inprivate", "chrome": "--incognito", "firefox": "-private-window"}
BROWSER_EXES = {"msedge.exe", "chrome.exe", "firefox.exe"}


def browser_mode() -> str:
    mode = os.environ.get("FORMATION_BROWSER", "").strip().lower()
    if mode in BROWSER_MODES:
        return mode
    if os.environ.get("FORMATION_PRIVATE_BROWSER", "").strip().lower() in {"0", "false", "no", "off"}:
        return "own"  # the older switch
    return "formation"


def private_browsing() -> bool:
    return browser_mode() == "private"


def browser_profile(name: str | None = None) -> Path:
    """Formation's own browser profile (cookies and sign-ins of the jumpers' browser)."""
    return data_dir() / "browser" / (name or formation_browser())


def chrome_path() -> str | None:
    """Where Google Chrome is installed, if it is."""
    try:
        import winreg

        for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            try:
                with winreg.OpenKey(hive, r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\chrome.exe") as key:
                    path = winreg.QueryValue(key, None)
                    if path and Path(path.strip('"')).exists():
                        return path.strip('"')
            except OSError:
                continue
    except ImportError:
        pass
    for base in (os.environ.get("PROGRAMFILES"), os.environ.get("PROGRAMFILES(X86)"), os.environ.get("LOCALAPPDATA")):
        if base and (Path(base) / "Google" / "Chrome" / "Application" / "chrome.exe").exists():
            return str(Path(base) / "Google" / "Chrome" / "Application" / "chrome.exe")
    return None


def formation_browser() -> str:
    """The browser jumpers use: Chrome when it is installed (see the note above), else Edge."""
    return "chrome" if chrome_path() else "edge"


def keeps_signins() -> bool:
    """Do sign-ins in Formation's browser last between runs? Not in the Edge fallback."""
    return browser_mode() == "formation" and formation_browser() == "chrome"


def _browser(name: str, url: str | None = None, app_window: bool = False) -> tuple[str, str | None, set[str], str]:
    target, args, expect = APPS[name]
    flags = [args or ""]
    mode = browser_mode()
    if mode in {"formation", "private"} and name in {"edge", "chrome"}:
        profile = browser_profile(name)
        profile.mkdir(parents=True, exist_ok=True)
        flags += [f'--user-data-dir="{profile}"', *BROWSER_FLAGS]
        if mode == "private" or name == "edge":
            # Edge would sign this profile in to the Windows account: its windows stay InPrivate
            flags += [PRIVATE_FLAG[name], "--disable-sync"]
    elif mode == "private":
        flags.append(PRIVATE_FLAG[name])
    if url:
        # practice apps open as app windows: no address bar, just the app
        flags.append(f'--app="{_url(url)}"' if app_window and name != "firefox" else _url(url))
    return target, " ".join(f for f in flags if f), expect, name


def _jumper_browser() -> str:
    """Where a web app or an address opens: Formation's browser, or Edge with your own profile."""
    return "edge" if browser_mode() == "own" else formation_browser()


def open_signin(start: str | None = None) -> None:
    """Open Formation's browser (unclaimed) so the person can sign in to the apps jumpers may use."""
    page = start or (Path(__file__).resolve().parents[2] / "pages" / "signin.html").as_uri()
    target, args, _expect, _name = _browser(formation_browser(), page)
    if not win32.shell_open(target, args):
        raise DesktopError("could not open Formation's browser")


def resolve(app: str) -> tuple[str, str | None, set[str], str]:
    """(target, args, expected processes, canonical name) for an app request."""
    raw = app.strip().strip('"').strip()
    key = raw.lower().removesuffix(".exe") if raw.lower().endswith(".exe") and raw.lower().removesuffix(".exe") in APPS else raw.lower()
    key = ALIASES.get(key, key)
    if key in {"playground", "formation playground"}:
        return "playground", None, {"powershell.exe"}, "playground"
    if key == "notepad":
        # Windows 11 Notepad restores the user's previous tabs: open a brand-new empty
        # file instead, so the jumper's document is its own and never one of the user's notes.
        return "notepad.exe", f'"{fresh_note()}"', {"notepad.exe"}, "notepad"
    if key == "excel":
        return "excel.exe", f'"{fresh_file("formation-sheet", ".xlsx", blank_xlsx())}"', {"excel.exe"}, "excel"
    if key == "word":
        # An empty .docx opens as a new blank document (the same trick as Explorer's New menu).
        return "winword.exe", f'"{fresh_file("formation-doc", ".docx")}"', {"winword.exe"}, "word"
    practice = webapps.practice_app(raw)
    if practice:
        target, args, expect, _ = _browser(_jumper_browser(), webapps.practice_url(practice), app_window=True)
        return target, args, expect, f"practice {practice}"
    if _URL.match(raw) or raw.lower().startswith("file:") or re.search(r"\.html?$", raw, re.I):
        # an address keeps its path; a known web app keeps its name (for the plan and app notes)
        target, args, expect, _ = _browser(_jumper_browser(), raw)
        return target, args, expect, webapps.canonical(raw) or "edge"
    web = webapps.canonical(key) if key not in APPS and key not in BROWSERS else None
    if web:
        target, args, expect, _ = _browser(_jumper_browser(), webapps.url_for(web))
        return target, args, expect, web
    if key in BROWSERS:
        return _browser(key)
    if key in APPS:
        target, args, expect = APPS[key]
        return target, args, expect, key
    m = re.match(r"^(edge|chrome|firefox|browser)\s+(\S+)$", raw, re.I)
    if m:
        return _browser(ALIASES.get(m.group(1).lower(), m.group(1).lower()), m.group(2))
    if _URL.match(raw) or raw.lower().startswith("file:"):
        return _browser(_jumper_browser(), raw)
    if raw.lower().endswith(":") or re.match(r"^[a-z][a-z0-9+.-]*:", raw, re.I) and not re.match(r"^[a-z]:\\", raw, re.I):
        return raw, None, set(), raw.lower()
    exe = raw if raw.lower().endswith(".exe") or os.path.sep in raw else raw + ".exe"
    return exe, None, {os.path.basename(exe).lower()}, raw.lower()


def _url(text: str) -> str:
    low = text.lower()
    if low.startswith(("http://", "https://", "file:")):
        return text
    if re.match(r"^[a-z]:[\\/]", text, re.I) or text.startswith("\\\\"):
        return Path(text).resolve().as_uri()  # a local page
    return "https://" + text


def _info(hwnd: int) -> WindowInfo:
    pid, exe = win32.app_process(hwnd)
    return WindowInfo(
        id=hwnd,
        title=win32.title(hwnd),
        process=exe,
        pid=pid,
        rect=win32.frame_rect(hwnd),
        minimized=win32.is_minimized(hwnd),
        foreground=hwnd == win32.foreground(),
        class_name=win32.class_name(hwnd),
    )


def _matches(info: WindowInfo, expect: set[str], canonical: str) -> bool:
    if not expect:
        return True
    host = win32.process_name(win32.pid_of(info.id)).lower()
    if info.process.lower() in expect or host in expect:
        if host == "applicationframehost.exe" and info.process.lower() == "applicationframehost.exe":
            # A UWP frame whose app has not attached yet: accept when the title fits.
            return canonical.split()[0] in info.title.lower()
        return True
    return False


# Formation opens several browser windows at once (Gmail, Notion, the practice apps ...), all in one
# browser process. A known app's window is told apart by its title; launches of other addresses,
# whose titles nobody can predict, take turns, so two of them can never swap windows.
_BROWSER_TURN = threading.Lock()


class _Turn:
    """One launch's turn at opening an address in the browser: taken at once, given back once."""

    def __init__(self) -> None:
        _BROWSER_TURN.acquire()
        self.held = True

    def release(self) -> None:
        if self.held:
            self.held = False
            _BROWSER_TURN.release()


def _browser_window_fits(title: str, mine: tuple[str, ...], waited: float) -> bool:
    low = title.lower()
    if mine and any(w in low for w in mine):
        return True
    if webapps.known_app_in_title(low) and waited < 4.0:
        return False  # another launch's app: it claims its window as soon as the title shows
    page = low.split(" - ")[0].strip()
    if not page or page in _BLANK_TITLES or page.startswith(_BLANK_TITLES[:5]):
        return waited > 8.0  # still loading: its title will say whose it is
    return not mine or waited > 5.0  # a sign-in page, say: ours once nobody else wants it


def launch(app: str, try_claim: Callable[[int], bool], timeout: float = 25.0, give_back: int = 0) -> WindowInfo:
    target, args, expect, canonical = resolve(app)
    browser = target.lower() in BROWSER_EXES
    mine = webapps.title_words(canonical) if browser else ()
    turn = _Turn() if browser and not mine else None
    try:
        return _launch(app, try_claim, timeout, give_back, target, args, expect, canonical, browser, mine, turn)
    finally:
        if turn is not None:
            turn.release()


def _launch(app, try_claim, timeout, give_back, target, args, expect, canonical, browser, mine, turn) -> WindowInfo:  # noqa: ANN001, PLR0913
    before = {h for h in win32.enum_windows() if win32.is_app_window(h)}
    started = time.time()
    if canonical == "playground":
        global _playgrounds
        _playgrounds += 1
        n = _playgrounds
        x, y = 30 + 480 * ((n - 1) % 3), 40 + 36 * ((n - 1) // 3)
        cmd = [
            "powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(fixture_path()),
            "-Title", f"Formation Playground {n}", "-X", str(x), "-Y", str(y),
        ]  # fmt: skip
        subprocess.Popen(cmd, creationflags=0x08000000 if sys.platform == "win32" else 0)  # no console window
    elif not win32.shell_open(target, args):
        raise DesktopError(f"could not open {app!r}")
    # A file opened in Notepad may land as a new tab of a window already open:
    # only the window whose title shows that file is ours.
    hint = Path((args or "").strip('"')).stem.lower() if canonical in {"notepad", "excel", "word"} else ""
    reuse_after = 2.5 if canonical in {"settings", "clock", "photos", "store", "teams", "spotify", "notepad"} else 12.0
    if browser:
        reuse_after = timeout + 1  # never hand a jumper one of the person's own browser windows
    while time.time() - started < timeout:
        time.sleep(0.2)
        for hwnd in win32.enum_windows():
            if hwnd in before or not win32.is_app_window(hwnd):
                continue
            info = _info(hwnd)
            if hint and hint not in info.title.lower():
                continue
            if browser and not _browser_window_fits(info.title, mine, time.time() - started):
                continue
            if _matches(info, expect, canonical) and try_claim(hwnd):
                if turn is not None:
                    turn.release()  # the next address may open now: this window is claimed
                _settle(hwnd, info)
                if browser and _URL_IN.search(args or ""):
                    _wait_for_page(hwnd)
                _give_back(give_back, hwnd)
                return _info(hwnd)
        if time.time() - started > reuse_after and expect:
            # Single-window apps (Settings, Clock ...) reuse their window instead of opening one.
            for hwnd in before:
                if not win32.is_window(hwnd) or not win32.is_app_window(hwnd):
                    continue
                info = _info(hwnd)
                if hint and hint not in info.title.lower():
                    continue
                if not _matches(info, expect, canonical) or not try_claim(hwnd):
                    continue
                if info.minimized:
                    win32.show_no_activate(hwnd)
                _settle(hwnd, info)
                return _info(hwnd)
    raise DesktopError(f"{app!r} did not open a window within {int(timeout)} s")


_URL_IN = re.compile(r"https?://|file:", re.I)
_BLANK_TITLES = ("untitled", "new tab", "new inprivate tab", "inprivate", "about:blank", "")


def _wait_for_page(hwnd: int, timeout: float = 8.0) -> None:
    """A browser opened on a URL shows "Untitled" until the page arrives: wait for it,
    so the agent's first view is the page and not an empty tab."""
    deadline = time.time() + timeout
    while time.time() < deadline and win32.is_window(hwnd):
        title = win32.title(hwnd).lower()
        page = title.split(" - ")[0].strip()
        if page and not page.startswith(_BLANK_TITLES[:5]) and page not in _BLANK_TITLES:
            time.sleep(0.3)  # the accessibility tree follows the title closely
            return
        time.sleep(0.1)


def _settle(hwnd: int, info: WindowInfo) -> None:
    from .uia import UIA

    try:
        UIA.get().wait_ready(hwnd, info.title, timeout=6.0)
    except Exception:  # noqa: BLE001
        time.sleep(0.5)


def _give_back(user_window: int, new_window: int) -> None:
    """Return focus to the window the user was in: agents work in the background."""
    if user_window and user_window != new_window and win32.is_window(user_window) and win32.foreground() == new_window:
        win32.force_foreground(user_window)
