# 2026-12-10 · 移除顶栏左上角侧边栏折叠按钮并固定 64px 左侧单栏常驻

- **适用版本 / 分支**：`v0.1.2` · `feat/veeco-v0.3.0`
- **涉及模块**：`static/views.js`、`static/app.js`、`docs/设计规范.md`、`tests/test_unified_rail_and_settings_menu.py`、`tests/verify_unified_rail_and_settings_menu_ui.py`

## 背景与取舍

桌面端左侧 `#sidebar` 已收敛为全局唯一 `64px` Bot 与工具图标单栏（无二级会话树 `.sb-pane`）。顶栏左上角继续保留 `data-cmd="togglesidebar"` 折叠图标属于冗余入口，且一旦折叠为 `0px` 或历史 `localStorage` 残留 `apliot.sidebarCollapsed.v1 = '1'`，反而会打断多 Bot 与底部工具的常驻可达性。

## 关键改动

1. **移除左上角折叠按钮**：`static/views.js` `renderAppTitlebar()` 从 `.tb-nav-group` 移除 `data-cmd="togglesidebar"` 按钮，仅保留 `navback`（`←`）、`navforward`（`→`）与 `jump`（搜索跳转），在窗口化红绿灯模式与 macOS 原生全屏模式下均保持自然间距与居中 Bot 灵动胶囊对齐。
2. **固定 64px 左栏常驻并自动清理历史折叠态**：`isSidebarCollapsed()` / `isSidebarPaneCollapsed()` 恒返回 `false`，`setSidebarCollapsed()` 与 `renderAppTitlebar()` 自动清理历史 `apliot.sidebarCollapsed.v1` 并移除 `#workspace.sidebar-collapsed`；拉宽右侧上下文面板进入 `ctx-maximized` 时直接收起主区并保留左侧 `64px` 导航栏（不再触发左栏自动收起）。
3. **快捷键收敛**：`static/app.js` 下线 `⌘B` 左侧栏折叠绑定，完整保留 `⇧⌘B`（`tbrightpanel`）切换右侧项目上下文/内嵌浏览器面板。

## 验证证据

- **离线 / 合成沙盒回归**：`bash scripts/verify.sh --ci`、`python3 -m unittest tests.test_unified_rail_and_settings_menu` 与无头 Playwright `tests/verify_unified_rail_and_settings_menu_ui.py`（覆盖桌面亮色/暗色、macOS 全屏暗色、`390×844` 移动端及历史 `sidebarCollapsed = '1'` 自动清理断言）全部通过，并经真图核验。
- **桌面构建与真机实测**：执行 `npm --prefix desktop/electron run pack:mac` 完成 macOS arm64 `Veeco.app` 真实打包并校验包内 `Resources/backend/static/views.js` 与 `app.js` 已同步；本机 `127.0.0.1:8765/health` 返回 `ok: true`，在线 `/views.js` 静态缓存已按 `mtime` 自动热更新生效，`.runtime/workbench.sqlite3` 只读 `PRAGMA integrity_check = ok`。
