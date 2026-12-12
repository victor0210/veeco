# 2026-12-10 · 右侧面板融合「最近会话」快速筛选

移除秘书右侧面板原本独立占行的「最近任务」切换栏（`.bot-task-history-nav`），并将原本位于左侧栏的「最近会话」列表融合进右侧 `#botTaskPanel` 的轻量快速筛选体系，避免左右双栏同时呈现重复列表造成的视觉负担：

- **统一单行快速筛选位**：在工作线选择器下方以单行轻量快速筛选芯片（`全部 / 最近会话 / 待处理 / 进行中`）与 `≡` 筛选浮层统一承接筛选切换；当激活特定子筛选或进入信息箱时，同位置自动切换为原有精简状态条（`.bot-v4-filter-bar` / `.bot-v4-inbox-bar`），零双层堆叠。
- **完整融合最近会话与任务**：`最近会话` 视图复用右侧面板紧凑单行卡（`13px / 400`），按 `优先关注` 与按日时间分组（`今天 / 昨天 / 周几 / 更早`）统一聚合当前工作线范围内的任务、待确认事项、直接对话会话（`agent_threads`）及已归档历史交付，保留顶部搜索 `🔍`、筛选 `≡` 与信息箱 `📥` 按钮全程可用，并沿用本机持久化偏好与逐页加载焦点保持。
- **左栏零新增入口**：左栏保持原有默认收起态，不增加「最近任务 / 最近会话」独立 Tab，继续忽略历史 `veeco.taskHistory.sidebar` 本地键。

## 验证记录

- `bash scripts/verify.sh --ci` 通过（91 个 Python 语法检查、39 个 JS/MJS 语法检查、50 项 Node 测试、579 项 Python 单元测试、CSP/裸 `<select>` 检查全部通过）。
- `tests/verify_recent_tasks_ui.py` 通过（覆盖桌面亮/暗色、筛选浮层、工作线范围联动、信息箱切换往返、直接会话跳转、已归档回看、分页焦点保持、刷新偏好持久化及 `390×844` 窄屏零溢出，并核验真图）。
- `tests/verify_bot_ui.py` 与 `tests/verify_bot_completed_verify_ui.py` 通过。
- `cd desktop/electron && npm run pack:mac` 生成 `Veeco.app` 0.1.2 arm64，核对包内 `static/{app.css,app.js,bot.js,views.js,index.html}` 与源码 SHA-256 一致，并使用打包内后端重跑 `tests/verify_recent_tasks_ui.py` 通过。
