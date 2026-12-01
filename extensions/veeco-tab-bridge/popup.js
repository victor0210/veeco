'use strict';

(function () {
  let pickedColor = 'yellow';

  function setStatus(msg) {
    const el = document.getElementById('status');
    if (el) el.textContent = msg;
  }

  function renderStatus(res) {
    const pill = document.getElementById('connPill');
    const txt = document.getElementById('connText');
    const meta = document.getElementById('managedMeta');
    const shareBtn = document.getElementById('shareBtn');
    const on = Boolean(res && res.connected);
    if (pill) pill.classList.toggle('is-on', on);
    if (txt) txt.textContent = on ? '已连本机 Veeco' : '未连接';
    const gCount = (res && res.state && res.state.groups) ? res.state.groups.length : 0;
    const tCount = (res && res.state && res.state.tabs) ? res.state.tabs.length : 0;
    if (meta) meta.textContent = `已托管 ${gCount} 个标签组 · ${tCount} 个标签页`;
    if (shareBtn && res && res.activeManaged) {
      shareBtn.textContent = '当前页已在 Veeco 组（点此切换分组）';
    } else if (shareBtn) {
      shareBtn.textContent = '将当前标签共享进 Veeco 组';
    }
  }

  function sendMsg(payload) {
    return new Promise((resolve, reject) => {
      chrome.runtime.sendMessage(payload, res => {
        if (chrome.runtime.lastError) return reject(new Error(chrome.runtime.lastError.message));
        if (!res || !res.ok) return reject(new Error((res && res.error) || '扩展调用失败'));
        resolve(res);
      });
    });
  }

  async function refresh() {
    try {
      const res = await sendMsg({ cmd: 'get_status' });
      renderStatus(res);
    } catch (err) {
      setStatus('无法获取状态：' + err.message);
    }
  }

  document.getElementById('colorBar').addEventListener('click', ev => {
    const btn = ev.target.closest('[data-color]');
    if (!btn) return;
    pickedColor = btn.dataset.color || 'yellow';
    document.querySelectorAll('#colorBar .cbtn').forEach(b => b.classList.toggle('is-active', b === btn));
  });

  document.getElementById('shareBtn').addEventListener('click', async () => {
    const groupName = (document.getElementById('groupName').value || '个人').trim();
    setStatus('正在加入 Veeco 标签组…');
    try {
      const res = await sendMsg({ cmd: 'share_current_tab', groupName, color: pickedColor, lineId: groupName });
      renderStatus({ connected: true, activeManaged: true, state: res.state });
      setStatus(`已加入「Veeco · ${groupName}」标签组`);
    } catch (err) {
      setStatus('失败：' + err.message);
    }
  });

  document.getElementById('unshareBtn').addEventListener('click', async () => {
    setStatus('正在移出共享组…');
    try {
      const res = await sendMsg({ cmd: 'unshare_current_tab' });
      renderStatus({ connected: true, activeManaged: false, state: res.state });
      setStatus('已移出 Veeco 共享标签组');
    } catch (err) {
      setStatus('失败：' + err.message);
    }
  });

  document.getElementById('reconnBtn').addEventListener('click', async () => {
    setStatus('正在重新连接本机 Veeco (127.0.0.1:8765)…');
    try {
      await sendMsg({ cmd: 'reconnect' });
      setTimeout(refresh, 400);
      setStatus('已触发重连');
    } catch (err) {
      setStatus('重连失败：' + err.message);
    }
  });

  refresh();
})();
