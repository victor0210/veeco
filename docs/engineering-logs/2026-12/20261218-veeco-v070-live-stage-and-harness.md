# Veeco v0.7.0 · 提速并发、智能抗腐烂、全屏 Live Stage 与 Cloud Relay v2

- 日期：2026-12-18
- 分支：`feat/veeco-v0.7.0`（基于 `feat/0.6.0-harness-v3`）
- 性质：离线单测 / 回放 / 模拟器构建 / 独立审计 + 隔离实例验证（未触碰线上 `:8765` 与 `feat-0.6.0-harness-v3`）

## 1. 核心交付

1. **阶段一（提速、并发与任务管理）**
   - `workbench/intent_memory.py` + `workbench/harness.py`：反馈反思异步化（不可变快照 + 后台复核）。
   - `workbench/providers.py`：幂等 `apply_anthropic_cache_control()`（最多 4 断点，剥离旧消息断点防止长循环 400）。
   - `workbench/native_agent.py`：Head(35%)/Tail(65%) 截断、就地旧工具结果折叠、耗时步数节奏提示、只读本地工具并发执行。
   - `workbench/goal_worktrees.py` + `workbench/goals_plans.py` + `workbench/agents.py`：专项里程碑隔离工作树（`git rev-parse --git-common-dir` `flock` 锁），合入完成后再触发 `on_goal_task_finished()` 与 `wake_workers()`。
   - `workbench/agent_quota.py` + `workbench/smart_routing.py` + `workbench/store.py`：零 I/O 引擎冷却惩罚与运行时 failover（`MAX_STAGE_FAILOVERS=2`，保持独立复核、用户显式固定引擎瞬时 429 退避与 `computer_use` 护栏）。
   - `workbench/relay_push.py`（6s 通知合并）、`workbench/schedules.py`（逾期跳过 + 连续失败 3 次自动暂停）。

2. **阶段二（智能度、抗上下文腐烂与实证验收）**
   - `workbench/semantic_compaction.py` + `workbench/task_sessions.py` + `workbench/task_plans.py` + `workbench/agent_core.py`：五段式语义压缩、70% 预生成与 85% 消费；聊天压缩水位存 `meta: thread_compact:<tid>`（不破坏 `agent_messages` 邻接），并在 `scope.filter_history()` 之后注入摘要。
   - `workbench/agent_tools.py` + `workbench/native_agent.py` + `workbench/mcp_server.py` + `workbench/skills.py`：共享 `veeco_crop_zoom`、`veeco_consult_advisor`（`ContextVar` 线程安全防递归，限 3 次/阶段）、`veeco_read_skill` 与渐进式技能目录。
   - `workbench/goal_evaluator.py`：落实 `stop_on_proxy_violation`、分级超时、严格 `repro_test` 测试路径校验、真实 diff hunks、`409` 重试完整保留人工裁决（`passed` / `failed`）。
   - `workbench/learning.py` + `workbench/bot_group.py`：缓存式 `:memory:` SQLite FTS5 + 中文双字混合召回与共享记忆配额限制。

3. **阶段三（全屏 Live Stage + Pilot 安全护栏 + Cloud Relay v2）**
   - `workbench/macos_screen_helper.swift`：原生 `ScreenCaptureKit` 抓屏 + `CGEvent`/`AXUIElement` 输入，全部通过 `--stdin` JSON 传参避免 `secret_type` 密码进入 `argv`/`ps`。
   - `workbench/remote_screen.py` + `workbench/server.py`：默认全屏 `desktop` / `window` / `browser` 三模式、`caffeinate -di` 生命周期、锁外资源清理、`MAX_ACTIVE_SESSIONS=4`、HID 空闲 `<1200ms` 与安全输入避让、高危指令二次确认、鉴权 `/api/live-stage/*` 接口。
   - `relay/server.mjs` + `workbench/relay_client.py` + `workbench/gateway_proxy.py` + `relay/veeco-relay.service` + `relay/README.md`：兼容 `RELAY_*` 与 `VEECO_RELAY_*`，`/health` `version: 2`，仅放行鉴权 `/api/live-stage/*`，整帧自包含 `0x03` 可丢弃背压（`>512KB`），`maxLiveStreamsPerNode=2`；遗留 `/api/remote-screen/*` 与内部/桌面接口继续硬拦截。
   - `ios/VeecoMobile/Sources/LiveStageSheet.swift`（等比缩放 + 逆变换点击坐标、关闭/下拉销毁清理会话）、`static/mobile_codex.js`（CSP 净化 `<canvas>` + `createImageBitmap`）、`static/app.js`（「外出就绪自检」）。

## 2. 独立 `alibaba/open-code-review` 审计与修复

- 工具：`@alibaba-group/open-code-review`（`ocr delegate preview` / `rule`）+ 独立 Subagent #2 全量覆盖审计。
- 首轮结论：`NEEDS_FIXES`（6 P0 / 10 P1 / 12 P2 / 7 P3）。
- 全部 P0 与 P1 已修复并补充回归单测：
  - P0：`meta_prefix_rows` dict 解包、`secret_type` stdin 传参、`claim()` 返回 `prev_runner`/`indep_guard`、工作树提交失败禁止强删、`on_goal_task_finished()` 延后至合入完成、`0x03` 整帧封装防丢包错位。
  - P1：锁外清理 + `proc.wait()` + 会话上限、`Store.open_existing()` 免 DDL、`ContextVar` 防递归、Bot 线程压缩摘要注入顺序、Web 点击 `y` 参数名、iOS 点击坐标与下拉泄漏、linked worktree `git-common-dir` 锁、`veeco_crop_zoom` 只读临时目录、`mcp_server` 空 `work_dir` 拒绝、`409` 重试保留人工 `failed` 裁决。

## 3. 性能基线对比（隔离临时库，15 条任务）

| 指标 | 优化前（`feat/0.6.0-harness-v3`） | 优化后（`feat/veeco-v0.7.0`） | 变化 |
| --- | --- | --- | --- |
| `snapshot_full`（中位） | `11.43 ms` | `8.63 ms` | **-24%** |
| `snapshot_lite`（中位） | `8.12 ms` | `8.11 ms` | 持平 |
| `mobile_snapshot`（中位） | `5.41 ms` | `2.37 ms` | **-56%** |
| `list_providers` / 5× lite | `5` | `5` | 1/快照 |
| `resolve_route`（中位） | `0.04 ms` | `0.03 ms` | **-25%** |

## 4. 云中继 v2 服务端升级清单

适用节点：CN `https://veeco-test.oneday.xin`、US `https://m.veeco.dev`。
1. 部署新版 `relay/server.mjs` 与 `relay/veeco-relay.service`（`MemoryMax=512M`、`CPUQuota=80%`、`RELAY_ALLOW_LIVE_STAGE=1`）。
2. 重启服务后验证 `curl -s https://<host>/health` 返回 `"version": 2` 与 `"capabilities": {"live_stage": true, "binary_live_frame": true}`。
3. Nginx 反代需对 `/t/` 关闭缓冲（`proxy_buffering off; proxy_request_buffering off; proxy_read_timeout 3600s;`）；Caddy 保持 `flush_interval -1` 与 `read_timeout 0`。
4. 如需临时关闭某节点 Live Stage，设置 `RELAY_ALLOW_LIVE_STAGE=0` 并重启即可。

## 5. 验证证据区分

- **离线/合成回归**：Phase 1/2/3 与 review 回归单测全部通过；`node --test relay/relay.test.mjs` 4/4 通过；离线调度回放 460/460 通过；`swiftc -typecheck workbench/macos_screen_helper.swift` 通过；`Veeco.app` iOS Simulator `BUILD SUCCEEDED`。
- **真机/线上未变更**：本机常驻 `:8765`（`feat-0.6.0-harness-v3`）全程未修改、保持 `ok: true`；公网云中继 v2 待用户手动部署上线。
