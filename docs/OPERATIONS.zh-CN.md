# Veeco 详细运维、远程接入与外部适配器指南

本文保留 Veeco 的完整本机运维、局域网/Tailscale/Cloudflare 远程接入、外部来源轮询、可执行交付适配器、知识源同步及飞书周报采集配置说明。日常快速上手请先查看 [README.zh-CN.md](../README.zh-CN.md) 或 [README.md](../README.md)。

---

## 一、本机启动与进程分离

运行时核心仅需 **Python 3.11+ 标准库**；局域网 HTTPS 配对启动器另需支持 `-addext` 的 OpenSSL。

在运行服务的 Mac 上直接访问 `http://127.0.0.1:8765` 即可进入。首次打开会核实连接属于当前 macOS 用户的本机浏览器，并建立桌面会话；本机直接网址无需设备码。服务尚未启动时可双击「打开电脑工作台.command」，即可启动服务并打开浏览器。本机浏览器身份无法核实时，启动器会提供本地一次性登录入口。

```sh
python3 app.py serve
python3 app.py pair
```

两条命令可分别在服务终端和配对终端运行。单独拆分执行进程时可使用 `serve --no-worker` 与 `worker`，共用同机数据目录；该模式下来源轮询与云端例程由带后台循环的 `serve` 或 `mobile.py` 启动。切勿在多个主机间同步运行中的 `.runtime/workbench.sqlite3` SQLite 文件。

---

## 二、手机配对与外出远程访问

### 2.1 局域网 HTTPS 秒级配对

在 Mac 上双击「连接工作台.command」，或运行 `python3 mobile.py` / `python3 app.py pair`。启动器检查本机服务并生成 15 分钟有效的一次性配对页面：

- 电脑可打开 `http://127.0.0.1:8765` 输入配对码；
- 手机在同一 Wi-Fi 打开配对页面所列的 HTTPS 地址并输入配对码（或直接用手机扫码）；
- 已配对终端可在工作台「接入与设置 → 手机与设备」生成另一台设备的独立配对码或断开指定终端。

初次 LAN 连接使用本机自签证书，首次信任时请核对服务输出的 SHA-256 指纹。

### 2.2 外出使用：Tailscale Serve 私网直连

Mac 运行 Veeco 专用的用户态 Tailscale 节点，登录用户的两个 LaunchAgent 分别维持 VPN 与手机入口。手机连接同一个 Tailscale 账号后，可用蜂窝网络直接访问工作台：

- **首次启用**：运行 `python3 remote_access.py login` 并完成官方设备授权；如果 Tailscale 要求开启 HTTPS，请在 Tailscale 管理台开启。
- **隔离原则**：手机入口只向节点所有者账号下的设备提供工作台，且仍要求独立的设备配对会话；私网代理验证 Tailscale Serve 提供的所有者身份头，仅监听回环地址；外部来源写入与云端回调路径不挂载。部署采用 Serve（不启用 Funnel，不广告子网或出口节点）。
- **日常使用**：完成登录后双击「连接工作台.command」，或运行 `python3 remote_access.py pair` 生成 15 分钟配对页。手机首次在 `*.ts.net` 地址输入配对码，之后沿用已配对设备会话。
- **状态与日志**：运行 `python3 remote_access.py status` 查看节点状态；后台日志位于 `~/Library/Application Support/Apliot/Tailscale/phone.log`。已有登录态与节点密钥仅由 Tailscale 本地存储，严禁加入 Git。
- **撤销与停用**：在工作台「接入与设置」断开对应设备，并按需在 Tailscale 管理台移除手机；如需停用当前登录会话的专用私网服务，可执行：

```sh
launchctl bootout "gui/$(id -u)/local.apliot.phone"
launchctl bootout "gui/$(id -u)/local.apliot.tailscaled"
```

如需跨登录保持停用，使用 `launchctl disable` 对应标签；恢复时先 `launchctl enable`。网络机制参考 [Tailscale Serve](https://tailscale.com/docs/features/tailscale-serve)。

### 2.3 外出使用：Cloudflare Tunnel 免 VPN 入口

若不希望在手机安装 Tailscale，可使用 `cf_tunnel.py` 启动本地加固版 Cloudflare Tunnel Portal（监听 `127.0.0.1:8768`）：所有业务数据仍留在本机，未登录公网流量仅可访问受限静态资源白名单与带速率限制的 `POST /api/pair`（需本机生成的一次性高熵配对码）。

---

## 三、在对话中完成第一项工作与我的流程

打开工作台默认进入 **Agent 工作台**。你可以直接在底部输入框发送自然语言需求（例如「把这条客户反馈整理成归档候选：导出超时需核对日志」或「梳理本周待确认事项」），Agent 会通过受组织线隔离的只读/起草工具创建或调出**内联决策卡**；仍须由你本人点击卡片上的**「确认并派工 →」**或**「确认生成周报」**才会正式派工。对话中回复「同意 / 确认」不会跳过按钮门控。

- 如已有更新的前端或服务版本未加载，先重启本机 `python3 app.py serve` 后再刷新 `http://127.0.0.1:8765`。
- 如需用表单填写或管理任务队列，可在侧栏或移动端底部导航切换任务视图。
- 原文归档通过本机逐字校验，无需调用模型；文稿与调研流程调用所选 Agent，引用准确性取决于可核验来源。
- 研发交付默认提供可读方案和代码文本；绑定本地项目目录或注册 `project` 交付目标后，才接入真实代码、构建、测试及发布流程。
- 「知识库」保存组织线内经验、反馈、近 30 天交付与返工统计及可选预判复盘；可分别关闭自动学习或通用经验共享。

### 我的流程（Workflow Reuse）

在「我的流程 → 新建流程」填写重复工作的固定要求、验收条件和执行者，或从已交付任务详情选择「保存为我的流程」：

- 新建后点「保存并使用」即可填写首次材料；之后直接在常用流程填入本次材料并确认录入。
- 如需更改交付目标或稍后核对，可点「加入待确认」；本人点击确认前，执行节点不会领走任务。
- 流程绑定创建时的组织线，修改或归档流程仅影响后续新生成的任务，不影响历史任务范围。

---

## 四、外部接入、模型路径与交付适配器

### 4.1 来源接入（IM / IMAP / Webhook）

- **飞书会话轮询**：绑定 `oc_` 会话 ID，使用本机已授权的 `lark-cli` 或自建应用凭据。
- **IMAP 邮箱**：使用来源 ID 对应的环境变量 `APLIOT_IMAP_<大写来源ID>_HOST`、`_USER`、`_PASSWORD` 与显式文件夹，首次绑定从新邮件开始读取，由服务管理器或凭证管理器注入配置。
- **Webhook / 桥接输入（钉钉 / 微信桥接 / OKR 等）**：向创建来源时展示的 `/in/<来源ID>` 发送 `application/json`（携带独立 Bearer 令牌），字段包含 `scope`、`message_id`、`body`，可选 `title` 或同线等待任务的 `task`。
- **飞书私密摘要通知**：默认关闭；配置 `APLIOT_NOTIFY_FEISHU_CHAT` 为明确授权的接收会话后启用，`APLIOT_DIGEST_HOUR` 选择本机小时，`APLIOT_MOBILE_URL` 可指定私网 HTTPS 入口。摘要仅含统计计数。

### 4.2 多模型与 CLI 执行路径

- **Codex**：支持两条路径。当环境注入 `DEEPSEEK_API_KEY`（且未设置 `APLIOT_CODEX_PROVIDER=openai`）时，Veeco 在进程内按需启动带一次性令牌的回环 Responses→Chat 桥接，让 `codex` CLI 与对话 Agent Core 使用 `deepseek-chat` / `deepseek-reasoner`（可用 `APLIOT_DEEPSEEK_MODEL`、`APLIOT_CODEX_MODEL` 或 `APLIOT_AGENT_MODE` 调整，`DEEPSEEK_API_KEY` 不落盘）；未配置 DeepSeek Key 时 `codex` 沿用本机 ChatGPT 登录。
- **Antigravity / Claude Code / Gemini CLI / 自定义 CLI**：工作台自动扫描本机已安装的 CLI 与可用模型，并支持在设置页或会话工具栏就地切换模型与思考深度。
- **Grok Bot**：可接每条组织线的云端例程，或用 `APLIOT_GROKBOT_ADAPTER` 指定受信本机可执行适配器（stdin/stdout）。云端模式通过 `APLIOT_GROK_ROUTINES` 指向权限受限的 JSON 文件：

```json
{"personal":{"url":"https://example.invalid/routine","key_env":"KEY_ENV","callback_base":"https://work.example.invalid"}}
```

例程收到 `return_to` 和单阶段 `return_bearer`，以 JSON 回 POST 至该地址；必须返回 `output`，验收阶段还需布尔 `pass`。

### 4.3 本地交付目录与项目适配器（`app.py target`）

在电脑上注册已授权的交付目录或可执行项目适配器（目录须已存在）：

```sh
python3 app.py target --line personal --name 内部交付 --kind folder --path /absolute/delivery-directory
python3 app.py target --line personal --name 项目预发布 --kind project --path /absolute/trusted-adapter
```

- `folder` 目标：按任务 ID 原子写入单个文本文件，随后回读比对 SHA-256。
- `hook` 目标：接收 `verify` 和 `publish` 操作。
- `project` 目标：额外接收 `context`、`build` 和 `test` 操作。适配器以单个操作名为参数、JSON 为 stdin/stdout；`context` 仅返回项目授权材料，`build` 在隔离工作区返回 `revision` 与 `artifact`，`test` 返回布尔 `pass` 与 `evidence`，`verify` 返回 `state=absent` 或 `state=delivered`（含 `hash` 与 `receipt`），`publish` 以任务 ID 作为幂等键并返回 JSON 对象。目标专属环境变量前缀为 `APLIOT_TARGET_<大写目标ID>_`。

---

## 五、知识源同步与飞书群周报采集

### 5.1 组织线知识源

从「知识库 → 添加知识源」选择组织线，再选择本地 Markdown/文本、飞书文档、钉钉在线文档或外部网页：

- 一条组织线可混合绑定只读规范和可追加经验本；默认约每两分钟同步一次，后台用来源 ID 和内容哈希记录各阶段读取版本；当前单文档上限 256 KiB。
- 本地路径默认位于 `.runtime/knowledge/<组织线 ID>/<文件名>`（可用 `APLIOT_KNOWLEDGE_ROOT` 替换基础目录）。
- 打开回写即允许同线已验证经验按经验 ID 对账追加到目标文档；飞书文档使用 `lark-cli docs`，钉钉使用支持 `doc read/update` 的 `dws`。

### 5.2 飞书群自动准备周报

在「接入与设置 → IM 管理 → 绑定周报群」填写完整群名或会话 ID、所属组织线和时区（仅在精确群名唯一匹配时绑定，之后按 ID 读取）：

- 首次从绑定前 24 小时与本周一零点中较晚的时间开始，之后约每五分钟重读授权时间段，按消息 ID 去重并处理撤回与编辑，所有分页完整后提交快照。
- 预览列出文本及富文本并单独显示跳过数，不自动下载附件；空周不创建任务。
- 需由本人在桌面或手机「我的待办 → 待确认」核对新增差异后点击「确认并派工」才提交执行。该通道仅采集指定群，不会自动向群内发送报告。

---

## 六、备份、吊销与自动化验收

- **吊销凭证**：运行 `python3 app.py revoke` 可立即使所有已配对设备会话和未使用的配对码失效。
- **备份与恢复**：使用 SQLite 在线备份 API，或在停止所有进程后备份整个 `.runtime/` 目录（生产目标及外部账号配置单独备份）。文件级回滚前须核对外部系统已生效的发布记录，防止重复执行。
- **自动化验收**：
  - 单元测试：`PYTHONPATH=. python3 -m unittest discover -s tests -v`
  - 富文本与渲染单测：`node --test tests/weekly_preview.test.cjs`
  - 双端 Playwright UI 回归：`PYTHONPATH=. python3 tests/ui_smoke.py`
  - 端到端合成冒烟：`python3 -m tests.live_smoke antigravity` / `python3 -m tests.mobile_live`（会调用本机已登录 Agent 额度并使用临时数据库）
- **延伸文档**：[产品与技术设计](../产品与技术设计.md) · [产品亮点与对外叙事母本](产品亮点与对外叙事母本.md) · [产品工程记录](产品工程记录.md) · [双向学习设计](双向学习.md)
