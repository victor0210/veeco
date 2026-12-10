# 2026-12-07 轻量长期任务跟进层（Phase 1）落地与全端验收

## 背景与核心取舍

- **痛点**：多轮长期任务（或拆出多个分支的轻量项目）在单轮交付后状态转为 `done`，已读后失去侧边栏状态灯，很快被高频新对话冲走；点回来时仅靠首句口语标题难以快速 Resume。
- **架构选型**：
  1. **正交双状态解耦**：新增独立增量表 `work_tracks` 与 `work_track_items`（零修改 `tasks` / `candidates` / `agent_threads` 原表，保持 `PRAGMA user_version=5` 与 `master` 随时回切无损，满足 `VEECO-COLLAB-003`）。业务跟进态（`waiting_me` / `active` / `waiting_ext` / `done`）与底层执行机态完全解耦。
  2. **单一实体自然生长 + 2 层上限**：0 子项时呈现为单任务；1+ 子项时生长为轻量项目，支持子项三态循环（`todo → doing → done`）及一键拆出独立子会话（`direct` 或遵循 `VEECO-PROD-001` 的 `candidate` 人工确认流）或关联同项目已有会话；强制同组织线隔离（`VEECO-PROD-002`）与最大 2 层防环约束。
  3. **零后台烧费的 Resume 预填**：直接复用 `turn_distill._extract_prose_summary_parts()` 与 `_extract_todo_from_prose()` 在 `<20ms` 内本地提取进展、下一步、候选子项与关键锚点；后续新轮次仅通过 `has_stale_summary` 点亮弱提示点，绝不自动覆盖用户手写备注。
  4. **单行吸顶折叠 Resume 条**：桌面与移动端默认收起为 1 行吸顶轻条（`<= 48px`），与 `.session-stream` / `.session-composer-box` 像素级等宽对齐（误差 `<= 1.5px`）；移动端点击以底部 Sheet（`#mcTrackSheet`）承接编辑与子任务操作。

## 实现中的真实踩坑与修复

1. **`agent_messages.id` 为十六进制 UUID 而非自增整数**：初始 `_latest_turn_ref` 对 `agent_messages` 使用 `int(MAX(id))` 导致对话线程（`thread`）开启追踪时抛出 `ValueError`；已统一改为 `MAX(rowid)` 并以 `ORDER BY rowid DESC` 读取最新助手消息，并固化至 `tests/test_work_tracks.py`。
2. **移动端快照漏挂 `track` 轻摘要**：`workbench/server.py:mobile_snapshot()` 已拉取 `tracks_map` 但未挂入 `tasks[]` 与 `agent_threads[]`，已补齐并在 HTTP 单测中同时断言 `/api/state` 与 `/api/state?scope=mobile`。
3. **亮色模式下深色悬浮 Resume 卡片对比度问题**：Playwright 真图复核发现 `#apPreviewCard` 恒为深色浮层，原本引用 `var(--ink)` 的「下一步」文案在亮色模式下呈暗字配暗底；已改为 `.ap-tooltip.is-card` 作用域下的显式高对比柔白配色并复核重截确认清晰。
4. **后台轮询保护**：在 `static/app.js` 轮询静默补丁门卫中纳入 `.trk-resume-wrap`、`.trk-inline-confirm`、`#mcTrackSheet` 与 `#apTrackPopover`，防止用户在恢复条就地输入主题/进展/子任务时被 2s 轮询打断焦点。

## 验证证据

- **离线单测与全量门禁**：
  - `PYTHONPATH=. python3 -m unittest tests/test_work_tracks.py -v`：4/4 通过（覆盖 Schema 完整性、零成本预填、幂等开启、乐观锁 `409`、跨线 `403` 拦截、2 层防环、`candidate`/`direct` 拆分与级联清理、双端快照 HTTP 接口）。
  - `bash scripts/verify.sh --ci`：通过（75 个 Python 文件语法、30 个 JS/MJS 语法、18 项 Node 单测、352 项 Python 单测、CSP/裸 `<select>`/三端白名单/仓库卫生门禁全绿）。
- **Playwright 端到端与真图视觉自检**：
  - `PYTHONPATH=. python3 tests/verify_work_tracks_ui.py`：通过（桌面亮色/暗色 + 弹层 + `我的待办 → 长期跟进` + `390×844` 移动端抽屉与底部 Sheet 共 7 张真图人工审图通过；零 console/page error、零裸 `<select>`、零内联 `style=`、恢复条与输入卡对齐误差 `<= 1.5px`、移动端零横向溢出）。
- **常驻服务实测与恢复**：
  - 变更前已确认本机 `http://127.0.0.1:8765/health` 返回 `{"ok":true}` 且 `.runtime/workbench.sqlite3` `PRAGMA integrity_check = ok`；按 `VEECO-OPS-004` 通过脱离父进程的后台延迟脚本触发 `launchctl kickstart -k gui/$(id -u)/local.apliot.server` 自动重载生效。
