import json

import pytest

from formation.llm.scripted import ScriptedProvider
from formation.planner import Planner, extract_json, solo_plan
from formation.snapshot import WindowInfo

WINDOWS = [WindowInfo(id=111, title="Calculator", process="CalculatorApp.exe"), WindowInfo(id=222, title="notes - Notepad", process="Notepad.exe")]


def test_extract_json_with_fences_and_chatter():
    text = 'Sure! Here is the plan:\n```json\n{"jumpers": [{"id": "j1", "task": "say {hi}"}],}\n```'
    assert extract_json(text)["jumpers"][0]["task"] == "say {hi}"
    with pytest.raises(ValueError):
        extract_json("no json here")


def plan_with(data, max_jumpers=4):
    provider = ScriptedProvider(replies=[json.dumps(data)])
    return Planner(provider, max_jumpers).plan("request", WINDOWS)


def test_maps_window_numbers_and_launches():
    plan = plan_with({"jumpers": [{"id": "j1", "title": "Calc", "task": "add", "window": "w1"}, {"id": "j2", "title": "Paint", "task": "draw", "launch": "paint"}]})
    assert plan.jumpers[0].window == 111 and plan.jumpers[0].launch is None
    assert plan.jumpers[1].launch == "paint" and plan.jumpers[1].window is None


def test_one_window_one_jumper():
    plan = plan_with({"jumpers": [{"id": "j1", "task": "a", "window": "w2"}, {"id": "j2", "task": "b", "window": "w2"}]})
    assert len(plan.jumpers) == 1
    assert "Then: b" in plan.jumpers[0].task


def test_too_many_jumpers_are_merged():
    plan = plan_with({"jumpers": [{"id": f"j{i}", "task": f"t{i}", "launch": "notepad"} for i in range(6)]}, max_jumpers=3)
    assert len(plan.jumpers) == 3
    assert "Also:" in plan.jumpers[-1].task


def test_bad_dependencies_and_cycles_are_dropped():
    plan = plan_with(
        {
            "jumpers": [
                {"id": "a", "task": "x", "launch": "notepad", "after": ["b", "ghost"]},
                {"id": "b", "task": "y", "launch": "calculator", "after": ["a"]},
            ]
        }
    )
    a, b = plan.jumpers
    assert "ghost" not in a.after
    assert not ("b" in a.after and "a" in b.after)


def test_question_only_plan_keeps_reply():
    plan = plan_with({"jumpers": [], "reply": "Paris"})
    assert plan.jumpers == [] and plan.reply == "Paris"


def test_garbage_falls_back_to_one_jumper():
    provider = ScriptedProvider(replies=["I cannot do that"])
    plan = Planner(provider).plan("do the thing", WINDOWS)
    assert plan.fallback and len(plan.jumpers) == 1 and plan.jumpers[0].task == "do the thing"


def test_solo_plan():
    assert solo_plan("x").jumpers[0].task == "x"
