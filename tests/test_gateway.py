# Copyright 2026 skykq
# SPDX-License-Identifier: Apache-2.0

import base64
import json

import pytest

from tachypack.config import AllowRule, YAML_TEMPLATE
from tachypack.crypto import feishu_encrypt, feishu_signature, qq_sign, wecom_encrypt, wecom_signature


class FakeSocket:
    def __init__(self):
        self.messages = []

    async def send_json(self, data):
        self.messages.append(data)


def _owner(headers=None):
    merged = {"Authorization": "Bearer owner-token"}
    if headers:
        merged.update(headers)
    return merged


def test_health_and_page(client):
    assert client.get("/health").json()["ok"] is True
    page = client.get("/")
    assert page.status_code == 200
    assert "批准之前" in page.text


def test_webhook_rejects_a_bad_secret(client):
    response = client.post("/v1/channels/webhook", json={"user_id": "owner", "text": "点击 1 1"})
    assert response.status_code == 401


def test_approval_gate_holds_the_task_until_the_owner_says_yes(client, app):
    fake = FakeSocket()
    app.state.broker.register("this-pc", fake, {"mode": "dry-run", "platform": "windows"})
    created = client.post(
        "/v1/channels/webhook",
        headers={"Authorization": "Bearer whsec"},
        json={"user_id": "owner", "text": "点击 10 20"},
    )
    assert created.status_code == 200
    task = created.json()["task"]
    assert task["status"] == "pending_approval"
    assert fake.messages == []
    approved = client.post(f"/v1/tasks/{task['id']}/approve", headers=_owner())
    assert approved.status_code == 200
    assert fake.messages[0]["method"] == "tasks/run"
    assert fake.messages[0]["params"]["text"] == "点击 10 20"
    assert app.state.hub.get(task["id"])["status"] == "running"
    again = client.post(f"/v1/tasks/{task['id']}/approve", headers=_owner())
    assert again.status_code == 200
    assert len(fake.messages) == 1


def test_stranger_webhook_does_not_reach_the_computer(client, app):
    fake = FakeSocket()
    app.state.broker.register("this-pc", fake, {"mode": "dry-run"})
    response = client.post(
        "/v1/channels/webhook",
        headers={"Authorization": "Bearer whsec"},
        json={"user_id": "stranger", "text": "点击 1 1"},
    )
    assert response.status_code == 403
    assert fake.messages == []


def test_feishu_signed_event_creates_a_pending_task(client, settings):
    settings.feishu_encrypt_key = "encrypt-key"
    settings.feishu_verification_token = "verify-token"
    settings.allow.append(AllowRule("feishu", "ou_owner"))
    inner = {
        "schema": "2.0",
        "header": {"event_type": "im.message.receive_v1", "token": "verify-token"},
        "event": {
            "sender": {"sender_type": "user", "sender_id": {"open_id": "ou_owner"}},
            "message": {
                "message_id": "om_1",
                "chat_id": "oc_1",
                "chat_type": "p2p",
                "message_type": "text",
                "content": json.dumps({"text": "点击 3 4"}, ensure_ascii=False),
            },
        },
    }
    body = json.dumps({"encrypt": feishu_encrypt("encrypt-key", json.dumps(inner, ensure_ascii=False))}, ensure_ascii=False).encode("utf-8")
    signature = feishu_signature("1700000000", "nonce", "encrypt-key", body)
    response = client.post(
        "/v1/channels/feishu",
        content=body,
        headers={
            "Content-Type": "application/json",
            "X-Lark-Request-Timestamp": "1700000000",
            "X-Lark-Request-Nonce": "nonce",
            "X-Lark-Signature": signature,
        },
    )
    assert response.status_code == 200
    tasks = client.get("/v1/tasks", headers=_owner()).json()
    assert tasks[0]["channel"] == "feishu"
    assert tasks[0]["status"] == "pending_approval"
    assert tasks[0]["text"] == "点击 3 4"


def test_qq_validation_and_message(client, settings):
    settings.qq_client_secret = "naOC0ocQE3shWLAfffVLB1rhYPG7"
    settings.allow.append(AllowRule("qq", "openid-1"))
    challenge = json.dumps({"op": 13, "d": {"plain_token": "plain", "event_ts": "1725442341"}}).encode("utf-8")
    timestamp = "1725442341"
    headers = {
        "Content-Type": "application/json",
        "X-Signature-Timestamp": timestamp,
        "X-Signature-Ed25519": qq_sign(settings.qq_client_secret, timestamp.encode("utf-8") + challenge),
    }
    checked = client.post("/v1/channels/qq", content=challenge, headers=headers)
    assert checked.status_code == 200
    assert checked.json()["plain_token"] == "plain"
    event = json.dumps(
        {
            "op": 0,
            "t": "C2C_MESSAGE_CREATE",
            "d": {"id": "msg1", "content": "<@!bot> 点击 7 8", "author": {"user_openid": "openid-1"}},
        }
    ).encode("utf-8")
    event_headers = {
        "Content-Type": "application/json",
        "X-Signature-Timestamp": timestamp,
        "X-Signature-Ed25519": qq_sign(settings.qq_client_secret, timestamp.encode("utf-8") + event),
    }
    posted = client.post("/v1/channels/qq", content=event, headers=event_headers)
    assert posted.status_code == 200
    task = client.get("/v1/tasks", headers=_owner()).json()[0]
    assert task["text"] == "点击 7 8"
    assert task["channel"] == "qq"


def test_wecom_url_check_and_text(client, settings):
    settings.wecom_token = "token"
    settings.wecom_aes_key = base64.b64encode(b"k" * 32).decode("ascii").rstrip("=")
    settings.wecom_corp_id = "ww123"
    settings.allow.append(AllowRule("wecom", "zhangsan"))
    echo = wecom_encrypt(settings.wecom_aes_key, "ping", "ww123")
    query = {
        "msg_signature": wecom_signature(settings.wecom_token, "100", "n", echo),
        "timestamp": "100",
        "nonce": "n",
        "echostr": echo,
    }
    checked = client.get("/v1/channels/wecom", params=query)
    assert checked.status_code == 200
    assert checked.text == "ping"
    inner = "<xml><FromUserName><![CDATA[zhangsan]]></FromUserName><MsgType><![CDATA[text]]></MsgType><Content><![CDATA[点击 1 2]]></Content><MsgId>42</MsgId></xml>"
    encrypted = wecom_encrypt(settings.wecom_aes_key, inner, "ww123")
    body = f"<xml><Encrypt><![CDATA[{encrypted}]]></Encrypt></xml>".encode("utf-8")
    posted = client.post(
        "/v1/channels/wecom",
        content=body,
        params={
            "msg_signature": wecom_signature(settings.wecom_token, "101", "n2", encrypted),
            "timestamp": "101",
            "nonce": "n2",
        },
    )
    assert posted.status_code == 200
    task = client.get("/v1/tasks", headers=_owner()).json()[0]
    assert task["channel"] == "wecom"
    assert task["user_id"] == "zhangsan"
    assert task["text"] == "点击 1 2"


def test_template_matches_the_example_file():
    from pathlib import Path

    example = Path("tachypack.yaml.example").read_text(encoding="utf-8")
    assert example.strip() == YAML_TEMPLATE.strip()


def test_bad_agent_token_is_closed(client):
    with pytest.raises(Exception):
        with client.websocket_connect("/v1/agent/ws", headers={"Authorization": "Bearer nope"}) as socket:
            socket.receive_json()
