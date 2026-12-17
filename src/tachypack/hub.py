# Copyright 2026 skykq
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

import json
import re
import secrets
import sqlite3
import threading
from datetime import datetime, timezone

from tachypack.config import Settings
from tachypack.protocol import Inbound, Outcome
from tachypack.replies import (
    agents_text,
    approved_text,
    denied_text,
    help_text,
    missing_task_text,
    not_approver_text,
    pending_text,
    rejected_text,
    status_text,
    step_text,
    wrong_state_text,
)

CONTROL = re.compile(
    r"^/(approve|reject|step|cancel|status|agents|help|"
    r"批准|拒绝|继续|取消|状态|设备|帮助)"
    r"(?:\s+(\S+))?\s*$",
    re.IGNORECASE,
)
ALIASES = {
    "approve": "approve",
    "批准": "approve",
    "reject": "reject",
    "拒绝": "reject",
    "step": "step",
    "继续": "step",
    "cancel": "cancel",
    "取消": "cancel",
    "status": "status",
    "状态": "status",
    "agents": "agents",
    "设备": "agents",
    "help": "help",
    "帮助": "help",
}
TERMINAL = {"succeeded", "failed", "cancelled", "denied"}
TARGET = re.compile(r"^@([A-Za-z0-9_-]+)\s+([\s\S]+)$")


def utcnow() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def new_task_id() -> str:
    return "tp_" + secrets.token_hex(4)


class Hub:
    def __init__(self, settings: Settings):
        self.settings = settings
        settings.data_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(settings.data_dir / "tachypack.db", check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS tasks (
                id TEXT PRIMARY KEY,
                channel TEXT NOT NULL,
                user_id TEXT NOT NULL,
                user_name TEXT NOT NULL,
                chat_id TEXT NOT NULL,
                message_id TEXT NOT NULL,
                target_agent TEXT NOT NULL,
                text TEXT NOT NULL,
                status TEXT NOT NULL,
                summary TEXT NOT NULL,
                reply_meta TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                task_id TEXT NOT NULL,
                at TEXT NOT NULL,
                kind TEXT NOT NULL,
                detail TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS inbox (
                channel TEXT NOT NULL,
                message_id TEXT NOT NULL,
                reply TEXT NOT NULL,
                task_id TEXT NOT NULL,
                PRIMARY KEY (channel, message_id)
            );
            """
        )
        self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def submit(self, inbound: Inbound, online: list[str] | None = None) -> Outcome:
        with self._lock:
            try:
                return self._submit(inbound, online or [])
            except Exception:
                self._conn.rollback()
                raise

    def approve(self, task_id: str, *, by_owner: bool, channel: str = "", user_id: str = "") -> Outcome:
        return self._run(lambda: self._approve(task_id, by_owner=by_owner, channel=channel, user_id=user_id))

    def reject(self, task_id: str, *, by_owner: bool, channel: str = "", user_id: str = "") -> Outcome:
        return self._run(lambda: self._reject(task_id, by_owner=by_owner, channel=channel, user_id=user_id))

    def step(self, task_id: str, *, by_owner: bool, channel: str = "", user_id: str = "") -> Outcome:
        return self._run(lambda: self._step(task_id, by_owner=by_owner, channel=channel, user_id=user_id))

    def cancel(self, task_id: str, *, by_owner: bool, channel: str = "", user_id: str = "") -> Outcome:
        return self._run(lambda: self._cancel(task_id, by_owner=by_owner, channel=channel, user_id=user_id))

    def claim_next(self, agent_name: str) -> dict | None:
        with self._lock:
            row = self._conn.execute(
                """
                SELECT id FROM tasks
                WHERE status = 'approved' AND target_agent = ?
                ORDER BY created_at ASC
                LIMIT 1
                """,
                (agent_name,),
            ).fetchone()
            if row is None:
                return None
            now = utcnow()
            updated = self._conn.execute(
                """
                UPDATE tasks SET status = 'running', updated_at = ?
                WHERE id = ? AND status = 'approved'
                """,
                (now, row["id"]),
            )
            if updated.rowcount != 1:
                self._conn.rollback()
                return None
            self._event(row["id"], "running", agent_name)
            self._conn.commit()
            return self._get(row["id"])

    def mark_awaiting(self, task_id: str, index: int, reason: str) -> dict | None:
        with self._lock:
            task = self._get(task_id)
            if task is None or task["status"] in TERMINAL:
                return None
            now = utcnow()
            self._conn.execute(
                "UPDATE tasks SET status = 'awaiting_step', updated_at = ? WHERE id = ?",
                (now, task_id),
            )
            self._event(task_id, "awaiting_step", f"{index}:{reason}"[:500])
            self._conn.commit()
            return self._get(task_id)

    def finish(self, task_id: str, status: str, summary: str) -> dict | None:
        if status not in {"succeeded", "failed", "cancelled"}:
            status = "failed"
        with self._lock:
            task = self._get(task_id)
            if task is None or task["status"] in TERMINAL:
                return None
            now = utcnow()
            self._conn.execute(
                "UPDATE tasks SET status = ?, summary = ?, updated_at = ? WHERE id = ?",
                (status, summary[:4000], now, task_id),
            )
            self._event(task_id, status, summary[:500])
            self._conn.commit()
            return self._get(task_id)

    def fail_running(self, agent_name: str, summary: str) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT id FROM tasks
                WHERE target_agent = ? AND status IN ('running', 'awaiting_step')
                """,
                (agent_name,),
            ).fetchall()
            now = utcnow()
            done = []
            for row in rows:
                self._conn.execute(
                    "UPDATE tasks SET status = 'failed', summary = ?, updated_at = ? WHERE id = ?",
                    (summary[:4000], now, row["id"]),
                )
                self._event(row["id"], "failed", summary[:500])
                task = self._get(row["id"])
                if task is not None:
                    done.append(task)
            self._conn.commit()
            return done

    def get(self, task_id: str) -> dict | None:
        with self._lock:
            return self._get(task_id)

    def list_tasks(self, limit: int = 50) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM tasks ORDER BY created_at DESC LIMIT ?",
                (max(1, min(limit, 100)),),
            ).fetchall()
            return [self._task(row) for row in rows]

    def _run(self, fn) -> Outcome:
        with self._lock:
            try:
                outcome = fn()
                self._conn.commit()
                return outcome
            except Exception:
                self._conn.rollback()
                raise

    def _submit(self, inbound: Inbound, online: list[str]) -> Outcome:
        text = inbound.text.replace("／", "/").strip()
        inbound = Inbound(
            channel=inbound.channel,
            user_id=inbound.user_id,
            user_name=inbound.user_name,
            chat_id=inbound.chat_id,
            message_id=inbound.message_id,
            text=text[:4000],
            scene=inbound.scene,
            reply_url=inbound.reply_url,
        )
        if inbound.message_id:
            existing = self._inbox_get(inbound.channel, inbound.message_id)
            if existing is not None:
                task = self._get(existing["task_id"]) if existing["task_id"] else None
                return Outcome(200, existing["reply"], task)
        if not self._allowed(inbound.channel, inbound.user_id):
            task = self._insert(inbound, "", inbound.text, "denied", "not allowed")
            reply = denied_text(inbound.channel, inbound.user_id)
            self._event(task["id"], "denied", inbound.user_id)
            self._inbox_put(inbound, reply, task["id"])
            self._conn.commit()
            return Outcome(403, reply, task)
        control = self._parse_control(inbound.text)
        if control is not None:
            action, arg = control
            outcome = self._control(action, arg, inbound.channel, inbound.user_id, False, online)
            self._inbox_put(inbound, outcome.reply, outcome.task["id"] if outcome.task else "")
            self._conn.commit()
            return outcome
        picked = self._pick_target(inbound.text)
        if picked[0] is None:
            self._inbox_put(inbound, picked[2], "")
            self._conn.commit()
            return Outcome(400, picked[2], None)
        target, body = picked[0], picked[1]
        if not body:
            reply = "任务内容是空的。"
            self._inbox_put(inbound, reply, "")
            self._conn.commit()
            return Outcome(400, reply, None)
        task = self._insert(inbound, target, body, "pending_approval", "")
        reply = pending_text(task["id"], target)
        self._event(task["id"], "pending_approval", body[:500])
        self._inbox_put(inbound, reply, task["id"])
        self._conn.commit()
        return Outcome(200, reply, task)

    def _control(self, action, arg, channel, user_id, by_owner, online) -> Outcome:
        if action == "help":
            return Outcome(200, help_text(), None)
        if action == "agents":
            rows = [(item.name, "在线" if item.name in online else "离线") for item in self.settings.agents]
            return Outcome(200, agents_text(rows), None)
        if action == "status" and not arg:
            return Outcome(400, "要查询哪一个任务？例如 /状态 tp_xxxxxxxx", None)
        if not arg:
            return Outcome(400, "这条命令需要任务句柄。", None)
        if action == "approve":
            return self._approve(arg, by_owner=by_owner, channel=channel, user_id=user_id)
        if action == "reject":
            return self._reject(arg, by_owner=by_owner, channel=channel, user_id=user_id)
        if action == "step":
            return self._step(arg, by_owner=by_owner, channel=channel, user_id=user_id)
        if action == "cancel":
            return self._cancel(arg, by_owner=by_owner, channel=channel, user_id=user_id)
        if action == "status":
            task = self._get(arg)
            if task is None:
                return Outcome(404, missing_task_text(arg), None)
            return Outcome(200, status_text(task), task)
        return Outcome(400, help_text(), None)

    def _approve(self, task_id, *, by_owner, channel, user_id) -> Outcome:
        task = self._get(task_id)
        if task is None:
            return Outcome(404, missing_task_text(task_id), None)
        if not self._can_act(task, by_owner, channel, user_id):
            return Outcome(403, not_approver_text(), task)
        if task["status"] == "approved":
            return Outcome(200, approved_text(task_id, task["target_agent"], already=True), task, try_dispatch=True)
        if task["status"] in {"running", "awaiting_step"}:
            return Outcome(200, approved_text(task_id, task["target_agent"], already=True), task)
        if task["status"] != "pending_approval":
            return Outcome(409, wrong_state_text(task_id, task["status"]), task)
        now = utcnow()
        self._conn.execute(
            "UPDATE tasks SET status = 'approved', updated_at = ? WHERE id = ?",
            (now, task_id),
        )
        self._event(task_id, "approved", user_id or "owner")
        task = self._get(task_id)
        assert task is not None
        return Outcome(200, approved_text(task_id, task["target_agent"], already=False), task, try_dispatch=True)

    def _reject(self, task_id, *, by_owner, channel, user_id) -> Outcome:
        task = self._get(task_id)
        if task is None:
            return Outcome(404, missing_task_text(task_id), None)
        if not self._can_act(task, by_owner, channel, user_id):
            return Outcome(403, not_approver_text(), task)
        return self._stop(task, "已拒绝")

    def _cancel(self, task_id, *, by_owner, channel, user_id) -> Outcome:
        task = self._get(task_id)
        if task is None:
            return Outcome(404, missing_task_text(task_id), None)
        if not self._can_act(task, by_owner, channel, user_id):
            return Outcome(403, not_approver_text(), task)
        return self._stop(task, "已取消")

    def _step(self, task_id, *, by_owner, channel, user_id) -> Outcome:
        task = self._get(task_id)
        if task is None:
            return Outcome(404, missing_task_text(task_id), None)
        if not self._can_act(task, by_owner, channel, user_id):
            return Outcome(403, not_approver_text(), task)
        if task["status"] != "awaiting_step":
            return Outcome(409, wrong_state_text(task_id, task["status"]), task)
        now = utcnow()
        self._conn.execute(
            "UPDATE tasks SET status = 'running', updated_at = ? WHERE id = ?",
            (now, task_id),
        )
        self._event(task_id, "running", "step")
        task = self._get(task_id)
        return Outcome(200, step_text(task_id), task, send_step=True, step_allow=True)

    def _stop(self, task: dict, summary: str) -> Outcome:
        if task["status"] in TERMINAL:
            return Outcome(200, rejected_text(task["id"], task["status"]), task)
        awaiting = task["status"] == "awaiting_step"
        running = task["status"] == "running"
        now = utcnow()
        self._conn.execute(
            "UPDATE tasks SET status = 'cancelled', summary = ?, updated_at = ? WHERE id = ?",
            (summary, now, task["id"]),
        )
        self._event(task["id"], "cancelled", summary)
        updated = self._get(task["id"])
        return Outcome(
            200,
            rejected_text(task["id"], "cancelled"),
            updated,
            send_step=awaiting,
            step_allow=False,
            send_cancel=running or awaiting,
        )

    def _can_act(self, task: dict, by_owner: bool, channel: str, user_id: str) -> bool:
        if by_owner:
            return True
        if (
            self.settings.requester_may_approve
            and task["channel"] == channel
            and task["user_id"] == user_id
        ):
            return True
        for rule in self.settings.approvers:
            if rule.channel == channel and rule.user_id == user_id:
                return True
        return False

    def _allowed(self, channel: str, user_id: str) -> bool:
        for rule in self.settings.allow:
            if rule.channel == channel and rule.user_id == user_id:
                return True
        return False

    def _pick_target(self, text: str) -> tuple[str | None, str, str]:
        names = [item.name for item in self.settings.agents]
        match = TARGET.match(text.strip())
        if match:
            name = match.group(1)
            body = match.group(2).strip()
            if name not in names:
                return None, "", f"没有登记名为 {name} 的电脑。"
            return name, body, ""
        if len(names) == 1:
            return names[0], text.strip(), ""
        if not names:
            return None, "", "还没有登记电脑。先在配置里写 agents。"
        return None, "", "你登记了多台电脑。请用 @名字 开头指定，例如 @this-pc 点击 10 10"

    def _parse_control(self, text: str) -> tuple[str, str] | None:
        match = CONTROL.match(text.strip())
        if match is None:
            return None
        word = match.group(1).lower()
        action = ALIASES.get(word) or ALIASES.get(match.group(1))
        if action is None:
            return None
        arg = match.group(2) or ""
        if arg.lower().startswith("tp_"):
            arg = arg.lower()
        return action, arg

    def _insert(self, inbound: Inbound, target: str, text: str, status: str, summary: str) -> dict:
        now = utcnow()
        task_id = new_task_id()
        meta = json.dumps(
            {"scene": inbound.scene, "reply_url": inbound.reply_url},
            ensure_ascii=False,
        )
        self._conn.execute(
            """
            INSERT INTO tasks (
                id, channel, user_id, user_name, chat_id, message_id, target_agent,
                text, status, summary, reply_meta, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                task_id,
                inbound.channel,
                inbound.user_id,
                inbound.user_name[:200],
                inbound.chat_id,
                inbound.message_id,
                target,
                text,
                status,
                summary,
                meta,
                now,
                now,
            ),
        )
        task = self._get(task_id)
        assert task is not None
        return task

    def _event(self, task_id: str, kind: str, detail: str) -> None:
        self._conn.execute(
            "INSERT INTO events (task_id, at, kind, detail) VALUES (?, ?, ?, ?)",
            (task_id, utcnow(), kind, detail[:2000]),
        )

    def _inbox_get(self, channel: str, message_id: str) -> sqlite3.Row | None:
        return self._conn.execute(
            "SELECT reply, task_id FROM inbox WHERE channel = ? AND message_id = ?",
            (channel, message_id),
        ).fetchone()

    def _inbox_put(self, inbound: Inbound, reply: str, task_id: str) -> None:
        if not inbound.message_id:
            return
        self._conn.execute(
            "INSERT OR IGNORE INTO inbox (channel, message_id, reply, task_id) VALUES (?, ?, ?, ?)",
            (inbound.channel, inbound.message_id, reply, task_id),
        )

    def _get(self, task_id: str) -> dict | None:
        row = self._conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
        if row is None:
            return None
        return self._task(row)

    def _task(self, row: sqlite3.Row) -> dict:
        task = {key: row[key] for key in row.keys()}
        try:
            task["reply_meta"] = json.loads(task["reply_meta"] or "{}")
        except json.JSONDecodeError:
            task["reply_meta"] = {}
        return task
