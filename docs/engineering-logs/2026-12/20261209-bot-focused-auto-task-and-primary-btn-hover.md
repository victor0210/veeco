# 2026-12-09 · Veeco 秘书聚焦态放宽自动建任务规则与暗色主按钮 Hover 对比度修复

- **适用版本 / 分支**：`v0.1.2` · `dev/pc`
- **涉及模块**：`static/app.js`、`static/bot.js`、`static/app.css`、`workbench/agent_core.py`、`workbench/bot_hub.py`、`tests/test_bot_hub.py`

## 现象与根因

1. **秘书页聚焦态（Focused Matter）自动识别建任务过严**：用户选中左侧某条事项（如「信息」桶低优通知）后，在底部输入框发送截图或提出实质问题时，容易被当作聚焦卡片普通对话或 `local-deterministic` 聚焦卡片回显，未像公共 Chat 区那样自动派发/起草任务；同时前后端对「这条怎么处理比较合适？」这类聚焦卡片分诊短问与实质问题的边界未完全对齐。
2. **暗色模式下主按钮悬停黑底黑字**：`static/app.css` 全局规则 `button:hover { background: var(--bg-hover) }`（权重 `0,1,1`）覆盖了 `.bot-btn-primary`（`0,1,0`）的浅色背景 `var(--bot-ink)`，导致暗色模式鼠标悬停「捞回待处理（记住规则）」等主按钮时背景变暗而文字保持深色 `var(--bot-bg)`，几乎不可读。

## 关键改动

- **`static/app.js`**：
  - 秘书页聚焦事项态（非 DAG 节点插话）下，附带截图/文件、上下文引用、缺陷异常反馈（`hasDefectReportIntent`）或实质性排查/提问（`hasProblemOrQuestionIntent`）自动路由至 `dispatchNewSessionTask` 建任务执行。
  - 新增 `isBotFocusedCardTriage` 与后端 `_BOT_FOCUSED_CARD_TRIAGE_RE` 对齐，保留「这条怎么处理比较合适？ / 该怎么回？」等卡片分诊短问、策略指令、纯简报查询与 DAG 节点插话留在对话内，避免误建任务。
- **`workbench/agent_core.py` & `workbench/bot_hub.py`**：
  - 后端 `run_local_deterministic_turn`、`dispatch_message` 及 `_PAGE_CONTEXT_HINTS["bot"]` 同步放宽聚焦态带截图/缺陷反馈/实质问题的建任务草案识别，并保留 `_BOT_FOCUSED_CARD_TRIAGE_RE` 聚焦卡片分诊与 DAG 节点插话边界。
- **`static/bot.js`**：
  - 聚焦事项输入框占位文案明确提示「围绕当前事项发消息，发截图或提问题会自动建任务…」。
- **`static/app.css`**：
  - 提升 `.bot-btn-primary, button.bot-btn-primary` 及其 `:hover` / `:active` / `:focus-visible` 规则权重并显式锁定 `background: var(--bot-ink)`、`border-color: var(--bot-ink)` 与 `color: var(--bot-bg)`，消除暗/亮色悬停反色对比度缺陷。

## 验证证据

- **离线单测**：`python3 -m unittest tests/test_bot_hub.py tests/test_agent_core.py tests/test_secretary_v4.py -v` 全通过（含 `test_bot_focused_matter_attachment_and_question_auto_draft_task`）。
- **隔离 Playwright E2E + 真图自检**（独立临时 Store + 随机端口）：
  - 暗色模式静息 & Hover、亮色模式 Hover 下「捞回待处理（记住规则）」主按钮均为高对比度（暗色 `rgb(244,244,246)` / `rgb(17,17,19)`，亮色 `rgb(20,20,23)` / `rgb(255,255,255)`），真图 `read_file` 目视确认清晰。
  - 聚焦 `info` 事项后实测 3 场景：①「这条怎么处理比较合适？」走 `/api/agent/chat` 留卡片分诊；②「我在这里提的问题不会自动识别生成任务处理吗？感觉跟公共chat区域不太一样呢？」自动走 `/api/candidate/run` + `/api/bot/thread/record-task` 建任务并留在秘书页；③ 附带 PNG 截图 +「看看这个按钮」自动走 `/api/candidate/run` + `/api/bot/thread/record-task` 建任务。
- **工程快检**：`bash scripts/verify.sh --quick` 通过。
