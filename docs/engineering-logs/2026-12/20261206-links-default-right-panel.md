# 2026-12-06 · 全站链接默认在右侧内置浏览器打开，仅右键或 ⌘/Ctrl+Click 外开

- **适用版本 / 分支**：`v0.2.x` · `feat/ui-links-right-panel`
- **涉及模块**：`desktop/electron/link_policy.js`、`desktop/electron/main.js`、`static/browser_live.js`、`static/native_bridge.js`、`static/app.js`、`static/app_update.js`、`tests/electron_link_policy.test.cjs`、`tests/verify_embedded_link_open_ui.py`

## 关键取舍

| 取舍 | 原因与影响 |
| --- | --- |
| 采用「渲染层全局 `click` 委托 + Electron 主进程兜底」双层拦截 | Chromium 的 `setWindowOpenHandler` 仅暴露 `disposition`，无法单靠主进程准确区分普通左键与 `⌘/Ctrl+Click`。渲染层精确捕获 `ev.metaKey \|\| ev.ctrlKey`、`ev.altKey` 与 DOM 豁免属性；主进程 `link_policy.js` 将非工作台/非下载 `http(s)` 默认分类调整为 `'embedded'`（`mailto:` 保留 `'external'`、`?download=1` 走 `'download'`），兜底中键与脚本跳转。 |
| Electron 桌面端打开用户链接强制传 `'__native__'` + `preferNative: true` | 避免项目线处于 `browser_slot_scope === 'line'` 或存在运行中 `line_*` CDP 槽位时，用户点击链接误退化至 CDP `navigate` 覆写 Agent 正在操作的页面。 |
| 抽离 `_dismissNativeOverlaysForInline()` 统一清理 `_isNativeOverlayBlocked()` 全部 8 类遮挡源 | 解决在 `#apPopover`（额度管理链接）或 `<dialog id="veecoUpdateModal">`（更新弹窗 `GitHub Releases`）点击链接后，浮层未关闭导致原生 `WebContentsView` 被持续隐藏成空白的问题。 |
| 纯 Web 桌面端支持 CDP `action: 'new_tab'` 与池不可用降级，移动端视口保持原生放行 | 非 Electron 桌面端复用单张空白页或新建标签页不覆写原页，浏览器池未就绪时自动降级 `window.open`；移动端（`<= 760px`）无右栏不强弹全屏遮罩。 |
| 右侧内置浏览器内部 `setWindowOpenHandler` 支持 `disposition !== 'background-tab'` 与 `mailto:` | 保持内置网页内 `⌘/Ctrl+Click` 后台开新标签、不跳出应用，同时右键菜单提供「在系统默认浏览器打开」。 |

## 真实踩坑与恢复办法

| 观察 | 根因与防回归措施 |
| --- | --- |
| macOS Playwright 对 `<a href>` 执行 `.click(modifiers=["Control"])` 未触发 `button===0` 点击事件 | macOS 系统级 `Control + Left Click` 会被 Chromium 译为右键 `contextmenu`（弹出含「在系统默认浏览器打开」的菜单），而非 Windows/Linux 的 `ctrlKey: true` 左键点击。E2E 已拆分为真 `modifiers=["Meta"]`（测 macOS `⌘+Click`）与合成 `MouseEvent('click', { button: 0, ctrlKey: true })`（测 Windows/Linux `Ctrl+Click`）。 |
| `#veecoUpdateModal` 是独立 `<dialog>`，原 `close()` 仅关主 `#modal` 导致右侧视图被遮挡判断拦截 | `_dismissNativeOverlaysForInline()` 改为先调用 `close()`（释放灯箱监听），再遍历关闭全部 `document.querySelectorAll('dialog[open]')`，并在 E2E 中固化 `#apPopover` 与 `#veecoUpdateModal` 点击后的 `lastSync.visible === true` 断言。 |

## 验证证据

- **离线 / 自动化回归**：
  - `node --test tests/electron_link_policy.test.cjs`：5/5 通过（含 `embedded` / `download` / `external` / `workbench` / `deny` 全矩阵、右键菜单顺位与 `main.js` 接线契约）。
  - `python3 tests/verify_embedded_link_open_ui.py`：通过（覆盖左键 `.md-link`/`.md-code-link` 右侧复用空白页、二连点开多标签、`⌘/Ctrl+Click` 走 `openExternal`、`#apPopover` 与 `#veecoUpdateModal` 浮层收起与 `visible: true` 同步、`line_*` 活跃槽位防踩踏、Settings 收起、全部豁免项及 `390×844` 移动端放行；零裸 `<select>`、零控制台/CSP 报错）。
  - 暗色 / 亮色 / `390×844` 移动端三张 Playwright 真图均已人工复核，布局、双标签页、地址栏与收起态正常。
  - `bash scripts/verify.sh --ci`：全绿通过（Python 语法 74 文件、JS/MJS 语法 30 文件、Node 单测 17/17、Python 单测 330/330、CSP / 零裸 `<select>` / 白名单 / 脱敏门禁全通过）。
