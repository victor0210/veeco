"""Tests for preserving explicit execution engines on review stages and isolating cross-CLI model params."""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from workbench import agents, composer_models, providers, smart_routing
from workbench.store import (
    Store,
    claim,
    confirm,
    continue_task,
    create_candidate,
    finish,
    fork_task,
    one,
    save_task_params,
    task_phases,
)


class ExplicitEngineReviewAndModelIsolationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.store = Store(self.root / "data")

    def test_explicit_engine_normalizes_auto_reviewer_and_keeps_review_on_same_engine(self) -> None:
        avail = {"antigravity", "codex", "claude"}
        with self.store.tx() as db:
            cid = create_candidate(db, {
                "line": "personal",
                "title": "重构并补单测与独立验收",
                "body": "针对列表页面做功能修改并补充回归单测和独立验收",
                "flow": "auto",
                "agent": "antigravity",
                "reviewer": "auto",
            })
            save_task_params(db, cid, {"model": "gemini-pro-orchestrator"}, strict=False)
            cand = one(db, "SELECT agent, reviewer FROM candidates WHERE id=?", (cid,))
            self.assertEqual((cand["agent"], cand["reviewer"]), ("antigravity", "antigravity"))

            confirm(db, [{"id": cid, "version": 1}])
            self.assertEqual(task_phases(db, cid, "build"), ["研发与实现", "独立验收"])

            j0 = claim(db, avail)
            self.assertIsNotNone(j0)
            self.assertEqual((j0["phase"], j0["runner"]), ("研发与实现", "antigravity"))
            self.assertEqual(j0["model_params"], {"model": "gemini-pro-orchestrator"})
            finish(db, j0, {"output": "已完成研发修改"})

            j1 = claim(db, avail)
            self.assertIsNotNone(j1)
            self.assertEqual((j1["phase"], j1["runner"]), ("独立验收", "antigravity"))
            self.assertEqual(j1["model_params"], {"model": "gemini-pro-orchestrator"})
            finish(db, j1, {"pass": True, "output": "独立验收通过"})

    def test_legacy_task_with_concrete_agent_and_auto_reviewer_stays_on_primary_engine(self) -> None:
        avail = {"antigravity", "codex", "claude"}
        with self.store.tx() as db:
            cid = create_candidate(db, {
                "line": "personal",
                "title": "历史遗留任务验收防切引擎",
                "body": "完成页面优化并发布",
                "flow": "build",
                "agent": "antigravity",
            })
            # Simulate legacy DB row where reviewer remained 'auto' alongside concrete agent='antigravity'
            db.execute("UPDATE candidates SET reviewer='auto' WHERE id=?", (cid,))
            save_task_params(db, cid, {"model": "gemini-pro-orchestrator"}, strict=False)
            confirm(db, [{"id": cid, "version": 1}])
            db.execute("DELETE FROM meta WHERE key=?", ("task_stage_specs:" + cid,))
            db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("task_phases:" + cid, json.dumps(["研发与实现", "独立验收"], ensure_ascii=False)))

            j0 = claim(db, avail)
            self.assertEqual((j0["phase"], j0["runner"]), ("研发与实现", "antigravity"))
            finish(db, j0, {"output": "修改完成"})

            j1 = claim(db, avail)
            self.assertIsNotNone(j1)
            self.assertEqual((j1["phase"], j1["runner"]), ("独立验收", "antigravity"))
            self.assertEqual(j1["model_params"], {"model": "gemini-pro-orchestrator"})

            # Also verify legacy computer_use row with reviewer='auto' does not switch to codex
            with patch("workbench.agents._resolve_binary", side_effect=lambda b: f"/usr/local/bin/{b}"), \
                 patch("workbench.providers.is_cli_agent_enabled", return_value=True):
                cid_cu = create_candidate(db, {
                    "line": "personal",
                    "title": "桌面操作遗留任务",
                    "body": "在浏览器核对页面并发布",
                    "flow": "build",
                    "agent": "antigravity",
                    "exec_mode": "computer_use",
                })
                db.execute("UPDATE candidates SET reviewer='auto' WHERE id=?", (cid_cu,))
                db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("task_mode:" + cid_cu, "computer_use"))
                save_task_params(db, cid_cu, {"model": "gemini-pro-orchestrator"}, strict=False)
                confirm(db, [{"id": cid_cu, "version": 1}])
                db.execute("DELETE FROM meta WHERE key=?", ("task_stage_specs:" + cid_cu,))
                db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("task_phases:" + cid_cu, json.dumps(["研发与实现", "独立验收"], ensure_ascii=False)))

                cu0 = claim(db, avail)
                self.assertEqual((cu0["id"], cu0["runner"]), (cid_cu, "antigravity"))
                finish(db, cu0, {"output": "操作完成"})
                cu1 = claim(db, avail)
                self.assertEqual((cu1["id"], cu1["phase"], cu1["runner"]), (cid_cu, "独立验收", "antigravity"))
                self.assertEqual(cu1["model_params"], {"model": "gemini-pro-orchestrator"})

    def test_continue_task_and_fork_task_normalize_legacy_auto_reviewer_without_breaking_explicit(self) -> None:
        with self.store.tx() as db:
            cid = create_candidate(db, {
                "line": "personal",
                "title": "追问与分支测试",
                "body": "先查一下列表文案",
                "flow": "quick",
                "agent": "antigravity",
            })
            db.execute("UPDATE candidates SET reviewer='auto' WHERE id=?", (cid,))
            save_task_params(db, cid, {"model": "gemini-pro-orchestrator"}, strict=False)
            confirm(db, [{"id": cid, "version": 1}])
            j0 = claim(db, {"antigravity", "codex"})
            finish(db, j0, {"output": "已处理"})

            # Round 2 followup keeping antigravity normalizes legacy reviewer='auto' -> 'antigravity'
            continue_task(db, cid, {
                "prompt": "发布吧",
                "agent": "antigravity",
                "model_params": {"model": "gemini-pro-orchestrator"},
                "exec_mode": "full",
            })
            c_r2 = one(db, "SELECT agent, reviewer FROM candidates WHERE id=?", (cid,))
            self.assertEqual((c_r2["agent"], c_r2["reviewer"]), ("antigravity", "antigravity"))

            # Forking a legacy row normalizes reviewer='auto' -> 'antigravity'
            db.execute("UPDATE candidates SET reviewer='auto' WHERE id=?", (cid,))
            forked = fork_task(db, cid, 1)
            fk_row = one(db, "SELECT agent, reviewer FROM candidates WHERE id=?", (forked["id"],))
            self.assertEqual((fk_row["agent"], fk_row["reviewer"]), ("antigravity", "antigravity"))

            # Explicit distinct reviewer stays distinct; switching back to auto sets reviewer='auto'
            db.execute("UPDATE candidates SET reviewer='claude' WHERE id=?", (cid,))
            db.execute("UPDATE tasks SET status='done' WHERE id=?", (cid,))
            continue_task(db, cid, {"prompt": "再改一处并让 claude 审", "agent": "antigravity"})
            self.assertEqual(one(db, "SELECT reviewer FROM candidates WHERE id=?", (cid,))["reviewer"], "claude")

            db.execute("UPDATE tasks SET status='done' WHERE id=?", (cid,))
            continue_task(db, cid, {"prompt": "切回自动调度", "agent": "auto"})
            c_auto = one(db, "SELECT agent, reviewer FROM candidates WHERE id=?", (cid,))
            self.assertEqual((c_auto["agent"], c_auto["reviewer"]), ("auto", "auto"))

    def test_auto_agent_still_runs_heterogeneous_cross_review(self) -> None:
        avail = {"antigravity", "codex", "claude"}
        with self.store.tx() as db:
            cid = create_candidate(db, {
                "line": "personal",
                "title": "自动调度异构交叉验收回归",
                "body": "针对认证模块修改代码并补充单元测试与独立验收",
                "flow": "auto",
                "agent": "auto",
                "reviewer": "auto",
            })
            confirm(db, [{"id": cid, "version": 1}])
            self.assertEqual(task_phases(db, cid, "build"), ["研发与实现", "独立验收"])
            j0 = claim(db, avail)
            self.assertIsNotNone(j0)
            exec_runner = j0["runner"]
            finish(db, j0, {"output": "已完成改动"})
            j1 = claim(db, avail)
            self.assertIsNotNone(j1)
            self.assertEqual(j1["phase"], "独立验收")
            self.assertNotEqual(j1["runner"], exec_runner)

    def test_explicit_different_reviewer_isolates_primary_task_params_completely(self) -> None:
        avail = {"antigravity", "codex"}
        with self.store.tx() as db:
            cid = create_candidate(db, {
                "line": "personal",
                "title": "显式跨引擎验收参数隔离",
                "body": "修改配置并交叉验收",
                "flow": "build",
                "agent": "antigravity",
                "reviewer": "codex",
            })
            save_task_params(
                db,
                cid,
                {"model": "gemini-pro-orchestrator", "effort": "high", "context_window": "1m", "speed": "fast"},
                strict=False,
            )
            confirm(db, [{"id": cid, "version": 1}])
            db.execute("DELETE FROM meta WHERE key=?", ("task_stage_specs:" + cid,))
            db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("task_phases:" + cid, json.dumps(["研发与实现", "独立验收"], ensure_ascii=False)))

            j0 = claim(db, avail)
            self.assertEqual(j0["runner"], "antigravity")
            self.assertEqual(j0["model_params"]["model"], "gemini-pro-orchestrator")
            finish(db, j0, {"output": "研发完成"})

            j1 = claim(db, avail)
            self.assertEqual((j1["phase"], j1["runner"]), ("独立验收", "codex"))
            # Full isolation: primary engine model/effort/context_window/speed must NOT leak into codex
            self.assertEqual(j1["model_params"], {})

    def test_composer_models_project_review_inheritance_preserved_for_project_dialog_only(self) -> None:
        with self.store.tx() as db:
            review_rule = {"agent": "claude", "params": {"model": "claude-sonnet-4-6", "effort": "high"}}
            composer_models.save_project(db, "personal", "review", review_rule)

            # 1) Normal project dialog (no reviewer passed, inherit_project_exec=None): inherits review rule
            c_norm = create_candidate(db, {
                "line": "personal",
                "title": "普通项目对话任务",
                "flow": "build",
                "agent": "antigravity",
            })
            self.assertEqual(composer_models.task_rules(db, c_norm), {"review": review_rule})

            # 2) Bot manual override (inherit_project_exec=False): does NOT inherit project review rule
            c_manual = create_candidate(db, {
                "line": "personal",
                "title": "手动临时切模型任务",
                "flow": "build",
                "agent": "antigravity",
                "inherit_project_exec": False,
            })
            self.assertEqual(composer_models.task_rules(db, c_manual), {})

            # 3) Explicit reviewer passed: does NOT inherit project review rule
            c_exp = create_candidate(db, {
                "line": "personal",
                "title": "显式指定验收者",
                "flow": "build",
                "agent": "antigravity",
                "reviewer": "antigravity",
            })
            self.assertEqual(composer_models.task_rules(db, c_exp), {})

    def test_cli_model_compatibility_and_agents_fallback(self) -> None:
        with patch.dict(os.environ, {}, clear=True):
            self.assertFalse(providers.is_model_compatible_with_cli("codex", "gemini-pro-orchestrator"))
            self.assertFalse(providers.is_model_compatible_with_cli("codex", "claude-sonnet-4-6"))
            self.assertFalse(providers.is_model_compatible_with_cli("codex", "deepseek-reasoner"))
            self.assertTrue(providers.is_model_compatible_with_cli("codex", "gpt-5.4"))
            self.assertTrue(providers.is_model_compatible_with_cli("codex", "o3-mini"))

            self.assertFalse(providers.is_model_compatible_with_cli("claude", "gemini-pro-orchestrator"))
            self.assertFalse(providers.is_model_compatible_with_cli("claude", "gpt-5.4"))
            self.assertFalse(providers.is_model_compatible_with_cli("claude", "o3"))
            self.assertTrue(providers.is_model_compatible_with_cli("claude", "claude-opus-4-6"))

            self.assertFalse(providers.is_model_compatible_with_cli("gemini", "gpt-5.4"))
            self.assertFalse(providers.is_model_compatible_with_cli("gemini", "claude-sonnet-4-6"))
            self.assertTrue(providers.is_model_compatible_with_cli("gemini", "gemini-2.5-pro"))

            # Antigravity is multi-vendor and never rejected by vendor prefix
            self.assertTrue(providers.is_model_compatible_with_cli("antigravity", "gemini-pro-orchestrator"))
            self.assertTrue(providers.is_model_compatible_with_cli("antigravity", "claude-opus-4-6-thinking"))
            self.assertTrue(providers.is_model_compatible_with_cli("antigravity", "gpt-oss-120b"))

        # Env-aware exceptions: DeepSeek-via-Codex and external Claude provider / ANTHROPIC_BASE_URL
        with patch.dict(os.environ, {"APLIOT_CODEX_PROVIDER": "deepseek", "DEEPSEEK_API_KEY": "sk-test"}, clear=True):
            self.assertTrue(providers.is_model_compatible_with_cli("codex", "deepseek-reasoner"))
            self.assertFalse(providers.is_model_compatible_with_cli("codex", "gemini-pro-orchestrator"))
        with patch.dict(os.environ, {"ANTHROPIC_BASE_URL": "https://proxy.example.com"}, clear=True):
            self.assertTrue(providers.is_model_compatible_with_cli("claude", "gpt-5.4"))

        # _resolve_runner_params drops foreign model and keeps valid fallback/other params
        with patch.object(providers, "cli_agent_params", return_value={"model": "gpt-5.4", "effort": "", "speed": "", "context_window": ""}):
            resolved = agents._resolve_runner_params("codex", {"model_params": {"model": "gemini-pro-orchestrator", "effort": "high"}})
            self.assertEqual(resolved["model"], "gpt-5.4")
            self.assertEqual(resolved["effort"], "high")

        # End-to-end agents.run_agent on codex never forwards foreign gemini model in CLI flags
        captured: dict = {}

        class FakeProc:
            def __init__(self, args, **kwargs):
                captured["args"] = list(args)
                self.pid = 42424
                self.returncode = 0
                out_idx = captured["args"].index("-o") + 1
                Path(captured["args"][out_idx]).write_text(
                    json.dumps({"pass": True, "output": "验收通过"}, ensure_ascii=False),
                    encoding="utf-8",
                )

            def poll(self):
                return 0

            def wait(self, timeout=None):
                return 0

        ws_dir = self.root / "ws"
        ws_dir.mkdir()
        codex_home = self.root / "codex_home"
        codex_home.mkdir()
        job = {
            "id": "job-foreign-model",
            "line": "personal",
            "title": "测试",
            "body": "测试",
            "criteria": "ok",
            "flow": "build",
            "phase": "独立验收",
            "runner": "codex",
            "exec_mode": "sandbox",
            "workspace_dir": str(ws_dir),
            "model_params": {"model": "gemini-pro-orchestrator", "effort": "high"},
            "conversation": [],
            "notes": [],
            "documents": [],
            "shared": [],
            "attachments": [],
            "current_turn_attachments": [],
            "materials": [],
            "previous": [],
            "artifacts": [],
        }
        with patch.dict(os.environ, {"CODEX_HOME": str(codex_home)}, clear=False), \
             patch("workbench.codex_client.is_enabled", return_value=False), \
             patch("workbench.agents._resolve_binary", return_value="/usr/local/bin/codex"), \
             patch("workbench.providers.cli_agent_model", return_value=""), \
             patch("workbench.agents.subprocess.Popen", side_effect=FakeProc):
            res = agents.run_agent(job, lambda: True)
        self.assertTrue(res.get("pass"))
        self.assertNotIn("gemini-pro-orchestrator", captured.get("args", []))
        self.assertNotIn("-m", captured.get("args", []))

    def test_frontend_session_followup_and_office_engine_resolution(self) -> None:
        import shutil
        import subprocess

        node_bin = shutil.which("node")
        self.assertIsNotNone(node_bin)
        repo_root = Path(__file__).resolve().parent.parent
        views_js = repo_root / "static" / "views.js"
        office_js = repo_root / "static" / "office.js"

        script = f"""
const fs = require('fs');
const vm = require('vm');
const viewsSrc = fs.readFileSync({json.dumps(str(views_js))}, 'utf8');
const officeSrc = fs.readFileSync({json.dumps(str(office_js))}, 'utf8');

function extractSlice(src, startMarker, endMarker) {{
  const s = src.indexOf(startMarker);
  const e = src.indexOf(endMarker, s);
  if (s < 0 || e < 0) throw new Error('Marker not found: ' + startMarker);
  return src.slice(s, e);
}}

const viewsSlice = [
  'let sessionFollowupParams={{model:"",effort:"",speed:"",context_window:""}};',
  'let sessionFollowupAgentVal="";',
  'let sessionFollowupTaskId="";',
  'let sessionFollowupParamsTouched=false;',
  extractSlice(viewsSrc, 'function taskComposerScene(', 'let _apMparamsTrigger='),
  extractSlice(viewsSrc, 'function emptyModelParams(', 'function compactClientModelParams('),
].join('\\n');

const ctx = vm.createContext({{}});
vm.runInContext(viewsSlice, ctx);

const legacyTask = {{
  id: 'legacy-1',
  flow: 'build',
  stage: 1,
  phases: ['研发与实现', '独立验收'],
  agent: 'antigravity',
  reviewer: 'auto',
  model_params: {{ model: 'gemini-pro-orchestrator', effort: 'high' }},
}};
const legacyRes = JSON.parse(JSON.stringify(ctx.resolveSessionFollowupExecState(legacyTask)));

const crossTask = {{
  id: 'cross-1',
  flow: 'build',
  stage: 1,
  phases: ['研发与实现', '独立验收'],
  agent: 'antigravity',
  reviewer: 'codex',
  model_params: {{ model: 'gemini-pro-orchestrator', effort: 'high' }},
}};
const crossRes = JSON.parse(JSON.stringify(ctx.resolveSessionFollowupExecState(crossTask)));

const autoTask = {{
  id: 'auto-1',
  flow: 'build',
  stage: 1,
  phases: ['研发与实现', '独立验收'],
  agent: 'auto',
  reviewer: 'auto',
  model_params: {{}},
}};
const autoRes = JSON.parse(JSON.stringify(ctx.resolveSessionFollowupExecState(autoTask)));

// Also check office.js resolveTaskEngine for legacy review task
const officeSlice = extractSlice(officeSrc, 'function resolveTaskEngine(', 'function assignStations(');
const oCtx = vm.createContext({{
  data: {{ providers: {{ routing: {{ mode: 'smart' }} }} }},
  isValidEngineId: (x) => ['codex', 'claude', 'antigravity'].includes(x),
  taskPhases: (t) => t.phases || [],
}});
vm.runInContext(officeSlice, oCtx);
const officeLegacy = oCtx.resolveTaskEngine({{
  flow: 'build',
  status: 'blocked',
  stage: 1,
  phases: ['研发与实现', '独立验收'],
  agent: 'antigravity',
  reviewer: 'auto',
}}, {{ antigravity: true, codex: true }});

console.log(JSON.stringify({{ legacyRes, crossRes, autoRes, officeLegacy }}));
"""
        proc = subprocess.run([node_bin, "-e", script], capture_output=True, text=True, check=True)
        out = json.loads(proc.stdout)
        self.assertEqual(out["legacyRes"]["agent"], "antigravity")
        self.assertEqual(out["legacyRes"]["params"]["model"], "gemini-pro-orchestrator")
        self.assertEqual(out["crossRes"]["agent"], "codex")
        self.assertEqual(out["crossRes"]["params"]["model"], "")
        self.assertEqual(out["autoRes"]["agent"], "auto")
        self.assertEqual(out["autoRes"]["params"]["model"], "")
        self.assertEqual(out["officeLegacy"], "antigravity")


if __name__ == "__main__":
    unittest.main()
