# Changelog

All notable changes to **Veeco** are documented in this file.

---

## [v0.1.0] - 2026-12-05

First public open-source release under the **MIT License**.

### Highlights (English)
- **Living Pixel Office & macOS Notch Pet**: `24x13` 7-layer real-time Pixel Office (6 shared desks + CEO Suite + 30 built-in skins + image-to-16x16 pixel decor studio) paired with a synchronized macOS Notch Pet that stays above fullscreen apps without stealing focus.
- **Multi-CLI & Multi-Model Orchestration**: Auto-discovers `codex`, `claude`, `agy`, `gemini`, and custom ecosystem CLIs alongside 7 cloud/local model presets (`OpenAI`, `Anthropic`, `Gemini`, `Grok`, `DeepSeek`, `Qwen`, `Custom`) and gateways (`OpenRouter`, `SiliconFlow`, `Volcengine Ark`, `Ollama`, `oMLX`, `LM Studio`), with lossless cross-engine handoff and one-click Skills sync.
- **Isolated Chrome Pool & Mobile Takeover**: Dedicated Chrome slots (`9301–9304`) isolated from personal browsers, plus live desktop/mobile interactive takeover for login/CAPTCHA gates and button-gated human confirmation (`revision`-idempotent).
- **Cross-Platform Clients**: Standalone Electron desktop app (`macOS arm64/x64 .dmg`, `Linux AppImage/deb`), native Swift macOS shell, Linux `systemd --user` launcher, plus SwiftUI iOS (with Dynamic Island Live Activity) and Jetpack Compose Android companions.
- **Software Update Push & Fast Download Pipeline**: Built-in update checker (`ETag` + `latest.json` multi-mirror fallback), concurrent mirror latency probing (`GitHub Direct` + China fast mirrors + custom HTTPS mirror), one-click download with automatic failover & SHA-256 verification, and desktop/titlebar/relay update notifications.
- **Multi-Person Collaboration Framework (`veeco-dev-skill`)**: Clone-default Git hooks (`.githooks`), `scripts/setup-dev.sh`, `scripts/verify.sh` parity with GitHub Actions CI, `CODEOWNERS`, Conventional Commits enforcement, and multi-agent `git worktree` isolation standards.

### 更新摘要（简体中文）
- **活的像素办公室 + macOS 刘海屏桌宠**：`24×13` 7 层像素办公室（6 席工位 + CEO 行政套房 + 30 套皮肤 + DIY 16×16 像素摆件工坊）联动 macOS 刘海屏灵动桌宠，实时同步任务进度与待审批提醒。
- **多 CLI 与大模型聚合调度**：自动识别本机 `codex` / `claude` / `agy` / `gemini` 与生态 CLI，直连 7 大模型预设与主流本地/云端网关，支持跨引擎无损交接（Handoff）与 Skills 一键软链同步。
- **专属隔离浏览器池 + 手机实时接管**：固定运行在独立 Chrome 槽位（`9301–9304`），绝不触碰个人日常浏览器；人工按钮拍板不可绕过。
- **软件更新推送与高速下载链路**：内置 `ETag` + `latest.json` 多镜像更新检测、并发镜像测速优选、一键断点下载 + 自动切换镜像 + SHA-256 校验，以及顶栏胶囊/桌面系统通知/移动推送提醒。
- **多人协作工程体系（`veeco-dev-skill`）**：仓库自带 `.githooks/` 与 `scripts/setup-dev.sh` / `scripts/verify.sh`，实现拉仓默认激活协作规范与本地/CI 双重门禁。
