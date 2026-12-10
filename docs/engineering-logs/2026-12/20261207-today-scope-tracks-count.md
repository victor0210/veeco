# 2026-12-07 · 修复「我的待办」与左侧栏「未竟事项」数量不一致（独立全项目作用域）

- **适用版本 / 分支**：`v0.1.x` · `dev/pc`
- **涉及模块**：`static/app.js`、`static/views.js`、`static/app.css`、`static/mobile_codex.js`、`tests/verify_work_tracks_ui.py`

## 关键取舍

| 取舍 | 原因与影响 |
| --- | --- |
| 为「我的待办」引入独立作用域变量 `todayLineFilter`（默认 `''` 全部项目）及 `#todoScopeLine` `richPicker` | 左侧栏「未竟事项」默认跨全部项目聚合（`sbView.projectFilter || ''`），而此前 `todayView()`、`shell()` 待办计数与 `renderAppTitlebar()` 在 `page==='today'` 隐式复用对话页残留的全局 `line`，导致在某个项目内切进「我的待办」时数量被悄悄收窄；拆出 `todayScopeLine()` 后，默认与左侧栏全量口径一致，同时支持在待办顶部按单项目手动筛选。 |
| `fetchTodayTracks()` 增补 `reqSeq` 序号守卫 | 切换 `#todoScopeLine` 或「待恢复 / 已暂缓 / 已结束」分段时可能触发并发 `/api/tracks` 请求，用单调递增 `reqSeq` 丢弃过期响应，避免旧范围结果回写 `todayTracksCache`。 |
| 「全部待办」雷达预览区链接显式提示暂缓项数量 | 「全部待办 -> 未竟事项雷达」仅展示可行动（非 Hold）事项，`未竟事项` Tab 计数则包含所有未关闭事项（含 `hold`/`waiting_ext`）；当存在已暂缓项时，将右侧链接从笼统的「管理未竟事项 ›」明确为「管理未竟事项（含 N 项已暂缓） ›」，消除表观数量落差。 |

## 真实踩坑与恢复办法

| 观察 | 根因与防回归措施 |
| --- | --- |
| 左栏「未竟事项」显示 3 项，进入「我的待办」却仅显示 `未竟事项 1` / `全部待办 1` 且顶栏出现 `veeco / 我的待办` | 全局 `line` 被此前会话切至 `veeco`，`todayView()`、`todoComposerHtml()`、`shell()` `todoCount` 与 `mobile_codex.js` 抽屉计数直接按 `line` 过滤，且「我的待办」无独立作用域选择器；已在 `tests/verify_work_tracks_ui.py` 补齐「先 `command('org', 'veeco')` 再进 `todayView` 验证默认全项目口径、切换 `#todoScopeLine` 双向联动与移动端 390×844 跨项目数量一致及暂缓提示」回归断言。 |

## 验证证据

- **离线 / 自动化回归**：
  - `node --check static/app.js && node --check static/views.js && node --check static/mobile_codex.js`：语法通过。
  - `PYTHONPATH=. python3 tests/verify_work_tracks_ui.py`：Playwright 桌面亮/暗与 `390×844` 移动端真图验证通过（零裸 `<select>`、零内联 `style`、无横向溢出）。
  - `bash scripts/verify.sh --ci`：全仓卫生/白名单/语法检查、5 组 Node 测试（35 项）与 376 项 Python 单元测试全绿通过。
- **真机 / 常驻服务实测**：
  - `127.0.0.1:8765/health` 返回 `{"ok":true,...}`，静态文件直接提供最新磁盘版本；只读 `PRAGMA integrity_check = ok`；SQLite 现场未关闭 `work_tracks` 跨 `veeco`、`demo-ops`、`demo-core` 三线与左侧栏口径一致。
