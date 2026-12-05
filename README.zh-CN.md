[English](README.md) | **简体中文**

# Veeco

> **把 Claude Code、Codex、Antigravity 与任意模型装进一间活的像素办公室和 Mac 刘海屏桌宠里，支持隔离浏览器接管与手机端随时拍板。**

[![CI](https://github.com/victor0210/veeco/actions/workflows/ci.yml/badge.svg)](https://github.com/victor0210/veeco/actions/workflows/ci.yml)
[![Latest Release](https://img.shields.io/github/v/release/victor0210/veeco?display_name=tag)](https://github.com/victor0210/veeco/releases/latest)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB.svg)](https://www.python.org/downloads/)
[![Platform: macOS & Linux](https://img.shields.io/badge/Desktop-macOS%20%7C%20Linux-black.svg)](#多端与周边组件)
[![Mobile: iOS & Android](https://img.shields.io/badge/Mobile-iOS%20%7C%20Android-34C759.svg)](#多端与周边组件)

Veeco 是一个**本地优先（Local-first）的个人 AI 工作台与多 Agent 调度中枢**。它按**组织线（项目/业务线）**统一组织任务、知识源、流程和隔离环境，让你在一套工作台里同时统筹多个 CLI Agent 与大模型，而无需在十几个终端和聊天窗口间来回切换。

![Veeco 预览](docs/assets/readme-hero-zh.png)
<sub>Veeco 工作台全景 —— 24×13 活的像素办公室、macOS 刘海屏桌宠、多 CLI 聚合调度与手机端隔离浏览器接管。</sub>

---

## 核心亮点

- **活的像素办公室 + macOS 刘海屏桌宠**：`24×13` 网格、7 层渲染的像素办公室（6 席工位 + CEO 行政套房 + **30 套内置皮肤** + 上传任意图片自动转 16×16 像素摆件），真实映射任务运行、副屏实时状态与交付验收；配合 macOS **刘海屏灵动桌宠**，全屏写代码或开会时抬头即可掌握进展与阻塞，不抢焦点。
- **多 CLI / 多模型聚合与无损交接**：自动识别本机 `codex`、`claude`、`agy`、`gemini` 与自定义 CLI，直连 **7 大模型预设**（OpenAI / Anthropic / Gemini / Grok / DeepSeek / 通义千问 / 自定义）与 **OpenRouter / 硅基流动 / 火山方舟 / Ollama / oMLX / LM Studio** 等网关；支持跨引擎同会话**无损交接（Handoff）**与跨 Agent **Skills 一键同步**。
- **专属隔离浏览器池 + 手机实时接管**：浏览器任务固定运行在独立 Chrome 槽位（`9301–9304`），绝不触碰你的个人日常浏览器与 Cookie；遇到登录弹窗或验证码时自动停靠，并通过桌面端或手机端实时投屏接管，完成后一键交回继续执行。
- **组织线强隔离 + 不可绕过的人工拍板**：所有任务与上下文均保存在本机 `.runtime/` SQLite 数据库并按组织线隔离；Agent 仅具备只读与起草权限，任何新任务派工或关键交付必须由**本人在工作台或手机端点击确认按钮**（在聊天里回“同意/确认”不会跳过按钮门控）。
- **7 环 Agent-Native 流水线与双向学习**：支持 `1–12` 环自由定制流水线（消息接收 → 加工 → 目标 → 拆解 → 执行 → 验收 → 经验沉淀），支持用自然语言改装流程、异构模型验收与从返工中自动提炼防踩坑检查项。

---

## 60 秒本地启动与安装

### 方式一：下载桌面安装包（macOS / Linux）

前往 **[GitHub Releases](https://github.com/victor0210/veeco/releases/latest)** 下载对应平台安装包（Apple Silicon `arm64.dmg`、Intel Mac `x64.dmg`、Linux `.AppImage` / `.deb`），或运行一键高速下载安装脚本（自动测速优选 + SHA-256 校验）：

```sh
# 国内高速镜像一键下载（gh-proxy + 多节点测速容灾）
curl -fsSL https://gh-proxy.com/https://raw.githubusercontent.com/victor0210/veeco/master/scripts/install.sh | bash -s -- --mirror gh-proxy

# GitHub 官方直连 / 自动测速
curl -fsSL https://raw.githubusercontent.com/victor0210/veeco/master/scripts/install.sh | bash
```

- **更新推送与国内高速下载**：Veeco 内置更新引擎会在新版本发布时通过**顶栏胶囊、系统托盘/桌面通知**及**设置 → 设备与安全 → 软件更新**推送提醒；支持一键并发测速优选（GitHub 直连 + `gh-proxy` / `ghproxy.net` / `ghfast` 国内镜像 + 自定义 HTTPS 镜像）、失败自动切换节点与 **SHA-256 强制校验**。

### 方式二：源码 60 秒启动

Veeco 核心服务仅使用 **Python 3.11+ 标准库** 与内置 SQLite，无需安装数据库或额外云服务：

```sh
git clone https://github.com/victor0210/veeco.git
cd veeco
python3 app.py serve
```

启动后在浏览器打开 **`http://127.0.0.1:8765`** 即可使用（macOS 用户也可直接双击根目录的 `打开电脑工作台.command` 或 `打开Veeco桌面版.command`）。

首次进入建议：
1. 在引导页一键扫描本机已安装的 CLI（`codex` / `claude` / `agy` / `gemini`）或填入任意 API Key / 本机 Ollama 地址。
2. 在 **Agent 工作台** 或 **像素办公室** 下发第一个任务，体验内联 Plan 确认卡与按钮门控派工。
3. 点击右上角或底栏**连接手机端**体验移动端拍板与接管。

### 手机远程配对（局域网 / Tailscale / Cloudflare Tunnel）

- **同一 Wi-Fi（局域网 HTTPS）**：运行 `python3 mobile.py`（或服务已启动时运行 `python3 app.py pair`，需要支持 `-addext` 的 OpenSSL；macOS 可直接双击 `连接工作台.command`），用手机扫码输入 15 分钟有效配对码即可使用。
- **外出无 VPN / 私网直连**：
  - **Tailscale Serve**：运行 `python3 remote_access.py login` 与 `python3 remote_access.py pair`，通过本人专属 `*.ts.net` 私网加密直连本机。
  - **Cloudflare Tunnel 门户**：支持通过 `cf_tunnel.py` 启动本地加固版入口（端口 `8768`），业务数据始终留在本地机器。

---

## 多端与周边组件

| 模块 | 目录 | 说明 |
| --- | --- | --- |
| **Web / PWA 工作台** | `static/` | Style D 主工作台、像素办公室（`office.js`）、30 套皮肤与 DIY 工坊（`apliot.skin-pack.v1`）、隔离浏览器投屏接管、浅/暗/Codex 主题与 `390×844` 手机布局 |
| **Electron 桌面壳** | `desktop/electron/` | macOS / Linux 桌面应用、120Hz 内嵌 `WebContentsView`、共享 CDP（`9304`）、UI 标注注入与刘海屏桌宠 |
| **macOS 原生壳** | `macos/ApliotApp/` | Swift 6 原生壳、物理刘海灵动岛（`NotchPetController.swift`）与 QuickLook 集成 |
| **Linux 桌面启动器** | `linux/` | `linux/veeco-desktop.py` 启动器与 `linux/install-systemd.sh` 用户级常驻服务脚本 |
| **iOS & Android 原生端** | `ios/VeecoMobile/`, `android/VeecoMobile/` | SwiftUI（iOS）与 Jetpack Compose（Android）原生移动伴侣 |
| **Chrome 单页桥接扩展** | `extensions/veeco-tab-bridge/` | 最小权限 MV3 扩展（`activeTab` + `scripting`），SHA-256 口令与 `tab_id + origin` 双锁 |

如需运行 Electron 桌面壳：

```sh
cd desktop/electron
npm install
npm start
```

---

## 仓库结构速览

```text
veeco/
├── app.py                 # 主入口：serve、worker、pair、revoke、target、desktop
├── mobile.py              # 局域网 HTTPS 手机入口与一次性配对启动器
├── remote_access.py       # Tailscale Serve 私网手机入口管理
├── cf_tunnel.py           # 本地加固 Cloudflare Tunnel 门户（8768 端口）
├── workbench/             # Python 标准库后端：store、server、agents、a2ui、mcp_hub、
│                          # browser_pool、smart_routing、workflow_hub、knowledge、learning 等
├── static/                # 无构建前端 JS/CSS、像素办公室、多语言与 PWA 资源
├── desktop/electron/      # Electron 桌面壳、刘海桌宠与 WebContentsView 桥接
├── macos/ApliotApp/       # macOS 原生 Swift 壳与灵动岛桌宠
├── linux/                 # Linux 桌面与 systemd 服务脚本
├── ios/ & android/        # iOS SwiftUI 与 Android Jetpack Compose 伴侣端
├── extensions/            # veeco-tab-bridge Chrome MV3 单页扩展
├── website/               # Veeco 官网源码（定制收口在 website/veeco/）
├── tests/                 # 单元测试、Node 富文本单测与 Playwright 双端回归
└── docs/                  # 详细运维指南、设计/研发规范、路线图与工程记录
```

---

## 本地测试与验收

拉取代码后先运行 `bash scripts/setup-dev.sh` 激活仓库 `.githooks`，提交与提 PR 前执行与 CI 同源的一键校验：

```sh
bash scripts/verify.sh --ci
```

浏览器端到端回归（需安装 Playwright 与 Chromium）：

```sh
PYTHONPATH=. python3 tests/ui_smoke.py
```

---

## 进阶文档

- **完整运维、外部渠道与适配器手册**：[docs/OPERATIONS.zh-CN.md](docs/OPERATIONS.zh-CN.md)（飞书群周报、IMAP 邮箱、Webhook、DeepSeek 回环桥接、Grok 例程、可执行 `project` 适配器、知识库回写、备份与吊销）
- **产品与技术设计**：[产品与技术设计.md](产品与技术设计.md)
- **产品亮点与叙事母本**：[docs/产品亮点与对外叙事母本.md](docs/产品亮点与对外叙事母本.md)
- **演进路线图**：[docs/产品演进路线图.md](docs/产品演进路线图.md)
- **UI 与研发规范**：[docs/设计规范.md](docs/设计规范.md) · [docs/研发规范.md](docs/研发规范.md)
- **安全政策**：[SECURITY.md](SECURITY.md)

---

## 参与贡献与开源协议

欢迎贡献 **像素办公室皮肤包（`apliot.skin-pack.v1`）**、**新 CLI / 模型预设**、**7 环流水线模板** 与 **中英文双语翻译优化**，请先阅读 [CONTRIBUTING.md](CONTRIBUTING.md) 并运行 `bash scripts/setup-dev.sh` 启用 `veeco-dev-skill` 多人协作门禁。

本项目基于 [MIT License](LICENSE) 开源。
