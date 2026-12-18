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
  onPointerLeave: cb => {
    if (typeof cb !== 'function') return;
    ipcRenderer.on('veeco:notch-pointer-leave', () => {
      try { cb(); } catch {}
    });
  },
  onPowerState: cb => {
    if (typeof cb !== 'function') return;
    ipcRenderer.on('veeco:notch-power', (_ev, payload) => {
      try { cb(payload); } catch {}
    });
  },
  setExpanded: (expanded, height) => {
    const h = Number(height || 0);
    ipcRenderer.send('veeco:notch-expand', h > 0 ? { expanded: Boolean(expanded), height: h } : Boolean(expanded));
  },
  setCollapsedWidth: width => {
    const w = Number(width || 0);
    if (w > 0) ipcRenderer.send('veeco:notch-collapsed-width', Math.round(w));
  },
  setInteractive: (interactive, rect) => {
    ipcRenderer.send('veeco:notch-interactive', {
      interactive: Boolean(interactive),
      rect: rect && typeof rect === 'object'
        ? {
            left: Number(rect.left || 0),
            top: Number(rect.top || 0),
            right: Number(rect.right || 0),
            bottom: Number(rect.bottom || 0),
          }
        : null,
    });
  },
  setAutoExpand: autoExpand => ipcRenderer.send('veeco:notch-set-auto-expand', Boolean(autoExpand)),
  startDrag: initialDeltaX => ipcRenderer.send('veeco:notch-drag-start', Number(initialDeltaX || 0)),
  moveDrag: () => ipcRenderer.send('veeco:notch-drag-move'),
  endDrag: () => ipcRenderer.send('veeco:notch-drag-end'),
  openMain: () => ipcRenderer.send('veeco:notch-open-main'),
  openTask: (taskId, kind) => ipcRenderer.send('veeco:notch-open-task', { taskId: String(taskId || ''), kind: String(kind || 'task') }),
});
