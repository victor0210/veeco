# 移动端 Bot 头像与数据加载性能优化

此前 iOS 端缺少 PC 端 20 套 `closeup-*` 人物特写 PNG 头像资源与 27 色板映射，统一回退到矢量几何脸形且首轮同步存在串行瀑布与冗余负载。在既有的特写资源包、圆角矩形框、gzip 与 `lite=1` 基础上，本轮继续消除了以下延迟与体积瓶颈：

1. **连接与探测复用**：将 `/health` 探活从临时 `URLSession` 迁入 `VeecoAPIClient.apiSession`，首包探测即预热 TCP+TLS Keep-Alive 复用池，避免紧随其后的 `/api/state` 与会话同步重走 TLS 握手。
2. **并行首轮拉取与去重**：`performRefresh` 发起 `/api/state?scope=mobile&lite=1` 时同步并行发起 `loadActiveBotThread()`（带 `If-None-Match` ETag 校验），并通过 `inFlightBotThreadIDs` 避免冷启动重复请求。
3. **精简 `lite=1` 快照**：跳过移动端未消费的 `task_turn_changes` 全表聚合与 `classify_task_semantic_kind` 循环；省略 `tasks[].model_params`、`bot_group.members` 的 `private_context`/`summary_panel` 等桌面专用大字段；`tips` 仅返回启用条目并去掉重复 `advice` 列。
4. **流式与色板对齐**：`ChatTabView` 将消息流容器切换为 `LazyVStack` 且仅基于可见消息切片收集画廊索引，同时对齐色板第三行 `#58a0a8` 与 `mist` 顺序。
5. **长会话缓存一致性与图片异步缓存**：修复 `WorkbenchStore.persistLocalCache` 在截断超过 40 条消息的 Bot 会话时未同步清除对应 `botThreadETags` 导致的冷启动 `304` 丢历史问题；将 `RemoteImageCache` 升级为内存 + 64MB 磁盘 LRU 缓存、`inFlight` 请求去重与后台线程 `preparingForDisplay()` 解码（解绑时同步清理）；专职 Bot 会话同步接口 `/api/bot/group/members/<id>/thread?lite=1` 支持省略冗余 `member` 对象。

回归覆盖 `tests/test_speed_and_scheduling.py`（含 `lite=1` 精简字段、专职 Bot 会话 `?lite=1` 与 `ETag` 304 断言）及 Xcode 26.6 iOS Simulator 构建与 `Assets.car` 资源包校验。
