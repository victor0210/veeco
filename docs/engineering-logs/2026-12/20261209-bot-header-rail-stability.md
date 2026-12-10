# 2026-12-09 · 统一 Bot 与工作台顶栏高度与左上角操作区（消除切换抖动）

## 背景与根因

在 Agent/会话工作台与 Veeco Bot 两个主视图之间切换时，顶栏高度、左右操作按钮和左侧导航条均出现可见抖动，根因来自四处样式/模板分叉：

1. **顶栏行高分叉**：标准视图 `#workspace` 首行与 `#appTitlebar` 为 `42px`（macOS 非全屏缩放自适应 `max(42px, ...)`），而 Bot 视图在 `static/app.css` 覆写了 `44px` 行高、`min-height: 44px` 与 `border-bottom: 1px solid`，导致顶栏与下方左侧 `.sb-rail` 整条菜单栏随切换上下跳动 2px（按钮垂直居中额外偏移 0.5px）。
2. **左上角按钮分叉**：Bot 视图通过 `isBotUnified: true` 与 `hideDefaultSearch: true` 隐藏了 `togglesidebar`（侧边栏切换）与 `jump`（搜索跳转），导致左上角从 4 个按钮变为 2 个按钮，`← / →` 水平跳动。
3. **右侧按钮内边距分叉**：`.tb-main-slot.is-bot-main-slot` 额外叠加了 `padding: 0 16px 0 20px`，导致右侧固定操作按钮（总览、右侧面板）相对标准视图左移 16px。
4. **侧栏折叠策略统一**：Bot 默认折叠全局 `.sb-pane`，改为纳入 `RAIL_ONLY_PAGES` 并在 Bot 折叠态隐藏 `.sb-rail-conn`，保证底部 4 个常驻图标位置与工作台完全一致，同时左上角 `⌘B` 按钮在 Bot 视图下可临时展开/收起全局侧边栏。

## 关键改动

- `static/app.css`：移除 Bot 视图的 `44px` 顶栏/网格行高覆写及 `.tb-main-slot.is-bot-main-slot` 额外左右 padding；底部分割线改用 `box-shadow: inset 0 -1px 0 var(--sb-border)` 保持 42px 内容区零压缩；依赖 `.sidebar-collapsed` 控制 Bot 默认折叠并在折叠态隐藏 `#railConnection`。
- `static/views.js`：将 `'bot'` 加入 `RAIL_ONLY_PAGES`；顶栏 `.tb-nav-group` 始终渲染 `togglesidebar`，保持 4 个左上角操作按钮位置与功能完全一致，并保留 Bot 居中标题胶囊。
- `static/bot.js`：移除 `_applyBotDesktopTitlebar` 中的 `hideDefaultSearch: true`，恢复 Bot 顶栏搜索按钮。
- `tests/verify_bot_header_stability_ui.py`：新增 Playwright 像素级防抖回归测试，覆盖亮/暗主题、1024/1440/2048 宽度、macOS 75%/100%/125% 缩放与全屏、Bot 侧栏展开收起、搜索弹窗与 390×844 移动端。

## 验证结果

- `PYTHONPATH=. python3 tests/verify_bot_header_stability_ui.py`：通过（顶栏、左侧 `.sb-rail` 全部图标、左上角 4 按钮与右上角固定按钮在两视图切换间偏移 <= 0.5px，Bot 标题胶囊窗口居中偏差 <= 1.5px）。
- `PYTHONPATH=. python3 tests/verify_bot_group_ui.py`：通过。
- 真图自检：暗色 1440（工作台/Bot/Bot 侧栏展开）、亮色 1440（工作台/Bot）与 390×844 移动端截图均已人工核验无错位。
- `bash scripts/verify.sh --ci`：通过。
