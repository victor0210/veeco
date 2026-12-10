# 2026-12-07 · 会话底部 BaoCode 风格 Git 分支栏与快捷切分支弹层

- **适用版本 / 分支**：`v0.1.2` · `dev/pc`（功能提交 `71131b7`）
- **涉及模块**：`workbench/line_context.py`、`workbench/server.py`、`static/agent.js`、`static/slash_plan.js`、`static/office.js`、`static/views.js`、`static/app.js`、`static/app.css`、`tests/test_line_context.py`、`tests/verify_branch_footbar_ui.py`

## 关键取舍

| 取舍 | 原因与影响 |
| --- | --- |
| 在输入框下方增加独立紧凑底栏（`.ap-chat-footbar`） | 参考 BaoCode 底部状态条布局：左侧常驻当前分支 + 脏状态 `*` + 领先/落后提示（`↑`/`↓`）+ 模式徽标；右侧展示环形上下文用量（如 `28.1K / 786K`）或新会话未提交计数；不占用输入卡内工具栏空间，且保持正文区与输入卡左右对齐误差 `<= 1.5px`。 |
| 独立 Git 只读检测与切分支接口（`GET /api/line/git`、`POST /api/line/git/checkout`） | 所有 `git` 子进程调用置于 SQLite 事务之外，只读检测启用 `--no-optional-locks` 与 `GIT_TERMINAL_PROMPT=0`，防止阻塞数据库事务或锁竞争；只读项目（`git_mode=readonly`）服务端强制返回 `403` 拦截切换/新建分支。 |
| 复用 `#apGitBranchPopover` 交互式搜索/切换/新建弹层 | 支持分支列表按最近提交排序、实时过滤、输入合法新分支名回车创建并切换、自动识别并禁用已在其他 Worktree 检出的分支（带 `worktree` 标签）、与 `#apPopover` 互斥关闭，且在轮询刷新时保护打开态不被重绘冲掉。 |
| 覆盖全部主要聊天入口 | 同步挂载至任务会话（`sessionView`）、新会话（`agentView`）、待确认候选卡片及像素办公室汇报气泡（`renderOfficeBriefingBubble`），并在窗口重新聚焦及任务状态切换时自动失效缓存刷新分支状态。 |

## 真实踩坑与恢复办法

| 观察 | 根因与防回归措施 |
| --- | --- |
| 切分支遇到工作区冲突或分支已在其他 Worktree 检出时原生 Git 报错偏晦涩 | 后端 `_friendly_git_checkout_error` 将冲突、Worktree 占用、重名、非法分支名映射为清晰的中文 400/404/409 提示，并在列表加载阶段通过 `%(worktreepath)` 预先标灰禁用跨 Worktree 分支。 |
| 托管任务内同步触发 `launchctl kickstart -k` 会中断当轮回复 | 服务重启后已恢复运行并加载新代码；后续涉及重启的操作严格遵守 `VEECO-OPS-004` 使用脱离父进程的后台延迟重启脚本。 |

## 验证证据

- **离线 / 自动化回归**：
  - `python3 -m unittest tests/test_line_context.py -v`：13/13 通过（含 `inspect_git_repo`、`checkout_git_branch`、`GET /api/line/git`、`POST /api/line/git/checkout`、只读拦截与 Worktree 冲突检测）。
  - `PYTHONPATH=. python3 tests/verify_branch_footbar_ui.py`：通过，覆盖暗色 Codex 皮肤、亮色皮肤、弹层搜索/切分支/新建分支/Worktree 锁定禁用、新会话底栏及 `390×844` 移动端窄屏，零 Console/CSP 报错、零裸 `<select>`、正文与输入卡对齐 `<= 1.5px`。
  - `bash scripts/verify.sh --ci`：全绿（75 Python 文件 + 31 JS/MJS 文件语法检查、28 项 Node 单测、354 项 Python 单测、CSP 与仓库卫生门禁全部通过）。
- **本机常驻服务实测**：
  - `http://127.0.0.1:8765/health` 返回 `ok: true`（PID `83673` 已加载 `71131b7`）；`/agent.js` 实时包含 `renderChatBranchFootbar`；`.runtime/workbench.sqlite3` `PRAGMA integrity_check` 返回 `ok`。

## 后续迭代：收窄并移至输入框正上方（2026-12-07）

- **布局收敛**：将 `.ap-chat-footbar` 从底部通栏（`32px` + `border-top`）收窄为紧贴输入框上沿的极轻眉栏（`20px` 高、`11px` 字号、无背景与分割线、与输入卡 `max-width` 等宽对齐），移至任务会话 `session-composer` 表单之前（排在 `qaDock` / 知识库芯片 / 排队条之后）、待确认候选卡片上方以及像素办公室汇报气泡输入框上方。
- **新会话上下文栏合流**：`agentView` 不再额外叠行，改为通过 `renderChatBranchTrigger({ lineId, inline: true })` 直接将分支胶囊（`.ap-branch-btn.is-inline`）并入 `.composer-context-bar` 中，并隐藏与相邻隔离模式选择器重复的 `只读`/`串行` 徽标；同步更新 `views.js` 静默轮询局部 DOM patch 逻辑以保持聚焦输入时不丢焦点且实时同步眉栏。
- **回归验证**：更新 `tests/verify_branch_footbar_ui.py` 校验眉栏位于输入卡上方、左右等宽误差 `<= 1.5px`、高度 `18–24px`、新会话并入单行上下文栏及 `390×844` 移动端无横向溢出，全部通过并完成 6 张实拍图视觉复核。
- **上下文用量去重**：眉栏上移后紧邻消息操作栏，移除 `.session-answer-footer`（含已完成与进行中 `is-live` 状态）中重复的 `.ap-ctx-pill`，统一由输入框正上方眉栏右侧的环形用量（`.ap-footbar-ctx`，保留悬停详单与 `>=60%` 压缩按钮）承担单源展示；同步更新 `tests/verify_branch_footbar_ui.py`、`tests/verify_token_meter_ui.py`、`tests/ui_smoke.py`、`tests/verify_waves_ui.py`。
- **当前分支未提交 Diff 摘要与一键 Review**：`workbench/line_context.py` 与 `workbench/code_changes.py` 在 `inspect_git_repo` 中增补 `diff_files` / `diff_added` / `diff_removed`，并新增 `GET /api/line/git/diff?line=<id>` 返回实时工作区未提交代码变更；前端在 `dev/pc*` 右侧渲染紧凑的 `N 个文件变更 +X -Y` 按钮（`.ap-branch-diff-btn`），点击直接打开右侧 `Review` 抽屉（移动端弹窗）并支持一键刷新。
- **修复空仓库（`unborn`）与大目录误报海量文件变更**：
  - **根因**：`code_changes.py` 此前在 `inspect_working_tree_diff_summary`、`get_working_tree_change_review`、`capture_before_snapshot`、`compute_turn_changes` 中使用 `git status -uall` 递归展平未跟踪目录，未过滤 `.pnpm-store/` / `worktrees/` / `dist/` / `build/` 等目录；对 0 提交 `unborn` 仓库未做保护，且 `inspect_working_tree_diff_summary` 统计全部未跟踪文件数却仅对前 60 个计算新增行数导致文件数与 `+added` 严重脱节；同时 `capture_before_snapshot` 仅对前 400 个文件算指纹而 `compute_turn_changes` 对超出 400 的旧文件误判为当轮新增，触发误报 Turn Review。
  - **修复**：统一改为 `--untracked-files=normal` + 有界 BFS 目录展开（`_scan_git_status_bounded`，跳过嵌套 `.git`、优先收集零散文件与小目录避免超大目录饿死正常源码目录，所有只读 `git` 调用统一加 `--no-optional-locks`）；扩充 `_IGNORED_PREFIXES` 并在 `inspect_git_repo`、`list_task_turn_changes` 与 `get_task_change_review` 同步过滤（确保历史脏轮次在列表与 Review 抽屉统计一致）；对 `unborn` 仓库仅统计已暂存（`git add`）变更、眉栏标注 `未初始化` 且不触发误报 Turn Review；保证 `diff_files` 与 `+added / -removed` 统计口径 1:1 一致，超限时返回 `diff_truncated: true` 并在眉栏显示 `N+ 个文件变更`、Review 抽屉展示截断提示；修复 `before_fps` 超出 400 时的误归因问题。
  - **验证**：新增 `tests/test_code_changes.py` 空仓库与大目录截断/防饿死单测、`tests/verify_branch_footbar_ui.py` 空仓库视觉用例及实测容器空仓探测耗时由 `1.29s` 降至 `~47ms`（`diff_files=0`、`compute_turn_changes=None`）。
- **修复多文件 Diff Review 面板卡片压扁与窄屏分栏眉栏文字重叠（2026-12-07）**：
  - **根因 1（右侧 Review 面板 80 文件压扁成横线）**：`.ctx-rev-scroll` 为纵向 Flex 容器，子卡片 `.ctx-rev-file` 设置了 `overflow: hidden` 且缺失 `flex-shrink: 0`；按 CSS Flexbox 规范，`overflow !== visible` 会把 `min-height: auto` 解析为 `0`，导致文件数超出面板高度时所有 `.ctx-rev-file` 被压缩至 1–2px 横条且无法滚动；同时 `overflow: hidden` 拦截了 `.ctx-rev-file-head` 的 `position: sticky`，`.ctx-rev-scroll` 的 `padding-top: 10px` 也会在 Blink 下让吸顶标题上方漏出滚动文本。
  - **根因 2（中间栏底部眉栏文字重叠与右溢出）**：打开右侧 Review 抽屉后中间对话区收窄，`.ap-branch-btn` 缺失 `min-width: 0` / `overflow: hidden` 且 `max-width` 依赖 `56vw`，长分支名（如 `fix/unified-cookie-recovery-delay* ↓577`）无法自动截断，把右侧 `.ap-branch-diff-btn` 推出 `.ap-footbar-left` 并直接叠加在 `.ap-footbar-right` 上下文环形用量（`144K / 1M`）之上。
  - **修复**：`.ctx-rev-file` 增加 `flex: 0 0 auto` 并改为 `overflow: clip`，`.ctx-rev-wrap` 增加 `flex: 1 1 auto`，将 `.ctx-rev-scroll` 顶部留白移至 `.ctx-rev-file:first-child { margin-top: 10px }`，`.ctx-rev-file-toggle` 增加 `overflow: hidden` 且 `.ctx-rev-file-name` 优先保完整；`.ap-chat-footbar` 支持 `flex-wrap: wrap` + `min-height: 20px`，`.ap-footbar-left` 限制溢出并配合 `:has(.ap-branch-diff-btn:not([hidden])) { flex: 1 1 285px }`，`.ap-branch-btn` 启用 `flex: 0 1 auto; min-width: 0; max-width: min(300px, 100%); overflow: hidden`，`.ap-branch-diff-btn` 保持 `flex: 0 0 auto` 防误截断。
  - **验证**：`tests/verify_branch_footbar_ui.py` 新增 80 文件 Review 面板（含滚动吸顶校验）+ 680px 右栏窄分栏长分支/大 Diff/上下文环 + `390×844` 移动端眉栏与 80 文件弹窗回归用例，亮/暗/移动真图自检全部通过。
- **识别多仓工作区嵌套 Worktree 并支持眉栏弹窗切换查看（2026-12-07）**：
  - **背景**：对于根目录为 0 提交空仓（或非 Git 容器目录）、真实代码仓库位于 `worktrees/` / `.worktrees/` 下的多仓工作区，仅展示根目录 `master 未初始化` 无法看到真实 Worktree 分支与未提交变更。
  - **实现**：
    - 后端 `workbench/line_context.py` / `workbench/code_changes.py` / `workbench/server.py` 增加纯文件 I/O 的 `has_nested_git_repos` / `discover_nested_git_repos`（支持 `worktrees/` 与 `.worktrees/` 1–2 级深度，根目录未初始化或非 Git 时兼顾 1 级子仓，并通过 `_resolve_git_dir_fast` 自动剔除悬空损坏的 `.git` 指针）、`resolve_nested_git_path` 越界防护，以及 `GET /api/line/git`、`GET /api/line/git/diff`、`POST /api/line/git/checkout` 的 `subrepo` 参数与失效优雅回退（`subrepo_fallback: true`）。
    - 前端 `static/agent.js` / `static/app.js` / `static/views.js` / `static/app.css` 增加按项目持久化的选中 Worktree 状态（`apliot.gitSubrepo.v1`）：根目录未初始化或非 Git 但检测到嵌套 Worktree 时在眉栏展示 `N Worktree` 徽标且打开弹窗自动聚焦 `Worktree (N)` 页签；支持按目录/分组/分支名实时检索与键盘上下选择切换，选中后眉栏显示 `<worktree> / <branch>*` 及该 Worktree 实时未提交变更数，右侧 Diff Review 抽屉同步展示 Worktree 标识并补全「查看完整文件」相对路径前缀，同时支持在该 Worktree 内独立切换/新建分支。
  - **验证**：`tests/test_line_context.py` 与 `tests/test_code_changes.py` 19/19 通过（含悬空 `.git` 指针过滤、越界防护、失效回退与嵌套切分支）；`tests/verify_branch_footbar_ui.py` 新增嵌套 Worktree 暗/亮色弹窗、搜索过滤、切换与 Diff Review 联动回归用例并通过实拍复核。
