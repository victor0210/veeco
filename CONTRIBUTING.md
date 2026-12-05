# Contributing to Veeco / 参与贡献

Thanks for helping make **Veeco** better! Whether you are fixing a bug, adding a CLI/model preset, sharing a Pixel Office skin pack, or improving English/Chinese translations, contributions are welcome.

[English](#english) · [简体中文](#简体中文)

---

## English

### Local Development Setup

Veeco's core backend runs on **Python 3.11+ standard library only** (plus SQLite), with vanilla JS/CSS on the web frontend.

```sh
git clone https://github.com/victor0210/veeco.git
cd veeco
python3 app.py serve
```

Then open `http://127.0.0.1:8765` in your browser. For LAN/mobile pairing (`app.py pair`), ensure OpenSSL with `-addext` support is available.

### Verification Before Opening a PR

Run the standard test suite locally before submitting your PR:

```sh
# 1. Python syntax check
python3 -m py_compile app.py mobile.py remote_access.py cf_tunnel.py workbench/*.py

# 2. Frontend JS syntax check
node --check static/*.js

# 3. Markdown / preview unit tests
node --test tests/weekly_preview.test.cjs

# 4. Python unit & integration tests
PYTHONPATH=. python3 -m unittest discover -s tests -v
```

If you modify frontend UI (`static/`), also verify light mode, dark mode, Codex theme, and `390x844` mobile layout (using `richPicker` + `#apPopover` instead of bare `<select>`, and keeping strict CSP compliance with no inline `style="..."` or `data:`/`blob:` URLs). See [docs/设计规范.md](docs/设计规范.md) and [docs/研发规范.md](docs/研发规范.md).

### High-Impact Ways to Contribute

1. **Pixel Office Skins & Props (`apliot.skin-pack.v1`)**: Create new office themes, desk styles, or pixel furniture packs and share them via Pull Requests or GitHub Discussions.
2. **CLI & Model Provider Presets**: Add data-driven adapters or model presets in `workbench/providers.py` and `workbench/custom_agents.py`.
3. **7-Stage Workflow Templates**: Contribute reusable workflows for engineering, ops, support, or solo builder scenarios.
4. **Bilingual UI & Docs (`i18n`)**: Help expand English translations in `static/i18n.js`, `static/views.js`, and documentation.

### Privacy & Hygiene Rules (Mandatory)

- **Never commit** `.runtime/`, local SQLite databases, API keys, pairing codes, session tokens, private chat logs, or personal local filesystem paths (e.g., `/Users/<your-name>/...`).
- Use synthetic/example identifiers (`demo-app`, `example.com`, `/Users/demo/...`) in all unit and UI tests.
- Never modify `website/assets/` directly; place custom website changes inside `website/veeco/`.

---

## 简体中文

### 本地开发环境

Veeco 核心服务仅依赖 **Python 3.11+ 标准库** 与 SQLite，Web 前端使用原生 JS/CSS：

```sh
git clone https://github.com/victor0210/veeco.git
cd veeco
python3 app.py serve
```

启动后在浏览器访问 `http://127.0.0.1:8765`。如需局域网/手机配对（`app.py pair`），需本机具备支持 `-addext` 的 OpenSSL。

### 提交 PR 前的自检命令

```sh
python3 -m py_compile app.py mobile.py remote_access.py cf_tunnel.py workbench/*.py
node --check static/*.js
node --test tests/weekly_preview.test.cjs
PYTHONPATH=. python3 -m unittest discover -s tests -v
```

如果改动了前端界面（`static/`），请对照 [docs/设计规范.md](docs/设计规范.md) 与 [docs/研发规范.md](docs/研发规范.md) 核查：禁止裸原生 `<select>`（统一使用 `richPicker` + `#apPopover`）、严守严格 CSP（禁止内联 `style="..."` 与 `data:`/`blob:` URL），并检查浅色/暗色/`390×844` 移动端表现。

### 安全与脱敏红线

- **严禁提交** `.runtime/`、本地 SQLite 数据库、真实 API Key、配对码、会话 Token、私有群聊正文或个人本机路径（如 `/Users/<用户名>/...`）。
- 测试样例统一使用合成占位符（如 `demo-app`、`example.com`、`/Users/demo/...`）。
- 官网修改请收口在 `website/veeco/`，勿改动 `website/assets/` 原始套件。
