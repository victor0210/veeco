# 告警派单去重与停止态退出执行中

## 根因

1. 早期告警派单通过 `task` 关联把原告警卡片的 `source_fingerprint` 改写为 `task:<id>`，后续同类告警按指纹找不到原卡，会在「急件」新建重复卡片。
2. `_sync_local_tasks_and_candidates` 对 `status == 'paused'` 的任务直接 `continue`，已手动停止的任务仍滞留在「执行中」分组。
3. 告警派单改为 `research_candidate` / `research_task` 关联后，候选阶段与执行阶段未做跨卡片去重；同时底层 `feishu_proxy_items` 保持 `pending`，任务停止或完成后旧告警会回弹为急件。

## 方案

- **单卡收敛**：确认 `research_candidate` 排查后，写入单调覆盖水位 `meta['alert_research_covered:<line>:<fp>']` 并将原告警源卡归档（在工作区 `archived` 视图自动折叠隐藏），侧栏仅保留「排查：…」单条排查任务卡片；候选阶段同步跳过已挂载到告警卡的 `research_candidate`，避免出现双条待拍板。
- **停止态退出**：`_sync_local_tasks_and_candidates` 遇到 `paused` 任务时将其对应事项卡迁入 `archived`，恢复运行后重新归位到「执行中」。
- **水位门控与历史自愈**：`_sync_feishu_items` 优先加载并自动回填历史告警排查任务的覆盖水位；排查任务推进期间吸收同类新告警不重开急件，停止或完成后仅放行 `updated_at > covered_until` 的新告警重开「急件」。
- **联动清理**：`mark_done` / `ignore` / `restore_matter` 同步处理 `research_candidate` 关联，防止忽略或结单后待确认草案泄漏到「待拍板」。

## 验证

- 运行 `tests/test_secretary_v4.py`、`tests/test_work_tracks.py` 与 `tests/verify_bot_dag_pause_dedup_ui.py`。
- 基于只读实时库的临时副本执行 `sync_matters_from_sources` + `build_workspace` 干跑，确认历史卡死项退出「执行中」且急件仅保留停任务后的新增告警。
- 执行 `scripts/verify.sh --ci` 并按 `VEECO-OPS-004` 后台延迟重启 `local.apliot.server` 后核验健康检查与数据库完整性。
