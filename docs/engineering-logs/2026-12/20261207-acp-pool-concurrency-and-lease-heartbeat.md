# 2026-12-07 · 修复 Antigravity ACP 进程池上限失配与等锁不续租导致的 Worker 饥饿

- **适用版本 / 分支**：`v0.1.x` · `dev/pc`
- **涉及模块**：`workbench/acp_client.py`、`workbench/codex_client.py`、`tests/test_acp_client.py`

## 根因与关键取舍

| 问题 / 取舍 | 原因与影响 |
| --- | --- |
| ACP 常驻池硬上限 `_MAX_POOL_WORKERS = 6` 小于默认 Worker 数 `APLIOT_WORKERS = 8` | 同时超过 6 个 `main` 通道 Antigravity 任务时，第 7/8 个 Worker 抢不到空闲 ACP 进程，会被 `_get_worker()` 派发到正在忙碌的 `_AcpWorker` 上。现改为 `_MAX_POOL_WORKERS = 8` 并新增 `_max_pool_workers()`：优先读取 `APLIOT_AGY_ACP_MAX_WORKERS`（1–32），其次对齐 `APLIOT_WORKERS`（1–12，与 `app.py` 一致），默认 8。 |
| 阻塞式 `with self.lock:` 期间不触发 `still_owned()` 心跳，导致 90s 租约过期重领并泄漏 Worker 槽位 | 等锁期间未续租会触发 `claim()` 误判「执行节点失联」把任务重领给另一个 Worker，旧 Worker 仍死卡在 `self.lock` 上，单任务吃掉 2 个 Worker 槽位并把后续任务挤成 `queued`（排队中）。现改用 `_POOL_COND` 条件变量 + 原子非阻塞认领 `_try_claim_worker_locked()` + `_acquire_worker()` 轮询等待（默认 1s）：池满等待期间持续调用 `still_owned()` 续租；一旦任务暂停/取消/失去租约立即抛 `Problem(..., 409)` 释放 Worker；任一空闲进程释放即通过 `notify_all()` 唤醒等待方，消除随机绑定慢进程的队头阻塞与 `_get_worker()` 到 `lock.acquire()` 之间的 TOCTOU 竞态。 |
| 同步加固 `ensure_started()` 取消传播与 `codex_client._checkout_client()` 等锁心跳 | `ensure_started()` 接入 `still_owned` 且透传 `Problem`（避免冷启动期间取消被误包成 `AcpUnavailableError` 回退 CLI）；同源排查 `workbench/codex_client.py` 的 `alt_client._turn_lock.acquire()` 改为带 `timeout=1.0` 与 `still_owned()` 校验的轮询。 |

## 验证证据

- **离线 / 自动化回归**：
  - `python3 -m unittest tests/test_acp_client.py tests/test_speed_and_scheduling.py -v`：21/21 通过（新增池上限对齐、8 并发 `main` 真并行、池满等待续租与失联 409 立即退出、优先接手先释放空闲进程与 Codex 等锁退避 5 项单测）。
  - `bash scripts/verify.sh --ci`：全仓卫生、白名单、语法（74 Python + 30 JS/MJS）、Node 单测（18/18）与 Python 全量单测（344/344）全绿通过。
