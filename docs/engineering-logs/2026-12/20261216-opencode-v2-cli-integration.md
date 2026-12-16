# 2026-12-16 · OpenCode v2 Desktop CLI 自动发现、模型目录均衡与非交互运行适配

- **适用版本 / 分支**：`v0.6.0` · `feat/goal-canvas-v0.6.0`
- **涉及模块**：`workbench/custom_agents.py`、`tests/test_custom_agents_and_models.py`

## 关键取舍

| 取舍 | 原因与影响 |
| --- | --- |
| `_resolve_command_uncached("opencode")` 零子进程扫描 `ai.opencode.desktop/cli/*/opencode-cli`，仅在 `PATH` 命中 `~/.opencode/bin/opencode` 时按 SemVer + 架构匹配升级至 v2+ | 本机同时存在 `~/.opencode/bin/opencode`（v1.1.26 x86_64）与 OpenCode Desktop 自带 `opencode-cli`（v2.5.1 arm64），前者不连接桌面后台 service 且在 launchd 干净环境下因缺省 Key 报错；保留非 `~/.opencode/bin` 的自定义 `PATH` 入口避免覆盖用户显式安装或测试桩。 |
| `parse_opencode_models_output` 在条目数 `> 80` 时按 provider 分桶均衡配额（高优 provider 先行，非批量 provider 至多 25 条、`amazon-bedrock`/`huggingface` 首轮至多 15 条，且 Bedrock 无前缀/`global.` 优先于区域前缀） | 新版 `opencode models` 输出超过 300 条且按字母序把 170 条 `amazon-bedrock/*` 排在最前，原 `len >= 60` 硬截断导致 `deepseek`/`google`/`opencode` 模型全部不可见；条目数 `<= 80` 时保持原序兼容已有单测。 |
| 运行前按 `(exe, mtime_ns)` 探测一次 `opencode run --help`（6.0s 超时且仅成功时缓存）区分 v1/v2 能力 | v2 引入 `--auto`（全权模式）、`--agent plan`（只读探活）、`--archived`（探活不污染会话列表）、`--format json`（JSONL 事件解析）与 `provider/model#variant`，v1 仅支持 `-m` + `--variant`；按能力按需注入避免向 v1 传未知参数。 |
| `discover_custom_cli_models` 与 `list_custom_agents` 校验持久化缓存中的 `exe` 是否与当前解析二进制一致 | 二进制从 v1 升级到 Desktop v2 后，旧 `cli_models_cache` 若不比对 `exe` 会继续返回过期目录。 |
| `_probe_single_manifest` 透传已选 `model`/`effort` 与 `ephemeral=True`，并在 `diagnose_custom_agent_error` 补齐 API Key 缺失、模型不可用与免费额度耗尽诊断 | 修复切换模型后健康检查仍裸跑默认模型、以及 OpenCode / Pi Coding 因文案差异（`api key is missing` / `no api key found`）被归类为无修复按钮通用错误的问题。 |

## 真实踩坑与恢复办法

| 观察 | 根因与防回归措施 |
| --- | --- |
| 全量 `verify.sh --ci` 下 `test_opencode_v2_runner_probe_json_and_cache_invalidation` 偶发直接返回原始 JSONL | `_opencode_run_flags` 原 `timeout=2.5` 在重负载下偶发超时，且 `except Exception` 后仍将全 `False` 空能力写入 `_OPENCODE_RUN_FLAGS_CACHE` 造成粘滞；现放宽超时至 `6.0s` 并仅在 `returncode == 0` 且帮助输出非空时写入缓存。 |

## 验证证据

- **离线 / 合成回归**：`bash scripts/verify.sh --ci` 全量通过（Python 126 文件语法 OK、JS/MJS 45 文件语法 OK、Node 全量测试通过、Python `unittest` 1885 项通过、10 项按环境跳过，耗时 241.159s），含 `tests/test_custom_agents_and_models.py`（21 项，覆盖 Desktop v2 发现、300+ 模型均衡解析、OpenCode/Pi 错误诊断、v2 JSONL/探活/缓存失效及 v1 `--variant` 回退）与 `tests/test_workflow_hub.py`（7 项）。
- **常驻服务实测**：`launchctl kickstart -k gui/$(id -u)/local.apliot.server` 重启后 `/health` 返回 `ok`（`0.6.0-dev.1`），`PRAGMA integrity_check;` 返回 `ok`；对真实 `.runtime` 执行 `custom_agents.test_custom_agent(db, "cli:opencode")` 实测通过：`ok=true`、`1335ms`、`preview="OK"`、`health_status="healthy"`、解析到 `~/Library/Application Support/ai.opencode.desktop/cli/2.5.1-arm64/opencode-cli`、`efforts=['low', 'medium', 'high', 'max']`、发现并持久化 `80` 个模型（含 `google/*`、`deepseek/*`、`opencode/*`）。
