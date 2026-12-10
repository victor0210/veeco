# 2026-12-09 · 修复左侧 Bot 栏选中态外框被角标遮挡、主 Bot 星标与顶栏 2px 断线

- **问题定位**：左侧 Bot 栏（`.bot-group-rail`）存在四处叠加样式缺陷：
  1. **选中态外框被右下角角标遮挡/切穿**：选中态外扩双环（`box-shadow: 0 0 0 2px var(--bot-sb), 0 0 0 3.5px var(--bot-ink)`）位于头像外侧 `2px–3.5px`，而右下角主 Bot 星标（`16×16`、`right/bottom: -3px`）与状态圆点（`11×11`、`right/bottom: -2px`）带 `2px` 描边向外突出，直接压在并切穿外框右下圆弧；
  2. **左侧激活竖条压线**：`.bot-avatar-btn::before` 的 `left: -11px` 相对居中按钮向左溢出 `0.5px`，压住 `.sb-rail` 右侧分隔线；
  3. **顶栏 2px 断线**：`#workspace:has(.bot-v4-shell)` 沿用默认 `grid-template-rows: 42px minmax(0, 1fr)`，但 `#appTitlebar` 覆盖为 `height: 44px`，配合 `.bot-group-rail` 的 `z-index: 12`（高于顶栏 `10`），使 Bot 栏向上顶出 `2px` 遮断顶栏底边框；
  4. **主 Bot 星标基线偏斜**：原角标使用 Unicode `★` 字符受字体基线影响居中略偏。
- **核心改动**：
  - `static/app.css`：
    - 保留选中态外框（桌面端 `box-shadow: 0 0 0 2px var(--bot-sb), 0 0 0 3.5px var(--bot-ink)`，移动端 `<= 768px` 为 `1.5px / 3px`），并将深色基础描边选择器收窄为 `html[data-theme="dark"] .bot-avatar-btn:not(.is-active):not(:focus-visible) .bot-mascot-svg`，防止优先级覆盖选中态外框；
    - 将主 Bot 星标（`14×14`、`border: 1.5px`、激活态 `right/bottom: 1.5px`）与状态圆点（`10×10`、`border: 1.5px`、激活态 `right/bottom: 2px`）内收至头像圆角内部（非选中缩放态同步内收至 `3.5px`/`4px`），几何半径完全落在 `11px` 头像圆角内，使外框 360° 完整连续、与角标零遮挡；
    - 调整 `.bot-group-list` 为 `padding: 6px 0 12px; gap: 10px;`，确保子 Bot 列表首项选中时外框上缘不被滚动容器裁切；
    - 同步 `#workspace:has(.bot-v4-shell):has(.sidebar:not([hidden]))` 的 `grid-template-rows` 为 `44px minmax(0, 1fr)`、`#appTitlebar` 改为 `height: 100%; min-height: 44px;`、`.bot-group-rail` 层级降至 `z-index: 8`，左侧竖条收齐至 `left: -11.5px; width: 3px`。
  - `static/bot.js`：将主 Bot 角标由文本 `★` 替换为居中矢量 `<svg class="bot-master-star-svg">`。
  - `tests/verify_bot_group_ui.py`：补充顶栏齐平、左侧指示条不越界、矢量星标、深色选中外框存在性及角标完全落于头像边界内不遮挡外框的回归断言。
- **验证结果**：
  - Playwright 端到端与 2× 真图复核：`tests/verify_bot_group_ui.py`、`tests/verify_bot_panel_ux_ui.py`、`tests/verify_bot_ui.py` 全通过，深色/浅色主 Bot 选中、子 Bot 选中与 `390×844` 移动端实渲图确认 360° 外框完整无遮挡、无裁切；
  - 本机常驻服务：`http://127.0.0.1:8765/app.css` 实时生效，无需重启后端进程。
