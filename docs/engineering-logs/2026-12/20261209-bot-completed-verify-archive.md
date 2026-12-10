# 秘书右栏待验收与「已完成」归档弱化展示

秘书工作台此前把主工作台/刘海的被动已读（`ack:task:`）混入待验收过滤，导致会话里已交付的任务一旦被点开查看就被自动清出「待处理 → 验收」，且归档后的已验收事项在右栏没有弱化汇总入口。

本次完成四处改造：
1. **已读与验收解耦**：`workbench/secretary_prep.py` 的 `_acked_done_set()` 仅读取显式验收标记 `ack:done:<task_id>`，不再把被动已读 `ack:task:` 当成已验收；`/api/task/ack` 仅在显式携带 `verify: true`（Web 移动端 `static/mobile_codex.js` 与 iOS 端 `ios/VeecoMobile/Sources/VeecoAPIClient.swift` 验收按钮已同步透传 `verify: true` + `verify_source: "manual"`）时归档事项并记录验收来源。
2. **验收来源标签（手动验收 / 智能验收）**：新增 `verify:matter:<id>` 与 `verify:source:<task_id>` 元数据，区分 `manual`（`手动验收`）与 `secretary_auto`（`智能验收`，预留 `auto_verify_matter()` 入口），支持 `reopen_verify` 一键移回「待处理 → 验收」；`delete_task()` 同步清理相关元数据。
3. **右栏底部「已完成」折叠弱化区**：`static/bot.js` 与 `static/app.css` 在「待处理（全部/验收）」和「推进中」底部增加默认折叠的「已完成」分组（标题简短、低对比度灰化行、区分 `手动验收` / `智能验收` 胶囊、默认展示 10 条可展开全部）。
4. **多节点（L2 DAG）与单任务详情对齐**：`_renderTrackingRightHtml()` 补齐归档事项标题栏验收来源标签与 `验收通过并归档` / `打回继续改` / `移回待验收` 操作行，并修正 `.bot-single-acts` 左对齐（`margin-left: 0`）。

验证（离线/合成回归）：`bash scripts/verify.sh --quick`（含 Hygiene、三端白名单、Python/JS 语法、CSP/零裸 `<select>` 与全量 Node 单测）、`swiftc -parse ios/VeecoMobile/Sources/VeecoAPIClient.swift`、8 组关联 Python 单测（`test_secretary_v4` / `test_bot_hub` / `test_bot_group` / `test_office` / `test_p0_p1_shadow_dispatch` / `test_secretary_thread_isolation` / `test_line_context` / `test_work_tracks`）以及 4 套 Playwright E2E（`verify_bot_completed_verify_ui` / `verify_bot_ui` / `verify_bot_task_followup_ui` / `verify_bot_single_task_live_ui`，含暗色展开/详情、亮色、移动端 `390×844` 实渲真图复核）全部通过。
真机实测：`.runtime/workbench.sqlite3` 只读 `PRAGMA integrity_check = ok`，后端常驻服务按 `VEECO-OPS-004` 通过脱离后台脚本延迟自动重启生效。
