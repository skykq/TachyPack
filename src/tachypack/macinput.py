# Copyright 2026 skykq
# SPDX-License-Identifier: Apache-2.0

"""macOS input. Clicks need pyobjc. Keystrokes go through System Events as data, not as script text."""

from __future__ import annotations

import subprocess
import sys

from tachypack.grammar import Action

LETTER_CODES = {
    "a": 0, "s": 1, "d": 2, "f": 3, "h": 4, "g": 5, "z": 6, "x": 7, "c": 8, "v": 9,
    "b": 11, "q": 12, "w": 13, "e": 14, "r": 15, "y": 16, "t": 17,
    "o": 31, "u": 32, "i": 34, "p": 35, "l": 37, "j": 38, "k": 40, "n": 45, "m": 46,
}
DIGIT_CODES = {"1": 18, "2": 19, "3": 20, "4": 21, "5": 23, "6": 22, "7": 26, "8": 28, "9": 25, "0": 29}
NAMED_CODES = {
    "enter": 36, "tab": 48, "esc": 53, "space": 49, "delete": 117, "backspace": 51,
    "up": 126, "down": 125, "left": 123, "right": 124, "home": 115, "end": 119,
    "pageup": 116, "pagedown": 121,
    "f1": 122, "f2": 120, "f3": 99, "f4": 118, "f5": 96, "f6": 97, "f7": 98,
    "f8": 100, "f9": 101, "f10": 109, "f11": 103, "f12": 111,
}
MODIFIER_WORDS = {"ctrl": "control down", "alt": "option down", "shift": "shift down", "meta": "command down"}


def _code(name: str) -> int:
    if name in NAMED_CODES:
        return NAMED_CODES[name]
    if name in LETTER_CODES:
        return LETTER_CODES[name]
    if name in DIGIT_CODES:
        return DIGIT_CODES[name]
    raise ValueError(f"macOS 上还没有这个按键的键码：{name}")


def _run(script: str, *args: str) -> None:
    completed = subprocess.run(
        ["osascript", "-e", script, *args],
        check=False,
        capture_output=True,
        text=True,
        timeout=30,
    )
    if completed.returncode != 0:
        detail = (completed.stderr or "").strip() or "osascript 失败"
        raise RuntimeError(detail)


def _quartz():
    try:
        import Quartz
    except ImportError as exc:
        raise RuntimeError(
            "macOS 点击需要 pip install pyobjc-framework-Quartz，并在系统设置里允许辅助功能。"
        ) from exc
    return Quartz


def _post_mouse(x: int, y: int, event_type: int, button: int) -> None:
    quartz = _quartz()
    event = quartz.CGEventCreateMouseEvent(None, event_type, quartz.CGPointMake(x, y), button)
    quartz.CGEventPost(quartz.kCGHIDEventTap, event)


def perform(action: Action) -> str:
    if sys.platform != "darwin":
        raise RuntimeError("这不是 macOS")
    if action.op == "move":
        quartz = _quartz()
        _post_mouse(action.x, action.y, quartz.kCGEventMouseMoved, quartz.kCGMouseButtonLeft)
        return f"已移动到 ({action.x}, {action.y})"
    if action.op == "click":
        quartz = _quartz()
        if action.button == "right":
            down, up, button = quartz.kCGEventRightMouseDown, quartz.kCGEventRightMouseUp, quartz.kCGMouseButtonRight
        else:
            down, up, button = quartz.kCGEventLeftMouseDown, quartz.kCGEventLeftMouseUp, quartz.kCGMouseButtonLeft
        for _ in range(max(1, action.clicks)):
            _post_mouse(action.x, action.y, down, button)
            _post_mouse(action.x, action.y, up, button)
        label = "右键" if action.button == "right" else "点击"
        return f"已{label} ({action.x}, {action.y})"
    if action.op == "drag":
        quartz = _quartz()
        button = quartz.kCGMouseButtonLeft
        _post_mouse(action.x, action.y, quartz.kCGEventLeftMouseDown, button)
        _post_mouse(action.x2, action.y2, quartz.kCGEventLeftMouseDragged, button)
        _post_mouse(action.x2, action.y2, quartz.kCGEventLeftMouseUp, button)
        return f"已拖拽到 ({action.x2}, {action.y2})"
    if action.op == "scroll":
        quartz = _quartz()
        event = quartz.CGEventCreateScrollWheelEvent(None, quartz.kCGScrollEventUnitLine, 2, action.dy, action.dx)
        quartz.CGEventPost(quartz.kCGHIDEventTap, event)
        return f"已滚动 ({action.dx}, {action.dy})"
    if action.op == "type":
        _run(
            'on run argv\ntell application "System Events" to keystroke (item 1 of argv)\nend run',
            action.text,
        )
        return f"已输入 {len(action.text)} 个字符"
    if action.op == "press":
        parts = action.key.split("+")
        modifiers = [MODIFIER_WORDS[part] for part in parts if part in MODIFIER_WORDS]
        code = _code(parts[-1])
        using = " using {" + ", ".join(modifiers) + "}" if modifiers else ""
        _run(f'tell application "System Events" to key code {int(code)}{using}')
        return f"已按下 {action.key}"
    raise RuntimeError(f"不支持的动作 {action.op}")
