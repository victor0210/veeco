# 2026-12-07 · 恢复原生 Markdown 直接输出、Codex Plan-Mode 交互式 Question Dock 与输入框草稿防丢修复

- **适用版本 / 分支**：`v0.1.x` · `dev/pc`
- **涉及模块**：`static/app.js`、`static/views.js`、`static/a2ui.js`、`static/slash_plan.js`、`static/agent.js`、`static/office.js`、`static/app.css`、`workbench/task_queue.py`、`workbench/turn_distill.py`、`workbench/agents.py`、`workbench/server.py`、`tests/test_turn_distill_and_preflight.py`、`tests/verify_chat_distill_decision_ui.py`

## 关键取舍

| 取舍 | 原因与影响 |
| --- | --- |
| 普通回复回归直接呈现模型原生 Markdown，取消强制 `.a2ui-distill-card` 折叠重包装 | 用户实测发现将模型回复二次切碎成结构化总结/TODO 卡片信息不友好、容易一团乱。`renderDistilledProseBlock()` 现始终直接渲染模型原生 Markdown，仅在存在真实中枢预检自动决策时保留 1 条轻量提示与备选切换按钮；`workbench/agents.py` 同步移除 `[VEECO_SUMMARY]` Prompt 要求（保留后端 `strip_protocol_blocks` 无损剥离历史/残留标签）。 |
| 审核/决策提问卡升级为 Codex Plan-Mode 风格底部停靠 Question Dock（支持单题 + 多题分步合并提交） | 参照用户提供的 Codex Plan-Mode 录屏交互：将 `.ap-qa-card.ap-qa-dock` 停靠于 `footer.session-composer` 主输入框正上方并与其像素对齐（`<= 1.5px`），模型说明正文以原生 Markdown 呈现在上方消息流；卡片含 `? Question`、`< 1 of N >` 翻页、`×` 跳过关闭、编号选项 `[1]/[2]` + 悬停箭头 `→`、底部圆角自定义输入框 + `跳过` + `下一步`/`发送`。后端 `task_queue.py` 与 `/api/task/question/answer` 向后兼容扩展 `questions[]`、`answers[]` 与 `dismissed`，保持旧版单题字段 `question`/`options`/`answer` 完全兼容。 |
| 全量排查并修复 4 处发送/轮询丢草稿隐患 + 接入按任务 `sessionStorage` 草稿持久化 | 针对用户反馈「打字好多发送出去就没了」排查源码并修复：① `officeBriefingReplyForm` 非 `done` 分支在 `submitOfficeSupplement` 之前就清空输入框；② `a2ui.js` `[data-a2ui-todo-form]` 未 `stopImmediatePropagation()` 且提前删除草稿，导致 `app.js` 兜底 `submit` 立即 `refresh()` 冲掉输入；③ `sessionFollowupForm` / `officeComposerForm` 在发送失败或任务 `running <-> done` 状态切换时未跨表单 ID 迁移草稿、且 `uploading/busy` 静默 return；④ 为 `#sessionFollowupInput`、`#officeComposerInput`、`#officeBriefingReplyInput` 接入 `veeco_task_draft:<tid>` 持久化，仅在服务端确认成功后才清空。 |
| 封堵 `detect_natural_language_question` 误解析 `### 待验证事项` | 真实排查会话中模型末尾 `### 待验证事项` 含编号列表且结尾带「请确认」，被启发式检测器误解析为单选提问卡。新增标题回溯守卫：若命中行位于 `_META_SECTION_RE`（待验证事项/依据与备注等）段落内直接返回 `None`。 |
| Question Dock 与 Plan/Goal 选项改为自然单行流 + 前置「推荐」徽标 | 按用户反馈取消 `.ap-qa-opt-main` 的 `flex-direction: column` 强制换行，改为自然行内排版（`[1]` + 前置克制翡翠 `推荐` 徽标 + 核心选项 + `·` 简短补充，仅窄屏自然折行），自动清理文案末尾冗余的 `（推荐）`/`(Recommended)` 括号后缀，并同步统一 Plan/Goal 选项前置 `推荐` 标签与 `workbench/agents.py` 选项简短提示。 |
| Question Dock 提密 + 克制中性微毛玻璃浮层 | 去掉顶栏冗余的独立 `Question` 英文行，将问题图标、问题标题与 `< 1 / N > ×` 翻页/关闭合并到单行紧凑表头，收紧内边距、选项行高与输入坞高度（桌面端 2 选项卡高由约 220px 压至 `<= 160px`，收紧约 30%）；仅对临时悬浮的 Question Dock 卡片应用极轻度中性磨砂玻璃（半透明中性底 + `backdrop-filter: blur(16px) saturate(135%–140%)` + `1px` 顶部内高光棱边，零彩色渐变），并通过 `.session-composer.has-qa-dock` 轻微负上边距与 `.session-scroll` 底部平滑渐隐遮罩（同时补齐 `padding-bottom` 防遮挡末行）让长对话滚动时产生真实虚化层次，同时清除第 13467 行重复移动端 `.ap-qa-card` 样式覆盖。 |

## 真实踩坑与恢复办法

| 观察 | 根因与防回归措施 |
| --- | --- |
| 首次真图自检 `06-mobile-qa-dock.png` 发现移动端（`390×844`）底部自定义输入栏被拉成 4 行竖排 | `static/app.css` 第 13442 行旧 `@media (max-width: 760px)` 仍保留 `.ap-qa-input-row{flex-direction:column;align-items:stretch}` 覆盖了新版单行胶囊样式。已移除该旧规则并固定为 `flex-direction:row;align-items:center`，重新跑 Playwright 截图复核确认单行贴合、零横向溢出。 |

## 验证证据

- **离线 / 自动化回归**：
  - `python3 -m unittest tests/test_turn_distill_and_preflight.py -v`：12/12 通过（新增多题 Plan-Mode 向导、合并答案格式化、`dismissed` 跳过恢复与 `### 待验证事项` 零误报单测）。
  - `PYTHONPATH=. python3 tests/verify_chat_distill_decision_ui.py`：桌面暗色（Codex）、桌面浅色与移动端（`390×844`）全通过，验证直接 Markdown 呈现（零 `.a2ui-distill-card`）、任务草稿跨切换不丢、3 题 Question Dock 像素对齐/翻页/键盘回车与批量提交、零 CSP/控制台报错与零横向溢出，全部 6 张截图经 `read_file` 真图复核。
  - `PYTHONPATH=. python3 tests/verify_plan_card_ui.py` & `PYTHONPATH=. python3 tests/verify_empty_send_resume_ui.py`：全部通过，零回归。
  - `bash scripts/verify.sh --ci`：全仓卫生、白名单、语法、Node 单测（18/18）与 Python 全量单测（337/337）全绿通过。
