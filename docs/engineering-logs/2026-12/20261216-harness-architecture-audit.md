# 2026-12-16 · Harness 架构独立对抗审计与单脑重构问题台账（`feat/0.6.0-harness`）

- **状态**：`ROUTE-B PASS`（路线 B 收敛完成：秘书默认回归老 `_decide`、Goal 扩至 200 节点 + 1-hop 工具规划与单评审合流；Round-2 独立复审 `0 P0 / 0 P1`）
- **关联分支**：`feat/0.6.0-harness`（审计基线 `1de275f`）
- **问题总计**：`8 P0 / 7 P1 / 3 P2 / 3 P3`（共 `21` 项，含独立对抗代码审计发现与本机 CLI 运行态超时复现）

---

## 1. 本机实测翻车链路记录（Goal PM + CLI `json_actions` `91.41s` 超时）

> 证据来源：**本机 CLI 运行态复现**（`APLIOT_HARNESS_CLI=1`，经脱敏仅保留时序与调用阶段）。

新专项首轮普通对话期望直接产出 `discuss` + `decisions` 共创选项，但在真实多 CLI 运行时下总耗时 **`91.41s`**，触发外层 `90s` 死线并返回离线兜底提示：

1. **`CALL[0]`（`7.4s`）**：模型先空跑 `read_goal_context`，但完整上下文已随 `user_payload` 传入。
2. **`CALL[1]`（`40.4s`）**：精简 `GOAL_HARNESS_SYSTEM_PROMPT` 缺失共创 `discuss` / `decisions` 规则，模型直接生成 4 阶段整图并调用 `validate_plan_draft`；同时 `goal_harness._cli_fallback` 忽略 `per_call_timeout=26s`，单次 CLI 拖至 `40.4s`。
3. **`CALL[2]`（`23.84s`）**：模型再次修订草案并调用 `validate_plan_draft`，累计 `71.64s` 超过 `55s` 工具循环预算，尚未调用 `submit_goal_plan` 即超时返回 `None`。
4. **`CALL[3]`（`19.76s`）**：外层 `goals_plans._compute_goal_pm_chat_turn` 静默回退至老 `_goal_model_text`，合计 **`91.41s`** 击穿 `90s` 总截止时间，前端最终只收到离线兜底回复。

---

## 2. 核心根因诊断（外挂双脑割裂）

`feat/0.6.0-harness` 当前并非统一的宿主大脑内核，而是**旁路外挂在 `workbench/harness.py`（4099 行）、`workbench/goals_plans.py`（7482 行）与 `workbench/goal_design_review.py` 之外的第二套平行大脑**：

1. **契约与安全不变量在旁路中被重写且丢失**：`secretary_tools.py` 未复用宿主上下文组装、权限隔离、多模态读取、溯源去重与单写者事务边界；`goal_harness.py` 未对齐 `goals_plans` / `goal_chat` 的完整 Schema 与共创规则。
2. **双评审空转 + 预算分裂**：同一轮 Goal 请求同时串行跑 `goal_harness`、`goal_verifier`（3+1 并行）与老 `goal_design_review`，单轮膨胀至 `7–13` 次调用，且多处硬编码未对齐 `thinkingBudget` 与 CLI 并发锁约束。
3. **静默回退污染状态与耗时翻倍**：新路径失败后无隔离地回退老路径，污染共享 `audit` 字典并叠加第二段完整超时预算。

---

## 3. 全量问题台账（`8 P0 / 7 P1 / 3 P2 / 3 P3`）

> 证据来源：**独立对抗代码审计**。

### P0（阻塞性缺陷 / 安全绕过 / 核心链路损坏）

| 编号 | 模块与位置 | 关键故障场景与根因 | 建议修复方向 |
|---|---|---|---|
| **P0-1** | `workbench/secretary_tools.py:96,622-654,850`<br>`workbench/brain_harness.py:178`<br>`workbench/agent_core.py:1837-1865` | `propose_task_draft` 描述为仅准备待确认卡片，但默认设 `auto_start_eligible=True` 且无 `draft_only`、未保留 `_material` 触发 `audit["reference_only"]=True`、绕过 `_proposal()` 溯源与语义去重，导致低风险确认前指令被直接自动启动。 | 默认 `auto_start_eligible=False`，增加显式 `draft_only`/`auto_start` 与宿主溯源校验；保留 `_material`；同步 Guardian 语义说明并强制去重。 |
| **P0-2** | `workbench/brain_harness.py:192-248,482-586`<br>`workbench/secretary_tools.py:326-335,411,446-513,534,587-603,656-679,730-751,854-856,981-985`<br>`workbench/secretary_pulse.py:1440-1444,1493` | 多处策略与隔离绕过：① Guardian 异常/解析错/剩余 `<=8s` 三重 Fail-Open，且 CLI Guardian 未传 `system` 消息被注入中文闲聊 prompt 破坏 JSON 输出；② `ToolRouter` 仅隐藏 schema，未在执行时强检 `allowed_tools` 与只读锁；③ `editable_drafts`/`refine_pending_draft` 跨线程/跨 Bot 篡改任意候选单；④ `select_pending_choice` 可跳出 `offer["choices"]` 与 `locked_line`；⑤ 未知 `project` 静默落入 `locked_line`；⑥ 忽略 `legacy`/`matter` 与 `allowed_lines`；⑦ 同轮先拟草稿再 `ask_user_clarification` 仍残留 `Draft` 被落库。 | Guardian 严格 Fail-Closed 且补充 JSON `system_prompt`；在 `HostPolicyMiddleware.authorize` 执行期强校可见工具与只读标志；按 `thread+bot+receipt` 收紧草稿权限；校验选项/项目线归属；同轮触发澄清或阻断时清空 `result_obj`。 |
| **P0-3** | `workbench/harness.py:1149-1175`<br>`workbench/secretary_tools.py:861-892,915-953` | 秘书多模态静默失明：仅排除了音视频（`has_non_image_media`），所有图片截图与文本/代码附件进入 `hybrid_v2` 后仅跑粗 OCR，未透传图像像素或读取文本附件/`references` 原文。 | 在工具循环完整透传多模态图片与文本/引用载荷，或在未补齐前将 `has_media` 统一路由至多模态通道。 |
| **P0-4** | `workbench/brain_harness.py:417,441`<br>`workbench/goal_harness.py:306`<br>`workbench/providers.py:4648-4665` | `max_tokens` 硬编码过小（工具 `2048`、Guardian `512`、Verifier `1024`），而 Gemini 2.5 将 `thinkingBudget`（低 `1024` / 中 `4096`）计入 `maxOutputTokens`，导致 12–40 节点计划 JSON 截断、Guardian 饿死空输出后 Fail-Open。 | 按角色参数化 `max_tokens`；在 `_gemini_request_from_openai` 中强制 `maxOutputTokens >= thinkingBudget + desired_output_tokens`；Guardian/Verifier 明确思考预算配额。 |
| **P0-5** | `workbench/goal_harness.py:390-405`<br>`workbench/goals_plans.py:5782-5805,6240-6247`<br>`workbench/goal_design_review.py:346-357,480-482`<br>`workbench/goal_chat.py:256-267`<br>`static/goal_canvas.js` | 双评审流水线空转（单轮 `7–13` 次 LLM 调用）且 `goal_design_review`、`goal_chat._readiness` 与前端完全忽略 `confirmed_count / verifier_findings`，即使对抗验收确认多条高危缺陷仍直接晋升 `simulated`。 | 合并为单一评审管线，取消重复模拟调用；将 `confirmed` 缺陷硬阻断 `simulated` 晋升并在就绪度与画布前端显式展示。 |
| **P0-6** | `workbench/goal_verifier.py:120-145`<br>`workbench/goal_harness.py:296-327`<br>`workbench/goals_plans.py:5798-5803,5833,5859`<br>`workbench/acp_client.py:320-335,1368-1382`<br>`workbench/codex_client.py:565-582,810-819` | `with ThreadPoolExecutor(max_workers=3)` 超时退出时调用 `shutdown(wait=True)` 死等最多 `68s`；多 CLI 下并发冷启动 `agy acp` / 竞态写同一 `codex` `config.toml`，并传入外层 `90s` 死线而非 `22s` 分预算。 | 使用 `shutdown(wait=False, cancel_futures=True)` 并严格收紧子调用截止时间；CLI 传输改串行或单次多视角结构化审校；为 `codex_home` 初始化加锁。 |
| **P0-7** | `workbench/goal_reuse.py:15-40,216-250`<br>`workbench/goal_verifier.py:49-50`<br>`workbench/goals_plans.py:3980,4508-4542,4800-4804,6775-6784`<br>`workbench/goal_runs.py:231-245` | 图算法与状态机缺陷：① `compute_ancestors` 因 `dep not in next_trail` 导致环检测恒为假死代码；② `invalidate_downstream` 把被作废 `once` 任务 ID 存于 `milestones_json.superseded_task_ids`，而 `complete` 仅扫描 `goal_node_runs`，造成重跑后永久 409 无法完结；③ `review_rework` 与 `done` 态 `once` 节点未级联下游失效；④ 普通 `add_batch` 误作废进行中每日 `window` 快照。 | 改为三色 DFS / Kahn 拓扑检环；在 `complete` 合并过滤 `milestones[].superseded_task_ids`；补全 `once` 级联失效；仅在 `redo_run` 时作废非 `#final` 在途日窗。 |
| **P0-8** | `workbench/goal_harness.py:18-149`<br>`workbench/goals_plans.py:5545-5548,6155-6249,6338-6347`<br>`workbench/goal_chat.py:465-508` | `goal_harness` Schema 与 `GOAL_HARNESS_SYSTEM_PROMPT` 缺口：缺少 `criteria.kind="human"`（改含人工验收方案必 409）、`cadence.at`、团队成员分配字段、`task_edits`、`design_review`、`answered_policy`、`repeat_plan`、`surfaces` 及 `decisions` + `CHOICE_RULES`，破坏首轮讨论、`clarify_plan`、`answer_plan` 与周期专项。 | Schema 与提示词与 `goals_plans` / `goal_chat` 契约 1:1 对齐，并按 `action` 下发对应动作约束或直接透传。 |

### P1（架构债务 / 可靠性与体验退化）

| 编号 | 模块与位置 | 关键问题 | 建议修复方向 |
|---|---|---|---|
| **P1-1** | `workbench/brain_harness.py:595-616`<br>`workbench/responses_bridge.py:126-135,201-244`<br>`workbench/goal_reuse.py:49-95` | `CodexAppServerBackend.create_bridge()` 传入不存在参数 `reasoning_effort` 且调用不存在方法 `.start()`，整条桥接未接入生产；`goal_reuse.compute_stage_manifest` 与 `goal_design_review` 指纹各算各的。 | 修复或清理未启用桥接脚手架；统一为单一清单哈希引擎。 |
| **P1-2** | `workbench/secretary_tools.py:246-336,846-953`<br>`workbench/harness.py:1230-1663,1520`<br>`workbench/agent_core.py:2026-2116` | 秘书 `hybrid_v2` 丢弃 `/goal <intent>`、`intent_memory.load`（习惯只写不读）、`working_view`、引用正文、重复单检查及 `private`/`may_sync`/`topic_delta` 审计输出，中断 `bot_group` 同步与记忆归约。 | 抽取共享上下文构建与后置审计投影；在引擎分流前处理 `/goal`；补齐记忆与引用注入。 |
| **P1-3** | `workbench/secretary_tools.py:788-822,979`<br>`workbench/agent_core.py:1773-1797,2060-2077`<br>`workbench/intent_memory.py:25-38,371-410` | `commit_pending_feedback` 在 `agent_core` 主事务外抢先写库，遇 `superseded` 无法回滚，跳过 `lines.learn`/敏感词/墓碑等安全校验，并将 `audit["learning"]` 覆写为 `bool`。 | 仅暂存反馈并交回 `agent_core.py` 单写事务内通过 `intent_memory.record_learning` 原子落库。 |
| **P1-4** | `workbench/goal_harness.py:135,353-378`<br>`workbench/brain_harness.py:337,478-592`<br>`workbench/secretary_tools.py:918-926` | 多 CLI 时延爆炸：忽略 `_timeout_sec`；重复 `read_goal_context` 浪费 1 跳且翻倍上下文；终态工具成功后必多烧 1 轮丢弃型 CLI 调用；缺 `fast_text` 与 `custom_cli` 支持；直出方案 JSON 未包 `tool_calls` 被静默丢弃。 | 增加 `ToolSpec.terminal=True` 命中即停；去掉重复 context 预塞；透传逐跳超时与 `fast_text`；支持 `custom_cli`。 |
| **P1-5** | `workbench/secretary_tools.py:955-977`<br>`workbench/harness.py:1178-1208`<br>`workbench/agent_core.py:1964,2026,2054` | `hybrid_v2` 失败回退老 `_decide` 前已污染 `audit["result"]="error"`，导致成功回退的轮次被吞掉记忆归约与群同步，且重新起算 `55s` 预算。 | 回退前隔离/清理失败审计状态并沿用剩余墙钟预算。 |
| **P1-6** | `workbench/brain_harness.py:370,445-448`<br>`workbench/providers.py:4214-4333,4929-4938` | Anthropic 原生工具循环丢弃 extended thinking `signature` 块并忽略 `tool_choice`，导致第 2 步必 400 重试退化。 | 按 `_gemini_raw_parts` 模式保留 `_anthropic_raw_blocks` 并完整映射 `tool_choice`。 |
| **P1-7** | `workbench/goal_verifier.py:52-55,106-107`<br>`workbench/goal_harness.py:152-176,219,254` | `goal_verifier` 硬编码 `"汇总/去重/summary"` 等关键词拦截根节点（违反 `VEECO-ENG-008`）；`_is_underdecomposed_hybrid_dag` 强制凑节点数；`_check_preserved_external_gates` 漏检删节点与权限降级；`notes` 未传入验收提示词。 | 启发式拆解降级为非阻断提示并尊重 `confirmed_roots`；直接复用 `goals_plans._check_preserved_gates`；补全各维度审查规则与上下文。 |

### P2 / P3（扩展性、工程债务与遥测）

- **P2-1（20–100 节点扩展瓶颈）**：`MAX_TASKS=40` 与缺少 `patch_plan_nodes` 局部编辑工具；`tick_windows`/`create_batch_run` 循环内重复全表扫 `latest_runs`（`O(N*R)`）；`invalidate_downstream` 用 `queue.pop(0)` + 全节点扫描（`O(N^2)`）；CLI `-p` 参数传递大图存在 `ARG_MAX` 风险（`workbench/goal_canvas.py:221,266`、`workbench/goal_runs.py:352-551`、`workbench/goal_reuse.py:191-198`、`workbench/secretary_pulse.py:1642,1760`）。
- **P2-2（Schema 膨胀与轻问答分流不一）**：`GOAL_TOOL_SPECS` 重复序列化完整节点 Schema 两遍；`is_pure_light_qa` 仅对 `executor=="auto"` 生效导致显式模型选择分支不一致；进入 `goal_harness` 仍预拼废弃老 `sys_prompt`（`workbench/goal_harness.py:86-130`、`workbench/harness.py:1157-1174`、`workbench/goals_plans.py:6095-6152`）。
- **P2-3（规则外泄与盲目撤回幻觉）**：实测回测 `T026`/`T050` 仍暴露模型直复述“规则 1/3”及在有排队消息时靠猜 `target_scope` 绕过 Guardian（`workbench/secretary_tools.py:222-243,688-724`）。
- **P3-1 ~ P3-3**：同轮多工具无 ID 碰撞（`brain_harness.py:521,532`）；`goal_pm_chat` 同步写保护（`goals_plans.py:6617-6621`）；Track 2 缺少 `calls`/`tokens` 预算遥测汇总（`run_post_integration.py:49-89`）。

---

## 4. 目标重构方向（待评审拍板）

收敛原则：**保留单一宿主契约、单一上下文构建与单写者事务核，彻底消除“外挂第二套大脑”；仅把原生工具循环、宿主执行门禁与融合版 RevFactory 独立对抗验收无缝嵌入单一主流程**，同时明确将重型 CLI 进程与秒级交互规划解耦，补齐 `20–100` 节点大规模 DAG 局部增量编辑与执行期状态机。

---

## 5. 路线 B 收敛修复与复审验证

- **策略收敛与秘书安全隔离**：默认将生产秘书对话路由收敛回稳定的 `harness._decide`（需显式 `APLIOT_HARNESS_SECRETARY=1` 才启用实验工具闭环），关闭 `P0-1 / P0-2 / P0-3 / P1-2 / P1-3 / P1-5` 暴露面；同时在共享内核补齐 Fail-Closed Guardian（含显式 JSON `system` 提示词）、执行期 `ToolRouter` 白名单与只读锁、Gemini `maxOutputTokens >= thinkingBudget + desired_out`、Anthropic `_anthropic_raw_blocks` + `tool_choice`、`propose_task_draft` 默认关闭静默自启、及 `codex_client` 并发写锁。
- **Goal 扩展至 `200` 节点与图/失效状态机修复**：提升 `MAX_TASKS = 200`、`MAX_PHASES = 30`、`MAX_RUNS_PER_GOAL = 5000` 并缓存 `tick_windows`/`create_batch_run` 查询；修复 `goal_reuse.detect_cycles` 三色 DFS 检环、`complete` 合并过滤 `milestones[].superseded_task_ids`、开启态 `add_batch` 不误停日切 `window`、及 `review_rework` 下游 `once` 级联失效。
- **1-Hop Goal Harness 与单一融合 Verifier**：取消 `read_goal_context` / 独立 `validate_plan_draft` 冗余跳，新增 `terminal=True` 的 `submit_goal_plan` 与大规模局部修改工具 `patch_plan_nodes`；对齐 `criteria.kind="human"`、`cadence.at` 与 `decisions` 结构化规则；移除 `VEECO-ENG-008` 关键词检错；修复非阻塞 `ThreadPoolExecutor(shutdown(wait=False))` 与单并发 CLI 单次多视角审校；将确认缺陷 `confirmed_count > 0` 接入 `goal_design_review` / `goal_chat._readiness` 与 `static/goal_canvas.js`，避免重复模拟与假绿。
- **实测与复审证据（区分离线/合成与实机 CLI）**：
  - **20:15 同款场景只读实测 CLI 冒烟（`APLIOT_HARNESS_CLI=1`，不落库）**：由原先 `91.41s` 超时兜底收敛为 **`19.88s`（`calls=1`，`transport=json_actions`）**，一次性输出 `discuss` 与 3 组结构化 `decisions` 选项。
  - **离线与 UI 全量回归**：`bash scripts/verify.sh --ci` 退出 `0`（Python **`1913` 项** OK、`skipped=10`、JS 语法/单测/Hygiene 全绿）；`verify_goal_runs_ui.py`、`verify_goal_chat_ui.py`、`verify_goal_canvas_ui.py` 全部 `PASS`。
  - **独立 Round-2 对抗复审**：结论 **`PASS`（`0 P0, 0 P1`）**，仅余 4 项非阻塞 P2（`resource` 必填对齐、合成空节点复用守卫、`review_rework` 返回 `cancel_ids`、Anthropic thinking 显式置零）与 2 项 P3 记入后续收敛清单。

