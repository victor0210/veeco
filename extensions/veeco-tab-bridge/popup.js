'use strict';

(function () {
  const BASE = 'http://127.0.0.1:8765';
  let activeGrant = null;

  function setStatus(msg) {
    const el = document.getElementById('status');
    if (el) el.textContent = msg;
  }

  async function postJson(path, body) {
    const res = await fetch(BASE + path, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body || {})
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || ('HTTP ' + res.status));
    return data;
  }

  async function grantAndPush() {
    setStatus('正在获取当前标签页…');
    const tabs = await chrome.tabs.query({ active: true, currentWindow: true });
    const tab = tabs && tabs[0];
    if (!tab || !tab.id || !tab.url) {
      setStatus('未检测到可用网页标签');
      return;
    }
    const lineId = (document.getElementById('lineId').value || 'personal').trim();
    const taskId = (document.getElementById('taskId').value || '').trim();
    const grant = await postJson('/api/tab-bridge/grant', {
      line_id: lineId,
      task_id: taskId,
      tab_id: String(tab.id),
      url: tab.url,
      title: tab.title || ''
    });
    activeGrant = grant;

    const results = await chrome.scripting.executeScript({
      target: { tabId: tab.id },
      files: ['content_bridge.js']
    });
    const payload = results && results[0] && results[0].result ? results[0].result : {};
    await postJson('/api/tab-bridge/snapshot', {
      grant_id: grant.grant_id,
      token: grant.token,
      tab_id: String(tab.id),
      url: tab.url,
      title: tab.title || '',
      ...payload
    });
    setStatus('已授权并同步当前页：' + grant.origin);
  }

  async function revokeActive() {
    if (!activeGrant) {
      setStatus('当前会话暂无待撤销授权');
      return;
    }
    await postJson('/api/tab-bridge/revoke', { grant_id: activeGrant.grant_id });
    activeGrant = null;
    setStatus('已收回单标签页授权');
  }

  document.getElementById('grantBtn').addEventListener('click', () => {
    grantAndPush().catch(err => setStatus('失败：' + err.message));
  });
  document.getElementById('revokeBtn').addEventListener('click', () => {
    revokeActive().catch(err => setStatus('失败：' + err.message));
  });
})();
