---
name: veeco-dev-skill
description: >-
  Veeco 唯一默认总控与场景路由 Skill（面向人类开发者与所有 AI Agent）。
  处理任何涉及 Veeco 产品设计/需求取舍/方案讨论/原型与设计评审（即使不写代码）、功能开发、缺陷修复、多人分支/Worktree 协作、
  智能调度/秘书上下文记忆/Harness/Goal 编排、UI/后端/桌面端/移动端/浏览器池/官网改动、
  PR 审查、性能排查、版本发布，或新增/修订工程规范时激活，并按场景按需路由至对应子规范与外部 Skill。
---

# Veeco 单一入口总控与场景路由（`veeco-dev-skill`）

本文件是 **Veeco 仓库唯一顶层 Skill**（同步软链至 `.claude/skills/`、`.codex/skills/`、`.gemini/skills/`）。原 `veeco-dev-goal-skill` 已并入 `references/goal-self-iteration.md`，历史 `veeco-skill` 已移除。

> **懒加载原则**：本文件只保留场景路由、开工前提与不可违背硬不变量；**每次仅按命中的 1–2 个场景读取对应仓内子规范，禁止一次性全量加载所有文档**。

## 产品设计也从这里开始（`VEECO-PROD-004`）

先读[产品设计基本原则](../../../docs/设计规范.md#产品设计基本原则)。从真实业务问题出发，优先考虑易用性和功能必要性。能由 Agent 在授权内完成的直接做，其他情况先给可调整的建议，可选偏好不阻塞。**交付设计或进入实现前，必须由另一位独立的产品设计 Agent 评审**，主设计者处理意见（仅当用户明确表示「跟我讨论就好」时免去）。纯设计不改代码、不跑研发门禁。

## 1. 场景路由表（Scenario Router）

外部 Skill 均为**可选增强**（仅在本机已安装时按需读取，未安装不阻塞，且**不得覆盖**本仓硬不变量；除非用户显式要求，**不加载任何 `vmeg*` 技能**）。

| 场景 / 改动类型 | 必读仓内子规范 / 文档 | 可选外部 Skill（按需） | 核心门禁与默认验证 |
| --- | --- | --- | --- |
| 智能调度 / 秘书上下文与记忆 / Harness / Goal 编排 | [references/goal-self-iteration.md](references/goal-self-iteration.md)、[docs/研发规范.md](../../../docs/研发规范.md) | `search-first` | `VEECO-ENG-007..011` · 三角色物理隔离自迭代（`P0/P1` 清零、`P2/P3` 不扩圈）、多 CLI 对等、零关键词补丁 |
| 前端 UI / 像素办公室 / 弹窗 / 配色 / 样式 | [docs/设计规范.md](../../../docs/设计规范.md)、[references/color-design-system.md](references/color-design-system.md) | `frontend-patterns`、`browser-qa`、`accessibility` | `VEECO-UI-001` · `richPicker` + `#apPopover`、严格 CSP、对齐 `<= 1.5px`、亮/暗/`390×844` 真图复核 |
| Python 后端 / API / SQLite / 迁移 | [docs/研发规范.md](../../../docs/研发规范.md)、[references/architecture-map.md](references/architecture-map.md) | `python-patterns`、`python-testing`、`api-design` | `VEECO-COLLAB-003` · 增量兼容迁移、外部调用移出事务、改后自动重启 `local.apliot.server` |
| 产品设计 / 需求取舍 / 交互原型 / 方案讨论 | [docs/设计规范.md](../../../docs/设计规范.md#产品设计基本原则)、[产品与技术设计.md](../../../产品与技术设计.md) | `product-lens` | `VEECO-PROD-004` · 先核业务必要性与易用性、独立产品设计评审；纯讨论不改代码、不跑研发门禁 |
| 多人协作 / 分支 / Worktree / PR / 冲突 / 回滚 | [references/collaboration-workflow.md](references/collaboration-workflow.md) | `git-workflow` | `VEECO-COLLAB-005` · 禁直改 `master`、`make wt-new` 隔离、`L0–L3` 风险分级、小步实名提交 |
| Electron / macOS / Linux 桌面端 | [references/project-norms.md](references/project-norms.md)（`VEECO-DESK-*`） | `swiftui-patterns` | 品牌统一 `Veeco`、`VERSION` 单源、独立后端打包、刘海与 `⌘W` 规范 |
| 隔离 Chrome 池 / 扩展 / 远控 / 桌面自动化 | [references/project-norms.md](references/project-norms.md)（`VEECO-BROW-001`） | `apliot-local-autonomy`、`local-computer-use` | 默认池 `9301–9304` 隔离、Worktree `APLIOT_BROWSER_PORT_OFFSET`、最小权限单页授权 |
| 安全 / 鉴权 / 隧道 / 外部接入 / 脱敏 | [references/project-norms.md](references/project-norms.md)（`VEECO-ENG-004`） | `security-review` | 禁入库 `.runtime/`、密钥、配对码与 `/Users/<non-demo>/`；三端静态白名单同步 |
| 官网 `website/` | [references/project-norms.md](references/project-norms.md)（`VEECO-WEB-001`） | `frontend-patterns` | `website/assets/` 零改动、定制收口 `website/veeco/`、多断点核验 |
| 版本发布 / Changelog / 镜像下载 | [references/collaboration-workflow.md](references/collaboration-workflow.md)（`VEECO-REL-001`） | `deployment-patterns` | `scripts/bump-version.py`、`scripts/release-prepare.py check`、Tag 血缘校验 |
| 全流程体验走查 / 端到端回归 / 发版验证 | [references/verification-matrix.md](references/verification-matrix.md) | `e2e-testing`、`verification-loop` | `scripts/verify.sh --ci`、`tests/flow_review_parallel.py` 沙盒走查 |
| 性能 Review / 基准评测 / 端到端优化 | [references/performance-playbook.md](references/performance-playbook.md) | `benchmark` | `VEECO-ENG-006` / `VEECO-DESK-004`、`meta_prefix_rows`、`snapshot()` 复用 |
| 外部仓库 / 技术方案调研 / 竞品对比 | [docs/产品演进路线图.md](../../../docs/产品演进路线图.md) | `research-ops`、`search-first` | 证据优先，区分离线回测与真实生产结果；不主动改动主干代码 |
| 新增 / 修订 / 废止项目规范与 Skill | [references/norm-governance.md](references/norm-governance.md) | `rules-distill`、`skill-stocktake` | 分配稳定 `VEECO-*` ID、绑定可执行检查、保持单一顶层入口且本文件 `<= 120` 行 |

## 2. 权威文档冲突裁决顺序

1. **当前会话用户显式指令**（如「暂不提交」「暂不重启」「只讨论不改代码」）
2. **[AGENTS.md](../../../AGENTS.md)** 与 **[CLAUDE.md](../../../CLAUDE.md)**（仓库级硬红线与协作契约）
3. **领域权威规范**：[docs/设计规范.md](../../../docs/设计规范.md) · [docs/研发规范.md](../../../docs/研发规范.md) · [产品与技术设计.md](../../../产品与技术设计.md) · [docs/双向学习.md](../../../docs/双向学习.md)
4. **本 Skill 注册表与子规范**：[references/collaboration-workflow.md](references/collaboration-workflow.md) · [references/project-norms.md](references/project-norms.md)
5. **工程事实日志**：[docs/产品工程记录.md](../../../docs/产品工程记录.md)（新记录按 [docs/engineering-logs/README.md](../../../docs/engineering-logs/README.md) 写独立碎片文件）

## 3. 开工前提（Pre-Flight）

1. **Hook 自举**：确认 `git config core.hooksPath` 指向 `.githooks`（缺失则跑 `bash scripts/setup-dev.sh`），并使用本人真实 `user.name` / `user.email`。
2. **分支与隔离（`VEECO-COLLAB-005`）**：用户显式指定分支优先；否则跑 `bash scripts/wt.sh default-base` 取最高版本 `feat/veeco-vX.Y.Z` 并核对 `git worktree list` 与 `git status -sb`。严禁直接提交/推送 `master`。
3. **小步实名提交**：每个独立可验证修改完成后记录 1 个 Conventional Commit（`<type>(<scope>): <summary>`）；未经要求不主动 `git push`。

## 4. 不可违背的硬不变量

1. **人工确认与幂等（`VEECO-PROD-001`）**：新任务录入须用户手动点击确认；重复确认幂等，旧 `revision` 不得覆盖新状态。
2. **组织线强隔离（`VEECO-PROD-002`）**：任务、附件、知识源、上下文交接、浏览器槽位与凭证按组织线隔离；跨线仅限显式指定且不扩权。
3. **向后兼容与三端白名单（`VEECO-COLLAB-003`）**：SQLite 仅做向后兼容增量迁移；`/api/*` 新增字段带安全默认值；新增顶层静态资源须同步 `workbench/server.py`、`remote_access.py`、`cf_tunnel.py` 与 `static/index.html`。
4. **零裸 `<select>` 与严格 CSP（`VEECO-UI-001` / `VEECO-ENG-001`）**：统一下拉走 `richPicker()` + `#apPopover`；严禁内联 `style="..."` 及 `data:` / `blob:` URL。
5. **脱敏与仓库卫生（`VEECO-ENG-004`）**：禁提交 `.runtime/`、SQLite、真实凭证/配对码或 `/Users/<non-demo>/` 路径；禁改 `website/assets/`。
6. **同名同类巡检 + 先验收再交付**：修规范违规顺手排查全仓同类入口；交付前完成单测、E2E、真图视觉复核并区分实测与离线结果。
7. **默认自动重启（`VEECO-OPS-004`，免询问）**：凡改动需重启后端/桌面端/后台组件（`local.apliot.server`、`Veeco.app` 等），验证后直接重启并核验 `/health`、`PRAGMA integrity_check` 与新 PID（Veeco 托管任务内改用脱离父进程的延迟重启脚本）。
8. **多引擎对等与零关键词补丁（`VEECO-ENG-007..011`）**：兼容多 CLI 与多 API 模型、禁吐裸协议 JSON；意图与上下文依赖语种无关语义契约，**严禁枚举关键词词表打补丁**；单测走真实业务链路防假绿；核心调度/记忆/Goal 改动强制走 [references/goal-self-iteration.md](references/goal-self-iteration.md) 三角色闭环。

## 5. 标准开发闭环

1. **路由**：按第 1 节命中场景，只读对应子规范与外部可选 Skill；确认分支/Worktree 与风险等级（`L0–L3`）。
2. **实现**：严守硬不变量与跨模块联动；完成独立子修改即小步实名提交。
3. **验证与生效**：跑 `bash scripts/verify.sh --ci`（或与改动匹配的最小全覆盖校验并如实说明）；UI 改动核真图；需重启服务按 `VEECO-OPS-004` 自动重启。
4. **沉淀**：有可复用踩坑/取舍时补独立工程日志；长期规范登记至 `references/project-norms.md`。交付时汇报分支、提交、实测范围；仅授权时合并/推送/发布。

5. **开发手记与选题**（`VEECO-ENG-012`）：出现可复用的踩坑、反直觉结果或技术取舍时，按[开发手记](references/dev-notes.md)在排查中保留线索，收尾时自动合并素材卡并更新个人选题计划。版本收尾复看近期候选。普通改动直接跳过，用户无需逐次提醒。

## 6. 参考索引（全部位于 `references/`）

- [references/goal-self-iteration.md](references/goal-self-iteration.md) — 智能调度/记忆/Goal 三角色目标自迭代闭环（`VEECO-ENG-011`）
- [references/collaboration-workflow.md](references/collaboration-workflow.md) — 分支模型、Worktree 隔离、PR 门禁、发布与回滚
- [references/project-norms.md](references/project-norms.md) — 分域编号规范注册表（`VEECO-*`）
- [references/color-design-system.md](references/color-design-system.md) — 全站配色 Token 体系与输入聚焦规范
- [references/architecture-map.md](references/architecture-map.md) — 目录、核心模块、端口与常驻服务地图
- [references/verification-matrix.md](references/verification-matrix.md) — `scripts/verify.sh` 与分层验证/视觉自检清单
- [references/performance-playbook.md](references/performance-playbook.md) — 五层性能诊断、热路径预算与防回归基线
- [references/norm-governance.md](references/norm-governance.md) — 规范增删改机制、单一入口与防膨胀自检
