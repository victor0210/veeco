# Veeco 多人协作开发标准规范与稳定性流程

本指南定义多人（及多 AI Agent 并行）协作开发 **Veeco** 时的强制工程标准，确保 `master` 分支随时可发布、接口/数据库演进不破坏线上用户与移动端客户端，并让任何新拉取代码的开发者开箱即守规。

---

## 1. 拉仓即生效（Zero-Friction Onboarding）

新开发者或 AI Agent 克隆仓库后，首件事执行：

```bash
bash scripts/setup-dev.sh
# 或
make setup
```

`setup-dev.sh` 自动完成以下动作（幂等可重复执行；此外在源码目录首次启动 `python3 app.py serve` 或执行 `desktop/electron` `npm install` `prepare` 时也会自动检测并补绑）：
1. 将仓库 Git 钩子目录配置为 `.githooks/`（`git config core.hooksPath .githooks`），使 `pre-commit`、`commit-msg`、`pre-push` 立即生效（可通过 `APLIOT_DISABLE_AUTO_HOOKS=1` 跳过自动绑定）。
2. 检查 `python3`（3.11+）、`node`（20+）运行环境与协作者本人的 `git config user.name` / `user.email`（缺失时友好提醒，绝不写入任何硬编码个人作者）。
3. 核对 `.agents/skills/veeco-dev-skill/SKILL.md` 及 `.claude/skills/veeco-dev-skill`、`.codex/skills/veeco-dev-skill`、`.gemini/skills/veeco-dev-skill` 相对软链、`.cursor/rules/veeco-dev.mdc`、`CLAUDE.md`、`AGENTS.md` 就绪状态，确保所有主流 AI 编码工具自动注入同一套规范。

---

## 2. 分支模型与多 Agent Worktree 隔离（`VEECO-COLLAB-001`）

### 2.1 简化 Trunk-Based + 紧急热修双轨分支模型

| 分支类型 | 命名正则 / 规范 | 生命周期 | 切出基准 | 合入去向与合并方式 |
| --- | --- | --- | --- | --- |
| **受保护主干** | `master` | 永久 | — | 仅接受发版前人工审查合入或 PR 合入；永远可编译、全测试通过、可发布；本地 `pre-commit` / `pre-push` 默认拦截直改与直推 |
| **PC 统一本地集测** | `dev/pc` | 本地长期 | `master` | 纯本地 PC 端（Web/后端/Electron）统一开发与真实数据联测分支；主仓日常运行于此分支；`pre-push` 默认拦截误推远端（仅 `VEECO_ALLOW_DEV_PUSH=1` 放行备份）；发版前由用户手动审查合入 `master` |
| **日常功能 / 修复** | `<type>/<scope>-<slug>`（`feat`/`fix`/`ui`/`perf`/`refactor`/`test`/`docs`/`chore`/`ci`） | 1–3 天 | 按 `VEECO-COLLAB-005` 选择 | 本地可通过 `make wt-land` 汇入 `dev/pc` 联测（保留 Worktree）；正式合入 `master` 走 **Squash and merge** |
| **发版稳定（可选）** | `release/vX.Y.Z` | 1–2 天 | `origin/master` | 仅收发版前 Bugfix、`bump-version`、`CHANGELOG`；**Merge commit** 回合 `master` 后打 Tag |
| **线上紧急热修** | `hotfix/vX.Y.Z-<slug>` | 数小时 | 线上故障 Tag（如 `v0.1.2`） | 验证后打补丁 Tag（`v0.1.3`），发布后开 PR **Merge commit** 回合 `master` |

> 分支命名正则（`.githooks/pre-push` 自动校验）：`^(feat|fix|ui|perf|refactor|test|docs|chore|ci|release|hotfix)/[a-z0-9][a-z0-9._/-]*$`。

### 2.2 持久化 Git Worktree 脚手架与并行运行时隔离（每次新改动必守）

**选择开发目标（`VEECO-COLLAB-005`）**

1. 用户明确指定的分支或版本优先，包括明确指定的旧版本或 `dev/pc`。保护分支限制始终有效。仅预填的项目目录、当前检出分支、`VERSION` 文件和桌面服务路径均不代表用户指定。
2. 未指定时运行 `bash scripts/wt.sh default-base`。从本地分支和已有的 `origin` 远端跟踪分支中严格匹配 `feat/veeco-vX.Y.Z`，按主、次、补丁版本的整数值取最大值，同版本优先本地。例如 `0.10.0` 高于 `0.9.9`。忽略标签、预发布后缀和普通功能分支。无匹配时依次回退到 `dev/pc`、`origin/master`、`master` 作为隔离开发基线。
3. 开工时确定目标，记录 `git worktree list` 和目标目录的 `git status -sb`。单线任务复用目标版本 Worktree。目标已有本地分支但没有 Worktree 时，用 `make wt-new BRANCH=<目标分支>` 挂载。只有远端跟踪分支时，先在独立目录建立对应本地跟踪分支。并行或存在改动冲突时，以选定目标为 `BASE` 新建独立 Worktree，交付目标保持不变。不得覆盖他人改动或擅自合并、切换常驻服务。
4. 需要在桌面验收时，核实实际服务路径和返回的资源。若运行版本与目标不同，在交付中说明差异。

**创建和维护隔离 Worktree**

1. **新建隔离 Worktree**：
   ```bash
   make wt-new BRANCH=feat/<scope>-<slug>
   # 等价于 bash scripts/wt.sh new feat/<scope>-<slug>
   ```
   `wt-new` 创建新分支时优先使用显式 `BASE`，否则在尝试更新远端引用后按上述规则选基线。已有分支复用原提交。默认持久化目录为 `../veeco-worktrees/<branch-slug>`，可用 `VEECO_WT_ROOT` 覆写。
2. **多 Worktree 并行运行时与浏览器池隔离**：
   非主仓调试必须避开默认 `8765`/`8766`、`.runtime/` 与默认浏览器池端口（`9300–9304`），直接运行 `make wt-env` 给出的隔离命令（注入 `APLIOT_BROWSER_PORT_OFFSET`、独立 `--port` 与 `../veeco-worktrees/.data/<slug>`）：
   ```bash
   make wt-env
   # 示例输出：
   APLIOT_DISABLE_LAN=1 APLIOT_DISABLE_RELAY=1 APLIOT_DISABLE_REMOTE_ACCESS=1 APLIOT_DISABLE_UPDATE_CHECK=1 \
   APLIOT_BROWSER_PORT_OFFSET=100 \
     python3 app.py serve --port 8772 --data ../veeco-worktrees/.data/feat-ui-picker-fix
   ```
3. **汇入本地 `dev/pc`、巡检与按需清理**：
   ```bash
   make wt-land BRANCH=ui/artifact-thumb-lightbox   # 合并到主仓本地 dev/pc（默认保留原 Worktree 不删除）
   make wt-list                                     # 查看所有 Worktree 的脏净、领先/落后、merged / in-dev/pc 状态
   make wt-clean                                    # 默认 dry-run 预览已合入 master 的可清理项（不删 dev/pc 及仅合入 dev/pc 的 Worktree）
   make wt-clean APPLY=1                            # 仅在需要时显式清理干净且已合入 master 的 Worktree（绝不强删未合入分支）
   ```
4. **防误覆盖与热点源码协调**：
   - 禁止在未确认归属时执行 `git checkout -- .`、`git reset --hard` 或全量 `git add -A`。
   - 涉及高频冲突源码（`workbench/store.py`、`workbench/server.py`、`static/views.js`、`static/app.js`、`static/app.css`）的跨层需求，按「Schema/后端契约（向后兼容） -> 前端消费」拆分为小 PR，尽量 24 小时内评审合入。
   - **零冲突工程日志**：严禁向只读归档 `docs/engineering-logs/archive-2026-11-12.md` 追加内容；每个 PR 的关键取舍与踩坑在 `docs/engineering-logs/YYYY-MM/YYYYMMDD-<slug>.md` 新建独立碎片文件。

### 2.3 PC 端统一本地开发测试分支（`dev/pc`）与发版手工回合

为兼顾「用本机真实 `.runtime/` 会话与 Electron 桌面端一体化狗粮测试」与「`master` 始终洁净可发布」，PC 端引入纯本地集测分支 `dev/pc`：

1. **主仓常驻 `dev/pc`**：本地主目录可常驻 `dev/pc` 运行 `python3 app.py serve`（`127.0.0.1:8765`）与 `Veeco.app`，所有已通过 `verify.sh --ci` 的 PC 端改动汇入 `dev/pc` 后即可在同一窗口用真实历史数据叠加验证。
2. **双模式开发**：
   - **多 Agent / 并行任务**：从已选目标隔离开发。仅在授权进行 PC 集测合入时使用 `make wt-land BRANCH=<branch>`。
   - **单线指定统一开发**：当用户明确指定「统一在本地 `dev/pc` 开发」时，允许直接在主仓 `dev/pc` 上开展单线开发与小步实名 Conventional Commit（`.githooks/pre-commit` 已放行 `dev/pc`，继续严拦截 `master`/`main`）。
3. **真实库安全护栏**：主仓跑 `dev/pc` 时直接读写生产 `.runtime/workbench.sqlite3`，任何改动都必须严守 `VEECO-COLLAB-003`（SQLite 仅增量向后兼容迁移），保证随时切回 `master` 无损启动。
4. **纯本地与手工发版回合**：`.githooks/pre-push` 默认拦截推送 `dev/pc` 到远端（防止未整理测试历史污染远端；确需远端备份时使用 `VEECO_ALLOW_DEV_PUSH=1` 显式放行）。准备发版时由用户通过 `git log master..dev/pc` 审查待发清单（不想要的单点改动直接 `git revert`），再手动合入 `master`、执行 `make release-check` 并打 Tag 发布。

---

## 3. 提交规范、实名身份与 PR 粒度（`VEECO-COLLAB-004`）

### 3.1 Conventional Commits 格式（`.githooks/commit-msg` 与 CI `pr-title` 自动拦截）
```text
<type>(<scope>): <imperative summary>
```
允许的 `<type>`：`feat`、`fix`、`ui`、`perf`、`refactor`、`test`、`docs`、`chore`、`ci`、`release`、`build`、`revert`。
允许可选破坏性标记 `feat(api)!: ...`（需说明迁移路径与兼容窗口）。

### 3.2 多协作者实名提交与逐改小步提交
- **严禁伪造或硬编码他人作者身份**：所有提交必须使用协作者本人的 `git config user.name` 与 `user.email`；AI 代理不得冒用或覆写他人作者信息，必要时在 commit body 附加标准 `Co-authored-by:` trailer。
- **每次有意义的修改都记录一次原子 Commit**：在独立 worktree 分支中每完成一个自洽的模块变更、缺陷修复、UI 精修或测试补齐，立即记录 1 个可独立回溯的 commit（默认不主动 `git push`）。
- **小步 PR 粒度**：单次 PR 建议控制在 **400 行有效代码变更以内**（CI `pr-governance` 超过 400 行自动输出拆分提醒）。

---

## 4. 稳定性防护与变更风险分级（`L0–L3`）

提 PR 时必须在 PR 模板中勾选本次最高风险级别（CI `pr-governance` 强制校验）：

| 级别 | 涉及范围 | 审批门槛与响应 SLA | 强制稳定性门禁 |
| --- | --- | --- | --- |
| **L0 · 文档与静态文本** | `README*`、`docs/`、`docs/engineering-logs/`、`.agents/skills/`、`CHANGELOG.md` | 1 人快速审批（`< 4h`） | 脱敏与个人路径扫描、Markdown 相对链接与 Skill 软链检查、`website/assets/` 零改动 |
| **L1 · 独立模块与测试** | 新增独立后端模块、独立前端脚本、单元测试、E2E 用例、非发版脚本 | 1 位模块维护者（`< 1 工作日`） | `bash scripts/verify.sh --ci` 全绿 |
| **L2 · 共享核心与跨端契约** | `workbench/{store,server,agents,agent_core}.py`、`static/`、`desktop/`、`macos/`、`ios/`、`android/`、`relay/`、`extensions/` | 对应域 `CODEOWNER` 审批（`< 1 工作日`） | **L1 全部 +** SQLite 增量迁移、API 向后兼容、三端静态白名单同步、Playwright UI + 亮/暗/`390×844` 真图复核 |
| **L3 · 安全边界、浏览器池、CI 与发版** | `browser_pool.py`、`lan_tls.py`、`app_update.py`、`relay_push.py`、`remote_access.py`、`cf_tunnel.py`、`.github/`、`.githooks/`、`VERSION` | **双人审批**（域 Owner + 核心维护者；2 人以下团队须核心维护者审查并留档自检清单，`< 24h`） | **L2 全部 +** `pr-governance` 强制校验勾选 `L3` + 隔离沙盒/实机实测证据 + 回滚预案 |

### 核心稳定性红线（`VEECO-COLLAB-003`）
1. **SQLite 增量演进（Additive-Only）**：禁止在未做双写与兼容读取前直接删除或重命名列；新增表或字段必须使用 `CREATE TABLE IF NOT EXISTS` / `ALTER TABLE ... ADD COLUMN` 并提供安全默认值。
2. **三端静态白名单同步**：只要在 `static/index.html` 新增顶层 `.js` / `.css` 引用，必须同步加入 `workbench/server.py`、`remote_access.py`、`cf_tunnel.py` 三处白名单（`scripts/verify.sh` 自动拦截遗漏）。
3. **浏览器与服务隔离**：测试严禁触碰 `.runtime/` 或用户个人 Chrome；多 Worktree 使用 `APLIOT_BROWSER_PORT_OFFSET` 隔离 CDP 端口；单元测试固定 `APLIOT_DISABLE_REMOTE_ACCESS=1` / `APLIOT_DISABLE_UPDATE_CHECK=1`。
4. **分层单源版本号**：桌面核心组以根目录 `VERSION` 为唯一真源（`scripts/bump-version.py` 同步）；iOS/Android/Chrome 扩展独立按商店节奏演进，后端保持至少最近 2 个次版本 API 兼容窗口；大版本全端对齐可使用 `scripts/bump-version.py <ver> --sync-all`（绝不覆写单调递增的商店构建号）。

---

## 5. 本地钩子 vs 云端 CI 双重防线（`VEECO-COLLAB-002`）

| 阶段 | 触发时机 | 执行命令 | 拦截内容 |
| --- | --- | --- | --- |
| `pre-commit` | 每次 `git commit` | 禁主干提交 + `scripts/verify.sh --staged` | 拦截直接提交 `master`/`main`（仅 `VEECO_ALLOW_MASTER_COMMIT=1` 应急放行）、禁止文件/密钥/个人路径、暂存 `.py`/`.js`/`.mjs` 语法、diff 内联 `style=` / `data:` / `blob:` / 裸 `<select>`、版本与白名单一致性 |
| `commit-msg` | 每次 `git commit` | `.githooks/commit-msg` | 强制 Conventional Commits 格式 |
| `pre-push` | 每次 `git push` | 禁推主干 + 禁误推本地 `dev/pc` + 分支名校验 + `scripts/verify.sh --quick` | 拦截直推 `master`/`main`（仅 `VEECO_ALLOW_MASTER_PUSH=1` 应急放行）、拦截误推纯本地 `dev/pc`（仅 `VEECO_ALLOW_DEV_PUSH=1` 备份放行）、分支名正则校验、全仓递归 Python 语法 + 前端/Electron/扩展/云中继 JS/MJS 语法 + 全仓卫生/白名单/Skill 软链 + `weekly_preview.test.cjs` & `relay.test.mjs` |
| GitHub Actions `CI` | `push` & `pull_request` | `concurrency` + `verify` + `pr-title` + `pr-governance` | 上述全部 + diff 级 CSP/裸 `<select>` 检查 + 全量 Python `unittest` + PR 标题格式 + PR `L0–L3` 风险分级与高危路径护栏 |

> 严禁常规开发中使用 `--no-verify` 绕过本地钩子；所有钩子均保留显式应急环境变量用于紧急 `git revert` 或维护者发布。

---

## 6. Code Review、合入与故障回滚

### 6.1 `CODEOWNERS` 两阶段演进与审查要点
- **阶段 A（当前个人仓库 / 2–4 人协作者）**：`.github/CODEOWNERS` 已按核心后端、前端 UI、多端客户端与安全/发版四大域补全规则，按域绑定具体维护者账号（避免在个人仓库提前填写未创建的组织 Team slug 导致审批静默失效）。
- **阶段 B（迁移至 GitHub Organization / 5+ 人团队）**：将各域账号一键替换为组织 Teams（如 `@veeco-org/core`、`@veeco-org/ui`、`@veeco-org/clients`、`@veeco-org/security`）。
- **审查重点**：红线不变量（人工按钮确认、组织线隔离、CSP、零裸 `<select>`、脱敏）、事务外 I/O 与 `os.pread`、明确区分「离线/合成回归」与「真机/常驻服务实测」。

### 6.2 合入策略与紧急回滚
- 日常功能/修复 PR 统一 **Squash and merge** + 合并后自动删分支；`release/*` / `hotfix/*` 回合 `master` 使用 **Merge commit** 保留里程碑。
- 一旦 `master` 变红或线上回归：
  1. **15 分钟内优先 `git revert <commit>` 开快审 PR 恢复 `master` 绿灯**，严禁强推公共分支历史；
  2. 在独立 Worktree 复现问题并补 1 条自动化回归测试；
  3. 合入后将根因与防回归措施写入 `docs/engineering-logs/YYYY-MM/YYYYMMDD-<slug>.md` 及 `references/project-norms.md`。

---

## 7. 发版、灰度预发布与热修复流程（`VEECO-REL-001`）

1. **版本递增**：运行 `python3 scripts/bump-version.py X.Y.Z`（或大版本全端对齐加 `--sync-all`；预发布使用 `X.Y.Z-rc.1` / `-beta.1`）。
2. **更新日志**：在 `CHANGELOG.md` 顶部补充对应 `## [vX.Y.Z] - YYYY-MM-DD` 中英双语段落。
3. **统一发版前自检**：
   ```bash
   make release-check TAG=vX.Y.Z
   bash scripts/verify.sh --ci
   ```
   `scripts/release-prepare.py check` 会校验 `VERSION`、`package.json`、`Info.plist`、`CHANGELOG.md` 当期段落存在性以及工作区干净与分支合规。
4. **打 Tag 自动发布（`.github/workflows/release.yml`）**：
   ```bash
   git tag -a vX.Y.Z -m "Release vX.Y.Z"
   git push origin vX.Y.Z
   ```
   - **Tag 血缘校验**：正式版 `vX.Y.Z` 强制校验 commit 位于 `origin/master` 祖先链（热修需位于 `origin/hotfix/*` 或通过 `workflow_dispatch` 显式勾选 `allow_hotfix=true`），杜绝脏分支误发版。
   - **单期 Changelog 注入**：通过 `scripts/release-prepare.py extract-notes --tag "$TAG" --strict` 仅注入当前版本段落，不再灌入全文历史。
   - **Pre-release / RC 通道隔离**：含预发布后缀（`-alpha`/`-beta`/`-rc`）的 Tag 自动打 `--prerelease` 标记并生成 `prerelease.json`，绝不覆盖正式通道 `/releases/latest/download/latest.json`。

---

## 8. 仓库管理员 GitHub 分支保护推荐配置

请在 GitHub 仓库 `Settings -> Rules -> Rulesets`（或 `Branches`）对 `master` 开启：
- **合并按钮**：允许 `Squash merging`（默认）与 `Merge commits`（用于 `release/*` / `hotfix/*`），关闭 `Rebase merging`；开启 `Automatically delete head branches`。
- **Require a pull request before merging**：至少 1 个 Approval（团队 `>= 4` 人后对 `L3` 路径可追加 Ruleset 升至 2 个），勾选 `Dismiss stale pull request approvals`、`Require review from Code Owners`、`Require conversation resolution before merging`。
- **Require status checks to pass before merging**：勾选 `Require branches to be up to date`，必选检查：`verify`、`pr-title`、`pr-governance`。
- **Allow force pushes**：关闭（Disabled）；**Allow deletions**：关闭（Disabled）；日均并发 PR > 5 时开启 **Merge Queue**。
