**English** | [简体中文](README.zh-CN.md)

# Veeco

**Your local-first multi-agent command center.**  
Orchestrate **Claude Code, Codex, Antigravity, Gemini CLI**, and any cloud or local model in one project-isolated workspace — with a live **Pixel Office**, **macOS Notch Pet**, **isolated browser takeover**, and **mobile companion**.

[![CI](https://github.com/victor0210/veeco/actions/workflows/ci.yml/badge.svg)](https://github.com/victor0210/veeco/actions/workflows/ci.yml)
[![Latest Release](https://img.shields.io/github/v/release/victor0210/veeco?display_name=tag)](https://github.com/victor0210/veeco/releases/latest)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB.svg)](https://www.python.org/downloads/)
[![Platform: macOS & Linux](https://img.shields.io/badge/Desktop-macOS%20%7C%20Linux-black.svg)](#desktop-mobile--remote-access)
[![Mobile: iOS & Android](https://img.shields.io/badge/Mobile-iOS%20%7C%20Android-34C759.svg)](#desktop-mobile--remote-access)

![Veeco Workbench](docs/assets/readme-hero.png)
<sub>Veeco Workbench — live Pixel Office, macOS Notch Pet, multi-CLI orchestration, and isolated browser takeover from desktop or mobile.</sub>

---

## Why Veeco?

Running multiple AI agents shouldn't mean juggling ten terminal tabs, copy-pasting context between CLIs, or returning to your desk to find a long task stuck on a login prompt.

**Veeco** unifies your local CLIs and cloud/local models into one local-first workspace organized by project—giving you live visibility without window switching, lossless context handoff across engines, strict project isolation, and mobile approvals plus browser takeover whenever you step away.

| Workflow Challenge | Multiple Terminals / Single CLI | Standard AI Chat UI | **Veeco** |
| --- | --- | --- | --- |
| **Multi-engine work** | Siloed sessions; manual copy-paste | Usually locked to one vendor | **Orchestrate all local CLIs & models with lossless handoff** |
| **Parallel visibility** | Scrolling logs; easy to miss blockers | Buried in chat lists | **Live Pixel Office + macOS Notch Pet + iOS Live Activity** |
| **Away from desk & logins** | Stalls until you return | Cannot control local browser | **Isolated Chrome pause + live desktop/mobile takeover** |
| **Privacy & permissions** | Coarse access; cross-project drift | Cloud-hosted history & keys | **Local SQLite + per-project isolation + button-gated sign-off** |

---

## Core Highlights

- **All Your CLIs & Models, One Workspace**  
  Auto-discovers `claude`, `codex`, `agy`, `gemini`, and custom CLIs alongside one-click local runtime discovery (`oMLX`, `Ollama`, `LM Studio`) and cloud APIs/gateways. Switch engines mid-session with **lossless context handoff**, compress context with `/compact`, tune reasoning effort, and sync **Skills** across agents in one click.
- **Zero-Black-Box Visibility (Pixel Office × macOS Notch × iOS Live Activity)**  
  Every task maps 1:1 to a live **Pixel Office** with transparent *thinking / executing / stepping / replying* traces, 30 themes, and DIY pixel decor from any image. On macOS, a self-healing **Notch Pet** keeps progress and blockers visible above fullscreen apps without stealing focus; on iOS, **Live Activity** brings live timers to the Dynamic Island.
- **Stay in Flow Away from Your Desk (Mobile Companion & Isolated Browser Takeover)**  
  Agents run strictly inside dedicated isolated Chrome slots and never touch your personal browser profile (with an optional minimal-permission single-tab MV3 extension when you explicitly grant access to an existing tab). When a login or CAPTCHA appears, take over live from desktop or phone (over LAN HTTPS or Tailscale) and hand control right back—or use the zero-dependency self-hosted WSS relay (`relay/`) for away-from-desk P0/P1/P2 approvals, Diff inspection, and image/video uploads.
- **Local-First Boundaries & Human Sign-Off**  
  Powered by **Python 3.11+ standard library + local SQLite**, keeping tasks, attachments, knowledge sources, and credentials strictly isolated per project/workstream. New tasks and risky actions never execute until **you click Confirm** (chat replies like `"ok"` cannot bypass button gates, backed by revision locking), and you can queue, edit, or withdraw follow-up instructions mid-run.
- **Customizable Pipelines That Learn (Beyond Just Coding)**  
  Start with one-line smart routing, or turn repeatable work into natural-language-editable pipelines with safety guardrails. Built-in Feishu group weekly digest capture (draft-only, never auto-posts), Feishu/DingTalk docs, IMAP email, and webhooks serve dev, product, and ops alike—paired with verifiable post-rework checklists (promoted after 3 first-pass wins, retired after 2 reworks) and a cross-model token, cache, and cost ledger.

<details>
<summary>Supported CLIs, model presets &amp; technical details</summary>

- **Local CLIs**: `claude` (Claude Code), `codex`, `agy` (Antigravity), `gemini` (Gemini CLI), custom CLI registry.
- **Model Presets & Gateways**: OpenAI, Anthropic, Gemini, Grok, DeepSeek, Qwen, Custom (`openai` / `openai_responses` / `anthropic` / `gemini` wire protocols), plus OpenRouter, SiliconFlow, Volcengine Ark, Ollama, oMLX, and LM Studio.
- **Pixel Office & DIY Studio**: `24×13` 7-layer canvas, 6 shared desks + CEO Suite, 30 built-in skins, open `apliot.skin-pack.v1` pack format, and automatic solid-background removal into `16×16` pixel decor.
- **Agent-Native Pipelines**: 1–12 customizable stages (`ingest → triage → goal → decompose → execute → verify → distill`) with 5 built-in high-risk guardrails and heterogeneous verification.
- **Isolated Browser Pool**: Dedicated Chrome CDP slots (`9301–9304`) with `2×` interactive live takeover and explicit single-tab MV3 bridge (`extensions/veeco-tab-bridge/`).

</details>

---

## 60-Second Quick Start

### Option A — Download Desktop App (macOS / Linux)

Grab the latest prebuilt installer from **[GitHub Releases](https://github.com/victor0210/veeco/releases/latest)** (`arm64.dmg` for Apple Silicon, `x64.dmg` for Intel Mac, `.AppImage` / `.deb` for Linux), or run the installer with automatic fastest-mirror selection and SHA-256 verification:

```sh
curl -fsSL https://raw.githubusercontent.com/victor0210/veeco/master/scripts/install.sh | bash
```

<details>
<summary>China fast mirror &amp; built-in auto-update details</summary>

```sh
curl -fsSL https://gh-proxy.com/https://raw.githubusercontent.com/victor0210/veeco/master/scripts/install.sh | bash -s -- --mirror gh-proxy
```

Inside Veeco, new releases notify via the **titlebar pill**, **desktop tray/notifications**, and **Settings → Devices & Security → Software Updates**, with concurrent mirror latency probing (`GitHub Direct`, `gh-proxy`, `ghproxy.net`, `ghfast`, or custom HTTPS mirror) and mandatory **SHA-256 verification**.

</details>

### Option B — Run from Source

The backend requires only **Python 3.11+ standard library** and SQLite—no external database or cloud account needed:

```sh
git clone https://github.com/victor0210/veeco.git
cd veeco
python3 app.py serve
```

Open **`http://127.0.0.1:8765`** in your browser. On first launch:
1. Run the onboarding scan to detect local CLIs (`claude`, `codex`, `agy`, `gemini`) and local runtimes (`oMLX`, `Ollama`, `LM Studio`), or add any cloud API key.
2. Create a project workspace (Org Line) and dispatch your first task in **Agent Chat** or the **Pixel Office**—nothing runs until you click **Confirm**.
3. Open **Connect Mobile** in the workbench to pair your phone.

---

## Desktop, Mobile & Remote Access

### Client Surfaces

| Surface | Location | Availability & Highlights |
| --- | --- | --- |
| **Web / PWA Workbench** | `static/` | Ready out of the box (desktop & mobile PWA); Pixel Office, 30 themes, live takeover, light/dark/Codex themes |
| **Electron Desktop App** | `desktop/electron/` | Prebuilt macOS/Linux releases (`npm install && npm start` from source); `120Hz` shell, Notch Pet, embedded browser pane |
| **macOS Native Shell** | `macos/ApliotApp/` | Swift 6 native shell with physical Notch Dynamic Island & QuickLook (`打开Veeco桌面版.command`) |
| **Linux Desktop** | `linux/` | `linux/veeco-desktop.py` launcher and `linux/install-systemd.sh` user service |
| **iOS & Android Native Apps** | `ios/VeecoMobile/`, `android/VeecoMobile/` | Source included (build with Xcode / Android Studio; PWA works immediately without install). P0/P1/P2 triage, Diff & media review, iOS Live Activity |
| **Chrome Tab Bridge** | `extensions/veeco-tab-bridge/` | Minimal-permission MV3 extension (`activeTab` + `scripting`) with SHA-256 token + `tab_id` + `origin` locking |

### Connecting Your Phone

| Mode | Command / Setup | Best For | Live Browser Takeover |
| --- | --- | --- | --- |
| **Same Wi-Fi (LAN HTTPS)** | `python3 mobile.py` or `python3 app.py pair` (OpenSSL `-addext`) | Instant local pairing via 15-min QR/code | Supported |
| **Tailscale Serve** | `python3 remote_access.py login` → `pair` | Owner-only private HTTPS (`*.ts.net`) away from desk | Supported |
| **Cloudflare Tunnel** | `cf_tunnel.py` (port `8768`) | VPN-free hardened local portal | — |
| **Self-Hosted Cloud Relay** | `node relay/server.mjs` ([`relay/README.md`](relay/README.md)) | Zero-dependency multi-tenant WSS/HTTPS/SSE relay for approvals, chat, Diff & media | Hard-blocked by design |

> **Security note**: By design, `relay/` and the desktop relay client both block live screen/browser streaming endpoints (`/api/browser/stream/*`, `/api/remote-screen/*`) and store zero chat content or cookies on the relay host. Use **LAN HTTPS** or **Tailscale Serve** for interactive browser takeover.

---

## Architecture & Verification

```text
veeco/
├── app.py                 # Main CLI: serve, worker, pair, revoke, target, desktop
├── mobile.py              # Self-healing LAN HTTPS server & one-time pairing launcher
├── remote_access.py       # Tailscale Serve private mobile access manager
├── cf_tunnel.py           # Hardened Cloudflare Tunnel portal (port 8768)
├── relay/                 # Zero-dependency Node.js 24+ multi-tenant HTTPS/WSS/SSE relay
├── workbench/             # Python stdlib + SQLite backend (agents, handoff, browser_pool,
│                          # smart_routing, workflow_hub, knowledge, learning, relay_client, usage)
├── static/                # Zero-build Web/PWA UI, Pixel Office, i18n
├── desktop/electron/      # Electron desktop app & self-healing macOS Notch Pet
├── macos/ApliotApp/       # Native Swift macOS shell & Notch Pet
├── linux/                 # Linux launcher & systemd user service installer
├── ios/ & android/        # Native SwiftUI (iOS) & Jetpack Compose (Android) companions
├── extensions/            # veeco-tab-bridge single-tab MV3 Chrome extension
├── website/               # Product landing page source (WIP)
├── tests/                 # Unit tests, Node markdown tests & Playwright UI E2E checks
└── docs/                  # Architecture, design specs, operations guide & engineering log
```

Verify locally with the same script used by GitHub Actions CI:

```sh
bash scripts/setup-dev.sh
bash scripts/verify.sh --ci

# Optional browser UI smoke checks (requires Playwright + Chromium)
PYTHONPATH=. python3 tests/ui_smoke.py
```

---

## Documentation, Contributing & License

- **Release Notes**: [CHANGELOG.md](CHANGELOG.md)
- **Self-Hosted Cloud Relay Guide**: [relay/README.md](relay/README.md)
- **Operations & Integrations (Chinese)**: [docs/OPERATIONS.zh-CN.md](docs/OPERATIONS.zh-CN.md) (Feishu/Lark, IMAP, Webhook, DeepSeek, Grok, knowledge sync, backup/revoke)
- **Product & Technical Design (Chinese)**: [产品与技术设计.md](产品与技术设计.md) · [docs/产品演进路线图.md](docs/产品演进路线图.md)
- **UI & Engineering Standards (Chinese)**: [docs/设计规范.md](docs/设计规范.md) · [docs/研发规范.md](docs/研发规范.md)
- **Security Policy**: [SECURITY.md](SECURITY.md)

Contributions are welcome—especially **Pixel Office skin packs**, **CLI/model presets**, **pipeline templates**, and **EN/ZH translations**. See [CONTRIBUTING.md](CONTRIBUTING.md) and run `bash scripts/setup-dev.sh` before committing.

Released under the [MIT License](LICENSE).
