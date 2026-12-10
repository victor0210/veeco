# 2026-12-09 · 单阶段旁路拆解进度左右两侧对齐展示（方案 B）

- **问题定位**：单阶段任务（如 `flow="auto"` 且 `task_phases=["直接回复"]`）后端由 `workbench/task_todolist.py` 自动生成 `source: "heuristic"`、`mode: "shadow"` 的 3 步旁路清单，并在右侧事项列表与悬浮提示直接展示 `1/3`；但左侧详情页 `static/slash_plan.js` 原对单阶段 `source === 'heuristic'` 且 `<= 3` 项的清单静默返回空字符串，导致右侧有 `1/3` 进度而左侧完全看不到对应步骤。
- **核心改动**：
  - `static/slash_plan.js`：抽离并暴露 `resolveTaskTodolist(t, detail)`，移除单阶段启发式旁路清单的静默隐藏规则，统一按 `version`/`updated_at` 取最新清单并跳过 `archive`/`quick` 与 `plan_confirm` 态，使左侧 `.ap-todo-card` 与右侧进度口径完全一致。
  - `static/bot.js` & `static/app.css`：在左侧内嵌任务顶栏状态条（`.bot-core-sched-strip`）新增可点击的 `done/total 步` 胶囊按钮（`.bot-core-todo-pill`），优先合并 `/api/bot/matter/<id>` 返回的最新 `task_live.todolist` 供顶栏胶囊与正文 `.ap-todo-card` 同步渲染；点击胶囊（`botscrolltotodo`）平滑滚动定位到 `.ap-todo-card`（已完成折叠态自动展开）并触发亮/暗/Codex 主题均生效的高亮反馈（`.ap-todo-card.is-highlight`）。
  - `static/app.js` & `static/views.js`：`mergeTaskWithDetail()` 按 `todolist.version` / `updated_at` 保留较新清单；`_patchLiveAgentContainer()` 在 `.ap-todo-card` 从运行中 `<section>` 切换为已完成 `<details>` 时同步更新 `curMap` 节点引用，避免脱离节点残留。
  - `workbench/secretary_prep.py` & `workbench/secretary_graph.py`：统一跳过 `archive`/`quick` 流程的陈旧 `task_todolist` 行，保证右侧 `shadow_progress` / `one_line_meta` 与左侧 `task_live.todolist` 口径一致。
  - `tests/test_task_todolist.py` & `tests/verify_bot_single_task_live_ui.py`：新增单阶段清单左右口径一致单测（含 `quick` 隔离校验），补齐 Playwright E2E 校验（右侧 `1/3`、左侧顶栏 `1/3 步` 胶囊、左侧 `.ap-todo-card` `1/3` 与 3 条步骤行、点击胶囊联动及亮/暗/`390×844` 移动端对齐与无溢出）。
- **验证结果**：
  - **离线/合成回归**：`bash scripts/verify.sh --quick`（卫生/白名单/91 份 Python 语法/39 份 JS/MJS 语法/48 项 Node 单测）、`tests/test_task_todolist.py` 8/8、`tests/test_secretary_v4.py` 19/19、`tests/verify_bot_single_task_live_ui.py` 与 `tests/verify_bot_matter_parity_ui.py` 全部通过；2× 桌面亮色/暗色与 `390×844` 移动端真图复核对齐与层次清晰。
  - **常驻服务状态**：本地 `127.0.0.1:8765` `/health` 正常（服务进程已于后端改动后重启并加载最新 Python 模块），`.runtime/workbench.sqlite3` `PRAGMA integrity_check` 为 `ok`；实测 `/slash_plan.js`、`/bot.js`、`/app.css` 均已实时返回最新静态资源，刷新页面即生效。
