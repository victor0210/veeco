/* My Workflows (Workflow IR v2): Multi-Workflow Manager, Schema-Driven Inspector, Canvas/List Editor & Run Gate UI */
'use strict';
function workflowUiText(source) { return globalThis.ApliotI18n?.label?.(source) ?? source; }

const myWorkflowsState = {
  surface: 'my', // 'my' | 'system_hub'
  activeId: '',
  draft: null, // { id, name, description, line, enabled, revision, definition: { version, nodes, edges, settings } }
  dirty: false,
  viewMode: 'canvas', // 'canvas' | 'list' | 'runs'
  selectedNodeId: '',
  inspectorOpen: false,
  addMenuOpen: false,
  creatingNew: false,
  busy: false,
  promptText: '',
  planBusy: false,
  planPreview: null,
  runInput: '',
  runBusy: false,
  activeRun: null,
  gateComment: '',
  vp: { x: 24, y: 24, zoom: 0.92 },
  sidebarCollapsed: false,
};
if (typeof window !== 'undefined') window.myWorkflowsState = myWorkflowsState;

function _mwClone(v) {
  return JSON.parse(JSON.stringify(v || {}));
}

function _mwRegistry() {
  const reg = data?.my_workflow_registry;
  if (reg && Array.isArray(reg.node_types) && reg.node_types.length) return reg;
  return { meta_kinds: [], node_types: [] };
}

function _mwTemplates() {
  return Array.isArray(data?.my_workflow_templates) ? data.my_workflow_templates : [];
}

function _mwList() {
  return Array.isArray(data?.my_workflows) ? data.my_workflows : [];
}

function _mwSpecByType(ntype) {
  const types = _mwRegistry().node_types || [];
  return types.find(t => t.type === ntype) || types[0] || {
    type: ntype,
    kind: 'agent',
    label: ntype,
    short_label: ntype,
    icon: 'spark',
    config_schema: [],
    summary_fields: [],
  };
}

function _mwKindLabel(kind) {
  const hit = (_mwRegistry().meta_kinds || []).find(k => k.id === kind);
  return hit ? hit.short : (kind === 'trigger' ? '触发' : kind === 'script' ? '脚本' : kind === 'gate' ? '审核' : kind === 'control' ? '分支' : 'Agent');
}

function _mwFormatEngineLabel(aid) {
  const clean = String(aid || 'auto').trim().toLowerCase() || 'auto';
  if (clean === 'auto') {
    const def = data?.providers?.default_engine;
    return def?.label ? `默认 · ${def.label}` : '默认引擎';
  }
  if (typeof formatExecCascadeTrigger === 'function') {
    return formatExecCascadeTrigger(clean, {}).label || clean;
  }
  return clean;
}

function _mwEnsureDraft() {
  const items = _mwList();
  if (myWorkflowsState.draft && myWorkflowsState.draft.definition) {
    if (myWorkflowsState.activeId && !myWorkflowsState.dirty) {
      const fresh = items.find(w => w.id === myWorkflowsState.activeId);
      if (fresh && Number(fresh.revision || 0) !== Number(myWorkflowsState.draft.revision || 0)) {
        myWorkflowsState.draft = _mwClone(fresh);
      }
    }
    return myWorkflowsState.draft;
  }
  if (items.length) {
    const pick = items.find(w => w.id === myWorkflowsState.activeId) || items[0];
    myWorkflowsState.activeId = pick.id;
    myWorkflowsState.draft = _mwClone(pick);
    myWorkflowsState.dirty = false;
    return myWorkflowsState.draft;
  }
  return null;
}

function _mwSelectWorkflow(wid) {
  const items = _mwList();
  const hit = items.find(w => w.id === wid);
  if (!hit) return;
  myWorkflowsState.surface = 'my';
  myWorkflowsState.activeId = hit.id;
  myWorkflowsState.draft = _mwClone(hit);
  myWorkflowsState.dirty = false;
  myWorkflowsState.selectedNodeId = '';
  myWorkflowsState.inspectorOpen = false;
  myWorkflowsState.planPreview = null;
  myWorkflowsState.addMenuOpen = false;
  myWorkflowsState.activeRun = null;
  if (typeof render === 'function') render();
  api(`/api/my-workflows/${encodeURIComponent(hit.id)}`).then(res => {
    if (res?.workflow && myWorkflowsState.activeId === hit.id) {
      if (!myWorkflowsState.dirty) myWorkflowsState.draft = _mwClone(res.workflow);
      myWorkflowsState.activeRun = Array.isArray(res.workflow.runs) && res.workflow.runs.length ? res.workflow.runs[0] : null;
      if (typeof render === 'function') render();
    }
  }).catch(() => {});
}

function _mwDefaultConfigForType(ntype) {
  const spec = _mwSpecByType(ntype);
  const out = {};
  for (const f of (spec.config_schema || [])) {
    out[f.key] = _mwClone(f.default ?? '');
  }
  return out;
}

function _mwAutoLayout(nodes) {
  const list = Array.isArray(nodes) ? nodes : [];
  list.forEach((n, i) => {
    const col = i % 3;
    const row = Math.floor(i / 3);
    n.pos = { x: 32 + col * 246, y: 44 + row * 176 };
  });
}

function _mwRebuildSequentialEdges(nodes) {
  const out = [];
  for (let i = 0; i < (nodes || []).length - 1; i++) {
    const a = nodes[i].id;
    const b = nodes[i + 1].id;
    out.push({ id: `e_${a}_${b}`, from: a, to: b, kind: 'next', label: '' });
  }
  return out;
}

function _mwAddNodeByType(ntype) {
  const draft = _mwEnsureDraft();
  if (!draft) return;
  const spec = _mwSpecByType(ntype);
  const nodes = draft.definition.nodes || [];
  const edges = draft.definition.edges || [];
  const nid = `n_${Date.now().toString(36).slice(-4)}_${nodes.length + 1}`;
  const last = nodes[nodes.length - 1];
  const pos = last?.pos
    ? { x: Number(last.pos.x || 44) + 268, y: Number(last.pos.y || 60) }
    : { x: 44 + nodes.length * 268, y: 60 };
  if (pos.x > 960) {
    pos.x = 44 + ((nodes.length % 4) * 268);
    pos.y = 60 + Math.floor(nodes.length / 4) * 188;
  }
  const newNode = {
    id: nid,
    type: spec.type,
    kind: spec.kind,
    title: spec.label,
    config: _mwDefaultConfigForType(spec.type),
    pos,
  };
  nodes.push(newNode);
  if (last) {
    edges.push({ id: `e_${last.id}_${nid}`, from: last.id, to: nid, kind: 'next', label: '' });
  }
  draft.definition.nodes = nodes;
  draft.definition.edges = edges;
  myWorkflowsState.dirty = true;
  myWorkflowsState.selectedNodeId = nid;
  myWorkflowsState.inspectorOpen = true;
  myWorkflowsState.addMenuOpen = false;
  if (typeof render === 'function') render();
}

function _mwDeleteNode(nid) {
  const draft = _mwEnsureDraft();
  if (!draft) return;
  const nodes = draft.definition.nodes || [];
  if (nodes.length <= 1) {
    if (typeof toast === 'function') toast('工作流至少保留 1 个节点');
    return;
  }
  draft.definition.nodes = nodes.filter(n => n.id !== nid);
  draft.definition.edges = (draft.definition.edges || []).filter(e => e.from !== nid && e.to !== nid);
  if (myWorkflowsState.selectedNodeId === nid) {
    myWorkflowsState.selectedNodeId = '';
    myWorkflowsState.inspectorOpen = false;
  }
  myWorkflowsState.dirty = true;
  if (typeof render === 'function') render();
}

function _mwMoveNode(nid, delta) {
  const draft = _mwEnsureDraft();
  if (!draft) return;
  const nodes = draft.definition.nodes || [];
  const idx = nodes.findIndex(n => n.id === nid);
  const nextIdx = idx + delta;
  if (idx < 0 || nextIdx < 0 || nextIdx >= nodes.length) return;
  const [moved] = nodes.splice(idx, 1);
  nodes.splice(nextIdx, 0, moved);
  _mwAutoLayout(nodes);
  draft.definition.edges = _mwRebuildSequentialEdges(nodes);
  myWorkflowsState.dirty = true;
  if (typeof render === 'function') render();
}

async function _mwCreateFromTemplate(tplId, customName = '') {
  if (myWorkflowsState.busy) return;
  myWorkflowsState.busy = true;
  if (typeof render === 'function') render();
  try {
    const res = await api('/api/my-workflows/save', {
      template_id: tplId || 'tpl_blank',
      name: customName || undefined,
      line: typeof line !== 'undefined' && line ? line : '',
    });
    if (Array.isArray(res?.items)) data.my_workflows = res.items;
    if (Array.isArray(res?.schedules)) data.schedules = res.schedules;
    if (res?.workflow) {
      myWorkflowsState.surface = 'my';
      myWorkflowsState.activeId = res.workflow.id;
      myWorkflowsState.draft = _mwClone(res.workflow);
      myWorkflowsState.dirty = false;
      myWorkflowsState.selectedNodeId = '';
      myWorkflowsState.inspectorOpen = false;
      myWorkflowsState.viewMode = 'canvas';
    }
    if (typeof toast === 'function') toast('已创建新工作流');
  } catch (err) {
    if (typeof toast === 'function') toast(err?.message || '创建工作流失败');
  } finally {
    myWorkflowsState.busy = false;
    if (typeof render === 'function') render();
  }
}

async function _mwSaveDraft() {
  const draft = _mwEnsureDraft();
  if (!draft || myWorkflowsState.busy) return;
  myWorkflowsState.busy = true;
  if (typeof render === 'function') render();
  try {
    const res = await api('/api/my-workflows/save', {
      id: draft.id,
      name: draft.name,
      description: draft.description,
      line: draft.line || '',
      enabled: draft.enabled !== false,
      revision: draft.revision,
      definition: draft.definition,
    });
    if (Array.isArray(res?.items)) data.my_workflows = res.items;
    if (Array.isArray(res?.schedules)) data.schedules = res.schedules;
    if (res?.workflow) {
      myWorkflowsState.activeId = res.workflow.id;
      myWorkflowsState.draft = _mwClone(res.workflow);
      myWorkflowsState.dirty = false;
    }
    if (typeof toast === 'function') {
      toast(res?.workflow?.linked_schedule ? '流程已保存，定时触发已同步到定时任务' : '自定义流程已保存');
    }
  } catch (err) {
    if (typeof toast === 'function') toast(err?.message || '保存失败');
  } finally {
    myWorkflowsState.busy = false;
    if (typeof render === 'function') render();
  }
}

async function _mwRunCurrent({ dryRun = false } = {}) {
  const draft = _mwEnsureDraft();
  if (!draft || myWorkflowsState.runBusy) return;
  if (myWorkflowsState.dirty) await _mwSaveDraft();
  const saved = _mwEnsureDraft();
  if (!saved?.id) return;
  myWorkflowsState.runBusy = true;
  if (typeof render === 'function') render();
  try {
    const res = await api('/api/my-workflows/run', {
      id: saved.id,
      input: myWorkflowsState.runInput || '',
      dry_run: Boolean(dryRun),
    });
    if (Array.isArray(res?.items)) data.my_workflows = res.items;
    if (Array.isArray(res?.pending_workflow_gates)) data.pending_workflow_gates = res.pending_workflow_gates;
    if (res?.autopilot_digest) data.autopilot_digest = res.autopilot_digest;
    if (res?.workflow) myWorkflowsState.draft = _mwClone(res.workflow);
    if (res?.run) myWorkflowsState.activeRun = res.run;
    myWorkflowsState.viewMode = 'runs';
    if (typeof toast === 'function') {
      toast(res?.run?.status === 'waiting_gate' ? '已运行至人工审核点，已同步推入「我的待办」' : (dryRun ? '试跑完成' : '自定义流程执行完成'));
    }
  } catch (err) {
    if (typeof toast === 'function') toast(err?.message || '运行失败');
  } finally {
    myWorkflowsState.runBusy = false;
    if (typeof render === 'function') render();
  }
}

async function _mwDecideGate(runId, revision, decision) {
  if (!runId || myWorkflowsState.runBusy) return;
  myWorkflowsState.runBusy = true;
  if (typeof render === 'function') render();
  try {
    const res = await api('/api/my-workflows/run/decide', {
      run_id: runId,
      revision: Number(revision || 1),
      decision,
      comment: myWorkflowsState.gateComment || '',
    });
    if (Array.isArray(res?.items)) data.my_workflows = res.items;
    if (Array.isArray(res?.pending_workflow_gates)) data.pending_workflow_gates = res.pending_workflow_gates;
    if (res?.autopilot_digest) data.autopilot_digest = res.autopilot_digest;
    if (res?.workflow) myWorkflowsState.draft = _mwClone(res.workflow);
    if (res?.run) myWorkflowsState.activeRun = res.run;
    myWorkflowsState.gateComment = '';
    if (typeof toast === 'function') toast(decision === 'approve' ? '已审核通过并继续执行' : '已打回节点重跑');
  } catch (err) {
    if (typeof toast === 'function') toast(err?.message || '审核提交失败');
  } finally {
    myWorkflowsState.runBusy = false;
    if (typeof render === 'function') render();
  }
}

async function _mwCompilePrompt(msg, explicitMode = 'auto') {
  const text = String(msg || '').trim();
  if (!text || myWorkflowsState.planBusy) return;
  myWorkflowsState.planBusy = true;
  if (typeof render === 'function') render();
  try {
    const draft = _mwEnsureDraft();
    const res = await api('/api/my-workflows/plan', {
      message: text,
      mode: explicitMode,
      name: draft?.name || '',
      draft: draft?.definition || null,
    });
    myWorkflowsState.planPreview = res;
  } catch (err) {
    if (typeof toast === 'function') toast(err?.message || '工作流生成失败');
  } finally {
    myWorkflowsState.planBusy = false;
    if (typeof render === 'function') render();
  }
}

async function _mwApplyPlan(createNew = false) {
  const plan = myWorkflowsState.planPreview;
  if (!plan?.definition) return;
  const draft = _mwEnsureDraft();
  if (createNew || !draft) {
    myWorkflowsState.busy = true;
    if (typeof render === 'function') render();
    try {
      const res = await api('/api/my-workflows/save', {
        name: plan.suggested_name || '新工作流',
        description: plan.suggested_description || '',
        line: typeof line !== 'undefined' && line ? line : '',
        definition: plan.definition,
      });
      if (Array.isArray(res?.items)) data.my_workflows = res.items;
      if (res?.workflow) {
        myWorkflowsState.surface = 'my';
        myWorkflowsState.activeId = res.workflow.id;
        myWorkflowsState.draft = _mwClone(res.workflow);
        myWorkflowsState.dirty = false;
        myWorkflowsState.planPreview = null;
        myWorkflowsState.promptText = '';
        myWorkflowsState.viewMode = 'canvas';
      }
      if (typeof toast === 'function') toast('已通过 Prompt 创建新工作流');
    } catch (err) {
      if (typeof toast === 'function') toast(err?.message || '创建失败');
    } finally {
      myWorkflowsState.busy = false;
      if (typeof render === 'function') render();
    }
    return;
  }
  draft.definition = _mwClone(plan.definition);
  if (plan.suggested_description && !draft.description) draft.description = plan.suggested_description;
  myWorkflowsState.dirty = true;
  myWorkflowsState.planPreview = null;
  myWorkflowsState.promptText = '';
  if (typeof toast === 'function') toast('已应用到画布，点击「保存」落库');
  if (typeof render === 'function') render();
}

function _mwStatusPillHtml(status) {
  const map = {
    done: ['ok', workflowUiText('已完成')],
    waiting_gate: ['warn', '待人工审核'],
    running: ['accent', workflowUiText('运行中')],
    failed: ['err', '执行失败'],
    rejected: ['warn', '已打回'],
  };
  const [tone, lbl] = map[status] || ['muted', status || '未运行'];
  return `<span class="mw-status-pill is-${tone}">${esc(lbl)}</span>`;
}

function _mwTriggerTag(tt) {
  if (tt === 'cron') return workflowUiText('定时');
  if (tt === 'channel') return '订阅';
  return workflowUiText('手动');
}

const AP_SHIELD_CHECK_SVG = '<svg class="icon icon-sm" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 3l7 3v5c0 4.5-3 8.3-7 9.8-4-1.5-7-5.3-7-9.8V6l7-3z"/><path d="M9.5 12.2l1.8 1.8 3.6-3.8"/></svg>';
const AP_SHIELD_WARN_SVG = '<svg class="icon icon-sm" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 3l7 3v5c0 4.5-3 8.3-7 9.8-4-1.5-7-5.3-7-9.8V6l7-3z"/><path d="M12 8.5v4.2"/><circle cx="12" cy="15.8" r="0.8" fill="currentColor" stroke="none"/></svg>';
const AP_CHECK_MARK_SVG = '<svg class="icon icon-sm" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 12.5l4.5 4.5L19 7.5"/></svg>';

function _mwCurrentAutopilotMode() {
  const m = String(data?.workflow_hub?.autopilot_mode || data?.autopilot_digest?.autopilot_mode || 'checkpoint').trim().toLowerCase();
  return m === 'full_auto' ? 'full_auto' : 'checkpoint';
}

function renderAutopilotPanelHtml(opts = {}) {
  const mode = _mwCurrentAutopilotMode();
  const channelsConnected = Boolean(data?.workflow_hub?.channels_connected ?? data?.workflow_hub?.telemetry?.channels_connected ?? data?.autopilot_digest?.channels_connected);
  const modes = [
    {
      id: 'checkpoint',
      label: '关键点确认',
      desc: '常规收集、拆解、执行与自检自动推进，仅在方向拍板、高风险操作或异常时问我',
      tone: 'default',
      icon: AP_SHIELD_CHECK_SVG,
    },
    {
      id: 'full_auto',
      label: '全自动托管',
      desc: '已授权范围内端到端自动推进并发布，仅在阻塞卡点或最终结案时提醒',
      tone: 'warn',
      icon: AP_SHIELD_WARN_SVG,
    },
  ];
  const channelHint = opts.showChannelHint && !channelsConnected
    ? `<div class="ap-channel-skip-bar">
        <span>未接外部消息源：直接对话或下目标会自动跳过「消息接收 / 加工」，直接从拆解与执行切入。</span>
        <button type="button" class="textlink" data-cmd="opensettings" data-key="set-sec-sources">去接入飞书 / 邮件 ›</button>
      </div>`
    : '';
  return `<section class="ap-autopilot-panel" aria-label="默认流程自动推进模式">
    <div class="ap-autopilot-cards" role="radiogroup" aria-label="自动推进挡位">
      ${modes.map(m => {
        const active = mode === m.id;
        return `<button type="button" role="radio" aria-checked="${active ? 'true' : 'false'}" class="ap-autopilot-card is-tone-${m.tone} ${active ? 'is-active' : ''}" data-cmd="autopilotmode" data-key="${m.id}">
          <span class="ap-autopilot-ico">${m.icon}</span>
          <span class="ap-autopilot-copy">
            <strong>${esc(m.label)}</strong>
            <small>${esc(m.desc)}</small>
          </span>
          <span class="ap-autopilot-check" aria-hidden="true">${active ? AP_CHECK_MARK_SVG : ''}</span>
        </button>`;
      }).join('')}
    </div>
    ${channelHint}
  </section>`;
}

function _mwFormatNextShort(sched) {
  if (!sched) return '';
  if (sched.status === 'paused') return '定时已暂停';
  if (typeof formatScheduleNext === 'function') return formatScheduleNext(sched);
  return sched.summary || '定时已同步';
}

function _mwRenderSidebarHtml(items, activeDraft) {
  const isHub = myWorkflowsState.surface === 'system_hub';
  const apMode = _mwCurrentAutopilotMode();
  const rowsHtml = items.map(wf => {
    const isAct = !isHub && activeDraft && activeDraft.id === wf.id;
    const lastSt = wf.last_run?.status || '';
    const schedMeta = wf.linked_schedule ? ` · ${_mwFormatNextShort(wf.linked_schedule)}` : '';
    return `<button type="button" class="mw-rail-item ${isAct ? 'is-active' : ''}" data-cmd="mwselect" data-key="${esc(wf.id)}">
      <div class="mw-rail-item-top">
        <i class="mw-rail-dot ${wf.enabled ? 'is-on' : ''}" aria-hidden="true"></i>
        <strong class="truncate">${esc(wf.name)}</strong>
      </div>
      <div class="mw-rail-item-meta">
        <span class="truncate">${esc(_mwTriggerTag(wf.trigger_type))} · ${Number(wf.node_count || 0)} 节点${esc(schedMeta)}</span>
        ${lastSt ? _mwStatusPillHtml(lastSt) : ''}
      </div>
    </button>`;
  }).join('');

  return `<aside class="mw-rail" aria-label="工作流导航">
    <div class="mw-surface-seg" role="tablist" aria-label="工作流分类">
      <button type="button" role="tab" aria-selected="${!isHub ? 'true' : 'false'}" class="mw-surface-tab ${!isHub ? 'is-active' : ''}" data-cmd="mwsurface" data-key="my">自定义流程${items.length ? `<span class="mw-surface-cnt">${items.length}</span>` : ''}</button>
      <button type="button" role="tab" aria-selected="${isHub ? 'true' : 'false'}" class="mw-surface-tab ${isHub ? 'is-active' : ''}" data-cmd="mwsurface" data-key="system_hub">默认流程</button>
    </div>
    ${isHub
      ? `<div class="mw-rail-hub-note">
          <div class="mw-rail-hub-badge ${apMode === 'full_auto' ? 'is-warn' : ''}">${apMode === 'full_auto' ? AP_SHIELD_WARN_SVG : AP_SHIELD_CHECK_SVG}<span>${apMode === 'full_auto' ? '全自动托管' : '关键点确认'}</span></div>
          <p>所有直接对话、长期目标与定时任务默认沿用这套主干推进；未接消息源时自动跳过前两步。</p>
          <button type="button" class="btn-sm" data-cmd="mwsurface" data-key="my">管理自定义流程 (${items.length})</button>
        </div>`
      : `<div class="mw-rail-head">
          <strong>自定义流程</strong>
          <button type="button" class="btn-sm primary" data-cmd="mwnewblank" title="新建自定义流程">＋ 新建</button>
        </div>
        <div class="mw-rail-list">
          ${rowsHtml || '<div class="mw-rail-empty">还没有自定义流程，可从模板创建、从定时/任务一键沉淀，或在下方用一句话生成。</div>'}
        </div>`}
  </aside>`;
}

function _mwRenderAddNodePopoverHtml() {
  if (!myWorkflowsState.addMenuOpen) return '';
  const reg = _mwRegistry();
  const kinds = reg.meta_kinds || [];
  const types = reg.node_types || [];
  return `<div class="mw-node-palette" role="menu" aria-label="选择要添加的节点类型">
    <div class="mw-palette-head">
      <strong>添加节点</strong>
      <button type="button" class="icon-btn-xs" data-cmd="mwtoggleaddmenu" aria-label="${workflowUiText('关闭')}">×</button>
    </div>
    <div class="mw-palette-body">
      ${kinds.map(k => {
        const group = types.filter(t => t.kind === k.id);
        if (!group.length) return '';
        return `<div class="mw-palette-group">
          <div class="mw-palette-gtitle">${esc(k.label)}</div>
          <div class="mw-palette-grid">
            ${group.map(t => `<button type="button" class="mw-palette-item" data-cmd="mwaddnode" data-key="${esc(t.type)}">
              <span class="mw-palette-ico">${ICONS[t.icon] || ICONS.spark}</span>
              <span class="mw-palette-copy">
                <strong>${esc(t.label)}</strong>
                <small>${esc(t.description || '')}</small>
              </span>
            </button>`).join('')}
          </div>
        </div>`;
      }).join('')}
    </div>
  </div>`;
}

function _mwRenderCanvasHtml(draft) {
  const nodes = draft.definition?.nodes || [];
  const edges = draft.definition?.edges || [];
  const selId = myWorkflowsState.selectedNodeId;
  const runByNode = {};
  if (myWorkflowsState.activeRun && Array.isArray(myWorkflowsState.activeRun.node_runs)) {
    for (const nr of myWorkflowsState.activeRun.node_runs) runByNode[nr.node_id] = nr;
  }

  const cardsHtml = nodes.map((n, idx) => {
    const spec = _mwSpecByType(n.type);
    const isSel = selId === n.id && myWorkflowsState.inspectorOpen;
    const summaryRows = typeof SchemaForm !== 'undefined'
      ? SchemaForm.summarize(spec, n.config, { formatEngine: _mwFormatEngineLabel })
      : [];
    const nr = runByNode[n.id];
    return `<article class="mw-cnode is-kind-${esc(n.kind)} ${isSel ? 'is-selected' : ''}" data-mw-node-id="${esc(n.id)}" data-mw-x="${Number(n.pos?.x ?? (44 + idx * 268))}" data-mw-y="${Number(n.pos?.y ?? 60)}">
      <div class="mw-cnode-head" data-mw-drag-node="${esc(n.id)}">
        <span class="mw-cnode-kind">${esc(_mwKindLabel(n.kind))}</span>
        <strong class="truncate">${esc(n.title)}</strong>
        ${nr ? _mwStatusPillHtml(nr.status) : `<span class="mw-cnode-idx">#${idx + 1}</span>`}
      </div>
      <button type="button" class="mw-cnode-body" data-cmd="mwselectnode" data-key="${esc(n.id)}">
        <div class="mw-cnode-type">${ICONS[spec.icon] || ICONS.spark}<span>${esc(spec.label)}</span></div>
        ${summaryRows.length
          ? `<div class="mw-cnode-sum">${summaryRows.map(s => `<div class="mw-cnode-sum-line truncate">${esc(s.text)}</div>`).join('')}</div>`
          : `<div class="mw-cnode-sum"><div class="mw-cnode-sum-line is-muted">点击配置参数与 Prompt</div></div>`}
      </button>
      ${spec.ports?.in !== 0 ? `<span class="mw-port is-in" data-mw-port-in="${esc(n.id)}" aria-hidden="true"></span>` : ''}
      ${spec.ports?.out !== 0 ? `<button type="button" class="mw-port is-out" data-mw-port-out="${esc(n.id)}" title="拖到另一节点连线" aria-label="从 ${esc(n.title)} 连线"></button>` : ''}
    </article>`;
  }).join('');

  return `<div class="mw-canvas-wrap" data-mw-canvas="1">
    <div class="mw-canvas-hud">
      <button type="button" class="btn-sm" data-cmd="mwtoggleaddmenu">＋ 添加节点</button>
      <button type="button" class="btn-sm subtle" data-cmd="mwautolayout">自动排布</button>
      <span class="mw-hud-hint">${nodes.length} 个节点 · ${edges.length} 条连线 · 点击节点打开表单配置</span>
    </div>
    ${_mwRenderAddNodePopoverHtml()}
    <div class="mw-canvas-stage" data-mw-stage="1">
      <svg class="mw-edges-svg" data-mw-edges="1" aria-hidden="true"></svg>
      <div class="mw-nodes-layer" data-mw-nodes="1">${cardsHtml}</div>
    </div>
  </div>`;
}

function _mwRenderStepListHtml(draft) {
  const nodes = draft.definition?.nodes || [];
  return `<div class="mw-step-list-wrap">
    <div class="mw-step-list-head">
      <span>共 ${nodes.length} 步，可上下调序或点开右侧表单配置</span>
      <button type="button" class="btn-sm" data-cmd="mwtoggleaddmenu">＋ 添加节点</button>
    </div>
    ${_mwRenderAddNodePopoverHtml()}
    <div class="mw-step-cards">
      ${nodes.map((n, idx) => {
        const spec = _mwSpecByType(n.type);
        const isSel = myWorkflowsState.selectedNodeId === n.id && myWorkflowsState.inspectorOpen;
        const summaryRows = typeof SchemaForm !== 'undefined'
          ? SchemaForm.summarize(spec, n.config, { formatEngine: _mwFormatEngineLabel })
          : [];
        return `<div class="mw-step-row ${isSel ? 'is-selected' : ''}">
          <span class="mw-step-num">${idx + 1}</span>
          <button type="button" class="mw-step-main" data-cmd="mwselectnode" data-key="${esc(n.id)}">
            <div class="mw-step-top">
              <span class="mw-cnode-kind is-kind-${esc(n.kind)}">${esc(_mwKindLabel(n.kind))}</span>
              <strong>${esc(n.title)}</strong>
              <small>${esc(spec.label)}</small>
            </div>
            ${summaryRows.length ? `<div class="mw-step-sub truncate">${esc(summaryRows.map(s => s.text).join(' · '))}</div>` : ''}
          </button>
          <div class="mw-step-acts">
            <button type="button" class="icon-btn-xs" data-cmd="mwmoveup" data-key="${esc(n.id)}" ${idx === 0 ? 'disabled' : ''} title="上移">↑</button>
            <button type="button" class="icon-btn-xs" data-cmd="mwmovedown" data-key="${esc(n.id)}" ${idx === nodes.length - 1 ? 'disabled' : ''} title="下移">↓</button>
            <button type="button" class="icon-btn-xs" data-cmd="mwdelnode" data-key="${esc(n.id)}" title="删除节点">×</button>
          </div>
        </div>`;
      }).join('')}
    </div>
  </div>`;
}

function _mwRenderRunsHtml(draft) {
  const runs = Array.isArray(draft.runs) ? draft.runs : [];
  const activeRun = myWorkflowsState.activeRun || runs[0] || null;
  const gateWaiting = activeRun && activeRun.status === 'waiting_gate';

  return `<div class="mw-runs-wrap">
    <div class="mw-run-launch-bar">
      <input id="mwRunInput" type="text" class="sf-input" value="${esc(myWorkflowsState.runInput || '')}" placeholder="输入本次运行材料或留空使用触发器默认值…">
      <button type="button" class="btn-sm" data-cmd="mwdryrun" ${myWorkflowsState.runBusy ? 'disabled' : ''}>${myWorkflowsState.runBusy ? '运行中…' : '安全试跑'}</button>
      <button type="button" class="btn-sm primary" data-cmd="mwrun" ${myWorkflowsState.runBusy ? 'disabled' : ''}>${myWorkflowsState.runBusy ? '运行中…' : '立即运行'}</button>
    </div>
    ${gateWaiting ? `<section class="mw-gate-card" role="region" aria-label="等待人工审核">
      <div class="mw-gate-head">
        <strong>等待人工审核确认</strong>
        ${_mwStatusPillHtml('waiting_gate')}
      </div>
      <p class="mw-gate-prompt">${esc((activeRun.node_runs || []).slice().reverse().find(nr => nr.status === 'waiting_gate')?.meta?.gate_prompt || '请确认上游节点输出无误后放行。')}</p>
      <textarea id="mwGateComment" rows="2" class="sf-textarea" placeholder="可选：填写补充指令或打回原因…">${esc(myWorkflowsState.gateComment || '')}</textarea>
      <div class="mw-gate-acts">
        <button type="button" class="btn-sm" data-cmd="mwgatereject" data-key="${esc(activeRun.id)}:${Number(activeRun.revision || 1)}" ${myWorkflowsState.runBusy ? 'disabled' : ''}>打回重跑</button>
        <button type="button" class="btn-sm primary" data-cmd="mwgateapprove" data-key="${esc(activeRun.id)}:${Number(activeRun.revision || 1)}" ${myWorkflowsState.runBusy ? 'disabled' : ''}>✓ 审核通过并继续</button>
      </div>
    </section>` : ''}
    ${activeRun ? `<div class="mw-run-detail">
      <div class="mw-run-detail-head">
        <strong>运行记录 ${esc(activeRun.id)}</strong>
        ${_mwStatusPillHtml(activeRun.status)}
      </div>
      <div class="mw-nrun-list">
        ${(activeRun.node_runs || []).map((nr, i) => `<details class="mw-nrun-card" ${nr.status === 'waiting_gate' || nr.status === 'failed' || i === (activeRun.node_runs.length - 1) ? 'open' : ''}>
          <summary>
            <span class="mw-step-num">${i + 1}</span>
            <strong>${esc(nr.node_title)}</strong>
            <small>${esc(nr.node_type)}</small>
            ${_mwStatusPillHtml(nr.status)}
          </summary>
          <pre class="mw-nrun-out">${esc(nr.output_text || '（无输出）')}</pre>
        </details>`).join('')}
      </div>
    </div>` : '<div class="mw-empty-runs hint">暂无运行记录，点击上方「安全试跑」或「立即运行」体验完整流程。</div>'}
  </div>`;
}

function _mwRenderInspectorHtml(draft) {
  if (!myWorkflowsState.inspectorOpen || !myWorkflowsState.selectedNodeId) return '';
  const nodes = draft.definition?.nodes || [];
  const node = nodes.find(n => n.id === myWorkflowsState.selectedNodeId);
  if (!node) return '';
  const spec = _mwSpecByType(node.type);
  const idx = nodes.findIndex(n => n.id === node.id);
  const upstreamVars = nodes.slice(0, Math.max(0, idx)).map(u => ({
    token: `{{${u.id}.output}}`,
    label: `${u.title} 输出`,
  }));
  const formHtml = typeof SchemaForm !== 'undefined'
    ? SchemaForm.render(spec.config_schema || [], node.config || {}, {
        prefix: `mwf_${node.id}`,
        nodes,
        currentNodeId: node.id,
        upstreamVars,
        engineScope: 'my-workflow-node',
      })
    : '';

  return `<aside class="mw-inspector" aria-label="节点配置抽屉">
    <div class="mw-insp-head">
      <div class="mw-insp-title-wrap">
        <span class="mw-cnode-kind is-kind-${esc(node.kind)}">${esc(_mwKindLabel(node.kind))}</span>
        <strong>${esc(spec.label)}</strong>
      </div>
      <button type="button" class="icon-btn-xs" data-cmd="mwcloseinsp" aria-label="关闭节点配置">×</button>
    </div>
    <div class="mw-insp-body" id="mwInspectorBody" data-mw-insp-node="${esc(node.id)}">
      <div class="sf-field">
        <label class="sf-label" for="mwNodeTitleInput">节点名称</label>
        <input id="mwNodeTitleInput" type="text" class="sf-input" data-mw-node-title="${esc(node.id)}" value="${esc(node.title)}" maxlength="40">
      </div>
      ${formHtml}
    </div>
    <div class="mw-insp-foot">
      <button type="button" class="btn-sm subtle" data-cmd="mwdelnode" data-key="${esc(node.id)}">删除此节点</button>
      <div class="mw-insp-foot-right">
        <button type="button" class="btn-sm" data-cmd="mwmoveup" data-key="${esc(node.id)}" ${idx <= 0 ? 'disabled' : ''}>前移</button>
        <button type="button" class="btn-sm" data-cmd="mwmovedown" data-key="${esc(node.id)}" ${idx >= nodes.length - 1 ? 'disabled' : ''}>后移</button>
      </div>
    </div>
  </aside>`;
}

function _mwRenderPromptComposerHtml(hasDraft) {
  const plan = myWorkflowsState.planPreview;
  const chips = [
    '每天工作日 9 点订阅飞书消息，Python 脚本去重后拆解任务，人工审核通过后派 Codex 执行并 Review',
    '手动输入数据，Python 脚本预处理，Agent 做指标异常分析并人工审阅',
    ...(hasDraft ? ['在末尾加一个人工审核节点'] : []),
  ];
  return `<div class="mw-composer-dock">
    ${plan ? `<div class="mw-plan-preview">
      <div class="mw-plan-head">
        <strong>${plan.mode === 'create' ? '已生成工作流草案' : '已生成修改方案'}</strong>
        <span class="mw-plan-sum truncate">${esc(plan.summary || '')}</span>
      </div>
      <div class="mw-plan-ops">${(plan.ops || []).slice(0, 6).map(o => `<span class="chip">${esc(o.summary)}</span>`).join('')}</div>
      <div class="mw-plan-acts">
        <button type="button" class="btn-sm subtle" data-cmd="mwclearplan">放弃</button>
        ${hasDraft ? `<button type="button" class="btn-sm" data-cmd="mwapplyplan" data-key="replace">应用到当前工作流</button>` : ''}
        <button type="button" class="btn-sm primary" data-cmd="mwapplyplan" data-key="new">创建为新工作流</button>
      </div>
    </div>` : ''}
    <div class="mw-prompt-chips">
      ${chips.map(c => `<button type="button" class="sf-mini-chip mw-prompt-chip" data-cmd="mwpromptchip" data-key="${esc(c)}"><span class="mw-chip-ico" aria-hidden="true">${ICONS.spark}</span><span>${esc(c.length > 34 ? c.slice(0, 33) + '…' : c)}</span></button>`).join('')}
    </div>
    <form id="mwPromptForm" class="wf-omni-card composer-box mw-prompt-box">
      <textarea id="mwPromptInput" rows="2" placeholder="用一句话创建或修改工作流（支持定时、订阅消息、固定脚本、数据分析、目标分阶、任务分解、人工审核、执行与 Review）…">${esc(myWorkflowsState.promptText || '')}</textarea>
      <div class="composer-bar">
        <span class="mw-composer-hint">Prompt 自动编译节点与表单配置</span>
        <button type="submit" class="composer-send-btn" ${myWorkflowsState.planBusy ? 'disabled' : ''} aria-label="生成或修改工作流">${myWorkflowsState.planBusy ? '…' : ICONS.send}</button>
      </div>
    </form>
  </div>`;
}

function _mwTemplateVisual(tpl) {
  const byId = {
    tpl_daily_im_tasks: { icon: 'calendarCheck', tone: 'info' },
    tpl_data_analysis: { icon: 'barChart', tone: 'ok' },
    tpl_goal_delivery: { icon: 'target', tone: 'warn' },
    tpl_blank: { icon: 'spark', tone: 'neutral' },
  };
  const fallback = byId[tpl?.id] || { icon: 'flow', tone: 'neutral' };
  const iconKey = tpl?.icon || fallback.icon;
  const toneRaw = String(tpl?.tone || fallback.tone || 'neutral').trim().toLowerCase();
  const tone = ['info', 'ok', 'warn', 'neutral'].includes(toneRaw) ? toneRaw : 'neutral';
  return { icon: ICONS[iconKey] || ICONS.flow || ICONS.spark, tone };
}

function _mwRenderEmptyGalleryHtml() {
  const tpls = _mwTemplates();
  return `<div class="mw-empty-stage">
    <div class="mw-empty-hero">
      <h2>创建你的第一条工作流</h2>
      <p>自由组合定时触发、订阅消息、固定脚本、Agentic Prompt 节点与人工审核，或直接用下方一句话生成。</p>
    </div>
    <div class="mw-tpl-grid">
      ${tpls.map(t => {
        const vis = _mwTemplateVisual(t);
        const nodes = Array.isArray(t.nodes) ? t.nodes : [];
        return `<button type="button" class="mw-tpl-card is-tone-${esc(vis.tone)}" data-cmd="mwcreatetpl" data-key="${esc(t.id)}">
        <div class="mw-tpl-head">
          <span class="mw-tpl-ico is-tone-${esc(vis.tone)}" aria-hidden="true">${vis.icon}</span>
          <strong class="mw-tpl-name">${esc(t.name)}</strong>
          <span class="chip mw-tpl-count">${nodes.length} 节点</span>
        </div>
        <p>${esc(t.description || '')}</p>
        <div class="mw-tpl-chain">${nodes.map((n, idx) => {
          const spec = _mwSpecByType(n.type);
          const nIcon = ICONS[spec.icon] || ICONS.spark;
          const kind = n.kind || spec.kind || 'agent';
          const sep = idx < nodes.length - 1 ? '<i class="mw-tpl-sep" aria-hidden="true">›</i>' : '';
          return `<span class="mw-tpl-chain-item"><span class="mw-tpl-step"><span class="mw-tpl-step-ico is-kind-${esc(kind)}" aria-hidden="true">${nIcon}</span><span>${esc(n.title)}</span></span>${sep}</span>`;
        }).join('')}</div>
      </button>`;
      }).join('')}
    </div>
  </div>`;
}

function myWorkflowsView() {
  const items = _mwList();
  const isHub = myWorkflowsState.surface === 'system_hub';
  const draft = isHub ? null : _mwEnsureDraft();

  if (isHub && typeof _legacyWorkflowHubBodyHtml === 'function') {
    return `${topbar('工作流', '', '')}
      <div class="mw-shell" id="myWorkflowsShell">
        ${_mwRenderSidebarHtml(items, null)}
        <div class="mw-main is-hub">
          ${renderAutopilotPanelHtml({ showChannelHint: true })}
          ${_legacyWorkflowHubBodyHtml()}
        </div>
      </div>`;
  }

  const vm = myWorkflowsState.viewMode || 'canvas';
  const schedChip = draft?.linked_schedule
    ? `<button type="button" class="mw-sched-pill ${draft.linked_schedule.status === 'paused' ? 'is-paused' : ''}" data-cmd="schedopen" data-key="${esc(draft.linked_schedule.id)}" title="查看并管理已同步的定时任务">${ICONS.calendarCheck}<span>${esc(_mwFormatNextShort(draft.linked_schedule))}</span></button>`
    : '';
  const topBarHtml = draft
    ? `<div class="mw-toolbar">
        <div class="mw-toolbar-left">
          <input id="mwWorkflowNameInput" type="text" class="mw-title-input" value="${esc(draft.name || '')}" maxlength="64" aria-label="流程名称">
          <button type="button" role="switch" aria-checked="${draft.enabled !== false ? 'true' : 'false'}" class="ap-switch ${draft.enabled !== false ? 'is-on' : ''}" data-cmd="mwtoggleenabled" title="启用或停用此自定义流程" aria-label="启用自定义流程"><span class="ap-switch-thumb" aria-hidden="true"></span></button>
          ${schedChip}
          ${myWorkflowsState.dirty ? '<span class="chip mw-dirty-chip">未保存</span>' : ''}
        </div>
        <div class="mw-toolbar-mid">
          <div class="lw-mode-seg" role="tablist" aria-label="流程视图">
            <button type="button" role="tab" aria-selected="${vm === 'canvas'}" class="lw-mode-seg-btn ${vm === 'canvas' ? 'is-active' : ''}" data-cmd="mwview" data-key="canvas">画布编排</button>
            <button type="button" role="tab" aria-selected="${vm === 'list'}" class="lw-mode-seg-btn ${vm === 'list' ? 'is-active' : ''}" data-cmd="mwview" data-key="list">步骤清单</button>
            <button type="button" role="tab" aria-selected="${vm === 'runs'}" class="lw-mode-seg-btn ${vm === 'runs' ? 'is-active' : ''}" data-cmd="mwview" data-key="runs">运行与审核</button>
          </div>
        </div>
        <div class="mw-toolbar-right">
          <button type="button" class="btn-sm subtle" data-cmd="mwdup" data-key="${esc(draft.id)}">${workflowUiText('复制')}</button>
          <button type="button" class="btn-sm subtle" data-cmd="mwdel" data-key="${esc(draft.id)}">${workflowUiText('删除')}</button>
          <button type="button" class="btn-sm" data-cmd="mwdryrun" ${myWorkflowsState.runBusy ? 'disabled' : ''}>试跑</button>
          <button type="button" class="btn-sm primary" data-cmd="mwsave" ${myWorkflowsState.busy ? 'disabled' : ''}>${myWorkflowsState.busy ? '<span class="lw-health-spin" aria-hidden="true"><i></i><i></i><i></i><i></i></span><span>保存中…</span>' : workflowUiText('保存')}</button>
        </div>
      </div>`
    : '';

  let workspaceBody = '';
  if (!draft) {
    workspaceBody = _mwRenderEmptyGalleryHtml();
  } else if (vm === 'list') {
    workspaceBody = _mwRenderStepListHtml(draft);
  } else if (vm === 'runs') {
    workspaceBody = _mwRenderRunsHtml(draft);
  } else {
    workspaceBody = _mwRenderCanvasHtml(draft);
  }

  return `${topbar('工作流', '', '')}
    <div class="mw-shell" id="myWorkflowsShell">
      ${_mwRenderSidebarHtml(items, draft)}
      <div class="mw-main">
        ${topBarHtml}
        <div class="mw-stage-row">
          <div class="mw-stage-content">${workspaceBody}</div>
          ${draft ? _mwRenderInspectorHtml(draft) : ''}
        </div>
        ${_mwRenderPromptComposerHtml(Boolean(draft))}
      </div>
    </div>`;
}

function _mwDrawEdges(canvasEl, draft) {
  if (!canvasEl || !draft?.definition) return;
  const svg = canvasEl.querySelector('[data-mw-edges]');
  const nodesLayer = canvasEl.querySelector('[data-mw-nodes]');
  if (!svg || !nodesLayer) return;
  const nodes = draft.definition.nodes || [];
  const edges = draft.definition.edges || [];
  const posMap = {};
  let maxX = 960;
  let maxY = 420;
  nodes.forEach(n => {
    const el = nodesLayer.querySelector(`[data-mw-node-id="${CSS.escape(n.id)}"]`);
    const x = Number(n.pos?.x ?? 44);
    const y = Number(n.pos?.y ?? 60);
    if (el) {
      el.style.transform = `translate3d(${x}px, ${y}px, 0)`;
    }
    const w = el ? el.offsetWidth || 228 : 228;
    const h = el ? el.offsetHeight || 108 : 108;
    posMap[n.id] = { x, y, w, h };
    maxX = Math.max(maxX, x + w + 120);
    maxY = Math.max(maxY, y + h + 120);
  });
  svg.setAttribute('viewBox', `0 0 ${maxX} ${maxY}`);
  svg.setAttribute('width', String(maxX));
  svg.setAttribute('height', String(maxY));
  let paths = '';
  for (const e of edges) {
    const a = posMap[e.from];
    const b = posMap[e.to];
    if (!a || !b) continue;
    const x1 = a.x + a.w;
    const y1 = a.y + a.h / 2;
    const x2 = b.x;
    const y2 = b.y + b.h / 2;
    if (b.y > a.y + 40 && x2 < x1) {
      const midY = Math.round((a.y + a.h + b.y) / 2);
      paths += `<path class="mw-edge-path is-${esc(e.kind || 'next')}" d="M ${x1} ${y1} L ${x1 + 18} ${y1} Q ${x1 + 28} ${y1} ${x1 + 28} ${y1 + 14} L ${x1 + 28} ${midY - 10} Q ${x1 + 28} ${midY} ${x1 + 16} ${midY} L ${x2 - 16} ${midY} Q ${x2 - 28} ${midY} ${x2 - 28} ${midY + 10} L ${x2 - 28} ${y2 - 10} Q ${x2 - 28} ${y2} ${x2 - 16} ${y2} L ${x2} ${y2}"/>`;
    } else {
      const dx = Math.max(44, Math.abs(x2 - x1) * 0.45);
      paths += `<path class="mw-edge-path is-${esc(e.kind || 'next')}" d="M ${x1} ${y1} C ${x1 + dx} ${y1}, ${x2 - dx} ${y2}, ${x2} ${y2}"/>`;
    }
  }
  svg.innerHTML = paths;
}

function wireMyWorkflowsEvents(rootEl) {
  if (!rootEl) return;
  if (myWorkflowsState.surface === 'system_hub') {
    if (typeof _legacyWireWorkflowHubEvents === 'function') _legacyWireWorkflowHubEvents(rootEl);
    return;
  }
  const shell = rootEl.querySelector('#myWorkflowsShell');
  if (!shell) return;
  const draft = _mwEnsureDraft();

  // Position nodes + draw SVG edges
  const canvasEl = shell.querySelector('[data-mw-canvas]');
  if (canvasEl && draft) {
    _mwDrawEdges(canvasEl, draft);
    if (canvasEl.dataset.mwDragBound !== '1') {
      canvasEl.dataset.mwDragBound = '1';
      let dragState = null;
      canvasEl.addEventListener('pointerdown', e => {
        const handle = e.target.closest('[data-mw-drag-node]');
        if (!handle || e.button !== 0) return;
        const nid = handle.dataset.mwDragNode;
        const curDraft = _mwEnsureDraft();
        const node = curDraft?.definition?.nodes?.find(n => n.id === nid);
        if (!node) return;
        dragState = { nid, sx: e.clientX, sy: e.clientY, ox: Number(node.pos?.x || 44), oy: Number(node.pos?.y || 60), moved: false };
        handle.setPointerCapture?.(e.pointerId);
      });
      canvasEl.addEventListener('pointermove', e => {
        if (!dragState) return;
        const dx = e.clientX - dragState.sx;
        const dy = e.clientY - dragState.sy;
        if (Math.abs(dx) > 3 || Math.abs(dy) > 3) dragState.moved = true;
        const curDraft = _mwEnsureDraft();
        const node = curDraft?.definition?.nodes?.find(n => n.id === dragState.nid);
        if (!node) return;
        node.pos = { x: Math.max(12, Math.round(dragState.ox + dx)), y: Math.max(12, Math.round(dragState.oy + dy)) };
        _mwDrawEdges(canvasEl, curDraft);
      });
      canvasEl.addEventListener('pointerup', () => {
        if (dragState?.moved) myWorkflowsState.dirty = true;
        dragState = null;
      });
    }
  }

  // Bind SchemaForm in Inspector
  const inspBody = shell.querySelector('#mwInspectorBody');
  if (inspBody && draft && typeof SchemaForm !== 'undefined') {
    const nid = inspBody.dataset.mwInspNode;
    const node = draft.definition?.nodes?.find(n => n.id === nid);
    if (node) {
      SchemaForm.bind(inspBody, {
        onChange: (key, val) => {
          node.config = node.config || {};
          node.config[key] = val;
          myWorkflowsState.dirty = true;
          const cardEl = shell.querySelector(`.mw-cnode[data-mw-node-id="${CSS.escape(nid)}"] .mw-cnode-sum`);
          if (cardEl) {
            const spec = _mwSpecByType(node.type);
            const sum = SchemaForm.summarize(spec, node.config, { formatEngine: _mwFormatEngineLabel });
            cardEl.innerHTML = sum.length
              ? sum.map(s => `<div class="mw-cnode-sum-line truncate">${esc(s.text)}</div>`).join('')
              : '<div class="mw-cnode-sum-line is-muted">点击配置参数与 Prompt</div>';
          }
        },
        onStructuralChange: (key, val) => {
          node.config = node.config || {};
          if (val && typeof val === 'object' && '__tagAdd' in val) {
            const cur = Array.isArray(node.config[key]) ? [...node.config[key]] : [];
            if (!cur.includes(val.__tagAdd)) cur.push(val.__tagAdd);
            node.config[key] = cur;
          } else if (val && typeof val === 'object' && '__tagRemove' in val) {
            const cur = Array.isArray(node.config[key]) ? node.config[key] : [];
            node.config[key] = cur.filter(x => x !== val.__tagRemove);
          } else {
            node.config[key] = val;
          }
          myWorkflowsState.dirty = true;
          if (typeof render === 'function') render();
        },
      });
    }
    const titleIn = inspBody.querySelector('[data-mw-node-title]');
    if (titleIn && titleIn.dataset.mwBound !== '1') {
      titleIn.dataset.mwBound = '1';
      titleIn.addEventListener('input', () => {
        if (node) {
          node.title = titleIn.value.slice(0, 40) || _mwSpecByType(node.type).label;
          myWorkflowsState.dirty = true;
          const cardTitle = shell.querySelector(`.mw-cnode[data-mw-node-id="${CSS.escape(nid)}"] .mw-cnode-head strong`);
          if (cardTitle) cardTitle.textContent = node.title;
        }
      });
    }
  }

  // Bind workflow name, prompt form, run input, gate comment
  const nameIn = shell.querySelector('#mwWorkflowNameInput');
  if (nameIn && nameIn.dataset.mwBound !== '1') {
    nameIn.dataset.mwBound = '1';
    nameIn.addEventListener('input', () => {
      const cur = _mwEnsureDraft();
      if (cur) { cur.name = nameIn.value.slice(0, 64); myWorkflowsState.dirty = true; }
    });
  }
  const runIn = shell.querySelector('#mwRunInput');
  if (runIn && runIn.dataset.mwBound !== '1') {
    runIn.dataset.mwBound = '1';
    runIn.addEventListener('input', () => { myWorkflowsState.runInput = runIn.value; });
  }
  const gateIn = shell.querySelector('#mwGateComment');
  if (gateIn && gateIn.dataset.mwBound !== '1') {
    gateIn.dataset.mwBound = '1';
    gateIn.addEventListener('input', () => { myWorkflowsState.gateComment = gateIn.value; });
  }
  const promptIn = shell.querySelector('#mwPromptInput');
  if (promptIn && promptIn.dataset.mwBound !== '1') {
    promptIn.dataset.mwBound = '1';
    promptIn.addEventListener('input', () => { myWorkflowsState.promptText = promptIn.value; });
    promptIn.addEventListener('keydown', e => {
      if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) {
        e.preventDefault();
        _mwCompilePrompt(promptIn.value);
      }
    });
  }
  const promptForm = shell.querySelector('#mwPromptForm');
  if (promptForm && promptForm.dataset.mwBound !== '1') {
    promptForm.dataset.mwBound = '1';
    promptForm.addEventListener('submit', e => {
      e.preventDefault();
      _mwCompilePrompt(shell.querySelector('#mwPromptInput')?.value || myWorkflowsState.promptText);
    });
  }
  if (typeof syncAllApPickers === 'function') syncAllApPickers(shell);
}

function handleMyWorkflowsCmd(cmd, key) {
  if (cmd === 'mwsurface') {
    myWorkflowsState.surface = key === 'system_hub' ? 'system_hub' : 'my';
    if (typeof render === 'function') render();
    return true;
  }
  if (cmd === 'mwselect') {
    _mwSelectWorkflow(key);
    return true;
  }
  if (cmd === 'mwnewblank') {
    _mwCreateFromTemplate('tpl_blank', '新工作流');
    return true;
  }
  if (cmd === 'mwcreatetpl') {
    _mwCreateFromTemplate(key);
    return true;
  }
  if (cmd === 'mwview') {
    myWorkflowsState.viewMode = ['canvas', 'list', 'runs'].includes(key) ? key : 'canvas';
    myWorkflowsState.addMenuOpen = false;
    if (myWorkflowsState.viewMode === 'runs') myWorkflowsState.inspectorOpen = false;
    if (typeof render === 'function') render();
    return true;
  }
  if (cmd === 'mwtoggleaddmenu') {
    myWorkflowsState.addMenuOpen = !myWorkflowsState.addMenuOpen;
    if (typeof render === 'function') render();
    return true;
  }
  if (cmd === 'mwaddnode') {
    _mwAddNodeByType(key);
    return true;
  }
  if (cmd === 'mwselectnode') {
    myWorkflowsState.selectedNodeId = key;
    myWorkflowsState.inspectorOpen = true;
    myWorkflowsState.addMenuOpen = false;
    if (typeof render === 'function') render();
    return true;
  }
  if (cmd === 'mwcloseinsp') {
    myWorkflowsState.inspectorOpen = false;
    if (typeof render === 'function') render();
    return true;
  }
  if (cmd === 'mwdelnode') {
    _mwDeleteNode(key);
    return true;
  }
  if (cmd === 'mwmoveup') {
    _mwMoveNode(key, -1);
    return true;
  }
  if (cmd === 'mwmovedown') {
    _mwMoveNode(key, 1);
    return true;
  }
  if (cmd === 'mwautolayout') {
    const draft = _mwEnsureDraft();
    if (draft?.definition?.nodes) {
      _mwAutoLayout(draft.definition.nodes);
      myWorkflowsState.dirty = true;
      if (typeof render === 'function') render();
    }
    return true;
  }
  if (cmd === 'mwtoggleenabled') {
    const draft = _mwEnsureDraft();
    if (draft) {
      draft.enabled = draft.enabled === false;
      myWorkflowsState.dirty = true;
      if (typeof render === 'function') render();
    }
    return true;
  }
  if (cmd === 'mwsave') {
    _mwSaveDraft();
    return true;
  }
  if (cmd === 'mwdup') {
    api('/api/my-workflows/duplicate', { id: key }).then(res => {
      if (Array.isArray(res?.items)) data.my_workflows = res.items;
      if (res?.workflow) _mwSelectWorkflow(res.workflow.id);
      if (typeof toast === 'function') toast('已复制工作流');
    }).catch(err => toast?.(err?.message || '复制失败'));
    return true;
  }
  if (cmd === 'mwdel') {
    api('/api/my-workflows/delete', { id: key }).then(res => {
      if (Array.isArray(res?.items)) data.my_workflows = res.items;
      if (Array.isArray(res?.schedules)) data.schedules = res.schedules;
      if (Array.isArray(res?.pending_workflow_gates)) data.pending_workflow_gates = res.pending_workflow_gates;
      myWorkflowsState.activeId = '';
      myWorkflowsState.draft = null;
      myWorkflowsState.dirty = false;
      myWorkflowsState.inspectorOpen = false;
      if (typeof toast === 'function') toast('已删除自定义流程');
      if (typeof render === 'function') render();
    }).catch(err => toast?.(err?.message || '删除失败'));
    return true;
  }
  if (cmd === 'mwdryrun') {
    _mwRunCurrent({ dryRun: true });
    return true;
  }
  if (cmd === 'mwrun') {
    _mwRunCurrent({ dryRun: false });
    return true;
  }
  if (cmd === 'mwgateapprove' || cmd === 'mwgatereject') {
    const [rid, rev] = String(key || '').split(':');
    _mwDecideGate(rid, rev, cmd === 'mwgateapprove' ? 'approve' : 'reject');
    return true;
  }
  if (cmd === 'mwpromptchip') {
    myWorkflowsState.promptText = key;
    _mwCompilePrompt(key);
    return true;
  }
  if (cmd === 'mwclearplan') {
    myWorkflowsState.planPreview = null;
    if (typeof render === 'function') render();
    return true;
  }
  if (cmd === 'mwapplyplan') {
    _mwApplyPlan(key === 'new');
    return true;
  }
  return false;
}

function applyMyWorkflowNodeEngineSelection(routingSlot, agentId) {
  const [nid, fieldKey] = String(routingSlot || '').split(':');
  const draft = _mwEnsureDraft();
  if (!draft || !nid) return false;
  const node = draft.definition?.nodes?.find(n => n.id === nid);
  if (!node) return false;
  node.config = node.config || {};
  node.config[fieldKey || 'engine'] = String(agentId || 'auto').trim().toLowerCase() || 'auto';
  myWorkflowsState.dirty = true;
  if (typeof render === 'function') render();
  return true;
}

if (typeof window !== 'undefined') {
  window.myWorkflowsView = myWorkflowsView;
  window.wireMyWorkflowsEvents = wireMyWorkflowsEvents;
  window.handleMyWorkflowsCmd = handleMyWorkflowsCmd;
  window.applyMyWorkflowNodeEngineSelection = applyMyWorkflowNodeEngineSelection;
  window.renderAutopilotPanelHtml = renderAutopilotPanelHtml;
  window._mwSelectWorkflow = _mwSelectWorkflow;
}
