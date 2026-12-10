# 2026-12-06 · 灵动岛任务优先级、上限提升与三层视觉排布优化

- **适用版本 / 分支**：`v0.1.2` · `feat/notch-priority-layout`
- **涉及模块**：`workbench/server.py`、`desktop/electron/main.js`、`desktop/electron/notch.html`、`macos/ApliotApp/Sources/NotchPetController.swift`、`tests/test_plan_parser_and_notch.py`、`tests/verify_notch_auto_expand_ui.py`

## 关键取舍

| 取舍 | 原因与影响 |
| --- | --- |
| 后端与前端双端统一排序为 `需接管 (blocked) > 待审批 (pending) > 新交付 (review) > 执行中 (running) > 排队中 (queued)` | 对齐顶栏状态徽章与自动展开触发优先级，彻底消除「`running >= 4` 挤掉新交付」导致的空看问题；前端防御性排序兼容旧版后端。 |
| 后端列表上限 `12 -> 20`，Electron 渲染上限 `4 -> 12`（Swift 原生 `4 -> 8`）并支持限高滚动与溢出提示 | 提高并发任务可见性，同时将 Electron 舞台内容最大高度从 `380px` 提至 `480px`、Swift 舞台高度从 `330pt` 提至 `460pt`，结合底部渐隐遮罩与「还有 N 项 · 打开工作台查看全部」避免静默截断。 |
| 强化待接管/新交付主卡、弱化进行中后台行（混合态自动收紧为单行低对比度行） | 存在需人工动作的任务时，高优先级卡片带左侧 3px 语义色条、克制浅底描边与 `›` 引导，进行中退居分割线下方单行列表；仅存在进行中任务时保留低对比度 2 行摘要，兼顾巡检可读性与视觉克制。 |

## 真实踩坑与恢复办法

| 观察 | 根因与防回归措施 |
| --- | --- |
| 灵动岛顶栏显示 `新交付 1` 并自动展开，列表却全是 4 条 `执行中` | `workbench/server.py` 原排序为 `attention -> running -> review`，叠加 `notch.html` 硬截断 `slice(0, 4)`。已补齐后端 10/24 任务单测与 Playwright `4 running + 1 review` 回归用例。 |
| Worktree 中在常驻服务存活时跑全量 `verify.sh --ci`，`test_store_isolated_pool_root_and_orphan_line_prune` 受本机 `9306` 活跃浏览器槽位影响 | 该用例未 mock `_cdp_ready`，本机 9306 端口活跃时误判孤儿槽位存活；其余 320/321 全部通过，且在 `APLIOT_BROWSER_PORT_OFFSET=1100` 下单独复跑该用例通过（`1/1 OK`）。 |

## 验证证据

- **离线 / 自动化回归**：
  - `bash scripts/verify.sh --ci`：卫生/白名单/版本/Skill 校验 OK、73 个 Python 文件 + 30 个 JS/MJS 文件语法 OK、17/17 Node 测试 OK、320/321 Python 单测 OK（唯一失败 `test_store_isolated_pool_root_and_orphan_line_prune` 为本机 9306 常驻浏览器端口冲突，在 `APLIOT_BROWSER_PORT_OFFSET=1100` 下单独复跑通过）
  - `PYTHONPATH=. python3 -m unittest tests.test_plan_parser_and_notch -v`（13/13 OK）
  - `PYTHONPATH=. python3 tests/verify_notch_auto_expand_ui.py`（Electron 灵动岛单卡/混合/4 进行中 + 1 新交付/三层 10 项/14 项溢出/纯进行中 6 项 E2E 与真图视觉复核通过）
  - `swiftc -typecheck` 校验 `macos/ApliotApp/Sources/*.swift` 零报错
- **真机 / 常驻服务实测**：尚未合入 `master` 及重启本机桌面端常驻进程，待合入并重启 Electron/Swift 桌面壳后实机复验。
