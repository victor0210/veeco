#!/usr/bin/env python3
"""E2E + visual regression for Electron main-window link opening in right-side embedded browser."""

from __future__ import annotations

import os
import sys
import tempfile
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

from unittest.mock import patch

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from workbench import providers  # noqa: E402
from workbench.server import handler  # noqa: E402
from workbench.store import Store, digest, now  # noqa: E402


MOCK_ELECTRON_HOST_SCRIPT = r"""
(() => {
  const listeners = [];
  const state = {
    tabs: [],
    active_tab_id: '',
    seq: 0,
    syncCalls: [],
    externalCalls: [],
  };

  function buildState() {
    const active = state.tabs.find(t => t.id === state.active_tab_id) || state.tabs[0] || null;
    if (active) state.active_tab_id = active.id;
    return {
      mode: 'native',
      engine: 'electron_chromium',
      cdpPort: 9304,
      cdpUrl: 'http://127.0.0.1:9304',
      tabs: state.tabs.map(t => ({ ...t })),
      active_tab_id: state.active_tab_id,
      canGoBack: false,
      canGoForward: false,
      isLoading: false,
    };
  }

  function ensureTab() {
    if (!state.tabs.length) {
      const id = 'etab-' + (++state.seq);
      state.tabs.push({ id, target_id: id, title: '新标签页', url: 'about:blank', isLoading: false });
      state.active_tab_id = id;
    }
  }

  function titleForUrl(u) {
    try {
      const parsed = new URL(u);
      return parsed.hostname + (parsed.pathname && parsed.pathname !== '/' ? parsed.pathname : '');
    } catch {
      return u || '新标签页';
    }
  }

  window.__VEECO_MOCK_ELECTRON__ = {
    state,
    emit(type, payload) {
      for (const cb of listeners) {
        try { cb(type, payload); } catch {}
      }
    },
  };

  window.__APLIOT_NATIVE_HOST__ = {
    platform: 'macos',
    shell: 'electron',
    fullScreen: false,
    capabilities: {
      embeddedBrowser: true,
      embeddedChromiumCdp: true,
      browserAnnotate: true,
      cdpPort: 9304,
      cdpUrl: 'http://127.0.0.1:9304',
      revealInFolder: true,
      openPath: true,
      pickDirectory: true,
      clipboardPaths: true,
      filePaths: true,
      notify: true,
      openExternal: true,
      notchPet: true,
      pageZoom: true,
    },
    browserSyncFast(params) {
      state.syncCalls.push({ ...(params || {}) });
      if (params && params.visible) ensureTab();
    },
    async invoke(action, params = {}) {
      if (action === 'browserSync') {
        state.syncCalls.push({ ...(params || {}) });
        if (params && params.visible) ensureTab();
        return { ok: true };
      }
      if (action === 'browserState') {
        ensureTab();
        return buildState();
      }
      if (action === 'browserNavigate') {
        ensureTab();
        const tab = state.tabs.find(t => t.id === (params.tabId || state.active_tab_id)) || state.tabs[0];
        const url = String(params.url || 'about:blank');
        if (tab) {
          tab.url = url;
          tab.title = url === 'about:blank' ? '新标签页' : titleForUrl(url);
          state.active_tab_id = tab.id;
        }
        return buildState();
      }
      if (action === 'browserNewTab') {
        const url = String(params.url || 'about:blank');
        if (params.reuseBlank && url !== 'about:blank') {
          const active = state.tabs.find(t => t.id === state.active_tab_id);
          const candidate = (active && (!active.url || active.url === 'about:blank'))
            ? active
            : (state.tabs.length === 1 && (!state.tabs[0].url || state.tabs[0].url === 'about:blank') ? state.tabs[0] : null);
          if (candidate) {
            candidate.url = url;
            candidate.title = titleForUrl(url);
            state.active_tab_id = candidate.id;
            return buildState();
          }
        }
        const id = 'etab-' + (++state.seq);
        state.tabs.push({
          id,
          target_id: id,
          title: url === 'about:blank' ? '新标签页' : titleForUrl(url),
          url,
          isLoading: false,
        });
        if (params.activate !== false) state.active_tab_id = id;
        return buildState();
      }
      if (action === 'browserActivateTab') {
        if (state.tabs.some(t => t.id === params.tabId)) state.active_tab_id = params.tabId;
        return buildState();
      }
      if (action === 'openExternal') {
        state.externalCalls.push(String(params.url || ''));
        return { ok: true };
      }
      if (action === 'setActiveView' || action === 'notchSeen' || action === 'browserAnnotateSet') {
        return { ok: true };
      }
      if (action === 'browserAnnotateState') return { ok: true, active: false };
      if (action === 'getZoom') return { ok: true, factor: 1, percent: 100 };
      return { ok: true };
    },
    onEvent(cb) {
      if (typeof cb === 'function') listeners.push(cb);
    },
  };
})();
"""


def start_server(store: Store) -> tuple[ThreadingHTTPServer, str]:
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler(store, local_desktop=True))
    port = httpd.server_address[1]
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    return httpd, f"http://127.0.0.1:{port}"


def main() -> int:
    shot_dir = Path(os.environ.get("VEECO_EMBED_SHOT_DIR", "/tmp/veeco-embedded-link-shots"))
    shot_dir.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="veeco_embed_link_") as td:
        tmp = Path(td)
        store = Store(tmp)
        with patch("workbench.providers._find_cli_binary", side_effect=lambda exe: f"/usr/local/bin/{exe}" if exe in ("codex", "antigravity") else None):
            with store.tx() as db:
                providers.save_cli_settings(db, store.root, {"agent": "codex", "enabled": True})
                providers.save_cli_settings(db, store.root, {"agent": "antigravity", "enabled": True})
                providers.save_provider(db, store.root, {
                    "id": "gemini",
                    "api_key": "sk-test-embed-ui",
                    "model": "gemini-2.5-flash",
                    "worker_enabled": True,
                    "set_active": False,
                })
                providers.update_onboarding_state(db, store.root, {"completed": True, "line": "personal"}, local_desktop=True)
                db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("desk-embed"), now() + 900))
            httpd, base_url = start_server(store)
            console_errors: list[str] = []
            page_errors: list[str] = []

            try:
                with patch("workbench.server.desktop.owner_browser", return_value=True), sync_playwright() as p:
                    browser = p.chromium.launch(headless=True)
                    ctx = browser.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=2)
                    ctx.add_init_script(MOCK_ELECTRON_HOST_SCRIPT)
                    page = ctx.new_page()
                    page.on("console", lambda m: console_errors.append(m.text) if ("Content Security Policy" in m.text or m.type == "error") else None)
                    page.on("pageerror", lambda e: page_errors.append(str(e)))

                    page.goto(f"{base_url}/?veeco_shell=1#pair=desk-embed", wait_until="domcontentloaded")
                    page.locator("#agentInput").wait_for(state="visible", timeout=10000)
                    page.wait_for_function("() => Boolean(typeof data !== 'undefined' && data && window.openBrowserLive && window.openWorkbenchLink)", timeout=10000)

                    # Ensure right-side panel starts closed
                    page.evaluate("() => { if (typeof setCtxPanelOpen === 'function') setCtxPanelOpen(false); }")
                    page.wait_for_timeout(150)

                    # Inject test link fixture inside main content area (mirrors real Markdown .md-link / .md-code-link + exemptions)
                    url1 = "https://account.apple.com/"
                    url2 = "https://docs.example.com/"
                    page.evaluate(
                        """([u1, u2]) => {
                            const host = document.createElement('div');
                            host.id = 'testLinkFixture';
                            host.className = 'md-content';
                            const mk = (id, cls, href, text, attrs = {}) => {
                                const a = document.createElement('a');
                                a.id = id;
                                if (cls) a.className = cls;
                                a.href = href;
                                a.target = '_blank';
                                a.rel = 'noopener noreferrer';
                                a.textContent = text;
                                for (const [k, v] of Object.entries(attrs)) a.setAttribute(k, v);
                                host.appendChild(a);
                                host.appendChild(document.createTextNode(' '));
                            };
                            mk('tMdLink', 'md-link', u1, 'account.apple.com');
                            mk('tMdCodeLink', 'md-code-link', u2, 'https://docs.example.com/');
                            mk('tDlAttrLink', 'md-link', 'https://example.com/file.zip', 'download-attr', { download: 'file.zip' });
                            mk('tDlQueryLink', 'md-link', '/api/attachments/a1?download=1', 'download-query');
                            mk('tMailtoLink', 'md-link', 'mailto:hello@veeco.ai', 'mailto');
                            mk('tRootLink', 'md-link', '/', 'root');
                            mk('tHashLink', 'md-link', '#section-1', 'hash');
                            const target = document.getElementById('main') || document.body;
                            target.prepend(host);
                        }""",
                        [url1, url2],
                    )

                    # 1. Plain left-click on .md-link -> opens in right-side embedded browser, reuses initial blank tab
                    page.locator("#tMdLink").click()
                    page.wait_for_function(
                        "(u) => document.querySelector('#ctxPaneBrowser') && !document.querySelector('#ctxPaneBrowser').hidden && document.querySelector('#apLiveUrlInput')?.value === u",
                        arg=url1,
                        timeout=8000,
                    )
                    page.wait_for_timeout(200)

                    res1 = page.evaluate("""() => {
                        const ws = document.getElementById('workspace');
                        const panel = document.getElementById('contextSidePanel');
                        const pane = document.getElementById('ctxPaneBrowser');
                        const host = document.getElementById('apLiveNativeHost');
                        const startCard = host?.querySelector('.ap-live-start-card');
                        const modalOverlay = document.getElementById('apBrowserOverlay');
                        const syncs = window.__VEECO_MOCK_ELECTRON__.state.syncCalls;
                        const lastSync = syncs[syncs.length - 1] || null;
                        const rect = panel.getBoundingClientRect();
                        return {
                            hasCtxPanel: ws.classList.contains('has-ctx-panel'),
                            hasCtxBrowser: ws.classList.contains('has-ctx-browser'),
                            panelHidden: panel.hidden,
                            paneHidden: pane.hidden,
                            modalExists: Boolean(modalOverlay),
                            tabs: window.__VEECO_MOCK_ELECTRON__.state.tabs,
                            externalCalls: window.__VEECO_MOCK_ELECTRON__.state.externalCalls,
                            activeTabId: window.__VEECO_MOCK_ELECTRON__.state.active_tab_id,
                            urlVal: document.querySelector('#apLiveUrlInput')?.value || '',
                            startCardHidden: Boolean(startCard && startCard.hidden),
                            lastSync,
                            panelLeft: rect.left,
                            panelWidth: rect.width,
                            viewportWidth: window.innerWidth,
                        };
                    }""")
                    assert res1["hasCtxPanel"] and res1["hasCtxBrowser"], f"Right-side browser classes missing: {res1}"
                    assert not res1["panelHidden"] and not res1["paneHidden"], f"Right-side browser pane hidden: {res1}"
                    assert not res1["modalExists"], f"Must NOT open a separate modal popup: {res1}"
                    assert len(res1["tabs"]) == 1, f"Initial blank tab must be reused (no stray about:blank): {res1['tabs']}"
                    assert res1["tabs"][0]["url"] == url1, f"Unexpected tab URL: {res1['tabs']}"
                    assert res1["externalCalls"] == [], f"Plain left-click must NOT call openExternal: {res1['externalCalls']}"
                    assert res1["startCardHidden"], f"Start card should hide once URL loaded: {res1}"
                    assert res1["panelLeft"] > res1["viewportWidth"] * 0.45, f"Browser pane must be on right side: {res1}"
                    assert res1["lastSync"] and res1["lastSync"].get("visible") is True and res1["lastSync"].get("width", 0) >= 300, f"Native WebContentsView not synced visible: {res1['lastSync']}"

                    # 2. Plain left-click on 2nd link (.md-code-link) -> adds 2nd tab inside the SAME right-side browser pane
                    page.locator("#tMdCodeLink").click()
                    page.wait_for_function(
                        "(u) => document.querySelector('#apLiveUrlInput')?.value === u && window.__VEECO_MOCK_ELECTRON__.state.tabs.length === 2",
                        arg=url2,
                        timeout=8000,
                    )
                    page.wait_for_timeout(200)

                    tabs_after_2 = page.evaluate("() => window.__VEECO_MOCK_ELECTRON__.state.tabs")
                    assert len(tabs_after_2) == 2, f"Expected 2 tabs, got {tabs_after_2}"
                    assert tabs_after_2[0]["url"] == url1 and tabs_after_2[1]["url"] == url2, f"Tabs mismatch: {tabs_after_2}"
                    assert page.locator("#apBrowserOverlay").count() == 0, "Modal overlay must not exist after 2nd link"

                    # 3. Cmd+Click (Meta on macOS) and Ctrl+Click (Windows/Linux click with ctrlKey=true) -> openExternal only, embedded tabs unchanged
                    page.locator("#tMdLink").click(modifiers=["Meta"])
                    page.evaluate("""() => {
                        const el = document.getElementById('tMdCodeLink');
                        el.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true, button: 0, ctrlKey: true }));
                    }""")
                    page.wait_for_timeout(150)
                    mod_res = page.evaluate("""() => ({
                        tabs: window.__VEECO_MOCK_ELECTRON__.state.tabs.length,
                        externalCalls: window.__VEECO_MOCK_ELECTRON__.state.externalCalls.slice(),
                    })""")
                    assert mod_res["tabs"] == 2, f"Modifier clicks must NOT add embedded tabs: {mod_res}"
                    assert mod_res["externalCalls"] == [url1, url2], f"Cmd/Ctrl+Click must invoke openExternal: {mod_res}"

                    # 4. Capture dark & light mode screenshots with 2 tabs open in right pane
                    page.evaluate("() => { const f = document.getElementById('testLinkFixture'); if (f) f.hidden = true; if (typeof applyTheme === 'function') applyTheme('dark'); }")
                    page.wait_for_timeout(200)
                    page.screenshot(path=str(shot_dir / "embedded_right_pane_dark.png"))

                    page.evaluate("() => { if (typeof applyTheme === 'function') applyTheme('light'); }")
                    page.wait_for_timeout(200)
                    page.screenshot(path=str(shot_dir / "embedded_right_pane_light.png"))
                    page.evaluate("() => { const f = document.getElementById('testLinkFixture'); if (f) f.hidden = false; }")

                    # 5. #apPopover overlay link click dismisses #apPopover and reveals native WebContentsView
                    url_pop = "https://claude.ai/settings/usage"
                    page.evaluate(
                        """(u) => {
                            const pop = document.createElement('div');
                            pop.id = 'apPopover';
                            pop.className = 'ap-popover is-open';
                            pop.style.left = '240px';
                            pop.style.top = '180px';
                            const a = document.createElement('a');
                            a.id = 'tPopManageLink';
                            a.className = 'ap-quota-foot-link';
                            a.href = u;
                            a.target = '_blank';
                            a.textContent = '管理';
                            pop.appendChild(a);
                            document.body.appendChild(pop);
                            window.syncNativeEmbeddedBrowserFrame?.({ immediate: true });
                        }""",
                        url_pop,
                    )
                    page.wait_for_timeout(150)
                    hidden_for_pop = page.evaluate("() => window.__VEECO_MOCK_ELECTRON__.state.syncCalls.at(-1)")
                    assert hidden_for_pop and hidden_for_pop.get("visible") is False, f"Native view should hide while #apPopover is open: {hidden_for_pop}"

                    page.locator("#tPopManageLink").click()
                    page.wait_for_function(
                        "(u) => !document.getElementById('apPopover') && document.querySelector('#apLiveUrlInput')?.value === u",
                        arg=url_pop,
                        timeout=8000,
                    )
                    page.wait_for_timeout(150)
                    pop_res = page.evaluate("""() => ({
                        popExists: Boolean(document.getElementById('apPopover')),
                        tabCount: window.__VEECO_MOCK_ELECTRON__.state.tabs.length,
                        lastSync: window.__VEECO_MOCK_ELECTRON__.state.syncCalls.at(-1),
                    })""")
                    assert not pop_res["popExists"] and pop_res["tabCount"] == 3, f"#apPopover dismissal failed: {pop_res}"
                    assert pop_res["lastSync"] and pop_res["lastSync"].get("visible") is True, f"Native view stayed hidden after #apPopover link click: {pop_res}"

                    # 6. #veecoUpdateModal open-release click closes update dialog and opens release page in right pane
                    url_rel = "https://github.com/victor0210/veeco/releases"
                    page.evaluate("""() => {
                        let dlg = document.getElementById('veecoUpdateModal');
                        if (!dlg) {
                            dlg = document.createElement('dialog');
                            dlg.id = 'veecoUpdateModal';
                            const btn = document.createElement('button');
                            btn.type = 'button';
                            btn.id = 'tUpdateRelBtn';
                            btn.dataset.vuAction = 'open-release';
                            btn.textContent = 'GitHub Releases';
                            dlg.appendChild(btn);
                            document.body.appendChild(dlg);
                        }
                        if (!dlg.open) dlg.showModal();
                        window.syncNativeEmbeddedBrowserFrame?.({ immediate: true });
                    }""")
                    page.wait_for_timeout(150)
                    page.locator("#tUpdateRelBtn").click()
                    page.wait_for_function(
                        "(u) => !document.getElementById('veecoUpdateModal')?.open && document.querySelector('#apLiveUrlInput')?.value === u",
                        arg=url_rel,
                        timeout=8000,
                    )
                    page.wait_for_timeout(150)
                    upd_res = page.evaluate("""() => ({
                        dlgOpen: Boolean(document.getElementById('veecoUpdateModal')?.open),
                        tabCount: window.__VEECO_MOCK_ELECTRON__.state.tabs.length,
                        lastSync: window.__VEECO_MOCK_ELECTRON__.state.syncCalls.at(-1),
                    })""")
                    assert not upd_res["dlgOpen"] and upd_res["tabCount"] == 4, f"#veecoUpdateModal link click failed: {upd_res}"
                    assert upd_res["lastSync"] and upd_res["lastSync"].get("visible") is True, f"Native view stayed hidden after update modal release click: {upd_res}"

                    # 7. Active Agent line_* CDP slot must NOT hijack user link opens away from native Electron browser
                    url_iso = "https://developer.apple.com/programs/enroll/"
                    page.evaluate(
                        """(u) => {
                            data.settings = Object.assign({}, data.settings, { browser_slot_scope: 'line' });
                            data.browser_pool = {
                                available: true,
                                slots: [
                                    { slot: 'line_personal', running: true, tabs_count: 1, tabs: [{ id: 'cdp1', url: 'https://agent-task.example/' }] },
                                    { slot: 'shared', running: false, tabs_count: 0, tabs: [] },
                                ],
                            };
                            const a = document.createElement('a');
                            a.id = 'tIsoLink';
                            a.className = 'md-link';
                            a.href = u;
                            a.target = '_blank';
                            a.textContent = 'enroll';
                            document.getElementById('testLinkFixture').appendChild(a);
                        }""",
                        url_iso,
                    )
                    page.locator("#tIsoLink").click()
                    page.wait_for_function(
                        "(u) => document.querySelector('#apLiveUrlInput')?.value === u && window.__VEECO_MOCK_ELECTRON__.state.tabs.length === 5",
                        arg=url_iso,
                        timeout=8000,
                    )
                    page.wait_for_timeout(150)
                    iso_mode = page.evaluate("() => typeof _apLiveMode !== 'undefined' ? _apLiveMode : ''")
                    assert iso_mode == "native", f"Active line_* slot hijacked link open into mode={iso_mode!r}"

                    # 8. Settings overlay hides native WebContentsView; opening link from Settings (via IPC) closes Settings & docks inline
                    page.evaluate("() => { settingsOpen = true; if (typeof renderSettingsModal === 'function') renderSettingsModal(); }")
                    page.wait_for_timeout(200)
                    hidden_during_settings = page.evaluate("() => window.__VEECO_MOCK_ELECTRON__.state.syncCalls.at(-1)")
                    assert hidden_during_settings and hidden_during_settings.get("visible") is False, f"Native view should hide behind Settings modal: {hidden_during_settings}"

                    url3 = "https://platform.claude.com/docs"
                    page.evaluate("(u) => window.__VEECO_MOCK_ELECTRON__.emit('open-in-browser', { url: u, newTab: true, reuseBlank: true })", url3)
                    page.wait_for_function(
                        "(u) => document.querySelector('#apLiveUrlInput')?.value === u && document.getElementById('settingsModalRoot')?.hidden === true",
                        arg=url3,
                        timeout=8000,
                    )
                    page.wait_for_timeout(200)
                    res3 = page.evaluate("""() => ({
                        settingsHidden: document.getElementById('settingsModalRoot')?.hidden,
                        modalExists: Boolean(document.getElementById('apBrowserOverlay')),
                        tabCount: window.__VEECO_MOCK_ELECTRON__.state.tabs.length,
                        lastSync: window.__VEECO_MOCK_ELECTRON__.state.syncCalls.at(-1),
                    })""")
                    assert res3["settingsHidden"] is True and not res3["modalExists"], f"Failed to dismiss Settings and open inline: {res3}"
                    assert res3["tabCount"] == 6 and res3["lastSync"].get("visible") is True, f"6th tab sync failed: {res3}"

                    # 9. Exemptions: download attr, ?download=1, mailto:, root /, #hash, Alt+Click must NOT open embedded tabs
                    exempt_res = page.evaluate("""() => {
                        const beforeTabs = window.__VEECO_MOCK_ELECTRON__.state.tabs.length;
                        const beforeExt = window.__VEECO_MOCK_ELECTRON__.state.externalCalls.length;
                        const results = {};
                        const ids = ['tDlAttrLink', 'tDlQueryLink', 'tMailtoLink', 'tRootLink', 'tHashLink'];
                        for (const id of ids) {
                            const el = document.getElementById(id);
                            const ev = new MouseEvent('click', { bubbles: true, cancelable: true, button: 0 });
                            // Prevent actual navigation in headless test after checking our delegate did NOT preventDefault
                            let preventedByApp = false;
                            const probe = e => { preventedByApp = e.defaultPrevented; e.preventDefault(); };
                            document.addEventListener('click', probe);
                            el.dispatchEvent(ev);
                            document.removeEventListener('click', probe);
                            results[id] = preventedByApp;
                        }
                        // Alt+Click on normal .md-link must also be exempted
                        const altEv = new MouseEvent('click', { bubbles: true, cancelable: true, button: 0, altKey: true });
                        let altPrevented = false;
                        const probeAlt = e => { altPrevented = e.defaultPrevented; e.preventDefault(); };
                        document.addEventListener('click', probeAlt);
                        document.getElementById('tMdLink').dispatchEvent(altEv);
                        document.removeEventListener('click', probeAlt);
                        results.altClick = altPrevented;
                        return {
                            results,
                            afterTabs: window.__VEECO_MOCK_ELECTRON__.state.tabs.length,
                            beforeTabs,
                            afterExt: window.__VEECO_MOCK_ELECTRON__.state.externalCalls.length,
                            beforeExt,
                        };
                    }""")
                    assert exempt_res["afterTabs"] == exempt_res["beforeTabs"], f"Exempt links opened embedded tabs: {exempt_res}"
                    assert exempt_res["afterExt"] == exempt_res["beforeExt"], f"Exempt links called openExternal: {exempt_res}"
                    for k, prevented in exempt_res["results"].items():
                        assert prevented is False, f"Exempt link {k} was unexpectedly preventDefault'd: {exempt_res}"

                    # 10. Mobile viewport (390x844): normal link click must be exempted (no forced modal overlay), capture screenshot
                    page.set_viewport_size({"width": 390, "height": 844})
                    page.evaluate("() => { if (typeof setCtxPanelOpen === 'function') setCtxPanelOpen(false); }")
                    page.wait_for_timeout(200)
                    mob_prevented = page.evaluate("""() => {
                        let prevented = false;
                        const probe = e => { prevented = e.defaultPrevented; e.preventDefault(); };
                        document.addEventListener('click', probe);
                        document.getElementById('tMdLink').dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true, button: 0 }));
                        document.removeEventListener('click', probe);
                        return { prevented, modalExists: Boolean(document.getElementById('apBrowserOverlay')) };
                    }""")
                    assert mob_prevented["prevented"] is False and not mob_prevented["modalExists"], f"Mobile viewport must pass through native links: {mob_prevented}"
                    page.evaluate("() => { const f = document.getElementById('testLinkFixture'); if (f) f.hidden = true; }")
                    page.wait_for_timeout(100)
                    page.screenshot(path=str(shot_dir / "embedded_mobile_390x844.png"))

                    # 11. Zero visible bare <select> & zero console/page errors
                    bare_selects = page.evaluate("""() => {
                        return Array.from(document.querySelectorAll('select')).filter(s => {
                            if (s.classList.contains('sr-only')) return false;
                            const r = s.getBoundingClientRect();
                            return r.width > 2 && r.height > 2;
                        }).length;
                    }""")
                    assert bare_selects == 0, f"Found {bare_selects} visible bare <select> elements"
                    assert not console_errors, f"Console errors: {console_errors}"
                    assert not page_errors, f"Page errors: {page_errors}"

                    browser.close()
            finally:
                httpd.shutdown()
                httpd.server_close()

    print(f"PASS: embedded right-side browser link open verified (screenshots in {shot_dir})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
