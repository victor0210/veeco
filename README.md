**English** | [简体中文](README.zh-CN.md)

# Veeco

> **Turn your local CLIs and AI models into a living Pixel Office + macOS Notch Pet, with isolated browser takeover and a mobile companion.**

[![CI](https://github.com/victor0210/veeco/actions/workflows/ci.yml/badge.svg)](https://github.com/victor0210/veeco/actions/workflows/ci.yml)
[![Latest Release](https://img.shields.io/github/v/release/victor0210/veeco?display_name=tag)](https://github.com/victor0210/veeco/releases/latest)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB.svg)](https://www.python.org/downloads/)
[![Platform: macOS & Linux](https://img.shields.io/badge/Desktop-macOS%20%7C%20Linux-black.svg)](#desktop--mobile-clients)
[![Mobile: iOS & Android](https://img.shields.io/badge/Mobile-iOS%20%7C%20Android-34C759.svg)](#desktop--mobile-clients)

Veeco is a **local-first personal AI workbench and multi-agent orchestrator**. Instead of juggling disconnected terminal windows and endless chat tabs, Veeco unifies **Codex, Claude Code, Antigravity, Gemini CLI**, and any OpenAI/Anthropic/Gemini/Ollama-compatible model inside one structured workspace organized by **Org Lines** (projects/workstreams).

![Veeco Preview](docs/assets/readme-hero.png)
<sub>Veeco Workbench — Living 24×13 Pixel Office, macOS Notch Pet, Multi-CLI Orchestration & Mobile Isolated Chrome Takeover.</sub>

---

## Why Veeco?

- **Living Pixel Office & macOS Notch Pet**: A real-time `24x13` 7-layer Pixel Office (6 shared desks + CEO Suite + 30 built-in skins + image-to-16x16 pixel decor uploader) where every character reflects real task state, live browser activity, and delivery reviews. On macOS, a synchronized **Notch Pet** keeps progress and blockers visible above your fullscreen apps without stealing focus.
- **Zero Lock-In Multi-CLI & Model Orchestration**: Auto-discovers installed CLIs (`codex`, `claude`, `agy`, `gemini`, custom CLIs) alongside 7 cloud/local presets (`OpenAI`, `Anthropic`, `Gemini`, `Grok`, `DeepSeek`, `Qwen`, `Custom`) and gateways (`OpenRouter`, `SiliconFlow`, `Volcengine Ark`, `Ollama`, `oMLX`, `LM Studio`). Switch engines mid-session with **lossless context handoff** and sync **Skills** across agents in one click.
- **Isolated Chrome Pool & Live Mobile Takeover**: Browser tasks run exclusively in dedicated Chrome slots (`9301–9304`) and never touch your personal Chrome profile or cookies. When an agent hits a login gate or CAPTCHA, it pauses cleanly and streams a live `2x` interactive view to your desktop or phone so you can finish verification and hand control right back.
- **Commercial-Grade Boundaries & Human Gate**: Tasks, local directories, knowledge sources, and credentials are strictly isolated per Org Line (`SQLite` local storage). Agents only have read/draft access until **you click Confirm** in the web UI or mobile companion—chat replies like `"ok"` or `"approved"` never bypass button confirmation.
- **7-Stage Agent-Native Workflows & Bidirectional Learning**: Customize 1–12 stage pipelines (`ingest -> triage -> goal -> decompose -> execute -> verify -> distill`) with natural language, heterogeneous verification, and automatic guardrail distillation from rework.

---

## 60-Second Quick Start

### Option A — Download Desktop App (macOS / Linux)

Grab the latest prebuilt installer from **[GitHub Releases](https://github.com/victor0210/veeco/releases/latest)** (`Veeco-<version>-arm64.dmg` for Apple Silicon, `Veeco-<version>-x64.dmg` for Intel Mac, `.AppImage` / `.deb` for Linux), or run the fast installer with automatic mirror probing + SHA-256 verification:

```sh
# Global / Auto fastest mirror
curl -fsSL https://raw.githubusercontent.com/victor0210/veeco/master/scripts/install.sh | bash

# China fast mirror (gh-proxy)
curl -fsSL https://gh-proxy.com/https://raw.githubusercontent.com/victor0210/veeco/master/scripts/install.sh | bash -s -- --mirror gh-proxy
```

- **Fast Mirror & Auto-Update**: Inside Veeco, new releases automatically push to the **Titlebar pill**, **Desktop Tray / macOS Notification**, and **Settings → Devices & Security → Software Updates**, with concurrent latency probing across GitHub Direct and China fast mirrors (`gh-proxy`, `ghproxy.net`, `ghfast`, or your custom HTTPS mirror) plus automatic **SHA-256 checksum verification**.

### Option B — Run from Source

The core backend runs on **Python 3.11+ standard library only** (plus SQLite)—no heavy database or cloud setup required.

```sh
git clone https://github.com/victor0210/veeco.git
cd veeco
python3 app.py serve
```

Then open **`http://127.0.0.1:8765`** in your browser.

On first launch:
1. Veeco verifies your local desktop browser automatically (no device code needed on `127.0.0.1`).
2. Follow the onboarding scan to detect installed CLIs (`codex`, `claude`, `agy`, `gemini`) or configure an API key / local Ollama endpoint.
3. Try creating a task in **Agent Chat** or dispatch straight from the **Pixel Office**—nothing executes until you click **Confirm**.

### Pairing Your Phone (LAN / Tailscale / Cloudflare Tunnel)

- **Same Wi-Fi (LAN HTTPS)**: Run `python3 mobile.py` (or `python3 app.py pair` while `serve` is running; requires OpenSSL with `-addext`) and scan the 15-minute one-time pairing page from iOS Safari / Android Chrome or the native mobile apps.
- **Away from Desk (Zero Public Relay Fee)**:
  - **Tailscale Serve**: `python3 remote_access.py login` and `python3 remote_access.py pair` for owner-verified private HTTPS (`*.ts.net`).
  - **Cloudflare Tunnel Portal**: See [cf_tunnel.py](cf_tunnel.py) for a hardened VPN-free local portal on port `8768`.

---

## Desktop & Mobile Clients

| Surface | Path | Highlights |
| --- | --- | --- |
| **Web / PWA Workbench** | `static/` | Style D workspace, Pixel Office (`office.js`), 30 skins + DIY studio (`apliot.skin-pack.v1`), live browser takeover, light/dark/Codex themes, `390x844` mobile layout |
| **Electron Desktop Shell** | `desktop/electron/` | macOS/Linux desktop app, 120Hz embedded `WebContentsView`, shared CDP (`9304`), visual UI element annotator, macOS Notch Pet |
| **macOS Native App** | `macos/ApliotApp/` | Swift 6 native shell, physical notch Dynamic Island (`NotchPetController.swift`), QuickLook integration (`打开Veeco桌面版.command`) |
| **Linux Desktop** | `linux/` | `linux/veeco-desktop.py` launcher and `linux/install-systemd.sh` user service setup |
| **iOS & Android Apps** | `ios/VeecoMobile/`, `android/VeecoMobile/` | Native SwiftUI (iOS) and Jetpack Compose (Android) mobile companions with P0/P1/P2 triage & live takeover |
| **Chrome Tab Bridge** | `extensions/veeco-tab-bridge/` | Explicit single-tab MV3 extension with SHA-256 token + `tab_id` + `origin` locking |

To build/run the Electron desktop shell locally:

```sh
cd desktop/electron
npm install
npm start
```

---

## Architecture & Repository Layout

```text
veeco/
├── app.py                 # Main entrypoint: serve, worker, pair, revoke, target, desktop
├── mobile.py              # LAN HTTPS server + one-time pairing launcher
├── remote_access.py       # Tailscale Serve private mobile access manager
├── cf_tunnel.py           # Hardened Cloudflare Tunnel portal (port 8768)
├── workbench/             # Core backend (Python stdlib + SQLite): store, server, agents,
│                          # a2ui, mcp_hub, browser_pool, smart_routing, workflow_hub,
│                          # knowledge, learning, handoff, providers, usage, skills
├── static/                # Zero-build frontend JS/CSS, Pixel Office, i18n, PWA manifest
├── desktop/electron/      # Electron shell, Notch Pet window, WebContentsView CDP bridge
├── macos/ApliotApp/       # Native Swift macOS shell + Dynamic Island Notch Pet
├── linux/                 # Linux desktop launcher & systemd service installer
├── ios/ & android/        # Native SwiftUI & Jetpack Compose mobile companion apps
├── extensions/            # veeco-tab-bridge MV3 Chrome extension
├── website/               # Product landing page (website/veeco/ customizations)
├── tests/                 # Unit tests, Node markdown tests, Playwright UI & live tests
└── docs/                  # Architecture, design specs, ops guide, and engineering log
```

---

## Verification & Testing

Run the unified verification script (identical to GitHub Actions CI) after setting up local Git hooks (`bash scripts/setup-dev.sh`):

```sh
bash scripts/verify.sh --ci
```

For browser UI E2E checks (requires Playwright + Chromium):

```sh
PYTHONPATH=. python3 tests/ui_smoke.py
```

---

## Documentation & Deeper Guides

- **Detailed Operations & Integrations (Chinese)**: [docs/OPERATIONS.zh-CN.md](docs/OPERATIONS.zh-CN.md) (Feishu/Lark, IMAP, Webhook, DeepSeek bridge, Grok routines, project adapters, knowledge sync, backup/revoke)
- **Product & Technical Design (Chinese)**: [产品与技术设计.md](产品与技术设计.md)
- **Product Roadmap**: [docs/产品演进路线图.md](docs/产品演进路线图.md)
- **UI & Engineering Standards**: [docs/设计规范.md](docs/设计规范.md) · [docs/研发规范.md](docs/研发规范.md)
- **Security Policy**: [SECURITY.md](SECURITY.md)

---

## Contributing & License

Contributions are warmly welcomed—especially **Pixel Office skin packs (`apliot.skin-pack.v1`)**, **new CLI/model presets**, **workflow templates**, and **English/Chinese UI translations**. Please read [CONTRIBUTING.md](CONTRIBUTING.md) and run `bash scripts/setup-dev.sh` first (`veeco-dev-skill` handles Git hooks, branch/worktree isolation, and CI verification automatically).

Released under the [MIT License](LICENSE).
