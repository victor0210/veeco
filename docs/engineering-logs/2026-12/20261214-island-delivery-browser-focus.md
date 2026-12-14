# 2026-12 · 从灵动岛打开交付时收起浏览器右栏

适用分支为 `feat/veeco-v0.5.0`。两个桌面入口共用 `static/app.js` 的 `openTaskInBotWorkspace`。

## 复现与修复

阅读项目的浏览器占用 1440 像素窗口中的 900 像素。通过原生桥的 `navigate-task` 进入另一个项目的新交付后，任务正文已加载，右栏仅取消最大化。项目隔离隐藏了原网页，空白起始页仍占用原宽度。

跳转时在已读回执和任务渲染前调用 `setCtxPanelOpen(false)`。已完成任务优先展示正文，列表尚无目标任务时也先收起浏览器。原生视图随之隐藏，保留标签和宽度。已知运行中任务、其他右栏模式和普通项目切换维持原行为。回到原项目后重新展开右栏即可继续浏览。

## 验证

- 在隔离数据库中用 Playwright 渲染工作台，以模拟 Electron 桥发送事件。基线复现空白右栏，修复后 `tests/verify_island_browser_focus_ui.py` 通过。检查交付正文在视口内、原生面板隐藏、空面板最大化后跳转、原标签页和宽度恢复，以及运行中任务和项目面板不受影响。
- `tests/verify_browser_project_scope_ui.py` 和 `tests/verify_in_app_task_island_ui.py` 通过。后者改用任务标识定位缩写标题，长标题场景更新实际展示字段 `display_title`。检查浅色、暗色、Codex 弹层和 390 × 844 截图。未操作真实 macOS 灵动岛。
- `tests/ui_smoke.py` 在基线和修复版本均于第 132 行等待 `#officeNav` 超时，尚未进入本次跳转场景。
- 在基线 `33de27a` 仅叠加本次改动的独立工作树运行 `bash scripts/verify.sh --ci` 通过，Python 共 1639 项，跳过 8 项，用时 400.634 秒。UI 调试环境的端口偏移和禁用探测开关会改变模拟单测的预期，CI 使用默认测试环境。包含其他未提交改动的工作区也通过了跨项目跳转专项测试。
