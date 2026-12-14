'use strict';

/**
 * Veeco Secretary (Veeco Bot v4) — Multi-Task DAG Canvas Engine.
 *
 * Implements:
 * - 3 states sharing the exact left anchor (left: 14px): collapsed (40px), compact (~236px), panoramic (flex: 1)
 * - Smart stage folding for N > 6 (supports 20–50+ nodes cleanly)
 * - BFS causal lineage highlight (ancestors ∪ {focus} ∪ descendants) with .is-dimmed (0.26)
 * - 4 semantic SVG Bézier edge styles + safe horizontal gutter routing for long cross-stage edges
 * - Wheel zoom (0.5x–1.6x), pointer drag pan, fit-to-view, and minimap
 * - Strict CSP: zero inline `style="..."` in HTML templates; all geometry via CSSOM after mount
 */

const _BG_MODE_KEY = 'veeco.botGraphMode.v1:';
const BOT_GRAPH_STATE = {
  modeByMatter: Object.create(null), // matterId -> 'compact' | 'collapsed' | null (viewport default)
  panoramicMatterId: '',
  filterByMatter: {},     // matterId -> 'focus' | 'all' | 'running' | 'blocked' | 'done' | 'waiting'
  expandedStages: {},     // `${matterId}:${stageIdx}` -> true
  panZoom: {},            // matterId -> { scale, tx, ty }
  legendOpen: false,
};

function _bgEsc(v) {
  return typeof esc === 'function'
    ? esc(v)
    : String(v ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}

function getBotGraphMode(matterId, isNarrowViewport = false) {
  if (matterId && BOT_GRAPH_STATE.panoramicMatterId === matterId) return 'panoramic';
  const modes = BOT_GRAPH_STATE.modeByMatter;
  if (matterId && modes[matterId] === undefined) {
    let saved;
    try { saved = localStorage.getItem(_BG_MODE_KEY + matterId); } catch {}
    modes[matterId] = saved === 'collapsed' || saved === 'compact' ? saved : null;
  }
  return modes[matterId] || (isNarrowViewport ? 'collapsed' : 'compact');
}

function setBotGraphMode(matterId, mode) {
  if (!matterId) return;
  if (mode === 'restore') {
    BOT_GRAPH_STATE.panoramicMatterId = '';
    return;
  }
  if (mode === 'panoramic') {
    BOT_GRAPH_STATE.panoramicMatterId = matterId;
  } else if (mode === 'collapsed' || mode === 'compact') {
    // Exit, live output and direct input all send compact to dismiss the temporary panorama.
    const leavingPanorama = BOT_GRAPH_STATE.panoramicMatterId === matterId;
    if (leavingPanorama) BOT_GRAPH_STATE.panoramicMatterId = '';
    if (!leavingPanorama || mode === 'collapsed') {
      BOT_GRAPH_STATE.modeByMatter[matterId] = mode;
      try { localStorage.setItem(_BG_MODE_KEY + matterId, mode); } catch {}
    }
  }
  if (typeof hideApTooltip === 'function') hideApTooltip();
}

function getBotGraphFilter(matterId, mode) {
  const saved = BOT_GRAPH_STATE.filterByMatter[matterId];
  if (mode === 'panoramic') {
    if (!saved) return 'all';
    if (saved === 'focus') return 'lineage';
    return ['all', 'lineage', 'running', 'blocked', 'done', 'waiting'].includes(saved) ? saved : 'all';
  }
  if (!saved) return 'focus';
  if (saved === 'lineage') return 'focus';
  return ['focus', 'running', 'blocked'].includes(saved) ? saved : 'focus';
}

function setBotGraphFilter(matterId, flt) {
  if (!matterId) return;
  BOT_GRAPH_STATE.filterByMatter[matterId] = flt;
}

function toggleBotGraphStageExpanded(matterId, stageIdx) {
  const k = `${matterId}:${stageIdx}`;
  BOT_GRAPH_STATE.expandedStages[k] = !BOT_GRAPH_STATE.expandedStages[k];
}

function computeBotGraphLineage(nodes, edges, focusId) {
  const valid = new Set((nodes || []).map(n => n.id));
  if (!focusId || !valid.has(focusId)) {
    return { ancestors: new Set(), descendants: new Set(), lineage: new Set(), directParents: new Set() };
  }
  const parents = new Map();
  const children = new Map();
  for (const e of (edges || [])) {
    if (!children.has(e.src_node_id)) children.set(e.src_node_id, []);
    children.get(e.src_node_id).push(e.dst_node_id);
    if (!parents.has(e.dst_node_id)) parents.set(e.dst_node_id, []);
    parents.get(e.dst_node_id).push(e.src_node_id);
  }
  const directParents = new Set((parents.get(focusId) || []).filter(id => valid.has(id)));
  const ancestors = new Set();
  const q1 = [focusId];
  while (q1.length) {
    const cur = q1.shift();
    for (const p of (parents.get(cur) || [])) {
      if (valid.has(p) && !ancestors.has(p)) {
        ancestors.add(p);
        q1.push(p);
      }
    }
  }
  const descendants = new Set();
  const q2 = [focusId];
  while (q2.length) {
    const cur = q2.shift();
    for (const c of (children.get(cur) || [])) {
      if (valid.has(c) && !descendants.has(c)) {
        descendants.add(c);
        q2.push(c);
      }
    }
  }
  const lineage = new Set([focusId, ...ancestors, ...descendants]);
  return { ancestors, descendants, lineage, directParents };
}

const _BG_ICONS = {
  collapse: '<svg class="bg-ico" viewBox="0 0 16 16" aria-hidden="true"><path d="M3 3.5h10"/><path d="M4.5 11.5 8 8l3.5 3.5"/></svg>',
  expand: '<svg class="bg-ico" viewBox="0 0 16 16" aria-hidden="true"><path d="M9.5 3H13v3.5"/><path d="M13 3 8.8 7.2"/><path d="M6.5 13H3V9.5"/><path d="M3 13l4.2-4.2"/></svg>',
  shrink: '<svg class="bg-ico" viewBox="0 0 16 16" aria-hidden="true"><path d="M13 3 9.2 6.8"/><path d="M9.2 3.5v3.3h3.3"/><path d="M3 13l3.8-3.8"/><path d="M6.8 12.5V9.2H3.5"/></svg>',
  plus: '<svg class="bg-ico" viewBox="0 0 16 16" aria-hidden="true"><path d="M8 3.5v9"/><path d="M3.5 8h9"/></svg>',
  minus: '<svg class="bg-ico" viewBox="0 0 16 16" aria-hidden="true"><path d="M3.5 8h9"/></svg>',
  fit: '<svg class="bg-ico" viewBox="0 0 16 16" aria-hidden="true"><rect x="3" y="3" width="10" height="10" rx="2"/><circle cx="8" cy="8" r="1.4" fill="currentColor" stroke="none"/></svg>',
  help: '<svg class="bg-ico" viewBox="0 0 16 16" aria-hidden="true"><circle cx="8" cy="8" r="5.8"/><path d="M6.3 6.3a1.8 1.8 0 0 1 3.3.9c0 1.1-1.6 1.4-1.6 2.3"/><circle cx="8" cy="11.4" r="0.6" fill="currentColor" stroke="none"/></svg>',
  chevRight: '<svg class="bot-chev-ico is-xs" viewBox="0 0 16 16" aria-hidden="true"><path d="M6 4.2 10 8l-4 3.8"/></svg>',
  chevDown: '<svg class="bot-chev-ico is-xs" viewBox="0 0 16 16" aria-hidden="true"><path d="M4.2 6 8 9.8 11.8 6"/></svg>',
  graph: '<svg class="bg-ico is-sm" viewBox="0 0 16 16" aria-hidden="true"><circle cx="3.6" cy="8" r="1.6"/><circle cx="12.4" cy="4.2" r="1.6"/><circle cx="12.4" cy="11.8" r="1.6"/><path d="M5.2 7.4 10.8 4.8M5.2 8.6 10.8 11.2"/></svg>',
  expandSm: '<svg class="bg-ico is-xs" viewBox="0 0 16 16" aria-hidden="true"><path d="M9.5 3H13v3.5"/><path d="M13 3 8.8 7.2"/><path d="M6.5 13H3V9.5"/><path d="M3 13l4.2-4.2"/></svg>',
  arrowUpRight: '<svg class="bg-ico is-xs" viewBox="0 0 16 16" aria-hidden="true"><path d="M5.2 10.8 11 5"/><path d="M6.6 5H11v4.4"/></svg>',
};

function _bgStatusLabel(st) {
  if (st === 'done') return '已完成';
  if (st === 'running') return '执行中';
  if (st === 'blocked' || st === 'failed') return '受阻';
  if (st === 'paused') return '已暂停';
  return '等待中';
}

function _bgStatusGlyph(st) {
  if (st === 'done') {
    return '<svg class="bg-st-ico is-done" viewBox="0 0 16 16" aria-hidden="true"><title>已完成</title><path d="M3.4 8.3 6.5 11.4 12.6 4.8"/></svg>';
  }
  if (st === 'running') {
    return '<svg class="bg-st-ico is-running" viewBox="0 0 16 16" aria-hidden="true"><title>执行中</title><circle class="bg-st-track" cx="8" cy="8" r="4.8"/><path class="bg-st-arc" d="M8 3.2A4.8 4.8 0 1 1 3.55 9.85"/></svg>';
  }
  if (st === 'blocked' || st === 'failed') {
    return '<svg class="bg-st-ico is-blocked" viewBox="0 0 16 16" aria-hidden="true"><title>受阻</title><circle cx="8" cy="8" r="3.2" fill="currentColor" stroke="none"/></svg>';
  }
  if (st === 'paused') {
    return '<svg class="bg-st-ico is-paused" viewBox="0 0 16 16" aria-hidden="true"><title>已暂停</title><path d="M6 4.2v7.6M10 4.2v7.6"/></svg>';
  }
  return '<svg class="bg-st-ico is-waiting" viewBox="0 0 16 16" aria-hidden="true"><title>等待中</title><circle cx="8" cy="8" r="4.6"/></svg>';
}

function _bgFormatClock(ts) {
  const n = Number(ts || 0);
  if (!n) return '';
  try {
    const d = new Date(n * 1000);
    return `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`;
  } catch {
    return '';
  }
}

function _bgFormatElapsed(startedAt, finishedAt) {
  const st = Number(startedAt || 0);
  if (st <= 0) return '';
  const end = Number(finishedAt || 0) || Math.floor(Date.now() / 1000);
  const diff = Math.max(0, end - st);
  if (diff < 60) return `${diff}s`;
  if (diff < 3600) {
    const m = Math.floor(diff / 60);
    const s = diff % 60;
    return s ? `${m}m${String(s).padStart(2, '0')}s` : `${m}m`;
  }
  const h = Math.floor(diff / 3600);
  const m = Math.floor((diff % 3600) / 60);
  return m ? `${h}h${String(m).padStart(2, '0')}m` : `${h}h`;
}

function _bgCollabBadgeHtml(nd) {
  const b = nd && typeof nd.collab_badge === 'object' ? nd.collab_badge : null;
  if (!b || !b.label) return '';
  const mode = String(b.mode || 'collab').replace(/[^a-z0-9_-]/gi, '');
  const title = b.full_label || b.label;
  return `<span class="bg-collab-tag is-${_bgEsc(mode)}" title="${_bgEsc(title)}">${_bgEsc(b.label)}</span>`;
}

function _bgNodeFooter(nd, opts = {}) {
  const isBlk = nd.status === 'blocked' || nd.status === 'failed';
  const isRun = nd.status === 'running';
  const isDone = nd.status === 'done';
  const isWait = nd.status === 'waiting' || nd.status === 'paused';
  const runner = String(nd.runner || '').trim();
  const prog = String(nd.progress_text || '').trim();

  if (isBlk) {
    return { left: String(nd.error_summary || '执行受阻'), right: '' };
  }
  if (isRun) {
    if (/^\d{1,3}%$/.test(prog)) {
      return { left: [runner || 'Agent', '执行中'].join(' · '), right: prog };
    }
    const elapsed = String(nd.elapsed_text || '').trim() || _bgFormatElapsed(nd.started_at, 0);
    const left = [runner || 'Agent', prog || '执行中'].filter(Boolean).join(' · ');
    return { left, right: elapsed };
  }
  if (isDone) {
    const label = opts.isDirectParent ? (prog || '上游') : (prog || '已完成');
    const left = [runner || 'Agent', label].filter(Boolean).join(' · ');
    const right = _bgFormatClock(nd.finished_at || nd.updated_at);
    return { left, right };
  }
  if (isWait) {
    const left = prog || (nd.status === 'paused' ? '已暂停' : '等待上游通过');
    return { left, right: '' };
  }
  return { left: [runner, prog].filter(Boolean).join(' · '), right: '' };
}

/**
 * Deterministic smart stage-folding model for Compact view (N > 6).
 * Returns columns: Array<{ stageIdx, stageLabel, kind: 'cluster'|'cards', cards, overflow, clusterStats, allNodeIds }>
 */
function _buildCompactFoldModel(matterId, graph, focusId, filterMode) {
  const nodes = Array.isArray(graph?.nodes) ? graph.nodes : [];
  const edges = Array.isArray(graph?.edges) ? graph.edges : [];
  const stages = Array.isArray(graph?.stages) ? graph.stages : [];
  const { directParents } = computeBotGraphLineage(nodes, edges, focusId);
  const byId = new Map(nodes.map(n => [n.id, n]));
  const foldEnabled = nodes.length > 6;

  const cols = [];
  for (const stg of stages) {
    const stageNodes = (stg.node_ids || []).map(id => byId.get(id)).filter(Boolean);
    if (!stageNodes.length) continue;
    const isExpanded = Boolean(BOT_GRAPH_STATE.expandedStages[`${matterId}:${stg.stage_idx}`]);

    // Filter mode override (running / blocked)
    if (filterMode === 'running' || filterMode === 'blocked') {
      const wanted = stageNodes.filter(n => (filterMode === 'blocked' ? (n.status === 'blocked' || n.status === 'failed') : n.status === 'running'));
      if (!wanted.length) {
        cols.push({
          stageIdx: stg.stage_idx,
          stageLabel: stg.stage_label,
          kind: 'cluster',
          clusterTone: stg.done === stg.total ? 'done' : 'waiting',
          cards: [],
          overflow: null,
          allNodeIds: stageNodes.map(n => n.id),
          stats: stg,
        });
        continue;
      }
      cols.push({
        stageIdx: stg.stage_idx,
        stageLabel: stg.stage_label,
        kind: 'cards',
        cards: wanted.slice(0, 4),
        overflow: wanted.length > 4 ? _summarizeOverflow(wanted.slice(4)) : null,
        allNodeIds: stageNodes.map(n => n.id),
        stats: stg,
      });
      continue;
    }

    if (!foldEnabled || isExpanded || stageNodes.length <= 3) {
      cols.push({
        stageIdx: stg.stage_idx,
        stageLabel: stg.stage_label,
        kind: 'cards',
        cards: stageNodes,
        overflow: null,
        allNodeIds: stageNodes.map(n => n.id),
        stats: stg,
      });
      continue;
    }

    const hasFocusOrParent = stageNodes.some(n => n.id === focusId || directParents.has(n.id));
    const allDone = stageNodes.every(n => n.status === 'done');
    const allWaiting = stageNodes.every(n => n.status === 'waiting');

    if (allDone && !hasFocusOrParent && stageNodes.length >= 2) {
      cols.push({
        stageIdx: stg.stage_idx,
        stageLabel: stg.stage_label,
        kind: 'cluster',
        clusterTone: 'done',
        cards: [],
        overflow: null,
        allNodeIds: stageNodes.map(n => n.id),
        stats: stg,
      });
      continue;
    }

    if (allWaiting && !hasFocusOrParent && stageNodes.length >= 2) {
      cols.push({
        stageIdx: stg.stage_idx,
        stageLabel: stg.stage_label,
        kind: 'cluster',
        clusterTone: 'waiting',
        cards: [],
        overflow: null,
        allNodeIds: stageNodes.map(n => n.id),
        stats: stg,
      });
      continue;
    }

    // Active stage priority selection:
    // focus > direct causal parent > all blocked > running (max 3 regular cards)
    const picked = [];
    const pickedIds = new Set();
    const pushNode = n => {
      if (n && !pickedIds.has(n.id)) {
        pickedIds.add(n.id);
        picked.push(n);
      }
    };
    const focusNode = stageNodes.find(n => n.id === focusId);
    if (focusNode) pushNode(focusNode);
    for (const n of stageNodes) {
      if (directParents.has(n.id)) pushNode(n);
    }
    for (const n of stageNodes) {
      if (n.status === 'blocked' || n.status === 'failed') pushNode(n);
    }
    const maxRegular = focusNode ? 2 : 3;
    for (const n of stageNodes) {
      if (picked.length >= maxRegular) break;
      if (n.status === 'running') pushNode(n);
    }
    if (!picked.length) {
      for (const n of stageNodes) {
        if (picked.length >= 2) break;
        pushNode(n);
      }
    }

    // Keep original sort order among picked
    const orderedPicked = stageNodes.filter(n => pickedIds.has(n.id));
    const rest = stageNodes.filter(n => !pickedIds.has(n.id));

    cols.push({
      stageIdx: stg.stage_idx,
      stageLabel: stg.stage_label,
      kind: 'cards',
      cards: orderedPicked,
      overflow: rest.length ? _summarizeOverflow(rest) : null,
      allNodeIds: stageNodes.map(n => n.id),
      stats: stg,
    });
  }
  return cols;
}

function _summarizeOverflow(rest) {
  const dn = rest.filter(n => n.status === 'done').length;
  const rn = rest.filter(n => n.status === 'running').length;
  const blk = rest.filter(n => n.status === 'blocked' || n.status === 'failed').length;
  const wt = rest.filter(n => n.status === 'waiting' || n.status === 'paused').length;
  const bits = [];
  if (dn) bits.push(`${dn}完`);
  if (rn) bits.push(`${rn}跑`);
  if (blk) bits.push(`${blk}卡`);
  if (wt) bits.push(`${wt}等`);
  return { count: rest.length, lead: `+${rest.length} 项`, detail: bits.join(' '), label: `+${rest.length} 项 · ${bits.join(' ')}`, nodeIds: rest.map(n => n.id) };
}

function _renderCollapsedStripHtml(matterId, graph, focusId) {
  const nodes = Array.isArray(graph?.nodes) ? graph.nodes : [];
  const stages = Array.isArray(graph?.stages) ? graph.stages : [];
  const byId = new Map(nodes.map(n => [n.id, n]));
  const total = nodes.length;

  // Build compact causal breadcrumb chips across stages
  const crumbs = [];
  for (const stg of stages) {
    const sNodes = (stg.node_ids || []).map(id => byId.get(id)).filter(Boolean);
    const focusIn = sNodes.find(n => n.id === focusId);
    const blockedIn = sNodes.filter(n => (n.status === 'blocked' || n.status === 'failed') && n.id !== focusId);
    const runningIn = sNodes.filter(n => n.status === 'running' && n.id !== focusId);
    if (sNodes.every(n => n.status === 'done') && !focusIn) {
      crumbs.push(`<button type="button" class="bg-crumb is-done" data-cmd="botgraphmode" data-key="${_bgEsc(matterId)}" data-mode="compact">${_bgStatusGlyph('done')} ${_bgEsc(stg.stage_label.replace(/^\d+\s*/, ''))} ${stg.done}/${stg.total}</button>`);
    } else if (sNodes.every(n => n.status === 'waiting') && !focusIn) {
      crumbs.push(`<button type="button" class="bg-crumb is-waiting" data-cmd="botgraphmode" data-key="${_bgEsc(matterId)}" data-mode="compact">${_bgStatusGlyph('waiting')} ${_bgEsc(stg.stage_label.replace(/^\d+\s*/, ''))} ${stg.done}/${stg.total}</button>`);
    } else {
      if (focusIn) {
        const cls = focusIn.status === 'blocked' ? 'is-blocked is-selected' : 'is-selected';
        crumbs.push(`<button type="button" class="bg-crumb ${cls}" data-cmd="botselectnode" data-matter="${_bgEsc(matterId)}" data-node="${_bgEsc(focusIn.id)}">${_bgStatusGlyph(focusIn.status)} ${_bgEsc(focusIn.slug || focusIn.title)}</button>`);
      }
      for (const b of blockedIn.slice(0, 1)) {
        crumbs.push(`<button type="button" class="bg-crumb is-blocked" data-cmd="botselectnode" data-matter="${_bgEsc(matterId)}" data-node="${_bgEsc(b.id)}">${_bgStatusGlyph('blocked')} ${_bgEsc(b.slug || b.title)}</button>`);
      }
      for (const r of runningIn.slice(0, 1)) {
        crumbs.push(`<button type="button" class="bg-crumb is-running" data-cmd="botselectnode" data-matter="${_bgEsc(matterId)}" data-node="${_bgEsc(r.id)}">${_bgStatusGlyph('running')} ${_bgEsc(r.slug || r.title)}</button>`);
      }
    }
  }

  return `<div class="bg-collapsed-strip" data-graph-host="collapsed" data-matter="${_bgEsc(matterId)}">
    <div class="bg-collapsed-left">
      <button type="button" class="bg-left-anchor-btn" data-cmd="botgraphmode" data-key="${_bgEsc(matterId)}" data-mode="compact" aria-label="展开关系图" data-tip="展开关系图">
        <span class="bg-anchor-ico" aria-hidden="true">${_BG_ICONS.graph}</span>
        <span>关系图</span>
        <span class="bg-anchor-cnt">${total}</span>
        <span class="bg-anchor-caret" aria-hidden="true">${_BG_ICONS.chevDown}</span>
      </button>
      <div class="bg-crumbs-row">${crumbs.join(`<span class="bg-crumb-sep" aria-hidden="true">${_BG_ICONS.chevRight}</span>`)}</div>
    </div>
    <button type="button" class="bg-strip-pano-btn" data-cmd="botgraphmode" data-key="${_bgEsc(matterId)}" data-mode="panoramic" aria-label="全景大图" data-tip="进入全景大图">${_BG_ICONS.expand}</button>
  </div>`;
}

function renderBotGraphHtml(matterId, graph, focusNodeId, opts = {}) {
  const nodes = Array.isArray(graph?.nodes) ? graph.nodes : [];
  if (nodes.length < 2) return '';
  const isNarrow = Boolean(opts.isNarrow);
  const mode = getBotGraphMode(matterId, isNarrow);
  const stats = graph.stats || { total: nodes.length, done: 0, running: 0, blocked: 0, waiting: 0 };
  const stages = Array.isArray(graph?.stages) ? graph.stages : [];
  const focusId = focusNodeId || graph.default_focus_node_id || nodes[0].id;

  if (mode === 'collapsed') {
    return _renderCollapsedStripHtml(matterId, graph, focusId);
  }

  const filterMode = getBotGraphFilter(matterId, mode);
  const isPano = mode === 'panoramic';
  const focusNode = nodes.find(n => n.id === focusId) || nodes[0];
  const { lineage, directParents } = computeBotGraphLineage(nodes, graph.edges || [], focusId);
  const lineageCount = lineage.size;
  const pz = BOT_GRAPH_STATE.panZoom[matterId] || { scale: 1, tx: 0, ty: 0 };
  const zoomPct = Math.round((pz.scale || 1) * 100);

  // Left-anchored floating control rail (exact left: 14px in both compact and panoramic)
  const leftRailHtml = `<div class="bg-left-rail" role="toolbar" aria-label="关系图控制">
    <button type="button" class="bg-rail-btn" data-cmd="botgraphmode" data-key="${_bgEsc(matterId)}" data-mode="collapsed" aria-label="收起关系图" data-tip="收起关系图" data-tip-pos="bottom">${_BG_ICONS.collapse}</button>
    <button type="button" class="bg-rail-btn${isPano ? ' is-active' : ''}" data-cmd="botgraphmode" data-key="${_bgEsc(matterId)}" data-mode="${isPano ? 'compact' : 'panoramic'}" aria-label="${isPano ? '退出全景' : '进入全景大图'}" data-tip="${isPano ? '收起回实时流' : '全景大图'}" data-tip-pos="right">${isPano ? _BG_ICONS.shrink : _BG_ICONS.expand}</button>
    ${isPano ? `
      <span class="bg-rail-sep" aria-hidden="true"></span>
      <button type="button" class="bg-rail-btn" data-cmd="botgraphzoom" data-key="${_bgEsc(matterId)}" data-delta="0.15" aria-label="放大" data-tip="放大" data-tip-pos="right">${_BG_ICONS.plus}</button>
      <button type="button" class="bg-rail-btn" data-cmd="botgraphzoom" data-key="${_bgEsc(matterId)}" data-delta="-0.15" aria-label="缩小" data-tip="缩小" data-tip-pos="right">${_BG_ICONS.minus}</button>
      <button type="button" class="bg-rail-btn" data-cmd="botgraphzoom" data-key="${_bgEsc(matterId)}" data-delta="reset" aria-label="适应画布" data-tip="适应 1:1" data-tip-pos="right">${_BG_ICONS.fit}</button>
    ` : ''}
    <span class="bg-rail-sep" aria-hidden="true"></span>
    <button type="button" class="bg-rail-btn${BOT_GRAPH_STATE.legendOpen ? ' is-active' : ''}" data-cmd="botgraphlegend" data-key="${_bgEsc(matterId)}" aria-label="连线语义图例" data-tip="连线语义" data-tip-pos="right">${_BG_ICONS.help}</button>
  </div>`;

  const legendHtml = BOT_GRAPH_STATE.legendOpen
    ? `<div class="bg-legend-popover" role="note">
        <div class="bg-legend-row"><span class="bg-leg-line is-done"></span><span>已完成上游</span></div>
        <div class="bg-legend-row"><span class="bg-leg-line is-running"></span><span>执行传导中</span></div>
        <div class="bg-legend-row"><span class="bg-leg-line is-blocked"></span><span>阻塞异常</span></div>
        <div class="bg-legend-row"><span class="bg-leg-line is-waiting"></span><span>等待上游</span></div>
        <div class="bg-legend-row"><span class="bg-leg-line is-collab"></span><span>协同 / 并行分支</span></div>
      </div>`
    : '';

  if (!isPano) {
    // ── COMPACT SMART-FOLD VIEW (~264px) ──
    const cols = _buildCompactFoldModel(matterId, graph, focusId, filterMode);
    const showFilterBar = nodes.length > 6;
    const focusShownCount = cols.reduce((acc, c) => acc + c.cards.length, 0);

    const topBarHtml = `<div class="bg-topbar">
      <div class="bg-topbar-left">
        <span class="bg-caption">${nodes.length > 6 ? '焦点折叠视图' : '任务关系图'}</span>
        <span class="bg-meta-pill">${stats.total} 节点 · ${stages.length} 阶段</span>
      </div>
      ${showFilterBar ? `<div class="bg-filter-pills">
        <button type="button" class="bg-fpill${filterMode === 'focus' ? ' is-active' : ''}" data-cmd="botgraphfilter" data-key="${_bgEsc(matterId)}" data-filter="focus">焦点 <span class="bg-fpill-n">${lineageCount || focusShownCount}</span></button>
        <button type="button" class="bg-fpill${filterMode === 'running' ? ' is-active' : ''}" data-cmd="botgraphfilter" data-key="${_bgEsc(matterId)}" data-filter="running">执行中 <span class="bg-fpill-n">${stats.running}</span></button>
        ${stats.blocked > 0 ? `<button type="button" class="bg-fpill is-danger${filterMode === 'blocked' ? ' is-active' : ''}" data-cmd="botgraphfilter" data-key="${_bgEsc(matterId)}" data-filter="blocked"><span class="bg-fpill-dot" aria-hidden="true"></span><span>卡住</span><span class="bg-fpill-n">${stats.blocked}</span></button>` : ''}
        <button type="button" class="bg-fpill" data-cmd="botgraphmode" data-key="${_bgEsc(matterId)}" data-mode="panoramic"><span>全景</span><span class="bg-fpill-n">${stats.total}</span><span class="bg-fpill-ico" aria-hidden="true">${_BG_ICONS.expandSm}</span></button>
      </div>` : `<div class="bg-filter-pills">
        <button type="button" class="bg-fpill" data-cmd="botgraphmode" data-key="${_bgEsc(matterId)}" data-mode="panoramic"><span>全景</span><span class="bg-fpill-n">${stats.total}</span><span class="bg-fpill-ico" aria-hidden="true">${_BG_ICONS.expandSm}</span></button>
      </div>`}
    </div>`;

    const nodesHtmlParts = [];
    const parallelStageCount = stages.filter(s => Number(s.total || (s.node_ids || []).length) > 1).length;
    const rootSubLabel = (parallelStageCount >= 2 || stats.total >= 10)
      ? `${stats.total} 项并行`
      : (parallelStageCount >= 1 ? `${stages.length} 阶段 · ${stats.total} 节点` : `${stages.length} 个阶段`);
    // Root virtual card on left
    const rootGlyph = (typeof ICONS !== 'undefined' && (ICONS.pet || ICONS.logo)) || '';
    nodesHtmlParts.push(`<div class="bg-node bg-node-root" data-node-id="__root__" data-col="0" data-row="0">
      <div class="bg-node-row1"><span class="bg-root-badge" aria-hidden="true">${rootGlyph}</span><span class="bg-node-title">主 Bot</span></div>
      <div class="bg-node-row2"><span class="bg-node-sub">${rootSubLabel}</span></div>
    </div>`);

    cols.forEach((col, cIdx) => {
      const colPos = cIdx + 1;
      if (col.kind === 'cluster') {
        const cleanLbl = col.stageLabel.replace(/^\d+\s*/, '');
        const glyph = _bgStatusGlyph(col.clusterTone === 'done' ? 'done' : 'waiting');
        const subTxt = col.clusterTone === 'done' ? '已全部完成' : '等待上游与放行';
        nodesHtmlParts.push(`<button type="button" class="bg-node bg-cluster is-${col.clusterTone}" data-node-id="__stage_${col.stageIdx}__" data-stage-idx="${col.stageIdx}" data-col="${colPos}" data-row="0" data-cmd="botgraphexpandstage" data-matter="${_bgEsc(matterId)}" data-stage="${col.stageIdx}" aria-label="展开 ${_bgEsc(cleanLbl)}（${col.stats.done}/${col.stats.total}）" title="展开阶段">
          <div class="bg-node-row1"><span class="bg-glyph">${glyph}</span><span class="bg-node-title">${_bgEsc(cleanLbl)}</span><span class="bg-node-right">${col.stats.done}/${col.stats.total}</span></div>
          <div class="bg-node-row2"><span class="bg-node-sub">${subTxt}</span><span class="bg-expand-hint" aria-hidden="true">${_BG_ICONS.chevRight}</span></div>
        </button>`);
      } else {
        col.cards.forEach((nd, rIdx) => {
          const isSel = nd.id === focusId;
          const isBlk = nd.status === 'blocked' || nd.status === 'failed';
          const isRun = nd.status === 'running';
          const isDone = nd.status === 'done';
          const isWait = nd.status === 'waiting' || nd.status === 'paused';
          const cls = [
            'bg-node',
            isSel ? 'is-selected' : '',
            isBlk ? 'is-blocked' : (isRun ? 'is-running' : (isDone ? 'is-done' : (isWait ? 'is-waiting' : ''))),
            nd.collab_badge ? 'is-collab-node' : '',
          ].filter(Boolean).join(' ');
          const ft = _bgNodeFooter(nd, { isDirectParent: directParents.has(nd.id) });
          const cTag = _bgCollabBadgeHtml(nd);
          nodesHtmlParts.push(`<button type="button" class="${cls}" data-node-id="${_bgEsc(nd.id)}" data-stage-idx="${col.stageIdx}" data-col="${colPos}" data-row="${rIdx}" data-cmd="botselectnode" data-matter="${_bgEsc(matterId)}" data-node="${_bgEsc(nd.id)}">
            <div class="bg-node-row1"><span class="bg-glyph">${_bgStatusGlyph(nd.status)}</span><span class="bg-node-title">${_bgEsc(nd.slug || nd.title)}</span>${cTag}</div>
            <div class="bg-node-row2"><span class="bg-node-sub">${_bgEsc(ft.left)}</span>${ft.right ? `<span class="bg-node-right">${_bgEsc(ft.right)}</span>` : ''}</div>
          </button>`);
        });
        if (col.overflow) {
          nodesHtmlParts.push(`<button type="button" class="bg-node bg-overflow-pill" data-node-id="__overflow_${col.stageIdx}__" data-stage-idx="${col.stageIdx}" data-col="${colPos}" data-row="${col.cards.length}" data-cmd="botgraphexpandstage" data-matter="${_bgEsc(matterId)}" data-stage="${col.stageIdx}" title="展开该阶段全部节点">
            <span class="bg-ov-txt"><strong>${_bgEsc(col.overflow.lead)}</strong>${col.overflow.detail ? ` · ${_bgEsc(col.overflow.detail)}` : ''}</span><span class="bg-ov-caret" aria-hidden="true">${_BG_ICONS.chevRight}</span>
          </button>`);
        }
      }
    });

    return `<div class="bg-canvas-shell is-compact" data-graph-host="compact" data-matter="${_bgEsc(matterId)}" data-focus="${_bgEsc(focusId)}">
      ${leftRailHtml}
      ${legendHtml}
      ${topBarHtml}
      <div class="bg-stage-viewport">
        <div class="bg-stage-world">
          <svg class="bg-edges-svg" aria-hidden="true"></svg>
          <div class="bg-nodes-layer">${nodesHtmlParts.join('')}</div>
        </div>
      </div>
    </div>`;
  }

  // ── PANORAMIC FULL-CANVAS VIEW (flex: 1) ──
  const byId = new Map(nodes.map(n => [n.id, n]));
  const panoTopBarHtml = `<div class="bg-topbar is-panoramic">
    <div class="bg-filter-pills">
      <button type="button" class="bg-fpill${filterMode === 'all' ? ' is-active' : ''}" data-cmd="botgraphfilter" data-key="${_bgEsc(matterId)}" data-filter="all">全部 <span class="bg-fpill-n">${stats.total}</span></button>
      <button type="button" class="bg-fpill${filterMode === 'lineage' ? ' is-active' : ''}" data-cmd="botgraphfilter" data-key="${_bgEsc(matterId)}" data-filter="lineage">仅焦点链路 <span class="bg-fpill-n">${lineageCount}</span></button>
      <button type="button" class="bg-fpill${filterMode === 'running' ? ' is-active' : ''}" data-cmd="botgraphfilter" data-key="${_bgEsc(matterId)}" data-filter="running">执行中 <span class="bg-fpill-n">${stats.running}</span></button>
      ${stats.blocked > 0 ? `<button type="button" class="bg-fpill is-danger${filterMode === 'blocked' ? ' is-active' : ''}" data-cmd="botgraphfilter" data-key="${_bgEsc(matterId)}" data-filter="blocked"><span class="bg-fpill-dot" aria-hidden="true"></span><span>卡住</span><span class="bg-fpill-n">${stats.blocked}</span></button>` : ''}
      <button type="button" class="bg-fpill${filterMode === 'done' ? ' is-active' : ''}" data-cmd="botgraphfilter" data-key="${_bgEsc(matterId)}" data-filter="done">已完成 <span class="bg-fpill-n">${stats.done}</span></button>
      <button type="button" class="bg-fpill${filterMode === 'waiting' ? ' is-active' : ''}" data-cmd="botgraphfilter" data-key="${_bgEsc(matterId)}" data-filter="waiting">等待 <span class="bg-fpill-n">${stats.waiting}</span></button>
    </div>
    <div class="bg-pano-status-pill">已高亮 <strong class="bg-pano-focus-name">${_bgEsc(focusNode.slug || focusNode.title)}</strong> 上下游依赖 · <span class="bg-pano-zoom-pct">${zoomPct}%</span></div>
  </div>`;

  const swimlanesHtml = [];
  const panoNodesHtml = [];
  stages.forEach((stg, sIdx) => {
    const sNodes = (stg.node_ids || []).map(id => byId.get(id)).filter(Boolean);
    swimlanesHtml.push(`<div class="bg-swimlane" data-stage-col="${sIdx}">
      <div class="bg-swimlane-head"><span>${_bgEsc(stg.stage_label)}</span><span class="bg-swimlane-cnt">${stg.done}/${stg.total}</span></div>
    </div>`);

    sNodes.forEach((nd, rIdx) => {
      const isSel = nd.id === focusId;
      const inLineage = lineage.has(nd.id);
      const isBlk = nd.status === 'blocked' || nd.status === 'failed';
      const isRun = nd.status === 'running';
      const isDone = nd.status === 'done';
      const isWait = nd.status === 'waiting' || nd.status === 'paused';

      let dimmed = !inLineage && !isBlk;
      if (filterMode === 'lineage' && !inLineage) dimmed = true;
      else if (filterMode === 'running' && !isRun) dimmed = true;
      else if (filterMode === 'blocked' && !isBlk) dimmed = true;
      else if (filterMode === 'done' && !isDone) dimmed = true;
      else if (filterMode === 'waiting' && !isWait) dimmed = true;

      const cls = [
        'bg-node',
        'is-pano-node',
        isSel ? 'is-selected' : '',
        isBlk ? 'is-blocked' : (isRun ? 'is-running' : (isDone ? 'is-done' : (isWait ? 'is-waiting' : ''))),
        nd.collab_badge ? 'is-collab-node' : '',
        dimmed ? 'is-dimmed' : '',
        inLineage && !isSel ? 'is-lineage' : '',
      ].filter(Boolean).join(' ');
      const ft = _bgNodeFooter(nd, { isDirectParent: false });
      const cTag = _bgCollabBadgeHtml(nd);

      panoNodesHtml.push(`<button type="button" class="${cls}" data-node-id="${_bgEsc(nd.id)}" data-stage-idx="${stg.stage_idx}" data-col="${sIdx}" data-row="${rIdx}" data-cmd="botselectnode" data-matter="${_bgEsc(matterId)}" data-node="${_bgEsc(nd.id)}">
        <div class="bg-node-row1"><span class="bg-glyph">${_bgStatusGlyph(nd.status)}</span><span class="bg-node-title">${_bgEsc(nd.slug || nd.title)}</span>${cTag}</div>
        <div class="bg-node-row2"><span class="bg-node-sub">${_bgEsc(ft.left)}</span>${ft.right ? `<span class="bg-node-right">${_bgEsc(ft.right)}</span>` : ''}</div>
      </button>`);
    });
  });

  // Minimap visual blocks (pure CSS classes, zero inline style)
  const minimapCols = stages.map(stg => {
    const sNodes = (stg.node_ids || []).map(id => byId.get(id)).filter(Boolean);
    const bars = sNodes.map(nd => {
      const mcls = nd.id === focusId ? 'is-focus' : (nd.status === 'blocked' ? 'is-blocked' : (lineage.has(nd.id) ? 'is-lineage' : 'is-dim'));
      return `<span class="bg-mm-bar ${mcls}"></span>`;
    }).join('');
    return `<div class="bg-mm-col">${bars}</div>`;
  }).join('');

  const liveLine = opts.tickerText || focusNode.progress_text || focusNode.error_summary || '等待实时输出…';

  return `<div class="bg-canvas-shell is-panoramic" data-graph-host="panoramic" data-matter="${_bgEsc(matterId)}" data-focus="${_bgEsc(focusId)}">
    ${leftRailHtml}
    ${legendHtml}
    ${panoTopBarHtml}
    <div class="bg-stage-viewport is-pannable">
      <div class="bg-stage-world">
        <div class="bg-swimlanes-layer">${swimlanesHtml.join('')}</div>
        <svg class="bg-edges-svg" aria-hidden="true"></svg>
        <div class="bg-nodes-layer">${panoNodesHtml.join('')}</div>
      </div>
    </div>
    <div class="bg-minimap" aria-hidden="true">
      <div class="bg-mm-frame">
        <div class="bg-mm-grid">${minimapCols}</div>
      </div>
      <span class="bg-mm-count">${stats.total}</span>
    </div>
    <div class="bg-pano-ticker">
      <div class="bg-pano-ticker-left">
        <span class="bg-ticker-slug">${_bgStatusGlyph(focusNode.status)}<span>${_bgEsc(focusNode.slug || focusNode.title)}</span></span>
        <span class="bg-ticker-line">${_bgEsc(liveLine)}${focusNode.status === 'running' ? '<span class="bot-live-cursor" aria-hidden="true"></span>' : ''}</span>
      </div>
      <div class="bg-pano-ticker-actions">
        <button type="button" class="bot-btn-ghost" data-cmd="botfocusnodeinput" data-matter="${_bgEsc(matterId)}" data-node="${_bgEsc(focusNode.id)}">直接插话</button>
        <button type="button" class="bot-btn-primary bg-pano-cta-btn" data-cmd="botgraphmode" data-key="${_bgEsc(matterId)}" data-mode="compact"><span>展开实时输出</span><span class="bg-pano-cta-ico" aria-hidden="true">${_BG_ICONS.arrowUpRight}</span></button>
      </div>
    </div>
  </div>`;
}

/**
 * Apply pixel geometry & SVG Bézier semantic edges via JS CSSOM (strict CSP).
 */
function applyBotGraphGeometry(hostEl, graph, focusNodeId) {
  if (!hostEl || !graph || !Array.isArray(graph.nodes) || graph.nodes.length < 2) return;
  const mode = hostEl.dataset.graphHost;
  if (mode === 'collapsed') return;

  const matterId = hostEl.dataset.matter || '';
  const world = hostEl.querySelector('.bg-stage-world');
  const svg = hostEl.querySelector('.bg-edges-svg');
  const nodeEls = Array.from(hostEl.querySelectorAll('.bg-node'));
  if (!world || !svg || !nodeEls.length) return;

  const isPano = mode === 'panoramic';
  const vpCheckEl = hostEl.querySelector('.bg-stage-viewport');
  const vpCheckW = vpCheckEl ? vpCheckEl.clientWidth : 0;
  const vpCheckH = vpCheckEl ? vpCheckEl.clientHeight : 0;
  const pzCheck = isPano ? (BOT_GRAPH_STATE.panZoom[matterId] || null) : null;
  const focusCheckId = focusNodeId || graph.default_focus_node_id || graph.nodes[0].id;
  const layoutSig = [
    mode,
    matterId,
    focusCheckId,
    vpCheckW,
    vpCheckH,
    pzCheck ? `${pzCheck.scale || 1},${Math.round(pzCheck.tx || 0)},${Math.round(pzCheck.ty || 0)}` : '',
    nodeEls.map(el => `${el.dataset.nodeId || ''}:${el.dataset.col || ''}:${el.dataset.row || ''}:${el.className}`).join('|'),
    (graph.nodes || []).map(n => `${n.id}:${n.status || ''}`).join(','),
    (graph.edges || []).map(e => `${e.src_node_id}>${e.dst_node_id}`).join(','),
  ].join('#');
  if (hostEl._lastGraphLayoutSig === layoutSig && svg.childNodes.length > 0 && world.style.width) {
    return;
  }
  hostEl._lastGraphLayoutSig = layoutSig;
  const nodeW = isPano ? 198 : 178;
  const nodeH = isPano ? 50 : 38;
  const rootW = 106;
  const colGap = isPano ? 44 : 36;
  const rowGap = isPano ? 10 : 5;
  const padX = isPano ? 56 : 48;
  const padY = isPano ? 20 : 7;

  // Group DOM nodes by column
  const byCol = new Map();
  for (const el of nodeEls) {
    const col = Number(el.dataset.col || 0);
    if (!byCol.has(col)) byCol.set(col, []);
    byCol.get(col).push(el);
  }
  const colKeys = Array.from(byCol.keys()).sort((a, b) => a - b);

  // Detect adjacent intra-column vertical edges in panoramic mode so vertical arrows have crisp breathing room
  const verticalNextGap = new Set();
  const parentsByDst = new Map();
  if (Array.isArray(graph.edges)) {
    const edgePairSet = new Set();
    for (const e of graph.edges) {
      edgePairSet.add(`${e.src_node_id}->${e.dst_node_id}`);
      if (!parentsByDst.has(e.dst_node_id)) parentsByDst.set(e.dst_node_id, []);
      parentsByDst.get(e.dst_node_id).push(e.src_node_id);
    }
    for (const ck of colKeys) {
      const list = byCol.get(ck);
      for (let i = 0; i < list.length - 1; i++) {
        const a = list[i].dataset.nodeId;
        const b = list[i + 1].dataset.nodeId;
        if (edgePairSet.has(`${a}->${b}`) || edgePairSet.has(`${b}->${a}`)) {
          verticalNextGap.add(a);
        }
      }
    }
  }
  const gapAfter = el => (verticalNextGap.has(el.dataset.nodeId) ? (isPano ? 40 : 18) : rowGap);

  // Determine base column heights
  const colHeights = new Map();
  let maxColH = 0;
  for (const ck of colKeys) {
    const list = byCol.get(ck);
    let h = 0;
    for (let i = 0; i < list.length; i++) {
      const el = list[i];
      const eh = el.classList.contains('bg-overflow-pill') ? 22 : nodeH;
      h += eh + (i < list.length - 1 ? gapAfter(el) : 0);
    }
    colHeights.set(ck, h);
    if (h > maxColH) maxColH = h;
  }

  const boxes = new Map(); // id -> { x, y, w, h, cx, cy, col }
  const panoTopY = padY + 46;
  let curX = padX;
  const colPositions = [];

  for (let cOrder = 0; cOrder < colKeys.length; cOrder++) {
    const ck = colKeys[cOrder];
    const list = byCol.get(ck);
    const isRootCol = !isPano && ck === 0;
    const w = isRootCol ? rootW : nodeW;
    const colH = colHeights.get(ck) || 0;
    const heights = list.map(el => (el.classList.contains('bg-overflow-pill') ? 22 : nodeH));
    let ys = [];

    if (!isPano) {
      let y = padY + Math.max(0, Math.round((maxColH - colH) / 2));
      for (let i = 0; i < list.length; i++) {
        ys.push(y);
        y += heights[i] + (i < list.length - 1 ? gapAfter(list[i]) : 0);
      }
    } else if (cOrder === 0) {
      // First panoramic column: gently distribute across tallest column height (or center single node)
      if (list.length === 1) {
        ys.push(panoTopY + Math.max(0, Math.round((maxColH - heights[0]) / 2)));
      } else {
        const sumH = heights.reduce((a, b) => a + b, 0);
        const targetGap = colH < maxColH
          ? Math.max(rowGap, Math.min(28, Math.floor((maxColH - sumH) / (list.length - 1))))
          : rowGap;
        const usedH = sumH + targetGap * (list.length - 1);
        let y = panoTopY + Math.max(0, Math.round((maxColH - usedH) / 2));
        for (let i = 0; i < list.length; i++) {
          ys.push(y);
          y += heights[i] + (i < list.length - 1 ? Math.max(targetGap, gapAfter(list[i])) : 0);
        }
      }
    } else {
      // Subsequent panoramic columns: barycenter-align each node to its placed upstream parents
      const desired = [];
      for (let i = 0; i < list.length; i++) {
        const nid = list[i].dataset.nodeId;
        const eh = heights[i];
        const upParents = (parentsByDst.get(nid) || []).filter(pid => {
          const pb = boxes.get(pid);
          return pb && pb.col < ck;
        });
        if (upParents.length) {
          const avgCy = upParents.reduce((sum, pid) => sum + boxes.get(pid).cy, 0) / upParents.length;
          desired.push(Math.round(avgCy - eh / 2));
        } else if (list.length === 1) {
          desired.push(panoTopY + Math.max(0, Math.round((maxColH - eh) / 2)));
        } else {
          const frac = i / Math.max(1, list.length - 1);
          desired.push(Math.round(panoTopY + frac * Math.max(0, maxColH - eh)));
        }
      }
      // Forward sweep: enforce non-overlapping order with intra-column gapAfter
      ys = desired.slice();
      for (let i = 0; i < ys.length; i++) {
        const minY = i === 0 ? panoTopY : (ys[i - 1] + heights[i - 1] + gapAfter(list[i - 1]));
        if (ys[i] < minY) ys[i] = minY;
      }
      // Backward clamp: keep column comfortably within maxColH when space exists above
      const maxBot = panoTopY + maxColH;
      const lastIdx = ys.length - 1;
      if (lastIdx >= 0 && ys[lastIdx] + heights[lastIdx] > maxBot) {
        const overflow = (ys[lastIdx] + heights[lastIdx]) - maxBot;
        ys[lastIdx] -= overflow;
        for (let i = lastIdx - 1; i >= 0; i--) {
          const maxAllowed = ys[i + 1] - heights[i] - gapAfter(list[i]);
          if (ys[i] > maxAllowed) ys[i] = maxAllowed;
        }
        if (ys[0] < panoTopY) {
          const shift = panoTopY - ys[0];
          for (let i = 0; i < ys.length; i++) ys[i] += shift;
        }
      }
    }

    for (let i = 0; i < list.length; i++) {
      const el = list[i];
      const eh = heights[i];
      const y = Math.round(ys[i]);
      el.style.transform = `translate(${curX}px, ${y}px)`;
      el.style.width = `${w}px`;
      el.style.height = `${eh}px`;
      const nid = el.dataset.nodeId;
      boxes.set(nid, { x: curX, y, w, h: eh, cx: curX + w / 2, cy: y + eh / 2, col: ck });
    }
    colPositions.push({ ck, x: curX, w });
    curX += w + colGap;
  }

  // Compute actual max bottom for panoramic swimlane height (and vertically center sparse linear lanes)
  let actualMaxSpan = maxColH;
  let panoLaneH = 0;
  if (isPano) {
    for (const b of boxes.values()) {
      const span = (b.y + b.h) - panoTopY;
      if (span > actualMaxSpan) actualMaxSpan = span;
    }
    panoLaneH = Math.max(actualMaxSpan + 66, 176);
    const centerShift = actualMaxSpan < (panoLaneH - 66)
      ? Math.round(((panoLaneH - 66) - actualMaxSpan) / 2)
      : 0;
    if (centerShift > 0) {
      for (const el of nodeEls) {
        const nid = el.dataset.nodeId;
        const b = boxes.get(nid);
        if (!b) continue;
        b.y += centerShift;
        b.cy += centerShift;
        el.style.transform = `translate(${b.x}px, ${b.y}px)`;
      }
      actualMaxSpan += centerShift;
    }
    for (const cp of colPositions) {
      const laneEl = hostEl.querySelector(`.bg-swimlane[data-stage-col="${cp.ck}"]`);
      if (laneEl) {
        laneEl.style.transform = `translate(${cp.x - 14}px, ${padY - 2}px)`;
        laneEl.style.width = `${cp.w + 28}px`;
        laneEl.style.height = `${panoLaneH}px`;
      }
    }
  }

  const worldW = Math.max(curX - colGap + (isPano ? 32 : 28), 540);
  const worldH = isPano
    ? Math.max(panoLaneH + padY * 2, 220)
    : Math.max(actualMaxSpan + padY * 2, 64);
  if (!isPano) {
    const targetShellH = Math.max(114, Math.min(204, maxColH + 53));
    hostEl.style.flexBasis = `${targetShellH}px`;
    hostEl.style.height = `${targetShellH}px`;
  } else {
    hostEl.style.flexBasis = '';
    hostEl.style.height = '';
  }
  world.style.width = `${worldW}px`;
  world.style.height = `${worldH}px`;
  svg.setAttribute('width', String(worldW));
  svg.setAttribute('height', String(worldH));
  svg.setAttribute('viewBox', `0 0 ${worldW} ${worldH}`);

  // Auto-fit & center world cleanly inside viewport (both compact & initial panoramic)
  const vpEl = hostEl.querySelector('.bg-stage-viewport');
  const vpW = vpEl ? vpEl.clientWidth : 0;
  const vpH = vpEl ? vpEl.clientHeight : 0;
  if (isPano) {
    let pz = BOT_GRAPH_STATE.panZoom[matterId];
    if (!pz) {
      let fitScale = 1;
      let initTx = 0;
      let initTy = 0;
      if (vpW > 80 && vpH > 80) {
        fitScale = Math.min(1, (vpW - 18) / worldW, (vpH - 18) / worldH);
        fitScale = Math.max(0.55, Number(fitScale.toFixed(2)));
        const scaledW = worldW * fitScale;
        const scaledH = worldH * fitScale;
        if (vpW > scaledW + 24) {
          initTx = Math.max(0, Math.round((vpW - scaledW) / 2));
        }
        if (vpH > scaledH + 40) {
          initTy = Math.max(0, Math.min(150, Math.round((vpH - scaledH) * 0.34)));
        }
      }
      pz = { scale: fitScale, tx: initTx, ty: initTy };
      BOT_GRAPH_STATE.panZoom[matterId] = pz;
    }
    world.style.transform = `translate(${Math.round(pz.tx || 0)}px, ${Math.round(pz.ty || 0)}px) scale(${pz.scale || 1})`;
    world.style.transformOrigin = '0 0';
    const pctEl = hostEl.querySelector('.bg-pano-zoom-pct');
    if (pctEl) pctEl.textContent = `${Math.round((pz.scale || 1) * 100)}%`;
  } else if (vpW > 80 && vpH > 40 && (worldW > vpW || worldH > vpH)) {
    const cScale = Math.max(0.72, Number(Math.min(1, (vpW - 10) / worldW, (vpH - 4) / worldH).toFixed(2)));
    const scaledW = worldW * cScale;
    const scaledH = worldH * cScale;
    const cTx = vpW > scaledW + 12 ? Math.max(0, Math.round((vpW - scaledW) / 2)) : 0;
    const cTy = vpH > scaledH + 4 ? Math.max(0, Math.round((vpH - scaledH) / 2)) : 0;
    world.style.transform = `translate(${cTx}px, ${cTy}px) scale(${cScale})`;
    world.style.transformOrigin = '0 0';
  } else if (vpW > 80 && vpH > 40) {
    const cTx = vpW > worldW + 20 ? Math.max(0, Math.round((vpW - worldW) / 2)) : 0;
    const cTy = vpH > worldH + 4 ? Math.max(0, Math.round((vpH - worldH) / 2)) : 0;
    world.style.transform = (cTx || cTy) ? `translate(${cTx}px, ${cTy}px)` : '';
    world.style.transformOrigin = '0 0';
  } else {
    world.style.transform = '';
  }

  // Build node -> visible anchor mapping (for folded stages/overflow pills)
  const anchorFor = new Map();
  const nodesById = new Map(graph.nodes.map(n => [n.id, n]));
  for (const n of graph.nodes) {
    if (boxes.has(n.id)) {
      anchorFor.set(n.id, n.id);
    } else if (boxes.has(`__stage_${n.stage_idx}__`)) {
      anchorFor.set(n.id, `__stage_${n.stage_idx}__`);
    } else if (boxes.has(`__overflow_${n.stage_idx}__`)) {
      anchorFor.set(n.id, `__overflow_${n.stage_idx}__`);
    }
  }

  const focusId = focusNodeId || graph.default_focus_node_id || graph.nodes[0].id;
  const { lineage } = computeBotGraphLineage(graph.nodes, graph.edges || [], focusId);

  // Render SVG edges + markers cleanly via DOM API
  const NS = 'http://www.w3.org/2000/svg';
  while (svg.firstChild) svg.removeChild(svg.firstChild);

  const defs = document.createElementNS(NS, 'defs');
  const makeMarker = (id, kind, cls) => {
    const m = document.createElementNS(NS, 'marker');
    m.setAttribute('id', id);
    m.setAttribute('viewBox', '0 0 10 10');
    m.setAttribute('refX', '7');
    m.setAttribute('refY', '5');
    m.setAttribute('markerWidth', '6');
    m.setAttribute('markerHeight', '6');
    m.setAttribute('orient', 'auto');
    if (kind === 'arrow') {
      const p = document.createElementNS(NS, 'path');
      p.setAttribute('d', 'M 1 2 L 8 5 L 1 8 z');
      p.setAttribute('class', cls);
      m.appendChild(p);
    } else {
      const c = document.createElementNS(NS, 'circle');
      c.setAttribute('cx', '5');
      c.setAttribute('cy', '5');
      c.setAttribute('r', '2.8');
      c.setAttribute('class', cls);
      m.appendChild(c);
    }
    defs.appendChild(m);
  };
  makeMarker('bg-mk-dot-ink', 'dot', 'bg-mk-ink');
  makeMarker('bg-mk-arrow-ink', 'arrow', 'bg-mk-ink');
  makeMarker('bg-mk-dot-muted', 'dot', 'bg-mk-muted');
  makeMarker('bg-mk-arrow-muted', 'arrow', 'bg-mk-muted-strong');
  makeMarker('bg-mk-dot-red', 'dot', 'bg-mk-red');
  svg.appendChild(defs);

  const drawnPairs = new Set();
  const drawEdge = (srcKey, dstKey, edgeTone, dimmed, inLineage = false, edgeKind = 'depends_on') => {
    if (!srcKey || !dstKey || srcKey === dstKey) return;
    const sb = boxes.get(srcKey);
    const db = boxes.get(dstKey);
    if (!sb || !db) return;
    const pk = `${srcKey}->${dstKey}:${edgeTone}:${edgeKind}`;
    if (drawnPairs.has(pk)) return;
    drawnPairs.add(pk);

    let dStr;
    const isVertical = sb.col === db.col;
    if (isVertical) {
      // Vertical intra-stage dependency (e.g. canary-rollout -> merge-acceptance)
      const topBox = sb.y <= db.y ? sb : db;
      const botBox = sb.y <= db.y ? db : sb;
      const colBoxes = Array.from(boxes.values()).filter(b => b.col === sb.col);
      const hasBetween = colBoxes.some(b => b !== sb && b !== db && b.cy > topBox.y + topBox.h && b.cy < botBox.y);
      if (hasBetween) {
        // Route cleanly along the left gutter of the column so non-adjacent edges never cut through intervening cards
        const gx = Math.min(sb.x, db.x) - 16;
        dStr = `M ${sb.x} ${sb.cy} C ${gx} ${sb.cy}, ${gx} ${db.cy}, ${db.x} ${db.cy}`;
      } else {
        const vx = sb.cx;
        const vy1 = sb.y <= db.y ? (topBox.y + topBox.h) : botBox.y;
        const vy2 = sb.y <= db.y ? botBox.y : (topBox.y + topBox.h);
        dStr = `M ${vx} ${vy1} L ${vx} ${vy2}`;
      }
    } else {
      const x1 = sb.x + sb.w;
      const y1 = sb.cy;
      const x2 = db.x;
      const y2 = db.cy;
      const dx = Math.max(24, Math.abs(x2 - x1) * 0.45);
      if (Math.abs(db.col - sb.col) > 1) {
        // Safe gutter routing above/below intermediate columns to avoid card crossing
        const gutterY = Math.min(y1, y2) - 24;
        dStr = `M ${x1} ${y1} C ${x1 + 36} ${gutterY}, ${x2 - 36} ${gutterY}, ${x2} ${y2}`;
      } else {
        dStr = `M ${x1} ${y1} C ${x1 + dx} ${y1}, ${x2 - dx} ${y2}, ${x2} ${y2}`;
      }
    }

    const isCollabRef = edgeKind === 'context_ref';
    const path = document.createElementNS(NS, 'path');
    path.setAttribute('d', dStr);
    path.setAttribute('class', `bg-edge is-${edgeTone}${isCollabRef ? ' is-collab-ref' : ''}${inLineage ? ' is-lineage' : ''}${dimmed ? ' is-dimmed' : ''}`);
    if (edgeTone === 'done') path.setAttribute('marker-end', 'url(#bg-mk-dot-ink)');
    else if (edgeTone === 'running') path.setAttribute('marker-end', 'url(#bg-mk-arrow-ink)');
    else if (edgeTone === 'blocked') path.setAttribute('marker-end', 'url(#bg-mk-dot-red)');
    else if (isVertical || inLineage) path.setAttribute('marker-end', 'url(#bg-mk-arrow-muted)');
    else path.setAttribute('marker-end', 'url(#bg-mk-dot-muted)');
    svg.appendChild(path);
  };

  // Connect virtual root to column 1 entry anchors in compact mode
  if (!isPano && boxes.has('__root__') && byCol.has(1)) {
    const col1Ids = new Set(byCol.get(1).map(el => el.dataset.nodeId));
    const col1HasIntraParent = new Set();
    for (const e of (graph.edges || [])) {
      const sa = anchorFor.get(e.src_node_id);
      const da = anchorFor.get(e.dst_node_id);
      if (sa && da && sa !== da && col1Ids.has(sa) && col1Ids.has(da) && !sa.startsWith('__overflow_')) {
        col1HasIntraParent.add(da);
      }
    }
    for (const el of byCol.get(1)) {
      const nid = el.dataset.nodeId;
      if (nid.startsWith('__overflow_')) {
        drawEdge('__root__', nid, 'waiting', false, false);
      } else if (!col1HasIntraParent.has(nid)) {
        drawEdge('__root__', nid, 'done', false, true);
      }
    }
  }

  const toneRank = { waiting: 1, done: 2, running: 3, blocked: 4 };
  const mergedEdges = new Map();
  for (const e of (graph.edges || [])) {
    const sAnchor = anchorFor.get(e.src_node_id);
    const dAnchor = anchorFor.get(e.dst_node_id);
    if (!sAnchor || !dAnchor || sAnchor === dAnchor) continue;
    const sn = nodesById.get(e.src_node_id);
    const dn = nodesById.get(e.dst_node_id);
    const touchesOverflow = sAnchor.startsWith('__overflow_') || dAnchor.startsWith('__overflow_');
    // Skip intra-column edges touching a folded overflow pill (e.g. sequential folded rounds looping back up the same stage column)
    const sbBox = boxes.get(sAnchor);
    const dbBox = boxes.get(dAnchor);
    if (touchesOverflow && sbBox && dbBox && sbBox.col === dbBox.col) continue;
    let tone = 'waiting';
    if (touchesOverflow) {
      const bothOverflow = sAnchor.startsWith('__overflow_') && dAnchor.startsWith('__overflow_');
      const visNode = bothOverflow ? null : (sAnchor.startsWith('__overflow_') ? dn : sn);
      tone = (visNode && (visNode.status === 'blocked' || visNode.status === 'failed')) ? 'blocked' : 'waiting';
    } else if (dn && (dn.status === 'blocked' || dn.status === 'failed')) tone = 'blocked';
    else if (sn && (sn.status === 'blocked' || sn.status === 'failed')) tone = 'blocked';
    else if (dn && dn.status === 'running') tone = 'running';
    else if (sn && sn.status === 'done' && dn && dn.status === 'done') tone = 'done';
    else if (sn && sn.status === 'done' && dn && dn.status === 'waiting') tone = 'waiting';
    else if (sn && sn.status === 'done') tone = 'running';

    const inLin = lineage.has(e.src_node_id) && lineage.has(e.dst_node_id);
    const dimmed = isPano ? (!inLin && tone !== 'blocked') : (!inLin && tone === 'done');
    const pairKey = `${sAnchor}->${dAnchor}`;
    const prev = mergedEdges.get(pairKey);
    if (!prev || (toneRank[tone] || 0) > (toneRank[prev.tone] || 0) || (prev.dimmed && !dimmed)) {
      mergedEdges.set(pairKey, {
        sAnchor,
        dAnchor,
        tone,
        edgeKind: e.edge_kind || 'depends_on',
        dimmed: prev ? (prev.dimmed && dimmed) : dimmed,
        inLin: prev ? (prev.inLin || inLin) : inLin,
      });
    }
  }
  for (const item of mergedEdges.values()) {
    drawEdge(item.sAnchor, item.dAnchor, item.tone, item.dimmed, item.inLin, item.edgeKind);
  }

  // Bind wheel zoom + drag pan once on panoramic viewport
  if (isPano) {
    const vp = hostEl.querySelector('.bg-stage-viewport');
    if (vp && !vp.dataset.panBound) {
      vp.dataset.panBound = '1';
      let dragging = false;
      let startX = 0;
      let startY = 0;
      let origTx = 0;
      let origTy = 0;
      let activePointerId = null;
      const endDrag = ev => {
        if (!dragging) return;
        dragging = false;
        if (activePointerId !== null && typeof vp.releasePointerCapture === 'function') {
          try { vp.releasePointerCapture(activePointerId); } catch {}
        }
        activePointerId = null;
        vp.classList.remove('is-dragging');
      };
      vp.addEventListener('pointerdown', ev => {
        if (ev.target.closest('button')) return;
        dragging = true;
        activePointerId = ev.pointerId;
        startX = ev.clientX;
        startY = ev.clientY;
        const pz = BOT_GRAPH_STATE.panZoom[matterId] || { scale: 1, tx: 0, ty: 0 };
        origTx = pz.tx || 0;
        origTy = pz.ty || 0;
        if (typeof vp.setPointerCapture === 'function') {
          try { vp.setPointerCapture(ev.pointerId); } catch {}
        }
        vp.classList.add('is-dragging');
      });
      vp.addEventListener('pointermove', ev => {
        if (!dragging) return;
        const pz = BOT_GRAPH_STATE.panZoom[matterId] || { scale: 1, tx: 0, ty: 0 };
        pz.tx = origTx + (ev.clientX - startX);
        pz.ty = origTy + (ev.clientY - startY);
        BOT_GRAPH_STATE.panZoom[matterId] = pz;
        hostEl._lastGraphLayoutSig = '';
        world.style.transform = `translate(${Math.round(pz.tx)}px, ${Math.round(pz.ty)}px) scale(${pz.scale || 1})`;
      });
      vp.addEventListener('pointerup', endDrag);
      vp.addEventListener('pointercancel', endDrag);
      vp.addEventListener('wheel', ev => {
        if (!ev.ctrlKey && !ev.metaKey && Math.abs(ev.deltaY) < 4) return;
        ev.preventDefault();
        const pz = BOT_GRAPH_STATE.panZoom[matterId] || { scale: 1, tx: 0, ty: 0 };
        const nextScale = Math.max(0.5, Math.min(1.6, Number((pz.scale - ev.deltaY * 0.0015).toFixed(2))));
        pz.scale = nextScale;
        BOT_GRAPH_STATE.panZoom[matterId] = pz;
        hostEl._lastGraphLayoutSig = '';
        world.style.transform = `translate(${Math.round(pz.tx)}px, ${Math.round(pz.ty)}px) scale(${pz.scale})`;
        const pctEl = hostEl.querySelector('.bg-pano-zoom-pct');
        if (pctEl) pctEl.textContent = `${Math.round(nextScale * 100)}%`;
      }, { passive: false });
    }
  }
}

function adjustBotGraphZoom(matterId, delta) {
  const pz = BOT_GRAPH_STATE.panZoom[matterId] || { scale: 1, tx: 0, ty: 0 };
  if (delta === 'reset') {
    delete BOT_GRAPH_STATE.panZoom[matterId];
  } else {
    const next = Math.max(0.5, Math.min(1.6, Number(((pz.scale || 1) + Number(delta || 0)).toFixed(2))));
    BOT_GRAPH_STATE.panZoom[matterId] = { ...pz, scale: next };
  }
}
