# 2026-12-08 · 飞书个人代理与三层隐私知识库（Phase 1）落地

## 背景与产品决策

基于 `veeco-feishu-proxy-kb-rfc.md` 拍板的 3 项核心决策，将 Veeco 连接飞书后的能力升级为两大高频闭环，并在 `dev/pc` 上完成 Phase 1 实现：

1. **飞书个人代理（Personal Feishu Proxy）**：默认监听 `selected`（私聊 + 勾选群），顶栏支持一键快速切换 `私聊 + 勾选群` ↔ `全部活跃（非免打扰）` ↔ `全部(含免打扰)`，并支持会话级黑白名单（`inherit / include / exclude`）与工作线绑定。
2. **可扩展分级自治引擎（Autonomy Policy Matrix）**：V1 默认上限 `A1 (research_draft)`（自动只读预研 + 4 维自 Review + 拟稿，正式立项与外发由人 1 键拍板），数据模型与策略解析原生支持 `A0 / A1 / A2 / A3-lite` 按「会话 > 工作线 > 全局」覆写，并内置防双代理死循环的 Echo-Loop 熔断锁。
3. **三层隐私知识库与飞书写入围栏（Write Jail）**：
   - **L1 本机私密（默认）**：个人私聊与复盘优先沉淀至本机 SQLite + `0600` `.runtime/personal-kb/*.md`，永不自动上传；
   - **L2 个人飞书目录（可选）**：仅写本人 `my_library` 下 `Veeco 个人知识库`；
   - **L3 团队飞书公共专属目录**：严格受 Write Jail 围栏约束（仅允许向已登记的专属根目录子树增删改查，组织原有文档严格只读，写入越界直接 `403` 拦截），L1/L2 晋升至 L3 必须经脱敏 Diff 预览（抹除本地路径、密钥、手机号、邮箱、飞书 ID）并由本人确认；支持验证计数与一键编译 `SKILL.md` 草稿。

## 关键实现与工程取舍

- **SQLite 保持 `PRAGMA user_version=5` 向后兼容与零写锁只读视图**：所有新增表（`feishu_proxy_policies`、`feishu_proxy_chats`、`feishu_proxy_items`、`feishu_proxy_echo_log`、`kb_spaces`、`kb_entries`）均以增量 `CREATE TABLE IF NOT EXISTS` 挂载于 `workbench/store.py`，确保随时切回 `master` 无损启动；`feishu_proxy.overview` / `resolve_effective_policy` 与 `feishu_kb.overview` 在缺失默认行时返回纯内存默认视图（`PRAGMA query_only=ON` 下零写入），且 `workbench/server.py` 将 `ceo_channels.feishu_auth_status()` 移出 SQLite 事务外并复用单次探测结果。
- **4 层防限流漏斗**：`active_time` 水位线增量门控、单轮会话/消息预算上限与限流指数退避、免打扰群零 Token L0 规则预筛（未命中折叠为 `muted_digest`）、短窗消息语义聚合（修复非 thread 连续消息聚合键误判）。
- **UI 信息架构**：复用「团队协作」全屏双栏工作台，在「协作工作流」下新增「飞书个人代理」与「知识与经验库」两个子菜单；同步扩展 `static/app.js` 命令路由以承接 `fproxy*` 与 `fkb*` 动作。

## 验证记录

- **真实 `lark-cli 1.0.77` 协议探测与防坑校准**：
  - 只读实测 `im +chat-list --as user --types p2p,group --sort active_time` 与 `--exclude-muted`、`wiki +space-list`，发现 `lark-cli 1.0.77` 的 `+chat-list` 按活跃度排序但响应体省略 `active_time` 字段，据此将 `sync_chats_from_feishu` 升级为 `active_rank` 排名跃迁 + 周期兜底水位线，避免未变动低位会话在每轮重复触发拉取；
  - 实测 `drive +inspect --dry-run`、`docs +create --dry-run`、`docs +update --dry-run`，修正 `drive +inspect` 必须显式传 `--url` 参数，确认 `docs +update --command append` 走非破坏性 `block_insert_after`（`block_id="-1"`）。
- **单测与全仓门禁**：新增 `tests/test_feishu_proxy_and_kb.py`（6 组核心回归，覆盖 3 档范围、水位线与 `active_time` 缺失排名稳定性、免打扰预筛、短窗聚合、策略优先级、Echo-Loop 熔断、Write Jail `403` 拦截、`drive +inspect --url`、脱敏 Diff、Skill 编译及 `PRAGMA query_only=ON` 零写锁只读与事务外探测隔离）；`bash scripts/verify.sh --ci` 全绿（81 Python / 37 JS 语法、全部 Node 与 395 条 Python 单测、严格 CSP 与零裸 `<select>` 通过）。
- **离线 Playwright 真图视觉复核**：在隔离临时库上验证桌面暗/浅色、三层知识库、脱敏 Diff 预览弹窗、策略矩阵弹窗与 `390×844` 移动端，零控制台报错、零裸 `<select>`、零水平溢出（`overflow=0`）。
- **真机服务状态与待验项**：`local.apliot.server` 已重启并核验 `/health`（`feishu_proxy: ok`）与 `.runtime/workbench.sqlite3` `PRAGMA integrity_check=ok`（`user_version=5`）；在授权飞书账号下通过 UI 点击「立即扫描」拉取真实会话消息、以及初始化 1 个真实 `Veeco 协作空间` 目录完成端到端云文档写入，待用户按需实机触发确认。

## 第二轮真机体验打磨（降噪提炼 · 交互收口 · 权限自检与 1 键补授权）

基于首次真机扫描暴露的 3 类真实体验问题完成闭环重构：

1. **交互收口与首屏免迷路**：
   - 将原分散在标题栏、控制条与空态框的扫描动作统一收拢至「飞书个人代理」主控条右侧（`扫描飞书` 主按钮紧邻范围胶囊与可点击的 `覆盖 X / Y 个会话 · 管理会话 ›`）；移除正文中多余的 `刷新飞书会话` / `本地演练` 按钮堆砌；
   - 进入「飞书个人代理」且已登录飞书但尚未扫描（`0/0` 会话）时自动触发首次扫描，切换范围发现新增未扫描会话时行内直接出现「立即扫描新范围」提示条。
2. **5 级降噪与信息提炼 + 紧凑卡片 UI 重构**：
   - **根因诊断**：真机 45 张待处理卡中 34 张来自飞书 `p2p` 形态的自动化应用机器人卡片（`sender_type="app"` / `cli_*`），另有寒暄回复（「嗯嗯，慢慢弄」「先上吧，后面再调，哈哈」）、已回复旧消息及同会话 3 分钟碎片重复建卡；
   - **后端重构**：新增机器人/应用通知拦截、对话轮次已回复判定（区分「好的稍等」类暂缓回复与实质已答复）、中英寒暄低噪过滤器、30 分钟同会话合并与 pending 去重 upsert、无模板废话的 `headline`/`why_care`/优先级排序，以及无损 `reclean_pending_items` 与 `dismiss-batch` / `restore` 接口；实机 45 张卡片一次性收敛至 4 项重点（自动折叠 34 条机器人推送 + 2 条寒暄 + 5 条同会话重复卡）；
   - **前端重构**：去掉每卡常驻 4 枚自评胶囊、重复标题/引用和常驻文本框，改为紧凑可扫读卡片（`.team-triage-card`）+ 分类筛选条（需关注 / 待回复 / 待建任务）+ 按需展开内联回复框 + 底部可查看/一键恢复的「已自动过滤」折叠区。
3. **飞书权限主动探测与 1 键增量补充授权**：
   - `ceo_channels._probe_lark_cli()` 解析 `identities.user.scope`，向前端输出 `capabilities`、`missing_scopes`、`missing_capability_hints`（实机精准探测出已就绪读/写权限、仅缺 `im:message.send_as_user`）；
   - 新增 `mode="grant_scopes"` 走 `lark-cli auth login --scope ... --no-wait --json` 增量 Device Flow（不影响已有登录态），前端在缺失发送权限时主动呈现精简能力条与「一键补充授权」引导，且发送报错解析 `stderr` 结构化 JSON 返回 `403` 友好中文提示，彻底消灭原始 JSON 弹窗。

### 补齐真机实测暴露的 5 项细节缺陷与闭环验证

1. **修复前端授权接口 404 与 SQLite 写锁**：`static/team.js` 增量授权路径由 `/api/ceo/feishu/auth` 修正为真实路由 `/api/im/feishu/auth`；`workbench/server.py` 将 `/api/im/feishu/status` 与 `/api/im/feishu/auth` 移出 `store.tx()` 事务外，避免外部 `lark-cli` 阻塞数据库写锁；新增 `window` `focus` / `visibilitychange` 自动静默完成探测（`quick=True`）及 `console_url` 飞书后台直达按钮。
2. **修复 `lark-cli` 伪 XML 与 `[Image: img_v3_...]` 解析顺序**：新增 `_normalize_lark_text()`（先于 `_strip_speaker_prefixes()` 执行），将 `<file key="..." name="X"/>`、`<card title="X">`、`[Image: img_v3_...]`、`<at>` 解码为可读纯文本，消除原始标签泄露与 `邮箱助手：邮箱助手:` 重复前缀。
3. **过滤纯验证码与零碎口语、分流纯文件同步**：过滤纯 4–8 位验证码（如 `860102`）与实时短信收发口语；纯文件附件（如 `2026 BR.pdf`）不再误判为 `reply_draft`，改归 `context_note`（`priority='fyi'`）收进「顺手了解 · 文件与同步」折叠区，不再拉高主列表与红点计数。
4. **消除 QA 验收日志误召回 + 结构化要点提炼**：`_recall_relevant_notes()` 跳过 `### 验收结论` / `**验收结论` 自动质检日志并剔除通用停用词，彻底消除无关历史结论污染；新增 `_extract_key_points()`（多轮对话优先聚焦最新追问、提炼 2–4 条短要点，前端 `.team-triage-points` 渲染）及事务外可选快速 LLM 语义提炼（`_maybe_llm_refine_items`）。
5. **实机与自动化验证**：
   - 真机库实跑 `reclean_pending_items`：待处理红点从 45 收敛至 **1 条真正需拍板事项**（另 1 条纯文件收进「顺手了解」、45 条噪音/机器人/验证码折叠可随时恢复、3 条免打扰通知合并为 1 条）；
   - `tests/test_feishu_proxy_and_kb.py` 9/9 通过，`bash scripts/verify.sh --ci` 全绿（81 Python / 37 JS 语法、全部 Node 与 398 条 Python 单测）；
   - Playwright 暗色/浅色/展开回复框/`390×844` 移动端真图复核通过（零控制台报错、零裸 `<select>`、零内联样式、零溢出，实测点击「一键补充授权」成功调通 `/api/im/feishu/auth` 并渲染确认码）。

## 第三轮 UI/交互重构（Linear Inbox × IM 聊天双栏分屏工作台）

针对「单列居中长卡片太重、顶部控栏与权限横幅占用过高、关键消息无法快速筛选扫读」的真实体验痛点，彻底重构「飞书个人代理」视图：

1. **全宽边到边 Inbox + IM 双栏分屏（`.fp-workspace` / `.fp-split`）**：
   - 将顶部控制卡片 + 105px 琥珀色权限横幅 + 筛选栏整体收敛为 **1 条 44px 极简工具条**（范围胶囊 + 可点会话覆盖数 + 紧凑缺失权限胶囊 + 自动巡检开关 + `扫描飞书` 主按钮；仅在发起增量授权时动态展开单行确认条）；
   - **左栏（Inbox 速扫列表，292–344px）**：本地即时搜索（`/` 聚焦、保持输入焦点不丢失）+ 4 等分主桶（`重点 / 顺手看 / 已过滤 / 已处理`）+ 重点子过滤（`全部 / 紧急 / 待回复 / 待建任务`）+ ~66px 轻量会话行（头像 + 优先级小圆点 + 会话名 + 短时间 + 单行提炼标题 + 类型标签 + 悬停快捷忽略/恢复），支持 `j/k`、`↑/↓` 与 `E` 键盘极速分诊；
   - **右栏（IM 对话流 + AI 提炼简报 + 吸底回复框）**：顶部简洁会话操作头（`1 键建任务` / `存私密库` / `在飞书打开` / `忽略`），正文先呈精简 AI 提炼要点卡，再以真实 **IM 左右聊天气泡** 呈现原始消息与已发送回复（单条超长消息自动折叠并提供「展开全文」），底部吸底 IM 输入框与对话区严格等宽对齐（实测误差 `0.00px`），支持 `⌘↵` 快速发送与切换会话不丢草稿；
   - **移动端（`<= 760px`）主从切换**：默认全宽 Inbox 列表，点选会话平滑切入 IM 详情（自动收起顶部导航标签与工具条、底部回复框严密避让 `.mc-tabbar`），点「← 列表」一键返回。
2. **后端零 Schema 破坏增量结构化消息**：`workbench/feishu_proxy.py` 在 `self_review_json` 中向后兼容写入 `chat_messages[]` 与 `sent_reply_text`/`sent_at`（SQLite 保持 `user_version=5`），旧数据同时由前端智能分段拆分为可读 IM 气泡。
3. **验证与真图自检**：
   - 新增 `test_im_chat_messages_and_sent_reply_metadata_persist` 回归（`tests/test_feishu_proxy_and_kb.py` 10/10 通过），`tests/verify_team_fold_ui.py` 与 `bash scripts/verify.sh --ci` 全绿；
   - Playwright 桌面暗/浅色、知识库参考、已发送右侧气泡、`390×844` 移动端列表与详情真图复核通过（零控制台报错、零裸 `<select>`、零内联样式、水平溢出 `0px`、内容与输入卡对齐误差 `0.00px`）。
