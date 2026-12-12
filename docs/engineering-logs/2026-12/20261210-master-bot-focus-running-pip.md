# 2026-12-10 · 修复主 Bot 聚焦态运行中小蓝点消失与派工首帧同步

- **适用版本 / 分支**：`v0.1.2` · `feat/veeco-v0.3.0`
- **涉及模块**：`static/bot.js`、`static/app.js`、`workbench/bot_hub.py`、`workbench/bot_group.py`、`workbench/server.py`、`tests/test_bot_group.py`

## 现象与根因

1. **主 Bot 聚焦后小蓝点消失**：合并左侧全局单栏时，`static/bot.js` `_renderBotGroupRailButtonHtml()` 在主 Bot `running` 分支误写为 `showPip = !isActive`。切换到子 Bot（如 `Tiki`）或任务详情（`rightMode !== 'chat'`）时主 Bot 非激活，蓝点正常显示；一旦点击聚焦主 Bot（`isActive === true`），`!isActive` 置为 `false`，导致有后台任务运行中时主 Bot 右下角 `.bot-status-pip.is-running` 小蓝点被隐藏，与子 Bot 及主 Bot `urgent` 红点的常驻语义不一致。
2. **首屏空闲态防假蓝点闪烁与子 Bot 派工首帧同步**：`bot_group_members` 表中 `master` 初始默认 `status='running'`，`/api/state` 的 `snapshot_summary()` 原先直接透出未对齐计数的静态 `status`，且 `/api/bot/thread/record-task` 未随响应下发最新 `bot_group`，导致子 Bot 刚派工首帧需等待异步 `loadBotWorkspace` 才点亮蓝点。

## 修复与防回归措施

- **统一聚焦与非聚焦运行态信号**：`static/bot.js` `_renderBotGroupRailButtonHtml()` 移除主 Bot `running` 分支的 `!isActive` 限制，当存在运行中事项/任务时聚焦与非聚焦均保留 `.bot-status-pip.is-running`；同时校验已水合工作台状态与实时计数，确保 `0` 运行、`0` 待处理空闲态（含首屏冷启动）不渲染假蓝点。
- **后端摘要对齐与派工首帧直出**：`workbench/bot_hub.py` `snapshot_summary()` 按实时事项计数对齐主 Bot `status`（`urgent` / `running` / `done`）；`workbench/bot_group.py` `_hydrate_member()` 将子 Bot 已归属活跃任务数纳入 `running` 判定；`workbench/server.py` `/api/bot/thread/record-task` 同步返回 `bot_group` 并由 `static/app.js` 首帧应用。

## 验证证据

- **离线 / 自动化回归**：运行 `bash scripts/verify.sh --ci` 与 `python3 -m unittest tests.test_bot_group`（含 Node VM 聚焦/非聚焦/冷启动空闲三态断言），并在无头 Playwright（`1280×820` 暗色/浅色主题）完成主 Bot 与子 Bot 切换聚焦真图核验。
- **真机 / 常驻服务实测**：按 `VEECO-OPS-004` 后台延迟重启本机常驻服务并无感刷新 `Veeco.app` 主窗口核验实窗 DOM 生效。
