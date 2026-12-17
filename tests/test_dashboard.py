import json
import socket
import threading
import time
import urllib.error
import urllib.request

import pytest

from formation.desktop.fake import FakeDesktop
from formation.events import EventBus
from formation.formation import Formation
from formation.llm.scripted import DemoBrain
from formation.server import Dashboard


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def dash(settings):
    formation = Formation(FakeDesktop(), settings, EventBus(), provider_factory=lambda s: DemoBrain(delay=0))
    formation.broker.mode = "yes"
    d = Dashboard(formation, port=free_port())
    t = threading.Thread(target=d.serve, daemon=True)
    t.start()
    time.sleep(0.3)
    yield d
    d.shutdown()


def request(d, path, method="GET", body=None, token=True, header=True, host=None):
    url = f"http://127.0.0.1:{d.port}{path}"
    if token and method == "GET":
        url += ("&" if "?" in url else "?") + f"token={d.token}"
    data = json.dumps(body or {}).encode() if method == "POST" else None
    req = urllib.request.Request(url, data=data, method=method)
    if method == "POST" and header and token:
        req.add_header("X-Formation-Token", d.token)
    if host:
        req.add_header("Host", host)
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()


def test_page_needs_the_token(dash):
    assert request(dash, "/", token=False)[0] == 403
    status, body = request(dash, "/")
    assert status == 200 and dash.token.encode() in body and b"Formation" in body


def test_wrong_host_is_refused(dash):
    assert request(dash, "/", host="evil.example:80")[0] == 421


def test_post_needs_the_header(dash):
    assert request(dash, "/api/run", "POST", {"text": "x"}, header=False)[0] == 403


def test_run_from_the_dashboard(dash):
    status, _ = request(dash, "/api/run", "POST", {"text": "calculate 2*3"})
    assert status == 202
    for _ in range(50):
        if not dash.formation.running and dash.run_thread and not dash.run_thread.is_alive():
            break
        time.sleep(0.1)
    kinds = [json.loads(line)["kind"] for line in dash.history]
    assert "formation.done" in kinds
    state = json.loads(request(dash, "/api/state")[1])
    assert state["model"] == "demo" and state["running"] is False


# ------------------------------------------------------------ the 2.0 app's endpoints
REQUEST = "calculate 12*7\nfill the form: name=Ada; color=Green; subscribe; Banana\nwrite: hello there"


def make_dash(settings, delay=0.0):
    formation = Formation(FakeDesktop(), settings, EventBus(), provider_factory=lambda s: DemoBrain(delay=delay))
    formation.broker.mode = "yes"
    d = Dashboard(formation, port=free_port())
    threading.Thread(target=d.serve, daemon=True).start()
    time.sleep(0.3)
    return d


def wait_idle(d, timeout=15):
    end = time.time() + timeout
    while time.time() < end:
        if not d.busy():
            return True
        time.sleep(0.05)
    return False


def kinds(d):
    return [json.loads(line)["kind"] for line in d.history]


def test_plan_first_does_not_fly(dash):
    status, body = request(dash, "/api/plan", "POST", {"text": REQUEST})
    assert status == 200
    plan = json.loads(body)["plan"]
    assert [j["id"] for j in plan["jumpers"]] == ["j1", "j2", "j3"]
    assert "formation.start" not in kinds(dash)


def test_run_flies_the_reviewed_plan(dash):
    plan = json.loads(request(dash, "/api/plan", "POST", {"text": REQUEST})[1])["plan"]
    plan["jumpers"] = plan["jumpers"][:2]
    plan["jumpers"][0]["title"] = "Twelve sevens"
    assert request(dash, "/api/run", "POST", {"text": REQUEST, "plan": plan})[0] == 202
    assert wait_idle(dash)
    done = [json.loads(line) for line in dash.history if json.loads(line)["kind"] == "formation.done"][0]
    assert [r["title"] for r in done["results"]] == ["Twelve sevens", plan["jumpers"][1]["title"]]


def test_hold_and_stop_one_through_the_app(settings):
    d = make_dash(settings, delay=0.25)
    try:
        assert request(d, "/api/run", "POST", {"text": REQUEST})[0] == 202
        end = time.time() + 10
        while time.time() < end and "jumper.start" not in kinds(d):
            time.sleep(0.03)
        status, body = request(d, "/api/hold", "POST", {"jumper": "j1", "on": True})
        assert status == 200 and json.loads(body)["changed"] == ["j1"]
        assert json.loads(request(d, "/api/pull", "POST", {"jumper": "j2"})[1])["stopped"] is True
        assert json.loads(request(d, "/api/hold", "POST", {"jumper": "j1", "on": False})[1])["changed"] == ["j1"]
        assert wait_idle(d)
        done = [json.loads(line) for line in d.history if json.loads(line)["kind"] == "formation.done"][0]
        status_of = {r["id"]: r["status"] for r in done["results"]}
        assert status_of["j2"] == "stopped" and status_of["j1"] == "done"
        assert {"jumper.hold", "jumper.pulled"} <= set(kinds(d))
    finally:
        d.shutdown()


def test_practice_jump(dash):
    assert request(dash, "/api/demo", "POST", {})[0] == 202
    assert wait_idle(dash)
    events = [json.loads(line) for line in dash.history]
    start = [e for e in events if e["kind"] == "formation.start"][0]
    assert start["model"] == "practice brain"
    assert [e for e in events if e["kind"] == "formation.done"][0]["ok"]


def test_logbook_lists_jumps_and_memory(dash):
    runs = dash.formation.settings.runs_dir
    runs.mkdir(parents=True, exist_ok=True)
    (runs / "20261216-101010.jsonl").write_text(
        json.dumps({"kind": "formation.start", "t": 1.0, "request": "add 2 and 2", "model": "demo"}) + "\n"
        + json.dumps({"kind": "formation.done", "t": 2.0, "ok": True, "ms": 900, "tokens": 0, "speedup": 1.0, "results": [{"title": "Add", "status": "done", "color": "#FF4B1F", "answer": "4"}]}) + "\n",
        encoding="utf-8",
    )
    found = json.loads(request(dash, "/api/runs")[1])["runs"]
    assert found[0]["request"] == "add 2 and 2" and found[0]["jumpers"][0]["answer"] == "4"
    memory = json.loads(request(dash, "/api/memory")[1])
    assert set(memory["totals"]) == {"routines", "replays", "tokens_saved", "model_ms_saved"}
    assert json.loads(request(dash, "/api/memory/forget", "POST", {"key": "nope"})[1])["forgot"] is False


def test_gear_changes_are_saved(dash):
    status, body = request(dash, "/api/settings", "POST", {"changes": {"max_jumpers": 3, "off_limits": "bank.exe", "home": "C:/elsewhere"}})
    assert status == 200
    view = json.loads(body)
    assert sorted(view["changed"]) == ["max_jumpers", "off_limits"]
    saved = json.loads((dash.formation.settings.home / "config.json").read_text(encoding="utf-8"))
    assert saved == {"max_jumpers": 3, "off_limits": "bank.exe"}
    assert dash.formation.settings.max_jumpers == 3
    assert "options" in json.loads(request(dash, "/api/settings")[1])["found"]


def test_show_is_only_for_agent_windows(dash):
    assert request(dash, "/api/show", "POST", {"window": 424242})[0] == 404


def test_new_page_is_the_app(dash):
    body = request(dash, "/")[1]
    assert b"<title>Formation</title>" in body and b"dive" in body.lower()
