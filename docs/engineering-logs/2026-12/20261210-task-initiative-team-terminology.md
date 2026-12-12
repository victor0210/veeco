# 2026-12-10 · 任务 / 专项 / 团队概念体系收口与多端同步

- **适用版本 / 分支**：`v0.3.0` · `feat/veeco-v0.3.0`
- **涉及模块**：`static/bot_goals.js`、`static/bot.js`、`static/a2ui.js`、`static/mobile_codex.js`、`static/agent.js`、`static/office.js`、`static/slash_plan.js`、`static/app.js`、`workbench/goals_plans.py`、`workbench/secretary_pulse.py`、`workbench/a2ui.py`、`ios/VeecoMobile`、`android/VeecoMobile`

## 关键取舍

| 取舍 | 原因与影响 |
| --- | --- |
| 三层工作层级明确为「`工作线/项目`（常驻空间） → `专项`（跨阶段推进与人工验收） → `任务`（单点执行）」 | 顶层代码仓与常驻业务域在现有路由确认及卡片胶囊中已称作「所属项目」；将中层「设定长期目标 / 目标」统一改为「发起专项 / 专项」，把右侧首栏「事项」统一改为「任务」，消除抽象打卡感与重名歧义，突出正式立项、持续盯盘与节点/终验人工把关心智 |
| 归属口径由「个人 / 组织」统一为「个人 / 团队」 | 右栏筛选（`全部 / 个人 / 团队`）、发起弹窗分段（`个人专项 / 团队专项`）及后端 `scope_label`（`团队 · <工作线>`）与底部「团队与飞书」命名保持一致；底层 `scope='org'` 存储枚举与 `/api/goal/*` 接口契约零破坏 |
| 秘书速查内核与前端快路径双词兼容 | `workbench/secretary_pulse.py` 与 `static/app.js` 的意图正则同时兼容「专项」与「目标」口语问法，保证旧习惯口令与新快捷胶囊（`专项进展与今日待办`）均走亚秒级本地确定性微视图 |
| Web / iOS / Android 三端同步对齐 | 移动端看板第四分段统一为「专项」，工作台模块页统一为「专项与里程碑」，待拍板空态统一为「待拍板任务」 |

## 真实踩坑与恢复办法

| 观察 | 根因与防回归措施 |
| --- | --- |
| 交付正文脚注与解析器包含「待验证事项」「注意事项」等固定中文短语 | 避免全仓机械替换「事项」，仅对右栏 Tab、搜索/筛选工具栏、信息箱退出条、空状态及多端导航标签做精准语义替换，保留交付解析正则与脚注契约不受影响 |

## 验证证据

- **离线 / 自动化回归**：`tests/test_goals_plans.py`、`tests/test_secretary_pulse_kernel.py`、`tests/verify_bot_goals_ui.py`、`tests/verify_goal_card_and_quick_verify_ui.py`、`tests/verify_vixi_pulse_ui.py`、`tests/verify_mobile_redesign_ui.py`、`tests/verify_bot_rail_search_ui.py`、`tests/verify_cmd_n_and_inbox_highlight_ui.py` 与 `bash scripts/verify.sh --ci` 通过，并完成亮色、暗色/Codex 皮肤、发起专项弹窗及 `390×844` 移动端真图视觉复核。
