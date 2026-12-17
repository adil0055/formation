"""The practice jump (inbox, issues, docs, chat), the rules for sending in web apps, and the 2027 app names."""

import pytest

from formation.actions import parse_line
from formation.demo import DEMO_REQUEST
from formation.desktop.fake import FakeChat, FakeDesktop, FakeDocs, FakeInbox, FakeIssues
from formation.events import EventBus
from formation.formation import Formation, mentioned_apps
from formation.llm.scripted import DemoBrain
from formation.safety import RiskGate, app_family, enter_sends
from formation.snapshot import Node, WindowInfo
from formation.webapps import canonical, names_in_title, practice_app

gate = RiskGate()


def fly(settings, mode="yes"):
    desktop = FakeDesktop()
    bus = EventBus()
    events = []
    bus.subscribe(events.append)
    formation = Formation(desktop, settings, bus, provider_factory=lambda spec: DemoBrain(delay=0.05))
    formation.broker.mode = mode
    return formation.run(DEMO_REQUEST), desktop, events


def apps_of(desktop, kind):
    return [app for app in desktop.apps.values() if isinstance(app, kind)]


def test_the_practice_jump_works_four_apps_at_once(settings):
    result, desktop, events = fly(settings)
    assert result.ok, result.summary()
    answers = {r.id: r.answer for r in result.results}
    assert answers["j1"].startswith("Replied to Sam Okafor")
    assert answers["j2"] == "Created ORB-143: Login fails on Safari (High)"
    assert 'Page "Acme renewal call" · 3 lines' in answers["j3"]
    assert answers["j4"].startswith("Posted in #support: Acme's Safari sign-in bug is filed")
    assert len({w for r in result.results for w in r.windows}) == 4  # one app window each
    assert result.speedup > 1.5  # they really overlapped
    docs = apps_of(desktop, FakeDocs)[0]
    assert docs.pages[-1]["body"].split("\n") == ["Safari bug: fix ships Friday", "Renewal quote due Monday", "Next call 8 January"]
    issue = apps_of(desktop, FakeIssues)[0].issues[0]
    assert issue == ("ORB-143", "Login fails on Safari", "Todo", "High")
    # the reply and the chat post are sends: each one waited at a gear check
    asked = [e for e in events if e.kind == "confirm.request"]
    assert len(asked) == 2, [e.data for e in asked]


def test_without_a_yes_nothing_is_sent(settings):
    result, desktop, _ = fly(settings, mode="no")
    inbox, chat = apps_of(desktop, FakeInbox)[0], apps_of(desktop, FakeChat)[0]
    assert inbox.sent == [] and all(who != "You" for who, _ in chat.channels["support"])
    # the issue and the notes need no yes
    assert apps_of(desktop, FakeIssues)[0].issues[0][0] == "ORB-143"
    assert apps_of(desktop, FakeDocs)[0].pages[-1]["title"] == "Acme renewal call"


def test_keys_can_be_pressed_on_an_element():
    action = parse_line("key 12 enter")
    assert (action.verb, action.ref, action.word) == ("key", 12, "enter")
    named = parse_line('key "Message #general" enter')
    assert (named.target, named.word) == ("Message #general", "enter")
    assert parse_line("key ctrl+s").ref is None


def test_enter_sends_in_chat_apps_but_not_in_mail_or_search():
    chat = WindowInfo(id=1, title="Chat · Formation practice", process="msedge.exe")
    slack_web = WindowInfo(id=2, title="general (Channel) - Acme - Slack - Microsoft Edge", process="msedge.exe")
    gmail = WindowInfo(id=3, title="Inbox (3) - Gmail - Microsoft Edge", process="msedge.exe")
    box = Node(role="edit", name="Message #support")
    search = Node(role="edit", name="Search mail")
    body = Node(role="edit", name="Message Body")
    assert gate.assess(parse_line("key 1 enter"), box, chat).needs_confirmation
    assert gate.assess(parse_line("key 1 enter"), Node(role="edit", name="Message Leo Park"), slack_web).needs_confirmation
    assert not gate.assess(parse_line("key 1 enter"), search, gmail).needs_confirmation
    assert not gate.assess(parse_line("key 1 enter"), Node(role="edit", name="Search Acme"), slack_web).needs_confirmation
    assert gate.assess(parse_line("key 1 ctrl+enter"), body, gmail).needs_confirmation  # Ctrl+Enter sends mail
    assert enter_sends("msedge.exe", chat.title, "Message #support")
    assert enter_sends("msedge.exe", "ChatGPT - Microsoft Edge", "Ask anything")
    assert not enter_sends("msedge.exe", gmail.title, "Message Body")
    assert not enter_sends("msedge.exe", "Acme renewal call - Notion", "Page content")


def test_a_new_line_never_sends_a_chat_message():
    chat = FakeChat()
    box = next(n for n in chat.tree() if n.name == "Message #general")
    result = chat.act(parse_line('type 1 "line one\\nline two"'), box)
    assert not result.ok and "one line" in result.detail
    assert all(who != "You" for who, _ in chat.channels["general"])


def test_modern_apps_are_known_by_name_and_address():
    request = "Summarize my unread Gmail, file the bugs in Linear and post a recap in the Slack channel #eng; update the Notion page"
    assert mentioned_apps(request) == ["gmail", "notion", "slack", "linear"]
    assert mentioned_apps("a linear regression, with the notion of slack in it") == []
    assert app_family("https://mail.google.com/mail/u/0/#inbox") == "gmail"
    assert app_family("notion") == app_family("https://www.notion.so/acme/Notes") == "notion"
    assert app_family("https://example.com") == app_family("edge") == "browser"
    assert app_family("practice inbox") == "practice inbox"
    assert canonical("https://linear.app/acme/issue/ACME-12") == "linear"
    assert practice_app("inbox (practice)") == practice_app("practice inbox") == "inbox"
    assert "practice" in names_in_title("Docs · Formation practice")
    assert "gmail" in names_in_title("Inbox (3) - adil@example.com - Gmail")


@pytest.mark.windows
def test_browser_windows_are_told_apart_by_title():
    from formation.desktop.windows.apps import _browser_window_fits as fits
    from formation.webapps import title_words

    inbox = title_words("practice inbox")
    assert fits("Inbox · Formation practice", inbox, 0.5)
    assert not fits("Docs · Formation practice", inbox, 0.5)  # another launch's window
    gmail = title_words("gmail")
    assert fits("Inbox (3) - someone@example.com - Gmail", gmail, 0.5)
    assert not fits("Untitled", gmail, 2.0)  # still loading: wait for its title
    assert not fits("Sign in - Google Accounts", gmail, 1.0) and fits("Sign in - Google Accounts", gmail, 6.0)
    assert fits("Hacker News", (), 0.5)  # an address with no known app: its own turn makes it ours


@pytest.mark.windows
def test_formation_browser_is_never_a_signed_in_edge_profile(monkeypatch):
    from formation.desktop.windows import apps

    monkeypatch.setenv("FORMATION_BROWSER", "formation")
    monkeypatch.setattr(apps, "chrome_path", lambda: None)  # a PC without Chrome
    target, args, _expect, _canonical = apps.resolve("practice chat")
    assert target == "msedge.exe" and "--inprivate" in args and "--disable-sync" in args
    assert not apps.keeps_signins()
    monkeypatch.setattr(apps, "chrome_path", lambda: r"C:\chrome.exe")
    target, args, _expect, _canonical = apps.resolve("gmail")
    assert target == "chrome.exe" and "--incognito" not in args and "--user-data-dir" in args
