# 2026-12-09 · 20 款近景 Bot 头像构图上移与头部放大填充优化

- **适用分支**：`dev/pc`
- **涉及模块**：`static/bot.js`、`static/app.css`、`tests/verify_bot_group_ui.py`

## 关键改动

| 改动点 | 说明与影响 |
| --- | --- |
| 为近景头像容器透传 `data-bot-shape` 标识 | `_renderBotMascot()` 在 `.bot-closeup-avatar` `<picture>` 上新增 `data-bot-shape="${closeup.id}"`（零内联 `style`，严格符合 CSP），`_botPatchElInPlace()` 同步纳入 `dataset.botShape` 比对，确保切换头像时原地更新构图 |
| 按 20 款素材静态与动效峰值包围盒逐一校准缩放与锚点 | 在 `static/app.css` 中通过 `--bot-closeup-origin` / `--bot-closeup-x` / `--bot-closeup-y` / `--bot-closeup-scale` 统一作用于 `.bot-closeup-avatar > img`：触底探头类角色（三花猫、小水獭、围巾企鹅、小熊猫、小象、立耳兔、小章鱼、小风扇、卷毛鸡、圆帽菇、卷心芽）以底边锚定放大 `1.10×–1.27×`，消除顶部大面积留白且不露底边裁缝；悬浮整体类角色（小鲸鱼、搪瓷茶壶、小信封、小灯泡、小云朵、小蜜桃、小电台、河豚、弯月）以中心锚定上移 `1%–9%` 并放大 `1.07×–1.19×`，同时完整保留水花、蒸汽、信纸爱心、光芒、天线、叶片等动效峰值帧不裁切 |
| 回归断言与真图验证 | `tests/verify_bot_group_ui.py` 新增断言校验全部 20 款头像均带 `data-bot-shape` 且计算缩放 `>= 1.06`，覆及选择网格与大预览框 |

## 验证证据

- **语法与浏览器 E2E**：`node --check static/bot.js` 通过；`PYTHONPATH=. python3 tests/verify_bot_group_ui.py` 通过，人工复核深色、浅色与 `390×844` 窄屏下 20 款头像网格、76×76 大预览及侧栏/顶栏/消息头像真图。
- **本机常驻服务核验**：纯静态前端资源改动，`http://127.0.0.1:8765/health` 正常，`/app.css` 与 `/bot.js` 实时返回最新内容，无需重启后端服务（前端刷新即生效）。
