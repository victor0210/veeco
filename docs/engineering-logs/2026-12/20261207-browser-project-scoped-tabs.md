# 2026-12-07 右栏内置浏览器按项目自动过滤标签页与「全部」切换

## 背景与根因

- Veeco 右栏内置 Chromium（`shared`，CDP `:9304`）由所有项目共享，并通过 `apliot-browser group-open` 彩色标签组隔离多 Agent 并发任务。
- 此前右栏标签栏直接平铺全部标签页，且 `browser_pool.assign_tab_group` 会将 `antigravity:<24位line_id>` 截断到 32 字符，同时 Electron `WebContentsView` 标签条目未记录所属项目 `line`，导致：
  1. 切换到其他项目（如从 `demo-core` 切回 `veeco`）时，右栏仍展示前一个项目后台自动化测试的页面（串台）；
  2. 在无标签页的项目内打开/输入网址时，可能复用或覆盖其他项目正在执行的标签页。

## 改动摘要

1. **全链路项目归属元数据（`line`）**：
   - `workbench/browser_pool.py`：新增 `_infer_line_from_group()`，放宽标签组名长度上限至 64 字符并在 `_slot_status_for_spec` / `open_group_tab` / `new_tab` / CLI `group-open`（兜底读取 `APLIOT_LINE`）中完整透传 `line`。
   - `workbench/agents.py`：为托管 Agent 子进程注入 `APLIOT_LINE`。
   - `desktop/electron/tab_state.js` & `desktop/electron/main.js`：新增 `inferLineFromTab()`，每个嵌入式标签页记录并透传 `line`，子窗口弹窗与右键「在新标签页打开链接」继承原标签 `line`；`findReusableBlankTab()` 按 `line` 隔离，禁止跨项目复用空白页；`browserCloseTab` 支持 `preferredNextTabId` 防关闭时闪切至其他项目。
   - `static/native_bridge.js`：`browserNavigate` / `browserCloseTab` 透传可选 `opts`；标题栏可点击排除列表补充 `.ap-live-scope-seg`。
2. **右栏按项目自动过滤 +「全部」切换**：
   - `static/browser_live.js`、`static/views.js`、`static/app.css`：默认开启「当前」项目过滤模式，兼容新 `line` 字段与历史截断 `group_name`/`group_id`；标题栏提供紧凑 `[ 当前 | 全部 N ]` 分段切换（其他项目有后台页时显示柔蓝计数），「全部」模式下展示项目微标签；当前项目无标签时自动隐藏原生 `WebContentsView` 并展示隔离起始卡与一键「查看全部标签页 (N)」；切项目自动同步恢复对应项目上次激活页，地址栏/快捷链接/`Cmd+W` 严防覆盖或误关其他项目后台标签。

## 验证记录

- `node --test tests/electron_tab_state.test.cjs`：9/9 通过。
- `python3 -m unittest tests.test_browser_pool`：26/26 通过。
- `python3 tests/verify_browser_project_scope_ui.py` & `python3 tests/verify_embedded_link_open_ui.py`：Playwright 亮/暗双主题 E2E 与真图核验通过，零 Console/CSP 错误。
- `bash scripts/verify.sh --ci`：全量语法、单测、CSP/裸 `<select>` 门禁通过。
