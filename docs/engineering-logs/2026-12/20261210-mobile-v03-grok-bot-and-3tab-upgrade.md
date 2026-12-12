# 2026-12-10 · 移动端 v0.3 三端整体升级：3-Tab 看板主导航与 Grok 风格无左栏全屏 Bot

## 背景与问题

桌面端完成单栏合并与两级快捷设置重构后，对移动端（`390×844` 响应式 Web / 扫码工作台，以及 `ios/VeecoMobile`、`android/VeecoMobile` 原生客户端）开展全页面体验体检，检出 4 项结构性缺陷：

1. **窄屏硬搬桌面左栏挤压画布**：移动端 Web `botView()` 原先在 `<= 768px` 常驻渲染 `54px` `.bot-group-rail`（占屏宽 14%，且激活竖条贴边裁切），叠加输入胶囊内常驻的模型长文本芯片，导致 `#agentInput` 可用宽度仅剩 `111px`。
2. **多重导航壳层叠床架屋**：`page='bot'` 同时堆叠左栏、实心分割线顶栏、输入胶囊与底部 4-Tab 栏（且底栏未识别 `'bot'` 路由误高亮「终端」）。
3. **新旧导航与桌面 `v0.3` 能力脱节**：旧版 4-Tab 仍跳往已淘汰的单线程 `agent` 页，且移动端任务列表缺少 `v0.3` 新增的「目标与里程碑树」、多 Bot 群组切换以及收归设置后的「上下文与知识库」快捷设置入口。
4. **移动子页面局部重复**：`定时任务` 窄屏同时展示顶栏与列表头两个「新建定时任务」按钮。

## 关键取舍与三端同步实现

- **主框架统一升级为「方案 A：精炼 3-Tab（`看板 / Bot / 工作台`）+ 点击全屏 Grok Bot」**：
  - **看板 Tab（默认首屏）**：四段式整合 `待拍板`（置顶速决卡）、`推进中`、`新交付`（就地一键验收与产物角标）与 `目标树`（里程碑进度条与风险态），无需再把待拍板与交付拆为两个割裂 Tab。
  - **Bot 全屏沉浸态（自动收起底栏 + 零左栏）**：三端切入 `Bot` 时均自动隐藏底部 Tab 栏并彻底移除左侧 `54px` 竖栏；采用 Grok 风格三点悬浮毛玻璃顶栏——左上 `<` 圆钮一键退回 `看板`，**居中圆形灵动头像 + 叠层短名铭牌（`Vixi ▾`）点击唤出底部多 Bot 切换与新建面板（Bottom Sheet）**，右上 `•••` 聚合新会话、关联事项与规则配置。
  - **Grok 卡片消息流与宽敞提问胶囊**：移动端去掉每条回复上方重复的头像/名称头栏，改为按 10 分钟间隔聚合的居中浅灰时间轴 + 通栏圆角灰底消息卡（亮色 `#F4F4F6` / 暗色 `#1A1A1F`，等宽内嵌 A2UI 卡片）；执行引擎与推理档位收进胶囊左侧圆形 `+` 菜单（与拍照/文件上传聚合），Web `390px` 下 `#agentInput` 可用宽度由 `111px` 提升至 `264px`。
  - **工作台 Tab 与内嵌快捷设置**：整合 Mac 终端双通道状态、远程接管、高频模块（定时任务、团队与飞书、产物文件库、Skills）与 Codex 风格快捷设置卡（浅/暗色分段就地切换、近 30 天 Token 用量、上下文与知识库直达、版本与全部设置）。
- **三端接口零破坏对齐**：Web（`static/`）、iOS（SwiftUI `ios/VeecoMobile`）与 Android（Jetpack Compose `android/VeecoMobile`）统一对接 `/api/state`、`/api/bot/group`、`/api/bot/thread`、`/api/bot/group/members/<id>/thread` 与 `/api/agent/chat`（`page_context="bot"`），对旧版服务端保持容错降级。

## 验证依据

- **移动端 Web 与全量 CI**：`PYTHONPATH=. python3 tests/verify_mobile_redesign_ui.py`、`PYTHONPATH=. python3 tests/verify_unified_rail_and_settings_menu_ui.py` 与 `bash scripts/verify.sh --ci` 全绿通过（`390×844` 亮/暗双主题零横向溢出、零裸 `<select>`、零内联样式）。
- **原生 iOS 与 Android 编译构建**：`Xcode 26.6` `iphonesimulator` Debug 构建（`VeecoMobile.xcodeproj`）与 `OpenJDK 21` + Android SDK `./gradlew -p android/VeecoMobile assembleDebug` 均真实编译通过。
