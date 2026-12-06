'use strict';

const {
  app,
  BrowserWindow,
  WebContentsView,
  Tray,
  Menu,
  Notification,
  clipboard,
  dialog,
  globalShortcut,
  ipcMain,
  nativeImage,
  powerMonitor,
  screen,
  session,
  shell,
} = require('electron');
const { spawn, execFileSync } = require('child_process');
const crypto = require('crypto');
const fs = require('fs');
const http = require('http');
const os = require('os');
const path = require('path');
const { fileURLToPath } = require('url');
const { ANNOTATOR_CSS, buildAnnotatorScript, buildDestroyScript } = require('./annotator_inject');
const {
  isSafeExternalUrl,
  isSafeEmbeddedBrowserUrl,
  classifyMainWindowOpen,
  classifyMainWindowNavigation,
  buildMainContextMenuSpec,
} = require('./link_policy');

function resolveRepoRoot() {
  const candidates = [
    process.env.VEECO_REPO_ROOT,
    path.resolve(__dirname, '..', '..'),
    process.resourcesPath ? path.join(process.resourcesPath, 'backend') : '',
  ].filter(Boolean);
  for (const c of candidates) {
    try {
      if (fs.existsSync(path.join(c, 'app.py'))) return c;
    } catch {}
  }
  return path.resolve(__dirname, '..', '..');
}

function resolvePythonBinary() {
  const candidates = [
    process.env.PYTHON,
    '/opt/homebrew/bin/python3',
    '/Library/Frameworks/Python.framework/Versions/Current/bin/python3',
    '/usr/local/bin/python3',
    'python3',
    '/usr/bin/python3',
  ].filter(Boolean);
  let fallback = '';
  for (const cand of candidates) {
    const exists = cand === 'python3' || (() => {
      try { return fs.existsSync(cand); } catch { return false; }
    })();
    if (!exists) continue;
    if (!fallback) fallback = cand;
    try {
      execFileSync(cand, ['-c', 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)'], {
        stdio: 'ignore',
        timeout: 1500,
      });
      return cand;
    } catch {}
  }
  return fallback || 'python3';
}

const REPO_ROOT = resolveRepoRoot();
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

const APP_NAME = 'Veeco';
const APP_VERSION = (() => {
  try {
    return String(require('./package.json').version || '0.1.0');
  } catch {
    return '0.1.0';
  }
})();

// Persistent profile + real Chrome CDP port shared with all Agents (Playwright / connectOverCDP)
app.setName(APP_NAME);
app.setPath('userData', PROFILE_DIR);
app.commandLine.appendSwitch('remote-debugging-port', String(CDP_PORT));
app.commandLine.appendSwitch('remote-debugging-address', '127.0.0.1');
app.commandLine.appendSwitch('disable-blink-features', 'AutomationControlled');

function resolveAssetPath(name) {
  const candidates = [
    path.join(__dirname, 'assets', name),
    path.join(REPO_ROOT, 'desktop', 'electron', 'assets', name),
  ];
  for (const p of candidates) {
    try {
      if (fs.existsSync(p)) return p;
    } catch {}
  }
  return '';
}

function loadAppIcon() {
  const iconPath = resolveAssetPath('icon.png') || path.join(REPO_ROOT, 'static', 'icon-512.png');
  if (iconPath && fs.existsSync(iconPath)) {
    const img = nativeImage.createFromPath(iconPath);
    if (!img.isEmpty()) return img;
  }
  return null;
}

const CONTROL_TOKEN = crypto.randomBytes(20).toString('hex');
let controlServer = null;
let controlUrl = '';

let mainWin = null;
let notchWin = null;
let tray = null;
let isQuitting = false;
let notchEnabled = true;
let notchAutoExpand = true;
let notchExpanded = false;
let notchPollTimer = null;
let lastNotchData = null;
let mainLoadRetryTimer = null;
let activeMainViewKeys = new Set();
let hideAfterExitFullScreen = false;

let sharedSession = null;
let cleanChromeUA = '';
let tabSeq = 0;
let activeTabId = '';
let lastBounds = { visible: false, x: 0, y: 0, width: 0, height: 0 };
/** @type {Map<string, { id: string, view: WebContentsView, target_id: string, pendingUrl: string, group_id: string, group_name: string, group_color: string, annCssKey?: string }>} */
const tabs = new Map();
const ANN_TOKEN = crypto.randomBytes(12).toString('hex');
const ANN_PREFIX = `__VEECO_ANN_${ANN_TOKEN}__:`;
let browserAnnotateActive = false;

async function disableTabAnnotator(entry) {
  if (!entry || !entry.view || entry.view.webContents.isDestroyed()) return;
  const wc = entry.view.webContents;
  try { await wc.executeJavaScript(buildDestroyScript(), true); } catch {}
  if (entry.annCssKey) {
    const k = entry.annCssKey;
    entry.annCssKey = '';
    try { await wc.removeInsertedCSS(k); } catch {}
  }
}

async function enableTabAnnotator(entry) {
  if (!entry || !entry.view || entry.view.webContents.isDestroyed()) return false;
  const wc = entry.view.webContents;
  const url = String(wc.getURL() || '').trim();
  if (!url || url === 'about:blank') return false;
  await disableTabAnnotator(entry);
  try {
    entry.annCssKey = await wc.insertCSS(ANNOTATOR_CSS);
    await wc.executeJavaScript(buildAnnotatorScript(ANN_TOKEN), true);
    wc.focus();
    return true;
  } catch {
    await disableTabAnnotator(entry);
    return false;
  }
}

async function setBrowserAnnotateMode(active) {
  const want = Boolean(active);
  for (const entry of tabs.values()) {
    await disableTabAnnotator(entry);
  }
  let effective = false;
  if (want) {
    const entry = tabs.get(activeTabId);
    if (entry) effective = await enableTabAnnotator(entry);
  }
  browserAnnotateActive = effective;
  if (mainWin && !mainWin.isDestroyed()) {
    mainWin.webContents.send('veeco:browser-annotate', { type: 'state', active: browserAnnotateActive });
  }
  return browserAnnotateActive;
}

function writeSharedState(running) {
  try {
    let prev = {};
    if (fs.existsSync(SHARED_STATE_FILE)) {
      try { prev = JSON.parse(fs.readFileSync(SHARED_STATE_FILE, 'utf8')) || {}; } catch {}
    }
    if (!running && prev && Number(prev.pid || 0) > 0 && Number(prev.pid) !== process.pid) {
      return;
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
          control_url: controlUrl,
          control_token: CONTROL_TOKEN,
          started_at: Math.floor(Date.now() / 1000),
        }
      : {
          ...prev,
          slot: 'shared',
          port: CDP_PORT,
          pid: 0,
          mode: 'stopped',
          control_url: '',
          control_token: '',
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

function slugGroupId(name) {
  const raw = String(name || '').trim().toLowerCase();
  const slug = raw.replace(/[^a-z0-9_-]+/g, '_').replace(/^[_-]+|[_-]+$/g, '');
  if (!slug) {
    return 'grp_' + crypto.createHash('sha1').update(raw || 'g').digest('hex').slice(0, 10);
  }
  return slug.startsWith('grp_') ? slug.slice(0, 32) : `grp_${slug.slice(0, 28)}`;
}

function httpGetJson(url, timeoutMs = 1500) {
  return new Promise((resolve, reject) => {
    const req = http.get(url, { timeout: timeoutMs }, res => {
      let body = '';
      res.setEncoding('utf8');
      res.on('data', chunk => { body += chunk; });
      res.on('end', () => {
        if (res.statusCode && res.statusCode >= 400) {
          return reject(new Error(`HTTP ${res.statusCode}`));
        }
        try { resolve(body ? JSON.parse(body) : {}); } catch (e) { reject(e); }
      });
    });
    req.on('error', reject);
    req.on('timeout', () => { req.destroy(); reject(new Error('timeout')); });
  });
}

function httpPostJson(url, payload, timeoutMs = 1800) {
  return new Promise((resolve, reject) => {
    const raw = JSON.stringify(payload || {});
    const u = new URL(url);
    const req = http.request(
      {
        hostname: u.hostname,
        port: u.port,
        path: u.pathname + u.search,
        method: 'POST',
        timeout: timeoutMs,
        headers: {
          'Content-Type': 'application/json; charset=utf-8',
          'Content-Length': Buffer.byteLength(raw),
        },
      },
      res => {
        let body = '';
        res.setEncoding('utf8');
        res.on('data', chunk => { body += chunk; });
        res.on('end', () => {
          if (res.statusCode && res.statusCode >= 400) {
            return reject(new Error(`HTTP ${res.statusCode}`));
          }
          try { resolve(body ? JSON.parse(body) : {}); } catch (e) { reject(e); }
        });
      },
    );
    req.on('error', reject);
    req.on('timeout', () => { req.destroy(); reject(new Error('timeout')); });
    req.write(raw);
    req.end();
  });
}

async function checkHealth() {
  try {
    const data = await httpGetJson(`${VEECO_BASE}/health`, 1200);
    return Boolean(data && data.ok);
  } catch {
    return false;
  }
}

async function ensureBackendServer() {
  if (await checkHealth()) return true;
  const appPy = path.join(REPO_ROOT, 'app.py');
  if (!fs.existsSync(appPy)) return false;
  const isPackagedBackend = Boolean(
    process.resourcesPath && path.resolve(REPO_ROOT).startsWith(path.resolve(process.resourcesPath)),
  );
  const args = [appPy, 'serve'];
  if (isPackagedBackend) {
    const runtimeDir = path.join(app.getPath('appData'), 'Veeco', 'runtime');
    fs.mkdirSync(runtimeDir, { recursive: true, mode: 0o700 });
    args.push('--data', runtimeDir);
  }
  const child = spawn(resolvePythonBinary(), args, {
    cwd: REPO_ROOT,
    env: {
      ...process.env,
      ...(isPackagedBackend ? { VEECO_DESKTOP_PACKAGED: '1' } : {}),
    },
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

async function resolveTargetId(entry) {
  if (!entry || entry.view.webContents.isDestroyed()) return '';
  if (entry.target_id) return entry.target_id;
  const wc = entry.view.webContents;
  try {
    const wasAttached = wc.debugger.isAttached();
    if (!wasAttached) wc.debugger.attach('1.3');
    const info = await wc.debugger.sendCommand('Target.getTargetInfo');
    if (!wasAttached) wc.debugger.detach();
    const tid = String(info?.targetInfo?.targetId || '');
    if (tid) {
      entry.target_id = tid;
      return tid;
    }
  } catch {}
  try {
    const targets = await httpGetJson(`http://127.0.0.1:${CDP_PORT}/json/list`, 1000);
    if (Array.isArray(targets)) {
      const known = new Set(Array.from(tabs.values()).map(x => x.target_id).filter(Boolean));
      const curUrl = wc.getURL() || entry.pendingUrl || '';
      const match = targets.find(t => t.type === 'page' && !String(t.url || '').includes('veeco_shell=1') && !known.has(t.id) && (!curUrl || t.url === curUrl))
        || targets.find(t => t.type === 'page' && !String(t.url || '').includes('veeco_shell=1') && !known.has(t.id));
      if (match && match.id) {
        entry.target_id = String(match.id);
        return entry.target_id;
      }
    }
  } catch {}
  return '';
}

function findTabByAnyId(idOrTarget) {
  const key = String(idOrTarget || '').trim();
  if (!key) return null;
  if (tabs.has(key)) return tabs.get(key);
  for (const entry of tabs.values()) {
    if (entry.target_id && entry.target_id === key) return entry;
  }
  return null;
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
      target_id: entry.target_id || '',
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
  const zoom = getMainZoomState().factor || 1;
  const [contentW, contentH] = mainWin.getContentSize();
  const x = Math.max(0, Math.round(lastBounds.x * zoom));
  const y = Math.max(0, Math.round(lastBounds.y * zoom));
  const width = Math.max(40, Math.min(Math.max(40, contentW - x), Math.round(lastBounds.width * zoom)));
  const height = Math.max(40, Math.min(Math.max(40, contentH - y), Math.round(lastBounds.height * zoom)));
  const bKey = `${x},${y},${width},${height}`;
  for (const [tid, entry] of tabs.entries()) {
    const isCurrent = show && tid === activeTabId;
    try {
      if (entry._lastVisible !== isCurrent) {
        entry.view.setVisible(isCurrent);
        entry._lastVisible = isCurrent;
      }
      if (isCurrent && entry._lastBoundsKey !== bKey) {
        entry.view.setBounds({ x, y, width, height });
        entry._lastBoundsKey = bKey;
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
    if (params.selectionText) tpl.push({ label: '复制', role: 'copy' });
    if (params.isEditable) tpl.push({ label: '粘贴', role: 'paste' }, { label: '全选', role: 'selectAll' });
    if (params.linkURL && isSafeExternalUrl(params.linkURL)) {
      const linkUrl = String(params.linkURL).trim();
      tpl.push({ type: 'separator' });
      if (isSafeEmbeddedBrowserUrl(linkUrl)) {
        tpl.push({ label: '在新标签页打开链接', click: () => createEmbeddedTab(linkUrl, { activate: true }) });
      }
      tpl.push(
        { label: '在系统默认浏览器打开', click: () => shell.openExternal(linkUrl).catch(() => {}) },
        { label: '复制链接地址', click: () => clipboard.writeText(linkUrl) },
      );
    }
    tpl.push(
      { type: 'separator' },
      { label: '检查元素 (DevTools)', click: () => wc.openDevTools({ mode: 'detach' }) },
    );
    Menu.buildFromTemplate(tpl).popup({ window: mainWin });
  });
}

function openLinkInEmbeddedBrowser(rawUrl) {
  const url = String(rawUrl || '').trim();
  if (!isSafeEmbeddedBrowserUrl(url)) return;
  if (!mainWin || mainWin.isDestroyed()) return;
  try {
    mainWin.webContents.send('veeco:open-in-browser', {
      url,
      newTab: true,
      reuseBlank: true,
    });
  } catch {}
}

function attachMainWindowLinkHandlers(win) {
  if (!win || win.isDestroyed()) return;
  const wc = win.webContents;

  wc.setWindowOpenHandler(({ url }) => {
    const action = classifyMainWindowOpen(url, VEECO_BASE);
    if (action === 'external') {
      shell.openExternal(String(url)).catch(() => {});
    } else if (action === 'workbench') {
      try {
        if (url && url !== wc.getURL()) win.loadURL(url).catch(() => {});
      } catch {}
    }
    return { action: 'deny' };
  });

  wc.on('will-navigate', (ev, url) => {
    const action = classifyMainWindowNavigation(url, VEECO_BASE);
    if (action === 'allow') return;
    ev.preventDefault();
    if (action === 'external') {
      shell.openExternal(String(url)).catch(() => {});
    }
  });

  wc.on('context-menu', (_ev, params) => {
    if (!win || win.isDestroyed()) return;
    const spec = buildMainContextMenuSpec(params, VEECO_BASE);
    if (!spec.length) return;
    const tpl = spec.map(item => {
      if (item.type === 'separator') return { type: 'separator' };
      if (item.id === 'open-external') {
        return { label: item.label, click: () => shell.openExternal(item.url).catch(() => {}) };
      }
      if (item.id === 'open-embedded') {
        return { label: item.label, click: () => openLinkInEmbeddedBrowser(item.url) };
      }
      if (item.id === 'copy-link') {
        return { label: item.label, click: () => clipboard.writeText(item.url) };
      }
      return {
        label: item.label,
        role: item.role,
        enabled: item.enabled !== false,
      };
    });
    Menu.buildFromTemplate(tpl).popup({ window: win });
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

  wc.setWindowOpenHandler(({ url }) => {
    if (url && /^https?:\/\//i.test(url)) {
      createEmbeddedTab(url, {
        activate: true,
        group_id: opts.group_id,
        group_name: opts.group_name,
        group_color: opts.group_color,
      });
    }
    return { action: 'deny' };
  });

  attachContextMenu(wc);
  wc.on('before-input-event', (event, input) => {
    handleCloseWindowShortcut(event, input);
  });

  const onUpdate = () => emitBrowserState();
  wc.on('did-start-loading', onUpdate);
  wc.on('page-title-updated', onUpdate);
  wc.on('did-fail-load', onUpdate);

  const targetUrl = normalizeUrl(initialUrl);
  mainWin.contentView.addChildView(view);
  view.setVisible(false);

  const gName = String(opts.group_name || '').trim();
  const entry = {
    id,
    view,
    target_id: '',
    pendingUrl: targetUrl !== 'about:blank' ? targetUrl : '',
    group_id: String(opts.group_id || (gName ? slugGroupId(gName) : '')),
    group_name: gName,
    group_color: String(opts.group_color || (gName ? 'blue' : '')),
    annCssKey: '',
  };
  tabs.set(id, entry);

  wc.on('console-message', async (ev, level, message) => {
    const raw = typeof message === 'string'
      ? message
      : (typeof level === 'string' ? level : String(ev?.message || ''));
    if (!raw.startsWith(ANN_PREFIX)) return;
    let payload = null;
    try { payload = JSON.parse(raw.slice(ANN_PREFIX.length)); } catch { return; }
    if (!payload || typeof payload !== 'object') return;
    if (payload.type === 'exit') {
      await setBrowserAnnotateMode(false);
      return;
    }
    if (payload.type === 'submit') {
      let screenshotBase64 = '';
      try {
        await new Promise(r => setTimeout(r, 70));
        if (!wc.isDestroyed()) {
          const img = await wc.capturePage();
          if (img && !img.isEmpty()) screenshotBase64 = img.toPNG().toString('base64');
        }
      } catch {}
      await setBrowserAnnotateMode(false);
      if (mainWin && !mainWin.isDestroyed()) {
        mainWin.webContents.send('veeco:browser-annotate', {
          type: 'submit',
          autoSend: Boolean(payload.autoSend),
          annotations: Array.isArray(payload.annotations) ? payload.annotations : [],
          page: payload.page || {},
          screenshotBase64,
        });
      }
    }
  });

  const onNavDone = () => {
    const u = wc.getURL();
    if (u && u !== 'about:blank') entry.pendingUrl = '';
    emitBrowserState();
    if (browserAnnotateActive && entry.id === activeTabId && u && u !== 'about:blank') {
      enableTabAnnotator(entry).catch(() => {});
    }
  };
  wc.on('did-navigate', onNavDone);
  wc.on('did-navigate-in-page', onNavDone);
  wc.on('did-stop-loading', onNavDone);

  wc.loadURL(targetUrl).catch(() => {});
  resolveTargetId(entry).then(() => emitBrowserState()).catch(() => {});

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

function destroyTab(idOrTarget) {
  const entry = findTabByAnyId(idOrTarget);
  if (!entry) return;
  const tabId = entry.id;
  if (tabs.size <= 1) {
    if (!entry.view.webContents.isDestroyed()) {
      entry.pendingUrl = '';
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
    activeTabId = tabs.keys().next().value || '';
  }
  applyVisibleBounds();
  emitBrowserState();
}

// Localhost-only Control Server so Python/Agent `group-open` spawns live 120Hz tabs inside Veeco!
function startControlServer() {
  return new Promise(resolve => {
    controlServer = http.createServer((req, res) => {
      const send = (code, obj) => {
        const raw = JSON.stringify(obj);
        res.writeHead(code, { 'Content-Type': 'application/json; charset=utf-8' });
        res.end(raw);
      };
      if (String(req.headers['x-veeco-control-token'] || '') !== CONTROL_TOKEN) {
        return send(401, { ok: false, error: 'unauthorized' });
      }
      const urlPath = (req.url || '/').split('?', 1)[0];
      if (req.method === 'GET' && urlPath === '/tabs') {
        return send(200, { ok: true, ...buildBrowserState() });
      }
      let body = '';
      req.on('data', chunk => { body += chunk; if (body.length > 256 * 1024) req.destroy(); });
      req.on('end', async () => {
        let data = {};
        try { data = body ? JSON.parse(body) : {}; } catch { return send(400, { ok: false, error: 'bad json' }); }
        try {
          if (req.method === 'POST' && urlPath === '/tabs/open') {
            if (!mainWin || mainWin.isDestroyed()) return send(503, { ok: false, error: 'window closed' });
            const gName = String(data.group_name || data.agent || '').trim();
            const gId = String(data.group_id || (gName ? slugGroupId(gName) : ''));
            const gColor = String(data.color || data.group_color || (gName ? 'blue' : ''));
            const targetUrl = normalizeUrl(data.url || 'about:blank');
            // Optionally reuse blank tab in same group
            let entry = null;
            if (data.reuse_blank !== false && gId) {
              for (const cur of tabs.values()) {
                const u = cur.view.webContents.getURL() || cur.pendingUrl || '';
                if (cur.group_id === gId && (!u || u === 'about:blank')) {
                  entry = cur;
                  if (targetUrl !== 'about:blank') {
                    entry.pendingUrl = targetUrl;
                    entry.view.webContents.loadURL(targetUrl).catch(() => {});
                  }
                  if (data.activate) activeTabId = entry.id;
                  applyVisibleBounds();
                  emitBrowserState();
                  break;
                }
              }
            }
            if (!entry) {
              entry = createEmbeddedTab(targetUrl, {
                activate: Boolean(data.activate),
                group_id: gId,
                group_name: gName,
                group_color: gColor,
              });
            }
            const tid = await resolveTargetId(entry);
            emitBrowserState();
            return send(200, {
              ok: true,
              id: entry.id,
              target_id: tid,
              group_id: entry.group_id,
              group_name: entry.group_name,
              group_color: entry.group_color,
              url: targetUrl,
            });
          }
          if (req.method === 'POST' && urlPath === '/tabs/activate') {
            const entry = findTabByAnyId(data.target_id || data.id);
            if (!entry) return send(404, { ok: false, error: 'tab not found' });
            activeTabId = entry.id;
            applyVisibleBounds();
            emitBrowserState();
            return send(200, { ok: true, id: entry.id, target_id: entry.target_id });
          }
          if (req.method === 'POST' && urlPath === '/tabs/close') {
            destroyTab(data.target_id || data.id);
            return send(200, { ok: true });
          }
          if (req.method === 'POST' && urlPath === '/tabs/group') {
            const entry = findTabByAnyId(data.target_id || data.id);
            if (!entry) return send(404, { ok: false, error: 'tab not found' });
            const gName = String(data.group_name || '').trim();
            entry.group_name = gName;
            entry.group_id = String(data.group_id || (gName ? slugGroupId(gName) : ''));
            entry.group_color = String(data.color || data.group_color || entry.group_color || 'blue');
            emitBrowserState();
            return send(200, { ok: true, id: entry.id, group_id: entry.group_id });
          }
          return send(404, { ok: false, error: 'not found' });
        } catch (err) {
          return send(500, { ok: false, error: err && err.message ? err.message : String(err) });
        }
      });
    });
    controlServer.listen(0, '127.0.0.1', () => {
      const addr = controlServer.address();
      if (addr && typeof addr === 'object') {
        controlUrl = `http://127.0.0.1:${addr.port}`;
      }
      resolve();
    });
  });
}

// --- Notch Pet Window (macOS MacBook Notch / Top-Center Dynamic Island) ---
const USE_FIXED_NOTCH_STAGE = process.platform === 'darwin' || process.platform === 'win32';
const NOTCH_STAGE_PAD_X = 28;
const NOTCH_STAGE_PAD_BOTTOM = 38;
const NOTCH_STAGE_MAX_CONTENT_H = 380;

let cachedNotchGeo = null;
let notchContentHeight = 0;
let notchCollapsedWidthOverride = 0;
let notchInteractive = false;
let notchLastIslandRect = null;
let notchPointerWatchdog = null;
let notchCollapseResizeTimer = null;

function hasNativeSwiftNotchHost() {
  if (process.platform !== 'darwin') return false;
  try {
    const out = execFileSync('pgrep', ['-f', 'macos/build/Veeco\\.app/Contents/MacOS/Veeco'], {
      encoding: 'utf8',
      timeout: 800,
      stdio: ['ignore', 'pipe', 'ignore'],
    });
    return Boolean(String(out || '').trim());
  } catch {
    return false;
  }
}

function queryMacScreensNotchInfo() {
  if (process.platform !== 'darwin') return [];
  const jxa = `
ObjC.import("AppKit");
const screens = $.NSScreen.screens;
const out = [];
for (let i = 0; i < screens.count; i++) {
  const s = screens.objectAtIndex(i);
  const f = s.frame;
  const ins = s.safeAreaInsets;
  const al = s.auxiliaryTopLeftArea;
  const ar = s.auxiliaryTopRightArea;
  out.push({
    x: f.origin.x,
    y: f.origin.y,
    w: f.size.width,
    h: f.size.height,
    safeTop: ins.top,
    auxLeftMaxX: al.origin.x + al.size.width,
    auxRightX: ar.origin.x,
    auxLeftW: al.size.width,
    auxRightW: ar.size.width,
  });
}
JSON.stringify(out);
`;
  try {
    const raw = execFileSync('osascript', ['-l', 'JavaScript', '-e', jxa], {
      encoding: 'utf8',
      timeout: 1500,
      stdio: ['ignore', 'pipe', 'ignore'],
    });
    const parsed = JSON.parse(String(raw || '[]').trim());
    return Array.isArray(parsed) ? parsed : [];
  } catch {
    return [];
  }
}

function computeNotchGeometry(forceRefresh = false) {
  if (!forceRefresh && cachedNotchGeo) return cachedNotchGeo;
  const displays = screen.getAllDisplays();
  const primary = screen.getPrimaryDisplay();
  let targetDisp = primary;
  let hasPhysicalNotch = false;
  let safeTop = 0;
  let hardwareNotchWidth = 0;
  let centerScreenX = Math.round(primary.bounds.x + primary.bounds.width / 2);

  if (process.platform === 'darwin') {
    const macScreens = queryMacScreensNotchInfo();
    const notched = macScreens.find(s => Number(s.safeTop || 0) >= 20);
    if (notched) {
      hasPhysicalNotch = true;
      safeTop = Number(notched.safeTop || 0);
      const matched = displays.find(
        d => Math.abs(d.bounds.x - notched.x) <= 2 && Math.abs(d.bounds.width - notched.w) <= 2 && Math.abs(d.bounds.height - notched.h) <= 2
      ) || displays.find(
        d => Math.abs(d.bounds.width - notched.w) <= 2 && Math.abs(d.bounds.height - notched.h) <= 2
      ) || primary;
      targetDisp = matched;
      const hasAux = Number(notched.auxLeftW || 0) > 0 && Number(notched.auxRightW || 0) > 0 && notched.auxRightX > notched.auxLeftMaxX;
      const rawHwW = hasAux ? (notched.auxRightX - notched.auxLeftMaxX) : 180;
      hardwareNotchWidth = Math.min(220, Math.max(150, Math.round(rawHwW)));
      if (hasAux) {
        const localMid = ((notched.auxLeftMaxX - notched.x) + (notched.auxRightX - notched.x)) / 2;
        centerScreenX = Math.round(targetDisp.bounds.x + localMid);
      } else {
        centerScreenX = Math.round(targetDisp.bounds.x + targetDisp.bounds.width / 2);
      }
    }
  }

  const b = targetDisp.bounds;
  const compactWingWidth = hasPhysicalNotch ? 46 : 0;
  const badgeWingWidth = hasPhysicalNotch ? 78 : 0;
  const collapsedWidth = hasPhysicalNotch
    ? Math.min(Math.max(248, hardwareNotchWidth + compactWingWidth * 2), b.width - 24)
    : 96;
  const collapsedBadgeWidth = hasPhysicalNotch
    ? Math.min(Math.max(308, hardwareNotchWidth + badgeWingWidth * 2), b.width - 24)
    : 126;
  const expandedWidth = hasPhysicalNotch
    ? Math.min(Math.max(384, hardwareNotchWidth + 204), b.width - 48)
    : 356;
  const barHeight = hasPhysicalNotch ? Math.max(30, Math.round(safeTop) + 2) : 32;
  const stageWidth = Math.min(b.width, expandedWidth + NOTCH_STAGE_PAD_X * 2);
  const stageHeight = Math.min(b.height, NOTCH_STAGE_MAX_CONTENT_H + NOTCH_STAGE_PAD_BOTTOM);
  const stageX = Math.max(b.x, Math.min(b.x + b.width - stageWidth, Math.round(centerScreenX - stageWidth / 2)));
  const stageY = b.y;

  cachedNotchGeo = {
    bounds: b,
    hasPhysicalNotch,
    safeTop,
    hardwareNotchWidth,
    centerScreenX,
    collapsedWidth,
    collapsedBadgeWidth,
    expandedWidth,
    barHeight,
    stageWidth,
    stageHeight,
    stageX,
    stageY,
  };
  return cachedNotchGeo;
}

function getActiveCollapsedNotchWidth(geo) {
  if (!geo) return 126;
  if (notchCollapsedWidthOverride > 0) {
    return Math.max(geo.collapsedWidth, Math.min(geo.expandedWidth, Math.round(notchCollapsedWidthOverride)));
  }
  return geo.collapsedWidth;
}

function sendNotchGeometry() {
  if (!notchWin || notchWin.isDestroyed()) return;
  const geo = computeNotchGeometry(false);
  try {
    notchWin.webContents.send('veeco:notch-geometry', {
      hasPhysicalNotch: geo.hasPhysicalNotch,
      hardwareNotchWidth: geo.hardwareNotchWidth,
      collapsedWidth: geo.collapsedWidth,
      collapsedBadgeWidth: geo.collapsedBadgeWidth,
      expandedWidth: geo.expandedWidth,
      barHeight: geo.barHeight,
      fixedStage: USE_FIXED_NOTCH_STAGE,
    });
  } catch {}
}

function stopNotchPointerWatchdog() {
  if (notchPointerWatchdog) {
    clearInterval(notchPointerWatchdog);
    notchPointerWatchdog = null;
  }
}

function isCursorInsideNotchIsland() {
  if (!notchWin || notchWin.isDestroyed() || !notchWin.isVisible()) return false;
  try {
    const pt = screen.getCursorScreenPoint();
    const wb = notchWin.getBounds();
    const lx = pt.x - wb.x;
    const ly = pt.y - wb.y;
    const cushion = notchExpanded ? 8 : 6;
    if (
      notchLastIslandRect
      && notchLastIslandRect.right > notchLastIslandRect.left
      && notchLastIslandRect.bottom > notchLastIslandRect.top
    ) {
      return (
        lx >= notchLastIslandRect.left - cushion
        && lx <= notchLastIslandRect.right + cushion
        && ly >= Math.max(0, notchLastIslandRect.top - cushion)
        && ly <= notchLastIslandRect.bottom + cushion
      );
    }
    const geo = computeNotchGeometry(false);
    const iw = notchExpanded ? geo.expandedWidth : getActiveCollapsedNotchWidth(geo);
    const ih = notchExpanded ? Math.max(geo.barHeight + 92, notchContentHeight || 160) : geo.barHeight;
    const left = (wb.width - iw) / 2;
    return lx >= left - cushion && lx <= left + iw + cushion && ly >= 0 && ly <= ih + cushion;
  } catch {
    return false;
  }
}

function setNotchInteractive(interactive, rect = null) {
  if (rect && typeof rect === 'object' && Number.isFinite(Number(rect.right)) && Number.isFinite(Number(rect.bottom))) {
    notchLastIslandRect = {
      left: Number(rect.left || 0),
      top: Number(rect.top || 0),
      right: Number(rect.right || 0),
      bottom: Number(rect.bottom || 0),
    };
  }
  const next = Boolean(interactive);
  if (!USE_FIXED_NOTCH_STAGE || !notchWin || notchWin.isDestroyed()) {
    notchInteractive = next;
    return;
  }
  if (next === notchInteractive) return;
  notchInteractive = next;
  try {
    if (notchInteractive) {
      notchWin.setIgnoreMouseEvents(false);
      if (!notchPointerWatchdog) {
        notchPointerWatchdog = setInterval(() => {
          if (!notchInteractive || !notchWin || notchWin.isDestroyed()) {
            stopNotchPointerWatchdog();
            return;
          }
          if (!isCursorInsideNotchIsland()) {
            setNotchInteractive(false);
            try { notchWin.webContents.send('veeco:notch-pointer-leave'); } catch {}
          }
        }, 60);
      }
    } else {
      stopNotchPointerWatchdog();
      notchWin.setIgnoreMouseEvents(true, { forward: true });
    }
  } catch {}
}

function applyNotchBoundsNow(expanded, forceRefresh = false) {
  if (!notchWin || notchWin.isDestroyed()) return;
  const geo = computeNotchGeometry(forceRefresh);
  if (USE_FIXED_NOTCH_STAGE) {
    const cur = notchWin.getBounds();
    if (
      cur.x !== geo.stageX
      || cur.y !== geo.stageY
      || cur.width !== geo.stageWidth
      || cur.height !== geo.stageHeight
    ) {
      notchWin.setBounds({ x: geo.stageX, y: geo.stageY, width: geo.stageWidth, height: geo.stageHeight }, false);
    }
    return;
  }
  const b = geo.bounds;
  const islandW = expanded ? geo.expandedWidth : getActiveCollapsedNotchWidth(geo);
  const padX = expanded ? NOTCH_STAGE_PAD_X : 0;
  const padBottom = expanded ? NOTCH_STAGE_PAD_BOTTOM : 0;
  const w = islandW + padX * 2;
  const rawExpH = notchContentHeight > geo.barHeight ? notchContentHeight : 230;
  const h = expanded ? Math.min(NOTCH_STAGE_MAX_CONTENT_H, Math.max(geo.barHeight + 92, rawExpH + padBottom)) : geo.barHeight;
  const minX = b.x;
  const maxX = b.x + b.width - w;
  const x = Math.max(minX, Math.min(maxX, Math.round(geo.centerScreenX - w / 2)));
  const y = b.y;
  notchWin.setBounds({ x, y, width: w, height: h }, false);
}

function positionNotchWindow(expanded, forceRefresh = false) {
  if (!notchWin || notchWin.isDestroyed()) return;
  if (notchCollapseResizeTimer) {
    clearTimeout(notchCollapseResizeTimer);
    notchCollapseResizeTimer = null;
  }
  if (USE_FIXED_NOTCH_STAGE || expanded || forceRefresh) {
    applyNotchBoundsNow(expanded, forceRefresh);
    return;
  }
  // On platforms without forward click-through, keep expanded bounds until collapse transition finishes
  notchCollapseResizeTimer = setTimeout(() => {
    notchCollapseResizeTimer = null;
    if (!notchExpanded) applyNotchBoundsNow(false, false);
  }, 260);
}

function createNotchWindow() {
  if (notchWin && !notchWin.isDestroyed()) return;
  const isMac = process.platform === 'darwin';
  const geo = computeNotchGeometry(true);
  const initX = USE_FIXED_NOTCH_STAGE ? geo.stageX : Math.round(geo.centerScreenX - geo.collapsedWidth / 2);
  const initY = USE_FIXED_NOTCH_STAGE ? geo.stageY : geo.bounds.y;
  const initW = USE_FIXED_NOTCH_STAGE ? geo.stageWidth : geo.collapsedWidth;
  const initH = USE_FIXED_NOTCH_STAGE ? geo.stageHeight : geo.barHeight;
  notchWin = new BrowserWindow({
    x: initX,
    y: initY,
    width: initW,
    height: initH,
    ...(isMac ? { type: 'panel' } : {}),
    frame: false,
    transparent: true,
    roundedCorners: false,
    hasShadow: false,
    resizable: false,
    movable: false,
    minimizable: false,
    maximizable: false,
    fullscreenable: false,
    skipTaskbar: true,
    focusable: false,
    enableLargerThanScreen: true,
    hiddenInMissionControl: true,
    show: false,
    webPreferences: {
      preload: path.join(__dirname, 'notch_preload.js'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
    },
  });
  notchWin.setAlwaysOnTop(true, 'screen-saver', 1);
  if (isMac) {
    notchWin.setVisibleOnAllWorkspaces(true, { visibleOnFullScreen: true });
  }
  if (USE_FIXED_NOTCH_STAGE) {
    notchInteractive = false;
    notchWin.setIgnoreMouseEvents(true, { forward: true });
  }
  positionNotchWindow(false, true);
  notchWin.webContents.on('did-finish-load', () => {
    sendNotchGeometry();
    positionNotchWindow(notchExpanded, true);
    if (lastNotchData && notchWin && !notchWin.isDestroyed()) {
      try { notchWin.webContents.send('veeco:notch-data', lastNotchData); } catch {}
    }
    if (notchEnabled && !hasNativeSwiftNotchHost() && notchWin && !notchWin.isDestroyed() && !notchWin.isVisible()) {
      notchWin.showInactive();
    }
  });
  notchWin.webContents.on('render-process-gone', () => {
    if (isQuitting) return;
    try {
      if (notchWin && !notchWin.isDestroyed()) notchWin.destroy();
    } catch {}
    notchWin = null;
    if (notchEnabled && !hasNativeSwiftNotchHost()) {
      setTimeout(() => ensureNotchWindowReady(), 400);
    }
  });
  notchWin.loadFile(path.join(__dirname, 'notch.html')).catch(() => {});
  notchWin.once('ready-to-show', () => {
    if (notchEnabled && !hasNativeSwiftNotchHost() && notchWin && !notchWin.isDestroyed()) {
      positionNotchWindow(notchExpanded, true);
      notchWin.showInactive();
    }
  });
  notchWin.on('closed', () => {
    stopNotchPointerWatchdog();
    if (notchCollapseResizeTimer) {
      clearTimeout(notchCollapseResizeTimer);
      notchCollapseResizeTimer = null;
    }
    notchInteractive = false;
    notchLastIslandRect = null;
    notchCollapsedWidthOverride = 0;
    notchWin = null;
  });
}

function ensureNotchWindowReady() {
  if (isQuitting) return false;
  const yieldToSwift = hasNativeSwiftNotchHost();
  if (!notchEnabled || yieldToSwift) {
    if (notchWin && !notchWin.isDestroyed() && notchWin.isVisible()) {
      setNotchInteractive(false);
      notchWin.hide();
    }
    return false;
  }
  if (notchWin && !notchWin.isDestroyed() && notchWin.webContents.isCrashed()) {
    try { notchWin.destroy(); } catch {}
    notchWin = null;
  }
  if (!notchWin || notchWin.isDestroyed()) {
    createNotchWindow();
  }
  if (notchWin && !notchWin.isDestroyed()) {
    positionNotchWindow(notchExpanded, true);
    if (!notchWin.isVisible()) notchWin.showInactive();
    return true;
  }
  return false;
}

function setNotchEnabled(enabled) {
  notchEnabled = Boolean(enabled);
  const yieldToSwift = hasNativeSwiftNotchHost();
  if (notchEnabled && !yieldToSwift) {
    ensureNotchWindowReady();
  } else if (notchWin && !notchWin.isDestroyed()) {
    setNotchInteractive(false);
    notchWin.hide();
  }
  refreshTrayMenu();
}

function emitNotchConfigToMain() {
  if (!mainWin || mainWin.isDestroyed()) return;
  try {
    mainWin.webContents.send('veeco:notch-config', {
      enabled: notchEnabled,
      auto_expand: notchAutoExpand,
    });
  } catch {}
}

async function updateNotchConfig(patch = {}, { syncBackend = true, notifyMain = true } = {}) {
  const body = {};
  if (typeof patch.enabled === 'boolean') {
    body.enabled = patch.enabled;
    setNotchEnabled(patch.enabled);
  }
  if (typeof patch.auto_expand === 'boolean') {
    body.auto_expand = patch.auto_expand;
    notchAutoExpand = patch.auto_expand;
    refreshTrayMenu();
  }
  if (syncBackend && Object.keys(body).length > 0) {
    try {
      const res = await httpPostJson(`${VEECO_BASE}/api/notch/config`, body, 1800);
      if (typeof res?.enabled === 'boolean' && res.enabled !== notchEnabled) {
        setNotchEnabled(res.enabled);
      }
      if (typeof res?.auto_expand === 'boolean' && res.auto_expand !== notchAutoExpand) {
        notchAutoExpand = res.auto_expand;
        refreshTrayMenu();
      }
      if (res?.notch && notchWin && !notchWin.isDestroyed() && notchEnabled && !hasNativeSwiftNotchHost()) {
        notchWin.webContents.send('veeco:notch-data', res.notch);
      }
    } catch {}
  }
  if (notifyMain) emitNotchConfigToMain();
  return { ok: true, enabled: notchEnabled, auto_expand: notchAutoExpand };
}

function isMainWindowActivelyViewing(kind, id) {
  if (!mainWin || mainWin.isDestroyed() || !mainWin.isVisible() || !mainWin.isFocused()) return false;
  const k = `${String(kind || 'task').trim()}:${String(id || '').trim()}`;
  return activeMainViewKeys.has(k);
}

function filterOutViewedNotchItems(raw, viewedKeys) {
  if (!raw || typeof raw !== 'object' || !Array.isArray(raw.tasks) || !viewedKeys.size) return raw;
  let removedBlocked = 0;
  let removedPending = 0;
  let removedReview = 0;
  const nextTasks = [];
  for (const t of raw.tasks) {
    if (!t || typeof t !== 'object') continue;
    const key = `${t.kind || 'task'}:${t.id}`;
    const isAttn = t.bucket === 'attention' || t.status === 'blocked' || t.status === 'pending';
    const isRev = t.bucket === 'review' || t.status === 'review';
    if ((isAttn || isRev) && viewedKeys.has(key)) {
      if (t.status === 'blocked') removedBlocked += 1;
      else if (isAttn) removedPending += 1;
      else if (isRev) removedReview += 1;
      continue;
    }
    nextTasks.push(t);
  }
  if (!removedBlocked && !removedPending && !removedReview) return raw;
  const blockedCount = Math.max(0, Number(raw.blocked_count || 0) - removedBlocked);
  const pendingCount = Math.max(0, Number(raw.pending_count || 0) - removedPending);
  const reviewCount = Math.max(0, Number(raw.review_count || 0) - removedReview);
  return {
    ...raw,
    blocked_count: blockedCount,
    pending_count: pendingCount,
    review_count: reviewCount,
    attention_count: blockedCount + pendingCount,
    tasks: nextTasks,
  };
}

async function pollNotchStatusOnce() {
  try {
    let data = await httpGetJson(`${VEECO_BASE}/api/notch/status`, 1800);
    const yieldToSwift = hasNativeSwiftNotchHost();
    if (yieldToSwift) {
      if (notchWin && !notchWin.isDestroyed() && notchWin.isVisible()) notchWin.hide();
      return;
    }
    if (data && Array.isArray(data.tasks) && activeMainViewKeys.size > 0) {
      const autoSeenItems = [];
      const viewedNow = new Set();
      for (const t of data.tasks) {
        if (!t || !t.id) continue;
        const kind = String(t.kind || 'task');
        const isAttnOrRev = t.bucket === 'attention' || t.bucket === 'review' || t.status === 'blocked' || t.status === 'pending' || t.status === 'review';
        if (isAttnOrRev && isMainWindowActivelyViewing(kind, t.id)) {
          autoSeenItems.push({ kind, id: String(t.id) });
          viewedNow.add(`${kind}:${t.id}`);
        }
      }
      if (autoSeenItems.length > 0) {
        data = filterOutViewedNotchItems(data, viewedNow);
        httpPostJson(`${VEECO_BASE}/api/notch/seen`, { items: autoSeenItems }, 1500).catch(() => {});
      }
    }
    if (data && typeof data.enabled === 'boolean' && data.enabled !== notchEnabled) {
      setNotchEnabled(data.enabled);
    }
    if (data && typeof data.auto_expand === 'boolean' && data.auto_expand !== notchAutoExpand) {
      notchAutoExpand = data.auto_expand;
      refreshTrayMenu();
      emitNotchConfigToMain();
    }
    if (data && typeof data === 'object') {
      lastNotchData = data;
    }
    if (notchEnabled) {
      ensureNotchWindowReady();
    }
    if (notchWin && !notchWin.isDestroyed() && notchEnabled) {
      if (!notchWin.isVisible()) notchWin.showInactive();
      notchWin.webContents.send('veeco:notch-data', data);
    }
  } catch {}
}

function startNotchPolling() {
  if (notchPollTimer) clearInterval(notchPollTimer);
  pollNotchStatusOnce();
  notchPollTimer = setInterval(pollNotchStatusOnce, 2500);
}

// --- System Tray & Global Hotkey ---
function createTrayIcon() {
  const trayPath = resolveAssetPath('trayTemplate.png');
  if (trayPath) {
    const img = nativeImage.createFromPath(trayPath);
    if (!img.isEmpty()) {
      if (process.platform === 'darwin') img.setTemplateImage(true);
      return img;
    }
  }
  const fallback = loadAppIcon();
  if (fallback && !fallback.isEmpty()) {
    return fallback.resize({ width: 18, height: 18, quality: 'best' });
  }
  return nativeImage.createEmpty();
}

const ZOOM_STEPS = [0.5, 0.67, 0.75, 0.8, 0.9, 1.0, 1.1, 1.25, 1.5, 1.75, 2.0];

function getMainZoomState() {
  const wc = mainWin && !mainWin.isDestroyed() ? mainWin.webContents : null;
  const raw = wc ? Number(wc.getZoomFactor() || 1) : 1;
  const factor = Number.isFinite(raw) && raw > 0 ? Math.max(0.5, Math.min(2.0, raw)) : 1;
  return { ok: true, factor, percent: Math.round(factor * 100) };
}

function sendMainZoomState(silent = false) {
  if (!mainWin || mainWin.isDestroyed()) return getMainZoomState();
  const st = getMainZoomState();
  try {
    mainWin.webContents.send('veeco:zoom', { factor: st.factor, percent: st.percent, silent: Boolean(silent) });
  } catch {}
  return st;
}

function applyMainZoom(op = 'reset', rawFactor = 1, { notify = true } = {}) {
  const wc = mainWin && !mainWin.isDestroyed() ? mainWin.webContents : null;
  if (!wc) return { ok: false, factor: 1, percent: 100 };
  const cur = getMainZoomState().factor;
  let next = cur;
  if (op === 'reset') {
    next = 1.0;
  } else if (op === 'in') {
    const higher = ZOOM_STEPS.find(s => s > cur + 0.005);
    next = higher || ZOOM_STEPS[ZOOM_STEPS.length - 1];
  } else if (op === 'out') {
    const lower = [...ZOOM_STEPS].reverse().find(s => s < cur - 0.005);
    next = lower || ZOOM_STEPS[0];
  } else if (op === 'set') {
    const num = Number(rawFactor);
    if (Number.isFinite(num) && num > 0) next = Math.max(0.5, Math.min(2.0, num));
  }
  wc.setZoomFactor(next);
  applyVisibleBounds();
  const st = { ok: true, factor: next, percent: Math.round(next * 100) };
  if (notify) {
    try {
      wc.send('veeco:zoom', { factor: st.factor, percent: st.percent, silent: false });
    } catch {}
  }
  return st;
}

let cachedUpdateInfo = null;
let updateCheckTimer = null;
let lastDesktopNotifiedVer = '';

function openUpdateDialogInRenderer() {
  showMainWindow();
  setTimeout(() => {
    if (mainWin && !mainWin.isDestroyed()) {
      mainWin.webContents.send('veeco:open-update', { source: 'menu' });
    }
  }, 120);
}

function setupApplicationMenu() {
  const isMac = process.platform === 'darwin';
  const updLabel = (cachedUpdateInfo && cachedUpdateInfo.has_update)
    ? `发现新版本 ${cachedUpdateInfo.latest_tag || ('v' + cachedUpdateInfo.latest_version)}…`
    : '检查更新…';
  const template = [
    ...(isMac
      ? [
          {
            label: APP_NAME,
            submenu: [
              { label: `关于 ${APP_NAME}`, role: 'about' },
              { label: updLabel, click: () => openUpdateDialogInRenderer() },
              { type: 'separator' },
              { label: '服务', role: 'services' },
              { type: 'separator' },
              { label: `隐藏 ${APP_NAME}`, role: 'hide' },
              { label: '隐藏其他', role: 'hideOthers' },
              { label: '全部显示', role: 'unhide' },
              { type: 'separator' },
              {
                label: `退出 ${APP_NAME}`,
                accelerator: 'Command+Q',
                click: () => {
                  isQuitting = true;
                  app.quit();
                },
              },
            ],
          },
        ]
      : []),
    {
      label: '编辑',
      submenu: [
        { label: '撤销', role: 'undo' },
        { label: '重做', role: 'redo' },
        { type: 'separator' },
        { label: '剪切', role: 'cut' },
        { label: '复制', role: 'copy' },
        { label: '粘贴', role: 'paste' },
        { label: '全选', role: 'selectAll' },
      ],
    },
    {
      label: '视图',
      submenu: [
        { label: '重新加载', role: 'reload' },
        { label: '强制重新加载', role: 'forceReload' },
        { label: '切换开发者工具', role: 'toggleDevTools' },
        { type: 'separator' },
        { label: '实际大小', accelerator: 'CommandOrControl+0', click: () => applyMainZoom('reset') },
        { label: '放大', accelerator: 'CommandOrControl+Plus', click: () => applyMainZoom('in') },
        { label: '缩小', accelerator: 'CommandOrControl+-', click: () => applyMainZoom('out') },
        { type: 'separator' },
        { label: '切换全屏', role: 'togglefullscreen' },
      ],
    },
    {
      label: '窗口',
      submenu: [
        { label: '最小化', role: 'minimize' },
        { label: '缩放', role: 'zoom' },
        {
          label: '关闭窗口',
          accelerator: 'CommandOrControl+W',
          click: () => hideMainWindow(),
        },
        ...(isMac
          ? [
              { type: 'separator' },
              { label: '打开工作台', click: () => showMainWindow() },
              { label: '前置全部窗口', role: 'front' },
            ]
          : []),
      ],
    },
  ];
  Menu.setApplicationMenu(Menu.buildFromTemplate(template));
}

function applyAppBranding() {
  app.setName(APP_NAME);
  const appIcon = loadAppIcon();
  if (process.platform === 'darwin') {
    if (app.dock && appIcon && !appIcon.isEmpty()) {
      app.dock.setIcon(appIcon);
    }
    const iconPath = resolveAssetPath('icon.png');
    const aboutOpts = {
      applicationName: APP_NAME,
      applicationVersion: APP_VERSION,
      copyright: 'Copyright © Veeco',
    };
    if (!app.isPackaged && iconPath && !iconPath.includes('.asar')) {
      aboutOpts.iconPath = iconPath;
    }
    try {
      app.setAboutPanelOptions(aboutOpts);
    } catch {}
  }
  setupApplicationMenu();
}

function hideMainWindow() {
  if (!mainWin || mainWin.isDestroyed()) return;
  if (process.platform === 'darwin') {
    if (mainWin.isFullScreen()) {
      hideAfterExitFullScreen = true;
      mainWin.setFullScreen(false);
      return;
    }
    hideAfterExitFullScreen = false;
    mainWin.hide();
    return;
  }
  mainWin.close();
}

function handleCloseWindowShortcut(event, input) {
  if (!input || input.type !== 'keyDown' || input.alt || input.shift) return false;
  const mod = process.platform === 'darwin'
    ? (input.meta && !input.control)
    : (input.control && !input.meta);
  if (mod && String(input.key || '').toLowerCase() === 'w') {
    event.preventDefault();
    hideMainWindow();
    return true;
  }
  return false;
}

function showMainWindow() {
  hideAfterExitFullScreen = false;
  if (!mainWin || mainWin.isDestroyed()) {
    createMainWindow().catch(() => {});
    return;
  }
  if (mainWin.isMinimized()) mainWin.restore();
  if (process.platform === 'darwin') {
    try { app.focus({ steal: true }); } catch {}
  }
  mainWin.show();
  mainWin.focus();
}

function refreshTrayMenu() {
  if (!tray) return;
  const updLabel = (cachedUpdateInfo && cachedUpdateInfo.has_update)
    ? `发现新版本 ${cachedUpdateInfo.latest_tag || ('v' + cachedUpdateInfo.latest_version)} — 立即下载`
    : '检查更新与镜像下载…';
  const tpl = [
    { label: '打开 Veeco 工作台 (⇧⌘V)', click: () => showMainWindow() },
    { label: updLabel, click: () => openUpdateDialogInRenderer() },
    {
      label: '刘海屏 Agent 桌宠',
      type: 'checkbox',
      checked: notchEnabled,
      click: () => { updateNotchConfig({ enabled: !notchEnabled }).catch(() => {}); },
    },
    {
      label: '新消息与任务完成自动展开',
      type: 'checkbox',
      checked: notchAutoExpand,
      enabled: notchEnabled,
      click: () => { updateNotchConfig({ auto_expand: !notchAutoExpand }).catch(() => {}); },
    },
    { type: 'separator' },
    {
      label: `复制共享 CDP (127.0.0.1:${CDP_PORT})`,
      click: () => clipboard.writeText(`http://127.0.0.1:${CDP_PORT}`),
    },
    { type: 'separator' },
    { label: '退出 Veeco', click: () => { isQuitting = true; app.quit(); } },
  ];
  tray.setContextMenu(Menu.buildFromTemplate(tpl));
}

function setupTrayAndShortcuts() {
  try {
    tray = new Tray(createTrayIcon());
    tray.setToolTip('Veeco · 个人 AI 工作台');
    refreshTrayMenu();
    tray.on('double-click', () => showMainWindow());
  } catch {}
  try {
    globalShortcut.register('CommandOrControl+Shift+V', () => {
      if (mainWin && !mainWin.isDestroyed() && mainWin.isVisible() && mainWin.isFocused()) {
        hideMainWindow();
      } else {
        showMainWindow();
      }
    });
  } catch {}
}

function registerIpcHandlers() {
  ipcMain.on('veeco:notch-expand', (_ev, payload) => {
    if (payload && typeof payload === 'object') {
      notchExpanded = Boolean(payload.expanded);
      if (Number.isFinite(Number(payload.height)) && Number(payload.height) > 0) {
        notchContentHeight = Math.ceil(Number(payload.height));
      }
    } else {
      notchExpanded = Boolean(payload);
    }
    if (!USE_FIXED_NOTCH_STAGE) {
      positionNotchWindow(notchExpanded);
    }
  });
  ipcMain.on('veeco:notch-collapsed-width', (_ev, width) => {
    const w = Number(width || 0);
    if (!Number.isFinite(w) || w <= 0) return;
    const next = Math.round(w);
    if (next === notchCollapsedWidthOverride) return;
    notchCollapsedWidthOverride = next;
    if (!USE_FIXED_NOTCH_STAGE && !notchExpanded) {
      positionNotchWindow(false);
    }
  });
  ipcMain.on('veeco:notch-interactive', (_ev, payload) => {
    if (payload && typeof payload === 'object') {
      setNotchInteractive(Boolean(payload.interactive), payload.rect || null);
    } else {
      setNotchInteractive(Boolean(payload), null);
    }
  });
  ipcMain.on('veeco:notch-open-main', () => showMainWindow());
  ipcMain.on('veeco:notch-set-auto-expand', (_ev, autoExpand) => {
    updateNotchConfig({ auto_expand: Boolean(autoExpand) }).catch(() => {});
  });
  ipcMain.on('veeco:notch-open-task', (_ev, payload) => {
    notchExpanded = false;
    setNotchInteractive(false);
    if (!USE_FIXED_NOTCH_STAGE) {
      positionNotchWindow(false);
    }
    const tid = String(payload?.taskId || '').trim();
    const kind = String(payload?.kind || 'task').trim() || 'task';
    if (tid) {
      activeMainViewKeys.add(`${kind}:${tid}`);
      httpPostJson(`${VEECO_BASE}/api/notch/seen`, { items: [{ kind, id: tid }] }, 1800)
        .then(res => {
          if (res?.notch && notchWin && !notchWin.isDestroyed() && notchEnabled && !hasNativeSwiftNotchHost()) {
            notchWin.webContents.send('veeco:notch-data', res.notch);
          }
        })
        .catch(() => {});
    }
    showMainWindow();
    if (mainWin && !mainWin.isDestroyed() && tid) {
      mainWin.webContents.send('veeco:navigate-task', payload);
    }
  });

  ipcMain.on('veeco:browser-sync', (_ev, params = {}) => {
    lastBounds = {
      visible: Boolean(params.visible),
      x: Number(params.x || 0),
      y: Number(params.y || 0),
      width: Number(params.width || 0),
      height: Number(params.height || 0),
    };
    if (lastBounds.visible) ensureAtLeastOneTab();
    else if (browserAnnotateActive) setBrowserAnnotateMode(false).catch(() => {});
    applyVisibleBounds();
  });

function _decodeXmlEntities(s) {
  return String(s || '')
    .replace(/&#x([0-9a-fA-F]+);/g, (_m, hex) => String.fromCodePoint(parseInt(hex, 16)))
    .replace(/&#(\d+);/g, (_m, dec) => String.fromCodePoint(parseInt(dec, 10)))
    .replace(/&apos;/g, "'")
    .replace(/&quot;/g, '"')
    .replace(/&gt;/g, '>')
    .replace(/&lt;/g, '<')
    .replace(/&amp;/g, '&');
}

function normalizeLocalPathForInspect(raw) {
  let text = String(raw || '').trim();
  if (!text || text.length > 4096 || /[\x00\r\n]/.test(text)) return '';
  if (/^file:\/\//i.test(text)) {
    try {
      text = fileURLToPath(text);
    } catch {
      return '';
    }
  } else if (text.length >= 2 && text[0] === text[text.length - 1] && (text[0] === "'" || text[0] === '"')) {
    text = text.slice(1, -1);
  } else if (text.includes('\\') && !/^[A-Za-z]:[\\/]/.test(text)) {
    text = text.replace(/\\([ \t'"()&[\];!$`~])/g, '$1');
  }
  if (text === '~' || text.startsWith('~/')) {
    text = path.join(os.homedir(), text.slice(1));
  }
  if (!path.isAbsolute(text)) return '';
  return text;
}

function inspectLocalPathsMain(rawPaths) {
  if (!Array.isArray(rawPaths) || !rawPaths.length) return [];
  const out = [];
  const seen = new Set();
  for (const raw of rawPaths.slice(0, 16)) {
    const norm = normalizeLocalPathForInspect(raw);
    if (!norm) continue;
    let exists = false;
    let isDir = false;
    let isFile = false;
    let size = 0;
    let resolved = norm;
    try {
      const st = fs.statSync(norm);
      exists = true;
      isDir = st.isDirectory();
      isFile = st.isFile();
      size = isFile ? Number(st.size || 0) : 0;
      try { resolved = fs.realpathSync(norm); } catch { resolved = path.resolve(norm); }
    } catch {
      resolved = norm;
    }
    if (seen.has(resolved)) continue;
    seen.add(resolved);
    out.push({
      raw: String(raw || ''),
      path: resolved,
      name: path.basename(resolved) || resolved,
      exists,
      is_dir: isDir,
      is_file: isFile,
      size,
    });
  }
  return out;
}

const MAC_CLIPBOARD_PATHS_JXA = `
ObjC.import("AppKit");
var pb = $.NSPasteboard.generalPasteboard;
var out = [];
var arr = pb.propertyListForType("NSFilenamesPboardType");
if (arr && !arr.isNil() && arr.count) {
  for (var i = 0; i < arr.count; i++) {
    var s = ObjC.unwrap(arr.objectAtIndex(i));
    if (s) out.push(String(s));
  }
}
if (!out.length) {
  var objs = pb.readObjectsForClassesOptions($([$.NSURL]), $({NSPasteboardURLReadingFileURLsOnlyKey: true}));
  if (objs && !objs.isNil() && objs.count) {
    for (var i = 0; i < objs.count; i++) {
      var u = objs.objectAtIndex(i);
      if (u && !u.isNil()) {
        var fp = u.filePathURL;
        var p = fp && !fp.isNil() ? ObjC.unwrap(fp.path) : ObjC.unwrap(u.path);
        if (p) out.push(String(p));
      }
    }
  }
}
JSON.stringify(out);
`.trim();

function readClipboardPathsMain() {
  const rawPaths = [];
  if (process.platform === 'darwin') {
    try {
      const buf = clipboard.readBuffer('NSFilenamesPboardType');
      if (buf && buf.length > 0) {
        const xml = buf.toString('utf8');
        const re = /<string>([\s\S]*?)<\/string>/gi;
        let m;
        while ((m = re.exec(xml)) !== null) {
          const p = _decodeXmlEntities(m[1]).trim();
          if (p) rawPaths.push(p);
        }
      }
    } catch {}
    if (!rawPaths.length) {
      try {
        const fileUrl = String(clipboard.read('public.file-url') || '').trim();
        if (fileUrl.startsWith('file://') && !fileUrl.startsWith('file:///.file/id=')) {
          rawPaths.push(fileUrl);
        } else if (fileUrl.startsWith('file:///.file/id=')) {
          const res = execFileSync('osascript', ['-l', 'JavaScript', '-e', MAC_CLIPBOARD_PATHS_JXA], {
            encoding: 'utf8',
            timeout: 1200,
          });
          const parsed = JSON.parse(String(res || '[]').trim() || '[]');
          if (Array.isArray(parsed)) {
            for (const x of parsed) if (typeof x === 'string' && x.trim()) rawPaths.push(x.trim());
          }
        }
      } catch {}
    }
  } else if (process.platform === 'linux') {
    try {
      const uriList = String(clipboard.read('text/uri-list') || clipboard.read('x-special/gnome-copied-files') || '');
      for (const ln of uriList.split(/\r?\n/)) {
        const s = ln.trim();
        if (s.startsWith('file://')) rawPaths.push(s);
      }
    } catch {}
  } else if (process.platform === 'win32') {
    try {
      const buf = clipboard.readBuffer('FileNameW');
      if (buf && buf.length > 0) {
        const p = buf.toString('ucs2').replace(/\0+$/, '').trim();
        if (p) rawPaths.push(p);
      }
    } catch {}
  }
  if (!rawPaths.length) return [];
  return inspectLocalPathsMain(rawPaths).filter(it => it.exists);
}

  ipcMain.on('veeco:clipboard-paths', ev => {
    try {
      ev.returnValue = { ok: true, items: readClipboardPathsMain() };
    } catch {
      ev.returnValue = { ok: false, items: [] };
    }
  });

  ipcMain.on('veeco:inspect-paths', (ev, rawPaths) => {
    try {
      ev.returnValue = { ok: true, items: inspectLocalPathsMain(rawPaths) };
    } catch {
      ev.returnValue = { ok: false, items: [] };
    }
  });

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
        else if (browserAnnotateActive) setBrowserAnnotateMode(false).catch(() => {});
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
        const targetUrl = normalizeUrl(params.url || 'about:blank');
        if (params.reuseBlank && targetUrl !== 'about:blank') {
          let blankEntry = null;
          const activeEntry = tabs.get(activeTabId);
          if (activeEntry && !activeEntry.view.webContents.isDestroyed()) {
            const curU = activeEntry.view.webContents.getURL() || activeEntry.pendingUrl || '';
            if (!curU || curU === 'about:blank') blankEntry = activeEntry;
          }
          if (!blankEntry && tabs.size === 1) {
            const onlyEntry = tabs.values().next().value;
            if (onlyEntry && !onlyEntry.view.webContents.isDestroyed()) {
              const curU = onlyEntry.view.webContents.getURL() || onlyEntry.pendingUrl || '';
              if (!curU || curU === 'about:blank') blankEntry = onlyEntry;
            }
          }
          if (blankEntry) {
            activeTabId = blankEntry.id;
            blankEntry.pendingUrl = targetUrl;
            blankEntry.view.webContents.loadURL(targetUrl).catch(() => {});
            applyVisibleBounds();
            emitBrowserState();
            return buildBrowserState();
          }
        }
        createEmbeddedTab(params.url || 'about:blank', {
          activate: params.activate !== false,
          group_id: params.group_id || '',
          group_name: params.group_name || '',
          group_color: params.group_color || '',
        });
        return buildBrowserState();
      }
      case 'browserActivateTab': {
        const prev = tabs.get(activeTabId);
        const entry = findTabByAnyId(params.tabId);
        if (entry) {
          activeTabId = entry.id;
          applyVisibleBounds();
          if (browserAnnotateActive) {
            if (prev && prev.id !== entry.id) await disableTabAnnotator(prev);
            const ok = await enableTabAnnotator(entry);
            if (!ok) await setBrowserAnnotateMode(false);
          }
        }
        return buildBrowserState();
      }
      case 'browserAnnotateSet': {
        const active = await setBrowserAnnotateMode(Boolean(params.active));
        return { ok: true, active };
      }
      case 'browserAnnotateState': {
        return { ok: true, active: browserAnnotateActive };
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
          const zoom = getMainZoomState().factor || 1;
          menu.popup({
            window: mainWin,
            x: Math.round(Number(params.x || 0) * zoom),
            y: Math.round(Number(params.y || 0) * zoom),
            callback: () => setTimeout(() => finish(''), 40),
          });
        });
      }
      case 'setNotchPet': {
        const patch = { enabled: Boolean(params.enabled) };
        if (typeof params.auto_expand === 'boolean') patch.auto_expand = params.auto_expand;
        await updateNotchConfig(patch, { syncBackend: false, notifyMain: false });
        if (!notchPollTimer) startNotchPolling();
        else pollNotchStatusOnce();
        return { ok: true, enabled: notchEnabled, auto_expand: notchAutoExpand };
      }
      case 'setNotchConfig': {
        const patch = {};
        if (typeof params.enabled === 'boolean') patch.enabled = params.enabled;
        if (typeof params.auto_expand === 'boolean') patch.auto_expand = params.auto_expand;
        await updateNotchConfig(patch, { syncBackend: Boolean(params.syncBackend), notifyMain: false });
        if (!notchPollTimer) startNotchPolling();
        else pollNotchStatusOnce();
        return { ok: true, enabled: notchEnabled, auto_expand: notchAutoExpand };
      }
      case 'notchRefresh': {
        if (!notchPollTimer) startNotchPolling();
        else pollNotchStatusOnce();
        return { ok: true };
      }
      case 'setActiveView': {
        const items = Array.isArray(params?.items) ? params.items : [];
        const next = new Set();
        for (const it of items) {
          if (it && it.id) next.add(`${String(it.kind || 'task').trim()}:${String(it.id).trim()}`);
        }
        activeMainViewKeys = next;
        if (next.size > 0 && mainWin && !mainWin.isDestroyed() && mainWin.isFocused()) {
          pollNotchStatusOnce();
        }
        return { ok: true };
      }
      case 'notchSeen': {
        const items = Array.isArray(params?.items) ? params.items : [];
        if (items.length > 0) {
          try {
            const res = await httpPostJson(`${VEECO_BASE}/api/notch/seen`, { items }, 1800);
            if (res?.notch && notchWin && !notchWin.isDestroyed() && notchEnabled && !hasNativeSwiftNotchHost()) {
              notchWin.webContents.send('veeco:notch-data', res.notch);
            }
          } catch {}
        }
        return { ok: true };
      }
      case 'revealInFolder': {
        if (params.path) shell.showItemInFolder(String(params.path));
        return { ok: true };
      }
      case 'openPath': {
        if (params.path) {
          const errMsg = await shell.openPath(String(params.path));
          if (errMsg) return { ok: false, error: String(errMsg) };
        }
        return { ok: true };
      }
      case 'openExternal': {
        if (params.url && isSafeExternalUrl(params.url)) {
          await shell.openExternal(String(params.url));
          return { ok: true };
        }
        return { ok: false, error: 'unsupported url' };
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
      case 'readClipboardPaths': {
        return { ok: true, items: readClipboardPathsMain() };
      }
      case 'inspectPaths': {
        return { ok: true, items: inspectLocalPathsMain(params?.paths) };
      }
      case 'notify': {
        if (Notification.isSupported()) {
          const n = new Notification({
            title: String(params.title || 'Veeco'),
            body: String(params.body || ''),
          });
          if (params.taskId) {
            n.on('click', () => {
              showMainWindow();
              if (mainWin && !mainWin.isDestroyed()) {
                mainWin.webContents.send('veeco:navigate-task', { taskId: String(params.taskId) });
              }
            });
          }
          n.show();
        }
        return { ok: true };
      }
      case 'getZoom':
        return getMainZoomState();
      case 'setZoom':
        return applyMainZoom(String(params.op || 'set'), params.factor, { notify: true });
      case 'windowZoom': {
        if (mainWin && !mainWin.isDestroyed()) {
          if (mainWin.isMaximized()) mainWin.unmaximize();
          else mainWin.maximize();
        }
        return { ok: true };
      }
      case 'windowDrag':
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
  if (cleanChromeUA) sharedSession.setUserAgent(cleanChromeUA);

  const appIcon = loadAppIcon();
  mainWin = new BrowserWindow({
    width: 1460,
    height: 920,
    minWidth: 960,
    minHeight: 620,
    backgroundColor: '#181818',
    title: APP_NAME,
    ...(appIcon && !appIcon.isEmpty() ? { icon: appIcon } : {}),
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

  attachMainWindowLinkHandlers(mainWin);

  mainWin.on('enter-full-screen', () => mainWin.webContents.send('veeco:fullscreen', true));
  mainWin.on('leave-full-screen', () => {
    mainWin.webContents.send('veeco:fullscreen', false);
    if (hideAfterExitFullScreen) {
      hideAfterExitFullScreen = false;
      if (mainWin && !mainWin.isDestroyed()) {
        mainWin.hide();
      }
    }
  });
  mainWin.on('resize', () => applyVisibleBounds());
  mainWin.webContents.on('before-input-event', (event, input) => {
    if (handleCloseWindowShortcut(event, input)) return;
    if (input.type !== 'keyDown' || input.alt) return;
    const mod = process.platform === 'darwin' ? (input.meta && !input.control) : (input.control && !input.meta);
    if (!mod) return;
    const k = String(input.key || '');
    if (k === '=' || k === '+') {
      event.preventDefault();
      applyMainZoom('in');
    } else if (k === '-' || k === '_') {
      event.preventDefault();
      applyMainZoom('out');
    } else if (k === '0') {
      event.preventDefault();
      applyMainZoom('reset');
    }
  });
  mainWin.webContents.on('zoom-changed', (_ev, direction) => {
    applyMainZoom(direction === 'in' ? 'in' : 'out');
  });
  mainWin.webContents.on('did-finish-load', () => {
    if (mainLoadRetryTimer) {
      clearTimeout(mainLoadRetryTimer);
      mainLoadRetryTimer = null;
    }
    const st = getMainZoomState();
    sendMainZoomState(st.percent === 100);
    emitNotchConfigToMain();
    if (!notchPollTimer) startNotchPolling();
    else pollNotchStatusOnce();
    ensureNotchWindowReady();
  });
  mainWin.on('close', ev => {
    if (process.platform === 'darwin' && !isQuitting) {
      ev.preventDefault();
      hideMainWindow();
    }
  });
  mainWin.on('closed', () => {
    if (mainLoadRetryTimer) {
      clearTimeout(mainLoadRetryTimer);
      mainLoadRetryTimer = null;
    }
    tabs.clear();
    activeTabId = '';
    mainWin = null;
  });

  writeSharedState(true);
  const loadWorkbench = async (attempt = 0) => {
    if (isQuitting || !mainWin || mainWin.isDestroyed()) return;
    try {
      await mainWin.loadURL(`${VEECO_BASE}/?veeco_shell=1`);
    } catch {
      if (isQuitting || !mainWin || mainWin.isDestroyed() || attempt >= 8) return;
      if (mainLoadRetryTimer) clearTimeout(mainLoadRetryTimer);
      mainLoadRetryTimer = setTimeout(async () => {
        mainLoadRetryTimer = null;
        await ensureBackendServer().catch(() => false);
        loadWorkbench(attempt + 1);
      }, Math.min(2500, 500 + attempt * 350));
    }
  };
  await loadWorkbench(0);
}

async function pollDesktopUpdateOnce() {
  try {
    const res = await httpGetJson(`${VEECO_BASE}/api/update/status`, 2500);
    if (!res || typeof res !== 'object') return;
    cachedUpdateInfo = res;
    refreshTrayMenu();
    if (process.platform === 'darwin') setupApplicationMenu();
    const ver = String(res.latest_version || '');
    if (res.has_update && !res.dismissed && ver && ver !== lastDesktopNotifiedVer) {
      lastDesktopNotifiedVer = ver;
      if (Notification.isSupported()) {
        const n = new Notification({
          title: `Veeco ${res.latest_tag || ('v' + ver)} 已发布`,
          body: '点击查看更新说明并一键高速下载安装包。',
        });
        n.on('click', () => openUpdateDialogInRenderer());
        n.show();
      }
    }
  } catch {}
}

function startDesktopUpdateMonitor() {
  if (updateCheckTimer) clearInterval(updateCheckTimer);
  setTimeout(() => { pollDesktopUpdateOnce().catch(() => {}); }, 6000);
  updateCheckTimer = setInterval(() => { pollDesktopUpdateOnce().catch(() => {}); }, 6 * 3600 * 1000);
}

app.whenReady().then(async () => {
  applyAppBranding();
  await startControlServer();
  registerIpcHandlers();
  setupTrayAndShortcuts();

  const refreshNotchLayout = () => {
    computeNotchGeometry(true);
    sendNotchGeometry();
    positionNotchWindow(notchExpanded, true);
    ensureNotchWindowReady();
  };
  screen.on('display-metrics-changed', refreshNotchLayout);
  screen.on('display-added', refreshNotchLayout);
  screen.on('display-removed', refreshNotchLayout);
  if (powerMonitor && typeof powerMonitor.on === 'function') {
    powerMonitor.on('resume', refreshNotchLayout);
    powerMonitor.on('unlock-screen', refreshNotchLayout);
  }

  app.on('activate', async () => {
    showMainWindow();
    ensureNotchWindowReady();
  });

  try {
    await createMainWindow();
  } catch {}
  ensureNotchWindowReady();
  startNotchPolling();
  startDesktopUpdateMonitor();
});

app.on('before-quit', () => {
  isQuitting = true;
  if (mainLoadRetryTimer) {
    clearTimeout(mainLoadRetryTimer);
    mainLoadRetryTimer = null;
  }
  if (notchPollTimer) clearInterval(notchPollTimer);
  if (updateCheckTimer) clearInterval(updateCheckTimer);
  stopNotchPointerWatchdog();
  if (notchCollapseResizeTimer) clearTimeout(notchCollapseResizeTimer);
  try { globalShortcut.unregisterAll(); } catch {}
  try { if (controlServer) controlServer.close(); } catch {}
  writeSharedState(false);
});

app.on('window-all-closed', () => {
  if (process.platform !== 'darwin') {
    app.quit();
  }
});
