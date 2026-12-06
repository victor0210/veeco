# 2026-12-06 · 多人协作治理体系升级（Worktree 隔离、门禁补漏、CI/Release 加固与日志拆分）

- **适用版本 / 分支**：`v0.1.2+` · `feat/collab-governance`
- **涉及模块**：`scripts/{verify.sh,setup-dev.sh,wt.sh,bump-version.py,release-prepare.py}`、`.githooks/{pre-commit,pre-push}`、`Makefile`、`workbench/browser_pool.py`、`.github/{CODEOWNERS,PULL_REQUEST_TEMPLATE.md,workflows/ci.yml,workflows/release.yml}`、`docs/`、`.agents/skills/veeco-dev-skill/`

## 关键取舍

| 取舍 | 原因与影响 |
| --- | --- |
| 日常 Worktree 迁出 `/tmp/veeco-<slug>` 至同级 `../veeco-worktrees/<slug>` | 避免 macOS 重启清空 `/tmp` 导致在途改动丢失；通过 `scripts/wt.sh` 自动分配确定性端口与 `APLIOT_BROWSER_PORT_OFFSET` |
| `workbench/browser_pool.py` 新增可选 `APLIOT_BROWSER_PORT_OFFSET`（默认 `0`） | 解决 `pool_root_for_store()` 仅隔离 profile 目录而未隔离 `9300–9304` CDP 端口的隐性碰撞；默认 `0` 零行为回归 |
| 拆分 1.12 MB `docs/产品工程记录.md` 为只读归档 + 按 PR 碎片目录 | 彻底消除多人并行 PR 在单文件尾部 100% 合并冲突；同时收紧 `verify.sh` 卫生扫描，仅豁免只读历史归档，新碎片强制脱敏 |
| 采用分层版本契约（方案 A）+ `bump-version.py --sync-all` 可选对齐 | 桌面核心组紧跟 `VERSION`，iOS/Android/Chrome 扩展保留各自商店发版节奏并遵循 2 个次版本 API 兼容窗口；`--sync-all` 仅同步展示版本而不覆写单调递增的 `CURRENT_PROJECT_VERSION` / `versionCode` |
| `.github/CODEOWNERS` 两阶段演进（阶段 A 分域个人账号 -> 阶段 B 组织 Teams） | 个人账号仓库下提前写入未创建的 Team slug 会导致 CODEOWNERS 静默失效；先补全所有关键路径分域规则，迁移组织后再一键切 Team |
| 统一发版辅助脚本 `scripts/release-prepare.py` 供本地与 CI 共用 | 解决 `release.yml` 缺乏 Tag 血缘校验、整份 `CHANGELOG.md` 灌入 Release Notes 以及缺少 Pre-release/RC 通道隔离的问题 |

## 真实踩坑与防回归措施

| 观察 | 根因与防回归措施 |
| --- | --- |
| 升级 `verify.sh --ci` 的 CSP/裸 `<select>` 检测时，宽泛正则对既有 `static/*.js` 产生 6 处误报 | 4 处为注释与默认参数 `style=''`（`a2ui.js`/`app.js`/`office.js`/`office_skins.js`），2 处为 `richPicker` 工厂内部隐藏 `<select>`（`views.js`）；已精准化 diff 增量正则并补充 `/* select: richPicker */` 锚点，同时新增 `data:`/`blob:` URL 检测 |
| 原 `verify.sh` 仅编译 `workbench/*.py`，漏检 `workbench/application/im/*.py`、扩展 JS、云中继 MJS 及 `relay/relay.test.mjs` | 已改为递归 `find workbench scripts -name '*.py'`，补全 `extensions/veeco-tab-bridge/*.js`、`relay/*.mjs` 语法检查与 `node --test relay/relay.test.mjs` |
| 原文档多处写死单一维护者 Git 提交作者 | 已清理全仓文档中的硬编码个人提交作者，改为协作者本人 Git 实名配置并在 `setup-dev.sh` 增加空身份提醒 |

## 验证证据

- **离线 / 自动化回归**：
  - 新增 `tests/test_collab_governance.py`（8 项测试）覆盖 `pre-commit` 主干拦截、`pre-push` 主干与分支名校验、`verify.sh` 递归编译/扩展校验/CSP 与裸 `<select>` 拦截、`setup-dev.sh` 空作者提醒、`wt.sh` 全生命周期、`release-prepare.py` 标签分类与当期 Changelog 提取、`bump-version.py --sync-all` 保护商店构建号；
  - 新增 `tests/test_browser_pool.py::test_browser_port_offset_isolates_worktree_cdp_ports` 覆盖 CDP 端口偏移与非法值安全回退；
  - 全量执行 `bash scripts/verify.sh --ci`（含 `tests/weekly_preview.test.cjs`、`relay/relay.test.mjs` 与全部 Python unittest）全绿通过。
- **待仓库管理员手工确认**：远端 GitHub `Settings -> Branches / Rulesets` 需核对启用 `verify`、`pr-title`、`pr-governance` 为必选检查并开启 `Require review from Code Owners` 与 `Automatically delete head branches`。
