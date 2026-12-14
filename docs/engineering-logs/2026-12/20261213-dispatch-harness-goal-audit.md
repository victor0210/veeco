# 2026-12-13 · 基础调度、Secretary Harness 与 Goal Engineering 全链路对抗评审修复及架构原则沉淀

## 背景与问题根因

结合真实运行库（`.runtime/workbench.sqlite3`）巡检与独立架构/测试 Agent 双人对抗评审，定位出前期智能调度、Harness 自迭代与 Goal Engineering 落地中的四类系统性缺陷：

1. **基础调度 100% L3 四阶段膨胀与截图引擎劫持**：
   - `workbench/harness.py` 起草任务与 `workbench/goals_plans.py` 派发里程碑时均漏传 `_auto_flow_inferred=True`，叠加 `workbench/store.py` 在异构 Reviewer（如 `codex` 执行 + `antigravity` 验收）时跳过了 `L2` 双步分支，且 `smart_routing._effective_dispatch_text` 未剥离 `[附带上下文]`、重复 `结合上文：` 摘要与专项契约/边界样板，导致常规单点 UI/Bug 修复几乎全部落入 4 阶段串行 `L3`（`调研 -> 设计 -> 研发 -> 测试与验收`），同时 `agents._build_prompt` 仅在 `phase == "研发"` 时注入 `【研发执行】` 实改提示词，`L1`/`L2` 执行阶段缺失该要求。
   - `smart_routing.py` 在 `has_attachments=True` 时无视 `flow == "build"` 一律判为 `vision` 并硬门禁切到 `antigravity`，把原本支持多模态读图的 `codex` 代码任务劫持改派。
2. **Harness 格式重试丢状态与自学习 0 落库**：
   - `harness.py` 在 `format_retry` 进入 `step == 1` 后，原 `step == 0` 门禁将 `vision`、`learning`、`feedback`、`used_lesson`、`select`、`goal` 等首轮字段全部丢弃；且当模型输出「寒暄前缀 + `{"intent":...}`」时，`not raw.lstrip().startswith("{")` 分支直接把裸协议 JSON 回显到用户聊天气泡。
   - 真实桌面端右栏高亮某事项（`focus_kind == "matter"`）时，未锁线主秘书（`line == ""`）因 `model_focus.line != ""` 将整轮标记为 `outcome = "private"`，同时阻断历史保留与自学习落库；开启 `auto_start` 时 `confirm()` 早于 `secretary_turns` 与 `secretary_applications` 写入，导致 `on_candidate_confirmed` 永远无法计入正向采纳；`intent_memory.reflect` 在未锁线跨轮纠偏时因 `"" != "veeco"` 提前中止；`_UNSAFE_LEARNING_RE` 误拦截含「直接启动/自动执行」的合法路由习惯。
   - **对抗评审拦截的越界方案**：原草案拟在未锁线 `line == ""` 时跨线合并读取各项目 `bot_habit_revisions`，评审确认该做法违反 `VEECO-PROD-002`（组织线强隔离），已否决并改为修复上述 4 个真实落库断层。
3. **Goal Engineering 终验竞态与契约不透明**：
   - 已配置结构化实证标准（`command` / `diff` / `artifact`）的目标在里程碑完成后仍自动派生旧式 `goal:<gid>:final_review` 文本任务，与后台 `goal_evaluator` 并发改写 `goal_specs.status`，且任务验收对账可能将必达标准 `failed` 的目标误置为 `done`；同时里程碑 Worker 未获知总目标终态验收契约，人工强制 `complete` 也未同步对齐标准状态。
4. **测试集假绿与同义反复清理**：
   - 修复 `tests/test_goal_engineering.py` 中 `handle_goal_approval` 因传 `decision="approve"` 落入缺省 `action="confirm"` 造成的假绿断言（补齐 `reject` 与 `approve` 双分支对照），移除含非法键的 `parse_decision` 同义反复断言，改为真实 `chat_turn -> Draft.persist -> SQLite` 链路验证，并新增 `tests/test_pragmatic_dispatch_and_goals.py` 覆盖全部真实故障场景及可选 `VEECO_LIVE_EVAL=1` 真模型回归。

## 核心改动与规范沉淀

- **代码修复**：`workbench/{harness,store,smart_routing,agent_core,intent_memory,goals_plans,agents}.py`。
- **测试升级**：修订 `tests/{test_goal_engineering,test_goals_plans,test_task_todolist,test_line_context}.py`，新增 `tests/test_pragmatic_dispatch_and_goals.py`。
- **架构原则入库（`veeco-dev-skill`）**：在 `.agents/skills/veeco-dev-skill/references/project-norms.md`、`SKILL.md`、`AGENTS.md` 与 `CLAUDE.md` 正式登记 `VEECO-ENG-007`（多 CLI/多模型一等对等与传输层协议归一化）、`VEECO-ENG-008`（二阶语义意图、跨轮连续性与适度 `L1–L3` 分级）与 `VEECO-ENG-009`（Harness × Goal Engineering 实证闭环与反假绿务实测试）。

## 验证证据

- **离线回归**：`bash scripts/verify.sh --ci` 全量语法、CSP/白名单/卫生门禁、Node 测试与 Python 单元测试（含 460/460 调度回放矩阵与新增务实场景测试）全部通过。
- **本机常驻服务实测**：按 `VEECO-OPS-004` 自动重启 `local.apliot.server`，核验 `http://127.0.0.1:8765/health` 返回 `{"ok": true, "version": "0.4.0"}` 且 `.runtime/workbench.sqlite3` `PRAGMA integrity_check = ok`。
