# 2026-12-07 · 团队协作折叠区自动收起与 `/api/state` ETag 稳定性修复

- **适用版本 / 分支**：`v0.1.2` · `dev/pc`
- **涉及模块**：`static/team.js`、`static/views.js`、`workbench/work_tracks.py`、`tests/test_work_tracks.py`、`tests/verify_team_fold_ui.py`

## 关键取舍

| 取舍 | 原因与影响 |
| --- | --- |
| 在 `teamState.openFolds` 中记录折叠状态，并在折叠元素上同步挂 `data-team-fold` + `data-disclosure` | `<details>` 的 `toggle` 事件不冒泡，在 `team.js` 使用捕获阶段监听即可跨整页 `render()`、跨二级 Tab（`teamsection`）与暗/亮主题切换持久保留展开与收起状态。 |
| `static/views.js` 的 `disclosures` 恢复从开态数组改为 `Map<key, boolean>` | 仅同步已挂载过的 `[data-disclosure]` 元素状态，避免新渲染出的默认 `open` 折叠块（如 `sched-group`）在首次切页时被误判为未打开而强制收起。 |
| 在 `work_tracks.tracks_summary_map()` 对 `/api/state` 摘要中的 `idle_seconds` 按小时/天取整（非遗忘态归 `0`），保留 `_enrich_track_row()` 原始秒数 | 前端仅在 `is_forgotten=true` 时展示 `Xh未动` / `X天未动`；取整后消除 `/api/state` 每秒必变的 ETag 缓存击穿，恢复 `304 Not Modified` 命中率。 |

## 真实踩坑与恢复办法

| 观察 | 根因与防回归措施 |
| --- | --- |
| 展开团队协作收件箱中的「最近已处理的询问」后 1–8 秒内自动收起 | 1) `team-recent-fold` 与同页多个 `<details>` 未纳入 `data-disclosure` 或状态持久化，每次 `render()` 重写 `root.innerHTML` 都会重置为收起态；2) `tracks_summary_map()` 每秒递增的 `idle_seconds` 使 `/api/state` 的 SHA-256 ETag 每次轮询都失效，即使无任何业务变更也会每 1.5s–8s 触发一次全量 `render()`。已补全 `test_tracks_summary_map_quantizes_idle_seconds_and_preserves_state_etag` 与 `tests/verify_team_fold_ui.py` 回归拦截。 |

## 验证证据

- **离线 / 自动化回归**：
  - `node --check static/team.js && node --check static/views.js`
  - `python3 -m unittest tests/test_work_tracks.py tests/test_team.py`（17 项单测通过，含 `/api/state?lite=1` 连续请求 `304` 校验）
  - `python3 tests/verify_team_fold_ui.py`（隔离临时库 Playwright E2E + 亮/暗色与 `390×844` 移动端真图视觉自检通过）
- **真机 / 本机运行库核验**：
  - 本机 `.runtime` 实库只读 `snapshot()` 间隔 2.1s 连续调用 ETag 完全一致（`Diff keys: []`）、`PRAGMA integrity_check = ok`、`http://127.0.0.1:8765/health` 返回 `{"ok":true}`；按 `VEECO-OPS-004` 通过脱离父进程的后台延迟脚本触发 `local.apliot.server` 重启生效。
