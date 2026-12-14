# 2026-12-13 · 秘书会话卡片实时状态感知、跨会话语义判重与调度算法双阶段 Subagent 审查门禁（`VEECO-ENG-010`）

## 背景与真实复现（08:44 重单案例）

用户在未锁线主秘书（`Vixi`，`line=""`）中于 07:20 已启动并交付 `veeco` 手势任务 `30de8e76`（「为 Veeco 手机端实现手势交互：1）任务卡片支持左滑呼出删除、完成等快捷操作；2）Bot 页支持右滑切换到任务页」，`status='done'`，处于右栏「近期完成」且对话流中可见 `✓ 已交付` 卡片）；08:43 寒暄 `"hello"` 后，08:44 用户再次发送同需求原话 `"卡片可以左滑出现删除或者完成之类的操作吗，就不用长按，然后bot也是，右滑到任务页"`，Vixi 却盲目新建并自动启动了第二个重复任务 `17508e0d`。

排查 `.runtime/workbench.sqlite3` 与代码确认**属于架构设计盲区而非单点漏覆盖**：
1. **同会话卡片盲区**：`secretary_pulse.py` 仅截取最近 4 条消息且丢弃 `agent_messages.cards`，导致模型在 `step == 0` 只看到 `"已在「veeco」直接启动任务…"` 模板句，看不到卡片标题、当前 `已交付` 状态与交付摘要；且未锁线时 `harness.py` 因组织线隔离不预加载全局 `related`，`followup` 也无法回挂本会话卡片。
2. **跨会话未归档任务盲区**：当同项任务来自移动端/工作台或更早会话（位于右栏「近期完成 / 执行中 / 待拍板」）时，`harness.py` 在确定目标项目后缺少针对同项目未归档任务的语义判重；实测字符 bigram 在「Bot 页右滑切任务页」与「Bot 页左滑打开设置页」间重叠高达 `0.61`，证明硬逻辑/词频阈值无法替代大模型语义判断。

## 双阶段独立 Subagent 对抗审查记录（`VEECO-ENG-010`）

### 阶段一：编码前方案对抗预审（Verdict: `MODIFY` -> 9 项全数采纳）
- 拦截了 `TurnScope.filter_history` 在遇到独立 `assistant` 通知消息时 `idx -= 2` 奇偶错位清空全部历史上下文的隐患（改为非配对行 `idx -= 1`）。
- 拦截了未锁线 `followup` 未回写 `audit["line"]` 与未标记 `hydrated_unshared` 导致的跨线历史留存与 `bot_shared_memories` 泄露风险。
- 明确被动引用卡片统一使用 `kind="task"`（加 `passive=True`），避免误触发 `secretary_pulse._owned_workspace` 子 Bot 所有权转移且不阻断未消费截图跨轮继承。
- 补齐 `secretary_turns.binding` 目录重绑指纹核验、非主未锁线子 Bot `owned_filter` 隔离、`draft_project -> select` 二轮选项目钩子，以及 `test_bot_hub` / `deepseek_probe` 的 `"重单复核"` 阶段契约。

### 阶段二：编码后 `git diff` 与验证结果复审（首轮 `FAIL` 抓出 3 项边界 -> 修复复验 `PASS`）
- **S2-1**：修复已忽略/取消草案（`candidates.status='ignored'`）误水合为 `"处理中"` 的边界，严格限定仅水合已有 `tasks` 记录或 `cand_status == 'pending'` 的未归档项。
- **S2-2**：修正 `shown_step0_ids` 仅排除实际进入 `step == 0` `thread_card_list`（前 6 张）与 `related` 的 ID，消除第 7~12 张历史卡片的判重盲区。
- **S2-3**：为历史 `rline == ""` 旧回执补充 `line_gen == 0` 目录重绑失效保护，并在 `tests/test_pragmatic_dispatch_and_goals.py` 补齐 `ignored` 草案不水合与非主未锁线子 Bot 零跨 Bot 召回两条反向隔离断言。

## 验证证据

- **离线回归**：`bash scripts/verify.sh --quick`、`tests/test_pragmatic_dispatch_and_goals.py`、`tests/test_routing_replay.py`（460/460）及全部 `test_secretary_*` / `test_bot_hub` / `test_collab_governance` 套件全部通过。
- **真模型实测（`VEECO_LIVE_EVAL=1`）**：实调本机 `codex`（`gpt-6.3-astra`）验证 08:44 同需求重单精准拦截不建新单，而同界面异构需求 `"veeco 的 bot 页可以支持左滑打开设置弹窗吗"` 正常放行建单。
- **常驻服务重启核验（`VEECO-OPS-004`）**：自动重启 `local.apliot.server`，`127.0.0.1:8765/health` 返回 `{"ok":true,"version":"0.4.0"}`，`.runtime/workbench.sqlite3` `PRAGMA integrity_check = ok`。
