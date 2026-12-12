# 2026-12-10 · 合并左侧全局单栏与 Codex 风格两级快捷设置菜单

- **适用版本 / 分支**：`v0.1.2` · `feat/veeco-v0.3.0`
- **涉及模块**：`static/index.html`、`static/bot.js`、`static/views.js`、`static/app.js`、`static/app.css`、`static/app_update.js`、`static/app_update.css`、`static/browser_live.js`、`static/team.js`、`workbench/agent_core.py`、`tests/verify_unified_rail_and_settings_menu_ui.py`

## 关键取舍

| 取舍 | 原因与影响 |
| --- | --- |
| 将旧一栏（`.sb-rail` + `.sb-pane`）与 Bot 二栏（`.bot-group-rail`）合并为 `#sidebar` 全局唯一 `64px` 单栏 | 老任务会话树已由 Bot 右侧任务看板（`#botTaskPanel`）替代，团队配置已由右下角「团队与飞书」承接。提级为全局单栏后消除双窄栏（`118px -> 64px`），且在 `定时任务` / `团队与飞书` / `任务详情` 子页之间切换时左栏零跳动常驻，点击任意 Bot 头像或按 `⌘1..9` 即可立即回到对应 Bot，`⌘B` 一键沉浸折叠为 `0px`。 |
| 定时任务采用「左栏底部轻图标 + Bot 对话直管」双入口 | 合并单栏底部保留克制的定时任务图标（有运行中任务时展示状态微点），便于一键巡检与暂停/编辑；同时在 `static/app.js` 与 `workbench/agent_core.py` 打通 Bot 对话快速路由，支持自然语言查看现有定时任务与生成周期创建确认卡。 |
| 上下文管理（知识库）统一收拢至设置分组 `set-sec-knowledge` | 移除左侧独立知识库图标，在 `#settingsModalRoot` 与移动端设置页新增「上下文与知识库」分组，并在一级快捷设置菜单提供直达入口；历史 `page='knowledge'` 及 `⌘K` 跳转平滑映射至该设置分组。 |
| 设置升级为 Codex 风格两级交互（一级 `#apSettingsQuickMenu` + 二级 `#settingsModalRoot`） | 移除外层常驻的灵动岛桌宠开关、主题切换与手机连接散落图标；点击左下角齿轮先打开贴底对齐的一级快捷菜单（含服务状态、30 天 Token 用量与就绪引擎概览、就地不关菜单的灵动岛开关与浅/暗色分段切换、上下文与知识库与手机配对入口、带右侧 `What's new` 二级浮层的版本与更新信息，以及 `全部设置… ⌘,`；全局搜索与跳转统一收口至顶栏放大镜与 `⌘K`，不在设置菜单重复堆叠）。 |
| 新版本下载按钮 `#vuRailUpdateBtn` 上提至底部工具分割线上方 | `#vuRailUpdateBtn` 属于按需出现的实心圆点 CTA（无更新时隐藏），原夹在「定时任务」与「设置」两个线框常驻按钮之间会破坏底部三枚线框图标的视觉节奏，且在更新出现/消失时顶移上方按钮。将其上移至 `.bot-group-foot` 顶部分割线上方后，分割线下方「全组总览 / 定时任务 / 设置」三枚常驻工具保持 `0px` 位移与纯粹线框层级。 |

## 真实踩坑与恢复办法

| 观察 | 根因与防回归措施 |
| --- | --- |
| 将 `.bot-group-rail` 移入 `#sidebar` 后需保证非 Bot 子页色彩 Token 一致 | `--bot-*` 语义变量原先仅声明在 `.bot-v4-shell` 上；已在 `static/app.css` 同步挂载至 `#sidebar`（含亮色、暗色与 Codex 皮肤），并统一 `#root` 与单栏之间的单 `1px` 分割线，消除子页双边框与圆角缺口。 |
| 暗色模式下快捷设置菜单开关默认呈现高饱和绿色，且设置内知识库空态文案仍提示「在下方粘贴」 | 视觉走查真图后，将快捷菜单暗色开启态开关收敛为中性柔白对比（`#ECECEF` / `#18181B`），更新知识库空态文案为明确引导右上角「添加知识源」或对话发送链接，并将左栏 `+` 新建 Bot 按钮优化为与成员头像同权重的微填充圆角块。 |
| 在启用外部 CLI 引擎时，Bot 输入框发送「看看我的定时任务」原先会误走后台任务派发或被全局脉搏拦截 | 在前端 `#agentForm` 提交分类中识别 `isBotScheduleCmd` 直走秘书对话，并在 `agent_core.chat_turn` 增加 `is_schedule_fastpath` 确定性快路径，由 `tests/test_unified_rail_and_settings_menu.py` 与 Playwright E2E 双重回归守护。 |
| 一级快捷设置浮层展开时按 `⌘,` / `⌘K` 可能与二级设置弹窗或快速跳转 `<dialog>` 叠层，且 `Veeco.app` 长驻主窗未自动刷新前端 DOM | 在 `⌘,`、`⌘K` / `jump()`、`show()` 与 `renderSettingsModal()` 入口统一收起 `#apSettingsQuickMenu`，为浮层增加 `max-height: calc(100dvh - 56px)` 防矮窗口裁切，为主 Bot 补齐待拍板/跨子页运行状态点承接，并在交付时通过 CDP `127.0.0.1:9304` 无感重载 `Veeco.app` 主壳窗口核验实窗 DOM 生效。 |

## 验证证据

- **离线 / 自动化回归**：运行 `bash scripts/verify.sh --ci`（覆盖全仓 Python/JS 语法、CSP 零内联样式与零裸 `<select>`、静态白名单、Node 单测与全量 Python `unittest`）及 `tests/verify_unified_rail_and_settings_menu_ui.py`、`tests/verify_nav_cleanup_ui.py`、`tests/verify_app_update_ui.py`（`1440×900` 亮/暗桌面与 `390×844` 移动端真图视觉复核通过）。
- **真机 / 常驻服务实测**：按 `VEECO-OPS-004` 重启本机后台服务与桌面端并核验 `/health` 与 SQLite `PRAGMA integrity_check`（与合成沙盒 E2E 区分记录）。
