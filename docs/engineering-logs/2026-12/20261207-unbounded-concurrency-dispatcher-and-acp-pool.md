# 2026-12-07 · 彻底取消总并发与 ACP 池默认上限，切换为按需动态并发派发

- **适用版本 / 分支**：`v0.1.x` · `dev/pc`
- **涉及模块**：`app.py`、`workbench/agents.py`、`workbench/acp_client.py`、`tests/test_acp_client.py`、`tests/test_speed_and_scheduling.py`

## 背景与关键取舍

| 变更点 | 设计与取舍 |
| --- | --- |
| 取消固定 Worker 线程数上限（原 `APLIOT_WORKERS` 默认 `8`、硬顶 `12`） | `workbench/agents.py` 将 `work_once()` 拆分为 `_claim_next_job()` + `_execute_claimed_job()`（保持 `work_once()` 同步行为 100% 兼容），`loop()` 升级为按需动态派发器：每有可领取的 `queued` 任务立即派生 `veeco-job-<tid>` 后台线程并行执行，彻底消除工具层人为并发天花板与假「排队中」。`app.py` 启动单一 `worker_dispatcher` 守护线程统一调度（`mobile.py` 与 `app.py worker` 同步自动受益）。同时保留可选 `APLIOT_WORKERS` 环境变量：未设置或 `0`/`unlimited` 为不限并发，显式配置正整数时按用户指定上限控流（不再硬截断到 12）。 |
| 取消 Antigravity ACP 常驻进程池默认上限并补充空闲回收 | `workbench/acp_client.py` 将 `_MAX_POOL_WORKERS` 改为 `None`，`_max_pool_workers()` 默认不限制并发（仅在显式配置正整数 `APLIOT_AGY_ACP_MAX_WORKERS` 时启用上限，并保留等锁续租心跳 / 失联 409 退避 / 优先接手先释放空闲进程机制）。为避免突发高并发后大量空闲 `agy acp` 进程常驻占内存，新增 `reap_expired_workers()` 与惰性启动的后台 `veeco-acp-reaper` 守护线程：在 `_POOL_COND` 外安全关闭并清理超 `_idle_ttl_sec()`（默认 15 分钟）或已退出的空闲进程，绝不碰正在执行的进程且不阻塞池锁。 |
| 全仓同源排查其他执行器 | 复核 `codex_client.py`（主通道忙时自动派生 `task-<tid>` 独立进程且自带过期回收）、`claude_client.py`（按任务独立进程）、`antigravity_slot`（默认按 `task-<tid>` 文件锁隔离）、`native_agent.py` 与 `agy_core.py`，均无额外全局并发上限。 |

## 验证证据

- **定向回归**：`python3 -m unittest tests/test_acp_client.py tests/test_speed_and_scheduling.py -v` → **25/25 通过**（覆盖 12 路 ACP 无上限真并行、12 任务动态派发无上限真并行、可选 `APLIOT_WORKERS` / `APLIOT_AGY_ACP_MAX_WORKERS` 控流，以及过期空闲 ACP 进程回收）。
- **全量 CI 门禁**：`bash scripts/verify.sh --ci` → 全绿通过（仓库卫生 / 白名单 / 74 个 Python 语法 / 30 个 JS·MJS 语法 / Node 单测 18/18 / Python 全量单测 **348/348**）。
