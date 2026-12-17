# Copyright 2026 skykq
# SPDX-License-Identifier: Apache-2.0

from tachypack.grammar import compile_grammar, lines_from_model_output, normalize_key, parse_line


def test_chinese_click_and_scroll():
    action = parse_line("点击 10 20")
    assert action is not None
    assert action.op == "click"
    assert (action.x, action.y) == (10, 20)
    scroll = parse_line("滚动 -3")
    assert scroll is not None and scroll.dy == -3 and scroll.dx == 0


def test_multiline_script():
    actions = compile_grammar("move 1 2\ntype 你好\npress ctrl+c\n")
    assert actions is not None
    assert [item.op for item in actions] == ["move", "type", "press"]
    assert actions[2].key == "ctrl+c"


def test_natural_language_is_not_a_script():
    assert compile_grammar("帮我打开记事本") is None
    assert parse_line("cmd /c del important") is None
    assert parse_line("powershell -enc AAAA") is None
    assert parse_line("click 1 2; calc") is None


def test_press_rejects_unknown_and_normalizes():
    assert normalize_key("Ctrl+Alt+Delete") == "ctrl+alt+delete"
    assert parse_line("按键 win+r") is not None
    assert parse_line("按键 win+r").key == "meta+r"
    assert parse_line("press notakey") is None
    assert parse_line("press ctrl") is None


def test_model_fence_is_stripped():
    text = "```text\nclick 3 4\ndone 好了\n```"
    assert lines_from_model_output(text) == ["click 3 4", "done 好了"]
