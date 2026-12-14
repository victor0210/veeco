# 2026-12-13 · 秘书六层上下文语义与开放域工作记忆架构（`v0.4.0`）及 `veeco-dev-goal-skill` 三角色自迭代规范（`VEECO-ENG-011`）

## 背景与核心痛点

在多轮真实使用中，秘书聊天入口暴露出系统性的上下文与记忆断层（典型如 `09:28 -> 10:18` 讨论 Veeco 顶栏 `Bot 习惯` 入口后间隔 49 分钟发 `"hi"` 再说 `"我感觉这个入口可以去掉"`，模型已在任务摘要写出 `"移除 Veeco 顶栏右上角的「Bot 习惯」…"`，宿主却紧接弹出自相矛盾的 `"这次放到哪个项目？"`）：

1. **模型视野与宿主归属窗口脑裂**：模型看最近 8 对无超时对话，宿主仅看最近 4 条且硬卡 `<= 1800s`，一过 30 分钟或夹一句寒暄即发生脑裂反问。
2. **历史长回复 `[:220]` 砍尾失忆**：`secretary_pulse` 对历史消息硬截前 `220` 字符，恰好砍掉助手分析结尾处的起草提议与编号方案，导致下一轮简短确认失去指代目标。
3. **连续分条输入与打断重发（Burst）静默吞字丢图**：`TurnScope.filter_history` 仅配对完整 `(user, assistant)`，用户连发两条或流式生成中途打断补发时，前序 `u_1` 的报错背景、`draft_only` 要求与已传截图直接蒸发。
4. **扁平槽位与散落长期记忆缺治理**：缺少开放域多话题（`A/B/C` 穿插与暂停恢复）和反事实假设试算（`"如果只做 iOS 呢？"`）隔离，且长期记忆（`bot_habits` / `secretary_adaptations` / `bot_shared_memories`）缺少统一的密钥脱敏、目录重绑代次失效与删除防复活墓碑。

同时，为建立健康可持续的智能调度与秘书 Harness 自迭代飞轮，需制定配套目标驱动规范 **`veeco-dev-goal-skill`（`VEECO-ENG-011`）**，通过物理隔离的 **研发 Agent + 方案 Review Agent + 验收 Agent** 三角色闭环及防过度优化分级过滤（`P0/P1` 自动收敛、`P2/P3` 留档克制不改），彻底杜绝针对单次对话打关键词补丁。

## 外部方案评审取舍与六层统一架构落地

对外部通用草案《Agent 多轮对话的上下文管理与记忆策略》审计后，采纳其分层职责、开放域工作记忆、带证据话题摘要与记忆准入/遗忘理念，同时摒弃会造成每轮 `+3–9s` 串行阻塞的双 LLM 状态抽取器、固定窄 Schema 枚举与绕过 `TurnScope` 的跨线向量检索，落地 Veeco `v0.4.0` 六层架构（详见 `docs/specs/context-and-memory-v0.4.0.md`）：

1. **L0 不可变事件与分段输入信封（`secretary_user_turns` + `coalesce_unanswered_burst`）**：记录每条用户消息的作用域、绑定指纹、是否含引用材料与隐私标记；在同所有者、同锁线绑定、`<= 300s` 窗口内安全合并最多 3 条未答分段输入与多消息附件（`Draft.source_messages` + `uploads.draft_attachment_ids`），并将合并上下文一致贯通至主决策、`DEDUP_REVIEW`（`本轮委托`）、`goal` 立项与 `REVIEW` 重试。
2. **L1 首尾保真近期原文滑窗（`Head(180) + " … " + Tail(180)`，`threshold=360`）**：既保留助手回复开篇结论，又完整保留句末起草提议与多方案列表。
3. **L2 开放域工作记忆账本（`secretary_working_state`）**：单次主调用可选输出轻量 `topic / offer_options / reply_lang`，由宿主 `0ms` 确定性归约器维护多 `TopicFrame`（`active | paused | cancelled` + `committed_spec` + `hypotheses`）、`OpenOffer`（含句号/问号编号选项结构化兜底提取与零关键词代数溯源消歧）与 `ArtifactShelf`（实时对账 L5 `candidates`/`tasks` 状态，支持多话题 `A -> B -> A` 切回与废弃草案重拟找回截图，超时或重拟自动置 `stale_prior=True` 落待确认草案卡防盲跑）。
4. **L3 零调用确定性分话题摘要（`secretary_topic_summaries`）**：话题暂停或提交规格时 `0ms` 同步生成带 `line_binding` 与 `source_state_rev` 的检查点；读取时遵守 `L2.source_rev > L3.source_state_rev` 新版本优先压制。
5. **L4 作用域长期记忆准入、目录重绑隔离与防复活墓碑（`secretary_memory_tombstones` + `bot_shared_memories.line_binding`）**：全写路径接入 `contains_sensitive_secret` 确定性脱敏/拦截、`hydrated_unshared` 与跨项目名耦合结构校验、`secretary_bindings` 目录重绑代次失效，以及基于 `_semantic_units` 原子词元差集的删除墓碑（既拦截删字复述复活，又放行「英文 -> 中文」「用英文 -> 不要用英文」反向新偏好，同时保护 `user_corrected` / `user_explicit` 人工规则不被覆盖）。
6. **L5 工作台实时真源对账**：锁线严格过滤 `line_id == locked` 与目录指纹一致；常规轮保持 **1 次模型调用（`calls = 1`）**。

## `veeco-dev-goal-skill` 三角色独立闭环执行纪要

1. **Step 1–2（`研发 Agent` 设计 + `方案 Review Agent` 独立预审）**：`方案 Review Agent`（独立 Subagent #1）检出 4 项 Critical、5 项 Major、3 项 Minor（二次复核载荷零污染、跨消息附件 `source_messages`、`secretary_user_turns` 作用域信封、扩展键白名单剥离、L3 零模型调用确定性摘要与闭合键表评测器），编码前 100% 合入架构。
2. **Step 3（生产实现 + `543` 条多语种正反基准构建）**：落地 `workbench/context_engine.py` 及 8 个核心模块增量改造，构建 `tests/context_memory_benchmark/veeco_context_memory_540.jsonl`（**543 条独立用例**：`256` 正常 + `287` 异常/对抗，覆盖 `C01–C12` 12 维与中/英/日/韩/德/法/西/阿/俄/印地/泰/Emoji/混语共 13 种表达体系）。
3. **Step 4–5（`验收 Agent` 独立对抗找茬 + 二轮收敛复验）**：全新物理隔离的 `验收 Agent`（独立 Subagent #2）设计执行 11 组离线多轮探针（`D01–D11`）与 3 条跨 `codex`/`claude` 双 CLI 真机多轮旅程（`L1–L3`），首轮检出 **`P0 = 3`（目录重绑共享记忆泄露、废弃草案同话题改口脑裂、分段 `draft_only` 与非破坏性/句号多方案盲猜）** 与 **`P1 = 4`（`ArtifactShelf` 跨话题截图继承、分段输入贯通 `DEDUP_REVIEW`/`goal`、墓碑误杀反向偏好与人工规则保护、评测器实证断言加固）**，同时按防过度优化过滤器将 **`P2 = 3`** 与 **`P3 = 3`** 划为留档不改（详见 `docs/specs/context-and-memory-v0.4.0.md` §7.2）。`研发 Agent` 完成状态机修复并结合 `方案 Review Agent` 二轮增量复审收口 `test_bot_hub` 待确认卡片 `R1` 边界与 `deepseek_probe` 复核契约后，`验收 Agent` 执行二轮复验（`D01–D10` + `R2-01..06` + 真机 `L1_codex` / `L2_codex` / `L3_claude`），裁定 **`CONVERGED (P0=0, P1=0)`**。

## 验证证据

- **543 用例专项评测与 P0/P1 对抗回归**：`PYTHONPATH=.:tests python3 -m unittest tests/test_context_memory_540.py`（543 条闭合键表用例 + `AcceptanceAgentP0P1RegressionTests` 全绿）。
- **跨 CLI 真模型多轮实测（`VEECO_LIVE_EVAL=1`）**：`LiveContextMemoryEvalTests`、`PragmaticDispatchHarnessAndGoalTests` 及 `验收 Agent` 独立双引擎（`codex` + `claude`）多轮旅程全绿，常规轮全部保持 `calls = 1`。
- **全仓门禁与自动重启核验（`VEECO-OPS-004`）**：`bash scripts/verify.sh --ci` 全绿；自动重启 `local.apliot.server` 并核验 `http://127.0.0.1:8765/health`（`version = 0.4.0`）与 `.runtime/workbench.sqlite3` `PRAGMA integrity_check = ok`。
