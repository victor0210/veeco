# 2026-12-09 · 悬停预览卡收小字号、加宽容器并回填完整任务标题

- **问题定位**：任务列表悬停预览卡（`#apPreviewCard` / `.ap-tooltip.is-card`）原先仅宽 `288px`、标题字号 `13.5px` 且限制 3 行，同时后端同步事项标题时会按 44 字截断，导致较长任务在悬停预览时只能展示前半句即以省略号截断，信息密度偏低。
- **核心改动**：
  - `static/app.css`（`.ap-tooltip.is-card` / `.ap-tip-card-*`）：
    - 预览卡宽度由 `288px`（上限 `min(312px, 78vw)`）加宽至 `360px`（上限 `min(384px, 80vw)`），内边距收紧至 `11px 14px`、块间距 `8px`；
    - 标题 `.ap-tip-card-title` 字号由 `13.5px` 降为 `12px`（字重 `540`、行高 `1.46`），最大行数由 `3` 行放宽至 `5` 行；
    - 摘要 `.ap-tip-card-snippet` 调整为 `11.5px` / `3` 行；底部元信息行 `.ap-tip-card-row` 字号由 `12.5px` 降为 `11.5px`、图标 `14px/13px`、行距 `5px`。
  - `workbench/secretary_prep.py`（`_resolve_matter_preview_title`、`build_workspace`）：针对以 `…` / `...` 截断的 `task:` / `cand:` 事项，批量从 `candidates.body` / `title` 与 `digest_md` 回填最长 180 字的 `preview_title`（仅当前缀与截断前标题一致时生效，绝不覆盖用户手动重命名）。
  - `static/bot.js`（`_botMatterPreviewAttrs`）：悬停卡片优先读取 `m.preview_title || rawTitle` 写入 `data-tip`。
  - `tests/test_secretary_v4.py`（`test_preview_title_hydrates_truncated_task_without_overriding_manual_rename`）：修复测试夹具使用 `create_candidate` + `confirm` + `sync_matters_from_sources`，覆盖长标题回填与手动改名防覆盖。
- **验证结果**：
  - **离线单元测试**：`python3 -m unittest tests.test_secretary_v4 -v` 18/18 全通过。
  - **离线 Playwright 2× 真图复核**：验证 `width = 360px`、`titleFontSize = 12px`、`rowFontSize = 11.5px`、5 行上限、105 字中文任务完整回填无截断（`scrollHeight == clientHeight == 70px`），深色/浅色与配色一致率回归（`tests/verify_color_system_parity_ui.py`）全通过。
  - **真机/常驻服务校验**：`local.apliot.server` 已运行新版本后端代码与静态资源，`GET http://127.0.0.1:8765/health` 返回 `ok: true`，`/app.css` 实时返回 `width:360px` / `font-size:12px`，SQLite `PRAGMA integrity_check` 为 `ok`。
