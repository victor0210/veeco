# 2026-12-10 · 顶栏探头小动物干活动画底部穿帮修复

- **适用版本 / 分支**：`v0.1.x` · `dev/pc`
- **涉及模块**：`static/app.css`、`tests/verify_bot_mascot_work_motion_and_no_flash_ui.py`

## 问题背景

顶栏探头近景小动物（如 `Tiki` / `closeup-otter`）在干活态（`code`、`search`、`browser`、`verify`、`think`、`dispatch`、`celebrate`、`attention`）及悬停叠加态演出倾斜/轻跳时，由于：

1. 底部留量不足且旋转支点偏高，旋转 ±4° 与向上位移叠加后，半身贴纸的平直底部切口会上翘脱离顶栏底部分隔线，露出斜角缝隙（“穿帮”）；
2. 近景贴纸 `img` 原本采用四边对称圆角裁剪，底部圆角会在侧倾时加速暴露切口；
3. 伴随小动效点（`.bot-tb-work-fx`）贴近耳朵内侧，小动物右倾时微光点压在右耳轮廓上。

## 关键改动

1. **加深底部埋入与贴底旋转支点（`static/app.css`）**：
   - `.bot-tb-mascot-wrap.is-closeup` 与 `.bot-tb-pill-svg.bot-closeup-avatar` 调整为 `39×39px`、`margin-bottom: -6px`，`transform-origin: 50% 100%` 贴紧底边，确保静息与悬停（`translateY(-1.5px)`）叠加最大倾角/上跳帧时，底部轮廓仍完整埋入 `button.bot-tb-pill`（`height: 38px; overflow: hidden`）底边之下，同时顶部留出耳朵安全余量不裁切。
   - `.bot-tb-pill-svg.bot-closeup-avatar > img` 改为 `clip-path: inset(2% 2% 0% 2% round 18% 18% 0 0)`，仅修齐顶/侧边框痕迹，底边保持满宽直角不露缺口。
   - 8 套 `bot-tb-work-*` 关键帧收紧向上位移（上限 `-1.5px`）与倾角幅度（上限 `±4deg`），并用下蹲蓄力 + 舒展回弹保持生动节奏且零露底。
   - `.bot-tb-mascot-wrap.is-closeup > .bot-tb-work-fx` 外移至 `top: 4px; right: -6px`，避免压在右耳轮廓上。
2. **25 帧×8 模式几何防穿帮自动审计（`tests/verify_bot_mascot_work_motion_and_no_flash_ui.py`）**：
   - 新增步骤 `5b`，在静息态与悬停态下遍历全部 8 种 `data-bot-work-mode`、每种采样 25 帧（`0%..100%`），通过实时计算 `DOMMatrix` 变换后的底边左右角点与顶/左边角点，强制断言所有帧满足底部埋入深度 `>= 0.8px`、顶部/左侧零裁切，且 `.bot-tb-work-fx` 不与耳廓重叠，并产出 `search`/`celebrate` 峰值帧真图复核。

## 验证证据

- **离线 / 自动化回归**：
  - `PYTHONPATH=. python3 tests/verify_bot_mascot_work_motion_and_no_flash_ui.py`：通过（8 模式 × 25 帧静息与悬停几何防穿帮审计全过，暗/亮/`390×844` 移动端真图核验零露底零裁切）；
  - `PYTHONPATH=. python3 tests/verify_bot_header_stability_ui.py`：通过（`0.0px` 标题栏/侧栏/控件漂移）；
  - `PYTHONPATH=. python3 tests/verify_in_app_task_island_ui.py`：通过；
  - `PYTHONPATH=. python3 tests/verify_bot_thinking_animation_ui.py`：通过；
  - `bash scripts/verify.sh --quick`：通过（Hygiene / CSP / 静态白名单 / 91 Python + 39 JS 语法 / 全部 Node 单测通过）。
- **真机 / 常驻服务实测**：
  - 本机常驻服务 `http://127.0.0.1:8765/health` 健康（`ok: true`），`http://127.0.0.1:8765/app.css` 已直出最新样式（纯静态 CSS 改动无需重启后端进程，桌面端刷新即刻生效）。
