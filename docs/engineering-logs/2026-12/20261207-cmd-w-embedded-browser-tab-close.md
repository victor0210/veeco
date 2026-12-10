# 2026-12-07 · 桌面端 `⌘W` 统一分层关闭（优先关闭内置浏览器/文件预览/代码 Review 右侧面板与浮层，无展开视图时再隐藏主窗口）

## 问题现象与根因

- **现象**：用户在 Veeco 右栏打开内置浏览器、工作区文件预览或代码变更 Review 视图后按下 `⌘W`（`Command+W`）期望关闭当前标签页或右侧面板，结果整个 Veeco 主窗口直接被隐藏。
- **根因**：此前 `VEECO-DESK-003` 将菜单 `CommandOrControl+W` 及主窗口 / 内嵌 `WebContentsView` 的 `before-input-event` 均无条件路由到 `hideMainWindow()`；首轮仅针对内置浏览器可见态做了判断，尚未将文件预览（`file`）、代码变更（`review`）、项目总览右栏（`home`）、模态预览框（`modal`）、设置浮层（`settings`）及办公室右抽屉纳入统一分层路由。

## 核心改动

1. **[desktop/electron/tab_state.js](../../../desktop/electron/tab_state.js)**：
   - 新增纯函数 `pickNextActiveTabId()`（关闭标签后切至相邻标签）、`resolveCloseShortcutAction()` 与 `resolveMenuCloseAction()`（支持 IME `code === 'KeyW'`、保留 macOS `Ctrl+W` 删词、`⇧⌘W` 恒定直隐主窗口，并增加 `rendererCloseCapable` 与 `isAutoRepeat` 防误关主窗护栏）。
2. **[desktop/electron/main.js](../../../desktop/electron/main.js) & [desktop/electron/preload.js](../../../desktop/electron/preload.js)**：
   - 内嵌 `WebContentsView` 聚焦或内置浏览器可见时，`⌘W` 调用 `closeActiveEmbeddedTabOrPanel()`：多标签时销毁当前标签、切至相邻标签并重新聚焦；仅剩最后 1 个标签时将其重置为 `about:blank`（保活 `9304` 共享 CDP）并通过 `veeco:browser-close-panel` 通知前端关闭浏览器页签（无其他动态页签时一并收起右侧面板）。
   - 其他场景（含文件预览、代码变更 Review、项目右栏、模态框、设置浮层等）通过 `veeco:close-surface` / `veeco:close-surface-result` 双向 IPC（含 300ms 兜底超时防异常页面卡死）优先请前端按层级关闭当前面板或浮层；仅当返回 `handled: false` 且非长按自动连发（`!isAutoRepeat`）时才调用 `hideMainWindow()` 隐藏主窗口。
   - 菜单补充 `CommandOrControl+Shift+W`（`关闭窗口`）并正确关闭独立 DevTools 等副窗口。
3. **[static/native_bridge.js](../../../static/native_bridge.js)、[static/app.js](../../../static/app.js) & [static/browser_live.js](../../../static/browser_live.js)**：
   - 新增统一同步入口 `window.onNativeCloseSurface`（`handleNativeCloseSurface`）与桥接 `window.__apliotNativeCloseSurface`，按「全屏浏览器弹窗 → `<dialog id="modal">` 预览/弹框 → 设置浮层 → 未竟事项浮层 → 右侧面板（`browser` / `file` / `review` 逐个关闭，最后 1 个动态页签关闭后连同右侧面板一起收起；处于 `home` 时直接收起右侧面板） → 办公室右侧抽屉/剧场」优先级逐层关闭，无任何展开面板/浮层时返回 `{ handled: false }` 交由宿主隐藏主窗口。
4. **[macos/ApliotApp/Sources/AppDelegate.swift](../../../macos/ApliotApp/Sources/AppDelegate.swift) & [EmbeddedBrowserController.swift](../../../macos/ApliotApp/Sources/EmbeddedBrowserController.swift)**：
   - 原生 macOS Swift 壳同步对齐：`⌘W` 优先关闭内置浏览器当前标签/面板，其次调用 `window.__apliotNativeCloseSurface` 关闭右侧文件/Review/面板与浮层，均无打开内容且非长按连发时才隐藏主窗口；`⇧⌘W` 直接隐藏主窗口。
5. **测试与规范**：更新 [tests/electron_tab_state.test.cjs](../../../tests/electron_tab_state.test.cjs)、[tests/test_plan_parser_and_notch.py](../../../tests/test_plan_parser_and_notch.py) 与 `VEECO-DESK-003`。

## 验证结果

- 离线单测、Playwright 真实前端分层关闭回归与全仓门禁：`node --test tests/electron_tab_state.test.cjs tests/electron_link_policy.test.cjs`、`PYTHONPATH=. python3 -m unittest tests/test_plan_parser_and_notch.py`、`swiftc -parse`、`bash scripts/verify.sh --ci` 全部通过。
- 真机打包与自动重启：增量重打 `Veeco.app` 并自动重启生效，确认新进程与 `9304` CDP、`127.0.0.1:8765/health` 及 SQLite `PRAGMA integrity_check` 健康在线。
