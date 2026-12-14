---
name: veeco-dev-skill
description: >-
  Veeco 多人协作开发、长期迭代总控与工程规范 Skill（拉取代码后的默认开发总入口）。
  处理任何涉及 Veeco 功能开发、缺陷修复、多人分支/Worktree 隔离协作、PR 审查、
  UI/后端/桌面端/移动端/浏览器池/官网改动、版本发布与更新链路，或新增/修订工程规范时激活。
---

# Veeco 多人协作开发与迭代总控（`veeco-dev-skill`）

本 Skill 是 **Veeco 仓库面向所有协作者（人类开发者 + Codex / Claude Code / Antigravity / Cursor / Copilot）的默认执行规范**。拉取代码后首次开工先执行一次 `bash scripts/setup-dev.sh`（或 `make setup`），且在源码目录执行 `python3 app.py serve` 或 `desktop/electron` `npm install` 时也会在未配置 `core.hooksPath` 时自动激活仓库 `.githooks`。

> 单一真源原则：本文件只负责开工路由、协作红线与硬不变量；细则沉淀在 `references/` 与仓库权威文档中。

## 1. 权威文档优先级（冲突裁决顺序）

1. **当前会话中用户的显式指令**（例如「暂不提交」「跳过 UI 复核」）
2. **[AGENTS.md](../../../AGENTS.md)** 与 **[CLAUDE.md](../../../CLAUDE.md)**（仓库级硬红线与协作契约）
3. **领域权威规范**：
   - UI / 交互基线：[docs/设计规范.md](../../../docs/设计规范.md)
   - 研发、自检与 Review 闭环：[docs/研发规范.md](../../../docs/研发规范.md)
   - 产品边界与路线图：[产品与技术设计.md](../../../产品与技术设计.md) · [docs/产品演进路线图.md](../../../docs/产品演进路线图.md)
   - 双向学习策略：[docs/双向学习.md](../../../docs/双向学习.md)
4. **本 Skill 协作与规范注册表**：
   - 多人协作标准流程：[references/collaboration-workflow.md](references/collaboration-workflow.md)
   - 分域编号规范注册表：[references/project-norms.md](references/project-norms.md)
5. **工程事实与踩坑日志**：[docs/产品工程记录.md](../../../docs/产品工程记录.md)（索引页；新记录写入 [docs/engineering-logs/README.md](../../../docs/engineering-logs/README.md) 约定的独立月度碎片文件）

## 2. 拉仓默认执行的协作前提（Pre-Flight）

1. **Hook 自举就绪**：提交前确认 `git config core.hooksPath` 指向 `.githooks`（未配置时自动运行 `bash scripts/setup-dev.sh`），并配置**协作者本人**真实的 `git config user.name` / `user.email`。
2. **受保护主干 + `dev/pc` 本地集测 + Worktree 隔离**：严禁直接提交/推送 `master`（`.githooks/pre-commit` 与 `pre-push` 自动拦截）。多 Agent / 并行任务默认使用 `make wt-new BRANCH=<type>/<scope>-<slug>` 在持久化目录 `../veeco-worktrees/<branch-slug>` 中开发（存在 `dev/pc` 时自动基于 `dev/pc` 切出），验毕可用 `make wt-land BRANCH=<branch>` 汇入纯本地 PC 集测分支 `dev/pc`（不强制删除 Worktree）；当用户显式指定统一在 `dev/pc` 开发时，可直接在主仓 `dev/pc` 上单线开发并小步实名提交，仅在发版前由用户手动将 `dev/pc` 审查合入 `master`。并行运行隔离实例使用 `make wt-env`；按需清理已合入 `master` 的 Worktree 可执行 `make wt-clean APPLY=1`。
3. **统一验证对等**：提交与提 PR 前跑通 `bash scripts/verify.sh --ci`（本地钩子与 GitHub Actions CI 使用同一脚本，并覆盖全仓递归 Python、前端/Electron/扩展/云中继 JS/MJS、diff 级 CSP/裸 `<select>` 与全量 Node/Python 测试）。
4. **逐改小步实名提交（Conventional Commits）**：每次有意义的修改或阶段验证通过后立即用本人 Git 身份记录 1 个清晰原子 commit（`<type>(<scope>): <summary>`，AI 协助可附 `Co-authored-by:`），方便随时快速回溯与 `git revert`。

## 3. 不可违背的硬不变量

1. **人工按钮确认与幂等（`VEECO-PROD-001`）**：新任务录入须经用户手动点击确认；重复确认幂等，旧 `revision` 或失效执行者不得覆盖新状态；用户确认后，已授权的任务内步骤可自动推进。
2. **组织线强隔离（`VEECO-PROD-002`）**：任务、附件、知识源、上下文交接、浏览器槽位与凭证按组织线隔离；跨线仅限显式指定且不扩权。
3. **向后兼容与多端契约稳定（`VEECO-COLLAB-003`）**：SQLite Schema 变更仅做向后兼容增量迁移（严禁破坏旧版本或双端并发）；`/api/state` 与核心接口新增字段需带安全默认值（兼容最近 2 个次版本移动/扩展端）；新增顶层静态资源必须**三端白名单同步**（`workbench/server.py` + `remote_access.py` + `cf_tunnel.py`）并更新 `static/index.html`。
4. **全站零裸 `<select>` 与严格 CSP（`VEECO-UI-001` / `VEECO-ENG-001`）**：统一下拉走 `richPicker()` + `#apPopover`；严禁内联 `style="..."` 及 `data:` / `blob:` URL。
5. **脱敏与仓库卫生（`VEECO-ENG-004`）**：严禁提交 `.runtime/`、SQLite 数据库、真实 API Key/Token/配对码、私有群正文或个人本机路径（`/Users/<non-demo>/...`）；严禁修改 `website/assets/` 原始套件。
6. **同名同类全仓巡检 + 先验收再交付**：修复规范违规须排查全仓同类入口；交付前完成单测、E2E、真图视觉复核与独立碎片工程记录沉淀，并区分离线回归与真机实测结果。
7. **需要重启的改动默认自动重启（`VEECO-OPS-004`，免询问）**：凡在 Veeco 中完成任何需要重启本地服务、桌面端或后台组件才能生效的改动（含 Python 后端 `local.apliot.server` / `veeco.service`、Electron 桌面端 `Veeco.app`、原生壳、隔离浏览器池、隧道/守护进程等），验证通过后**直接自动重启生效，无需询问用户或等用户确认**（除非用户明确要求暂不重启）；若当前 Agent 运行在 Veeco 托管任务内，改用脱离父进程的后台延迟重启脚本防中断当前回复，并核验重启后健康状态。
8. **多 CLI / 多模型对等、跨语种语义契约、实证闭环与三角色目标自迭代门禁（`VEECO-ENG-007` ~ `011`）**：
   - **多引擎一等对等（`VEECO-ENG-007`）**：所有智能能力必须同时支持多 CLI（`codex`/`claude`/`antigravity`/`gemini`/`cli:*`）与多 API 模型，未配直连 API Key 时无缝走已授权 CLI 通道；传输/解析层统一剥离围栏与寒暄、兼容同义字段、禁止向用户气泡吐裸协议 JSON；多模态 `build` 任务尊重所选代码执行器，硬门禁仅限显式 `computer_use`。
   - **跨语种语义契约、零关键词补丁与适度分级（`VEECO-ENG-008`）**：所有意图、指代、提议确认/消歧与语气理解必须建立在**语种无关的底层语义状态契约**上（本轮言语授权 `request` 与跨轮汇总 `summary` 解耦；主动提议禁将「收纳 vs 删除」等互斥动作捆绑进单一是非问句，多方案笼统附和走 `clarify`），宿主仅校验语种中立的溯源与隔离不变量，**严禁用特定语种关键词/短语列表（如硬匹配 `"嗯|好|行|yes"`）给语义漏判打补丁**；感知未归档任务状态防重单，在校验项目兼容防串线前提下跨轮继承未消费截图；常规研发默认走高速 `L1`/`L2`（禁膨胀为 4 阶段 `L3`）并一致注入实改校验要求。
   - **结果契约前移与反假绿务实测试（`VEECO-ENG-009`）**：专项里程碑透明下发终态验收契约，结构化实证目标统一由 `goal_evaluator` 独立裁决防状态竞态；单测必须走真实业务入口覆盖正反分支，严禁编写仅测字典回显或靠缺省 fallback 碰巧通过的同义反复假绿测试。
   - **调度与上下文/记忆三角色目标自迭代闭环（`VEECO-ENG-011`，详见 [veeco-dev-goal-skill](../veeco-dev-goal-skill/SKILL.md)）**：凡涉及调度策略、秘书上下文语义理解、分层工作/长期记忆或 Goal 编排算法，必须启用三角色物理隔离飞轮——① **`研发 Agent`**（剖析结构根因、设计系统方案与正反评测基准并实现）；② **`方案 Review Agent`**（独立 Subagent #1，编码前对抗评审可行性、可靠性与反补丁）；③ **`验收 Agent`**（独立 Subagent #2，实现后直接按用户目标制定验收计划、主动挖掘系统设计与体验不足并输出 `P0–P3` 分级报告：`P0/P1` 自动闭环迭代，`P2/P3` 极低频偏僻分支仅记入报告、严禁过度优化堆砌特例）。

## 4. 按改动类型分流

| 改动类型 | 开工必读 | 核心约束与默认验证 |
| --- | --- | --- |
| 多人协作 / 分支 / PR / 冲突 / 回滚 | [references/collaboration-workflow.md](references/collaboration-workflow.md) | `make wt-new` 持久化 Worktree、`L0–L3` 风险分级、`pr-governance`、`CODEOWNERS`、Squash 合入 |
| 前端 UI / 像素办公室 / 弹窗 / 更新提示 | [docs/设计规范.md](../../../docs/设计规范.md)、[references/color-design-system.md](references/color-design-system.md)、`VEECO-UI-*` | `richPicker` + `#apPopover`、统一配色 Token、无多余输入外框、对齐 `<= 1.5px`、亮/暗/Codex/`390×844` 真图复核 |
| Python 后端 / SQLite / 调度 / Harness / 上下文记忆 / Goal | [veeco-dev-goal-skill](../veeco-dev-goal-skill/SKILL.md)、[docs/研发规范.md](../../../docs/研发规范.md)、`VEECO-ENG-007..011` | 三角色自迭代（`研发 Agent` + `方案 Review Agent` + `验收 Agent` 分级防过度优化）、多 CLI 对等、`scripts/verify.sh --ci` |
| Electron / macOS / Linux 桌面端 | `VEECO-DESK-*`、`VEECO-REL-001` | 品牌统一 `Veeco`、`VERSION` 单源、独立后端打包、刘海与 `⌘W` 规范 |
| 隔离 Chrome 池 / 扩展 / 远控 | `VEECO-BROW-001` | 默认池 `9301–9304` 隔离、Worktree `APLIOT_BROWSER_PORT_OFFSET`、非默认 Store 独立池目录、最小权限单页授权 |
| 官网 `website/` | `VEECO-WEB-001` | `website/assets/` 零改动、定制收口 `website/veeco/`、多断点核验 |
| 版本发布 / Changelog / 镜像下载 | [references/collaboration-workflow.md](references/collaboration-workflow.md)、`VEECO-REL-001` | `scripts/bump-version.py`、`scripts/release-prepare.py check`、Tag 血缘校验与 RC/正式分流 |
| 全流程并行体验走查 | [references/verification-matrix.md](references/verification-matrix.md) | `tests/flow_review_parallel.py` 进程隔离沙盒走查 |
| 性能 Review / 端到端优化 | [references/performance-playbook.md](references/performance-playbook.md) | `VEECO-ENG-006` / `VEECO-DESK-004`、`meta_prefix_rows`、`snapshot()` 复用、前后台降频 |
| 新增、修订或废止项目规范 | [references/norm-governance.md](references/norm-governance.md) | 分配稳定 ID、绑定可执行检查、同步 `project-norms.md` |

## 5. 标准开发闭环

1. **Pre-Flight**：确认 `scripts/setup-dev.sh` 已启用 -> 并行/默认任务新建独立持久化 Worktree（`make wt-new BRANCH=<type>/<scope>-<slug>`），或按用户显式指令切至本地 `dev/pc` 统一开发 -> 查影响模块与风险等级（`L0–L3`）。
2. **受控实现与小步留档**：严守硬不变量与接口/Schema 向后兼容；跨模块联动（如静态资源白名单、双端更新通知）一次改齐；每完成一个独立可验证子修改即用本人身份记录 1 个小步 commit 方便回溯。
3. **统一验证、自动重启与视觉自检**：执行 `bash scripts/verify.sh --ci`；UI 改动补跑对应 Playwright 脚本并用 `read_file` 自检真图；凡改动需要重启本地服务/桌面端/后台组件才能生效，按 `VEECO-OPS-004` **直接自动重启（免询问）** 并核验 `/health`、`PRAGMA integrity_check` 及新进程存活状态。
4. **沉淀与合入**：重大取舍/踩坑新增碎片记录至 `docs/engineering-logs/YYYY-MM/YYYYMMDD-<slug>.md` -> 新长期规范回填 `references/project-norms.md` -> PC 端本地联测通过 `make wt-land BRANCH=<branch>` 汇入 `dev/pc`（保留 Worktree，不自动删除）；准备正式发版时由用户手动将 `dev/pc` 或功能 PR 经 `verify` / `pr-title` / `pr-governance` 审查后合入 `master`（未获授权不直接强推 `master` 或推送本地 `dev/pc`）。

## 6. 参考索引

- [references/collaboration-workflow.md](references/collaboration-workflow.md) — 多人协作分支模型、Worktree 隔离、PR 门禁、稳定性护栏、发布与回滚流程
- [references/project-norms.md](references/project-norms.md) — 分域编号的项目规范注册表（含 `VEECO-COLLAB-*` 与 `VEECO-REL-*`）
- [references/color-design-system.md](references/color-design-system.md) — 全站统一配色设计体系（Agent 工作台真源色阶、子模块 Token 别名契约与输入聚焦规范）
- [references/architecture-map.md](references/architecture-map.md) — 仓库目录、核心模块、端口与常驻服务地图
- [references/verification-matrix.md](references/verification-matrix.md) — `scripts/verify.sh` 与分层验证/视觉自检清单
- [references/performance-playbook.md](references/performance-playbook.md) — 五层性能诊断命令、热路径预算与防回归基线
- [references/norm-governance.md](references/norm-governance.md) — 规范增删改机制、多工具软链同步与防膨胀自检
