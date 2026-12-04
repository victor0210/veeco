"""Playwright E2E + screenshot verification for Antigravity-style per-turn code changes card & read-only Review diff drawer."""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import sync_playwright

from workbench import code_changes, line_context, providers
from workbench.server import handler
from workbench.store import Store, confirm, continue_task, create_candidate, event, now, pack


def _git(cwd: Path, *args: str) -> None:
    proc = subprocess.run(["git", *args], cwd=str(cwd), capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {proc.stderr or proc.stdout}")


def run() -> None:
    out_dir = Path(os.environ.get("VEECO_SHOTS_DIR", "/tmp/veeco-code-changes-shots"))
    out_dir.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        repo = tmp_path / "demo_repo"
        repo.mkdir()
        _git(repo, "init", "-b", "main")
        _git(repo, "config", "user.name", "Veeco Tester")
        _git(repo, "config", "user.email", "tester@veeco.local")
        (repo / "desktop").mkdir()
        (repo / "desktop" / "main.js").write_text(
            "\n".join([f"// line {i}" for i in range(1, 25)]) + "\nconst OLD_MODE = true;\n",
            encoding="utf-8",
        )
        (repo / "desktop" / "notch.html").write_text(
            "<!doctype html>\n<div class='island'>collapsed</div>\n",
            encoding="utf-8",
        )
        _git(repo, "add", ".")
        _git(repo, "commit", "-m", "initial")

        store = Store(tmp_path / "store")
        with patch("workbench.providers._find_cli_binary", side_effect=lambda exe: f"/usr/local/bin/{exe}" if exe in ("codex", "antigravity") else None):
            with store.tx() as db:
                providers.save_cli_settings(db, store.root, {"agent": "codex", "enabled": True})
                providers.update_onboarding_state(db, store.root, {"completed": True, "line": "personal"}, local_desktop=True)
                line_context.save_line_context(db, {"line": "personal", "root_path": str(repo)})

                tid = create_candidate(
                    db,
                    dict(
                        line="personal",
                        title="优化灵动岛展开收起动效",
                        body="优化灵动岛展开收起动画并补齐验证测试",
                        flow="build",
                        agent="codex",
                        reviewer="codex",
                    ),
                )
                confirm(db, [dict(id=tid, version=1)])

                # Round 1 changes (committed)
                b1 = code_changes.capture_before_snapshot(repo)
                (repo / "desktop" / "main.js").write_text(
                    "const FIXED_STAGE = true;\n"
                    + "\n".join([f"// line {i}" for i in range(2, 24)])
                    + "\nconst SMOOTH_SPRING = true;\nconst PAD_X = 28;\n",
                    encoding="utf-8",
                )
                (repo / "desktop" / "notch.html").write_text(
                    "<!doctype html>\n<div class='island is-spring'>fluid morph</div>\n",
                    encoding="utf-8",
                )
                _git(repo, "add", ".")
                _git(repo, "commit", "-m", "feat: smooth notch spring")
                c1 = code_changes.compute_turn_changes(b1)
                assert c1 is not None
                code_changes.save_turn_changes(db, tid, "personal", 1, c1)
                event(db, tid, "turn_user", pack({"round": 1, "prompt": "优化灵动岛展开收起动画", "agent": "codex", "at": now() - 120}))
                event(db, tid, "turn_assistant", pack({"round": 1, "text": "已改成固定透明舞台并加入物理弹簧动画。", "agent": "codex", "at": now() - 60}))
                db.execute("UPDATE tasks SET status='done', updated=? WHERE id=?", (now() - 60, tid))

                # Round 2 changes (uncommitted new test file)
                continue_task(db, tid, {"prompt": "补一份回归测试文件"})
                b2 = code_changes.capture_before_snapshot(repo)
                (repo / "tests").mkdir()
                (repo / "tests" / "test_notch.py").write_text(
                    "def test_spring():\n    assert True\n",
                    encoding="utf-8",
                )
                c2 = code_changes.compute_turn_changes(b2)
                assert c2 is not None
                code_changes.save_turn_changes(db, tid, "personal", 2, c2)
                db.execute("UPDATE tasks SET status='done', updated=? WHERE id=?", (now(), tid))
                db.execute(
                    "INSERT OR REPLACE INTO deliveries(task,body,hash,created) VALUES(?,?,?,?)",
                    (tid, "已补充 `tests/test_notch.py` 回归测试并通过本地校验。", "abc123def456", now()),
                )

            httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler(store, local_desktop=True))
            threading.Thread(target=httpd.serve_forever, daemon=True).start()
            base = f"http://127.0.0.1:{httpd.server_port}"

            try:
                with patch("workbench.server.desktop.owner_browser", return_value=True), sync_playwright() as pw:
                    browser = pw.chromium.launch(headless=True)

                    # --- Desktop Dark + Light ---
                    ctx = browser.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=2)
                    p = ctx.new_page()
                    errs: list[str] = []
                    p.on("pageerror", lambda e: errs.append(str(e)))
                    p.on("console", lambda m: errs.append(m.text) if m.type == "error" and "401" not in m.text else None)

                    p.goto(base)
                    p.locator("#sidebar").wait_for(state="visible")
                    p.evaluate(f"async () => {{ await refresh(true); await openSession('task', {json.dumps(tid)}); }}")
                    p.locator(".session-stream").wait_for(state="visible")
                    p.locator(".cf-chg-card").first.wait_for(state="visible")

                    # Check 2 per-turn change cards rendered (Round 1 in history + Round 2 current)
                    assert p.locator(".cf-chg-card").count() == 2

                    # Dark mode: collapsed cards + alignment check
                    p.evaluate("document.documentElement.dataset.theme = 'dark'")
                    p.wait_for_timeout(100)
                    align = p.evaluate(
                        """() => {
                          const s = document.querySelector('.session-stream')?.getBoundingClientRect();
                          const c = document.querySelector('.session-composer-box')?.getBoundingClientRect();
                          if (!s || !c) return null;
                          return { leftDiff: Math.abs(s.left - c.left), rightDiff: Math.abs(s.right - c.right) };
                        }"""
                    )
                    assert align and align["leftDiff"] <= 1.5 and align["rightDiff"] <= 1.5, align
                    p.screenshot(path=str(out_dir / "01-desktop-dark-collapsed-card.png"))

                    # Expand Round 1 card inline -> verify 2 files listed with stats
                    r1_card = p.locator(f'.cf-chg-card[data-chg-round="1"]')
                    r1_card.locator(".cf-chg-summary").click()
                    r1_card.locator(".cf-chg-list").wait_for(state="visible")
                    assert r1_card.locator(".cf-chg-file").count() == 2
                    p.screenshot(path=str(out_dir / "02-desktop-dark-inline-expanded.png"))

                    # Click Review on Round 1 -> opens right-hand #ctxPaneReview with unified diff!
                    r1_card.locator(".cf-chg-review-btn").click()
                    p.locator("#ctxPaneReview .ctx-rev-file").first.wait_for(state="visible")
                    assert p.locator("#ctxPaneReview .ctx-rev-file").count() == 2
                    assert p.locator("#ctxPaneReview .ctx-rev-ln.is-add").count() >= 2
                    assert p.locator("#ctxPaneReview .ctx-rev-ln.is-del").count() >= 1
                    assert p.locator("#ctxPaneReview .ctx-rev-gap").count() >= 1
                    p.screenshot(path=str(out_dir / "03-desktop-dark-review-drawer.png"))

                    # Switch to "全部" round pill -> shows all 3 files across both rounds
                    p.locator('#ctxPaneReview .ctx-rev-round-pill[data-round="all"]').click()
                    p.wait_for_timeout(150)
                    assert p.locator("#ctxPaneReview .ctx-rev-file").count() == 3

                    # Light mode check with Review drawer open
                    p.evaluate("document.documentElement.dataset.theme = 'light'")
                    p.wait_for_timeout(100)
                    p.screenshot(path=str(out_dir / "04-desktop-light-review-drawer.png"))

                    # Click "查看完整文件" on main.js -> switches to #ctxPaneFile workspace preview!
                    p.locator('#ctxPaneReview .ctx-rev-file[data-rev-file-path="desktop/main.js"] [data-cmd="ctxpreviewwsfile"]').click()
                    p.locator("#ctxPaneFile").wait_for(state="visible")
                    p.wait_for_timeout(180)
                    assert "SMOOTH_SPRING" in p.locator("#ctxPaneFile").inner_text()

                    # Zero bare visible <select>
                    bare_selects = p.evaluate(
                        """() => Array.from(document.querySelectorAll('select')).filter(s => {
                          if (s.closest('.select-pill.is-custom-picker')) return false;
                          const st = getComputedStyle(s);
                          if (st.display === 'none' || st.visibility === 'hidden') return false;
                          const r = s.getBoundingClientRect();
                          return r.width > 2 && r.height > 2;
                        }).length"""
                    )
                    assert bare_selects == 0, bare_selects
                    assert not errs, errs
                    ctx.close()

                    # --- Mobile 390x844 ---
                    mctx = browser.new_context(
                        viewport={"width": 390, "height": 844},
                        device_scale_factor=2,
                        is_mobile=True,
                        has_touch=True,
                    )
                    mp = mctx.new_page()
                    merrs: list[str] = []
                    mp.on("pageerror", lambda e: merrs.append(str(e)))
                    mp.goto(base)
                    mp.wait_for_load_state("networkidle")
                    mp.evaluate(f"async () => {{ await refresh(true); await openSession('task', {json.dumps(tid)}); }}")
                    mp.locator(".cf-chg-card").first.wait_for(state="visible")
                    assert mp.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
                    mp.locator('.cf-chg-card[data-chg-round="1"] .cf-chg-summary').click()
                    mp.locator('.cf-chg-card[data-chg-round="1"] .cf-chg-list').wait_for(state="visible")
                    assert mp.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
                    mp.screenshot(path=str(out_dir / "05-mobile-expanded-card.png"))

                    mp.locator('.cf-chg-card[data-chg-round="1"] .cf-chg-review-btn').click()
                    mp.locator("dialog#modal.rev-modal .ctx-rev-file").first.wait_for(state="visible")
                    assert mp.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
                    mp.screenshot(path=str(out_dir / "06-mobile-review-modal.png"))
                    assert not merrs, merrs
                    mctx.close()

                    browser.close()
            finally:
                httpd.shutdown()
                httpd.server_close()

    print("ALL_CODE_CHANGES_UI_CHECKS_PASSED")


if __name__ == "__main__":
    run()
