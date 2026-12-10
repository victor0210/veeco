# Veeco 秘书（Veeco Bot v4）：合并单左栏 + 事项前置消化 + 20 节点 DAG 树图与直出实时流 + L2 冷静期自迭代

- **日期**：`2026-12-08`
- **分支**：`dev/pc`
- **范围**：后端存储/预消化/图谱/冷静期自迭代 + 全套 v4 API/SSE + 前端单左栏/DAG 画布/Dots 单行胶囊输入 + 自动化单测与 8 张 Playwright 真图验收

## 1. 核心架构与产品升级

1. **增量数据模型（`workbench/secretary_store.py`，`VEECO-COLLAB-003` 只增不破）**
   - 新增 7 张向后兼容表：`bot_matters`、`bot_matter_links`、`bot_task_nodes`、`bot_task_edges`、`bot_cooldown_queue`、`bot_habits`、`bot_upgrade_proposals`，均带 `line` 组织线隔离与 `revision` 乐观锁。
   - 保留旧版 `/api/bot/overview`、`/api/bot/dispatch` 等 v1–v3 契约兼容移动端与扩展端。
2. **前置消化与去重引擎（`workbench/secretary_prep.py`）**
   - 飞书告警洪峰（如 52 条同源 500 报错）按指纹自动归并至单一 `bot_matter`（`source_count=52`、`52条`）；`bot_matter_links` 统一关联 `task` 与 `work_track` 防止同名分裂。
   - 已完成但未验收交付归入 `todo/verify`（「待验收」），仅在用户显式点击「验收通过并归档」后迁出至 `archived`。
   - L0 零 Token 规则门禁实时套用 `bot_habits(kind='filter')`，支持纯按需简报（`GET /api/bot/briefing`）。
3. **多任务 DAG 图谱与直出实时流（`workbench/secretary_graph.py` + `static/bot_graph.js`）**
   - 统一投影秘书拆解子任务、`work_tracks`、`collab.task_links` 与 `my_workflow_runs`。
   - 左侧同位控制锚点（`left: 14px`）贯穿三态：`collapsed`（40px 因果轨迹条）、`compact`（~236px 智能阶段折叠视图，`N > 6` 自动将全完成/全等待列折叠为堆叠阶段簇，保留焦点/直接上游/阻塞/运行中节点）、`panoramic`（全高泳道画布 + BFS 因果链路高亮 + 非链路 `0.26` 降噪 + 滚轮缩放/拖拽平移 + 小地图 + 底部实况条）。
   - 点选任意节点直接在下方呈现无框实时流（复用 `GET /api/task/<tid>/stream` 与 `GET /api/bot/matters/<mid>/graph-stream` 双 SSE），阻塞节点内联红边解阻条并支持 1 键解阻唤醒下游等待节点。
4. **L2 冷静期执行器与双轨自迭代（`workbench/secretary_autonomy.py`）**
   - 后台精准唤醒守护线程（`app.py` 挂载 `secretary_autonomy.autonomy_loop`），执行前 5 重校验并在 SQLite 事务外执行：全局暂停校验、白名单已批准校验、乐观锁原子抢占、重启/休眠超 600s 宽限转暂停防陈旧外发、飞书 `feishu_proxy_echo_log` 回声熔断。
   - 轨道 A（自动生效）：信息捞回、静默/折叠、改稿风格对比与自然语言指令自动写入 `bot_habits`，最多注入 5 条高相关 `tone` 习惯至系统提示词。
   - 轨道 B（人工审批，`VEECO-PROD-001`）：L2 白名单起步留空（0 条生效），连续 5 次零改稿直发自动生成待批准提案，仅人工点「批准」后生效。
5. **前端黑白极简 + 克制信号红与 Dots 单行胶囊（`static/bot.js` + `static/bot_graph.js` + `static/agent.js` + `static/app.css`）**
   - 合并单左栏（300px，`richPicker` 工作线切换 + 冷静期条 + 待处理/推进中•/信息三态 + 无卡片一句话列表 + 底部「习惯与规则 / 团队与飞书」双入口）。
   - 复用 `#agentForm` 扩展 `variant: 'pill'` Dots 单行通用胶囊输入：支持节点内嵌焦点胶囊、`+` 菜单单轮切模型（`model_override` 仅本轮生效，不污染全局默认）与「习惯与规则」顶栏全局默认模型 / 冷静期 / 暂停自动控制。
   - 三端静态白名单同步注册 `/bot_graph.js`（`static/index.html`、`workbench/server.py`、`remote_access.py`、`cf_tunnel.py`）。

## 2. 踩坑与关键修复

- **`store.one()` 未命中抛 404**：`workbench/store.py` 中 `one()` 在无记录时直接抛出 `Problem(404)`，新建 `secretary_store.maybe_one()` 专用于允许空结果的查重/探活查询。
- **`feishu_proxy_echo_log` 字段对齐**：实际表结构为 `(chat_id, msg_hash, auto_sent, created_at)`，已统一按 `sha256(body)[:24]` 与 `auto_sent=1` 对齐飞书回声熔断。
- **REST `DELETE` 空请求体 415**：`workbench/server.py` `request_data()` 对空体 `DELETE` 请求放行返回 `{}`，使 `DELETE /api/bot/habits/<id>` 正常工作。
- **20 节点画布自适应防裁切**：`applyBotGraphGeometry()` 在紧凑态与全景初始挂载态同时按容器宽高自动计算缩放系数，避免底部 `+M 项` 溢出胶囊或右侧阶段列被裁切，且默认焦点优先取最深运行节点使首尾已完成/等待阶段自然折叠为堆叠簇；左侧控制条 tooltip 按方向避让全景筛选栏并在切态时自动收起。
- **合并单左栏与历史已完成任务防刷屏**：桌面端进入 Veeco Bot 时通过 `#workspace:has(.bot-v4-shell)` 自动收起全局二级 `.sb-pane`（保留 54px 图标条），彻底消除双左栏并释放 +220px 画布空间；超过 72 小时的历史已完成任务不自动涌入「待验收」，仅近 72h 新交付或已纳管事项进入验收队列；移动端 `390×844` 胶囊输入框单行省略防占位符裁切。

## 3. 验证证据

- **离线单测与全仓门禁**：
  - `tests/test_secretary_v4.py` + `tests/test_bot_hub.py` + `tests/test_feishu_bot_drafts.py`：11/11 通过（覆盖 52 条告警归并、20 节点 DAG 因果链路与解阻唤醒、L2 5 重门禁/重启宽限/回声熔断、双轨自迭代与全套 HTTP 路由及三端白名单一致性）。
  - `bash scripts/verify.sh --ci`：全仓 Python/JS 语法、三端白名单、CSP 零内联 `style=`、零裸 `<select>`、脱敏扫描与全量 Node/Python 测试通过。
- **离线 Playwright E2E 与 8 张真图视觉复核（合成数据）**：
  - `tests/verify_bot_ui.py` 8/8 通过并逐图复核：亮/暗事项对话、20 节点紧凑折叠、20 节点全景大图+因果高亮、左侧同位收起态+阻塞解阻、习惯与规则页+提案批准、胶囊 `+` 单轮切模型、`390×844` 移动端（零裸 `<select>`、零水平溢出、流与胶囊输入框对齐误差 `<= 1.5px`）。
- **本机常驻服务自动重启与健康核验**：已按 `VEECO-OPS-004` 通过脱离父进程后台延迟脚本重启 `local.apliot.server`，核验 `/health` 与 SQLite `PRAGMA integrity_check`。
