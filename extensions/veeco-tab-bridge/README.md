# Veeco Single-Tab Opt-In Chrome Extension

- 仅申请 `activeTab` 与 `scripting` 权限，不申请 `<all_urls>` 或 `cookies` 权限。
- 在 Chrome `chrome://extensions` 开启开发者模式并加载此目录。
- 默认情况下，Veeco 仍使用独立隔离 Chrome 槽位（`9301–9304`）；仅当用户主动点击本扩展按钮授权某一标签页时，才向本机 Veeco 工作台单次同步该页的只读摘要，并在任务完成或点击撤销后立即失效。
