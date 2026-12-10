# 2026-12-09 · 输入框粘贴图片（`[图片]` 占位符）全链路修复与 Veeco 秘书发消息留驻当前对话

- **适用版本 / 分支**：`v0.1.2` · `dev/pc`
- **涉及模块**：`static/views.js`、`static/app.js`、`static/office.js`、`static/mobile_codex.js`、`workbench/uploads.py`、`workbench/bot_hub.py`、`workbench/server.py`、`tests/weekly_preview.test.cjs`、`tests/test_composer_clipboard_media.py`

## 现象与根因

1. **输入框粘贴图片变成 `[图片][图片][图片]`**：
   - 从微信、飞书、富文本或部分 macOS 应用复制图片时，剪贴板常以 `text/plain` 携带 `[图片]` / `[Image]` 占位符，而真实图片位于 `text/html`（`data:image/*` 或 `file://` 本地缓存路径）、macOS `NSFilenamesPboardType`（含无扩展名缓存文件）或原生 `NSPasteboard`（`public.png` / `public.jpeg` / `public.tiff`），浏览器 `clipboardData.files` 为空，或被 `isLikelyFinderFolderClipboard` 误判为 Finder 文件夹，最终退化成直接粘贴占位文本。
2. **Veeco 秘书发消息 / 交办任务后自动跳转新任务**：
   - 此前 `dispatchNewSessionTask` 在 Bot 模式下创建任务后主动切换 Tab/聚焦到新任务事项，导致用户从「Veeco 秘书 · 自由对话」或当前聚焦事项被强行带离。

## 关键改动

- **全端粘贴图片增强（`static/views.js`、`static/office.js`、`static/mobile_codex.js`、`workbench/uploads.py`、`workbench/server.py`）**：
  - `isLikelyFinderFolderClipboard` 排除 `[图片]` 等占位文本与常规图片文件名，避免误走文件夹路径分支。
  - `extractHtmlClipboardImages` 解析 `data:image/*`、`file://` 本地文件与应用私有/远程 `<img>` 协议（`https?`/`blob`/`wxfile`/`lark`/`feishu`/`applewebdata`）。
  - `handleComposerPasteEvent` 支持：Electron `syncClip` 本地文件（含带 `[图片]` 占位或空文本时的无扩展名缓存文件）、HTML `data:image/*` / `file://`、纯 `[图片]` 及「正文 + `[图片]`」混合粘贴，兜底调用 `/api/composer/import-local-files` 与 `/api/composer/clipboard-media`（后端通过 macOS JXA `NSPasteboard` / Linux `wl-paste` / `xclip` 读取原生图像与文件并按魔数嗅探转存），成功后自动剥离 `[图片]` 并保留正文；若仅含受限远端/私有协议图则弹出提示而非灌入 `[图片]`。
- **Veeco 秘书发消息/提任务保持留驻当前对话（`static/app.js`、`workbench/bot_hub.py`、`workbench/server.py`）**：
  - `dispatchNewSessionTask` 在 Bot 模式下不再劫持焦点跳转至新任务或强切事项视图，改为留在当前自由对话或当前聚焦事项内，通过 `/api/bot/thread/record-task`（支持 `preserve_active_thread` 避免覆盖自由对话主线）直接回显消息与内联任务卡片（「打开完整会话」「查看事项 / 前往推进中」），并静默刷新左侧栏计数与列表。

## 验证证据

- **Node 单测**：`node --test tests/weekly_preview.test.cjs`（19/19 通过，覆盖 `[图片]` 误判防护、`data:image`/`file://`、混合正文+`[图片]`、私有协议 `wxfile://` 提示、Electron 无扩展名缓存文件导入）。
- **Python 单测**：`python3 -m unittest tests/test_composer_clipboard_media.py tests/test_bot_hub.py -v`（9/9 通过）。
- **隔离 Playwright E2E + 暗色真图复核**：在独立临时库与随机端口实测新会话连续粘贴 `data:image` / `file://` / 混合正文+无扩展名缓存图均正常生成缩略图且零 `[图片]` 残留；在「Veeco 秘书 · 自由对话」（左侧停在「推进中」）连续发送任务与「测试测试」，以及在已聚焦事项内新建任务，页面均稳定停留在当前对话流并展示内联任务卡片。
- **全仓快检**：`bash scripts/verify.sh --quick` 全部通过（89 个 Python 文件、39 个 JS/MJS 文件与全套 Node 单测）。
