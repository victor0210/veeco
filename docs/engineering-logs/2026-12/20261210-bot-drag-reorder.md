# 2026-12-10 · 支持拖拽调整 Bot 排布顺序与持久化同步

- **适用版本 / 分支**：`v0.1.2` · `feat/veeco-v0.3.0`
- **涉及模块**：`workbench/bot_group.py`、`workbench/server.py`、`static/bot.js`、`static/views.js`、`static/app.css`、`tests/test_bot_group_reorder.py`、`tests/verify_bot_reorder_ui.py`

## 关键取舍

| 取舍 | 原因与影响 |
| --- | --- |
| 主 Bot（`master` / `is_master=1`）始终固定置顶（`sort_order=0`），仅子 Bot（`>= 2` 个时）开放自由拖拽排序 | 符合 `64px` 统一左侧栏「置顶主 Bot + 分割线下方子 Bot 序列」的信息层级，避免主统筹入口被误拖移位；新建子 Bot 仍默认插入主 Bot 下方第 1 位，同时无损顺延其余子 Bot 的既有自定义顺序。 |
| 统一基于 Pointer Events + `translate3d` 位移动画实现三端入口拖拽（左侧 `64px` 窄栏直接按住拖拽 `>= 5px` 触发、全组总览网格卡片与移动端 `390×844` 抽屉提供六点拖拽手柄），并补充 `Escape` 取消与 `Alt + ↑/↓` 键盘无障碍调序 | 摒弃原生 HTML5 Drag & Drop 在 Electron / macOS WebKit 下常见的半透明幽灵残影与特写 WebP 头像图片误触发浏览器原生拖图问题；轻点（位移 `< 5px`）保持零延迟切换会话，拖拽释放后自动抑制误触点击切换与悬停卡片闪现。 |
| 复用现有 `bot_group_members.sort_order` 列新增 `POST /api/bot/group/reorder`，乐观更新本地缓存与 `⌘2..⌘9` 快捷键序号，并在拖拽期间挂起后台轮询对 `#sidebar` 的 DOM 重绘 | 严格遵守 `VEECO-COLLAB-003`（零破坏性 Schema 变更，直接兼容旧库与 iOS/Android `GET /api/bot/group` 顺序读取）；拖拽落点后通过 `_patchSidebarContainer` 原地移动节点，特写头像零闪烁、零重新解码。 |

## 真实踩坑与恢复办法

| 观察 | 根因与防回归措施 |
| --- | --- |
| 拖拽释放瞬间鼠标仍停留在原坐标时，左侧栏会延迟弹出 `#apBotHoverCard` 悬停预览卡 | `pointerdown` 记录的抑制坐标是起拖点，松手点位移已超过 `6px` 阈值，`pointercapture` 释放后触发 `pointerover` 被误判为新悬停；在 `_finishBotSortDrag` 落点释放前将 `suppressBotHoverOnPointerDown` 刷新至松手坐标，静止松手不再误弹悬停卡。 |
| 特写动态头像（`.bot-closeup-avatar > img`）在 WebKit/Electron 下按住拖动可能触发原生图片拖拽或残留空 `style=""` 属性 | 为特写头像补充 `draggable="false"` 与 `-webkit-user-drag: none; user-select: none;`，并在清理 `--bot-drag-*` / `--bot-shift-*` CSS 变量后移除空 `style` 属性，通过 Playwright E2E 断言零残留内联 `style`。 |

## 验证证据

- **离线 / 自动化回归**：
  - `python3 -m unittest tests/test_bot_group_reorder.py tests/test_bot_group.py`（覆盖主 Bot 置顶保护、子 Bot 全量/增量重排、新建子 Bot 顺延既有自定义顺序、非法参数/归档成员校验、`/api/bot/v4/workspace` ETag 失效与 `/api/state` 首屏名册顺序同步）
  - `python3 tests/verify_bot_reorder_ui.py`（真实 Chromium 覆盖左侧 `64px` 栏轻点不误排、主 Bot 禁拖、子 Bot 跨位拖拽让位动画、`⌘2` 快捷键即时重映射、刷新持久化、`Escape` 取消、`Alt + ↓` 键盘调序、全组总览网格手柄拖拽及 `390×844` 移动端抽屉手柄拖拽，零控制台/页面错误，亮/暗/移动端真图复核通过）
  - `bash scripts/verify.sh --ci`
