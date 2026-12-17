# Copyright 2026 skykq
# SPDX-License-Identifier: Apache-2.0

from tachypack.grammar import parse_line
from tachypack.planner import chat_url, decision_from_text
from tachypack.safety import apply_floor, judge


def test_hard_block_and_risky_keys():
    blocked = judge(parse_line("press ctrl+alt+delete"))
    assert blocked.hard_block
    risky = judge(parse_line("按键 alt+f4"))
    assert risky.risky and not risky.hard_block
    assert judge(parse_line("点击 1 1")).risky is False


def test_sensitive_typing_needs_another_look():
    decision = judge(parse_line("输入 这是密码"))
    assert decision.risky
    assert judge(parse_line("type hello")).risky is False


def test_model_cannot_clear_a_local_block():
    base = judge(parse_line("press alt+f4"))
    extra = decision_from_text('{"risky": false, "reason": "没事"}')
    mixed = apply_floor(base, extra)
    assert mixed.risky
    upgraded = apply_floor(judge(parse_line("click 1 1")), decision_from_text('{"risky": true, "reason": "像是支付"}'))
    assert upgraded.risky
    assert "支付" in upgraded.reason


def test_chat_url_joins_openai_style_paths():
    assert chat_url("http://127.0.0.1:8000") == "http://127.0.0.1:8000/v1/chat/completions"
    assert chat_url("http://127.0.0.1:8000/v1") == "http://127.0.0.1:8000/v1/chat/completions"
    assert chat_url("http://127.0.0.1:8000/v1/chat/completions") == "http://127.0.0.1:8000/v1/chat/completions"
