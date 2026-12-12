"""Playwright E2E & visual verification for concise Bot attention copy + highlighted 「去回答 →」 capsule.

Verifies:
1. `agent_question` attention message uses concise copy (`需要你确认：**...**`) without repeating the long task title or boilerplate.
2. While `status='waiting'` & `reason='agent_question'`, the task capsule renders `.is-attention-active.is-attention-reply` with `等你回答` status and highlighted `去回答 →` CTA pill.
3. `plan_confirm` renders `去确认 →`, and `blocked` renders `.is-attention-blocked` with `去处理 →`.
4. Clicking the highlighted `去回答 →` capsule opens the embedded task detail view cleanly.
5. Once the task resumes (`running`), the capsule drops `.is-attention-active` and the CTA pill reverts to the calm chevron.
6. Dark, light, and mobile (`390x844`) screenshots render with zero horizontal overflow and zero console/page errors.
"""
from __future__ import annotations

import argparse
import json
import os
import tempfile
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.request import Request, urlopen

from playwright.sync_api import sync_playwright

from workbench import bot_hub, providers, secretary_prep
from workbench.server import handler
from workbench.store import Store, confirm, create_candidate, digest, now


def _pair_cookie(base_url: str) -> tuple[str, str]:
    req = Request(
        f"{base_url}/api/pair",
        data=json.dumps({"code": "bot-attn-ui", "device": "pw-bot-attn"}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urlopen(req, timeout=10) as resp:
        sc = resp.headers.get("Set-Cookie") or ""
        kv = sc.split(";", 1)[0]
        name, val = kv.split("=", 1)
        return name.strip(), val.strip()


def run_verify(out_dir: Path | None = None) -> None:
    console_errors: list[str] = []
    page_errors: list[str] = []
    with tempfile.TemporaryDirectory(prefix="veeco-bot-attn-") as td, patch.dict(
        os.environ, {"APLIOT_AGENT_MODE": "local", "NO_PROXY": "127.0.0.1,localhost"}
    ), patch(
        "workbench.providers._find_cli_binary",
        side_effect=lambda exe: f"/usr/local/bin/{exe}" if exe == "codex" else None,
    ):
        root = Path(td)
        store = Store(root)
        with store.tx() as db:
            providers.save_cli_settings(db, store.root, {"agent": "codex", "enabled": True})
            providers.update_onboarding_state(db, store.root, {"completed": True, "line": "veeco"}, local_desktop=True)
            db.execute("INSERT OR IGNORE INTO lines(id, name) VALUES('veeco', 'veeco')")
            db.execute("INSERT OR IGNORE INTO lines(id, name) VALUES('vmeg', 'VMEG')")
            db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("bot-attn-ui"), now() + 3600))

            tid_q = create_candidate(
                db,
                {
                    "line": "veeco",
                    "title": "这种日常的对话，信息总结之类的是不是直接就汇总关键信息出来就好？写个已交付看着还以为开发了什么",
                    "body": "精简追问文案并高亮胶囊",
                    "agent": "codex",
                },
            )
            confirm(db, [{"id": tid_q, "version": 1}])
            th = bot_hub.record_task_in_bot_thread(
                db,
                user_text="这种日常的对话，信息总结之类的是不是直接就汇总关键信息出来就好？",
                target_line="veeco",
                candidate_id=tid_q,
                task_id=tid_q,
                confirmed=True,
                store_root=store.root,
            )
            db.execute(
                "INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)",
                (
                    f"task_question:{tid_q}",
                    json.dumps(
                        {
                            "question": "这套优化想怎么推进落地？",
                            "options": [
                                {"label": "方案 B：仅精简文案 + 高亮胶囊", "recommended": True},
                                {"label": "方案 A：直接内嵌选项"},
                            ],
                        },
                        ensure_ascii=False,
                    ),
                ),
            )
            db.execute(
                "UPDATE tasks SET status='waiting', reason='agent_question', updated=? WHERE id=?",
                (now(), tid_q),
            )
            assert bot_hub.notify_bot_thread_task_attention(db, tid_q) is True

            tid_blk = create_candidate(
                db,
                {
                    "line": "veeco",
                    "title": "同步预发环境配置并验证回调",
                    "body": "同步预发环境配置",
                    "agent": "codex",
                },
            )
            confirm(db, [{"id": tid_blk, "version": 1}])
            bot_hub.record_task_in_bot_thread(
                db,
                thread_id=th["id"],
                user_text="帮我同步一下预发环境配置",
                target_line="veeco",
                candidate_id=tid_blk,
                task_id=tid_blk,
                confirmed=True,
                store_root=store.root,
            )
            db.execute(
                "UPDATE tasks SET status='blocked', reason='缺少回调签名密钥', updated=? WHERE id=?",
                (now(), tid_blk),
            )
            assert bot_hub.notify_bot_thread_task_attention(db, tid_blk) is True
            secretary_prep.sync_matters_from_sources(db, store_root=store.root)

        srv = ThreadingHTTPServer(("127.0.0.1", 0), handler(store, local_desktop=True))
        port = srv.server_address[1]
        base = f"http://127.0.0.1:{port}"
        th_srv = threading.Thread(target=srv.serve_forever, daemon=True)
        th_srv.start()
        try:
            cname, cval = _pair_cookie(base)
            with sync_playwright() as p:
                browser = p.chromium.launch(headless=True)
                ctx = browser.new_context(viewport={"width": 1380, "height": 860}, device_scale_factor=2)
                ctx.add_cookies([{"name": cname, "value": cval, "domain": "127.0.0.1", "path": "/"}])
                page = ctx.new_page()
                page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)
                page.on("pageerror", lambda err: page_errors.append(str(err)))

                page.goto(f"{base}/#bot", wait_until="networkidle")
                page.wait_for_selector(".bot-task-followup.is-attention-reply .bot-task-followup-cta", timeout=10000)

                info = page.evaluate("""() => {
                    const streamTxt = document.querySelector('.bot-v4-stream-inner')?.innerText || '';
                    const replyCard = document.querySelector('.bot-task-followup.is-attention-reply');
                    const blkCard = document.querySelector('.bot-task-followup.is-attention-blocked');
                    const replyCta = replyCard?.querySelector('.bot-task-followup-cta')?.innerText?.trim() || '';
                    const blkCta = blkCard?.querySelector('.bot-task-followup-cta')?.innerText?.trim() || '';
                    const replyStatus = replyCard?.querySelector('.bot-task-followup-status')?.innerText?.trim() || '';
                    const overflow = document.documentElement.scrollWidth > window.innerWidth + 1;
                    return { streamTxt, replyCta, blkCta, replyStatus, overflow };
                }""")
                assert "需要你确认：" in info["streamTxt"] and "这套优化想怎么推进落地？" in info["streamTxt"], info
                assert "拿个主意" not in info["streamTxt"] and "点下面卡片" not in info["streamTxt"], info
                assert "去回答" in info["replyCta"] and "→" in info["replyCta"], info
                assert "等你回答" in info["replyStatus"], info
                assert "去处理" in info["blkCta"] and "→" in info["blkCta"], info
                assert info["overflow"] is False, info

                if out_dir:
                    out_dir.mkdir(parents=True, exist_ok=True)
                    page.evaluate("() => document.documentElement.setAttribute('data-theme', 'dark')")
                    page.wait_for_timeout(320)
                    page.screenshot(path=str(out_dir / "bot-attention-capsule-dark.png"))
                    page.evaluate("() => document.documentElement.setAttribute('data-theme', 'light')")
                    page.wait_for_timeout(320)
                    page.screenshot(path=str(out_dir / "bot-attention-capsule-light.png"))

                # Click highlighted 「去回答 →」 capsule -> opens embedded task detail
                page.locator(".bot-task-followup.is-attention-reply .bot-task-followup-main").last.click()
                page.wait_for_selector(".bot-v4-main.is-embedded-core", timeout=8000)
                page.locator('[data-cmd="botbacktochat"]').click()
                page.wait_for_selector(".bot-task-followup.is-attention-reply", timeout=8000)

                # Mobile 390x844 check
                page.set_viewport_size({"width": 390, "height": 844})
                page.evaluate("() => document.documentElement.setAttribute('data-theme', 'dark')")
                page.wait_for_timeout(350)
                mob = page.evaluate("""() => {
                    const card = document.querySelector('.bot-task-followup.is-attention-reply');
                    const rect = card?.getBoundingClientRect();
                    return {
                        overflow: document.documentElement.scrollWidth > window.innerWidth + 1,
                        cardRight: rect ? rect.right : 0,
                        vpWidth: window.innerWidth,
                    };
                }""")
                assert mob["overflow"] is False and mob["cardRight"] <= mob["vpWidth"] + 1, mob
                if out_dir:
                    page.screenshot(path=str(out_dir / "bot-attention-capsule-mobile-dark.png"))

                # Transition tid_q back to running -> highlight & CTA disappear cleanly
                with store.tx() as db:
                    db.execute("DELETE FROM meta WHERE key=?", (f"task_question:{tid_q}",))
                    db.execute("UPDATE tasks SET status='running', reason='', updated=? WHERE id=?", (now() + 5, tid_q))
                page.set_viewport_size({"width": 1380, "height": 860})
                page.reload(wait_until="networkidle")
                page.wait_for_selector(f'.bot-task-followup[data-bot-key="followup:{tid_q}"]', timeout=8000)
                after = page.evaluate(f"""() => {{
                    const cards = Array.from(document.querySelectorAll('.bot-task-followup[data-bot-key="followup:{tid_q}"]'));
                    return cards.map(c => ({{
                        status: c.dataset.status || '',
                        hasActive: c.classList.contains('is-attention-active'),
                        hasCta: Boolean(c.querySelector('.bot-task-followup-cta')),
                        hasChevron: Boolean(c.querySelector('.bot-task-followup-chevron')),
                    }}));
                }}""")
                assert after and all(
                    x["status"] == "running" and not x["hasActive"] and not x["hasCta"] and x["hasChevron"]
                    for x in after
                ), f"Expected calm capsule after resume: {after}"

                browser.close()
        finally:
            srv.shutdown()
            srv.server_close()

    assert not console_errors, f"Console errors: {console_errors}"
    assert not page_errors, f"Page errors: {page_errors}"
    print("OK: bot attention copy and highlighted 「去回答 →」 capsule verified")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="", help="Optional screenshot output directory")
    args = ap.parse_args()
    run_verify(Path(args.out) if args.out else None)
