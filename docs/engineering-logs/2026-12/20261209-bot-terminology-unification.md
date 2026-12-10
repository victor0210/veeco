# 2026-12-09 · 全局统一 Bot 术语（移除「秘书 / 总管 / 总控」）

- **术语映射**：将面向用户的「秘书 / Veeco 秘书」全局替换为「Bot / Veeco Bot」，将「主总管 / 总管 / 总控」统一替换为「主 Bot / 跨工作线全局调度」，与既有「全组 Bot / 子 Bot / Bot Group」体系保持一致。
- **全仓覆盖**：同步清理前端（`static/bot.js`、`static/bot_graph.js`、`static/app.js`、`static/agent.js`、`static/views.js`、`static/mobile_codex.js`）、后端（`workbench/bot_group.py`、`workbench/bot_hub.py`、`workbench/agent_core.py`、`workbench/agents.py`、`workbench/secretary_*.py`、`workbench/smart_routing.py`、`workbench/store.py`、`workbench/task_todolist.py`、`workbench/work_tracks.py`）与产品文档（`产品与技术设计.md`、`docs/双向学习.md`）；仅保留 `workbench/bot_group.py` 的旧文案迁移常量，以及 `workbench/secretary_prep.py` 中用于匹配外部飞书通知源名称的过滤规则。
- **存量库无损自动迁移**：`workbench/bot_group.py` 的 `migrate_legacy_master_copy()` 幂等升级未手动改名/改写的存量主 Bot 字段（`name`、`role`、`focus_title`、`status_label`、`private_context_json`、`bot_shared_memories` 与 `agent_threads`），不覆盖用户自定义名称。
- **离线回归与真机核验**：
  - 离线单测：`tests/test_bot_group.py`、`tests/test_bot_hub.py`、`tests/test_secretary_v4.py`、`tests/test_secretary_thread_isolation.py` 30 项全部通过；`tests/verify_bot_group_ui.py` 浅色/深色/390×844 窄屏实图复核通过。
  - 真机服务：本机常驻服务 `/health` 正常、`bot.js` 已输出新版「主 Bot」且零残留「秘书 / 总管 / 总控」；实库 `PRAGMA integrity_check` 为 `ok`，`bot_group_members` 与 `bot_shared_memories` 已完成自动迁移。
