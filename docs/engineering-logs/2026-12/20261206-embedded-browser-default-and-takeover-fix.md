# 2026-12-06 · 调研浏览器默认切入右栏内置 Chromium 并修复实时接管误报与槽位映射

- **适用版本 / 分支**：`v0.2.x` · `feat/browser-embedded-default`
- **涉及模块**：`desktop/electron/main.js`、`workbench/browser_pool.py`、`workbench/store.py`、`workbench/server.py`、`workbench/agents.py`、`static/office.js`、`static/browser_live.js`、`static/views.js`、`static/app.js`、`static/app.css`

## 关键取舍

| 取舍 | 原因与影响 |
| --- | --- |
| 任务默认浏览器隔离模式 `browser:slot_scope` 由 `line` 调整为 `shared`，并开放设置与右栏 `···` 菜单一键切换 | 常规基础调研统一进入 Veeco 桌面端右栏原生内置 Chromium（`shared :9304`，彩色 Tab 分组隔离），零外窗弹窗、不抢用户焦点，展开右栏即可 120Hz 原生实时查看；需要项目级 Cookie 强隔离时可随时切回 `line` 模式。 |
| 外部浏览器池 `default_bg_mode()` 默认返回 `headless`（保留 `APLIOT_BROWSER_BG_MODE` 覆写与 `park_background()` 零重启收回） | 此前 macOS 默认走 `headed_bg` 会先在主屏建可见窗再经 `osascript` 隐藏，冷启动闪窗抢焦点；切为纯 `--headless=new` 后彻底无外窗，且仍可在 Veeco 右栏 CDP 实时画布查看与交互。 |
| 常规网页调研与原生桌面 `cua-driver` 解耦（`want_cu` 仅由 `exec_mode=computer_use` 或原生桌面 App 词触发） | 避免普通「打开网页/查一下/截图」任务被注入「优先调用 `cua-driver`」从而拉起外部桌面 Chrome 窗；同时在 `browser_note` 明确分层路由（非浏览器 HTTP/检索 → 内置右栏 `shared` → 纯无头外池 → `cua-driver` 兜底）。 |
| Electron 隐藏 `WebContentsView` 预置 `1280×820` 逻辑尺寸并设置 `backgroundThrottling: false` | 实测确认：右栏启动后未曾展开时，通过 `:9304` 后台创建的 `WebContentsView` 视口为 `0×0`；补齐默认逻辑 bounds 后隐藏态即可正常桌面宽度排版、执行 JS 与截图，展开右栏时无缝对齐真实容器尺寸。 |
| `snapshot()` 输出任务结构化 `takeover` 元数据，前端 `detectBrowserTakeover()` 收紧双信号校验并支持 `line_*` 槽位 | 修复因正文讨论浏览器/headless 等词导致普通报错任务误出「立即实时接管」按钮，以及不识别 `line_*` 错连空白 `antigravity (:9301)` 呈现 `about:blank` 的问题。 |

## 真实踩坑与恢复办法

| 观察 | 根因与防回归措施 |
| --- | --- |
| 对当前常驻 Electron `:9304` 静默执行 `apliot-browser group-open shared ... https://example.com` 后，Playwright 读到 `window.innerWidth === 0, window.innerHeight === 0` | `createEmbeddedTab()` 创建后立刻 `view.setVisible(false)` 且 `applyVisibleBounds()` 仅在右栏可见时调用 `setBounds()`。已在 `main.js` 补齐 `DEFAULT_HIDDEN_TAB_BOUNDS`、`resolveInitialEmbeddedBounds()` 与 `backgroundThrottling: false`，并在 `test_browser_pool.py` 加静态契约回归。 |
| 宿主机已有 `:9307` 浏览器实例监听时，`test_store_isolated_pool_root_and_orphan_line_prune` 误跳过清理 `line_deleted-line-id` | `prune_orphan_line_slots()` 用 `_port_open()` 检查目标端口存活，单测临时注册的第三个自定义槽位正好分配到 `9307`。已在单测中 mock `_port_open` 为 `False`，避免宿主机常驻池干扰单测。 |
| 前端 `browserscope` 切换命令初次点击未即时刷新显示标签 | `POST /api/ui/prefs` 返回 `{ ui_prefs, state }`，此前前端误读顶层 `res.browser_slot_scope`。已改为直接应用 `res.state` 与 `res.ui_prefs.browser_slot_scope` 并由 Playwright 交互回归验证切换往返。 |

## 验证证据

- **离线 / 自动化回归**：
  - `bash scripts/verify.sh --ci` 全绿通过（Python 语法 73 文件、JS/MJS 语法 30 文件、Node 单测 17/17、Python 单测 323/323、CSP/零裸 `<select>`/白名单/版本号/脱敏门禁全通过）。
  - `tests/verify_embedded_link_open_ui.py` 通过（右栏内置浏览器多标签页打开回归）。
  - Playwright 亮色 / 暗色 / 移动端（`390×844`）视觉与交互自检通过：验证收起态顶栏 `tbrightpanel` 绿色运行圆点、右栏「浏览器」磁贴页数展示、「设备与安全 → 任务默认浏览器模式」切换往返及持久化。
- **常驻服务实测（区别于离线回归）**：
  - 对本机常驻 Veeco Electron `shared`（`:9304`，`embedded_electron`）执行 `apliot-browser group-open shared "antigravity:verify" "https://example.com" --agent antigravity` 并通过 Playwright `connect_over_cdp("http://127.0.0.1:9304")` 读取页面，确认全程零桌面外窗弹出；同时实证旧版未重启 Electron 进程在右栏未展开时视口确为 `0×0`（待本分支合入并重启 Veeco 桌面端后即可启用 `1280×820` 预置视口与 `backgroundThrottling: false`）。
