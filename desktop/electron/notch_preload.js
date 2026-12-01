'use strict';

const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('veecoNotch', {
  onStatus: cb => {
    if (typeof cb !== 'function') return;
    ipcRenderer.on('veeco:notch-data', (_ev, payload) => {
      try { cb(payload); } catch {}
    });
  },
  setExpanded: expanded => ipcRenderer.send('veeco:notch-expand', Boolean(expanded)),
  openMain: () => ipcRenderer.send('veeco:notch-open-main'),
  openTask: (taskId, kind) => ipcRenderer.send('veeco:notch-open-task', { taskId: String(taskId || ''), kind: String(kind || 'task') }),
});
