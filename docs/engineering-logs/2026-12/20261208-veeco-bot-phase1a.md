# Veeco Bot（Phase 1A）：统一第一层总代理、4 桶状态台与单入口收口

- **日期**：2026-12-08
- **涉及模块**：`workbench/bot_hub.py`、`workbench/server.py`、`remote_access.py`、`cf_tunnel.py`、`static/bot.js`、`static/app.js`、`static/views.js`、`static/team.js`、`static/mobile_codex.js`、`static/index.html`、`static/app.css`

## 1. 背景与架构演进

针对传统本地 Bot（如 Dots / Grok Bot）全消息流在信息增多后噪音失控的问题，Veeco 将 **Veeco Bot** 确立为所有站内任务、未竟事项、飞书个人代理与 Veeco Team 协同消息的**第一层统一入口**：

1. **左侧栏顶部独立置顶入口**：`#sbBotPin` 展示紧凑头像、运行态微圆点、自治等级（`A0/A1/A2`）、实时置顶摘要与待拍板计数；原「我的待办（`today`）」导航与移动端入口统一收口至 Veeco Bot。
2. **4 桶结构化状态台（反消息流刷屏）**：`action_required`（待我拍板）、`in_progress`（进行中）、`inbox_digest`（按会话自动归并的飞书知会与 Team 答复摘要）、`completed`（近期已完成与未读交付），支持来源过滤、项目筛选、关键词检索与批量已读/清理。
3. **默认 A1 自治边界（`VEECO-PROD-001`）**：自动归并 + 只读预研 + 拟稿；凡涉及新建任务、外发飞书回复、Team 协同回传与高敏操作，一律生成草案由用户 1 键拍板，绝不静默启动重任务或外发消息。
4. **彻底单入口主动路由**：默认开启 `single_entry`，点击侧边栏「新会话」与项目 `+`（`orgnewthread`）均先进入 Veeco Bot 统一输入栏并预填目标项目，由 `/api/bot/dispatch` 自动分流至即时状态简报、A1 任务草案或项目直连会话（支持在输入栏 1 键切回经典会话入口）。
5. **团队页退为配置台**：`static/team.js` 仅保留渠道连接、飞书代理策略、知识库、共享线、成员与职责路由配置，并在侧栏与顶部提供一键跳转至 Veeco Bot 消息台的入口（`.team-bot-handoff-btn`）。

## 2. 关键实现与本次视觉自检修复

- **空值与路由防御**：`workbench/bot_hub.py` 加固 `self_review` / `source_msg_ids` 空值读取，防止脏数据影响 `/api/state` 与 `/api/bot/overview`；`_infer_target_line` 区分「显式/文本命中项目」与「默认兜底」，避免全局简报被误限缩到默认工作线。
- **单入口与会话切换修补**：补齐 `orgnewthread` 单入口路由；修复 `bot.js` 从 Bot 跳转全局会话时 `line` 未清零导致 `sendAgentMessage` 重复建会话的边界缺陷；补齐桌面顶栏 `effectiveLine` 与移动端 `#mobileNav` Bot 页签高亮。
- **视觉自检实测修复**：
  - 将 `bot.js` 简报渲染从不存在的 `md()` 修正为 Veeco 正式 Markdown 渲染器 `markdown()`，消除裸露 `**` 符号。
  - 修复 `_submitBotDispatch` 在 `finally` 才重置 `dispatching` 导致发送按钮滞留 `…` 的状态时序问题。
  - 重构 `static/app.css` 中的 Veeco Bot 全视口弹性布局（`.bot-workspace` 接入 `#root` 弹性容器、`.bot-feed-inner` 与 `.bot-composer-card` 等宽对称 `28px` 边距、`<= 1.5px` 对齐、单行筛选栏、暗色焦点去内框及移动端底部 Tabbar 避让）。

## 3. 验证证据

- **离线单测与 HTTP 契约回归**：`tests/test_bot_hub.py` + `tests/test_feishu_bot_drafts.py` 全部通过（覆盖配置校验、4 桶聚合与同群归并、空值防御、过滤与批量已读、全局/分项目简报与 A1 任务草案路由、`/api/bot/*` 接口及三端 `/bot.js` 静态白名单一致性）。
- **离线 Playwright E2E 与真图视觉复核**：`tests/verify_bot_ui.py` 通过，覆盖桌面浅色、暗色、摘要桶、简报卡片、单入口 `newthread`/`orgnewthread`、团队配置页跳转与 `390×844` 移动端；零裸 `<select>`、零非法内联样式、零水平溢出、内容与输入卡对齐误差 `<= 1.5px`。
- **全仓统一门禁**：`bash scripts/verify.sh --ci` 全部通过。
