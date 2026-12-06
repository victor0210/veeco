'use strict';

const { contextBridge, ipcRenderer, webUtils } = require('electron');

const platform = process.platform === 'darwin' ? 'macos' : (process.platform === 'linux' ? 'linux' : process.platform);
const cdpPort = Number(process.env.VEECO_CDP_PORT || 9304);

contextBridge.exposeInMainWorld('__APLIOT_NATIVE_HOST__', {
  platform,
  shell: 'electron',
  fullScreen: false,
  capabilities: {
    embeddedBrowser: true,
    embeddedChromiumCdp: true,
    browserAnnotate: true,
    cdpPort,
    cdpUrl: `http://127.0.0.1:${cdpPort}`,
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
  invoke: (action, params) => ipcRenderer.invoke('veeco:native-invoke', String(action || ''), params || {}),
  browserSyncFast: params => ipcRenderer.send('veeco:browser-sync', params || {}),
  getClipboardPathsSync: () => {
    try {
      return ipcRenderer.sendSync('veeco:clipboard-paths') || { ok: false, items: [] };
    } catch {
      return { ok: false, items: [] };
    }
  },
  inspectPathsSync: paths => {
    try {
      return ipcRenderer.sendSync('veeco:inspect-paths', Array.isArray(paths) ? paths : []) || { ok: false, items: [] };
    } catch {
      return { ok: false, items: [] };
    }
  },
  getPathForFile: file => {
    try {
      if (webUtils && typeof webUtils.getPathForFile === 'function' && file) {
        return String(webUtils.getPathForFile(file) || '');
      }
      return file && typeof file.path === 'string' ? file.path : '';
    } catch {
      return '';
    }
  },
  onEvent: cb => {
    if (typeof cb !== 'function') return;
    ipcRenderer.on('veeco:browser-event', (_ev, state) => {
      try { cb('browser-event', state); } catch {}
    });
    ipcRenderer.on('veeco:browser-annotate', (_ev, payload) => {
      try { cb('browser-annotate', payload); } catch {}
    });
    ipcRenderer.on('veeco:fullscreen', (_ev, active) => {
      try { cb('fullscreen', Boolean(active)); } catch {}
    });
    ipcRenderer.on('veeco:navigate-task', (_ev, payload) => {
      try { cb('navigate-task', payload); } catch {}
    });
    ipcRenderer.on('veeco:open-in-browser', (_ev, payload) => {
      try { cb('open-in-browser', payload); } catch {}
    });
    ipcRenderer.on('veeco:notch-config', (_ev, payload) => {
      try { cb('notch-config', payload); } catch {}
    });
    ipcRenderer.on('veeco:zoom', (_ev, payload) => {
      try { cb('zoom', payload); } catch {}
    });
    ipcRenderer.on('veeco:open-update', (_ev, payload) => {
      try { cb('open-update', payload); } catch {}
    });
  },
});
