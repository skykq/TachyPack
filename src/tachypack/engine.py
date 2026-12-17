# Copyright 2026 skykq
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

from pathlib import Path

from tachypack.grammar import Action, PlanError, compile_grammar, parse_line
from tachypack.protocol import ExecContext


class Report:
    def __init__(self, status: str, summary: str) -> None:
        self.status = status
        self.summary = summary


def _summary(lines: list[str], tail: str) -> str:
    body = "\n".join(lines)
    if body:
        return body + "\n" + tail
    return tail


async def compile_actions(text: str, planner, max_actions: int) -> list[Action]:
    found = compile_grammar(text)
    if found is not None:
        if len(found) > max_actions:
            raise PlanError(f"一次最多 {max_actions} 步。")
        return found
    if planner is None:
        raise PlanError("这句话不是直接指令，也没有配置规划模型。直接指令例如：点击 100 200")
    lines = await planner(text)
    if not isinstance(lines, list):
        raise PlanError("规划结果不是命令列表。")
    if len(lines) > max_actions:
        raise PlanError(f"规划结果超过 {max_actions} 步。")
    actions: list[Action] = []
    for line in lines:
        if not isinstance(line, str) or len(line) > 500:
            raise PlanError("规划结果里有一行无法执行。")
        action = parse_line(line)
        if action is None:
            raise PlanError(f"规划结果里有无法执行的一行：{line}")
        actions.append(action)
    if not actions:
        raise PlanError("规划结果是空的。")
    return actions


async def run_task(
    text: str,
    *,
    task_id: str,
    planner,
    decider,
    executor,
    approve_line,
    on_progress,
    should_stop,
    max_actions: int,
    data_dir: Path,
) -> Report:
    try:
        actions = await compile_actions(text, planner, max_actions)
    except PlanError as exc:
        return Report("failed", str(exc))
    done_lines: list[str] = []
    for index, action in enumerate(actions):
        if should_stop():
            return Report("cancelled", _summary(done_lines, "已取消，后面的步骤没有执行。"))
        decision = await decider.decide(action)
        if decision.hard_block:
            done_lines.append(f"{index + 1}. {action.source} — 已阻止：{decision.reason}")
            return Report("failed", _summary(done_lines, "停在被禁止的步骤，后面没有执行。"))
        if decision.risky:
            await on_progress(index, action, "awaiting_step", decision.reason)
            allowed = await approve_line(index, action, decision)
            if not allowed or should_stop():
                done_lines.append(f"{index + 1}. {action.source} — 未获继续，没有执行")
                return Report("cancelled", _summary(done_lines, "停在需要确认的步骤，后面没有执行。"))
        await on_progress(index, action, "running", "")
        try:
            detail = executor.perform(
                action,
                ExecContext(task_id=task_id, index=index, data_dir=str(data_dir)),
            )
        except Exception as exc:
            done_lines.append(f"{index + 1}. {action.source} — 失败：{exc}")
            return Report("failed", _summary(done_lines, "这一步失败，后面没有继续。"))
        done_lines.append(f"{index + 1}. {action.source} — {detail}")
        if action.op == "done":
            break
    tail = "干跑完成，没有移动鼠标或键盘。" if getattr(executor, "dry", False) else "执行完成。"
    return Report("succeeded", _summary(done_lines, tail))
