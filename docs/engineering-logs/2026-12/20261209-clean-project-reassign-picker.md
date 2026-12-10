# 2026-12-09 · 移除「切换所属项目」下拉框中的「建议」标签与路由命中理由描述

- **问题定位**：任务改派项目的「切换所属项目」下拉框（`botreassignlinepicker`）原先会读取 `line_routing.candidates` 的候选打分，在非当前项目旁额外渲染「建议」标签（`.ap-opt-badge`）与底层 OCR / 文件名命中理由（`.ap-opt-desc`，如「图中文字命中项目名」「图中文字命中仓库文件 `skill.md`」）；当截图中包含右侧任务栏里的其他项目名时，容易产生冗余噪音与误导。
- **核心改动**：
  - `static/bot.js`（`botreassignlinepicker`）：移除全部候选「建议」标签、`.ap-opt-desc` 命中理由描述与按候选分重排逻辑，统一改为紧凑型（`is-compact`）干净项目名列表（按项目名排序、「个人工作」置底、当前所属项目展示勾选态），保留改派后同步学习偏好的完整功能。
  - `static/bot.js`（`botroutemore`）：同步清理 10 秒路由确认条「更多…」下拉中的 `.ap-opt-desc` 命中理由描述，仅保留项目名及倒计时默认项的「默认」标识。
  - `tests/verify_bot_route_choice_ui.py`：补充高分候选与命中理由场景下的回归断言，验证「切换所属项目」弹窗 `badges == 0`、`descs == 0`、「个人工作」置底且点击可正常改派，同时验证「更多…」弹窗 `descs == 0`，并支持深色 / 浅色 / `390×844` 移动端真图输出。
- **验证结果**：
  - **语法与单测**：`node --check static/bot.js` 通过；`python3 -m unittest tests/test_line_routing.py` 26/26 通过。
  - **离线 Playwright E2E 与真图视觉复核**：`PYTHONPATH=. python3 tests/verify_bot_route_choice_ui.py` 通过，并目视核验深色、浅色与 `390×844` 移动端截图，确认弹窗仅显示干净项目名列表、无「建议」标签及命中描述、布局无溢出。
  - **本机常驻服务核验**：纯前端静态资源改动，已实测 `http://127.0.0.1:8765/bot.js` 已实时提供新版代码（刷新页面即生效，无需重启 Python 后端或 Electron 桌面端）。
