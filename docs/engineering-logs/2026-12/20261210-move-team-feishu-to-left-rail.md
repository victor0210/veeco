# 2026-12-10 · 将「团队与飞书」入口从右侧任务面板底部迁回左侧导航栏

- **适用版本 / 分支**：`v0.1.2` · `feat/veeco-v0.3.0`
- **涉及模块**：`static/bot.js`、`docs/设计规范.md`、`tests/test_team_left_rail_nav.py`、`tests/verify_team_left_rail_ui.py`

## 关键取舍

| 取舍 | 原因与影响 |
| --- | --- |
| 移除右侧任务面板（`#botTaskPanel`）底部的 `.bot-v4-rail-foot`「团队与飞书」配置行，迁入左侧全局单栏底部工具组 `.bot-group-foot`（`#railTeamBtn`） | 右侧面板专注于任务、专项与最近任务筛选推进；`团队与飞书`（`page === 'team'`）属于与 `定时任务`（`page === 'schedules'`）平级的全局一级视图。迁入左侧 `64px` 常驻单栏 `.bot-group-foot`（位于「全组 Bot 进度总览」与「定时任务」之间）后：① 右侧任务列表直通面板底缘、不再被跨模块配置入口挤占；② 即使收起右侧面板或处于 `定时任务` 子页，也可一键切入 `团队与飞书`；③ 处于 `团队与飞书` 页面时左栏 `#railTeamBtn` 稳定高亮 `is-active`（`aria-current="page"`），有待处理协同消息时展示克制琥珀微点提示。 |

## 验证证据

- **离线 / 自动化回归**：`tests/test_team_left_rail_nav.py`、`tests/verify_team_left_rail_ui.py`（`1440×900` 桌面亮/暗模式与 `390×844` 移动端工作台/抽屉真图复核）、`tests/verify_unified_rail_and_settings_menu_ui.py` 及 `bash scripts/verify.sh --ci` 通过。
- **真机 / 常驻服务实测**：本机常驻服务与 `Veeco.app` 实窗热重载核验 `#sidebar #railTeamBtn` 可见、点击进入 `团队与飞书` 且右侧 `#botTaskPanel` 底部旧入口已移除。
