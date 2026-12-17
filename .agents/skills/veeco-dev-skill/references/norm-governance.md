# Veeco 规范演进与长期可控性机制

本机制用于在多人长期持续迭代中**安全地增补、修订、废止项目规范**，防止两类失控：
1. **规范失灵**：踩过的坑、协作约定散落在聊天或个人习惯中，后续迭代反复回归；
2. **规范膨胀与冲突**：到处复制粘贴规则，导致 `SKILL.md` 过长、文档互相打架、钩子与 CI 脱节。

---

## 1. 什么时候应该更新规范

| 触发信号 | 处理动作 |
| --- | --- |
| 确立新的协作流程、长期约束或默认工程门禁 | 立即分配新 ID 写入 [project-norms.md](project-norms.md)；同步更新权威文档（`AGENTS.md` / `docs/` / `collaboration-workflow.md`）并尽可能落地进 `scripts/verify.sh` |
| 出现一次真实踩坑、CI 拦截失败或线上回归，且同类问题可能复发 | 先修复根因并全仓排查同类项 -> 补 1 条自动化断言或 `scripts/verify.sh` 检查项 -> 在 [project-norms.md](project-norms.md) 登记防回归条目 -> 写入 `docs/产品工程记录.md` |
| 某条旧规范因产品演进或架构重构不再适用 | **不要静默删除或直接覆写矛盾内容**：将旧条目状态改为 `superseded`（标明新 ID）或 `deprecated`（标明原因与日期），同步清理过时指向 |
| 一次性临时实验、单页例外或未定稿想法 | 仅记在对应任务上下文或 `docs/产品工程记录.md`，**不得直接升级为全局规范**，待验证定型后再晋升 |

---

## 2. 新增 / 修订规范的 5 步标准动作

1. **定归属（单一真源）**：
   - UI/交互放 `docs/设计规范.md`，研发/自检放 `docs/研发规范.md`，协作/发版放 [collaboration-workflow.md](collaboration-workflow.md)，产品范围放 `产品与技术设计.md` / `docs/产品演进路线图.md`，全局红线放 `AGENTS.md`。
   - [project-norms.md](project-norms.md) 始终作为按 ID 索引的总注册表。
2. **赋唯一 ID**：
   - 使用 `VEECO-<DOMAIN>-<NNN>`（`PROD` / `UI` / `ENG` / `DESK` / `BROW` / `WEB` / `OPS` / `COLLAB` / `REL`），编号单调递增，永不复用已废止编号。
3. **写清可执行表述**：
   - 每条规范必须包含：**状态、适用范围、明确规则（必须/禁止 + 边界例外）、验证方式、权威出处**。
4. **绑定验证抓手**：
   - 每条可机检规范至少绑定 1 项可执行验证（单测、Playwright 断言、`scripts/verify.sh` 检查项或视觉自检点），并同步更新 [verification-matrix.md](verification-matrix.md)。
5. **保持主入口精简并同次提交**：
   - `SKILL.md` 控制在 ~120 行内，只放路由与不可违背硬不变量。
   - 规范变更随同一次任务的工程记录与 commit 一起提交 PR。

---

## 3. 跨工具自动发现与零副本漂移

- **唯一顶层 Skill 与源码目录**：`<repo_root>/.agents/skills/veeco-dev-skill/`（纳入 Git 版本控制）。所有细分场景规范均作为 `references/*.md`（非 `SKILL.md`）沉淀在其内部，由主入口 `SKILL.md` 场景路由表按需懒加载，避免多顶层 Skill 膨胀上下文。
- **仓内相对软链（随仓库拉取即生效，仅挂接单一入口）**：
  - `.claude/skills/veeco-dev-skill -> ../../.agents/skills/veeco-dev-skill`
  - `.codex/skills/veeco-dev-skill -> ../../.agents/skills/veeco-dev-skill`
  - `.gemini/skills/veeco-dev-skill -> ../../.agents/skills/veeco-dev-skill`
- **多工具引导入口**：根目录 `AGENTS.md`、`CLAUDE.md`、`.cursor/rules/veeco-dev.mdc`、`.github/copilot-instructions.md` 均统一路由至 `veeco-dev-skill` 与 `scripts/setup-dev.sh` / `scripts/verify.sh`。
- **历史收敛（由 `scripts/verify.sh` 强制守护）**：原 `veeco-dev-goal-skill` 已并入 `references/goal-self-iteration.md`，原 `veeco-skill` 及其冗余副本已移除；禁止在 `.agents/skills/` 或 `.claude/.codex/.gemini/skills/` 重新引入上述历史顶层条目。

---

## 4. 定期防膨胀自检（里程碑 / 大版本时执行）

1. 检查 [project-norms.md](project-norms.md) 中是否存在相互冲突或过时的 `active` 条目，及时合并或标记 `superseded`。
2. 抽查高频人工检查项，优先升级为 `scripts/verify.sh` 或自动化测试硬断言。
3. 核对 `SKILL.md` 与 [architecture-map.md](architecture-map.md) 中的目录、脚本名、端口与链接完全一致。
