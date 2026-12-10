# 2026-12-09 · 白色主题移除顶栏 Bot 宠物灯光与环境光晕

## 背景与问题

在浅色（白色）主题下，Bot 页面顶栏居中的宠物胶囊（`.bot-tb-pill`）及其容器伪元素（`.tb-crumb::before` / `.bot-v4-top-left::before`）仍渲染了暗色氛围用的暖色径向灯光与宽幅水平光晕，在纯白/浅灰顶栏上显得脏灰突兀，且大左右内边距压缩了标题栏可拖拽区域。

## 关键改动

- `static/app.css`：
  - 将宽幅环境光晕（`::before` 的 `radial-gradient` 及悬停/聚焦增强态）严格限定在 `html[data-theme="dark"]` 与 `.skin-codex` 暗色皮肤下生效；白色主题下不生成伪元素光晕。
  - 将 `button.bot-tb-pill` 基础样式收口为纯透明背景（`background: transparent; box-shadow: none`）与紧凑左右内边距（`16px / 22px`），保留窗口拖动空间，且悬停显现重命名图标时按等宽补偿（`-18px`）确保头像零位移；暗色主题下完整保留原有底部向上聚光灯、环境泛光与响应式宽幅光带。
- `tests/verify_bot_header_stability_ui.py`：
  - 补充亮/暗主题与 390×844 移动端顶栏宠物灯光断言：校验暗色主题保留 `radial-gradient` 灯光与光晕；白色主题静态与悬停态均无背景灯光、无 `::before` 伪元素光晕、胶囊保持紧凑宽度且悬停不引起头像左移。

## 验证结果

- 离线 Playwright 回归：`PYTHONPATH=. python3 tests/verify_bot_header_stability_ui.py` 全项通过（含亮/暗 1440、1024/2048、macOS 75%/100%/125% 缩放与全屏、390×844 亮/暗移动端）。
- 真图复核：已检查 `03_light_1440_bot.png`、`01_dark_1440_bot.png`、`05_mobile_390_light_bot.png`，白色主题桌面端与移动端顶栏宠物均无灯光/光晕，暗色主题灯光效果保持不变。
- `scripts/verify.sh --ci`：卫生检查、白名单一致性、版本同步、Python/JS 语法及全部 Node 测试通过；Python 单测 566/567 通过（仅既有无关用例 `test_relay_tunnel.py:255` 失败）。
- 真机静态资源核验：`http://127.0.0.1:8765/app.css` 已直接读取磁盘最新样式，无需重启后端服务（前端页面刷新即可生效）。
