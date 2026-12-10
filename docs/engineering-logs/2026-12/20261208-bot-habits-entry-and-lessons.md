# 2026-12-08 · Veeco 秘书「习惯与规则」主动录入、修正轨迹与避坑经验沉淀

## 背景与痛点

此前「习惯与规则」页仅能浏览并简单改名/删除 `bot_habits`，存在三处维护短板：
1. 缺乏友好的主动录入方式（底部输入框未与规则解析预览打通，页内也无法结构化新建规则类型、关键词、触发动作与生效工作线）。
2. 修正或撤销秘书自动总结的规则时，无法区分「秘书总结 / 我录入 / 已修正」来源，且缺少原因留痕与修订对比。
3. 修正与撤销结果未沉淀为可管理经验，自动学习仍可能重新学回被用户否定的旧模式，也未在后续对话/拟稿中按需注入反例。

## 关键设计与实现

1. **增量数据模型与防复发引擎（`workbench/secretary_store.py`、`workbench/secretary_autonomy.py`）**
   - 遵循 `VEECO-COLLAB-003` 新增增量表 `bot_habit_revisions`（含 `op`、`source_origin`、`before_json`/`after_json`、`reason`、`lesson_text`、`prevent_pattern`、`lesson_enabled`），零破坏兼容旧库。
   - 修正秘书自动学习规则（`auto_learned` / `rescue_feedback`）时自动将 `origin` 升级为 `user_corrected`，记录 `before → after` 修订轨迹、自动提炼 `lesson_text` 并计算确定性 `prevent_pattern`；撤销规则或拒绝/撤销 L2 提案同样沉淀经验，且支持一键「恢复规则」同步解除防复发屏蔽。
   - `learn_filter_habit` 与 `learn_tone_from_edit` 自动跳过已被用户显式录入/修正的规则及处于生效态的 `prevent_pattern`，彻底防止旧总结死灰复燃。
   - 新增 `parse_natural_habit_input()`：无副作用解析自然语言新建与修正语句（优先识别「别把 X 静默，改成折叠摘要」等修正从句与「对/回 + 对象 + 风格指令」边界），返回预览草案与命中的已有规则。
   - 新增 `get_active_lesson_instructions()` 并接入 `bot_hub.build_bot_prompt_summary()` 与 `agent_core.py`（传入 `focused_context` 与 `user_text`）：通过相关性门控按需召回避坑反例，硬预算封顶 ≤ 5 条、≤ 600 字符。

2. **REST API 完整闭环（`workbench/server.py`、`workbench/secretary_prep.py`）**
   - `POST /api/bot/habits/parse`：自然语言快录/修正解析预览。
   - `GET/POST /api/bot/habits`、`GET /api/bot/habits/<id>/revisions`、`PATCH/DELETE /api/bot/habits/<id>`：支持携带 `reason`、`prevent_recurrence`、`record_lesson` 的完整增删改与单条修订历史查询；过滤规则变更即时重算现有事项。
   - `GET /api/bot/habit-lessons`、`PATCH/DELETE /api/bot/habit-lessons/<id>`、`POST /api/bot/habit-lessons/<id>/restore`：支持避坑经验的启停、编辑、删除与撤销规则一键恢复。
   - `/api/bot/v4/workspace` 增量附带 `habits[].revision_count`、`habits[].revisions`、`habit_lessons` 与 `active_lessons_count`。

3. **双入口轻量交互与折叠经验区（`static/bot.js`、`static/app.js`、`static/app.css`）**
   - **双入口主动录入与修正**：① 底部输入框在「习惯与规则」页直接走 `/api/bot/habits/parse`，输入框上方弹出像素对齐的快录/修正确认条（支持「确认保存/确认修正」「改作新建」「改细节」「取消」）；② 「已学习习惯」区头提供「+ 新建习惯」按钮，每条规则展示来源标签（`秘书总结` / `捞回学习` / `我录入` / `已修正`），秘书学习项动作文案明确为「修正」，行内编辑器支持类型分段切换、工作线 `richPicker`（零裸 `<select>`）、关键词/触发动作、详细指令、修正原因与「沉淀避坑经验并防复发」勾选，并支持 `Enter` 保存 / `Esc` 取消（兼容中文 IME）。
   - **单条修订轨迹 + 页底折叠「修正与经验」区**：有历史变更的规则展示「轨迹 N ▾」按需展开 `before → after` 对比、原因与经验状态；页底新增默认折叠的「修正与经验」区，集中展示生效条数、防复发标识，支持停用/启用、行内编辑、一键恢复规则与删除。

## 踩坑与修复

- **自然语言修正从句误匹配否定前半句**：输入「别把 Staging 静默，改成折叠摘要」时，初始正则因包含可选否定前缀直接命中前半句而误判为 `mute`。拆分为「修正从句优先 → 单独否定去静默 → 正向过滤规则」三段解析，并收紧 `tone` 目标边界，避免单字截断（如「回同事直接给结论」不再截成「对同：事直接给结论」）。
- **按需反例召回噪声过滤**：`get_active_lesson_instructions()` 补充查询词相关性门控，存在具体上下文或 `user_text` 时过滤无关 `filter` 反例，仅保留高相关条目与低优先级通用 `tone` 经验。

- **视觉自检收口（亮/暗/移动端 `390×844`）**：真图走查后修复三处细节——① 规则页底部快录栏隐藏对话态 `本次模型` 芯片；② 单条修订轨迹中「经验生效」标签与长文本改为顶对齐防孤立换行；③ 移动端 `<=768px` 顶栏改为双行折行，确保「习惯与规则」标题完整展示不截断。

## 验证记录

- 单测：`python3 -m unittest tests.test_secretary_v4 -v` 9/9 通过（新增主动录入、修正轨迹、防复发阻断、撤销恢复、自然语言解析、按需反例注入与全部 HTTP 接口覆盖）。
- Playwright E2E 与真图视觉复核：`PYTHONPATH=. python3 tests/verify_bot_ui.py` 全通过，真图核验亮色快录确认条、亮/暗色单条修订轨迹与展开态「修正与经验」区、移动端 `390×844` 零溢出与对齐误差 `<= 1.5px`。
