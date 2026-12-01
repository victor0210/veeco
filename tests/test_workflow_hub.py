"""Tests for the unified 7-stage Agent-Native Workflow Hub, runtime hooks, NL architect & sandbox simulation."""
import json
import os
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import patch

from workbench import custom_agents, learning, providers, skills, task_queue, triage, workflow_hub
from workbench.store import Problem, Store, claim, confirm, create_candidate, finish


class WorkflowHubTests(unittest.TestCase):
    def test_default_hub_and_bidirectional_routing_sync(self):
        with patch.dict(os.environ, {"APLIOT_DISABLE_LARK_PROBE": "1"}), tempfile.TemporaryDirectory() as tmp:
            store = Store(tmp)
            with store.tx() as db:
                hub0 = workflow_hub.get_workflow_hub(db, store.root)
                self.assertEqual(len(hub0["stages"]), 3)
                self.assertEqual(hub0["template_id"], "quick_3")
                self.assertEqual(
                    [s["phase_group"] for s in hub0["stages"]],
                    ["plan", "execute", "review"],
                )
                tpls = hub0.get("templates") or []
                self.assertEqual([t["id"] for t in tpls], ["quick_3", "smart_branch", "code_delivery", "content_research", "im_assistant", "full_7"])
                for tpl in tpls:
                    norm_tpl = workflow_hub.normalize_workflow_hub(tpl, strict=True)
                    self.assertEqual(len(norm_tpl["stages"]), len(tpl["stages"]))

                # Assign agents across stages & add an extra review stage -> must sync into providers.routing
                updated_stages = list(hub0["stages"])
                for st in updated_stages:
                    if st["id"] == "decompose":
                        st["agent"] = "claude"
                    elif st["id"] == "execute":
                        st["agent"] = "codex"
                    elif st["id"] == "verify":
                        st["agent"] = "antigravity"
                updated_stages.insert(2, {
                    "id": "sec_check",
                    "label": "安全核验",
                    "phase_group": "review",
                    "enabled": True,
                    "agent": "deepseek",
                    "gate": "auto",
                    "prompt": "检查敏感凭证与边界权限",
                    "skills": [],
                    "custom": True,
                })

                saved = workflow_hub.save_workflow_hub(db, store.root, {"stages": updated_stages})
                self.assertEqual(len(saved["stages"]), 4)

                routing = providers.get_routing_policy(db)
                self.assertEqual(routing["mode"], "role")
                self.assertEqual(routing["planner"], "claude")
                self.assertEqual(routing["executor"], "codex")
                self.assertEqual(routing["reviewer"], "antigravity")
                self.assertEqual(len(routing["stages"]), 4)
                self.assertEqual(routing["stages"][2]["id"], "sec_check")
                self.assertEqual(routing["stages"][2]["agent"], "deepseek")

    def test_triage_and_learning_honor_workflow_hub_runtime(self):
        with patch.dict(os.environ, {"APLIOT_DISABLE_LARK_PROBE": "1"}), tempfile.TemporaryDirectory() as tmp:
            store = Store(tmp)
            with store.tx() as db:
                hub0 = workflow_hub.get_workflow_hub(db, store.root)
                # 3-stage default still preserves canonical enabled triage & distill runtime fallbacks
                self.assertTrue(workflow_hub.get_stage_runtime(db, "triage")["enabled"])
                self.assertTrue(workflow_hub.get_stage_runtime(db, "distill")["enabled"])

                full_tpl = next(t for t in hub0["templates"] if t["id"] == "full_7")
                stages = list(full_tpl["stages"])
                for st in stages:
                    if st["id"] == "triage":
                        st["agent"] = "claude"
                        st["prompt"] = "只提炼 P0 接口告警，跳过普通寒暄"
                    elif st["id"] == "distill":
                        st["enabled"] = False
                workflow_hub.save_workflow_hub(db, store.root, {"template_id": "full_7", "stages": stages})

                cid = create_candidate(db, {
                    "line": "personal",
                    "title": "待整理来信",
                    "body": "接口报错 500 需要查一下",
                    "criteria": "输出原因",
                    "flow": "brief",
                }, "inbox", "t1")
                triage.schedule(db, cid)

            captured_job = {}

            def fake_run(job, owned):
                captured_job.update(job)
                return {"output": json.dumps({"items": [{"title": "排查 500 报错", "body": "接口 500", "criteria": "修复"}], "waiting_id": "", "duplicate_id": ""})}

            with patch.object(triage, "available", return_value={"codex", "claude"}), patch.object(
                triage, "run_agent", side_effect=fake_run
            ):
                ran = triage.enrich_once(store)
            self.assertTrue(ran)
            self.assertEqual(captured_job.get("runner"), "claude")
            self.assertIn("只提炼 P0 接口告警", captured_job.get("criteria") or "")

            # Disable stage 2 -> triage skips cleanly
            with store.tx() as db:
                cur = workflow_hub.get_workflow_hub(db, store.root)
                for st in cur["stages"]:
                    if st["id"] == "triage":
                        st["enabled"] = False
                workflow_hub.save_workflow_hub(db, store.root, {"stages": cur["stages"]})
                cid2 = create_candidate(db, {
                    "line": "personal", "title": "第二条", "body": "待旁路", "criteria": "无", "flow": "brief"
                }, "inbox", "t2")
                triage.schedule(db, cid2)
            self.assertFalse(triage.enrich_once(store))

            # Distill disabled -> settle_tip does not insert tips even after rejection event
            with store.tx() as db:
                cid3 = create_candidate(db, {
                    "line": "personal", "title": "任务三", "body": "正文", "criteria": "验收", "flow": "brief"
                }, "inbox", "t3")
                confirm(db, [{"id": cid3, "version": 1}])
                db.execute("INSERT INTO events(task,kind,body,created) VALUES(?,?,?,?)", (cid3, "rejected", "缺少测试依据", 1))
                before = db.execute("SELECT count(*) FROM tips").fetchone()[0]
                learning.settle_tip(db, cid3)
                after = db.execute("SELECT count(*) FROM tips").fetchone()[0]
                self.assertEqual(before, after)

    def test_nl_architect_and_sandbox_simulation_do_not_mutate_db(self):
        with patch.dict(os.environ, {"APLIOT_DISABLE_LARK_PROBE": "1"}), tempfile.TemporaryDirectory() as tmp:
            store = Store(tmp)
            with store.tx() as db:
                base_hub = workflow_hub.get_workflow_hub(db, store.root)
                self.assertEqual(len(base_hub["stages"]), 3)

                # Plan against default 3-stage draft
                plan3 = workflow_hub.plan_workflow_from_prompt(db, store.root, {
                    "message": "任务拆解用 Claude Code，新增一个 安全合规 环节",
                    "draft_config": json.loads(json.dumps(base_hub)),
                })
                self.assertTrue(plan3["ok"])
                self.assertEqual(next(s for s in plan3["proposed_config"]["stages"] if s["id"] == "decompose")["agent"], "claude")
                self.assertTrue(any(s["label"] == "安全合规" for s in plan3["proposed_config"]["stages"]))

                # Plan against 7-stage template draft
                full_tpl = next(t for t in base_hub["templates"] if t["id"] == "full_7")
                sandbox_draft = {"version": 1, "name": full_tpl["name"], "stages": json.loads(json.dumps(full_tpl["stages"])), "edges": json.loads(json.dumps(full_tpl["edges"]))}

                plan = workflow_hub.plan_workflow_from_prompt(db, store.root, {
                    "message": "第 1 环仅手动交办，第 4 环用 Claude Code 拆解，新增一个 安全合规 环节",
                    "draft_config": sandbox_draft,
                })
                self.assertTrue(plan["ok"])
                self.assertGreaterEqual(len(plan["changes"]), 3)
                prop = plan["proposed_config"]
                self.assertEqual(prop["stages"][0]["ingest_mode"], "manual_only")
                self.assertEqual(next(s for s in prop["stages"] if s["id"] == "decompose")["agent"], "claude")
                self.assertTrue(any(s["label"] == "安全合规" for s in prop["stages"]))

                # Confirm live DB config stayed completely untouched at default 3 stages
                live_after = workflow_hub.get_workflow_hub(db, store.root)
                self.assertEqual(len(live_after["stages"]), 3)
                self.assertEqual([s["phase_group"] for s in live_after["stages"]], ["plan", "execute", "review"])

                # Dry-run 7-stage simulation against sandbox proposed draft
                sim = workflow_hub.simulate_workflow_hub(db, store.root, {
                    "scenario": "direct_brief",
                    "draft_config": prop,
                })
                self.assertTrue(sim["ok"])
                self.assertEqual(len(sim["steps"]), len(prop["stages"]))
                self.assertEqual(sim["steps"][0]["ingest_mode"], "manual_only")

    def test_ecosystem_cli_skills_discovery_and_comfy_graph_persistence(self):
        probe_slugs = {p["slug"] for p in custom_agents.KNOWN_CLI_PROBES}
        self.assertTrue({"hermes", "pi", "openclaw", "opencode", "amp", "cline", "kiro", "qwen"}.issubset(probe_slugs))

        with patch.dict(os.environ, {"APLIOT_DISABLE_LARK_PROBE": "1"}), tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            home_dir = tmp_path / "home"
            bin_dir = home_dir / ".local" / "bin"
            bin_dir.mkdir(parents=True)
            for exe_name in ("hermes", "pi", "openclaw"):
                exe = bin_dir / exe_name
                exe.write_text("#!/bin/sh\necho 1.0.0\n", encoding="utf-8")
                exe.chmod(stat.S_IRWXU)

            for rel, slug, title in (
                (".codex/skills", "code-audit", "Code Audit"),
                (".codex/skills/.system", "system-review", "System Review"),
                (".agents/skills", "code-audit", "Code Audit"),
                (".pi/agent/skills", "pi-fast-edit", "Pi Fast Edit"),
                (".openclaw/skills", "claw-browser", "Claw Browser"),
                (".hermes/skills", "hermes-research", "Hermes Research"),
                (".hermes/skills/media", "audio-wave", "Audio Wave"),
            ):
                sdir = home_dir / rel / slug
                sdir.mkdir(parents=True, exist_ok=True)
                (sdir / "SKILL.md").write_text(f"---\nname: {title}\ndescription: Desc for {slug}\n---\n", encoding="utf-8")
            for idx in range(130):
                bdir = home_dir / ".hermes" / "skills" / f"bulk-skill-{idx:03d}"
                bdir.mkdir(parents=True, exist_ok=True)
                (bdir / "SKILL.md").write_text(f"---\nname: bulk-skill-{idx:03d}\ndescription: Bulk {idx}\n---\n", encoding="utf-8")

            store = Store(tmp_path / "store")
            with patch.object(Path, "home", return_value=home_dir), patch.dict(
                os.environ, {"PATH": "/usr/bin:/bin", "APLIOT_SKILLS_HOME": str(home_dir)}
            ):
                with store.tx() as db:
                    eco_skills = skills.discover_ecosystem_skills(db, home_dir=home_dir)
                    found_slugs = {it["slug"]: it["sources"] for it in eco_skills["items"]}
                    self.assertGreater(len(eco_skills["items"]), 120)
                    self.assertEqual(eco_skills["total"], len(eco_skills["items"]))
                    self.assertIn("pi-fast-edit", found_slugs)
                    self.assertIn("pi", found_slugs["pi-fast-edit"])
                    self.assertIn("claw-browser", found_slugs)
                    self.assertIn("hermes-research", found_slugs)
                    self.assertIn("system-review", found_slugs)
                    self.assertIn("codex", found_slugs["system-review"])
                    self.assertIn("audio-wave", found_slugs)
                    self.assertEqual(found_slugs["code-audit"][0], "codex")

                    disc = workflow_hub.discover_local_ecosystem(db, store.root, home_dir=home_dir)
                    installed_eco = {a["slug"]: a for a in disc["ecosystem_agents"] if a["installed"]}
                    self.assertIn("hermes", installed_eco)
                    self.assertIn("pi", installed_eco)
                    self.assertIn("openclaw", installed_eco)

                    # Self-loop edge must be rejected cleanly
                    hub = workflow_hub.get_workflow_hub(db, store.root)
                    with self.assertRaises(Problem):
                        workflow_hub.save_workflow_hub(db, store.root, {
                            "stages": hub["stages"],
                            "edges": [{"id": "bad", "from": "decompose", "to": "decompose"}],
                        })

                    # Custom ComfyUI coordinates + DAG skip edge persist accurately
                    stages = list(hub["stages"])
                    stages[0]["pos"] = {"x": 120, "y": 240}
                    custom_edges = [{"id": "e_skip", "from": "decompose", "to": "verify"}]
                    applied = workflow_hub.apply_discovered_ecosystem(db, store.root, {
                        "ecosystem_agents": [installed_eco["hermes"], installed_eco["pi"]],
                        "workflow_hub": {"stages": stages, "edges": custom_edges},
                    })
                    self.assertTrue(applied["ok"])
                    custom_ids = {ca["id"] for ca in applied["providers"]["custom_agents"]}
                    self.assertIn("cli:hermes", custom_ids)
                    self.assertIn("cli:pi", custom_ids)
                    reloaded = workflow_hub.get_workflow_hub(db, store.root)
                    self.assertEqual(reloaded["stages"][0]["pos"], {"x": 120, "y": 240})
                    self.assertEqual(reloaded["edges"], custom_edges)

                    # Full available_skills without 48-item truncation
                    self.assertTrue(reloaded["skills_loaded"])
                    self.assertGreater(len(reloaded["available_skills"]), 120)

    def test_stage_skill_modes_nl_architect_and_runtime_prompt_injection(self):
        with patch.dict(os.environ, {"APLIOT_DISABLE_LARK_PROBE": "1"}), tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            home_dir = tmp_path / "home"
            plug_skill = home_dir / ".gemini" / "config" / "plugins" / "chrome-devtools-plugin" / "skills" / "a11y-debugging"
            plug_skill.mkdir(parents=True, exist_ok=True)
            (plug_skill / "SKILL.md").write_text(
                "---\nname: a11y-debugging\ndescription: Accessibility audit helper\n---\nAlways check contrast and ARIA labels.\n",
                encoding="utf-8",
            )
            codex_skill = home_dir / ".codex" / "skills" / "sec-review"
            codex_skill.mkdir(parents=True, exist_ok=True)
            (codex_skill / "SKILL.md").write_text(
                "---\nname: sec-review\ndescription: Security checklist\n---\nVerify auth boundaries.\n",
                encoding="utf-8",
            )

            store = Store(tmp_path / "store")
            with patch.object(Path, "home", return_value=home_dir), patch.dict(
                os.environ, {"APLIOT_SKILLS_HOME": str(home_dir)}
            ):
                from workbench import agents, store as store_mod
                with store.tx() as db:
                    hub0 = workflow_hub.get_workflow_hub(db, store.root)
                    self.assertEqual([s["skill_mode"] for s in hub0["stages"]], ["auto", "auto", "auto"])

                    # NL architect supports pinning skill, setting auto, and turning off
                    plan_pin = workflow_hub.plan_workflow_from_prompt(db, store.root, {
                        "message": "自动验收环节挂载 a11y-debugging skill，任务拆解不挂载skill",
                        "draft_config": hub0,
                    })
                    prop = plan_pin["proposed_config"]
                    by_id = {s["id"]: s for s in prop["stages"]}
                    self.assertEqual(by_id["verify"]["skill_mode"], "pin")
                    self.assertEqual(by_id["verify"]["skills"], ["a11y-debugging"])
                    self.assertEqual(by_id["decompose"]["skill_mode"], "off")
                    self.assertEqual(by_id["decompose"]["skills"], [])

                    saved = workflow_hub.save_workflow_hub(db, store.root, prop)
                    saved_by_id = {s["id"]: s for s in saved["stages"]}
                    self.assertEqual(saved_by_id["verify"]["skill_mode"], "pin")
                    self.assertEqual(saved_by_id["verify"]["skills"], ["a11y-debugging"])

                    # Confirm a task -> stage 0 (decompose) has skill_mode=off, stage 2 (verify) has pin=[a11y-debugging]
                    cid = create_candidate(db, {
                        "line": "personal",
                        "title": "前端无障碍巡检",
                        "body": "检查首页按钮可读性并完成验收",
                        "criteria": "无障碍核验通过",
                        "flow": "research",
                        "agent": "auto",
                        "reviewer": "auto",
                    }, "manual", "sk1")
                    confirm(db, [{"id": cid, "version": 1}])

                    # Claim stage 0 (调研 / plan -> decompose, skill_mode=off)
                    job0 = store_mod.claim(db, {"codex", "claude"})
                    self.assertIsNotNone(job0)
                    pctx0 = job0.get("project_context") or {}
                    self.assertEqual(pctx0.get("stage_skill_mode"), "off")
                    self.assertFalse(pctx0.get("stage_skills"))
                    prompt0 = agents._build_prompt(job0, False, False, [])
                    self.assertIn("不额外挂载 Skill", prompt0)

                    # Advance directly to verify stage (stage=2, 验收 / review -> verify, pin=[a11y-debugging])
                    db.execute("UPDATE tasks SET status='queued', lease='', expires=0, stage=2 WHERE id=?", (cid,))
                    job2 = store_mod.claim(db, {"codex", "claude"})
                    self.assertIsNotNone(job2)
                    pctx2 = job2.get("project_context") or {}
                    self.assertEqual(pctx2.get("stage_skill_mode"), "pin")
                    self.assertEqual([s["slug"] for s in (pctx2.get("stage_skills") or [])], ["a11y-debugging"])
                    prompt2 = agents._build_prompt(job2, False, True, [])
                    self.assertIn("a11y-debugging", prompt2)
                    self.assertIn("固定挂载了以下必用 Skill", prompt2)

                    # Triage stage pinned skill injection
                    full_tpl = next(t for t in hub0["templates"] if t["id"] == "full_7")
                    t_stages = list(full_tpl["stages"])
                    for st in t_stages:
                        if st["id"] == "triage":
                            st["skill_mode"] = "pin"
                            st["skills"] = ["sec-review"]
                    workflow_hub.save_workflow_hub(db, store.root, {"template_id": "full_7", "stages": t_stages})
                    cid_t = create_candidate(db, {
                        "line": "personal",
                        "title": "安全工单",
                        "body": "排查鉴权绕过问题",
                        "criteria": "输出核验报告",
                        "flow": "brief",
                    }, "inbox", "sk_triage")
                    triage.schedule(db, cid_t)

                captured_triage = {}

                def fake_triage_run(job, owned):
                    captured_triage.update(job)
                    return {"output": json.dumps({"items": [{"title": "核查鉴权", "body": "排查鉴权", "criteria": "通过"}], "waiting_id": "", "duplicate_id": ""})}

                with patch.object(triage, "available", return_value={"codex", "claude"}), patch.object(
                    triage, "run_agent", side_effect=fake_triage_run
                ):
                    self.assertTrue(triage.enrich_once(store))
                t_pctx = captured_triage.get("project_context") or {}
                self.assertEqual([s["slug"] for s in (t_pctx.get("stage_skills") or [])], ["sec-review"])

    def test_stage_model_params_persistence_routing_discovery_and_triage(self):
        with patch.dict(os.environ, {"APLIOT_DISABLE_LARK_PROBE": "1"}), tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            store = Store(tmp_path / "store")
            with store.tx() as db:
                hub0 = workflow_hub.get_workflow_hub(db, store.root)
                stages = json.loads(json.dumps(hub0["stages"]))
                for st in stages:
                    if st["id"] == "decompose":
                        st["agent"] = "claude"
                        st["model_params"] = {"model": "claude-sonnet-4-5", "effort": "medium"}
                    elif st["id"] == "execute":
                        st["agent"] = "codex"
                        st["model_params"] = {"model": "gpt-5.4", "effort": "high", "speed": "fast"}

                saved = workflow_hub.save_workflow_hub(db, store.root, {"stages": stages})
                by_id = {s["id"]: s for s in saved["stages"]}
                self.assertEqual(by_id["decompose"]["model_params"], {"model": "claude-sonnet-4-5", "effort": "medium"})
                self.assertEqual(by_id["execute"]["model_params"], {"model": "gpt-5.4", "effort": "high", "speed": "fast"})

                routing = providers.get_routing_policy(db)
                r_by_id = {s["id"]: s for s in routing["stages"]}
                self.assertEqual(r_by_id["decompose"]["model_params"], {"model": "claude-sonnet-4-5", "effort": "medium"})
                self.assertEqual(r_by_id["execute"]["model_params"], {"model": "gpt-5.4", "effort": "high", "speed": "fast"})

                # Reload from DB & verify _seed_from_routing preserves model_params
                reloaded = workflow_hub.get_workflow_hub(db, store.root)
                rl_by_id = {s["id"]: s for s in reloaded["stages"]}
                self.assertEqual(rl_by_id["execute"]["model_params"], {"model": "gpt-5.4", "effort": "high", "speed": "fast"})

                seeded = workflow_hub.normalize_workflow_hub(None, routing_policy=routing)
                sd_by_id = {s["id"]: s for s in seeded["stages"]}
                self.assertEqual(sd_by_id["decompose"]["model_params"], {"model": "claude-sonnet-4-5", "effort": "medium"})
                self.assertEqual(sd_by_id["execute"]["model_params"], {"model": "gpt-5.4", "effort": "high", "speed": "fast"})

                # NL architect switching agent resets stale model_params
                plan = workflow_hub.plan_workflow_from_prompt(db, store.root, {
                    "message": "任务执行用 Claude Code",
                    "draft_config": reloaded,
                })
                exec_after = next(s for s in plan["proposed_config"]["stages"] if s["id"] == "execute")
                self.assertEqual(exec_after["agent"], "claude")
                self.assertEqual(exec_after["model_params"], {})

                # discover_local_ecosystem exposes models & capabilities for builtin_agents and models
                providers.save_provider(db, store.root, {
                    "id": "openai",
                    "api_key": "sk-test-123456",
                    "model": "gpt-4.1",
                    "enabled": True,
                    "worker_enabled": True,
                    "set_active": False,
                })
                disc = workflow_hub.discover_local_ecosystem(db, store.root, home_dir=tmp_path)
                codex_entry = next(b for b in disc["builtin_agents"] if b["id"] == "codex")
                self.assertIn("models", codex_entry)
                self.assertIn("capabilities", codex_entry)
                self.assertIn("supports_model_refresh", codex_entry)
                openai_entry = next(m for m in disc["models"] if m["id"] == "openai")
                self.assertEqual(openai_entry["agent_id"], "model:openai")
                self.assertIn("gpt-4.1", openai_entry["models"])
                self.assertIn("capabilities", openai_entry)

                # Triage stage forwards model_params to run_agent job
                full_tpl = next(t for t in hub0["templates"] if t["id"] == "full_7")
                t_stages = json.loads(json.dumps(full_tpl["stages"]))
                for st in t_stages:
                    if st["id"] == "triage":
                        st["agent"] = "codex"
                        st["model_params"] = {"model": "gpt-5.4", "effort": "low"}
                workflow_hub.save_workflow_hub(db, store.root, {"template_id": "full_7", "stages": t_stages})
                cid = create_candidate(db, {
                    "line": "personal",
                    "title": "分拣模型参数透传测试",
                    "body": "核查接口报错并补单测",
                    "criteria": "通过",
                    "flow": "brief",
                }, "inbox", "mp_triage")
                triage.schedule(db, cid)

            captured = {}

            def fake_run(job, owned):
                captured.update(job)
                return {"output": json.dumps({"items": [{"title": "核查接口", "body": "补单测", "criteria": "通过"}], "waiting_id": "", "duplicate_id": ""})}

            with patch.object(triage, "available", return_value={"codex", "claude"}), patch.object(
                triage, "run_agent", side_effect=fake_run
            ):
                self.assertTrue(triage.enrich_once(store))
            self.assertEqual(captured.get("runner"), "codex")
            self.assertEqual(captured.get("model_params"), {"model": "gpt-5.4", "effort": "low"})

    def test_conditional_dispatch_guardrails_nl_and_runtime_enforcement(self):
        with patch.dict(os.environ, {"APLIOT_DISABLE_LARK_PROBE": "1"}), tempfile.TemporaryDirectory() as tmp:
            store = Store(tmp)
            with store.tx() as db:
                hub0 = workflow_hub.get_workflow_hub(db, store.root)
                smart_tpl = next(t for t in hub0["templates"] if t["id"] == "smart_branch")
                saved = workflow_hub.save_workflow_hub(db, store.root, {
                    "template_id": "smart_branch",
                    "stages": smart_tpl["stages"],
                    "edges": smart_tpl["edges"],
                })
                exec_stage = next(s for s in saved["stages"] if s["phase_group"] == "execute")
                self.assertTrue(exec_stage["parallel_dispatch"])
                self.assertEqual(len(exec_stage["dispatch_rules"]), 2)
                self.assertIn("改数据库/迁移", exec_stage["guardrails"]["pre_block_rules"])

                # 1. evaluate_stage_dispatch matches A / B + pre-block redline
                ev_fe = workflow_hub.evaluate_stage_dispatch(
                    exec_stage,
                    "重写登录页面前端 UI 样式组件",
                    available_agents={"claude", "codex"},
                )
                self.assertEqual(ev_fe["selected_agent"], "claude")
                self.assertFalse(ev_fe["blocked"])

                ev_both = workflow_hub.evaluate_stage_dispatch(
                    exec_stage,
                    "新增前端页面并修改后端接口，涉及改数据库字段迁移",
                    available_agents={"claude", "codex"},
                )
                self.assertEqual(len(ev_both["parallel_targets"]), 2)
                self.assertTrue(ev_both["blocked"])
                self.assertTrue(any("改数据库" in r or "数据库" in r for r in ev_both["block_reasons"]))

                # 2. NL architect parses conditional dispatch + pre-block + independent review
                planned = workflow_hub.plan_workflow_from_prompt(
                    db,
                    store.root,
                    {
                        "message": "任务执行前端页面给 Claude，后端接口给 Codex，并行拆单，涉及删文件自动阻断，验收开启独立核验",
                        "draft_config": saved,
                    },
                )
                prop = planned["proposed_config"]
                p_exec = next(s for s in prop["stages"] if s["phase_group"] == "execute")
                self.assertTrue(p_exec["parallel_dispatch"])
                self.assertTrue(any(r["agent"] == "claude" for r in p_exec["dispatch_rules"]))
                self.assertTrue(any(r["agent"] == "codex" for r in p_exec["dispatch_rules"]))
                self.assertTrue(any("删" in gr for gr in p_exec["guardrails"]["pre_block_rules"]))

                # 3. Simulation surfaces routed_count and blocked_count
                sim = workflow_hub.simulate_workflow_hub(db, store.root, {
                    "scenario": "smart_branch",
                    "sample": "新增前端页面并调整后端接口，涉及改数据库迁移",
                    "draft_config": saved,
                })
                self.assertGreaterEqual(sim["routed_count"], 1)
                self.assertGreaterEqual(sim["blocked_count"], 1)

                # 4. Runtime pre-block -> guard_block pending question -> reject halts, approve proceeds with routed agent
                stages_runtime = json.loads(json.dumps(smart_tpl["stages"]))
                for st in stages_runtime:
                    if st["id"] == "decompose":
                        st["enabled"] = False
                    elif st["id"] == "verify":
                        st["guardrails"]["independent_reviewer"] = True
                        st["guardrails"]["max_reject_loops"] = 2
                workflow_hub.save_workflow_hub(db, store.root, {"stages": stages_runtime})

                cid1 = create_candidate(db, {
                    "line": "personal",
                    "title": "调整前端页并改数据库字段",
                    "body": "新增前端页面，同时改数据库 user 表字段迁移",
                    "criteria": "运行通过",
                    "flow": "brief",
                }, "inbox", "g_rej")
                c1_row = db.execute("SELECT version FROM candidates WHERE id=?", (cid1,)).fetchone()
                confirm(db, [{"id": cid1, "version": int(c1_row["version"])}])
                tid1 = cid1

                claimed_blocked = claim(db, {"claude", "codex"}, line="personal")
                self.assertIsNone(claimed_blocked)
                q1 = task_queue.get_pending_question(db, tid1)
                self.assertIsNotNone(q1)
                self.assertEqual(q1["kind"], "guard_block")

                # Reject -> blocked
                task_queue.answer_pending_question(db, tid1, "暂不放行", option_index=1)
                t1_after_rej = db.execute("SELECT status, reason FROM tasks WHERE id=?", (tid1,)).fetchone()
                self.assertEqual(t1_after_rej["status"], "blocked")
                self.assertIn("自动阻断未放行", t1_after_rej["reason"])

                # Approve task 2 -> routes to claude on execute, then independent reviewer picks codex (not claude)
                cid2 = create_candidate(db, {
                    "line": "personal",
                    "title": "重构前端按钮样式并在完成后外部发布上线",
                    "body": "重写前端页面样式与交互动画，验收后对外发送通知发布",
                    "criteria": "样式正确",
                    "flow": "brief",
                }, "inbox", "g_app")
                c2_row = db.execute("SELECT version FROM candidates WHERE id=?", (cid2,)).fetchone()
                confirm(db, [{"id": cid2, "version": int(c2_row["version"])}])
                tid2 = cid2

                self.assertIsNone(claim(db, {"claude", "codex"}, line="personal"))
                q2 = task_queue.get_pending_question(db, tid2)
                self.assertEqual(q2["kind"], "guard_block")
                task_queue.answer_pending_question(db, tid2, "确认放行", option_index=0)

                job_exec = claim(db, {"claude", "codex"}, line="personal")
                self.assertIsNotNone(job_exec)
                self.assertEqual(job_exec["id"], tid2)
                self.assertEqual(job_exec["runner"], "claude")

                # Finish execute stage (stage 0 since decompose is disabled), advance to review stage 1
                finish(db, job_exec, result={"output": "前端样式改造完成"})
                job_rev1 = claim(db, {"claude", "codex"}, line="personal")
                self.assertIsNotNone(job_rev1)
                self.assertEqual(job_rev1["runner"], "codex")

                # Review fail #1 -> requeues to execute, failure #2 hits max_reject_loops=2 -> blocked
                finish(db, job_rev1, result={"pass": False, "output": "缺边距截图"})
                t2_after_r1 = db.execute("SELECT status, stage FROM tasks WHERE id=?", (tid2,)).fetchone()
                self.assertEqual(t2_after_r1["status"], "queued")
                self.assertEqual(t2_after_r1["stage"], 0)

                job_exec2 = claim(db, {"claude", "codex"}, line="personal")
                finish(db, job_exec2, result={"output": "补齐边距截图"})
                job_rev2 = claim(db, {"claude", "codex"}, line="personal")
                finish(db, job_rev2, result={"pass": False, "output": "仍不达标"})
                t2_after_r2 = db.execute("SELECT status FROM tasks WHERE id=?", (tid2,)).fetchone()
                self.assertEqual(t2_after_r2["status"], "blocked")


if __name__ == "__main__":
    unittest.main()
