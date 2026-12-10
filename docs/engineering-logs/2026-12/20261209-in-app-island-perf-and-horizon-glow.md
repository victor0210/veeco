# 2026-12-09 · 顶部灵动岛性能热路径治理与底光舞台视觉升级

- **适用版本 / 分支**：`v0.1.x` · `dev/pc`
- **涉及模块**：`static/app.css`、`static/views.js`、`static/app.js`、`tests/verify_in_app_task_island_ui.py`

## 问题背景

1. **整体应用卡顿回潮**：引入顶部居中胶囊后，CDP LayerTree 与 Performance 实测暴露出四类叠加瓶颈：
   - `.tb-island-dot.is-run` 在带有 `-webkit-app-region: drag` 的 `#appTitlebar` 内运行 `1.8s infinite` 的 `transform: scale()` 动画（`tiDotPulse`），不仅持续触发 GPU 合成层与高刷唤醒，还诱发全宽标题栏 `Overlap` 层；
   - `#appTitlebar` 缺少 `contain: layout style`，且 `_syncBotTitlebarBounds` 在 `renderAppTitlebar()` 中同步调用多次 `getBoundingClientRect()` 并将 `--bot-titlebar-*` / `--island-*` 写回 `#appTitlebar` 祖先节点，造成同步强制回流与整栏样式重算；
   - 顶部胶囊引入 4 条 `#workspace:has(.session-shell.skin-codex / .agent-workspace.skin-codex) .tb-island-*` 及多条 `.app-titlebar:has(...)` 规则，且每次 `shell()` 轮询均无条件执行 `_syncBotMascotColors(el)` 与全树 `querySelector`；
   - `#sidebar` 未开启 `contain: layout style paint`，侧边栏内运行中动效外溢触发了一整张 `1440×900` 全屏 `Overlap` GPU 图层覆盖主工作区。
2. **视觉风格割裂**：Bot 页 `.tb-island-cluster` 此前用厚边框 `#222` 灰胶囊取代了原有的底部漫反射舞台光晕，并把 36px 探头头像压缩为 20px 小方块，质感明显落后于原有「底部灯光」设计。

## 关键改动

1. **性能热路径清理（`static/views.js` + `static/app.js` + `static/app.css`）**：
   - **消除标题栏常驻无限动画**：移除 `.tb-island-dot.is-run` 的 `tiDotPulse` 无限 `transform` 关键帧，改为静态柔光指示点，标题栏稳态运行动画归零（`titlebar_anims = []`）；
   - **CSS 隔离与零 `:has()` 迁移**：为 `.app-titlebar` 增加 `contain: layout style`、为 `.sidebar` 增加 `contain: layout style paint`（消除全屏 `1440×900` 与 `1004×53` 冗余 `Overlap` GPU 层）；在 `renderAppTitlebar()` 直接维护 `has-bot-pill` / `has-bot-cluster` / `has-center-island` / `is-island-flash-ok` / `is-island-flash-warn` / `is-dark-surface` 类名，彻底移除胶囊与顶栏的 `#workspace:has(...)` 与 `.app-titlebar:has(...)` 选择器；
   - **零强制同步回流与精准变量写入**：`_syncBotTitlebarBounds()` 改为 `requestAnimationFrame` 合批测量，自定义属性直接写入目标子节点（`.tb-crumb` / `#tbIslandCenter`）而非 `#appTitlebar`；`_syncBotMascotColors(el)` 仅在 `tplChanged` 时执行；`_isTaskIslandDarkSurface()` / `_syncTaskIslandSurfaceTone()` 按主题与 `data-bubble-skin` 快速短路并在 `applyBubbleSkin()` 中同步更新。
2. **底光舞台视觉升级（`static/app.css`）**：
   - **Bot 页融合态（`.tb-island-cluster`）**：去边框、去阴影、回归底边对齐（`38px` 贴底）与完整 36px 探头头像，延续深色/Codex 下标志性的宽幅底光光晕（`::before` + 柔和径向底光洗色），右侧以极轻半透明状态芯片（`24px`）自然承接计数；T3 静默流光时底部光晕同步平滑切换为翡翠绿 / 琥珀金并伴随单次 GPU 扫光，告别生硬外描边。
   - **非 Bot 页居中胶囊（`#tbIslandCenter > .tb-island-pill`）**：高度收紧为 `26px`、改为无阴影半透明玻璃质感，深色/Codex 下在 `#tbIslandCenter::before` 叠加克制的底部漫反射语义光晕，全站视觉语言统一。

## 验证证据

- **离线 / 自动化回归与性能对比（Playwright + Chromium CDP）**：
  - 30 次顶栏边界属性更新：`LayoutDuration` 由 `4.8ms` 降至 `0.3ms`（约 16× 提速），`RecalcStyleDuration` 由 `6.4ms` 降至 `3.1ms`；
  - 20 次 `renderAppTitlebar(tplChanged=true)`：仅触发 `1` 次合批布局（`0.1ms`），彻底消除同步强制回流；
  - Session 页 GPU 合成层：消除全屏冗余 `1440×900` 与 `1004×53` `Overlap` 图层，标题栏常驻动画数量降至 `0`；
  - `PYTHONPATH=. python3 tests/verify_in_app_task_island_ui.py`：通过（新增无边框/无阴影、36px 探头头像、底光渐变、`contain: layout style`、标题栏零常驻动画断言，暗/亮/Codex/960px 窄窗/390×844 真图视觉复核通过）；
  - `PYTHONPATH=. python3 tests/verify_bot_header_stability_ui.py`：通过（`0.0px` 抖动）；
  - `PYTHONPATH=. python3 tests/verify_bot_high_load_motion_ui.py`：通过；
  - `bash scripts/verify.sh --ci`：Hygiene / 静态白名单 / CSP / 裸 `<select>` / 语法 / Node 单测全绿（Python 单测见运行结果明细）。
- **真机 / 常驻服务实测**：
  - 本机 `http://127.0.0.1:8765/health` 健康在线，静态资源（`/app.css`、`/views.js`、`/app.js`）为磁盘直出实时生效（`Cache-Control: no-cache`），刷新客户端即时生效，无需重启后端或重打 Electron。
