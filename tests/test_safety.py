import threading

from formation.actions import parse_line
from formation.events import EventBus
from formation.safety import ConfirmBroker, RiskGate
from formation.snapshot import Node, WindowInfo

gate = RiskGate()
APP = WindowInfo(id=1, title="App", process="app.exe")


def button(name):
    return Node(role="button", name=name, patterns=frozenset({"invoke"}))


def test_passwords_are_never_typed():
    field = Node(role="edit", name="Password", password=True)
    verdict = gate.assess(parse_line('type 1 "hunter2"'), field, APP)
    assert not verdict.allowed


def test_risky_buttons_need_a_yes():
    for name in ("Send", "Delete everything", "Pay now", "Place order", "Submit", "Post", "Empty Recycle Bin"):
        verdict = gate.assess(parse_line("click 1"), button(name), APP)
        assert verdict.allowed and verdict.needs_confirmation, name


def test_ordinary_buttons_just_run():
    for name in ("Save", "Equals", "Open", "Next", "Bold"):
        verdict = gate.assess(parse_line("click 1"), button(name), APP)
        assert verdict.allowed and not verdict.needs_confirmation, name


def test_ok_in_a_delete_dialog_needs_a_yes():
    dialog = WindowInfo(id=2, title="Delete file?", process="explorer.exe")
    assert gate.assess(parse_line("click 1"), button("Yes"), dialog).needs_confirmation


def test_enter_in_a_chat_app_needs_a_yes():
    slack = WindowInfo(id=3, title="general", process="slack.exe")
    assert gate.assess(parse_line("key enter"), None, slack).needs_confirmation
    assert not gate.assess(parse_line("key enter"), None, APP).needs_confirmation


def test_broker_modes():
    bus = EventBus()
    assert ConfirmBroker(bus, "yes").request("j1", "click 1", "Send", "send") is True
    assert ConfirmBroker(bus, "no").request("j1", "click 1", "Send", "send") is False
    asked = []
    broker = ConfirmBroker(bus, "ask")
    broker.handler = lambda req: asked.append(req) or True
    assert broker.request("j1", "click 1", "Send", "send") is True and asked


def test_dashboard_style_confirmation():
    bus = EventBus()
    broker = ConfirmBroker(bus, "ask")
    broker.remote = True
    seen = []
    bus.subscribe(lambda e: seen.append(e) if e.kind == "confirm.request" else None)
    box = []
    t = threading.Thread(target=lambda: box.append(broker.request("j1", "click 1", "Send", "send")))
    t.start()
    while not seen:
        pass
    assert broker.respond(seen[0].data["cid"], True)
    t.join(5)
    assert box == [True]
