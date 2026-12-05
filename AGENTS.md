# Veeco 项目协作与工程约定

> **拉取代码后所有人类开发者与 AI Agent 默认必读并自动执行**：
> 核心规范、多人协作分支/Worktree 流程与稳定性门禁已整合至 **[.agents/skills/veeco-dev-skill/SKILL.md](.agents/skills/veeco-dev-skill/SKILL.md)**（仓内相对软链同步至 `.claude/skills/`、`.codex/skills/`、`.gemini/skills/`）。

## 1. 拉仓首次开机动作（强制）

```bash
bash scripts/setup-dev.sh
```

激活 `.githooks/`（`pre-commit` / `commit-msg` / `pre-push`）后，本地每次提交与推送自动执行与 GitHub Actions CI 同源的 `scripts/verify.sh` 校验；首次在源码目录运行 `python3 app.py serve` 或 `desktop/electron` `npm install` 也会自动兜底激活 `.githooks/`。

## 2. 多人协作与产品硬红线

- **分支与 Worktree 隔离**：禁止直接在 `master` 上做未验收开发；若工作区存在他人或并行 Agent 未提交改动，必须新开独立 `git worktree` + 功能分支（`feat|fix|ui|perf|refactor|test|docs|chore|release/<scope>-<slug>`），提交遵循 Conventional Commits。
- **按商业产品维护**：产品范围或业务流程变更更新《产品与技术设计》；关键取舍、真实踩坑、恢复办法和发布证据记录到 `docs/产品工程记录.md`（注明日期及适用版本）；双向学习策略改动同步更新 `docs/双向学习.md`。
- **从手机视角验收**：新任务录入须由用户手动确认；重复确认幂等，旧版本或失效执行者不能覆盖新状态；用户确认后，已授权的任务内步骤可自动推进。
- **默认按组织线隔离**：跨线引用仅限用户指定的材料和任务；学习不可扩大权限、变更发布目标或弱化验收条件。
- **向后兼容与三端同步**：SQLite 与 `/api/*` 演进坚持只增不破，兼容旧版本与移动端客户端；新增顶层静态资源须同步更新 `workbench/server.py`、`remote_access.py`、`cf_tunnel.py` 白名单；外部调用移出 SQLite 事务外。
- **外部接入与脱敏**：外部接入分别记录发现入口、已授权、调用成功、完整业务验通；合成数据、模拟浏览器和真实生产结果分别注明；生产凭证、客户资料、配对码、本机 `/Users/<non-demo>/` 路径与 `.runtime/` 严禁入 Git。
- **研发与界面强制规范**：动手改 UI/交互前先对照 [docs/设计规范.md](docs/设计规范.md)（全站下拉统一 `richPicker` + `#apPopover`、禁裸原生 `<select>`、严格 CSP 禁内联样式/`data:`/`blob:` URL、克制中性配色、内容/输入区像素对齐、极简实时流）；开发完成后按 [docs/研发规范.md](docs/研发规范.md) 与 `bash scripts/verify.sh --ci` 完成语法、单测、E2E 与真图视觉自检后再提交，除非用户明确说明「改了我来 review」。
- **单源版本号与默认提交规范**：全仓版本真源为根目录 `VERSION`（通过 `scripts/bump-version.py` 同步）；验收通过后在当前分支生成清晰的本地 Git commit（默认作者 `victor0210 <305945915@qq.com>`，仅暂存本次任务文件，严禁夹带 `.runtime/`、临时缓存或未授权他处改动；未经用户要求不主动 `git push`）。
