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

  window.__apliotNativeNavigateTask = async function __apliotNativeNavigateTask(tid, kind = '') {
    const cleanId = String(tid || '').trim();
    if (!cleanId) return;
    try {
      if (typeof refresh === 'function') await refresh(true);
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
      if (typeof markNotchAttentionSeen === 'function') {
        markNotchAttentionSeen([{ kind: resolvedKind, id: cleanId }], { force: true });
      }
      if (typeof openSession === 'function') {
        await openSession(resolvedKind, cleanId);
      } else if (typeof selectOfficeItem === 'function') {
        selectOfficeItem(resolvedKind, cleanId, false);
      }
    } catch {}
  };

  window.__apliotNativeOpenInBrowser = async function __apliotNativeOpenInBrowser(payload) {
    const url = String(typeof payload === 'string' ? payload : (payload?.url || '')).trim();
    if (!url) return;
    try {
      if (typeof window.openBrowserLive === 'function') {
        await window.openBrowserLive('', {
          url,
          newTab: typeof payload === 'object' ? payload?.newTab !== false : true,
          reuseBlank: typeof payload === 'object' ? payload?.reuseBlank !== false : true,
          forceInline: true,
        });
      }
    } catch {}
  };

  window.__apliotSetNativeFullScreen = function __apliotSetNativeFullScreen(active) {
    if (typeof document !== 'undefined') {
      document.documentElement.classList.toggle('is-native-fullscreen', Boolean(active));
    }
  };
  if (typeof document !== 'undefined' && host?.fullScreen) {
    window.__apliotSetNativeFullScreen(true);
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
      else if (type === 'fullscreen') window.__apliotSetNativeFullScreen(Boolean(payload));
      else if (type === 'navigate-task' && payload?.taskId) window.__apliotNativeNavigateTask(payload.taskId, payload.kind || '');
      else if (type === 'open-in-browser' && (typeof payload === 'string' ? payload : payload?.url)) window.__apliotNativeOpenInBrowser(payload);
      else if (type === 'notch-config') window.__apliotOnNotchConfig(payload);
      else if (type === 'zoom') window.__apliotOnPageZoom(payload);
      else if (type === 'open-update') window.__apliotOnOpenUpdateModal(payload);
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
    notify: (title, body = '', taskId = '') => invoke('notify', {
      title: String(title || 'Veeco'),
      body: String(body || ''),
      taskId: String(taskId || ''),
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
    browserSync: opts => {
      if (isNative && typeof host.browserSyncFast === 'function') {
        try {
          host.browserSyncFast(opts || {});
          return Promise.resolve({ ok: true });
        } catch {}
      }
      return invoke('browserSync', opts || {});
    },
    browserNavigate: (url, tabId = '') => invoke('browserNavigate', { url: String(url || ''), ...(tabId ? { tabId: String(tabId) } : {}) }),
    browserNewTab: (url = '', opts = {}) => invoke('browserNewTab', {
      ...(url ? { url: String(url) } : {}),
      ...(opts && typeof opts === 'object' ? opts : {}),
    }),
    browserActivateTab: tabId => invoke('browserActivateTab', { tabId: String(tabId || '') }),
    browserCloseTab: tabId => invoke('browserCloseTab', { tabId: String(tabId || '') }),
    browserNav: op => invoke('browserNav', { op: String(op || '') }),
    browserReset: () => invoke('browserReset', {}),
    browserState: () => invoke('browserState', {}),
    browserAnnotateSet: active => invoke('browserAnnotateSet', { active: Boolean(active) }),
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
      return !target.closest('button, a, input, select, textarea, [data-cmd], [data-ctx-tab], [data-ctx-close-tab], [data-live-cmd], [data-live-act], [data-live-tab], .ap-live-tab, .ctx-pane-tab-wrap, .ap-picker-btn');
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
