"""Real Windows: drives Formation's own playground windows (never your other apps)."""

import sys

import pytest

pytestmark = [pytest.mark.windows, pytest.mark.skipif(sys.platform != "win32", reason="needs Windows")]


@pytest.fixture
def desktop():
    from formation.desktop import WindowClaims, get_desktop
    from formation.desktop.windows import win32

    desk = get_desktop()
    claims = WindowClaims()
    opened = []

    def open_playground():
        info = desk.launch("playground", lambda w: claims.claim(w, f"t{len(opened)}"))
        opened.append(info.id)
        return info

    desk.open_playground = open_playground
    yield desk
    for w in opened:
        win32.close_window(w)


def ref_of(view, needle):
    line = next(line for line in view.splitlines() if needle in line and line.strip().startswith("["))
    return int(line.split("]")[0].split("[")[1])


def test_background_form_filling(desktop):
    from formation.actions import parse_line

    info = desktop.open_playground()
    snap = desktop.snapshot(desktop.related([info.id]))
    view = snap.render()
    assert 'edit "Name"' in view and 'button "Submit"' in view and "(password)" in view
    assert snap.ms < 2000

    def run(line, snap):
        action = parse_line(line)
        node = snap.by_ref(action.ref) if action.ref else None
        result = desktop.execute(action, node, snap, info.id)
        assert result.ok, (line, result.detail)
        assert not result.foreground, f"{line} should not need focus"
        return result

    name, color = ref_of(view, 'edit "Name"'), ref_of(view, 'combobox "Color"')
    subscribe, cherry = ref_of(view, "Subscribe"), ref_of(view, 'listitem "Cherry"')
    run(f'type {name} "Ada Lovelace"', snap)
    run(f'select {color} "Blue"', snap)
    run(f"check {subscribe}", snap)
    run(f"select {cherry}", snap)
    snap = desktop.snapshot([info.id])
    view = snap.render()
    submit = ref_of(view, 'button "Submit"')
    run(f"click {submit}", snap)
    final = desktop.snapshot([info.id]).render()
    assert "Submitted: name=Ada Lovelace subscribe=True color=Blue fruit=Cherry" in final


def test_two_windows_in_parallel(desktop):
    import threading

    from formation.actions import parse_line

    windows = [desktop.open_playground(), desktop.open_playground()]
    errors = []

    def fill(info, name):
        try:
            snap = desktop.snapshot([info.id])
            view = snap.render()
            name_ref, submit_ref = ref_of(view, 'edit "Name"'), ref_of(view, 'button "Submit"')
            action = parse_line(f'type {name_ref} "{name}"')
            assert desktop.execute(action, snap.by_ref(action.ref), snap, info.id).ok
            action = parse_line(f"click {submit_ref}")
            assert desktop.execute(action, snap.by_ref(action.ref), snap, info.id).ok
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=fill, args=(w, f"Pilot {i}")) for i, w in enumerate(windows)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    assert not errors
    for i, w in enumerate(windows):
        assert f"name=Pilot {i}" in desktop.snapshot([w.id]).render()


def test_capture_works_behind_other_windows(desktop):
    info = desktop.open_playground()
    cap = desktop.capture(info.id)
    assert cap is not None and cap.png[:8] == b"\x89PNG\r\n\x1a\n"
    assert cap.size[0] > 200 and cap.size[1] > 200


def test_esc_esc_kill_switch_ignores_injected_keys():
    import ctypes
    import threading

    from formation.desktop.windows.hotkey import LLKHF_INJECTED, WM_KEYDOWN, EscEsc, KBDLLHOOKSTRUCT

    fired = threading.Event()
    switch = EscEsc(fired.set)
    agent_esc = KBDLLHOOKSTRUCT(vkCode=0x1B, flags=LLKHF_INJECTED)
    human_esc = KBDLLHOOKSTRUCT(vkCode=0x1B, flags=0)
    switch._hook(0, WM_KEYDOWN, ctypes.addressof(agent_esc))
    switch._hook(0, WM_KEYDOWN, ctypes.addressof(agent_esc))
    assert not fired.wait(0.3), "an agent's own Esc presses must not stop the formation"
    switch._hook(0, WM_KEYDOWN, ctypes.addressof(human_esc))
    switch._hook(0, WM_KEYDOWN, ctypes.addressof(human_esc))
    assert fired.wait(2), "two quick Esc presses from a person stop everything"


def test_kill_switch_hook_installs_and_stops():
    import time

    from formation.desktop.windows.hotkey import EscEsc

    switch = EscEsc(lambda: None).start()
    time.sleep(0.3)
    assert switch._tid
    switch.stop()
    switch._thread.join(3)
    assert not switch._thread.is_alive()
