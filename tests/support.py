# Copyright 2026 skykq
# SPDX-License-Identifier: Apache-2.0

from pathlib import Path

from tachypack.config import AgentCred, AllowRule, Settings


def make_settings(tmp_path, **changes) -> Settings:
    settings = Settings(
        host="127.0.0.1",
        port=8787,
        public_base_url="http://127.0.0.1:8787",
        owner_token="owner-token",
        webhook_secret="whsec",
        agents=[AgentCred("this-pc", "agent-token")],
        allow=[AllowRule("webhook", "owner")],
        data_dir=Path(tmp_path) / "data",
        requester_may_approve=True,
        max_actions=30,
        step_timeout_seconds=300,
    )
    for key, value in changes.items():
        setattr(settings, key, value)
    return settings
