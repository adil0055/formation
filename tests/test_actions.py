from formation.actions import parse, parse_line, tokenize


def test_basic_commands():
    p = parse('click 12\ntype 7 "Hello world"\nselect 4 "Green"\nkey ctrl+s\ndone "saved"')
    assert [a.verb for a in p.actions] == ["click", "type", "select", "key", "done"]
    assert p.actions[0].ref == 12
    assert p.actions[1].ref == 7 and p.actions[1].text == "Hello world"
    assert p.actions[2].text == "Green"
    assert p.actions[3].word == "ctrl+s"
    assert p.actions[4].text == "saved"
    assert not p.errors


def test_refs_in_brackets_and_aliases():
    a = parse_line("press [12]")
    assert a is None or a.verb == "key"
    assert parse_line("tap [12]").ref == 12
    assert parse_line("click #5").ref == 5
    assert parse_line("invoke e9").ref == 9
    assert parse_line("open notepad").verb == "launch"
    assert parse_line("open notepad").text == "notepad"


def test_escapes_and_newlines():
    a = parse_line('type 3 "line one\\nline \\"two\\""')
    assert a.text == 'line one\nline "two"'


def test_unquoted_text_takes_rest_of_line():
    assert parse_line("say all good here").text == "all good here"


def test_thoughts_lists_and_fences():
    p = parse("```\n# first the name\n1. type 1 \"Ada\"\n- click 2\n```")
    assert p.thoughts == ["first the name"]
    assert [a.verb for a in p.actions] == ["type", "click"]


def test_errors_are_reported_not_raised():
    p = parse("click\nfly away\nclick 3")
    assert len(p.errors) == 2
    assert [a.verb for a in p.actions] == ["click"]


def test_terminal_stops_parsing():
    p = parse('done "ok"\nclick 3')
    assert [a.verb for a in p.actions] == ["done"]


def test_scroll_and_wait_defaults():
    s = parse_line("scroll 4")
    assert s.word == "down" and s.number == 3
    s = parse_line("scroll 4 up 7")
    assert s.word == "up" and s.number == 7
    assert parse_line("wait 999999").number == 5000
    assert parse_line("wait").number == 500


def test_click_at_and_keys():
    a = parse_line("click_at 120 340")
    assert (a.x, a.y) == (120, 340)
    assert parse_line("key ctrl + shift + t").word == "ctrl+shift+t"


def test_tokenize_smart_quotes():
    assert tokenize("type 2 “hello there”") == [("type", False), ("2", False), ("hello there", True)]


def test_describe_roundtrip():
    a = parse_line('append 4 "x"')
    assert a.describe() == 'append 4 "x"'
