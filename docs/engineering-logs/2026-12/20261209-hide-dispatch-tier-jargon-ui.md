# 2026-12-09 · 移除 Veeco Bot 界面中的 L0/L1/L2/L3 内部调度档位标签

- **背景与目标**：
  - 用户反馈任务页顶栏与状态条中展示的 `L1 单体` / `L2 双步` / `L3 编排` 等内部调度术语难以理解，应直接从前端界面移除。
- **核心改动**：
  - `static/bot.js`：
    - 从单任务详情顶栏与状态条（`.bot-core-sched-strip`）以及多阶段 DAG 视图中彻底移除 `.bot-dispatch-tier-tag` 渲染；
    - 增强 `_botVisibleRowMeta()` 的内部调度术语兜底过滤（覆盖 `L0 极速` / `极速直出` / `L1 单体` / `单体追踪` / `L2 双步` / `双步闭环` / `L3 编排` / `协同` 等），并让 `_botMatterPreviewAttrs()` 的 `verify` 悬浮预览同样走 `_botVisibleRowMeta()` 清洗，防止旧数据回漏。
  - `workbench/secretary_prep.py`：保留 `dispatch_tier` / `dispatch_short_label` 字段以兼容既有 API 与调度决策，不再向展示摘要注入 `L0–L3` 术语。
  - `tests/verify_bot_single_task_live_ui.py`、`tests/verify_bot_collab_dag_ui.py`、`tests/verify_bot_panel_ux_ui.py`：新增并强化断言，确认单任务实时页、一键追加独立验收后、DAG 视图与右侧任务栏/悬浮预览卡片均零 `.bot-dispatch-tier-tag` 且不含 `L0/L1/L2/L3/单体/双步/编排` 文案。
- **验证结果**：
  - `node --check static/bot.js`、单测 `tests.test_p0_p1_shadow_dispatch` + `tests.test_secretary_v4`（25/25）及 Playwright 真图验证（暗色、浅色、`390×844` 窄屏）全部通过；
  - `bash scripts/verify.sh --ci`：卫生检查、白名单一致性、Python 91 文件语法、JS/MJS 39 文件语法、全部 Node 测试通过；Python 单测 551/552 通过（唯一失败项 `test_custom_agents_and_models.py::test_codex_binary_prefers_newer_semver_and_isolated_probe_home` 为 Codex CLI 探测逻辑的无关既有问题）；本机 `127.0.0.1:8765/bot.js`（`Cache-Control: no-cache`）已实时生效，刷新页面即见。
