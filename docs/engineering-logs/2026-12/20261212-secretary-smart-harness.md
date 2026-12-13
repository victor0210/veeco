# 2026-12-12 · 秘书智能调度 Harness 重构与自迭代闭环

## 背景与根因

实盘日志与数据库（`secretary_turns`、`agent_messages`）复盘显示，此前连续加固安全隔离后，秘书入口出现严重「变笨」退化：
1. **盲审一票否决**：带截图的简短委托（如「可以把这个模型去掉吗？」）首判已正确识别 `execute` 与 `veeco`（置信度 0.98），但第二轮 `secretary_review` 剥离了截图、OCR、附件与助手回复，盲审反问「你想去掉的是哪个模型？」并判定 `disagreement` 覆盖首判。
2. **上下文失忆**：`TurnScope.filter_history()` 遇到单轮 `disagreement` 或主 Bot 临时查过项目源码即截断历史，导致承接上轮讨论的指令失忆。
3. **协议过严且延迟翻倍**：1500+ 字法律条文式提示词加 `effort="low"`、精确键集与全文逐字校验导致高频误杀，且单轮 2–4 次模型调用耗时长。
4. **多项目截图归属过死**：Veeco 主界面右侧任务列表含其他项目名时触发 `image_conflict`，要求模型逐字复现 OCR 片段才能通过。
5. **自学习零生效**：原 3 阶段反思门控过严且仅存空泛模板，真实库中 `bot_habits`、`secretary_adaptations` 均为 0 条。

## 核心改动

1. **单次完整上下文决策 + 分级安全门控**（`workbench/harness.py`、`workbench/secretary_schedule.py`）：
   - 精简系统提示词并明确区分探索性提问与具体改动委托；放宽无害字段与尾标点容错，同时保持允许键白名单、重复 JSON 键拦截、围栏示例拦截与不可信 OCR/附件反注入。
   - 待确认提案（`Draft`、`schedule_proposal`）、项目选择与只读查证改为单次完整上下文直出（真正防线是 `pending` 人工点击确认）；仅对无确认按钮的即时状态修改（`node_interject`、`disable_habit`）保留独立复核。
   - 优化 `_draft_image_target()`：区分真实应用多区域界面（`role="subject"` + 高置信 + 丰富 UI 上下文）与 50/50 并排对比；支持承接上轮已核查项目直接起草；单次/整轮超时调优为 28s / 55s，只读续步跳过重复传图。
2. **修复主 Bot 上下文连续性 + 结构化可观测性**（`workbench/secretary_scope.py`）：
   - 未锁定主 Bot 保留连续非私密多轮历史并清理旧轮附带引用，锁定项目 Bot 仍严格按工作线隔离。
   - 新增向后兼容表 `secretary_turn_traces` 与 `diagnose_turns()` 健康诊断接口。
3. **真正可运转的自迭代闭环**（`workbench/intent_memory.py`、`workbench/intent_feedback.py`、`workbench/agent_core.py`、`workbench/store.py`、`workbench/line_routing.py`）：
   - 首判直接提取具体 `learning`（`tone` 入 `bot_habits` 并按二元词组相似度就地去重更新；`intent`/`routing` 入 `bot_habit_revisions` + `secretary_adaptations` 14 天试用，拦截越权/免确认规则）。
   - 接入真实产品动作隐式反馈：`store.confirm()` 自动为命中经验记 `accepted`（2 次认可晋级 `stable`），`line_routing.reassign_task_line()` 自动记 `rejected` 并沉淀具体归属规则。

## 验证（离线回归 + 真实 Codex 模型多轮复核）

- 新增 [test_secretary_smart_harness.py](../../../tests/test_secretary_smart_harness.py)（6 项端到端回归）。
- 460/460 离线调度回放与 347/347 秘书及路由单测全部通过，`scripts/verify.sh --ci` 全绿。
- 真实本机 Codex（`gpt-6.3-astra`）9 场景多轮实测（使用脱敏临时库与原失败截图复测）：两条失败截图均在 ~7s 单次调用内准确归属 `veeco` 并产出 `pending` 草案；拒绝执行与空正文传图均 0 误起草；口吻偏好自动落库去重并在下轮生效；指定项目只读查证直接定位 `workbench/harness.py` 精确行号与数值。
