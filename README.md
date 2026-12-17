# TachyPack

从飞书、企业微信、QQ 或 Webhook 发一句话。网关先核对是谁，生成任务句柄，等你批准。你自己的 Windows 或 Mac 再规划，并逐行操作鼠标和键盘。

TachyPack is a remote for your own computer: a chat message becomes a task, the task waits for approval, and only then does the machine you enrolled move the pointer or type.

仓库地址：[github.com/skykq/TachyPack](https://github.com/skykq/TachyPack)

## 为什么这是一个独立项目

AstrBot 用 AGPL-3.0，Freefall 用 MIT。把 AGPL 程序和别的代码合成一个对外提供服务的软件，发行时要以 AGPL-3.0 覆盖整个作品。MIT 代码可以放进 AGPL 作品，AGPL 代码不能放进一个仍标成 MIT 的作品。

TachyPack 没有复制这两边的源码。云端认人、审批、下发任务，本机规划并执行，这条边界是按产品重新写的。许可是 **Apache-2.0**：可以自己用，也可以给别人用，专利授权写在许可里。以后如果把 AGPL 代码贴进这个仓库，对外发行就要改成 AGPL-3.0。

## 架构

```text
飞书 / 企业微信 / QQ / Webhook
        │
        ▼
TachyPack 网关（一台常驻的主机）
  认人 → 允许名单 → 任务句柄 → 审批
        │
        ▼
反向 WebSocket（电脑主动拨出，Bearer 令牌，JSON-RPC）
        │
        ▼
TachyPack 代理（你的 Windows 或 Mac）
  规划器 → 风险判断 → 逐行执行
        │
        ▼
屏幕 / 鼠标 / 键盘
```

云端只发送已经批准的任务原文，不发送鼠标坐标。点哪里，由本机决定。电脑在 NAT 后面也行，因为它向外连接网关，不需要在家里开端口。

个人微信没有官方的「收消息机器人」接口。这里接的是企业微信自建应用的官方回调，不接非官方微信协议。

## 本机先干跑

干跑是默认模式：代理会列出将要做的动作，不移动鼠标，也不按键。

Windows:

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python -m pip install -e .
.\.venv\Scripts\tachypack init
```

macOS:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
tachypack init
```

`init` 会写下 `.env` 和 `tachypack.yaml`。密钥只在 `.env` 里，这两个文件都不要提交。

开两个终端。

```powershell
.\.venv\Scripts\tachypack gateway
.\.venv\Scripts\tachypack agent
```

第三个终端：

```powershell
.\.venv\Scripts\tachypack run "点击 20 20"
```

你会看到任务句柄，以及「干跑完成，没有移动鼠标或键盘」。`run` 用的是本机主人令牌，等于发送并批准。电脑上的代理不在线时，它不会创建任务。

聊天和 Webhook 没有这条捷径。那边来的任务停在 `pending_approval`，直到有人 `/批准`。

控制台在 `http://127.0.0.1:8787/`。页面本身不带密钥，刷新数据时再填主人令牌。

## 真的操作这台电脑

只在你自己的电脑上打开真机模式。

```powershell
.\.venv\Scripts\tachypack agent --live
```

或者把 `tachypack.yaml` 里的 `agent.mode` 改成 `live`。

Windows 的鼠标和键盘走系统的 SendInput，不需要额外安装。截图，以及「连按两次 Esc 停止」，需要：

```powershell
pip install "tachypack[live]"
```

Esc 监听只对连按两次 Esc 作出反应，不把其他按键写下来。不装这个可选包时，用代理窗口的 Ctrl+C，或在聊天里 `/取消`。

macOS 点击需要：

```bash
pip install pyobjc-framework-Quartz
```

并在系统设置里允许终端或 Python 的辅助功能。输入文字走「系统事件」，文字是参数，不会拼进脚本。

批准之后，它会在当前焦点所在的窗口里点击和打字，包括终端。不要在你不想让它操作的窗口上批准任务。

## 放到云主机

网关可以放在一台一直开着的机器上。代理仍留在你的电脑上。

1. 把仓库放到云主机，安装依赖，复制 `.env` 和 `tachypack.yaml`。
2. 把 `gateway.host` 改成 `0.0.0.0`，用 Caddy 或 Nginx 在前面加 HTTPS。不要把没有 TLS 的端口直接暴露到公网。
3. 把 `gateway.public_base_url` 改成 `https://你的域名`。
4. 在你的电脑上，把 `agent.gateway_url` 改成 `wss://你的域名/v1/agent/ws`。
5. 把你的飞书 open_id、企业微信 UserId 或 QQ 的 openid 写进 `allow`。

容器只适合跑网关。代理要看屏幕、动鼠标，放在真正的 Windows 或 Mac 上。

```bash
docker build -t tachypack .
docker run --env-file .env -p 8787:8787 -v "$PWD/tachypack.yaml:/app/tachypack.yaml" tachypack
```

容器里的 `gateway.host` 要用 `0.0.0.0`，否则端口映射到不了进程。

## 接入聊天

允许名单是空的时候，谁的消息都不会变成任务。`init` 只放行 Webhook 用户 `owner`。每个渠道的身份都要自己加，例如：

```yaml
allow:
  - channel: webhook
    user_id: owner
  - channel: feishu
    user_id: ou_xxxxxxxx
  - channel: wecom
    user_id: zhangsan
  - channel: qq
    user_id: 你的openid
```

不在名单里的人会收到拒绝，回复里带有渠道名和对方的 id，方便你复制进配置。在把机器人拉进大群之前，先写好名单。

| 渠道 | 回调地址 | 说明 |
| --- | --- | --- |
| Webhook | `POST /v1/channels/webhook` | `Authorization: Bearer` 加上 `TACHYPACK_WEBHOOK_SECRET` |
| 飞书 | `POST /v1/channels/feishu` | 事件 `im.message.receive_v1`。先完成网址校验，再打开 Encrypt Key |
| 企业微信 | `GET/POST /v1/channels/wecom` | 自建应用的接收消息回调 |
| QQ 机器人 | `POST /v1/channels/qq` | QQ 开放平台的 Ed25519 回调 |

Webhook 示例：

```bash
curl -X POST https://你的域名/v1/channels/webhook \
  -H "Authorization: Bearer $TACHYPACK_WEBHOOK_SECRET" \
  -H "Content-Type: application/json" \
  -d '{"user_id":"owner","text":"点击 100 200"}'
```

飞书、企业微信、QQ 的应用密钥写在 `.env`，名字见 `.env.example`。网关会把处理结果回到原会话。

多台电脑时，消息用 `@名字` 开头，名字要和 `agents` 里的 `name` 一致：

```text
@laptop 点击 100 200
```

只登记了一台时可以不写。

## 指令

审批：

```text
/批准 tp_xxxxxxxx
/拒绝 tp_xxxxxxxx
/继续 tp_xxxxxxxx
/取消 tp_xxxxxxxx
/状态 tp_xxxxxxxx
/设备
/帮助
```

`/继续` 只用于停在风险步骤上的任务。

直接动作，一行一条，也可以一次发多行。不匹配这些行的句子，会交给本机规划模型；没配模型就停下来，并说明原因。

```text
点击 100 200
双击 100 200
右键 100 200
移动 100 200
拖拽 10 10 200 200
滚动 -3
滚动 0 -3
输入 你好
按键 ctrl+c
等待 300
截图
完成 已经点过了
```

英文行是 `click`、`double`、`right`、`move`、`drag`、`scroll`、`type`、`press`、`wait`、`screenshot`、`done`。

规划模型是任意 OpenAI 兼容接口，写在 `.env` 的 `TACHYPACK_PLANNER_BASE_URL`、`TACHYPACK_PLANNER_API_KEY`、`TACHYPACK_PLANNER_MODEL`。可选的 `TACHYPACK_DECISION_*` 只回答「这一行有没有明显风险」。模型可以把一行判成有风险，不能把本机已经判成有风险或禁止的动作洗掉。

这些情况会再要一次 `/继续`：关闭程序的快捷键、删除键、较长或像密码和支付的输入。`Ctrl+Alt+Delete` 直接拒绝，后面的步骤也不执行。没有 shell。规划结果里出现命令行那一行时，整个任务失败，不会挑出能执行的部分去跑。

## 断线和重试

任务还没开始、状态是 `approved` 时，电脑之后连上会执行这一次。

已经开始之后连接断了，任务改成失败，不会自动再跑。断线前已经发出去的点击收不回来。本机 `data/agent.log` 里有执行到哪一步。

## 开发

```powershell
pip install -e ".[dev]"
pytest
```

测试使用干跑执行器。测试进程里如果请求真机模式，会直接拒绝。

协议见 [docs/protocol.md](docs/protocol.md)。安全默认见 [docs/security.md](docs/security.md)。

## 许可

Apache License 2.0。见 [LICENSE](LICENSE)。
