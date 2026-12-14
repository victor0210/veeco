# 2026-12-14 · Bot 对话与任务详情共用消息气泡和输入框

适用分支 `feat/veeco-v0.5.0`。涉及 `static/bot.js`、`static/agent.js`、`static/app.js` 和 `static/app.css`。

## 原因与改动

Bot 对话给用户消息单独设置了浅灰背景、14px 圆角和 78% 宽度上限。对话区域上限为 780px，任务详情为 820px。当前消息、历史消息和事项对话现共用任务页的 `.cf-user` 与 `.cf-user-pill`。手机沿用任务页的窄屏配色和圆角。

输入框复用 `.session-composer-box` 和 `.session-composer-bar`，保留 Bot 草稿、附件、快捷菜单和执行器选择。输入区始终在工具栏上方，移除了旧版单行布局的宽度测量和动态切换。消息区上下留白覆盖滚动渐隐范围，防止首尾气泡褪色。Codex 皮肤同时使用任务和 Bot 的暗色变量，避免浅色系统下出现浅字白底。

## 验证

- 隔离数据库与无头 Chromium 使用同一段合成消息。桌面 1440px、1100px 和手机 390×844 共 7 组对比，均验证了气泡、画布、输入框和聚焦状态。消息与输入框边缘偏差均为 0px。5 组桌面气泡截图像素相同，2 组手机截图去除截图边缘的空白后气泡像素相同。
- `verify_bot_matter_parity_ui.py`、`verify_bot_pill_multiline_ui.py` 和 `verify_secretary_model_ui.py` 增加或更新了布局断言。另通过草稿保留、关键词高亮、历史滚动、单任务实时视图和移动端回归。
- `bash scripts/verify.sh --ci` 标准环境通过，Python 共 1670 项，跳过 9 项，耗时 282.7 秒。首次沿用开发服务的端口偏移和禁用中继参数，7 项依赖默认配置的浏览器池和中继测试失败。按 CI 默认参数重跑通过。
- `tests/ui_smoke.py` 在当前版本及未修改的 `ba659f2` 均等待已移除的 `#officeNav` 超时，未进入聊天页。上述专项回归直接使用现行 Bot 入口。
