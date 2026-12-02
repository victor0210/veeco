"""Playwright E2E + visual screenshot verification for Veeco Unified MCP Hub Settings UI."""
from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time

from playwright.sync_api import sync_playwright

from workbench import mcp_hub
from workbench.server import handler as make_handler
from workbench.store import Store, digest, now

_MOCK_MCP = r"""
import json, sys
for raw in sys.stdin:
    raw = raw.strip()
    if not raw:
        continue
    msg = json.loads(raw)
    mid = msg.get("id")
    m = msg.get("method")
    if mid is None:
        continue
    if m == "initialize":
        res = {"protocolVersion": "2024-11-05", "capabilities": {"tools": {}}, "serverInfo": {"name": "ui-demo", "version": "1.0"}}
    elif m == "tools/list":
        res = {"tools": [
            {"name": "list_records", "description": "List records", "inputSchema": {"type": "object", "properties": {}}, "annotations": {"readOnlyHint": True}},
            {"name": "update_record", "description": "Update record", "inputSchema": {"type": "object", "properties": {"id": {"type": "string"}}}},
        ]}
    else:
        res = {"content": [{"type": "text", "text": "ok"}], "isError": False}
    sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": mid, "result": res}) + "\n")
    sys.stdout.flush()
"""


def main():
    out_dir = Path(os.environ.get("APLIOT_MCP_UI_SHOTS") or "/tmp/veeco-mcp-ui-shots")
    out_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="veeco-mcp-ui-") as td:
        root = Path(td)
        store = Store(root / "data")
        mock_py = root / "mock_mcp.py"
        mock_py.write_text(_MOCK_MCP, encoding="utf-8")

        fake_home = root / "fake_home"
        (fake_home / ".codex").mkdir(parents=True)
        (fake_home / ".codex" / "config.toml").write_text(
            '\n'.join([
                '[mcp_servers.cloudflare]',
                'url = "https://mcp.cloudflare.com/mcp"',
                '',
                '[mcp_servers.airwallex]',
                'url = "https://mcp.airwallex.com/mcp"',
                '',
                '[mcp_servers.codex_app]',
                'command = "/usr/local/bin/launch_codex_app_tools_mcp"',
            ]),
            encoding="utf-8",
        )
        os.environ["APLIOT_MCP_SCAN_HOME"] = str(fake_home)

        sess_tok = "mcp-ui-session"
        with store.tx() as db:
            db.execute("INSERT OR IGNORE INTO lines(id,name) VALUES('ops','运维与发布')")
            db.execute("INSERT INTO sessions(token,until,id,name) VALUES(?,?,?,?)", (digest(sess_tok), now() + 3600, "dev-ui", "本机桌面"))
            db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES('onboarding:state',?)", (json.dumps({"completed": True, "dismissed": True}),))

        srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(store, secure=False, local_desktop=True))
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        base_url = f"http://127.0.0.1:{srv.server_port}"

        errors = []
        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(headless=True)
                ctx = browser.new_context(viewport={"width": 1366, "height": 860})
                ctx.add_cookies([{"name": "apliot", "value": sess_tok, "url": base_url}])
                page = ctx.new_page()
                page.on("pageerror", lambda err: errors.append(f"pageerror: {err}"))
                page.on("console", lambda msg: errors.append(f"console.{msg.type}: {msg.text}") if msg.type == "error" else None)

                page.goto(base_url, wait_until="networkidle")
                page.wait_for_selector("body", timeout=10000)

                # Open settings modal -> MCP 工具 tab
                page.evaluate("settingsOpen=true; settingsSection='set-sec-mcp'; render();")
                page.wait_for_selector("#set-sec-mcp", timeout=5000)

                # 1. Click 扫描发现 -> discovers cloudflare, airwallex, codex_app
                page.locator('[data-cmd="mcpdiscover"]').first.click()
                page.wait_for_selector(".mcp-server-card", timeout=5000)
                assert page.locator(".mcp-server-card").count() >= 3, "Expected discovered MCP cards"

                # 2. Open inline form -> add a working stdio MCP -> probe it
                page.locator('[data-cmd="mcpopenform"]').first.click()
                page.wait_for_selector("#mcpServerForm", timeout=5000)

                # Assert zero visible bare <select>
                bare_selects = page.evaluate("""() => {
                    return Array.from(document.querySelectorAll('select')).filter(el => {
                        if (el.classList.contains('sr-only') || el.closest('.select-pill.is-custom-picker')) return false;
                        const r = el.getBoundingClientRect();
                        return r.width > 0 && r.height > 0;
                    }).length;
                }""")
                assert bare_selects == 0, f"Found {bare_selects} bare visible <select> elements!"

                # Open richPicker popover for transport and pick Stdio
                page.locator('#mcpServerForm .ap-picker-btn').first.click()
                page.wait_for_selector("#apPopover", timeout=3000)
                time.sleep(0.25)
                page.screenshot(path=str(out_dir / "01_desktop_light_picker.png"))
                page.locator('#apPopover button[data-value="stdio"], #apPopover [data-val="stdio"], #apPopover [role="option"]').filter(has_text="Stdio").first.click()
                page.wait_for_selector("#mcpCmdInput", timeout=3000)

                page.fill("#mcpNameInput", "Demo Hub Stdio")
                page.fill("#mcpCmdInput", sys.executable)
                page.fill("#mcpArgsInput", str(mock_py))
                page.locator('#mcpServerForm button[type="submit"]').click()
                page.wait_for_selector('#mcpServerForm', state="detached", timeout=5000)

                # Probe the newly added server
                page.locator('[data-cmd="mcpprobe"][data-key="demo_hub_stdio"]').click()
                page.wait_for_function(
                    """() => document.body.innerText.includes('健康 · 2 工具')""",
                    timeout=8000,
                )
                # Assert no card or switch overflows right edge of container
                clip_issues = page.evaluate("""() => {
                    const pane = document.querySelector('#set-sec-mcp');
                    if (!pane) return ['missing #set-sec-mcp'];
                    const pr = pane.getBoundingClientRect();
                    const issues = [];
                    pane.querySelectorAll('.mcp-server-card .ap-switch, .mcp-policy-card .ap-switch').forEach((sw, idx) => {
                        const sr = sw.getBoundingClientRect();
                        if (sr.right > pr.right + 2) issues.push(`switch_${idx}_clipped:${sr.right}>${pr.right}`);
                    });
                    return issues;
                }""")
                assert not clip_issues, f"Right-edge clipping detected: {clip_issues}"
                # Open tools & audit fold
                page.locator('#set-sec-mcp .set-diag-fold > summary').click()
                time.sleep(0.2)
                page.screenshot(path=str(out_dir / "02_desktop_light_list.png"))

                # 3. Switch to Dark / Codex theme and capture
                page.evaluate("document.documentElement.dataset.theme='dark';")
                time.sleep(0.15)
                page.screenshot(path=str(out_dir / "03_desktop_dark_list.png"))

                # Open form in dark mode too
                page.locator('[data-cmd="mcpedit"][data-key="demo_hub_stdio"]').click()
                page.wait_for_selector("#mcpServerForm", timeout=5000)
                time.sleep(0.15)
                page.screenshot(path=str(out_dir / "04_desktop_dark_form.png"))
                page.locator('[data-cmd="mcpcloseform"]').first.click()

                # 4. Mobile 390x844 viewport check
                page.set_viewport_size({"width": 390, "height": 844})
                page.evaluate("settingsOpen=false; page='settings'; settingsSection='set-sec-mcp'; render();")
                page.wait_for_selector("#set-sec-mcp", timeout=5000)
                time.sleep(0.2)
                overflow = page.evaluate("() => document.documentElement.scrollWidth - window.innerWidth")
                assert overflow <= 1, f"Mobile horizontal overflow detected: {overflow}px"
                mob_clip = page.evaluate("""() => {
                    const issues = [];
                    document.querySelectorAll('#set-sec-mcp .mcp-server-card').forEach((card, idx) => {
                        const cr = card.getBoundingClientRect();
                        const sw = card.querySelector('.ap-switch');
                        if (sw) {
                            const sr = sw.getBoundingClientRect();
                            if (sr.right > cr.right + 2 || sr.right > window.innerWidth) {
                                issues.push(`mob_card_${idx}_clipped:${sr.right}>${cr.right}`);
                            }
                        }
                    });
                    return issues;
                }""")
                assert not mob_clip, f"Mobile right-edge card clipping: {mob_clip}"
                page.screenshot(path=str(out_dir / "05_mobile_dark.png"))

                browser.close()
        finally:
            mcp_hub.HUB_POOL.close_all()
            srv.shutdown()
            srv.server_close()

        assert not errors, f"Browser errors detected: {errors}"
        print(f"MCP Hub UI verification PASSED. Screenshots saved to {out_dir}")


if __name__ == "__main__":
    main()
