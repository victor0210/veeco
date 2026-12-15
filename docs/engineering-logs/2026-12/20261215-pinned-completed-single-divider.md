# 2026-12-15 · 右侧任务栏「已置顶」与「已完成」相邻分组去重分割线

当右侧任务面板不存在中间进行中分组时，`.bot-v4-grp.is-pinned-grp:not(:last-child)` 的下边框与紧随其后的 `.bot-completed-grp` 上边框会在 `4px` 外边距上下同时渲染，形成双分割线；`is-pinned-grp` 紧邻 `is-headless` / `is-muted-grp` 也存在同类上边框叠加。通过相邻兄弟选择器在 `is-pinned-grp` 紧邻上述分组时归零后者顶部 `margin-top`、`padding-top` 与 `border-top`，仅保留 `is-pinned-grp` 下方的单根分割线；有中间分组或空态时两侧各自边框维持不变。

在隔离库复现相邻与非相邻场景，通过 `tests/verify_bot_task_pin_ui.py`（浅色、暗色 Codex 及 `390x844` 移动端）实测验证。
