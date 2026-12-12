# 2026-12-10 · 修复左下角快捷设置「版本动态 · What's new」二级浮层持续闪烁

- **适用版本 / 分支**：`v0.3.0` · `feat/veeco-v0.3.0`
- **涉及模块**：`static/app.js`、`static/app.css`、`static/app_update.js`、`static/views.js`、`tests/test_settings_flyout_no_flicker.py`、`tests/verify_settings_flyout_no_flicker_ui.py`

## 关键取舍

| 取舍 | 原因与影响 |
| --- | --- |
| 将 `refreshSettingsQuickMenuInPlace()` 由整棵 `pop.innerHTML` 重建改为 `data-sqm-slot` 细粒度按需差分更新 | 保持 `#apSettingsQuickMenu`、`.ap-sqm-card`、`#apSettingsQuickFlyout` 与全部按钮节点引用恒定，多任务并发运行与高频轮询/Token 跳字时零 DOM 销毁、零焦点与 `:hover` 丢失 |
| 将 `.ap-sqm-flyout` 入场动画收敛至 `.ap-sqm-flyout.is-open.is-entering` 并在 `animationend` 后移除 `.is-entering` | 仅在二级浮层由闭合首次切换至展开时播放一次 `0.12s` 弹出过渡，任何后续就地数据刷新绝不重播 `opacity: 0 -> 1` 动画 |
| 在一级卡与二级浮层 `8px` 间距处补充 `.ap-sqm-gap-bridge` 透明悬停桥并优化点击固定语义 | 消除跨栏斜向移入时的 `pointer-events: none` 空隙断触闪烁，支持悬停展开后首次点击就地固定（Pin）、再次点击关闭且抑制子元素微移反弹 |
| 同步修正存在新版本时二级浮层版本号抬头展示（`Veeco v<latest>` + `当前 v<current>`） | 避免浮层正文展示新版本 Release Notes 时标题仍显示旧版本号造成理解错位 |

## 真实踩坑与恢复办法

| 观察 | 根因与防回归措施 |
| --- | --- |
| 后台有多个任务运行（高频轮询 `/api/state` 与 `shell()` / `setConnectionState()`）时，左下角快捷设置右侧的「版本动态 · What's new」二级浮层每隔 1–2 秒持续闪动 | `shell()` 与 `setConnectionState()`（未做状态签名去重）每次轮询都会调用 `refreshSettingsQuickMenuInPlace()` 全量覆盖 `pop.innerHTML`，而 `.ap-sqm-flyout` 直接绑定了 `animation: ap-sqm-pop-in`，每次节点重建均重播 `opacity: 0; translateY(4px) scale(0.985)` 入场动画。已通过 `data-sqm-slot` 细粒度更新、`setConnectionState` 签名去重、`.is-entering` 单次动画门控及 Playwright `animationstart === 0` 硬断言锁死 |

## 验证证据

- **离线 / 自动化回归**：
  - `python3 -m unittest tests/test_settings_flyout_no_flicker.py tests/test_unified_rail_and_settings_menu.py` 通过
  - `PYTHONPATH=. python3 tests/verify_settings_flyout_no_flicker_ui.py` 与 `PYTHONPATH=. python3 tests/verify_unified_rail_and_settings_menu_ui.py`（覆盖 12 轮连续 `shell()`/`setConnectionState()`/`refresh()` + 实时 Token 与下载进度跳变下 `sameFlyNode === true`、`animReplays === 0`、`8px` 桥接区悬停保持、点击固定与亮/暗/窄屏真图自检）通过
  - `bash scripts/verify.sh --ci` 全量静态与单测门禁通过
- **真机 / 常驻服务实测**：静态资源由本机常驻服务实时提供并完成 `/health` 健康校验（与离线沙盒回归分别记录）
