# Veeco v0.5.0 · 智能浏览器登录态路由与多端双向互联网络（M1–M2）

- 日期：2026-12-14
- 分支：`feat/veeco-v0.5.0`
- 关联版本：`0.5.0`

## 背景与目标

`v0.4.x` 在复杂任务执行与多人多设备协作中暴露出两项核心短板：
1. **网页与 CLI 登录态割裂**：任务默认在右栏内置隔离浏览器（`:9304`）或无凭证 CLI 环境下运行，遇到 `401 Bad credentials` 或企业 SSO 登录墙时只能停机等待用户手动打字指示“去用我本机已登录的浏览器”，且旧版 `veeco-tab-bridge` 仅接了调试接口，未与执行 Worker（CLI / MCP）及工作线域名策略打通。
2. **单机绑定限制与多端协同缺口**：桌面端只能查看本机 `127.0.0.1` 工作台，无法在保留本机后台任务运行的同时连入另一台电脑（如工位台式机 ↔ 随身笔记本，或同事授权的项目线）；手机端（PWA / iOS / Android）每次扫码配对新电脑都会覆盖旧电脑的会话凭证与证书指纹。

## 关键设计与改动

### M1 · 智能浏览器登录态路由与零 Keychain 受控桥接（`VEECO-BROW-002`）
- 新增 [workbench/browser_auth.py](../../../workbench/browser_auth.py)：
  - **严格安全底线**：绝不读取或解密 macOS Keychain（杜绝 TCC 弹窗与合规风险），绝不拷贝磁盘 `Cookies` SQLite 数据库；仅通过只读探测 `ext_bridge` 在线状态与 Chromium `Preferences` JSON，结合 MV3 扩展在后台 `Veeco · <Line>` Tab Group（`activate: false`）执行已授权域名的页面交互。
  - **工作线级域名策略与任务临时授权**：支持 `ask_on_auth_wall`（默认）、`auto_allowlist`、`isolated_only` 三档策略，规则存储在 `meta`（`browser:auth_policy:<line>`），任务级单次授权（`task_browser_grant:<tid>`）在完成、取消、删除、归档、重置工作线等全部 7 条生命周期路径自动吊销。
  - **HMAC 能力租约与零污染发现**：Worker 执行阶段签发绑定 `(task_id, line, stage)` 的 HMAC-SHA256 租约写入 `<store_root>/bridge_leases/<tid>.json`（非 Git 临时工作目录辅以 `.veeco_browser_bridge.json`，`finally:` 自动清理，杜绝污染用户 Git 仓库工作树），并在 `<store_root>/bin/apliot-browser` 自动生成 CLI 垫片注入 `PATH`。
  - **一键登录态授权卡**：`build_browser_auth_question` 生成结构化 `kind: "browser_auth"` 待确认问题（`opt_local_once` / `opt_local_remember` / `opt_builtin_login` / `opt_skip`）；自由文本回复不会静默授予个人浏览器权限（遵守 `VEECO-PROD-001`）。
- 升级 [workbench/ext_bridge.py](../../../workbench/ext_bridge.py)、[extensions/veeco-tab-bridge/background.js](../../../extensions/veeco-tab-bridge/background.js)、[workbench/browser_pool.py](../../../workbench/browser_pool.py)、[workbench/mcp_server.py](../../../workbench/mcp_server.py)：
  - `ext_pair_tokens.json` 收紧为 `0o600`；扩展端每次 `read_dom / click / fill / wait / scroll / key` 均实时复验 `tb.url` 是否仍匹配当前 `line` 与 `allowed_domains`，阻断 `302` 跳转到第三方 SSO 域后的越权读取。
  - 全量 CLI 与 MCP 执行引擎对等支持 `apliot-browser ext-* / request-auth` 与 `veeco_local_browser_* / veeco_request_browser_auth`。

### M2 · 电脑双向互联（`电脑 A ↔ 电脑 B`）、同事工作线隔离与手机多机切换
- 新增 [workbench/device_identity.py](../../../workbench/device_identity.py)、[workbench/peers.py](../../../workbench/peers.py)、[workbench/session_scope.py](../../../workbench/session_scope.py)：
  - **向后兼容表结构（`VEECO-COLLAB-003`）**：保持 `sessions` 严格 4 列不变（确保随时切回 `master` 无损运行），新增附属表 `session_meta` 与 `peer_hosts`；跨机凭据独立保存在 `<store_root>/peer_secrets.json`（`0o600`），绝不写入 SQLite 或 `/api/state`。
  - **零重定向 CA 锁定流式代理与一步双向配对**：`:8766` 新增公开 `GET /api/lan-ca.pem`，配对前在事务外校验根证书 SHA-256 指纹并构建 `SSLContext(CERT_REQUIRED, cadata=ca_pem)`；使用 `http.client.HTTPSConnection` 零自动重定向代理 JSON、SSE 实时流及大文件 Range 上传下载，拦截 SSRF 与 `198.18.0.0/15` Fake-IP，并在 `relay/server.mjs` 拦截 `/api/peers/*` 强制单跳拓扑。
  - **默认拒绝（Default-Deny）同事协作线网关**：`access_scope == "lines"` 会话在 `Handler.session(db)` 统一经 `enforce_scoped_endpoint_access` 白名单校验，过滤快照与秘书工作区数据，彻底隔离 `personal` 线与宿主设置/Provider/MCP/文件树/Git 接口，并将作用域纳入 `_STATE_SNAPSHOT_CACHE` 缓存键杜绝跨会话串流。
- 桌面端、移动 PWA 与原生 iOS / Android UI：
  - [static/app.js](../../../static/app.js)、[static/views.js](../../../static/views.js)、[static/slash_plan.js](../../../static/slash_plan.js)、[static/mobile_codex.js](../../../static/mobile_codex.js)、[static/app.css](../../../static/app.css)：新增顶栏主机切换胶囊、`#apHostSwitcherPopover` 跨电脑待拍板浮层、一键「切回本机」、设置「设备与安全」双面板、本人/同事分级配对弹窗与 `browser_auth` 一键授权卡；同时修复历史 `static/app.css` 末尾 `.sk-bsync-ok-dot` 缺失闭合花括号隐患。
  - 原生 iOS（`ios/VeecoMobile/`）与原生 Android（`android/VeecoMobile/`）：`KeychainStore` / `ProfileStore` 升级多主机名册无损迁移，`ConnectionManager` 按 `hostID` 隔离 `VeecoAPIClient` 与 TLS 证书指纹锁定，支持一键切换电脑及并行拉取「其他电脑待拍板」，并修复 Android `PendingQuestion` 对结构化对象选项的反序列化兼容。

## 验证证据

- **单元与双实例真 TLS 集成测试（离线/合成隔离环境）**：
  - [tests/test_browser_auth_v050.py](../../../tests/test_browser_auth_v050.py)：5/5 通过（覆盖域名策略、任务全生命周期吊销、自由文本防误授、HMAC 能力令牌、Git 工作树零残留及 `302` 跨域重定向阻断）。
  - [tests/test_peer_mesh_v050.py](../../../tests/test_peer_mesh_v050.py)：3/3 通过（覆盖 `sessions` 4 列兼容、SSRF/Fake-IP 拦截、篡改证书指纹拒配、一步双向配对、同事 `lines` 权限隔离、SSE 与二进制流式代理）。
- **Playwright 多主题与移动端真图视觉 E2E（隔离双节点服务）**：
  - [tests/test_v050_ui_e2e.py](../../../tests/test_v050_ui_e2e.py)：通过并逐张人工审阅浅色、暗色及 `390x844` 移动端共 8 张实测截图，0 CSP 违规、0 裸 `<select>`、0 控制台报错。
- **独立三角色自迭代验收（`veeco-dev-goal-skill` / `VEECO-ENG-011`）**：
  - 方案 Review Agent 预审收敛 14 项架构与安全边界；
  - 独立验收 Agent 经 3 轮对抗核验（含真机 `:8766` TLS 移动 PWA 单跳代理、同事 `lines` 会话跨接口全文 JSON 零泄漏扫描、个人 Chrome `browser_auth` 跨端防劫持），确认 `P0 = 0, P1 = 0`，签发终验 `PASS`。
- **原生端编译与全仓门禁**：
  - iOS `xcodebuild -scheme VeecoMobile -sdk iphonesimulator build` 编译成功（`** BUILD SUCCEEDED **`）；本机未安装 Android SDK，Kotlin 代码完成静态对齐核验。
  - `bash scripts/verify.sh --ci` 全量 1,568 项测试门禁通过。
