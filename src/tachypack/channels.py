# Copyright 2026 skykq
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

import json
import logging
import re
import threading
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass

from tachypack.config import Settings
from tachypack.crypto import (
    feishu_decrypt,
    feishu_signature_ok,
    qq_sign,
    qq_verify,
    wecom_decrypt,
    wecom_signature_ok,
)
from tachypack.protocol import Inbound

MENTION = re.compile(r"<@!?\w+>")


class ChannelError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


@dataclass
class Parsed:
    kind: str
    inbound: Inbound | None = None
    response: dict | None = None
    notice: str = ""


class TokenCache:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._items: dict[str, tuple[str, float]] = {}

    def get(self, key: str) -> str | None:
        with self._lock:
            item = self._items.get(key)
            if item is None or item[1] < time.time():
                return None
            return item[0]

    def put(self, key: str, value: str, ttl: int) -> None:
        with self._lock:
            self._items[key] = (value, time.time() + max(int(ttl) - 60, 30))


def parse_webhook(data: object) -> Inbound:
    if not isinstance(data, dict):
        raise ChannelError(400, "需要 JSON 对象")
    user_id = str(data.get("user_id") or "").strip()
    text = str(data.get("text") or "").strip()
    if not user_id or not text:
        raise ChannelError(400, "需要 user_id 和 text")
    if len(text) > 4000:
        raise ChannelError(413, "消息太大")
    reply_url = str(data.get("reply_url") or "").strip()
    if reply_url and not reply_url.startswith(("http://", "https://")):
        reply_url = ""
    return Inbound(
        channel="webhook",
        user_id=user_id,
        user_name=str(data.get("user_name") or user_id)[:200],
        chat_id=str(data.get("chat_id") or ""),
        message_id=str(data.get("message_id") or ""),
        text=text,
        reply_url=reply_url,
    )


def parse_feishu(body: bytes, headers: dict[str, str], settings: Settings) -> Parsed:
    data = _json_object(body, "飞书")
    encrypted = isinstance(data.get("encrypt"), str)
    if encrypted:
        if not settings.feishu_encrypt_key:
            raise ChannelError(503, "还没有配置飞书 Encrypt Key")
        signature_ok = feishu_signature_ok(
            headers.get("x-lark-request-timestamp", ""),
            headers.get("x-lark-request-nonce", ""),
            settings.feishu_encrypt_key,
            body,
            headers.get("x-lark-signature", ""),
        )
        try:
            decoded = json.loads(feishu_decrypt(settings.feishu_encrypt_key, data["encrypt"]))
        except Exception as exc:
            raise ChannelError(400, "飞书报文解不开") from exc
        challenge = isinstance(decoded, dict) and (
            decoded.get("type") == "url_verification" or ("challenge" in decoded and "header" not in decoded)
        )
        if not signature_ok and not challenge:
            raise ChannelError(401, "飞书签名不对")
        data = decoded
    elif settings.feishu_encrypt_key and data.get("type") != "url_verification":
        raise ChannelError(401, "飞书开启了加密，但这条报文是明文")
    if not isinstance(data, dict):
        raise ChannelError(400, "飞书报文格式不对")
    if data.get("type") == "url_verification" or ("challenge" in data and "header" not in data):
        token = str(data.get("token") or "")
        if settings.feishu_verification_token and token != settings.feishu_verification_token:
            raise ChannelError(401, "飞书 Verification Token 不对")
        return Parsed(kind="challenge", response={"challenge": data.get("challenge", "")})
    header = data.get("header") or {}
    if (
        settings.feishu_verification_token
        and not encrypted
        and str(header.get("token") or "") != settings.feishu_verification_token
    ):
        raise ChannelError(401, "飞书 Verification Token 不对")
    if header.get("event_type") != "im.message.receive_v1":
        return Parsed(kind="empty")
    event = data.get("event") or {}
    sender = event.get("sender") or {}
    if sender.get("sender_type") not in (None, "user"):
        return Parsed(kind="empty")
    sender_id = sender.get("sender_id") or {}
    user_id = str(sender_id.get("open_id") or sender_id.get("user_id") or "")
    message = event.get("message") or {}
    inbound = Inbound(
        channel="feishu",
        user_id=user_id,
        user_name=user_id,
        chat_id=str(message.get("chat_id") or ""),
        message_id=str(message.get("message_id") or ""),
        text="",
        scene=str(message.get("chat_type") or ""),
    )
    if message.get("message_type") != "text":
        return Parsed(kind="ignore", inbound=inbound, notice="目前只接收文字。")
    try:
        content = json.loads(message.get("content") or "{}")
        text = str(content.get("text") or "").strip()
    except json.JSONDecodeError:
        text = ""
    if not user_id or not text:
        return Parsed(kind="empty")
    inbound.text = text
    return Parsed(kind="inbound", inbound=inbound)


def parse_qq(body: bytes, headers: dict[str, str], settings: Settings) -> Parsed:
    secret = settings.qq_client_secret
    if not secret:
        raise ChannelError(503, "还没有配置 QQ 机器人密钥")
    timestamp = headers.get("x-signature-timestamp", "")
    if not qq_verify(secret, timestamp.encode("utf-8") + body, headers.get("x-signature-ed25519", "")):
        raise ChannelError(401, "QQ 签名不对")
    data = _json_object(body, "QQ")
    if data.get("op") == 13:
        payload = data.get("d") or {}
        plain = str(payload.get("plain_token") or "")
        event_ts = str(payload.get("event_ts") or "")
        signature = qq_sign(secret, (event_ts + plain).encode("utf-8"))
        return Parsed(kind="challenge", response={"plain_token": plain, "signature": signature})
    if data.get("op") != 0:
        return Parsed(kind="empty")
    event_name = data.get("t") or ""
    if event_name not in {"C2C_MESSAGE_CREATE", "GROUP_AT_MESSAGE_CREATE"}:
        return Parsed(kind="empty")
    event = data.get("d") or {}
    text = MENTION.sub("", str(event.get("content") or "")).strip()
    author = event.get("author") or {}
    user_id = str(author.get("user_openid") or author.get("member_openid") or "")
    if not text or not user_id:
        return Parsed(kind="empty")
    scene = "group" if event_name == "GROUP_AT_MESSAGE_CREATE" else "c2c"
    chat_id = str(event.get("group_openid") or user_id)
    return Parsed(
        kind="inbound",
        inbound=Inbound(
            channel="qq",
            user_id=user_id,
            user_name=user_id,
            chat_id=chat_id,
            message_id=str(event.get("id") or data.get("id") or ""),
            text=text,
            scene=scene,
        ),
    )


def parse_wecom_url(query: dict[str, str], settings: Settings) -> str:
    _require_wecom(settings)
    echostr = query.get("echostr", "")
    if not wecom_signature_ok(
        settings.wecom_token,
        query.get("timestamp", ""),
        query.get("nonce", ""),
        echostr,
        query.get("msg_signature", ""),
    ):
        raise ChannelError(401, "企业微信签名不对")
    plain, receive_id = _open_wecom(settings, echostr)
    _check_receive_id(settings, receive_id)
    return plain


def parse_wecom_body(body: bytes, query: dict[str, str], settings: Settings) -> Parsed:
    _require_wecom(settings)
    folded = body.upper()
    if b"<!DOCTYPE" in folded or b"<!ENTITY" in folded:
        raise ChannelError(400, "不接受这种 XML")
    try:
        root = ET.fromstring(body)
    except ET.ParseError as exc:
        raise ChannelError(400, "企业微信报文不是 XML") from exc
    encrypted = _xml_text(root, "Encrypt")
    if not wecom_signature_ok(
        settings.wecom_token,
        query.get("timestamp", ""),
        query.get("nonce", ""),
        encrypted,
        query.get("msg_signature", ""),
    ):
        raise ChannelError(401, "企业微信签名不对")
    plain, receive_id = _open_wecom(settings, encrypted)
    _check_receive_id(settings, receive_id)
    try:
        inner = ET.fromstring(plain.lstrip("\ufeff"))
    except ET.ParseError as exc:
        raise ChannelError(400, "企业微信明文不是 XML") from exc
    user_id = _xml_text(inner, "FromUserName")
    message_id = _xml_text(inner, "MsgId")
    inbound = Inbound("wecom", user_id, user_id, user_id, message_id, "", scene="app")
    if _xml_text(inner, "MsgType") != "text":
        return Parsed(kind="ignore", inbound=inbound, notice="目前只接收文字。")
    text = _xml_text(inner, "Content").strip()
    if not user_id or not text:
        return Parsed(kind="empty")
    inbound.text = text
    return Parsed(kind="inbound", inbound=inbound)


async def deliver(
    http,
    settings: Settings,
    cache: TokenCache,
    *,
    channel: str,
    user_id: str,
    chat_id: str,
    message_id: str,
    scene: str,
    reply_url: str,
    text: str,
) -> None:
    if http is None or not text:
        return
    text = text[:4000]
    try:
        if channel == "webhook":
            if reply_url.startswith(("http://", "https://")):
                await http.post(reply_url, json={"text": text}, follow_redirects=False)
        elif channel == "feishu":
            await _reply_feishu(http, settings, cache, message_id, text)
        elif channel == "wecom":
            await _reply_wecom(http, settings, cache, user_id, text)
        elif channel == "qq":
            await _reply_qq(http, settings, cache, scene, chat_id or user_id, message_id, text)
    except Exception as exc:
        logging.warning("回消息失败：%s", exc.__class__.__name__)


def _json_object(body: bytes, name: str) -> dict:
    try:
        data = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ChannelError(400, f"{name}报文不是 JSON") from exc
    if not isinstance(data, dict):
        raise ChannelError(400, f"{name}报文格式不对")
    return data


def _xml_text(root: ET.Element, tag: str) -> str:
    node = root.find(tag)
    if node is None or node.text is None:
        return ""
    return node.text


def _require_wecom(settings: Settings) -> None:
    if not settings.wecom_token or not settings.wecom_aes_key:
        raise ChannelError(503, "还没有配置企业微信回调")


def _open_wecom(settings: Settings, encrypted: str) -> tuple[str, str]:
    try:
        return wecom_decrypt(settings.wecom_aes_key, encrypted)
    except Exception as exc:
        raise ChannelError(400, "企业微信报文解不开") from exc


def _check_receive_id(settings: Settings, receive_id: str) -> None:
    if settings.wecom_corp_id and receive_id != settings.wecom_corp_id:
        raise ChannelError(401, "企业微信接收方不对")


async def _token(http, cache: TokenCache, key: str, fetcher) -> str:
    cached = cache.get(key)
    if cached:
        return cached
    token, ttl = await fetcher()
    cache.put(key, token, ttl)
    return token


async def _reply_feishu(http, settings: Settings, cache: TokenCache, message_id: str, text: str) -> None:
    if not (settings.feishu_app_id and settings.feishu_app_secret and message_id):
        return

    async def fetch():
        response = await http.post(
            "https://open.feishu.cn/open-apis/auth/v3/tenant_access_token/internal",
            json={"app_id": settings.feishu_app_id, "app_secret": settings.feishu_app_secret},
        )
        response.raise_for_status()
        payload = response.json()
        if payload.get("code") not in (0, None) or not payload.get("tenant_access_token"):
            raise RuntimeError("feishu token")
        return payload["tenant_access_token"], int(payload.get("expire") or 7200)

    token = await _token(http, cache, "feishu", fetch)
    response = await http.post(
        f"https://open.feishu.cn/open-apis/im/v1/messages/{message_id}/reply",
        headers={"Authorization": f"Bearer {token}"},
        json={"msg_type": "text", "content": json.dumps({"text": text}, ensure_ascii=False)},
    )
    response.raise_for_status()


async def _reply_wecom(http, settings: Settings, cache: TokenCache, user_id: str, text: str) -> None:
    if not (settings.wecom_corp_id and settings.wecom_secret and settings.wecom_agent_id and user_id):
        return

    async def fetch():
        response = await http.get(
            "https://qyapi.weixin.qq.com/cgi-bin/gettoken",
            params={"corpid": settings.wecom_corp_id, "corpsecret": settings.wecom_secret},
        )
        response.raise_for_status()
        payload = response.json()
        if payload.get("errcode") not in (0, None) or not payload.get("access_token"):
            raise RuntimeError("wecom token")
        return payload["access_token"], int(payload.get("expires_in") or 7200)

    token = await _token(http, cache, "wecom", fetch)
    response = await http.post(
        "https://qyapi.weixin.qq.com/cgi-bin/message/send",
        params={"access_token": token},
        json={
            "touser": user_id,
            "msgtype": "text",
            "agentid": int(settings.wecom_agent_id),
            "text": {"content": text[:2000]},
        },
    )
    response.raise_for_status()


async def _reply_qq(
    http,
    settings: Settings,
    cache: TokenCache,
    scene: str,
    chat_id: str,
    message_id: str,
    text: str,
) -> None:
    if not (settings.qq_app_id and settings.qq_client_secret and message_id and chat_id):
        return

    async def fetch():
        response = await http.post(
            "https://bots.qq.com/app/getAppAccessToken",
            json={"appId": settings.qq_app_id, "clientSecret": settings.qq_client_secret},
        )
        response.raise_for_status()
        payload = response.json()
        token = payload.get("access_token")
        if not token:
            raise RuntimeError("qq token")
        return token, int(payload.get("expires_in") or 7200)

    token = await _token(http, cache, "qq", fetch)
    if scene == "group":
        url = f"https://api.sgroup.qq.com/v2/groups/{chat_id}/messages"
    else:
        url = f"https://api.sgroup.qq.com/v2/users/{chat_id}/messages"
    response = await http.post(
        url,
        headers={"Authorization": f"QQBot {token}"},
        json={"content": text[:2000], "msg_type": 0, "msg_id": message_id},
    )
    response.raise_for_status()
