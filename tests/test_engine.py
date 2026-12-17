# Copyright 2026 skykq
# SPDX-License-Identifier: Apache-2.0

import asyncio
import json

import pytest

from tachypack.engine import run_task
from tachypack.executor import DryExecutor, build_executor
from tachypack.grammar import parse_line
from tachypack.safety import judge


class Rules:
    async def decide(self, action):
        return judge(action)


async def _no(index, action, decision):
    return False


async def _yes(index, action, decision):
    return True


async def _quiet(*args):
    return None


def test_dry_run_records_without_a_live_executor(tmp_path):
    executor = DryExecutor()

    report = asyncio.run(
        run_task(
            "点击 12 34\n完成 好了",
            task_id="tp_aabbccdd",
            planner=None,
            decider=Rules(),
            executor=executor,
            approve_line=_yes,
            on_progress=_quiet,
            should_stop=lambda: False,
            max_actions=10,
            data_dir=tmp_path,
        )
    )
    assert report.status == "succeeded"
    assert "干跑" in report.summary
    assert [item.op for item in executor.actions] == ["click", "done"]


def test_risky_line_does_not_run_when_the_step_is_refused(tmp_path):
    executor = DryExecutor()
    report = asyncio.run(
        run_task(
            "按键 delete",
            task_id="tp_aabbccdd",
            planner=None,
            decider=Rules(),
            executor=executor,
            approve_line=_no,
            on_progress=_quiet,
            should_stop=lambda: False,
            max_actions=10,
            data_dir=tmp_path,
        )
    )
    assert report.status == "cancelled"
    assert executor.actions == []


def test_hard_block_stops_the_rest(tmp_path):
    executor = DryExecutor()
    report = asyncio.run(
        run_task(
            "press ctrl+alt+delete\nclick 1 1",
            task_id="tp_aabbccdd",
            planner=None,
            decider=Rules(),
            executor=executor,
            approve_line=_yes,
            on_progress=_quiet,
            should_stop=lambda: False,
            max_actions=10,
            data_dir=tmp_path,
        )
    )
    assert report.status == "failed"
    assert executor.actions == []
    assert parse_line("press ctrl+alt+delete").key == "ctrl+alt+delete"


def test_live_mode_is_refused_inside_pytest():
    with pytest.raises(RuntimeError):
        build_executor("live")


def test_sentence_without_a_model_fails(tmp_path):
    report = asyncio.run(
        run_task(
            "帮我整理桌面",
            task_id="tp_aabbccdd",
            planner=None,
            decider=Rules(),
            executor=DryExecutor(),
            approve_line=_yes,
            on_progress=_quiet,
            should_stop=lambda: False,
            max_actions=10,
            data_dir=tmp_path,
        )
    )
    assert report.status == "failed"
    assert "规划模型" in report.summary


def test_model_lines_are_checked_before_use(tmp_path):
    async def planner(_text):
        return ["click 5 6", "rm -rf /"]

    report = asyncio.run(
        run_task(
            "帮我点一下",
            task_id="tp_aabbccdd",
            planner=planner,
            decider=Rules(),
            executor=DryExecutor(),
            approve_line=_yes,
            on_progress=_quiet,
            should_stop=lambda: False,
            max_actions=10,
            data_dir=tmp_path,
        )
    )
    assert report.status == "failed"
    assert "无法执行" in report.summary
