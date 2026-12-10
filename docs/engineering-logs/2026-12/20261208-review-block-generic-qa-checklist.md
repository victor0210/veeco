# 验收阻断通用提炼为逐项待处理清单（模型无关 + Codex 桥接 + 轮次重置）

- **日期**：2026-12-08
- **分支**：`dev/pc`
- **关联模块**：`workbench/turn_distill.py`、`workbench/task_queue.py`、`workbench/store.py`、`workbench/agents.py`、`workbench/codex_client.py`、`workbench/server.py`、`static/slash_plan.js`、`static/office.js`

## 根因定位

1. **验收阶段绕过提问/拍板清单提炼（模型无关共性缺陷）**：`workbench/store.py` 中 `task_queue.detect_agent_question()` 仅在 `if not is_review:` 内执行；`workbench/agents.py` 仅在非验收阶段注入 `[VEECO_QUESTION]` 契约。当 `测试与验收` 阶段（`is_review=True`）拒绝并触发 `will_block=True` 时，仅将原始 Markdown 写入 `tasks.reason` 并置 `status='blocked'`，从未生成 `pending_question`，导致前端仅显示静态橙框「已停靠 · 需要你处理」而没有逐项可点选的 approve/handle 列表。
2. **长任务跨轮次累计 `rejected` 误触发立即阻断**：`workbench/store.py` 原先统计 `SELECT count(*) FROM events WHERE task=? AND kind='rejected'`（任务全生命周期累计），导致多轮长任务在历史累计拒绝 ≥ 3 次后，新一轮只要出现第 1 次可自动返工的验收缺项就直接跳过返工进入 `blocked`。
3. **Codex app-server 原生提问未桥接**：`workbench/codex_client.py` 对 `item/tool/requestUserInput` 服务端请求直接返回空 `{"answers": {}}`，未将结构化问题回传到 Veeco 提问卡片管道。

## 改动摘要

1. **通用零 API 验收阻断清单提炼**：在 `workbench/turn_distill.py` 新增 `extract_review_block_question()`，并在 `workbench/task_queue.py` 新增 `build_review_block_question()` / `build_tool_questions()` / `get_effective_pending_question()`，统一把任意引擎（Codex / Antigravity / Claude / DeepSeek）产出的验收阻断正文或结构化 `questions` 提炼为 `kind="review_block"` 的 `1 / N` 逐项可点选清单（兼容老的已阻断任务懒提炼与提交答复，同时排除系统超时/浏览器接管）。
2. **轮次级拒绝计数与全模型契约对齐**：`workbench/store.py` 按最新 `turn_user` / `resume` / `agent_answer` / `delivered` 之后的当前轮次统计 `rejected`，避免跨轮次污染自动返工配额；在 `will_block=True` 时保留 `status='blocked'` 与 `reason` 兼容性的同时持久化 `pending_question`。`workbench/agents.py` 在验收 JSON 契约中开放可选 `questions` 数组；`workbench/codex_client.py` 捕获 `item/tool/requestUserInput` 并通过 `requested_questions` 汇入通用 `agent_question` 通道。
3. **前端停靠态展示 Plan Mode 逐项审批停靠卡**：`static/slash_plan.js` 允许 `status === 'blocked'`（非浏览器接管）在底部输入框上方渲染 `.ap-qa-dock` 逐项翻页卡片；`static/office.js` 同步优化停靠提示文案，同时保持原留空发送恢复与手动补充输入兼容。

## 验证结论

- Python 回归单测（`tests/test_turn_distill_and_preflight.py`、`test_office.py`、`test_workflow_hub.py`、`test_wave1_usage_queue_handoff.py`、`test_work_tracks.py`）与全仓 `scripts/verify.sh --ci` 核验。
- Playwright 端到端真图核验 `blocked` 任务渲染 `1 / 2` 逐项审批停靠卡、逐项点选并一次提交 `/api/task/question/answer` 恢复为 `queued`。
