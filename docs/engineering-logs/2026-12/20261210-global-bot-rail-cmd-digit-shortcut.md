# 2026-12-10 · 修复进入定时任务等非 Bot 子页面后 `⌘ + 数字` 无法切换 Bot

- **适用版本 / 分支**：`v0.1.2` · `feat/veeco-v0.3.0`
- **涉及模块**：`static/bot.js`、`static/app.css`、`tests/verify_bot_shortcut_ui.py`

## 关键取舍

| 取舍 | 原因与影响 |
| --- | --- |
| 将 `⌘ + 1..9`（非 macOS 为 `Ctrl + 1..9`）与长按 `⌘` 显示角标的作用域从 `page === 'bot' \|\| 'today'` 提升为「统一左侧 `.bot-group-rail` 可见且无阻塞弹窗/设置遮罩的全桌面视图」 | 合并单侧边栏（`6809a16`）后，定时任务（`schedules`）、工作流、会话等桌面子页面均常驻渲染统一 `.bot-group-rail`；快捷键应与点击左侧 Bot 头像行为完全一致，同时保留无修饰键的 `1..5` / `Escape` 路由选择快捷键仅在 Bot 页内生效，零键位冲突。 |
| 非 Bot 页按 `⌘ + 当前记录的 activeBotId`（如原本在主 Bot 进入定时任务后再按 `⌘1`）同样触发 `_selectBotMember` 跳回对应 Bot | 进入定时任务后 `botState.activeBotId` 仍保留原值；补充 `!onBotPage` 判定后，`⌘1` 与点击主 Bot 头像一样可立即从定时任务切回主 Bot 会话。 |
| 从定时任务等页面的底部上下文输入框（`.ctx-agent-input`）触发 `⌘ + 数字` 时平滑接力焦点至目标 Bot `#agentInput` 并保留原页面草稿 | 兼顾非输入态不强抢焦点与输入态跨页面切换后可继续直接打字的体验。 |

## 真实踩坑与恢复办法

| 观察 | 根因与防回归措施 |
| --- | --- |
| 进入「定时任务」页面后按 `⌘ + 1..9` 无响应，长按 `⌘` 也不显示 `1..N` 键帽角标 | ① `static/bot.js` 全局 `keydown` 顶部存在 `page !== 'bot' && page !== 'today'` 早退拦截；② 快捷键委托原本仅在 `postRenderBotWorkspace()` 内延迟注册，冷启动直接恢复到 `schedules` 页时未绑定监听；③ 同 Bot 返回缺少 `!onBotPage` 条件。现已抽离 `_ensureBotGlobalRailBindings()` 在脚本加载与侧栏渲染时幂等注册，并补齐冷启动恢复到 `schedules` 页的 Playwright E2E 断言。 |
| 亮色主题叠加 `.skin-codex` 时，统一左侧栏底部工具图标对比度偏低 | `#sidebar` 的暗色/Codex `--bot-ink` / `--bot-ink-2` 误引用了 `:root` 亮色 `--ink`，已在 `static/app.css` 显式对齐暗色侧栏色阶并通过真图复核。 |

## 验证证据

- **离线 / 自动化回归**：
  - `PYTHONPATH=. python3 tests/verify_bot_shortcut_ui.py`（覆盖定时任务页长按 `⌘` 角标、`⌘1` 同 Bot 返回、`⌘3` 跨 Bot 切换、底部定时输入框草稿保留与焦点接力、新建定时弹窗拦截、冷启动直接恢复 `schedules` 页切换，以及亮色/暗色/Codex/移动端 `390×844` 真图复核）
  - `PYTHONPATH=. python3 tests/verify_unified_rail_and_settings_menu_ui.py`
  - `bash scripts/verify.sh --ci`
- **真机 / 桌面端构建实测**：执行 `npm --prefix desktop/electron run pack:mac` 重打包 `Veeco.app`（`mac-arm64`）并自动重启生效，核验 `127.0.0.1:8765/health` 与只读 `PRAGMA integrity_check = ok`。
