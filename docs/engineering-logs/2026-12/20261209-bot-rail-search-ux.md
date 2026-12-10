# 2026-12-09 · Veeco Bot 右侧任务栏搜索体验重构（跨状态聚合、关键词高亮与命中摘要）

## 背景与痛点

在 Veeco Bot 右侧任务栏搜索关键词（如 `感觉`）时，旧实现仅对当前 Tab 与底部 `已完成` 做简单单行过滤，存在五类体验问题：

1. **无高亮、截断看不出命中原因**：单行省略标题被右侧徽标挤压，关键词在标题末尾或正文摘要中时直接被截断，无法判断为什么命中。
2. **仅过滤当前标签且未隐藏无关区块**：顶部三态 Tab 仍显示未过滤总数，且 `各 Bot 实时进度` 区块仍占满顶部空间。
3. **搜索框出现双 `×` 按钮**：`<input type="search">` 浏览器自带清除按钮与外侧自定义 `×` 按钮并排显示，交互含义混淆。
4. **不支持多词组合搜索与子节点检索**：仅做整串 `in` 匹配，无法搜索空格分隔多词或任务子步骤/节点。
5. **已完成命中项对比度过低**：沿用静默灰单行样式，扫描成本高。

## 改动摘要

- **后端跨状态检索与摘要生成**（`workbench/secretary_prep.py`）：
  - 在 `build_workspace()` 新增向后兼容字段 `search`（`query` / `terms` / `total` / `counts` / `items`），一次返回 `tracking` / `todo` / `info` / `archived` 全桶命中与分桶计数；查询时已归档扫描上限提升至 300 条。
  - 支持空格分隔多词 AND 匹配，覆盖标题、摘要、子节点/当前步骤、工作线名与验收方式，按标题整串 > 标题全词 > 摘要/节点 > 状态活跃度排序。
  - 清洗 Markdown 噪声与模板前缀，生成围绕命中词居中的 `search_match.snippet` 与 `snippet_source`（`digest` / `node` / `preview` / `line` / `verify`）。
- **右侧面板独立搜索模式与高亮交互**（`static/bot.js`、`static/app.css`）：
  - 重构搜索栏为单壳 `.bot-v4-search-box`（禁用原生 webkit 清除键，消除双 `×`），保留内侧清空关键词 `×` 与外侧 `取消`；支持 `Escape` 退出、`↑`/`↓` + `Enter` 键盘直达，完整保持 IME 组合输入稳定；`loadBotWorkspace` 增加 `reqQuery` 竞态防覆盖校验。
  - 激活搜索词后自动切换至专注搜索结果视图：隐藏未过滤三态 Tab 与 `各 Bot 实时进度`，展示命中总数、跨状态即时筛选胶囊（`全部` / `进行中` / `待处理` / `信息` / `已完成`）、2 行完整标题、`<mark class="bot-search-mark">` 关键词高亮（短词 `<= 12` 字符加 `is-short` 不折行防止中文词被截断成两半）、命中上下文摘要（非标题命中标注 `摘要`/`子节点`/`工作线`/`验收` 来源）与底部独立元信息行。
  - 跨桶点击结果直接打开对应事项且保留当前搜索态，便于连续查看多条命中；当前工作线无命中时提供一键「在全部工作线中搜索」。

## 验证记录

- 单测：`python3 -m unittest tests/test_bot_rail_search.py tests/test_secretary_v4.py`（16/16 PASS）
- Playwright UI 与真图自检（暗色 / 浅色 / Codex 皮肤 / `390×844` 窄屏）：
  - `python3 tests/verify_bot_rail_search_ui.py` PASS
  - `python3 tests/verify_bot_panel_ux_ui.py` PASS
  - `PYTHONPATH=. python3 tests/verify_bot_ui.py` PASS
- 全仓门禁：`bash scripts/verify.sh --ci` PASS（547/547 Python 单测 + 全量 Node 测试 + 语法/CSP/白名单检查通过）
