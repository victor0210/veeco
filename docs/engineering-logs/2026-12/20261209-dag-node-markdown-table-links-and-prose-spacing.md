# 2026-12-09 DAG 节点交付结果 Markdown 表格/链接保留与正文段落间距修复

## 背景与根因

1. **多节点 DAG 交付结果的 Markdown 表格退化为裸管道文本、全部链接被剥离为纯文本**：
   - `workbench/secretary_graph.py` 中 `get_node_live_snapshot()` 在节点为 `done` 态时仍调用紧凑摘要清洗函数 `_extract_clean_result_summary(cand_src, max_lines=8, max_chars=720)`，而单任务视图 `build_single_task_live()` 已直出完整富文本 Markdown。
   - `_is_raw_log_line()` 中的 `_PURE_PUNCT_RE` 误将 GFM 表格分隔行（如 `|---|---:|---:|`）当作纯标点日志噪音删除，导致前端 `markdown()` 无法识别表格，整张表退化为普通 `| col | col |` 管道文本。
   - `_clean_summary_line()` 将所有 Markdown 链接 `[label](url)`（含 `https://` 网页链接与本地 `/Users/.../file.ts:11` 源码/产物链接）一律剥离成纯文本 `label`，使交付结果中的参考资料与核对文件全部变成不可点击的灰字。
   - 空白行与标题 `#` 前缀被统一剥除，且单行 220 字符与总长 720 字符上限容易腰斩表格或长链接行。
2. **正文 `<p>` 段落间距被 CSS 优先级覆盖归零**：
   - `static/app.css` 中 `.reading p, .cf-prose p { margin: 0 }`（优先级 `(0,1,1)`）覆盖了 `.reading > * + *, .cf-prose > * + * { margin-top: 14px }`（优先级 `(0,1,0)`），导致相邻段落以及表格后段落之间 `margin-top` 为 `0px`，多段文字紧贴成一团。
3. **移动端窄屏（`390×844`）节点状态栏项目路径与状态胶囊重叠**：
   - `@media (max-width: 760px)` 下 `.bot-node-status-left` 仅设置 `flex: 1` 未占满整行，导致状态胶囊与 `.bot-single-proj-tag` 挤压重叠。

## 关键改动

- `workbench/secretary_graph.py`：
  - 新增 `_MD_TABLE_SEP_RE` / `_MD_HR_RE` 与 `_clean_rich_delivery_markdown(raw_text, max_chars=60000)`：完结态（`done`）DAG 节点保留完整 Markdown 结构（GFM 表格与分隔行、可点击 `https://` 链接、可点击本地源码/产物路径链接、标题、代码块、空行与段落），仅过滤前置元开场白、未闭合截断链接与围栏外原始 shell/日志行。
  - 增强 `_clean_summary_line()` 与 `_extract_clean_result_summary()`：运行态/受阻态紧凑摘要同样保留紧邻表头的 GFM 表格分隔行与 `https?://` 可点击链接，避免表格退化或切出孤立分隔行；`file://` 与截断链接仍保持原有安全收敛行为。
- `static/app.css`：
  - 调整 `.reading > * + p` / `.cf-prose > * + p`（及 `.cf-paused-msg.reading > * + p`）优先级以恢复段落 `14px`（暂停消息 `8px`）垂直间距，同时保持紧跟 `.md-h1`–`.md-h4` 的首段 `margin-top: 0` 维持紧凑标题间距。
  - `@media (max-width: 760px)` 下为 `.bot-node-status-left` 补齐 `flex: 1 1 100%`，消除窄屏状态栏重叠。
- `tests/test_secretary_v4.py` & `tests/verify_bot_matter_parity_ui.py`：
  - 补充 `_clean_rich_delivery_markdown`、`_extract_clean_result_summary` 表格/链接保留以及 `done` 态 DAG 节点快照单测；
  - 补充 4 阶段 DAG 交付节点 Playwright E2E 与亮/暗/移动端真图复核，校验 `table.doc-table`（含右对齐列）、可点击 `a.md-link`、可点击 `button.md-file-ref`（含 `:11` 行号）、段间 `margin-top >= 12px`、零裸管道文本与移动端无重叠。

## 验证结果

- `PYTHONPATH=. python3 -m unittest tests/test_secretary_v4.py tests/test_silent_auto_merge.py`：全部通过。
- `PYTHONPATH=. python3 tests/verify_bot_matter_parity_ui.py` 与 `PYTHONPATH=. python3 tests/verify_bot_ui.py`：全部通过，已人工核验深色桌面、浅色桌面与 `390×844` 移动端实渲截图。
- `bash scripts/verify.sh --quick`：全仓卫生/白名单、Python & JS 语法、Node 单测全通过。
- 按 `VEECO-OPS-004` 触发 `local.apliot.server` 脱离父进程延迟重启，使 Python 后端改动生效。
