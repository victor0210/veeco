"""Playwright E2E & visual verification for Codex-style folder paste/drop cards across Veeco composers."""
from __future__ import annotations

from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
import tempfile
import threading
from unittest.mock import patch

from playwright.sync_api import sync_playwright

from workbench.server import handler
from workbench.store import Store, digest, now, uid


def _assert_zero_raw_selects(page, label: str) -> None:
    bad = page.evaluate("""() => {
      return Array.from(document.querySelectorAll('select')).filter(el => {
        if (el.classList.contains('sr-only') || el.closest('.ap-picker')) return false;
        const cs = getComputedStyle(el);
        const r = el.getBoundingClientRect();
        return cs.display !== 'none' && cs.visibility !== 'hidden' && r.width > 4 && r.height > 4;
      }).map(el => el.id || el.name || el.outerHTML.slice(0, 80));
    }""")
    assert not bad, f"[{label}] found visible raw <select>: {bad}"


def main() -> None:
    out_dir = Path(os.environ.get("APLIOT_UI_SCREENSHOTS", "/tmp/veeco-folder-paste-review"))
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
    ), sync_playwright() as p:
        sample_dir = Path(tmp) / "gpt-sample"
        drop_dir = Path(tmp) / "design-kit"
        sample_dir.mkdir()
        drop_dir.mkdir()
        (sample_dir / "README.md").write_text("# Sample\n", encoding="utf-8")

        st = Store(tmp)
        tok = uid()
        with st.tx() as db:
            db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES('onboarding:state',?)", (json.dumps({"completed": True, "dismissed": True, "step": 2}),))
            db.execute("INSERT INTO sessions(token,until,id,name) VALUES(?,?,?,?)", (digest(tok), now() + 3600, uid(), "desktop-e2e"))

        fake_clip = [{
            "raw": str(sample_dir),
            "path": str(sample_dir.resolve()),
            "name": "gpt-sample",
            "exists": True,
            "is_dir": True,
            "is_file": False,
            "size": 0,
        }]

        srv = ThreadingHTTPServer(("127.0.0.1", 0), handler(st, secure=False, local_desktop=True))
        port = srv.server_address[1]
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()

        console_errors: list[str] = []
        page_errors: list[str] = []
        upload_calls: list[str] = []

        try:
            with patch("workbench.uploads.read_local_clipboard_paths", return_value=fake_clip):
                browser = p.chromium.launch(headless=True)
                ctx = browser.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=2)
                ctx.add_cookies([{"name": "apliot", "value": tok, "url": f"http://127.0.0.1:{port}"}])
                page = ctx.new_page()
                page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
                page.on("pageerror", lambda e: page_errors.append(str(e)))
                page.on("request", lambda r: upload_calls.append(r.url) if "/api/office/upload" in r.url else None)

                page.goto(f"http://127.0.0.1:{port}/", wait_until="networkidle")
                page.wait_for_selector("#agentInput", timeout=10000)
                _assert_zero_raw_selects(page, "light-agent-init")

                # 1. Paste real local folder path into #agentInput while preserving typed draft
                page.fill("#agentInput", "帮我看下这个目录结构")
                page.evaluate("""(folderPath) => {
                  const el = document.getElementById('agentInput');
                  el.focus();
                  const dt = new DataTransfer();
                  dt.setData('text/plain', folderPath);
                  const ev = new ClipboardEvent('paste', { clipboardData: dt, bubbles: true, cancelable: true });
                  el.dispatchEvent(ev);
                }""", str(sample_dir))
                page.wait_for_selector("#agentForm .composer-folder-card", timeout=5000)

                card_info = page.evaluate("""() => {
                  const c = document.querySelector('#agentForm .composer-folder-card');
                  const ta = document.getElementById('agentInput');
                  return {
                    name: c?.querySelector('.composer-folder-name')?.textContent?.trim(),
                    sub: c?.querySelector('.composer-folder-sub')?.textContent?.trim(),
                    path: c?.dataset?.folderPath || '',
                    height: Math.round(c?.getBoundingClientRect()?.height || 0),
                    textareaVal: ta?.value || '',
                  };
                }""")
                assert card_info["name"] == "gpt-sample", f"Unexpected folder card name: {card_info}"
                assert card_info["sub"] == "文件夹", f"Unexpected folder card sub: {card_info}"
                assert card_info["path"] == str(sample_dir.resolve()), f"Unexpected path: {card_info}"
                assert card_info["textareaVal"] == "帮我看下这个目录结构", f"Draft clobbered: {card_info}"
                assert 48 <= card_info["height"] <= 58, f"Unexpected card height: {card_info}"

                # 2. Paste a non-existent path -> lossless fallback inserts plain text
                page.evaluate("""() => {
                  const el = document.getElementById('agentInput');
                  el.focus();
                  el.setSelectionRange(el.value.length, el.value.length);
                  const dt = new DataTransfer();
                  dt.setData('text/plain', '/tmp/definitely-missing-folder-99999');
                  el.dispatchEvent(new ClipboardEvent('paste', { clipboardData: dt, bubbles: true, cancelable: true }));
                }""")
                page.wait_for_timeout(300)
                val_after_missing = page.input_value("#agentInput")
                assert "/tmp/definitely-missing-folder-99999" in val_after_missing, f"Missing path text lost: {val_after_missing}"
                page.fill("#agentInput", "帮我看下这个目录结构")

                # Screenshot light mode composer with Codex-style folder card
                page.locator("#agentForm").screenshot(path=str(out_dir / "folder_light_composer.png"))

                # 3. Remove card via × button
                page.click("#agentForm .composer-folder-rm")
                page.wait_for_timeout(150)
                assert page.locator("#agentForm .composer-folder-card").count() == 0, "Folder card not removed"

                # 4. Simulate Finder Cmd+C folder paste (text/plain='gpt-sample' + bogus Finder folder icon image/png)
                page.evaluate("""() => {
                  const el = document.getElementById('agentInput');
                  el.focus();
                  const dt = new DataTransfer();
                  dt.setData('text/plain', 'gpt-sample');
                  // Minimal 1x1 PNG representing Finder's folder icon
                  const png = new Uint8Array([137,80,78,71,13,10,26,10,0,0,0,13,73,72,68,82,0,0,0,1,0,0,0,1,8,2,0,0,0,144,119,83,222,0,0,0,12,73,68,65,84,8,215,99,248,207,192,0,0,3,1,1,0,24,221,141,176,0,0,0,0,73,69,78,68,174,66,96,130]);
                  dt.items.add(new File([png], 'gpt-sample.png', { type: 'image/png' }));
                  el.dispatchEvent(new ClipboardEvent('paste', { clipboardData: dt, bubbles: true, cancelable: true }));
                }""")
                page.wait_for_selector("#agentForm .composer-folder-card", timeout=5000)
                page.wait_for_timeout(200)
                assert not upload_calls, f"Bogus Finder folder icon PNG was uploaded! {upload_calls}"

                # 5. Simulate Drag & Drop of second folder via file:// URI
                page.evaluate("""(uri) => {
                  const form = document.getElementById('agentForm');
                  const dt = new DataTransfer();
                  dt.setData('text/uri-list', uri);
                  form.dispatchEvent(new DragEvent('drop', { dataTransfer: dt, bubbles: true, cancelable: true }));
                }""", drop_dir.as_uri())
                page.wait_for_function("() => document.querySelectorAll('#agentForm .composer-folder-card').length === 2", timeout=5000)

                # Remove second folder, submit message to verify sent user bubble renders .cf-folder-card
                page.locator("#agentForm .composer-folder-rm").nth(1).click()
                page.wait_for_function("() => document.querySelectorAll('#agentForm .composer-folder-card').length === 1", timeout=5000)

                # Switch to chat mode or send message directly via sendAgentMessage to inspect rendered user bubble
                page.evaluate("""() => {
                  const ta = document.getElementById('agentInput');
                  const text = ta ? ta.value : '';
                  sendAgentMessage(text, { attachments: [] });
                }""")
                page.wait_for_selector(".msg-user .cf-folder-card", timeout=8000)
                sent_info = page.evaluate("""() => {
                  const card = document.querySelector('.msg-user .cf-folder-card');
                  const bubble = document.querySelector('.msg-user .msg-bubble-user');
                  return {
                    cardName: card?.querySelector('.cf-folder-name')?.textContent?.trim(),
                    cardSub: card?.querySelector('.cf-folder-sub')?.textContent?.trim(),
                    bubbleText: bubble?.textContent?.trim() || '',
                  };
                }""")
                assert sent_info["cardName"] == "gpt-sample", f"Sent folder card missing: {sent_info}"
                assert sent_info["cardSub"] == "文件夹", f"Sent folder card sub mismatch: {sent_info}"
                assert "[附带上下文]" not in sent_info["bubbleText"], f"Raw context footer leaked into bubble: {sent_info}"
                assert "帮我看下这个目录结构" in sent_info["bubbleText"], f"User text missing: {sent_info}"
                page.screenshot(path=str(out_dir / "folder_light_sent.png"))

                # Verify backend actually persisted `- 本地目录：` for the agent
                with st.tx() as db:
                    msg_row = db.execute("SELECT content FROM agent_messages WHERE role='user' ORDER BY created DESC LIMIT 1").fetchone()
                    assert msg_row and f"- 本地目录：{sample_dir.resolve()}" in msg_row["content"], f"Backend missing folder path: {msg_row['content'] if msg_row else None}"

                # 6. Dark / Codex skin visual verification (composer + sent card)
                page.evaluate("""() => {
                  document.documentElement.dataset.theme = 'dark';
                  const el = document.getElementById('agentInput');
                  el.value = '继续检查这个文件夹里的配置';
                  el.focus();
                  const dt = new DataTransfer();
                  dt.setData('text/plain', %s);
                  el.dispatchEvent(new ClipboardEvent('paste', { clipboardData: dt, bubbles: true, cancelable: true }));
                }""" % json.dumps(str(sample_dir)))
                page.wait_for_selector("#agentForm .composer-folder-card", timeout=5000)
                page.wait_for_timeout(260)
                dark_bg = page.evaluate("""() => getComputedStyle(document.querySelector('.msg-user .cf-folder-card')).backgroundColor""")
                assert "255, 255, 255, 0.05" in dark_bg or "rgba(255, 255, 255, 0.05)" in dark_bg or dark_bg.startswith("rgba(255, 255, 255, 0.0"), f"Sent folder card dark bg mismatch: {dark_bg}"
                page.screenshot(path=str(out_dir / "folder_dark_agent.png"))
                _assert_zero_raw_selects(page, "dark-agent")

                # 7. Pixel Office Omni composer paste test
                page.click('[data-cmd="page"][data-key="office"]')
                page.wait_for_selector("#officeOmniInput", timeout=8000)
                page.evaluate("""(folderPath) => {
                  const el = document.getElementById('officeOmniInput');
                  el.focus();
                  const dt = new DataTransfer();
                  dt.setData('text/plain', folderPath);
                  el.dispatchEvent(new ClipboardEvent('paste', { clipboardData: dt, bubbles: true, cancelable: true }));
                }""", str(sample_dir))
                page.wait_for_selector("#officeOmniForm .composer-folder-card", timeout=5000)
                omni_expanded = page.evaluate("""() => document.getElementById('officeOmniDock')?.classList.contains('is-expanded')""")
                assert omni_expanded, "Omni dock did not expand when pasting folder"
                page.locator("#officeOmniDock").screenshot(path=str(out_dir / "folder_dark_omni.png"))

                # 8. Mobile narrow screen (390x844) verification
                page.set_viewport_size({"width": 390, "height": 844})
                page.evaluate("""() => {
                  document.documentElement.dataset.theme = 'light';
                  page = 'agent';
                  render();
                }""")
                page.wait_for_selector("#agentForm .composer-folder-card", timeout=5000)
                overflow = page.evaluate("""() => ({
                  sw: document.documentElement.scrollWidth,
                  iw: window.innerWidth,
                })""")
                assert overflow["sw"] <= overflow["iw"] + 1, f"Mobile horizontal overflow: {overflow}"
                page.screenshot(path=str(out_dir / "folder_mobile.png"))

                browser.close()
        finally:
            srv.shutdown()
            srv.server_close()

    assert not console_errors, f"Console errors: {console_errors}"
    assert not page_errors, f"Page errors: {page_errors}"
    print(f"PASS verify_folder_paste_ui.py -> screenshots in {out_dir}")


if __name__ == "__main__":
    main()
