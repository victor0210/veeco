'use strict';
(function initApliotNativeBridge() {
  const host = (typeof window !== 'undefined' && window.__APLIOT_NATIVE_HOST__) || null;
  const wkHandler = (typeof window !== 'undefined' && window.webkit?.messageHandlers?.apliotNative) || null;
  const isNative = Boolean(host && typeof host === 'object');
  const platform = isNative ? String(host.platform || 'macos') : 'web';
  const capabilities = isNative && host.capabilities && typeof host.capabilities === 'object'
    ? { ...host.capabilities }
    : {};

  if (typeof document !== 'undefined' && isNative) {
    document.documentElement.classList.add('is-native-app', 'is-native-' + platform);
  }

  let seq = 0;
  const pending = new Map();

  function invoke(action, params = {}) {
    if (!isNative) {
      return Promise.resolve({ ok: false, unsupported: true });
    }
    if (typeof host.invoke === 'function') {
      return Promise.resolve(host.invoke(action, params));
    }
    if (!wkHandler) {
      return Promise.resolve({ ok: false, unsupported: true });
    }
    return new Promise((resolve, reject) => {
      const reqId = 'nat-' + (++seq) + '-' + Date.now();
      const timer = setTimeout(() => {
        if (pending.has(reqId)) {
          pending.delete(reqId);
          resolve({ ok: false, timeout: true });
        }
      }, 15000);
      pending.set(reqId, {
        resolve: val => { clearTimeout(timer); resolve(val); },
        reject: err => { clearTimeout(timer); reject(err); },
      });
      try {
        wkHandler.postMessage({ id: reqId, action, params });
      } catch (err) {
        pending.delete(reqId);
        clearTimeout(timer);
        reject(err);
      }
    });
  }

  window.__apliotNativeCallback = function __apliotNativeCallback(reqId, ok, payload) {
    const entry = pending.get(reqId);
    if (!entry) return;
    pending.delete(reqId);
    if (ok) entry.resolve(payload ?? { ok: true });
    else entry.reject(new Error(typeof payload === 'string' ? payload : (payload?.error || '原生操作失败')));
  };

  window.__apliotNativeNavigateTask = async function __apliotNativeNavigateTask(tid, kind = '', sourcePeer = '', revision = '') {
    const cleanId = String(tid || '').trim();
    if (!cleanId) return;
    const peer = String(sourcePeer || '').trim();
    try {
      if (typeof activePeerId !== 'undefined' && activePeerId !== peer) {
        if (typeof switchActivePeer !== 'function' || !await switchActivePeer(peer)) throw new Error('原设备不可用');
      } else if (typeof refresh === 'function') await refresh(true);
      if ((typeof activePeerId !== 'undefined' && activePeerId !== peer) ||
          (typeof loadedStatePeer !== 'undefined' && loadedStatePeer !== peer)) throw new Error('原设备状态未确认');
      const explicit = String(kind || '').trim().toLowerCase();
      if (explicit === 'workflow_gate') {
        const wfId = cleanId.split(':', 1)[0];
        if (typeof markNotchAttentionSeen === 'function') {
          markNotchAttentionSeen([{ kind: 'workflow_gate', id: cleanId }], { force: true });
        }
        if (typeof page !== 'undefined') page = 'workflow';
        if (typeof myWorkflowsState !== 'undefined') {
          myWorkflowsState.surface = 'my';
          myWorkflowsState.viewMode = 'runs';
        }
        if (wfId && typeof _mwSelectWorkflow === 'function') _mwSelectWorkflow(wfId);
        else if (typeof render === 'function') render();
        return;
      }
      let resolvedKind = explicit === 'candidate' ? 'candidate' : (explicit === 'task' ? 'task' : '');
      if (!resolvedKind && typeof data !== 'undefined' && data) {
        if (Array.isArray(data.tasks) && data.tasks.some(t => t && t.id === cleanId)) resolvedKind = 'task';
        else if (Array.isArray(data.candidates) && data.candidates.some(c => c && c.id === cleanId)) resolvedKind = 'candidate';
      }
      resolvedKind = resolvedKind || 'task';
      const list = resolvedKind === 'task' ? data?.tasks : data?.candidates;
      if (!Array.isArray(list) || !list.some(t => t?.id === cleanId)) throw new Error('原设备未找到任务或无权读取');
      if (resolvedKind === 'task' && typeof api === 'function') {
        const target = await api('/api/task/' + encodeURIComponent(cleanId), undefined, { peerId: peer, timeoutMs: 8000 });
        if (!target || target.id !== cleanId || activePeerId !== peer) throw new Error('原设备任务不可用');
      }
      if (typeof clearTaskIslandFlash === 'function') {
        clearTaskIslandFlash(false);
      }
      if (typeof openTaskInBotWorkspace === 'function') {
        const openedInBot = await openTaskInBotWorkspace(resolvedKind, cleanId, { traceReason: 'nativeNavigateTask' });
        if (openedInBot) return;
      }
      if (typeof markNotchAttentionSeen === 'function') {
        markNotchAttentionSeen([{ kind: resolvedKind, id: cleanId }], { force: true });
      }
      if (typeof openSession === 'function') {
        window.__veecoRecordNavTrace?.('nativeNavigateTask', { kind: resolvedKind, targetId: cleanId });
        await openSession(resolvedKind, cleanId, { traceReason: 'nativeNavigateTask' });
      } else if (typeof selectOfficeItem === 'function') {
        selectOfficeItem(resolvedKind, cleanId, false);
      }
    } catch (err) { if (typeof toast === 'function') toast(err?.message || '原设备任务暂不可打开'); }
  };

  window.__apliotNativeOpenInBrowser = async function __apliotNativeOpenInBrowser(payload) {
    const url = String(typeof payload === 'string' ? payload : (payload?.url || '')).trim();
    if (!url) return;
    const newTab = typeof payload === 'object' ? payload?.newTab !== false : true;
    const reuseBlank = typeof payload === 'object' ? payload?.reuseBlank !== false : true;
    try {
      if (typeof window.openWorkbenchLink === 'function') {
        await window.openWorkbenchLink(url, {
          external: false,
          newTab,
          reuseBlank,
          forceEmbedded: true,
        });
      } else if (typeof window.openBrowserLive === 'function') {
        await window.openBrowserLive('__native__', {
          url,
          newTab,
          reuseBlank,
          forceInline: true,
          preferNative: true,
        });
      }
    } catch {}
  };

  window.__apliotSetNativeFullScreen = function __apliotSetNativeFullScreen(input) {
    if (typeof document !== 'undefined') {
      const active = (input && typeof input === 'object') ? Boolean(input.active) : Boolean(input);
      const mode = (input && typeof input === 'object') ? String(input.mode || '') : '';
      document.documentElement.classList.toggle('is-native-fullscreen', active);
      document.documentElement.classList.toggle('is-native-simple-fullscreen', active && mode === 'simple');
    }
    if (typeof window !== 'undefined' && typeof window.syncNativeEmbeddedBrowserFrame === 'function') {
      const sync = () => {
        try { window.syncNativeEmbeddedBrowserFrame({ immediate: true }); } catch {}
      };
      if (typeof requestAnimationFrame === 'function') requestAnimationFrame(sync);
      else sync();
    }
  };
  if (typeof document !== 'undefined' && host?.fullScreen) {
    window.__apliotSetNativeFullScreen(host.fullScreen);
  }

  window.__apliotNativeBrowserEvent = function __apliotNativeBrowserEvent(state) {
    if (typeof window !== 'undefined' && typeof window.onNativeEmbeddedBrowserEvent === 'function') {
      window.onNativeEmbeddedBrowserEvent(state);
    }
  };

  window.__apliotNativeBrowserAnnotate = function __apliotNativeBrowserAnnotate(payload) {
    if (typeof window !== 'undefined' && typeof window.onNativeBrowserAnnotateEvent === 'function') {
      window.onNativeBrowserAnnotateEvent(payload);
    }
  };

  window.__apliotNativeBrowserClosePanel = function __apliotNativeBrowserClosePanel(payload) {
    if (typeof window !== 'undefined' && typeof window.onNativeBrowserClosePanel === 'function') {
      window.onNativeBrowserClosePanel(payload);
    }
  };

  window.__apliotNativeBrowserCloseTab = function __apliotNativeBrowserCloseTab(payload) {
    if (typeof window !== 'undefined' && typeof window.onNativeBrowserCloseTab === 'function') {
      window.onNativeBrowserCloseTab(payload);
    }
  };

  window.__apliotNativeCloseSurface = function __apliotNativeCloseSurface(payload) {
    let result = { handled: false, closed: '' };
    try {
      if (typeof window !== 'undefined' && typeof window.onNativeCloseSurface === 'function') {
        const raw = window.onNativeCloseSurface(payload || {});
        if (raw && typeof raw === 'object') {
          result = { handled: Boolean(raw.handled), closed: String(raw.closed || '') };
        } else {
          result = { handled: Boolean(raw), closed: '' };
        }
      }
    } catch {}
    if (payload && payload.reqId && isNative && typeof host?.replyCloseSurface === 'function') {
      try { host.replyCloseSurface(payload.reqId, result); } catch {}
    }
    return result;
  };

  window.__apliotOnPageZoom = function __apliotOnPageZoom(payload) {
    if (typeof window !== 'undefined' && typeof window.onVeecoPageZoom === 'function') {
      window.onVeecoPageZoom(payload);
    }
  };

  window.__apliotOnOpenUpdateModal = function __apliotOnOpenUpdateModal(payload) {
    if (typeof window !== 'undefined' && typeof window.onVeecoOpenUpdateModal === 'function') {
      window.onVeecoOpenUpdateModal(payload);
    }
  };

  window.__apliotOnNewSession = function __apliotOnNewSession(payload) {
    if (typeof window !== 'undefined' && typeof window.onVeecoNewSessionShortcut === 'function') {
      window.onVeecoNewSessionShortcut(payload || { source: 'native-menu' });
    }
  };

  window.__apliotOnNotchConfig = function __apliotOnNotchConfig(payload) {
    if (typeof window !== 'undefined' && typeof window.onVeecoNotchConfig === 'function') {
      window.onVeecoNotchConfig(payload);
    }
  };

  window.__apliotMobileConnState = (host && host.connection && typeof host.connection === 'object')
    ? { ...host.connection }
    : null;

  window.__apliotOnMobileConnection = function __apliotOnMobileConnection(payload) {
    if (payload && typeof payload === 'object') {
      window.__apliotMobileConnState = { ...payload };
    }
    if (typeof window !== 'undefined' && typeof window.onVeecoMobileConnection === 'function') {
      window.onVeecoMobileConnection(window.__apliotMobileConnState);
    }
  };

  if (isNative && typeof host.onEvent === 'function') {
    host.onEvent((type, payload) => {
      if (type === 'browser-event') window.__apliotNativeBrowserEvent(payload);
      else if (type === 'browser-annotate') window.__apliotNativeBrowserAnnotate(payload);
      else if (type === 'browser-close-panel') window.__apliotNativeBrowserClosePanel(payload);
      else if (type === 'browser-close-tab') window.__apliotNativeBrowserCloseTab(payload);
      else if (type === 'close-surface') window.__apliotNativeCloseSurface(payload);
      else if (type === 'fullscreen') window.__apliotSetNativeFullScreen(payload);
      else if (type === 'navigate-task' && payload?.taskId) window.__apliotNativeNavigateTask(payload.taskId, payload.kind || '', payload.peerId || '', payload.revision || '');
      else if (type === 'open-in-browser' && (typeof payload === 'string' ? payload : payload?.url)) window.__apliotNativeOpenInBrowser(payload);
      else if (type === 'notch-config') window.__apliotOnNotchConfig(payload);
      else if (type === 'zoom') window.__apliotOnPageZoom(payload);
      else if (type === 'open-update') window.__apliotOnOpenUpdateModal(payload);
      else if (type === 'new-session') window.__apliotOnNewSession(payload);
      else if (type === 'window-visibility' && typeof document !== 'undefined') {
        const isVis = payload && payload.visible !== false;
        document.documentElement.classList.toggle('is-win-bg', !isVis);
        if (isVis && typeof window.resumeOfficeLoopIfNeeded === 'function') {
          window.resumeOfficeLoopIfNeeded();
        }
        if (isVis && typeof window.onVeecoWindowVisible === 'function') {
          window.onVeecoWindowVisible();
        }
      }
    });
  }

  window.apliotNative = {
    isNative,
    platform,
    capabilities,
    revealInFolder: path => invoke('revealInFolder', { path: String(path || '') }),
    openPath: path => invoke('openPath', { path: String(path || '') }),
    quickLook: path => invoke('quickLook', { path: String(path || '') }),
    startDrag: path => invoke('startDrag', { path: String(path || '') }),
    pickDirectory: (title = '选择目录') => invoke('pickDirectory', { title: String(title || '选择目录') }),
    readClipboardPaths: () => invoke('readClipboardPaths', {}),
    inspectPaths: paths => invoke('inspectPaths', { paths: Array.isArray(paths) ? paths : [] }),
    getClipboardPathsSync: () => {
      if (isNative && typeof host.getClipboardPathsSync === 'function') {
        try { return host.getClipboardPathsSync() || { ok: false, items: [] }; } catch {}
      }
      return null;
    },
    inspectPathsSync: paths => {
      if (isNative && typeof host.inspectPathsSync === 'function') {
        try { return host.inspectPathsSync(Array.isArray(paths) ? paths : []) || { ok: false, items: [] }; } catch {}
      }
      return null;
    },
    getPathForFile: file => {
      if (isNative && typeof host.getPathForFile === 'function') {
        try { return String(host.getPathForFile(file) || ''); } catch {}
      }
      return (file && typeof file.path === 'string') ? file.path : '';
    },
    notify: (title, body = '', taskId = '', source = {}) => invoke('notify', {
      title: String(title || 'Veeco'),
      body: String(body || ''),
      taskId: String(taskId || ''),
      peerId: String(source.peerId || ''),
      kind: String(source.kind || 'task'),
      revision: String(source.revision || ''),
    }),
    openExternal: url => invoke('openExternal', { url: String(url || '') }),
    setNotchPet: enabled => invoke('setNotchPet', { enabled: Boolean(enabled) }),
    setNotchConfig: cfg => invoke('setNotchConfig', cfg && typeof cfg === 'object' ? cfg : {}),
    refreshNotch: () => invoke('notchRefresh', {}),
    setActiveView: view => invoke('setActiveView', view && typeof view === 'object' ? view : {}),
    markNotchSeen: items => invoke('notchSeen', { items: Array.isArray(items) ? items : [] }),
    getZoom: () => invoke('getZoom', {}),
    setZoom: (op = 'reset', factor) => invoke('setZoom', {
      op: String(op || 'reset'),
      ...(factor !== undefined ? { factor: Number(factor) } : {}),
    }),
    windowDrag: () => invoke('windowDrag', {}),
    windowZoom: () => invoke('windowZoom', {}),
    toggleFullScreen: () => invoke('toggleFullScreen', {}),
    browserSync: opts => {
      if (isNative && typeof host.browserSyncFast === 'function') {
        try {
          host.browserSyncFast(opts || {});
          return Promise.resolve({ ok: true });
        } catch {}
      }
      return invoke('browserSync', opts || {});
    },
    browserNavigate: (url, tabId = '', opts = {}) => invoke('browserNavigate', {
      url: String(url || ''),
      ...(tabId ? { tabId: String(tabId) } : {}),
      ...(opts && typeof opts === 'object' ? opts : {}),
    }),
    browserNewTab: (url = '', opts = {}) => invoke('browserNewTab', {
      ...(url ? { url: String(url) } : {}),
      ...(opts && typeof opts === 'object' ? opts : {}),
    }),
    browserActivateTab: tabId => invoke('browserActivateTab', { tabId: String(tabId || '') }),
    browserCloseTab: (tabId, opts = {}) => invoke('browserCloseTab', {
      tabId: String(tabId || ''),
      ...(opts && typeof opts === 'object' ? opts : {}),
    }),
    browserNav: op => invoke('browserNav', { op: String(op || '') }),
    browserReset: () => invoke('browserReset', {}),
    browserState: () => invoke('browserState', {}),
    browserAnnotateSet: active => invoke('browserAnnotateSet', { active: Boolean(active), locale: globalThis.ApliotI18n?.getLocale() || 'zh-CN' }),
    browserAnnotateState: () => invoke('browserAnnotateState', {}),
    browserPopupMenu: (items, x, y) => invoke('browserPopupMenu', { items: Array.isArray(items) ? items : [], x: Number(x || 0), y: Number(y || 0) }),
    haptic: (style = 'light') => invoke('haptic', { style: String(style || 'light') }),
    scanPairQr: () => invoke('scanPairQr', {}),
    share: (title, text = '', url = '') => invoke('share', {
      title: String(title || 'Veeco'),
      text: String(text || ''),
      url: String(url || ''),
    }),
    connectionInfo: () => invoke('connectionInfo', {}),
    switchEndpoint: (mode = 'auto') => invoke('switchEndpoint', { mode: String(mode || 'auto') }),
    requestPushPermission: () => invoke('requestPushPermission', {}),
    voiceInput: () => invoke('voiceInput', {}),
  };

  if (typeof document !== 'undefined' && isNative) {
    let lastBarDownTs = 0;
    let lastBarDownX = 0;
    let lastBarDownY = 0;
    let lastZoomTs = 0;
    const isTitlebarBlank = target => {
      const bar = target?.closest?.('#appTitlebar');
      if (!bar) return false;
      return !target.closest('button, a, input, select, textarea, [data-cmd], [data-ctx-tab], [data-ctx-close-tab], [data-live-cmd], [data-live-act], [data-live-tab], [data-live-scope-view], .ap-live-tab, .ap-live-scope-seg, .ctx-pane-tab-wrap, .ap-picker-btn');
    };
    document.addEventListener('mousedown', ev => {
      if (ev.button !== 0 || !isTitlebarBlank(ev.target)) return;
      const now = Date.now();
      const dist = Math.hypot((ev.screenX || 0) - lastBarDownX, (ev.screenY || 0) - lastBarDownY);
      const isSecondClick = ev.detail >= 2 || (now - lastBarDownTs <= 420 && dist <= 6);
      if (isSecondClick) {
        lastBarDownTs = 0;
        lastZoomTs = now;
        ev.preventDefault();
        window.apliotNative.windowZoom().catch(() => {});
        return;
      }
      lastBarDownTs = now;
      lastBarDownX = ev.screenX || 0;
      lastBarDownY = ev.screenY || 0;
      window.apliotNative.windowDrag().catch(() => {});
    });
    document.addEventListener('dblclick', ev => {
      if (!isTitlebarBlank(ev.target)) return;
      const now = Date.now();
      if (now - lastZoomTs <= 450) return;
      lastZoomTs = now;
      ev.preventDefault();
      window.apliotNative.windowZoom().catch(() => {});
    });
  }
})();
