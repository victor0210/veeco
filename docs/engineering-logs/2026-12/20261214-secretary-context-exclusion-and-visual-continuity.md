# 秘书上下文语义消歧：排除项目声明、多模态问答主题延续与说明列表防误判

- **日期**：2026-12-14
- **分支 / Worktree**：`fix/secretary-context-attribution`（基于 `feat/veeco-v0.5.0`）
- **遵守原则**：`VEECO-ENG-006`（正常回合单次模型调用）、`VEECO-ENG-007`（多 CLI / 大小模型兼容降级）、`VEECO-ENG-008`（零语言特定关键词列表）、`VEECO-ENG-009`（正交回归覆盖）、`VEECO-ENG-011`（研发 + 独立方案 Review + 独立验收 3 角色闭环）、`VEECO-PROD-001/002`（fail-closed 目录绑定与跨线隔离）

---

## 1. 现象与真实库 Trace 定位

在未锁线 `master` Bot 会话中复现了以下未覆盖多轮场景：
1. **Turn 0**：用户发起 `vmeg-tkp` 任务卡。
2. **Turn 1**：用户上传 Veeco「设置 → 设备与安全」弹窗截图（画面右下方免询问域名白名单工作线下拉框恰巧显示 `vmeg-tkp`，OCR 不含字面量 `veeco`），询问文案与下拉框位置。多模态模型（`gemini-4-carbon-low`）准确返回 `intent="chat"` 与 `vision={"line":"veeco","confidence":0.98}`，并用 `1. ...` / `2. **位置与排版问题**：`（含 `-` 嵌套子项与末尾单独问句）解释原因并询问是否在 **veeco** 起草任务（括号里顺带提到 `vmeg-tkp`）。
   - **宿主缺陷 A**：`audit["topic_line"]` 忽略了多模态 `vision` 主体判断，回退到 `_named_projects(answer)`，因括号内提及 `vmeg-tkp` 导致 `len == 2` 而将 `TopicFrame.line_id` 与 `ArtifactShelf.inferred_line` 置空。
   - **宿主缺陷 B**：`extract_structured_options_from_reply` 把顶部的 `1. ... / 2. ...` 说明要点和末尾独立的 `"需要我在 veeco 起草任务…吗？"` 误判为互斥二选一 `OpenOffer`，一旦用户回复 `"好，起草吧"` / `"👍"` 即被错误拦截要求在解释项之间二选一。
3. **Turn 2**：用户澄清 `"我说的是“遇未登录时询问”，不涉及到vemg-tkp"`。模型准确输出 `intent="execute"`、`project="veeco"`、`constraints=["不涉及 vmeg-tkp 项目"]`。
   - **宿主缺陷 C**：`_project_segment_signals` 从 typo `"vemg-tkp"` 提取出唯一片段 `"tkp"` 并写入正向 `named={"vmeg-tkp"}`，导致 `_workspace_line` 否决 `veeco`、跳过 4 层对话/话题/截图延续，并弹出 `draft_project` 选择卡且将用户明确排除的 `vmeg-tkp` 设为 `suggested`。
   - **宿主缺陷 D**：Turn 2 对 Turn 1 截图使用 `allow_llm=False` 重算 `line_routing`，盲目 OCR 把顺带下拉框文本 `vmeg-tkp` 判为 `prev_att_strong`，阻碍继承至 `veeco`。

---

## 2. 四支柱系统化修复方案

1. **支柱一：语义角色分离（`excluded_projects` 与硬排除否决，`harness.py` / `secretary_review.py` / `line_routing.py`）**
   - 在 `PROMPT`、`REVIEW`、`_ALLOWED_EXECUTE_KEYS` 与 `secretary_review.allowed["execute"]` 增加可选结构化字段 `excluded_projects`（支持 `list[str]` / `str` / `None` 容错）。
   - 新增 `_resolve_excluded_project_ids`，严格区分直接点名/唯一别名排除（`direct_excl`）与共享前缀家族排除（`ambig_excl`）：模型若把直接排除的项目同时回填到 `project`，绝不抹除排除资格（锁定线直接拦截 `scope_conflict`，未锁线 fail-closed 进入选项目卡并剔除排除项）。
   - 当小模型省略 `excluded_projects` 但将非目标名写入 `constraints` 且目标 `project` 与文本名不重叠时，`candidate_constraint_excluded_ids` 必须经由 **Post-Tier 1–4 服务端门禁** 校验（`prior_target` 与目标项目一致）方可生效，无上下文支撑时强制 fail-closed，且 `inspect` 只读权限绝不借排除字段放行。
   - 为 `line_routing._score_bundle_and_decide` / `analyze_line_routing` / `analyze_line_routing_outside_tx` 增加 `excluded_lines` 参数，跳过已排除项目的打分、硬短路与 `llm_line` 压制（同时保留最长完整项目名 span 占位，防止 `"veeco-operations"` 漏出前缀误命中 `"veeco"`）。
2. **支柱二：`chat` / `clarify` 轮次多模态视觉主体与单项目提案落盘（`harness.py`）**
   - 允许 `chat` 输出可选 `project` 与 `vision`，并在 `audit["topic_line"]` 引入图像冲突门禁：在富 UI OCR 截图上高置信 `vision`（`confidence >= 0.80`、`role` 非 `reference/unclear`）可将 `TopicFrame.line_id` 与 `ArtifactShelf.inferred_line` 稳定锚定至主体项目（`veeco`）；而在纯双屏对比（`"veeco / vmeg-tkp"`、`rich_ui_ocr == False`）或图文冲突时严格保持空值，不误锁话题或工作区。
3. **支柱三：跨轮截图溯源、`line_binding` 重绑隔离与无消费片段优先（`context_engine.py` / `harness.py`）**
   - 修复 `_binding_valid` 对空 `saved_binding`（旧数据）与 `ArtifactShelf`（新增 `line_binding` 字段、`raw_artifact_shelf` 校验）在目录重绑（epoch 递增）后的即时失效判定；修复 `_filter_inherited_atts` 中的自比重言式判断。
   - Follow-up 轮次优先读取 `vis_shelf` 中绑定有效的已核验 `inferred_line` 作为 `prev_att_strong`，并在 `draft_project` 卡片上完整保留真实截图归属（避免跨项目选择时把 `veeco` 截图误绑到其他项目）；Tier 1 优先检查 `unconsumed_vis` 的 30 分钟窗口，避免已被消耗的旧任务卡污染当前未消费对话。
4. **支柱四：说明类编号列表 `OpenOffer` 精确度与共享词干消歧（`context_engine.py`）**
   - 仅当模型未显式传入 `offer_options`（`raw_opts is None`）时运行启发式提取，并记录 `offer_source="heuristic"|"model"`。
   - 在 `extract_structured_options_from_reply` 中剔除含嵌套 `- * • ·` 子列表、Markdown 标题冒号（`**：` / `:**`）及非 `clarify` 下末尾多段正文（`len(non_empty_after) > 1`）的解释性清单。
   - 在 `check_multi_option_offer_ambiguity` 扣除所有选项的公共前缀/词干（`common_bg` / `common_units`）：对同一主体 UI 控件的互斥改法即使共享词干也强制澄清；对联合覆盖全部独有发现的综合 `draft_summary` 以及含具体增量限定词的用户消息避免误杀。

---

## 3. 验证与独立验收证据（全部在隔离 Worktree 内实测）

- **Role 2（独立方案 Review Agent）**：经历 `CHANGES_REQUESTED`（指出 `ArtifactShelf.line_binding`、`OpenOffer` 共享词干与 `len(norm_u) <= 10` 返回顺序、`card["presented"]` 泄漏、Tier 3 与图像冲突 5 类漏洞）→ 二轮复审 **`PASS`**。
- **Role 3（独立验收 Agent · Round 1 → Round 2）**：
  - Round 1 实测暴露 1 个 `P0`（模型自相矛盾同时填 `project` 与 `excluded_projects` 时 `explicit_excl -= target_ids` 抹除排除）与 2 个 `P1`（`line_routing` 未收 `excluded_lines` 导致硬短路压制目标文件路由；裸两段分析清单及带 UI 名词长句触发启发式 `OpenOffer` 误拦）。
  - 修复后 Round 2 复测报告：**`PASS（P0 = 0, P1 = 0, P2 = 4, P3 = 0）`**（`P2` 边界仅保留于记录，不违背 `VEECO-ENG-008` 去凑关键词）。
- **回归测试与离线回放**：
  - `PYTHONPATH=.:tests python3 -m unittest tests.test_secretary_context_attribution tests.test_secretary_visual_draft tests.test_secretary_input_authority tests.test_secretary_harness tests.test_secretary_smart_harness tests.test_line_routing tests.test_context_memory_540 -v`：**666 项运行，663 项通过，3 项 `VEECO_LIVE_EVAL` 跳过**。
  - `PYTHONPATH=. python3 -B tests/test_routing_replay.py --summary`：**460 / 460 通过**。
  - `bash scripts/verify.sh --ci`：全量仓库卫生、语法、Node 测试与全套 Python 单元测试通过。
