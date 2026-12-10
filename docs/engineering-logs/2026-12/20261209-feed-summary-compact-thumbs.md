# 2026-12-09 · 信息流与总结图片统一收紧为紧凑缩略图

- **问题定位**：
  - 信息流产物图片预览条（`.cf-art-thumbs` / `.cf-art-thumb-card`，覆盖任务运行中实时流、Bot 内嵌 DAG 节点详情流、已完成任务交付区与像素办公室汇报）原为 `width: 100%; max-height: 196px`，2 张截图并排即占据整行大片纵向高度。
  - 总结与对话正文中的 Markdown 图片（`.md-figure` / `.md-img` 与行内 `.md-img-inline`，覆盖任务交付总结、Bot 汇总消息、Bot 内联任务卡片与直接对话）原为 `max-height: 320px` 纵向独占堆叠（行内 `max-width: 220px; max-height: 140px`），多张验证截图叠加时显著拉长页面阅读流。
- **核心改动**：
  - `static/app.css`：
    - 产物缩略图条（`.cf-art-thumbs` / `.image-copy-wrap.is-art-thumb` / `.cf-art-thumb-card`）桌面端统一收紧至 `height: 68px; max-width: min(124px, 100%)`（`gap: 6px`，与用户发送附件缩略图视觉体量一致），`<= 760px` 移动端收紧至 `height: 58px; max-width: min(104px, calc((100% - 5px) / 2))`。
    - 总结 Markdown 块级图片（`.md-figure-row` / `.md-figure` / `.md-img`）桌面端收紧至 `height: 76px; max-width: min(144px, 100%)`，移动端 `height: 68px; max-width: min(132px, 100%)`；图注 `figcaption` 使用 `width: 0; min-width: 100%` 严格贴合缩略图宽度并单行省略（含完整 `title` 悬浮提示）；行内图片（`.md-img-inline`）收紧至桌面 `height: 56px; max-width: 112px`、移动 `48px / 96px`。
    - 悬浮复制按钮（`.cf-art-thumbs .image-copy-btn` / `.md-figure .image-copy-btn` / `.image-copy-wrap.is-inline .image-copy-btn`）按缩略图尺寸收紧为桌面 `24×24px`（行内 `22×22px`）、触屏 `28×28px`，避免遮挡小缩略图主体；点击仍正常打开全尺寸 Lightbox 缩放与图集切换。
  - `static/views.js`：
    - `markdown()` 自动将连续独立图片行（允许中间空行）归组为横向自适应容器 `<div class="md-figure-row">...</div>`，并为 `figcaption` 补充完整 `title` 属性。
  - `static/app.js`：
    - `_collectLightboxGallery()` 补充 `.bot-v4-stream` 容器作用域，确保 Bot 对话信息流点击缩略图预览时仅在当前信息流内切换图集。
  - `tests/verify_feed_summary_thumbs_ui.py` & `tests/verify_image_lightbox_ui.py`：
    - 新增端到端与 2× 视觉回归脚本，覆盖任务总结多图横向单排 + 图注贴宽 + 行内图 + 产物缩略图（桌面深/浅色）、Bot 汇总信息流、Bot 内嵌运行中 DAG 节点流及 `390×844` 移动端；同步校准移动端触控复制按钮断言至 `28px` 紧凑规格。
- **验证结果**：
  - **离线 Playwright 回归与真图复核**：`tests/verify_feed_summary_thumbs_ui.py`、`tests/verify_image_lightbox_ui.py`、`tests/verify_user_att_compact_row_ui.py` 全通过，0 `console.error` / `pageerror`，零横向溢出。
  - **全仓统一门禁**：`bash scripts/verify.sh --ci` 的卫生/CSP/白名单、91 个 Python 语法、39 个前端/Electron/扩展 JS/MJS 语法及全量 Node 单测（含 `weekly_preview.test.cjs` 20/20）全部通过；576 项 Python 单测中 574 项通过，2 项失败均与本次缩略图改动无关（`test_work_tracks` 单独复跑已通过，`test_bot_rail_search.test_cross_bucket_search_snippets_and_ranking` 为 `dev/pc` 既有无关失败）。
  - **常驻服务核验**：静态资源由 `127.0.0.1:8765` 以 `Cache-Control: no-cache` 实时按文件 mtime/size 输出最新 ETag，无需重启后端服务，刷新前端即生效。
