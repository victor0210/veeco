# 2026-12-06 · PC 端统一本地开发测试分支 `dev/pc` 规范落地与现有改动汇合

- **适用版本 / 分支**：`v0.1.2` · `dev/pc`（本地集测分支）
- **涉及模块**：`.githooks/{pre-commit,pre-push}`、`scripts/wt.sh`、`Makefile`、`AGENTS.md`、`CLAUDE.md`、`.agents/skills/veeco-dev-skill/`、`.cursor/rules/veeco-dev.mdc`、`.github/copilot-instructions.md`、`tests/test_collab_governance.py`

## 关键取舍

| 取舍 | 原因与影响 |
| --- | --- |
| 引入纯本地 PC 端统一开发测试分支 `dev/pc`，仅发版前手动合入 `master` | 解决「多 Worktree 互相看不见、隔离数据目录为空库缺真实历史数据、Electron 桌面端难以多实例并跑」的本地狗粮测试痛点；同时保持 `master` 随时洁净可发版（`.github/workflows/release.yml` 仍强制正式 Tag 位于 `origin/master` 祖先链）。 |
| 双模式开发：多 Agent 并行默认独立 Worktree，单线/显式指定时可直接在 `dev/pc` 开发；`wt land` 默认保留 Worktree 不强制删除 | 兼顾多 Agent 防互踩与个人高频单线迭代的顺畅度；`scripts/wt.sh` 新增 `land` 子命令汇入 `dev/pc` 且默认保留原 Worktree，`wt clean` 默认也不清理仅合入 `dev/pc` 的 Worktree（需 `--include-dev` 才纳入）。 |
| `.githooks/pre-push` 默认拦截推送 `dev/pc`（`VEECO_ALLOW_DEV_PUSH=1` 可显式备份） | 防止纯本地集测历史意外推到远端污染仓库分支，同时不阻塞日常 `dev/pc` 本地提交。 |

## 真实踩坑与恢复办法

| 观察 | 根因与防回归措施 |
| --- | --- |
| 在 Veeco 任务内部同步重启 `local.apliot.server`（`127.0.0.1:8765`）会给正在托管当前 Agent 的父进程发送 `SIGTERM`，导致当轮回复中断 | 改为启动独立脱离的后台守护脚本，轮询 `.runtime/workbench.sqlite3` 直到所有 `running` 任务结束并等待 1.5s 宽限期后再执行 `launchctl kickstart -k gui/<uid>/local.apliot.server` 与健康检查。 |
| `local.apliot.server` 常驻进程此前自 21:33 以来未重启，导致 22:12 合入的后端改动尚未生效 | 切至 `dev/pc` 并汇合 `ui/artifact-thumb-lightbox` 后触发安全延迟重启，确保最新后端（含对话蒸馏/预检门禁）与前端产物图直开 Lightbox 在 `8765` 与 `Veeco.app` 完整生效。 |

## 验证证据

- **离线 / 自动化回归**：`bash scripts/verify.sh --ci` 全量通过（含 `tests/test_collab_governance.py` 新增的 `dev/pc` 钩子拦截/放行、`wt.sh land/list/new/clean` 回归）。
- **真机 / 常驻服务实测**：主仓已切至 `dev/pc`，合并 `ui/artifact-thumb-lightbox` 与全部既有改动并保留全部既有 Worktree；本轮结束后由后台安全守护自动重启 `local.apliot.server` 并核验 `127.0.0.1:8765/health` 与 SQLite `PRAGMA integrity_check`。
