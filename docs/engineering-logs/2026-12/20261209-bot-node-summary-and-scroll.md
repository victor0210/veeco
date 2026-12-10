# 2026-12-09 Veeco Bot 节点视图滚动修复与「状态 / 进度 / 结果」优先呈现

## 背景与根因

1. **右侧节点详情区无法顺畅滚动**：
   - `static/app.css` 中 `#workspace:has(.sidebar:not([hidden])) #root`（优先级 `(2,2,0)`）以 `overflow-y: auto` 覆盖了 `#workspace:has(.bot-workspace) #root` 的 `overflow: hidden`，且 `.bot-v4-main` 缺少 `overflow: hidden`；
   - `.bot-node-term-box` 设置了 `overflow-x: auto` 而未限制 `max-height` 与 `overflow-y`，形成全高嵌套滚动容器并在 macOS 触控板斜向滑动时截获手势；
   - 实时流更新曾触发全量渲染或直接拉动外层 `.bot-v4-stream-scroll` 滚动条，打断用户主动滚动。
2. **默认首屏被大量原始命令行日志淹没**：节点面板直接平铺 `[35/40] 运行命令: ...` 与多行 shell stdout，用户更关心的「状态是什么」「进度是否正常」「结果是什么」被淹没在底层调试日志中。

## 关键改动

- **后端状态健康度与提炼结果（`workbench/secretary_graph.py`）**：
  - `get_node_live_snapshot()` 保持全部原有字段向后兼容（`live_steps` / `stream_lines` / `cmd_label` / `brief_text`），新增向后兼容字段 `health`（`code` / `label` / `detail` / `idle_seconds` / `elapsed_seconds`）、`progress_summary`、`result_title`、`result_summary`、`milestones`、`step_source`、`raw_step_count`、`last_activity_at`；
  - 新增 `_extract_clean_result_summary()`（支持 `prefer_tail` 区分流式运行态取最新进展 vs 完结态/持久化交付保留顶部核心结论）、`_clean_summary_line()`（收敛完整及截断的 `[label](file://...)` 链接仅保留可读标签、避免裸本地路径污染摘要）与 `_truncate_clean_md()`（按换行/句界安全截断并避免切裂行内代码或粗体标记）；通过 `brief_from_output` 严格区分真实产出与用户原始交办文案（`candidates.body`），杜绝执行初期把用户输入误标为「当前阶段结论 / 交付结果」；同时对裸文件名（如 `app.css`）与短 ASCII 标识符（如 `db`）转为可读进度短语；结合 `stream_bus.get_snapshot()["age_sec"]` 与节点状态给出「进度正常 / 长时间无新动态 / 进度受阻 / 已正常完成 / 等待上游 / 已暂停」判定，完结态 `elapsed_sec == 0` 时省略无意义的「耗时 0s」，超 1 小时无新输出改为「已 X 小时 Y 分钟无新输出」。
- **前端「状态 → 进度 → 结果」优先视图与日志默认折叠（`static/bot.js`、`static/app.js`、`static/views.js`、`static/app.css`）**：
  - 节点面板改为顶部状态与健康度条（`.bot-node-status-bar` + `.bot-node-health-pill`）→ 上游/改动摘要 →「当前进度」与结构化里程碑（仅展示人类可读 todolist/plan，不平铺裸命令）→「当前阶段结论 / 交付结果」（`_botMd` 补齐有序列表 `<ol>` 与安全 Markdown 链接渲染，`.bot-node-result-body ol` 对齐列表缩进）；受阻且无额外阶段结论时不重复铺陈同类报错文案；
  - 原始实时执行明细与日志收拢至默认折叠的单行 `.bot-node-logs-box`（`data-cmd="bottogglelivelogs"`，展开时若被底部视口裁切则平滑滚入可见区，折叠态预览经 `_botCleanPreviewText()` 统一剔除完整及截断的 `file://`/`http(s)://` 链接），展开后限定 `.bot-node-term-box` 高度（`max-height: min(260px, 36vh)`、`overflow-x: hidden; overflow-wrap: anywhere`）并按需局部修补（`_patchBotNodeLiveOutputInPlace` 保留 `\n` 换行边界，不粘连相邻日志行，也不劫持外层 `.bot-v4-stream-scroll`）；
  - 修复 `@media (min-width: 761px)` 与 `#workspace:has(.bot-v4-shell):has(.sidebar:not([hidden])) #root` 及 `.bot-v4-shell`（`flex: 1 1 0%`）/`.bot-v4-main` 溢出约束，`.bot-v4-stream-scroll` 增加 `overflow-x: hidden; overscroll-behavior-y: contain` 与细滚动条样式，`scrollChatBottom()` 排除 `.is-node-live` 防止劫持节点面板滚动条，切换节点时重置 `scrollTop = 0`，`views.js` `savedScrolls` 纳入 `.bot-node-term-box`。

## 验证结果

- `PYTHONPATH=. python3 -m unittest tests/test_secretary_v4.py`：11/11 通过（含 `health` 判定、`elapsed_sec == 0` 省略 `耗时 0s`、超小时空闲格式化与 `_extract_clean_result_summary` / 截断链接过滤断言）。
- `bash scripts/verify.sh --ci`：全仓卫生/白名单/语法、Node 测试与 Python 单测全部通过。
- `PYTHONPATH=. python3 tests/verify_bot_ui.py`：全量通过（含默认折叠日志、状态/健康度/结果展示、展开日志、SSE 实时流中滚轮真实滚动 `scrollTop > 0` 且 `.bot-v4-stream-scroll` DOM 未被替换、以及亮/暗/受阻/移动端 `390×844` 真图复核）。
