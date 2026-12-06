[English](README.md) | **简体中文**

# Veeco

**本地优先的多 Agent 个人指挥台。**  
在一个按项目隔离的本地工作台里统筹 **Claude Code、Codex、Antigravity、Gemini CLI** 与任意云端/本地模型——通过**像素办公室**、**macOS 刘海屏桌宠**、**隔离浏览器实时接管**与**手机伴侣**，让多 Agent 协作始终看得清、管得住、离桌不断流。

[![CI](https://github.com/victor0210/veeco/actions/workflows/ci.yml/badge.svg)](https://github.com/victor0210/veeco/actions/workflows/ci.yml)
[![Latest Release](https://img.shields.io/github/v/release/victor0210/veeco?display_name=tag)](https://github.com/victor0210/veeco/releases/latest)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB.svg)](https://www.python.org/downloads/)
[![Platform: macOS & Linux](https://img.shields.io/badge/Desktop-macOS%20%7C%20Linux-black.svg)](#多端形态与手机连接)
[![Mobile: iOS & Android](https://img.shields.io/badge/Mobile-iOS%20%7C%20Android-34C759.svg)](#多端形态与手机连接)

![Veeco 工作台](docs/assets/readme-hero-zh.png)
<sub>Veeco 工作台 —— 实时像素办公室、macOS 刘海屏桌宠、多 CLI 聚合调度与桌面/手机隔离浏览器接管。</sub>

---

## 为什么做 Veeco？

同时跑多个 AI Agent，不该沦为在十几个终端和聊天窗里来回切换、人工复制上下文，或者离开电脑一会儿任务就卡死在登录弹窗里。

**Veeco** 把本机全部 CLI 与任意云端/本地模型收进按项目隔离的本地工作台：在电脑前通过**像素办公室**和 **macOS 刘海屏**一眼掌握全局进度，中途切换引擎无损交接上下文，离开电脑也能用手机审 Diff、拍板交付，甚至实时接管隔离浏览器过验证。

| 痛点场景 | 开多个终端 / 单一 CLI | 普通 AI 聊天窗 | **Veeco** |
| --- | --- | --- | --- |
| **多引擎协作** | 各自独立，上下文全靠手工复制 | 通常绑定单一厂商 | **统一调度全部 CLI 与模型，中途无损交接** |
| **并行状态感知** | 翻滚动日志，切窗容易漏看阻塞 | 翻聊天列表 | **像素办公室 + macOS 刘海屏 + iOS 灵动岛** |
| **离桌与登录验证** | 离开电脑直接原地卡死 | 无法接管本机浏览器 | **隔离 Chrome 自动停靠 + 桌面/手机实时接管** |
| **数据与权限边界** | 权限粗放，多项目容易串线 | 历史与凭据托管云端 | **本机 SQLite + 项目强隔离 + 不可绕过按钮拍板** |

---

## 核心亮点

- **全本机 CLI + 任意模型聚合，中途无损交接**  
  自动发现本机 `claude`、`codex`、`agy`、`gemini` 与自定义 CLI，一键自动探测本地推理服务（`oMLX`、`Ollama`、`LM Studio`）并直连主流云端模型与中转网关。同一任务中途换引擎**无损交接上下文（Handoff）**，支持一键 `/compact` 压缩、思考深度分级调节与跨 Agent **Skills 一键同步**。
- **反黑盒三层感知：像素办公室 × macOS 刘海屏 × iOS 灵动岛**  
  像素办公室 1:1 映射真实任务态与「思考 / 执行 / 步间推进 / 回复」透明轨迹，内置 30 套主题皮肤并支持任意图片自动抠底转像素摆件；全屏写代码或开会时，具备崩溃与锁屏自愈能力的 **macOS 刘海屏桌宠**无打扰常驻不抢焦点；原生 iOS 端同步支持 **Live Activity 灵动岛实时计时**。
- **离桌不断流：手机伴侣拍板 + 隔离浏览器实时接管**  
  浏览器任务默认只跑在专属隔离 Chrome 中，绝不触碰个人日常浏览器与 Cookie（确需操作已登录标签页时，支持最小权限单标签页 MV3 扩展显式授权）。遇登录或验证码自动停靠，局域网 HTTPS 或 Tailscale 私网下可由桌面或手机实时交互接管并一键交回；外出也可搭配零依赖自托管 WSS 云中继（`relay/`），在手机端按 P0/P1/P2 拍板、看 Diff 与上传预览大图/视频。
- **敢放权的本地底座：项目强隔离 + 不可绕过的人工确认**  
  后端仅依赖 **Python 3.11+ 标准库 + 单机 SQLite**，数据全留本机；不同项目/组织线独立隔离工作目录、知识源、附件与凭证。新任务派工与高危动作必须**由本人在工作台或手机端点击确认按钮**（聊天气泡回复“同意”不绕过门控，带乐观锁防重），且支持运行中**原地排队追加、编辑或撤回指令**。
- **越用越顺手：可定制流水线、多源接入与可验证自学习（不止写代码）**  
  简单事一句话智能路由，高频事沉淀为可用自然语言改装与加护栏的定制流水线；内置飞书群周报自动去重采集（只生成候选、绝不擅自发群）、飞书/钉钉文档知识源、IMAP 邮件与 Webhook，覆盖研发、产品、运营全岗位；验收退回自动提炼防踩坑检查项（连续 3 次一次通过转正、连续 2 次返工淘汰，全程可看可关），并附带跨模型 Token / 缓存 / 成本账本。

<details>
<summary>查看支持的 CLI、模型预设与技术细节</summary>

- **本机 CLI**：`claude`（Claude Code）、`codex`、`agy`（Antigravity）、`gemini`（Gemini CLI）及自定义 CLI 注册表。
- **模型预设与网关**：OpenAI、Anthropic、Gemini、Grok、DeepSeek、通义千问、自定义（支持 `openai` / `openai_responses` / `anthropic` / `gemini` 协议），内置 OpenRouter、硅基流动（SiliconFlow）、火山方舟（Volcengine Ark）、Ollama、oMLX、LM Studio 等预设。
- **像素办公室与 DIY 工坊**：`24×13` 网格 7 层渲染、6 席共享工位 + CEO 行政套房、30 套内置皮肤、开放 `apliot.skin-pack.v1` 皮肤协议、任意图片自动去纯色背景转 `16×16` 像素摆件。
- **Agent-Native 流水线**：1–12 环自由定制（`消息接收 → 加工 → 目标 → 拆解 → 执行 → 验收 → 经验沉淀`），内置 5 类高危护栏与异构模型验收。
- **隔离浏览器池**：独立 Chrome CDP 槽位（`9301–9304`）、`2×` 实时交互接管与单标签页 MV3 桥接扩展（`extensions/veeco-tab-bridge/`）。

</details>

---

## 60 秒快速上手

### 方式一：下载桌面安装包（macOS / Linux）

前往 **[GitHub Releases](https://github.com/victor0210/veeco/releases/latest)** 下载对应安装包（Apple Silicon `arm64.dmg`、Intel Mac `x64.dmg`、Linux `.AppImage` / `.deb`），或运行一键高速下载脚本（自动测速优选 + SHA-256 强制校验）：

```sh
# 国内高速镜像（gh-proxy + 多节点测速容灾）
curl -fsSL https://gh-proxy.com/https://raw.githubusercontent.com/victor0210/veeco/master/scripts/install.sh | bash -s -- --mirror gh-proxy

# GitHub 官方直连 / 自动测速
curl -fsSL https://raw.githubusercontent.com/victor0210/veeco/master/scripts/install.sh | bash
```

<details>
<summary>内置更新推送与多镜像测速说明</summary>

新版本发布后，Veeco 会通过**顶栏胶囊、系统托盘/桌面通知**及**设置 → 设备与安全 → 软件更新**推送提醒，支持 GitHub 直连与国内高速镜像（`gh-proxy` / `ghproxy.net` / `ghfast` 或自定义 HTTPS 镜像）并发测速、失败自动切换与 SHA-256 校验。

</details>

### 方式二：源码 60 秒启动

核心后端仅依赖 **Python 3.11+ 标准库** 与内置 SQLite，无需安装外部数据库或注册云服务：

```sh
git clone https://github.com/victor0210/veeco.git
cd veeco
python3 app.py serve
```

启动后访问 **`http://127.0.0.1:8765`** 即可（macOS 也可直接双击根目录的 `打开电脑工作台.command` 或 `打开Veeco桌面版.command`）。首次进入建议：
1. 在引导页一键扫描本机 CLI（`claude` / `codex` / `agy` / `gemini`）与本地模型服务（`oMLX` / `Ollama` / `LM Studio`），或填入任意云端 API Key。
2. 创建项目组织线，在 **Agent 工作台** 或 **像素办公室** 派发第一条任务——在点击**确认**前不会实际执行。
3. 在工作台打开**连接手机端**，扫码绑定手机伴侣。

---

## 多端形态与手机连接

### 多端覆盖

| 端形态 | 目录 | 获取方式与核心特性 |
| --- | --- | --- |
| **Web / PWA 工作台** | `static/` | 开箱即用（桌面浏览器 & 手机免安装 PWA）；像素办公室、30 套皮肤、实时接管、浅/暗/Codex 主题 |
| **Electron 桌面端** | `desktop/electron/` | 提供 macOS / Linux 预编译包（源码运行 `npm install && npm start`）；`120Hz` 桌面壳、刘海屏桌宠、右侧内置浏览器 |
| **macOS 原生壳** | `macos/ApliotApp/` | Swift 6 原生壳、物理刘海灵动岛与 QuickLook 集成（`打开Veeco桌面版.command`） |
| **Linux 桌面支持** | `linux/` | `linux/veeco-desktop.py` 启动器与 `linux/install-systemd.sh` 用户级常驻服务 |
| **iOS & Android 原生伴侣** | `ios/VeecoMobile/`, `android/VeecoMobile/` | 仓内含完整源码（可用 Xcode / Android Studio 自编译；免安装可先用 PWA；macOS 可双击 `打开iOS工程.command`）。支持 P0/P1/P2 待办、Diff 与图视频审阅、iOS 灵动岛 Live Activity |
| **Chrome 单页桥接扩展** | `extensions/veeco-tab-bridge/` | 最小权限 MV3 扩展（`activeTab` + `scripting`），SHA-256 口令 + `tab_id` + `origin` 双锁 |

### 手机远程连接方式

| 连接方式 | 启动命令 / 文档 | 适用场景 | 实时浏览器接管 |
| --- | --- | --- | --- |
| **同 Wi-Fi 局域网 HTTPS** | `python3 mobile.py` 或 `python3 app.py pair`（需 OpenSSL `-addext`；macOS 可双击 `连接工作台.command`） | 局域网 15 分钟一次性二维码/配对码秒连 | 支持 |
| **Tailscale Serve 私网直连** | `python3 remote_access.py login` → `pair` | 外出通过本人专属 `*.ts.net` 私网加密直连 | 支持 |
| **Cloudflare Tunnel 门户** | `cf_tunnel.py`（端口 `8768`） | 无 VPN 的本地加固远程入口 | — |
| **自托管多租户云中继** | `node relay/server.mjs`（见 [`relay/README.md`](relay/README.md)） | 零依赖 Node.js 24+ WSS/HTTPS/SSE 中继，外出审批、对话、审 Diff 与图视频上传 | 按安全设计禁用 |

> **安全边界说明**：`relay/` 云中继与桌面客户端双向硬封禁实时浏览器/控屏流端点（`/api/browser/stream/*`、`/api/remote-screen/*`），且中继节点不落盘任何聊天正文与 Cookie。外出需要交互式接管隔离浏览器时，请使用 **局域网 HTTPS** 或 **Tailscale Serve** 私网直连。

---

## 仓库结构与本地验证

```text
veeco/
├── app.py                 # 主入口：serve、worker、pair、revoke、target、desktop
├── mobile.py              # 自愈局域网 HTTPS 服务与一次性配对启动器
├── remote_access.py       # Tailscale Serve 私网手机入口管理
├── cf_tunnel.py           # 本地加固 Cloudflare Tunnel 门户（8768 端口）
├── relay/                 # 零依赖 Node.js 24+ 多租户 HTTPS/WSS/SSE 云中继
├── workbench/             # Python 标准库 + SQLite 后端（agents、handoff、browser_pool、
│                          # smart_routing、workflow_hub、knowledge、learning、relay_client、usage）
├── static/                # 无构建 Web/PWA 前端、像素办公室与多语言资源
├── desktop/electron/      # Electron 桌面壳与自愈 macOS 刘海屏桌宠
├── macos/ApliotApp/       # macOS 原生 Swift 壳与灵动岛桌宠
├── linux/                 # Linux 桌面启动器与 systemd 服务脚本
├── ios/ & android/        # 原生 SwiftUI（iOS）与 Jetpack Compose（Android）伴侣端
├── extensions/            # veeco-tab-bridge Chrome MV3 单页桥接扩展
├── website/               # 官网源码（筹备中）
├── tests/                 # 单元测试、Node 富文本单测与 Playwright UI 回归
└── docs/                  # 运维手册、设计/研发规范、亮点母本、路线图与工程记录
```

拉取代码后先激活本地钩子，再执行与 GitHub Actions CI 同源的验证脚本：

```sh
bash scripts/setup-dev.sh
bash scripts/verify.sh --ci

# 可选：浏览器 UI 端到端冒烟回归（需 Playwright + Chromium）
PYTHONPATH=. python3 tests/ui_smoke.py
```

---

## 进阶文档、参与贡献与协议

- **版本更新日志**：[CHANGELOG.md](CHANGELOG.md)
- **自托管云中继部署指南**：[relay/README.md](relay/README.md)
- **完整运维与外部渠道手册**：[docs/OPERATIONS.zh-CN.md](docs/OPERATIONS.zh-CN.md)（飞书群周报、IMAP 邮箱、Webhook、DeepSeek、Grok、知识库回写、备份与吊销）
- **产品与技术设计**：[产品与技术设计.md](产品与技术设计.md) · [docs/产品演进路线图.md](docs/产品演进路线图.md)
- **产品亮点与对外叙事母本**：[docs/产品亮点与对外叙事母本.md](docs/产品亮点与对外叙事母本.md)
- **UI 与研发规范**：[docs/设计规范.md](docs/设计规范.md) · [docs/研发规范.md](docs/研发规范.md)
- **安全政策**：[SECURITY.md](SECURITY.md)

欢迎贡献 **像素办公室皮肤包**、**新 CLI / 模型预设**、**流水线模板** 与 **中英文双语翻译优化**，请先阅读 [CONTRIBUTING.md](CONTRIBUTING.md) 并运行 `bash scripts/setup-dev.sh`。

本项目基于 [MIT License](LICENSE) 开源。
