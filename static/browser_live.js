'use strict';

let _apLiveSlot = 'antigravity';
let _apLiveMode = 'cdp';
let _apLiveNativeState = { mode: 'native', tabs: [], active_tab_id: '', canGoBack: false, canGoForward: false, isLoading: false };
let _apLiveOverlayObs = null;
let _apLiveHostMode = 'inline';
let _apLiveMeta = { available: true, slots: [] };
let _apLiveTaskCtx = null;
let _apLivePointer = null;
let _apLiveLastMoveAt = 0;
let _apLiveInputQueue = Promise.resolve();
let _apLiveSyncTimer = null;
let _apLiveStarting = false;
let _apLiveError = '';
let _apLiveOpenSeq = 0;
let _apLiveShowImeBar = false;
let _apLiveComposing = false;
let _apLiveResizeObs = null;
let _apLiveResizeTimer = 0;
let _apLiveLastViewport = { w: 0, h: 0 };
let _apLiveWheelTimer = 0;
let _apLiveWheelPending = null;
let _apLiveWheelInFlight = false;
let _apLiveSelfHealAt = 0;

const _AP_LIVE_SLOT_NAMES = {
  antigravity: 'Antigravity',
  codex: 'Codex',
  deepseek: 'DeepSeek',
  claude: 'Claude Code',
  shared: '通用浏览器',
};

const _AP_LIVE_QUICK_LINKS = [
  { label: 'Bing', url: 'https://www.bing.com' },
  { label: '百度', url: 'https://www.baidu.com' },
  { label: 'GitHub', url: 'https://github.com' },
  { label: 'Google', url: 'https://www.google.com' },
  { label: '本地 Veeco', url: 'http://127.0.0.1:8765' },
];

function liveSlotDisplayName(slotId, short = false) {
  const s = String(slotId || '').trim().toLowerCase();
  if (short && s === 'antigravity') return 'AGY';
  if (short && s === 'claude') return 'Claude';
  if (short && s === 'shared') return '通用';
  return _AP_LIVE_SLOT_NAMES[s] || slotId || '浏览器';
}

function resolveDefaultBrowserSlot() {
  let cand = '';
  if (typeof page !== 'undefined') {
    if (page === 'session' && typeof sessionTarget !== 'undefined' && sessionTarget?.id && typeof data !== 'undefined' && data) {
      const task = (data.tasks || []).find(t => t.id === sessionTarget.id);
      cand = String(task?.runner || task?.agent || '').trim().toLowerCase();
    } else if (page === 'agent' && typeof activeThread !== 'undefined' && activeThread?.agent) {
      cand = String(activeThread.agent || '').trim().toLowerCase();
    }
  }
  const map = { claude_code: 'claude', claude: 'claude', codex: 'codex', antigravity: 'antigravity', deepseek: 'deepseek', shared: 'shared' };
  if (map[cand]) return map[cand];
  const poolSlots = Array.isArray(_apLiveMeta?.slots) && _apLiveMeta.slots.length
    ? _apLiveMeta.slots
    : (Array.isArray(typeof data !== 'undefined' ? data?.browser_pool?.slots : null) ? data.browser_pool.slots : []);
  const running = poolSlots.find(s => s.running);
  if (running?.slot) return running.slot;
  return 'antigravity';
}

function isNativeBrowserCapable() {
  return Boolean(typeof window !== 'undefined' && window.apliotNative?.isNative && window.apliotNative?.capabilities?.embeddedBrowser);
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
  if (document.getElementById('apOverviewPopover')) return true;
  if (document.getElementById('apBrowserOverlay')) return true;
  if (document.getElementById('apLiveMenu') || document.getElementById('apItemMenu') || document.getElementById('apOrgMenu') || document.getElementById('apSessionMenu')) return true;
  if (document.getElementById('apPopover')?.classList?.contains('is-open')) return true;
  if (document.getElementById('apPreviewCard')?.classList?.contains('is-open')) return true;
  return false;
}

function syncNativeEmbeddedBrowserFrame() {
  if (!isNativeBrowserCapable()) return;
  const host = document.getElementById('apLiveNativeHost');
  const startCard = host?.querySelector?.('.ap-live-start-card');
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
    && (!startCard || startCard.hidden)
  );
  if (!shouldShow) {
    window.apliotNative.browserSync({ visible: false }).catch(() => {});
    return;
  }
  const r = host.getBoundingClientRect();
  if (!r || r.width < 40 || r.height < 40) {
    window.apliotNative.browserSync({ visible: false }).catch(() => {});
    return;
  }
  const maximized = typeof isCtxMaximized === 'function' && isCtxMaximized();
  const insetL = maximized ? 8 : 0;
  window.apliotNative.browserSync({
    visible: true,
    x: r.left + insetL,
    y: r.top,
    width: Math.max(40, r.width - insetL),
    height: r.height,
    cornerRadius: 0,
  }).catch(() => {});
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
  const root = liveHostRoot();
  const activeTab = _apLiveNativeState.tabs.find(t => t.id === _apLiveNativeState.active_tab_id) || _apLiveNativeState.tabs[0] || null;
  const tabsList = liveTabsListEl();
  if (tabsList) {
    tabsList.innerHTML = _buildBrowserTabsListHtml(_apLiveNativeState.tabs, activeTab);
  }
  if (!root) return;
  const urlInp = root.querySelector('#apLiveUrlInput');
  if (urlInp && document.activeElement !== urlInp) {
    const nextUrl = activeTab?.url && activeTab.url !== 'about:blank' ? activeTab.url : '';
    if (urlInp.value !== nextUrl) urlInp.value = nextUrl;
  }
  const backBtn = root.querySelector('[data-live-act="back"]');
  if (backBtn) backBtn.disabled = !_apLiveNativeState.canGoBack;
  const fwdBtn = root.querySelector('[data-live-act="forward"]');
  if (fwdBtn) fwdBtn.disabled = !_apLiveNativeState.canGoForward;
  const startCard = root.querySelector('.ap-live-start-card');
  if (startCard) {
    const isBlank = !activeTab?.url || activeTab.url === 'about:blank';
    startCard.hidden = !isBlank;
  }
  if (_apLiveHostMode === 'inline' && typeof refreshContextSideHead === 'function') {
    refreshContextSideHead();
  }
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

function detachBrowserLiveStream() {
  stopBrowserLiveSync();
  stopBrowserResizeObserver();
  stopNativeOverlayObserver();
  clearBrowserWheelState();
  closeBrowserLiveMenu();
  _apLivePointer = null;
  const img = document.getElementById('apLiveStreamImg');
  if (img) img.removeAttribute('src');
  if (isNativeBrowserCapable()) {
    window.apliotNative.browserSync({ visible: false }).catch(() => {});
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
  return _apLiveMeta;
}

function currentLiveSlotMeta() {
  const slots = Array.isArray(_apLiveMeta?.slots) ? _apLiveMeta.slots : [];
  return slots.find(s => s.slot === _apLiveSlot) || slots[0] || null;
}

function browserLiveRenderedRect(img) {
  if (!img) return null;
  const r = img.getBoundingClientRect();
  if (!r.width || !r.height) return null;
  const cur = currentLiveSlotMeta();
  const nw = Number(img.naturalWidth || cur?.viewport_w || 1280);
  const nh = Number(img.naturalHeight || cur?.viewport_h || 820);
  let vw = nw;
  let vh = nh;
  if (cur?.viewport_w && cur?.viewport_h && img.naturalWidth && img.naturalHeight) {
    const curRatio = cur.viewport_w / cur.viewport_h;
    const imgRatioRaw = img.naturalWidth / img.naturalHeight;
    if (Math.abs(curRatio - imgRatioRaw) < 0.02 && img.naturalWidth > cur.viewport_w * 1.1) {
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
  const img = imgOverride || document.getElementById('apLiveStreamImg');
  const rr = browserLiveRenderedRect(img);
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
  const activeTab = updatedSlot.tabs?.find(t => t.id === updatedSlot.active_tab_id) || updatedSlot.tabs?.[0] || null;
  const tabsList = liveTabsListEl();
  if (tabsList) {
    tabsList.innerHTML = _buildBrowserTabsListHtml(updatedSlot.tabs || [], activeTab);
  }
  if (!root) return;
  const urlInp = root.querySelector('#apLiveUrlInput');
  if (urlInp && document.activeElement !== urlInp) {
    const nextUrl = activeTab?.url && activeTab.url !== 'about:blank' ? activeTab.url : '';
    if (urlInp.value !== nextUrl) urlInp.value = nextUrl;
  }
  const startCard = root.querySelector('.ap-live-start-card');
  if (startCard) {
    const isBlank = !activeTab?.url || activeTab.url === 'about:blank';
    startCard.hidden = !isBlank;
  }
  if (_apLiveHostMode === 'inline' && typeof refreshContextSideHead === 'function') {
    refreshContextSideHead();
  }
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
  const activeTab = tabsSource.find(t => t.id === activeTabId) || tabsSource[0] || null;
  return { isNativeMode, cur, tabsSource, activeTab };
}

function _buildBrowserTabsListHtml(tabsSource, activeTab) {
  return (tabsSource || []).map(tb => `<div class="ap-live-tab ${tb.id === activeTab?.id ? 'is-active' : ''}">
        <button type="button" class="ap-live-tab-btn truncate" data-live-tab="${esc(tb.id)}" title="${esc(tb.title || tb.url)}">${esc(tb.title || tb.url || '新标签页')}</button>
        <button type="button" class="ap-live-tab-x" data-live-closetab="${esc(tb.id)}" aria-label="关闭标签页">×</button>
      </div>`).join('')
    + `<button type="button" class="ap-live-newtab" data-live-act="new_tab" title="新建标签页" aria-label="新建标签页">＋</button>`;
}

function _buildBrowserTabsInnerHtml(isInline, tabsSource, activeTab) {
  const inlineHeaderActs = isInline ? `<div class="ap-live-tabs-acts">
      <button type="button" class="tb-btn" data-ctx-tab="home" data-tip="返回项目概览与文件" data-tip-pos="bottom" aria-label="返回项目概览与文件">${ICONS.folder}</button>
      <button type="button" class="tb-btn" data-live-cmd="popout" data-tip="弹出独立大窗口" data-tip-pos="bottom" aria-label="弹出独立大窗口">${ICONS.expand}</button>
      <button type="button" class="tb-btn is-active" data-cmd="tbrightpanel" data-tip="收起右侧面板 (⇧⌘B)" data-tip-pos="bottom" aria-label="收起右侧面板" aria-pressed="true">${ICONS.sidebar}</button>
    </div>` : '';
  return `<div class="ap-live-tabs-list">${_buildBrowserTabsListHtml(tabsSource, activeTab)}</div>${inlineHeaderActs}`;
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
  const { tabsSource, activeTab } = _resolveLiveTabsState(true);
  slotEl.hidden = false;
  slotEl.innerHTML = _buildBrowserTabsInnerHtml(true, tabsSource, activeTab);
}

function _buildLiveBodyHtml(isInline) {
  const { isNativeMode, cur, tabsSource, activeTab } = _resolveLiveTabsState(isInline);
  const curUrl = activeTab?.url && activeTab.url !== 'about:blank' ? activeTab.url : '';
  const isBlank = !curUrl;
  const vp = measureLiveStageViewport();
  const streamSrc = (!isNativeMode && cur?.running)
    ? `/api/browser/stream/${encodeURIComponent(cur.slot)}?w=${vp.width}&h=${vp.height}&dpr=${vp.dpr}&t=${Date.now()}`
    : '';
  const slotShort = isNativeMode ? '原生极速' : liveSlotDisplayName(cur.slot, true);
  const canBack = isNativeMode ? Boolean(_apLiveNativeState.canGoBack) : Boolean(cur.running);
  const canForward = isNativeMode ? Boolean(_apLiveNativeState.canGoForward) : Boolean(cur.running);
  const canReload = isNativeMode ? true : Boolean(cur.running);

  const taskbarHtml = _apLiveTaskCtx?.taskId ? `<div class="ap-live-taskbar">
      <div class="ap-live-taskbar-lead">
        <i class="ap-live-taskbar-dot" aria-hidden="true"></i>
        <span>正在为任务 <strong>${esc(_apLiveTaskCtx.taskTitle || _apLiveTaskCtx.taskId)}</strong> 接管浏览器，完成验证/登录后点击交回</span>
      </div>
      <div class="ap-live-taskbar-acts">
        ${cur?.running && cur.mode !== 'visible' ? '<button type="button" class="btn-sm" data-live-act="visible">切到桌面窗口</button>' : ''}
        <button type="button" class="btn-sm ap-live-handback-btn" data-live-cmd="handback">✓ 我已完成，交回继续执行</button>
      </div>
    </div>` : '';

  const tabsHtml = isInline ? '' : `<div class="ap-live-tabs">${_buildBrowserTabsInnerHtml(false, tabsSource, activeTab)}</div>`;

  const toolbarHtml = `<div class="ap-live-toolbar ${isInline ? 'is-inline' : ''}">
      <div class="ap-live-nav">
        <button type="button" class="icon-btn" data-live-act="back" title="后退" aria-label="后退" ${canBack ? '' : 'disabled'}>${ICONS.arrowLeft}</button>
        <button type="button" class="icon-btn" data-live-act="forward" title="前进" aria-label="前进" ${canForward ? '' : 'disabled'}>${ICONS.arrowRight}</button>
        <button type="button" class="icon-btn" data-live-act="reload" title="刷新" aria-label="刷新" ${canReload ? '' : 'disabled'}>${ICONS.refresh}</button>
      </div>
      <form id="apLiveUrlForm" class="ap-live-url-form">
        <input id="apLiveUrlInput" type="text" value="${esc(curUrl)}" placeholder="输入网址后按 Enter 打开…" aria-label="网页地址">
      </form>
      <div class="ap-live-acts">
        <button type="button" class="ap-live-slot-chip" data-live-menu="slots" title="${isNativeMode ? '原生极速渲染（120Hz）· 点击可切换 Agent 浏览器' : `切换 Agent 专属浏览器（端口 ${esc(cur.port || '')}）`}" aria-haspopup="menu">
          <i class="ap-opt-dot ${isNativeMode || cur.running ? 'dot-ok' : 'dot-off'}"></i>
          <span>${esc(slotShort)}</span>
          ${ICONS.chevronDown}
        </button>
        <button type="button" class="icon-btn" data-live-menu="more" title="浏览器更多操作" aria-label="浏览器更多操作" aria-haspopup="menu">${ICONS.moreDots}</button>
      </div>
    </div>`;

  let stageHtml = '';
  if (_apLiveStarting) {
    stageHtml = `<div class="ap-live-empty is-loading">
      <span class="ap-live-spinner" aria-hidden="true"></span>
      <strong>正在打开 ${esc(liveSlotDisplayName(cur.slot))} 浏览器…</strong>
      <p class="hint">独立持久化 Profile 与登录态自动就绪，无需手动启动。</p>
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
          <strong>在上方输入网址开始浏览</strong>
          <p class="hint">当前使用 macOS 原生极速视图（Retina 120Hz 零延迟）；如需让 Agent 自动接管登录态，可点右上角切换专属槽位。</p>
          <div class="ap-live-quick-links">
            ${_AP_LIVE_QUICK_LINKS.map(q => `<button type="button" class="ap-live-quick-chip" data-live-goto="${esc(q.url)}">${esc(q.label)}</button>`).join('')}
          </div>
        </div>
      </div>`;
  } else if (cur?.running) {
    stageHtml = `<div id="apLiveViewportWrap" class="ap-live-viewport ${isInline ? 'is-inline' : ''}" tabindex="0" aria-label="实时浏览器画面，支持点击、滚轮、拖拽与键盘输入">
        <img id="apLiveStreamImg" src="${esc(streamSrc)}" alt="实时浏览器画面" draggable="false">
        <textarea id="apLiveImeProxy" class="ap-live-ime-proxy" autocomplete="off" autocorrect="off" autocapitalize="off" spellcheck="false" aria-label="浏览器键盘输入代理"></textarea>
        <div class="ap-live-start-card" ${isBlank ? '' : 'hidden'}>
          <strong>在上方输入网址开始浏览</strong>
          <p class="hint">当前使用 ${esc(liveSlotDisplayName(cur.slot))} 独立浏览器，登录态自动保留，不与个人浏览器冲突。</p>
          <div class="ap-live-quick-links">
            ${_AP_LIVE_QUICK_LINKS.map(q => `<button type="button" class="ap-live-quick-chip" data-live-goto="${esc(q.url)}">${esc(q.label)}</button>`).join('')}
          </div>
        </div>
      </div>`;
  } else {
    stageHtml = `<div class="ap-live-empty">
      <strong>${esc(liveSlotDisplayName(cur.slot))} 尚未运行</strong>
      <p class="hint">点击下方立即打开，或直接在上方地址栏输入网址。</p>
      <div class="actions">
        <button type="button" class="primary" data-live-act="start">立即打开</button>
      </div>
    </div>`;
  }

  const imeBarHtml = (!isNativeMode && _apLiveShowImeBar) ? `<form id="apLiveTextForm" class="ap-live-ime-bar">
      <input id="apLiveTextInput" type="text" placeholder="${cur.running ? '粘贴或输入文本后按 Enter 发送到当前聚焦输入框…' : '浏览器启动后可发送文本'}" ${cur.running ? '' : 'disabled'}>
      <button type="button" class="btn-sm" data-live-key="Enter" ${cur.running ? '' : 'disabled'}>Enter</button>
      <button type="button" class="btn-sm" data-live-key="Backspace" ${cur.running ? '' : 'disabled'}>退格</button>
      <button type="submit" class="btn-sm primary" ${cur.running ? '' : 'disabled'}>发送</button>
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
          <strong>${esc(liveSlotDisplayName(_apLiveSlot))} 浏览器</strong>
        </div>
        <button type="button" class="icon-btn" data-live-cmd="close" title="关闭 (Esc)" aria-label="关闭">${ICONS.close}</button>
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
  if (_apLiveMode === 'native' && _apLiveHostMode === 'inline' && isNativeBrowserCapable()) {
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
  const cur = currentLiveSlotMeta();
  if (!cur?.running || cur.mode === 'visible') return;
  if (_apLiveHostMode === 'inline' && (typeof ctxPanelMode === 'undefined' || ctxPanelMode !== 'browser')) return;
  const vp = measureLiveStageViewport();
  if (!force && Math.abs(vp.width - _apLiveLastViewport.w) < 8 && Math.abs(vp.height - _apLiveLastViewport.h) < 8) return;
  _apLiveLastViewport = { w: vp.width, h: vp.height };
  try {
    const res = await api('/api/browser/action', { slot: _apLiveSlot, action: 'resize', ...vp });
    if (Array.isArray(res?.slots)) _apLiveMeta = { available: true, slots: res.slots };
  } catch {}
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
      enqueueLiveInput({ slot: _apLiveSlot, type: 'text', text: txt });
    }
  });
  proxy.addEventListener('input', () => {
    if (_apLiveComposing) return;
    const txt = proxy.value;
    if (txt) {
      proxy.value = '';
      enqueueLiveInput({ slot: _apLiveSlot, type: 'text', text: txt });
    }
  });
}

function attachBrowserResizeObserver() {
  stopBrowserResizeObserver();
  const root = liveHostRoot();
  const stage = root?.querySelector('#apLiveStage');
  if (!stage || typeof ResizeObserver !== 'function') return;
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
      try {
        const res = await api('/api/browser/action', { slot: _apLiveSlot, action: 'resize', ...vp });
        if (Array.isArray(res?.slots)) _apLiveMeta = { available: true, slots: res.slots };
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
    const cur = currentLiveSlotMeta();
    if (!cur?.running) return;
    try {
      await fetchBrowserPoolSlots();
      syncBrowserLiveChrome(currentLiveSlotMeta());
    } catch {}
  }, 2500);
}

function resumeInlineBrowserView() {
  if (_apLiveHostMode !== 'inline') return;
  const pane = document.getElementById('ctxPaneBrowser');
  if (!pane) return;
  _apLiveLastViewport = { w: 0, h: 0 };
  renderBrowserLiveView();
  if (_apLiveMode === 'native' && isNativeBrowserCapable()) {
    ensureNativeOverlayObserver();
    window.apliotNative.browserState().then(_applyNativeBrowserState).catch(() => {});
    return;
  }
  startBrowserLiveSyncLoop();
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
    let items = [];
    if (kind === 'slots') {
      items = [
        { id: 'slot:__native__', label: '原生极速 (120Hz)', checked: true },
        { type: 'separator' },
        ...slots.map(s => ({
          id: `slot:${s.slot}`,
          label: `${liveSlotDisplayName(s.slot)}${s.running ? ' · 运行中' : ''} (:${s.port || ''})`,
          checked: false,
        })),
      ];
    } else {
      items = [
        { id: 'cmd:popout', label: '弹出独立大窗口 (Agent 浏览器)' },
        { id: 'act:visible', label: '在桌面 Chrome 窗口打开当前页' },
        { type: 'separator' },
        { id: 'native:reset', label: '清空原生浏览器登录态与缓存' },
      ];
    }
    const sel = await window.apliotNative.browserPopupMenu(items, r.left, r.bottom + 4).catch(() => null);
    const pick = String(sel?.selectedId || '');
    if (!pick) return;
    const activeNative = (_apLiveNativeState.tabs || []).find(t => t.id === _apLiveNativeState.active_tab_id) || _apLiveNativeState.tabs?.[0];
    const nativeUrl = activeNative?.url && activeNative.url !== 'about:blank' ? activeNative.url : '';
    if (pick === 'slot:__native__') return;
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
      toast('已重置原生浏览器数据');
      return;
    }
    return;
  }

  const cur = currentLiveSlotMeta();
  let html = '';
  if (kind === 'slots') {
    const nativeOpt = isNativeBrowserCapable()
      ? `<button type="button" class="ap-org-menu-item" role="menuitem" data-live-slot="__native__">
          <i class="ap-opt-dot dot-ok"></i>
          <span>原生极速 (120Hz)</span>
        </button><div class="ap-org-menu-sep" role="separator"></div>`
      : '';
    html = nativeOpt + slots.map(s => `<button type="button" class="ap-org-menu-item ${s.slot === _apLiveSlot ? 'is-active' : ''}" role="menuitem" data-live-slot="${esc(s.slot)}">
      <i class="ap-opt-dot ${s.running ? 'dot-ok' : 'dot-off'}"></i>
      <span>${esc(liveSlotDisplayName(s.slot))}</span>
      <small class="ap-live-menu-meta">:${esc(s.port || '')}</small>
      ${s.slot === _apLiveSlot ? ICONS.check : ''}
    </button>`).join('');
  } else {
    const inOfficeFullStage = typeof page !== 'undefined' && page === 'office' && typeof officeState !== 'undefined' && Boolean(officeState.fullStage);
    const canDock = _apLiveHostMode === 'modal' && !document.fullscreenElement && !inOfficeFullStage && !(typeof isMobileViewport === 'function' && isMobileViewport());
    html = `${cur?.running
        ? `<button type="button" class="ap-org-menu-item" role="menuitem" data-live-act="${cur.mode === 'visible' ? 'headless' : 'visible'}">${ICONS.external}<span>${cur.mode === 'visible' ? '切回右栏内嵌模式' : '切到桌面 Chrome 窗口'}</span></button>`
        : `<button type="button" class="ap-org-menu-item" role="menuitem" data-live-act="visible">${ICONS.external}<span>打开桌面 Chrome 窗口</span></button>`}
      ${_apLiveHostMode === 'inline'
        ? `<button type="button" class="ap-org-menu-item" role="menuitem" data-live-cmd="popout">${ICONS.expand}<span>弹出独立大窗口</span></button>`
        : (canDock ? `<button type="button" class="ap-org-menu-item" role="menuitem" data-live-cmd="dock">${ICONS.sidebar}<span>停靠回右侧栏</span></button>` : '')}
      <button type="button" class="ap-org-menu-item" role="menuitem" data-live-cmd="toggleime">${ICONS.compose}<span>${_apLiveShowImeBar ? '隐藏底部文本输入条' : '显示底部文本输入条'}</span></button>
      <div class="ap-org-menu-sep" role="separator"></div>
      ${cur?.cdp_url ? `<button type="button" class="ap-org-menu-item" role="menuitem" data-live-cmd="copycdp" data-cdp="${esc(cur.cdp_url)}">${ICONS.copy}<span>复制 CDP (${esc(cur.port || '')})</span></button>` : ''}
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

async function openBrowserLive(slotId = '', opts = {}) {
  const seq = ++_apLiveOpenSeq;
  const mob = typeof isMobileViewport === 'function' && isMobileViewport();
  const inOfficeFullStage = typeof page !== 'undefined' && page === 'office' && typeof officeState !== 'undefined' && Boolean(officeState.fullStage);
  const useModal = Boolean(opts.forceModal || document.fullscreenElement || inOfficeFullStage || mob);
  const wantNative = Boolean(
    isNativeBrowserCapable()
    && !useModal
    && !opts.forceCdp
    && !(opts.taskCtx && opts.taskCtx.taskId)
    && (slotId === '__native__' || !slotId)
  );
  _apLiveMode = wantNative ? 'native' : 'cdp';
  if (slotId && slotId !== '__native__') _apLiveSlot = slotId;
  else if (!_apLiveSlot) _apLiveSlot = resolveDefaultBrowserSlot();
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
    if (typeof setCtxPanelMode === 'function') setCtxPanelMode('browser');
  }

  if (wantNative) {
    stopBrowserLiveSync();
    stopBrowserResizeObserver();
    const targetUrl = String(opts.url || '').trim();
    try {
      const st = targetUrl
        ? await window.apliotNative.browserNavigate(targetUrl)
        : await window.apliotNative.browserState();
      if (seq !== _apLiveOpenSeq) return;
      if (st && Array.isArray(st.tabs)) {
        _apLiveNativeState = {
          mode: 'native',
          tabs: st.tabs,
          active_tab_id: String(st.active_tab_id || ''),
          canGoBack: Boolean(st.canGoBack),
          canGoForward: Boolean(st.canGoForward),
          isLoading: Boolean(st.isLoading),
        };
      }
    } catch {}
    renderBrowserLiveView();
    ensureNativeOverlayObserver();
    fetchBrowserPoolSlots().catch(() => {});
    return;
  }

  if (isNativeBrowserCapable()) {
    window.apliotNative.browserSync({ visible: false }).catch(() => {});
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
    if (!cur?.running && opts.autoStart !== false) {
      const action = targetUrl ? 'navigate' : 'start';
      const res = await api('/api/browser/action', {
        slot: _apLiveSlot,
        action,
        ...(targetUrl ? { url: targetUrl } : {}),
        ...vp,
      });
      if (seq !== _apLiveOpenSeq) return;
      if (Array.isArray(res?.slots)) _apLiveMeta = { available: true, slots: res.slots };
    } else if (cur?.running) {
      if (targetUrl) {
        const res = await api('/api/browser/action', { slot: _apLiveSlot, action: 'navigate', url: targetUrl, ...vp });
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
    toast(_apLiveError);
  }
}

async function openBrowserLiveModal(slotId = '', taskCtx = null) {
  return openBrowserLive(slotId, { taskCtx });
}

async function runBrowserPoolAction(action, extra = {}) {
  const vp = measureLiveStageViewport();
  const payload = { slot: _apLiveSlot, action, ...extra };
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
          if (_apLiveMode === 'native' && isNativeBrowserCapable()) {
            _applyNativeBrowserState(await window.apliotNative.browserNavigate(targetUrl));
          } else {
            await runBrowserPoolAction('navigate', { url: targetUrl });
          }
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
    const cmdBtn = e.target.closest?.('[data-live-cmd]');
    if (cmdBtn) {
      const cmd = cmdBtn.dataset.liveCmd;
      closeBrowserLiveMenu();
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
        await openBrowserLive(_apLiveSlot, { forceModal: _apLiveHostMode === 'modal', keepTaskCtx: true });
        return;
      }
    }
    const slotBtn = e.target.closest?.('[data-live-slot]');
    if (slotBtn) {
      closeBrowserLiveMenu();
      const nextSlot = slotBtn.dataset.liveSlot || 'antigravity';
      await openBrowserLive(nextSlot, {
        forceModal: _apLiveHostMode === 'modal',
        forceCdp: nextSlot !== '__native__',
        keepTaskCtx: true,
      });
      return;
    }
    const tabBtn = e.target.closest?.('[data-live-tab]');
    if (tabBtn) {
      if (_apLiveMode === 'native' && isNativeBrowserCapable()) {
        _applyNativeBrowserState(await window.apliotNative.browserActivateTab(tabBtn.dataset.liveTab));
      } else {
        await runBrowserPoolAction('activate_tab', { target_id: tabBtn.dataset.liveTab });
      }
      return;
    }
    const closeTabBtn = e.target.closest?.('[data-live-closetab]');
    if (closeTabBtn) {
      if (_apLiveMode === 'native' && isNativeBrowserCapable()) {
        _applyNativeBrowserState(await window.apliotNative.browserCloseTab(closeTabBtn.dataset.liveClosetab));
      } else {
        await runBrowserPoolAction('close_tab', { target_id: closeTabBtn.dataset.liveClosetab });
      }
      return;
    }
    const keyBtn = e.target.closest?.('[data-live-key]');
    if (keyBtn) {
      await enqueueLiveInput({ slot: _apLiveSlot, type: 'key', key: keyBtn.dataset.liveKey });
      return;
    }
    const actBtn = e.target.closest?.('[data-live-act]');
    if (actBtn) {
      const act = actBtn.dataset.liveAct;
      closeBrowserLiveMenu();
      actBtn.disabled = true;
      try {
        if (_apLiveMode === 'native' && isNativeBrowserCapable()) {
          if (act === 'new_tab') _applyNativeBrowserState(await window.apliotNative.browserNewTab(''));
          else if (['back', 'forward', 'reload'].includes(act)) _applyNativeBrowserState(await window.apliotNative.browserNav(act));
        } else {
          await runBrowserPoolAction(act);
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
        if (_apLiveMode === 'native' && isNativeBrowserCapable()) {
          _applyNativeBrowserState(await window.apliotNative.browserNavigate(val));
        } else {
          await runBrowserPoolAction('navigate', { url: val });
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
      const res = await enqueueLiveInput({ slot: _apLiveSlot, type: 'text', text: txt });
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
    if (!_apLivePointer) return;
    const dist = Math.hypot(e.clientX - _apLivePointer.startX, e.clientY - _apLivePointer.startY);
    if (!_apLivePointer.dragging && dist > 5) {
      _apLivePointer.dragging = true;
      enqueueLiveInput({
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
    if (nowMs - _apLiveLastMoveAt < 50) return;
    _apLiveLastMoveAt = nowMs;
    const pt = browserLivePoint(e);
    enqueueLiveInput({ slot: _apLiveSlot, type: 'mousemove', rx: pt.rx, ry: pt.ry, x: pt.x, y: pt.y, buttons: 1 });
  });

  document.addEventListener('mouseup', e => {
    if (!_apLivePointer) return;
    const p = _apLivePointer;
    _apLivePointer = null;
    const pt = browserLivePoint(e);
    if (!p.dragging) {
      flashLiveRipple(e);
      enqueueLiveInput({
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
      enqueueLiveInput({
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

  document.addEventListener('contextmenu', e => {
    if (e.target.closest?.('#apLiveViewportWrap')) e.preventDefault();
  });

  function flushLiveWheel() {
    if (_apLiveWheelInFlight || !_apLiveWheelPending) return;
    const batch = _apLiveWheelPending;
    _apLiveWheelPending = null;
    _apLiveWheelInFlight = true;
    api('/api/browser/input', {
      slot: _apLiveSlot,
      type: 'wheel',
      rx: batch.rx,
      ry: batch.ry,
      x: batch.x,
      y: batch.y,
      deltaX: batch.dx,
      deltaY: batch.dy,
    })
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
    if (!_apLiveWheelTimer && !_apLiveWheelInFlight) {
      _apLiveWheelTimer = setTimeout(() => {
        _apLiveWheelTimer = 0;
        flushLiveWheel();
      }, 28);
    }
  }, { passive: false });

  document.addEventListener('keydown', e => {
    const ov = document.getElementById('apBrowserOverlay');
    if (ov && e.key === 'Escape') {
      e.preventDefault();
      e.stopImmediatePropagation();
      closeBrowserLiveModal();
      return;
    }
    const activeId = document.activeElement?.id;
    if (activeId !== 'apLiveImeProxy' && activeId !== 'apLiveViewportWrap') return;
    if (_apLiveComposing || e.isComposing || e.keyCode === 229 || e.which === 229 || e.key === 'Process') return;
    if (['Shift', 'Control', 'Alt', 'Meta'].includes(e.key)) return;
    const mods = (e.altKey ? 1 : 0) | (e.ctrlKey ? 2 : 0) | (e.metaKey ? 4 : 0) | (e.shiftKey ? 8 : 0);
    const isSpecial = ['Enter', 'Return', 'Backspace', 'Tab', 'Escape', 'Delete', 'ArrowLeft', 'ArrowUp', 'ArrowRight', 'ArrowDown', 'Home', 'End', 'PageUp', 'PageDown'].includes(e.key);
    if (activeId === 'apLiveImeProxy') {
      // Let native paste/IME/text flow through input & compositionend; only intercept special keys or non-paste shortcuts.
      const lower = String(e.key || '').toLowerCase();
      if ((e.metaKey || e.ctrlKey) && ['v', 'c', 'x', 'a'].includes(lower) && !e.altKey) {
        if (lower === 'v') return;
      }
      if (!isSpecial && !(e.metaKey || e.ctrlKey || e.altKey)) return;
    }
    e.preventDefault();
    enqueueLiveInput({ slot: _apLiveSlot, type: 'key', key: e.key, modifiers: mods });
  }, true);
}

if (typeof window !== 'undefined') {
  window.browserLivePoint = browserLivePoint;
  window.browserLiveRenderedRect = browserLiveRenderedRect;
  window.openBrowserLive = openBrowserLive;
  window.detachBrowserLiveStream = detachBrowserLiveStream;
  window.resumeInlineBrowserView = resumeInlineBrowserView;
  window.syncLiveViewportNow = syncLiveViewportNow;
  window.syncNativeEmbeddedBrowserFrame = syncNativeEmbeddedBrowserFrame;
  window.renderBrowserTitlebarTabs = renderBrowserTitlebarTabs;
  window.onNativeEmbeddedBrowserEvent = _applyNativeBrowserState;
  window.closeBrowserLiveMenu = closeBrowserLiveMenu;
  window.currentLiveSlotMeta = currentLiveSlotMeta;
  window.resolveDefaultBrowserSlot = resolveDefaultBrowserSlot;
}
