# 2026-12-07 · `⌘K` 快速跳转支持聊天记录全文检索与消息直达

- **适用版本 / 分支**：`v0.1.2` · `dev/pc`
- **涉及模块**：`workbench/chat_search.py`、`workbench/server.py`、`static/views.js`、`static/app.js`、`static/agent.js`、`static/app.css`、`tests/test_chat_search.py`、`tests/verify_chat_search_ui.py`

## 关键取舍

| 取舍 | 原因与影响 |
| --- | --- |
| 新增只读检索模块 [workbench/chat_search.py](../../../workbench/chat_search.py) 与 `GET /api/search/chats` | 兼容现有 SQLite Schema，不做 FTS5 建表/迁移（满足 `VEECO-COLLAB-003` 随时无损回切 `master`），同时覆盖 `agent_threads`、`agent_messages`、任务 `events`（`turn_user`/`turn_assistant`/用户 `material`）、`candidates` 与 `deliveries`。 |
| SQL `LIKE` 预筛选 + Python 二次清洗与匹配 | JSON 转义字符与非 ASCII 大小写折叠在 SQLite `LIKE` 下存在盲区；仅对安全 token 走 `LIKE ... ESCAPE '\'` 预筛，再在 Python 剥离 `延续参考对话/任务`、`[veeco-ui-annotations]`、`[附带上下文]`、`[VEECO_SUMMARY]`/`[VEECO_QUESTION]` 与系统 `material` 噪音后精准评分与截取摘要，避免内部标记污染检索或泄漏到片段。 |
| 保留 `⌘K` 本地即时匹配并追加防抖异步聊天结果 | 本地页面/快捷指令 0ms 响应且保留原按钮可达性名称（确保 `ui_smoke.py` 与 `verify_notch_auto_expand_ui.py` 兼容）；防抖 `160ms` 拉取服务端结果并以实体键去重，同时补齐 `当前项目` / `全部项目` 一键切换与方向键/`Enter` 导航。 |
| 命中后直达对应轮次或消息锚点 | 为 Agent 消息补齐 `data-msg-id` 属性并提取共用滚动闪亮函数 `_scrollAndFlashElement`，修复 `case 'thread'` 切换前未关闭 `#modal` / 移动端抽屉的遗漏，点击结果可直接跳至对应任务轮次（`ses-r-<n>` / `ses-sup-<id>`）或对话消息。 |
| 顶置 Command Palette 精修与全皮肤对齐 | 去重闲置 `页面导航` 重复角标并补齐 `最近会话` 相对时间；移除选中项硬边与左竖线改用柔和背景与微型 `↵` 键帽；补齐浅色主题下 `data-bubble-skin="codex"` 完整暗色面板变量覆盖；移动端以环形清空钮 + `取消` 取代双 `×` 图标，并在无项目筛选条时保留结果计数。 |

## 真实踩坑与防回归措施

| 观察 | 根因与防回归措施 |
| --- | --- |
| 切换 `全部项目` 按钮截图时曾出现短暂灰底灰字 | `.jump-scope-btn` 带有 `140ms` 背景色过渡且 `.is-active:hover` 未显式锁定反色样式；已移除该过渡并显式合并 `.jump-scope-btn.is-active, .jump-scope-btn.is-active:hover` 规则，切换即刻反白清晰。 |
| 多轮任务后 `candidates.body` 会被最新追问覆盖 | 早轮问答仅留在 `events`（`turn_user` / `turn_assistant`）；检索先遍历 `events` 保留精确轮次锚点并通过归一化指纹去重，避免 `candidates.body` / `deliveries.body` 兜底重复计数。 |
| 补充材料标签未显示、连续开关 `⌘K` 丢检索、方向键被静止光标拉回 | 后端 `material` 事件返回 `source: "supplement"` 而前端仅判 `'material'`，改为兼容二者；连续开关 `<dialog>` 时旧异步 `close` 事件会在重开后触发 `cleanup()` 清掉防抖定时器，改为按 `modal.open && modal._jumpToken` 守卫；列表重排时静止指针触发 `mouseover` 会将 `ArrowDown` 焦点拉回首项，改为坐标去重的 `mousemove` 监听。 |
| 移动端首条结果仍出现暗色选中外框 | `@media(max-width:760px)` 下通用 `.is-jump-active` 优先级低于 `html[data-theme="dark"]` 选择器；提高移动端重置规则优先级并排除 `.is-candidate` 琥珀图标底色，消除触屏端首行误高亮。 |

## 验证证据

- **离线 / 自动化回归**：
  - `PYTHONPATH=. python3 -m unittest tests/test_chat_search.py -v`：6 项单测全部通过（覆盖 Agent 对话/briefing 过滤、多轮任务早轮检索与补料、系统尾注/协议块过滤、忽略/归档/组织线隔离、`GET /api/search/chats` 鉴权与参数）。
  - `PYTHONPATH=. APLIOT_DISABLE_REMOTE_ACCESS=1 APLIOT_DISABLE_UPDATE_CHECK=1 python3 tests/verify_chat_search_ui.py`：Playwright 桌面端（浅色 / 暗色 / 浅色底座下 Codex 皮肤 / 跨线切换 / 补充材料标签 / 键盘导航与连续 5 次稳定性复验 / 原 `⌘K` 顶置与 `"目标"` 兼容）与移动端（`390×844` 浅色 / 暗色 / `取消` 按钮 / 零横向溢出）全部通过，并完成 7 张真图视觉复核。
  - `PYTHONPATH=. APLIOT_DISABLE_REMOTE_ACCESS=1 APLIOT_DISABLE_UPDATE_CHECK=1 python3 tests/verify_notch_auto_expand_ui.py`：通过（`ALL_NOTCH_AUTO_EXPAND_CHECKS_PASSED`）。
  - `bash scripts/verify.sh --ci`：通过（Python 79 文件、JS/MJS 36 文件、Node 测试 35 项、Python unittest 376 项全部通过）。
- **真机 / 常驻服务实测**：
  - `.runtime/workbench.sqlite3` 只读 `PRAGMA integrity_check = ok`；本机常驻 `local.apliot.server`（`http://127.0.0.1:8765/health` 返回 `ok: true`）实时动态返回最新 `static/views.js` 与 `static/app.css`（无需重启 Python 进程，页面刷新即可生效）。
