# 短 `research` 任务降 L1、插话/追问动态升级为 `build` 与 `独立验收` 重复前缀修复

- **日期**：2026-12-09
- **范围**：`workbench/smart_routing.py`、`workbench/store.py`、`workbench/agent_core.py`、`workbench/task_todolist.py`、`tests/test_p0_p1_shadow_dispatch.py`

## 1. 背景与根因

用户排查任务关系图为何只有 `调研 → 独立验收` 而缺少「研发」节点，实查源码与运行态暴露出 4 处衔接问题：

1. **所有 `research` 任务无条件落入 L2 双步**：`smart_routing.classify_dispatch_tier()` 将未达 L3 的 `research` 一律强绑 `["调研", "独立验收"]`，导致轻量机制问答/排查在同引擎自审下多跑一轮空转。
2. **「调研转研发」阶段冻结**：节点插话（`agent_core.py`）、运行中追加队列（`store.finish()`）及完成后追问（`store.continue_task()`）在原流程为 `research`/`brief` 时，不会识别新增实现意图并动态升档为 `build` 或补齐 `研发与实现` 阶段，导致 Agent 只能在「调研」节点内直接改代码。
3. **`L0` 档位落空回退 L3 缺陷**：当短句（如「一句话分析一下为什么会这样」）命中 `flow=research` 且特征分类判为 `L0` 时，`_sync_task_phases_for_confirm()` 仅拦截 `tier == "L1"` 与 `"L2"`，导致 `L0` 意外穿透到 `FLOWS["research"]` 3 阶段 L3 编排。
4. **Todolist 重复前缀拼写**：`task_todolist.py` 无条件拼接 `f"独立{pname}"`，当阶段名已是 `独立验收` 时生成 `独立独立验收并核对关键依据`。

## 2. 改动方案

1. **`workbench/smart_routing.py`**：
   - 新增 `_RESEARCH_L2_VERIFY_RE`、`_RESEARCH_L2_RE` 与 `_effective_dispatch_text()`（剥离 `[节点追问/插话 · ...]` 前缀与重复首行标题）。
   - `research` 仅在具备外部交付目标、显式验收/复核信号、系统报告/横向对比信号，或长度 `>=120` / `>=4` 行时进入 L2 `["调研", "独立验收"]`；短机制问答默认归入 L1 `["直接回复"]`（保留旁路步骤追踪）。
2. **`workbench/store.py`**：
   - `_sync_task_phases_for_confirm()` 对 `build` / `research` 统一覆盖 `tier in ("L0", "L1")`，杜绝 `L0` 穿透回退至 3/4 阶段 L3；同时 `continue_task()` 传入当前轮 `dispatch_text=prompt`，避免首轮标题词泄漏到后续回合。
   - 新增 `maybe_escalate_task_to_build()`：在运行中节点插话、阻塞解阻插话以及阶段流转消费手动/自动并入队列（含 `mid_exec` / `co_design`）时，识别实现意图后将 `research`/`brief` 动态升档为 `build`，不破坏正在执行的当前阶段语义（运行中在其后插入 `研发与实现 [→ 独立验收]`，非运行中从当前阶段切入），同步更新 `candidates.flow/criteria`、`task_phases`、`task_dispatch` 与 `task_todolist`。
   - `continue_task()` 放宽升档条件，支持 `brief`/`research` 在追问提出实现意图时升档为 `build` 并记录 `config` 事件。
3. **`workbench/agent_core.py`**：
   - 节点插话与已完成节点追问接入 `maybe_escalate_task_to_build` / `continue_task` 升档感知，触发 `secretary_graph.ensure_auto_projected_graphs()` 实时重投 DAG 节点并在回复与图事件中同步最新阶段链。
4. **`workbench/task_todolist.py`**：
   - 生成验收步骤标题前判断 `pname.startswith("独立")`，避免 `独立独立验收` 重复拼接。

## 3. 验证记录

- **离线回归测试**：
  - `tests/test_p0_p1_shadow_dispatch.py` 覆盖短 `research` 降 L1、`L0` 短句不穿透 L3、显式验收/深度竞品 L2/L3、`continue_task` 调研转研发且不泄漏首轮标题、阻塞/运行中节点插话升档、手动队列与 `mid_exec` 自动并入队列升档、`独立验收` 零重复前缀。
  - `bash scripts/verify.sh --ci` 全量门禁校验通过。
- **常驻服务重载**：
  - 按 `VEECO-OPS-004` 通过脱离父进程的后台延迟脚本触发 `launchctl kickstart -k` 重载本机 `local.apliot.server`，复核 `/health` 正常。
