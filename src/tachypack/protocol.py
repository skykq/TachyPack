# Copyright 2026 skykq
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

from dataclasses import dataclass, field

PROTOCOL = "tachypack.tunnel/1"


@dataclass
class Inbound:
    channel: str
    user_id: str
    user_name: str
    chat_id: str
    message_id: str
    text: str
    scene: str = ""
    reply_url: str = ""


@dataclass
class ExecContext:
    task_id: str
    index: int
    data_dir: str


@dataclass
class Outcome:
    status_code: int
    reply: str
    task: dict | None = None
    try_dispatch: bool = False
    send_step: bool = False
    step_allow: bool = False
    send_cancel: bool = False
    extra: dict = field(default_factory=dict)
