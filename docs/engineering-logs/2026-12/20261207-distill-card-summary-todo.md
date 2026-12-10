# 2026-12-07 · 结论蒸馏卡改版：完整核心总结、克制紧凑字号与灵活「总结 + TODO」交互

- **适用版本 / 分支**：`v0.1.x` · `dev/pc`
- **涉及模块**：`workbench/turn_distill.py`、`workbench/store.py`、`workbench/server.py`、`workbench/agents.py`、`static/a2ui.js`、`static/slash_plan.js`、`static/app.css`、`tests/test_turn_distill_and_preflight.py`、`tests/verify_chat_distill_decision_ui.py`

## 关键取舍

| 取舍 | 原因与影响 |
| --- | --- |
| 引入 `DISTILL_SCHEMA_VERSION = 2` 与 `ensure_fresh_distill()` 读时自动升级 | 历史消息已落库的 v1 截断启发式摘要在读取时自动升级重算为完整 v2 总结 + TODO，同时保留已有的 `auto_decisions`、`has_changes` 与 `artifacts_count`；纯只增不破，无需 SQLite 破坏性迁移。 |
| 放宽摘要可读上限并实现括号感知断句裁剪（`HEADLINE_MAX_CHARS = 320`、`BULLET_MAX_CHARS = 280`） | 旧版按固定字符硬切会在词中/句中断裂（如 `再按「拿 D-U-`），且逗号拆分可能切破中文括号内从句。新版优先句末/顶层分句截断并剥离未闭合尾部括号，确保首屏核心信息完整可读。 |
| 收紧卡片字号与信息密度（headline `12.75px` / `font-weight: 500`，bullets `12px`，step `12.25px` / `11.5px`） | 解决此前总结卡标题偏大抢戏、阅读重心漂移的问题，在桌面亮/暗（Codex）与移动端（`390×844`）下保持与正文协调的克制层次。 |
| 统一灵活 TODO 契约（`mode: steps \| options \| hybrid` + `allow_input`） | 既支持模型在 `[VEECO_SUMMARY]` 中显式输出步骤行动项、可点选方案与内联输入框，也支持从任意长篇回复的行动清单/步骤标题/二选一方案段落确定性抽取；步骤支持本地勾选持久化与一键「推进」，方案点击预填输入框供补充修改后直发。 |
| 语义色彩分层与矢量图标锚点（总结卡 + 待拍板决策卡联动） | 针对初版整体偏黑白的问题，建立克制的 5 语义色系与 Lucide 风格矢量图标体系：翡翠绿（已完成/已勾选/预检自动推进/全部完成进度）、冰川蓝（总结标识/TODO 徽标/当前首个待办 `.is-next` 高亮与「推进 →」/选中方案）、琥珀香槟金（卡点提醒要点/`★ 推荐` 徽标/按推荐继续）、鸢尾紫（已自动拍板/偏好确认卡）、珊瑚红（异常与高危护栏）；全部严格遵守 CSP（零内联样式）。 |
| 引入 `DISTILL_SCHEMA_VERSION = 3` 与零 API 内容去重（`_dedupe_bullets_against_context()`） | 在保留 v2 读时无损升级的基础上，按词元/中文双字重合度自动剔除与 `headline` 或 `todo.steps/options` 高度重复的冗余要点（含历史已落库 v2 结构化卡片读时自动升级去重），并同步收紧 `workbench/agents.py` 中 `[VEECO_SUMMARY]` Prompt 契约，避免总结与 TODO 重复唠叨混淆视听。 |
| 回归纯中性光学液态玻璃 + 极简去冗余结构 | 彻底移除此前青绿/蓝紫/粉橙等彩色径向与线性背景渐变、发光圆球图标、嵌套暗箱托盘与重复状态/字数条：外卡改用纯中性磨砂光学玻璃（`backdrop-filter: blur(22px)` + 顶部 `1px` 中性银白棱边高光 + `18px` 圆角），与 Veeco Codex 中性单色基调融合；已完成回复去掉冗余 `[✓ 已完成]`、`[✨ 总结]`、`[TODO]` 徽标与底部整行 `展开完整详情` 条，统一收口为单行静默顶栏（左 `核心总结` / 右 `查看原文 · X.Xk 字 ›`）；TODO 改为同卡细线分隔区、合并步骤勾选圆与序号圆（消除 `○ ①` 双圆）、统一所有步骤按钮样式并采用黑白高对比主发送按钮，同步收口待拍板决策卡 `.ap-qa-card`。 |
| 引入 `DISTILL_SCHEMA_VERSION = 4` 与琐碎/客套 TODO 双端过滤 + 纯步骤去重输入框 | 用户真机反馈已完成交付下方强行挂出「按 ⌘R 刷新原会话验收视觉 [反馈微调意见 →]」「重载本地服务 [帮我重载服务 →]」与重复输入框显得多余僵硬。从源头收紧 `workbench/agents.py` 的 `[VEECO_SUMMARY]` Prompt 契约（已完成无真实分叉时禁止附带 `todo`，禁用刷新/重载/客套/半截冒号指令），并在 `workbench/turn_distill.py`（v4，含历史结构化记录读时升级）与 `static/a2ui.js` 双端加入高精度琐碎 TODO 过滤器、停用 `### 待验证事项` 脚注转待办、纯 `steps` 默认不再渲染重复内联输入框（仅 `options` / `hybrid` 或显式 `need_input` 保留）、且点击冒号结尾的半截步骤指令改为预填主输入框而非盲发。 |

## 真实踩坑与恢复办法

| 观察 | 根因与防回归措施 |
| --- | --- |
| 用真实长会话验证启发式抽取时，发现长步骤含中文括号从句（`（因窗口处于非当前桌面 Space，Chromium …）`）被 `_split_title_detail()` 按括号内逗号拦腰劈开，且过长选项说明在 `…` 前残留未闭合 `（如` | `_split_title_detail()` 原直接用 `str.find("，")` 且 `_smart_trim()` 未检查未闭合左括号。已改为 `_find_top_level_sep()` 仅在括号深度为 0 处拆分，并增加 `_strip_unclosed_tail_brackets()` 清理未闭合尾部括号，补充单测 `test_bracket_aware_split_and_smart_trim`。 |
| 真图复核发现 3 处视觉细节：引号内提及「高风险不可逆」误触发琥珀色告警要点；暗色悬停态 `:hover:not(:disabled)` 优先级压过选中方案 `.is-selected`；暗色 `.primary` 压过决策卡蓝色提交按钮 | `_a2uiClassifyBulletTone()` 对无冒号要点先剥离引号再匹配；CSS 补全 `.is-selected:hover:not(:disabled)` 与 `html[data-theme="dark"] .ap-qa-card .ap-qa-submit-btn` 明确优先级，并在 Playwright 脚本补充零误报告警与语义图标断言。 |

## 验证证据

- **离线 / 自动化回归**：
  - `python3 -m unittest tests/test_turn_distill_and_preflight.py -v`：11/11 全通过（含 v4 琐碎/客套 TODO 过滤、纯步骤默认去重输入框、v3 内容去重、v2 完整总结 + hybrid TODO 抽取与括号感知拆分）。
  - `PYTHONPATH=. python3 tests/verify_chat_distill_decision_ui.py`：桌面暗色（Codex）、桌面浅色与移动端（`390×844`）全通过，新增琐碎刷新/重载 TODO 整块零渲染断言、零渐变背景与零冗余顶底栏断言，并真图复核亮/暗/移动端全部截图。
  - `bash scripts/verify.sh --ci`：全仓卫生、白名单同步、语法、Node 单测与 Python 全量单测全绿通过。
- **真实会话数据验证**：
  - 对本地 `.runtime/workbench.sqlite3` 真实长回复（约 4.8k 字与 3.2k 字两轮）实测 `store.task_turns()` 输出，确认 v1 历史摘要自动升级为完整 headline/bullets + 6 步 hybrid TODO（含 2 个可点选方案与内联输入框），且零括号劈裂或词中截断。
