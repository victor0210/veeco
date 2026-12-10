# 2026-12-09 · Bot 状态文案语义分级、信息汇总原地回吐与只读查进展轻量化

- **背景问题**：
  - 用户在 Bot 对话流中发起日常查询或信息汇总（例如「帮我看看 demo live-translation 的进展到哪里了」）时，存在三处违和体验：
    1. 完成后统一显示「已交付」，容易让人误以为触发了研发改动或外部发布；
    2. 关键结论不会直接回吐到对话流里，必须二次点击胶囊进入任务详情才能看到答案；
    3. 纯只读查进展/查状态请求容易落入 3 阶段编排（`0/3`），造成不必要的多步等待与待验收角标噪声。
- **核心改动**：
  1. **全链路状态文案语义分级**（`workbench/bot_hub.py`、`workbench/server.py`、`workbench/secretary_graph.py`、`static/app.js`、`static/bot.js`、`static/bot_graph.js`、`static/views.js`、`static/agent.js`、`static/mobile_codex.js`）：
     - 新增 `classify_task_semantic_kind()` / `semantic_done_label()` / `semantic_running_label()`，并在 `/api/state`、`mobile_snapshot()`、Bot 四桶摘要、DAG 节点进度与顶部刘海未读通知中统一输出 5 类语义状态：纯问答 `已回复`、进展/信息汇总 `已汇总`、调研/归档 `已整理`、本地工程/代码改动 `已完成`、仅含外部交付目标或正式下载产物时保留 `已交付`；
     - 前端 `getTaskStatusLabel()` / `isInfoSummaryTask()` 同步覆盖 Bot 对话胶囊、节点详情、待办列表、Agent 卡片与移动端交付卡片，并修复 `mobile_codex.js` 对结构化 `delivery_summary` 对象的渲染，避免 `[object Object]`；同时去除胶囊状态图标内冗余 SVG `<title>`。
  2. **原地摘要回吐（不刷屏 + 滑走补吐）**（`workbench/bot_hub.py`、`workbench/server.py`、`static/bot.js`、`static/app.css`）：
     - 新增 `extract_task_inline_summary()`，自动剥离协议块、通用标题头（如 `## 核心结论`）与尾部「依据与备注」元信息，提炼 1 句核心结论 + 最多 3 条关键要点；
     - 当只读问答/信息汇总/调研类任务完成时：若原派发胶囊仍在 Bot 对话底部，胶囊原地展开简洁摘要卡（`关键信息汇总 · 查看详情 >`）不额外刷一条气泡；若运行期间已有新对话导致原胶囊滑走，由 `notify_bot_thread_task_attention()` 幂等在底部补发一条精炼结论回复；纯只读问答同步自动记 `direct_qa` 已读，不撑大待验收角标；
     - 工程/交付类任务在有改动文件或产出文件时仅附加 1 行紧凑成果条（如 `改动 3 个文件 · ... · 查看改动 >` / `产出 2 项文件 · ... · 查看产物 >`），保持高信噪比。
  3. **只读查进展/信息汇总轻量化路由**（`workbench/store.py`、`workbench/smart_routing.py`、`workbench/line_routing.py`、`workbench/server.py`、`workbench/bot_hub.py`）：
     - 新增 `is_readonly_progress_query()` 并在 `infer_flow()`、`classify_task_features()`、多模态/语义路由提示词及派发入口增加防护：无附件、无外部目标、无修改/深度报告/正式周报信号的只读进展/状态/要点汇总默认走 `quick` + `L0` 单阶段 `["直接回复"]`，不再误升 `0/3` 编排；派发话术亦同步轻量化（「查完我直接把关键信息汇总在下面」）。
- **验证结果**：
  - **离线/合成回归**：
    - 新增 `tests/test_bot_semantic_summary.py`（6 项全通），联跑 `tests/test_bot_hub.py`、`tests/test_p0_p1_shadow_dispatch.py`、`tests/test_secretary_v4.py` 回归全通；
    - 新增无头 Playwright 回归 `tests/verify_bot_semantic_summary_ui.py` 全通，真图复核暗色（`1440×900`）、浅色（`1440×900`）与 `390×844` 移动端四类场景（`已完成` 改动条 / `已交付` 产物条 / `已汇总` 原地摘要 / 滑走后底部口语补发且附带单行胶囊不重复展开）及移动端交付视图，零溢出、零裸 `<select>`、零控制台报错、零 `[object Object]`；
    - `bash scripts/verify.sh --ci` 全量门禁通过。
  - **真机/常驻服务生效**：
    - 预先核验本地常驻服务 `/health` 与 SQLite `PRAGMA integrity_check = ok`；因当前运行在 Veeco 托管任务内，按 `VEECO-OPS-004` 通过脱离父进程的后台延迟脚本触发 `launchctl kickstart -k gui/$(id -u)/local.apliot.server`，确保回复落盘后自动无损生效。
