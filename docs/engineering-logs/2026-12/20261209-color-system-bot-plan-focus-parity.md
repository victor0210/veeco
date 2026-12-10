# 2026-12-09 · 全站配色统一（Bot / Plan 选择区对齐 Agent 工作台）与输入框聚焦零多余外框

- **背景与问题**：
  1. Veeco Bot 相关页面、悬停摘要卡及历史看板/弹窗中残留冷蓝灰/Slate 色板（如 `rgba(15, 23, 42, ...)`、`rgba(15, 15, 20, ...)`、`#64748b`、`#94a3b8`），与 Agent 工作台纯中性炭灰阶（`#181818` / `#1A1A1A` / `#1F1F1F` / `#222222` / `#252525` / `#262626` / `#272727` / `#2F2F2F`）存在明显色温与明度割裂；
  2. Plan 执行方案卡（`.ap-plan-card`）、交互式问答卡（`.ap-qa-card`）与命令补全浮层（`.ap-slash-popover.is-dark`）在暗色及「浅色主题 + `.skin-codex`」组合下存在部分 Token 缺失或回落到浅色变量的问题；
  3. 各类文本输入框与组合输入卡聚焦输入态容易出现浏览器默认 `outline` 或多余外环阴影，影响整体克制视觉。
- **核心改动**：
  1. **全站配色体系沉淀至 `veeco-dev-skill`**：
     - 新增权威色阶文档 `.agents/skills/veeco-dev-skill/references/color-design-system.md`，以 Agent 工作台为全站唯一配色真源，明确表面层级、文字层级、边框交互态、语义色、子模块 Token 别名契约（`--bot-*` / `--hc-*` / `.ap-plan-*` / `.ap-qa-*` / `.ap-slash-popover.is-dark`）及聚焦零多余外框规范；
     - 同步更新 `.agents/skills/veeco-dev-skill/SKILL.md`、`.agents/skills/veeco-dev-skill/references/project-norms.md`（`VEECO-UI-003`）与 `docs/设计规范.md`。
  2. **样式统一与聚焦态收口（`static/app.css` / `static/views.js` / `static/app.js`）**：
     - 完整对齐 `.session-shell.skin-codex, .agent-workspace.skin-codex` 与 `html[data-theme="dark"]` 全部核心与语义 Token；
     - 统一全站悬停预览卡与浮层配色：清理 `#apPreviewCard`（Bot 右侧任务列表与左侧边栏悬停预览卡，原偏蓝冷暗灰 `#17181C`）、`#apTooltip`（原 `#22242A`）、`#apTurnDotCard`、`.ap-org-menu` / `#apAgentPlusMenu` / `#apBriefingMenu`、`dialog.dialog-jump`（原 `#1C1D20`）、`.office-briefing-bubble` 与 `.rpm-fs-*` 残留冷蓝暗色；浅色统一 `#FFFFFF` 卡片底 + `#171717/#404040/#737373` 字色，暗色与 `.skin-codex` 统一 `#252525`（浮层）/ `#222222`（弹窗）纯中性炭灰底 + `#F8F8FA/#E4E4E8/#BDBDC4` 字色，并通过 `_isApTipDark()` / `isDarkMenu` 保障「浅色主题 + `.skin-codex`」自包含高对比度；
     - 为 `.ap-slash-popover.is-dark` 显式声明自包含暗色中性 Token，修复「浅色主题 + `.skin-codex`」挂载于 `document.body` 时文字回落浅色黑字的问题；
     - 清理 Bot 页面（`.bot-v4-shell`、`#apBotHoverCard`、`.bot-err-banner`、`.bot-buckets`、`.bot-dot`、`.bot-src-pill`、`.bot-dispatch-card`、`.bot-cap-pill`、`.bot-view-tab`、`.bot-kcard`、`.bot-chat-sheet-inner`、`.bot-detail-drawer`、DAG 工具栏/小地图及 `.bot-create-modal`）中残留的冷蓝/Slate 硬编码色值与阴影，统一映射核心语义 Token；
     - 统一收口全局及组合输入框（`.composer-box`、`.session-composer-box`、`.bot-pill-box`、`.bot-composer-card`、`.ap-plan-*`、`.ap-qa-input-row` 等）`:focus` / `:focus-visible` 为 `outline: none; box-shadow: none;`，仅保留外层容器 `:focus-within` 柔和 `var(--focus-border)` 过渡。
  3. **回归验收脚本**：新增 `tests/verify_color_system_parity_ui.py`，覆盖 Bot / Plan 卡 / QA 问答卡 / Slash 浮层在暗色、浅色、浅色+`.skin-codex` 及 `390×844` 移动端的色值、零多余 `outline` 与零 CSP/JS 报错断言。
- **验证证据（离线沙盒回归）**：
  - `PYTHONPATH=. python3 tests/verify_color_system_parity_ui.py` 通过（并人工核验暗色/浅色/Codex/`390×844` 截图）；
  - `PYTHONPATH=. python3 tests/verify_bot_panel_ux_ui.py`、`tests/verify_bot_ui.py`、`bash scripts/verify.sh --ci` 通过；
  - 纯静态 CSS 改动经 `http://127.0.0.1:8765/app.css`（`Cache-Control: no-cache`）刷新页面即生效，无需重启 Python 后端常驻服务。
