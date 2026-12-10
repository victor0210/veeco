# 2026-12-09 · 提升 `@` 引用弹层信息密度与语义图标/色阶区分度

- **问题定位**：输入框 `@` 引用上下文弹层（`#apAtPopover`）原采用两行堆叠卡片样式、字号偏大、行距过松，300px 高度仅能展示约 3.5 条；根目录文件（如 `app.py` / `LICENSE` / `VERSION`）副标题重复展示文件名，未回复会话轮次也会将用户提问重复作为副标题；且全部文件统一使用单色文档图标与灰色「文件」徽标，缺乏类型图标、分组语义色点与轻量彩色标签区分度。
- **核心改动**：
  - `static/agent.js`：
    - 重构 `#apAtPopover` 渲染与数据映射：按类型区分 `kbSourceVisual()`（飞书彩色品牌标 `ICONS.feishu` / 公网地球 / MCP 插头 / 本地目录 / 文档）、`fileAtMeta()`（目录、Python/JS/TS/MD/CSS/HTML/JSON/配置/脚本/SQL/协议/版本等细分标签与色阶）及任务状态语义图标（进行中/已交付/阻塞/待处理）；
    - 项目文件图标复用全站 `fileTypeIconHtml()`（根目录文件不再重复文件名作为副标题，子目录文件同行以紧凑等宽字体展示父目录如 `static/`、`docs/`），本会话轮次在无助手回复时不再重复展示用户提问；
    - 增强 `resolveContextLine()`：在 Bot 主聊天（`#agentInput`）中当 `activeThread.line` 为空时依次回落到 `botState.line` 与当前激活 `line`，避免切换工作线后无法列出对应项目文件；
    - 窄屏（`<= 560px`）宽度对齐输入框主体，并在 `.is-dark` / `.is-light` 上严格遵循 `isPickerDarkContext()`（兼容浅色宿主 + `.skin-codex` 皮肤）。
  - `static/views.js`：
    - 扩展 `fileTypeIconHtml()`，为常见无扩展名根目录文件补充专属识别与图标（`LICENSE` 盾牌、`VERSION` `v#`、`Makefile`/`Justfile` `$_`、`Dockerfile` 服务器、`.env` 齿轮）。
  - `static/app.css`：
    - 将 `.ap-at-popover` 改为高密度紧凑单行布局（主标题 `12px`、同行副信息 `10.5px`、徽标 `9.5px`、行高 `26px`、内边距 `4px 7px`、组间 `4px` 细分隔线，单屏可视约 9 条）；
    - 新增分组头语义圆点（知识库绿 / 项目文件蓝 / 近期任务琥珀 / 本会话轮次主蓝）+ 计数、图标底槽与文件类型语义色阶（`.ap-at-badge.is-*`、`.ap-at-popover.is-dark .ft-ico.is-*`），并在 `.ap-at-popover.is-dark` 上显式声明中性暗色 `#252525` 与语义 Token。
  - `tests/verify_at_mention_popover_ui.py`：新增 Playwright E2E 与四态视觉验收（暗色、浅色、浅色宿主 + Codex 暗黑皮肤、`390×844` 移动端），校验字号 `<= 12.1px`、行高 `<= 30px`、单屏可见行数 `>= 7`、零文件名/轮次重复、键盘回车回填及零控制台/页面错误。
- **验证结果**：
  - `tests/verify_at_mention_popover_ui.py` 全通过，已核验暗色、浅色、Codex 皮肤及 `390×844` 移动端真图；
  - `bash scripts/verify.sh --ci` 全通过；
  - 纯静态前端变更通过 `http://127.0.0.1:8765/`（`Cache-Control: no-cache` + ETag）即时生效，无需重启 Python 后端进程。
