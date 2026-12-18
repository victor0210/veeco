# 审批模式下拉弹层说明文字单行不折行优化

- **日期**：2026-12-17
- **分支**：`feat/veeco-v0.5.3`
- **范围**：前端 `#apPopover.is-detailed` 审批模式弹层宽度（纯 CSS）

## 背景与根因

- 7 处共用 `officeModeOptions()` 的审批模式选择器（`#botApprovalMode`、`#botStartPolicyPicker`、`#agentExecMode`、`#sessionFollowupMode`、`#sessionActiveMode`、`#officeOmniMode`、`#briefingReplyMode`）均复用 `.ap-popover.is-detailed`，其默认 `max-width` 为 `min(396px, calc(100vw - 24px))`。
- 扣除边框、弹层与列表内边距、选项内边距、前置图标与右侧勾选图标后，桌面端 `.ap-opt-main` 可用宽度仅 `284px`。当本机能力开启（`cuEnabled = true`）时，「自动推进」说明 `直接自动推进并可读写本机与联网（含已授权本机能力）。`（25 字）约占 `300px`，末尾 `力）。` 会孤行折到第二行。

## 关键改动

- **`static/app.css`**：紧随 `.ap-popover[data-for-select="botV4LinePicker"]`，通过 `:is([data-for-select="..."])` 精确为上述 7 个审批模式弹层放宽 `max-width` 至 `min(460px, calc(100vw - 24px))`。
- **取舍**：
  - 保留 `标题 + 说明` 结构、`.is-detailed` 类名、`.ap-opt-desc` 节点与完整文案，不改动 `static/views.js`（避免跨分支同步冲突）。
  - 利用 `.ap-popover` 的 `width: auto` 自适应收缩特性：`cuEnabled = true` 实测展开至 `418px`，`cuEnabled = false` 自动收缩至 `388px`。
  - 不强制 `white-space: nowrap`，保证 `390×844` 等窄屏自然折行且无横向溢出/裁切；非审批模式弹层（如 `agentEnv`）维持 `396px` 上限不变。

## 验证与证据

- **Playwright 几何与交互验证**（隔离临时 `Store` + `ThreadingHTTPServer`，无头 Chromium）：
  - `1440×900` 暗色/亮色（`cuEnabled = true`）：弹层宽 `418px`（右对齐触发器误差 `0.5px`），3 项 `.ap-opt-desc` 均为 `1` 行，无横向溢出，`bareSelects = 0`。
  - `1440×900` 暗色（`cuEnabled = false`）：弹层自动收缩至 `388px`，3 项均 `1` 行。
  - `390×844` 窄屏暗色（`cuEnabled = true`）：弹层宽 `366px`（左右各留 `12px`），自然折行，无溢出/裁切。
  - `review` / `sandbox` / `turbo` 切换正常，配对后控制台/页面错误为 `0`；非审批模式弹层 `agentEnv` 保持 `max-width: 396px`。
- **既有回归与全仓门禁**：
  - `tests/verify_bot_habits_topbar_ui.py` 通过（`PASS`）。
  - `bash scripts/verify.sh --ci` 通过（卫生/白名单/版本/Skill 校验、116 个 Python 文件语法、41 个 JS/MJS 语法、Node 单测、1772 项 Python 单测 `OK (skipped=30)`）。
  - 备注：`tests/verify_plan_card_ui.py` 在点击旧文案 `新会话`（第 160 行，尚未触发 `#agentExecMode`）处超时，属与本次 CSS 无关的既有陈旧脚本。
