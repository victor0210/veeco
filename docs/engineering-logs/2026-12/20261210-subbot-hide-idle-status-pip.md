# 2026-12-10 · 子 Bot 空闲态隐藏头像灰点与悬浮卡「就绪」状态标签

- **适用分支**：`dev/pc`
- **涉及模块**：`static/bot.js`、`static/app.css`、`tests/verify_bot_group_ui.py`

## 关键改动

| 改动点 | 说明与影响 |
| --- | --- |
| 统一活跃状态信号判定 `_botHasActiveStatusSignal(tone)` | 仅当 `tone === 'running' \|\| tone === 'urgent'`（含 `blocked` 映射的 `urgent`）视为需要主动提示的活跃态；`idle` 与 `done` 均不输出冗余圆点与状态胶囊 |
| 左侧 Bot Rail 子 Bot 头像角标按需亮起 | `_renderBotGroupRailButtonHtml()` 仅在非主 Bot 且活跃态时输出 `.bot-status-pip.is-running`（蓝点）或 `.bot-status-pip.is-urgent`（红点）；空闲态彻底省略 DOM 节点，消除「灰色圈圈」视觉干扰；CSS 同步将 `.bot-status-pip.is-idle` / `.is-done` 设为 `display: none` 兜底，并将 `bot-status-pip` / `bot-shortcut-badge` 纳入 `_BOT_STRUCT_CLASSES` 保证就地补丁稳定 |
| 悬浮信息卡 `#apBotHoverCard` 空闲态隐藏右上角状态胶囊 | `_renderBotHoverCardInnerHtml()` 仅在运行/急件态渲染 `.bot-hc-status`（如 `• 推进中 · N`、`• 待关注 · N`）；空闲态不再显示灰点 `• 就绪` 标签，让标题与职责副标题自然伸展 |

## 验证证据

- **静态与门禁**：`node --check static/bot.js` 通过；`bash scripts/verify.sh --ci` 的仓库卫生/CSP/白名单、91 个 Python 语法、39 个前端/Electron/扩展/中继 JS 语法与全量 Node 单测全部通过；Python 单测 576/577 通过（仅无关的 `test_bot_rail_search.py` 1 项后端搜索计数失败）；`tests/test_bot_group.py` 10/10 通过。
- **浏览器 E2E 与真图视觉复核**：独立隔离 Playwright 回归验证与 `tests/verify_bot_shortcut_ui.py` 均通过（覆盖主 Bot 无角标、空闲子 Bot 隐藏头像灰点与悬浮卡状态胶囊、运行中子 Bot 亮蓝点与蓝色 `推进中` 胶囊、急件子 Bot 亮红点与红色 `待关注` 胶囊），并人工复核深色、浅色与 `390×844` 移动端真实截图，零控制台/页面报错。
- **本机常驻服务核验**：纯静态前端改动，`http://127.0.0.1:8765/health` 健康且 `/bot.js` 已实时返回最新代码，刷新前端页面即可生效，无需重启后端服务。
