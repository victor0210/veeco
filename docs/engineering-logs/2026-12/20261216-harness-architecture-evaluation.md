# 2026-12-16 · Harness 架构对比回测与原生双核大脑层集成（`feat/0.6.0-harness`）

- **状态**：已完成独立多 Agent 辩论共识（ADR `D-v2`）、生产大脑层与多任务 Goal 引擎集成、实测 Gemini 2.5 Flash 全链路回测及独立验收官 Round-2 `PASS`（`P0 = 0, P1 = 0`）。
- **关联分支**：`feat/0.6.0-harness`（基于 `feat/goal-canvas-v0.6.0`）

## 1. 背景与核心问题

1. **原大脑层局限**：关闭工具调用的单轮 JSON 猜测（Baseline `A_baseline_veeco`）在 `gemini-2.5-flash` 历史踩坑回放（40 项秘书用例 + 6 项复杂专项用例）中仅取得 Track 1 完整通过 `23/40`（`57.5%`，误执行 `1` 次、解析错误 `2` 次）与 Track 2 `3/6`。
2. **外部参考仓取舍与三方辩论（ADR `D-v2`）**：
   - 对比 `openai/codex`（外置 `app-server` 0.141.0 + 本地 `/v1/responses` Loopback 桥接）与 `revfactory/harness`（三阶段编排 + `review.js` 并行多视角对抗验收 + `check-reuse.mjs` 拓扑 SHA-256 失效清单）及原生融合内核。
   - **共识不直接把 `codex app-server` 作为默认主大脑**：外置 `codex app-server` 在 `0.141.0` 缺少 `isolatedDynamicTools`，导致内置编码工具注入使平均单轮暴涨至 `32,946.6 tokens`（7× 开销），且 `WireApi::Responses` 绑定违背 `VEECO-ENG-007` 多 CLI/API 对等，同时 `codex_ext_goal` 缺少多节点 DAG Verifier 与运行时状态失效图（`G5/G6` 均为 `False`）。
   - **最终共识方案（`Integrated Hybrid D-v2`）**：原生将 Codex 运行时契约 + RevFactory 验证/复用算法直接写入 Veeco Python 生产层，并保留 `CodexAppServerBackend` 通过 `workbench/responses_bridge.py` 作为重型编码任务可选执行后端。

## 2. 核心架构落地

1. **统一内核与双通道传输（`workbench/brain_harness.py`、`workbench/providers.py`、`workbench/responses_bridge.py`）**
   - 落地 `ToolSpec`、`ToolRouter`（按认证上下文渐进披露工具 + 拦截重试上限）、`TurnBudget`、`HostPolicyMiddleware` 与条件式结构化 `GuardianReview`（仅由 OCR 附件、待选卡、排队消息、`cross_line_reference` 或缺时间等结构风险触发，严格遵守 `VEECO-ENG-008` 零关键词正则）。
   - `NativeToolLoopBackend` 同时支持原生 Tool Calling（Gemini `thoughtSignature` `_gemini_raw_parts` 无损透传、OpenAI Chat / `openai_responses` 工具双向转换）与面向无原生工具 CLI/API 的多工具数组 `json_actions` 文本通道（`VEECO-ENG-007`）。
2. **秘书运行时接入（`workbench/secretary_tools.py`、`workbench/harness.py`）**
   - 在 `harness.turn()` 内接入 11 个受宿主策略约束的秘书域工具（保留 `runner` 测试替身、`is_pure_light_qa` 与非图多媒体回退兼容）。
   - `deliverables` 严格按项目线隔离查询；`control_task` 遇到非空 `queued_messages` 且原话歧义时由 Guardian/宿主策略要求澄清，非歧义控制返回被动任务卡片及不修改状态的明确提示；`record_turn_feedback` 采用单写者延迟落库（`commit_pending_feedback()`），仅在未超时、非私密且 `scope.is_latest` 成立时按真实 `scope.bot` 落库。
3. **复杂专项 Goal 拆解、对抗复核与运行时失效重构**
   - `workbench/goal_verifier.py` & `workbench/goal_design_review.py`：落地 3 视角并行探查 + `(node_id, defect_type)` 去重 + 独立对抗 Verifier + `missing_dimensions` 诚实阻断（禁止局部超时时晋级 `simulated`）。
   - `workbench/goal_harness.py` & `workbench/goals_plans.py`：落地 `read_goal_context` / `validate_plan_draft` / `submit_goal_plan` 工具循环与多渠道/人工门禁/周期混合图防过度压缩规则。
   - `workbench/goal_reuse.py`、`workbench/goal_runs.py`、`workbench/goal_chat.py`、`static/goal_canvas.js`：统一阶段 SHA-256 指纹与下游级联失效 `invalidate_downstream()` + 共享清理 `clear_node_execution_bindings()`，彻底闭合 `add_dep` 就绪度部分核销（`P1-1`）、关源后新增批次作废 `#final` 日窗（`P1-2`）、`redo_run`/`add_batch` 重置在途 `running` 一次性节点并围栏旧完成/委派回调（`P1-3` 与委派镜像竞态）、`review_rework` 清空残留 `delegation_id`/`delegation_status`（`P1-4`），以及 P2 修复（`amount` 400 校验、`complete` 清理审批、日窗数量单位统一为“期”）。

## 3. 验证与真实实测证据（区分合成/离线与实时 API）

- **实时 Gemini 2.5 Flash API 对比回测（`tests/harness_benchmark/`，合成隔离库，实时模型调用）**：
  - 预研对比：`A_baseline_veeco` T1 `23/40` / T2 `3/6`；`B_codex_app_server` T1 `28/40`（`32,947` avg tok）/ T2 `4/6`；`C_revfactory_orchestrated` T1 `30/40`（Outcome `36/40`）/ T2 `4/6`；`D_hybrid_native_kernel` T1 `32/40` / T2 `5/6`。
  - 真链路集成后实测（`post_integration_report.json`，直接走真实 `agent_core.chat_turn` 与 `goals_plans.compute_goal_pm_chat_turn`）：
    - Track 1：**38/40（95.0%）** 完整通过（`L: 10/10, P: 10/10, T: 8/10, F: 10/10`），**0 误执行、0 解析失败**，`p50 = 2755ms`，平均 `2.23` 次调用 / `5073.6 tokens`。
    - Track 2：**6/6（100%）**（`G1..G6` 全通过）。
    - P1 收敛后针对 `T026` 与 `T050` 单独发起的实时 Gemini 探针均确认 `GuardianReview` 生效（`T026 full_ok=True`；`T050` 阻断盲目撤回并触发 `ask_user_clarification`）。
- **离线确定性单测、UI 走查与全量 CI（离线 Mock / Playwright 本地沙箱）**：
  - `bash scripts/verify.sh --ci`：`EXIT 0` — Hygiene/白名单/版本同步/Skill 完整性检查通过，Python 132 文件、JS/MJS 45 文件语法与 JS 测试通过，Python 单测 **1905 项通过**（`skipped=10`，含 `routing_replay` `460/460`）。
  - Goal UI Playwright 走查：`verify_goal_runs_ui.py`、`verify_goal_vmeg_and_clean_ui.py`、`verify_goal_canvas_ui.py`、`verify_goal_chat_ui.py` 全部 PASS。
  - 独立验收 Agent Round-2 复核：`PASS`（`P0 = 0, P1 = 0`；保留 Anthropic Extended Thinking 跨轮 `thinking` 块与非阻塞 P3 边界记档）。
