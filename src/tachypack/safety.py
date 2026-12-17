# Copyright 2026 skykq
# SPDX-License-Identifier: Apache-2.0

"""Local risk rules. A model may add risk. It cannot clear a local block."""

from __future__ import annotations

import re
from dataclasses import dataclass

from tachypack.grammar import Action

HARD_KEYS = {"ctrl+alt+delete"}
RISKY_KEYS = {
    "alt+f4",
    "meta+q",
    "meta+r",
    "ctrl+w",
    "meta+w",
    "delete",
}
RISKY_TEXT = re.compile(
    r"密码|支付|付款|转账|验证码|私钥|助记词|删除所有|格式化|"
    r"password|passwd|secret|private key|api[-_ ]?key|"
    r"\brm\s+-rf\b|\bshutdown\b|\bformat\s+[a-zA-Z]:|\bdel\s+/[fq]",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Decision:
    hard_block: bool
    risky: bool
    reason: str


def judge(action: Action) -> Decision:
    if action.op == "press":
        if action.key in HARD_KEYS:
            return Decision(True, True, "这个组合键被禁止")
        if action.key in RISKY_KEYS or action.key.endswith("+delete"):
            return Decision(False, True, "这个按键可能关闭程序、删除内容或打开系统功能")
    if action.op == "type" and (RISKY_TEXT.search(action.text) or len(action.text) > 200):
        return Decision(False, True, "这段输入需要再确认一次")
    return Decision(False, False, "")


def apply_floor(base: Decision, extra: Decision | None) -> Decision:
    if base.hard_block or extra is None:
        return base
    if base.risky or extra.risky:
        reason = base.reason or extra.reason or "决策模型认为有风险"
        return Decision(False, True, reason)
    return base
