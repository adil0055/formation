"""The new surfaces: names as targets, Office-friendly views, tiling, overlay pixels, live views."""

import json
import threading
import time
import urllib.request

import pytest

from formation.actions import parse_line
from formation.snapshot import Node, Snapshot, WindowInfo


def test_elements_can_be_named_in_quotes():
    a = parse_line('type "B2" "1200"')
    assert (a.ref, a.target, a.text) == (None, "B2", "1200")
    a = parse_line('click "Equals"')
    assert (a.ref, a.target) == (None, "Equals")
    a = parse_line('type 5 "hi"')
    assert (a.ref, a.target, a.text) == (5, None, "hi")
    with pytest.raises(ValueError):
        parse_line('type "only text"')
    assert parse_line('find "Save"').text == "Save"


def _sheet() -> Snapshot:
    win = WindowInfo(id=7, title="Book - Excel", process="EXCEL.EXE", pid=1, rect=(0, 0, 800, 600))
    nodes = [
        Node(role="window", name="Book - Excel", window=7),
        Node(role="pane", name="Lower Ribbon", parent=0, depth=1, window=7),
        Node(role="button", name="Bold", parent=1, depth=2, window=7, patterns=frozenset({"invoke"})),
        Node(role="datagrid", name="Grid", parent=0, depth=1, window=7),
        Node(role="dataitem", name="A1", value="Item", parent=3, depth=2, window=7, patterns=frozenset({"value"})),
        Node(role="dataitem", name="B1", value="", parent=3, depth=2, window=7, patterns=frozenset({"value"})),
    ]
    return Snapshot([win], nodes)


def test_office_views_fold_the_ribbon_and_hide_empty_cells():
    snap = _sheet()
    text = snap.render()
    assert 'pane "Lower Ribbon": folded' in text
    assert "Bold" not in text and '"A1" = "Item"' in text and '"B1"' not in text
    assert [n.name for n in snap.find("Bold")] == ["Bold"]  # still reachable


def test_names_resolve_and_off_screen_cells_are_reachable():
    snap = _sheet()
    assert snap.by_name("a1").name == "A1"
    assert snap.by_name("Nope") is None
    cell = snap.virtual_cell("Z200", {7})
    assert cell is not None and cell.name == "Z200" and cell.ref is not None and cell.window == 7
    assert snap.virtual_cell("Hello", {7}) is None


@pytest.mark.windows
def test_grid_keeps_tiles_wide():
    from formation.desktop.windows import grid

    assert grid(2, 0, 0, 1920, 1032) == [(0, 0, 960, 1032), (960, 0, 960, 1032)]
    three = grid(3, 0, 0, 1920, 1032)
    assert [t[2] for t in three] == [960, 960, 1920]  # a short last row spans the width
    assert all(t[0] >= 592 for t in grid(4, 592, 0, 1328, 1032))


def test_overlay_pixels_render_anywhere():
    from formation.overlay import render as R

    img, hot = R.cursor("#4EA8FF", 1.25, "Scout", 'Typing "Tokyo"', "act")
    assert img.mode == "RGBA" and img.width > 100 and hot[0] > 0
    assert R.tidy_label('typing "Tokyo"', False) == "Typing “Tokyo”"
    halo, margin = R.halo(300, 200, "#3DDC97", 1.0)
    assert halo.size == (300 + 2 * margin, 200 + 2 * margin)
    assert halo.getpixel((halo.width // 2, halo.height // 2))[3] == 0  # the app itself stays clear
    hud = R.hud(1.0, "Plan a trip", [{"name": "Scout", "color": "#FF5C7A", "state": "done"}], "", "flying", 3.2)
    assert hud.width > 400


def test_dashboard_serves_live_views_of_agent_windows_only(settings):
    from formation.desktop.fake import FakeDesktop
    from formation.events import EventBus
    from formation.formation import Formation
    from formation.llm.scripted import DemoBrain
    from formation.server import Dashboard

    settings.model = settings.planner_model = "demo"
    formation = Formation(FakeDesktop(), settings, EventBus(), provider_factory=lambda spec: DemoBrain(delay=0))
    dash = Dashboard(formation, port=7799)
    threading.Thread(target=dash.serve, daemon=True).start()
    time.sleep(0.3)
    try:
        formation.run("calculate 2+3")
        wid = next(iter(dash.agent_windows))

        def get(path):
            req = urllib.request.Request(f"http://127.0.0.1:7799{path}", headers={"X-Formation-Token": dash.token})
            return urllib.request.urlopen(req, timeout=5)

        with get(f"/api/frame?w={wid}") as r:
            assert r.headers["Content-Type"] == "image/jpeg" and r.read(3) == b"\xff\xd8\xff"
            assert len(r.headers["X-Window-Rect"].split(",")) == 4
        with get(f"/api/view?w={wid}") as r:
            assert "elements read" in r.read().decode("utf-8")
        with pytest.raises(urllib.error.HTTPError) as err:
            get("/api/frame?w=424242")
        assert err.value.code == 404
        with get("/api/state") as r:
            assert json.load(r)["running"] is False
    finally:
        dash.shutdown()
