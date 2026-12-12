# 2026-12-10 · 修复开放式/非 JSON `[VEECO_QUESTION]` 标签未渲染交互提问卡并裸露原始协议标记

- **适用版本 / 分支**：`v0.3.0` · `feat/veeco-v0.3.0`
- **涉及模块**：`workbench/turn_distill.py`、`workbench/task_queue.py`、`workbench/team.py`、`workbench/agents.py`、`static/views.js`、`static/a2ui.js`、`static/slash_plan.js`、`static/app.css`

## 关键取舍

| 取舍 | 原因与影响 |
| --- | --- |
| 前后端协议解析同时兼容标准 JSON、内嵌代码围栏 JSON、宽松尾逗号/换行 JSON 以及无选项开放式纯文本 / Markdown 列表提问 | 子代理（尤其 Codex 多轮续跑或开放式询问 IP / 供应商 / 截图场景）偶发在 `[VEECO_QUESTION]...[/VEECO_QUESTION]` 内直接写自然语言问句。过去强依赖 `\{.*?\}` 的正则既不触发 `waiting / agent_question` 交互卡，也无法剥离标签，导致原始协议标记裸露并提前将任务置为 `done`。兼容后所有提问形态统一落入底部 Question Dock（无预设选项时自动开启 `allow_freeform=True`）。 |
| 采用 1:1 等长代码跨度掩码（`_mask_markdown_code_spans` / `maskMarkdownCodeSpans`）定位协议块 | 保证行内反引号 `` `[VEECO_QUESTION]...` `` 与围栏代码块 ```` ```...``` ```` 中的文档/代码示例零误判、零丢字节，同时真实协议块内部包含的 `` `vps-003` `` 或 ```` ```json ```` 仍可按原始偏移无损切片提取。 |
| 在前端 `markdown()` 增加已落盘历史轮次兜底提取（`extractSettledProtocolBlocks` -> `.ap-qa-inline-card`） | SQLite 中已落盘的历史会话正文无需破坏性回写数据库，即可在会话流与 Bot 嵌入详情页中自动渲染为严格符合 CSP 的中性内联提问卡（末轮提供「去回复」定位当前可见输入框，历史前序轮次自动隐藏冗余按钮）。 |

## 真实踩坑与恢复办法

| 观察 | 根因与防回归措施 |
| --- | --- |
| 多轮续接排查服务器故障时，正文中裸露 `[VEECO_QUESTION] ... [/VEECO_QUESTION]`，底部未弹出交互提问卡 | `workbench/agents.py` `_build_continuation_prompt()` 仅写了占位符 `` `[VEECO_QUESTION]...[/VEECO_QUESTION]` ``，未约束单行 JSON Schema 与开放式 `"options":[]` 写法；后端 `detect_agent_question()` 与 `strip_protocol_blocks()` 仅匹配 `{...}`。已同步收紧首轮与续接提示词契约，并在 `turn_distill.extract_question_block()` / `strip_protocol_blocks()` 补齐非 JSON 解析与剥离回归单测。 |
| `- AWS / 其他` 等英文首字母列表项被选项解析正则误拆为 `A · WS / 其他` | `_OPTION_LINE_RE` 对单字母前缀 `[A-F1-4]` 缺少词边界负向先行断言 `(?![A-Za-z0-9_])`。已在前后端同步加上词边界校验并纳入单测。 |
| 内联提问卡点击「去回复」在多视图切换时可能命中隐藏面板输入框 | 在 `static/slash_plan.js` 新增 `resolveQaInlineReplyInput()`，优先匹配当前工作区容器内可见的 `.ap-qa-dock .ap-qa-custom-inp`、`#sessionFollowupInput`、`#officeBriefingReplyInput`、`#officeComposerInput` 或 `#agentInput`。 |

## 验证证据

- **离线 / 自动化回归**：
  - Python 协议与流式状态切换单测：`NO_PROXY=127.0.0.1,localhost python3 -m unittest tests.test_turn_distill_and_preflight tests.test_question_stream_transition tests.test_wave1_usage_queue_handoff tests.test_team tests.test_chat_search`（47/47 通过）。
  - Node 前端协议解析与 CSP 单测：`node --test tests/veeco_question_protocol.test.cjs`（2/2 通过）。
  - Playwright E2E 与真图视觉复核：`python3 tests/verify_plain_question_card_ui.py` 与 `python3 tests/verify_question_live_transition_ui.py` 通过，已逐张核验暗色、浅色、`390×844` 移动端 Question Dock、独立会话历史内联提问卡及 Bot 嵌入任务详情页（`< 返回 Bot 对话`）渲染截图（零原始标签泄漏、零 CSP 告警）。
  - 全仓统一门禁：`bash scripts/verify.sh --ci` 通过。
- **本机常驻服务实测**：核验 `127.0.0.1:8765/health` 与 `.runtime/workbench.sqlite3` 只读 `PRAGMA integrity_check = ok`（真实历史泄漏轮次均命中提取且零代码文档误判），并按 `VEECO-OPS-004` 通过后台延迟脚本自动平滑重启 `local.apliot.server` 生效。
