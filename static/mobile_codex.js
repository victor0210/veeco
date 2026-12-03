'use strict';

let mcRouteTimer = null;

function encodeQrMatrix(text) {
  const bytes = new TextEncoder().encode(String(text || ''));
  // ISO 18004 EC Level L (Versions 1..8): [totalCodewords, ecPerBlock, numBlocks, alignmentCoords]
  const SPECS = [
    null,
    [26, 7, 1, []],
    [44, 10, 1, [6, 18]],
    [70, 15, 1, [6, 22]],
    [100, 20, 1, [6, 26]],
    [134, 26, 1, [6, 30]],
    [172, 18, 2, [6, 34]],
    [196, 20, 2, [6, 22, 38]],
    [242, 24, 2, [6, 24, 42]],
  ];
  let ver = 0;
  for (let v = 1; v < SPECS.length; v++) {
    const [tot, ec, nb] = SPECS[v];
    const dataBytes = tot - ec * nb;
    if (bytes.length <= dataBytes - 2) { ver = v; break; }
  }
  if (!ver) return null;
  const [totCw, ecPerBlock, numBlocks, align] = SPECS[ver];
  const dataCw = totCw - ecPerBlock * numBlocks;

  // GF(256) arithmetic (primitive poly 0x11d)
  const EXP = new Uint8Array(512);
  const LOG = new Uint8Array(256);
  let gf = 1;
  for (let i = 0; i < 255; i++) {
    EXP[i] = gf;
    LOG[gf] = i;
    gf <<= 1;
    if (gf & 0x100) gf ^= 0x11d;
  }
  for (let i = 255; i < 512; i++) EXP[i] = EXP[i - 255];
  const gfMul = (a, b) => (a === 0 || b === 0) ? 0 : EXP[LOG[a] + LOG[b]];

  // RS generator polynomial of degree ecPerBlock
  let gen = [1];
  for (let i = 0; i < ecPerBlock; i++) {
    const nxt = new Array(gen.length + 1).fill(0);
    const root = EXP[i];
    for (let j = 0; j < gen.length; j++) {
      nxt[j] ^= gen[j];
      nxt[j + 1] ^= gfMul(gen[j], root);
    }
    gen = nxt;
  }

  // Encode byte-mode bit stream -> data codewords
  const bits = [];
  const pushBits = (val, n) => { for (let i = n - 1; i >= 0; i--) bits.push((val >> i) & 1); };
  pushBits(0b0100, 4); // Byte mode
  pushBits(bytes.length, 8);
  for (const b of bytes) pushBits(b, 8);
  const maxBits = dataCw * 8;
  for (let i = 0; i < 4 && bits.length < maxBits; i++) bits.push(0);
  while (bits.length % 8 !== 0) bits.push(0);
  const dataBytes = [];
  for (let i = 0; i < bits.length; i += 8) {
    let v = 0;
    for (let b = 0; b < 8; b++) v = (v << 1) | bits[i + b];
    dataBytes.push(v);
  }
  const PAD = [0xec, 0x11];
  for (let p = 0; dataBytes.length < dataCw; p++) dataBytes.push(PAD[p & 1]);

  // Split blocks & compute ECC + interleave
  const blockLen = Math.floor(dataCw / numBlocks);
  const extra = dataCw % numBlocks;
  const dataBlocks = [];
  const ecBlocks = [];
  let off = 0;
  for (let b = 0; b < numBlocks; b++) {
    const len = blockLen + (b >= numBlocks - extra ? 1 : 0);
    const blk = dataBytes.slice(off, off + len);
    off += len;
    dataBlocks.push(blk);
    const msg = blk.concat(new Array(ecPerBlock).fill(0));
    for (let i = 0; i < blk.length; i++) {
      const coef = msg[i];
      if (coef !== 0) {
        for (let j = 1; j < gen.length; j++) msg[i + j] ^= gfMul(gen[j], coef);
      }
    }
    ecBlocks.push(msg.slice(blk.length));
  }
  const allCw = [];
  const maxBlockLen = blockLen + (extra ? 1 : 0);
  for (let i = 0; i < maxBlockLen; i++) {
    for (let b = 0; b < numBlocks; b++) if (i < dataBlocks[b].length) allCw.push(dataBlocks[b][i]);
  }
  for (let i = 0; i < ecPerBlock; i++) {
    for (let b = 0; b < numBlocks; b++) allCw.push(ecBlocks[b][i]);
  }
  const cwBits = [];
  for (const c of allCw) for (let b = 7; b >= 0; b--) cwBits.push((c >> b) & 1);

  // Matrix setup
  const size = ver * 4 + 17;
  const mat = Array.from({ length: size }, () => new Uint8Array(size));
  const isFn = Array.from({ length: size }, () => new Uint8Array(size));
  const setFn = (r, c, v) => {
    if (r >= 0 && r < size && c >= 0 && c < size) { mat[r][c] = v ? 1 : 0; isFn[r][c] = 1; }
  };
  const drawFinder = (r0, c0) => {
    for (let dr = -1; dr <= 7; dr++) {
      for (let dc = -1; dc <= 7; dc++) {
        const r = r0 + dr, c = c0 + dc;
        if (r < 0 || r >= size || c < 0 || c >= size) continue;
        const dist = Math.max(Math.abs(dr - 3), Math.abs(dc - 3));
        const dark = (dr >= 0 && dr <= 6 && dc >= 0 && dc <= 6) && (dist !== 2);
        setFn(r, c, dark ? 1 : 0);
      }
    }
  };
  drawFinder(0, 0);
  drawFinder(0, size - 7);
  drawFinder(size - 7, 0);

  for (let i = 8; i < size - 8; i++) {
    setFn(6, i, i % 2 === 0 ? 1 : 0);
    setFn(i, 6, i % 2 === 0 ? 1 : 0);
  }

  for (const ar of align) {
    for (const ac of align) {
      if ((ar === 6 && ac === 6) || (ar === 6 && ac === size - 7) || (ar === size - 7 && ac === 6)) continue;
      for (let dr = -2; dr <= 2; dr++) {
        for (let dc = -2; dc <= 2; dc++) {
          setFn(ar + dr, ac + dc, Math.max(Math.abs(dr), Math.abs(dc)) !== 1 ? 1 : 0);
        }
      }
    }
  }

  // Reserve format info cells, then lock mandatory dark module (4*ver+9, 8)
  for (let i = 0; i <= 8; i++) {
    if (i !== 6) { setFn(8, i, 0); setFn(i, 8, 0); }
  }
  for (let i = size - 8; i < size; i++) { setFn(8, i, 0); setFn(i, 8, 0); }
  setFn(4 * ver + 9, 8, 1);

  // Write 18-bit BCH version info for ver >= 7
  if (ver >= 7) {
    let vRem = ver << 12;
    for (let i = 17; i >= 12; i--) if ((vRem >> i) & 1) vRem ^= 0x1f25 << (i - 12);
    const vBits = (ver << 12) | vRem;
    for (let i = 0; i < 18; i++) {
      const bit = (vBits >> i) & 1;
      const a = Math.floor(i / 3), b = size - 11 + (i % 3);
      setFn(a, b, bit);
      setFn(b, a, bit);
    }
  }

  // Place data bits in upward/downward zigzag
  let bitIdx = 0;
  let up = true;
  for (let right = size - 1; right >= 1; right -= 2) {
    if (right === 6) right = 5;
    for (let k = 0; k < size; k++) {
      const r = up ? size - 1 - k : k;
      for (let dx = 0; dx < 2; dx++) {
        const c = right - dx;
        if (!isFn[r][c]) {
          mat[r][c] = bitIdx < cwBits.length ? cwBits[bitIdx] : 0;
          bitIdx++;
        }
      }
    }
    up = !up;
  }

  // Evaluate masks 0..7 and pick lowest penalty
  const maskPred = [
    (r, c) => (r + c) % 2 === 0,
    (r) => r % 2 === 0,
    (_, c) => c % 3 === 0,
    (r, c) => (r + c) % 3 === 0,
    (r, c) => (Math.floor(r / 2) + Math.floor(c / 3)) % 2 === 0,
    (r, c) => ((r * c) % 2 + (r * c) % 3) === 0,
    (r, c) => (((r * c) % 2 + (r * c) % 3) % 2) === 0,
    (r, c) => (((r + c) % 2 + (r * c) % 3) % 2) === 0,
  ];
  const applyFormat = (grid, m) => {
    const raw = (0b01 << 3) | m; // EC Level L = 01
    let rem = raw << 10;
    for (let i = 14; i >= 10; i--) if ((rem >> i) & 1) rem ^= 0x537 << (i - 10);
    const fmt = ((raw << 10) | rem) ^ 0x5412;
    // ISO 18004 places MSB (bit 14) at (8,0) and (size-1,8), down to LSB (bit 0) at (0,8) and (8,size-1)
    for (let i = 0; i < 6; i++) grid[8][i] = (fmt >> (14 - i)) & 1;
    grid[8][7] = (fmt >> 8) & 1;
    grid[8][8] = (fmt >> 7) & 1;
    grid[7][8] = (fmt >> 6) & 1;
    for (let i = 0; i < 6; i++) grid[5 - i][8] = (fmt >> (5 - i)) & 1;
    for (let i = 0; i < 7; i++) grid[size - 1 - i][8] = (fmt >> (14 - i)) & 1;
    for (let i = 0; i < 8; i++) grid[8][size - 8 + i] = (fmt >> (7 - i)) & 1;
  };
  const penalty = grid => {
    let score = 0;
    let dark = 0;
    for (let r = 0; r < size; r++) {
      let runC = 1, runR = 1;
      for (let c = 0; c < size; c++) {
        dark += grid[r][c];
        if (c > 0) {
          if (grid[r][c] === grid[r][c - 1]) runC++; else { if (runC >= 5) score += 3 + (runC - 5); runC = 1; }
          if (grid[c][r] === grid[c - 1][r]) runR++; else { if (runR >= 5) score += 3 + (runR - 5); runR = 1; }
        }
        if (r < size - 1 && c < size - 1) {
          const s = grid[r][c] + grid[r + 1][c] + grid[r][c + 1] + grid[r + 1][c + 1];
          if (s === 0 || s === 4) score += 3;
        }
      }
      if (runC >= 5) score += 3 + (runC - 5);
      if (runR >= 5) score += 3 + (runR - 5);
    }
    const pct = Math.abs((dark * 100) / (size * size) - 50);
    return score + Math.floor(pct / 5) * 10;
  };

  let bestGrid = null;
  let bestScore = Infinity;
  for (let m = 0; m < 8; m++) {
    const g = mat.map((row, r) => {
      const copy = new Uint8Array(row);
      for (let c = 0; c < size; c++) if (!isFn[r][c] && maskPred[m](r, c)) copy[c] ^= 1;
      return copy;
    });
    applyFormat(g, m);
    const sc = penalty(g);
    if (sc < bestScore) { bestScore = sc; bestGrid = g; }
  }
  return bestGrid;
}

window.renderQrCanvas = function renderQrCanvas(canvas, text) {
  if (!canvas || typeof canvas.getContext !== 'function') return false;
  const grid = encodeQrMatrix(text);
  if (!grid) return false;
  const n = grid.length;
  const quiet = 4;
  const totalMods = n + quiet * 2;
  const cssSize = Number(canvas.getAttribute('width') || canvas.clientWidth || 196);
  const dpr = Math.min(2, window.devicePixelRatio || 1);
  const modPx = Math.max(2, Math.floor((cssSize * dpr) / totalMods));
  const pxSize = modPx * totalMods;
  canvas.width = pxSize;
  canvas.height = pxSize;
  const ctx = canvas.getContext('2d');
  ctx.fillStyle = '#FFFFFF';
  ctx.fillRect(0, 0, pxSize, pxSize);
  ctx.fillStyle = '#09090B';
  for (let r = 0; r < n; r++) {
    for (let c = 0; c < n; c++) {
      if (grid[r][c]) {
        ctx.fillRect((c + quiet) * modPx, (r + quiet) * modPx, modPx, modPx);
      }
    }
  }
  return true;
};
window.__encodeQrMatrix = encodeQrMatrix;

const mobileCodexState = {
  drawerOpen: false,
  filter: 'all', // 'all' | 'terminal' | 'attention'
  sortMode: 'time', // 'time' | 'priority' | 'org'
  showArchived: false,
  collapsedGroups: new Set(),
  expandedArtifacts: new Set(),
  activePopover: '', // '' | 'homemenu' | 'attachmenu' | 'sessionmenu'
  popoverTaskId: '',
  prevNonComposePage: 'mhome',
  pairResult: null,
  compose: {
    line: '',
    agent: 'auto',
    modelParams: { model: '', effort: '', speed: '', context_window: '' },
    flow: 'brief',
    execMode: 'turbo', // 'turbo' | 'sandbox' | 'review'
    priority: 1,
    body: '',
    attachments: [],
    uploading: false,
    busy: false,
    draftKey: '',
    route: null,
    routeQuery: '',
    collabChoice: '',
  },
};

function isMobileViewport() {
  if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return false;
  return window.matchMedia('(max-width: 760px)').matches;
}

function terminalInfo() {
  const t = (typeof data !== 'undefined' && data?.terminal) || null;
  const host = (typeof location !== 'undefined' && location.hostname) ? location.hostname : '127.0.0.1';
  const agents = Array.isArray(t?.agents) ? t.agents : (Array.isArray(data?.agents) ? data.agents : []);
  const cu = t?.computer_use_enabled ?? Boolean(data?.computer_use?.enabled);
  return {
    hostname: t?.hostname || host,
    lan_ip: t?.lan_ip || '',
    display_addr: t?.display_addr || host || '本机终端',
    platform: t?.platform || 'darwin',
    agents,
    computer_use_enabled: Boolean(cu),
    artifacts_ready: t?.artifacts_ready !== false,
    lan_url: t?.lan_url || '',
    local_url: t?.local_url || '',
  };
}

function terminalDisplayAddr() {
  return terminalInfo().display_addr || 'Mac 终端';
}

function closeMobileOverlays(skipRender = false) {
  let changed = false;
  if (mobileCodexState.drawerOpen) {
    mobileCodexState.drawerOpen = false;
    changed = true;
  }
  if (mobileCodexState.activePopover) {
    mobileCodexState.activePopover = '';
    mobileCodexState.popoverTaskId = '';
    changed = true;
  }
  if (changed && !skipRender && typeof render === 'function') render();
  return changed;
}

function mobileFeedItems() {
  if (!data) return [];
  const rawTasks = scoped(data.tasks || []);
  const rawCands = scoped(data.candidates || []);
  const wantArch = mobileCodexState.showArchived;
  const out = [];

  for (const t of rawTasks) {
    const isArch = Boolean(t.archived_at);
    if (wantArch ? !isArch : isArch) continue;
    const isBlocked = t.status === 'blocked';
    const isReview = t.status === 'done' && !t.acked_at;
    const isWait = t.status === 'waiting' || t.status === 'paused';
    const isRunning = ['queued', 'running', 'publishing'].includes(t.status);
    const needsAttention = !isArch && (isBlocked || isReview || isWait);
    out.push({
      kind: 'task',
      id: t.id,
      title: t.title,
      line: t.line,
      lineLabel: lineName(t.line),
      status: t.status,
      priority: Number(t.priority ?? 1),
      ts: Number(t.delivered_at || t.updated || t.created || 0),
      needsAttention,
      isBlocked,
      isReview,
      isRunning,
      collabCount: Number(t.collab_count || 0),
      artifactsCount: Number(t.artifacts_count || 0),
      archivedAt: Number(t.archived_at || 0),
      tone: isArch ? 'muted' : (isBlocked ? 'warn' : (isRunning ? 'spin' : (isReview ? 'review' : (isWait ? 'muted' : 'ok')))),
    });
  }

  for (const c of rawCands) {
    const isArch = Boolean(c.archived_at);
    if (wantArch ? !isArch : isArch) continue;
    out.push({
      kind: 'candidate',
      id: c.id,
      title: c.title,
      line: c.line,
      lineLabel: lineName(c.line),
      status: 'candidate',
      priority: 2,
      ts: Number(c.created || 0),
      needsAttention: !isArch,
      isBlocked: false,
      isReview: false,
      isRunning: false,
      collabCount: 0,
      artifactsCount: 0,
      archivedAt: Number(c.archived_at || 0),
      tone: isArch ? 'muted' : 'cand',
    });
  }

  for (const th of scoped(data.agent_threads || [])) {
    if (!th || !th.id) continue;
    const isArch = Boolean(th.archived_at);
    if (wantArch ? !isArch : isArch) continue;
    if (!th.message_count && (!th.title || th.title === '新会话')) continue;
    out.push({
      kind: 'thread',
      id: th.id,
      title: th.title || '新会话',
      line: th.line || '',
      lineLabel: th.line ? lineName(th.line) : '对话',
      status: 'thread',
      priority: 1,
      ts: Number(th.updated || th.created || 0),
      needsAttention: false,
      isBlocked: false,
      isReview: false,
      isRunning: false,
      collabCount: 0,
      artifactsCount: 0,
      archivedAt: Number(th.archived_at || 0),
      tone: isArch ? 'muted' : 'ok',
    });
  }

  let filtered = out;
  if (mobileCodexState.filter === 'attention') {
    filtered = out.filter(x => x.needsAttention);
  }
  filtered.sort((a, b) => (b.ts - a.ts));
  return filtered;
}

function groupMobileItems(items) {
  const groupsList = [];
  const mode = mobileCodexState.showArchived ? 'archived' : mobileCodexState.sortMode;
  if (mode === 'archived') {
    if (items.length) groupsList.push({ id: 'archived', label: `已归档 (${items.length})`, items });
    return groupsList;
  }
  if (mode === 'priority') {
    const high = items.filter(x => x.needsAttention || x.priority >= 2);
    const norm = items.filter(x => !x.needsAttention && x.priority === 1);
    const low = items.filter(x => !x.needsAttention && x.priority <= 0);
    if (high.length) groupsList.push({ id: 'prio-high', label: '待处理与高优', items: high });
    if (norm.length) groupsList.push({ id: 'prio-norm', label: '普通队列', items: norm });
    if (low.length) groupsList.push({ id: 'prio-low', label: '低优先级', items: low });
    return groupsList;
  }
  if (mode === 'org') {
    const map = new Map();
    for (const l of (data?.lines || [])) map.set(l.id, { id: 'org-' + l.id, label: l.name, items: [] });
    for (const it of items) {
      if (!map.has(it.line)) map.set(it.line, { id: 'org-' + it.line, label: it.lineLabel || it.line, items: [] });
      map.get(it.line).items.push(it);
    }
    for (const g of map.values()) if (g.items.length) groupsList.push(g);
    return groupsList;
  }
  const nowSec = Math.floor(Date.now() / 1000);
  const d7 = [];
  const d30 = [];
  const older = [];
  for (const it of items) {
    const age = Math.max(0, nowSec - (it.ts || 0));
    if (age <= 7 * 86400) d7.push(it);
    else if (age <= 30 * 86400) d30.push(it);
    else older.push(it);
  }
  if (d7.length) groupsList.push({ id: 'past7', label: '过去 7 天', items: d7 });
  if (d30.length) groupsList.push({ id: 'past30', label: '过去 30 天', items: d30 });
  if (older.length) groupsList.push({ id: 'older', label: '更早', items: older });
  return groupsList;
}

function renderMobileRowRight(it) {
  if (it.archivedAt) {
    return `<span class="mc-row-meta"><span class="mc-row-tag">恢复</span></span>`;
  }
  const parts = [];
  if (it.kind === 'candidate') parts.push('<span class="mc-row-badge is-cand">待确认</span>');
  else if (it.kind === 'thread') parts.push('<span class="mc-row-tag">对话</span>');
  else if (it.isBlocked) parts.push('<span class="mc-row-badge is-warn">需处理</span>');
  else if (it.isReview) parts.push('<span class="mc-row-badge is-ok">新交付</span>');
  else if (it.isRunning) parts.push('<span class="mc-row-badge is-run">进行中</span>');
  if (it.collabCount > 0) parts.push(`<span class="mc-row-branch" title="存在协作关联">${ICONS.branch}</span>`);
  return parts.length ? `<span class="mc-row-meta">${parts.join('')}</span>` : '';
}

function mobileHomeView() {
  const term = terminalInfo();
  const items = mobileFeedItems();
  const grouped = groupMobileItems(items);
  const g = groups();
  const pendingGates = (data?.pending_workflow_gates || []).filter(x => !line || !x.line || x.line === line);
  const attentionCount = (data?.candidates || []).filter(c => !c.archived_at && (!line || c.line === line)).length
    + pendingGates.length
    + (data?.tasks || []).filter(t => !t.archived_at && (!line || t.line === line) && (t.status === 'blocked' || (t.status === 'waiting' && (t.reason === 'plan_confirm' || t.reason === 'agent_question')))).length;
  const activeRunCount = (data?.tasks || []).filter(t => !t.archived_at && ['queued', 'running', 'publishing'].includes(t.status)).length;
  const filterVal = mobileCodexState.filter;

  const listHtml = grouped.length
    ? grouped.map(grp => {
        const collapsed = mobileCodexState.collapsedGroups.has(grp.id);
        const rowsHtml = collapsed ? '' : grp.items.map(it => {
          const actCmd = it.archivedAt ? 'unarchive' : 'session';
          const actKey = `${it.kind}:${it.id}`;
          return `<button type="button" class="mc-feed-row" data-cmd="${actCmd}" data-key="${esc(actKey)}">`+
            `<span class="mc-row-left"><span class="mc-row-title truncate">${esc(it.title)}</span></span>`+
            `${renderMobileRowRight(it)}`+
          `</button>`;
        }).join('');
        return `<section class="mc-group">`+
          `<button type="button" class="mc-group-head" data-cmd="mgroup" data-key="${esc(grp.id)}" aria-expanded="${!collapsed}">`+
            `<span>${esc(grp.label)}</span>${collapsed ? ICONS.chevronRight : ICONS.chevronDown}`+
          `</button>`+
          (collapsed ? '' : `<div class="mc-group-list">${rowsHtml}</div>`)+
        `</section>`;
      }).join('')
    : `<div class="mc-empty">`+
        `<strong>${mobileCodexState.showArchived ? '没有已归档任务' : (filterVal === 'attention' ? '暂无待拍板或停靠事项' : '当前工作台还没有任务')}</strong>`+
        `<p>连接 ${esc(term.display_addr)} 后，点下方输入框即可直接派活或交办。</p>`+
        `<button type="button" class="mc-empty-btn" data-cmd="mopencompose">新建任务</button>`+
      `</div>`;

  const termBarHtml = filterVal === 'terminal'
    ? `<div class="mc-term-card">`+
        `<div class="mc-term-card-main">`+
          `<span class="mc-term-card-title">${ICONS.laptop}<span>${esc(term.display_addr)}</span><i class="mc-term-pulse ${activeRunCount ? 'is-live' : ''}" aria-hidden="true"></i></span>`+
          `<small>${esc(term.hostname)} · 在线引擎 ${esc((term.agents || []).map(a => names[a] || a).join(' / ') || '本机')}${term.computer_use_enabled ? ' · Cua 就绪' : ''}</small>`+
        `</div>`+
        `<button type="button" class="mc-ghost-pill" data-cmd="mpairsheet">连接与配对</button>`+
      `</div>`
    : '';

  return `<div class="mc-page mc-home-page">`+
    `<header class="mc-topbar">`+
      `<button type="button" class="mc-circle-btn" data-cmd="mopendrawer" aria-label="打开菜单">${ICONS.mcMenu}</button>`+
      `<button type="button" class="mc-title-btn ${mobileCodexState.activePopover === 'homemenu' ? 'is-open' : ''}" data-cmd="mhomemenu" aria-haspopup="menu" aria-expanded="${mobileCodexState.activePopover === 'homemenu'}">`+
        `<span>${mobileCodexState.showArchived ? '已归档' : (line ? esc(lineName(line)) : 'Veeco')}</span>`+
        `${ICONS.chevronDown}`+
      `</button>`+
      `<button type="button" class="mc-circle-btn" data-cmd="jump" aria-label="搜索任务与页面">${ICONS.search}</button>`+
    `</header>`+
    `<div class="mc-filter-bar" role="tablist" aria-label="任务筛选">`+
      `<button type="button" class="mc-filter-pill ${filterVal === 'all' ? 'is-active' : ''}" data-cmd="mhomefilter" data-key="all">全部</button>`+
      `<button type="button" class="mc-filter-pill ${filterVal === 'terminal' ? 'is-active' : ''}" data-cmd="mhomefilter" data-key="terminal">`+
        `<i class="mc-term-pulse ${activeRunCount ? 'is-live' : ''}" aria-hidden="true"></i>`+
        `${ICONS.laptop}<span>${esc(term.display_addr)}</span>`+
      `</button>`+
      (attentionCount ? `<button type="button" class="mc-filter-pill ${filterVal === 'attention' ? 'is-active' : ''}" data-cmd="mhomefilter" data-key="attention"><i class="mc-att-dot" aria-hidden="true"></i><span>待拍板 (${attentionCount})</span></button>` : '')+
      `<button type="button" class="mc-filter-pill" data-cmd="mode" data-key="office">${ICONS.office}<span>办公室${activeRunCount ? ` (${activeRunCount})` : ''}</span></button>`+
    `</div>`+
    `<div class="mc-feed-scroll">${termBarHtml}${listHtml}</div>`+
    `<div class="mc-home-dock-wrap">`+
      `<div class="mc-home-dock">`+
        `<button type="button" class="mc-dock-plus" data-cmd="mattachmenu" data-key="home" aria-label="添加或快捷交办">${ICONS.plus}</button>`+
        `<button type="button" class="mc-dock-prompt" data-cmd="mopencompose">向 Veeco 提问或派活</button>`+
        `<button type="button" class="mc-dock-right" data-cmd="page" data-key="agent" title="打开对话助手" aria-label="对话助手">${ICONS.chat}</button>`+
      `</div>`+
    `</div>`+
  `</div>`;
}

function ensureComposeDefaults() {
  const cmp = mobileCodexState.compose;
  const lines = data?.lines || [];
  if (!cmp.line || !lines.some(x => x.id === cmp.line)) {
    cmp.line = line || (typeof defaultFallbackLine === 'function' ? defaultFallbackLine() : 'personal');
  }
  if (!cmp.draftKey) cmp.draftKey = crypto.randomUUID();
  return cmp;
}

function mobileComposeAgentOptions(avail, selectedAgent) {
  const layout = typeof activeOfficeLayout === 'function' ? activeOfficeLayout() : {};
  const rMeta = typeof routingAutoSummary === 'function' ? routingAutoSummary() : { effective: false, summary: '', shortBadge: '' };
  const modelEntries = typeof enabledModelAgentEntries === 'function' ? enabledModelAgentEntries() : [];
  return [
    { value: 'auto', label: rMeta.effective ? `自动调度 · ${rMeta.summary}` : '自动调度', shortLabel: rMeta.effective ? `自动 · ${rMeta.shortBadge}` : '自动调度 (Auto)', badge: rMeta.effective ? '角色分工' : '推荐', badgeTone: 'accent', icon: 'spark', selected: selectedAgent === 'auto', disabled: false },
    { value: 'antigravity', label: `${layout.profiles?.antigravity?.alias || 'Antigravity'}${avail.antigravity ? '' : ' (未配置)'}`, shortLabel: layout.profiles?.antigravity?.alias || 'Antigravity', badge: avail.antigravity ? '' : '未配置', dot: avail.antigravity ? 'ok' : 'off', selected: selectedAgent === 'antigravity', disabled: !avail.antigravity },
    { value: 'codex', label: `${layout.profiles?.codex?.alias || 'Codex'}${avail.codex ? '' : ' (未配置)'}`, shortLabel: layout.profiles?.codex?.alias || 'Codex', badge: avail.codex ? '' : '未配置', dot: avail.codex ? 'ok' : 'off', selected: selectedAgent === 'codex', disabled: !avail.codex },
    { value: 'claude', label: `${layout.profiles?.claude?.alias || 'Claude Code'}${avail.claude ? '' : ' (未配置)'}`, shortLabel: layout.profiles?.claude?.alias || 'Claude Code', badge: avail.claude ? '' : '未配置', dot: avail.claude ? 'ok' : 'off', selected: selectedAgent === 'claude', disabled: !avail.claude },
    { value: 'local', label: `${layout.profiles?.local?.alias || 'Local 本机'} (归档)`, shortLabel: 'Local 本机', badge: '', dot: 'muted', selected: selectedAgent === 'local', disabled: false },
    ...(avail.deepseek ? [{ value: 'deepseek', label: layout.profiles?.deepseek?.alias || 'DeepSeek', shortLabel: 'DeepSeek', badge: '', dot: 'ok', selected: selectedAgent === 'deepseek', disabled: false }] : []),
    ...modelEntries.map(p => ({
      value: p.agent_id,
      label: `${p.label} · ${p.model}`,
      shortLabel: p.label,
      badge: '',
      dot: 'ok',
      selected: selectedAgent === p.agent_id,
      disabled: false,
    })),
  ];
}

function renderMcCollabBarHtml() {
  const r = mobileCodexState.compose.route;
  if (!r || r.decision === 'independent' || !r.top_match) return '';
  const m = r.top_match;
  const rec = r.decision;
  const choice = mobileCodexState.compose.collabChoice || rec;
  const labels = {
    merge_into: '建议并入进行中任务',
    parallel_shared: '发现同线关联上下文',
    sequence_conflict: '检测到同文件写冲突',
    independent: '独立开工',
  };
  const choices = [
    rec === 'merge_into' ? ['merge_into', '并入当前任务'] : ['parallel_shared', '共享上下文并行'],
    rec === 'sequence_conflict' ? ['sequence_conflict', '完成后自动接力'] : null,
    ['independent', '独立新建'],
  ].filter(Boolean);
  return `<div class="mc-collab-bar">`+
    `<div class="mc-collab-top">`+
      `<span class="omni-collab-tag">${esc(labels[rec] || '协作建议')}</span>`+
      `<span class="mc-collab-title truncate">${esc(m.title || '')}</span>`+
    `</div>`+
    `<div class="omni-collab-pills">`+
      choices.map(([val, text]) => `<button type="button" class="omni-collab-pill ${choice === val ? 'is-active' : ''}" data-mc-collab="${val}">${esc(text)}</button>`).join('')+
    `</div>`+
  `</div>`;
}

function updateMcCollabSlotDom() {
  if (typeof document === 'undefined') return;
  const slot = document.getElementById('mcCollabSlot');
  if (slot) slot.innerHTML = renderMcCollabBarHtml();
}

function scheduleMobileRoutePreview() {
  clearTimeout(mcRouteTimer);
  const cmp = ensureComposeDefaults();
  const draft = String(cmp.body || '').trim();
  const isLocal = cmp.agent === 'local' || cmp.flow === 'archive';
  if (draft.length < 4 || isLocal) {
    if (cmp.route || cmp.collabChoice) {
      cmp.route = null;
      cmp.collabChoice = '';
      cmp.routeQuery = '';
      updateMcCollabSlotDom();
    }
    return;
  }
  const targetLine = cmp.line || 'personal';
  const firstLine = draft.split(/\r?\n/)[0].replace(/^[#*\-\s]+/, '').trim();
  const qKey = `${targetLine}|${cmp.agent}|${draft}`;
  if (qKey === cmp.routeQuery && cmp.route) return;
  mcRouteTimer = setTimeout(async () => {
    try {
      const res = await api('/api/collab/route-preview', {
        line: targetLine,
        title: firstLine.slice(0, 60),
        body: draft,
        flow: isLocal ? 'archive' : 'auto',
        agent: cmp.agent || 'auto',
      });
      if (String(mobileCodexState.compose.body || '').trim() !== draft) return;
      mobileCodexState.compose.routeQuery = qKey;
      mobileCodexState.compose.route = res;
      if (!res || res.decision === 'independent') mobileCodexState.compose.collabChoice = '';
      updateMcCollabSlotDom();
    } catch {}
  }, 360);
}

function mobileComposeView() {
  const cmp = ensureComposeDefaults();
  const term = terminalInfo();
  const avail = typeof engineAvailability === 'function' ? engineAvailability() : {};
  const isLocal = cmp.agent === 'local';
  const curFlow = isLocal ? 'archive' : (cmp.flow || 'brief');
  const cu = typeof computerUseCaps === 'function' ? computerUseCaps() : { enabled: false };
  const modeMeta = {
    review: { icon: ICONS.hand, cls: 'is-review', title: '审批模式：先存待确认（点击切换）' },
    plan: { icon: ICONS.list, cls: 'is-plan', title: '审批模式：先规划确认（点击切换）' },
    sandbox: { icon: ICONS.shield, cls: 'is-sandbox', title: '审批模式：沙盒只读（点击切换）' },
    turbo: { icon: ICONS.shieldAlert, cls: 'is-turbo', title: '审批模式：确认后自动推进（点击切换）' },
  }[cmp.execMode || 'turbo'] || { icon: ICONS.shield, cls: 'is-turbo', title: '审批模式' };

  const termOpts = [
    { value: 'host', label: `${term.display_addr} (${term.hostname})`, shortLabel: term.display_addr, badge: '在线', badgeTone: 'accent', icon: 'laptop', desc: term.lan_url || term.local_url || '当前连接主机', selected: true },
    { value: '__pair__', label: '切换或配对桌面终端…', badge: '配对码', icon: 'link', desc: '查看连接地址或绑定另一台设备', selected: false },
  ];
  const lineOpts = (data?.lines || []).map(l => ({
    value: l.id,
    label: l.name,
    dot: typeof orgDotClass === 'function' ? orgDotClass(l.id) : 'personal',
    selected: cmp.line === l.id,
  }));
  const agentOpts = mobileComposeAgentOptions(avail, cmp.agent || 'auto');
  const prioOpts = typeof priorityPickerOptions === 'function' ? priorityPickerOptions(cmp.priority ?? 1) : [];
  const atts = cmp.attachments || [];

  return `<div class="mc-page mc-compose-page">`+
    `<header class="mc-compose-head">`+
      `<button type="button" class="mc-circle-btn" data-cmd="mback" aria-label="返回">${ICONS.back}</button>`+
      `<button type="button" class="mc-ghost-pill" data-cmd="new">完整表单</button>`+
    `</header>`+
    `<div class="mc-compose-spacer"></div>`+
    `<div class="mc-compose-body">`+
      `<div class="mc-ctx-stack">`+
        `<div class="mc-ctx-row">${richPicker({ id: 'mcCtxTerminal', title: '连接终端', ariaLabel: '选择连接终端', layout: 'detailed', extraClass: 'select-pill-mc-ctx', btnClass: 'mc-ctx-btn', options: termOpts })}</div>`+
        `<div class="mc-ctx-row">${richPicker({ id: 'mcCtxLine', title: '项目上下文', ariaLabel: '项目上下文', layout: 'compact', extraClass: 'select-pill-mc-ctx', btnClass: 'mc-ctx-btn', options: lineOpts })}</div>`+
        `<div class="mc-ctx-row">${typeof renderExecCascadePicker === 'function'
          ? renderExecCascadePicker({ id: 'mcCtxAgent', scope: 'mobile', agentId: cmp.agent || 'auto', modelParams: cmp.modelParams, useLogos: true, extraClass: 'select-pill-mc-ctx', btnClass: 'mc-ctx-btn', includeLocal: true })
          : richPicker({ id: 'mcCtxAgent', title: '执行引擎', ariaLabel: '选择执行引擎', layout: 'detailed', extraClass: 'select-pill-mc-ctx', btnClass: 'mc-ctx-btn', options: agentOpts })}</div>`+
      `</div>`+
      `<form id="mcComposeForm" class="mc-compose-card">`+
        (atts.length || cmp.uploading ? `<div class="mc-att-strip">`+
          atts.map(a => `<div class="mc-att-item"><img src="${esc(a.url)}" alt="${esc(a.filename || '图片')}"><button type="button" class="mc-att-rm" data-cmd="mremovepic" data-key="${esc(a.id)}" aria-label="移除图片">×</button></div>`).join('')+
          (cmp.uploading ? '<span class="mc-att-loading">上传中…</span>' : '')+
        `</div>` : '')+
        `<div id="mcCollabSlot">${renderMcCollabBarHtml()}</div>`+
        `<textarea id="mcComposeInput" name="body" rows="2" data-slash-input="1" placeholder="向 ${esc(term.display_addr)} 提问、输入 / 用快捷模式，或下达任务…" ${cmp.busy ? 'disabled' : ''}>${esc(cmp.body)}</textarea>`+
        `<div class="mc-compose-bar">`+
          `<div class="mc-compose-tools">`+
            `<button type="button" class="mc-tool-btn" data-cmd="mattachmenu" data-key="compose" aria-label="添加附件">${ICONS.plus}</button>`+
            `<button type="button" class="mc-tool-btn ${modeMeta.cls}" data-cmd="mapprovalsheet" title="${esc(modeMeta.title)}" aria-label="选择操作审批方式">${modeMeta.icon}</button>`+
          `</div>`+
          `<div class="mc-compose-tools">`+
            `${richPicker({ id: 'mcComposePrio', title: '调度优先级', ariaLabel: '调度优先级', layout: 'detailed', align: 'right', extraClass: 'select-pill-mc-prio', btnClass: 'mc-prio-btn', options: prioOpts })}`+
            `<button type="submit" id="mcComposeSend" class="mc-send-btn" ${cmp.busy || cmp.uploading ? 'disabled' : ''} aria-label="发送任务">${ICONS.send}</button>`+
          `</div>`+
        `</div>`+
      `</form>`+
    `</div>`+
  `</div>`;
}

function renderMobileDrawerHtml() {
  const g = groups();
  const activeCount = (data?.tasks || []).filter(t => !t.archived_at && ['queued', 'running', 'publishing'].includes(t.status)).length;
  const pendingGates = (data?.pending_workflow_gates || []).filter(x => !line || !x.line || x.line === line);
  const waitingAppr = (data?.tasks || []).filter(t => !t.archived_at && (!line || t.line === line) && t.status === 'waiting' && (t.reason === 'plan_confirm' || t.reason === 'agent_question'));
  const todoCount = g.candidates.length + pendingGates.length + g.blocked.length + waitingAppr.length;
  const isDark = currentTheme() === 'dark';
  const navItems = [
    { label: '任务列表', cmd: 'mhome', key: '', icon: ICONS.list, active: page === 'mhome' && !mobileCodexState.showArchived },
    { label: '像素办公室', cmd: 'page', key: 'office', icon: ICONS.office, active: page === 'office', dot: activeCount > 0 },
    { label: '我的工作流', cmd: 'page', key: 'workflow', icon: ICONS.branch, active: page === 'workflow' },
    { label: '皮肤市场', cmd: 'page', key: 'skins', icon: ICONS.palette, active: page === 'skins' },
    { label: '对话助手', cmd: 'page', key: 'agent', icon: ICONS.chat, active: page === 'agent' },
    { label: '我的待办', cmd: 'page', key: 'today', icon: ICONS.inbox, active: page === 'today', count: todoCount },
    { label: '长期目标', cmd: 'page', key: 'projects', icon: ICONS.target, active: page === 'projects', count: (data?.goals || []).filter(gl => gl.status === 'blocked' || gl.status === 'review').length },
    { label: '产物文件库', cmd: 'artifacts', key: '', icon: ICONS.folder, active: false },
    { label: '定时任务', cmd: 'page', key: 'schedules', icon: ICONS.calendarCheck, active: page === 'schedules' },
    { label: 'Skills', cmd: 'page', key: 'skills', icon: ICONS.skills, active: page === 'skills' },
    { label: '知识库', cmd: 'page', key: 'knowledge', icon: ICONS.book, active: page === 'knowledge' },
    { label: '用量', cmd: 'page', key: 'usage', icon: ICONS.barChart, active: page === 'usage' },
    { label: '接入与终端', cmd: 'page', key: 'settings', icon: ICONS.settings, active: page === 'settings' },
  ];

  const pinnedEntries = [
    ...(data?.lines || []).filter(l => Number(l.pinned_at || 0) > 0).map(l => ({ kind: 'line', cmd: 'org', key: l.id, title: l.name, icon: ICONS.folder, pinnedAt: Number(l.pinned_at || 0) })),
    ...(data?.tasks || []).filter(t => !t.archived_at && Number(t.pinned_at || 0) > 0).map(t => ({ kind: 'task', cmd: 'session', key: `task:${t.id}`, title: t.title, icon: ICONS.inbox, pinnedAt: Number(t.pinned_at || 0) })),
    ...(data?.candidates || []).filter(c => !c.archived_at && Number(c.pinned_at || 0) > 0).map(c => ({ kind: 'candidate', cmd: 'session', key: `candidate:${c.id}`, title: c.title, icon: ICONS.inbox, pinnedAt: Number(c.pinned_at || 0) })),
    ...(data?.agent_threads || []).filter(t => !t.archived_at && Number(t.pinned_at || 0) > 0).map(t => ({ kind: 'thread', cmd: 'thread', key: t.id, title: t.title, icon: ICONS.chat, pinnedAt: Number(t.pinned_at || 0) })),
  ].sort((a, b) => (b.pinnedAt - a.pinnedAt));
  const pinnedHtml = pinnedEntries.length
    ? `<div class="mc-drawer-sec-label">置顶</div><div class="mc-drawer-pinned">${pinnedEntries.map(p =>
      `<button type="button" class="mc-drawer-recent-row mc-drawer-pin-row" data-cmd="${p.cmd}" data-key="${esc(p.key)}">${p.icon}<span class="truncate">${esc(p.title)}</span></button>`
    ).join('')}</div><div class="mc-drawer-sep"></div>`
    : '';

  const recentFeed = [
    ...mobileFeedItems().filter(x => !x.archivedAt).map(it => ({ cmd: 'session', key: it.kind + ':' + it.id, title: it.title, ts: Number(it.ts || 0) })),
    ...(data?.agent_threads || []).filter(t => !t.archived_at).map(t => ({ cmd: 'thread', key: t.id, title: t.title, ts: Number(t.updated || t.created || 0) })),
  ].sort((a, b) => (b.ts - a.ts));
  const recentTasks = recentFeed.slice(0, 6);
  const recentHtml = recentTasks.map(it =>
    `<button type="button" class="mc-drawer-recent-row" data-cmd="${it.cmd}" data-key="${esc(it.key)}"><span class="truncate">${esc(it.title)}</span></button>`
  ).join('') + (recentFeed.length > 6 ? `<button type="button" class="mc-drawer-more" data-cmd="mhome">查看全部…</button>` : '');

  return `<div class="mc-drawer-backdrop" data-cmd="mclosedrawer" aria-hidden="true"></div>`+
    `<aside class="mc-drawer-panel" role="dialog" aria-label="Veeco 移动菜单">`+
      `<div class="mc-drawer-head">`+
        `<span class="mc-drawer-brand">${ICONS.logo}<span>Veeco</span></span>`+
        `<button type="button" class="mc-circle-btn" data-cmd="jump" aria-label="快速搜索">${ICONS.search}</button>`+
      `</div>`+
      `<div class="mc-drawer-scroll">`+
        `<nav class="mc-drawer-nav">`+
          navItems.map(n => `<button type="button" class="mc-drawer-nav-item ${n.active ? 'is-active' : ''}" data-cmd="${n.cmd}" data-key="${esc(n.key)}">`+
            `<span class="mc-drawer-nav-lead">${n.icon}<span>${esc(n.label)}</span></span>`+
            `${n.dot ? '<i class="mc-drawer-dot" aria-hidden="true"></i>' : (n.count ? `<span class="mc-drawer-badge">${n.count}</span>` : '')}`+
          `</button>`).join('')+
        `</nav>`+
        `<div class="mc-drawer-sep"></div>`+
        pinnedHtml+
        `<div class="mc-drawer-sec-label">最近</div>`+
        `<div class="mc-drawer-recents">${recentHtml || '<div class="mc-drawer-empty">暂无最近会话</div>'}</div>`+
      `</div>`+
      `<div class="mc-drawer-foot">`+
        `<button type="button" class="mc-drawer-cta" data-cmd="mopencompose">${ICONS.compose}<span>新建任务</span></button>`+
        `<div class="mc-drawer-foot-icons">`+
          `<button type="button" class="mc-circle-btn" data-cmd="toggletheme" aria-label="${isDark ? '切换浅色模式' : '切换暗色模式'}">${isDark ? ICONS.sun : ICONS.moon}</button>`+
          `<button type="button" class="mc-circle-btn" data-cmd="mpairsheet" title="桌面终端与配对" aria-label="桌面终端与配对">${ICONS.laptop}</button>`+
        `</div>`+
      `</div>`+
    `</aside>`;
}

function renderMobilePopMenuHtml() {
  const kind = mobileCodexState.activePopover;
  if (!kind) return '';
  let content = '';
  let posCls = 'is-top-center';

  if (kind === 'homemenu') {
    posCls = 'is-top-center';
    const sm = mobileCodexState.sortMode;
    const archCount = (data?.tasks || []).filter(t => t.archived_at).length + (data?.candidates || []).filter(c => c.archived_at).length;
    content =
      `<button type="button" class="mc-pop-item ${sm === 'priority' ? 'is-selected' : ''}" data-cmd="mhomesort" data-key="priority">${ICONS.alert}<span>优先级</span><span class="mc-pop-check">${sm === 'priority' ? ICONS.check : ''}</span></button>`+
      `<button type="button" class="mc-pop-item ${sm === 'org' ? 'is-selected' : ''}" data-cmd="mhomesort" data-key="org">${ICONS.folder}<span>按组织线</span><span class="mc-pop-check">${sm === 'org' ? ICONS.check : ''}</span></button>`+
      `<button type="button" class="mc-pop-item ${sm === 'time' ? 'is-selected' : ''}" data-cmd="mhomesort" data-key="time">${ICONS.clock}<span>按时间倒序排列</span><span class="mc-pop-check">${sm === 'time' ? ICONS.check : ''}</span></button>`+
      `<div class="mc-pop-sep"></div>`+
      `<div class="mc-pop-sec-label">管理</div>`+
      `<button type="button" class="mc-pop-item ${mobileCodexState.showArchived ? 'is-selected' : ''}" data-cmd="mtogglearch">${ICONS.archive}<span>已归档任务${archCount ? ` (${archCount})` : ''}</span><span class="mc-pop-check">${mobileCodexState.showArchived ? ICONS.check : ''}</span></button>`+
      `<button type="button" class="mc-pop-item" data-cmd="mpairsheet">${ICONS.link}<span>添加连接 / 终端</span></button>`+
      `<button type="button" class="mc-pop-item" data-cmd="page" data-key="settings">${ICONS.settings}<span>设置</span></button>`;
  } else if (kind === 'attachmenu') {
    posCls = 'is-bottom-left';
    const isTaskSess = page === 'session' && sessionTarget?.kind === 'task' && sessionTarget?.id;
    content =
      `<button type="button" class="mc-pop-item" data-cmd="mpickmedia" data-key="camera">${ICONS.camera}<span>拍照</span></button>`+
      `<button type="button" class="mc-pop-item" data-cmd="mpickmedia" data-key="photo">${ICONS.image}<span>照片</span></button>`+
      (isTaskSess
        ? `<button type="button" class="mc-pop-item" data-cmd="mpickmedia" data-key="taskfile">${ICONS.paperclip}<span>上传文件到任务</span></button>`
        : `<button type="button" class="mc-pop-item" data-cmd="mpickmedia" data-key="form">${ICONS.sliders}<span>完整表单交办</span></button>`);
  } else if (kind === 'sessionmenu') {
    posCls = 'is-top-right';
    const tid = mobileCodexState.popoverTaskId || sessionTarget?.id || '';
    const t = data?.tasks?.find(x => x.id === tid);
    const c = data?.candidates?.find(x => x.id === tid);
    const kindItem = t ? 'task' : (c ? 'candidate' : '');
    const items = [];
    if (kindItem) {
      const targetObj = t || c;
      if (targetObj && !targetObj.archived_at) {
        const isPinnedObj = Boolean(targetObj.pinned_at);
        items.push(`<button type="button" class="mc-pop-item" data-cmd="togglepin" data-key="${esc(kindItem + ':' + tid)}">${isPinnedObj ? ICONS.pinOff : ICONS.pin}<span>${isPinnedObj ? '取消置顶' : '置顶'}</span></button>`);
      }
      items.push(`<button type="button" class="mc-pop-item" data-cmd="mviewoffice" data-key="${esc(kindItem + ':' + tid)}">${ICONS.office}<span>在像素办公室查看</span></button>`);
    }
    items.push(`<button type="button" class="mc-pop-item" data-cmd="artifacts">${ICONS.folder}<span>产物文件库</span></button>`);
    if (t) {
      if (['paused', 'waiting', 'blocked'].includes(t.status)) {
        items.push(`<button type="button" class="mc-pop-item" data-cmd="msesact" data-key="resume">${ICONS.play}<span>恢复执行</span></button>`);
      } else if (!['done', 'paused', 'waiting', 'blocked'].includes(t.status)) {
        items.push(`<button type="button" class="mc-pop-item" data-cmd="msesact" data-key="pause">${ICONS.pause}<span>暂停后续动作</span></button>`);
      }
      if (t.status !== 'done') {
        items.push(`<button type="button" class="mc-pop-item" data-cmd="msesact" data-key="priority">${ICONS.sliders}<span>调整优先级</span></button>`);
      }
      items.push(`<button type="button" class="mc-pop-item" data-cmd="schedfromsession" data-key="task:${esc(t.id)}">${ICONS.calendarCheck}<span>创建定时任务</span></button>`);
      if (t.status === 'done') {
        items.push(`<button type="button" class="mc-pop-item" data-cmd="sessiontrace" data-key="${esc(t.id)}">${ICONS.clock}<span>执行与验收过程</span></button>`);
        items.push(`<button type="button" class="mc-pop-item" data-cmd="msesact" data-key="copy">${ICONS.copy}<span>复制交付正文</span></button>`);
        items.push(`<button type="button" class="mc-pop-item" data-cmd="msesact" data-key="download">${ICONS.download}<span>下载 .md</span></button>`);
        items.push(`<button type="button" class="mc-pop-item" data-cmd="msesact" data-key="feedback">${ICONS.feedback}<span>记录使用反馈</span></button>`);
      }
      if (t.archived_at) {
        items.push(`<button type="button" class="mc-pop-item" data-cmd="unarchive" data-key="task:${esc(t.id)}">${ICONS.restore}<span>恢复显示</span></button>`);
      } else if (['done', 'blocked', 'paused', 'waiting'].includes(t.status)) {
        items.push(`<button type="button" class="mc-pop-item" data-cmd="archive" data-key="task:${esc(t.id)}">${ICONS.archive}<span>归档任务</span></button>`);
      }
      const isLiveTask = ['running', 'queued', 'publishing', 'remote'].includes(t.status);
      items.push(`<div class="mc-pop-sep" role="separator"></div>`);
      items.push(`<button type="button" class="mc-pop-item is-danger" data-cmd="deleteitem" data-key="task:${esc(t.id)}">${ICONS.trash}<span>${isLiveTask ? '中止并删除任务' : '删除任务'}</span></button>`);
    } else if (c) {
      items.push(`<div class="mc-pop-sep" role="separator"></div>`);
      items.push(`<button type="button" class="mc-pop-item is-danger" data-cmd="deleteitem" data-key="candidate:${esc(c.id)}">${ICONS.trash}<span>删除待确认项</span></button>`);
    }
    content = items.join('');
  }

  return `<div class="mc-menu-backdrop" data-cmd="mclosepop" aria-hidden="true"></div>`+
    `<div class="mc-pop-menu ${posCls}" role="menu">${content}</div>`;
}

function ensureMobileUploadInputs() {
  if (typeof document === 'undefined') return;
  if (!document.getElementById('mcPhotoInput')) {
    const inp = document.createElement('input');
    inp.id = 'mcPhotoInput';
    inp.type = 'file';
    inp.accept = 'image/png,image/jpeg,image/webp,image/gif';
    inp.multiple = true;
    inp.hidden = true;
    document.body.appendChild(inp);
  }
  if (!document.getElementById('mcCameraInput')) {
    const cam = document.createElement('input');
    cam.id = 'mcCameraInput';
    cam.type = 'file';
    cam.accept = 'image/*';
    cam.setAttribute('capture', 'environment');
    cam.hidden = true;
    document.body.appendChild(cam);
  }
}

function renderMobileDrawer() {
  if (typeof document === 'undefined') return;
  ensureMobileUploadInputs();
  const host = document.getElementById('mobileDrawerRoot');
  const isMob = isMobileViewport() || page === 'mhome' || page === 'mcompose';
  document.body.classList.toggle('mc-drawer-open', Boolean(isMob && mobileCodexState.drawerOpen));
  if (!host) return;
  if (!data || !isMob || (!mobileCodexState.drawerOpen && !mobileCodexState.activePopover)) {
    host.hidden = true;
    host.innerHTML = '';
    return;
  }
  host.hidden = false;
  host.innerHTML = (mobileCodexState.drawerOpen ? renderMobileDrawerHtml() : '') + renderMobilePopMenuHtml();
}

function openMcApprovalSheet() {
  closeMobileOverlays(true);
  const cmp = ensureComposeDefaults();
  const cur = cmp.execMode || 'turbo';
  const rows = [
    { id: 'turbo', icon: ICONS.bolt, title: '自动推进', desc: '确认后在已授权任务边界内自动推进（含 Cua 与浏览器）', tone: 'warn' },
    { id: 'plan', icon: ICONS.list, title: '先规划确认', desc: '先只读调研输出执行方案表单，批准后再动手修改' },
    { id: 'review', icon: ICONS.hand, title: '请求批准', desc: '先存入「待我确认」，编辑外部文件或启动任务前始终询问' },
    { id: 'sandbox', icon: ICONS.shield, title: '沙盒只读', desc: '仅只读分析与起草，不改动本机文件或外部系统' },
    { id: 'form', icon: ICONS.settings, title: '完整确认单 (高级参数)', desc: '打开包含验收条件与预判记录的完整交办表单' },
  ];
  const html = `<div class="mc-sheet-box">`+
    `<div class="mc-sheet-grip" aria-hidden="true"></div>`+
    `<div class="mc-sheet-head">`+
      `<h2 class="mc-sheet-title">应如何批准 Veeco 操作？</h2>`+
      `<p class="mc-sheet-sub">所有执行均运行于已连接的桌面终端</p>`+
    `</div>`+
    `<div class="mc-sheet-list">`+
      rows.map(r => `<button type="button" class="mc-sheet-opt ${cur === r.id ? 'is-selected' : ''} ${r.tone === 'warn' ? 'is-caution' : ''}" data-cmd="msetapproval" data-key="${r.id}">`+
        `<span class="mc-sheet-ico">${r.icon}</span>`+
        `<span class="mc-sheet-txt"><strong>${esc(r.title)}</strong><small>${esc(r.desc)}</small></span>`+
        `<span class="mc-sheet-chk">${cur === r.id ? ICONS.check : ''}</span>`+
      `</button>`).join('')+
    `</div>`+
  `</div>`;
  show('应如何批准 Veeco 操作？', html);
  modal.classList.add('mc-bottom-sheet');
}

function openMobilePairSheet() {
  closeMobileOverlays(true);
  const term = terminalInfo();
  const pr = mobileCodexState.pairResult;
  const enginesTxt = (term.agents || []).length ? term.agents.map(a => names[a] || a).join(' · ') : '待检测';
  const html = `<div class="mc-sheet-box mc-pair-sheet">`+
    `<div class="mc-sheet-grip" aria-hidden="true"></div>`+
    `<div class="mc-sheet-topacts">`+
      `<button type="button" class="mc-circle-btn" data-cmd="closemodal" aria-label="关闭">${ICONS.close}</button>`+
    `</div>`+
    `<div class="mc-pair-hero">`+
      `<div class="mc-pair-badge">${ICONS.laptop}<span>${esc(term.display_addr)}</span></div>`+
      `<p class="mc-sheet-sub">主机 ${esc(term.hostname)} · 引擎 ${esc(enginesTxt)}${term.computer_use_enabled ? ' · Cua 就绪' : ''}</p>`+
      (term.lan_url ? `<p class="mc-pair-url mono">${esc(term.lan_url)}</p>` : '')+
    `</div>`+
    `<div class="mc-pair-gen">`+
      `<button type="button" class="mc-pill-secondary" data-cmd="mpairgen">生成新配对码（绑定手机）</button>`+
      (pr?.code ? `<div class="mc-pair-code-box"><span class="hint">15 分钟内有效</span><strong class="mono">${esc(pr.code)}</strong></div>` : '')+
    `</div>`+
    `<div class="mc-pop-sep"></div>`+
    `<form id="mcManualPairForm" class="mc-manual-pair">`+
      `<h3>手动配对</h3>`+
      `<p class="mc-sheet-sub">请输入桌面上显示的配对码以切换或重新绑定会话。</p>`+
      `<input name="code" type="text" autocomplete="off" placeholder="输入桌面配对码" required>`+
      `<button type="submit" class="mc-pair-submit">配对</button>`+
    `</form>`+
  `</div>`;
  show('桌面终端与配对', html);
  modal.classList.add('mc-bottom-sheet');
}

async function uploadMobileComposeImages(fileList) {
  const cmp = ensureComposeDefaults();
  const isImg = typeof isLikelyImageFile === 'function'
    ? isLikelyImageFile
    : (f => Boolean(f && (!f.type || f.type.startsWith('image/'))));
  const files = Array.from(fileList || []).filter(isImg);
  if (!files.length) return;
  const left = 4 - (cmp.attachments || []).length;
  if (left <= 0) {
    toast('单条任务最多附带 4 张图片');
    return;
  }
  cmp.uploading = true;
  if (page === 'mcompose') render();
  try {
    for (const file of files.slice(0, left)) {
      let prepared;
      if (typeof prepareImageUploadPayload === 'function') {
        try {
          prepared = await prepareImageUploadPayload(file);
        } catch (err) {
          toast(err?.message || '读取图片失败');
          continue;
        }
      } else {
        if (file.size > 5 * 1024 * 1024) {
          toast(`${file.name} 超过 5MB 限制，已跳过`);
          continue;
        }
        const b64 = await new Promise((resolve, reject) => {
          const r = new FileReader();
          r.onload = () => resolve(String(r.result || ''));
          r.onerror = () => reject(new Error('读取图片失败'));
          r.readAsDataURL(file);
        });
        prepared = { filename: file.name || 'photo.png', dataUrl: b64 };
      }
      const uploaded = await api('/api/office/upload', {
        line: cmp.line || line || (typeof defaultFallbackLine === 'function' ? defaultFallbackLine() : 'personal'),
        filename: prepared.filename,
        data_base64: prepared.dataUrl,
      });
      cmp.attachments.push(uploaded);
    }
    if (page !== 'mcompose') {
      mobileCodexState.prevNonComposePage = page;
      page = 'mcompose';
    }
  } catch (err) {
    toast(err?.message || '上传图片失败');
  } finally {
    cmp.uploading = false;
    render();
  }
}

async function submitMobileCompose() {
  const cmp = ensureComposeDefaults();
  if (cmp.busy || cmp.uploading) return;
  const rawBody = String(document.getElementById('mcComposeInput')?.value ?? cmp.body ?? '').trim();
  const atts = cmp.attachments || [];
  if (!rawBody && !atts.length) {
    toast('请输入指令或添加图片');
    document.getElementById('mcComposeInput')?.focus();
    return;
  }
  const targetLine = cmp.line || line || (typeof defaultFallbackLine === 'function' ? defaultFallbackLine() : 'personal');
  if (rawBody && !atts.length && typeof dispatchSlashCommand === 'function') {
    if (await dispatchSlashCommand(rawBody, {
      source: 'mobileCompose',
      inputId: 'mcComposeInput',
      line: targetLine,
      agent: cmp.agent || 'auto',
    })) return;
  } else if (rawBody && typeof recordRecentSkillsFromText === 'function') {
    recordRecentSkillsFromText(rawBody, targetLine);
  }
  const body = rawBody || '分析所附图片内容并给出结论';
  const firstLine = body.split(/\r?\n/)[0].replace(/^[#*\-\s]+/, '').trim();
  const title = (firstLine.length > 36 ? firstLine.slice(0, 35) + '…' : firstLine) || '移动远程任务';
  const chosenAgent = cmp.agent || 'auto';
  const isLocal = chosenAgent === 'local';
  const isPlan = cmp.execMode === 'plan' && !isLocal;
  const flow = isLocal ? 'archive' : (isPlan ? 'brief' : 'auto');
  const agent = isLocal ? 'auto' : chosenAgent;
  const execMode = cmp.execMode === 'sandbox' ? 'sandbox' : 'full';
  const run = cmp.execMode !== 'review';
  if (run && flow !== 'archive' && typeof ensureAgentReadyForAction === 'function') {
    if (!ensureAgentReadyForAction('启用至少 1 个本机 Agent 后即可立即派工', () => { submitMobileCompose(); })) return;
  }
  const criteria = flow === 'archive' ? '内容与原始输入完全一致' : '';

  const collabStrategy = (cmp.route && cmp.route.decision !== 'independent')
    ? (cmp.collabChoice || cmp.route.decision || '')
    : '';
  const collabTarget = (collabStrategy && collabStrategy !== 'independent' && cmp.route?.top_match?.id)
    ? cmp.route.top_match.id
    : '';

  cmp.busy = true;
  render();
  try {
    const reqId = cmp.draftKey || crypto.randomUUID();
    const submitted = await api(run ? '/api/candidate/run' : '/api/candidate', {
      line: targetLine,
      title,
      body,
      flow,
      criteria,
      agent,
      reviewer: agent,
      exec_mode: execMode,
      plan_mode: isPlan,
      model_params: typeof compactClientModelParams === 'function' ? compactClientModelParams(cmp.modelParams) : {},
      attachments: atts.map(a => a.id),
      target: '',
      request_id: reqId,
      collab_strategy: collabStrategy,
      collab_target: collabTarget,
    });
    const prio = Number(cmp.priority ?? 1);
    if (run && prio !== 1 && submitted?.id && !submitted?.merged) {
      await api('/api/task/action', { id: submitted.id, action: 'priority', priority: prio, revision: 1 }).catch(() => {});
    }
    cmp.body = '';
    cmp.attachments = [];
    cmp.draftKey = crypto.randomUUID();
    cmp.route = null;
    cmp.routeQuery = '';
    cmp.collabChoice = '';
    data = await api('/api/state');
    if (submitted?.id) {
      await openSession(run ? 'task' : 'candidate', submitted.id);
    } else {
      page = 'mhome';
      render();
    }
    toast(run ? (submitted?.merged ? '已并入进行中任务' : '已下发到桌面终端执行') : '已存入待我确认清单');
    if (typeof scheduleNextRefresh === 'function') scheduleNextRefresh();
  } catch (err) {
    toast(err?.message || '下发任务失败');
  } finally {
    cmp.busy = false;
    if (page === 'mcompose') render();
  }
}

async function handleMobileCommand(cmd, key) {
  switch (cmd) {
    case 'mhome':
      closeMobileOverlays(true);
      page = 'mhome';
      render();
      if (typeof resetPageScroll === 'function') resetPageScroll();
      return true;
    case 'mopendrawer':
      mobileCodexState.activePopover = '';
      mobileCodexState.drawerOpen = true;
      render();
      return true;
    case 'mclosedrawer':
      mobileCodexState.drawerOpen = false;
      render();
      return true;
    case 'mclosepop':
      mobileCodexState.activePopover = '';
      mobileCodexState.popoverTaskId = '';
      render();
      return true;
    case 'mhomemenu':
      mobileCodexState.drawerOpen = false;
      mobileCodexState.activePopover = mobileCodexState.activePopover === 'homemenu' ? '' : 'homemenu';
      render();
      return true;
    case 'mhomefilter':
      mobileCodexState.filter = key || 'all';
      render();
      return true;
    case 'mhomesort':
      mobileCodexState.sortMode = ['time', 'priority', 'org'].includes(key) ? key : 'time';
      mobileCodexState.showArchived = false;
      mobileCodexState.activePopover = '';
      render();
      return true;
    case 'mtogglearch':
      mobileCodexState.showArchived = !mobileCodexState.showArchived;
      mobileCodexState.activePopover = '';
      render();
      return true;
    case 'mgroup':
      if (mobileCodexState.collapsedGroups.has(key)) mobileCodexState.collapsedGroups.delete(key);
      else mobileCodexState.collapsedGroups.add(key);
      render();
      return true;
    case 'mopencompose':
      closeMobileOverlays(true);
      if (page !== 'mcompose') mobileCodexState.prevNonComposePage = page || 'mhome';
      ensureComposeDefaults();
      page = 'mcompose';
      render();
      document.getElementById('mcComposeInput')?.focus();
      return true;
    case 'mback':
      closeMobileOverlays(true);
      if (page === 'mcompose') {
        page = mobileCodexState.prevNonComposePage === 'mcompose' ? 'mhome' : (mobileCodexState.prevNonComposePage || 'mhome');
      } else {
        sessionTarget = null;
        sessionTaskDetail = null;
        canvasTask = null;
        page = 'mhome';
      }
      render();
      if (typeof resetPageScroll === 'function') resetPageScroll();
      return true;
    case 'mattachmenu':
      mobileCodexState.drawerOpen = false;
      mobileCodexState.activePopover = mobileCodexState.activePopover === 'attachmenu' ? '' : 'attachmenu';
      render();
      return true;
    case 'mpickmedia':
      mobileCodexState.activePopover = '';
      render();
      if (key === 'camera') {
        const cam = document.getElementById('mcCameraInput');
        if (cam) { cam.value = ''; cam.click(); }
      } else if (key === 'photo') {
        const ph = document.getElementById('mcPhotoInput');
        if (ph) { ph.value = ''; ph.click(); }
      } else if (key === 'taskfile' && sessionTarget?.id) {
        await command('uploadartifact', sessionTarget.id);
      } else if (key === 'form') {
        assignment();
      }
      return true;
    case 'mremovepic':
      mobileCodexState.compose.attachments = (mobileCodexState.compose.attachments || []).filter(a => a.id !== key);
      render();
      return true;
    case 'mapprovalsheet':
      openMcApprovalSheet();
      return true;
    case 'msetapproval':
      if (key === 'form') {
        close();
        assignment();
        return true;
      }
      if (['review', 'plan', 'sandbox', 'turbo'].includes(key)) {
        mobileCodexState.compose.execMode = key;
      }
      close();
      render();
      return true;
    case 'mpairsheet':
      mobileCodexState.pairResult = null;
      openMobilePairSheet();
      return true;
    case 'mpairgen': {
      const r = await api('/api/device/pair', {});
      mobileCodexState.pairResult = r;
      openMobilePairSheet();
      return true;
    }
    case 'msessionmenu':
      mobileCodexState.drawerOpen = false;
      mobileCodexState.popoverTaskId = key || sessionTarget?.id || '';
      mobileCodexState.activePopover = mobileCodexState.activePopover === 'sessionmenu' ? '' : 'sessionmenu';
      render();
      return true;
    case 'sessiontrace':
      if (closeMobileOverlays(false)) {
        requestAnimationFrame(() => {
          const el = document.getElementById('sessionProcessDetails');
          if (!el) { toast('暂无执行与验收过程记录'); return; }
          el.open = true;
          el.scrollIntoView({ behavior: 'smooth', block: 'start' });
        });
        return true;
      }
      return false;
    case 'mviewoffice': {
      mobileCodexState.activePopover = '';
      const [vk, ...rest] = String(key || '').split(':');
      const vid = rest.join(':');
      page = 'office';
      render();
      if (vk && vid && typeof selectOfficeItem === 'function') selectOfficeItem(vk, vid);
      return true;
    }
    case 'msesact':
      mobileCodexState.activePopover = '';
      if (sessionTaskDetail && (!editingTask || editingTask.id !== sessionTaskDetail.id)) {
        editingTask = sessionTaskDetail;
      }
      await command(key, editingTask?.id || sessionTarget?.id || '');
      return true;
    case 'martexpand':
      if (!key) return true;
      if (mobileCodexState.expandedArtifacts.has(key)) mobileCodexState.expandedArtifacts.delete(key);
      else mobileCodexState.expandedArtifacts.add(key);
      render();
      return true;
    default:
      return false;
  }
}

if (typeof document !== 'undefined' && !globalThis.__apMobileCodexBound) {
  globalThis.__apMobileCodexBound = true;

  document.addEventListener('input', e => {
    if (e.target?.id !== 'mcComposeInput') return;
    mobileCodexState.compose.body = e.target.value;
    scheduleMobileRoutePreview();
  });

  document.addEventListener('paste', e => {
    if (page !== 'mcompose') return;
    if (e.target?.id !== 'mcComposeInput' && !e.target?.closest?.('#mcComposeForm')) return;
    const files = typeof extractClipboardImageFiles === 'function'
      ? extractClipboardImageFiles(e.clipboardData)
      : [];
    if (files.length) {
      e.preventDefault();
      uploadMobileComposeImages(files);
    }
  });

  document.addEventListener('change', e => {
    const t = e.target;
    if (!t) return;
    if (t.id === 'mcPhotoInput' || t.id === 'mcCameraInput') {
      if (t.files?.length) {
        if (page === 'session' && sessionTarget?.kind === 'task' && sessionTarget?.id && typeof uploadComposerImageFiles === 'function') {
          const curTask = (data?.tasks || []).find(x => x.id === sessionTarget.id);
          const isDone = curTask?.status === 'done';
          uploadComposerImageFiles(t.files, isDone ? 'followup' : 'supplement', {
            line: curTask?.line || line || (typeof defaultFallbackLine === 'function' ? defaultFallbackLine() : 'personal'),
            taskId: sessionTarget.id,
            focusId: isDone ? 'sessionFollowupInput' : 'officeComposerInput',
          });
        } else {
          uploadMobileComposeImages(t.files);
        }
      }
      t.value = '';
      return;
    }
    if (t.id === 'mcCtxTerminal') {
      if (t.value === '__pair__') {
        t.value = 'host';
        if (typeof syncApPickerButton === 'function') syncApPickerButton(t);
        openMobilePairSheet();
      }
      return;
    }
    if (t.id === 'mcCtxLine') {
      mobileCodexState.compose.line = t.value || 'personal';
      mobileCodexState.compose.route = null;
      mobileCodexState.compose.routeQuery = '';
      scheduleMobileRoutePreview();
      return;
    }
    if (t.id === 'mcCtxAgent') {
      mobileCodexState.compose.agent = t.value || 'auto';
      if (mobileCodexState.compose.modelParams) mobileCodexState.compose.modelParams.model = '';
      mobileCodexState.compose.flow = mobileCodexState.compose.agent === 'local' ? 'archive' : 'auto';
      render();
      return;
    }
    if (t.id === 'mcComposePrio') {
      mobileCodexState.compose.priority = Number(t.value ?? 1);
      return;
    }
  });

  document.addEventListener('click', e => {
    const colBtn = e.target.closest?.('[data-mc-collab]');
    if (!colBtn) return;
    const val = colBtn.dataset.mcCollab || '';
    if (!val) return;
    mobileCodexState.compose.collabChoice = val;
    updateMcCollabSlotDom();
  });

  document.addEventListener('submit', async e => {
    const f = e.target;
    if (f?.id === 'mcComposeForm') {
      e.preventDefault();
      e.stopImmediatePropagation();
      await submitMobileCompose();
      return;
    }
    if (f?.id === 'mcManualPairForm') {
      e.preventDefault();
      e.stopImmediatePropagation();
      const code = String(f.elements.code?.value || '').trim();
      if (!code) { toast('请输入配对码'); return; }
      try {
        await pair(code);
        close();
        toast('配对成功');
      } catch (err) {
        toast(err?.message || '配对码无效');
      }
    }
  }, true);

  document.addEventListener('keydown', e => {
    const imeBusy = typeof window.isImeEnter === 'function' ? window.isImeEnter(e) : (e.isComposing || e.keyCode === 229);
    if (e.target?.id === 'mcComposeInput' && e.key === 'Enter' && !e.shiftKey && !imeBusy) {
      e.preventDefault();
      document.getElementById('mcComposeForm')?.requestSubmit();
      return;
    }
    if (e.key === 'Escape' && !modal?.open && (mobileCodexState.drawerOpen || mobileCodexState.activePopover)) {
      closeMobileOverlays();
    }
  });

  window.addEventListener('resize', () => {
    if (!isMobileViewport() && (page === 'mhome' || page === 'mcompose' || mobileCodexState.drawerOpen || mobileCodexState.activePopover)) {
      mobileCodexState.drawerOpen = false;
      mobileCodexState.activePopover = '';
      if (page === 'mhome' || page === 'mcompose') {
        page = 'agent';
        if (typeof ensureActiveThread === 'function') {
          ensureActiveThread(false, false).then(() => {
            if (!activeThread && typeof makeDraftThread === 'function') activeThread = makeDraftThread(line);
            if (typeof render === 'function' && data) render();
          });
        }
      }
      if (typeof render === 'function' && data) render();
    }
  });
}
