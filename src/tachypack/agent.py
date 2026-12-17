# Copyright 2026 skykq
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

import asyncio
import inspect
import json
import logging
import platform
import threading
import time
from pathlib import Path

from tachypack.engine import run_task
from tachypack.executor import build_executor
from tachypack.planner import build_decider, build_planner
from tachypack.protocol import PROTOCOL


class StopFlag:
    def __init__(self) -> None:
        self._flag = threading.Event()

    def stop(self) -> None:
        self._flag.set()

    def is_set(self) -> bool:
        return self._flag.is_set()


def _connect(url: str, headers: dict[str, str]):
    import websockets

    params = inspect.signature(websockets.connect).parameters
    kwargs = {"open_timeout": 10, "ping_interval": None, "max_size": 1_000_000}
    if "additional_headers" in params:
        kwargs["additional_headers"] = headers
    else:
        kwargs["extra_headers"] = headers
    return websockets.connect(url, **kwargs)


def arm_escape(loop, stop: StopFlag, current: dict):
    try:
        from pynput import keyboard
    except Exception:
        logging.info("没有 pynput。停止请用 Ctrl+C，或在聊天里 /取消。")
        return None

    last = {"at": 0.0}

    def fire() -> None:
        stop.stop()
        event = current.get("cancel")
        if event is not None and not event.is_set():
            event.set()

    def on_press(key) -> None:
        if key != keyboard.Key.esc:
            return
        now = time.monotonic()
        if now - last["at"] < 0.7:
            try:
                loop.call_soon_threadsafe(fire)
            except RuntimeError:
                stop.stop()
        last["at"] = now

    try:
        listener = keyboard.Listener(on_press=on_press)
        listener.daemon = True
        listener.start()
        logging.info("连按两次 Esc 会停止当前任务。这个监听只看 Esc，不记录其他按键。")
        return listener
    except Exception:
        logging.info("无法监听 Esc。停止请用 Ctrl+C，或在聊天里 /取消。")
        return None


def _append_log(settings, line: str) -> None:
    path = Path(settings.data_dir) / "agent.log"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(line.rstrip() + "\n")


def _resolve_step(pending: dict, message: dict) -> None:
    params = message.get("params") or {}
    task_id = params.get("task_id")
    allow = bool(params.get("allow"))
    index = params.get("index", -1)
    for key, future in list(pending.items()):
        if key[0] != task_id or future.done():
            continue
        if index in (-1, key[1]):
            future.set_result(allow)


def _cancel(pending: dict, cancel_flags: dict, message: dict) -> None:
    task_id = (message.get("params") or {}).get("task_id")
    event = cancel_flags.get(task_id)
    if event is not None and not event.is_set():
        event.set()
    for key, future in list(pending.items()):
        if key[0] == task_id and not future.done():
            future.set_result(False)


async def run_session(settings, *, stop: StopFlag, current: dict, executor=None, max_tasks: int | None = None) -> None:
    headers = {"Authorization": f"Bearer {settings.agent_token}"}
    chosen = executor if executor is not None else build_executor(settings.agent_mode)
    planner = build_planner(settings)
    decider = build_decider(settings)
    async with _connect(settings.agent_gateway_url, headers) as socket:
        pending: dict = {}
        acks: dict = {}
        cancel_flags: dict = {}
        queue: asyncio.Queue = asyncio.Queue()

        async def reader() -> None:
            try:
                async for raw in socket:
                    try:
                        message = json.loads(raw)
                    except json.JSONDecodeError:
                        continue
                    method = message.get("method")
                    if method == "tasks/run":
                        await queue.put(message)
                    elif method == "tasks/step":
                        _resolve_step(pending, message)
                    elif method == "tasks/cancel":
                        _cancel(pending, cancel_flags, message)
                    elif message.get("id") in acks and "result" in message:
                        future = acks[message["id"]]
                        if not future.done():
                            future.set_result(True)
            finally:
                queue.put_nowait(None)

        send_lock = asyncio.Lock()

        async def send(payload: dict) -> None:
            async with send_lock:
                await socket.send(json.dumps(payload, ensure_ascii=False))

        async def ping() -> None:
            while not stop.is_set():
                await asyncio.sleep(20)
                await send({"jsonrpc": "2.0", "method": "agent/ping"})

        reader_task = asyncio.create_task(reader())
        ping_task = asyncio.create_task(ping())
        await send(
            {
                "jsonrpc": "2.0",
                "method": "agent/hello",
                "params": {
                    "protocol": PROTOCOL,
                    "name": settings.agent_name,
                    "platform": platform.system().lower(),
                    "mode": settings.agent_mode,
                },
            }
        )
        done = 0
        try:
            while not stop.is_set():
                if max_tasks is not None and done >= max_tasks:
                    return
                try:
                    message = await asyncio.wait_for(queue.get(), timeout=0.5)
                except asyncio.TimeoutError:
                    if reader_task.done() and queue.empty():
                        return
                    continue
                if message is None:
                    return
                await _handle_run(
                    send,
                    settings,
                    message,
                    stop,
                    current,
                    pending,
                    acks,
                    cancel_flags,
                    chosen,
                    planner,
                    decider,
                )
                done += 1
        finally:
            ping_task.cancel()
            reader_task.cancel()
            await asyncio.gather(ping_task, reader_task, return_exceptions=True)
            current["cancel"] = None


async def _handle_run(send, settings, message, stop, current, pending, acks, cancel_flags, executor, planner, decider) -> None:
    params = message.get("params") or {}
    task_id = str(params.get("task_id") or message.get("id") or "")
    text = str(params.get("text") or "")
    max_actions = min(int(params.get("max_actions") or settings.max_actions), 100)
    timeout = min(int(params.get("step_timeout_seconds") or settings.step_timeout_seconds), 600)
    cancel_event = asyncio.Event()
    cancel_flags[task_id] = cancel_event
    current["cancel"] = cancel_event
    loop = asyncio.get_running_loop()

    async def on_progress(index, action, state, reason) -> None:
        if state != "awaiting_step":
            return
        pending[(task_id, index)] = loop.create_future()
        await send(
            {
                "jsonrpc": "2.0",
                "method": "tasks/progress",
                "params": {
                    "task_id": task_id,
                    "index": index,
                    "line": action.source,
                    "state": "awaiting_step",
                    "risky": True,
                    "reason": reason,
                },
            }
        )

    async def approve_line(index, action, decision) -> bool:
        future = pending.get((task_id, index))
        if future is None:
            future = loop.create_future()
            pending[(task_id, index)] = future
        deadline = time.monotonic() + timeout
        try:
            while time.monotonic() < deadline:
                if stop.is_set() or cancel_event.is_set():
                    return False
                if future.done():
                    return bool(future.result())
                await asyncio.sleep(0.05)
            return False
        finally:
            pending.pop((task_id, index), None)

    def should_stop() -> bool:
        return stop.is_set() or cancel_event.is_set()

    report = await run_task(
        text,
        task_id=task_id,
        planner=planner,
        decider=decider,
        executor=executor,
        approve_line=approve_line,
        on_progress=on_progress,
        should_stop=should_stop,
        max_actions=max_actions,
        data_dir=Path(settings.data_dir),
    )
    _append_log(settings, f"{task_id} {report.status}\n{report.summary}")
    ack = loop.create_future()
    acks[task_id] = ack
    try:
        await send(
            {
                "jsonrpc": "2.0",
                "id": task_id,
                "result": {
                    "ok": report.status == "succeeded",
                    "status": report.status,
                    "summary": report.summary,
                },
            }
        )
        await asyncio.wait_for(ack, timeout=5)
    except asyncio.TimeoutError:
        logging.warning("网关没有确认任务结果")
    finally:
        acks.pop(task_id, None)
        cancel_flags.pop(task_id, None)
        if current.get("cancel") is cancel_event:
            current["cancel"] = None


async def agent_main(settings) -> None:
    stop = StopFlag()
    current: dict = {"cancel": None}
    loop = asyncio.get_running_loop()
    listener = arm_escape(loop, stop, current) if settings.agent_mode == "live" else None
    try:
        while not stop.is_set():
            try:
                await run_session(settings, stop=stop, current=current)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logging.warning("和网关的连接断了：%s", exc.__class__.__name__)
            if stop.is_set():
                break
            await asyncio.sleep(2)
    finally:
        if listener is not None:
            listener.stop()
