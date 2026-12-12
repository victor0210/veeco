# 2026-12-10 · Bot 习惯顶栏收口、单 Bot 专属作用域与全局规则真实学习数据打通

## 背景与问题

原版「习惯与规则」按钮放在右侧任务面板最底部，视觉上与左侧/中间的 Bot 脱节，且存在三处体验断层：

1. **空间与命名错位**：用户看右栏底部「习惯与规则」完全看不出与当前对话的 Bot 有何关联。
2. **缺少单 Bot 习惯隔离**：`bot_habits` 与 `bot_habit_revisions` 仅有 `line` 字段而无 `bot_id`，所有 Bot 被迫共享同一个习惯池，无法为某个专职子 Bot 单独定制表达习惯；同时 Bot 资料弹窗中的 `P0/P1` 上下文术语偏底层黑话。
3. **全局流程规则概念抽象且未打通真实学习数据**：用户日常手动切换任务所属项目沉淀的路由纠偏（`line_routing:corrections`）与验收返工提炼的检查项（`tips`）一直在后台生效，却未在规则页可视化。

## 关键改动

1. **入口统一移至当前 Bot 顶栏，移除右栏底部按钮**：
   - 在当前 Bot 桌面与窄屏顶栏右侧提供统一的 **「✦ Bot 习惯」** 入口（`static/bot.js` `_renderBotTopbarHabitsBtnHtml`），并在 Bot 资料弹窗增加「管理 `<Bot名>` 习惯」快捷跳转，彻底移除右栏任务列表底部的 `.bot-v4-rail-foot` 习惯入口。
2. **聚焦「`<当前Bot>` 习惯」+ 弱化对话记忆 + 具象化「全局规则」双页签**：
   - **`<当前Bot名> 习惯` 页签（默认）**：聚焦当前 Bot 的表达风格与汇报偏好，支持通过 `richPicker` 选择 `仅 <Bot> 专属` 或 `全部 Bot 通用` 跨 Bot 继承；近期自动提炼的对话上下文弱化为底部默认折叠的「附：近期对话上下文（自动维护）」，同时将 Bot 资料弹窗文案去黑话化。
   - **`全局规则` 页签**：直白拆解跨所有 Bot 统一生效的三项工作台规则——① **任务交付与自动归档**（风险分级验收与默许归档时间窗）、② **项目自动归属（派发路由）**（接入 `line_routing.list_routing_corrections` 展示手动切项目学到的特征词路由并支持单条移除回滚）、③ **信息箱降噪与自动外发审批**，并在页底折叠展示 `tips` 表中的 **项目返工避坑检查项**（支持一键停用）。
3. **SQLite 向后兼容增量迁移（`VEECO-COLLAB-003`）**：
   - `workbench/secretary_store.py` 新增 `ensure_schema_columns(db)`，为存量库无损补充 `bot_habits.bot_id` 与 `bot_habit_revisions.bot_id`（默认 `''` 保持旧数据全组通用兼容），`get_active_tone_instructions` 与 `get_active_lesson_instructions` 按「当前 Bot 专属优先 → 全组通用次之」注入提示词。

## 验证证据

- 新增单测 `tests/test_bot_habits_scoping_and_global_rules.py` 覆盖存量库增量迁移、单 Bot 习惯隔离与通用继承、对话自然语言习惯绑定当前 Bot、项目路由纠偏列表与权重回滚删除、任务返工检查项停用接口。
- 隔离环境 Playwright E2E 与真图视觉自检（亮色 / 暗色 / Codex / `390×844` 窄屏）确认顶栏「Bot 习惯」入口、双页签切换、`richPicker` 零裸 `<select>`、内容区与底部输入框左右对齐 `<= 1.5px`、零 CSP 报错。
