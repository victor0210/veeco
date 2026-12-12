# 2026-12-10 · Bot 任务详情顶栏与任务动态胶囊防重叠加固

- 分支：`feat/veeco-v0.3.0`
- 涉及：`static/views.js`、`static/app.css`、`static/bot.js`、`tests/verify_in_app_task_island_ui.py`

## 背景与根因

1. 运行中的桌面端（主仓 `dev/pc` `7bac957`）尚未包含 `feat/veeco-v0.3.0` 的 `d172984` 修复，在 Bot 右侧面板打开长标题运行中任务时，每秒计时器刷新会抹掉 `.tb-crumb` 上的 `--island-crumb-max-w`，导致标题直接穿过居中的 `• N 运行中` 胶囊。
2. 复核 `feat/veeco-v0.3.0` 的 Bot 单任务详情顶栏（`_renderBotEmbeddedCoreShellHtml`）后，发现三处边界隐患：
   - 从 Bot 对话切入任务详情后，`.tb-crumb` 残留旧的 `--bot-titlebar-start` / `--bot-titlebar-end`，且 `_syncBotTitlebarBounds` 在 `layoutChanged=false` 时不会补算缺失的 `--island-crumb-max-w`，也未监听 `#apTaskIslandTrigger` 自身尺寸变化；
   - `.bot-v4-top-node` 与 `.bot-v4-top-meta` 具有相同 `flex-shrink: 1`，长标题受 `--island-crumb-max-w` 约束时会把 `Antigravity · 2m31s · veeco` 一起压碎为 `Antigravity ...` / `A...`；
   - `.bot-v4-top-node` / `.bot-v4-top-crumb` 截断后缺少原生 `title` 悬浮完整标题提示，且 `tests/verify_in_app_task_island_ui.py` 此前未覆盖 Bot 单任务详情顶栏回归。

## 改动

- `static/views.js`：非 Bot 居中态清理 `--bot-titlebar-start` / `--bot-titlebar-end`；`_syncBotTitlebarBounds` 在 `has-center-island` 缺失 `--island-crumb-max-w` 时自动补算，并将可见的 `#apTaskIslandTrigger` 纳入 `ResizeObserver`。
- `static/app.css`：按标题优先省略（`flex: 0 100 auto`）与元信息上限保护（`max-width: 190px; flex: 0 1 auto`）分配收缩权重，并在 `<= 1280px` 隐藏 `.app-titlebar.has-center-island .bot-v4-top-meta` 避免窄屏残字。
- `static/bot.js`：为 `.bot-v4-top-node` 与 `.bot-v4-top-crumb` 补充 `title` 悬浮完整标题提示。
- `tests/verify_in_app_task_island_ui.py`：新增 Bot 单任务（`quick`）长标题详情回归，覆盖 `1600px` / `1440px` / `1440px@125%` / `1280px` / `960px` 与多次 `renderBotWorkspace` / `renderAppTitlebar` 刷新。

## 验证

- `PYTHONPATH=. python3 tests/verify_in_app_task_island_ui.py` 通过（离线合成数据），真图复核暗色/浅色/窄屏/移动视口零重叠。
- `bash scripts/verify.sh --ci` 全量门禁通过。
