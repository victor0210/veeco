# Veeco 规范演进与长期可控性机制

本机制用于在长期持续迭代中**安全地增补、修订、废止项目规范**，防止两类失控：
1. **规范失灵**：踩过的坑、定下的标准散落在历史聊天中，后续迭代反复回归；
2. **规范膨胀与冲突**：到处复制粘贴规则，导致 `SKILL.md` 过长、文档互相打架、代理执行失焦。

---

## 1. 什么时候应该更新规范

| 触发信号 | 处理动作 |
| --- | --- |
| 用户明确提出新的长期约束、项目规范或默认行为 | 立即分配新 ID 写入 [project-norms.md](project-norms.md)；若属全局红线同步补充至仓库权威文档（`AGENTS.md` / `docs/设计规范.md` / `docs/研发规范.md`） |
| 出现一次真实踩坑或视觉/线上回归，且同类问题可能复发 | 先修复根因并全仓排查同类项 -> 补 1 条自动化断言或检查步骤 -> 在 [project-norms.md](project-norms.md) 登记防回归条目 -> 写入 `docs/产品工程记录.md` |
| 某条旧规范因产品演进或架构重构不再适用 | **不要静默删除或直接覆写矛盾内容**：将旧条目状态改为 `superseded`（标明新 ID）或 `deprecated`（标明原因与日期），同步清理过时文档指向 |
| 一次性临时实验、单页例外或未定稿想法 | 仅记在对应任务上下文或 `docs/产品工程记录.md`，**不得直接升级为全局规范**，待验证定型后再晋升 |

---

## 2. 新增 / 修订规范的 5 步标准动作

1. **定归属（单一真源）**：
   - 先决定规则的权威落点：UI/交互放 `docs/设计规范.md`，研发/自检流程放 `docs/研发规范.md`，产品范围放 `产品与技术设计.md` / `docs/产品演进路线图.md`，全局红线放 `AGENTS.md`。
   - [project-norms.md](project-norms.md) 始终作为按 ID 索引的总注册表，提炼精炼条款并链接到权威文档。
2. **赋唯一 ID**：
   - 使用 `VEECO-<DOMAIN>-<NNN>`（`PROD` / `UI` / `ENG` / `DESK` / `BROW` / `WEB` / `OPS`），编号单调递增，永不复用已废止编号。
3. **写清可执行表述**：
   - 每条规范必须包含：**状态、适用范围、明确规则（必须/禁止 + 边界例外）、验证方式、权威出处**。
   - 拒绝空泛口号（如“代码要优雅”“界面要好看”），必须落到可核查的对象、阈值或路径。
4. **绑定验证抓手**：
   - 每条可机检的规范至少绑定 1 项可执行验证（单测、`ui_smoke` / 专项 Playwright 断言、静态检查或明确视觉自检项），并同步更新 [verification-matrix.md](verification-matrix.md)。
5. **保持主入口精简并同次提交**：
   - `SKILL.md` 保持精简路由定位（控制在 ~120 行内），只有新增**顶级不可违背硬不变量**或**全新分流类别**时才更新 `SKILL.md`。
   - 规范变更随同一次任务的工程记录与本地 Git commit 一起落盘。

---

## 3. 跨工具同步与防漂移

- **唯一源码目录**：`/Users/humengtao/Documents/ChatGPT/apliot/.agents/skills/veeco-skill/`（纳入 Veeco Git 仓库版本控制）。
- **全局发现链接**：通过软链接暴露给本机多 Agent 工具，禁止人工复制多份副本：
  - `~/.codex/skills/veeco-skill -> /Users/humengtao/Documents/ChatGPT/apliot/.agents/skills/veeco-skill`（同时被 Codex 与 Antigravity 全局 `skills.json` 自动加载）
  - `~/.claude/skills/veeco-skill -> /Users/humengtao/Documents/ChatGPT/apliot/.agents/skills/veeco-skill`
- 任何对规范的修改只改仓库内唯一源码目录，即刻对全部本地 Agent 生效且有完整 Git 历史可回溯。

---

## 4. 定期防膨胀自检（里程碑 / 大版本时执行）

1. 检查 [project-norms.md](project-norms.md) 中是否存在相互冲突或已过时的 `active` 条目，及时合并或标记 `superseded`。
2. 抽查高频违规点是否已从“人工口头检查”升级为“自动化测试硬断言”。
3. 核对 `SKILL.md` 与 [architecture-map.md](architecture-map.md) 中的目录、脚本名、端口与权威文档路径是否与当前代码仓一致。
