# Copyright 2026 skykq
# SPDX-License-Identifier: Apache-2.0

PAGE = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex">
<title>TachyPack</title>
<style>
  body { margin: 0; font: 16px/1.5 "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif; background: #f4f1ea; color: #1c1915; }
  main { max-width: 880px; margin: 0 auto; padding: 32px 20px 64px; }
  h1 { font-size: 28px; margin: 0 0 8px; }
  p.lead { margin: 0 0 24px; }
  label { display: block; font-size: 14px; margin-bottom: 6px; }
  input { width: 100%; box-sizing: border-box; padding: 10px 12px; border: 1px solid #c9c2b4; background: white; }
  button { padding: 8px 12px; border: 1px solid #1c1915; background: #1c1915; color: white; cursor: pointer; }
  button.ghost { background: white; color: #1c1915; }
  .row { display: flex; gap: 8px; flex-wrap: wrap; margin: 12px 0 24px; }
  article { background: white; border: 1px solid #e2dcd0; padding: 14px 16px; margin: 0 0 10px; }
  .meta { color: #5c564c; font-size: 14px; }
  pre { white-space: pre-wrap; font: inherit; margin: 8px 0 0; }
</style>
</head>
<body>
<main>
  <h1>TachyPack</h1>
  <p class="lead">批准之前，电脑不会动。</p>
  <label for="token">主人令牌</label>
  <input id="token" type="password" autocomplete="off">
  <div class="row"><button id="refresh" type="button">刷新</button></div>
  <h2>电脑</h2>
  <div id="agents"></div>
  <h2>任务</h2>
  <div id="tasks"></div>
</main>
<script>
const tokenInput = document.querySelector("#token");
tokenInput.value = sessionStorage.getItem("tachypack-owner") || "";
tokenInput.addEventListener("change", () => sessionStorage.setItem("tachypack-owner", tokenInput.value));
function esc(value) {
  return String(value == null ? "" : value).replace(/[&<>"]/g, (ch) => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[ch]));
}
async function api(path, method) {
  const response = await fetch(path, {method: method || "GET", headers: {"Authorization": "Bearer " + tokenInput.value}});
  const text = await response.text();
  if (!response.ok) {
    let message = text;
    try { message = JSON.parse(text).reply || text; } catch (err) {}
    throw new Error(message || response.statusText);
  }
  return text ? JSON.parse(text) : null;
}
async function refresh() {
  const agents = await api("/v1/agents");
  const tasks = await api("/v1/tasks");
  document.querySelector("#agents").innerHTML = agents.map((agent) =>
    '<article><strong>' + esc(agent.name) + '</strong> <span class="meta">' + (agent.online ? "在线" : "离线") + ' ' + esc(agent.mode || "") + '</span></article>'
  ).join("") || "<p>没有登记电脑。</p>";
  document.querySelector("#tasks").innerHTML = tasks.map((task) =>
    '<article><strong>' + esc(task.id) + '</strong> <span class="meta">' + esc(task.status) + ' · ' + esc(task.channel) + ' · ' + esc(task.user_id) + ' · ' + esc(task.target_agent) + '</span><pre>' + esc(task.text) + '</pre>' +
    (task.summary ? '<pre>' + esc(task.summary) + '</pre>' : '') +
    '<div class="row"><button type="button" data-act="approve" data-id="' + esc(task.id) + '">批准</button>' +
    '<button type="button" class="ghost" data-act="step" data-id="' + esc(task.id) + '">继续下一步</button>' +
    '<button type="button" class="ghost" data-act="reject" data-id="' + esc(task.id) + '">拒绝</button>' +
    '<button type="button" class="ghost" data-act="cancel" data-id="' + esc(task.id) + '">取消</button></div></article>'
  ).join("") || "<p>还没有任务。</p>";
}
document.querySelector("#refresh").addEventListener("click", () => refresh().catch((err) => alert(err.message)));
document.querySelector("#tasks").addEventListener("click", async (event) => {
  const button = event.target.closest("button[data-act]");
  if (!button) return;
  try {
    await api("/v1/tasks/" + button.dataset.id + "/" + button.dataset.act, "POST");
    await refresh();
  } catch (err) {
    alert(err.message);
  }
});
</script>
</body>
</html>
"""
