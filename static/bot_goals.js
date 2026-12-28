'use strict';
function goalUiText(source) { return globalThis.ApliotI18n?.label?.(source) ?? source; }

/**
 * Veeco v0.3.0 — Goal Progress Tree & Serene Single-Focus Vixi PM Right Panel.
 *
 * Strictly aligned with Veeco Design System & v4 visual design:
 * - Zero OKR / KR jargon: 2-layer structure (Goal -> Phase / Owner Branches -> Task DAG leaves)
 * - 0% duplication between center tree canvas and right panel (Mode B: `推进` | `节点`)
 * - Mode A right panel: compact two-line Goal Directory + bidirectional task<->goal links
 * - Vixi Chat Mini-Tree Proposal Card & Task Detail 38px Goal Link Bar
 * - Strict CSP: zero inline `style="..."` attributes; all dynamic geometry & SVG curves via CSSOM
 * - Zero bare `<select>`: uses `richPicker()` or clean popover triggers
 */

const botGoalsState = {
  activeGoalId: '',
  detailById: {},           // gid -> full goal detail from /api/goal/<gid>
  panelOpen: false,
  loadingGoalId: '',
  evaluatingGoalId: '',
  rpTab: 'feed',            // 'feed' | 'criteria' | 'node'
  groupBy: 'phase',         // 'phase' | 'owner'
  highlightRisk: true,
  selectedNodeId: '',
  collapsedBranches: {},    // `${gid}:${branchId}` -> boolean
  zoom: 1,
  switcherOpen: false,
  moreMenuOpen: false,
  approvalsExpanded: false,
  completedOpen: false,
  pmDraft: '',
  pmBusy: false,
  pmBusyGoalId: '',
  pmPendingUserText: '',
  pmPendingAnswers: null,
  pmPendingAttachments: [],
  pmRetries: new Map(),
  pmBusySince: 0,
  draftingGoalId: '',
  finalizingGoalId: '',
  inlineProposal: null,     // { proposal, line, scope, due, launching }
  createModalOpen: false,
  createLoading: false,
  createDraft: { intent: '', line: '', scope: '', due: '' },
  addNodeModalOpen: false,
  addNodeBusy: false,
  editingNodeId: '',
  deletingNodeId: '',
  runPrompt: null,          // { goalId, nodeId, op: 'add_batch'|'redo_run', runKey }
  runBusy: false,
  addNodeDraft: { title: '', body: '', phase_id: '', owner_type: 'agent', owner_label: '', owner_target: '', due: '', deps: [], launch_now: false },
};

let _bgtElapsedTimer = null;

function _bgtResolveActiveExec() {
  try {
    if (typeof resolveBotComposerExec === 'function') {
      const ex = resolveBotComposerExec('goal:' + botGoalsState.activeGoalId);
      if (ex && ex.agent && ex.agent !== 'auto' && ex.agent !== 'local') {
        return { agent: String(ex.agent), model_params: ex.params || undefined };
      }
    }
  } catch {}
  return {};
}

function _bgtSyncElapsedTimer() {
  if (botGoalsState.pmBusy) {
    if (!_bgtElapsedTimer) {
      _bgtElapsedTimer = setInterval(() => {
        if (!botGoalsState.pmBusy) {
          clearInterval(_bgtElapsedTimer);
          _bgtElapsedTimer = null;
          return;
        }
        const el = document.querySelector('[data-bgt-elapsed]');
        if (el && botGoalsState.pmBusySince) {
          const sec = Math.max(1, Math.round((Date.now() - botGoalsState.pmBusySince) / 1000));
          el.textContent = `${sec}s`;
        }
        document.querySelectorAll('[data-gchat-step-elapsed]').forEach((stepEl) => {
          const since = Number(stepEl.dataset.gchatStepElapsed || 0);
          if (since > 0) stepEl.textContent = `${Math.max(0, Math.floor((Date.now() - since) / 1000))}s`;
        });
      }, 500);
    }
  } else if (_bgtElapsedTimer) {
    clearInterval(_bgtElapsedTimer);
    _bgtElapsedTimer = null;
  }
}

function _bgtReqId() {
  try {
    if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
      return crypto.randomUUID();
    }
  } catch {}
  return `req_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`;
}

function _bgtSyncNodeModalDraftFromDom() {
  GoalReporting.readEditor();
  const titleEl = document.getElementById('bgtAddNodeTitleInput');
  const bodyEl = document.getElementById('bgtAddNodeBodyInput');
  const ownerEl = document.getElementById('bgtAddNodeOwnerInput');
  const memberEl = document.getElementById('bgtAddNodeMemberPicker');
  const dueEl = document.getElementById('bgtAddNodeDueInput');
  const phEl = document.getElementById('bgtAddNodePhasePicker');
  if (titleEl) botGoalsState.addNodeDraft.title = titleEl.value;
  if (bodyEl) botGoalsState.addNodeDraft.body = bodyEl.value;
  if (ownerEl) botGoalsState.addNodeDraft.owner_label = ownerEl.value;
  if (memberEl) botGoalsState.addNodeDraft.owner_target = memberEl.value;
  if (dueEl) botGoalsState.addNodeDraft.due = dueEl.value;
  if (phEl) botGoalsState.addNodeDraft.phase_id = phEl.value;
  const matter = document.getElementById('gcMatterName');
  if (matter) botGoalsState.addNodeDraft.newMatter = matter.value;
}

function _bgtSyncCreateModalDraftFromDom() {
  const intentEl = document.getElementById('bgtCreateIntentInput');
  const dueEl = document.getElementById('bgtCreateDueInput');
  const lineEl = document.getElementById('bgtCreateLinePicker');
  const weeklyEl = document.getElementById('bgtWeeklyTarget');
  if (intentEl) botGoalsState.createDraft.intent = intentEl.value;
  if (dueEl) botGoalsState.createDraft.due = dueEl.value;
  if (lineEl) botGoalsState.createDraft.line = lineEl.value;
  if (weeklyEl) botGoalsState.createDraft.weeklyTarget = weeklyEl.value;
}

function _bgtTeamContextForLine(lineId) {
  const lid = String(lineId || '').trim();
  const teamSnap = (typeof data !== 'undefined' && data?.team) ? data.team : null;
  const binding = (lid && teamSnap?.line_bindings?.[lid]) ? teamSnap.line_bindings[lid] : null;
  if (!binding || binding.share_scope !== 'org_shared' || !binding.org_id) {
    return { bound: false, orgId: '', sharedLineId: '', members: [], capabilities: [] };
  }
  const dir = teamSnap?.directories?.[binding.org_id] || {};
  return {
    bound: true,
    orgId: String(binding.org_id),
    sharedLineId: String(binding.shared_line_id || ''),
    members: Array.isArray(dir.members) ? dir.members : [],
    capabilities: Array.isArray(dir.capabilities) ? dir.capabilities : [],
  };
}

function _bgtDelegationStatusLabel(st) {
  const map = {
    draft_confirm: '待确认发出',
    queued_outbox: '正在投递',
    pending_accept: '待对方接单',
    accepted: '对方已接单',
    running: '对方推进中',
    waiting_review: '已提交交付 · 待你验收',
    completed: '已验收完成',
    rejected: '对方已退回',
    canceled: '已撤回',
  };
  return map[String(st || '').toLowerCase()] || '';
}

function _bgtEsc(v) {
  if (typeof esc === 'function') return esc(v);
  return String(v ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}

const _BGT_CHECK_SVG = '<svg class="bgt-chk-svg" viewBox="0 0 16 16" aria-hidden="true"><path d="M3.5 8.3 6.6 11.4 12.6 4.8"/></svg>';
const _BGT_CHEVRON_SVG = '<svg class="bgt-chev-svg" viewBox="0 0 16 16" aria-hidden="true"><path d="m6 4 4 4-4 4"/></svg>';
const _BGT_CHEVRON_DOWN_SVG = '<svg class="bgt-chev-down-svg" viewBox="0 0 16 16" aria-hidden="true"><path d="M4.25 6.25 8 10l3.75-3.75"/></svg>';
const _BGT_BACK_SVG = '<svg class="bgt-back-svg" viewBox="0 0 16 16" aria-hidden="true"><path d="M12.5 8H3.75"/><path d="M7.25 4.5 3.75 8l3.5 3.5"/></svg>';
const _BGT_MORE_SVG = '<svg class="bgt-more-svg" viewBox="0 0 16 16" aria-hidden="true"><circle cx="3.6" cy="8" r="1.15"/><circle cx="8" cy="8" r="1.15"/><circle cx="12.4" cy="8" r="1.15"/></svg>';
const _BGT_CLOSE_SVG = '<svg class="bgt-close-svg" viewBox="0 0 16 16" aria-hidden="true"><path d="M11.75 4.25 4.25 11.75"/><path d="m4.25 4.25 7.5 7.5"/></svg>';
const _BGT_MINUS_SVG = '<svg class="bgt-zoom-svg" viewBox="0 0 16 16" aria-hidden="true"><path d="M4 8h8"/></svg>';
const _BGT_PLUS_SVG = '<svg class="bgt-zoom-svg" viewBox="0 0 16 16" aria-hidden="true"><path d="M8 4v8"/><path d="M4 8h8"/></svg>';
const _BGT_GRP_CHEV_SM_SVG = '<svg class="bot-chev-ico is-sm" viewBox="0 0 16 16" aria-hidden="true"><path d="M6 4.2 10 8l-4 3.8"/></svg>';

function _bgtAllGoals() {
  const raw = (typeof data !== 'undefined' && Array.isArray(data?.goals)) ? data.goals : [];
  return raw.filter(g => g && g.id);
}

function _bgtResolveCurrentOwnerBotId() {
  if (typeof page !== 'undefined' && page !== 'bot' && page !== 'today') return '';
  if (typeof botState === 'undefined' || !botState) return '';
  return String(botState.activeBotId || 'master').trim() || 'master';
}

function _bgtResolveScopedFilterOwnerBotId(explicitOwner = '') {
  const exp = String(explicitOwner || '').trim();
  if (exp) return exp;
  if (typeof page !== 'undefined' && page !== 'bot' && page !== 'today') return '';
  if (typeof botState === 'undefined' || !botState) return '';
  if (typeof _botRailScope === 'function' && _botRailScope(_getActiveBotMember()) === 'current') {
    return _bgtResolveCurrentOwnerBotId();
  }
  return '';
}

function _bgtActiveGoals(lineFilter = '', ownerBotId = '') {
  const lineId = String(lineFilter || '').trim();
  const ownerId = String(ownerBotId || '').trim();
  return _bgtAllGoals().filter(g => {
    if (g.status === 'archived' || g.status === 'done') return false;
    if (lineId && g.line !== lineId) return false;
    if (ownerId && (String(g.effective_owner_bot_id || g.owner_bot_id || 'master').trim() || 'master') !== ownerId) return false;
    return true;
  });
}

function _bgtCompletedGoals(lineFilter = '', ownerBotId = '') {
  const lineId = String(lineFilter || '').trim();
  const ownerId = String(ownerBotId || '').trim();
  return _bgtAllGoals().filter(g => {
    if (g.status !== 'done') return false;
    if (lineId && g.line !== lineId) return false;
    if (ownerId && (String(g.effective_owner_bot_id || g.owner_bot_id || 'master').trim() || 'master') !== ownerId) return false;
    return true;
  });
}

function _bgtGetGoal(gid) {
  const id = String(gid || botGoalsState.activeGoalId || '').trim();
  if (!id) return null;
  const cached = botGoalsState.detailById[id];
  const fromState = _bgtAllGoals().find(g => g.id === id) || null;
  if (cached && fromState) {
    if (fromState.weekly && cached.weekly?.today !== fromState.weekly.today) return fromState;
    if (cached.canvas && fromState.revision === cached.revision) {
      const last = new Map((cached.nodes||[]).map(n=>[n.id,n.execution]));
      if ((fromState.nodes||[]).some(n=>n.execution && n.execution.revision !== last.get(n.id)?.revision)) return fromState;
    }
    return Number(fromState.revision || 0) > Number(cached.revision || 0) ? fromState : cached;
  }
  return cached || fromState;
}

function _bgtStoreGoal(goal) {
  if (!goal || !goal.id) return;
  // A detail request started before an edit can arrive after its committed result.
  if (Number(_bgtGetGoal(goal.id)?.revision || 0) > Number(goal.revision || 0)) return;
  if (Array.isArray(goal.nodes) && typeof VeecoCanvas !== 'undefined') {
    const v = VeecoCanvas.state(goal);
    const selected = goal.nodes.find(n=>n.id===v.task);
    if (v.task && !selected) {
      v.task=''; v.focus=''; v.filter='all';
    } else if (selected && v.focus) {
      v.focus=selected.phase_id;
    }
    if (v.focus && !goal.nodes.some(n=>n.phase_id===v.focus)) v.focus='';
    if (goal.id===botGoalsState.activeGoalId && botGoalsState.selectedNodeId &&
        !goal.nodes.some(n=>n.id===botGoalsState.selectedNodeId)) {
      botGoalsState.selectedNodeId='';
      if (botGoalsState.rpTab==='node') botGoalsState.rpTab='feed';
    }
  }
  botGoalsState.detailById[goal.id] = goal;
  if (typeof data !== 'undefined' && Array.isArray(data?.goals)) {
    const idx = data.goals.findIndex(g => g && g.id === goal.id);
    if (idx >= 0) data.goals[idx] = { ...data.goals[idx], ...goal };
    else data.goals.unshift(goal);
  }
}

async function loadBotGoalDetail(gid, { silent = false } = {}) {
  const id = String(gid || '').trim();
  if (!id || typeof api !== 'function') return null;
  botGoalsState.loadingGoalId = id;
  try {
    const det = await api('/api/goal/' + encodeURIComponent(id));
    if (det && det.id) {
      if (Number(_bgtGetGoal(id)?.revision || 0) > Number(det.revision || 0)) return _bgtGetGoal(id);
      _bgtStoreGoal(det);
      if (botGoalsState.activeGoalId === id) {
        const nodes = Array.isArray(det.nodes) ? det.nodes : [];
        if (botGoalsState.selectedNodeId && !nodes.some(n => n.id === botGoalsState.selectedNodeId)) {
          botGoalsState.selectedNodeId = '';
        }
        if (!botGoalsState.selectedNodeId && nodes.length) {
          const preferred = nodes.find(n => n.status === 'blocked') || nodes.find(n => n.status === 'running') || nodes[0];
          botGoalsState.selectedNodeId = preferred?.id || '';
        }
      }
    }
    return det;
  } catch (err) {
    if (!silent && typeof toast === 'function') toast(err?.message || '加载专项详情失败');
    return null;
  } finally {
    if (botGoalsState.loadingGoalId === id) botGoalsState.loadingGoalId = '';
    if (!silent && typeof render === 'function') render();
  }
}

function goalReloadView() {
  const {activeGoalId, rpTab, groupBy, highlightRisk, selectedNodeId, zoom, collapsedBranches} = botGoalsState;
  const g = _bgtGetGoal(activeGoalId);
  if (!g) return null;
  const v = VeecoCanvas.state(g);
  const tree = document.getElementById('bgtTreeViewport');
  const collapsed = Object.keys(collapsedBranches).filter(k => collapsedBranches[k] && k.startsWith(g.id+':'));
  return {id:g.id, line:g.line, rpTab, groupBy, highlightRisk, selectedNodeId, zoom, collapsed,
    panelOpen:botGoalsState.panelOpen, left:tree?.scrollLeft, top:tree?.scrollTop, canvas:VeecoCanvas.viewing(g), home:v.home, section:v.section, chatVersion:1, quote:v.quote,
    viewport:{layout:"chains",mode:v.mode,lane:v.lane,x:v.x, y:v.y, zoom:v.zoom, auto:v.auto, fitAll:v.fitAll}, focus:v.focus, task:v.task, filter:v.filter};
}

async function restoreGoalReloadView(saved) {
  const hit = data.goals?.find(g => g.id === saved.id && g.line === saved.line);
  if (!hit) return;
  const g = await loadBotGoalDetail(hit.id,{silent:true});
  if (!g || g.line !== saved.line || g.id !== hit.id) return;
  const canvas = saved.canvas === true;
  const tabs = canvas ? ['tasks','feed','criteria'] : ['feed','node','criteria'];
  if (canvas && saved.home) tabs.push('guide');
  if (canvas && g.canvas_proposal?.milestones?.length) tabs.push('changes');
  if (canvas && g.status === 'planning' && g.nodes?.length) tabs.push('check');
  if (canvas && g.status === 'review') tabs.push('finish');
  const hasNode = id => (g.nodes || []).some(n => n.id === id);
  const node = hasNode(saved.selectedNodeId) ? saved.selectedNodeId : '';
  const rpTab = tabs.includes(saved.rpTab) && (saved.rpTab !== 'node' || node) ? saved.rpTab : 'feed';
  Object.assign(botGoalsState, {
    activeGoalId:g.id, rpTab, selectedNodeId:node, panelOpen:saved.panelOpen===true, groupBy:saved.groupBy === 'owner' ? 'owner' : 'phase',
    zoom:Math.min(1.4,Math.max(.6,Number(saved.zoom)||1)), highlightRisk:saved.highlightRisk === true,
  });
  for (const key of saved.collapsed || []) {
    if (typeof key === 'string' && key.startsWith(g.id+':')) botGoalsState.collapsedBranches[key] = true;
  }
  const v = VeecoCanvas.state(g);
  v.view = canvas;
  v.home = canvas && saved.home===true;
  if (['chat','overview','detail','ledger','events','trial'].includes(saved.section)) v.section=saved.section;
  if(v.home&&!saved.chatVersion&&v.section==='overview')v.section='chat';
  if(saved.quote){
    const q=saved.quote,target=GoalChat.find(g.chat_map,q.kind,q.id);
    v.quote=target&&g.chat_map.version===q.version?{id:q.id,kind:q.kind,title:target.title,version:q.version}:null;
  }
  if (canvas) {
    const pos = saved.viewport;
    if(['full','overview'].includes(pos?.mode))v.mode=pos.mode;
    v.lane=typeof pos?.lane==='string'?pos.lane:'';
    v.fitAll=pos?.fitAll===true;
    if (pos?.layout==="chains" && [pos.x,pos.y,pos.zoom].every(Number.isFinite) && pos.zoom>0 && pos.zoom<=3 && !pos.auto) {
      Object.assign(v,{x:pos.x,y:pos.y,zoom:pos.zoom,auto:false});
    }
    v.focus = g.phases?.some(p => p.id === saved.focus) ? saved.focus : '';
    v.task = hasNode(saved.task) ? saved.task : '';
    if (v.task) v.closed.clear();
    if (['all','running','need','queued','paused','wait','done'].includes(saved.filter)) v.filter = saved.filter;
  } else {
    botGoalsState.restoreScroll = {id:g.id, left:saved.left, top:saved.top};
  }
  botState.rightMode = 'goal';
}

function openBotGoalTree(gid, { nodeId = '', rpTab = 'feed' } = {}) {
  const id = String(gid || '').trim();
  if (!id) return;
  const g = _bgtGetGoal(id);
  if (id !== botGoalsState.activeGoalId) botGoalsState.pmDraft = '';
  botGoalsState.activeGoalId = id;
  botGoalsState.switcherOpen = false;
  botGoalsState.moreMenuOpen = false;
  botGoalsState.zoom = 1;
  botGoalsState.panelOpen=!!nodeId;
  botGoalsState.rpTab = rpTab === 'node' ? 'node' : 'feed';
  if (g && VeecoCanvas.viewing(g)) {
    const view = VeecoCanvas.state(g);
    if(view.home&&!nodeId)view.section='chat';
    view.task = nodeId; view.focus = ''; view.from = ''; view.filter = 'all';
    botGoalsState.rpTab = view.home && !nodeId ? 'guide' : g.status === 'planning' ? 'feed' : 'tasks';
  }
  if (nodeId) {
    botGoalsState.selectedNodeId = String(nodeId);
  } else if (g && Array.isArray(g.nodes) && g.nodes.length) {
    const pref = g.nodes.find(n => n.status === 'blocked') || g.nodes.find(n => n.status === 'running') || g.nodes[0];
    botGoalsState.selectedNodeId = pref?.id || '';
  } else {
    botGoalsState.selectedNodeId = '';
  }
  const hasRisk = Boolean(g && Array.isArray(g.risk_chain_ids) && g.risk_chain_ids.length > 0);
  botGoalsState.highlightRisk = hasRisk;
  if (typeof botState !== 'undefined') {
    botState.rightMode = 'goal';
    botState.mobileRailOpen = !!nodeId && _botIsNarrow();
  }
  if (typeof render === 'function') render();
  loadBotGoalDetail(id, { silent: false }).then(fresh=>{
    if(!g&&fresh&&botGoalsState.activeGoalId===id&&VeecoCanvas.viewing(fresh)&&
        VeecoCanvas.state(fresh).home&&botGoalsState.rpTab==='feed'&&!botGoalsState.pmBusy&&!nodeId){
      botGoalsState.rpTab='guide';render();
    }
  });
}

function getBotGoalsSummary(lineFilter = '', ownerBotId = '') {
  const list = _bgtActiveGoals(lineFilter, ownerBotId);
  let hasWarn = false;
  let pendingTotal = 0;
  for (const g of list) {
    const pCnt = Number(g.pending_approvals_count || 0);
    const bCnt = Number(g.blocked_count || 0);
    pendingTotal += pCnt;
    if (bCnt > 0 || pCnt > 0 || g.status === 'blocked') hasWarn = true;
  }
  return { count: list.length, hasWarn, pendingTotal, items: list };
}

function _bgtGoalTone(g) {
  if (!g) return 'muted';
  if (g.status === 'planning') return 'accent';
  if (g.status === 'done') return 'ok';
  if (g.status === 'paused' || g.status === 'archived') return 'muted';
  if (Number(g.blocked_count || 0) > 0 || Number(g.pending_approvals_count || 0) > 0 || g.status === 'blocked') return 'warn';
  if (g.status === 'review') return 'accent';
  return 'active';
}

// Rank within the existing owner / line filters. A draft has no execution progress yet.
function _bgtDirectoryState(g) {
  const {lang} = VeecoCanvas;
  if (g.status === 'done') return [5, goalUiText('已达成'), 'ok'];
  if (g.status === 'paused') return [4, goalUiText('已暂停'), 'muted'];
  if (g.blocked_count || g.status === 'blocked') return [0,
    g.blocked_count ? lang(`${g.blocked_count} 处卡点`, `Blocked · ${g.blocked_count}`) : lang('需介入','Blocked'), 'warn'];
  if (g.pending_approvals_count) return [0, lang(`${g.pending_approvals_count} 项待确认`, `Approval · ${g.pending_approvals_count}`), 'warn'];
  if (g.status === 'review') return [1, lang('待终验','Final review'), 'accent'];
  if (g.pending_verify_count) return [1, lang(`${g.pending_verify_count} 项待验收`, `Review · ${g.pending_verify_count}`), 'accent'];
  if (g.status === 'planning') return [3, g.nodes?.length || g.total_count
    ? lang('待定稿','Draft') : lang('讨论中','Planning'), 'muted'];
  if (g.weekly) return g.weekly.count >= g.weekly.target
    ? [2, lang('本周已达标','Weekly target met'), 'ok'] : [2, lang('打卡中','Tracking'), 'active'];
  if (g.days_left < 0) return [0, lang(`逾期 ${-g.days_left} 天`, `${-g.days_left}d overdue`), 'warn'];
  return [2, lang('进行中','In progress'), 'active'];
}

function _bgtResolveLineLabel(lineId) {
  const lid = String(lineId || '').trim();
  if (!lid || lid === 'personal') return '';
  if (typeof _botLineNameById === 'function') return _botLineNameById(lid);
  const lines = (typeof data !== 'undefined' && Array.isArray(data?.lines)) ? data.lines : [];
  const hit = lines.find(l => l && String(l.id || '') === lid);
  return hit ? String(hit.name || lid) : lid;
}

function _bgtDirectoryMeta(g, lineFilter) {
  const {lang} = VeecoCanvas;
  const parts = [];
  const add = (kind, text) => parts.push(`<span class="bgt-dc-meta is-${kind}">${_bgtEsc(text)}</span>`);
  if (g.status === 'done') add('scope', goalUiText(g.scope === 'org' ? '团队' : '个人'));
  if (!lineFilter && g.line && g.line !== 'personal') add('project', _bgtResolveLineLabel(g.line));
  if(g.repeat)add('scope',g.repeat.root && g.repeat.root!==g.id ? lang('周期执行','Run') : lang('周期模板','Template'));
  if (g.weekly) {
    const week = g.weekly.last_day < g.weekly.today ? lang('截止当周', 'Final week') : lang('本周', 'This week');
    add('count', `${week} ${g.weekly.count}/${g.weekly.target}`);
  } else {
    const total = Number(g.total_count ?? g.nodes?.length ?? 0);
    const done = Number(g.done_count ?? g.nodes?.filter(n => n.status === 'done').length ?? 0);
    if (total) add('count', g.status === 'planning'
      ? lang(`${total} 项任务`, `${total} tasks`)
      : lang(`已完成 ${done}/${total}`, `${done}/${total} done`));
    if (Number.isFinite(g.days_left) && g.status !== 'done') {
      const d = g.days_left;
      if (d >= 0) add('due', d ? lang(`剩 ${d} 天`, `${d}d left`) : lang('今天截止','Due today'));
      else if (g.status !== 'active' || g.blocked_count || g.pending_approvals_count || g.pending_verify_count)
        add('late', lang(`逾期 ${-d} 天`, `${-d}d overdue`));
    }
  }
  return parts.join('');
}

function _bgtShouldShowTimeTick(g, pct, hasTime, timePct) {
  if (!hasTime || g.weekly) return false;
  if (!g || g.status === 'done' || g.status === 'review' || g.status === 'archived') return false;
  if (pct >= 100) return false;
  return timePct >= 5 && timePct <= 95;
}

function _bgtCadenceBadgeHtml(node) {
  const mode = node?.cadence?.mode;
  if (mode !== 'batch' && mode !== 'window') return '';
  const en = globalThis.ApliotI18n?.getLocale() === 'en';
  const lbl = mode === 'batch' ? (en ? 'Batch' : '按批') : (en ? 'Daily' : '每日');
  return `<span class="gc-cadence">${lbl}</span>`;
}

function _bgtRenderNodeRunsHtml(g, node) {
  if (!g || !node) return '';
  const mode = node?.cadence?.mode || 'once';
  const runs = Array.isArray(node.runs) ? node.runs : [];
  if (mode === 'once' && runs.length === 0) return '';
  const en = globalThis.ApliotI18n?.getLocale() === 'en';
  const lang = (zh, e) => (en ? e : zh);
  const allNodes = Array.isArray(g.nodes) ? g.nodes : [];
  const deps = (node.deps || []).map(id => allNodes.find(m => m.id === id)).filter(Boolean);
  const onceDepsDone = deps.filter(d => !d.cadence?.mode || d.cadence.mode === 'once').every(d => d.status === 'done');
  const hasBatchDep = deps.some(d => d.cadence?.mode === 'batch');
  const held = Array.isArray(g.canvas_holds) && g.canvas_holds.includes(node.phase_id);
  const canMutateRuns = ['active', 'blocked', 'review'].includes(g.status) && !held;
  const hasActiveRun = runs.some(r => ['pending', 'running', 'blocked'].includes(r.status));
  const stMap = {
    pending: [lang('待开始', 'Pending'), 'muted'],
    running: [lang('执行中', 'Running'), 'accent'],
    blocked: [lang('待处理', 'Blocked'), 'warn'],
    done: [lang('已完成', 'Done'), 'ok'],
    stale: [lang('已作废', 'Stale'), 'muted'],
    skipped: [lang('已跳过', 'Skipped'), 'muted'],
  };
  const headerActs = [];
  if (canMutateRuns && mode === 'batch' && !hasBatchDep && onceDepsDone) {
    headerActs.push(`<button type="button" class="bgt-btn-primary" data-cmd="botgoalrunprompt" data-op="add_batch" data-goal="${_bgtEsc(g.id)}" data-node="${_bgtEsc(node.id)}"${botGoalsState.runBusy ? ' disabled' : ''}>${lang('新增一批', 'Add batch')}</button>`);
    if (!node.source_closed) {
      headerActs.push(`<button type="button" class="bgt-btn-subtle" data-cmd="botgoalrunop" data-op="close_source" data-goal="${_bgtEsc(g.id)}" data-node="${_bgtEsc(node.id)}"${botGoalsState.runBusy ? ' disabled' : ''}>${lang('不再新增批次', 'No more batches')}</button>`);
    } else {
      headerActs.push(`<span class="bgt-run-closed">${lang('已关闭新增', 'Source closed')}</span>`);
    }
  }
  if (canMutateRuns && mode === 'window' && onceDepsDone && !hasActiveRun) {
    headerActs.push(`<button type="button" class="bgt-btn-primary" data-cmd="botgoalrunop" data-op="trigger_window" data-goal="${_bgtEsc(g.id)}" data-node="${_bgtEsc(node.id)}"${botGoalsState.runBusy ? ' disabled' : ''}>${lang('立即汇总', 'Run rollup now')}</button>`);
  }
  const rp = botGoalsState.runPrompt;
  const promptOpen = rp && rp.goalId === g.id && rp.nodeId === node.id;
  const promptHtml = promptOpen
    ? `<div class="bgt-run-prompt" data-bot-key="run-prompt:${_bgtEsc(rp.op)}">
        <div class="bgt-run-prompt-title">${rp.op === 'add_batch' ? lang('新增一批执行', 'Add new batch') : lang(`重做批次 ${rp.runKey}`, `Redo batch ${rp.runKey}`)}</div>
        ${rp.op === 'add_batch'
          ? `<input id="bgtRunLabel" class="bgt-input" maxlength="60" value="${_bgtEsc(rp.label || '')}" placeholder="${lang('批次名称（如：第 1 批 2w）', 'Batch label (e.g. Batch 1)')}">
             <input id="bgtRunAmount" class="bgt-input" type="number" min="0" value="${_bgtEsc(rp.amount || '')}" placeholder="${lang('数量/规模（可选）', 'Amount (optional)')}">`
          : `<input id="bgtRunReason" class="bgt-input" maxlength="200" value="${_bgtEsc(rp.reason || '')}" placeholder="${lang('必填：说明重做原因（将作废下游对应批）', 'Reason for redo (required)')}">`}
        <div class="bgt-run-prompt-acts">
          <button type="button" class="bgt-btn-text" data-cmd="botgoalruncancel">${lang('取消', 'Cancel')}</button>
          <button type="button" class="bgt-btn-primary" data-cmd="botgoalrunsubmit"${botGoalsState.runBusy ? ' disabled' : ''}>${botGoalsState.runBusy ? lang('提交中…', 'Saving…') : lang('确认提交', 'Confirm')}</button>
        </div>
      </div>`
    : '';
  const rowsHtml = runs.length
    ? runs.map(r => {
        const [stTxt, stTone] = stMap[r.status] || [r.status || '—', 'muted'];
        const lbl = r.label && r.label !== r.run_key ? `${r.label} (${r.run_key})` : r.run_key;
        const canMeDone = canMutateRuns && node.owner_type === 'me' && !['done', 'stale', 'skipped'].includes(r.status);
        const canRedo = canMutateRuns && r.status !== 'stale';
        return `<div class="bgt-run-row is-${_bgtEsc(r.status)}" data-bot-key="run-row:${_bgtEsc(node.id)}:${_bgtEsc(r.run_key)}">
          <div class="bgt-run-main">
            <span class="bgt-run-title">${_bgtEsc(lbl)}</span>
            <span class="bgt-run-att">v${Number(r.attempt || 1)}</span>
            ${r.amount != null ? `<span class="bgt-run-amt">${_bgtEsc(String(r.amount))}</span>` : ''}
            <span class="bgt-run-st is-${stTone}">${_bgtEsc(stTxt)}</span>
          </div>
          ${r.reason ? `<div class="bgt-run-reason">${_bgtEsc(r.reason)}</div>` : ''}
          <div class="bgt-run-acts">
            ${r.task_id ? `<button type="button" class="bgt-btn-text" data-cmd="botopentaskdetail" data-key="${_bgtEsc(r.task_id)}" data-kind="task">${lang('看任务', 'Task')}</button>` : ''}
            ${r.pending_verify && r.verify_matter_id ? `<button type="button" class="bgt-btn-primary" data-cmd="botgoalnodeverify" data-goal="${_bgtEsc(g.id)}" data-node="${_bgtEsc(node.id)}" data-matter="${_bgtEsc(r.verify_matter_id)}" data-rev="${_bgtEsc(r.verify_matter_revision || '')}">${lang('验收通过', 'Accept')}</button>` : ''}
            ${canMeDone ? `<button type="button" class="bgt-btn-primary" data-cmd="botgoalrunop" data-op="complete_me" data-goal="${_bgtEsc(g.id)}" data-node="${_bgtEsc(node.id)}" data-run="${_bgtEsc(r.run_key)}"${botGoalsState.runBusy ? ' disabled' : ''}>${lang('确认完成', 'Confirm done')}</button>` : ''}
            ${canRedo ? `<button type="button" class="bgt-btn-text" data-cmd="botgoalrunprompt" data-op="redo_run" data-goal="${_bgtEsc(g.id)}" data-node="${_bgtEsc(node.id)}" data-run="${_bgtEsc(r.run_key)}"${botGoalsState.runBusy ? ' disabled' : ''}>${lang('重做', 'Redo')}</button>` : ''}
          </div>
        </div>`;
      }).join('')
    : `<div class="bgt-runs-empty">${mode === 'batch' ? (hasBatchDep ? lang('等待上游交付可用批次', 'Waiting for completed upstream batches') : lang('暂无批次，可点击「新增一批」开始', 'No batches yet. Add a batch to start.')) : lang('每日到点自动汇总，或点「立即汇总」', 'Runs daily or manually on demand.')}</div>`;
  const titleTxt = mode === 'batch' ? lang('按批运行记录', 'Batch runs') : (mode === 'window' ? lang('每日汇总窗口', 'Daily window runs') : lang('运行批次', 'Node runs'));
  return `<section class="bgt-runs-box" data-bot-key="node-runs:${_bgtEsc(node.id)}">
    <div class="bgt-runs-head"><strong>${titleTxt}</strong><div class="bgt-runs-head-acts">${headerActs.join('')}</div></div>
    ${promptHtml}
    <div class="bgt-runs-list">${rowsHtml}</div>
  </section>`;
}

// Both goal directories pin a single action above the scrolling results.
function renderBotGoalCreateHtml(count) {
  const {lang} = VeecoCanvas;
  const bot = _getActiveBotMember();
  const name = _bgtEsc(bot?.name || 'Vixi');
  const intro = count ? '' : `
    ${_renderBotMascot(bot?.shape, bot?.color, 'bgt-dir-avatar', bot?.is_master)}
    <strong>${lang(`说说目标，让 ${name} 拟方案`, `Tell ${name} your goal to get a plan`)}</strong>`;
  return `<div class="bgt-dir-create${count ? '' : ' is-empty'}" data-bot-key="goals-create">
    <button type="button" class="bgt-dir-new" data-cmd="botgoalcanvascreate">
      ${intro}
      <span class="bgt-dir-cta">${count ? '+ New Goal' : lang('+ 新建专项', '+ New Goal')}</span>
    </button>
  </div>`;
}

function renderBotGoalDirectoryHtml(lineFilter = '', ownerBotId = '') {
  const {lang} = VeecoCanvas;
  const all = _bgtActiveGoals(lineFilter, ownerBotId);
  const states = new Map(all.map(g => [g.id, _bgtDirectoryState(g)]));
  all.sort((a,b) => states.get(a.id)[0] - states.get(b.id)[0] || (b.updated || 0) - (a.updated || 0));
  const completedAll = _bgtCompletedGoals(lineFilter, ownerBotId);
  const chevSvg = typeof _botChevronSvg === 'function' ? _botChevronSvg('bot-chev-ico is-sm') : _BGT_GRP_CHEV_SM_SVG;
  const completedGlyphHtml = typeof _botGroupGlyphHtml === 'function'
    ? _botGroupGlyphHtml('completed')
    : `<span class="bot-grp-glyph is-muted" aria-hidden="true">${_BGT_CHECK_SVG}</span>`;

  const renderCard = g => {
    const id = _bgtEsc(g.id), title = _bgtEsc(g.title);
    const [, label, tone] = states.get(g.id) || _bgtDirectoryState(g);
    const done = g.status === 'done', review = g.status === 'review';
    const current = typeof botState !== 'undefined' && botState.rightMode === 'goal' && botGoalsState.activeGoalId === g.id;
    const pct = Math.max(0, Math.min(100, Number(g.pct || 0)));
    const tick = _bgtShouldShowTimeTick(g, pct, Number.isFinite(g.time_pct), g.time_pct);
    const progress = !done && !g.weekly && !g.canvas && g.status !== 'planning' &&
      Number.isFinite(g.pct) && (g.total_count || g.nodes?.length);
    const remove = lang('删除专项', 'Delete goal');
    let quick = '';
    if (done) {
      quick = ['reactivate','archive'].map((act,i) => `<button type="button" class="bgt-dc-mini-act" data-cmd="botgoalact" data-key="${id}" data-act="${act}">${goalUiText(i?'归档':'恢复')}</button>`).join('');
    } else if (!g.canvas && !g.weekly && g.status !== 'planning') {
      quick = `<button type="button" class="bgt-dc-verify-btn${review?' is-review':''}" data-cmd="botgoalact" data-key="${id}" data-act="complete"
        title="${lang('验收整个专项并标记达成','Accept and complete the entire goal')}">${_BGT_CHECK_SVG}${review?lang('验收达成','Complete'):lang('验收','Accept')}</button>`;
    }
    return `<article class="bgt-dir-card is-tone-${tone}${done?' is-done-card':''}${current?' is-active':''}" data-bot-key="goal-card:${id}" data-key="${id}">
      <button type="button" class="bgt-dc-main" data-cmd="botgoalopen" data-key="${id}" title="${title}">
        <span class="bgt-dc-title">${title}</span>
        <span class="bgt-dc-foot">
          <span class="bgt-dc-status is-${tone}"><span class="bgt-dot is-${tone}" aria-hidden="true"></span>${_bgtEsc(label)}</span>
          ${_bgtDirectoryMeta(g, lineFilter)}
          ${progress?`<span class="bgt-time-bar" aria-hidden="true"><span class="bgt-time-fill is-${tone}" data-bgt-width="${pct}%"></span>
            ${tick?`<span class="bgt-time-tick" data-bgt-left="${g.time_pct}%"></span>`:''}</span><span class="bgt-dc-pct">${pct}%</span>`:''}
        </span>
      </button>
      <div class="bgt-dc-right">${quick}
        <button class="bgt-dc-delete" type="button" data-cmd="botgoalact" data-act="delete" data-key="${id}"
          title="${remove}" aria-label="${remove} · ${title}">${ICONS.trash}</button>
      </div>
    </article>`;
  };

  const activeHtml = all.length
    ? `<div class="bgt-dir-list" data-bot-key="goals-dir-list">${all.map(renderCard).join('')}</div>`
    : '';

  let completedSecHtml = '';
  if (completedAll.length > 0) {
    const isOpen = Boolean(botGoalsState.completedOpen);
    completedSecHtml = `<section class="bot-v4-grp bot-completed-grp bgt-dir-completed${isOpen ? ' is-open' : ' is-collapsed'}${all.length ? '' : ' is-leading'}" data-bot-key="goals-dir-completed">
      <button type="button" class="bot-v4-grp-head is-completed bgt-dir-completed-head" data-cmd="botgoalcompletedtoggle" aria-expanded="${isOpen}">
        <span class="bot-v4-grp-lbl bgt-dir-completed-l">
          <span class="bot-grp-caret bgt-dir-completed-caret${isOpen ? ' is-open' : ''}" aria-hidden="true">${chevSvg}</span>
          ${completedGlyphHtml}
          <span>${goalUiText('已达成')}</span>
        </span>
        <span class="bot-v4-grp-right"><span class="bot-v4-grp-cnt bgt-dir-completed-cnt">${completedAll.length}</span></span>
      </button>
      ${isOpen ? `<div class="bgt-dir-list is-completed-list" data-bot-key="goals-completed-list">${completedAll.map(renderCard).join('')}</div>` : ''}
    </section>`;
  }

  return activeHtml + completedSecHtml;
}

// ── Bidirectional Link: Compact Goal Strip on Goal-Linked Task/Matter Rows ───

function findGoalForTaskId(taskId) {
  const tid = String(taskId || '').trim();
  if (!tid) return null;
  const allTasks = (typeof data !== 'undefined' && Array.isArray(data?.tasks)) ? data.tasks : [];
  const t = allTasks.find(x => x && x.id === tid);
  const directGid = String(t?.goal || '').trim();
  if (directGid) {
    const g = _bgtGetGoal(directGid);
    if (g) return g;
  }
  for (const g of _bgtAllGoals()) {
    const nodes = Array.isArray(g.nodes) ? g.nodes : [];
    if (nodes.some(n => n.task_id === tid)) return g;
    const ms = Array.isArray(g.milestones) ? g.milestones : [];
    if (ms.some(m => m.task_id === tid)) return g;
  }
  return null;
}

const _BGT_ROW_GOAL_ICO_SVG = '<svg class="bgt-rgl-ico-svg" viewBox="0 0 16 16" aria-hidden="true"><circle cx="8" cy="8" r="5.5"/><circle cx="8" cy="8" r="2"/></svg>';
const _BGT_ROW_ARROW_SVG = '<svg class="bgt-rgl-arrow-svg" viewBox="0 0 16 16" aria-hidden="true"><path d="M5.2 10.8 10.8 5.2"/><path d="M6.2 5.2h4.6v4.6"/></svg>';
const _BGT_GOAL_PREFIX_SEP_RE = /^(?:\.\.\.|…)?\s*[·•\-—–/|：:›>]+\s*(.+)$/;
const _BGT_GOAL_PREFIX_PAREN_RE = /^(?:\.\.\.|…)?\s*(?:（(.+?)(?:）|$)|\((.+?)(?:\)|$))\s*$/;

function stripGoalTitlePrefix(rawTitle, goalTitle) {
  const t = String(rawTitle || '').trim();
  const g = String(goalTitle || '').trim();
  if (!t || !g) return t;
  const prefixes = [];
  for (const cand of [g, g.slice(0, 22).trim()]) {
    if (cand && !prefixes.includes(cand)) prefixes.push(cand);
  }
  for (const pref of prefixes) {
    const minLen = pref === g ? 2 : 4;
    if (pref.length < minLen || !t.startsWith(pref)) continue;
    const rem = t.slice(pref.length);
    if (!rem) continue;
    const mSep = _BGT_GOAL_PREFIX_SEP_RE.exec(rem);
    if (mSep) {
      const rest = String(mSep[1] || '').trim();
      if (rest.length >= 2) return rest;
    }
    const mPar = _BGT_GOAL_PREFIX_PAREN_RE.exec(rem);
    if (mPar) {
      const rest = String(mPar[1] || mPar[2] || '').trim();
      if (rest.length >= 2) return rest;
    }
  }
  return t;
}

function _bgtTaskIdFromItem(item) {
  if (!item || typeof item !== 'object') return '';
  const fp = String(item.source_fingerprint || '');
  if (fp.startsWith('task:')) return fp.slice(5).trim();
  if (fp.startsWith('cand:')) return fp.slice(5).trim();
  if (item.linked_task_id) return String(item.linked_task_id).trim();
  if (item.id && (item.goal || item.flow || item.status !== undefined)) return String(item.id).trim();
  return '';
}

function findGoalTitleForItem(item) {
  if (!item || typeof item !== 'object') return '';
  const directTitle = String(item.goal_title || '').trim();
  if (directTitle) return directTitle;
  const directGid = String(item.goal_id || item.goal || '').trim();
  if (directGid) {
    const g = _bgtGetGoal(directGid);
    if (g?.title) return String(g.title).trim();
  }
  const tid = _bgtTaskIdFromItem(item);
  if (tid) {
    const g = findGoalForTaskId(tid);
    if (g?.title) return String(g.title).trim();
  }
  return '';
}

function resolveMatterDisplayTitle(item, fallbackRaw = '') {
  // A hover preview or a different turn's title is intentionally independent.
  const label = (!fallbackRaw || fallbackRaw === item?.title) && item?.display_title;
  const raw = String(label || fallbackRaw || item?.title || '').trim();
  if (!raw) return '';
  const gTitle = findGoalTitleForItem(item);
  if (!gTitle) return raw;
  const stripped = stripGoalTitlePrefix(raw, gTitle);
  if (stripped && stripped !== raw) {
    if (/(?:\.\.\.|…)+$/.test(stripped)) {
      const tid = _bgtTaskIdFromItem(item);
      const g = tid ? findGoalForTaskId(tid) : null;
      const node = g && Array.isArray(g.nodes) ? g.nodes.find(n => n && n.task_id === tid) : null;
      const nTitle = node ? stripGoalTitlePrefix(String(node.title || '').trim(), gTitle) : '';
      const stem = stripped.replace(/(?:\.\.\.|…)+$/, '').trim();
      if (nTitle && stem.length >= 2 && nTitle.startsWith(stem)) return nTitle;
    }
    return stripped;
  }
  return raw;
}

function renderMatterGoalCapsuleHtml(m) {
  if (!m) return '';
  let tid = '';
  const fp = String(m.source_fingerprint || '');
  if (fp.startsWith('task:')) tid = fp.slice(5);
  else if (fp.startsWith('cand:')) tid = fp.slice(5);
  else if (m.linked_task_id) tid = String(m.linked_task_id);
  if (!tid) return '';
  const g = findGoalForTaskId(tid);
  if (!g) return '';
  const blk = Number(g.blocked_count || 0);
  const pct = Math.max(0, Math.min(100, Math.round(Number(g.pct || 0))));
  const tail = blk > 0 ? `${blk} 卡点` : `${pct}%`;
  const nodeMatch = (g.nodes || []).find(n => n.task_id === tid);
  const stateCls = blk > 0 ? ' is-warn' : '';
  return `<button type="button" class="bgt-row-goal-link${stateCls}" data-cmd="botgoalopen" data-key="${_bgtEsc(g.id)}" data-node="${_bgtEsc(nodeMatch?.id || '')}" title="打开所属专项进度树图：${_bgtEsc(g.title)}">
    <span class="bgt-rgl-ico" aria-hidden="true">${_BGT_ROW_GOAL_ICO_SVG}</span>
    <span class="bgt-rgl-title">${_bgtEsc(g.title)}</span>
    <span class="bgt-rgl-stat${stateCls}">${_bgtEsc(tail)}</span>
    <span class="bgt-rgl-arrow" aria-hidden="true">${_BGT_ROW_ARROW_SVG}</span>
  </button>`;
}

// ── Scene 3: 38px Task Detail Goal Link Bar ──────────────────────────────────

function renderTaskGoalLinkBarHtml(task) {
  if (!task || !task.id) return '';
  const g = task.goal ? _bgtGetGoal(task.goal) : findGoalForTaskId(task.id);
  if (!g) return '';
  const nodes = Array.isArray(g.nodes) ? g.nodes : [];
  const total = Number(g.total_count ?? nodes?.length ?? 0);
  const done = Number(g.done_count ?? nodes.filter(n => n.status === 'done').length ?? 0);
  const pct = Math.max(0, Math.min(100, Number(g.pct || 0)));
  const tone = _bgtGoalTone(g);
  const curNode = nodes.find(n => n.task_id === task.id) || null;

  let crumbsHtml = '';
  if (curNode) {
    const upTxt = curNode.upstream_text && curNode.upstream_text !== '无' ? `前置 ${curNode.upstream_text}` : '';
    const downTxt = curNode.downstream_text && curNode.downstream_text !== '目标收口' && curNode.downstream_text !== '专项收口' ? `下游 ◷ ${curNode.downstream_text}` : '';
    const bits = [];
    if (upTxt) bits.push(`<span class="bgt-gl-crumb">${_bgtEsc(upTxt)}</span><span class="bgt-gl-sep" aria-hidden="true">→</span>`);
    bits.push('<span class="bgt-gl-crumb is-cur">当前任务</span>');
    if (downTxt) bits.push(`<span class="bgt-gl-sep" aria-hidden="true">→</span><span class="bgt-gl-crumb">${_bgtEsc(downTxt)}</span>`);
    crumbsHtml = `<div class="bgt-gl-crumbs">${bits.join('')}</div>`;
  }

  const daysTxt = typeof g.days_left === 'number'
    ? (g.days_left >= 0 ? ` · 剩 ${g.days_left} 天` : ` · 逾期 ${Math.abs(g.days_left)} 天`)
    : '';

  return `<div class="bgt-goal-link-bar" data-bot-key="task-goal-link:${_bgtEsc(g.id)}">
    <div class="bgt-gl-left">
      <span class="bgt-dot is-${tone}" aria-hidden="true"></span>
      <span class="bgt-gl-title">${_bgtEsc(g.title)}</span>
      <div class="bgt-prog-track is-mini"><div class="bgt-prog-fill is-${tone}" data-bgt-width="${pct}%"></div></div>
      <span class="bgt-gl-stat">${done}/${total} (${pct}%)${_bgtEsc(daysTxt)}</span>
    </div>
    ${crumbsHtml}
    <button type="button" class="bgt-gl-open-btn" data-cmd="botgoalopen" data-key="${_bgtEsc(g.id)}" data-node="${_bgtEsc(curNode?.id || '')}"><span>查看专项</span><span class="bgt-inline-ext-ico" aria-hidden="true">${_BGT_ROW_ARROW_SVG}</span></button>
  </div>`;
}

// ── Scene 2: Vixi Chat Mini-Tree Proposal Card ───────────────────────────────

function _bgtGoalSchedules(g) {
  if (!g || !g.id) return [];
  const gid = String(g.id);
  const raw = (typeof data !== 'undefined' && Array.isArray(data?.schedules))
    ? data.schedules
    : (Array.isArray(g.schedules) ? g.schedules : []);
  if (!raw.length) return [];
  const taskIds = new Set();
  for (const t of (Array.isArray(g.tasks) ? g.tasks : [])) {
    if (t && t.id) taskIds.add(String(t.id));
  }
  for (const c of (Array.isArray(g.pending_candidates) ? g.pending_candidates : [])) {
    if (c && c.id) taskIds.add(String(c.id));
  }
  for (const n of (Array.isArray(g.nodes) ? g.nodes : [])) {
    if (n && n.task_id) taskIds.add(String(n.task_id));
    for (const r of (Array.isArray(n?.runs) ? n.runs : [])) {
      if (r && r.task_id) taskIds.add(String(r.task_id));
    }
  }
  if (typeof data !== 'undefined') {
    for (const t of (Array.isArray(data?.tasks) ? data.tasks : [])) {
      if (t && t.id && String(t.goal || '') === gid) taskIds.add(String(t.id));
    }
    for (const c of (Array.isArray(data?.candidates) ? data.candidates : [])) {
      if (c && c.id && String(c.goal || '') === gid) taskIds.add(String(c.id));
    }
  }
  const seen = new Set();
  const matched = [];
  const legacyKey = 'goal_due_' + gid;
  for (const s of raw) {
    if (!s || !s.id || seen.has(s.id)) continue;
    const sk = String(s.session_kind || '');
    const sid = String(s.session_id || '');
    const isDirect = (sk === 'goal' && sid === gid) || (!sk && String(s.request_key || '') === legacyKey);
    const isViaTask = sk === 'task' && Boolean(sid) && taskIds.has(sid);
    if (!isDirect && !isViaTask) continue;
    seen.add(s.id);
    matched.push(s);
  }
  const rank = st => (st === 'active' ? 0 : (st === 'paused' ? 1 : 2));
  matched.sort((a, b) => {
    const rd = rank(a.status) - rank(b.status);
    if (rd !== 0) return rd;
    const na = Number(a.next_run_at || 0) || 9999999999;
    const nb = Number(b.next_run_at || 0) || 9999999999;
    if (na !== nb) return na - nb;
    return Number(b.updated || 0) - Number(a.updated || 0);
  });
  return matched;
}

function renderGoalSchedulesSectionHtml(g, opts = {}) {
  if (!g || !g.id) return '';
  const items = _bgtGoalSchedules(g);
  if (!items.length && opts.hideWhenEmpty) return '';
  const gid = _bgtEsc(g.id);
  const canAdd = g.status !== 'archived';
  const rowsHtml = items.length
    ? `<div class="bgt-sched-list">${items.map(s => {
        const dotCls = s.status === 'active' ? 'is-ok' : (s.status === 'paused' ? 'is-warn' : 'is-muted');
        const rowCls = s.status === 'paused' ? ' is-paused' : (s.status === 'completed' ? ' is-done' : '');
        const nextTxt = typeof formatScheduleNext === 'function'
          ? formatScheduleNext(s)
          : (s.status === 'paused' ? goalUiText('已暂停') : (s.status === 'completed' ? goalUiText('已完成') : ''));
        const viaTask = s.session_kind === 'task' && s.session_title
          ? `${goalUiText('来自任务')} · ${s.session_title}`
          : '';
        const metaParts = [s.summary || '', nextTxt, viaTask].filter(Boolean);
        return `<div class="bgt-sched-row${rowCls}" data-bot-key="goal-sched:${_bgtEsc(s.id)}">
          <div class="bgt-sched-main">
            <span class="bgt-dot ${dotCls}" aria-hidden="true"></span>
            <div class="bgt-sched-text">
              <strong class="bgt-sched-name truncate" title="${_bgtEsc(s.title)}">${_bgtEsc(s.title)}</strong>
              <small class="bgt-sched-sub truncate" title="${_bgtEsc(metaParts.join(' · '))}">${_bgtEsc(metaParts.join(' · '))}</small>
            </div>
          </div>
          <div class="bgt-sched-acts">
            <button type="button" class="bgt-sched-btn" data-cmd="schededit" data-key="${_bgtEsc(s.id)}">${goalUiText('编辑')}</button>
            <button type="button" class="bgt-sched-btn" data-cmd="schedopen" data-key="${_bgtEsc(s.id)}">${goalUiText('详情')}</button>
          </div>
        </div>`;
      }).join('')}</div>`
    : `<div class="bgt-sched-empty">${goalUiText('暂无关联定时任务')}</div>`;
  return `<section class="bgt-sched-sec" data-bot-key="goal-sched-sec:${gid}" aria-label="${goalUiText('关联定时任务')}">
    <div class="bgt-sched-head">
      <span class="bgt-sched-title"><span>${goalUiText('关联定时任务')}</span>${items.length ? `<span class="bgt-sched-count">${items.length}</span>` : ''}</span>
      ${canAdd ? `<button type="button" class="bgt-sched-add" data-cmd="schedfromsession" data-key="goal:${gid}">＋ ${goalUiText('新建')}</button>` : ''}
    </div>
    ${rowsHtml}
  </section>`;
}

function renderWeeklyGoalHtml(g) {
  const w = g.weekly;
  const gid = _bgtEsc(g.id);
  const active = g.status === 'active';
  const labels = {active: '跟踪中', paused: goalUiText('已暂停'), done: '目标已达成', archived: goalUiText('已归档')};
  const entries = Object.entries(w.records).sort(([a], [b]) => b.localeCompare(a));
  const period = w.last_day < w.today ? '截止当周' : '本周';
  return `<section class="bgt-proposal-card bgt-weekly" aria-label="个人打卡目标">
    <div class="bgt-proposal-head"><strong>${_bgtEsc(g.title)}</strong><span class="bgt-badge">${labels[g.status] || '跟踪中'}</span></div>
    <div class="bgt-weekly-body">
      <strong>${period} ${w.count} / ${w.target} 次${w.count >= w.target ? ' · 已达标' : ''}</strong>
      <span class="bgt-proposal-sub">${_bgtEsc(w.week)} 起 · 累计达标 ${w.weeks_met} 周${g.due ? ` · 截止 ${_bgtEsc(g.due)}` : ''}</span>
      ${active ? `<div class="bgt-proposal-actions"><label>活动日期 <input type="date" class="bgt-input" min="${_bgtEsc(g.start_date)}" max="${w.last_day}" value="${w.last_day}"></label>
        <button type="button" class="bgt-btn-primary" data-cmd="botgoalcheckin" data-key="${gid}" data-revision="${g.revision}">记录一次</button></div>` : ''}
      ${entries.length ? `<details><summary>打卡记录（${entries.length} 天）</summary>${entries.map(([day, count]) =>
        `<div class="bgt-proposal-actions"><span>${_bgtEsc(day)} · ${count} 次</span>${active ? `<button type="button" class="bgt-btn-text" data-cmd="botgoalundo" data-key="${gid}" data-day="${_bgtEsc(day)}" data-revision="${g.revision}">撤销一次</button>` : ''}</div>`).join('')}</details>` : '<span class="bgt-proposal-sub">暂无本人打卡记录</span>'}
    </div>
    ${renderGoalSchedulesSectionHtml(g, { hideWhenEmpty: true })}
    <div class="bgt-proposal-foot">
      ${active && w.can_complete ? `<button class="bgt-btn-primary" data-cmd="botgoalact" data-act="complete" data-key="${gid}">确认整个目标达成</button>` : ''}
      ${active || g.status === 'paused' ? `<button class="bgt-btn-text" data-cmd="botgoalact" data-act="${active ? 'pause' : 'resume'}" data-key="${gid}">${active ? '暂停记录' : '恢复记录'}</button>` : ''}
      <button class="bgt-btn-text" data-cmd="botgoalact" data-act="${g.status === 'archived' ? 'unarchive' : 'archive'}" data-key="${gid}">${g.status === 'archived' ? '恢复跟踪' : '归档目标'}</button>
    </div></section>`;
}

function renderBotGoalProposalCardHtml() {
  const wrap = botGoalsState.inlineProposal;
  if (!wrap || !wrap.proposal) return '';
  const p = wrap.proposal;
  if (p.weekly_target) {
    return `<div class="bot-chat-msg is-sec bgt-proposal-wrap" data-bot-key="goal-proposal-card"><section class="bgt-proposal-card">
      <div class="bgt-proposal-head"><strong>${_bgtEsc(p.title)}</strong><span class="bgt-badge">${goalUiText('待确认')}</span></div>
      <div class="bgt-weekly-body"><span>${goalUiText('每周')} ${p.weekly_target} 次 · 本人打卡${p.due ? ` · 截止 ${_bgtEsc(p.due)}` : ''}</span>
        <span class="bgt-proposal-sub">每周一重新计数，保留历次记录。${p.due ? '到截止日，每周均达标后可确认整个目标达成。' : ''}</span></div>
      <div class="bgt-proposal-foot"><div class="bgt-proposal-actions">
        <button class="bgt-btn-text" data-cmd="botgoalproposalcancel"${wrap.launching ? ' disabled' : ''}>暂不开始</button>
        <button class="bgt-btn-primary" data-cmd="botgoalproposalconfirm"${wrap.launching ? ' disabled' : ''}>确认开始跟踪</button></div></div>
    </section></div>`;
  }
  const phases = Array.isArray(p.phases) && p.phases.length
    ? p.phases
    : [{ id: 'p1', title: '阶段 1 · 核心推进', date_range: '' }];
  const ms = Array.isArray(p.milestones) ? p.milestones.filter(m => m.enabled !== false) : [];
  const scopeLabel = p.scope === 'org' ? `团队 · ${p.line_name || p.line}` : goalUiText('个人');
  const depsCount = ms.reduce((acc, m) => acc + (Array.isArray(m.deps) ? m.deps.length : 0), 0);
  const subBits = [
    p.due ? `截止 ${_bgtEsc(p.due)}` : '持续推进',
    `${phases.length} 个阶段`,
    `${ms.length} 项关联任务`,
    depsCount ? `含 ${depsCount} 条跨任务依赖` : '',
  ].filter(Boolean).join(' · ');

  const phaseHtml = phases.map(ph => {
    const pTasks = ms.filter(m => (m.phase_id || phases[0].id) === ph.id);
    const hasExt = pTasks.some(m => m.owner_type === 'external');
    return `<div class="bgt-mini-phase${hasExt ? ' is-warn' : ''}" id="bgt-mp-${_bgtEsc(ph.id)}" data-bgt-mp="${_bgtEsc(ph.id)}">
      <div class="bgt-mini-phase-row">
        <span class="bgt-mini-phase-name">${_bgtEsc(ph.title)}</span>
        <span class="bgt-mini-phase-cnt">${pTasks.length} 项</span>
      </div>
      <div class="bgt-mini-bar"><span data-bgt-width="0%"></span></div>
    </div>`;
  }).join('');

  const leafGroupsHtml = phases.map(ph => {
    const pTasks = ms.filter(m => (m.phase_id || phases[0].id) === ph.id);
    const items = pTasks.map(m => {
      const tone = m.owner_type === 'external' ? 'warn' : (m.owner_type === 'me' ? 'ok' : 'accent');
      const depHint = Array.isArray(m.deps) && m.deps.length ? `← 等 ${m.deps.length} 项` : '';
      return `<div class="bgt-mini-leaf${m.owner_type === 'external' ? ' is-warn' : ''}" id="bgt-mt-${_bgtEsc(m.id)}" data-bgt-mp-parent="${_bgtEsc(ph.id)}">
        <span class="bgt-mini-leaf-l">
          <span class="bgt-dot is-${tone}" aria-hidden="true"></span>
          <span class="bgt-mini-leaf-name">${_bgtEsc(m.title)}</span>
        </span>
        <span class="bgt-mini-leaf-r">
          ${depHint ? `<span class="bgt-mini-dep-hint">${_bgtEsc(depHint)}</span>` : ''}
          <span class="bgt-badge${m.owner_tone ? ` is-${_bgtEsc(m.owner_tone)}` : ''}">${_bgtEsc(m.owner_label || '本地 Agent')}</span>
        </span>
      </div>`;
    }).join('');
    return `<div class="bgt-mini-leaf-group">${items}</div>`;
  }).join('');

  return `<div class="bot-chat-msg is-sec bgt-proposal-wrap" data-bot-key="goal-proposal-card">
    <div class="bgt-proposal-meta"><span>Vixi</span><span>·</span><span>已整理为 2 层进度树方案（专项 → ${phases.length} 阶段 → ${ms.length} 项任务）</span></div>
    <div class="bgt-proposal-lead">${_bgtEsc(p.summary || '已按依赖顺序拆好结构。确认立项后汇报与预警全自动，外发催办与跨人委派均需你一键确认。')}</div>
    <div class="bgt-proposal-card">
      <div class="bgt-proposal-head">
        <div class="bgt-proposal-head-l">
          <div class="bgt-proposal-title">
            <span class="bgt-proposal-title-main"><span class="bgt-proposal-goal-ico" aria-hidden="true">${_BGT_ROW_GOAL_ICO_SVG}</span><span>${_bgtEsc(p.title)}</span></span>
            <span class="bgt-badge">${_bgtEsc(scopeLabel)}</span>
          </div>
          <div class="bgt-proposal-sub">${subBits}</div>
        </div>
        <span class="bgt-badge is-accent">待你确认立项</span>
      </div>
      <div class="bgt-mini-stage" id="bgtMiniTreeStage">
        <div class="bgt-mini-cols">
          <svg class="bgt-mini-svg" id="bgtMiniTreeSvg" aria-hidden="true"></svg>
          <div class="bgt-mini-root" id="bgt-mr-root">
            <div class="bgt-mini-root-top">
              <svg class="bgt-mini-ring" viewBox="0 0 36 36" aria-hidden="true">
                <circle cx="18" cy="18" r="14" fill="none" class="bgt-ring-track" stroke-width="3.2"/>
                <circle cx="18" cy="18" r="14" fill="none" class="bgt-ring-prog is-accent" stroke-width="3.2" stroke-dasharray="88" stroke-dashoffset="88" stroke-linecap="round" transform="rotate(-90 18 18)"/>
                <text x="18" y="21" text-anchor="middle" class="bgt-mini-ring-txt">0%</text>
              </svg>
              <div class="bgt-mini-root-info">
                <div class="bgt-mini-root-name">${_bgtEsc(p.title)}</div>
                <div class="bgt-mini-root-meta">0/${ms.length} · 待立项</div>
              </div>
            </div>
          </div>
          <div class="bgt-mini-phases">${phaseHtml}</div>
          <div class="bgt-mini-leaf-groups">${leafGroupsHtml}</div>
        </div>
      </div>
      <div class="bgt-proposal-foot">
        <span class="bgt-boundary-note">${goalUiText('自动')}：定期进度汇报与卡点预警 · 人工确认：立项、外发催办与跨人委派</span>
        <div class="bgt-proposal-actions">
          <button type="button" class="bgt-btn-text" data-cmd="botgoalproposalcancel"${wrap.launching ? ' disabled' : ''}>暂不立项</button>
          <button type="button" class="bgt-btn-primary" data-cmd="botgoalproposalconfirm"${wrap.launching ? ' disabled' : ''}>${wrap.launching ? '立项中…' : '确认立项并启动首批'}</button>
        </div>
      </div>
    </div>
  </div>`;
}

// ── Scene 1 Center Stage: 3-Column Goal Progress Tree ────────────────────────

function renderBotGoalCenterHtml() {
  const isNarrow = typeof _botIsNarrow === 'function' ? _botIsNarrow() : false;
  const g = _bgtGetGoal(botGoalsState.activeGoalId);
  const backBtnHtml = `<button type="button" class="bgt-head-back" data-cmd="botgoalback">${_BGT_BACK_SVG}<span>${goalUiText('返回')} Vixi</span></button>`;
  const mobileRightBtn = `<button type="button" class="bot-mob-rail-btn mobile-only" data-cmd="botmobrail" aria-label="展开推进与节点面板"><span>推进 / 节点</span></button>`;

  if (!g) {
    if (typeof _applyBotDesktopTitlebar === 'function') {
      _applyBotDesktopTitlebar({ title: '专项进度树图', customCrumbHtml: `${backBtnHtml}<span class="bot-crumb-sep" aria-hidden="true"></span><span class="bgt-head-title">专项进度树图</span>` });
    }
    return `<div class="bot-v4-main bgt-center-shell" data-bot-key="goal-center">
      ${isNarrow ? `<header class="bot-v4-topbar"><div class="bot-v4-top-left">${backBtnHtml}</div><div class="bot-v4-top-right">${mobileRightBtn}</div></header>` : ''}
      <div class="bgt-empty-stage">
        <p class="hint">${botGoalsState.loadingGoalId ? '正在加载专项进度树图…' : '请选择或发起一个专项'}</p>
        <button type="button" class="bgt-btn-primary" data-cmd="botgoalopencreate">+ 发起专项</button>
      </div>
    </div>`;
  }

  if (typeof VeecoCanvas !== 'undefined' && VeecoCanvas.viewing(g)) return VeecoCanvas.center(g);
  if (g.weekly) {
    if (typeof _applyBotDesktopTitlebar === 'function') _applyBotDesktopTitlebar({title: g.title, customCrumbHtml: backBtnHtml});
    return `<main class="bot-v4-main bgt-center-shell"><div class="bgt-weekly-page">${isNarrow ? backBtnHtml : ''}${renderWeeklyGoalHtml(g)}</div></main>`;
  }
  const groupBy = botGoalsState.groupBy === 'owner' ? 'owner' : 'phase';
  const nodes = Array.isArray(g.nodes) ? g.nodes : [];
  const branches = groupBy === 'owner' ? (g.owners || []) : (g.phases || []);
  const keyField = groupBy === 'owner' ? 'owner_group' : 'phase_id';
  const sc = g.status_counts || { done: 0, running: 0, blocked: 0, waiting: 0 };
  const riskSet = new Set(Array.isArray(g.risk_chain_ids) ? g.risk_chain_ids : []);
  const hasRiskChain = riskSet.size > 0;
  const highlightRisk = Boolean(botGoalsState.highlightRisk && hasRiskChain);

  const daysTxt = typeof g.days_left === 'number'
    ? (g.days_left >= 0 ? `剩 ${g.days_left} 天` : `逾期 ${Math.abs(g.days_left)} 天`)
    : '';
  const dateMeta = [g.date_range_text || '', daysTxt].filter(Boolean).join(' · ');

  const crumbHtml = `${backBtnHtml}
    <span class="bgt-head-title" title="${_bgtEsc(g.title)}">${_bgtEsc(g.title)}</span>
    <span class="bgt-badge">${_bgtEsc(g.scope_label || (g.scope === 'org' ? goalUiText('团队') : goalUiText('个人')))}</span>
    ${dateMeta ? `<span class="bgt-head-meta">${_bgtEsc(dateMeta)}</span>` : ''}`;

  const isPlanning = g.status === 'planning';
  const moreMenuHtml = botGoalsState.moreMenuOpen
    ? `<div class="bgt-more-popover" id="bgtMorePopover" role="menu">
        <button type="button" class="bgt-pop-item" data-cmd="botgoaltogglescope" data-key="${_bgtEsc(g.id)}">
          <span>切换为${g.scope === 'org' ? '个人专项' : '团队专项'}</span>
        </button>
        <button type="button" class="bgt-pop-item" data-cmd="botgoaladdnodeopen" data-key="${_bgtEsc(g.id)}">
          <span>+ 添加任务节点</span>
        </button>
        <div class="bgt-pop-sep"></div>
        ${isPlanning
          ? (nodes.length > 0 ? `<button type="button" class="bgt-pop-item" data-cmd="botgoalact" data-key="${_bgtEsc(g.id)}" data-act="finalize"><span>确认定稿并启动</span></button>` : '')
          : `${g.status === 'done'
            ? `<button type="button" class="bgt-pop-item" data-cmd="botgoalact" data-key="${_bgtEsc(g.id)}" data-act="reactivate"><span>恢复为推进中</span></button>`
            : (g.status === 'paused'
              ? `<button type="button" class="bgt-pop-item" data-cmd="botgoalact" data-key="${_bgtEsc(g.id)}" data-act="resume"><span>恢复推进</span></button>`
              : `<button type="button" class="bgt-pop-item" data-cmd="botgoalact" data-key="${_bgtEsc(g.id)}" data-act="pause"><span>暂停推进</span></button>`)}
          ${g.status !== 'done'
            ? `<button type="button" class="bgt-pop-item" data-cmd="botgoalact" data-key="${_bgtEsc(g.id)}" data-act="complete"><span>验收标记专项达成</span></button>`
            : ''}`}
        <button type="button" class="bgt-pop-item" data-cmd="botgoalact" data-key="${_bgtEsc(g.id)}" data-act="archive"><span>归档专项</span></button>
      </div>`
    : '';

  const topActionsHtml = `<div class="bgt-head-actions">
    ${GoalJourney.action('open',VeecoCanvas.lang('业务流程','Workflow'))}
    ${GoalChat.toggle(g)}
    ${GoalReporting.repeatButton(g)}
    <button type="button" class="bgt-btn-ghost" data-cmd="botgoalcanvas" data-act="view">${goalUiText('画布')}</button>
    <div class="bgt-seg" role="tablist" aria-label="树图分组维度">
      <button type="button" class="bgt-seg-btn${groupBy === 'phase' ? ' is-active' : ''}" data-cmd="botgoalgroupby" data-key="phase" aria-selected="${groupBy === 'phase'}">按阶段树</button>
      <button type="button" class="bgt-seg-btn${groupBy === 'owner' ? ' is-active' : ''}" data-cmd="botgoalgroupby" data-key="owner" aria-selected="${groupBy === 'owner'}">按执行方树</button>
    </div>
    <button type="button" class="bgt-btn-ghost${highlightRisk ? ' is-risk-on' : ''}" data-cmd="botgoaltogglerisk" aria-pressed="${highlightRisk}" title="${hasRiskChain ? '高亮阻塞传递依赖链路' : '当前无阻塞卡点链路'}">
      <span class="bgt-dot is-${hasRiskChain ? 'danger' : 'muted'}" aria-hidden="true"></span>
      <span>高亮依赖与卡点</span>
    </button>
    <div class="bgt-more-wrap">
      <button type="button" class="bgt-btn-ghost bgt-more-btn${botGoalsState.moreMenuOpen ? ' is-open' : ''}" data-cmd="botgoalmoretoggle" aria-haspopup="menu" aria-expanded="${botGoalsState.moreMenuOpen}" aria-label="专项设置" title="专项设置">${_BGT_MORE_SVG}</button>
      ${moreMenuHtml}
    </div>
  </div>`;

  if (typeof _applyBotDesktopTitlebar === 'function') {
    _applyBotDesktopTitlebar({ title: g.title, customCrumbHtml: crumbHtml, actions: topActionsHtml });
  }

  if (isPlanning && nodes.length === 0) {
    const isDrafting = Boolean(botGoalsState.draftingGoalId === g.id || botGoalsState.pmBusy);
    const mobCoplanBar = isNarrow
      ? `<header class="bot-v4-topbar bgt-mob-topbar">
          <div class="bot-v4-top-left">${backBtnHtml}<span class="bgt-head-title">${_bgtEsc(g.title)}</span></div>
          <div class="bot-v4-top-right">${mobileRightBtn}</div>
        </header>`
      : '';
    return `<div class="bot-v4-main bgt-center-shell" data-bot-key="goal-center:${_bgtEsc(g.id)}">
      ${mobCoplanBar}
      <div class="bgt-coplan-empty" data-bot-key="goal-coplan-empty:${_bgtEsc(g.id)}">
        <div class="bgt-coplan-card">
          <div class="bgt-coplan-head">
            <span class="bgt-badge is-accent">已立项 · 方案共创中</span>
            <span class="bgt-badge">${_bgtEsc(g.scope_label || (g.scope === 'org' ? goalUiText('团队') : goalUiText('个人')))}${g.due ? ` · 截止 ${_bgtEsc(g.due)}` : ''}</span>
          </div>
          <h3 class="bgt-coplan-title">${_bgtEsc(g.title)}</h3>
          ${g.brief ? `<div class="bgt-coplan-brief">${_bgtEsc(g.brief)}</div>` : ''}
          <div class="bgt-coplan-steps">
            <div>1. 和 Vixi 聊背景、预期标准、约束或协作分工，AI 会配合整理可执行计划；</div>
            <div>2. 计划生成后可随时点节点增删改，确认满意后再「确认定稿并启动」。</div>
          </div>
          <div class="bgt-coplan-acts">
            <button type="button" class="bgt-btn-primary${isDrafting ? ' is-loading' : ''}" data-cmd="botgoaldraftplan" data-key="${_bgtEsc(g.id)}"${isDrafting ? ' disabled' : ''}>${isDrafting ? '<span class="bgt-btn-spin" aria-hidden="true"></span><span>正在生成方案…</span>' : '先出一版方案草稿'}</button>
            <button type="button" class="bgt-btn-subtle" data-cmd="botgoaladdnodeopen" data-key="${_bgtEsc(g.id)}">+ 手动添加节点</button>
            ${isNarrow ? `<button type="button" class="bgt-btn-text" data-cmd="botmobrail">查看讨论</button>` : ''}
          </div>
        </div>
      </div>
      ${GoalChat.dock(g)}
    </div>`;
  }

  // Root node
  const pct = Math.max(0, Math.min(100, Number(g.pct || 0)));
  const circ = 2 * Math.PI * 19;
  const dashOffset = circ * (1 - pct / 100);
  const rootTone = _bgtGoalTone(g);
  const hasTime = typeof g.time_pct === 'number' && !Number.isNaN(g.time_pct);
  const timePct = hasTime ? Math.max(2, Math.min(98, Number(g.time_pct))) : 0;
  const showRootTick = _bgtShouldShowTimeTick(g, pct, hasTime, timePct);

  const rootVerifyHtml = isPlanning
    ? '<span class="bgt-badge is-accent">待定稿启动</span>'
    : (g.status === 'done'
      ? `<span class="bgt-badge is-ok">${goalUiText('已达成')}</span>`
      : `<button type="button" class="bgt-root-verify-btn${g.status === 'review' ? ' is-review' : ''}" data-cmd="botgoalact" data-key="${_bgtEsc(g.id)}" data-act="complete" title="验收并标记专项达成">${_BGT_CHECK_SVG}<span>验收达成</span></button>`);

  const rootHtml = `<div class="bgt-node-root${botGoalsState.rpTab === 'feed' ? ' is-selected' : ''}" id="bgt-node-${_bgtEsc(g.id)}" data-cmd="botgoalrootclick" data-key="${_bgtEsc(g.id)}">
    <div class="bgt-root-top">
      <div class="bgt-ring-wrap">
        <svg width="46" height="46" viewBox="0 0 46 46" aria-hidden="true">
          <circle cx="23" cy="23" r="19" fill="none" class="bgt-ring-track" stroke-width="3.6"/>
          <circle cx="23" cy="23" r="19" fill="none" class="bgt-ring-prog is-${rootTone}" stroke-width="3.6"
            stroke-linecap="round" transform="rotate(-90 23 23)"
            data-bgt-ring-circ="${circ.toFixed(1)}" data-bgt-ring-offset="${dashOffset.toFixed(1)}"/>
        </svg>
        <div class="bgt-ring-pct">${pct}%</div>
      </div>
      <div class="bgt-root-head-txt">
        <div class="bgt-root-kicker">专项根节点 · ${_bgtEsc(g.scope_label || goalUiText('个人'))}</div>
        <div class="bgt-root-title">${_bgtEsc(g.title)}</div>
      </div>
    </div>
    <div class="bgt-root-stats">
      <div class="bgt-root-stat-row">
        <span>${goalUiText('已完成')} <strong>${sc.done}/${nodes.length}</strong> 项任务</span>
        <span>${hasTime && g.status !== 'done' ? `时间已过 ${timePct}%` : (g.status === 'done' ? '已验收达成' : (g.schedule_id ? '已设置复盘' : ''))}</span>
      </div>
      <div class="bgt-time-bar">
        <div class="bgt-time-fill is-${rootTone}" data-bgt-width="${pct}%"></div>
        ${showRootTick ? `<div class="bgt-time-tick" data-bgt-left="${timePct}%" title="当前时间进度 ${timePct}%"></div>` : ''}
      </div>
      <div class="bgt-root-badges">
        ${sc.blocked > 0 ? `<span class="bgt-badge is-warn">${sc.blocked} 处外部卡点</span>` : (g.status === 'review' ? '<span class="bgt-badge is-accent">待终验</span>' : '')}
        ${daysTxt && g.status !== 'done' ? `<span class="bgt-badge">${_bgtEsc(daysTxt)}</span>` : ''}
        ${rootVerifyHtml}
      </div>
    </div>
  </div>`;

  // Branch column
  const branchHtml = `<div class="bgt-branch-col">${branches.map(b => {
    const colKey = `${g.id}:${b.id}`;
    const isCol = Boolean(botGoalsState.collapsedBranches[colKey]);
    const dim = highlightRisk && !riskSet.has(b.id) ? ' is-dimmed' : '';
    const toneCls = b.status === 'warn' ? ' is-warn' : (b.status === 'ok' ? ' is-ok' : '');
    const fillCls = b.status === 'warn' ? 'is-warn' : (b.status === 'ok' ? 'is-ok' : (b.status === 'accent' ? 'is-active' : 'is-muted'));
    return `<div class="bgt-node-branch${toneCls}${dim}${isCol ? ' is-collapsed' : ''}" id="bgt-branch-${_bgtEsc(b.id)}" data-cmd="botgoaltogglebranch" data-key="${_bgtEsc(b.id)}" aria-expanded="${!isCol}">
      <div class="bgt-branch-head">
        <span class="bgt-branch-title">${_bgtEsc(b.title)}</span>
        <span class="bgt-branch-toggle${isCol ? ' is-collapsed' : ''}" aria-hidden="true">${_BGT_CHEVRON_DOWN_SVG}</span>
      </div>
      <div class="bgt-branch-sub">
        <span>${_bgtEsc(b.summary || '')}</span>
        <span class="bgt-range" title="${_bgtEsc(b.date || '')}">${_bgtEsc(String(b.date || '').replace(/\b\d{4}-(\d{2})-(\d{2})\b/g, '$1/$2').replace(/\s*[~～]\s*/g, ' – '))}</span>
      </div>
      <div class="bgt-branch-prog-row">
        <div class="bgt-prog-track"><div class="bgt-prog-fill ${fillCls}" data-bgt-width="${Math.max(0, Math.min(100, Number(b.pct || 0)))}%"></div></div>
        <span class="bgt-prog-pct">${Number(b.pct || 0)}%</span>
      </div>
    </div>`;
  }).join('')}</div>`;

  // Leaf column
  const leafHtml = `<div class="bgt-leaf-col">${branches.map(b => {
    const colKey = `${g.id}:${b.id}`;
    const isCol = Boolean(botGoalsState.collapsedBranches[colKey]);
    const bTasks = nodes.filter(n => n[keyField] === b.id);
    const itemsHtml = bTasks.map(t => {
      const isSel = botGoalsState.selectedNodeId === t.id && botGoalsState.rpTab === 'node';
      const isRisk = highlightRisk && riskSet.has(t.id);
      const dim = highlightRisk && !riskSet.has(t.id) ? ' is-dimmed' : '';
      const isPendingVerify = Boolean(t.pending_verify && t.verify_matter_id);
      const dotCls = isPendingVerify ? 'is-accent' : (t.status === 'done' ? 'is-ok' : (t.status === 'running' ? 'is-accent' : (t.status === 'blocked' ? 'is-warn' : 'is-muted')));
      const fillCls = dotCls;
      const txtCls = t.status === 'blocked' ? 'is-warn' : (isPendingVerify ? 'is-accent' : (t.status === 'done' ? 'is-ok' : (t.status === 'running' ? 'is-accent' : '')));
      const checkBtnState = isPendingVerify ? 'is-verify' : (t.status === 'done' ? 'is-done' : (t.status === 'blocked' ? 'is-warn' : (t.status === 'running' ? 'is-running' : '')));
      const checkBtnTitle = isPendingVerify
        ? '点击直接验收通过并归档'
        : (t.status === 'done' ? '已完成（点击取消完成）' : '直接验收并标记该步骤完成');
      const progress=GoalReporting.progress(g,t);
      const statusTextShow = isPendingVerify ? goalUiText('待验收') : isPlanning ? (t.status_text||'') :
        [t.status==='running'?goalUiText('执行中'):t.status==='blocked'?goalUiText('需介入'):'',progress.text].filter(Boolean).join(' · ');
      const cls = [
        'bgt-node-task',
        (t.status === 'done' && !isPendingVerify) ? 'is-done' : '',
        t.status === 'blocked' ? 'is-blocked' : '',
        isSel ? 'is-selected' : '',
        isRisk && t.status !== 'blocked' ? 'is-risk-path' : '',
        dim,
      ].filter(Boolean).join(' ');
      return `<div class="${cls}" id="bgt-node-${_bgtEsc(t.id)}" data-cmd="botgoalselectnode" data-key="${_bgtEsc(t.id)}">
        <div class="bgt-task-row1">
          <div class="bgt-task-name-wrap">
            ${isPlanning
              ? '<span class="bgt-node-dot-static" aria-hidden="true"></span>'
              : `<button type="button" class="bgt-node-check-btn ${checkBtnState}" data-cmd="${isPendingVerify ? 'botgoalnodeverify' : 'botgoalnodetoggle'}" data-goal="${_bgtEsc(g.id)}" data-node="${_bgtEsc(t.id)}" data-matter="${_bgtEsc(t.verify_matter_id || '')}" data-rev="${_bgtEsc(t.verify_matter_revision || '')}" data-next="${t.status === 'done' ? 'pending' : 'done'}" title="${_bgtEsc(checkBtnTitle)}" aria-label="${_bgtEsc(checkBtnTitle)}">${_BGT_CHECK_SVG}</button>`}
            <span class="bgt-task-name">${_bgtEsc(t.title)}</span>
          </div>
          ${isPlanning ? `<button type="button" class="gc-tree-edit" data-cmd="botgoaleditnodeopen" data-node="${_bgtEsc(t.id)}" data-goal="${_bgtEsc(g.id)}">${goalUiText('编辑')}</button>` : ''}
          ${t.due ? `<span class="bgt-task-due">${_bgtEsc(t.due)}</span>` : ''}
        </div>
        <div class="bgt-task-row2">
          <div class="bgt-task-prog-inline">
            <div class="bgt-prog-track is-leaf"><div class="bgt-prog-fill ${fillCls}" data-bgt-width="${progress.pct}%"></div></div>
            <span class="bgt-task-status-txt ${txtCls}">${_bgtEsc(statusTextShow)}</span>
          </div>
          <span class="bgt-badge${t.owner_tone ? ` is-${_bgtEsc(t.owner_tone)}` : ''}">${_bgtEsc(t.owner_label || '本地 Agent')}</span>
        </div>
      </div>`;
    }).join('');
    return `<div class="bgt-leaf-group${isCol ? ' is-collapsed' : ''}" data-group="${_bgtEsc(b.id)}">${itemsHtml}</div>`;
  }).join('')}</div>`;

  const zoomPct = Math.round((botGoalsState.zoom || 1) * 100);
  const mobileTopbarHtml = isNarrow
    ? `<header class="bot-v4-topbar bgt-mob-topbar">
        <div class="bot-v4-top-left">${backBtnHtml}<span class="bgt-head-title">${_bgtEsc(g.title)}</span></div>
        <div class="bot-v4-top-right">${mobileRightBtn}</div>
      </header>
      <div class="bgt-mob-controls">${topActionsHtml}</div>`
    : '';

  const isFinalizing = botGoalsState.finalizingGoalId === g.id;
  const planBannerHtml = isPlanning
    ? `<div class="bgt-plan-banner" data-bot-key="goal-plan-banner:${_bgtEsc(g.id)}">
        <div class="bgt-plan-banner-l">
          <span class="bgt-dot is-accent" aria-hidden="true"></span>
          <span class="bgt-plan-banner-title">方案草稿 · ${branches.length} 阶段 / ${nodes.length} 项节点</span>
          <span class="bgt-plan-banner-hint">点节点可编辑增删，或在右侧继续让 Vixi 调整</span>
        </div>
        <div class="bgt-plan-banner-r">
          <button type="button" class="bgt-btn-subtle" data-cmd="botgoaladdnodeopen" data-key="${_bgtEsc(g.id)}">+ 添加节点</button>
          <button type="button" class="bgt-btn-primary${isFinalizing ? ' is-loading' : ''}" data-cmd="botgoalact" data-key="${_bgtEsc(g.id)}" data-act="finalize"${isFinalizing ? ' disabled' : ''}>${isFinalizing ? '<span class="bgt-btn-spin" aria-hidden="true"></span><span>定稿启动中…</span>' : '确认定稿并启动'}</button>
        </div>
      </div>`
    : '';

  return `<div class="bot-v4-main bgt-center-shell" data-bot-key="goal-center:${_bgtEsc(g.id)}">
    ${mobileTopbarHtml}
    ${planBannerHtml}
    <div class="bgt-toolbar">
      <div class="bgt-toolbar-left">
        <span class="bgt-badge is-ok">${goalUiText('已完成')} ${sc.done}</span>
        <span class="bgt-badge is-accent">${goalUiText('推进中')} ${sc.running}</span>
        ${sc.blocked > 0 ? `<span class="bgt-badge is-warn">外部卡点 ${sc.blocked}</span>` : ''}
        <span class="bgt-badge">待前置解锁 ${sc.waiting}</span>
      </div>
      <div class="bgt-toolbar-right">
        <span class="bgt-legend-item">
          <svg width="20" height="8" aria-hidden="true"><line x1="0" y1="4" x2="20" y2="4" class="bgt-leg-solid" stroke-width="1.6"/></svg>
          拆解层级
        </span>
        <span class="bgt-legend-item">
          <svg width="22" height="8" aria-hidden="true"><line x1="0" y1="4" x2="18" y2="4" class="bgt-leg-risk" stroke-width="1.5" stroke-dasharray="3 2.5"/><path d="M16 1.5 L20.5 4 L16 6.5" fill="none" class="bgt-leg-risk" stroke-width="1.3"/></svg>
          卡点传递依赖
        </span>
        <span class="bgt-legend-hint">点击阶段可折叠 · 点击任务查看节点详情</span>
      </div>
    </div>

    <div class="bgt-viewport" id="bgtTreeViewport" data-bgt-goal="${_bgtEsc(g.id)}">
      <div class="bgt-board" id="bgtTreeBoard" data-bgt-zoom="${botGoalsState.zoom || 1}">
        <svg class="bgt-svg" id="bgtTreeSvg" aria-hidden="true"></svg>
        <div class="bgt-cols" id="bgtTreeCols">
          ${rootHtml}
          ${branchHtml}
          ${leafHtml}
        </div>
      </div>
    </div>

    <div class="bgt-footer-bar">
      <div class="bgt-footer-left">
        <span>专项进度树图 · 点击任意任务节点在右侧查看详情，平时保持极简 Vixi 推进流</span>
        <button type="button" class="bgt-footer-add-btn" data-cmd="botgoaladdnodeopen" data-key="${_bgtEsc(g.id)}">+ 添加节点</button>
      </div>
      <div class="bgt-zoom-ctrl">
        <button type="button" class="bgt-zoom-btn" data-cmd="botgoalzoom" data-key="out" aria-label="缩小" title="缩小">${_BGT_MINUS_SVG}</button>
        <button type="button" class="bgt-zoom-pct" data-cmd="botgoalzoom" data-key="reset" title="重置缩放">缩放 ${zoomPct}%</button>
        <button type="button" class="bgt-zoom-btn" data-cmd="botgoalzoom" data-key="in" aria-label="放大" title="放大">${_BGT_PLUS_SVG}</button>
      </div>
    </div>
    ${GoalChat.dock(g)}
  </div>`;
}

// ── Scene 1 Right Panel (Mode B): Serene, Single-Focus v4 PM Stream / Node ───

// Shared read-only prose. Keep chat surfaces and approval actions outside task content.
function _bgtProse(text) {
  const raw = String(text || '');
  if (!raw.trim()) return '';
  const prose = typeof renderA2uiProseHtml === 'function'
    ? renderA2uiProseHtml(raw, 'brief', {stripProtocol: true, suppressDiff: false})
    : _bgtEsc(raw);
  return prose ? `<div class="a2ui-prose-seg reading bgt-rich">${prose}</div>` : '';
}

function _bgtDeliveryPreview(g, node) {
  const excerpt = String(node.excerpt || '');
  if (!excerpt) return '';
  // The node projection caps excerpts at 240 characters. Only extend from the
  // matching delivery, never from another attempt or a different node.
  if (Array.from(excerpt).length !== 240) return _bgtProse(excerpt);
  const delivery = node.task_id && g.tasks?.find(t => t.id === node.task_id)?.delivery_excerpt;
  const matches = delivery && delivery.startsWith(excerpt);
  let text = matches ? delivery : excerpt;
  // The detail API caps deliveries at 500 characters. Mark a bounded preview
  // and avoid showing half a pipe-delimited row as the final figures.
  if (!matches || Array.from(text).length === 500) {
    const lastBreak = text.lastIndexOf('\n');
    const tail = text.slice(lastBreak + 1).trim();
    if (lastBreak > 0 && tail.startsWith('|') && !tail.endsWith('|')) text = text.slice(0, lastBreak);
    text += '\n\n…';
  }
  return _bgtProse(text);
}

function _bgtDiscussionBody(entry) {
  const cards = typeof renderA2uiSurface === 'function' && Array.isArray(entry.surfaces)
    ? entry.surfaces.filter(b => b?.type === 'a2ui' && ['veeco.callout', 'veeco.metric_grid'].includes(b.component))
      .slice(0, 3).map(b => renderA2uiSurface(b)).join('') : '';
  return _bgtProse(entry.body) + cards;
}

function _bgtLiveSummary(g) {
  if (!g || typeof renderA2uiSurface !== 'function') return '';
  const en = globalThis.ApliotI18n?.getLocale() === 'en';
  const tasks = g.nodes || [];
  const planning = g.status === 'planning';
  const stats = planning ? [
    {label: en?'Stages':'阶段', value:(g.phases||[]).length},
    {label:en?'Tasks':'任务',value:tasks.length},
    {label:en?'Criteria':'验收标准',value:(g.criteria||[]).length},
  ] : [
    {label:en?'Delivered':'已交付',value:tasks.filter(t=>t.status==='done').length+'/'+tasks.length},
    {label:en?'Running':'执行中',value:tasks.filter(t=>['running','remote','publishing'].includes(t.execution?.status)).length},
    {label:en?'Blocked':'受阻',value:tasks.filter(t=>t.status==='blocked').length},
  ];
  return renderA2uiSurface({type:'a2ui',component:'veeco.metric_grid',props:{items:stats}});
}

function _bgtComposer(g, chips) {
  if (!g?.id || !g.line) return '';
  const form = renderStandardAgentComposerHtml({
    isBot: true, variant: 'pill', composerMode: 'goal', goalId: g.id,
    targetLine: g.line, draftScope: 'bot:goal:' + g.id, botExecKey: 'goal:' + g.id,
    sending: botGoalsState.pmBusy, aboveFocusChipHtml: chips,
    inputPlaceholder: VeecoCanvas.state(g).quote
      ?VeecoCanvas.lang('想怎样调整这一步？','What should change here?')
      :g.canvas&&g.status==='planning'&&g.nodes?.length
        ?VeecoCanvas.lang('想调整哪一步，或补充要求和限制？','Tell Vixi what to change, or add requirements and limits…')
        :VeecoCanvas.lang('和 Vixi 讨论，或发流程图生成草稿…','Discuss with Vixi or send a workflow image…'),
  });
  return `<div class="bgt-rp-composer bot-v4-composer-dock" data-bot-key="goal-chat:${_bgtEsc(g.id)}"><div class="composer-inner">${form}</div></div>`;
}

function renderBotGoalRightPanelHtml() {
  const g = _bgtGetGoal(botGoalsState.activeGoalId);
  const scopedOwnerBotId = _bgtResolveScopedFilterOwnerBotId();
  const allGoals = _bgtActiveGoals('', scopedOwnerBotId);
  const isNarrow = typeof _botIsNarrow === 'function' ? _botIsNarrow() : false;
  const panelOpen = typeof _isBotRightPanelOpen === 'function' ? _isBotRightPanelOpen() : true;
  const railCls = [
    'bot-v4-rail',
    'is-right-panel',
    'bgt-pm-panel',
    (!isNarrow && !panelOpen) ? 'is-collapsed' : '',
    (typeof botState !== 'undefined' && botState.mobileRailOpen) ? 'is-mobile-open' : '',
  ].filter(Boolean).join(' ');

  if (g?.weekly) return `<aside id="botTaskPanel" class="${railCls}" aria-label="专项目录">
    ${renderBotGoalCreateHtml(getBotGoalsSummary(g.line, scopedOwnerBotId).count)}
    <div id="botTaskList" class="bot-v4-list-scroll">${renderBotGoalDirectoryHtml(g.line, scopedOwnerBotId)}</div>
  </aside>`;

  const allApprovals = Array.isArray(g?.pending_approvals) ? g.pending_approvals : [];
  const pendingApprovals = allApprovals.filter(a => a.status === 'pending');
  const pendingCount = pendingApprovals.length;
  const outSum = (g && typeof g.outcome_summary === 'object' && g.outcome_summary) ? g.outcome_summary : null;
  const critList = Array.isArray(g?.criteria) ? g.criteria : [];
  const critTotal = Number(outSum?.total ?? critList.length ?? 0);
  const critPassed = Number(outSum?.passed ?? 0);
  const critFailed = Number(outSum?.failed ?? 0);
  const rpTab = ['feed', 'criteria', 'node'].includes(botGoalsState.rpTab) ? botGoalsState.rpTab : 'feed';

  // Goal Switcher Popover
  const popoverHtml = botGoalsState.switcherOpen
    ? `<div class="bgt-goal-popover is-open" id="bgtGoalPopover" role="listbox">
        ${allGoals.map(it => {
          const tTone = _bgtGoalTone(it);
          const isCur = g && it.id === g.id;
          return `<button type="button" class="bgt-pop-item${isCur ? ' is-active' : ''}" role="option" aria-selected="${Boolean(isCur)}" data-cmd="botgoalopen" data-key="${_bgtEsc(it.id)}">
            <span class="bgt-pop-item-l"><span class="bgt-dot is-${tTone}" aria-hidden="true"></span><span class="bgt-pop-item-title">${_bgtEsc(it.title)}</span></span>
            <span class="bgt-pop-item-r"><span class="bgt-pop-item-pct">${Number(it.pct || 0)}%</span>${isCur ? `<span class="bgt-pop-item-chk" aria-hidden="true">${_BGT_CHECK_SVG}</span>` : ''}</span>
          </button>`;
        }).join('')}
        <div class="bgt-pop-sep"></div>
        <button type="button" class="bgt-pop-item is-muted" data-cmd="botgoalalldir">
          <span>查看全部专项目录</span>
          <span class="bgt-pop-item-arr" aria-hidden="true">${_BGT_CHEVRON_SVG}</span>
        </button>
      </div>`
    : '';

  const headHtml = `<div class="bgt-rp-head">
    <div class="bgt-rp-tabs" role="tablist">
      <button type="button" class="bgt-rp-tab${rpTab === 'feed' ? ' is-active' : ''}" data-cmd="botgoalrptab" data-key="feed" aria-selected="${rpTab === 'feed'}">
        <span>推进</span>
        ${pendingCount > 0 ? `<span class="bgt-rp-tab-count">${pendingCount}</span>` : ''}
      </button>
      <button type="button" class="bgt-rp-tab${rpTab === 'criteria' ? ' is-active' : ''}" data-cmd="botgoalrptab" data-key="criteria" aria-selected="${rpTab === 'criteria'}">
        <span>验收</span>
        ${critTotal > 0 ? (critFailed > 0 ? `<span class="bgt-rp-tab-count is-danger">!${critFailed}</span>` : `<span class="bgt-rp-tab-meta${critPassed >= critTotal ? ' is-ok' : ''}">${critPassed}/${critTotal}</span>`) : ''}
      </button>
      <button type="button" class="bgt-rp-tab${rpTab === 'node' ? ' is-active' : ''}" data-cmd="botgoalrptab" data-key="node" aria-selected="${rpTab === 'node'}">
        <span>节点</span>
      </button>
    </div>
    <div class="bgt-rp-head-r">
      <button type="button" class="bgt-switch-trigger${botGoalsState.switcherOpen ? ' is-open' : ''}" data-cmd="botgoalswitchertoggle" aria-haspopup="listbox" aria-expanded="${botGoalsState.switcherOpen}">
        <span>切换专项</span>
        <span class="bgt-switch-caret" aria-hidden="true">${_BGT_CHEVRON_DOWN_SVG}</span>
      </button>
      <button type="button" class="bot-icon-btn mobile-only" data-cmd="botmobrailclose" aria-label="收起面板">
        <svg class="icon icon-sm" viewBox="0 0 24 24" aria-hidden="true"><path d="M18 6 6 18"/><path d="m6 6 12 12"/></svg>
      </button>
    </div>
    ${popoverHtml}
  </div>`;

  // TAB 1: Borderless Vixi Stream (AT MOST 1 bordered approval card expanded!)
  let bodyHtml = '', approvalHtml = '';
  if (rpTab === 'feed') {
    let reviewCardHtml = '';
    if (g && g.status === 'review') {
      const outcomeLine = critTotal > 0
        ? (critFailed > 0
          ? `验收标准 ${critPassed}/${critTotal} 通过，尚有 ${critFailed} 项未达标，请先核查。`
          : (Number(outSum?.need_human || 0) > 0
            ? `自动验收通过 ${critPassed}/${critTotal}，余 ${Number(outSum.need_human)} 项待你核验确认。`
            : `全部 ${critTotal} 项验收标准已实证通过，可直接验收达成。`))
        : '所有里程碑已完成，可直接在此验收达成，无需逐条进入任务详情。';
      reviewCardHtml = `<div class="bgt-v4-approval is-review-card" data-bot-key="goal-review-card:${_bgtEsc(g.id)}">
        <div class="bgt-app-top">
          <span class="bgt-app-title">
            <span class="bgt-dot is-accent" aria-hidden="true"></span>
            <span>待终验 · 确认专项达成</span>
          </span>
          <span class="bgt-app-time">${critTotal > 0 ? `${critPassed}/${critTotal}` : `${Number(g.pct || 0)}%`}</span>
        </div>
        <div class="bgt-app-desc">${_bgtEsc(outcomeLine)}</div>
        <div class="bgt-app-foot">
          ${critTotal > 0 ? '<button type="button" class="bgt-btn-text" data-cmd="botgoalrptab" data-key="criteria">查看验收清单</button>' : ''}
          ${g.final_review_task_id ? `<button type="button" class="bgt-btn-text" data-cmd="botopentaskdetail" data-key="${_bgtEsc(g.final_review_task_id)}" data-kind="task">查看终验报告</button>` : ''}
          <button type="button" class="bgt-btn-primary" data-cmd="botgoalact" data-key="${_bgtEsc(g.id)}" data-act="complete">验收达成</button>
        </div>
      </div><div class="bgt-v4-divider"></div>`;
    }
    if (pendingApprovals.length > 0) {
      const shownList = botGoalsState.approvalsExpanded ? pendingApprovals : pendingApprovals.slice(0, 1);
      const hiddenCnt = pendingApprovals.length - shownList.length;
      approvalHtml = shownList.map(ap => {
        const primaryLabel = ap.kind === 'verify_delegation'
          ? '验收通过并解锁'
          : (ap.kind === 'review_rework'
            ? '重开复核'
            : (ap.kind === 'replan_decision'
              ? '确认补课重跑'
              : (ap.kind === 'delegate' ? '确认委派' : '发送飞书提醒')));
        const secondaryLabel = ap.kind === 'verify_delegation'
          ? '退回修改'
          : (ap.kind === 'review_rework'
            ? '保留结论'
            : (ap.kind === 'replan_decision' ? '暂不补课' : '我自己聊'));
        const secondaryOp = (ap.kind === 'replan_decision' || ap.kind === 'review_rework') ? 'dismiss' : 'manual';
        return `<div class="bgt-v4-approval" data-bot-key="goal-ap:${_bgtEsc(ap.id)}">
          <div class="bgt-app-top">
            <span class="bgt-app-title">
              <span class="bgt-dot is-warn" aria-hidden="true"></span>
              <span>${_bgtEsc(ap.title)}</span>
            </span>
            ${ap.wait_text ? `<span class="bgt-app-time">${_bgtEsc(ap.wait_text)}</span>` : ''}
          </div>
          ${ap.desc ? `<div class="bgt-app-desc">${_bgtEsc(ap.desc)}</div>` : ''}
          ${ap.preview_text ? `<div class="bgt-app-quote">“${_bgtEsc(ap.preview_text)}”</div>` : ''}
          <div class="bgt-app-foot">
            <button type="button" class="bgt-btn-text" data-cmd="botgoalapproval" data-goal="${_bgtEsc(g.id)}" data-ap="${_bgtEsc(ap.id)}" data-op="${secondaryOp}">${secondaryLabel}</button>
            <button type="button" class="bgt-btn-primary" data-cmd="botgoalapproval" data-goal="${_bgtEsc(g.id)}" data-ap="${_bgtEsc(ap.id)}" data-op="confirm">${primaryLabel}</button>
          </div>
        </div>`;
      }).join('');
      if (hiddenCnt > 0) {
        approvalHtml += `<button type="button" class="bgt-more-approvals" data-cmd="botgoalexpandapprovals">另有 ${hiddenCnt} 项待确认 ›</button>`;
      }
      approvalHtml += '<div class="bgt-v4-divider"></div>';
    }

    const isPlanningPanel = g?.status === 'planning';
    const riskAlerts = (!isPlanningPanel && Array.isArray(g?.risk_alerts)) ? g.risk_alerts : [];
    const riskStripHtml = riskAlerts.length > 0
      ? `<div class="bgt-risk-strip" data-bot-key="goal-risk-strip:${_bgtEsc(g.id)}">
          <div class="bgt-risk-head"><span>Vixi 进度与风险提醒</span><span>${riskAlerts.length} 项</span></div>
          ${riskAlerts.slice(0, 3).map(al => {
            const dotTone = al.level === 'high' ? 'warn' : 'accent';
            const actBtn = al.node_id
              ? `<button type="button" class="bgt-risk-act" data-cmd="botgoalriskjump" data-node="${_bgtEsc(al.node_id)}">查看节点</button>`
              : (al.action_hint === 'criteria_tab'
                ? `<button type="button" class="bgt-risk-act" data-cmd="botgoalriskjump" data-tab="criteria">去核验</button>`
                : `<button type="button" class="bgt-risk-act" data-cmd="botgoalriskjump" data-ask="1">问对策</button>`);
            return `<div class="bgt-risk-row">
              <span class="bgt-risk-row-l"><span class="bgt-dot is-${dotTone}" aria-hidden="true"></span><span>${_bgtEsc(al.message)}</span></span>
              ${actBtn}
            </div>`;
          }).join('')}
        </div>`
      : '';

    const briefingHtml = _bgtLiveSummary(g);
    const nextHint = g?.next_hint || '';
    const pmFeed = Array.isArray(g?.pm_feed) ? g.pm_feed : [];
    const feedItemsHtml = pmFeed.map(entry => {
      if (entry.role === 'user') {
        return `<div class="bgt-v4-user-msg" data-bot-key="pm:${_bgtEsc(entry.id)}">${_renderBotMsgAttachmentsHtml(entry)}${entry.attachments?.length && entry.image_only ? '' : GoalChat.userBody(entry.body,entry.answers)}</div>`;
      }
      const kindLabel = entry.kind === 'briefing'
        ? 'Vixi 自动简报'
        : (entry.kind === 'alert' ? 'Vixi 风险提醒' : (entry.kind === 'action' ? 'Vixi 推进记录' : 'Vixi'));
      return `<div class="bgt-v4-entry" data-bot-key="pm:${_bgtEsc(entry.id)}">
        <div class="bgt-v4-entry-meta"><span>${_bgtEsc(entry.time_label || '刚刚')}</span><span>·</span><span>${kindLabel}</span></div>
        <div class="bgt-v4-entry-body">${_bgtDiscussionBody(entry)}</div>
      </div>`;
    }).join('');

    const showPendingTurn = g && GoalChat.busy(g);
    const pendingUserHtml = (showPendingTurn && (botGoalsState.pmPendingUserText || botGoalsState.pmPendingAttachments?.length))
      ? `<div class="bgt-v4-user-msg" data-bot-key="pm:pending-user">${_renderBotMsgAttachmentsHtml({attachments:botGoalsState.pmPendingAttachments})}${GoalChat.userBody(botGoalsState.pmPendingUserText,botGoalsState.pmPendingAnswers)}</div>`
      : '';
    const thinkingHtml = showPendingTurn ? GoalChat.working(g) : '';

    bodyHtml = `<div class="bgt-rp-stream" id="bgtRpFeedView">
      ${g?.canvas ? "" : reviewCardHtml}
      ${approvalHtml}
      ${g?.canvas ? "" : riskStripHtml}
      <div class="bgt-v4-entry bgt-live-summary">
        <div class="bgt-v4-entry-meta"><span>实时</span><span>·</span><span>Vixi 自动简报</span></div>
        <div class="bgt-v4-entry-body">${briefingHtml}</div>
      </div>
      ${nextHint && g?.status !== 'planning' && !g?.canvas ? `<div class="bgt-v4-next-hint">${_bgtEsc(nextHint)}</div>` : ''}
      ${g ? renderGoalSchedulesSectionHtml(g) : ''}
      ${feedItemsHtml}
      ${pendingUserHtml}
      ${thinkingHtml}
    </div>`;
  } else if (rpTab === 'criteria') {
    // TAB 2: Outcome Engineering Checklist (Real Evidence + Anti-Proxy + Surgical Single-Criterion Actions)
    const kindLabels = { diff: '源码改动', command: '命令验证', artifact: '产物核验', rubric: '语义复核', human: '人工拍板' };
    const stMeta = {
      passed: { lbl: '已实证', cls: 'is-ok', icon: '✓' },
      failed: { lbl: '未达标', cls: 'is-warn', icon: '✕' },
      need_human: { lbl: '待核验', cls: 'is-accent', icon: '!' },
      pending: { lbl: '待评估', cls: 'is-muted', icon: '○' },
    };
    const verdictMap = {
      passed: { lbl: '全部实证达标', cls: 'is-ok' },
      failed: { lbl: '存在未达标项', cls: 'is-warn' },
      need_human: { lbl: '待人工核验', cls: 'is-accent' },
      partial: { lbl: '部分达标', cls: 'is-accent' },
      pending: { lbl: '尚未评估', cls: 'is-muted' },
    };
    const vInfo = verdictMap[outSum?.verdict || 'pending'] || verdictMap.pending;
    const warnings = Array.isArray(outSum?.anti_proxy_warnings) ? outSum.anti_proxy_warnings : [];
    const replanHist = Array.isArray(g?.replan_history) ? g.replan_history : [];
    const evalBusy = Boolean(botGoalsState.evaluatingGoalId && botGoalsState.evaluatingGoalId === g?.id);
    const critRowsHtml = critList.length
      ? critList.map(c => {
          const st = stMeta[c.status] || stMeta.pending;
          const kLbl = kindLabels[c.kind] || goalUiText('验收标准');
          const canEdit = g && !['planning', 'done', 'archived'].includes(g.status);
          const refs = Array.isArray(c.evidence_refs) ? c.evidence_refs : [];
          return `<div class="bgt-crit-item ${st.cls}" data-bot-key="goal-crit:${_bgtEsc(c.id)}">
            <div class="bgt-crit-top">
              <span class="bgt-crit-mark ${st.cls}" aria-hidden="true">${st.icon}</span>
              <span class="bgt-crit-text">${_bgtEsc(c.text)}</span>
            </div>
            <div class="bgt-crit-meta">
              <span class="bgt-crit-chip">${_bgtEsc(kLbl)}</span>
              <span class="bgt-crit-state ${st.cls}">${_bgtEsc(st.lbl)}${c.verified_by === 'human' ? ' · 人工' : ''}</span>
              ${c.verifier ? `<code class="bgt-crit-verifier">${_bgtEsc(c.verifier)}</code>` : ''}
            </div>
            ${c.evidence ? `<div class="bgt-crit-ev">${_bgtEsc(c.evidence)}</div>` : ''}
            ${refs.length ? `<div class="bgt-crit-refs">${refs.map(r => `<span class="bgt-crit-ref">${_bgtEsc(r.label)}</span>`).join('')}</div>` : ''}
            ${c.status === 'failed' && c.anti_proxy ? `<div class="bgt-crit-guard">防假完成：${_bgtEsc(c.anti_proxy)}</div>` : ''}
            ${canEdit ? `<div class="bgt-crit-acts">
              ${c.status !== 'passed' ? `<button type="button" class="bgt-btn-text" data-cmd="botgoalcritpass" data-goal="${_bgtEsc(g.id)}" data-cid="${_bgtEsc(c.id)}">确认达标</button>` : ''}
              <button type="button" class="bgt-btn-text is-warn" data-cmd="botgoalcritreject" data-goal="${_bgtEsc(g.id)}" data-cid="${_bgtEsc(c.id)}">打回补课</button>
            </div>` : ''}
          </div>`;
        }).join('')
      : '<p class="hint">当前专项暂无结构化验收标准。</p>';

    const replanHtml = replanHist.length
      ? `<div class="bgt-replan-sec">
          <div class="bgt-replan-head">自动补课轨迹（${Number(outSum?.replan_rounds_used || 0)}/${Number(outSum?.max_replan_rounds || 2)} 轮）</div>
          ${replanHist.slice().reverse().map(rh => `<div class="bgt-replan-row">
            <span class="bgt-replan-round">#${Number(rh.round || 1)}</span>
            <span class="bgt-replan-body">${_bgtEsc(rh.reason || '针对未达标项补课')}</span>
            ${rh.task_id ? `<button type="button" class="bgt-btn-text" data-cmd="botopentaskdetail" data-key="${_bgtEsc(rh.task_id)}" data-kind="task">看任务</button>` : ''}
          </div>`).join('')}
        </div>`
      : '';

    bodyHtml = `<div class="bgt-rp-stream bgt-crit-view" id="bgtRpCriteriaView">
      <div class="bgt-crit-head">
        <div class="bgt-crit-head-l">
          <span class="bgt-crit-verdict ${vInfo.cls}">${_bgtEsc(vInfo.lbl)}</span>
          <span class="bgt-crit-ratio">${critPassed}/${critTotal}</span>
        </div>
        ${g && g.status !== 'planning' ? `<button type="button" class="bgt-btn-subtle" data-cmd="botgoaleval" data-key="${_bgtEsc(g.id)}"${evalBusy ? ' disabled' : ''}>${evalBusy ? '评估中…' : '重新评估'}</button>` : '<span class="bgt-crit-ratio">定稿后可自动评估</span>'}
      </div>
      ${warnings.length ? `<div class="bgt-crit-warn-box">${warnings.map(w => `<div>${_bgtEsc(w)}</div>`).join('')}</div>` : ''}
      <div class="bgt-crit-list">${critRowsHtml}</div>
      ${replanHtml}
    </div>`;
  } else {
    // TAB 2: Clean Typographic Node Inspector (Zero card-stacking!)
    const nodes = Array.isArray(g?.nodes) ? g.nodes : [];
    const node = nodes.find(n => n.id === botGoalsState.selectedNodeId) || nodes[0] || null;
    if (!node) {
      bodyHtml = `<div class="bgt-rp-inspector" id="bgtRpNodeView"><p class="hint">点击左侧树图中的任意任务节点查看属性</p></div>`;
    } else {
      const phase = (g.phases || []).find(p => p.id === node.phase_id);
      const fillCls = node.status === 'done' ? 'is-ok' : (node.status === 'running' ? 'is-accent' : (node.status === 'blocked' ? 'is-warn' : 'is-muted'));
      const txtCls = node.status === 'blocked' ? 'is-warn' : (node.status === 'done' ? 'is-ok' : (node.status === 'running' ? 'is-accent' : ''));
      const nodeAp = pendingApprovals.find(a => a.node_id === node.id) || null;
      const canOpenTask = Boolean(node.task_id);
      const teamCtx = _bgtTeamContextForLine(g.line);
      const delegId = String(node.delegation_id || '');
      const delegStatus = String(node.delegation_status || '');
      const delegStatusTxt = _bgtDelegationStatusLabel(delegStatus);
      const canVerifyDeleg = Boolean(delegId && delegStatus === 'waiting_review');
      const canVerifyMatter = Boolean(node.pending_verify && node.verify_matter_id);
      const canNudgeDeleg = Boolean(delegId && !['completed', 'canceled', 'waiting_review'].includes(delegStatus));
      const inputsReady = (node.deps||[]).every(id=>g.nodes.some(n=>n.id===id && n.status==='done'));
      const canDelegateNow = Boolean(
        inputsReady && !canOpenTask && !delegId && node.owner_type === 'external' && node.status !== 'done' && teamCtx.bound
      );
      const canMarkDone = node.status !== 'done';
      const progress=GoalReporting.progress(g,node);
      const canUndoDone = node.status === 'done' && !canVerifyMatter && g.status !== 'archived';
      const canLaunchLocal = inputsReady && !canOpenTask && node.owner_type === 'agent' && node.status === 'waiting';

      bodyHtml = `<div class="bgt-rp-inspector" id="bgtRpNodeView">
        <div>
          <div class="bgt-ins-eyebrow">${_bgtEsc(phase?.title || '关联任务')}</div>
          <div class="bgt-ins-title">${_bgtEsc(node.title)}</div>
          <div class="bgt-ins-prog">
            <div class="bgt-prog-track"><div class="bgt-prog-fill ${fillCls}" data-bgt-width="${progress.pct}%"></div></div>
            <span class="bgt-ins-prog-txt ${txtCls}">${_bgtEsc(g.status==='planning'?node.status_text:progress.text)}</span>
          </div>
          ${GoalReporting.detail(g,node,progress)}
        </div>

        <div class="bgt-ins-props">
          <div class="bgt-ins-prop-row">
            <span class="bgt-ins-prop-k">执行方</span>
            <span class="bgt-ins-prop-v">${_bgtEsc(node.owner_label || '本地 Agent')}</span>
          </div>
          ${(node.owner_type === 'external' || delegId) ? `<div class="bgt-ins-prop-row">
            <span class="bgt-ins-prop-k">团队委派</span>
            <span class="bgt-ins-prop-v${delegStatus === 'waiting_review' || delegStatus === 'rejected' ? ' is-warn' : ''}">${_bgtEsc(delegStatusTxt || (teamCtx.bound ? '待发起委派' : '当前线未绑定团队共享线'))}</span>
          </div>` : ''}
          <div class="bgt-ins-prop-row">
            <span class="bgt-ins-prop-k">截止时间</span>
            <span class="bgt-ins-prop-v is-num">${_bgtEsc(node.due || '未指定')}</span>
          </div>
          <div class="bgt-ins-prop-row">
            <span class="bgt-ins-prop-k">前置依赖</span>
            <span class="bgt-ins-prop-v">${_bgtEsc(node.upstream_text || '无')}</span>
          </div>
          <div class="bgt-ins-prop-row">
            <span class="bgt-ins-prop-k">影响下游</span>
            <span class="bgt-ins-prop-v${node.status === 'blocked' ? ' is-warn' : ''}">${_bgtEsc(node.downstream_text === '目标收口' ? '专项收口' : (node.downstream_text || '专项收口'))}</span>
          </div>
        </div>

        ${node.body && node.body !== node.title ? `<div class="bgt-ins-body">${_bgtProse(node.body)}</div>` : ''}
        ${node.excerpt ? `<div class="bgt-app-quote">${_bgtDeliveryPreview(g, node)}</div>` : ''}

        ${nodeAp ? `<button type="button" class="bgt-ins-nudge-link" data-cmd="botgoalrptab" data-key="feed">
          <span class="bgt-ins-nudge-l"><span class="bgt-dot is-warn" aria-hidden="true"></span><span>有 1 条待确认的${nodeAp.kind === 'verify_delegation' ? '交付验收' : (nodeAp.kind === 'review_rework' ? '复核重跑' : (nodeAp.kind === 'delegate' ? '跨人委派' : '催办'))}</span></span>
          <span class="bgt-ins-nudge-r"><span>${goalUiText('去确认')}</span>${_BGT_CHEVRON_SVG}</span>
        </button>` : ''}

        ${_bgtRenderNodeRunsHtml(g, node)}

        ${g.status === 'planning'
          ? `<div class="bgt-ins-actions">
              <button type="button" class="bgt-btn-primary is-grow" data-cmd="botgoaleditnodeopen" data-goal="${_bgtEsc(g.id)}" data-node="${_bgtEsc(node.id)}">编辑节点</button>
              <button type="button" class="bgt-btn-text is-warn" data-cmd="botgoaldeletenode" data-goal="${_bgtEsc(g.id)}" data-node="${_bgtEsc(node.id)}"${botGoalsState.deletingNodeId === node.id ? ' disabled' : ''}>${botGoalsState.deletingNodeId === node.id ? '移除中…' : '删除节点'}</button>
              <button type="button" class="bgt-btn-text" data-cmd="botgoalasknode" data-key="${_bgtEsc(node.title)}">问 Vixi</button>
            </div>`
          : `<div class="bgt-ins-actions">
              ${canVerifyDeleg
                ? `<button type="button" class="bgt-btn-primary is-grow" data-cmd="botgoaldelegverify" data-goal="${_bgtEsc(g.id)}" data-deleg="${_bgtEsc(delegId)}" data-dec="complete">验收通过并解锁</button>
                   <button type="button" class="bgt-btn-text" data-cmd="botgoaldelegverify" data-goal="${_bgtEsc(g.id)}" data-deleg="${_bgtEsc(delegId)}" data-dec="revision">退回修改</button>`
                : (canVerifyMatter
                  ? `<button type="button" class="bgt-btn-primary is-grow" data-cmd="botgoalnodeverify" data-goal="${_bgtEsc(g.id)}" data-node="${_bgtEsc(node.id)}" data-matter="${_bgtEsc(node.verify_matter_id)}" data-rev="${_bgtEsc(node.verify_matter_revision || '')}">验收通过</button>
                     ${canOpenTask ? `<button type="button" class="bgt-btn-subtle" data-cmd="botopentaskdetail" data-key="${_bgtEsc(node.task_id)}" data-kind="task"><span>${goalUiText('任务详情')}</span><span class="bgt-inline-ext-ico" aria-hidden="true">${_BGT_ROW_ARROW_SVG}</span></button>` : ''}`
                  : (canOpenTask
                    ? `<button type="button" class="bgt-btn-primary is-grow" data-cmd="botopentaskdetail" data-key="${_bgtEsc(node.task_id)}" data-kind="task"><span>打开任务详情</span><span class="bgt-inline-ext-ico" aria-hidden="true">${_BGT_ROW_ARROW_SVG}</span></button>
                       ${canMarkDone ? `<button type="button" class="bgt-btn-subtle" data-cmd="botgoalnodedone" data-goal="${_bgtEsc(g.id)}" data-node="${_bgtEsc(node.id)}">验收完成</button>` : (canUndoDone ? `<button type="button" class="bgt-btn-text" data-cmd="botgoalnodeundo" data-goal="${_bgtEsc(g.id)}" data-node="${_bgtEsc(node.id)}">取消完成</button>` : '')}`
                    : (canDelegateNow
                      ? `<button type="button" class="bgt-btn-primary is-grow" data-cmd="botgoalnodedelegate" data-goal="${_bgtEsc(g.id)}" data-node="${_bgtEsc(node.id)}">发起团队委派</button>
                         <button type="button" class="bgt-btn-subtle" data-cmd="botgoalnodedone" data-goal="${_bgtEsc(g.id)}" data-node="${_bgtEsc(node.id)}">标记完成</button>`
                      : (canNudgeDeleg
                        ? `<button type="button" class="bgt-btn-primary is-grow" data-cmd="botgoalnodenudge" data-goal="${_bgtEsc(g.id)}" data-node="${_bgtEsc(node.id)}">发送飞书/团队催办</button>
                           <button type="button" class="bgt-btn-subtle" data-cmd="botgoalnodedone" data-goal="${_bgtEsc(g.id)}" data-node="${_bgtEsc(node.id)}">验收完成</button>`
                        : (canLaunchLocal
                          ? `<button type="button" class="bgt-btn-primary is-grow" data-cmd="botgoalnodelaunch" data-goal="${_bgtEsc(g.id)}" data-node="${_bgtEsc(node.id)}">启动本地任务</button>
                             <button type="button" class="bgt-btn-subtle" data-cmd="botgoalnodedone" data-goal="${_bgtEsc(g.id)}" data-node="${_bgtEsc(node.id)}">直接完成</button>`
                          : (canMarkDone
                            ? `<button type="button" class="bgt-btn-primary is-grow" data-cmd="botgoalnodedone" data-goal="${_bgtEsc(g.id)}" data-node="${_bgtEsc(node.id)}">验收并标记完成</button>`
                            : `${canUndoDone ? `<button type="button" class="bgt-btn-subtle is-grow" data-cmd="botgoalnodeundo" data-goal="${_bgtEsc(g.id)}" data-node="${_bgtEsc(node.id)}">取消完成</button>` : '<button type="button" class="bgt-btn-subtle is-grow" data-cmd="botgoalrptab" data-key="feed">返回推进流</button>'}`))))))}
              <button type="button" class="bgt-btn-text" data-cmd="botgoalasknode" data-key="${_bgtEsc(node.title)}">问 Vixi</button>
            </div>
            ${g.status !== 'archived' ? `<div class="bgt-ins-actions-sec">
              <button type="button" class="bgt-btn-text" data-cmd="botgoaleditnodeopen" data-goal="${_bgtEsc(g.id)}" data-node="${_bgtEsc(node.id)}">编辑节点</button>
              <button type="button" class="bgt-btn-text is-warn" data-cmd="botgoaldeletenode" data-goal="${_bgtEsc(g.id)}" data-node="${_bgtEsc(node.id)}"${botGoalsState.deletingNodeId === node.id ? ' disabled' : ''}>${botGoalsState.deletingNodeId === node.id ? '移除中…' : '从计划移除'}</button>
            </div>` : ''}`}
      </div>`;
    }
  }

  if (g && typeof VeecoCanvas !== 'undefined' && VeecoCanvas.viewing(g)) return VeecoCanvas.panel(g, bodyHtml, railCls, approvalHtml);
  // Keep the draft composer clear once a plan exists.
  const isPlanningGoal = g?.status === 'planning';
  const hasNodesInGoal = Array.isArray(g?.nodes) && g.nodes.length > 0;
  const quickChips = isPlanningGoal
    ? (hasNodesInGoal ? [] : [
          { label: '先出一版方案', cmd: 'botgoaldraftplan' },
          { label: '明确关键风险', prompt: '先帮我梳理做这件事最关键的卡点和风险边界' },
        ])
    : [
        { label: '盘点风险与卡点', prompt: '盘点当前进度、卡点风险和下一步建议' },
        { label: '调整后续计划', prompt: '根据当前进展，帮我优化调整后续未开始的节点计划' },
        { label: '出周报简报', prompt: '给我出一份当前专项进展简报' },
      ];
  const quickChipsHtml = g && quickChips.length
    ? `<div class="bgt-quick-chips">${quickChips.map(c => c.cmd
      ? `<button type="button" class="bgt-quick-chip" data-cmd="${c.cmd}" data-key="${_bgtEsc(g.id)}"${botGoalsState.pmBusy ? ' disabled' : ''}>${_bgtEsc(c.label)}</button>`
      : `<button type="button" class="bgt-quick-chip" data-cmd="botgoalquickprompt" data-prompt="${_bgtEsc(c.prompt)}"${botGoalsState.pmBusy ? ' disabled' : ''}>${_bgtEsc(c.label)}</button>`).join('')}</div>`
    : '';


  return `<aside id="botTaskPanel" class="${railCls}" aria-label="专项推进与节点详情">
    <div id="botTaskResizeHandle" class="ap-resize-handle is-right" data-bot-key="bot-task-resize-handle" data-resize-pane="botTask" role="separator" aria-orientation="vertical" aria-label="${goalUiText('拖动调整右侧面板宽度，双击重置')}" tabindex="0"></div>
    ${headHtml}
    ${bodyHtml}
    ${quickChipsHtml}
  </aside>`;
}

// ── Modals: Create Goal (Propose -> Mini-Tree) & Add Node ────────────────────

function renderBotGoalModalsHtml() {
  let out = '';
  if (botGoalsState.createModalOpen) {
    const lines = (typeof data !== 'undefined' && Array.isArray(data?.lines)) ? data.lines : [{ id: 'personal', name: '个人工作' }];
    const d = botGoalsState.createDraft;
    const curLine = d.line || (typeof botState !== 'undefined' && botState.line) || lines[0]?.id || 'personal';
    const lineTeamCtx = _bgtTeamContextForLine(curLine);
    const curScope = d.scope || ((curLine === 'personal' && !lineTeamCtx.bound) ? 'personal' : 'org');
    const linePickerHtml = typeof richPicker === 'function'
      ? richPicker({
        id: 'bgtCreateLinePicker',
        name: 'bgt_create_line',
        title: '所属工作线',
        ariaLabel: '所属工作线',
        layout: 'compact',
        align: 'left',
        extraClass: 'is-block',
        options: lines.map(l => ({ value: l.id, label: l.name, shortLabel: l.name, selected: l.id === curLine })),
      })
      : '';
    const duePickerHtml = typeof richDatePicker === 'function'
      ? richDatePicker({
        id: 'bgtCreateDueInput',
        name: 'bgt_create_due',
        title: '专项截止日期',
        ariaLabel: '专项截止日期',
        value: d.due || '',
        placeholder: '选择日期',
        align: 'right',
        extraClass: 'is-block',
      })
      : `<input id="bgtCreateDueInput" type="date" class="bgt-input" value="${_bgtEsc(d.due || '')}">`;
    if (d.canvas) out += VeecoCanvas.create(d,linePickerHtml);
    else out += `<div class="bgt-modal-backdrop" data-bgt-backdrop="create">
      <div class="bgt-modal" role="dialog" aria-modal="true" aria-label="${goalUiText('发起专项')}">
        <div class="bgt-modal-head">
          <h3>${goalUiText('发起专项')}</h3>
          <button type="button" class="bgt-icon-close" data-cmd="botgoalclosecreate" aria-label="${goalUiText('关闭')}">${_BGT_CLOSE_SVG}</button>
        </div>
        <div class="bgt-modal-body">
          <div class="bgt-field">
            <label for="bgtCreateIntentInput">专项描述</label>
            <textarea id="bgtCreateIntentInput" class="bgt-textarea" rows="3" placeholder="描述需持续跟进与人工确认验收的专项，例如：月底前完成 v0.3 联调与发版验收，或跟进新客户迁移收口">${_bgtEsc(d.intent || '')}</textarea>
          </div>
          ${curScope === 'personal' ? `<label class="bgt-field">每周打卡次数（选填）
            <input id="bgtWeeklyTarget" class="bgt-input" type="number" min="1" max="99" placeholder="按次跟踪时填写" value="${_bgtEsc(d.weeklyTarget || '')}"></label>` : ''}
          <div class="bgt-field-row bgt-field-row-3">
            <div class="bgt-field">
              <label>归属类型</label>
              <div class="bgt-seg">
                <button type="button" class="bgt-seg-btn${curScope === 'personal' ? ' is-active' : ''}" data-cmd="botgoalcreatescope" data-key="personal">个人专项</button>
                <button type="button" class="bgt-seg-btn${curScope === 'org' ? ' is-active' : ''}" data-cmd="botgoalcreatescope" data-key="org">团队专项</button>
              </div>
            </div>
            <div class="bgt-field">
              <label>${goalUiText('工作线')}</label>
              ${linePickerHtml}
            </div>
            <div class="bgt-field">
              <label for="bgtCreateDueInput">专项截止日期（可选）</label>
              ${duePickerHtml}
            </div>
          </div>
        </div>
        <div class="bgt-modal-foot">
          ${lineTeamCtx.bound ? `<span class="bgt-modal-hint">已关联团队共享线（${lineTeamCtx.members.length} 位成员），拆解与委派将自动对接团队与飞书</span>` : ''}
          <div class="bgt-modal-acts">
            <button type="button" class="bgt-btn-text" data-cmd="botgoalclosecreate">${goalUiText('取消')}</button>
            <button type="button" class="bgt-btn-subtle" data-cmd="botgoalnewcanvas" ${botGoalsState.createLoading?'disabled':''}>${VeecoCanvas.lang('画布立项','Create canvas')}</button>
            <button type="button" class="bgt-btn-primary${botGoalsState.createLoading ? ' is-loading' : ''}" data-cmd="botgoalproposesubmit"${botGoalsState.createLoading ? ' disabled' : ''}>${botGoalsState.createLoading ? '<span class="bgt-btn-spin" aria-hidden="true"></span><span>立项中…</span>' : goalUiText('发起专项')}</button>
          </div>
        </div>
      </div>
    </div>`;
  }

  if (botGoalsState.addNodeModalOpen) {
    const g = _bgtGetGoal(botGoalsState.activeGoalId);
    if (g) {
      const d = botGoalsState.addNodeDraft;
      const isEditMode = Boolean(botGoalsState.editingNodeId);
      const phases = Array.isArray(g.phases) && g.phases.length ? g.phases : [{ id: 'p1', title: '阶段 1 · 核心推进' }];
      const curPhase = d.phase_id || phases[phases.length - 1].id;
      const nodes = Array.isArray(g.nodes) ? g.nodes : [];
      const selectedDeps = Array.isArray(d.deps) ? d.deps : (d.dep_id ? [d.dep_id] : []);
      const depCandidates = nodes.filter(n => n && n.id && n.id !== botGoalsState.editingNodeId);
      const phasePickerHtml = typeof richPicker === 'function'
        ? richPicker({
          id: 'bgtAddNodePhasePicker',
          name: 'bgt_node_phase',
          title: '所属阶段',
          ariaLabel: '所属阶段',
          layout: 'compact',
          align: 'left',
          extraClass: 'is-block',
          options: phases.map(p => ({ value: p.id, label: p.title, shortLabel: p.title, selected: p.id === curPhase })),
        })
        : '';
      const depChipsHtml = depCandidates.length
        ? `<div class="bgt-dep-chips" role="group" aria-label="前置依赖节点">${depCandidates.map(n => {
            const on = selectedDeps.includes(n.id);
            return `<button type="button" class="bgt-dep-chip${on ? ' is-active' : ''}" data-cmd="botgoalnodedeptoggle" data-key="${_bgtEsc(n.id)}" aria-pressed="${on}">${_bgtEsc(n.title)}</button>`;
          }).join('')}</div>`
        : '<div class="bgt-dep-chips"><span class="bgt-dep-empty">暂无可选前置节点</span></div>';
      const nodeDuePickerHtml = typeof richDatePicker === 'function'
        ? richDatePicker({
          id: 'bgtAddNodeDueInput',
          name: 'bgt_node_due',
          title: '截止日期',
          ariaLabel: '截止日期',
          value: d.due || '',
          placeholder: '选择日期',
          align: 'right',
          extraClass: 'is-block',
        })
        : `<input id="bgtAddNodeDueInput" type="date" class="bgt-input" value="${_bgtEsc(d.due || '')}">`;
      const nodeTeamCtx = _bgtTeamContextForLine(g.line);
      const memberOptions = [
        { value: '', label: '手动填写协作方名称', shortLabel: '手动填写', selected: !d.owner_target },
        ...nodeTeamCtx.members.map(m => {
          const kindTag = m.member_kind === 'feishu_virtual' ? '飞书轻节点' : 'Veeco 节点';
          const name = m.display_name || m.title || m.user_handle || m.id;
          const val = `member:${m.id}`;
          return { value: val, label: `${name} · ${kindTag}`, shortLabel: name, selected: d.owner_target === val };
        }),
        ...nodeTeamCtx.capabilities.map(c => {
          const val = `cap:${c.slug}`;
          return { value: val, label: `按职能路由 · #${c.title || c.slug}`, shortLabel: `#${c.title || c.slug}`, selected: d.owner_target === val };
        }),
      ];
      const memberPickerHtml = (d.owner_type === 'external' && nodeTeamCtx.bound && typeof richPicker === 'function')
        ? richPicker({
          id: 'bgtAddNodeMemberPicker',
          name: 'bgt_node_member',
          title: '选择团队成员或职能',
          ariaLabel: '选择团队成员或职能',
          layout: 'compact',
          align: 'right',
          extraClass: 'is-block',
          options: memberOptions,
        })
        : '';
      out += `<div class="bgt-modal-backdrop" data-bgt-backdrop="addnode">
        <div class="bgt-modal bgt-editor" role="dialog" aria-modal="true" aria-label="${isEditMode ? VeecoCanvas.lang('编辑任务节点','Edit task') : VeecoCanvas.lang('添加任务节点','Add task')}">
          <div class="bgt-modal-head">
            <h3>${isEditMode ? VeecoCanvas.lang('编辑任务节点','Edit task') : VeecoCanvas.lang('添加任务节点','Add task')}</h3>
            <button type="button" class="bgt-icon-close" data-cmd="botgoaladdnodeclose" aria-label="${goalUiText('关闭')}">${_BGT_CLOSE_SVG}</button>
          </div>
          <div class="bgt-modal-body">
            <section class="bgt-editor-section">
            <h4>${VeecoCanvas.lang('任务内容','Task details')}</h4>
            <div class="bgt-field">
              <label for="bgtAddNodeTitleInput">${VeecoCanvas.lang('任务名称','Task name')}</label>
              <input id="bgtAddNodeTitleInput" type="text" class="bgt-input" value="${_bgtEsc(d.title || '')}" placeholder="例如：梳理目标客户清单与触达策略">
            </div>
            <div class="bgt-field">
              <label for="bgtAddNodeBodyInput">${VeecoCanvas.lang('任务说明 / 交付要求（可选）','Instructions and deliverables (optional)')}</label>
              <textarea id="bgtAddNodeBodyInput" class="bgt-textarea" rows="3" placeholder="说明具体做法、产出格式或注意事项">${_bgtEsc(d.body || '')}</textarea>
            </div>
            ${g.status==='planning'?GoalReporting.planEditor(d):''}
            </section>
            <section class="bgt-editor-section">
            <h4>${VeecoCanvas.lang('执行安排','Assignment')}</h4>
            <div class="bgt-field-row bgt-field-row-2">
              <div class="bgt-field">
                <label>${VeecoCanvas.lang('执行方类型','Owner type')}</label>
                <div class="bgt-seg">
                  <button type="button" class="bgt-seg-btn${d.owner_type === 'agent' ? ' is-active' : ''}" data-cmd="botgoalnodeowner" data-key="agent">${VeecoCanvas.lang('本地 Agent','Local agent')}</button>
                  <button type="button" class="bgt-seg-btn${d.owner_type === 'me' ? ' is-active' : ''}" data-cmd="botgoalnodeowner" data-key="me">${VeecoCanvas.lang('我自己','Me')}</button>
                  <button type="button" ${g.canvas ? 'hidden disabled' : ''} class="bgt-seg-btn${d.owner_type === 'external' ? ' is-active' : ''}" data-cmd="botgoalnodeowner" data-key="external">${VeecoCanvas.lang('外部协作','Delegate')}</button>
                </div>
              </div>
              <div class="bgt-field">
                <label for="bgtAddNodeOwnerInput">${memberPickerHtml ? '指派团队成员 / 职能' : VeecoCanvas.lang('执行方称呼（可选）','Display name (optional)')}</label>
                ${memberPickerHtml || `<input id="bgtAddNodeOwnerInput" type="text" class="bgt-input" value="${_bgtEsc(d.owner_label || '')}" placeholder="${d.owner_type === 'external' ? '如 林川·飞书 / 陈默·Agent' : (d.owner_type === 'me' ? '我' : 'Antigravity')}">`}
              </div>
            </div>
            ${memberPickerHtml ? `<div class="bgt-field">
              <label for="bgtAddNodeOwnerInput">备注称呼（可选，留空自动使用成员名）</label>
              <input id="bgtAddNodeOwnerInput" type="text" class="bgt-input" value="${_bgtEsc(d.owner_label || '')}" placeholder="如 林川·飞书">
            </div>` : ''}
            <div class="bgt-field-row bgt-field-row-2">
              <div class="bgt-field"><label>${g.canvas?VeecoCanvas.lang('所属事项','Group'):VeecoCanvas.lang('所属阶段','Stage')}</label>${phasePickerHtml}</div>
              <div class="bgt-field"><label for="bgtAddNodeDueInput">${VeecoCanvas.lang('截止日期','Due date')}</label>${nodeDuePickerHtml}</div>
            </div>
            <div class="bgt-field" ${!g.canvas?'hidden':''}>
              ${g.canvas?`<label for="gcMatterName">${VeecoCanvas.lang('新建事项（留空则使用所选事项）','New group (optional)')}</label>
              <input id="gcMatterName" class="bgt-input" maxlength="80" value="${_bgtEsc(d.newMatter||'')}">`:''}
            </div>
            </section>
            <section class="bgt-editor-section">
              <h4>${VeecoCanvas.lang('前置依赖','Prerequisites')} <span class="bgt-editor-count">${VeecoCanvas.lang('已选 ','Selected ')}${selectedDeps.length}</span></h4>
              <p class="bgt-editor-help">${VeecoCanvas.lang('可多选。所选任务全部交付后才能启动，留空则无需等待。','Select all tasks required before this can start, or leave empty.')}</p>
              ${depChipsHtml}
            </section>
          </div>
          <div class="bgt-modal-foot">
            <span class="bgt-modal-hint">${g.canvas?VeecoCanvas.lang('确认启动前不会派工。','No dispatch until launch.'):VeecoCanvas.lang('外部委派需要单独确认。','Delegation requires separate confirmation.')}</span>
            <div class="bgt-modal-acts">
              <button type="button" class="bgt-btn-text" data-cmd="botgoaladdnodeclose">${goalUiText('取消')}</button>
              <button type="button" class="bgt-btn-primary${botGoalsState.addNodeBusy ? ' is-loading' : ''}" data-cmd="botgoaladdnodesubmit"${botGoalsState.addNodeBusy ? ' disabled' : ''}>${botGoalsState.addNodeBusy ? `<span class="bgt-btn-spin" aria-hidden="true"></span><span>${isEditMode ? '保存中…' : '添加中…'}</span>` : (isEditMode ? goalUiText('保存修改') : VeecoCanvas.lang('添加任务','Add task'))}</button>
            </div>
          </div>
        </div>
      </div>`;
    }
  }
  return out;
}

// ── Strict CSP Post-Render CSSOM & SVG Curve Engine ──────────────────────────

function _bgtDrawFullTreeEdges(scope) {
  const board = (scope || document).querySelector?.('#bgtTreeBoard') || document.getElementById('bgtTreeBoard');
  const svg = (scope || document).querySelector?.('#bgtTreeSvg') || document.getElementById('bgtTreeSvg');
  if (!board || !svg || board.offsetParent === null) return;
  const g = _bgtGetGoal(botGoalsState.activeGoalId);
  if (!g) return;

  const zoom = Number(botGoalsState.zoom || 1) || 1;
  const br = board.getBoundingClientRect();
  const bw = br.width / zoom;
  const bh = br.height / zoom;
  svg.setAttribute('width', String(Math.ceil(bw)));
  svg.setAttribute('height', String(Math.ceil(bh)));
  svg.setAttribute('viewBox', `0 0 ${bw.toFixed(1)} ${bh.toFixed(1)}`);

  const getAnchor = (id, side, prefix='bgt-node-') => {
    const el = document.getElementById(prefix + id);
    if (!el || el.offsetParent === null) return null;
    const r = el.getBoundingClientRect();
    const x = (side === 'right' ? (r.right - br.left) : (r.left - br.left)) / zoom;
    const y = ((r.top + r.bottom) / 2 - br.top) / zoom;
    return { x, y, right: (r.right - br.left) / zoom, left: (r.left - br.left) / zoom };
  };

  const groupBy = botGoalsState.groupBy === 'owner' ? 'owner' : 'phase';
  const branches = groupBy === 'owner' ? (g.owners || []) : (g.phases || []);
  const keyField = groupBy === 'owner' ? 'owner_group' : 'phase_id';
  const nodes = Array.isArray(g.nodes) ? g.nodes : [];
  const riskSet = new Set(Array.isArray(g.risk_chain_ids) ? g.risk_chain_ids : []);
  const riskEdges = new Set(Array.isArray(g.risk_dep_edges) ? g.risk_dep_edges : []);
  const highlightRisk = Boolean(botGoalsState.highlightRisk && riskSet.size > 0);

  let paths = `<defs>
    <marker id="bgt-arr-risk" viewBox="0 0 10 10" refX="7.5" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
      <path d="M 1 1.5 L 8.5 5 L 1 8.5" fill="none" stroke="var(--danger)" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>
    </marker>
    <marker id="bgt-arr-dep" viewBox="0 0 10 10" refX="7.5" refY="5" markerWidth="5.5" markerHeight="5.5" orient="auto-start-reverse">
      <path d="M 1 1.5 L 8.5 5 L 1 8.5" fill="none" stroke="var(--bgt-dep-edge)" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/>
    </marker>
  </defs>`;

  const rootPt = getAnchor(g.id, 'right');
  if (rootPt) {
    for (const b of branches) {
      const bPt = getAnchor(b.id, 'left','bgt-branch-');
      if (!bPt) continue;
      const dx = (bPt.x - rootPt.x) * 0.52;
      const dimmed = highlightRisk && !riskSet.has(b.id);
      const stroke = b.status === 'warn'
        ? 'var(--bgt-edge-warn)'
        : (b.status === 'ok' ? 'var(--bgt-edge-ok)' : 'var(--bgt-edge-active)');
      paths += `<path d="M ${rootPt.x.toFixed(1)} ${rootPt.y.toFixed(1)} C ${(rootPt.x + dx).toFixed(1)} ${rootPt.y.toFixed(1)}, ${(bPt.x - dx).toFixed(1)} ${bPt.y.toFixed(1)}, ${bPt.x.toFixed(1)} ${bPt.y.toFixed(1)}" fill="none" stroke="${stroke}" stroke-width="${dimmed ? 1.2 : 1.8}" opacity="${dimmed ? 0.22 : 1}"/>`;
    }
  }

  for (const b of branches) {
    if (botGoalsState.collapsedBranches[`${g.id}:${b.id}`]) continue;
    const bOut = getAnchor(b.id, 'right','bgt-branch-');
    if (!bOut) continue;
    const bTasks = nodes.filter(t => t[keyField] === b.id);
    for (const t of bTasks) {
      const tIn = getAnchor(t.id, 'left');
      if (!tIn) continue;
      const dx = (tIn.x - bOut.x) * 0.52;
      const dimmed = highlightRisk && !riskSet.has(t.id);
      const stroke = t.status === 'blocked'
        ? 'var(--bgt-edge-warn)'
        : (t.status === 'done' ? 'var(--bgt-edge-ok)' : 'var(--bgt-edge)');
      paths += `<path d="M ${bOut.x.toFixed(1)} ${bOut.y.toFixed(1)} C ${(bOut.x + dx).toFixed(1)} ${bOut.y.toFixed(1)}, ${(tIn.x - dx).toFixed(1)} ${tIn.y.toFixed(1)}, ${tIn.x.toFixed(1)} ${tIn.y.toFixed(1)}" fill="none" stroke="${stroke}" stroke-width="${dimmed ? 1.1 : 1.6}" opacity="${dimmed ? 0.22 : 1}"/>`;
    }
  }

  // External right-side dashed dependency arcs
  let arcIdx = 0;
  for (const t of nodes) {
    const deps = Array.isArray(t.deps) ? t.deps : [];
    if (!deps.length) continue;
    const dst = getAnchor(t.id, 'right');
    if (!dst) continue;
    for (const depId of deps) {
      const src = getAnchor(depId, 'right');
      if (!src) continue;
      const key = `${depId}->${t.id}`;
      const isRiskEdge = riskEdges.has(key);
      // Keep every task edge visible when highlighting blockers.
      const bulge = Math.max(src.right, dst.right) + 20 + (arcIdx % 4) * 11;
      arcIdx += 1;
      const stroke = isRiskEdge ? 'var(--danger)' : 'var(--bgt-dep-edge)';
      const marker = isRiskEdge ? 'url(#bgt-arr-risk)' : 'url(#bgt-arr-dep)';
      const y1 = src.y + 4;
      const y2 = dst.y - 3;
      paths += `<path data-from="${_bgtEsc(depId)}" data-to="${_bgtEsc(t.id)}" d="M ${(src.right + 2).toFixed(1)} ${y1.toFixed(1)} C ${bulge.toFixed(1)} ${y1.toFixed(1)}, ${bulge.toFixed(1)} ${y2.toFixed(1)}, ${(dst.right + 4).toFixed(1)} ${y2.toFixed(1)}" fill="none" stroke="${stroke}" stroke-width="${isRiskEdge ? 1.8 : 1.3}" stroke-dasharray="4 3" marker-end="${marker}"/>`;
    }
  }

  svg.innerHTML = paths;
}

function _bgtDrawMiniTreeEdges(scope) {
  const stage = (scope || document).querySelector?.('#bgtMiniTreeStage') || document.getElementById('bgtMiniTreeStage');
  const svg = (scope || document).querySelector?.('#bgtMiniTreeSvg') || document.getElementById('bgtMiniTreeSvg');
  if (!stage || !svg || stage.offsetParent === null) return;
  const sr = svg.getBoundingClientRect();
  const pt = (el, side) => {
    if (!el) return null;
    const r = el.getBoundingClientRect();
    return { x: side === 'right' ? r.right - sr.left : r.left - sr.left, y: (r.top + r.bottom) / 2 - sr.top };
  };
  const rootEl = stage.querySelector('#bgt-mr-root');
  const pRoot = pt(rootEl, 'right');
  let out = '';
  stage.querySelectorAll('[data-bgt-mp]').forEach(phEl => {
    const pid = phEl.dataset.bgtMp;
    const pIn = pt(phEl, 'left');
    const pOut = pt(phEl, 'right');
    if (pRoot && pIn) {
      const dx = (pIn.x - pRoot.x) * 0.5;
      const stroke = phEl.classList.contains('is-warn') ? 'var(--bgt-edge-warn)' : 'var(--bgt-edge-active)';
      out += `<path d="M ${pRoot.x.toFixed(1)} ${pRoot.y.toFixed(1)} C ${(pRoot.x + dx).toFixed(1)} ${pRoot.y.toFixed(1)}, ${(pIn.x - dx).toFixed(1)} ${pIn.y.toFixed(1)}, ${pIn.x.toFixed(1)} ${pIn.y.toFixed(1)}" fill="none" stroke="${stroke}" stroke-width="1.4"/>`;
    }
    if (pOut) {
      stage.querySelectorAll(`[data-bgt-mp-parent="${CSS.escape(pid)}"]`).forEach(leafEl => {
        const lIn = pt(leafEl, 'left');
        if (!lIn) return;
        const dx = (lIn.x - pOut.x) * 0.5;
        const stroke = leafEl.classList.contains('is-warn') ? 'var(--bgt-edge-warn)' : 'var(--bgt-edge)';
        out += `<path d="M ${pOut.x.toFixed(1)} ${pOut.y.toFixed(1)} C ${(pOut.x + dx).toFixed(1)} ${pOut.y.toFixed(1)}, ${(lIn.x - dx).toFixed(1)} ${lIn.y.toFixed(1)}, ${lIn.x.toFixed(1)} ${lIn.y.toFixed(1)}" fill="none" stroke="${stroke}" stroke-width="1.4"/>`;
      });
    }
  });
  svg.innerHTML = out;
}

let _bgtGlobalListenersBound = false;

function syncBotGoalsDom(scope) {
  const root = scope || document;
  if (typeof VeecoCanvas !== 'undefined') VeecoCanvas.sync();
  root.querySelectorAll('[data-bgt-width]').forEach(el => {
    const w = el.dataset.bgtWidth || '0%';
    if (el.style.width !== w) el.style.width = w;
  });
  root.querySelectorAll('[data-bgt-left]').forEach(el => {
    const l = el.dataset.bgtLeft || '0%';
    if (el.style.left !== l) el.style.left = l;
  });
  root.querySelectorAll('[data-bgt-ring-circ]').forEach(el => {
    el.setAttribute('stroke-dasharray', el.dataset.bgtRingCirc || '119.4');
    el.setAttribute('stroke-dashoffset', el.dataset.bgtRingOffset || '119.4');
  });
  const board = root.querySelector?.('#bgtTreeBoard') || document.getElementById('bgtTreeBoard');
  if (board) {
    const z = Number(botGoalsState.zoom || 1) || 1;
    board.style.transform = z === 1 ? '' : `scale(${z})`;
    board.style.transformOrigin = 'left center';
  }

  // Close modal only when clicking directly on the backdrop (never block inner [data-cmd] delegation!)
  root.querySelectorAll('[data-bgt-backdrop]').forEach(el => {
    if (el.dataset.bgtBackdropBound) return;
    el.dataset.bgtBackdropBound = '1';
    el.addEventListener('click', e => {
      if (e.target !== el) return;
      const which = el.dataset.bgtBackdrop;
      handleBotGoalCommand(which === 'addnode' ? 'botgoaladdnodeclose' : 'botgoalclosecreate', '', el);
    });
  });

  // Keep modal drafts synced across background re-renders
  const createIntentEl = document.getElementById('bgtCreateIntentInput');
  if (createIntentEl && !createIntentEl.dataset.bgtIntentBound) {
    createIntentEl.dataset.bgtIntentBound = '1';
    createIntentEl.addEventListener('input', () => {
      botGoalsState.createDraft.intent = createIntentEl.value;
    });
  }
  const createWeeklyEl = document.getElementById('bgtWeeklyTarget');
  if (createWeeklyEl && !createWeeklyEl.dataset.bgtWeeklyBound) {
    createWeeklyEl.dataset.bgtWeeklyBound = '1';
    createWeeklyEl.addEventListener('input', () => {
      botGoalsState.createDraft.weeklyTarget = createWeeklyEl.value;
    });
  }
  const createLineEl = document.getElementById('bgtCreateLinePicker');
  if (createLineEl && !createLineEl.dataset.bgtLineBound) {
    createLineEl.dataset.bgtLineBound = '1';
    createLineEl.addEventListener('change', () => {
      const prevLine = botGoalsState.createDraft.line;
      _bgtSyncCreateModalDraftFromDom();
      if (botGoalsState.createDraft.canvas) {
        if(botGoalsState.createLoading){botGoalsState.createDraft.line=prevLine;return;}
        render({afterInteraction:true});
        document.getElementById('agentInput')?.focus();
        return;
      }
      const prevBound = _bgtTeamContextForLine(prevLine).bound;
      const nextBound = _bgtTeamContextForLine(botGoalsState.createDraft.line).bound;
      if (prevBound !== nextBound && typeof render === 'function') render();
    });
  }
  const createDueEl = document.getElementById('bgtCreateDueInput');
  if (createDueEl && !createDueEl.dataset.bgtDueBound) {
    createDueEl.dataset.bgtDueBound = '1';
    createDueEl.addEventListener('change', () => {
      botGoalsState.createDraft.due = createDueEl.value;
    });
  }
  const addNodeTitleEl = document.getElementById('bgtAddNodeTitleInput');
  if (addNodeTitleEl && !addNodeTitleEl.dataset.bgtTitleBound) {
    addNodeTitleEl.dataset.bgtTitleBound = '1';
    addNodeTitleEl.addEventListener('input', () => {
      botGoalsState.addNodeDraft.title = addNodeTitleEl.value;
    });
  }
  const addNodeOwnerEl = document.getElementById('bgtAddNodeOwnerInput');
  if (addNodeOwnerEl && !addNodeOwnerEl.dataset.bgtOwnerBound) {
    addNodeOwnerEl.dataset.bgtOwnerBound = '1';
    addNodeOwnerEl.addEventListener('input', () => {
      botGoalsState.addNodeDraft.owner_label = addNodeOwnerEl.value;
    });
  }
  const addNodePhaseEl = document.getElementById('bgtAddNodePhasePicker');
  if (addNodePhaseEl && !addNodePhaseEl.dataset.bgtPhaseBound) {
    addNodePhaseEl.dataset.bgtPhaseBound = '1';
    addNodePhaseEl.addEventListener('change', () => {
      botGoalsState.addNodeDraft.phase_id = addNodePhaseEl.value;
    });
  }
  const addNodeMemberEl = document.getElementById('bgtAddNodeMemberPicker');
  if (addNodeMemberEl && !addNodeMemberEl.dataset.bgtMemberBound) {
    addNodeMemberEl.dataset.bgtMemberBound = '1';
    addNodeMemberEl.addEventListener('change', () => {
      botGoalsState.addNodeDraft.owner_target = addNodeMemberEl.value;
    });
  }
  const addNodeDueEl = document.getElementById('bgtAddNodeDueInput');
  if (addNodeDueEl && !addNodeDueEl.dataset.bgtDueBound) {
    addNodeDueEl.dataset.bgtDueBound = '1';
    addNodeDueEl.addEventListener('change', () => {
      botGoalsState.addNodeDraft.due = addNodeDueEl.value;
    });
  }
  for (const input of root.querySelectorAll('.gr-editor [data-gr]')) input.oninput=GoalReporting.readEditor;
  const addNodeBodyEl = document.getElementById('bgtAddNodeBodyInput');
  if (addNodeBodyEl && !addNodeBodyEl.dataset.bgtBodyBound) {
    addNodeBodyEl.dataset.bgtBodyBound = '1';
    addNodeBodyEl.addEventListener('input', () => {
      botGoalsState.addNodeDraft.body = addNodeBodyEl.value;
    });
  }
  const runLabelEl = document.getElementById('bgtRunLabel');
  if (runLabelEl && !runLabelEl.dataset.bgtRunBound) {
    runLabelEl.dataset.bgtRunBound = '1';
    runLabelEl.addEventListener('input', () => { if (botGoalsState.runPrompt) botGoalsState.runPrompt.label = runLabelEl.value; });
  }
  const runAmtEl = document.getElementById('bgtRunAmount');
  if (runAmtEl && !runAmtEl.dataset.bgtRunBound) {
    runAmtEl.dataset.bgtRunBound = '1';
    runAmtEl.addEventListener('input', () => { if (botGoalsState.runPrompt) botGoalsState.runPrompt.amount = runAmtEl.value; });
  }
  const runReasonEl = document.getElementById('bgtRunReason');
  if (runReasonEl && !runReasonEl.dataset.bgtRunBound) {
    runReasonEl.dataset.bgtRunBound = '1';
    runReasonEl.addEventListener('input', () => { if (botGoalsState.runPrompt) botGoalsState.runPrompt.reason = runReasonEl.value; });
  }

  // Bind Ctrl/Cmd + wheel zoom on tree viewport
  const vp = document.getElementById('bgtTreeViewport');
  if (vp && botGoalsState.restoreScroll?.id === vp.dataset.bgtGoal) {
    const saved = botGoalsState.restoreScroll;
    botGoalsState.restoreScroll = null;
    vp.scrollTo(saved.left||0,saved.top||0);
  }
  if (vp && !vp.dataset.bgtWheelBound) {
    vp.dataset.bgtWheelBound = '1';
    vp.addEventListener('wheel', e => {
      if (!(e.ctrlKey || e.metaKey)) return;
      e.preventDefault();
      const delta = e.deltaY > 0 ? -0.1 : 0.1;
      botGoalsState.zoom = Math.max(0.6, Math.min(1.4, Number(((botGoalsState.zoom || 1) + delta).toFixed(2))));
      if (typeof render === 'function') render();
    }, { passive: false });
  }

  if (!_bgtGlobalListenersBound && typeof document !== 'undefined') {
    _bgtGlobalListenersBound = true;
    document.addEventListener('click', e => {
      if (!botGoalsState.switcherOpen && !botGoalsState.moreMenuOpen) return;
      const t = e.target;
      if (t && typeof t.closest === 'function') {
        if (t.closest('#bgtGoalPopover') || t.closest('[data-cmd="botgoalswitchertoggle"]')) return;
        if (t.closest('#bgtMorePopover') || t.closest('[data-cmd="botgoalmoretoggle"]')) return;
      }
      botGoalsState.switcherOpen = false;
      botGoalsState.moreMenuOpen = false;
      if (typeof render === 'function') render();
    });
    window.addEventListener('resize', () => {
      requestAnimationFrame(() => {
        _bgtDrawFullTreeEdges(document);
        _bgtDrawMiniTreeEdges(document);
      });
    }, { passive: true });
  }

  requestAnimationFrame(() => {
    _bgtDrawFullTreeEdges(root);
    _bgtDrawMiniTreeEdges(root);
  });
}

// ── Command Router (`botgoal*`) ──────────────────────────────────────────────

// Keep the unsent first turn separate from ordinary chats and from other projects.
function _bgtStartScope(lineId) {
  return 'bot:goal-start:'+_bgtResolveCurrentOwnerBotId()+':'+lineId;
}

async function startGoalConversation(form) {
  if (botGoalsState.createLoading || botGoalsState.pmBusy || !botGoalsState.createModalOpen) return;
  const draft = botGoalsState.createDraft;
  const input = form.querySelector('#agentInput');
  const scope = input?.dataset.draftScope;
  const lineId = form.dataset.goalLine;
  if (!draft.canvas || !lineId || lineId !== draft.line || scope !== _bgtStartScope(lineId)) return;
  const bucket = getComposerAttBucket('agent',scope);
  if (bucket.uploading) return;
  const images = bucket.items.slice();
  const text = appendComposerCtxToText(input.value,'agent',scope).trim();
  if (!text && !images.length) { input.focus(); return; }
  if (images.length>3 || images.some(a=>!a.id || !isImageAttachment(a))) {
    toast(VeecoCanvas.lang('每次最多发送 3 张图片','Send up to three images at a time')); return;
  }
  if (images.length && bucket.line && bucket.line !== lineId) {
    toast(VeecoCanvas.lang('图片所属项目已变更，请重新添加','Add these images again in the selected project')); return;
  }
  if (Array.from(text).length>2000) {
    toast(VeecoCanvas.lang('首条消息请控制在 2000 字以内','Keep the first message under 2,000 characters')); return;
  }
  const owner = _bgtResolveCurrentOwnerBotId();
  const signature = JSON.stringify([scope,text,images.map(a=>a.id)]);
  if (draft.launch?.signature !== signature) draft.launch={signature,id:_bgtReqId()};
  const exec = resolveBotComposerExec(scope).turn;
  botGoalsState.createLoading=true;
  form.inert=true;
  form.setAttribute('aria-busy','true');
  try {
    const res=await api('/api/goal/launch',{
      line:lineId, scope:'personal', mode:'planning', canvas:true, owner_bot_id:owner,
      brief:text||VeecoCanvas.lang('流程图草稿','Diagram draft'), request_id:draft.launch.id,
      milestones:[], phases:[], criteria:[],
    });
    if (!res?.id || res.goal?.line!==lineId || res.goal.weekly) throw new Error(VeecoCanvas.lang('请重新发送','Please retry'));
    _bgtStoreGoal(res.goal);
    if (botGoalsState.createDraft!==draft || owner!==_bgtResolveCurrentOwnerBotId() || !botGoalsState.createModalOpen) return;
    const target='bot:goal:'+res.id;
    if (exec) setBotConversationExec('goal:'+res.id,exec);
    saveAgentScopeDraft(target,text);
    for (const att of images) addComposerAttachment('agent',att,target,lineId);
    clearAgentScopeDraft(scope);
    clearComposerAttachments('agent',scope);
    clearComposerCtxItems('agent',scope);
    input.value='';
    botGoalsState.createModalOpen=false;
    botGoalsState.createDraft={intent:'',line:lineId,scope:'personal',due:''};
    botGoalsState.inlineProposal=null;
    botGoalsState.createLoading=false;
    openBotGoalTree(res.id);
    // Use the regular Goal PM send, including its attachment retry and draft recovery.
    await handleBotGoalCommand('botgoalpmsend',res.id,null,true);
    if (typeof loadBotWorkspace==='function') await loadBotWorkspace(true,{activeOnly:true});
  } catch (err) {
    toast(err?.message||VeecoCanvas.lang('发送失败，请重试','Could not send. Please retry.'));
  } finally {
    botGoalsState.createLoading=false;
    form.inert=false;
    form.removeAttribute('aria-busy');
    render();
  }
}

async function handleBotGoalCommand(cmd, key, el, firstTurn=false) {
  if (!cmd || !cmd.startsWith('botgoal')) return false;
  if (cmd === 'botgoalrepeat') return GoalReporting.repeat(key,el);
  if (cmd === 'botgoalreport') return GoalReporting.report(key);
  if (cmd === 'botgoalmeasure') {
    _bgtSyncNodeModalDraftFromDom();
    const draft=botGoalsState.addNodeDraft;
    draft.measure={...draft.measure,mode:key};
    render();return true;
  }
  if (cmd === 'botgoalcanvas') return VeecoCanvas.command(key, el);

  if (cmd === 'botgoalcheckin' || cmd === 'botgoalundo') {
    try {
      const day = el.dataset.day || el.closest('.bgt-weekly')?.querySelector('input[type=date]')?.value;
      const res = await api('/api/goal/action', {id: key, action: cmd === 'botgoalundo' ? 'undo_checkin' : 'checkin',
        day, revision: Number(el.dataset.revision)});
      _bgtStoreGoal(res.goal);
    } catch (err) {
      if (typeof toast === 'function') toast(err.message);
      await loadBotGoalDetail(key, {silent: true});
    } finally {
      if (typeof render === 'function') render();
    }
    return true;
  }

  if (cmd === 'botgoalopen') {
    const gid = String(key || el?.dataset?.key || '').trim();
    const nid = String(el?.dataset?.node || '').trim();
    openBotGoalTree(gid, { nodeId: nid, rpTab: 'feed' });
    return true;
  }

  if (cmd === 'botgoalback') {
    botGoalsState.switcherOpen = false;
    botGoalsState.moreMenuOpen = false;
    if (typeof botState !== 'undefined') {
      botState.rightMode = 'chat';
      botState.tab = 'goals';
    }
    if (typeof render === 'function') render();
    return true;
  }

  if (cmd === 'botgoalalldir') {
    botGoalsState.switcherOpen = false;
    botGoalsState.moreMenuOpen = false;
    if (typeof botState !== 'undefined') {
      botState.rightMode = 'chat';
      botState.tab = 'goals';
    }
    if (typeof render === 'function') render();
    return true;
  }

  if (cmd === 'botgoalgroupby') {
    botGoalsState.groupBy = key === 'owner' ? 'owner' : 'phase';
    if (typeof render === 'function') render();
    return true;
  }

  if (cmd === 'botgoaltogglerisk') {
    botGoalsState.highlightRisk = !botGoalsState.highlightRisk;
    if (typeof render === 'function') render();
    return true;
  }

  if (cmd === 'botgoaltogglebranch') {
    const gid = botGoalsState.activeGoalId;
    if (!gid || !key) return true;
    const ck = `${gid}:${key}`;
    botGoalsState.collapsedBranches[ck] = !botGoalsState.collapsedBranches[ck];
    if (typeof render === 'function') render();
    return true;
  }

  if (cmd === 'botgoalselectnode') {
    botGoalsState.panelOpen=true;
    const g=_bgtGetGoal(botGoalsState.activeGoalId);
    if(g)VeecoCanvas.state(g).quote=null;
    botGoalsState.selectedNodeId = String(key || '');
    botGoalsState.rpTab = 'node';
    if (typeof botState !== 'undefined' && typeof _botIsNarrow === 'function' && _botIsNarrow()) {
      botState.mobileRailOpen = true;
    }
    if (typeof render === 'function') render();
    return true;
  }

  if (cmd === 'botgoalrootclick') {
    const g=_bgtGetGoal(botGoalsState.activeGoalId);
    if(g)VeecoCanvas.state(g).quote=null;
    botGoalsState.panelOpen=true;
    botGoalsState.rpTab = 'feed';
    if (typeof render === 'function') render();
    return true;
  }

  if (cmd === 'botgoalrptab') {
    botGoalsState.panelOpen=true;
    botGoalsState.rpTab = ['feed', 'criteria', 'node'].includes(key) ? key : 'feed';
    if (typeof render === 'function') render();
    return true;
  }

  if (cmd === 'botgoaleval') {
    const gid = String(key || botGoalsState.activeGoalId || '').trim();
    if (!gid || botGoalsState.evaluatingGoalId === gid) return true;
    botGoalsState.evaluatingGoalId = gid;
    if (typeof render === 'function') render();
    try {
      const res = await api('/api/goal/evaluate', { id: gid });
      if (res?.state && typeof data !== 'undefined') data = res.state;
      if (res?.goal) _bgtStoreGoal(res.goal);
      const actMsg = res?.action === 'replanned'
        ? '发现未达标项，已自动追加补课任务并启动'
        : (res?.action === 'escalated'
          ? '存在未达标项且触达停机条件，已转入待拍板'
          : (res?.eval?.summary || '目标验收评估已完成'));
      if (typeof toast === 'function') toast(actMsg);
    } catch (err) {
      if (typeof toast === 'function') toast(err?.message || '目标评估失败');
    } finally {
      botGoalsState.evaluatingGoalId = '';
      if (typeof render === 'function') render();
    }
    return true;
  }

  if (cmd === 'botgoalcritpass' || cmd === 'botgoalcritreject') {
    const gid = String(el?.dataset?.goal || botGoalsState.activeGoalId || '').trim();
    const cid = String(el?.dataset?.cid || '').trim();
    const g = _bgtGetGoal(gid);
    if (!g || !cid) return true;
    const isPass = cmd === 'botgoalcritpass';
    try {
      const res = await api('/api/goal/criterion', {
        goal_id: gid,
        criterion_id: cid,
        action: isPass ? 'pass' : 'reject',
        revision: g.revision,
      });
      if (res?.goal) _bgtStoreGoal(res.goal);
      if (typeof loadBotWorkspace === 'function') await loadBotWorkspace(true, { activeOnly: true });
      if (typeof toast === 'function') toast(isPass ? '已确认该验收标准达标' : '已针对该条标准打回并启动精准补课');
      if (typeof render === 'function') render();
    } catch (err) {
      if (typeof toast === 'function') toast(err?.message || '更新验收标准失败');
    }
    return true;
  }

  if (cmd === 'botgoalopenproposal') {
    const gLine = String(el?.dataset?.line || botState?.line || 'personal').trim() || 'personal';
    const gTitle = String(el?.dataset?.title || '').trim();
    const gIntent = String(el?.dataset?.intent || gTitle || '').trim();
    if (!gIntent) return true;
    const gScope = gLine === 'personal' ? 'personal' : 'org';
    try {
      const ownerBotId = _bgtResolveCurrentOwnerBotId();
      const res = await api('/api/goal/launch', {
        line: gLine,
        scope: gScope,
        title: gTitle,
        brief: gIntent,
        mode: 'planning',
        milestones: [],
        criteria: [],
        phases: [],
        ...(ownerBotId ? { owner_bot_id: ownerBotId } : {}),
        request_id: _bgtReqId(),
      });
      if (res?.goal) _bgtStoreGoal(res.goal);
      if (typeof loadBotWorkspace === 'function') await loadBotWorkspace(true, { activeOnly: true });
      if (typeof refresh === 'function') await refresh(true);
      if (res?.id) await openBotGoalTree(res.id, { rpTab: 'feed' });
      if (typeof toast === 'function') toast('已立项，先和 Vixi 聊聊方案吧');
    } catch (err) {
      if (typeof toast === 'function') toast(err?.message || '立项失败');
    }
    return true;
  }

  if (cmd === 'botgoalswitchertoggle') {
    botGoalsState.switcherOpen = !botGoalsState.switcherOpen;
    botGoalsState.moreMenuOpen = false;
    if (typeof render === 'function') render();
    return true;
  }

  if (cmd === 'botgoalmoretoggle') {
    botGoalsState.moreMenuOpen = !botGoalsState.moreMenuOpen;
    botGoalsState.switcherOpen = false;
    if (typeof render === 'function') render();
    return true;
  }

  if (cmd === 'botgoalexpandapprovals') {
    botGoalsState.approvalsExpanded = !botGoalsState.approvalsExpanded;
    if (typeof render === 'function') render();
    return true;
  }

  if (cmd === 'botgoalzoom') {
    if (key === 'in') botGoalsState.zoom = Math.min(1.4, Number(((botGoalsState.zoom || 1) + 0.1).toFixed(2)));
    else if (key === 'out') botGoalsState.zoom = Math.max(0.6, Number(((botGoalsState.zoom || 1) - 0.1).toFixed(2)));
    else botGoalsState.zoom = 1;
    if (typeof render === 'function') render();
    return true;
  }

  if (cmd === 'botgoalasknode') {
    const title = String(key || '').trim();
    botGoalsState.rpTab = 'feed';
    botGoalsState.pmDraft = title ? `帮我看下「${title}」怎么推进最快` : '';
    if (typeof render === 'function') render();
    setTimeout(() => {
      const inp = document.querySelector('#agentForm[data-goal-id] #agentInput');
      if (inp) {
        inp.value = botGoalsState.pmDraft;
        inp.dispatchEvent(new Event('input',{bubbles:true}));
        inp.focus();
      }
    }, 20);
    return true;
  }

  if (cmd === 'botgoalapproval') {
    const gid = String(el?.dataset?.goal || botGoalsState.activeGoalId || '').trim();
    const apId = String(el?.dataset?.ap || '').trim();
    const op = String(el?.dataset?.op || 'confirm').trim();
    if (!gid || !apId) return true;
    const g = _bgtGetGoal(gid);
    try {
      const res = await api('/api/goal/approval', {
        goal_id: gid,
        approval_id: apId,
        action: op,
        revision: g?.revision,
      });
      if (res?.goal) _bgtStoreGoal(res.goal);
      if (typeof toast === 'function') {
        const ch = res?.delivery_channel || '';
        const fOk = res?.feishu_delivery?.delivered;
        const fCh = res?.feishu_delivery?.channel || '';
        const msg = op === 'confirm'
          ? (ch === 'team' ? '已通过团队通道确认并同步' : (ch === 'team_feishu' ? '已发出团队与飞书进度催办' : (fOk ? (fCh === 'lark_cli_user' ? '已通过个人飞书（lark-cli）发送提醒' : '已发送飞书催办提醒') : '已确认执行并记录到推进流')))
          : (op === 'manual' ? '已按你的选择处理' : '已处理');
        toast(msg);
      }
      if (typeof refresh === 'function') await refresh();
      if (typeof render === 'function') render();
    } catch (err) {
      if (typeof toast === 'function') toast(err?.message || '操作失败');
    }
    return true;
  }

  if (cmd === 'botgoaldraftplan') {
    const gid = String(key || botGoalsState.activeGoalId || '').trim();
    if (!gid || botGoalsState.pmBusy) return true;
    const g = _bgtGetGoal(gid);
    const exec = _bgtResolveActiveExec();
    botGoalsState.pmBusy = true;
    botGoalsState.pmBusyGoalId = gid;
    botGoalsState.draftingGoalId = gid;
    botGoalsState.pmPendingUserText = '请结合目前讨论帮我整理一版计划方案与验收标准';
    botGoalsState.pmBusySince = Date.now();
    if(VeecoCanvas.viewing(g)){
      VeecoCanvas.state(g).home=true;VeecoCanvas.state(g).section='chat';GoalChat.panel(false);
    }
    botGoalsState.rpTab = 'feed';
    _bgtSyncElapsedTimer();
    if (typeof render === 'function') render();
    try {
      const res = await GoalChat.send({
        goal_id: gid, auto_review: true,
        action: 'draft_plan',
        text: '请结合目前讨论和目标意图，先梳理一版结构化阶段与节点方案，并补齐可核验的验收标准。',
        revision: g?.revision,
        request_id: _bgtReqId(),
        ...exec,
      });
      if (!res) return true;
      if (res.goal) _bgtStoreGoal(res.goal);
      if (typeof loadBotWorkspace === 'function') await loadBotWorkspace(true, { activeOnly: true });
      if(res?.mutated&&botGoalsState.activeGoalId===gid&&VeecoCanvas.viewing(g)&&VeecoCanvas.state(g).home){
        botGoalsState.rpTab='guide';
      }
      if (typeof toast === 'function') toast(res?.mutated ? '已生成计划方案草案，可继续修改或定稿启动' : 'Vixi 已整理回复');
    } catch (err) {
      if (typeof toast === 'function') toast(err?.message || '生成方案草案失败');
    } finally {
      botGoalsState.pmBusy = false;
      botGoalsState.pmBusyGoalId = '';
      botGoalsState.draftingGoalId = '';
      botGoalsState.pmPendingUserText = '';
      botGoalsState.pmBusySince = 0;
      _bgtSyncElapsedTimer();
      if (typeof render === 'function') render();
      setTimeout(() => {
        const sc = document.getElementById('bgtRpFeedView');
        if (sc && botGoalsState.activeGoalId===gid && !sc.classList.contains('gchat-stream')) sc.scrollTop = sc.scrollHeight;
      }, 20);
    }
    return true;
  }

  if (cmd === 'botgoalquickprompt') {
    const prompt = String(el?.dataset?.prompt || '').trim();
    const inp = document.querySelector('#agentForm[data-goal-id] #agentInput');
    if (prompt) {
      if (inp?.value.trim() || getComposerAttBucket('agent',inp?.dataset.draftScope).items.length) {
        inp?.focus();
        toast(VeecoCanvas.lang('请先发送或移除当前草稿','Send or clear the current draft first'));
        return true;
      }
      if (inp) inp.value = prompt;
      return await handleBotGoalCommand('botgoalpmsend', '', inp || el);
    }
    inp?.focus();
    return true;
  }

  if (cmd === 'botgoalriskjump') {
    const nodeId = String(el?.dataset?.node || '').trim();
    const tab = String(el?.dataset?.tab || '').trim();
    const ask = el?.dataset?.ask === '1';
    if (nodeId) {
      botGoalsState.selectedNodeId = nodeId;
      botGoalsState.rpTab = 'node';
      if (typeof render === 'function') render();
      return true;
    }
    if (tab === 'criteria') {
      botGoalsState.rpTab = 'criteria';
      if (typeof render === 'function') render();
      return true;
    }
    if (ask) {
      const prompt = '请分析当前最主要卡点或逾期风险，并给出调整方案与下一步建议';
      botGoalsState.pmDraft = prompt;
      const inp = document.querySelector('#agentForm[data-goal-id] #agentInput');
      if (inp) {
        inp.value = prompt;
        inp.dispatchEvent(new Event('input',{bubbles:true}));
        inp.focus();
      } else if (typeof render === 'function') {
        render();
      }
      return true;
    }
    return true;
  }

  if (cmd === 'botgoalpmsend') {
    const gid = botGoalsState.activeGoalId;
    const inp = document.querySelector('#agentForm[data-goal-id] #agentInput');
    if (!gid || (key && key !== gid) || !inp || inp.form.dataset.goalId !== gid || botGoalsState.pmBusy) return true;
    const scope = inp.dataset.draftScope;
    const bucket = getComposerAttBucket('agent',scope);
    if (bucket.uploading) return true;
    const attachments = [...bucket.items];
    const text = appendComposerCtxToText(inp.value,'agent',scope).trim();
    if (!text && !attachments.length) return true;
    if (attachments.length > 3 || attachments.some(a=>!a.id || !isImageAttachment(a))) {
      toast(VeecoCanvas.lang('专项讨论每次可发送 1–3 张图片','Goal chat supports up to three images per turn'));return true;
    }
    const g = _bgtGetGoal(gid);
    if (!g || inp.form.dataset.goalLine !== g.line) return true;
    const exec = _bgtResolveActiveExec();
    const wasNode = botGoalsState.rpTab==='node';
    const draft = inp.value;
    const ids = attachments.map(a=>a.id);
    const v=VeecoCanvas.state(g);
    const canvas=VeecoCanvas.viewing(g);
    const quote=v.quote;
    if(quote&&quote.version!==g.chat_map?.version){
      toast(VeecoCanvas.lang('方案已更新，请重新引用','The plan changed. Select the step again.'));return true;
    }
    const focus=quote?{focus_id:quote.id,focus_kind:quote.kind,focus_version:quote.version}:
      canvas&&!v.home?{focus_id:v.task||v.focus,focus_kind:v.task?'task':'group'}:
      !canvas&&wasNode&&botGoalsState.selectedNodeId?{focus_id:botGoalsState.selectedNodeId,focus_kind:'task'}:{};
    const signature = JSON.stringify([text,ids,focus]);
    const retry = botGoalsState.pmRetries.get(gid);
    const requestId = retry?.signature === signature ? retry.requestId : _bgtReqId();
    const first = firstTurn || (retry?.signature === signature && retry.first);
    let delivered = false;
    const context = getComposerCtxItems('agent',scope).slice();
    botGoalsState.pmBusy = true;
    botGoalsState.pmBusyGoalId = gid;
    botGoalsState.pmPendingUserText = text;
    botGoalsState.pmPendingAttachments = attachments;
    botGoalsState.pmQuote=quote;
    if(quote)v.quote=null;
    if(canvas){
      v.home=true;v.section='chat';v.followChat=true;
      GoalChat.panel(false);
    }else GoalChat.panel(true);
    botGoalsState.pmBusySince = Date.now();
    clearAgentScopeDraft(scope);
    clearComposerAttachments('agent',scope);
    clearComposerCtxItems('agent',scope);
    inp.value = '';
    syncKbMentionBackdrop(inp);
    syncComposerTextareaHeight(inp,{keepScrollPinned:false});
    botGoalsState.rpTab = 'feed';
    _bgtSyncElapsedTimer();
    if (typeof render === 'function') render();
    setTimeout(() => {
      const sc = document.getElementById('bgtRpFeedView');
      if (sc && botGoalsState.activeGoalId===gid && !sc.classList.contains('gchat-stream')) sc.scrollTop = sc.scrollHeight;
    }, 20);
    try {
      const res = await GoalChat.send({
        goal_id: gid, auto_review: true,
        ...(first ? {action:'draft_plan'} : {}),
        text, attachment_ids: ids, locale: globalThis.ApliotI18n?.getLocale(),
        ...focus,
        revision: g?.revision,
        request_id: requestId,
        ...exec,
      }, {timeoutMs: 360000});
      if(!res)return true;
      delivered = true;
      botGoalsState.pmRetries.delete(gid);
      if (res?.goal) _bgtStoreGoal(res.goal);
      if (res?.operation === 'append_workflow') VeecoCanvas.state(g).auto=true;
      if (res?.goal?.canvas_proposal?.milestones && botGoalsState.activeGoalId === gid) botGoalsState.rpTab = 'guide';
      if (res?.mutated || res?.dispatched_task_id) {
        if (typeof loadBotWorkspace === 'function') await loadBotWorkspace(true, { activeOnly: true });
        if (typeof refresh === 'function') await refresh(true);
      }
    } catch (err) {
      if (delivered) {
        toast(VeecoCanvas.lang('已发送，刷新专项失败','Message sent. Could not refresh the goal.'));
        return true;
      }
      if(quote&&!v.quote)v.quote=quote;
      botGoalsState.pmRetries.set(gid,{signature,requestId,first});
      const restored = [draft,loadAgentScopeDraft(scope)].filter(Boolean).join('\n');
      saveAgentScopeDraft(scope,restored);
      for (const att of attachments) addComposerAttachment('agent',att,scope,g.line);
      for (const item of context) addComposerCtxItem('agent',item,scope);
      const current = document.getElementById('agentInput');
      if (current?.dataset.draftScope === scope) {
        current.value = restored;
        syncKbMentionBackdrop(current);
        syncComposerTextareaHeight(current,{keepScrollPinned:false});
      }
      if (err.status===409) await loadBotGoalDetail(gid,{silent:true});
      if (typeof toast === 'function') toast(err?.message || '发送失败');
    } finally {
      botGoalsState.pmBusy = false;
      botGoalsState.pmBusyGoalId = '';
      botGoalsState.draftingGoalId = '';
      botGoalsState.pmPendingUserText = '';
      botGoalsState.pmPendingAttachments = [];
      botGoalsState.pmQuote=null;
      botGoalsState.pmBusySince = 0;
      _bgtSyncElapsedTimer();
      if (typeof render === 'function') render();
      setTimeout(() => {
        const sc = document.getElementById('bgtRpFeedView');
        if (sc && botGoalsState.activeGoalId===gid && !sc.classList.contains('gchat-stream')) sc.scrollTop = sc.scrollHeight;
      }, 20);
    }
    return true;
  }

  if (cmd === 'botgoaltogglescope') {
    const gid = String(key || botGoalsState.activeGoalId || '').trim();
    const g = _bgtGetGoal(gid);
    if (!g) return true;
    botGoalsState.moreMenuOpen = false;
    const nextScope = g.scope === 'org' ? 'personal' : 'org';
    try {
      const res = await api('/api/goal/update', { id: gid, scope: nextScope, revision: g.revision });
      if (res?.goal) _bgtStoreGoal(res.goal);
      if (typeof toast === 'function') toast(`已切换为${nextScope === 'org' ? '团队专项' : '个人专项'}`);
      if (typeof render === 'function') render();
    } catch (err) {
      if (typeof toast === 'function') toast(err?.message || '更新归属失败');
    }
    return true;
  }

  if (cmd === 'botgoalcompletedtoggle') {
    botGoalsState.completedOpen = !botGoalsState.completedOpen;
    if (typeof render === 'function') render();
    return true;
  }

  if (cmd === 'botgoalact' || cmd === 'botgoaldeleteconfirm') {
    const confirming = cmd === 'botgoaldeleteconfirm';
    const gid = String(key || botGoalsState.activeGoalId || '').trim();
    const act = confirming ? 'delete' : String(el?.dataset?.act || '').trim();
    const g = _bgtGetGoal(gid);
    if (!g || !act) return true;
    if (act === 'delete') {
      const {lang} = VeecoCanvas;
      if (!key || !Number.isInteger(g.revision)) return true;
      if (!confirming) {
        const kind = g.scope==='org' ? lang('删除团队专项？','Delete team goal?') : lang('删除个人专项？','Delete personal goal?');
        show(kind,
          `<strong class="bgt-delete-title">${_bgtEsc(g.title)}</strong>
          <div class="bgt-delete-note">${g.weekly ? lang('专项和打卡记录将被永久删除。','The goal and check-ins will be permanently deleted.')
            : lang('方案、专项讨论和试跑记录将被永久删除。','The plan, discussion and trial records will be permanently deleted.')}</div>
          ${!g.weekly?`<div class="bgt-delete-note">${lang('已创建的任务将保留为独立任务，运行中的任务不会停止。','Created tasks stay independent. Running tasks will continue.')}</div>`:''}
          <div class="modal-actions">
            <button type="button" class="btn-ghost" data-close-modal="1" autofocus>${lang('取消','Cancel')}</button>
            <button type="button" class="btn-danger" data-cmd="botgoaldeleteconfirm" data-key="${_bgtEsc(gid)}" data-revision="${Number(g.revision)}">${lang('确认删除','Delete goal')}</button>
          </div>`, {compact:true});
        return true;
      }
      if (!el?.closest('#modal[open]') || el.dataset.key !== gid) return true;
      if (Number(el.dataset.revision) !== g.revision) {
        close();
        toast(lang('专项已更新，请重新核对后删除。','Goal updated. Review it before deleting.'));
        return true;
      }
    }
    if (act === 'finalize' && botGoalsState.finalizingGoalId === gid) return true;
    botGoalsState.moreMenuOpen = false;
    if (act === 'finalize') {
      botGoalsState.finalizingGoalId = gid;
      if (typeof render === 'function') render();
    }
    try {
      const res = await api('/api/goal/action', { id: gid, action: act, revision: g.revision });
      if (res?.goal) _bgtStoreGoal(res.goal);
      if (act === 'delete') {
        if (res?.deleted !== gid) throw Error(VeecoCanvas.lang('未确认删除结果，请刷新核对','Refresh to check deletion'));
        if (el.isConnected && el.closest('#modal[open]')) close();
        delete botGoalsState.detailById[gid];
        botGoalsState.pmRetries.delete(gid);
        data.goals = data.goals.filter(item => item.id !== gid);
        const scope = 'bot:goal:' + gid;
        clearAgentScopeDraft(scope);
        clearComposerAttachments('agent', scope);
        clearComposerCtxItems('agent', scope);
        try { localStorage.removeItem('goal.chains.v1.'+gid); } catch {}
      }
      if (act === 'archive' || act === 'delete') {
        if (typeof botState !== 'undefined' && botState.rightMode === 'goal' && botGoalsState.activeGoalId === gid) {
          botState.rightMode = 'chat';
          botState.tab = 'goals';
        }
      }
      if (act === 'delete' && botGoalsState.activeGoalId === gid) {
        botGoalsState.activeGoalId = '';
        botGoalsState.selectedNodeId = '';
        botGoalsState.pmDraft = '';
      }
      if (act === 'finalize' || act === 'complete' || act === 'reactivate' || act === 'archive' || act === 'delete') {
        if (typeof loadBotWorkspace === 'function') await loadBotWorkspace(true, { activeOnly: true });
        if (typeof refresh === 'function') await refresh(true);
      }
      const labels = {
        finalize: '方案已定稿并启动推进',
        pause: '已暂停专项推进',
        resume: '已恢复专项推进',
        complete: '已验收达成，已移入「已达成」并归档关联待验收',
        reactivate: '已恢复为推进中专项',
        archive: '已归档专项',
        delete: VeecoCanvas.lang('已删除专项','Goal deleted'),
      };
      if (typeof toast === 'function') toast(labels[act] || '已更新');
      if (typeof render === 'function') render();
    } catch (err) {
      if (confirming && el.isConnected && el.closest('#modal[open]')) close();
      if (typeof toast === 'function') toast(err?.message || '专项操作失败');
    } finally {
      if (act === 'finalize') {
        botGoalsState.finalizingGoalId = '';
        if (typeof render === 'function') render();
      }
    }
    return true;
  }

  if (cmd === 'botgoalnodeverify') {
    const gid = String(el?.dataset?.goal || botGoalsState.activeGoalId || '').trim();
    const mid = String(el?.dataset?.matter || '').trim();
    const rev = Number(el?.dataset?.rev || 0) || undefined;
    if (!mid) return true;
    try {
      await api(`/api/bot/matters/${encodeURIComponent(mid)}/action`, { action: 'accept', revision: rev });
      if (gid) await loadBotGoalDetail(gid, { silent: true });
      if (typeof loadBotWorkspace === 'function') await loadBotWorkspace(true, { activeOnly: true });
      if (typeof refresh === 'function') await refresh(true);
      if (typeof toast === 'function') toast('已验收通过并归档');
      if (typeof render === 'function') render();
    } catch (err) {
      if (typeof toast === 'function') toast(err?.message || '验收操作失败');
    }
    return true;
  }

  if (cmd === 'botgoalnodetoggle' || cmd === 'botgoalnodeundo' || cmd === 'botgoalnodedone' || cmd === 'botgoalnodelaunch' || cmd === 'botgoalnodedelegate' || cmd === 'botgoalnodenudge') {
    const gid = String(el?.dataset?.goal || botGoalsState.activeGoalId || '').trim();
    const nid = String(el?.dataset?.node || botGoalsState.selectedNodeId || '').trim();
    const g = _bgtGetGoal(gid);
    if (!g || !nid) return true;
    try {
      const nextSt = cmd === 'botgoalnodeundo'
        ? 'pending'
        : (cmd === 'botgoalnodetoggle'
          ? (String(el?.dataset?.next || 'done') === 'pending' ? 'pending' : 'done')
          : 'done');
      const payload = (cmd === 'botgoalnodedone' || cmd === 'botgoalnodeundo' || cmd === 'botgoalnodetoggle')
        ? { goal_id: gid, node_id: nid, status: nextSt, progress: nextSt === 'done' ? 100 : 0, revision: g.revision }
        : (cmd === 'botgoalnodedelegate'
          ? { goal_id: gid, node_id: nid, delegate_now: true, revision: g.revision }
          : (cmd === 'botgoalnodenudge'
            ? { goal_id: gid, node_id: nid, nudge_now: true, revision: g.revision }
            : { goal_id: gid, node_id: nid, launch_task: true, revision: g.revision }));
      const res = await api('/api/goal/node/update', payload);
      if (res?.goal) _bgtStoreGoal(res.goal);
      if (typeof toast === 'function') {
        const labels = {
          botgoalnodedone: '已验收完成该节点',
          botgoalnodeundo: '已取消该节点完成状态',
          botgoalnodetoggle: nextSt === 'done' ? '已验收完成该节点' : '已取消该节点完成状态',
          botgoalnodelaunch: '已启动本地任务',
          botgoalnodedelegate: '已发起跨人委派并同步至团队/飞书',
          botgoalnodenudge: res?.feishu_delivery?.delivered
            ? (res?.feishu_delivery?.channel === 'lark_cli_user' ? '已通过个人飞书（lark-cli）发送提醒' : '已发送飞书催办提醒')
            : '已通过团队通道发送催办提醒',
        };
        toast(labels[cmd] || '已更新节点');
      }
      if (typeof loadBotWorkspace === 'function') await loadBotWorkspace(true, { activeOnly: true });
      if (typeof refresh === 'function') await refresh(true);
      if (typeof render === 'function') render();
    } catch (err) {
      if (typeof toast === 'function') toast(err?.message || '更新节点失败');
    }
    return true;
  }

  if (cmd === 'botgoaldelegverify') {
    const gid = String(el?.dataset?.goal || botGoalsState.activeGoalId || '').trim();
    const delegId = String(el?.dataset?.deleg || '').trim();
    const decision = String(el?.dataset?.dec || 'complete').trim();
    if (!delegId) return true;
    try {
      await api('/api/team/delegations/verify', { id: delegId, decision });
      if (gid) await loadBotGoalDetail(gid, { silent: true });
      if (typeof refresh === 'function') await refresh();
      if (typeof toast === 'function') toast(decision === 'complete' ? '已验收通过，节点完成并自动解锁下游' : '已退回修改并通知对方');
      if (typeof render === 'function') render();
    } catch (err) {
      if (typeof toast === 'function') toast(err?.message || '验收操作失败');
    }
    return true;
  }

  if (cmd === 'botgoalrunprompt') {
    const gid = String(el?.dataset?.goal || botGoalsState.activeGoalId || '').trim();
    const nid = String(el?.dataset?.node || '').trim();
    const op = String(el?.dataset?.op || 'add_batch').trim();
    const runKey = String(el?.dataset?.run || '').trim();
    if (!gid || !nid) return true;
    botGoalsState.runPrompt = { goalId: gid, nodeId: nid, op, runKey };
    if (typeof render === 'function') render();
    requestAnimationFrame(() => document.getElementById(op === 'add_batch' ? 'bgtRunLabel' : 'bgtRunReason')?.focus());
    return true;
  }

  if (cmd === 'botgoalruncancel') {
    botGoalsState.runPrompt = null;
    if (typeof render === 'function') render();
    return true;
  }

  if (cmd === 'botgoalrunsubmit' || cmd === 'botgoalrunop') {
    const rp = cmd === 'botgoalrunsubmit' ? botGoalsState.runPrompt : null;
    const gid = String(rp?.goalId || el?.dataset?.goal || botGoalsState.activeGoalId || '').trim();
    const nid = String(rp?.nodeId || el?.dataset?.node || '').trim();
    const op = String(rp?.op || el?.dataset?.op || '').trim();
    const runKey = String(rp?.runKey || el?.dataset?.run || '').trim();
    const g = _bgtGetGoal(gid);
    if (!g || !nid || !op || botGoalsState.runBusy) return true;
    const payload = { goal_id: gid, node_id: nid, revision: g.revision };
    if (op === 'complete_me') {
      payload.run_key = runKey;
      payload.status = 'done';
    } else if (op === 'add_batch') {
      payload.op = 'add_batch';
      const lbl = String(document.getElementById('bgtRunLabel')?.value || '').trim();
      const amtRaw = String(document.getElementById('bgtRunAmount')?.value || '').trim();
      if (lbl) payload.label = lbl;
      if (amtRaw !== '') payload.amount = Number(amtRaw);
    } else if (op === 'redo_run') {
      const reason = String(document.getElementById('bgtRunReason')?.value || '').trim();
      if (!reason) {
        if (typeof toast === 'function') toast('请填写重做原因');
        document.getElementById('bgtRunReason')?.focus();
        return true;
      }
      payload.op = 'redo_run';
      payload.run_key = runKey;
      payload.reason = reason;
    } else {
      payload.op = op;
      if (runKey) payload.run_key = runKey;
    }
    botGoalsState.runBusy = true;
    if (typeof render === 'function') render();
    try {
      const res = await api('/api/goal/node/update', payload);
      if (cmd === 'botgoalrunsubmit') botGoalsState.runPrompt = null;
      if (res?.goal) _bgtStoreGoal(res.goal);
      if (typeof loadBotWorkspace === 'function') await loadBotWorkspace(true, { activeOnly: true });
      if (typeof refresh === 'function') await refresh(true);
      if (typeof toast === 'function') {
        const msgMap = { add_batch: '已新增批次并启动', close_source: '已关闭新增批次', trigger_window: '已触发汇总窗口', redo_run: '已发起重做并作废下游对应批', complete_me: '已确认完成该批次' };
        toast(msgMap[op] || '批次已更新');
      }
    } catch (err) {
      if (typeof toast === 'function') toast(err?.message || '批次操作失败');
      if (gid) await loadBotGoalDetail(gid, { silent: true });
    } finally {
      botGoalsState.runBusy = false;
      if (typeof render === 'function') render();
    }
    return true;
  }

  if (cmd === 'botgoalopencreate' || cmd === 'botgoalcanvascreate') {
    if (cmd === 'botgoalopencreate' && botGoalsState.createModalOpen && botGoalsState.createDraft.canvas) {
      if (botGoalsState.createLoading || botGoalsState.pmBusy) return true;
      const draft = botGoalsState.createDraft;
      draft.intent = document.getElementById('agentInput')?.value || '';
      draft.scope = draft.line === 'personal' ? 'personal' : 'org';
      draft.canvas = false;
      render();
      document.getElementById('bgtCreateIntentInput')?.focus();
      return true;
    }
    const requestedScope = String(el?.dataset?.scope || '').trim();
    const curRailLine = (typeof botState !== 'undefined' && String(botState.line || '').trim()) || '';
    const allLines = (typeof data !== 'undefined' && Array.isArray(data?.lines)) ? data.lines : [];
    let defaultLine = curRailLine || 'personal';
    if (!curRailLine && requestedScope === 'org') {
      const firstProjectLine = allLines.find(l => l && l.id && l.id !== 'personal');
      if (firstProjectLine) defaultLine = String(firstProjectLine.id);
    }
    const defaultScope = (requestedScope === 'personal' || requestedScope === 'org')
      ? requestedScope
      : (defaultLine === 'personal' ? 'personal' : 'org');
    botGoalsState.createDraft = {
      canvas: cmd === 'botgoalcanvascreate',
      intent: '',
      line: defaultLine,
      scope: defaultScope,
      due: '',
    };
    botGoalsState.createModalOpen = true;
    if (typeof render === 'function') render();
    setTimeout(() => document.getElementById(cmd==='botgoalcanvascreate'?'agentInput':'bgtCreateIntentInput')?.focus(), 20);
    return true;
  }

  if (cmd === 'botgoalclosecreate') {
    if(botGoalsState.createLoading)return true;
    botGoalsState.createModalOpen = false;
    botGoalsState.createLoading = false;
    if (typeof render === 'function') render();
    return true;
  }

  if (cmd === 'botgoalcreatescope') {
    _bgtSyncCreateModalDraftFromDom();
    const nextScope = key === 'org' ? 'org' : 'personal';
    botGoalsState.createDraft.scope = nextScope;
    if (nextScope === 'org' && (!botGoalsState.createDraft.line || botGoalsState.createDraft.line === 'personal')) {
      const allLines = (typeof data !== 'undefined' && Array.isArray(data?.lines)) ? data.lines : [];
      const firstProjectLine = allLines.find(l => l && l.id && l.id !== 'personal');
      if (firstProjectLine) botGoalsState.createDraft.line = String(firstProjectLine.id);
    }
    if (typeof render === 'function') render();
    return true;
  }

  if (cmd === 'botgoalproposesubmit' || cmd === 'botgoalnewcanvas') {
    if (botGoalsState.createLoading) return true;
    const intentEl = document.getElementById('bgtCreateIntentInput');
    const dueEl = document.getElementById('bgtCreateDueInput');
    const lineEl = document.getElementById('bgtCreateLinePicker');
    const intent = String(intentEl ? intentEl.value : botGoalsState.createDraft.intent || '').trim();
    const targetLine = String(lineEl ? lineEl.value : botGoalsState.createDraft.line || 'personal').trim() || 'personal';
    const due = String(dueEl ? dueEl.value : botGoalsState.createDraft.due || '').trim();
    const scope = cmd === 'botgoalnewcanvas' ? 'personal' : botGoalsState.createDraft.scope || (targetLine === 'personal' ? 'personal' : 'org');
    if (!intent) {
      if (typeof toast === 'function') toast('请先输入专项描述');
      intentEl?.focus();
      return true;
    }
    const countInput = document.getElementById('bgtWeeklyTarget');
    if (countInput && !countInput.reportValidity()) return true;
    const canvas = cmd === 'botgoalnewcanvas';
    if (canvas && Number(countInput?.value)) {
      toast(VeecoCanvas.lang('画布专项不使用每周打卡次数，请先清空次数','Clear the weekly count to create a canvas'));
      return true;
    }
    const weeklyTarget = (countInput?.value && Number(countInput.value) > 0) ? Number(countInput.value) : undefined;
    botGoalsState.createLoading = true;
    if (typeof render === 'function') render();
    try {
      const ownerBotId = _bgtResolveCurrentOwnerBotId();
      const payload = weeklyTarget
        ? { line: targetLine, scope, title: intent, due, weekly_target: weeklyTarget, mode: 'active', milestones: [], ...(ownerBotId ? { owner_bot_id: ownerBotId } : {}), request_id: _bgtReqId() }
        : { line: targetLine, scope, canvas, title: '', brief: intent, due, mode: 'planning', milestones: [], criteria: [], phases: [], ...(ownerBotId ? { owner_bot_id: ownerBotId } : {}), request_id: _bgtReqId() };
      const res = await api('/api/goal/launch', payload);
      botGoalsState.createModalOpen = false;
      botGoalsState.createLoading = false;
      botGoalsState.inlineProposal = null;
      botGoalsState.createDraft = { intent: '', line: targetLine, scope, due: '' };
      if (res?.goal) _bgtStoreGoal(res.goal);
      if (typeof loadBotWorkspace === 'function') await loadBotWorkspace(true, { activeOnly: true });
      if (typeof refresh === 'function') await refresh(true);
      if (weeklyTarget || res?.goal?.weekly) {
        if (typeof botState !== 'undefined') {
          botState.rightMode = 'chat';
          botState.tab = 'goals';
        }
        if (typeof toast === 'function') toast('已创建每周打卡专项');
      } else if (res?.id) {
        await openBotGoalTree(res.id, { rpTab: 'feed' });
        if (canvas && res.goal?.canvas) {
          if (botGoalsState.activeGoalId === res.id) {
            await handleBotGoalCommand('botgoaldraftplan', res.id);
          }
          return true;
        }
        if (typeof toast === 'function') toast('已立项！先和 Vixi 聊聊方案，聊满意后再定稿启动');
      }
      if (typeof render === 'function') render();
    } catch (err) {
      botGoalsState.createLoading = false;
      if (typeof toast === 'function') toast(err?.message || '立项失败');
      if (typeof render === 'function') render();
    }
    return true;
  }

  if (cmd === 'botgoalproposalcancel') {
    botGoalsState.inlineProposal = null;
    if (typeof render === 'function') render();
    return true;
  }

  if (cmd === 'botgoalproposalconfirm') {
    const wrap = botGoalsState.inlineProposal;
    if (!wrap || !wrap.proposal || wrap.launching) return true;
    wrap.launching = true;
    if (typeof render === 'function') render();
    const p = wrap.proposal;
    try {
      const ownerBotId = _bgtResolveCurrentOwnerBotId();
      const res = await api('/api/goal/launch', {
        line: p.line || wrap.line || 'personal',
        title: p.title,
        weekly_target: p.weekly_target,
        scope: p.scope || wrap.scope || 'personal',
        summary: p.summary,
        phases: p.phases,
        report_schedule: p.report_schedule,
        criteria: p.criteria,
        boundaries: p.boundaries,
        questions: p.questions,
        milestones: p.milestones,
        due: p.due || wrap.due || '',
        autonomy: 'auto',
        ...(ownerBotId ? { owner_bot_id: ownerBotId } : {}),
        request_id: wrap.requestId || (wrap.requestId = crypto.randomUUID()),
      });
      botGoalsState.inlineProposal = null;
      if (res?.goal) _bgtStoreGoal(res.goal);
      if (typeof refresh === 'function') await refresh();
      if (typeof toast === 'function') toast(res.goal?.weekly ? '已开始跟踪，完成后可记录一次' : '专项已立项并启动首批本地任务');
      if (res?.id) openBotGoalTree(res.id, { rpTab: 'feed' });
    } catch (err) {
      wrap.launching = false;
      if (typeof toast === 'function') toast(err?.message || '专项立项失败');
      if (typeof render === 'function') render();
    }
    return true;
  }

  if (cmd === 'botgoaladdnodeopen') {
    const g = _bgtGetGoal(key || botGoalsState.activeGoalId);
    botGoalsState.moreMenuOpen = false;
    botGoalsState.editingNodeId = '';
    const phases = Array.isArray(g?.phases) && g.phases.length ? g.phases : [{ id: 'p1', title: '阶段 1 · 核心推进' }];
    botGoalsState.addNodeDraft = {
      title: '',
      body: '',
      phase_id: phases.find(p=>p.id===el?.dataset?.phaseId)?.id || phases[phases.length - 1].id,
      owner_type: 'agent',
      owner_label: '',
      owner_target: '',
      due: '',
      deps: [],
      launch_now: false,
    };
    botGoalsState.addNodeModalOpen = true;
    if (typeof render === 'function') render();
    setTimeout(() => document.getElementById('bgtAddNodeTitleInput')?.focus(), 20);
    return true;
  }

  if (cmd === 'botgoaleditnodeopen') {
    const gid = String(el?.dataset?.goal || botGoalsState.activeGoalId || '').trim();
    const nid = String(el?.dataset?.node || botGoalsState.selectedNodeId || '').trim();
    const g = _bgtGetGoal(gid);
    const node = (Array.isArray(g?.nodes) ? g.nodes : []).find(n => n.id === nid);
    if (!g || !node) return true;
    botGoalsState.moreMenuOpen = false;
    botGoalsState.editingNodeId = node.id;
    const ownerTarget = node.owner_member_id
      ? `member:${node.owner_member_id}`
      : (node.owner_capability ? `cap:${node.owner_capability}` : '');
    botGoalsState.addNodeDraft = {
      title: String(node.title || ''),
      measure: {...(node.progress_plan||{mode:'auto'})},
      body: String(node.body || ''),
      phase_id: String(node.phase_id || (g.phases?.[0]?.id) || 'p1'),
      owner_type: ['agent', 'me', 'external'].includes(node.owner_type) ? node.owner_type : 'agent',
      owner_label: String(node.owner_label || ''),
      owner_target: ownerTarget,
      due: String(node.due || ''),
      deps: Array.isArray(node.deps) ? node.deps.slice() : [],
      launch_now: false,
    };
    botGoalsState.addNodeModalOpen = true;
    if (typeof render === 'function') render();
    setTimeout(() => document.getElementById('bgtAddNodeTitleInput')?.focus(), 20);
    return true;
  }

  if (cmd === 'botgoaladdnodeclose') {
    botGoalsState.addNodeModalOpen = false;
    botGoalsState.addNodeBusy = false;
    botGoalsState.editingNodeId = '';
    if (typeof render === 'function') render();
    return true;
  }

  if (cmd === 'botgoalnodedeptoggle') {
    _bgtSyncNodeModalDraftFromDom();
    const depId = String(key || '').trim();
    if (!depId) return true;
    const curDeps = Array.isArray(botGoalsState.addNodeDraft.deps) ? botGoalsState.addNodeDraft.deps.slice() : [];
    const idx = curDeps.indexOf(depId);
    if (idx >= 0) curDeps.splice(idx, 1);
    else if (curDeps.length >= 8) {
      toast(VeecoCanvas.lang('每项任务最多 8 个前置，请拆分汇总任务','Up to 8 prerequisites. Split the join into steps.'));
      return true;
    } else curDeps.push(depId);
    botGoalsState.addNodeDraft.deps = curDeps;
    if (typeof render === 'function') render();
    return true;
  }

  if (cmd === 'botgoalnodeowner') {
    _bgtSyncNodeModalDraftFromDom();
    const prevType = botGoalsState.addNodeDraft.owner_type || 'agent';
    const nextType = ['agent', 'me', 'external'].includes(key) ? key : 'agent';
    const draft = botGoalsState.addNodeDraft;
    if (prevType !== nextType) {
      draft.labelsByType ||= {};
      draft.labelsByType[prevType] = draft.owner_label || '';
      draft.owner_label = draft.labelsByType[nextType] || '';
      draft.owner_type = nextType;
      if (nextType !== 'external') draft.owner_target = '';
      const ownerInput = document.getElementById('bgtAddNodeOwnerInput');
      if (ownerInput) ownerInput.value = draft.owner_label;
    }
    if (typeof render === 'function') render();
    return true;
  }

  if (cmd === 'botgoaladdnodesubmit') {
    const gid = botGoalsState.activeGoalId;
    const g = _bgtGetGoal(gid);
    if (!g || botGoalsState.addNodeBusy) return true;
    _bgtSyncNodeModalDraftFromDom();
    const titleEl = document.getElementById('bgtAddNodeTitleInput');
    const title = String(botGoalsState.addNodeDraft.title || '').trim();
    if (!title) {
      if (typeof toast === 'function') toast('请输入任务名称');
      titleEl?.focus();
      return true;
    }
    const deps = Array.isArray(botGoalsState.addNodeDraft.deps)
      ? botGoalsState.addNodeDraft.deps.map(x => String(x || '').trim()).filter(Boolean)
      : [];
    const ownerType = ['agent', 'me', 'external'].includes(botGoalsState.addNodeDraft.owner_type)
      ? botGoalsState.addNodeDraft.owner_type
      : 'agent';
    const targetVal = ownerType === 'external' ? String(botGoalsState.addNodeDraft.owner_target || '').trim() : '';
    let ownerMemberId = '';
    let ownerCapability = '';
    let ownerFeishuOpenId = '';
    let ownerLabel = String(botGoalsState.addNodeDraft.owner_label || '').trim();
    const nodeTeamCtx = _bgtTeamContextForLine(g.line);
    if (ownerType === 'external' && targetVal.startsWith('member:')) {
      ownerMemberId = targetVal.slice('member:'.length);
      const matched = nodeTeamCtx.members.find(m => m.id === ownerMemberId);
      if (matched) {
        if (!ownerLabel) {
          const suffix = matched.member_kind === 'feishu_virtual' ? '·飞书' : '·团队';
          ownerLabel = `${matched.display_name || matched.title || ''}${suffix}`;
        }
        ownerFeishuOpenId = String(matched.external_identity?.feishu_open_id || '');
      }
    } else if (ownerType === 'external' && targetVal.startsWith('cap:')) {
      ownerCapability = targetVal.slice('cap:'.length);
      const cap = nodeTeamCtx.capabilities.find(c => c.slug === ownerCapability);
      if (!ownerLabel && cap) ownerLabel = `#${cap.title || cap.slug}`;
    }
    const editingId = String(botGoalsState.editingNodeId || '').trim();
    botGoalsState.addNodeBusy = true;
    if (typeof render === 'function') render();
    try {
      const payload = {
        goal_id: gid,
        title,
        body: String(botGoalsState.addNodeDraft.body || '').trim(),
        ...(g.status==='planning'?{progress_plan:GoalReporting.serialize(botGoalsState.addNodeDraft)}:{}),
        phase_id: String(botGoalsState.addNodeDraft.phase_id || '').trim(),
        owner_type: botGoalsState.addNodeDraft.owner_type || 'agent',
        owner_label: ownerLabel,
        owner_member_id: ownerMemberId,
        owner_capability: ownerCapability,
        owner_feishu_open_id: ownerFeishuOpenId,
        due: String(botGoalsState.addNodeDraft.due || '').trim(),
        deps,
        revision: g.revision,
      };
      if (g.canvas && botGoalsState.addNodeDraft.newMatter?.trim()) {
        payload.phase_title = botGoalsState.addNodeDraft.newMatter.trim();
        payload.phase_id = 'p_' + _bgtReqId().replace(/-/g,'').slice(-16);
      }
      const res = editingId
        ? await api('/api/goal/node/update', { ...payload, node_id: editingId })
        : await api('/api/goal/node/create', payload);
      botGoalsState.addNodeModalOpen = false;
      botGoalsState.addNodeBusy = false;
      botGoalsState.editingNodeId = '';
      if (res?.goal) { _bgtStoreGoal(res.goal); GoalChat.checkEdits(res.goal); }
      if (VeecoCanvas.viewing(g)) {
        const view = VeecoCanvas.state(g);
        view.task = editingId || res.node_id || '';
        view.focus = ''; view.from = ''; view.filter = 'all';
        botGoalsState.rpTab = 'tasks';
      } else if (editingId) {
        botGoalsState.selectedNodeId = editingId;
        botGoalsState.rpTab = 'node';
      } else if (res?.node_id) {
        botGoalsState.selectedNodeId = res.node_id;
        botGoalsState.rpTab = 'node';
      }
      if (typeof loadBotWorkspace === 'function') await loadBotWorkspace(true, { activeOnly: true });
      if (typeof toast === 'function') toast(editingId ? '已更新任务节点' : '已添加任务节点到树图');
      if (typeof render === 'function') render();
    } catch (err) {
      botGoalsState.addNodeBusy = false;
      if (typeof toast === 'function') toast(err?.message || (editingId ? '更新节点失败' : '添加节点失败'));
      if (typeof render === 'function') render();
    }
    return true;
  }

  if (cmd === 'botgoaldeletenode') {
    const gid = String(el?.dataset?.goal || botGoalsState.activeGoalId || '').trim();
    const nid = String(el?.dataset?.node || botGoalsState.selectedNodeId || '').trim();
    const g = _bgtGetGoal(gid);
    if (!gid || !nid || !g || botGoalsState.deletingNodeId === nid) return true;
    botGoalsState.deletingNodeId = nid;
    if (typeof render === 'function') render();
    try {
      const res = await api('/api/goal/node/delete', {
        goal_id: gid,
        node_id: nid,
        revision: g.revision,
      });
      if (res?.goal) { _bgtStoreGoal(res.goal); GoalChat.checkEdits(res.goal); }
      const nextNodes = Array.isArray(res?.goal?.nodes) ? res.goal.nodes : [];
      if (botGoalsState.selectedNodeId === nid) {
        botGoalsState.selectedNodeId = nextNodes[0]?.id || '';
        if (!botGoalsState.selectedNodeId) botGoalsState.rpTab = 'feed';
      }
      if (typeof loadBotWorkspace === 'function') await loadBotWorkspace(true, { activeOnly: true });
      if (typeof refresh === 'function') await refresh(true);
      if (typeof toast === 'function') toast('已从计划中移除节点');
    } catch (err) {
      if (typeof toast === 'function') toast(err?.message || '移除节点失败');
    } finally {
      botGoalsState.deletingNodeId = '';
      if (typeof render === 'function') render();
    }
    return true;
  }

  return false;
}

async function botGoalsStartSlashGoal(rawIntent = '', preferredLine = '') {
  const cleanIntent = String(rawIntent || '').trim();
  const curRailLine = String(preferredLine || (typeof botState !== 'undefined' && botState.line) || '').trim();
  const targetLine = curRailLine || 'personal';
  const scope = targetLine === 'personal' ? 'personal' : 'org';
  botGoalsState.createDraft = {
    intent: cleanIntent,
    line: targetLine,
    scope,
    due: '',
  };
  botGoalsState.createModalOpen = true;
  if (typeof botState !== 'undefined') {
    botState.tab = 'goals';
  }
  if (typeof render === 'function') render();
  setTimeout(() => document.getElementById('bgtCreateIntentInput')?.focus(), 20);
  return true;
}

if (typeof window !== 'undefined') {
  window.botGoalsState = botGoalsState;
  window.botGoalsStartSlashGoal = botGoalsStartSlashGoal;
  window.openBotGoalTree = openBotGoalTree;
  window.loadBotGoalDetail = loadBotGoalDetail;
  window.getBotGoalsSummary = getBotGoalsSummary;
  window.renderBotGoalDirectoryHtml = renderBotGoalDirectoryHtml;
  window.stripGoalTitlePrefix = stripGoalTitlePrefix;
  window.findGoalTitleForItem = findGoalTitleForItem;
  window.resolveMatterDisplayTitle = resolveMatterDisplayTitle;
  window.renderMatterGoalCapsuleHtml = renderMatterGoalCapsuleHtml;
  window.renderTaskGoalLinkBarHtml = renderTaskGoalLinkBarHtml;
  window.renderGoalSchedulesSectionHtml = renderGoalSchedulesSectionHtml;
  window.renderBotGoalProposalCardHtml = renderBotGoalProposalCardHtml;
  window.renderBotGoalCenterHtml = renderBotGoalCenterHtml;
  window.renderBotGoalRightPanelHtml = renderBotGoalRightPanelHtml;
  window.renderBotGoalModalsHtml = renderBotGoalModalsHtml;
  window.syncBotGoalsDom = syncBotGoalsDom;
  window.handleBotGoalCommand = handleBotGoalCommand;
}
