# Veeco 项目协作与工程约定

> **拉取代码后所有人类开发者与 AI Agent 默认必读并自动执行**：
> 全仓默认 Skill 已收敛为唯一总控与场景路由入口 **[.agents/skills/veeco-dev-skill/SKILL.md](.agents/skills/veeco-dev-skill/SKILL.md)**（仓内相对软链同步至 `.claude/skills/`、`.codex/skills/`、`.gemini/skills/`），按场景按需加载对应 `references/*.md` 与可选外部 Skill。

> 产品设计、方案讨论与原型也默认先走 `veeco-dev-skill`，无代码改动同样适用。按[产品设计基本原则](docs/设计规范.md#产品设计基本原则)执行独立产品设计评审及用户明确只讨论时的例外。

## 1. 拉仓首次开机动作（强制）

```bash
bash scripts/setup-dev.sh
```

激活 `.githooks/`（`pre-commit` / `commit-msg` / `pre-push`）后，本地每次提交与推送自动执行主干防直改、分支命名校验与同源的 `scripts/verify.sh` 检查；首次在源码目录运行 `python3 app.py serve` 或 `desktop/electron` `npm install` 也会自动兜底激活 `.githooks/`。

## 2. 多人协作与产品硬红线

- **PC 端统一本地开发测试分支（`dev/pc`）与 Worktree 隔离双模式（硬规则）**：`master` 永远受保护且随时可发版（`.githooks/pre-commit` 与 `.githooks/pre-push` 默认拦截直接提交/推送 `master`）。日常 PC 端开发支持两种模式：
  1. **PC 统一本地测试分支 `dev/pc`（纯本地，不直推远端）**：主仓日常可常驻 `dev/pc` 运行 `127.0.0.1:8765` 与 `Veeco.app` 做真实数据联测；当用户明确指定「统一在 `dev/pc` 开发」时，可直接在主仓 `dev/pc` 分支上开发并记录原子 Conventional Commit；各功能 Worktree 验毕后也可用 `make wt-land BRANCH=<branch>` 汇入 `dev/pc` 统一体验（**不强制删除 Worktree**，按需保留或手动 `make wt-clean APPLY=1` 清理）；仅在准备发版时由用户手动将 `dev/pc` 审查合入 `master` 并打 Tag 发布（`.githooks/pre-push` 默认拦截误推 `dev/pc`，仅 `VEECO_ALLOW_DEV_PUSH=1` 放行备份）。
  2. **默认开发分支与并行隔离（`VEECO-COLLAB-005`）**：遵循用户明确指定的开发分支。未指定时运行 `bash scripts/wt.sh default-base`，选取当前最高版本 `feat/veeco-vX.Y.Z` 并复用对应 Worktree。并行任务按选定基线新建独立 Worktree。无版本分支时的回退和目标核对见 [协作规范 §2.2](.agents/skills/veeco-dev-skill/references/collaboration-workflow.md)。
  3. **真实库安全护栏**：主仓在 `dev/pc` 运行时共用真实 `.runtime/workbench.sqlite3`，因此所有改动必须严格遵守 `VEECO-COLLAB-003`（SQLite 仅增量向后兼容迁移），确保随时切回 `master` 也能无损启动。
- **多 Worktree 并行运行时隔离**：非主仓调试必须避开 `8765`/`8766`、`.runtime/` 与默认浏览器池端口（`9300–9304`），使用 `make wt-env` 生成的独立 `--port`、`--data` 与 `APLIOT_BROWSER_PORT_OFFSET`。
- **按商业产品维护与零冲突工程日志**：产品范围或业务流程变更更新《产品与技术设计》；关键取舍、真实踩坑、恢复办法和发布证据以独立碎片文件记录至 `docs/engineering-logs/YYYY-MM/YYYYMMDD-<slug>.md`（[docs/产品工程记录.md](docs/产品工程记录.md) 为索引，历史全文归档于 `docs/engineering-logs/archive-2026-11-12.md` 只读）；双向学习策略改动同步更新 `docs/双向学习.md`。
- **从手机视角验收**：新任务录入须由用户手动确认；重复确认幂等，旧版本或失效执行者不能覆盖新状态；用户确认后，已授权的任务内步骤可自动推进。
- **默认按组织线隔离**：跨线引用仅限用户指定的材料和任务；学习不可扩大权限、变更发布目标或弱化验收条件。
- **向后兼容与三端同步**：SQLite 与 `/api/*` 演进坚持只增不破，兼容旧版本与移动端客户端（后端至少兼容最近 2 个次版本移动/扩展端）；新增顶层静态资源须同步更新 `workbench/server.py`、`remote_access.py`、`cf_tunnel.py` 白名单；外部调用移出 SQLite 事务外。
- **外部接入与脱敏**：外部接入分别记录发现入口、已授权、调用成功、完整业务验通；合成数据、模拟浏览器和真实生产结果分别注明；生产凭证、客户资料、配对码、本机 `/Users/<non-demo>/` 路径与 `.runtime/` 严禁入 Git。
- **研发与界面强制规范**：动手改 UI/交互前先对照 [docs/设计规范.md](docs/设计规范.md)（全站下拉统一 `richPicker` + `#apPopover`、禁裸原生 `<select>`、严格 CSP 禁内联样式/`data:`/`blob:` URL、克制中性配色、内容/输入区像素对齐、极简实时流）；开发完成后按 [docs/研发规范.md](docs/研发规范.md) 与 `bash scripts/verify.sh --ci` 完成语法、单测、E2E 与真图视觉自检后再提交，除非用户明确说明「改了我来 review」。
- **系统设计基础原则与三角色目标自迭代门禁（`VEECO-ENG-007` ~ `011`）**：① **多 CLI / 多模型对等**：所有智能调度、秘书、立项与终态评估能力必须同时兼容多 CLI（`codex`/`claude`/`antigravity`/`gemini`/`cli:*`）与多 API 模型（无 API Key 时无缝走已授权 CLI 通道），传输层容错剥离代码围栏、兼容同义字段、禁止向用户回显裸协议 JSON，多模态 `build` 任务尊重所选代码执行器（硬门禁仅限 `computer_use`）；② **跨语种语义契约完备性、零关键词补丁与适度分级**：用户可能使用任意国家语言、省略句或肯定符号，所有意图、指代与提议确认/消歧必须靠语种无关的底层语义契约与开放域工作记忆实现（本轮授权 `request` 与跨轮语义 `summary` 解耦，禁止捆绑互斥选项提问，多选项笼统附和走 `clarify`），宿主仅做语种中立的溯源与防串线隔离校验，**严禁通过枚举 `"嗯/好/行/yes"` 等关键词正则或针对单次对话打特例补丁**；感知近期任务防重单，常规研发走 `L1`/`L2` 高速闭环避免膨胀为 4 阶段 `L3`；③ **实证结果闭环与反假绿测试**：专项契约前移并由独立 `goal_evaluator` 实证裁决，单测必须走真实业务链路覆盖正反分支，拒绝同义反复与假绿测试；④ **调度与上下文/记忆三角色自迭代飞轮（`VEECO-ENG-011`，[.agents/skills/veeco-dev-skill/references/goal-self-iteration.md](.agents/skills/veeco-dev-skill/references/goal-self-iteration.md)）**：凡涉及调度策略、秘书上下文语义理解、分层记忆或 Goal 编排算法，强制执行**`研发 Agent` + `方案 Review Agent`（独立 Subagent #1 编码前审可行性与可靠性） + `验收 Agent`（独立 Subagent #2 实现后按用户目标制定验收计划、深挖设计与体验不足并按 `P0–P3` 分级：`P0/P1` 自动迭代闭环，`P2/P3` 极小概率偏僻分支仅记入报告不自动过度优化）**。
- **需要重启的改动默认自动重启（硬规则，`VEECO-OPS-004`）**：在 Veeco 中完成**任何需要重启才能生效的改动**（包括但不限于 Python 后端常驻服务 `local.apliot.server` / Linux `veeco.service`、Electron 桌面端 `Veeco.app` / `./scripts/veeco-electron`、macOS 原生壳、隔离浏览器池、隧道/转发守护进程等），验证通过后**一律直接自动重启并核验健康状态，不需要询问用户或等待确认**（仅当用户当轮明确说明「暂不重启」时例外；服务端自带会话恢复，无需因其他运行中会话暂停等待）。若当前 Agent 正运行在 Veeco 托管任务内部，改用脱离父进程的后台延迟重启脚本，待当前回复落盘后再自动触发 `launchctl kickstart -k`，避免同步 `SIGTERM` 中断当轮输出。
- **单源版本号与多人实名小步提交规范**：桌面核心组版本真源为根目录 `VERSION`（通过 `scripts/bump-version.py` 同步，移动端/扩展遵循分层版本策略并支持 `--sync-all` 显式对齐）；在独立 worktree 分支开发中，每一次有意义的独立修改验收通过后及时记录 1 个清晰的本地 Git commit（Conventional Commits，**必须使用协作者本人真实 Git `user.name`/`user.email`，严禁冒用或硬编码他人作者身份**，AI 协助可附加 `Co-authored-by:`；仅暂存本次改动文件，严禁夹带 `.runtime/`、临时缓存或未授权他处改动；未经用户要求不主动 `git push`）。
