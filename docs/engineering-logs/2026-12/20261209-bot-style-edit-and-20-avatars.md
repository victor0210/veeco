# 2026-12-09 · Bot 全员样式二次编辑、默认主 Bot 立耳兔与补齐 20 款平涂近景头像

- **补齐第一辑 8 款平涂近景头像（12 -> 20 款）**：原弹窗仅接入了第二辑 12 款素材，未包含第一辑（小熊猫、卷毛鸡、小电台、河豚、圆帽菇、小象、卷心芽、弯月）8 款。现已在 `static/icons/bot-avatars/`（40 个静态 + 动效 WebP）、`workbench/bot_avatar_assets.py`（三端静态白名单共用）与 `static/bot.js` 中补齐全部 **20 款平涂近景**，弹窗以 5 × 4 网格排布并与 9 × 3 色卡左右边沿对齐。
- **默认主 Bot 切换为立耳兔**：`workbench/bot_group.py` 将 `_DEFAULT_MASTER_SHAPE` / `_DEFAULT_MASTER_COLOR` 设为 `closeup-rabbit` / `berry`（`#a783c8`），并通过一次性幂等迁移 `_migrate_legacy_master_avatar` 将未自定义过的旧主 Bot 默认头像无损迁移至立耳兔，用户已手动改过头像或配色的记录不会被覆盖。
- **每个 Bot（含主 Bot）支持样式二次编辑**：开放 4 处统一入口（顶部标题栏 `编辑 Bot` 按钮、点击顶部名称药丸后弹窗内的头像按钮与 `编辑样式` 按钮、左侧 Bot 栏右键菜单、`全组 Bot 进度总览` 各卡片的 `编辑样式` 按钮）；修复 `static/app.css` 中 `.bot-profile-name-row button` 规则在桌面端覆盖 `.bot-profile-avatar-btn` 导致可点头像被 `padding: 0 14px` 挤压的问题（改为 `:not(.bot-profile-avatar-btn)`）。
- **验证记录**：
  - 离线全量门禁：`bash scripts/verify.sh --ci` 全部通过（卫生/CSP/白名单、90 个 Python 与 39 个 JS/MJS 语法、全部 Node 测试、511/511 项 Python 单测，含新增的主 Bot 默认头像迁移、HTTP `PATCH` 改样式与 20 款头像校验）。
  - 浏览器 E2E 与真图复核：`PYTHONPATH=. python3 tests/verify_bot_group_ui.py` 通过，验证默认主 Bot 立耳兔渲染、20 款头像 5 × 4 网格与动效、主/子 Bot 经 4 处入口二次编辑并持久化、`.bot-profile-avatar-btn` 桌面端几何尺寸无挤压，以及深色/浅色/390 × 844 窄屏实图。
  - 本机常驻服务核验：`http://127.0.0.1:8765/health` 正常，40/40 个 `/icons/bot-avatars/*.webp` 均返回 HTTP 200，SQLite 只读 `PRAGMA integrity_check` 为 `ok`，本机主 Bot 记录已迁移为 `closeup-rabbit` + `berry`。
