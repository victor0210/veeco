# Antigravity 模型选择器额度

`agy usage --json` 分别返回 Gemini 与 Claude/GPT 的周窗口和 5 小时窗口。选择器曾直接读取 Agent 级最低剩余额度。Claude/GPT 的 5 小时额度耗尽时，仍有配额的 Gemini 和 Orchestrator 也会显示红色 0%。

选择器现在按当前模型或菜单中生效的默认模型查找额度组。一级菜单显示组内限制最紧的窗口，二级菜单列出各窗口的剩余百分比，输入框提醒使用同一组。无法识别模型组时省略百分比。设置页继续保留所有分组的窗口明细。

使用 macOS arm64 构建包内的工作台，在隔离 Chromium 中回放 Gemini 周 39%、5 小时 93%，Claude/GPT 周 35%、5 小时 0%。切换 Claude 与 Orchestrator，两个菜单入口及耗尽提示同步更新。专项回归覆盖桌面明暗主题及 390×844 窄屏。统一 CI 通过，包括 647 项 Python 测试。通用 UI 冒烟在原始分支和修改后均超时于旧办公室导航选择器 `#officeNav`。
