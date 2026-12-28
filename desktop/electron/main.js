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
const { spawn, execFile, execFileSync } = require('child_process');
const crypto = require('crypto');
const fs = require('fs');
const http = require('http');
const os = require('os');
const path = require('path');
const { fileURLToPath } = require('url');
const { ANNOTATOR_CSS, buildAnnotatorScript, buildDestroyScript } = require('./annotator_inject');
const {
  clampNotchOffsetX,
  computeStageX,
  readNotchPrefs,
  writeNotchPrefs,
} = require('./notch_position');
const {
  isSafeExternalUrl,
  isSafeEmbeddedBrowserUrl,
  classifyMainWindowOpen,
  classifyMainWindowNavigation,
  buildMainContextMenuSpec,
} = require('./link_policy');
const {
  DEFAULT_MAX_LIVE_TABS,
  DEFAULT_IDLE_TAB_RECLAIM_MS,
  DEFAULT_STALE_BLANK_RECLAIM_MS,
  getLiveWebContents,
  inferLineFromTab,
  pruneDestroyedTabs,
  findReusableBlankTab,
  buildBrowserStateSnapshot,
  pickNextActiveTabId,
  resolveMenuCloseAction,
  resolveCloseShortcutAction,
  selectIdleTabsToReclaim,
} = require('./tab_state');
const {
  DEFAULT_FULLSCREEN_REVEAL_EDGE_PX,
  normalizeFullscreenMode,
  normalizeFullscreenRevealEdgePx,
  resolveNativeFullscreenEdgeAddonPath,
  readFullscreenPrefs,
  writeFullscreenPrefs,
  resolveWindowFullscreenConfig,
  planMacWindowChromeSync,
  planFullscreenToggle,
  planFullscreenModeSwitch,
  planHideWindowFullscreen,
} = require('./fullscreen_policy');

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
const WINDOW_PREFS_FILE = path.join(PROFILE_DIR, 'veeco-window-prefs.json');
const NOTCH_PREFS_FILE = path.join(PROFILE_DIR, 'veeco-notch-prefs.json');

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
let lastNotchPayloadSig = '';
let isPowerPaused = false;
let mainWinVisible = true;
let tabThrottleSweepTimer = null;
let mainLoadRetryTimer = null;
let activeMainViewKeys = new Set();
let hideAfterExitFullScreen = false;
let fullscreenMode = normalizeFullscreenMode(readFullscreenPrefs(WINDOW_PREFS_FILE).fullscreenMode);
let pendingFullScreenableAfterLeave = null;
let macFullscreenEdgeAddon = null;
let macFullscreenEdgeLoadAttempted = false;
const MAC_FULLSCREEN_REVEAL_EDGE_PX = normalizeFullscreenRevealEdgePx(
  process.env.VEECO_FULLSCREEN_EDGE_PX || DEFAULT_FULLSCREEN_REVEAL_EDGE_PX,
);

let sharedSession = null;
let cleanChromeUA = '';
let tabSeq = 0;
let activeTabId = '';
let lastBounds = { visible: false, paneVisible: false, x: 0, y: 0, width: 0, height: 0 };
/** @type {Map<string, { id: string, view: WebContentsView, target_id: string, pendingUrl: string, line: string, group_id: string, group_name: string, group_color: string, annCssKey?: string }>} */
const tabs = new Map();
const ANN_TOKEN = crypto.randomBytes(12).toString('hex');
const ANN_PREFIX = `__VEECO_ANN_${ANN_TOKEN}__:`;
let browserAnnotateActive = false;
let annotationLocale = 'zh-CN';

function removeTabViewFromWindow(entry) {
  if (!entry || !entry.view) return;
  try {
    if (mainWin && !mainWin.isDestroyed()) {
      mainWin.contentView.removeChildView(entry.view);
    }
  } catch {}
}

function pruneDeadTabs() {
  const { removed, activeTabId: nextActiveId } = pruneDestroyedTabs(tabs, activeTabId, removeTabViewFromWindow);
  activeTabId = nextActiveId;
  return removed;
}

function handleTabDestroyed(tabId, entry) {
  const existed = tabs.get(tabId) === entry;
  if (existed) tabs.delete(tabId);
  removeTabViewFromWindow(entry);
  if (!existed) return;
  if (activeTabId === tabId) {
    activeTabId = tabs.keys().next().value || '';
    if (browserAnnotateActive) {
      browserAnnotateActive = false;
      if (mainWin && !mainWin.isDestroyed() && mainWin.webContents && !mainWin.webContents.isDestroyed()) {
        try {
          mainWin.webContents.send('veeco:browser-annotate', { type: 'state', active: false });
        } catch {}
      }
    }
  }
  if (!isQuitting && mainWin && !mainWin.isDestroyed()) {
    applyVisibleBounds();
    emitBrowserState();
  }
}

async function disableTabAnnotator(entry) {
  const wc = getLiveWebContents(entry);
  if (!wc) return;
  try { await wc.executeJavaScript(buildDestroyScript(), true); } catch {}
  if (entry.annCssKey) {
    const k = entry.annCssKey;
    entry.annCssKey = '';
    try { await wc.removeInsertedCSS(k); } catch {}
  }
}

async function enableTabAnnotator(entry) {
  const wc = getLiveWebContents(entry);
  if (!wc) return false;
  const url = String(wc.getURL() || '').trim();
  if (!url || url === 'about:blank') return false;
  await disableTabAnnotator(entry);
  try {
    entry.annCssKey = await wc.insertCSS(ANNOTATOR_CSS);
    await wc.executeJavaScript(buildAnnotatorScript(ANN_TOKEN, annotationLocale), true);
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

async function ensurePackagedBackend() {
  const runtime = path.join(app.getPath('appData'), 'Veeco', 'runtime');
  const en = !app.getLocale().startsWith('zh');
  const details = {
    busy: en ? 'The previous backend is busy. Retry after active tasks and publishing finish.' : '旧后台正忙。请等执行中和发布中的任务完成后重试。',
    occupied: en ? 'Could not verify the local service on port 8765. Check the existing service and retry.' : '无法确认端口 8765 上的服务属于当前安装版。请检查占用该端口的服务后重试。',
    newer: en ? 'A newer backend is running. Open the latest copy of Veeco.' : '已有更新版本的后台在运行。请打开最新版 Veeco。',
    bundle: en ? 'The app and bundled backend versions differ. Reinstall Veeco.' : '应用和内置后台版本不一致，请重新安装 Veeco。',
  };
  while (!isQuitting) {
    const error = await new Promise(resolve => {
      execFile(resolvePythonBinary(), ['-m', 'workbench.desktop_backend', runtime, APP_VERSION],
        { cwd: REPO_ROOT, timeout: 30000 }, (err, _out, stderr) => {
          resolve(err ? (stderr.trim().split('\n').pop() || 'startup') : '');
        });
    });
    if (!error) return true;
    const { response } = await dialog.showMessageBox({
      type: 'warning',
      message: en ? 'Veeco could not start its backend' : 'Veeco 无法启动配套后台',
      detail: details[error] || (en ? 'Check Python 3.11+ and retry. No forced shutdown was attempted.' : '请检查 Python 3.11 或更高版本是否可用，再重试。未强制结束后台。'),
      buttons: en ? ['Retry', 'Quit'] : ['重试', '退出'], cancelId: 1,
    });
    if (response !== 0) {
      app.quit();
      return false;
    }
  }
  return false;
}

async function ensureBackendServer() {
  const bundled = app.isPackaged && REPO_ROOT === path.join(process.resourcesPath, 'backend');
  if (bundled && VEECO_HOST === '127.0.0.1' && VEECO_PORT === 8765) {
    return ensurePackagedBackend();
  }
  // External server overrides and source worktrees never transfer ownership.
  if (await checkHealth()) return true;
  if (bundled) {
    dialog.showErrorBox(APP_NAME, `Veeco cannot reach the configured backend at ${VEECO_BASE}.`);
    app.quit();
    return false;
  }
  const appPy = path.join(REPO_ROOT, 'app.py');
  if (!fs.existsSync(appPy)) return false;
  const child = spawn(resolvePythonBinary(), [appPy, 'serve'], {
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

async function resolveTargetId(entry) {
  const wc = getLiveWebContents(entry);
  if (!wc) return '';
  if (entry.target_id) return entry.target_id;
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

function findTabByAnyId(idOrTarget, opts = {}) {
  const key = String(idOrTarget || '').trim();
  if (!key) return null;
  const includeDestroyed = Boolean(opts && opts.includeDestroyed);
  if (!includeDestroyed) pruneDeadTabs();
  if (tabs.has(key)) {
    const direct = tabs.get(key);
    return (includeDestroyed || getLiveWebContents(direct)) ? direct : null;
  }
  for (const entry of tabs.values()) {
    if (entry.target_id && entry.target_id === key) {
      if (includeDestroyed || getLiveWebContents(entry)) return entry;
    }
  }
  return null;
}

function buildBrowserState() {
  const snap = buildBrowserStateSnapshot({
    tabsMap: tabs,
    activeTabId,
    cdpPort: CDP_PORT,
    onRemove: removeTabViewFromWindow,
  });
  activeTabId = snap.activeTabId;
  return snap.state;
}

function emitBrowserState() {
  if (!mainWin || mainWin.isDestroyed() || !mainWin.webContents || mainWin.webContents.isDestroyed()) return;
  try {
    mainWin.webContents.send('veeco:browser-event', buildBrowserState());
  } catch (err) {
    console.error('[veeco-electron] emitBrowserState failed:', err && err.message ? err.message : err);
  }
}

const DEFAULT_HIDDEN_TAB_BOUNDS = { x: 0, y: 0, width: 1280, height: 820 };

function resolveInitialEmbeddedBounds() {
  if (mainWin && !mainWin.isDestroyed() && lastBounds.width >= 40 && lastBounds.height >= 40) {
    const zoom = getMainZoomState().factor || 1;
    const [contentW, contentH] = mainWin.getContentSize();
    const x = Math.max(0, Math.round(lastBounds.x * zoom));
    const y = Math.max(0, Math.round(lastBounds.y * zoom));
    const width = Math.max(40, Math.min(Math.max(40, contentW - x), Math.round(lastBounds.width * zoom)));
    const height = Math.max(40, Math.min(Math.max(40, contentH - y), Math.round(lastBounds.height * zoom)));
    return { x, y, width, height };
  }
  return { ...DEFAULT_HIDDEN_TAB_BOUNDS };
}

function applyVisibleBounds() {
  if (!mainWin || mainWin.isDestroyed()) return;
  pruneDeadTabs();
  const show = Boolean(lastBounds.visible && lastBounds.width >= 40 && lastBounds.height >= 40);
  const zoom = getMainZoomState().factor || 1;
  const [contentW, contentH] = mainWin.getContentSize();
  const x = Math.max(0, Math.round(lastBounds.x * zoom));
  const y = Math.max(0, Math.round(lastBounds.y * zoom));
  const width = Math.max(40, Math.min(Math.max(40, contentW - x), Math.round(lastBounds.width * zoom)));
  const height = Math.max(40, Math.min(Math.max(40, contentH - y), Math.round(lastBounds.height * zoom)));
  const bKey = `${x},${y},${width},${height}`;
  const fallbackKey = `${DEFAULT_HIDDEN_TAB_BOUNDS.x},${DEFAULT_HIDDEN_TAB_BOUNDS.y},${DEFAULT_HIDDEN_TAB_BOUNDS.width},${DEFAULT_HIDDEN_TAB_BOUNDS.height}`;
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
      } else if (!isCurrent && !entry._lastBoundsKey) {
        entry.view.setBounds({ ...DEFAULT_HIDDEN_TAB_BOUNDS });
        entry._lastBoundsKey = fallbackKey;
      }
    } catch {}
  }
  syncEmbeddedTabThrottling();
}

const MAX_LIVE_EMBEDDED_TABS = Math.max(
  2,
  Number(process.env.VEECO_MAX_EMBEDDED_TABS || DEFAULT_MAX_LIVE_TABS) || DEFAULT_MAX_LIVE_TABS,
);
const IDLE_TAB_RECLAIM_MS = Math.max(
  60 * 1000,
  Number(process.env.VEECO_IDLE_TAB_RECLAIM_MS || DEFAULT_IDLE_TAB_RECLAIM_MS) || DEFAULT_IDLE_TAB_RECLAIM_MS,
);
const STALE_BLANK_RECLAIM_MS = Math.max(
  30 * 1000,
  Number(process.env.VEECO_STALE_BLANK_RECLAIM_MS || DEFAULT_STALE_BLANK_RECLAIM_MS) || DEFAULT_STALE_BLANK_RECLAIM_MS,
);

function reclaimIdleEmbeddedTabs(opts = {}) {
  if (tabs.size <= 1) return 0;
  pruneDeadTabs();
  const { tabIds } = selectIdleTabsToReclaim(tabs, activeTabId, {
    nowMs: Date.now(),
    maxLiveTabs: MAX_LIVE_EMBEDDED_TABS,
    idleMs: IDLE_TAB_RECLAIM_MS,
    staleBlankMs: STALE_BLANK_RECLAIM_MS,
    protectedTabIds: opts.protectedTabIds,
  });
  if (!tabIds.length) return 0;
  let closed = 0;
  for (const tid of tabIds) {
    if (tid === activeTabId) continue;
    const res = destroyTab(tid);
    if (res && res.closed) closed += 1;
  }
  return closed;
}

function syncEmbeddedTabThrottling() {
  const nowMs = Date.now();
  const show = Boolean(
    mainWinVisible
    && mainWin
    && !mainWin.isDestroyed()
    && lastBounds.visible
    && lastBounds.width >= 40
    && lastBounds.height >= 40
  );
  for (const [tid, entry] of tabs.entries()) {
    const wc = getLiveWebContents(entry);
    if (!wc) continue;
    const isCurrent = show && tid === activeTabId;
    const keepHot = isCurrent || (nowMs - Number(entry.lastAgentTouchAt || 0) < 120000);
    const shouldThrottle = !keepHot;
    if (entry._lastThrottled !== shouldThrottle) {
      entry._lastThrottled = shouldThrottle;
      try { wc.setBackgroundThrottling(shouldThrottle); } catch {}
    }
  }
}

function emitMainWindowVisibility(visible) {
  mainWinVisible = Boolean(visible);
  syncEmbeddedTabThrottling();
  if (!mainWin || mainWin.isDestroyed() || !mainWin.webContents || mainWin.webContents.isDestroyed()) return;
  try {
    mainWin.webContents.send('veeco:window-visibility', { visible: mainWinVisible });
  } catch {}
}

function attachContextMenu(wc, entry = null) {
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
        tpl.push({
          label: '在新标签页打开链接',
          click: () => createEmbeddedTab(linkUrl, {
            activate: true,
            line: entry?.line || '',
            group_id: entry?.group_id || '',
            group_name: entry?.group_name || '',
            group_color: entry?.group_color || '',
          }),
        });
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
    if (action === 'embedded') {
      openLinkInEmbeddedBrowser(url);
    } else if (action === 'download') {
      try { wc.downloadURL(String(url)); } catch {}
    } else if (action === 'external') {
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
    if (action === 'embedded') {
      openLinkInEmbeddedBrowser(url);
    } else if (action === 'external') {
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
  const startHot = Boolean(opts.activate !== false || opts.agentTouch);
  const view = new WebContentsView({
    webPreferences: {
      session: sharedSession,
      sandbox: true,
      contextIsolation: true,
      nodeIntegration: false,
      spellcheck: true,
      backgroundThrottling: !startHot,
    },
  });
  const wc = view.webContents;
  if (cleanChromeUA) wc.setUserAgent(cleanChromeUA);

  const targetUrl = normalizeUrl(initialUrl);
  mainWin.contentView.addChildView(view);
  view.setVisible(false);
  const initBounds = resolveInitialEmbeddedBounds();
  try { view.setBounds(initBounds); } catch {}

  const gName = String(opts.group_name || '').trim();
  const resolvedLine = inferLineFromTab({ line: opts.line, group_name: gName });
  const createdAt = Date.now();
  const entry = {
    id,
    view,
    target_id: '',
    pendingUrl: targetUrl !== 'about:blank' ? targetUrl : '',
    line: resolvedLine,
    group_id: String(opts.group_id || (gName ? slugGroupId(gName) : '')),
    group_name: gName,
    group_color: String(opts.group_color || (gName ? 'blue' : '')),
    annCssKey: '',
    _lastVisible: false,
    _lastBoundsKey: `${initBounds.x},${initBounds.y},${initBounds.width},${initBounds.height}`,
    createdAt,
    lastActiveAt: createdAt,
    lastAgentTouchAt: opts.agentTouch ? createdAt : 0,
    _lastThrottled: !startHot,
  };
  tabs.set(id, entry);

  wc.setWindowOpenHandler(({ url, disposition }) => {
    if (isSafeEmbeddedBrowserUrl(url)) {
      createEmbeddedTab(url, {
        activate: disposition !== 'background-tab',
        line: entry.line,
        group_id: entry.group_id,
        group_name: entry.group_name,
        group_color: entry.group_color,
      });
    } else if (isSafeExternalUrl(url)) {
      shell.openExternal(String(url)).catch(() => {});
    }
    return { action: 'deny' };
  });

  attachContextMenu(wc, entry);
  wc.on('before-input-event', (event, input) => {
    handleCloseWindowShortcut(event, input, { source: 'embedded-browser', tabId: id });
  });

  const onUpdate = () => {
    if (!getLiveWebContents(entry)) return;
    emitBrowserState();
  };
  wc.on('did-start-loading', onUpdate);
  wc.on('page-title-updated', onUpdate);
  wc.on('did-fail-load', onUpdate);
  wc.once('destroyed', () => {
    handleTabDestroyed(id, entry);
  });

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
        const liveWc = getLiveWebContents(entry);
        if (liveWc) {
          const img = await liveWc.capturePage();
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
    const liveWc = getLiveWebContents(entry);
    if (!liveWc) return;
    entry.lastActiveAt = Date.now();
    const u = liveWc.getURL();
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
    entry.lastActiveAt = Date.now();
  }
  if (tabs.size > MAX_LIVE_EMBEDDED_TABS) {
    reclaimIdleEmbeddedTabs({ protectedTabIds: new Set([id]) });
  }
  applyVisibleBounds();
  emitBrowserState();
  return entry;
}

function ensureAtLeastOneTab() {
  pruneDeadTabs();
  if (tabs.size === 0) {
    createEmbeddedTab('about:blank', { activate: true });
  }
}

function isEmbeddedBrowserVisible() {
  return Boolean(lastBounds.visible && lastBounds.width >= 40 && lastBounds.height >= 40);
}

function isEmbeddedBrowserFocused() {
  for (const entry of tabs.values()) {
    const wc = getLiveWebContents(entry);
    if (!wc) continue;
    try {
      if (typeof wc.isFocused === 'function' && wc.isFocused()) return true;
    } catch {}
  }
  return false;
}

function destroyTab(idOrTarget, opts = {}) {
  const entry = findTabByAnyId(idOrTarget, { includeDestroyed: true });
  if (!entry) return { closed: false, wasLastTab: false };
  const tabId = entry.id;
  const wc = getLiveWebContents(entry);
  if (!wc) {
    handleTabDestroyed(tabId, entry);
    return { closed: true, wasLastTab: tabs.size === 0 };
  }
  pruneDeadTabs();
  if (tabs.size <= 1) {
    entry.pendingUrl = '';
    entry.line = '';
    entry.group_id = '';
    entry.group_name = '';
    entry.group_color = '';
    if (browserAnnotateActive) {
      setBrowserAnnotateMode(false).catch(() => {});
    }
    wc.loadURL('about:blank').catch(() => {});
    emitBrowserState();
    return { closed: true, wasLastTab: true };
  }
  const tabIdsBefore = Array.from(tabs.keys());
  tabs.delete(tabId);
  removeTabViewFromWindow(entry);
  try {
    wc.close();
  } catch {}
  if (activeTabId === tabId) {
    const prefNext = String(opts?.preferredNextTabId || '').trim();
    activeTabId = (prefNext && tabs.has(prefNext)) ? prefNext : pickNextActiveTabId(tabIdsBefore, tabId);
    if (browserAnnotateActive) {
      setBrowserAnnotateMode(false).catch(() => {});
    }
  }
  applyVisibleBounds();
  emitBrowserState();
  return { closed: true, wasLastTab: false };
}

function closeActiveEmbeddedTabOrPanel(preferredTabId = '') {
  pruneDeadTabs();
  const targetId = (preferredTabId && tabs.has(preferredTabId)) ? preferredTabId : activeTabId;
  if (!targetId || !tabs.has(targetId)) {
    lastBounds.visible = false;
    lastBounds.paneVisible = false;
    applyVisibleBounds();
    if (mainWin && !mainWin.isDestroyed() && mainWin.webContents && !mainWin.webContents.isDestroyed()) {
      try { mainWin.webContents.send('veeco:browser-close-panel', { reason: 'shortcut-empty' }); } catch {}
      try { mainWin.webContents.focus(); } catch {}
    }
    return;
  }
  const res = destroyTab(targetId);
  if (res.wasLastTab) {
    lastBounds.visible = false;
    lastBounds.paneVisible = false;
    applyVisibleBounds();
    if (mainWin && !mainWin.isDestroyed() && mainWin.webContents && !mainWin.webContents.isDestroyed()) {
      try { mainWin.webContents.send('veeco:browser-close-panel', { reason: 'shortcut-last-tab' }); } catch {}
      try { mainWin.webContents.focus(); } catch {}
    }
    return;
  }
  if (isEmbeddedBrowserVisible()) {
    const nextEntry = tabs.get(activeTabId);
    const nextWc = getLiveWebContents(nextEntry);
    if (nextWc) {
      try { nextWc.focus(); } catch {}
    }
  }
}

// Localhost-only Control Server so Python/Agent `group-open` spawns live 120Hz tabs inside Veeco!
function startControlServer() {
  return new Promise(resolve => {
    controlServer = http.createServer((req, res) => {
      const send = (code, obj) => {
        if (res.writableEnded) return;
        const raw = JSON.stringify(obj);
        if (!res.headersSent) {
          res.writeHead(code, { 'Content-Type': 'application/json; charset=utf-8' });
        }
        res.end(raw);
      };
      if (String(req.headers['x-veeco-control-token'] || '') !== CONTROL_TOKEN) {
        return send(401, { ok: false, error: 'unauthorized' });
      }
      const urlPath = (req.url || '/').split('?', 1)[0];
      if (req.method === 'GET' && urlPath === '/tabs') {
        try {
          return send(200, { ok: true, ...buildBrowserState() });
        } catch (err) {
          return send(500, { ok: false, error: err && err.message ? err.message : String(err) });
        }
      }
      let body = '';
      req.on('data', chunk => { body += chunk; if (body.length > 256 * 1024) req.destroy(); });
      req.on('end', async () => {
        let data = {};
        try { data = body ? JSON.parse(body) : {}; } catch { return send(400, { ok: false, error: 'bad json' }); }
        try {
          if (req.method === 'POST' && urlPath === '/tabs/open') {
            if (!mainWin || mainWin.isDestroyed()) return send(503, { ok: false, error: 'window closed' });
            pruneDeadTabs();
            const gName = String(data.group_name || data.agent || '').trim();
            const gId = String(data.group_id || (gName ? slugGroupId(gName) : ''));
            const gColor = String(data.color || data.group_color || (gName ? 'blue' : ''));
            const gLine = inferLineFromTab({ line: data.line, group_name: gName });
            const targetUrl = normalizeUrl(data.url || 'about:blank');
            // Optionally reuse blank tab in same group
            let entry = null;
            if (data.reuse_blank !== false && gId) {
              const reusable = findReusableBlankTab(tabs, activeTabId, { groupId: gId });
              const reusableWc = getLiveWebContents(reusable);
              if (reusable && reusableWc) {
                entry = reusable;
                entry.lastAgentTouchAt = Date.now();
                if (gLine) entry.line = gLine;
                if (targetUrl !== 'about:blank') {
                  entry.pendingUrl = targetUrl;
                  reusableWc.loadURL(targetUrl).catch(() => {});
                }
                if (data.activate) activeTabId = entry.id;
                applyVisibleBounds();
                emitBrowserState();
              }
            }
            if (!entry) {
              entry = createEmbeddedTab(targetUrl, {
                activate: Boolean(data.activate),
                line: gLine,
                group_id: gId,
                group_name: gName,
                group_color: gColor,
                agentTouch: true,
              });
            }
            if (!entry) return send(503, { ok: false, error: 'window closed' });
            const tid = await resolveTargetId(entry);
            emitBrowserState();
            return send(200, {
              ok: true,
              id: entry.id,
              target_id: tid,
              line: entry.line,
              group_id: entry.group_id,
              group_name: entry.group_name,
              group_color: entry.group_color,
              url: targetUrl,
            });
          }
          if (req.method === 'POST' && urlPath === '/tabs/activate') {
            const entry = findTabByAnyId(data.target_id || data.id);
            if (!entry) return send(404, { ok: false, error: 'tab not found' });
            const nowTouch = Date.now();
            entry.lastAgentTouchAt = nowTouch;
            entry.lastActiveAt = nowTouch;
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
            entry.lastAgentTouchAt = Date.now();
            syncEmbeddedTabThrottling();
            const gName = String(data.group_name || '').trim();
            entry.group_name = gName;
            entry.group_id = String(data.group_id || (gName ? slugGroupId(gName) : ''));
            entry.group_color = String(data.color || data.group_color || entry.group_color || 'blue');
            const gLine = inferLineFromTab({ line: data.line, group_name: gName });
            if (gLine) entry.line = gLine;
            emitBrowserState();
            return send(200, { ok: true, id: entry.id, group_id: entry.group_id, line: entry.line });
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
const NOTCH_STAGE_MAX_CONTENT_H = 480;

let cachedNotchGeo = null;
let notchContentHeight = 0;
let notchCollapsedWidthOverride = 0;
let notchInteractive = false;
let notchLastIslandRect = null;
let notchPointerWatchdog = null;
let notchCollapseResizeTimer = null;
let notchOffsetX = readNotchPrefs(NOTCH_PREFS_FILE).offsetX;
let notchDragging = false;
let notchDragStartCursorX = 0;
let notchDragStartOffsetX = 0;

let cachedSwiftNotchRunning = false;
let swiftNotchCheckedAt = 0;
let swiftNotchCheckInFlight = false;
const SWIFT_NOTCH_TTL_MS = 20000;
const SWIFT_NOTCH_BIN = path.join(REPO_ROOT, 'macos', 'build', 'Veeco.app', 'Contents', 'MacOS', 'Veeco');

function hasNativeSwiftNotchHost() {
  if (process.platform !== 'darwin') return false;
  if (!fs.existsSync(SWIFT_NOTCH_BIN)) {
    cachedSwiftNotchRunning = false;
    return false;
  }
  const nowMs = Date.now();
  if (!swiftNotchCheckInFlight && (nowMs - swiftNotchCheckedAt) >= SWIFT_NOTCH_TTL_MS) {
    swiftNotchCheckInFlight = true;
    execFile(
      'pgrep',
      ['-f', 'macos/build/Veeco\\.app/Contents/MacOS/Veeco'],
      { encoding: 'utf8', timeout: 800 },
      (err, stdout) => {
        swiftNotchCheckInFlight = false;
        swiftNotchCheckedAt = Date.now();
        cachedSwiftNotchRunning = !err && Boolean(String(stdout || '').trim());
      }
    );
  }
  return cachedSwiftNotchRunning;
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
  const maxContentHeight = Math.max(240, Math.min(NOTCH_STAGE_MAX_CONTENT_H, b.height - NOTCH_STAGE_PAD_BOTTOM - 24));
  const stageWidth = Math.min(b.width, expandedWidth + NOTCH_STAGE_PAD_X * 2);
  const stageHeight = Math.min(b.height, maxContentHeight + NOTCH_STAGE_PAD_BOTTOM);
  notchOffsetX = clampNotchOffsetX({
    offsetX: notchOffsetX,
    centerScreenX,
    stageWidth,
    boundsX: b.x,
    boundsWidth: b.width,
  });
  const stageX = computeStageX({
    centerScreenX,
    offsetX: notchOffsetX,
    stageWidth,
    boundsX: b.x,
    boundsWidth: b.width,
  });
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
    maxContentHeight,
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
      maxContentHeight: geo.maxContentHeight,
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
  if (notchDragging && !next) return;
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
          if (notchDragging) return;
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

function startNotchDrag(initialDeltaX = 0) {
  if (!notchWin || notchWin.isDestroyed()) return;
  try {
    const delta = Number.isFinite(Number(initialDeltaX)) ? Math.round(Number(initialDeltaX)) : 0;
    notchDragging = true;
    notchDragStartCursorX = screen.getCursorScreenPoint().x - delta;
    notchDragStartOffsetX = notchOffsetX;
    stopNotchPointerWatchdog();
    notchInteractive = true;
    if (USE_FIXED_NOTCH_STAGE) {
      notchWin.setIgnoreMouseEvents(false);
    }
  } catch {}
}

function moveNotchDrag() {
  if (!notchDragging || !notchWin || notchWin.isDestroyed()) return;
  try {
    const geo = computeNotchGeometry(false);
    const curX = screen.getCursorScreenPoint().x;
    const nextOffset = clampNotchOffsetX({
      offsetX: notchDragStartOffsetX + (curX - notchDragStartCursorX),
      centerScreenX: geo.centerScreenX,
      stageWidth: geo.stageWidth,
      boundsX: geo.bounds.x,
      boundsWidth: geo.bounds.width,
    });
    if (nextOffset === notchOffsetX) return;
    notchOffsetX = nextOffset;
    const stageX = computeStageX({
      centerScreenX: geo.centerScreenX,
      offsetX: notchOffsetX,
      stageWidth: geo.stageWidth,
      boundsX: geo.bounds.x,
      boundsWidth: geo.bounds.width,
    });
    geo.stageX = stageX;
    if (USE_FIXED_NOTCH_STAGE) {
      notchWin.setBounds({ x: stageX, y: geo.stageY, width: geo.stageWidth, height: geo.stageHeight }, false);
    } else {
      applyNotchBoundsNow(notchExpanded, false);
    }
  } catch {}
}

function endNotchDrag() {
  if (!notchDragging) return;
  notchDragging = false;
  writeNotchPrefs(NOTCH_PREFS_FILE, { offsetX: notchOffsetX });
  refreshTrayMenu();
  if (USE_FIXED_NOTCH_STAGE && notchWin && !notchWin.isDestroyed()) {
    if (isCursorInsideNotchIsland()) {
      notchInteractive = false;
      setNotchInteractive(true);
    } else {
      setNotchInteractive(false);
      try { notchWin.webContents.send('veeco:notch-pointer-leave'); } catch {}
    }
  }
}

function resetNotchPosition() {
  notchDragging = false;
  notchOffsetX = 0;
  writeNotchPrefs(NOTCH_PREFS_FILE, { offsetX: 0 });
  computeNotchGeometry(true);
  positionNotchWindow(notchExpanded, true);
  refreshTrayMenu();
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
  const maxWinH = (geo.maxContentHeight || NOTCH_STAGE_MAX_CONTENT_H) + padBottom;
  const h = expanded ? Math.min(maxWinH, Math.max(geo.barHeight + 92, rawExpH + padBottom)) : geo.barHeight;
  const minX = b.x;
  const maxX = b.x + b.width - w;
  const x = Math.max(minX, Math.min(maxX, Math.round(geo.centerScreenX + notchOffsetX - w / 2)));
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
    lastNotchPayloadSig = '';
    sendNotchGeometry();
    positionNotchWindow(notchExpanded, true);
    if (lastNotchData) {
      sendNotchDataToWindow(lastNotchData, { force: true });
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
    notchDragging = false;
    notchLastIslandRect = null;
    notchCollapsedWidthOverride = 0;
    notchWin = null;
  });
}

function ensureNotchWindowReady() {
  if (isQuitting) return false;
  const yieldToSwift = hasNativeSwiftNotchHost();
  if (!notchEnabled || yieldToSwift) {
    notchDragging = false;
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
    if (!notchDragging) {
      positionNotchWindow(notchExpanded, true);
    }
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
    notchDragging = false;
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
      if (res?.notch) {
        lastNotchData = res.notch;
        sendNotchDataToWindow(res.notch, { force: true });
      }
    } catch {}
  }
  if (notifyMain) emitNotchConfigToMain();
  return { ok: true, enabled: notchEnabled, auto_expand: notchAutoExpand };
}

function isMainWindowFocused() {
  return Boolean(mainWin && !mainWin.isDestroyed() && mainWin.isVisible() && !mainWin.isMinimized() && mainWin.isFocused());
}

function sendNotchDataToWindow(raw, { force = false } = {}) {
  if (!raw || typeof raw !== 'object') return;
  if (!notchWin || notchWin.isDestroyed() || !notchEnabled || hasNativeSwiftNotchHost()) return;
  const payload = {
    ...raw,
    suppress_auto_expand: isMainWindowFocused(),
  };
  const nextSig = JSON.stringify(payload);
  if (!force && nextSig === lastNotchPayloadSig) return;
  lastNotchPayloadSig = nextSig;
  try {
    notchWin.webContents.send('veeco:notch-data', payload);
  } catch {}
}

function isMainWindowActivelyViewing(kind, id) {
  if (!isMainWindowFocused()) return false;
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

function scheduleNextNotchPoll(delayMs = 2500) {
  if (notchPollTimer) {
    clearTimeout(notchPollTimer);
    notchPollTimer = null;
  }
  if (isQuitting || isPowerPaused) return;
  notchPollTimer = setTimeout(() => {
    notchPollTimer = null;
    pollNotchStatusOnce();
  }, Math.max(1000, Number(delayMs || 2500)));
}

async function pollNotchStatusOnce() {
  if (isQuitting || isPowerPaused) return;
  let nextDelay = 8000;
  try {
    let data = await httpGetJson(`${VEECO_BASE}/api/notch/status`, 1800);
    const yieldToSwift = hasNativeSwiftNotchHost();
    if (yieldToSwift) {
      if (notchWin && !notchWin.isDestroyed() && notchWin.isVisible()) notchWin.hide();
      scheduleNextNotchPoll(8000);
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
      const isBusy = Boolean(
        notchExpanded
        || Number(data.running_count || 0) > 0
        || Number(data.attention_count || 0) > 0
        || Number(data.review_count || 0) > 0
      );
      nextDelay = notchEnabled ? (isBusy ? 2500 : 8000) : 15000;
    }
    if (notchEnabled) {
      ensureNotchWindowReady();
    }
    if (notchWin && !notchWin.isDestroyed() && notchEnabled) {
      if (!notchWin.isVisible()) notchWin.showInactive();
      sendNotchDataToWindow(data || {});
    }
  } catch {
    nextDelay = 5000;
  }
  scheduleNextNotchPoll(nextDelay);
}

function startNotchPolling() {
  if (notchPollTimer) {
    clearTimeout(notchPollTimer);
    notchPollTimer = null;
  }
  pollNotchStatusOnce();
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

function triggerNewSessionInRenderer() {
  if (mainWin && !mainWin.isDestroyed() && mainWin.isVisible() && !mainWin.isMinimized()) {
    try { mainWin.webContents.focus(); } catch {}
    mainWin.webContents.send('veeco:new-session', { source: 'menu' });
    return;
  }
  showMainWindow();
  setTimeout(() => {
    if (mainWin && !mainWin.isDestroyed()) {
      try { mainWin.webContents.focus(); } catch {}
      mainWin.webContents.send('veeco:new-session', { source: 'menu' });
    }
  }, 120);
}

function isMainWindowSimpleFullScreen() {
  if (process.platform !== 'darwin' || !mainWin || mainWin.isDestroyed()) return false;
  try {
    return typeof mainWin.isSimpleFullScreen === 'function' && Boolean(mainWin.isSimpleFullScreen());
  } catch {
    return false;
  }
}

function isMainWindowNativeFullScreen() {
  if (!mainWin || mainWin.isDestroyed()) return false;
  try {
    return Boolean(mainWin.isFullScreen());
  } catch {
    return false;
  }
}

function isMainWindowFullScreen() {
  return isMainWindowSimpleFullScreen() || isMainWindowNativeFullScreen();
}

function getActiveFullScreenMode() {
  if (isMainWindowSimpleFullScreen()) return 'simple';
  if (isMainWindowNativeFullScreen()) return 'native';
  return '';
}

function emitFullscreenState() {
  if (mainWin && !mainWin.isDestroyed() && mainWin.webContents && !mainWin.webContents.isDestroyed()) {
    try {
      mainWin.webContents.send('veeco:fullscreen', {
        active: isMainWindowFullScreen(),
        mode: getActiveFullScreenMode(),
      });
    } catch {}
  }
  if (process.platform === 'darwin') {
    setupApplicationMenu();
  }
}

/**
 * Load optional macOS native addon that clamps _NSFullScreenMouseDetectionWindow to the top edge
 * so hovering the upper half of #appTitlebar does not prematurely drop down NSToolbarFullScreenWindow.
 */
function loadMacFullscreenEdgeAddon() {
  if (process.platform !== 'darwin') return null;
  if (macFullscreenEdgeLoadAttempted) return macFullscreenEdgeAddon;
  macFullscreenEdgeLoadAttempted = true;
  const candidates = [
    resolveNativeFullscreenEdgeAddonPath(__dirname),
    path.join(REPO_ROOT, 'desktop', 'electron', 'native', 'macos_fullscreen_edge.node'),
  ].filter(Boolean);
  for (const cand of candidates) {
    try {
      if (!fs.existsSync(cand)) continue;
      const loaded = require(cand);
      if (loaded && typeof loaded.install === 'function') {
        macFullscreenEdgeAddon = loaded;
        return macFullscreenEdgeAddon;
      }
    } catch (err) {
      console.warn('[veeco-electron] macos_fullscreen_edge load failed:', err && err.message ? err.message : err);
    }
  }
  return null;
}

function installMacFullscreenEdgeClamp() {
  const addon = loadMacFullscreenEdgeAddon();
  if (!addon) return null;
  try {
    const res = addon.install({ edgeHeight: MAC_FULLSCREEN_REVEAL_EDGE_PX });
    console.log('[veeco-electron] macos_fullscreen_edge:', JSON.stringify(res));
    return res;
  } catch (err) {
    console.warn('[veeco-electron] macos_fullscreen_edge install failed:', err && err.message ? err.message : err);
    return null;
  }
}

function refreshMacFullscreenEdgeClamp() {
  const addon = loadMacFullscreenEdgeAddon();
  if (!addon || typeof addon.refresh !== 'function') return null;
  try {
    return addon.refresh({ edgeHeight: MAC_FULLSCREEN_REVEAL_EDGE_PX });
  } catch {
    return null;
  }
}

/**
 * Apply macOS window chrome visibility and positioning (traffic lights + sheet offset).
 */
function applyMacWindowChrome(win, plan) {
  if (process.platform !== 'darwin' || !win || win.isDestroyed() || !plan) return;
  if (plan.shouldApply === false) return;
  if (typeof plan.visible === 'boolean' && typeof win.setWindowButtonVisibility === 'function') {
    try { win.setWindowButtonVisibility(plan.visible); } catch {}
  }
  if (typeof plan.sheetOffset === 'number' && typeof win.setSheetOffset === 'function') {
    try { win.setSheetOffset(plan.sheetOffset); } catch {}
  }
  if (plan.trafficLightPosition && typeof win.setWindowButtonPosition === 'function') {
    try { win.setWindowButtonPosition({ ...plan.trafficLightPosition }); } catch {}
  }
}

function syncMainWindowMacChrome(win = mainWin) {
  if (process.platform !== 'darwin' || !win || win.isDestroyed()) return;
  const plan = planMacWindowChromeSync({
    platform: process.platform,
    fullscreenMode,
    isSimpleFullScreen: isMainWindowSimpleFullScreen(),
    isNativeFullScreen: isMainWindowNativeFullScreen(),
  });
  applyMacWindowChrome(win, plan);
}

function applyMainSimpleFullScreen(active) {
  if (process.platform !== 'darwin' || !mainWin || mainWin.isDestroyed()) return;
  if (active) {
    try { mainWin.setWindowButtonVisibility(false); } catch {}
    try { mainWin.setMovable(false); } catch {}
    try { mainWin.setSimpleFullScreen(true); } catch {}
  } else {
    try { mainWin.setSimpleFullScreen(false); } catch {}
    try { mainWin.setMovable(true); } catch {}
    syncMainWindowMacChrome(mainWin);
  }
  emitFullscreenState();
  applyVisibleBounds();
  setTimeout(() => {
    if (mainWin && !mainWin.isDestroyed()) {
      if (!active) syncMainWindowMacChrome(mainWin);
      applyVisibleBounds();
    }
  }, 80);
}

function toggleMainFullScreen() {
  if (!mainWin || mainWin.isDestroyed()) return;
  const plan = planFullscreenToggle({
    platform: process.platform,
    mode: fullscreenMode,
    isSimpleFullScreen: isMainWindowSimpleFullScreen(),
    isNativeFullScreen: isMainWindowNativeFullScreen(),
  });
  if (plan.action === 'enter-simple') {
    applyMainSimpleFullScreen(true);
  } else if (plan.action === 'exit-simple') {
    applyMainSimpleFullScreen(false);
  } else if (plan.action === 'enter-native') {
    if (process.platform === 'darwin' && typeof mainWin.setFullScreenable === 'function') {
      try { mainWin.setFullScreenable(true); } catch {}
    }
    try { mainWin.setFullScreen(true); } catch {}
  } else if (plan.action === 'exit-native') {
    try { mainWin.setFullScreen(false); } catch {}
  }
}

function setFullscreenModePreference(nextMode) {
  const plan = planFullscreenModeSwitch({
    platform: process.platform,
    nextMode,
    isSimpleFullScreen: isMainWindowSimpleFullScreen(),
    isNativeFullScreen: isMainWindowNativeFullScreen(),
  });
  fullscreenMode = plan.targetMode;
  writeFullscreenPrefs(WINDOW_PREFS_FILE, { fullscreenMode });
  if (mainWin && !mainWin.isDestroyed()) {
    if (plan.exitSimple) {
      applyMainSimpleFullScreen(false);
    }
    if (plan.exitNative) {
      pendingFullScreenableAfterLeave = plan.setFullScreenable;
      try { mainWin.setFullScreen(false); } catch {}
    } else if (process.platform === 'darwin' && typeof mainWin.setFullScreenable === 'function') {
      try { mainWin.setFullScreenable(plan.setFullScreenable); } catch {}
    }
  }
  if (process.platform === 'darwin') {
    setupApplicationMenu();
  }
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
      label: '文件',
      submenu: [
        {
          label: '新建会话',
          accelerator: 'CommandOrControl+N',
          click: () => triggerNewSessionInRenderer(),
        },
      ],
    },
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
        ...(isMac
          ? [
              {
                label: isMainWindowFullScreen() ? '退出全屏' : '进入全屏',
                accelerator: 'Control+Command+F',
                click: () => toggleMainFullScreen(),
              },
              {
                label: '使用无框全屏（不切换独立桌面空间）',
                type: 'checkbox',
                checked: fullscreenMode === 'simple',
                click: item => setFullscreenModePreference(item.checked ? 'simple' : 'native'),
              },
            ]
          : [{ label: '切换全屏', role: 'togglefullscreen' }]),
      ],
    },
    {
      label: '窗口',
      submenu: [
        { label: '最小化', role: 'minimize' },
        { label: '缩放', role: 'zoom' },
        {
          label: '关闭面板 / 标签页',
          accelerator: 'CommandOrControl+W',
          click: () => handleMenuCloseCommand(),
        },
        {
          label: '关闭窗口',
          accelerator: 'CommandOrControl+Shift+W',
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
  const action = planHideWindowFullscreen({
    platform: process.platform,
    isSimpleFullScreen: isMainWindowSimpleFullScreen(),
    isNativeFullScreen: isMainWindowNativeFullScreen(),
  });
  if (action === 'exit-simple-then-hide') {
    hideAfterExitFullScreen = false;
    applyMainSimpleFullScreen(false);
    mainWin.hide();
    return;
  }
  if (action === 'exit-native-then-hide') {
    hideAfterExitFullScreen = true;
    mainWin.setFullScreen(false);
    return;
  }
  if (action === 'hide-now') {
    hideAfterExitFullScreen = false;
    mainWin.hide();
    return;
  }
  mainWin.close();
}

let closeSurfaceReqSeq = 0;
const pendingCloseSurfaceReqs = new Map();

function isMainRendererCloseCapable() {
  return Boolean(mainWin && !mainWin.isDestroyed() && mainWin.webContents && !mainWin.webContents.isDestroyed());
}

function settleCloseSurfaceRequest(reqId, handled = false) {
  const key = String(reqId || '');
  const entry = pendingCloseSurfaceReqs.get(key);
  if (!entry) return;
  pendingCloseSurfaceReqs.delete(key);
  clearTimeout(entry.timer);
  if (!handled && entry.allowHide) {
    hideMainWindow();
  }
}

function requestRendererCloseSurface({ source = 'shortcut', allowHide = true } = {}) {
  if (!isMainRendererCloseCapable()) {
    if (allowHide) hideMainWindow();
    return;
  }
  const reqId = `close-${++closeSurfaceReqSeq}-${Date.now()}`;
  const timer = setTimeout(() => {
    settleCloseSurfaceRequest(reqId, false);
  }, 300);
  pendingCloseSurfaceReqs.set(reqId, { timer, allowHide: Boolean(allowHide) });
  try {
    mainWin.webContents.send('veeco:close-surface', { reqId, source });
  } catch {
    settleCloseSurfaceRequest(reqId, false);
  }
}

function executeCloseAction(action, opts = {}) {
  const preferredTabId = typeof opts === 'string' ? opts : String(opts?.tabId || '');
  const source = typeof opts === 'object' ? String(opts?.source || 'shortcut') : 'shortcut';
  const allowHide = typeof opts === 'object' && opts?.allowHide !== undefined ? Boolean(opts.allowHide) : true;
  if (action === 'ignore') return true;
  if (action === 'close-embedded-tab') {
    closeActiveEmbeddedTabOrPanel(preferredTabId);
    return true;
  }
  if (action === 'close-renderer-surface') {
    requestRendererCloseSurface({ source, allowHide });
    return true;
  }
  if (action === 'close-renderer-browser-tab') {
    if (isMainRendererCloseCapable()) {
      try { mainWin.webContents.send('veeco:browser-close-tab', { source: 'shortcut' }); } catch {}
      return true;
    }
  }
  if (action === 'hide-window') {
    if (allowHide) hideMainWindow();
    return true;
  }
  return false;
}

function handleMenuCloseCommand() {
  const focusedWin = BrowserWindow.getFocusedWindow();
  if (focusedWin && mainWin && !mainWin.isDestroyed() && focusedWin !== mainWin && !focusedWin.isDestroyed()) {
    focusedWin.close();
    return;
  }
  const action = resolveMenuCloseAction({
    browserVisible: isEmbeddedBrowserVisible(),
    browserPaneVisible: Boolean(lastBounds.paneVisible),
    embeddedFocused: isEmbeddedBrowserFocused(),
    rendererCloseCapable: isMainRendererCloseCapable(),
  });
  executeCloseAction(action, { source: 'menu', allowHide: true });
}

function handleCloseWindowShortcut(event, input, opts = {}) {
  const action = resolveCloseShortcutAction({
    input,
    platform: process.platform,
    source: opts.source || 'main',
    browserVisible: isEmbeddedBrowserVisible(),
    browserPaneVisible: Boolean(lastBounds.paneVisible),
    rendererCloseCapable: isMainRendererCloseCapable(),
  });
  if (action === 'none') return false;
  event.preventDefault();
  executeCloseAction(action, {
    tabId: opts.tabId || '',
    source: opts.source || 'shortcut',
    allowHide: !Boolean(input && input.isAutoRepeat),
  });
  return true;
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
  syncMainWindowMacChrome(mainWin);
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
    {
      label: '重置灵宠位置',
      enabled: notchEnabled && notchOffsetX !== 0,
      click: () => resetNotchPosition(),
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
  ipcMain.on('veeco:notch-drag-start', (_ev, initialDeltaX) => startNotchDrag(initialDeltaX));
  ipcMain.on('veeco:notch-drag-move', () => moveNotchDrag());
  ipcMain.on('veeco:notch-drag-end', () => endNotchDrag());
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

  ipcMain.on('veeco:close-surface-result', (_ev, payload = {}) => {
    settleCloseSurfaceRequest(payload?.reqId, Boolean(payload?.handled));
  });

  ipcMain.on('veeco:browser-sync', (_ev, params = {}) => {
    const visible = Boolean(params.visible);
    lastBounds = {
      visible,
      paneVisible: params.paneVisible !== undefined ? Boolean(params.paneVisible) : visible,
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
        const visible = Boolean(params.visible);
        lastBounds = {
          visible,
          paneVisible: params.paneVisible !== undefined ? Boolean(params.paneVisible) : visible,
          x: Number(params.x || 0),
          y: Number(params.y || 0),
          width: Number(params.width || 0),
          height: Number(params.height || 0),
        };
        pruneDeadTabs();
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
        let entry = tabs.get(tid);
        let wc = getLiveWebContents(entry);
        if (!wc) {
          ensureAtLeastOneTab();
          entry = tabs.get(activeTabId);
          wc = getLiveWebContents(entry);
        }
        const url = normalizeUrl(params.url);
        const reqLine = String(params.line || '').trim();
        if (entry && wc) {
          activeTabId = entry.id;
          if (reqLine && !entry.line && !entry.group_id && !entry.group_name) {
            entry.line = reqLine;
          }
          entry.pendingUrl = url !== 'about:blank' ? url : '';
          wc.loadURL(url).catch(() => {});
        }
        applyVisibleBounds();
        return buildBrowserState();
      }
      case 'browserNewTab': {
        pruneDeadTabs();
        const targetUrl = normalizeUrl(params.url || 'about:blank');
        const reqLine = inferLineFromTab({ line: params.line, group_name: params.group_name });
        if (params.reuseBlank && targetUrl !== 'about:blank') {
          const blankEntry = findReusableBlankTab(tabs, activeTabId, { line: reqLine });
          const blankWc = getLiveWebContents(blankEntry);
          if (blankEntry && blankWc) {
            activeTabId = blankEntry.id;
            if (reqLine && !blankEntry.line) blankEntry.line = reqLine;
            blankEntry.pendingUrl = targetUrl;
            blankWc.loadURL(targetUrl).catch(() => {});
            applyVisibleBounds();
            emitBrowserState();
            return buildBrowserState();
          }
        }
        createEmbeddedTab(params.url || 'about:blank', {
          activate: params.activate !== false,
          line: reqLine,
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
          entry.lastActiveAt = Date.now();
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
        if (params.active) annotationLocale = params.locale === 'en' ? 'en' : 'zh-CN';
        const active = await setBrowserAnnotateMode(Boolean(params.active));
        return { ok: true, active };
      }
      case 'browserAnnotateState': {
        return { ok: true, active: browserAnnotateActive };
      }
      case 'browserCloseTab': {
        destroyTab(String(params.tabId || ''), {
          preferredNextTabId: String(params.preferredNextTabId || ''),
        });
        return buildBrowserState();
      }
      case 'browserNav': {
        pruneDeadTabs();
        const entry = tabs.get(activeTabId);
        const wc = getLiveWebContents(entry);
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
                mainWin.webContents.send('veeco:navigate-task', {
                  taskId: String(params.taskId), peerId: String(params.peerId || ''),
                  kind: String(params.kind || 'task'), revision: String(params.revision || ''),
                });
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
          if (isMainWindowFullScreen()) return { ok: true, skipped: 'fullscreen' };
          if (mainWin.isMaximized()) mainWin.unmaximize();
          else mainWin.maximize();
        }
        return { ok: true };
      }
      case 'toggleFullScreen': {
        toggleMainFullScreen();
        return {
          ok: true,
          fullScreen: isMainWindowFullScreen(),
          mode: getActiveFullScreenMode(),
        };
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

let openingMainWindow = null;
function createMainWindow() {
  if (!openingMainWindow) {
    openingMainWindow = openMainWindow().finally(() => { openingMainWindow = null; });
  }
  return openingMainWindow;
}

async function openMainWindow() {
  if (!await ensureBackendServer() && app.isPackaged) return false;

  sharedSession = session.fromPartition('persist:veeco-shared');
  const rawUA = sharedSession.getUserAgent() || '';
  cleanChromeUA = rawUA
    .replace(/\s*Electron\/[^\s]+/g, '')
    .replace(/\s*Veeco\/[^\s]+/g, '')
    .replace(/\s*veeco-desktop\/[^\s]+/g, '')
    .trim();
  if (cleanChromeUA) sharedSession.setUserAgent(cleanChromeUA);

  const appIcon = loadAppIcon();
  const winFsCfg = resolveWindowFullscreenConfig(process.platform, fullscreenMode);
  mainWin = new BrowserWindow({
    width: 1460,
    height: 920,
    minWidth: 960,
    minHeight: 620,
    show: false,
    backgroundColor: '#181818',
    title: APP_NAME,
    ...(appIcon && !appIcon.isEmpty() ? { icon: appIcon } : {}),
    titleBarStyle: winFsCfg.titleBarStyle,
    ...(winFsCfg.titleBarOverlay ? { titleBarOverlay: true } : {}),
    ...(!winFsCfg.titleBarOverlay && winFsCfg.trafficLightPosition
      ? { trafficLightPosition: { ...winFsCfg.trafficLightPosition } }
      : {}),
    fullscreenable: winFsCfg.fullscreenable,
    autoHideMenuBar: process.platform !== 'darwin',
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
    },
  });

  // Ensure macOS traffic-light visibility, positioning, and sheet offset are calibrated before show.
  syncMainWindowMacChrome(mainWin);
  installMacFullscreenEdgeClamp();

  let revealedMainWin = false;
  let revealFallbackTimer = null;
  const revealMainWin = () => {
    if (revealedMainWin) return;
    revealedMainWin = true;
    if (revealFallbackTimer) {
      clearTimeout(revealFallbackTimer);
      revealFallbackTimer = null;
    }
    if (isQuitting || !mainWin || mainWin.isDestroyed()) return;
    syncMainWindowMacChrome(mainWin);
    if (!mainWin.isVisible()) mainWin.show();
  };
  mainWin.once('ready-to-show', revealMainWin);
  revealFallbackTimer = setTimeout(revealMainWin, 1200);

  attachMainWindowLinkHandlers(mainWin);

  mainWin.on('enter-full-screen', () => {
    emitFullscreenState();
    applyVisibleBounds();
    refreshMacFullscreenEdgeClamp();
    setTimeout(() => {
      if (mainWin && !mainWin.isDestroyed()) {
        applyVisibleBounds();
        refreshMacFullscreenEdgeClamp();
      }
    }, 120);
    setTimeout(() => {
      if (mainWin && !mainWin.isDestroyed() && isMainWindowNativeFullScreen()) {
        refreshMacFullscreenEdgeClamp();
      }
    }, 450);
  });
  mainWin.on('leave-full-screen', () => {
    if (pendingFullScreenableAfterLeave !== null) {
      const nextFullScreenable = Boolean(pendingFullScreenableAfterLeave);
      pendingFullScreenableAfterLeave = null;
      if (process.platform === 'darwin' && mainWin && !mainWin.isDestroyed() && typeof mainWin.setFullScreenable === 'function') {
        try { mainWin.setFullScreenable(nextFullScreenable); } catch {}
      }
    }
    syncMainWindowMacChrome(mainWin);
    emitFullscreenState();
    applyVisibleBounds();
    setTimeout(() => {
      if (mainWin && !mainWin.isDestroyed()) {
        syncMainWindowMacChrome(mainWin);
        applyVisibleBounds();
        refreshMacFullscreenEdgeClamp();
      }
    }, 120);
    if (hideAfterExitFullScreen) {
      hideAfterExitFullScreen = false;
      if (mainWin && !mainWin.isDestroyed()) {
        mainWin.hide();
      }
    }
  });
  mainWin.on('resize', () => applyVisibleBounds());
  mainWin.on('hide', () => emitMainWindowVisibility(false));
  mainWin.on('minimize', () => emitMainWindowVisibility(false));
  mainWin.on('show', () => {
    syncMainWindowMacChrome(mainWin);
    setTimeout(() => {
      if (mainWin && !mainWin.isDestroyed() && mainWin.isVisible()) syncMainWindowMacChrome(mainWin);
    }, 60);
    emitMainWindowVisibility(true);
  });
  mainWin.on('restore', () => {
    syncMainWindowMacChrome(mainWin);
    setTimeout(() => {
      if (mainWin && !mainWin.isDestroyed() && mainWin.isVisible()) syncMainWindowMacChrome(mainWin);
    }, 60);
    emitMainWindowVisibility(true);
  });
  mainWin.on('focus', () => {
    if (lastNotchData) sendNotchDataToWindow(lastNotchData);
  });
  mainWin.on('blur', () => {
    if (lastNotchData) sendNotchDataToWindow(lastNotchData);
  });
  mainWinVisible = Boolean(mainWin.isVisible());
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
    emitFullscreenState();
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
    if (revealFallbackTimer) {
      clearTimeout(revealFallbackTimer);
      revealFallbackTimer = null;
    }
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
        if (!await ensureBackendServer().catch(() => false) && app.isPackaged) return;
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
    if (isMainWindowNativeFullScreen()) {
      refreshMacFullscreenEdgeClamp();
    }
  };
  screen.on('display-metrics-changed', refreshNotchLayout);
  screen.on('display-added', refreshNotchLayout);
  screen.on('display-removed', refreshNotchLayout);
  const emitNotchPower = paused => {
    isPowerPaused = Boolean(paused);
    if (notchWin && !notchWin.isDestroyed()) {
      try { notchWin.webContents.send('veeco:notch-power', { paused: isPowerPaused }); } catch {}
    }
    if (isPowerPaused) {
      if (notchPollTimer) {
        clearTimeout(notchPollTimer);
        notchPollTimer = null;
      }
    } else {
      refreshNotchLayout();
      startNotchPolling();
    }
  };
  if (powerMonitor && typeof powerMonitor.on === 'function') {
    powerMonitor.on('suspend', () => emitNotchPower(true));
    powerMonitor.on('lock-screen', () => emitNotchPower(true));
    powerMonitor.on('resume', () => emitNotchPower(false));
    powerMonitor.on('unlock-screen', () => emitNotchPower(false));
  }

  app.on('activate', async () => {
    showMainWindow();
    ensureNotchWindowReady();
  });

  try {
    if (await createMainWindow() === false) return;
  } catch (err) {
    dialog.showErrorBox(APP_NAME, err.message);
    app.quit();
    return;
  }
  ensureNotchWindowReady();
  startNotchPolling();
  startDesktopUpdateMonitor();
  if (tabThrottleSweepTimer) clearInterval(tabThrottleSweepTimer);
  tabThrottleSweepTimer = setInterval(() => {
    if (tabs.size > 0) {
      reclaimIdleEmbeddedTabs();
      syncEmbeddedTabThrottling();
    }
  }, 30000);
});

app.on('before-quit', () => {
  isQuitting = true;
  if (isMainWindowSimpleFullScreen()) {
    try { mainWin.setSimpleFullScreen(false); } catch {}
    try { mainWin.setMovable(true); } catch {}
    try { mainWin.setWindowButtonVisibility(true); } catch {}
  }
  if (mainLoadRetryTimer) {
    clearTimeout(mainLoadRetryTimer);
    mainLoadRetryTimer = null;
  }
  if (notchPollTimer) clearTimeout(notchPollTimer);
  if (tabThrottleSweepTimer) {
    clearInterval(tabThrottleSweepTimer);
    tabThrottleSweepTimer = null;
  }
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
