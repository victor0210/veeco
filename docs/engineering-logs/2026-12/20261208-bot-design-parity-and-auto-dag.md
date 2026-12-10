# 2026-12-08 Veeco Bot 视觉 1:1 对齐设计图与真实任务自动生成 DAG 树图

## 现象与根因

1. **视觉与布局偏差**：
   - 桌面端同时渲染 `#appTitlebar`（38px）与 `.bot-v4-topbar`（48px）形成双顶栏；左侧栏顶部额外占位 42px 的「新会话」大框按钮；
   - DAG 画布缺少浅色点阵网格底纹，节点卡片第一行与第二行重复展示进度文本导致长 slug 截断，左侧浮动控制条图标被默认按钮 padding 压缩，同列垂直依赖边未走垂直连线；
   - 底部胶囊输入框发送按钮误用波形图标而非向上箭头 `↑`。
2. **真实任务未自动生成树图**：
   - `secretary_graph._project_external_sources_into_graph()` 仅在存在 `workflow_run` 或 `collab.task_links` 时且 `not existing_nodes` 时才投影节点，未覆盖真实 Veeco 任务的 `task_todolist`、`task_plans.steps_json`、`work_track_items`、`task_stage_specs`/`task_phases` 多阶段流水线与 `task_turn_changes` 轮次记录；
   - `sync_matters_from_sources()` 未对活跃 `tracking` 事项预投影图谱，导致左侧栏仅显示「单任务」；
   - `get_node_live_snapshot()` 调用了不存在的 `stream_bus.snapshot()`（实为 `stream_bus.get_snapshot()`）与不存在的表 `code_change_files`（实为 `task_turn_changes`），导致实时输出流与 `+N -M` 代码改动统计缺失。

## 关键改动

- **后端自动 DAG 投影与实时快照**（`workbench/secretary_graph.py`、`workbench/secretary_prep.py`）：
  - 实现 `_build_task_auto_graph()` 与 `ensure_auto_projected_graphs()`：按信息丰富度自动从 `task_links`、`task_todolist`、`task_plans.steps_json`、`work_track_items`、`task_phases` + `task_turn_changes` 多阶段/多轮次构建真实 DAG（保留手动编排 DAG 与暂停覆盖），并在首轮投影后立即回写 `one_line_meta`（`N/M`）与阻塞 `sub_bucket`；修复 `task_plans` 分支在 `blocked` 任务下的首个未完成步骤状态映射；通过 `_pick_turn_change_label()` 与 `_effective_turn_diff_stats()` 过滤 `.pnpm-store/`、`.runtime/`、`.agents/`/`.claude/`/`.codex/`/`.gemini/` 缓存与元文件噪声，优先高改动源码文件命名轮次节点并剔除虚假大文件数；通过 `_clean_live_progress_label()` 过滤原始 shell 命令/URL 与裸图片文件名，并通过 `_strip_md_plain()` 统一清理 `error_summary`/`brief_text`/`stream_lines`/`preview_nodes` 中的原始 Markdown 标记（如 `**...**`），同时在 `steps` 回退日志中去重与顶部摘要重复的首行；
  - 修复 `stream_bus.get_snapshot()` 与 `task_turn_changes` 查询（按轮次节点精确归属单轮 Diff、非轮次节点取最新轮快照，避免跨轮次重复累加同一工作区文件数），补充 `task_plans.steps_json` 作为结构化 `live_steps` 回退源，按阶段节点 `stage_idx` 隔离已完成/等待/运行态实时快照，返回 `live_steps`、`cmd_label`、`brief_text`、`elapsed_text` 与 `diff_summary`；
  - 修正默认焦点节点选择（优先最高活跃阶段首个运行节点）、侧边栏折叠计数算术一致及父 DAG 子任务去重（避免已被父 DAG 挂载的子任务重复冒出为独立事项）；
  - 实库精修：新增 `_extract_blocker_summary()` 在多句阻塞原因中优先提取实际阻塞子句（避免卡片截断丢失关键原因）；修正多阶段自动投影中运行阶段 `started_at` 继承上游阶段完成时间/实时活跃时间而非任务创建时间，并将轮次副文案精简为 `第 N 轮` 避免窄卡截断；扩展 `_is_noise_change_path()` 过滤时间戳+UUID 证据文件与二进制图片/媒体噪声（消除实库 `1788504641179-0a8997af-...` 节点名与虚假文件计数污染），并修正活跃轮次节点在旧 `task_turn_changes.created` 下的计时漂移（消除 `42h51m`/`43h05m` 误报）及无日志时回退为清晰推进提示；在 `build_on_demand_briefing()` 补充「推进中任务」清单；`ensure_auto_projected_graphs()` 与 `sync_matters_from_sources()` 同步刷新已转入 `todo/verify`（待验收）的多节点任务 DAG，避免任务完成后 `bot_task_nodes` 残留过期 `running` 状态。
- **桌面端单顶栏合并与左侧栏精简**（`static/views.js`、`static/bot.js`、`static/app.css`）：
  - 保留 54px 全局图标栏并与 `#appTitlebar` 左槽及 Bot 事项栏统一底色（浅色 `#F8F8FA` / 暗色 `#161619` + 1px 细分割线），消除窗口红绿灯下方色阶断层；桌面端将 Bot 页头（面包屑/节点状态/操作按钮/规则选择器）与左侧 `🔍` / `+` 快捷按钮上收至 `#appTitlebar`（左槽 354px 与 54px+300px 对齐，侧栏折叠时回落 300px 保持零错位），移除 `.bot-v4-topbar` 双顶栏与 42px「新会话」大框；移动端（`<=768px`）自动回退展示页内顶栏与侧栏工具；左侧子节点树去除了冗余左竖线、强化阻塞子项标题与激活子项图标的深墨对比度，并通过 `_botShortBlockTag()` 清洗残留 Markdown 后输出简洁阻塞短标签（`缺权限`/`证书过期`/`待返工`/`已超时`）；底栏「习惯与规则」计数改为无底色深墨数字、左侧栏底色统一 `#F8F8FA`。
  - 修复切换至「推进中」Tab 时停留在自由对话的问题：点击「推进中」即自动聚焦顶部多节点 DAG 事项并展开左侧子节点树，单点即可直接看到 DAG 树图与实时流；并在自由对话简报区无论是否已有历史对话均保留「查看推进中关系图 (N)」一键直达芯片；切换事项时自动收起旧事项的未固定树（保持仅聚焦事项展开，避免多层树积压挤出视口）；在全局 Tooltip 控制器（`static/views.js`）增加按 `cmd|key` + 指针坐标防抖抑制，彻底消除点击全景切换按钮后原地弹出残留黑框提示（`收起回实时流`）遮挡画布的问题。
- **DAG 画布、实时流与胶囊输入 1:1 视觉还原**（`static/bot_graph.js`、`static/bot.js`、`static/agent.js`、`static/app.css`）：
  - 引入 20px 点阵画布底纹、全站统一 12.5px 细矢量状态图标（1.3px/1.35px 细描边，替代粗重图标与系统字符 `↻`/`•`；运行态旋转弧线增强为 245° 深墨实色弧，彻底区分执行中与等待态）、统一胶囊筛选条（紧凑视图 `焦点 N` 与全景 `仅焦点链路 N` 统一采用因果链路节点数）、15px 矢量控制栏图标、仅在阶段节点数 `>= 2` 时才折叠为双层堆叠阶段卡（避免单节点阶段误折叠为 `1/1 展开`）、紧凑折叠仅在阶段无焦点/阻塞/运行/直系上游节点时才兜底补卡（避免无关已完成兄弟节点混入焦点视图并连出粗黑线）、非因果链路已完成边统一下沉弱化、选中节点采用 `#F6F6F8`（暗色 `#24242B`）轻灰底 + `1.6px` 墨色描边（阻塞态独立红框高亮）、强化折叠阶段 `#FAFAFC` 双层堆叠阴影与左侧分段 Tab 槽 `#ECECF1` 层次、全景状态胶囊加粗强调当前聚焦节点名、零重复双行节点排版、紧凑/全景画布宽屏自动水平居中；全景模式卡片恢复 `198×50px` / `colGap 44px` 均衡比例（1440px 视口 100% 铺满四列泳道，与全景设计图 1:1 对齐），紧凑模式在 `<=204px` 高密度高度约束内校准卡片至 `178×38px` / `overflow 22px` / `colGap 36px` / `rowGap 5px` / `padY 7px`（消除 `0.96x` 缩放与首尾卡贴边，保持 `scale(1)` 与 `>=11px` 上下呼吸间距），同时修复紧凑模式根节点向首列盲目扇出实线与同列折叠溢出胶囊（如 `+2 项 · 2完`）向上回环绕行与左侧入边交叉打结的问题（跳过同列 overflow 回环边，保留跨列折叠边）；全景模式基于上游重心（barycenter）的跨列水平对齐与 100% 适配（稀疏单节点线性阶段泳道自适应垂直居中，同列垂直依赖自动留出 `>=40px` 呼吸间距并清晰展示向下虚线箭头）、非焦点节点降噪至 `0.40` 透明度（暗色 `0.36`）并强化焦点链路边框对比度、因果链路等待边对比度增强、紧凑视图折叠汇总胶囊边按节点对去重并弱化为浅灰虚线、自适应紧凑画布高度、根节点按是否含并行阶段精准显示 `N 项并行` / `N 个阶段`、缩略图视口框与闪烁光标；
  - 节点实时流与底部胶囊输入区统一 `780px` 像素对齐（消除紧凑摘要单字折行），支持结构化步骤行（步骤行内标识符采用去灰框等宽排版）、绿/红 `+N -M` Diff 统计、轻量化左侧竖线与细边框终端日志块、时间戳灰化与 `200 OK`/`✓` 语义高亮，并修复 SSE 订阅事件名为 `stream_bus` 真实事件（`text_delta`/`tool_start`/`tool_end`/`status`/`stage_start`/`done`）；胶囊输入框发送按钮统一为向上箭头 `↑`。

## 验证记录

- 单测：`PYTHONPATH=. python3 -m unittest tests.test_secretary_v4 -v` — 11/11 通过（含新增真实任务自动 DAG 投影与 `stream_bus.get_snapshot` / `task_turn_changes` 快照回归测试）。
- E2E 与真图视觉自检：`PYTHONPATH=. python3 tests/verify_bot_ui.py` — 全部断言通过，并在浅色/暗色/全景/折叠/规则/真实任务直发/390×844 移动端逐图目检确认无截断、无溢出、对齐误差 `<=1.5px`。
- 全仓门禁：`bash scripts/verify.sh --ci` 通过（481/481 Python 单测 + 全部 Node/Electron/CSP/白名单检查通过）。
