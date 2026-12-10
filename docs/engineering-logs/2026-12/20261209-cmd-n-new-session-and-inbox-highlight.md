# 2026-12-09 · Command+N 全局新会话快捷键与信息箱高对比选中/退出提示

- **问题定位**：
  1. 缺少 `Command+N`（非 macOS 为 `Ctrl+N`）全局快捷键一键开启新会话，且桌面端菜单栏未绑定 `新建会话` 快捷键；同时 `botnewchat` 仅依赖 `20ms` 延迟聚焦 `#agentInput`，切回新会话瞬间可能丢失首字符输入。
  2. 右侧事项栏信息箱（Inbox）按钮激活态仅使用微弱底色，在深浅色主题下均不易察觉当前处于信息箱模式，用户容易误以为事项丢失且不知道如何退出返回主列表。
- **核心改动**：
  - **全端 `⌘N` / `Ctrl+N` 新会话快捷键**：
    - `static/app.js`：新增全局 `keydown` 捕获（macOS 仅响应 `Meta+N`、保留 `Ctrl+N` 光标下移习惯；非 macOS 响应 `Ctrl+N`/`Meta+N`；兼容中文输入法 `Process` + `KeyN` 键码并在组合态/阻塞型弹窗打开时自动避让）与统一入口 `window.onVeecoNewSessionShortcut`（含 `140ms` 防抖防菜单+键盘双触发，兼容 Bot/子 Bot 聊天、事项详情页、独立对话页、设置抽屉与跨页切回）。
    - `static/bot.js`：`botnewchat` 在 `render()` 后立即同步聚焦 `#agentInput`（并保留 `20ms` 兜底聚焦），右侧栏 `+` 按钮同步标注平台快捷键提示（`新会话 (⌘N)` / `新会话 (Ctrl+N)`）；`static/index.html`、`static/views.js` 侧边栏新建入口同步展示 `(⌘N)` 提示。
    - `desktop/electron/main.js`、`desktop/electron/preload.js`、`static/native_bridge.js`、`macos/ApliotApp/Sources/AppDelegate.swift`：Electron 与 macOS 原生壳均新增「文件 → 新建会话 (`⌘N`)」菜单项，经 IPC / Bridge 调用 `window.__apliotOnNewSession`（即便焦点位于嵌入式浏览器面板也能拉回主界面开启新会话）。
  - **信息箱高对比选中态与清晰退出条**：
    - `static/app.css`：`.bot-icon-btn.bot-v4-inbox-btn.is-active` 改为高对比反色实心高亮（`--sb-primary-bg` / `--sb-primary-ink`，与面板底色对比度 > 13:1，图标加粗至 `2.15`）；`.bot-v4-inbox-bar` 保持统一 1px 描边与抬升底色（`--bg-inset` + `--bot-line-strong`，无左侧粗白边竖条）；退出按钮 `.bot-v4-mode-reset.is-inbox-exit` 与空态 `.bot-v4-empty-exit` 增加清晰描边与反色悬停态（严守 CSP，零内联 `style`、零裸 `<select>`）。
    - `static/bot.js`：信息箱激活态隐藏角落小数字角标（数量由下方上下文栏胶囊承载，视觉更聚焦），文案提示明确标注 `信息箱已开启 · 点击退出并返回事项列表`，并在信息箱条右侧提供 `< 返回事项` 一键退出按钮。
- **验证结果**：
  - **新增 Playwright 端到端与 2× 真图复核**：`tests/verify_cmd_n_and_inbox_highlight_ui.py` 全项通过（覆盖 macOS `Ctrl+N` 不误触、输入框内/事项详情/子 Bot/设置抽屉/跨页/Electron IPC 触发 `⌘N` 聚焦 `#agentInput`、弹窗打开时拦截、信息箱按钮与底色对比度校验、`< 返回事项` 退出与深色/浅色/`390×844` 移动端截图复核）。
  - **关联回归与静态检查**：`tests/verify_bot_inbox_flat_ui.py`、`tests/verify_bot_shortcut_ui.py`、`swiftc -parse macos/ApliotApp/Sources/AppDelegate.swift` 全通过；`scripts/verify.sh --ci` 卫生/白名单/版本/Skill/CSP/Python 91 文件/JS 39 文件及全部 Node 单测通过，Python 单测 566/567 通过（仅 1 项无关的 `test_work_tracks.test_tracks_summary_map_quantizes_idle_seconds_and_preserves_state_etag` 预存失败）。
  - **桌面端打包重启核验**：已重新打包 `desktop/electron/dist/mac-arm64/Veeco.app` 并自动重启生效，核验新进程与本机服务 `http://127.0.0.1:8765/health` 健康。
