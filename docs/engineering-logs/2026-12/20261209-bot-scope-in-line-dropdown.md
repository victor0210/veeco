# 2026-12-09 · Bot 右侧面板移除「全部 Bot / 仅当前 Bot」独立行并收入工作线下拉

- **背景与目标**：
  - Bot 右侧任务面板顶部原常驻一行 `.bot-rp-scope-row`（`全部 Bot / 仅当前 Bot` + 右侧视角文案），低频操作长期占用顶部空间，且在仅有主 Bot、无子 Bot 时显得多余。
- **核心改动**：
  - `static/bot.js`：移除 `_renderBotLeftRailHtml()` 中独立的 `.bot-rp-scope-row` 区块；新增 `buildBotLinePickerFooterHtml()` 与 `_syncBotLinePickerPopoverScope()`，仅在存在子 Bot（`subBots.length > 0`）时将其作为底部「Bot 视角」分段切换并入 `botV4LinePicker` 下拉；开启 `仅当前 Bot` 时在收起后的工作线按钮短文案中附带 `· 仅当前` 轻量提示（默认全组视角零干扰）；删除最后一个子 Bot 或无子 Bot 时自动回退为 `all` 视角。
  - `static/views.js`：`openApPicker()` 为 `botV4LinePicker` 挂载可选底部区块；`render()` 支持 `allowWhilePickerOpen` 选项以便在下拉内切换视角时原位刷新右侧任务列表而不关闭弹窗；键盘 `Enter`/`Space` 处理跳过 `.ap-popover-scope-foot` 避免误触提交工作线选项。
  - `static/app.css`：清理废弃 `.bot-rp-scope-*` 规则，新增深/浅色双主题 `.ap-popover-scope-*` 下拉底部分段样式（严格遵循 CSP、零内联样式）。
  - `tests/verify_bot_group_ui.py`：新增独立行移除断言、有子 Bot 时深/浅色下拉内切换 `全部 Bot / 仅当前 Bot` 实时过滤验证，以及无子 Bot 时下拉隐藏该区块的回归校验。
- **验证结果**：
  - `node --check static/bot.js static/views.js`、`bash scripts/verify.sh --ci`、`PYTHONPATH=. python3 tests/verify_bot_group_ui.py` 全部通过；深色、浅色、无子 Bot 与 `390×844` 移动端真实截图自检确认布局与视觉无回归。
