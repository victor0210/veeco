# 2026-12-08 · Veeco Bot v2：纯对话主屏 + 可插拔关注策略插槽 + 统一标准输入框与对话内重任务跟进

## 背景与痛点

Phase 1A 落地 4 桶全屏卡片流与独立精简输入框后，真实工作台数据下暴露出两类核心体验问题：
1. **消息噪音与决策过载**：全屏直接铺开 4 桶卡片流，且飞书应用/机器人通知（如 `环境: Production 正式环境`、邮箱助手、PR/CI 提醒）因 `context_note` 命中 `action` 优先级进入「待拍板」，导致主屏被大量非本人实时关注的消息占满、无法快速判断。
2. **输入交互割裂**：独立 `.bot-composer-card` 与标准对话输入框 `#agentForm` 分离，缺失图片/文件粘贴上传、模型与 Agent 级联选择、审批模式、`@` 知识库与 `/` 指令等能力；同时确认重任务后跳转离开 Bot。

## 关键设计与实现

1. **纯对话主屏 + 顶部折叠状态胶囊（`static/bot.js`、`static/agent.js`、`static/app.css`）**
   - `botView()` 直接复用 `agentView({ isBot: true, ... })` 作为统一对话主屏，顶部仅常驻一行折叠态状态胶囊（`待拍板 / 进行中 / 信息摘要 / 已完成` + 当前策略名 + 降噪计数 + `展开/收起`），默认折叠不刷主屏。
   - 点击任意胶囊展开限高可滚动的状态面板（`.bot-status-drawer`），提供「让 Bot 帮我判断」一键把当前待处理上下文引入对话裁决。
2. **可插拔关注策略插槽（`workbench/bot_hub.py`、`workbench/server.py`、`static/bot.js`）**
   - 增量持久化 `policy_slot`（`meta` 键 `veeco_bot:config`，零 Schema 破坏）：内置 4 套角色预设（`balanced` 均衡过滤默认 / `focus_deep` 深度专注 / `ops_oncall` 研发运维值班 / `biz_pm` 产品商务协同）+ `custom` 自定义规则有序槽位（`POST /api/bot/policy/rule`）。
   - 自动识别飞书应用/机器人通知（`is_bot_source` 与应用通知特征），默认按策略归入 `inbox_digest` 或静默（计入 `filtered_by_policy` 并在策略面板可回看升格）；支持在卡片上 1 键写入「此类折叠摘要 / 静默此类 / 以后升格拍板」，也支持在 Bot 对话中用自然语言直接调整（如「以后把 邮箱助手 通知静默」「切换成研发值班策略」）。
3. **Bot 退为架构抽象层：100% 统一标准对话与输入框（`workbench/bot_hub.py`、`workbench/agent_core.py`、`static/app.js`、`static/views.js`）**
   - 为 Veeco Bot 建立持久化专用 `agent_threads`（`GET /api/bot/thread`、`POST /api/bot/thread/new`，通过 `meta` `bot:thread:<id>` 标记并从普通项目侧栏列表隐藏），直接复用 `#agentForm` / `#agentInput` / `#agentImageFile` / `agentplus` / `renderExecCascadePicker` / `@` KB / `/` 指令。
   - `agent_core.chat_turn(..., page_context="bot")` 允许跨项目 `line_override` 与任意项目图片附件解析，自动注入经策略过滤后的全局 Bot 上下文摘要。
4. **重任务留在 Bot 对话内跟进进度与交付（`workbench/bot_hub.py`、`workbench/a2ui.py`、`static/agent.js`）**
   - 新增 `POST /api/bot/thread/record-task` 与 `A2UI_CATALOG` 映射 `"bot_task": "veeco.task_status"`。
   - 在 Bot 中交办或 1 键确认重任务后不再跳转离开 Bot，而是将任务/候选卡直接写入 Bot 对话流；卡片随 `data.tasks` 与懒加载 `/api/task/<id>` 实时展示阶段进度，并在交付完成后直接在 Bot 对话卡片内渲染交付正文与「右栏完整阅读 / 打开完整会话 / 继续追问」。

## 踩坑与修复

- **`A2UI_CATALOG` 过滤自定义卡片类型**：`record_task_in_bot_thread` 初版写入 `kind: "bot_task"`，被 `workbench/a2ui.py` `normalize_cards_to_a2ui()` 跳过。补齐 `"bot_task": "veeco.task_status"` 映射后正常渲染。
- **跨秒时间戳乱序**：`record_task_in_bot_thread` 初版将助手消息 `created` 设为 `stamp + 1`，导致同秒内紧随的用户追问排序错位。改为与 `agent_core.chat_turn` 一致使用 `stamp` 配合 `ORDER BY created ASC, rowid ASC`，彻底消除乱序。

## 验证记录

- 单元测试：`python3 -m unittest tests/test_bot_hub.py tests/test_feishu_bot_drafts.py tests/test_agent_core.py` 20/20 通过；全仓 `bash scripts/verify.sh --ci` 全部通过。
- Playwright E2E 与真图复核：`tests/verify_bot_ui.py` 全通过，已核验亮色默认纯对话 + 折叠胶囊、展开抽屉与策略过滤、策略插槽弹窗、暗色对话 + 内联已交付卡片、移动端 `390×844` 共 5 张真图（零裸 `<select>`、零非法内联样式、零水平溢出、胶囊/消息流/输入框对齐 `<= 1.5px`）。
