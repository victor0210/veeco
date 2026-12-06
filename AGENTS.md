# Veeco 项目协作与工程约定

> **拉取代码后所有人类开发者与 AI Agent 默认必读并自动执行**：
> 核心规范、多人协作分支/Worktree 流程与稳定性门禁已整合至 **[.agents/skills/veeco-dev-skill/SKILL.md](.agents/skills/veeco-dev-skill/SKILL.md)**（仓内相对软链同步至 `.claude/skills/`、`.codex/skills/`、`.gemini/skills/`）。

## 1. 拉仓首次开机动作（强制）

```bash
bash scripts/setup-dev.sh
```

激活 `.githooks/`（`pre-commit` / `commit-msg` / `pre-push`）后，本地每次提交与推送自动执行主干防直改、分支命名校验与同源的 `scripts/verify.sh` 检查；首次在源码目录运行 `python3 app.py serve` 或 `desktop/electron` `npm install` 也会自动兜底激活 `.githooks/`。

## 2. 多人协作与产品硬红线

- **默认独立 Worktree 隔离（硬规则）**：每一次新改动（无论主工作区是否干净、无论单人或多人/多 Agent 并行）默认使用 `make wt-new BRANCH=<type>/<scope>-<slug>` 在主仓同级持久化目录 `../veeco-worktrees/<branch-slug>` 中开发（`/tmp/veeco-*` 仅用于自动化测试与一次性实验）。`.githooks/pre-commit` 与 `.githooks/pre-push` 默认拦截直接提交/推送 `master`；开发过程中每次有意义的修改都记录清晰 Conventional Commit，验毕经 PR 合入 `master` 后用 `make wt-clean APPLY=1` 清理。
- **多 Worktree 并行运行时隔离**：非主仓调试必须避开 `8765`/`8766`、`.runtime/` 与默认浏览器池端口（`9300–9304`），使用 `make wt-env` 生成的独立 `--port`、`--data` 与 `APLIOT_BROWSER_PORT_OFFSET`。
- **按商业产品维护与零冲突工程日志**：产品范围或业务流程变更更新《产品与技术设计》；关键取舍、真实踩坑、恢复办法和发布证据以独立碎片文件记录至 `docs/engineering-logs/YYYY-MM/YYYYMMDD-<slug>.md`（[docs/产品工程记录.md](docs/产品工程记录.md) 为索引，历史全文归档于 `docs/engineering-logs/archive-2026-11-12.md` 只读）；双向学习策略改动同步更新 `docs/双向学习.md`。
- **从手机视角验收**：新任务录入须由用户手动确认；重复确认幂等，旧版本或失效执行者不能覆盖新状态；用户确认后，已授权的任务内步骤可自动推进。
- **默认按组织线隔离**：跨线引用仅限用户指定的材料和任务；学习不可扩大权限、变更发布目标或弱化验收条件。
- **向后兼容与三端同步**：SQLite 与 `/api/*` 演进坚持只增不破，兼容旧版本与移动端客户端（后端至少兼容最近 2 个次版本移动/扩展端）；新增顶层静态资源须同步更新 `workbench/server.py`、`remote_access.py`、`cf_tunnel.py` 白名单；外部调用移出 SQLite 事务外。
- **外部接入与脱敏**：外部接入分别记录发现入口、已授权、调用成功、完整业务验通；合成数据、模拟浏览器和真实生产结果分别注明；生产凭证、客户资料、配对码、本机 `/Users/<non-demo>/` 路径与 `.runtime/` 严禁入 Git。
- **研发与界面强制规范**：动手改 UI/交互前先对照 [docs/设计规范.md](docs/设计规范.md)（全站下拉统一 `richPicker` + `#apPopover`、禁裸原生 `<select>`、严格 CSP 禁内联样式/`data:`/`blob:` URL、克制中性配色、内容/输入区像素对齐、极简实时流）；开发完成后按 [docs/研发规范.md](docs/研发规范.md) 与 `bash scripts/verify.sh --ci` 完成语法、单测、E2E 与真图视觉自检后再提交，除非用户明确说明「改了我来 review」。
- **单源版本号与多人实名小步提交规范**：桌面核心组版本真源为根目录 `VERSION`（通过 `scripts/bump-version.py` 同步，移动端/扩展遵循分层版本策略并支持 `--sync-all` 显式对齐）；在独立 worktree 分支开发中，每一次有意义的独立修改验收通过后及时记录 1 个清晰的本地 Git commit（Conventional Commits，**必须使用协作者本人真实 Git `user.name`/`user.email`，严禁冒用或硬编码他人作者身份**，AI 协助可附加 `Co-authored-by:`；仅暂存本次改动文件，严禁夹带 `.runtime/`、临时缓存或未授权他处改动；未经用户要求不主动 `git push`）。
