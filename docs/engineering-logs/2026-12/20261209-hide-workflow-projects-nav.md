# 暂隐左侧「工作流」与「目标」导航入口（保留底层实现以便后续恢复）

- **日期**：2026-12-09
- **范围**：桌面端左侧主导航轨、像素办公室模式切换、`⌘K` 快速跳转、总览弹层、办公室抽屉跳转按钮及移动端抽屉/工具页

## 1. 背景与决策

用户反馈左侧主导航轨中的 **工作流（`workflow`）** 与 **目标（`projects`）** 入口当前可先移除，待后续想清楚产品形态后再重新接入。

**取舍**：采用「前端入口收口 + 底层路由/页面/API 完整保留」方案——不删表、不删后端接口、不删视图模块，避免破坏已有定时任务关联、历史数据与后续快速恢复能力；同时对浏览器本地缓存的旧导航状态做回退兜底，防止刷新后停留在已隐藏页。

## 2. 关键改动

1. **桌面主导航与切换入口**：
   - `static/views.js`：左侧主轨 `links` 收口为 `['bot','agent','team','schedules','knowledge']`；移除办公室 `modeSwitcher` 的「工作流」标签；`jump()`（`⌘K`）增加 `hiddenJumpPages = new Set(['workflow','projects'])` 并从默认顺序移除。
2. **次级入口与旧状态回退**：
   - `static/app.js`：`restorePersistedNavState()` 将历史持久化的 `workflow` / `projects` 回退到 `bot`；移除 `#apOverviewPopover` 总览弹层的「长期目标」入口与旧 `mobilemenu` 的「目标」按钮。
   - `static/office.js`：移除办公室 CEO 抽屉内的「7 环全景流程编排 →」与「目标页」跳转按钮。
   - `static/mobile_codex.js`：移除移动端抽屉导航与终端工具九宫格中的「我的工作流」「长期目标」。
3. **回归测试适配与专项视觉验收**：
   - 新增 `tests/verify_nav_cleanup_ui.py`，覆盖旧状态回退、左轨精确顺序、亮/暗双主题、`#apOverviewPopover`、`modeSwitcher`、`⌘K`、移动端 `390×844` 抽屉与终端工具页及零横向溢出。
   - 同步适配 `tests/ui_smoke.py`、`tests/verify_chat_nav_return_ui.py`、`tests/flow_review/branches.py` 中原点击 `#nav` 的 `workflow` / `projects` 选择器。

## 3. 验证记录

- **离线语法与专项 E2E / 视觉复核（已实测通过）**：
  - `node --check static/app.js static/views.js static/mobile_codex.js static/office.js` 通过。
  - `python3 -m py_compile tests/verify_nav_cleanup_ui.py tests/ui_smoke.py tests/verify_chat_nav_return_ui.py tests/flow_review/branches.py` 通过。
  - `PYTHONPATH=. python3 tests/verify_nav_cleanup_ui.py` 全量通过（桌面暗/亮色、总览弹层、办公室模式切换、`⌘K`、移动端抽屉与终端工具页均经截图真图核验，零控制台错误与零横向溢出）。
- **常驻服务核验（已实测）**：
  - 仅涉及前端静态资源，本机 `127.0.0.1:8765` 通过 `_load_static_cached` 自动按 mtime 读取最新 `static/views.js` 等文件，无需重启后端进程；桌面端刷新页面即可生效。
