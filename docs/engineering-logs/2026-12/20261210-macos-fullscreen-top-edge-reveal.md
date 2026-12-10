# 2026-12-10 · macOS 全屏下收紧系统状态栏触发热区至屏幕最顶部边缘（防 `#appTitlebar` 上半区误触）

## 问题现象与实机根因

- **现象**：在 macOS 26.4 外接 4K 显示器（逻辑分辨率 `2048×1152`，无刘海）上将 `Veeco.app`（Electron 44.3.0）置于原生全屏后，鼠标移到 `#appTitlebar`（`42px`）上半部分操作导航/侧栏/右上角按钮时，系统会过早下拉原生标题栏（`Veeco · 个人 AI 工作台` + 红黄绿灯）并遮挡当前点击目标。
- **实机窗体证据（`CGWindowListCopyWindowInfo`）**：
  - 全屏主窗体位于 `Height=1152, Width=2048`，其顶部 `#appTitlebar` 从屏幕最顶 `y=0` 开始，按钮区位于 `y=6..36pt`。
  - 系统创建的 `_NSFullScreenMouseDetectionWindow`（`layer=26, alpha=0, onscreen=1`）高度为 **`30pt`**，直接覆盖 `#appTitlebar` 顶部 `0..30pt`（超过三分之二高度），导致常规操作顶栏按钮时持续触发 `NSToolbarFullScreenWindow`（`32pt`）下拉。

## 核心改动

1. **新增 macOS 原生 N-API 插件 [desktop/electron/native/macos_fullscreen_edge.mm](../../../desktop/electron/native/macos_fullscreen_edge.mm) 与编译脚本 [desktop/electron/scripts/build-macos-fullscreen-edge.sh](../../../desktop/electron/scripts/build-macos-fullscreen-edge.sh)**：
   - 仅针对 AppKit `_NSFullScreenMouseDetectionWindow` 与 `_NSFullScreenMenuBarCompanionController` 精准 hook（不影响其他 `NSWindow`）：
     - 隐藏态将 `_NSFullScreenMouseDetectionWindow` 锚定屏幕顶端并收窄至 `3pt`（支持 `VEECO_FULLSCREEN_EDGE_PX`，范围 `1..12pt`），同步重建非 `NSTrackingInVisibleRect` 的 `NSTrackingArea`。
     - 保留刘海屏兼容：若全屏内容窗体位于刘海下方（或按 `NSScreen.safeAreaInsets.top` 回退），自动维持刘海高度作为触发区，不侵入 `#appTitlebar`。
     - `mouseEntered:` 校验指针距顶距离（超过 `allowedDepth = max(edgeHeight, topGap) + 1.5pt` 的误触发直接忽略并重夹紧）；合法顶边触发后立即展开检测窗体（且不收缩已展开的菜单栏+标题栏高度），保证下移点击红黄绿灯或系统菜单时不会提前回弹收起。
     - 同步挂载 `_updateMenuBarReveal:toolbarReveal:`、`setToolbarWindowReveal:`、`setMenuBarReveal:`、`animationDidEnd:`、`animationDidStop:`、`someMenuEndedTracking:`、`mouseExited:` 及 `windowWillExitFullScreenNotification:`，并检查 `_menuTrackingCount`，确保菜单关闭、标题栏收回或退出全屏后可靠恢复 `3pt` 顶边热区。
2. **策略模块与主进程接线（[desktop/electron/fullscreen_policy.js](../../../desktop/electron/fullscreen_policy.js)、[desktop/electron/main.js](../../../desktop/electron/main.js)）**：
   - 新增 `DEFAULT_FULLSCREEN_REVEAL_EDGE_PX = 3`、`normalizeFullscreenRevealEdgePx()`、`computeFullscreenDetectionFrame()` 与 `resolveNativeFullscreenEdgeAddonPath()`（同时兼容开发态与 `app.asar.unpacked`）。
   - `main.js` 建窗后调用 `installMacFullscreenEdgeClamp()`，并在 `enter-full-screen`（含 `120ms` / `450ms` 延迟校准）、`leave-full-screen` 与显示器变更事件中调用 `refreshMacFullscreenEdgeClamp()`。
3. **打包与启动器同步（[desktop/electron/package.json](../../../desktop/electron/package.json)、[scripts/veeco-electron](../../../scripts/veeco-electron)、[.gitignore](../../../.gitignore)）**：
   - `build:native:mac` 编译 universal（`arm64` + `x86_64`）`.node` 插件，`pack:mac` / `dist:mac` 自动编译并通过 `asarUnpack: ["native/*.node"]` 解包；`scripts/veeco-electron` 纳入 `macos_fullscreen_edge.mm` 与解包二进制的新鲜度校验；`.gitignore` 忽略 `desktop/electron/native/*.node`。
4. **单元测试（[tests/electron_fullscreen_policy.test.cjs](../../../tests/electron_fullscreen_policy.test.cjs)）**：
   - 覆盖 `edgeHeight` 归一化、外接无刘海 4K 屏 `3pt` 夹紧、刘海屏缺口保留、展开态不收缩、打包路径解析、源码接线契约及 macOS 原生插件自动编译与 `install/getState/refresh` 加载测试。

## 验证结果

- **离线构建与自动化测试**：
  - `npm --prefix desktop/electron run pack:mac`：成功编译 universal（`x86_64` + `arm64`）`macos_fullscreen_edge.node` 并打包 `Veeco.app`（`app.asar.unpacked/native/macos_fullscreen_edge.node` 就位）。
  - 在打包产物 `Veeco.app/Contents/MacOS/Veeco`（`ELECTRON_RUN_AS_NODE=1`）内直载验证 N-API 模块：`install({edgeHeight:3})` 返回 `{"ok":true,"installed":true,"edgeHeight":3}`。
  - `node --test tests/electron_fullscreen_policy.test.cjs tests/electron_link_policy.test.cjs tests/electron_tab_state.test.cjs`：25/25 全部通过。
  - `bash scripts/verify.sh --quick`：全量通过（卫生/白名单/版本号/Skill 校验 OK，91 个 Python 文件与 39 个 JS/MJS 文件语法 OK，全量 Node 单测通过）。
- **真机实测与重启核验**：
  - 按 `VEECO-OPS-004` 重启 `Veeco.app` 后，核验 `127.0.0.1:8765/health`、`127.0.0.1:9304/json/version` 与新进程存活状态（全屏热区待进入原生全屏后由 `CGWindowListCopyWindowInfo` 及实际顶栏悬停手势确认）。
