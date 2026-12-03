'use strict';

const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('veecoNotch', {
  onStatus: cb => {
    if (typeof cb !== 'function') return;
    ipcRenderer.on('veeco:notch-data', (_ev, payload) => {
      try { cb(payload); } catch {}
    });
  },
  onGeometry: cb => {
    if (typeof cb !== 'function') return;
    ipcRenderer.on('veeco:notch-geometry', (_ev, geo) => {
      try { cb(geo); } catch {}
    });
  },
  setExpanded: (expanded, height) => {
    const h = Number(height || 0);
    ipcRenderer.send('veeco:notch-expand', h > 0 ? { expanded: Boolean(expanded), height: h } : Boolean(expanded));
  },
  setAutoExpand: autoExpand => ipcRenderer.send('veeco:notch-set-auto-expand', Boolean(autoExpand)),
  openMain: () => ipcRenderer.send('veeco:notch-open-main'),
  openTask: (taskId, kind) => ipcRenderer.send('veeco:notch-open-task', { taskId: String(taskId || ''), kind: String(kind || 'task') }),
});
