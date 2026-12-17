"""Steering a formation in flight: hold, take the controls, stop one, plan boundaries, off-limits apps."""

import threading
import time

from formation.actions import Action
from formation.config import app_names, apply_changes, load_settings, save_settings
from formation.desktop.fake import FakeDesktop
from formation.events import EventBus
from formation.formation import Formation, plan_from_dict
from formation.llm.scripted import DemoBrain, ScriptedProvider
from formation.planner import JumperSpec, Plan
from formation.safety import RiskGate, app_family
from formation.snapshot import WindowInfo

REQUEST = "calculate 12*7\nfill the form: name=Ada; color=Green; subscribe; Banana\nwrite: hello there"


def formation_for(settings, delay=0.15, factory=None):
    bus = EventBus()
    events = []
    bus.subscribe(events.append)
    f = Formation(FakeDesktop(), settings, bus, provider_factory=factory or (lambda spec: DemoBrain(delay=delay)))
    f.broker.mode = "yes"
    return f, events


def fly_in_background(f, request=REQUEST, **kw):
    box = {}
    t = threading.Thread(target=lambda: box.setdefault("result", f.run(request, **kw)), daemon=True)
    t.start()
    return t, box


def wait_for(cond, timeout=10.0):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.02)
    return False


def test_hold_waits_and_resume_finishes(settings):
    f, events = formation_for(settings, delay=0.15)
    t, box = fly_in_background(f)
    assert wait_for(lambda: any(e.kind == "jumper.start" and e.jumper == "j1" for e in events))
    assert f.controls.hold("j1", True) == ["j1"]
    assert f.controls.held("j1")
    # the others land while j1 waits
    assert wait_for(lambda: {e.jumper for e in events if e.kind == "jumper.done"} >= {"j2", "j3"})
    assert not any(e.kind == "jumper.done" and e.jumper == "j1" for e in events)
    assert f.controls.hold("j1", False) == ["j1"]
    t.join(15)
    result = box["result"]
    assert result.ok, result.summary()
    holds = [e for e in events if e.kind == "jumper.hold" and e.jumper == "j1"]
    assert [e.data["on"] for e in holds] == [True, False]


def test_takeover_tells_the_jumper_to_look_again(settings):
    seen = []

    def brain(system, messages):
        text = messages[-1].text
        seen.append(text)
        if len(seen) == 1:
            return 'say "working"'
        return 'done "ok"'

    f, events = formation_for(settings, factory=lambda spec: ScriptedProvider(fn=lambda s, m: (time.sleep(0.3), brain(s, m))[1]))
    plan = Plan([JumperSpec("j1", "Sum", "calculate 1+1", launch="calculator")])
    t, box = fly_in_background(f, "calculate 1+1", plan=plan)
    assert wait_for(lambda: any(e.kind == "jumper.think" for e in events))
    f.controls.hold("j1", True, takeover=True)
    assert f.controls.taken("j1")
    time.sleep(0.5)
    f.controls.hold("j1", False)
    t.join(10)
    assert box["result"].ok
    assert any("took the controls" in text for text in seen)
    hold = [e for e in events if e.kind == "jumper.hold"][0]
    assert hold.data == {"on": True, "takeover": True}


def test_stop_one_jumper_the_rest_land(settings):
    f, events = formation_for(settings, delay=0.2)
    t, box = fly_in_background(f)
    assert wait_for(lambda: any(e.kind == "jumper.start" and e.jumper == "j2" for e in events))
    assert f.controls.pull("j2")
    assert not f.controls.pull("j2")  # already stopped
    t.join(15)
    by_id = {r.id: r.status for r in box["result"].results}
    assert by_id["j2"] == "stopped"
    assert by_id["j1"] == "done" and by_id["j3"] == "done"
    assert any(e.kind == "jumper.pulled" and e.jumper == "j2" for e in events)


def test_hold_all_then_stop_all_ends_held_jumpers(settings):
    f, events = formation_for(settings, delay=0.2)
    t, box = fly_in_background(f)
    assert wait_for(lambda: sum(e.kind == "jumper.start" for e in events) == 3)
    assert sorted(f.controls.hold("*", True)) == ["j1", "j2", "j3"]
    f.stop("test")
    t.join(10)
    assert not t.is_alive()
    assert {r.status for r in box["result"].results} <= {"stopped", "done"}


def test_leaving_the_plan_needs_a_yes(settings):
    replies = ['launch "notepad"', 'done "opened notepad"']
    asked = []
    f, events = formation_for(settings, factory=lambda spec: ScriptedProvider(replies=list(replies)))
    f.broker.mode = "no"
    plan = Plan([JumperSpec("j1", "Sum", "calculate 1+1", launch="calculator")])
    result = f.run("calculate 1+1", plan=plan)
    asks = [e for e in events if e.kind == "confirm.request"]
    assert asks and "not in the dive plan" in asks[0].data["reason"]
    assert asks[0].data["title"] == "Sum" and "steps" in asks[0].data
    launched = [e.data["app"] for e in events if e.kind == "jumper.launch"]
    assert launched == ["calculator"]  # notepad never opened

    f.broker.mode = "yes"
    events.clear()
    result = f.run("calculate 1+1", plan=plan)
    launched = [e.data["app"] for e in events if e.kind == "jumper.launch"]
    assert launched == ["calculator", "notepad"]
    assert result.results[0].status == "done"
    del asked


def test_same_app_family_is_not_a_departure():
    assert app_family("https://en.wikipedia.org/wiki/Grace_Hopper") == app_family("edge") == "browser"
    assert app_family("msedge.exe") == "browser"
    assert app_family("Microsoft Word") == app_family("winword.exe") == "word"
    assert app_family("calc") == "calculator"


def test_off_limits_and_always_ask(settings):
    settings.off_limits = "Bank.exe, keepass"
    settings.always_ask = "outlook"
    gate = RiskGate(settings)
    click = Action(verb="click", ref=1)
    bank = WindowInfo(id=1, title="My bank", process="bank.exe", rect=(0, 0, 10, 10))
    mail = WindowInfo(id=2, title="Inbox", process="OUTLOOK.EXE", rect=(0, 0, 10, 10))
    calc = WindowInfo(id=3, title="Calculator", process="calculatorapp.exe", rect=(0, 0, 10, 10))
    assert not gate.assess(click, None, bank).allowed
    verdict = gate.assess(click, None, mail)
    assert verdict.allowed and verdict.needs_confirmation
    assert gate.assess(click, None, calc).needs_confirmation is False
    assert not gate.launch("keepass").allowed
    assert gate.launch("calculator").allowed
    assert app_names(" Bank.exe ,keepass;C:\\Apps\\sap.exe") == {"bank.exe", "keepass.exe", "sap.exe"}


def test_off_limits_launch_fails_the_job(settings):
    settings.off_limits = "playground"  # the practice brain writes notes in a playground window
    f, events = formation_for(settings, delay=0)
    result = f.run("write: hello")
    assert result.results[0].status == "failed"
    assert "off-limits" in result.results[0].answer


def test_plan_first_then_fly_the_reviewed_plan(settings):
    f, events = formation_for(settings, delay=0)
    plan = f.plan_only(REQUEST)
    assert len(plan.jumpers) == 3 and not f.planning
    data = plan.to_dict()
    data["jumpers"] = [j for j in data["jumpers"] if j["id"] != "j3"]  # the user removed one
    data["jumpers"][0]["title"] = "Twelve sevens"
    result = f.run(REQUEST, plan=plan_from_dict(data))
    assert [r.title for r in result.results] == ["Twelve sevens", data["jumpers"][1]["title"]]
    assert result.ok


def test_plan_from_dict_cleans_what_comes_back():
    plan = plan_from_dict(
        {
            "jumpers": [
                {"id": "a", "title": "A", "task": "one", "after": ["b", "zzz", "a"]},
                {"id": "a", "title": "dup", "task": "two"},
                {"id": "b", "title": "B", "task": "", "launch": "excel"},
                {"id": "c", "task": "three", "window": "42", "launch": "word"},
                "junk",
            ]
        },
        max_jumpers=8,
    )
    assert [j.id for j in plan.jumpers] == ["a", "c"]
    assert plan.jumpers[0].after == []
    assert plan.jumpers[1].window == 42 and plan.jumpers[1].title == "three"


def test_practice_run_uses_its_own_brain_and_restores_settings(settings):
    f, events = formation_for(settings, factory=lambda spec: ScriptedProvider(replies=['fail "wrong brain"']))
    settings.pace_ms = 0
    f.memory.enabled = True
    result = f.run(REQUEST, factory=lambda spec: DemoBrain(delay=0), overrides={"memory": False}, model_label="practice brain")
    assert result.ok
    start = [e for e in events if e.kind == "formation.start"][0]
    assert start.data["model"] == "practice brain"
    assert f.memory.enabled is True and f.model_spec == "demo"


def test_settings_apply_and_save(tmp_path):
    s = load_settings(home=tmp_path, model="demo")
    changed = apply_changes(s, {"max_jumpers": "12", "confirm": "maybe", "focus": "never", "home": "C:/x", "off_limits": " bank.exe "})
    assert sorted(changed) == ["focus", "max_jumpers", "off_limits"]
    assert s.max_jumpers == 8 and s.confirm != "maybe" and s.off_limits == "bank.exe"
    path = save_settings(s, changed)
    again = load_settings(home=tmp_path)
    assert again.focus == "never" and again.max_jumpers == 8 and again.off_limits == "bank.exe"
    assert path.name == "config.json"
