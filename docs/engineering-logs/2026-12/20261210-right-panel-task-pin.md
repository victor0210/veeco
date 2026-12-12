# 2026-12-10 · 右侧任务与进度面板单任务置顶（Pin）与双向同步

- **适用版本 / 分支**：`v0.3.0` · `feat/veeco-v0.3.0`
- **涉及模块**：`workbench/store.py`、`workbench/secretary_prep.py`、`static/bot.js`、`static/views.js`、`static/app.js`、`static/app.css`、`tests/test_bot_task_pin.py`、`tests/verify_bot_task_pin_ui.py`

## 关键取舍

| 取舍 | 原因与影响 |
| --- | --- |
| 在右侧任务栏 `#botTaskPanel` 顶部按需渲染可折叠「已置顶」分组（`grp:pinned`），无置顶项时零空间占用 | 让需要长期跟踪的单任务或多阶段 DAG 任务稳定悬停在「待拍板 / 待验收 / 执行中 / 已完成」上方，不增加常驻空白栏或二级 Tab |
| 行尾采用悬停渐显 / 已置顶常驻轻量化图钉按钮（`.bot-row-pin-btn`），悬停已置顶按钮自动切换为取消置顶双态图标，并补齐右键菜单入口 | 遵循克制中性配色与高频操作就地化规范，兼顾单次点击置顶/取消置顶效率与未置顶行右侧元信息零挤压 |
| SQLite `meta` 层实现 `pin:matter:<mid>` 与 `pin:task:<tid>` / `pin:candidate:<cid>` 双向同步，且在 `build_workspace` 中对超出默认 `limit=120` 的已归档置顶事项做保底拉取 | 确保「事项」列表、「最近任务」列表与任务会话详情页的置顶状态完全一致，且单任务自动验收归档或历史已完成数超 120 条后仍可持续置顶追踪 |

## 真实踩坑与恢复办法

| 观察 | 根因与防回归措施 |
| --- | --- |
| 悬停右侧任务行弹出 `#apPreviewCard` 预览卡时，卡片右缘偶发与 `#botTaskPanel` 左边框出现 `1px` 重叠 | `.ap-tooltip` 带有 `transform: scale(.97)` 过渡动画，`showApPreviewCardFor` 在添加 `.is-open` 当帧用 `getBoundingClientRect()` 读取到了缩放态宽度（`349px` 而非布局宽度 `360px`）；改为优先读取不受 CSS `transform` 缩放影响的 `offsetWidth` / `offsetHeight` 后稳定对齐在右栏左侧 `-10px` |
| 「最近任务」行在右侧展示图钉按钮后，长标题会把项目名 `veeco` 挤压截断为 `v.` | `.bot-recent-title` 与 `.bot-recent-meta` 同时为 `flex-basis: auto; flex-shrink: 1`，按内容宽度比例收缩时短项目名被同步压缩；将标题改为 `flex: 1 1 0%`、元信息区改为 `flex: 0 0 auto`（保留 `max-width: 52%`）后长标题优先省略、项目标签完整保留 |

## 验证证据

- **离线 / 自动化回归**：
  - `PYTHONPATH=. python3 -m unittest tests/test_bot_task_pin.py -v`（4 项双向同步、超 120 条归档保底、404 校验与 `/api/pin` 接口单测通过）
  - `PYTHONPATH=. python3 tests/verify_bot_task_pin_ui.py`（覆盖桌面暗色/Codex、桌面亮色右键菜单、「最近任务」双向同步及 `390×844` 移动端抽屉真图断言通过）
  - `bash scripts/verify.sh --ci` 全量静态检查、Node 单测与 614 项 Python 单测回归通过（耗时 115.0s）
- **真机 / 常驻服务实测**：修改涉及 Python 后端（`workbench/store.py`、`workbench/secretary_prep.py`）与前端静态资源，按 `VEECO-OPS-004` 通过脱离父进程的后台延迟重启脚本平滑重启本机 `local.apliot.server` 并核验 `/health` 与 SQLite `PRAGMA integrity_check`。
