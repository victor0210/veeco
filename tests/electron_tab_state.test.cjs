'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

const {
  getLiveWebContents,
  inferLineFromTab,
  pruneDestroyedTabs,
  findReusableBlankTab,
  buildBrowserStateSnapshot,
  pickNextActiveTabId,
  resolveMenuCloseAction,
  resolveCloseShortcutAction,
  selectIdleTabsToReclaim,
} = require('../desktop/electron/tab_state');

function makeLiveTab(id, opts = {}) {
  let destroyed = Boolean(opts.destroyed);
  const wc = {
    isDestroyed: () => destroyed,
    getURL: () => {
      if (opts.throwOnRead) throw new Error('Object has been destroyed');
      return opts.url !== undefined ? opts.url : 'about:blank';
    },
    getTitle: () => {
      if (opts.throwOnRead) throw new Error('Object has been destroyed');
      return opts.title !== undefined ? opts.title : '';
    },
    isLoading: () => Boolean(opts.isLoading),
    isCurrentlyAudible: () => Boolean(opts.isAudible),
    navigationHistory: {
      canGoBack: () => Boolean(opts.canGoBack),
      canGoForward: () => Boolean(opts.canGoForward),
    },
  };
  return {
    id,
    target_id: opts.target_id || '',
    pendingUrl: opts.pendingUrl || '',
    group_id: opts.group_id || '',
    group_name: opts.group_name || '',
    group_color: opts.group_color || '',
    view: { webContents: wc },
    _markDestroyed: () => { destroyed = true; },
  };
}

test('getLiveWebContents safely rejects undefined, null, destroyed, and throwing views', () => {
  assert.equal(getLiveWebContents(null), null);
  assert.equal(getLiveWebContents({}), null);
  assert.equal(getLiveWebContents({ view: null }), null);
  assert.equal(getLiveWebContents({ view: { webContents: undefined } }), null);
  assert.equal(getLiveWebContents({ view: { webContents: {} } }), null);

  const throwingView = {
    view: {
      get webContents() {
        throw new Error('View disposed');
      },
    },
  };
  assert.equal(getLiveWebContents(throwingView), null);

  const dead = makeLiveTab('etab-dead', { destroyed: true });
  assert.equal(getLiveWebContents(dead), null);

  const live = makeLiveTab('etab-live', { url: 'http://localhost:3000/tools/live-translator/' });
  assert.ok(getLiveWebContents(live));
});

test('buildBrowserStateSnapshot prunes tabs whose webContents became undefined without throwing', () => {
  const tabs = new Map();
  const removedIds = [];

  // Exact production failure: disposed WebContentsView has webContents === undefined
  tabs.set('etab-1', { id: 'etab-1', view: { webContents: undefined }, pendingUrl: 'https://account.apple.com/' });
  // Destroyed webContents
  tabs.set('etab-2', makeLiveTab('etab-2', { destroyed: true, url: 'https://example.com/' }));
  // Healthy active/remaining tab
  tabs.set('etab-3', makeLiveTab('etab-3', {
    url: 'http://localhost:3000/tools/live-translator/',
    title: 'Live Translator',
    canGoBack: true,
    target_id: 'TID-3',
  }));

  const snap = buildBrowserStateSnapshot({
    tabsMap: tabs,
    activeTabId: 'etab-1',
    cdpPort: 9304,
    onRemove: (_entry, tid) => removedIds.push(tid),
  });

  assert.deepEqual(removedIds, ['etab-1', 'etab-2']);
  assert.deepEqual(Array.from(tabs.keys()), ['etab-3']);
  assert.equal(snap.activeTabId, 'etab-3');
  assert.equal(snap.state.active_tab_id, 'etab-3');
  assert.equal(snap.state.canGoBack, true);
  assert.equal(snap.state.canGoForward, false);
  assert.equal(snap.state.tabs.length, 1);
  assert.equal(snap.state.tabs[0].url, 'http://localhost:3000/tools/live-translator/');
  assert.equal(snap.state.tabs[0].title, 'Live Translator');
});

test('buildBrowserStateSnapshot prunes tabs that throw mid-read and handles all-dead maps cleanly', () => {
  const tabs = new Map();
  const removedIds = [];
  tabs.set('etab-throw', makeLiveTab('etab-throw', { throwOnRead: true }));
  tabs.set('etab-undef', { id: 'etab-undef', view: { webContents: undefined } });

  const snap = buildBrowserStateSnapshot({
    tabsMap: tabs,
    activeTabId: 'etab-throw',
    cdpPort: 9304,
    onRemove: (_entry, tid) => removedIds.push(tid),
  });

  assert.equal(tabs.size, 0);
  assert.deepEqual(removedIds.sort(), ['etab-throw', 'etab-undef']);
  assert.equal(snap.activeTabId, '');
  assert.equal(snap.state.active_tab_id, '');
  assert.deepEqual(snap.state.tabs, []);
  assert.equal(snap.state.canGoBack, false);
  assert.equal(snap.state.canGoForward, false);
  assert.equal(snap.state.isLoading, false);
});

test('pruneDestroyedTabs and findReusableBlankTab skip dead tabs safely', () => {
  const tabs = new Map();
  tabs.set('etab-dead', { id: 'etab-dead', view: { webContents: undefined }, group_id: 'grp_a' });
  tabs.set('etab-blank', makeLiveTab('etab-blank', { url: 'about:blank', group_id: 'grp_a' }));

  const blankByGroup = findReusableBlankTab(tabs, 'etab-dead', { groupId: 'grp_a' });
  assert.equal(blankByGroup?.id, 'etab-blank');

  const blankDefault = findReusableBlankTab(tabs, 'etab-dead');
  assert.equal(blankDefault?.id, 'etab-blank');

  const res = pruneDestroyedTabs(tabs, 'etab-dead');
  assert.equal(res.removed, true);
  assert.equal(res.activeTabId, 'etab-blank');
  assert.deepEqual(Array.from(tabs.keys()), ['etab-blank']);
});

test('Electron main.js, packaging, and frontend wiring enforce destroyed-tab cleanup and visible IPC errors', () => {
  const root = path.resolve(__dirname, '..');
  const mainJs = fs.readFileSync(path.join(root, 'desktop/electron/main.js'), 'utf8');
  const pkgJson = JSON.parse(fs.readFileSync(path.join(root, 'desktop/electron/package.json'), 'utf8'));
  const launcher = fs.readFileSync(path.join(root, 'scripts/veeco-electron'), 'utf8');
  const browserLiveJs = fs.readFileSync(path.join(root, 'static/browser_live.js'), 'utf8');

  assert.match(mainJs, /require\(['"]\.\/tab_state['"]\)/);
  assert.match(mainJs, /wc\.once\(['"]destroyed['"]/);
  assert.match(mainJs, /handleTabDestroyed/);
  assert.doesNotMatch(mainJs, /entry\.view\.webContents\./);
  assert.doesNotMatch(mainJs, /cur\.view\.webContents\./);
  assert.doesNotMatch(mainJs, /blankEntry\.view\.webContents\./);
  assert.doesNotMatch(mainJs, /activeEntry\.view\.webContents\./);
  assert.doesNotMatch(mainJs, /onlyEntry\.view\.webContents\./);
  assert.equal(pkgJson.build.files.includes('tab_state.js'), true);
  assert.match(launcher, /tab_state\.js/);
  assert.match(browserLiveJs, /native browser IPC failed/);
  assert.match(browserLiveJs, /_apLivePendingRetryUrl/);
});

test('pickNextActiveTabId selects adjacent tab on close', () => {
  assert.equal(pickNextActiveTabId(['t1', 't2', 't3', 't4'], 't4'), 't3');
  assert.equal(pickNextActiveTabId(['t1', 't2', 't3', 't4'], 't2'), 't3');
  assert.equal(pickNextActiveTabId(['t1', 't2', 't3', 't4'], 't1'), 't2');
  assert.equal(pickNextActiveTabId(['t1'], 't1'), '');
  assert.equal(pickNextActiveTabId(['t1', 't2'], 'missing'), 't1');
});

test('resolveCloseShortcutAction closes embedded browser tab before hiding Veeco main window', () => {
  const macCmdW = { type: 'keyDown', key: 'w', code: 'KeyW', meta: true, control: false, alt: false, shift: false };
  const macShiftCmdW = { type: 'keyDown', key: 'W', code: 'KeyW', meta: true, control: false, alt: false, shift: true };
  const macCtrlW = { type: 'keyDown', key: 'w', code: 'KeyW', meta: false, control: true, alt: false, shift: false };
  const macImeCmdW = { type: 'keyDown', key: 'Process', code: 'KeyW', meta: true, control: false, alt: false, shift: false };
  const linuxCtrlW = { type: 'keyDown', key: 'w', code: 'KeyW', meta: false, control: true, alt: false, shift: false };
  const linuxShiftCtrlW = { type: 'keyDown', key: 'W', code: 'KeyW', meta: false, control: true, alt: false, shift: true };

  // Focused in embedded browser WebContentsView: always close browser tab, never hide whole Veeco window
  assert.equal(
    resolveCloseShortcutAction({ input: macCmdW, platform: 'darwin', source: 'embedded-browser', browserVisible: true }),
    'close-embedded-tab',
  );
  assert.equal(
    resolveCloseShortcutAction({ input: macCmdW, platform: 'darwin', source: 'embedded-browser', browserVisible: false }),
    'close-embedded-tab',
  );
  // Focused in main window while embedded browser is visible: close browser tab
  assert.equal(
    resolveCloseShortcutAction({ input: macCmdW, platform: 'darwin', source: 'main', browserVisible: true, browserPaneVisible: true }),
    'close-embedded-tab',
  );
  // Focused in main window while renderer close-surface delegation is available: let renderer close right panel / file / review / modal first
  assert.equal(
    resolveCloseShortcutAction({ input: macCmdW, platform: 'darwin', source: 'main', browserVisible: false, browserPaneVisible: false, rendererCloseCapable: true }),
    'close-renderer-surface',
  );
  // Focused in main window while non-native browser pane / modal / start card is open (legacy fallback without rendererCloseCapable)
  assert.equal(
    resolveCloseShortcutAction({ input: macCmdW, platform: 'darwin', source: 'main', browserVisible: false, browserPaneVisible: true, rendererCloseCapable: false }),
    'close-renderer-browser-tab',
  );
  // Focused in main window with no browser pane and no renderer close handler: hide Veeco main window (VEECO-DESK-003)
  assert.equal(
    resolveCloseShortcutAction({ input: macCmdW, platform: 'darwin', source: 'main', browserVisible: false, browserPaneVisible: false, rendererCloseCapable: false }),
    'hide-window',
  );
  // Key auto-repeat must never dismiss the main window directly
  assert.equal(
    resolveCloseShortcutAction({
      input: { ...macCmdW, isAutoRepeat: true },
      platform: 'darwin',
      source: 'main',
      browserVisible: false,
      browserPaneVisible: false,
      rendererCloseCapable: false,
    }),
    'ignore',
  );
  assert.equal(
    resolveCloseShortcutAction({
      input: { ...macShiftCmdW, isAutoRepeat: true },
      platform: 'darwin',
      source: 'main',
      browserVisible: false,
      rendererCloseCapable: true,
    }),
    'ignore',
  );
  // IME key='Process' with physical KeyW still works
  assert.equal(
    resolveCloseShortcutAction({ input: macImeCmdW, platform: 'darwin', source: 'embedded-browser', browserVisible: true }),
    'close-embedded-tab',
  );
  // Shift+Cmd+W always hides main window directly
  assert.equal(
    resolveCloseShortcutAction({ input: macShiftCmdW, platform: 'darwin', source: 'embedded-browser', browserVisible: true }),
    'hide-window',
  );
  assert.equal(
    resolveCloseShortcutAction({ input: macShiftCmdW, platform: 'darwin', source: 'main', browserVisible: true, rendererCloseCapable: true }),
    'hide-window',
  );
  // macOS Ctrl+W must not be intercepted (preserves word-delete)
  assert.equal(
    resolveCloseShortcutAction({ input: macCtrlW, platform: 'darwin', source: 'main', browserVisible: false }),
    'none',
  );
  // Linux/Windows Ctrl+W and Ctrl+Shift+W
  assert.equal(
    resolveCloseShortcutAction({ input: linuxCtrlW, platform: 'linux', source: 'embedded-browser', browserVisible: true }),
    'close-embedded-tab',
  );
  assert.equal(
    resolveCloseShortcutAction({ input: linuxCtrlW, platform: 'linux', source: 'main', browserVisible: false, browserPaneVisible: false, rendererCloseCapable: true }),
    'close-renderer-surface',
  );
  assert.equal(
    resolveCloseShortcutAction({ input: linuxCtrlW, platform: 'linux', source: 'main', browserVisible: false, browserPaneVisible: false, rendererCloseCapable: false }),
    'hide-window',
  );
  assert.equal(
    resolveCloseShortcutAction({ input: linuxShiftCtrlW, platform: 'linux', source: 'embedded-browser', browserVisible: true }),
    'hide-window',
  );

  assert.equal(resolveMenuCloseAction({ browserVisible: true, rendererCloseCapable: true }), 'close-embedded-tab');
  assert.equal(resolveMenuCloseAction({ embeddedFocused: true, rendererCloseCapable: true }), 'close-embedded-tab');
  assert.equal(resolveMenuCloseAction({ browserVisible: false, browserPaneVisible: false, rendererCloseCapable: true }), 'close-renderer-surface');
  assert.equal(resolveMenuCloseAction({ browserVisible: false, browserPaneVisible: true, rendererCloseCapable: false }), 'close-renderer-browser-tab');
  assert.equal(resolveMenuCloseAction({ browserVisible: false, browserPaneVisible: false, embeddedFocused: false, rendererCloseCapable: false }), 'hide-window');
});

test('Electron main, preload, native_bridge, app, and browser_live wire Cmd+W right-panel/file/review/browser close', () => {
  const root = path.resolve(__dirname, '..');
  const mainJs = fs.readFileSync(path.join(root, 'desktop/electron/main.js'), 'utf8');
  const preloadJs = fs.readFileSync(path.join(root, 'desktop/electron/preload.js'), 'utf8');
  const bridgeJs = fs.readFileSync(path.join(root, 'static/native_bridge.js'), 'utf8');
  const appJs = fs.readFileSync(path.join(root, 'static/app.js'), 'utf8');
  const browserLiveJs = fs.readFileSync(path.join(root, 'static/browser_live.js'), 'utf8');

  assert.match(mainJs, /accelerator: 'CommandOrControl\+W'/);
  assert.match(mainJs, /accelerator: 'CommandOrControl\+Shift\+W'/);
  assert.match(mainJs, /closeActiveEmbeddedTabOrPanel/);
  assert.match(mainJs, /requestRendererCloseSurface/);
  assert.match(mainJs, /veeco:close-surface/);
  assert.match(mainJs, /veeco:close-surface-result/);
  assert.match(mainJs, /veeco:browser-close-panel/);
  assert.match(mainJs, /veeco:browser-close-tab/);
  assert.match(preloadJs, /veeco:close-surface/);
  assert.match(preloadJs, /veeco:close-surface-result/);
  assert.match(preloadJs, /replyCloseSurface/);
  assert.match(preloadJs, /veeco:browser-close-panel/);
  assert.match(preloadJs, /veeco:browser-close-tab/);
  assert.match(bridgeJs, /__apliotNativeCloseSurface/);
  assert.match(bridgeJs, /replyCloseSurface/);
  assert.match(bridgeJs, /browser-close-panel/);
  assert.match(bridgeJs, /browser-close-tab/);
  assert.match(appJs, /function handleNativeCloseSurface/);
  assert.match(appJs, /window\.onNativeCloseSurface\s*=\s*handleNativeCloseSurface/);
  assert.match(browserLiveJs, /function onNativeBrowserClosePanel/);
  assert.match(browserLiveJs, /async function onNativeBrowserCloseTab/);
});

test('inferLineFromTab, findReusableBlankTab, and buildBrowserStateSnapshot isolate tabs by project line', () => {
  assert.equal(inferLineFromTab({ line: 'aaaaaaaaaaaaaaaaaaaaaaaa' }), 'aaaaaaaaaaaaaaaaaaaaaaaa');
  assert.equal(inferLineFromTab({ group_name: 'antigravity:bbbbbbbbbbbbbbbbbbbb' }), 'bbbbbbbbbbbbbbbbbbbb');
  assert.equal(inferLineFromTab({ group_name: 'codex:personal' }), 'personal');
  assert.equal(inferLineFromTab({ group_name: 'project:veeco-line' }), 'veeco-line');
  assert.equal(inferLineFromTab({ group_name: 'antigravity:apple-enroll' }), '');

  const tabs = new Map();
  tabs.set('etab-other', makeLiveTab('etab-other', {
    url: 'about:blank',
    group_id: 'grp_antigravity_bbbbbbbbbbbbbbbb',
    group_name: 'antigravity:bbbbbbbbbbbbbbbbbbbb',
  }));
  // Requesting a blank tab for project veeco must NOT reuse demo-core's blank tab
  const reusedWrong = findReusableBlankTab(tabs, 'etab-other', { line: 'aaaaaaaaaaaaaaaaaaaaaaaa' });
  assert.equal(reusedWrong, null);

  // Adding an untagged blank tab allows project veeco to reuse it
  tabs.set('etab-free', makeLiveTab('etab-free', { url: 'about:blank' }));
  const reusedFree = findReusableBlankTab(tabs, 'etab-other', { line: 'aaaaaaaaaaaaaaaaaaaaaaaa' });
  assert.equal(reusedFree?.id, 'etab-free');

  const snap = buildBrowserStateSnapshot({ tabsMap: tabs, activeTabId: 'etab-other', cdpPort: 9304 });
  const otherSnap = snap.state.tabs.find(t => t.id === 'etab-other');
  assert.equal(otherSnap?.line, 'bbbbbbbbbbbbbbbbbbbb');
});

test('selectIdleTabsToReclaim evicts stale blank, idle TTL, and LRU over-cap tabs while protecting active/audible/hot tabs', () => {
  const now = 1_000_000_000;
  const tabs = new Map();
  const addTab = (id, url, extra = {}) => {
    const t = makeLiveTab(id, { url, isLoading: extra.isLoading, isAudible: extra.isAudible });
    t.createdAt = extra.createdAt ?? extra.lastActiveAt ?? (now - 10_000);
    t.lastActiveAt = extra.lastActiveAt ?? t.createdAt;
    t.lastAgentTouchAt = extra.lastAgentTouchAt ?? 0;
    tabs.set(id, t);
  };

  addTab('active', 'https://docs.example.com', { lastActiveAt: now - 3600_000 });
  addTab('audible', 'https://music.example.com', { lastActiveAt: now - 3600_000, isAudible: true });
  addTab('loading', 'https://slow.example.com', { lastActiveAt: now - 3600_000, isLoading: true });
  addTab('agent-hot', 'https://agent.example.com', { lastActiveAt: now - 3600_000, lastAgentTouchAt: now - 30_000 });
  addTab('stale-blank', 'about:blank', { lastActiveAt: now - 5 * 60_000 });
  addTab('idle-old', 'https://old.example.com', { lastActiveAt: now - 20 * 60_000 });
  addTab('ephemeral', 'http://127.0.0.1:58715/', { lastActiveAt: now - 60_000 });
  addTab('recent-1', 'https://recent1.example.com', { lastActiveAt: now - 40_000 });
  addTab('recent-2', 'https://recent2.example.com', { lastActiveAt: now - 20_000 });

  const res = selectIdleTabsToReclaim(tabs, 'active', {
    nowMs: now,
    maxLiveTabs: 6,
    idleMs: 15 * 60_000,
    staleBlankMs: 2 * 60_000,
    agentGraceMs: 2 * 60_000,
  });

  // Protected tabs must never be evicted
  assert.ok(!res.tabIds.includes('active'));
  assert.ok(!res.tabIds.includes('audible'));
  assert.ok(!res.tabIds.includes('loading'));
  assert.ok(!res.tabIds.includes('agent-hot'));
  // Expired idle + stale blank must be reclaimed first
  assert.equal(res.reasons['stale-blank'], 'stale_blank');
  assert.equal(res.reasons['idle-old'], 'idle_ttl');
  // Remaining = 7 > maxLiveTabs(6) -> ephemeral localhost tab evicted before recent normal tabs
  assert.equal(res.reasons['ephemeral'], 'lru_cap');
  assert.ok(!res.tabIds.includes('recent-1'));
  assert.ok(!res.tabIds.includes('recent-2'));

  // Never evict the last live tab
  const single = new Map();
  const only = makeLiveTab('only', { url: 'about:blank' });
  only.lastActiveAt = now - 3600_000;
  single.set('only', only);
  assert.deepEqual(selectIdleTabsToReclaim(single, 'other', { nowMs: now }).tabIds, []);
});
