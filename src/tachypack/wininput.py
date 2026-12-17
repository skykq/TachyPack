# Copyright 2026 skykq
# SPDX-License-Identifier: Apache-2.0

"""Windows mouse and keyboard via SendInput. Nothing runs at import time."""

from __future__ import annotations

import ctypes
import sys
import time

from tachypack.grammar import Action

INPUT_MOUSE = 0
INPUT_KEYBOARD = 1
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004
MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_MIDDLEDOWN = 0x0020
MOUSEEVENTF_MIDDLEUP = 0x0040
MOUSEEVENTF_WHEEL = 0x0800
MOUSEEVENTF_HWHEEL = 0x1000
MOUSEEVENTF_ABSOLUTE = 0x8000
MOUSEEVENTF_VIRTUALDESK = 0x4000

ULONG_PTR = ctypes.c_size_t


class MOUSEINPUT(ctypes.Structure):
    _fields_ = (
        ("dx", ctypes.c_long),
        ("dy", ctypes.c_long),
        ("mouseData", ctypes.c_ulong),
        ("dwFlags", ctypes.c_ulong),
        ("time", ctypes.c_ulong),
        ("dwExtraInfo", ULONG_PTR),
    )


class KEYBDINPUT(ctypes.Structure):
    _fields_ = (
        ("wVk", ctypes.c_ushort),
        ("wScan", ctypes.c_ushort),
        ("dwFlags", ctypes.c_ulong),
        ("time", ctypes.c_ulong),
        ("dwExtraInfo", ULONG_PTR),
    )


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = (
        ("uMsg", ctypes.c_ulong),
        ("wParamL", ctypes.c_ushort),
        ("wParamH", ctypes.c_ushort),
    )


class INPUT(ctypes.Structure):
    class _U(ctypes.Union):
        _fields_ = (("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT))

    _anonymous_ = ("u",)
    _fields_ = (("type", ctypes.c_ulong), ("u", _U))


def to_absolute(x: int, y: int, origin_x: int, origin_y: int, width: int, height: int) -> tuple[int, int]:
    if width <= 1 or height <= 1:
        raise ValueError("屏幕尺寸无效")
    ax = int(round((x - origin_x) * 65535 / (width - 1)))
    ay = int(round((y - origin_y) * 65535 / (height - 1)))
    return max(0, min(65535, ax)), max(0, min(65535, ay))


def _vk(name: str) -> int:
    named = {
        "enter": 0x0D,
        "tab": 0x09,
        "esc": 0x1B,
        "space": 0x20,
        "backspace": 0x08,
        "delete": 0x2E,
        "up": 0x26,
        "down": 0x28,
        "left": 0x25,
        "right": 0x27,
        "home": 0x24,
        "end": 0x23,
        "pageup": 0x21,
        "pagedown": 0x22,
        "insert": 0x2D,
        "ctrl": 0x11,
        "alt": 0x12,
        "shift": 0x10,
        "meta": 0x5B,
    }
    if name in named:
        return named[name]
    if len(name) == 1 and name.isalpha():
        return ord(name.upper())
    if len(name) == 1 and name.isdigit():
        return ord(name)
    if name.startswith("f") and name[1:].isdigit():
        number = int(name[1:])
        if 1 <= number <= 12:
            return 0x6F + number
    raise ValueError(f"不认识的按键 {name}")


def _send(inputs: list[INPUT]) -> None:
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    bundle = (INPUT * len(inputs))(*inputs)
    sent = user32.SendInput(len(inputs), ctypes.byref(bundle), ctypes.sizeof(INPUT))
    if sent != len(inputs):
        raise OSError(ctypes.get_last_error(), "SendInput 没有全部送出")


def _mouse(flags: int, x: int = 0, y: int = 0, data: int = 0) -> INPUT:
    item = INPUT(type=INPUT_MOUSE)
    item.mi = MOUSEINPUT(dx=x, dy=y, mouseData=ctypes.c_ulong(data & 0xFFFFFFFF).value, dwFlags=flags, time=0, dwExtraInfo=0)
    return item


def _key(vk: int, flags: int) -> INPUT:
    item = INPUT(type=INPUT_KEYBOARD)
    item.ki = KEYBDINPUT(wVk=vk, wScan=0, dwFlags=flags, time=0, dwExtraInfo=0)
    return item


def _unicode(unit: int, flags: int) -> INPUT:
    item = INPUT(type=INPUT_KEYBOARD)
    item.ki = KEYBDINPUT(wVk=0, wScan=unit, dwFlags=flags, time=0, dwExtraInfo=0)
    return item


def _move(x: int, y: int) -> None:
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    origin_x = user32.GetSystemMetrics(76)
    origin_y = user32.GetSystemMetrics(77)
    width = user32.GetSystemMetrics(78)
    height = user32.GetSystemMetrics(79)
    ax, ay = to_absolute(x, y, origin_x, origin_y, width, height)
    flags = MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK
    _send([_mouse(flags, ax, ay)])


def perform(action: Action) -> str:
    if sys.platform != "win32":
        raise RuntimeError("这不是 Windows")
    if action.op == "move":
        _move(action.x, action.y)
        return f"已移动到 ({action.x}, {action.y})"
    if action.op == "click":
        _move(action.x, action.y)
        if action.button == "right":
            down, up = MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP
        else:
            down, up = MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP
        for _ in range(max(1, action.clicks)):
            _send([_mouse(down)])
            time.sleep(0.02)
            _send([_mouse(up)])
            time.sleep(0.02)
        label = "右键" if action.button == "right" else "点击"
        return f"已{label} ({action.x}, {action.y})"
    if action.op == "drag":
        _move(action.x, action.y)
        _send([_mouse(MOUSEEVENTF_LEFTDOWN)])
        time.sleep(0.02)
        _move(action.x2, action.y2)
        _send([_mouse(MOUSEEVENTF_LEFTUP)])
        return f"已拖拽到 ({action.x2}, {action.y2})"
    if action.op == "scroll":
        if action.dy:
            _send([_mouse(MOUSEEVENTF_WHEEL, data=action.dy * 120)])
        if action.dx:
            _send([_mouse(MOUSEEVENTF_HWHEEL, data=action.dx * 120)])
        return f"已滚动 ({action.dx}, {action.dy})"
    if action.op == "type":
        units = [int.from_bytes(action.text.encode("utf-16-le")[i : i + 2], "little") for i in range(0, len(action.text.encode("utf-16-le")), 2)]
        inputs: list[INPUT] = []
        for unit in units:
            inputs.append(_unicode(unit, KEYEVENTF_UNICODE))
            inputs.append(_unicode(unit, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP))
        _send(inputs)
        return f"已输入 {len(action.text)} 个字符"
    if action.op == "press":
        parts = action.key.split("+")
        codes = [_vk(part) for part in parts]
        _send([_key(code, 0) for code in codes] + [_key(code, KEYEVENTF_KEYUP) for code in reversed(codes)])
        return f"已按下 {action.key}"
    raise RuntimeError(f"不支持的动作 {action.op}")
