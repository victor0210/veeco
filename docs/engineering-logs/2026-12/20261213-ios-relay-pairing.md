# iOS 云中继配对地址校验

模拟器两次请求中继根路径 `/api/pair` 均收到 404。中继根路径的 `/health` 描述服务本身，旧版 iOS 看到 `ok=true` 就选中并缓存该地址。完整节点路径的健康响应与目标 Mac 一致。原始地址是如何进入配置的，现有日志不足以确定。

- iOS 在新配置保存前和旧地址进入候选列表前校验内置中继的节点路径，保留合法的其他通道。仅剩失效地址时引导用户从 Mac 重新导入 Veeco App 绑定链接。
- 启动和重连共用同一探测实现。拒绝中继自身、空响应及非 JSON 响应。中继 GET 请求超时设为 5 秒，超时最多再试一次。只向本轮选中的地址发送一次配对请求，收到会话再同步。
- macOS 可按 `tests/ios_relay_pairing.swift` 首行命令运行地址、链接和健康响应回归。模拟器需要使用 Xcode 本地签名验证钥匙串会话恢复。首次关闭签名的试验在重启后回到配对页，签名版通过重启复测。

使用独立模拟器、临时数据库、本地 Node 中继和 Python 隧道进行验证。中继根地址没有收到配对 POST。完整节点路径的配对、移动端状态读取和冷启动后状态读取均返回 200，临时库仅新增一个会话。真实桌面配对码未使用。深色小屏检查发现新按钮前景色与背景重复，改为随系统背景色切换文字颜色。

全仓检查的 Node 测试通过。Python 974 项中，`test_mobile_lite_snapshot_bot_group_and_bot_thread_etags` 因归档任务缺少 `delivery_excerpt` 报错，未修改的基线 `0cfc66d` 单独运行同样报错。此次不改无关的归档任务快照契约。

- 后续收口：iOS 选路失败改按确定性优先级（`invalidRelay > offline > timedOut > unavailable`）上报并归一化 `--veeco-sim-remote`；本机签名团队移入 gitignored `ios/VeecoMobile/LocalSigning.xcconfig` 保持 `project.pbxproj` 干净；Mac 端 `workbench/server.py` 拦截裸内置中继域名覆盖并回退实时 `relay_pub`（`tests/test_relay_tunnel.py` 5/5 通过）；Android `Models.kt`/`ConnectionManager.kt`/`VeecoAPIClient.kt`/`OnboardingScreen.kt` 同步齐平并通过 `:app:compileDebugKotlin`。
