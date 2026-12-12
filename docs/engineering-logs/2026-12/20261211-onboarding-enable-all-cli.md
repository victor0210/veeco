# Vixi 首次接入支持批量启用内置 CLI

之前点击一个「启用」就会收起接入卡，剩余 CLI 只能去设置逐项开启。检测到至少两个待启用的内置 CLI 时，卡片现在提供带数量的「全部启用内置 CLI」按钮。单个工具保留独立入口。

批量操作通过已有的 `/api/providers/cli` 一次写入对应的 `enabled_agents`，复用待发消息的续发流程。预览仅更新页面状态。

macOS arm64 本地构建验证使用包内静态资源和后端、临时 SQLite 库及模拟 CLI 检测结果。Playwright 确认预览零配置请求，真实接入一次提交后 Codex、Claude Code 和 Antigravity 三项均已持久化。
