# Veeco 架构与仓库地图

代码仓根路径：`<repo_root>`（受保护主干 `master`）

## 1. 顶层目录与职责

| 路径 | 职责 | 关键约束 |
| --- | --- | --- |
| `VERSION` / `CHANGELOG.md` | 唯一语义化版本真源与双语发布日志 | 由 `scripts/bump-version.py` 同步至 Electron / macOS 客户端 |
| `app.py` / `mobile.py` / `remote_access.py` | 本地服务、CLI、配对与 Tailscale Serve 私网入口 | `remote_access.py` 维护私网静态白名单；新增顶层静态资源须三端同步 |
| `cf_tunnel.py` | 加固版 Cloudflare Tunnel 移动直连门户（`8768`） | 同样维护静态资源白名单 |
| `workbench/` | 核心业务、SQLite 存储、调度、Agent 适配、知识、浏览器池、更新引擎与扩展桥接 | 单机中心化 SQLite 事务与 `revision` 乐观锁；外部调用移出事务外 |
| `static/` | Style D Web/PWA 工作台、像素办公室、软件更新提示与下载中心前端 | 严格 CSP、零裸 `<select>`、浅/暗/Codex 皮肤与移动端适配 |
| `desktop/electron/` | Electron 桌面壳（120Hz WebContentsView、共享 CDP `9304`、刘海桌宠、托盘与 `extraResources` 独立打包） | 品牌统一 `Veeco`；打包后独立运行，运行时落至 `appData/Veeco/runtime` |
| `macos/` | macOS 原生壳工程（`ApliotApp`） | `macos/build/` 已忽略，不入 Git |
| `linux/` | Linux 桌面启动器（`veeco-desktop.py`）与 `install-systemd.sh` | 与 `workbench/platform_os.py` 协同 |
| `ios/` & `android/` | SwiftUI 原生 iOS 客户端（含 Live Activity）与 Jetpack Compose Android 客户端 | 与 `/api/state?scope=mobile` 契约保持向后兼容 |
| `extensions/veeco-tab-bridge/` | 单标签页显式授权 Chrome MV3 扩展 | 最小权限 `activeTab` + `scripting`；严格 CSP |
| `website/` | Veeco 官网 | `website/assets/` 原始套件严禁修改；定制代码收口至 `website/veeco/` |
| `scripts/` | 协作安装/校验/发版/Hero 渲染脚本（`setup-dev.sh`, `verify.sh`, `bump-version.py`, `render_readme_hero.py`, `veeco-electron`） | 本地钩子与 CI 共用 `scripts/verify.sh` |
| `.githooks/` | 仓库随附 Git 钩子（`pre-commit`, `commit-msg`, `pre-push`） | 由 `scripts/setup-dev.sh` 与 Electron `prepare` 自动激活 |
| `.agents/skills/veeco-dev-skill/` | 多人协作与工程规范 Skill 唯一源码目录 | 仓库内相对软链挂接 `.claude/skills/`、`.codex/skills/`、`.gemini/skills/` |
| `tests/` | Python 单测、Node 规则单测、Playwright UI/E2E 与并行沙盒走查 | 新增规范尽量固化为测试断言 |
| `docs/` | 设计规范、研发规范、路线图、双向学习、工程记录与视觉资产 | 权威文档单一真源 |
| `.runtime/` | 本机运行态数据与 `workbench.sqlite3` | **严禁入 Git** |

## 2. 关键模块速查

- **核心存储与任务流**：`workbench/store.py`、`workbench/server.py`、`workbench/triage.py`、`workbench/workflows.py`、`workbench/workflow_hub.py`、`workbench/smart_routing.py`、`workbench/task_queue.py`、`workbench/task_todolist.py`、`workbench/handoff.py`
- **Agent 与多引擎执行**：`workbench/agents.py`、`workbench/agent_core.py`、`workbench/a2ui.py`、`workbench/stream_bus.py`、`workbench/acp_client.py`、`workbench/codex_client.py`、`workbench/claude_client.py`、`workbench/agy_core.py`、`workbench/deepseek_bridge.py`、`workbench/grok.py`、`workbench/custom_agents.py`、`workbench/cua.py`、`workbench/mcp_hub.py`、`workbench/mcp_server.py`
- **知识、学习与用量**：`workbench/knowledge.py`、`workbench/learning.py`、`workbench/line_context.py`、`workbench/usage.py`、`workbench/skills.py`
- **浏览器、扩展、更新与跨端**：`workbench/browser_pool.py`、`workbench/tab_bridge.py`、`workbench/ext_bridge.py`、`workbench/remote_screen.py`、`workbench/ssh_nodes.py`、`workbench/relay_push.py`、`workbench/app_update.py`、`workbench/platform_os.py`、`workbench/desktop.py`
- **前端核心文件**：`static/app.js`、`static/views.js`、`static/a2ui.js`、`static/office.js`、`static/onboarding.js`、`static/agent.js`、`static/browser_live.js`、`static/workflow_hub.js`、`static/skills.js`、`static/mobile_codex.js`、`static/app_update.js`、`static/app_update.css`、`static/app.css`
- **并行全流程走查框架**：`tests/flow_review_parallel.py`（`list`/`run`/`serve` CLI）、`tests/flow_review/{sandbox,branches,probes,report}.py`、`tests/test_flow_review_parallel.py`

## 3. 本机常驻服务与端口

- **本机工作台常驻服务**：`http://127.0.0.1:8765`（健康检查 `GET /health` 返回 `{"ok":true,"version":"..."}`）
- **局域网 HTTPS 入口**：`8766`（由 `app.py serve` 自动按需监听）
- **Cloudflare Tunnel 本地门户**：`8768`（`cf_tunnel.py`）
- **隔离 Chrome 池端口**：`9301–9304`（Electron 共享嵌入式 CDP 使用 `9304`）
- **本机数据库**：`.runtime/workbench.sqlite3`（验收时只读核对 `PRAGMA integrity_check`）
