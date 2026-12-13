# 2026-12-13 · 手机底栏三枚可爱双态图标（嫩芽小精灵套装）

- 适用分支 `feat/veeco-v0.3.0`
- 按用户定稿将手机端底部 Action Bar 三枚图标整体升级为圆润可爱平面套装，彻底替换旧版机器人与工具风系统图标：
  - **看板**：圆润软萌夹板（未选中线框 / 选中实心 `evenodd` 勾选镂空）
  - **Bot**：原创 **嫩芽小精灵**（头顶双叶嫩芽 + 胖圆轮廓 + 低眼位豆豆眼与治愈微笑，未选中线框 / 选中实心 `evenodd` 镂空）
  - **工作台**：胖圆软滑块卡（双行圆轨与圆钮，选中/未选中 1:1 对齐）
- **跨端矢量实现**：全部 6 枚 24×24 资产均采用纯路径 `M/H/V/L/C/Z` 与 `fill-rule="evenodd"`（零 `<mask>`、零 `<defs>`、零内联样式），避免 iOS `actool` 栅格化异常、Android Compose 兼容问题及 Web 多实例 ID 冲突。
  - **iOS**：`ios/VeecoMobile/Assets.xcassets/` 同步 6 个通用模板矢量 `.imageset`（`BoardTab` / `BoardTabSelected`、`BotTab` / `BotTabSelected`、`WorkbenchTab` / `WorkbenchTabSelected`），`ContentView.swift` 按 `selectedTab` 动态切换选中/未选中资源，保留 `.badge()`、`.tint(.primary)` 与触感反馈。
  - **Android**：`MainActivity.kt` 将 `MainTab` 扩展为 `icon`（未选中）与 `selectedIcon`（选中）双 `ImageVector`（`PathFillType.EvenOdd`），在 `NavigationBarItem` 中按 `selected` 切换，保留 `BadgedBox` 角标与 M3 指示器。
  - **手机网页**：`static/views.js` 新增 6 个独立 `ICONS.mobile*Tab*` 矢量（每条路径显式声明 `fill`/`stroke`，无需修改 `static/app.css`，不动桌面端图标），`static/mobile_codex.js` 在 `renderMobileTabbar()` 按 `isAct` 切换。

## 研发验证

- **iOS**：Xcode `xcodebuild` 构建 `Debug-iphonesimulator` 成功（`Veeco.app`），`xcrun assetutil --info Assets.car` 核验全部 6 组资产均产出 `1x (24×24)` / `2x (48×48)` / `3x (72×72)` 与 `Vector` 表示。
- **Android**：Android SDK + JDK 21 执行 `./gradlew --offline :app:assembleDebug` 成功，核验 `app-debug.apk` DEX 已包含全部 6 枚新矢量路径。
- **手机网页**：`node --check static/views.js static/mobile_codex.js`、`bash scripts/verify.sh --quick` 全部通过；Playwright `390×844` 亮/暗双色实测看板 ↔ 工作台双态图标切换、20×20 边界框、Bot 全屏隐藏底栏均无报错。
