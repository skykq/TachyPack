# Copyright 2026 skykq
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations


def pending_text(task_id: str, agent: str) -> str:
    return (
        f"已收到。任务 {task_id} 在批准前不会送到电脑 {agent}。\n"
        f"回复 /批准 {task_id} 才会执行。"
    )


def approved_text(task_id: str, agent: str, *, already: bool) -> str:
    head = "已经批准过。" if already else "已批准。"
    return (
        f"{head}任务 {task_id} 目标是 {agent}。\n"
        "电脑在线会马上开始。不在线的话，连上后会执行这一次。\n"
        f"不想再执行就回复 /取消 {task_id}。\n"
        "已经开始后如果断线，不会自动再跑一遍。"
    )


def denied_text(channel: str, user_id: str) -> str:
    return f"不在允许名单里：{channel} / {user_id}。把这对身份写进 allow 再发。"


def help_text() -> str:
    return (
        "命令：/批准 /拒绝 /继续 /取消 /状态 /设备 /帮助。\n"
        "直接指令示例：点击 100 200、输入 你好、按键 enter、截图、滚动 -3。\n"
        "多步就换行，每行一条。其他句子交给本机规划模型，需要自己配置模型地址。"
    )


def agents_text(rows: list[tuple[str, str]]) -> str:
    if not rows:
        return "还没有登记电脑。"
    lines = ["已登记的电脑："]
    for name, state in rows:
        lines.append(f"- {name} {state}")
    return "\n".join(lines)


def status_text(task: dict) -> str:
    summary = task.get("summary") or ""
    extra = f"\n{summary}" if summary else ""
    return f"{task['id']} {task['status']} → {task['target_agent']}{extra}"


def step_text(task_id: str) -> str:
    return f"已同意继续 {task_id} 的下一步。"


def rejected_text(task_id: str, status: str) -> str:
    return f"任务 {task_id} 已停止（{status}）。"


def missing_task_text(task_id: str) -> str:
    return f"没有这个任务：{task_id}"


def not_approver_text() -> str:
    return "你不能批准这个任务。"


def wrong_state_text(task_id: str, status: str) -> str:
    return f"任务 {task_id} 现在是 {status}，这条命令用不上。"


def started_text(task_id: str, agent: str, mode: str) -> str:
    mode_text = "干跑，不会真的移动鼠标" if mode == "dry-run" else "真机操作"
    return f"任务 {task_id} 开始在 {agent} 上执行（{mode_text}）。"


def disconnected_text(task_id: str) -> str:
    return f"任务 {task_id} 因电脑连接中断而停止，不会自动重试。"


def step_needed_text(task_id: str, index: int, line: str, reason: str) -> str:
    return (
        f"任务 {task_id} 停在第 {index + 1} 步，还没执行：{line}\n"
        f"原因：{reason}\n"
        f"回复 /继续 {task_id} 才执行这一步，回复 /取消 {task_id} 就停。"
    )


def offline_fail_text(task_id: str) -> str:
    return f"任务 {task_id} 送到电脑时连接已经没了，已停止，不会自动重试。"
