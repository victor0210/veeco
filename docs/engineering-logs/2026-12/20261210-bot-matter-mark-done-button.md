# 2026-12-10 · Bot 外部待拍板事项新增独立「已完成」按钮并区分归档标签

- **背景问题**：
  - 飞书消息类（`feishu_item`）与待确认草案（`candidate`）等外部待拍板事项原先仅有「发送回复 / 转任务跟进 / 挂起 / 忽略 / 备注忽略」，缺少独立的「已完成」按钮；用户在飞书等外部渠道已办结（如已审批）后，只能走「备注忽略」归档，归档标签会显示为 `已忽略`，与真正办结语义混淆。
- **核心改动**：
  - **后端状态与动作收敛**（`workbench/feishu_proxy.py`、`workbench/secretary_prep.py`）：
    - `feishu_proxy.py` 新增 `resolve_item()`，将关联 `feishu_proxy_items` 推进为 `status='resolved'`（与 `dismiss_item()` 的 `dismissed` 区分，且均支持 `restore_item()` 还原回 `pending`）；
    - `secretary_prep.py` 新增 `VERIFY_SOURCE_MANUAL_DONE = "manual_done"`（标签 `已完成`），为飞书真人消息、告警、缺上下文提示、低优先摘要与待确认草案统一补出 `mark_done`（`已完成`）动作；
    - `execute_matter_action` 新增 `mark_done` / `complete` / `done` 分支，联动收敛关联 `feishu_item`（`resolved`）、`candidate`（`done`）、`work_track`（`done`）、`team_inquiry`（`closed`）与受阻 `task`，记录 `verify_source='manual_done'` 并归档；`restore_matter` 同步支持将 `manual_done` 归档事项及关联飞书/草案/追踪项一键还原回 `todo / decision`。
  - **前端独立按钮、翡翠绿已完成标签与窄屏适配**（`static/bot.js`、`static/app.css`）：
    - `_renderBotMatterActionBarHtml()` 在操作栏主/次区补出带对勾图标的 `已完成` 按钮（同时对旧库已缓存的 `actions_json` 做前端兜底补齐），与右侧幽灵态 `挂起 / 忽略 / 备注忽略` 分隔；
    - `_botVerifyTagClass()` 将 `manual_done` 映射为翡翠绿 `.bot-verify-tag.is-done`（与灰色 `.is-ignored` 清晰区分），修复悬停卡片对 `已完成` 重复拼接为 `已完成 · 已完成` 的细节；
    - 归档后的 `manual_done` 事项展示绿色对勾 `.bot-dismiss-banner.is-done` 与 `恢复待处理` 按钮（不误走任务验收的 `移回待验收`）；移动端 `<= 760px` 隐藏 `.bot-act-sep` 避免换行后行尾残留竖线。
- **验证结果**：
  - **离线/合成回归**：
    - `tests/test_secretary_v4.py` 21/21 通过（覆盖 `mark_done` 归档、`feishu_proxy_items.status='resolved'`、重同步不复活、独立 `manual_done` 标签及 `restore_matter` 一键还原）；
    - Playwright E2E `tests/verify_bot_ignore_and_actions_ui.py` 通过，真图复核暗色 / Codex / 浅色 / `390×844` 窄屏下按钮排布、翡翠绿 `已完成` 标签与归档横幅、恢复流程及窄屏零尾竖线、零横向溢出、零内联样式与零控制台报错；
    - `bash scripts/verify.sh --ci` 全量门禁通过。
  - **运行态确认**：
    - 已按 `VEECO-OPS-004` 检查并处理本机常驻服务加载状态（如当前仓库为活跃运行源则自动延迟重启并核验 `/health`）。
