# 2026-12-14 · 宿主界面视觉归属精度提升与单轮只读直查闭环（零热会话兜底）

适用分支：`fix/secretary-visual-accuracy-and-direct-inspect`（基于 `feat/veeco-v0.5.0` 隔离开发，审查合入 `0.5.0`）。涉及后端 `workbench/line_routing.py`、`workbench/harness.py`，以及 `tests/test_secretary_visual_host_ui_and_direct_inspect.py`、`tests/test_secretary_visual_draft.py`、`tests/test_secretary_harness.py`、`tests/routing_replay/` 与 `tests/context_memory_benchmark/` 等回归测试。

## 背景与根因

真实冷/热对话暴露出两处与视觉识别准确率相关的核心卡顿，用户明确要求「不采用 30 分钟热会话延续之类的取巧兜底，而是直接提升单轮图文判断与宿主机理的准确率」：

1. **宿主界面截图里嵌有他线任务名导致错打 `draft_project`**：
   - 用户发送 2 张 Veeco 任务详情与 `progress.json` 弹窗截图 +「这个展示可以优化一下吗？」。
   - 多模态模型已准确识别出 `project = "veeco"`、`vision = {"line":"veeco","confidence":0.96,"role":"subject"}`；但裁剪后的弹窗 OCR 未包含 `"veeco"` 字面量，仅包含被托管任务卡片上的 `"demo-core"`，触发 `workbench/harness.py` 中 `len(names) == 1 and voted not in names` 与 `route.get("image_conflict")` 一票否决，导致反复弹出「这次放到哪个项目？可以选『veeco』、『demo-core』」。
2. **明确单项目截图 + 只读提问（`inspect`）被迫二次确认「要查『veeco』项目吗？」**：
   - 用户发送 1 张 Veeco 右栏截图 +「这里为什么有两根横线」，多模态模型已给出 `intent = "inspect"`、`project = "veeco"`、`vision = {"line":"veeco","confidence":0.96,"role":"subject"}`（路由器合并后已达 `high`），但 `workbench/harness.py` 的 `inspect` 分支完全未接入 `_draft_image_target`，使得只读 `inspect` 比写操作 `execute` 还要频繁反问用户。

## 设计与安全边界

- **逐候选路由信号证据透传（`workbench/line_routing.py`）**：
  - 在 `_score_bundle_and_decide` 为 `cand_list` 保留 `"signals": ev[:6]`，并在 `common_meta` 暴露 `all_candidate_signals`（前 8 名候选的有序证据详情），保证即使 `route` 因表面字面冲突降为 `level="low"`（`route["signals"] == []`），宿主仍能精确区分 `ocr_profile`/`ocr_habit`/`learned_correction`、`ocr_file` 与共享前缀别名 `ocr_alias`。
- **宿主 UI vs 被托管项目数据的双路径核证（`workbench/harness.py`）**：
  - 提示词明确要求多模态区分「截图主体界面本身」与「列表/卡片内顺带展示的他线数据」，并在适用时补充 `vision.evidence`（主体界面的可见原样控件/标题词）；同时收紧 `inspect` 仅当输入含「上轮已核查项目」时才设 `relation="same"`。
  - 在 `_draft_image_target` 新增 `_host_ui_corroborated(voted_id)`（零关键词硬编码、`VEECO-ENG-008` 合规），必须同时满足：
    1. 高置信主体判定：`role == "subject"`、`confidence >= 0.85` 且 `decision.project` 解析一致；
    2. 丰富非项目名界面文字：剥离全部 `_project_mentions` 后仍含 `>= 24` 个字母数字字符（拦截 `"Alpha / Bravo"` 等极简分屏标签）；
    3. 竞品项目无独占源码/路径证据：其余非个人项目均不存在 `score >= 5.2` 的 `ocr_file`/`file_match`/`path_match`（保留多属主公共文件名 `1.8` 分的容错，拦截真实栈跟踪/代码文件报错截图）；
    4. 独立的宿主项目画像或冷库源码证据二选一：
       - **路径 4a（画像/习惯/纠偏佐证）**：`voted_id` 具备来自 `ocr_profile`/`profile_terms`/`ocr_habit`/`habit_match`/`learned_correction` 或 `>= 5.2` 的 `ocr_file` 累计得分 `>= 3.0`（故意排除 `focused_context` 与 `ocr_alias` 防前缀/焦点偏置）；
       - **路径 4b（零画像冷库源码原词/邻接词核验）**：当数据库尚无画像累积时，核验 `vision.evidence` 原样出现在 OCR、不含任何项目名/唯一别名、满足字符长度下限（`>= 4` 字母数字字符，纯 ASCII 需 `>= 6`），且冲突项目数量在 `1..2` 之间并与目标项目均有绑定且存在的本地目录，通过 `project_inspection.search` 验证整词或按界面分隔符切分后的 2–4 个子词**全部命中目标项目且不同时全部命中任一冲突项目**。
  - 若 `_host_ui_corroborated` 成立，`pending.route` 清除陈旧 `image_conflict`/`needs_confirmation` 并标为清晰归属（保留焦点项目冲突与独占源码报错的拦截）。
- **单轮只读直查与跨线防串边界（`workbench/harness.py`）**：
  - 在决策循环外预存 `pre_vote_prior = prior`（避免首轮格式重试覆写）。
  - 在 `inspect` 未指定文本项目时，针对 `user_authored and not positive_named and not positive_has_ambig and images` 调用 `_draft_image_target` 计算 `ins_screen`，并强制校验既不在 `explicit_excluded_ids` 也不包含跨项目附件；仅当 `decision.get("relation") != "same"` 或 `pre_vote_prior["line"] == ins_screen["id"]` 时直接 `enter_project(line)` 并读取源码回答（同时完整保留 `CM-C10-025` / `T10` 对误带 `relation="same"` 跨项目换图的拦截，以及空白图/对半对比分屏不读代码的红线）。

## 三角色评审与验收闭环（VEECO-ENG-011）

- **方案 Review Agent**：编码前指出 `low` 路由需从 `candidates` 之外额外暴露全部候选证据、独占 `ocr_file` 须设为 `score >= 5.2`、路径 `4a` 须排除 `focused_context`/`ocr_alias`、`4b` 须检查所有冲突目录绑定存在及邻接 DOM 分词检索，以及 `pre_vote_prior` 外置循环等关键边界，全部吸收。
- **验收 Agent 独立核验（`PASS`：`P0 = 0, P1 = 0`）**：核查全量代码差异、正反边界（包括误判栈跟踪、焦点击穿、通用短词 `"保存"`、跨线换图）与测试真实性，留档 1 条 `P2`（双名并存且额外信号逆转时的极端分支）与 2 条 `P3`（`_candidate_files` 420 文件扫描上限与单测 3 直接调用形态）作非阻塞记录。

## 验证记录

- **定向回归与 540 基准**：`PYTHONPATH=.:tests python3 -m unittest tests.test_secretary_visual_host_ui_and_direct_inspect tests.test_secretary_harness tests.test_secretary_visual_draft tests.test_secretary_smart_harness tests.test_secretary_scope_boundaries tests.test_semantic_corpus tests.test_routing_replay tests.test_context_memory_540` — **647 tests OK (skipped=3)**（含 `[调度回放] 共 460 项，通过 460` 与 `543/543` 上下文基准，并同步更新 `CM-C06-037`、`T08`、`P001–P004/P010/P017/P055/P073` 及 `CM-C10-025` 夹具映射）。
- **真实多模态模型纯冷启动复现（独立临时库 + 零历史消息 + 零 Veeco 画像，独立界面截图样本 + `antigravity` `gemini-pro-orchestrator-neon` 高）**：
  - 复现 A（双图样本 +「这个展示可以优化一下吗？」）：冷启动单轮 `calls = 1`、`23.5s` 直接归属 `veeco` 并确认任务，无 `draft_project` 反问。
  - 复现 B（单图样本 +「这里为什么有两根横线」）：冷启动单轮 `calls = 3`、`31.2s` 直接 `inspect` `veeco` 并基于 `static/bot.js` 与 `static/app.css` 源码回答，无「要查『veeco』项目吗？」反问。
- **CI 全量门禁**：`bash scripts/verify.sh --ci` 通过（退出码 `0`）。
