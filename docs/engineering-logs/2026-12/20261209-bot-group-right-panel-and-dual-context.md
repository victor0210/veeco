# 2026-12-09 · Veeco Bot Group 默认工作区（左侧窄 Bot 栏 + 右侧任务面板 + P0/P1 双层上下文）

## 背景与目标

围绕单线专注执行与跨 Bot 进度透明的诉求，参考 GrokBot 窄侧边 Bot Group 形态，将 Veeco 默认 Bot 工作区升级为四段式布局：

1. **最左应用主导航（52px） → 左侧窄 Bot Group 栏（64px） → 中央主对话与双层上下文舞台 → 右侧任务与进度面板（304px）**。
2. 支持随时新建/编辑/删除子 Bot（13 种形象 × 12 种配色 + `richPicker` 绑定工作线 + 同步策略切换），每个子 Bot 拥有独立持久化对话线程（不污染项目侧边栏）。
3. **P0 / P1 双层上下文**：每个子 Bot 拥有高优先级独占上下文（P0，防跨线/并行任务稀释），同时接入全组共享上下文层（P1，遵循工作线隔离边界），默认每轮对话结束后自动提炼一句结论回写共享层（支持单 Bot 切换为「仅只读共享」）。
4. **响应式右侧面板**：宽屏（`> 1120px`）默认展开，窄桌面（`<= 1120px`）自动收起，移动端（`<= 760px`）从右侧滑出抽屉并提供遮罩与显式关闭按钮。

## 关键实现与取舍

- **增量 SQLite 表（`VEECO-COLLAB-003`）**：在 `workbench/bot_group.py` 新增 `bot_group_members` 与 `bot_shared_memories`（`CREATE TABLE IF NOT EXISTS`），随 `workbench/store.py` 自动初始化，切回旧版本无损。
- **Prompt 双层注入顺序**：`bot_group.build_group_prompt_block()` 严格先输出 `【P0 当前 Bot 高优先级独立上下文】` 再输出 `【P1 Bot Group 全组共享上下文】`，并按 `line` 过滤 peer 与共享记忆，严格遵守 `VEECO-PROD-002` 组织线隔离。
- **每轮自动提炼回写**：`workbench/agent_core.py` 在 Bot 线程回合落库后调用 `bot_group.record_turn_context_sync()`，自动过滤寒暄/无实质回复（如「你好」「收到」），`ctx_mode == "rw"` 时同步写入 P0 与 P1，`ctx_mode == "ro"` 时仅更新本 Bot P0 焦点。
- **草稿与附件按子 Bot 隔离**：`static/views.js` `resolveActiveAgentDraftScope()` 将子 Bot 自由对话草稿域细化为 `bot:member:<botId>`（主总管保留 `bot:global`），避免切换 Bot 时未发送草稿与粘贴图片串线。
- **全站设计规范对齐**：新建/编辑 Bot 弹窗工作线选择器统一复用 `richPicker` + `#apPopover`（零裸 `<select>`），配色走 CSS token 类名（零内联 `style` / 严格 CSP），内容区与底部输入卡像素对齐（误差 `<= 1.5px`）。

## 验证记录

- **后端单测与 API 集成**：`python3 -m unittest tests/test_bot_group.py tests/test_bot_hub.py tests/test_secretary_v4.py -v`（24/24 通过）。
- **全仓统一门禁**：`bash scripts/verify.sh --ci`（语法、卫生、CSP/裸 `<select>` 静态扫描、Node 测试、494 项 Python 单元测试全通过）。
- **Playwright 真图视觉与 E2E 验收**：
  - `PYTHONPATH=. python3 tests/verify_bot_group_ui.py` 通过（暗色/浅色桌面、新建 Bot 弹窗 13 形象×12 配色、子 Bot 草稿隔离、P0/P1 双层上下文抽屉、全组总览、右侧面板折叠与窄屏自动收起、`390×844` 移动端滑出与关闭）。
  - `PYTHONPATH=. python3 tests/verify_bot_ui.py` 回归通过。
- **运行态核验**：本地 `local.apliot.server` (`127.0.0.1:8765`) 与实库已启用新表并健康响应。
