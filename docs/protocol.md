# 线路协议

协议名：`tachypack.tunnel/1`。

电脑上的代理主动连接网关的 WebSocket：

```text
GET /v1/agent/ws
Authorization: Bearer <该电脑的令牌>
```

报文是 JSON-RPC 2.0。这和 MCP 一样是「HTTP 上的 JSON-RPC + 令牌」，并且由内网里的电脑向外拨号。云端方法只有任务级的四个：跑一段已批准的原文、报告进度、对风险步骤放行、取消。鼠标和键盘不在这条线路上暴露。

## 代理打招呼

```json
{
  "jsonrpc": "2.0",
  "method": "agent/hello",
  "params": {
    "protocol": "tachypack.tunnel/1",
    "name": "this-pc",
    "platform": "windows",
    "mode": "dry-run"
  }
}
```

`name` 必须和这枚令牌登记的名字一致。对不上就关闭连接。

## 下发任务

只有状态已经是 `approved` 的任务会被发出去。

```json
{
  "jsonrpc": "2.0",
  "id": "tp_0123abcd",
  "method": "tasks/run",
  "params": {
    "task_id": "tp_0123abcd",
    "text": "点击 20 20",
    "max_actions": 30,
    "step_timeout_seconds": 300
  }
}
```

一台电脑同时只跑一个任务。

## 进度、放行、取消

风险步骤执行前：

```json
{
  "jsonrpc": "2.0",
  "method": "tasks/progress",
  "params": {
    "task_id": "tp_0123abcd",
    "index": 0,
    "line": "按键 delete",
    "state": "awaiting_step",
    "risky": true,
    "reason": "这个按键可能关闭程序、删除内容或打开系统功能"
  }
}
```

网关回复：

```json
{
  "jsonrpc": "2.0",
  "method": "tasks/step",
  "params": {"task_id": "tp_0123abcd", "index": -1, "allow": true}
}
```

`index` 为 `-1` 表示这条任务上正在等待的那一步。`allow: false` 或下面的取消，都会让这一步不执行：

```json
{"jsonrpc": "2.0", "method": "tasks/cancel", "params": {"task_id": "tp_0123abcd"}}
```

## 结果

```json
{
  "jsonrpc": "2.0",
  "id": "tp_0123abcd",
  "result": {
    "ok": true,
    "status": "succeeded",
    "summary": "1. 点击 20 20 — 已记录（干跑）\n干跑完成，没有移动鼠标或键盘。"
  }
}
```

`status` 是 `succeeded`、`failed` 或 `cancelled`。网关收下之后回：

```json
{"jsonrpc": "2.0", "id": "tp_0123abcd", "result": {"accepted": true}}
```

代理约每 20 秒发送 `agent/ping`，网关回 `agent/pong`。

## 任务状态

`denied`、`pending_approval`、`approved`、`running`、`awaiting_step`、`succeeded`、`failed`、`cancelled`。

`pending_approval` 不会出现在 WebSocket 上。`running` 或 `awaiting_step` 时连接断开，状态改成 `failed`，不会改回 `approved`。
