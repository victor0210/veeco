# 2026-12-09 — Bot 右侧事项面板整合为统一视图（筛选 Popover + Inbox 信息箱）

## 背景与决策

原 Bot 右侧事项面板顶部常驻三段 Tab 栏（`待处理` / `进行中` / `信息`）：
- `待处理` 与 `进行中` 均属高频事项，切 Tab 查看割裂且占用首屏纵向空间；
- `信息` 属于低频、低优先摘要与静默过滤项，单独占 1/3 大 Tab 视觉权重过高。

按产品拍板调整为：
1. **取消三段 Tab 栏**，默认展示统一的 **`全部`（`tab="all"`）** 视图，合并 `todo` 与 `tracking` 并按轻重缓急直出子分组：`急件` → `卡住 / 超时` → `待拍板` → `待验收` → `执行中` → `未竟追踪` → `等外部回复` → `近期交付`（底部折叠 `已完成`）。
2. **顶栏工具区增加「筛选」与「信息箱（Inbox）」图标**：
   - 筛选图标使用共享 `#apPopover`（`.ap-popover.is-dense.bot-v4-filter-pop`），支持切换 `全部事项` / `仅待处理` / `仅进行中` 及当前非空子分组；仅在应用非默认筛选时展示单行紧凑筛选条并支持一键重置回 `全部`，默认 `全部` 视图零额外占位。
   - 信息箱图标（Inbox）带克制中性计数角标（无刺眼红点），点击切换至低优先 `info` 视图，顶部展示紧凑 `信息箱 | 返回事项` 条，再次点击或点 `返回事项` 恢复原筛选态。
3. **向后兼容**：`/api/bot/v4/workspace` 增量新增 `tab="all"` 与 `counts.all`，保留 `tab="todo" | "tracking" | "info"` 既有契约与默认行为。

## 关键踩坑与修复

- **自定义 Popover 触发器勿复用 `data-picker-trigger`**：全局点击委托会拦截 `[data-picker-trigger]` 并交由 `openApPicker()` 处理（要求内部存在 `.select-pill > select`），若挂在自定义工具按钮上会吞掉 `data-cmd="botv4filterpopover"` 点击事件。移除该属性并在 `_botSyncAttrsCalm` 改为显式匹配 `.bot-v4-filter-btn` 保活 `aria-expanded`。
- **统一视图下保持树形/单任务列对齐**：保留列表级 `listHasTree` 计算，使跨分组的树形多任务行与普通单任务行标题左缘保持 `<= 1px` 像素级垂直对齐。

- **切换筛选/信息箱时立即收起悬停预览卡**：在 `botv4filterpopover` / `botv4filterreset` / `botv4toggleinbox` 入口调用 `hideApPreviewCard()`，避免列表切换瞬间残留旧事项的悬停预览卡片。

## 变更文件

- `workbench/secretary_prep.py`：`build_workspace()` 支持 `tab="all"` 按轻重缓急合并排序与 `counts.all`。
- `static/bot.js`：默认 `botState.tab = 'all'`，取消 `.bot-v4-tabs`，新增顶栏筛选 Popover（`botv4filterpopover` / `botv4filterreset`）与信息箱切换（`botv4toggleinbox`），切换时即时收起悬停预览卡，为 `执行中` 分组补齐标题与状态图标，同步 `sub` 参数查询与跨视图跳转逻辑。
- `static/app.css`：紧凑化顶栏 4 图标工具区（`26px` 等宽对齐）、克制中性 `.bot-tool-badge` / `.bot-tool-dot` 及单行 `.bot-v4-filter-bar` / `.bot-v4-inbox-bar` 样式。
- `tests/test_secretary_v4.py`、`tests/verify_bot_ui.py`：补齐 `tab="all"` 后端优先级分组/子筛选单测，以及含真实信息箱数据（角标 + 摘要/静默分组）、键盘导航、不劫持中心会话、亮/暗双色与 `390×844` 移动端抽屉顶栏无溢出的 Playwright 真图回归。

## 验证结果

- `python3 -m unittest tests/test_secretary_v4.py`：18/18 通过。
- `PYTHONPATH=. python3 tests/verify_bot_ui.py`、`tests/verify_bot_rail_search_ui.py`、`tests/verify_bot_completed_verify_ui.py`：全部通过，真图复核亮/暗统一视图、筛选弹层、信息箱视图与 `390×844` 移动端抽屉顶栏均无溢出或残留浮层。
- `bash scripts/verify.sh --ci`：Hygiene / CSP / 裸 `<select>` / 语法 / 全部 Node 测试通过，Python 单测 564/565 通过（唯一失败为并行改动中的 `test_browser_pool.py::test_electron_main_js_hidden_tab_bounds_and_no_bg_throttling`，与本次 Bot 面板改动无关）。
