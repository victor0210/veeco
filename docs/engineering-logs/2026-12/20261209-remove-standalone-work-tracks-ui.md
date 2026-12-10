# 移除独立「未竟事项」管理 UI 模块（保留 Veeco Bot 底层复用）

- 日期：2026-12-09
- 分支：`dev/pc`
- 关联范围：`static/index.html`、`static/views.js`、`static/app.js`、`static/agent.js`、`static/mobile_codex.js`、`static/app.css`、`tests/verify_work_tracks_ui.py`

## 1. 背景与取舍

随着 Veeco Bot（v4 工作区、事项前置消化与「未竟追踪」分组）升级上线，此前单独设计的「未竟事项」前端管理模块与 Bot 能力重叠，在侧边栏、顶部栏与会话顶部造成重复入口与视觉噪音。

按需求边界执行**精准剥离**：

1. **完整移除独立「未竟事项」管理 UI 与交互**：
   - 左侧栏 `#sbTracked` 独立「未竟事项」区块、刷新雷达按钮、查看全部抽屉入口及计数；
   - 顶部栏 `记为未竟`（`.tb-track-pill`）按钮；
   - 会话顶部固定 Resume 续做条（`.trk-dock-host` / `.trk-resume-bar` / `.trk-inline-confirm`）；
   - 右侧/弹层独立未竟管理面板（`#apTrackPanel`）与移动端未竟抽屉/面板（`.mc-drawer-tracked`、`#mcTrackSheet`、`mtrack*` 命令）；
   - 侧边栏条目右键菜单与会话 `...` 更多菜单中的未竟操作（`加入未竟事项`、`暂缓 (Hold)`、`标为已完成`、`取消此未竟事项`、`重新纳入未竟事项`、`展开/收起跟进卡`、`标记跟进已闭环`）；
   - 侧边栏筛选菜单中的 `仅看未竟事项`（`statusFilter: 'tracked'`）；
   - `todayView()` 中的独立未竟卡片区块（`.trk-today-card` / `todayTracksCache`）；
   - `static/app.css` 中对应的全部独立 `.trk-*` / `.sb-tracked*` / `.tb-track*` / `.mc-drawer-tracked*` 样式。
2. **完整保留 Veeco Bot 依赖与向后兼容层（不动）**：
   - 保留 `workbench/work_tracks.py`、`work_tracks` / `work_track_items` SQLite 表、`work_tracks_radar` 后台轮询与 `/api/tracks/*` 接口（兼容旧端与 Bot）；
   - 保留 `workbench/bot_hub.py`、`workbench/secretary_prep.py`、`workbench/secretary_graph.py`、`static/bot.js` 对 `work_tracks` 的「未竟追踪」整合；
   - 保留 `static/agent.js` / `static/a2ui.js` / `static/office.js` 对历史 `【未竟事项自审已自动续做】` 系统材料事件的过滤，避免旧会话泄露内部提示文本；
   - 移动端 iOS（`ios/VeecoMobile/Sources/`）无任何独立未竟管理 View 渲染，仅保留 `Models.swift` / `VeecoAPIClient.swift` 中的可选 Codable 字段与兼容辅助方法。

## 2. 验证证据

### 离线回归与视觉自检
- `PYTHONPATH=. python3 tests/verify_work_tracks_ui.py`：**PASS**（桌面亮/暗模式会话视图、侧边栏筛选菜单、条目右键菜单、Veeco Bot 视图、`390×844` 移动端视图均已截图复核，零裸 `<select>`、零 CSP/console 报错、零独立未竟 DOM 残留，且 Bot 视图正常渲染）。
- `PYTHONPATH=. python3 tests/verify_bot_panel_ux_ui.py`：**PASS**。
- `PYTHONPATH=. python3 tests/verify_bot_group_ui.py`：**PASS**。
- `PYTHONPATH=. python3 tests/verify_sidebar_quick_pin_ui.py`：**PASS**。
- `bash scripts/verify.sh --ci`：**PASS**（91 Python + 39 JS/MJS 语法、卫生与白名单校验、Node 测试、530 项 Python 单测全绿，含 `test_work_tracks.py` 与 `test_secretary_v4.py`）。

### 本机常驻服务实测
- 核验本机 `http://127.0.0.1:8765/health` 返回 `{"ok": true}`；
- 实测拉取 `http://127.0.0.1:8765/`、`/app.js`、`/views.js`、`/app.css`、`/mobile_codex.js`，均已输出清理后最新静态资源（`sbTracked`、`记为未竟`、`apTrackPanel`、`.trk-resume-bar`、`mcTrackSheet` 等残留命中为 0）。
