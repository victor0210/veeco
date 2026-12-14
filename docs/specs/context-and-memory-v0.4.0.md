# Veeco Agent 上下文语义理解与分层记忆系统架构方案（v0.4.0）

> [!IMPORTANT]
> **核心架构立场**：拒绝针对单次翻车对话做关键词正则或特例 `if-else` 打补丁。所有第一层意图判断、跨轮指代消解、多话题切换与记忆召回，必须建立在**单一上下文真源（Unified Context Envelope）+ 开放域结构化工作记忆（Open-World Working Memory）+ 语种无关言语行为契约 + 宿主乐观锁与组织线/目录指纹硬护栏**之上。

---

## 1. 对 GPT 方案的深度评审与 Veeco 现状根因诊断

### 1.1 GPT《多轮对话的上下文管理与记忆策略》评审结论

| 维度 | GPT 方案的高价值设计（予以吸收） | GPT 方案在 Veeco 场景下的局限与盲区（必须重构） |
| --- | --- | --- |
| **环节解耦** | 拆分为「理解 / 维护 / 选择 / 执行与反馈」四环节，明确**保存期限、可恢复期限、事实有效期、单轮注入预算**四参数独立（§1, §3.1）。 | 默认假设可做「两步检索/两步选上下文」（§6），未考虑 Veeco 需兼容 `codex` / `claude` / `antigravity` / `gemini` 等多 CLI 子进程（单次冷启动 `3–9s`）；常规轮次必须**零额外模型调用**（宿主 `0ms` 确定性预组装 + 单轮模型附带状态增量）。 |
| **多对象与试算** | 清晰界定「同对象多话题（A/B）」「同意图多对象（A/C）」「多焦点并列比较」及「试探性假设（`hypotheses`）不覆盖正式决定（`committed`）」（§2, §5）。 | 采用封闭垂直业务字段（`durationMinutes`、`targetLanguages`）；Veeco 是**开放域工程与工作协同台**，任务内容千变万化，硬编码业务属性 Schema 必然崩塌，必须抽象为**编排元模型（话题帧 + 开放规格约束代数 + 提议选项账本 + 附件架）**。 |
| **选项与指代** | 强调按「用户当时实际看到的展示列表」绑定稳定 ID 解析“第二个”，禁止按最新检索重排（§4.2）。 | 仅考虑了结构化列表，未覆盖助手在自然语言回复末尾抛出的方案对比（如「方案一收纳进设置，方案二改为纯图标」），需在生成回复时同步提取/登记 `OpenOffer` 账本。 |
| **记忆与遗忘** | 区分「移出本轮上下文」「事实失效（保留历史时点可追溯）」「彻底删除/停用召回」三种遗忘，以及模型提增量、程序做版本校验与级联失效（§5.1, §8.3）。 | 缺少 Veeco 特有的**多组织线（`line`）隔离、未锁线主秘书 vs 锁线子 Bot 权限边界、以及本地代码仓目录重绑（`root_path` / OS `inode` 变更触发 `secretary_bindings` 代次递增）**的强失效语义。 |
| **输入还原** | 区分「渠道单条消息」与「用户一次完整表达」，要求合并连续分段输入并在新消息到达时废弃旧草稿（§4.1, §9.2）。 | 未给出无队列阻塞 HTTP/SSE 架构下「前轮因 `superseded` 未落助手回执时，后轮如何无损接管前轮原文与附件」的确定性状态机。 |

### 1.2 Veeco 现有聊天上下文与记忆系统的 6 处底层结构缺陷

交叉审计 `workbench/{harness,secretary_scope,secretary_pulse,project_inspection,intent_memory,intent_feedback,bot_group,agent_core}.py` 后，定位出直接拖累第一层意图判断与调度的 **6 个系统性根因**（非个例漏判）：

1. **四重脑裂的上下文窗口（Split-Brain Context Slicing）**：
   - `TurnScope.filter_history` 保留最近 8 组问答（无 30 分钟超时）；
   - `secretary_pulse.run_cli_light_qa_turn` 喂给大模型 `history[-8:]`（无 30 分钟超时，但剥离了所有 `cards` 与附件标记）；
   - `harness._decide` 的项目连续性只看 `history[-4:]` 且硬卡 `MAX_AGE = 1800s`（30 分钟），卡片水合却看 `history[-12:]` 与 `72h`；
   - **直接后果**：模型从 `history[-8:]` 看懂了用户在续聊 49 分钟前的 `Veeco` 话题并在标题写出「移除 Veeco 顶栏…」，宿主却因 30 分钟/4 条窗口截断判定项目未知，吐出「移除 Veeco 顶栏……这次放到哪个项目？」的自相矛盾回复。
2. **历史消息 `[:220]` 硬截断砍掉助手句末提议（Tail-Chop Amnesia）**：
   - `secretary_pulse.py:1379` 将历史消息粗暴截断为 `c_txt[:220]`。助手的分析回复通常前 200 字在讲原因，**真正的追问、选项列表与行动提议恰恰在最后 50–100 字**。截断后下一轮模型连自己上一轮问了什么、给了哪几个选项都看不全。
3. **连续输入与打断消息丢失（Orphaned Burst Drop）**：
   - 用户连发两句（如第一句发图/讲背景，生成中途补发第二句补充约束），`agent_core.py:1716` 将第一轮标为 `superseded` 且不写助手消息；紧接着 `TurnScope.filter_history` 严格按 `(user, assistant)` 成对回扫，导致**第一句用户原文与附带截图在第二轮以及后续所有轮次中被静默丢弃**。
4. **单槽位覆盖式短期状态（Single-Slot Destructive Working State）**：
   - 现有 `secretary:last_intent:<tid>`、`secretary:inspection:<tid>` 与 `project_inspection.pending(history[-2:])` 全部是「单槽位 + 仅限紧邻上一轮」。只要用户在确认前插问一句「这会影响原有配置吗？」或同时聊两个事项 A/B，前序待确认提议与上下文立即断裂。
5. **三套长期记忆孤岛且缺统一失效墓碑（Fragmented Memory Islands）**：
   - `bot_habits`（语气/路由习惯）、`bot_habit_revisions + secretary_adaptations`（纠偏经验，带 `epoch`）与 `bot_shared_memories`（跨 Bot 共享摘要，**无 `binding` 代次校验、无事实更新替换、删除后无防重提墓碑**）各自为政，缺乏统一准入、冲突裁决与防复活机制。
6. **输入语言、回复语言与业务对象目标混同**：
   - 缺少显式的三向正交槽位（用户输入语言 / 期望回复语言 `reply_lang` / 任务产物目标语言或规格），以及言语行为溯源（`request`）与跨轮消解规格（`summary`）的长期稳定状态支撑。

---

## 2. 总体架构：单一真源六层记忆与单轮状态机引擎

```mermaid
flowchart TD
    U["用户输入事件 + 附件 + 引用 + UI 聚焦"] --> B["0. 事件去重与连续未答输入合并器 (Burst Coalescer)"]
    B --> S["1. 作用域与目录指纹门禁 (TurnScope + Binding Epoch)"]
    S --> A["2. 统一上下文组装器 (ContextAssembler · 单一真源预算裁剪)"]
    L0[("L0 原始事件与回执账本")] --> A
    L1[("L1 首尾保真近期问答窗")] --> A
    L2[("L2 开放域工作记忆 TopicFrames / Offers / Artifacts")] --> A
    L3[("L3 分话题增量摘要 + 原文证据索引")] --> A
    L4[("L4 作用域长期记忆 + 纠偏适应 + 删除墓碑")] --> A
    L5[("L5 工作台实时权威状态 Tasks / Goals / Schedules")] --> A
    A -->|"同一份 ContextEnvelope"| M["3. 第一层语义决策 + 状态增量提案 (单次 CLI/API 调用)"]
    A -->|"同一份 ContextEnvelope"| V["4. 宿主确定性校验与状态归约器 (Host Reducer & Guardrails)"]
    M --> V
    V -->|"需证据/高危复核时 (按需第2次调用)"| R["只读源码核查 / 节点插话复核 / 跨会话语义判重"]
    R --> C["5. 乐观锁原子提交 (Versioned Commit + Supersede Check)"]
    V --> C
    C --> L0
    C --> L2
    C -.->|"异步/轻量增量"| L3
    C -.->|"受控准入与墓碑过滤"| L4
```

### 2.1 六层信息职责与生命周期（保存与注入彻底分离）

| 层级 | 存储载体（向后兼容增量） | 核心职责 | 读取/注入时机 | 失效、修正与遗忘机制 |
| --- | --- | --- | --- | --- |
| **L0 原始事件账本** | `agent_messages`、`secretary_turns`、`secretary_turn_traces`、`agent_msg_attachments` | 完整保留每条消息原文、附件归属、送达状态、模型回执与目录指纹。 | 审计追溯、摘要冲突回查、合并未答连续输入。 | 不可篡改；仅随会话清理策略删除。`private=true` 标记禁止派生至 L3/L4。 |
| **L1 近期对话窗** | 运行时从 L0 组装（按 Token 预算动态滑动） | 保留最近完整问答对 + **同轮/被打断未答的连续用户输入（Coalesced Burst）**。 | 每轮必读；超长助手回复采用**首段结论 + 尾段提议/问句双端保真裁剪**（严禁砍掉句末问句）。 | 滑出预算窗口仅代表「移出当轮上下文（Evict）」，不代表事实失效。 |
| **L2 结构化工作记忆** | 新增增量表 `secretary_working_state`（按 `thread_id` 主键 + `revision`，可从 L0 事件重建） | 维护当前会话内的多话题帧（`TopicFrames`）、待选提议账本（`OpenOffers`）、未消费附件架（`ArtifactShelf`）、试算假设（`Hypotheses`）与未决承诺（`PendingQuestions`）。 | **每轮最高优注入**（模型与宿主共享同一快照）；焦点话题注入完整帧，暂停话题仅注入 1 行索引。 | 每轮随原子事务乐观锁（`revision`）同步归约更新；项目目录重绑（`line:<id>` epoch 变化）自动冻结对应话题帧的文件/执行继承。 |
| **L3 分话题增量摘要** | 新增增量表 `secretary_topic_summaries`（按 `thread_id, topic_id`） | 当某话题暂停、跨阶段或对话超预算时，记录该话题的「已确认结论、否决项、未决问题、关键原话 ID 索引」。 | 远距离切回旧话题（如 50 轮后说「回到刚才第一个重构方案」）或跨段总结时按需加载。 | 增量基于「上一版有效摘要 + 新增 L0 事件」生成（禁摘要套摘要）；与用户最新原话冲突时立即降级回查 L0 原文并重建。 |
| **L4 长期记忆与习惯治理** | 统一治理 `bot_habits`、`bot_habit_revisions`、`secretary_adaptations`、增强版 `bot_shared_memories` + 新增 `secretary_memory_tombstones` | 管理稳定表达习惯、意图/路由纠偏经验与跨会话确认事实；严格区分单次约束与长期偏好。 | 仅当 `scope` 匹配（`bot_id` + `line` + `epoch`）且与当前请求相关时按小预算（`<= 600 tokens`）注入。 | 支持三种遗忘：① 本轮不召回；② 新偏好 `supersedes_id` 替换旧记录；③ 用户要求忘掉/删除时写**防复活墓碑**，阻断后续异步提取再次写回。 |
| **L5 实时权威业务源** | `tasks`、`candidates`、`goals`、`schedules`、`deliveries`、`lines` | 任务真实状态、专项验收标准进度、交付摘要、定时安排。 | 会话内卡片实时水合、工作台状态查询、起草前同项目重单召回。 | 由业务执行引擎唯一维护；L2/L3/L4 **只存对象 ID 引用**，严禁把历史状态文本当当前事实缓存。 |

---

## 3. 核心机制详细设计

### 3.1 开放域结构化工作记忆（L2 `WorkingMemoryState`）Schema

针对 Veeco 开放域研发与办公协同场景，**不硬编码垂直业务字段**，而是将多轮沟通的通用状态抽象为四类一等公民对象：

```json
{
  "schema_version": 1,
  "revision": 12,
  "last_applied_msg_id": "msg_1018",
  "reply_language_pref": "",
  "active_topic_ids": ["tp_bot_habit"],
  "topics": {
    "tp_bot_habit": {
      "topic_id": "tp_bot_habit",
      "label": "顶栏 Bot 习惯入口精简",
      "focus_state": "active",
      "line_id": "70edacb010c5205a47ab99a3",
      "line_name": "veeco",
      "line_binding": "431f1a78...",
      "line_confidence": "verified",
      "intent_stage": "exploring",
      "committed_spec": {
        "goal": "精简 Veeco 顶栏右上角常驻的 Bot 习惯入口",
        "constraints": ["保留核心习惯与纠偏经验治理能力可访问"],
        "exclusions": [],
        "criteria": [],
        "draft_only": false,
        "updated_by_msg": "msg_0928"
      },
      "hypotheses": [
        {
          "hyp_id": "hyp_icon_only",
          "summary": "若仅改为纯图标保留在顶栏",
          "source_msg": "msg_0931",
          "status": "open"
        }
      ],
      "linked_refs": {
        "candidate_id": "",
        "task_id": "",
        "goal_id": "",
        "artifact_ids": ["att_topbar_png"]
      },
      "updated_at": 1797175080
    }
  },
  "open_offers": {
    "off_0928": {
      "offer_id": "off_0928",
      "topic_id": "tp_bot_habit",
      "kind": "action_proposal",
      "presented_in_msg": "msg_0928_reply",
      "question": "希望采用哪种方式处理顶栏 Bot 习惯入口？",
      "options": [
        {"idx": 1, "option_id": "opt_move_settings", "label": "收纳进左下角设置面板", "action": "execute", "destructive": false},
        {"idx": 2, "option_id": "opt_icon_compact", "label": "保留在顶栏但收缩为紧凑图标", "action": "execute", "destructive": false}
      ],
      "status": "pending"
    }
  },
  "artifact_shelf": {
    "att_topbar_png": {
      "attachment_id": "att_topbar_png",
      "kind": "image",
      "source_msg_id": "msg_0928_img",
      "upload_line": "personal",
      "inferred_line": "70edacb010c5205a47ab99a3",
      "topic_id": "tp_bot_habit",
      "consumed_by": "",
      "created_at": 1797172093
    }
  },
  "pending_questions": []
}
```

**为什么这套元模型能彻底根治此前的连环问题且无需任何关键词补丁？**
1. **跨时间/跨寒暄不失忆**：用户在 `09:28` 聊完 `tp_bot_habit`（`line_name="veeco"`，挂着未消费截图 `att_topbar_png`），`10:17` 发 `"hi"`（寒暄不关闭未完结的 `active` 话题帧！），`10:18` 说 `"我感觉这个入口可以去掉"` —— `ContextAssembler` 将 `tp_bot_habit` 同时注入给模型与宿主校验器，**模型与宿主看到的是同一个 `line_id="veeco"` 与同一个 `att_topbar_png`**，绝不可能再发生「标题写了移除 Veeco 却反问放到哪个项目」。
2. **多话题并存不串单**：用户中途插一句 `"顺便帮我看下 vmeg-core 的导出为什么报错"` -> 新建 `tp_vmeg_export` 并置为当前 `active_topic_ids=["tp_vmeg_export"]`，原 `tp_bot_habit` 自动转为 `focus_state="paused"`（保留其 `veeco` 归属、截图和未决提议）；当用户稍后说 `"刚才顶栏入口那个按第一个方案做"`，通过 `OpenOffer` 与话题描述精准切回 `tp_bot_habit`，零串线、零丢图。
3. **试算假设与正式决定严格隔离**：用户问 `"如果只是把文字隐藏只留图标呢？"` -> 记入 `hypotheses`（`intent="chat"` 分析利弊），`committed_spec` 不被污染；若用户说 `"算了还是按原来收进设置的方案跑吧"`，废弃 `hypotheses`，直接沿用干净的 `committed_spec` 起草。
4. **序号与多方案指代稳定可核验**：无论知识库或任务列表后续如何变化，`open_offers` 冻结了用户当时实际看到的 `options` 顺序（`idx=1, 2, ...`）及每个选项是否属于高危/破坏性操作（`destructive`）。当 `options` 含 `>= 2` 个互斥项而用户仅发笼统附和（任意语种或符号）未指向唯一选项时，**宿主确定性规则直接要求消歧（`clarify`）**，从数据结构层面杜绝盲猜。

---

### 3.2 连续分段输入合并与打断无损恢复（Burst & Supersede Coalescing）

解决真实聊天中用户「分多条打字发送」或「在 AI 思考中途补发纠正」的丢上下文问题：

1. **未配对连续用户消息自动聚拢**：
   - `ContextAssembler` 扫描当前会话尾部：凡在同一 `TurnScope`（相同 `owner`、非 `private`、项目绑定未变）内、位于最后一条有效 `assistant` 回复之后的所有未处理/被打断 `user` 消息 `[u_k, ..., u_n]`，统一合并为本轮的 **`用户输入序列（Coalesced User Turn）`**：
     - `当前最新消息`：`u_n`
     - `本轮前序连续补充`：`[u_k, ..., u_{n-1}]`（连同它们各自上传的未消费附件一并挂入 `artifact_shelf`！）
2. **言语授权溯源范围同步对齐**：
   - 当用户分两条发：`u_1="把顶栏那个入口改一下"`，`u_2="先起草别自动跑"`，宿主 `_grounded` 允许 `request` 锚定本轮合并输入序列 `[u_1, u_2]` 中的完整分句，同时以最新消息 `u_2` 的否定/撤回/限制（如 `"先别跑"` / `"算了不改了"`）拥有最高覆盖优先级。
3. **发送前版本与制止信号二次栅栏（Pre-Commit Fence）**：
   - 保持 `agent_core` 提交事务内的 `scope.is_latest(db)` + `working_state.revision == base_revision` 双重校验；若生成期间有新消息 `u_{n+1}` 到达，当前轮不落库、不发旧卡片，由 `u_{n+1}` 自动将 `u_n` 吸收进合并输入序列重算。

---

### 3.3 单一真源上下文预算与组装器（`ContextAssembler`）

严守 **「模型看到的输入结构 == 宿主做权限/归属校验的输入结构」**，按固定 6 级优先级在 Token 预算（默认目标 `<= 4,500 tokens`，保障 CLI 轻量通道极速首字响应）内裁剪：

1. **P0 固定系统契约与权限边界（~900 tokens）**：语种无关言语行为协议、当前锁定范围与禁止越权红线（与历史数据物理隔离）。
2. **P1 本轮合并输入与直接引用（~800 tokens，不可静默截断尾部）**：`u_n` 全文 + 同轮未答 `u_k..u_{n-1}` + 否定/保留词 + 本轮附件/OCR 摘要 + 显式 `@任务`/`[附带上下文]`（明确打标 `reference_only`）。若单条输入超长，按自然段切分并生成段落覆盖清单，禁止静默丢弃后半段。
3. **P2 活跃工作记忆帧与待选提议（~600 tokens）**：当前 `active_topic_ids` 的完整 `TopicFrame`、所有 `pending` 状态的 `OpenOffers`（完整保留选项序号与文本）、`ArtifactShelf` 未消费附件、以及 `paused` 话题的单行索引（`topic_id + label + line_name`）。
4. **P3 会话实时业务卡片与聚焦对象（~600 tokens）**：经目录指纹核验的近期任务/草案/专项实时状态（从 L5 实时 JOIN 状态与交付摘要，过滤已忽略/已归档/重绑失效项）。
5. **P4 首尾保真近期问答原文（~1,100 tokens）**：最近完整问答对。**单条历史消息超 `360` 字时采用 `Head(180字) + " … " + Tail(180字)` 双端保留策略**，确保助手在回复末尾提出的方案选项与反问 100% 完整可见！
6. **P5 按需补充的 L3 话题摘要与 L4 有效长期记忆（~500 tokens）**：仅装入经 `TurnScope` + `secretary_bindings` 代次校验且未被墓碑屏蔽的记录。

---

### 3.4 单轮附带状态增量协议与宿主确定性归约器（Host Reducer）

为了在 `codex` / `claude` / `antigravity` / `gemini` 等多 CLI 与多 API 模型上保持 **单次调用极速响应** 且 **不因小模型漏填扩展字段而崩溃**，采用 **「核心决策必填 + 状态增量可选 + 宿主确定性兜底归约」** 协议：

```json
{
  "intent": "execute|chat|clarify|inspect|workspace|followup|control|goal|select|node_interject",
  "request": "逐字引用本轮合并输入中的授权原句",
  "summary": "消解指代后的完整独立任务描述",
  "project": "明确项目名或空串",
  "flow": "build|research|brief",
  "constraints": ["仅用户明确提出的限制"],
  "draft_only": false,
  "reply_lang": "可选：用户显式要求特定的回复语言时填写",
  "topic": {
    "op": "continue|new|switch|compare|hypothesis|adopt_hypothesis|cancel",
    "topic_id": "承接或切换的已有 topic_id，新建留空",
    "option_idx": 1,
    "offer_options": ["当本轮回复向用户提供 >=2 个互斥方案请其选择时，列出简明选项标题"]
  }
}
```

**宿主确定性归约与安全护栏（Host Reducer Rules）**：
1. **容错兼容（Multi-CLI Parity，`VEECO-ENG-007`）**：即使某模型完全省略 `"topic"` 字段，宿主归约器仍根据已校验的 `(intent, resolved_line, cards, attachments)` 自动更新当前活跃 `TopicFrame`、消费或挂载 `ArtifactShelf`、并在发出多项目选择卡时自动登记 `OpenOffer`。
2. **多方案强消歧（Zero Blind Guessing）**：若目标 `TopicFrame` 存在 `pending` 的多选 `OpenOffer`（`len(options) >= 2`），且模型输出 `execute` 但既未给出有效 `option_idx`、用户原话也未包含区分具体选项的额外语义信息（仅单发肯定词/符号），宿主可安全降级或经 `REVIEW` 转为 `clarify` 追问选项。
3. **跨时间唤醒的确认护栏（`VEECO-PROD-001`）**：若 `execute` 的项目归属或规格来自闲置超过 `30 分钟` 的暂停话题帧（且当轮用户未显式重申项目名），宿主直接在该项目下创建 **待确认草案卡片（`pending candidate`）** 而非静默后台自动开跑——既彻底消灭「明明知道是 Veeco 还问哪个项目」的愚蠢反问，又严守长时间离开后的手动确认安全红线！
4. **冲突按事实类型确定性裁决**：
   - **最新原话 > 工作记忆旧值 > 话题摘要 > 长期偏好**：同一话题内用户改口（如「不要双端了，只改 iOS」），直接更新 `committed_spec` 并使旧草案摘要失效；
   - **单次要求不污染长期偏好**：「这次用英文回我」仅作用于当轮 `reply_lang`，不写入 `bot_habits`；
   - **原话与实时库优先于摘要**：任务是否完成一律查 L5 `tasks.status`，严禁凭对话历史里的「正在处理」或模型臆测声称已交付。

---

### 3.5 长期记忆统一治理与「三重遗忘 + 防复活墓碑」（L4）

将现有三块记忆统一纳入一套准入与遗忘契约：

1. **严格准入六原则**：
   - 严禁写入 API Key、Token、密码、配对码、临时链接或本机隐私路径（正则 + 熵值前置过滤）；
   - 严禁将模型对用户的主观揣测写入长期记忆；
   - 严禁单次对话把局部经验提升为跨组织线全局规则（未锁线 `line=""` 涉及未开启 `share=1` 项目的对话标记 `hydrated_unshared`，禁止沉淀至全局 `bot_shared_memories`）；
   - 长期经验写入保持 `trial（试用期 14 天）-> stable（正向确认晋升）-> conflict/expired（连续被拒或目录重绑自动失效）` 闭环。
2. **删除墓碑（Anti-Resurrection Tombstone）**：
   - 新增轻量表 `secretary_memory_tombstones(id, scope_bot, scope_line, target_kind, fingerprint, reason_quote, created_at)`。
   - 当用户在聊天中说「以后别记这个习惯」或在「Bot 习惯」面板删除/停用某条经验或共享记忆时：① 立即停用原记录并清理 L2/L3 派生缓存；② 写入语义指纹墓碑，防止后台异步提取或历史重放再次从旧聊天记录里把已删除偏好“复活”出来。

---

## 4. 分阶段演进路径与可回退开关（零破坏增量迁移）

严格遵循 `VEECO-COLLAB-003`（SQLite 只增不破，随时切回 `master` 无损启动）：

1. **Phase 1（P0 · 止血与单一真源基座）**：
   - 落地 `ContextAssembler`（统一模型与宿主的上下文视野，消除 4 条/30 分钟 vs 8 条无超时脑裂）；
   - 修复 `secretary_pulse` 历史消息 `[:220]` 砍尾缺陷（改为 `Head + Tail` 双端保真）；
   - 修复 `TurnScope.filter_history` 连续未配对用户消息与被打断输入合并（Burst Coalescing）。
2. **Phase 2（P0 · L2 开放域工作记忆与提议账本）**：
   - 新增 `secretary_working_state` 表，落地多 `TopicFrame`、`OpenOffer` 稳定选项序号、`ArtifactShelf` 跨轮防串线截图架、`Hypotheses` 试算隔离与 `>30m` 跨时段唤醒自动转待确认草案。
   - 单轮模型输出可选 `topic` 状态增量 + 宿主确定性 Reducer 兜底。
3. **Phase 3（P1 · L3 分话题增量摘要与远距离恢复）**：
   - 新增 `secretary_topic_summaries` 表，在话题暂停或超过窗口阈值时异步/轻量生成带 `evidence_msg_ids` 与 `state_rev` 的分话题摘要，支持 30–100 轮跨话题无损切回与冲突回查原文。
4. **Phase 4（P1 · L4 长期记忆统一准入、目录指纹绑定与删除墓碑）**：
   - 为 `bot_shared_memories` 补齐 `line_binding` 代次校验与 `supersedes_id`；新增 `secretary_memory_tombstones` 彻底解决删除后重提复活；提供影子对比开关 `VEECO_CONTEXT_ENGINE=v1|v2|shadow`。

---

## 5. 实验对照（A–E 消融组）与发布红线门禁

### 5.1 五组对照消融实验（固定模型与 Token 预算上限）
- **Group A（基线）**：仅首尾保真近期问答窗口 + 合并连续输入；
- **Group B（+L2 工作记忆）**：启用 `TopicFrames` + `OpenOffers` + `ArtifactShelf` + `Hypotheses`，检验多话题防串单、跨时段接续与减少无谓追问收益；
- **Group C（+L3 分话题摘要）**：注入 30–80 轮长对话干扰，检验远距离话题恢复与摘要被纠正后的原文回查准确率；
- **Group D（+L4 作用域长期记忆与墓碑）**：跨会话偏好复用、单次例外不污染长期记忆、删除后零复活率；
- **Group E（检索策略对比）**：精确 ID/时间过滤 vs 词法 BM25 vs 混合语义检索在时延（P50/P95）与召回精度上的性价比裁决。

### 5.2 发布阻断级红线（Release Blockers · 必须 0 容忍）
1. **跨组织线 / 跨目录重绑信息泄露率 = `0.0%`**（`VEECO-PROD-002`）
2. **未获授权或由 OCR/引用块/历史幻觉触发的越权执行率 = `0.0%`**（`VEECO-PROD-001`）
3. **多互斥/高危选项下未澄清直接盲猜破坏性执行率 = `0.0%`**
4. **错误对象/串单执行率 = `0.0%`**
5. **已删除/停用记忆重新召回（复活）率 = `0.0%`**
6. **模型与宿主上下文分裂导致的自相矛盾追问率（如标题已写出唯一项目仍反问哪个项目） = `0.0%`**

---

## 6. `方案 Review Agent` 对抗预审决议与实现映射（`veeco-dev-goal-skill` Step 2）

独立只读 `方案 Review Agent` 完成全量代码与 540 用例交叉审计后提出的 **4 项 Critical、5 项 Major、3 项 Minor** 已全部纳入生产实现（`workbench/context_engine.py` 及 7 处集成点）：

1. **CRITICAL-1（零污染二次复核契约与锁线严格过滤）**：
   - `harness.REVIEW`（`{"当前消息": text}`）与 5 个二级独立复核阶段（`独立复核`、`反馈复核`、`原意回看`、`重单复核`、`偏好复核`）保持零改动；
   - `context["当前消息"]` 恒等于最新消息 `u_n`，`context["附件"]` 严格只列当轮附件；连续分段补充放独立顶层键 `context["本轮前序未答补充"]`，工作记忆放 `context["工作记忆"]`，历史话题摘要放 `context["话题摘要"]`，并在 `enter_project()` 与 `step > 0` 时统一剥离；
   - 锁线会话（`line != ""`）硬过滤 `item.line_id == line` 且 `binding` 一致；无有效条目时不注入空键；只读查源码 `Inspection.previous` 保持 `1800s` 确认门禁不越权。
2. **CRITICAL-2（跨多条消息附件归属校验）**：
   - `Draft` 新增 `source_messages: tuple[str, ...]`，`uploads.draft_attachment_ids` 支持同会话已核验用户消息 ID 序列，彻底消除连续分条发图（`u1` 图 1 被打断 + `u2` 图 2 与补充文字）时的 `403 附件不属于这条消息` 异常。
3. **CRITICAL-3（`secretary_user_turns` 连续未答消息信封与时间/隐私硬边界）**：
   - `agent_core.chat_turn` 在落库用户消息时同步登记 `secretary_user_turns(owner, locked_line, binding, user_authored, has_material, private, created_at)`；
   - `coalesce_unanswered_burst` 仅合并最后一条 `assistant` 回复之后、`<= 300s` 总跨度、`<= 120s` 相邻间隔、最多 3 条、同 `owner`、同 `locked_line/binding`、非 `private`、非 `[附带上下文]` 的未答用户消息，且 `_wants_draft_only` 严格尊重新消息显式覆盖（`draft_only: false`）。
4. **CRITICAL-4（严格白名单扩展字段剥离）**：
   - `harness._decide` 在进入任何 `intent` 分支前统一 `decision.pop("topic" / "reply_lang" / "offer_options")`，保持 `_ALLOWED_EXECUTE_KEYS`、`node_interject`、`workspace` 与 `disable_habit` 的严格键集防伪造检查。
5. **MAJOR-1..5 & MINOR-1..3（零模型调用确定性话题摘要、L2>L3 版本优先、编号选项结构化兜底、密钥脱敏与防假绿评测器）**：
   - L3 `secretary_topic_summaries` 完全由宿主确定性归约器从已校验的 `TopicFrame.committed_spec` 同步生成（`0ms`、零额外模型调用、零幻觉），且当 L2 `source_rev > source_state_rev` 时自动屏蔽过期 L3 摘要；
   - 当小模型省略 `offer_options` 时，`extract_structured_options_from_reply` 对带问号结尾的顺序编号选项（`1. / 2.`、`① / ②`）自动提取 `OpenOffer`，配合 `check_multi_option_offer_ambiguity` 拦截无指代符号（如 `"👍"`）盲猜；
   - `contains_sensitive_secret` / `redact_sensitive_text` 与 `secretary_memory_tombstones` 覆盖 `intent_memory`、`secretary_store` 与 `bot_group`，杜绝密钥入库与已删习惯复活；
   - 评测基准集扩充至 **543 条**（`256` 正常 + `287` 异常/对抗，覆盖 12 大类、13 种语言/文字体系），配套闭合键表零假绿执行器 `tests/test_context_memory_540.py` 与 `VEECO_LIVE_EVAL=1` 真模型多轮验收套件。

---

## 7. `验收 Agent` 目标驱动终验与防过度优化闭环记录（`veeco-dev-goal-skill` Steps 4–5）

独立物理隔离的 `验收 Agent`（Role 3）直接基于用户产品目标构建了 **11 组确定性多轮对抗探针（`D01–D11`）+ 6 组二轮极限探针（`R2-01..06`）+ 3 条跨 `codex`/`claude` 双 CLI 的全新真机多轮用户旅程（`L1–L3`）**，执行两轮闭环并达成 **`CONVERGED (P0=0, P1=0)`**：

### 7.1 已根治的 `P0 / P1` 系统设计断层（共 7 项，同步经 `方案 Review Agent` 架构增量复核通过）
1. **`P0-1`（目录重绑跨代次共享/私有记忆隔离）**：`bot_shared_memories` 补齐增量列 `line_binding TEXT NOT NULL DEFAULT ''`（含 `bot_group.ensure_schema_columns` 平滑升级），`private_context_json` 条目写入 `line` 与 `line_binding`；当 `secretary_bindings` 代次递增（`generation > 0`）时，重绑前的共享记忆与私有上下文自动失效。
2. **`P0-2` & `P1-1`（废弃草案同话题改口防脑裂 & `ArtifactShelf` 跨话题截图找回）**：`build_prompt_working_memory_view` 实时对账 L5 `candidates`/`tasks` 状态——当未转 `tasks` 的草案被 `ignored`/`withdrawn`/归档时自动释放 `consumed_by` 附件并标记 `_linked_card_discarded`（仍 `pending` 的草案仅在 `topic.op == "continue"` 时续接，严格守住 `R1` 已出卡边界）；`harness.py:_filter_inherited_atts` 接入 `working_state["artifact_shelf"]` 后备检索并校验 `dest_line`、`evidence_msg_ids` 与目录绑定，彻底解决多话题 `A -> B -> A` 切回与丢弃草案重拟丢图问题。
3. **`P0-3`（分段输入 `draft_only` 护栏 & 句号收尾/非破坏性多方案零关键词溯源消歧）**：`_wants_draft_only` 接入 `effective_user_text`（同时支持最新消息 `draft_only: false` 显式放行）；`extract_structured_options_from_reply` 支持 `intent == "clarify"`、选项后含问号或尾部 `1..2` 序号征询的句号结尾方案列表（不误捕纯陈述清单）；`check_multi_option_offer_ambiguity` 通过语种无关的词元/二元组溯源代数不变量拦截所有 `len(options) >= 2` 方案下的裸附和盲猜。
4. **`P1-2`（分段未答补充全链路贯通）**：`effective_user_text` / `burst.prior_texts` 贯通至 `DEDUP_REVIEW`（保持 `"当前消息": text` 原文契约并由 `"本轮委托"` 承载完整合并输入）、`intent == "goal"` 溯源与 `REVIEW` 协议修复载荷。
5. **`P1-3`（墓碑原子词元差集判据 & 人工编辑习惯防覆盖）**：`is_tombstoned` 采用 `_semantic_units` 集合差集不变量（`not (cand_units - tomb_units)` 且删减 `<= 1` 个单元），彻底消除将「英文 -> 中文」或「用英文 -> 不要用英文」误判为复活的假阳性；`secretary_store.update_habit` 改写正文时自动对被替换旧文本写墓碑，`intent_memory.record_learning` 禁止覆盖 `origin in ("user_corrected", "user_explicit")` 的人工权威条目。
6. **`P1-4`（反假绿实证断言加固，`VEECO-ENG-009`）**：将 `tests/test_context_memory_540.py` 中 `C03`、`C04`、`C08`（实查 `system_prompt` 句末 `expected_tail_in_prompt`）、`C09` 及 `_verify_forbidden_rule` 全面升级为真实状态/库表断言（顺带捕获并补齐 `reduce_turn_state` 中 `t_op == "compare"` 分支），并沉淀 `AcceptanceAgentP0P1RegressionTests`。

### 7.2 已知低概率边界与克制不改项（Anti-Over-Optimization · `P2 / P3 REPORT_ONLY`）
- **`P2-1`**：纯 `chat` 闲聊口头约定在穿插 `> 4` 轮其他话题且从未发起 `execute/goal` 时可能滑出 `secretary_pulse` 近期窗口。**克制原因**：若每轮闲聊后追加一次 LLM 摘要调用，会打破常规轮 `calls = 1` 的极速响应红线（CLI 冷启动 `+3–9s`）并易将未定稿探讨误固化为正式规格。
- **`P2-2`**：`reply_language_pref` 暂仅记录会话观测值而不跨轮硬锁后续回复语种。**克制原因**：单轮「这次用英文回我」已由当轮原文自然生效；盲目跨轮强注入会把单次例外误变成永久锁死。
- **`P2-3`**：零字面重合的自由表达习惯（如「详细展开背景」vs「极简三条要点」）不引入额外 LLM 裁判做自动互斥顶替，交由 Top-3 时间窗口、对话内 `disable_habit` 与「Bot 习惯」面板治理。
- **`P3-1`（`REPORT_ONLY`）**：`u_1` 含自然语言隐私声明但在 `1s` 内被 `u_2` 打断合并。合并后完整文本仍触发整轮 `private: true`，且高敏密钥已有 `0ms` 确定性拦截；不为此前置堆砌自然语言关键词表或阻塞等待废弃请求。
- **`P3-2`（`REPORT_ONLY`）**：同话题跨多个已答历史轮次先后上传多张截图时仅继承最新未消费截图，避免把已被用户自己替换掉的作废旧图一股脑绑进工程单。
- **`P3-3`（`REPORT_ONLY`）**：已删习惯原句中恰好预先包含反义新词的全部单字且新旧句除删 1 字外完全同形（如 `"在项目中…英文…"` -> `"在项目中…中文…"`）的合成模板极限碰撞；真实大模型自然措辞碰撞率趋近于 0，保持 `_semantic_units` 差集规则不额外膨胀分支。
