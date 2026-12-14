# 2026-12-14 · 多模态双意图 28s 超时、ACP 热进程保活与超时文案分级治理

适用分支：`fix/secretary-multimodal-timeout-and-acp-warm`（基于 `feat/veeco-v0.5.0` 隔离开发，审查合入 `0.5.0`）。涉及后端 `workbench/harness.py`、`workbench/acp_client.py`、`workbench/secretary_pulse.py`、`workbench/agent_core.py`，回归检测 `tests/routing_replay/signals.py` 与测试 `tests/test_secretary_turn_budget.py`、`tests/test_acp_client.py`。

## 背景与根因

多张截图和复杂请求可能超过原有单次调用的 28 秒上限。
2. **超时杀热进程导致重发冷启动恶性循环**：
   - `workbench/acp_client.py` `_AcpWorker.run_turn` 在捕获 `TimeoutError` / `504` 时无条件置 `recycle_worker = True` 杀掉热 `agy acp` 进程，致使下一次重试被迫重付 ~`6.0s` 进程初始化与首次 `session/new` 开销，有效推理窗口被压缩到不足 `22s` 从而连续超时。
3. **超时与连不上模型文案混同**：
   - `workbench/agent_core.py` 对 `routed is None` 且非 `local/none/chat` 统一返回「暂时无法连接所选模型，请稍后重试。」；且当底层 `acp_client` 在 `0.25s–0.5s` 安全边界提前抛 `504` 被 `secretary_pulse._light_transport` 吞为 `None` 时，`ModelSession.ask` 因 `end - before < timeout` 漏标 `audit["result"] = "timeout"`。

## 设计与安全边界

- **多模态分层超时预算（`workbench/harness.py`）**：
  - 保留纯文本既有不变量 `TURN_SECONDS = 55`、`CALL_SECONDS = 28` 不变（兼容 `tests/test_secretary_turn_budget.py` 全部断言）。
  - 新增 `MULTIMODAL_TURN_SECONDS = 85`、`MULTIMODAL_CALL_SECONDS = 50`：当请求含附件/图（含未答 `burst` 附件或运行期传入 `images`）时单调锁存 `has_media=True`，对所有 CLI 与直连 API 模型对等开放 `50s` 首轮多模态调用与 `85s` 整轮预算池（`VEECO-ENG-007`）；后续无图二次调用（`inspect`/`review`）仍封顶 `28s`（显式 `cap` 更小时从严取小）。
- **沙盒快车道轻量参数与旧 CLI 自动回退（`workbench/acp_client.py`）**：
  - `_AcpWorker` 仅在沙盒快车道（`not full_local and clean_lane == "quick"`）追加 `--include-default-customizations=false` 剥离冗余全局定制膨胀；后台完整权限快任务（`full_local=True, lane="quick"`）与主车道完整保留 `AGENTS.md`/Skills/MCP 及 `quick <-> main` 0ms 会话续接。
  - 若遇到不支持该参数的旧版 `agy` CLI，`ensure_started` 等待 `stderr` 线程收敛后匹配错误并自动回退为默认模式重试一次。
- **跨会话隔离、排空保活与强杀边界（`workbench/acp_client.py`）**：
  - 将 `_wait_response` 默认参数收紧为 `allow_tools: bool = False`，并在 `session/resume`/`session/new`/`session/set_model`/`session/set_config_option` 调用点显式禁止工具权限及传入 `session_id`；在 `_on_notif` 与 `_wait_response` 对带 `sessionId` 的通知与权限请求严格校验归属当前 `session_id`，杜绝滞后包跨 session 串扰。
  - 在 `self._send(session/prompt)` 前预计算 `wait_cap` 并追踪 `prompt_sent`；针对 `409`（取消/暂停）或尚未触发工具调用（`not saw_tool_call`）的 `504`/`TimeoutError`，先发送 `session/cancel` 并在 `2.0s` 内排空 `rid_p` 响应，随后调用 `close_session_best_effort(..., timeout=1.5)` 关闭该临时 session；仅当排空与关闭均成功时保留热 ACP 进程，任何异常或 `saw_tool_call=True` 超时仍严格 `self.close()`（`os.killpg` 强杀进程组）。
- **超时归因透传与明确提示（`workbench/secretary_pulse.py`、`workbench/harness.py`、`workbench/agent_core.py`、`tests/routing_replay/signals.py`）**：
  - `secretary_pulse` 通过线程局部 `_LAST_CALL_STATUS` 与局部 `transport_state` 捕获 `_wait_for_transport` / 各 CLI 与直连超时异常（保持 `run_cli_light_qa_turn` 函数签名与返回值 `None` 契约完全向后兼容）；`ModelSession.ask` 在 `result is None` 且子传输标定 `timeout` 时准确记录 `audit["result"] = "timeout"`。
  - `agent_core` 对 `intent_trace.get("result") == "timeout"` 明确返回「所选模型响应超时，本次未执行任何改动；请稍后重试。」，并与「暂时无法连接所选模型，请稍后重试。」及「请先选择可用的秘书模型。」清晰区分；`tests/routing_replay/signals.py` 同步纳入回放统计。

## 三角色评审与验收闭环（VEECO-ENG-011）

- **方案 Review Agent**：编码前指出 `sessionId` 过滤、`full_local=True` 快速任务保留完整 customizations、`_stderr_thread.join` 防旧 CLI 报错截断及无图二次调用上限收敛至 `28s` 等关键边界，全部吸收。
- **验收 Agent 两轮独立核验（Round 2 `PASS`：`P0 = 0, P1 = 0`）**：
  - Round 1 捕获 `P1-1`（非 `session/prompt` 阶段 `_wait_response` 默认 `allow_tools=True` 放行滞后 `session_A` 权限请求）与 `P1-2`（`acp_client` 提前 `0.25s–0.5s` 抛 `504` 被 `secretary_pulse` 吞为 `None` 导致超时文案退化）。
  - Round 2 独立探针（`Probe 1c`、`Probe 4c-1/3/4`）实证 `P1-1`（`session/new` 期间滞后权限请求准确返回 `cancelled`）与 `P1-2`（ACP/Codex 提前超时返回超时文案，真实网络 `URLError` 保留连接失败文案）已全部闭环，`P0 = 0, P1 = 0`。
- **留档边界（`P2` 后续演进建议，未在本轮扩圈；`P3` 克制不改）**：
  - `P2`（3 条）：① `ensure_started` 异常先关闭 `proc.stderr` 与 `err_thread.join` 时序微调；② `session/new` 自身挂死抛裸 `TimeoutError` 的 worker 清理；③ `providers.py` 将自定义短超时 `TimeoutError` 包装为 `502` 文案不含 `"超时"` 字样时的细化识别（默认 `120s` 超时已由 `deadline` 准确判别）。
  - `P3`（2 条，`REPORT_ONLY`）：报错位于非末行 Usage 之上的假想兼容 CLI、空 `sessionId` mock `session/update` 兼容。
