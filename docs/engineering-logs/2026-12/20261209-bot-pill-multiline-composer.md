# Veeco Bot 胶囊输入框换行与带附件自适应双行布局

原 Bot 底部输入区 `.bot-pill-box` 在单行胶囊模式下把 `+`、`<textarea>`、模型选择器与发送按钮 `↑` 放进同一水平行（`align-items: center`）；当内容自动换行、手动换行或粘贴图片附件时，按钮悬浮在左右中轴，输入区被挤压成窄列且 `26px` 大圆角与 `6px 8px` 内边距显得局促失衡。

本次改动保持空闲/短单行时为紧凑单行胶囊，同时在换行（`.bot-pill-box.is-multiline`）或存在附件条（`.bot-pill-box:has(.composer-att-strip)`）时通过纯 CSS `flex-wrap + order` 平滑切换为双行卡片（零 DOM 重挂、不丢焦点与选区）：上行独占全宽文本区与附件条、下行左置 `+`（与文本左缘光学对齐）与节点聚焦芯片、右置 `.bot-pill-actions`（模型选择器 + 发送/停止按钮），圆角柔化至 `20px`（移动端 `18px`）、上限扩至 `min(240px, 34vh)`，同步对齐 `.bot-pill-box .kb-mention-backdrop` 字号/行高/内边距与 `.bot-v4-stream-scroll` 贴底滚动联动；在 `syncComposerTextareaHeight()` 内结合单行宽度记忆与 Canvas 单行文本宽度测量加 `24px` 迟滞防抖，避免恰好越过换行临界点时在单/双行间反复跳动；顺手补齐 `@media (max-width: 768px)` 下 `.bot-v4-rail.is-right-panel` 的 `position: fixed`，修复窄屏移动端任务面板占位挤压主内容与输入区宽度的问题。

使用 `tests/verify_bot_pill_multiline_ui.py`、`tests/verify_composer_autogrow_ui.py`、`tests/verify_composer_draft_persistence_ui.py`、`tests/verify_secretary_model_ui.py`、`tests/verify_bot_group_ui.py` 与 `scripts/verify.sh --ci` 完成暗色单行/带图多行、浅色多行/溢出渐隐、临界防抖与 `390×844` 移动端真图核验。

后续补充：移除 Bot 空闲欢迎消息下方预制提示词标签（`.bot-free-starters` / `.bot-starter-chip`，含「汇总全组 Bot 进度」「梳理今日最急拍板」「查看待回复飞书消息」）及对应事件与废弃样式（`.bot-quick-chip` / `.bot-detail-quick-*`），保持空态界面克制简洁，并在 `verify_bot_pill_multiline_ui.py` 与 `verify_bot_group_ui.py` 补齐主 Bot 与子 Bot 零预制标签回归断言。
