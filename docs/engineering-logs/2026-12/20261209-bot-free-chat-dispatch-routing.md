# 2026-12-09 · Veeco 秘书自由对话自然语言修改请求分发路由与本地确定性兜底修复

- **适用版本 / 分支**：`v0.1.2` · `dev/pc`
- **涉及模块**：`static/app.js`、`workbench/agent_core.py`、`workbench/bot_hub.py`、`tests/test_bot_hub.py`

## 现象与根因

用户在「Veeco 秘书 · 自由对话」发送附截图的自然语言修改请求（如「这个icon看着不知道是干嘛的，可以换成类似于chat agent那里的new chat吗?」）时，秘书未分发任务，而是回复了无关的静态状态汇总：「当前作用域共有 0 项待确认、0 项例外停靠、6 项自动推进、47 项已交付。目前没有待确认事项，已附上一条最近交付供核阅。」且下方没有任何附件卡片。

实库（`agent_messages` / `agent_threads`）与代码逐层核验确认三条叠加根因：
1. **前端 Bot 分发门控过窄且焦点检测失效（`static/app.js`）**：`#agentForm` 的 `hasHeavyTaskIntent` 仅匹配少量硬编码动词（`新建任务`/`修复`/`改一下`等），未覆盖「换成/改成/修掉/可以…换」等自然表达，也未把自由对话附截图/附件视为任务派发信号；同时旧版 `getBotFocusedItem()` 在 v4 已移除导致聚焦态判定失效。
2. **本地模型 + CLI Agent 共存时自由对话落入 `local-deterministic`（`workbench/agent_core.py`）**：未配置 DeepSeek API Key 且仅启用本机 oMLX 与 CLI Agent 时，`agent_status().preferred_runtime` 按设计避免误用慢速本地模型而落到 `local-deterministic`；但前端未把无直连对话模型时的自由对话实质诉求转派给 CLI Agent，直接打了 `/api/agent/chat`。
3. **后端 `local-deterministic` 兜底返回旧版交付简报且卡片被过滤（`workbench/agent_core.py` + `static/bot.js`）**：`run_local_deterministic_turn(..., page_context="bot")` 对未命中简报/策略的修改类或带图请求直接落到旧版通用兜底，吐出「目前没有待确认事项，已附上一条最近交付供核阅」并附 `kind="deliverable"` 卡片（Bot v4 `_renderBotMsgCardsHtml` 不渲染 `deliverable` 卡片）；同时 `_infer_draft_fields` 按 `\n` 拆分时会被附带图片标记误截标题。

## 关键改动

- **`static/app.js`**：
  - Bot 提交路由改用 `buildBotFocusedContextPayload()` 精确区分 `focus_kind === 'node'`（DAG 节点插话，除非显式建任务否则保持节点对话）、聚焦事项对话与自由对话。
  - 区分 `hasConcreteFixIntent`（明确 UI/代码修改动词）与宽泛 `hasHeavyTaskIntent`：自由对话中含具体修改意图（即便提及「飞书消息 / 今日简报」等关键词）、附带图片/文件/目录上下文，或处于 `local-deterministic` 时的非简报/非策略/非问候实质请求，自动走 `dispatchNewSessionTask` 分发 Agent 并同步切至「推进中」；纯简报询问（「帮我判断今天先处理哪几项」）仍留在秘书对话内回复。
  - 在「全部工作线」下按消息中提及的工作线名称自动推断 `targetLine`（同源对齐 `bot_hub._infer_target_line`）；若附件先前在默认工作线上传而 `targetLine` 经推断切换至另一项目线，派发前自动同源拉取并重新上传至 `targetLine`，在不削弱 `VEECO-PROD-002` 线间隔离的前提下避免 `403 附件不属于当前组织线`。
- **`workbench/agent_core.py`**：
  - `run_local_deterministic_turn` 在 `page_context == "bot"` 下前置剥离附件标记并新增 `_BOT_CONCRETE_FIX_RE`：带附件或具体修改类请求不再被简报关键词分支截胡，直接生成 `build` 候选任务草案并同步 `bot_matters`（遵守 `VEECO-PROD-001` 一键确认边界，卡片可直接在 Bot 流点击「去确认启动」）；修复 `_infer_draft_fields` 剥离 `[用户随本消息附带...]` 块避免污染标题；替换旧版无关联交付简报兜底为诚实的本地规则模式说明与 Bot 状态计数。
- **`workbench/bot_hub.py`**：同步放宽 `_TASK_INTENT_RE`，去除行首锚定，支持句中自然修改表达进入 A1 候选路由。
- **`tests/test_bot_hub.py`**：新增回归单测 `test_bot_free_chat_natural_fix_request_and_attachment_draft_instead_of_canned_briefing`（覆盖自然语言修改 + 截图起草、含「飞书消息」关键词的修改请求起草、纯简报查询保留简报以及问候/开放问答干净兜底）。

## 验证证据

- **离线单测**：`python3 -m unittest tests/test_bot_hub.py tests/test_agent_core.py tests/test_secretary_v4.py -v`（31/31 全通过）。
- **隔离 Playwright E2E**：在独立临时库与随机端口上实测 4 场景全通过——① 「帮我判断今天先处理哪几项」保持 Bot 简报对话；② 「全部工作线」下先粘贴截图再输入含 `veeco` 的修改请求，附件无 403 自动重归属 `veeco` 并派发至 `veeco`；③ 无附件但提及「飞书消息」的 UI 修改请求自动分发为任务；④ 原文「这个icon看着不知道是干嘛的，可以换成类似于chat agent那里的new chat吗？」在自由对话直接分发为任务。
- **快检**：`bash scripts/verify.sh --quick` 通过（88 个 Python 文件、39 个 JS/MJS 文件与全套 Node 测试全部通过）。
