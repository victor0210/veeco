# 2026-12-10 · 专项目录移除二级归属筛选栏并统一为折叠维度分组

- **适用版本 / 分支**：`v0.3.0` · `feat/veeco-v0.3.0`
- **涉及模块**：`static/bot_goals.js`、`static/app.css`、`tests/verify_bot_goals_ui.py`、`tests/verify_goal_card_and_quick_verify_ui.py`

## 关键取舍

| 取舍 | 原因与影响 |
| --- | --- |
| 移除「专项」Tab 下方的二级筛选栏（`全部 / 个人 / 团队`），改为与「任务」Tab 同构的 `.bot-v4-grp` 可折叠维度分组（`个人`、`团队`、`已达成`） | 消除右栏顶部 `.bgt-rail-tabs`（`任务 \| 专项`）下方叠放第二层水平筛选 Tab 的视觉冗余；仅渲染非空进行中维度，保持与「任务」面板折叠分组（旋转箭头 + `12px` 单色描边图标 + 右侧计数）像素级对齐 |
| `+ 新建` 下沉至各维度标题栏右侧并自动预选归属，0 进行中专项时收敛为单行紧凑空态行 | 点击「个人」或「团队」分组头右侧 `+ 新建` 打开「发起专项」弹窗时自动预选 `个人专项` 或 `团队专项`（`全部工作线` 下新建团队专项自动优先带入首个项目工作线）；当进行中专项为 0 且存在「已达成」专项时，单行展示 `暂无进行中专项` + `+ 新建`，不再出现 `全部 0 个人 0 团队 0` 空筛选条 |
| 维度内卡片底栏去重归属胶囊 | 处于「个人 / 团队」维度分组内的进行中专项卡片不再重复渲染冗余的 `个人` / `团队` 徽标，在「全部工作线」视图下改为按需透出具体项目工作线名称（如 `veeco`），「已达成」混合列表仍保留归属徽标 |

## 真实踩坑与恢复办法

| 观察 | 根因与防回归措施 |
| --- | --- |
| 「已达成」分组头复用 `.bot-grp-caret.is-open` 时若保留旧 `.bgt-dir-completed-caret.is-open` 旋转规则会导致箭头叠加旋转至 `180deg` | 移除 `.bgt-dir-completed-caret.is-open` 外层重复 `rotate(90deg)`，统一由 `.bot-grp-caret.is-open .bot-chev-ico` 承担单次 `90deg` 展开旋转 |

## 验证证据

- **离线 / 自动化回归**：`node --check static/bot_goals.js`、`tests/verify_bot_goals_ui.py`、`tests/verify_goal_card_and_quick_verify_ui.py` 与 `bash scripts/verify.sh --ci` 通过，并完成亮色、暗色/Codex 皮肤、`390×844` 移动端及 0 进行中专项折叠态真图视觉复核。
