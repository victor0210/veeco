# 2026-12-09 · 对话流与输入框衔接处增加上下渐变渐隐遮罩

- **问题定位**：任务会话（`.session-scroll`）、直接对话（`.chat-scroll`）、像素办公室汇报气泡（`.briefing-body`）、Veeco Bot 对话流（`.bot-v4-stream-scroll` / `.bot-feed-scroll`）与待办流（`.todo-scroll`）在长消息滚动时，正文文字直接在滚动容器底部（输入框 / `context` 用量条上方）与顶部（标题栏下方）被硬裁切，视觉过渡生硬。
- **核心改动**：
  - `static/app.css`：
    - 为全站同类会话滚动容器统一应用多段平滑 alpha `mask-image` / `-webkit-mask-image` 渐隐遮罩（桌面端顶部 `18px` 四段缓出、底部 `42px` 五段缓出；QA 浮层态底部 `44px`；`.bot-v4-stream-scroll.is-node-live` 顶部 `12px`；移动端 `<= 760px` 顶部 `14px`、底部 `28px`/`30px`）；
    - 采用透明通道 `mask-image` 而非固定背景色叠层，自动适配浅色、暗色、Codex、暖纸与毛玻璃等全部皮肤，无色差接缝且严格遵守 CSP 零内联样式约束；
    - 同步保证 `padding-top >= 顶部渐隐高度` 且 `padding-bottom >= 底部渐隐高度`（桌面端 `44px`、QA 浮层 `58px`、移动端 `30px`/`42px`），确保停在首行或滚到底部时末行正文与消息操作栏保持 100% 不透明，并保持 `.agent-stage.is-blank .chat-scroll` 空白欢迎态关闭遮罩；
    - 统一收紧 `.session-composer` / `.composer-dock` / `.briefing-foot` / `.bot-composer-dock` / `.todo-composer-dock` 顶部间距（`2px`）与 `.bot-v4-composer-dock`（`4px`），衔接更自然。
  - `tests/verify_scroll_fade_mask_ui.py`：新增 Playwright E2E 与 2× 视觉回归脚本，覆盖深色/浅色任务会话中段与滚底、直接对话空白态与长文态、以及 `390×844` 移动端遮罩、内边距与 `<= 1.5px` 对齐断言。
- **验证结果**：
  - `python3 tests/verify_scroll_fade_mask_ui.py` 通过，2× 实渲图核验深色/浅色/移动端上下边缘均平滑渐隐且滚到底部时末行 100% 清晰；
  - `bash scripts/verify.sh --ci` 通过；
  - 本机常驻服务 `http://127.0.0.1:8765/app.css` 实时从磁盘读取生效（刷新页面即可见），无需重启后端进程。
