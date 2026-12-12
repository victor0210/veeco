"""Playwright E2E & visual verification for per-session composer draft & attachment persistence."""
from __future__ import annotations

import base64
import os
import sys
import tempfile
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from playwright.sync_api import sync_playwright

from workbench import agent_core, providers
from workbench.server import handler
from workbench.store import Store, confirm, create_candidate, digest, now, pack

# 1x1 solid indigo PNG (valid binary for real /api/office/upload round-trip)
TINY_PNG_B64 = (
    "iVBORw0KGgoAAAANSUhEUgAAAAgAAAAICAIAAABLbSncAAAADklEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
)


def _write_png(path: Path) -> Path:
    path.write_bytes(base64.b64decode(TINY_PNG_B64))
    return path


def _assert_composer_alignment(page) -> None:
    diff = page.evaluate(
        """() => {
          const stream = document.querySelector('.session-stream');
          const box = document.querySelector('.session-composer-box');
          if (!stream || !box) return null;
          const sr = stream.getBoundingClientRect();
          const br = box.getBoundingClientRect();
          return {
            leftDiff: Math.abs(sr.left - br.left),
            rightDiff: Math.abs(sr.right - br.right),
            overflowX: document.documentElement.scrollWidth > window.innerWidth + 2,
          };
        }"""
    )
    assert diff is not None, "Missing .session-stream or .session-composer-box"
    assert diff["leftDiff"] <= 1.5 and diff["rightDiff"] <= 1.5, f"Alignment drift: {diff}"
    assert not diff["overflowX"], f"Horizontal overflow detected: {diff}"


def run() -> None:
    out_dir = Path(os.environ.get("VEECO_COMPOSER_DRAFT_SHOTS", "/tmp/veeco-composer-draft-shots"))
    out_dir.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory() as tmp, patch.dict(
        os.environ,
        {
            "APLIOT_DISABLE_LARK_PROBE": "1",
            "APLIOT_DISABLE_REMOTE_ACCESS": "1",
            "APLIOT_DISABLE_UPDATE_CHECK": "1",
            "APLIOT_BROWSER_POOL_DIR": os.path.join(tmp, "browser-pool"),
        },
    ):
        tmp_path = Path(tmp)
        img_a = _write_png(tmp_path / "shot-task-a.png")
        img_b = _write_png(tmp_path / "shot-task-b.png")
        img_th = _write_png(tmp_path / "shot-thread.png")
        img_new = _write_png(tmp_path / "shot-newchat.png")

        store = Store(tmp_path)
        with patch("workbench.providers._find_cli_binary", side_effect=lambda exe: f"/usr/local/bin/{exe}" if exe == "codex" else None):
            with store.tx() as db:
                providers.save_cli_settings(db, store.root, {"agent": "codex", "enabled": True})
                providers.update_onboarding_state(db, store.root, {"completed": True, "line": "personal"}, local_desktop=True)
                db.execute("INSERT OR IGNORE INTO lines(id, name) VALUES('personal', 'veeco')")
                db.execute("INSERT OR IGNORE INTO lines(id, name) VALUES('proj-b', 'vmeg-core')")

                ts0 = now() - 600
                # 1. Running task A in project 'personal'
                running_tid = create_candidate(
                    db,
                    dict(
                        line="personal",
                        title="关于 veeco team 的逻辑优化",
                        body="梳理 bot 调度与 team 权限模型",
                        flow="quick",
                        agent="codex",
                        reviewer="codex",
                    ),
                )
                confirm(db, [dict(id=running_tid, version=1)])
                db.execute("UPDATE tasks SET status='running', updated=? WHERE id=?", (ts0 + 60, running_tid))
                db.execute(
                    "INSERT INTO events(task,kind,body,created) VALUES(?,?,?,?)",
                    (running_tid, "turn_user", pack({"round": 1, "prompt": "帮我梳理这版迭代后的模块架构", "at": ts0 + 20}), ts0 + 20),
                )

                # 2. Done task B in DIFFERENT project 'proj-b' (tests cross-org switch + resetOfficeDraftOnOrgSwitch)
                done_tid = create_candidate(
                    db,
                    dict(
                        line="proj-b",
                        title="live translation 页面核对",
                        body="核对实时翻译页面口径",
                        flow="quick",
                        agent="codex",
                        reviewer="codex",
                    ),
                )
                confirm(db, [dict(id=done_tid, version=1)])
                db.execute("UPDATE tasks SET status='done', updated=? WHERE id=?", (ts0 + 120, done_tid))
                db.execute(
                    "INSERT INTO events(task,kind,body,created) VALUES(?,?,?,?)",
                    (done_tid, "turn_user", pack({"round": 1, "prompt": "核对实时翻译页面口径", "at": ts0 + 80}), ts0 + 80),
                )
                db.execute(
                    "INSERT INTO events(task,kind,body,created) VALUES(?,?,?,?)",
                    (done_tid, "turn_assistant", pack({"round": 1, "text": "已完成口径核对。", "at": ts0 + 120}), ts0 + 120),
                )
                db.execute(
                    "INSERT OR REPLACE INTO deliveries(task,body,hash,created) VALUES(?,?,?,?)",
                    (done_tid, "已完成口径核对。", "h_done_b", ts0 + 120),
                )

                # 3. Existing Agent Thread
                thread_obj = agent_core.create_thread(db, line="personal", title="架构讨论会话", store_root=store.root)
                thread_id = thread_obj["id"]

                db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("draft-persist-code"), now() + 900))

            srv = ThreadingHTTPServer(("127.0.0.1", 0), handler(store, local_desktop=True))
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            base_url = f"http://127.0.0.1:{srv.server_port}"

            try:
                with patch("workbench.server.desktop.owner_browser", return_value=True), patch(
                    "workbench.server.wake_workers", return_value=None
                ), sync_playwright() as p:
                    browser = p.chromium.launch(headless=True)
                    ctx = browser.new_context(viewport={"width": 1440, "height": 900}, color_scheme="dark", device_scale_factor=2)
                    page = ctx.new_page()
                    console_errors: list[str] = []
                    page.on("pageerror", lambda err: console_errors.append(f"pageerror: {err}"))
                    page.on(
                        "console",
                        lambda msg: console_errors.append(msg.text)
                        if msg.type == "error" and "status of 401" not in msg.text
                        else None,
                    )

                    page.goto(base_url + "/#pair=draft-persist-code", wait_until="domcontentloaded")
                    page.wait_for_selector("#sidebar:not([hidden])", timeout=10000)
                    page.wait_for_function("() => typeof openSession === 'function' && Boolean(data)", timeout=10000)

                    # 1) Open Running Task A, type multi-line text, upload image, add folder context chip
                    page.evaluate("async (tid) => { await openSession('task', tid); }", running_tid)
                    page.wait_for_selector("#officeComposerInput")
                    draft_a = "帮我评估下这版迭代：\n1. 基础 agent 任务核心\n2. bot 总管调度\n3. team 上下文管理"
                    page.fill("#officeComposerInput", draft_a)
                    page.set_input_files("#sessionSupplementFile", str(img_a))
                    page.wait_for_selector('#officeComposerForm [data-composer-att-strip="supplement"] .composer-att-item img')
                    page.evaluate(
                        """(tid) => {
                          attachFolderItemsToComposer('supplement', [{ path: '/tmp/demo-docs', name: 'demo-docs' }], { taskId: tid });
                        }""",
                        running_tid,
                    )
                    page.wait_for_selector('#officeComposerForm .composer-folder-card')

                    # Capture dark mode screenshot of Running Task A before switching
                    _assert_composer_alignment(page)

                    # 2) Switch to Done Task B (in another project!) and attach a DIFFERENT image + text
                    page.evaluate("async (tid) => { await openSession('task', tid); }", done_tid)
                    page.wait_for_selector("#sessionFollowupInput")
                    assert page.locator('#sessionFollowupForm .composer-att-item').count() == 0, "Task A image leaked into Task B"
                    assert page.input_value("#sessionFollowupInput") == "", "Task A text leaked into Task B"
                    draft_b = "Task B 的追问草稿内容"
                    page.fill("#sessionFollowupInput", draft_b)
                    page.set_input_files("#sessionFollowupFile", str(img_b))
                    page.wait_for_selector('#sessionFollowupForm [data-composer-att-strip="followup"] .composer-att-item img')

                    # 3) Switch to Agent Thread, attach image + text
                    page.evaluate("async (thId) => { await command('thread', thId); }", thread_id)
                    page.wait_for_selector("#agentInput")
                    draft_th = "Thread 里的草稿文字"
                    page.fill("#agentInput", draft_th)
                    page.set_input_files("#agentImageFile", str(img_th))
                    page.wait_for_selector('#agentForm [data-composer-att-strip="agent"] .composer-att-item img')

                    # 4) Switch to Veeco Bot, verify global draft does NOT leak into a matter scope
                    page.evaluate("async () => { await command('page', 'bot'); }")
                    page.wait_for_selector("#agentInput")
                    page.fill("#agentInput", "Bot 全局草稿")
                    matter_val = page.evaluate(
                        """() => {
                          saveAgentScopeDraft('bot:global', 'Bot 全局草稿');
                          if (typeof botState !== 'undefined') botState.draftInput = 'Bot 全局草稿';
                          const html = renderStandardAgentComposerHtml({ isBot: true, matterId: 'matter-xyz', variant: 'pill' });
                          const div = document.createElement('div');
                          div.innerHTML = html;
                          return div.querySelector('#agentInput')?.value || '';
                        }"""
                    )
                    assert matter_val == "", f"bot:global draft leaked into bot:matter scope: {matter_val!r}"

                    # 5) Switch to New Chat (personal), attach image + text, then change project dropdown to proj-b
                    page.evaluate("async () => { await command('newthread', 'direct'); }")
                    page.wait_for_selector("#agentInput")
                    draft_new = "新会话草稿与图片一起切项目"
                    page.fill("#agentInput", draft_new)
                    page.set_input_files("#agentImageFile", str(img_new))
                    page.wait_for_selector('#agentForm [data-composer-att-strip="agent"] .composer-att-item img')
                    page.evaluate(
                        """() => {
                          const sel = document.getElementById('agentLine');
                          if (sel) {
                            sel.value = 'proj-b';
                            sel.dispatchEvent(new Event('change', { bubbles: true }));
                          }
                        }"""
                    )
                    page.wait_for_function("() => document.querySelector('#agentInput')?.dataset?.draftScope === 'draft:proj-b'")
                    assert page.input_value("#agentInput") == draft_new, "New chat text lost when switching #agentLine"
                    assert page.locator('#agentForm [data-composer-att-strip="agent"] .composer-att-item img').count() == 1, (
                        "New chat image lost when switching #agentLine"
                    )

                    # 6) Bounce through Goals & Office pages, then come BACK to Running Task A
                    page.evaluate("async () => { await command('page', 'goals'); }")
                    page.wait_for_timeout(100)
                    page.evaluate("async () => { await command('page', 'office'); }")
                    page.wait_for_timeout(100)
                    page.evaluate("async (tid) => { await openSession('task', tid); }", running_tid)
                    page.wait_for_selector("#officeComposerInput")

                    assert page.input_value("#officeComposerInput") == draft_a, (
                        f"Task A text lost after switching around: {page.input_value('#officeComposerInput')!r}"
                    )
                    assert page.locator('#officeComposerForm [data-composer-att-strip="supplement"] .composer-att-item img').count() == 1, (
                        "Task A image lost after switching around"
                    )
                    assert page.locator('#officeComposerForm .composer-folder-card').count() == 1, (
                        "Task A folder chip lost after switching around"
                    )
                    _assert_composer_alignment(page)
                    page.screenshot(path=str(out_dir / "task-a-restored-dark.png"))

                    # 7) Verify Done Task B and Agent Thread still have their exact drafts & images
                    page.evaluate("async (tid) => { await openSession('task', tid); }", done_tid)
                    page.wait_for_selector("#sessionFollowupInput")
                    assert page.input_value("#sessionFollowupInput") == draft_b, "Task B text lost"
                    assert page.locator('#sessionFollowupForm [data-composer-att-strip="followup"] .composer-att-item img').count() == 1, (
                        "Task B image lost"
                    )

                    page.evaluate("async (thId) => { await command('thread', thId); }", thread_id)
                    page.wait_for_selector("#agentInput")
                    assert page.input_value("#agentInput") == draft_th, "Thread text lost"
                    assert page.locator('#agentForm [data-composer-att-strip="agent"] .composer-att-item img').count() == 1, (
                        "Thread image lost"
                    )

                    # 8) Full page reload -> verify localStorage rehydration for Task A, Task B, Thread, and New Chat
                    page.reload(wait_until="domcontentloaded")
                    page.wait_for_selector("#sidebar:not([hidden])", timeout=10000)
                    page.wait_for_function("() => typeof openSession === 'function' && Boolean(data)", timeout=10000)

                    page.evaluate("async (tid) => { await openSession('task', tid); }", running_tid)
                    page.wait_for_selector("#officeComposerInput")
                    assert page.input_value("#officeComposerInput") == draft_a, "Task A text lost after reload"
                    assert page.locator('#officeComposerForm [data-composer-att-strip="supplement"] .composer-att-item img').count() == 1, (
                        "Task A image lost after reload"
                    )
                    assert page.locator('#officeComposerForm .composer-folder-card').count() == 1, (
                        "Task A folder chip lost after reload"
                    )

                    # Light mode capture on Task A
                    page.evaluate("() => { document.documentElement.dataset.theme = 'light'; }")
                    page.wait_for_timeout(80)
                    _assert_composer_alignment(page)
                    page.screenshot(path=str(out_dir / "task-a-restored-light.png"))
                    page.evaluate("() => { document.documentElement.dataset.theme = 'dark'; }")

                    # 9) Running -> Done transition on Task A preserves both text and attachments
                    with store.tx() as db:
                        db.execute("UPDATE tasks SET status='done', revision=revision+1, updated=? WHERE id=?", (now(), running_tid))
                        db.execute(
                            "INSERT OR REPLACE INTO deliveries(task,body,hash,created) VALUES(?,?,?,?)",
                            (running_tid, "架构评估已完成。", "h_done_a", now()),
                        )
                    page.evaluate("async () => { await refresh(false, true); }")
                    page.wait_for_selector("#sessionFollowupInput")
                    assert page.input_value("#sessionFollowupInput") == draft_a, "Task A text lost on running->done transition"
                    assert page.locator('#sessionFollowupForm [data-composer-att-strip="followup"] .composer-att-item img').count() == 1, (
                        "Task A image lost on running->done transition"
                    )
                    assert page.locator('#sessionFollowupForm .composer-folder-card').count() == 1, (
                        "Task A folder chip lost on running->done transition"
                    )

                    # 10) Removing Task B image does NOT affect Task A
                    page.evaluate("async (tid) => { await openSession('task', tid); }", done_tid)
                    page.wait_for_selector('#sessionFollowupForm .composer-att-rm')
                    page.click('#sessionFollowupForm .composer-att-rm')
                    page.wait_for_function("() => document.querySelectorAll('#sessionFollowupForm .composer-att-item').length === 0")

                    page.evaluate("async (tid) => { await openSession('task', tid); }", running_tid)
                    page.wait_for_selector("#sessionFollowupInput")
                    assert page.locator('#sessionFollowupForm .composer-att-item img').count() == 1, (
                        "Removing Task B image affected Task A"
                    )

                    # 11) Mobile 390x844 visual check on restored Task A
                    page.set_viewport_size({"width": 390, "height": 844})
                    page.wait_for_timeout(150)
                    mob_overflow = page.evaluate("() => document.documentElement.scrollWidth > window.innerWidth + 2")
                    assert not mob_overflow, "Mobile 390x844 horizontal overflow detected"
                    page.screenshot(path=str(out_dir / "task-a-restored-mobile.png"))

                    assert not console_errors, f"Console/Page errors: {console_errors}"
                    browser.close()
            finally:
                srv.shutdown()

    print(f"OK: composer draft & attachment persistence verified; screenshots -> {out_dir}")


if __name__ == "__main__":
    run()
