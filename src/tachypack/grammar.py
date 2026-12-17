# Copyright 2026 skykq
# SPDX-License-Identifier: Apache-2.0

"""Direct command lines. A sentence that does not match is left for the planner."""

from __future__ import annotations

import re
from dataclasses import dataclass

MODIFIERS = ("ctrl", "alt", "shift", "meta")
NAMED_KEYS = {
    "enter",
    "tab",
    "esc",
    "space",
    "backspace",
    "delete",
    "up",
    "down",
    "left",
    "right",
    "home",
    "end",
    "pageup",
    "pagedown",
    "insert",
}
KEY_ALIASES = {
    "control": "ctrl",
    "ctl": "ctrl",
    "option": "alt",
    "opt": "alt",
    "cmd": "meta",
    "command": "meta",
    "win": "meta",
    "super": "meta",
    "escape": "esc",
    "return": "enter",
    "del": "delete",
    "pgup": "pageup",
    "pgdn": "pagedown",
}
HEADS = {
    "click": "click",
    "double": "double",
    "right": "right",
    "move": "move",
    "drag": "drag",
    "scroll": "scroll",
    "type": "type",
    "press": "press",
    "wait": "wait",
    "screenshot": "screenshot",
    "done": "done",
    "点击": "click",
    "双击": "double",
    "右键": "right",
    "移动": "move",
    "拖拽": "drag",
    "滚动": "scroll",
    "输入": "type",
    "按键": "press",
    "等待": "wait",
    "截图": "screenshot",
    "完成": "done",
}


class PlanError(Exception):
    pass


@dataclass(frozen=True)
class Action:
    op: str
    source: str
    x: int = 0
    y: int = 0
    x2: int = 0
    y2: int = 0
    dx: int = 0
    dy: int = 0
    text: str = ""
    key: str = ""
    ms: int = 0
    clicks: int = 1
    button: str = "left"


def _allowed_key(part: str) -> bool:
    if part in MODIFIERS or part in NAMED_KEYS:
        return True
    if len(part) == 1 and (part.isalpha() or part.isdigit()):
        return True
    if re.fullmatch(r"f([1-9]|1[0-2])", part):
        return True
    return False


def normalize_key(combo: str) -> str | None:
    parts = [item.strip().lower() for item in combo.split("+") if item.strip()]
    if not parts or len(parts) > 4:
        return None
    normalized = []
    for part in parts:
        part = KEY_ALIASES.get(part, part)
        if not _allowed_key(part):
            return None
        normalized.append(part)
    if len(set(normalized)) != len(normalized):
        return None
    modifiers = [part for part in normalized if part in MODIFIERS]
    keys = [part for part in normalized if part not in MODIFIERS]
    if len(keys) != 1:
        return None
    order = {name: index for index, name in enumerate(MODIFIERS)}
    modifiers.sort(key=lambda item: order[item])
    return "+".join(modifiers + keys)


def _int_token(token: str, low: int, high: int) -> int | None:
    if not re.fullmatch(r"-?\d+", token):
        return None
    value = int(token)
    if value < low or value > high:
        return None
    return value


def _rest(raw: str) -> str:
    space = raw.find(" ")
    if space < 0:
        return ""
    return raw[space + 1 :].strip()


def parse_line(line: str) -> Action | None:
    raw = line.strip()
    if not raw or raw.startswith("/") or raw.startswith("@") or "\x00" in raw:
        return None
    parts = raw.split()
    head = HEADS.get(parts[0])
    if head is None:
        head = HEADS.get(parts[0].lower())
    if head is None:
        return None

    if head == "screenshot":
        return Action("screenshot", raw) if len(parts) == 1 else None
    if head == "done":
        return Action("done", raw, text=_rest(raw)[:300])
    if head == "type":
        text = _rest(raw)
        if not text or len(text) > 500:
            return None
        return Action("type", raw, text=text)
    if head == "press":
        if len(parts) != 2:
            return None
        key = normalize_key(parts[1])
        if key is None:
            return None
        return Action("press", raw, key=key)
    if head == "wait":
        if len(parts) != 2:
            return None
        ms = _int_token(parts[1], 0, 10000)
        if ms is None:
            return None
        return Action("wait", raw, ms=ms)
    if head == "scroll":
        if len(parts) == 2:
            dy = _int_token(parts[1], -30, 30)
            if dy is None:
                return None
            return Action("scroll", raw, dy=dy)
        if len(parts) == 3:
            dx = _int_token(parts[1], -30, 30)
            dy = _int_token(parts[2], -30, 30)
            if dx is None or dy is None:
                return None
            return Action("scroll", raw, dx=dx, dy=dy)
        return None
    if head in {"click", "double", "right", "move"}:
        if len(parts) != 3:
            return None
        x = _int_token(parts[1], 0, 20000)
        y = _int_token(parts[2], 0, 20000)
        if x is None or y is None:
            return None
        if head == "move":
            return Action("move", raw, x=x, y=y)
        clicks = 2 if head == "double" else 1
        button = "right" if head == "right" else "left"
        return Action("click", raw, x=x, y=y, clicks=clicks, button=button)
    if head == "drag":
        if len(parts) != 5:
            return None
        nums = [_int_token(part, 0, 20000) for part in parts[1:]]
        if any(num is None for num in nums):
            return None
        x1, y1, x2, y2 = nums
        return Action("drag", raw, x=x1 or 0, y=y1 or 0, x2=x2 or 0, y2=y2 or 0)
    return None


def compile_grammar(text: str) -> list[Action] | None:
    lines = [line.strip() for line in text.replace("\r\n", "\n").split("\n")]
    lines = [line for line in lines if line]
    if not lines:
        return None
    actions: list[Action] = []
    for line in lines:
        action = parse_line(line)
        if action is None:
            return None
        actions.append(action)
    return actions


def lines_from_model_output(text: str) -> list[str]:
    cleaned = text.strip()
    fence = re.match(r"^```[a-zA-Z]*\n([\s\S]*?)\n?```$", cleaned)
    if fence:
        cleaned = fence.group(1).strip()
    return [line.strip() for line in cleaned.splitlines() if line.strip()]
