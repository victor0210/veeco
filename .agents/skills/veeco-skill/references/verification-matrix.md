# Veeco 分层验证与自检矩阵

每次修改完成后，按改动范围依次执行对应核验。**除非用户明确说明「改了我来 review」或等价跳过要求，否则不得跳过自检与视觉 Review。**

## 1. 基础静态与语法检查（改动代码必跑）

```bash
# Python 语法检查（覆盖改动文件）
python3 -m py_compile app.py workbench/*.py

# 前端 JS 语法检查
node --check static/*.js

# 若改动 Electron 或扩展或启动脚本
node --check desktop/electron/main.js
bash -n scripts/veeco-electron
```

## 2. 自动化单测与规则回归

```bash
# 后端全量单元测试
PYTHONPATH=. python3 -m unittest discover -s tests

# 周报与富文本规则单测
node --test tests/weekly_preview.test.cjs
```

## 3. UI / 交互 E2E 与专项回归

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
PYTHONPATH=. python3 tests/ui_model_params_smoke.py

# 6 分支进程级隔离并行全流程走查（输出 report.md / ai_review_brief.md / summary.json + 分支截图）
PYTHONPATH=. python3 tests/flow_review_parallel.py list
PYTHONPATH=. python3 tests/flow_review_parallel.py run --workers 6 --out /tmp/veeco-flow-review --fail-on p0
# 并行拉起隔离预置沙盒供人工或 AI 多视角实时走查（写 manifest.json，Ctrl-C 清理）
PYTHONPATH=. python3 tests/flow_review_parallel.py serve --branches all --out /tmp/veeco-flow-sandboxes
```

### UI 硬断言核对清单
- 零可见裸原生 `<select>`（全部走 `richPicker` + `#apPopover`）
- 会话内容区与输入卡左右缘水平对齐误差 `<= 1.5px`
- 零 console error / page error / CSP 违规
- 轮询定时器不被 Toast 等其他定时器清除
- 移动端 `390×844` 无横向溢出（`scrollWidth <= innerWidth`）

## 4. 真图视觉自检（Self-Review）

必须使用 `read_file` 亲自查看真实渲染截图，至少覆盖受影响场景的：
1. 桌面亮色模式
2. 桌面暗色 / Codex 皮肤
3. 弹窗 / 下拉弹层打开态
4. 移动端窄屏（`390×844`）

核查项：对齐、对比度、按钮与背景融洽度、文字截断/叠印、弹层定位与遮挡、热区大小。发现观感瑕疵当场修正并重截复核。

## 5. 本机常驻服务与数据库健康检查

```bash
# 健康检查
curl -sf http://127.0.0.1:8765/health

# 只读数据库完整性检查
python3 -c "import sqlite3; c=sqlite3.connect('file:.runtime/workbench.sqlite3?mode=ro', uri=True); print(c.execute('PRAGMA integrity_check').fetchone())"
```

- 修改 Python 后端代码后，必须重启独立常驻服务（`PPID 1`）并确认 `/health` 返回 `{"ok":true}` 且静态资源/API 已生效。
- 修改 Electron 桌面端后，按需运行 `npm --prefix desktop/electron run pack:mac` 并确认应用名/图标与进程正常。

## 6. 官网（`website/`）专项检查

- 确认 `git diff website/assets/` 为空（严禁修改原始套件）。
- 在桌面与移动端多断点检查布局、图片/图标加载与控制台零报错。

## 7. 交付汇报与留档要求

1. **区分证据类型**：明确列出「离线/合成回归」与「真机/常驻服务实测」结果；未做真机实测的外部能力如实标明。
2. **更新工程记录**：将关键取舍、踩坑、恢复办法与验证证据以独立碎片文件写入 `docs/engineering-logs/YYYY-MM/YYYYMMDD-<slug>.md`。
3. **同步规范**：若本次改动涉及新的长期约束，同步更新 `.agents/skills/veeco-dev-skill/references/project-norms.md`。
4. **本地提交**：检查 `git status -s` 无 `.runtime/` 或无关文件后，使用协作者本人 Git 身份执行本地 `git commit`（不主动 `git push`）。
