# Copyright 2026 skykq
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

import asyncio
import json
import re
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, HTTPException, Request, WebSocket
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse
from starlette.websockets import WebSocketDisconnect

from tachypack.auth import same_secret
from tachypack.broker import Broker
from tachypack.channels import (
    ChannelError,
    TokenCache,
    deliver,
    parse_feishu,
    parse_qq,
    parse_webhook,
    parse_wecom_body,
    parse_wecom_url,
)
from tachypack.config import Settings
from tachypack.hub import Hub
from tachypack.page import PAGE
from tachypack.protocol import PROTOCOL, Inbound, Outcome
from tachypack.replies import disconnected_text, offline_fail_text, started_text, step_needed_text

TASK_ID = re.compile(r"tp_[0-9a-f]{8}\Z")


class UTF8JSONResponse(JSONResponse):
    media_type = "application/json; charset=utf-8"

    def render(self, content) -> bytes:
        return json.dumps(content, ensure_ascii=False).encode("utf-8")


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.http = httpx.AsyncClient(timeout=10)
    app.state.lock = asyncio.Lock()
    yield
    await app.state.http.aclose()
    app.state.hub.close()


def create_app(settings: Settings) -> FastAPI:
    app = FastAPI(title="TachyPack", default_response_class=UTF8JSONResponse, lifespan=lifespan)
    app.state.settings = settings
    app.state.hub = Hub(settings)
    app.state.broker = Broker()
    app.state.tokens = TokenCache()

    @app.exception_handler(HTTPException)
    async def http_error(_request: Request, exc: HTTPException):
        detail = exc.detail if isinstance(exc.detail, str) else "请求被拒绝"
        return UTF8JSONResponse({"reply": detail}, status_code=exc.status_code)

    @app.get("/health")
    async def health():
        return {"ok": True, "service": "tachypack"}

    @app.get("/", response_class=HTMLResponse)
    async def home():
        return HTMLResponse(PAGE)

    @app.post("/v1/channels/webhook")
    async def webhook(request: Request):
        _require_webhook(request, settings)
        try:
            inbound = parse_webhook(await request.json())
        except ChannelError as exc:
            return UTF8JSONResponse({"reply": exc.message}, status_code=exc.status)
        except Exception:
            return UTF8JSONResponse({"reply": "需要 JSON 对象"}, status_code=400)
        outcome = await accept_inbound(app, inbound, push_now=False)
        return UTF8JSONResponse({"reply": outcome.reply, "task": outcome.task}, status_code=outcome.status_code)

    @app.post("/v1/channels/feishu")
    async def feishu(request: Request):
        body = await _body(request)
        try:
            parsed = parse_feishu(body, _headers(request), settings)
        except ChannelError as exc:
            return UTF8JSONResponse({"reply": exc.message}, status_code=exc.status)
        return await _platform(app, parsed)

    @app.post("/v1/channels/qq")
    async def qq(request: Request):
        body = await _body(request)
        try:
            parsed = parse_qq(body, _headers(request), settings)
        except ChannelError as exc:
            return UTF8JSONResponse({"reply": exc.message}, status_code=exc.status)
        return await _platform(app, parsed)

    @app.get("/v1/channels/wecom")
    async def wecom_check(request: Request):
        try:
            plain = parse_wecom_url(dict(request.query_params), settings)
        except ChannelError as exc:
            return UTF8JSONResponse({"reply": exc.message}, status_code=exc.status)
        return PlainTextResponse(plain)

    @app.post("/v1/channels/wecom")
    async def wecom_event(request: Request):
        body = await _body(request)
        try:
            parsed = parse_wecom_body(body, dict(request.query_params), settings)
        except ChannelError as exc:
            return UTF8JSONResponse({"reply": exc.message}, status_code=exc.status)
        return await _platform(app, parsed)

    @app.get("/v1/tasks")
    async def tasks(request: Request):
        _require_owner(request, settings)
        return app.state.hub.list_tasks()

    @app.get("/v1/tasks/{task_id}")
    async def task_detail(task_id: str, request: Request):
        _require_owner(request, settings)
        _check_id(task_id)
        task = app.state.hub.get(task_id)
        if task is None:
            raise HTTPException(status_code=404, detail="没有这个任务")
        return task

    @app.post("/v1/tasks/{task_id}/approve")
    async def approve(task_id: str, request: Request):
        return await _owner_action(app, request, task_id, "approve")

    @app.post("/v1/tasks/{task_id}/reject")
    async def reject(task_id: str, request: Request):
        return await _owner_action(app, request, task_id, "reject")

    @app.post("/v1/tasks/{task_id}/step")
    async def step(task_id: str, request: Request):
        return await _owner_action(app, request, task_id, "step")

    @app.post("/v1/tasks/{task_id}/cancel")
    async def cancel(task_id: str, request: Request):
        return await _owner_action(app, request, task_id, "cancel")

    @app.get("/v1/agents")
    async def agents(request: Request):
        _require_owner(request, settings)
        online = set(app.state.broker.online())
        rows = []
        for agent in settings.agents:
            info = app.state.broker.info.get(agent.name) or {}
            rows.append(
                {
                    "name": agent.name,
                    "online": agent.name in online,
                    "mode": info.get("mode") or "",
                    "platform": info.get("platform") or "",
                }
            )
        return rows

    @app.websocket("/v1/agent/ws")
    async def agent_ws(socket: WebSocket):
        agent = _agent_from_socket(socket, settings)
        await socket.accept()
        if agent is None:
            await socket.close(code=4401)
            return
        try:
            hello = await socket.receive_json()
        except Exception:
            await socket.close(code=4400)
            return
        params = hello.get("params") or {}
        if hello.get("method") != "agent/hello" or params.get("name") != agent.name or params.get("protocol") != PROTOCOL:
            await socket.close(code=4403)
            return
        app.state.broker.register(
            agent.name,
            socket,
            {"mode": params.get("mode") or "", "platform": params.get("platform") or ""},
        )
        try:
            await dispatch_ready(app, agent.name)
            while True:
                message = await socket.receive_json()
                app.state.broker.touch(agent.name)
                await on_agent_message(app, agent.name, message)
        except WebSocketDisconnect:
            pass
        finally:
            current = app.state.broker.sockets.get(agent.name)
            replaced = current is not socket
            app.state.broker.unregister(agent.name, socket)
            if not replaced:
                failed = app.state.hub.fail_running(agent.name, "电脑连接中断，已停止，不会自动重试。")
                for task in failed:
                    await deliver_task(app, task, disconnected_text(task["id"]))

    return app


async def accept_inbound(app: FastAPI, inbound: Inbound, *, push_now: bool) -> Outcome:
    outcome = app.state.hub.submit(inbound, online=app.state.broker.online())
    if push_now and outcome.reply:
        await deliver_task(app, outcome.task, outcome.reply, inbound if outcome.task is None else None)
    await signal_agent(app, outcome)
    return outcome


async def signal_agent(app: FastAPI, outcome: Outcome) -> None:
    task = outcome.task or {}
    name = task.get("target_agent") or ""
    task_id = task.get("id") or ""
    if outcome.send_cancel and name and task_id:
        await app.state.broker.send(
            name,
            {"jsonrpc": "2.0", "method": "tasks/cancel", "params": {"task_id": task_id}},
        )
    if outcome.send_step and name and task_id:
        await app.state.broker.send(
            name,
            {
                "jsonrpc": "2.0",
                "method": "tasks/step",
                "params": {"task_id": task_id, "index": -1, "allow": outcome.step_allow},
            },
        )
    if outcome.try_dispatch and name:
        await dispatch_ready(app, name)


async def dispatch_ready(app: FastAPI, agent_name: str | None = None) -> None:
    broker: Broker = app.state.broker
    names = [agent_name] if agent_name else broker.online()
    lock = _lock(app)
    for name in names:
        notice = None
        async with lock:
            if name is None or broker.is_busy(name) or name not in broker.sockets:
                continue
            task = app.state.hub.claim_next(name)
            if task is None:
                continue
            mode = (broker.info.get(name) or {}).get("mode") or ""
            broker.mark_busy(name, task["id"])
            sent = await broker.send(
                name,
                {
                    "jsonrpc": "2.0",
                    "id": task["id"],
                    "method": "tasks/run",
                    "params": {
                        "task_id": task["id"],
                        "text": task["text"],
                        "max_actions": app.state.settings.max_actions,
                        "step_timeout_seconds": app.state.settings.step_timeout_seconds,
                    },
                },
            )
            if sent:
                notice = (task, started_text(task["id"], name, mode))
            else:
                failed = app.state.hub.finish(task["id"], "failed", "电脑不在线，任务已停止，不会自动重试。")
                broker.clear_busy(name)
                if failed is not None:
                    notice = (failed, offline_fail_text(failed["id"]))
        if notice is not None:
            await deliver_task(app, notice[0], notice[1])


async def on_agent_message(app: FastAPI, agent_name: str, message: dict) -> None:
    broker: Broker = app.state.broker
    method = message.get("method")
    if method == "agent/ping":
        await broker.send(agent_name, {"jsonrpc": "2.0", "method": "agent/pong"})
        return
    if method == "tasks/progress":
        params = message.get("params") or {}
        task_id = str(params.get("task_id") or "")
        if broker.busy.get(agent_name) not in (None, task_id):
            return
        if params.get("state") == "awaiting_step":
            task = app.state.hub.mark_awaiting(task_id, int(params.get("index") or 0), str(params.get("reason") or ""))
            if task is not None:
                await deliver_task(
                    app,
                    task,
                    step_needed_text(task_id, int(params.get("index") or 0), str(params.get("line") or ""), str(params.get("reason") or "")),
                )
        return
    if "result" not in message and "error" not in message:
        return
    task_id = str(message.get("id") or "")
    if broker.busy.get(agent_name) not in (None, task_id):
        return
    if "error" in message:
        error = message.get("error") or {}
        summary = error.get("message") if isinstance(error, dict) else "执行失败"
        status = "failed"
    else:
        result = message.get("result") or {}
        status = str(result.get("status") or "failed")
        summary = str(result.get("summary") or "")
    task = app.state.hub.finish(task_id, status, summary)
    if broker.busy.get(agent_name) == task_id:
        broker.clear_busy(agent_name)
    if task is not None:
        await deliver_task(app, task, f"{task_id}\n{task.get('summary') or summary}")
    await broker.send(agent_name, {"jsonrpc": "2.0", "id": task_id, "result": {"accepted": True}})
    await dispatch_ready(app, agent_name)


async def deliver_task(app: FastAPI, task: dict | None, text: str, inbound: Inbound | None = None) -> None:
    if task is not None:
        meta = task.get("reply_meta") or {}
        await deliver(
            getattr(app.state, "http", None),
            app.state.settings,
            app.state.tokens,
            channel=task.get("channel") or "",
            user_id=task.get("user_id") or "",
            chat_id=task.get("chat_id") or "",
            message_id=task.get("message_id") or "",
            scene=str(meta.get("scene") or ""),
            reply_url=str(meta.get("reply_url") or ""),
            text=text,
        )
        return
    if inbound is None:
        return
    await deliver(
        getattr(app.state, "http", None),
        app.state.settings,
        app.state.tokens,
        channel=inbound.channel,
        user_id=inbound.user_id,
        chat_id=inbound.chat_id,
        message_id=inbound.message_id,
        scene=inbound.scene,
        reply_url=inbound.reply_url,
        text=text,
    )


async def _platform(app: FastAPI, parsed) -> UTF8JSONResponse:
    if parsed.kind == "challenge":
        return UTF8JSONResponse(parsed.response or {})
    if parsed.kind == "ignore" and parsed.notice:
        await deliver_task(app, None, parsed.notice, parsed.inbound)
        return UTF8JSONResponse({})
    if parsed.kind != "inbound" or parsed.inbound is None:
        return UTF8JSONResponse({})
    await accept_inbound(app, parsed.inbound, push_now=True)
    return UTF8JSONResponse({})


async def _owner_action(app: FastAPI, request: Request, task_id: str, action: str) -> UTF8JSONResponse:
    _require_owner(request, app.state.settings)
    _check_id(task_id)
    hub: Hub = app.state.hub
    if action == "approve":
        outcome = hub.approve(task_id, by_owner=True)
    elif action == "reject":
        outcome = hub.reject(task_id, by_owner=True)
    elif action == "step":
        outcome = hub.step(task_id, by_owner=True)
    else:
        outcome = hub.cancel(task_id, by_owner=True)
    await signal_agent(app, outcome)
    return UTF8JSONResponse({"reply": outcome.reply, "task": outcome.task}, status_code=outcome.status_code)


def _lock(app: FastAPI) -> asyncio.Lock:
    lock = getattr(app.state, "lock", None)
    if lock is None:
        lock = asyncio.Lock()
        app.state.lock = lock
    return lock


def _require_owner(request: Request, settings: Settings) -> None:
    token = _bearer(request) or request.headers.get("x-tachypack-owner", "")
    if not same_secret(token, settings.owner_token):
        raise HTTPException(status_code=401, detail="主人令牌不对")


def _require_webhook(request: Request, settings: Settings) -> None:
    if not settings.webhook_secret:
        raise HTTPException(status_code=503, detail="Webhook 还没配置")
    token = _bearer(request) or request.headers.get("x-tachypack-token", "")
    if not same_secret(token, settings.webhook_secret):
        raise HTTPException(status_code=401, detail="Webhook 密钥不对")


def _agent_from_socket(socket: WebSocket, settings: Settings):
    token = ""
    header = socket.headers.get("authorization", "")
    if header.lower().startswith("bearer "):
        token = header[7:].strip()
    for agent in settings.agents:
        if same_secret(token, agent.token):
            return agent
    return None


def _bearer(request: Request) -> str:
    header = request.headers.get("authorization", "")
    if header.lower().startswith("bearer "):
        return header[7:].strip()
    return ""


def _headers(request: Request) -> dict[str, str]:
    return {key.lower(): value for key, value in request.headers.items()}


async def _body(request: Request) -> bytes:
    body = await request.body()
    if len(body) > 100_000:
        raise HTTPException(status_code=413, detail="消息太大")
    return body


def _check_id(task_id: str) -> None:
    if not TASK_ID.fullmatch(task_id):
        raise HTTPException(status_code=404, detail="没有这个任务")
