# 2026-12-09 · 精简 Bot 右侧任务悬停预览卡（移除错位进展行与调度层级后缀）

- **问题定位**：Bot 右侧任务列表悬停预览卡（`#apPreviewCard`）存在两处视觉与信息噪音：
  1. 复用未竟事项 `data-tip-progress` 渲染独立的「进展 已完成 3/3 步」行，文字标签宽度（`34px`）与上下图标列（`15px`）错位且字号/明度不一，待验收/已完成任务展示步数亦属冗余；
  2. 状态行追加内部调度术语后缀（如 `· L1 单体` / `· L3 编排`），破坏与侧边栏悬浮卡一致的极简信息密度。
- **核心改动**：
  - `static/bot.js`（`_botMatterPreviewAttrs`）：移除 `L0/L1/L2/L3` 调度层级后缀与独立 `data-tip-progress` 行；`待验收` / `已完成` 任务保持纯 3 行图标对齐布局（工作线 / 更新时间 / 纯状态），仅在 `running` / `blocked` / `waiting_ext` 活跃态将精简进度内联并入状态行（如 `推进中 · 2/3 步`、`推进中 · 0/4 阶段`），并过滤任务类模板 `digest_md` 避免误透出冗余摘要。
  - `static/views.js`（`showApPreviewCardFor`）与 `static/app.css`：将 3 行图标元信息连续排布；若未竟事项存在 `进展` / `下一步`，独立收拢至底部分隔区 `.ap-tip-card-resume`，不再打断上方图标列对齐。
  - `tests/verify_bot_panel_ux_ui.py`：补齐「待验收（含 3/3 影子步数）」与「推进中」悬浮卡回归断言，验证零 `L1/L3/单体/编排/进展` 泄露且 3 行图标中心与文本左缘对齐误差 `<= 1.0px`。
- **验证结果**：
  - 语法与 Playwright 真图复核：`node --check static/bot.js static/views.js`、`tests/verify_bot_panel_ux_ui.py` 全通过，已检视「待验收」与「推进中」实渲截图；
  - 线上常驻服务：`http://127.0.0.1:8765` 纯静态资源 `/bot.js`、`/views.js`、`/app.css` 已直接加载新版本，无需重启后端进程。
