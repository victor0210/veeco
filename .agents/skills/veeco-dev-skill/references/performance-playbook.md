# Veeco 全栈性能 Review 与优化手册（Performance Playbook）

本手册沉淀 Veeco 在本机模型推理、Python 服务端、SQLite、隔离 Chrome 池与 Electron / Web 前端 5 个层面的性能审查方法、典型反模式与防回归基线。

> 排查原则：**先测量、后定责**。先用只读诊断命令区分「本机模型推理负载（如 oMLX/Ollama/MLX）」与「Veeco 自身框架开销」，禁止凭体感猜测瓶颈。

---

## 1. 五层快速诊断命令（只读、零副作用）

### L1 · 本机进程与本地模型水位

```bash
# 按 CPU / 内存排序查看 Veeco、浏览器池与本机推理服务（oMLX/Ollama/llama）
ps -eo pid,ppid,%cpu,%mem,rss,etime,time,args | egrep -i 'Veeco|apliot|omlx|ollama|org-hub|browser-pool|app\.py serve' | grep -v egrep | sort -k3 -rn
```

- **判读要点**：
  - `omlx-server` / `ollama` 高内存属模型权重驻留，但如果只是轻量对话却打满 CPU/GPU，重点排查是否误开了 `Agent Core` 导致每次请求注入重型系统提示词、工具 Schema、项目文档与知识库造成海量 prefill。
  - 若隔离无头浏览器 `Google Chrome Helper (Aperitif)`（GPU/Renderer）长期高 CPU，检查是否缺少 `--disable-gpu` 或僵尸槽位未被 `idle_reap_loop` 回收。

### L2 · 服务端 `/api/state` 热路径与 `cProfile`

```bash
# 测量 snapshot(full / lite / mobile) 耗时与 JSON 体积（只读事务）
python3 -c "
import time, json
from pathlib import Path
from workbench.store import Store
from workbench import server
s = Store(Path('.runtime'))
for label, kw in [('full', {}), ('lite', {'lite': True}), ('mobile', {'scope': 'mobile'})]:
    t0 = time.perf_counter()
    with s.read() as db:
        st = server.mobile_snapshot(db, s.root) if kw.get('scope') == 'mobile' else server.snapshot(db, s.root, **kw)
    t1 = time.perf_counter()
    raw = json.dumps(st, ensure_ascii=False)
    print(f'{label}: {(t1-t0)*1000:.1f}ms, {len(raw):,} bytes')
"
```

- **深入定位**：用 `cProfile` 连续跑 5 次 `server.snapshot(db, s.root, lite=True)`，重点盯：
  - `providers.list_providers()` 调用次数（单次 `snapshot()` 必须 `== 1`）；
  - `posix.stat` / `shutil.which` / `subprocess.run` 次数（是否重复扫盘或探测外部二进制）；
  - `usage.usage_summary`、`browser_pool.fast_slots_summary`、`agy_core.sdk_version` 是否在单次请求内重复执行。

### L3 · SQLite 索引命中与表体积分布

```bash
# 只读核对热点 SQL 是否命中索引（严禁出现 SCAN meta）
python3 -c "
import sqlite3
from workbench.store import meta_prefix_bounds
c = sqlite3.connect('file:.runtime/workbench.sqlite3?mode=ro', uri=True)
lo, hi = meta_prefix_bounds('task_mode:')
for q, args in [
    ('SELECT key, value FROM meta WHERE key >= ? AND key < ?', (lo, hi)),
    (\"SELECT task, count(*) FROM events WHERE kind='turn_user' GROUP BY task\", ()),
]:
    print(q, '->', c.execute('EXPLAIN QUERY PLAN ' + q, args).fetchall())
"
```

- **核心红线**：SQLite 默认 `LIKE` 大小写不敏感，**禁止**对 `meta.key` 使用 `WHERE key LIKE 'prefix:%'`（必然退化为 `SCAN meta` 全表扫描）。统一使用 `workbench.store.meta_prefix_rows(db, prefix)` / `delete_meta_prefix(db, prefix)`（基于 `key >= ? AND key < ?` 走主键索引）。

### L4 · 隔离浏览器池状态与僵尸进程

```bash
# 查看浏览器池状态文件（无需连网）
ls -lh ~/.apliot/browser-pool/state/*.json 2>/dev/null
```

- 检查是否存在非 `shared` 槽位长期处于 `mode: "headless"` 且无活跃租约（`leases`）或查看者。

### L5 · 前端轮询、DOM 重排与后台动画

- 检查 `static/app.js`：`scheduleNextRefresh()`（后台 `is-win-bg` / 失焦 `is-win-unfocused` / 前景 SSE 在线 / 空闲分级）、`updateLiveClocks()`（修改前比对 `textContent`）、`renderContextSidePanel()`（隐藏时提前返回）。
- 检查 `static/app.css`：`html.is-win-bg *` 暂停全部 CSS 动画，防止隐藏窗口时后台合成线程持续耗电。

---

## 2. 高频性能反模式与已固化基线

| 层面 | 反模式（踩坑） | 固化基线 / 解法 |
| --- | --- | --- |
| 模型调度 | 具体模型（`model:*`，含本地 oMLX/Ollama）默认开启 Agent Core，简单问候也注入系统提示、工具 Schema、Wiki 与 Git diff | `model:*` 默认走纯模型直连 I/O（`agent_core` 默认关闭，按需显式开启）；直连路径跳过 `task_todolist`、知识库/记忆检索、`managed_project_dir`、MCP 工具解析与 Git diff 快照 |
| 后端聚合 | 单次 `snapshot()` 内 `list_providers()` 被重复调 4 次、`list_custom_agents()` 调 6 次、每次轮询重复 `stat` 与解析本地 CLI 配置 | `snapshot()` 向下透传 `prov_state`；`list_providers()` 复用 `c_agents` 与 `display_map`；二进制/配置文件扫描按 `(path, mtime_ns, size)` 或 mock 感知短 TTL 缓存；`agy_core.sdk_version()` `lru_cache`；`usage_summary` 10s 签名缓存 |
| SQLite | `meta WHERE key LIKE 'prefix:%'` 触发全表扫（含 50–100KB `stage_blocks:*`）；默认 `synchronous=FULL` + `cache_size=-2000` | 全仓改用 `meta_prefix_rows()` / `delete_meta_prefix()` 走主键范围索引；增量添加 `idx_events_turn_user_task`（`WHERE kind='turn_user'` 部分覆盖索引，避免干扰 `idx_events_task_kind_id`）；`Store.connect()` 启用 WAL 标配 `synchronous=NORMAL`、`cache_size=-16000`、`temp_store=MEMORY` |
| 状态传输 | `/api/state?lite=1` 仍每 1.5s 全量回传 184KB `notes` 正文与 MCP 审计日志 | `lite=1` 截断 `notes` 摘要（前 200 字、120 条）并省略 `mcp_hub.audit`（前端保留缓存）；仅全量 `/api/state` 返回完整正文 |
| 无头浏览器池 | `--headless=new` 未禁用 GPU 导致 Chrome GPU Helper 长期占 2–4% CPU，且默认 30 分钟才回收 | `headless` 默认附加 `--disable-gpu --mute-audio --force-device-scale-factor=1`（按需环境变量覆写）；`ensure_slot` 写入 `last_used_at`；默认空闲 15 分钟回收且启动 15s 后执行首轮巡检 |
| 客户端/Electron | 窗口隐藏后 CSS 动画仍在跑、1.5s 轮询未按 SSE/失焦降频、`Notch` 关闭时仍每 8s 轮询 | `html.is-win-bg *, *::before, *::after` 全量暂停动画；`scheduleNextRefresh()` 按背景/失焦/SSE/空闲分级（2s–15s）并在切回前台即时回补；`Notch` 关闭时降为 15s |
