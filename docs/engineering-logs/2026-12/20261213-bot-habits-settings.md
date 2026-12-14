# 2026-12-13 · 将 Bot 习惯收进设置

适用分支 `feat/veeco-v0.3.0`。涉及 `static/app.js`、`static/views.js`、`static/bot.js`、`static/app.css` 和 Bot 学习回执。

## 入口与行为

- 桌面和紧凑顶栏移除常驻按钮，保留任务面板开关。齿轮快捷菜单显示「Bot 习惯」和待审批提案数。全部设置可分别打开当前 Bot 习惯与全局规则。
- 复用 `botopenrules` 和原有管理页。跨页面进入时先关闭设置并切回 Bot 工作区。设置快捷入口与页内标签切换共用编辑状态清理逻辑，避免把草稿带入另一作用域。
- 移动设置重绘后将选中标签滚入可见区域。保留资料弹窗和移动更多菜单入口。未改变学习策略、审批权限、接口或数据库结构。

## 验证

- 临时数据库和独立无头浏览器通过 `verify_bot_habits_topbar_ui.py`、`verify_bot_completed_verify_ui.py`、`verify_chat_history_scroll_ui.py`、`verify_secretary_learning_ui.py`。覆盖浅色、暗色 Codex、765 像素紧凑顶栏和 390 × 844 移动布局。验证习惯保存、归档时长读回、项目归属修改和待审批提案提示。
- 隔离服务在端口 8788 启动并重启，健康检查通过，四个前端文件与源码一致，临时 SQLite 完整性检查返回 `ok`。
- 基线 `1a3f673` 与改动版均复现两处旧脚本超时。`ui_smoke.py` 等待已移除的 `#officeNav`，`verify_bot_ui.py` 尝试点击隐藏的 Agent 导航。两处均发生在习惯入口验证之前。
- `bash scripts/verify.sh --ci` 在只含本次改动的隔离副本中通过，共 79 项 Node 测试、975 项 Python 测试，耗时 3 分 57 秒。调试用的端口偏移和禁用中继开关会影响 7 项默认环境断言，运行 CI 时保留脚本默认测试环境。
