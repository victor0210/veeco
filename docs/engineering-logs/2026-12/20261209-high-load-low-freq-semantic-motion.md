# 2026-12-09 — 高并发列表行满帧完整周期语义动画与长间隔冷却

## 背景与现象

1. 在多会话并发优化（`data-running-load="high"`）首版中，非悬停/非选中列表行语义图标统一退化为整图标 `ap-soft-pulse` 呼吸，视觉过于简陋。
2. 第二版引入 `steps(...)` 低帧率步进微动并隐藏二/三幕切换后，虽降低了重绘，但因步进跳帧（相当于降渲染帧率）反而显得卡顿且内容偏单薄；真正需要的不是降低渲染帧率，而是**保持满帧顺滑（60/120Hz 缓动）播完一次完整的 SVG 语义动画，之后间隔较久（~8.2–8.9s）再执行下一轮**。

## 关键改动

1. **高并发满帧周期语义动画（`static/app.css`）**：
   - 彻底移除全站高并发态的 `steps(...)`（含 10 类语义图标、左侧 4 点矩阵 `sb-dot-matrix-lo` 及 `.bg-st-ico.is-running` 圆环），恢复原生满帧平滑缓动（`cubic-bezier` / `ease-in-out` / `ease-out` / `linear`）；
   - 统一采用 **`12s` 周期 = `~3.1s–3.8s` 完整多幕流畅演出 + `~8.2s–8.9s` 静息冷却**：
     - `think`（4 元素星芒旋转 + 副星闪烁 + 光环扩散 + 轨道星点）；
     - `search`（Act 1 放大镜 8 字扫视 + 目标锁定 → Act 2 雷达波纹 + 360° 扫描）；
     - `code`（Act 1 `>_` 光标闪烁 → Act 2 `</>` 依次弹出 → Act 3 三行代码左向右展开）；
     - `browser`（Act 1 游标巡航 + 点击水波纹 → Act 2 进度条展开 + 卡片上浮）；
     - `edit`（Act 1 钢笔书写 + 笔尖闪点 → Act 2 diff 补丁条展开）；
     - `book`（Act 1 双页翻动 → Act 2 阅读扫描行 + 书签点亮）；
     - `tool`（Act 1 扳手摇动 + 火花 → Act 2 齿轮旋转 + 核心呼吸）；
     - `organize`（Act 1 2×2 方格换位菱形旋转 → Act 2 均衡器律动）；
     - `verify`（护盾扫描线 + 勾选点亮回弹）；
     - `reply`（三点双轮顺滑弹跳波纹 + 清晰静息态）；
   - 所有线条展开均以精确 SVG 用户坐标 `transform-origin` + `scaleX` / `opacity` 替代 `stroke-dashoffset`（高并发重置 `stroke-dasharray: none; stroke-dashoffset: 0`），100% 保持 GPU 合成器路径、零主线程描边重绘风暴。
2. **4 相位错峰轮播（`static/bot.js` + `static/app.css`）**：
   - `_botHashPhase()` 由 `% 3` 扩展为 `% 4`（`is-phase-0..3`），在高并发 `12s` 周期上对应 `0s / -3s / -6s / -9s` 错相，同一时刻仅约 1/4 行在顺滑演出，其余行平静静息后依次接力；悬停/选中单行即时升频为连续动画，失焦（`html.is-win-unfocused`）与 `prefers-reduced-motion: reduce` 仍自动暂停/关闭。
3. **专项回归与视觉自检（`tests/verify_bot_high_load_motion_ui.py`）**：
   - 校验高并发下全部 10 类语义图标（`search`/`browser`/`code`/`think`/`verify`/`edit`/`reply`/`book`/`tool`/`organize`）与分组圆环均无 `steps(`、周期 `>= 10s`、多幕子节点均处于激活态、零 `stroke-dasharray`/`stroke-dashoffset` 重绘、4 相位延迟准确、90ms 短间隔连续采样存在真实平滑插值位移、悬停升频、失焦暂停与 `prefers-reduced-motion` 关闭，并产出暗/亮任务栏与 `390×844` 移动端截图。

## 验证结果

- **离线/合成回归**：
  - `PYTHONPATH=. python3 tests/verify_bot_high_load_motion_ui.py`：全部 10 类语义图标实测通过（含暗/亮/移动端截图视觉核验，水平溢出 `<= 1px`）。
  - `bash scripts/verify.sh --ci`：仓库卫生、静态白名单、版本同步、91 个 Python 与 39 个 JS/MJS 语法、全部 Node 测试通过；576 个 Python 单测中 574 项通过，2 项失败为 `dev/pc` 工作区既有无关回归（`test_bot_rail_search.py` 与 `test_work_tracks.py`）。
- **真机/常驻服务实测**：
  - 验证本机 `http://127.0.0.1:8765/health` 健康（`v0.1.2`），`/app.css` 与 `/bot.js` 已实时下发最新规则（`Cache-Control: no-cache`，含 `lo-sr-scan` 周期关键帧与 `% 4` 错相）。
