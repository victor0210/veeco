# Bot 交付验收分级策略（档位 A · 默许通过免点疲劳）

- **日期**：2026-12-09
- **范围**：`workbench/bot_hub.py`、`workbench/secretary_store.py`、`workbench/secretary_prep.py`、`workbench/secretary_graph.py`、`workbench/server.py`、`workbench/store.py`、`static/bot.js`、`static/app.css`、`tests/test_secretary_v4.py`、`tests/verify_bot_completed_verify_ui.py`、`tests/verify_bot_panel_ux_ui.py`

## 1. 背景与痛点

此前所有 `status='done'` 任务在 24 小时内均无差别进入「待处理 → 待验收（`todo/verify`）」并计入 `待处理` 红点，导致高频连续下发任务时，纯问答与常规本地迭代快速堆积在待验收列表，造成点击疲劳。

## 2. 方案与关键取舍（档位 A · 稳妥）

1. **三类完成态自动分流（`classify_done_task_verification`）**：
   - **纯问答直出（`direct_qa`）**：`flow='quick'` / `L0` / 无修改意图的纯咨询问答，完成后直接归档进「已完成」并打标 `问答直出`，永不计入待验收或红点。
   - **常规本地交付（`implicit_pass` · 默许通过）**：常规 UI/代码修改、修 bug、文档等，落入无红点的轻量分区 `todo/recent_done`（「近期交付 · 默许通过」），**不计入 `待处理` 与顶部徽标数**；用户打开查看（会话页或 Bot 详情页被动读 `ack:task:`）或超过自动归档窗口（默认 2 小时，可配 `1/2/4/24h`）无追问后，自动归档进「已完成」并打标 `默许通过`。支持一键「全部归档」或单条「移入待验收」。
   - **强待验收（`strict_verify` · `todo/verify`）**：仅在命中以下三类信号时进入并计入 `待处理`：
     1. **高风险（`high_risk`）**：含外部交付目标或命中 `_HIGH_RISK_RE`（生产配置/上线发布/删库/资金/凭据等，排除纯概念问答）；
     2. **交付留尾待核验（`pending_verify`）**：交付正文含真实未闭环人工核验项（过滤「无待验证事项」「本轮仅澄清」等否定句）；
     3. **用户显式要求（`explicit`）**：任务正文/追问含「做完等我验收 / 别自动归档」等指令，或手动点击「移回/移入待验收」写入 `verify:explicit:*` 锁定（跨刷新/超时均不自动沉底，直至显式验收）。
2. **习惯与规则页可配置（零裸 `<select>`）**：
   - 在 `veeco_bot:config` 增量新增向后兼容的 `verify_policy`（`mode: 'tier_a' | 'tier_b' | 'all'`、`auto_archive_hours: 1 | 2 | 4 | 24`）。
   - 规则页顶部新增「交付验收策略」卡片，使用 `richPicker` 切换档位与自动归档窗口。
3. **关键踩坑与修复**：
   - `secretary_store.VALID_SUB_BUCKETS` 需同步白名单 `recent_done`，否则 `upsert_matter` 会回退为 `decision`。
   - `secretary_prep._attach_node_previews` 对非 `tracking` 事项不应以 `done/total` 覆盖 `高风险 / 待核验 / 要求验收` 原因标签。
   - `secretary_graph.ensure_auto_projected_graphs` 需覆盖 `recent_done`，确保多阶段常规任务完成时 DAG 节点同步刷新为 `done`。

## 3. 验证证据

- **离线/合成回归**：
  - `python3 -m unittest tests.test_secretary_v4 -v`：14/14 通过（含新增 `test_tier_a_done_task_verification_triage_and_policy_modes` 与被动/显式 ack 回归）。
  - `tests/verify_bot_completed_verify_ui.py` 与 `tests/verify_bot_panel_ux_ui.py`：Playwright 亮/暗/`390×844` 移动端实渲与真图自检全部通过。
  - `bash scripts/verify.sh --ci`：全仓语法、白名单一致、CSP/裸 `<select>` 检查与全量测试通过。
- **常驻服务重启核验**：
  - 变更落地后按 `VEECO-OPS-004` 通过脱离父进程的延迟重启触发 `launchctl kickstart -k` 重载 `local.apliot.server`。
