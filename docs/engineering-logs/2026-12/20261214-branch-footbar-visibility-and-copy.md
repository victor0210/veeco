# 2026-12-14 · 非代码任务默认隐藏 Git/Worktree 状态栏、语义化共享工作区文案与收拢数量

适用分支 `feat/veeco-v0.5.3`。涉及 `static/agent.js`、`tests/verify_branch_footbar_ui.py`。

## 背景与问题

在绑定了多仓/多 Worktree 工作区的项目中，非代码研发类任务（如调研、问答、运营汇总、`flow != build`）若未启用独立 Worktree 隔离，输入框正上方的眉栏（`.ap-chat-footbar`）仍会常驻展示 Git 分支触发器，同时在 0 提交容器根目录上显示容易引起误解的「`未初始化`」标签和「`50 Worktree`」数量徽标，既占用了非代码任务输入区上方版面，又让用户误以为工作区异常。

## 关键改动（`static/agent.js`）

- **按任务类型与隔离状态门控展示**：
  - 在 `initChatGitBranchBar()` 中新增 `_isCodeDevTask(task, detail)` 与 `_hasIsolatedWorktree(task, detail, activeSub, cached)`：仅当任务属于代码研发（`flow === 'build'`、`semantic_kind === 'build'`、`changed_files_count > 0` 或存在 `turn_changes` 文件变更）或当前已启用独立 Worktree（选中 `active_subrepo` 或任务携带 `worktree_path`/`worktree`）时，才渲染眉栏左侧分支/Worktree 触发器与未提交 Diff 徽标；无 `task` 对象的新会话入口维持既有展示。
  - 非代码任务（含未确认 `candidate`）默认隐藏左侧分支/Worktree 触发器，同时保留右侧环形上下文占用指标（`.ap-footbar-ctx`）；当左右两侧均为空时（如未确认的非代码候选卡片）省略整个 `.ap-chat-footbar`。
  - 在触发器上标记 `data-git-require-isolation="1"`：若非代码任务因曾选中某个 Worktree 而显示状态栏，随后切回共享根目录时，`_syncBranchDom()` 会连同紧邻的 `[data-git-diff-trigger="1"]` 一并移除并在右栏为空时自动清理空 `.ap-chat-footbar` 容器。
- **主栏去数量化与状态语义澄清**：
  - 主栏按钮 `_branchBtnInnerHtml()` 彻底移除 `${nestedCount} Worktree` / `${nestedCount} wt` 徽标，将 `N Worktree` 数量收口至下拉弹层 `#apGitBranchPopover` 副标题（`共 N 个 Worktree`）与 `Worktree (N)` 页签中。
  - 将易引发歧义的「`未初始化`」（及非 Git 根目录的占位文案）统一替换为「`共享工作区`」，同步覆盖主栏角标、弹层副标题（`共享工作区（根目录尚无提交）` / `多仓共享工作区`）、Worktree 页签根目录行（`master · 共享工作区`）及空分支提示。
- **补充交互式悬停说明与弹层互斥**：
  - 为 `.ap-branch-btn` 补充 `data-tip`、`data-tip-pos="top"` 与 `data-tip-wrap="1"`，接入 `#apTooltip.is-wrap` 换行提示（分句阐明「共享工作区」「未启用独立 Worktree 隔离」「下拉面板可切换 N 个可用 Worktree」或「隔离工作区（Worktree）」详情），并在 `_syncBranchDom()` 中同步更新 `dataset.tip`；点击打开 `#apGitBranchPopover` 时主动调用 `hideApActionTooltip()` 防止悬停气泡残留。

## 验证证据

- **Git 专项单测**：`PYTHONPATH=. python3 -m unittest tests/test_line_context.py tests/test_code_changes.py -v` **20/20 OK**。
- **Playwright E2E 与多皮肤真图复核**：更新 `tests/verify_branch_footbar_ui.py`（补齐 `flow="build"` 代码任务、非代码 `research`/`quick` 任务默认隐藏与保留上下文环、非代码切换隔离 Worktree 自动显隐、非 Git 容器工作区、待确认代码/非代码候选、以及 `#apTooltip` 悬停与 `#apGitBranchPopover` 内部计数校验，并同步 `.bot-v4-shell` 与 `64px` 侧栏窄分栏适配），实跑 `APLIOT_UI_SCREENSHOTS=/tmp/veeco-branch-footbar-shots PYTHONPATH=. python3 tests/verify_branch_footbar_ui.py` **PASS**（零 Console/CSP 错误），并通过 `read_file` 复核暗色 Codex、亮色、移动端 `390×844`、悬停提示与下拉弹层截图。
- **仓库 CI 全量门禁**：`bash scripts/verify.sh --ci` **全绿通过**（卫生/白名单/版本/Skill 完整性 OK、Python 112 文件、JS/MJS 41 文件、Node 83 项测试、Python **1697 项单测 `OK (skipped=9)`**）。
- **历史脚本备注**：`PYTHONPATH=. python3 tests/verify_token_meter_ui.py` 在首屏等待 `.mc-home-page, #officeCanvas, .agent-workspace` 处超时失败（11s，该脚本未包含 `.bot-v4-shell`，属于前期改版遗留，未在本次改动范围内修改）；上下文占用环在非代码隐藏状态栏后的保留表现已由 `tests/verify_branch_footbar_ui.py` 实测覆盖。
- **本机常驻服务实测**：`http://127.0.0.1:8765/health` 返回 `ok: true`；`/agent.js` 实时返回已更新资源（`共享工作区` 15 处、`未初始化` 0 处、`_isCodeDevTask` 存在），无需重启后端或桌面端进程。

## 恢复办法

回退本次提交后刷新页面即可恢复原前端状态栏行为，无数据结构或迁移改动。
