# Copyright 2026 skykq
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

import os
import sys
from pathlib import Path

from tachypack.grammar import Action
from tachypack.protocol import ExecContext


class DryExecutor:
    dry = True

    def __init__(self) -> None:
        self.actions: list[Action] = []

    def perform(self, action: Action, ctx: ExecContext) -> str:
        self.actions.append(action)
        if action.op == "done":
            return action.text or "结束"
        return "已记录（干跑）"


class LiveExecutor:
    dry = False

    def perform(self, action: Action, ctx: ExecContext) -> str:
        if os.environ.get("PYTEST_CURRENT_TEST"):
            raise RuntimeError("测试里不允许真机操作")
        if action.op == "done":
            return action.text or "结束"
        if action.op == "wait":
            import time

            time.sleep(action.ms / 1000)
            return f"已等待 {action.ms} 毫秒"
        if action.op == "screenshot":
            return save_screenshot(ctx)
        if sys.platform == "win32":
            from tachypack.wininput import perform as win_perform

            return win_perform(action)
        if sys.platform == "darwin":
            from tachypack.macinput import perform as mac_perform

            return mac_perform(action)
        raise RuntimeError("目前只支持 Windows 和 macOS。")


def save_screenshot(ctx: ExecContext) -> str:
    if not _safe_id(ctx.task_id) or ctx.index < 0 or ctx.index > 100:
        raise RuntimeError("截图路径被拒绝")
    try:
        import mss
    except ImportError as exc:
        raise RuntimeError('截图需要安装可选依赖：pip install "tachypack[live]"') from exc
    folder = Path(ctx.data_dir) / "screenshots"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{ctx.task_id}-{ctx.index}.png"
    with mss.mss() as grabber:
        shot = grabber.grab(grabber.monitors[0])
        mss.tools.to_png(shot.rgb, shot.size, output=str(path))
    return f"截图留在本机 {path}"


def _safe_id(task_id: str) -> bool:
    import re

    return re.fullmatch(r"tp_[0-9a-f]{8}", task_id) is not None


def build_executor(mode: str):
    if mode == "dry-run":
        return DryExecutor()
    if os.environ.get("PYTEST_CURRENT_TEST"):
        raise RuntimeError("测试里不允许 live 模式")
    if mode == "live":
        return LiveExecutor()
    raise RuntimeError("mode 只能是 dry-run 或 live")
