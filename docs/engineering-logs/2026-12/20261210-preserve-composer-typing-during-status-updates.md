# 2026-12-10 · Vixi / Agent 异步状态更新与路由确认期间保留输入框在途输入

- **适用版本 / 分支**：`v0.1.2` · `feat/veeco-v0.3.0`
- **涉及模块**：`static/app.js`、`static/views.js`、`static/bot.js`、`static/agent.js`、`tests/bot_composer_typing_preserve.test.cjs`、`tests/verify_bot_composer_typing_preserve_ui.py`

## 关键取舍

| 取舍 | 原因与影响 |
| --- | --- |
| 仅在用户点击发送或按回车触发乐观入列（`!opts?._skipOptimisticAppend`）的瞬间清空一次 `#agentInput`，移除异步请求返回后的二次清空 | 用户发出上一条含图/长指令后，在 Vixi 显示「正在看你发的截图，判断对应项目 / 正在为你安排并启动任务」期间往往会立即接着敲下一句；异步 `await api('/api/candidate/run')` 结束或路由确认倒计时接续时若再次执行 `curInp.value = ''`，会直接抹掉用户正在输入的新内容。 |
| `.bot-v4-composer-dock` 原地增量更新改为绕开 `.kb-mention-wrap` / `<textarea id="agentInput">` 真实 DOM 节点 | 过去仅在 `quietPoll` 且模板未变时保留输入框；一旦状态切换触发 `#agentStop` ↔ `#agentSend`、模型选择器禁用态切换或上方弹出 `.bot-route-choice-dock`，整块 `curEl.innerHTML = nextHtml` 重建会销毁正在打字的 `<textarea>`（打断光标选区、撤销栈与中文输入法组词）。改为只增量修补周边浮层、状态芯片与右侧动作按钮组，保持 `<textarea>` 同一 DOM 实例零重建。 |
| `render()` 在 `isChatSending === true` 期间照常读写 `data-draft-scope` 草稿，并在停止/失败回滚时保护已输入的新草稿 | 移除 `views.js` 中 `!isChatSending` 对保存/恢复 `#agentInput` 草稿的拦截；当用户在上一轮尚未返回时已输入新文本再点停止（或请求异常），`hasNewLiveDraft` 守卫保留当前新草稿，防止被旧消息回填覆盖。 |

## 真实踩坑与恢复办法

| 观察 | 根因与防回归措施 |
| --- | --- |
| 首次进入 Vixi 会话、`thread.id` 尚未落库时，`#agentInput` 的 `data-draft-scope` 被误判为 `draft:__global__` 而非 `bot:global` | `renderStandardAgentComposerHtml` 与 `agentView` 原先写为 `isDraftNew = Boolean(thread.isDraft \|\| !thread.id)`；改为 `!isBot && Boolean(thread.isDraft \|\| !thread.id)`，并在 `resolveActiveAgentDraftScope` 中严格按 `rightMode` 与显式 `matterId` 隔离 `bot:global` / `bot:rules` / `bot:matter:*`。 |
| 在输入框敲入含 `/`、`@` 或 `#` 但不构成语义标签的普通文本（如 URL 或 `123/456`）时触发 `ReferenceError: trail is not defined` | `_collectComposerKeywordSpans` 拆分自 `formatKbMentionsHtml` 时残留了 `if (!spans.length) return esc(text) + trail;`；修正为返回空数组 `[]` 并补充 Node 单测锁死。 |
| 已聚焦且原位保留的输入框若在 `render()` 末尾重复执行 `setSelectionRange` 会打断 macOS 中文拼音输入法组词 | 当 `sessionComposerPreserved && document.activeElement === bfEl` 时跳过冗余 `focus()` 与 `setSelectionRange()`，保持原生输入法预编辑态零抖动。 |

## 验证证据

- **离线 / 自动化回归**：
  - `node --test tests/bot_composer_typing_preserve.test.cjs`（覆盖首屏空 `thread.id` 下 `bot:global` 草稿保留、`chat`/`rules`/`matter` 作用域隔离、非语义 `/`/`@`/`#` 文本零异常，以及 `dispatchNewSessionTask` / `render()` / `_botPatchElInPlace` 静态契约）。
  - `PYTHONPATH=. python3 tests/verify_bot_composer_typing_preserve_ui.py`（Playwright 端到端覆盖截图路由思考态连续打字、工作区轮询刷新、阶段跃迁至派发完成、10s 项目归属确认浮层倒计时、中途点击停止按钮保护新草稿，以及桌面暗色/亮色/Codex 皮肤与 `390×844` 移动端真图视觉复核，断言 `sameDomNode === true`、焦点与光标位置 `6` 零跳变、左右对齐偏差 `<= 1.5px`、零裸 `<select>`）。
  - `bash scripts/verify.sh --ci` 全量门禁通过。
- **桌面构建与真机实测**：
  - `npm --prefix desktop/electron run pack:mac` 完成 macOS arm64 `Veeco.app` 真实构建打包，校验 `Contents/Resources/backend/static/{agent,app,views,bot}.js` 与源码完全一致。
  - 本机常驻后端 `127.0.0.1:8765/health` `ok: true`、`Veeco.app` 实窗（`?veeco_shell=1`）已热载入 `_botPatchElInPlace` 增量保留补丁与 `dispatchNewSessionTask` 防误清补丁，实测上方任务执行与状态刷新期间底部输入框连续中文输入零清空、零失焦；`.runtime/workbench.sqlite3` 只读 `PRAGMA integrity_check = ok`。
