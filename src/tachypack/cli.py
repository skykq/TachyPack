# Copyright 2026 skykq
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from tachypack.config import ConfigError, init_files, prepare_settings


def main(argv: list[str] | None = None) -> None:
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8")
            sys.stderr.reconfigure(encoding="utf-8")
        except Exception:
            pass
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    parser = argparse.ArgumentParser(prog="tachypack", description="发一条消息，批准之后才在你自己的电脑上执行。")
    parser.add_argument("--config", default="tachypack.yaml")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init", help="生成 .env 和 tachypack.yaml")
    sub.add_parser("gateway", help="启动云端网关")
    agent = sub.add_parser("agent", help="启动本机代理")
    agent.add_argument("--live", action="store_true", help="真的移动鼠标和键盘")
    agent.add_argument("--dry-run", action="store_true", help="只记录动作")
    send = sub.add_parser("send", help="发一条任务，等待批准")
    send.add_argument("text")
    run = sub.add_parser("run", help="本机主人：发送并批准")
    run.add_argument("text")
    for name in ("approve", "reject", "cancel", "status"):
        item = sub.add_parser(name)
        item.add_argument("task_id")
    sub.add_parser("agents")
    args = parser.parse_args(argv)
    try:
        code = _dispatch(args)
    except ConfigError as exc:
        print(str(exc), file=sys.stderr)
        code = 2
    raise SystemExit(code)


def _dispatch(args) -> int:
    if args.cmd == "init":
        root = Path(args.config).resolve().parent
        for note in init_files(root):
            print(note)
        print("接下来开两个窗口：tachypack gateway，以及 tachypack agent。")
        return 0
    settings = prepare_settings(Path(args.config))
    if args.cmd == "gateway":
        return _gateway(settings)
    if args.cmd == "agent":
        if args.live:
            settings.agent_mode = "live"
        if args.dry_run:
            settings.agent_mode = "dry-run"
        return _agent(settings)
    if args.cmd == "send":
        return _send(settings, args.text)
    if args.cmd == "run":
        return _run(settings, args.text)
    if args.cmd == "agents":
        status, payload = _api(settings, "GET", "/v1/agents")
        _print_payload(status, payload)
        return 0 if status < 400 else 1
    status, payload = _api(settings, "POST" if args.cmd != "status" else "GET", _task_path(args.cmd, args.task_id))
    _print_payload(status, payload)
    return 0 if status < 400 else 1


def _gateway(settings) -> int:
    import uvicorn

    from tachypack.gateway import create_app

    settings.ensure_gateway()
    if settings.host in {"0.0.0.0", "::"}:
        print("网关监听所有网卡。请在前面加 HTTPS，不要把没有 TLS 的端口直接暴露到公网。")
    print(f"控制台：{settings.public_base_url}/")
    print("代理从电脑里向外连接，电脑上不需要开入站端口。")
    uvicorn.run(create_app(settings), host=settings.host, port=settings.port, log_level="info")
    return 0


def _agent(settings) -> int:
    from tachypack.agent import agent_main

    settings.ensure_agent()
    if settings.agent_mode == "live":
        print("真机模式：批准后的任务会移动这台电脑的鼠标和键盘。")
        print("停止：这个窗口 Ctrl+C，聊天里 /取消，装了可选依赖时也可以连按两次 Esc。")
    else:
        print("干跑模式：只记录将要做的动作，不会碰鼠标和键盘。")
        print("要真的操作时，把配置里的 agent.mode 改成 live，或运行 tachypack agent --live。")
    print(f"正在连接 {settings.agent_gateway_url}")
    try:
        asyncio.run(agent_main(settings))
    except KeyboardInterrupt:
        print("已停止。")
    return 0


def _send(settings, text: str) -> int:
    settings.ensure_gateway()
    status, payload = _request(
        "POST",
        settings.public_base_url + "/v1/channels/webhook",
        {"user_id": "owner", "user_name": "owner", "text": text},
        {"Authorization": f"Bearer {settings.webhook_secret}"},
    )
    _print_payload(status, payload)
    return 0 if status < 400 else 1


def _run(settings, text: str) -> int:
    settings.ensure_gateway()
    status, agents = _api(settings, "GET", "/v1/agents")
    if status >= 400:
        _print_payload(status, agents)
        return 1
    if not any(item.get("online") for item in agents):
        print("代理不在线，没有创建任务。先在另一个窗口运行 tachypack agent。")
        return 1
    status, created = _request(
        "POST",
        settings.public_base_url + "/v1/channels/webhook",
        {"user_id": "owner", "user_name": "owner", "text": text},
        {"Authorization": f"Bearer {settings.webhook_secret}"},
    )
    if status >= 400 or not (created.get("task") or {}).get("id"):
        _print_payload(status, created)
        return 1
    task_id = created["task"]["id"]
    print(created.get("reply") or "")
    status, approved = _api(settings, "POST", f"/v1/tasks/{task_id}/approve")
    if status >= 400:
        _print_payload(status, approved)
        return 1
    print(approved.get("reply") or "")
    deadline = time.time() + 120
    last = approved.get("task") or {}
    while time.time() < deadline:
        status, last = _api(settings, "GET", f"/v1/tasks/{task_id}")
        if status < 400 and last.get("status") in {"succeeded", "failed", "cancelled", "denied"}:
            if last.get("summary"):
                print(last["summary"])
            else:
                print(last.get("status"))
            return 0 if last.get("status") == "succeeded" else 1
        time.sleep(0.4)
    print(f"还没做完。任务 {task_id} 现在是 {last.get('status', '未知')}。可以用 tachypack status {task_id} 再看。")
    return 1


def _api(settings, method: str, path: str):
    return _request(
        method,
        settings.public_base_url + path,
        None,
        {"Authorization": f"Bearer {settings.owner_token}"},
    )


def _task_path(cmd: str, task_id: str) -> str:
    if cmd == "status":
        return f"/v1/tasks/{task_id}"
    return f"/v1/tasks/{task_id}/{cmd}"


def _request(method: str, url: str, payload, headers: dict[str, str]):
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    merged = {"Accept": "application/json"}
    merged.update(headers)
    if data is not None:
        merged["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, headers=merged, method=method)
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            body = response.read().decode("utf-8")
            return response.status, json.loads(body) if body else {}
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", "replace")
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            parsed = {"reply": raw}
        return exc.code, parsed
    except urllib.error.URLError as exc:
        return 503, {"reply": f"连不上网关：{exc.reason}"}


def _print_payload(status: int, payload) -> None:
    if isinstance(payload, dict) and payload.get("reply"):
        print(payload["reply"])
        return
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    if status >= 400:
        return
