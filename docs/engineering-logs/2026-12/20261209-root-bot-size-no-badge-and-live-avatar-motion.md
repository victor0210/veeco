# 2026-12-09 · Root Bot 去角标大尺寸层级与全站 Bot 头像实时动效

- **适用分支**：`dev/pc`
- **涉及模块**：`static/bot.js`、`static/app.css`、`tests/verify_bot_group_ui.py`

## 关键改动

| 改动点 | 说明与影响 |
| --- | --- |
| 移除 Root Bot 右下角星形角标，改用默认更大尺寸区分主从层级 | `_renderBotGroupRailButtonHtml()` 对主 Bot（`is_master`）不再输出 `.bot-status-pip` 角标，彻底消除对近景头像面部细节的遮挡；CSS 同步调整主 Bot 尺寸为桌面 `44×44`（子 Bot `36×36`）、移动端 `40×40`（子 Bot `34×34`），且未选中态缩放（`0.93` ≈ `40.9px`）仍大于子 Bot 选中态（`36px`），并校准左侧指示条 `::before` 偏移与高度（`-9.5px / 22px`、移动端 `-6.5px / 20px`） |
| 选定后的 Bot 头像在全站界面持续播放动效 | `_renderBotMascot()` 对 20 款近景 WebP 头像由仅配置弹窗预览播放改为除 20 格选择缩略图（`bot-shape-svg`）外全量接入 `<source media="(prefers-reduced-motion: no-preference)" srcset="...-motion.webp">`（覆盖左侧 Bot Rail、顶栏药丸、消息头像、悬停总结卡、名称/配置弹窗与全组总览），系统开启减少动态效果时自动回退静态 `.webp`；手绘/黏土头像 CSS 动画规则同步放开至 `:not(.bot-shape-svg)` |
| 后台轮询就地补丁保留活体动画节点 | `_botPatchElInPlace()` 对未变更的 `.bot-closeup-avatar`、`.bot-drawn-avatar` 与 `.bot-clay-avatar` 直接复用现有 DOM 节点，防止定时刷新重建 `<picture>` / `<svg>` 导致动效重播或卡顿 |

## 验证证据

- **静态与门禁**：`node --check static/bot.js` 通过；`bash scripts/verify.sh --ci` 静态卫生/CSP/白名单/全仓 91 Python + 39 JS 语法/全部 Node 测试通过，Python 单测 527/529 通过（仅无关的 `test_browser_pool.py` 2 项本机池路由用例返回 500，与本次前端改动无关）；`tests/test_bot_group.py` 全量通过。
- **浏览器 E2E 与真图视觉复核**：`PYTHONPATH=. python3 tests/verify_bot_group_ui.py` 通过（覆盖无角标、主 Bot 桌面/移动端更大尺寸、选定后侧栏/顶栏/消息加载 `-motion.webp` 且实测帧像素持续变化、`prefers-reduced-motion: reduce` 回退静态图，并人工复核深色、浅色与 `390×844` 移动端截图）。
- **本机常驻服务核验**：纯静态前端资源改动，`http://127.0.0.1:8765/health` 健康，`/bot.js` 与 `/app.css` 实时返回最新内容，无需重启后端常驻进程（前端页面刷新即可生效）。
