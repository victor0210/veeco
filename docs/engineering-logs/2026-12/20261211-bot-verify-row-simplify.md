# Bot 侧栏待验收行精简（移除专项子行与行尾验收原因标签）

右侧任务列表移除事项行下方常驻的 `.bgt-row-goal-link` 专项子行，恢复紧凑单行展示；专项归属说明与跳转入口继续由悬停预览卡片、`专项` Tab 以及任务详情顶部 38px 专项进度条承接。

同时，「全部工作线」视图中的 `verify` 待验收行尾部仅保留所属工作线标签（`.bot-row-proj`）与快捷验收按钮，隐藏 `目标终验`、`高风险`、`要求验收`、`待核验` 等 `.bot-row-meta` 行尾标签，单工作线过滤下则隐藏工作线标签仅留标题与勾号；完整验收原因继续保留在悬停预览卡片（`data-tip-status`），并通过共享辅助函数 `_renderBotDetailVerifyBadgeHtml()` 在任务详情顶栏渲染克制的 `.bot-verify-tag.is-warn` / `.is-review` 徽标。

通过 `verify_bot_goal_row_link_ui.py`、`verify_bot_goals_ui.py`、`verify_goal_card_and_quick_verify_ui.py`、`verify_bot_completed_verify_ui.py`、`verify_bot_panel_ux_ui.py` 与 `verify_bot_task_pin_ui.py` 端到端回归及亮色、Codex 暗色、`390×844` 窄屏真图复核，并通过 `bash scripts/verify.sh --ci`。
