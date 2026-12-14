# 2026-12-13 · 秘书跨语种语义契约完备性重构与零关键词打补丁原则（`VEECO-ENG-008`）

## 背景与真实复现（09:28 三轮交互崩溃案例）

用户在未锁线主秘书（`Vixi`，`Gemini 4 Neon`）中连续执行三轮对话：
1. 第一轮发送 `"这个入口你觉得有必要吗？"` -> Vixi 返回 `clarify` 询问具体入口。
2. 第二轮单发截图（红箭头指向顶栏 `✦ Bot 习惯`） -> Vixi 分析后在句末抛出了一个把两个互斥动作捆绑在一起的是非问句：`"如果你也觉得多余，需要我直接在 veeco 里起草任务把顶栏这个入口收进设置（或直接去掉）吗？"`。
3. 第三轮用户回复 `"嗯"` -> `step == 0` 识别出 `primary_intent="execute", project_hint="veeco"`，但宿主 `_proposal` 校验失败触发二次 `REVIEW`，耗时 `19.65s`（`calls=2`）后报错 `"这次没有拿到有效的模型回复，未创建任务。请重试。"`。

## 根因剖析（底层语义与状态契约缺口，严禁关键词打补丁）

用户可能来自任意国家、使用任意语言、省略句或肯定符号（如 `嗯` / `Sounds good` / `それでお願い` / `हाँ` / `👍`），靠枚举 `"嗯/好/行/yes"` 正则词表打补丁违背多语种架构完备性。排查确认存在三处底层语义状态契约缺陷：

1. **「本轮言语授权（`request`）」与「跨轮任务语义（`summary`）」职责混同**：宿主 `_proposal` 将 `request` 用作针对当轮输入的逐字溯源锚点（防否定切片、防引用/OCR 注入），但 `PROMPT` 原定义写为 `"request":"本轮核心委托原文"`。当用户用任意语言的简短附和或代词承接上文提议时，任务名词位于历史轮次而非当轮输入，导致模型把上轮任务短语填进 `request` 被 `_grounded` 拒收；同时 `_grounded` 原标点边界与字符判定未覆盖多语种组合音标（`Mn`/`Mc`）与独立肯定符号（`So`）。
2. **`REVIEW` 复核协议 Schema 残缺**：二次 `REVIEW` 未要求禁止 ` ```json ` 代码围栏（`parse_decision` 为防示例误触发对带围栏 `execute` 返回 `{}`，而 `step == 1` 不再走 `format_retry`），且未定义 `clarify` 的 `answer` 字段格式（模型输出 `question`/`message` 时落入无效回复兜底）。
3. **主动提议纪律与产品自知缺失**：`PROMPT` 未禁止将互斥方案（如「收纳迁移」与「直接删除」）捆绑进同一个是非问句，也未明确 `Bot 习惯` 承载自学习纠偏经验管理与升级提案的核心治理职责。

## 架构修复与双阶段独立 Subagent 对抗审查（`VEECO-ENG-010`）

### 核心架构改造
1. **言语授权与任务语义彻底解耦（零关键词词表）**：`PROMPT`、`SELECT_PROMPT` 与 `REVIEW` 统一明确 `request` 必须逐字引用 `当前消息` 中的授权原句（跨轮认可单一提议时直接逐字填 `当前消息` 全文，严禁写入历史或 OCR 词句），`summary` 负责消解跨轮指代与截图语义；`_grounded` 支持全语种文字、组合音标（`_normalize_excerpt` 保留 `Mn`/`Mc`）及整句 `So` 符号（如 `👍`、`✅。`），同时剔除冒号 `:：` 与非 `So` 符号防归因切片与围栏注入。
2. **三态提议确认/消歧与产品自知**：`chat` 主动提议若有明确无损方案只提唯一方案，多互斥取舍须分项询问倾向；跨轮收到笼统肯定时按「唯一提议 -> `execute`」「多互斥方案未指明 -> `clarify` 消歧」「无上文提议孤立附和 -> `chat`/`clarify`」三态处理；补全 `Bot 习惯` 核心治理入口说明。
3. **`REVIEW` / `DEDUP_REVIEW` 协议加固与同义键容错**：`REVIEW` / `READ_EVIDENCE` / `FINAL_ANSWER` / `SHORTEN` / `DEDUP_REVIEW` 统一声明裸 JSON 输出，补齐 `REVIEW` 三类意图完整 Schema 及 `not reviewing` 防盲修自动启动护栏；`DEDUP_REVIEW` 明确以用户原话 `当前消息` 为准（忽略 `拟起草任务` 自动扩写细节或端侧定语差异）；`parse_decision` 对对话类意图（`chat`/`clarify`/`followup`/`control`）兼容 `question`/`message`/`reply`/`text` 同义字段映射为 `answer`；恢复 `lines` 查询字典结构（`id,name`）以兼容历史待选项目卡片相等比较（`P047`–`P062`）。
4. **多轮未消费截图安全继承与跨选项目透传**：将未消费截图回溯扩展至最近 6 条对话并提升出未锁线分支（修复锁线与点名确认不继承上轮截图的死代码），增加 `prev_att_strong`、`prev_att_projects` 与 `intervening_projects` 兼容性校验（严防未锁线 `"personal"` 截图跨项目串线），并在 `draft_project -> select` 跨轮选项目时完整透传 `draft_only` 与未消费截图源。
5. **工程规范沉淀**：将「跨语种语义契约完备性与零关键词打补丁红线」正式写入 `VEECO-ENG-008`（同步 `.agents/skills/veeco-dev-skill/`、`AGENTS.md`、`CLAUDE.md`、`docs/研发规范.md`）。

### 双阶段独立 Subagent 审查结论
- **阶段一（编码前方案对抗预审，Verdict: `MODIFY` -> 全数收敛）**：① 将 `_grounded` 符号类别从 `S*` 收紧为 `== "So"` 并从分句边界移除 `:：`，堵住 `` ``` `` / `>>>` / `$` 及 `"报错提示：删除…"` 冒号切片漏洞；② 抓出未锁线 `"personal"` 截图跨项目串线隐患及锁线分支截图继承死代码，并补齐 `draft_project -> select` 跨轮透传；③ 明确 `draft_only` 仅限用户本人要求，并为 `REVIEW` 补上 `not reviewing` 防盲修直跑护栏。
- **阶段二（编码后 `git diff` 与实测验证结果复审）**：已完成全量离线回归（含 460/460 调度回放）与 `VEECO_LIVE_EVAL=1` 多轮真模型实测，并经独立只读 Subagent 逐行复核代码差异与正反测试证据通过（`PASS`）。

## 验证证据

- **离线回归**：`bash scripts/verify.sh --ci`、`tests/test_routing_replay.py`（460/460）及 `tests/test_pragmatic_dispatch_and_goals.py` 多语种（中/英/日/印地天城文/Emoji）、多方案 4 轮澄清截图继承、英文 `draft_only` 跨轮选项目及冒号切片/跨项目截图防串线负向安全断言全绿。
- **真模型实测（`VEECO_LIVE_EVAL=1`）**：实调本机 CLI 模型验证：① 09:28 捆绑双选项提议下回复 `"嗯"` 不再崩溃也不盲删，正常返回 `clarify` 询问具体方案，第 4 轮回复 `"收进设置面板吧"` 在 `veeco` 成功起草并继承第 2 轮截图；② 单一明确提议下英文回复 `"Sounds good, go ahead"` 单轮成功在 `veeco` 起草并继承截图。
- **常驻服务重启核验（`VEECO-OPS-004`）**：自动重启 `local.apliot.server`，核验 `127.0.0.1:8765/health` 与 `.runtime/workbench.sqlite3` `PRAGMA integrity_check = ok`。
