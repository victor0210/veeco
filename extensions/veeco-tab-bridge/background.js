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

async function assertManagedTab(tabId) {
  await pruneManagedGroups();
  const tb = await chrome.tabs.get(Number(tabId));
  if (!tb || tb.groupId == null || tb.groupId < 0 || !managedGroups[String(tb.groupId)]) {
    throw new Error('该标签页不在 Veeco 授权标签组内，拒绝操作');
  }
  return tb;
}

async function handleRpc(msg) {
  const reqId = msg.req_id;
  const action = String(msg.action || '').trim().toLowerCase();
  const params = (msg.params && typeof msg.params === 'object') ? msg.params : {};
  try {
    let result = {};
    if (action === 'list_state') {
      result = await buildManagedState();
    } else if (action === 'open_tab') {
      const url = String(params.url || 'about:blank').trim() || 'about:blank';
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
      result = { tab_id: String(tab.id), group_id: String(gid), state: await buildManagedState() };
    } else if (action === 'focus_tab') {
      const tb = await assertManagedTab(params.tab_id);
      await chrome.tabs.update(tb.id, { active: true });
      if (tb.windowId != null) {
        await chrome.windows.update(tb.windowId, { focused: true });
      }
      result = { focused: true, tab_id: String(tb.id), state: await buildManagedState() };
    } else if (action === 'navigate') {
      const tb = await assertManagedTab(params.tab_id);
      const url = String(params.url || '').trim();
      if (!url) throw new Error('缺少目标网址');
      await chrome.tabs.update(tb.id, { url });
      result = { tab_id: String(tb.id), url, state: await buildManagedState() };
    } else if (action === 'reload') {
      const tb = await assertManagedTab(params.tab_id);
      await chrome.tabs.reload(tb.id);
      result = { reloaded: true, tab_id: String(tb.id) };
    } else if (action === 'close_tab') {
      const tb = await assertManagedTab(params.tab_id);
      await chrome.tabs.remove(tb.id);
      result = { closed: true, tab_id: String(tb.id), state: await buildManagedState() };
    } else if (action === 'ungroup_tab') {
      const tb = await assertManagedTab(params.tab_id);
      await chrome.tabs.ungroup(tb.id);
      result = { ungrouped: true, tab_id: String(tb.id), state: await buildManagedState() };
    } else if (action === 'read_dom') {
      const tb = await assertManagedTab(params.tab_id);
      const res = await chrome.scripting.executeScript({
        target: { tabId: tb.id },
        func: () => {
          const txt = (document.body && document.body.innerText ? document.body.innerText : '').replace(/\s+/g, ' ').trim();
          const links = Array.from(document.querySelectorAll('a[href], button, input, textarea'))
            .slice(0, 30)
            .map((el, i) => ({
              idx: i,
              tag: el.tagName.toLowerCase(),
              text: (el.innerText || el.value || el.getAttribute('aria-label') || el.getAttribute('placeholder') || '').trim().slice(0, 80),
              id: el.id || '',
              name: el.getAttribute('name') || '',
              type: el.getAttribute('type') || '',
            }));
          return {
            title: document.title || '',
            url: location.href,
            text_excerpt: txt.slice(0, 4000),
            dom_nodes: document.querySelectorAll('*').length,
            interactive: links,
          };
        },
      });
      result = (res && res[0] && res[0].result) || {};
    } else if (action === 'click_selector') {
      const tb = await assertManagedTab(params.tab_id);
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
          return { ok: true, tag: el.tagName.toLowerCase(), text: (el.innerText || '').trim().slice(0, 80) };
        },
      });
      result = (res && res[0] && res[0].result) || { ok: false };
    } else if (action === 'fill_selector') {
      const tb = await assertManagedTab(params.tab_id);
      const sel = String(params.selector || '').trim();
      const val = String(params.value ?? '');
      if (!sel) throw new Error('缺少 selector');
      const res = await chrome.scripting.executeScript({
        target: { tabId: tb.id },
        args: [sel, val],
        func: (selector, value) => {
          const el = document.querySelector(selector);
          if (!el) return { ok: false, error: '未找到输入框: ' + selector };
          el.focus();
          el.value = value;
          el.dispatchEvent(new Event('input', { bubbles: true }));
          el.dispatchEvent(new Event('change', { bubbles: true }));
          return { ok: true };
        },
      });
      result = (res && res[0] && res[0].result) || { ok: false };
    } else if (action === 'capture_tab') {
      const tb = await assertManagedTab(params.tab_id);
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
    try {
      const state = await buildManagedState();
      sendWs({ type: 'hello', state });
    } catch {}
  };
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
    wsConnected = false;
    ws = null;
    if (ev && ev.code === 4401) {
      pairToken = '';
      await chrome.storage.local.remove('veecoToken');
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
