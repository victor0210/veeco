# 2026-12-10 · 会话标题与任务动态胶囊间距

- 分支 `feat/veeco-v0.3.0`
- 涉及 `static/views.js` 与 `tests/verify_in_app_task_island_ui.py`

## 原因与修复

顶栏局部更新会从面包屑和胶囊区域移除测量写入的 CSS 自定义属性。旧缓存仍保存相同数值，下一帧跳过写入，长标题便占用胶囊的空间。

局部更新保留这两处的运行时样式，测量直接对照当前属性。几何计算统一使用 CSS 像素，给标题和胶囊留出间隔。右侧面板压缩可用空间时，胶囊在可用范围内居中，标题按剩余宽度截断并保留完整提示。

## 验证

- `bash scripts/verify.sh --ci` 通过 579 项 Python 和 50 项 Node 测试。
- 修复前新增断言复现同窗口宽度下的标题重叠。修复后，专项 Playwright 验证覆盖 1440px 和 960px、125% 页面缩放、右侧面板、浅色／暗色／Codex、弹层，以及 390×844 移动视口。
- `npm --prefix desktop/electron run pack:mac -- --publish never` 生成 macOS arm64 的 `Veeco.app`。包内和源码 `views.js` 哈希一致。包内后端启动后，隔离端口的健康检查和 SQLite 完整性检查通过。专项 Playwright 使用包内后端与合成数据通过。
- 全站 `tests/ui_smoke.py` 在修复前后均于移动端等待旧 `chat` 选项时超时。
