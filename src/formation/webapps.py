"""The web apps people work in, by name: where each one lives, and how to spot its windows.

Jumpers open these in Formation's own browser (see desktop/windows/apps.py), where the person signed in
once with `formation signin`. Formation's practice apps live here too: small web apps in practice/,
opened as app windows, so a first jump touches nothing of the person's.
"""

from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import urlparse

# name: (address, words that appear in its window titles)
WEB_APPS: dict[str, tuple[str, tuple[str, ...]]] = {
    "gmail": ("https://mail.google.com", ("gmail",)),
    "google calendar": ("https://calendar.google.com", ("google calendar",)),
    "google docs": ("https://docs.google.com", ("google docs",)),
    "google sheets": ("https://sheets.google.com", ("google sheets",)),
    "google drive": ("https://drive.google.com", ("google drive",)),
    "notion": ("https://www.notion.so", ("notion",)),
    "slack": ("https://app.slack.com/client", ("slack",)),
    "linear": ("https://linear.app", ("linear",)),
    "github": ("https://github.com", ("github",)),
    "figma": ("https://www.figma.com", ("figma",)),
    "trello": ("https://trello.com", ("trello",)),
    "asana": ("https://app.asana.com", ("asana",)),
    "airtable": ("https://airtable.com", ("airtable",)),
    "hubspot": ("https://app.hubspot.com", ("hubspot",)),
    "chatgpt": ("https://chatgpt.com", ("chatgpt",)),
    "claude": ("https://claude.ai", ("claude",)),
    "perplexity": ("https://www.perplexity.ai", ("perplexity",)),
    "whatsapp": ("https://web.whatsapp.com", ("whatsapp",)),
    "linkedin": ("https://www.linkedin.com", ("linkedin",)),
    "youtube": ("https://www.youtube.com", ("youtube",)),
}
ALIASES = {
    "google mail": "gmail",
    "mail.google.com": "gmail",
    "gcal": "google calendar",
    "calendar": "google calendar",
    "google doc": "google docs",
    "gdocs": "google docs",
    "sheets": "google sheets",
    "google sheet": "google sheets",
    "drive": "google drive",
    "notion.so": "notion",
    "github.com": "github",
    "chat gpt": "chatgpt",
    "chatgpt.com": "chatgpt",
    "claude.ai": "claude",
    "linear.app": "linear",
}

# Formation's practice apps: an inbox, an issue tracker, docs and team chat, built like the web apps
# above (same accessibility tree, same events) but with made-up data, in windows Formation opens.
PRACTICE_DIR = Path(__file__).with_name("practice")
PRACTICE = {
    "inbox": "inbox.html",
    "issues": "issues.html",
    "docs": "docs.html",
    "chat": "chat.html",
}
PRACTICE_TITLE = "Formation practice"


def canonical(name: str | None) -> str | None:
    """'Gmail', 'gmail.com', 'https://mail.google.com/...' -> 'gmail'; None when it is not a known web app."""
    if not name:
        return None
    key = name.strip().strip('"').lower()
    key = ALIASES.get(key, key)
    if key in WEB_APPS:
        return key
    host = _host(key)
    if host:
        for app, (url, _words) in WEB_APPS.items():
            if host == _host(url) or host.endswith("." + (_host(url) or "").removeprefix("www.")):
                return app
    return None


def url_for(name: str | None) -> str | None:
    key = canonical(name)
    return WEB_APPS[key][0] if key else None


def practice_app(name: str | None) -> str | None:
    """'practice inbox' / 'inbox (practice)' -> 'inbox'."""
    if not name:
        return None
    key = name.strip().strip('"').lower()
    m = re.match(r"^(?:formation\s+)?practice[\s:-]+(\w+)$|^(\w+)\s+\(practice\)$", key)
    app = (m.group(1) or m.group(2)) if m else None
    return app if app in PRACTICE else None


def practice_url(app: str) -> str:
    return (PRACTICE_DIR / PRACTICE[app]).resolve().as_uri()


def title_words(app: str | None) -> tuple[str, ...]:
    """Words this app's windows show in their titles ('inbox · formation practice', 'gmail'),
    to tell its window from others the same browser opens at the same moment. Empty if unknown."""
    key = (app or "").strip().lower()
    practice = practice_app(key)
    if practice:
        return (f"{practice} · {PRACTICE_TITLE.lower()}",)
    return WEB_APPS[key][1] if key in WEB_APPS else ()


def known_app_in_title(title: str) -> bool:
    """Does this title show one of the web apps or practice apps above?"""
    low = (title or "").lower()
    return PRACTICE_TITLE.lower() in low or any(w in low for _url, words in WEB_APPS.values() for w in words)


def names_in_title(title: str) -> list[str]:
    """Web apps (and practice apps) a window title points to, for app notes."""
    low = (title or "").lower()
    found = [app for app, (_url, words) in WEB_APPS.items() if any(w in low for w in words)]
    if PRACTICE_TITLE.lower() in low:
        found.append("practice")
    return found


def _host(text: str) -> str | None:
    if "://" not in text and "." in text and " " not in text:
        text = "https://" + text
    try:
        host = urlparse(text).hostname
    except ValueError:
        return None
    return host.lower() if host else None
