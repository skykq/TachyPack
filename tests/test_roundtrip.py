# Copyright 2026 skykq
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

import asyncio
import json
import socket
import threading
import time
import urllib.request
from contextlib import contextmanager

import pytest
import uvicorn

from tachypack.agent import StopFlag, run_session
from tachypack.gateway import create_app

from support import make_settings


@contextmanager
def _no_signals():
    yield


def _port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _get(url: str, token: str | None = None):
    headers = {}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(request, timeout=5) as response:
        return json.loads(response.read().decode("utf-8"))


def _post(url: str, payload: dict, token: str):
    data = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=data,
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=5) as response:
        return json.loads(response.read().decode("utf-8"))


def _wait_until(predicate, timeout=8):
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        try:
            if predicate():
                return
        except Exception as exc:
            last = exc
        time.sleep(0.05)
    raise AssertionError(last or "timed out")


@pytest.mark.parametrize("text,expect", [("点击 12 34", "succeeded"), ("按键 delete", "cancelled")])
def test_reverse_connection_runs_only_after_approval(tmp_path, text, expect):
    port = _port()
    settings = make_settings(tmp_path)
    settings.port = port
    settings.public_base_url = f"http://127.0.0.1:{port}"
    settings.agent_name = "this-pc"
    settings.agent_token = "agent-token"
    settings.agent_gateway_url = f"ws://127.0.0.1:{port}/v1/agent/ws"
    settings.agent_mode = "dry-run"
    settings.step_timeout_seconds = 1
    app = create_app(settings)
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
    server = uvicorn.Server(config)
    server.capture_signals = _no_signals
    thread = threading.Thread(target=lambda: asyncio.run(server.serve()), daemon=True)
    thread.start()
    holder: dict = {}

    async def once():
        last = None
        for _ in range(40):
            try:
                await run_session(settings, stop=StopFlag(), current={}, max_tasks=1)
                return
            except Exception as exc:
                last = exc
                await asyncio.sleep(0.1)
        raise AssertionError(last)

    def agent():
        try:
            asyncio.run(once())
        except Exception as exc:
            holder["error"] = exc

    try:
        _wait_until(lambda: _get(f"http://127.0.0.1:{port}/health")["ok"])
        agent_thread = threading.Thread(target=agent, daemon=True)
        agent_thread.start()
        _wait_until(lambda: any(item["online"] for item in _get(f"http://127.0.0.1:{port}/v1/agents", "owner-token")))
        created = _post(
            f"http://127.0.0.1:{port}/v1/channels/webhook",
            {"user_id": "owner", "text": text},
            "whsec",
        )
        task_id = created["task"]["id"]
        assert created["task"]["status"] == "pending_approval"
        _post(f"http://127.0.0.1:{port}/v1/tasks/{task_id}/approve", {}, "owner-token")
        agent_thread.join(15)
        assert "error" not in holder, holder.get("error")
        assert not agent_thread.is_alive()
        task = _get(f"http://127.0.0.1:{port}/v1/tasks/{task_id}", "owner-token")
        assert task["status"] == expect
        if expect == "succeeded":
            assert "干跑" in task["summary"]
        else:
            assert "没有执行" in task["summary"]
    finally:
        server.should_exit = True
        thread.join(5)
