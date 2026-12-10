# 2026-12-09 · Vixi 任务识别与分发话术升级为贴心亲切秘书口吻

- **背景问题**：
  - Bot 对话流在识别并派发任务时，原先使用偏系统日志风格的模板句（如 `已在「veeco」启动任务「...」（预判：图中文字命中项目名「veeco」；图中文字命中项目特征「veeco、tiki、bot」）。我会直接在此对话内持续同步执行进度，完成后把交付结果呈现在下方。`），不仅重复回显紧挨在下方胶囊里的长标题，还将内部命中特征与二字切片（如 `行中`）直接暴露在正文中，连续多轮回复一字不差，读起来更像程序回执而非真人秘书。
- **核心改动**：
  - **口语化路由依据提炼**（`workbench/line_routing.py`）：
    - 新增 `format_colloquial_routing_cue()`，将结构化路由信号（`ocr_name` / `ocr_file` / `ocr_profile` / `vision_llm` / `explicit_name` / `file_match` / `learned_correction` / `profile_terms` / `thread_continuity` / `confirmed_by` 等）转为一句自然的口语轻带过（如 `看截图是 **veeco** 的界面`、`听着像是 **veeco** 这边的事`、`照你平时的习惯先归到 **veeco**`），同时在 `card.routing_reason` 与项目标签悬停提示中完整保留原始诊断依据便于溯源；
    - 同步润色 10 秒候选确认条的 `confirm_reason`，并更新 `reassign_task_line()` 改派回写逻辑，兼容新旧消息并避免误覆盖异常/追问提醒卡。
  - **贴心亲切秘书口吻与多句自然轮换**（`workbench/bot_hub.py`、`workbench/agent_core.py`）：
    - 在 `record_task_in_bot_thread()` 中新增 `_short_task_ref()` 与 `_infer_secretary_action_verb()`（结合提问/排查/修改语境自然选用 `查查` / `看看` / `处理` / `跟进`），并基于当前会话已有助手消息数做确定性轮换，消除连续派发千篇一律的机械复读与冗余标题重复；
    - 全面统一正常启动、低置信度暂放、草案起草、定向追问/排队、智能并入（协同设计/中段补改/验收后排队）、并行分支、冲突顺延、阻塞/提问提醒（`notify_bot_thread_task_attention`）与本地规则草拟/问候的话术。
  - **前端辅助提示同步**（`static/bot.js`、`static/app.js`）：
    - 同步润色 10 秒项目选择条兜底提示、点击项目标签改派 Toast 与派发/并入/排队 Toast。
- **验证结果**：
  - **离线/合成回归**：
    - 新增 `test_colloquial_routing_cue_and_warm_secretary_dispatch_copy`，`tests/test_line_routing.py`、`tests/test_bot_hub.py`、`tests/test_silent_auto_merge.py`、`tests/test_issue_followup.py`、`tests/test_agent_core.py` 共 66 项单测全通；
    - 无头 Playwright 回归 `tests/verify_bot_route_choice_ui.py` 与 `tests/verify_bot_single_task_live_ui.py` 全通，真图复核暗色 / 浅色 / `390×844` 移动端确认条与连续两轮派发气泡排版无溢出、无机械词泄漏；
    - `bash scripts/verify.sh --ci` 全量门禁通过。
  - **常驻服务重启**：
    - 按 `VEECO-OPS-004` 使用脱离父进程的延迟重启脚本触发 `launchctl kickstart -k gui/$(id -u)/local.apliot.server`，确保新话术在本地工作台即时生效。
