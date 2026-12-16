# 2026-12-16 · 专项主流程环节详情迁至右侧面板

## 取舍

规划态对话中的「主流程」卡片原先将选中环节的 6 项说明字段与全部任务平铺在聊天气泡内，信息密度过高且主次不清，同时右侧面板处于空白。现将聊天卡片收敛为流程条加精简任务行（仅保留序号、单行截断标题与执行方标签），把环节完整方案迁至 `#botTaskPanel`（`GoalChat.phasePanel`）。

右侧任务卡按阅读优先级重构层级：标题行（序号 + 标题 + 执行方徽标，本人事项使用 `--warn-soft`/`--warn-ink` 提示待办，其余用中性 `--bg-inset` + 右侧「详情」）；主高亮块放置「交付」（`--accent-soft` / `--accent-soft-ink`）；「做法」以常规段落紧随其后；「所需 / 等待 / 核验」收敛为低权重次级网格；「暂停条件」单独成行并以 `--warn-ink` 标出，复用原有字段去重与多前置「全部完成 · 」规则，全程沿用工作台既有颜色 Token 与无内联样式 CSP 约束。

## 独立评审与修正

- 独立产品设计评审指出：从右侧面板点击「详情」切入 `section = 'detail'` 时，原先未收起面板或重置 `rpTab`，导致窄屏抽屉遮挡正文、桌面端 `!chat` 视图残留 `rpTab = 'phase'`。在 `GoalJourney.command` 的 `inspect` 分支补充 `botGoalsState.rpTab = 'guide'; GoalChat.panel(false)`。
- 评审指出通过右侧 `×` 关闭面板后 `s.phase` 未清空，再次点击同一环节会误触发反选关闭。将 `phaseInfo` 激活判断绑定 `_isBotRightPanelOpen() && botGoalsState.rpTab === 'phase'`，关闭后重点同环节可正确重开。
- 窄屏端（`390×844`）在抽屉内点击「引用到对话」时补齐 `_botIsNarrow()` 下自动收起抽屉，避免遮挡底部输入框；并修正选中任务卡 `.gchat-pp-task.picked` 与相邻分割线的圆角重叠细节。

## 复验

- 在隔离临时库与 Playwright 浏览器中运行 `tests/verify_goal_chat_ui.py`，覆盖桌面深色、桌面浅色与 `390×844` 窄屏抽屉开关、任务高亮、关闭重开及引用回填，全部断言通过且无控制台报错。
- 运行 `bash scripts/verify.sh --ci` 通过（含全量 Python/JS 语法、CSP 与裸 `<select>` 巡检、Node 测试及 Python `unittest` 1871 项通过、10 项按环境跳过）。
