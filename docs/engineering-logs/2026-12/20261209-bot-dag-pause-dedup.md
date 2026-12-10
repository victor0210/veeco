# 2026-12-09 · 多阶段 DAG 内嵌视图去重顶部「暂停」按钮与双端状态同步

- **问题定位**：多阶段 DAG 任务详情内嵌当前节点对话视图（`!isPano && canEmbedNodeCore && !composerTargetsMatter`）同时显示顶部标题栏「暂停」按钮（`botnodecontrol` → `/api/bot/matters/{mid}/nodes/{nid}/control`）与底部输入框圆形停止按钮（`stoptask` → `/api/task/action`，`action='stop'`）。两者在绑定同一真实任务时最终效果一致（均将 `tasks.status` 置为 `paused`、清空租约并取消底层执行进程），属于重复入口；且此前由底部停止/恢复后，自动投影 DAG 节点的暂停态文案与缓存容易残留。
- **核心改动**：
  - `static/bot.js`（`_renderTrackingRightHtml`）：增加 `showTopNodeCtrl = isPano || !canEmbedNodeCore || composerTargetsMatter` 条件，仅在底部无对应节点停止/恢复入口的全景拓扑（显示「暂停本节点」）、非内嵌虚拟节点或已切至整条事项全局调度模式时渲染顶部节点控制按钮，直连节点内嵌态移除顶部重复「暂停」按钮。
  - `static/app.js`（`stopTaskById`）：底部停止按钮触发后，在 `bot`/`today` 页同步静默刷新 `loadBotWorkspace()` 与 `loadBotMatterDetail()`，确保顶部 DAG 节点状态立即切换为暂停态。
  - `workbench/secretary_graph.py`：关联真实任务的 DAG 节点统一直接以 `tasks.status` 派生 `paused`/`running`（避免手动暂停覆盖表导致从底部恢复后卡在 `paused`），补齐 `paused` 阶段进度标签「已暂停」，并将关联任务节点的暂停提示文案更新为「已手动暂停，在下方发送说明或留空回车即可继续」。
  - `tests/test_secretary_v4.py` & `tests/verify_bot_dag_pause_dedup_ui.py`：新增 `test_stoptask_syncs_auto_projected_dag_node_paused_label` 单元测试与 Playwright E2E 脚本，覆盖直连内嵌态（深/浅色）、全局调度切换、全景模式保留「暂停本节点」、底部停止及留空恢复全链路。
- **验证结果**：
  - **语法与单测**：`node --check static/bot.js static/app.js`、`python3 -m py_compile` 及 `PYTHONPATH=. python3 -m unittest tests.test_secretary_v4`（20/20）全部通过。
  - **离线 Playwright E2E 与真图复核**：`PYTHONPATH=. python3 tests/verify_bot_dag_pause_dedup_ui.py` 通过，目视核验深色/浅色内嵌态、全景态与停止后截图，确认顶部重复「暂停」已移除、全景态保留「暂停本节点」、底部停止后 DAG 节点与提示文案同步切换且无控制台报错。
  - **本机常驻服务核验**：`app.py serve`（`127.0.0.1:8765`，启动于 `23:40:54`，晚于代码更新时间）`/health` 返回 `ok: true`，`/bot.js` 已实时下发 `showTopNodeCtrl` 新逻辑，`.runtime/workbench.sqlite3` 只读 `PRAGMA integrity_check` 为 `ok`。
