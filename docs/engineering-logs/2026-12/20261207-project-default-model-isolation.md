# 2026-12-07 · 项目级默认模型与会话级临时切换隔离

- **适用版本 / 分支**：`v0.1.x` · `dev/pc`
- **涉及模块**：`workbench/store.py`、`workbench/line_context.py`、`workbench/server.py`、`workbench/agent_core.py`、`static/app.js`、`static/views.js`、`static/agent.js`、`static/office.js`、`static/mobile_codex.js`、`static/app.css`、`tests/test_line_context.py`、`tests/verify_project_default_model_ui.py`

## 根因与关键取舍

| 问题 / 取舍 | 原因与影响 |
| --- | --- |
| 原 `line_contexts` 仅存 `default_agent`（且藏在项目设置「高级规则」折页中），无法保存具体子模型与思考深度/加速等参数 | 向 `line_contexts` 增量添加向后兼容列 `default_model_params TEXT NOT NULL DEFAULT ''`（保持 v5 兼容，切回 `master` 无损），扩展 `save_line_context` 支持 `model:*` / `cli:*` / `route:*` 及 `none` 清空；项目设置弹窗一级区直接展示级联选择器 `默认模型`（含「跟随全局（未指定）」与「恢复跟随全局」），右侧上下文卡片同步显示完整模型与参数标签。 |
| 原 `recordLastExecSelection` 与后端 `save_line_last_exec` 每次切模型都覆盖全局 `global` / `preferred_exec_agent`，导致项目内切换串味全局与其他项目 | 确立三层解析优先级：**项目显式默认模型 > 该项目最近使用记忆（仅未配默认的项目）> 全局默认/兜底**。后端 `save_line_last_exec` 新增 `update_global` 与 `skip_if_project_default` 开关，`/api/ui/prefs` 新增项目级 `line_exec_agent` / `line_exec_params` 通道；项目内切模型不再写全局。 |
| 已配置默认模型的项目里临时切换模型，如何兼顾新会话不串味与交互直观性 | 按用户确认策略，**临时切换仅限当前会话**（已配置默认的项目跳过写入项目历史，且空草稿不持久覆盖项目默认；发送后清空草稿绑定，下次新建会话自动回到项目默认）。同时在新会话切换项目下拉时：未手动动过模型则自动切至目标项目默认并轻 Toast 提示；已手动选好模型则保留本次选择并提示目标项目默认。模型弹层底部就地提供「恢复项目默认」与「设为「项目名」默认模型」快捷操作，避免频繁进设置弹窗。 |

## 验证证据

- **离线 / 自动化回归**：
  - `python3 -m unittest tests/test_line_context.py -v`：12/12 通过（覆盖 `default_model_params` 持久化、桌面/移动端快照透出、项目内切换不污染全局、`skip_if_project_default` 跳过与 `none` 清空）。
  - `python3 tests/verify_project_default_model_ui.py`：Playwright E2E + 视觉真图全通过（覆盖暗/亮项目设置弹窗、级联弹层「跟随全局」、清空与恢复、切项目自动切换默认模型、临时切换仅限当次会话与恢复项目默认、未配默认项目隔离不污染全局、移动端 `390×844` 零溢出与零裸 `<select>`）。
  - `bash scripts/verify.sh --ci`：全仓卫生、白名单、语法（74 Python + 30 JS/MJS）、Node 单测（18/18）与 Python 全量单测（345/345）全绿通过。
