'use strict';
function annotationCount(n) {
  return globalThis.ApliotI18n?.getLocale() === 'en' ? `${n} saved` : `已标 ${n} 处`;
}
function browserUiText(source) { return globalThis.ApliotI18n?.label?.(source) ?? source; }

let _apLiveSlot = 'shared';
let _apLiveMode = 'cdp';
let _apLiveEngine = 'pool';
let _apLiveGroupFilter = '';
let _apLiveProjectScope = 'project';
let _apLiveLastProjectLine = '';
let _apLiveAutoActivatingTabId = '';
const _apLiveClientTabLines = new Map();
const _apLiveProjectLastTab = new Map();
let _apLiveFrameIsPng = false;
let _apExtState = { connected: false, client_count: 0, clients: [], groups: [], tabs: [], recent_actions: [], extension_dir: '' };
let _apExtActiveGroup = '个人';
let _apExtPreview = null;
let _apLiveNativeState = { mode: 'native', tabs: [], active_tab_id: '', canGoBack: false, canGoForward: false, isLoading: false };
let _apLiveOverlayObs = null;
let _apLiveHostMode = 'inline';
let _apLiveMeta = { available: true, slots: [], line_slots: {}, shared_slot: 'shared', slot_scope: 'shared', default_bg_mode: 'headless', ext_bridge: null };
let _apLiveTaskCtx = null;
let _apLivePointer = null;
let _apLiveTouch = null;
let _apLiveLastMoveAt = 0;
let _apLiveLastHoverAt = 0;
let _apLiveInputQueue = Promise.resolve();
let _apLiveSyncTimer = null;
let _apLiveStarting = false;
let _apLiveError = '';
let _apLivePendingRetryUrl = '';
let _apLiveOpenSeq = 0;
let _apLiveOpening = false;
let _apLiveShowImeBar = false;
let _apLiveComposing = false;
let _apLiveResizeObs = null;
let _apLiveResizeTimer = 0;
let _apLiveLastViewport = { w: 0, h: 0 };
let _apLiveWheelTimer = 0;
let _apLiveWheelPending = null;
let _apLiveWheelInFlight = false;
let _apLiveSelfHealAt = 0;
let _apLiveWs = null;
let _apLiveWsSlot = '';
let _apLiveWsActive = false;
let _apLiveQuality = 'smooth';
let _apLivePendingFrame = null;
let _apLiveLastFrame = null;
let _apLiveDecoding = false;
let _apLiveCanvasW = 1280;
let _apLiveCanvasH = 820;
let _apLiveFpsCount = 0;
let _apLiveFpsLastAt = 0;
let _apLiveFps = 0;
let _apLiveAnnActive = false;
let _apLiveAnnPins = [];
let _apLiveAnnActivePinId = '';
let _apLiveAnnPinSeq = 0;
let _apLiveAnnHover = null;
let _apLiveAnnHoverInFlight = false;
let _apLiveAnnLastInspectAt = 0;
let _apLiveAnnDrag = null;
let _apLiveAnnPassthrough = false;
let _apLiveAnnBusy = false;

const _AP_LIVE_SLOT_NAMES = {
  antigravity: 'Antigravity',
  codex: 'Codex',
  deepseek: 'DeepSeek',
  claude: 'Claude Code',
  shared: 'Veeco 共享真浏览器',
};

const _AP_LIVE_QUICK_GROUPS = [
  { name: 'AGY', agent: 'antigravity', color: 'blue' },
  { name: 'Codex', agent: 'codex', color: 'green' },
  { name: 'Claude', agent: 'claude', color: 'purple' },
  { name: '个人', agent: '', color: 'amber' },
];

const _AP_LIVE_QUICK_LINKS = [
  { label: 'Bing', url: 'https://www.bing.com' },
  { label: '百度', url: 'https://www.baidu.com' },
  { label: 'GitHub', url: 'https://github.com' },
  { label: 'Google', url: 'https://www.google.com' },
  { label: '本地 Veeco', url: 'http://127.0.0.1:8765' },
];

function liveSlotDisplayName(slotId, short = false) {
  const s = String(slotId || '').trim().toLowerCase();
  if (s.startsWith('line_')) {
    const metaSlot = (_apLiveMeta?.slots || []).find(x => x.slot === s);
    if (metaSlot?.label) {
      return short ? String(metaSlot.label).replace(/\s*(专属)?浏览器$/, '') : metaSlot.label;
    }
    const rawLineId = s.slice(5);
    const lObj = (typeof data !== 'undefined' && Array.isArray(data?.lines))
      ? data.lines.find(l => String(l.id || '').toLowerCase() === rawLineId || String(l.id || '').toLowerCase().replace(/[^a-z0-9_-]+/g, '_') === rawLineId)
      : null;
    if (lObj?.name) return short ? lObj.name : `${lObj.name} 浏览器`;
    return short ? rawLineId : `${rawLineId} 浏览器`;
  }
  if (short && s === 'antigravity') return 'AGY';
  if (short && s === 'claude') return 'Claude';
  if (short && s === 'shared') return '共享真浏览器';
  return _AP_LIVE_SLOT_NAMES[s] || slotId || browserUiText('浏览器');
}

function resolveLineSlotId(lineId) {
  const lid = String(lineId || '').trim();
  if (lid && _apLiveMeta?.line_slots && _apLiveMeta.line_slots[lid]) {
    return _apLiveMeta.line_slots[lid];
  }
  const slug = lid.toLowerCase().replace(/[^a-z0-9_-]+/g, '_').replace(/^[_-]+|[_-]+$/g, '');
  return `line_${(slug || 'personal').slice(0, 26)}`;
}

function _currentBrowserSlotScope() {
  const raw = String(
    _apLiveMeta?.slot_scope
    || (typeof data !== 'undefined' ? (data?.browser_pool?.slot_scope || data?.ui_prefs?.browser_slot_scope) : '')
    || 'shared'
  ).trim().toLowerCase();
  return ['shared', 'line', 'agent'].includes(raw) ? raw : 'shared';
}

function _slotHasNonBlankTab(slotObj) {
  if (!slotObj || !slotObj.running) return false;
  if (Array.isArray(slotObj.tabs) && slotObj.tabs.length) {
    return slotObj.tabs.some(tb => {
      const u = String(tb?.url || '').trim();
      return Boolean(u && u !== 'about:blank');
    });
  }
  return Number(slotObj.tabs_count || 0) > 0;
}

function resolveDefaultBrowserSlot() {
  if (_apLiveTaskCtx?.slot) return String(_apLiveTaskCtx.slot).trim().toLowerCase();
  const poolSlots = Array.isArray(_apLiveMeta?.slots) && _apLiveMeta.slots.length
    ? _apLiveMeta.slots
    : (Array.isArray(typeof data !== 'undefined' ? data?.browser_pool?.slots : null) ? data.browser_pool.slots : []);
  const scope = _currentBrowserSlotScope();
  const activeLine = typeof resolveActiveProjectLine === 'function'
    ? resolveActiveProjectLine()
    : (typeof line !== 'undefined' ? String(line || '') : '');
  const lineSlotId = activeLine ? resolveLineSlotId(activeLine) : '';
  const lineSlotObj = lineSlotId ? poolSlots.find(s => s.slot === lineSlotId) : null;
  const sharedSlotObj = poolSlots.find(s => s.slot === 'shared');
  if (scope === 'line' && lineSlotId) {
    if (lineSlotObj?.running) return lineSlotId;
    if (sharedSlotObj && _slotHasNonBlankTab(sharedSlotObj)) return 'shared';
    return lineSlotId;
  }
  if (lineSlotObj && _slotHasNonBlankTab(lineSlotObj) && !(sharedSlotObj && _slotHasNonBlankTab(sharedSlotObj))) {
    return lineSlotId;
  }
  if (sharedSlotObj?.running) return 'shared';
  return _apLiveMeta?.shared_slot || 'shared';
}

function isNativeBrowserCapable() {
  return Boolean(typeof window !== 'undefined' && window.apliotNative?.isNative && window.apliotNative?.capabilities?.embeddedBrowser);
}

function isElectronChromiumCapable() {
  return Boolean(isNativeBrowserCapable() && window.apliotNative?.capabilities?.embeddedChromiumCdp);
}

function stopNativeOverlayObserver() {
  if (_apLiveOverlayObs) {
    try { _apLiveOverlayObs.disconnect(); } catch {}
    _apLiveOverlayObs = null;
  }
}

function _isNativeOverlayBlocked() {
  if (typeof document === 'undefined') return true;
  if (document.querySelector('dialog[open]')) return true;
  const sm = document.getElementById('settingsModalRoot');
  if (sm && !sm.hidden) return true;
  if (document.getElementById('apOverviewPopover')) return true;
  if (document.getElementById('apTaskIslandPopover')) return true;
  if (document.getElementById('apSettingsQuickMenu')) return true;
  if (document.getElementById('apBrowserOverlay')) return true;
  if (document.getElementById('apLiveMenu') || document.getElementById('apItemMenu') || document.getElementById('apOrgMenu') || document.getElementById('apSessionMenu') || document.getElementById('apMsgActionsMenu')) return true;
  if (document.getElementById('apPopover')?.classList?.contains('is-open')) return true;
  if (document.getElementById('apPreviewCard')?.classList?.contains('is-open')) return true;
  return false;
}

function _isBrowserPaneVisiblyActive() {
  if (typeof document === 'undefined') return false;
  if (document.getElementById('apBrowserOverlay')) return true;
  if (_isNativeOverlayBlocked()) return false;
  return Boolean(
    typeof ctxPanelMode !== 'undefined'
    && ctxPanelMode === 'browser'
    && typeof isCtxPanelOpen === 'function'
    && isCtxPanelOpen()
  );
}

let _apLiveLastNativeSyncKey = '';
let _apLiveLastNativeSyncAt = 0;
let _apLiveNativeSyncTimer = 0;

function _flushNativeBrowserSync(payload) {
  const paneVisible = payload.paneVisible !== undefined
    ? Boolean(payload.paneVisible)
    : (Boolean(payload.visible) || _isBrowserPaneVisiblyActive());
  const nextPayload = { ...payload, paneVisible };
  const key = nextPayload.visible
    ? `1:${Math.round(nextPayload.x)},${Math.round(nextPayload.y)},${Math.round(nextPayload.width)},${Math.round(nextPayload.height)}`
    : `0:${paneVisible ? 1 : 0}`;
  if (key === _apLiveLastNativeSyncKey) return;
  _apLiveLastNativeSyncKey = key;
  _apLiveLastNativeSyncAt = Date.now();
  window.apliotNative.browserSync(nextPayload).catch(() => {});
}

function _currentBrowserProjectLine() {
  if (_apLiveTaskCtx?.line) return String(_apLiveTaskCtx.line).trim();
  if (typeof resolveActiveProjectLine === 'function') {
    return String(resolveActiveProjectLine() || '').trim();
  }
  return typeof line === 'string' ? line.trim() : '';
}

function _browserProjectDisplayName(lineId) {
  const lid = String(lineId || '').trim();
  if (!lid) return '';
  if (typeof data !== 'undefined' && Array.isArray(data?.lines)) {
    const found = data.lines.find(l => l && (l.id === lid || (lid.length >= 12 && String(l.id || '').startsWith(lid))));
    if (found?.name) return String(found.name);
  }
  if (lid === 'personal') return browserUiText('个人工作');
  return lid.length > 14 ? lid.slice(0, 12) : lid;
}

function _canonicalizeLineId(rawId) {
  const s = String(rawId || '').trim();
  if (!s) return '';
  if (typeof data !== 'undefined' && Array.isArray(data?.lines)) {
    const exact = data.lines.find(l => l && l.id === s);
    if (exact) return exact.id;
    if (s.length >= 12) {
      const pref = data.lines.find(l => l && String(l.id || '').startsWith(s));
      if (pref) return pref.id;
    }
  }
  return s;
}

function _resolveTabProjectLine(tab) {
  if (!tab || typeof tab !== 'object') return '';
  const explicit = String(tab.line || '').trim();
  if (explicit) return _canonicalizeLineId(explicit);
  const tid = String(tab.id || '').trim();
  const targetId = String(tab.target_id || '').trim();
  if (tid && _apLiveClientTabLines.has(tid)) return _canonicalizeLineId(_apLiveClientTabLines.get(tid));
  if (targetId && _apLiveClientTabLines.has(targetId)) return _canonicalizeLineId(_apLiveClientTabLines.get(targetId));

  const gName = String(tab.group_name || '').trim();
  const colonIdx = gName.indexOf(':');
  if (colonIdx > 0) {
    const prefix = gName.slice(0, colonIdx).trim().toLowerCase();
    const suffix = gName.slice(colonIdx + 1).trim();
    if (suffix) {
      if (suffix.toLowerCase() === 'personal') return 'personal';
      if (prefix === 'line' || prefix === 'project') return _canonicalizeLineId(suffix);
      if (/^[0-9a-f]{12,32}$/i.test(suffix)) return _canonicalizeLineId(suffix);
      if (typeof data !== 'undefined' && Array.isArray(data?.lines)) {
        const hit = data.lines.find(l => l && (l.id === suffix || (suffix.length >= 12 && String(l.id || '').startsWith(suffix))));
        if (hit) return hit.id;
      }
    }
  }

  const gId = String(tab.group_id || '').trim().toLowerCase();
  if (gId && typeof data !== 'undefined' && Array.isArray(data?.lines)) {
    for (const l of data.lines) {
      const lid = String(l?.id || '').trim().toLowerCase();
      if (!lid) continue;
      if (lid === 'personal') {
        if (gId.endsWith('_personal') || gId === 'grp_personal') return 'personal';
        continue;
      }
      const probe = lid.length >= 16 ? lid.slice(0, 16) : lid;
      if (probe.length >= 6 && gId.includes(probe)) return l.id;
    }
  }
  return '';
}

function _linesMatch(a, b) {
  const x = String(a || '').trim();
  const y = String(b || '').trim();
  if (!x || !y) return false;
  if (x === y) return true;
  if (x.length >= 12 && y.startsWith(x)) return true;
  if (y.length >= 12 && x.startsWith(y)) return true;
  return false;
}

function _tabBelongsToProject(tab, activeLine) {
  const cleanLine = String(activeLine || '').trim();
  if (!cleanLine) return true;
  const ownerLine = _resolveTabProjectLine(tab);
  if (ownerLine) return _linesMatch(ownerLine, cleanLine);
  if (tab && (tab.group_id || tab.group_name)) return false;
  return true;
}

function _recordClientTabLine(tabOrState, lineId, prevTabIds = null) {
  const cleanLine = String(lineId || '').trim();
  if (!cleanLine || !tabOrState) return;
  if (Array.isArray(tabOrState.tabs)) {
    const tabsArr = tabOrState.tabs;
    let target = null;
    if (prevTabIds instanceof Set) {
      target = tabsArr.find(tb => tb && tb.id && !prevTabIds.has(tb.id)) || null;
    }
    if (!target && tabOrState.active_tab_id) {
      target = tabsArr.find(tb => tb && tb.id === tabOrState.active_tab_id) || null;
    }
    if (target) _recordClientTabLine(target, cleanLine);
    return;
  }
  if (tabOrState.id) {
    _apLiveClientTabLines.set(String(tabOrState.id), cleanLine);
    _apLiveProjectLastTab.set(cleanLine, String(tabOrState.id));
  }
  if (tabOrState.target_id) {
    _apLiveClientTabLines.set(String(tabOrState.target_id), cleanLine);
  }
}

function _resolveVisibleBrowserTabs(allTabs, rawActiveTabId, opts = {}) {
  const list = Array.isArray(allTabs) ? allTabs : [];
  const activeLine = opts.activeLine !== undefined
    ? String(opts.activeLine || '').trim()
    : _currentBrowserProjectLine();
  const scope = opts.scope || _apLiveProjectScope;
  const filterByProject = Boolean(scope === 'project' && activeLine && _apLiveEngine === 'pool');

  const projectTabs = activeLine ? list.filter(tb => _tabBelongsToProject(tb, activeLine)) : list;
  const otherTabs = activeLine ? list.filter(tb => !_tabBelongsToProject(tb, activeLine)) : [];
  let visibleTabs = filterByProject ? projectTabs : list;
  if (_apLiveEngine === 'pool' && _apLiveGroupFilter) {
    visibleTabs = visibleTabs.filter(tb => tb.group_id === _apLiveGroupFilter);
  }

  let visibleActiveTab = null;
  if (rawActiveTabId) {
    visibleActiveTab = visibleTabs.find(tb => tb.id === rawActiveTabId) || null;
  }
  if (!visibleActiveTab && activeLine) {
    const remembered = _apLiveProjectLastTab.get(activeLine);
    if (remembered) visibleActiveTab = visibleTabs.find(tb => tb.id === remembered) || null;
  }
  if (!visibleActiveTab) {
    visibleActiveTab = visibleTabs.find(tb => tb.url && tb.url !== 'about:blank') || visibleTabs[0] || null;
  }
  if (visibleActiveTab && activeLine && _tabBelongsToProject(visibleActiveTab, activeLine)) {
    _apLiveProjectLastTab.set(activeLine, visibleActiveTab.id);
  }
  const activeBelongsToVisible = Boolean(visibleActiveTab && rawActiveTabId && visibleActiveTab.id === rawActiveTabId);
  return {
    activeLine,
    scope: filterByProject ? 'project' : 'all',
    filterByProject,
    allTabs: list,
    visibleTabs,
    visibleActiveTab,
    activeBelongsToVisible,
    otherTabsCount: otherTabs.length,
    totalTabsCount: list.length,
  };
}

function _buildStartCardContent(viewState, slotShort, cur) {
  if (_apLiveTaskCtx?.taskId) {
    return {
      title: `当前任务尚未在「${slotShort}」打开网页`,
      hint: `当前槽位（${cur?.slot || _apLiveSlot}${cur?.port ? ` :${cur.port}` : ''}）暂无活动页面。可在上方输入网址或切换槽位；若非登录/验证阻塞，点右上角交回继续即可。`,
      showAllBtn: false,
      totalTabsCount: viewState.totalTabsCount,
    };
  }
  const projName = _browserProjectDisplayName(viewState.activeLine);
  if (viewState.filterByProject && viewState.otherTabsCount > 0) {
    return {
      title: projName ? `「${projName}」暂无打开的网页` : '当前项目暂无打开的网页',
      hint: `其他项目有 ${viewState.otherTabsCount} 个标签页正在后台运行，已按项目隔离防串台。`,
      showAllBtn: true,
      totalTabsCount: viewState.totalTabsCount,
    };
  }
  return {
    title: '在上方输入网址开始浏览',
    hint: '在此登录的网页状态可直接供 Agent 协助处理任务。',
    showAllBtn: false,
    totalTabsCount: viewState.totalTabsCount,
  };
}

function _updateStartCardDom(root, viewState, slotShort, cur) {
  const startCard = root?.querySelector('.ap-live-start-card');
  if (!startCard) return;
  const activeTab = viewState.visibleActiveTab;
  const isBlank = !activeTab?.url || activeTab.url === 'about:blank';
  startCard.hidden = !isBlank;
  const copy = _buildStartCardContent(viewState, slotShort, cur);
  const titleEl = startCard.querySelector('strong');
  if (titleEl && titleEl.textContent !== copy.title) titleEl.textContent = copy.title;
  const hintEl = startCard.querySelector('.hint');
  if (hintEl && hintEl.textContent !== copy.hint) hintEl.textContent = copy.hint;
  let allWrap = startCard.querySelector('.ap-live-start-scope-act');
  if (copy.showAllBtn) {
    if (!allWrap) {
      allWrap = document.createElement('div');
      allWrap.className = 'ap-live-start-scope-act';
      startCard.appendChild(allWrap);
    }
    const label = `查看全部标签页 (${copy.totalTabsCount})`;
    let btn = allWrap.querySelector('[data-live-scope-view="all"]');
    if (!btn) {
      btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'ap-live-quick-chip is-scope-all';
      btn.dataset.liveScopeView = 'all';
      allWrap.appendChild(btn);
    }
    if (btn.textContent !== label) btn.textContent = label;
    allWrap.hidden = false;
  } else if (allWrap) {
    allWrap.hidden = true;
  }
}

function syncNativeEmbeddedBrowserFrame(opts = {}) {
  if (!isNativeBrowserCapable()) return;
  const immediate = Boolean(opts && opts.immediate);
  const host = document.getElementById('apLiveNativeHost');
  const startCard = host?.querySelector?.('.ap-live-start-card');
  const viewState = _resolveVisibleBrowserTabs(_apLiveNativeState.tabs || [], _apLiveNativeState.active_tab_id);
  const hasVisiblePage = Boolean(
    viewState.visibleActiveTab
    && viewState.visibleActiveTab.url
    && viewState.visibleActiveTab.url !== 'about:blank'
    && (!viewState.filterByProject || viewState.activeBelongsToVisible)
  );
  const shouldShow = Boolean(
    _apLiveMode === 'native'
    && _apLiveHostMode === 'inline'
    && typeof ctxPanelMode !== 'undefined'
    && ctxPanelMode === 'browser'
    && typeof isCtxPanelOpen === 'function'
    && isCtxPanelOpen()
    && !_apLiveStarting
    && !_apLiveError
    && !_isNativeOverlayBlocked()
    && host
    && hasVisiblePage
    && (!startCard || startCard.hidden)
  );
  if (!shouldShow) {
    if (_apLiveNativeSyncTimer) { clearTimeout(_apLiveNativeSyncTimer); _apLiveNativeSyncTimer = 0; }
    _flushNativeBrowserSync({ visible: false });
    return;
  }
  const r = host.getBoundingClientRect();
  if (!r || r.width < 40 || r.height < 40) {
    if (_apLiveNativeSyncTimer) { clearTimeout(_apLiveNativeSyncTimer); _apLiveNativeSyncTimer = 0; }
    _flushNativeBrowserSync({ visible: false });
    return;
  }
  const maximized = typeof isCtxMaximized === 'function' && isCtxMaximized();
  const insetL = maximized ? 8 : 0;
  const payload = {
    visible: true,
    x: r.left + insetL,
    y: r.top,
    width: Math.max(40, r.width - insetL),
    height: r.height,
    cornerRadius: 0,
  };
  const isResizing = Boolean(typeof document !== 'undefined' && document.body?.classList?.contains('is-resizing-pane'));
  if (!immediate && isResizing) {
    const elapsed = Date.now() - _apLiveLastNativeSyncAt;
    if (elapsed >= 20) {
      if (_apLiveNativeSyncTimer) { clearTimeout(_apLiveNativeSyncTimer); _apLiveNativeSyncTimer = 0; }
      _flushNativeBrowserSync(payload);
    } else if (!_apLiveNativeSyncTimer) {
      _apLiveNativeSyncTimer = setTimeout(() => {
        _apLiveNativeSyncTimer = 0;
        syncNativeEmbeddedBrowserFrame({ immediate: true });
      }, Math.max(8, 20 - elapsed));
    }
    return;
  }
  if (_apLiveNativeSyncTimer) { clearTimeout(_apLiveNativeSyncTimer); _apLiveNativeSyncTimer = 0; }
  _flushNativeBrowserSync(payload);
}

function ensureNativeOverlayObserver() {
  if (!isNativeBrowserCapable() || typeof MutationObserver !== 'function' || typeof document === 'undefined') return;
  if (_apLiveOverlayObs) return;
  _apLiveOverlayObs = new MutationObserver(() => {
    if (_apLiveMode !== 'native') return;
    if (typeof requestAnimationFrame === 'function') requestAnimationFrame(() => syncNativeEmbeddedBrowserFrame());
    else syncNativeEmbeddedBrowserFrame();
  });
  _apLiveOverlayObs.observe(document.body, {
    childList: true,
    subtree: true,
    attributes: true,
    attributeFilter: ['open', 'class', 'hidden'],
  });
}

function _ensureAlignedNativeActiveTab(viewState) {
  if (_apLiveMode !== 'native' || !isNativeBrowserCapable()) return false;
  if (!viewState?.filterByProject || !viewState.visibleActiveTab || viewState.activeBelongsToVisible) return false;
  const wantId = String(viewState.visibleActiveTab.id || '');
  if (!wantId || _apLiveAutoActivatingTabId === wantId) return true;
  _apLiveAutoActivatingTabId = wantId;
  window.apliotNative.browserActivateTab(wantId)
    .then(st => {
      if (_apLiveAutoActivatingTabId === wantId) _apLiveAutoActivatingTabId = '';
      if (st) _applyNativeBrowserState(st);
    })
    .catch(() => {
      if (_apLiveAutoActivatingTabId === wantId) _apLiveAutoActivatingTabId = '';
    });
  return true;
}

function _applyNativeBrowserState(state) {
  if (!state || typeof state !== 'object') return;
  _apLiveNativeState = {
    mode: 'native',
    tabs: Array.isArray(state.tabs) ? state.tabs : [],
    active_tab_id: String(state.active_tab_id || ''),
    canGoBack: Boolean(state.canGoBack),
    canGoForward: Boolean(state.canGoForward),
    isLoading: Boolean(state.isLoading),
  };
  if (_apLiveMode !== 'native') return;
  if (_apLiveError) {
    _apLiveError = '';
    _apLivePendingRetryUrl = '';
    renderBrowserLiveView();
    syncNativeEmbeddedBrowserFrame({ immediate: true });
    return;
  }
  const viewState = _resolveVisibleBrowserTabs(_apLiveNativeState.tabs, _apLiveNativeState.active_tab_id);
  const activeTab = viewState.visibleActiveTab;
  const isInline = _apLiveHostMode === 'inline';
  if (isInline) {
    renderBrowserTitlebarTabs();
  } else {
    const tabsWrap = document.querySelector('#apBrowserOverlay .ap-live-tabs');
    if (tabsWrap) tabsWrap.innerHTML = _buildBrowserTabsInnerHtml(false, _apLiveNativeState.tabs, activeTab, viewState);
  }
  const root = liveHostRoot();
  if (!root) return;
  const urlInp = root.querySelector('#apLiveUrlInput');
  if (urlInp && document.activeElement !== urlInp) {
    const nextUrl = activeTab?.url && activeTab.url !== 'about:blank' ? activeTab.url : '';
    if (urlInp.value !== nextUrl) urlInp.value = nextUrl;
  }
  const canOperate = Boolean(activeTab);
  const backBtn = root.querySelector('[data-live-act="back"]');
  if (backBtn) backBtn.disabled = !canOperate || !_apLiveNativeState.canGoBack;
  const fwdBtn = root.querySelector('[data-live-act="forward"]');
  if (fwdBtn) fwdBtn.disabled = !canOperate || !_apLiveNativeState.canGoForward;
  const reloadBtn = root.querySelector('[data-live-act="reload"]');
  if (reloadBtn) reloadBtn.disabled = !canOperate;
  const isElectronCdp = isElectronChromiumCapable();
  _updateStartCardDom(root, viewState, isElectronCdp ? '内置 Chromium' : '原生极速', currentLiveSlotMeta());
  _syncAnnotateButtonUi();
  if (_apLiveHostMode === 'inline' && typeof refreshContextSideHead === 'function') {
    refreshContextSideHead();
  }
  _ensureAlignedNativeActiveTab(viewState);
  syncNativeEmbeddedBrowserFrame();
}

function stopBrowserLiveSync() {
  if (_apLiveSyncTimer) {
    clearInterval(_apLiveSyncTimer);
    _apLiveSyncTimer = null;
  }
}

function stopBrowserResizeObserver() {
  if (_apLiveResizeTimer) {
    clearTimeout(_apLiveResizeTimer);
    _apLiveResizeTimer = 0;
  }
  if (_apLiveResizeObs) {
    try { _apLiveResizeObs.disconnect(); } catch {}
    _apLiveResizeObs = null;
  }
}

function closeBrowserLiveMenu() {
  const m = document.getElementById('apLiveMenu');
  if (m) m.remove();
}

function clearBrowserWheelState() {
  if (_apLiveWheelTimer) {
    clearTimeout(_apLiveWheelTimer);
    _apLiveWheelTimer = 0;
  }
  _apLiveWheelPending = null;
}

function stopBrowserWs() {
  const ws = _apLiveWs;
  _apLiveWs = null;
  _apLiveWsSlot = '';
  _apLiveWsActive = false;
  _apLivePendingFrame = null;
  _apLiveLastFrame = null;
  _apLiveFrameIsPng = false;
  _apLiveDecoding = false;
  _apLiveFpsCount = 0;
  _apLiveFpsLastAt = 0;
  _apLiveFps = 0;
  if (ws) {
    try { ws.onopen = ws.onmessage = ws.onerror = ws.onclose = null; ws.close(); } catch {}
  }
}

function _updateLiveFpsBadge() {
  const pill = document.getElementById('apLiveFpsPill');
  if (!pill) return;
  const cur = currentLiveSlotMeta();
  if (cur?.mode === 'visible') {
    pill.textContent = '前台真窗口';
    pill.classList.remove('is-live');
    return;
  }
  const prefix = cur?.mode === 'headed_bg' ? '真有头' : '后台';
  if (_apLiveWsActive) {
    if (_apLiveFrameIsPng) {
      pill.textContent = `${prefix} · HD`;
    } else {
      pill.textContent = _apLiveFps > 0 ? `${prefix} · ${_apLiveFps}fps` : `${prefix} · WS`;
    }
    pill.classList.add('is-live');
  } else {
    pill.textContent = prefix;
    pill.classList.remove('is-live');
  }
}

function _activateMjpegFallback(slot, vp) {
  const root = liveHostRoot();
  const img = root?.querySelector('#apLiveStreamImg');
  const canvas = root?.querySelector('#apLiveCanvas');
  if (canvas) canvas.hidden = true;
  if (img) {
    img.hidden = false;
    if (!img.getAttribute('src')) {
      img.src = `/api/browser/stream/${encodeURIComponent(slot)}?w=${vp.width}&h=${vp.height}&dpr=${vp.dpr}&t=${Date.now()}`;
    }
  }
  _updateLiveFpsBadge();
}

function _drainCanvasFrame() {
  if (_apLiveDecoding || !_apLivePendingFrame) return;
  const item = _apLivePendingFrame;
  _apLivePendingFrame = null;
  const canvas = document.getElementById('apLiveCanvas');
  if (!canvas || typeof createImageBitmap !== 'function') return;
  _apLiveDecoding = true;
  createImageBitmap(item.blob)
    .then(bmp => {
      const target = document.getElementById('apLiveCanvas');
      if (target) {
        if (target.width !== bmp.width || target.height !== bmp.height) {
          target.width = bmp.width;
          target.height = bmp.height;
        }
        _apLiveCanvasW = item.fw || bmp.width || 1280;
        _apLiveCanvasH = item.fh || bmp.height || 820;
        const ctx = target.getContext('2d', { alpha: false });
        if (ctx) ctx.drawImage(bmp, 0, 0);
        if (target.hidden) target.hidden = false;
        const img = document.getElementById('apLiveStreamImg');
        if (img && !img.hidden) {
          img.hidden = true;
          img.removeAttribute('src');
        }
        _apLiveWsActive = true;
        const nowMs = performance.now();
        _apLiveFpsCount += 1;
        if (!_apLiveFpsLastAt) _apLiveFpsLastAt = nowMs;
        else if (nowMs - _apLiveFpsLastAt >= 1000) {
          _apLiveFps = Math.round((_apLiveFpsCount * 1000) / (nowMs - _apLiveFpsLastAt));
          _apLiveFpsCount = 0;
          _apLiveFpsLastAt = nowMs;
          _updateLiveFpsBadge();
        }
      }
      bmp.close();
    })
    .catch(() => {})
    .finally(() => {
      _apLiveDecoding = false;
      if (_apLivePendingFrame) {
        if (typeof requestAnimationFrame === 'function') requestAnimationFrame(_drainCanvasFrame);
        else _drainCanvasFrame();
      }
    });
}

function connectBrowserWs(slot, vp) {
  stopBrowserWs();
  if (typeof WebSocket === 'undefined' || typeof createImageBitmap !== 'function' || typeof location === 'undefined') {
    _activateMjpegFallback(slot, vp);
    return;
  }
  const proto = location.protocol === 'https:' ? 'wss:' : 'ws:';
  const wsUrl = `${proto}//${location.host}/api/browser/ws/${encodeURIComponent(slot)}?w=${vp.width}&h=${vp.height}&dpr=${vp.dpr}&q=${encodeURIComponent(_apLiveQuality)}`;
  let ws = null;
  try {
    ws = new WebSocket(wsUrl);
  } catch {
    _activateMjpegFallback(slot, vp);
    return;
  }
  ws.binaryType = 'arraybuffer';
  _apLiveWs = ws;
  _apLiveWsSlot = slot;
  const fallbackTimer = setTimeout(() => {
    if (_apLiveWs === ws && !_apLiveWsActive) {
      _activateMjpegFallback(slot, vp);
    }
  }, 1400);

  ws.onmessage = ev => {
    if (_apLiveWs !== ws) return;
    if (typeof ev.data === 'string') {
      try {
        const msg = JSON.parse(ev.data);
        if (msg?.type === 'slot' && msg.slot) syncBrowserLiveChrome(msg.slot);
        else if (msg?.type === 'quality' && msg.mode) _apLiveQuality = msg.mode;
      } catch {}
      return;
    }
    if (ev.data instanceof ArrayBuffer && ev.data.byteLength > 12) {
      clearTimeout(fallbackTimer);
      const dv = new DataView(ev.data);
      const fw = dv.getUint16(4, false);
      const fh = dv.getUint16(6, false);
      const bytes = new Uint8Array(ev.data, 8);
      const isPng = bytes.length >= 4 && bytes[0] === 0x89 && bytes[1] === 0x50 && bytes[2] === 0x4E && bytes[3] === 0x47;
      const fmtChanged = _apLiveFrameIsPng !== isPng;
      _apLiveFrameIsPng = isPng;
      const blob = new Blob([bytes], { type: isPng ? 'image/png' : 'image/jpeg' });
      _apLiveLastFrame = { blob, fw, fh };
      _apLivePendingFrame = _apLiveLastFrame;
      if (fmtChanged) _updateLiveFpsBadge();
      if (!_apLiveDecoding) {
        if (typeof requestAnimationFrame === 'function') requestAnimationFrame(_drainCanvasFrame);
        else _drainCanvasFrame();
      }
    }
  };
  ws.onerror = () => {
    clearTimeout(fallbackTimer);
    if (_apLiveWs === ws && !_apLiveWsActive) {
      _activateMjpegFallback(slot, vp);
    }
  };
  ws.onclose = () => {
    clearTimeout(fallbackTimer);
    if (_apLiveWs === ws) {
      const wasActive = _apLiveWsActive;
      _apLiveWs = null;
      _apLiveWsActive = false;
      _updateLiveFpsBadge();
      if (!wasActive) _activateMjpegFallback(slot, vp);
    }
  };
}

function detachBrowserLiveStream() {
  resetBrowserAnnotateState({ notifyNative: true });
  stopBrowserWs();
  stopBrowserLiveSync();
  stopBrowserResizeObserver();
  stopNativeOverlayObserver();
  clearBrowserWheelState();
  closeBrowserLiveMenu();
  _apLivePointer = null;
  _apLiveTouch = null;
  const img = document.getElementById('apLiveStreamImg');
  if (img) img.removeAttribute('src');
  if (isNativeBrowserCapable()) {
    if (_apLiveNativeSyncTimer) { clearTimeout(_apLiveNativeSyncTimer); _apLiveNativeSyncTimer = 0; }
    _apLiveLastNativeSyncKey = '';
    window.apliotNative.browserSync({ visible: false, paneVisible: false }).catch(() => {});
  }
}

function closeBrowserLiveModal() {
  detachBrowserLiveStream();
  _apLiveTaskCtx = null;
  const ov = document.getElementById('apBrowserOverlay');
  if (ov) ov.remove();
  if (_apLiveHostMode === 'modal') _apLiveHostMode = 'inline';
}

function liveHostRoot() {
  return _apLiveHostMode === 'modal'
    ? document.getElementById('apBrowserOverlay')
    : document.getElementById('ctxPaneBrowser');
}

function liveTabsListEl() {
  if (_apLiveHostMode === 'modal') {
    return document.querySelector('#apBrowserOverlay .ap-live-tabs-list');
  }
  return document.querySelector('#tbBrowserSlot .ap-live-tabs-list')
    || document.querySelector('#ctxPaneBrowser .ap-live-tabs-list');
}

function measureLiveStageViewport() {
  const stage = liveHostRoot()?.querySelector('#apLiveStage');
  const r = stage?.getBoundingClientRect?.();
  let w = Math.round(r?.width || 0);
  let h = Math.round(r?.height || 0);
  if (w < 100 || h < 100) {
    const panel = document.getElementById('contextSidePanel');
    const pr = panel?.getBoundingClientRect?.();
    w = Math.round(pr?.width || 520);
    h = Math.round((pr?.height || 780) - 110);
  }
  w = Math.max(360, Math.min(2560, w));
  h = Math.max(320, Math.min(1440, h));
  const dpr = Math.min(2, Math.max(1, Number((typeof window !== 'undefined' && window.devicePixelRatio) || 1)));
  return { width: w, height: h, dpr: Math.round(dpr * 100) / 100 };
}

async function fetchBrowserPoolSlots() {
  const res = await api('/api/browser/slots');
  _apLiveMeta = res || { available: true, slots: [] };
  if (res && res.ext_bridge && typeof res.ext_bridge === 'object') {
    _apExtState = res.ext_bridge;
  }
  return _apLiveMeta;
}

async function fetchExtBridgeStatus() {
  const res = await api('/api/browser/ext/status');
  if (res && typeof res === 'object') _apExtState = res;
  return _apExtState;
}

async function runExtBridgeAction(action, params = {}) {
  const res = await api('/api/browser/ext/action', { action, params });
  if (res?.ext_bridge) _apExtState = res.ext_bridge;
  return res?.result || {};
}

function _drawExtSnapshotToCanvas() {
  if (!_apExtPreview || !_apExtPreview.base64) return;
  const cvs = document.getElementById('apExtSnapCanvas');
  if (!cvs || typeof createImageBitmap !== 'function') return;
  try {
    const bin = atob(_apExtPreview.base64);
    const arr = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i += 1) arr[i] = bin.charCodeAt(i);
    const blob = new Blob([arr], { type: 'image/png' });
    createImageBitmap(blob).then(bmp => {
      const target = document.getElementById('apExtSnapCanvas');
      if (target) {
        target.width = bmp.width;
        target.height = bmp.height;
        const ctx = target.getContext('2d', { alpha: false });
        if (ctx) ctx.drawImage(bmp, 0, 0);
      }
      bmp.close();
    }).catch(() => {});
  } catch {}
}

function currentLiveSlotMeta() {
  const slots = Array.isArray(_apLiveMeta?.slots) ? _apLiveMeta.slots : [];
  return slots.find(s => s.slot === _apLiveSlot) || slots[0] || null;
}

function browserLiveRenderedRect(surface) {
  if (!surface) return null;
  const r = surface.getBoundingClientRect();
  if (!r.width || !r.height) return null;
  const cur = currentLiveSlotMeta();
  const isCanvas = surface.tagName === 'CANVAS';
  const nw = isCanvas
    ? Number(surface.width || _apLiveCanvasW || cur?.viewport_w || 1280)
    : Number(surface.naturalWidth || cur?.viewport_w || 1280);
  const nh = isCanvas
    ? Number(surface.height || _apLiveCanvasH || cur?.viewport_h || 820)
    : Number(surface.naturalHeight || cur?.viewport_h || 820);
  let vw = isCanvas ? Number(_apLiveCanvasW || cur?.viewport_w || nw) : nw;
  let vh = isCanvas ? Number(_apLiveCanvasH || cur?.viewport_h || nh) : nh;
  if (!isCanvas && cur?.viewport_w && cur?.viewport_h && surface.naturalWidth && surface.naturalHeight) {
    const curRatio = cur.viewport_w / cur.viewport_h;
    const imgRatioRaw = surface.naturalWidth / surface.naturalHeight;
    if (Math.abs(curRatio - imgRatioRaw) < 0.02 && surface.naturalWidth > cur.viewport_w * 1.1) {
      vw = Number(cur.viewport_w);
      vh = Number(cur.viewport_h);
    }
  }
  const boxRatio = r.width / r.height;
  const imgRatio = nw / nh;
  let rw = r.width;
  let rh = r.height;
  let rx = r.left;
  let ry = r.top;
  if (Math.abs(boxRatio - imgRatio) > 0.002) {
    if (boxRatio > imgRatio) {
      rw = r.height * imgRatio;
      rx = r.left + (r.width - rw) / 2;
    } else {
      rh = r.width / imgRatio;
      ry = r.top + (r.height - rh) / 2;
    }
  }
  return { left: rx, top: ry, width: rw, height: rh, vw, vh };
}

function browserLivePoint(ev, imgOverride) {
  const canvas = document.getElementById('apLiveCanvas');
  const img = document.getElementById('apLiveStreamImg');
  const surface = imgOverride || ((_apLiveWsActive && canvas && !canvas.hidden) ? canvas : (img && !img.hidden ? img : (canvas || img)));
  const rr = browserLiveRenderedRect(surface);
  if (!rr || !rr.width || !rr.height) return { rx: 0.5, ry: 0.5, x: 640, y: 410, outside: false };
  const cx = Number(ev?.clientX ?? rr.left + rr.width / 2);
  const cy = Number(ev?.clientY ?? rr.top + rr.height / 2);
  const outside = cx < rr.left || cx > rr.left + rr.width || cy < rr.top || cy > rr.top + rr.height;
  const rx = Math.max(0, Math.min(1, (cx - rr.left) / rr.width));
  const ry = Math.max(0, Math.min(1, (cy - rr.top) / rr.height));
  return {
    rx,
    ry,
    x: Math.round(rx * rr.vw),
    y: Math.round(ry * rr.vh),
    outside,
  };
}

function syncBrowserLiveChrome(updatedSlot) {
  if (!updatedSlot || updatedSlot.slot !== _apLiveSlot) return;
  const slots = Array.isArray(_apLiveMeta?.slots) ? _apLiveMeta.slots : [];
  const idx = slots.findIndex(s => s.slot === updatedSlot.slot);
  if (idx >= 0) slots[idx] = updatedSlot;
  else slots.push(updatedSlot);

  const root = liveHostRoot();
  const viewState = _resolveVisibleBrowserTabs(updatedSlot.tabs || [], updatedSlot.active_tab_id);
  const activeTab = viewState.visibleActiveTab;
  if (_apLiveHostMode === 'inline') {
    renderBrowserTitlebarTabs();
  } else {
    const tabsWrap = document.querySelector('#apBrowserOverlay .ap-live-tabs');
    if (tabsWrap) tabsWrap.innerHTML = _buildBrowserTabsInnerHtml(false, updatedSlot.tabs || [], activeTab, viewState);
  }
  if (!root) return;
  const urlInp = root.querySelector('#apLiveUrlInput');
  if (urlInp && document.activeElement !== urlInp) {
    const nextUrl = activeTab?.url && activeTab.url !== 'about:blank' ? activeTab.url : '';
    if (urlInp.value !== nextUrl) urlInp.value = nextUrl;
  }
  _updateStartCardDom(root, viewState, liveSlotDisplayName(updatedSlot.slot, true), updatedSlot);
  _syncAnnotateButtonUi();
  if (_apLiveHostMode === 'inline' && typeof refreshContextSideHead === 'function') {
    refreshContextSideHead();
  }
}

function sendLiveInputFast(payload) {
  if (_apLiveWs && _apLiveWs.readyState === WebSocket.OPEN && _apLiveWsSlot === (payload.slot || _apLiveSlot)) {
    try {
      _apLiveWs.send(JSON.stringify({ type: 'input', payload }));
      return Promise.resolve({ ok: true, via: 'ws' });
    } catch {}
  }
  return enqueueLiveInput(payload);
}

function enqueueLiveInput(payload) {
  _apLiveInputQueue = _apLiveInputQueue
    .then(() => api('/api/browser/input', payload))
    .then(res => {
      if (res?.slot) syncBrowserLiveChrome(res.slot);
      return res;
    })
    .catch(() => null);
  return _apLiveInputQueue;
}

function flashLiveRipple(ev) {
  const wrap = document.getElementById('apLiveViewportWrap');
  if (!wrap) return;
  const wr = wrap.getBoundingClientRect();
  const dot = document.createElement('span');
  dot.className = 'ap-live-ripple';
  dot.style.left = Math.round(ev.clientX - wr.left) + 'px';
  dot.style.top = Math.round(ev.clientY - wr.top) + 'px';
  wrap.appendChild(dot);
  setTimeout(() => dot.remove(), 420);
}

function _resolveLiveTabsState(isInline) {
  const isNativeMode = _apLiveMode === 'native' && isInline && isNativeBrowserCapable();
  const slots = Array.isArray(_apLiveMeta.slots) ? _apLiveMeta.slots : [];
  let cur = slots.find(s => s.slot === _apLiveSlot) || slots[0] || { slot: _apLiveSlot, label: liveSlotDisplayName(_apLiveSlot), running: false, tabs: [] };
  if (cur?.slot) _apLiveSlot = cur.slot;
  const tabsSource = isNativeMode ? (_apLiveNativeState.tabs || []) : (cur.tabs || []);
  const activeTabId = isNativeMode ? _apLiveNativeState.active_tab_id : cur.active_tab_id;
  const viewState = _resolveVisibleBrowserTabs(tabsSource, activeTabId);
  const activeTab = viewState.visibleActiveTab;
  return { isNativeMode, cur, tabsSource, activeTab, viewState };
}

function _grpColorClass(color) {
  const c = String(color || '').trim().toLowerCase();
  if (['blue', 'green', 'amber', 'yellow', 'purple', 'rose', 'pink', 'cyan', 'slate', 'grey', 'orange', 'red'].includes(c)) {
    return `is-${c}`;
  }
  return 'is-blue';
}

function _buildBrowserScopeToggleHtml(viewState) {
  if (_apLiveEngine !== 'pool' || !viewState?.activeLine) return '';
  const isAll = viewState.scope === 'all';
  const projName = _browserProjectDisplayName(viewState.activeLine) || browserUiText('当前项目');
  const projCount = viewState.totalTabsCount - viewState.otherTabsCount;
  const allBadge = !isAll && viewState.otherTabsCount > 0
    ? `<span class="ap-live-scope-cnt is-has-other">${viewState.otherTabsCount}</span>`
    : (isAll && viewState.totalTabsCount > 0 ? `<span class="ap-live-scope-cnt">${viewState.totalTabsCount}</span>` : '');
  return `<div class="ap-live-scope-seg" role="tablist" aria-label="标签页过滤范围">
      <button type="button" class="ap-live-scope-btn ${!isAll ? 'is-active' : ''}" role="tab" aria-selected="${!isAll ? 'true' : 'false'}" data-live-scope-view="project" title="仅显示「${esc(projName)}」项目的标签页（${projCount} 页）">${browserUiText('当前')}</button>
      <button type="button" class="ap-live-scope-btn ${isAll ? 'is-active' : ''}" role="tab" aria-selected="${isAll ? 'true' : 'false'}" data-live-scope-view="all" title="显示全部项目的浏览器标签页（共 ${viewState.totalTabsCount} 页${viewState.otherTabsCount > 0 ? `，含其他项目 ${viewState.otherTabsCount} 页` : ''}）">${browserUiText('全部')}${allBadge}</button>
    </div>`;
}

function _buildBrowserTabsListHtml(tabsSource, activeTab, viewStateOverride = null) {
  const viewState = viewStateOverride || _resolveVisibleBrowserTabs(tabsSource, activeTab?.id || '');
  const filtered = viewState.visibleTabs;
  const showProjTag = viewState.scope === 'all' && Boolean(viewState.activeLine);
  return filtered.map(tb => {
    const gDot = tb.group_color ? `<i class="ap-grp-dot ${_grpColorClass(tb.group_color)}" title="${esc(tb.group_name || '')}"></i>` : '';
    const ownerLine = _resolveTabProjectLine(tb);
    const ownerName = ownerLine ? _browserProjectDisplayName(ownerLine) : '';
    const isOtherProj = Boolean(ownerLine && viewState.activeLine && !_linesMatch(ownerLine, viewState.activeLine));
    const projBadge = showProjTag && ownerName
      ? `<span class="ap-tab-proj ${isOtherProj ? 'is-other' : ''}" title="所属项目：${esc(ownerName)}">${esc(ownerName)}</span>`
      : '';
    const lease = tb.lease;
    const leaseTag = lease?.state === 'paused_captcha'
      ? '<span class="ap-tab-badge is-warn" title="命中验证码/登录拦截，等待人工接管">验证</span>'
      : (lease?.active ? `<span class="ap-tab-badge" title="租约持有者 ${esc(lease.owner || '')} · gen ${esc(lease.generation || 1)}">锁</span>` : '');
    const tabTitle = (ownerName ? `[${ownerName}] ` : '') + (tb.title || tb.url || '新标签页');
    return `<div class="ap-live-tab ${tb.id === activeTab?.id ? 'is-active' : ''}">
        ${gDot}
        ${projBadge}
        <button type="button" class="ap-live-tab-btn truncate" data-live-tab="${esc(tb.id)}" title="${esc(tabTitle)}">${esc(tb.title || tb.url || '新标签页')}</button>
        ${leaseTag}
        <button type="button" class="ap-live-tab-x" data-live-closetab="${esc(tb.id)}" aria-label="关闭标签页">×</button>
      </div>`;
  }).join('')
    + `<button type="button" class="ap-live-newtab" data-live-act="new_tab" title="${browserUiText('新建标签页')}" aria-label="${browserUiText('新建标签页')}">＋</button>`;
}

function _buildBrowserTabsInnerHtml(isInline, tabsSource, activeTab, viewStateOverride = null) {
  const viewState = viewStateOverride || _resolveVisibleBrowserTabs(tabsSource, activeTab?.id || '');
  const scopeSegHtml = _buildBrowserScopeToggleHtml(viewState);
  const inlineHeaderActs = isInline ? `<div class="ap-live-tabs-acts">
      <button type="button" class="tb-btn" data-ctx-tab="home" data-tip="返回项目概览与文件" data-tip-pos="bottom" aria-label="返回项目概览与文件">${ICONS.folder}</button>
      <button type="button" class="tb-btn" data-live-cmd="popout" data-tip="弹出独立大窗口" data-tip-pos="bottom" aria-label="弹出独立大窗口">${ICONS.expand}</button>
      <button type="button" class="tb-btn is-active" data-cmd="tbrightpanel" data-tip="收起右侧面板 (⇧⌘B)" data-tip-pos="bottom" aria-label="收起右侧面板" aria-pressed="true">${ICONS.sidebar}</button>
    </div>` : '';
  return `${scopeSegHtml}<div class="ap-live-tabs-list">${_buildBrowserTabsListHtml(tabsSource, activeTab, viewState)}</div>${inlineHeaderActs}`;
}

function renderBrowserTitlebarTabs() {
  if (typeof document === 'undefined') return;
  const slotEl = document.getElementById('tbBrowserSlot');
  if (!slotEl) return;
  const show = Boolean(
    typeof ctxPanelMode !== 'undefined'
    && ctxPanelMode === 'browser'
    && typeof isCtxPanelOpen === 'function'
    && isCtxPanelOpen()
  );
  if (!show) {
    slotEl.hidden = true;
    slotEl.innerHTML = '';
    return;
  }
  const { tabsSource, activeTab, viewState } = _resolveLiveTabsState(true);
  slotEl.hidden = false;
  slotEl.innerHTML = _buildBrowserTabsInnerHtml(true, tabsSource, activeTab, viewState);
}

function _buildExtConsoleHtml() {
  const ext = _apExtState || { connected: false, groups: [], tabs: [], recent_actions: [], extension_dir: '' };
  if (!ext.connected) {
    const dirText = ext.extension_dir || 'extensions/veeco-tab-bridge';
    return `<div class="ap-ext-console">
      <div class="ap-ext-setup-card">
        <div class="ap-ext-head">
          <strong>${browserUiText('本机')} Chrome 标签组引擎未连接</strong>
          <span class="ap-ext-pill"><i class="ap-opt-dot dot-off"></i>待加载扩展</span>
        </div>
        <p class="hint">复用你日常 Chrome / Edge / Brave / Arc 的 100% 原生顺滑渲染与已登录态；Agent 仅能访问专属 <strong>Veeco · *</strong> 彩色标签组，不碰其他个人页面。</p>
        <ol class="ap-ext-steps">
          <li>在日常 Chrome 地址栏打开 <code>chrome://extensions</code> 并开启右上角「开发者模式」。</li>
          <li>点击「加载已解压的扩展程序」，选择下方目录：</li>
        </ol>
        <div class="ap-ext-path-row">
          <code class="truncate" title="${esc(dirText)}">${esc(dirText)}</code>
          <button type="button" class="btn-sm" data-ext-cmd="copydir" data-dir="${esc(dirText)}">复制路径</button>
        </div>
        <div class="ap-ext-setup-acts">
          <button type="button" class="btn-sm primary" data-ext-cmd="refresh">已加载，立即检测</button>
          <button type="button" class="btn-sm" data-live-engine="pool">先用后台共享真浏览器</button>
        </div>
      </div>
    </div>`;
  }

  const groups = Array.isArray(ext.groups) ? ext.groups : [];
  const tabs = Array.isArray(ext.tabs) ? ext.tabs : [];
  const client = (ext.clients || [])[0] || {};
  const previewHtml = _apExtPreview ? `<div class="ap-ext-preview-card">
      <div class="ap-ext-preview-head">
        <strong class="truncate">${esc(_apExtPreview.title || '页面快照')}</strong>
        <button type="button" class="icon-btn-xs" data-ext-cmd="clearpreview" aria-label="关闭预览">×</button>
      </div>
      ${_apExtPreview.base64 ? '<canvas id="apExtSnapCanvas" class="ap-ext-snap-canvas"></canvas>' : ''}
      ${_apExtPreview.text_excerpt ? `<pre class="ap-ext-dom-text">${esc(_apExtPreview.text_excerpt.slice(0, 1200))}</pre>` : ''}
    </div>` : '';

  const tabsHtml = tabs.length
    ? `<div class="ap-ext-tab-list">${tabs.map(tb => `<div class="ap-ext-tab-row">
        <div class="ap-ext-tab-main">
          <div class="ap-ext-tab-title">
            <i class="ap-grp-dot ${_grpColorClass(tb.group_color)}"></i>
            <span class="ap-ext-gname">${esc(tb.group_name || 'Veeco')}</span>
            <strong class="truncate">${esc(tb.title || tb.url || '新标签页')}</strong>
          </div>
          <div class="ap-ext-tab-url truncate">${esc(tb.url || '')}</div>
        </div>
        <div class="ap-ext-tab-acts">
          <button type="button" class="btn-sm primary" data-ext-act="focus_tab" data-tab-id="${esc(tb.id)}" title="拉起日常 Chrome 接管此页">接管</button>
          <button type="button" class="btn-sm" data-ext-act="read_dom" data-tab-id="${esc(tb.id)}" title="读取页面结构与正文">DOM</button>
          <button type="button" class="btn-sm" data-ext-act="capture_tab" data-tab-id="${esc(tb.id)}" title="抓取高清 PNG 快照">快照</button>
          <button type="button" class="icon-btn-xs" data-ext-act="ungroup_tab" data-tab-id="${esc(tb.id)}" title="移出 Veeco 共享组（不关网页）">⤬</button>
          <button type="button" class="icon-btn-xs" data-ext-act="close_tab" data-tab-id="${esc(tb.id)}" title="关闭此标签页">×</button>
        </div>
      </div>`).join('')}</div>`
    : `<div class="ap-ext-empty">
        <strong>已连上你的 ${esc(client.browser || 'Chrome')}，暂无共享标签页</strong>
        <p class="hint">在上方地址栏输入网址按 Enter 即可后台静默开页进「Veeco · ${esc(_apExtActiveGroup)}」标签组，或在 Chrome 扩展图标点击「将当前标签共享进 Veeco 组」。</p>
      </div>`;

  return `<div class="ap-ext-console">
    <div class="ap-ext-status-bar">
      <span class="ap-ext-pill is-on"><i class="ap-opt-dot dot-ok"></i>${esc(client.browser || 'Chrome')} 已连接 · ${groups.length} 组 · ${tabs.length} 页</span>
      <div class="ap-ext-group-pick">
        ${[browserUiText('个人'), 'AGY', 'Codex', 'Claude'].map(g => `<button type="button" class="ap-live-grp-chip ${_apExtActiveGroup === g ? 'is-active' : ''}" data-ext-group="${esc(g)}">${esc(g)}</button>`).join('')}
      </div>
      <button type="button" class="btn-sm" data-ext-cmd="refresh">${browserUiText('刷新')}</button>
    </div>
    ${tabsHtml}
    ${previewHtml}
  </div>`;
}

function _buildLiveBodyHtml(isInline) {
  const isExtEngine = _apLiveEngine === 'ext';
  const { isNativeMode, cur, tabsSource, activeTab, viewState } = _resolveLiveTabsState(isInline);
  const isElectronCdp = isNativeMode && isElectronChromiumCapable();
  const curUrl = activeTab?.url && activeTab.url !== 'about:blank' ? activeTab.url : '';
  const isBlank = !curUrl;
  const hasVisibleTab = Boolean(activeTab);
  const slotShort = isExtEngine
    ? '本机 Chrome'
    : (isElectronCdp ? '内置 Chromium' : (isNativeMode ? '原生极速' : liveSlotDisplayName(cur.slot, true)));
  const canBack = !isExtEngine && hasVisibleTab && (isNativeMode ? Boolean(_apLiveNativeState.canGoBack) : Boolean(cur.running));
  const canForward = !isExtEngine && hasVisibleTab && (isNativeMode ? Boolean(_apLiveNativeState.canGoForward) : Boolean(cur.running));
  const canReload = isExtEngine ? Boolean(_apExtState?.connected) : (hasVisibleTab && (isNativeMode ? true : Boolean(cur.running)));
  const canAnnotate = !isExtEngine && !isBlank && (isNativeMode || Boolean(cur.running));

  const taskbarHtml = _apLiveTaskCtx?.taskId ? `<div class="ap-live-taskbar">
      <div class="ap-live-taskbar-lead">
        <i class="ap-live-taskbar-dot" aria-hidden="true"></i>
        <span>正在为任务 <strong>${esc(_apLiveTaskCtx.taskTitle || _apLiveTaskCtx.taskId)}</strong> 接管浏览器，完成验证/登录后点击交回</span>
      </div>
      <div class="ap-live-taskbar-acts">
        ${!isExtEngine && !isNativeMode && cur?.running && cur.mode !== 'visible' ? '<button type="button" class="btn-sm" data-live-act="front">拉到前台接管</button>' : ''}
        <button type="button" class="btn-sm ap-live-handback-btn" data-live-cmd="handback">✓ 我已完成，交回继续执行</button>
      </div>
    </div>` : '';

  const tabsHtml = isInline ? '' : `<div class="ap-live-tabs">${_buildBrowserTabsInnerHtml(false, tabsSource, activeTab, viewState)}</div>`;

  const toolbarHtml = `<div class="ap-live-toolbar ${isInline ? 'is-inline' : ''}">
      ${!isExtEngine ? `<div class="ap-live-nav">
        <button type="button" class="icon-btn" data-live-act="back" title="${browserUiText('后退')}" aria-label="${browserUiText('后退')}" ${canBack ? '' : 'disabled'}>${ICONS.arrowLeft}</button>
        <button type="button" class="icon-btn" data-live-act="forward" title="${browserUiText('前进')}" aria-label="${browserUiText('前进')}" ${canForward ? '' : 'disabled'}>${ICONS.arrowRight}</button>
        <button type="button" class="icon-btn" data-live-act="reload" title="${browserUiText('刷新')}" aria-label="${browserUiText('刷新')}" ${canReload ? '' : 'disabled'}>${ICONS.refresh}</button>
        <button type="button" class="icon-btn ap-live-ann-toggle ${_apLiveAnnActive ? 'is-active' : ''}" data-live-cmd="annotate" title="${browserUiText('批注页面元素与区域（单击选元素，拖拽框选，按住 Space 临时操作网页）')}" aria-label="${browserUiText('批注页面元素与区域')}" aria-pressed="${_apLiveAnnActive ? 'true' : 'false'}" ${canAnnotate ? '' : 'disabled'}>${ICONS.annotate}</button>
      </div>` : ''}
      <form id="apLiveUrlForm" class="ap-live-url-form">
        <input id="apLiveUrlInput" type="text" value="${isExtEngine ? '' : esc(curUrl)}" placeholder="${isExtEngine ? `输入网址后台静默打开至「Veeco · ${_apExtActiveGroup}」…` : '输入网址后按 Enter 打开…'}" aria-label="网页地址">
      </form>
      <div class="ap-live-acts">
        ${isExtEngine ? `<button type="button" class="btn-sm" data-live-engine="pool">返回内置浏览器</button>` : ''}
        ${!isExtEngine && !isNativeMode && cur?.running && cur.mode === 'visible'
          ? `<button type="button" class="btn-sm" data-live-act="park" title="零重启退回后台，不丢登录态与标签页">收回后台</button>`
          : ''}
        ${!isExtEngine ? `<button type="button" class="icon-btn" data-live-menu="more" title="浏览器更多操作" aria-label="浏览器更多操作" aria-haspopup="menu">${ICONS.moreDots}</button>` : ''}
      </div>
    </div>`;

  const startCopy = _buildStartCardContent(viewState, slotShort, cur);
  const startScopeActHtml = startCopy.showAllBtn
    ? `<div class="ap-live-start-scope-act"><button type="button" class="ap-live-quick-chip is-scope-all" data-live-scope-view="all">查看全部标签页 (${startCopy.totalTabsCount})</button></div>`
    : '';

  let stageHtml = '';
  if (isExtEngine) {
    stageHtml = _buildExtConsoleHtml();
  } else if (_apLiveStarting) {
    stageHtml = `<div class="ap-live-empty is-loading">
      <span class="ap-live-spinner" aria-hidden="true"><i></i><i></i><i></i><i></i></span>
      <strong>正在启动浏览器…</strong>
      <p class="hint">请稍候，正在准备页面环境。</p>
    </div>`;
  } else if (_apLiveError) {
    stageHtml = `<div class="ap-live-empty">
      <strong>无法打开浏览器</strong>
      <p class="hint">${esc(_apLiveError)}</p>
      <div class="actions">
        <button type="button" class="primary" data-live-cmd="retry">重新连接</button>
      </div>
    </div>`;
  } else if (isNativeMode) {
    stageHtml = `<div id="apLiveNativeHost" class="ap-live-native-host">
        <div class="ap-live-start-card" ${isBlank ? '' : 'hidden'}>
          <strong>${esc(startCopy.title)}</strong>
          <p class="hint">${esc(startCopy.hint)}</p>
          <div class="ap-live-quick-links">
            ${_AP_LIVE_QUICK_LINKS.map(q => `<button type="button" class="ap-live-quick-chip" data-live-goto="${esc(q.url)}">${esc(q.label)}</button>`).join('')}
          </div>
          ${startScopeActHtml}
        </div>
      </div>`;
  } else if (cur?.running) {
    stageHtml = `<div id="apLiveViewportWrap" class="ap-live-viewport ${isInline ? 'is-inline' : ''}" tabindex="0" aria-label="实时浏览器画面，支持点击、悬停、滚轮、拖拽、粘贴与键盘输入">
        <canvas id="apLiveCanvas" class="ap-live-canvas"></canvas>
        <img id="apLiveStreamImg" hidden alt="实时浏览器画面" draggable="false">
        <textarea id="apLiveImeProxy" class="ap-live-ime-proxy" autocomplete="off" autocorrect="off" autocapitalize="off" spellcheck="false" aria-label="浏览器键盘输入代理"></textarea>
        <div id="apLiveAnnLayer" class="ap-live-ann-layer ${_apLiveAnnPassthrough ? 'is-passthrough' : ''}" ${_apLiveAnnActive ? '' : 'hidden'}>
          <div id="apLiveAnnBackdrop" class="ap-live-ann-backdrop"></div>
          <div id="apLiveAnnHover" class="ap-live-ann-hover"></div>
          <div id="apLiveAnnHoverTag" class="ap-live-ann-hover-tag"></div>
          <div id="apLiveAnnDrag" class="ap-live-ann-drag"></div>
          <div id="apLiveAnnPins" class="ap-live-ann-pins"></div>
          <div id="apLiveAnnBanner" class="ap-live-ann-banner">
            <div id="apLiveAnnHint" class="ap-live-ann-hint ${_apLiveAnnPassthrough ? 'is-passthrough' : ''}">
              <span>${_apLiveAnnPassthrough ? browserUiText('已临时穿透 · 可正常点击或滚动网页（松开') : browserUiText('单击元素或拖拽框选区域 · 按住')}</span>
              <span class="ap-live-ann-kbd">Space</span>
              <span>${_apLiveAnnPassthrough ? browserUiText('恢复批注）') : browserUiText('临时操作网页')}</span>
            </div>
            <div id="apLiveAnnBatch" class="ap-live-ann-batch" ${_apLiveAnnPins.length ? '' : 'hidden'}>
              <span id="apLiveAnnBatchCount" class="ap-live-ann-batch-count">${annotationCount(_apLiveAnnPins.length)}</span>
              <button type="button" class="btn-sm" data-ann-cmd="batch-attach">${browserUiText('带入对话')}</button>
              <button type="button" class="btn-sm primary" data-ann-cmd="batch-send">${browserUiText('发送')}</button>
              <button type="button" class="btn-sm btn-ghost" data-ann-cmd="batch-clear">${browserUiText('清空')}</button>
            </div>
          </div>
          <div id="apLiveAnnComposer" class="ap-live-ann-composer">
            <input id="apLiveAnnInput" class="ap-live-ann-input" type="text" placeholder="${browserUiText('添加批注…')}" autocomplete="off" aria-label="${browserUiText('输入页面批注意见')}">
            <button type="button" class="ap-live-ann-send-btn" data-ann-cmd="send" title="${browserUiText('直接发送到当前对话 (Enter) · 点击他处可继续标下一处')}" aria-label="${browserUiText('发送到当前对话')}">↑</button>
          </div>
        </div>
        <div class="ap-live-start-card" ${isBlank ? '' : 'hidden'}>
          <strong>${esc(startCopy.title)}</strong>
          <p class="hint">${esc(startCopy.hint)}</p>
          <div class="ap-live-quick-links">
            ${_AP_LIVE_QUICK_LINKS.map(q => `<button type="button" class="ap-live-quick-chip" data-live-goto="${esc(q.url)}">${esc(q.label)}</button>`).join('')}
          </div>
          ${startScopeActHtml}
        </div>
      </div>`;
  } else {
    stageHtml = `<div class="ap-live-empty">
      <strong>浏览器尚未启动</strong>
      <p class="hint">${browserUiText('点击下方立即启动，或直接在上方地址栏输入网址。')}</p>
      <div class="actions">
        <button type="button" class="primary" data-live-act="start">立即启动</button>
      </div>
    </div>`;
  }

  const imeBarHtml = (!isExtEngine && !isNativeMode && _apLiveShowImeBar) ? `<form id="apLiveTextForm" class="ap-live-ime-bar">
      <input id="apLiveTextInput" type="text" placeholder="${cur.running ? '粘贴或输入文本后按 Enter 发送到当前聚焦输入框…' : '浏览器启动后可发送文本'}" ${cur.running ? '' : 'disabled'}>
      <button type="button" class="btn-sm" data-live-key="Enter" ${cur.running ? '' : 'disabled'}>Enter</button>
      <button type="button" class="btn-sm" data-live-key="Backspace" ${cur.running ? '' : 'disabled'}>退格</button>
      <button type="submit" class="btn-sm primary" ${cur.running ? '' : 'disabled'}>${browserUiText('发送')}</button>
    </form>` : '';

  return `${taskbarHtml}${tabsHtml}${toolbarHtml}<div id="apLiveStage" class="ap-live-stage ${isInline ? 'is-inline' : ''}">${stageHtml}</div>${imeBarHtml}`;
}

function renderBrowserLiveView() {
  if (_apLiveHostMode === 'modal') {
    const ov = document.getElementById('apBrowserOverlay');
    if (!ov) return;
    ov.innerHTML = `<div class="ap-live-dialog" role="dialog" aria-modal="true" aria-label="Agent 专属浏览器实时视图">
      <header class="ap-live-head">
        <div class="ap-live-title">
          ${ICONS.globe}
          <strong>${esc(liveSlotDisplayName(_apLiveSlot).replace(/\s*浏览器$/, ''))} ${browserUiText('浏览器')}</strong>
        </div>
        <button type="button" class="icon-btn" data-live-cmd="close" title="${browserUiText('关闭')} (Esc)" aria-label="${browserUiText('关闭')}">${ICONS.close}</button>
      </header>
      ${_buildLiveBodyHtml(false)}
    </div>`;
  } else {
    const pane = document.getElementById('ctxPaneBrowser');
    if (!pane) return;
    pane.innerHTML = `<div class="ap-live-inline">${_buildLiveBodyHtml(true)}</div>`;
    renderBrowserTitlebarTabs();
    if (typeof refreshContextSideHead === 'function') refreshContextSideHead();
  }
  bindLiveImeProxyHandlers();
  bindLiveStreamSelfHeal();
  attachBrowserResizeObserver();
  _syncAnnotateButtonUi();
  if (_apLiveAnnActive && _apLiveMode !== 'native') _renderCdpAnnotateLayer();
  if (_apLiveEngine === 'ext') {
    stopBrowserWs();
    _drawExtSnapshotToCanvas();
    return;
  }
  const curAfter = currentLiveSlotMeta();
  if (_apLiveMode === 'cdp' && curAfter?.running && !_apLiveStarting && !_apLiveError) {
    const vpNow = measureLiveStageViewport();
    if (!_apLiveWs || _apLiveWsSlot !== curAfter.slot || _apLiveWs.readyState > WebSocket.OPEN) {
      connectBrowserWs(curAfter.slot, vpNow);
    } else {
      if (_apLiveLastFrame) {
        _apLivePendingFrame = _apLiveLastFrame;
        if (!_apLiveDecoding) _drainCanvasFrame();
      }
      if (_apLiveWs.readyState === WebSocket.OPEN) {
        try { _apLiveWs.send(JSON.stringify({ type: 'refresh' })); } catch {}
      }
    }
  } else if (_apLiveMode === 'native' && _apLiveHostMode === 'inline' && isNativeBrowserCapable()) {
    stopBrowserWs();
    ensureNativeOverlayObserver();
    if (typeof requestAnimationFrame === 'function') requestAnimationFrame(() => syncNativeEmbeddedBrowserFrame());
    else syncNativeEmbeddedBrowserFrame();
  }
}

function bindLiveStreamSelfHeal() {
  const root = liveHostRoot();
  const img = root?.querySelector('#apLiveStreamImg');
  if (!img || img.dataset.healBound === '1') return;
  img.dataset.healBound = '1';
  img.addEventListener('load', () => {
    const cur = currentLiveSlotMeta();
    if (!cur?.running || cur.mode === 'visible') return;
    if (img.naturalWidth < 100 || img.naturalHeight < 100) return;
    const stage = liveHostRoot()?.querySelector('#apLiveStage');
    const r = stage?.getBoundingClientRect?.();
    if (!r || r.width < 100 || r.height < 100) return;
    const stageRatio = r.width / r.height;
    const imgRatio = img.naturalWidth / img.naturalHeight;
    if (Math.abs(imgRatio - stageRatio) > 0.08 && Date.now() - _apLiveSelfHealAt > 1500) {
      _apLiveSelfHealAt = Date.now();
      syncLiveViewportNow(true);
    }
  });
}

async function syncLiveViewportNow(force = false) {
  if (_apLiveMode === 'native') return;
  const cur = currentLiveSlotMeta();
  if (!cur?.running || cur.mode === 'visible' || cur.mode === 'embedded_electron') return;
  if (_apLiveHostMode === 'inline' && (typeof ctxPanelMode === 'undefined' || ctxPanelMode !== 'browser')) return;
  const vp = measureLiveStageViewport();
  if (!force && Math.abs(vp.width - _apLiveLastViewport.w) < 8 && Math.abs(vp.height - _apLiveLastViewport.h) < 8) return;
  _apLiveLastViewport = { w: vp.width, h: vp.height };
  if (_apLiveWs && _apLiveWs.readyState === WebSocket.OPEN && _apLiveWsSlot === _apLiveSlot) {
    try {
      _apLiveWs.send(JSON.stringify({ type: 'resize', ...vp }));
      return;
    } catch {}
  }
  try {
    const res = await api('/api/browser/action', { slot: _apLiveSlot, action: 'resize', ...vp });
    if (Array.isArray(res?.slots)) _apLiveMeta = { ..._apLiveMeta, available: true, slots: res.slots };
  } catch {}
}

function _cleanReadableClass(cls) {
  let s = String(cls || '').trim();
  if (!s || s.startsWith('veeco-ann-')) return '';
  // Strip CSS Modules hash suffix like ___uqjq6 or __XeGJJ
  s = s.replace(/___[A-Za-z0-9_-]{4,}$/g, '').replace(/__[A-Za-z0-9]{5,}$/g, '');
  // Collapse duplicated module prefixes like Primer_Brand__EyebrowBanner-module__EyebrowBanner__headings
  const modIdx = s.indexOf('-module__');
  if (modIdx >= 0) s = s.slice(modIdx + 9);
  s = s.replace(/^[A-Za-z0-9]+_[A-Za-z0-9]+__/, '');
  s = s.replace(/^_+/, '').trim();
  if (s.length < 2 || /^[a-z0-9]{1,2}$/i.test(s)) return '';
  return s.slice(0, 40);
}

function _cleanReadableSelector(rawSel, el = {}) {
  const tag = String(el?.tag || '').toLowerCase() || 'el';
  const id = String(el?.id || '').trim();
  if (id && id.length <= 42 && !/^[:\d]/.test(id)) return `#${id}`;
  const attrs = el?.attrs && typeof el.attrs === 'object' ? el.attrs : {};
  for (const k of ['data-cmd', 'data-i18n', 'data-testid', 'data-live-cmd', 'data-ctx-tab', 'name']) {
    if (attrs[k]) return `${tag}[${k}="${String(attrs[k]).slice(0, 36)}"]`;
  }
  const cleanClasses = (Array.isArray(el?.classes) ? el.classes : [])
    .map(_cleanReadableClass)
    .filter(Boolean);
  const uniq = Array.from(new Set(cleanClasses)).slice(0, 2);
  if (uniq.length) return `${tag}.${uniq.join('.')}`;
  const raw = String(rawSel || '').trim();
  if (!raw) return tag;
  // Clean hash segments from fallback selector
  const simplified = raw
    .split(/\s*>\s*/)
    .slice(-2)
    .map(part => part.replace(/\.([A-Za-z0-9_-]+)/g, (_m, c) => {
      const cc = _cleanReadableClass(c);
      return cc ? '.' + cc : '';
    }))
    .join(' > ');
  return (simplified || tag).slice(0, 88);
}

function buildBrowserAnnotationPayload(annotations, pageMeta = {}) {
  const list = Array.isArray(annotations) ? annotations : [];
  if (!list.length) return null;
  const url = String(pageMeta?.url || '').trim();
  let host = '';
  try { host = url ? new URL(url).host : ''; } catch {}
  const title = String(pageMeta?.title || '').trim().slice(0, 80);
  const vp = pageMeta?.viewport || {};
  const page = {
    title,
    url,
    host,
    ...(vp.width && vp.height ? { viewport: { w: Math.round(vp.width), h: Math.round(vp.height) } } : {}),
  };
  const items = list.map((item, idx) => {
    const num = Number(item?.num || idx + 1);
    const kind = item?.kind === 'area' ? 'area' : 'element';
    const comment = String(item?.comment || '').trim();
    const r = item?.rect || {};
    const rect = (r.width || r.height)
      ? { x: Math.round(r.x || 0), y: Math.round(r.y || 0), w: Math.round(r.width || 0), h: Math.round(r.height || 0) }
      : null;
    if (kind === 'area') {
      const els = Array.isArray(item?.elements) ? item.elements : [];
      const covered = els.map(e => _cleanReadableSelector(e?.selector, e)).filter(Boolean).slice(0, 4);
      const firstText = els.map(e => String(e?.text || '').trim()).find(Boolean) || '';
      const label = firstText ? `区域 · ${firstText.slice(0, 32)}` : (rect ? `框选区域 ${rect.w}×${rect.h}` : '框选区域');
      return {
        num,
        kind: 'area',
        comment,
        tag: 'area',
        label,
        text: firstText.slice(0, 80),
        selector: covered.join(', '),
        rect,
        covered,
      };
    }
    const el = item?.element || (Array.isArray(item?.elements) ? item.elements[0] : null) || {};
    const tag = String(el.tag || 'div').toLowerCase();
    const text = String(el.text || '').replace(/\s+/g, ' ').trim().slice(0, 80);
    const selector = _cleanReadableSelector(el.selector, el);
    const rawSelector = String(el.selector || '').trim().slice(0, 160);
    const label = text ? `${tag} · ${text.slice(0, 36)}` : selector;
    const styles = {};
    if (el.styles && typeof el.styles === 'object') {
      for (const k of ['fontSize', 'fontWeight', 'color', 'backgroundColor', 'padding', 'borderRadius']) {
        if (el.styles[k]) styles[k] = String(el.styles[k]);
      }
    }
    return {
      num,
      kind: 'element',
      comment,
      tag,
      label,
      text,
      selector,
      ...(rawSelector && rawSelector !== selector ? { raw_selector: rawSelector } : {}),
      rect,
      ...(Object.keys(styles).length ? { styles } : {}),
    };
  });
  return { page, items };
}

function formatBrowserAnnotationsText(annotations, pageMeta = {}) {
  const payload = buildBrowserAnnotationPayload(annotations, pageMeta);
  if (!payload || !payload.items.length) return '';
  const comments = payload.items.map(it => ({ num: it.num, text: it.comment })).filter(x => x.text);
  let lead = '';
  if (comments.length === 1 && payload.items.length === 1) {
    lead = comments[0].text;
  } else if (comments.length) {
    lead = comments.map(c => `${c.num}. ${c.text}`).join('\n');
  }
  const block = `---\n[veeco-ui-annotations]\n${JSON.stringify(payload)}\n[/veeco-ui-annotations]`;
  return lead ? `${lead}\n\n${block}` : block;
}

function _syncAnnotateButtonUi() {
  const root = liveHostRoot();
  if (!root) return;
  const isInline = _apLiveHostMode === 'inline';
  const isExtEngine = _apLiveEngine === 'ext';
  const { isNativeMode, cur, activeTab } = _resolveLiveTabsState(isInline);
  const curUrl = activeTab?.url && activeTab.url !== 'about:blank' ? activeTab.url : '';
  const canAnnotate = !isExtEngine && Boolean(curUrl) && (isNativeMode || Boolean(cur?.running));
  const btn = root.querySelector('[data-live-cmd="annotate"]');
  if (btn) {
    btn.disabled = !canAnnotate;
    btn.classList.toggle('is-active', Boolean(_apLiveAnnActive && canAnnotate));
    btn.setAttribute('aria-pressed', _apLiveAnnActive && canAnnotate ? 'true' : 'false');
  }
  const layer = root.querySelector('#apLiveAnnLayer');
  if (layer) {
    layer.hidden = !(_apLiveAnnActive && !isNativeMode && canAnnotate);
    layer.classList.toggle('is-passthrough', Boolean(_apLiveAnnPassthrough));
  }
}

function resetBrowserAnnotateState({ notifyNative = false } = {}) {
  const wasActive = _apLiveAnnActive;
  _apLiveAnnActive = false;
  _apLiveAnnPins = [];
  _apLiveAnnActivePinId = '';
  _apLiveAnnHover = null;
  _apLiveAnnDrag = null;
  _apLiveAnnPassthrough = false;
  _apLiveAnnHoverInFlight = false;
  if (notifyNative && wasActive && isNativeBrowserCapable() && typeof window.apliotNative?.browserAnnotateSet === 'function') {
    window.apliotNative.browserAnnotateSet(false).catch(() => {});
  }
  _syncAnnotateButtonUi();
  _renderCdpAnnotateLayer();
}

function _liveNormToWrapBox(norm) {
  const wrap = document.getElementById('apLiveViewportWrap');
  const canvas = document.getElementById('apLiveCanvas');
  const img = document.getElementById('apLiveStreamImg');
  const surface = (_apLiveWsActive && canvas && !canvas.hidden) ? canvas : (img && !img.hidden ? img : (canvas || img));
  if (!wrap || !surface || !norm) return null;
  const rr = browserLiveRenderedRect(surface);
  const wr = wrap.getBoundingClientRect();
  if (!rr || !rr.width || !rr.height || !wr.width || !wr.height) return null;
  return {
    x: (rr.left - wr.left) + Number(norm.rx || 0) * rr.width,
    y: (rr.top - wr.top) + Number(norm.ry || 0) * rr.height,
    width: Math.max(4, Number(norm.rw || 0) * rr.width),
    height: Math.max(4, Number(norm.rh || 0) * rr.height),
    wrapW: wr.width,
    wrapH: wr.height,
  };
}

function _setBoxElRect(el, box) {
  if (!el || !box) return;
  el.style.left = Math.round(box.x) + 'px';
  el.style.top = Math.round(box.y) + 'px';
  el.style.width = Math.max(4, Math.round(box.width)) + 'px';
  el.style.height = Math.max(4, Math.round(box.height)) + 'px';
}

function _renderCdpAnnotateHover() {
  const root = liveHostRoot();
  const hoverBox = root?.querySelector('#apLiveAnnHover');
  const hoverTag = root?.querySelector('#apLiveAnnHoverTag');
  if (!hoverBox || !hoverTag) return;
  if (!_apLiveAnnActive || _apLiveAnnPassthrough || _apLiveAnnActivePinId || _apLiveAnnDrag?.dragging || !_apLiveAnnHover?.norm) {
    hoverBox.classList.remove('is-show');
    hoverTag.classList.remove('is-show');
    return;
  }
  const box = _liveNormToWrapBox(_apLiveAnnHover.norm);
  if (!box) {
    hoverBox.classList.remove('is-show');
    hoverTag.classList.remove('is-show');
    return;
  }
  _setBoxElRect(hoverBox, box);
  hoverBox.classList.add('is-show');
  const el = _apLiveAnnHover;
  const idStr = el.id ? '#' + el.id : '';
  const clsStr = Array.isArray(el.classes) && el.classes.length ? '.' + el.classes.slice(0, 2).join('.') : '';
  const dim = el.rect ? ` · ${Math.round(el.rect.width || 0)}×${Math.round(el.rect.height || 0)}` : '';
  hoverTag.textContent = `${el.tag || 'el'}${idStr}${clsStr}${dim}`;
  hoverTag.style.left = Math.max(6, Math.min(box.wrapW - 200, Math.round(box.x))) + 'px';
  hoverTag.style.top = Math.max(6, Math.round(box.y >= 26 ? box.y - 24 : box.y + box.height + 6)) + 'px';
  hoverTag.classList.add('is-show');
}

function _renderCdpAnnotateLayer() {
  const root = liveHostRoot();
  const layer = root?.querySelector('#apLiveAnnLayer');
  if (!layer) return;
  layer.classList.toggle('is-passthrough', Boolean(_apLiveAnnPassthrough));
  const hint = root.querySelector('#apLiveAnnHint');
  if (hint) {
    hint.classList.toggle('is-passthrough', Boolean(_apLiveAnnPassthrough));
    const spans = hint.querySelectorAll('span');
    if (spans.length >= 3) {
      spans[0].textContent = _apLiveAnnPassthrough ? browserUiText('已临时穿透 · 可正常点击或滚动网页（松开') : browserUiText('单击元素或拖拽框选区域 · 按住');
      spans[2].textContent = _apLiveAnnPassthrough ? browserUiText('恢复批注）') : browserUiText('临时操作网页');
    }
  }
  const pinsEl = root.querySelector('#apLiveAnnPins');
  if (pinsEl) {
    pinsEl.textContent = '';
    _apLiveAnnPins.forEach((pin, idx) => {
      pin.num = idx + 1;
      const box = _liveNormToWrapBox(pin.norm);
      if (!box) return;
      const rectDiv = document.createElement('div');
      rectDiv.className = 'ap-live-ann-pin-box' + (pin.id === _apLiveAnnActivePinId ? ' is-active' : '');
      _setBoxElRect(rectDiv, box);
      const badge = document.createElement('button');
      badge.type = 'button';
      badge.className = 'ap-live-ann-pin-badge';
      badge.dataset.annPin = pin.id;
      badge.textContent = String(pin.num);
      badge.title = pin.comment || `点击编辑批注 #${pin.num}`;
      badge.style.left = Math.max(4, Math.min(box.wrapW - 26, Math.round(box.x + box.width - 10))) + 'px';
      badge.style.top = Math.max(4, Math.min(box.wrapH - 26, Math.round(box.y - 11))) + 'px';
      pinsEl.append(rectDiv, badge);
    });
  }
  const savedCount = _apLiveAnnPins.filter(p => p.saved).length;
  const batchBar = root.querySelector('#apLiveAnnBatch');
  const batchCount = root.querySelector('#apLiveAnnBatchCount');
  if (batchBar) batchBar.hidden = savedCount === 0;
  if (batchCount) batchCount.textContent = annotationCount(savedCount);

  const composer = root.querySelector('#apLiveAnnComposer');
  const active = _apLiveAnnPins.find(p => p.id === _apLiveAnnActivePinId);
  if (composer) {
    if (!active || !_apLiveAnnActive) {
      composer.classList.remove('is-show');
    } else {
      const box = _liveNormToWrapBox(active.norm);
      composer.classList.add('is-show');
      if (box) {
        const rectC = composer.getBoundingClientRect();
        const cw = Math.min(box.wrapW - 20, Math.max(260, Math.round(rectC.width || composer.offsetWidth || 330)));
        const ch = Math.round(rectC.height || composer.offsetHeight || 38);
        let left = box.x + box.width + 12;
        let top = box.y - 4;
        if (left + cw > box.wrapW - 10) {
          left = box.x;
          top = (box.y + box.height + 10 + ch <= box.wrapH - 10)
            ? (box.y + box.height + 10)
            : Math.max(54, box.y - ch - 10);
        }
        left = Math.max(10, Math.min(box.wrapW - cw - 10, left));
        top = Math.max(54, Math.min(box.wrapH - ch - 10, top));
        composer.style.left = Math.round(left) + 'px';
        composer.style.top = Math.round(top) + 'px';
      }
    }
  }
  _renderCdpAnnotateHover();
}

function _openCdpAnnComposer(pinId) {
  _apLiveAnnActivePinId = pinId;
  _apLiveAnnHover = null;
  _renderCdpAnnotateLayer();
  const pin = _apLiveAnnPins.find(p => p.id === pinId);
  const inp = liveHostRoot()?.querySelector('#apLiveAnnInput');
  if (inp && pin) {
    inp.value = pin.comment || '';
    setTimeout(() => { inp.focus({ preventScroll: true }); inp.select(); }, 10);
  }
}

function _commitCdpActiveText(markSaved = true) {
  const pin = _apLiveAnnPins.find(p => p.id === _apLiveAnnActivePinId);
  const inp = liveHostRoot()?.querySelector('#apLiveAnnInput');
  if (!pin) return null;
  if (inp) pin.comment = String(inp.value || '').trim();
  if (markSaved) pin.saved = true;
  return pin;
}

function _closeCdpAnnComposer(dropEmptyDraft = false) {
  if (dropEmptyDraft && _apLiveAnnActivePinId) {
    const inp = liveHostRoot()?.querySelector('#apLiveAnnInput');
    const idx = _apLiveAnnPins.findIndex(p => p.id === _apLiveAnnActivePinId);
    if (idx >= 0 && !_apLiveAnnPins[idx].saved && !String(inp?.value || '').trim()) {
      _apLiveAnnPins.splice(idx, 1);
    }
  }
  _apLiveAnnActivePinId = '';
  _renderCdpAnnotateLayer();
}

function _captureCdpAnnotatedBase64(pins) {
  const canvas = document.getElementById('apLiveCanvas');
  const img = document.getElementById('apLiveStreamImg');
  const src = (_apLiveWsActive && canvas && !canvas.hidden && canvas.width > 0) ? canvas : (img && !img.hidden && img.naturalWidth > 0 ? img : canvas);
  if (!src) return '';
  const w = src.tagName === 'CANVAS' ? src.width : src.naturalWidth;
  const h = src.tagName === 'CANVAS' ? src.height : src.naturalHeight;
  if (!w || !h) return '';
  const off = document.createElement('canvas');
  off.width = w;
  off.height = h;
  const ctx = off.getContext('2d');
  if (!ctx) return '';
  try {
    ctx.drawImage(src, 0, 0, w, h);
    (pins || []).forEach((pin, idx) => {
      const n = pin?.norm;
      if (!n) return;
      const x = Math.round(n.rx * w);
      const y = Math.round(n.ry * h);
      const bw = Math.max(6, Math.round(n.rw * w));
      const bh = Math.max(6, Math.round(n.rh * h));
      ctx.save();
      ctx.fillStyle = 'rgba(37, 99, 235, 0.08)';
      ctx.fillRect(x, y, bw, bh);
      ctx.strokeStyle = '#2563eb';
      ctx.lineWidth = Math.max(2, Math.round(w / 480));
      ctx.strokeRect(x, y, bw, bh);
      const r = Math.max(11, Math.round(w / 90));
      const cx = Math.min(w - r - 2, Math.max(r + 2, x + bw));
      const cy = Math.min(h - r - 2, Math.max(r + 2, y));
      ctx.beginPath();
      ctx.arc(cx, cy, r, 0, Math.PI * 2);
      ctx.fillStyle = '#2563eb';
      ctx.fill();
      ctx.lineWidth = 2;
      ctx.strokeStyle = '#ffffff';
      ctx.stroke();
      ctx.fillStyle = '#ffffff';
      ctx.font = `700 ${Math.round(r * 1.05)}px -apple-system, BlinkMacSystemFont, sans-serif`;
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      ctx.fillText(String(pin.num || idx + 1), cx, cy + 1);
      ctx.restore();
    });
    const url = off.toDataURL('image/png');
    const comma = url.indexOf(',');
    return comma >= 0 ? url.slice(comma + 1) : '';
  } catch {
    return '';
  }
}

async function _dispatchBrowserAnnotationsToComposer({ annotations, page, screenshotBase64, autoSend = false }) {
  const list = Array.isArray(annotations) ? annotations : [];
  if (!list.length || _apLiveAnnBusy) return;
  _apLiveAnnBusy = true;
  try {
    const target = typeof _detectActiveComposerTarget === 'function'
      ? _detectActiveComposerTarget()
      : { scope: 'agent', inputId: 'agentInput', formId: 'agentForm', taskId: '', line: (typeof line !== 'undefined' ? line : '') || (typeof defaultFallbackLine === 'function' ? defaultFallbackLine() : '') };
    const payload = buildBrowserAnnotationPayload(list, page || {});
    const fullTextBlock = formatBrowserAnnotationsText(list, page || {});
    let uploaded = null;
    if (screenshotBase64) {
      const targetLine = target.line || (typeof line !== 'undefined' ? line : '') || (typeof defaultFallbackLine === 'function' ? defaultFallbackLine() : '');
      uploaded = await api('/api/office/upload', {
        line: targetLine,
        filename: `browser_annotate_${Date.now()}.png`,
        data_base64: screenshotBase64,
      });
    }
    if (target.ensureBotChat && typeof botState !== 'undefined') {
      botState.rightMode = 'chat';
      botState.selectedMatterId = '';
      botState.selectedNodeId = '';
      botState.activeDetail = null;
    } else if (target.switchToAgent) {
      if (target.formId === 'agentForm' && typeof page !== 'undefined') {
        if (typeof leaveDetail === 'function') leaveDetail();
        if (typeof canvasTask !== 'undefined') canvasTask = null;
        if (typeof sessionTarget !== 'undefined') sessionTarget = null;
        page = 'agent';
        if (typeof ensureActiveThread === 'function') await ensureActiveThread(false, false);
        if (typeof activeThread !== 'undefined' && !activeThread && typeof makeDraftThread === 'function') {
          activeThread = makeDraftThread(target.line || (typeof line !== 'undefined' ? line : ''));
        }
        window.__veecoRecordNavTrace?.('browserAnnotateToComposer', { toPage: 'agent' });
      } else if (typeof switchMainMode === 'function') {
        await switchMainMode('agent');
      }
    }
    const targetScopeKey = target.scopeKey || target.taskId || '';
    if (uploaded) {
      if (typeof addComposerAttachment === 'function') {
        addComposerAttachment(target.scope, uploaded, targetScopeKey, target.line);
      } else if (typeof getComposerAttBucket === 'function') {
        const bucket = getComposerAttBucket(target.scope, targetScopeKey);
        if (bucket) {
          bucket.items = bucket.items || [];
          if (target.scope === 'agent') bucket.line = target.line;
          if (target.scope === 'followup' || target.scope === 'supplement') bucket.taskId = target.taskId || bucket.taskId || '';
          bucket.items.push(uploaded);
        }
      }
    }
    if (_apLiveHostMode === 'modal') closeBrowserLiveModal();
    const canChip = Boolean(payload && typeof addComposerCtxItem === 'function');
    if (canChip) {
      const first = payload.items[0] || {};
      addComposerCtxItem(target.scope, {
        kind: 'ui_annotations',
        id: 'uiann-' + Date.now(),
        label: payload.items.length === 1
          ? `1 条页面批注 · ${first.label || first.tag || '元素'}`
          : `${payload.items.length} 条页面批注 · ${payload.page?.host || payload.page?.title || '网页'}`,
        host: payload.page?.host || '',
        payload,
      }, targetScopeKey);
    }
    if (typeof render === 'function') render();
    const inputEl = document.getElementById(target.inputId);
    if (inputEl) {
      const prev = String(inputEl.value || '').trim();
      if (canChip) {
        const comments = (payload?.items || []).map(it => ({ num: it.num, text: it.comment })).filter(x => x.text);
        const cleanComment = comments.length === 1 && payload.items.length === 1
          ? comments[0].text
          : comments.map(c => `${c.num}. ${c.text}`).join('\n');
        if (cleanComment) {
          inputEl.value = prev ? `${prev}\n${cleanComment}` : cleanComment;
          inputEl.dispatchEvent(new Event('input', { bubbles: true }));
        }
      } else if (fullTextBlock) {
        inputEl.value = prev ? `${prev}\n\n${fullTextBlock}` : fullTextBlock;
        inputEl.dispatchEvent(new Event('input', { bubbles: true }));
      }
    }
    if (autoSend) {
      const formEl = document.getElementById(target.formId);
      if (formEl && typeof formEl.requestSubmit === 'function') {
        formEl.requestSubmit();
        return;
      }
    }
    inputEl?.focus?.({ preventScroll: true });
    toast(`已将 ${list.length} 处页面批注${uploaded ? '与截图' : ''}带入输入框`);
  } catch (err) {
    toast(err?.message || '带入页面批注失败');
  } finally {
    _apLiveAnnBusy = false;
  }
}

async function _submitCdpAnnotations(autoSend) {
  if (_apLiveAnnActivePinId) _commitCdpActiveText(true);
  if (!_apLiveAnnPins.length) return;
  const pinsSnap = _apLiveAnnPins.map((p, idx) => ({
    num: idx + 1,
    kind: p.kind,
    comment: p.comment || '',
    rect: p.rect || {},
    norm: p.norm || null,
    element: p.element || null,
    elements: p.elements || [],
  }));
  const pageMeta = _apLiveAnnPins.find(p => p.page)?.page || {};
  const screenshotBase64 = _captureCdpAnnotatedBase64(pinsSnap);
  resetBrowserAnnotateState({ notifyNative: false });
  await _dispatchBrowserAnnotationsToComposer({
    annotations: pinsSnap,
    page: pageMeta,
    screenshotBase64,
    autoSend: Boolean(autoSend),
  });
}

async function toggleBrowserAnnotate(forceVal) {
  const isInline = _apLiveHostMode === 'inline';
  const { isNativeMode, cur, activeTab } = _resolveLiveTabsState(isInline);
  const curUrl = activeTab?.url && activeTab.url !== 'about:blank' ? activeTab.url : '';
  const next = typeof forceVal === 'boolean' ? forceVal : !_apLiveAnnActive;
  if (next && !curUrl) {
    toast(browserUiText('请先打开一个网页再开启批注'));
    return false;
  }
  if (isNativeMode) {
    if (typeof window.apliotNative?.browserAnnotateSet !== 'function') {
      toast('当前桌面壳暂不支持原生批注，请弹出窗口使用');
      return false;
    }
    try {
      const res = await window.apliotNative.browserAnnotateSet(next);
      _apLiveAnnActive = Boolean(res?.active);
      _syncAnnotateButtonUi();
      return _apLiveAnnActive;
    } catch (err) {
      toast(err?.message || '切换批注模式失败');
      return false;
    }
  }
  if (next && !cur?.running) {
    toast('请先启动浏览器并打开网页');
    return false;
  }
  _apLiveAnnActive = next;
  if (!next) {
    _apLiveAnnPins = [];
    _apLiveAnnActivePinId = '';
    _apLiveAnnHover = null;
    _apLiveAnnDrag = null;
    _apLiveAnnPassthrough = false;
  }
  _syncAnnotateButtonUi();
  _renderCdpAnnotateLayer();
  return _apLiveAnnActive;
}

function onNativeBrowserAnnotateEvent(payload) {
  if (!payload || typeof payload !== 'object') return;
  if (payload.type === 'state') {
    _apLiveAnnActive = Boolean(payload.active);
    _syncAnnotateButtonUi();
    return;
  }
  if (payload.type === 'submit') {
    _apLiveAnnActive = false;
    _syncAnnotateButtonUi();
    _dispatchBrowserAnnotationsToComposer({
      annotations: Array.isArray(payload.annotations) ? payload.annotations : [],
      page: payload.page || {},
      screenshotBase64: String(payload.screenshotBase64 || ''),
      autoSend: Boolean(payload.autoSend),
    });
  }
}

function renderBrowserLiveModalBody() {
  renderBrowserLiveView();
}

function bindLiveImeProxyHandlers() {
  const root = liveHostRoot();
  const proxy = root?.querySelector('#apLiveImeProxy');
  if (!proxy || proxy.dataset.bound === '1') return;
  proxy.dataset.bound = '1';
  proxy.addEventListener('compositionstart', () => { _apLiveComposing = true; });
  proxy.addEventListener('compositionend', () => {
    _apLiveComposing = false;
    const txt = proxy.value;
    if (txt) {
      proxy.value = '';
      sendLiveInputFast({ slot: _apLiveSlot, type: 'text', text: txt });
    }
  });
  proxy.addEventListener('input', () => {
    if (_apLiveComposing) return;
    const txt = proxy.value;
    if (txt) {
      proxy.value = '';
      sendLiveInputFast({ slot: _apLiveSlot, type: 'text', text: txt });
    }
  });
  proxy.addEventListener('paste', e => {
    const txt = e.clipboardData?.getData?.('text') || '';
    if (!txt) return;
    e.preventDefault();
    sendLiveInputFast({ slot: _apLiveSlot, type: 'text', text: txt });
  });
}

function attachBrowserResizeObserver() {
  stopBrowserResizeObserver();
  const root = liveHostRoot();
  const stage = root?.querySelector('#apLiveStage');
  if (!stage || typeof ResizeObserver !== 'function') return;
  if (_apLiveMode === 'native' && isNativeBrowserCapable()) {
    _apLiveResizeObs = new ResizeObserver(() => {
      if (typeof requestAnimationFrame === 'function') requestAnimationFrame(() => syncNativeEmbeddedBrowserFrame());
      else syncNativeEmbeddedBrowserFrame();
    });
    _apLiveResizeObs.observe(stage);
    return;
  }
  const cur = currentLiveSlotMeta();
  if (!cur?.running || cur.mode === 'visible') return;
  _apLiveResizeObs = new ResizeObserver(() => {
    clearTimeout(_apLiveResizeTimer);
    _apLiveResizeTimer = setTimeout(async () => {
      const liveCur = currentLiveSlotMeta();
      if (!liveCur?.running || liveCur.mode === 'visible') return;
      if (_apLiveHostMode === 'inline' && (typeof ctxPanelMode === 'undefined' || ctxPanelMode !== 'browser')) return;
      const vp = measureLiveStageViewport();
      if (Math.abs(vp.width - _apLiveLastViewport.w) < 12 && Math.abs(vp.height - _apLiveLastViewport.h) < 12) return;
      _apLiveLastViewport = { w: vp.width, h: vp.height };
      if (_apLiveWs && _apLiveWs.readyState === WebSocket.OPEN && _apLiveWsSlot === _apLiveSlot) {
        try { _apLiveWs.send(JSON.stringify({ type: 'resize', ...vp })); return; } catch {}
      }
      try {
        const res = await api('/api/browser/action', { slot: _apLiveSlot, action: 'resize', ...vp });
        if (Array.isArray(res?.slots)) _apLiveMeta = { ..._apLiveMeta, available: true, slots: res.slots };
      } catch {}
    }, 280);
  });
  _apLiveResizeObs.observe(stage);
}

function startBrowserLiveSyncLoop() {
  stopBrowserLiveSync();
  _apLiveSyncTimer = setInterval(async () => {
    const active = _apLiveHostMode === 'modal'
      ? Boolean(document.getElementById('apBrowserOverlay'))
      : Boolean(document.getElementById('ctxPaneBrowser') && typeof isCtxPanelOpen === 'function' && isCtxPanelOpen() && typeof ctxPanelMode !== 'undefined' && ctxPanelMode === 'browser');
    if (!active) { stopBrowserLiveSync(); return; }
    if (_apLiveEngine === 'ext') {
      try {
        await fetchExtBridgeStatus();
        renderBrowserLiveView();
      } catch {}
      return;
    }
    const cur = currentLiveSlotMeta();
    if (!cur?.running) return;
    try {
      await fetchBrowserPoolSlots();
      syncBrowserLiveChrome(currentLiveSlotMeta());
    } catch {}
  }, 2500);
}

function resumeInlineBrowserView() {
  if (_apLiveHostMode !== 'inline' || _apLiveOpening) return;
  const pane = document.getElementById('ctxPaneBrowser');
  if (!pane) return;
  _apLiveLastViewport = { w: 0, h: 0 };
  renderBrowserLiveView();
  if (_apLiveMode === 'native' && isNativeBrowserCapable()) {
    ensureNativeOverlayObserver();
    window.apliotNative.browserState().then(_applyNativeBrowserState).catch(err => {
      console.error('[veeco-browser] resumeInlineBrowserView browserState failed:', err);
      _apLiveError = (err && err.message) ? String(err.message) : '无法同步内置浏览器状态';
      renderBrowserLiveView();
      syncNativeEmbeddedBrowserFrame({ immediate: true });
    });
    return;
  }
  startBrowserLiveSyncLoop();
  if (isNativeBrowserCapable()) _flushNativeBrowserSync({ visible: false, paneVisible: _isBrowserPaneVisiblyActive() });
  if (typeof requestAnimationFrame === 'function') {
    requestAnimationFrame(() => syncLiveViewportNow(false));
  } else {
    syncLiveViewportNow(false);
  }
}

async function openBrowserLiveMenu(kind, triggerEl) {
  const existing = document.getElementById('apLiveMenu');
  if (existing && existing.dataset.menuKind === kind) {
    closeBrowserLiveMenu();
    return;
  }
  closeBrowserLiveMenu();
  const slots = Array.isArray(_apLiveMeta?.slots) && _apLiveMeta.slots.length
    ? _apLiveMeta.slots
    : ['antigravity', 'codex', 'deepseek', 'shared', 'claude'].map(s => ({ slot: s, running: false, port: '' }));

  if (_apLiveMode === 'native' && isNativeBrowserCapable() && typeof window.apliotNative?.browserPopupMenu === 'function') {
    const r = triggerEl.getBoundingClientRect();
    const isElectronCdp = isElectronChromiumCapable();
    const cdpPort = window.apliotNative?.capabilities?.cdpPort || 9304;
    const cdpUrl = window.apliotNative?.capabilities?.cdpUrl || `http://127.0.0.1:${cdpPort}`;
    let items = [];
    if (kind === 'slots') {
      items = [
        { id: 'slot:__native__', label: isElectronCdp ? `内置 Chromium (120Hz · CDP :${cdpPort})` : '原生极速 (120Hz)', checked: true },
        { id: 'engine:ext', label: `本机 Chrome 扩展${_apExtState?.connected ? ' · 已连' : ''}`, checked: false },
        { type: 'separator' },
        ...slots.filter(s => !(isElectronCdp && s.slot === 'shared')).map(s => ({
          id: `slot:${s.slot}`,
          label: `${liveSlotDisplayName(s.slot)}${s.running ? ' · 运行中' : ''} (:${s.port || ''})`,
          checked: false,
        })),
      ];
    } else {
      const curScope = _currentBrowserSlotScope();
      items = [
        { id: 'scope:shared', label: '任务默认走右栏内置共享（标签组隔离）', checked: curScope === 'shared' },
        { id: 'scope:line', label: '任务按项目隔离独立无头浏览器', checked: curScope === 'line' },
        { type: 'separator' },
        { id: 'cmd:popout', label: '弹出独立大窗口' },
        ...(!isElectronCdp ? [{ id: 'act:visible', label: '在桌面 Chrome 窗口打开当前页' }] : []),
        { type: 'separator' },
        { id: 'native:reset', label: '清空内置浏览器登录态与缓存' },
      ];
    }
    const sel = await window.apliotNative.browserPopupMenu(items, r.left, r.bottom + 4).catch(() => null);
    const pick = String(sel?.selectedId || '');
    if (!pick) return;
    if (pick === 'scope:shared' || pick === 'scope:line') {
      const nextScope = pick.slice(6);
      try {
        await api('/api/ui/prefs', { browser_slot_scope: nextScope });
        _apLiveMeta.slot_scope = nextScope;
        if (typeof data !== 'undefined' && data?.browser_pool) data.browser_pool.slot_scope = nextScope;
        if (typeof data !== 'undefined' && data?.ui_prefs) data.ui_prefs.browser_slot_scope = nextScope;
        toast(nextScope === 'shared' ? '已切换：任务默认运行在右栏内置浏览器（按标签组隔离）' : '已切换：任务按项目隔离独立无头浏览器');
      } catch (err) {
        toast(err?.message || '切换浏览器模式失败');
      }
      return;
    }
    const activeNative = (_apLiveNativeState.tabs || []).find(t => t.id === _apLiveNativeState.active_tab_id) || _apLiveNativeState.tabs?.[0];
    const nativeUrl = activeNative?.url && activeNative.url !== 'about:blank' ? activeNative.url : '';
    if (pick === 'slot:__native__') return;
    if (pick === 'engine:ext') {
      _apLiveEngine = 'ext';
      _apLiveLastNativeSyncKey = '';
      _flushNativeBrowserSync({ visible: false });
      fetchExtBridgeStatus().then(() => renderBrowserLiveView()).catch(() => renderBrowserLiveView());
      return;
    }
    if (pick === 'native:copycdp') {
      try { await navigator.clipboard.writeText(cdpUrl); toast('已复制 CDP 地址 ' + cdpUrl); } catch { toast(cdpUrl); }
      return;
    }
    if (pick.startsWith('slot:')) {
      await openBrowserLive(pick.slice(5), { forceModal: _apLiveHostMode === 'modal', forceCdp: true, keepTaskCtx: true, ...(nativeUrl ? { url: nativeUrl } : {}) });
      return;
    }
    if (pick === 'cmd:popout') {
      await openBrowserLive(resolveDefaultBrowserSlot(), { forceModal: true, forceCdp: true, keepTaskCtx: true, ...(nativeUrl ? { url: nativeUrl } : {}) });
      return;
    }
    if (pick === 'act:visible') {
      await openBrowserLive(resolveDefaultBrowserSlot(), { forceCdp: true, ...(nativeUrl ? { url: nativeUrl } : {}) });
      await runBrowserPoolAction('visible').catch(() => {});
      return;
    }
    if (pick === 'native:reset') {
      const st = await window.apliotNative.browserReset().catch(() => null);
      if (st) _applyNativeBrowserState(st);
      toast('已重置内置浏览器数据');
      return;
    }
    return;
  }

  const cur = currentLiveSlotMeta();
  let html = '';
  if (kind === 'slots') {
    const sharedSlot = slots.find(s => s.slot === 'shared');
    const lineSlots = slots.filter(s => String(s.slot || '').startsWith('line_'));
    const otherSlots = slots.filter(s => s.slot !== 'shared' && !String(s.slot || '').startsWith('line_'));
    const renderSlotItem = s => `<button type="button" class="ap-org-menu-item ${s.slot === _apLiveSlot ? 'is-active' : ''}" role="menuitem" data-live-slot="${esc(s.slot)}">
      <i class="ap-opt-dot ${s.running ? 'dot-ok' : 'dot-off'}"></i>
      <span>${esc(liveSlotDisplayName(s.slot))}</span>
      <small class="ap-live-menu-meta">:${esc(s.port || '')}</small>
      ${s.slot === _apLiveSlot ? ICONS.check : ''}
    </button>`;
    const extOpt = `<button type="button" class="ap-org-menu-item" role="menuitem" data-live-engine="ext">
        <i class="ap-opt-dot ${_apExtState?.connected ? 'dot-ok' : 'dot-off'}"></i>
        <span>${browserUiText('本机')} Chrome 扩展 (专属标签组)</span>
      </button>`;
    const nativeOpt = isNativeBrowserCapable()
      ? `<button type="button" class="ap-org-menu-item" role="menuitem" data-live-slot="__native__">
          <i class="ap-opt-dot dot-ok"></i>
          <span>${isElectronChromiumCapable() ? '内置 Chromium (120Hz · 共享 CDP)' : '原生极速 (仅本地浏览)'}</span>
        </button>`
      : '';
    html = (nativeOpt ? nativeOpt + '<div class="ap-org-menu-sep" role="separator"></div>' : '')
      + (sharedSlot ? renderSlotItem(sharedSlot) : '')
      + extOpt
      + (lineSlots.length || otherSlots.length ? '<div class="ap-org-menu-sep" role="separator"></div>' : '')
      + (lineSlots.length ? lineSlots.map(renderSlotItem).join('') + (otherSlots.length ? '<div class="ap-org-menu-sep" role="separator"></div>' : '') : '')
      + otherSlots.map(renderSlotItem).join('');
  } else {
    const inOfficeFullStage = typeof page !== 'undefined' && page === 'office' && typeof officeState !== 'undefined' && Boolean(officeState.fullStage);
    const canDock = _apLiveHostMode === 'modal' && !document.fullscreenElement && !inOfficeFullStage && !(typeof isMobileViewport === 'function' && isMobileViewport());
    const curScope = _currentBrowserSlotScope();
    const nextScope = curScope === 'shared' ? 'line' : 'shared';
    html = `<button type="button" class="ap-org-menu-item" role="menuitem" data-live-scope="${nextScope}">${ICONS.globe}<span>${curScope === 'shared' ? '改用按项目独立无头隔离' : '改用右栏内置共享（推荐）'}</span></button>
      <div class="ap-org-menu-sep" role="separator"></div>
      ${cur?.running
        ? (cur.mode === 'visible'
          ? `<button type="button" class="ap-org-menu-item" role="menuitem" data-live-act="park">${ICONS.external}<span>收回后台（零重启不丢态）</span></button>`
          : `<button type="button" class="ap-org-menu-item" role="menuitem" data-live-act="front">${ICONS.external}<span>拉到前台接管（零重启）</span></button>`)
        : `<button type="button" class="ap-org-menu-item" role="menuitem" data-live-act="visible">${ICONS.external}<span>打开桌面真窗口</span></button>`}
      ${cur?.running ? `<button type="button" class="ap-org-menu-item" role="menuitem" data-live-act="${cur.mode === 'headed_bg' ? 'headless' : 'headed_bg'}">${ICONS.bolt}<span>${cur.mode === 'headed_bg' ? '切 Headless 无弹窗模式' : '切真有头后台（抗风控）'}</span></button>` : ''}
      ${cur?.running ? `<button type="button" class="ap-org-menu-item" role="menuitem" data-live-act="png_refresh">${ICONS.refresh}<span>立即刷新无损高清帧 (PNG)</span></button>` : ''}
      <button type="button" class="ap-org-menu-item" role="menuitem" data-live-quality="${_apLiveQuality === 'hd' ? 'smooth' : 'hd'}">${ICONS.bolt}<span>${_apLiveQuality === 'hd' ? '切换流畅优先 (推荐高帧率)' : '切换高清 Retina 画质'}</span></button>
      ${_apLiveHostMode === 'inline'
        ? `<button type="button" class="ap-org-menu-item" role="menuitem" data-live-cmd="popout">${ICONS.expand}<span>弹出独立大窗口</span></button>`
        : (canDock ? `<button type="button" class="ap-org-menu-item" role="menuitem" data-live-cmd="dock">${ICONS.sidebar}<span>停靠回右侧栏</span></button>` : '')}
      <button type="button" class="ap-org-menu-item" role="menuitem" data-live-cmd="toggleime">${ICONS.compose}<span>${_apLiveShowImeBar ? '隐藏底部文本输入条' : '显示底部文本输入条'}</span></button>
      <div class="ap-org-menu-sep" role="separator"></div>
      <button type="button" class="ap-org-menu-item" role="menuitem" data-live-act="reset">${ICONS.refresh}<span>重置当前登录态</span></button>
      ${cur?.running ? `<button type="button" class="ap-org-menu-item is-danger" role="menuitem" data-live-act="stop">${ICONS.stop}<span>停止当前浏览器</span></button>` : ''}`;
  }
  const menu = document.createElement('div');
  menu.id = 'apLiveMenu';
  menu.className = 'ap-org-menu ap-live-popmenu';
  menu.dataset.menuKind = kind;
  menu.setAttribute('role', 'menu');
  menu.innerHTML = html;
  const host = document.fullscreenElement || document.body;
  host.appendChild(menu);
  const r = triggerEl.getBoundingClientRect();
  const mr = menu.getBoundingClientRect();
  const left = Math.max(8, Math.min(window.innerWidth - mr.width - 8, r.right - mr.width));
  const top = Math.min(window.innerHeight - mr.height - 8, r.bottom + 6);
  menu.style.left = `${Math.round(left)}px`;
  menu.style.top = `${Math.round(top)}px`;
}

function _dismissNativeOverlaysForInline() {
  if (typeof document === 'undefined') return;
  if (typeof settingsOpen !== 'undefined' && settingsOpen) {
    settingsOpen = false;
  }
  const sm = document.getElementById('settingsModalRoot');
  if (sm && !sm.hidden) {
    sm.hidden = true;
    sm.innerHTML = '';
  }
  const mainModal = document.getElementById('modal');
  if (mainModal?.open && typeof close === 'function') {
    try { close(); } catch {}
  }
  for (const dlg of document.querySelectorAll('dialog[open]')) {
    try { dlg.close(); } catch { dlg.removeAttribute('open'); }
  }
  if (typeof closeApPicker === 'function') {
    try { closeApPicker(); } catch {}
  }
  document.getElementById('apPopover')?.remove();
  if (typeof closeOverviewPopover === 'function') {
    try { closeOverviewPopover(); } catch {}
  }
  document.getElementById('apOverviewPopover')?.remove();
  if (typeof hideApPreviewCard === 'function') {
    try { hideApPreviewCard(); } catch {}
  }
  document.getElementById('apPreviewCard')?.classList?.remove('is-open');
  if (typeof closeBrowserLiveMenu === 'function') {
    try { closeBrowserLiveMenu(); } catch {}
  }
  if (typeof closeItemMenu === 'function') {
    try { closeItemMenu(); } catch {}
  }
  if (typeof closeOrgMenu === 'function') {
    try { closeOrgMenu(); } catch {}
  }
  if (typeof closeSessionMenu === 'function') {
    try { closeSessionMenu(); } catch {}
  }
  if (typeof closeMsgActionsMenu === 'function') {
    try { closeMsgActionsMenu(); } catch {}
  }
  for (const menuId of ['apLiveMenu', 'apItemMenu', 'apOrgMenu', 'apSessionMenu', 'apMsgActionsMenu']) {
    document.getElementById(menuId)?.remove();
  }
  document.getElementById('apBrowserOverlay')?.remove();
}

function _isSameWorkbenchOriginUrl(u) {
  if (!u || (u.protocol !== 'http:' && u.protocol !== 'https:')) return false;
  if (typeof window === 'undefined' || !window.location?.href) return false;
  let base;
  try {
    base = new URL(window.location.href);
  } catch {
    return false;
  }
  const targetPort = u.port || (u.protocol === 'https:' ? '443' : '80');
  const basePort = base.port || (base.protocol === 'https:' ? '443' : '80');
  if (targetPort !== basePort) return false;
  const targetHost = u.hostname.toLowerCase();
  const baseHost = base.hostname.toLowerCase();
  if (targetHost === baseHost) return true;
  const localHosts = new Set(['127.0.0.1', 'localhost']);
  return localHosts.has(targetHost) && localHosts.has(baseHost);
}

function isWorkbenchSameOriginRoot(rawOrUrl) {
  let u = rawOrUrl;
  if (typeof u === 'string') {
    try {
      u = new URL(u, typeof window !== 'undefined' ? window.location.href : 'http://127.0.0.1:8765');
    } catch {
      return false;
    }
  }
  if (!_isSameWorkbenchOriginUrl(u)) return false;
  const p = u.pathname || '/';
  return p === '' || p === '/' || p === '/index.html';
}

function isWorkbenchDownloadHref(rawOrUrl) {
  let u = rawOrUrl;
  if (typeof u === 'string') {
    try {
      u = new URL(u, typeof window !== 'undefined' ? window.location.href : 'http://127.0.0.1:8765');
    } catch {
      return false;
    }
  }
  if (!_isSameWorkbenchOriginUrl(u)) return false;
  return u.searchParams.get('download') === '1';
}

async function openWorkbenchLink(rawUrl, opts = {}) {
  const raw = String(rawUrl || '').trim();
  if (!raw) return false;
  let parsed;
  try {
    parsed = new URL(raw, typeof window !== 'undefined' ? window.location.href : undefined);
  } catch {
    return false;
  }
  if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') return false;
  const href = parsed.href;
  const mob = typeof isMobileViewport === 'function' && isMobileViewport();
  if (opts.external || (!opts.forceEmbedded && mob)) {
    if (typeof window !== 'undefined' && window.apliotNative?.isNative && typeof window.apliotNative.openExternal === 'function') {
      await window.apliotNative.openExternal(href).catch(() => {});
    } else if (typeof window !== 'undefined') {
      window.open(href, '_blank', 'noopener,noreferrer');
    }
    return true;
  }
  const nativeCapable = isNativeBrowserCapable();
  await openBrowserLive(nativeCapable ? '__native__' : '', {
    url: href,
    newTab: opts.newTab !== false,
    reuseBlank: opts.reuseBlank !== false,
    forceInline: true,
    preferNative: true,
    fallbackExternalOnError: !nativeCapable,
  });
  return true;
}

async function openBrowserLive(slotId = '', opts = {}) {
  const seq = ++_apLiveOpenSeq;
  const mob = typeof isMobileViewport === 'function' && isMobileViewport();
  const forceInline = Boolean(opts.forceInline && !mob);
  let inOfficeFullStage = typeof page !== 'undefined' && page === 'office' && typeof officeState !== 'undefined' && Boolean(officeState.fullStage);
  if (forceInline) {
    _dismissNativeOverlaysForInline();
    if (inOfficeFullStage && typeof officeState !== 'undefined') {
      officeState.fullStage = false;
      officeState.floatDrawerOpen = false;
      inOfficeFullStage = false;
      if (typeof render === 'function') render();
    }
    if (typeof document !== 'undefined' && document.fullscreenElement) {
      try { document.exitFullscreen?.().catch?.(() => {}); } catch {}
    }
  }
  const useModal = forceInline ? false : Boolean(opts.forceModal || document.fullscreenElement || inOfficeFullStage || mob);
  const forceNativeSlot = Boolean(
    opts.preferNative
    && isNativeBrowserCapable()
    && !useModal
    && !opts.forceCdp
    && !(opts.taskCtx && opts.taskCtx.taskId)
  );
  const resolvedTargetSlot = forceNativeSlot
    ? '__native__'
    : ((slotId && slotId !== '__native__') ? slotId : (slotId === '__native__' ? '__native__' : resolveDefaultBrowserSlot()));
  const electronAutoNative = Boolean(
    isElectronChromiumCapable()
    && !useModal
    && !opts.forceCdp
    && (resolvedTargetSlot === 'shared' || resolvedTargetSlot === '__native__')
  );
  const wantNative = Boolean(
    electronAutoNative
    || (
      isNativeBrowserCapable()
      && !useModal
      && !opts.forceCdp
      && !(opts.taskCtx && opts.taskCtx.taskId)
      && resolvedTargetSlot === '__native__'
    )
  );
  _apLiveEngine = 'pool';
  _apLiveMode = wantNative ? 'native' : 'cdp';
  stopBrowserWs();
  if (resolvedTargetSlot && resolvedTargetSlot !== '__native__') _apLiveSlot = resolvedTargetSlot;
  else _apLiveSlot = 'shared';
  _apLiveTaskCtx = opts.taskCtx && opts.taskCtx.taskId ? opts.taskCtx : (_apLiveTaskCtx && opts.keepTaskCtx ? _apLiveTaskCtx : null);
  _apLiveError = '';
  _apLiveStarting = !wantNative;

  if (useModal) {
    detachBrowserLiveStream();
    _apLiveHostMode = 'modal';
    let ov = document.getElementById('apBrowserOverlay');
    if (!ov) {
      ov = document.createElement('div');
      ov.id = 'apBrowserOverlay';
      ov.className = 'ap-live-backdrop';
      const host = document.fullscreenElement || document.body;
      host.appendChild(ov);
    }
  } else {
    const ov = document.getElementById('apBrowserOverlay');
    if (ov) ov.remove();
    _apLiveHostMode = 'inline';
    if (typeof ctxBrowserOpen !== 'undefined') ctxBrowserOpen = true;
    if (typeof setCtxPanelOpen === 'function') setCtxPanelOpen(true);
    if (typeof page !== 'undefined' && page === 'office' && typeof officeState !== 'undefined') {
      officeState.drawerCollapsed = true;
      officeState.floatDrawerOpen = false;
    }
    if (typeof renderContextSidePanel === 'function') renderContextSidePanel();
    _apLiveOpening = true;
    try {
      if (typeof setCtxPanelMode === 'function') setCtxPanelMode('browser');
    } finally {
      _apLiveOpening = false;
    }
  }

  if (wantNative) {
    stopBrowserLiveSync();
    stopBrowserResizeObserver();
    const targetUrl = String(opts.url || '').trim();
    const activeLine = String(opts.line || _currentBrowserProjectLine() || '').trim();
    _apLiveLastProjectLine = activeLine;
    try {
      const prevIds = new Set((_apLiveNativeState.tabs || []).map(tb => tb.id));
      let st = null;
      if (targetUrl) {
        let useNewTab = Boolean(opts.newTab);
        if (!useNewTab && activeLine) {
          const curActive = (_apLiveNativeState.tabs || []).find(tb => tb.id === _apLiveNativeState.active_tab_id);
          if (!curActive || !_tabBelongsToProject(curActive, activeLine)) {
            useNewTab = true;
          }
        }
        st = useNewTab
          ? await window.apliotNative.browserNewTab(targetUrl, {
              reuseBlank: opts.reuseBlank !== false,
              ...(activeLine ? { line: activeLine } : {}),
            })
          : await window.apliotNative.browserNavigate(targetUrl, '', activeLine ? { line: activeLine } : {});
        if (st && activeLine) _recordClientTabLine(st, activeLine, prevIds);
      } else {
        st = await window.apliotNative.browserState();
      }
      if (seq !== _apLiveOpenSeq) return;
      if (!st || !Array.isArray(st.tabs)) {
        throw new Error('内置浏览器未返回有效标签状态');
      }
      let nextActiveId = String(st.active_tab_id || '');
      const viewState = _resolveVisibleBrowserTabs(st.tabs, nextActiveId, { activeLine });
      if (!targetUrl) {
        let pickTab = null;
        if (viewState.filterByProject) {
          if (viewState.visibleActiveTab && viewState.visibleActiveTab.id !== nextActiveId) {
            pickTab = viewState.visibleActiveTab;
          }
        } else {
          const activeRec = st.tabs.find(tb => tb.id === nextActiveId);
          const activeIsBlank = !activeRec || !activeRec.url || activeRec.url === 'about:blank';
          if (activeIsBlank) {
            const nonBlankTabs = st.tabs.filter(tb => tb.url && tb.url !== 'about:blank');
            const lineMatch = activeLine ? nonBlankTabs.find(tb => _tabBelongsToProject(tb, activeLine)) : null;
            pickTab = lineMatch || nonBlankTabs[nonBlankTabs.length - 1] || null;
          }
        }
        if (pickTab && pickTab.id && pickTab.id !== nextActiveId) {
          try {
            const actSt = await window.apliotNative.browserActivateTab(pickTab.id);
            if (actSt && Array.isArray(actSt.tabs)) {
              st.tabs = actSt.tabs;
              nextActiveId = String(actSt.active_tab_id || pickTab.id);
            } else {
              nextActiveId = pickTab.id;
            }
          } catch {}
        }
      }
      _apLiveError = '';
      _apLivePendingRetryUrl = '';
      _apLiveNativeState = {
        mode: 'native',
        tabs: st.tabs,
        active_tab_id: nextActiveId,
        canGoBack: Boolean(st.canGoBack),
        canGoForward: Boolean(st.canGoForward),
        isLoading: Boolean(st.isLoading),
      };
    } catch (err) {
      if (seq !== _apLiveOpenSeq) return;
      console.error('[veeco-browser] native browser IPC failed:', err);
      _apLiveError = (err && err.message) ? String(err.message) : '无法连接内置浏览器';
      _apLivePendingRetryUrl = targetUrl;
      renderBrowserLiveView();
      syncNativeEmbeddedBrowserFrame({ immediate: true });
      if (opts.fallbackExternalOnError && targetUrl && /^https?:\/\//i.test(targetUrl)) {
        if (typeof toast === 'function') toast('内置浏览器打开失败，已改为外部打开');
        if (window.apliotNative?.isNative && typeof window.apliotNative.openExternal === 'function') {
          window.apliotNative.openExternal(targetUrl).catch(() => {});
        } else {
          try { window.open(targetUrl, '_blank', 'noopener,noreferrer'); } catch {}
        }
      } else if (typeof toast === 'function') {
        toast(`内置浏览器同步失败：${_apLiveError}`);
      }
      return;
    }
    renderBrowserLiveView();
    ensureNativeOverlayObserver();
    if (typeof requestAnimationFrame === 'function') {
      requestAnimationFrame(() => syncNativeEmbeddedBrowserFrame({ immediate: true }));
    } else {
      syncNativeEmbeddedBrowserFrame({ immediate: true });
    }
    fetchBrowserPoolSlots().catch(() => {});
    return;
  }

  if (isNativeBrowserCapable()) {
    if (_apLiveNativeSyncTimer) { clearTimeout(_apLiveNativeSyncTimer); _apLiveNativeSyncTimer = 0; }
    _apLiveLastNativeSyncKey = '';
    _flushNativeBrowserSync({ visible: false });
  }
  if (slotId === '') _apLiveSlot = resolveDefaultBrowserSlot();
  renderBrowserLiveView();
  const vp = measureLiveStageViewport();
  _apLiveLastViewport = { w: vp.width, h: vp.height };

  try {
    await fetchBrowserPoolSlots();
    if (seq !== _apLiveOpenSeq) return;
    const cur = currentLiveSlotMeta();
    const targetUrl = String(opts.url || '').trim();
    const activeLine = String(opts.line || _currentBrowserProjectLine() || '').trim();
    _apLiveLastProjectLine = activeLine;
    if (!cur?.running && opts.autoStart !== false) {
      const action = targetUrl ? 'navigate' : 'start';
      const res = await api('/api/browser/action', {
        slot: _apLiveSlot,
        action,
        ...(action === 'start' ? { mode: 'auto' } : {}),
        ...(targetUrl ? { url: targetUrl } : {}),
        ...vp,
      });
      if (seq !== _apLiveOpenSeq) return;
      if (Array.isArray(res?.slots)) _apLiveMeta = { available: true, slots: res.slots };
    } else if (cur?.running) {
      if (targetUrl) {
        const tabs = Array.isArray(cur.tabs) ? cur.tabs : [];
        const curActive = tabs.find(t => t.id === cur.active_tab_id) || tabs[0] || null;
        const activeOwned = !activeLine || !curActive || _tabBelongsToProject(curActive, activeLine);
        const canReuseBlank = opts.reuseBlank !== false
          && tabs.length === 1
          && activeOwned
          && (!tabs[0]?.url || tabs[0].url === 'about:blank');
        const navAction = ((opts.newTab && !canReuseBlank) || !activeOwned) ? 'new_tab' : 'navigate';
        const res = await api('/api/browser/action', {
          slot: _apLiveSlot,
          action: navAction,
          url: targetUrl,
          ...(navAction === 'new_tab'
            ? { activate: true, ...(activeLine ? { line: activeLine, group_name: `project:${activeLine}` } : {}) }
            : {}),
          ...vp,
        });
        if (seq !== _apLiveOpenSeq) return;
        if (Array.isArray(res?.slots)) _apLiveMeta = { available: true, slots: res.slots };
      } else if (cur.mode !== 'visible') {
        try {
          const res = await api('/api/browser/action', { slot: _apLiveSlot, action: 'resize', ...vp });
          if (seq !== _apLiveOpenSeq) return;
          if (Array.isArray(res?.slots)) _apLiveMeta = { available: true, slots: res.slots };
        } catch {}
      }
    }
    _apLiveStarting = false;
    _apLiveError = '';
    renderBrowserLiveView();
    startBrowserLiveSyncLoop();
    if (isNativeBrowserCapable()) _flushNativeBrowserSync({ visible: false, paneVisible: _isBrowserPaneVisiblyActive() });
    if (typeof requestAnimationFrame === 'function') {
      requestAnimationFrame(() => syncLiveViewportNow(false));
    } else {
      syncLiveViewportNow(false);
    }
  } catch (err) {
    if (seq !== _apLiveOpenSeq) return;
    _apLiveStarting = false;
    _apLiveError = err?.message || '无法连接浏览器池';
    renderBrowserLiveView();
    const targetUrl = String(opts.url || '').trim();
    if (opts.fallbackExternalOnError && targetUrl && /^https?:\/\//i.test(targetUrl)) {
      if (typeof toast === 'function') toast('内置浏览器池未就绪，已在新标签页打开');
      try { window.open(targetUrl, '_blank', 'noopener,noreferrer'); } catch {}
    } else if (typeof toast === 'function') {
      toast(_apLiveError);
    }
  }
}

async function _navigateCurrentBrowserProject(targetUrl) {
  const cleanUrl = String(targetUrl || '').trim();
  if (!cleanUrl) return;
  const activeLine = _currentBrowserProjectLine();
  const isInline = _apLiveHostMode === 'inline';
  const { viewState } = _resolveLiveTabsState(isInline);
  const visActive = viewState.visibleActiveTab;
  if (_apLiveMode === 'native' && isNativeBrowserCapable()) {
    const prevIds = new Set((_apLiveNativeState.tabs || []).map(tb => tb.id));
    let st;
    if (visActive && (!viewState.filterByProject || _tabBelongsToProject(visActive, activeLine))) {
      st = await window.apliotNative.browserNavigate(cleanUrl, visActive.id, activeLine ? { line: activeLine } : {});
    } else {
      st = await window.apliotNative.browserNewTab(cleanUrl, {
        activate: true,
        reuseBlank: true,
        ...(activeLine ? { line: activeLine } : {}),
      });
    }
    if (st && activeLine) _recordClientTabLine(st, activeLine, prevIds);
    if (st) _applyNativeBrowserState(st);
    return;
  }
  if (visActive && (!viewState.filterByProject || _tabBelongsToProject(visActive, activeLine))) {
    await runBrowserPoolAction('navigate', { url: cleanUrl, target_id: visActive.id });
    if (activeLine) _recordClientTabLine(visActive, activeLine);
  } else {
    await runBrowserPoolAction('new_tab', {
      url: cleanUrl,
      activate: true,
      ...(activeLine ? { line: activeLine, group_name: `project:${activeLine}` } : {}),
    });
    const curAfter = currentLiveSlotMeta();
    if (curAfter && activeLine) _recordClientTabLine(curAfter, activeLine);
  }
}

function setBrowserLiveProjectScope(nextScope) {
  const clean = nextScope === 'all' ? 'all' : 'project';
  if (_apLiveProjectScope === clean) return;
  _apLiveProjectScope = clean;
  _apLiveAutoActivatingTabId = '';
  const isInline = _apLiveHostMode === 'inline';
  const { isNativeMode, viewState } = _resolveLiveTabsState(isInline);
  renderBrowserLiveView();
  if (isNativeMode) {
    if (viewState.filterByProject && viewState.visibleActiveTab && !viewState.activeBelongsToVisible) {
      _ensureAlignedNativeActiveTab(viewState);
    }
    syncNativeEmbeddedBrowserFrame({ immediate: true });
  } else if (viewState.filterByProject && viewState.visibleActiveTab && !viewState.activeBelongsToVisible) {
    runBrowserPoolAction('activate_tab', { target_id: viewState.visibleActiveTab.id }).catch(() => {});
  }
}

function syncBrowserLiveProjectScope(nextLine) {
  const cleanLine = String(nextLine !== undefined ? nextLine : _currentBrowserProjectLine()).trim();
  const changed = cleanLine !== _apLiveLastProjectLine;
  _apLiveLastProjectLine = cleanLine;
  if (!changed) return;
  const inlineActive = Boolean(
    _apLiveHostMode === 'inline'
    && typeof ctxPanelMode !== 'undefined'
    && ctxPanelMode === 'browser'
    && typeof isCtxPanelOpen === 'function'
    && isCtxPanelOpen()
  );
  if (!inlineActive || _apLiveEngine !== 'pool') return;
  _apLiveAutoActivatingTabId = '';
  const { isNativeMode, viewState } = _resolveLiveTabsState(true);
  renderBrowserLiveView();
  if (isNativeMode) {
    if (viewState.filterByProject && viewState.visibleActiveTab && !viewState.activeBelongsToVisible) {
      _ensureAlignedNativeActiveTab(viewState);
    }
    syncNativeEmbeddedBrowserFrame({ immediate: true });
  } else if (viewState.filterByProject && viewState.visibleActiveTab && !viewState.activeBelongsToVisible) {
    runBrowserPoolAction('activate_tab', { target_id: viewState.visibleActiveTab.id }).catch(() => {});
  }
}

async function openBrowserLiveModal(slotId = '', taskCtx = null) {
  return openBrowserLive(slotId, { taskCtx });
}

async function runBrowserPoolAction(action, extra = {}) {
  const vp = measureLiveStageViewport();
  const payload = { slot: _apLiveSlot, action, ...(action === 'start' && !extra.mode ? { mode: 'auto' } : {}), ...extra };
  if (['start', 'navigate', 'resize'].includes(action)) {
    payload.width = vp.width;
    payload.height = vp.height;
    payload.dpr = vp.dpr;
    _apLiveLastViewport = { w: vp.width, h: vp.height };
  }
  const res = await api('/api/browser/action', payload);
  if (Array.isArray(res?.slots)) _apLiveMeta = { available: true, slots: res.slots };
  _apLiveStarting = false;
  _apLiveError = '';
  renderBrowserLiveView();
  if (typeof refresh === 'function') refresh(true);
}

if (typeof document !== 'undefined' && !globalThis.__apBrowserLiveBound) {
  globalThis.__apBrowserLiveBound = true;
  if (typeof window !== 'undefined') {
    window.addEventListener('resize', () => {
      if (_apLiveMode === 'native' && isNativeBrowserCapable()) syncNativeEmbeddedBrowserFrame();
    });
  }
  document.addEventListener('pointerdown', e => {
    const menu = document.getElementById('apLiveMenu');
    if (menu && !menu.contains(e.target) && !e.target.closest?.('[data-live-menu]')) {
      closeBrowserLiveMenu();
    }
  });
  document.addEventListener('click', async e => {
    const ov = document.getElementById('apBrowserOverlay');
    if (ov && (e.target === ov || e.target.closest?.('[data-live-cmd="close"]'))) {
      closeBrowserLiveModal();
      return;
    }
    const engBtn = e.target.closest?.('[data-live-engine]');
    if (engBtn) {
      closeBrowserLiveMenu();
      const nextEng = engBtn.dataset.liveEngine === 'ext' ? 'ext' : 'pool';
      if (_apLiveEngine !== nextEng) {
        _apLiveEngine = nextEng;
        if (nextEng === 'ext') {
          stopBrowserWs();
          if (isNativeBrowserCapable()) {
            _apLiveLastNativeSyncKey = '';
            _flushNativeBrowserSync({ visible: false });
          }
          fetchExtBridgeStatus().then(() => renderBrowserLiveView()).catch(() => renderBrowserLiveView());
        } else {
          renderBrowserLiveView();
          if (_apLiveMode === 'native' && isNativeBrowserCapable()) {
            syncNativeEmbeddedBrowserFrame();
          } else {
            startBrowserLiveSyncLoop();
          }
        }
      }
      return;
    }
    const extGrpBtn = e.target.closest?.('[data-ext-group]');
    if (extGrpBtn) {
      _apExtActiveGroup = extGrpBtn.dataset.extGroup || browserUiText('个人');
      renderBrowserLiveView();
      return;
    }
    const extCmdBtn = e.target.closest?.('[data-ext-cmd]');
    if (extCmdBtn) {
      const c = extCmdBtn.dataset.extCmd;
      if (c === 'copydir') {
        const dir = extCmdBtn.dataset.dir || '';
        try { await navigator.clipboard.writeText(dir); toast('已复制扩展目录路径'); } catch { toast(dir); }
        return;
      }
      if (c === 'clearpreview') {
        _apExtPreview = null;
        renderBrowserLiveView();
        return;
      }
      if (c === 'refresh') {
        try {
          await fetchExtBridgeStatus();
          renderBrowserLiveView();
          toast(_apExtState?.connected ? '已连上本机 Chrome 扩展' : '尚未检测到扩展连接');
        } catch (err) { toast(err?.message || '检测失败'); }
        return;
      }
    }
    const extActBtn = e.target.closest?.('[data-ext-act]');
    if (extActBtn) {
      const act = extActBtn.dataset.extAct;
      const tid = extActBtn.dataset.tabId || '';
      extActBtn.disabled = true;
      try {
        const res = await runExtBridgeAction(act, { tab_id: tid });
        if (act === 'focus_tab') toast('已拉起日常 Chrome 标签页');
        else if (act === 'read_dom') {
          _apExtPreview = { title: res.title || res.url || 'DOM 摘要', text_excerpt: res.text_excerpt || '(无正文内容)' };
        } else if (act === 'capture_tab') {
          if (res.captured && res.base64) {
            _apExtPreview = { title: res.title || '无损 PNG 快照', base64: res.base64 };
          } else {
            toast('该页在后台未激活，请先点「接管」或使用 DOM 读取');
          }
        } else if (act === 'ungroup_tab') {
          toast('已移出 Veeco 共享标签组');
        }
        renderBrowserLiveView();
      } catch (err) {
        toast(err?.message || '扩展操作失败');
      } finally {
        extActBtn.disabled = false;
      }
      return;
    }
    const scopeViewBtn = e.target.closest?.('[data-live-scope-view]');
    if (scopeViewBtn) {
      setBrowserLiveProjectScope(scopeViewBtn.dataset.liveScopeView || 'project');
      return;
    }
    const grpFilterBtn = e.target.closest?.('[data-live-group-filter]');
    if (grpFilterBtn) {
      _apLiveGroupFilter = grpFilterBtn.dataset.liveGroupFilter || '';
      renderBrowserLiveView();
      return;
    }
    const grpNewBtn = e.target.closest?.('[data-live-group-new]');
    if (grpNewBtn) {
      const gname = grpNewBtn.dataset.liveGroupNew || '共享';
      const gcolor = grpNewBtn.dataset.liveGroupColor || '';
      const gagent = grpNewBtn.dataset.liveGroupAgent || '';
      try {
        await runBrowserPoolAction('group_open', { group_name: gname, color: gcolor, agent: gagent, url: 'about:blank', activate: true });
        toast(`已新建「${gname}」Tab 组`);
      } catch (err) { toast(err?.message || '创建 Tab 组失败'); }
      return;
    }
    const menuBtn = e.target.closest?.('[data-live-menu]');
    if (menuBtn) {
      openBrowserLiveMenu(menuBtn.dataset.liveMenu || 'more', menuBtn);
      return;
    }
    const gotoBtn = e.target.closest?.('[data-live-goto]');
    if (gotoBtn) {
      const targetUrl = gotoBtn.dataset.liveGoto || '';
      if (targetUrl) {
        try {
          await _navigateCurrentBrowserProject(targetUrl);
        } catch (err) { toast(err?.message || '跳转失败'); }
      }
      return;
    }
    const handbackBtn = e.target.closest?.('[data-live-cmd="handback"]');
    if (handbackBtn) {
      const tid = _apLiveTaskCtx?.taskId;
      handbackBtn.disabled = true;
      if (_apLiveHostMode === 'modal') closeBrowserLiveModal();
      else _apLiveTaskCtx = null;
      if (tid && typeof submitOfficeSupplement === 'function') {
        try {
          await submitOfficeSupplement(tid, '已完成专属浏览器人工验证/登录，请基于当前已放行的浏览器状态继续执行。');
        } catch (err) {
          toast(err?.message || '交回任务失败');
        }
      }
      if (_apLiveHostMode === 'inline') renderBrowserLiveView();
      return;
    }
    const annPinBtn = e.target.closest?.('[data-ann-pin]');
    if (annPinBtn) {
      e.stopPropagation();
      _openCdpAnnComposer(annPinBtn.dataset.annPin || '');
      return;
    }
    const annCmdBtn = e.target.closest?.('[data-ann-cmd]');
    if (annCmdBtn) {
      e.stopPropagation();
      const ac = annCmdBtn.dataset.annCmd;
      if (ac === 'pin') {
        _commitCdpActiveText(true);
        _closeCdpAnnComposer(false);
      } else if (ac === 'attach' || ac === 'batch-attach') {
        await _submitCdpAnnotations(false);
      } else if (ac === 'send' || ac === 'batch-send') {
        await _submitCdpAnnotations(true);
      } else if (ac === 'delete') {
        if (_apLiveAnnActivePinId) _apLiveAnnPins = _apLiveAnnPins.filter(p => p.id !== _apLiveAnnActivePinId);
        _closeCdpAnnComposer(false);
      } else if (ac === 'batch-clear') {
        _apLiveAnnPins = [];
        _closeCdpAnnComposer(false);
      }
      return;
    }
    const cmdBtn = e.target.closest?.('[data-live-cmd]');
    if (cmdBtn) {
      const cmd = cmdBtn.dataset.liveCmd;
      closeBrowserLiveMenu();
      if (cmd === 'annotate') {
        await toggleBrowserAnnotate();
        return;
      }
      if (cmd === 'copycdp') {
        const cdp = cmdBtn.dataset.cdp || '';
        try { await navigator.clipboard.writeText(cdp); toast('已复制 CDP 地址 ' + cdp); } catch { toast(cdp); }
        return;
      }
      if (cmd === 'popout') {
        const activeNative = (_apLiveNativeState.tabs || []).find(t => t.id === _apLiveNativeState.active_tab_id) || _apLiveNativeState.tabs?.[0];
        const nativeUrl = _apLiveMode === 'native' && activeNative?.url && activeNative.url !== 'about:blank' ? activeNative.url : '';
        await openBrowserLive(_apLiveMode === 'native' ? resolveDefaultBrowserSlot() : _apLiveSlot, {
          forceModal: true,
          forceCdp: true,
          keepTaskCtx: true,
          ...(nativeUrl ? { url: nativeUrl } : {}),
        });
        return;
      }
      if (cmd === 'dock') {
        await openBrowserLive(_apLiveSlot, { forceModal: false, forceCdp: true, keepTaskCtx: true });
        return;
      }
      if (cmd === 'toggleime') {
        _apLiveShowImeBar = !_apLiveShowImeBar;
        renderBrowserLiveView();
        if (_apLiveShowImeBar) liveHostRoot()?.querySelector('#apLiveTextInput')?.focus();
        return;
      }
      if (cmd === 'retry') {
        const retryUrl = _apLivePendingRetryUrl;
        await openBrowserLive(_apLiveMode === 'native' ? '__native__' : _apLiveSlot, {
          forceModal: _apLiveHostMode === 'modal',
          keepTaskCtx: true,
          ...(retryUrl ? { url: retryUrl, newTab: true, reuseBlank: true } : {}),
        });
        return;
      }
    }
    const qualBtn = e.target.closest?.('[data-live-quality]');
    if (qualBtn) {
      closeBrowserLiveMenu();
      const nextQ = qualBtn.dataset.liveQuality === 'hd' ? 'hd' : 'smooth';
      _apLiveQuality = nextQ;
      if (_apLiveWs && _apLiveWs.readyState === WebSocket.OPEN) {
        try { _apLiveWs.send(JSON.stringify({ type: 'quality', mode: nextQ })); } catch {}
      }
      toast(nextQ === 'hd' ? '已切换高清 Retina 画质' : '已切换流畅优先高帧率模式');
      return;
    }
    const scopeBtn = e.target.closest?.('[data-live-scope]');
    if (scopeBtn) {
      closeBrowserLiveMenu();
      const nextScope = scopeBtn.dataset.liveScope === 'line' ? 'line' : 'shared';
      try {
        await api('/api/ui/prefs', { browser_slot_scope: nextScope });
        _apLiveMeta.slot_scope = nextScope;
        if (typeof data !== 'undefined' && data?.browser_pool) data.browser_pool.slot_scope = nextScope;
        if (typeof data !== 'undefined' && data?.ui_prefs) data.ui_prefs.browser_slot_scope = nextScope;
        toast(nextScope === 'shared' ? '已切换：任务默认运行在右栏内置浏览器（按标签组隔离）' : '已切换：任务按项目隔离独立无头浏览器');
      } catch (err) {
        toast(err?.message || '切换浏览器模式失败');
      }
      return;
    }
    const slotBtn = e.target.closest?.('[data-live-slot]');
    if (slotBtn) {
      closeBrowserLiveMenu();
      const nextSlot = slotBtn.dataset.liveSlot || 'shared';
      await openBrowserLive(nextSlot, {
        forceModal: _apLiveHostMode === 'modal',
        forceCdp: nextSlot !== '__native__',
        keepTaskCtx: true,
      });
      return;
    }
    const tabBtn = e.target.closest?.('[data-live-tab]');
    if (tabBtn) {
      try {
        if (_apLiveMode === 'native' && isNativeBrowserCapable()) {
          _applyNativeBrowserState(await window.apliotNative.browserActivateTab(tabBtn.dataset.liveTab));
        } else {
          await runBrowserPoolAction('activate_tab', { target_id: tabBtn.dataset.liveTab });
        }
      } catch (err) {
        if (typeof toast === 'function') toast(err?.message || '切换标签页失败');
      }
      return;
    }
    const closeTabBtn = e.target.closest?.('[data-live-closetab]');
    if (closeTabBtn) {
      try {
        const closingId = String(closeTabBtn.dataset.liveClosetab || '');
        const { viewState } = _resolveLiveTabsState(_apLiveHostMode === 'inline');
        const visIds = (viewState.visibleTabs || []).map(tb => tb.id);
        const closeIdx = visIds.indexOf(closingId);
        const remVis = visIds.filter(id => id !== closingId);
        const preferredNextTabId = remVis.length ? remVis[Math.min(Math.max(0, closeIdx), remVis.length - 1)] : '';
        _apLiveClientTabLines.delete(closingId);
        if (_apLiveMode === 'native' && isNativeBrowserCapable()) {
          _applyNativeBrowserState(await window.apliotNative.browserCloseTab(closingId, preferredNextTabId ? { preferredNextTabId } : {}));
        } else {
          await runBrowserPoolAction('close_tab', { target_id: closingId });
          if (preferredNextTabId) {
            await runBrowserPoolAction('activate_tab', { target_id: preferredNextTabId }).catch(() => {});
          }
        }
      } catch (err) {
        if (typeof toast === 'function') toast(err?.message || '关闭标签页失败');
      }
      return;
    }
    const keyBtn = e.target.closest?.('[data-live-key]');
    if (keyBtn) {
      await sendLiveInputFast({ slot: _apLiveSlot, type: 'key', key: keyBtn.dataset.liveKey });
      return;
    }
    const actBtn = e.target.closest?.('[data-live-act]');
    if (actBtn) {
      const act = actBtn.dataset.liveAct;
      closeBrowserLiveMenu();
      actBtn.disabled = true;
      try {
        const activeLine = _currentBrowserProjectLine();
        if (_apLiveMode === 'native' && isNativeBrowserCapable()) {
          if (act === 'new_tab') {
            const prevIds = new Set((_apLiveNativeState.tabs || []).map(tb => tb.id));
            const st = await window.apliotNative.browserNewTab('', activeLine ? { line: activeLine } : {});
            if (st && activeLine) _recordClientTabLine(st, activeLine, prevIds);
            if (st) _applyNativeBrowserState(st);
          } else if (['back', 'forward', 'reload'].includes(act)) {
            _applyNativeBrowserState(await window.apliotNative.browserNav(act));
          }
        } else {
          const extraAct = {};
          if (act === 'new_tab') {
            if (_apLiveGroupFilter) {
              const gObj = (currentLiveSlotMeta()?.groups || []).find(g => g.group_id === _apLiveGroupFilter);
              if (gObj?.name) {
                extraAct.group_name = gObj.name;
                extraAct.color = gObj.color || '';
                extraAct.agent = gObj.agent || '';
              }
            }
            if (activeLine) {
              extraAct.line = activeLine;
              if (!extraAct.group_name) extraAct.group_name = `project:${activeLine}`;
            }
          }
          await runBrowserPoolAction(act, extraAct);
          if (act === 'new_tab' && activeLine) {
            const curAfter = currentLiveSlotMeta();
            if (curAfter) _recordClientTabLine(curAfter, activeLine);
          }
        }
      } catch (err) {
        toast(err?.message || '操作失败');
      } finally {
        actBtn.disabled = false;
      }
    }
  });

  document.addEventListener('submit', async e => {
    if (e.target.id === 'apLiveUrlForm') {
      e.preventDefault();
      const root = liveHostRoot();
      const val = root?.querySelector('#apLiveUrlInput')?.value?.trim();
      if (!val) return;
      try {
        if (_apLiveEngine === 'ext') {
          const normUrl = /^https?:\/\//i.test(val) ? val : (/^(localhost|127\.0\.0\.1)(:|\/|$)/i.test(val) ? `http://${val}` : `https://${val}`);
          await runExtBridgeAction('open_tab', { url: normUrl, group_name: _apExtActiveGroup, color: 'yellow', activate: false });
          const inp = root?.querySelector('#apLiveUrlInput');
          if (inp) inp.value = '';
          renderBrowserLiveView();
          toast(`已在 Chrome 后台静默打开至「Veeco · ${_apExtActiveGroup}」`);
        } else {
          await _navigateCurrentBrowserProject(val);
        }
      } catch (err) { toast(err?.message || '跳转失败'); }
      return;
    }
    if (e.target.id === 'apLiveTextForm') {
      e.preventDefault();
      const root = liveHostRoot();
      const inp = root?.querySelector('#apLiveTextInput');
      const txt = inp?.value || '';
      if (!txt) return;
      const res = await sendLiveInputFast({ slot: _apLiveSlot, type: 'text', text: txt });
      if (res) {
        if (inp) inp.value = '';
      } else {
        toast('文本发送失败');
      }
    }
  });

  document.addEventListener('mousedown', e => {
    const wrap = e.target.closest?.('#apLiveViewportWrap');
    if (!wrap || e.target.closest?.('.ap-live-start-card')) return;
    if (_apLiveAnnActive && !_apLiveAnnPassthrough && _apLiveMode !== 'native') {
      if (e.target.closest?.('#apLiveAnnBanner, #apLiveAnnComposer, .ap-live-ann-pin-badge')) return;
      if (e.button !== 0) return;
      e.preventDefault();
      if (_apLiveAnnActivePinId) {
        const curPin = _apLiveAnnPins.find(p => p.id === _apLiveAnnActivePinId);
        const inp = liveHostRoot()?.querySelector('#apLiveAnnInput');
        if (curPin && String(inp?.value || '').trim()) {
          curPin.comment = String(inp.value || '').trim();
          curPin.saved = true;
        } else if (curPin && !curPin.saved) {
          _apLiveAnnPins = _apLiveAnnPins.filter(p => p.id !== curPin.id);
        }
        _apLiveAnnActivePinId = '';
        _renderCdpAnnotateLayer();
      }
      const pt = browserLivePoint(e);
      if (pt.outside) return;
      _apLiveAnnDrag = { startPt: pt, startX: e.clientX, startY: e.clientY, curX: e.clientX, curY: e.clientY, dragging: false };
      return;
    }
    e.preventDefault();
    const proxy = wrap.querySelector('#apLiveImeProxy');
    if (proxy) proxy.focus({ preventScroll: true });
    else wrap.focus({ preventScroll: true });
    const pt = browserLivePoint(e);
    if (pt.outside) return;
    _apLivePointer = {
      startPt: pt,
      startX: e.clientX,
      startY: e.clientY,
      button: e.button === 2 ? 'right' : (e.button === 1 ? 'middle' : 'left'),
      dragging: false,
      detail: e.detail || 1,
    };
  });

  document.addEventListener('mousemove', e => {
    if (_apLiveAnnActive && !_apLiveAnnPassthrough && _apLiveMode !== 'native') {
      if (_apLiveAnnDrag) {
        _apLiveAnnDrag.curX = e.clientX;
        _apLiveAnnDrag.curY = e.clientY;
        const dx = Math.abs(_apLiveAnnDrag.curX - _apLiveAnnDrag.startX);
        const dy = Math.abs(_apLiveAnnDrag.curY - _apLiveAnnDrag.startY);
        if (dx > 8 || dy > 8) {
          _apLiveAnnDrag.dragging = true;
          _apLiveAnnHover = null;
          _renderCdpAnnotateHover();
          const wrap = document.getElementById('apLiveViewportWrap');
          const dragEl = liveHostRoot()?.querySelector('#apLiveAnnDrag');
          if (wrap && dragEl) {
            const wr = wrap.getBoundingClientRect();
            const x = Math.min(_apLiveAnnDrag.startX, _apLiveAnnDrag.curX) - wr.left;
            const y = Math.min(_apLiveAnnDrag.startY, _apLiveAnnDrag.curY) - wr.top;
            _setBoxElRect(dragEl, { x, y, width: dx, height: dy });
            dragEl.classList.add('is-show');
          }
        }
        return;
      }
      if (!_apLiveAnnActivePinId && e.target.closest?.('#apLiveAnnBackdrop')) {
        const nowI = Date.now();
        if (!_apLiveAnnHoverInFlight && nowI - _apLiveAnnLastInspectAt >= 90) {
          const pt = browserLivePoint(e);
          if (!pt.outside) {
            _apLiveAnnLastInspectAt = nowI;
            _apLiveAnnHoverInFlight = true;
            api('/api/browser/action', { slot: _apLiveSlot, action: 'inspect_point', rx: pt.rx, ry: pt.ry, with_styles: false })
              .then(res => {
                if (_apLiveAnnActive && !_apLiveAnnDrag?.dragging && !_apLiveAnnActivePinId && res?.inspect?.ok && res.inspect.element) {
                  _apLiveAnnHover = res.inspect.element;
                  _renderCdpAnnotateHover();
                }
              })
              .catch(() => {})
              .finally(() => { _apLiveAnnHoverInFlight = false; });
          }
        }
      }
      return;
    }
    if (!_apLivePointer) {
      if (_apLiveWs && _apLiveWs.readyState === WebSocket.OPEN && e.target.closest?.('#apLiveViewportWrap') && !e.target.closest?.('.ap-live-start-card')) {
        const nowH = Date.now();
        if (nowH - _apLiveLastHoverAt >= 28) {
          _apLiveLastHoverAt = nowH;
          const pt = browserLivePoint(e);
          if (!pt.outside) sendLiveInputFast({ slot: _apLiveSlot, type: 'mousemove', rx: pt.rx, ry: pt.ry, x: pt.x, y: pt.y, buttons: 0 });
        }
      }
      return;
    }
    const dist = Math.hypot(e.clientX - _apLivePointer.startX, e.clientY - _apLivePointer.startY);
    if (!_apLivePointer.dragging && dist > 5) {
      _apLivePointer.dragging = true;
      sendLiveInputFast({
        slot: _apLiveSlot,
        type: 'mousedown',
        rx: _apLivePointer.startPt.rx,
        ry: _apLivePointer.startPt.ry,
        x: _apLivePointer.startPt.x,
        y: _apLivePointer.startPt.y,
        button: _apLivePointer.button,
      });
    }
    if (!_apLivePointer.dragging) return;
    const nowMs = Date.now();
    const minInterval = (_apLiveWs && _apLiveWs.readyState === WebSocket.OPEN) ? 16 : 50;
    if (nowMs - _apLiveLastMoveAt < minInterval) return;
    _apLiveLastMoveAt = nowMs;
    const pt = browserLivePoint(e);
    sendLiveInputFast({ slot: _apLiveSlot, type: 'mousemove', rx: pt.rx, ry: pt.ry, x: pt.x, y: pt.y, buttons: 1 });
  });

  document.addEventListener('mouseup', async e => {
    if (_apLiveAnnDrag) {
      const ds = _apLiveAnnDrag;
      _apLiveAnnDrag = null;
      const dragEl = liveHostRoot()?.querySelector('#apLiveAnnDrag');
      if (dragEl) dragEl.classList.remove('is-show');
      const endPt = browserLivePoint(e);
      if (ds.dragging) {
        const rx = Math.min(ds.startPt.rx, endPt.rx);
        const ry = Math.min(ds.startPt.ry, endPt.ry);
        const rw = Math.max(0.01, Math.abs(endPt.rx - ds.startPt.rx));
        const rh = Math.max(0.01, Math.abs(endPt.ry - ds.startPt.ry));
        try {
          const res = await api('/api/browser/action', { slot: _apLiveSlot, action: 'inspect_rect', rx, ry, rw, rh });
          const insp = res?.inspect || {};
          const pin = {
            id: 'pin-' + (++_apLiveAnnPinSeq),
            kind: 'area',
            rect: insp.rect || { x: Math.round(rx * 1280), y: Math.round(ry * 820), width: Math.round(rw * 1280), height: Math.round(rh * 820) },
            norm: insp.norm || { rx, ry, rw, rh },
            element: (insp.elements || [])[0] || null,
            elements: Array.isArray(insp.elements) ? insp.elements : [],
            page: insp.page || {},
            comment: '',
            saved: false,
          };
          _apLiveAnnPins.push(pin);
          _openCdpAnnComposer(pin.id);
        } catch (err) {
          toast(err?.message || '读取框选区域失败');
        }
        return;
      }
      try {
        const res = await api('/api/browser/action', { slot: _apLiveSlot, action: 'inspect_point', rx: ds.startPt.rx, ry: ds.startPt.ry, with_styles: true });
        const insp = res?.inspect || {};
        if (!insp.ok || !insp.element) return;
        const elInfo = insp.element;
        const pin = {
          id: 'pin-' + (++_apLiveAnnPinSeq),
          kind: 'element',
          rect: elInfo.rect || {},
          norm: elInfo.norm || { rx: ds.startPt.rx, ry: ds.startPt.ry, rw: 0.08, rh: 0.05 },
          element: elInfo,
          elements: [elInfo],
          page: insp.page || {},
          comment: '',
          saved: false,
        };
        _apLiveAnnPins.push(pin);
        _openCdpAnnComposer(pin.id);
      } catch (err) {
        toast(err?.message || '读取页面元素失败');
      }
      return;
    }
    if (!_apLivePointer) return;
    const p = _apLivePointer;
    _apLivePointer = null;
    const pt = browserLivePoint(e);
    if (!p.dragging) {
      flashLiveRipple(e);
      sendLiveInputFast({
        slot: _apLiveSlot,
        type: 'click',
        rx: p.startPt.rx,
        ry: p.startPt.ry,
        x: p.startPt.x,
        y: p.startPt.y,
        button: p.button,
        clickCount: p.detail >= 2 ? 2 : 1,
      });
    } else {
      sendLiveInputFast({
        slot: _apLiveSlot,
        type: 'mouseup',
        rx: pt.rx,
        ry: pt.ry,
        x: pt.x,
        y: pt.y,
        button: p.button,
      });
    }
  });

  document.addEventListener('touchstart', e => {
    const wrap = e.target.closest?.('#apLiveViewportWrap');
    if (!wrap || e.target.closest?.('.ap-live-start-card') || !e.touches?.length) return;
    const t = e.touches[0];
    _apLiveTouch = { startX: t.clientX, startY: t.clientY, lastX: t.clientX, lastY: t.clientY, moved: false };
  }, { passive: true });

  document.addEventListener('touchmove', e => {
    if (!_apLiveTouch || !e.touches?.length || !e.target.closest?.('#apLiveViewportWrap')) return;
    const t = e.touches[0];
    const dx = _apLiveTouch.lastX - t.clientX;
    const dy = _apLiveTouch.lastY - t.clientY;
    if (Math.hypot(t.clientX - _apLiveTouch.startX, t.clientY - _apLiveTouch.startY) > 8) {
      _apLiveTouch.moved = true;
    }
    _apLiveTouch.lastX = t.clientX;
    _apLiveTouch.lastY = t.clientY;
    if (_apLiveTouch.moved) {
      e.preventDefault();
      const pt = browserLivePoint({ clientX: t.clientX, clientY: t.clientY });
      sendLiveInputFast({ slot: _apLiveSlot, type: 'wheel', rx: pt.rx, ry: pt.ry, x: pt.x, y: pt.y, deltaX: dx * 1.4, deltaY: dy * 1.4 });
    }
  }, { passive: false });

  document.addEventListener('touchend', e => {
    if (!_apLiveTouch) return;
    const tState = _apLiveTouch;
    _apLiveTouch = null;
    if (!tState.moved) {
      const pt = browserLivePoint({ clientX: tState.startX, clientY: tState.startY });
      if (!pt.outside) {
        sendLiveInputFast({ slot: _apLiveSlot, type: 'click', rx: pt.rx, ry: pt.ry, x: pt.x, y: pt.y, button: 'left', clickCount: 1 });
      }
    }
  }, { passive: true });

  document.addEventListener('contextmenu', e => {
    if (e.target.closest?.('#apLiveViewportWrap')) e.preventDefault();
  });

  function flushLiveWheel() {
    if (_apLiveWheelInFlight || !_apLiveWheelPending) return;
    const batch = _apLiveWheelPending;
    _apLiveWheelPending = null;
    const payload = {
      slot: _apLiveSlot,
      type: 'wheel',
      rx: batch.rx,
      ry: batch.ry,
      x: batch.x,
      y: batch.y,
      deltaX: batch.dx,
      deltaY: batch.dy,
    };
    if (_apLiveWs && _apLiveWs.readyState === WebSocket.OPEN && _apLiveWsSlot === _apLiveSlot) {
      sendLiveInputFast(payload);
      return;
    }
    _apLiveWheelInFlight = true;
    api('/api/browser/input', payload)
      .catch(() => null)
      .finally(() => {
        _apLiveWheelInFlight = false;
        if (_apLiveWheelPending) {
          clearTimeout(_apLiveWheelTimer);
          _apLiveWheelTimer = setTimeout(() => {
            _apLiveWheelTimer = 0;
            flushLiveWheel();
          }, 16);
        }
      });
  }

  document.addEventListener('wheel', e => {
    if (!e.target.closest?.('#apLiveViewportWrap')) return;
    if (_apLiveAnnActive && !_apLiveAnnPassthrough && _apLiveMode !== 'native') {
      e.preventDefault();
      return;
    }
    e.preventDefault();
    const pt = browserLivePoint(e);
    if (_apLiveWheelPending) {
      _apLiveWheelPending.dx += e.deltaX;
      _apLiveWheelPending.dy += e.deltaY;
      _apLiveWheelPending.rx = pt.rx;
      _apLiveWheelPending.ry = pt.ry;
      _apLiveWheelPending.x = pt.x;
      _apLiveWheelPending.y = pt.y;
    } else {
      _apLiveWheelPending = { dx: e.deltaX, dy: e.deltaY, rx: pt.rx, ry: pt.ry, x: pt.x, y: pt.y };
    }
    const batchMs = (_apLiveWs && _apLiveWs.readyState === WebSocket.OPEN) ? 12 : 28;
    if (!_apLiveWheelTimer && !_apLiveWheelInFlight) {
      _apLiveWheelTimer = setTimeout(() => {
        _apLiveWheelTimer = 0;
        flushLiveWheel();
      }, batchMs);
    }
  }, { passive: false });

  document.addEventListener('keydown', e => {
    const activeEl = document.activeElement;
    const activeId = activeEl?.id;
    if (activeId === 'apLiveAnnInput') {
      if (e.key === 'Escape') {
        e.preventDefault();
        e.stopImmediatePropagation();
        _closeCdpAnnComposer(true);
        return;
      }
      if (e.key === 'Enter' && (e.metaKey || e.ctrlKey) && !e.isComposing) {
        e.preventDefault();
        e.stopImmediatePropagation();
        _commitCdpActiveText(true);
        _closeCdpAnnComposer(false);
        return;
      }
      if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) {
        e.preventDefault();
        e.stopImmediatePropagation();
        _submitCdpAnnotations(true);
        return;
      }
      return;
    }
    if (_apLiveAnnActive && _apLiveMode !== 'native') {
      const inEditable = Boolean(activeEl && (activeEl.tagName === 'INPUT' || activeEl.tagName === 'TEXTAREA' || activeEl.isContentEditable));
      if (e.key === 'Escape') {
        e.preventDefault();
        e.stopImmediatePropagation();
        if (_apLiveAnnActivePinId) _closeCdpAnnComposer(true);
        else toggleBrowserAnnotate(false);
        return;
      }
      if (e.code === 'Space' && !inEditable) {
        e.preventDefault();
        e.stopImmediatePropagation();
        if (!_apLiveAnnPassthrough) {
          _apLiveAnnPassthrough = true;
          _apLiveAnnHover = null;
          _renderCdpAnnotateLayer();
        }
        return;
      }
    }
    const ov = document.getElementById('apBrowserOverlay');
    if (ov && e.key === 'Escape') {
      e.preventDefault();
      e.stopImmediatePropagation();
      closeBrowserLiveModal();
      return;
    }
    if (activeId !== 'apLiveImeProxy' && activeId !== 'apLiveViewportWrap') return;
    if (_apLiveComposing || e.isComposing || e.keyCode === 229 || e.which === 229 || e.key === 'Process') return;
    if (['Shift', 'Control', 'Alt', 'Meta'].includes(e.key)) return;
    const mods = (e.altKey ? 1 : 0) | (e.ctrlKey ? 2 : 0) | (e.metaKey ? 4 : 0) | (e.shiftKey ? 8 : 0);
    const isSpecial = ['Enter', 'Return', 'Backspace', 'Tab', 'Escape', 'Delete', 'ArrowLeft', 'ArrowUp', 'ArrowRight', 'ArrowDown', 'Home', 'End', 'PageUp', 'PageDown'].includes(e.key);
    if (activeId === 'apLiveImeProxy') {
      const lower = String(e.key || '').toLowerCase();
      if ((e.metaKey || e.ctrlKey) && ['v', 'c', 'x', 'a'].includes(lower) && !e.altKey) {
        if (lower === 'v') return;
      }
      if (!isSpecial && !(e.metaKey || e.ctrlKey || e.altKey)) return;
    }
    e.preventDefault();
    sendLiveInputFast({ slot: _apLiveSlot, type: 'key', key: e.key, modifiers: mods });
  }, true);

  document.addEventListener('keyup', e => {
    if (e.code === 'Space' && _apLiveAnnPassthrough) {
      e.preventDefault();
      _apLiveAnnPassthrough = false;
      _renderCdpAnnotateLayer();
    }
  }, true);
}

function onNativeBrowserClosePanel() {
  _apLiveLastNativeSyncKey = '';
  if (document.getElementById('apBrowserOverlay') || _apLiveHostMode === 'modal') {
    closeBrowserLiveModal();
    return;
  }
  if (typeof closeCtxPaneTab === 'function') {
    closeCtxPaneTab('browser');
  } else {
    detachBrowserLiveStream();
  }
  if (
    typeof ctxPanelMode !== 'undefined'
    && ctxPanelMode === 'home'
    && typeof setCtxPanelOpen === 'function'
    && typeof isCtxPanelOpen === 'function'
    && isCtxPanelOpen()
  ) {
    setCtxPanelOpen(false);
    if (typeof render === 'function') render();
  }
}

async function onNativeBrowserCloseTab() {
  const isModal = Boolean(document.getElementById('apBrowserOverlay') || _apLiveHostMode === 'modal');
  if (!isModal && !(typeof ctxPanelMode !== 'undefined' && ctxPanelMode === 'browser' && typeof isCtxPanelOpen === 'function' && isCtxPanelOpen())) {
    if (isNativeBrowserCapable()) _flushNativeBrowserSync({ visible: false, paneVisible: false });
    return;
  }
  if (_apLiveEngine === 'ext') {
    onNativeBrowserClosePanel();
    return;
  }
  if (_apLiveMode === 'native' && isNativeBrowserCapable() && !isModal) {
    const viewState = _resolveVisibleBrowserTabs(_apLiveNativeState.tabs || [], _apLiveNativeState.active_tab_id);
    const visibleTabs = viewState.visibleTabs || [];
    const activeTab = viewState.visibleActiveTab;
    const activeId = activeTab?.id || '';
    if (!activeId) {
      onNativeBrowserClosePanel();
      return;
    }
    const visIds = visibleTabs.map(tb => tb.id);
    const idx = visIds.indexOf(activeId);
    const remVis = visIds.filter(id => id !== activeId);
    const preferredNextTabId = remVis.length ? remVis[Math.min(Math.max(0, idx), remVis.length - 1)] : '';
    _apLiveClientTabLines.delete(activeId);
    if (visibleTabs.length > 1 && typeof window.apliotNative?.browserCloseTab === 'function') {
      try {
        _applyNativeBrowserState(await window.apliotNative.browserCloseTab(activeId, preferredNextTabId ? { preferredNextTabId } : {}));
      } catch {}
      return;
    }
    if (typeof window.apliotNative?.browserCloseTab === 'function') {
      try {
        _applyNativeBrowserState(await window.apliotNative.browserCloseTab(activeId));
      } catch {}
    }
    onNativeBrowserClosePanel();
    return;
  }
  const { activeTab, viewState } = _resolveLiveTabsState(!isModal);
  const visibleTabs = viewState.visibleTabs || [];
  if (!activeTab?.id) {
    onNativeBrowserClosePanel();
    return;
  }
  if (visibleTabs.length > 1) {
    try {
      await runBrowserPoolAction('close_tab', { target_id: activeTab.id });
    } catch {}
    return;
  }
  if (activeTab.url && activeTab.url !== 'about:blank') {
    try {
      await runBrowserPoolAction('close_tab', { target_id: activeTab.id });
    } catch {}
  }
  onNativeBrowserClosePanel();
}

if (typeof window !== 'undefined') {
  window.browserLivePoint = browserLivePoint;
  window.browserLiveRenderedRect = browserLiveRenderedRect;
  window.openBrowserLive = openBrowserLive;
  window.openWorkbenchLink = openWorkbenchLink;
  window.isWorkbenchSameOriginRoot = isWorkbenchSameOriginRoot;
  window.isWorkbenchDownloadHref = isWorkbenchDownloadHref;
  window.detachBrowserLiveStream = detachBrowserLiveStream;
  window.resumeInlineBrowserView = resumeInlineBrowserView;
  window.syncLiveViewportNow = syncLiveViewportNow;
  window.syncNativeEmbeddedBrowserFrame = syncNativeEmbeddedBrowserFrame;
  window.renderBrowserTitlebarTabs = renderBrowserTitlebarTabs;
  window.onNativeEmbeddedBrowserEvent = _applyNativeBrowserState;
  window.onNativeBrowserAnnotateEvent = onNativeBrowserAnnotateEvent;
  window.onNativeBrowserClosePanel = onNativeBrowserClosePanel;
  window.onNativeBrowserCloseTab = onNativeBrowserCloseTab;
  window.toggleBrowserAnnotate = toggleBrowserAnnotate;
  window.formatBrowserAnnotationsText = formatBrowserAnnotationsText;
  window.closeBrowserLiveMenu = closeBrowserLiveMenu;
  window.currentLiveSlotMeta = currentLiveSlotMeta;
  window.resolveDefaultBrowserSlot = resolveDefaultBrowserSlot;
  window.setBrowserLiveProjectScope = setBrowserLiveProjectScope;
  window.syncBrowserLiveProjectScope = syncBrowserLiveProjectScope;
  window._resolveVisibleBrowserTabs = _resolveVisibleBrowserTabs;
  window._resolveTabProjectLine = _resolveTabProjectLine;
}
