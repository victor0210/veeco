"""Unit & integration tests for zero-API turn distillation and central preflight triage."""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from unittest.mock import patch

from workbench import agents, task_queue, turn_distill
from workbench.store import Store, claim, confirm, create_candidate, finish, task_action


class TurnDistillAndPreflightTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.store = Store(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def _create_confirmed_task(self, *, flow="quick", agent="codex", title="测试任务", body="请帮我处理这个任务"):
        with self.store.tx() as db:
            cid = create_candidate(db, {
                "line": "personal",
                "title": title,
                "body": body,
                "criteria": "完整回应",
                "flow": flow,
                "agent": agent,
            })
            row = db.execute("SELECT version FROM candidates WHERE id=?", (cid,)).fetchone()
            confirm(db, [{"id": cid, "version": int(row["version"])}])
        return cid

    def test_incomplete_batch_wrapper_and_legacy_pending_card(self):
        title = "最倾向哪种设计？"
        options = [{"label": label, "recommended": idx == 0} for idx, label in enumerate(
            ["组合", "战报", "沙盘", "实况"])]
        inner = '{"questions":[' + json.dumps({
            "question": title, "options": options, "category": "preference", "context": "选择方向",
        }, ensure_ascii=False)
        fresh = task_queue.detect_agent_question(f"[VEECO_QUESTION]{inner}[/VEECO_QUESTION]")
        self.assertEqual(fresh["question"], title)
        self.assertEqual([o["label"] for o in fresh["options"]], [o["label"] for o in options])
        self.assertTrue(fresh["options"][0]["recommended"])
        self.assertEqual(fresh["triage"]["category"], "preference")
        tid = self._create_confirmed_task()
        legacy = dict(fresh, question=inner, options=[], questions=[{"question": inner, "options": []}])
        with self.store.tx() as db:
            task_queue.set_pending_question(db, tid, legacy)
            card = task_queue.get_pending_question(db, tid)
            self.assertEqual(card, task_queue.pending_questions_map(db)[tid])
            self.assertEqual(card["id"], legacy["id"])
            self.assertEqual(card["questions"], fresh["questions"])
            task_queue.answer_pending_question(db, tid, "", option_index=2)
            event = db.execute("SELECT body FROM events WHERE task=? AND kind='agent_answer'", (tid,)).fetchone()
            self.assertEqual(json.loads(event["body"]), {"question": title, "answer": "沙盘"})

        broken = turn_distill.parse_veeco_question_payload(inner[:35])
        self.assertNotIn('"questions"', broken["question"])
        self.assertEqual(broken["options"], [])

    def test_zero_api_distill_short_vs_long_and_archive(self):
        short_out = "已完成修复，单测全部通过。"
        d_short = turn_distill.distill_turn_output(short_out, flow="brief")
        self.assertFalse(d_short["should_collapse"])
        self.assertEqual(d_short["source"], "heuristic")

        long_out = (
            "核心结论：已完成调度中台蒸馏层、中枢预检门禁与前端折叠结论卡的全链路改造。\n\n"
            "### 一、后端核心改造\n"
            "- 新增零外部 API 依赖的 `workbench/turn_distill.py`，支持规则摘要提炼与风险/偏好/实现三类预检分诊。\n"
            "- 在 `workbench/task_queue.py` 与 `workbench/store.py` 接入结构化与自然语言提问拦截，低风险实现细节自动按最优推荐项继续执行。\n"
            "- 在 `workbench/agents.py` 注入统一自治预检与输出契约，跨引擎模型均能优先结论先行并减少无效打断。\n\n"
            "### 二、前端体验升级\n"
            "- 在 `static/a2ui.js` 落地结论置顶卡片与按需展开/收起切换，长篇回复不再霸屏，同时保留完整原文可查。\n"
            "- 在 `static/slash_plan.js` 升级交互确认卡，同屏展示背景摘要、分诊徽标、详细分析折叠与一键按推荐继续按钮。\n"
            "- 完整覆盖浅色、暗色（Codex 皮肤）与移动端窄屏布局，严格遵循 CSP 零内联样式规范，无横向溢出。\n\n"
            "### 三、验证与回归\n"
            "- 全量 Python 单测、Node 语法检查与 Playwright 视觉自检全部通过，历史任务向后兼容无需数据迁移。\n\n"
            "### 依据与备注\n"
            "- 仅改动隔离 worktree 分支，不依赖任何本地 API Provider。\n"
        )
        d_long = turn_distill.distill_turn_output(long_out, flow="brief")
        self.assertTrue(d_long["should_collapse"])
        self.assertIn("调度中台蒸馏层", d_long["headline"])
        self.assertGreaterEqual(len(d_long["bullets"]), 2)
        self.assertLessEqual(len(d_long["bullets"]), 4)
        # Archive flow must never collapse verbatim text
        d_arch = turn_distill.distill_turn_output(long_out, flow="archive")
        self.assertFalse(d_arch["should_collapse"])

    def test_structured_summary_block_parsed_and_stripped_on_delivery(self):
        tid = self._create_confirmed_task(flow="quick", agent="codex", body="生成分析报告")
        raw_out = (
            '[VEECO_SUMMARY]{"headline":"已完成性能优化，接口延迟下降 42%","bullets":["合并重复查询","启用内存缓存"],'
            '"quick_options":[{"label":"继续压测","prompt":"对优化后的接口跑一轮压力测试"}]}[/VEECO_SUMMARY]\n\n'
            + ("详细分析正文内容，涵盖查询计划、索引命中率、缓存失效策略与压测数据分布。" * 25)
        )
        with self.store.tx() as db:
            job = claim(db, {"codex"})
            finish(db, job, {"output": raw_out})
            deliv = db.execute("SELECT body FROM deliveries WHERE task=?", (tid,)).fetchone()
            self.assertNotIn("[VEECO_SUMMARY]", deliv["body"])
            ev = db.execute(
                "SELECT body FROM events WHERE task=? AND kind='turn_assistant' ORDER BY id DESC LIMIT 1",
                (tid,),
            ).fetchone()
            turn_data = json.loads(ev["body"])
            self.assertEqual(turn_data["distill"]["source"], "structured")
            self.assertEqual(turn_data["distill"]["headline"], "已完成性能优化，接口延迟下降 42%")
            self.assertEqual(len(turn_data["distill"]["quick_options"]), 1)

    def test_preflight_auto_resolves_low_risk_implementation_and_caps_loops(self):
        tid = self._create_confirmed_task(flow="quick", agent="codex", body="重构缓存模块")
        impl_question = (
            "我分析了两个本地实现方案，均为低风险可逆工程改动。\n"
            '[VEECO_QUESTION]{"question":"缓存模块实现方案选哪种？","context":"两种方案对外接口完全一致",'
            '"category":"implementation","risk":"low","cost":"low","reversible":true,'
            '"options":[{"label":"内存 LRU + 文件落盘","recommended":true},{"label":"纯 SQLite 表缓存"}]}[/VEECO_QUESTION]'
        )
        with self.store.tx() as db:
            # 1st attempt: auto-resolved by central preflight -> re-queued immediately
            j1 = claim(db, {"codex"})
            finish(db, j1, {"output": impl_question})
            t1 = db.execute("SELECT status, reason FROM tasks WHERE id=?", (tid,)).fetchone()
            self.assertEqual(t1["status"], "queued")
            self.assertIsNone(task_queue.get_pending_question(db, tid))
            pf_evs = db.execute("SELECT body FROM events WHERE task=? AND kind='preflight_decision'", (tid,)).fetchall()
            self.assertEqual(len(pf_evs), 1)
            self.assertEqual(json.loads(pf_evs[0]["body"])["chosen"], "内存 LRU + 文件落盘")

            # 2nd attempt: still within MAX_PREFLIGHT_AUTO_RESOLVES (2) -> auto-resolved
            j2 = claim(db, {"codex"})
            finish(db, j2, {"output": impl_question})
            t2 = db.execute("SELECT status FROM tasks WHERE id=?", (tid,)).fetchone()
            self.assertEqual(t2["status"], "queued")

            # 3rd attempt: hits cap -> falls back to ask_user safely (prevents infinite loops)
            j3 = claim(db, {"codex"})
            finish(db, j3, {"output": impl_question})
            t3 = db.execute("SELECT status, reason FROM tasks WHERE id=?", (tid,)).fetchone()
            self.assertEqual(t3["status"], "waiting")
            self.assertEqual(t3["reason"], "agent_question")

            # User answers -> finishes -> delivery_distill carries auto_decisions + switch chip
            task_queue.answer_pending_question(db, tid, "内存 LRU + 文件落盘")
            j4 = claim(db, {"codex"})
            finish(db, j4, {"output": "已按内存 LRU + 文件落盘完成实现并通过单测。"})
            ev = db.execute(
                "SELECT body FROM events WHERE task=? AND kind='turn_assistant' ORDER BY id DESC LIMIT 1",
                (tid,),
            ).fetchone()
            dist = json.loads(ev["body"])["distill"]
            self.assertEqual(len(dist["auto_decisions"]), 2)
            self.assertTrue(any("纯 SQLite 表缓存" in q["label"] for q in dist["quick_options"]))

    def test_preflight_always_asks_for_high_risk_preference_and_missing_info(self):
        # High-risk must NEVER auto-resolve even if marked implementation + recommended
        high_risk_q = {
            "question": "是否直接删表并执行生产环境数据库迁移？",
            "category": "implementation",
            "options": [{"label": "立即删表迁移", "recommended": True}, {"label": "仅生成备份脚本"}],
        }
        v_hr = turn_distill.evaluate_question_preflight(high_risk_q)
        self.assertEqual(v_hr["action"], "ask_user")
        self.assertEqual(v_hr["category"], "high_risk")
        self.assertEqual(v_hr["badge"], "高风险确认")

        # Personal preference pauses with preference badge
        pref_q = {
            "question": "落地页整体视觉风格与配色你更喜欢哪种？",
            "options": [{"label": "极简黑白杂志风", "recommended": True}, {"label": "暖色复古纸感"}],
        }
        v_pref = turn_distill.evaluate_question_preflight(pref_q)
        self.assertEqual(v_pref["action"], "ask_user")
        self.assertEqual(v_pref["category"], "preference")
        self.assertEqual(v_pref["badge"], "偏好与方向确认")

        # Missing credentials pauses with missing_info badge
        miss_q = {
            "question": "请提供目标环境的 API Key 或先在浏览器扫码登录",
            "options": [{"label": "已登录继续", "recommended": True}],
        }
        v_miss = turn_distill.evaluate_question_preflight(miss_q)
        self.assertEqual(v_miss["action"], "ask_user")
        self.assertEqual(v_miss["category"], "missing_info")
        self.assertEqual(v_miss["badge"], "需补充信息")

    def test_natural_language_decision_detection_and_zero_false_positives(self):
        # 1. NL preference decision -> intercepted into waiting card with context & options
        nl_pref = (
            "我已完成现有主页排版审计，目前首页视觉风格有两种方向可选，尚未修改代码，等你确认后立刻开干。\n\n"
            "### 请快速拍板（回复编号即可开干）\n"
            "- **A（推荐）极简中性黑白风**：延续 Slate/Zinc 克制质感，阅读效率最高。\n"
            "- **B 暖色编辑卡片风**：柔和米白底色，偏杂志阅读氛围。\n"
        )
        tid = self._create_confirmed_task(flow="quick", agent="codex", body="优化主页风格")
        with self.store.tx() as db:
            job = claim(db, {"codex"})
            finish(db, job, {"output": nl_pref})
            t_row = db.execute("SELECT status, reason FROM tasks WHERE id=?", (tid,)).fetchone()
            self.assertEqual(t_row["status"], "waiting")
            self.assertEqual(t_row["reason"], "agent_question")
            pq = task_queue.get_pending_question(db, tid)
            self.assertEqual(pq["source"], "heuristic")
            self.assertEqual(pq["triage"]["category"], "preference")
            self.assertEqual(len(pq["options"]), 2)
            self.assertTrue(pq["options"][0]["recommended"])
            self.assertTrue(bool(pq["context"]))

        # 2. NL low-risk implementation choice -> intercepted & auto-resolved seamlessly
        nl_impl = (
            "我调研了日志解析模块，尚未修改代码，有两种实现方案。\n\n"
            "请快速拍板采用哪种实现方案：\n"
            "- **A（推荐）流式正则解析**：零外部依赖、内存占用低。\n"
            "- **B 一次性读入 AST 解析**：实现略重。\n"
        )
        tid2 = self._create_confirmed_task(flow="quick", agent="codex", body="优化日志解析")
        with self.store.tx() as db:
            job2 = claim(db, {"codex"})
            finish(db, job2, {"output": nl_impl})
            t2 = db.execute("SELECT status FROM tasks WHERE id=?", (tid2,)).fetchone()
            self.assertEqual(t2["status"], "queued")
            self.assertIsNone(task_queue.get_pending_question(db, tid2))

        # 3. Normal completed report with bullets MUST NOT be falsely intercepted
        normal_done = (
            "已完成全部修复并通过自动化测试。\n\n"
            "### 改动要点\n"
            "- A：修复了端口冲突问题\n"
            "- B：补充了单元测试覆盖\n"
        )
        self.assertIsNone(task_queue.detect_agent_question(normal_done))

    def test_prompt_contract_injected_only_for_execution_stages(self):
        job = {
            "id": "t-demo",
            "title": "优化会话体验",
            "body": "精简输出并提供交互选项",
            "criteria": "验收通过",
            "phase": "直接回复",
            "previous": [],
            "materials": [],
            "notes": [],
            "shared": [],
            "conversation": [],
        }
        exec_prompt = agents._build_prompt(job, full_local=True, last=False, prompt_atts=[])
        self.assertIn("【自治预检与输出契约】", exec_prompt)
        self.assertIn("[VEECO_QUESTION]", exec_prompt)

        review_prompt = agents._build_prompt(job, full_local=True, last=True, prompt_atts=[])
        self.assertNotIn("【自治预检与输出契约】", review_prompt)

    def test_v2_full_summary_without_midword_cutoff_and_hybrid_todo(self):
        guide_md = (
            "这个 Apple Account（`demo@example.com`）已创建好且开启了双重认证（2FA），**但还只是普通 Apple 账号，尚未进入开发者组织注册；"
            "动手前必须先处理截图与域名实测发现的 2 个卡点**，再按「拿 D-U-N-S → 提交组织注册 → 过审缴费 → 配 APNs 打通自动同步」4 步走完。\n\n"
            "- **必查卡点 1（姓名）**：截图显示账号姓名为 `Demo User`；若只是英文名而非身份证/护照法定名，务必先在左侧 `Personal Information` 改为证件法定姓名拼音，否则实名核验会被卡。\n"
            "- **必查卡点 2（官网打不开）**：实测 `https://example.com` 目前 TLS 握手失败、HTTP 触发未备案拦截页；Apple 组织审核强制要求官网可公开访问，建议挂海外极简公司页或改用备用官网。\n"
            "- **接下来核心主线**：查/申 9 位 D-U-N-S → 提交组织注册并填高管核验人 → 过审缴 $99/年 → 生成 APNs `.p8` 密钥接入工作台。\n\n"
            "---\n\n"
            "### 一、提交开发者注册前先修这 2 处（5 分钟）\n\n"
            "1. **核对 `Personal Information` 里的姓名与地区**\n"
            "   - 确认 First Name / Last Name 与政府证件上的法定姓名拼音一致。\n"
            "2. **解决官网无法访问的问题**\n"
            "   - Apple 组织注册要求官网公开可访问，二选一即可：\n"
            "     - **最稳推荐（5–10 分钟）**：迁到 Cloudflare Pages / Vercel 放一页英文公司简介并启用自动 HTTPS。\n"
            "     - **临时省事方案**：Website 改填已上线且写明公司主体的主站域名，必要时补充关联说明。\n\n"
            "---\n\n"
            "### 二、接下来按这 4 步走完\n\n"
            "#### 第 1 步：拿到公司主体的 9 位 D-U-N-S 编码\n"
            "- 先查旧邮箱是否已有记录；没有则登录 Apple D-U-N-S 查询页免费提交申请。\n\n"
            "#### 第 2 步：发起 Apple Developer Program 组织注册\n"
            "- 实体类型选 Company / Organization，并填写高管核验联系人电话。\n\n"
            "#### 第 3 步：等过审并支付 $99/年年费\n"
            "- 通常 1–3 个工作日完成电话回访，收到批准邮件后完成年费支付。\n\n"
            "#### 第 4 步：开通后接回工作台配 APNs\n"
            "- 创建 APNs `.p8` 密钥并重新签名 iOS 端，打通后台实时推送。\n"
        )
        d = turn_distill.distill_turn_output(guide_md, flow="quick")
        self.assertEqual(d["schema_version"], turn_distill.DISTILL_SCHEMA_VERSION)
        self.assertTrue(d["should_collapse"])
        # Headline and bullets must preserve full core meaning (no abrupt mid-word cut)
        # while dropping the 3rd bullet ("接下来核心主线") that duplicates headline + 4 TODO steps
        self.assertIn("4 步走完。", d["headline"])
        self.assertEqual(len(d["bullets"]), 2)
        self.assertIn("否则实名核验会被卡。", d["bullets"][0])
        self.assertIn("建议挂海外极简公司页或改用备用官网。", d["bullets"][1])
        # Hybrid TODO: 6 ordered step actions + 2 selectable options + inline input
        todo = d["todo"]
        self.assertEqual(todo["mode"], "hybrid")
        self.assertTrue(todo["allow_input"])
        self.assertEqual(len(todo["steps"]), 6)
        self.assertIn("核对 Personal Information", todo["steps"][0]["title"])
        self.assertIn("APNs", todo["steps"][5]["title"])
        self.assertEqual(len(todo["options"]), 2)
        self.assertTrue(todo["options"][0]["recommended"])

    def test_v2_structured_todo_and_legacy_v1_upgrade_on_read(self):
        raw = (
            '[VEECO_SUMMARY]{"headline":"已完成接口调研并整理两种落地路径","bullets":["路径 A 零依赖","路径 B 支持离线同步"],'
            '"todo":{"mode":"options","title":"请选择落地路径","options":['
            '{"label":"零依赖方案","detail":"改动小、即刻上线","prompt":"按零依赖方案开始实现","recommended":true},'
            '{"label":"离线同步方案","detail":"支持断网缓存","prompt":"按离线同步方案开始实现"}'
            '],"allow_input":true}}[/VEECO_SUMMARY]\n\n'
            + ("这是详细调研正文内容与对比数据。" * 35)
        )
        d = turn_distill.distill_turn_output(raw, flow="brief")
        self.assertEqual(d["source"], "structured")
        self.assertEqual(d["todo"]["mode"], "options")
        self.assertEqual(len(d["todo"]["options"]), 2)
        self.assertTrue(d["todo"]["allow_input"])

        # Legacy v1 heuristic blob (without schema_version) auto-upgrades on read while preserving auto_decisions
        legacy_v1 = {
            "status": "completed",
            "headline": "截断的旧版摘要…",
            "bullets": ["旧版截断要点…"],
            "should_collapse": True,
            "source": "heuristic",
            "auto_decisions": [{"question": "缓存方案", "chosen": "内存 LRU", "alternatives": ["SQLite"], "reason": "低风险"}],
        }
        upgraded = turn_distill.ensure_fresh_distill(
            legacy_v1,
            "核心结论：完整的核心总结不再被硬截断。\n\n### 下一步\n1. **检查配置**：确认端口无冲突\n2. **执行回归**：跑通全部单测\n\n" + ("详细背景说明文字内容。" * 45),
            flow="quick",
        )
        self.assertEqual(upgraded["schema_version"], turn_distill.DISTILL_SCHEMA_VERSION)
        self.assertIn("完整的核心总结不再被硬截断", upgraded["headline"])
        self.assertEqual(upgraded["todo"]["mode"], "steps")
        self.assertEqual(len(upgraded["todo"]["steps"]), 2)
        self.assertEqual(len(upgraded["auto_decisions"]), 1)
        self.assertEqual(upgraded["auto_decisions"][0]["chosen"], "内存 LRU")

    def test_bracket_aware_split_and_smart_trim(self):
        # Comma inside parentheses must not split a step title in half
        raw_step = (
            "如你说的其实是另一标签页或刚切换出的新表单（因窗口处于非当前桌面 Space，"
            "Chromium 在后台暂停重绘可能导致画面停留在上一状态），把目标页面切到当前屏幕后直接回复我，我马上重新读取并逐项帮你核对。"
        )
        title, detail = turn_distill._split_title_detail(raw_step)
        self.assertEqual(title.count("（"), title.count("）"))
        self.assertIn("画面停留在上一状态）", title)
        self.assertIn("把目标页面切到当前屏幕后直接回复我", detail)

        # Smart trim must never leave dangling unclosed opening bracket before ellipsis
        long_opt = (
            "把主域名迁到海外静态托管（Cloudflare Pages / Vercel / GitHub Pages，自动带 HTTPS），"
            "放一页干净的英文公司简介：写明公司名称、注册地址、产品链接（如示例主站与文档页）即可通过审核。"
        )
        trimmed = turn_distill._smart_trim(long_opt, 95)
        self.assertEqual(trimmed.count("（"), trimmed.count("）"))
        self.assertFalse(trimmed.endswith("（…"))

    def test_v3_dedupe_bullets_overlapping_headline_and_todo(self):
        legacy_v2_structured = {
            "schema_version": 2,
            "status": "completed",
            "source": "structured",
            "headline": "账号名与证件名不一致可正常补救：把账号名对齐到法定名 Demo User，并在在职证明与上传附言里绑定别名即可继续过审。",
            "bullets": [
                "以政府证件法定名（Demo User）为唯一基准，公司邮箱前缀不影响审核",
                "先在 account.example.com 将姓名改为 Demo User，再在在职证明中写明 Demo User 与英文别名及邮箱系同一人",
                "上传 3 份补件时附英文更名说明（无备注框则顺手在支持页面报单号同步改名）",
            ],
            "todo": {
                "mode": "steps",
                "title": "补件前核对与操作",
                "steps": [
                    {"id": "step-1", "index": 1, "title": "核对并修改账号姓名", "detail": "登录 account.example.com 确认为与护照一致的 Demo User"},
                    {"id": "step-2", "index": 2, "title": "查看邮件底部上传入口", "detail": "滑到邮件底部确认上传链接、截止时间及是否有备注框"},
                    {"id": "step-3", "index": 3, "title": "生成可打印英文在职与授权证明", "detail": "提供职位与入职日期，生成带关联姓名说明的正式函"},
                ],
                "options": [],
                "allow_input": True,
            },
            "should_collapse": True,
        }
        upgraded = turn_distill.ensure_fresh_distill(legacy_v2_structured, "详细说明正文。" * 60, flow="quick")
        self.assertEqual(upgraded["schema_version"], turn_distill.DISTILL_SCHEMA_VERSION)
        self.assertEqual(len(upgraded["bullets"]), 2)
        self.assertTrue(any("公司邮箱前缀" in b for b in upgraded["bullets"]))
        self.assertTrue(any("无备注框" in b for b in upgraded["bullets"]))
        self.assertFalse(any("先在 account.example.com" in b for b in upgraded["bullets"]))
        # Pure step-action checklist omits redundant duplicate inline input box by default
        self.assertFalse(upgraded["todo"]["allow_input"])

    def test_v4_strips_trivial_housekeeping_todos_and_keeps_genuine_workflows(self):
        # 1. Trivial refresh / local daemon reload / feedback filler TODOs must be stripped to mode=none
        silly_v3 = {
            "schema_version": 3,
            "status": "completed",
            "source": "structured",
            "headline": "已完成卡片视觉重构并提交至 dev/pc",
            "bullets": ["前端纯静态改动已即时生效"],
            "todo": {
                "mode": "hybrid",
                "title": "刷新与后端重载",
                "steps": [
                    {
                        "id": "step-1",
                        "index": 1,
                        "title": "按 ⌘R 刷新原会话验收视觉",
                        "detail": "核对顶栏、要点、编号勾选圆、按钮一致性与纯中性玻璃质感",
                        "action_label": "反馈微调意见",
                        "action_prompt": "我刷新看了新版卡片，以下几个地方还想微调：",
                    },
                    {
                        "id": "step-2",
                        "index": 2,
                        "title": "重载本地服务启用 v3 后端去重",
                        "detail": "终端执行 launchctl kickstart -k gui/$(id -u)/local.apliot.server 让历史会话读时自动去重",
                        "action_label": "帮我重载服务",
                        "action_prompt": "请帮我重启本地 local.apliot.server 并验证健康状态",
                    },
                ],
                "options": [
                    {"id": "opt-1", "label": "保持当前紧凑字号与混合 TODO", "prompt": "当前字号和样式满意，保持现状即可", "recommended": True},
                    {"id": "opt-2", "label": "字号或布局再微调", "prompt": "我想继续微调卡片的字号或展示密度："},
                ],
                "allow_input": True,
            },
            "should_collapse": True,
        }
        cleaned = turn_distill.ensure_fresh_distill(silly_v3, "已完成卡片视觉重构。" * 60, flow="quick")
        self.assertEqual(cleaned["schema_version"], turn_distill.DISTILL_SCHEMA_VERSION)
        self.assertEqual(cleaned["todo"]["mode"], "none")
        self.assertEqual(cleaned["todo"]["steps"], [])
        self.assertEqual(cleaned["todo"]["options"], [])
        self.assertFalse(cleaned["todo"]["allow_input"])

        # 2. Trailing "待验证事项" prose footnotes must NOT become interactive TODO steps
        prose_with_verify = (
            "已完成纯静态样式升级，全量自动化回归通过。\n\n"
            + ("详细改动与验证说明内容，涵盖亮色暗色与移动端适配细节。" * 25)
            + "\n\n### 待验证事项\n"
            "- 刷新页面查看真实长会话的视觉密度\n"
            "- 确认暗色模式下文字对比度正常\n"
        )
        d_verify = turn_distill.distill_turn_output(prose_with_verify, flow="quick")
        self.assertEqual(d_verify["todo"]["mode"], "none")
        self.assertEqual(d_verify["todo"]["steps"], [])

        # 3. Genuine release decision options and real user workflows remain intact
        genuine_raw = (
            '[VEECO_SUMMARY]{"headline":"Dev 环境 23 项 API 与页面端到端实测全部通过","bullets":["测试数据已清理"],'
            '"todo":{"mode":"options","title":"选择下一步","options":['
            '{"label":"直接发起生产上线","detail":"提交 Prod 建表审批并正式发布","prompt":"可以发生产了，按流程发起正式发布","recommended":true},'
            '{"label":"先保留在 Dev 自行试跑","detail":"暂不发生产，我先自行测试","prompt":"先不发生产，我自己在 Dev 测一下"}'
            ']}}[/VEECO_SUMMARY]\n\n'
            + ("详细端到端测试报告内容与用例列表。" * 30)
        )
        d_gen = turn_distill.distill_turn_output(genuine_raw, flow="quick")
        self.assertEqual(d_gen["todo"]["mode"], "options")
        self.assertEqual(len(d_gen["todo"]["options"]), 2)
        self.assertTrue(d_gen["todo"]["allow_input"])

    def test_multi_question_plan_mode_wizard_and_meta_section_guard(self):
        # 1. Trailing "### 待验证事项" with numbered list ending in "请确认" must NOT trigger heuristic question
        false_pos = (
            "已完成 5.1 多声道音频分离失败原因排查。\n\n"
            "### 根因\n"
            "- 模型仅支持单声道或双声道输入。\n\n"
            "### 待验证事项\n"
            "1. 检查 5.1 降混后质量。\n"
            "2. 核对 Modal 退次逻辑。\n"
            "3. 用户已再次排队，是否需要立即开始修复并上 dev/prod，请确认。\n"
        )
        self.assertIsNone(task_queue.detect_agent_question(false_pos))

        # 2. Multi-question [VEECO_QUESTION] preserves prose_before + questions[] + backward-compat top-level fields
        tid = self._create_confirmed_task(flow="quick", agent="codex", body="实现任务列表 CSV 导出")
        multi_out = (
            "我已核对当前任务列表接口，结果支持状态筛选并按页加载。动手前有 3 个产品口径需要一次确认。\n\n"
            '[VEECO_QUESTION]{"questions":['
            '{"question":"CSV 要包含哪些任务？","options":[{"label":"全部符合筛选条件的任务","recommended":true},{"label":"仅当前页的任务"}]},'
            '{"question":"周报 CSV 需要哪些字段？","options":[{"label":"任务名、状态、负责人、完成时间","recommended":true},{"label":"全部字段"}]},'
            '{"question":"筛选结果为空时，点击导出应该怎样处理？","options":[{"label":"禁用导出按钮并提示原因","recommended":true},{"label":"允许下载只有表头的 CSV"}]}'
            '],"category":"preference","risk":"low","cost":"low"}[/VEECO_QUESTION]'
        )
        with self.store.tx() as db:
            job = claim(db, {"codex"})
            finish(db, job, {"output": multi_out})
            pq = task_queue.get_pending_question(db, tid)
            self.assertIsNotNone(pq)
            self.assertEqual(len(pq["questions"]), 3)
            self.assertEqual(pq["question"], "CSV 要包含哪些任务？")
            self.assertEqual(len(pq["options"]), 2)
            self.assertIn("已核对当前任务列表接口", pq["detail_body"])

            # Submit batch answers -> formatted cleanly like Plan Mode Q&A bubble and re-queued
            t_after = task_queue.answer_pending_question(
                db,
                tid,
                "",
                answers=[
                    {"question": "CSV 要包含哪些任务？", "answer": "全部符合筛选条件的任务"},
                    {"question": "周报 CSV 需要哪些字段？", "answer": "任务名、状态、负责人、完成时间"},
                    {"question": "筛选结果为空时，点击导出应该怎样处理？", "answer": "允许下载只有表头的 CSV"},
                ],
            )
            self.assertEqual(t_after["status"], "queued")
            self.assertIsNone(task_queue.get_pending_question(db, tid))
            mat = db.execute(
                "SELECT body FROM events WHERE task=? AND kind='material' ORDER BY id DESC LIMIT 1",
                (tid,),
            ).fetchone()
            self.assertIn("CSV 要包含哪些任务？\n全部符合筛选条件的任务", mat["body"])
            self.assertIn("允许下载只有表头的 CSV", mat["body"])
            # Finish tid so tid2 is next in queue
            j_done = claim(db, {"codex"})
            finish(db, j_done, {"output": "已按确认口径完成 CSV 导出。"})

        # 3. Dismissed / skipped question cleanly resumes with default fallback
        tid2 = self._create_confirmed_task(flow="quick", agent="codex", body="调整首页样式")
        with self.store.tx() as db:
            j2 = claim(db, {"codex"})
            self.assertEqual(j2["id"], tid2)
            finish(db, j2, {"output": multi_out})
            t2 = task_queue.answer_pending_question(db, tid2, "", dismissed=True)
            self.assertEqual(t2["status"], "queued")
            self.assertIsNone(task_queue.get_pending_question(db, tid2))

    def test_v5_explanatory_how_it_takes_effect_heading_does_not_create_todo(self):
        r5_prose = (
            "已全部完成并闭环。**你现在什么都不用操作**。\n\n"
            "### 1. 接下来怎么生效\n\n"
            "- **桌面端 / Web 工作台**：无需手点任何按钮。后台延迟重启脚本会在 1–2 秒内自动重启并刷新状态。\n"
            "- **iPhone 移动端**：若要在真机查看本轮同步过去的移动界面改动，用 Xcode 连线跑一次或执行打包脚本即可；"
            "不跑真机包时只走当前 Mac 后端调度 fixes，已自动生效。\n\n"
            "### 2. 改动文件与验证结果\n"
            "- 全部单测与 UI E2E 实跑通过。\n"
        )
        d = turn_distill.distill_turn_output(r5_prose, flow="brief")
        self.assertEqual(d["schema_version"], turn_distill.DISTILL_SCHEMA_VERSION)
        self.assertEqual(d["todo"]["mode"], "none")
        self.assertEqual(d["todo"]["steps"], [])

    def test_review_block_extracts_actionable_checklist_generically_for_codex_and_other_runners(self):
        verdict = (
            "**未通过。MAI 弱网重连能补传音频，但会漏掉句末提交。** "
            "本机故障注入复现：一句话结束时，上行请求因短暂断网失败。重连后同一任务按顺序补传了音频，却没有重发 `commit`。"
            "验收缺项是恢复时一并补发待提交的句末信号。\n\n"
            "- **构建与远端已核验。** 三端 88 项定向测试全部通过。\n"
            "- **其余改动有证据。** 付费账户上限 60 分钟，访客每周 10 分钟。"
            "旧拒绝名单迁入、真实供应商满 60 分钟和跨段音色仍待验收。"
        )
        tid = self._create_confirmed_task(flow="brief", agent="codex", body="修复实时翻译弱网重连")
        with self.store.tx() as db:
            j0 = claim(db, {"codex"})
            finish(db, j0, {"output": "已完成弱网补传音频实现。"})
            j1 = claim(db, {"codex"})
            finish(db, j1, {"pass": False, "need_input": True, "output": verdict})

            t_blk = db.execute("SELECT * FROM tasks WHERE id=?", (tid,)).fetchone()
            self.assertEqual(t_blk["status"], "blocked")
            pq = task_queue.get_pending_question(db, tid)
            self.assertIsNotNone(pq)
            self.assertEqual(pq["kind"], "review_block")
            self.assertEqual(len(pq["questions"]), 2)
            self.assertIn("漏掉句末提交", pq["questions"][0]["question"])
            self.assertIn("待提交的句末信号", pq["questions"][0]["context"])
            self.assertIn("仍待验收", pq["questions"][1]["question"])
            self.assertGreaterEqual(len(pq["questions"][0]["options"]), 2)

            # Batch-answering the extracted review_block checklist queues the task with user choices
            t_after = task_queue.answer_pending_question(
                db,
                tid,
                "",
                answers=[
                    {"question": pq["questions"][0]["question"], "answer": "按验收缺项继续修复并重验"},
                    {"question": pq["questions"][1]["question"], "answer": "先按当前可测范围收口，这些项留待后续人工验收"},
                ],
                revision=t_blk["revision"],
            )
            self.assertEqual(t_after["status"], "queued")
            self.assertIsNone(task_queue.get_pending_question(db, tid))

    def test_review_reject_loop_resets_per_round_instead_of_counting_historical_rejects(self):
        tid = self._create_confirmed_task(flow="brief", agent="codex", body="长任务多轮迭代测试")
        with self.store.tx() as db:
            # Seed 3 ancient rejections from an earlier round, followed by a user resume/new turn
            for i in range(3):
                db.execute(
                    "INSERT INTO events(task,kind,body,created) VALUES(?,?,?,?)",
                    (tid, "rejected", f"旧轮次验收未通过 #{i + 1}", 100 + i),
                )
            db.execute(
                "INSERT INTO events(task,kind,body,created) VALUES(?,?,?,?)",
                (tid, "resume", "", 200),
            )
            j0 = claim(db, {"codex"})
            finish(db, j0, {"output": "新一轮实现草稿。"})
            j1 = claim(db, {"codex"})
            # First rejection in the new round MUST auto-rework (queued), not immediately block
            finish(db, j1, {"pass": False, "need_input": False, "output": "漏重发 commit 信号，请补齐"})
            t_row = db.execute("SELECT status, stage FROM tasks WHERE id=?", (tid,)).fetchone()
            self.assertEqual(t_row["status"], "queued")
            self.assertEqual(t_row["stage"], 0)

    def test_legacy_blocked_task_lazy_extract_and_codex_tool_requested_questions(self):
        tid = self._create_confirmed_task(flow="brief", agent="codex", body="历史阻塞任务懒提炼验证")
        with self.store.tx() as db:
            db.execute(
                "UPDATE tasks SET status='blocked', stage=0, reason=? WHERE id=?",
                ("### 验收未通过\n\n#### 未满足项与返工要求\n1. **补齐弱网 commit 重发** — 断网恢复后补发句末信号\n2. **补齐单测** — 补充故障注入回归测试", tid),
            )
            eff = task_queue.get_effective_pending_question(db, tid)
            self.assertIsNotNone(eff)
            self.assertEqual(eff["kind"], "review_block")
            self.assertEqual(len(eff["questions"]), 2)
            # Answering directly works even when pending_question was synthesized lazily
            t_res = task_queue.answer_pending_question(db, tid, "按验收缺项继续修复并重验")
            self.assertEqual(t_res["status"], "queued")
            db.execute("UPDATE tasks SET status='done' WHERE id=?", (tid,))

        # System timeout block must NOT fabricate a fake review_block checklist
        tid_err = self._create_confirmed_task(flow="brief", agent="codex", body="超时阻塞不误提炼")
        with self.store.tx() as db:
            db.execute("UPDATE tasks SET status='blocked', reason='codex 阶段超时' WHERE id=?", (tid_err,))
            self.assertIsNone(task_queue.get_effective_pending_question(db, tid_err))

        # Codex app-server native requestUserInput forwarded via requested_questions
        tid_cdx = self._create_confirmed_task(flow="quick", agent="codex", body="确认发布策略")
        with self.store.tx() as db:
            j = claim(db, {"codex"})
            self.assertEqual(j["id"], tid_cdx)
            finish(db, j, {
                "output": "发布前需要先确认目标环境。",
                "requested_questions": [{
                    "id": "cdxq1",
                    "question": "本次是否同步发布到生产环境？",
                    "options": [
                        {"label": "仅发测试环境", "recommended": True},
                        {"label": "同步发生产环境", "recommended": False},
                    ],
                }],
            })
            t_cdx = db.execute("SELECT status, reason FROM tasks WHERE id=?", (tid_cdx,)).fetchone()
            self.assertEqual(t_cdx["status"], "waiting")
            self.assertEqual(t_cdx["reason"], "agent_question")
            pq_cdx = task_queue.get_pending_question(db, tid_cdx)
            self.assertIsNotNone(pq_cdx)
            self.assertIn("生产环境", pq_cdx["question"])

    def test_review_format_error_not_fabricated_as_review_block_question(self):
        tid = self._create_confirmed_task(flow="brief", agent="codex", body="格式错误不误提炼问答卡")
        with self.store.tx() as db:
            db.execute("UPDATE tasks SET status='blocked', stage=1, reason='验收结果格式错误，保留上一阶段产物' WHERE id=?", (tid,))
            self.assertIsNone(task_queue.get_effective_pending_question(db, tid))
            db.execute("UPDATE tasks SET reason='缺少验收结论' WHERE id=?", (tid,))
            self.assertIsNone(task_queue.get_effective_pending_question(db, tid))

    def test_review_block_accept_current_result_finalizes_without_rerun(self):
        # 1. Single-question review_block answered with "保留当前结果，暂不继续修改" -> done immediately, no re-queue
        tid = self._create_confirmed_task(flow="brief", agent="codex", body="单题保留当前结果直接结单")
        draft_text = "已完成 Veeco Bot v4 研发交付与真实构建验证。"
        with self.store.tx() as db:
            j0 = claim(db, {"codex"})
            finish(db, j0, {"output": draft_text})
            j1 = claim(db, {"codex"})
            finish(db, j1, {"pass": False, "need_input": True, "output": "未通过：次要文案可进一步润色"})
            t_blk = db.execute("SELECT * FROM tasks WHERE id=?", (tid,)).fetchone()
            self.assertEqual(t_blk["status"], "blocked")
            pq = task_queue.get_pending_question(db, tid)
            self.assertIsNotNone(pq)
            self.assertEqual(pq["kind"], "review_block")

            t_done = task_queue.answer_pending_question(
                db,
                tid,
                "保留当前结果，暂不继续修改",
                revision=t_blk["revision"],
            )
            self.assertEqual(t_done["status"], "done")
            self.assertIsNone(task_queue.get_pending_question(db, tid))
            deliv = db.execute("SELECT body FROM deliveries WHERE task=?", (tid,)).fetchone()
            self.assertIsNotNone(deliv)
            self.assertEqual(deliv["body"], draft_text)
            # Ensure no extra rework/review job is queued for claiming
            self.assertIsNone(claim(db, {"codex"}))

        # 2. Multi-question review_block where ALL items are keep/defer -> also finalizes directly
        tid_multi = self._create_confirmed_task(flow="brief", agent="codex", body="多题全部保留直接结单")
        verdict = (
            "**未通过。MAI 弱网重连能补传音频，但会漏掉句末提交。** "
            "验收缺项是恢复时一并补发待提交的句末信号。\n\n"
            "- **其余改动有证据。** 旧拒绝名单迁入、真实供应商满 60 分钟和跨段音色仍待验收。"
        )
        with self.store.tx() as db:
            j0 = claim(db, {"codex"})
            finish(db, j0, {"output": "已完成弱网补传音频实现（当前版本）。"})
            j1 = claim(db, {"codex"})
            finish(db, j1, {"pass": False, "need_input": True, "output": verdict})
            t_blk = db.execute("SELECT * FROM tasks WHERE id=?", (tid_multi,)).fetchone()
            pq = task_queue.get_pending_question(db, tid_multi)
            self.assertEqual(len(pq["questions"]), 2)
            t_done = task_queue.answer_pending_question(
                db,
                tid_multi,
                "",
                answers=[
                    {"question": pq["questions"][0]["question"], "answer": "保留当前结果，暂不继续修改"},
                    {"question": pq["questions"][1]["question"], "answer": "先按当前可测范围收口，这些项留待后续人工验收"},
                ],
                revision=t_blk["revision"],
            )
            self.assertEqual(t_done["status"], "done")
            self.assertIsNone(claim(db, {"codex"}))

        # 3. Synthetic review_block with no preserved draft must not crash or re-queue
        tid_nodraft = self._create_confirmed_task(flow="brief", agent="codex", body="无草稿保留现状不重跑")
        with self.store.tx() as db:
            db.execute(
                "UPDATE tasks SET status='blocked', stage=0, reason='未通过：次要缺项待确认' WHERE id=?",
                (tid_nodraft,),
            )
            t_stay = task_queue.answer_pending_question(db, tid_nodraft, "保留当前结果，暂不继续修改")
            self.assertEqual(t_stay["status"], "blocked")
            self.assertIsNone(claim(db, {"codex"}))

    def test_accept_current_result_negated_rework_and_material_shortcuts(self):
        # 1. Negated rework clauses should still be recognized as accept-current-result
        self.assertTrue(
            task_queue._is_accept_current_result_answer("保留当前结果，不用继续修改了，也不用重新测试")
        )
        self.assertTrue(
            task_queue._is_accept_current_result_answer("不要重新验收，直接交付当前结果")
        )
        self.assertFalse(
            task_queue._is_accept_current_result_answer("保留当前结果，但请继续修复并重新测试")
        )

        # 2. Typing "不用继续修改了，保留当前结果" via material action on blocked format-error task finalizes directly
        tid_blk = self._create_confirmed_task(flow="brief", agent="codex", body="格式错误阻断后输入不继续修改")
        draft_txt = "第 1 阶段已完整产出交付内容。"
        with self.store.tx() as db:
            j0 = claim(db, {"codex"})
            finish(db, j0, {"output": draft_txt})
            j1 = claim(db, {"codex"})
            finish(db, j1, error="验收结果格式错误，保留上一阶段产物")
            t_blk = db.execute("SELECT * FROM tasks WHERE id=?", (tid_blk,)).fetchone()
            self.assertEqual(t_blk["status"], "blocked")

            res = task_action(
                db,
                tid_blk,
                "material",
                {"revision": t_blk["revision"], "body": "不用继续修改了，保留当前结果，也不用重新测试"},
            )
            self.assertIsInstance(res, dict)
            self.assertTrue(res.get("finalized"))
            self.assertEqual(res.get("status"), "done")
            t_done = db.execute("SELECT status FROM tasks WHERE id=?", (tid_blk,)).fetchone()
            self.assertEqual(t_done["status"], "done")
            deliv = db.execute("SELECT body FROM deliveries WHERE task=?", (tid_blk,)).fetchone()
            self.assertEqual(deliv["body"], draft_txt)
            self.assertIsNone(claim(db, {"codex"}))

        # 3. Sending "不用继续修改了，保留当前结果" while review stage is running cancels & finalizes without wiping steps
        tid_run = self._create_confirmed_task(flow="brief", agent="codex", body="验收运行中直接叫停收口")
        draft_run = "第 1 阶段草稿已完成，可直接交付。"
        with self.store.tx() as db:
            j0 = claim(db, {"codex"})
            finish(db, j0, {"output": draft_run})
            j1 = claim(db, {"codex"})
            self.assertEqual(j1["stage"], 1)
            t_run = db.execute("SELECT * FROM tasks WHERE id=?", (tid_run,)).fetchone()
            res_run = task_action(
                db,
                tid_run,
                "material",
                {"revision": t_run["revision"], "body": "不用继续修改了，保留当前结果"},
            )
            self.assertIsInstance(res_run, dict)
            self.assertTrue(res_run.get("finalized"))
            self.assertEqual(res_run.get("cancel_ids"), [tid_run])
            t_done2 = db.execute("SELECT status FROM tasks WHERE id=?", (tid_run,)).fetchone()
            self.assertEqual(t_done2["status"], "done")
            deliv2 = db.execute("SELECT body FROM deliveries WHERE task=?", (tid_run,)).fetchone()
            self.assertEqual(deliv2["body"], draft_run)
            self.assertIsNone(claim(db, {"codex"}))

        # 4. Non-review_block agent question answered with accept-current-result when draft exists also finalizes
        tid_q = self._create_confirmed_task(flow="brief", agent="codex", body="常规问答卡且已有草稿直接结单")
        draft_q = "常规问答前的草稿已完成。"
        with self.store.tx() as db:
            j0 = claim(db, {"codex"})
            finish(db, j0, {"output": draft_q})
            task_queue.set_pending_question(db, tid_q, {
                "id": "q-normal-1",
                "kind": "question",
                "question": "是否继续补充边缘样式？",
                "options": [{"label": "保留当前结果，暂不继续修改"}],
                "questions": [{"id": "q1", "question": "是否继续补充边缘样式？", "options": []}],
                "stage": 1,
            })
            db.execute("UPDATE tasks SET status='waiting', reason='agent_question' WHERE id=?", (tid_q,))
            t_w = db.execute("SELECT revision FROM tasks WHERE id=?", (tid_q,)).fetchone()
            t_fin = task_queue.answer_pending_question(db, tid_q, "保留当前结果，暂不继续修改", revision=t_w["revision"])
            self.assertEqual(t_fin["status"], "done")
            self.assertIsNone(claim(db, {"codex"}))

    def test_plain_text_and_fenced_veeco_question_blocks_pause_and_strip_cleanly(self):
        # 1. Exact Codex plain-text open-ended [VEECO_QUESTION] blocks from real VPS troubleshooting session
        vps_out_turn2 = (
            "22:52 EST 复测，`vps-001`、`vps-002`、`vps-004` 的 SSH 22 端口仍全部超时，Ping 也都无回复。"
            "同一台 Mac 能连通 GitHub 的 22 端口，说明本机出站 22 没有被全局封锁。\n\n"
            "有机会恢复。下一步需要从云控制台确认实例电源状态，再通过网页终端检查网络和 SSH 服务。\n\n"
            "[VEECO_QUESTION]\n\n"
            "这三台 VPS 是哪家供应商的？发我控制台入口或实例列表截图，我可以继续定位。\n\n"
            "[/VEECO_QUESTION]"
        )
        tid = self._create_confirmed_task(flow="quick", agent="codex", body="看看 001, 002, 004 啥情况")
        with self.store.tx() as db:
            job = claim(db, {"codex"})
            finish(db, job, {"output": vps_out_turn2})
            t_row = db.execute("SELECT status, reason FROM tasks WHERE id=?", (tid,)).fetchone()
            self.assertEqual(t_row["status"], "waiting")
            self.assertEqual(t_row["reason"], "agent_question")
            deliv = db.execute("SELECT 1 FROM deliveries WHERE task=?", (tid,)).fetchone()
            self.assertIsNone(deliv)
            pq = task_queue.get_pending_question(db, tid)
            self.assertIsNotNone(pq)
            self.assertEqual(
                pq["question"],
                "这三台 VPS 是哪家供应商的？发我控制台入口或实例列表截图，我可以继续定位。",
            )
            self.assertEqual(pq["options"], [])
            self.assertTrue(pq["allow_freeform"])
            self.assertEqual(pq["triage"]["action"], "ask_user")
            self.assertEqual(pq["triage"]["category"], "missing_info")
            self.assertIn("22:52 EST 复测", pq["detail_body"])
            self.assertNotIn("VEECO_QUESTION", pq["detail_body"])

            # Answering the freeform question re-queues cleanly
            t_resumed = task_queue.answer_pending_question(db, tid, "均在阿里云轻量应用服务器，端口 22")
            self.assertEqual(t_resumed["status"], "queued")
            j_done = claim(db, {"codex"})
            finish(db, j_done, {"output": "已结合阿里云轻量防火墙规则定位完毕。"})

        # 2. Plain-text [VEECO_QUESTION] with Markdown bullet options
        bullet_q = (
            "已完成日志扫描。\n\n"
            "[VEECO_QUESTION]\n"
            "这三台 VPS 是哪家供应商的？\n"
            "- 阿里云（推荐）\n"
            "- 腾讯云\n"
            "- AWS / 其他\n"
            "[/VEECO_QUESTION]"
        )
        q_bul = task_queue.detect_agent_question(bullet_q, asked_by="codex")
        self.assertIsNotNone(q_bul)
        self.assertEqual(q_bul["question"], "这三台 VPS 是哪家供应商的？")
        self.assertEqual([o["label"] for o in q_bul["options"]], ["阿里云", "腾讯云", "AWS / 其他"])
        self.assertTrue(q_bul["options"][0]["recommended"])

        # 3. Plain-text [VEECO_QUESTION] with multiple numbered open-ended questions
        multi_plain_q = (
            "需要先补齐两项连接参数：\n\n"
            "[VEECO_QUESTION]\n"
            "1. `vps-003` 的公网 IP 或域名是什么？\n"
            "2. SSH 实际监听的是不是非 22 端口？\n"
            "[/VEECO_QUESTION]"
        )
        q_mp = task_queue.detect_agent_question(multi_plain_q, asked_by="codex")
        self.assertIsNotNone(q_mp)
        self.assertEqual(len(q_mp["questions"]), 2)
        self.assertIn("vps-003", q_mp["questions"][0]["question"])
        self.assertEqual(q_mp["questions"][0]["options"], [])

        # 4. Code-fenced JSON & trailing-comma loose JSON inside [VEECO_QUESTION]
        fenced_json_q = (
            "请确认导出格式：\n"
            "[VEECO_QUESTION]\n"
            "```json\n"
            '{"question": "导出格式选哪种？", "options": [{"label": "CSV", "recommended": true}, {"label": "JSON",}], "category": "preference",}\n'
            "```\n"
            "[/VEECO_QUESTION]"
        )
        q_fj = task_queue.detect_agent_question(fenced_json_q, asked_by="codex")
        self.assertIsNotNone(q_fj)
        self.assertEqual(q_fj["question"], "导出格式选哪种？")
        self.assertEqual(len(q_fj["options"]), 2)
        self.assertEqual(turn_distill.strip_protocol_blocks(fenced_json_q), "请确认导出格式：")

        # 5. Inline backticks and fenced code block examples MUST NOT trigger false questions or lose bytes
        doc_prose = (
            "修复说明：当子代理输出 `[VEECO_QUESTION]{\"question\":\"示例\"}[/VEECO_QUESTION]` 或无 JSON 的 "
            "`[VEECO_QUESTION]...[/VEECO_QUESTION]` 时，工作台会自动解析。\n\n"
            "```text\n"
            "[VEECO_QUESTION]\n"
            "这三台 VPS 是哪家供应商的？\n"
            "[/VEECO_QUESTION]\n"
            "```\n"
        )
        self.assertIsNone(task_queue.detect_agent_question(doc_prose))
        self.assertEqual(turn_distill.strip_protocol_blocks(doc_prose), doc_prose)

        # 6. Continuation prompt explicitly specifies JSON schema inside [VEECO_QUESTION]
        from workbench import agents
        cont_prompt = agents._build_continuation_prompt(
            {"phase": "研发与实现", "body": "继续排查"},
            True,
            False,
            [],
            session_plan={"resume_reason": "followup_round"},
        )
        self.assertIn('[VEECO_QUESTION]{"question":', cont_prompt)
        self.assertIn('"options":[]', cont_prompt)


if __name__ == "__main__":
    unittest.main()
