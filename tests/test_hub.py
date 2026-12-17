# Copyright 2026 skykq
# SPDX-License-Identifier: Apache-2.0

from tachypack.config import AgentCred, AllowRule
from tachypack.hub import Hub
from tachypack.protocol import Inbound

from support import make_settings


def _message(text, user="owner", message_id="", channel="webhook"):
    return Inbound(channel, user, user, "chat", message_id, text)


def test_stranger_is_denied_and_nothing_is_approved(tmp_path):
    hub = Hub(make_settings(tmp_path))
    outcome = hub.submit(_message("点击 1 1", user="other"))
    assert outcome.status_code == 403
    assert outcome.task["status"] == "denied"
    assert outcome.try_dispatch is False
    hub.close()


def test_approval_is_required_before_dispatch(tmp_path):
    hub = Hub(make_settings(tmp_path))
    created = hub.submit(_message("点击 1 1"))
    assert created.task["status"] == "pending_approval"
    assert created.try_dispatch is False
    assert hub.claim_next("this-pc") is None
    approved = hub.approve(created.task["id"], by_owner=True)
    assert approved.try_dispatch is True
    claimed = hub.claim_next("this-pc")
    assert claimed["status"] == "running"
    assert hub.claim_next("this-pc") is None
    hub.close()


def test_other_person_cannot_approve(tmp_path):
    settings = make_settings(tmp_path)
    settings.allow.append(AllowRule("webhook", "bob"))
    hub = Hub(settings)
    created = hub.submit(_message("点击 1 1", user="owner"))
    denied = hub.approve(created.task["id"], by_owner=False, channel="webhook", user_id="bob")
    assert denied.status_code == 403
    assert hub.get(created.task["id"])["status"] == "pending_approval"
    allowed = hub.submit(_message("/批准 " + created.task["id"], user="owner"))
    assert allowed.task["status"] == "approved"
    hub.close()


def test_two_computers_need_an_explicit_name(tmp_path):
    settings = make_settings(tmp_path)
    settings.agents.append(AgentCred("laptop", "other-token"))
    hub = Hub(settings)
    missing = hub.submit(_message("点击 1 1"))
    assert missing.status_code == 400
    named = hub.submit(_message("@laptop 点击 8 9"))
    assert named.task["target_agent"] == "laptop"
    assert named.task["text"] == "点击 8 9"
    hub.close()


def test_duplicate_platform_message_does_not_create_two_tasks(tmp_path):
    hub = Hub(make_settings(tmp_path))
    first = hub.submit(_message("点击 1 1", message_id="m1"))
    second = hub.submit(_message("点击 9 9", message_id="m1"))
    assert first.task["id"] == second.task["id"]
    assert len(hub.list_tasks()) == 1
    hub.close()


def test_disconnect_does_not_requeue_a_started_task(tmp_path):
    hub = Hub(make_settings(tmp_path))
    created = hub.submit(_message("点击 1 1"))
    hub.approve(created.task["id"], by_owner=True)
    hub.claim_next("this-pc")
    failed = hub.fail_running("this-pc", "电脑连接中断，已停止，不会自动重试。")
    assert failed[0]["status"] == "failed"
    assert hub.claim_next("this-pc") is None
    again = hub.finish(created.task["id"], "succeeded", "不应该覆盖")
    assert again is None
    assert hub.get(created.task["id"])["status"] == "failed"
    hub.close()
