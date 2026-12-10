# Veeco 配色设计体系（Color Design System）

本规范以 **Agent 工作台（`static/app.css` `:root` / `html[data-theme="dark"]` / `.skin-codex`）** 为全站唯一配色真源。所有子工作区（含 Veeco Bot / Bot 群组 / DAG 画布 / 悬停预览卡、Plan 执行方案卡与交互问答卡、悬浮弹层 `#apPopover`、移动端与弹窗）必须直接引用或别名映射本体系 Token，严禁另起一套偏冷蓝/紫灰或过暗的独立色板。

---

## 1. 核心配色原则

1. **纯中性单色主骨（Zero Color Cast）**
   - 浅色模式以纯白与中性浅灰（`#FFFFFF` / `#F7F7F8` / `#EFEFF1`）为表面层级，以纯黑透明度（`rgba(0, 0, 0, ...)`）表达边框与悬停，避免冷 Slate 蓝灰污染大面积中性面。
   - 暗色模式与 Codex 皮肤以**纯中性炭灰阶**（`#181818` → `#1A1A1A` → `#1F1F1F` → `#222222` → `#262626` → `#272727` → `#2F2F2F`）为表面层级，**严禁**使用偏蓝/紫暗灰（如 `#111113`、`#161619`、`#1A1A1E`、`#1B1C20`、`#27272E`、`#3A3A44`）或与工作台割裂的近黑底色。
2. **主操作按钮沿用主色调**
   - 主 CTA（`--sb-primary-bg` / `--sb-primary-ink`）浅色为深墨底白字（`#0D0D0D` / `#FFFFFF`），暗色为柔白底深炭字（`#F4F4F5` / `#181818`）；绝不使用高饱和蓝/绿作为常态主按钮。
3. **语义色克制点缀**
   - 仅保留 4 组语义色：`accent`（运行/链接/计划提示）、`ok`（完成/推荐/在线）、`warn`（待拍板/慢任务/谨慎模式）、`danger`（阻塞/失败/高危）。
   - 语义色收敛于 `6px–8px` 圆点、轻徽标（`*-soft` 底 + `*-border` 边 + `*-ink` 字）与告警卡，禁止大面积高饱和铺底。
4. **输入态零多余外框（Clean Focus Contract）**
   - 所有 `<input>`、`<textarea>`、`[contenteditable]` 及组合输入框（`.composer-box`、`.session-composer-box`、`.bot-pill-box`、`.bot-composer-card`、`.ap-qa-input-row`）在 `:focus` / `:focus-visible` 时必须 `outline: none; box-shadow: none;`，内嵌文本域必须 `border: 0;`。
   - 聚焦反馈仅通过外层容器 `:focus-within` 平滑过渡 `border-color: var(--focus-border)`（暗色输入卡底色可由 `#262626` 微提至 `#282828`），**严禁**叠加合成外圈 `box-shadow: 0 0 0 2px/3px ...` 或浏览器默认焦点 `outline`。

---

## 2. 权威 Token 色阶（Light / Dark & Codex）

### 2.1 表面层级（Surface Elevation Ladder）

| 语义角色 | CSS Token | 浅色 (`:root`) | 暗色 (`[data-theme="dark"]` / `.skin-codex`) | 典型用途 |
| --- | --- | --- | --- | --- |
| 主内容画布 | `--bg-canvas` | `#FFFFFF` | `#181818` | 会话流、Bot 主工作区、DAG 底布 |
| 极窄主图标轨 | `--bg-sidebar-rail` | `#F7F7F8` | `#1A1A1A` | 左侧 54px 全局图标轨 |
| 侧栏 / 顶栏壳层 | `--bg-sidebar` | `#F7F7F8` | `#1F1F1F` | 左侧边栏、`#appTitlebar`、Bot 任务栏与群组轨 |
| 次级轨道 | `--bg-rail` | `#F7F7F8` | `#1C1C1C` | 辅助栏/外框底 |
| 卡片 / 常规表面 | `--bg-card` | `#FFFFFF` | `#222222` | Plan 卡、QA 卡、DAG 节点卡、弹窗与卡片 |
| 悬浮菜单 / 预览卡 | `#apPopover` / `#apBotHoverCard` / `#apPreviewCard` / `#apTurnDotCard` / `.ap-org-menu` | `#FFFFFF` | `#252525` | 下拉菜单、Slash 补全、Bot/侧栏/回合悬停预览卡、上下文菜单 |
| 底部输入卡（静息 / 输入态） | `.composer-box` / `.bot-pill-box` | `#FFFFFF` / `#FFFFFF` | `#262626` / `#282828` | 所有对话与 Bot 输入框容器 |
| 轻度抬升 / 次级面 | `--bg-subtle` | `#F7F7F8` | `#272727` | 选中节点、代码块、表单次级容器、暗色激活分段 |
| 嵌槽 / 徽标 / 气泡 | `--bg-inset` | `#EFEFF1` | `#2F2F2F` | 用户消息气泡（暗色）、分段轨（浅色）、胶囊底 |

### 2.2 文字层级（Ink Hierarchy）

| 语义角色 | CSS Token | 浅色 | 暗色 / Codex | 用途 |
| --- | --- | --- | --- | --- |
| 激活强调字 | `--sb-active-ink` | `#0D0D0D` | `#FFFFFF` | 选中行标题、激活图标 |
| 主正文 | `--ink` / `--sb-ink` | `#171717` | `#F8F8FA` | 标题、正文、输入框文字 |
| 次级正文 | `--ink-2` / `--sb-ink-2` | `#404040` | `#E6E6EA` / `#E4E4E8` | 列表行、按钮文字、说明副文 |
| 辅助信息 | `--ink-3` / `--sb-ink-3` | `#737373` | `#BDBDC4` | 分组标题、标签、次要图标 |
| 静默元信息 | `--sb-ink-muted` | `#8E8E93` | `#9C9CA4` | 时间戳、计数、弱提示 |
| 占位符 | `--ink-placeholder` | `#A1A1AA` | `rgba(255, 255, 255, 0.32)` | 输入框 placeholder |

### 2.3 边框、交互态与主按钮（Borders, States & CTA）

| 语义角色 | CSS Token | 浅色 | 暗色 / Codex |
| --- | --- | --- | --- |
| 壳层细分割线 | `--sb-border` | `rgba(0, 0, 0, 0.06)` | `rgba(255, 255, 255, 0.07)` |
| 常规边框 | `--border` | `rgba(0, 0, 0, 0.085)` | `rgba(255, 255, 255, 0.09)` |
| 强调边框 | `--border-strong` | `rgba(0, 0, 0, 0.15)` | `rgba(255, 255, 255, 0.16)` |
| 聚焦边框 | `--focus-border` | `rgba(0, 0, 0, 0.24)` | `rgba(255, 255, 255, 0.22)` |
| 悬停底色 | `--bg-hover` | `rgba(0, 0, 0, 0.045)` | `rgba(255, 255, 255, 0.065)` |
| 选中行底色 | `--sb-active-bg` | `rgba(0, 0, 0, 0.072)` | `rgba(255, 255, 255, 0.105)` |
| 主按钮（默认 / 悬停 / 字色） | `--sb-primary-bg` / `-hover` / `-ink` | `#0D0D0D` / `#262626` / `#FFFFFF` | `#F4F4F5` / `#FFFFFF` / `#181818` |

### 2.4 语义色（Semantic Accents）

| 语义 | 主色 (`-*`) | 浅底 (`-soft`) | 文字 (`-ink`) | 边框 (`-border`) |
| --- | --- | --- | --- | --- |
| `accent`（浅 / 暗） | `#2563EB` / `#3B82F6` | `#EFF6FF` / `rgba(59,130,246,0.15)` | `#1D4ED8` / `#93C5FD` | `#BFDBFE` / `rgba(96,165,250,0.32)` |
| `ok`（浅 / 暗） | `#059669` / `#10B981` | `#ECFDF5` / `rgba(16,185,129,0.14)` | `#047857` / `#6EE7B7` | `#A7F3D0` / `rgba(52,211,153,0.28)` |
| `info`（浅 / 暗） | `#0284C7` / `#38BDF8` | `#F0F9FF` / `rgba(56,189,248,0.14)` | — | `#BAE6FD` / `rgba(56,189,248,0.28)` |
| `warn`（浅 / 暗） | `#B45309` / `#FBBF24` | `#FFFBEB` / `rgba(245,158,11,0.15)` | `#B45309` / `#FBBF24` | `#FCD34D` / `rgba(251,191,36,0.34)` |
| `danger`（浅 / 暗） | `#DC2626` / `#F87171` | `#FEF2F2` / `rgba(248,113,113,0.15)` | `#DC2626` / `#F87171` | `rgba(220,38,38,0.28)` / `rgba(248,113,113,0.34)` |

---

## 3. 子模块 Token 别名契约

1. **Veeco Bot 工作区（`--bot-*`）**：
   - `--bot-bg` / `--bot-canvas` → `var(--bg-canvas)`；`--bot-sb` → `var(--bg-sidebar)`；`--bot-surface` → `var(--bg-card)`；`--bot-surface-2` / `--bot-code-bg` → `var(--bg-subtle)`。
   - `--bot-hover` → `var(--bg-hover)`；`--bot-active` → `var(--sb-active-bg)`；`--bot-line` → `var(--border)`；`--bot-line-strong` → `var(--border-strong)`。
   - `--bot-ink` / `--bot-ink-2` / `--bot-muted` → `var(--ink)` / `var(--ink-2)` / `var(--ink-3)`（暗色 `--sb-ink-muted`）。
   - `--bot-sig-red` / `-bg` → `var(--danger)` / `var(--danger-soft)`；`--bot-ok` → `var(--ok)`。
   - 顶部 `#appTitlebar` 与左侧 `.sb-rail` 在 Bot 视图下保持 `var(--bg-sidebar)` / `var(--bg-sidebar-rail)` + `var(--sb-border)`，确保与 Agent 工作台切换时**零色差跳变**。
2. **悬停摘要/预览卡（`#apBotHoverCard`、`#apPreviewCard`、`#apTurnDotCard`）与浮层（`#apPopover` / `.ap-slash-popover` / `.ap-org-menu` / `.app-zoom-hud`）**：
   - 浅色底 `#FFFFFF`（`var(--bg-card)`），暗色底 `#252525`，正文/次级/静默文字与语义色对齐上述权威表（严禁使用 `#17181C`、`#1C1D22`、`#22242A` 等偏蓝冷暗灰）。
   - 挂载到 `document.body` 的暗色浮层（`.is-dark`）必须在自身显式声明暗色中性 Token（不可仅依赖 `:root` 继承），防止「浅色主题 + `.skin-codex` 皮肤」组合下出现黑字压 `#252525` 暗底。
3. **Plan 执行方案卡（`.ap-plan-card`）、交互问答卡（`.ap-qa-card`）与模式选择器（`.select-pill-mode`）**：
   - 卡片主体用 `var(--bg-card)` + `var(--border)`；暗色卡片内分组容器（`.ap-plan-q-item`）采用微沉降 `rgba(255, 255, 255, 0.03)`，避免与选项按钮（`var(--bg-subtle)` / hover `var(--bg-inset)`）形成倒挂层级。
   - 选中态统一走主色调反转（`var(--sb-primary-bg)` + `var(--sb-primary-ink)`）或 `var(--sb-active-bg)` + `var(--border-strong)`；推荐标签用 `var(--ok-soft)` / `var(--ok-border)` / `var(--ok-ink)`。
   - `.skin-codex` 必须完整同步 `html[data-theme="dark"]` 全部核心与语义 Token（含 `--bg-rail`、`--focus-border`、`--accent*`、`--ok*`、`--info*`、`--danger*`、`--board-outer-bg`、`--shadow-*`），防止在浅色系统 + Codex 皮肤组合下回落到浅色阴影、边框或语义色。

---

## 4. 新增 UI 改动前自检清单

- [ ] 新增组件是否全部使用核心语义 Token（零裸冷灰/冷蓝暗色十六进制硬编码）？
- [ ] `html[data-theme="light"]`、`html[data-theme="dark"]` 与 `.skin-codex` 三态下表面层级是否严格递增、对比度清晰？
- [ ] 所有输入框、搜索框与组合输入卡在 `:focus` / `:focus-visible` / `:focus-within` 下是否零浏览器默认 `outline`、零多余外环 `box-shadow`？
- [ ] 与 Agent 工作台并排切换时，顶栏、侧栏、画布、卡片、输入框色调是否完全一致？
