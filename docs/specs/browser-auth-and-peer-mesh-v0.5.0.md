# Veeco `v0.5.0` 工程落地规格书：智能浏览器登录态路由（M1）× 多端双向互联网络（M2）

- **目标分支 / Worktree**：`feat/veeco-v0.5.0`（`VERSION = 0.5.0`）
- **遵守规范**：`VEECO-PROD-001`（人工确认与幂等）、`VEECO-PROD-002`（组织线强隔离）、`VEECO-COLLAB-003`（SQLite 只增不破与三端白名单同步）、`VEECO-UI-001/002/003/005`（零裸 `<select>`、轻操作就地化、中性色阶 Token、移动端适配）、`VEECO-ENG-001/003/004/005/007/008/009`（严格 CSP、外部网络移出事务外、密钥 `0o600` 拆分存储、多 CLI 对等、零关键词硬补丁、反假绿实证测试）、`VEECO-BROW-001`。

---

## 模块一（M1）：智能网页与本地浏览器登录态路由（`VEECO-BROW-002`）

### 1.1 数据与密钥模型（`workbench/browser_auth.py`）
1. **按工作线隔离的域名登录态路由策略**（SQLite `meta` 键 `browser:auth_policy:<line_id>` 及全局默认 `browser:auth_policy:__global__`，查询统一走 `store.meta_prefix_rows`）：
   - `default_mode`: `"ask_on_auth_wall"`（默认：遇未登录自动探测本机浏览器并弹出一键授权卡，支持勾选在本工作线记住该域名）| `"auto_allowlist"` | `"isolated_only"`。
   - `rules`: `[{id, line, domain, match_subdomains, channel: "ext_bridge" | "cua_existing" | "isolated", created_at, updated_at}]`。
   - **强隔离不变量**：工作线 `A` 的授权域名绝不匹配或泄露给工作线 `B`（`__global__` 仅提供 `default_mode` 枚举，具体域名白名单严格绑定 `line`）。
2. **任务级临时浏览器授权票据**（`meta` 键 `task_browser_grant:<task_id>`）：
   - `{task_id, line, channel: "ext_bridge" | "cua_existing", allowed_domains: ["github.com", ...], granted_by: "button" | "user_reply" | "line_policy", created_at, expires_at}`。
   - **生命周期回收**：在 `workbench/store.py` 任务进入终态（`done` / `cancelled` / 归档）时自动清理 `task_browser_grant:<task_id>`（与 `tab_bridge` 吊销同生命周期）。
3. **本机 Worker 内部桥接鉴权（`<store_root>/browser_bridge_secret`，权限 `0o600`）**：
   - 仅限本机 `127.0.0.1` 回环且**严禁跨越 `X-Veeco-Remote-Gateway: 1` 或云中继**。
   - Worker 启动时注入环境变量 `VEECO_BRIDGE_TOKEN`、`VEECO_TASK_ID`、`VEECO_TASK_LINE`、`VEECO_LOCAL_API_URL`；每次调用 `/api/internal/browser/local-action` 时，服务端强校验：`127.0.0.1` 回环 + 无远端网关头 + `VEECO_BRIDGE_TOKEN` 常量时间比对 + `tasks` 表中 `task_id` 真实属于 `line` 且处于运行态 + 目标 URL 域名命中该任务的 `task_browser_grant` 或该工作线的 `browser:auth_policy:<line>`！
4. **零钥匙串弹窗的本机浏览器就绪探针（`probe_local_browsers()`）**：
   - 检查 `ext_bridge` 实时连接状态与活跃浏览器名；
   - 只读扫描 macOS/Linux 标准 Chromium 系（Chrome / Arc / Edge / Brave / Chromium）`Preferences` JSON 检测本地已装浏览器与扩展安装状态，**绝不读取/解密 `Cookies` SQLite 或触发 macOS Keychain 弹窗**。

### 1.2 `Veeco Tab Group Bridge` 扩展与 `ext_bridge.py` 升级（v0.5.0）
1. **持久化配对口令与断线自愈**：
   - `ext_bridge.py` 将配对口令按 `store_root` 持久化至 `<store_root>/ext_pair_tokens.json`（`0o600`），服务重启后原口令继续有效。
   - `extensions/veeco-tab-bridge/background.js` 升级：当 WebSocket 握手未达 `OPEN` 即触发 `onclose`（如口令失效返回 HTTP `401` 映射为 `1006`）时，自动清空内存与 `chrome.storage.local` 旧 `veecoToken` 并重走 `/api/browser/ext/pair` 自愈重连。
2. **MV3 按域名最小权限与交互能力补齐**：
   - `manifest.json` 升至 `0.5.0`，新增 `"optional_host_permissions": ["https://*/*", "http://*/*"]`（依然不申请 `cookies`、不默认开启 `<all_urls>`）。
   - `background.js` 严格维持 `assertManagedTab(tabId)`（仅操作 `Veeco · <工作线>` 标签组内标签页，`open_tab` 默认 `active: false` 不抢前台焦点，绝不读取用户私人未分组标签页），扩展 `read_dom`（80 个交互元素带稳定选择器）、`wait_for_selector`、`scroll_page`、`press_key` 与权限就绪检测（若某域名尚未在扩展侧获 `chrome.permissions.contains` 授权，在扩展弹窗/通知引导一键放行或自动回退受控通道）。
3. **全引擎工具链直通（`VEECO-ENG-007`）**：
   - `workbench/browser_pool.py` CLI 新增 `ext-status`、`ext-open`、`ext-navigate`、`ext-read`、`ext-click`、`ext-fill`、`ext-scroll`、`ext-close`、`request-auth`；并在 `agents.py` 运行时于 `<store_root>/bin/apliot-browser` 自动生成指向当前源码仓 `python3 -m workbench.browser_pool` 的可执行包装脚本前置入 `PATH`（消除外部手工 `~/.local/bin/apliot-browser` 指向旧版本 worktree 的隐患）。
   - `workbench/mcp_server.py`（`ScopedToolbox`）同步暴露 `veeco_local_browser_status`、`veeco_local_browser_open`、`veeco_local_browser_act`、`veeco_request_browser_auth`。

### 1.3 登录墙智能升级卡与续跑解锁闭环（`agents.py` + `turn_distill.py` + `store.py` + `task_queue.py`）
1. **首轮预路由（`_build_prompt`）**：若当前工作线已有授权走本地浏览器的域名，首轮即注入可用域名清单与 `apliot-browser ext-*` / `veeco_local_browser_*` 用法；对未预授权域名，指示遇到 `:9304` 或 CLI（如 `gh`）未登录阻塞时调用 `veeco_request_browser_auth(url, reason)`（或结构化提问）上报目标域名。
2. **智能登录态选择卡**：在 `turn_distill.py` / `store.py` 识别登录认证阻塞（含工具显式上报及未登录/401 问答），结合 `probe_local_browsers()` 自动生成结构化选项：
   - `opt_local_once`: `使用我本地已登录浏览器继续（仅限本任务 · <domain>）`
   - `opt_local_remember`: `使用本地已登录浏览器，并在当前工作线记住 <domain>`
   - `opt_builtin_login`: `在 Veeco 右栏内置浏览器中手动登录`
3. **续跑权限解锁**：当用户点击上述本地浏览器选项，或在处于 `browser_auth` 待答状态的任务下直接输入回复授权使用本地浏览器时，落库 `task_browser_grant:<task_id>`（勾选记住时同步写入 `browser:auth_policy:<line>`），并在 `_build_continuation_prompt()` 中显式解除该任务对 `<domain>` 的本地浏览器禁令、注入立即可用的本地浏览器桥接调用说明（若扩展未连接且用户显式授权本机浏览器，按任务作用域开放受控 `cua-driver` `existing-profile` 兜底）。

---

## 模块二（M2）：多端同时使用与双向互联（`电脑 A <-> 电脑 B` + `手机 A -> 电脑 A & B`）

### 2.1 统一设备身份与作用域会话模型（`workbench/device_identity.py` + `workbench/store.py` + `workbench/server.py`）
1. **持久设备身份（`<store_root>/device-identity.json`）**：
   - 字段：`{device_id: "vdev_<16hex>", display_name: "<可配置主机别名，默认 hostname>", platform: sys.platform, created_at}`。
   - 输出至 `/health`（仅暴露非敏感 `device_id`、`device_name`、`version`、`remote_gateway`）、`_terminal_info()`、mDNS `_veeco._tcp` TXT 记录（`id=<device_id>`）与 `veeco://pair?...&id=<device_id>&name=<name>`。
2. **`sessions` 表向后兼容增量列迁移（`VEECO-COLLAB-003`）**：
   - 在 `store.py` 启动迁移中幂等补充：
     - `peer_device_id TEXT NOT NULL DEFAULT ''`
     - `client_kind TEXT NOT NULL DEFAULT 'web'`
     - `platform TEXT NOT NULL DEFAULT ''`
     - `access_scope TEXT NOT NULL DEFAULT 'full'`（`'full'` 本人全工作线 | `'lines'` 指定工作线白名单）
     - `allowed_lines_json TEXT NOT NULL DEFAULT '[]'`
     - `created_at INTEGER NOT NULL DEFAULT 0`
     - `last_seen_at INTEGER NOT NULL DEFAULT 0`
3. **双通道鉴权与工作线级访问控制网关（`VEECO-PROD-002`）**：
   - `server.py:session(db)` 同时支持 `Cookie: apliot=<raw>` 与 `Authorization: Bearer <raw>`（凡带 `X-Veeco-Remote-Gateway: 1` 或非本机回环入口，一律拒绝 `name == '本机桌面'` 会话）。
   - **工作线范围强制隔离**：当当前请求会话 `access_scope == 'lines'` 时（同事协管模式，默认且强制剔除 `'personal'` 线）：
     - `snapshot()` 与 `mobile_snapshot()` 仅返回 `allowed_lines` 内的工作线、任务、候选卡、笔记、交付、Bot 线程（过滤主秘书与非授权线子 Bot）、专项与工作轨迹；
     - 服务端统一封装 `_assert_session_line_access(db, session_row, line_id)` 与资源反查校验（按 `task_id` / `candidate_id` / `thread_id` / `goal_id` / `track_id` / `upload_id` 反查所属 `line`），越权读写一律返回 HTTP `403`！
4. **带作用域与一步双向互配的配对接口（`POST /api/device/pair`、`POST /api/pair`）**：
   - `POST /api/device/pair` 支持 `{access_scope: "full"|"lines", allowed_lines: [...], label: "..."}`，存入 `meta["pair:" + sha256(code)]`（兼容旧版纯时间戳字符串读取）。
   - `POST /api/pair` 接收 `{code, peer_device_id, peer_name, client_kind, platform, reciprocal_offer?: {pair_uri, code, access_scope, allowed_lines}}`：
     - 验证单次消费配对码后写入扩展 `sessions` 行，既设 `Set-Cookie: apliot=...`（100% 兼容旧手机/PWA），又在 JSON 响应体返回 `{paired: true, session_token, device_id, device_name, access_scope, allowed_lines, terminal}`；
     - 若携带 `reciprocal_offer`，在 SQLite 事务提交**之后**（`VEECO-ENG-003`）自动异步/同步回连发起方完成反向注册，一次操作即达成 **`电脑 A <-> 电脑 B` 双向互配**！

### 2.2 桌面端点对点联邦代理（`workbench/peers.py`）
1. **存储与密钥分离（`VEECO-ENG-005`）**：
   - SQLite 新增 `peer_hosts` 表保存非敏感元数据（`peer_id`, `display_name`, `hostname`, `platform`, `lan_url`, `remote_url`, `relay_url`, `cert_sha256`, `preference`, `remote_access_scope`, `remote_allowed_lines_json`, `status`, `active_channel`, `latency_ms`, `attention_count`, `running_count`, `last_seen_at`, `created_at`, `updated_at`）。
   - 对端访问 `session_token` 严格拆分存储在 `<store_root>/peer_secrets.json`（权限 `0o600`），绝不入 SQLite 或回显给前端 JS！
2. **多路选路与局域网证书指纹强校验（事务外执行，`VEECO-ENG-003`）**：
   - 按 `preference`（`auto` | `lan` | `remote`）自动优先尝试 **`lan_url`（`:8766` TLS 握手后立即校验对端叶子/CA 证书 SHA-256 指纹与配对锁定的 `cert_sha256` 一致，不一致直接断连拒绝发送 Token！） -> `remote_url`（Tailscale/Tunnel 标准证书校验） -> `relay_url`（`https://m.veeco.dev/t/<node_id>` 云中继穿网兜底）**。
   - 支持局域网 mDNS `_veeco._tcp` 自动发现在线电脑列表（`GET /api/peers/discover`）。
3. **受控单跳 API 与 SSE 实时流代理（`/api/peers/<peer_id>/proxy/<subpath>`）**：
   - **安全防环与边界**：仅允许本机已登录会话调用；若请求本身带有 `X-Veeco-Remote-Gateway: 1` 且来自另一台 `desktop_peer`（或 `subpath` 以 `/api/peers/` 开头、或命中 `gateway_proxy.is_blocked_remote_path(subpath)`），直接拒绝（`403`），杜绝 `A -> B -> C` 多跳跳板与 SSRF！
   - **全链路透传**：上游统一注入 `Authorization: Bearer <token>` 与 `X-Veeco-Remote-Gateway: 1`；对 `/api/task/<tid>/stream` 采用 `TCP_NODELAY` 无缓冲逐块流式转发 `text/event-stream`，确保在电脑 A 查看电脑 B 的执行过程同样具备丝滑实时流；对 `POST /api/office/upload` 与 `GET /api/uploads/*` 支持二进制流透传；对 `tasks.revision` 与 `candidates.version` 保持透传（并在远端网关下的 `continue_task` 补齐 `revision` 校验防并发盲覆盖）。
4. **跨电脑轻量待办汇总（`GET /api/peers/overview`）**：
   - 后台以带 ETag 的 `GET /api/state?scope=mobile&lite=1` 轮询在线对端电脑，汇总每台电脑的在线通道、运行中任务数与待拍板事项摘要（供顶栏胶囊、聚合收件箱与刘海桌宠角标展示）。

### 2.3 桌面端、Web/PWA、iOS 与 Android 多端界面落地
1. **桌面与 Web 工作台（`static/app.js`, `static/views.js`, `static/app.css`）**：
   - 严守 `VEECO-UI-001/002/003` 与严格 CSP（零内联 `style=""`、零裸 `<select>`、复用 Agent 工作台中性色阶 Token）：
   - `#appTitlebar` 左上植入轻量**主机切换胶囊**（`richPicker` / `#apPopover` 下拉：本机、各已配对电脑及其连接通道/待拍板角标、连接新电脑）；切换到远端电脑时，`api()` 与任务 `EventSource` 自动切至 `/api/peers/<peer_id>/proxy/...`（`_stateEtag`、`liveTaskStreams` 与输入草稿按 `peer_id || 'local'` 命名空间隔离），并在顶栏与输入栏显示克制的 `[远端 · <电脑名> · 切回本机]` 提示防误操作。
   - **设置 -> 设备与安全** 新增：
     - **浏览器登录态路由策略**（默认策略 `richPicker` + 按工作线域名白名单增删 + 本机扩展连接状态与引导）；
     - **多端互联与设备管理**（局域网发现电脑一键配对、生成带「本人全部工作线 / 同事指定工作线」作用域的配对码、输入对端配对码并支持勾选「同时双向互配」、已连接手机与电脑列表及一键吊销）。
2. **移动端 Web / PWA（`static/mobile_codex.js`）**：
   - 升级顶栏终端切换器，支持在当前连接主机及其已配对电脑间一键切换，并提供「全部电脑待拍板」聚合卡片流（每张卡片标注所属电脑徽标，点击直接路由至目标电脑）。
3. **iOS 原生端（`ios/VeecoMobile/Sources/`）与 Android 原生端（`android/VeecoMobile/...`）**：
   - `KeychainStore.swift` 与 `ProfileStore.kt` 升级为多主机名册 `SavedHostRoster`（含每个主机的 `id`、`displayName`、`profile`、`sessionToken`、`lastConnectedAt` 及 `activeHostId`），启动时自动无损迁移旧版单主机配置；
   - `CertificatePinning.swift` 与 `CertificatePinning.kt` 改为按实例绑定 `pinnedCertSHA256`（消除多机并发探测全局竞态）；
   - `ConnectionManager` + `WorkbenchStore` + `InboxView`/`TasksScreen` + `TerminalView`/`TerminalScreen` 支持扫码/手动新增第 2、第 N 台电脑不覆盖旧电脑、顶栏主机秒切，以及并发拉取所有已保存电脑的 `lite=1` 待拍板事项展示「全部电脑」聚合待办。

---

## 三、`方案 Review Agent` 预审决议（P0-1..6 / P1-1..4 / P2-1..4 全数合入）

1. **`P0-1`（`sessions` 表 4 列零改动 + `session_meta` 附属表）**：严禁对 `sessions` 执行 `ALTER TABLE ADD COLUMN`，保持 `sessions(token, until, id, name)` 4 列兼容 `master` 分支 `INSERT INTO sessions VALUES(?,?,?,?)`；新增 `session_meta` 表通过 `LEFT JOIN` 读取作用域，保持 `self.session(db) -> str` 不变并新增 `self.session_info(db) -> dict`。
2. **`P0-2`（`access_scope == 'lines'` 默认拒绝白名单 + 双缓存按作用域隔离）**：对所有宿主配置（Provider/MCP/Skill/SSH/Device/Peer/LineContext/BrowserPool/Debug/Usage）前置 `_require_full_scope` 返回 `403`；`_STATE_SNAPSHOT_CACHE` 与 `_BOT_WORKSPACE_CACHE` 的键与 ETag 纳入 `(access_scope, allowed_lines)`；`lines` 会话派发任务强制限制于授权线并禁止 `computer_use` 与本机个人浏览器桥接（除非配对码显式开启 `allow_host_exec`）。
3. **`P0-3`（`:8766` Root CA 密码学签名链完整校验）**：`:8766` 提供 `GET /api/lan-ca.pem`，`peers.py` 先常量时间核对 `sha256(DER(ca_pem)) == pinned_cert_sha256`，再用 `SSLContext(CERT_REQUIRED)` + `load_verify_locations(cadata=ca_pem)` 完成 OpenSSL `CA -> Leaf` 签名链与 SAN 校验。
4. **`P0-4`（单任务 HMAC 能力令牌 + `.veeco_browser_bridge.json` 兼容预热池化守护进程）**：废除共享裸 `VEECO_BRIDGE_TOKEN`，改为每任务阶段签发 `HMAC_SHA256(secret, f"{task_id}:{line}:{lease}")` 写入工作区 `.veeco_browser_bridge.json`（`0o600`，阶段结束即删）并透传 `ScopedToolbox(task_id=...)` 与真实 `server_port`，解决 `codex app-server` / `agy acp` 预热进程环境变量冻结与跨线伪造问题。
5. **`P0-5`（防 SSRF / 禁重定向 / 剥离双端 Cookie 防串号踢下线 / 单跳防环）**：`peers.py` 使用不跟随重定向的 `http.client.HTTPSConnection` 并拦截回环/Link-Local/Fake-IP 与自环 `device_id`；去向剥离本机 `Cookie` 注入远端 `Bearer` + `Cookie: apliot=<peer_token>` + `X-Veeco-Remote-Gateway: 1`，回向强制剥离 `Set-Cookie`；四端网关统一封禁嵌套 `/api/peers/`；仅 `full` + `allow_reciprocal` 配对码允许反向注册。
6. **`P0-6`（Unpacked MV3 `host_permissions` 免手势死锁 + 实时 `tb.url` 与 `line` 双重重验 + 安全 Token 自愈）**：`manifest.json` 声明 `http/https` `host_permissions` 支持桌面与手机远程一键放行零弹窗死锁，在 `server.py` 与 `background.js` 每次操作前实时重验 `tb.url` 命中 `allowed_domains` 且 `managedGroups[tb.groupId].line == line`（防 302 跨域逃逸）；WS 断开仅在 `/api/browser/ext/pair` 返回 `200` 新口令时覆盖存储。
7. **`P1-1..4` & `P2-1..4`**：对齐真实 `/api/office/upload/<aid>`（含 `Range`）与前端 7 处绕过 `api()` 的调用（含 `bot.js` 双 `EventSource`、`graph-stream` 流超时豁免、`peerAssetUrl()` 与本机剪贴板文件跨机流式上传）；iOS 按 `hostId` 独立持有不可变 `VeecoAPIClient` 消除 `PinBox` 竞态并按 `hostId:` 隔离缓存；浏览器授权严格通过结构化 `option_id` / 显式授权按钮触发（零关键词正则猜测，`VEECO-ENG-008`）；收口全部 7 处任务/工作线终态授权吊销；`pair:` 统一走 `meta_prefix_rows` 双格式解析；`bump-version.py 0.5.0 --sync-all` 全端对齐。
