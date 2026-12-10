# 2026-12-08 · 仿 Codex 极简单行左侧会话流重构与悬停预览补全

- **适用版本 / 分支**：`v0.1.x` · `dev/pc`
- **涉及模块**：`static/views.js`、`static/app.css`、`static/i18n.js`、`tests/verify_codex_recent_sidebar_ui.py`、`tests/verify_sidebar_loading_stability_ui.py`、`tests/ui_smoke.py`

## 关键取舍

| 取舍 | 原因与影响 |
| --- | --- |
| 默认最近流（`.sb-feed`）收敛为单行紧凑条目 | 移除行内 `.sb-feed-lead`、`.sb-feed-proj` 与 2 行 `.sb-feed-snippet`，行高由三行卡片（约 `78px`）压至单行 `31px`，同时移除首行左侧占位使标题左缘与 `新会话`、分组头对齐。 |
| 摘要迁移至右侧悬浮预览卡 `#apPreviewCard` | 在 `.sb-feed-item` 上通过 `data-tip-snippet` 透传纯文本摘要，于 `showApPreviewCardFor()`（无 `progress_summary`/`next_action` 时）在标题下方渲染最多 2 行摘要，兼顾列表密度与阅读上下文。 |
| 按星期细分时间桶并统一日历天差 | `sbTimeBucket()` 改为本地日历日 `Date.UTC` 差值计算，拆分 `today` / `yesterday` / `day-2`..`day-6`（动态显示 `周一`..`周日`）/ `earlier`，规避跨夏令时与零点前后边界偏移。 |
| 全站统一 `2×2` 点阵加载动效（`.sb-dot-matrix`）与克制尾槽徽标 | 移除 `.sb-feed-trail` 对环形加载器的单独覆写，最近流右侧尾槽、项目树左侧、悬浮预览卡、全站按钮/面板/浏览器加载态统一复用图 1 的 `2×2` 点阵加载动效（`.sb-st-spin` / `.sb-st-run` / `.lw-health-spin` / `.ap-live-spinner` / `.ap-todo-dots`），同时在 `.sb-feed-trail` 内去掉 `.sb-st-warn` 外圈阴影并将 `.sb-st-review` 收敛为 `7px` 与轻量外环，悬浮或菜单展开出现操作钮时自动隐藏尾槽。 |
| 侧栏全段统一 Codex 栅格节奏与 `400` 常规字重 | 将 `新会话`（`.sb-newchat`）、`未竟事项`（`.sb-trk-item`）与 `.sb-feed-item` 统一至 `31px` 行高、`8px` 圆角、`1px` 行距与 `16px` 组距（保持 `.sb-section-label` / `.sb-feed-group-head` `26px` 最小高度以保视图切换零 Y 抖动）；并将侧栏全段含 `.sb-tree-item`、`.active` 选中态、`.sb-sec-pill`、`.sb-arch-toggle`、`.sb-feed-filter-chip`、`.sb-newchat`、`.sb-section-label`、`.sb-sec-toggle`、`.sb-feed-group-title` 与 `.sb-more-btn` 统一至 `400` 常规字重（避免 macOS PingFang SC 将 `420/440/450/460/500` 映射成 Medium），同时补齐 `.sb-feed-filter-bar`、`.sb-feed > .sb-more-btn` 与 `.sb-feed .sb-empty-state` 对齐及 `.sb-newchat-ico`、分组头与列表标题齐左。 |

## 真实踩坑与恢复办法

| 观察 | 根因与防回归措施 |
| --- | --- |
| Playwright 点击行后 `.sb-feed-trail .sb-st-spin` 的 `getAnimations()` 返回空数组 | `.click()` 后鼠标停留在 `.sb-feed-row` 上触发 `:hover`，使 `.sb-feed-trail` 进入 `display: none` 导致浏览器取消动画；在稳定性测试点击后将指针移出侧栏再测连续帧时间，并在静置截图前复位指针与焦点，同时保留悬浮隐藏尾槽的真实交互语义。 |
| 凌晨 `00:55` 跑时间桶测试时相对时间戳跨入前一天 | `verify_codex_recent_sidebar_ui.py` 原先用 `ts_now - 5400` 与 `ts_now - 86400 - 3600` 在凌晨会落入昨天与前天；改为锚定当天零点计算测试时间戳，确保全天任意时刻稳定覆盖 `today`/`yesterday`/`day-3`/`earlier`。 |
| `.sidebar .sb-tree-item.sb-feed-item`（`(0,3,0)`）层叠权重盖过通用 `.sb-tree-row` 状态规则 | 不仅选中/悬浮态文字颜色受影响，且 `.is-menu-open`、`.is-archived` 与移动端 `@media (hover: none), (max-width: 760px)` 下的 `padding-right` 让位规则（原 `(0,2,0)`/`(0,3,0)` 但缺 `.sidebar` 前缀）均会被 `.sb-feed-item` / `.sb-trk-item` 的 `padding: 6px 10px` 覆盖，导致弹出菜单或窄屏时标题未给操作钮让位；同步显式补充 `.sidebar .sb-feed-row:hover` / `.active` 规则，并为通用 `.sb-tree-row... .sb-tree-item` `padding-right` 让位规则补齐 `.sidebar` 前缀，新增 `.is-menu-open` 回归断言。 |
| Chromium Blink 对 `border: 1.75px` 向下取整为 `1px` | 实测 `getComputedStyle(el).borderTopWidth` 返回 `1px` 且圆环显细发虚，触发 `verify_codex_recent_sidebar_ui.py` `trailBorderW >= 1.5` 断言失败；改为整数 `border: 2px solid var(--sb-ring-track)` 并显式声明 `box-sizing: border-box`、`--sb-ring-track: rgba(0, 0, 0, 0.12)`，保证浅/暗双端轮廓锐利且实测稳定为 `2px`。 |

## 验证证据

- **离线 / 自动化回归**：`bash scripts/verify.sh --ci`、`tests/verify_codex_recent_sidebar_ui.py`、`tests/verify_sidebar_loading_stability_ui.py`、`tests/verify_sidebar_quick_pin_ui.py`、`tests/verify_work_tracks_ui.py` 全部通过；已通过真图自检亮/暗色静置态、悬浮预览与提亮态、统一 `2×2` 点阵加载运行态、含 `未竟事项` 布局与 `390×844` 移动端。
- **本机常驻服务核对**：核验 `127.0.0.1:8765` 实时响应 `/app.css` 与 `/views.js` 已即时生效（无 Python/Electron 代码改动，按规范无需重启服务）。
