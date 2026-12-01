# Veeco Tab Group Bridge（本机 Chrome 双向标签组扩展）

参考 BaoCode 专属标签组隔离模型，让 Veeco 直接复用你日常 Chrome / Edge / Brave / Arc 的真实渲染与登录态，同时严格隔离个人其他标签页。

## 安装（30 秒一次性完成）

1. 在日常浏览器打开 `chrome://extensions`（Edge 为 `edge://extensions`）。
2. 开启右上角「开发者模式」。
3. 点击「加载已解压的扩展程序」，选择本目录 `extensions/veeco-tab-bridge`。
4. 扩展会自动连接本机 Veeco（`ws://127.0.0.1:8765/api/browser/ext/ws`）。

## 隐私与隔离边界

- 不申请 `cookies` 或 `<all_urls>` 全局权限。
- 仅操作名为 `Veeco · *` 的专属彩色标签组（Agent 后台 `active: false` 新建的标签，或你点击扩展按钮主动共享进组的标签）。
- 个人其他标签页对 Veeco 和 Agent 完全不可见、不可操作。
- 点击「移出共享组」即刻撤销授权，无需关闭网页。
