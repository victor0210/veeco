# 2026-12-09 — 多会话并发卡顿四项核心优化与 Bot「筛选事项」菜单扁平去重

## 背景与现象

1. **多会话并发卡顿**：当进行中会话数达到 8–10+ 时，客户端与服务端存在四类叠加瓶颈：
   - **动画重绘风暴**：每个运行中行内嵌多节点 SVG `stroke-dashoffset` / 4 点矩阵动画，且失焦窗口下部分动效持续运行，拉高 Renderer 与 GPU 合成线程占用；
   - **嵌入式浏览器页签常驻不回收**：`desktop/electron/main.js` 此前对所有嵌入式 `WebContentsView` 一律关闭 `backgroundThrottling` 且无闲置/上限回收，后台历史页签持续消耗内存与定时器；
   - **高频 GET 抢占 SQLite 全局写锁**：`/api/bot/v4/workspace` 每次轮询都调用 `store.tx()` 跑全量 `sync_matters_from_sources`，`/api/bot/group`、`/api/bot/thread`、`/api/bot/group/members/<id>/thread` 在稳态下也进入写事务；此外 `my_workflows.ensure_schema()` 在 `store.read()` 内执行 `db.executescript(SCHEMA)` 触发隐式提交与写锁；
   - **热点快照重复序列化**：多端/多标签轮询 `/api/state?lite=1` 与 `/api/bot/v4/workspace` 每次均重复拼装并序列化整包 JSON（未复用近期快照与 `ETag` 304）。
2. **「筛选事项」菜单冗余**：在仅存在单个进行中细类（如 10 条全部为 `执行中`）时，菜单同时出现 `仅进行中 (10)` 与 `执行中 (10)`，与 `全部事项` / 子类形成语义与计数重复。

## 关键改动

1. **高并发动画降载与失焦暂停**：
   - `static/views.js`：`_syncRunningLoadDataset()` 在进行中任务/追踪事项 `>= 3` 时于 `<html>` 设置 `data-running-load="high"`。
   - `static/app.css` + `static/bot.js`：`html[data-running-load="high"]` 取消非悬停/非激活列表行的主线程 `stroke-dashoffset` 重绘，改为 12s 周期的全帧率平滑间歇动效（`lo-*`，约 3.1–3.8s 完整多幕 GPU `transform`/`opacity` 动画 + 约 8.2–8.9s 平静休止，零 `steps()`、按 `is-phase-0..3` 四相错峰轮动，悬停/选中恢复持续动画；分组旋转图标 `.bg-st-ico.is-running` 降频为 `1.45s linear`）；`html.is-win-unfocused` 补齐 Bot 头像、思考动效、实时语义图标、`.bg-st-ico.is-running` 与 `.tb-island-dot.is-run` 暂停规则。
2. **Electron 嵌入式页签动态节流与闲置回收**：
   - `desktop/electron/tab_state.js`：新增 `selectIdleTabsToReclaim()`（默认上限 8 个活跃页签、闲置 15 分钟、空闲空白页 2 分钟、Agent 刚触达 2 分钟保护期），优先回收过期空白页与临时本地测试页，保护当前活跃页、加载中与发声页签。
   - `desktop/electron/main.js`：创建页签改为按活跃/Agent 触达态动态初始化 `backgroundThrottling: !startHot`，通过 `syncEmbeddedTabThrottling()` 与 30s 定时巡检同步节流并执行 `reclaimIdleEmbeddedTabs()`。
3. **去除 GET 写锁并补齐快照缓存**：
   - `workbench/store.py`：新增 `write_version` 与跨连接/WAL 感知的 `db_fingerprint()`（结合 `write_version` 与主库/`-wal` 文件 `mtime_ns`/`size`），并将 `my_workflows.SCHEMA` 纳入启动建表。
   - `workbench/my_workflows.py`：`ensure_schema()` 改为先只读查 `sqlite_master`，已建齐三表时直接返回，杜绝 `GET` 读路径触发隐式 DDL 写锁。
   - `workbench/secretary_prep.py`：`sync_matters_if_needed()` 基于 `db_fingerprint()` 与 15s 安全窗口 + SLA 超时只读预检，稳态轮询跳过 `store.tx()`。
   - `workbench/server.py` + `static/bot.js`：`/api/bot/group`、`/api/bot/thread`、`/api/bot/group/members/<id>/thread` 稳态全走 `store.read()`；为 `/api/state`（TTL 2.0s）与 `/api/bot/v4/workspace`（TTL 2.5s）新增基于 `db_fingerprint()` + `live_activity_version()` 的内存字节缓存与 `ETag` / `304 Not Modified` 短路，并在前端 `loadBotWorkspace()` 接入 `_fetchBotWorkspacePayload()` 自动携带 `If-None-Match` 命中 304 跳过 `JSON.parse` 与重绘。
4. **「筛选事项」扁平去重**：
   - `static/bot.js`：`_buildBotFilterMenuOptions()` 保留 `全部事项` + 所有非空细类；`仅待处理` / `仅进行中` 聚合项仅在该桶存在 `>= 2` 个非空子类且总数小于 `全部事项`（或当前正选中该聚合项）时展示，彻底消除 `仅进行中 (10)` 与 `执行中 (10)` 重复项。

## 验证结果

- **离线/合成回归**：
  - `python3 -m unittest tests/test_perf_optimizations.py tests/test_browser_pool.py tests/test_work_tracks.py`：43/43 通过（含稳态 GET 零 `store.tx()` 断言、外部连接变更通过 `db_fingerprint()` 立即失效快照缓存、`ETag` 304 命中、修复 `test_work_tracks.py` 短 TTL 测试会话触发 `_maybe_renew_session` 异步续期竞态，以及 Electron 动态节流契约检查）。
  - `node --test tests/electron_tab_state.test.cjs`：10/10 通过（含 `selectIdleTabsToReclaim` 空白页/闲置 TTL/LRU 上限与活跃/发声/Agent 保护期用例）。
  - `PYTHONPATH=. python3 tests/verify_bot_ui.py`：通过（含 `_buildBotFilterMenuOptions` 四组去重边界用例、`data-running-load="high"` 切换断言及亮/暗双色与 `390×844` 视觉自检）。
  - `PYTHONPATH=. python3 tests/verify_bot_high_load_motion_ui.py`：通过（验证 7 类语义图标在高并发态下使用 12s 周期全帧率平滑 GPU 动画、零 `steps()`、零 `stroke-dashoffset` 重绘、四相错峰轮动、失焦暂停、`prefers-reduced-motion` 降级与悬停恢复持续动效）。
  - `bash scripts/verify.sh --ci`：Hygiene / 白名单 / CSP / 裸 `<select>` / 91 个 Python 语法 / 39 个 JS·MJS 语法 / 全量 Node 测试全绿；Python 全量 576 项中本改动相关及其余 575 项全绿（仅 `tests/test_bot_rail_search.py` 1 项受 `dev/pc` 同期 `quick` 流排除 `active_step_title` 改动影响，属非本任务变更）。
- **真机/常驻服务实测**：
  - 本机 `.runtime/workbench.sqlite3` `PRAGMA integrity_check` 为 `ok`；常驻后端 `local.apliot.server`（`/health` `ok`，实测已对外提供最新 `/bot.js`、`/views.js`、`/app.css`）与已重新打包的 `Veeco.app`（`app.asar` 含 `selectIdleTabsToReclaim` / `reclaimIdleEmbeddedTabs` / `syncEmbeddedTabThrottling`）均在线运行。
