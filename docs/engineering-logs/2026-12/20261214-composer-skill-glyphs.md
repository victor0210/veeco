# 2026-12-14 · 修复对话输入框 Skill 高亮重影

适用分支为 `feat/veeco-v0.5.0`。涉及 `static/agent.js`、`static/app.css` 和 `static/slash_plan.js`。

## 现象与取舍

用户截图中，候选列表展开和关闭后，绿色胶囊里都出现两套字形和拼写红点。旧实现用原字号占位，又用 `::after` 按 0.88em、600 字重居中重绘。原生输入框仅设置了透明的 WebKit 填充色，仍启用拼写检查。隔离 Chromium 中确认了字号差异和拼写设置，未直接复现原 Electron 窗口的双字。

- 背板直接用行内 `mark` 绘制文字，继承输入排版。水平内边距由负外边距抵消，长短词共用浏览器断行规则。上下内边距采用 2px，避免 1.5px 在双倍像素密度下造成一个物理像素的基线偏差。
- 高亮时清除原生文字颜色、填充色和阴影，保留光标和选区。复用斜杠菜单的光标匹配逻辑，输入斜杠词或存在高亮时暂停本框拼写检查。恢复普通文本后恢复原设置。
- 通过实际标记节点判断高亮，防止输入普通字符串 `kb-mention-hl` 误触发透明文字。已发送的消息样式和提交内容保持不变。

## 验证

- `node --test tests/composer_keyword_highlight.test.cjs` 覆盖命令、Skill 作用域、相邻标记与普通文本。
- `PYTHONPATH=. python3 tests/verify_composer_keyword_blocks_ui.py` 使用合成 Skill、本地临时库与无头 Chromium，覆盖逐字输入、回车和点击补全、滚动、删除恢复、亮暗主题、Codex 皮肤与 390×844 窄屏。另用无头 Chrome 在 2.5 倍像素密度复核。单行与滚动场景均比对原生文字和背板截图，字形边界相同，每个颜色通道误差不超过 1，隐藏背板后没有残余文字。
- `tests/ui_smoke.py` 在桌面初始化等待旧选择器 `#officeNav` 超时。未修改的 `dd37285` 基线上同样超时，未到达输入框步骤。
- 以 `dd37285` 和本次代码补丁单独运行 `bash scripts/verify.sh --ci` 通过。Node 79 项通过，Python 1,614 项中 1,607 项通过、7 项按配置跳过，Python 测试耗时 435 秒。
