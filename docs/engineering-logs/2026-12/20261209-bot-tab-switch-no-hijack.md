# Bot 右侧面板切 Tab 不再劫持主视图（方案 A 落地）

- 日期：`2026-12-09`
- 分支：`dev/pc`（`direct` 模式）
- 涉及文件：`static/bot.js`、`static/app.css`、`static/app.js`、`tests/verify_bot_task_followup_ui.py`、`tests/verify_bot_ui.py`、`tests/verify_bot_collab_dag_ui.py`、`tests/verify_bot_single_task_live_ui.py`、`tests/verify_bot_core_fusion_ui.py`、`tests/verify_bot_panel_ux_ui.py`

## 1. 问题与决策

- **原现象**：在 Bot 对话视图下点击右侧任务面板「进行中」Tab（`botv4tab`）时，`handleBotCommand` 直接将 `botState.rightMode` 改写为 `'tracking'` 并清空 `selectedMatterId`，随后 `loadBotWorkspace()` 自动选中首个多任务 DAG 或顶条进行中事项，强制把中间主视图从 Bot 对话劫持为任务实施输出；此外从 `rules` / `overview` / `task` 或正在阅读的事项切往其他 Tab 时也会被清掉当前焦点，后台静默轮询在跨 Tab 时同样存在误劫持风险。
- **用户拍板（方案 A）**：右侧面板「待处理 / 进行中 / 信息」仅切换列表过滤视角，绝不劫持中间主视图；仅在用户显式点击具体任务行或子阶段节点时，才进入对应任务实施输出 / DAG 视图；展开多阶段任务树小箭头（`bottogglemattertree`）也保持停留在当前主视图以便顺手扫一眼阶段进度。
- **中段追加优化（Bot 对话任务状态栏）**：
  1. 所属项目切换按钮（`.bot-task-followup-line`）原本无边框与切换图标，静息态像纯文本难以察觉可点击；改为胶囊触发器样式（前置文件夹图标 / 低置信琥珀圆点 + 项目名 + 旋转下拉箭头，同步修复打开 `#apPopover` 时 `_apOpenTrigger` 绑定以在 Esc/外部点击时复位 `aria-expanded`；单任务详情顶栏 `.bot-core-proj-chip` 同类巡检补齐下拉箭头）。
  2. 追问按钮（`.bot-task-followup-reply`）由 `↩ 追问` 文字按钮收敛为紧凑消息气泡纯图标按钮（保留 `aria-label` 与 `title` 提示，同步统一底部定向追问芯片图标）。
  3. 任务摘要文字提前截断并留白根因在于前端创建任务时 `static/app.js` 将标题硬截断在 36 字符（`firstLine.slice(0, 35) + '…'`），导致字符串短于状态栏可用宽度而在 `>` 前留下大片空白；新增 `_botFollowupDisplayTitle()` 自动从 `body_excerpt`/`body` 还原被自动截断的完整首行供 CSS `text-overflow: ellipsis` 撑满可用宽度，并将 `static/app.js` 会话建卡标题上限提升至 80 字符（与 `bot_hub.py` 一致）。

## 2. 关键改动

1. **`static/bot.js`**：
   - `botv4tab` 仅更新 `botState.tab` 与 `botState.sub = 'all'`，并以 `{ keepSelection: true }` 调用 `loadBotWorkspace(true)`，不再修改 `rightMode`、`selectedMatterId`、`selectedNodeId` 或 `activeDetail`。
   - `loadBotWorkspace()` 移除「`botState.tab === 'tracking'` 自动抢选首条任务」逻辑：仅在当前处于 `matter`/`tracking` 且无选中事项时兜底回退 `'chat'`，仅在显式验收/归档（`opts.activeOnly === true`）且仍处于同桶 Tab 时顺移下一待办（跨 Tab 验收/归档或列表已空则回退 `'chat'`），后台轮询与右侧搜索（`botV4SearchInput` / `botv4togglesearch` / `botv4searchclear`）均不打断当前主视图。
   - 收紧 `_isBotMatterTreeExpanded`、行选中态 `isSel`、`hasSelectedCompleted` 与 `botselectmatter` 的已选中判定，仅当 `rightMode` 为 `'matter'` 或 `'tracking'` 时高亮选中行。
   - 新增 `_botFollowupDisplayTitle()` 还原历史/截断任务的完整首行摘要；更新 `_botReplyIcoSvg()` 为消息气泡图标并移除 `.bot-task-followup-reply` 内联「追问」文本；为 `.bot-task-followup-line` 与 `.bot-core-proj-chip` 补齐切换下拉箭头并在打开 `#apPopover` 时同步 `_apOpenTrigger`。
2. **`static/app.css` & `static/app.js`**：
   - `.bot-task-followup-line` 增加中性胶囊边框、底色对比、前置图标与展开旋转箭头；`.bot-task-followup-reply` 收敛为 30×30（窄屏 36×36）纯图标按钮并压缩右侧占位；窄屏（`<= 760px`）隐藏项目芯片文件夹图标仅留标签与下拉箭头，为摘要文字释放更多宽度。
   - `static/app.js` 会话新建任务标题上限由 36 字符调整为 80 字符。
3. **Playwright E2E 回归更新**：
   - 更新并扩展 `tests/verify_bot_task_followup_ui.py`、`tests/verify_bot_ui.py`、`tests/verify_bot_collab_dag_ui.py`、`tests/verify_bot_single_task_live_ui.py`、`tests/verify_bot_core_fusion_ui.py`、`tests/verify_bot_panel_ux_ui.py`，显式断言：切换 Tab 不劫持主视图、项目胶囊带图标与下拉箭头且 Esc 可复位 `aria-expanded`、追问按钮为纯消息气泡图标、截断标题可从 `body_excerpt` 还原并充分占满桌面与移动端宽度。

## 3. 验证证据

- **离线/合成回归**：
  - `node --check static/bot.js && node --check static/app.js`：通过。
  - 8 套 Bot Playwright E2E（`verify_bot_task_followup_ui`、`verify_bot_panel_ux_ui`、`verify_bot_collab_dag_ui`、`verify_bot_single_task_live_ui`、`verify_bot_core_fusion_ui`、`verify_bot_completed_verify_ui`、`verify_bot_group_ui`、`verify_bot_ui`）：全部通过，并完成深色 / 浅色 / `390×844` 移动端真图视觉复核。
  - `bash scripts/verify.sh --ci`：通过。
- **本机常驻服务核验**：
  - `http://127.0.0.1:8765/bot.js`、`http://127.0.0.1:8765/app.css`、`http://127.0.0.1:8765/app.js` 直接从磁盘静态返回最新改动（前端刷新页面即可生效）。
