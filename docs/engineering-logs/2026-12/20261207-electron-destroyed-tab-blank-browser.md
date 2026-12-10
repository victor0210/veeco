# Electron 内置浏览器已销毁标签页残留导致右侧空白起始页修复（2026-12-07）

## 背景与根因

用户点击聊天中的链接（如 `http://localhost:3000/tools/live-translator/`）后，右侧浏览器面板展开，但顶部无标签页、地址栏为空、界面停留在「在上方输入网址开始浏览」空白卡片，而 CDP (`:9304/json/list`) 中实际已创建多个目标页。

现场排查确认三段叠加根因：

1. **外部关闭/销毁 `WebContents` 后未从 `tabs` Map 清理**：`desktop/electron/main.js` 的 `createEmbeddedTab()` 未监听 `wc.once('destroyed', ...)`，网页 `window.close()` 或 CDP 关页导致 Electron `WebContentsView.webContents` 变为 `undefined` 或已销毁状态，但残留条目仍留在内存 `tabs` Map 中。
2. **`buildBrowserState()` 及多处裸访问抛 `TypeError`**：遍历 `tabs` 时直接执行 `entry.view.webContents.isDestroyed()` / `.getURL()`，触发 `TypeError: Cannot read properties of undefined (reading 'isDestroyed')`；同时控制服务 `GET /tabs` 未包裹 `try/catch`，异常会导致 HTTP 请求挂起超时。
3. **前端静默吞错锁死空白态**：`static/browser_live.js` 中 `openBrowserLive()` 的 native 分支使用空 `catch {}` 吞掉了 IPC 报错，`_apLiveNativeState.tabs` 保持 `[]`，导致 `isBlank === true`，进而让 `syncNativeEmbeddedBrowserFrame()` 始终向主进程发送 `visible: false`。

## 关键改动

- **新增 `desktop/electron/tab_state.js`**：
  - 封装 `getLiveWebContents()`、`pruneDestroyedTabs()`、`findReusableBlankTab()`、`buildBrowserStateSnapshot()`，统一安全读取 `entry.view.webContents`，自动剔除 `undefined` / `isDestroyed()` / 读取抛错的失效标签页并回切 `activeTabId`。
- **加固 `desktop/electron/main.js`**：
  - 全文件消除对 `entry.view.webContents` 的裸访问，统一经由 `tab_state.js` 存活校验与自动剪枝。
  - `createEmbeddedTab()` 在注册 `tabs` 后绑定 `wc.once('destroyed', () => handleTabDestroyed(id, entry))`，外部关页时自动从 `tabs` 和 `contentView` 移除、关闭残留批注态并同步最新状态。
  - `destroyTab()` 在遇到已失效条目时即便 `tabs.size <= 1` 也会彻底删除，避免单个死条目永久卡住 `ensureAtLeastOneTab()`。
  - 控制服务 `GET /tabs` 增加 `try/catch` 兜底返回 `500` JSON，`POST /tabs/open` 补齐 `pruneDeadTabs()` 与空窗口保护。
- **打包与启动监听同步**：
  - `desktop/electron/package.json`（`build.files`）与 `scripts/veeco-electron` 增量重打列表同步纳入 `tab_state.js`。
- **前端错误可见与自愈（`static/browser_live.js`）**：
  - `openBrowserLive()` 与 `resumeInlineBrowserView()` 的 native IPC 错误不再静默吞掉，失败时记录控制台错误、渲染「无法打开浏览器」错误卡片与重试按钮并弹出 toast；记录 `_apLivePendingRetryUrl` 支持一键重试原链接；后续收到有效 `onNativeEmbeddedBrowserEvent` 时自动清错恢复。
- **回归测试与门禁**：
  - 新增 `tests/electron_tab_state.test.cjs` 覆盖 `webContents === undefined`、已销毁、读取抛错、全死列表、空白页复用与打包契约检查。
  - `scripts/verify.sh` 改为自动运行全部 `tests/*.test.cjs`，确保 Electron 单测纳入本地钩子与 CI。

## 验证记录

- 单元测试：`node --test tests/electron_tab_state.test.cjs tests/electron_link_policy.test.cjs`（10/10 PASS）
- E2E 回归：`PYTHONPATH=. python3 tests/verify_embedded_link_open_ui.py`（PASS）
- 全量校验：`bash scripts/verify.sh --ci`（75 Python / 31 JS-MJS / 28 Node tests / 352 Python unittests 全部通过）
- 真机打包重启：重打 `desktop/electron/dist/mac-arm64/Veeco.app` 并重启后实测控制端口 `/tabs`、`browserState` 及点击链接打开右侧内置浏览器正常渲染。
