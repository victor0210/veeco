import os
import tempfile
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from playwright.sync_api import sync_playwright

from workbench import artifacts, collab, providers
from workbench.server import handler
from workbench.store import Store, confirm, create_candidate, digest, now


def main():
    shots_dir = os.environ.get("APLIOT_UI_SCREENSHOTS", "").strip()
    shots = Path(shots_dir) if shots_dir else None
    if shots:
        shots.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory() as d, patch.dict(
        os.environ,
        {
            "APLIOT_AGENT_MODE": "local",
            "DEEPSEEK_API_KEY": "sk-smoke-dummy",
            "APLIOT_DISABLE_LARK_PROBE": "1",
            "APLIOT_CEO_LLM_PLAN": "0",
        },
    ):
        s = Store(Path(d))
        with s.tx() as db:
            db.execute("INSERT INTO meta VALUES(?,?)", ("pair:" + digest("desk-code"), now() + 900))
            db.execute("INSERT INTO meta VALUES(?,?)", ("pair:" + digest("mob-code"), now() + 900))
            providers.save_cli_settings(db, s.root, {"agent": "codex", "enabled": True})
            cand_a = create_candidate(
                db,
                {
                    "line": "personal",
                    "title": "调研 transcription 前 5 页 Google 推荐词",
                    "body": "抓取 transcription 前 5 页 Google 推荐词并生成 transcription_google_top5.csv",
                    "flow": "brief",
                    "agent": "codex",
                    "reviewer": "codex",
                },
                external="seed-a",
            )
            confirm(db, [{"id": cand_a, "version": 1}])
            db.execute("UPDATE tasks SET status='running',lease='L-VER',expires=? WHERE id=?", (now() + 300, cand_a))
            artifacts.save_user_artifact(
                db,
                s.root,
                cand_a,
                "transcription_google_top5.csv",
                "排行,域名\n1,rev.com\n2,genome.gov\n3,transcribe.com\n".encode("utf-8"),
            )
            collab.upsert_context_card(db, cand_a, live_summary="已整理前 5 页 45 条排名并写入 transcription_google_top5.csv")

        srv = ThreadingHTTPServer(("127.0.0.1", 0), handler(s))
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{srv.server_port}"

        errors = []
        preview_hits = []
        with sync_playwright() as p:
            br = p.chromium.launch(channel="chrome", headless=True)
            try:
                b = br.new_page(viewport={"width": 1440, "height": 900})
                b.set_default_timeout(8000)
                b.on("pageerror", lambda e: errors.append(f"desktop pageerror: {e}"))
                b.on("console", lambda m: errors.append(f"desktop csp: {m.text}") if "Content Security Policy" in m.text else None)
                b.on("request", lambda req: preview_hits.append(req.url) if "/api/collab/route-preview" in req.url else None)

                b.goto(url + "/#pair=desk-code")
                b.wait_for_function("() => typeof data !== 'undefined' && Boolean(data && Array.isArray(data.tasks))")
                b.evaluate("() => { if (typeof setPage === 'function') setPage('office'); else { page = 'office'; render(); } }")
                b.locator("#officeCanvas").wait_for()
                b.locator("#officeOmniInput").wait_for()

                b.locator("#officeOmniInput").click()
                b.locator("#officeOmniInput").fill("基于刚才的 transcription_google_top5.csv 补充竞品 rev.com 定价对比并写 pricing_compare.md")
                b.wait_for_timeout(500)
                assert b.locator("#officeOmniDock .omni-collab-bar").count() == 0
                assert b.locator("#omniCollabSlot").count() == 0
                assert not preview_hits, f"unexpected route-preview calls: {preview_hits}"

                with b.expect_response(lambda res: res.url.endswith("/api/candidate/run") and res.status == 200) as resp_info:
                    b.locator("#officeOmniSend").click()
                created = resp_info.value.json()
                task_b_id = created["id"]
                assert task_b_id != cand_a and not created.get("merged"), created
                b.wait_for_timeout(350)

                links_count = b.evaluate("() => (data?.collab_links || []).length")
                assert links_count >= 1, f"expected silent backend collab_links >= 1, got {links_count}"

                b.evaluate("(tid) => openOfficeBriefing(tid)", cand_a)
                b.locator("#officeBriefingBubble .cf-artifact-strip").wait_for()
                assert b.locator("#officeBriefingBubble .cf-collab-strip").count() == 0
                assert b.locator('#officeBriefingBubble [data-cmd="synthesizetasks"]').count() == 0
                geom = b.evaluate("""() => {
                  const st = document.querySelector('#officeBriefingBubble .cf-stream')?.getBoundingClientRect();
                  const comp = document.querySelector('#officeBriefingBubble .briefing-composer-card')?.getBoundingClientRect();
                  const strip = document.querySelector('#officeBriefingBubble .cf-artifact-strip')?.getBoundingClientRect();
                  return {
                    leftDiff: st && comp ? Math.abs(st.left - comp.left) : 999,
                    rightDiff: st && comp ? Math.abs(st.right - comp.right) : 999,
                    stripLeftDiff: st && strip ? Math.abs(st.left - strip.left) : 999,
                  };
                }""")
                assert geom["leftDiff"] <= 1.5 and geom["rightDiff"] <= 1.5 and geom["stripLeftDiff"] <= 1.5, geom
                if shots:
                    b.screenshot(path=str(shots / "01-desktop-light-briefing.png"))

                b.evaluate("(tid) => { document.documentElement.setAttribute('data-theme', 'dark'); openSession('task', tid); }", task_b_id)
                b.locator(".session-stream").wait_for()
                b.wait_for_timeout(300)
                detail_links = b.evaluate("() => (sessionTaskDetail?.collab_links || []).length")
                assert detail_links >= 1, f"expected Task B detail.collab_links >= 1, got {detail_links}"
                assert b.locator(".session-stream .cf-collab-strip").count() == 0
                assert b.locator('.session-stream [data-cmd="synthesizetasks"]').count() == 0
                if shots:
                    b.screenshot(path=str(shots / "02-desktop-dark-session.png"))

                m = br.new_page(viewport={"width": 390, "height": 844})
                m.set_default_timeout(8000)
                m.on("pageerror", lambda e: errors.append(f"mobile pageerror: {e}"))
                m.on("console", lambda msg: errors.append(f"mobile csp: {msg.text}") if "Content Security Policy" in msg.text else None)
                m.on("request", lambda req: preview_hits.append(req.url) if "/api/collab/route-preview" in req.url else None)

                m.goto(url + "/#pair=mob-code")
                m.locator(".mc-home-page").wait_for()
                m.evaluate("() => { page = 'mcompose'; render(); }")
                m.locator("#mcComposeInput").wait_for()
                m.locator("#mcComposeInput").click()
                m.locator("#mcComposeInput").fill("基于 transcription_google_top5.csv 继续整理 rev.com 价格")
                m.wait_for_timeout(500)
                assert m.locator(".mc-collab-bar").count() == 0
                assert m.locator("#mcCollabSlot").count() == 0
                assert not preview_hits, f"unexpected mobile route-preview calls: {preview_hits}"
                if shots:
                    m.screenshot(path=str(shots / "03-mobile-390-compose.png"))

                assert not errors, f"runtime errors: {errors}"
                print("verify_silent_collab_ui: PASS", {"silent_links": links_count, "detail_links": detail_links, "geom": geom})
            finally:
                br.close()
        srv.shutdown()


if __name__ == "__main__":
    main()
