# 全站多行输入框自适应撑高与溢出渐隐

此前仅 `#agentInput` 在 `input` 事件中做高度自适应且上限偏低（`170px`），任务运行态 `#officeComposerInput`、追问态 `#sessionFollowupInput`、Bot `#botDispatchInput`、像素办公室与工作流编排等多行输入区停留在固定两行高度，粘贴多行清单时显得局促死板。

本次将统一自动撑高收口到 `syncComposerTextareaHeight()` / `syncComposerScrollFade()`（覆盖主会话、运行中补充、追问、Bot、像素办公室气泡/底栏、移动端、待办、CEO、侧栏与工作流编排 12 类输入框），桌面主输入框上限调整为 `min(268px, 36vh)`（可完整直出约 11 行清单而不出滚动条，移动端收紧至 `min(180px, 28vh)`）；测量前先重置 `overflow-y: hidden` 与隐藏元素防抖，超限时切换纤细滚动条并通过纯 CSS 类 `.ap-ta-scroll-top` / `.ap-ta-scroll-bottom` 呈现上下边缘柔和渐隐，同时补齐程序化清空（含 `/slash` 清空与 `/plan` 切换）、草稿恢复与局部 patch 后的高度同步和底部贴底联动。

使用 `tests/verify_composer_autogrow_ui.py` 在隔离临时库中对 `#botDispatchInput`、`#agentInput`、`#officeComposerInput`（暗色 11 行直出与 18 行溢出渐隐）、`#sessionFollowupInput`（亮色 11 行直出）、`render()` 草稿高度保留、清空回弹、流区像素对齐（`<= 1.5px`）及 `390×844` 移动端上限完成回归与真图核验。
