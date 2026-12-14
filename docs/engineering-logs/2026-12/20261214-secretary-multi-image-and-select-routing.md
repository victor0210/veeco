# 2026-12-14 · 多图主体项目命中与 `draft_project` 选定态连续性治理

适用分支：`fix/secretary-multi-image-select-routing`（基于 `feat/veeco-v0.5.0` 切分隔离，准备审查合入 `0.5.0`）。涉及后端 `workbench/line_routing.py`、`workbench/harness.py`、`workbench/context_engine.py`、`workbench/agent_core.py`、`workbench/secretary_review.py`、`workbench/secretary_scope.py` 与测试 `tests/test_secretary_multi_image_and_select_continuity.py`。

## 背景与根因

1. **Step 1 多图与富视觉参考场景未自动命中项目**：
   - 用户连续发送多张截图（例如首张高密度代码/工作台截图 + 后续含目标项目主体的截图，且工作台右侧任务栏 incidental 出现其他项目标签）时，`extract_image_ocr_text` 按单通道顺序累加并硬截断于 `_MAX_OCR_CHARS_TOTAL=2400`，导致首图过长直接吞没第 2/3 张图全部 OCR 文本。
   - 同时 `_draft_image_target` 在 `rich_ui_ocr` 成立时硬要求 `image_count == 1`，拒绝利用模型结合视觉与文字识别出的唯一主体项目 `project` / `vision.line`；`execute` 上轮活跃项目续接也在 `bool(images)` 时直接跳过；`harness` 传入模型上下文的 `context["图片文字"]` 截断上限 `1800` 低于 `line_routing` 的 `2400`。
2. **Step 2 `draft_project` 待选项目确认态携带新截图被整包拒收（与网页刷新无关）**：
   - 核查生产时序（`04:52` 返回 `draft_project` → `04:54` 用户回复「肯定是改veeco啊，这里没有自动命中项目吗？？」并附带 1 张新截图）确认：故障与网页刷新无关——客户端刷新仅在历史列表重新加载既有会话，真正触发失败的是用户在答复 `draft_project` 选项目卡片时新附带了一张截图。
   - `harness` 中 `select` 处理 `draft_project` 分支长期将「附带新截图 / 引文材料 / 存在任务引用 / 焦点项目切换」全部无差别拦截为「材料或当前项目已变化，请确认这次要处理的范围。」并返回空卡片，直接丢弃已生成的 `draft_project` 草案与首轮全部 3 张截图；且 `secretary_review.compare` 的 `allowed["select"]` 漏放 `"vision"`（含结构化解释字段）。

## 设计与安全边界

- **多图水填 OCR 预算分配（`workbench/line_routing.py`）**：
  - 当批量有效 OCR 图数 `>= 2` 时，在 `_MAX_OCR_CHARS_TOTAL=2400` 总预算下按图像文本长度做水填（water-filling）配额分配，保留每张图完整可见配额且严格不突破单图/总预算上限，确保第 2/3 张图主题不再被密集首图饿死。
- **多图主体识别与活跃上下文兼容续接（`workbench/harness.py`、`workbench/secretary_review.py`）**：
  - 将 `context["图片文字"]` 与 `b_exec_ocr` 对齐至 `2400` 字符；在 `PROMPT` 中允许 `select` 输出 `"vision"`；在 `secretary_review.compare` 放行 `select` 所需的 `vision`、`answer`、`reason`、`note`、`confidence`。
  - `_draft_image_target(..., *, base_route=None, all_projects=None)` 补充 `_suggested_resolves_to`、`route_high_voted`（`route_level == "high"` 且无歧义投票一致），并在 `rich_ui_ocr` 下放开 `image_count > 1` 的唯一主体识别（仍保留裸双屏/多项目平分歧义保护 `bare_multi`）。
  - `execute` 活跃项目续接（`prior`、`TopicFrame` Tier 3、`dialogue` 归因）新增 `_images_compatible_with_continuity(cand_id)` 兼容性校验与 `prior` 惰性重载复核；`_filter_inherited_atts` 优先保留未过期且绑定有效的 `draft_project` 原始附件，并在多轮补图转入 `execute` 时正确保留初始 `draft_only` 标志。
- **`select` `draft_project` 结构化合并与零污染隔离（`workbench/harness.py`、`workbench/context_engine.py`、`workbench/agent_core.py`、`workbench/secretary_scope.py`）**：
  - 重构 `harness` `select` `draft_project` 处理链路：
    - 当当前轮仅附带兼容参考图（经统一 `_image_batch_conflicts` + `_resolve_att_image_paths` 同时核验当前 `images` 与 `burst_sel_atts` 真实磁盘路径后无冲突）或纯文本 quote/material 时，安全合并未过期的 `offer` 附件、`burst` 兼容附件与同项目已绑定引用任务（通过 `collab.extract_task_ref_items` 兼顾 `str` 与 `dict` 结构，严格过滤跨线引用并禁绝隐式自动启动）。
    - 一旦遭遇跨项目截图、跨线任务引用、`focused` 冲突、项目目录重绑（`line_binding` 失效）或互异引用任务，**绝不吞掉原 `offer` 与首轮兼容截图**，同时置 `intent_trace["isolate_rejected_turn"] = True`（`agent_core.py` 在无选择卡返回时降级 `outcome = "private"`），防止错误轮污染 `history` 或 `ArtifactShelf`。
    - 同步对齐 `select` `draft_only: false` 门禁与 `execute`，并填充 `audit["draft_meta"]`。
  - `workbench/context_engine.py` 在 `reduce_turn_state` 回填非 `personal` 卡片消费的 `ArtifactShelf.inferred_line` / `line_binding`，禁止无明确归属的选择卡错误锁死他线 `TopicFrame`；新增 `settle_foreign_draft_working_state` 在 `foreign` `select` 落盘时安全核销待定 `offer` 与已消费附件，同时不污染活跃 `TopicFrame`。
  - `workbench/secretary_scope.py` `_locked_choice_card_ok` 标准化兼容 `dict`/`str` 形式 `referenced_task_ids`。
  - 全链路严格遵循跨语种零关键词硬匹配原则（`VEECO-ENG-008`）与单次模型调用直出规范（`VEECO-ENG-006/007`）。

## 三角色评审与验收闭环（VEECO-ENG-011）

- **方案 Review Agent**：编码前针对 Step 1/Step 2 识别出 `1A/1B`（`rich_ui_ocr` 裸分屏与多 CLI 参数对等）与 `2A/2B`（`TopicFrame`、`ArtifactShelf`、引用任务、拒收轮反污染与 `foreign` 隔离）共 4 组边界，全部融入实现方案。
- **验收 Agent 三轮复核（Round 3 PASS：`P0 = 0, P1 = 0`）**：
  - Round 1 发现 `P0-1`（`select` `referenced_task_ids` 结构化解析与跨线过滤）、`P1-1`（`scope_conflict` 后继恢复与被拒错图零反污染）、`P1-2`（`select` `burst` + 当前图并发核验）、`P1-3`（`select` 显式 `"draft_only": false` 门禁对齐）；Round 2 全部复验闭环，同时通过独立对抗探针 `R2-4` 捕获 `execute` `burst_atts` 路由错传 `effective_user_text` 掩盖异项 `burst` 图 OCR 的 `P1-4`。
  - Round 3 修复 `P1-4`（`harness.py` `burst` 归属仅以 `burst_only_text` + `burst_att_names` + `b_exec_ocr` 独立判定并更新 `prev_att_projects`）并通过 `R3-1 ~ R3-4` 独立探针与 `test_p1_4_execute_burst_foreign_image_not_masked_by_current_turn_project`，确认 `P0 = 0, P1 = 0`。
- **留档边界（`P2` 后续演进建议，未在本轮扩圈；`P3` 克制不改）**：
  - `P2`（3 条）：① `dedup_sel` 命中重单返回 `followup` 时同步核销 `open_offers` 中 `draft_project`；② 4+ 图批次与 `_MAX_OCR_IMAGES=3` 之间的扩展核验策略评估；③ `SELECT_PROMPT` 增补 `"draft_only": false` 显式改走 `execute` 说明。
  - `P3`（2 条，`REPORT_ONLY`）：3 张极长密文截断尾部项目名、双项目侧栏同分无 `evidence` 时保守落回 `draft_project`。

## 验证记录

- **单元测试与基准回归（11 模块）**：`PYTHONPATH=.:tests python3 -m unittest tests.test_secretary_multi_image_and_select_continuity tests.test_secretary_visual_draft tests.test_secretary_context_attribution tests.test_secretary_harness tests.test_secretary_input_authority tests.test_secretary_scope_boundaries tests.test_secretary_selection_model tests.test_multibot_context_and_isolation tests.test_inline_draft_confirm_and_graded_autostart tests.test_routing_replay tests.test_context_memory_540` — **670 tests in 31.393s, OK (skipped=5)**（含 `tests.test_secretary_multi_image_and_select_continuity` 14/14、`tests.test_routing_replay` 460/460、`tests.test_context_memory_540` 全量用例）。
- **真实模型实时探针（`VEECO_LIVE_EVAL=1`，`antigravity` CLI，隔离临时库）**：
  - Step 1（3 张真实生产截图 + Spring 评估请求）：首次调用即命中 `l_veeco` 确认草案（`calls=1`）。
  - Step 2（预置 `draft_project` + 3 张真实截图，接实时回复「肯定是改veeco啊，这里没有自动命中项目吗？？」+ 第 4 张真实截图）：一次命中 `l_veeco` 确认草案，完整保留绑定 4 张图（`bound_atts_count=4`）。
- **CI 全量门禁**：`bash scripts/verify.sh --ci` 全部通过（退出码 `0`）。
