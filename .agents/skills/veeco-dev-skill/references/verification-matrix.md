# Veeco 分层验证与自检矩阵

每次修改完成后，按改动范围依次执行对应核验。**除非用户明确说明「改了我来 review」或等价跳过要求，否则不得跳过自检与视觉 Review。**

## 1. 一键标准校验（本地与 CI 完全同源）

```bash
# 首次拉仓 / 确认本地钩子激活
bash scripts/setup-dev.sh

# 提交前增量快速检查（pre-commit 自动调用）
bash scripts/verify.sh --staged

# 推送前快速校验（含全量语法、卫生扫描、三端白名单一致性、版本同步、Node 单测）
bash scripts/verify.sh --quick

# 完整 CI 验证（含全量 Python unittest；推荐在提 PR 前必跑）
bash scripts/verify.sh --ci
```

### `scripts/verify.sh` 内建门禁清单
- **仓库卫生与脱敏门禁**：拦截 `.runtime/`、`*.sqlite3`、`xcuserdata`、`website/assets/` 修改、真实密钥/Token 模式与硬编码 `/Users/<non-demo>/` 个人路径。
- **三端静态白名单一致性**：核对 `static/index.html` 引入的顶层 `.js` / `.css` 在 `workbench/server.py`、`remote_access.py`、`cf_tunnel.py` 三处均存在。
- **版本单源一致性**：核对 `VERSION`、`desktop/electron/package.json`、`macos/ApliotApp/Info.plist` 版本号一致。
- **Skill 自检**：校验 `.agents/skills/veeco-dev-skill/SKILL.md` YAML frontmatter、内部相对链接零断链，以及 `.claude`/`.codex`/`.gemini` 软链指向正确。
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

## 4. 本机常驻服务与桌面打包健康检查

```bash
# 健康检查（含版本号）
curl -sf http://127.0.0.1:8765/health

# 只读数据库完整性检查
python3 -c "import sqlite3; c=sqlite3.connect('file:.runtime/workbench.sqlite3?mode=ro', uri=True); print(c.execute('PRAGMA integrity_check').fetchone())"

# macOS Electron 独立安装包构建校验
npm --prefix desktop/electron run dist:mac
```

- 修改 Python 后端代码后，重启本机独立守护进程并确认 `/health` 返回 `{"ok":true}`。
- 修改 Electron 打包配置后，确认 `desktop/electron/dist/mac-arm64/Veeco.app/Contents/Resources/backend/app.py` 存在且可独立运行。

## 5. 官网（`website/`）专项检查

- 确认 `git diff website/assets/` 为空（严禁修改原始套件）。
- 在桌面与移动端多断点检查布局、图片/图标加载与控制台零报错。

## 6. 交付汇报与留档要求

1. **区分证据类型**：明确列出「离线/合成回归」与「真机/常驻服务实测」结果；未做真机实测的外部能力如实标明。
2. **更新工程记录**：将关键取舍、踩坑、恢复办法与验证证据以独立碎片文件记录至 `docs/engineering-logs/YYYY-MM/YYYYMMDD-<slug>.md`（勿向历史只读归档追加）。
3. **同步规范**：若本次改动确立新长期约束，同步更新 `.agents/skills/veeco-dev-skill/references/project-norms.md`。
4. **分支与提交**：在独立分支 / Worktree 上以 Conventional Commits 提交干净变更；未获授权不强推 `master`。
