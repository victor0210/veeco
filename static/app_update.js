'use strict';

(function initVeecoAppUpdate(globalScope) {
  if (typeof document === 'undefined' || typeof window === 'undefined') return;

  const state = {
    status: null,
    probes: null,
    selectedMirror: '',
    checking: false,
    probing: false,
    initialFetchInflight: false,
    toastClosedForVersion: '',
    nativeNotifiedVersion: '',
    mountQueued: false,
  };

  let _vuStatusTimer = null;
  let _vuDownloadTimer = null;

  function isLoggedOut() {
    if (document.getElementById('pair')) return true;
    const sb = document.getElementById('sidebar');
    const mn = document.getElementById('mobileNav');
    return Boolean(sb && sb.hidden && mn && mn.hidden);
  }

  function isEn() {
    try {
      return typeof globalScope.ApliotI18n?.getLocale === 'function' && globalScope.ApliotI18n.getLocale() === 'en';
    } catch {
      return false;
    }
  }

  function txt(zh, en) {
    return isEn() ? en : zh;
  }

  function escapeHtml(raw) {
    if (typeof globalScope.esc === 'function') return globalScope.esc(raw);
    return String(raw ?? '').replace(/[&<>"']/g, m => ({
      '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
    }[m]));
  }

  function formatSize(bytes) {
    const n = Number(bytes || 0);
    if (!Number.isFinite(n) || n <= 0) return '';
    if (n < 1024 * 1024) return `${Math.max(1, Math.round(n / 1024))} KB`;
    return `${(n / (1024 * 1024)).toFixed(1)} MB`;
  }

  function formatSpeed(bps) {
    const n = Number(bps || 0);
    if (!Number.isFinite(n) || n <= 0) return '';
    if (n < 1024 * 1024) return `${Math.max(1, Math.round(n / 1024))} KB/s`;
    return `${(n / (1024 * 1024)).toFixed(1)} MB/s`;
  }

  function formatCheckedTime(ts) {
    const sec = Number(ts || 0);
    if (!sec) return txt('尚未检查', 'Not checked yet');
    try {
      return new Date(sec * 1000).toLocaleString();
    } catch {
      return String(sec);
    }
  }

  async function reqJson(url, payload) {
    if (typeof globalScope.api === 'function') {
      return payload === undefined ? await globalScope.api(url) : await globalScope.api(url, payload);
    }
    const opts = payload === undefined
      ? { method: 'GET', credentials: 'same-origin' }
      : {
          method: 'POST',
          credentials: 'same-origin',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(payload),
        };
    const res = await fetch(url, opts);
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data?.error || `HTTP ${res.status}`);
    return data;
  }

  function isLocalDesktopCapable() {
    return Boolean(document.documentElement?.dataset?.localDesktop === 'on' || globalScope.apliotNative?.isNative);
  }

  function currentChannels() {
    if (Array.isArray(state.probes) && state.probes.length) return state.probes;
    return Array.isArray(state.status?.channels) ? state.status.channels : [];
  }

  function activeMirrorId() {
    if (state.selectedMirror) return state.selectedMirror;
    const pref = String(state.status?.prefs?.preferred_mirror || 'auto');
    if (pref !== 'auto') return pref;
    const probedFast = currentChannels().find(c => c.recommended && c.ok);
    if (probedFast) return probedFast.id;
    return 'gh-proxy';
  }

  function activeChannelObj() {
    const list = currentChannels();
    const id = activeMirrorId();
    return list.find(c => c.id === id) || list[0] || null;
  }

  function showHint(msg) {
    if (typeof globalScope.toast === 'function') globalScope.toast(msg);
  }

  function isOwnUpdateNode(node) {
    if (!node || node.nodeType !== 1) return false;
    const id = node.id || '';
    if (id === 'vuTitlebarPill' || id === 'vuRailUpdateBtn' || id === 'vuSettingsCard' || id === 'vuToastCard' || id === 'veecoUpdateModal') return true;
    return Boolean(node.closest?.('#vuTitlebarPill, #vuRailUpdateBtn, #vuSettingsCard, #vuToastCard, #veecoUpdateModal'));
  }

  function visibleDownload(st) {
    const dl = st?.download || {};
    if (dl.status === 'ready' && (!st.has_update || (dl.target_version && dl.target_version !== st.latest_version))) {
      return { status: 'idle' };
    }
    return dl;
  }

  function renderRailUpdateBtn() {
    const rail = document.querySelector('#sidebar .bot-group-rail, .bot-group-rail');
    const railFoot = (rail && rail.querySelector('.bot-group-foot'))
      || document.querySelector('#sidebar .bot-group-foot, #sidebar .sb-rail-foot, .bot-group-rail .bot-group-foot');
    if (!rail && !railFoot) return;
    let btn = document.getElementById('vuRailUpdateBtn');
    const st = state.status;
    const dl = visibleDownload(st);
    const isDlBusy = ['probing', 'downloading', 'verifying'].includes(dl.status);
    const isDlReady = dl.status === 'ready' && Boolean(dl.file_path);
    // Keep the quiet left-rail update CTA docked right above the fixed bottom tool divider
    // whenever an update exists, even after the user skipped the floating banner ("跳过此版本").
    const visible = Boolean(st && (st.has_update || isDlBusy || isDlReady) && !isLoggedOut());
    if (!visible) {
      if (btn && !btn.hidden) btn.hidden = true;
      return;
    }
    if (!btn) {
      btn = document.createElement('button');
      btn.id = 'vuRailUpdateBtn';
      btn.type = 'button';
      btn.className = (rail || railFoot?.classList.contains('bot-group-foot')) ? 'bot-group-action vu-rail-btn' : 'sb-rail-btn vu-rail-btn';
      btn.setAttribute('data-vu-action', 'open-modal');
      btn.setAttribute('data-tip-pos', 'right');
      if (rail && railFoot && railFoot.parentElement === rail) rail.insertBefore(btn, railFoot);
      else if (rail) rail.appendChild(btn);
      else railFoot.prepend(btn);
    } else if (rail && railFoot && railFoot.parentElement === rail && btn.parentElement !== rail) {
      rail.insertBefore(btn, railFoot);
    }
    const verLabel = String(st.latest_tag || (st.latest_version ? `v${st.latest_version}` : ''));
    const pct = Number(dl.percent || 0);
    let tip = verLabel
      ? txt(`发现新版本 ${verLabel}`, `Update available · ${verLabel}`)
      : txt('发现新版本', 'Update available');
    if (isDlReady) {
      tip = txt(`新版本 ${verLabel} 已下载，点击安装`, `Update ${verLabel} ready to install`);
    } else if (isDlBusy) {
      tip = dl.status === 'downloading'
        ? txt(`正在下载 ${verLabel} (${pct}%)`, `Downloading ${verLabel} (${pct}%)`)
        : txt(`正在准备更新 ${verLabel}…`, `Preparing ${verLabel}…`);
    }
    const renderKey = `${verLabel}|${isDlReady ? 'r' : (isDlBusy ? `b${pct}` : 'u')}|${st.dismissed ? 'd' : 'a'}|${isEn() ? 'en' : 'zh'}`;
    if (btn.hidden) btn.hidden = false;
    if (btn.dataset.vuKey === renderKey) return;
    btn.dataset.vuKey = renderKey;
    btn.classList.toggle('is-ready', isDlReady);
    btn.classList.toggle('is-busy', isDlBusy);
    btn.classList.toggle('is-dismissed', Boolean(st.dismissed));
    btn.dataset.tip = tip;
    btn.dataset.tipPos = 'right';
    if (btn.hasAttribute('title')) btn.removeAttribute('title');
    btn.setAttribute('aria-label', tip);
    btn.innerHTML = `<span class="vu-rail-circle" aria-hidden="true"><svg width="14" height="14" viewBox="0 0 16 16" fill="none"><path d="M8 2.4v7.1M4.85 6.85 8 10l3.15-3.15M3 11.4v1.1a1 1 0 0 0 1 1h8a1 1 0 0 0 1-1v-1.1" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round"/></svg></span>`;
  }

  function renderTitlebarPill() {
    const tbRight = document.querySelector('#appTitlebar .tb-right');
    if (!tbRight) return;
    let pill = document.getElementById('vuTitlebarPill');
    const st = state.status;
    const visible = Boolean(st && st.has_update && !st.dismissed);
    if (!visible) {
      if (pill) pill.remove();
      return;
    }
    const verLabel = String(st.latest_tag || `v${st.latest_version}`);
    const renderKey = `${verLabel}|${isEn() ? 'en' : 'zh'}`;
    if (pill && pill.parentElement === tbRight && pill.dataset.vuKey === renderKey) return;
    if (!pill) {
      pill = document.createElement('button');
      pill.id = 'vuTitlebarPill';
      pill.type = 'button';
      pill.className = 'vu-titlebar-pill';
      pill.setAttribute('data-vu-action', 'open-modal');
    }
    if (pill.parentElement !== tbRight) tbRight.prepend(pill);
    pill.dataset.vuKey = renderKey;
    pill.setAttribute('aria-label', txt(`发现新版本 ${verLabel}，点击查看更新与高速下载`, `Update available ${verLabel}`));
    pill.innerHTML = `<span class="vu-dot" aria-hidden="true"></span><span>${escapeHtml(verLabel)}</span>`;
  }

  function stripMarkdownInline(raw) {
    return String(raw || '')
      .replace(/!\[[^\]]*\]\([^)]*\)/g, '')
      .replace(/\[([^\]]+)\]\([^)]*\)/g, '$1')
      .replace(/`([^`]+)`/g, '$1')
      .replace(/\*\*([^*]+)\*\*/g, '$1')
      .replace(/__([^_]+)__/g, '$1')
      .replace(/~~([^~]+)~~/g, '$1')
      .replace(/\s+/g, ' ')
      .trim();
  }

  function isBoilerplateNoteLine(line) {
    const s = String(line || '').trim();
    if (!s) return true;
    if (/^#{1,6}\s/.test(s)) return true;
    if (/^\|/.test(s) || /\|\s*:?-{2,}:?\s*\|/.test(s)) return true;
    if (/^([-*_])\1{2,}\s*$/.test(s)) return true;
    if (/^<!--/.test(s) || /^<[a-z!/]/i.test(s)) return true;
    if (/^!\[/.test(s)) return true;
    if (/(?:SHA256SUMS\.txt|latest\.json|prerelease\.json|Verify downloads with|Machine-readable update manifest)/i.test(s)) return true;
    return false;
  }

  function extractToastSummary(rawNotes, en) {
    const fallback = en
      ? 'Includes mirror speed probe and SHA-256 verified installer download.'
      : '支持镜像测速优选、一键高速下载与 SHA-256 自动校验。';
    const raw = String(rawNotes || '').trim();
    if (!raw) return fallback;

    const lines = raw.split(/\r?\n/);
    let currentSection = '';
    const skipSectionRe = /(?:fast download mirrors|高速下载通道|checksums?\s*&\s*manifest|校验与清单)/i;
    const zhSectionRe = /(?:更新摘要|简体中文|中文|更新内容|更新说明|新特性|主要变更)/i;
    const enSectionRe = /(?:highlights|what'?s changed|features|summary|english)/i;

    const preferred = [];
    const others = [];

    for (const rawLine of lines) {
      const trimmed = rawLine.trim();
      if (!trimmed) continue;
      if (/^#{1,6}\s+/.test(trimmed)) {
        currentSection = trimmed.replace(/^#{1,6}\s+/, '').trim();
        continue;
      }
      if (skipSectionRe.test(currentSection)) continue;
      if (isBoilerplateNoteLine(trimmed)) continue;

      const cleaned = stripMarkdownInline(
        trimmed.replace(/^[-*+•]\s+/, '').replace(/^\d+\.\s+/, '')
      );
      if (!cleaned || cleaned.length < 4) continue;
      if (/^https?:\/\/\S+$/.test(cleaned)) continue;

      const isPrefSec = en ? enSectionRe.test(currentSection) : zhSectionRe.test(currentSection);
      if (isPrefSec) preferred.push(cleaned);
      else others.push(cleaned);
    }

    let pool = preferred;
    if (!pool.length) {
      const localeMatched = others.filter(l => (en ? !/[\u4e00-\u9fff]/.test(l) : /[\u4e00-\u9fff]/.test(l)));
      pool = localeMatched.length ? localeMatched : others;
    }
    if (!pool.length) return fallback;
    if (pool.length > 1 && pool[0].length < 44) return `${pool[0]} · ${pool[1]}`;
    return pool[0];
  }

  function formatModalReleaseNotes(rawNotes, en) {
    const fallback = en
      ? 'Click Check for Updates to fetch release notes, or probe mirrors for fastest download.'
      : '点击「检查更新」获取最新 Release 说明，或点击「测速优选节点」挑选最快国内/直连加速链路。';
    const raw = String(rawNotes || '').trim();
    if (!raw) return fallback;

    const skipSectionRe = /(?:fast download mirrors|高速下载通道|checksums?\s*&\s*manifest|校验与清单)/i;
    const zhSectionRe = /(?:更新摘要|简体中文|中文|更新内容|更新说明|新特性|主要变更)/i;
    const enSectionRe = /(?:highlights|what'?s changed|features|summary|english)/i;

    const sections = [];
    let cur = { title: '', lines: [] };
    for (const rawLine of raw.split(/\r?\n/)) {
      const trimmed = rawLine.trim();
      if (/^#{1,6}\s+/.test(trimmed)) {
        if (cur.title || cur.lines.length) sections.push(cur);
        cur = { title: trimmed.replace(/^#{1,6}\s+/, '').trim(), lines: [] };
        continue;
      }
      if (skipSectionRe.test(cur.title)) continue;
      if (isBoilerplateNoteLine(trimmed)) continue;
      const isBullet = /^[-*+•]\s+/.test(trimmed) || /^\d+\.\s+/.test(trimmed);
      const cleaned = stripMarkdownInline(
        trimmed.replace(/^[-*+•]\s+/, '').replace(/^\d+\.\s+/, '')
      );
      if (!cleaned) continue;
      cur.lines.push(isBullet ? `• ${cleaned}` : cleaned);
    }
    if (cur.title || cur.lines.length) sections.push(cur);

    const useful = sections.filter(s => s.lines.length > 0 && !skipSectionRe.test(s.title));
    if (!useful.length) return fallback;

    const prefRe = en ? enSectionRe : zhSectionRe;
    const prefSecs = useful.filter(s => prefRe.test(s.title));
    const ordered = prefSecs.length
      ? [...prefSecs, ...useful.filter(s => !prefRe.test(s.title))]
      : useful;

    return ordered
      .map(s => (s.title && ordered.length > 1 ? `${s.title}\n${s.lines.join('\n')}` : s.lines.join('\n')))
      .join('\n\n')
      .trim() || fallback;
  }

  function renderPushBanner() {
    let card = document.getElementById('vuToastCard');
    const st = state.status;
    const modal = document.getElementById('veecoUpdateModal');
    const modalOpen = Boolean(modal && modal.open);
    const settingsRoot = document.getElementById('settingsModalRoot');
    const settingsOpen = Boolean(settingsRoot && !settingsRoot.hidden);
    const shouldShow = Boolean(
      st &&
      st.has_update &&
      !st.dismissed &&
      !modalOpen &&
      !settingsOpen &&
      state.toastClosedForVersion !== st.latest_version &&
      !isLoggedOut()
    );

    if (!shouldShow) {
      if (card && !card.hidden) card.hidden = true;
      return;
    }

    if (!card) {
      card = document.createElement('aside');
      card.id = 'vuToastCard';
      card.className = 'vu-toast-card';
      card.setAttribute('role', 'status');
      card.setAttribute('aria-live', 'polite');
      document.body.appendChild(card);
    }

    const ver = String(st.latest_tag || `v${st.latest_version}`);
    const curRaw = String(st.current_version || '').trim();
    const curTag = curRaw ? (curRaw.startsWith('v') ? curRaw : `v${curRaw}`) : '';
    const assetSize = st.recommended_asset?.size ? formatSize(st.recommended_asset.size) : '';
    const metaParts = [];
    if (curTag) metaParts.push(txt(`当前 ${curTag}`, `Current ${curTag}`));
    metaParts.push(assetSize || txt('镜像高速下载', 'Fast mirror'));
    const metaLine = metaParts.join(' · ');
    const desc = extractToastSummary(st.release_notes, isEn());
    const renderKey = `${ver}|${metaLine}|${desc}|${isEn() ? 'en' : 'zh'}`;
    if (card.hidden) card.hidden = false;
    if (card.dataset.vuKey === renderKey) return;
    card.dataset.vuKey = renderKey;
    card.innerHTML = `
      <div class="vu-toast-head">
        <div class="vu-toast-lead">
          <span class="vu-toast-badge-icon" aria-hidden="true">
            <svg width="15" height="15" viewBox="0 0 16 16" fill="none">
              <path d="M8 12.2V3.6M4.4 7.1 8 3.5l3.6 3.6M3.2 13.4h9.6" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round"/>
            </svg>
          </span>
          <div class="vu-toast-heading">
            <div class="vu-toast-title-row">
              <span>${escapeHtml(txt('发现 Veeco 新版本', 'Veeco Update Ready'))}</span>
              <span class="vu-version-pill is-new">${escapeHtml(ver)}</span>
            </div>
            <div class="vu-toast-meta">${escapeHtml(metaLine)}</div>
          </div>
        </div>
        <button type="button" class="vu-icon-close" data-vu-action="dismiss-banner" aria-label="${escapeHtml(txt('关闭提示', 'Dismiss'))}">×</button>
      </div>
      <div class="vu-toast-summary">
        <p class="vu-toast-desc">${escapeHtml(desc)}</p>
      </div>
      <div class="vu-toast-actions">
        <button type="button" class="vu-btn-ghost" data-vu-action="dismiss-persist">${escapeHtml(txt('跳过此版本', 'Skip'))}</button>
        <button type="button" class="vu-btn-primary" data-vu-action="open-modal">
          <span>${escapeHtml(txt('更新与高速下载', 'Download Update'))}</span>
          <svg class="vu-btn-arrow" width="13" height="13" viewBox="0 0 16 16" fill="none" aria-hidden="true">
            <path d="M3.5 8h9M8.75 4.25 12.5 8l-3.75 3.75" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/>
          </svg>
        </button>
      </div>`;
  }

  function renderSettingsCard() {
    const host = document.getElementById('set-sec-devices');
    if (!host) return;
    let wrap = document.getElementById('vuSettingsCard');
    const st = state.status;
    const curVerRaw = String(st?.current_version || '0.1.0');
    const latestVerRaw = String(st?.latest_version || curVerRaw);
    const hasUpd = Boolean(st?.has_update);
    const prefMirror = String(st?.prefs?.preferred_mirror || 'auto');
    const renderKey = `${curVerRaw}|${latestVerRaw}|${hasUpd ? 1 : 0}|${prefMirror}|${st?.checked_at || 0}|${state.checking ? 1 : 0}|${isEn() ? 'en' : 'zh'}`;
    if (wrap && wrap.parentElement === host && wrap.dataset.vuKey === renderKey) return;
    if (!wrap) {
      wrap = document.createElement('div');
      wrap.id = 'vuSettingsCard';
      wrap.className = 'vu-settings-wrap';
    }
    if (wrap.parentElement !== host) host.appendChild(wrap);
    wrap.dataset.vuKey = renderKey;

    const curVer = escapeHtml(curVerRaw);
    const latestVer = escapeHtml(latestVerRaw);
    const mirrorOptions = [
      { id: 'auto', label: txt('自动优选', 'Auto Fastest') },
      { id: 'gh-proxy', label: 'gh-proxy' },
      { id: 'ghproxy-net', label: 'ghproxy.net' },
      { id: 'ghfast', label: 'ghfast' },
      { id: 'direct', label: txt('GitHub 直连', 'Direct') },
    ];

    const subText = hasUpd
      ? txt(`发现新版本 v${latestVer}（当前 v${curVer}）· 上次检测：${formatCheckedTime(st?.checked_at)}`, `Update available: v${latestVer} (current v${curVer})`)
      : txt(`当前已是最新 v${curVer} · 上次检测：${formatCheckedTime(st?.checked_at)}`, `Up to date v${curVer} · Checked: ${formatCheckedTime(st?.checked_at)}`);

    wrap.innerHTML = `
      <div class="set-sub">${escapeHtml(txt('软件更新与高速下载', 'Software Updates & Fast Mirrors'))}</div>
      <div class="set-rows-card">
        <div class="vu-settings-row">
          <div class="vu-settings-copy">
            <strong>
              ${hasUpd ? '<span class="vu-dot" aria-hidden="true"></span>' : ''}
              <span>${escapeHtml(txt(`Veeco v${curVer}`, `Veeco v${curVer}`))}</span>
              <span class="vu-version-pill ${hasUpd ? 'is-new' : ''}">${escapeHtml(hasUpd ? txt(`新版本 v${latestVer}`, `v${latestVer} Ready`) : txt('已是最新', 'Latest'))}</span>
            </strong>
            <small>${escapeHtml(subText)}</small>
          </div>
          <div class="vu-settings-acts">
            <button type="button" class="btn-sm" data-vu-action="check-now" ${state.checking ? 'disabled' : ''}>${state.checking ? '<span class="lw-health-spin" aria-hidden="true"><i></i><i></i><i></i><i></i></span>' : ''}<span>${escapeHtml(state.checking ? txt('检查中…', 'Checking…') : txt('检查更新', 'Check Now'))}</span></button>
            <button type="button" class="btn-sm primary" data-vu-action="open-modal">${escapeHtml(txt('下载与镜像', 'Download Center'))}</button>
          </div>
        </div>
        <div class="vu-mirror-pills" role="group" aria-label="${escapeHtml(txt('默认下载加速镜像', 'Preferred Download Mirror'))}">
          ${mirrorOptions.map(opt => `
            <button type="button" class="vu-pill-opt ${prefMirror === opt.id ? 'is-on' : ''}" data-vu-action="set-pref-mirror" data-mirror="${escapeHtml(opt.id)}">${escapeHtml(opt.label)}</button>
          `).join('')}
        </div>
      </div>`;
  }

  function renderUpdateModal() {
    const dlg = document.getElementById('veecoUpdateModal');
    if (!dlg) return;
    const st = state.status || {
      current_version: '0.1.0',
      latest_version: '0.1.0',
      latest_tag: 'v0.1.0',
      has_update: false,
      release_notes: '',
      release_url: 'https://github.com/victor0210/veeco/releases',
      platform: { os: 'macos', arch: 'arm64', is_git_checkout: false },
      recommended_asset: null,
      channels: [],
      prefs: { preferred_mirror: 'auto', custom_mirror: '' },
      download: { status: 'idle' },
    };

    const curVer = escapeHtml(st.current_version || '0.1.0');
    const latestVer = escapeHtml(st.latest_version || curVer);
    const hasUpd = Boolean(st.has_update);
    const asset = st.recommended_asset;
    const channels = currentChannels();
    const selId = activeMirrorId();
    const selChan = activeChannelObj();
    const dl = visibleDownload(st);
    const isDlBusy = ['probing', 'downloading', 'verifying'].includes(dl.status);
    const isLocal = isLocalDesktopCapable();

    const assetMeta = asset
      ? `${asset.name}${asset.size ? ` · ${formatSize(asset.size)}` : ''}`
      : txt('当前平台暂无预构建安装包，可通过 Git 或 Releases 页面更新', 'No prebuilt binary for this platform; use Git or GitHub Releases');

    const titleTxt = hasUpd
      ? txt('发现新版本', 'New Release Available')
      : txt('Veeco 版本与高速下载', 'Veeco Updates & Mirrors');

    const badgeTxt = hasUpd ? `v${curVer} → v${latestVer}` : `v${curVer} (${txt('当前版本', 'Current')})`;
    const notesTxt = formatModalReleaseNotes(st.release_notes, isEn());

    let progressHtml = '';
    if (dl.status && dl.status !== 'idle') {
      const pct = Number(dl.percent || 0);
      const speedTxt = dl.speed_bps ? ` · ${formatSpeed(dl.speed_bps)}` : '';
      const mirrorTxt = dl.active_mirror ? ` · ${dl.active_mirror}` : '';
      let stateLabel = '';
      if (dl.status === 'probing') stateLabel = txt('正在测速并选择最快节点…', 'Probing fastest mirror…');
      else if (dl.status === 'downloading') stateLabel = `${txt('下载中', 'Downloading')} ${pct}%${speedTxt}${mirrorTxt}`;
      else if (dl.status === 'verifying') stateLabel = txt('正在校验 SHA-256 完整性…', 'Verifying SHA-256…');
      else if (dl.status === 'ready') {
        stateLabel = dl.sha256_verified === true
          ? txt(`下载完成 · SHA-256 校验通过`, `Downloaded · SHA-256 Verified`)
          : txt(`下载完成`, `Download Complete`);
      } else if (dl.status === 'cancelled') stateLabel = txt('已取消下载', 'Download Cancelled');
      else if (dl.status === 'error') stateLabel = dl.error || txt('下载失败', 'Download Failed');

      progressHtml = `
        <div class="vu-progress-box">
          ${isDlBusy ? `<progress class="vu-progress" max="100" value="${Math.max(2, pct)}"></progress>` : ''}
          <div class="vu-progress-meta">
            <span class="${dl.status === 'ready' ? 'vu-badge-ok' : (dl.status === 'error' ? 'vu-badge-err' : '')}">${escapeHtml(stateLabel)}</span>
            ${dl.total_bytes ? `<span>${escapeHtml(formatSize(dl.downloaded_bytes))} / ${escapeHtml(formatSize(dl.total_bytes))}</span>` : ''}
          </div>
          ${dl.status === 'ready' && dl.file_path ? `<div class="vu-meta-line">${escapeHtml(dl.file_path)}</div>` : ''}
        </div>`;
    }

    const bodyEl = dlg.querySelector('#vuModalContent');
    if (!bodyEl) return;
    bodyEl.innerHTML = `
      <header class="vu-dialog-head">
        <div class="vu-dialog-title-wrap">
          <h2 class="vu-dialog-title">
            <span>${escapeHtml(titleTxt)}</span>
            <span class="vu-version-pill ${hasUpd ? 'is-new' : ''}">${escapeHtml(badgeTxt)}</span>
          </h2>
          <p class="vu-dialog-sub">${escapeHtml(txt(`上次检测：${formatCheckedTime(st.checked_at)}`, `Last checked: ${formatCheckedTime(st.checked_at)}`))}${st.last_error ? ` · ${escapeHtml(st.last_error)}` : ''}</p>
        </div>
        <button type="button" class="vu-icon-close" data-vu-action="close-modal" aria-label="${escapeHtml(txt('关闭更新窗口', 'Close'))}">×</button>
      </header>
      <div class="vu-dialog-body">
        <section class="vu-section">
          <div class="vu-section-head">
            <h3 class="vu-section-title">${escapeHtml(txt('更新说明', 'Release Notes'))}</h3>
            <button type="button" class="btn-sm" data-vu-action="check-now" ${state.checking ? 'disabled' : ''}>${state.checking ? '<span class="lw-health-spin" aria-hidden="true"><i></i><i></i><i></i><i></i></span>' : ''}<span>${escapeHtml(state.checking ? txt('检查中…', 'Checking…') : txt('立即检查', 'Check Now'))}</span></button>
          </div>
          <pre class="vu-notes-pre">${escapeHtml(notesTxt)}</pre>
        </section>

        <section class="vu-section">
          <div class="vu-section-head">
            <div>
              <h3 class="vu-section-title">${escapeHtml(txt('高速下载节点', 'Fast Download Channels'))}</h3>
              <div class="vu-meta-line">${escapeHtml(assetMeta)}</div>
            </div>
            <button type="button" class="btn-sm" data-vu-action="probe-mirrors" ${(!asset || state.probing) ? 'disabled' : ''}>${state.probing ? '<span class="lw-health-spin" aria-hidden="true"><i></i><i></i><i></i><i></i></span>' : ''}<span>${escapeHtml(state.probing ? txt('测速中…', 'Probing…') : txt('测速优选节点', 'Probe Mirrors'))}</span></button>
          </div>
          <div class="vu-mirror-grid">
            ${channels.map(ch => {
              const isAct = ch.id === selId;
              let latTxt = ch.region === 'cn' ? txt('国内加速', 'CN Mirror') : (ch.region === 'custom' ? txt('自定义', 'Custom') : txt('直连', 'Direct'));
              let latCls = '';
              if (typeof ch.latency_ms === 'number') {
                if (ch.ok) {
                  latTxt = ch.recommended ? `${ch.latency_ms}ms · ${txt('最快', 'Best')}` : `${ch.latency_ms}ms`;
                  latCls = ch.recommended ? 'is-fast' : '';
                } else {
                  latTxt = txt('不可达', 'Unreachable');
                  latCls = 'is-fail';
                }
              }
              return `
                <button type="button" class="vu-mirror-btn ${isAct ? 'is-active' : ''}" data-vu-action="select-mirror" data-mirror="${escapeHtml(ch.id)}">
                  <span class="vu-mirror-name">${escapeHtml(isEn() ? (ch.label_en || ch.label) : ch.label)}</span>
                  <span class="vu-mirror-lat ${latCls}">${escapeHtml(latTxt)}</span>
                </button>`;
            }).join('')}
          </div>
          <form class="vu-custom-row" id="vuCustomMirrorForm">
            <input id="vuCustomMirrorInput" class="vu-custom-input" type="url" placeholder="${escapeHtml(txt('可选：自定义 HTTPS 镜像前缀（如 https://mirror.example.com/）', 'Optional custom HTTPS mirror prefix'))}" value="${escapeHtml(st.prefs?.custom_mirror || '')}">
            <button type="submit" class="btn-sm">${escapeHtml(txt('保存镜像', 'Save'))}</button>
          </form>
        </section>

        ${progressHtml}
        ${dl.status === 'ready' && isLocal && st.platform?.os === 'macos' ? `
          <div class="vu-meta-line">${escapeHtml(txt('打开安装包后，按 ⌘Q 退出 Veeco，将新版拖入“应用程序”并替换旧版，再从“应用程序”打开。', 'Open the disk image, quit Veeco with ⌘Q, drag Veeco into Applications, replace the old copy, then launch it from Applications.'))}</div>
        ` : ''}

        <div class="vu-actions-row">
          <div class="vu-actions-group">
            ${dl.status === 'ready' && dl.file_path && isLocal ? `
              <button type="button" class="vu-btn-primary" data-vu-action="open-installer" data-reveal="0">${escapeHtml(txt('打开安装包', 'Open Installer'))}</button>
              <button type="button" class="vu-btn-secondary" data-vu-action="open-installer" data-reveal="1">${escapeHtml(txt('在文件夹中显示', 'Reveal File'))}</button>
            ` : (isLocal && asset && (hasUpd || isDlBusy) ? (isDlBusy ? `
              <button type="button" class="vu-btn-secondary" data-vu-action="cancel-download">${escapeHtml(txt('取消下载', 'Cancel Download'))}</button>
            ` : `
              <button type="button" class="vu-btn-primary" data-vu-action="start-download" autofocus>${escapeHtml(txt('一键高速下载', 'Fast Download'))}</button>
            `) : '')}
            ${selChan?.url ? `<button type="button" class="vu-btn-secondary" data-vu-action="browser-download">${escapeHtml(txt('浏览器直接下载', 'Browser Download'))}</button>` : ''}
          </div>
          <div class="vu-actions-group">
            ${st.platform?.is_git_checkout ? `<button type="button" class="vu-btn-ghost" data-vu-action="copy-git-pull">${escapeHtml(txt('复制 git pull 命令', 'Copy git pull'))}</button>` : ''}
            <button type="button" class="vu-btn-ghost" data-vu-action="open-release">${escapeHtml(txt('GitHub Releases', 'GitHub Releases'))}</button>
          </div>
        </div>
      </div>`;
  }

  function ensureModalElement() {
    let dlg = document.getElementById('veecoUpdateModal');
    if (!dlg) {
      dlg = document.createElement('dialog');
      dlg.id = 'veecoUpdateModal';
      dlg.setAttribute('tabindex', '-1');
      dlg.setAttribute('aria-label', txt('Veeco 软件更新与下载', 'Veeco Updates & Downloads'));
      dlg.innerHTML = '<div class="vu-dialog-shell" id="vuModalContent"></div>';
      dlg.addEventListener('click', ev => {
        if (ev.target === dlg) dlg.close();
      });
      dlg.addEventListener('close', () => {
        renderPushBanner();
      });
      document.body.appendChild(dlg);
    }
    return dlg;
  }

  function openUpdateModal({ refreshCheck = false } = {}) {
    const dlg = ensureModalElement();
    renderUpdateModal();
    if (!dlg.open && typeof dlg.showModal === 'function') {
      dlg.showModal();
      dlg.focus();
    }
    renderPushBanner();
    if (refreshCheck) checkNow(true).catch(() => {});
  }

  function closeUpdateModal() {
    const dlg = document.getElementById('veecoUpdateModal');
    if (dlg && dlg.open) dlg.close();
  }

  function renderAll() {
    renderTitlebarPill();
    renderRailUpdateBtn();
    renderPushBanner();
    renderSettingsCard();
    if (typeof globalScope.refreshSettingsQuickMenuInPlace === 'function' && document.getElementById('apSettingsQuickMenu')) {
      globalScope.refreshSettingsQuickMenuInPlace();
    }
    const dlg = document.getElementById('veecoUpdateModal');
    if (dlg && dlg.open) renderUpdateModal();
  }

  function scheduleMountSync() {
    if (state.mountQueued) return;
    state.mountQueued = true;
    const schedule = typeof globalScope.requestAnimationFrame === 'function'
      ? globalScope.requestAnimationFrame
      : fn => setTimeout(fn, 16);
    schedule(() => {
      state.mountQueued = false;
      if (!isLoggedOut() && !state.status && !state.initialFetchInflight) {
        refreshStatus().catch(() => {});
      }
      renderTitlebarPill();
      renderRailUpdateBtn();
      renderPushBanner();
      renderSettingsCard();
    });
  }

  function maybeNotifyNative(st) {
    if (!st || !st.has_update || st.dismissed) return;
    const ver = String(st.latest_version || '');
    if (!ver || state.nativeNotifiedVersion === ver) return;
    state.nativeNotifiedVersion = ver;
    if (globalScope.apliotNative?.isNative && typeof globalScope.apliotNative.notify === 'function') {
      const title = txt(`Veeco 新版本 ${st.latest_tag || `v${ver}`}`, `Veeco ${st.latest_tag || `v${ver}`} Released`);
      const body = txt('点击查看更新内容并一键高速下载。', 'Click to inspect changelog and fast download mirrors.');
      globalScope.apliotNative.notify(title, body, '').catch(() => {});
    }
  }

  async function refreshStatus() {
    if (isLoggedOut() || state.initialFetchInflight) return null;
    state.initialFetchInflight = true;
    try {
      const res = await reqJson('/api/update/status');
      state.status = res;
      maybeNotifyNative(res);
      renderAll();
      if (['probing', 'downloading', 'verifying'].includes(res?.download?.status)) {
        startDownloadPolling();
      }
      return res;
    } catch {
      return null;
    } finally {
      state.initialFetchInflight = false;
    }
  }

  async function checkNow(force = true) {
    if (state.checking) return;
    state.checking = true;
    renderAll();
    try {
      const res = await reqJson('/api/update/check', { force: Boolean(force) });
      state.status = res;
      state.probes = null;
      maybeNotifyNative(res);
      if (res.has_update) showHint(txt(`发现新版本 ${res.latest_tag || `v${res.latest_version}`}`, `New version ${res.latest_tag || `v${res.latest_version}`} available`));
      else if (!res.last_error) showHint(txt(`当前已是最新版本 v${res.current_version}`, `Up to date: v${res.current_version}`));
    } catch (err) {
      showHint(err?.message || txt('检查更新失败', 'Update check failed'));
    } finally {
      state.checking = false;
      renderAll();
    }
  }

  async function probeNow() {
    if (state.probing) return;
    state.probing = true;
    renderAll();
    try {
      const asset = state.status?.recommended_asset;
      const res = await reqJson('/api/update/probe', { url: asset?.url || '' });
      if (Array.isArray(res?.channels)) {
        state.probes = res.channels;
        const best = res.channels.find(c => c.ok && c.recommended) || res.channels.find(c => c.ok);
        if (best) state.selectedMirror = best.id;
      }
    } catch (err) {
      showHint(err?.message || txt('节点测速失败', 'Mirror probe failed'));
    } finally {
      state.probing = false;
      renderAll();
    }
  }

  function startDownloadPolling() {
    clearTimeout(_vuDownloadTimer);
    _vuDownloadTimer = setTimeout(async () => {
      try {
        const dl = await reqJson('/api/update/download/status');
        if (state.status) state.status.download = dl;
        renderAll();
        if (['probing', 'downloading', 'verifying'].includes(dl?.status)) {
          startDownloadPolling();
        } else if (visibleDownload(state.status).status === 'ready') {
          showHint(txt('✓ 更新包下载并校验完成', '✓ Installer downloaded and verified'));
        }
      } catch {
        // stop polling on network error
      }
    }, 450);
  }

  async function startDownload() {
    const asset = state.status?.recommended_asset;
    if (!asset?.url) return;
    try {
      const res = await reqJson('/api/update/download', {
        asset_name: asset.name,
        url: asset.url,
        filename: asset.name,
        sha256: asset.sha256 || '',
        mirror_id: state.selectedMirror || state.status?.prefs?.preferred_mirror || 'auto',
      });
      if (state.status && res?.download) state.status.download = res.download;
      renderAll();
      startDownloadPolling();
    } catch (err) {
      showHint(err?.message || txt('启动下载失败', 'Failed to start download'));
    }
  }

  function openExternalLink(url) {
    if (!url) return;
    if (globalScope.apliotNative?.isNative && typeof globalScope.apliotNative.openExternal === 'function') {
      globalScope.apliotNative.openExternal(url).catch(() => {});
      return;
    }
    window.open(url, '_blank', 'noopener,noreferrer');
  }

  document.addEventListener('click', async ev => {
    const btn = ev.target?.closest?.('[data-vu-action]');
    if (!btn) return;
    const act = btn.dataset.vuAction;
    if (act === 'open-modal') {
      openUpdateModal({ refreshCheck: !state.status?.checked_at });
      return;
    }
    if (act === 'close-modal') {
      closeUpdateModal();
      return;
    }
    if (act === 'dismiss-banner') {
      if (state.status?.latest_version) state.toastClosedForVersion = state.status.latest_version;
      renderPushBanner();
      return;
    }
    if (act === 'dismiss-persist') {
      const skippedTag = state.status?.latest_tag || (state.status?.latest_version ? `v${state.status.latest_version}` : '');
      try {
        const res = await reqJson('/api/update/dismiss', { version: state.status?.latest_version || '' });
        state.status = res;
      } catch {}
      renderAll();
      showHint(txt(
        `已跳过${skippedTag ? ` ${skippedTag}` : ''} 弹窗，后续可点左下角更新图标或「设置」随时更新`,
        `Skipped${skippedTag ? ` ${skippedTag}` : ''} banner — click the bottom-left update button or Settings anytime`
      ));
      return;
    }
    if (act === 'check-now') {
      await checkNow(true);
      return;
    }
    if (act === 'probe-mirrors') {
      await probeNow();
      return;
    }
    if (act === 'select-mirror') {
      state.selectedMirror = btn.dataset.mirror || 'auto';
      renderUpdateModal();
      return;
    }
    if (act === 'set-pref-mirror') {
      const m = btn.dataset.mirror || 'auto';
      try {
        const res = await reqJson('/api/update/prefs', { preferred_mirror: m });
        state.status = res;
        state.selectedMirror = m === 'auto' ? '' : m;
        renderAll();
        showHint(txt(`默认下载节点已切换为 ${m}`, `Default mirror updated: ${m}`));
      } catch (err) {
        showHint(err?.message || txt('保存失败', 'Save failed'));
      }
      return;
    }
    if (act === 'start-download') {
      await startDownload();
      return;
    }
    if (act === 'cancel-download') {
      try {
        const res = await reqJson('/api/update/download/cancel', {});
        if (state.status && res?.download) state.status.download = res.download;
      } catch {}
      clearTimeout(_vuDownloadTimer);
      renderAll();
      return;
    }
    if (act === 'open-installer') {
      try {
        await reqJson('/api/update/open-installer', {
          path: state.status?.download?.file_path || '',
          reveal: btn.dataset.reveal === '1',
        });
      } catch (err) {
        showHint(err?.message || txt('无法打开安装包', 'Cannot open installer'));
      }
      return;
    }
    if (act === 'browser-download') {
      const ch = activeChannelObj();
      openExternalLink(ch?.url || state.status?.release_url);
      return;
    }
    if (act === 'open-release') {
      const url = state.status?.release_url || 'https://github.com/victor0210/veeco/releases';
      const wantExternal = Boolean(ev.metaKey || ev.ctrlKey);
      if (typeof globalScope.openWorkbenchLink === 'function') {
        globalScope.openWorkbenchLink(url, { external: wantExternal });
      } else {
        openExternalLink(url);
      }
      return;
    }
    if (act === 'copy-git-pull') {
      const cmd = 'git fetch --tags && git pull --ff-only';
      try {
        await navigator.clipboard.writeText(cmd);
        showHint(txt(`✓ 已复制：${cmd}`, `✓ Copied: ${cmd}`));
      } catch {
        showHint(cmd);
      }
    }
  });

  document.addEventListener('submit', async ev => {
    if (ev.target?.id !== 'vuCustomMirrorForm') return;
    ev.preventDefault();
    const input = document.getElementById('vuCustomMirrorInput');
    const raw = String(input?.value || '').trim();
    try {
      const res = await reqJson('/api/update/prefs', {
        custom_mirror: raw,
        ...(raw ? { preferred_mirror: 'custom' } : {}),
      });
      state.status = res;
      state.probes = null;
      if (raw) state.selectedMirror = 'custom';
      renderAll();
      showHint(raw ? txt('✓ 已保存自定义镜像', '✓ Custom mirror saved') : txt('✓ 已清除自定义镜像', '✓ Custom mirror cleared'));
    } catch (err) {
      showHint(err?.message || txt('自定义镜像无效', 'Invalid custom mirror'));
    }
  });

  globalScope.onVeecoOpenUpdateModal = function onVeecoOpenUpdateModal() {
    openUpdateModal({ refreshCheck: true });
  };
  globalScope.VeecoAppUpdate = {
    refreshStatus,
    checkNow,
    openModal: openUpdateModal,
    getState: () => state,
    visibleDownload,
  };

  function bootObserver() {
    const targets = [
      document.getElementById('appTitlebar'),
      document.getElementById('sidebar'),
      document.getElementById('mobileNav'),
      document.getElementById('settingsModalRoot'),
      document.getElementById('root'),
    ].filter(Boolean);
    if (targets.length && typeof MutationObserver === 'function') {
      const mo = new MutationObserver(mutations => {
        const hasExternal = mutations.some(m => {
          if (isOwnUpdateNode(m.target)) return false;
          if (m.type === 'childList') {
            const changed = [...m.addedNodes, ...m.removedNodes];
            if (changed.length && changed.every(n => isOwnUpdateNode(n))) return false;
          }
          return true;
        });
        if (hasExternal) scheduleMountSync();
      });
      for (const t of targets) {
        mo.observe(t, { childList: true, subtree: true, attributes: true, attributeFilter: ['hidden'] });
      }
    }
    const schedulePeriodic = (delayMs = 900) => {
      clearTimeout(_vuStatusTimer);
      _vuStatusTimer = setTimeout(async () => {
        await refreshStatus().catch(() => {});
        schedulePeriodic(state.status ? 10 * 60 * 1000 : 2500);
      }, delayMs);
    };
    schedulePeriodic(900);
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', bootObserver, { once: true });
  } else {
    bootObserver();
  }
})(typeof globalThis !== 'undefined' ? globalThis : window);
