# 2026-12-13 · 手机底栏 Bot 图标

- 适用分支 `feat/veeco-v0.3.0`
- iOS 使用 `BotTab.imageset` 模板矢量图，Android 使用 Compose `ImageVector`，手机 Web 使用独立的 `ICONS.mobileBotTab`。三端按同一 24 单位画布绘制圆角脸、天线和微笑，颜色跟随原生标签或网页当前文字色。
- 原 `ICONS.botNav` 还用于抽屉和其他页面。仅在 `renderMobileTabbar()` 替换中间的图形引用，保留两侧图标、角标、标签、热区及页面切换逻辑。

## 验证

- Xcode 26.6 构建 iOS Simulator Debug 成功。在隔离的 iPhone 17 Pro 模拟器（iOS 26.5）检查浅色、深色截图。临时 XCUITest 点击 Bot 后验证底栏隐藏，再点击「返回看板」确认看板选中。
- Android SDK 35 与 JDK 21 执行 `./gradlew --offline :app:assembleDebug` 成功。在 Android 15 模拟器安装 APK，核对浅色、深色截图，点击 Bot 进入聊天再返回看板。
- Playwright 使用合成数据，覆盖 320、390、430 像素宽度和浅色、深色、Codex 皮肤。九组检查均可进入 Bot 并返回。390×844 下，改前改后三个按钮、图标与文字的边界框一致，Bot 图标保持 20×20 像素。桌面与移动端的 `verify_unified_rail_and_settings_menu_ui.py` 通过。
- `verify_mobile_redesign_ui.py` 新增底栏断言通过，后续聊天输入区实测 138px，未达到原断言 220px。`ui_smoke.py` 等待桌面 `#officeNav` 超时。用改前代码及相同工作区已有变更复跑，两处均可复现，保留原断言和布局。
- 暂存区导出后独立重建，两端 Debug 均通过。最后一次标准 `bash scripts/verify.sh --ci` 的 71 项 Node 测试通过，Python 971 项中 970 项通过。唯一报错来自 `test_mobile_lite_snapshot_bot_group_and_bot_thread_etags`，归档任务缺少 `delivery_excerpt`。在改前版本单独复跑得到相同的 KeyError，未改动快照接口。
