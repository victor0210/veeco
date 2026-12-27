'use strict';
function mobileUiText(source) { return globalThis.ApliotI18n?.label?.(source) ?? source; }

function encodeQrMatrix(text) {
  const bytes = new TextEncoder().encode(String(text || ''));
  // ISO 18004 EC Level L (Versions 1..12): [totalCodewords, ecPerBlock, numBlocks, alignmentCoords]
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
    [292, 30, 2, [6, 26, 46]],
    [346, 18, 4, [6, 28, 50]],
    [404, 20, 4, [6, 30, 54]],
    [466, 24, 4, [6, 32, 58]],
  ];
  let ver = 0;
  for (let v = 1; v < SPECS.length; v++) {
    const [tot, ec, nb] = SPECS[v];
    const dataBytes = tot - ec * nb;
    const overhead = v >= 10 ? 3 : 2;
    if (bytes.length <= dataBytes - overhead) { ver = v; break; }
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
  pushBits(bytes.length, ver >= 10 ? 16 : 8);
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
  filter: 'all', // 'all' | 'deliveries' | 'attention' | 'active' | 'goals' | 'history'
  deliveryFilter: 'all', // 'unacked' | 'all' | 'artifacts'
  actionDeckExpanded: false,
  sortMode: 'time', // 'time' | 'priority' | 'org'
  showArchived: false,
  collapsedGroups: new Set(),
  expandedArtifacts: new Set(),
  activePopover: '', // '' | 'homemenu' | 'projectmenu' | 'attachmenu' | 'sessionmenu'
  popoverTaskId: '',
  prevNonComposePage: 'mhome',
  pairResult: null,
  compose: {
    line: '',
    agent: 'auto',
    _agentTouched: false,
    modelParams: { model: '', effort: '', speed: '', context_window: '' },
    flow: 'brief',
    execMode: 'turbo', // 'turbo' | 'sandbox' | 'review'
    priority: 1,
    body: '',
    attachments: [],
    uploading: false,
    busy: false,
    draftKey: '',
  },
};

function isMobileViewport() {
  if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return false;
  return window.matchMedia('(max-width: 760px)').matches;
}

function mobileNativeConn() {
  return (typeof window !== 'undefined' && window.__apliotMobileConnState && typeof window.__apliotMobileConnState === 'object')
    ? window.__apliotMobileConnState
    : null;
}

function mobileActiveChannelMeta(term) {
  const nc = mobileNativeConn();
  if (nc && nc.channel) {
    const ch = String(nc.channel).toLowerCase();
    if (ch === 'tailscale') return { kind: 'tailscale', label: mobileUiText('Tailscale 远程'), tone: 'remote' };
    if (ch === 'lan' || ch === 'bonjour') return { kind: 'lan', label: ch === 'bonjour' ? '局域网自动发现' : mobileUiText('局域网直连'), tone: 'ok' };
  }
  const host = (typeof location !== 'undefined' && location.hostname) ? location.hostname.toLowerCase() : '';
  if (host.endsWith('.ts.net')) return { kind: 'tailscale', label: mobileUiText('Tailscale 远程'), tone: 'remote' };
  const isPrivateIp = /^(10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.|127\.0\.0\.1$|localhost$)/.test(host);
  if (host && !isPrivateIp) return { kind: 'remote', label: mobileUiText('Cloudflare 远程直连'), tone: 'remote' };
  if (host && host !== '127.0.0.1' && host !== 'localhost') return { kind: 'lan', label: mobileUiText('局域网 HTTPS'), tone: 'ok' };
  if (term?.tailscale_url) return { kind: 'dual', label: mobileUiText('局域网 + 远程就绪'), tone: 'ok' };
  if (term?.lan_listening) return { kind: 'lan', label: mobileUiText('局域网就绪'), tone: 'ok' };
  return { kind: 'local', label: mobileUiText('本机终端'), tone: 'muted' };
}

function terminalInfo() {
  const t = (typeof data !== 'undefined' && data?.terminal) || null;
  const host = (typeof location !== 'undefined' && location.hostname) ? location.hostname : '127.0.0.1';
  const agents = Array.isArray(t?.agents) ? t.agents : (Array.isArray(data?.agents) ? data.agents : []);
  const cu = t?.computer_use_enabled ?? Boolean(data?.computer_use?.enabled);
  const base = {
    hostname: t?.hostname || host,
    lan_ip: t?.lan_ip || '',
    display_addr: t?.display_addr || host || mobileUiText('本机终端'),
    platform: t?.platform || 'darwin',
    agents,
    computer_use_enabled: Boolean(cu),
    artifacts_ready: t?.artifacts_ready !== false,
    lan_url: t?.lan_url || '',
    lan_listening: Boolean(t?.lan_listening),
    lan_cert_sha256: t?.lan_cert_sha256 || '',
    bonjour_service: t?.bonjour_service || '',
    tailscale_url: ['CN','US'].includes(t?.remote_region) ? t.remote_region : (t?.remote_kind==='relay' ? mobileUiText('自定义') : t?.tailscale_url || ''),
    local_url: t?.local_url || '',
  };
  base.channel = mobileActiveChannelMeta(base);
  return base;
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

function mobileFeedItems(filter = mobileCodexState.filter) {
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
    const isQuestion = t.status === 'waiting' && t.reason === 'agent_question';
    const isPlanConfirm = t.status === 'waiting' && t.reason === 'plan_confirm';
    const isRunning = Boolean(t.background_activity) || ['queued', 'running', 'publishing'].includes(t.status);
    const needsAttention = !isArch && (isBlocked || isReview || isWait);
    out.push({
      kind: 'task',
      task: t,
      id: t.id,
      title: t.title,
      line: t.line,
      lineLabel: lineName(t.line),
      status: t.status,
      reason: String(t.reason || ''),
      priority: Number(t.priority ?? 1),
      ts: Number(t.delivered_at || t.updated || t.created || 0),
      needsAttention,
      isBlocked,
      isReview,
      isQuestion,
      isPlanConfirm,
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
      reason: '',
      priority: 2,
      ts: Number(c.created || 0),
      needsAttention: !isArch,
      isBlocked: false,
      isReview: false,
      isQuestion: false,
      isPlanConfirm: false,
      isRunning: false,
      collabCount: 0,
      artifactsCount: 0,
      archivedAt: Number(c.archived_at || 0),
      tone: isArch ? 'muted' : 'cand',
    });
  }

  if (!wantArch) {
    for (const g of (data.pending_workflow_gates || [])) {
      if (!g || !g.run_id) continue;
      if (line && g.line && g.line !== line) continue;
      out.push({
        kind: 'workflow_gate',
        id: g.workflow_id || g.run_id,
        runId: g.run_id,
        revision: Number(g.revision || 1),
        title: g.workflow_name || g.title || '工作流审核门禁',
        line: g.line || '',
        lineLabel: g.line ? lineName(g.line) : '工作流',
        status: 'waiting_gate',
        reason: String(g.gate_prompt || g.node_title || '待人工审核放行'),
        priority: 3,
        ts: Number(g.updated || g.created || 0),
        needsAttention: true,
        isBlocked: false,
        isReview: false,
        isQuestion: false,
        isPlanConfirm: false,
        isRunning: false,
        collabCount: 0,
        artifactsCount: 0,
        archivedAt: 0,
        tone: 'warn',
      });
    }
  }

  for (const th of scoped(data.agent_threads || [])) {
    if (!th || !th.id) continue;
    const isArch = Boolean(th.archived_at);
    if (wantArch ? !isArch : isArch) continue;
    if (!th.message_count && (!th.title || th.title === '新会话')) continue;
    out.push({
      kind: 'thread',
      id: th.id,
      title: th.title || mobileUiText('新会话'),
      line: th.line || '',
      lineLabel: th.line ? lineName(th.line) : mobileUiText('对话'),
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
  if (filter === 'attention') {
    filtered = out.filter(x => x.kind === 'candidate' || x.kind === 'workflow_gate' || x.isQuestion || x.isPlanConfirm || x.isBlocked);
  } else if (filter === 'active') {
    filtered = out.filter(x => x.isRunning || x.status === 'paused');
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
  if (older.length) groupsList.push({ id: 'older', label: mobileUiText('更早'), items: older });
  return groupsList;
}

function renderMobileRowRight(it) {
  if (it.archivedAt) {
    return `<span class="mc-row-meta"><span class="mc-row-tag">${mobileUiText('恢复')}</span></span>`;
  }
  const parts = [];
  if (it.kind === 'workflow_gate') parts.push('<span class="mc-row-badge is-warn">待审核</span>');
  else if (it.kind === 'candidate') parts.push(`<span class="mc-row-badge is-cand">${mobileUiText('待确认')}</span>`);
  else if (it.kind === 'thread') parts.push(`<span class="mc-row-tag">${mobileUiText('对话')}</span>`);
  else if (it.isQuestion) parts.push('<span class="mc-row-badge is-warn">待回答</span>');
  else if (it.isPlanConfirm) parts.push(`<span class="mc-row-badge is-cand">${mobileUiText('待批计划')}</span>`);
  else if (it.isBlocked) parts.push('<span class="mc-row-badge is-warn">需接管</span>');
  else if (it.task?.background_activity) parts.push(`<span class="mc-row-badge is-run">${backgroundLabel(it.task.background_activity)}</span>`);
  else if (Number(it.task?.running_daemons_count || 0) > 0) parts.push(`<span class="mc-row-badge is-run">${Number(it.task.running_daemons_count)} 常驻运行中</span>`);
  else if (it.isReview) parts.push(`<span class="mc-row-badge is-ok">${mobileUiText('新交付')}</span>`);
  else if (it.isRunning) parts.push(`<span class="mc-row-badge is-run"><span class="lw-health-spin" aria-hidden="true"><i></i><i></i><i></i><i></i></span><span>${mobileUiText('进行中')}</span></span>`);
  else if (it.status === 'paused') parts.push(`<span class="mc-row-tag">${mobileUiText('已暂停')}</span>`);
  if (it.collabCount > 0) parts.push(`<span class="mc-row-branch" title="存在协作关联">${ICONS.branch}</span>`);
  return parts.length ? `<span class="mc-row-meta">${parts.join('')}</span>` : '';
}

function collectMobileActionDeck() {
  if (!data) return [];
  const cards = [];
  const gates = (data.pending_workflow_gates || []).filter(g => g && g.run_id && (!line || !g.line || g.line === line));
  for (const g of gates) {
    cards.push({
      kind: 'workflow_gate',
      id: `${g.run_id}:${Number(g.revision || 1)}`,
      openCmd: 'mwopengate',
      openKey: String(g.workflow_id || ''),
      tag: '流程门禁',
      tone: 'warn',
      title: g.workflow_name || g.title || '工作流审核点',
      sub: g.gate_prompt || g.node_title || '上游节点已完成，等待人工放行',
      lineLabel: g.line ? lineName(g.line) : '工作流',
      primaryLabel: '放行继续',
      primaryCmd: 'todowfgateapprove',
      primaryKey: `${g.run_id}:${Number(g.revision || 1)}`,
      secondaryLabel: '查看',
      secondaryCmd: 'mwopengate',
      secondaryKey: String(g.workflow_id || ''),
    });
  }
  const tasks = scoped(data.tasks || []).filter(t => !t.archived_at);
  for (const t of tasks) {
    if (t.status === 'waiting' && t.reason === 'agent_question') {
      cards.push({
        kind: 'agent_question',
        id: t.id,
        openCmd: 'session',
        task: t,
        openKey: `task:${t.id}`,
        tag: '子代理提问',
        tone: 'warn',
        title: t.title,
        sub: t.reason_text || '执行中遇到需要你拍板的问题',
        lineLabel: lineName(t.line),
        primaryLabel: '立即回复',
        primaryCmd: 'session',
        primaryKey: `task:${t.id}`,
      });
    } else if (t.status === 'waiting' && t.reason === 'plan_confirm') {
      cards.push({
        kind: 'plan_confirm',
        id: t.id,
        openCmd: 'session',
        task: t,
        openKey: `task:${t.id}`,
        tag: mobileUiText('待批计划'),
        tone: 'cand',
        title: t.title,
        sub: mobileUiText('只读调研已完成，请审阅执行方案后放行'),
        lineLabel: lineName(t.line),
        primaryLabel: mobileUiText('审阅计划'),
        primaryCmd: 'session',
        primaryKey: `task:${t.id}`,
      });
    } else if (t.status === 'blocked') {
      cards.push({
        kind: 'blocked',
        id: t.id,
        openCmd: 'session',
        task: t,
        openKey: `task:${t.id}`,
        tag: '需人工接管',
        tone: 'danger',
        title: t.title,
        sub: t.error || t.reason || '任务已停靠，需要检查或接管',
        lineLabel: lineName(t.line),
        primaryLabel: mobileUiText('去处理'),
        primaryCmd: 'session',
        primaryKey: `task:${t.id}`,
      });
    }
  }
  const cands = scoped(data.candidates || []).filter(c => !c.archived_at);
  for (const c of cands) {
    cards.push({
      kind: 'candidate',
      id: c.id,
      openCmd: 'session',
      openKey: `candidate:${c.id}`,
      tag: '待确认任务',
      tone: 'cand',
      title: c.title,
      sub: String(c.body || '').replace(/\s+/g, ' ').slice(0, 72) || '请确认是否启动执行',
      lineLabel: lineName(c.line),
      primaryLabel: mobileUiText('确认执行'),
      primaryCmd: 'confirm',
      primaryKey: c.id,
      secondaryLabel: '详情',
      secondaryCmd: 'session',
      secondaryKey: `candidate:${c.id}`,
    });
  }
  return cards;
}

function renderMobileActionDeckHtml(deck) {
  if (mobileCodexState.showArchived || mobileCodexState.filter === 'terminal') return '';
  if (!deck.length) return '';
  const limit = mobileCodexState.actionDeckExpanded ? deck.length : 3;
  const visible = deck.slice(0, limit);
  const moreCount = deck.length - visible.length;
  return `<section class="mc-action-deck" aria-label="${mobileUiText('待确认')}">`+
    `<div class="mc-deck-head">`+
      `<span class="mc-deck-title"><i class="mc-att-dot" aria-hidden="true"></i>${mobileUiText('待确认')} (${deck.length})</span>`+
      (deck.length > 3 ? `<button type="button" class="mc-deck-toggle" data-cmd="mdecktoggle">${mobileCodexState.actionDeckExpanded ? mobileUiText('收起') : `展开全部 +${moreCount}`}</button>` : '')+
    `</div>`+
    `<div class="mc-deck-list">`+
      visible.map(card => mobileSwipeRow(card.task, `<article class="mc-action-card is-${card.tone}">`+
        `<button type="button" class="mc-action-main" data-cmd="${card.openCmd}" data-key="${esc(card.openKey)}">`+
          `<div class="mc-action-meta"><span class="mc-action-tag is-${card.tone}">${esc(card.tag)}</span><span class="mc-action-org truncate">${esc(card.lineLabel)}</span></div>`+
          `<strong class="mc-action-title">${esc(card.title)}</strong>`+
          (card.sub ? `<p class="mc-action-sub">${esc(card.sub)}</p>` : '')+
        `</button>`+
        `<div class="mc-action-foot">`+
          (card.secondaryLabel ? `<button type="button" class="mc-action-btn is-secondary" data-cmd="${card.secondaryCmd}" data-key="${esc(card.secondaryKey)}">${esc(card.secondaryLabel)}</button>` : '')+
          `<button type="button" class="mc-action-btn is-primary" data-cmd="${card.primaryCmd}" data-key="${esc(card.primaryKey)}">${esc(card.primaryLabel)}</button>`+
        `</div>`+
      `</article>`)).join('')+
    `</div>`+
  `</section>`;
}

function _renderMobileInlineDeliveriesHtml() {
  const allDone = scoped(data?.tasks || [])
    .filter(t => !t.archived_at && t.status === 'done')
    .sort((a, b) => Number(b.delivered_at || b.updated || 0) - Number(a.delivered_at || a.updated || 0));
  const unacked = allDone.filter(t => !t.acked_at);
  const withArts = allDone.filter(t => Number(t.artifacts_count || 0) > 0);
  let curFilter = mobileCodexState.deliveryFilter || 'unacked';
  if (curFilter === 'unacked' && !unacked.length && allDone.length) curFilter = 'all';
  const items = curFilter === 'unacked' ? unacked : (curFilter === 'artifacts' ? withArts : allDone);

  const subFilterHtml = `<div class="mc-subfilter-row" role="tablist" aria-label="交付子筛选">`+
    `<button type="button" class="mc-subfilter-chip ${curFilter === 'unacked' ? 'is-active' : ''}" data-cmd="mdelivfilter" data-key="unacked">${mobileUiText('待验收')}${unacked.length ? ` (${unacked.length})` : ''}</button>`+
    `<button type="button" class="mc-subfilter-chip ${curFilter === 'all' ? 'is-active' : ''}" data-cmd="mdelivfilter" data-key="all">${mobileUiText('全部')} (${allDone.length})</button>`+
    `<button type="button" class="mc-subfilter-chip ${curFilter === 'artifacts' ? 'is-active' : ''}" data-cmd="mdelivfilter" data-key="artifacts">含产物 (${withArts.length})</button>`+
  `</div>`;

  const cardsHtml = items.length
    ? items.map(t => {
        const isNew = !t.acked_at;
        const rawSum = (t.delivery_summary && typeof t.delivery_summary === 'object')
          ? [t.delivery_summary.headline, ...(Array.isArray(t.delivery_summary.bullets) ? t.delivery_summary.bullets : [])].filter(Boolean).join(' · ')
          : (t.delivery_summary || t.delivery_excerpt || t.summary || t.body || '');
        const snippet = String(rawSum).replace(/\s+/g, ' ').trim().slice(0, 110);
        const tsTxt = typeof relativeTime === 'function' ? relativeTime(t.delivered_at || t.updated) : '';
        const artCount = Number(t.artifacts_count || 0);
        const isInfo = typeof isInfoSummaryTask === 'function' && isInfoSummaryTask(t);
        const doneSemLbl = typeof getTaskStatusLabel === 'function' ? getTaskStatusLabel(t, 'done') : mobileUiText('已交付');
        const newBadgeLbl = isInfo ? doneSemLbl : mobileUiText('新交付');
        const ackedBadgeLbl = isInfo ? doneSemLbl : '已验收';
        return mobileSwipeRow(t, `<article class="mc-deliv-card ${isNew ? 'is-new' : ''}">`+
          `<button type="button" class="mc-deliv-body" data-cmd="session" data-key="task:${esc(t.id)}">`+
            `<div class="mc-deliv-meta">`+
              `<span class="mc-deliv-org truncate">${esc(lineName(t.line))}</span>`+
              `<span class="mc-deliv-right">`+
                (artCount > 0 ? `<span class="mc-row-badge">${artCount} 个产物</span>` : '')+
                (isNew ? `<span class="mc-row-badge is-ok">${esc(newBadgeLbl)}</span>` : `<span class="mc-row-tag">${esc(ackedBadgeLbl)}</span>`)+
              `</span>`+
            `</div>`+
            `<strong class="mc-deliv-title">${esc(t.title)}</strong>`+
            (snippet ? `<p class="mc-deliv-excerpt">${esc(snippet)}</p>` : '')+
            (tsTxt ? `<span class="mc-deliv-time">${esc(tsTxt)}</span>` : '')+
          `</button>`+
          (isNew ? `<div class="mc-deliv-foot">`+
            `<button type="button" class="mc-action-btn is-secondary" data-cmd="session" data-key="task:${esc(t.id)}">${isInfo ? '查看结果' : '阅读交付'}</button>`+
            `<button type="button" class="mc-action-btn is-primary" data-cmd="mackdelivery" data-key="${esc(t.id)}">${ICONS.check} ${isInfo ? '标为已读' : '验收通过'}</button>`+
          `</div>` : '')+
        `</article>`);
      }).join('')
    : `<div class="mc-empty">`+
        `<strong>${curFilter === 'unacked' ? '所有交付均已验收' : (curFilter === 'artifacts' ? '暂无带产物的交付' : '还没有完成的交付')}</strong>`+
        `<p>任务完成后，交付摘要与可点开的原型产物会自动汇总在这里。</p>`+
        `<button type="button" class="mc-empty-btn" data-cmd="artifacts">打开产物文件库</button>`+
      `</div>`;
  return subFilterHtml + `<div class="mc-inline-deliv-list">${cardsHtml}</div>`;
}

function mobileBoardGoals() {
  const rawGoals = Array.isArray(data?.goals) ? data.goals : [];
  return rawGoals.filter(g => g && g.id && g.status !== 'archived' && (!line || !g.line || g.line === line));
}

function _renderMobileInlineGoalsHtml(goals) {
  if (!goals.length) {
    return `<div class="mc-empty">`+
      `<strong>当前工作线还没有专项</strong>`+
      `<p>切到 Bot 对话直接描述跨阶段工作，Vixi 会自动拆解里程碑与任务推进树。</p>`+
      `<button type="button" class="mc-empty-btn" data-cmd="page" data-key="bot">找 Vixi ${mobileUiText('发起专项')}</button>`+
    `</div>`;
  }
  return `<div class="mc-goal-list">` + goals.map(g => {
    const nodes = Array.isArray(g.nodes) ? g.nodes : [];
    const total = nodes.length || Number(g.total_count || 0);
    const done = nodes.length ? nodes.filter(n => n.status === 'done').length : Number(g.done_count || 0);
    const pct = Math.max(0, Math.min(100, Math.round(Number(g.pct ?? g.progress ?? (total > 0 ? (done * 100) / total : 0)))));
    const blk = Number(g.blocked_count || 0);
    const pend = Number(g.pending_approvals_count || 0);
    let badgeTxt = mobileUiText('推进中');
    let badgeCls = '';
    if (g.status === 'done') { badgeTxt = mobileUiText('已达成'); badgeCls = 'is-ok'; }
    else if (g.status === 'planning') { badgeTxt = '方案共创中'; badgeCls = 'is-accent'; }
    else if (blk > 0) { badgeTxt = `${blk} 处卡点`; badgeCls = 'is-warn'; }
    else if (pend > 0) { badgeTxt = `${pend} 项待确认`; badgeCls = 'is-warn'; }
    else if (g.status === 'paused') { badgeTxt = mobileUiText('已暂停'); badgeCls = 'is-muted'; }
    const lineLbl = g.line ? lineName(g.line) : (g.scope === 'org' ? '团队专项' : '个人专项');
    const daysTxt = (typeof g.days_left === 'number' && g.status !== 'done')
      ? (g.days_left >= 0 ? ` · 剩 ${g.days_left} 天` : ` · 逾期 ${Math.abs(g.days_left)} 天`)
      : '';
    return `<button type="button" class="mc-goal-card" data-cmd="mgoalopen" data-key="${esc(g.id)}">`+
      `<div class="mc-goal-top">`+
        `<span class="mc-deliv-org truncate">${esc(lineLbl)}${esc(daysTxt)}</span>`+
        `<span class="mc-row-badge ${badgeCls}">${esc(badgeTxt)}</span>`+
      `</div>`+
      `<strong class="mc-goal-title">${esc(g.title || '未命名专项')}</strong>`+
      (g.summary ? `<p class="mc-deliv-excerpt">${esc(String(g.summary).slice(0, 96))}</p>` : '')+
      `<div class="mc-goal-prog-row">`+
        `<progress class="mc-goal-prog ${badgeCls}" max="100" value="${pct}"></progress>`+
        `<span class="mc-goal-pct">${done}/${total} · ${pct}%</span>`+
      `</div>`+
    `</button>`;
  }).join('') + `</div>`;
}

function mobileSwipeRow(task, html) {
  if (!task || task.archived_at) return html;
  const key = 'task:' + task.id;
  const action = (cmd, label, icon, id = key) =>
    `<button type="button" data-cmd="${cmd}" data-key="${esc(id)}">${icon}<span>${label}</span></button>`;
  const actions = [];
  if (task.status === 'done' && !task.acked_at) {
    actions.push(action('mackdelivery', mobileUiText('完成'), ICONS.check, task.id));
  }
  actions.push(action('togglepin', task.pinned_at ? mobileUiText('取消置顶') : mobileUiText('置顶'), task.pinned_at ? ICONS.pinOff : ICONS.pin));
  if (['done', 'waiting', 'paused', 'blocked'].includes(task.status)) {
    actions.push(action('archive', mobileUiText('归档'), ICONS.archive));
  }
  actions.push(action('deleteitem', mobileUiText('删除'), ICONS.trash));
  return `<div class="mc-swipe"><div class="mc-swipe-track">${html}<div class="mc-swipe-actions" inert>${actions.join('')}</div></div></div>`;
}

// Touch listeners leave native scrolling and pinch zoom in charge. Lock direction once.
let mobileSwipes = null;
function bindMobileSwipes() {
  let gesture = null;
  let opened = null;
  let suppressClickUntil = 0;
  function settle(row, open, offset) {
    row.classList.remove('is-dragging');
    row.classList.toggle('is-open', open);
    row.style.setProperty('--swipe-x', open ? offset : '0px');
    row.querySelector('.mc-swipe-actions').inert = !open;
    opened = open ? row : null;
  }
  function endGesture() {
    const previous = gesture;
    gesture = null;
    if (previous?.row) flushDeferredInteractionRender();
    return previous;
  }
  function cancel() {
    const previous = endGesture();
    if (previous?.row) settle(previous.row, previous.row === opened, -previous.width + 'px');
  }
  document.addEventListener('touchstart', e => {
    cancel();
    suppressClickUntil = 0;
    if (!isMobileViewport() || e.touches.length !== 1) return;
    const row = e.target.closest('.mc-swipe');
    if (opened && opened !== row) settle(opened, false);
    const stream = e.target.closest('.bot-v4-stream-scroll[data-scroll-scope^="bot:"]');
    if (!row && !stream) return;
    if (stream) {
      if (e.target.closest('input, textarea, [contenteditable], pre, video, [role="slider"]')) return;
      for (let el = e.target; el && el !== stream; el = el.parentElement) {
        if (el.scrollWidth > el.clientWidth && /auto|scroll/.test(getComputedStyle(el).overflowX)) return;
      }
    }
    const {clientX, clientY} = e.touches[0];
    gesture = {row, stream, x: clientX, y: clientY, width: row?.querySelector('.mc-swipe-actions').offsetWidth};
  }, {passive: true});
  document.addEventListener('touchmove', e => {
    if (!gesture) return;
    if (e.touches.length !== 1) return cancel();
    const g = gesture;
    const dx = e.touches[0].clientX - g.x;
    const dy = e.touches[0].clientY - g.y;
    if (!g.horizontal) {
      if (Math.hypot(dx, dy) < 10) return;
      if (Math.abs(dx) <= Math.abs(dy) * 1.5) return cancel();
      g.horizontal = true;
    }
    if (g.row) {
      const x = Math.max(-g.width, Math.min(0, dx - (opened === g.row ? g.width : 0)));
      g.row.classList.add('is-dragging');
      g.row.style.setProperty('--swipe-x', x + 'px');
    }
  }, {passive: true});
  document.addEventListener('touchcancel', cancel, {passive: true});
  document.addEventListener('touchend', e => {
    const g = endGesture();
    if (!g?.horizontal) return;
    suppressClickUntil = performance.now() + 400;
    const dx = e.changedTouches[0].clientX - g.x;
    const dy = Math.abs(e.changedTouches[0].clientY - g.y);
    if (g.row) {
      const moved = Math.abs(dx) > Math.max(36, dy * 1.5);
      settle(g.row, moved ? dx < 0 : opened === g.row, -g.width + 'px');
    } else if (dx > Math.max(72, dy * 2) && g.stream.isConnected && page === 'bot') {
      handleMobileCommand('mhome');
    }
  }, {passive: true});
  document.addEventListener('click', e => {
    const suppressClick = performance.now() < suppressClickUntil;
    const dismiss = opened?.contains(e.target) && !e.target.closest('.mc-swipe-actions');
    if ((suppressClick && e.detail) || dismiss) {
      e.preventDefault();
      e.stopImmediatePropagation();
      if (dismiss && !suppressClick) settle(opened, false);
    } else if (opened) settle(opened, false);
    suppressClickUntil = 0;
  }, true);
  return {
    get touchingCard() { return Boolean(gesture?.row?.isConnected); },
    restore(root) {
      if (!opened || opened.isConnected) return;
      // Polls may replace the whole board. Never transfer an action to a different task or state.
      const oldActions = opened.querySelector('.mc-swipe-actions');
      const key = oldActions.querySelector('[data-cmd="deleteitem"]').dataset.key;
      // Reading offsetWidth on the replacement would paint it closed and replay the slide.
      const offset = opened.style.getPropertyValue('--swipe-x');
      opened = null;
      const matches = root.querySelectorAll(`.mc-swipe-actions [data-cmd="deleteitem"][data-key="${CSS.escape(key)}"]`);
      for (const button of matches) {
        // A pending task can have both a decision card and a compact row on the same board.
        const actions = button.parentElement;
        if (actions.previousElementSibling.className === oldActions.previousElementSibling.className &&
            actions.innerHTML === oldActions.innerHTML) {
          settle(button.closest('.mc-swipe'), true, offset);
          break;
        }
      }
    },
  };
}

function renderMobileFeedRow(it) {
  const actCmd = it.archivedAt ? 'unarchive' : (it.kind === 'workflow_gate' ? 'mwopengate' : 'session');
  const actKey = it.kind === 'workflow_gate' ? String(it.id || '') : `${it.kind}:${it.id}`;
  return mobileSwipeRow(it.task, `<button type="button" class="mc-feed-row" data-cmd="${actCmd}" data-key="${esc(actKey)}">`+
    `<span class="mc-row-left"><span class="mc-row-title truncate">${esc(it.title)}</span></span>`+
    `${renderMobileRowRight(it)}`+
  `</button>`);
}

function mobileBoardOverview(deck, goals) {
  const items = mobileFeedItems('all').filter(it => it.kind === 'task');
  const recent = items.filter(it => it.status === 'done' && !it.isRunning).slice(0, 2);
  const running = items.filter(it => it.isRunning);
  const paused = items.filter(it => it.status === 'paused');
  const section = (label, content, action = '') => `<section class="mc-action-deck" aria-label="${label}">`+
    `<div class="mc-deck-head"><span class="mc-deck-title">${label}</span>${action}</div>${content}</section>`;
  const more = `<button type="button" class="mc-deck-toggle" data-cmd="mdelivfilter" data-key="all">${mobileUiText('查看全部')} ›</button>`;
  const peerAttnItems = (typeof peersOverviewState !== 'undefined' && Array.isArray(peersOverviewState.attention_items))
    ? peersOverviewState.attention_items.filter(it => it && it.peer_id !== (typeof activePeerId !== 'undefined' ? activePeerId : ''))
    : [];
  const peerAttnHtml = peerAttnItems.length
    ? section(`${mobileUiText('其他电脑待拍板')} (${peerAttnItems.length})`, `<div class="mc-peer-attn-list">${peerAttnItems.slice(0, 4).map(it => `<button type="button" class="mc-feed-row mc-peer-attn-row" data-cmd="peerjumpitem" data-key="${esc(it.peer_id)}:${esc(it.kind === 'candidate' ? 'candidate' : 'task')}:${esc(it.id)}"><span class="mc-row-left"><span class="mc-peer-chip">${esc(it.peer_name)}</span><span class="mc-row-title truncate">${esc(it.title)}</span></span><span class="mc-row-meta"><span class="mc-row-badge is-warn">${esc(mobileUiText(it.badge || '待拍板'))}</span></span></button>`).join('')}</div>`)
    : '';
  return peerAttnHtml + (recent.length ? section(mobileUiText('近期完成'), recent.map(renderMobileFeedRow).join(''), more) : '') +
    renderMobileActionDeckHtml(deck) +
    (running.length ? section(mobileUiText('进行中'), running.map(renderMobileFeedRow).join('')) : '') +
    (paused.length ? section(mobileUiText('已暂停'), paused.map(renderMobileFeedRow).join('')) : '') +
    (goals.length ? section(mobileUiText('专项'), _renderMobileInlineGoalsHtml(goals)) : '');
}

function mobileHomeView() {
  const deck = collectMobileActionDeck();
  const goals = mobileBoardGoals();
  const filterVal = mobileCodexState.showArchived ? 'history' : mobileCodexState.filter;

  let bodyHtml = '';
  if (filterVal === 'deliveries') {
    bodyHtml = _renderMobileInlineDeliveriesHtml();
  } else if (filterVal === 'goals') {
    bodyHtml = _renderMobileInlineGoalsHtml(goals);
  } else {
    const overview = filterVal === 'all' ? mobileBoardOverview(deck, goals) : '';
    const grouped = filterVal === 'all' ? [] : groupMobileItems(mobileFeedItems(filterVal));
    const listHtml = grouped.length
      ? grouped.map(grp => {
          const collapsed = mobileCodexState.collapsedGroups.has(grp.id);
          const rowsHtml = collapsed ? '' : grp.items.map(renderMobileFeedRow).join('');
          return `<section class="mc-group">`+
            `<button type="button" class="mc-group-head" data-cmd="mgroup" data-key="${esc(grp.id)}" aria-expanded="${!collapsed}">`+
              `<span>${esc(grp.label)}</span>${collapsed ? ICONS.chevronRight : ICONS.chevronDown}`+
            `</button>`+
            (collapsed ? '' : `<div class="mc-group-list">${rowsHtml}</div>`)+
          `</section>`;
        }).join('')
      : `<div class="mc-empty">`+
          `<strong>${mobileCodexState.showArchived ? '没有已归档任务' : (filterVal === 'active' ? '当前没有正在执行的任务' : (filterVal === 'attention' ? '暂无待确认任务' : '暂无任务或专项'))}</strong>`+
          `<p>可切到中间 Bot 对话随时提问，或直接新建一项工作台任务。</p>`+
          `<div class="mc-empty-actions">`+
            `<button type="button" class="mc-empty-btn" data-cmd="page" data-key="bot">进入 Bot ${mobileUiText('对话')}</button>`+
            `<button type="button" class="mc-empty-btn is-ghost" data-cmd="mopencompose">${mobileUiText('新建任务')}</button>`+
          `</div>`+
        `</div>`;

    bodyHtml = overview || (filterVal === 'attention' ? renderMobileActionDeckHtml(deck) : '') + listHtml;
  }

  const tabs = [['all', mobileUiText('全部')], ['deliveries', mobileUiText('已完成')], ['attention', mobileUiText('待确认')], ['active', mobileUiText('进行中')], ['goals', mobileUiText('专项')]];
  return `<div class="mc-page mc-home-page">`+
    `<header class="mc-topbar is-board-topbar">`+
      `<button type="button" class="mc-title-btn ${mobileCodexState.activePopover === 'projectmenu' ? 'is-open' : ''}" data-cmd="mprojectmenu" aria-haspopup="menu" aria-expanded="${mobileCodexState.activePopover === 'projectmenu'}">`+
        `<span>${line ? esc(lineName(line)) : mobileUiText('全部项目')}</span>${ICONS.chevronDown}`+
      `</button>`+
      (mobileCodexState.showArchived ? `<span class="mc-board-archive">${mobileUiText('已归档')}</span>` : '')+
      `<div class="mc-topbar-actions">`+
        `<button type="button" class="mc-circle-btn" data-cmd="jump" aria-label="${mobileUiText('搜索任务与页面')}">${ICONS.search}</button>`+
        `<button type="button" class="mc-circle-btn" data-cmd="mopencompose" aria-label="${mobileUiText('新建任务')}">${ICONS.plus}</button>`+
        `<button type="button" class="mc-circle-btn" data-cmd="mhomemenu" aria-label="${mobileUiText('更多操作')}" aria-haspopup="menu" aria-expanded="${mobileCodexState.activePopover === 'homemenu'}">${ICONS.moreDots}</button>`+
      `</div>`+
    `</header>`+
    `<div class="mc-filter-bar mc-board-segs" role="tablist" aria-label="${mobileUiText('看板视图')}">`+
      tabs.map(([key, label]) => {
        const selected = filterVal === key || (filterVal === 'history' && key === 'all');
        return `<button type="button" class="mc-filter-pill ${selected ? 'is-active' : ''}" data-cmd="mhomefilter" data-key="${key}" role="tab" aria-selected="${selected}">${label}</button>`;
      }).join('')+
    `</div>`+
    `<div class="mc-feed-scroll">${bodyHtml}</div>`+
  `</div>`;
}

function mobileDeliveriesView() {
  const allDone = scoped(data?.tasks || [])
    .filter(t => !t.archived_at && t.status === 'done')
    .sort((a, b) => Number(b.delivered_at || b.updated || 0) - Number(a.delivered_at || a.updated || 0));
  const unacked = allDone.filter(t => !t.acked_at);
  const withArts = allDone.filter(t => Number(t.artifacts_count || 0) > 0);
  let curFilter = mobileCodexState.deliveryFilter || 'unacked';
  if (curFilter === 'unacked' && !unacked.length && allDone.length) curFilter = 'all';
  const items = curFilter === 'unacked' ? unacked : (curFilter === 'artifacts' ? withArts : allDone);

  const cardsHtml = items.length
    ? items.map(t => {
        const isNew = !t.acked_at;
        const rawSum = (t.delivery_summary && typeof t.delivery_summary === 'object')
          ? [t.delivery_summary.headline, ...(Array.isArray(t.delivery_summary.bullets) ? t.delivery_summary.bullets : [])].filter(Boolean).join(' · ')
          : (t.delivery_summary || t.delivery_excerpt || t.summary || t.body || '');
        const snippet = String(rawSum).replace(/\s+/g, ' ').trim().slice(0, 110);
        const tsTxt = typeof relativeTime === 'function' ? relativeTime(t.delivered_at || t.updated) : '';
        const artCount = Number(t.artifacts_count || 0);
        const isInfo = typeof isInfoSummaryTask === 'function' && isInfoSummaryTask(t);
        const doneSemLbl = typeof getTaskStatusLabel === 'function' ? getTaskStatusLabel(t, 'done') : mobileUiText('已交付');
        const newBadgeLbl = isInfo ? doneSemLbl : mobileUiText('新交付');
        const ackedBadgeLbl = isInfo ? doneSemLbl : '已验收';
        return mobileSwipeRow(t, `<article class="mc-deliv-card ${isNew ? 'is-new' : ''}">`+
          `<button type="button" class="mc-deliv-body" data-cmd="session" data-key="task:${esc(t.id)}">`+
            `<div class="mc-deliv-meta">`+
              `<span class="mc-deliv-org truncate">${esc(lineName(t.line))}</span>`+
              `<span class="mc-deliv-right">`+
                (artCount > 0 ? `<span class="mc-row-badge">${artCount} 个产物</span>` : '')+
                (isNew ? `<span class="mc-row-badge is-ok">${esc(newBadgeLbl)}</span>` : `<span class="mc-row-tag">${esc(ackedBadgeLbl)}</span>`)+
              `</span>`+
            `</div>`+
            `<strong class="mc-deliv-title">${esc(t.title)}</strong>`+
            (snippet ? `<p class="mc-deliv-excerpt">${esc(snippet)}</p>` : '')+
            (tsTxt ? `<span class="mc-deliv-time">${esc(tsTxt)}</span>` : '')+
          `</button>`+
          (isNew ? `<div class="mc-deliv-foot">`+
            `<button type="button" class="mc-action-btn is-secondary" data-cmd="session" data-key="task:${esc(t.id)}">${isInfo ? '查看结果' : '阅读交付'}</button>`+
            `<button type="button" class="mc-action-btn is-primary" data-cmd="mackdelivery" data-key="${esc(t.id)}">${ICONS.check} ${isInfo ? '标为已读' : '验收通过'}</button>`+
          `</div>` : '')+
        `</article>`);
      }).join('')
    : `<div class="mc-empty">`+
        `<strong>${curFilter === 'unacked' ? '所有交付均已验收' : (curFilter === 'artifacts' ? '暂无带产物的交付' : '还没有完成的交付')}</strong>`+
        `<p>桌面端完成任务后，交付报告与可点开的 HTML 原型会自动汇总在这里。</p>`+
        `<button type="button" class="mc-empty-btn" data-cmd="artifacts">打开产物文件库</button>`+
      `</div>`;

  return `<div class="mc-page mc-deliveries-page">`+
    `<header class="mc-topbar">`+
      `<button type="button" class="mc-circle-btn" data-cmd="mopendrawer" aria-label="${mobileUiText('打开菜单')}">${ICONS.mcMenu}</button>`+
      `<span class="mc-topbar-label">交付与产物</span>`+
      `<button type="button" class="mc-circle-btn" data-cmd="artifacts" aria-label="${mobileUiText('产物文件库')}">${ICONS.folder}</button>`+
    `</header>`+
    `<div class="mc-filter-bar" role="tablist" aria-label="交付筛选">`+
      `<button type="button" class="mc-filter-pill ${curFilter === 'unacked' ? 'is-active' : ''}" data-cmd="mdelivfilter" data-key="unacked">${mobileUiText('待验收')}${unacked.length ? ` (${unacked.length})` : ''}</button>`+
      `<button type="button" class="mc-filter-pill ${curFilter === 'all' ? 'is-active' : ''}" data-cmd="mdelivfilter" data-key="all">全部交付 (${allDone.length})</button>`+
      `<button type="button" class="mc-filter-pill ${curFilter === 'artifacts' ? 'is-active' : ''}" data-cmd="mdelivfilter" data-key="artifacts">含产物 (${withArts.length})</button>`+
    `</div>`+
    `<div class="mc-sub-scroll">${cardsHtml}</div>`+
  `</div>`;
}

function mobileTerminalView() {
  const term = terminalInfo();
  const nc = mobileNativeConn();
  const isIosApp = Boolean(typeof window !== 'undefined' && window.apliotNative?.isNative && window.apliotNative?.platform === 'ios');
  const activeRunCount = (data?.tasks || []).filter(t => !t.archived_at && ['queued', 'running', 'publishing'].includes(t.status)).length;
  const enginesList = Array.isArray(term.agents) ? term.agents : [];
  const enginesTxt = enginesList.length ? enginesList.map(a => a === 'local' ? mobileUiText('本机') : names[a] || a).join(' · ') : mobileUiText('本机默认');
  const isDark = currentTheme() === 'dark';
  const activeSchedCount = scoped(data?.schedules || []).filter(s => s.status === 'active').length;
  const kbCount = scoped(data?.knowledge_sources || []).length;
  const teamConnected = Boolean(data?.team?.connected || (Array.isArray(data?.team?.orgs) && data.team.orgs.length > 0));
  const totalTokens = Number(data?.usage_summary?.totals?.total_tokens || 0);
  const tokensTxt = totalTokens >= 1000000
    ? `${(totalTokens / 1000000).toFixed(1)}M tokens`
    : (totalTokens >= 1000 ? `${(totalTokens / 1000).toFixed(1)}k tokens` : `${totalTokens} tokens`);
  const appVer = String(data?.terminal?.version || window.apliotAppUpdate?.state?.currentVersion || '0.1.2').replace(/^v/i, '');

  const tools = [
    { label: mobileUiText('电脑实时界面（全屏）'), desc: mobileUiText('全屏桌面 / 单窗口 / 浏览器与 Pilot 操控'), cmd: 'mlivestage', key: '', icon: ICONS.laptop },
    { label: mobileUiText('定时任务'), desc: activeSchedCount ? `${activeSchedCount} 项运行中` : mobileUiText('周期巡检与提醒'), cmd: 'page', key: 'schedules', icon: ICONS.calendarCheck },
    { label: mobileUiText('团队与飞书'), desc: teamConnected ? '协同已连接' : mobileUiText('飞书连接与共享线'), cmd: 'page', key: 'team', icon: ICONS.users },
    { label: mobileUiText('产物文件库'), desc: mobileUiText('浏览交付与原型'), cmd: 'artifacts', key: '', icon: ICONS.folder },
    { label: mobileUiText('Skills 技能'), desc: mobileUiText('已装技能与模板'), cmd: 'page', key: 'skills', icon: ICONS.skills },
  ];

  const nativeControlsHtml = isIosApp
    ? `<div class="mc-term-native-bar">`+
        `<button type="button" class="mc-action-btn is-primary" data-cmd="mnativescan">${ICONS.camera} 扫码绑定终端</button>`+
        `<button type="button" class="mc-action-btn is-secondary" data-cmd="mnativeswitch" data-key="auto">自动切通道</button>`+
      `</div>`
    : '';

  const isPeerRemote = typeof activePeerId !== 'undefined' && Boolean(activePeerId);
  const peersList = (typeof peersOverviewState !== 'undefined' && Array.isArray(peersOverviewState.peers) && peersOverviewState.peers.length)
    ? peersOverviewState.peers
    : (typeof localPeersRoster !== 'undefined' && Array.isArray(localPeersRoster) ? localPeersRoster : []);
  const selfName = (typeof peersOverviewState !== 'undefined' && peersOverviewState.self?.display_name)
    || (typeof localHostTerminal !== 'undefined' && (localHostTerminal?.device_name || localHostTerminal?.hostname))
    || term.hostname || term.display_addr || mobileUiText('主连接电脑');
  const peerSwitcherHtml = (peersList.length > 0 || isPeerRemote)
    ? `<section class="mc-peer-roster-card" aria-label="多电脑快速切换">`+
        `<div class="mc-sec-heading">${mobileUiText('已互联电脑')} (${peersList.length + 1})</div>`+
        `<div class="mc-peer-roster-list">`+
          `<button type="button" class="mc-peer-host-row ${!isPeerRemote ? 'is-active' : ''}" data-cmd="switchpeer" data-key="">`+
            `<span class="mc-peer-host-main"><i class="mc-ch-dot is-ok" aria-hidden="true"></i><strong>${esc(selfName)}</strong><small>${mobileUiText('主连接电脑')}</small></span>`+
            `<span class="mc-row-badge ${!isPeerRemote ? 'is-ok' : ''}">${!isPeerRemote ? mobileUiText('当前') : mobileUiText('切换')}</span>`+
          `</button>`+
          peersList.map(p => {
            const act = typeof activePeerId !== 'undefined' && activePeerId === p.id;
            const on = p.status === 'online';
            const attn = Number(p.attention_count || 0);
            const chTxt = p.active_channel === 'lan' ? mobileUiText('局域网') : (p.active_channel === 'relay' ? mobileUiText('云中继') : (p.active_channel === 'remote' ? 'Tailscale' : mobileUiText('离线')));
            return `<button type="button" class="mc-peer-host-row ${act ? 'is-active' : ''}" data-cmd="switchpeer" data-key="${esc(p.id)}">`+
              `<span class="mc-peer-host-main"><i class="mc-ch-dot is-${on ? 'ok' : 'muted'}" aria-hidden="true"></i><strong>${esc(p.name)}</strong><small>${esc(chTxt)}${attn > 0 ? ` · ${attn} ${globalThis.ApliotI18n?.getLocale()==='en'?'pending':'待拍板'}` : ''}</small></span>`+
              `<span class="mc-row-badge ${act ? 'is-ok' : (attn > 0 ? 'is-warn' : '')}">${act ? mobileUiText('当前') : (attn > 0 ? `${attn} ${globalThis.ApliotI18n?.getLocale()==='en'?'pending':'待拍板'}` : mobileUiText('切换'))}</span>`+
            `</button>`;
          }).join('')+
        `</div>`+
      `</section>`
    : '';

  return `<div class="mc-page mc-terminal-page">`+
    `<header class="mc-topbar">`+
      `<button type="button" class="mc-circle-btn" data-cmd="mopendrawer" aria-label="${mobileUiText('打开菜单')}">${ICONS.mcMenu}</button>`+
      `<span class="mc-topbar-label">${mobileUiText('工作台')}</span>`+
      `<button type="button" class="mc-circle-btn" data-cmd="toggletheme" aria-label="${mobileUiText(isDark ? '切换浅色模式' : '切换暗色模式')}">${isDark ? ICONS.sun : ICONS.moon}</button>`+
    `</header>`+
    `<div class="mc-sub-scroll">`+
      `<section class="mc-term-hero" aria-label="${mobileUiText('桌面终端连接状态')}">`+
        `<div class="mc-term-hero-top">`+
          `<div class="mc-term-hero-id">`+
            `<span class="mc-term-card-title">${ICONS.laptop}<span>${esc(term.device_name || term.hostname || term.display_addr)}</span></span>`+
            `<span class="mc-ch-pill is-${isPeerRemote ? 'info' : (term.channel?.tone || 'muted')}"><i class="mc-ch-dot is-${isPeerRemote ? 'ok' : (term.channel?.tone || 'muted')}" aria-hidden="true"></i>${esc(isPeerRemote ? '互联电脑' : (term.channel?.label || mobileUiText('本机')))}</span>`+
          `</div>`+
          `<small class="mc-term-engines">${mobileUiText('在线引擎：')}${esc(enginesTxt)}${term.computer_use_enabled ? ' · '+mobileUiText('Cua 就绪') : ''}${activeRunCount ? ` · ${activeRunCount} ${mobileUiText('个任务执行中')}` : ''}</small>`+
        `</div>`+
        `<div class="mc-term-channels">`+
          `<div class="mc-term-ch-row">`+
            `<span class="mc-term-ch-k">${mobileUiText('局域网直连')}</span>`+
            `<span class="mc-term-ch-v mono truncate">${esc(term.lan_url || '未检测到 Wi-Fi IP')}</span>`+
          `</div>`+
          `<div class="mc-term-ch-row">`+
            `<span class="mc-term-ch-k">${mobileUiText('外出远程直连')}</span>`+
            `<span class="mc-term-ch-v ${term.tailscale_url ? 'mono' : ''} truncate">${esc(term.tailscale_url || '未配置远程入口')}</span>`+
          `</div>`+
          (term.lan_cert_sha256 ? `<div class="mc-term-ch-row">`+
            `<span class="mc-term-ch-k">TLS 证书指纹</span>`+
            `<span class="mc-term-ch-v mono truncate">${esc(term.lan_cert_sha256.slice(0, 20))}…${nc?.pinned ? ' · 已 Pin' : ''}</span>`+
          `</div>` : '')+
        `</div>`+
        `<div class="mc-term-actions">`+
          ((typeof location !== 'undefined' && ['127.0.0.1', 'localhost', '::1'].includes(location.hostname))
            ? `<button type="button" class="mc-action-btn is-secondary" data-cmd="connectpeer">${ICONS.plus} ${mobileUiText('连接另一台电脑')}</button>`
            : '')+
          `<button type="button" class="mc-action-btn is-secondary" data-cmd="mpairsheet">${ICONS.link} ${mobileUiText('配对与切换')}</button>`+
          `<button type="button" class="mc-action-btn is-secondary" data-cmd="menurefresh">${ICONS.refresh} ${mobileUiText('刷新')}</button>`+
        `</div>`+
        nativeControlsHtml+
        `<p class="mc-term-note">${mobileUiText('支持同时连接多台 Mac / PC 并一键切换处理跨电脑任务；数据与执行均保留在各台电脑本机。')}</p>`+
      `</section>`+
      peerSwitcherHtml+
      `<div class="mc-sec-heading">${mobileUiText('工作台模块')}</div>`+
      `<div class="mc-tool-grid">`+
        tools.map(tl => `<button type="button" class="mc-tool-tile" data-cmd="${tl.cmd}" data-key="${esc(tl.key)}">`+
          `<span class="mc-tool-tile-ico">${tl.icon}</span>`+
          `<span class="mc-tool-tile-txt"><strong>${esc(tl.label)}</strong><small>${esc(tl.desc)}</small></span>`+
        `</button>`).join('')+
      `</div>`+
      `<div class="mc-sec-heading">${mobileUiText('快捷设置')}</div>`+
      `<section class="mc-quick-settings-card" aria-label="${mobileUiText('快捷设置')}">`+
        `<div class="mc-qs-row">`+
          `<span class="mc-qs-lead">${isDark ? ICONS.moon : ICONS.sun}<span>${mobileUiText('外观主题')}</span></span>`+
          `<div class="mc-qs-seg" role="group" aria-label="${mobileUiText('切换外观主题')}">`+
            `<button type="button" class="mc-qs-seg-btn ${!isDark ? 'is-active' : ''}" data-cmd="settheme" data-key="light">${mobileUiText('浅色')}</button>`+
            `<button type="button" class="mc-qs-seg-btn ${isDark ? 'is-active' : ''}" data-cmd="settheme" data-key="dark">${mobileUiText('暗色')}</button>`+
          `</div>`+
        `</div>`+
        (typeof languagePicker === 'function' ? `<div class="mc-qs-row"><span class="mc-qs-lead">${ICONS.globe}${mobileUiText('界面语言')}</span>${languagePicker('mobileLocalePicker')}</div>` : '')+
        `<button type="button" class="mc-qs-row is-link" data-cmd="mopensettingssec" data-key="set-sec-usage">`+
          `<span class="mc-qs-lead">${ICONS.activity || ICONS.cpu}<span>${mobileUiText('近 30 天用量与额度')}</span></span>`+
          `<span class="mc-qs-val">${esc(tokensTxt)} · ${enginesList.length || 1} ${mobileUiText('引擎')} ${ICONS.chevronRight}</span>`+
        `</button>`+
        `<button type="button" class="mc-qs-row is-link" data-cmd="mopensettingssec" data-key="set-sec-knowledge">`+
          `<span class="mc-qs-lead">${ICONS.book}<span>${mobileUiText('上下文与知识库')}</span></span>`+
          `<span class="mc-qs-val">${kbCount ? `${kbCount} 个源` : mobileUiText('配置')} ${ICONS.chevronRight}</span>`+
        `</button>`+
        `<button type="button" class="mc-qs-row is-link" data-cmd="page" data-key="settings">`+
          `<span class="mc-qs-lead">${ICONS.settings}<span>${mobileUiText('全部设置…')}</span></span>`+
          `<span class="mc-qs-val mono">v${esc(appVer)} ${ICONS.chevronRight}</span>`+
        `</button>`+
      `</section>`+
    `</div>`+
  `</div>`;
}

function renderMobileTabbar() {
  if (typeof document === 'undefined') return;
  let host = document.getElementById('mobileTabbarHost');
  const isMob = isMobileViewport();
  const hideOnPage = page === 'bot' || page === 'today' || page === 'session' || page === 'mcompose' || Boolean(typeof detailId !== 'undefined' && detailId);
  const showBar = Boolean(data && isMob && !hideOnPage);
  document.body.classList.toggle('mc-has-tabbar', showBar);
  if (!showBar) {
    if (host) {
      host.hidden = true;
      host.innerHTML = '';
    }
    return;
  }
  if (!host) {
    host = document.createElement('nav');
    host.id = 'mobileTabbarHost';
    host.className = 'mc-tabbar';
    host.setAttribute('aria-label', mobileUiText('移动主导航'));
    document.body.appendChild(host);
  }
  const term = terminalInfo();
  const pendingGates = (data?.pending_workflow_gates || []).filter(x => !line || !x.line || x.line === line);
  const attentionCount = (data?.candidates || []).filter(c => !c.archived_at && (!line || c.line === line)).length
    + pendingGates.length
    + (data?.tasks || []).filter(t => !t.archived_at && (!line || t.line === line) && (t.status === 'blocked' || (t.status === 'waiting' && (t.reason === 'plan_confirm' || t.reason === 'agent_question')))).length;
  const unackedCount = (data?.tasks || []).filter(t => !t.archived_at && (!line || t.line === line) && t.status === 'done' && !t.acked_at).length;
  const activeTab = (page === 'mhome' || page === 'mdeliveries') ? 'mhome'
    : ((page === 'bot' || page === 'today' || page === 'agent') ? 'bot' : 'mterminal');
  const tabs = [
    { id: 'mhome', label: mobileUiText('看板'), cmd: 'mhome', key: '', icon: ICONS.mobileBoardTab, activeIcon: ICONS.mobileBoardTabActive, badge: attentionCount, subDot: !attentionCount && unackedCount > 0 },
    { id: 'bot', label: 'Bot', cmd: 'page', key: 'bot', icon: ICONS.mobileBotTab, activeIcon: ICONS.mobileBotTabActive, badge: 0 },
    { id: 'mterminal', label: mobileUiText('工作台'), cmd: 'mterminal', key: '', icon: ICONS.mobileWorkbenchTab, activeIcon: ICONS.mobileWorkbenchTabActive, channelTone: term.channel?.tone || 'muted' },
  ];
  host.hidden = false;
  host.innerHTML = tabs.map(tb => {
    const isAct = activeTab === tb.id;
    let ind = '';
    if (tb.badge > 0) ind = `<span class="mc-tab-badge">${tb.badge > 99 ? '99+' : tb.badge}</span>`;
    else if (tb.subDot) ind = `<i class="mc-tab-dot is-ok" aria-hidden="true"></i>`;
    else if (tb.channelTone) ind = `<i class="mc-tab-dot is-${tb.channelTone}" aria-hidden="true"></i>`;
    return `<button type="button" class="mc-tab-btn ${isAct ? 'is-active' : ''}" data-cmd="${tb.cmd}" data-key="${esc(tb.key)}" aria-current="${isAct ? 'page' : 'false'}">`+
      `<span class="mc-tab-ico">${isAct ? tb.activeIcon : tb.icon}${ind}</span>`+
      `<span class="mc-tab-lbl">${esc(tb.label)}</span>`+
    `</button>`;
  }).join('');
}

function ensureComposeDefaults() {
  const cmp = mobileCodexState.compose;
  const lines = data?.lines || [];
  if (!cmp.line || !lines.some(x => x.id === cmp.line)) {
    cmp.line = line || (typeof defaultFallbackLine === 'function' ? defaultFallbackLine() : 'personal');
  }
  if (!cmp._agentTouched) {
    const resolvedObj = typeof resolveDefaultExecForLine === 'function' ? resolveDefaultExecForLine(cmp.line) : null;
    if (resolvedObj && resolvedObj.agent) {
      cmp.agent = resolvedObj.agent;
      cmp.modelParams = { ...(resolvedObj.params || {}) };
    } else {
      const curLineObj = lines.find(x => x.id === cmp.line);
      const lineDef = String(curLineObj?.context?.default_agent || curLineObj?.default_agent || '').trim().toLowerCase();
      const lineDefParams = curLineObj?.context?.default_model_params || curLineObj?.default_model_params || {};
      const last = typeof readLastExecSelection === 'function' ? readLastExecSelection(cmp.line) : null;
      const defEng = String(data?.providers?.default_engine?.agent || data?.providers?.default_engine || '').trim().toLowerCase();
      if (lineDef && lineDef !== 'auto') {
        cmp.agent = lineDef;
        cmp.modelParams = { ...lineDefParams };
      } else if (last?.agent) {
        cmp.agent = last.agent;
        cmp.modelParams = { ...(last.params || {}) };
      } else if (defEng && defEng !== 'auto') {
        cmp.agent = defEng;
      } else {
        cmp.agent = 'auto';
      }
    }
  }
  if (!cmp.draftKey) cmp.draftKey = crypto.randomUUID();
  return cmp;
}

function mobileComposeAgentOptions(avail, selectedAgent) {
  const layout = typeof activeOfficeLayout === 'function' ? activeOfficeLayout() : {};
  const rMeta = typeof routingAutoSummary === 'function' ? routingAutoSummary() : { effective: false, summary: '', shortBadge: '' };
  const modelEntries = typeof enabledModelAgentEntries === 'function' ? enabledModelAgentEntries() : [];
  return [
    { value: 'auto', label: rMeta.effective ? `自动调度 · ${rMeta.summary}` : mobileUiText('自动调度'), shortLabel: rMeta.effective ? `自动 · ${rMeta.shortBadge}` : '自动调度 (Auto)', badge: rMeta.effective ? '角色分工' : mobileUiText('推荐'), badgeTone: 'accent', icon: 'spark', selected: selectedAgent === 'auto', disabled: false },
    { value: 'antigravity', label: `${layout.profiles?.antigravity?.alias || 'Antigravity'}${avail.antigravity ? '' : ' (未配置)'}`, shortLabel: layout.profiles?.antigravity?.alias || 'Antigravity', badge: avail.antigravity ? '' : mobileUiText('未配置'), dot: avail.antigravity ? 'ok' : 'off', selected: selectedAgent === 'antigravity', disabled: !avail.antigravity },
    { value: 'codex', label: `${layout.profiles?.codex?.alias || 'Codex'}${avail.codex ? '' : ' (未配置)'}`, shortLabel: layout.profiles?.codex?.alias || 'Codex', badge: avail.codex ? '' : mobileUiText('未配置'), dot: avail.codex ? 'ok' : 'off', selected: selectedAgent === 'codex', disabled: !avail.codex },
    { value: 'claude', label: `${layout.profiles?.claude?.alias || 'Claude Code'}${avail.claude ? '' : ' (未配置)'}`, shortLabel: layout.profiles?.claude?.alias || 'Claude Code', badge: avail.claude ? '' : mobileUiText('未配置'), dot: avail.claude ? 'ok' : 'off', selected: selectedAgent === 'claude', disabled: !avail.claude },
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
    sandbox: { icon: ICONS.shield, cls: 'is-sandbox', title: '审批模式：离线沙盒（点击切换）' },
    turbo: { icon: ICONS.shieldAlert, cls: 'is-turbo', title: '审批模式：确认后自动推进（点击切换）' },
  }[cmp.execMode || 'turbo'] || { icon: ICONS.shield, cls: 'is-turbo', title: mobileUiText('审批模式') };

  const isPeerRemote = typeof activePeerId !== 'undefined' && Boolean(activePeerId);
  const peersList = (typeof peersOverviewState !== 'undefined' && Array.isArray(peersOverviewState.peers) && peersOverviewState.peers.length)
    ? peersOverviewState.peers
    : (typeof localPeersRoster !== 'undefined' && Array.isArray(localPeersRoster) ? localPeersRoster : []);
  const selfDisp = (typeof peersOverviewState !== 'undefined' && peersOverviewState.self?.display_name)
    || (typeof localHostTerminal !== 'undefined' && (localHostTerminal?.device_name || localHostTerminal?.hostname))
    || `${term.display_addr} (${term.hostname})`;
  const termOpts = [
    { value: 'host', label: selfDisp, shortLabel: selfDisp, badge: !isPeerRemote ? mobileUiText('当前') : mobileUiText('在线'), badgeTone: 'accent', icon: 'laptop', desc: mobileUiText('主连接电脑工作台'), selected: !isPeerRemote },
    ...peersList.map(p => ({
      value: `peer:${p.id}`,
      label: p.name,
      shortLabel: p.name,
      badge: activePeerId === p.id ? mobileUiText('当前') : (p.status === 'online' ? mobileUiText('在线') : mobileUiText('离线')),
      badgeTone: activePeerId === p.id ? 'accent' : '',
      icon: 'laptop',
      desc: p.access_scope === 'lines' ? `协作线 (${(p.allowed_lines || []).join(', ')})` : '互联电脑 · 全部工作线',
      selected: activePeerId === p.id,
    })),
    ...((typeof location !== 'undefined' && ['127.0.0.1', 'localhost', '::1'].includes(location.hostname))
      ? [{ value: '__connect_peer__', label: '连接另一台电脑…', badge: '互联', icon: 'plus', desc: '输入另一台 Veeco 电脑的配对码加入多机列表', selected: false }]
      : []),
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
      `<button type="button" class="mc-circle-btn" data-cmd="mback" aria-label="${mobileUiText('返回')}">${ICONS.back}</button>`+
      `<button type="button" class="mc-ghost-pill" data-cmd="new">完整表单</button>`+
    `</header>`+
    `<div class="mc-compose-spacer"></div>`+
    `<div class="mc-compose-body">`+
      `<div class="mc-ctx-stack">`+
        `<div class="mc-ctx-row">${richPicker({ id: 'mcCtxTerminal', title: '连接终端', ariaLabel: '选择连接终端', layout: 'detailed', extraClass: 'select-pill-mc-ctx', btnClass: 'mc-ctx-btn', options: termOpts })}</div>`+
        `<div class="mc-ctx-row">${richPicker({ id: 'mcCtxLine', title: '项目上下文', ariaLabel: '项目上下文', layout: 'compact', extraClass: 'select-pill-mc-ctx', btnClass: 'mc-ctx-btn', options: lineOpts })}</div>`+
        `<div class="mc-ctx-row">${typeof renderExecCascadePicker === 'function'
          ? (() => {
            const mProjDef = cmp.line && typeof getProjectDefaultExec === 'function' ? getProjectDefaultExec(cmp.line) : null;
            const mTemp = Boolean(mProjDef && typeof isSameExecConfig === 'function' && !isSameExecConfig(cmp.agent || 'auto', cmp.modelParams, mProjDef.agent, mProjDef.params));
            return renderExecCascadePicker({ id: 'mcCtxAgent', scope: 'mobile', lineId: cmp.line || '', isTempOverride: mTemp, agentId: cmp.agent || 'auto', modelParams: cmp.modelParams, useLogos: true, extraClass: 'select-pill-mc-ctx', btnClass: 'mc-ctx-btn', includeLocal: true });
          })()
          : richPicker({ id: 'mcCtxAgent', title: '执行引擎', ariaLabel: '选择执行引擎', layout: 'detailed', extraClass: 'select-pill-mc-ctx', btnClass: 'mc-ctx-btn', options: agentOpts })}</div>`+
      `</div>`+
      `<form id="mcComposeForm" class="mc-compose-card">`+
        (atts.length || cmp.uploading ? `<div class="mc-att-strip">`+
          atts.map(a => {
            const aUrl = typeof peerAssetUrl === 'function' ? peerAssetUrl(a.url) : a.url;
            const pUrl = a.poster_url ? (typeof peerAssetUrl === 'function' ? peerAssetUrl(a.poster_url) : a.poster_url) : '';
            if (typeof isVideoAttachment === 'function' && isVideoAttachment(a)) {
              const dur = typeof formatVideoDuration === 'function' ? formatVideoDuration(a.duration) : '';
              const thumb = pUrl
                ? `<img src="${esc(pUrl)}" alt="${esc(a.filename || '视频')}">`
                : `<span class="att-video-fallback">${ICONS.video}</span>`;
              return `<div class="mc-att-item is-video"><button type="button" class="composer-att-preview" data-cmd="vidpreview" data-key="${esc(aUrl)}" data-caption="${esc(a.filename || '视频')}" data-poster="${esc(pUrl)}" title="点击播放视频">${thumb}<span class="att-video-play" aria-hidden="true">${ICONS.play}</span>${dur ? `<span class="att-video-dur">${esc(dur)}</span>` : ''}</button><button type="button" class="mc-att-rm" data-cmd="mremovepic" data-key="${esc(a.id)}" aria-label="移除视频">×</button></div>`;
            }
            if (typeof isImageAttachment === 'function' && !isImageAttachment(a)) {
              return `<span class="composer-ctx-chip is-file" title="${esc(a.filename || mobileUiText('文件'))}"><span class="composer-ctx-chip-ico">${ICONS.fileText}</span><span class="composer-ctx-chip-label truncate">${esc(a.filename || mobileUiText('文件'))}</span><button type="button" class="composer-ctx-chip-rm" data-cmd="mremovepic" data-key="${esc(a.id)}" aria-label="移除文件">×</button></span>`;
            }
            return `<div class="mc-att-item"><img src="${esc(aUrl)}" alt="${esc(a.filename || mobileUiText('图片'))}"><button type="button" class="mc-att-rm" data-cmd="mremovepic" data-key="${esc(a.id)}" aria-label="移除图片">×</button></div>`;
          }).join('')+
          (cmp.uploading ? '<span class="mc-att-loading ap-loading-inline"><span class="lw-health-spin" aria-hidden="true"><i></i><i></i><i></i><i></i></span><span>上传中…</span></span>' : '')+
        `</div>` : '')+
        `<div class="kb-mention-wrap"><div class="kb-mention-backdrop" aria-hidden="true">${typeof formatKbMentionsHtml === 'function' ? formatKbMentionsHtml(cmp.body || '', { mode: 'backdrop', lineId: cmp.line || '' }) : ''}</div><textarea id="mcComposeInput" name="body" rows="2" data-slash-input="1" data-kb-mention="1" placeholder="向 ${esc(term.display_addr)} 提问、输入 / 用快捷模式，或下达任务…" ${cmp.busy ? 'disabled' : ''}>${esc(cmp.body)}</textarea></div>`+
        `<div class="mc-compose-bar">`+
          `<div class="mc-compose-tools">`+
            `<button type="button" class="mc-tool-btn" data-cmd="mattachmenu" data-key="compose" aria-label="${mobileUiText('添加附件')}">${ICONS.plus}</button>`+
            `<button type="button" class="mc-tool-btn ${modeMeta.cls}" data-cmd="mapprovalsheet" title="${esc(modeMeta.title)}" aria-label="选择操作审批方式">${modeMeta.icon}</button>`+
          `</div>`+
          `<div class="mc-compose-tools">`+
            `<button type="submit" id="mcComposeSend" class="mc-send-btn" ${cmp.busy || cmp.uploading ? 'disabled' : ''} aria-label="发送任务">${ICONS.send}</button>`+
          `</div>`+
        `</div>`+
      `</form>`+
    `</div>`+
  `</div>`;
}

function renderMobileDrawerHtml() {
  const tdLine = typeof todayScopeLine === 'function' ? todayScopeLine() : '';
  const g = groups(tdLine);
  const activeCount = (data?.tasks || []).filter(t => !t.archived_at && ['queued', 'running', 'publishing'].includes(t.status)).length;
  const pendingGates = (data?.pending_workflow_gates || []).filter(x => !tdLine || !x.line || x.line === tdLine);
  const waitingAppr = (data?.tasks || []).filter(t => !t.archived_at && (!tdLine || t.line === tdLine) && t.status === 'waiting' && (t.reason === 'plan_confirm' || t.reason === 'agent_question'));
  const teamPending = Number(data?.team?.pending_count || 0);
  const todoCount = g.candidates.length + pendingGates.length + g.blocked.length + waitingAppr.length + teamPending;
  const isDark = currentTheme() === 'dark';
  const navItems = [
    { label: '任务看板', cmd: 'mhome', key: '', icon: ICONS.inbox, active: (page === 'mhome' || page === 'mdeliveries') && !mobileCodexState.showArchived, count: Number(data?.bot?.counts?.action_required ?? todoCount) },
    { label: 'Veeco Bot', cmd: 'page', key: 'bot', icon: ICONS.botNav || ICONS.spark || ICONS.chat, active: page === 'bot' || page === 'today' },
    { label: mobileUiText('工作台'), cmd: 'mterminal', key: '', icon: ICONS.sliders || ICONS.laptop, active: page === 'mterminal' },
    { label: mobileUiText('定时任务'), cmd: 'page', key: 'schedules', icon: ICONS.calendarCheck, active: page === 'schedules' },
    { label: mobileUiText('团队与飞书'), cmd: 'page', key: 'team', icon: ICONS.users, active: page === 'team', count: 0 },
    { label: mobileUiText('产物文件库'), cmd: 'artifacts', key: '', icon: ICONS.folder, active: false },
    { label: mobileUiText('上下文与知识库'), cmd: 'mopensettingssec', key: 'set-sec-knowledge', icon: ICONS.book, active: page === 'settings' && typeof settingsSection !== 'undefined' && settingsSection === 'set-sec-knowledge' },
    { label: '全部设置', cmd: 'page', key: 'settings', icon: ICONS.settings, active: page === 'settings' && (typeof settingsSection === 'undefined' || settingsSection !== 'set-sec-knowledge') },
  ];

  const pinnedEntries = [
    ...(data?.lines || []).filter(l => Number(l.pinned_at || 0) > 0).map(l => ({ kind: 'line', cmd: 'org', key: l.id, title: l.name, icon: ICONS.folder, pinnedAt: Number(l.pinned_at || 0) })),
    ...(data?.tasks || []).filter(t => !t.archived_at && Number(t.pinned_at || 0) > 0).map(t => ({ kind: 'task', cmd: 'session', key: `task:${t.id}`, title: t.title, icon: ICONS.inbox, pinnedAt: Number(t.pinned_at || 0) })),
    ...(data?.candidates || []).filter(c => !c.archived_at && Number(c.pinned_at || 0) > 0).map(c => ({ kind: 'candidate', cmd: 'session', key: `candidate:${c.id}`, title: c.title, icon: ICONS.inbox, pinnedAt: Number(c.pinned_at || 0) })),
    ...(data?.agent_threads || []).filter(t => !t.archived_at && Number(t.pinned_at || 0) > 0).map(t => ({ kind: 'thread', cmd: 'thread', key: t.id, title: t.title, icon: ICONS.chat, pinnedAt: Number(t.pinned_at || 0) })),
  ].sort((a, b) => (b.pinnedAt - a.pinnedAt));
  const pinnedHtml = pinnedEntries.length
    ? `<div class="mc-drawer-sec-label">${mobileUiText('置顶')}</div><div class="mc-drawer-pinned">${pinnedEntries.map(p =>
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
        `<div class="mc-drawer-sec-label">${mobileUiText('最近')}</div>`+
        `<div class="mc-drawer-recents">${recentHtml || '<div class="mc-drawer-empty">暂无最近会话</div>'}</div>`+
      `</div>`+
      `<div class="mc-drawer-foot">`+
        `<button type="button" class="mc-drawer-cta" data-cmd="mopencompose">${ICONS.compose}<span>${mobileUiText('新建任务')}</span></button>`+
        `<div class="mc-drawer-foot-icons">`+
          `<button type="button" class="mc-circle-btn" data-cmd="toggletheme" aria-label="${mobileUiText(isDark ? '切换浅色模式' : '切换暗色模式')}">${isDark ? ICONS.sun : ICONS.moon}</button>`+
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

  if (kind === 'projectmenu') {
    posCls = 'is-top-left is-board-menu';
    const lines = Array.isArray(data?.lines) ? data.lines : [];
    content = `<div class="mc-pop-sec-label">筛选项目</div>`+
      `<button type="button" class="mc-pop-item ${!line ? 'is-selected' : ''}" data-cmd="msetline" data-key="">${ICONS.inbox}<span>${mobileUiText('全部项目')}</span><span class="mc-pop-check">${!line ? ICONS.check : ''}</span></button>`+
      lines.map(l => `<button type="button" class="mc-pop-item ${line === l.id ? 'is-selected' : ''}" data-cmd="msetline" data-key="${esc(l.id)}">${ICONS.folder}<span>${esc(l.name)}</span><span class="mc-pop-check">${line === l.id ? ICONS.check : ''}</span></button>`).join('');
  } else if (kind === 'homemenu') {
    posCls = 'is-top-right is-board-menu';
    const sm = mobileCodexState.sortMode;
    const archCount = (data?.tasks || []).filter(t => t.archived_at).length + (data?.candidates || []).filter(c => c.archived_at).length;
    content =
      `<div class="mc-pop-sec-label">视图与排序</div>`+
      `<button type="button" class="mc-pop-item ${mobileCodexState.filter === 'history' ? 'is-selected' : ''}" data-cmd="mhomefilter" data-key="history">${ICONS.list}<span>显示全部历史任务</span><span class="mc-pop-check">${mobileCodexState.filter === 'history' ? ICONS.check : ''}</span></button>`+
      `<button type="button" class="mc-pop-item ${sm === 'priority' ? 'is-selected' : ''}" data-cmd="mhomesort" data-key="priority">${ICONS.alert}<span>按优先级分组</span><span class="mc-pop-check">${sm === 'priority' ? ICONS.check : ''}</span></button>`+
      `<button type="button" class="mc-pop-item ${sm === 'org' ? 'is-selected' : ''}" data-cmd="mhomesort" data-key="org">${ICONS.folder}<span>按组织线分组</span><span class="mc-pop-check">${sm === 'org' ? ICONS.check : ''}</span></button>`+
      `<button type="button" class="mc-pop-item ${sm === 'time' ? 'is-selected' : ''}" data-cmd="mhomesort" data-key="time">${ICONS.clock}<span>按时间倒序排列</span><span class="mc-pop-check">${sm === 'time' ? ICONS.check : ''}</span></button>`+
      `<div class="mc-pop-sep"></div>`+
      `<button type="button" class="mc-pop-item ${mobileCodexState.showArchived ? 'is-selected' : ''}" data-cmd="mtogglearch">${ICONS.archive}<span>已归档任务${archCount ? ` (${archCount})` : ''}</span><span class="mc-pop-check">${mobileCodexState.showArchived ? ICONS.check : ''}</span></button>`;
  } else if (kind === 'attachmenu') {
    posCls = 'is-bottom-left';
    const isTaskSess = page === 'session' && sessionTarget?.kind === 'task' && sessionTarget?.id;
    content =
      `<button type="button" class="mc-pop-item" data-cmd="mpickmedia" data-key="camera">${ICONS.camera}<span>拍照与录像</span></button>`+
      `<button type="button" class="mc-pop-item" data-cmd="mpickmedia" data-key="photo">${ICONS.image}<span>照片、视频与文件</span></button>`+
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
        items.push(`<button type="button" class="mc-pop-item" data-cmd="togglepin" data-key="${esc(kindItem + ':' + tid)}">${isPinnedObj ? ICONS.pinOff : ICONS.pin}<span>${isPinnedObj ? mobileUiText('取消置顶') : mobileUiText('置顶')}</span></button>`);
      }
    }
    items.push(`<button type="button" class="mc-pop-item" data-cmd="artifacts">${ICONS.folder}<span>产物文件与原型</span></button>`);
    items.push(`<button type="button" class="mc-pop-item" data-cmd="mremotetakeover">${ICONS.eye}<span>浏览器与远程接管</span></button>`);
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
        items.push(`<button type="button" class="mc-pop-item" data-cmd="sessiontrace" data-key="${esc(t.id)}">${ICONS.clock}<span>执行过程与依据校验</span></button>`);
        items.push(`<button type="button" class="mc-pop-item" data-cmd="msesact" data-key="copy">${ICONS.copy}<span>复制交付正文</span></button>`);
        items.push(`<button type="button" class="mc-pop-item" data-cmd="msesact" data-key="download">${ICONS.download}<span>${mobileUiText('下载')} .md</span></button>`);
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
    inp.accept = typeof CHAT_FILE_ACCEPT === 'string' ? CHAT_FILE_ACCEPT : 'image/*,video/*';
    inp.multiple = true;
    inp.hidden = true;
    document.body.appendChild(inp);
  }
  if (!document.getElementById('mcCameraInput')) {
    const cam = document.createElement('input');
    cam.id = 'mcCameraInput';
    cam.type = 'file';
    cam.accept = 'image/*,video/*';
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
    { id: 'turbo', icon: ICONS.bolt, title: mobileUiText('自动推进'), desc: '确认后在已授权任务边界内自动推进（含 Cua 与浏览器）', tone: 'warn' },
    { id: 'plan', icon: ICONS.list, title: '先规划确认', desc: '先只读调研输出执行方案表单，批准后再动手修改' },
    { id: 'review', icon: ICONS.hand, title: '请求批准', desc: '先存入「待我确认」，编辑外部文件或启动任务前始终询问' },
    { id: 'sandbox', icon: ICONS.shield, title: '离线沙盒', desc: '仅基于已有输入分析，不能主动读取本机或 Gateway；受控只读工具尚未启用' },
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
      `<button type="button" class="mc-circle-btn" data-cmd="closemodal" aria-label="${mobileUiText('关闭')}">${ICONS.close}</button>`+
    `</div>`+
    `<div class="mc-pair-hero">`+
      `<div class="mc-pair-badge">${ICONS.laptop}<span>${esc(term.display_addr)}</span></div>`+
      `<p class="mc-sheet-sub">主机 ${esc(term.hostname)} · ${esc(term.channel?.label || mobileUiText('本机'))} · 引擎 ${esc(enginesTxt)}${term.computer_use_enabled ? ' · '+mobileUiText('Cua 就绪') : ''}</p>`+
      (term.lan_url ? `<p class="mc-pair-url mono">${mobileUiText('局域网')}：${esc(term.lan_url)}</p>` : '')+
      (term.tailscale_url ? `<p class="mc-pair-url mono">${mobileUiText('远程')} · ${esc(term.tailscale_url)}</p>` : '')+
      (term.lan_cert_sha256 ? `<p class="mc-sheet-sub mono">TLS SHA-256 ${esc(term.lan_cert_sha256.slice(0, 16))}…</p>` : '')+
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
  const isAllowed = typeof isSupportedComposerFile === 'function'
    ? isSupportedComposerFile
    : (typeof isLikelyImageFile === 'function'
      ? isLikelyImageFile
      : (f => Boolean(f && (!f.type || f.type.startsWith('image/') || f.type.startsWith('video/')))));
  const files = Array.from(fileList || []).filter(isAllowed);
  if (!files.length) {
    if (fileList && fileList.length) toast('仅支持常见图片、视频（MP4/MOV/WEBM）与文档文件');
    return;
  }
  const maxAtts = typeof CHAT_MAX_ATTACHMENTS === 'number' ? CHAT_MAX_ATTACHMENTS : 12;
  const left = maxAtts - (cmp.attachments || []).length;
  if (left <= 0) {
    toast(`单条任务最多附带 ${maxAtts} 个附件`);
    return;
  }
  const targetLine = cmp.line || line || (typeof defaultFallbackLine === 'function' ? defaultFallbackLine() : 'personal');
  cmp.uploading = true;
  if (page === 'mcompose') render();
  try {
    for (const file of files.slice(0, left)) {
      let prepared;
      if (typeof prepareComposerFilePayload === 'function') {
        try {
          prepared = await prepareComposerFilePayload(file);
        } catch (err) {
          toast(err?.message || '读取文件失败');
          continue;
        }
      } else if (typeof prepareImageUploadPayload === 'function') {
        try {
          prepared = { ...(await prepareImageUploadPayload(file)), kind: 'image' };
        } catch (err) {
          toast(err?.message || '读取图片失败');
          continue;
        }
      } else {
        if (file.size > 25 * 1024 * 1024) {
          toast(`${file.name} 超过 25MB 限制，已跳过`);
          continue;
        }
        const b64 = await new Promise((resolve, reject) => {
          const r = new FileReader();
          r.onload = () => resolve(String(r.result || ''));
          r.onerror = () => reject(new Error('读取图片失败'));
          r.readAsDataURL(file);
        });
        prepared = { filename: file.name || 'photo.png', dataUrl: b64, kind: 'image' };
      }
      const uploaded = (prepared.binary && typeof uploadOfficeBinaryFile === 'function')
        ? await uploadOfficeBinaryFile(prepared.file, targetLine, prepared.kind)
        : await api('/api/office/upload', {
          line: targetLine,
          filename: prepared.filename,
          data_base64: prepared.dataUrl,
          ...(prepared.kind === 'file' ? { kind: 'file' } : {}),
        });
      cmp.attachments.push(uploaded);
    }
    if (page !== 'mcompose') {
      mobileCodexState.prevNonComposePage = page;
      page = 'mcompose';
    }
  } catch (err) {
    toast(err?.message || '上传附件失败');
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
  const body = rawBody || (typeof defaultAttachmentPrompt === 'function' ? defaultAttachmentPrompt(atts, 'analyze') : '分析所附图片内容并给出结论');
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

  cmp.busy = true;
  render();
  try {
    const reqId = cmp.draftKey || crypto.randomUUID();
    const prio = Number(cmp.priority ?? 1);
    const fromBotContext = mobileCodexState.prevNonComposePage === 'bot' || mobileCodexState.prevNonComposePage === 'today';
    const mobOwnerBotId = (fromBotContext && typeof botState !== 'undefined' && botState?.activeBotId)
      ? (String(botState.activeBotId || 'master').trim() || 'master')
      : '';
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
      priority: prio,
      model_params: typeof compactClientModelParams === 'function' ? compactClientModelParams(cmp.modelParams) : {},
      attachments: atts.map(a => a.id),
      ...(run ? { collab_strategy: 'auto' } : {}),
      ...(mobOwnerBotId ? { owner_bot_id: mobOwnerBotId } : {}),
      target: '',
      request_id: reqId,
    });
    cmp.body = '';
    cmp.attachments = [];
    cmp._agentTouched = false;
    cmp.modelParams = {};
    cmp.draftKey = crypto.randomUUID();
    const statePromise = (typeof fetchAppState === 'function'
      ? fetchAppState({ lite: true, useEtag: false })
      : api('/api/state?lite=1')
    ).then(st => { if (st) data = st; }).catch(() => {});
    if (submitted?.id) {
      await Promise.all([
        statePromise,
        openSession(run ? 'task' : 'candidate', submitted.id),
      ]);
    } else {
      await statePromise;
      page = 'mhome';
      render();
    }
    toast(
      run
        ? (submitted?.merged
          ? (submitted.mode === 'queued'
            ? `已静默并入「${submitted.target_title || '进行中任务'}」下一轮队列`
            : `已静默并入「${submitted.target_title || '进行中任务'}」`)
          : (submitted?.sequenced
            ? `已排在「${submitted.wait_for_title || '前置任务'}」完成后自动接续`
            : '已下发到桌面终端执行'))
        : '已存入待我确认清单',
    );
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
      window.apliotNative?.haptic?.('selection')?.catch?.(() => {});
      render();
      if (typeof resetPageScroll === 'function') resetPageScroll();
      return true;
    case 'mdeliveries':
      closeMobileOverlays(true);
      page = 'mhome';
      mobileCodexState.filter = 'deliveries';
      window.apliotNative?.haptic?.('selection')?.catch?.(() => {});
      render();
      if (typeof resetPageScroll === 'function') resetPageScroll();
      return true;
    case 'msetline':
      if (line !== String(key || '')) {
        mobileCodexState.filter = 'all';
        mobileCodexState.deliveryFilter = 'all';
        mobileCodexState.showArchived = false;
        mobileCodexState.actionDeckExpanded = false;
      }
      line = String(key || '');
      mobileCodexState.activePopover = '';
      render();
      return true;
    case 'mgoalopen':
      closeMobileOverlays(true);
      page = 'bot';
      if (typeof openBotGoalTree === 'function' && key) {
        openBotGoalTree(key);
      } else {
        render();
      }
      return true;
    case 'mopensettingssec': {
      closeMobileOverlays(true);
      const sec = String(key || 'set-sec-ai');
      if (typeof settingsSection !== 'undefined') settingsSection = sec;
      page = 'settings';
      render();
      if (sec === 'set-sec-usage' && typeof loadUsageSummary === 'function' && typeof usageViewState !== 'undefined') {
        loadUsageSummary(usageViewState.days, usageViewState.line);
      } else if (sec === 'set-sec-skills' && typeof loadSkills === 'function') {
        loadSkills(false);
      }
      if (typeof resetPageScroll === 'function') resetPageScroll();
      return true;
    }
    case 'mterminal':
      closeMobileOverlays(true);
      page = 'mterminal';
      window.apliotNative?.haptic?.('selection')?.catch?.(() => {});
      render();
      if (typeof resetPageScroll === 'function') resetPageScroll();
      return true;
    case 'mdelivfilter':
      mobileCodexState.filter = 'deliveries';
      mobileCodexState.deliveryFilter = ['unacked', 'all', 'artifacts'].includes(key) ? key : 'unacked';
      render();
      return true;
    case 'mackdelivery': {
      if (!key) return true;
      await api('/api/task/ack', { id: key, acked: true, verify: true, verify_source: 'manual' });
      window.apliotNative?.haptic?.('success')?.catch?.(() => {});
      if (typeof refresh === 'function') await refresh(true);
      else render();
      toast('已标记交付验收通过');
      return true;
    }
    case 'mdecktoggle':
      mobileCodexState.actionDeckExpanded = !mobileCodexState.actionDeckExpanded;
      render();
      return true;
    case 'mlivestage':
    case 'mremotetakeover':
      closeMobileOverlays(true);
      if (typeof window.openVeecoLiveStage === 'function') {
        await window.openVeecoLiveStage({
          taskId: key || '',
          lineId: (typeof line !== 'undefined' && line) ? line : 'personal',
        });
      }
      return true;
    case 'mnativescan':
      closeMobileOverlays(true);
      if (window.apliotNative?.scanPairQr) {
        await window.apliotNative.scanPairQr().catch(err => toast(err?.message || '无法打开原生扫码'));
      } else {
        openMobilePairSheet();
      }
      return true;
    case 'mnativeswitch':
      if (window.apliotNative?.switchEndpoint) {
        await window.apliotNative.switchEndpoint(key || 'auto').catch(err => toast(err?.message || '切换通道失败'));
        toast('正在重新探测最优连接通道');
      }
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
    case 'mprojectmenu':
    case 'mhomemenu': {
      const menu = cmd === 'mprojectmenu' ? 'projectmenu' : 'homemenu';
      mobileCodexState.drawerOpen = false;
      mobileCodexState.activePopover = mobileCodexState.activePopover === menu ? '' : menu;
      render();
      return true;
    }
    case 'mhomefilter':
      mobileCodexState.filter = key || 'all';
      mobileCodexState.showArchived = false;
      mobileCodexState.activePopover = '';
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
      if (mobileCodexState.pairGenBusy) return true;
      mobileCodexState.pairGenBusy = true;
      try {
        const r = await api('/api/device/pair', {});
        mobileCodexState.pairResult = r;
        openMobilePairSheet();
      } finally {
        mobileCodexState.pairGenBusy = false;
      }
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
          if (typeof command === 'function') command('sessiontrace', key || sessionTarget?.id || '');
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
  mobileSwipes = bindMobileSwipes();

  document.addEventListener('input', e => {
    if (e.target?.id !== 'mcComposeInput') return;
    mobileCodexState.compose.body = e.target.value;
  });

  document.addEventListener('paste', e => {
    if (page !== 'mcompose') return;
    if (e.target?.id !== 'mcComposeInput' && !e.target?.closest?.('#mcComposeForm')) return;
    if (typeof handleComposerPasteEvent === 'function') {
      handleComposerPasteEvent(e, {
        scope: 'mcompose',
        line: mobileCodexState.compose.line || line || (typeof defaultFallbackLine === 'function' ? defaultFallbackLine() : 'personal'),
        focusId: 'mcComposeInput',
        targetEl: e.target instanceof Element ? e.target : null,
        uploadFilesFn: files => uploadMobileComposeImages(files),
        onUploadedAttachments: items => {
          const maxAtts = typeof CHAT_MAX_ATTACHMENTS === 'number' ? CHAT_MAX_ATTACHMENTS : 12;
          mobileCodexState.compose.attachments = mobileCodexState.compose.attachments || [];
          const left = Math.max(0, maxAtts - mobileCodexState.compose.attachments.length);
          const next = items.slice(0, left);
          mobileCodexState.compose.attachments.push(...next);
          render();
          return next.length;
        },
      });
      return;
    }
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
        } else if ((page === 'bot' || page === 'today' || page === 'agent') && typeof uploadComposerImageFiles === 'function') {
          uploadComposerImageFiles(t.files, 'agent', {
            line: line || (typeof defaultFallbackLine === 'function' ? defaultFallbackLine() : 'personal'),
            focusId: 'agentInput',
          });
        } else {
          uploadMobileComposeImages(t.files);
        }
      }
      t.value = '';
      return;
    }
    if (t.id === 'mcCtxTerminal') {
      const val = String(t.value || '');
      if (val === '__pair__') {
        t.value = (typeof activePeerId !== 'undefined' && activePeerId) ? `peer:${activePeerId}` : 'host';
        if (typeof syncApPickerButton === 'function') syncApPickerButton(t);
        openMobilePairSheet();
        return;
      }
      if (val === '__connect_peer__') {
        t.value = (typeof activePeerId !== 'undefined' && activePeerId) ? `peer:${activePeerId}` : 'host';
        if (typeof syncApPickerButton === 'function') syncApPickerButton(t);
        if (typeof openConnectPeerModal === 'function') openConnectPeerModal();
        return;
      }
      if (val === 'host' && typeof switchActivePeer === 'function') {
        switchActivePeer('');
        return;
      }
      if (val.startsWith('peer:') && typeof switchActivePeer === 'function') {
        switchActivePeer(val.slice(5));
        return;
      }
      return;
    }
    if (t.id === 'mcCtxLine') {
      mobileCodexState.compose.line = t.value || 'personal';
      if (!mobileCodexState.compose._agentTouched) {
        ensureComposeDefaults();
        render();
      }
      return;
    }
    if (t.id === 'mcCtxAgent') {
      mobileCodexState.compose.agent = t.value || 'auto';
      mobileCodexState.compose._agentTouched = true;
      if (mobileCodexState.compose.modelParams) mobileCodexState.compose.modelParams.model = '';
      mobileCodexState.compose.flow = mobileCodexState.compose.agent === 'local' ? 'archive' : 'auto';
      if (typeof recordLastExecSelection === 'function') {
        recordLastExecSelection(mobileCodexState.compose.line || '', mobileCodexState.compose.agent, mobileCodexState.compose.modelParams);
      }
      render();
      return;
    }
    if (t.id === 'mcComposePrio') {
      mobileCodexState.compose.priority = Number(t.value ?? 1);
      return;
    }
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
      if (f.dataset.busy) return;
      const code = String(f.elements.code?.value || '').trim();
      if (!code) { toast('请输入配对码'); return; }
      const btns = f.querySelectorAll('button:not([disabled])');
      f.dataset.busy = '1';
      btns.forEach(b => { b.disabled = true; });
      try {
        await pair(code);
        close();
        toast('配对成功');
      } catch (err) {
        toast(err?.message || '配对码无效');
      } finally {
        delete f.dataset.busy;
        btns.forEach(b => { b.disabled = false; });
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

  window.onVeecoMobileConnection = function onVeecoMobileConnection() {
    if (typeof render === 'function' && typeof data !== 'undefined' && data && isMobileViewport()) {
      render();
    }
  };

  let _lastMobViewport = isMobileViewport();
  window.addEventListener('resize', () => {
    const nowMob = isMobileViewport();
    const crossedBreakpoint = nowMob !== _lastMobViewport;
    _lastMobViewport = nowMob;
    if (typeof page === 'undefined') return;
    const isMobPage = page === 'mhome' || page === 'mcompose' || page === 'mdeliveries' || page === 'mterminal';
    if (!nowMob && (isMobPage || mobileCodexState.drawerOpen || mobileCodexState.activePopover)) {
      mobileCodexState.drawerOpen = false;
      mobileCodexState.activePopover = '';
      if (isMobPage) {
        page = 'bot';
      }
      if (typeof renderMobileTabbar === 'function') renderMobileTabbar();
      if (typeof render === 'function' && data) render();
    } else if (crossedBreakpoint && typeof render === 'function' && typeof data !== 'undefined' && data && (page === 'session' || page === 'agent' || page === 'bot' || page === 'today')) {
      if (typeof renderMobileTabbar === 'function') renderMobileTabbar();
      render();
    } else if (typeof renderMobileTabbar === 'function' && typeof data !== 'undefined' && data) {
      renderMobileTabbar();
    }
  });

  // Veeco v0.7.0 CSP-clean Live Stage viewer (canvas + createImageBitmap, zero data:/blob: URLs, zero inline styles).
  window.openVeecoLiveStage = async function openVeecoLiveStage(opts = {}) {
    const mode = opts.mode || 'desktop';
    const taskId = opts.taskId || '';
    const lineId = opts.lineId || 'personal';
    let started;
    try {
      started = await api('/api/live-stage/start', { mode, task_id: taskId, line_id: lineId, quality: 'auto', keep_awake: true });
    } catch (err) {
      if (typeof toast === 'function') toast(err?.message || '无法开启电脑实时界面');
      return;
    }
    const session = started?.session;
    if (!session || !session.session_id) return;
    const sid = session.session_id;
    let active = true;
    const html = '<div class="live-stage-shell">'
      + '<div class="connect-qr-tabs" role="tablist">'
      + '<button type="button" class="connect-qr-tab is-active" data-ls-mode="desktop">全屏桌面</button>'
      + '<button type="button" class="connect-qr-tab" data-ls-mode="window">单窗口</button>'
      + '<button type="button" class="connect-qr-tab" data-ls-mode="browser">浏览器</button>'
      + '</div>'
      + '<canvas id="veecoLiveStageCanvas" class="live-stage-canvas" width="960" height="540"></canvas>'
      + '<div class="live-stage-pilot-bar">'
      + '<span id="veecoLiveStagePilotEngineSlot"></span>'
      + '<input id="veecoLiveStagePilotInput" class="live-stage-pilot-input" type="text" placeholder="输入或语音下达操作…" />'
      + '<button type="button" class="btn-ghost btn-sm" id="veecoLiveStagePilotMic" aria-label="语音输入">语音</button>'
      + '<button type="button" class="primary btn-sm" id="veecoLiveStagePilotSend">发送</button>'
      + '</div>'
      + '<div class="modal-actions">'
      + '<button type="button" class="btn-ghost" id="veecoLiveStageHandback">交还 Agent</button>'
      + '<button type="button" class="primary" id="veecoLiveStageClose">关闭</button>'
      + '</div></div>';
    if (typeof show === 'function') {
      show('电脑实时界面', html, { wide: true });
    }
    const dismissModal = () => {
      if (typeof closeModal === 'function') closeModal();
      else document.getElementById('modal')?.close?.();
    };
    const canvas = document.getElementById('veecoLiveStageCanvas');
    const ctx = canvas ? canvas.getContext('2d') : null;
    const cleanup = () => {
      if (!active) return;
      active = false;
      api('/api/live-stage/stop', { session_id: sid }).catch(() => {});
    };
    const framePath = '/api/live-stage/frame/' + encodeURIComponent(sid);
    const frameUrl = (typeof peerAssetUrl === 'function') ? peerAssetUrl(framePath) : framePath;
    const pump = async () => {
      while (active && canvas && ctx && document.body.contains(canvas)) {
        try {
          const r = await fetch(frameUrl, { credentials: 'same-origin', cache: 'no-store' });
          if (r.ok) {
            const buf = await r.arrayBuffer();
            const mime = r.headers.get('Content-Type') || 'image/jpeg';
            const bmp = await createImageBitmap(new Blob([buf], { type: mime }));
            if (canvas.width !== bmp.width || canvas.height !== bmp.height) {
              canvas.width = bmp.width;
              canvas.height = bmp.height;
            }
            ctx.drawImage(bmp, 0, 0);
            if (typeof bmp.close === 'function') bmp.close();
          }
        } catch {
          // transient poll failure; retry next tick
        }
        await new Promise((res) => setTimeout(res, 350));
      }
      if (active) cleanup();
    };
    document.querySelectorAll('[data-ls-mode]').forEach((btn) => {
      btn.addEventListener('click', () => {
        const nextMode = btn.dataset.lsMode || 'desktop';
        document.querySelectorAll('[data-ls-mode]').forEach((x) => x.classList.toggle('is-active', x === btn));
        api('/api/live-stage/switch', { session_id: sid, mode: nextMode }).catch(() => {});
      });
    });
    if (canvas) {
      canvas.addEventListener('click', (ev) => {
        const rect = canvas.getBoundingClientRect();
        const fit = Math.min(rect.width / Math.max(1, canvas.width), rect.height / Math.max(1, canvas.height));
        const drawW = canvas.width * fit;
        const drawH = canvas.height * fit;
        const ox = (rect.width - drawW) / 2;
        const oy = (rect.height - drawH) / 2;
        const nx = Math.max(0, Math.min(1, ((ev.clientX - rect.left) - ox) / Math.max(1, drawW)));
        const ny = Math.max(0, Math.min(1, ((ev.clientY - rect.top) - oy) / Math.max(1, drawH)));
        api('/api/live-stage/input', { session_id: sid, kind: 'click', x: nx, y: ny }).catch(() => {});
      });
    }
    const pilotInput = document.getElementById('veecoLiveStagePilotInput');
    const pilotMic = document.getElementById('veecoLiveStagePilotMic');
    const pilotSend = document.getElementById('veecoLiveStagePilotSend');
    const SpeechRec = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (pilotMic && !SpeechRec) {
      pilotMic.hidden = true;
    } else if (pilotMic && SpeechRec) {
      let rec = null;
      pilotMic.addEventListener('click', () => {
        if (rec) {
          try { rec.stop(); } catch {}
          rec = null;
          pilotMic.textContent = '语音';
          return;
        }
        rec = new SpeechRec();
        rec.lang = 'zh-CN';
        rec.interimResults = true;
        pilotMic.textContent = '停止';
        rec.onresult = (ev) => {
          const text = Array.from(ev.results || []).map((r) => r[0]?.transcript || '').join('');
          if (pilotInput) pilotInput.value = text;
        };
        rec.onend = () => {
          rec = null;
          pilotMic.textContent = '语音';
        };
        rec.onerror = () => {
          rec = null;
          pilotMic.textContent = '语音';
        };
        try { rec.start(); } catch { rec = null; pilotMic.textContent = '语音'; }
      });
    }
    const pilotEngineSlot = document.getElementById('veecoLiveStagePilotEngineSlot');
    let selectedPilotEngine = '';
    try { selectedPilotEngine = localStorage.getItem('veeco.livestage.pilotEngine') || ''; } catch {}
    const renderPilotEnginePicker = (pf) => {
      if (!pilotEngineSlot) return;
      const list = Array.isArray(pf?.pilot_engines) ? pf.pilot_engines : [];
      const autoLabel = pf?.pilot_engine?.label || '自动';
      if (selectedPilotEngine && !list.some((e) => e && e.id === selectedPilotEngine)) {
        selectedPilotEngine = '';
      }
      if (typeof richPicker === 'function') {
        const opts = [
          { value: 'auto', label: `自动（${autoLabel}）`, shortLabel: '自动', selected: !selectedPilotEngine },
          ...list.map((e) => ({
            value: e.id || '',
            label: e.restricted ? `${e.label || e.id}（额度受限）` : (e.label || e.id),
            shortLabel: (e.label || e.id || '').slice(0, 8),
            selected: selectedPilotEngine === (e.id || ''),
          })),
        ];
        pilotEngineSlot.innerHTML = richPicker({ id: 'veecoLiveStagePilotEngine', name: 'pilot_engine', options: opts, extraClass: 'select-pill-inline' });
        const selEl = document.getElementById('veecoLiveStagePilotEngine');
        if (selEl) {
          selEl.addEventListener('change', () => {
            selectedPilotEngine = selEl.value === 'auto' ? '' : selEl.value;
            try { localStorage.setItem('veeco.livestage.pilotEngine', selectedPilotEngine); } catch {}
          });
        }
        if (typeof syncAllApPickers === 'function') syncAllApPickers();
      }
    };
    api('/api/live-stage/preflight').then(renderPilotEnginePicker).catch(() => {});
    const pollPilotDone = async () => {
      let lastSeen = '';
      for (let i = 0; i < 40 && active; i += 1) {
        await new Promise((res) => setTimeout(res, 1200));
        if (!active) break;
        try {
          const st = await api('/api/live-stage/pilot?session_id=' + encodeURIComponent(sid));
          const p = st?.pilot;
          if (!p) break;
          if (!p.active && p.status && p.status !== 'idle') {
            if (p.summary && p.summary !== lastSeen && typeof toast === 'function') {
              lastSeen = p.summary;
              toast(p.summary);
            }
            break;
          }
        } catch {
          break;
        }
      }
    };
    const sendPilot = async (confirmed = false) => {
      const cmd = (pilotInput?.value || '').trim();
      if (!cmd) return;
      try {
        const res = await api('/api/live-stage/pilot', {
          session_id: sid,
          instruction: cmd,
          confirmed,
          engine: selectedPilotEngine || 'auto',
        });
        if (res?.status === 'confirm_required') {
          if (typeof confirm === 'function' && confirm('检测到高危操作，确认交由 Pilot 执行？\n' + cmd)) {
            await sendPilot(true);
          }
        } else if (res?.ok) {
          if (pilotInput) pilotInput.value = '';
          if (typeof toast === 'function') toast('Pilot 已接收指令');
          pollPilotDone();
        } else if (typeof toast === 'function') {
          toast(res?.reason || 'Pilot 暂已避让');
        }
      } catch (err) {
        if (typeof toast === 'function') toast(err?.message || 'Pilot 指令发送失败');
      }
    };
    if (pilotSend) pilotSend.addEventListener('click', () => { sendPilot(false); });
    if (pilotInput) pilotInput.addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); sendPilot(false); } });
    const closeBtn = document.getElementById('veecoLiveStageClose');
    if (closeBtn) closeBtn.addEventListener('click', () => { cleanup(); dismissModal(); });
    const hbBtn = document.getElementById('veecoLiveStageHandback');
    if (hbBtn) hbBtn.addEventListener('click', () => {
      active = false;
      api('/api/live-stage/handback', { session_id: sid, task_id: taskId }).finally(dismissModal);
    });
    pump();
  };
}
