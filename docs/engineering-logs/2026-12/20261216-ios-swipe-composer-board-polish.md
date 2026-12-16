# 2026-12-16 · iOS 整卡左滑推开、输入框垂直对齐与看板卡片化重塑

## 关键取舍

- **整卡左滑推开与无反弹手势（`InboxView.swift`）**：将水平边距（`16 pt`）移入左滑前景卡片内部，避免外层裁切在距屏幕左缘 `16 pt` 处形成突兀截断；以 `@State`（`offset` / `dragStartOffset` / `isDragging`）取代 `@GestureState`，消除抬手瞬间状态重置引起的回弹抖动；iOS 18+ 通过 `UIGestureRecognizerRepresentable`（`HorizontalSwipePanGesture`）接管水平 `UIPanGestureRecognizer`（`shouldRecognizeSimultaneouslyWith = false`，锁定水平速度门限），配合 `.snappy(duration: 0.18, extraBounce: 0)` 临界阻尼收尾；纵向滚动开始时经 `onScrollPhaseChange` 自动收起已展开行；单行操作按钮上限收紧至 3 枚（深色模式提升圆形底色对比度至 `0.14–0.22`）。
- **悬浮输入框几何对齐（`ChatTabView.swift`）**：主对话 `grokFloatingComposer` 与历史会话续问栏统一 `HStack(alignment: .bottom)`、`44×44 pt` 命中区配同心 `36×36 pt` 圆形按钮（距 `cornerRadius: 26` 胶囊外框 `8 pt` 等距），并将 `TextField` 设 `.padding(.vertical, 12)` 与 `.frame(minHeight: 44, alignment: .center)`，确保单行与多行末行文本中心始终与左右按钮中心（距底 `22 pt`）齐平；Bot 内联 `GoalTreeCardView` 显式传入 `GrokBotStyle.assistantCardFill` / `assistantCardStroke` 避免浅色白底融化。
- **看板分组画布与卡片化层级（`InboxView.swift` / `DeliveriesView.swift` / `DesignSystem.swift`）**：看板根背景切换为 `VeecoPalette.canvas`（`systemGroupedBackground`），与 `TaskDetailView` 等子页对齐；去除冗余尾部分隔线，统一采用 `VeecoPalette.surface` 圆角卡片（`16 pt` 圆角，轻量描边与浅色微投影）；顶部筛选改为轻量浅底胶囊（避免与 `已完成` 子筛选实心黑胶囊双重抢权重），「近期完成」保持 `50 pt` 紧凑单行卡，进行中/已暂停/专项卡片统一右上角等宽相对时间并升级 `5 pt` 圆角胶囊进度条。

## 真实踩坑与恢复办法

- **首版 `UIGestureRecognizerRepresentable` 编译报错**：SwiftUI 中 `UIGestureRecognizerRepresentable` 挂载接口为 `.gesture(_:)`，不接受 `simultaneousGesture` 或 `including:` 参数；改用 `.gesture(HorizontalSwipePanGesture(...))` 后由 `UIGestureRecognizerDelegate` 控制与 `ScrollView` / `NavigationLink` 的手势互斥。
- **真机窄屏按钮截断检查**：首轮 `iPhone 17e`（`390×844`）`已完成` 截图暴露未验收交付卡片底部 `"✓ 验收..."` 被代理名挤压截断；为 `PrimaryCapsuleButton`、`SecondaryCapsuleButton` 及 `DeliveriesView`「阅读全文」补充 `.lineLimit(1)`、`.fixedSize(horizontal: true, vertical: false)` 与 `.layoutPriority(1)` 后恢复完整显示。

## 验证证据

- **Xcode 模拟器构建**：`DEVELOPER_DIR=/Applications/Xcode.app/Contents/Developer xcodebuild -project ios/VeecoMobile/VeecoMobile.xcodeproj -scheme VeecoMobile -destination 'platform=iOS Simulator,name=iPhone 17 Pro' build` 零警告零错误通过（iOS 26.5 SDK，Swift 6）。
- **隔离合成后端视觉复核**：启动独立临时 Python mock 服务（未触碰 `.runtime/` 或 `8765`），分别在 `iPhone 17e`（`390×844` 浅/深色）与 `iPhone 17 Pro Max`（浅色）实拍检查看板全览、左滑展开态、`已完成`、`专项`、Bot 对话单行及多行输入态共 11 张截图，确认整卡推开无截断、暗色按钮清晰、输入框单/多行中心对齐及按钮零省略。
- **真实手势 XCUITest 验证**：通过临时 `XCUIApplication(bundleIdentifier: "com.veeco.mobile")` 测试用例在 `iPhone 17e` 模拟器上执行真实水平左拖、跨行互斥展开、点击删除弹框后取消、纵向滚动自动收起及点击闭合卡片进入详情，1 项测试全绿通过（`17.46s`）。未覆盖用户真机安装与物理触屏手感。
