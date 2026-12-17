# Copyright 2026 skykq
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

import time


class Broker:
    def __init__(self) -> None:
        self.sockets: dict = {}
        self.info: dict = {}
        self.busy: dict = {}

    def register(self, name: str, socket, info: dict) -> None:
        self.sockets[name] = socket
        self.info[name] = dict(info)
        self.info[name]["last_seen"] = time.time()

    def unregister(self, name: str, socket) -> None:
        if self.sockets.get(name) is socket:
            self.sockets.pop(name, None)
            self.info.pop(name, None)
            self.busy.pop(name, None)

    def online(self) -> list[str]:
        return list(self.sockets)

    def is_busy(self, name: str) -> bool:
        return name in self.busy

    def mark_busy(self, name: str, task_id: str) -> None:
        self.busy[name] = task_id

    def clear_busy(self, name: str) -> None:
        self.busy.pop(name, None)

    def touch(self, name: str) -> None:
        if name in self.info:
            self.info[name]["last_seen"] = time.time()

    async def send(self, name: str, message: dict) -> bool:
        socket = self.sockets.get(name)
        if socket is None:
            return False
        await socket.send_json(message)
        self.touch(name)
        return True
