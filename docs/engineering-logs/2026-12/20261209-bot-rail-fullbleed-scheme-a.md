# 2026-12-09 · 左侧 Bot 栏与弹窗头像全站满铺化（方案 A）及焦点竞态修复

- **适用版本 / 分支**：`dev/pc`
- **涉及模块**：`static/app.css`、`static/bot.js`、`tests/verify_bot_group_ui.py`

## 关键取舍

| 取舍 | 原因与影响 |
| --- | --- |
| 左侧 Bot Rail 与新建/编辑/名称弹窗统一采用**方案 A（近景头像 100% 满铺 + 保留全彩 + 选中放大与双层细聚焦环）** | 彻底去掉按钮原有的浅/深灰底容器边框，解决图标与底色冲突观感；通过未选中 → 悬停 → 选中的尺寸、透明度、圆角递进（`scale(0.88)/0.8/13px` → `scale(0.95)/0.96/12px` → `scale(1)/1/11px`）配合左侧 `3px` 指示条与 `2px / 3.5px`（移动端 `1.5px / 3px`）双层聚焦环清晰区分当前 Bot |
| 旧版非近景 SVG 头像（`:not(.bot-closeup-avatar)`）保留内边距与柔和底色兜底 | 兼容历史 `star4` / `cloud` 等透明底 SVG，避免去掉灰框后旧头像在暗/浅色下失去边界 |
| 弹窗头像按钮 `:focus-visible` 统一使用 `var(--bot-ink)` 焦点环 | 与左侧 Bot Rail 及新建/编辑弹窗 20 格头像的键盘焦点对比度保持一致（浅色模式下清晰可见），`:hover` 保持柔和 `var(--bot-ink-2)` |

## 真实踩坑与恢复办法

| 观察 | 根因与防回归措施 |
| --- | --- |
| 打开「Bot 名称与上下文」弹窗后若快速用键盘切到头像按钮，焦点会在 20ms 后被强行抢回名称输入框，导致 `tests/verify_bot_group_ui.py` 偶发断言失败 | `_openBotProfileModal` 的 `setTimeout(..., 20)` 无条件调用 `nameInp.focus()`。新增 `shouldAutoFocusModalField()` 守卫，仅当焦点尚未进入弹窗内其他控件时才自动聚焦；同时在 E2E 中等待默认聚焦完成后再 `Shift+Tab` 验证 `:focus-visible`（同时覆盖近景头像与旧版 SVG 头像） |
| 名称弹窗中旧版非近景 SVG 头像的 `:focus-visible` 曾被全局 `button:focus-visible { outline: none }` 吞掉 | 为通用 `.bot-profile-avatar-btn:focus-visible` 补齐 `1.5px / 3px` 双层聚焦环，并在 `tests/verify_bot_group_ui.py` 中新增旧版头像（`VMEG 客诉`）侧栏回退样式与名称弹窗焦点环回归断言 |

## 验证证据

- **静态门禁与单测**：`node --check static/bot.js`、`python3 -m py_compile tests/verify_bot_group_ui.py`、`static/app.css` 大括号闭合（10245 对）与零 `data:`/`blob:` URL 扫描通过；`tests/test_bot_group.py`（9/9）通过。
- **离线 Playwright 端到端与真图复核**：`tests/verify_bot_group_ui.py`、`tests/verify_bot_panel_ux_ui.py`、`tests/verify_bot_ui.py` 全量通过（零 Console/PageError），覆盖桌面深/浅色、新建/编辑 20 格满铺、名称弹窗近景与旧版头像键盘焦点环、全组总览与 `390×844` 移动端。
- **本机常驻服务实测**：纯静态前端改动，`http://127.0.0.1:8765/health` 正常，`/app.css` 与 `/bot.js` 已实时返回最新代码，无需重启后端进程。
