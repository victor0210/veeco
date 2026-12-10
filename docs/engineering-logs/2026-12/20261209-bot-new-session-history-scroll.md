# 2026-12-09 · 新会话连续上滑查看历史会话：分页稳态、归属回填与游标降级修复

- **问题根因**：
  1. **历史会话连续流在客户端尚未刷新/重启前未加载新接口**：桌面端运行中页面加载的是旧版静态资源与后端路由，开启新会话后仅渲染当前新 `thread_id`，未挂接 `/api/bot/thread/history` 与会话分隔条，导致历史会话完全无法上滑查看。
  2. **历史分页加载与 `botnewchat` 存在竞态与状态卡滞**：
     - 切换会话或连续触发 `botnewchat` 时，未作废在途 `_loadBotHistoryPage` 请求（无 `reqSeq` 隔离），旧请求返回后不触发重绘或覆盖新请求的 `loading` 状态；接口异常时 `.bot-history-top` 会停留在「正在加载更早会话…」无法重试。
     - 通过发消息等路径先写入 `memberThreads[bid]` 而未同步 `history_meta` 时，`ensureBotThread` / `botnewchat` 缓存分支因 `hasMore === false` 不再拉取历史。
     - `bot.js` 中 `scroll` 监听对 `_chatProgrammaticScrollUntil` 采用一刀切忽略，用户在 160~240ms 程序化滚动窗口内直接拖滚动条至顶部时不会立即触发自动续加载；点击「↑ 加载更早会话」后未按按钮场景做上翻揭露偏移，视觉反馈偏弱。
  3. **后端子 Bot 改名后开新会话遗失历史与缺失游标截断**：
     - `workbench/bot_group.py` `new_member_thread` 与 `workbench/bot_hub.py` `new_bot_thread` 在切换活跃 `thread_id` 前未为旧会话回填 `bot:thread_member:<tid>` 归属标记；若子 Bot 改名后再开新会话，旧会话按标题回退匹配失败而从历史中消失。
     - `read_bot_thread_history` 遇到不在 `hist_threads` 中的 `before_thread_id`（如空会话/未落库会话）直接返回空数组与 `has_more: False`，截断更早全部历史会话。
- **核心改动**：
  - `workbench/bot_hub.py` / `workbench/bot_group.py`：在 `new_bot_thread` 与 `new_member_thread` 切换活跃会话前自动 `INSERT OR IGNORE` 回填旧 `thread_id` 的 `bot:thread:` 与 `bot:thread_member:` 归属元数据；`read_bot_thread_history` 对缺失的 `before_thread_id` 按创建时间优雅降级至更早历史会话而非返回空结果。
  - `static/bot.js`：为 `memberHistory[bid]` 引入 `reqSeq` 与 `metaLoaded`，消除 `botnewchat` / 切线程竞态并在异常时恢复「↑ 加载更早会话」重试按钮；缓存线程分支缺失 `metaLoaded` 时自动补拉首批历史；点击「↑ 加载更早会话」传入 `fromButton: true` 显式置 `_chatUserScrolledUp = true` 并温和上移视口揭露新加载的更早消息；滚动监听改为目标感知的程序化滚动窗口判断（对齐 `static/app.js`）；空新会话分隔条文案升级为「已开启新会话 · 上下文已重置 · 上滑查看历史」。
  - `tests/test_bot_history_scroll.py` / `tests/verify_bot_history_scroll_ui.py`：补齐后端分页/子 Bot 改名归属/缺失游标降级单元测试，以及覆盖 Dark / Light / Mobile (`390×844`) 的 Playwright E2E 与 2× 真图视觉回归。
- **验证结果**：
  - **离线/合成回归**：
    - `PYTHONPATH=. python3 -m unittest tests/test_bot_history_scroll.py -v` 3/3 通过；
    - `python3 tests/verify_bot_history_scroll_ui.py` 通过（覆盖短新会话自动补齐历史、点击 `+` 新会话后上滑不回弹、滚轮与拖至 `scrollTop=0` 续加载、2~3 秒后台轮询稳停、改名子 Bot 跨刷新历史隔离，及 Dark/Light/`390×844` 2× 真图人工核验）；
    - `python3 tests/verify_chat_history_scroll_ui.py` 通过；
    - `bash scripts/verify.sh --ci` 通过。
  - **真机/常驻服务核验**：
    - 后端改动完成后按 `VEECO-OPS-004` 通过脱离父进程的延迟重启脚本自动重启本机常驻服务 `local.apliot.server`，核验 `/health` 与 `.runtime/workbench.sqlite3` 只读 `PRAGMA integrity_check = ok`。
