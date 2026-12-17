"""The speed paths: no planner for one-app requests, apps opened while planning, compact model turns."""

import threading

from formation.desktop.fake import FakeDesktop
from formation.events import EventBus
from formation.formation import Formation, canonical_app, mentioned_apps
from formation.llm.base import Message
from formation.llm.claude_cli import ClaudeCLIProvider
from formation.llm.scripted import DemoBrain
from formation.planner import JumperSpec


def make(settings, desktop=None):
    return Formation(desktop or FakeDesktop(), settings, EventBus(), provider_factory=lambda spec: DemoBrain())


def test_apps_named_in_a_request():
    assert mentioned_apps("write a short packing list for a weekend in Goa in Word") == ["word"]
    assert mentioned_apps("In Calculator, work out 4096 divided by 16") == ["calculator"]
    assert mentioned_apps("make a budget in Excel and a chart in PowerPoint") == ["excel", "powerpoint"]
    assert mentioned_apps("write a 500-word essay") == []  # "word" as a noun is not the app
    assert canonical_app("calc.exe") == "calculator" and canonical_app("WINWORD") == "word"


def test_one_app_requests_skip_the_planner(settings):
    formation = make(settings)
    plan = formation._fast_plan("In Calculator, work out 4096 divided by 16")
    assert plan is not None and len(plan.jumpers) == 1
    assert plan.jumpers[0].launch == "calculator" and plan.jumpers[0].task.startswith("In Calculator")
    assert formation._fast_plan("Do these at the same time: 1) in Calculator add 2 and 2; 2) in Excel fill A1") is None
    assert formation._fast_plan("open Wikipedia's page on Grace Hopper and calculate her age") is None
    assert formation._fast_plan("write a 500-word essay") is None
    settings.fast_path = False
    assert formation._fast_plan("In Calculator, work out 4096 divided by 16") is None


def test_a_prelaunched_window_goes_to_the_jumper_that_needs_it(settings):
    desktop = FakeDesktop()
    formation = make(settings, desktop)
    info = desktop.launch("calculator", lambda w: formation.claims.claim(w, "prelaunch"))
    opener = threading.Thread(target=lambda: None)
    opener.start()
    formation._prelaunched = {"calculator": {"windows": [info], "thread": opener}}

    spec = formation._adopt_prelaunched(JumperSpec(id="j1", title="Sum", task="add", window=None, launch="calc", after=[]))
    assert spec.window == info.id and spec.launch is None
    assert formation.claims.owner(info.id) == "j1"

    other = JumperSpec(id="j2", title="Sum", task="add", window=None, launch="calculator", after=[])
    assert formation._adopt_prelaunched(other) == other  # nothing left: it opens its own
    formation._close_prelaunched()
    assert formation.claims.owner(info.id) == "j1"  # a window in use is never closed


def test_model_turns_carry_a_short_history():
    messages = [
        Message("user", "(earlier view omitted)"),
        Message("assistant", "click [3]"),
        Message("user", "view after the click"),
        Message("assistant", "done 256"),
        Message("user", "the newest view", [b"png"]),
    ]
    [turn] = ClaudeCLIProvider._collapse(messages)
    assert "You replied:\nclick [3]" in turn.text and "You replied:\ndone 256" in turn.text
    assert "(earlier view omitted)" not in turn.text
    assert turn.text.endswith("--- Now:\nthe newest view") and turn.images == [b"png"]
    assert ClaudeCLIProvider._collapse(messages[-1:]) == messages[-1:]
