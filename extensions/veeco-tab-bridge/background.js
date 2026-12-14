'use strict';

const DEFAULT_BASE = 'http://127.0.0.1:8765';
const CHROME_COLORS = new Set(['grey', 'blue', 'red', 'yellow', 'green', 'pink', 'purple', 'cyan', 'orange']);
const COLOR_MAP = {
  blue: 'blue',
  green: 'green',
  amber: 'yellow',
  yellow: 'yellow',
  purple: 'purple',
  rose: 'pink',
  pink: 'pink',
  cyan: 'cyan',
  slate: 'grey',
  grey: 'grey',
  orange: 'orange',
  red: 'red',
};

let ws = null;
let wsConnected = false;
let reconnectTimer = null;
let syncTimer = null;
let clientId = '';
let pairToken = '';
let baseUrl = DEFAULT_BASE;
// Map<number, { title: string, color: string, line: string, agent: string }>
let managedGroups = {};

function mapChromeColor(c) {
  const k = String(c || '').trim().toLowerCase();
  return COLOR_MAP[k] || (CHROME_COLORS.has(k) ? k : 'yellow');
}

async function loadConfig() {
  const st = await chrome.storage.local.get(['veecoBase', 'veecoToken', 'veecoClientId', 'veecoManagedGroups']);
  baseUrl = (st.veecoBase || DEFAULT_BASE).replace(/\/+$/, '');
  pairToken = st.veecoToken || '';
  clientId = st.veecoClientId || ('ext_' + Math.random().toString(36).slice(2, 10));
  managedGroups = (st.veecoManagedGroups && typeof st.veecoManagedGroups === 'object') ? st.veecoManagedGroups : {};
  if (!st.veecoClientId) {
    await chrome.storage.local.set({ veecoClientId: clientId });
  }
}

async function saveManagedGroups() {
  await chrome.storage.local.set({ veecoManagedGroups: managedGroups });
}

function detectBrowserName() {
  const ua = (typeof navigator !== 'undefined' && navigator.userAgent) || '';
  if (ua.includes('Edg/')) return 'Edge';
  if (ua.includes('Brave')) return 'Brave';
  if (ua.includes('Arc/')) return 'Arc';
  return 'Chrome';
}

async function ensurePairToken() {
  if (pairToken) return pairToken;
  const res = await fetch(`${baseUrl}/api/browser/ext/pair`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ client_id: clientId, browser: detectBrowserName() }),
  });
  if (!res.ok) throw new Error('pair HTTP ' + res.status);
  const data = await res.json();
  if (!data || !data.token) throw new Error('missing pair token');
  pairToken = String(data.token);
  await chrome.storage.local.set({ veecoToken: pairToken });
  return pairToken;
}

async function pruneManagedGroups() {
  let existingGroups = [];
  try {
    existingGroups = await chrome.tabGroups.query({});
  } catch {
    existingGroups = [];
  }
  const liveIds = new Set(existingGroups.map(g => String(g.id)));
  let changed = false;
  for (const gid of Object.keys(managedGroups)) {
    if (!liveIds.has(String(gid))) {
      delete managedGroups[gid];
      changed = true;
    }
  }
  for (const g of existingGroups) {
    const title = String(g.title || '');
    if (title.startsWith('Veeco') && !managedGroups[String(g.id)]) {
      managedGroups[String(g.id)] = {
        title,
        color: g.color || 'yellow',
        line: 'personal',
        agent: '',
      };
      changed = true;
    }
  }
  if (changed) await saveManagedGroups();
  return existingGroups;
}

async function buildManagedState() {
  const existingGroups = await pruneManagedGroups();
  const groupById = new Map(existingGroups.map(g => [String(g.id), g]));
  const managedIdSet = new Set(Object.keys(managedGroups));
  const allTabs = await chrome.tabs.query({});
  const managedTabs = [];
  for (const tb of allTabs) {
    if (tb.groupId == null || tb.groupId < 0) continue;
    const gidStr = String(tb.groupId);
    if (!managedIdSet.has(gidStr)) continue;
    const gm = managedGroups[gidStr] || {};
    const liveG = groupById.get(gidStr);
    managedTabs.push({
      id: String(tb.id),
      window_id: tb.windowId,
      group_id: gidStr,
      group_name: (liveG && liveG.title) || gm.title || 'Veeco',
      group_color: (liveG && liveG.color) || gm.color || 'yellow',
      title: tb.title || tb.url || '新标签页',
      url: tb.url || tb.pendingUrl || '',
      active: Boolean(tb.active),
      status: tb.status || 'complete',
      favIconUrl: tb.favIconUrl || '',
    });
  }
  const groupsOut = [];
  for (const gidStr of managedIdSet) {
    const liveG = groupById.get(gidStr);
    const gm = managedGroups[gidStr] || {};
    const members = managedTabs.filter(t => t.group_id === gidStr);
    groupsOut.push({
      group_id: gidStr,
      name: (liveG && liveG.title) || gm.title || 'Veeco',
      color: (liveG && liveG.color) || gm.color || 'yellow',
      collapsed: Boolean(liveG && liveG.collapsed),
      line: gm.line || 'personal',
      agent: gm.agent || '',
      tab_count: members.length,
      tab_ids: members.map(t => t.id),
    });
  }
  return {
    client_id: clientId,
    browser: detectBrowserName(),
    connected: wsConnected,
    groups: groupsOut,
    tabs: managedTabs,
    ts: Date.now(),
  };
}

function sendWs(obj) {
  if (ws && ws.readyState === WebSocket.OPEN) {
    try {
      ws.send(JSON.stringify(obj));
      return true;
    } catch {}
  }
  return false;
}

function scheduleSyncState(delayMs = 150) {
  if (syncTimer) clearTimeout(syncTimer);
  syncTimer = setTimeout(async () => {
    syncTimer = null;
    if (!wsConnected) return;
    try {
      const state = await buildManagedState();
      sendWs({ type: 'state', state });
    } catch {}
  }, delayMs);
}

async function ensureManagedGroup(groupName, color, meta = {}, windowId = undefined) {
  const cleanTitle = String(groupName || '').trim() || 'Veeco';
  const targetTitle = cleanTitle.startsWith('Veeco') ? cleanTitle : `Veeco · ${cleanTitle}`;
  const chromeColor = mapChromeColor(color);
  const existingGroups = await pruneManagedGroups();
  for (const g of existingGroups) {
    if (String(g.title || '') === targetTitle && (windowId === undefined || g.windowId === windowId)) {
      managedGroups[String(g.id)] = {
        title: targetTitle,
        color: g.color || chromeColor,
        line: meta.line || (managedGroups[String(g.id)] || {}).line || 'personal',
        agent: meta.agent || (managedGroups[String(g.id)] || {}).agent || '',
      };
      await saveManagedGroups();
      return g.id;
    }
  }
  return null;
}

async function groupTabIntoVeeco(tabId, groupName, color, meta = {}, collapsed = false) {
  const tab = await chrome.tabs.get(Number(tabId));
  const cleanTitle = String(groupName || '').trim() || 'Veeco';
  const targetTitle = cleanTitle.startsWith('Veeco') ? cleanTitle : `Veeco · ${cleanTitle}`;
  const chromeColor = mapChromeColor(color);
  let gid = await ensureManagedGroup(targetTitle, chromeColor, meta, tab.windowId);
  if (gid != null) {
    await chrome.tabs.group({ tabIds: [tab.id], groupId: gid });
  } else {
    gid = await chrome.tabs.group({ tabIds: [tab.id], createProperties: { windowId: tab.windowId } });
    await chrome.tabGroups.update(gid, {
      title: targetTitle,
      color: chromeColor,
      collapsed: Boolean(collapsed),
    });
  }
  managedGroups[String(gid)] = {
    title: targetTitle,
    color: chromeColor,
    line: meta.line || 'personal',
    agent: meta.agent || '',
  };
  await saveManagedGroups();
  scheduleSyncState(60);
  return gid;
}

function hostMatchesAllowedDomains(rawUrl, allowedSpecs) {
  if (!Array.isArray(allowedSpecs) || allowedSpecs.length === 0) return true;
  let host = '';
  try {
    const u = new URL(String(rawUrl || ''));
    if (u.protocol !== 'http:' && u.protocol !== 'https:') return false;
    host = (u.hostname || '').toLowerCase().replace(/\.$/, '');
  } catch {
    return false;
  }
  if (!host) return false;
  for (const sp of allowedSpecs) {
    if (!sp || !sp.domain) continue;
    const dom = String(sp.domain).toLowerCase().replace(/\.$/, '');
    const sub = sp.match_subdomains !== false;
    if (host === dom || (sub && host.endsWith('.' + dom))) return true;
  }
  return false;
}

async function assertManagedTab(tabId, opts = {}) {
  await pruneManagedGroups();
  const tb = await chrome.tabs.get(Number(tabId));
  if (!tb || tb.groupId == null || tb.groupId < 0 || !managedGroups[String(tb.groupId)]) {
    throw new Error('该标签页不在 Veeco 授权标签组内，拒绝操作');
  }
  const gm = managedGroups[String(tb.groupId)] || {};
  if (opts.requiredLine && String(gm.line || '') !== String(opts.requiredLine)) {
    throw new Error(`该标签页归属工作线「${gm.line || '未知'}」，拒绝跨工作线访问`);
  }
  if (Array.isArray(opts.allowedDomains) && opts.allowedDomains.length > 0) {
    const liveUrl = tb.url || tb.pendingUrl || '';
    if (liveUrl && liveUrl !== 'about:blank' && !hostMatchesAllowedDomains(liveUrl, opts.allowedDomains)) {
      throw new Error(`标签页当前域名不在已授权范围内（${liveUrl.slice(0, 80)}），已拦截`);
    }
  }
  return tb;
}

async function handleRpc(msg) {
  const reqId = msg.req_id;
  const action = String(msg.action || '').trim().toLowerCase();
  const params = (msg.params && typeof msg.params === 'object') ? msg.params : {};
  try {
    let result = {};
    const scopeOpts = {
      requiredLine: params.line ? String(params.line) : '',
      allowedDomains: Array.isArray(params.allowed_domains) ? params.allowed_domains : null,
    };
    if (action === 'list_state') {
      result = await buildManagedState();
    } else if (action === 'open_tab') {
      const url = String(params.url || 'about:blank').trim() || 'about:blank';
      if (scopeOpts.allowedDomains && url !== 'about:blank' && !hostMatchesAllowedDomains(url, scopeOpts.allowedDomains)) {
        throw new Error('目标网址不在当前任务已授权的域名范围内');
      }
      const activate = Boolean(params.activate);
      const groupName = String(params.group_name || params.agent || '共享').trim();
      const color = String(params.color || 'yellow').trim();
      const tab = await chrome.tabs.create({ url, active: activate });
      const gid = await groupTabIntoVeeco(
        tab.id,
        groupName,
        color,
        { line: params.line || 'personal', agent: params.agent || '' },
        !activate && Boolean(params.collapsed)
      );
      result = { tab_id: String(tab.id), group_id: String(gid), url, state: await buildManagedState() };
    } else if (action === 'focus_tab') {
      const tb = await assertManagedTab(params.tab_id, scopeOpts);
      await chrome.tabs.update(tb.id, { active: true });
      if (tb.windowId != null) {
        await chrome.windows.update(tb.windowId, { focused: true });
      }
      result = { focused: true, tab_id: String(tb.id), state: await buildManagedState() };
    } else if (action === 'navigate') {
      const tb = await assertManagedTab(params.tab_id, scopeOpts);
      const url = String(params.url || '').trim();
      if (!url) throw new Error('缺少目标网址');
      if (scopeOpts.allowedDomains && !hostMatchesAllowedDomains(url, scopeOpts.allowedDomains)) {
        throw new Error('目标网址不在当前任务已授权的域名范围内');
      }
      await chrome.tabs.update(tb.id, { url });
      result = { tab_id: String(tb.id), url, state: await buildManagedState() };
    } else if (action === 'reload') {
      const tb = await assertManagedTab(params.tab_id, scopeOpts);
      await chrome.tabs.reload(tb.id);
      result = { reloaded: true, tab_id: String(tb.id) };
    } else if (action === 'close_tab') {
      const tb = await assertManagedTab(params.tab_id, scopeOpts);
      await chrome.tabs.remove(tb.id);
      result = { closed: true, tab_id: String(tb.id), state: await buildManagedState() };
    } else if (action === 'ungroup_tab') {
      const tb = await assertManagedTab(params.tab_id, scopeOpts);
      await chrome.tabs.ungroup(tb.id);
      result = { ungrouped: true, tab_id: String(tb.id), state: await buildManagedState() };
    } else if (action === 'read_dom') {
      const tb = await assertManagedTab(params.tab_id, scopeOpts);
      const res = await chrome.scripting.executeScript({
        target: { tabId: tb.id },
        func: () => {
          function buildSelector(el) {
            if (el.id) return '#' + CSS.escape(el.id);
            const testId = el.getAttribute('data-testid') || el.getAttribute('data-test-id');
            if (testId) return `${el.tagName.toLowerCase()}[data-testid="${CSS.escape(testId)}"]`;
            const name = el.getAttribute('name');
            if (name) return `${el.tagName.toLowerCase()}[name="${CSS.escape(name)}"]`;
            const aria = el.getAttribute('aria-label');
            if (aria && aria.length <= 48) return `${el.tagName.toLowerCase()}[aria-label="${CSS.escape(aria)}"]`;
            const parts = [];
            let cur = el;
            for (let depth = 0; cur && cur.nodeType === 1 && depth < 4; depth++) {
              let tag = cur.tagName.toLowerCase();
              if (cur.id) { parts.unshift('#' + CSS.escape(cur.id)); break; }
              const parent = cur.parentElement;
              if (parent) {
                const same = Array.from(parent.children).filter(c => c.tagName === cur.tagName);
                if (same.length > 1) tag += `:nth-of-type(${same.indexOf(cur) + 1})`;
              }
              parts.unshift(tag);
              cur = parent;
            }
            return parts.join(' > ');
          }
          const txt = (document.body && document.body.innerText ? document.body.innerText : '').replace(/\s+/g, ' ').trim();
          const links = Array.from(document.querySelectorAll('a[href], button, input, textarea, select, [role="button"], [role="tab"]'))
            .filter(el => {
              const r = el.getBoundingClientRect();
              return r.width > 0 && r.height > 0;
            })
            .slice(0, 80)
            .map((el, i) => ({
              idx: i,
              tag: el.tagName.toLowerCase(),
              text: (el.innerText || el.value || el.getAttribute('aria-label') || el.getAttribute('placeholder') || '').trim().slice(0, 100),
              selector: buildSelector(el),
              href: el.getAttribute('href') || '',
              id: el.id || '',
              name: el.getAttribute('name') || '',
              type: el.getAttribute('type') || '',
            }));
          return {
            title: document.title || '',
            url: location.href,
            text_excerpt: txt.slice(0, 6000),
            dom_nodes: document.querySelectorAll('*').length,
            interactive: links,
          };
        },
      });
      result = (res && res[0] && res[0].result) || {};
    } else if (action === 'click_selector') {
      const tb = await assertManagedTab(params.tab_id, scopeOpts);
      const sel = String(params.selector || '').trim();
      if (!sel) throw new Error('缺少 selector');
      const res = await chrome.scripting.executeScript({
        target: { tabId: tb.id },
        args: [sel],
        func: selector => {
          const el = document.querySelector(selector);
          if (!el) return { ok: false, error: '未找到元素: ' + selector };
          el.scrollIntoView({ block: 'center', behavior: 'instant' });
          el.click();
          return { ok: true, url: location.href, tag: el.tagName.toLowerCase(), text: (el.innerText || '').trim().slice(0, 80) };
        },
      });
      result = (res && res[0] && res[0].result) || { ok: false };
    } else if (action === 'fill_selector') {
      const tb = await assertManagedTab(params.tab_id, scopeOpts);
      const sel = String(params.selector || '').trim();
      const val = String(params.value ?? '');
      const shouldSubmit = Boolean(params.submit);
      if (!sel) throw new Error('缺少 selector');
      const res = await chrome.scripting.executeScript({
        target: { tabId: tb.id },
        args: [sel, val, shouldSubmit],
        func: (selector, value, submitNow) => {
          const el = document.querySelector(selector);
          if (!el) return { ok: false, error: '未找到输入框: ' + selector };
          el.focus();
          el.value = value;
          el.dispatchEvent(new Event('input', { bubbles: true }));
          el.dispatchEvent(new Event('change', { bubbles: true }));
          if (submitNow) {
            el.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', code: 'Enter', bubbles: true }));
            el.dispatchEvent(new KeyboardEvent('keyup', { key: 'Enter', code: 'Enter', bubbles: true }));
            if (el.form) {
              if (typeof el.form.requestSubmit === 'function') el.form.requestSubmit();
              else if (typeof el.form.submit === 'function') el.form.submit();
            }
          }
          return { ok: true, submitted: Boolean(submitNow), url: location.href };
        },
      });
      result = (res && res[0] && res[0].result) || { ok: false };
    } else if (action === 'wait_for_selector') {
      const tb = await assertManagedTab(params.tab_id, scopeOpts);
      const sel = String(params.selector || '').trim();
      const timeoutMs = Math.min(15000, Math.max(500, Number(params.timeout_ms || 5000)));
      if (!sel) throw new Error('缺少 selector');
      const res = await chrome.scripting.executeScript({
        target: { tabId: tb.id },
        args: [sel, timeoutMs],
        func: (selector, limitMs) => new Promise(resolve => {
          const start = Date.now();
          const check = () => {
            const el = document.querySelector(selector);
            if (el) return resolve({ ok: true, found: true, url: location.href, elapsed_ms: Date.now() - start });
            if (Date.now() - start >= limitMs) return resolve({ ok: false, found: false, url: location.href });
            setTimeout(check, 150);
          };
          check();
        }),
      });
      result = (res && res[0] && res[0].result) || { ok: false };
    } else if (action === 'scroll_page') {
      const tb = await assertManagedTab(params.tab_id, scopeOpts);
      const dy = Number(params.delta_y ?? 600);
      const res = await chrome.scripting.executeScript({
        target: { tabId: tb.id },
        args: [dy],
        func: deltaY => {
          window.scrollBy({ top: deltaY, behavior: 'instant' });
          return { ok: true, scroll_y: window.scrollY, url: location.href };
        },
      });
      result = (res && res[0] && res[0].result) || { ok: false };
    } else if (action === 'press_key') {
      const tb = await assertManagedTab(params.tab_id, scopeOpts);
      const key = String(params.key || 'Enter');
      const sel = String(params.selector || '').trim();
      const res = await chrome.scripting.executeScript({
        target: { tabId: tb.id },
        args: [key, sel],
        func: (k, selector) => {
          let target = selector ? document.querySelector(selector) : null;
          if (target && typeof target.focus === 'function') target.focus();
          if (!target) target = document.activeElement || document.body;
          target.dispatchEvent(new KeyboardEvent('keydown', { key: k, bubbles: true }));
          target.dispatchEvent(new KeyboardEvent('keyup', { key: k, bubbles: true }));
          if (k === 'Enter' && target && target.form && typeof target.form.requestSubmit === 'function') {
            target.form.requestSubmit();
          }
          return { ok: true, key: k, url: location.href };
        },
      });
      result = (res && res[0] && res[0].result) || { ok: false };
    } else if (action === 'capture_tab') {
      const tb = await assertManagedTab(params.tab_id, scopeOpts);
      if (!tb.active) {
        return sendWs({
          type: 'rpc_result',
          req_id: reqId,
          ok: true,
          result: { captured: false, reason: 'background_tab', title: tb.title, url: tb.url },
        });
      }
      const dataUrl = await chrome.tabs.captureVisibleTab(tb.windowId, { format: 'png' });
      const b64 = dataUrl.includes(',') ? dataUrl.split(',', 2)[1] : '';
      result = { captured: true, format: 'png', base64: b64, title: tb.title, url: tb.url };
    } else {
      throw new Error('未知扩展指令: ' + action);
    }
    sendWs({ type: 'rpc_result', req_id: reqId, ok: true, result });
  } catch (err) {
    sendWs({ type: 'rpc_result', req_id: reqId, ok: false, error: err && err.message ? err.message : String(err) });
  }
}

async function connectWs() {
  if (ws && (ws.readyState === WebSocket.OPEN || ws.readyState === WebSocket.CONNECTING)) return;
  await loadConfig();
  let tok = '';
  try {
    tok = await ensurePairToken();
  } catch {
    scheduleReconnect(4000);
    return;
  }
  const wsBase = baseUrl.replace(/^http:/i, 'ws:').replace(/^https:/i, 'wss:');
  const url = `${wsBase}/api/browser/ext/ws?token=${encodeURIComponent(tok)}&client=${encodeURIComponent(clientId)}&browser=${encodeURIComponent(detectBrowserName())}`;
  try {
    ws = new WebSocket(url);
  } catch {
    scheduleReconnect(4000);
    return;
  }
  ws.onopen = async () => {
    wsConnected = true;
    wsEverOpenedThisAttempt = true;
    try {
      const state = await buildManagedState();
      sendWs({ type: 'hello', state });
    } catch {}
  };
  let wsEverOpenedThisAttempt = false;
  ws.onmessage = ev => {
    try {
      const msg = JSON.parse(String(ev.data || '{}'));
      if (msg.type === 'rpc') {
        handleRpc(msg);
      } else if (msg.type === 'ping') {
        sendWs({ type: 'pong', t: msg.t });
      }
    } catch {}
  };
  ws.onerror = () => {};
  ws.onclose = async ev => {
    const opened = wsEverOpenedThisAttempt;
    wsConnected = false;
    ws = null;
    if (ev && ev.code === 4401) {
      pairToken = '';
      await chrome.storage.local.remove('veecoToken');
    } else if (!opened && pairToken) {
      // Safe token self-heal (`P0-6`): only overwrite `veecoToken` if server is alive and issues a fresh HTTP 200 token!
      try {
        const res = await fetch(`${baseUrl}/api/browser/ext/pair`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ client_id: clientId, browser: detectBrowserName() }),
        });
        if (res.ok) {
          const data = await res.json();
          if (data && data.token) {
            pairToken = String(data.token);
            await chrome.storage.local.set({ veecoToken: pairToken });
          }
        }
      } catch {
        // Server restarting/offline: preserve existing `veecoToken` untouched!
      }
    }
    scheduleReconnect(3000);
  };
}

function scheduleReconnect(delayMs = 3000) {
  if (reconnectTimer) clearTimeout(reconnectTimer);
  reconnectTimer = setTimeout(() => {
    reconnectTimer = null;
    connectWs();
  }, delayMs);
}

chrome.alarms.create('veeco_keepalive', { periodInMinutes: 0.5 });
chrome.alarms.onAlarm.addListener(alarm => {
  if (alarm && alarm.name === 'veeco_keepalive') {
    if (!wsConnected) connectWs();
    else sendWs({ type: 'ping', t: Date.now() });
  }
});

chrome.tabs.onUpdated.addListener((_id, changeInfo) => {
  if (changeInfo.url || changeInfo.title || changeInfo.status === 'complete' || changeInfo.groupId !== undefined) {
    scheduleSyncState(180);
  }
});
chrome.tabs.onRemoved.addListener(() => scheduleSyncState(150));
chrome.tabGroups.onUpdated.addListener(() => scheduleSyncState(150));
chrome.tabGroups.onRemoved.addListener(() => scheduleSyncState(150));

chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
  (async () => {
    await loadConfig();
    if (msg.cmd === 'get_status') {
      const state = await buildManagedState();
      const [active] = await chrome.tabs.query({ active: true, currentWindow: true });
      const activeManaged = Boolean(active && active.groupId >= 0 && managedGroups[String(active.groupId)]);
      sendResponse({ ok: true, connected: wsConnected, baseUrl, state, activeTab: active || null, activeManaged });
      return;
    }
    if (msg.cmd === 'share_current_tab') {
      const [active] = await chrome.tabs.query({ active: true, currentWindow: true });
      if (!active || !active.id) throw new Error('未检测到当前活动标签页');
      const gid = await groupTabIntoVeeco(
        active.id,
        msg.groupName || '个人',
        msg.color || 'yellow',
        { line: msg.lineId || 'personal', agent: '' },
        false
      );
      if (!wsConnected) connectWs();
      sendResponse({ ok: true, groupId: String(gid), state: await buildManagedState() });
      return;
    }
    if (msg.cmd === 'unshare_current_tab') {
      const [active] = await chrome.tabs.query({ active: true, currentWindow: true });
      if (!active || !active.id) throw new Error('未检测到当前活动标签页');
      await chrome.tabs.ungroup(active.id);
      scheduleSyncState(60);
      sendResponse({ ok: true, state: await buildManagedState() });
      return;
    }
    if (msg.cmd === 'reconnect') {
      if (msg.baseUrl) {
        baseUrl = String(msg.baseUrl).replace(/\/+$/, '');
        pairToken = '';
        await chrome.storage.local.set({ veecoBase: baseUrl });
        await chrome.storage.local.remove('veecoToken');
      }
      if (ws) { try { ws.close(); } catch {} ws = null; }
      wsConnected = false;
      await connectWs();
      sendResponse({ ok: true, connected: wsConnected });
      return;
    }
    sendResponse({ ok: false, error: 'unknown cmd' });
  })().catch(err => sendResponse({ ok: false, error: err && err.message ? err.message : String(err) }));
  return true;
});

connectWs();
