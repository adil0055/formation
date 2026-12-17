from formation.snapshot import MAX_SIBLINGS, Node, Snapshot, WindowInfo, normalize_task


def make(nodes, title="App"):
    win = WindowInfo(id=1, title=title, process="app.exe")
    root = Node(role="window", name=title, window=1)
    all_nodes = [root]
    for n in nodes:
        n.window = 1
        if n.parent < 0:
            n.parent = 0
        else:
            n.parent += 1
        all_nodes.append(n)
    return Snapshot([win], all_nodes)


def test_render_numbers_actionable_elements():
    snap = make(
        [
            Node(role="text", name="Name"),
            Node(role="edit", name="Name", value="", patterns=frozenset({"value"})),
            Node(role="button", name="Save", patterns=frozenset({"invoke"})),
            Node(role="checkbox", name="Agree", toggle="off", patterns=frozenset({"toggle"})),
        ]
    )
    text = snap.render()
    assert '## window "App" - app.exe' in text
    assert '[1] edit "Name" (empty)' in text
    assert '[2] button "Save"' in text
    assert '[3] checkbox "Agree" (unchecked)' in text
    assert 'text "Name"' in text
    assert snap.by_ref(2).name == "Save"


def test_dedupes_label_inside_button_and_hides_offscreen():
    snap = make(
        [
            Node(role="button", name="OK", patterns=frozenset({"invoke"})),
            Node(role="text", name="OK", parent=0),
            Node(role="text", name="hidden panel", offscreen=True),
        ]
    )
    text = snap.render()
    assert text.count('"OK"') == 1
    assert "hidden panel" not in text


def test_named_list_becomes_heading_and_password_is_masked():
    snap = make(
        [
            Node(role="list", name="Fruit"),
            Node(role="listitem", name="Apple", parent=0, patterns=frozenset({"select"})),
            Node(role="edit", name="Password", value="secret", password=True, patterns=frozenset({"value"})),
        ]
    )
    text = snap.render()
    assert 'list "Fruit":' in text
    assert '  [1] listitem "Apple"' in text
    assert "secret" not in text and "(password)" in text


def test_long_lists_are_capped_and_find_reaches_hidden_items():
    items = [Node(role="list", name="Files")] + [Node(role="listitem", name=f"file{i}.txt", parent=0, patterns=frozenset({"select"})) for i in range(MAX_SIBLINGS + 20)]
    snap = make(items)
    text = snap.render()
    assert "file55.txt" not in text
    assert "more items here" in text
    found = snap.find("file55")
    assert found and found[0].ref is not None
    assert snap.by_ref(found[0].ref).name == "file55.txt"


def test_locator_resolves_in_a_new_snapshot():
    first = make([Node(role="button", name="Equals", automation_id="equalButton", patterns=frozenset({"invoke"}))])
    first.render()
    loc = first.locator(first.by_ref(1))
    second = make([Node(role="button", name="Plus", patterns=frozenset({"invoke"})), Node(role="button", name="Equals", automation_id="equalButton", patterns=frozenset({"invoke"}))])
    node = second.resolve(loc)
    assert node is not None and node.name == "Equals" and node.ref is not None


def test_empty_view_explains_itself():
    snap = Snapshot([], [])
    assert "no accessible elements" in snap.render()


def test_normalize_task():
    assert normalize_task("  Open   Notepad. ") == "open notepad"
