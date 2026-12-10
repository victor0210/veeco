# 2026-12-09 · Veeco Bot 轮询重渲染与运行中转圈动画不断重置修复

- **适用版本 / 分支**：`v0.1.2` · `dev/pc`
- **涉及模块**：`static/bot.js`、`static/bot_graph.js`、`static/views.js`、`static/app.js`、`tests/verify_bot_ui.py`

## 根因定位

1. **Bot 页面缺少就地 DOM Patch**：`static/views.js` 的 `render()` 此前仅对 `session` 页做了 `tryPatchSessionViewInPlace`，切到 `bot`/`today` 页时每次 `render()` 都会直接 `root.innerHTML = body` 整树销毁重建，导致左栏、DAG 图节点、状态栏中的 `<svg class="bg-st-ico is-running">` 旋转动画反复归零重置。
2. **后台轮询双次全量重绘**：任意任务运行时，`/api/state?lite=1` 每 2–3s 因 `live_summary`/`live_seq` 变化触发 `refresh(true)`；`refresh(true)` 同步 `render()` 一次，同时触发的 `loadBotOverview(true)` 返回后无论工作台内容是否变化又强制 `render()` 一次。
3. **节点实时 SSE 高频整页重绘**：`_botNodeEs` 收到每条 `text_delta` / `tool_start` / `tool_end` / `status` 事件时直接调用全局 `render()`，把整个 `.bot-v4-shell` 与所有转圈图标每秒销毁重建数次。
4. **顶部标题栏与冷静期定时器放大重置**：`renderAppTitlebar()` 在副标题耗时或属性变化时直接 `el.innerHTML = titlebarTpl` 重建顶部标题栏，重置面包屑里的运行中转圈图标；`_botCooldownTimer` 在 `next_remaining_seconds <= 0` 时每秒重复触发 `loadBotWorkspace(true)`。

## 关键改动

- **Bot 工作台就地 Patch（`static/bot.js`、`static/views.js`）**：新增 `tryPatchBotViewInPlace()` 接入 `render()`，按稳定键（`data-bot-key`、`data-node-id`、`data-stage-col`、`select` Picker ID 等）就地增量更新，跳过未变 `.bg-st-ico.is-running`、保留 `.bg-edges-svg` 与 DAG 节点 CSSOM 几何样式、原位同步 `richPicker` 与输入框焦点/IME。
- **消除高频无意义重绘（`static/bot.js`、`static/bot_graph.js`、`static/app.js`）**：
  - `loadBotWorkspace()` / `loadBotMatterDetail()` 忽略易变 `generated_at` 做负载指纹去重，`quiet` 轮询无业务变化时跳过 `render()`；`refresh(true)` 透传 `{ quiet: true }` 避免重叠拉取与双次重绘；
  - `_botNodeEs` SSE 输出改为 `requestAnimationFrame` 合并的 `_patchBotNodeLiveOutputInPlace()`，仅局部更新终端行、折叠预览与 panoramic ticker，零触碰左栏/DAG/转圈图标；
  - `graph-stream` `node_update` 增加 80ms 突发防抖；`_botCooldownTimer` 归零后增加 4s 节流保护；
  - `applyBotGraphGeometry()` 增加拓扑与视口签名缓存，布局未变时不重建 SVG `<path>`；
  - `renderAppTitlebar()` 与 `_patchLiveAgentContainer()`（`.ap-todo-card`、`#sessionLiveDraft`）改为就地冷静 Patch，不再重置顶部栏或会话待办动画。

## 验证证据

- `node --check static/views.js static/bot.js static/bot_graph.js static/app.js`：全部通过。
- `PYTHONPATH=. python3 tests/verify_bot_ui.py`：全量 Playwright E2E + 亮/暗/全景/移动端 `390×844` 真图复核通过；新增 `_assert_spinner_animation_stability()` 校验在 `refresh(true)`、`loadBotWorkspace(true)`、`node_update` 与 SSE `text_delta` 后，左栏、DAG、标题栏与状态栏 4 处 `.bg-st-ico.is-running` 均为原 DOM 节点且 Web Animation `currentTime` 严格递增（零重置）。
- `bash scripts/verify.sh --ci`：全仓卫生、CSP/白名单、Node 与 482 项 Python 单测通过；本机 `http://127.0.0.1:8765/health` 在线且 `/bot.js` 已实时生效。
