# 2026-12-09 · 收紧 Bot 右侧任务列表间距并对齐 Codex 侧边栏字号与配色

- **问题定位**：Bot 右侧任务面板（`#botTaskPanel`）中各分组（`待拍板` / `待验收` / `近期交付` / `已完成`）的列表行与组间留白偏松，且默认文字采用高对比纯白（`--bot-ink: #F4F4F6`、`font-weight: 450`、`12.5px`），与左侧 Codex 项目树（`13px`、`font-weight: 400`、`#E4E4E8` / `#404040`、柔和次级灰 `#9C9CA4` / `#8E8E93`）的轻盈密度和视觉层次不一致。
- **核心改动**：
  - `static/app.css`：
    - 在亮/暗两套 `.bot-v4-shell` 令牌中新增 `--bot-row-ink`（`#404040` / `#E4E4E8`）、`--bot-row-active-ink`（`#0D0D0D` / `#FFFFFF`）与 `--bot-row-meta`（`#8E8E93` / `#9C9CA4`），与左侧 `.sb-tree-item` / `.sb-tree-age` 配色一致；
    - 统一 `.bot-matter-row` 为 `font-size: 13px; font-weight: 400; line-height: 1.35; letter-spacing: -0.005em; min-height: 26px; padding: 3.5px 8px;`（行步距 `27px`，悬停/选中再提亮至 `--bot-row-active-ink`），同步收齐 `.bot-matter-row.has-tree` / `.bot-matter-main`、`.bot-tree-stage-row` / `.bot-tree-child` 与 `.bot-rp-pulse`；
    - 收紧 `.bot-v4-grp`（`display: flex; flex-direction: column; gap: 1px; margin-bottom: 6px;`）、`.bot-v4-grp-head`（`min-height: 22px; font-size: 11.5px; font-weight: 500;`）、`.bot-completed-grp`（`margin-top: 4px; padding-top: 5px;`）与 `.bot-v4-grp.is-recent-done-grp`（`margin-top: 3px; padding-top: 4px;`），减少标题与首行、分组与分隔线之间的多余空白；
    - 同步调整 `.bot-row-meta` 为 `11.5px / 400 / var(--bot-row-meta)`，移动端 `@media (max-width: 768px)` 保持 `min-height: 32px` 触控高度。
  - `tests/verify_bot_panel_ux_ui.py`：补充行高（`24–28px`）、行步距（`25–29px`）、字号字重（`13px / 400`）与暗色文字/元信息颜色（`#E4E4E8` / `#9C9CA4`）的回归断言。
- **验证结果**：
  - `tests/verify_bot_panel_ux_ui.py`、`tests/verify_bot_completed_verify_ui.py`、`tests/verify_bot_ui.py` 全通过，已核验暗色、浅色、`推进中` 多阶段树及 `390×844` 移动端真图；
  - `bash scripts/verify.sh --quick` 全通过；
  - 纯静态 CSS 变更已通过 `http://127.0.0.1:8765/app.css`（`Cache-Control: no-cache` + ETag）即时生效，刷新页面即可看到新样式，无需重启 Python 后端进程。
