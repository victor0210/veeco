# Veeco 工作台

Veeco 帮助团队里的每个人搭建自己的 AI 工作台。你可以按岗位选择 IM、知识源、Agent 和验收标准，在一套工作台里管理自己的多条组织线。新任务由你确认后派工。真实任务和会话存于本机 .runtime，首次启动只有一个空的个人工作空间。当前交付为商业产品的内部试用版本。

## 在 Mac 上打开

在运行服务的 Mac 上直接访问 http://127.0.0.1:8765 即可进入。首次打开会核实连接属于当前 macOS 用户的本机浏览器，并建立桌面会话；直接网址不需要设备码。服务尚未启动时双击「打开电脑工作台.command」，即可启动服务并打开 Safari。本机浏览器身份无法核实时，启动器提供本地一次性登录入口。

## 手机配对

在 Mac 上双击「连接工作台.command」。启动器检查本机服务并生成 15 分钟有效的一次性配对页面。电脑可打开 http://127.0.0.1:8765 输入配对码，手机在同一 Wi-Fi 打开配对页面所列的 HTTPS 地址并输入配对码。已配对终端可在「接入」生成另一个设备的独立配对码、断开指定终端。初次 LAN 连接使用本机自签的终端证书，首次信任时对照服务输出的 SHA-256 指纹，设备需要支持此类证书。外出时，已配置 Tailscale 的启动器优先生成私网 HTTPS 配对页。

运行时使用 Python 3.11+ 标准库，LAN 启动器另需带 -addext 的 OpenSSL。仅本机或服务器运行可使用以下命令。

```sh
python3 app.py serve
python3 app.py pair
```

两条命令分别在服务终端和配对终端运行。单独启动执行进程时使用 serve --no-worker 与 worker，共用同机数据目录；该模式的来源轮询和云端例程由带后台循环的 serve 或 mobile 启动。跨机器控制端与执行节点的 RPC 属后续扩展。切勿在多个主机间同步运行中的 SQLite 文件。

## 外出使用手机

Mac 运行 Apliot 专用的用户态 Tailscale 节点；登录用户的两个 LaunchAgent 分别维持 VPN 和手机入口。手机连接自己的 Tailscale 后，可以用蜂窝数据访问同一地址。首次启用运行 `python3 remote_access.py login` 并完成官方设备授权；如果 Tailscale 要求开启 HTTPS，请通过官方控制台启用。手机入口只向节点所有者账号下的设备提供工作台，仍要求独立的 Apliot 配对会话。私网代理验证 Serve 提供的所有者身份头，仅监听回环地址；外部来源写入和云端回调路径未挂载。该部署使用 Serve，不启用 Funnel，不广告子网或出口节点。Mac 需开机、联网且已登录系统；持续睡眠会中断访问。

- 已完成私网登录后双击「连接工作台.command」，或运行 `python3 remote_access.py pair` 生成 15 分钟配对页。手机首次在配对页所列的 ts.net 地址输入配对码，之后沿用已配对设备会话。没有可用 VPN 时启动器仍可提供 LAN 地址。
- 查看节点状态用 `python3 remote_access.py status`。后台入口日志位于当前用户 Library/Application Support/Apliot/Tailscale/phone.log。已有登录态与节点密钥仅由 Tailscale 存储，勿加入仓库。
- 撤销一台手机时，在 Apliot「接入」断开该设备，再按需要在 Tailscale 管理台移除手机。关闭整个专用私网服务可在当前用户下执行下列命令。停用后可通过两个 install 命令重新安装并启动。

```sh
launchctl bootout "gui/$(id -u)/local.apliot.phone"
launchctl bootout "gui/$(id -u)/local.apliot.tailscaled"
```

上述命令停止当前登录会话服务。需要跨登录保持停用时，使用 launchctl disable 对应标签；恢复时先使用 launchctl enable。手机端到端合成测试入口为 `python3 -m tests.mobile_live`，会调用现有 Antigravity 登录。测试使用临时数据库和桌面浏览器的手机设备配置，物理蜂窝网络另行验证。网络机制参考 [Tailscale Serve](https://tailscale.com/docs/features/tailscale-serve)。

## 从手机或电脑以对话完成第一项工作

打开工作台默认进入 **Agent 工作台**（保留 Style D 冷静 B2B 视觉规范）。你可以直接在底部输入框发送自然语言需求（例如「把这条客户反馈整理成归档候选：导出超时需核对日志」或「梳理本周待确认事项」），Agent 会通过受组织线隔离的只读 / 起草 MCP 工具创建或调出**内联决策卡**；仍须由你本人点击卡片上的 **「确认并派工 →」** 或 **「确认生成周报」** 才会正式派工。对话中回复「同意 / 确认」不会跳过按钮确认。

- 如已有更新的前端或服务版本未加载，先重启本机服务后再打开 `http://127.0.0.1:8765`（或双击「打开电脑工作台.command」）：

```sh
python3 app.py serve
```

- 如需用表单填写或管理任务队列，可点击对话页右上角「＋ 表单交办」「我的任务」，或在侧栏点「我的任务」/手机底部「任务」切换四步视图。
- 原文归档通过本机逐字校验，无需模型。文稿与调研流程调用所选 Agent；引用的准确性仍取决于该 Agent 可核验的来源。
- 研发交付默认提供可阅读的方案和代码文本。选择注册的 project 目标才接入真实代码、构建、测试及发布流程。
- 「知识」保存组织线内经验、反馈、近 30 天交付与返工统计、可选的预判复盘。自动调度按组织线内的阶段结果选人。指定执行者优先。可分别关闭学习和通用技术方法共享。

## 我的流程

在「工作台 → 我的流程 → 新建流程」填写一项重复工作的固定要求、验收条件和执行者。也可以从已交付任务的详情选择「保存为我的流程」，核对预填的验收条件并写下通用要求。原文归档始终逐字保存本次材料。

新建流程点击「保存并使用」即进入第一次填材料。下次在工作台直接点最近的流程，填本次材料后点「确认并录入」。任务名称默认按使用次数编号。如需修改交付目标或稍后核对，可点「加入待确认」。本人确认之前，执行节点领不到这项工作。流程固定在创建时的组织线；复用时默认交付到本工作台，其他交付目标可在候选中重新选择。编辑或归档流程只影响之后的使用，已经生成的候选和历史任务保留各自的范围。

## 接入与发布

飞书指定会话轮询绑定 oc_ 会话 ID，使用本机已授权的 lark-cli。IMAP 使用来源 ID 对应的环境变量 APLIOT_IMAP_<大写来源ID>_HOST、_USER、_PASSWORD 和显式文件夹，首次绑定从新邮件开始读取。用服务管理器的私有环境或凭证管理器注入配置。指定聊天的微信、OKR 和其他输入可以由已有上游发送至创建来源时显示的 /in/<来源ID>。请求用独立 Bearer 令牌、application/json，字段含 scope、message_id、body，可选 title 或同线等待任务的 task。微信原生桌面连续读取尚待接入。无上游时可从手机手动交办。

Codex 同时支持两条配置路径：当环境注入 `DEEPSEEK_API_KEY`（且未设置 `APLIOT_CODEX_PROVIDER=openai`）时，Apliot 在进程内按需启动带一次性令牌的回环 Responses→Chat 桥接，让 `codex` CLI 与对话 Agent Core 使用 `deepseek-chat` / `deepseek-reasoner`（可用 `APLIOT_DEEPSEEK_MODEL`、`APLIOT_CODEX_MODEL` 或 `APLIOT_AGENT_MODE` 调整，`DEEPSEEK_API_KEY` 不落盘）；未配置 DeepSeek Key 时 `codex` 阶段执行沿用 ChatGPT 登录。Antigravity 使用 agy。Grok Bot 可接每条组织线的云端例程，或用 APLIOT_GROKBOT_ADAPTER 指定受信的本地可执行适配器（文本 stdin/stdout）。云端模式用 APLIOT_GROK_ROUTINES 指向权限受限的 JSON 文件，结构如下。变量 KEY_ENV 的值仅由操作者环境提供。

```json
{"personal":{"url":"https://example.invalid/routine","key_env":"KEY_ENV","callback_base":"https://work.example.invalid"}}
```

例程收到 return_to 和单阶段 return_bearer，以 JSON 回 POST 到该地址。必须返回 output；验收阶段还需布尔 pass。服务以最终回执判断阶段结果。云端需要可达的 HTTPS 回调地址。真实项目的本机构建与测试使用本机适配器。参考 [Grok Bot 官方例程说明](https://docs.x.ai/grok-bot/skills-routines-and-automations)。

在电脑上注册已授权的交付目录或可执行项目适配器。手机候选卡会显示所选目标。目录需已存在。

```sh
python3 app.py target --line personal --name 内部交付 --kind folder --path /absolute/delivery-directory
python3 app.py target --line personal --name 项目预发布 --kind project --path /absolute/trusted-adapter
```

folder 按任务 ID 原子写入单个文本文件，随后回读比对 SHA-256。hook 目标接收 verify 和 publish。project 额外接收 context、build 和 test。适配器以单个操作名为参数、JSON 为 stdin/stdout。context 只返回该项目授权的材料。build 在适配器自己的隔离工作区执行，返回 revision、artifact。test 返回布尔 pass 及 evidence；真实测试通过后，再由验收 Agent 按业务标准核对。verify 返回 state=absent 或 state=delivered，并在成功时返回 hash 与 receipt。publish 以任务 ID 作为幂等键，返回 JSON 对象。发布结果未知时仅再次核对。项目适配器负责其平台的凭证隔离、原子发布及回滚策略；任务 ID、阶段和 lease 可用于暂存产物，注意隔离过期执行。目标专属环境变量前缀为 APLIOT_TARGET_<大写目标ID>_。

飞书私密摘要默认为关闭；配置 APLIOT_NOTIFY_FEISHU_CHAT 为明确授权的接收会话后启用，APLIOT_DIGEST_HOUR 选择本机小时，APLIOT_MOBILE_URL 可指定私网 HTTPS 入口。消息仅含计数。首次使用前应核实接收目标。

## 运维与验收

- 使用 python3 -m unittest discover -s tests -v 验证业务不变量。手机与桌面交互验证使用 python3 -m tests.ui_smoke，需要 Playwright 和 Chrome。真实合成任务验证可运行 python3 -m tests.live_smoke antigravity，会使用已登录服务的额度和临时数据库。
- 使用 python3 app.py revoke 使所有设备和未使用的配对码失效。基础 LAN 启动器默认同机运行；本文的私网部署另使用登录启动项。Mac 重启后可用启动器恢复，或由部署方配置常驻服务。
- 备份应使用 SQLite 在线备份 API，或停止所有进程后备份整个私有运行目录。生产目标及账号配置需单独备份。文件级回滚前应核对外部已经生效的发布，避免以旧本地记录重复执行。
- [产品与技术设计](产品与技术设计.md) · [商业产品记录与交付证据](docs/产品工程记录.md) · [双向学习设计](docs/双向学习.md)

## 为自己的工作台配置知识源

从「知识 → 添加知识源」选择组织线，再选择本地 Markdown/文本、飞书文档或钉钉在线文字文档。一条组织线可绑定多个源，可混合只读规范和可追加的团队经验本。网页支持启停、调整回写权限、立即同步和解除绑定；移除绑定保留原文件。默认约每两分钟同步一次，后台用来源 ID 和内容哈希记录每个阶段读取的版本。上下文长度有限，长文摘取开头和结尾；当前单文档上限 256 KiB。

本地路径为 `.runtime/knowledge/<组织线 ID>/<文件名>`；可设置 `APLIOT_KNOWLEDGE_ROOT` 替换基础目录。只读文件须先存在，允许回写的本地文件可在同步时创建。飞书使用当前部署专用账号的 lark-cli docs，钉钉使用支持 doc read/update 的 dws。使用本工作台所有者获授权的平台身份访问指定文档；CLI 缺失或权限不足会在知识源卡片显示。当前按个人独立部署和配对。多人分别部署时，各自使用独立凭证、运行目录与受隔离的系统身份。

打开回写即允许今后同线任务的经验追加到该文档，文档读者能看到这部分内容。写入以经验 ID 对账，回执丢失后先回读。多个源分别同步，失败只影响对应文档。飞书聊天从「接入 → IM 管理」绑定；绑定会话与绑定飞书文档是两项独立操作。

### 飞书群自动准备周报

在「接入 → IM 管理 → 绑定周报群」填写完整群名或会话 ID、所属组织线和时区。只在精确群名唯一匹配时绑定，之后按 ID 读取。工作台复用同线的「每周客户问题汇总」流程，没有该流程时创建一份可编辑的流程配置。已有的逐消息输入通道与周报采集分别配置。

首次从绑定前 24 小时和本周一零点中较晚的时间开始。之后约每五分钟重读该群本周已授权时间段，按消息 ID 去重、处理撤回与编辑，完成所有分页才提交快照。预览列出文本及富文本，单独显示跳过的消息数，不下载附件。材料超过单任务容量、分页不完整或权限异常时在来源卡显示原因。空周不创建任务。

从手机「今天 → 待我确认」核对群摘录，可展开全部材料和本次会话观察到的更新差异，点「确认并派工」后才提交给执行 Agent。本周新消息会更新待确认版本；已确认的报告保留原始材料，后续变化产生新的待确认版本。该通道仅收集本群，不包含跨群 @我 或其他人的私聊，不会向群内发送报告。
