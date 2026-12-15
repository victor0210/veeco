[English](README.md) · **简体中文**

# Veeco

[![CI](https://github.com/victor0210/veeco/actions/workflows/ci.yml/badge.svg)](https://github.com/victor0210/veeco/actions/workflows/ci.yml)
[![GitHub Release](https://img.shields.io/github/v/release/victor0210/veeco?display_name=tag)](https://github.com/victor0210/veeco/releases/latest)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

**Veeco 是一款 AI 任务工作台，帮你管好日常任务，持续推进目标。**

小事直接交办，大目标拆成可验收的任务。Veeco 跟踪进度，在需要你做决定或检查结果时提醒你。

## 核心理念

**用最少的操作，做最多的事。**

- **操作从简。** 能一句话交代的事，就不用逐项填表。中途改个要求，助手接着原任务做，不用重讲背景。
- **进度清楚。** 哪件事在跑、卡在哪里、结果放在哪，回到任务就能查。
- **按需调度。** 简单问题直接答。一个 Agent 能做好的事就交给它，只有并行能明显省时或独立复核能降低风险时，才让多个 Agent 协作。
- **本地优先。** 任务记录和工作文件默认保存在你的电脑上，也能用手机跟进。

[核心功能](#核心功能) · [模型路由](#模型智能路由) · [页面批注](#浏览器与页面批注) · [多端互联](#手机与电脑互联) · [桌宠与提醒](#桌宠陪伴与灵动岛提醒) · [团队协作](#团队工作规划与协作)

[下载 macOS / Linux 桌面版](https://github.com/victor0210/veeco/releases/latest) · [从源码启动](#从源码启动) · [更新日志](CHANGELOG.md)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/workbench-dark.png">
  <img alt="正在给松叶书店写邀请函，右侧仍可看到山海图鉴的后台进度、待确认的录音任务和未读交付。" src="docs/assets/workbench-light.png" width="100%">
</picture>

<sub>开发版工作台，项目、对话和进度均为虚构示例。查看[浅色](docs/assets/workbench-light.png)或[深色](docs/assets/workbench-dark.png)大图。</sub>

## 核心功能

| 功能 | 你可以做什么 |
| --- | --- |
| 桌面与移动端 | 在 macOS、Linux 或浏览器里交办任务，用手机网页（PWA）、iOS 或 Android 查看进度、答复问题、审阅交付。 |
| 多端互联 | 电脑之间双向配对，一部手机切换多台电脑，集中查看其他电脑上等你拍板的事。 |
| 多助手与项目 | 让主助手统筹多个项目，给专属助手绑定项目目录、知识库、工作习惯和工具。 |
| 模型智能路由 | 接入本机 CLI、本地模型和云端 API。按任务难度和执行阶段自动选模型，也可以手动指定。 |
| 任务与专项 | 在对话中追问、插话或排队补充要求。复杂目标可以拆成里程碑和相互依赖的子任务，逐项验收。 |
| 浏览器与代码 | 在内置浏览器里点选元素或框选区域，批注修改要求。代码任务可用 Git worktree 隔离改动，交付后查看文件差异。 |
| 工作流与自动化 | 用 Skills 和工作流复用常见步骤，安排定时任务，接入飞书、邮件和 Webhook。 |
| 团队协作 | 在共享项目里向同事提问、委派任务、验收成果。按职责分工，通过 Veeco 或飞书跟进。 |
| 用量与成本 | 按项目和模型查看 Token 用量、费用与变化趋势，统计范围取决于引擎回传的数据。 |

### 模型智能路由

“这件事属于哪个项目”和“该用哪个模型做”分开判断。同一个项目里，问一句进度、设计方案和检查代码，可以交给不同的模型。

- **聊天与识别意图。** 开启轻量优先后，支持的通道会先用轻量模型理解请求。能直接回答的就地回复，需要执行的带着目标、项目和限制交给任务模型。
- **带图提问。** 以 Antigravity 为例，轻量模型能看图就直接读图。明确不支持图片时才切换到兼容模型，保留原图。
- **规划、执行与复核。** 自动模式会结合任务类型、复杂度、可用引擎和速度或质量偏好来分配。你也可以为各阶段指定模型和备选执行器。

例如，输入框选了 **Neon 高**，前面可以由 **Hydrogen Low** 识别意图。接下来任务仍按你选的 Neon 高执行，聊天用的轻量设置不会把执行档位一起调低。

## 更懂你的助手，跨项目调度

你在给植物图鉴做缩略图，突然想起周末的读书会还缺一封邀请函。对话可以这样继续。

> **你**　图鉴的照片处理到哪儿了？<br>
> **Lumi**　山海图鉴已完成 168 / 240 张缩略图，剩下 72 张还在后台处理。

> **你**　帮松叶书店写一封周末读书会邀请函，主题是城市里的自然观察。<br>
> **你**　开头换成一个问题，再提醒大家带一本笔记本。

- **问进度，找到原任务。** 助手结合当前这句话、项目资料和已有任务判断你在问哪件事。中间聊过别的话题，也能回头接着做。
- **临时插入新项目，切到对应的工作区。** 邀请函交给松叶书店，沿用书店的资料和写作要求。图鉴任务留在原项目，进度仍然可见。
- **中途改主意，只改你说的部分。** “开头换成一个问题”会接着修改原稿。读书会主题、原有约束和前面确认过的事项都保留。

## 任务有人盯，重要的事及时提醒

| 你关心的事 | 在 Veeco 里怎么看 |
| --- | --- |
| 哪些事在等我？ | 待拍板、执行受阻和浏览器接管会有提示。点开对应任务，就能回答问题、确认方案或接管登录。 |
| 它真的还在跑吗？ | 可置顶重要任务。后台作业上报的进度和最近心跳挂在原任务下面，停止上报或运行失败时有单独提示。 |
| 离开电脑后，哪些事做完了？ | 新交付带未读标记。打开任务即可查看结果、产出文件或代码改动，配对手机也能跟进。 |
| 一个大目标还有哪些事没做？ | 用 `/goal` 生成里程碑和验收标准，确认方案后按阶段推进，在专项里查看子任务与依赖。 |

**什么时候自动开始？** 自动模式下，项目、动作和范围明确的委托可以直接启动。需要补充信息或单独审批时，任务会暂停等你答复。也可以设置为每项任务都先确认。

### 如何跟进一支预告片的多语言交付

> `/goal` 周五前交付读书会预告片的英语版和日语版。两版都要有字幕和配音，书名和人名要逐一核对。

在 Veeco 里先确认书名和人名的译法，再为每种语言分别建一个制作任务。制作时可以用 [VMEG 的 AI 视频翻译](https://www.vmeg.ai/tools/video-translator/) 和 [AI 配音](https://www.vmeg.ai/tools/ai-dubbing/) 工具。回到 Veeco，按语言记录验收结果。即使英语版已经通过，也能一眼看出日语版还在等谁校对。

## 浏览器与页面批注

想改页面上的某个按钮，直接点给 Agent 看。比如松叶书店的活动页有两处要调整，可以一次标完。

![虚构的书店活动页。第一处框选时间和地点，第二处选中报名按钮并写下批注。](docs/assets/browser-annotate.png)

1. **打开网页。** 在工作台右侧的内置浏览器打开目标网址或本地预览页。需要登录时，可以接管隔离浏览器，登录后交还给 Agent。要复用日常浏览器的登录状态，可通过[浏览器扩展](extensions/veeco-tab-bridge/)授权访问指定页面。
2. **圈出要改的地方。** 开启「批注页面元素与区域」。拖拽框选时间和地点，写下“缩小行距”。再单击报名按钮，写下“改成『预留座位』，保留颜色”。按住 `Space` 可以临时操作网页，松开后继续批注。
3. **交给 Agent 调整。** 选「带入对话」先核对、补充要求，或点「发送」直接提交。Veeco 会把编号、批注、元素定位信息和区域范围一起交给 Agent。项目有可编辑的源码时，可以让它修改代码，再刷新预览核对效果。

## 手机与电脑互联

在台式机上启动任务，回家后用笔记本打开同一条任务，路上用手机回答提问。任务继续在原电脑执行，切换设备不会把项目文件搬走。原电脑需要保持运行并可连接。

<table>
  <tr>
    <td width="34%" align="center"><a href="docs/assets/mobile-board.png"><img src="docs/assets/mobile-board.png" width="250" alt="手机看板汇总其他电脑待拍板事项、近期交付和本机任务"></a></td>
    <td width="66%" valign="top">
      <strong>手机看板</strong><br>
      在「其他电脑待拍板」里点开问题，直接切到对应电脑。用移动网页即可体验，仓库也提供 <a href="ios/VeecoMobile/">iOS</a> 和 <a href="android/VeecoMobile/">Android</a> 客户端源码。<br><br>
      <img src="docs/assets/mobile-hosts.png" width="350" alt="手机可切换三台电脑，录音室有一项待处理"><br><br>
      <strong>两台电脑双向互联</strong><br>
      在「设备与安全」里生成本人设备配对码。另一台选择「连接其他电脑」，勾选双向互配。两边都能查看对方的任务、派发工作和确认方案。
    </td>
  </tr>
</table>

首次连接手机，在电脑端「设备与安全」选择「连接手机与配对」，按提示扫码。外出可用 Tailscale 私网直连，或部署[自建中继](relay/README.md)。中继支持任务互动，不传输实时屏幕和浏览器画面。详见[连接指南](docs/OPERATIONS.zh-CN.md)。

## 桌宠陪伴与灵动岛提醒

<img src="static/icons/bot-avatars/closeup-redpanda-motion.webp" width="48" alt="小熊猫"> <img src="static/icons/bot-avatars/closeup-sprout-motion.webp" width="48" alt="小芽"> <img src="static/icons/bot-avatars/closeup-teapot-motion.webp" width="48" alt="茶壶"> <img src="static/icons/bot-avatars/closeup-radio-motion.webp" width="48" alt="收音机">

给不同助手挑一个会眨眼、会歪头的头像。切换项目时，看一眼就知道正在和谁说话。

- **工作台内**，顶部灵动岛显示运行、待处理和新交付数量。错过了短暂提示，未读标记还在。
- **macOS** 上，小桌宠待在屏幕顶部。悬停看进度，点击直达任务。在「外观与界面」开启自动展开，遇到方案待批、需要答复、执行受阻或新交付时，它会探出来提醒你。
- **支持灵动岛的 iPhone** 可通过实时活动查看任务状态，点按返回对应任务。

<p align="center"><img src="docs/assets/desktop-island.png" width="384" alt="macOS 桌宠展开，优先显示待审批方案、新交付和运行中的任务"></p>

<sub>以上手机与桌宠界面均使用模拟数据。</sub>

## 团队工作规划与协作

**从一个共享目标开始。** 比如要办一场读书会，可以把「确认场地」委派给同事，让「完成邀请函」等场地验收通过后再继续。负责人能从目标树看到谁在跟进、哪些环节还在等结果。

**当前可用**　团队可以通过[自托管 Org Hub](org-hub/README.md)管理成员和共享工作线，按职责向同事提问、委派任务。同事确认接单后在自己的电脑上执行，交付时回传脱敏摘要。接入飞书后，也能通过卡片跟进委派。给同事配对时可只开放选定项目，个人工作和宿主设置保持隔离。

**后续规划**　把里程碑、决策和交付汇成团队进展时间线，让成员在审核共享范围后复用团队知识、Skills 和工作流模板。详见[团队协作设计](docs/v0.3.0-团队流程与消息渠道详细设计.md)。

## 快速上手

### 下载桌面版

从 [GitHub Releases](https://github.com/victor0210/veeco/releases/latest) 选择安装包。Apple 芯片的 Mac 选 `arm64.dmg`，Intel Mac 选 `x64.dmg`。x86-64 Linux 可用 AppImage 或 Debian 软件包。各版本实际包含的功能以[发布说明](https://github.com/victor0210/veeco/releases)为准。

### 从源码启动

Web 工作台使用 Python 3.11+ 和 SQLite，无需单独搭建数据库或构建前端。

```sh
git clone https://github.com/victor0210/veeco.git
cd veeco
python3 app.py serve
```

打开 [本机工作台](http://127.0.0.1:8765)。如果页面提示配对，在同一目录另开终端运行 `python3 app.py pair`。打开终端提示的文件，在 15 分钟内点击一次性链接。

### 试试第一个任务

1. **接入模型。** 选择已安装并登录的 Claude Code、Codex、Antigravity 或 Gemini CLI。也可以配置模型 API，或连接 Ollama、LM Studio、oMLX 等本地服务。
2. **绑定项目。** 选一个放有示例资料的文件夹，为项目配置工作说明、知识来源和默认模型。
3. **交办并追问。** 试着说“读一下这个目录的活动笔记，写一封五行以内的邀请函，标出缺失信息，先不要发送。”打开任务卡看初稿，再补一句“把开头缩短到一句话”。

源码版默认将数据库和工作文件保存在本机 `.runtime/`。使用云端模型或外部集成时，请求所需的数据会发往相应服务。处理敏感资料前，请核对模型和已启用的集成。

## 继续了解

- [桌面端](desktop/electron/) · [iOS](ios/VeecoMobile/) · [Android](android/VeecoMobile/) · [浏览器标签页扩展](extensions/veeco-tab-bridge/)
- [手机配对、远程访问和外部集成](docs/OPERATIONS.zh-CN.md) · [自建中继](relay/README.md) · [安全说明](SECURITY.md)
- [后端](workbench/) · [Web 界面](static/) · [产品与技术设计](产品与技术设计.md) · [贡献指南](CONTRIBUTING.md) · [MIT 许可](LICENSE)

参与开发时，先运行一次 `bash scripts/setup-dev.sh`，再用 `bash scripts/verify.sh --ci` 执行仓库检查。
