# 2026-12-10 · 工作线切换器与快捷设置浮层纯文本「V」占位徽标语义化替换

- **适用版本 / 分支**：`v0.3.0` · `feat/veeco-v0.3.0`
- **涉及模块**：`static/views.js`、`static/bot.js`、`static/app.js`、`static/bot_graph.js`、`static/app.css`、`tests/verify_unified_rail_and_settings_menu_ui.py`

## 关键取舍

| 取舍 | 原因与影响 |
| --- | --- |
| 右侧栏工作线切换器（`botV4LinePicker`）移除静态高反差白块 `V`，改为 `richPicker` 动态语义线性图标 | 原 `.bot-v4-brand-badge` 固定显示纯文本字符 `V`，既不表达「切换工作线」含义，切换具体项目后也不随状态变化，且左侧 `20px` 徽标区域无法触发下拉；现按选项类型动态映射 `layers`（全部工作线多层聚合）、`briefcase`（无绑定仓库的个人工作线）与 `folder`（项目/仓库工作线），触发胶囊与 `#apPopover` 下拉列表、新建 Bot 绑定工作线、规则范围选择器与项目重指派弹层同步联动，并让 `.bot-v4-line-btn` 铺满整个容器消除左侧点击死区 |
| 左下角一级快捷设置浮层（`#apSettingsQuickMenu`）头部由纯文本反色 `V` 方块改为中性微浮雕底块 + Veeco 官方折翼矢量标识（`ICONS.logo`） | 「Veeco 工作台 · 本机服务运行中」属桌面端身份头部，使用与桌面应用图标同源的折翼矢量标识替代系统字体 `V`，并将底块从暗色下刺眼的纯白反色块收敛为与 `.team-lockup-tile` 一致的中性次级表面（`--sqm-surface` / 暗色微透明描边底块） |
| 同名同类全仓巡检收口 DAG 根节点 `.bg-root-badge` | 同步将 `static/bot_graph.js` 中「主 Bot」根节点的 `8.5px` 纯文本 `V` 圆点替换为 Bot 语义矢量图标，全仓不再残留纯文本 `V` 占位徽标 |

## 验证证据

- **离线 / 自动化回归与真图复核**：`PYTHONPATH=. python3 tests/verify_unified_rail_and_settings_menu_ui.py`、`bash scripts/verify.sh --ci`（含全仓语法、CSP/裸 `<select>` 门禁、Node 单测与 615 项 Python 单测）全部通过；已完成桌面端浅色、暗色/Codex 皮肤及 `390×844` 移动端抽屉真图视觉复核，并核验本机 `127.0.0.1:8765` `/health` 与静态资源 `ETag` 热更新就绪。
