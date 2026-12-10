# 2026-12-09 · 用户已发送消息图片缩略图收小与自适应单排展示

- **问题定位**：用户消息附件条（`.cf-user-atts` / `.cf-user-att`，覆盖 Veeco Bot、任务会话、直接对话与像素办公室汇报气泡）原单张缩略图高达 `112px`、宽至 `190px`（间距 `8px`），发送 4 张截图时即被迫折成 `3 + 1` 两排，占位偏大。
- **核心改动**：
  - `static/views.js`（`renderCfAttachments`）：按媒体数量分档输出密度类名——`4` 张 `.is-row-4`、`5–6` 张 `.is-dense`、`7–8` 张 `.is-ultra-dense`、`>=9` 张 `.is-ultra-dense.is-max-dense`（严守 CSP，零内联 `style`）。
  - `static/app.css`（`.cf-user-atts` / `.cf-user-att` / `.image-copy-btn`）：
    - 桌面端常规缩略图收紧至 `height: 68px`、`max-width: 112px`、`gap: 6px`，视频缩略图与复制按钮同步收紧（`24×24px` / 超高密度 `22×22px`，触屏保持 `28×28px`）；
    - 为 `.cf-user-atts` 增加 `width: 100%` 并对 `.is-row-4` / `.is-dense` / `.is-ultra-dense` / `.is-max-dense` 的直系项设置容器自适应上限（`min(112px, calc((100% - 18px) / 4))`、`min(96px, calc((100% - 25px) / 6))`、`min(84px, calc((100% - 28px) / 8))`、`min(68px, calc((100% - 44px) / 12))`），同时在 `<= 760px` 移动端维持 2–4 张单排、超高密度按 `64×46px` 规整换行不挤占触控热区。
  - `tests/verify_user_att_compact_row_ui.py`：补齐任务附件绑定、新增 10 张极高密度与 `1080×900` 窄屏桌面验证，并修复移动端等待选择器。
- **验证结果**：
  - **离线 Playwright 回归与 2× 真图复核**：`PYTHONPATH=. python3 tests/verify_user_att_compact_row_ui.py` 全通过，覆盖深色/浅色桌面 `1440×960`（2/4/6/8/10 张均 1 排）、窄桌面 `1080×900`（4/6/8 张均 1 排）、悬停复制按钮、点击大图 Lightbox、任务会话流（`.session-workspace .cf-user`）以及 `390×844` 移动端（2/4 张单排、零横向溢出）。
  - **真机/常驻服务静态资源校验**：`http://127.0.0.1:8765/app.css` 与 `/views.js` 响应 `Cache-Control: no-cache` 并按文件 mtime/size 实时刷新 ETag，刷新前端页面即生效，无需重启后端常驻进程。
