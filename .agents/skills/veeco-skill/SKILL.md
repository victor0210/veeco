---
name: veeco-skill
description: >-
  Veeco（仓库目录 apliot）的长期迭代总控与项目规范 Skill。处理任何涉及 Veeco 工作台、
  后端服务、Style D 前端与像素办公室、Electron/macOS/Linux 桌面端、隔离浏览器池与扩展、
  官网 website/、全流程体验 Review 与并行沙盒走查、发版验收，或新增/修订/巡检 Veeco 项目规范与防回归规则的任务时激活。
---

# Veeco 项目规范与长期迭代总控（`veeco-skill`）

本 Skill 是 Veeco（代码仓 `/Users/humengtao/Documents/ChatGPT/apliot`）面向长期持续迭代的**可控性总入口**：开工前定位现行规范与模块边界，开发中守住硬不变量，收尾时按改动类型跑齐验证、视觉自检、工程留档与规范回填。

> 权威文档遵循单一真源原则：本 Skill 负责路由、总控与规范索引，不复制大段正文；具体细则以仓库内权威文档为准。

## 1. 权威文档与优先级

冲突时按以下顺序裁决（高优先级覆盖低优先级）：

1. **当前会话中用户的显式指令**（例如明确说明「改了我来 review」「暂不提交」）
2. **[AGENTS.md](../../../AGENTS.md)**（仓库级硬红线与默认交付/提交规则）
3. **领域权威规范**：
   - UI / 交互基线：[docs/设计规范.md](../../../docs/设计规范.md)
   - 研发、自检与 Review 闭环：[docs/研发规范.md](../../../docs/研发规范.md)
   - 产品定位与业务边界：[产品与技术设计.md](../../../产品与技术设计.md)
   - 演进路线与取舍：[docs/产品演进路线图.md](../../../docs/产品演进路线图.md)
   - 双向学习策略：[docs/双向学习.md](../../../docs/双向学习.md)
4. **本 Skill 规范注册表**：[references/project-norms.md](references/project-norms.md)（按 ID 持续沉淀的可审计规范条目）
5. **历史工程事实与踩坑证据**：[docs/产品工程记录.md](../../../docs/产品工程记录.md)

## 2. 不可违背的硬不变量

1. **人工确认与幂等**：任何新任务录入须由用户手动点击确认；重复确认幂等，旧 `revision` 或失效执行者不得覆盖新状态。
2. **组织线默认隔离**：任务、附件、知识源、浏览器配置与账号凭证按组织线隔离；跨线引用仅限用户显式指定且不扩大权限。
3. **全站零裸 `<select>` 与严格 CSP**：用户可达视图统一使用 `richPicker()` + `#apPopover`；禁止内联 `style="..."` 及 `data:` / `blob:` URL。
4. **安全与隐私边界**：绝不提交或回显真实 API Key、配对码、会话 Token、私有群正文及 `.runtime/` 运行数据库。
5. **同类项全仓巡检**：修复用户指出的规范违规时，同步排查全仓同类入口一并治理。
6. **先验收再交付**：除用户明确要求跳过外，必须完成对应语法/单测/E2E/真图视觉自检，并在汇报中明确区分**离线/合成回归**与**真机实测结果**。
7. **默认本地单提交**：验收通过后默认以本地作者 `victor0210 <305945915@qq.com>` 生成 1 个干净的本地 Git commit（仅暂存本次任务文件，严禁夹带 `.runtime/` 或无关改动；未经要求不 `git push`）。

## 3. 按改动类型分流

| 改动类型 | 开工必读 | 核心约束与验证入口 |
| --- | --- | --- |
| 前端 UI / 像素办公室 / 弹窗 / 移动端 | [docs/设计规范.md](../../../docs/设计规范.md)、[references/project-norms.md](references/project-norms.md)（`VEECO-UI-*`） | `richPicker` + `#apPopover`、内容/输入区对齐 `<= 1.5px`、暗/亮/390px 窄屏真图自检 |
| Python 后端 / SQLite / Worker / 调度 | [docs/研发规范.md](../../../docs/研发规范.md)、[references/architecture-map.md](references/architecture-map.md) | `revision` 幂等、独立定时器、子进程流 `os.pread`、全量 `unittest` + 常驻服务 `/health` + `PRAGMA integrity_check` |
| Electron / macOS / Linux 桌面端 | [references/project-norms.md](references/project-norms.md)（`VEECO-DESK-*`）、[references/verification-matrix.md](references/verification-matrix.md) | 品牌名与图标统一 `Veeco`、macOS 增量打包 `Veeco.app`、CDP `9304` 与刘海桌宠防重 |
| 隔离 Chrome 池 / MV3 扩展 / 远程控屏 | [docs/产品演进路线图.md](../../../docs/产品演进路线图.md)、[references/project-norms.md](references/project-norms.md)（`VEECO-BROW-*`） | 默认隔离池 `9301-9304` 不可松动、单页扩展显式授权且完结收回、降帧控屏空闲断流 |
| 官网 `website/` | [references/project-norms.md](references/project-norms.md)（`VEECO-WEB-*`） | `website/assets/` 套件严禁直接修改，定制代码收口至 `website/veeco/`，多断点校验 |
| 三引擎 Computer-Use / 本机操控 | `local-computer-use`、`apliot-local-autonomy` | 默认走 `cua-driver`；尊重 macOS TCC / 登录 / CAPTCHA / 支付边界 |
| 全流程体验 Review / 并行沙盒走查 | [references/verification-matrix.md](references/verification-matrix.md)、[docs/设计规范.md](../../../docs/设计规范.md) | 默认走 `tests/flow_review_parallel.py`（`run --workers 6` 产出 `report.md` / `ai_review_brief.md` + 分支截图；`serve` 并行拉起 6 隔离沙盒与 `manifest.json`），绝不碰 `.runtime/` |
| 新增、修订或废止项目规范 | [references/norm-governance.md](references/norm-governance.md) | 分配稳定规范 ID、绑定至少 1 条可执行检查、同步相关文档与记录 |

## 4. 标准迭代闭环

1. **开工预检**：确认任务范围、受影响模块（查 [references/architecture-map.md](references/architecture-map.md)）与适用规范 ID（查 [references/project-norms.md](references/project-norms.md)）。
2. **受控实现**：严守硬不变量与模块边界，避免无授权扩散改动；顺手治理同源同类缺陷。
3. **分层验证与自检**：按 [references/verification-matrix.md](references/verification-matrix.md) 跑齐静态检查、单测、E2E、真图 `read_file` 视觉复核与本机常驻服务核对。
4. **规范与工程沉淀**：
   - 将关键取舍、真实踩坑、恢复办法与验证证据追加至 [docs/产品工程记录.md](../../../docs/产品工程记录.md)。
   - 若本次任务确立了新的长期默认规则、踩坑护栏或废止了旧约束，按 [references/norm-governance.md](references/norm-governance.md) 在同一次变更内更新 [references/project-norms.md](references/project-norms.md)（及对应权威文档/测试断言）。
5. **本地提交**：核对 `git status` / `git diff` 干净无污染后执行 1 次任务粒度本地 `git commit`。

## 5. 参考索引

- [references/project-norms.md](references/project-norms.md) — 分域编号的项目规范注册表（后续持续增量沉淀的主清单）
- [references/norm-governance.md](references/norm-governance.md) — 规范新增、修订、废止、防膨胀与同步维护机制
- [references/architecture-map.md](references/architecture-map.md) — 仓库目录、核心模块、端口与常驻服务地图
- [references/verification-matrix.md](references/verification-matrix.md) — 按改动类型分类的验证命令、视觉自检与交付核对清单
