# 2026-12-06 · 零外部 API 依赖的输出蒸馏层、中枢预检门禁与结论优先交互体验

- **适用版本 / 分支**：`v0.2.x` · `feat/chat-preflight-distill`
- **涉及模块**：`workbench/turn_distill.py`、`workbench/task_queue.py`、`workbench/store.py`、`workbench/server.py`、`workbench/agents.py`、`static/a2ui.js`、`static/slash_plan.js`、`static/agent.js`、`static/office.js`、`static/app.css`、`tests/test_turn_distill_and_preflight.py`、`tests/verify_chat_distill_decision_ui.py`

## 关键取舍

| 取舍 | 原因与影响 |
| --- | --- |
| 零外部 API Provider 依赖双层架构（Prompt 契约 + 本地确定性规则引擎 `workbench/turn_distill.py`） | 既通过 `_build_prompt()` 约束任务自身执行的 CLI Agent 结论先行与少打断，又不指望每个模型自觉守规矩：由本地 Python 规则在 `<2ms` 内完成协议解析、长文提炼与自然语言分叉兜底，无需配置本地 API Provider 或消耗额外 Token。 |
| 中枢预检门禁（`evaluate_question_preflight`）按「高风险/不可逆」「个人偏好」「缺失私有信息」「低风险实现细节」四类分诊 | 实现细节/低风险可逆工程选型在存在明确推荐项时直接自动拍板并重入队执行（单轮上限 `MAX_PREFLIGHT_AUTO_RESOLVES = 2` 防死循环），最终交付卡透明告知已选方案并提供一键「改用备选方案」按钮；仅高风险、个人偏好或缺失私有信息时暂停弹出交互确认卡。 |
| 长文折叠阈值按去除代码块与 Markdown 链接 URL 后的**可读正文字符数**计算（`prose_chars >= 480` 或 `>= 14 行且 >= 320 字`） | 避免含短说明 + 单个代码块或大量 `file://` 源码链接的常规技术答复被误折叠；真正长篇回复自动收敛为精简结论卡，点击 `展开完整详情` 无损查看全文，`archive` 流程永不折叠。 |
| 保留 `[data-qa-opt]` 单击选中语义，同时新增「按推荐继续」一键提交按钮与选项双击直提 | 兼顾已有交互习惯与回归脚本兼容，又满足「直接按推荐继续」的一键极速拍板需求。 |
| `delivery_distill` 与 `turns[].distill` 纯增量只增不破，历史任务按需即时计算 | 无需破坏性 SQLite 迁移，老任务打开即可自动获得精简结论折叠与交互体验。 |

## 真实踩坑与恢复办法

| 观察 | 根因与防回归措施 |
| --- | --- |
| 首次截图自检发现中枢预检写入的 `【中枢预检已自动拍板】` 内部 `material` 事件被渲染成一条用户「补充说明」气泡 | `static/agent.js` 与 `static/office.js` 的 `material` 过滤白名单仅排除了 `验收返工：` 与 `【用户已批准执行方案】`。已补齐排除 `【中枢预检已自动拍板】`，并在 `verify_chat_distill_decision_ui.py` 增加 `data-cf-supplement` 为 0 的断言。 |
| 选中态选项按钮 `.ap-mcq-opt.is-selected` 内的说明文字 `.ap-mcq-opt-detail` 在浅色黑底与暗色白底上对比度偏低 | 此前 `.ap-mcq-opt-detail` 固定使用 `var(--ink-3)` 未随 `.is-selected` 反色。已增加 `.ap-mcq-opt.is-selected .ap-mcq-opt-detail { color: inherit; opacity: 0.78; }` 并在亮/暗/移动端真图复核通过。 |
| 全量单测首次触发 `test_workbench.py` 3 项断言失败（`'甲乙' != '甲乙\n'`） | `strip_protocol_blocks()` 在无协议标签时仍调用了 `.strip()`，裁剪了 `archive`/发布文件末尾换行符导致逐字回读校验失败。已改为无协议标签时原样逐字节返回且 `archive` 流程永不剥离，全量回归转绿。 |

## 验证证据

- **离线 / 自动化回归**：
  - `python3 -m unittest tests/test_turn_distill_and_preflight.py -v`：6/6 项全部通过（涵盖短/长文与 `archive` 蒸馏、`[VEECO_SUMMARY]` 解析剥离、低风险实现自动拍板与防循环上限、高风险/个人偏好/缺失信息强制询问、自然语言分叉拦截与已完成报告零误报、Prompt 契约注入范围）。
  - `tests/verify_chat_distill_decision_ui.py`：桌面端暗色（Codex 皮肤）、桌面端浅色与移动端（`390×844`）全通过，零 CSP/控制台错误、零横向溢出，真图自检 6 张截图确认无气泡泄漏与对比度合格。
  - 既有 UI 回归 `tests/verify_live_drawer_scroll_ui.py`、`tests/verify_source_refs_ui.py` 全通过。
  - `bash scripts/verify.sh --ci`：全仓语法、Node 单测、Python 全量单测与 CSP/裸 `<select>`/白名单/脱敏门禁全绿通过。
