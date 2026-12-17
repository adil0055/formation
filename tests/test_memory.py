from formation.memory import MuscleMemory, Routine, routine_key
from formation.skills import SkillBook, parse_skill, routine_to_skill


def test_routines_round_trip(tmp_path):
    memory = MuscleMemory(tmp_path / "memory.json")
    key = routine_key("Open Notepad.", "notepad")
    assert key == routine_key("open   notepad", "NOTEPAD")
    memory.save(Routine(key=key, task="open notepad", app="notepad", steps=[{"action": {"verb": "click", "ref": 1}, "loc": {"role": "button", "name": "OK"}}], answer="ok", final_view="abc"))
    again = MuscleMemory(tmp_path / "memory.json")
    routine = again.get("Open Notepad", "notepad")
    assert routine is not None and routine.answer == "ok"
    again.used(routine.key)
    assert again.all()[0].uses == 1
    assert again.forget(routine.key[:6])
    assert again.get("open notepad", "notepad") is None


def test_disabled_memory_does_nothing(tmp_path):
    memory = MuscleMemory(tmp_path / "memory.json", enabled=False)
    memory.save(Routine(key="k", task="t", app="a", steps=[{"action": {"verb": "click"}}]))
    assert memory.get("t", "a") is None


def test_only_self_contained_plans_are_remembered(tmp_path):
    memory = MuscleMemory(tmp_path / "memory.json")
    memory.save_plan("req one", {"jumpers": [{"id": "j1", "task": "x", "launch": "calculator", "window": None}]})
    memory.save_plan("req two", {"jumpers": [{"id": "j1", "task": "x", "launch": None, "window": 12345}]})
    assert memory.get_plan("req one")["jumpers"][0]["launch"] == "calculator"
    assert memory.get_plan("req two") is None
    memory.clear_plans()
    assert memory.get_plan("req one") is None


def test_skills_match_apps_and_routines_export():
    book = SkillBook()
    assert "Display is" in book.for_apps(["CalculatorApp.exe"])
    assert "by their address" in book.for_apps(["EXCEL.EXE"])
    assert book.for_apps(["unknown.exe"]) == ""
    skill = parse_skill("---\nname: demo\napps: [a.exe, b]\n---\nbody text", "x.md")
    assert skill.apps == ["a.exe", "b"] and skill.text == "body text"
    text = routine_to_skill(Routine(key="k", task="Add two numbers", app="calculator", steps=[{"action": {"verb": "click"}, "loc": {"role": "button", "name": "Plus"}}], answer="3"))
    assert text.startswith("---\nname: add-two-numbers") and 'click button "Plus"' in text
