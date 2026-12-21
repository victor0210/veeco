# 2026-12-20 · veeco桌面权限：Live Stage 物理键鼠精准区分（Tier 1）与 DriverKit 虚拟外设备选预案（Tier 2）

- **关键词 / 记忆索引**：`veeco桌面权限`
- **适用版本 / 分支**：`v0.7.0` · `feat/veeco-v0.7.0`
- **涉及模块**：`workbench/macos_screen_helper.swift`、`workbench/remote_screen.py`、`tests/test_v070_live_stage.py`

## 1. Tier 1（已落地，零驱动）

不引入任何内核/系统扩展，基于公开 `ScreenCaptureKit` + `CGEvent` 实现 Skypro 中最具实用价值的工程兜底能力：

1. **合成事件打标**：所有由 `veeco-screen-helper` 发出的 `CGEvent` 均通过 `postSyntheticEvent` 写入 `eventSourceUserData = VEECO_SYNTHETIC_EVENT_TAG (0x56454543)`。
2. **被动物理 HID 监听（`PhysicalHidMonitor`）**：在 `input-loop` 独立线程挂载 `.listenOnly` `CGEventTap`（无权限时优雅降级 `tap_active: false`，不崩溃、不阻塞）：
   - 过滤 `eventSourceUserData == 0x56454543` 及 `eventSourceUnixProcessID > 0` 的所有进程注入事件（彻底隔离 Veeco、Pilot 与 `cua-driver`）。
   - 仅真实物理鼠标移动（位移 `> 28pt`）、物理点击/拖拽/滚轮、物理按键更新 `lastPhysicalInputTs`。
   - 当用户显式开启 `local_yield: true` 且 `tap_active == true` 时，仅本机实体键鼠操作会触发礼让暂停，杜绝 Pilot 自中断。
3. **本机实体 `Esc` 急停 Pilot**：无论 `local_yield` 是否开启，在 Pilot 运行期间监测到 `physical_esc_count` 增长（无 Cmd/Option/Ctrl 修饰的纯实体 `Esc`），`_still_owned()` 立即返回 `False` 并标记状态 `stopped_physical_esc`。
4. **断连/空闲防卡修饰键**：
   - `input-loop` 后台 3 秒看门狗：若存在脏状态（`mouse_down`/`mouse_drag`/`drag`/`key`/`hotkey` 未配对释放）且超过 15 秒无新事件，自动调用 `releaseAllModifiersAndButtons()` 释放 `54, 55, 56, 58, 59, 60, 61, 62` 与 `leftMouseUp`。
   - `SIGINT`/`SIGTERM`/EOF 退出时通过 `defer` 触发一次性清理。
   - `stop_pilot` 与 `_cleanup_session_resources` 优先复用常驻 `input-loop` 下发 `release_modifiers`，失败再回退单次子进程。

## 2. Tier 2 完整预案（按需启用：`Karabiner-DriverKit-VirtualHIDDevice` 虚拟键鼠后端）

> 本节为后续遇到兼容瓶颈时的可快速调出实施方案，检索关键词：`veeco桌面权限`。当前默认保持关闭（零额外驱动依赖）。

### 2.1 何时启用

仅当以下常规 `CGEvent` 无法满足的合法场景出现时启用：

- 虚拟机客户端（Parallels Desktop / VMware Fusion / UTM）内键鼠穿透、长按连发或相对位移异常。
- RDP / VNC / 远程串流客户端吞掉用户态合成 `CGEvent`。
- 依赖底层 `IOHID` 原始事件的全屏 SDL/Electron 应用或游戏忽略 `CGEvent.post(tap: .cghidEventTap)`。

### 2.2 架构设计（可插拔输入后端）

```text
RemoteScreenManager (workbench/remote_screen.py)
  └─ InputBackend (env: VEECO_INPUT_BACKEND=cgevent|virtual_hid, 默认 cgevent)
       ├─ cgevent（默认）: veeco-screen-helper input-loop -> CGEvent (0x56454543)
       └─ virtual_hid（可选）: Unix Domain Socket (/var/run/veeco-vhid.sock)
            └─ root LaunchDaemon 桥接进程 (veeco-vhid-bridge)
                 └─ Karabiner-DriverKit-VirtualHIDDevice (Apple 公证内核虚拟键鼠驱动)
```

- **采集层保持不变**：继续使用公开 `ScreenCaptureKit` + VideoToolbox H.264，**不引入私有 `SkyLight` API**。
- **自动降级**：若 `VEECO_INPUT_BACKEND=virtual_hid` 但 `/var/run/veeco-vhid.sock` 不存在或守护进程未就绪，自动回退 `cgevent` 并在 `/health` 标注当前输入后端状态。
- **与物理设备隔离**：虚拟键鼠设备天然拥有独立发送通道，与物理 HID 设备状态分离；断连/异常退出同样必须同步复位全部修饰键与按键位图。

### 2.3 本机启用步骤清单（macOS）

1. 安装官方公证驱动包：`pqrs-org/Karabiner-DriverKit-VirtualHIDDevice`（独立 DriverKit pkg，无需关闭 SIP）。
2. 打开 **系统设置 → 通用 → 登录项与扩展 → 驱动程序扩展**，批准 Karabiner VirtualHIDDevice 系统扩展。
3. 在 **系统设置 → 隐私与安全性** 中确认已授予 **辅助功能** 与 **输入监控**（供桥接进程与被动监听使用）。
4. 部署 root `LaunchDaemon` plist（例如 `/Library/LaunchDaemons/local.veeco.vhid.plist`），启动 `veeco-vhid-bridge` 并监听 `/var/run/veeco-vhid.sock`（权限限定当前桌面用户可访问）。
5. 为 `local.apliot.server` 配置环境变量 `VEECO_INPUT_BACKEND=virtual_hid` 并重启服务端验证。
6. 停用回滚：移除环境变量或卸载 `LaunchDaemon` 即可秒回默认 `cgevent` 后端，不影响历史会话数据。

### 2.4 安全与能力边界

- **仅用于合法的应用 / VM / 全屏输入兼容**。
- **不引入私有 `SkyLight` 绕过防截屏窗口**（`sharingType = .none`）。
- **不用于绕过 macOS 系统级 TCC 隐私授权弹窗、Keychain / Touch ID 或 CAPTCHA / 反机器人校验**。
- 若偶发需要在远程处理 macOS 系统级授权或登录界面弹窗，优先使用 Apple 官方签名白名单内的 **macOS 屏幕共享（Screen Sharing / VNC）**（搭配 Tailscale / WireGuard 私有组网）。

## 关键取舍

| 取舍 | 原因与影响 |
| --- | --- |
| Tier 1 先行、Tier 2 仅沉淀预案 | 零驱动即可解决 Pilot 误自停、实体 Esc 急停和卡修饰键问题；避免提前背负 DriverKit 安装与 root 守护进程维护成本 |
| 被动 `.listenOnly` tap 而非拦截式 tap | 不阻断物理事件链路，权限缺失时自动降级，零输入延迟风险 |
| `eventSourceUserData` + `eventSourceUnixProcessID > 0` 双重过滤 | 同时排除 Veeco 自身和外部自动化工具（如 `cua-driver`）的合成事件 |

## 验证证据

- **离线 / 自动化回归**：见提交验证记录（`tests/test_v070_live_stage.py`、`tests/test_v070_subagents_and_pilot.py`、`tests/test_p2p_tunnel.py`）。
- **本机编译与 smoke 实测**：通过 `veeco-screen-helper` `input-loop` 下发 `{"kind":"hid_status"}` 验证返回结构与退出清理。
