'use strict';

const {
  app,
  BrowserWindow,
  WebContentsView,
  ipcMain,
  Menu,
  Notification,
  dialog,
  session,
  shell,
} = require('electron');
const { spawn } = require('child_process');
const fs = require('fs');
const http = require('http');
const os = require('os');
const path = require('path');

const REPO_ROOT = path.resolve(__dirname, '..', '..');
const VEECO_HOST = process.env.VEECO_HOST || '127.0.0.1';
const VEECO_PORT = Number(process.env.VEECO_PORT || 8765);
const VEECO_BASE = `http://${VEECO_HOST}:${VEECO_PORT}`;
const CDP_PORT = Number(process.env.VEECO_CDP_PORT || 9304);
const POOL_ROOT = process.env.APLIOT_BROWSER_POOL_DIR
  ? path.resolve(process.env.APLIOT_BROWSER_POOL_DIR)
  : path.join(os.homedir(), '.apliot', 'browser-pool');
const PROFILE_DIR = path.join(POOL_ROOT, 'electron-profile');
const STATE_DIR = path.join(POOL_ROOT, 'state');
const SHARED_STATE_FILE = path.join(STATE_DIR, 'shared.json');

fs.mkdirSync(PROFILE_DIR, { recursive: true, mode: 0o700 });
fs.mkdirSync(STATE_DIR, { recursive: true, mode: 0o700 });

// Persistent profile + real Chrome CDP port shared with all Agents (Playwright / connectOverCDP)
app.setName('Veeco');
app.setPath('userData', PROFILE_DIR);
app.commandLine.appendSwitch('remote-debugging-port', String(CDP_PORT));
app.commandLine.appendSwitch('remote-debugging-address', '127.0.0.1');
app.commandLine.appendSwitch('disable-blink-features', 'AutomationControlled');

let mainWin = null;
let sharedSession = null;
let cleanChromeUA = '';
let tabSeq = 0;
let activeTabId = '';
let lastBounds = { visible: false, x: 0, y: 0, width: 0, height: 0 };
/** @type {Map<string, { id: string, view: WebContentsView, group_id: string, group_name: string, group_color: string }>} */
const tabs = new Map();

function writeSharedState(running) {
  try {
    let prev = {};
    if (fs.existsSync(SHARED_STATE_FILE)) {
      try { prev = JSON.parse(fs.readFileSync(SHARED_STATE_FILE, 'utf8')) || {}; } catch {}
    }
    const next = running
      ? {
          ...prev,
          slot: 'shared',
          port: CDP_PORT,
          pid: process.pid,
          mode: 'embedded_electron',
          shell: 'electron',
          hidden: false,
          started_at: Math.floor(Date.now() / 1000),
        }
      : {
          ...prev,
          slot: 'shared',
          port: CDP_PORT,
          pid: 0,
          mode: 'stopped',
          stopped_at: Math.floor(Date.now() / 1000),
        };
    fs.writeFileSync(SHARED_STATE_FILE, JSON.stringify(next, null, 2), { mode: 0o600 });
  } catch {}
}

function normalizeUrl(raw) {
  const s = String(raw || '').trim();
  if (!s || s === 'about:blank') return 'about:blank';
  if (/^[a-zA-Z][a-zA-Z0-9+.-]*:\/\//.test(s)) return s;
  const host = s.split('/', 1)[0].split('?', 1)[0].toLowerCase();
  if (host === 'localhost' || host.startsWith('localhost:') || host === '127.0.0.1' || host.startsWith('127.0.0.1:')) {
    return 'http://' + s;
  }
  return 'https://' + s;
}

function checkHealth() {
  return new Promise(resolve => {
    const req = http.get(`${VEECO_BASE}/health`, { timeout: 1200 }, res => {
      res.resume();
      resolve(res.statusCode === 200);
    });
    req.on('error', () => resolve(false));
    req.on('timeout', () => { req.destroy(); resolve(false); });
  });
}

async function ensureBackendServer() {
  if (await checkHealth()) return true;
  const appPy = path.join(REPO_ROOT, 'app.py');
  if (!fs.existsSync(appPy)) return false;
  const child = spawn(process.env.PYTHON || 'python3', [appPy, 'serve'], {
    cwd: REPO_ROOT,
    detached: true,
    stdio: 'ignore',
  });
  child.unref();
  const deadline = Date.now() + 8000;
  while (Date.now() < deadline) {
    if (await checkHealth()) return true;
    await new Promise(r => setTimeout(r, 250));
  }
  return false;
}

function buildBrowserState() {
  const list = [];
  for (const entry of tabs.values()) {
    const wc = entry.view.webContents;
    if (wc.isDestroyed()) continue;
    const rawUrl = wc.getURL();
    const url = (rawUrl && rawUrl !== 'about:blank') ? rawUrl : (entry.pendingUrl || 'about:blank');
    const title = wc.getTitle() || (url === 'about:blank' ? '新标签页' : url);
    list.push({
      id: entry.id,
      title,
      url,
      group_id: entry.group_id || '',
      group_name: entry.group_name || '',
      group_color: entry.group_color || '',
      isLoading: wc.isLoading(),
    });
  }
  const activeEntry = tabs.get(activeTabId) || tabs.values().next().value || null;
  if (activeEntry) activeTabId = activeEntry.id;
  const activeWc = activeEntry && !activeEntry.view.webContents.isDestroyed()
    ? activeEntry.view.webContents
    : null;
  return {
    mode: 'native',
    engine: 'electron_chromium',
    cdpPort: CDP_PORT,
    cdpUrl: `http://127.0.0.1:${CDP_PORT}`,
    tabs: list,
    active_tab_id: activeEntry ? activeEntry.id : '',
    canGoBack: activeWc ? activeWc.navigationHistory.canGoBack() : false,
    canGoForward: activeWc ? activeWc.navigationHistory.canGoForward() : false,
    isLoading: activeWc ? activeWc.isLoading() : false,
  };
}

function emitBrowserState() {
  if (!mainWin || mainWin.isDestroyed()) return;
  try {
    mainWin.webContents.send('veeco:browser-event', buildBrowserState());
  } catch {}
}

function applyVisibleBounds() {
  if (!mainWin || mainWin.isDestroyed()) return;
  const show = Boolean(lastBounds.visible && lastBounds.width >= 40 && lastBounds.height >= 40);
  for (const [tid, entry] of tabs.entries()) {
    const isCurrent = show && tid === activeTabId;
    try {
      entry.view.setVisible(isCurrent);
      if (isCurrent) {
        entry.view.setBounds({
          x: Math.round(lastBounds.x),
          y: Math.round(lastBounds.y),
          width: Math.round(lastBounds.width),
          height: Math.round(lastBounds.height),
        });
      }
    } catch {}
  }
}

function attachContextMenu(wc) {
  wc.on('context-menu', (_ev, params) => {
    if (!mainWin || mainWin.isDestroyed()) return;
    const tpl = [
      { label: '后退', enabled: wc.navigationHistory.canGoBack(), click: () => wc.navigationHistory.goBack() },
      { label: '前进', enabled: wc.navigationHistory.canGoForward(), click: () => wc.navigationHistory.goForward() },
      { label: '重新加载', click: () => wc.reload() },
      { type: 'separator' },
    ];
    if (params.selectionText) {
      tpl.push({ label: '复制', role: 'copy' });
    }
    if (params.isEditable) {
      tpl.push({ label: '粘贴', role: 'paste' }, { label: '全选', role: 'selectAll' });
    }
    if (params.linkURL) {
      tpl.push(
        { type: 'separator' },
        { label: '在新标签页打开链接', click: () => createEmbeddedTab(params.linkURL, { activate: true }) },
        { label: '在系统默认浏览器打开', click: () => shell.openExternal(params.linkURL) },
      );
    }
    tpl.push(
      { type: 'separator' },
      { label: '检查元素 (DevTools)', click: () => wc.openDevTools({ mode: 'detach' }) },
    );
    Menu.buildFromTemplate(tpl).popup({ window: mainWin });
  });
}

function createEmbeddedTab(initialUrl = 'about:blank', opts = {}) {
  if (!mainWin || mainWin.isDestroyed()) return null;
  const id = `etab-${++tabSeq}`;
  const view = new WebContentsView({
    webPreferences: {
      session: sharedSession,
      sandbox: true,
      contextIsolation: true,
      nodeIntegration: false,
      spellcheck: true,
    },
  });
  const wc = view.webContents;
  if (cleanChromeUA) wc.setUserAgent(cleanChromeUA);

  // Open target=_blank links inside embedded tab strip instead of spawning external popups
  wc.setWindowOpenHandler(({ url }) => {
    if (url && /^https?:\/\//i.test(url)) {
      createEmbeddedTab(url, { activate: true, group_id: opts.group_id, group_name: opts.group_name, group_color: opts.group_color });
    }
    return { action: 'deny' };
  });

  attachContextMenu(wc);

  const onUpdate = () => emitBrowserState();
  wc.on('did-start-loading', onUpdate);
  wc.on('did-stop-loading', onUpdate);
  wc.on('did-navigate', onUpdate);
  wc.on('did-navigate-in-page', onUpdate);
  wc.on('page-title-updated', onUpdate);
  wc.on('did-fail-load', onUpdate);

  const targetUrl = normalizeUrl(initialUrl);
  mainWin.contentView.addChildView(view);
  view.setVisible(false);

  const entry = {
    id,
    view,
    pendingUrl: targetUrl !== 'about:blank' ? targetUrl : '',
    group_id: String(opts.group_id || ''),
    group_name: String(opts.group_name || ''),
    group_color: String(opts.group_color || ''),
  };
  tabs.set(id, entry);

  const onNavDone = () => {
    const u = wc.getURL();
    if (u && u !== 'about:blank') entry.pendingUrl = '';
    emitBrowserState();
  };
  wc.on('did-navigate', onNavDone);
  wc.on('did-navigate-in-page', onNavDone);
  wc.on('did-stop-loading', onNavDone);

  if (targetUrl !== 'about:blank') {
    wc.loadURL(targetUrl).catch(() => {});
  } else {
    wc.loadURL('about:blank').catch(() => {});
  }

  if (opts.activate !== false || !activeTabId) {
    activeTabId = id;
  }
  applyVisibleBounds();
  emitBrowserState();
  return entry;
}

function ensureAtLeastOneTab() {
  if (tabs.size === 0) {
    createEmbeddedTab('about:blank', { activate: true });
  }
}

function destroyTab(tabId) {
  const entry = tabs.get(tabId);
  if (!entry) return;
  if (tabs.size <= 1) {
    // Keep last tab clean at about:blank
    if (!entry.view.webContents.isDestroyed()) {
      entry.view.webContents.loadURL('about:blank').catch(() => {});
    }
    emitBrowserState();
    return;
  }
  tabs.delete(tabId);
  try {
    if (mainWin && !mainWin.isDestroyed()) {
      mainWin.contentView.removeChildView(entry.view);
    }
    if (!entry.view.webContents.isDestroyed()) {
      entry.view.webContents.close();
    }
  } catch {}
  if (activeTabId === tabId) {
    const next = tabs.keys().next().value || '';
    activeTabId = next;
  }
  applyVisibleBounds();
  emitBrowserState();
}

function registerIpcHandlers() {
  ipcMain.handle('veeco:native-invoke', async (_ev, action, params = {}) => {
    switch (action) {
      case 'browserSync': {
        lastBounds = {
          visible: Boolean(params.visible),
          x: Number(params.x || 0),
          y: Number(params.y || 0),
          width: Number(params.width || 0),
          height: Number(params.height || 0),
        };
        if (lastBounds.visible) ensureAtLeastOneTab();
        applyVisibleBounds();
        return { ok: true };
      }
      case 'browserState': {
        ensureAtLeastOneTab();
        return buildBrowserState();
      }
      case 'browserNavigate': {
        ensureAtLeastOneTab();
        const tid = params.tabId && tabs.has(params.tabId) ? params.tabId : activeTabId;
        const entry = tabs.get(tid);
        const url = normalizeUrl(params.url);
        if (entry && !entry.view.webContents.isDestroyed()) {
          activeTabId = entry.id;
          entry.pendingUrl = url !== 'about:blank' ? url : '';
          entry.view.webContents.loadURL(url).catch(() => {});
        }
        applyVisibleBounds();
        return buildBrowserState();
      }
      case 'browserNewTab': {
        createEmbeddedTab(params.url || 'about:blank', {
          activate: params.activate !== false,
          group_id: params.group_id || '',
          group_name: params.group_name || '',
          group_color: params.group_color || '',
        });
        return buildBrowserState();
      }
      case 'browserActivateTab': {
        const tid = String(params.tabId || '');
        if (tabs.has(tid)) {
          activeTabId = tid;
          applyVisibleBounds();
        }
        return buildBrowserState();
      }
      case 'browserCloseTab': {
        destroyTab(String(params.tabId || ''));
        return buildBrowserState();
      }
      case 'browserNav': {
        const entry = tabs.get(activeTabId);
        const wc = entry && !entry.view.webContents.isDestroyed() ? entry.view.webContents : null;
        if (wc) {
          if (params.op === 'back' && wc.navigationHistory.canGoBack()) wc.navigationHistory.goBack();
          else if (params.op === 'forward' && wc.navigationHistory.canGoForward()) wc.navigationHistory.goForward();
          else if (params.op === 'reload') wc.reload();
        }
        return buildBrowserState();
      }
      case 'browserReset': {
        if (sharedSession) {
          await sharedSession.clearStorageData();
          await sharedSession.clearCache();
        }
        for (const tid of Array.from(tabs.keys())) destroyTab(tid);
        return buildBrowserState();
      }
      case 'browserPopupMenu': {
        const items = Array.isArray(params.items) ? params.items : [];
        return await new Promise(resolve => {
          let settled = false;
          const finish = selectedId => {
            if (settled) return;
            settled = true;
            resolve({ ok: true, selectedId });
          };
          const tpl = items.map(it => {
            if (it.type === 'separator') return { type: 'separator' };
            return {
              label: String(it.label || ''),
              type: it.checked ? 'checkbox' : 'normal',
              checked: Boolean(it.checked),
              click: () => finish(String(it.id || '')),
            };
          });
          const menu = Menu.buildFromTemplate(tpl);
          menu.popup({
            window: mainWin,
            x: Math.round(Number(params.x || 0)),
            y: Math.round(Number(params.y || 0)),
            callback: () => setTimeout(() => finish(''), 40),
          });
        });
      }
      case 'revealInFolder': {
        if (params.path) shell.showItemInFolder(String(params.path));
        return { ok: true };
      }
      case 'openPath': {
        if (params.path) await shell.openPath(String(params.path));
        return { ok: true };
      }
      case 'openExternal': {
        if (params.url) await shell.openExternal(String(params.url));
        return { ok: true };
      }
      case 'pickDirectory': {
        const res = await dialog.showOpenDialog(mainWin, {
          title: String(params.title || '选择目录'),
          properties: ['openDirectory', 'createDirectory'],
        });
        if (res.canceled || !res.filePaths || !res.filePaths[0]) {
          return { ok: false, canceled: true };
        }
        return { ok: true, path: res.filePaths[0] };
      }
      case 'notify': {
        if (Notification.isSupported()) {
          const n = new Notification({
            title: String(params.title || 'Veeco'),
            body: String(params.body || ''),
          });
          if (params.taskId) {
            n.on('click', () => {
              if (mainWin && !mainWin.isDestroyed()) {
                mainWin.show();
                mainWin.focus();
                mainWin.webContents.send('veeco:navigate-task', { taskId: String(params.taskId) });
              }
            });
          }
          n.show();
        }
        return { ok: true };
      }
      case 'windowZoom': {
        if (mainWin && !mainWin.isDestroyed()) {
          if (mainWin.isMaximized()) mainWin.unmaximize();
          else mainWin.maximize();
        }
        return { ok: true };
      }
      case 'windowDrag':
      case 'setNotchPet':
      case 'quickLook':
      case 'startDrag':
        return { ok: true };
      default:
        return { ok: false, unsupported: true };
    }
  });
}

async function createMainWindow() {
  await ensureBackendServer();

  sharedSession = session.fromPartition('persist:veeco-shared');
  const rawUA = sharedSession.getUserAgent() || '';
  cleanChromeUA = rawUA
    .replace(/\s*Electron\/[^\s]+/g, '')
    .replace(/\s*Veeco\/[^\s]+/g, '')
    .replace(/\s*veeco-desktop\/[^\s]+/g, '')
    .trim();
  if (cleanChromeUA) {
    sharedSession.setUserAgent(cleanChromeUA);
  }

  mainWin = new BrowserWindow({
    width: 1460,
    height: 920,
    minWidth: 960,
    minHeight: 620,
    backgroundColor: '#121213',
    title: 'Veeco',
    titleBarStyle: process.platform === 'darwin' ? 'hiddenInset' : 'default',
    ...(process.platform === 'darwin' ? { trafficLightPosition: { x: 14, y: 12 } } : {}),
    autoHideMenuBar: process.platform !== 'darwin',
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
    },
  });

  mainWin.on('enter-full-screen', () => {
    mainWin.webContents.send('veeco:fullscreen', true);
  });
  mainWin.on('leave-full-screen', () => {
    mainWin.webContents.send('veeco:fullscreen', false);
  });
  mainWin.on('resize', () => applyVisibleBounds());
  mainWin.on('closed', () => {
    tabs.clear();
    activeTabId = '';
    mainWin = null;
  });

  // Tag main UI URL with ?veeco_shell=1 so CDP target discovery never confuses Veeco UI with agent tabs
  await mainWin.loadURL(`${VEECO_BASE}/?veeco_shell=1`);
  writeSharedState(true);
}

app.whenReady().then(async () => {
  registerIpcHandlers();
  await createMainWindow();

  app.on('activate', async () => {
    if (BrowserWindow.getAllWindows().length === 0) {
      await createMainWindow();
    }
  });
});

app.on('before-quit', () => {
  writeSharedState(false);
});

app.on('window-all-closed', () => {
  if (process.platform !== 'darwin') {
    app.quit();
  }
});
