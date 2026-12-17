# Copyright 2026 skykq
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

import json
import logging
import re

import httpx

from tachypack.grammar import PlanError, lines_from_model_output
from tachypack.safety import Decision, apply_floor, judge

PLANNER_SYSTEM = (
    "你是 TachyPack 的本机规划器。把用户的任务写成命令，每行一条。"
    "不要解释，不要用 Markdown。\n"
    "只能使用这些行：\n"
    "click X Y\n"
    "double X Y\n"
    "right X Y\n"
    "move X Y\n"
    "drag X1 Y1 X2 Y2\n"
    "scroll DX DY\n"
    "type 文字\n"
    "press 组合键\n"
    "wait 毫秒\n"
    "screenshot\n"
    "done 一句话结果\n"
    "坐标是像素。看不清目标就只输出：done 需要更具体的目标或坐标\n"
    "不要输出 shell、命令行或网址。"
)

DECISION_SYSTEM = (
    "判断这一条电脑操作是否有明显风险，例如关闭程序、删除、支付、密码、发送、系统快捷键。"
    "只输出 JSON：{\"risky\": true或false, \"reason\": \"简短原因\"}"
)


def chat_url(base: str) -> str:
    cleaned = base.rstrip("/")
    if cleaned.endswith("/chat/completions"):
        return cleaned
    if cleaned.endswith("/v1"):
        return cleaned + "/chat/completions"
    return cleaned + "/v1/chat/completions"


def decision_from_text(text: str) -> Decision | None:
    match = re.search(r"\{[\s\S]*\}", text)
    if match is None:
        return None
    try:
        data = json.loads(match.group(0))
    except json.JSONDecodeError:
        return None
    if not isinstance(data, dict) or "risky" not in data:
        return None
    return Decision(False, bool(data.get("risky")), str(data.get("reason") or "")[:200])


async def complete(base: str, key: str, model: str, system: str, user: str, timeout: float) -> str:
    if not key:
        raise PlanError("模型地址已填，但没有 API key。")
    async with httpx.AsyncClient(timeout=timeout) as client:
        response = await client.post(
            chat_url(base),
            headers={"Authorization": f"Bearer {key}"},
            json={
                "model": model,
                "temperature": 0,
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
            },
        )
        response.raise_for_status()
        payload = response.json()
    try:
        return str(payload["choices"][0]["message"]["content"])
    except (KeyError, IndexError, TypeError) as exc:
        raise PlanError("模型没有返回文本。") from exc


class ModelPlanner:
    def __init__(self, settings) -> None:
        self.settings = settings

    async def __call__(self, text: str) -> list[str]:
        try:
            raw = await complete(
                self.settings.planner_base_url,
                self.settings.planner_api_key,
                self.settings.planner_model,
                PLANNER_SYSTEM,
                text,
                60,
            )
        except PlanError:
            raise
        except Exception as exc:
            raise PlanError("规划模型没有答上来。") from exc
        return lines_from_model_output(raw)


class Decider:
    def __init__(self, settings) -> None:
        self.settings = settings

    async def decide(self, action) -> Decision:
        base = judge(action)
        if base.hard_block or not (self.settings.decision_base_url and self.settings.decision_model):
            return base
        try:
            raw = await complete(
                self.settings.decision_base_url,
                self.settings.decision_api_key or self.settings.planner_api_key,
                self.settings.decision_model,
                DECISION_SYSTEM,
                action.source,
                20,
            )
            extra = decision_from_text(raw)
        except Exception:
            logging.warning("决策模型没有答上来，改用本机规则")
            return base
        return apply_floor(base, extra)


def build_planner(settings):
    if settings.planner_base_url and settings.planner_model:
        return ModelPlanner(settings)
    return None


def build_decider(settings) -> Decider:
    return Decider(settings)
