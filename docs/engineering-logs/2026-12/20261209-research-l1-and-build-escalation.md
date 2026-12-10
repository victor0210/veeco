# 短 Research 降级 L1、插话/追问动态升档 Build 与「独立独立验收」拼写修复

- **日期**：2026-12-09
- **范围**：`workbench/smart_routing.py`、`workbench/store.py`、`workbench/agent_core.py`、`workbench/task_queue.py`、`workbench/task_todolist.py`、`tests/test_p0_p1_shadow_dispatch.py`

## 1. 背景与根因

围绕任务阶段拆解排查发现 3 处结构性问题：

1. **所有 `flow == "research"` 无条件强绑 L2 双步（`调研 → 独立验收`）**：
   - `smart_routing.classify_dispatch_tier()` 此前在 `has_l2_signal` 中直接包含 `clean_flow == "research"`，导致任何短句机制排查/问答只要命中 `_RESEARCH_FLOW_RE`（如「看看/分析」）就强制进入 `["调研", "独立验收"]`，触发不必要的双阶段开销与同引擎返工。
   - 同时 `store._sync_task_phases_for_confirm()` 对 `research` 缺少 `L0/L1` 单阶段分支，会跌落到默认 3 阶段 `FLOWS["research"]`。
2. **「调研转研发」后流程与阶段冻结，名实不符**：
   - 用户在 `research`/`brief` 任务运行中通过节点插话、队列追加指令、`task_action("material")` 补充、问答卡回复，或任务完成后通过 `continue_task()` 追问提出「设计并且实现」时，原先仅 `quick` 允许重推 `flow`，非 `quick` 任务不会升档为 `build` 或补出「研发与实现」阶段，导致在 `01 调研` 节点里直接改代码。
   - 此外 `agent_core.chat_turn()` 当 Bot 对话配置了直连模型（`provider-direct`/`deepseek-direct`/`codex-deepseek`）时，带 `focus_kind == "node"` 的定向节点插话会绕过 `run_local_deterministic_turn()` 的任务注入与动态升档逻辑。
   - `continue_task()` 在调用 `_sync_task_phases_for_confirm()` 时沿用了第 1 轮含「验收」字样的标题，导致后续小修误判进 L2。
3. **Todolist 阶段标题重复前缀**：
   - `task_todolist._heuristic_items()` 直接拼接 `f"独立{pname}并核对关键依据"`，遇到 `pname == "独立验收"` 时产出「独立独立验收并核对关键依据」。

## 2. 改动要点

1. **`workbench/smart_routing.py` + `workbench/store.py`（短 `research` 默认 L1）**：
   - 新增 `_RESEARCH_L2_VERIFY_RE`、`_RESEARCH_L2_RE` 与 `_effective_dispatch_text()`（剔除 `[节点追问/插话 · ...]` 前缀与重复标题行）；短 `research` 且无外部交付目标、无显式验收/长报告/对比分析信号且同引擎时默认落 `L1` 单步 `["直接回复"]`，仅在显式要求核验/深度报告/异构验收时升 `L2`/`L3`。
   - `store._sync_task_phases_for_confirm()` 补齐 `research` 的 `L0/L1` 与 `L2` 映射，并支持 `dispatch_text` 参数隔离本轮追问文本。
2. **`workbench/store.py` + `workbench/agent_core.py` + `workbench/task_queue.py`（全入口动态升档 `build`）**：
   - 新增 `store.maybe_escalate_task_to_build()`：识别插话/追加指令中的实现意图后，将 `candidates.flow` 升为 `build`（同步更新默认 `criteria`、`task_phases`、`dispatch_tier` 与 `task_todolist`）。若任务正在 `running`，保持当前阶段语义不变并在其后追加 `研发与实现`（按需附 `独立验收`）；若处于非运行态，从当前阶段切入 `build_tail`。
   - 打通全链路入口：`store.continue_task()`（支持 `brief`/`research` → `build` 并以当轮 `prompt` 判档）、`store.finish()`（`queued_followup` 与 `mid_exec` 边界）、`store.task_action(..., "material")`（打断重跑与非打断补充）、`task_queue.answer_pending_question()`（仅基于用户答复正文而非题干触发）、`agent_core.chat_turn()` & `run_local_deterministic_turn()`（Bot 定向节点插话不受直连模型路由旁路，升档后同步刷新 `secretary_graph` 自动投影 DAG 并发布 `node_interject` 事件）。
3. **`workbench/task_todolist.py`（去重「独立」前缀）**：
   - `review_label = pname if pname.startswith("独立") else f"独立{pname}"`，消除「独立独立验收」。

## 3. 验证与生效

- 离线单测：`tests/test_p0_p1_shadow_dispatch.py`、`tests/test_bot_hub.py`、`tests/test_task_todolist.py`、`tests/test_agent_core.py`、`tests/test_secretary_v4.py`、`tests/test_silent_auto_merge.py`（61/61 通过），以及 `bash scripts/verify.sh --ci` 全量门禁。
- 真机生效：因当前运行在 Veeco 托管任务内，按 `VEECO-OPS-004` 通过脱离父进程的延迟后台脚本重载 `local.apliot.server`，并预先核验 `/health` 与 SQLite `PRAGMA integrity_check = ok`。
