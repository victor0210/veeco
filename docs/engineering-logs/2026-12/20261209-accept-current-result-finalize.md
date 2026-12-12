# 验收停靠选择「保留当前结果，暂不继续修改」误重跑验收根因与修复

- **日期**：2026-12-09
- **分支**：`dev/pc`
- **关联模块**：`workbench/task_queue.py`、`workbench/store.py`、`workbench/turn_distill.py`、`workbench/agents.py`、`static/slash_plan.js`、`static/app.js`、`tests/test_turn_distill_and_preflight.py`

## 根因定位

核查实际任务事件流（`d6eafeba10938902f86cb58f` 在 `02:52:32`–`02:57:01`）：

1. **答复提问卡无条件重入队列（核心根因）**：旧版 `workbench/task_queue.py:answer_pending_question()` 对除 `guard_block` 拒绝之外的所有答复，一律写入 `material` 并执行 `UPDATE tasks SET status='queued'`，随后 `server.py` 唤醒 worker。即便用户明确选择了「保留当前结果，暂不继续修改」，调度器仍把任务重新派回当前阶段（`测试与验收`）完整重跑。
2. **系统格式错误被误提炼为业务验收提问卡**：当 `测试与验收` 阶段触发 `验收结果格式错误，保留上一阶段产物` 时，`get_effective_pending_question()` 仅凭 `reason` 含「验收」命中 `_REVIEW_REASON_HINT_RE`，且 `turn_distill._REVIEW_SYSTEM_ERR_RE` 未排除 `验收结果格式错误` / `缺少验收结论`，从而伪造出带「保留当前结果，暂不继续修改」选项的 `review_block` 提问卡。
3. **JSON 解析过严放大格式错误**：`workbench/agents.py:_finalize_stage_result()` 原先使用默认 `strict=True` 的 `json.loads()` / `JSONDecoder()`，验收 JSON 字符串字段中若含未转义控制字符/换行即直接报「验收结果格式错误」。
4. **手动补充「不用继续修改了」缺少直接收口通道**：用户在 `blocked`/`paused`/`waiting` 或验收阶段运行中于输入框发送「不用继续修改了，保留当前结果」时，旧逻辑按普通 `material` 重跑或触发打断清空 `steps`，而非采纳已有草稿直接结单。

## 改动摘要

1. **识别「保留当前结果 / 暂不继续修改」直接收口交付**：
   - `workbench/task_queue.py` 新增 `_is_accept_current_result_answer()`（支持否定返工句式，同时排斥「保留当前结果，但请继续修复」等真实返工意图）；在 `answer_pending_question()` 中当所有答复项均确认保留当前结果且已有草稿阶段时，直接调用 `store.finalize_preserved_draft()` 结单，不再写 `material` 或 `status='queued'`。
   - `workbench/store.py` 新增 `finalize_preserved_draft()`，直接采纳上一有效草稿阶段产物完成归档交付（`done`，有外部发布目标则入 `publishing`）、清理 `task_question`/`takeover` 并同步进度与工作轨；同步在 `task_action(..., action='material')` 中支持 `blocked`/`paused`/`waiting` 及验收阶段 `running`/`remote` 状态下直接叫停并收口交付（返回 `finalized: true` 与 `cancel_ids`）。
2. **排除系统格式错误误提炼 + 放宽验收 JSON 解析**：
   - `workbench/turn_distill.py` 将 `验收结果格式错误`、`缺少验收结论` 加入 `_REVIEW_SYSTEM_ERR_RE`，不再对系统格式错误合成伪业务问答卡。
   - `workbench/agents.py` 将 `_finalize_stage_result()` 改为 `json.loads(..., strict=False)` / `JSONDecoder(strict=False)`，降低合法验收 JSON 误判概率。
3. **前端状态提示对齐**：
   - `static/slash_plan.js`、`static/app.js` 消费 `status === 'done'/'publishing'` 与 `actRes.finalized`，分别提示「已保留当前结果并完成交付」或「已保留当前结果，等待授权目标交付」，并在直接收口时跳过冗余 `resume`。

## 验证结论

- Python 语法与 JS 语法检查通过：`workbench/task_queue.py`、`workbench/store.py`、`workbench/turn_distill.py`、`workbench/agents.py`、`static/slash_plan.js`、`static/app.js`。
- 单元测试全部通过：`tests/test_turn_distill_and_preflight.py`（19 项，含单题/多题保留收口、格式错误不伪造提问卡、否定返工短语与 `material` 叫停收口）、`tests/test_wave1_usage_queue_handoff.py`（8 项）、`tests/test_browser_pool.py`（26 项）。
- 本机后端服务（`127.0.0.1:8765`，PID 64735，启动于 `2026-12-09 03:09:30`，晚于 `03:07:12` 代码落盘）`/health` 全子系统 `ok`，SQLite `PRAGMA integrity_check` 为 `ok`。
