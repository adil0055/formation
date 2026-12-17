"""The whole flight on the simulated desktop: planner, parallel jumpers, gates, memory."""

import threading
import time

from formation.desktop.fake import FakeDesktop
from formation.events import EventBus
from formation.formation import Formation
from formation.llm.scripted import DemoBrain, ScriptedProvider
from formation.memory import MuscleMemory
from formation.planner import JumperSpec, Plan

REQUEST = "calculate 12*7\nfill the form: name=Ada; color=Green; subscribe; Banana\nwrite: hello there"


def fly(settings, request=REQUEST, delay=0.0, desktop=None, factory=None):
    desktop = desktop or FakeDesktop()
    bus = EventBus()
    events = []
    bus.subscribe(events.append)
    formation = Formation(desktop, settings, bus, provider_factory=factory or (lambda spec: DemoBrain(delay=delay)))
    formation.broker.mode = "yes"
    return formation.run(request), desktop, events, formation


def test_three_jumpers_fly_in_parallel(settings):
    result, desktop, events, _ = fly(settings, delay=0.2)
    assert result.ok, result.summary()
    answers = {r.id: r.answer for r in result.results}
    assert "84" in answers["j1"]
    assert "name=Ada" in answers["j2"] and "color=Green" in answers["j2"] and "fruit=Banana" in answers["j2"]
    assert len({w for r in result.results for w in r.windows}) == 3  # one window each
    assert result.speedup > 1.5  # they really overlapped
    kinds = {e.kind for e in events}
    assert {"formation.start", "plan.done", "jumper.start", "jumper.action", "jumper.done", "formation.done"} <= kinds


def test_risky_action_refused_without_a_yes(settings):
    desktop = FakeDesktop()
    bus = EventBus()
    formation = Formation(desktop, settings, bus, provider_factory=lambda s: DemoBrain(delay=0))
    formation.broker.mode = "no"
    result = formation.run("fill the form: name=Ada")
    form = [app for app in desktop.apps.values() if hasattr(app, "status")][0]
    assert form.status == "Status: idle"  # Submit never ran
    assert result.results[0].status != "done" or "Submitted" not in result.results[0].answer


def test_dry_run_changes_nothing(settings):
    settings.dry_run = True
    result, desktop, _, _ = fly(settings, request="fill the form: name=Ada; color=Green")
    form = [app for app in desktop.apps.values() if hasattr(app, "values")][0]
    assert form.values["nameBox"] == ""


def test_jumper_cannot_take_a_claimed_window(settings):
    from formation.desktop.fake import FakeForm

    desktop = FakeDesktop()
    other = desktop.add(FakeForm("Someone else's window"))
    formation = Formation(desktop, settings, EventBus(), provider_factory=lambda s: ScriptedProvider(replies=['done "x"']))
    formation.claims.claim(other, "someone")
    result = formation.run("", plan=Plan([JumperSpec("j1", "test", "do things", window=other)]))
    assert result.results[0].status == "failed"
    assert "another jumper" in result.results[0].answer


def test_unknown_ref_is_reported_back_to_the_model(settings):
    desktop = FakeDesktop()
    provider = ScriptedProvider(replies=["click 99", 'fail "gave up"'])
    formation = Formation(desktop, settings, EventBus(), provider_factory=lambda s: provider)
    result = formation.run("", plan=Plan([JumperSpec("j1", "t", "press it", launch="calculator")]))
    second_view = provider.calls[1][-1].text
    assert "FAILED: click 99" in second_view and "no [99]" in second_view
    assert result.results[0].status == "failed"


def test_stop_halts_every_jumper(settings):
    desktop = FakeDesktop()
    bus = EventBus()
    formation = Formation(desktop, settings, bus, provider_factory=lambda s: DemoBrain(delay=1.5))
    box = []
    t = threading.Thread(target=lambda: box.append(formation.run(REQUEST)))
    t.start()
    time.sleep(0.4)
    formation.stop("test")
    t.join(10)
    assert box and all(r.status in {"stopped", "done"} for r in box[0].results)
    assert any(r.status == "stopped" for r in box[0].results)


def test_muscle_memory_replays_without_the_model(settings):
    settings.memory = True
    desktop = FakeDesktop()
    calls = []

    def factory(spec):
        brain = DemoBrain(delay=0)
        original = brain.chat

        def counted(system, messages, max_tokens=700):
            calls.append(1)
            return original(system, messages, max_tokens)

        brain.chat = counted
        return brain

    first, _, _, _ = fly(settings, request="calculate 6*7", desktop=desktop, factory=factory)
    first_calls = len(calls)
    assert first.ok and first_calls >= 2
    second, _, events, _ = fly(settings, request="calculate 6*7", desktop=desktop, factory=factory)
    assert second.ok
    assert second.results[0].from_memory
    assert second.tokens == 0
    assert len(calls) == first_calls  # neither planner nor jumper asked the model
    assert any(e.kind == "plan.memory" for e in events)
    memory = MuscleMemory(settings.memory_path)
    assert memory.all()[0].uses >= 1


def test_dependent_jumper_gets_the_earlier_result(settings):
    desktop = FakeDesktop()
    seen = {}

    def factory(spec):
        def brain(system, messages):
            text = messages[-1].text
            if "Job: second" in text:
                seen["context"] = text
                return 'done "used it"'
            return 'done "the answer is 42"'

        return ScriptedProvider(fn=brain)

    formation = Formation(desktop, settings, EventBus(), provider_factory=factory)
    plan = Plan([JumperSpec("j1", "first", "first", launch="calculator"), JumperSpec("j2", "second", "second", launch="notepad", after=["j1"])])
    result = formation.run("", plan=plan)
    assert result.ok
    assert "the answer is 42" in seen["context"]


def test_done_before_seeing_results_gets_a_second_look(settings):
    desktop = FakeDesktop()
    provider = ScriptedProvider(replies=['type 1 "hi"\ndone "typed"', 'done "typed, checked"'])
    formation = Formation(desktop, settings, EventBus(), provider_factory=lambda s: provider)
    result = formation.run("", plan=Plan([JumperSpec("j1", "t", "type hi", launch="playground")]))
    assert result.results[0].answer == "typed, checked"
    assert result.results[0].steps == 2
