# 2026-12-09 · 任务调度双维度智能路由与静默并入轻提示

- **核心取舍（相关性 × 写冲突概率双维度判别，拒绝暴力按同项目合并）**：
  - 在 `workbench/collab.py` 中新增 `decide_silent_routing()`、独立写冲突概率打分 `conflict_score`、`is_readonly_inspection()` 只读验收识别与 `_has_unrelated_scope_anchor()` 跨模块防误并护栏，并将多轮长任务的最近两轮 `turn_user` / `material` 纳入 `task_context_cards` 信号提取，避免第 28 轮改动的子组件因未出现在首轮描述里而漏匹配。
  - **四象限分流**：
    1. **只读验收 / 提问（`conflict_score = 0`）**：绝不并入或阻塞，独立快跑并自动挂载 `context_ref` 注入进行中任务上下文；
    2. **高相关 + 高写冲突概率（`relevance ≥ 0.52` 且 `conflict ≥ 0.55`，或唯一进行中 `build` 任务的无跨模块指代修正）**：静默并入目标任务下一轮队列（`task_queue`），并在 `POST /api/candidate/run` 通过 `auto_merge_req:<line>:<request_id>` 保证幂等不重复入队；
    3. **不同任务/明确另开但撞同一活跃文件或串行仓库（`conflict_score ≥ 0.70`）**：不混上下文，独立建任务并自动置为 `waiting (dep:<peer_id>)`，前置任务完成后由 `on_task_finished` 自动唤醒接续；
    4. **同项目不同模块 / 新交付文档 / 跨组织线**：保持 `independent` 独立并行，不因在同一项目或带有「顺手 / 这个页面」等口语词就暴力合并。
- **队列附件与轻提示闭环**：
  - `workbench/task_queue.py` 与 `workbench/store.py` 打通队列项 `attachment_ids` 透传：中段消费时自动绑定到 `material` 事件，末段收尾时自动带图触发 `continue_task` 续跑下一轮；`collab.merge_into_task` 对 `running` / `publishing` 任务统一改为走 `task_queue.enqueue_message`。
  - `workbench/server.py`、`workbench/bot_hub.py`、`static/app.js`、`static/bot.js`、`static/mobile_codex.js` 与 `static/app.css` 贯通 `collab_strategy: "auto"`，在静默并入或冲突串行后输出轻提示（Toast + Bot 对话轻说明 + 卡片 `+N 排队` 徽标），不弹窗打断。
- **验证记录**：
  - 单元测试：`tests/test_silent_auto_merge.py`（6/6）、`tests/test_wave1_usage_queue_handoff.py`（8/8）、`tests/test_bot_hub.py`（7/7）、`tests/test_workbench.py`（13/13）、`tests/test_artifacts_and_collab.py` + `tests/test_collab_governance.py`（18/18）、`tests/test_p0_p1_shadow_dispatch.py` + `tests/verify_bot_task_followup_ui.py`（4/4）全部通过。
  - 前端语法与 E2E：`node --check static/app.js static/bot.js static/mobile_codex.js`、`py_compile` 与 Playwright `tests/verify_silent_collab_ui.py`（`silent_links=1, detail_links=1, geom=0px`）全部通过。
  - 常驻服务核验：本机 `127.0.0.1:8765`（PID 19800）已于改动后重启加载最新代码，`/health` 返回 `ok: true`。
