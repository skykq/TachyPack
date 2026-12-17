# Copyright 2026 skykq
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

import yaml

YAML_TEMPLATE = """\
# TachyPack 配置。密钥放在 .env，不写在这个文件里。

gateway:
  host: 127.0.0.1
  port: 8787
  public_base_url: http://127.0.0.1:8787

agents:
  - name: this-pc
    token_env: TACHYPACK_AGENT_TOKEN

agent:
  name: this-pc
  token_env: TACHYPACK_AGENT_TOKEN
  gateway_url: ws://127.0.0.1:8787/v1/agent/ws
  mode: dry-run

policy:
  requester_may_approve: true
  max_actions: 30
  step_timeout_seconds: 300
  approvers: []

allow:
  - channel: webhook
    user_id: owner

channels:
  webhook:
    secret_env: TACHYPACK_WEBHOOK_SECRET
  feishu:
    app_id_env: TACHYPACK_FEISHU_APP_ID
    app_secret_env: TACHYPACK_FEISHU_APP_SECRET
    verification_token_env: TACHYPACK_FEISHU_VERIFICATION_TOKEN
    encrypt_key_env: TACHYPACK_FEISHU_ENCRYPT_KEY
  wecom:
    corp_id_env: TACHYPACK_WECOM_CORP_ID
    agent_id_env: TACHYPACK_WECOM_AGENT_ID
    secret_env: TACHYPACK_WECOM_SECRET
    token_env: TACHYPACK_WECOM_TOKEN
    encoding_aes_key_env: TACHYPACK_WECOM_AES_KEY
  qq:
    app_id_env: TACHYPACK_QQ_APP_ID
    client_secret_env: TACHYPACK_QQ_CLIENT_SECRET

model:
  planner_base_url_env: TACHYPACK_PLANNER_BASE_URL
  planner_api_key_env: TACHYPACK_PLANNER_API_KEY
  planner_model_env: TACHYPACK_PLANNER_MODEL
  decision_base_url_env: TACHYPACK_DECISION_BASE_URL
  decision_api_key_env: TACHYPACK_DECISION_API_KEY
  decision_model_env: TACHYPACK_DECISION_MODEL

paths:
  data_dir: data
"""


class ConfigError(Exception):
    pass


@dataclass
class AgentCred:
    name: str
    token: str


@dataclass
class AllowRule:
    channel: str
    user_id: str


@dataclass
class Settings:
    host: str = "127.0.0.1"
    port: int = 8787
    public_base_url: str = "http://127.0.0.1:8787"
    owner_token: str = ""
    webhook_secret: str = ""
    agents: list[AgentCred] = field(default_factory=list)
    allow: list[AllowRule] = field(default_factory=list)
    approvers: list[AllowRule] = field(default_factory=list)
    requester_may_approve: bool = True
    max_actions: int = 30
    step_timeout_seconds: int = 300
    data_dir: Path = field(default_factory=lambda: Path("data"))
    feishu_app_id: str = ""
    feishu_app_secret: str = ""
    feishu_verification_token: str = ""
    feishu_encrypt_key: str = ""
    wecom_corp_id: str = ""
    wecom_agent_id: str = ""
    wecom_secret: str = ""
    wecom_token: str = ""
    wecom_aes_key: str = ""
    qq_app_id: str = ""
    qq_client_secret: str = ""
    planner_base_url: str = ""
    planner_api_key: str = ""
    planner_model: str = ""
    decision_base_url: str = ""
    decision_api_key: str = ""
    decision_model: str = ""
    agent_name: str = ""
    agent_token: str = ""
    agent_gateway_url: str = ""
    agent_mode: str = "dry-run"
    config_path: str = ""

    def ensure_gateway(self) -> None:
        if not self.owner_token:
            raise ConfigError("缺少 TACHYPACK_OWNER_TOKEN。先运行 tachypack init。")
        if not self.webhook_secret:
            raise ConfigError("缺少 Webhook 密钥。先运行 tachypack init。")
        if not self.agents or any(not item.name or not item.token for item in self.agents):
            raise ConfigError("至少登记一台电脑，并设置它的令牌。")
        if self.port < 1 or self.port > 65535:
            raise ConfigError("端口不在 1 到 65535。")

    def ensure_agent(self) -> None:
        if not self.agent_name or not self.agent_token:
            raise ConfigError("本机代理缺少名字或令牌。")
        matched = [item for item in self.agents if item.name == self.agent_name]
        if not matched or not same_token(matched[0].token, self.agent_token):
            raise ConfigError("本机代理的令牌和网关登记的不一致。")
        if not self.agent_gateway_url.startswith(("ws://", "wss://")):
            raise ConfigError("agent.gateway_url 需要以 ws:// 或 wss:// 开头。")
        if self.agent_mode not in {"dry-run", "live"}:
            raise ConfigError("agent.mode 只能是 dry-run 或 live。")


def same_token(left: str, right: str) -> bool:
    return bool(left) and left == right


def load_env_file(path: Path) -> None:
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def _env(name: str) -> str:
    if not name:
        return ""
    return os.environ.get(name, "").strip()


def _rules(items: object) -> list[AllowRule]:
    rules: list[AllowRule] = []
    if not isinstance(items, list):
        return rules
    for item in items:
        if not isinstance(item, dict):
            continue
        channel = str(item.get("channel") or "").strip()
        user_id = str(item.get("user_id") or "").strip()
        if channel and user_id:
            rules.append(AllowRule(channel, user_id))
    return rules


def load_settings(path: Path) -> Settings:
    if not path.exists():
        raise ConfigError(f"找不到配置文件 {path}。先运行 tachypack init。")
    loaded = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(loaded, dict):
        raise ConfigError("配置文件的顶层必须是映射。")
    gateway = loaded.get("gateway") or {}
    policy = loaded.get("policy") or {}
    channels = loaded.get("channels") or {}
    webhook = channels.get("webhook") or {}
    feishu = channels.get("feishu") or {}
    wecom = channels.get("wecom") or {}
    qq = channels.get("qq") or {}
    model = loaded.get("model") or {}
    agent = loaded.get("agent") or {}
    paths = loaded.get("paths") or {}
    agents: list[AgentCred] = []
    for item in loaded.get("agents") or []:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        token = _env(str(item.get("token_env") or ""))
        if name:
            agents.append(AgentCred(name, token))
    data_dir = Path(str(paths.get("data_dir") or "data"))
    if not data_dir.is_absolute():
        data_dir = path.parent / data_dir
    return Settings(
        host=str(gateway.get("host") or "127.0.0.1"),
        port=int(gateway.get("port") or 8787),
        public_base_url=str(gateway.get("public_base_url") or "http://127.0.0.1:8787").rstrip("/"),
        owner_token=_env("TACHYPACK_OWNER_TOKEN"),
        webhook_secret=_env(str(webhook.get("secret_env") or "TACHYPACK_WEBHOOK_SECRET")),
        agents=agents,
        allow=_rules(loaded.get("allow")),
        approvers=_rules(policy.get("approvers")),
        requester_may_approve=bool(policy.get("requester_may_approve", True)),
        max_actions=int(policy.get("max_actions") or 30),
        step_timeout_seconds=int(policy.get("step_timeout_seconds") or 300),
        data_dir=data_dir,
        feishu_app_id=_env(str(feishu.get("app_id_env") or "")),
        feishu_app_secret=_env(str(feishu.get("app_secret_env") or "")),
        feishu_verification_token=_env(str(feishu.get("verification_token_env") or "")),
        feishu_encrypt_key=_env(str(feishu.get("encrypt_key_env") or "")),
        wecom_corp_id=_env(str(wecom.get("corp_id_env") or "")),
        wecom_agent_id=_env(str(wecom.get("agent_id_env") or "")),
        wecom_secret=_env(str(wecom.get("secret_env") or "")),
        wecom_token=_env(str(wecom.get("token_env") or "")),
        wecom_aes_key=_env(str(wecom.get("encoding_aes_key_env") or "")),
        qq_app_id=_env(str(qq.get("app_id_env") or "")),
        qq_client_secret=_env(str(qq.get("client_secret_env") or "")),
        planner_base_url=_env(str(model.get("planner_base_url_env") or "")),
        planner_api_key=_env(str(model.get("planner_api_key_env") or "")),
        planner_model=_env(str(model.get("planner_model_env") or "")),
        decision_base_url=_env(str(model.get("decision_base_url_env") or "")),
        decision_api_key=_env(str(model.get("decision_api_key_env") or "")),
        decision_model=_env(str(model.get("decision_model_env") or "")),
        agent_name=str(agent.get("name") or "").strip(),
        agent_token=_env(str(agent.get("token_env") or "")),
        agent_gateway_url=str(agent.get("gateway_url") or "").strip(),
        agent_mode=str(agent.get("mode") or "dry-run").strip(),
        config_path=str(path),
    )


def init_files(root: Path) -> list[str]:
    import secrets

    notes: list[str] = []
    env_path = root / ".env"
    if env_path.exists():
        notes.append(f"已有 {env_path.name}，没有改密钥。")
    else:
        owner = secrets.token_urlsafe(32)
        webhook = secrets.token_urlsafe(32)
        agent = secrets.token_urlsafe(32)
        env_path.write_text(
            "\n".join(
                [
                    f"TACHYPACK_OWNER_TOKEN={owner}",
                    f"TACHYPACK_WEBHOOK_SECRET={webhook}",
                    f"TACHYPACK_AGENT_TOKEN={agent}",
                    "",
                ]
            ),
            encoding="utf-8",
        )
        notes.append(f"已写入 {env_path.name}。")
    config_path = root / "tachypack.yaml"
    if config_path.exists():
        notes.append(f"已有 {config_path.name}，没有覆盖。")
    else:
        config_path.write_text(YAML_TEMPLATE, encoding="utf-8")
        notes.append(f"已写入 {config_path.name}。")
    return notes


def prepare_settings(config: Path, env_file: Path | None = None) -> Settings:
    load_env_file(env_file or config.parent / ".env")
    return load_settings(config)
