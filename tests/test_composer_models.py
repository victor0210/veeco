"""Project scene rules, task snapshots and actual worker selection."""
import tempfile
import unittest

from workbench import composer_models as rules
from workbench.store import Store, claim, confirm, create_candidate, finish, task_action


class ComposerModelTests(unittest.TestCase):
    def test_new_tasks_snapshot_scene_and_manual_switch_stays_local(self):
        with tempfile.TemporaryDirectory() as root, Store(root).tx() as db:
            line = "personal"
            review = {"agent": "codex", "params": {"model": "review-model", "effort": "high"}}
            execute = {"agent": "claude", "params": {"model": "work-model"}}

            def candidate(**extra):
                return create_candidate(db, {"line": line, "title": "检查交付", "flow": "build", **extra})

            old = candidate()
            rules.save_project(db, line, "review", review)
            rules.save_project(db, line, "execute", execute)
            tid = candidate()
            explicit = candidate(agent="claude", reviewer="claude")
            self.assertEqual(rules.task_rules(db, explicit), {})
            self.assertEqual(rules.task_rules(db, old), {})
            self.assertEqual(rules.project_rules(db, "other"), {})
            rules.save_project(db, line, "review", None)
            self.assertEqual(rules.task_rules(db, tid), {"execute": execute, "review": review})
            confirm(db, [{"id": tid, "version": 1}])
            db.execute("DELETE FROM meta WHERE key=?", ("task_stage_specs:" + tid,))
            db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("task_phases:" + tid, '["研发与实现","独立验收"]'))
            for stage, config in enumerate((execute, review)):
                db.execute("UPDATE tasks SET status='queued',stage=?,wake=0 WHERE id=?", (stage, tid))
                job = claim(db, {"codex", "claude"})
                self.assertEqual(job["runner"], config["agent"])
                self.assertEqual(job["model_params"], config["params"])
                if stage == 0:
                    finish(db, job, {"output":"实现报告"})  # Persist the real author for independent review.
            rev = db.execute("SELECT revision FROM tasks WHERE id=?", (tid,)).fetchone()[0]
            task_action(db, tid, "config", {"revision": rev, "agent": "codex", "remember_selection": False,
                                            "preserve_phases": True, "model_params": {"effort": "low"}})
            self.assertEqual(rules.task_rules(db, tid), {})
            self.assertEqual(rules.project_rules(db, line), {"execute": execute})

    def test_bot_dispatch_inherits_resolved_project_unless_manually_selected(self):
        from workbench.server import mutate
        with tempfile.TemporaryDirectory() as root, Store(root).tx() as db:
            config = {"agent": "codex", "params": {"model": "work-model", "effort": "high"}}
            rules.save_project(db, "personal", "execute", config)
            for inherit, expected in ((True, "codex"), (False, "claude")):
                data = {"line": "personal", "title": "检查本轮实现", "flow": "build",
                        "agent": "claude", "inherit_project_exec": inherit, "remember_selection": False,
                        "request_id": str(inherit)}
                result = mutate(db, "/api/candidate", data, store_root=root)
                agent = db.execute("SELECT agent FROM candidates WHERE id=?", (result["id"],)).fetchone()[0]
                self.assertEqual(agent, expected)
