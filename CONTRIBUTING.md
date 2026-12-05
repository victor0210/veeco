# Contributing to Veeco / 参与贡献

Thanks for helping make **Veeco** better! Whether you are fixing a bug, adding a CLI/model preset, sharing a Pixel Office skin pack, or improving English/Chinese translations, contributions are welcome.

[English](#english) · [简体中文](#简体中文)

---

## English

### 1. First-Time Clone Setup (Required)

Veeco's core backend runs on **Python 3.11+ standard library only** (plus SQLite), with vanilla JS/CSS on the web frontend. After cloning, run the setup script once to activate repository Git hooks (`.githooks`) and verify toolchains:

```sh
git clone https://github.com/victor0210/veeco.git
cd veeco
bash scripts/setup-dev.sh   # or: make setup
python3 app.py serve
```

Then open `http://127.0.0.1:8765` in your browser. All collaboration rules, risk tiers (`L0–L3`), and hard invariants live in [`.agents/skills/veeco-dev-skill/SKILL.md`](.agents/skills/veeco-dev-skill/SKILL.md) (auto-discovered via `AGENTS.md`, `CLAUDE.md`, `.cursor/`, `.github/copilot-instructions.md`, and repo symlinks).

### 2. Multi-Person Branch & Worktree Workflow

- **`master` is always releasable**: develop on short-lived branches (`feat|fix|ui|perf|refactor|test|docs|chore/<scope>-<slug>`).
- **Parallel agents / multi-task isolation**: if uncommitted work exists locally, always work in an isolated `git worktree` rather than sharing a dirty working tree.
- **Conventional Commits** (enforced by `.githooks/commit-msg` & CI): `<type>(<scope>): <summary>`.
- **Backward compatibility**: SQLite migrations must be additive-only; keep `/api/state` backward compatible; whenever adding top-level JS/CSS to `static/index.html`, update all 3 static whitelists (`workbench/server.py`, `remote_access.py`, `cf_tunnel.py`).

### 3. Unified Verification Before PR

Run the unified verification command (identical to GitHub Actions CI):

```sh
bash scripts/verify.sh --ci
```

If you modify frontend UI (`static/`), also verify light mode, dark mode, Codex theme, and `390x844` mobile layout (using `richPicker` + `#apPopover` instead of bare `<select>`, and keeping strict CSP compliance with no inline `style="..."` or `data:`/`blob:` URLs). See [docs/设计规范.md](docs/设计规范.md) and [docs/研发规范.md](docs/研发规范.md).

### 4. High-Impact Ways to Contribute

1. **Pixel Office Skins & Props (`apliot.skin-pack.v1`)**: Create new office themes, desk styles, or pixel furniture packs and share them via Pull Requests or GitHub Discussions.
2. **CLI & Model Provider Presets**: Add data-driven adapters or model presets in `workbench/providers.py` and `workbench/custom_agents.py`.
3. **7-Stage Workflow Templates**: Contribute reusable workflows for engineering, ops, support, or solo builder scenarios.
4. **Bilingual UI & Docs (`i18n`)**: Help expand English translations in `static/i18n.js`, `static/views.js`, and documentation.

### 5. Privacy & Hygiene Rules (Mandatory)

- **Never commit** `.runtime/`, local SQLite databases, API keys, pairing codes, session tokens, private chat logs, or personal local filesystem paths (e.g., `/Users/<your-name>/...`).
- Use synthetic/example identifiers (`demo-app`, `example.com`, `/Users/demo/...`) in all unit and UI tests.
- Never modify `website/assets/` directly; place custom website changes inside `website/veeco/`.

---

## 简体中文

### 1. 拉取代码后首次初始化（必做）

Veeco 核心服务仅依赖 **Python 3.11+ 标准库** 与 SQLite，Web 前端使用原生 JS/CSS。克隆仓库后先执行一次初始化脚本以自动激活 `.githooks/` 并校验环境：

```sh
git clone https://github.com/victor0210/veeco.git
cd veeco
bash scripts/setup-dev.sh   # 或: make setup
python3 app.py serve
```

启动后访问 `http://127.0.0.1:8765`。完整多人协作规范、风险分级（`L0–L3`）与系统不变量统一沉淀在 [`.agents/skills/veeco-dev-skill/SKILL.md`](.agents/skills/veeco-dev-skill/SKILL.md)（已通过 `AGENTS.md`、`CLAUDE.md`、`.cursor/`、`.github/copilot-instructions.md` 与仓库软链默认加载）。

### 2. 多人协作分支与 Worktree 隔离约定

- **`master` 始终保持可发布状态**：在短生命周期分支（`feat|fix|ui|perf|refactor|test|docs|chore/<scope>-<slug>`）开发并提交 PR。
- **多任务 / 多 Agent 并发隔离**：本机存在未提交改动时，务必新开独立 `git worktree`，禁止多人/多 Agent 共用同一脏工作区。
- **Conventional Commits**（`.githooks/commit-msg` 与 CI 自动校验）：`<type>(<scope>): <summary>`。
- **向后兼容**：SQLite 仅做增量迁移；新增顶层静态文件须同步更新 `workbench/server.py`、`remote_access.py`、`cf_tunnel.py` 三处白名单。

### 3. 提交 PR 前统一自检

```sh
bash scripts/verify.sh --ci
```

如果改动了前端界面（`static/`），请对照 [docs/设计规范.md](docs/设计规范.md) 与 [docs/研发规范.md](docs/研发规范.md) 核查：禁止裸原生 `<select>`（统一使用 `richPicker` + `#apPopover`）、严守严格 CSP（禁止内联 `style="..."` 与 `data:`/`blob:` URL），并检查浅色/暗色/`390×844` 移动端表现。

### 4. 安全与脱敏红线

- **严禁提交** `.runtime/`、本地 SQLite 数据库、真实 API Key、配对码、会话 Token、私有群聊正文或个人本机路径（如 `/Users/<用户名>/...`）。
- 测试样例统一使用合成占位符（如 `demo-app`、`example.com`、`/Users/demo/...`）。
- 官网修改请收口在 `website/veeco/`，勿改动 `website/assets/` 原始套件。
