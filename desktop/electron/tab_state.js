'use strict';

function getLiveWebContents(entry) {
  if (!entry || !entry.view) return null;
  let wc = null;
  try {
    wc = entry.view.webContents;
  } catch {
    return null;
  }
  if (!wc || typeof wc.isDestroyed !== 'function') return null;
  try {
    if (wc.isDestroyed()) return null;
  } catch {
    return null;
  }
  return wc;
}

function safeWebContentsUrl(wc, fallback = '') {
  if (!wc || typeof wc.getURL !== 'function') return String(fallback || '');
  try {
    const raw = wc.getURL();
    if (raw && raw !== 'about:blank') return raw;
    return String(fallback || raw || '');
  } catch {
    return String(fallback || '');
  }
}

function pruneDestroyedTabs(tabsMap, activeTabId, onRemove) {
  let removed = false;
  for (const [tid, entry] of Array.from(tabsMap.entries())) {
    if (!getLiveWebContents(entry)) {
      tabsMap.delete(tid);
      removed = true;
      if (typeof onRemove === 'function') {
        try { onRemove(entry, tid); } catch {}
      }
    }
  }
  let nextActiveId = activeTabId || '';
  if (!nextActiveId || !tabsMap.has(nextActiveId)) {
    nextActiveId = tabsMap.keys().next().value || '';
  }
  return { removed, activeTabId: nextActiveId };
}

function inferLineFromTab(entry) {
  if (!entry || typeof entry !== 'object') return '';
  const explicit = String(entry.line || '').trim();
  if (explicit) return explicit;
  const gName = String(entry.group_name || '').trim();
  const colonIdx = gName.indexOf(':');
  if (colonIdx > 0) {
    const prefix = gName.slice(0, colonIdx).trim().toLowerCase();
    const suffix = gName.slice(colonIdx + 1).trim();
    if (suffix) {
      if (suffix.toLowerCase() === 'personal') return 'personal';
      if (prefix === 'line' || prefix === 'project') return suffix;
      if (/^[0-9a-f]{12,32}$/i.test(suffix)) return suffix;
    }
  }
  return '';
}

function findReusableBlankTab(tabsMap, activeTabId, opts = {}) {
  const groupId = String(opts?.groupId || '').trim();
  const line = String(opts?.line || '').trim();
  if (groupId) {
    for (const cur of tabsMap.values()) {
      const wc = getLiveWebContents(cur);
      if (!wc) continue;
      if (cur.group_id !== groupId) continue;
      const curU = safeWebContentsUrl(wc, cur.pendingUrl || '');
      if (!curU || curU === 'about:blank') return cur;
    }
    return null;
  }

  const lineCompatible = cur => {
    if (!line) return true;
    const curLine = inferLineFromTab(cur);
    if (curLine) return curLine === line;
    if (cur.group_id || cur.group_name) return false;
    return true;
  };

  const activeEntry = activeTabId ? tabsMap.get(activeTabId) : null;
  const activeWc = getLiveWebContents(activeEntry);
  if (activeEntry && activeWc && lineCompatible(activeEntry)) {
    const curU = safeWebContentsUrl(activeWc, activeEntry.pendingUrl || '');
    if (!curU || curU === 'about:blank') return activeEntry;
  }

  if (line) {
    for (const cur of tabsMap.values()) {
      const wc = getLiveWebContents(cur);
      if (!wc || !lineCompatible(cur)) continue;
      const curU = safeWebContentsUrl(wc, cur.pendingUrl || '');
      if (!curU || curU === 'about:blank') return cur;
    }
    return null;
  }

  const liveEntries = [];
  for (const cur of tabsMap.values()) {
    if (getLiveWebContents(cur)) liveEntries.push(cur);
  }
  if (liveEntries.length === 1) {
    const onlyEntry = liveEntries[0];
    const onlyWc = getLiveWebContents(onlyEntry);
    const curU = safeWebContentsUrl(onlyWc, onlyEntry.pendingUrl || '');
    if (!curU || curU === 'about:blank') return onlyEntry;
  }
  return null;
}

function buildBrowserStateSnapshot({ tabsMap, activeTabId = '', cdpPort = 9304, onRemove } = {}) {
  const pruned = pruneDestroyedTabs(tabsMap, activeTabId, onRemove);
  let nextActiveId = pruned.activeTabId;
  const list = [];

  for (const [tid, entry] of Array.from(tabsMap.entries())) {
    const wc = getLiveWebContents(entry);
    if (!wc) {
      tabsMap.delete(tid);
      if (typeof onRemove === 'function') {
        try { onRemove(entry, tid); } catch {}
      }
      continue;
    }
    let rawUrl = '';
    let title = '';
    let isLoading = false;
    try {
      rawUrl = typeof wc.getURL === 'function' ? String(wc.getURL() || '') : '';
      title = typeof wc.getTitle === 'function' ? String(wc.getTitle() || '') : '';
      isLoading = typeof wc.isLoading === 'function' ? Boolean(wc.isLoading()) : false;
    } catch {
      tabsMap.delete(tid);
      if (typeof onRemove === 'function') {
        try { onRemove(entry, tid); } catch {}
      }
      continue;
    }
    const url = (rawUrl && rawUrl !== 'about:blank') ? rawUrl : (entry.pendingUrl || 'about:blank');
    list.push({
      id: entry.id,
      target_id: entry.target_id || '',
      title: title || (url === 'about:blank' ? '新标签页' : url),
      url,
      line: inferLineFromTab(entry),
      group_id: entry.group_id || '',
      group_name: entry.group_name || '',
      group_color: entry.group_color || '',
      isLoading,
    });
  }

  const activeEntry = (nextActiveId && tabsMap.get(nextActiveId)) || tabsMap.values().next().value || null;
  nextActiveId = activeEntry ? activeEntry.id : '';
  const activeWc = getLiveWebContents(activeEntry);

  let canGoBack = false;
  let canGoForward = false;
  let activeLoading = false;
  if (activeWc) {
    try {
      const nav = activeWc.navigationHistory;
      canGoBack = Boolean(nav && typeof nav.canGoBack === 'function' && nav.canGoBack());
      canGoForward = Boolean(nav && typeof nav.canGoForward === 'function' && nav.canGoForward());
      activeLoading = typeof activeWc.isLoading === 'function' ? Boolean(activeWc.isLoading()) : false;
    } catch {}
  }

  return {
    activeTabId: nextActiveId,
    state: {
      mode: 'native',
      engine: 'electron_chromium',
      cdpPort,
      cdpUrl: `http://127.0.0.1:${cdpPort}`,
      tabs: list,
      active_tab_id: nextActiveId,
      canGoBack,
      canGoForward,
      isLoading: activeLoading,
    },
  };
}

function pickNextActiveTabId(tabIdsBeforeClose, closedTabId) {
  const ids = Array.isArray(tabIdsBeforeClose)
    ? tabIdsBeforeClose
    : Array.from(tabIdsBeforeClose || []);
  const closed = String(closedTabId || '');
  const idx = ids.indexOf(closed);
  const remaining = ids.filter(id => id !== closed);
  if (!remaining.length) return '';
  if (idx < 0) return remaining[0];
  return remaining[Math.min(idx, remaining.length - 1)];
}

function resolveMenuCloseAction({
  browserVisible = false,
  browserPaneVisible = false,
  embeddedFocused = false,
  rendererCloseCapable = false,
} = {}) {
  if (embeddedFocused || browserVisible) return 'close-embedded-tab';
  if (rendererCloseCapable) return 'close-renderer-surface';
  if (browserPaneVisible) return 'close-renderer-browser-tab';
  return 'hide-window';
}

function resolveCloseShortcutAction({
  input,
  platform = process.platform,
  source = 'main',
  browserVisible = false,
  browserPaneVisible = false,
  rendererCloseCapable = false,
} = {}) {
  if (!input || input.type !== 'keyDown' || input.alt) return 'none';
  const mod = platform === 'darwin'
    ? (Boolean(input.meta) && !input.control)
    : (Boolean(input.control) && !input.meta);
  if (!mod) return 'none';
  const key = String(input.key || '').toLowerCase();
  const code = String(input.code || '');
  if (key !== 'w' && code !== 'KeyW') return 'none';
  if (input.shift) return input.isAutoRepeat ? 'ignore' : 'hide-window';
  if (source === 'embedded-browser') return 'close-embedded-tab';
  const action = resolveMenuCloseAction({
    browserVisible,
    browserPaneVisible,
    embeddedFocused: false,
    rendererCloseCapable,
  });
  if (input.isAutoRepeat && action === 'hide-window') return 'ignore';
  return action;
}

const DEFAULT_MAX_LIVE_TABS = 8;
const DEFAULT_IDLE_TAB_RECLAIM_MS = 15 * 60 * 1000;
const DEFAULT_STALE_BLANK_RECLAIM_MS = 2 * 60 * 1000;
const DEFAULT_AGENT_GRACE_MS = 2 * 60 * 1000;

function isEphemeralLocalUrl(rawUrl) {
  const s = String(rawUrl || '').trim();
  if (!s) return false;
  try {
    const u = new URL(s);
    if (u.hostname !== '127.0.0.1' && u.hostname !== 'localhost') return false;
    const port = Number(u.port || 0);
    return port >= 30000;
  } catch {
    return false;
  }
}

function selectIdleTabsToReclaim(tabsMap, activeTabId = '', opts = {}) {
  if (!tabsMap || typeof tabsMap.entries !== 'function') {
    return { tabIds: [], reasons: {} };
  }
  const nowMs = Number.isFinite(Number(opts.nowMs)) ? Number(opts.nowMs) : Date.now();
  const maxLiveTabs = Math.max(2, Number(opts.maxLiveTabs || DEFAULT_MAX_LIVE_TABS));
  const idleMs = Math.max(30 * 1000, Number(opts.idleMs || DEFAULT_IDLE_TAB_RECLAIM_MS));
  const staleBlankMs = Math.max(15 * 1000, Number(opts.staleBlankMs || DEFAULT_STALE_BLANK_RECLAIM_MS));
  const agentGraceMs = Math.max(0, Number(opts.agentGraceMs ?? DEFAULT_AGENT_GRACE_MS));
  const protectedSet = opts.protectedTabIds instanceof Set
    ? opts.protectedTabIds
    : new Set(Array.isArray(opts.protectedTabIds) ? opts.protectedTabIds : []);

  const liveEntries = [];
  for (const [tid, entry] of tabsMap.entries()) {
    const wc = getLiveWebContents(entry);
    if (!wc) continue;
    liveEntries.push({ tid, entry, wc });
  }
  if (liveEntries.length <= 1) {
    return { tabIds: [], reasons: {} };
  }

  const eligible = [];
  for (const { tid, entry, wc } of liveEntries) {
    if (tid === activeTabId || protectedSet.has(tid)) continue;
    let isLoading = false;
    let isAudible = false;
    try {
      if (typeof wc.isLoading === 'function') isLoading = Boolean(wc.isLoading());
      if (typeof wc.isCurrentlyAudible === 'function') isAudible = Boolean(wc.isCurrentlyAudible());
    } catch {}
    if (isLoading || isAudible) continue;

    const agentTouchAt = Number(entry.lastAgentTouchAt || 0);
    if (agentTouchAt > 0 && (nowMs - agentTouchAt) < agentGraceMs) continue;

    const url = safeWebContentsUrl(wc, entry.pendingUrl || '');
    const isBlank = !url || url === 'about:blank';
    const isEphemeral = !isBlank && isEphemeralLocalUrl(url);
    const lastTouchAt = Math.max(
      Number(entry.lastActiveAt || 0),
      agentTouchAt,
      Number(entry.createdAt || 0),
    );
    const idleFor = lastTouchAt > 0 ? Math.max(0, nowMs - lastTouchAt) : 0;
    eligible.push({ tid, isBlank, isEphemeral, lastTouchAt, idleFor });
  }

  const chosen = [];
  const chosenSet = new Set();
  const reasons = {};
  let remainingLive = liveEntries.length;

  const mark = (item, reason) => {
    if (remainingLive <= 1 || chosenSet.has(item.tid)) return;
    chosenSet.add(item.tid);
    chosen.push(item.tid);
    reasons[item.tid] = reason;
    remainingLive -= 1;
  };

  // 1. Reclaim expired idle tabs & stale blank tabs first (oldest first)
  const byOldest = [...eligible].sort((a, b) => a.lastTouchAt - b.lastTouchAt);
  for (const item of byOldest) {
    if (item.isBlank && item.idleFor >= staleBlankMs) {
      mark(item, 'stale_blank');
    } else if (item.idleFor >= idleMs) {
      mark(item, 'idle_ttl');
    }
  }

  // 2. Enforce LRU live-tab cap: blank -> ephemeral test localhost -> oldest background tab
  if (remainingLive > maxLiveTabs) {
    const rest = eligible
      .filter(it => !chosenSet.has(it.tid))
      .sort((a, b) => {
        const pA = a.isBlank ? 0 : (a.isEphemeral ? 1 : 2);
        const pB = b.isBlank ? 0 : (b.isEphemeral ? 1 : 2);
        if (pA !== pB) return pA - pB;
        return a.lastTouchAt - b.lastTouchAt;
      });
    for (const item of rest) {
      if (remainingLive <= maxLiveTabs) break;
      mark(item, 'lru_cap');
    }
  }

  return { tabIds: chosen, reasons };
}

module.exports = {
  DEFAULT_MAX_LIVE_TABS,
  DEFAULT_IDLE_TAB_RECLAIM_MS,
  DEFAULT_STALE_BLANK_RECLAIM_MS,
  DEFAULT_AGENT_GRACE_MS,
  getLiveWebContents,
  safeWebContentsUrl,
  inferLineFromTab,
  pruneDestroyedTabs,
  findReusableBlankTab,
  buildBrowserStateSnapshot,
  pickNextActiveTabId,
  resolveMenuCloseAction,
  resolveCloseShortcutAction,
  selectIdleTabsToReclaim,
};
