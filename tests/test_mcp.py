import io
import json
import sys

from formation.desktop.fake import FakeDesktop
from formation.mcp.server import MCPServer


def server(settings):
    desktop = FakeDesktop()
    return MCPServer(settings, desktop=desktop, overlay=False), desktop


def call(srv, name, **arguments):
    out = io.StringIO()
    old = sys.stdout
    sys.stdout = out
    try:
        srv._call_and_reply(1, {"name": name, "arguments": arguments})
    finally:
        sys.stdout = old
    reply = json.loads(out.getvalue())
    return reply["result"]


def test_initialize_and_list_tools(settings):
    srv, _ = server(settings)
    init = srv.handle("initialize", {"protocolVersion": "2025-11-25"})
    assert init["protocolVersion"] == "2025-11-25" and init["serverInfo"]["name"] == "formation"
    names = {t["name"] for t in srv.handle("tools/list", {})["tools"]}
    assert {"desktop_windows", "window_view", "window_act", "app_open", "formation_run", "window_screenshot"} <= names


def test_open_view_and_act(settings):
    srv, desktop = server(settings)
    opened = call(srv, "app_open", app="calculator")["content"][0]["text"]
    assert "opened 'Calculator'" in opened and '[1] button "Zero"' in opened
    # [2] One, [11] Plus, [3] Two, [15] Equals
    result = call(srv, "window_act", window="Calculator", commands="click 2\nclick 11\nclick 3\nclick 15")
    text = result["content"][0]["text"]
    assert 'ok: click 2 (button "One")' in text and "Display is 3" in text


def test_risky_actions_need_confirm(settings):
    srv, desktop = server(settings)
    call(srv, "app_open", app="playground")
    view = call(srv, "window_view", window="Playground")["content"][0]["text"]
    delete_ref = [line for line in view.splitlines() if "Delete everything" in line][0].split("]")[0].strip("[ ")
    first = call(srv, "window_act", window="Playground", commands=f"click {delete_ref}")["content"][0]["text"]
    assert "needs_confirmation" in first
    form = list(desktop.apps.values())[0]
    assert form.status != "DELETED"
    second = call(srv, "window_act", window="Playground", commands=f"click {delete_ref}", confirm=True)["content"][0]["text"]
    assert "ok: click" in second and form.status == "DELETED"


def test_password_never_typed(settings):
    srv, desktop = server(settings)
    call(srv, "app_open", app="playground")
    view = call(srv, "window_view", window="Playground")["content"][0]["text"]
    ref = [line for line in view.splitlines() if "(password)" in line][0].split("]")[0].strip("[ ")
    text = call(srv, "window_act", window="Playground", commands=f'type {ref} "hunter2"', confirm=True)["content"][0]["text"]
    assert "never types into password" in text


def test_unknown_window_is_an_error(settings):
    srv, _ = server(settings)
    result = call(srv, "window_view", window="no such window")
    assert result.get("isError")
