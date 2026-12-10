# 2026-12-09 Veeco Bot 左侧因果阶段树与高密度视图精修

## 背景与根因

1. **原始数字串节点名来源**：`寄样升级` 任务在 `task_turn_changes.summary_json` 中包含大量 `data/tk-sample-sync-evidence/<13位毫秒时间戳>-<UUID>-*.png` 证据文件；旧版未过滤时间戳+UUID/图片证据路径，导致将其直接作为轮次节点标题（`1788504641179-0a8...`）并误计 80 文件改动。本轮进一步放宽 `_TS_HASH_NAME_RE` 以兜底清洗被截断的纯时间戳/短后缀残留。
2. **左侧树缺乏层次关系**：后端 `secretary_prep._attach_node_previews()` 已生成按因果阶段排序的 `tree_stages`，但前端 `static/bot.js` 仍渲染扁平 `preview_nodes` 且缺少树形连线，导致阶段先后顺序与父子归属不直观。
3. **图谱与实时流默认密度偏松**：紧凑图谱默认高度最高达 `268px`（卡片 `190×52`），下方实时流字号与行距偏宽（`14px` 摘要、`12px / 1.72` 终端框、多处 `12–20px` 垂直留白）。

## 关键改动

- **后端兜底清洗**（`workbench/secretary_graph.py`）：增强 `_TS_HASH_NAME_RE` 正则覆盖截断后的时间戳前缀（如 `1788504641179-0a8…`）及裸时间戳，确保读/写链路统一回退为语义化 `<阶段> · 第 N 轮`。
- **左侧因果阶段树**（`static/bot.js`、`static/app.css`）：
  - `_renderLeftMatterRowHtml()` 改为优先消费 `m.tree_stages`，按 `01 → 02 → 03 → 04` 因果阶段顺序渲染；单节点阶段直接作为一级分支点击聚焦，多节点阶段作为可折叠阶段枝干（默认自动展开含当前选中/阻塞/运行节点的阶段，其余阶段折叠并支持原地展开及阶段内「展开其余 N 项」），同时对同阶段轮次子节点去除重复阶段前缀；
  - 新增纯 CSS 树干与分支折线（`.bot-tree-children.is-relational`、`.bot-tree-branch`、`.bot-tree-leaf`，零内联样式，严守 CSP）。
- **图谱区与实时流高密度压缩**（`static/bot_graph.js`、`static/app.css`）：
  - 紧凑画布默认高度由 `264–268px` 压缩至 `108–204px` 自适应（默认 `176px`），节点卡缩至 `156×36`（全景 `168×44`）、列/行间距缩至 `28px / 4px`、字号收紧至 `11px / 10px` 并支持视口垂直居中；
  - 实时流容器 `.bot-v4-stream-scroll.is-node-live` 垂直内边距减半，摘要/步骤/终端框字号分别收紧至 `12.5px / 11.5px / 11px`（行高 `1.42 / 1.38 / 1.45`），同步修正移动端 `<=768px` 内边距确保与底部胶囊输入框保持 `<= 1.5px` 对齐。

## 验证结果

- `PYTHONPATH=. python3 -m unittest tests.test_secretary_v4 -v`：11/11 通过（含截断时间戳清洗与 `tree_stages` 顺序断言）。
- `PYTHONPATH=. python3 tests/verify_bot_ui.py`：全量 Playwright E2E + 浅色/暗色/全景/折叠/移动端 `390×844` 真图复核通过（新增左侧因果树、阶段折叠切换、紧凑画布高度 `<=206px` 与实时流字号断言）。
- `bash scripts/verify.sh --ci`：全仓语法、CSP/白名单与单测门禁通过。
