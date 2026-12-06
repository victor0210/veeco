"""Playwright E2E & visual verification for resuming paused/blocked/waiting tasks via empty Send."""
from __future__ import annotations

from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
import tempfile
import threading
from unittest.mock import patch

from playwright.sync_api import sync_playwright

from workbench import providers
from workbench.server import handler
from workbench.store import Store, confirm, create_candidate, now


def _seed_task(st: Store, *, title: str, status: str, reason: str, step_output: str = "") -> str:
    with st.tx() as db:
        tid = create_candidate(
            db,
            {
                "line": "personal",
                "title": title,
                "body": f"{title} 详细背景说明。",
                "flow": "brief",
                "agent": "antigravity",
                "reviewer": "antigravity",
            },
        )
        confirm(db, [{"id": tid, "version": 1}])
        if step_output:
            db.execute(
                "INSERT OR REPLACE INTO steps(task,stage,output,agent,created) VALUES(?,0,?,?,?)",
                (tid, step_output, "antigravity", now() - 20),
            )
            db.execute(
                "INSERT INTO events(task,kind,body,created) VALUES(?,'start','交付草稿 · antigravity',?)",
                (tid, now() - 25),
            )
        db.execute(
            "UPDATE tasks SET status=?, stage=0, reason=?, updated=? WHERE id=?",
            (status, reason, now() - 5, tid),
        )
    return tid


def _task_db_state(st: Store, tid: str) -> tuple[str, list[tuple[str, str]]]:
    with st.tx() as db:
        status = db.execute("SELECT status FROM tasks WHERE id=?", (tid,)).fetchone()[0]
        events = [
            (r[0], r[1] or "")
            for r in db.execute("SELECT kind, body FROM events WHERE task=? ORDER BY rowid ASC", (tid,)).fetchall()
        ]
    return status, events


def main() -> None:
    out_dir = Path(os.environ.get("APLIOT_EMPTY_RESUME_SHOTS", "/tmp/veeco-empty-send-resume-shots"))
    out_dir.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory() as tmp, patch.dict(
        os.environ,
        {
            "APLIOT_AGENT_MODE": "local",
            "DEEPSEEK_API_KEY": "sk-smoke-dummy",
            "APLIOT_DISABLE_LARK_PROBE": "1",
            "APLIOT_BROWSER_POOL_DIR": os.path.join(tmp, "browser-pool"),
            "APLIOT_SKILLS_HOME": os.path.join(tmp, "skills-home"),
        },
    ), patch("workbench.providers._find_cli_binary", side_effect=lambda exe: f"/usr/local/bin/{exe}"), sync_playwright() as p:
        st = Store(tmp)
        with st.tx() as db:
            db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES('onboarding:done','1')")
            providers.save_cli_settings(db, st.root, {"agent": "antigravity", "enabled": True})
            from workbench.store import digest

            db.execute("INSERT INTO meta VALUES(?,?)", ("pair:" + digest("desk-code"), now() + 900))
            db.execute("INSERT INTO meta VALUES(?,?)", ("pair:" + digest("mob-code"), now() + 900))

        t_blocked = _seed_task(
            st,
            title="阻塞任务空发送恢复验证",
            status="blocked",
            reason="### 验收未通过\n\n1. **缺少参数** — 请补充目标城市或直接点发送恢复。",
            step_output="### 阶段草稿\n\n- 初步整理完成，等待参数确认。",
        )
        t_paused = _seed_task(
            st,
            title="暂停任务Enter恢复验证",
            status="paused",
            reason="已手动停止",
            step_output="### 阶段草稿\n\n- 已完成前半段检查。",
        )
        t_plan = _seed_task(
            st,
            title="方案确认守卫验证",
            status="waiting",
            reason="plan_confirm",
            step_output="### 执行方案\n\n1. 调研背景\n2. 生成报告",
        )
        t_qa = _seed_task(
            st,
            title="提问待答守卫验证",
            status="waiting",
            reason="agent_question",
            step_output="### 待确认问题\n\n1. 目标受众是国内还是海外？",
        )
        t_mat = _seed_task(
            st,
            title="带内容补充恢复验证",
            status="blocked",
            reason="缺少补充口径",
            step_output="### 阶段草稿\n\n- 等待城市参数。",
        )
        t_brief = _seed_task(
            st,
            title="办公室汇报气泡空发送恢复",
            status="blocked",
            reason="发布前检查中断，可直接恢复",
            step_output="### 阶段草稿\n\n- 办公室气泡阶段产出。",
        )
        t_mob = _seed_task(
            st,
            title="移动端空发送恢复验证",
            status="blocked",
            reason="临时网络波动，请恢复执行",
            step_output="### 阶段草稿\n\n- 移动端测试草稿。",
        )

        server = ThreadingHTTPServer(("127.0.0.1", 0), handler(st))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        base_url = f"http://127.0.0.1:{server.server_port}"

        errors: list[str] = []
        action_calls: list[dict] = []
        browser = p.chromium.launch(channel="chrome", headless=True)
        try:
            page = browser.new_page(viewport={"width": 1440, "height": 900}, device_scale_factor=2)
            page.on("pageerror", lambda err: errors.append(f"pageerror: {err}"))
            page.on(
                "console",
                lambda msg: errors.append(f"console-err: {msg.text}")
                if msg.type == "error" or "Content Security Policy" in msg.text
                else None,
            )

            def on_req(req) -> None:
                if req.method == "POST" and req.url.endswith("/api/task/action"):
                    try:
                        action_calls.append(json.loads(req.post_data or "{}"))
                    except Exception:
                        action_calls.append({"raw": req.post_data})

            page.on("request", on_req)
            page.goto(base_url + "/#pair=desk-code")
            page.locator("#officeCanvas, .agent-workspace").first.wait_for()

            # --- 1) Desktop Light: blocked session composer ---
            page.evaluate(
                """async (tid) => {
                  document.documentElement.setAttribute('data-theme', 'light');
                  localStorage.setItem('apliot.theme.v1', 'light');
                  await refresh();
                  await openSession('task', tid);
                }""",
                t_blocked,
            )
            page.locator("#officeComposerForm").wait_for()
            assert page.evaluate("document.querySelectorAll('select:not(.select-pill.is-custom-picker > select)').length") == 0
            align_delta = page.evaluate(
                """() => {
                  const s = document.querySelector('.session-stream')?.getBoundingClientRect();
                  const c = document.querySelector('#officeComposerForm')?.getBoundingClientRect();
                  return s && c ? Math.max(Math.abs(s.left - c.left), Math.abs(s.right - c.right)) : 999;
                }"""
            )
            assert align_delta <= 1.5, f"alignment delta too large: {align_delta}"

            # Single send button only (no extra resume button)
            actions_btns = page.locator("#officeComposerForm .composer-actions button")
            assert actions_btns.count() == 2, f"expected picker + send button only, got {actions_btns.count()}"
            send_btn = page.locator("#officeComposerForm .composer-send-btn")
            assert send_btn.is_visible()
            assert "留空直接恢复执行" in (send_btn.get_attribute("data-tip") or "")
            assert "留空直接点发送" in (page.locator("#officeComposerInput").get_attribute("placeholder") or "")
            assert "留空直接点发送发送按钮" not in page.locator(".session-stream").inner_text()
            page.screenshot(path=str(out_dir / "01-desktop-light-blocked.png"))

            # --- 2) Desktop Dark / Codex + empty Send click resumes directly ---
            page.evaluate(
                """() => {
                  document.documentElement.setAttribute('data-theme', 'dark');
                  localStorage.setItem('apliot.theme.v1', 'dark');
                  localStorage.setItem('apliot.bubbleSkin.v1', 'codex');
                  render();
                }"""
            )
            page.locator("#officeComposerForm").wait_for()
            page.screenshot(path=str(out_dir / "02-desktop-dark-blocked.png"))

            action_calls.clear()
            with page.expect_response(lambda res: res.url.endswith("/api/task/action") and res.status == 200):
                page.locator("#officeComposerForm .composer-send-btn").click()
            page.locator("#toast").wait_for(state="visible")
            assert "已恢复任务执行" in page.locator("#toast").inner_text(), page.locator("#toast").inner_text()
            assert [c.get("action") for c in action_calls if c.get("id") == t_blocked] == ["resume"], action_calls
            st_b, ev_b = _task_db_state(st, t_blocked)
            assert st_b == "queued", st_b
            assert not any(k == "material" for k, _ in ev_b), ev_b

            # --- 3) Desktop paused task: empty Enter resumes directly ---
            page.evaluate(
                """async (tid) => {
                  document.documentElement.setAttribute('data-theme', 'light');
                  localStorage.setItem('apliot.theme.v1', 'light');
                  localStorage.setItem('apliot.bubbleSkin.v1', 'auto');
                  await openSession('task', tid);
                }""",
                t_paused,
            )
            page.locator("#officeComposerInput").wait_for()
            action_calls.clear()
            page.locator("#officeComposerInput").click()
            with page.expect_response(lambda res: res.url.endswith("/api/task/action") and res.status == 200):
                page.keyboard.press("Enter")
            assert [c.get("action") for c in action_calls if c.get("id") == t_paused] == ["resume"], action_calls
            st_p, ev_p = _task_db_state(st, t_paused)
            assert st_p == "queued", st_p
            assert not any(k == "material" for k, _ in ev_p), ev_p

            # --- 4) Guard: waiting + plan_confirm MUST NOT auto-resume on empty Send ---
            page.evaluate("(tid) => openSession('task', tid)", t_plan)
            page.locator("#officeComposerForm").wait_for()
            assert "留空直接点发送" not in (page.locator("#officeComposerInput").get_attribute("placeholder") or "")
            action_calls.clear()
            page.locator("#officeComposerForm .composer-send-btn").click()
            page.wait_for_timeout(300)
            assert not [c for c in action_calls if c.get("id") == t_plan], action_calls
            assert "批准并执行" in page.locator("#toast").inner_text(), page.locator("#toast").inner_text()
            st_pl, _ = _task_db_state(st, t_plan)
            assert st_pl == "waiting", st_pl

            # --- 4b) Guard: waiting + agent_question MUST NOT auto-resume on empty Send ---
            page.evaluate("(tid) => openSession('task', tid)", t_qa)
            page.locator("#officeComposerForm").wait_for()
            assert "留空直接点发送" not in (page.locator("#officeComposerInput").get_attribute("placeholder") or "")
            assert "留空直接点右下角发送按钮" not in page.locator(".session-stream").inner_text()
            action_calls.clear()
            page.locator("#officeComposerForm .composer-send-btn").click()
            page.wait_for_timeout(300)
            assert not [c for c in action_calls if c.get("id") == t_qa], action_calls
            assert "提问卡" in page.locator("#toast").inner_text(), page.locator("#toast").inner_text()
            st_qa, _ = _task_db_state(st, t_qa)
            assert st_qa == "waiting", st_qa

            # --- 5) Non-empty text sends material + resume ---
            page.evaluate("(tid) => openSession('task', tid)", t_mat)
            page.locator("#officeComposerInput").wait_for()
            action_calls.clear()
            page.locator("#officeComposerInput").fill("补充深圳口径说明")
            with page.expect_response(lambda res: res.url.endswith("/api/task/action") and res.status == 200):
                page.locator("#officeComposerForm .composer-send-btn").click()
            page.wait_for_function("(tid) => data.tasks.some(t => t.id === tid && t.status === 'queued')", arg=t_mat)
            assert [c.get("action") for c in action_calls if c.get("id") == t_mat] == ["material", "resume"], action_calls
            st_m, ev_m = _task_db_state(st, t_mat)
            assert st_m == "queued", st_m
            assert any(k == "material" and "补充深圳口径说明" in b for k, b in ev_m), ev_m

            # --- 6) Pixel Office Briefing Bubble empty Send resume ---
            page.evaluate(
                """async (tid) => {
                  page = 'office';
                  officeState.briefingTaskId = tid;
                  officeState.selected = { kind: 'task', id: tid };
                  await refresh();
                }""",
                t_brief,
            )
            page.locator("#officeBriefingReplyForm").wait_for()
            br_send = page.locator("#officeBriefingReplyForm .composer-send-btn")
            assert br_send.is_visible()
            assert "留空直接恢复执行" in (br_send.get_attribute("data-tip") or "")
            assert "留空直接点发送" in (page.locator("#officeBriefingReplyInput").get_attribute("placeholder") or "")
            page.evaluate("toast('')")
            page.wait_for_timeout(180)
            page.screenshot(path=str(out_dir / "03-office-briefing-blocked.png"))

            action_calls.clear()
            page.evaluate(
                """(tid) => {
                  officeState.taskDetail = { ...(officeState.taskDetail || {}), id: tid, status: 'running', reason: '' };
                  const f = document.getElementById('officeBriefingReplyForm');
                  if (f) f.dataset.taskStatus = 'running';
                }""",
                t_brief,
            )
            with page.expect_response(lambda res: res.url.endswith("/api/task/action") and res.status == 200):
                br_send.click()
            page.wait_for_function("(tid) => data.tasks.some(t => t.id === tid && t.status === 'queued')", arg=t_brief)
            assert "已恢复任务执行" in page.locator("#toast").inner_text(), page.locator("#toast").inner_text()
            assert [c.get("action") for c in action_calls if c.get("id") == t_brief] == ["resume"], action_calls
            st_br, ev_br = _task_db_state(st, t_brief)
            assert st_br == "queued", st_br
            assert not any(k == "material" for k, _ in ev_br), ev_br

            # --- 7) Mobile Web 390x844 empty Send resume ---
            mob = browser.new_page(viewport={"width": 390, "height": 844}, device_scale_factor=2)
            mob_actions: list[dict] = []
            mob.on("pageerror", lambda err: errors.append(f"mob-pageerror: {err}"))
            mob.on(
                "console",
                lambda msg: errors.append(f"mob-console-err: {msg.text}")
                if msg.type == "error" or "Content Security Policy" in msg.text
                else None,
            )

            def on_mob_req(req) -> None:
                if req.method == "POST" and req.url.endswith("/api/task/action"):
                    try:
                        mob_actions.append(json.loads(req.post_data or "{}"))
                    except Exception:
                        mob_actions.append({"raw": req.post_data})

            mob.on("request", on_mob_req)
            mob.goto(base_url + "/#pair=mob-code")
            mob.locator(".mc-home-page").wait_for()
            mob.evaluate("(tid) => openSession('task', tid)", t_mob)
            mob.locator("#officeComposerForm").wait_for()
            assert mob.evaluate("document.querySelectorAll('select:not(.select-pill.is-custom-picker > select)').length") == 0
            assert not mob.evaluate("document.documentElement.scrollWidth > innerWidth"), "mobile horizontal overflow"
            assert "直接点发送恢复执行" in (mob.locator("#officeComposerInput").get_attribute("placeholder") or "")
            assert mob.locator("#officeComposerForm .composer-actions button").count() == 2
            mob.screenshot(path=str(out_dir / "04-mobile-390-blocked.png"))

            with mob.expect_response(lambda res: res.url.endswith("/api/task/action") and res.status == 200):
                mob.locator("#officeComposerForm .composer-send-btn").click()
            mob.wait_for_function("(tid) => data.tasks.some(t => t.id === tid && t.status === 'queued')", arg=t_mob)
            assert [c.get("action") for c in mob_actions if c.get("id") == t_mob] == ["resume"], mob_actions
            st_mb, ev_mb = _task_db_state(st, t_mob)
            assert st_mb == "queued", st_mb
            assert not any(k == "material" for k, _ in ev_mb), ev_mb

            assert not errors, f"JS/CSP errors: {errors}"
            print(f"OK verify_empty_send_resume_ui passed; 4 screenshots saved to {out_dir}")
        finally:
            browser.close()
            server.shutdown()


if __name__ == "__main__":
    main()
