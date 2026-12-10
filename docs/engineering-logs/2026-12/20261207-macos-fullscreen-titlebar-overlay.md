# 2026-12-07 · 修复 macOS 全屏下悬停顶部触发原生 `NSToolbarFullScreenWindow` 遮挡 `#appTitlebar`（含 Electron 44 / macOS 26 SDK 正解修正）

## 问题现象与根因演进

### 第一轮现象与误判归因
- **现象**：在 macOS 26.4 上将 `Veeco.app`（Electron 35.7.5）置于原生全屏后，指针移到 `#appTitlebar` 上半截区域时系统过早滑出一条 `44pt` 浅灰原生标题栏（`Veeco · 个人 AI 工作台`），遮挡顶部按钮与内嵌浏览器标签栏。
- **第一轮临时方案与副作用**：第一轮将默认全屏切换为 `fullscreenable: false` + `setSimpleFullScreen(true)`（Simple Fullscreen），虽然消除原生标题栏，但导致点击左上角绿色全屏按钮只能在桌面工作区内最大化、**无法真正完全展开进独立 macOS Spaces 全屏**（Dock/菜单栏退场交互失真）。

### 第二轮对比对照与真正根因（Cursor vs Electron 35 vs Electron 44）
- **实机对比与二进制/窗口消融证据**：
  1. 对比同机 Cursor（Electron 43.8.9，Mach-O `sdk 26.5`）：支持绿色按钮真·原生 Spaces 全屏，且正常仅在指针顶到最上方系统菜单栏区域时才滑出原生状态栏；其窗口构造采用 `titleBarStyle: 'hidden'` + `titleBarOverlay: true` + `fullscreenable: true`，并在建窗后调用 `setSheetOffset(32/28)` 与 `setWindowButtonPosition(...)`。
  2. `Veeco.app` 原先搭载的 Electron `35.7.5` 以 macOS `sdk 15.1` 构建：原生全屏下 `NSToolbarFullScreenWindow` 高度为 `44pt`，叠加构造函数传入 `trafficLightPosition: { x: 14, y: 12 }`，导致窗口顶部 `y <= 44pt` 区间过早触发滑出（直接盖住 `#appTitlebar` 上半截），且 `WindowButtonsProxy` 在 macOS 26 上存在红绿灯重绘错位风险。
  3. 升级到 **Electron `44.3.0`**（Mach-O `sdk 26.5`，与 macOS 26.4 AppKit 语义匹配）并改用 `titleBarStyle: 'hidden'` + `titleBarOverlay: true` + 建窗后 `setSheetOffset` / `setWindowButtonPosition` 后，全屏工具栏收窄至 `32pt`，在指针未顶入系统菜单栏边缘前保持隐藏不下拉，同时保留完整的原生 Spaces 全屏体验。

## 核心改动

1. **升级 Electron 运行时（[desktop/electron/package.json](../../../desktop/electron/package.json)）**：
   - 将 `desktop/electron` 依赖从 `^35.1.5` 升级至 `electron@44.3.0`（macOS `sdk 26.5`）。
2. **[desktop/electron/fullscreen_policy.js](../../../desktop/electron/fullscreen_policy.js)**：
   - 将 `DEFAULT_FULLSCREEN_MODE` 恢复为 `'native'`，保持 `normalizeFullscreenMode()` 对历史非法值回退至 `'native'` 并显式支持 `'simple'`。
   - 新增按 Darwin 内核版本自适应的度量函数：`isMacOsTahoeOrNewer()`（`os.release() >= 25`）、`getMacTrafficLightPosition()`（Tahoe 上 `42px` 顶栏内垂直居中得 `{ x: 14, y: 14 }`，更早系统 `{ x: 14, y: 13 }`）与 `getMacSheetOffset()`（`32` / `28`）。
   - `resolveWindowFullscreenConfig()` 在 macOS 默认返回 `titleBarStyle: 'hidden'`、`titleBarOverlay: true`、`fullscreenable: true`（`'simple'` 模式时为 `false`）以及供建窗后应用的 `trafficLightPosition` / `sheetOffset`。
3. **[desktop/electron/main.js](../../../desktop/electron/main.js)** & **[desktop/electron/preload.js](../../../desktop/electron/preload.js)**：
   - 新增 `applyMacWindowChrome(win, cfg)`，在 `BrowserWindow` 创建后、`leave-full-screen` 及 `applyMainSimpleFullScreen(false)` 时设置 `setSheetOffset()` 与 `setWindowButtonPosition()`，避免构造函数同时传 `titleBarOverlay: true` 与 `trafficLightPosition` 触发 macOS 26 按钮错位缺陷。
   - 保持默认 `fullscreenable: true` 恢复绿色缩放按钮原生 Spaces 全屏，`enter-full-screen` / `leave-full-screen` 增加 `120ms` 延迟 `applyVisibleBounds()` 校准 `WebContentsView`；`视图` 菜单保留可选 `使用无框全屏（不切换独立桌面空间）` 切换 `'simple'`。
4. **测试与文档（[tests/electron_fullscreen_policy.test.cjs](../../../tests/electron_fullscreen_policy.test.cjs)）**：
   - 更新单测覆盖默认 `'native'` 策略、macOS 26 Tahoe 度量、源码接线约束（含 Electron >= 44 与禁止构造函数直传 `trafficLightPosition:`）及 Simple Fullscreen 回退路径。

## 验证结果

- **离线单测与快检**：
  - `node --test tests/electron_fullscreen_policy.test.cjs tests/electron_link_policy.test.cjs tests/electron_tab_state.test.cjs`：22 项全部通过（含新增 Tahoe/Darwin 指标、默认 `'native'` 策略、Electron >= 44 与禁止构造函数直传 `trafficLightPosition:` 接线检查）。
  - `bash scripts/verify.sh --quick`：全量通过（静态卫生/白名单/版本号/CSP/裸 `<select>` 校验 OK，79 个 Python 文件与 37 个 JS/MJS 文件语法 OK，全部 43 项 Node 单测通过）。
- **离线二进制与打包校验**（`npm --prefix desktop/electron run pack:mac`）：
  - `vtool -show-build` 确认 `Veeco.app/Contents/MacOS/Veeco` 与 `Electron Framework` 均为 `MACOS minos 13.0 sdk 26.5`；`Electron Framework` `CFBundleVersion` 为 `44.3.0`。
  - `app.asar` 已打入 `fullscreen_policy.js`、`main.js`（含 `titleBarOverlay`、`setSheetOffset`、`applyMacWindowChrome`）。
- **单次洁净重启与健康核验**：
  - 仅重启 `Veeco.app` 桌面端单次、`127.0.0.1:8765/health` 返回 `ok: true`、`127.0.0.1:9304/json/version` 返回 `Veeco/0.1.2 Chrome/152.0.7977.78 Electron/44.3.0`、SQLite `PRAGMA integrity_check` 返回 `ok`、`veeco-window-prefs.json` 默认缺省走 `'native'` 策略。
  - **待真机交互复核项**：为严格避免本地自动弹窗与移动指针干扰日常使用，本轮未自动操控新窗口点击绿色缩放按钮；待用户直接在已重启的 `Veeco.app` 窗口点击左上角绿色全屏按钮或按 `⌃⌘F` 确认完全展开进独立桌面空间及顶部鼠标触发区表现。
