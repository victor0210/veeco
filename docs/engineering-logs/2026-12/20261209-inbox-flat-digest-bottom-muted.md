# 2026-12-09 · 信息箱（Inbox）「信息摘要」永久平铺 + 底部独立「已静默过滤」

- **适用版本 / 分支**：`v0.1.2` · `dev/pc`
- **涉及模块**：`static/bot.js`、`static/app.css`、`tests/verify_bot_ui.py`、`tests/verify_bot_inbox_flat_ui.py`

## 关键取舍

| 取舍 | 原因与影响 |
| --- | --- |
| 信息箱内 `digest` 分组永远无分组头平铺（`isHeadless = isInbox && grp.id === 'digest'`） | 顶部已有紧凑信息箱条 `信息箱 <总数> \| 返回事项`，再叠加 `信息摘要` 分组头与重复计数造成双层冗余；改为始终无头直出列表且禁止折叠（`bottogglegrp` 忽略 `digest`），首屏直接呈现信息条目。 |
| 仅在底部保留独立的 `已静默过滤`（`muted`）可折叠分组与细分隔线 | 保持低噪过滤项与常规信息摘要的层级边界；通过 `.bot-v4-grp.is-muted-grp:not(:first-child)` 仅在上方存在摘要条目时绘制 `1px` 顶分隔线，当仅有静默项时无多余顶边框。 |
| 后端 `/api/bot/v4/workspace` 保持既有 `groups` 顺序与结构不变 | `workbench/secretary_prep.py` 维持 `digest` 在前、`muted` 在后，避免破坏旧版移动端与 API 契约（`VEECO-COLLAB-003`）。 |

## 真实踩坑与恢复办法

| 观察 | 根因与防回归措施 |
| --- | --- |
| `verify_bot_inbox_flat_ui.py` 在 `390×844` 移动端用例超时 | 移动端左侧栏按钮隐藏且事项抽屉触发按钮为 `.bot-mob-rail-btn`（`data-cmd="botmobrail"`），用例原直接点击隐藏的桌面导航按钮并查找不存在的 `botmobrailopen`；改为先点击 `[data-cmd="mopendrawer"]` 打开移动菜单进入 Bot，再点击 `.bot-mob-rail-btn` 展开右侧事项抽屉。 |

## 验证证据

- **离线 / 自动化回归**：
  - `node --check static/bot.js`：通过（零语法错误，diff 零内联 `style=` / `data:` / `blob:` / 裸 `<select>`）。
  - `python3 -m unittest tests/test_secretary_v4.py`：18/18 通过（4.1s）。
  - `PYTHONPATH=. python3 tests/verify_bot_inbox_flat_ui.py`：5/5 场景全部通过（纯摘要暗色、摘要+静默暗色/亮色、纯静默暗色、`390×844` 移动端抽屉），含 `digest` 不可折叠与 `muted` 可折叠交互断言及真图视觉复核。
  - `PYTHONPATH=. python3 tests/verify_bot_ui.py`：通过（含信息箱平铺与底部静默分组 DOM/样式断言与亮色真图复核）。
- **真机 / 常驻服务实测**：
  - 核验本机常驻服务 `http://127.0.0.1:8765/health` 健康，且 `/bot.js` 与 `/app.css` 已直出最新磁盘版本（`Cache-Control: no-store`，静态资源改动无需重启后端进程）。
