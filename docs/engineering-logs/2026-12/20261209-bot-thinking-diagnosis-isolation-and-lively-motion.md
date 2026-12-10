# 2026-12-09 · Vixi「正在思考」卡滞根因排查、发送态隔离与活体动效升级

- **适用分支**：`dev/pc`
- **涉及模块**：`static/app.js`、`static/bot.js`、`static/agent.js`、`static/app.css`、`workbench/server.py`、`tests/verify_bot_thinking_animation_ui.py`

## 根因定位

1. **派发前同步多模态路由耗时 + 缺失客户端超时组合 + 失败后二次重跑 LLM**：
   - 发截图或未显式带项目名的消息时，`dispatchNewSessionTask()` 同步等待 `/api/line/route-preview`；当前选中的 Antigravity（`gemini-4-neon-high`）走原生识图 ACP 实测耗时 ~15.2s（冷启动/大图可达 22s 超时 + 2s 本地 OCR 回落）。
   - `api()` 在传入自定义 `opts.signal`（`agentChatAbort.signal`）时跳过了默认 `AbortSignal.timeout`，导致连接重置或远端卡住时无前端超时兜底；且 `route-preview` 超时/异常后 `/api/candidate/run` 又以 `allow_llm=True` 二次调用多模态路由。
2. **全局 `isChatSending` 跨 Bot / 跨会话泄漏与乐观消息被覆盖**：
   - `static/bot.js` 与 `static/agent.js` 直接读取单一全局布尔 `isChatSending`，导致在其他 Bot、事项详情或通用对话发送时，Vixi 对话区与底部发送钮仍显示「Vixi 正在思考…」与停止按钮，且下方无用户新气泡。
   - `ensureBotThread()` 在发送进行中刷新线程时会直接用服务端历史覆盖本地 `pending-*` 乐观用户气泡；`resolveBotRouteChoice()` 的 `_skipOptimisticAppend` 亦未校验当前线程末尾是否仍保留乐观气泡。
3. **前端思考态缺少阶段进度与动态反馈**：
   - `static/app.js` 已埋点调用 `setBotThinkingPhase()` / `clearBotThinkingState()`，但 `static/bot.js` 尚未定义实现，界面退化为静态文本 `Vixi 正在思考…`，长耗时分析期缺少小动物动作与文字推进感。

## 关键改动

- **超时组合与防双次路由**（`static/app.js`、`workbench/server.py`）：
  - `api()` 支持 `opts.timeoutMs` 并通过 `AbortSignal.any([opts.signal, AbortSignal.timeout(...)])`（附 `AbortController` 回退）同时保留手动停止与超时兜底；`/api/line/route-preview` 设定 `26s` 客户端上限；
  - `route-preview` 超时/失败（非用户手动停止）时透传 `route_preview_attempted: true`，`workbench/server.py` 在 `/api/candidate` / `/api/candidate/run` 降级为 `allow_llm=False`（本地词法 + OCR 兜底），避免二次 22s 阻塞。
- **发送态作用域隔离与乐观气泡保护**（`static/bot.js`、`static/agent.js`、`static/app.js`）：
  - `botState.thinking` 记录 `targetBotId` / `targetMatterId` / `targetThreadId` / `phase` / `startedAt`；新增 `_isBotThinkingMatch()` 与 `isBotThinkingForCurrentView()`，仅在目标 Bot / 事项视图渲染思考行与停止按钮；
  - `ensureBotThread()` 在当前 Bot 思考中合并服务端消息时保留尚未落库的 `pending-*` 乐观用户气泡；`dispatchNewSessionTask()` 在 `_skipOptimisticAppend` 时若乐观气泡丢失会自动补回。
- **小动物活体思考动效 + 分阶段轮播动态文案**（`static/bot.js`、`static/app.css`）：
  - 实现 `setBotThinkingPhase()` / `clearBotThinkingState()` / `_syncBotThinkingDom()`（1s 就地刷新，不重绘整页）；覆盖 `route_vision` / `route_text` / `upload` / `dispatch` / `record` / `followup` / `chat` 七种阶段，长耗时每 ~3.2s 循环轮播贴心提示（不卡死在最后一句）并从第 3 秒起显示 `tabular-nums` 实计秒数胶囊；
  - 思考行小动物升级为 `28px` 活体容器（`bot-mascot-think-hop` 轻跳歪头弹性动画 + `bot-mascot-think-shadow` 呼吸地影 + `bot-thinking-orbit` 上浮思考泡泡 + `-motion.webp` 活体头像），文字配扫光 shimmer、切换轻浮入场与三点波浪动效；`_botPatchElInPlace()` 保护动效节点免受轮询重置；完整支持 `prefers-reduced-motion: reduce`。

## 验证结果

- **离线/合成回归**：
  - `tests/verify_bot_thinking_animation_ui.py` 通过（覆盖后端 `route_preview_attempted` 防二次 LLM、跨页/跨 Bot 隔离、阶段与轮播文案、实计秒数、`ensureBotThread` 保留乐观气泡、小动物动效与深色/浅色/`390×844` 移动端真图视觉复核，零溢出、零控制台报错）；
  - `tests/verify_bot_route_choice_ui.py`、`tests/test_line_routing.py`、`tests/test_bot_hub.py`（32/32）与 `bash scripts/verify.sh --ci` 门禁复核通过。
- **本机服务与真机基准**：
  - 实测本机 Antigravity 多模态识图路由耗时 `15.2s`（本地 Apple Vision OCR `1.8s`），确认长耗时归因；
  - 按 `VEECO-OPS-004` 通过脱离父进程的后台延迟脚本自动重启 `local.apliot.server`，使 `workbench/server.py` 改动即时生效。
