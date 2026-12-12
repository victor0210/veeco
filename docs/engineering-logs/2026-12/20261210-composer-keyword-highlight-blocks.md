# 2026-12-10 · 全站输入框与消息气泡关键词无描边实底色标签（Solid Tag Blocks）

- **适用版本 / 分支**：`v0.3.0` · `feat/veeco-v0.3.0`
- **涉及模块**：`static/agent.js`、`static/slash_plan.js`、`static/skills.js`、`static/views.js`、`static/office.js`、`static/mobile_codex.js`、`static/app.js`、`static/app.css`、`tests/composer_keyword_highlight.test.cjs`、`tests/verify_composer_keyword_blocks_ui.py`

## 关键取舍

| 取舍 | 原因与影响 |
| --- | --- |
| 采用原生 `<textarea>` 透明文字层 + 镜像背板（`.kb-mention-wrap` + `.kb-mention-backdrop`）叠加 `1em` 隐形占位字与 `::after`（`content: attr(data-hl)`）居中实底色圆角标签 | 在不改动原生 `el.value` 字符串且保持后续文本 `0.00px` 零水平位移的前提下，去掉粗糙半透明线框感，实现饱满对称的 `6px` 圆角无描边实底色胶囊（`0.88em`、`font-weight: 600`），100% 兼容原生光标、中文输入法（IME）、多行折行与既有提交流程 |
| 按语义色阶区分五类实底色标签：内置斜杠模式与脉搏指令（`/goal`、`/plan` 等）走实心主题蓝 `#2563EB` 白字，`/stop` 走实心警示红 `#DC2626` 白字，可用 `/<skill>` 走实心语义绿 `#059669` 白字，`@知识库` 走实心海蓝 `#0284C7`/`#0369A1` 白字，`@文件` / `#taskN` 走中性实底（浅色 `#E6E6EA` 深墨字、暗色 `#3F3F3F` 柔白字） | 突出核心模式与 Skill 语义焦点，同时让多个 `@文件` / `#taskN` 引用保持 Linear / Cursor 风格克制中性实底标签，避免多引用混排色彩过载 |
| 全仓斜杠输入入口统一补齐 `.kb-mention-wrap` 镜像背板、光标入深底块自动反白（`.is-caret-on-solid`）及已发送气泡 `.kb-mention-pill` 实底色胶囊 | 覆盖 Vixi 胶囊框、Agent 对话框、任务追问/补充框、办公室命令栏 `#officeOmniDock`、汇报气泡 `#officeBriefingReplyInput`、剧场补充框、CEO/工位派工框、待办派工框及移动端 `#mcComposeInput` |

## 真实踩坑与恢复办法

| 观察 | 根因与防回归措施 |
| --- | --- |
| 初版浅半透明底 + `1px` 内描边线框（`rgba(..., 0.12~0.26)` + `inset 0 0 0 1px`）且沿用 `<textarea>` 原字色，在浅色下黑字压浅蓝框像普通搜索高亮、且左右内边距显得局促 | 当检测到关键词（`.has-kw-hl` / `:has(.kb-mention-hl)`）时，将 `<textarea>` 设为 `-webkit-text-fill-color: transparent` 并保留原生 `caret-color`，由背板统一渲染正文与高对比实底色标签；通过 `data-hl` + `::after` 以 `0.88em` 字号居中绘制在 `1em` 透明占位盒上，兼顾充足胶囊内边距、词间留白（`.is-open-*` / `.is-adj-*` / `.is-tight-*`）与零光标偏移 |
| 光标处于浅色主题深色实底标签（如 `/goal` 蓝底）内部时深墨色光标对比度偏弱 | 新增 `_syncComposerCaretSolidState()` 监听输入与 `selectionchange`，当单点光标位于深底实心标签区间内时自动切换 `caret-color: #FFFFFF`，敲击空格跳出标签瞬间恢复容器主字色光标 |

## 验证证据

- **离线 / 自动化回归**：
  - `node --test tests/composer_keyword_highlight.test.cjs`（4 项词法边界、项目线 Skill 作用域隔离、相邻块间距类、URL/路径/邮箱零误判与 `#taskN` 组合单测通过）
  - `PYTHONPATH=. python3 tests/verify_composer_keyword_blocks_ui.py`（覆盖桌面暗色/Codex `/goal` 独立与多关键词混排、浅色与 `/stop` 警示态、办公室 `#officeOmniInput` 及 `390×844` 移动端 Grok Bot 真图与零偏移断言通过）
  - `bash scripts/verify.sh --ci` 全量门禁与 macOS `arm64` Electron `Veeco.app` 打包构建核验通过
