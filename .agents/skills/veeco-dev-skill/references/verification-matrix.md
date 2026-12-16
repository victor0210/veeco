# Veeco 分层验证与自检矩阵

每次修改完成后，按改动范围依次执行对应核验。**除非用户明确说明「改了我来 review」或等价跳过要求，否则不得跳过自检与视觉 Review。**

开发手记验收按 [VEECO-ENG-012](dev-notes.md) 的三种典型场景检查。素材数量不作为开发通过条件。

## 产品设计评审（`VEECO-PROD-004`）

- 对照[产品设计基本原则](../../../../docs/设计规范.md#产品设计基本原则)，用一个用户核心任务走查。核对独立产品设计 Agent 的意见、依据与处理结果，或用户明确仅讨论的指令。仅要求「先出原型，不写代码」仍需评审。
- 走查可选和必需两种情况。未给偏好或技术路径等效时仍能得到方案。明显影响结果的分歧有推荐和调整入口。指定人工审核或缺少登录权限时，只限制相关动作。若指定线上记录位置，检查不可写时是否如实提示且不擅自改存。
- 有仓库改动时，下方 `scripts/verify.sh` 检查技能入口、链接与工具软链。自动检查不替代产品评审。

## 1. 一键标准校验（本地与 CI 完全同源）

```bash
# 首次拉仓 / 确认本地钩子激活
bash scripts/setup-dev.sh

# 提交前增量快速检查（pre-commit 自动调用）
bash scripts/verify.sh --staged

# 推送前快速校验（含全量语法、卫生扫描、三端白名单一致性、版本同步、Node 单测）
bash scripts/verify.sh --quick

# 调度分级、秘书 Harness 自学习与 Goal Engineering 实证闭环核心回归（离线 + 可选真模型）
PYTHONPATH=.:tests python3 -m unittest tests/test_pragmatic_dispatch_and_goals.py tests/test_goal_engineering.py tests/test_secretary_smart_harness.py tests/test_routing_replay.py
# （涉及调度/秘书/去重 Prompt 改动必跑）使用真实本机 CLI/模型核验二阶意图与去重放行：
VEECO_LIVE_EVAL=1 PYTHONPATH=.:tests python3 -m unittest tests/test_pragmatic_dispatch_and_goals.py

# 完整 CI 验证（含全量 Python unittest；推荐在提 PR 前必跑）
bash scripts/verify.sh --ci
```

### 1.1 调度与上下文/记忆三角色目标自迭代门禁（`VEECO-ENG-011` · `goal-self-iteration.md`）
凡改动调度选路/分级、秘书上下文语义理解、分层工作/长期记忆、任务协同/判重或 Goal 编排评估算法，经 [veeco-dev-skill](../SKILL.md) 路由执行 [goal-self-iteration.md](goal-self-iteration.md)（原 `veeco-dev-goal-skill`）三角色闭环（`方案 Review Agent` 与 `验收 Agent` 须为两个独立 Subagent 实例）：
1. **编码前（`方案 Review Agent` 审方案）**：独立对抗评审可行性、多 CLI 单轮时延、确认与组织线/目录重绑隔离、零关键词/特例补丁及评测基准设计，收敛至 `PASS` 后再写代码。
2. **编码后（`验收 Agent` 目标驱动体验验收 + 防过度优化分流）**：除跑通离线基准（含 `test_routing_replay.py` 460 项 + `test_context_memory_540.py` 540+ 项）与 `VEECO_LIVE_EVAL=1` 真模型实测外，独立制定目标驱动验收计划挖掘系统设计与交互体验不足，按 `P0/P1`（自动回流 `研发 Agent` 闭环迭代至清零）与 `P2/P3`（极小概率/偏僻分支仅记入报告 `REPORT_ONLY`、严禁过度优化堆砌特例）分级输出验收报告。

### `scripts/verify.sh` 内建门禁清单
- **仓库卫生与脱敏门禁**：拦截 `.runtime/`、`*.sqlite3`、`xcuserdata`、`website/assets/` 修改、真实密钥/Token 模式与硬编码 `/Users/<non-demo>/` 个人路径。
- **三端静态白名单一致性**：核对 `static/index.html` 引入的顶层 `.js` / `.css` 在 `workbench/server.py`、`remote_access.py`、`cf_tunnel.py` 三处均存在。
- **版本单源一致性**：核对 `VERSION`、`desktop/electron/package.json`、`macos/ApliotApp/Info.plist` 版本号一致。
- **Skill 自检**：校验 `.agents/skills/veeco-dev-skill/SKILL.md` YAML frontmatter、内部相对链接零断链，以及 `.claude`/`.codex`/`.gemini` 软链指向正确。
- **开发分支选择（`VEECO-COLLAB-005`）**：`bash scripts/wt.sh default-base` 输出当前默认目标。`tests/test_collab_governance.py` 使用临时仓库校验数字版本排序、同版本本地优先、无匹配回退和显式 `BASE` 生成的实际提交。
- **diff 级 CSP 与裸 `<select>` 门禁**：在 `--staged` 与 `--ci`（基于 `VEECO_DIFF_BASE` / `origin/master`）拦截新增的内联 `style=`、`data:`/`blob:` URL 与非受控 `<select>`。
- **语法与测试**：全仓递归 `py_compile` + 前端/Electron/扩展/云中继 `node --check` + `node --test tests/weekly_preview.test.cjs` + `node --test relay/relay.test.mjs` + `python3 -m unittest discover -s tests`。

## 2. UI / 交互 E2E 与专项回归

```bash
# 全量 UI 冒烟（带截图导出）
APLIOT_UI_SCREENSHOTS=/tmp/veeco-ui-shots PYTHONPATH=. python3 tests/ui_smoke.py

# 按改动模块增跑专项 UI 验证脚本（按需选择）
PYTHONPATH=. python3 tests/verify_settings_routing_menu_ui.py
PYTHONPATH=. python3 tests/verify_workflow_smart_routing_ui.py
PYTHONPATH=. python3 tests/verify_workflow_skills_ui.py
PYTHONPATH=. python3 tests/verify_waves_ui.py
PYTHONPATH=. python3 tests/verify_notch_auto_expand_ui.py
PYTHONPATH=. python3 tests/verify_unified_cli_agent_hub_ui.py
PYTHONPATH=. python3 tests/verify_app_update_ui.py
PYTHONPATH=. python3 tests/ui_model_params_smoke.py

# 6 分支进程级隔离并行全流程走查
PYTHONPATH=. python3 tests/flow_review_parallel.py list
PYTHONPATH=. python3 tests/flow_review_parallel.py run --workers 6 --out /tmp/veeco-flow-review --fail-on p0
```

### UI 硬断言核对清单
- 零可见裸原生 `<select>`（全部走 `richPicker` + `#apPopover`）
- 会话内容区与输入卡左右缘水平对齐误差 `<= 1.5px`
- 零 console error / page error / CSP 违规（零内联 `style="..."`、`data:`/`blob:` URL）
- 轮询定时器不被 Toast 或更新定时器清除
- 移动端 `390×844` 无横向溢出（`scrollWidth <= innerWidth`）

## 3. 真图视觉自检（Self-Review）

必须使用 `read_file` 亲自查看真实渲染截图，至少覆盖受影响场景的：
1. 桌面亮色模式
2. 桌面暗色 / Codex 皮肤
3. 弹窗 / 下拉弹层打开态
4. 移动端窄屏（`390×844`）

核查项：对齐、对比度、按钮与背景融洽度、文字截断/叠印、弹层定位与遮挡、热区大小。发现观感瑕疵当场修正并重截复核。

## 4. 本机常驻服务与桌面端自动重启及健康检查（`VEECO-OPS-004`）

**默认规则（免询问）**：在 Veeco 中完成**任何需要重启才能生效的改动**（Python 后端、Electron 桌面壳、原生壳、隔离浏览器池、隧道/转发守护进程等），验收通过后**一律直接自动重启对应组件，不要停下来询问用户**（仅当用户显式说明「暂不重启」时例外）。

```bash
# 1. 重启 Python 后端常驻服务（服务端自带会话恢复）
# macOS：
launchctl kickstart -k "gui/$(id -u)/local.apliot.server"
# Linux：
systemctl --user restart veeco.service

# 2. 重启 Electron 桌面端（desktop/electron/ 改动时 scripts/veeco-electron 自动增量重打包）
pkill -f "Veeco.app/Contents/MacOS/Veeco" || true
nohup ./scripts/veeco-electron >/dev/null 2>&1 &

# 3. 健康检查（含版本号）
curl -sf http://127.0.0.1:8765/health

# 4. 只读数据库完整性检查
python3 -c "import sqlite3; c=sqlite3.connect('file:.runtime/workbench.sqlite3?mode=ro', uri=True); print(c.execute('PRAGMA integrity_check').fetchone())"

# 5. macOS Electron 独立安装包构建校验
npm --prefix desktop/electron run dist:mac
```

- **Veeco 托管任务内的防自杀重启**：若当前 Agent 本身由本机 `local.apliot.server` 托管执行，同步 `kickstart` 会向宿主父进程发送 `SIGTERM` 中断当轮回复；必须改用脱离会话的后台脚本（`nohup` / `start_new_session=True`）在当前任务落盘并宽限 `1.5s` 后自动触发 `launchctl kickstart -k` 与 `/health` 核验。
- 修改 Python 后端代码后，自动重启常驻守护进程并确认 `/health` 返回 `{"ok":true}` 及 `.runtime/workbench.sqlite3` `PRAGMA integrity_check = ok`。
- 修改 Electron 源码或打包配置后，自动重启 `Veeco.app` 确认新进程存活无崩溃；涉及打包配置时额外确认 `desktop/electron/dist/mac-arm64/Veeco.app/Contents/Resources/backend/app.py` 存在且可独立运行。
- 修改隔离浏览器池、隧道或原生壳等其他需要重启的组件时，同样直接自动重启对应进程并在交付中简明回报重启对象与核验结果。

## 5. 官网（`website/`）专项检查

- 确认 `git diff website/assets/` 为空（严禁修改原始套件）。
- 在桌面与移动端多断点检查布局、图片/图标加载与控制台零报错。

## 6. 性能与资源消耗回归检查（`VEECO-ENG-006` / `VEECO-DESK-004`）

```bash
# 1. 性能与直连切换单元测试
PYTHONPATH=. python3 -m unittest tests/test_perf_optimizations.py tests/test_model_agent_core_toggle.py tests/test_browser_pool.py

# 2. 只读核对 snapshot(lite=True) 耗时、体积与 SQLite EXPLAIN QUERY PLAN
python3 -c "
import sqlite3, time, json
from pathlib import Path
from workbench.store import Store, meta_prefix_bounds
from workbench import server
s = Store(Path('.runtime'))
with s.read() as db:
    server.snapshot(db, s.root, lite=True)
    t0 = time.perf_counter()
    st = server.snapshot(db, s.root, lite=True)
    dt = (time.perf_counter() - t0) * 1000
    lo, hi = meta_prefix_bounds('task_mode:')
    plan = db.execute('EXPLAIN QUERY PLAN SELECT key, value FROM meta WHERE key >= ? AND key < ?', (lo, hi)).fetchall()
    print(f'lite={dt:.1f}ms size={len(json.dumps(st, ensure_ascii=False)):,}B plan={plan}')
"
```

## 7. 交付汇报与留档要求

1. **区分证据类型**：明确列出「离线/合成回归」与「真机/常驻服务实测」结果；未做真机实测的外部能力如实标明。
2. **更新工程记录**：将关键取舍、踩坑、恢复办法与验证证据以独立碎片文件记录至 `docs/engineering-logs/YYYY-MM/YYYYMMDD-<slug>.md`（勿向历史只读归档追加）。
3. **同步规范**：若本次改动确立新长期约束，同步更新 `.agents/skills/veeco-dev-skill/references/project-norms.md`。
4. **分支与提交**：在独立分支 / Worktree 上以 Conventional Commits 提交干净变更；未获授权不强推 `master`。

## iOS 看板与对话（VEECO-UI-008）

使用隔离模拟器和合成任务，按 [研发规范 §3](../../../../docs/研发规范.md) 逐项核验。重点对照分类与正文的层级、浅深色图标、左滑操作命中与收起、删除确认、滚动位置和顶栏遮挡。验收记录须标注机型、系统、字号、模拟器与真机差异。
