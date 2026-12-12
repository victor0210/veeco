#!/usr/bin/env python3
"""E2E + visual regression for project-scoped right-panel browser tab filtering and '全部' toggle."""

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


MOCK_ELECTRON_SCOPE_SCRIPT = r"""
(() => {
  const listeners = [];
  const state = {
    tabs: [
      {
        id: 'etab-vmeg-1',
        target_id: 'T-VMEG-1',
        title: 'VMEG | Live Translation',
        url: 'http://localhost:3000/tools/live-translator/',
        line: '',
        group_id: 'grp_antigravity_73ab2236585a577d',
        group_name: 'antigravity:73ab2236585a577df86e',
        group_color: 'blue',
        isLoading: false,
      },
    ],
    active_tab_id: 'etab-vmeg-1',
    seq: 10,
    syncCalls: [],
    activateCalls: [],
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

  function titleForUrl(u) {
    try {
      const parsed = new URL(u);
      return parsed.hostname + (parsed.pathname && parsed.pathname !== '/' ? parsed.pathname : '');
    } catch {
      return u || '新标签页';
    }
  }

  window.__VEECO_MOCK_SCOPE__ = {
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
    },
    async invoke(action, params = {}) {
      if (action === 'browserSync') {
        state.syncCalls.push({ ...(params || {}) });
        return { ok: true };
      }
      if (action === 'browserState') {
        return buildState();
      }
      if (action === 'browserNavigate') {
        const tab = state.tabs.find(t => t.id === (params.tabId || state.active_tab_id)) || state.tabs[0];
        const url = String(params.url || 'about:blank');
        if (tab) {
          tab.url = url;
          tab.title = url === 'about:blank' ? '新标签页' : titleForUrl(url);
          if (params.line && !tab.line && !tab.group_id && !tab.group_name) tab.line = String(params.line);
          state.active_tab_id = tab.id;
        }
        return buildState();
      }
      if (action === 'browserNewTab') {
        const url = String(params.url || 'about:blank');
        const reqLine = String(params.line || '').trim();
        const id = 'etab-' + (++state.seq);
        state.tabs.push({
          id,
          target_id: id,
          title: url === 'about:blank' ? '新标签页' : titleForUrl(url),
          url,
          line: reqLine,
          group_id: String(params.group_id || ''),
          group_name: String(params.group_name || ''),
          group_color: String(params.group_color || ''),
          isLoading: false,
        });
        if (params.activate !== false) state.active_tab_id = id;
        return buildState();
      }
      if (action === 'browserActivateTab') {
        state.activateCalls.push(String(params.tabId || ''));
        if (state.tabs.some(t => t.id === params.tabId)) state.active_tab_id = params.tabId;
        return buildState();
      }
      if (action === 'browserCloseTab') {
        const tid = String(params.tabId || '');
        const idx = state.tabs.findIndex(t => t.id === tid);
        if (idx >= 0) {
          state.tabs.splice(idx, 1);
          if (state.active_tab_id === tid) {
            const pref = String(params.preferredNextTabId || '');
            state.active_tab_id = state.tabs.some(t => t.id === pref)
              ? pref
              : (state.tabs[0]?.id || '');
          }
        }
        return buildState();
      }
      if (action === 'setActiveView' || action === 'notchSeen' || action === 'browserAnnotateSet') return { ok: true };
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
    shot_dir = Path(os.environ.get("VEECO_SCOPE_SHOT_DIR", "/tmp/veeco-browser-scope-shots"))
    shot_dir.mkdir(parents=True, exist_ok=True)

    veeco_id = "70edacb010c5205a47ab99a3"
    vmeg_id = "73ab2236585a577df86e04e8"

    with tempfile.TemporaryDirectory(prefix="veeco_browser_scope_") as td:
        tmp = Path(td)
        store = Store(tmp)
        with patch("workbench.providers._find_cli_binary", side_effect=lambda exe: f"/usr/local/bin/{exe}" if exe in ("codex", "antigravity") else None):
            with store.tx() as db:
                providers.save_cli_settings(db, store.root, {"agent": "codex", "enabled": True})
                providers.save_cli_settings(db, store.root, {"agent": "antigravity", "enabled": True})
                providers.update_onboarding_state(db, store.root, {"completed": True, "line": veeco_id}, local_desktop=True)
                ts = now()
                db.execute("INSERT OR REPLACE INTO lines(id,name) VALUES(?,?)", (veeco_id, "veeco"))
                db.execute("INSERT OR REPLACE INTO lines(id,name) VALUES(?,?)", (vmeg_id, "vmeg-core"))
                db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("desk-scope"), ts + 900))
            httpd, base_url = start_server(store)
            console_errors: list[str] = []
            page_errors: list[str] = []

            try:
                with patch("workbench.server.desktop.owner_browser", return_value=True), sync_playwright() as p:
                    browser = p.chromium.launch(headless=True)
                    ctx = browser.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=2)
                    ctx.add_init_script(MOCK_ELECTRON_SCOPE_SCRIPT)
                    page = ctx.new_page()
                    page.on("console", lambda m: console_errors.append(m.text) if ("Content Security Policy" in m.text or m.type == "error") else None)
                    page.on("pageerror", lambda e: page_errors.append(str(e)))

                    page.goto(f"{base_url}/?veeco_shell=1#pair=desk-scope", wait_until="domcontentloaded", timeout=15000)
                    page.locator("#agentInput").wait_for(state="visible", timeout=15000)
                    page.wait_for_function("() => typeof openBrowserLive === 'function' && typeof data !== 'undefined' && Array.isArray(data.lines)", timeout=15000)

                    # Switch active project to veeco and open right-panel browser
                    page.evaluate(
                        """async (veecoId) => {
                            line = veecoId;
                            if (typeof applyTheme === 'function') applyTheme('dark', false);
                            if (typeof render === 'function') render();
                            await openBrowserLive('__native__', { forceInline: true, preferNative: true });
                        }""",
                        veeco_id,
                    )
                    page.wait_for_timeout(200)

                    # 1. Default '当前' mode on veeco must HIDE vmeg-core's tab & native WebContentsView (zero cross-talk!)
                    st1 = page.evaluate("""() => {
                        const tabs = Array.from(document.querySelectorAll('#tbBrowserSlot .ap-live-tab')).map(el => el.textContent.trim());
                        const scopeBtns = Array.from(document.querySelectorAll('#tbBrowserSlot [data-live-scope-view]')).map(el => ({
                            val: el.dataset.liveScopeView,
                            active: el.classList.contains('is-active'),
                            text: el.textContent.trim(),
                        }));
                        const startCard = document.querySelector('#apLiveNativeHost .ap-live-start-card');
                        return {
                            tabs,
                            scopeBtns,
                            url: document.querySelector('#apLiveUrlInput')?.value || '',
                            startHidden: startCard ? startCard.hidden : null,
                            startTitle: startCard?.querySelector('strong')?.textContent || '',
                            startHint: startCard?.querySelector('.hint')?.textContent || '',
                            lastSync: window.__VEECO_MOCK_SCOPE__.state.syncCalls.at(-1),
                        };
                    }""")
                    assert st1["tabs"] == [], f"vmeg-core tab leaked into veeco view: {st1}"
                    assert st1["url"] == "", f"vmeg-core URL leaked into veeco input: {st1}"
                    assert st1["startHidden"] is False, f"Start card should show when veeco has 0 tabs: {st1}"
                    assert "veeco" in st1["startTitle"] and "1 个标签页" in st1["startHint"], f"Unexpected start card copy: {st1}"
                    assert st1["lastSync"] and st1["lastSync"].get("visible") is False, f"Native view leaked vmeg-core page: {st1}"
                    assert st1["scopeBtns"][0]["active"] is True and "1" in st1["scopeBtns"][1]["text"], f"Scope toggle mismatch: {st1}"
                    page.screenshot(path=str(shot_dir / "01_veeco_isolated_dark.png"))

                    # 2. Submitting URL in veeco must open a NEW tab for veeco, NOT hijack vmeg-core's tab!
                    page.fill("#apLiveUrlInput", "https://github.com/victor0210/veeco")
                    page.press("#apLiveUrlInput", "Enter")
                    page.wait_for_function(
                        "() => window.__VEECO_MOCK_SCOPE__.state.tabs.length === 2 && document.querySelectorAll('#tbBrowserSlot .ap-live-tab').length === 1",
                        timeout=8000,
                    )
                    page.wait_for_timeout(150)
                    st2 = page.evaluate("""() => ({
                        allTabs: window.__VEECO_MOCK_SCOPE__.state.tabs.map(t => ({ id: t.id, url: t.url, line: t.line })),
                        visibleTabs: Array.from(document.querySelectorAll('#tbBrowserSlot .ap-live-tab-btn')).map(el => el.textContent.trim()),
                        lastSync: window.__VEECO_MOCK_SCOPE__.state.syncCalls.at(-1),
                    })""")
                    assert st2["allTabs"][0]["url"] == "http://localhost:3000/tools/live-translator/", f"vmeg-core tab was hijacked: {st2}"
                    assert st2["allTabs"][1]["line"] == veeco_id, f"New veeco tab missing line tag: {st2}"
                    assert len(st2["visibleTabs"]) == 1 and "github.com" in st2["visibleTabs"][0], f"Unexpected veeco tabs: {st2}"
                    assert st2["lastSync"] and st2["lastSync"].get("visible") is True, f"Native view should show veeco tab: {st2}"
                    page.screenshot(path=str(shot_dir / "02_veeco_own_tab_dark.png"))

                    # 3. Clicking '全部' shows BOTH tabs with project badges
                    page.locator('#tbBrowserSlot [data-live-scope-view="all"]').click()
                    page.wait_for_function("() => document.querySelectorAll('#tbBrowserSlot .ap-live-tab').length === 2", timeout=5000)
                    page.wait_for_timeout(120)
                    st3 = page.evaluate("""() => ({
                        tabs: Array.from(document.querySelectorAll('#tbBrowserSlot .ap-live-tab')).map(el => ({
                            proj: el.querySelector('.ap-tab-proj')?.textContent?.trim() || '',
                            title: el.querySelector('.ap-live-tab-btn')?.textContent?.trim() || '',
                        })),
                        allActive: document.querySelector('#tbBrowserSlot [data-live-scope-view="all"]')?.classList.contains('is-active'),
                    })""")
                    assert st3["allActive"] is True and len(st3["tabs"]) == 2, f"All mode failed: {st3}"
                    assert any(t["proj"] == "vmeg-core" for t in st3["tabs"]), f"Missing vmeg-core project badge in All mode: {st3}"
                    assert any(t["proj"] == "veeco" for t in st3["tabs"]), f"Missing veeco project badge in All mode: {st3}"
                    page.screenshot(path=str(shot_dir / "03_all_tabs_dark.png"))

                    # 4. Switch back to '当前' then switch active project to vmeg-core -> auto-switches to vmeg-core's tab!
                    page.locator('#tbBrowserSlot [data-live-scope-view="project"]').click()
                    page.wait_for_function("() => document.querySelectorAll('#tbBrowserSlot .ap-live-tab').length === 1", timeout=5000)
                    page.evaluate(
                        """(vmegId) => {
                            line = vmegId;
                            if (typeof applyTheme === 'function') applyTheme('light', false);
                            if (typeof render === 'function') render();
                        }""",
                        vmeg_id,
                    )
                    page.wait_for_function(
                        "() => window.__VEECO_MOCK_SCOPE__.state.active_tab_id === 'etab-vmeg-1' && document.querySelector('#apLiveUrlInput')?.value === 'http://localhost:3000/tools/live-translator/'",
                        timeout=8000,
                    )
                    page.wait_for_timeout(150)
                    st4 = page.evaluate("""() => ({
                        visibleTabs: Array.from(document.querySelectorAll('#tbBrowserSlot .ap-live-tab-btn')).map(el => el.textContent.trim()),
                        url: document.querySelector('#apLiveUrlInput')?.value || '',
                        lastSync: window.__VEECO_MOCK_SCOPE__.state.syncCalls.at(-1),
                    })""")
                    assert st4["visibleTabs"] == ["VMEG | Live Translation"], f"Expected only vmeg-core tab after switch: {st4}"
                    assert st4["lastSync"] and st4["lastSync"].get("visible") is True, f"Native view should show vmeg-core tab: {st4}"
                    page.screenshot(path=str(shot_dir / "04_vmeg_switched_light.png"))

                    # 5. Switch back to veeco & press Cmd+W (onNativeBrowserCloseTab) -> closes only veeco tab, vmeg-core tab survives!
                    page.evaluate(
                        """(veecoId) => {
                            line = veecoId;
                            if (typeof render === 'function') render();
                        }""",
                        veeco_id,
                    )
                    page.wait_for_function(
                        "() => document.querySelector('#apLiveUrlInput')?.value.includes('github.com')",
                        timeout=8000,
                    )
                    page.evaluate("() => window.onNativeBrowserCloseTab()")
                    page.wait_for_function("() => window.__VEECO_MOCK_SCOPE__.state.tabs.length === 1", timeout=5000)
                    surviving = page.evaluate("() => window.__VEECO_MOCK_SCOPE__.state.tabs.map(t => t.id)")
                    assert surviving == ["etab-vmeg-1"], f"Closing veeco tab should not touch vmeg-core tab: {surviving}"

                    assert not console_errors, f"Console/CSP errors: {console_errors}"
                    assert not page_errors, f"Page errors: {page_errors}"
                    browser.close()
            finally:
                httpd.shutdown()
                httpd.server_close()

    print(f"BROWSER_PROJECT_SCOPE_UI_OK shots={shot_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
