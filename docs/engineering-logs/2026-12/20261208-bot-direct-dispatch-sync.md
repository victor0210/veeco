# Veeco Bot 直接提交任务后同步展示到「推进中」与竞态防护

- **日期**：2026-12-08
- **分支**：`dev/pc`
- **关联现象**：用户在 Veeco Bot 输入框直接提交任务后，任务已出现在 Agent 工作台，但 Bot 左侧栏仍停留在「待处理」且未刷新，右侧也继续停留在旧聚焦事项，看不到刚提交的新任务。

## 根因定位

1. **后端同步缺失**：`POST /api/bot/thread/record-task` 此前只把任务卡片写入全局自由对话线程（`botState.thread`）并返回旧版 `overview`，未调用 `secretary_prep.sync_matters_from_sources()` 同步写入 `bot_matters`，也未返回新同步的 `matter` 记录。
2. **前端未切桶与未聚焦新事项**：`dispatchNewSessionTask`（`static/app.js`）在 Bot 模式下仅调用 `render()`，没有触发 `loadBotWorkspace(true)` 刷新 v4 左侧栏，也没有从「待处理（`todo`）」自动切换到「推进中（`tracking`）」并选中新任务对应的事项。
3. **后台轮询竞态**：`loadBotWorkspace` / `loadBotMatterDetail`（`static/bot.js`）缺少请求序号（`_botWsSeq` / `_botDetailSeq`），若提交瞬间仍有旧 `tab=todo` 刷新在途，旧响应返回后会覆盖 `botState.selectedMatterId`。

## 修复方案

- [workbench/server.py](../../../workbench/server.py)：`POST /api/bot/thread/record-task` 内触发 `secretary_prep.sync_matters_from_sources()` 并回传 `matter` 对象。
- [workbench/secretary_prep.py](../../../workbench/secretary_prep.py) & [static/bot.js](../../../static/bot.js)：为单任务「推进中」事项补齐「打开完整会话（`open_task`）」按钮；为 `loadBotWorkspace` 与 `loadBotMatterDetail` 加上递增序号防旧响应覆盖，并同步清理 `dispatchNewSessionTask` 中的单轮模型覆盖 `turnModelOverride`。
- [static/app.js](../../../static/app.js)：Bot 直接提交任务后，按返回的 `matter` 自动切到「推进中（`tracking`）」（未确认草案切至「待处理（`todo`）」），如被工作线筛选隐藏则切至目标线，刷新左侧列表并打开新事项详情。

## 验证证据

- `python3 -m unittest tests/test_secretary_v4.py tests/test_bot_hub.py -v`：13/13 通过（含 `test_record_task_in_bot_thread_syncs_and_returns_matter`）。
- `PYTHONPATH=. python3 tests/verify_bot_ui.py`：通过（含直接提交任务后自动切「推进中」并高亮新事项的真图自检 `10-bot-v4-direct-dispatch-tracking.png`）。
- 实库核验：`.runtime/workbench.sqlite3` 中原提交任务 `390c4cfb51d8fc7c843e104e` 已同步为 `bot_matters` 记录 `mat_feee479434ee`（`bucket='tracking'`, `sub_bucket='running'`）。
