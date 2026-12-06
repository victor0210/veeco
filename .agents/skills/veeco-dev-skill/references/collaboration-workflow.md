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
2. 检查 `python3`（3.11+）与 `node`（20+）运行环境。
3. 核对 `.agents/skills/veeco-dev-skill/SKILL.md` 及 `.claude/skills/veeco-dev-skill`、`.codex/skills/veeco-dev-skill`、`.gemini/skills/veeco-dev-skill` 相对软链、`.cursor/rules/veeco-dev.mdc`、`CLAUDE.md`、`AGENTS.md` 就绪状态，确保所有主流 AI 编码工具自动注入同一套规范。

---

## 2. 分支模型与多 Agent Worktree 隔离（`VEECO-COLLAB-001`）

### 2.1 分支约定
- **`master`**：唯一长期受保护主干，**永远保持可编译、全测试通过、可打 Tag 发布**。禁止未通过 `scripts/verify.sh` 的提交直接推入 `master`。
- **开发分支命名**：`<type>/<scope>-<short-slug>`，例如：
  - `feat/update-mirror-probe`
  - `fix/views-syntax-guard`
  - `ui/office-skin-drawer`
  - `docs/readme-hero-refresh`
  - `release/v0.1.0`

### 2.2 默认独立 Git Worktree 隔离规则（每次新改动必守）
无论是单人开发、多人协作，还是多个 AI Agent（如 Codex + Claude Code + Antigravity）同时推进任务，**默认每次新改动都单独在独立 `git worktree` 中完成**：
1. **每次新改动单独开 Worktree**：开工前先拉齐主干，从 `origin/master`（或最新干净 `master`）新建独立目录与功能分支，严禁直接在主工作目录 `master` 上修改业务代码或共用脏目录混写文件：
   ```bash
   git fetch origin
   git worktree add -b feat/<scope>-<slug> /tmp/veeco-<slug> origin/master
   cd /tmp/veeco-<slug>
   ```
2. **开发完结及时合入并清理 Worktree**：验收通过并合并进 `master` 后，执行 `git worktree remove /tmp/veeco-<slug>` 与 `git branch -d feat/<scope>-<slug>` 回收临时目录，保持主工作目录常年 `clean`。
3. **禁止在未确认归属时执行 `git checkout -- .` / `git reset --hard` / 全量 `git add -A`**：避免覆盖或夹带并行任务的在途修改。
4. **同文件高频冲突区提前协调**：涉及 `workbench/store.py`、`workbench/server.py`、`static/views.js`、`static/app.js`、`static/app.css` 的大改动应拆小提交/小 PR 并尽量在 24 小时内完成评审合入。

---

## 3. 提交规范与 PR 粒度（`VEECO-COLLAB-004`）

### 3.1 Conventional Commits 格式（`.githooks/commit-msg` 自动拦截）
```text
<type>(<scope>): <imperative summary>
```
允许的 `<type>`：`feat`、`fix`、`ui`、`perf`、`refactor`、`test`、`docs`、`chore`、`ci`、`release`、`build`、`revert`。
允许可选破坏性标记 `feat(api)!: ...`（自动升级提示同步要求）。

示例：
- `feat(update): add mirror speed probe and SHA-256 download verifier`
- `fix(ui): repair mcpServerForm ternary closing branch in views.js`
- `chore(collab): wire veeco-dev-skill pre-commit hygiene gate`

### 3.2 逐改小步提交与快速回溯原则
- **每次有意义的修改都记录一次 Commit**：在独立 worktree 分支开发中，每完成一个自洽的模块变更、缺陷修复、UI 精修或测试补齐，立即记录 1 个原子 Conventional Commit（保持每个 commit 语法合法、可独立回溯），避免多轮改动滚成巨型脏工作区；一旦需要回退某步改动，可直接 `git revert <sha>` 或 `git reset` 精确还原。
- **小步 PR 粒度**：单次 PR 建议控制在 **400 行有效代码变更以内**（自动生成快照/文档/测试数据除外）。
- 跨越「数据库迁移 + 后端接口 + 前端多端 UI」的大需求建议按 **Schema/后端契约（向后兼容） -> 前端/桌面端消费 -> 清理旧路径** 拆分为多个可独立回滚的小 commit / 小 PR。

---

## 4. 稳定性防护与变更风险分级（`L0–L3`）

提 PR 时必须在 PR 描述中标明本次最高风险级别并执行对应门禁：

| 级别 | 涉及范围 | 强制稳定性门禁 |
| --- | --- | --- |
| **L0 · 文档与静态资源** | `README*`、`docs/`、`.agents/skills/`、`CHANGELOG.md` | 脱敏与个人路径扫描、Markdown 相对链接检查、`website/assets/` 零改动 |
| **L1 · 独立模块与测试** | 新增独立后端模块、独立前端脚本、单元测试、E2E 用例 | `bash scripts/verify.sh --ci` 全绿 |
| **L2 · 共享核心与跨端契约** | `workbench/{store,server,agents,agent_core}.py`、`static/{views,app,app.css,index.html}`、`remote_access.py`、`cf_tunnel.py`、`desktop/electron/`、`ios/`、`android/` | **L1 全部 +** SQLite 仅增量迁移、API 向后兼容旧客户端、三端静态白名单同步检查、Playwright UI + 亮/暗/`390×844` 真图视觉自检 |
| **L3 · 安全边界、浏览器池与发版** | 鉴权/配对/`lan_tls.py`/`browser_pool.py`/`relay_push.py`/`app_update.py`、`.github/workflows/`、`VERSION` | **L2 全部 +** `CODEOWNERS` 核心维护者审批 + 隔离沙盒/端到端实测证据 + 回滚预案 |

### 核心稳定性红线（`VEECO-COLLAB-003`）
1. **SQLite 增量演进（Additive-Only）**：禁止在未做双写与兼容读取前直接删除或重命名列；新增表或字段必须使用 `CREATE TABLE IF NOT EXISTS` / `ALTER TABLE ... ADD COLUMN` 并在读取端提供安全默认值，兼容跨版本回退。
2. **三端静态白名单同步**：只要在 `static/index.html` 新增顶层 `.js` / `.css` 引用，必须同步加入：
   - `workbench/server.py` 静态路由白名单
   - `remote_access.py` Tailscale 私网白名单
   - `cf_tunnel.py` Cloudflare Tunnel 白名单
   （`scripts/verify.sh` 会自动拦截遗漏！）
3. **浏览器与服务隔离**：测试严禁触碰 `.runtime/` 或用户个人 Chrome；使用临时目录与 `APLIOT_DISABLE_REMOTE_ACCESS=1` / `APLIOT_DISABLE_UPDATE_CHECK=1` 保障单元测试零外网副作用。
4. **单源版本号**：所有发版版本号以根目录 `VERSION` 为唯一真源，禁止手工散改 `package.json` / `Info.plist`。

---

## 5. 本地钩子 vs 云端 CI 双重防线（`VEECO-COLLAB-002`）

| 阶段 | 触发时机 | 执行命令 | 拦截内容 |
| --- | --- | --- | --- |
| `pre-commit` | 每次 `git commit` | `bash scripts/verify.sh --staged` | `.runtime/`、`*.sqlite3`、`xcuserdata`、`website/assets/` 改动、真实 Key/Token、本机 `/Users/<non-demo>/` 路径、暂存区 `.py`/`.js` 语法错误、CSP 内联样式与新增裸 `<select>`、版本号不一致 |
| `commit-msg` | 每次 `git commit` | `.githooks/commit-msg` | 强制 Conventional Commits 规范格式 |
| `pre-push` | 每次 `git push` | `bash scripts/verify.sh --quick` | 全量 Python/JS 语法 + 全仓卫生与白名单同步 + `veeco-dev-skill` 完整性 + Node 单测 |
| GitHub Actions `CI` | `push` & `pull_request` | `bash scripts/verify.sh --ci` + PR 标题格式校验 | 上述全部 + 全量 `unittest discover` |

> 严禁常规开发中使用 `--no-verify` 绕过本地钩子；若仅因临时环境缺失跳过，必须在 PR 中如实说明并等待 CI 全绿。

---

## 6. Code Review、合入与故障回滚

### 6.1 审查要点
1. **红线审查**：人工确认门控、组织线隔离、CSP 合规、零裸 `<select>`、零密钥/个人路径泄露。
2. **并发与事务**：网络/子进程/文件锁严禁放进 `with store.tx():`；流读取使用 `os.pread`。
3. **验证证据**：PR 必须区分「离线单测 / Playwright 模拟回归」与「真机 / 常驻服务实测」。

### 6.2 合入与紧急回滚
- GitHub PR 默认采用 **Squash and merge**（PR 标题符合 Conventional Commits），保持 `master` 提交历史线性清晰；`release/*` 或多人长链路分支可用 Merge Commit 保留里程碑。
- 一旦 `master` 出现 CI 失败或线上回归：
  1. **15 分钟内优先 `git revert <commit>` 恢复 `master` 绿色**，严禁在已推送公共分支上 `git push --force`；
  2. 在独立修复分支复现问题并补 1 条自动化回归测试；
  3. 修复合并后，将根因与防回归条款补入 `references/project-norms.md` 与 `docs/产品工程记录.md`。

---

## 7. 发版与热修复流程（`VEECO-REL-001`）

1. **版本递增**：运行 `python3 scripts/bump-version.py X.Y.Z`（同步 `VERSION`、`desktop/electron/package.json`、`macos/ApliotApp/Info.plist`）。
2. **更新日志**：在 `CHANGELOG.md` 补充中英双语变更摘要与升级说明。
3. **本地验收**：运行 `bash scripts/verify.sh --ci` 与目标平台桌面打包验证（如 `npm --prefix desktop/electron run dist:mac` 核对 `Contents/Resources/backend/app.py` 打包完整）。
4. **打 Tag 自动发布**：
   ```bash
   git tag -a vX.Y.Z -m "Release vX.Y.Z"
   git push origin master --tags
   ```
   `.github/workflows/release.yml` 自动构建 macOS（Apple Silicon + Intel）`.dmg`、Linux `.AppImage` / `.deb`，生成 `SHA256SUMS.txt` 与 `latest.json` 并发布 GitHub Release，客户端内置更新检查与高速镜像通道自动生效。

---

## 8. 仓库管理员 GitHub 分支保护推荐配置

请在 GitHub 仓库 `Settings -> Branches -> Add branch protection rule` 对 `master` 开启：
- **Require a pull request before merging**（至少 1 个 Approval，勾选 `Require review from Code Owners`）
- **Require status checks to pass before merging**（勾选 `Require branches to be up to date`，必选检查：`verify` & `pr-title`）
- **Require conversation resolution before merging**
- **Do not allow bypassing the above settings**（管理员在紧急回滚外遵守）
- **Allow force pushes**：关闭（Disabled）；**Allow deletions**：关闭（Disabled）。
