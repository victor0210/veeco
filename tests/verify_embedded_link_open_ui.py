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
                    page.wait_for_function("() => Boolean(typeof data !== 'undefined' && data && window.openBrowserLive)", timeout=10000)

                    # Ensure right-side panel starts closed
                    page.evaluate("() => { if (typeof setCtxPanelOpen === 'function') setCtxPanelOpen(false); }")
                    page.wait_for_timeout(150)

                    # 1. Right-click -> "在右侧内置浏览器打开" first link
                    url1 = "https://docs.anthropic.com/en/docs/overview"
                    page.evaluate("(u) => window.__VEECO_MOCK_ELECTRON__.emit('open-in-browser', { url: u, newTab: true, reuseBlank: true })", url1)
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
                    assert res1["startCardHidden"], f"Start card should hide once URL loaded: {res1}"
                    assert res1["panelLeft"] > res1["viewportWidth"] * 0.45, f"Browser pane must be on right side: {res1}"
                    assert res1["lastSync"] and res1["lastSync"].get("visible") is True and res1["lastSync"].get("width", 0) >= 300, f"Native WebContentsView not synced visible: {res1['lastSync']}"

                    # 2. Open second link -> adds 2nd tab inside the SAME right-side browser pane (preserves 1st tab)
                    url2 = "https://github.com/victor0210/veeco"
                    page.evaluate("(u) => window.__VEECO_MOCK_ELECTRON__.emit('open-in-browser', { url: u, newTab: true, reuseBlank: true })", url2)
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

                    # Capture dark mode screenshot
                    page.evaluate("() => { if (typeof applyTheme === 'function') applyTheme('dark'); }")
                    page.wait_for_timeout(200)
                    page.screenshot(path=str(shot_dir / "embedded_right_pane_dark.png"))

                    # Capture light mode screenshot
                    page.evaluate("() => { if (typeof applyTheme === 'function') applyTheme('light'); }")
                    page.wait_for_timeout(200)
                    page.screenshot(path=str(shot_dir / "embedded_right_pane_light.png"))

                    # 3. Settings overlay hides native WebContentsView; opening link from Settings closes Settings & docks inline
                    page.evaluate("() => { settingsOpen = true; if (typeof renderSettingsModal === 'function') renderSettingsModal(); }")
                    page.wait_for_timeout(200)
                    hidden_during_settings = page.evaluate("""() => {
                        const syncs = window.__VEECO_MOCK_ELECTRON__.state.syncCalls;
                        return syncs[syncs.length - 1];
                    }""")
                    assert hidden_during_settings and hidden_during_settings.get("visible") is False, f"Native view should hide behind Settings modal: {hidden_during_settings}"

                    url3 = "https://platform.claude.com/docs"
                    page.evaluate("(u) => window.__VEECO_MOCK_ELECTRON__.emit('open-in-browser', { url: u, newTab: true, reuseBlank: true })", url3)
                    page.wait_for_function(
                        "(u) => document.querySelector('#apLiveUrlInput')?.value === u && document.getElementById('settingsModalRoot')?.hidden === true",
                        arg=url3,
                        timeout=8000,
                    )
                    page.wait_for_timeout(200)
                    res3 = page.evaluate("""() => {
                        const syncs = window.__VEECO_MOCK_ELECTRON__.state.syncCalls;
                        return {
                            settingsHidden: document.getElementById('settingsModalRoot')?.hidden,
                            modalExists: Boolean(document.getElementById('apBrowserOverlay')),
                            tabCount: window.__VEECO_MOCK_ELECTRON__.state.tabs.length,
                            lastSync: syncs[syncs.length - 1],
                        };
                    }""")
                    assert res3["settingsHidden"] is True and not res3["modalExists"], f"Failed to dismiss Settings and open inline: {res3}"
                    assert res3["tabCount"] == 3 and res3["lastSync"].get("visible") is True, f"3rd tab sync failed: {res3}"

                    # 4. Zero visible bare <select> & zero console/page errors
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
