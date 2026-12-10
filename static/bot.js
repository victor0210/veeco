'use strict';

/**
 * Veeco Secretary (Veeco Bot v4) — Unified Local Chief-of-Staff Workspace.
 *
 * Layout:
 * - Merged single right task panel (304px, mobile slide-over drawer <= 768px):
 *   project richPicker + topbar tools (搜索 / 筛选 / 信息箱 Inbox / 新会话) + L2 cooldown bar
 *   + unified urgency-ordered cardless one-line matter list (with compact child-node tree under 执行中)
 *   + bottom dual entries (习惯与规则 / 团队与飞书)
 * - Right 3-in-1 workspace:
 *   1. Matter Conversation (pre-digested briefing + collapsible evidence + actions + pure chat)
 *   2. Tracking Multi-Task DAG + Frameless Node Live Stream (compact / panoramic / collapsed)
 *   3. Habits & Rules (global default model + cooldown duration + pause toggle + Track B proposals + Track A habits)
 * - Bottom Dots single-line pill composer (100% reuses #agentForm / #agentInput + single-turn model override in '+')
 */

const botState = {
  loading: false,
  loaded: false,
  threadLoading: false,
  threadLoaded: false,
  busy: false,
  error: '',
  // v4 Navigation & Selection
  line: '',
  tab: 'all',               // 'all' | 'todo' | 'tracking' | 'info'
  sub: 'all',               // 'all' | 'urgent' | 'blocked' | 'decision' | 'verify' | 'running' | 'followup' | 'waiting_ext' | 'recent_done'
  _prevMainTab: 'all',      // restored when exiting Inbox ('info')
  _prevMainSub: 'all',
  query: '',
  searchOpen: false,
  searchFilter: 'all',      // 'all' | 'tracking' | 'todo' | 'info' | 'archived'
  searchShowAll: {},        // bucket -> true
  searchCursor: -1,         // keyboard cursor across rendered search items
  searchLoading: false,
  rightMode: 'chat',        // 'chat' | 'overview' | 'matter' | 'tracking' | 'task' | 'rules'
  mobileRailOpen: false,
  // Bot Group (narrow left rail + right-side task panel + dual-layer context)
  activeBotId: 'master',
  rightPanelOpen: null,     // null = auto (>1120px open, <=1120px collapsed); true/false = explicit
  _autoYieldedRightPanel: false, // true when #botTaskPanel was auto-collapsed for Diff/Browser/File #contextSidePanel
  rightScope: 'all',        // 'all' | 'current'
  softLinePrefDismissed: false, // true when user clicked × to dismiss soft default project hint on Bot composer
  followupTaskId: '',       // explicitly pinned task ID for quick follow-up from Bot chat card
  memberViewPrefs: {},      // botId -> { line, softLinePrefDismissed, followupTaskId }
  privateCtxInput: '',
  sharedCtxInput: '',
  createModalOpen: false,
  editingBotId: '',
  createDraft: { name: '', shape: 'heart', color: 'amber', ctxMode: 'rw', line: '', role: '' },
  memberThreads: {},        // botId -> thread cache
  memberHistory: {},        // botId -> { activeThreadId, sessions, hasMore, totalSessions, nextCursor, loading, initialLoaded }
  selectedMatterId: '',
  selectedNodeId: '',
  selectedTaskId: '',       // direct embedded Agent Core task/candidate ID when opened from Bot capsule
  selectedTaskKind: 'task', // 'task' | 'candidate'
  dagComposerTarget: 'node',// 'node' (default direct Agent Core) | 'matter' (global Bot scheduling)
  expandedMatterTrees: {},  // matterId -> boolean (explicit expand/collapse in left rail)
  collapsedGroups: {},      // grpId -> true (collapsed left-rail section groups)
  completedOpen: true,      // bottom '已完成' time-grouped task history (expanded by default)
  completedShowAll: false,  // expand beyond first 16 items inside '已完成'
  expandedTreeStages: {},   // `${matterId}:${stageIdx}` -> boolean (explicit stage fold override)
  expandedTreeStageAll: {}, // `${matterId}:${stageIdx}` -> true (show all children in stage)
  evidenceOpen: {},         // matterId -> true
  ignoreNoteMatterId: '',   // matterId currently expanding inline ignore-with-note bar
  ignoreNoteText: '',       // live draft text inside inline ignore-with-note input
  ignoreNotePreset: '',     // selected quick preset tag (e.g. '已在外部处理' | '已转他人处理' | '无需跟进')
  upstreamOpen: {},         // `${matterId}:${nodeId}` -> true
  liveLogsOpen: {},         // `${matterId}:${nodeId}` -> true (collapsed by default)
  cooldownPanelOpen: false,
  editingHabitId: '',
  editingHabitText: '',
  editingHabitForm: null,   // { kind, line, title, instruction_text, keywords, action, reason, prevent_recurrence, isSecretaryLearned }
  newHabitOpen: false,
  newHabitForm: null,       // { kind, line, title, instruction_text, keywords, action }
  revokingHabitId: '',      // habitId currently showing inline revoke bar
  expandedHabitRevs: {},    // habitId -> true (single-row revision trajectory)
  quickHabitDraft: null,    // { rawText, draft, mode, matched_existing }
  lessonsSectionOpen: false,// bottom collapsible '修正与经验' section
  editingLessonId: '',
  editingLessonText: '',
  turnExecByScope: new Map(),
  savingExecDefault: false,
  draftInput: '',
  dispatchLine: '',
  pendingRouteChoice: null, // { id, rawText, opts, preview, defaultLine, defaultLineName, candidates, reason, totalSec, remainSec, paused, ... }
  thinking: {
    active: false,
    phase: '',
    hasImages: false,
    startedAt: 0,
    phaseStartedAt: 0,
    targetBotId: '',
    targetMatterId: '',
    targetThreadId: '',
    phraseIdx: 0,
    elapsedSec: 0,
  },
  // Data payloads
  workspace: {
    line: '',
    tab: 'all',
    sub: '',
    query: '',
    lines: [],
    counts: {
      all: 0,
      todo: 0, todo_urgent: 0, todo_decision: 0, todo_verify: 0, todo_recent_done: 0,
      tracking: 0, tracking_blocked: 0, tracking_running: 0, tracking_followup: 0, tracking_waiting_ext: 0,
      info: 0, info_digest: 0, info_muted: 0,
      archived: 0, archived_matched: 0,
    },
    groups: [],
    matters: [],
    archived_matters: [],
    search: null,
    cooldown: { items: [], active_count: 0, pending_count: 0, paused_count: 0, next_remaining_seconds: 0, auto_paused: false, cooldown_seconds: 120 },
    pending_proposals_count: 0,
    approved_proposals_count: 0,
    proposals: [],
    habits: [],
    habit_lessons: [],
    active_lessons_count: 0,
    config: {
      autonomy_level: 'A1',
      default_model: '',
      cooldown_seconds: 120,
      auto_paused: false,
      single_entry: true,
      verify_policy: { mode: 'tier_a', auto_archive_hours: 2 },
    },
    bot_group: {
      members: [],
      shared_memories: [],
    },
    generated_at: 0,
  },
  activeDetail: null,       // { matter, thread, graph, focused_node_live, links, next_matter }
  thread: null,             // Fallback global bot thread when no matter selected
  liveStreamByNode: {},     // `${matterId}:${nodeId}` -> { lines: [], active: bool }
  // Legacy compat summary holder
  overview: { counts: { action_required: 0, in_progress: 0, inbox_digest: 0, completed: 0 } },
};

let _botWsPromise = null;
let _botWsSeq = 0;
let _botDetailPromise = null;
let _botDetailSeq = 0;
let _botThreadPromise = null;
let _botGraphEs = null;
let _botGraphEsMatter = '';
let _botNodeEs = null;
let _botNodeEsTask = '';
let _botCooldownTimer = null;
let _botThinkingTimer = null;

const _BOT_THINKING_PHASES = {
  route_vision: [
    '正在看你发的截图，判断对应项目',
    '正在结合项目上下文与画面细节核对归属',
    '还在细看截图里的线索，马上帮你安排',
    '图里信息有点丰富，再确认一下最贴切的项目',
  ],
  route_text: [
    '正在理解你的需求，匹配对应项目',
    '正在核对项目上下文与近期任务',
    '正在确认最合适的处理方式',
  ],
  upload: [
    '正在把图片和附件同步到对应项目',
    '附件马上整理好，准备开工',
    '正在核对附件内容与项目目录',
  ],
  dispatch: [
    '正在为你安排并启动任务',
    '正在准备执行环境与上下文',
    '马上就能看到任务进度啦',
  ],
  record: [
    '任务已开跑，正在同步到对话里',
    '正在把执行卡片与状态落到聊天流',
  ],
  followup: [
    '正在把你的追问接续到原任务',
    '正在同步上下文并排入执行',
    '马上把追问进度同步回来',
  ],
  chat: [
    '正在整理思路，结合工作台上下文回复',
    '正在翻看相关进度与近期记录',
    '正在把关键结论组织清楚',
    '内容有点多，再润色一下马上回复',
  ],
  default: [
    '正在认真分析中',
    '正在核对上下文线索',
    '还在推进分析，马上就好',
  ],
};

function _getBotThinkingCopy(botName) {
  const th = botState.thinking;
  const phase = String(th?.phase || '').trim();
  const list = _BOT_THINKING_PHASES[phase] || _BOT_THINKING_PHASES.default;
  const nowMs = Date.now();
  const startedAt = Number(th?.startedAt || 0) || nowMs;
  const phaseStartedAt = Number(th?.phaseStartedAt || 0) || startedAt;
  const totalSec = Math.max(0, Math.floor((nowMs - startedAt) / 1000));
  const phaseSec = Math.max(0, Math.floor((nowMs - phaseStartedAt) / 1000));
  const rawStep = Math.floor(phaseSec / 3.2);
  const stepIdx = list.length <= 1 ? 0 : (rawStep % list.length);
  const rawPhrase = list[stepIdx] || list[0];
  const prefix = botName ? `${botName} ` : '';
  return {
    phase: phase || 'default',
    stepIdx,
    totalSec,
    text: `${prefix}${rawPhrase}`,
    elapsedText: totalSec >= 3 ? `${totalSec}s` : '',
  };
}

function _isBotThinkingMatch({ botId = '', matterId = '' } = {}) {
  const sending = typeof isChatSending !== 'undefined' && Boolean(isChatSending);
  if (!sending) return false;
  const th = botState.thinking;
  if (!th || !th.active) return false;
  if (matterId) {
    return Boolean(th.targetMatterId && th.targetMatterId === matterId);
  }
  if (th.targetMatterId) return false;
  if (botId && th.targetBotId) {
    return th.targetBotId === botId;
  }
  return true;
}

function isBotThinkingForCurrentView(opts = {}) {
  const sending = typeof isChatSending !== 'undefined' && Boolean(isChatSending);
  if (!sending) return false;
  const matterId = String(opts?.matterId || '').trim();
  if (matterId) return _isBotThinkingMatch({ matterId });
  if (botState.rightMode === 'chat') {
    return _isBotThinkingMatch({ botId: String(botState.activeBotId || 'master').trim() || 'master' });
  }
  if (botState.rightMode === 'matter' || botState.rightMode === 'tracking') {
    const mid = String(botState.activeDetail?.matter?.id || botState.selectedMatterId || '').trim();
    return mid ? _isBotThinkingMatch({ matterId: mid }) : false;
  }
  return false;
}

function _renderBotThinkingRowHtml({ key, botName, avHtml }) {
  const copy = _getBotThinkingCopy(botName);
  const elapsedCls = copy.elapsedText ? 'bot-thinking-elapsed is-visible' : 'bot-thinking-elapsed';
  return `<div class="bot-chat-msg is-sec is-thinking" data-bot-key="${_botEsc(key)}" data-think-phase="${_botEsc(copy.phase)}" data-think-step="${copy.stepIdx}" data-think-bot="${_botEsc(botName || '')}">
    <div class="bot-thinking-row" role="status" aria-live="polite">
      <span class="bot-thinking-avatar-wrap" aria-hidden="true">
        <span class="bot-thinking-orbit"><i></i><i></i></span>
        <span class="bot-thinking-bob">${avHtml}</span>
        <span class="bot-thinking-shadow"></span>
      </span>
      <span class="bot-thinking-text-wrap">
        <span class="bot-thinking-phrase is-shimmer">${_botEsc(copy.text)}</span>
        <span class="bot-thinking-dots" aria-hidden="true"><i></i><i></i><i></i></span>
        <span class="${elapsedCls}">${_botEsc(copy.elapsedText)}</span>
      </span>
    </div>
  </div>`;
}

function _syncBotThinkingDom() {
  if (typeof document === 'undefined') return;
  const sending = typeof isChatSending !== 'undefined' && Boolean(isChatSending);
  if (!sending || !botState.thinking?.active) {
    if (_botThinkingTimer) {
      clearInterval(_botThinkingTimer);
      _botThinkingTimer = null;
    }
    return;
  }
  const rows = document.querySelectorAll('.bot-chat-msg.is-thinking');
  rows.forEach(row => {
    const botName = row.dataset?.thinkBot || '';
    const copy = _getBotThinkingCopy(botName);
    const phraseEl = row.querySelector('.bot-thinking-phrase');
    const elapsedEl = row.querySelector('.bot-thinking-elapsed');
    const prevKey = `${row.dataset?.thinkPhase || ''}:${row.dataset?.thinkStep || ''}`;
    const nextKey = `${copy.phase}:${copy.stepIdx}`;
    if (phraseEl && phraseEl.textContent !== copy.text) {
      phraseEl.textContent = copy.text;
    }
    if (prevKey !== nextKey) {
      row.dataset.thinkPhase = copy.phase;
      row.dataset.thinkStep = String(copy.stepIdx);
      if (phraseEl) {
        phraseEl.classList.remove('is-swap');
        void phraseEl.offsetWidth;
        phraseEl.classList.add('is-swap');
      }
    }
    if (elapsedEl) {
      if (elapsedEl.textContent !== copy.elapsedText) elapsedEl.textContent = copy.elapsedText;
      elapsedEl.classList.toggle('is-visible', Boolean(copy.elapsedText));
    }
  });
}

function setBotThinkingPhase(phase, opts = {}) {
  const nowMs = Date.now();
  const prev = botState.thinking || {};
  const nextPhase = String(phase || 'default').trim() || 'default';
  const wasActive = Boolean(prev.active);
  const phaseChanged = !wasActive || prev.phase !== nextPhase;
  botState.thinking = {
    active: true,
    phase: nextPhase,
    hasImages: opts.hasImages !== undefined ? Boolean(opts.hasImages) : Boolean(prev.hasImages),
    startedAt: wasActive && prev.startedAt ? prev.startedAt : nowMs,
    phaseStartedAt: phaseChanged ? nowMs : (prev.phaseStartedAt || nowMs),
    targetBotId: opts.targetBotId !== undefined
      ? String(opts.targetBotId || '').trim()
      : (wasActive ? String(prev.targetBotId || '') : (String(botState.activeBotId || 'master').trim() || 'master')),
    targetMatterId: opts.targetMatterId !== undefined
      ? String(opts.targetMatterId || '').trim()
      : (wasActive ? String(prev.targetMatterId || '') : ''),
    targetThreadId: opts.targetThreadId !== undefined
      ? String(opts.targetThreadId || '').trim()
      : (wasActive ? String(prev.targetThreadId || '') : ''),
    phraseIdx: 0,
    elapsedSec: 0,
  };
  if (!_botThinkingTimer && typeof setInterval === 'function') {
    _botThinkingTimer = setInterval(_syncBotThinkingDom, 1000);
  }
  _syncBotThinkingDom();
  _syncBotTitlebarWorkModeNow();
}

function _syncBotTitlebarWorkModeNow() {
  if (typeof document === 'undefined') return;
  const activeBot = _getActiveBotMember();
  if (!activeBot) return;
  const wm = _resolveBotWorkMotionState(activeBot);
  _syncBotWorkMotionTicker(wm.modes);
  document.querySelectorAll('.bot-tb-pill[data-bot-work-mode]').forEach(pill => {
    if (pill.dataset.botWorkMode !== wm.mode) {
      pill.dataset.botWorkMode = wm.mode;
    }
  });
}

function clearBotThinkingState() {
  if (_botThinkingTimer) {
    clearInterval(_botThinkingTimer);
    _botThinkingTimer = null;
  }
  botState.thinking = {
    active: false,
    phase: '',
    hasImages: false,
    startedAt: 0,
    phaseStartedAt: 0,
    targetBotId: '',
    targetMatterId: '',
    targetThreadId: '',
    phraseIdx: 0,
    elapsedSec: 0,
  };
  _syncBotTitlebarWorkModeNow();
}

function _botEsc(v) {
  return typeof esc === 'function'
    ? esc(v)
    : String(v ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}

function _botMdFallback(text) {
  const safe = _botEsc(text || '');
  const formatted = safe
    .replace(/\[([^\]]+)\]\(([^)\s]+)\)/g, (_, label, url) => (
      /^https?:\/\//i.test(url)
        ? `<a class="bot-md-link" href="${url}" target="_blank" rel="noopener noreferrer">${label}</a>`
        : `<code>${label}</code>`
    ))
    .replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
    .replace(/`([^`]+)`/g, '<code>$1</code>');
  const blocks = formatted.split(/\n{2,}/).filter(Boolean);
  return blocks.map(blk => {
    const lines = blk.split('\n');
    if (lines.every(l => /^\s*[-•]\s+/.test(l))) {
      return '<ul>' + lines.map(l => '<li>' + l.replace(/^\s*[-•]\s+/, '') + '</li>').join('') + '</ul>';
    }
    if (lines.every(l => /^\s*\d+\.\s+/.test(l))) {
      return '<ol>' + lines.map(l => '<li>' + l.replace(/^\s*\d+\.\s+/, '') + '</li>').join('') + '</ol>';
    }
    return '<p>' + lines.join('<br>') + '</p>';
  }).join('');
}

function _botMd(text, opts = {}) {
  let raw = String(text || '');
  if (!raw.trim()) return '';
  if (opts && opts.isStreaming && typeof stabilizeStreamingMarkdown === 'function') {
    raw = stabilizeStreamingMarkdown(raw);
    if (!raw.trim()) return '';
  }
  const suppressDiff = opts?.suppressDiff !== false;
  if (typeof renderOfficeRichText === 'function') {
    return renderOfficeRichText(opts?.flow || 'brief', raw, 0, { suppressDiff });
  }
  if (typeof markdown === 'function') {
    return markdown(raw, { suppressDiff });
  }
  return _botMdFallback(raw);
}

function _botUserTextHtml(text) {
  const raw = String(text || '').trim();
  if (!raw) return '';
  if (typeof formatKbMentionsHtml === 'function') {
    return formatKbMentionsHtml(raw, { mode: 'pill' });
  }
  return _botEsc(raw).replace(/\n/g, '<br>');
}

function _botFmtClock(ts) {
  const n = Number(ts || 0);
  if (!n) return '';
  try {
    const d = new Date(n * 1000);
    return `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`;
  } catch {
    return '';
  }
}

function _botFmtSessionTime(ts) {
  const n = Number(ts || 0);
  if (!n) return '';
  try {
    const d = new Date(n * 1000);
    if (Number.isNaN(d.getTime())) return '';
    const nowD = new Date();
    const hhmm = `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`;
    const sameDay = d.getFullYear() === nowD.getFullYear()
      && d.getMonth() === nowD.getMonth()
      && d.getDate() === nowD.getDate();
    if (sameDay) return hhmm;
    const yest = new Date(nowD.getFullYear(), nowD.getMonth(), nowD.getDate() - 1);
    const isYest = d.getFullYear() === yest.getFullYear()
      && d.getMonth() === yest.getMonth()
      && d.getDate() === yest.getDate();
    if (isYest) return `昨天 ${hhmm}`;
    const mmdd = `${String(d.getMonth() + 1).padStart(2, '0')}/${String(d.getDate()).padStart(2, '0')}`;
    if (d.getFullYear() === nowD.getFullYear()) return `${mmdd} ${hhmm}`;
    return `${d.getFullYear()}/${mmdd} ${hhmm}`;
  } catch {
    return '';
  }
}

function _botFmtCountdown(sec) {
  const s = Math.max(0, Math.floor(Number(sec || 0)));
  const mm = String(Math.floor(s / 60)).padStart(2, '0');
  const ss = String(s % 60).padStart(2, '0');
  return `${mm}:${ss}`;
}

function _botIsNarrow() {
  return typeof window !== 'undefined' && window.innerWidth <= 768;
}

function _botIsWidePanelDefault() {
  return typeof window !== 'undefined' ? window.innerWidth > 1120 : true;
}

function _isBotRightPanelOpen() {
  if (_botIsNarrow()) return Boolean(botState.mobileRailOpen);
  if (botState.rightPanelOpen === null || botState.rightPanelOpen === undefined) {
    if (typeof isCtxPanelOpen === 'function' && isCtxPanelOpen()) return false;
    return _botIsWidePanelDefault();
  }
  return Boolean(botState.rightPanelOpen);
}

function getBotEmbeddedTaskId() {
  if (typeof page !== 'undefined' && page !== 'bot' && page !== 'today') return '';
  if (botState.rightMode === 'task') {
    return botState.selectedTaskKind === 'task' ? String(botState.selectedTaskId || '') : '';
  }
  const det = botState.activeDetail;
  if (!det) return '';
  if (botState.rightMode === 'tracking' && det.graph?.is_multi_task && Array.isArray(det.graph.nodes) && det.graph.nodes.length >= 2) {
    const nodes = det.graph.nodes;
    const focusId = botState.selectedNodeId || det.graph.default_focus_node_id || nodes[0]?.id || '';
    const focusNode = nodes.find(n => n.id === focusId) || nodes[0];
    return String(det.focused_node_live?.linked_task_id || focusNode?.linked_task_id || '');
  }
  if ((botState.rightMode === 'matter' || botState.rightMode === 'tracking') && det.task_live?.task_id) {
    return String(det.task_live.task_id || '');
  }
  return '';
}

function handleBotRightPanelAutoYield(ctxOpen) {
  if (typeof page === 'undefined' || (page !== 'bot' && page !== 'today')) return;
  if (_botIsNarrow()) return;
  const panelEl = typeof document !== 'undefined' ? document.getElementById('botTaskPanel') : null;
  if (ctxOpen) {
    const wasOpen = panelEl
      ? !panelEl.classList.contains('is-collapsed')
      : ((botState.rightPanelOpen === null || botState.rightPanelOpen === undefined) ? _botIsWidePanelDefault() : Boolean(botState.rightPanelOpen));
    if (wasOpen) {
      botState._autoYieldedRightPanel = true;
      botState.rightPanelOpen = false;
      if (panelEl) panelEl.classList.add('is-collapsed');
    }
  } else if (botState._autoYieldedRightPanel) {
    botState._autoYieldedRightPanel = false;
    botState.rightPanelOpen = true;
    if (panelEl) panelEl.classList.remove('is-collapsed');
  }
}

function _renderBotBackToChatBtnHtml() {
  const backIco = (typeof ICONS !== 'undefined' && ICONS.back) ? ICONS.back : '←';
  return `<button type="button" class="bot-back-chat-btn" data-cmd="botbacktochat" aria-label="返回 Bot 对话" title="返回 Bot 对话">${backIco}<span>返回 Bot 对话</span></button>`;
}

// ── Bot avatars and colors ──

const BOT_GROUP_SHAPES = [
  { id: 'circle', label: '圆球', path: 'M24 6C34 6 42 14 42 24C42 34 34 42 24 42C14 42 6 34 6 24C6 14 14 6 24 6Z', eyes: [19.5, 25.5, 22, -6] },
  { id: 'cloud', label: '云朵', path: 'M16 11C20.5 8 27.5 8 32 11C37.5 12 42 17 42 23.5C42 31.5 36.5 38.5 29 39.5C25.5 40.5 22.5 40.5 19 39.5C11.5 38.5 6 31.5 6 23.5C6 17 10.5 12 16 11Z', eyes: [20, 26, 23, 0] },
  { id: 'cushion', label: '方枕', path: 'M14 9L31 7C36.5 6.4 40.5 10.5 41 16L42 31C42.4 36.5 38.4 41 33 41.4L16 42C10.5 42.3 6.5 38.2 6.2 32.8L6 17.5C5.8 12.2 9.4 9.4 14 9Z', eyes: [20.5, 26.5, 23, -12] },
  { id: 'star4', label: '四角星', path: 'M24 4C27.5 4 29.8 11.5 32.5 14.5C35.5 17.5 43.5 19.5 43.5 24C43.5 28.5 35.5 30.5 32.5 33.5C29.8 36.5 27.5 44 24 44C20.5 44 18.2 36.5 15.5 33.5C12.5 30.5 4.5 28.5 4.5 24C4.5 19.5 12.5 17.5 15.5 14.5C18.2 11.5 20.5 4 24 4Z', eyes: [20.5, 26.5, 23.5, 0] },
  { id: 'clover', label: '四叶花', path: 'M17 8C21 6.5 24 9.5 24 9.5C24 9.5 27 6.5 31 8C37 10.2 40.5 16 39 22C41.5 26 40 33 35 37C30.5 40.5 26 39.5 24 38C22 39.5 17.5 40.5 13 37C8 33 6.5 26 9 22C7.5 16 11 10.2 17 8Z', eyes: [20.5, 26.5, 23.5, 0] },
  { id: 'heart', label: '爱心', path: 'M24 41.5C22.4 41.5 7 31.8 7 19.2C7 12.2 12.2 7.5 18.2 7.5C21.6 7.5 23.4 9.3 24 10.8C24.6 9.3 26.4 7.5 29.8 7.5C35.8 7.5 41 12.2 41 19.2C41 31.8 25.6 41.5 24 41.5Z', eyes: [20, 26.5, 22.5, 0] },
  { id: 'puff', label: '泡芙', path: 'M24 6C28.5 6 31.5 9.5 35.5 10.8C40 12.2 42.5 17 40.8 21.5C42.5 26 40.5 32 36 34.5C33.5 39 28.5 42 24 40.5C19.5 42 14.5 39 12 34.5C7.5 32 5.5 26 7.2 21.5C5.5 17 8 12.2 12.5 10.8C16.5 9.5 19.5 6 24 6Z', eyes: [20.5, 26.5, 23, 0] },
  { id: 'drop', label: '水滴', path: 'M22 6.5C26 5.5 38 16.5 39.5 26C40.8 34.5 34.5 41.5 25.5 42C16 42.5 9 35.5 9 26.5C9 17.5 17 7.8 22 6.5Z', eyes: [21, 27, 25, -8] },
  { id: 'bean', label: '胶囊豆', path: 'M15 11.5L28 8C35.5 6 42.5 11 43 18.5C43.5 25.8 38.8 32 31.5 34.5L19 38.5C11.8 40.8 5.2 35.8 5 28.2C4.8 20.6 8.2 13.4 15 11.5Z', eyes: [20.5, 26.5, 23, -14] },
  { id: 'tri', label: '三角团', path: 'M17.5 8.5L39.5 20C43.5 22.2 43.5 27.8 39.5 30L17.5 41C13 43.3 8 40 8 35V14.5C8 9.5 13 6.2 17.5 8.5Z', eyes: [19.5, 25.5, 24, -4] },
  { id: 'house', label: '小屋', path: 'M23 7.5C24.5 6.8 26.5 7 28 8L39.5 16.5C41.8 18.2 42.5 21 41.8 23.8L38.5 36.5C37.8 39.5 35.2 41.5 32 41.5H16C12.8 41.5 10.2 39.5 9.5 36.5L6.5 23.8C5.8 21 6.5 18.2 8.8 16.5L20 8.5C21 7.8 22 7.8 23 7.5Z', eyes: [20.5, 26.5, 25, 0] },
  { id: 'splash', label: '小海星', path: 'M21 6.5C24.5 4.8 28.5 9.5 31.5 10.5C35.5 11.8 41 10.5 42 15C43 19.2 38.5 22.5 39.5 26C40.5 30 43.5 34.5 39.5 37.5C35.8 40.2 31.5 37.5 28 39.2C24.5 41 21.5 44.5 17.8 42.2C14.2 40 15.2 35.2 12 33C8.5 30.5 4.2 30.2 5.2 25.8C6.2 21.5 10.5 20.5 11.2 17C12 13 10.5 8 15 7C17.8 6.4 19 7.5 21 6.5Z', eyes: [20.5, 26.5, 23.5, 6] },
  { id: 'hex', label: '六边形', path: 'M21.5 7.2C23.2 6.2 25.2 6.2 27 7.2L38.5 13.8C40.3 14.8 41.3 16.7 41.3 18.8V31.2C41.3 33.3 40.3 35.2 38.5 36.2L27 42.8C25.2 43.8 23.2 43.8 21.5 42.8L10 36.2C8.2 35.2 7.2 33.3 7.2 31.2V18.8C7.2 16.7 8.2 14.8 10 13.8L21.5 7.2Z', eyes: [20.5, 26.5, 24, 0] },
];

const BOT_CLAY_SHAPES = [
  { id: 'astronaut', label: '小宇航员' },
  { id: 'bear', label: '圆耳熊' },
  { id: 'sprout', label: '芽芽' },
  { id: 'jellyfish', label: '小水母' },
];
const BOT_CLOSEUP_SHAPES = [
  { id: 'closeup-rabbit', label: '立耳兔', color: 'berry' },
  { id: 'closeup-calico', label: '三花猫', color: 'mist' },
  { id: 'closeup-otter', label: '小水獭', color: '#8eb36e' },
  { id: 'closeup-penguin', label: '围巾企鹅', color: 'coral' },
  { id: 'closeup-whale', label: '小鲸鱼', color: '#58a0a8' },
  { id: 'closeup-octopus', label: '小章鱼', color: '#8f66ff' },
  { id: 'closeup-peach', label: '小蜜桃', color: 'mint' },
  { id: 'closeup-fan', label: '小风扇', color: '#d99562' },
  { id: 'closeup-teapot', label: '搪瓷茶壶', color: '#bca3ff' },
  { id: 'closeup-envelope', label: '小信封', color: '#6ce8be' },
  { id: 'closeup-bulb', label: '小灯泡', color: '#3390ff' },
  { id: 'closeup-cloud', label: '小云朵', color: '#82beff' },
  { id: 'closeup-redpanda', label: '小熊猫', color: 'mist' },
  { id: 'closeup-chick', label: '卷毛鸡', color: 'coral' },
  { id: 'closeup-radio', label: '小电台', color: 'mint' },
  { id: 'closeup-puffer', label: '河豚', color: 'berry' },
  { id: 'closeup-mushroom', label: '圆帽菇', color: 'rose' },
  { id: 'closeup-elephant', label: '小象', color: '#ffb974' },
  { id: 'closeup-sprout', label: '卷心芽', color: '#58a0a8' },
  { id: 'closeup-moon', label: '弯月', color: '#8f66ff' },
];
const BOT_DRAWN_SHAPES = [
  {
    id: 'flat-rabbit', label: '豆耳兔', style: 'flat',
    path: 'M15 20C11 15 10 6 14 5C18 4 21 13 22 17H26C27 12 31 5 35 7C38 9 34 17 32 20C37 22 40 26 40 32C40 39 34 43 24 43C14 43 8 39 8 32C8 26 11 22 15 20Z',
    detail: 'M15 32l-2 1m20-1 2 1', face: [24, 30],
  },
  {
    id: 'flat-ufo', label: '小飞碟', style: 'flat',
    path: 'M12 25C12 16 17 9 24 9S36 16 36 25C41 26 44 29 44 32C44 36 35 39 24 39S4 36 4 32C4 29 7 26 12 25Z',
    detail: 'M12 25q12 4 24 0M11 32h2m22 0h2', face: [24, 20],
  },
  {
    id: 'flat-persimmon', label: '小柿子', style: 'flat',
    path: 'M21 15C20 12 20 9 22 6C21 10 23 13 25 15C31 12 38 15 41 21C48 35 36 43 24 42C13 44 4 36 6 27C7 18 14 13 21 15Z',
    detail: 'M15 19q5-5 9-3q5-1 10 3M13 33h2m18 0h2', face: [24, 28],
  },
  {
    id: 'sketch-boat', label: '纸船', style: 'sketch',
    path: 'M5 27L13 31L17 19L23 18L25 6L32 18L35 29L43 24L37 37Q24 42 14 38Z',
    detail: 'M13 31q12 3 22-2M23 18l9 0M32 35l4-2m-2 4 4-3M9 30l4 5', face: [25, 24],
  },
  {
    id: 'sketch-bird', label: '小雀', style: 'sketch',
    path: 'M6 21l9 3C15 15 20 10 27 10C33 10 38 14 39 20l5 3-6 3C38 35 33 40 24 40C14 40 8 32 6 21Z',
    detail: 'M14 29q5 5 10 2M15 34l3-2m0 4 3-2m-1 5-2 4m10-3 2 3M23 10l-2-3', face: [29, 20],
  },
  {
    id: 'sketch-moon', label: '弯月', style: 'sketch',
    path: 'M32 7C20 4 10 11 8 22C6 34 14 42 25 42C33 42 39 37 41 31C31 36 22 31 22 21C22 14 26 9 32 7Z',
    detail: 'M13 29l-1 4m4-2-2 5m5-3-2 5M37 11v8m-4-4 8 0', face: [15.5, 23], eyeGap: 2.6,
  },
];
const BOT_DEFAULT_COLOR_HEX = '#88a9d5';
const BOT_SWATCHES = [
  // Row 1: 明快亮色（9 色相光谱）
  { id: '#ff5263', hex: '#ff5263', label: '草莓红' },
  { id: '#ff8533', hex: '#ff8533', label: '活力橘' },
  { id: '#ffc814', hex: '#ffc814', label: '明阳黄' },
  { id: '#72d636', hex: '#72d636', label: '青柠绿' },
  { id: '#18c98a', hex: '#18c98a', label: '翡翠绿' },
  { id: '#14c6e0', hex: '#14c6e0', label: '晴空青' },
  { id: '#3390ff', hex: '#3390ff', label: '蔚海蓝' },
  { id: '#8f66ff', hex: '#8f66ff', label: '电光紫' },
  { id: '#ff5ca8', hex: '#ff5ca8', label: '糖果粉' },
  // Row 2: 清透粉彩（9 色相光谱）
  { id: '#ff9aa2', hex: '#ff9aa2', label: '蜜桃粉' },
  { id: '#ffb974', hex: '#ffb974', label: '奶油杏' },
  { id: '#ffe169', hex: '#ffe169', label: '鹅蛋黄' },
  { id: '#a3e87c', hex: '#a3e87c', label: '嫩芽绿' },
  { id: '#6ce8be', hex: '#6ce8be', label: '冰薄荷' },
  { id: '#70dcf5', hex: '#70dcf5', label: '浅浪青' },
  { id: '#82beff', hex: '#82beff', label: '晴云蓝' },
  { id: '#bca3ff', hex: '#bca3ff', label: '香芋紫' },
  { id: '#ff9ed2', hex: '#ff9ed2', label: '樱花粉' },
  // Row 3: 柔和莫兰迪（9 色相光谱，兼容原有经典色）
  { id: 'coral', hex: '#e98b78', label: '珊瑚橙' },
  { id: '#d99562', hex: '#d99562', label: '焦糖橘' },
  { id: 'honey', hex: '#dcb16e', label: '蜂蜜黄' },
  { id: '#8eb36e', hex: '#8eb36e', label: '苔藓绿' },
  { id: 'mint', hex: '#76bc9d', label: '薄荷绿' },
  { id: '#58a0a8', hex: '#58a0a8', label: '湖水青' },
  { id: 'mist', hex: '#88a9d5', label: '雾蓝' },
  { id: 'berry', hex: '#a783c8', label: '莓紫' },
  { id: 'rose', hex: '#d68ea7', label: '玫瑰粉' },
];
const BOT_LEGACY_COLORS = {
  ink: '#18181b', brown: '#8b5e3c', red: '#ef2b42', orange: '#f9571f',
  amber: '#f58e0b', yellow: '#fcd307', green: '#10b969', teal: '#0fa996',
  blue: '#1e82ff', purple: '#8b5cf6', pink: '#f42487', gray: '#9a9aa3',
};

function _botNormalizeHex(value) {
  const color = String(value || '').trim().toLowerCase();
  if (/^#[0-9a-f]{6}$/.test(color)) return color;
  return /^#[0-9a-f]{3}$/.test(color) ? '#' + [...color.slice(1)].map(c => c + c).join('') : '';
}

function _botAvatarHex(colorToken) {
  return _botNormalizeHex(colorToken)
    || BOT_SWATCHES.find(s => s.id === colorToken)?.hex
    || (Object.hasOwn(BOT_LEGACY_COLORS, colorToken) ? BOT_LEGACY_COLORS[colorToken] : BOT_DEFAULT_COLOR_HEX);
}

function _renderBotColorDot(color) {
  return `<span class="bot-clr-dot" data-bot-mascot-color="${_botAvatarHex(color)}" aria-hidden="true"></span>`;
}

function _resolveBotMascotHex(shapeId, colorToken, isMaster = false) {
  const shape = shapeId || 'closeup-rabbit';
  const closeup = BOT_CLOSEUP_SHAPES.find(s => s.id === shape);
  return _botAvatarHex(colorToken || (closeup ? closeup.color : (isMaster ? 'berry' : BOT_DEFAULT_COLOR_HEX)));
}

function _renderBotMascot(shapeId, colorToken, cls = 'bot-mascot-svg', isMaster = false) {
  const shape = shapeId || 'closeup-rabbit';
  const closeup = BOT_CLOSEUP_SHAPES.find(s => s.id === shape);
  const color = _resolveBotMascotHex(shape, colorToken, isMaster);
  if (closeup) {
    const asset = `/icons/bot-avatars/${closeup.id}`;
    const motion = cls !== 'bot-shape-svg'
      ? `<source media="(prefers-reduced-motion: no-preference)" srcset="${asset}-motion.webp">`
      : '';
    return `<picture class="${cls} bot-closeup-avatar" data-bot-shape="${closeup.id}" data-bot-mascot-color="${color}" aria-hidden="true">
      ${motion}<img src="${asset}.webp" alt="" decoding="async" draggable="false">
    </picture>`;
  }
  const drawing = BOT_DRAWN_SHAPES.find(s => s.id === shape);
  if (drawing) {
    const { path, detail, face: [x, y], eyeGap = 3.8 } = drawing;
    return `<span class="${cls} bot-drawn-avatar is-${drawing.style} is-${drawing.id}" data-bot-mascot-color="${color}" aria-hidden="true">
      <svg viewBox="0 0 48 48" focusable="false">
        <g class="bot-drawing-body">
          <path class="bot-drawing-silhouette" d="${path}"/>
          <path class="bot-drawing-detail" d="${detail}"/>
          <g class="bot-drawing-face">
            <ellipse class="bot-drawing-eye" cx="${x - eyeGap}" cy="${y}" rx="1.15" ry="1.65"/>
            <ellipse class="bot-drawing-eye" cx="${x + eyeGap}" cy="${y}" rx="1.15" ry="1.65"/>
            <path class="bot-drawing-mouth" d="M${x - 1.6} ${y + 3.1}q1.6 1.8 3.2 0"/>
          </g>
        </g>
      </svg>
    </span>`;
  }
  if (BOT_CLAY_SHAPES.some(s => s.id === shape)) {
    return `<span class="${cls} bot-clay-avatar is-${shape}" data-bot-mascot-color="${color}" aria-hidden="true">
      <span class="bot-clay-head"><i class="bot-clay-detail"></i><i class="bot-clay-detail"></i>
        <span class="bot-clay-face"><span class="bot-clay-eyes"><i></i><i></i></span><i class="bot-clay-smile"></i></span>
      </span>
    </span>`;
  }
  const s = BOT_GROUP_SHAPES.find(x => x.id === shape) || BOT_GROUP_SHAPES[0];
  const [ex1, ex2, ey, rot] = s.eyes;
  return `<svg class="${cls}" viewBox="0 0 48 48" aria-hidden="true">` +
    `<path class="bot-mascot-legacy-fill" fill="${color}" d="${s.path}"/>` +
    `<g transform="rotate(${rot} 24 24)">` +
    `<rect class="bot-mascot-eye" x="${(ex1 - 1.7).toFixed(1)}" y="${(ey - 4.2).toFixed(1)}" width="3.4" height="8.4" rx="1.7"/>` +
    `<rect class="bot-mascot-eye" x="${(ex2 - 1.7).toFixed(1)}" y="${(ey - 4.2).toFixed(1)}" width="3.4" height="8.4" rx="1.7"/>` +
    `</g></svg>`;
}

const _BOT_ROSTER_CACHE_KEY = 'veeco.botGroupRoster.v1';

function _sanitizeCachedRoster(raw) {
  if (!Array.isArray(raw) || !raw.length) return [];
  const out = [];
  for (const m of raw) {
    if (!m || typeof m !== 'object' || !m.id) continue;
    const isMaster = Boolean(m.is_master) || m.id === 'master';
    out.push({
      id: String(m.id),
      name: String(m.name || (isMaster ? 'Veeco Bot' : 'Bot')),
      role: String(m.role || (isMaster ? '跨工作线全局调度' : '')),
      shape: String(m.shape || (isMaster ? 'closeup-rabbit' : 'cloud')),
      color: String(m.color || (isMaster ? 'berry' : 'mist')),
      line: isMaster ? '' : String(m.line || ''),
      line_name: String(m.line_name || (isMaster ? '全部工作线' : '')),
      ctx_mode: m.ctx_mode === 'ro' ? 'ro' : 'rw',
      focus_title: String(m.focus_title || ''),
      private_context: [],
      status: String(m.status || (isMaster ? 'running' : 'idle')),
      status_label: String(m.status_label || (isMaster ? '主 Bot 在线' : '就绪')),
      progress_text: String(m.progress_text || m.status_label || (isMaster ? '主 Bot 在线' : '待命')),
      is_master: isMaster,
    });
  }
  return out.some(m => m.is_master) ? out : [];
}

function _readBotRosterCache() {
  try {
    if (typeof localStorage === 'undefined') return [];
    const raw = JSON.parse(localStorage.getItem(_BOT_ROSTER_CACHE_KEY) || 'null');
    return _sanitizeCachedRoster(raw);
  } catch (_) {
    return [];
  }
}

let _botCachedRoster = _readBotRosterCache();
let _botCachedRosterSig = '';

function _writeBotRosterCache(members) {
  const clean = _sanitizeCachedRoster(members);
  if (!clean.length) return;
  const sig = clean.map(m => `${m.id}|${m.name}|${m.shape}|${m.color}|${m.line}|${m.is_master ? 1 : 0}`).join(';');
  _botCachedRoster = clean;
  if (sig === _botCachedRosterSig) return;
  _botCachedRosterSig = sig;
  try {
    if (typeof localStorage !== 'undefined') {
      localStorage.setItem(_BOT_ROSTER_CACHE_KEY, JSON.stringify(clean));
    }
  } catch (_) {}
}

function _applyBotGroupUpdate(grp) {
  if (!grp || typeof grp !== 'object') return;
  if (botState.workspace) botState.workspace.bot_group = grp;
  if (Array.isArray(grp.members) && grp.members.length) {
    _writeBotRosterCache(grp.members);
    if (typeof data !== 'undefined' && data?.bot) {
      data.bot.members = _sanitizeCachedRoster(grp.members);
    }
  }
}

function _getBotGroupMembers() {
  const raw = botState.workspace?.bot_group?.members;
  if (Array.isArray(raw) && raw.length) return raw;
  const fromState = (typeof data !== 'undefined' && Array.isArray(data?.bot?.members) && data.bot.members.length)
    ? data.bot.members
    : null;
  if (fromState) {
    _writeBotRosterCache(fromState);
    return fromState;
  }
  const stateHasBotSection = typeof data !== 'undefined' && data && data.bot && Array.isArray(data.bot.members);
  if (!botState.loaded && !stateHasBotSection && Array.isArray(_botCachedRoster) && _botCachedRoster.length) {
    return _botCachedRoster;
  }
  return [{
    id: 'master',
    name: 'Veeco Bot',
    role: '跨工作线全局调度',
    shape: 'closeup-rabbit',
    color: 'berry',
    line: '',
    line_name: '全部工作线',
    ctx_mode: 'rw',
    focus_title: '汇总各工作线与子 Bot 最新进度',
    private_context: [],
    status: 'running',
    status_label: '主 Bot 在线',
    progress_text: '主 Bot 在线',
    is_master: true,
  }];
}

const _BOT_WORK_MODE_LABELS = {
  idle: '待命中',
  code: '专注编码中',
  search: '调研查证中',
  browser: '视觉巡检中',
  verify: '核对验收中',
  think: '思考整理中',
  dispatch: '多线推进中',
  celebrate: '有新交付',
  attention: '有事项待处理',
};

let _botWorkMotionCycleIdx = 0;
let _botWorkMotionTimer = 0;
let _botWorkMotionModes = [];

function _botKindToWorkMode(kind) {
  const k = String(kind || '').trim().toLowerCase();
  if (k === 'code' || k === 'tool') return 'code';
  if (k === 'search' || k === 'book') return 'search';
  if (k === 'browser') return 'browser';
  if (k === 'verify' || k === 'edit') return 'verify';
  if (k === 'think' || k === 'organize' || k === 'reply') return 'think';
  return 'code';
}

function _resolveBotWorkMotionState(bot) {
  const isMaster = Boolean(bot?.is_master || !bot || bot.id === 'master');
  const botId = String(bot?.id || 'master');
  const botLine = isMaster ? '' : String(bot?.line || '').trim();
  const ownedMatterIds = new Set(Array.isArray(bot?.owned_matter_ids) ? bot.owned_matter_ids.map(x => String(x || '')) : []);
  const ownedTaskIds = new Set(Array.isArray(bot?.owned_task_ids) ? bot.owned_task_ids.map(x => String(x || '')) : []);

  // 1. Active direct chat thinking takes highest priority (distinct per thinking phase)
  const thinkingActive = _isBotThinkingMatch({ botId })
    || (isMaster && typeof isChatSending !== 'undefined' && Boolean(isChatSending) && Boolean(botState.thinking?.active));
  if (thinkingActive) {
    const ph = String(botState.thinking?.phase || '').trim().toLowerCase();
    let mode = 'think';
    if (ph === 'route_vision') mode = 'search';
    else if (ph === 'upload') mode = 'browser';
    else if (ph === 'dispatch' || ph === 'record') mode = 'dispatch';
    else if (ph === 'followup') mode = 'verify';
    return { mode, modes: [mode], activeCount: 1, label: _BOT_WORK_MODE_LABELS[mode] || '处理中' };
  }

  // 2. Fresh delivery celebration shimmer (T3 ok flash)
  const flash = (typeof _taskIslandFlash !== 'undefined' && _taskIslandFlash && _taskIslandFlash.text) ? _taskIslandFlash : null;
  if (flash && flash.tone !== 'warn' && isMaster) {
    return { mode: 'celebrate', modes: ['celebrate'], activeCount: 1, label: _BOT_WORK_MODE_LABELS.celebrate };
  }

  // 3. Running background tasks / matters scoped to this bot
  const modes = [];
  const seenModes = new Set();
  const pushMode = (m) => {
    if (!m || seenModes.has(m)) return;
    seenModes.add(m);
    modes.push(m);
  };
  let activeCount = 0;
  const seenTaskIds = new Set();

  const wsMatters = Array.isArray(botState.workspace?.matters) ? botState.workspace.matters : [];
  for (const m of wsMatters) {
    if (!m || m.bucket !== 'tracking') continue;
    if (m.sub_bucket === 'blocked' || m.sub_bucket === 'waiting_ext') continue;
    if (!isMaster) {
      const mLineOk = Boolean(botLine) && String(m.line || '') === botLine;
      const mOwned = ownedMatterIds.has(String(m.id || ''))
        || (m.task_id && ownedTaskIds.has(String(m.task_id)));
      if (!mLineOk && !mOwned) continue;
    }
    activeCount++;
    if (m.task_id) seenTaskIds.add(String(m.task_id));
    pushMode(_botKindToWorkMode(_botResolveMatterGlyphKind(m)));
  }

  const stateTasks = (typeof data !== 'undefined' && Array.isArray(data?.tasks)) ? data.tasks : [];
  for (const t of stateTasks) {
    if (!t || t.archived_at || t.status !== 'running') continue;
    if (!isMaster) {
      const tLineOk = Boolean(botLine) && String(t.line || '') === botLine;
      const tOwned = ownedTaskIds.has(String(t.id || ''));
      if (!tLineOk && !tOwned) continue;
    }
    if (t.id && seenTaskIds.has(String(t.id))) continue;
    activeCount++;
    const tk = _botMatchTextTaskKind(`${t.current_title || ''} ${t.title || ''}`)
      || _botMatchStageKind(Array.isArray(t.phases) ? (t.phases[t.stage || 0] || '') : '')
      || _botFlowDefaultKind(t.flow)
      || 'code';
    pushMode(_botKindToWorkMode(tk));
  }

  if (activeCount > 0) {
    if (activeCount >= 3 && !seenModes.has('dispatch')) {
      pushMode('dispatch');
    }
    const chosen = modes.length
      ? modes[_botWorkMotionCycleIdx % modes.length]
      : 'code';
    return {
      mode: chosen,
      modes: modes.length ? modes : ['code'],
      activeCount,
      label: _BOT_WORK_MODE_LABELS[chosen] || '推进中',
    };
  }

  // 4. Gentle infrequent peek nudge when waiting on user attention (and nothing running)
  const islandSnap = (isMaster && typeof getInAppTaskIslandSnapshot === 'function' && typeof data !== 'undefined')
    ? getInAppTaskIslandSnapshot(data)
    : null;
  if (islandSnap && islandSnap.attnCount > 0) {
    return { mode: 'attention', modes: ['attention'], activeCount: 0, label: _BOT_WORK_MODE_LABELS.attention };
  }

  return { mode: 'idle', modes: [], activeCount: 0, label: _BOT_WORK_MODE_LABELS.idle };
}

function _syncBotWorkMotionTicker(modes) {
  _botWorkMotionModes = Array.isArray(modes) ? modes.slice() : [];
  const onBotPage = typeof page !== 'undefined' && (page === 'bot' || page === 'today');
  const needRotate = onBotPage && _botWorkMotionModes.length > 1;
  if (!needRotate) {
    if (_botWorkMotionTimer) {
      clearInterval(_botWorkMotionTimer);
      _botWorkMotionTimer = 0;
    }
    return;
  }
  if (_botWorkMotionTimer || typeof setInterval !== 'function') return;
  _botWorkMotionTimer = setInterval(() => {
    if (typeof document === 'undefined' || document.hidden || document.documentElement.classList.contains('is-win-unfocused')) {
      return;
    }
    const stillBot = typeof page !== 'undefined' && (page === 'bot' || page === 'today');
    if (!stillBot || _botWorkMotionModes.length <= 1) {
      clearInterval(_botWorkMotionTimer);
      _botWorkMotionTimer = 0;
      return;
    }
    _botWorkMotionCycleIdx = (_botWorkMotionCycleIdx + 1) % _botWorkMotionModes.length;
    const nextMode = _botWorkMotionModes[_botWorkMotionCycleIdx] || 'idle';
    document.querySelectorAll('.bot-tb-pill[data-bot-work-mode]').forEach(pill => {
      if (pill.dataset.botWorkMode !== nextMode) {
        pill.dataset.botWorkMode = nextMode;
      }
    });
  }, 12000);
}

function _getActiveBotMember() {
  const members = _getBotGroupMembers();
  return members.find(m => m.id === botState.activeBotId) || members[0];
}

function _getBotRailOrderedMembers() {
  const members = _getBotGroupMembers();
  const master = members.find(m => m.is_master) || members[0];
  if (!master) return [];
  return [master, ...members.filter(m => m.id !== master.id)];
}

let _botShortcutHintVisible = false;
let _botShortcutShowTimer = 0;
let _botShortcutSafetyTimer = 0;
const _BOT_SHORTCUT_HOLD_DELAY_MS = 180;
const _BOT_SHORTCUT_SAFETY_MS = 12000;

function _isBotShortcutMacPlatform() {
  return typeof navigator !== 'undefined' && /Mac|iPhone|iPad|iPod/i.test(navigator.platform || navigator.userAgent || '');
}

function _botShortcutModLabel() {
  return _isBotShortcutMacPlatform() ? '⌘' : 'Ctrl';
}

function _hasBotShortcutPrimaryMod(e) {
  if (!e || e.altKey || e.shiftKey) return false;
  return _isBotShortcutMacPlatform()
    ? (Boolean(e.metaKey) && !e.ctrlKey)
    : (Boolean(e.ctrlKey) && !e.metaKey);
}

function _isBotShortcutModKeyDown(e) {
  if (!e || e.altKey || e.shiftKey || e.repeat) return false;
  return _isBotShortcutMacPlatform()
    ? (e.key === 'Meta' && !e.ctrlKey)
    : (e.key === 'Control' && !e.metaKey);
}

function _isBotShortcutModKeyUp(e) {
  if (!e) return false;
  return _isBotShortcutMacPlatform() ? e.key === 'Meta' : e.key === 'Control';
}

function _syncBotShortcutRailClass() {
  if (typeof document === 'undefined') return;
  const rail = document.querySelector('.bot-group-rail');
  if (rail) rail.classList.toggle('is-shortcut-armed', Boolean(_botShortcutHintVisible));
}

function _clearBotShortcutTimers() {
  if (_botShortcutShowTimer) {
    clearTimeout(_botShortcutShowTimer);
    _botShortcutShowTimer = 0;
  }
  if (_botShortcutSafetyTimer) {
    clearTimeout(_botShortcutSafetyTimer);
    _botShortcutSafetyTimer = 0;
  }
}

function _setBotShortcutHintVisible(visible) {
  const next = Boolean(visible);
  _clearBotShortcutTimers();
  _botShortcutHintVisible = next;
  if (next) hideBotHoverCard(true);
  _syncBotShortcutRailClass();
  if (next) {
    _botShortcutSafetyTimer = setTimeout(() => {
      _botShortcutSafetyTimer = 0;
      _botShortcutHintVisible = false;
      _syncBotShortcutRailClass();
    }, _BOT_SHORTCUT_SAFETY_MS);
  }
}

function _scheduleBotShortcutHint() {
  if (_botShortcutHintVisible || _botShortcutShowTimer) return;
  _botShortcutShowTimer = setTimeout(() => {
    _botShortcutShowTimer = 0;
    if (!_isBotShortcutContextActive()) return;
    _setBotShortcutHintVisible(true);
  }, _BOT_SHORTCUT_HOLD_DELAY_MS);
}

function _isBotShortcutEditableEl(el) {
  if (!el || el === document.body || el === document.documentElement) return false;
  if (el.isContentEditable) return true;
  const tag = String(el.tagName || '').toUpperCase();
  if (tag === 'TEXTAREA' || tag === 'SELECT') return true;
  if (tag === 'INPUT') {
    const t = String(el.type || 'text').toLowerCase();
    return !['button', 'submit', 'reset', 'checkbox', 'radio', 'range', 'color', 'file', 'hidden'].includes(t);
  }
  return Boolean(el.closest?.('[contenteditable="true"], [contenteditable=""], [role="textbox"]'));
}

function _isBotShortcutBlockedByEditable(target) {
  if (_isBotShortcutEditableEl(target)) return true;
  if (typeof document !== 'undefined' && _isBotShortcutEditableEl(document.activeElement)) return true;
  return false;
}

function _hasBotShortcutBlockingModal() {
  if (typeof document === 'undefined') return false;
  return Boolean(
    document.querySelector('dialog[open]')
    || document.querySelector('.bot-create-modal')
    || document.getElementById('apImageLightbox')
  );
}

function _isBotShortcutContextActive() {
  if (typeof page !== 'undefined' && page !== 'bot' && page !== 'today') return false;
  if (typeof settingsOpen !== 'undefined' && settingsOpen) return false;
  return !_hasBotShortcutBlockingModal();
}

function _dismissBotShortcutPopovers() {
  if (typeof closeApPicker === 'function') closeApPicker();
  if (typeof closeModelParamsPopover === 'function') closeModelParamsPopover();
  if (typeof closeOverviewPopover === 'function') closeOverviewPopover();
  if (typeof hideBotHoverCard === 'function') hideBotHoverCard(true);
  if (typeof hideApPreviewCard === 'function') hideApPreviewCard();
  if (typeof closeAtPopover === 'function') closeAtPopover();
  const extraIds = ['apAgentPlusMenu', 'apItemMenu', 'apOrgMenu', 'apSessionMenu', 'apMsgActionsMenu', 'apTaskIslandPopover'];
  for (const id of extraIds) {
    document.getElementById(id)?.remove();
  }
}

function _extractBotShortcutDigit(e) {
  if (!e) return 0;
  const key = String(e.key || '');
  if (/^[1-9]$/.test(key)) return Number(key);
  const code = String(e.code || '');
  const m = code.match(/^(?:Digit|Numpad)([1-9])$/);
  return m ? Number(m[1]) : 0;
}

function _getBotSharedMemories() {
  const raw = botState.workspace?.bot_group?.shared_memories;
  return Array.isArray(raw) ? raw : [];
}

function _botStatusTone(st) {
  if (st === 'urgent' || st === 'blocked') return 'urgent';
  if (st === 'running') return 'running';
  if (st === 'done') return 'done';
  return 'idle';
}

function _botHasActiveStatusSignal(tone) {
  return tone === 'running' || tone === 'urgent';
}

function _botCloseStreams() {
  if (_botGraphEs) {
    try { _botGraphEs.close(); } catch {}
    _botGraphEs = null;
    _botGraphEsMatter = '';
  }
  if (_botNodeEs) {
    try { _botNodeEs.close(); } catch {}
    _botNodeEs = null;
    _botNodeEsTask = '';
  }
}

let _botCooldownReloadAt = 0;

function _botSyncCooldownTicker() {
  const cd = botState.workspace?.cooldown;
  const hasPending = Boolean(cd && cd.pending_count > 0 && !cd.auto_paused);
  if (hasPending && !_botCooldownTimer) {
    _botCooldownTimer = setInterval(() => {
      if (typeof page !== 'undefined' && page !== 'bot' && page !== 'today') return;
      const curCd = botState.workspace?.cooldown;
      if (!curCd || curCd.auto_paused || !curCd.pending_count) return;
      if (curCd.next_remaining_seconds > 0) {
        curCd.next_remaining_seconds -= 1;
        const el = document.querySelector('.bot-cd-timer');
        if (el) el.textContent = _botFmtCountdown(curCd.next_remaining_seconds);
      } else {
        const nowMs = Date.now();
        if (!_botWsPromise && nowMs - _botCooldownReloadAt >= 4000) {
          _botCooldownReloadAt = nowMs;
          loadBotWorkspace(true, { quiet: true });
        }
      }
    }, 1000);
  } else if (!hasPending && _botCooldownTimer) {
    clearInterval(_botCooldownTimer);
    _botCooldownTimer = null;
  }
}

function _botSyncDataSummary() {
  if (typeof data === 'undefined' || !data) return;
  const c = botState.workspace?.counts || {};
  const cfg = botState.workspace?.config || {};
  const parts = [];
  if (Number(c.todo_urgent || 0) > 0) parts.push(`急件 ${c.todo_urgent}`);
  if (Number(c.todo_decision || 0) > 0) parts.push(`待拍板 ${c.todo_decision}`);
  if (Number(c.todo_verify || 0) > 0) parts.push(`待验收 ${c.todo_verify}`);
  if (Number(c.tracking || 0) > 0) parts.push(`进行中 ${c.tracking}`);
  const preview = parts.length ? parts.slice(0, 2).join(' · ') : '一切井然有序 · 直接发消息';
  data.bot = {
    ...(data.bot || {}),
    autonomy_level: cfg.autonomy_level || 'A1',
    single_entry: cfg.single_entry !== false,
    counts: {
      ...(data.bot?.counts || {}),
      todo: Number(c.todo || 0),
      todo_urgent: Number(c.todo_urgent || 0),
      todo_decision: Number(c.todo_decision || 0),
      todo_verify: Number(c.todo_verify || 0),
      todo_recent_done: Number(c.todo_recent_done || 0),
      tracking: Number(c.tracking || 0),
      tracking_blocked: Number(c.tracking_blocked || 0),
      tracking_running: Number(c.tracking_running || 0),
      tracking_followup: Number(c.tracking_followup || 0),
      info: Number(c.info || 0),
      action_required: Number(c.todo || 0),
      in_progress: Number(c.tracking || 0),
      inbox_digest: Number(c.info || 0),
    },
    top_preview: preview,
  };
}

function resolveBotComposerExec(scope = '') {
  const turn = botState.turnExecByScope.get(scope);
  const cfg = botState.workspace?.config || {};
  const fallback = resolveThreadExecState({}, data?.agent_core, true);
  const configuredModel = String(cfg.default_model || '');
  const legacyProviders = !cfg.default_agent && configuredModel ? (data?.providers?.items || []).filter(p => p.ready && (
    p.model === configuredModel || p.models?.includes(configuredModel) || p.pinned_models?.includes(configuredModel)
  )) : [];
  const legacyProvider = legacyProviders.find(p => p.agent_id === fallback.agent)
    || (legacyProviders.length === 1 ? legacyProviders[0] : null);
  const defaultAgent = cfg.default_agent || legacyProvider?.agent_id || '';
  const defaultAvailable = defaultAgent.startsWith('route:')
    ? (data?.providers?.routing?.profiles || []).some(p => 'route:' + p.id === defaultAgent)
    : isExecAgentSelectable(defaultAgent);
  const saved = defaultAvailable
    ? { agent: defaultAgent, params: normalizeClientModelParams({ model: configuredModel, ...cfg.default_model_params }) }
    : null;
  return { ...(turn || saved || fallback), turn, saved, hasDefault: Boolean(cfg.default_agent || configuredModel), scope };
}

function renderBotReplyModel(msg) {
  return msg.model && ['provider-direct', 'deepseek-direct', 'codex-deepseek'].includes(msg.runtime)
    ? `<span class="bot-msg-ts bot-reply-model">${_botEsc(msg.model)}</span>`
    : '';
}

function consumeBotComposerExec(selection) {
  if (selection?.turn && botState.turnExecByScope.get(selection.scope) === selection.turn) {
    botState.turnExecByScope.delete(selection.scope);
  }
}

async function saveBotComposerDefault(agent, params, scope) {
  if (botState.savingExecDefault) return;
  botState.savingExecDefault = true;
  const turn = botState.turnExecByScope.get(scope);
  try {
    const saved = await api('/api/bot/config', {
      default_agent: agent,
      default_model: agent ? (params.model || '') : '',
      default_model_params: agent ? compactClientModelParams(params) : {},
    });
    botState.workspace = { ...botState.workspace, config: saved.config };
    if (botState.turnExecByScope.get(scope) === turn) botState.turnExecByScope.delete(scope);
    render();
    toast(agent ? '已设为 Bot 默认' : 'Bot 已恢复跟随工作台');
    loadBotWorkspace(true);
  } catch (err) {
    toast(err?.message || '保存 Bot 默认模型失败');
  } finally {
    botState.savingExecDefault = false;
  }
}

// ── Data Loading & SSE Sync ──────────────────────────────────────────────────

function _botPayloadFingerprint(obj) {
  if (!obj || typeof obj !== 'object') return '';
  try {
    return JSON.stringify(obj, (k, v) => (
      (k === 'generated_at' || k === 'idle_seconds' || k === 'elapsed_seconds' || k === 'last_activity_at')
        ? undefined
        : v
    ));
  } catch {
    return '';
  }
}

let _botWsLastFp = '';
let _botWsEtag = '';
let _botWsEtagKey = '';
let _botDetailLastFp = '';
let _botGraphUpdateTimer = 0;
let _botNodeStreamRaf = 0;

function _renderBotTermLinesHtml(lines, isRunning) {
  if (Array.isArray(lines) && lines.length) {
    return lines.map((ln, idx) => {
      const isLast = idx === lines.length - 1;
      const cursor = (isLast && isRunning) ? '<span class="bot-live-cursor" aria-hidden="true"></span>' : '';
      return `<div class="bot-term-line is-${_botEsc(ln.kind || 'stdout')}">${_botHighlightTermLine(ln.text)}${cursor}</div>`;
    }).join('');
  }
  return `<div class="bot-term-line is-muted">等待子 Agent 输出实时日志…${isRunning ? '<span class="bot-live-cursor" aria-hidden="true"></span>' : ''}</div>`;
}

function _botCleanPreviewText(raw) {
  const src = String(raw || '');
  const stripped = typeof stripStreamingProtocolTags === 'function' ? stripStreamingProtocolTags(src) : src;
  const cleaned = stripped
    .replace(/<br\s*\/?>/gi, ' ')
    .replace(/!?\[([^\]]+)\]\(([^)\s]+)\)/g, '$1')
    .replace(/!?\[([^\]]+)\]\((?:file:\/\/|https?:\/\/|\/)[^\s)]*$/g, '$1')
    .replace(/^\s*\|?\s*:?-{3,}:?\s*(?:\|\s*:?-{3,}:?\s*)+\|?\s*$/g, '')
    .replace(/\|/g, ' ')
    .replace(/^\s*#{1,6}\s+/g, '')
    .replace(/\*\*([^*]+)\*\*/g, '$1')
    .replace(/`([^`]+)`/g, '$1')
    .replace(/\s+/g, ' ')
    .trim()
    .slice(0, 120);
  if (!cleaned && /\[VEECO_QUESTION/i.test(src)) return '正在生成交互式选项…';
  return cleaned;
}

function _botNodeLogsCountLabel(rawStepCount, linesLen) {
  const parts = [];
  if (rawStepCount > 0) parts.push(`${rawStepCount} 步`);
  if (linesLen > 0) parts.push(`${linesLen} 行`);
  return parts.join(' · ') || '暂无明细';
}

function _patchBotNodeLiveOutputInPlace(mid, nid) {
  if (typeof document === 'undefined') return;
  if (typeof page !== 'undefined' && page !== 'bot' && page !== 'today') return;
  const det = botState.activeDetail;
  const isSingleTaskKey = String(nid || '').startsWith('task:');
  if (isSingleTaskKey) {
    if (botState.selectedMatterId !== mid) return;
  } else {
    if (botState.rightMode !== 'tracking' || botState.selectedMatterId !== mid || botState.selectedNodeId !== nid) return;
  }
  const focusNode = isSingleTaskKey ? null : ((det?.graph?.nodes || []).find(n => n.id === nid) || null);
  const liveSnap = isSingleTaskKey ? (det?.task_live || {}) : (det?.focused_node_live || {});
  const isRunning = Boolean(focusNode ? focusNode.status === 'running' : liveSnap.live_active);
  const k = `${mid}:${nid}`;
  const liveEntry = botState.liveStreamByNode[k] || {};
  const liveLines = liveEntry.lines || [];
  const latestTxt = liveLines.length
    ? String(liveLines[liveLines.length - 1].text || '').trim()
    : (focusNode?.progress_text || focusNode?.error_summary || liveSnap.progress_summary || '等待实时输出…');

  const previewEl = document.querySelector('.bot-v4-main [data-bot-live-preview]');
  if (previewEl) {
    const nextPrev = _botCleanPreviewText(latestTxt);
    if (previewEl.textContent !== nextPrev) previewEl.textContent = nextPrev;
  }
  const countEl = document.querySelector('.bot-v4-main [data-bot-live-count]');
  if (countEl) {
    const rawStepCount = Number(liveSnap.raw_step_count || (Array.isArray(liveSnap.live_steps) ? liveSnap.live_steps.length : 0));
    const nextCnt = _botNodeLogsCountLabel(rawStepCount, liveLines.length);
    if (countEl.textContent !== nextCnt) countEl.textContent = nextCnt;
  }
  if (isSingleTaskKey && typeof liveEntry.text === 'string' && liveEntry.text.trim()) {
    const bodyEl = document.querySelector('.bot-v4-main [data-bot-single-live-body]');
    if (bodyEl) {
      const nextMdHtml = _botMd(liveEntry.text, { flow: liveSnap.flow || 'brief', isStreaming: isRunning });
      if (bodyEl._lastSingleMdHtml !== nextMdHtml) {
        bodyEl._lastSingleMdHtml = nextMdHtml;
        bodyEl.innerHTML = nextMdHtml;
      }
    }
  }

  const termBox = document.querySelector('.bot-v4-main .bot-node-term-box');
  if (termBox) {
    const wasNearBottom = (termBox.scrollHeight - termBox.scrollTop - termBox.clientHeight) < 64;
    const nextHtml = _renderBotTermLinesHtml(liveLines, isRunning);
    if (termBox._lastTermHtml !== nextHtml) {
      termBox._lastTermHtml = nextHtml;
      termBox.innerHTML = nextHtml;
      if (wasNearBottom) {
        termBox.scrollTop = termBox.scrollHeight;
      }
    }
  }
  const tickerEl = document.querySelector('.bot-v4-main .bg-ticker-line');
  if (tickerEl) {
    const nextTickerHtml = `${_botEsc(latestTxt)}${isRunning ? '<span class="bot-live-cursor" aria-hidden="true"></span>' : ''}`;
    if (tickerEl._lastTickerHtml !== nextTickerHtml) {
      tickerEl._lastTickerHtml = nextTickerHtml;
      tickerEl.innerHTML = nextTickerHtml;
    }
  }
}

async function _fetchBotWorkspacePayload(qsStr, { useEtag = false } = {}) {
  const url = '/api/bot/v4/workspace?' + qsStr;
  const headers = {};
  if (useEtag && _botWsEtag && _botWsEtagKey === qsStr) {
    headers['If-None-Match'] = _botWsEtag;
  }
  const config = { headers };
  if (typeof AbortSignal !== 'undefined' && typeof AbortSignal.timeout === 'function') {
    config.signal = AbortSignal.timeout(25000);
  }
  const res = await fetch(url, config);
  if (res.status === 304) {
    const etag304 = res.headers.get('ETag');
    if (etag304) {
      _botWsEtag = etag304;
      _botWsEtagKey = qsStr;
    }
    return null;
  }
  const txt = await res.text();
  let result = {};
  if (txt) {
    try {
      result = JSON.parse(txt);
    } catch {
      if (!res.ok) {
        const e = new Error(`请求失败 (HTTP ${res.status})`);
        e.status = res.status;
        throw e;
      }
      throw new Error('服务返回了非 JSON 响应');
    }
  }
  if (!res.ok) {
    const e = new Error(result.error || `请求失败 (HTTP ${res.status})`);
    e.status = res.status;
    e.data = result;
    throw e;
  }
  const etag = res.headers.get('ETag');
  if (etag) {
    _botWsEtag = etag;
    _botWsEtagKey = qsStr;
  } else if (_botWsEtagKey === qsStr) {
    _botWsEtag = '';
  }
  return result;
}

async function loadBotWorkspace(force = false, opts = {}) {
  const quiet = Boolean(opts?.quiet);
  if (_botWsPromise && (!force || quiet)) {
    return _botWsPromise;
  }
  if (botState.loaded && !force) return;
  const seq = ++_botWsSeq;
  const reqLine = botState.line || '';
  const reqTab = botState.tab || 'all';
  const reqSub = (botState.sub && botState.sub !== 'all') ? botState.sub : '';
  const reqQuery = botState.query || '';
  const wasLoaded = Boolean(botState.loaded);
  const prevFp = _botWsLastFp;
  const prevSelMatter = botState.selectedMatterId;
  const prevRightMode = botState.rightMode;
  if (!wasLoaded) botState.loading = true;
  botState.error = '';
  const qs = new URLSearchParams();
  if (reqLine) qs.set('line', reqLine);
  qs.set('tab', reqTab);
  if (reqSub) qs.set('sub', reqSub);
  if (reqQuery) qs.set('q', reqQuery);
  const qsStr = qs.toString();

  let shouldRender = !quiet || !wasLoaded;
  const useEtag = Boolean(quiet && wasLoaded && !reqQuery && _botWsEtag && _botWsEtagKey === qsStr);
  const p = _fetchBotWorkspacePayload(qsStr, { useEtag })
    .then(async res => {
      const curSub = (botState.sub && botState.sub !== 'all') ? botState.sub : '';
      if (seq !== _botWsSeq || reqTab !== (botState.tab || 'all') || reqSub !== curSub || reqLine !== (botState.line || '') || reqQuery !== (botState.query || '')) return;
      if (res === null) {
        if (reqQuery === (botState.query || '')) botState.searchLoading = false;
        return;
      }
      const nextFp = _botPayloadFingerprint(res);
      const dataChanged = !wasLoaded || !prevFp || !nextFp || nextFp !== prevFp;
      botState.workspace = res || botState.workspace;
      if (Array.isArray(botState.workspace?.bot_group?.members) && botState.workspace.bot_group.members.length) {
        _writeBotRosterCache(botState.workspace.bot_group.members);
      }
      if (nextFp) _botWsLastFp = nextFp;
      botState.loaded = true;
      const curActiveBot = _getActiveBotMember();
      const curBotBoundLine = (curActiveBot && !curActiveBot.is_master && curActiveBot.line) ? curActiveBot.line : '';
      botState.dispatchLine = curBotBoundLine || ((botState.line && !botState.softLinePrefDismissed) ? botState.line : '');
      _botSyncDataSummary();
      _botSyncCooldownTicker();
      // Respect free-chat ('chat'), 'overview', 'task', and 'rules' modes: never hijack the user into a random matter!
      const flat = Array.isArray(res?.matters) ? res.matters : [];
      const archivedFlat = Array.isArray(res?.archived_matters) ? res.archived_matters : [];
      const searchFlat = Array.isArray(res?.search?.items) ? res.search.items : [];
      if (reqQuery === (botState.query || '')) botState.searchLoading = false;
      if (botState.rightMode === 'chat' || botState.rightMode === 'overview') {
        if (!botState.threadLoaded) ensureBotThread(false);
      } else if (botState.rightMode !== 'rules' && botState.rightMode !== 'task') {
        const activeBucket = String(botState.activeDetail?.matter?.bucket || '').trim();
        const stillExists = botState.selectedMatterId
          && (flat.some(m => m.id === botState.selectedMatterId)
            || (!opts.activeOnly && archivedFlat.some(m => m.id === botState.selectedMatterId))
            || (!opts.activeOnly && searchFlat.some(m => m.id === botState.selectedMatterId)));
        if (!botState.selectedMatterId) {
          botState.selectedNodeId = '';
          botState.activeDetail = null;
          botState.rightMode = 'chat';
          if (!botState.threadLoaded) ensureBotThread(false);
        } else if (opts.activeOnly && !stillExists && !opts.keepSelection) {
          const sameTabActiveAdvance = !activeBucket
            || (reqTab === 'all' && (activeBucket === 'todo' || activeBucket === 'tracking'))
            || activeBucket === reqTab;
          if (sameTabActiveAdvance && flat.length) {
            // After explicitly accepting/archiving an item in the active view, advance to the next item
            const pick = (botState.tab === 'tracking' ? flat.find(m => m.is_multi_task) : null) || flat[0];
            botState.selectedMatterId = pick.id;
            botState.selectedNodeId = '';
            if (pick.is_multi_task && botState.expandedMatterTrees[pick.id] === undefined) {
              botState.expandedMatterTrees[pick.id] = true;
            }
            botState.rightMode = (pick.bucket === 'tracking' || pick.is_multi_task) ? 'tracking' : 'matter';
            await loadBotMatterDetail(botState.selectedMatterId, '', true);
          } else {
            botState.selectedMatterId = '';
            botState.selectedNodeId = '';
            botState.activeDetail = null;
            botState.rightMode = 'chat';
            if (!botState.threadLoaded) ensureBotThread(false);
          }
        }
      }
      if (dataChanged || botState.selectedMatterId !== prevSelMatter || botState.rightMode !== prevRightMode) {
        shouldRender = true;
      }
    })
    .catch(err => {
      if (seq !== _botWsSeq) return;
      botState.error = err?.message || '加载 Veeco Bot 工作台失败';
      shouldRender = true;
    })
    .finally(() => {
      if (seq !== _botWsSeq) return;
      botState.loading = false;
      if (reqQuery === (botState.query || '')) botState.searchLoading = false;
      if (_botWsPromise === p) _botWsPromise = null;
      if (!shouldRender) return;
      const ae = typeof document !== 'undefined' ? document.activeElement : null;
      const inRulesEditor = Boolean(
        botState.rightMode === 'rules'
        && ae
        && ae.closest?.('.bot-habit-editor, .bot-habit-revoke-bar, .bot-lesson-row.is-editing')
      );
      const inGroupModalOrCtx = Boolean(
        ae && ae.closest?.('.bot-create-modal, .bot-ctx-drawer, .bot-profile-modal')
      );
      if (!inRulesEditor && !inGroupModalOrCtx && typeof page !== 'undefined' && (page === 'bot' || page === 'today') && typeof render === 'function') {
        render({ quietPoll: quiet });
      }
    });
  _botWsPromise = p;
  return p;
}

async function loadBotOverview(force = false, opts = {}) {
  return loadBotWorkspace(force, opts);
}

function _getBotHistoryState(botId) {
  const bid = String(botId || botState.activeBotId || 'master').trim() || 'master';
  if (!botState.memberHistory[bid]) {
    botState.memberHistory[bid] = {
      activeThreadId: '',
      sessions: [],
      hasMore: false,
      totalSessions: 0,
      nextCursor: null,
      loading: false,
      initialLoaded: false,
      metaLoaded: false,
      reqSeq: 0,
    };
  }
  return botState.memberHistory[bid];
}

function _mergePrependedHistorySessions(existingSessions, olderSessions) {
  const existing = Array.isArray(existingSessions) ? existingSessions : [];
  const older = Array.isArray(olderSessions) ? olderSessions.filter(s => s && s.thread_id) : [];
  if (!older.length) return existing;
  if (!existing.length) return older.map(s => ({ ...s, messages: Array.isArray(s.messages) ? [...s.messages] : [] }));

  const out = older.map(s => ({ ...s, messages: Array.isArray(s.messages) ? [...s.messages] : [] }));
  const seenIds = new Set(out.map(s => s.thread_id));
  const lastOlder = out[out.length - 1];
  const firstExisting = existing[0];

  let startIdx = 0;
  if (lastOlder && firstExisting && lastOlder.thread_id === firstExisting.thread_id) {
    const olderMsgs = Array.isArray(lastOlder.messages) ? lastOlder.messages : [];
    const curMsgs = Array.isArray(firstExisting.messages) ? firstExisting.messages : [];
    const seenMsgIds = new Set(olderMsgs.map(m => m?.id).filter(Boolean));
    const mergedMsgs = [...olderMsgs];
    for (const m of curMsgs) {
      if (m?.id && seenMsgIds.has(m.id)) continue;
      mergedMsgs.push(m);
    }
    out[out.length - 1] = {
      ...firstExisting,
      ...lastOlder,
      partial_top: Boolean(lastOlder.partial_top),
      messages: mergedMsgs,
    };
    startIdx = 1;
  }

  for (let i = startIdx; i < existing.length; i += 1) {
    const s = existing[i];
    if (!s?.thread_id || seenIds.has(s.thread_id)) continue;
    seenIds.add(s.thread_id);
    out.push(s);
  }
  return out;
}

function _getBotChatScrollEl(bid) {
  if (typeof document === 'undefined') return null;
  const key = `bot:${bid}`;
  return Array.from(document.querySelectorAll('.bot-v4-stream-scroll[data-chat-scroll="1"]'))
    .find(el => (el.dataset?.chatScrollKey || '') === key) || null;
}

function _syncBotHistoryMeta(botId, activeThreadId, historyMeta) {
  const bid = String(botId || botState.activeBotId || 'master').trim() || 'master';
  const tid = String(activeThreadId || '').trim();
  const hist = _getBotHistoryState(bid);
  if (tid && hist.activeThreadId !== tid) {
    hist.activeThreadId = tid;
    hist.sessions = [];
    hist.hasMore = false;
    hist.totalSessions = 0;
    hist.nextCursor = null;
    hist.loading = false;
    hist.initialLoaded = false;
    hist.metaLoaded = false;
    hist.reqSeq = (hist.reqSeq || 0) + 1;
  }
  if (historyMeta && typeof historyMeta === 'object') {
    hist.metaLoaded = true;
    hist.totalSessions = Number(historyMeta.total_sessions || 0);
    if (!hist.initialLoaded) {
      hist.hasMore = Boolean(historyMeta.has_more);
    }
  }
  if (hist.hasMore && !hist.initialLoaded && !hist.loading) {
    _loadBotHistoryPage(bid, { initial: true });
  }
}

async function _loadBotHistoryPage(botId, { initial = false, fromButton = false } = {}) {
  const bid = String(botId || botState.activeBotId || 'master').trim() || 'master';
  const hist = _getBotHistoryState(bid);
  if (hist.loading) return null;
  if (!initial && !hist.hasMore) return null;

  const activeTh = botState.memberThreads[bid] || ((botState.thread?._botMemberId || 'master') === bid ? botState.thread : null);
  const activeTid = String(activeTh?.id || hist.activeThreadId || '').trim();
  if (!activeTid) return null;
  hist.activeThreadId = activeTid;

  const params = new URLSearchParams();
  params.set('limit', String(initial ? 20 : 28));
  params.set('active_thread_id', activeTid);
  if (!initial && hist.nextCursor) {
    if (hist.nextCursor.before_thread_id) params.set('before_thread_id', String(hist.nextCursor.before_thread_id));
    if (hist.nextCursor.before_msg_created) params.set('before_msg_created', String(hist.nextCursor.before_msg_created));
    if (hist.nextCursor.before_msg_rowid) params.set('before_msg_rowid', String(hist.nextCursor.before_msg_rowid));
  }

  const reqSeq = (hist.reqSeq || 0) + 1;
  hist.reqSeq = reqSeq;
  hist.loading = true;
  const isVisibleNow = () => (typeof page !== 'undefined' && (page === 'bot' || page === 'today'))
    && botState.rightMode === 'chat'
    && (botState.activeBotId || 'master') === bid;

  if (!initial && isVisibleNow()) {
    const topEl = _getBotChatScrollEl(bid)?.querySelector('.bot-history-top');
    if (topEl) {
      topEl.classList.add('is-loading');
      topEl.innerHTML = '<span>正在加载更早会话…</span>';
    }
  }

  const epBase = bid === 'master'
    ? '/api/bot/thread/history'
    : `/api/bot/group/members/${encodeURIComponent(bid)}/thread/history`;
  try {
    const res = await api(`${epBase}?${params.toString()}`);
    if (hist.reqSeq !== reqSeq || hist.activeThreadId !== activeTid) return null;

    const visible = isVisibleNow();
    const scBefore = visible ? _getBotChatScrollEl(bid) : null;
    const prevScrollHeight = scBefore ? scBefore.scrollHeight : 0;
    const prevScrollTop = scBefore ? scBefore.scrollTop : 0;
    const prevDistFromBottom = scBefore ? (scBefore.scrollHeight - scBefore.scrollTop - scBefore.clientHeight) : 0;
    const wasNearBottom = scBefore
      ? (!(typeof _chatUserScrolledUp !== 'undefined' && _chatUserScrolledUp) && prevDistFromBottom < 64)
      : true;

    const incoming = Array.isArray(res?.sessions) ? res.sessions : [];
    hist.sessions = _mergePrependedHistorySessions(hist.sessions, incoming);
    hist.hasMore = Boolean(res?.has_more);
    hist.nextCursor = res?.next_cursor || null;
    hist.totalSessions = Number(res?.total_sessions ?? hist.totalSessions);
    hist.initialLoaded = true;
    hist.metaLoaded = true;
    hist.loading = false;

    if (visible && typeof render === 'function') {
      if (initial && wasNearBottom) {
        if (typeof pinChatBottom !== 'undefined') pinChatBottom = true;
        render({ quietPoll: true });
      } else {
        if (typeof pinChatBottom !== 'undefined') pinChatBottom = false;
        if (typeof cancelChatBottomPin === 'function') cancelChatBottomPin();
        if (fromButton && typeof _chatUserScrolledUp !== 'undefined') _chatUserScrolledUp = true;
        render({ quietPoll: true, suppressChatAutoFollow: true });
        const scAfter = _getBotChatScrollEl(bid);
        if (scAfter && prevScrollHeight > 0) {
          const deltaH = scAfter.scrollHeight - prevScrollHeight;
          if (deltaH > 0) {
            const revealOffset = (fromButton && prevScrollTop <= 40)
              ? Math.min(220, Math.round((scAfter.clientHeight || 600) * 0.35))
              : 0;
            const nextTop = Math.max(0, prevScrollTop + deltaH - revealOffset);
            if (typeof _markChatProgrammaticScroll === 'function') {
              _markChatProgrammaticScroll(240, { el: scAfter, top: nextTop, toBottom: false });
            }
            scAfter.scrollTop = nextTop;
            if (typeof _chatUserScrolledUp !== 'undefined') {
              const afterDist = scAfter.scrollHeight - nextTop - scAfter.clientHeight;
              if (fromButton || afterDist > 24) _chatUserScrolledUp = true;
            }
          }
        }
      }
    }
    return res;
  } catch {
    if (hist.reqSeq === reqSeq) {
      hist.loading = false;
      if (isVisibleNow() && typeof render === 'function') {
        render({ quietPoll: true, suppressChatAutoFollow: true });
      }
    }
    return null;
  } finally {
    if (hist.reqSeq === reqSeq) {
      hist.loading = false;
    }
  }
}

async function ensureBotThread(force = false, targetBotId = '') {
  const bid = String(targetBotId || botState.activeBotId || 'master').trim() || 'master';
  if (_botThreadPromise && !force) {
    await _botThreadPromise;
    if (botState.thread?.id && (botState.thread._botMemberId || 'master') === bid) return botState.thread;
  }
  if (!force && botState.memberThreads[bid]?.id) {
    botState.thread = botState.memberThreads[bid];
    botState.threadLoaded = true;
    if (typeof activeThread !== 'undefined' && (page === 'bot' || page === 'today') && !botState.activeDetail?.thread?.id) {
      activeThread = botState.thread;
    }
    const hist = _getBotHistoryState(bid);
    if (!hist.loading && ((hist.hasMore && !hist.initialLoaded) || (!hist.metaLoaded && botState.thread?.id))) {
      _loadBotHistoryPage(bid, { initial: true });
    }
    return botState.thread;
  }
  if (botState.threadLoaded && botState.thread?.id && !force && (botState.thread._botMemberId || 'master') === bid) {
    return botState.thread;
  }
  botState.threadLoading = true;
  const endpoint = bid === 'master'
    ? '/api/bot/thread'
    : `/api/bot/group/members/${encodeURIComponent(bid)}/thread`;
  _botThreadPromise = api(endpoint)
    .then(res => {
      if (res?.thread) {
        let nextMsgs = Array.isArray(res.thread.messages) ? [...res.thread.messages] : [];
        const existingTh = botState.memberThreads[bid] || ((botState.thread?._botMemberId || 'master') === bid ? botState.thread : null);
        const existingMsgs = Array.isArray(existingTh?.messages) ? existingTh.messages : [];
        const trailingPending = existingMsgs.length ? existingMsgs[existingMsgs.length - 1] : null;
        if (_isBotThinkingMatch({ botId: bid })
            && trailingPending
            && trailingPending.role === 'user'
            && String(trailingPending.id || '').startsWith('pending-')) {
          const serverHasSamePending = nextMsgs.some(m => m && m.role === 'user'
            && String(m.content || '').trim() === String(trailingPending.content || '').trim()
            && Number(m.created || 0) >= Number(trailingPending.created || 0) - 5);
          if (!serverHasSamePending) {
            nextMsgs.push(trailingPending);
          }
        }
        const th = { ...res.thread, messages: nextMsgs, isBotThread: true, _botMemberId: bid };
        botState.memberThreads[bid] = th;
        _syncBotHistoryMeta(bid, th.id, res.history_meta);
        if ((botState.activeBotId || 'master') === bid) {
          botState.thread = th;
          botState.threadLoaded = true;
          if (typeof activeThread !== 'undefined' && (page === 'bot' || page === 'today') && !botState.activeDetail?.thread?.id) {
            activeThread = th;
          }
          if ((page === 'bot' || page === 'today') && botState.rightMode === 'chat' && typeof render === 'function') {
            render({ quietPoll: true });
          }
        }
      }
      return botState.thread;
    })
    .catch(() => null)
    .finally(() => {
      botState.threadLoading = false;
      _botThreadPromise = null;
    });
  return _botThreadPromise;
}

async function loadBotMatterDetail(matterId, focusNodeId = '', silent = false, opts = {}) {
  const mid = String(matterId || '').trim();
  if (!mid) return null;
  const quiet = Boolean(opts?.quiet);
  const seq = ++_botDetailSeq;
  const qs = focusNodeId ? ('?node=' + encodeURIComponent(focusNodeId)) : '';
  const prevMid = botState.selectedMatterId;
  const prevNid = botState.selectedNodeId;
  const prevFp = _botDetailLastFp;
  const p = api(`/api/bot/matters/${encodeURIComponent(mid)}${qs}`)
    .then(det => {
      if (seq !== _botDetailSeq || (opts.acceptDetail && !opts.acceptDetail(det))) return null;
      const nextFp = _botPayloadFingerprint(det);
      botState.activeDetail = det;
      botState.selectedMatterId = mid;
      const g = det?.graph;
      const nextNid = focusNodeId || g?.default_focus_node_id || '';
      botState.selectedNodeId = nextNid;
      if (prevMid !== mid || prevNid !== nextNid) {
        botState.dagComposerTarget = 'node';
      }
      botState.dispatchLine = det?.matter?.line || ((botState.line && !botState.softLinePrefDismissed) ? botState.line : '');
      if (det?.matter?.bucket === 'tracking' || g?.is_multi_task) {
        botState.rightMode = 'tracking';
        if (g?.is_multi_task && botState.expandedMatterTrees[mid] === undefined) {
          botState.expandedMatterTrees[mid] = true;
        }
      } else {
        botState.rightMode = 'matter';
      }
      const embTid = g?.is_multi_task
        ? String(det?.focused_node_live?.linked_task_id || (g.nodes || []).find(n => n.id === nextNid)?.linked_task_id || '')
        : String(det?.task_live?.task_id || '');
      if (embTid && typeof fetchSessionTaskDetail === 'function') {
        fetchSessionTaskDetail(embTid);
      }
      if (det?.thread && typeof activeThread !== 'undefined' && (page === 'bot' || page === 'today')) {
        activeThread = { ...det.thread, isBotThread: true };
      }
      if (det?.focused_node_live && nextNid) {
        const liveKey = `${mid}:${nextNid}`;
        const existingLive = botState.liveStreamByNode[liveKey];
        const serverLines = det.focused_node_live.stream_lines || [];
        const isLiveStreamingSameNode = Boolean(_botNodeEs && _botNodeEsTask && _botNodeEsTask === String(det.focused_node_live.linked_task_id || '') && existingLive?.lines?.length > serverLines.length);
        if (!isLiveStreamingSameNode) {
          botState.liveStreamByNode[liveKey] = {
            lines: serverLines,
            active: Boolean(det.focused_node_live.live_active),
          };
        }
      } else if (det?.task_live?.task_id) {
        const sKey = `${mid}:task:${det.task_live.task_id}`;
        const existingLive = botState.liveStreamByNode[sKey];
        const serverLines = det.task_live.stream_lines || [];
        const serverText = String(det.task_live.stream_text || det.task_live.result_summary || '');
        const isLiveStreamingSame = Boolean(_botNodeEs && _botNodeEsTask && _botNodeEsTask === String(det.task_live.task_id) && ((existingLive?.lines?.length || 0) > serverLines.length || (existingLive?.text?.length || 0) > serverText.length));
        if (!isLiveStreamingSame) {
          botState.liveStreamByNode[sKey] = {
            lines: serverLines,
            text: serverText,
            active: Boolean(det.task_live.live_active),
          };
        }
      }
      const changed = !quiet || prevMid !== mid || prevNid !== nextNid || !prevFp || !nextFp || prevFp !== nextFp;
      const switchedTarget = prevMid !== mid || prevNid !== nextNid;
      if (nextFp) _botDetailLastFp = nextFp;
      _syncBotStreams();
      if (!silent && changed && typeof render === 'function') {
        render({ quietPoll: quiet });
        if (switchedTarget && typeof document !== 'undefined') {
          const nodeSc = document.querySelector('.bot-v4-stream-scroll.is-node-live');
          if (nodeSc) nodeSc.scrollTop = 0;
        }
      }
      return det;
    })
    .catch(err => {
      if (seq !== _botDetailSeq) return null;
      if (!silent && typeof toast === 'function') toast(err?.message || '加载事项详情失败');
      return null;
    });
  _botDetailPromise = p;
  return p;
}

function _syncBotStreams() {
  if (typeof EventSource === 'undefined') return;
  if (typeof page !== 'undefined' && page !== 'bot' && page !== 'today') {
    _botCloseStreams();
    return;
  }
  const det = botState.activeDetail;
  const mid = det?.matter?.id || '';
  const isTracking = botState.rightMode === 'tracking' && det?.graph?.is_multi_task;

  // 1. Graph topology SSE stream
  if (isTracking && mid) {
    if (_botGraphEsMatter !== mid) {
      if (_botGraphEs) { try { _botGraphEs.close(); } catch {} }
      _botGraphEsMatter = mid;
      try {
        const es = new EventSource(`/api/bot/matters/${encodeURIComponent(mid)}/graph-stream`);
        es.addEventListener('node_update', () => {
          if (_botGraphUpdateTimer) clearTimeout(_botGraphUpdateTimer);
          _botGraphUpdateTimer = setTimeout(() => {
            _botGraphUpdateTimer = 0;
            if (botState.selectedMatterId !== mid) return;
            loadBotMatterDetail(mid, botState.selectedNodeId, false, { quiet: true });
            loadBotWorkspace(true, { quiet: true });
          }, 80);
        });
        es.addEventListener('node_interject', () => {
          loadBotMatterDetail(mid, botState.selectedNodeId, false, { quiet: true });
        });
        es.onerror = () => {
          try { es.close(); } catch {}
          if (_botGraphEs === es) {
            _botGraphEs = null;
            _botGraphEsMatter = '';
          }
        };
        _botGraphEs = es;
      } catch {}
    }
  } else if (_botGraphEs) {
    try { _botGraphEs.close(); } catch {}
    _botGraphEs = null;
    _botGraphEsMatter = '';
  }

  // 2. Selected node OR single-task live output SSE stream
  const singleLive = (!isTracking && (botState.rightMode === 'tracking' || botState.rightMode === 'matter') && det?.task_live?.task_id)
    ? det.task_live
    : null;
  const linkedTid = isTracking
    ? String(det?.focused_node_live?.linked_task_id || '')
    : String(singleLive?.task_id || '');
  const nid = isTracking
    ? (botState.selectedNodeId || '')
    : (singleLive?.task_id ? `task:${singleLive.task_id}` : '');
  const streamActive = isTracking
    ? Boolean(det?.focused_node_live?.live_active)
    : Boolean(singleLive?.live_active);
  const ownedByCoreStream = Boolean(
    linkedTid
    && typeof renderTaskCoreConversation === 'function'
    && getBotEmbeddedTaskId() === linkedTid
    && (typeof data !== 'undefined' && Array.isArray(data?.tasks) && data.tasks.some(x => x && x.id === linkedTid))
  );
  if (linkedTid && streamActive && mid && !ownedByCoreStream) {
    if (_botNodeEsTask !== linkedTid) {
      if (_botNodeEs) { try { _botNodeEs.close(); } catch {} }
      _botNodeEsTask = linkedTid;
      try {
        const nes = new EventSource(`/api/task/${encodeURIComponent(linkedTid)}/stream`);
        const appendLine = (kind, txt, isTextDelta = false) => {
          const raw = String(txt || '');
          const hasLeadingNewline = /^\r?\n/.test(raw);
          const clean = raw.trim();
          const k = `${mid}:${nid}`;
          const cur = botState.liveStreamByNode[k] || { lines: [], text: '', active: true };
          if (isTextDelta && raw) {
            cur.text = ((cur.text || '') + raw).slice(-12000);
          }
          if (!clean) {
            if (!isTextDelta) return;
          } else {
            const prev = cur.lines[cur.lines.length - 1];
            if (kind === 'stdout' && !hasLeadingNewline && prev && prev.kind === 'stdout' && prev.text.length < 180 && !clean.includes('\n')) {
              cur.lines = [...cur.lines.slice(0, -1), { kind: 'stdout', text: (prev.text + clean).slice(0, 320) }];
            } else {
              const parts = clean.split(/\r?\n/).map(s => s.trim()).filter(Boolean).slice(-6);
              const nextLines = [...cur.lines];
              for (const p of parts) nextLines.push({ kind, text: p.slice(0, 320) });
              cur.lines = nextLines.slice(-24);
            }
          }
          botState.liveStreamByNode[k] = cur;
          if (typeof requestAnimationFrame === 'function') {
            if (!_botNodeStreamRaf) {
              _botNodeStreamRaf = requestAnimationFrame(() => {
                _botNodeStreamRaf = 0;
                _patchBotNodeLiveOutputInPlace(mid, nid);
              });
            }
          } else {
            _patchBotNodeLiveOutputInPlace(mid, nid);
          }
        };
        nes.addEventListener('text_delta', ev => {
          try { const d = JSON.parse(ev.data); appendLine('stdout', d.delta || d.text || '', true); } catch {}
        });
        nes.addEventListener('tool_start', ev => {
          try { const d = JSON.parse(ev.data); appendLine('cmd', d.label || d.cmd || d.name || ''); } catch {}
        });
        nes.addEventListener('tool_end', ev => {
          try {
            const d = JSON.parse(ev.data);
            if (d.output) appendLine('stdout', String(d.output).split(/\r?\n/).filter(Boolean).slice(-2).join('\n'));
            else if (d.label) appendLine('log', `✓ ${d.label}`);
          } catch {}
        });
        nes.addEventListener('status', ev => {
          try { const d = JSON.parse(ev.data); appendLine('log', d.status_line || d.message || ''); } catch {}
        });
        nes.addEventListener('stage_start', () => {
          loadBotMatterDetail(mid, isTracking ? nid : '', false, { quiet: true });
          loadBotWorkspace(true, { quiet: true });
        });
        nes.addEventListener('done', () => {
          try { nes.close(); } catch {}
          if (_botNodeEs === nes) { _botNodeEs = null; _botNodeEsTask = ''; }
          loadBotMatterDetail(mid, isTracking ? nid : '', false, { quiet: true });
          loadBotWorkspace(true, { quiet: true });
        });
        nes.onerror = () => {
          try { nes.close(); } catch {}
          if (_botNodeEs === nes) { _botNodeEs = null; _botNodeEsTask = ''; }
        };
        _botNodeEs = nes;
      } catch {}
    }
  } else if (_botNodeEs) {
    try { _botNodeEs.close(); } catch {}
    _botNodeEs = null;
    _botNodeEsTask = '';
  }
}

// ── Focused Context Payload for /api/agent/chat ──────────────────────────────

function buildBotFocusedContextPayload() {
  if (botState.rightMode === 'rules' || botState.rightMode === 'overview') return null;
  if (botState.rightMode === 'chat') {
    const bm = _getActiveBotMember();
    if (bm && !bm.is_master) {
      return {
        focus_kind: 'bot_member',
        bot_id: bm.id,
        bot_name: bm.name,
        line: bm.line || '',
      };
    }
    return null;
  }
  const det = botState.activeDetail;
  if (!det?.matter) return null;
  const m = det.matter;
  const g = det.graph;
  if (botState.rightMode === 'tracking' && g?.is_multi_task && botState.selectedNodeId && botState.dagComposerTarget !== 'matter') {
    const nd = (g.nodes || []).find(n => n.id === botState.selectedNodeId);
    if (nd) {
      return {
        focus_kind: 'node',
        matter_id: m.id,
        matter_title: m.title,
        node_id: nd.id,
        node_slug: nd.slug || nd.title,
        node_status: nd.status,
        runner: nd.runner || '',
        progress_text: nd.progress_text || '',
        error_summary: nd.error_summary || '',
        linked_task_id: nd.linked_task_id || '',
        title: nd.slug || nd.title,
        line: m.line || '',
      };
    }
  }
  return {
    focus_kind: 'matter',
    id: m.id,
    matter_id: m.id,
    source: 'local',
    bucket: m.bucket,
    sub_bucket: m.sub_bucket,
    title: m.title,
    summary: (m.digest_md || '').slice(0, 400),
    line: m.line || '',
    line_name: m.line_name || '',
  };
}

// ── Sidebar Pin (Global Veeco Rail) ──────────────────────────────────────────

function renderBotSidebarPinHtml() {
  const b = (typeof data !== 'undefined' && data?.bot) ? data.bot : {};
  const counts = b.counts || botState.workspace?.counts || {};
  const todoN = Number(counts.todo ?? counts.action_required ?? 0);
  const trackN = Number(counts.tracking ?? counts.in_progress ?? 0);
  const blkN = Number(counts.tracking_blocked ?? 0);
  const active = typeof page !== 'undefined' && (page === 'bot' || page === 'today');
  const preview = b.top_preview || (todoN > 0 ? `待处理 ${todoN} · 进行中 ${trackN}` : '一切井然有序 · 发一句话给 Bot');
  const avIcon = (typeof ICONS !== 'undefined' && ICONS.botNav) ? ICONS.botNav : 'V';
  const name = _getBotGroupMembers().find(member => member.is_master)?.name || 'Veeco Bot';
  return `<button type="button" class="sb-bot-pin${active ? ' is-active' : ''}" data-cmd="page" data-key="bot" aria-current="${active ? 'page' : 'false'}">
    <span class="sb-bot-av" aria-hidden="true">${avIcon}</span>
    <span class="sb-bot-body">
      <span class="sb-bot-head-row">
        <span class="sb-bot-name">${_botEsc(name)}</span>
        ${blkN > 0 ? '<span class="sb-bot-red-dot" aria-label="有阻塞任务"></span>' : ''}
      </span>
      <span class="sb-bot-preview">${_botEsc(preview)}</span>
    </span>
    ${todoN > 0 ? `<span class="sb-bot-badge">${todoN}</span>` : ''}
  </button>`;
}

// ── Narrow Left Bot Group Rail (64px, Grokbot-Inspired) ──────────────────────

function _renderBotGroupRailButtonHtml(bot, shortcutIndex = 0) {
  const isActive = botState.rightMode === 'chat' && (botState.activeBotId || 'master') === bot.id;
  const isMaster = Boolean(bot.is_master);
  const tone = _botStatusTone(bot.status);
  const pipHtml = (!isMaster && _botHasActiveStatusSignal(tone))
    ? `<span class="bot-status-pip is-${tone}" aria-hidden="true"></span>`
    : '';
  const hasShortcut = Number.isInteger(shortcutIndex) && shortcutIndex >= 1 && shortcutIndex <= 9;
  const shortcutAttr = hasShortcut ? ` data-bot-shortcut="${shortcutIndex}"` : '';
  const shortcutBadgeHtml = hasShortcut
    ? `<span class="bot-shortcut-badge" aria-hidden="true">${shortcutIndex}</span>`
    : '';
  return `<button type="button" class="bot-avatar-btn${isMaster ? ' is-master' : ''}${isActive ? ' is-active' : ''}" data-cmd="botselectmember" data-key="${_botEsc(bot.id)}" data-bot-tip-id="${_botEsc(bot.id)}"${shortcutAttr} aria-label="${_botEsc(bot.name)}" aria-current="${isActive ? 'page' : 'false'}">` +
    `${_renderBotMascot(bot.shape, bot.color, 'bot-mascot-svg', isMaster)}` +
    pipHtml +
    shortcutBadgeHtml +
  `</button>`;
}

// ── Rich Bot Rail Hover Info + Summary Panel (#apBotHoverCard) ───────────────

const _botHoverState = {
  botId: '',
  triggerEl: null,
  showTimer: 0,
  hideTimer: 0,
  pointerInTrigger: false,
  pointerInCard: false,
  suppressedBotId: '',
  suppressedX: -9999,
  suppressedY: -9999,
  lastHideAt: 0,
  lastHtml: '',
};

function _ensureBotHoverCardEl() {
  if (typeof document === 'undefined') return null;
  let el = document.getElementById('apBotHoverCard');
  const openDlg = document.querySelector('dialog[open]');
  const fsEl = document.fullscreenElement;
  const mount = fsEl || openDlg || document.body;
  if (!el) {
    el = document.createElement('div');
    el.id = 'apBotHoverCard';
    el.className = 'ap-bot-hover-card';
    el.setAttribute('role', 'region');
    el.setAttribute('aria-label', 'Bot 信息与总结面板');
    el.addEventListener('pointerenter', () => {
      _botHoverState.pointerInCard = true;
      _botHoverState.pointerInTrigger = false;
      if (_botHoverState.hideTimer) {
        clearTimeout(_botHoverState.hideTimer);
        _botHoverState.hideTimer = 0;
      }
    });
    el.addEventListener('pointerleave', e => {
      _botHoverState.pointerInCard = false;
      const relBtn = e.relatedTarget?.closest?.('.bot-avatar-btn[data-bot-tip-id]');
      if (relBtn) {
        _botHoverState.pointerInTrigger = true;
        return;
      }
      _botHoverState.pointerInTrigger = false;
      _scheduleHideBotHoverCard(220);
    });
    el.addEventListener('click', e => {
      const actBtn = e.target?.closest?.('[data-cmd]');
      if (!actBtn) return;
      // Close hover panel cleanly right after action command bubbles/executes
      setTimeout(() => hideBotHoverCard(true), 0);
    });
  }
  if (el.parentNode !== mount) mount.appendChild(el);
  return el;
}

function _clearBotHoverTimers() {
  if (_botHoverState.showTimer) {
    clearTimeout(_botHoverState.showTimer);
    _botHoverState.showTimer = 0;
  }
  if (_botHoverState.hideTimer) {
    clearTimeout(_botHoverState.hideTimer);
    _botHoverState.hideTimer = 0;
  }
}

function _isBotHoverCardOpen() {
  if (typeof document === 'undefined') return false;
  const el = document.getElementById('apBotHoverCard');
  return Boolean(el && el.classList.contains('is-open'));
}

function _getBotHoverTriggerEl() {
  return _botHoverState.triggerEl;
}

function isBotHoverCardPointerActive() {
  return Boolean(_botHoverState.pointerInTrigger || _botHoverState.pointerInCard);
}

function _scheduleHideBotHoverCard(delay = 220) {
  if (_botHoverState.showTimer) {
    clearTimeout(_botHoverState.showTimer);
    _botHoverState.showTimer = 0;
  }
  if (_botHoverState.hideTimer) clearTimeout(_botHoverState.hideTimer);
  _botHoverState.hideTimer = setTimeout(() => {
    _botHoverState.hideTimer = 0;
    if (_botHoverState.pointerInTrigger || _botHoverState.pointerInCard) return;
    hideBotHoverCard(true);
  }, delay);
}

function hideBotHoverCard(force = false) {
  if (!force && (_botHoverState.pointerInTrigger || _botHoverState.pointerInCard)) return;
  _clearBotHoverTimers();
  const wasOpen = _isBotHoverCardOpen();
  _botHoverState.botId = '';
  _botHoverState.triggerEl = null;
  _botHoverState.pointerInTrigger = false;
  _botHoverState.pointerInCard = false;
  _botHoverState.lastHtml = '';
  if (typeof document === 'undefined') return;
  const el = document.getElementById('apBotHoverCard');
  if (el) {
    el.classList.remove('is-open');
    if (wasOpen) _botHoverState.lastHideAt = Date.now();
  }
}

function _fallbackBotSummaryPanel(bot) {
  const ws = botState.workspace || {};
  const counts = ws.counts || {};
  const isMaster = Boolean(bot.is_master);
  const botLine = String(bot.line || '').trim();
  const stats = bot.matter_stats || (isMaster
    ? {
        todo: Number(counts.todo ?? counts.action_required ?? 0),
        urgent: Number(counts.todo_urgent ?? 0),
        tracking: Number(counts.tracking ?? counts.in_progress ?? 0),
        blocked: Number(counts.tracking_blocked ?? 0),
      }
    : { todo: 0, urgent: 0, tracking: 0, blocked: 0 });
  const sharedMems = _getBotSharedMemories().filter(m => isMaster || m.bot_id === bot.id);
  const privItems = (Array.isArray(bot.private_context) ? bot.private_context : [])
    .filter(it => it && it.kind !== 'system' && String(it.text || '').trim());

  const sp = bot.summary_panel;
  if (sp && typeof sp === 'object' && (sp.headline || (Array.isArray(sp.highlights) && sp.highlights.length))) {
    return {
      stats,
      headline: String(sp.headline || '').trim(),
      highlights: Array.isArray(sp.highlights) ? sp.highlights.slice(0, 3) : [],
      updatedAt: Number(sp.updated_at || bot.last_active_at || bot.updated_at || 0),
    };
  }

  let headline = '';
  const focus = String(bot.focus_title || '').trim();
  const role = String(bot.role || '').trim();
  const isGenericMasterFocus = !focus || focus === '汇总各工作线与子 Bot 最新进度' || focus === '全局总控 · 汇总各工作线与子 Bot 最新进度';
  if (isMaster) {
    if (!isGenericMasterFocus) {
      headline = focus;
    } else {
      const parts = [];
      if (stats.todo > 0) parts.push(stats.urgent > 0 ? `待处理 ${stats.todo} 项（含 ${stats.urgent} 项急件）` : `待处理 ${stats.todo} 项`);
      if (stats.tracking > 0) parts.push(stats.blocked > 0 ? `进行中 ${stats.tracking} 项（${stats.blocked} 项阻塞）` : `进行中 ${stats.tracking} 项`);
      headline = parts.length ? `当前 ${parts.join(' · ')}` : '各工作线暂无积压事项，随时待命';
    }
  } else {
    headline = (focus && focus !== role)
      ? focus
      : (privItems[0]?.text || sharedMems[0]?.summary || role || '当前待命，点击进入独立单线会话');
  }

  const highlights = [];
  const seen = new Set([headline.toLowerCase()]);
  const pushItem = (tag, tone, text) => {
    if (highlights.length >= 3) return;
    const clean = String(text || '').replace(/\s+/g, ' ').trim();
    if (!clean || seen.has(clean.toLowerCase())) return;
    seen.add(clean.toLowerCase());
    highlights.push({ tag, tone, text: clean });
  };
  const ownedMatterIds = new Set(Array.isArray(bot.owned_matter_ids) ? bot.owned_matter_ids.map(x => String(x || '')) : []);
  const ownedTaskIds = new Set(Array.isArray(bot.owned_task_ids) ? bot.owned_task_ids.map(x => String(x || '')) : []);
  const matters = (Array.isArray(ws.matters) ? ws.matters : []).filter(m => {
    if (isMaster) return true;
    if (botLine && m.line === botLine) return true;
    return ownedMatterIds.has(String(m.id || '')) || (m.task_id && ownedTaskIds.has(String(m.task_id)));
  });
  for (const m of matters.slice(0, 2)) {
    const tag = m.sub_bucket === 'urgent' ? '急件'
      : (m.sub_bucket === 'blocked' ? '阻塞' : (m.sub_bucket === 'followup' ? '追踪中' : (m.bucket === 'tracking' ? '进行中' : '待处理')));
    const tone = (m.sub_bucket === 'urgent' || m.sub_bucket === 'blocked') ? 'urgent'
      : (m.bucket === 'tracking' ? 'running' : 'todo');
    pushItem(tag, tone, m.title);
  }
  if (privItems[0]) pushItem(privItems[0].kind === 'turn' ? '最新结论' : 'P0 记忆', 'info', privItems[0].text);
  if (sharedMems[0]) {
    const pref = isMaster && sharedMems[0].bot_id && sharedMems[0].bot_id !== 'master' && sharedMems[0].bot_name
      ? `${sharedMems[0].bot_name}：` : '';
    pushItem('共享进展', 'info', `${pref}${sharedMems[0].summary}`);
  }
  return {
    stats,
    headline,
    highlights,
    updatedAt: Number(bot.last_active_at || bot.updated_at || 0),
  };
}

function _renderBotHoverCardInnerHtml(bot) {
  const members = _getBotGroupMembers();
  const sharedAll = _getBotSharedMemories();
  const isActive = botState.rightMode === 'chat' && (botState.activeBotId || 'master') === bot.id;
  const tone = _botStatusTone(bot.status);
  const statusLabel = bot.status_label || bot.progress_text || '就绪';
  const statusBadgeHtml = _botHasActiveStatusSignal(tone)
    ? `<span class="bot-hc-status is-${tone}"><i class="bot-hc-status-dot" aria-hidden="true"></i>${_botEsc(statusLabel)}</span>`
    : '';
  const lineLabel = bot.line_name || '全部工作线';
  const roleLabel = String(bot.role || (bot.is_master ? '跨工作线全局调度' : '专项助手')).trim();
  const { stats, headline, highlights, updatedAt } = _fallbackBotSummaryPanel(bot);
  const todoN = Number(stats.todo || 0);
  const urgentN = Number(stats.urgent || 0);
  const trackingN = Number(stats.tracking || 0);
  const blockedN = Number(stats.blocked || 0);
  const privCount = Number(bot.private_count ?? (Array.isArray(bot.private_context) ? bot.private_context.length : 0));
  const memMetricLabel = bot.is_master ? '共享记忆' : 'P0 记忆';
  const memMetricVal = bot.is_master ? sharedAll.length : privCount;
  const updatedText = (typeof formatPreviewUpdatedTime === 'function' && updatedAt > 0)
    ? formatPreviewUpdatedTime(updatedAt)
    : '';

  const todoSub = urgentN > 0 ? `<span class="bot-hc-kpi-alert">${urgentN} 急</span>` : '';
  const trackSub = blockedN > 0 ? `<span class="bot-hc-kpi-alert">${blockedN} 卡</span>` : '';
  const memberSub = (bot.is_master && members.length > 1)
    ? `<span class="bot-hc-kpi-sub">${members.length} Bot</span>`
    : '';

  const highlightsHtml = highlights.length
    ? `<div class="bot-hc-list">${highlights.map(h => {
        const hTone = ['urgent', 'running', 'todo', 'info'].includes(h.tone) ? h.tone : 'info';
        return `<div class="bot-hc-item">
          <span class="bot-hc-tag is-${hTone}">${_botEsc(h.tag || '进展')}</span>
          <span class="bot-hc-item-text">${_botEsc(h.text || '')}</span>
        </div>`;
      }).join('')}</div>`
    : `<div class="bot-hc-empty">暂无更多进展条目，可直接对话交办或记录记忆</div>`;

  const actionBtns = isActive
    ? `<button type="button" class="bot-hc-act" data-cmd="botgroupeditmodal" data-key="${_botEsc(bot.id)}">编辑样式</button>`
    : `<button type="button" class="bot-hc-act" data-cmd="botselectmember" data-key="${_botEsc(bot.id)}">切换会话</button>
       <button type="button" class="bot-hc-act" data-cmd="botgroupeditmodal" data-key="${_botEsc(bot.id)}">编辑</button>`;
  const shortcutIdx = _getBotRailOrderedMembers().findIndex(m => m.id === bot.id) + 1;
  const modLbl = _botShortcutModLabel();
  const shortcutHintHtml = (shortcutIdx >= 1 && shortcutIdx <= 9)
    ? `<span class="bot-hc-shortcut" aria-label="快捷键 ${modLbl} + ${shortcutIdx}"><kbd>${modLbl}</kbd><kbd>${shortcutIdx}</kbd><span>切换</span></span>`
    : '';

  return `<div class="bot-hc-section is-basic">
    <div class="bot-hc-head">
      <div class="bot-hc-id">
        <span class="bot-hc-avatar-wrap">${_renderBotMascot(bot.shape, bot.color, 'bot-hc-avatar', bot.is_master)}</span>
        <div class="bot-hc-title-col">
          <div class="bot-hc-name-row">
            <span class="bot-hc-name">${_botEsc(bot.name)}</span>
            ${bot.is_master ? '<span class="bot-hc-role-badge">主 Bot</span>' : (isActive ? '<span class="bot-hc-role-badge is-current">当前</span>' : '')}
          </div>
          <div class="bot-hc-sub">${_botEsc(lineLabel)} · ${_botEsc(roleLabel)}</div>
        </div>
      </div>
      ${statusBadgeHtml}
    </div>
    <div class="bot-hc-kpis">
      <div class="bot-hc-kpi">
        <span class="bot-hc-kpi-lbl">待处理</span>
        <span class="bot-hc-kpi-val">${todoN}${todoSub}</span>
      </div>
      <div class="bot-hc-kpi">
        <span class="bot-hc-kpi-lbl">进行中</span>
        <span class="bot-hc-kpi-val">${trackingN}${trackSub}</span>
      </div>
      <div class="bot-hc-kpi">
        <span class="bot-hc-kpi-lbl">${_botEsc(memMetricLabel)}</span>
        <span class="bot-hc-kpi-val">${memMetricVal}${memberSub}</span>
      </div>
    </div>
  </div>
  <div class="bot-hc-section is-summary">
    <div class="bot-hc-sec-head">
      <span class="bot-hc-sec-title">进展总结</span>
      ${updatedText ? `<span class="bot-hc-updated">${_botEsc(updatedText)}</span>` : ''}
    </div>
    <div class="bot-hc-headline">${_botEsc(headline)}</div>
    ${highlightsHtml}
  </div>
  <div class="bot-hc-foot">
    ${shortcutHintHtml}
    <span class="bot-hc-foot-acts">${actionBtns}</span>
  </div>`;
}

function _positionBotHoverCard(el, target) {
  if (!el || !target || !target.isConnected) return;
  const tr = typeof zoomedRect === 'function' ? zoomedRect(target) : target.getBoundingClientRect();
  const er = typeof zoomedRect === 'function' ? zoomedRect(el) : el.getBoundingClientRect();
  const { w: vw, h: vh } = typeof zoomedViewport === 'function'
    ? zoomedViewport()
    : { w: window.innerWidth, h: window.innerHeight };
  const botRail = target.closest('.bot-group-rail');
  const railRect = botRail ? (typeof zoomedRect === 'function' ? zoomedRect(botRail) : botRail.getBoundingClientRect()) : null;
  const tb = document.getElementById('appTitlebar');
  const tbBottom = tb ? (typeof zoomedRect === 'function' ? zoomedRect(tb).bottom : tb.getBoundingClientRect().bottom) : 0;
  let left = railRect ? Math.max(tr.right + 10, railRect.right + 10) : (tr.right + 10);
  if (left + er.width > vw - 8) left = Math.max(8, tr.left - er.width - 10);
  const minTop = Math.max(8, tbBottom + 6);
  let top = tr.top - 4;
  if (top + er.height > vh - 8) top = vh - er.height - 8;
  top = Math.max(minTop, top);
  el.style.left = Math.round(left) + 'px';
  el.style.top = Math.round(top) + 'px';
}

function showBotHoverCardFor(target, opts = {}) {
  if (typeof document === 'undefined' || !target || !target.isConnected) return;
  if (window.matchMedia && window.matchMedia('(hover: none), (max-width: 760px)').matches) return;
  if (document.getElementById('apPopover') || document.querySelector('dialog[open]') || document.querySelector('.bot-create-modal')) {
    hideBotHoverCard(true);
    return;
  }
  const botId = String(target.dataset?.botTipId || target.dataset?.key || '').trim();
  if (!botId) return;
  const bot = _getBotGroupMembers().find(m => m.id === botId);
  if (!bot) {
    hideBotHoverCard(true);
    return;
  }
  if (typeof hideApActionTooltip === 'function') hideApActionTooltip();
  if (typeof hideApPreviewCard === 'function') hideApPreviewCard();

  const el = _ensureBotHoverCardEl();
  if (!el) return;
  const isDark = document.documentElement.dataset.theme === 'dark' || document.body.classList.contains('skin-codex');
  el.classList.toggle('is-dark', isDark);
  el.classList.toggle('is-light', !isDark);
  el.dataset.botId = bot.id;

  const html = _renderBotHoverCardInnerHtml(bot);
  const changed = html !== _botHoverState.lastHtml || !el.classList.contains('is-open');
  if (changed) {
    el.innerHTML = html;
    _botHoverState.lastHtml = html;
    _syncBotMascotColors(el);
  }
  if (!el.classList.contains('is-open')) {
    el.style.left = '-9999px';
    el.style.top = '-9999px';
    el.classList.add('is-open');
  }
  _positionBotHoverCard(el, target);
  _botHoverState.botId = bot.id;
  _botHoverState.triggerEl = target;
}

function handleBotRailPointerOver(btn, e) {
  if (!btn || !btn.isConnected) return;
  const botId = String(btn.dataset?.botTipId || btn.dataset?.key || '').trim();
  if (!botId) return;
  if (e && _botHoverState.suppressedBotId === botId
      && Math.hypot(e.clientX - _botHoverState.suppressedX, e.clientY - _botHoverState.suppressedY) < 6) {
    return;
  }
  _botHoverState.suppressedBotId = '';
  _botHoverState.pointerInTrigger = true;
  if (_botHoverState.hideTimer) {
    clearTimeout(_botHoverState.hideTimer);
    _botHoverState.hideTimer = 0;
  }
  if (_botHoverState.botId === botId && _isBotHoverCardOpen()) {
    _botHoverState.triggerEl = btn;
    return;
  }
  if (_botHoverState.showTimer && _botHoverState.triggerEl === btn) {
    return;
  }
  if (_botHoverState.showTimer) {
    clearTimeout(_botHoverState.showTimer);
    _botHoverState.showTimer = 0;
  }
  const fastSwitch = _isBotHoverCardOpen() || (Date.now() - _botHoverState.lastHideAt) < 260;
  const delay = fastSwitch ? 60 : 140;
  _botHoverState.triggerEl = btn;
  _botHoverState.showTimer = setTimeout(() => {
    _botHoverState.showTimer = 0;
    let liveBtn = btn;
    if (!liveBtn.isConnected) {
      const selId = typeof CSS !== 'undefined' && CSS.escape ? CSS.escape(botId) : botId;
      liveBtn = document.querySelector(`.bot-group-rail .bot-avatar-btn[data-bot-tip-id="${selId}"]`);
    }
    if (_botHoverState.pointerInTrigger && liveBtn && liveBtn.isConnected && (_botHoverState.triggerEl === btn || liveBtn.matches?.(':hover'))) {
      showBotHoverCardFor(liveBtn);
    }
  }, delay);
}

function handleBotRailPointerOut(btn, relatedTarget) {
  if (!btn) return;
  if (relatedTarget && btn.contains(relatedTarget)) {
    return;
  }
  _botHoverState.pointerInTrigger = false;
  if (relatedTarget && relatedTarget.closest?.('#apBotHoverCard')) {
    _botHoverState.pointerInCard = true;
    if (_botHoverState.hideTimer) {
      clearTimeout(_botHoverState.hideTimer);
      _botHoverState.hideTimer = 0;
    }
    return;
  }
  const nextBtn = relatedTarget?.closest?.('.bot-avatar-btn[data-bot-tip-id]');
  if (nextBtn) return;
  _scheduleHideBotHoverCard(220);
}

function suppressBotHoverOnPointerDown(btn, e) {
  if (!btn) return;
  _botHoverState.suppressedBotId = String(btn.dataset?.botTipId || btn.dataset?.key || '').trim();
  _botHoverState.suppressedX = e ? e.clientX : -9999;
  _botHoverState.suppressedY = e ? e.clientY : -9999;
  hideBotHoverCard(true);
}

function syncBotHoverCardOnRender() {
  if (typeof document === 'undefined') return;
  if (!_isBotHoverCardOpen() || !_botHoverState.botId) return;
  if (typeof page !== 'undefined' && page !== 'bot' && page !== 'today') {
    hideBotHoverCard(true);
    return;
  }
  if (document.getElementById('apPopover') || document.querySelector('dialog[open]') || document.querySelector('.bot-create-modal')) {
    hideBotHoverCard(true);
    return;
  }
  let trigger = _botHoverState.triggerEl;
  if (!trigger || !trigger.isConnected) {
    const selId = typeof CSS !== 'undefined' && CSS.escape ? CSS.escape(_botHoverState.botId) : _botHoverState.botId;
    trigger = document.querySelector(`.bot-group-rail .bot-avatar-btn[data-bot-tip-id="${selId}"]`);
  }
  const cardEl = document.getElementById('apBotHoverCard');
  const stillHovered = Boolean(
    _botHoverState.pointerInTrigger
    || _botHoverState.pointerInCard
    || trigger?.matches?.(':hover')
    || trigger?.matches?.(':focus-visible')
    || cardEl?.matches?.(':hover')
  );
  if (!trigger || !trigger.isConnected || !stillHovered) {
    hideBotHoverCard(true);
    return;
  }
  showBotHoverCardFor(trigger, { quiet: true });
}

function _renderBotGroupRailHtml() {
  const ordered = _getBotRailOrderedMembers();
  const master = ordered[0] || null;
  const subs = ordered.slice(1);
  const isOverview = botState.rightMode === 'overview';

  const pinnedHtml = master ? _renderBotGroupRailButtonHtml(master, 1) : '';
  const subsHtml = subs.map((b, i) => _renderBotGroupRailButtonHtml(b, i + 2 <= 9 ? i + 2 : 0)).join('');

  return `<aside class="bot-group-rail${_botShortcutHintVisible ? ' is-shortcut-armed' : ''}" aria-label="Bot Group">
    <div class="bot-group-pinned">${pinnedHtml}</div>
    <div class="bot-group-list">${subsHtml}</div>
    <div class="bot-group-foot">
      <button type="button" class="bot-group-action" data-cmd="botgroupopenmodal" aria-label="新建 Bot" data-tip="新建 Bot" data-tip-pos="right">
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 5v14M5 12h14"/></svg>
      </button>
      <button type="button" class="bot-group-action${isOverview ? ' is-active' : ''}" data-cmd="botgrouptoggleoverview" aria-label="全组 Bot 进度总览" data-tip="全组 Bot 进度总览" data-tip-pos="right" aria-pressed="${isOverview}">
        <svg viewBox="0 0 24 24" aria-hidden="true"><rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><path d="M17.5 14v7M14 17.5h7"/></svg>
      </button>
    </div>
  </aside>`;
}

// ── Right-Side Unified Task & Progress Panel (304px, Moved from Left) ────────

function buildBotLinePickerFooterHtml() {
  const subBots = _getBotGroupMembers().filter(b => !b.is_master);
  if (!subBots.length) return '';
  const activeBot = _getActiveBotMember();
  const isCurrent = botState.rightScope === 'current';
  const scopeHint = isCurrent ? `仅 ${activeBot.name}` : '全组视角';
  return `<div class="ap-popover-sep" role="separator" data-bot-scope-sep="1"></div>
    <div class="ap-popover-scope-foot" data-bot-scope-foot="1">
      <div class="ap-popover-scope-head">
        <span class="ap-popover-scope-title">Bot 视角</span>
        <span class="ap-popover-scope-hint" title="${_botEsc(scopeHint)}">${_botEsc(scopeHint)}</span>
      </div>
      <div class="ap-popover-scope-seg" role="tablist" aria-label="任务视角过滤">
        <button type="button" role="tab" class="ap-popover-scope-btn${!isCurrent ? ' is-active' : ''}" aria-selected="${!isCurrent}" data-cmd="botgroupscope" data-key="all">全部 Bot</button>
        <button type="button" role="tab" class="ap-popover-scope-btn${isCurrent ? ' is-active' : ''}" aria-selected="${isCurrent}" data-cmd="botgroupscope" data-key="current">仅当前 Bot</button>
      </div>
    </div>`;
}

function _syncBotLinePickerPopoverScope() {
  if (typeof document === 'undefined') return;
  const pop = document.getElementById('apPopover');
  if (!pop || pop.dataset.forSelect !== 'botV4LinePicker') return;
  const html = buildBotLinePickerFooterHtml();
  const oldSep = pop.querySelector('[data-bot-scope-sep="1"]');
  const oldFoot = pop.querySelector('[data-bot-scope-foot="1"]');
  if (!html) {
    const removed = Boolean(oldSep || oldFoot);
    if (oldSep) oldSep.remove();
    if (oldFoot) oldFoot.remove();
    if (removed && typeof positionApPopover === 'function') {
      const anchor = document.querySelector('.bot-v4-line-shell') || document.querySelector('[data-picker-trigger="botV4LinePicker"]');
      if (anchor) positionApPopover(pop, anchor, 'left', true, 560);
    }
    return;
  }
  if (oldFoot) {
    const isCurrent = botState.rightScope === 'current';
    const activeBot = _getActiveBotMember();
    const scopeHint = isCurrent ? `仅 ${activeBot.name}` : '全组视角';
    const hintEl = oldFoot.querySelector('.ap-popover-scope-hint');
    if (hintEl) {
      hintEl.textContent = scopeHint;
      hintEl.title = scopeHint;
    }
    for (const btn of oldFoot.querySelectorAll('.ap-popover-scope-btn')) {
      const active = (btn.dataset.key === 'current') === isCurrent;
      btn.classList.toggle('is-active', active);
      btn.setAttribute('aria-selected', active ? 'true' : 'false');
    }
    return;
  }
  pop.insertAdjacentHTML('beforeend', html);
  if (typeof positionApPopover === 'function') {
    const anchor = document.querySelector('.bot-v4-line-shell') || document.querySelector('[data-picker-trigger="botV4LinePicker"]');
    if (anchor) positionApPopover(pop, anchor, 'left', true, 560);
  }
}

function _botSearchTerms(query) {
  const raw = String(query || '').trim();
  if (!raw) return [];
  const seen = new Set();
  const terms = [];
  for (const part of raw.split(/\s+/)) {
    const low = part.toLowerCase();
    if (!low || seen.has(low)) continue;
    seen.add(low);
    terms.push(part);
    if (terms.length >= 8) break;
  }
  return terms.sort((a, b) => b.length - a.length);
}

function _botHighlightSearchHtml(text, terms) {
  const raw = String(text ?? '');
  if (!raw) return '';
  const cleanTerms = Array.isArray(terms) ? terms.filter(Boolean) : [];
  if (!cleanTerms.length) return _botEsc(raw);
  const pattern = cleanTerms.map(t => t.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).join('|');
  const re = new RegExp(`(${pattern})`, 'gi');
  let out = '';
  let last = 0;
  for (const m of raw.matchAll(re)) {
    const idx = m.index ?? 0;
    if (idx > last) out += _botEsc(raw.slice(last, idx));
    const cls = m[0].length <= 12 ? 'bot-search-mark is-short' : 'bot-search-mark';
    out += `<mark class="${cls}">${_botEsc(m[0])}</mark>`;
    last = idx + m[0].length;
  }
  if (last < raw.length) out += _botEsc(raw.slice(last));
  return out;
}

function _botFocusTitleForSearch(title, terms) {
  const raw = String(title || '').trim();
  if (!raw || !Array.isArray(terms) || !terms.length) return raw;
  const low = raw.toLowerCase();
  let hitIdx = -1;
  for (const t of terms) {
    const pos = low.indexOf(String(t).toLowerCase());
    if (pos >= 0 && (hitIdx < 0 || pos < hitIdx)) hitIdx = pos;
  }
  // Two-line clamp fits ~34+ CJK chars; only window-shift if first match sits deep past char 34.
  if (hitIdx < 34) return raw;
  const start = Math.max(0, hitIdx - 14);
  return '…' + raw.slice(start).trimStart();
}

function _botFallbackSearchItems(ws, query, terms) {
  const seen = new Set();
  const pool = [];
  const pushList = arr => {
    if (!Array.isArray(arr)) return;
    for (const m of arr) {
      if (!m || !m.id || seen.has(m.id)) continue;
      seen.add(m.id);
      pool.push(m);
    }
  };
  pushList(ws?.search?.items);
  pushList(ws?.matters);
  pushList(ws?.archived_matters);
  const lowTerms = terms.map(t => t.toLowerCase());
  const out = [];
  for (const m of pool) {
    const title = String(m.title || '');
    const digest = String(m.digest_md || '');
    const lineName = String(m.line_name || '');
    const verifyLbl = String(m.verify_label || '');
    const hay = `${title}\n${digest}\n${lineName}\n${verifyLbl}`.toLowerCase();
    if (!lowTerms.every(tl => hay.includes(tl))) continue;
    out.push(m);
  }
  return out;
}

function _botSearchStatusMeta(m) {
  const sm = m?.search_match;
  if (sm && sm.status_label) {
    return {
      label: sm.status_label,
      tone: sm.status_tone || 'muted',
      time: sm.time_label || _botVisibleRowMeta(m, m.bucket === 'archived' ? 'completed' : (m.sub_bucket || '')),
    };
  }
  const b = String(m?.bucket || '').toLowerCase();
  const sb = String(m?.sub_bucket || '').toLowerCase();
  if (b === 'archived') return { label: '已完成', tone: 'muted', time: String(m?.one_line_meta || '') };
  if (b === 'todo') {
    if (sb === 'urgent') return { label: '急件', tone: 'danger', time: '' };
    if (sb === 'decision') return { label: '待拍板', tone: 'warn', time: '' };
    if (sb === 'verify') return { label: '待验收', tone: 'ok', time: '' };
    if (sb === 'recent_done') return { label: '近期交付', tone: 'ok', time: '' };
    return { label: '待处理', tone: 'warn', time: '' };
  }
  if (b === 'tracking') {
    if (sb === 'blocked') return { label: '卡住', tone: 'danger', time: '' };
    if (sb === 'running') return { label: '进行中', tone: 'active', time: '' };
    if (sb === 'followup') return { label: '未竟追踪', tone: 'muted', time: '' };
    if (sb === 'waiting_ext') return { label: '等外部', tone: 'muted', time: '' };
    return { label: '进行中', tone: 'active', time: '' };
  }
  return { label: sb === 'muted' ? '已静默' : '信息', tone: 'muted', time: '' };
}

function _botSearchSnippetSrcLabel(src) {
  if (src === 'digest') return '摘要';
  if (src === 'node') return '子节点';
  if (src === 'line') return '工作线';
  if (src === 'verify') return '验收';
  return '';
}

function _renderBotSearchMode({ ws, query, filterByBotLine, activeBot }) {
  const cleanQ = String(query || '').trim();
  const terms = _botSearchTerms(cleanQ);
  const serverMatch = ws?.search && String(ws.search.query || '').trim() === cleanQ;
  const isPending = Boolean(botState.searchLoading || !serverMatch);
  const rawItems = serverMatch
    ? (Array.isArray(ws.search.items) ? ws.search.items : [])
    : _botFallbackSearchItems(ws, cleanQ, terms);
  const scopedItems = filterByBotLine
    ? rawItems.filter(m => !m.line || m.line === activeBot.line)
    : rawItems;

  const bucketOrder = [
    { id: 'tracking', label: '进行中' },
    { id: 'todo', label: '待处理' },
    { id: 'info', label: '信息' },
    { id: 'archived', label: '已完成' },
  ];
  const byBucket = { tracking: [], todo: [], info: [], archived: [] };
  for (const m of scopedItems) {
    const b = String(m.bucket || 'archived').toLowerCase();
    if (byBucket[b]) byBucket[b].push(m);
    else byBucket.archived.push(m);
  }
  const serverCounts = (!filterByBotLine && serverMatch && ws.search.counts) ? ws.search.counts : null;
  const bucketCounts = {
    all: serverCounts ? Number(serverCounts.all || scopedItems.length) : scopedItems.length,
    tracking: serverCounts ? Number(serverCounts.tracking || byBucket.tracking.length) : byBucket.tracking.length,
    todo: serverCounts ? Number(serverCounts.todo || byBucket.todo.length) : byBucket.todo.length,
    info: serverCounts ? Number(serverCounts.info || byBucket.info.length) : byBucket.info.length,
    archived: serverCounts ? Number(serverCounts.archived || byBucket.archived.length) : byBucket.archived.length,
  };

  let activeFilter = String(botState.searchFilter || 'all');
  if (activeFilter !== 'all' && (!byBucket[activeFilter] || byBucket[activeFilter].length === 0)) {
    activeFilter = 'all';
  }

  const nonEmptyBuckets = bucketOrder.filter(b => byBucket[b.id].length > 0);
  const summaryTxt = bucketCounts.all > 0
    ? `找到 ${bucketCounts.all} 条相关事项`
    : (isPending ? '正在搜索…' : '未找到匹配事项');

  const lineList = Array.isArray(ws?.lines) ? ws.lines : [];
  const curLineObj = botState.line ? lineList.find(l => l.id === botState.line) : null;
  const scopeLabel = filterByBotLine
    ? `仅 ${activeBot.name}`
    : (curLineObj ? `仅 ${curLineObj.name}` : '');

  const showFilterChips = bucketCounts.all > 0 && (nonEmptyBuckets.length > 1 || activeFilter !== 'all');
  const filtersHtml = showFilterChips
    ? `<div class="bot-search-filters" role="tablist" aria-label="按状态筛选搜索结果">
        <button type="button" role="tab" class="bot-search-chip${activeFilter === 'all' ? ' is-active' : ''}" aria-selected="${activeFilter === 'all'}" data-cmd="botv4searchfilter" data-key="all">全部 <span class="bot-search-chip-n">${bucketCounts.all}</span></button>
        ${nonEmptyBuckets.map(b => `<button type="button" role="tab" class="bot-search-chip${activeFilter === b.id ? ' is-active' : ''}" aria-selected="${activeFilter === b.id}" data-cmd="botv4searchfilter" data-key="${b.id}">${b.label} <span class="bot-search-chip-n">${bucketCounts[b.id]}</span></button>`).join('')}
      </div>`
    : '';

  const metaHtml = `<div class="bot-search-meta-bar${isPending ? ' is-loading' : ''}" data-bot-key="search-meta">
    <div class="bot-search-summary-row">
      <span class="bot-search-summary">${_botEsc(summaryTxt)}</span>
      ${isPending && bucketCounts.all > 0 ? '<span class="bot-search-sync-tag">更新中…</span>' : ''}
      ${scopeLabel ? `<span class="bot-search-scope-tag" title="当前筛选范围">${_botEsc(scopeLabel)}</span>` : ''}
    </div>
    ${filtersHtml}
  </div>`;

  if (bucketCounts.all === 0) {
    const canBroaden = Boolean(botState.line || filterByBotLine);
    const emptyHtml = `<div class="bot-search-empty" data-bot-key="search-empty">
      <div class="bot-search-empty-title">${isPending ? '正在搜索相关事项…' : `未找到「${_botEsc(cleanQ)}」相关事项`}</div>
      <div class="bot-search-empty-hint">${isPending ? '请稍候' : '可尝试更换关键词，或用空格分隔多个词同时匹配标题与摘要'}</div>
      ${(!isPending && canBroaden) ? '<button type="button" class="bot-search-empty-btn" data-cmd="botv4searchalllines">在全部工作线中搜索</button>' : ''}
    </div>`;
    return { metaHtml, listHtml: emptyHtml };
  }

  const bucketsToRender = activeFilter === 'all'
    ? nonEmptyBuckets
    : nonEmptyBuckets.filter(b => b.id === activeFilter);
  const showGroupHeads = activeFilter === 'all' && bucketsToRender.length > 1;
  let flatIdx = 0;

  const renderSearchItem = (m, bucketId) => {
    const idx = flatIdx++;
    const isSel = (botState.rightMode === 'matter' || botState.rightMode === 'tracking') && botState.selectedMatterId === m.id;
    const isCursor = botState.searchCursor === idx;
    const isArchived = bucketId === 'archived' || m.bucket === 'archived';
    const sm = m.search_match || {};
    const st = _botSearchStatusMeta(m);
    const grpId = isArchived ? 'completed' : (m.sub_bucket || bucketId);

    const focusedTitle = _botFocusTitleForSearch(m.title, terms);
    const titleHtml = _botHighlightSearchHtml(focusedTitle, terms);

    const rawSnippet = String(sm.snippet || '').trim();
    const snippetSource = String(sm.snippet_source || '');
    const titleMatched = sm.title_matched !== undefined
      ? Boolean(sm.title_matched)
      : terms.some(t => String(m.title || '').toLowerCase().includes(t.toLowerCase()));
    const srcTag = (!titleMatched && snippetSource) ? _botSearchSnippetSrcLabel(snippetSource) : '';
    const isPreviewSnip = snippetSource === 'preview';
    const snippetHtml = rawSnippet
      ? `<span class="bot-search-item-snip${isPreviewSnip ? ' is-preview' : ''}">${srcTag ? `<span class="bot-search-src-tag">${_botEsc(srcTag)}</span>` : ''}<span class="bot-search-snip-txt">${_botHighlightSearchHtml(rawSnippet, terms)}</span></span>`
      : '';

    const progressTxt = (!isArchived && (m.sub_bucket === 'running' || m.sub_bucket === 'blocked'))
      ? (() => {
          const ns = m.node_stats;
          if (m.is_multi_task && ns && Number(ns.total || 0) > 0) return `${Number(ns.done || 0)}/${Number(ns.total || 0)}`;
          if (m.shadow_progress && Number(m.shadow_progress.total || 0) > 0) return `${Number(m.shadow_progress.done || 0)}/${Number(m.shadow_progress.total || 0)}`;
          return '';
        })()
      : '';
    const statusText = progressTxt ? `${st.label} ${progressTxt}` : st.label;
    const verifyTagHtml = (isArchived && m.verify_label)
      ? `<span class="bot-verify-tag is-${_botVerifyTagClass(m.verify_source)}">${_botHighlightSearchHtml(m.verify_label, terms)}</span>`
      : '';
    const showProj = Boolean(m.line_name && m.line_name !== '全局');
    const projHtml = showProj
      ? `<span class="bot-search-proj">${_botHighlightSearchHtml(m.line_name, terms)}</span>`
      : '';
    const timeHtml = st.time ? `<span class="bot-search-time">${_botEsc(st.time)}</span>` : '';
    const previewAttrs = _botMatterPreviewAttrs(m, grpId);

    return `<button type="button" class="bot-search-item${isSel ? ' is-active' : ''}${isCursor ? ' is-cursor' : ''}${isArchived ? ' is-archived' : ''}" data-cmd="botselectmatter" data-key="${_botEsc(m.id)}" data-bot-key="sitem:${_botEsc(m.id)}" data-search-idx="${idx}" aria-current="${isSel ? 'true' : 'false'}" ${previewAttrs}>
      <span class="bot-search-item-head">
        <span class="bot-search-dot is-${_botEsc(st.tone)}" aria-hidden="true"></span>
        <span class="bot-search-item-title">${titleHtml}</span>
      </span>
      ${snippetHtml}
      <span class="bot-search-item-meta">
        <span class="bot-search-st is-${_botEsc(st.tone)}">${_botEsc(statusText)}</span>
        ${verifyTagHtml}
        ${projHtml}
        ${timeHtml}
      </span>
    </button>`;
  };

  const sectionsHtml = bucketsToRender.map(b => {
    const items = byBucket[b.id];
    const limitN = activeFilter === 'all' ? 8 : 25;
    const showAll = Boolean(botState.searchShowAll?.[b.id]) || items.length <= limitN;
    const visible = showAll ? items : items.slice(0, limitN);
    const hiddenCount = Math.max(0, items.length - visible.length);
    const rowsHtml = visible.map(m => renderSearchItem(m, b.id)).join('');
    const moreHtml = hiddenCount > 0
      ? `<button type="button" class="bot-completed-more" data-cmd="botv4searchmore" data-key="${b.id}">展开其余 ${hiddenCount} 项</button>`
      : '';
    const headHtml = showGroupHeads
      ? `<div class="bot-search-grp-head"><span>${b.label}</span><span class="bot-v4-grp-cnt">${bucketCounts[b.id]}</span></div>`
      : '';
    return `<section class="bot-search-grp" data-bot-key="sgrp:${b.id}">${headHtml}<div class="bot-search-grp-list">${rowsHtml}${moreHtml}</div></section>`;
  }).join('');

  return {
    metaHtml,
    listHtml: `<div class="bot-search-results${isPending ? ' is-loading' : ''}" data-bot-key="search-results">${sectionsHtml}</div>`,
  };
}

function _buildBotFilterMenuOptions(counts = {}, curTab = 'all', curSub = 'all') {
  const todoN = Number(counts.todo || 0);
  const trackingN = Number(counts.tracking || 0);
  const allN = counts.all !== undefined ? Number(counts.all || 0) : (todoN + trackingN);
  const blockedN = Number(counts.tracking_blocked || 0);
  const rawSubs = [
    { tab: 'todo', sub: 'urgent', label: '急件', count: Number(counts.todo_urgent || 0), tone: 'warn' },
    { tab: 'tracking', sub: 'blocked', label: '卡住 / 超时', count: blockedN, tone: 'warn' },
    { tab: 'todo', sub: 'decision', label: '待拍板', count: Number(counts.todo_decision || 0), tone: '' },
    { tab: 'todo', sub: 'verify', label: '待验收', count: Number(counts.todo_verify || 0), tone: '' },
    { tab: 'tracking', sub: 'running', label: '执行中', count: Number(counts.tracking_running || 0), tone: '' },
    { tab: 'tracking', sub: 'followup', label: '未竟追踪', count: Number(counts.tracking_followup || 0), tone: '' },
    { tab: 'tracking', sub: 'waiting_ext', label: '等外部回复', count: Number(counts.tracking_waiting_ext || 0), tone: '' },
    { tab: 'todo', sub: 'recent_done', label: '近期交付', count: Number(counts.todo_recent_done || 0), tone: '' },
  ];
  const subCandidates = rawSubs.filter(opt => opt.count > 0 || (curSub && curSub !== 'all' && curSub === opt.sub));
  const nonEmptyTodoSubs = rawSubs.filter(opt => opt.tab === 'todo' && opt.count > 0);
  const nonEmptyTrackingSubs = rawSubs.filter(opt => opt.tab === 'tracking' && opt.count > 0);
  const isTodoAggSel = curTab === 'todo' && (!curSub || curSub === 'all');
  const isTrackingAggSel = curTab === 'tracking' && (!curSub || curSub === 'all');
  const primaryOpts = [
    { tab: 'all', sub: 'all', label: '全部事项', count: allN, tone: '' },
  ];
  const todoDistinctFromAll = allN <= 0 || todoN < allN;
  const trackingDistinctFromAll = allN <= 0 || trackingN < allN;
  const showTodoAgg = isTodoAggSel || (todoDistinctFromAll && (nonEmptyTodoSubs.length >= 2 || (todoN > 0 && nonEmptyTodoSubs.length === 0)));
  const showTrackingAgg = isTrackingAggSel || (trackingDistinctFromAll && (nonEmptyTrackingSubs.length >= 2 || (trackingN > 0 && nonEmptyTrackingSubs.length === 0)));
  if (showTodoAgg) {
    primaryOpts.push({ tab: 'todo', sub: 'all', label: '仅待处理', count: todoN, tone: '' });
  }
  if (showTrackingAgg) {
    primaryOpts.push({ tab: 'tracking', sub: 'all', label: '仅进行中', count: trackingN, tone: blockedN > 0 ? 'warn' : '' });
  }
  return { primaryOpts, subCandidates };
}

function _botActiveFilterLabel(tab, sub) {
  const t = String(tab || 'all');
  const s = String(sub || 'all');
  const subLabels = {
    urgent: '急件',
    blocked: '卡住 / 超时',
    decision: '待拍板',
    verify: '待验收',
    running: '执行中',
    followup: '未竟追踪',
    waiting_ext: '等外部回复',
    recent_done: '近期交付',
  };
  if (s && s !== 'all' && subLabels[s]) return subLabels[s];
  if (t === 'todo') return '仅待处理';
  if (t === 'tracking') return '仅进行中';
  return '全部事项';
}

function _botIsFilterActive() {
  return botState.tab !== 'info' && (botState.tab !== 'all' || (Boolean(botState.sub) && botState.sub !== 'all'));
}

function _renderBotLeftRailHtml() {
  const ws = botState.workspace || {};
  const counts = ws.counts || {};
  const lines = Array.isArray(ws.lines) ? ws.lines : [];
  const totalLines = lines.length;
  const cd = ws.cooldown || {};
  const hasCd = Number(cd.active_count || 0) > 0 || Boolean(cd.auto_paused);
  const pendingProps = Number(ws.pending_proposals_count || 0);
  const activeBot = _getActiveBotMember();
  const subBots = _getBotGroupMembers().filter(b => !b.is_master);
  const hasSubBots = subBots.length > 0;
  const effectiveScope = hasSubBots ? botState.rightScope : 'all';
  const scopeTag = effectiveScope === 'current' ? ' · 仅当前' : '';
  const panelOpen = _isBotRightPanelOpen();
  const isNarrow = _botIsNarrow();

  const lineOpts = [
    { value: '', label: `全部工作线 (${totalLines})`, shortLabel: `全部工作线 ${totalLines}${scopeTag}`, selected: !botState.line },
    ...lines.map(l => ({
      value: l.id,
      label: l.todo_count > 0 ? `${l.name} (${l.todo_count})` : l.name,
      shortLabel: `${l.name}${scopeTag}`,
      badge: l.todo_count > 0 ? String(l.todo_count) : '',
      selected: botState.line === l.id,
    })),
  ];

  const linePickerHtml = typeof richPicker === 'function'
    ? richPicker({
      id: 'botV4LinePicker',
      name: 'bot_v4_line',
      title: '切换工作线',
      ariaLabel: '切换工作线',
      layout: 'compact',
      align: 'left',
      anchorSelector: '.bot-v4-line-shell',
      maxHeight: 560,
      extraClass: 'bot-v4-line-picker',
      btnClass: 'bot-v4-line-btn',
      options: lineOpts,
    })
    : '';

  // L2 Cooldown bar
  let cooldownHtml = '';
  if (hasCd) {
    const cdItems = Array.isArray(cd.items) ? cd.items.filter(x => x.status === 'pending' || x.status === 'paused') : [];
    const cdLabel = cd.auto_paused
      ? '自动执行已全局暂停'
      : `${cd.active_count} 条将自动发`;
    const timerTxt = cd.auto_paused ? '已暂停' : _botFmtCountdown(cd.next_remaining_seconds);
    cooldownHtml = `<div class="bot-cd-bar${cd.auto_paused ? ' is-paused' : ''}">
      <button type="button" class="bot-cd-main" data-cmd="botcooltogglepanel" data-key="">
        <span class="bot-cd-dot" aria-hidden="true"></span>
        <span class="bot-cd-label">${_botEsc(cdLabel)}</span>
        <span class="bot-cd-timer">${_botEsc(timerTxt)}</span>
      </button>
      <button type="button" class="bot-cd-pause-btn" data-cmd="botcoolglobalpause" data-key="${cd.auto_paused ? 'resume' : 'pause'}">${cd.auto_paused ? '恢复' : '暂停'}</button>
    </div>`;
    if (botState.cooldownPanelOpen && cdItems.length) {
      cooldownHtml += `<div class="bot-cd-drawer">${cdItems.map(it => `<div class="bot-cd-item">
        <div class="bot-cd-item-title">${_botEsc(it.title)}</div>
        <div class="bot-cd-item-acts">
          <span class="bot-cd-item-rem">${it.status === 'paused' ? '已暂停' : _botFmtCountdown(it.remaining_seconds)}</span>
          <button type="button" class="bot-mini-btn" data-cmd="botcoolop" data-id="${_botEsc(it.id)}" data-op="send_now" data-rev="${it.revision}">立即发</button>
          <button type="button" class="bot-mini-btn is-danger" data-cmd="botcoolop" data-id="${_botEsc(it.id)}" data-op="cancel" data-rev="${it.revision}">撤回</button>
        </div>
      </div>`).join('')}</div>`;
    }
  }

  const isInbox = botState.tab === 'info';
  const isFiltered = _botIsFilterActive();
  const infoCount = Number(counts.info || 0);
  const activeFilterLbl = _botActiveFilterLabel(botState.tab, botState.sub);

  // Optional search bar
  const hasQueryText = Boolean(String(botState.query || '').length);
  const hasActiveSearch = Boolean(botState.searchOpen && String(botState.query || '').trim());
  const searchBarHtml = botState.searchOpen
    ? `<div class="bot-v4-search-row">
        <div class="bot-v4-search-box${botState.searchLoading ? ' is-loading' : ''}">
          <span class="bot-v4-search-ico" aria-hidden="true"><svg class="icon icon-xs" viewBox="0 0 24 24"><circle cx="11" cy="11" r="7"/><path d="m20 20-3.8-3.8"/></svg></span>
          <input id="botV4SearchInput" type="search" value="${_botEsc(botState.query)}" placeholder="搜索标题、摘要或项目…" aria-label="搜索事项" autocomplete="off" spellcheck="false">
          ${hasQueryText ? '<button type="button" class="bot-v4-search-clear-in" data-cmd="botv4searchclearinput" aria-label="清空关键词" title="清空关键词"><svg class="icon icon-xs" viewBox="0 0 24 24" aria-hidden="true"><path d="M18 6 6 18"/><path d="m6 6 12 12"/></svg></button>' : ''}
        </div>
        <button type="button" class="bot-v4-search-cancel" data-cmd="botv4searchclear" aria-label="关闭搜索">取消</button>
      </div>`
    : '';

  // Compact "各 Bot 实时进度" pulse strip when explicitly viewing tracking + all bots and sub-bots exist
  let botPulseHtml = '';
  if (botState.tab === 'tracking' && (!botState.sub || botState.sub === 'all') && effectiveScope === 'all' && hasSubBots) {
    const visibleBots = subBots.filter(b => !botState.line || !b.line || b.line === botState.line);
    if (visibleBots.length) {
      botPulseHtml = `<section class="bot-v4-grp bot-rp-pulse-grp" data-bot-key="grp:botpulse">
        <div class="bot-v4-grp-head">
          <span class="bot-v4-grp-lbl">各 Bot 实时进度</span>
          <span class="bot-v4-grp-cnt">${visibleBots.length}</span>
        </div>
        <div class="bot-rp-pulse-list">${visibleBots.map(b => {
          const active = botState.rightMode === 'chat' && botState.activeBotId === b.id;
          const tone = _botStatusTone(b.status);
          return `<button type="button" class="bot-rp-pulse${active ? ' is-active' : ''}" data-cmd="botselectmember" data-key="${_botEsc(b.id)}">
            ${_renderBotMascot(b.shape, b.color, 'bot-rp-pulse-svg', false)}
            <span class="bot-rp-pulse-name">${_botEsc(b.name)}</span>
            <span class="bot-rp-pulse-task">${_botEsc(b.focus_title || b.role || '')}</span>
            <span class="bot-rp-pulse-stat is-${tone}">${_botEsc(b.progress_text || b.status_label || '就绪')}</span>
          </button>`;
        }).join('')}</div>
      </section>`;
    }
  }

  // Grouped cardless one-line matter list (with optional 'current Bot' line scope filter)
  const rawGroups = Array.isArray(ws.groups) ? ws.groups : [];
  const filterByBotLine = effectiveScope === 'current' && activeBot && !activeBot.is_master && Boolean(activeBot.line);
  const groups = filterByBotLine
    ? rawGroups.map(g => ({
      ...g,
      items: (Array.isArray(g.items) ? g.items : []).filter(m => !m.line || m.line === activeBot.line),
    }))
    : rawGroups;
  const nonEmptyGroups = groups.filter(g => Array.isArray(g.items) && g.items.length > 0);
  const visibleItemsCount = nonEmptyGroups.reduce((acc, grp) => acc + grp.items.length, 0);
  const listHasTree = nonEmptyGroups.some(grp => grp.items.some(m => _botMatterHasTree(m)));
  const rawArchived = Array.isArray(ws.archived_matters) ? ws.archived_matters : [];
  const archivedItems = filterByBotLine
    ? rawArchived.filter(m => !m.line || m.line === activeBot.line)
    : rawArchived;
  const showCompletedSec = archivedItems.length > 0
    && !isInbox
    && (!botState.sub || botState.sub === 'all');

  let listHtml = '';
  if (!nonEmptyGroups.length) {
    const emptyMsg = filterByBotLine
      ? `「${_botEsc(activeBot.name)}」所属工作线暂无事项`
      : (isInbox
        ? '信息箱暂无低优先信息'
        : (botState.sub && botState.sub !== 'all'
          ? `「${_botEsc(activeFilterLbl)}」暂无事项`
          : (botState.tab === 'todo'
            ? '待处理已清空'
            : (botState.tab === 'tracking' ? '暂无进行中事项' : '当前暂无待处理或进行中事项'))));
    const compactEmpty = showCompletedSec && !isInbox && !isFiltered;
    listHtml = `<div class="bot-v4-empty-list${compactEmpty ? ' is-compact' : ''}"><span>${emptyMsg}</span>${isInbox ? '<button type="button" class="bot-v4-empty-exit" data-cmd="botv4toggleinbox">返回事项列表</button>' : ''}</div>`;
  } else {
    listHtml = nonEmptyGroups.map(grp => {
      const isHeadless = isInbox && grp.id === 'digest';
      const isMutedGrp = isInbox && grp.id === 'muted';
      const grpTone = grp.tone === 'danger'
        ? ' is-danger'
        : ((grp.tone === 'warn' || grp.id === 'decision')
          ? ' is-warn'
          : (grp.id === 'recent_done'
            ? ' is-recent-done'
            : (isMutedGrp ? ' is-muted' : '')));
      const grpCollapsed = isHeadless ? false : Boolean(botState.collapsedGroups[grp.id]);
      const rowsHtml = grpCollapsed ? '' : grp.items.map(m => _renderLeftMatterRowHtml(m, grp.id, { reserveCaretSlot: listHasTree })).join('');
      const ackAllBtn = grp.id === 'verify' && grp.items.length > 0
        ? `<button type="button" class="bot-grp-act-btn" data-cmd="botackallverify" data-tip="将当前全部待验收标记为已通过">全部验收</button>`
        : (grp.id === 'recent_done' && grp.items.length > 0
          ? `<button type="button" class="bot-grp-act-btn" data-cmd="botackallrecent" data-tip="将近期交付全部移入已完成（不计入待处理）">全部归档</button>`
          : '');
      const grpSubHint = grp.id === 'recent_done'
        ? '<span class="bot-grp-sub-hint">默许通过</span>'
        : '';
      const grpGlyphHtml = _botGroupGlyphHtml(grp.id);
      const headHtml = isHeadless ? '' : `
        <div class="bot-v4-grp-head${grpTone}">
          <button type="button" class="bot-v4-grp-lbl" data-cmd="bottogglegrp" data-key="${_botEsc(grp.id)}" aria-expanded="${!grpCollapsed}"><span class="bot-grp-caret${grpCollapsed ? '' : ' is-open'}" aria-hidden="true">${_botChevronSvg('bot-chev-ico is-sm')}</span>${grpGlyphHtml}<span>${_botEsc(grp.label)}</span>${grpSubHint}</button>
          <span class="bot-v4-grp-right">${ackAllBtn}<span class="bot-v4-grp-cnt">${grp.items.length}</span></span>
        </div>`;
      return `<section class="bot-v4-grp${isHeadless ? ' is-headless' : ''}${isMutedGrp ? ' is-muted-grp' : ''}${grp.id === 'recent_done' ? ' is-recent-done-grp' : ''}${grpCollapsed ? ' is-collapsed' : ''}${listHasTree ? ' has-tree-rows' : ''}" data-bot-key="grp:${_botEsc(grp.id)}">${headHtml}
        ${grpCollapsed ? '' : `<div class="bot-v4-grp-list">${rowsHtml}</div>`}
      </section>`;
    }).join('');
  }

  // Slim contextual bar shown ONLY when Inbox is open or a non-default filter is active (0px in default '全部' view)
  const modeBarHtml = isInbox
    ? `<div class="bot-v4-inbox-bar" data-bot-key="inbox-bar">
        <span class="bot-v4-mode-title">
          <svg class="icon icon-xs" viewBox="0 0 24 24" aria-hidden="true"><polyline points="22 12 16 12 14 15 10 15 8 12 2 12"/><path d="M5.45 5.11 2 12v6a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-6l-3.45-6.89A2 2 0 0 0 16.76 4H7.24a2 2 0 0 0-1.79 1.11Z"/></svg>
          <span>信息箱</span>
          <span class="bot-v4-mode-cnt">${filterByBotLine ? visibleItemsCount : infoCount}</span>
        </span>
        <button type="button" class="bot-v4-mode-reset is-inbox-exit" data-cmd="botv4toggleinbox" aria-label="退出信息箱，返回事项列表"><svg class="icon icon-xs" viewBox="0 0 24 24" aria-hidden="true"><path d="m15 18-6-6 6-6"/></svg><span>返回事项</span></button>
      </div>`
    : (isFiltered
      ? `<div class="bot-v4-filter-bar" data-bot-key="filter-bar">
          <button type="button" class="bot-v4-mode-title is-clickable" data-cmd="botv4filterpopover" aria-label="切换筛选条件">
            <span>筛选 · ${_botEsc(activeFilterLbl)}</span>
            <span class="bot-v4-mode-cnt">${visibleItemsCount}</span>
          </button>
          <button type="button" class="bot-v4-mode-reset" data-cmd="botv4filterreset" aria-label="重置为全部事项">全部</button>
        </div>`
      : '');

  let completedHtml = '';
  if (showCompletedSec) {
    const hasSelectedCompleted = Boolean(
      (botState.rightMode === 'matter' || botState.rightMode === 'tracking')
      && botState.selectedMatterId
      && archivedItems.some(m => m.id === botState.selectedMatterId)
    );
    const completedOpen = Boolean(botState.completedOpen || botState.query);
    const limitN = 16;
    const selectedCompletedIdx = hasSelectedCompleted
      ? archivedItems.findIndex(m => m.id === botState.selectedMatterId)
      : -1;
    let visibleCompleted = (botState.completedShowAll || archivedItems.length <= limitN)
      ? archivedItems
      : archivedItems.slice(0, limitN);
    if (!botState.completedShowAll && selectedCompletedIdx >= limitN) {
      visibleCompleted = [...visibleCompleted, archivedItems[selectedCompletedIdx]];
    }
    const hiddenCompletedCount = Math.max(0, archivedItems.length - visibleCompleted.length);
    const completedBucketsHtml = completedOpen
      ? _groupBotCompletedByTime(visibleCompleted).map(bucket => {
          const rowsHtml = bucket.items.map(m => _renderLeftMatterRowHtml(m, 'completed', { reserveCaretSlot: false })).join('');
          return `<div class="bot-completed-bucket" data-bot-key="cgrp:${bucket.key}" data-time-bucket="${bucket.key}">
            <div class="bot-completed-bucket-head"><span>${_botEsc(bucket.label)}</span></div>
            <div class="bot-completed-bucket-list">${rowsHtml}</div>
          </div>`;
        }).join('')
      : '';
    const moreCompletedHtml = completedOpen
      ? (hiddenCompletedCount > 0
        ? `<button type="button" class="bot-completed-more" data-cmd="botexpandcompletedall">展开其余 ${hiddenCompletedCount} 项</button>`
        : (botState.completedShowAll && archivedItems.length > limitN
          ? '<button type="button" class="bot-completed-more" data-cmd="botcollapsecompletedall">收起历史</button>'
          : ''))
      : '';
    const totalArchivedCnt = filterByBotLine
      ? archivedItems.length
      : (botState.query ? archivedItems.length : Math.max(archivedItems.length, Number(counts.archived || 0)));
    completedHtml = `<section class="bot-v4-grp bot-completed-grp${completedOpen ? ' is-open' : ' is-collapsed'}${nonEmptyGroups.length ? '' : ' is-leading'}" data-bot-key="grp:completed">
      <div class="bot-v4-grp-head is-completed">
        <button type="button" class="bot-v4-grp-lbl" data-cmd="bottogglecompleted" aria-expanded="${completedOpen}">
          <span class="bot-grp-caret${completedOpen ? ' is-open' : ''}" aria-hidden="true">${_botChevronSvg('bot-chev-ico is-sm')}</span>
          ${_botGroupGlyphHtml('completed')}
          <span>已完成</span>
        </button>
        <span class="bot-v4-grp-right"><span class="bot-v4-grp-cnt">${totalArchivedCnt}</span></span>
      </div>
      ${completedOpen ? `<div class="bot-v4-grp-list bot-completed-timeline">${completedBucketsHtml}${moreCompletedHtml}</div>` : ''}
    </section>`;
  }

  const isFreeChat = botState.rightMode === 'chat' && !botState.selectedMatterId;
  const newChatShortcut = (typeof navigator !== 'undefined' && /Mac|iPhone|iPad|iPod/i.test(navigator.platform || navigator.userAgent || ''))
    ? '⌘N'
    : 'Ctrl+N';
  const filterTip = isFiltered ? `筛选事项（当前：${activeFilterLbl}）` : '筛选事项';
  const inboxTip = isInbox
    ? '信息箱已开启 · 点击退出并返回事项列表'
    : (infoCount > 0 ? `信息箱（${infoCount} 条低优先信息）` : '信息箱（暂无低优先信息）');
  const railToolsHtml = `<div class="bot-v4-rail-tools">
    <button type="button" class="bot-icon-btn${botState.searchOpen ? ' is-active' : ''}" data-cmd="botv4togglesearch" aria-label="搜索事项" title="搜索事项" data-tip="搜索事项"><svg class="icon icon-sm" viewBox="0 0 24 24" aria-hidden="true"><circle cx="11" cy="11" r="7"/><path d="m20 20-3.8-3.8"/></svg></button>
    <button type="button" class="bot-icon-btn bot-v4-filter-btn${isFiltered ? ' is-active is-filtered' : ''}" data-cmd="botv4filterpopover" aria-haspopup="listbox" aria-expanded="false" aria-label="${_botEsc(filterTip)}" title="${_botEsc(filterTip)}" data-tip="${_botEsc(filterTip)}"><svg class="icon icon-sm" viewBox="0 0 24 24" aria-hidden="true"><path d="M4 6h16"/><path d="M7 12h10"/><path d="M10 18h4"/></svg>${isFiltered ? '<span class="bot-tool-dot" aria-hidden="true"></span>' : ''}</button>
    <button type="button" class="bot-icon-btn bot-v4-inbox-btn${isInbox ? ' is-active' : ''}" data-cmd="botv4toggleinbox" aria-pressed="${isInbox ? 'true' : 'false'}" aria-label="${_botEsc(inboxTip)}" title="${_botEsc(inboxTip)}" data-tip="${_botEsc(inboxTip)}"><svg class="icon icon-sm" viewBox="0 0 24 24" aria-hidden="true"><polyline points="22 12 16 12 14 15 10 15 8 12 2 12"/><path d="M5.45 5.11 2 12v6a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-6l-3.45-6.89A2 2 0 0 0 16.76 4H7.24a2 2 0 0 0-1.79 1.11Z"/></svg>${(!isInbox && infoCount > 0) ? `<span class="bot-tool-badge" aria-hidden="true">${infoCount > 99 ? '99+' : infoCount}</span>` : ''}</button>
    <button type="button" class="bot-icon-btn bot-v4-newchat${isFreeChat ? ' is-active' : ''}" data-cmd="botnewchat" aria-label="新会话 (${newChatShortcut})" title="新会话（开启新上下文，历史会话仍可上滑查看，${newChatShortcut}）" data-tip="新会话 (${newChatShortcut})" aria-current="${isFreeChat ? 'page' : 'false'}"><svg class="icon icon-sm" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 5v14"/><path d="M5 12h14"/></svg></button>
    <button type="button" class="bot-icon-btn mobile-only" data-cmd="botmobrailclose" aria-label="收起事项面板" title="收起事项面板"><svg class="icon icon-sm" viewBox="0 0 24 24" aria-hidden="true"><path d="M18 6 6 18"/><path d="m6 6 12 12"/></svg></button>
  </div>`;

  const railCls = [
    'bot-v4-rail',
    'is-right-panel',
    isInbox ? 'is-inbox-mode' : '',
    (!isNarrow && !panelOpen) ? 'is-collapsed' : '',
    botState.mobileRailOpen ? 'is-mobile-open' : '',
  ].filter(Boolean).join(' ');

  const searchView = hasActiveSearch
    ? _renderBotSearchMode({ ws, query: botState.query, filterByBotLine, activeBot })
    : null;

  return `<aside id="botTaskPanel" class="${railCls}" aria-label="任务与进度">
    <div id="botTaskResizeHandle" class="ap-resize-handle is-right" data-bot-key="bot-task-resize-handle" data-resize-pane="botTask" role="separator" aria-orientation="vertical" aria-label="拖动调整右侧面板宽度，双击重置" tabindex="0"></div>
    <div class="bot-v4-rail-top">
      <div class="bot-v4-line-shell">
        <span class="bot-v4-brand-badge" aria-hidden="true">V</span>
        <div class="bot-v4-line-wrap">${linePickerHtml}</div>
      </div>
      ${railToolsHtml}
    </div>
    ${searchBarHtml}
    ${hasActiveSearch ? searchView.metaHtml : `${cooldownHtml}${modeBarHtml}`}
    <div class="bot-v4-list-scroll">${hasActiveSearch ? searchView.listHtml : `${botPulseHtml}${listHtml}${completedHtml}`}</div>
    <div class="bot-v4-rail-foot">
      <button type="button" class="bot-foot-row${botState.rightMode === 'rules' ? ' is-active' : ''}" data-cmd="botopenrules" data-key="">
        <span class="bot-foot-ico" aria-hidden="true">✺</span>
        <span class="bot-foot-lbl">习惯与规则</span>
        ${pendingProps > 0 ? `<span class="bot-foot-badge">${pendingProps}</span>` : ''}
      </button>
      <button type="button" class="bot-foot-row" data-cmd="page" data-key="team">
        <span class="bot-foot-ico" aria-hidden="true">◎</span>
        <span class="bot-foot-lbl">团队与飞书</span>
        <span class="bot-foot-meta">配置</span>
      </button>
    </div>
  </aside>`;
}

function _botChevronSvg(cls = 'bot-chev-ico') {
  return `<svg class="${cls}" viewBox="0 0 16 16" aria-hidden="true"><path d="M6 4.2 10 8l-4 3.8"/></svg>`;
}

function _botChevronDownSvg(cls = 'bot-chev-ico') {
  return `<svg class="${cls}" viewBox="0 0 16 16" aria-hidden="true"><path d="M4.2 6 8 9.8 11.8 6"/></svg>`;
}

function _botLogsIcoSvg(cls = 'bot-logs-ico') {
  return `<svg class="${cls}" viewBox="0 0 16 16" aria-hidden="true"><rect x="2.2" y="2.8" width="11.6" height="10.4" rx="2.2"/><path d="M5.1 6.4 7.2 8.1 5.1 9.8"/><path d="M8.5 9.8h2.4"/></svg>`;
}

function _botDocIcoSvg(cls = 'bot-ev-ico') {
  return `<svg class="${cls}" viewBox="0 0 16 16" aria-hidden="true"><path d="M4.2 2.4h5l2.6 2.6v8.6a1 1 0 0 1-1 1H4.2a1 1 0 0 1-1-1V3.4a1 1 0 0 1 1-1Z"/><path d="M9.2 2.4V5h2.6"/><path d="M5.5 8h5M5.5 10.6h3.5"/></svg>`;
}

function _botListIcoSvg(cls = 'bot-mob-rail-ico') {
  return `<svg class="${cls}" viewBox="0 0 16 16" aria-hidden="true"><path d="M2.8 4.4h10.4M2.8 8h10.4M2.8 11.6h7.6"/></svg>`;
}

function _botFolderIcoSvg(cls = 'bot-rp-proj-ico') {
  return `<svg class="${cls}" viewBox="0 0 16 16" aria-hidden="true"><path d="M2.2 4.2a1.2 1.2 0 0 1 1.2-1.2h3.1l1.3 1.4h4.8a1.2 1.2 0 0 1 1.2 1.2v6.2a1.2 1.2 0 0 1-1.2 1.2H3.4a1.2 1.2 0 0 1-1.2-1.2V4.2Z"/></svg>`;
}

function _botStatusLabel(st) {
  if (typeof _bgStatusLabel === 'function') return _bgStatusLabel(st);
  if (st === 'done') return '已完成';
  if (st === 'running') return '执行中';
  if (st === 'blocked' || st === 'failed') return '受阻';
  if (st === 'paused') return '已暂停';
  return '等待中';
}

function _botStatusGlyphHtml(st) {
  if (typeof _bgStatusGlyph === 'function') return _bgStatusGlyph(st);
  if (st === 'done') return '✓';
  if (st === 'running') return '◌';
  if (st === 'blocked' || st === 'failed') return '•';
  if (st === 'paused') return '‖';
  return '○';
}

function _botGroupGlyphHtml(grpId) {
  const stripSvgTitle = html => String(html || '').replace(/<title>[^<]*<\/title>/g, '');
  if (grpId === 'urgent' || grpId === 'blocked') {
    return `<span class="bot-grp-glyph is-danger" aria-hidden="true">${stripSvgTitle(_botStatusGlyphHtml('blocked'))}</span>`;
  }
  if (grpId === 'decision') {
    return `<span class="bot-grp-glyph is-warn" aria-hidden="true">${stripSvgTitle(_botStatusGlyphHtml('waiting'))}</span>`;
  }
  if (grpId === 'verify') {
    return `<span class="bot-grp-glyph is-done" aria-hidden="true">${stripSvgTitle(_botStatusGlyphHtml('done'))}</span>`;
  }
  if (grpId === 'recent_done') {
    return `<span class="bot-grp-glyph is-muted" aria-hidden="true">${stripSvgTitle(_botStatusGlyphHtml('done'))}</span>`;
  }
  if (grpId === 'running') {
    return `<span class="bot-grp-glyph is-active" aria-hidden="true">${stripSvgTitle(_botStatusGlyphHtml('running'))}</span>`;
  }
  if (grpId === 'followup') {
    return `<span class="bot-grp-glyph is-ring" aria-hidden="true">${stripSvgTitle(_botStatusGlyphHtml('waiting'))}</span>`;
  }
  if (grpId === 'waiting_ext') {
    return '<span class="bot-grp-glyph is-muted" aria-hidden="true">—</span>';
  }
  if (grpId === 'digest' || grpId === 'muted') {
    return '<span class="bot-grp-glyph is-muted" aria-hidden="true">·</span>';
  }
  if (grpId === 'completed') {
    return `<span class="bot-grp-glyph is-muted" aria-hidden="true">${stripSvgTitle(_botStatusGlyphHtml('done'))}</span>`;
  }
  return '';
}

function _botHistoryTimeBucket(ts) {
  const raw = Number(ts || 0);
  if (!raw) return 'earlier';
  const sec = raw > 1e12 ? Math.floor(raw / 1000) : raw;
  const dNow = new Date();
  const todayUtc = Date.UTC(dNow.getFullYear(), dNow.getMonth(), dNow.getDate());
  const dItem = new Date(sec * 1000);
  const itemUtc = Date.UTC(dItem.getFullYear(), dItem.getMonth(), dItem.getDate());
  const diffDays = Math.round((todayUtc - itemUtc) / 86400000);
  if (diffDays <= 0) return 'today';
  if (diffDays === 1) return 'yesterday';
  return 'earlier';
}

function _groupBotCompletedByTime(items) {
  const buckets = {
    today: { key: 'today', label: '今天', items: [] },
    yesterday: { key: 'yesterday', label: '昨天', items: [] },
    earlier: { key: 'earlier', label: '更早', items: [] },
  };
  for (const m of (Array.isArray(items) ? items : [])) {
    if (!m) continue;
    const key = _botHistoryTimeBucket(m.updated_at || m.created_at);
    (buckets[key] || buckets.earlier).items.push(m);
  }
  return ['today', 'yesterday', 'earlier']
    .map(k => buckets[k])
    .filter(b => b.items.length > 0);
}

function _botVisibleRowMeta(m, grpId) {
  let raw = String(m?.one_line_meta || '').trim();
  if (!raw) return '';
  // Strip dispatch tier prefixes/labels (L0/L1/L2/L3) so internal scheduler jargon never leaks into UI
  raw = raw.replace(/^L[0-3]\s*[·•]\s*/i, '').trim();
  if (/^L[0-3](?:\s*(?:极速(?:直出)?|直出|单体(?:追踪|直出)?|双步(?:闭环)?|编排|协同))?$/i.test(raw) || raw === '单任务') return '';
  const redundantByGrp = {
    urgent: new Set(['急件']),
    decision: new Set(['待拍板']),
    verify: new Set(['待验收']),
    recent_done: new Set(['默许通过', '已完成']),
    blocked: new Set(['卡住']),
    running: new Set(['执行中', '进行中']),
    followup: new Set(['未竟追踪', '追踪中']),
    waiting_ext: new Set(['等外部回复', '等待中']),
    digest: new Set(['信息摘要', '已折叠']),
    muted: new Set(['已静默', '已静默过滤']),
    completed: new Set(['已完成']),
  };
  const skip = redundantByGrp[grpId];
  if (skip && skip.has(raw)) return '';
  return raw;
}

function _botMatterPreviewAttrs(m, grpId) {
  if (!m) return '';
  const rawTitle = String(m.title || '').trim();
  const title = String(m.preview_title || rawTitle).trim();
  if (!title) return '';
  const isArchived = m.bucket === 'archived' || grpId === 'completed';
  const sb = String(m.sub_bucket || grpId || '').trim();
  const metaParts = [
    String(m.line_name || '').trim(),
    String(m.line_short_path || '').trim(),
  ].filter(Boolean);
  const tipMeta = metaParts.join(' · ') || 'Veeco';

  let tipStatus = '进行中';
  let tipTone = 'spin';
  if (isArchived) {
    tipStatus = m.verify_source === 'ignored'
      ? '已忽略'
      : (m.verify_label ? `已完成 · ${m.verify_label}` : '已完成');
    tipTone = m.verify_source === 'ignored' ? 'archived' : 'ok';
  } else if (sb === 'urgent') {
    tipStatus = '急件 · 需立即处理';
    tipTone = 'warn';
  } else if (sb === 'decision') {
    tipStatus = '待拍板';
    tipTone = 'cand';
  } else if (sb === 'verify') {
    const cleanMeta = _botVisibleRowMeta(m, 'verify');
    tipStatus = cleanMeta ? `待验收 · ${cleanMeta}` : '待验收';
    tipTone = 'review';
  } else if (sb === 'recent_done') {
    tipStatus = '近期交付 · 默许通过';
    tipTone = 'ok';
  } else if (sb === 'blocked') {
    tipStatus = '执行卡住';
    tipTone = 'warn';
  } else if (sb === 'running') {
    tipStatus = '进行中';
    tipTone = 'spin';
  } else if (sb === 'followup') {
    tipStatus = m.one_line_meta === '暂缓' ? '暂缓跟进 · 无运行中 Agent' : '未竟追踪 · 无运行中 Agent';
    tipTone = 'waiting';
  } else if (sb === 'waiting_ext') {
    tipStatus = '等待外部回复';
    tipTone = 'waiting';
  } else if (sb === 'digest') {
    tipStatus = '信息摘要';
    tipTone = 'archived';
  } else if (sb === 'muted') {
    tipStatus = '已静默';
    tipTone = 'archived';
  }

  // Only surface concise step/stage progress inline inside the status row while active (never on finished/verify rows, and never append L0/L1/L2/L3 tier jargon)
  const isActiveProgress = !isArchived && (sb === 'running' || sb === 'blocked' || sb === 'waiting_ext');
  const ns = m.node_stats;
  if (isActiveProgress && m.is_multi_task && ns && Number(ns.total || 0) > 0) {
    const progText = `${Number(ns.done || 0)}/${Number(ns.total || 0)} 阶段${m.collab_summary ? ` · ${m.collab_summary}` : ''}`;
    tipStatus = `${tipStatus} · ${progText}`;
  } else if (isActiveProgress && m.shadow_progress && Number(m.shadow_progress.total || 0) > 0) {
    const doneN = Number(m.shadow_progress.done || 0);
    const totN = Number(m.shadow_progress.total || 0);
    if (doneN < totN || sb === 'running') {
      tipStatus = `${tipStatus} · ${doneN}/${totN} 步`;
    }
  }

  let tipSnippet = '';
  if (isArchived && m.dismiss_note) {
    tipSnippet = `备注：${String(m.dismiss_note).trim()}`;
  }
  const isTaskMatter = Boolean(m.is_multi_task || m.shadow_progress || isArchived || sb === 'verify' || sb === 'recent_done' || sb === 'running' || sb === 'blocked');
  if (!tipSnippet && !isTaskMatter && m.digest_md) {
    const firstLine = String(m.digest_md)
      .split(/\r?\n/)
      .map(ln => ln.replace(/^[\s#>*\-•]+/, '').replace(/(\*\*|__|`|\[([^\]]+)\]\([^)]+\))/g, (_, __, lbl) => lbl || '').trim())
      .find(ln => ln && ln !== title && ln !== rawTitle && !/^(?:任务已完成交付|新任务草案待确认)/.test(ln));
    if (firstLine) tipSnippet = firstLine.length > 120 ? firstLine.slice(0, 119).trimEnd() + '…' : firstLine;
  }

  const tsVal = String(m.updated_at || m.created_at || '');
  return [
    `data-tip="${_botEsc(title)}"`,
    'data-tip-card="1"',
    'data-tip-pos="left"',
    `data-tip-meta="${_botEsc(tipMeta)}"`,
    tipSnippet ? `data-tip-snippet="${_botEsc(tipSnippet)}"` : '',
    tsVal ? `data-tip-ts="${_botEsc(tsVal)}"` : '',
    `data-tip-status="${_botEsc(tipStatus)}"`,
    `data-tip-tone="${_botEsc(tipTone)}"`,
  ].filter(Boolean).join(' ');
}

function _isBotMatterTreeExpanded(mid) {
  if (!mid) return false;
  const explicit = botState.expandedMatterTrees[mid];
  if (explicit !== undefined) return Boolean(explicit);
  return (botState.rightMode === 'matter' || botState.rightMode === 'tracking') && botState.selectedMatterId === mid;
}

function _freezeExpandedMatterBeforeSwitch(prevMid) {
  if (!prevMid) return;
  if (botState.expandedMatterTrees[prevMid] === undefined && _isBotMatterTreeExpanded(prevMid)) {
    botState.expandedMatterTrees[prevMid] = true;
  }
}

function _freezeExpandedStageBeforeNodeSwitch(mid, prevNid) {
  if (!mid || !prevNid) return;
  const flat = Array.isArray(botState.workspace?.matters) ? botState.workspace.matters : [];
  const mat = flat.find(x => x && x.id === mid);
  const stages = Array.isArray(mat?.tree_stages) ? mat.tree_stages : [];
  for (const stg of stages) {
    const sNodes = Array.isArray(stg?.nodes) ? stg.nodes : [];
    if (sNodes.length > 1 && sNodes.some(n => n.id === prevNid)) {
      const k = `${mid}:${stg.stage_idx}`;
      if (botState.expandedTreeStages[k] === undefined) {
        botState.expandedTreeStages[k] = true;
      }
      break;
    }
  }
}

function _botShortBlockTag(err) {
  const s = String(err || '')
    .replace(/(\*\*|__|`|#+)/g, '')
    .replace(/^[\s\-•·:：,，]+/, '')
    .trim();
  if (!s) return '卡住';
  if (/权限|白名单|授权/.test(s)) return '缺权限';
  if (/证书|过期/.test(s)) return '证书过期';
  if (/超时|timeout/i.test(s)) return '已超时';
  if (/返工|打回|重做/.test(s)) return '待返工';
  if (/配额|限流|429/.test(s)) return '限流';
  if (/登录|扫码|验证码|2fa/i.test(s)) return '待登录';
  if (/审批|审核|拍板|确认/.test(s)) return '待确认';
  if (/报错|失败|异常|error|500/i.test(s)) return '执行报错';
  return s.length > 5 ? s.slice(0, 4) + '…' : s;
}

function _botStripStagePrefix(label, stageClean) {
  const raw = String(label || '').trim();
  const stg = String(stageClean || '').trim();
  if (!raw || !stg) return raw;
  const pref = `${stg} · `;
  if (raw.startsWith(pref) && raw.length > pref.length) {
    return raw.slice(pref.length).trim();
  }
  return raw;
}

function _botStageStepNum(stageLabel, fallbackIdx) {
  const m = String(stageLabel || '').trim().match(/^(\d{1,2})\b/);
  if (m) return m[1].padStart(2, '0');
  return String(Number(fallbackIdx || 0) + 1).padStart(2, '0');
}

const _BOT_SEMANTIC_LABELS = {
  search: '调研排查',
  think: '规划设计',
  code: '研发实现',
  edit: '补改编辑',
  browser: '界面与视觉',
  verify: '测试验收',
  book: '文档阅读',
  organize: '整理交付',
  reply: '直接回复',
  tool: '工具运维',
  branch: '并行分支',
  queue: '串行接续',
  followup: '验收后续跑',
};

const _BOT_STATIC_TASK_ICONS = {
  search: '<svg class="bot-sem-ico is-search" data-glyph="search" viewBox="0 0 16 16" aria-hidden="true"><circle cx="7.1" cy="7.1" r="4"/><path d="m10.2 10.2 3.1 3.1"/></svg>',
  think: '<svg class="bot-sem-ico is-think" data-glyph="think" viewBox="0 0 16 16" aria-hidden="true"><path d="M8 2.2 9.35 6.65 13.8 8 9.35 9.35 8 13.8 6.65 9.35 2.2 8 6.65 6.65Z"/></svg>',
  code: '<svg class="bot-sem-ico is-code" data-glyph="code" viewBox="0 0 16 16" aria-hidden="true"><rect x="2.1" y="3" width="11.8" height="10" rx="2"/><path d="m5.1 6.5 2 1.6-2 1.6"/><path d="M8.6 9.7h2.4"/></svg>',
  edit: '<svg class="bot-sem-ico is-edit" data-glyph="edit" viewBox="0 0 16 16" aria-hidden="true"><path d="M10.7 2.7a1.5 1.5 0 0 1 2.1 2.1l-6.4 6.4-2.8.7.7-2.8Z"/><path d="M9.4 13.4h4"/></svg>',
  browser: '<svg class="bot-sem-ico is-browser" data-glyph="browser" viewBox="0 0 16 16" aria-hidden="true"><rect x="2.1" y="3" width="11.8" height="10" rx="2"/><path d="M2.1 6.1h11.8"/><circle cx="5.2" cy="9.6" r="1"/></svg>',
  verify: '<svg class="bot-sem-ico is-verify" data-glyph="verify" viewBox="0 0 16 16" aria-hidden="true"><path d="M8 2.2 3.2 4.2v3.6c0 3 2.1 5.3 4.8 6.2 2.7-.9 4.8-3.2 4.8-6.2V4.2Z"/><path d="m5.8 8.1 1.5 1.5 3-3.1"/></svg>',
  book: '<svg class="bot-sem-ico is-book" data-glyph="book" viewBox="0 0 16 16" aria-hidden="true"><path d="M2.3 3.6h4a2 2 0 0 1 1.7 1.8v7.3a1.6 1.6 0 0 0-1.7-1.4h-4Z"/><path d="M13.7 3.6h-4A2 2 0 0 0 8 5.4v7.3a1.6 1.6 0 0 1 1.7-1.4h4Z"/></svg>',
  organize: '<svg class="bot-sem-ico is-organize" data-glyph="organize" viewBox="0 0 16 16" aria-hidden="true"><rect x="3" y="2.2" width="10" height="11.6" rx="1.8"/><path d="M5.6 5.6h4.8M5.6 8.2h4.8M5.6 10.8h3"/></svg>',
  reply: '<svg class="bot-sem-ico is-reply" data-glyph="reply" viewBox="0 0 16 16" aria-hidden="true"><path d="M2.8 4.4A1.8 1.8 0 0 1 4.6 2.6h6.8a1.8 1.8 0 0 1 1.8 1.8v4.8a1.8 1.8 0 0 1-1.8 1.8H6.8l-2.6 2.1c-.3.24-.74.02-.74-.36V11a1.8 1.8 0 0 1-.66-1.4Z"/></svg>',
  tool: '<svg class="bot-sem-ico is-tool" data-glyph="tool" viewBox="0 0 16 16" aria-hidden="true"><path d="M9.8 4.1a2.7 2.7 0 0 0 3.2 3.2l-5.6 5.6a1.4 1.4 0 0 1-2-2l5.6-5.6a2.7 2.7 0 0 0-1.2-1.2Z"/></svg>',
  branch: '<svg class="bot-sem-ico is-branch" data-glyph="branch" viewBox="0 0 16 16" aria-hidden="true"><circle cx="4.5" cy="4" r="1.4"/><circle cx="4.5" cy="12" r="1.4"/><circle cx="11.5" cy="6" r="1.4"/><path d="M4.5 5.4v5.2M11.5 7.4c0 2.2-1.8 3.2-4 3.2H5.9"/></svg>',
  queue: '<svg class="bot-sem-ico is-queue" data-glyph="queue" viewBox="0 0 16 16" aria-hidden="true"><circle cx="8" cy="8" r="5.2"/><path d="M8 5.2V8l2 1.4"/></svg>',
  followup: '<svg class="bot-sem-ico is-followup" data-glyph="followup" viewBox="0 0 16 16" aria-hidden="true"><path d="M4 3.4v4.4a1.8 1.8 0 0 0 1.8 1.8h6.4"/><path d="m9.6 7 2.6 2.6-2.6 2.6"/></svg>',
};

function _botHashPhase(seed) {
  const s = String(seed || '');
  let h = 0;
  for (let i = 0; i < s.length; i++) h = ((h * 31) + s.charCodeAt(i)) | 0;
  return Math.abs(h) % 4;
}

function _botFlowDefaultKind(flow) {
  const f = String(flow || '').trim().toLowerCase();
  if (f === 'research') return 'search';
  if (f === 'archive') return 'book';
  if (f === 'quick') return 'reply';
  if (f === 'brief') return 'organize';
  if (f === 'build') return 'code';
  return '';
}

function _botMatchStageKind(stageLabel) {
  const s = String(stageLabel || '').replace(/^\d+\s*/, '').trim();
  if (!s) return '';
  if (/(?:测试与验收|独立验收|核对原文|验收|测试|核对|审查|复核|质检|校对|review|\bqa\b|verify|audit|test)/i.test(s)) return 'verify';
  if (/(?:调研|检索|排查|定位|勘察|分析|收集|搜索|情报|research|investigat|search|analy)/i.test(s)) return 'search';
  if (/(?:思考规划|制定方案|设计|规划|方案|架构|思考|构思|立项|拆解|design|plan|architect|spec)/i.test(s)) return 'think';
  if (/(?:直接回复|回复|问答|答复|沟通|飞书|群聊|reply|chat|respond)/i.test(s)) return 'reply';
  if (/(?:整理原文|原文|阅读|文档|手册|知识库|归档|资料|archive|doc|read|wiki)/i.test(s)) return 'book';
  if (/(?:撰写报告|交付草稿|执行交付|报告|草稿|汇总|总结|梳理|周报|交付|report|draft|brief|summar)/i.test(s)) return 'organize';
  if (/(?:页面|界面|视觉|样式|前端|浏览器|截图|图标|配色|\bui\b|\bux\b|browser|visual|style|css)/i.test(s)) return 'browser';
  if (/(?:补改|修改|编辑|修订|调整|文案|润色|patch|edit|copy)/i.test(s)) return 'edit';
  if (/(?:部署|发布|运维|配置|环境|接入|权限|集成|deploy|release|ops|config|mcp)/i.test(s)) return 'tool';
  if (/(?:研发|开发|实现|编码|代码|重构|修复|构建|编译|脚本|build|code|dev|impl|fix)/i.test(s)) return 'code';
  return '';
}

function _botMatchTextTaskKind(text) {
  const s = String(text || '').trim();
  if (!s) return '';
  if (/(?:测试与验收|独立验收|回归测试|验收|核对原文|核对|质检|代码审查|code\s*review|\bqa\b|\bverify\b|\be2e\b|单测)/i.test(s)) return 'verify';
  if (/(?:制定方案|思考规划|方案设计|架构设计|设计一下|融合在一起|产品设计|交互设计|原型|规划|设计|架构|思路|方案|design|architect|plan|roadmap)/i.test(s)) return 'think';
  if (/(?:信息调研|竞品分析|根因定位|调研|排查|检索|搜索|查一下|查证|定位|分析原因|research|investigat|diagnos|search|audit)/i.test(s)) return 'search';
  if (/(?:部署|发布|发版|运维|隧道|代理|插件|\bmcp\b|docker|ci\/cd|重启服务|环境配置|权限配置|证书|deploy|release|tunnel)/i.test(s)) return 'tool';
  if (/(?:配色|样式|皮肤|图标|\bicon\b|布局|页面|界面|前端|按钮|弹窗|侧边栏|任务列表|看板|视觉|截图|浏览器|消息流|\bcss\b|\bui\b|\bux\b|hover|popover|viewport|playwright)/i.test(s)) return 'browser';
  if (/(?:重构|开发|研发|编码|接口|后端|数据库|sqlite|脚本|编译|构建|报错|崩溃|\bbug\b|修复|实现|代码|分支|\bgit\b|python|electron|swift|code|build|refactor|fix|\bapi\b)/i.test(s)) return 'code';
  if (/(?:补改|改一下|改成|文案|润色|措辞|微调|修改|编辑|替换|去掉|patch|edit|copywrite)/i.test(s)) return 'edit';
  if (/(?:整理原文|原文|知识库|文档|手册|规范|\bskill\b|阅读|归档|readme|docs?|wiki|archive)/i.test(s)) return 'book';
  if (/(?:撰写报告|报告|汇总|总结|周报|复盘|清单|草稿|梳理|汇报|report|summary|brief|digest)/i.test(s)) return 'organize';
  if (/(?:直接回复|回复|答复|飞书|群聊|消息|通知|催办|沟通|问答|reply|feishu|lark|message|chat)/i.test(s)) return 'reply';
  return '';
}

function _botIsGenericStageLabel(stageLabel) {
  const s = String(stageLabel || '').replace(/^\d+\s*/, '').trim();
  if (!s) return true;
  return /^(?:直接回复|执行交付|交付草稿|主任务|协同阶段|并行阶段|阶段\s*\d*)$/i.test(s);
}

function _botResolveStageGlyphKind(stg, matter) {
  const lbl = stg?.clean_label || stg?.stage_label || '';
  const fromStage = _botMatchStageKind(lbl);
  if (fromStage) return fromStage;
  const sNodes = Array.isArray(stg?.nodes) ? stg.nodes : [];
  for (const nd of sNodes) {
    const nk = _botMatchTextTaskKind(`${nd?.slug || ''} ${nd?.title || ''}`);
    if (nk) return nk;
  }
  return _botFlowDefaultKind(matter?.task_flow) || _botMatchTextTaskKind(matter?.title) || 'code';
}

function _botResolveNodeGlyphKind(nd, stageLabel, matter, status) {
  const cbMode = String(nd?.collab_badge?.mode || '').trim().toLowerCase();
  if (cbMode === 'mid_exec') return 'edit';
  if (cbMode === 'co_design') return 'think';
  if (status !== 'running') {
    if (cbMode === 'parallel_branch') return 'branch';
    if (cbMode === 'sequence_wait') return 'queue';
    if (cbMode === 'tail_followup') return 'followup';
  }
  const stgLbl = stageLabel || nd?.stage_label || '';
  const stageKind = _botMatchStageKind(stgLbl);
  const textKind = _botMatchTextTaskKind(`${nd?.slug || ''} ${nd?.title || ''}`);
  if (!_botIsGenericStageLabel(stgLbl) && stageKind) {
    // Specialized stages (调研/设计/验收/整理原文/撰写报告) keep stage identity;
    // generic build/研发 stages allow sharper UI/tool/verify specialization from node text.
    if (stageKind === 'code' && textKind && textKind !== 'reply' && textKind !== 'edit') return textKind;
    return stageKind;
  }
  if (textKind) return textKind;
  if (stageKind) return stageKind;
  return _botFlowDefaultKind(matter?.task_flow) || _botMatchTextTaskKind(matter?.title) || 'code';
}

function _botResolveMatterGlyphKind(m) {
  if (!m || typeof m !== 'object') return 'code';
  const stepKind = _botMatchTextTaskKind(m.active_step_title || '');
  if (stepKind) return stepKind;
  const phaseLbl = String(m.current_phase || '').trim();
  const phaseKind = _botMatchStageKind(phaseLbl);
  const titleKind = _botMatchTextTaskKind(m.title || '');
  if (!_botIsGenericStageLabel(phaseLbl) && phaseKind) {
    if (phaseKind === 'code' && titleKind && titleKind !== 'reply') return titleKind;
    return phaseKind;
  }
  if (titleKind) return titleKind;
  const digestKind = _botMatchTextTaskKind(m.digest_md || '');
  if (digestKind) return digestKind;
  if (phaseKind) return phaseKind;
  return _botFlowDefaultKind(m.task_flow) || 'code';
}

function _botLiveSvgByKind(kind) {
  const map = (typeof A2UI_LIVE_GLYPH_MAP === 'object' && A2UI_LIVE_GLYPH_MAP) ? A2UI_LIVE_GLYPH_MAP : null;
  if (map && typeof map[kind] === 'string' && map[kind]) return map[kind];
  if (typeof A2UI_LIVE_CODE_GLYPH === 'string' && A2UI_LIVE_CODE_GLYPH) return A2UI_LIVE_CODE_GLYPH;
  return _botStatusGlyphHtml('running');
}

function _botStaticSvgByKind(kind) {
  return _BOT_STATIC_TASK_ICONS[kind] || _BOT_STATIC_TASK_ICONS.code;
}

function _botTreeGlyphHtml(kind, status, seedId) {
  const safeKind = String(kind || 'code').replace(/[^a-z0-9_-]/gi, '') || 'code';
  const semLbl = _BOT_SEMANTIC_LABELS[safeKind] || '';
  const statusLbl = _botStatusLabel(status);
  const tip = semLbl ? `${statusLbl} · ${semLbl}` : statusLbl;
  if (status === 'done' || status === 'blocked' || status === 'failed') {
    const st = (status === 'blocked' || status === 'failed') ? 'blocked' : 'done';
    return `<span class="bot-row-glyph is-status-${st}" data-glyph-kind="${_botEsc(safeKind)}" title="${_botEsc(tip)}">${_botStatusGlyphHtml(st)}</span>`;
  }
  if (status === 'running') {
    const phase = _botHashPhase(seedId || safeKind);
    const svg = _botLiveSvgByKind(safeKind);
    return `<span class="bot-row-glyph is-live is-kind-${_botEsc(safeKind)} is-phase-${phase}" data-glyph-kind="${_botEsc(safeKind)}" title="${_botEsc(tip)}">${svg}</span>`;
  }
  const stCls = status === 'paused' ? 'is-sem-paused' : 'is-sem-wait';
  return `<span class="bot-row-glyph ${stCls} is-kind-${_botEsc(safeKind)}" data-glyph-kind="${_botEsc(safeKind)}" title="${_botEsc(tip)}">${_botStaticSvgByKind(safeKind)}</span>`;
}

function _botSingleRunningGlyphHtml(matterOrId) {
  const m = (matterOrId && typeof matterOrId === 'object') ? matterOrId : { id: String(matterOrId || '') };
  const kind = _botResolveMatterGlyphKind(m);
  const phase = _botHashPhase(m.id || kind);
  const svg = _botLiveSvgByKind(kind);
  const semLbl = _BOT_SEMANTIC_LABELS[kind] || '';
  const tip = semLbl ? `进行中 · ${semLbl}` : '进行中';
  return `<span class="bot-row-live-ico is-kind-${_botEsc(kind)} is-phase-${phase}" data-glyph-kind="${_botEsc(kind)}" title="${_botEsc(tip)}" aria-hidden="true">${svg}</span>`;
}

function _botMatterHasTree(m) {
  if (!m || m.bucket !== 'tracking' || !m.is_multi_task) return false;
  const treeStages = Array.isArray(m.tree_stages) ? m.tree_stages : [];
  const flatPreview = Array.isArray(m.preview_nodes) ? m.preview_nodes : [];
  return treeStages.length > 0 || flatPreview.length > 0;
}

function _renderLeftMatterRowHtml(m, grpId, opts = {}) {
  const isSel = (botState.rightMode === 'matter' || botState.rightMode === 'tracking') && botState.selectedMatterId === m.id;
  const isArchived = m.bucket === 'archived' || grpId === 'completed';
  const isDanger = !isArchived && (m.sub_bucket === 'urgent' || m.sub_bucket === 'blocked');
  const treeStages = Array.isArray(m.tree_stages) ? m.tree_stages : [];
  const flatPreview = Array.isArray(m.preview_nodes) ? m.preview_nodes : [];
  const hasTree = !isArchived && _botMatterHasTree(m);
  const reserveCaretSlot = Boolean(opts.reserveCaretSlot) && !hasTree;
  const isExpanded = hasTree && _isBotMatterTreeExpanded(m.id);
  const allTreeNodes = treeStages.length
    ? treeStages.flatMap(stg => (Array.isArray(stg.nodes) ? stg.nodes : []))
    : flatPreview;
  const hasActiveChild = Boolean(isExpanded && isSel && botState.selectedNodeId && allTreeNodes.some(nd => nd.id === botState.selectedNodeId));

  const renderChildBtn = (nd, opts = {}) => {
    const ndSel = isSel && botState.selectedNodeId === nd.id;
    const ndBlk = nd.status === 'blocked' || nd.status === 'failed';
    const ndStatus = ndBlk ? 'blocked' : (nd.status === 'running' ? 'running' : (nd.status === 'done' ? 'done' : (nd.status === 'paused' ? 'paused' : 'waiting')));
    const ndKind = _botResolveNodeGlyphKind(nd, opts.stageLabel || nd.stage_label || '', m, ndStatus);
    const ndGlyphHtml = _botTreeGlyphHtml(ndKind, ndStatus, nd.id);
    const ndMeta = ndBlk ? _botShortBlockTag(nd.error_summary) : (nd.runner || '');
    const rawLabel = nd.slug || nd.title || '';
    const displayLabel = opts.stripStage ? _botStripStagePrefix(rawLabel, opts.stripStage) : rawLabel;
    const tipText = ndBlk && nd.error_summary ? nd.error_summary : (nd.title || rawLabel);
    const ndTitleAttr = tipText ? ` title="${_botEsc(tipText)}"` : '';
    const stepHtml = opts.stepNum ? `<span class="bot-tree-step">${_botEsc(opts.stepNum)}</span>` : '';
    const cb = nd && typeof nd.collab_badge === 'object' ? nd.collab_badge : null;
    const collabTagHtml = (cb && cb.label)
      ? `<span class="bot-tree-collab-tag is-${_botEsc(String(cb.mode || 'collab').replace(/[^a-z0-9_-]/gi, ''))}" title="${_botEsc(cb.full_label || cb.label)}">${_botEsc(cb.label)}</span>`
      : '';
    const stCls = ndBlk ? ' is-danger' : (nd.status === 'done' ? ' is-done' : (nd.status === 'waiting' ? ' is-waiting' : (nd.status === 'paused' ? ' is-paused' : '')));
    return `<button type="button" class="bot-tree-child${ndSel ? ' is-active' : ''}${stCls}" data-cmd="botselectnode" data-matter="${_botEsc(m.id)}" data-node="${_botEsc(nd.id)}"${ndTitleAttr}>
      ${ndGlyphHtml}
      ${stepHtml}
      <span class="bot-row-title">${_botEsc(displayLabel)}</span>
      ${collabTagHtml}
      ${ndMeta ? `<span class="bot-row-meta">${_botEsc(ndMeta)}</span>` : ''}
    </button>`;
  };

  let treeHtml = '';
  if (isExpanded) {
    if (treeStages.length > 0) {
      const stageRowsHtml = treeStages.map((stg, sIdx) => {
        const sNodes = Array.isArray(stg.nodes) ? stg.nodes : [];
        if (!sNodes.length) return '';
        const stepNum = _botStageStepNum(stg.stage_label, stg.stage_idx ?? sIdx);
        const cleanLbl = stg.clean_label || String(stg.stage_label || '').replace(/^\d+\s*/, '').trim() || `阶段 ${sIdx + 1}`;

        // Single-node stage: render directly as a first-level tree branch item
        if (sNodes.length === 1) {
          return `<div class="bot-tree-branch" data-bot-key="br:node:${_botEsc(sNodes[0].id)}">${renderChildBtn(sNodes[0], { stepNum, stageLabel: cleanLbl })}</div>`;
        }

        // Multi-node stage: collapsible relational branch with nested children
        const stageKey = `${m.id}:${stg.stage_idx}`;
        const hasFocused = isSel && Boolean(botState.selectedNodeId) && sNodes.some(n => n.id === botState.selectedNodeId);
        const defaultOpen = hasFocused || Number(stg.blocked || 0) > 0 || Number(stg.running || 0) > 0;
        const explicit = botState.expandedTreeStages[stageKey];
        const stageOpen = explicit !== undefined ? Boolean(explicit) : defaultOpen;
        const stgBlk = Number(stg.blocked || 0) > 0;
        const stgStatus = stg.status || (stgBlk ? 'blocked' : (Number(stg.running || 0) > 0 ? 'running' : (Number(stg.done || 0) === sNodes.length ? 'done' : 'waiting')));
        const stgKind = _botResolveStageGlyphKind(stg, m);
        const stgGlyphHtml = _botTreeGlyphHtml(stgKind, stgStatus, `stg:${stageKey}`);
        const stgCount = `${Number(stg.done || 0)}/${Number(stg.total || sNodes.length)}`;

        let nestedHtml = '';
        if (stageOpen) {
          const showAll = Boolean(botState.expandedTreeStageAll[stageKey]) || sNodes.length <= 5;
          let visibleNodes = sNodes;
          let hiddenNodes = [];
          if (!showAll) {
            const rank = n => (n.id === botState.selectedNodeId ? 0 : ((n.status === 'blocked' || n.status === 'failed') ? 1 : (n.status === 'running' ? 2 : (n.status === 'paused' ? 3 : (n.status === 'waiting' ? 4 : 5)))));
            const picked = new Set([...sNodes].sort((a, b) => rank(a) - rank(b)).slice(0, 4).map(n => n.id));
            visibleNodes = sNodes.filter(n => picked.has(n.id));
            hiddenNodes = sNodes.filter(n => !picked.has(n.id));
          }
          const childItemsHtml = visibleNodes.map(nd => `<div class="bot-tree-leaf" data-bot-key="leaf:${_botEsc(nd.id)}">${renderChildBtn(nd, { stripStage: cleanLbl, stageLabel: cleanLbl })}</div>`).join('');
          let moreHtml = '';
          if (hiddenNodes.length > 0) {
            const hdDone = hiddenNodes.filter(n => n.status === 'done').length;
            const hdWait = hiddenNodes.filter(n => n.status === 'waiting' || n.status === 'paused').length;
            const hdBits = [];
            if (hdDone) hdBits.push(`${hdDone} 完成`);
            if (hdWait) hdBits.push(`${hdWait} 等待`);
            const hdSummary = `展开其余 ${hiddenNodes.length} 项${hdBits.length ? ` · ${hdBits.join(' / ')}` : ''}`;
            moreHtml = `<div class="bot-tree-leaf"><button type="button" class="bot-tree-more" data-cmd="botexpandtreestageall" data-key="${_botEsc(stageKey)}"><span class="bot-tree-more-caret" aria-hidden="true">${_botChevronSvg('bot-chev-ico is-xs')}</span><span>${_botEsc(hdSummary)}</span></button></div>`;
          }
          nestedHtml = `<div class="bot-tree-stage-children">${childItemsHtml}${moreHtml}</div>`;
        }

        return `<div class="bot-tree-branch is-stage-branch${stageOpen ? ' is-open' : ''}" data-bot-key="br:stg:${_botEsc(stageKey)}">
          <button type="button" class="bot-tree-stage-row${stgBlk ? ' is-danger' : ''}${stgStatus === 'done' ? ' is-done' : ''}${stgStatus === 'waiting' ? ' is-waiting' : ''}" data-cmd="bottoggletreestage" data-matter="${_botEsc(m.id)}" data-stage="${_botEsc(stg.stage_idx)}" data-open="${stageOpen ? '1' : '0'}" aria-expanded="${stageOpen}">
            <span class="bot-tree-stage-caret${stageOpen ? ' is-open' : ''}" aria-hidden="true">${_botChevronSvg('bot-chev-ico is-sm')}</span>
            ${stgGlyphHtml}
            <span class="bot-tree-step">${_botEsc(stepNum)}</span>
            <span class="bot-row-title">${_botEsc(cleanLbl)}</span>
            <span class="bot-row-meta${stgBlk ? ' is-danger' : ''}">${_botEsc(stgCount)}</span>
          </button>
          ${nestedHtml}
        </div>`;
      }).join('');
      treeHtml = `<div class="bot-tree-children is-relational">${stageRowsHtml}</div>`;
    } else {
      const childRows = flatPreview.map(nd => `<div class="bot-tree-branch" data-bot-key="br:node:${_botEsc(nd.id)}">${renderChildBtn(nd)}</div>`).join('');
      const foldedBtn = m.folded_nodes_count > 0
        ? `<div class="bot-tree-branch"><button type="button" class="bot-tree-more" data-cmd="botopenpano" data-key="${_botEsc(m.id)}"><span class="bot-tree-more-caret" aria-hidden="true">${_botChevronSvg('bot-chev-ico is-xs')}</span><span>${_botEsc(m.folded_summary)}</span></button></div>`
        : '';
      treeHtml = `<div class="bot-tree-children is-relational">${childRows}${foldedBtn}</div>`;
    }
  }

  const isRecentDone = !isArchived && (m.sub_bucket === 'recent_done' || grpId === 'recent_done');
  const hasLiveIco = !isArchived && !hasTree && (grpId === 'running' || m.sub_bucket === 'running');
  const rowCls = [
    'bot-matter-row',
    isSel ? 'is-active' : '',
    isArchived ? 'is-completed-row' : '',
    isRecentDone ? 'is-recent-done-row' : '',
    (isSel && hasActiveChild) ? 'has-active-child' : '',
    (isDanger && !hasTree) ? 'is-danger-row' : '',
    hasTree ? 'has-tree' : '',
    reserveCaretSlot ? 'has-caret-slot' : '',
    hasLiveIco ? 'has-live-ico' : '',
    isExpanded ? 'is-expanded' : '',
  ].filter(Boolean).join(' ');
  const metaDanger = isDanger && !hasTree;
  const visibleMeta = _botVisibleRowMeta(m, grpId);
  const verifyTagHtml = (isArchived && m.verify_label)
    ? `<span class="bot-verify-tag is-${_botVerifyTagClass(m.verify_source)}">${_botEsc(m.verify_label)}</span>`
    : '';
  const showRowProj = !botState.line && Boolean(m.line_name && m.line_name !== '全局');
  const rowProjHtml = showRowProj
    ? `<span class="bot-row-proj" title="所属项目：${_botEsc(m.line_name)}">${_botEsc(m.line_name)}</span>`
    : '';
  const rowInnerHtml = `<span class="bot-row-body">
        <span class="bot-row-top-line">
          <span class="bot-row-title">${_botEsc(m.title)}</span>
          ${verifyTagHtml}
          ${rowProjHtml}
          ${visibleMeta ? `<span class="bot-row-meta${metaDanger ? ' is-danger' : ''}">${_botEsc(visibleMeta)}</span>` : ''}
        </span>
      </span>`;

  const previewAttrs = _botMatterPreviewAttrs(m, grpId);
  const liveIcoHtml = hasLiveIco ? _botSingleRunningGlyphHtml(m) : '';
  const rowElHtml = hasTree
    ? `<div class="${rowCls}" data-matter="${_botEsc(m.id)}">
        <button type="button" class="bot-tree-caret-btn${isExpanded ? ' is-open' : ''}" data-cmd="bottogglemattertree" data-key="${_botEsc(m.id)}" aria-expanded="${isExpanded}" aria-label="${isExpanded ? '收起子任务' : '展开子任务'}" title="${isExpanded ? '收起子任务' : '展开子任务'}">${_botChevronSvg()}</button>
        <button type="button" class="bot-matter-main" data-cmd="botselectmatter" data-key="${_botEsc(m.id)}" aria-current="${isSel ? 'true' : 'false'}" ${previewAttrs}>${rowInnerHtml}</button>
      </div>`
    : `<button type="button" class="${rowCls}" data-cmd="botselectmatter" data-key="${_botEsc(m.id)}" aria-current="${isSel ? 'true' : 'false'}" ${previewAttrs}>${liveIcoHtml}${rowInnerHtml}</button>`;

  return `<div class="bot-matter-wrap${isExpanded ? ' is-expanded' : ''}" data-bot-key="mat:${_botEsc(m.id)}">
    ${rowElHtml}
    ${treeHtml}
  </div>`;
}

function _botVerifyTagClass(source) {
  if (source === 'secretary_auto') return 'auto';
  if (source === 'implicit_pass') return 'implicit';
  if (source === 'direct_qa') return 'qa';
  if (source === 'ignored') return 'ignored';
  return 'manual';
}

function _renderBotMsgAttachmentsHtml(msg) {
  const atts = Array.isArray(msg?.attachments) ? msg.attachments : [];
  if (!atts.length || typeof renderCfAttachments !== 'function') return '';
  return renderCfAttachments(atts);
}

function _botLineNameById(lineId) {
  const lid = String(lineId || '').trim();
  if (!lid) return '';
  const allLines = (typeof data !== 'undefined' && Array.isArray(data?.lines)) ? data.lines : [];
  const found = allLines.find(x => x && String(x.id || '') === lid);
  return found ? String(found.name || lid) : lid;
}

function _botValidLineId(lineId) {
  const lid = String(lineId || '').trim();
  if (!lid) return '';
  const wsLines = Array.isArray(botState.workspace?.lines) ? botState.workspace.lines : [];
  const appLines = (typeof data !== 'undefined' && Array.isArray(data?.lines)) ? data.lines : [];
  const pool = appLines.length ? appLines : wsLines;
  if (!pool.length) return lid;
  return pool.some(l => l && String(l.id || '') === lid) ? lid : '';
}

function _botSaveMemberViewPref(botId) {
  const bid = String(botId || botState.activeBotId || 'master').trim() || 'master';
  if (!botState.memberViewPrefs || typeof botState.memberViewPrefs !== 'object') {
    botState.memberViewPrefs = {};
  }
  botState.memberViewPrefs[bid] = {
    line: String(botState.line || '').trim(),
    softLinePrefDismissed: Boolean(botState.softLinePrefDismissed),
    followupTaskId: String(botState.followupTaskId || '').trim(),
  };
}

function _botRestoreMemberViewPref(botId, targetMember = null) {
  const bid = String(botId || botState.activeBotId || 'master').trim() || 'master';
  const saved = (botState.memberViewPrefs && typeof botState.memberViewPrefs === 'object')
    ? botState.memberViewPrefs[bid]
    : null;
  const restoredLine = saved ? _botValidLineId(saved.line) : '';
  const restoredDismissed = saved ? Boolean(saved.softLinePrefDismissed) : false;
  const restoredFollowup = saved ? String(saved.followupTaskId || '').trim() : '';
  botState.line = restoredLine;
  botState.softLinePrefDismissed = restoredDismissed;
  botState.followupTaskId = restoredFollowup;
  const member = targetMember || _getBotGroupMembers().find(m => m.id === bid) || null;
  const boundLine = (member && !member.is_master && member.line) ? String(member.line).trim() : '';
  botState.dispatchLine = boundLine || ((botState.line && !botState.softLinePrefDismissed) ? botState.line : '');
}

function _botResolveFollowupTargetTask(taskId = '') {
  const tid = String(taskId || botState.followupTaskId || '').trim();
  if (!tid) return null;
  const allTasks = (typeof data !== 'undefined' && Array.isArray(data?.tasks)) ? data.tasks : [];
  return allTasks.find(x => x && x.id === tid) || null;
}

function _botReplyIcoSvg(cls = 'bot-task-followup-icon') {
  return `<svg class="${cls}" viewBox="0 0 16 16" aria-hidden="true"><path d="M13.6 9.9a1.6 1.6 0 0 1-1.6 1.6H5.3L2.4 13.8V3.8a1.6 1.6 0 0 1 1.6-1.6h8a1.6 1.6 0 0 1 1.6 1.6Z"/></svg>`;
}

function _botFollowupDisplayTitle(item) {
  const rawTitle = String(item?.title || item?.id || '').trim();
  if (!rawTitle) return '';
  if (!/(?:\.\.\.|…)+$/.test(rawTitle)) return rawTitle;
  const prefix = rawTitle.replace(/(?:\.\.\.|…)+$/, '').replace(/\s+/g, ' ').trim();
  if (prefix.length < 6) return rawTitle;
  const rawBody = String(item?.body_excerpt || item?.body || '').trim();
  if (!rawBody) return rawTitle;
  let firstClean = '';
  for (const ln of rawBody.split(/\r?\n/)) {
    const s = ln.trim();
    if (!s || s.startsWith('---') || s.startsWith('【工作台') || s.startsWith('[system')) continue;
    const cleaned = s.replace(/^(?:#{1,6}|>|[-*+•])\s+/, '').replace(/\s+/g, ' ').trim();
    if (cleaned) {
      firstClean = cleaned;
      break;
    }
  }
  if (firstClean.length > rawTitle.length && firstClean.startsWith(prefix)) {
    return firstClean.slice(0, 160);
  }
  return rawTitle;
}

function setBotQuickFollowupTarget(taskId, { toggle = false, focusInput = true } = {}) {
  const tid = String(taskId || '').trim();
  const nextId = (toggle && botState.followupTaskId === tid) ? '' : tid;
  if (nextId && !_botResolveFollowupTargetTask(nextId)) {
    if (typeof toast === 'function') toast('未找到该任务，可能已被删除');
    return;
  }
  const inpBefore = document.getElementById('agentInput');
  const prevText = inpBefore ? String(inpBefore.value || '') : '';
  if (prevText && typeof saveAgentScopeDraft === 'function' && inpBefore?.dataset?.draftScope) {
    saveAgentScopeDraft(inpBefore.dataset.draftScope, prevText);
  }
  if (nextId && botState.pendingRouteChoice) {
    _clearBotRouteChoiceTimer();
    botState.pendingRouteChoice = null;
  }
  botState.followupTaskId = nextId;
  _botSaveMemberViewPref(botState.activeBotId);
  if (typeof render === 'function') render();
  if (focusInput) {
    setTimeout(() => {
      const inp = document.getElementById('agentInput');
      if (!inp) return;
      if (prevText && !inp.value) {
        inp.value = prevText;
        if (typeof syncComposerTextareaHeight === 'function') syncComposerTextareaHeight(inp, { keepScrollPinned: false });
      }
      inp.focus();
      try {
        const end = inp.value.length;
        inp.setSelectionRange(end, end);
      } catch {}
    }, 20);
  }
}

function clearBotQuickFollowupTarget({ focusInput = false } = {}) {
  if (!botState.followupTaskId) return;
  setBotQuickFollowupTarget('', { toggle: false, focusInput });
}

function _renderBotTaskFollowupHtml(item, linkedMat, isCandidate, card) {
  const title = _botFollowupDisplayTitle(item) || item.id;
  const status = isCandidate ? 'candidate' : (item.status || '');
  const needsReply = status === 'waiting' && item.reason === 'agent_question';
  const needsPlanApproval = status === 'waiting' && item.reason === 'plan_confirm';
  const isBlocked = !isCandidate && status === 'blocked';
  const isTakeover = isBlocked && (card?.attention === 'takeover' || Boolean(item.takeover));
  let attentionTone = '';
  let attentionCtaLabel = '';
  if (needsReply) {
    attentionTone = 'reply';
    attentionCtaLabel = '去回答';
  } else if (needsPlanApproval) {
    attentionTone = 'plan';
    attentionCtaLabel = '去确认';
  } else if (isTakeover) {
    attentionTone = 'blocked';
    attentionCtaLabel = '去接管';
  } else if (isBlocked) {
    attentionTone = 'blocked';
    attentionCtaLabel = '去处理';
  }
  const semKind = !isCandidate && typeof getTaskSemanticKind === 'function' ? getTaskSemanticKind(item) : '';
  const isInfoSummary = !isCandidate && typeof isInfoSummaryTask === 'function' && isInfoSummaryTask(item);
  const statusLabel = isCandidate
    ? '待确认'
    : (typeof getTaskStatusLabel === 'function'
      ? getTaskStatusLabel(item, status)
      : (needsReply ? '等你回答' : needsPlanApproval ? '方案待确认' : ((typeof statuses !== 'undefined' && statuses[status]) || status || '推进中')));
  const openLabel = isCandidate
    ? '原地确认启动'
    : (needsReply
      ? '去回答此任务问题'
      : (needsPlanApproval
        ? '去确认执行方案'
        : (isTakeover ? '去接管浏览器验证' : (isBlocked ? '查看受阻原因并处理' : '查看任务详情与上下文'))));
  const needsTodo = status === 'done' || needsReply || needsPlanApproval;
  const jumpTab = linkedMat?.bucket || (needsTodo ? 'todo' : 'tracking');
  const stats = botState.workspace?.task_progress?.[`task:${item.id}`] ?? linkedMat?.node_stats;
  const progress = stats?.total > 1
    ? `<span class="bot-task-followup-count">${_botEsc(stats.done)}/${_botEsc(stats.total)}</span>`
    : '';
  const turnsCnt = !isCandidate ? Number(item.turns_count || 1) : 1;
  const roundsBadge = turnsCnt > 1
    ? `<span class="bot-task-followup-rounds" title="已完成或进行至第 ${turnsCnt} 轮对话">${_botEsc(turnsCnt)} 轮</span>`
    : '';
  const qLen = !isCandidate && Array.isArray(item.queued_messages) ? item.queued_messages.length : 0;
  const queuedBadge = qLen > 0
    ? `<span class="bot-task-followup-queued" title="有 ${qLen} 条追加指令排队等待下一轮">+${_botEsc(qLen)} 排队</span>`
    : '';
  const itemLine = String(item.line || card?.line || '').trim();
  const lineLabel = _botLineNameById(itemLine) || String(card?.line_name || '').trim();
  const rtInfo = (item.line_routing && typeof item.line_routing === 'object') ? item.line_routing : null;
  const rtLevel = String(rtInfo?.level || card?.routing_level || '').trim().toLowerCase();
  const rtReason = String(rtInfo?.reason || card?.routing_reason || '').trim();
  const isFallback = rtLevel === 'low';
  const allLines = (typeof data !== 'undefined' && Array.isArray(data?.lines)) ? data.lines : [];
  const lineTip = rtReason
    ? `所属项目：${lineLabel}（${rtReason}）· 点击切换项目`
    : `所属项目：${lineLabel} · 点击切换项目`;
  const lineBtn = (lineLabel && allLines.length > 1)
    ? `<button type="button" class="bot-task-followup-line${isFallback ? ' is-fallback' : ''}" data-cmd="botreassignlinepicker" data-key="${_botEsc(item.id)}" data-line="${_botEsc(itemLine)}" aria-label="${_botEsc(lineTip)}" title="${_botEsc(lineTip)}" aria-haspopup="listbox" aria-expanded="false">
        ${isFallback ? '<span class="bot-task-followup-line-dot" aria-hidden="true"></span>' : _botFolderIcoSvg('bot-task-followup-line-ico')}<span class="bot-task-followup-line-label">${_botEsc(lineLabel)}</span>${_botChevronDownSvg('bot-task-followup-line-caret')}
      </button>`
    : '';
  const isQueuedTarget = status === 'running' || status === 'publishing' || status === 'queued';
  const isFollowupTargeted = !isCandidate && botState.rightMode === 'chat' && botState.followupTaskId === item.id;
  const replyTip = isFollowupTargeted
    ? `取消定向追问「${title}」`
    : (isQueuedTarget
      ? `定向追加到「${title}」下一轮队列（跳过智能调度）`
      : `定向追问「${title}」（跳过智能调度，直接发到此任务）`);
  const replyBtn = !isCandidate
    ? `<button type="button" class="bot-task-followup-reply${isFollowupTargeted ? ' is-active' : ''}" data-cmd="botquickfollowup" data-key="${_botEsc(item.id)}" aria-label="${_botEsc(replyTip)}" title="${_botEsc(replyTip)}" aria-pressed="${isFollowupTargeted ? 'true' : 'false'}">${_botReplyIcoSvg('bot-task-followup-icon')}</button>`
    : '';
  const statusTip = item.reason && !needsReply && !needsPlanApproval ? ` title="${_botEsc(String(item.reason).slice(0, 180))}"` : '';
  const openDescription = `${openLabel}：${title}，${statusLabel}${turnsCnt > 1 ? `，共 ${turnsCnt} 轮` : ''}${progress ? `，已完成 ${stats.done} / ${stats.total} 项` : ''}${qLen > 0 ? `，排队 ${qLen} 条` : ''}`;

  const isCompletionReplyCard = Boolean(card?.completion_summary);
  const isAttentionCard = Boolean(card?.attention);
  let summaryBlockHtml = '';
  let summaryVariantCls = '';
  if (!isCandidate && status === 'done' && !isCompletionReplyCard && !isAttentionCard && typeof extractTaskSummaryFallback === 'function') {
    const sum = extractTaskSummaryFallback(item);
    const hasSumContent = Boolean(sum.headline || (sum.bullets && sum.bullets.length));
    if (isInfoSummary && hasSumContent) {
      summaryVariantCls = ' has-summary is-summary-info';
      const leadHtml = sum.headline ? `<div class="bot-task-summary-lead">${_botEsc(sum.headline)}</div>` : '';
      const bulletsHtml = sum.bullets.length
        ? `<ul class="bot-task-summary-list">${sum.bullets.slice(0, 3).map(b => `<li>${_botEsc(b)}</li>`).join('')}</ul>`
        : '';
      const metaLbl = semKind === 'research' ? '整理要点' : (semKind === 'qa' ? '直接回复' : '关键信息汇总');
      summaryBlockHtml = `<div class="bot-task-followup-summary" data-bot-key="followup-summary:${_botEsc(item.id)}">
        ${leadHtml}
        ${bulletsHtml}
        <div class="bot-task-summary-foot">
          <span class="bot-task-summary-meta">${_botEsc(metaLbl)}</span>
          <button type="button" class="bot-task-summary-more" data-cmd="botopentaskdetail" data-key="${_botEsc(item.id)}" data-kind="task" data-matter="${_botEsc(linkedMat?.id || '')}" data-tab="${_botEsc(jumpTab)}">查看详情${_botChevronSvg('bot-task-summary-more-ico')}</button>
        </div>
      </div>`;
    } else if (!isInfoSummary) {
      const changedFiles = Number(item.changed_files_count || 0);
      const artsCnt = Number(item.artifacts_count || 0);
      if (changedFiles > 0 || artsCnt > 0) {
        summaryVariantCls = ' has-summary is-summary-outcome';
        const statParts = [];
        if (changedFiles > 0) statParts.push(`改动 ${changedFiles} 个文件`);
        if (artsCnt > 0) statParts.push(`产出 ${artsCnt} 项文件`);
        const statChip = `<span class="bot-task-outcome-stat">${_botEsc(statParts.join(' · '))}</span>`;
        const leadTxt = sum.headline ? `<span class="bot-task-outcome-text">${_botEsc(sum.headline)}</span>` : '';
        summaryBlockHtml = `<button type="button" class="bot-task-followup-outcome" data-bot-key="followup-outcome:${_botEsc(item.id)}" data-cmd="botopentaskdetail" data-key="${_botEsc(item.id)}" data-kind="task" data-matter="${_botEsc(linkedMat?.id || '')}" data-tab="${_botEsc(jumpTab)}" aria-label="${_botEsc(`查看成果明细：${title}`)}">
          ${statChip}
          ${leadTxt}
          <span class="bot-task-outcome-more">${changedFiles > 0 ? '查看改动' : '查看产物'}${_botChevronSvg('bot-task-summary-more-ico')}</span>
        </button>`;
      }
    }
  }

  const tailActionHtml = attentionCtaLabel
    ? `<span class="bot-task-followup-cta is-${_botEsc(attentionTone)}">${_botEsc(attentionCtaLabel)}<span class="bot-task-followup-cta-arrow" aria-hidden="true">→</span></span>`
    : _botChevronSvg('bot-task-followup-chevron');
  const attentionCls = attentionTone ? ` is-attention-active is-attention-${attentionTone}` : '';
  const attentionAttr = attentionTone ? ` data-attention="${_botEsc(attentionTone)}"` : '';

  const headContent = `<button type="button" class="bot-task-followup-main" data-cmd="botopentaskdetail" data-key="${_botEsc(item.id)}" data-kind="${isCandidate ? 'candidate' : 'task'}" data-matter="${_botEsc(linkedMat?.id || '')}" data-tab="${_botEsc(jumpTab)}" aria-label="${_botEsc(openDescription)}" title="${_botEsc(`${openLabel}：${title}`)}">
      <span class="bot-task-followup-status"${statusTip}><span class="bot-task-followup-glyph" aria-hidden="true">${String(_botStatusGlyphHtml(status) || '').replace(/<title>[^<]*<\/title>/g, '')}</span>${_botEsc(statusLabel)}</span>
      <span class="bot-task-followup-title">${_botEsc(title)}</span>
      ${roundsBadge}
      ${queuedBadge}
      ${progress}
      ${tailActionHtml}
    </button>
    ${lineBtn}
    ${replyBtn}`;

  if (summaryBlockHtml) {
    return `<div class="bot-task-followup${isFollowupTargeted ? ' is-followup-target' : ''}${attentionCls}${summaryVariantCls}" data-bot-key="followup:${_botEsc(item.id)}" data-status="${_botEsc(status)}" data-semantic="${_botEsc(semKind)}"${attentionAttr}>
      <div class="bot-task-followup-head" data-bot-key="followup-head:${_botEsc(item.id)}">${headContent}</div>
      ${summaryBlockHtml}
    </div>`;
  }
  return `<div class="bot-task-followup${isFollowupTargeted ? ' is-followup-target' : ''}${attentionCls}" data-bot-key="followup:${_botEsc(item.id)}" data-status="${_botEsc(status)}" data-semantic="${_botEsc(semKind)}"${attentionAttr}>
    ${headContent}
  </div>`;
}

function _renderBotMsgCardsHtml(msg) {
  const cards = Array.isArray(msg?.cards) ? msg.cards : [];
  if (!cards.length) return '';
  const allTasks = (typeof data !== 'undefined' && Array.isArray(data?.tasks)) ? data.tasks : [];
  const allCands = (typeof data !== 'undefined' && Array.isArray(data?.candidates)) ? data.candidates : [];
  const wsMatters = Array.isArray(botState.workspace?.matters) ? botState.workspace.matters : [];
  const wsArchived = Array.isArray(botState.workspace?.archived_matters) ? botState.workspace.archived_matters : [];
  const out = [];
  for (const card of cards) {
    if (!card || (card.kind !== 'bot_task' && card.kind !== 'candidate' && card.kind !== 'task')) continue;
    const itemId = String(card.id || '').trim();
    if (!itemId) continue;
    const task = allTasks.find(x => x && x.id === itemId);
    const cand = !task ? allCands.find(x => x && x.id === itemId) : null;
    const linkedMat = wsMatters.find(m => m && (m.source_fingerprint === `task:${itemId}` || m.source_fingerprint === `cand:${itemId}`))
      || wsArchived.find(m => m && (m.source_fingerprint === `task:${itemId}` || m.source_fingerprint === `cand:${itemId}`));
    if (task || cand) out.push(_renderBotTaskFollowupHtml(task || cand, linkedMat, !task, card));
  }
  return out.join('');
}

function _renderBotRightPanelToggleHtml() {
  const open = _isBotRightPanelOpen();
  const tip = open ? '收起任务与进度' : '展开任务与进度';
  return `<button type="button" class="tb-btn${open ? ' is-active' : ''}" data-cmd="botgrouptogglerightpanel" aria-label="任务与进度" data-tip="${tip}" data-tip-pos="bottom" aria-expanded="${open}" aria-controls="botTaskPanel">${ICONS.clipboardCheck || ICONS.list}</button>`;
}

function _applyBotDesktopTitlebar({ title = 'Veeco Bot', customCrumbHtml = '', actions = '' } = {}) {
  if (_botIsNarrow()) return;
  if (typeof _desktopTitlebarSlot !== 'undefined') {
    const toggleBtn = _renderBotRightPanelToggleHtml();
    const mergedActions = actions ? `${actions}${toggleBtn}` : toggleBtn;
    _desktopTitlebarSlot = {
      isBotUnified: true,
      title,
      customCrumbHtml,
      actions: mergedActions,
      sidebarRightHtml: '',
    };
  }
}

function _renderBotContextDrawerHtml(bot) {
  if (!bot) return '';
  const sharedMems = _getBotSharedMemories();
  const scopedShared = bot.line
    ? sharedMems.filter(m => !m.line || m.line === bot.line)
    : sharedMems;
  const p0Items = Array.isArray(bot.private_context) ? bot.private_context : [];
  const policyText = bot.ctx_mode === 'rw' ? '每轮自动提炼回写' : '只读共享层';

  const p0ListHtml = p0Items.length
    ? p0Items.map(it => `<div class="bot-ctx-fact">
        <div class="bot-ctx-fact-txt">${_botEsc(it.text)}</div>
        <div class="bot-ctx-fact-meta">
          <span>${it.kind === 'turn' ? '自动提炼' : (it.kind === 'role' || it.kind === 'system' ? '角色定位' : '手动置顶')}</span>
          <button type="button" class="bot-ctx-del-btn" data-cmd="botgroupdelprivate" data-bot="${_botEsc(bot.id)}" data-key="${_botEsc(it.id)}" aria-label="移除该条 P0 记忆">×</button>
        </div>
      </div>`).join('')
    : '<div class="bot-ctx-empty">暂无独占 P0 记忆；每轮对话后会自动提炼，也可手动补充。</div>';

  const p1ListHtml = scopedShared.length
    ? scopedShared.slice(0, 12).map(sm => `<div class="bot-ctx-fact">
        <div class="bot-ctx-fact-txt">${_botEsc(sm.summary)}</div>
        <div class="bot-ctx-fact-meta">
          <button type="button" class="bot-ctx-src-btn" data-cmd="botselectmember" data-key="${_botEsc(sm.bot_id)}">
            ${_renderBotColorDot(sm.bot_color || (sm.bot_id === 'master' ? 'berry' : 'mist'))}
            <span>${_botEsc(sm.bot_name)}</span>
            <span class="bot-ctx-src-line">${_botEsc(sm.line_name || '全部工作线')}</span>
          </button>
          <span class="bot-ctx-fact-right">
            <span>${_botFmtClock(sm.created_at)}</span>
            <button type="button" class="bot-ctx-del-btn" data-cmd="botgroupdelshared" data-key="${_botEsc(sm.id)}" aria-label="删除共享记忆">×</button>
          </span>
        </div>
      </div>`).join('')
    : '<div class="bot-ctx-empty">暂无全组共享记忆；开启自动回写的 Bot 每次完成对话会自动提炼一条结论到这里。</div>';

  const policyToggleBtn = !bot.is_master
    ? `<button type="button" class="bot-btn-ghost" data-cmd="botgrouptogglectxmode" data-key="${_botEsc(bot.id)}">切换为${bot.ctx_mode === 'rw' ? '仅只读共享' : '自动回写共享'}</button>`
    : '';

  return `<div id="botContextDrawer" class="bot-ctx-drawer is-in-modal" role="region" aria-label="双层上下文管理">
    <div class="bot-ctx-drawer-grid">
      <div class="bot-ctx-layer-card">
        <div class="bot-ctx-layer-head">
          <span class="bot-ctx-layer-title"><span class="bot-ctx-prio">P0</span>${_botEsc(bot.name)} 独占高优上下文</span>
          <span class="bot-ctx-layer-cnt">${p0Items.length} 条</span>
        </div>
        <p class="bot-ctx-layer-desc">仅本 Bot 生效、优先级最高；每轮对话后自动提炼，也可手动补充规则或单线目标。</p>
        <div class="bot-ctx-fact-list">${p0ListHtml}</div>
        <div class="bot-ctx-add-row">
          <input id="botPrivateCtxInput" type="text" value="${_botEsc(botState.privateCtxInput || '')}" placeholder="补充一条本 Bot 高优约束或单线目标…" aria-label="补充 P0 私有上下文">
          <button type="button" class="bot-btn-ghost" data-cmd="botgroupaddprivate" data-key="${_botEsc(bot.id)}">加入 P0</button>
        </div>
      </div>
      <div class="bot-ctx-layer-card">
        <div class="bot-ctx-layer-head">
          <span class="bot-ctx-layer-title"><span class="bot-ctx-prio is-shared">P1</span>全组共享上下文层</span>
          <span class="bot-ctx-policy-tag">${_botEsc(policyText)}</span>
        </div>
        <p class="bot-ctx-layer-desc">同工作线内跨 Bot 共享实时进度与关键结论；开启自动回写的 Bot 每轮结束后自动写入。</p>
        <div class="bot-ctx-fact-list">${p1ListHtml}</div>
        <div class="bot-ctx-add-row">
          <input id="botSharedCtxInput" type="text" value="${_botEsc(botState.sharedCtxInput || '')}" placeholder="手动置顶一条全组共享结论…" aria-label="写入全组共享上下文">
          <button type="button" class="bot-btn-ghost" data-cmd="botgroupaddshared" data-key="${_botEsc(bot.id)}">写入共享</button>
        </div>
      </div>
    </div>
    <div class="bot-ctx-drawer-foot">
      <span class="bot-ctx-foot-note">优先级顺序：P0 本 Bot 单线高优上下文 &gt; P1 全组共享进度层</span>
      ${policyToggleBtn ? `<div class="bot-ctx-foot-acts">${policyToggleBtn}</div>` : ''}
    </div>
  </div>`;
}

function _bindBotContextInputs(root, botId) {
  const scope = root || document;
  const bid = String(botId || botState.activeBotId || 'master').trim() || 'master';
  const pCtxInp = scope.querySelector('#botPrivateCtxInput');
  if (pCtxInp && !pCtxInp.dataset.botBound) {
    pCtxInp.dataset.botBound = '1';
    pCtxInp.addEventListener('input', () => { botState.privateCtxInput = pCtxInp.value; });
    pCtxInp.addEventListener('keydown', e => {
      if (e.isComposing) return;
      if (e.key === 'Enter') {
        e.preventDefault();
        handleBotCommand('botgroupaddprivate', bid, null);
      } else if (e.key === 'Escape') {
        e.preventDefault();
        if (typeof close === 'function') close();
      }
    });
  }
  const sCtxInp = scope.querySelector('#botSharedCtxInput');
  if (sCtxInp && !sCtxInp.dataset.botBound) {
    sCtxInp.dataset.botBound = '1';
    sCtxInp.addEventListener('input', () => { botState.sharedCtxInput = sCtxInp.value; });
    sCtxInp.addEventListener('keydown', e => {
      if (e.isComposing) return;
      if (e.key === 'Enter') {
        e.preventDefault();
        handleBotCommand('botgroupaddshared', bid, null);
      } else if (e.key === 'Escape') {
        e.preventDefault();
        if (typeof close === 'function') close();
      }
    });
  }
}

function _openBotProfileModal(botId, opts = {}) {
  const members = _getBotGroupMembers();
  const bot = members.find(m => m.id === botId) || _getActiveBotMember();
  if (!bot || typeof show !== 'function') return;
  const bodyHtml = `<div class="bot-profile-modal">
    <form id="renameform" class="bot-profile-rename-form" data-kind="bot" data-id="${_botEsc(bot.id)}">
      <label class="bot-profile-field">
        <span>Bot 名称与样式</span>
        <div class="bot-profile-name-row">
          <button type="button" class="bot-profile-avatar-btn" data-cmd="botgroupeditmodal" data-key="${_botEsc(bot.id)}" aria-label="编辑 Bot 头像与样式" title="编辑头像与样式">${_renderBotMascot(bot.shape, bot.color, 'bot-profile-mascot', bot.is_master)}</button>
          <input name="title" type="text" maxlength="32" value="${_botEsc(bot.name || '')}" placeholder="输入 Bot 名称…" autocomplete="off">
          <button type="submit" class="primary">保存名称</button>
          <button type="button" class="btn-ghost" data-cmd="botgroupeditmodal" data-key="${_botEsc(bot.id)}">编辑样式</button>
        </div>
      </label>
    </form>
    <div class="bot-profile-sep" role="separator"></div>
    <section class="bot-profile-ctx-sec" aria-label="Bot 上下文">
      <div class="bot-profile-ctx-head">
        <div class="bot-profile-ctx-title-row">
          <span class="bot-profile-ctx-title">Bot 上下文</span>
          <span class="bot-profile-ctx-badge">P0 优先 · P1 共享</span>
        </div>
        <p class="bot-profile-ctx-hint">每次向该 Bot 提问时自动带入：先遵守 P0 本 Bot 独占约束，再参考 P1 全组共享进度。</p>
      </div>
      <div id="botModalContextHost">${_renderBotContextDrawerHtml(bot)}</div>
    </section>
  </div>`;
  show('Bot 名称与上下文', bodyHtml, { botProfile: true, botProfileId: bot.id });
  const dlg = document.getElementById('modal');
  if (dlg) {
    _syncBotMascotColors(dlg);
    _bindBotContextInputs(dlg, bot.id);
    const f = document.getElementById('renameform');
    if (f) {
      f.dataset.kind = 'bot';
      f.dataset.id = bot.id;
    }
    const shouldAutoFocusModalField = () => {
      if (!dlg.open) return false;
      const ae = document.activeElement;
      const closeBtn = dlg.querySelector('#close');
      return !ae || !dlg.contains(ae) || ae === dlg || ae === closeBtn;
    };
    if (opts.focusContext) {
      const ctxInp = dlg.querySelector('#botPrivateCtxInput');
      setTimeout(() => {
        if (!shouldAutoFocusModalField()) return;
        ctxInp?.scrollIntoView({ block: 'nearest' });
        ctxInp?.focus({ preventScroll: true });
      }, 20);
    } else {
      const nameInp = f?.elements?.title;
      if (nameInp) {
        setTimeout(() => {
          if (!shouldAutoFocusModalField()) return;
          nameInp.focus({ preventScroll: true });
          nameInp.select();
        }, 20);
      }
    }
  }
}

function _refreshBotProfileModalContext() {
  const dlg = document.getElementById('modal');
  if (!dlg || !dlg.open || !dlg.classList.contains('dialog-bot-profile')) return;
  const host = dlg.querySelector('#botModalContextHost');
  if (!host) return;
  const bid = String(dlg.dataset.botProfileId || botState.activeBotId || 'master').trim() || 'master';
  const bot = _getBotGroupMembers().find(m => m.id === bid) || _getActiveBotMember();
  if (!bot) return;
  const focusedId = document.activeElement?.id || '';
  host.innerHTML = _renderBotContextDrawerHtml(bot);
  _syncBotMascotColors(dlg);
  _bindBotContextInputs(dlg, bot.id);
  if (focusedId === 'botPrivateCtxInput' || focusedId === 'botSharedCtxInput') {
    dlg.querySelector(`#${focusedId}`)?.focus({ preventScroll: true });
  }
}

function _renderBotGroupOverviewHtml() {
  const isNarrow = _botIsNarrow();
  const members = _getBotGroupMembers();
  const sharedMems = _getBotSharedMemories();
  const mobileBtn = `<button type="button" class="bot-mob-rail-btn mobile-only" data-cmd="botmobrail" aria-label="展开事项列表">${_botListIcoSvg()}<span>事项</span></button>`;
  const crumbHtml = `<h2 class="bot-v4-top-title">全组 Bot 进度总览</h2><span class="bot-top-pill">${members.length} 个成员</span>`;
  const rightActionsHtml = `<button type="button" class="bot-btn-primary" data-cmd="botgroupopenmodal">+ 新建 Bot</button>`;
  _applyBotDesktopTitlebar({ title: '全组 Bot 进度总览', customCrumbHtml: crumbHtml, actions: rightActionsHtml });

  const cardsHtml = members.map(b => {
    const tone = _botStatusTone(b.status);
    const syncLabel = b.ctx_mode === 'rw' ? '自动回写共享' : '仅只读共享';
    return `<div class="bot-ov-card" role="button" tabindex="0" data-cmd="botselectmember" data-key="${_botEsc(b.id)}">
      <div class="bot-ov-card-top">
        <div class="bot-ov-card-id">
          ${_renderBotMascot(b.shape, b.color, 'bot-ov-mascot', b.is_master)}
          <div class="bot-ov-card-meta">
            <div class="bot-ov-card-name">${_botEsc(b.name)}${b.is_master ? '<span class="bot-ov-master-tag">主 Bot</span>' : ''}</div>
            <div class="bot-ov-card-role">${_botEsc(b.line_name || '全部工作线')} · ${_botEsc(b.role || '专项助手')}</div>
          </div>
        </div>
        <span class="bot-ov-status is-${tone}">${_botEsc(b.progress_text || b.status_label || '就绪')}</span>
      </div>
      <div class="bot-ov-card-task">${_botEsc(b.focus_title || b.role || '待命中，点击进入单线高优会话')}</div>
      <div class="bot-ov-card-foot">
        <span>P0 记忆 ${Number(b.private_count || (b.private_context || []).length)} 条 · ${_botEsc(syncLabel)}</span>
        <button type="button" class="bot-ov-edit-btn" data-cmd="botgroupeditmodal" data-key="${_botEsc(b.id)}">编辑样式</button>
      </div>
    </div>`;
  }).join('');

  const sharedHtml = sharedMems.length
    ? `<div class="bot-ov-shared-sec">
        <div class="bot-ov-sec-title">近期全组共享记忆 (${sharedMems.length})</div>
        <div class="bot-ov-shared-list">${sharedMems.slice(0, 8).map(sm => `<button type="button" class="bot-ov-shared-row" data-cmd="botselectmember" data-key="${_botEsc(sm.bot_id)}">
          ${_renderBotColorDot(sm.bot_color || (sm.bot_id === 'master' ? 'berry' : 'mist'))}
          <span class="bot-ov-shared-bot">${_botEsc(sm.bot_name)}</span>
          <span class="bot-ov-shared-txt">${_botEsc(sm.summary)}</span>
          <span class="bot-ov-shared-ts">${_botFmtClock(sm.created_at)}</span>
        </button>`).join('')}</div>
      </div>`
    : '';

  const mobileTopbarHtml = isNarrow
    ? `<header class="bot-v4-topbar">
        <div class="bot-v4-top-left">${mobileBtn}${crumbHtml}</div>
        <div class="bot-v4-top-right">${rightActionsHtml}</div>
      </header>`
    : '';

  return `<div class="bot-v4-main">
    ${mobileTopbarHtml}
    <div class="bot-v4-stream-scroll" data-scroll-scope="overview">
      <div class="bot-ov-stage">
        <div class="bot-ov-header">
          <div>
            <h3 class="bot-ov-title">Bot Group 成员与单线进度</h3>
            <p class="bot-ov-sub">每个 Bot 持有独立的 P0 高优先级会话，同时实时同步 P1 全组共享进度。</p>
          </div>
          <button type="button" class="bot-btn-ghost" data-cmd="botselectmember" data-key="master">返回主 Bot</button>
        </div>
        <div class="bot-ov-grid">${cardsHtml}</div>
        ${sharedHtml}
      </div>
    </div>
  </div>`;
}

function _renderBotCreateModalHtml() {
  const isEdit = Boolean(botState.editingBotId);
  const d = botState.createDraft || { name: '', shape: BOT_CLOSEUP_SHAPES[0].id, color: BOT_CLOSEUP_SHAPES[0].color, ctxMode: 'rw', line: '', role: '' };
  const lines = Array.isArray(botState.workspace?.lines) ? botState.workspace.lines : [];
  const lineOpts = [
    { value: '', label: '全部工作线（跨线可见）', shortLabel: '全部工作线', selected: !d.line },
    ...lines.map(l => ({
      value: l.id,
      label: l.name,
      shortLabel: l.name,
      selected: d.line === l.id,
    })),
  ];
  const linePickerHtml = typeof richPicker === 'function'
    ? richPicker({
      id: 'botCreateLinePicker',
      name: 'bot_create_line',
      title: '绑定工作线',
      ariaLabel: '绑定工作线',
      layout: 'compact',
      extraClass: 'bot-cm-line-picker',
      btnClass: 'bot-cm-line-btn',
      options: lineOpts,
    })
    : '';

  const editingMember = isEdit ? _getBotGroupMembers().find(b => b.id === botState.editingBotId) : null;
  const isEditingMaster = Boolean(editingMember?.is_master);
  const savedShape = editingMember?.shape;
  const legacyShape = [...BOT_DRAWN_SHAPES, ...BOT_CLAY_SHAPES, ...BOT_GROUP_SHAPES].find(s => s.id === savedShape);
  const closeupButtonsHtml = BOT_CLOSEUP_SHAPES.map(s => `<button type="button" class="bot-shape-btn${d.shape === s.id ? ' is-active' : ''}" data-cmd="botgroupshape" data-key="${s.id}" aria-label="${_botEsc(s.label)}" title="${_botEsc(s.label)}" aria-pressed="${d.shape === s.id}">${_renderBotMascot(s.id, s.color, 'bot-shape-svg')}</button>`).join('');
  const legacyGroupHtml = legacyShape
    ? `<div class="bot-cm-shape-group is-legacy" role="group" aria-label="原头像"><span class="bot-cm-shape-label" aria-hidden="true">原头像</span><div class="bot-cm-shape-options"><button type="button" class="bot-shape-btn${d.shape === legacyShape.id ? ' is-active' : ''}" data-cmd="botgroupshape" data-key="${legacyShape.id}" aria-label="${_botEsc(legacyShape.label)}" title="${_botEsc(legacyShape.label)}" aria-pressed="${d.shape === legacyShape.id}">${_renderBotMascot(legacyShape.id, d.color, 'bot-shape-svg')}</button></div></div>`
    : '';
  const shapesHtml = `<div class="bot-cm-shape-group is-closeup" role="group" aria-label="选择头像"><div class="bot-cm-shape-options">${closeupButtonsHtml}</div></div>${legacyGroupHtml}`;
  const activeHex = _botAvatarHex(d.color);
  const colorsHtml = BOT_SWATCHES.map(({ id, hex, label }) => {
    const isActive = d.color === id || activeHex === hex;
    return `<button type="button" class="bot-swatch${isActive ? ' is-active' : ''}" data-cmd="botgroupcolor" data-key="${id}" data-bot-mascot-color="${hex}" aria-label="${label}" title="${label}" aria-pressed="${isActive}"></button>`;
  }).join('');

  const canSubmit = Boolean(String(d.name || '').trim());

  return `<div class="bot-create-backdrop">
    <div class="bot-create-scrim" data-cmd="botgroupclosemodal" aria-hidden="true"></div>
    <div class="bot-create-modal" role="dialog" aria-modal="true" aria-label="${isEdit ? '编辑 Bot' : '新建 Bot'}">
      <div class="bot-cm-head">
        <h3 class="bot-cm-title">${isEdit ? '编辑 Bot' : '新建 Bot'}</h3>
        <button type="button" class="bot-cm-close" data-cmd="botgroupclosemodal" aria-label="关闭">×</button>
      </div>
      <div class="bot-cm-preview">${_renderBotMascot(d.shape, d.color, 'bot-cm-preview-svg', false)}</div>
      <input id="botCreateNameInput" class="bot-cm-name" type="text" maxlength="32" value="${_botEsc(d.name || '')}" placeholder="输入 Bot 名称" aria-label="Bot 名称">
      <div class="bot-cm-shapes" role="group" aria-label="选择 Bot 形象">${shapesHtml}</div>
      <div class="bot-cm-colors" role="group" aria-label="Bot 色卡">${colorsHtml}</div>
      <div class="bot-cm-ctx-box">
        <div class="bot-cm-ctx-row">
          <span class="bot-cm-ctx-lbl">绑定工作线</span>
          ${isEditingMaster
            ? '<span class="bot-cm-static-val">全部工作线（主 Bot 固定跨线可见）</span>'
            : `<div class="bot-cm-line-wrap">${linePickerHtml}</div>`}
        </div>
        ${isEdit && !isEditingMaster ? `
        <div class="bot-cm-ctx-row">
          <span class="bot-cm-ctx-lbl">共享上下文策略</span>
          <div class="bot-cm-pills">
            <button type="button" class="bot-cm-pill${d.ctxMode !== 'ro' ? ' is-active' : ''}" data-cmd="botgroupctxmode" data-key="rw">每轮自动回写</button>
            <button type="button" class="bot-cm-pill${d.ctxMode === 'ro' ? ' is-active' : ''}" data-cmd="botgroupctxmode" data-key="ro">仅只读共享</button>
          </div>
        </div>
        ` : ''}
        ${isEdit ? `
        <input id="botCreateRoleInput" class="bot-cm-role" type="text" maxlength="120" value="${_botEsc(d.role || '')}" placeholder="${isEditingMaster ? '主 Bot 职责 / 关注焦点（可选）' : '单线职责 / 关注焦点（可选，用于初始化 P0 私有上下文）'}" aria-label="单线职责">
        ` : ''}
      </div>
      <div class="bot-cm-foot">
        ${isEdit && !isEditingMaster ? `<button type="button" class="bot-btn-danger-ghost" data-cmd="botgroupdelete" data-key="${_botEsc(botState.editingBotId)}">删除此 Bot</button>` : '<span></span>'}
        <div class="bot-cm-foot-right">
          <button type="button" class="bot-cm-cancel" data-cmd="botgroupclosemodal">取消</button>
          <button type="button" class="bot-cm-submit" data-cmd="botgroupsave"${canSubmit ? '' : ' disabled'}>${isEdit ? '保存' : '创建'}</button>
        </div>
      </div>
    </div>
  </div>`;
}

function _botFormatInlineCode(text) {
  return _botEsc(text || '').replace(/`([^`]+)`/g, '<code class="bot-inline-code">$1</code>');
}

function _botHighlightTermLine(text) {
  const safe = _botEsc(text || '');
  return safe
    .replace(/^(\[\d{2}:\d{2}:\d{2}\])/g, '<span class="bot-term-ts">$1</span>')
    .replace(/\b(200 OK|201 Created|204 No Content|PASS|PASSED)\b/g, '<span class="bot-term-ok">$1</span>')
    .replace(/(✓)/g, '<span class="bot-term-ok">$1</span>');
}

function _renderBotChatMsgHtml(msg, idx, { activeBot, botAvHtml, keyPrefix, isHistory = false }) {
  const chatMsgKey = `${keyPrefix}:${_botEsc(msg.id || idx)}`;
  const histCls = isHistory ? ' is-history-msg' : '';
  if (msg.role === 'user') {
    return `<div class="bot-chat-msg is-user${histCls}" data-bot-key="${chatMsgKey}">${_renderBotMsgAttachmentsHtml(msg)}<div class="bot-user-bubble">${_botUserTextHtml(msg.content)}</div></div>`;
  }
  const cardsHtml = _renderBotMsgCardsHtml(msg);
  return `<div class="bot-chat-msg is-sec${histCls}" data-bot-key="${chatMsgKey}">
      <div class="bot-msg-head">${botAvHtml}<span class="bot-sec-name">${_botEsc(activeBot.name)}</span><span class="bot-msg-ts">${_botFmtClock(msg.created)}</span></div>
      <div class="bot-msg-body cf-prose reading">${_botMd(msg.content)}</div>
        ${renderBotReplyModel(msg)}
      ${cardsHtml}
    </div>`;
}

function _renderFreeChatRightHtml() {
  const isNarrow = _botIsNarrow();
  const activeBot = _getActiveBotMember();
  const isMaster = Boolean(activeBot.is_master);
  const subBots = _getBotGroupMembers().filter(b => !b.is_master);
  const mobileBtn = `<button type="button" class="bot-mob-rail-btn mobile-only" data-cmd="botmobrail" aria-label="展开事项列表">${_botListIcoSvg()}<span>事项</span></button>`;
  const activeTh = botState.memberThreads[activeBot.id] || ((botState.thread?._botMemberId || 'master') === activeBot.id ? botState.thread : null);
  const msgs = Array.isArray(activeTh?.messages) ? activeTh.messages : [];
  const sending = _isBotThinkingMatch({ botId: activeBot.id });

  const histRaw = botState.memberHistory[activeBot.id];
  const histMatched = histRaw && (!activeTh?.id || !histRaw.activeThreadId || histRaw.activeThreadId === activeTh.id) ? histRaw : null;
  const histSessions = Array.isArray(histMatched?.sessions)
    ? histMatched.sessions.filter(s => Array.isArray(s?.messages) && s.messages.length > 0)
    : [];
  const hasMoreHist = Boolean(histMatched?.hasMore);
  const loadingHist = Boolean(histMatched?.loading);
  const hasHistory = histSessions.length > 0 || hasMoreHist;

  const isGreetingOnly = !isMaster && msgs.length === 1 && msgs[0]?.role === 'assistant' && msgs[0]?.runtime === 'veeco-bot-group';
  const isFreshEmpty = hasHistory && !sending && (!msgs.length || isGreetingOnly);

  const pillColor = _resolveBotMascotHex(activeBot.shape, activeBot.color, isMaster);
  const editIco = (typeof ICONS !== 'undefined' && (ICONS.pencil || ICONS.compose)) || '';
  const workMotion = _resolveBotWorkMotionState(activeBot);
  _syncBotWorkMotionTicker(workMotion.modes);
  const isCloseupPill = BOT_CLOSEUP_SHAPES.some(s => s.id === (activeBot.shape || 'closeup-rabbit'));
  const mascotWrapHtml = `<span class="bot-tb-mascot-wrap${isCloseupPill ? ' is-closeup' : ''}" aria-hidden="true">${_renderBotMascot(activeBot.shape, activeBot.color, 'bot-tb-pill-svg', isMaster)}<span class="bot-tb-work-fx"><i></i><i></i></span></span>`;
  const crumbHtml = `<button type="button" class="bot-tb-pill" data-cmd="botgrouprename" data-key="${_botEsc(activeBot.id)}" data-bot-mascot-color="${pillColor}" data-bot-work-mode="${_botEsc(workMotion.mode)}" aria-label="编辑 Bot 名称与上下文：${_botEsc(activeBot.name)}">${mascotWrapHtml}<span class="bot-tb-pill-name">${_botEsc(activeBot.name)}</span><span class="bot-tb-rename-icon" aria-hidden="true">${editIco}</span></button>`;
  _applyBotDesktopTitlebar({ title: activeBot.name, customCrumbHtml: crumbHtml });

  const botAvHtml = _renderBotMascot(activeBot.shape, activeBot.color, 'bot-msg-mascot', isMaster);
  const bidEsc = _botEsc(activeBot.id);

  let historyTopHtml = '';
  if (hasHistory) {
    if (loadingHist) {
      historyTopHtml = `<div class="bot-history-top is-loading" data-bot-key="chat:${bidEsc}:hist-top"><span>正在加载更早会话…</span></div>`;
    } else if (hasMoreHist) {
      historyTopHtml = `<div class="bot-history-top" data-bot-key="chat:${bidEsc}:hist-top"><button type="button" class="bot-history-more-btn" data-cmd="botloadmorehistory" aria-label="加载更早的历史会话">↑ 加载更早会话</button></div>`;
    } else if (histSessions.length > 0) {
      historyTopHtml = `<div class="bot-history-top is-end" data-bot-key="chat:${bidEsc}:hist-top"><span>已显示全部历史会话</span></div>`;
    }
  }

  let historyHtml = '';
  if (histSessions.length > 0) {
    historyHtml = histSessions.map((sess, sIdx) => {
      const sidEsc = _botEsc(sess.thread_id || `s${sIdx}`);
      const firstTs = Number(sess.messages?.[0]?.created || sess.created || 0);
      const timeLbl = _botFmtSessionTime(firstTs);
      const showSessStart = !sess.partial_top && (sIdx > 0 || !hasMoreHist);
      const sDivHtml = showSessStart
        ? `<div class="bot-session-divider is-history" data-bot-key="chat:${bidEsc}:sdiv:${sidEsc}"><span>${_botEsc(timeLbl ? `历史会话 · ${timeLbl}` : '历史会话')}</span></div>`
        : '';
      const sMsgsHtml = sess.messages.map((msg, mIdx) => _renderBotChatMsgHtml(msg, mIdx, {
        activeBot,
        botAvHtml,
        keyPrefix: `chat:${bidEsc}:h:${sidEsc}`,
        isHistory: true,
      })).join('');
      return `${sDivHtml}${sMsgsHtml}`;
    }).join('');
  }

  let currentDividerHtml = '';
  if (histSessions.length > 0) {
    const curStartTs = Number(activeTh?.created || msgs[0]?.created || 0);
    const curTimeLbl = _botFmtSessionTime(curStartTs);
    const divLbl = isFreshEmpty
      ? '已开启新会话 · 上下文已重置 · 上滑查看历史'
      : (curTimeLbl ? `新会话 · ${curTimeLbl} · 上下文已重置` : '新会话 · 上下文已重置');
    currentDividerHtml = `<div class="bot-session-divider is-current" data-bot-key="chat:${bidEsc}:sdiv:current:${_botEsc(activeTh?.id || 'active')}"><span>${_botEsc(divLbl)}</span></div>`;
  }

  let welcomeHtml = '';
  if (isMaster && !msgs.length) {
    const crossBotHtml = subBots.length
      ? `<div class="bot-cross-card">${subBots.slice(0, 6).map(sb => {
          const tone = _botStatusTone(sb.status);
          return `<button type="button" class="bot-cross-row" data-cmd="botselectmember" data-key="${_botEsc(sb.id)}">
            ${_renderBotMascot(sb.shape, sb.color, 'bot-cross-svg', false)}
            <span class="bot-cross-main">
              <span class="bot-cross-name">${_botEsc(sb.name)}<span class="bot-cross-line">${_botEsc(sb.line_name || '全部工作线')}</span></span>
              <span class="bot-cross-task">${_botEsc(sb.focus_title || sb.role || '待命中')}</span>
            </span>
            <span class="bot-cross-stat is-${tone}">${_botEsc(sb.progress_text || sb.status_label || '就绪')}</span>
          </button>`;
        }).join('')}</div>`
      : '';
    welcomeHtml = `<div class="bot-chat-msg is-sec" data-bot-key="chat:${bidEsc}:welcome">
      <div class="bot-msg-head">${botAvHtml}<span class="bot-sec-name">${_botEsc(activeBot.name)}</span></div>
      <div class="bot-msg-body"><p>可以问我工作进度、待办事项，也可以交办新任务。</p></div>
      ${crossBotHtml}
    </div>`;
  }

  const msgsHtml = msgs.map((msg, idx) => _renderBotChatMsgHtml(msg, idx, {
    activeBot,
    botAvHtml,
    keyPrefix: `chat:${bidEsc}`,
    isHistory: false,
  })).join('');

  const thinkingHtml = sending
    ? _renderBotThinkingRowHtml({
        key: `chat:${activeBot.id}:thinking`,
        botName: activeBot.name,
        avHtml: _renderBotMascot(activeBot.shape, activeBot.color, 'bot-thinking-mascot', isMaster),
      })
    : '';

  const hasHistorySessions = histSessions.length > 0;
  const currentSectionHtml = hasHistorySessions
    ? `<div class="bot-session-current${isFreshEmpty ? ' is-fresh-empty' : ''}" data-bot-key="chat:${bidEsc}:current-wrap">${currentDividerHtml}${welcomeHtml}${msgsHtml}${thinkingHtml}</div>`
    : `${welcomeHtml}${msgsHtml}${thinkingHtml}`;

  const mobileTopbarHtml = isNarrow
    ? `<header class="bot-v4-topbar is-bot-chat-topbar">
        <div class="bot-v4-top-left" data-bot-mascot-color="${pillColor}">${crumbHtml}</div>
        <div class="bot-v4-top-right">${mobileBtn}</div>
      </header>`
    : '';

  return `<div class="bot-v4-main">
    ${mobileTopbarHtml}
    <div class="bot-v4-stream-scroll${hasHistorySessions ? ' has-bot-history' : ''}" data-chat-scroll="1" data-chat-scroll-key="bot:${bidEsc}" data-scroll-scope="bot:${bidEsc}">
      <div class="bot-v4-stream-inner">${historyTopHtml}${historyHtml}${currentSectionHtml}</div>
    </div>
    ${_renderPillComposerDockHtml({ mode: 'global', activeBot })}
  </div>`;
}

// ── Matter Action Bar Helpers (Refined 3-Tier Visual Hierarchy + Inline Ignore Note) ──

const _BOT_IGNORE_PRESETS = [
  '已在外部处理',
  '已转他人处理',
  '无需跟进',
];

function _botActIcoSvg(actionId) {
  const id = String(actionId || '').trim();
  if (id === 'send_feishu') {
    return '<svg class="bot-act-ico" viewBox="0 0 16 16" aria-hidden="true"><path d="M13.5 2.5L7.3 8.7"/><path d="M13.5 2.5L9.6 13.5L7.3 8.7L2.5 6.4L13.5 2.5Z"/></svg>';
  }
  if (id === 'assign_research') {
    return '<svg class="bot-act-ico" viewBox="0 0 16 16" aria-hidden="true"><path d="M3 4.5h10M3 8h6.5M3 11.5h4.5"/><path d="M11 9.5l2.5 2.5L11 14.5"/><path d="M13.5 12H9.5"/></svg>';
  }
  if (id === 'confirm_task' || id === 'accept') {
    return '<svg class="bot-act-ico" viewBox="0 0 16 16" aria-hidden="true"><path d="M3.2 8.4l3.1 3.1L12.8 5"/></svg>';
  }
  if (id === 'snooze') {
    return '<svg class="bot-act-ico" viewBox="0 0 16 16" aria-hidden="true"><circle cx="8" cy="8" r="5.5"/><path d="M8 5.2V8l2 1.3"/></svg>';
  }
  if (id === 'ignore' || id === 'dismiss' || id === 'mark_read') {
    return '<svg class="bot-act-ico" viewBox="0 0 16 16" aria-hidden="true"><circle cx="8" cy="8" r="5.5"/><path d="M4.3 4.3l7.4 7.4"/></svg>';
  }
  if (id === 'ignore_note') {
    return '<svg class="bot-act-ico" viewBox="0 0 16 16" aria-hidden="true"><path d="M3 11.2V13h1.8l5.8-5.8-1.8-1.8L3 11.2Z"/><path d="M10.1 4.1l1.8 1.8.9-.9a1 1 0 0 0 0-1.4l-.4-.4a1 1 0 0 0-1.4 0l-.9.9Z"/><path d="M8.5 13H13.2"/></svg>';
  }
  if (id === 'mute_similar') {
    return '<svg class="bot-act-ico" viewBox="0 0 16 16" aria-hidden="true"><path d="M6.2 12.8a1.9 1.9 0 0 0 3.6 0"/><path d="M3.2 3.2l9.6 9.6"/><path d="M5.2 5.4A3.8 3.8 0 0 0 4.2 8v2.2L3 11.5h7.8"/><path d="M6.7 3.7A3.8 3.8 0 0 1 11.8 7.5V9"/></svg>';
  }
  if (id === 'restore_matter' || id === 'reopen_verify' || id === 'rescue' || id === 'retry_task' || id === 'reject_rework') {
    return '<svg class="bot-act-ico" viewBox="0 0 16 16" aria-hidden="true"><path d="M3.5 6.5A5 5 0 1 1 4.2 11"/><path d="M3.5 3.3v3.2h3.2"/></svg>';
  }
  return '';
}

function _botNormalizeActionLabel(a) {
  const id = String(a?.id || '').trim();
  const raw = String(a?.label || '').trim();
  if (id === 'send_feishu' && (raw === '1 键发送回复' || raw === '1键发送回复' || raw === '一键发送回复')) return '发送回复';
  if (id === 'confirm_task' && (raw === '1 键确认启动排查' || raw === '1键确认启动排查' || raw === '一键确认启动排查')) return '确认启动排查';
  if (id === 'rescue' && raw.startsWith('捞回待处理')) return '捞回待处理';
  if (id === 'snooze' && raw === '暂时挂起') return '挂起';
  return raw || id;
}

function _botActionTooltip(a) {
  const id = String(a?.id || '').trim();
  if (id === 'send_feishu') return '发送已拟定的飞书回复草稿';
  if (id === 'assign_research') return '转为待确认任务，交给 Agent 继续跟进';
  if (id === 'snooze') return '暂时挂起，移入信息摘要稍后查看';
  if (id === 'ignore') return '直接忽略并归档（不再提醒）';
  if (id === 'mute_similar') return '静默此类通知并沉淀过滤规则';
  if (id === 'restore_matter') return '恢复到待处理列表中重新跟进';
  if (id === 'reopen_verify') return '重新移回待验收列表';
  return '';
}

function _renderBotDismissBannerHtml(mat) {
  if (!mat || mat.bucket !== 'archived') return '';
  const isIgnored = mat.verify_source === 'ignored';
  const note = String(mat.dismiss_note || '').trim();
  if (!isIgnored && !note) return '';
  return `<div class="bot-dismiss-banner" data-bot-key="dismiss-banner:${_botEsc(mat.id)}">
    <span class="bot-dismiss-banner-ico" aria-hidden="true">${_botActIcoSvg('ignore')}</span>
    <span class="bot-dismiss-banner-text">${note ? `已忽略 · 备注：${_botEsc(note)}` : '已忽略此事项，不再提醒'}</span>
  </div>`;
}

function _renderBotMatterActionBarHtml(mat, rawActs, opts = {}) {
  if (!mat) return '';
  const isArchivedMat = mat.bucket === 'archived';
  const isIgnoredMat = isArchivedMat && mat.verify_source === 'ignored';
  const defaultTaskId = String(opts.taskId || '').trim();
  const extraCls = String(opts.extraClass || '').trim();
  const sourceActs = Array.isArray(rawActs) ? rawActs.filter(Boolean) : [];

  let acts = [];
  if (isArchivedMat) {
    if (isIgnoredMat) {
      acts = [{ id: 'restore_matter', label: '恢复待处理', style: 'secondary' }];
    } else {
      acts = [
        { id: 'reopen_verify', label: '移回待验收', style: 'secondary', task_id: defaultTaskId },
        ...sourceActs.filter(a => !['accept', 'archive', 'mark_read', 'reopen_verify', 'ignore', 'dismiss', 'restore_matter'].includes(a.id)),
      ];
    }
  } else {
    acts = sourceActs.map(a => ({ ...a }));
    const hasTriageAction = acts.some(a => ['send_feishu', 'assign_research', 'snooze', 'confirm_task', 'rescue', 'mark_read'].includes(a.id));
    if (hasTriageAction && !acts.some(a => a.id === 'ignore' || a.id === 'dismiss')) {
      acts.push({ id: 'ignore', label: '忽略', style: 'ghost', supports_note: true });
    }
  }

  const dismissBannerHtml = opts.includeDismissBanner === false ? '' : _renderBotDismissBannerHtml(mat);
  if (!acts.length) return dismissBannerHtml;

  const utilityIds = new Set(['snooze', 'ignore', 'dismiss', 'mute_similar', 'mark_read']);
  const mainActs = [];
  const utilActs = [];
  for (const a of acts) {
    if (utilityIds.has(a.id) || a.style === 'ghost') {
      utilActs.push(a);
    } else {
      mainActs.push(a);
    }
  }

  const renderBtn = (a, tier) => {
    const label = _botNormalizeActionLabel(a);
    const ico = _botActIcoSvg(a.id);
    const tip = _botActionTooltip(a);
    const tierCls = tier === 'primary' ? 'is-primary' : (tier === 'secondary' ? 'is-secondary' : 'is-ghost');
    return `<button type="button" class="bot-act-btn ${tierCls}" data-cmd="botmatteract" data-matter="${_botEsc(mat.id)}" data-action="${_botEsc(a.id)}" data-rev="${mat.revision}" data-cand="${_botEsc(a.candidate_id || '')}" data-task="${_botEsc(a.task_id || defaultTaskId)}" data-ver="${_botEsc(a.version || '')}" data-draft="${_botEsc(a.draft_body || '')}"${tip ? ` title="${_botEsc(tip)}"` : ''}>${ico}<span>${_botEsc(label)}</span></button>`;
  };

  const mainHtml = mainActs.map(a => renderBtn(a, a.style === 'primary' ? 'primary' : 'secondary')).join('');
  const noteOpen = !isArchivedMat && botState.ignoreNoteMatterId === mat.id;
  const utilParts = [];
  for (const a of utilActs) {
    utilParts.push(renderBtn(a, 'ghost'));
    if (!isArchivedMat && (a.id === 'ignore' || a.id === 'dismiss')) {
      utilParts.push(
        `<button type="button" class="bot-act-btn is-ghost${noteOpen ? ' is-open' : ''}" data-cmd="botignorenoteopen" data-matter="${_botEsc(mat.id)}" data-rev="${mat.revision}" aria-expanded="${noteOpen ? 'true' : 'false'}" title="忽略并备注（如：已在外部处理 / 已转他人处理）">${_botActIcoSvg('ignore_note')}<span>备注忽略</span></button>`
      );
    }
  }
  const sepHtml = (mainHtml && utilParts.length) ? '<span class="bot-act-sep" aria-hidden="true"></span>' : '';

  const noteBarHtml = noteOpen
    ? `<div class="bot-ignore-note-bar" data-bot-key="ignore-note-bar:${_botEsc(mat.id)}">
        <div class="bot-ignore-presets" role="group" aria-label="快捷备注">
          <span class="bot-ignore-presets-lbl">快速备注</span>
          ${_BOT_IGNORE_PRESETS.map(p => {
            const active = botState.ignoreNotePreset === p;
            return `<button type="button" class="bot-ignore-chip${active ? ' is-active' : ''}" data-cmd="botignorepreset" data-matter="${_botEsc(mat.id)}" data-preset="${_botEsc(p)}">${_botEsc(p)}</button>`;
          }).join('')}
        </div>
        <div class="bot-ignore-input-wrap">
          <input type="text" id="botIgnoreNoteInput" class="bot-ignore-input" value="${_botEsc(botState.ignoreNoteText || '')}" placeholder="补充备注（可选，如：已私聊处理 / 已交小王跟进）…" maxlength="300" autocomplete="off" data-matter="${_botEsc(mat.id)}" data-rev="${mat.revision}">
          <div class="bot-ignore-input-acts">
            <button type="button" class="bot-act-btn is-ghost is-compact" data-cmd="botignorenotecancel">取消</button>
            <button type="button" class="bot-act-btn is-primary is-compact" data-cmd="botignorenotesubmit" data-matter="${_botEsc(mat.id)}" data-rev="${mat.revision}">确认忽略</button>
          </div>
        </div>
      </div>`
    : '';

  return `${dismissBannerHtml}<div class="bot-action-row${extraCls ? ` ${extraCls}` : ''}" data-bot-key="act-row:${_botEsc(mat.id)}">${mainHtml}${sepHtml}${utilParts.join('')}</div>${noteBarHtml}`;
}

// ── Right View A: Matter Conversation ────────────────────────────────────────

function _renderMatterChatRightHtml() {
  const isNarrow = _botIsNarrow();
  const det = botState.activeDetail;
  const mat = det?.matter || null;
  const mobileBtn = `<button type="button" class="bot-mob-rail-btn mobile-only" data-cmd="botmobrail" aria-label="展开事项列表">${_botListIcoSvg()}<span>事项</span></button>`;

  if (!mat) {
    return _renderFreeChatRightHtml();
  }

  // If this is a single-task matter linked to a real Agent Core task, render the unified embedded Agent Core view directly inside Bot!
  if (det?.task_live?.task_id && !(det?.graph?.is_multi_task)) {
    return _renderSingleTaskLiveViewHtml();
  }

  const isArchivedMat = mat.bucket === 'archived';
  const isDanger = !isArchivedMat && (mat.sub_bucket === 'urgent' || mat.sub_bucket === 'blocked');
  const metaParts = [
    mat.line_name && mat.line_name !== '全局' ? mat.line_name : '',
    mat.line_short_path || '',
    mat.source_count > 1 ? `${mat.source_count} 条归并` : '',
    _botFmtClock(mat.updated_at),
  ].filter(Boolean).join(' · ');

  const matVerifyTagHtml = isArchivedMat
    ? `<span class="bot-verify-tag is-${_botVerifyTagClass(mat.verify_source)}">${_botEsc(mat.verify_label || '已完成')}</span>`
    : (mat.sub_bucket === 'recent_done'
      ? '<span class="bot-verify-tag is-implicit">默许通过</span>'
      : '');
  const backBtnHtml = _renderBotBackToChatBtnHtml();
  const crumbHtml = `${backBtnHtml}<span class="bot-crumb-sep" aria-hidden="true"></span><span class="bot-top-dot${isDanger ? ' is-danger' : ''}" aria-hidden="true"></span><h2 class="bot-v4-top-title">${_botEsc(mat.title)}</h2>${matVerifyTagHtml}${metaParts ? `<span class="bot-v4-top-meta">${_botEsc(metaParts)}</span>` : ''}`;
  _applyBotDesktopTitlebar({ title: mat.title, customCrumbHtml: crumbHtml });

  // Evidence collapsible drawer (single-line)
  const evList = Array.isArray(mat.evidence) ? mat.evidence : [];
  const evOpen = Boolean(botState.evidenceOpen[mat.id]);
  const evHtml = evList.length
    ? `<div class="bot-evidence-box${evOpen ? ' is-open' : ''}">
        <button type="button" class="bot-evidence-toggle" data-cmd="bottoggleevidence" data-key="${_botEsc(mat.id)}" aria-expanded="${evOpen ? 'true' : 'false'}" title="${evOpen ? '收起依据与上下文' : '展开依据与上下文'}">
          <span class="bot-ev-left">
            <span class="bot-ev-ico-wrap" aria-hidden="true">${_botDocIcoSvg()}</span>
            <span class="bot-ev-title">${_botEsc(evList[0].label || '依据与上下文')}${evList.length > 1 ? ` · 共 ${evList.length} 条依据` : ''}</span>
          </span>
          <span class="bot-ev-hint${evOpen ? ' is-open' : ''}" aria-hidden="true">${_botChevronDownSvg('bot-chev-ico is-sm')}</span>
        </button>
        ${evOpen ? `<div class="bot-evidence-list">${evList.map(ev => `<div class="bot-ev-row"><div class="bot-ev-lbl">${_botEsc(ev.label || '')}</div><div class="bot-ev-det">${_botEsc(ev.detail || '')}</div></div>`).join('')}</div>` : ''}
      </div>`
    : '';

  // Action buttons (refined 3-tier hierarchy + inline ignore-with-note bar)
  const rawActs = Array.isArray(mat.actions) ? mat.actions : [];
  const actsHtml = _renderBotMatterActionBarHtml(mat, rawActs);

  // Thread messages
  const msgs = Array.isArray(det?.thread?.messages) ? det.thread.messages : [];
  const members = _getBotGroupMembers();
  const masterBot = members.find(member => member.is_master) || members[0];
  const masterDisplayName = masterBot?.name || 'Veeco Bot';
  const masterAvHtml = _renderBotMascot(masterBot?.shape, masterBot?.color, 'bot-msg-mascot', Boolean(masterBot?.is_master ?? true));
  let streamHtml = '';
  if (!msgs.length) {
    streamHtml = `<div class="bot-chat-msg is-sec" data-bot-key="msg:${_botEsc(mat.id)}:brief">
      <div class="bot-msg-head">${masterAvHtml}<span class="bot-sec-name">${_botEsc(masterDisplayName)}</span><span class="bot-msg-ts">${_botFmtClock(mat.updated_at)}</span></div>
      <div class="bot-msg-body cf-prose reading">${_botMd(mat.digest_md || mat.title)}</div>
      ${evHtml}
      ${actsHtml}
    </div>`;
  } else {
    streamHtml = msgs.map((msg, idx) => {
      const msgKey = `msg:${_botEsc(mat.id)}:${_botEsc(msg.id || idx)}`;
      const isUser = msg.role === 'user';
      if (isUser) {
        return `<div class="bot-chat-msg is-user" data-bot-key="${msgKey}">${_renderBotMsgAttachmentsHtml(msg)}<div class="bot-user-bubble">${_botUserTextHtml(msg.content)}</div></div>`;
      }
      const isBriefingCard = idx === 0;
      const isSecBriefing = isBriefingCard && Array.isArray(msg.cards) && msg.cards.some(c => c && c.kind === 'secretary_briefing');
      const bodyText = (isSecBriefing && mat.digest_md) ? mat.digest_md : msg.content;
      const cardsHtml = _renderBotMsgCardsHtml(msg);
      return `<div class="bot-chat-msg is-sec" data-bot-key="${msgKey}">
        <div class="bot-msg-head">${masterAvHtml}<span class="bot-sec-name">${_botEsc(masterDisplayName)}</span><span class="bot-msg-ts">${_botFmtClock(msg.created)}</span></div>
        <div class="bot-msg-body cf-prose reading">${_botMd(bodyText)}</div>
        ${cardsHtml}
        ${isBriefingCard ? evHtml + actsHtml : ''}
      </div>`;
    }).join('');
  }

  const sending = _isBotThinkingMatch({ matterId: mat.id });
  const thinkingHtml = sending
    ? _renderBotThinkingRowHtml({
        key: `msg:${mat.id}:thinking`,
        botName: masterDisplayName,
        avHtml: _renderBotMascot(masterBot?.shape, masterBot?.color, 'bot-thinking-mascot', Boolean(masterBot?.is_master ?? true)),
      })
    : '';

  const mobileTopbarHtml = isNarrow
    ? `<header class="bot-v4-topbar">
        <div class="bot-v4-top-left">${mobileBtn}${crumbHtml}</div>
      </header>`
    : '';

  return `<div class="bot-v4-main">
    ${mobileTopbarHtml}
    <div class="bot-v4-stream-scroll" data-chat-scroll="1" data-chat-scroll-key="matter:${_botEsc(mat.id)}" data-scroll-scope="matter:${_botEsc(mat.id)}">
      <div class="bot-v4-stream-inner">${streamHtml}${thinkingHtml}</div>
    </div>
    ${_renderPillComposerDockHtml({ mode: 'matter', matter: mat })}
  </div>`;
}

// ── Right View B0: Embedded Agent Core Unified Task View (Single Task) ───────

function _renderBotEmbeddedCoreShellHtml({
  taskId,
  matter = null,
  taskLive = null,
  isCandidate = false,
}) {
  const isNarrow = _botIsNarrow();
  const backBtnHtml = _renderBotBackToChatBtnHtml();
  const mobileBtn = `<button type="button" class="bot-mob-rail-btn mobile-only" data-cmd="botmobrail" aria-label="展开事项列表">${_botListIcoSvg()}<span>事项</span></button>`;
  const skin = typeof currentBubbleSkin === 'function' ? currentBubbleSkin() : 'auto';
  const allTasks = (typeof data !== 'undefined' && Array.isArray(data?.tasks)) ? data.tasks : [];
  const allCands = (typeof data !== 'undefined' && Array.isArray(data?.candidates)) ? data.candidates : [];

  if (isCandidate) {
    const cand = allCands.find(x => x && x.id === taskId);
    if (!cand) {
      const promoted = allTasks.find(x => x && x.id === taskId);
      if (promoted) {
        botState.selectedTaskKind = 'task';
        return _renderBotEmbeddedCoreShellHtml({ taskId: promoted.id, matter, taskLive, isCandidate: false });
      }
      const crumbHtml = `${backBtnHtml}<span class="bot-crumb-sep" aria-hidden="true"></span><h2 class="bot-v4-top-title">任务草案</h2>`;
      _applyBotDesktopTitlebar({ title: '任务草案', customCrumbHtml: crumbHtml });
      return `<div class="bot-v4-main is-embedded-core">
        ${isNarrow ? `<header class="bot-v4-topbar"><div class="bot-v4-top-left">${backBtnHtml}</div><div class="bot-v4-top-right">${mobileBtn}</div></header>` : ''}
        <div class="bot-v4-stream-scroll" data-scroll-scope="cand-empty:${_botEsc(taskId || '')}"><div class="bot-v4-stream-inner">${typeof empty === 'function' ? empty('该任务草案已更新或确认', '可返回 Bot 对话查看最新进度。') : '<p class="hint">该任务草案已更新或确认</p>'}</div></div>
      </div>`;
    }
    const lineLbl = _botLineNameById(cand.line);
    const crumbHtml = `${backBtnHtml}<span class="bot-crumb-sep" aria-hidden="true"></span><h2 class="bot-v4-top-title">${_botEsc(cand.title || '任务草案')}</h2>${lineLbl ? `<span class="bot-v4-top-meta">${_botEsc(lineLbl)} · 待确认</span>` : ''}`;
    _applyBotDesktopTitlebar({ title: cand.title || '任务草案', customCrumbHtml: crumbHtml });
    const atts = typeof renderOfficeAttachments === 'function' ? renderOfficeAttachments(cand.attachments) : '';
    const cardHtml = typeof focusCard === 'function' ? focusCard(cand) : '';
    return `<div class="bot-v4-main is-embedded-core skin-${_botEsc(skin)}">
      ${isNarrow ? `<header class="bot-v4-topbar"><div class="bot-v4-top-left">${backBtnHtml}<h2 class="bot-v4-top-title">${_botEsc(cand.title || '任务草案')}</h2></div><div class="bot-v4-top-right">${mobileBtn}</div></header>` : ''}
      <div class="session-workspace is-bot-embedded">
        <div class="session-scroll" id="sessionScroll" data-task-id="cand:${_botEsc(cand.id)}">
          <div class="session-stream is-bot-embedded">
            ${atts ? `<div class="session-att-card"><strong>附带图片材料</strong>${atts}</div>` : ''}
            ${cardHtml}
          </div>
        </div>
      </div>
    </div>`;
  }

  let live = allTasks.find(x => x && x.id === taskId) || null;
  const rawDetail = (typeof sessionTaskDetail !== 'undefined' && sessionTaskDetail?.id === taskId) ? sessionTaskDetail : null;
  if (!live && rawDetail) live = rawDetail;
  if (!live && taskLive) {
    live = {
      id: taskId,
      title: matter?.title || taskLive.title || taskId,
      body: taskLive.user_prompt || '',
      line: matter?.line || '',
      flow: taskLive.flow || 'brief',
      status: taskLive.status || 'running',
      reason: '',
      agent: taskLive.raw_agent || 'auto',
      revision: 0,
      created: taskLive.updated_at || matter?.updated_at || 0,
      updated: taskLive.updated_at || matter?.updated_at || 0,
      todolist: taskLive.todolist || undefined,
    };
  }
  if (!live) {
    if (typeof fetchSessionTaskDetail === 'function') fetchSessionTaskDetail(taskId);
    const crumbHtml = `${backBtnHtml}<span class="bot-crumb-sep" aria-hidden="true"></span><h2 class="bot-v4-top-title">${_botEsc(matter?.title || '任务详情')}</h2>`;
    _applyBotDesktopTitlebar({ title: matter?.title || '任务详情', customCrumbHtml: crumbHtml });
    return `<div class="bot-v4-main is-embedded-core">
      ${isNarrow ? `<header class="bot-v4-topbar"><div class="bot-v4-top-left">${backBtnHtml}</div><div class="bot-v4-top-right">${mobileBtn}</div></header>` : ''}
      <div class="bot-v4-stream-scroll" data-scroll-scope="task-loading:${_botEsc(taskId || '')}"><div class="bot-v4-stream-inner"><p class="hint">正在加载 Agent Core 任务上下文…</p></div></div>
    </div>`;
  }

  if (typeof isTaskDetailStale === 'function' ? isTaskDetailStale(rawDetail, live) : (!rawDetail || rawDetail.revision !== live.revision)) {
    if (typeof fetchSessionTaskDetail === 'function') fetchSessionTaskDetail(live.id);
  }
  if (typeof renderTaskCoreConversation !== 'function') {
    return _renderMatterChatRightHtml();
  }

  const mat = matter;
  const tl = taskLive || {};
  const isBlk = live.status === 'blocked';
  const isDone = live.status === 'done';
  const isWaiting = live.status === 'waiting';
  const isRunning = ['running', 'queued', 'publishing', 'remote'].includes(live.status);
  const isArchived = Boolean(mat && mat.bucket === 'archived');
  const glyph = _botStatusGlyphHtml(isBlk ? 'blocked' : (isDone ? 'done' : (isRunning ? 'running' : 'waiting')));
  const statusLbl = (isWaiting && live.reason === 'agent_question')
    ? '等你回答'
    : (isWaiting && live.reason === 'plan_confirm')
      ? '方案待确认'
      : _botStatusLabel(isBlk ? 'blocked' : (isDone ? 'done' : (isRunning ? 'running' : 'waiting')));
  const itemLine = String(live.line || mat?.line || '').trim();
  const lineLabel = _botLineNameById(itemLine) || (mat?.line_name && mat.line_name !== '全局' ? mat.line_name : '');
  const allLines = (typeof data !== 'undefined' && Array.isArray(data?.lines)) ? data.lines : [];
  const projShort = String(mat?.line_short_path || '').trim();
  const projLabel = [lineLabel, projShort].filter(Boolean).join(' · ');

  const upgradeBtnHtml = (mat && tl.can_upgrade_verify)
    ? `<button type="button" class="bot-btn-ghost" data-cmd="botmatteract" data-matter="${_botEsc(mat.id)}" data-action="upgrade_l2_verify" data-rev="${mat.revision}" data-task="${_botEsc(taskId)}" title="在当前执行完成后自动追加一步异构独立验收">+ 独立验收</button>`
    : '';
  const retryBtnHtml = (mat && isBlk)
    ? `<button type="button" class="bot-btn-primary" data-cmd="botmatteract" data-matter="${_botEsc(mat.id)}" data-action="retry_task" data-rev="${mat.revision}" data-task="${_botEsc(taskId)}">重试执行</button>`
    : '';
  const topActionsHtml = `${retryBtnHtml}${upgradeBtnHtml}`;

  const verifyBadgeHtml = isArchived
    ? `<span class="bot-verify-tag is-${_botVerifyTagClass(mat.verify_source)}">${_botEsc(mat.verify_label || '已完成')}</span>`
    : (mat?.sub_bucket === 'recent_done'
      ? '<span class="bot-verify-tag is-implicit">默许通过</span>'
      : '');
  const titleText = String(live.current_title || live.title || mat?.title || taskId);
  const topMetaBits = [
    tl.runner || '',
    tl.elapsed_text || '',
    lineLabel,
  ].filter(Boolean).join(' · ');
  const crumbHtml = isNarrow
    ? `${backBtnHtml}<span class="bot-v4-top-node${isBlk ? ' is-danger' : ''}">${glyph}<span>${_botEsc(titleText)}</span></span>${verifyBadgeHtml}`
    : `${backBtnHtml}<span class="bot-crumb-sep" aria-hidden="true"></span><span class="bot-v4-top-node${isBlk ? ' is-danger' : ''}">${glyph}<span>${_botEsc(titleText)}</span></span>${verifyBadgeHtml}${topMetaBits ? `<span class="bot-v4-top-meta" title="${_botEsc(mat?.line_root_path || topMetaBits)}">${_botEsc(topMetaBits)}</span>` : ''}`;
  _applyBotDesktopTitlebar({ title: titleText, customCrumbHtml: crumbHtml, actions: topActionsHtml });

  const diff = tl.diff_summary || { files: 0, additions: 0, deletions: 0 };
  const diffHtml = diff.files > 0
    ? `<span class="bot-diff-inline"><span class="bot-diff-sep" aria-hidden="true">·</span><span class="bot-diff-files">已改 ${diff.files} 文件</span><span class="bot-diff-nums"><span class="bot-diff-add">+${diff.additions}</span><span class="bot-diff-del">-${diff.deletions}</span></span></span>`
    : '';
  const lineSwitchHtml = (lineLabel && allLines.length > 1)
    ? `<button type="button" class="bot-core-proj-chip" data-cmd="botreassignlinepicker" data-key="${_botEsc(taskId)}" data-line="${_botEsc(itemLine)}" title="所属项目：${_botEsc(projLabel || lineLabel)} · 点击切换项目" aria-haspopup="listbox" aria-expanded="false">${_botFolderIcoSvg('bot-single-proj-ico')}<span>${_botEsc(lineLabel)}</span>${_botChevronDownSvg('bot-core-proj-caret')}</button>`
    : (lineLabel ? `<span class="bot-single-proj-tag" title="${_botEsc(mat?.line_root_path || projLabel)}">${_botFolderIcoSvg('bot-single-proj-ico')}<span>${_botEsc(lineLabel)}</span></span>` : '');

  const turnsCnt = Math.max(Number(live.turns_count || 1), Array.isArray(rawDetail?.turns) ? rawDetail.turns.filter(x => x.role === 'user').length : 1);
  let liveForRender = live;
  if (tl?.todolist && (!live.todolist || Number(tl.todolist.version || 0) > Number(live.todolist.version || 0) || (Number(tl.todolist.version || 0) === Number(live.todolist.version || 0) && Number(tl.todolist.updated_at || 0) > Number(live.todolist.updated_at || 0)))) {
    liveForRender = { ...live, todolist: tl.todolist };
  }
  const mergedForTodo = typeof mergeTaskWithDetail === 'function' ? mergeTaskWithDetail(rawDetail, liveForRender) : (rawDetail ? { ...rawDetail, ...liveForRender } : liveForRender);
  const resolvedTodo = typeof resolveTaskTodolist === 'function' ? resolveTaskTodolist(mergedForTodo, rawDetail) : null;
  const todoPillTitle = resolvedTodo
    ? `当前进度 ${resolvedTodo.doneCount}/${resolvedTodo.total}${resolvedTodo.activeItem?.title ? ` · ${resolvedTodo.activeItem.title}` : ''}（点击定位拆解清单）`
    : '';
  const todoPillHtml = (!isDone && resolvedTodo)
    ? `<button type="button" class="bot-core-todo-pill" data-cmd="botscrolltotodo" data-key="${_botEsc(taskId)}" title="${_botEsc(todoPillTitle)}" aria-label="${_botEsc(`任务进度 ${resolvedTodo.doneCount}/${resolvedTodo.total} 步，点击定位拆解清单`)}">${resolvedTodo.doneCount}/${resolvedTodo.total} 步</button>`
    : '';
  const leadBannerHtml = `<div class="bot-core-sched-strip" data-bot-key="core-sched:${_botEsc(taskId)}">
    <div class="bot-core-sched-left">
      <span class="bot-node-status-pill is-${_botEsc(isBlk ? 'blocked' : (isDone ? 'done' : (isRunning ? 'running' : 'waiting')))}">${glyph}<span>${_botEsc(statusLbl)}</span></span>
      ${turnsCnt > 1 ? `<span class="bot-core-round-pill">第 ${turnsCnt} 轮</span>` : ''}
      ${todoPillHtml}
      ${diffHtml}
    </div>
    <div class="bot-core-sched-right">
      ${lineSwitchHtml}
    </div>
  </div>`;

  let tailActionsHtml = '';
  if (mat && (isDone || isBlk)) {
    const rawSingleActs = Array.isArray(mat.actions) ? mat.actions.filter(a => a && a.id !== 'open_task') : [];
    tailActionsHtml = _renderBotMatterActionBarHtml(mat, rawSingleActs, { taskId, extraClass: 'bot-single-acts' });
  }

  const rendered = renderTaskCoreConversation(liveForRender, rawDetail, {
    embeddedInBot: true,
    leadBannerHtml,
    tailActionsHtml,
  });
  if (typeof editingTask !== 'undefined') editingTask = rendered.t;

  const mobileTopbarHtml = isNarrow
    ? `<header class="bot-v4-topbar">
        <div class="bot-v4-top-left">${crumbHtml}</div>
        <div class="bot-v4-top-right">${topActionsHtml}${mobileBtn}</div>
      </header>`
    : '';

  return `<div class="bot-v4-main is-embedded-core skin-${_botEsc(skin)}">
    ${mobileTopbarHtml}
    <div class="session-workspace is-bot-embedded">
      <div class="session-scroll" id="sessionScroll" data-task-id="${_botEsc(rendered.t.id)}" data-task-status="${_botEsc(rendered.t.status)}" data-task-reason="${_botEsc(rendered.t.reason || '')}" data-tab="${rendered.hasDelivery ? 'result' : 'process'}">${rendered.streamBody}</div>
      ${typeof renderTurnDotRail === 'function' ? renderTurnDotRail(rendered.sessionTurnItems, 'sessionScroll') : ''}
      <footer class="session-composer is-bot-embedded${rendered.qaDockHtml ? ' has-qa-dock' : ''}">${rendered.qaDockHtml}${rendered.composerHtml}</footer>
    </div>
  </div>`;
}

function _renderEmbeddedTaskCoreViewHtml() {
  const tid = String(botState.selectedTaskId || '').trim();
  if (!tid) return _renderFreeChatRightHtml();
  return _renderBotEmbeddedCoreShellHtml({
    taskId: tid,
    matter: botState.activeDetail?.matter || null,
    taskLive: botState.activeDetail?.task_live || null,
    isCandidate: botState.selectedTaskKind === 'candidate',
  });
}

function _renderSingleTaskLiveViewHtml() {
  const det = botState.activeDetail;
  const mat = det?.matter;
  const tl = det?.task_live;
  if (!mat || !tl) return _renderMatterChatRightHtml();
  const tid = String(tl.task_id || '').trim();
  if (tid && typeof renderTaskCoreConversation === 'function') {
    return _renderBotEmbeddedCoreShellHtml({
      taskId: tid,
      matter: mat,
      taskLive: tl,
      isCandidate: false,
    });
  }
  return _renderMatterChatRightHtml();
}

// ── Right View B: Tracking Multi-Task DAG + Embedded Node Agent Core ─────────

function _renderTrackingRightHtml() {
  const isNarrow = _botIsNarrow();
  const det = botState.activeDetail;
  const mat = det?.matter;
  const graph = det?.graph;
  const backBtnHtml = _renderBotBackToChatBtnHtml();
  const mobileBtn = `<button type="button" class="bot-mob-rail-btn mobile-only" data-cmd="botmobrail" aria-label="展开事项列表">${_botListIcoSvg()}<span>事项</span></button>`;

  if (!mat) return _renderMatterChatRightHtml();

  const isMulti = Boolean(graph && graph.is_multi_task && Array.isArray(graph.nodes) && graph.nodes.length >= 2);
  if (!isMulti) {
    if (det?.task_live?.task_id) {
      return _renderSingleTaskLiveViewHtml();
    }
    return _renderMatterChatRightHtml();
  }

  const nodes = graph.nodes || [];
  const focusId = botState.selectedNodeId || graph.default_focus_node_id || nodes[0].id;
  const focusNode = nodes.find(n => n.id === focusId) || nodes[0];
  const graphMode = typeof getBotGraphMode === 'function' ? getBotGraphMode(mat.id, isNarrow) : 'compact';
  const isPano = graphMode === 'panoramic';

  const isBlk = focusNode.status === 'blocked' || focusNode.status === 'failed';
  const isPaused = focusNode.status === 'paused';
  const glyph = _botStatusGlyphHtml(isBlk ? 'blocked' : focusNode.status);

  const stats = graph.stats || {};
  const elapsedLabel = focusNode.elapsed_text || '';
  const topSubMeta = isPano
    ? `全景拓扑 · ${stats.total || nodes.length} 节点 (${stats.done || 0} 完成 · ${stats.running || 0} 执行 · ${stats.blocked || 0} 卡住 · ${stats.waiting || 0} 等待)`
    : (isBlk
      ? (focusNode.error_summary || '执行受阻')
      : [focusNode.runner || 'Agent', elapsedLabel || focusNode.progress_text || ''].filter(Boolean).join(' · '));

  const liveKey = `${mat.id}:${focusNode.id}`;
  const liveSnap = det.focused_node_live || {};
  const liveLines = (botState.liveStreamByNode[liveKey]?.lines || liveSnap.stream_lines || []);
  const liveSteps = Array.isArray(liveSnap.live_steps) ? liveSnap.live_steps : [];
  const tickerText = liveLines.length ? liveLines[liveLines.length - 1].text : (focusNode.progress_text || '');

  const linkedTid = String(liveSnap.linked_task_id || focusNode.linked_task_id || '').trim();
  const allTasks = (typeof data !== 'undefined' && Array.isArray(data?.tasks)) ? data.tasks : [];
  const linkedTaskLive = linkedTid ? (allTasks.find(x => x && x.id === linkedTid) || ((typeof sessionTaskDetail !== 'undefined' && sessionTaskDetail?.id === linkedTid) ? sessionTaskDetail : null)) : null;
  const canEmbedNodeCore = Boolean(!isPano && linkedTid && linkedTaskLive && typeof renderTaskCoreConversation === 'function');
  const composerTargetsMatter = botState.dagComposerTarget === 'matter';

  const isArchivedMat = mat.bucket === 'archived';
  const isVerifyMat = mat.sub_bucket === 'verify';
  const verifyBadgeHtml = isArchivedMat
    ? `<span class="bot-verify-tag is-${_botVerifyTagClass(mat.verify_source)}">${_botEsc(mat.verify_label || '已完成')}</span>`
    : (mat.sub_bucket === 'recent_done'
      ? '<span class="bot-verify-tag is-implicit">默许通过</span>'
      : '');
  const dagProjMeta = [mat.line_name && mat.line_name !== '全局' ? mat.line_name : '', mat.line_short_path || ''].filter(Boolean).join(' · ');
  const topCtrlOp = isBlk ? 'retry' : (isPaused ? 'resume' : (focusNode.status === 'running' ? 'pause' : 'retry'));
  const topCtrlLabel = isBlk
    ? '重试'
    : (isPaused ? '恢复' : (focusNode.status === 'running' ? (isPano ? '暂停本节点' : '暂停') : '重跑'));
  const showTopNodeCtrl = isPano || !canEmbedNodeCore || composerTargetsMatter;
  const topActionsHtml = showTopNodeCtrl
    ? `<button type="button" class="bot-btn-ghost" data-cmd="botnodecontrol" data-matter="${_botEsc(mat.id)}" data-node="${_botEsc(focusNode.id)}" data-op="${topCtrlOp}">${topCtrlLabel}</button>`
    : '';
  const crumbHtml = `${backBtnHtml}<span class="bot-crumb-sep" aria-hidden="true"></span><span class="bot-v4-top-crumb">${_botEsc(mat.title)}</span><span class="bot-crumb-slash" aria-hidden="true">/</span><span class="bot-v4-top-node${isBlk ? ' is-danger' : ''}">${glyph}<span>${_botEsc(focusNode.slug || focusNode.title)}</span></span>${verifyBadgeHtml}${topSubMeta ? `<span class="bot-v4-top-meta">${_botEsc(topSubMeta)}</span>` : ''}`;
  _applyBotDesktopTitlebar({ title: `${mat.title} / ${focusNode.slug || focusNode.title}`, customCrumbHtml: crumbHtml, actions: topActionsHtml });

  const graphHtml = typeof renderBotGraphHtml === 'function'
    ? renderBotGraphHtml(mat.id, graph, focusNode.id, { isNarrow, tickerText })
    : '';

  // Executive Node Summary OR Embedded Agent Core Stream (shown in compact & collapsed states; hidden in panoramic)
  let liveStreamHtml = '';
  let composerDockHtml = '';
  const skin = typeof currentBubbleSkin === 'function' ? currentBubbleSkin() : 'auto';
  if (!isPano) {
    const upNodes = Array.isArray(liveSnap.upstream) ? liveSnap.upstream : [];
    const diff = liveSnap.diff_summary || { files: 0, additions: 0, deletions: 0 };
    const upText = upNodes.length ? `承接 ${upNodes.map(u => u.slug || u.title).join(' + ')}` : `阶段：${focusNode.stage_label || '执行中'}`;
    const diffHtml = diff.files > 0
      ? `<span class="bot-diff-inline"><span class="bot-diff-sep" aria-hidden="true">·</span><span class="bot-diff-files">已改 ${diff.files} 文件</span><span class="bot-diff-nums"><span class="bot-diff-add">+${diff.additions}</span><span class="bot-diff-del">-${diff.deletions}</span></span></span>`
      : '';
    const upExpanded = Boolean(botState.upstreamOpen[liveKey]);
    const hasUpToggle = upNodes.length > 0;

    const upstreamStripHtml = `<div class="bot-node-ctx-strip">
      <button type="button" class="bot-node-ctx-btn${hasUpToggle ? '' : ' is-static'}${upExpanded && hasUpToggle ? ' is-open' : ''}" data-cmd="bottoggleupstream" data-key="${_botEsc(liveKey)}"${hasUpToggle ? ` aria-expanded="${upExpanded ? 'true' : 'false'}" title="${upExpanded ? '收起上游节点' : '展开上游节点'}"` : ''}>
        ${hasUpToggle ? `<span class="bot-ctx-caret${upExpanded ? ' is-open' : ''}" aria-hidden="true">${_botChevronSvg('bot-chev-ico is-xs')}</span>` : ''}
        <span class="bot-ctx-label">${_botEsc(upText)}</span>
        ${diffHtml}
      </button>
      ${upExpanded && hasUpToggle ? `<div class="bot-up-list">${upNodes.map(u => {
        const uSt = u.status || 'done';
        return `<button type="button" class="bot-up-chip" data-cmd="botselectnode" data-matter="${_botEsc(mat.id)}" data-node="${_botEsc(u.id)}"><span class="bot-up-chip-glyph is-${_botEsc(uSt)}" aria-hidden="true">${_botStatusGlyphHtml(uSt)}</span><span>${_botEsc(u.slug || u.title)}</span></button>`;
      }).join('')}</div>` : ''}
    </div>`;

    const nodeStatusLabel = _botStatusLabel(focusNode.status);
    const health = (liveSnap.health && typeof liveSnap.health === 'object')
      ? liveSnap.health
      : {
        code: isBlk ? 'blocked' : (focusNode.status === 'done' ? 'done' : (focusNode.status === 'waiting' ? 'waiting' : (isPaused ? 'paused' : 'normal'))),
        label: isBlk ? '进度受阻' : (focusNode.status === 'done' ? '已正常完成' : (focusNode.status === 'waiting' ? '等待上游' : (isPaused ? '已暂停' : '进度正常'))),
        detail: [focusNode.runner || '', elapsedLabel || focusNode.progress_text || ''].filter(Boolean).join(' · '),
      };
    const healthCode = String(health.code || 'normal');
    const healthLabel = String(health.label || '进度正常');
    const healthDetail = String(health.detail || '').trim();

    const imeta = (liveSnap.integration_meta && typeof liveSnap.integration_meta === 'object') ? liveSnap.integration_meta : null;
    const collabBannerHtml = imeta
      ? `<div class="bot-node-collab-banner is-${_botEsc(String(imeta.mode || 'collab').replace(/[^a-z0-9_-]/gi, ''))}">
          <span class="bot-node-collab-pill">${_botEsc(imeta.full_label || imeta.label || '协同任务')}</span>
          ${imeta.reason ? `<span class="bot-node-collab-reason">${_botEsc(imeta.reason)}</span>` : ''}
        </div>`
      : '';

    const statusBarHtml = `<div class="bot-node-status-bar is-${_botEsc(healthCode)}">
      <div class="bot-node-status-left">
        <span class="bot-node-status-pill is-${_botEsc(focusNode.status || 'running')}">${glyph}<span>${_botEsc(nodeStatusLabel)}</span></span>
        <span class="bot-node-health-pill is-${_botEsc(healthCode)}"><span class="bot-health-dot" aria-hidden="true"></span><span>${_botEsc(healthLabel)}</span></span>
        ${healthDetail ? `<span class="bot-node-health-detail">${_botEsc(healthDetail)}</span>` : ''}
      </div>
      ${dagProjMeta ? `<span class="bot-single-proj-tag" title="${_botEsc(mat.line_root_path || dagProjMeta)}">${_botFolderIcoSvg('bot-single-proj-ico')}<span>${_botEsc(dagProjMeta)}</span></span>` : ''}
      <span class="bot-msg-ts">${_botFmtClock(focusNode.updated_at)}</span>
    </div>${collabBannerHtml}`;

    const rawDagActs = Array.isArray(mat.actions) ? mat.actions.filter(a => a && a.id !== 'open_task') : [];
    const dagSourceActs = isArchivedMat
      ? rawDagActs
      : (isVerifyMat
        ? (rawDagActs.length
          ? rawDagActs
          : [
            { id: 'accept', label: '验收通过并归档', style: 'primary', task_id: linkedTid },
            { id: 'reject_rework', label: '打回继续改', style: 'secondary', task_id: linkedTid },
          ])
        : []);
    const dagActsHtml = (isArchivedMat || dagSourceActs.length)
      ? _renderBotMatterActionBarHtml(mat, dagSourceActs, { taskId: linkedTid, extraClass: 'bot-single-acts' })
      : '';

    const unblockBarHtml = isBlk
      ? `<div class="bot-unblock-bar">
          <div class="bot-unblock-copy">
            <div class="bot-unblock-title">${_botEsc(focusNode.error_summary || '节点受阻，需要放行或补充权限')}</div>
            <div class="bot-unblock-sub">解阻后本节点将自动续跑并唤醒下游等待中的节点。</div>
          </div>
          <div class="bot-unblock-acts">
            <button type="button" class="bot-btn-primary" data-cmd="botnodecontrol" data-matter="${_botEsc(mat.id)}" data-node="${_botEsc(focusNode.id)}" data-op="unblock">1 键解阻放行</button>
            <button type="button" class="bot-btn-ghost" data-cmd="botnodecontrol" data-matter="${_botEsc(mat.id)}" data-node="${_botEsc(focusNode.id)}" data-op="retry">重试</button>
          </div>
        </div>`
      : '';

    if (canEmbedNodeCore) {
      const rawNodeDetail = (typeof sessionTaskDetail !== 'undefined' && sessionTaskDetail?.id === linkedTid) ? sessionTaskDetail : null;
      if (typeof isTaskDetailStale === 'function' ? isTaskDetailStale(rawNodeDetail, linkedTaskLive) : (!rawNodeDetail || rawNodeDetail.revision !== linkedTaskLive.revision)) {
        if (typeof fetchSessionTaskDetail === 'function') fetchSessionTaskDetail(linkedTid);
      }
      const nodeDirectPillHtml = `<div class="bot-dag-target-bar">
        <span class="bot-inline-node-pill${isBlk ? ' is-danger' : ''}">
          <span class="bot-inline-node-lbl">${glyph}<span>${isNarrow ? '' : '直连节点：'}${_botEsc(focusNode.slug || focusNode.title)}</span></span>
          <button type="button" class="bot-chip-x" data-cmd="botdagswitchglobal" aria-label="切换为整条事项全局调度" title="点 × 切换为整条事项全局调度（Bot）">×</button>
        </span>
        <span class="bot-dag-target-hint">续聊 / 插话 / 排队直达当前节点，点 × 切全局调度</span>
      </div>`;
      const renderedNode = renderTaskCoreConversation(linkedTaskLive, rawNodeDetail, {
        embeddedInBot: true,
        leadBannerHtml: `${statusBarHtml}${upstreamStripHtml}${unblockBarHtml}`,
        tailActionsHtml: dagActsHtml,
        composerAboveHtml: nodeDirectPillHtml,
      });
      if (typeof editingTask !== 'undefined') editingTask = renderedNode.t;
      liveStreamHtml = `<div class="session-workspace is-bot-embedded is-dag-node-workspace">
        <div class="session-scroll" id="sessionScroll" data-task-id="${_botEsc(renderedNode.t.id)}" data-task-status="${_botEsc(renderedNode.t.status)}" data-task-reason="${_botEsc(renderedNode.t.reason || '')}" data-tab="${renderedNode.hasDelivery ? 'result' : 'process'}">${renderedNode.streamBody}</div>
        ${typeof renderTurnDotRail === 'function' ? renderTurnDotRail(renderedNode.sessionTurnItems, 'sessionScroll') : ''}
      </div>`;
      composerDockHtml = composerTargetsMatter
        ? _renderPillComposerDockHtml({ mode: 'matter_global', matter: mat, node: focusNode })
        : `<footer class="session-composer is-bot-embedded is-dag-node-core${renderedNode.qaDockHtml ? ' has-qa-dock' : ''}">${renderedNode.qaDockHtml}${renderedNode.composerHtml}</footer>`;
    } else {
      const milestones = Array.isArray(liveSnap.milestones) ? liveSnap.milestones : [];
      const progressSummary = String(liveSnap.progress_summary || '').trim()
        || (focusNode.status === 'blocked'
          ? `节点「${focusNode.slug || focusNode.title}」执行受阻，等待放行或处理`
          : (focusNode.progress_text || `正在推进「${focusNode.slug || focusNode.title}」`));

      const milestonesHtml = milestones.length
        ? `<div class="bot-node-milestones">${milestones.map((ms, idx) => {
          const msStatus = ms.status || 'queued';
          const mGlyph = _botStatusGlyphHtml(msStatus === 'queued' ? 'waiting' : msStatus);
          return `<div class="bot-milestone-row is-${_botEsc(msStatus)}" data-bot-key="ms:${idx}">
            <span class="bot-milestone-glyph" aria-hidden="true">${mGlyph}</span>
            <span class="bot-milestone-title">${_botFormatInlineCode(ms.title)}</span>
            ${ms.meta ? `<span class="bot-milestone-meta">${_botEsc(ms.meta)}</span>` : ''}
          </div>`;
        }).join('')}</div>`
        : '';

      const progressSecHtml = `<section class="bot-node-summary-sec" aria-label="状态与进度">
        <div class="bot-node-sec-label">当前进度</div>
        <div class="bot-node-brief-txt">${_botFormatInlineCode(progressSummary)}</div>
        ${milestonesHtml}
      </section>`;

      const linkedTaskObj = (typeof data !== 'undefined' && Array.isArray(data?.tasks) && focusNode.linked_task_id)
        ? data.tasks.find(x => x && x.id === focusNode.linked_task_id)
        : null;
      const focusIsInfoTask = Boolean(linkedTaskObj && typeof isInfoSummaryTask === 'function' && isInfoSummaryTask(linkedTaskObj));
      const resultTitle = String(liveSnap.result_title || (focusNode.status === 'done' ? (focusIsInfoTask ? '关键结论' : '交付结果') : '当前阶段结论'));
      const resultSummary = String(liveSnap.result_summary || liveSnap.brief_text || '').trim()
        || (focusNode.status === 'done'
          ? (focusIsInfoTask ? '本节点已完成整理。' : '本节点已完成交付。')
          : '正在执行中，暂未输出阶段结论；完成后将在此汇总结果。');

      const errNorm = String(focusNode.error_summary || '').trim();
      const showResultSec = !isBlk || (Boolean(resultSummary) && resultSummary !== errNorm);
      const resultSecHtml = showResultSec
        ? `<section class="bot-node-result-sec${isBlk ? ' is-blocked' : ''}" aria-label="${_botEsc(resultTitle)}">
            <div class="bot-node-sec-head">
              <span class="bot-node-sec-label">${_botEsc(resultTitle)}</span>
            </div>
            <div class="bot-node-result-body cf-prose reading">${_botMd(resultSummary)}</div>
            ${dagActsHtml}
          </section>`
        : dagActsHtml;

      const logsOpen = Boolean(botState.liveLogsOpen[liveKey]);
      const rawStepCount = Number(liveSnap.raw_step_count || liveSteps.length || 0);
      const logsCountLabel = _botNodeLogsCountLabel(rawStepCount, liveLines.length);
      const previewSnippet = _botCleanPreviewText(tickerText || liveSnap.cmd_label || '');

      let logsBodyHtml = '';
      if (logsOpen) {
        const cmdLabel = liveSnap.cmd_label || `$ ${(focusNode.runner || 'agent').toLowerCase()} run ${focusNode.slug || focusNode.id}`;
        const stepProgressBadge = liveSteps.length
          ? `${liveSteps.filter(s => s.status === 'done' || s.status === 'running').length}/${liveSteps.length}`
          : (focusNode.progress_text && /\d+\/\d+/.test(focusNode.progress_text) ? focusNode.progress_text.match(/\d+\/\d+/)[0] : '');
        const stateTone = isBlk ? 'is-danger' : (focusNode.status === 'done' ? 'is-done' : (focusNode.status === 'running' ? 'is-running' : ''));
        const stateIconHtml = focusNode.status === 'done'
          ? `<span class="bot-term-state-ico" aria-hidden="true">${_botStatusGlyphHtml('done')}</span>`
          : ((isBlk || focusNode.status === 'running') ? '<span class="bot-term-state-dot" aria-hidden="true"></span>' : '');
        const stateText = isBlk
          ? '已阻塞'
          : (focusNode.status === 'running'
            ? `实时输出${stepProgressBadge ? ` · ${stepProgressBadge}` : ''}`
            : (focusNode.status === 'done' ? '已完成' : _botStatusLabel(focusNode.status)));
        const streamBodyRows = _renderBotTermLinesHtml(liveLines, focusNode.status === 'running');
        let railBodyHtml = '';
        if (liveSteps.length) {
          let runningIdx = liveSteps.findIndex(s => s.status === 'running' || s.status === 'blocked');
          if (runningIdx < 0) runningIdx = liveSteps.length - 1;
          railBodyHtml = liveSteps.map((st, idx) => {
            const stStatus = st.status || 'queued';
            const sGlyph = _botStatusGlyphHtml(stStatus === 'queued' ? 'waiting' : stStatus);
            const rowHtml = `<div class="bot-live-step-row is-${_botEsc(stStatus)}" data-bot-key="step:${idx}">
              <span class="bot-live-step-glyph" aria-hidden="true">${sGlyph}</span>
              <span class="bot-live-step-title">[${st.index}/${st.total}] ${_botFormatInlineCode(st.title)}</span>
              ${st.meta ? `<span class="bot-live-step-meta">${_botEsc(st.meta)}</span>` : ''}
            </div>`;
            if (idx === runningIdx && liveLines.length) {
              return rowHtml + `<div class="bot-node-term-box is-nested">${streamBodyRows}</div>`;
            }
            return rowHtml;
          }).join('');
        } else {
          railBodyHtml = `<div class="bot-node-term-box">${streamBodyRows}</div>`;
        }
        logsBodyHtml = `<div class="bot-node-logs-body">
          <div class="bot-node-term-rail${isBlk ? ' is-blocked' : ''}">
            <div class="bot-node-term-head">
              <span class="bot-term-cmd">${_botEsc(cmdLabel)}</span>
              <span class="bot-term-state${stateTone ? ` ${stateTone}` : ''}">${stateIconHtml}<span>${_botEsc(stateText)}</span></span>
            </div>
            ${railBodyHtml}
          </div>
        </div>`;
      }

      const logsBoxHtml = `<div class="bot-node-logs-box${logsOpen ? ' is-open' : ''}">
        <button type="button" class="bot-node-logs-toggle" data-cmd="bottogglelivelogs" data-key="${_botEsc(liveKey)}" aria-expanded="${logsOpen ? 'true' : 'false'}" aria-label="${logsOpen ? '收起实时执行明细与日志' : '展开实时执行明细与日志'}" title="${logsOpen ? '收起实时执行明细与日志' : '展开实时执行明细与日志'}">
          <span class="bot-node-logs-left">
            <span class="bot-node-logs-ico" aria-hidden="true">${_botLogsIcoSvg()}</span>
            <span class="bot-node-logs-title">实时执行明细与日志</span>
            ${!logsOpen && previewSnippet ? `<span class="bot-node-logs-preview" data-bot-live-preview>${_botEsc(previewSnippet)}</span>` : ''}
          </span>
          <span class="bot-node-logs-right">
            <span class="bot-node-logs-count" data-bot-live-count>${_botEsc(logsCountLabel)}</span>
            <span class="bot-node-logs-hint${logsOpen ? ' is-open' : ''}" aria-hidden="true">${_botChevronDownSvg('bot-chev-ico is-sm')}</span>
          </span>
        </button>
        ${logsBodyHtml}
      </div>`;

      liveStreamHtml = `<div class="bot-v4-stream-scroll is-node-live" data-scroll-scope="node:${_botEsc(mat.id)}:${_botEsc(focusNode.id)}">
        <div class="bot-v4-stream-inner">
          ${statusBarHtml}
          ${upstreamStripHtml}
          ${progressSecHtml}
          ${resultSecHtml}
          ${unblockBarHtml}
          ${logsBoxHtml}
        </div>
      </div>`;
      composerDockHtml = _renderPillComposerDockHtml({
        mode: composerTargetsMatter ? 'matter_global' : 'node',
        matter: mat,
        node: focusNode,
      });
    }
  }

  const mobileTopbarHtml = isNarrow
    ? `<header class="bot-v4-topbar">
        <div class="bot-v4-top-left">${crumbHtml}</div>
        <div class="bot-v4-top-right">${topActionsHtml}${mobileBtn}</div>
      </header>`
    : '';

  return `<div class="bot-v4-main${isPano ? ' is-panoramic-mode' : ''}${canEmbedNodeCore ? ` is-embedded-core skin-${_botEsc(skin)}` : ''}">
    ${mobileTopbarHtml}
    ${graphHtml}
    ${liveStreamHtml}
    ${isPano ? '' : composerDockHtml}
  </div>`;
}

// ── Right View C: Habits & Rules ─────────────────────────────────────────────

const _BOT_ORIGIN_LABELS = {
  auto_learned: 'Bot 总结',
  rescue_feedback: '捞回学习',
  user_corrected: '已修正',
  user_explicit: '我录入',
};

const _BOT_REV_OP_LABELS = {
  create: '主动录入',
  edit: '调整规则',
  correct: '修正总结',
  toggle: '启停切换',
  revoke: '撤销规则',
  restore: '恢复规则',
  proposal_ignore: '拒绝提案',
  proposal_revoke: '撤销白名单',
};

function _botFmtRelTs(ts) {
  const n = Number(ts || 0);
  if (!n) return '';
  const diff = Math.max(0, Math.floor(Date.now() / 1000) - n);
  if (diff < 60) return '刚刚';
  if (diff < 3600) return `${Math.floor(diff / 60)}分钟前`;
  if (diff < 86400) return `${Math.floor(diff / 3600)}小时前`;
  try {
    const d = new Date(n * 1000);
    return `${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')} ${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`;
  } catch {
    return '';
  }
}

function _botLineLabel(lineId) {
  if (!lineId) return '全部工作线';
  const lines = Array.isArray(botState.workspace?.lines) ? botState.workspace.lines : [];
  const hit = lines.find(l => l.id === lineId);
  return hit ? hit.name : lineId;
}

function _botHabitActionLabel(act) {
  return {
    mute: '自动静默',
    digest: '折叠摘要',
    urgent: '强制置顶急件',
    promote_action: '升格待处理',
  }[String(act || '')] || '折叠摘要';
}

function _botSyncActiveHabitFormFromDom() {
  const form = botState.editingHabitId ? botState.editingHabitForm : (botState.newHabitOpen ? botState.newHabitForm : null);
  if (!form) return;
  const tEl = document.getElementById('botHabitTitleInput');
  const iEl = document.getElementById('botHabitInstructionInput');
  const kEl = document.getElementById('botHabitKeywordsInput');
  const rEl = document.getElementById('botHabitReasonInput');
  const pEl = document.getElementById('botHabitPreventChk');
  const lEl = document.getElementById('botHabitLinePicker');
  if (tEl) form.title = tEl.value;
  if (iEl) form.instruction_text = iEl.value;
  if (kEl) form.keywords = kEl.value;
  if (rEl) form.reason = rEl.value;
  if (pEl) form.prevent_recurrence = Boolean(pEl.checked);
  if (lEl) form.line = String(lEl.value || '');
}

function _renderHabitEditorCardHtml(form, opts = {}) {
  const isEdit = Boolean(opts.isEdit);
  const hid = String(opts.habitId || '');
  const kind = form.kind || 'filter';
  const act = form.action || 'mute';
  const isSec = Boolean(form.isSecretaryLearned);
  const lines = Array.isArray(botState.workspace?.lines) ? botState.workspace.lines : [];
  const lineOpts = [
    { value: '', label: '全部工作线', shortLabel: '全部工作线', selected: !form.line },
    ...lines.map(l => ({
      value: l.id,
      label: l.name,
      shortLabel: l.name,
      selected: form.line === l.id,
    })),
  ];
  const linePickerHtml = typeof richPicker === 'function'
    ? richPicker({
      id: 'botHabitLinePicker',
      name: 'bot_habit_line',
      title: '生效范围',
      ariaLabel: '选择规则生效工作线',
      layout: 'compact',
      extraClass: 'bot-habit-line-picker',
      btnClass: 'bot-mini-btn',
      options: lineOpts,
    })
    : '';

  const filterFieldsHtml = kind === 'filter'
    ? `<div class="bot-habit-form-row">
        <div class="bot-habit-field is-grow">
          <label class="bot-habit-label" for="botHabitKeywordsInput">命中关键词（逗号或空格分隔）</label>
          <input id="botHabitKeywordsInput" class="bot-habit-input" type="text" value="${_botEsc(form.keywords || '')}" placeholder="例如：周报, 定时压测, Staging">
        </div>
        <div class="bot-habit-field">
          <span class="bot-habit-label">触发动作</span>
          <div class="bot-seg-group" role="group" aria-label="过滤处理动作">
            <button type="button" class="bot-seg-btn${act === 'mute' ? ' is-active' : ''}" data-cmd="bothabitformaction" data-key="mute">自动静默</button>
            <button type="button" class="bot-seg-btn${act === 'digest' ? ' is-active' : ''}" data-cmd="bothabitformaction" data-key="digest">折叠摘要</button>
            <button type="button" class="bot-seg-btn${act === 'urgent' || act === 'promote_action' ? ' is-active' : ''}" data-cmd="bothabitformaction" data-key="urgent">置顶急件</button>
          </div>
        </div>
      </div>`
    : '';

  const reasonBlockHtml = isEdit
    ? `<div class="bot-habit-form-row is-reason">
        <div class="bot-habit-field is-grow">
          <label class="bot-habit-label" for="botHabitReasonInput">${isSec ? '修正原因（沉淀为避坑经验，帮助 Bot 不再误判）' : '修改备注（可选，记录进修订轨迹）'}</label>
          <input id="botHabitReasonInput" class="bot-habit-input" type="text" value="${_botEsc(form.reason || '')}" placeholder="例如：客户群不能跳过寒暄，仅内部研发群适用">
        </div>
        <label class="bot-habit-chk-row">
          <input id="botHabitPreventChk" type="checkbox"${form.prevent_recurrence !== false ? ' checked' : ''}>
          <span>沉淀避坑经验并防复发</span>
        </label>
      </div>`
    : '';

  const saveLabel = isEdit ? (isSec ? '保存修正并沉淀' : '保存修改') : '保存新规则';
  const saveCmd = isEdit ? 'bothabitsave' : 'bothabitnewsave';

  return `<div class="bot-habit-editor" data-habit-editor="${isEdit ? _botEsc(hid) : 'new'}">
    <div class="bot-habit-editor-top">
      <div class="bot-seg-group" role="group" aria-label="规则类型">
        <button type="button" class="bot-seg-btn${kind === 'filter' ? ' is-active' : ''}" data-cmd="bothabitformkind" data-key="filter">过滤</button>
        <button type="button" class="bot-seg-btn${kind === 'tone' ? ' is-active' : ''}" data-cmd="bothabitformkind" data-key="tone">风格</button>
        <button type="button" class="bot-seg-btn${kind === 'routing' ? ' is-active' : ''}" data-cmd="bothabitformkind" data-key="routing">路由</button>
      </div>
      <div class="bot-habit-editor-scope">
        <span class="bot-habit-scope-lbl">范围</span>
        ${linePickerHtml}
      </div>
    </div>
    <div class="bot-habit-field">
      <label class="bot-habit-label" for="botHabitTitleInput">规则标题</label>
      <input id="botHabitTitleInput" class="bot-habit-input" type="text" value="${_botEsc(form.title || '')}" placeholder="${kind === 'filter' ? '留空将按关键词与动作自动生成，如：含「周报」→ 自动静默' : (kind === 'tone' ? '例如：对内部同事：结论先行、去客套' : '例如：客户退款反馈统一路由到客服线')}">
    </div>
    ${filterFieldsHtml}
    <div class="bot-habit-field">
      <label class="bot-habit-label" for="botHabitInstructionInput">给 Bot 的详细指令（可选）</label>
      <textarea id="botHabitInstructionInput" class="bot-habit-textarea" rows="2" placeholder="补充适用边界或例外条件，例如：仅针对内部日常同步，外部客户仍保持礼貌开场">${_botEsc(form.instruction_text || '')}</textarea>
    </div>
    ${reasonBlockHtml}
    <div class="bot-habit-editor-foot">
      <button type="button" class="bot-mini-btn" data-cmd="bothabitcancel">取消</button>
      <button type="button" class="bot-mini-btn is-solid" data-cmd="${saveCmd}" data-id="${_botEsc(hid)}">${saveLabel}</button>
    </div>
  </div>`;
}

function _renderHabitRevisionsDrawerHtml(h) {
  const revs = Array.isArray(h.revisions) ? h.revisions : [];
  if (!revs.length) {
    return '<div class="bot-habit-rev-drawer"><div class="bot-rev-empty">暂无历史修订记录</div></div>';
  }
  const itemsHtml = revs.map(r => {
    const opLbl = _BOT_REV_OP_LABELS[r.op] || r.op || '变更';
    const bTitle = String(r.before?.title || '').trim();
    const aTitle = String(r.after?.title || '').trim();
    const diffHtml = (bTitle && aTitle && bTitle !== aTitle)
      ? `<div class="bot-rev-diff"><span class="bot-rev-old">${_botEsc(bTitle)}</span><span class="bot-rev-arrow">→</span><span class="bot-rev-new">${_botEsc(aTitle)}</span></div>`
      : '';
    const reasonHtml = r.reason ? `<div class="bot-rev-reason">原因：${_botEsc(r.reason)}</div>` : '';
    const lessonHtml = r.lesson_text
      ? `<div class="bot-rev-lesson"><span class="bot-rev-lesson-tag">${r.lesson_enabled ? '经验生效' : '经验已停用'}</span><span>${_botEsc(r.lesson_text)}</span></div>`
      : '';
    return `<div class="bot-rev-item">
      <div class="bot-rev-head">
        <span class="bot-rev-op">${_botEsc(opLbl)}</span>
        <span class="bot-rev-time">${_botEsc(_botFmtRelTs(r.created_at))}</span>
      </div>
      ${diffHtml}
      ${reasonHtml}
      ${lessonHtml}
    </div>`;
  }).join('');
  return `<div class="bot-habit-rev-drawer">${itemsHtml}</div>`;
}

function _renderQuickConfirmStripHtml() {
  const qd = botState.quickHabitDraft;
  if (!qd || !qd.draft) return '';
  const d = qd.draft;
  const kindLbl = d.kind === 'filter' ? '过滤' : (d.kind === 'tone' ? '风格' : '路由');
  const isCorrect = qd.mode === 'correct' && qd.matched_existing;
  const kws = Array.isArray(d.match?.keywords) ? d.match.keywords : [];
  const metaBits = [_botLineLabel(d.line)];
  if (d.kind === 'filter' && kws.length) {
    metaBits.push(`关键词：${kws.join(' / ')}`);
    metaBits.push(_botHabitActionLabel(d.match?.action));
  } else if (d.instruction_text && d.instruction_text !== d.title) {
    metaBits.push(d.instruction_text.slice(0, 48));
  }
  const matchDiffHtml = isCorrect
    ? `<div class="bot-quick-match">将修正原规则「${_botEsc(qd.matched_existing.title)}」并沉淀防复发经验</div>`
    : '';
  return `<div class="bot-quick-confirm-bar" role="region" aria-label="快捷录入规则确认">
    <div class="bot-quick-copy">
      <div class="bot-quick-head">
        <span class="bot-quick-badge">${isCorrect ? '修正确认' : '快录确认'}</span>
        <span class="bot-habit-tag">${kindLbl}</span>
        <span class="bot-quick-title">${_botEsc(d.title)}</span>
      </div>
      <div class="bot-quick-meta">${_botEsc(metaBits.join(' · '))}</div>
      ${matchDiffHtml}
    </div>
    <div class="bot-quick-acts">
      <button type="button" class="bot-mini-btn is-solid" data-cmd="botquickconfirm">${isCorrect ? '确认修正' : '确认保存'}</button>
      ${isCorrect ? '<button type="button" class="bot-mini-btn" data-cmd="botquicktogglecreate">改作新建</button>' : ''}
      <button type="button" class="bot-mini-btn" data-cmd="botquickrefine">改细节</button>
      <button type="button" class="bot-mini-btn" data-cmd="botquickcancel">取消</button>
    </div>
  </div>`;
}

function _renderRulesRightHtml() {
  const ws = botState.workspace || {};
  const cfg = ws.config || {};
  const proposals = Array.isArray(ws.proposals) ? ws.proposals : [];
  const habits = Array.isArray(ws.habits) ? ws.habits : [];
  const lessons = Array.isArray(ws.habit_lessons) ? ws.habit_lessons : [];
  const activeLessonsCount = lessons.filter(l => l.lesson_enabled).length;
  const pendingProps = proposals.filter(p => p.status === 'pending');
  const activeProps = proposals.filter(p => p.status === 'approved' || p.status === 'paused');
  const mobileBtn = `<button type="button" class="bot-mob-rail-btn mobile-only" data-cmd="botmobrail" aria-label="展开事项列表">${_botListIcoSvg()}<span>事项</span></button>`;

  const curCd = Number(cfg.cooldown_seconds || 120);
  const vp = (cfg.verify_policy && typeof cfg.verify_policy === 'object') ? cfg.verify_policy : {};
  const curVpMode = String(vp.mode || 'tier_a');
  const curVpHours = Number(vp.auto_archive_hours || 2);
  const vpModePickerHtml = typeof richPicker === 'function'
    ? richPicker({
      id: 'botVerifyModePicker',
      name: 'bot_verify_mode',
      title: '完成任务验收分级策略',
      ariaLabel: '选择交付验收策略',
      layout: 'compact',
      extraClass: 'bot-rules-picker',
      btnClass: 'bot-btn-ghost',
      options: [
        { value: 'tier_a', label: '档位 A · 高风险 / 留尾核验 / 显式要求（默认）', shortLabel: '档位 A（稳妥）', selected: curVpMode === 'tier_a' },
        { value: 'tier_b', label: '档位 B · 仅留尾待核验与显式要求', shortLabel: '档位 B（最清爽）', selected: curVpMode === 'tier_b' },
        { value: 'all', label: '全量待验收 · 每项交付手动签收', shortLabel: '全量待验收', selected: curVpMode === 'all' },
      ],
    })
    : '';
  const vpWindowPickerHtml = (curVpMode !== 'all' && typeof richPicker === 'function')
    ? richPicker({
      id: 'botVerifyWindowPicker',
      name: 'bot_verify_window',
      title: '常规任务默许通过自动归档窗口',
      ariaLabel: '选择自动归档窗口',
      layout: 'compact',
      extraClass: 'bot-rules-picker',
      btnClass: 'bot-btn-ghost',
      options: [
        { value: '1', label: '1 小时无追问自动归档', shortLabel: '1h 自动归档', selected: curVpHours === 1 },
        { value: '2', label: '2 小时无追问自动归档（默认）', shortLabel: '2h 自动归档', selected: curVpHours === 2 },
        { value: '4', label: '4 小时无追问自动归档', shortLabel: '4h 自动归档', selected: curVpHours === 4 },
        { value: '24', label: '24 小时无追问自动归档', shortLabel: '24h 自动归档', selected: curVpHours === 24 },
      ],
    })
    : '';
  const vpSummaryDesc = curVpMode === 'all'
    ? '所有已完成任务均进入「待验收」并计入待处理，需你手动验收后归档。'
    : (curVpMode === 'tier_b'
      ? `纯问答直接归档；仅「留尾待人工核验」与「你显式要求验收」进强待验收；其余常规交付不计待处理，看过或 ${curVpHours}h 无追问自动归档。`
      : `纯问答直接归档；仅「高风险 / 留尾待核验 / 显式要求验收」进强待验收；其余常规交付不计待处理，看过或 ${curVpHours}h 无追问自动归档。`);

  const cdPickerHtml = typeof richPicker === 'function'
    ? richPicker({
      id: 'botCooldownPicker',
      name: 'bot_cooldown_sec',
      title: '冷静期缓冲时长',
      ariaLabel: '选择自动执行冷静期',
      layout: 'compact',
      extraClass: 'bot-rules-picker',
      btnClass: 'bot-btn-ghost',
      options: [
        { value: '30', label: '冷静期 30 秒', shortLabel: '冷静期 30 秒', selected: curCd === 30 },
        { value: '120', label: '冷静期 2 分钟（默认）', shortLabel: '冷静期 2 分钟', selected: curCd === 120 },
        { value: '300', label: '冷静期 5 分钟', shortLabel: '冷静期 5 分钟', selected: curCd === 300 },
      ],
    })
    : '';

  const pausedBtnHtml = `<button type="button" class="${cfg.auto_paused ? 'bot-btn-primary' : 'bot-btn-ghost'}" data-cmd="botcoolglobalpause" data-key="${cfg.auto_paused ? 'resume' : 'pause'}">${cfg.auto_paused ? '已暂停自动（点击恢复）' : '暂停自动'}</button>`;

  const pendingHtml = pendingProps.length
    ? pendingProps.map(p => `<div class="bot-rule-row is-proposal">
        <div class="bot-rule-copy">
          <div class="bot-rule-title">${_botEsc(p.title)}</div>
          <div class="bot-rule-sub">${_botEsc(p.scope_desc || p.action_kind)}</div>
        </div>
        <div class="bot-rule-acts">
          <button type="button" class="bot-btn-primary" data-cmd="botpropop" data-id="${_botEsc(p.id)}" data-op="approve" data-rev="${p.revision}">批准</button>
          <button type="button" class="bot-btn-ghost" data-cmd="botpropop" data-id="${_botEsc(p.id)}" data-op="ignore" data-rev="${p.revision}">忽略</button>
        </div>
      </div>`).join('')
    : '<div class="bot-rule-empty">暂无待批准提案。Bot 会观察你的高频零改稿操作，累计达标后再向你提案升级。</div>';

  const activeHtml = activeProps.length
    ? activeProps.map(p => `<div class="bot-rule-row">
        <div class="bot-rule-copy">
          <div class="bot-rule-title">${_botEsc(p.title)}${p.status === 'paused' ? ' <span class="bot-tag-muted">已暂停</span>' : ''}</div>
          <div class="bot-rule-sub">${_botEsc(p.scope_desc || p.action_kind)}</div>
        </div>
        <div class="bot-rule-acts">
          <button type="button" class="bot-btn-ghost" data-cmd="botpropop" data-id="${_botEsc(p.id)}" data-op="${p.status === 'paused' ? 'approve' : 'pause'}" data-rev="${p.revision}">${p.status === 'paused' ? '恢复' : '暂停'}</button>
          <button type="button" class="bot-btn-ghost is-danger" data-cmd="botpropop" data-id="${_botEsc(p.id)}" data-op="revoke" data-rev="${p.revision}">撤销</button>
        </div>
      </div>`).join('')
    : '<div class="bot-rule-empty">暂未开启自动外发或自动执行，批准上方提案后生效。</div>';

  const newEditorHtml = botState.newHabitOpen && botState.newHabitForm
    ? _renderHabitEditorCardHtml(botState.newHabitForm, { isEdit: false })
    : '';

  const habitsHtml = habits.length
    ? habits.map(h => {
      const kindLbl = h.kind === 'filter' ? '过滤' : (h.kind === 'tone' ? '风格' : '路由');
      const originLbl = _BOT_ORIGIN_LABELS[h.origin] || '规则';
      const isSecretary = h.origin === 'auto_learned' || h.origin === 'rescue_feedback';
      const isEditing = botState.editingHabitId === h.id && botState.editingHabitForm;
      const isRevoking = botState.revokingHabitId === h.id;
      const revCnt = Number(h.revision_count || (Array.isArray(h.revisions) ? h.revisions.length : 0));
      const revOpen = Boolean(botState.expandedHabitRevs[h.id]);

      if (isEditing) {
        return `<div class="bot-habit-item is-editing">
          ${_renderHabitEditorCardHtml(botState.editingHabitForm, { isEdit: true, habitId: h.id })}
        </div>`;
      }

      const subParts = [];
      if (h.line) subParts.push(_botLineLabel(h.line));
      if (h.kind === 'filter' && Array.isArray(h.match?.keywords) && h.match.keywords.length) {
        subParts.push(`关键词：${h.match.keywords.join(' / ')}`);
      } else if (h.instruction_text && h.instruction_text !== h.title) {
        subParts.push(h.instruction_text.slice(0, 72));
      }
      if (Number(h.hit_count || 0) > 0) subParts.push(`命中 ${h.hit_count} 次`);
      if (!h.enabled) subParts.push('已暂停');
      const subHtml = subParts.length ? `<div class="bot-habit-sub">${_botEsc(subParts.join(' · '))}</div>` : '';

      const revBtnHtml = revCnt > 0
        ? `<button type="button" class="bot-mini-btn bot-rev-btn${revOpen ? ' is-open' : ''}" data-cmd="bothabitrevtoggle" data-id="${_botEsc(h.id)}" aria-expanded="${revOpen ? 'true' : 'false'}"><span>轨迹 ${revCnt}</span>${_botChevronDownSvg('bot-chev-ico is-xs')}</button>`
        : '';

      const revokeBarHtml = isRevoking
        ? `<div class="bot-habit-revoke-bar">
            <input id="botHabitRevokeReasonInput" class="bot-habit-input" type="text" placeholder="撤销原因（可选，用于沉淀避坑经验）">
            <label class="bot-habit-chk-row">
              <input id="botHabitRevokePreventChk" type="checkbox" checked>
              <span>防复发</span>
            </label>
            <div class="bot-habit-acts">
              <button type="button" class="bot-mini-btn is-danger-solid" data-cmd="bothabitdel" data-id="${_botEsc(h.id)}">确认撤销</button>
              <button type="button" class="bot-mini-btn" data-cmd="bothabitrevokecancel">取消</button>
            </div>
          </div>`
        : '';

      const revDrawerHtml = revOpen ? _renderHabitRevisionsDrawerHtml(h) : '';

      return `<div class="bot-habit-item${h.enabled ? '' : ' is-disabled'}">
        <div class="bot-habit-row">
          <span class="bot-habit-tag">${kindLbl}</span>
          <span class="bot-origin-tag is-${_botEsc(h.origin || 'user_explicit')}">${_botEsc(originLbl)}</span>
          <div class="bot-habit-copy">
            <div class="bot-habit-title">${_botEsc(h.title)}</div>
            ${subHtml}
          </div>
          <div class="bot-habit-acts">
            ${revBtnHtml}
            <button type="button" class="bot-mini-btn" data-cmd="bothabittoggle" data-id="${_botEsc(h.id)}">${h.enabled ? '暂停' : '启用'}</button>
            <button type="button" class="bot-mini-btn" data-cmd="bothabitedit" data-id="${_botEsc(h.id)}">${isSecretary ? '修正' : '编辑'}</button>
            <button type="button" class="bot-mini-btn is-danger" data-cmd="bothabitrevokestart" data-id="${_botEsc(h.id)}">撤销</button>
          </div>
        </div>
        ${revokeBarHtml}
        ${revDrawerHtml}
      </div>`;
    }).join('')
    : (!newEditorHtml
      ? '<div class="bot-rule-empty">暂无已学习习惯。点击右上角「+ 新建习惯」，或直接在底部输入框说一句话（例如「以后把周报通知静默」或「回同事直接给结论」）。</div>'
      : '');

  const lessonsBodyHtml = botState.lessonsSectionOpen
    ? `<div class="bot-lessons-body">
        <div class="bot-lessons-hint">修正或撤销 Bot 总结后会自动沉淀为经验：同类模式自动防复发，相关对话与拟稿按需注入反例（每轮上限 5 条）。</div>
        ${lessons.length
          ? `<div class="bot-lessons-list">${lessons.map(ls => {
            const opLbl = _BOT_REV_OP_LABELS[ls.op] || ls.op || '修正';
            const isEditLs = botState.editingLessonId === ls.id;
            const canRestore = ls.op === 'revoke' && ls.target_kind === 'habit' && Boolean(ls.before?.title || ls.before?.instruction_text);
            const preventBadge = (ls.prevent_pattern && ls.lesson_enabled)
              ? '<span class="bot-prevent-badge">防复发</span>'
              : '';
            const metaParts = [];
            if (ls.line) metaParts.push(_botLineLabel(ls.line));
            if (ls.reason) metaParts.push(`原因：${ls.reason}`);
            const relTs = _botFmtRelTs(ls.created_at);
            if (relTs) metaParts.push(relTs);
            if (isEditLs) {
              return `<div class="bot-lesson-row is-editing">
                <input id="botLessonEditInput" class="bot-habit-input" type="text" value="${_botEsc(botState.editingLessonText)}" aria-label="编辑经验文本">
                <div class="bot-habit-acts">
                  <button type="button" class="bot-mini-btn is-solid" data-cmd="botlessonsave" data-id="${_botEsc(ls.id)}">保存</button>
                  <button type="button" class="bot-mini-btn" data-cmd="botlessoncancel">取消</button>
                </div>
              </div>`;
            }
            return `<div class="bot-lesson-row${ls.lesson_enabled ? '' : ' is-disabled'}">
              <div class="bot-lesson-copy">
                <div class="bot-lesson-head">
                  <span class="bot-rev-op">${_botEsc(opLbl)}</span>
                  ${preventBadge}
                  <span class="bot-lesson-text">${_botEsc(ls.lesson_text || ls.before?.title || '已记录防复发模式')}</span>
                </div>
                ${metaParts.length ? `<div class="bot-lesson-meta">${_botEsc(metaParts.join(' · '))}</div>` : ''}
              </div>
              <div class="bot-habit-acts">
                <button type="button" class="bot-mini-btn" data-cmd="botlessontoggle" data-id="${_botEsc(ls.id)}" data-enabled="${ls.lesson_enabled ? '1' : '0'}">${ls.lesson_enabled ? '停用' : '启用'}</button>
                <button type="button" class="bot-mini-btn" data-cmd="botlessonedit" data-id="${_botEsc(ls.id)}">编辑</button>
                ${canRestore ? `<button type="button" class="bot-mini-btn" data-cmd="botlessonrestore" data-id="${_botEsc(ls.id)}">恢复规则</button>` : ''}
                <button type="button" class="bot-mini-btn is-danger" data-cmd="botlessondel" data-id="${_botEsc(ls.id)}">删除</button>
              </div>
            </div>`;
          }).join('')}</div>`
          : '<div class="bot-rule-empty">暂无修正与经验沉淀。当你修正或撤销 Bot 总结的规则后，这里会自动沉淀避坑经验与防复发记录。</div>'}
      </div>`
    : '';

  const isNarrow = _botIsNarrow();
  const backBtnHtml = _renderBotBackToChatBtnHtml();
  const rulesCtrlsHtml = `${cdPickerHtml}${pausedBtnHtml}`;
  _applyBotDesktopTitlebar({
    title: '习惯与规则',
    customCrumbHtml: `${backBtnHtml}<span class="bot-crumb-sep" aria-hidden="true"></span><h2 class="bot-v4-top-title">习惯与规则</h2>`,
    actions: `<div class="bot-rules-top-ctrls">${rulesCtrlsHtml}</div>`,
  });
  const mobileTopbarHtml = isNarrow
    ? `<header class="bot-v4-topbar is-rules-topbar">
      <div class="bot-v4-top-left">
        ${backBtnHtml}
        <h2 class="bot-v4-top-title">习惯与规则</h2>
      </div>
      <div class="bot-v4-top-right bot-rules-top-ctrls">
        ${rulesCtrlsHtml}
        ${mobileBtn}
      </div>
    </header>`
    : '';

  return `<div class="bot-v4-main">
    ${mobileTopbarHtml}
    <div class="bot-v4-stream-scroll" data-scroll-scope="rules">
      <div class="bot-rules-inner">
        <section class="bot-rules-sec">
          <div class="bot-rules-sec-head"><span>交付验收策略</span></div>
          <div class="bot-rule-row bot-verify-policy-row">
            <div class="bot-rule-copy">
              <div class="bot-rule-title">按风险分级验收 · 默许通过免点疲劳</div>
              <div class="bot-rule-sub">${_botEsc(vpSummaryDesc)}</div>
            </div>
            <div class="bot-rule-acts">${vpModePickerHtml}${vpWindowPickerHtml}</div>
          </div>
        </section>
        <section class="bot-rules-sec">
          <div class="bot-rules-sec-head"><span>待批准自动执行</span><span class="bot-sec-cnt">${pendingProps.length}</span></div>
          ${pendingHtml}
        </section>
        <section class="bot-rules-sec">
          <div class="bot-rules-sec-head"><span>已生效自动执行</span><span class="bot-sec-cnt">${activeProps.length}</span></div>
          ${activeHtml}
        </section>
        <section class="bot-rules-sec">
          <div class="bot-rules-sec-head is-split">
            <div class="bot-rules-sec-head-left">
              <span>已学习习惯</span>
              <span class="bot-sec-cnt">${habits.length}</span>
            </div>
            <button type="button" class="bot-mini-btn${botState.newHabitOpen ? ' is-solid' : ''}" data-cmd="bothabitnew">${botState.newHabitOpen ? '收起新建' : '+ 新建习惯'}</button>
          </div>
          ${newEditorHtml}
          <div class="bot-habits-list">${habitsHtml}</div>
        </section>
        <section class="bot-rules-sec bot-lessons-sec">
          <button type="button" class="bot-rules-sec-head bot-lessons-toggle" data-cmd="botlessonsfold" aria-expanded="${botState.lessonsSectionOpen ? 'true' : 'false'}" title="${botState.lessonsSectionOpen ? '收起修正与经验' : '展开修正与经验'}">
            <span class="bot-rules-sec-head-left">
              <span>修正与经验</span>
              <span class="bot-sec-cnt">${lessons.length}</span>
              ${activeLessonsCount > 0 ? `<span class="bot-sec-sub-pill">${activeLessonsCount} 条生效中</span>` : ''}
            </span>
            <span class="bot-lessons-caret${botState.lessonsSectionOpen ? ' is-open' : ''}" aria-hidden="true">${_botChevronDownSvg('bot-chev-ico is-sm')}</span>
          </button>
          ${lessonsBodyHtml}
        </section>
      </div>
    </div>
    ${_renderPillComposerDockHtml({ mode: 'rules', quickConfirmHtml: _renderQuickConfirmStripHtml() })}
  </div>`;
}

// ── Pre-Dispatch Project Route Choice Dock (10s Countdown) ───────────────────

let _botRouteChoiceTimer = null;
let _botRouteChoiceKeyBound = false;

function _clearBotRouteChoiceTimer() {
  if (_botRouteChoiceTimer) {
    clearInterval(_botRouteChoiceTimer);
    _botRouteChoiceTimer = null;
  }
}

function _syncBotRouteChoiceDom(scope) {
  const root = scope || document;
  const pending = botState.pendingRouteChoice;
  const dock = root.querySelector?.('.bot-route-choice-dock') || document.querySelector('.bot-route-choice-dock');
  if (!dock || !pending) return;
  const rem = Math.max(0, Number(pending.remainSec ?? pending.totalSec ?? 10));
  const total = Math.max(1, Number(pending.totalSec || 10));
  const cdEl = dock.querySelector('[data-bot-rt-countdown]');
  if (cdEl) {
    const defName = pending.defaultLineName || _botLineNameById(pending.defaultLine) || '默认项目';
    cdEl.textContent = pending.paused
      ? `已暂停 · 默认「${defName}」`
      : `${rem}s 后默认「${defName}」`;
  }
  dock.classList.toggle('is-paused', Boolean(pending.paused));
  const barFill = dock.querySelector('[data-bot-rt-bar]');
  if (barFill) {
    const ratio = Math.max(0, Math.min(1, rem / total));
    barFill.style.transform = `scaleX(${ratio.toFixed(4)})`;
  }
}

function _renderBotRouteChoiceDockHtml() {
  const pending = botState.pendingRouteChoice;
  if (!pending || !Array.isArray(pending.candidates) || !pending.candidates.length) return '';
  const cands = pending.candidates.slice(0, 5);
  const allLines = (typeof data !== 'undefined' && Array.isArray(data?.lines)) ? data.lines : [];
  const shownIds = new Set(cands.map(c => String(c?.line || '')));
  const hasMore = allLines.some(l => l && !shownIds.has(String(l.id || '')));
  const defLine = String(pending.defaultLine || cands[0]?.line || '');
  const defName = String(pending.defaultLineName || _botLineNameById(defLine) || cands[0]?.line_name || '个人工作');
  const rem = Math.max(0, Number(pending.remainSec ?? pending.totalSec ?? 10));
  const reason = String(pending.reason || '拿不太准归哪个项目，帮我点一下吧').trim();
  const compassSvg = '<svg class="icon bot-rt-ico" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9"/><polygon points="16.24 7.76 14.12 14.12 7.76 16.24 9.88 9.88 16.24 7.76"/></svg>';
  const closeSvg = '<svg class="icon bot-rt-ico" viewBox="0 0 24 24" aria-hidden="true"><line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/></svg>';
  const btnsHtml = cands.map((c, idx) => {
    const lid = String(c.line || '');
    const lname = String(c.line_name || _botLineNameById(lid) || lid);
    const isDef = lid === defLine || Boolean(c.is_default);
    const tip = c.reason ? `${lname} · ${c.reason}` : `派发至「${lname}」（快捷键 ${idx + 1}）`;
    return `<button type="button" class="bot-rt-opt${isDef ? ' is-default' : ''}" data-cmd="botroutechoose" data-key="${_botEsc(lid)}" title="${_botEsc(tip)}">
      <span class="bot-rt-num" aria-hidden="true">${idx + 1}</span>
      <span class="bot-rt-name">${_botEsc(lname)}</span>
      ${isDef ? '<span class="bot-rt-def-tag">默认</span>' : ''}
    </button>`;
  }).join('');
  const moreBtn = hasMore
    ? `<button type="button" class="bot-rt-opt is-more" data-cmd="botroutemore" aria-haspopup="listbox" aria-expanded="false" title="查看全部项目线">更多…</button>`
    : '';
  const ocrTag = (pending.preview?.vision_used || pending.preview?.ocr_used)
    ? `<span class="bot-rt-meta-tag" title="${_botEsc(pending.preview?.vision_used ? '已结合项目上下文与图片快速判别' : '已执行图片 OCR 识别')}">已识图</span>`
    : '';
  return `<section class="bot-route-choice-dock${pending.paused ? ' is-paused' : ''}" data-rt-id="${_botEsc(pending.id)}" aria-label="确认所属项目">
    <div class="bot-rt-head">
      <div class="bot-rt-head-l">
        <span class="bot-rt-ico-wrap" aria-hidden="true">${compassSvg}</span>
        <span class="bot-rt-title">确认所属项目</span>
        ${ocrTag}
        <span class="bot-rt-reason" title="${_botEsc(reason)}">${_botEsc(reason)}</span>
      </div>
      <div class="bot-rt-head-r">
        <button type="button" class="bot-rt-countdown" data-cmd="botroutetogglepause" data-bot-rt-countdown="1" title="悬停或点击可暂停/继续倒计时">${pending.paused ? `已暂停 · 默认「${_botEsc(defName)}」` : `${rem}s 后默认「${_botEsc(defName)}」`}</button>
        <button type="button" class="bot-rt-close" data-cmd="botroutecancel" title="取消派发并还原草稿 (Esc)" aria-label="取消派发">${closeSvg}</button>
      </div>
    </div>
    <div class="bot-rt-opts">${btnsHtml}${moreBtn}</div>
    <div class="bot-rt-bar" aria-hidden="true"><span class="bot-rt-bar-fill" data-bot-rt-bar="1"></span></div>
  </section>`;
}

function openBotRouteChoice(payload) {
  _clearBotRouteChoiceTimer();
  const preview = payload?.preview || {};
  const allLines = (typeof data !== 'undefined' && Array.isArray(data?.lines)) ? data.lines : [];
  let cands = Array.isArray(preview.candidates) ? preview.candidates.filter(c => c && c.line) : [];
  const defaultLine = String(preview.default_line || preview.line || cands[0]?.line || 'personal');
  const defaultLineName = String(preview.default_line_name || preview.line_name || _botLineNameById(defaultLine) || '个人工作');
  if (!cands.length) {
    cands = allLines.slice(0, 5).map(l => ({
      line: String(l.id || ''),
      line_name: String(l.name || l.id || ''),
      reason: String(l.id) === defaultLine ? '默认兜底' : '',
      is_default: String(l.id) === defaultLine,
    }));
  }
  const totalSec = Math.max(3, Math.min(30, Number(preview.auto_confirm_sec || 10)));
  botState.pendingRouteChoice = {
    id: 'rt-' + Date.now(),
    rawText: String(payload?.rawText || ''),
    opts: payload?.opts || {},
    preview,
    defaultLine,
    defaultLineName,
    candidates: cands,
    reason: String(preview.confirm_reason || preview.reason || '拿不太准归哪个项目，帮我点一下吧'),
    totalSec,
    remainSec: totalSec,
    paused: false,
    isBotMatterChat: Boolean(payload?.isBotMatterChat),
    prevBotThread: payload?.prevBotThread || null,
    prevAgentAtts: Array.isArray(payload?.prevAgentAtts) ? [...payload.prevAgentAtts] : [],
    prevCtxItems: Array.isArray(payload?.prevCtxItems) ? [...payload.prevCtxItems] : [],
    prevDraftText: String(payload?.prevDraftText || ''),
    agentScopeKey: String(payload?.agentScopeKey || ''),
  };
  _botRouteChoiceTimer = setInterval(() => {
    const cur = botState.pendingRouteChoice;
    if (!cur) {
      _clearBotRouteChoiceTimer();
      return;
    }
    if (cur.paused) return;
    cur.remainSec = Math.max(0, Number(cur.remainSec || 0) - 1);
    _syncBotRouteChoiceDom();
    if (cur.remainSec <= 0) {
      resolveBotRouteChoice(cur.defaultLine, { byCountdown: true });
    }
  }, 1000);
  if (typeof render === 'function') render();
  requestAnimationFrame(() => _syncBotRouteChoiceDom());
}

function pauseBotRouteChoice(paused) {
  const cur = botState.pendingRouteChoice;
  if (!cur) return;
  cur.paused = Boolean(paused);
  _syncBotRouteChoiceDom();
}

function cancelBotRouteChoice() {
  const cur = botState.pendingRouteChoice;
  _clearBotRouteChoiceTimer();
  botState.pendingRouteChoice = null;
  if (typeof closeApPicker === 'function') closeApPicker();
  if (!cur) {
    if (typeof render === 'function') render();
    return;
  }
  if (cur.isBotMatterChat && botState.activeDetail && cur.prevBotThread) {
    botState.activeDetail = { ...botState.activeDetail, thread: cur.prevBotThread };
    if (typeof activeThread !== 'undefined') activeThread = cur.prevBotThread;
  } else if (cur.prevBotThread) {
    botState.thread = cur.prevBotThread;
    if (typeof activeThread !== 'undefined') activeThread = cur.prevBotThread;
  }
  botState.draftInput = cur.rawText || cur.prevDraftText || '';
  if (cur.agentScopeKey && (cur.agentScopeKey.startsWith('thread:') || cur.agentScopeKey.startsWith('bot:')) && cur.rawText && typeof saveAgentScopeDraft === 'function') {
    saveAgentScopeDraft(cur.agentScopeKey, cur.rawText);
  }
  if (cur.prevAgentAtts.length && typeof getComposerAttBucket === 'function') {
    const b = getComposerAttBucket('agent', cur.agentScopeKey);
    b.items = [...cur.prevAgentAtts];
    b.updatedAt = Date.now();
    if (typeof persistComposerAttBuckets === 'function') persistComposerAttBuckets();
  }
  if (cur.prevCtxItems.length && typeof getComposerCtxBucket === 'function') {
    const cb = getComposerCtxBucket('agent', cur.agentScopeKey);
    cb.items = [...cur.prevCtxItems];
    cb.updatedAt = Date.now();
    if (typeof persistComposerCtxBuckets === 'function') persistComposerCtxBuckets();
  }
  if (typeof render === 'function') render();
  requestAnimationFrame(() => {
    const inp = document.getElementById('agentInput');
    if (inp) {
      if (!inp.value && cur.rawText) inp.value = cur.rawText;
      if (typeof syncComposerTextareaHeight === 'function') syncComposerTextareaHeight(inp, { keepScrollPinned: false });
      inp.focus();
    }
  });
}

function resolveBotRouteChoice(chosenLine, { byCountdown = false } = {}) {
  const cur = botState.pendingRouteChoice;
  if (!cur) return;
  _clearBotRouteChoiceTimer();
  botState.pendingRouteChoice = null;
  if (typeof closeApPicker === 'function') closeApPicker();
  const targetId = String(chosenLine || cur.defaultLine || 'personal').trim();
  const targetName = _botLineNameById(targetId) || cur.defaultLineName || targetId;
  const userPicked = !byCountdown;
  const basePreview = (cur.preview && typeof cur.preview === 'object') ? cur.preview : {};
  const confirmedRouting = {
    ...basePreview,
    line: targetId,
    line_name: targetName,
    level: userPicked ? 'explicit' : (basePreview.level || 'low'),
    auto_assigned: targetId !== 'personal',
    matched_specifically: userPicked ? true : Boolean(basePreview.matched_specifically),
    needs_confirmation: false,
    auto_confirm_sec: 0,
    confirmed_by: byCountdown ? 'countdown' : 'user',
    reason: userPicked
      ? `已手动确认所属项目「${targetName}」`
      : `${basePreview.reason || `默认派发至「${targetName}」`}（10s 倒计时自动确认）`,
    ...(userPicked && cur.defaultLine && targetId !== cur.defaultLine
      ? { user_selected_from: cur.defaultLine }
      : {}),
  };
  if (typeof render === 'function') render();
  if (typeof dispatchNewSessionTask === 'function') {
    dispatchNewSessionTask(cur.rawText, {
      ...(cur.opts || {}),
      attachments: cur.prevAgentAtts,
      _ctxItems: cur.prevCtxItems,
      _confirmedRouting: confirmedRouting,
      _skipOptimisticAppend: true,
      _prevBotThread: cur.prevBotThread,
    });
  }
}

// ── Bottom Dots Single-Line Pill Composer Dock ───────────────────────────────

function _renderPillComposerDockHtml(ctx = {}) {
  const mode = ctx.mode || 'global';
  const mat = ctx.matter || null;
  const nd = ctx.node || null;
  const activeBot = ctx.activeBot || _getActiveBotMember();

  let aboveFocusChipHtml = '';
  let inlineFocusChipHtml = '';
  let placeholder = activeBot && !activeBot.is_master
    ? `给 ${activeBot.name} 发消息…（P0 单线高优，${activeBot.ctx_mode === 'rw' ? '每轮自动提炼回写共享层' : '只读共享层'}）`
    : `直接和 ${activeBot?.name || 'Veeco Bot'} 聊天，或交办任何新任务…`;

  let pinnedFollowupTask = null;
  if (mode === 'global' && botState.followupTaskId) {
    pinnedFollowupTask = _botResolveFollowupTargetTask(botState.followupTaskId);
    if (!pinnedFollowupTask) {
      botState.followupTaskId = '';
      _botSaveMemberViewPref(activeBot?.id || botState.activeBotId);
    }
  }

  if (mode === 'node' && nd) {
    const isBlk = nd.status === 'blocked' || nd.status === 'failed';
    const glyph = _botStatusGlyphHtml(isBlk ? 'blocked' : nd.status);
    inlineFocusChipHtml = `<span class="bot-inline-node-pill${isBlk ? ' is-danger' : ''}"><span class="bot-inline-node-lbl">${glyph}<span>${_botEsc(nd.slug || nd.title)}</span></span><button type="button" class="bot-chip-x" data-cmd="botdagswitchglobal" aria-label="切换为整条事项全局调度" title="点 × 切换为整条事项全局调度（Bot）">×</button></span>`;
    placeholder = isBlk
      ? '修改催办对象、补充说明，或说「先跳过白名单」…'
      : '直接插话，例如「第 4 条用例加测弱网 3G」…';
  } else if (mode === 'matter_global' && mat) {
    const backNodeBtn = nd
      ? `<button type="button" class="bot-dag-back-node-btn" data-cmd="botdagswitchnode" data-node="${_botEsc(nd.id)}">切回直连「${_botEsc(nd.slug || nd.title)}」</button>`
      : '';
    aboveFocusChipHtml = `<span class="bot-above-focus-chip is-dag-global">↳ 整条事项全局调度（Bot）${backNodeBtn}</span>`;
    placeholder = '围绕整条事项发全局调度指令，例如调整分支、追加子任务或汇总整体进度…';
  } else if (mode === 'matter' && mat) {
    aboveFocusChipHtml = `<span class="bot-above-focus-chip">↳ 聚焦：${_botEsc(mat.title)}<button type="button" class="bot-chip-x" data-cmd="botclearmatterfocus" aria-label="取消聚焦并回到自由对话">×</button></span>`;
    placeholder = '围绕当前事项发消息，发截图或提问题会自动建任务…';
  } else if (mode === 'rules') {
    placeholder = '直接说新规则或修正意见，例如「以后把周报通知静默」或「回同事直接给结论」…';
  } else if (mode === 'global' && pinnedFollowupTask) {
    const fTitle = String(pinnedFollowupTask.title || pinnedFollowupTask.id || '').trim();
    const fLineName = _botLineNameById(pinnedFollowupTask.line);
    const fBusy = pinnedFollowupTask.status === 'running' || pinnedFollowupTask.status === 'publishing' || pinnedFollowupTask.status === 'queued';
    const fModeTag = fBusy ? '<span class="bot-followup-target-badge">执行中 · 排入下轮</span>' : '';
    const fLineTag = fLineName ? `<span class="bot-followup-target-line">${_botEsc(fLineName)}</span>` : '';
    aboveFocusChipHtml = `<span class="bot-followup-target-chip" data-followup-task-id="${_botEsc(pinnedFollowupTask.id)}" title="定向追问该任务（跳过智能调度），点 × 或按 Esc 取消">${_botReplyIcoSvg('bot-followup-target-ico')}<span class="bot-followup-target-lbl">追问任务</span><span class="bot-followup-target-title">${_botEsc(fTitle)}</span>${fLineTag}${fModeTag}<button type="button" class="bot-chip-x" data-cmd="botclearfollowuptarget" aria-label="取消定向追问">×</button></span>`;
    placeholder = fBusy
      ? `直接排入「${fTitle.slice(0, 22)}${fTitle.length > 22 ? '…' : ''}」下一轮队列（可贴图/文件，按 Esc 取消）…`
      : `直接追问「${fTitle.slice(0, 22)}${fTitle.length > 22 ? '…' : ''}」（跳过智能调度，按 Esc 取消）…`;
  } else if (mode === 'global' && botState.line && !botState.softLinePrefDismissed && (!activeBot || activeBot.is_master || !activeBot.line)) {
    const softLineName = _botLineNameById(botState.line);
    if (softLineName) {
      aboveFocusChipHtml = `<span class="bot-soft-line-chip" title="已联动右侧看板筛选为新任务默认项目，点 × 取消联动">${_botFolderIcoSvg('bot-soft-line-ico')}<span>默认项目：${_botEsc(softLineName)}</span><button type="button" class="bot-chip-x" data-cmd="botdismisssoftline" aria-label="取消默认项目偏好">×</button></span>`;
    }
  }

  const botTh = botState.memberThreads[activeBot?.id || 'master'] || botState.thread;
  const effGlobalLine = (!activeBot || activeBot.is_master || !activeBot.line)
    ? ((botState.line && !botState.softLinePrefDismissed) ? botState.line : '')
    : (activeBot.line || '');
  const th = (mat && botState.activeDetail?.thread) ? botState.activeDetail.thread : (botTh || { id: '', line: effGlobalLine, title: activeBot?.name || 'Veeco Bot', messages: [] });
  const composerHtml = typeof renderStandardAgentComposerHtml === 'function'
    ? renderStandardAgentComposerHtml({
      isBot: true,
      variant: 'pill',
      thread: th,
      matterId: mat?.id || '',
      targetLine: pinnedFollowupTask?.line || mat?.line || effGlobalLine,
      inputPlaceholder: placeholder,
      aboveFocusChipHtml,
      inlineFocusChipHtml,
      botExecKey: mode === 'rules' ? '' : (mat ? 'matter:' + mat.id : 'thread:' + (activeBot?.id || th.id || 'active')),
    })
    : '';

  const quickConfirmHtml = ctx.quickConfirmHtml || '';
  const routeChoiceHtml = mode === 'rules' ? '' : _renderBotRouteChoiceDockHtml();
  return `<div class="bot-v4-composer-dock"><div class="composer-inner">${routeChoiceHtml}${quickConfirmHtml}${composerHtml}</div></div>`;
}

// ── Calm In-Place DOM Patcher for Veeco Bot v4 ───────────────────────────────
// Preserves running spinner SVGs (.bg-st-ico.is-running), DAG CSSOM transforms,
// open pickers, scroll positions, and composer focus across polls & SSE updates.

const _BOT_STRUCT_CLASSES = [
  'bot-mob-backdrop', 'bot-group-rail', 'bot-group-pinned', 'bot-group-list', 'bot-group-foot', 'bot-status-pip', 'bot-shortcut-badge',
  'bot-v4-rail', 'bot-v4-rail-top', 'bot-v4-line-shell',
  'bot-v4-brand-badge', 'bot-v4-line-wrap', 'bot-v4-rail-tools',
  'bot-rp-pulse-grp', 'bot-rp-pulse-list',
  'bot-v4-search-row', 'bot-v4-search-box', 'bot-search-meta-bar', 'bot-search-filters', 'bot-search-results', 'bot-search-empty', 'bot-cd-bar', 'bot-v4-filter-bar', 'bot-v4-inbox-bar',
  'bot-v4-list-scroll', 'bot-v4-empty-list', 'bot-v4-rail-foot',
  'bot-v4-grp-head', 'bot-v4-grp-right', 'bot-v4-grp-cnt', 'bot-v4-grp-list',
  'bot-completed-timeline', 'bot-completed-bucket', 'bot-completed-bucket-head', 'bot-completed-bucket-list',
  'bot-matter-row', 'bot-matter-main', 'bot-tree-children', 'bot-tree-stage-children',
  'bot-row-glyph', 'bot-row-live-ico', 'bot-row-body', 'bot-row-top-line', 'bot-row-title', 'bot-row-meta', 'bot-row-proj', 'bot-tree-step',
  'bot-v4-main', 'bot-v4-topbar', 'bot-v4-top-left', 'bot-v4-top-right', 'bot-single-strategy-strip', 'bot-single-followups', 'bot-single-user-turn', 'bot-single-delivery-flow', 'bot-single-footer', 'bot-worked-fold', 'bot-worked-body',
  'bot-ctx-panel', 'bot-ctx-drawer', 'bot-ctx-drawer-grid',
  'bot-ov-stage', 'bot-ov-grid', 'bot-cross-card',
  'bot-create-backdrop', 'bot-create-modal',
  'bot-v4-stream-scroll', 'bot-v4-stream-inner', 'bot-v4-composer-dock',
  'bot-history-top', 'bot-session-divider', 'bot-session-current',
  'bg-canvas-shell', 'bg-collapsed-strip', 'bg-left-rail', 'bg-legend-popover',
  'bg-topbar', 'bg-topbar-left', 'bg-filter-pills', 'bg-stage-viewport',
  'bg-stage-world', 'bg-swimlanes-layer', 'bg-edges-svg', 'bg-nodes-layer',
  'bg-minimap', 'bg-mm-frame', 'bg-mm-grid', 'bg-mm-count',
  'bg-pano-ticker', 'bg-pano-ticker-left', 'bg-pano-ticker-actions',
  'bg-ticker-slug', 'bg-ticker-line', 'bg-node-row1', 'bg-node-row2',
  'bg-glyph', 'bg-node-title', 'bg-node-sub', 'bg-node-right',
  'bot-node-status-bar', 'bot-node-status-left', 'bot-node-status-pill', 'bot-node-health-pill', 'bot-node-ctx-strip', 'bot-ctx-caret', 'bot-node-summary-sec',
  'bot-node-milestones', 'bot-milestone-glyph', 'bot-live-step-glyph', 'bot-node-result-sec', 'bot-node-result-body',
  'bot-node-logs-box', 'bot-node-logs-toggle', 'bot-node-logs-left', 'bot-node-logs-ico', 'bot-node-logs-right', 'bot-node-logs-hint', 'bot-node-logs-body',
  'bot-node-brief-row', 'bot-node-term-rail',
  'bot-node-term-head', 'bot-node-term-box', 'bot-unblock-bar', 'bot-live-cursor',
];

const _BOT_PRESERVE_STYLE_SEL = '[data-graph-host], .bg-stage-world, .bg-swimlane, .bg-node, textarea, [data-bot-mascot-color]';
const _BOT_RUNTIME_ATTRS = new Set(['data-pan-bound', 'data-bot-bound', 'data-bot-key-bound']);

function _botElKey(el) {
  if (!el || el.nodeType !== 1) return '';
  if (el.dataset?.botKey) return 'bk:' + el.dataset.botKey;
  if (el.dataset?.nodeId) return 'bgnode:' + el.dataset.nodeId;
  if (el.dataset?.stageCol !== undefined) return 'bglane:' + el.dataset.stageCol;
  if (el.id) return 'id:' + el.id;
  if (el.classList.contains('bg-st-ico')) {
    return 'bgst:' + (el.classList.contains('is-running') ? 'running' : (el.getAttribute('class') || ''));
  }
  if (el.classList.contains('a2ui-live-glyph')) {
    return 'a2ui-live:' + (el.dataset?.glyph || 'live');
  }
  if (el.classList.contains('bot-sem-ico')) {
    return 'botsem:' + (el.dataset?.glyph || 'sem');
  }
  if (el.classList.contains('select-pill') && el.classList.contains('is-custom-picker')) {
    const sel = el.querySelector('select');
    if (sel?.id) return 'picker:' + sel.id;
  }
  if (el.tagName === 'BUTTON' && el.dataset?.cmd) {
    return 'btn:' + el.dataset.cmd + ':' + (el.dataset.matter || '') + ':' + (el.dataset.action || el.dataset.node || el.dataset.key || el.dataset.stage || el.dataset.filter || el.dataset.mode || '');
  }
  if (el.classList.contains('bot-v4-stream-scroll') && el.dataset?.scrollScope) {
    return 'botscroll:' + el.dataset.scrollScope;
  }
  for (const cls of _BOT_STRUCT_CLASSES) {
    if (el.classList.contains(cls)) return 'c:' + cls;
  }
  return '';
}

function _botAssignChildKeys(children) {
  const seen = new Map();
  return children.map((el, i) => {
    const base = _botElKey(el) || ('pos:' + el.tagName + '#' + i);
    const cnt = (seen.get(base) || 0) + 1;
    seen.set(base, cnt);
    return cnt === 1 ? base : `${base}#${cnt}`;
  });
}

function _botSyncAttrsCalm(curEl, nextEl) {
  const keepStyle = curEl.matches?.(_BOT_PRESERVE_STYLE_SEL);
  const keepExpanded = (curEl.hasAttribute('data-picker-trigger') || curEl.classList.contains('bot-v4-filter-btn')) && curEl.getAttribute('aria-expanded') === 'true' && Boolean(document.getElementById('apPopover'));
  const nextNames = new Set();
  for (const attr of Array.from(nextEl.attributes)) {
    if (attr.name === 'style' && keepStyle) continue;
    nextNames.add(attr.name);
    let val = attr.value;
    if (attr.name === 'aria-expanded' && keepExpanded) val = 'true';
    if (curEl.getAttribute(attr.name) !== val) curEl.setAttribute(attr.name, val);
  }
  for (const attr of Array.from(curEl.attributes)) {
    if (attr.name === 'style' && keepStyle) continue;
    if (_BOT_RUNTIME_ATTRS.has(attr.name)) continue;
    if (!nextNames.has(attr.name)) curEl.removeAttribute(attr.name);
  }
}

function _botSyncPickerInPlace(curWrap, nextWrap) {
  _botSyncAttrsCalm(curWrap, nextWrap);
  const curSel = curWrap.querySelector('select');
  const nextSel = nextWrap.querySelector('select');
  if (curSel && nextSel) {
    const nextOptsHtml = nextSel.innerHTML;
    const nextSelected = nextSel.querySelector('option[selected]')?.value ?? nextSel.value;
    if (curSel._lastOptsHtml !== nextOptsHtml) {
      const prevVal = curSel.value;
      curSel.innerHTML = nextOptsHtml;
      curSel._lastOptsHtml = nextOptsHtml;
      const targetVal = nextSelected !== undefined ? nextSelected : prevVal;
      if (curSel.value !== targetVal) curSel.value = targetVal;
    } else if (nextSelected !== undefined && curSel.value !== nextSelected) {
      curSel.value = nextSelected;
    }
    _botSyncAttrsCalm(curSel, nextSel);
    if (typeof syncApPickerButton === 'function') syncApPickerButton(curSel);
  }
  const curBtn = curWrap.querySelector('.ap-picker-btn');
  const nextBtn = nextWrap.querySelector('.ap-picker-btn');
  if (curBtn && nextBtn) _botSyncAttrsCalm(curBtn, nextBtn);
}

function _botHasMixedDirectText(el) {
  if (!el || !el.childElementCount) return false;
  for (const n of Array.from(el.childNodes)) {
    if (n.nodeType === 3 && n.nodeValue && n.nodeValue.trim()) return true;
  }
  return false;
}

function _botPatchChildrenInPlace(curParent, nextParent, ctx) {
  const curChildren = Array.from(curParent.children);
  const nextChildren = Array.from(nextParent.children);
  const curKeys = _botAssignChildKeys(curChildren);
  const nextKeys = _botAssignChildKeys(nextChildren);
  const nextKeySet = new Set(nextKeys);
  const curByKey = new Map();
  for (let i = 0; i < curChildren.length; i++) {
    if (!nextKeySet.has(curKeys[i])) curChildren[i].remove();
    else curByKey.set(curKeys[i], curChildren[i]);
  }
  for (let i = 0; i < nextChildren.length; i++) {
    const key = nextKeys[i];
    const nextCh = nextChildren[i];
    const curCh = curByKey.get(key) || null;
    if (curCh && curCh.namespaceURI === nextCh.namespaceURI && curCh.tagName === nextCh.tagName) {
      const liveNode = _botPatchElInPlace(curCh, nextCh, ctx);
      const ref = curParent.children[i] || null;
      if (liveNode && ref !== liveNode) curParent.insertBefore(liveNode, ref);
    } else {
      if (curCh) curCh.remove();
      const cloned = nextCh.cloneNode(true);
      if (cloned.classList?.contains('bot-v4-composer-dock')) {
        cloned._botDockTemplateHtml = nextCh.innerHTML;
      }
      curParent.insertBefore(cloned, curParent.children[i] || null);
      if (cloned.matches?.('[data-graph-host], .bg-node, .bg-swimlane')) ctx.graphDirty = true;
    }
  }
  while (curParent.children.length > nextChildren.length) {
    curParent.lastElementChild.remove();
  }
}

function _botPatchElInPlace(curEl, nextEl, ctx) {
  if (curEl.classList.contains('bg-edges-svg')) return curEl;
  if (curEl.classList.contains('ap-resize-handle') && nextEl.classList.contains('ap-resize-handle')) {
    return curEl;
  }
  if (curEl.classList.contains('bg-st-ico') && curEl.getAttribute('class') === nextEl.getAttribute('class')) {
    return curEl;
  }
  if ((curEl.classList.contains('a2ui-live-glyph') || curEl.classList.contains('a2ui-code-glyph') || curEl.classList.contains('bot-sem-ico'))
      && curEl.getAttribute('class') === nextEl.getAttribute('class')) {
    return curEl;
  }
  if (curEl.classList.contains('bot-live-cursor') && nextEl.classList.contains('bot-live-cursor')) {
    return curEl;
  }
  if (curEl.classList.contains('bot-thinking-avatar-wrap') && nextEl.classList.contains('bot-thinking-avatar-wrap')) {
    const curAv = curEl.querySelector('.bot-closeup-avatar, .bot-drawn-avatar, .bot-clay-avatar, svg');
    const nextAv = nextEl.querySelector('.bot-closeup-avatar, .bot-drawn-avatar, .bot-clay-avatar, svg');
    if (curAv && nextAv
        && curAv.className === nextAv.className
        && curAv.dataset?.botShape === nextAv.dataset?.botShape
        && curAv.dataset?.botMascotColor === nextAv.dataset?.botMascotColor) {
      return curEl;
    }
  }
  if (curEl.classList.contains('bot-thinking-dots') && nextEl.classList.contains('bot-thinking-dots')) {
    return curEl;
  }
  if (curEl.classList.contains('bot-closeup-avatar') && nextEl.classList.contains('bot-closeup-avatar')
      && curEl.className === nextEl.className
      && curEl.dataset?.botShape === nextEl.dataset?.botShape
      && curEl.dataset?.botMascotColor === nextEl.dataset?.botMascotColor
      && curEl.querySelector('source')?.getAttribute('srcset') === nextEl.querySelector('source')?.getAttribute('srcset')
      && curEl.querySelector('img')?.getAttribute('src') === nextEl.querySelector('img')?.getAttribute('src')) {
    return curEl;
  }
  if ((curEl.classList.contains('bot-drawn-avatar') || curEl.classList.contains('bot-clay-avatar'))
      && curEl.className === nextEl.className
      && curEl.dataset?.botMascotColor === nextEl.dataset?.botMascotColor) {
    return curEl;
  }
  if (curEl.classList.contains('select-pill') && curEl.classList.contains('is-custom-picker')
      && nextEl.classList.contains('select-pill') && nextEl.classList.contains('is-custom-picker')) {
    _botSyncPickerInPlace(curEl, nextEl);
    return curEl;
  }
  if (curEl.id === 'sessionLiveDraft' && nextEl.id === 'sessionLiveDraft'
      && ctx.quietPoll
      && curEl.dataset?.streamTid && curEl.dataset.streamTid === nextEl.dataset?.streamTid
      && typeof _taskStreamES !== 'undefined' && _taskStreamES && _taskStreamES.readyState !== 2
      && typeof _taskStreamTid !== 'undefined' && _taskStreamTid === curEl.dataset.streamTid) {
    return curEl;
  }
  if (curEl.tagName === 'DETAILS' && nextEl.tagName === 'DETAILS'
      && curEl.dataset?.a2uiWorkedKey && curEl.dataset.a2uiWorkedKey === nextEl.dataset?.a2uiWorkedKey) {
    const wasOpen = curEl.open;
    _botSyncAttrsCalm(curEl, nextEl);
    curEl.open = wasOpen;
    _botPatchChildrenInPlace(curEl, nextEl, ctx);
    return curEl;
  }
  if (curEl.classList.contains('session-composer') && nextEl.classList.contains('session-composer')) {
    const nextHtml = nextEl.innerHTML;
    const activeEl = document.activeElement;
    const dockFocused = Boolean(activeEl && curEl.contains(activeEl));
    const hasOpenPop = Boolean(
      document.getElementById('apPopover')
      || document.getElementById('apAtPopover')
      || document.getElementById('apModelParamsPopover')
      || document.getElementById('apAgentPlusMenu')
      || document.getElementById('apGitBranchPopover')
    );
    const curForm = curEl.querySelector('#sessionFollowupForm, #officeComposerForm');
    const nextForm = nextEl.querySelector('#sessionFollowupForm, #officeComposerForm');
    const curTid = curForm?.dataset?.originTask || curForm?.dataset?.taskId || '';
    const nextTid = nextForm?.dataset?.originTask || nextForm?.dataset?.taskId || '';
    const sameForm = Boolean(curForm && nextForm && curForm.id === nextForm.id && curTid === nextTid);
    const curHasQa = Boolean(curEl.querySelector('.ap-qa-card'));
    const nextHasQa = Boolean(nextEl.querySelector('.ap-qa-card'));
    if (curEl._botDockTemplateHtml === nextHtml && curHasQa === nextHasQa) {
      ctx.composerPreserved = true;
      return curEl;
    }
    if ((dockFocused || hasOpenPop) && sameForm && curHasQa === nextHasQa && ctx.quietPoll) {
      ctx.composerPreserved = true;
      return curEl;
    }
    _botSyncAttrsCalm(curEl, nextEl);
    curEl._botDockTemplateHtml = nextHtml;
    curEl.innerHTML = nextHtml;
    return curEl;
  }
  if (curEl.classList.contains('bot-v4-composer-dock') && nextEl.classList.contains('bot-v4-composer-dock')) {
    const nextHtml = nextEl.innerHTML;
    const activeEl = document.activeElement;
    const dockFocused = Boolean(activeEl && curEl.contains(activeEl));
    const hasOpenPop = Boolean(
      document.getElementById('apPopover')
      || document.getElementById('apAtPopover')
      || document.getElementById('apModelParamsPopover')
      || document.getElementById('apAgentPlusMenu')
      || document.getElementById('apGitBranchPopover')
    );
    const curTa = curEl.querySelector('#agentInput');
    const nextTa = nextEl.querySelector('#agentInput');
    const sameScope = Boolean(curTa && nextTa && (curTa.dataset.draftScope || '') === (nextTa.dataset.draftScope || ''));
    const curRtId = curEl.querySelector('.bot-route-choice-dock')?.dataset?.rtId || '';
    const nextRtId = nextEl.querySelector('.bot-route-choice-dock')?.dataset?.rtId || '';
    const sameRtState = curRtId === nextRtId;
    if (curEl._botDockTemplateHtml === nextHtml && sameRtState) {
      if (curRtId) _syncBotRouteChoiceDom(curEl);
      ctx.composerPreserved = true;
      return curEl;
    }
    if ((dockFocused || hasOpenPop) && sameScope && sameRtState && ctx.quietPoll) {
      if (curTa.placeholder !== nextTa.placeholder) curTa.placeholder = nextTa.placeholder;
      if (curRtId) _syncBotRouteChoiceDom(curEl);
      ctx.composerPreserved = true;
      return curEl;
    }
    curEl._botDockTemplateHtml = nextHtml;
    curEl.innerHTML = nextHtml;
    return curEl;
  }
  if (curEl.dataset?.graphHost && nextEl.dataset?.graphHost) {
    if (curEl.dataset.graphHost !== nextEl.dataset.graphHost || curEl.dataset.matter !== nextEl.dataset.matter) {
      const cloned = nextEl.cloneNode(true);
      curEl.replaceWith(cloned);
      ctx.graphDirty = true;
      return cloned;
    }
    if (curEl.dataset.focus !== nextEl.dataset.focus) ctx.graphDirty = true;
  }
  if (curEl.tagName === 'INPUT' && nextEl.tagName === 'INPUT') {
    const isFocused = document.activeElement === curEl;
    _botSyncAttrsCalm(curEl, nextEl);
    if (!isFocused) {
      const nextVal = nextEl.getAttribute('value') ?? '';
      if (curEl.value !== nextVal) curEl.value = nextVal;
    }
    return curEl;
  }
  const canFastSkip = (
    curEl.tagName !== 'INPUT'
    && curEl.tagName !== 'TEXTAREA'
    && curEl.tagName !== 'SELECT'
    && curEl.id !== 'sessionLiveDraft'
    && !curEl.hasAttribute('style')
    && !curEl.querySelector?.('[style], .bg-edges-svg, .select-pill.is-custom-picker, .bot-v4-composer-dock, .session-composer, #sessionLiveDraft, details[data-a2ui-worked-key], input, textarea')
  );
  if (canFastSkip && curEl.outerHTML === nextEl.outerHTML) {
    return curEl;
  }
  if (curEl.namespaceURI !== nextEl.namespaceURI || curEl.tagName !== nextEl.tagName || curEl.namespaceURI !== 'http://www.w3.org/1999/xhtml') {
    const cloned = nextEl.cloneNode(true);
    curEl.replaceWith(cloned);
    return cloned;
  }
  const prevNodeClass = curEl.classList.contains('bg-node') ? curEl.className : null;
  _botSyncAttrsCalm(curEl, nextEl);
  if (prevNodeClass !== null && curEl.className !== prevNodeClass) ctx.graphDirty = true;
  if (curEl.childElementCount === 0 && nextEl.childElementCount === 0) {
    if (curEl.textContent !== nextEl.textContent) curEl.textContent = nextEl.textContent;
    return curEl;
  }
  if (
    curEl.childElementCount === 0
    || nextEl.childElementCount === 0
    || _botHasMixedDirectText(curEl)
    || _botHasMixedDirectText(nextEl)
  ) {
    if (curEl.innerHTML !== nextEl.innerHTML) curEl.innerHTML = nextEl.innerHTML;
    return curEl;
  }
  _botPatchChildrenInPlace(curEl, nextEl, ctx);
  return curEl;
}

function tryPatchBotViewInPlace(rootEl, bodyHtml, opts = {}) {
  if (typeof document === 'undefined' || !rootEl || !bodyHtml) return null;
  const curShell = rootEl.querySelector(':scope > .bot-workspace.bot-v4-shell[data-bot-v4="1"]');
  if (!curShell) return null;
  const tpl = document.createElement('template');
  tpl.innerHTML = bodyHtml;
  const nextShell = tpl.content.querySelector('.bot-workspace.bot-v4-shell[data-bot-v4="1"]');
  if (!nextShell) return null;
  const ctx = {
    quietPoll: Boolean(opts?.quietPoll),
    composerPreserved: false,
    graphDirty: false,
  };
  _botSyncAttrsCalm(curShell, nextShell);
  _botPatchChildrenInPlace(curShell, nextShell, ctx);
  return { patched: true, composerPreserved: ctx.composerPreserved, graphDirty: ctx.graphDirty };
}

// ── Main Entry: botView() & Post-Render Hook ─────────────────────────────────

function botView() {
  if (!botState.loaded && !botState.loading) {
    setTimeout(() => loadBotWorkspace(false), 0);
  }
  const groupRailHtml = _renderBotGroupRailHtml();
  const rightPanelHtml = _renderBotLeftRailHtml();
  const backdropHtml = botState.mobileRailOpen
    ? '<div class="bot-mob-backdrop mobile-only" data-cmd="botmobrailclose" aria-hidden="true"></div>'
    : '';
  let centerHtml = '';
  if (botState.rightMode === 'rules') {
    centerHtml = _renderRulesRightHtml();
  } else if (botState.rightMode === 'overview') {
    centerHtml = _renderBotGroupOverviewHtml();
  } else if (botState.rightMode === 'task') {
    centerHtml = _renderEmbeddedTaskCoreViewHtml();
  } else if (botState.rightMode === 'chat') {
    centerHtml = _renderFreeChatRightHtml();
  } else if (botState.rightMode === 'tracking') {
    centerHtml = _renderTrackingRightHtml();
  } else {
    centerHtml = _renderMatterChatRightHtml();
  }
  const modalHtml = botState.createModalOpen ? _renderBotCreateModalHtml() : '';
  return `<div class="bot-workspace bot-v4-shell is-bot-group-layout" data-bot-v4="1">
    ${backdropHtml}
    ${groupRailHtml}
    ${centerHtml}
    ${rightPanelHtml}
    ${modalHtml}
  </div>`;
}

let _botResizeBound = false;
let _botHistScrollBound = false;
let _botLastNarrow = null;
let _botLastWidePanel = null;

function _botSyncCreateDraftFromDom() {
  const nameInp = document.getElementById('botCreateNameInput');
  const roleInp = document.getElementById('botCreateRoleInput');
  const lineSel = document.getElementById('botCreateLinePicker');
  if (nameInp) botState.createDraft.name = nameInp.value;
  if (roleInp) botState.createDraft.role = roleInp.value;
  if (lineSel) botState.createDraft.line = String(lineSel.value || '');
}

function _syncBotMascotColors(root) {
  root.querySelectorAll('[data-bot-mascot-color]').forEach(el => {
    const hex = el.dataset.botMascotColor;
    if (el.style.getPropertyValue('--bot-mascot-color') !== hex) el.style.setProperty('--bot-mascot-color', hex);
  });
  root.querySelectorAll('.bot-tb-pill[data-bot-mascot-color]').forEach(pill => {
    const host = pill.closest('.tb-crumb, .bot-v4-top-left');
    const hex = pill.dataset.botMascotColor;
    if (host && host.style.getPropertyValue('--bot-mascot-color') !== hex) {
      host.style.setProperty('--bot-mascot-color', hex);
    }
  });
}

function postRenderBotWorkspace(rootEl, opts = {}) {
  const scope = rootEl || document;
  _syncBotMascotColors(scope);
  const titlebar = document.getElementById('appTitlebar');
  if (titlebar) _syncBotMascotColors(titlebar);
  if (!opts?.patchedInPlace) {
    const dock = scope.querySelector?.('.bot-v4-composer-dock');
    if (dock && typeof dock._botDockTemplateHtml !== 'string') {
      dock._botDockTemplateHtml = dock.innerHTML;
    }
  }
  if (typeof syncAllApPickers === 'function') {
    const tb = document.getElementById('appTitlebar');
    if (tb) syncAllApPickers(tb);
    syncAllApPickers(scope);
  }
  const host = scope.querySelector?.('[data-graph-host]');
  if (host && botState.activeDetail?.graph && typeof applyBotGraphGeometry === 'function') {
    applyBotGraphGeometry(host, botState.activeDetail.graph, botState.selectedNodeId);
  }
  const rtDock = scope.querySelector?.('.bot-route-choice-dock') || document.querySelector('.bot-route-choice-dock');
  if (rtDock) {
    _syncBotRouteChoiceDom(scope);
    if (!rtDock.dataset.botRtBound) {
      rtDock.dataset.botRtBound = '1';
      rtDock.addEventListener('pointerenter', () => {
        if (botState.pendingRouteChoice && !botState.pendingRouteChoice._manualPause) {
          pauseBotRouteChoice(true);
        }
      });
      rtDock.addEventListener('pointerleave', () => {
        if (botState.pendingRouteChoice && !botState.pendingRouteChoice._manualPause) {
          pauseBotRouteChoice(false);
        }
      });
    }
  }
  if (!_botRouteChoiceKeyBound && typeof document !== 'undefined') {
    _botRouteChoiceKeyBound = true;
    document.addEventListener('pointerdown', () => {
      if (_botShortcutHintVisible || _botShortcutShowTimer) _setBotShortcutHintVisible(false);
    }, true);
    document.addEventListener('visibilitychange', () => {
      if (document.hidden && (_botShortcutHintVisible || _botShortcutShowTimer)) {
        _setBotShortcutHintVisible(false);
      }
    });
    if (typeof window !== 'undefined') {
      window.addEventListener('blur', () => {
        if (_botShortcutHintVisible || _botShortcutShowTimer) _setBotShortcutHintVisible(false);
      });
    }
    document.addEventListener('keyup', e => {
      if (_isBotShortcutModKeyUp(e) && (_botShortcutHintVisible || _botShortcutShowTimer)) {
        _setBotShortcutHintVisible(false);
      }
    });
    document.addEventListener('keydown', e => {
      if (typeof page !== 'undefined' && page !== 'bot' && page !== 'today') {
        if (_botShortcutHintVisible || _botShortcutShowTimer) _setBotShortcutHintVisible(false);
        return;
      }
      const isIme = Boolean(e.isComposing || e.keyCode === 229 || e.which === 229 || e.key === 'Process' || window.isImeEnter?.(e));
      if (isIme) {
        if (_botShortcutHintVisible || _botShortcutShowTimer) _setBotShortcutHintVisible(false);
        return;
      }
      if (_isBotShortcutModKeyDown(e)) {
        if (_isBotShortcutContextActive()) _scheduleBotShortcutHint();
        return;
      }
      if (_hasBotShortcutPrimaryMod(e)) {
        const digit = _extractBotShortcutDigit(e);
        if (digit >= 1 && digit <= 9) {
          if (!_isBotShortcutContextActive()) {
            if (_botShortcutHintVisible || _botShortcutShowTimer) _setBotShortcutHintVisible(false);
            return;
          }
          e.preventDefault();
          e.stopPropagation();
          if (e.repeat) return;
          if (_botShortcutShowTimer) {
            clearTimeout(_botShortcutShowTimer);
            _botShortcutShowTimer = 0;
          }
          const ordered = _getBotRailOrderedMembers();
          const target = ordered[digit - 1];
          if (target) {
            const keepComposerFocus = document.activeElement?.id === 'agentInput';
            _dismissBotShortcutPopovers();
            if (botState.rightMode !== 'chat' || (botState.activeBotId || 'master') !== target.id) {
              _selectBotMember(target.id, { focusInput: keepComposerFocus });
            }
          } else if (typeof toast === 'function') {
            const maxN = Math.min(9, ordered.length);
            const modLbl = _botShortcutModLabel();
            const prefix = modLbl === '⌘' ? '⌘' : 'Ctrl+';
            toast(maxN > 1 ? `当前共 ${ordered.length} 个 Bot（可用 ${prefix}1–${prefix}${maxN} 切换）` : `当前仅有 1 个 Bot（${prefix}1）`);
          }
          return;
        }
        if (_botShortcutHintVisible || _botShortcutShowTimer) _setBotShortcutHintVisible(false);
        return;
      }
      if (e.metaKey || e.ctrlKey || e.altKey) {
        if (_botShortcutHintVisible || _botShortcutShowTimer) _setBotShortcutHintVisible(false);
        return;
      }
      const pending = botState.pendingRouteChoice;
      const ae = document.activeElement;
      const inEditable = _isBotShortcutBlockedByEditable(e.target);
      const editableNonEmpty = inEditable && String(ae?.value || '').trim().length > 0;
      if (!pending) {
        if (e.key === 'Escape' && botState.followupTaskId && botState.rightMode === 'chat') {
          const hasOverlay = Boolean(
            document.querySelector('dialog[open]')
            || document.getElementById('apPopover')
            || document.getElementById('apAtPopover')
            || document.getElementById('apModelParamsPopover')
            || document.getElementById('apAgentPlusMenu')
            || document.querySelector('.bot-create-modal')
          );
          if (!hasOverlay && (!inEditable || ae.id === 'agentInput')) {
            e.preventDefault();
            clearBotQuickFollowupTarget({ focusInput: ae?.id === 'agentInput' });
          }
        }
        return;
      }
      if (e.key === 'Escape') {
        e.preventDefault();
        cancelBotRouteChoice();
        return;
      }
      if (editableNonEmpty) return;
      if (e.key === 'Enter') {
        e.preventDefault();
        resolveBotRouteChoice(pending.defaultLine, { byCountdown: false });
        return;
      }
      if (/^[1-5]$/.test(e.key)) {
        const idx = Number(e.key) - 1;
        const cand = pending.candidates?.[idx];
        if (cand?.line) {
          e.preventDefault();
          resolveBotRouteChoice(cand.line, { byCountdown: false });
        }
      }
    });
  }
  if (!_botResizeBound && typeof window !== 'undefined') {
    _botResizeBound = true;
    _botLastNarrow = _botIsNarrow();
    _botLastWidePanel = _botIsWidePanelDefault();
    let rTimer = null;
    window.addEventListener('resize', () => {
      if (typeof page === 'undefined' || (page !== 'bot' && page !== 'today')) return;
      const curNarrow = _botIsNarrow();
      const curWide = _botIsWidePanelDefault();
      if (curNarrow !== _botLastNarrow || (botState.rightPanelOpen === null && curWide !== _botLastWidePanel)) {
        _botLastNarrow = curNarrow;
        _botLastWidePanel = curWide;
        if (typeof render === 'function') render();
        return;
      }
      _botLastWidePanel = curWide;
      clearTimeout(rTimer);
      rTimer = setTimeout(() => {
        const h = document.querySelector('[data-graph-host]');
        if (h && botState.activeDetail?.graph && typeof applyBotGraphGeometry === 'function') {
          applyBotGraphGeometry(h, botState.activeDetail.graph, botState.selectedNodeId);
        }
      }, 90);
    }, { passive: true });
  }
  if (!_botHistScrollBound && typeof document !== 'undefined') {
    _botHistScrollBound = true;
    const maybeLoadOlder = sc => {
      if (!sc || botState.rightMode !== 'chat') return;
      if (typeof page !== 'undefined' && page !== 'bot' && page !== 'today') return;
      const bid = String(botState.activeBotId || 'master').trim() || 'master';
      if ((sc.dataset?.chatScrollKey || '') !== `bot:${bid}`) return;
      const hist = botState.memberHistory[bid];
      if (!hist || !hist.hasMore || hist.loading) return;
      if (sc.scrollTop <= 160) {
        _loadBotHistoryPage(bid, { initial: false });
      }
    };
    document.addEventListener('scroll', e => {
      const sc = e.target;
      if (!sc || typeof sc.matches !== 'function') return;
      if (!sc.matches('.bot-v4-stream-scroll[data-chat-scroll="1"]')) return;
      if (typeof _chatProgrammaticScrollUntil !== 'undefined' && Date.now() < _chatProgrammaticScrollUntil) {
        const t = typeof _chatProgrammaticTarget !== 'undefined' ? _chatProgrammaticTarget : null;
        const distFromBottom = sc.scrollHeight - sc.scrollTop - sc.clientHeight;
        const matchesTarget = !t
          ? distFromBottom <= 28
          : ((!t.el || t.el === sc) && (t.toBottom ? distFromBottom <= 28 : (typeof t.top === 'number' && Math.abs(sc.scrollTop - t.top) <= 8)));
        if (matchesTarget) return;
      }
      maybeLoadOlder(sc);
    }, true);
    document.addEventListener('wheel', e => {
      if (e.deltaY >= -2) return;
      const sc = e.target?.closest?.('.bot-v4-stream-scroll[data-chat-scroll="1"]');
      if (!sc || sc.scrollTop > 160) return;
      maybeLoadOlder(sc);
    }, { passive: true });
  }
  const botRail = document.querySelector('.bot-group-rail');
  if (botRail && !botRail.dataset.botCtxBound) {
    botRail.dataset.botCtxBound = '1';
    botRail.addEventListener('contextmenu', e => {
      const btn = e.target.closest?.('.bot-avatar-btn[data-key]');
      if (!btn) return;
      e.preventDefault();
      handleBotCommand('botgroupeditmodal', btn.dataset.key || '', btn);
    });
  }
  // Bind inline ignore-with-note input
  const ignoreInp = document.getElementById('botIgnoreNoteInput');
  if (ignoreInp && !ignoreInp.dataset.botBound) {
    ignoreInp.dataset.botBound = '1';
    ignoreInp.addEventListener('input', () => {
      botState.ignoreNoteText = ignoreInp.value;
      if (botState.ignoreNotePreset && !String(ignoreInp.value || '').includes(botState.ignoreNotePreset)) {
        botState.ignoreNotePreset = '';
        document.querySelectorAll('.bot-ignore-chip.is-active').forEach(ch => ch.classList.remove('is-active'));
      }
    });
    ignoreInp.addEventListener('keydown', e => {
      if (e.isComposing) return;
      if (e.key === 'Enter') {
        e.preventDefault();
        handleBotCommand('botignorenotesubmit', '', ignoreInp);
      } else if (e.key === 'Escape') {
        e.preventDefault();
        handleBotCommand('botignorenotecancel', '', ignoreInp);
      }
    });
  }
  // Bind Create/Edit Bot modal inputs
  const cmName = document.getElementById('botCreateNameInput');
  if (cmName && !cmName.dataset.botBound) {
    cmName.dataset.botBound = '1';
    cmName.addEventListener('input', () => {
      botState.createDraft.name = cmName.value;
      const submitBtn = document.querySelector('.bot-cm-submit');
      if (submitBtn) submitBtn.disabled = !String(cmName.value || '').trim();
    });
    cmName.addEventListener('keydown', e => {
      if (e.isComposing) return;
      if (e.key === 'Enter') {
        e.preventDefault();
        if (String(cmName.value || '').trim()) handleBotCommand('botgroupsave', '', null);
      } else if (e.key === 'Escape') {
        e.preventDefault();
        handleBotCommand('botgroupclosemodal', '', null);
      }
    });
  }
  const cmRole = document.getElementById('botCreateRoleInput');
  if (cmRole && !cmRole.dataset.botBound) {
    cmRole.dataset.botBound = '1';
    cmRole.addEventListener('input', () => {
      botState.createDraft.role = cmRole.value;
    });
    cmRole.addEventListener('keydown', e => {
      if (e.isComposing) return;
      if (e.key === 'Enter') {
        e.preventDefault();
        if (String(botState.createDraft.name || '').trim()) handleBotCommand('botgroupsave', '', null);
      } else if (e.key === 'Escape') {
        e.preventDefault();
        handleBotCommand('botgroupclosemodal', '', null);
      }
    });
  }
  const cmLineSel = document.getElementById('botCreateLinePicker');
  if (cmLineSel && !cmLineSel.dataset.botBound) {
    cmLineSel.dataset.botBound = '1';
    cmLineSel.addEventListener('change', () => {
      botState.createDraft.line = String(cmLineSel.value || '');
    });
  }
  // Bind richPicker change events for v4 line / cooldown pickers
  const lineSel = document.getElementById('botV4LinePicker');
  if (lineSel && !lineSel.dataset.botBound) {
    lineSel.dataset.botBound = '1';
    lineSel.addEventListener('change', () => {
      const nextLine = String(lineSel.value || '');
      botState.line = nextLine;
      botState.completedShowAll = false;
      botState.softLinePrefDismissed = false;
      const curActiveBot = _getActiveBotMember();
      const curBoundLine = (curActiveBot && !curActiveBot.is_master && curActiveBot.line) ? String(curActiveBot.line).trim() : '';
      botState.dispatchLine = curBoundLine || nextLine;
      _botSaveMemberViewPref(botState.activeBotId);
      const activeMatLine = String(botState.activeDetail?.matter?.line || '');
      if (nextLine && botState.selectedMatterId && activeMatLine && activeMatLine !== nextLine) {
        botState.selectedMatterId = '';
        botState.selectedNodeId = '';
        botState.activeDetail = null;
        if (botState.rightMode !== 'chat' && botState.rightMode !== 'rules' && botState.rightMode !== 'task') {
          botState.rightMode = 'chat';
        }
      }
      loadBotWorkspace(true, { keepSelection: botState.rightMode === 'chat' || botState.rightMode === 'task' || !nextLine || activeMatLine === nextLine });
    });
  }
  const cdSel = document.getElementById('botCooldownPicker');
  if (cdSel && !cdSel.dataset.botBound) {
    cdSel.dataset.botBound = '1';
    cdSel.addEventListener('change', async () => {
      try {
        await api('/api/bot/config', { cooldown_seconds: Number(cdSel.value || 120) });
        if (typeof toast === 'function') toast('已更新冷静期缓冲时长');
        loadBotWorkspace(true);
      } catch (err) {
        if (typeof toast === 'function') toast(err?.message || '更新冷静期失败');
      }
    });
  }
  const vpModeSel = document.getElementById('botVerifyModePicker');
  if (vpModeSel && !vpModeSel.dataset.botBound) {
    vpModeSel.dataset.botBound = '1';
    vpModeSel.addEventListener('change', async () => {
      try {
        await api('/api/bot/config', { verify_policy: { mode: String(vpModeSel.value || 'tier_a') } });
        if (typeof toast === 'function') toast('已更新交付验收策略');
        loadBotWorkspace(true);
      } catch (err) {
        if (typeof toast === 'function') toast(err?.message || '更新验收策略失败');
      }
    });
  }
  const vpWinSel = document.getElementById('botVerifyWindowPicker');
  if (vpWinSel && !vpWinSel.dataset.botBound) {
    vpWinSel.dataset.botBound = '1';
    vpWinSel.addEventListener('change', async () => {
      try {
        await api('/api/bot/config', { verify_policy: { auto_archive_hours: Number(vpWinSel.value || 2) } });
        if (typeof toast === 'function') toast('已更新自动归档窗口');
        loadBotWorkspace(true);
      } catch (err) {
        if (typeof toast === 'function') toast(err?.message || '更新自动归档窗口失败');
      }
    });
  }
  const habLineSel = document.getElementById('botHabitLinePicker');
  if (habLineSel && !habLineSel.dataset.botBound) {
    habLineSel.dataset.botBound = '1';
    habLineSel.addEventListener('change', () => {
      _botSyncActiveHabitFormFromDom();
      const form = botState.editingHabitId ? botState.editingHabitForm : botState.newHabitForm;
      if (form) form.line = String(habLineSel.value || '');
    });
  }
  const bindRulesKeys = (id, onEnter, onEsc) => {
    const el = document.getElementById(id);
    if (!el || el.dataset.botKeyBound) return;
    el.dataset.botKeyBound = '1';
    el.addEventListener('keydown', e => {
      if (e.isComposing) return;
      if (e.key === 'Enter' && !e.shiftKey && onEnter) {
        e.preventDefault();
        onEnter();
      } else if (e.key === 'Escape' && onEsc) {
        e.preventDefault();
        onEsc();
      }
    });
  };
  const submitActiveHabit = () => {
    if (botState.editingHabitId) handleBotCommand('bothabitsave', '', { dataset: { id: botState.editingHabitId } });
    else if (botState.newHabitOpen) handleBotCommand('bothabitnewsave', '', null);
  };
  bindRulesKeys('botHabitTitleInput', submitActiveHabit, () => handleBotCommand('bothabitcancel', '', null));
  bindRulesKeys('botHabitKeywordsInput', submitActiveHabit, () => handleBotCommand('bothabitcancel', '', null));
  bindRulesKeys('botHabitReasonInput', submitActiveHabit, () => handleBotCommand('bothabitcancel', '', null));
  bindRulesKeys('botHabitRevokeReasonInput', () => {
    if (botState.revokingHabitId) handleBotCommand('bothabitdel', '', { dataset: { id: botState.revokingHabitId } });
  }, () => handleBotCommand('bothabitrevokecancel', '', null));
  bindRulesKeys('botLessonEditInput', () => {
    if (botState.editingLessonId) handleBotCommand('botlessonsave', '', { dataset: { id: botState.editingLessonId } });
  }, () => handleBotCommand('botlessoncancel', '', null));
  const searchEl = document.getElementById('botV4SearchInput');
  if (searchEl && !searchEl.dataset.botBound) {
    searchEl.dataset.botBound = '1';
    const queueSearch = e => {
      if (e.isComposing || searchEl.value === botState.query) return;
      const query = searchEl.value;
      botState.query = query;
      botState.searchCursor = -1;
      botState.searchShowAll = {};
      botState.searchLoading = Boolean(query.trim());
      clearTimeout(searchEl._t);
      if (!query.trim()) {
        botState.searchFilter = 'all';
        if (typeof render === 'function') render();
      }
      searchEl._t = setTimeout(() => {
        if ((page === 'bot' || page === 'today') && botState.searchOpen && botState.query === query) {
          loadBotWorkspace(true, { keepSelection: true });
        }
      }, 180);
    };
    const onSearchKeydown = e => {
      if (e.isComposing) return;
      if (e.key === 'Escape') {
        e.preventDefault();
        handleBotCommand('botv4searchclear', '', null);
        return;
      }
      if (!String(botState.query || '').trim()) return;
      const items = Array.from(document.querySelectorAll('#botTaskPanel .bot-search-item'));
      if (!items.length) return;
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
        e.preventDefault();
        const delta = e.key === 'ArrowDown' ? 1 : -1;
        const cur = botState.searchCursor;
        const next = cur < 0 ? (delta > 0 ? 0 : items.length - 1) : (cur + delta + items.length) % items.length;
        botState.searchCursor = next;
        items.forEach((el, idx) => el.classList.toggle('is-cursor', idx === next));
        items[next]?.scrollIntoView({ block: 'nearest' });
        return;
      }
      if (e.key === 'Enter') {
        e.preventDefault();
        const target = items[botState.searchCursor >= 0 ? botState.searchCursor : 0];
        const mid = target?.dataset?.key || '';
        if (mid) handleBotCommand('botselectmatter', mid, target);
      }
    };
    searchEl.addEventListener('input', queueSearch);
    searchEl.addEventListener('compositionend', queueSearch);
    searchEl.addEventListener('keydown', onSearchKeydown);
  }
  _syncBotLinePickerPopoverScope();
}

// ── Command Dispatcher ───────────────────────────────────────────────────────

async function _selectBotMember(key, { focusInput = true } = {}) {
  const bid = String(key || 'master').trim() || 'master';
  const members = _getBotGroupMembers();
  const target = members.find(m => m.id === bid) || members[0];
  const prevBotId = String(botState.activeBotId || 'master').trim() || 'master';
  const prevLine = String(botState.line || '').trim();
  const nextBotId = target?.id || 'master';
  const inpBefore = document.getElementById('agentInput');
  if (inpBefore && typeof saveAgentScopeDraft === 'function' && inpBefore.dataset?.draftScope) {
    saveAgentScopeDraft(inpBefore.dataset.draftScope, String(inpBefore.value || ''));
  }
  _botSaveMemberViewPref(prevBotId);
  if (botState.pendingRouteChoice) {
    _clearBotRouteChoiceTimer();
    botState.pendingRouteChoice = null;
  }
  _botDetailSeq += 1;
  botState.activeBotId = nextBotId;
  botState.rightMode = 'chat';
  botState.selectedMatterId = '';
  botState.selectedNodeId = '';
  botState.selectedTaskId = '';
  botState.selectedTaskKind = 'task';
  botState.dagComposerTarget = 'node';
  botState.activeDetail = null;
  botState.mobileRailOpen = false;
  const dlg = document.getElementById('modal');
  if (dlg?.open && dlg.classList.contains('dialog-bot-profile') && typeof close === 'function') close();
  _botRestoreMemberViewPref(nextBotId, target);
  const lineChanged = String(botState.line || '').trim() !== prevLine;
  _botCloseStreams();
  if (typeof closeTaskEventStream === 'function') closeTaskEventStream();
  if (typeof render === 'function') render();
  const tasks = [ensureBotThread(false, botState.activeBotId)];
  if (lineChanged) tasks.push(loadBotWorkspace(true, { keepSelection: true }));
  await Promise.all(tasks);
  if (typeof render === 'function') render();
  if (focusInput) {
    setTimeout(() => document.getElementById('agentInput')?.focus({ preventScroll: true }), 20);
  }
}

async function handleBotCommand(cmd, key, el) {
  if (cmd === 'botbacktochat') {
    _botDetailSeq += 1;
    botState.rightMode = 'chat';
    botState.selectedMatterId = '';
    botState.selectedNodeId = '';
    botState.selectedTaskId = '';
    botState.selectedTaskKind = 'task';
    botState.dagComposerTarget = 'node';
    botState.activeDetail = null;
    botState.mobileRailOpen = false;
    _botCloseStreams();
    if (typeof closeTaskEventStream === 'function') closeTaskEventStream();
    await ensureBotThread(true, botState.activeBotId || 'master');
    if (typeof fetchAppState === 'function') {
      try {
        const fresh = await fetchAppState({ lite: true });
        if (fresh) data = fresh;
      } catch {}
    }
    loadBotWorkspace(true, { quiet: true });
    if (typeof render === 'function') render();
    setTimeout(() => {
      if (typeof _chatUserScrolledUp === 'undefined' || !_chatUserScrolledUp) {
        if (typeof scrollChatBottom === 'function') scrollChatBottom();
        else {
          const sc = document.querySelector('.bot-v4-stream-scroll[data-chat-scroll="1"]');
          if (sc) sc.scrollTop = sc.scrollHeight;
        }
      }
      document.getElementById('agentInput')?.focus({ preventScroll: true });
    }, 20);
    return;
  }
  if (cmd === 'botdismisssoftline') {
    botState.softLinePrefDismissed = true;
    const curActiveBot = _getActiveBotMember();
    botState.dispatchLine = (curActiveBot && !curActiveBot.is_master && curActiveBot.line) ? String(curActiveBot.line).trim() : '';
    _botSaveMemberViewPref(botState.activeBotId);
    if (typeof render === 'function') render();
    return;
  }
  if (cmd === 'botquickfollowup') {
    const tid = String(key || '').trim();
    if (!tid) return;
    setBotQuickFollowupTarget(tid, { toggle: true, focusInput: true });
    return;
  }
  if (cmd === 'botclearfollowuptarget') {
    clearBotQuickFollowupTarget({ focusInput: true });
    return;
  }
  if (cmd === 'botdagswitchglobal') {
    botState.dagComposerTarget = 'matter';
    if (typeof render === 'function') render();
    setTimeout(() => document.getElementById('agentInput')?.focus(), 20);
    return;
  }
  if (cmd === 'botdagswitchnode') {
    const targetNid = el?.dataset?.node || key || botState.selectedNodeId;
    if (targetNid) botState.selectedNodeId = targetNid;
    botState.dagComposerTarget = 'node';
    if (typeof render === 'function') render();
    setTimeout(() => {
      (document.getElementById('sessionFollowupInput') || document.getElementById('officeComposerInput') || document.getElementById('agentInput'))?.focus();
    }, 20);
    return;
  }
  if (cmd === 'botopentaskdetail') {
    const itemId = String(key || '').trim();
    if (!itemId) return;
    const rawKind = String(el?.dataset?.kind || 'task').trim();
    const isCand = rawKind === 'candidate' && !(data?.tasks || []).some(x => x && x.id === itemId);
    const hintMatterId = String(el?.dataset?.matter || '').trim();
    const seq = ++_botDetailSeq;
    botState.mobileRailOpen = false;
    botState.dagComposerTarget = 'node';

    if (isCand) {
      if (hintMatterId) {
        botState.selectedTaskId = '';
        await loadBotMatterDetail(hintMatterId, '', false);
        return;
      }
      botState.rightMode = 'task';
      botState.selectedTaskId = itemId;
      botState.selectedTaskKind = 'candidate';
      botState.selectedMatterId = '';
      botState.selectedNodeId = '';
      botState.activeDetail = null;
      _botCloseStreams();
      if (typeof render === 'function') render();
      return;
    }

    // Immediate embedded Agent Core view while resolving linked matter / detail in parallel
    botState.selectedTaskId = itemId;
    botState.selectedTaskKind = 'task';
    if (typeof fetchSessionTaskDetail === 'function') {
      fetchSessionTaskDetail(itemId);
    }

    const findLinked = ws => {
      const lists = [ws?.matters || [], ws?.archived_matters || []];
      for (const arr of lists) {
        const direct = arr.find(m => m && m.source_fingerprint === `task:${itemId}`);
        if (direct) return { matter: direct, nodeId: '' };
      }
      for (const arr of lists) {
        for (const m of arr) {
          if (!m) continue;
          const stageNodes = Array.isArray(m.tree_stages)
            ? m.tree_stages.flatMap(stg => (Array.isArray(stg?.nodes) ? stg.nodes : []))
            : (Array.isArray(m.preview_nodes) ? m.preview_nodes : []);
          const hitNode = stageNodes.find(nd => nd && nd.linked_task_id === itemId);
          if (hitNode) return { matter: m, nodeId: hitNode.id };
        }
      }
      return null;
    };

    let found = hintMatterId ? { matter: { id: hintMatterId }, nodeId: '' } : findLinked(botState.workspace);
    if (found?.matter?.id) {
      const det = await loadBotMatterDetail(found.matter.id, found.nodeId || '', false);
      if (det && seq + 1 === _botDetailSeq) {
        if (det.matter?.bucket === 'archived') {
          botState.completedOpen = true;
        }
        return;
      }
    }

    // Open direct embedded Agent Core task view immediately so user never waits or gets blocked
    botState.rightMode = 'task';
    botState.selectedMatterId = '';
    botState.selectedNodeId = '';
    botState.activeDetail = null;
    _botCloseStreams();
    try {
      const freshDet = await api('/api/task/' + encodeURIComponent(itemId));
      if (seq === _botDetailSeq && freshDet) {
        if (typeof sessionTaskDetail !== 'undefined') sessionTaskDetail = freshDet;
        if (typeof editingTask !== 'undefined') editingTask = freshDet;
      }
    } catch {}
    if (seq !== _botDetailSeq) return;
    if (typeof render === 'function') render();

    // Background-check if a linked matter exists in the workspace (e.g., multi-task DAG) and attach silently if multi-task
    try {
      const qs = new URLSearchParams({ tab: 'all', sync: '1' });
      if (botState.line) qs.set('line', botState.line);
      found = findLinked(await api('/api/bot/v4/workspace?' + qs.toString()));
      if (seq !== _botDetailSeq) return;
      if (found?.matter?.id && seq === _botDetailSeq) {
        await loadBotMatterDetail(found.matter.id, found.nodeId || '', false, { quiet: true });
      }
    } catch {}
    return;
  }
  if (cmd === 'botselectmember') {
    await _selectBotMember(key, { focusInput: true });
    return;
  }
  if (cmd === 'botgrouptoggleoverview') {
    botState.mobileRailOpen = false;
    if (botState.rightMode === 'overview') {
      botState.rightMode = 'chat';
      await ensureBotThread(false, botState.activeBotId || 'master');
    } else {
      botState.rightMode = 'overview';
      botState.selectedMatterId = '';
      botState.selectedNodeId = '';
      botState.activeDetail = null;
      _botCloseStreams();
    }
    if (typeof render === 'function') render();
    return;
  }
  if (cmd === 'botgrouptogglerightpanel') {
    if (_botIsNarrow()) {
      botState.mobileRailOpen = !botState.mobileRailOpen;
    } else {
      const nextOpen = !_isBotRightPanelOpen();
      botState._autoYieldedRightPanel = false;
      if (nextOpen && typeof isCtxPanelOpen === 'function' && isCtxPanelOpen() && typeof setCtxPanelOpen === 'function') {
        setCtxPanelOpen(false);
      }
      botState.rightPanelOpen = nextOpen;
    }
    if (typeof render === 'function') render();
    return;
  }
  if (cmd === 'botgroupscope') {
    const sc = String(key || 'all') === 'current' ? 'current' : 'all';
    botState.rightScope = sc;
    if (typeof render === 'function') render({ allowWhilePickerOpen: true });
    _syncBotLinePickerPopoverScope();
    return;
  }
  if (cmd === 'botgroupopenmodal') {
    const usedCount = _getBotGroupMembers().filter(b => !b.is_master).length;
    const avatar = BOT_CLOSEUP_SHAPES[usedCount % BOT_CLOSEUP_SHAPES.length];
    botState.editingBotId = '';
    botState.createDraft = {
      name: '',
      shape: avatar.id,
      color: avatar.color,
      ctxMode: 'rw',
      line: botState.line || '',
      role: '',
    };
    botState.createModalOpen = true;
    if (typeof render === 'function') render();
    setTimeout(() => document.getElementById('botCreateNameInput')?.focus(), 25);
    return;
  }
  if (cmd === 'botgrouprename') {
    const target = _getBotGroupMembers().find(member => member.id === key);
    if (target) _openBotProfileModal(target.id);
    return;
  }
  if (cmd === 'botgroupeditmodal') {
    const bid = String(key || botState.activeBotId || '').trim();
    const target = _getBotGroupMembers().find(m => m.id === bid);
    if (!target) return;
    const dlg = document.getElementById('modal');
    if (dlg?.open && dlg.classList.contains('dialog-bot-profile') && typeof close === 'function') close();
    botState.editingBotId = target.id;
    botState.createDraft = {
      name: target.name || '',
      shape: target.shape || (target.is_master ? 'closeup-rabbit' : 'cloud'),
      color: target.color || (target.is_master ? 'berry' : 'blue'),
      ctxMode: target.ctx_mode || 'rw',
      line: target.line || '',
      role: target.role || '',
    };
    botState.createModalOpen = true;
    if (typeof render === 'function') render();
    setTimeout(() => document.getElementById('botCreateNameInput')?.focus(), 25);
    return;
  }
  if (cmd === 'botgroupclosemodal') {
    botState.createModalOpen = false;
    botState.editingBotId = '';
    if (typeof render === 'function') render();
    return;
  }
  if (cmd === 'botgroupshape') {
    _botSyncCreateDraftFromDom();
    const sh = String(key || '').trim();
    const chosen = [...BOT_CLOSEUP_SHAPES, ...BOT_DRAWN_SHAPES, ...BOT_CLAY_SHAPES, ...BOT_GROUP_SHAPES].find(s => s.id === sh);
    if (chosen) {
      const draft = botState.createDraft;
      const prior = BOT_CLOSEUP_SHAPES.find(s => s.id === draft.shape);
      if (draft.color === (prior?.color || 'mist')) draft.color = chosen.color || 'mist';
      draft.shape = chosen.id;
      if (typeof render === 'function') render();
    }
    return;
  }
  if (cmd === 'botgroupcolor') {
    _botSyncCreateDraftFromDom();
    const cl = String(key || '').trim();
    if (BOT_SWATCHES.some(s => s.id === cl) || _botNormalizeHex(cl)) {
      botState.createDraft.color = cl;
      if (typeof render === 'function') render();
    }
    return;
  }
  if (cmd === 'botgroupctxmode') {
    _botSyncCreateDraftFromDom();
    botState.createDraft.ctxMode = String(key || 'rw') === 'ro' ? 'ro' : 'rw';
    if (typeof render === 'function') render();
    return;
  }
  if (cmd === 'botgroupsave') {
    _botSyncCreateDraftFromDom();
    const d = botState.createDraft || {};
    const name = String(d.name || '').trim();
    if (!name) {
      if (typeof toast === 'function') toast('请填写 Bot 名称');
      return;
    }
    const editingMember = botState.editingBotId
      ? _getBotGroupMembers().find(m => m.id === botState.editingBotId)
      : null;
    const isEditingMaster = Boolean(editingMember?.is_master);
    const payload = isEditingMaster
      ? { name, shape: d.shape, color: d.color, role: String(d.role || '').trim() }
      : { name, shape: d.shape, color: d.color, line: d.line || '' };
    if (botState.editingBotId && !isEditingMaster) {
      payload.ctx_mode = d.ctxMode === 'ro' ? 'ro' : 'rw';
      payload.role = String(d.role || '').trim();
    }
    try {
      if (botState.editingBotId) {
        const res = await api(`/api/bot/group/members/${encodeURIComponent(botState.editingBotId)}`, payload, { method: 'PATCH' });
        if (res?.bot_group) _applyBotGroupUpdate(res.bot_group);
        botState.createModalOpen = false;
        botState.editingBotId = '';
        if (typeof toast === 'function') toast(`已更新「${name}」配置`);
      } else {
        const res = await api('/api/bot/group/members', payload);
        if (res?.bot_group) _applyBotGroupUpdate(res.bot_group);
        const created = res?.member;
        let createdLineChanged = false;
        if (created?.id) {
          const prevBotId = String(botState.activeBotId || 'master').trim() || 'master';
          const prevLine = String(botState.line || '').trim();
          _botSaveMemberViewPref(prevBotId);
          botState.activeBotId = created.id;
          botState.rightMode = 'chat';
          botState.selectedMatterId = '';
          botState.selectedNodeId = '';
          botState.activeDetail = null;
          _botRestoreMemberViewPref(created.id, created);
          createdLineChanged = String(botState.line || '').trim() !== prevLine;
          if (res?.thread) {
            const th = { ...res.thread, isBotThread: true, _botMemberId: created.id };
            botState.memberThreads[created.id] = th;
            botState.thread = th;
            botState.threadLoaded = true;
            if (typeof activeThread !== 'undefined') activeThread = th;
          }
        }
        botState.createModalOpen = false;
        botState.editingBotId = '';
        if (createdLineChanged) loadBotWorkspace(true, { keepSelection: true });
        if (typeof toast === 'function') toast(`已新建 Bot「${name}」并接入全组共享上下文`);
      }
      if (typeof render === 'function') render();
      setTimeout(() => document.getElementById('agentInput')?.focus(), 25);
    } catch (err) {
      if (typeof toast === 'function') toast(err?.message || '保存 Bot 失败');
    }
    return;
  }
  if (cmd === 'botgroupdelete') {
    const bid = String(key || botState.editingBotId || '').trim();
    if (!bid || bid === 'master') return;
    try {
      const res = await api(`/api/bot/group/members/${encodeURIComponent(bid)}`, undefined, { method: 'DELETE' });
      if (res?.bot_group) _applyBotGroupUpdate(res.bot_group);
      delete botState.memberThreads[bid];
      if (botState.memberViewPrefs) delete botState.memberViewPrefs[bid];
      botState.createModalOpen = false;
      botState.editingBotId = '';
      if (botState.activeBotId === bid) {
        const prevLine = String(botState.line || '').trim();
        botState.activeBotId = 'master';
        botState.rightMode = 'chat';
        _botRestoreMemberViewPref('master', _getBotGroupMembers().find(m => m.id === 'master') || null);
        const tasks = [ensureBotThread(false, 'master')];
        if (String(botState.line || '').trim() !== prevLine) {
          tasks.push(loadBotWorkspace(true, { keepSelection: true }));
        }
        await Promise.all(tasks);
      }
      if (!_getBotGroupMembers().some(m => !m.is_master)) {
        botState.rightScope = 'all';
      }
      if (typeof toast === 'function') toast('已移除该 Bot');
      if (typeof render === 'function') render();
    } catch (err) {
      if (typeof toast === 'function') toast(err?.message || '移除 Bot 失败');
    }
    return;
  }
  if (cmd === 'botgrouptogglectxmode') {
    const bid = String(key || botState.activeBotId || '').trim();
    const target = _getBotGroupMembers().find(m => m.id === bid);
    if (!target || target.is_master) return;
    const nextMode = target.ctx_mode === 'rw' ? 'ro' : 'rw';
    try {
      const res = await api(`/api/bot/group/members/${encodeURIComponent(bid)}`, { ctx_mode: nextMode }, { method: 'PATCH' });
      if (res?.bot_group) _applyBotGroupUpdate(res.bot_group);
      if (typeof toast === 'function') toast(nextMode === 'rw' ? '已开启每轮自动提炼回写共享层' : '已切换为仅只读共享层');
      _refreshBotProfileModalContext();
      if (typeof render === 'function') render();
    } catch (err) {
      if (typeof toast === 'function') toast(err?.message || '切换同步策略失败');
    }
    return;
  }
  if (cmd === 'botgroupaddprivate') {
    const bid = String(key || botState.activeBotId || 'master').trim() || 'master';
    const inp = document.getElementById('botPrivateCtxInput');
    const txt = String(inp ? inp.value : botState.privateCtxInput).trim();
    if (!txt) return;
    try {
      const res = await api(`/api/bot/group/members/${encodeURIComponent(bid)}/private-context`, { text: txt, kind: 'manual', update_focus: bid !== 'master' });
      if (res?.bot_group && botState.workspace) botState.workspace.bot_group = res.bot_group;
      botState.privateCtxInput = '';
      if (inp) inp.value = '';
      if (typeof toast === 'function') toast('已加入本 Bot P0 高优上下文');
      _refreshBotProfileModalContext();
      if (typeof render === 'function') render();
    } catch (err) {
      if (typeof toast === 'function') toast(err?.message || '保存 P0 上下文失败');
    }
    return;
  }
  if (cmd === 'botgroupdelprivate') {
    const bid = String(el?.dataset?.bot || botState.activeBotId || 'master').trim() || 'master';
    const eid = String(key || '').trim();
    if (!eid) return;
    try {
      const res = await api(`/api/bot/group/members/${encodeURIComponent(bid)}/private-context/${encodeURIComponent(eid)}`, undefined, { method: 'DELETE' });
      if (res?.bot_group && botState.workspace) botState.workspace.bot_group = res.bot_group;
      _refreshBotProfileModalContext();
      if (typeof render === 'function') render();
    } catch (err) {
      if (typeof toast === 'function') toast(err?.message || '删除 P0 上下文失败');
    }
    return;
  }
  if (cmd === 'botgroupaddshared') {
    const bid = String(key || botState.activeBotId || 'master').trim() || 'master';
    const inp = document.getElementById('botSharedCtxInput');
    const txt = String(inp ? inp.value : botState.sharedCtxInput).trim();
    if (!txt) return;
    const bm = _getBotGroupMembers().find(m => m.id === bid);
    try {
      const res = await api('/api/bot/group/shared-memory', { bot_id: bid, line: bm?.line || '', summary: txt, pinned: true });
      if (res?.bot_group && botState.workspace) botState.workspace.bot_group = res.bot_group;
      botState.sharedCtxInput = '';
      if (inp) inp.value = '';
      if (typeof toast === 'function') toast('已写入全组共享上下文');
      _refreshBotProfileModalContext();
      if (typeof render === 'function') render();
    } catch (err) {
      if (typeof toast === 'function') toast(err?.message || '写入共享上下文失败');
    }
    return;
  }
  if (cmd === 'botgroupdelshared') {
    const smId = String(key || '').trim();
    if (!smId) return;
    try {
      const res = await api(`/api/bot/group/shared-memory/${encodeURIComponent(smId)}`, undefined, { method: 'DELETE' });
      if (res?.bot_group && botState.workspace) botState.workspace.bot_group = res.bot_group;
      _refreshBotProfileModalContext();
      if (typeof render === 'function') render();
    } catch (err) {
      if (typeof toast === 'function') toast(err?.message || '删除共享记忆失败');
    }
    return;
  }
  if (cmd === 'botv4tab') {
    const nextTab = String(key || 'all');
    if (nextTab === 'info' && botState.tab !== 'info') {
      botState._prevMainTab = botState.tab || 'all';
      botState._prevMainSub = botState.sub || 'all';
    } else if (nextTab !== 'info') {
      botState._prevMainTab = nextTab;
      botState._prevMainSub = 'all';
    }
    botState.tab = nextTab;
    botState.sub = 'all';
    await loadBotWorkspace(true, { keepSelection: true });
    return;
  }
  if (cmd === 'botv4filterreset') {
    if (typeof closeApPicker === 'function') closeApPicker();
    if (typeof hideApPreviewCard === 'function') hideApPreviewCard();
    botState.tab = 'all';
    botState.sub = 'all';
    botState._prevMainTab = 'all';
    botState._prevMainSub = 'all';
    await loadBotWorkspace(true, { keepSelection: true });
    return;
  }
  if (cmd === 'botv4toggleinbox') {
    if (typeof closeApPicker === 'function') closeApPicker();
    if (typeof hideApPreviewCard === 'function') hideApPreviewCard();
    if (botState.tab === 'info') {
      botState.tab = botState._prevMainTab || 'all';
      botState.sub = botState._prevMainSub || 'all';
    } else {
      botState._prevMainTab = botState.tab || 'all';
      botState._prevMainSub = botState.sub || 'all';
      botState.tab = 'info';
      botState.sub = 'all';
      if (botState.searchOpen && botState.query) {
        botState.searchOpen = false;
        botState.query = '';
        botState.searchFilter = 'all';
        botState.searchCursor = -1;
        botState.searchLoading = false;
      }
    }
    await loadBotWorkspace(true, { keepSelection: true });
    return;
  }
  if (cmd === 'botv4filterpopover') {
    if (!el) return;
    if (typeof hideApPreviewCard === 'function') hideApPreviewCard();
    const existingPop = document.getElementById('apPopover');
    if (existingPop && existingPop.dataset.botV4Filter === '1') {
      if (typeof closeApPicker === 'function') closeApPicker();
      else existingPop.remove();
      return;
    }
    if (typeof closeApPicker === 'function') closeApPicker();
    const counts = botState.workspace?.counts || {};
    const curTab = botState.tab === 'info' ? '' : String(botState.tab || 'all');
    const curSub = botState.tab === 'info' ? '' : String(botState.sub || 'all');
    const { primaryOpts, subCandidates } = _buildBotFilterMenuOptions(counts, curTab, curSub);
    const checkSvg = (typeof ICONS !== 'undefined' && ICONS.check) ? ICONS.check : '✓';
    const renderFilterOpt = opt => {
      const isSel = opt.sub === 'all'
        ? (curTab === opt.tab && (!curSub || curSub === 'all'))
        : (curSub === opt.sub);
      const toneCls = opt.tone ? ` tone-${opt.tone}` : '';
      return `<button type="button" class="ap-popover-opt${toneCls}${isSel ? ' is-selected is-highlighted' : ''}" role="option" aria-selected="${isSel ? 'true' : 'false'}" data-filter-tab="${_botEsc(opt.tab)}" data-filter-sub="${_botEsc(opt.sub)}">
        <span class="ap-opt-main"><span class="ap-opt-top"><span class="ap-opt-title">${_botEsc(opt.label)}</span><span class="ap-opt-badge tone-neutral">${opt.count}</span></span></span>
        <span class="ap-opt-check" aria-hidden="true">${isSel ? checkSvg : ''}</span>
      </button>`;
    };
    const subBlockHtml = subCandidates.length
      ? `<div class="ap-popover-sep" role="separator"></div>${subCandidates.map(renderFilterOpt).join('')}`
      : '';
    const dark = typeof isPickerDarkContext === 'function' ? isPickerDarkContext(el) : true;
    const pop = document.createElement('div');
    pop.id = 'apPopover';
    pop.className = `ap-popover ${dark ? 'is-dark' : 'is-light'} is-dense bot-v4-filter-pop`;
    pop.setAttribute('role', 'listbox');
    pop.setAttribute('aria-label', '筛选事项');
    pop.dataset.botV4Filter = '1';
    pop.innerHTML = `<div class="ap-popover-head">筛选事项</div><div class="ap-popover-list">${primaryOpts.map(renderFilterOpt).join('')}${subBlockHtml}</div>`;
    const mountHost = el.closest('dialog') || document.body;
    mountHost.appendChild(pop);
    el.setAttribute('aria-expanded', 'true');
    if (typeof _apOpenTrigger !== 'undefined') _apOpenTrigger = el;
    const alignDir = el.classList.contains('bot-v4-filter-btn') ? 'right' : 'left';
    if (typeof positionApPopover === 'function') positionApPopover(pop, el, alignDir, false, 420);
    pop.addEventListener('click', async ev => {
      const opt = ev.target.closest?.('.ap-popover-opt[data-filter-tab]');
      if (!opt) return;
      ev.preventDefault();
      ev.stopPropagation();
      const nextTab = String(opt.dataset.filterTab || 'all');
      const nextSub = String(opt.dataset.filterSub || 'all');
      if (typeof closeApPicker === 'function') closeApPicker();
      else pop.remove();
      botState.tab = nextTab;
      botState.sub = nextSub;
      botState._prevMainTab = nextTab;
      botState._prevMainSub = nextSub;
      if (botState.searchOpen && botState.query) {
        botState.searchOpen = false;
        botState.query = '';
        botState.searchFilter = 'all';
        botState.searchCursor = -1;
        botState.searchLoading = false;
      }
      await loadBotWorkspace(true, { keepSelection: true });
    });
    return;
  }
  if (cmd === 'botv4togglesearch') {
    botState.searchOpen = !botState.searchOpen;
    if (!botState.searchOpen) {
      const hadQuery = Boolean(botState.query);
      botState.query = '';
      botState.searchFilter = 'all';
      botState.searchShowAll = {};
      botState.searchCursor = -1;
      botState.searchLoading = false;
      if (hadQuery) {
        await loadBotWorkspace(true, { keepSelection: true });
        return;
      }
    }
    if (typeof render === 'function') render();
    const inp = document.getElementById('botV4SearchInput');
    if (inp) inp.focus();
    return;
  }
  if (cmd === 'botv4searchclearinput') {
    botState.query = '';
    botState.searchFilter = 'all';
    botState.searchShowAll = {};
    botState.searchCursor = -1;
    botState.searchLoading = false;
    const inp = document.getElementById('botV4SearchInput');
    if (inp) {
      inp.value = '';
      inp.focus();
    }
    if (typeof render === 'function') render();
    await loadBotWorkspace(true, { keepSelection: true });
    const inpAfter = document.getElementById('botV4SearchInput');
    if (inpAfter) inpAfter.focus();
    return;
  }
  if (cmd === 'botv4searchclear') {
    botState.query = '';
    botState.searchOpen = false;
    botState.searchFilter = 'all';
    botState.searchShowAll = {};
    botState.searchCursor = -1;
    botState.searchLoading = false;
    await loadBotWorkspace(true, { keepSelection: true });
    return;
  }
  if (cmd === 'botv4searchfilter') {
    botState.searchFilter = String(key || 'all');
    botState.searchCursor = -1;
    if (typeof render === 'function') render();
    return;
  }
  if (cmd === 'botv4searchmore') {
    const bk = String(key || '').trim();
    if (bk) botState.searchShowAll[bk] = true;
    if (typeof render === 'function') render();
    return;
  }
  if (cmd === 'botv4searchalllines') {
    botState.line = '';
    botState.rightScope = 'all';
    botState.searchFilter = 'all';
    botState.searchCursor = -1;
    botState.searchLoading = Boolean(String(botState.query || '').trim());
    await loadBotWorkspace(true, { keepSelection: true });
    return;
  }
  if (cmd === 'botloadmorehistory') {
    const bid = String(botState.activeBotId || 'master').trim() || 'master';
    await _loadBotHistoryPage(bid, { initial: false, fromButton: true });
    return;
  }
  if (cmd === 'botnewchat') {
    _botDetailSeq += 1;
    const bid = String(botState.activeBotId || 'master');
    const isMaster = bid === 'master';
    const prevTh = botState.memberThreads[bid] || ((botState.thread?._botMemberId || 'master') === bid ? botState.thread : null);
    const prevMsgs = Array.isArray(prevTh?.messages) ? prevTh.messages : [];
    const prevHasRealMsgs = isMaster
      ? prevMsgs.length > 0
      : prevMsgs.some(m => m && !(m.role === 'assistant' && m.runtime === 'veeco-bot-group'));

    if (botState.pendingRouteChoice) {
      _clearBotRouteChoiceTimer();
      botState.pendingRouteChoice = null;
    }
    botState.mobileRailOpen = false;
    botState.rightMode = 'chat';
    botState.selectedMatterId = '';
    botState.selectedNodeId = '';
    botState.selectedTaskId = '';
    botState.selectedTaskKind = 'task';
    botState.activeDetail = null;
    botState.followupTaskId = '';
    _botSaveMemberViewPref(bid);
    _botCloseStreams();
    if (typeof _chatUserScrolledUp !== 'undefined') _chatUserScrolledUp = false;
    if (typeof pinChatBottom !== 'undefined') pinChatBottom = true;

    if (prevTh?.id && !prevHasRealMsgs) {
      botState.thread = prevTh;
      botState.threadLoaded = true;
      if (typeof activeThread !== 'undefined') activeThread = prevTh;
      const hist = _getBotHistoryState(bid);
      if (!hist.loading && ((hist.hasMore && !hist.initialLoaded) || (!hist.metaLoaded && prevTh?.id))) {
        _loadBotHistoryPage(bid, { initial: true });
      }
      if (typeof render === 'function') render();
      document.getElementById('agentInput')?.focus({ preventScroll: true });
      setTimeout(() => document.getElementById('agentInput')?.focus({ preventScroll: true }), 20);
      return true;
    }

    try {
      const ep = isMaster
        ? '/api/bot/thread/new'
        : `/api/bot/group/members/${encodeURIComponent(bid)}/thread/new`;
      const res = await api(ep, {});
      if (res?.bot_group && botState.workspace) botState.workspace.bot_group = res.bot_group;
      if (res?.thread) {
        const th = { ...res.thread, isBotThread: true, _botMemberId: bid };
        botState.memberThreads[bid] = th;
        botState.thread = th;
        botState.threadLoaded = true;
        if (typeof activeThread !== 'undefined') activeThread = th;

        const hist = _getBotHistoryState(bid);
        const hadInitial = hist.initialLoaded && hist.activeThreadId === prevTh?.id;
        hist.reqSeq = (hist.reqSeq || 0) + 1;
        hist.loading = false;
        hist.activeThreadId = th.id;
        if (prevTh?.id && prevTh.id !== th.id && prevHasRealMsgs) {
          const carried = {
            thread_id: prevTh.id,
            title: prevTh.title || '',
            created: Number(prevTh.created || prevMsgs[0]?.created || 0),
            updated: Number(prevTh.updated || prevMsgs[prevMsgs.length - 1]?.created || 0),
            total_messages: prevMsgs.length,
            partial_top: false,
            messages: [...prevMsgs],
          };
          if (hadInitial) {
            hist.sessions = [...hist.sessions.filter(s => s.thread_id !== prevTh.id), carried];
          } else {
            hist.sessions = [carried];
            const totalSess = Number(res?.history_meta?.total_sessions || 1);
            hist.hasMore = totalSess > 1;
            hist.nextCursor = hist.hasMore
              ? { before_thread_id: prevTh.id, before_msg_created: 0, before_msg_rowid: 0 }
              : null;
          }
          hist.initialLoaded = true;
          hist.metaLoaded = true;
          hist.totalSessions = Number(res?.history_meta?.total_sessions ?? hist.sessions.length);
        } else if (res?.history_meta) {
          _syncBotHistoryMeta(bid, th.id, res.history_meta);
        }
      }
    } catch (err) {
      if (typeof toast === 'function') toast(err?.message || '开启新会话失败');
      return false;
    }
    if (typeof _chatUserScrolledUp !== 'undefined') _chatUserScrolledUp = false;
    if (typeof pinChatBottom !== 'undefined') pinChatBottom = true;
    if (typeof render === 'function') render();
    document.getElementById('agentInput')?.focus({ preventScroll: true });
    setTimeout(() => document.getElementById('agentInput')?.focus({ preventScroll: true }), 20);
    return true;
  }
  if (cmd === 'botackallverify') {
    try {
      const res = await api('/api/bot/v4/verify/ack-all', { line: botState.line || '', scope: 'verify' });
      if (typeof toast === 'function') toast(`已一键验收通过 ${Number(res?.acked || 0)} 项交付`);
      if (botState.activeDetail?.matter?.sub_bucket === 'verify') {
        botState.selectedMatterId = '';
        botState.activeDetail = null;
        botState.rightMode = 'chat';
      }
      await loadBotWorkspace(true);
      if (typeof refresh === 'function') await refresh(true);
    } catch (err) {
      if (typeof toast === 'function') toast(err?.message || '批量验收失败');
    }
    return;
  }
  if (cmd === 'botackallrecent') {
    try {
      const res = await api('/api/bot/v4/verify/ack-all', { line: botState.line || '', scope: 'recent_done' });
      if (typeof toast === 'function') toast(`已归档 ${Number(res?.acked || 0)} 项近期交付`);
      if (botState.activeDetail?.matter?.sub_bucket === 'recent_done') {
        botState.selectedMatterId = '';
        botState.activeDetail = null;
        botState.rightMode = 'chat';
      }
      await loadBotWorkspace(true);
      if (typeof refresh === 'function') await refresh(true);
    } catch (err) {
      if (typeof toast === 'function') toast(err?.message || '批量归档失败');
    }
    return;
  }
  if (cmd === 'botmobrail') {
    botState.mobileRailOpen = !botState.mobileRailOpen;
    if (typeof render === 'function') render();
    return;
  }
  if (cmd === 'botmobrailclose') {
    botState.mobileRailOpen = false;
    if (typeof render === 'function') render();
    return;
  }
  if (cmd === 'botopenrules') {
    if (typeof closeAgentPlusMenu === 'function') closeAgentPlusMenu();
    botState.rightMode = 'rules';
    botState.mobileRailOpen = false;
    _botCloseStreams();
    await loadBotWorkspace(true);
    if (typeof render === 'function') render();
    return;
  }
  if (cmd === 'bottogglegrp') {
    const gid = String(key || '').trim();
    if (!gid || gid === 'digest') return;
    botState.collapsedGroups[gid] = !botState.collapsedGroups[gid];
    if (typeof render === 'function') render();
    return;
  }
  if (cmd === 'bottogglecompleted') {
    botState.completedOpen = !botState.completedOpen;
    if (!botState.completedOpen) botState.completedShowAll = false;
    if (typeof render === 'function') render();
    return;
  }
  if (cmd === 'botexpandcompletedall') {
    botState.completedShowAll = true;
    if (typeof render === 'function') render();
    return;
  }
  if (cmd === 'botcollapsecompletedall') {
    botState.completedShowAll = false;
    if (typeof render === 'function') render();
    return;
  }
  if (cmd === 'bottogglemattertree') {
    const mid = String(key || '').trim();
    if (!mid) return;
    botState.expandedMatterTrees[mid] = !_isBotMatterTreeExpanded(mid);
    if (typeof render === 'function') render();
    return;
  }
  if (cmd === 'botroutechoose') {
    const targetLine = String(key || '').trim();
    if (targetLine) resolveBotRouteChoice(targetLine, { byCountdown: false });
    return;
  }
  if (cmd === 'botroutecancel') {
    cancelBotRouteChoice();
    return;
  }
  if (cmd === 'botroutetogglepause') {
    const cur = botState.pendingRouteChoice;
    if (cur) {
      cur._manualPause = !cur._manualPause;
      pauseBotRouteChoice(cur._manualPause);
    }
    return;
  }
  if (cmd === 'botroutemore') {
    const cur = botState.pendingRouteChoice;
    if (!cur || !el) return;
    const existingPop = document.getElementById('apPopover');
    if (existingPop && existingPop.dataset.botRouteMore === cur.id) {
      if (typeof closeApPicker === 'function') closeApPicker();
      else existingPop.remove();
      return;
    }
    if (typeof closeApPicker === 'function') closeApPicker();
    const allLines = (typeof data !== 'undefined' && Array.isArray(data?.lines)) ? data.lines : [];
    if (!allLines.length) return;
    cur._manualPause = true;
    pauseBotRouteChoice(true);
    const dark = typeof isPickerDarkContext === 'function' ? isPickerDarkContext(el) : true;
    const pop = document.createElement('div');
    pop.id = 'apPopover';
    pop.className = `ap-popover ${dark ? 'is-dark' : 'is-light'} is-compact`;
    pop.setAttribute('role', 'listbox');
    pop.setAttribute('aria-label', '选择所属项目');
    pop.dataset.botRouteMore = cur.id;
    const checkSvg = (typeof ICONS !== 'undefined' && ICONS.check) ? ICONS.check : '✓';
    const sortedLines = [...allLines].sort((a, b) => {
      const aDef = String(a.id) === cur.defaultLine ? 0 : 1;
      const bDef = String(b.id) === cur.defaultLine ? 0 : 1;
      if (aDef !== bDef) return aDef - bDef;
      const aPers = a.id === 'personal' ? 1 : 0;
      const bPers = b.id === 'personal' ? 1 : 0;
      if (aPers !== bPers) return aPers - bPers;
      return String(a.name || a.id).localeCompare(String(b.name || b.id));
    });
    const optsHtml = sortedLines.map(ln => {
      const lid = String(ln.id || '');
      const lname = String(ln.name || lid);
      const isDef = lid === cur.defaultLine;
      return `<button type="button" class="ap-popover-opt${isDef ? ' is-selected is-highlighted' : ''}" role="option" aria-selected="${isDef ? 'true' : 'false'}" data-value="${_botEsc(lid)}">
        <span class="ap-opt-main"><span class="ap-opt-top"><span class="ap-opt-title">${_botEsc(lname)}</span>${isDef ? '<span class="ap-opt-badge tone-neutral">默认</span>' : ''}</span></span>
        <span class="ap-opt-check" aria-hidden="true">${isDef ? checkSvg : ''}</span>
      </button>`;
    }).join('');
    pop.innerHTML = `<div class="ap-popover-head">选择任务所属项目</div><div class="ap-popover-list">${optsHtml}</div>`;
    const mountHost = el.closest('dialog') || document.body;
    mountHost.appendChild(pop);
    el.setAttribute('aria-expanded', 'true');
    if (typeof _apOpenTrigger !== 'undefined') _apOpenTrigger = el;
    if (typeof positionApPopover === 'function') positionApPopover(pop, el, 'left', true);
    pop.addEventListener('click', ev => {
      const opt = ev.target.closest?.('.ap-popover-opt[data-value]');
      if (!opt) return;
      ev.preventDefault();
      ev.stopPropagation();
      const chosen = String(opt.dataset.value || '').trim();
      if (typeof closeApPicker === 'function') closeApPicker();
      else pop.remove();
      if (chosen) resolveBotRouteChoice(chosen, { byCountdown: false });
    });
    return;
  }
  if (cmd === 'botreassignlinepicker') {
    const itemId = String(key || '').trim();
    const curLine = String(el?.dataset?.line || '').trim();
    if (!itemId || !el) return;
    const existingPop = document.getElementById('apPopover');
    if (existingPop && existingPop.dataset.botReassignId === itemId) {
      if (typeof closeApPicker === 'function') closeApPicker();
      else existingPop.remove();
      return;
    }
    if (typeof closeApPicker === 'function') closeApPicker();
    const allLines = (typeof data !== 'undefined' && Array.isArray(data?.lines)) ? data.lines : [];
    if (!allLines.length) return;
    const dark = typeof isPickerDarkContext === 'function' ? isPickerDarkContext(el) : true;
    const pop = document.createElement('div');
    pop.id = 'apPopover';
    pop.className = `ap-popover ${dark ? 'is-dark' : 'is-light'} is-compact`;
    pop.setAttribute('role', 'listbox');
    pop.setAttribute('aria-label', '切换所属项目');
    pop.dataset.botReassignId = itemId;
    const checkSvg = (typeof ICONS !== 'undefined' && ICONS.check) ? ICONS.check : '✓';
    const sortedLines = [...allLines].sort((a, b) => {
      const aPers = a.id === 'personal' ? 1 : 0;
      const bPers = b.id === 'personal' ? 1 : 0;
      if (aPers !== bPers) return aPers - bPers;
      return String(a.name || a.id).localeCompare(String(b.name || b.id));
    });
    const optsHtml = sortedLines.map(ln => {
      const lid = String(ln.id || '');
      const lname = String(ln.name || lid);
      const isSel = lid === curLine;
      return `<button type="button" class="ap-popover-opt${isSel ? ' is-selected is-highlighted' : ''}" role="option" aria-selected="${isSel ? 'true' : 'false'}" data-value="${_botEsc(lid)}">
        <span class="ap-opt-main"><span class="ap-opt-top"><span class="ap-opt-title">${_botEsc(lname)}</span></span></span>
        <span class="ap-opt-check" aria-hidden="true">${isSel ? checkSvg : ''}</span>
      </button>`;
    }).join('');
    pop.innerHTML = `<div class="ap-popover-head">切换所属项目（将同步学习偏好）</div><div class="ap-popover-list">${optsHtml}</div>`;
    const mountHost = el.closest('dialog') || document.body;
    mountHost.appendChild(pop);
    el.setAttribute('aria-expanded', 'true');
    if (typeof _apOpenTrigger !== 'undefined') _apOpenTrigger = el;
    if (typeof positionApPopover === 'function') positionApPopover(pop, el, 'right', true);
    const keepTriggerToggle = ev => {
      if (!document.body.contains(pop)) {
        el.removeEventListener('pointerdown', keepTriggerToggle);
        return;
      }
      ev.stopPropagation();
    };
    el.addEventListener('pointerdown', keepTriggerToggle);
    pop.addEventListener('click', async ev => {
      const opt = ev.target.closest('.ap-popover-opt');
      if (!opt) return;
      ev.preventDefault();
      ev.stopPropagation();
      el.removeEventListener('pointerdown', keepTriggerToggle);
      const nextLine = String(opt.dataset.value || '').trim();
      if (typeof closeApPicker === 'function') closeApPicker();
      else pop.remove();
      el.setAttribute('aria-expanded', 'false');
      if (!nextLine || nextLine === curLine) return;
      try {
        const curBotId = String(botState.activeBotId || 'master');
        const activeThId = botState.rightMode !== 'chat' && botState.activeDetail?.thread?.id
          ? botState.activeDetail.thread.id
          : (botState.thread?.id || '');
        const res = await api('/api/task/reassign-line', {
          id: itemId,
          line: nextLine,
          thread_id: activeThId,
          record_learning: true,
        });
        if (res?.state) data = res.state;
        if (res?.overview) botState.overview = res.overview;
        if (res?.thread) {
          const nextTh = { ...res.thread, isBotThread: true, _botMemberId: curBotId };
          if (botState.activeDetail?.thread?.id === res.thread.id) {
            botState.activeDetail = { ...botState.activeDetail, thread: nextTh };
          } else {
            botState.thread = nextTh;
            if (botState.memberThreads) botState.memberThreads[curBotId] = nextTh;
          }
          if (typeof activeThread !== 'undefined' && activeThread?.id === res.thread.id) activeThread = nextTh;
        }
        await loadBotWorkspace(true);
        if (typeof render === 'function') render();
        const targetLbl = res?.line_name || _botLineNameById(nextLine) || nextLine;
        const suffix = res?.status === 'running' ? '，下一轮会自动切过去' : '，以后类似的我会记得优先归到这边';
        if (typeof toast === 'function') toast(`好哒，已改派到「${targetLbl}」啦${suffix}`);
      } catch (err) {
        if (typeof toast === 'function') toast(err?.message || '改派项目失败');
      }
    });
    return;
  }
  if (cmd === 'botopentaskmatter') {
    const taskId = String(key || '').trim();
    if (!taskId) return;
    const { line, tab, rightMode } = botState;
    const fromPage = page;
    const seq = ++_botDetailSeq;
    const isCurrent = () => page === fromPage && botState.line === line
      && botState.tab === tab && botState.rightMode === rightMode;
    const findTarget = ws => {
      const lists = [ws?.matters || [], ws?.archived_matters || []];
      for (const arr of lists) {
        const direct = arr.find(m => m && m.source_fingerprint === `task:${taskId}`);
        if (direct) return { matter: direct, nodeId: '' };
      }
      for (const arr of lists) {
        for (const m of arr) {
          if (!m) continue;
          const stageNodes = Array.isArray(m.tree_stages)
            ? m.tree_stages.flatMap(stg => (Array.isArray(stg?.nodes) ? stg.nodes : []))
            : (Array.isArray(m.preview_nodes) ? m.preview_nodes : []);
          const hitNode = stageNodes.find(nd => nd && nd.linked_task_id === taskId);
          if (hitNode) return { matter: m, nodeId: hitNode.id };
        }
      }
      return null;
    };
    let found = findTarget(botState.workspace);
    try {
      // Task cards can reference an item in another view or hidden by the rail's filter/search.
      for (const bucket of ['all', 'info']) {
        if (found) break;
        const qs = new URLSearchParams({ tab: bucket });
        if (line) qs.set('line', line);
        if (bucket !== 'all') qs.set('sync', '0');
        found = findTarget(await api('/api/bot/v4/workspace?' + qs.toString()));
        if (!isCurrent() || seq !== _botDetailSeq) return;
      }
      if (!found || !found.matter) {
        toast('当前工作线没有这项任务的事项，可打开完整会话');
        return;
      }
      const detail = await loadBotMatterDetail(found.matter.id, found.nodeId || '', true, {
        acceptDetail: det => isCurrent() && ['todo', 'tracking', 'info', 'archived'].includes(det?.matter?.bucket),
      });
      if (!detail) {
        if (isCurrent() && seq + 1 === _botDetailSeq) toast('事项暂不可用，可打开完整会话');
        return;
      }
      if (detail.matter.bucket === 'archived') {
        if (botState.tab === 'info') botState.tab = 'all';
        botState.sub = 'all';
        botState.completedOpen = true;
      } else if (detail.matter.bucket === 'info') {
        if (botState.tab !== 'info') {
          botState._prevMainTab = botState.tab || 'all';
          botState._prevMainSub = botState.sub || 'all';
        }
        botState.tab = 'info';
        botState.sub = 'all';
        if (detail.matter.sub_bucket === 'muted') {
          botState.collapsedGroups.muted = false;
        }
      } else {
        if (botState.tab !== 'all' && botState.tab !== detail.matter.bucket) {
          botState.tab = 'all';
          botState._prevMainTab = 'all';
        }
        if (botState.sub && botState.sub !== 'all' && botState.sub !== detail.matter.sub_bucket) {
          botState.sub = 'all';
          botState._prevMainSub = 'all';
        }
        botState.collapsedGroups[detail.matter.sub_bucket] = false;
      }
      botState.query = '';
      botState.searchOpen = false;
      botState.mobileRailOpen = false;
      await loadBotWorkspace(true, { keepSelection: true });
    } catch (err) {
      if (isCurrent() && seq === _botDetailSeq) toast(err?.message || '加载事项失败');
    }
    return;
  }
  if (cmd === 'botselectmatter') {
    const mid = String(key || '').trim();
    if (!mid) return;
    if (botState.ignoreNoteMatterId && botState.ignoreNoteMatterId !== mid) {
      botState.ignoreNoteMatterId = '';
      botState.ignoreNoteText = '';
      botState.ignoreNotePreset = '';
    }
    const flat = Array.isArray(botState.workspace?.matters) ? botState.workspace.matters : [];
    const archivedFlat = Array.isArray(botState.workspace?.archived_matters) ? botState.workspace.archived_matters : [];
    const searchFlat = Array.isArray(botState.workspace?.search?.items) ? botState.workspace.search.items : [];
    const mat = flat.find(x => x && x.id === mid)
      || searchFlat.find(x => x && x.id === mid)
      || archivedFlat.find(x => x && x.id === mid);
    const hasTree = _botMatterHasTree(mat);
    const alreadySel = (botState.rightMode === 'matter' || botState.rightMode === 'tracking') && botState.selectedMatterId === mid;
    if (alreadySel && hasTree) {
      botState.expandedMatterTrees[mid] = !_isBotMatterTreeExpanded(mid);
      if (typeof render === 'function') render();
      return;
    }
    botState.mobileRailOpen = false;
    botState.selectedTaskId = '';
    botState.dagComposerTarget = 'node';
    _freezeExpandedMatterBeforeSwitch(botState.selectedMatterId);
    if (hasTree) {
      botState.expandedMatterTrees[mid] = true;
    }
    await loadBotMatterDetail(mid, '', false);
    return;
  }
  if (cmd === 'botselectnode') {
    const mid = el?.dataset?.matter || botState.selectedMatterId;
    const nid = el?.dataset?.node || key || '';
    if (!mid || !nid) return;
    botState.mobileRailOpen = false;
    botState.selectedTaskId = '';
    botState.dagComposerTarget = 'node';
    if (botState.selectedMatterId && botState.selectedMatterId !== mid) {
      _freezeExpandedMatterBeforeSwitch(botState.selectedMatterId);
    } else if (botState.selectedNodeId && botState.selectedNodeId !== nid) {
      _freezeExpandedStageBeforeNodeSwitch(mid, botState.selectedNodeId);
    }
    botState.expandedMatterTrees[mid] = true;
    botState.selectedNodeId = nid;
    await loadBotMatterDetail(mid, nid, false);
    return;
  }
  if (cmd === 'bottoggletreestage') {
    const mid = el?.dataset?.matter || '';
    const stg = el?.dataset?.stage;
    if (!mid || stg === undefined) return;
    const k = `${mid}:${stg}`;
    const wasOpen = el?.dataset?.open === '1';
    botState.expandedTreeStages[k] = !wasOpen;
    if (typeof render === 'function') render();
    return;
  }
  if (cmd === 'botexpandtreestageall') {
    const k = String(key || '').trim();
    if (!k) return;
    botState.expandedTreeStageAll[k] = true;
    if (typeof render === 'function') render();
    return;
  }
  if (cmd === 'botopenpano') {
    const mid = String(key || '').trim();
    if (!mid) return;
    if (typeof setBotGraphMode === 'function') setBotGraphMode(mid, 'panoramic');
    await loadBotMatterDetail(mid, '', false);
    return;
  }
  if (cmd === 'botgraphmode') {
    const mid = String(key || botState.selectedMatterId || '');
    const nextMode = el?.dataset?.mode || 'compact';
    if (typeof setBotGraphMode === 'function') setBotGraphMode(mid, nextMode);
    if (typeof render === 'function') render();
    if (typeof hideApTooltip === 'function') hideApTooltip();
    const ae = typeof document !== 'undefined' ? document.activeElement : null;
    if (ae && ae.closest?.('.bg-left-rail')) ae.blur();
    return;
  }
  if (cmd === 'botgraphfilter') {
    const mid = String(key || botState.selectedMatterId || '');
    const flt = el?.dataset?.filter || 'focus';
    if (typeof setBotGraphFilter === 'function') setBotGraphFilter(mid, flt);
    if (typeof render === 'function') render();
    return;
  }
  if (cmd === 'botgraphexpandstage') {
    const mid = el?.dataset?.matter || botState.selectedMatterId || '';
    const stg = el?.dataset?.stage;
    if (typeof toggleBotGraphStageExpanded === 'function') toggleBotGraphStageExpanded(mid, stg);
    if (typeof render === 'function') render();
    return;
  }
  if (cmd === 'botgraphzoom') {
    const mid = String(key || botState.selectedMatterId || '');
    const delta = el?.dataset?.delta || 'reset';
    if (typeof adjustBotGraphZoom === 'function') adjustBotGraphZoom(mid, delta);
    if (typeof render === 'function') render();
    return;
  }
  if (cmd === 'botgraphlegend') {
    if (typeof BOT_GRAPH_STATE !== 'undefined') BOT_GRAPH_STATE.legendOpen = !BOT_GRAPH_STATE.legendOpen;
    if (typeof render === 'function') render();
    return;
  }
  if (cmd === 'botfocusnodeinput') {
    const mid = el?.dataset?.matter || botState.selectedMatterId;
    const nid = el?.dataset?.node || botState.selectedNodeId;
    if (typeof setBotGraphMode === 'function') setBotGraphMode(mid, 'compact');
    botState.selectedNodeId = nid;
    if (typeof render === 'function') render();
    const inp = document.getElementById('agentInput');
    if (inp) inp.focus();
    return;
  }
  if (cmd === 'bottoggleevidence') {
    const mid = String(key || '');
    botState.evidenceOpen[mid] = !botState.evidenceOpen[mid];
    if (typeof render === 'function') render();
    return;
  }
  if (cmd === 'botscrolltotodo') {
    const tid = String(key || '').trim();
    const sel = tid
      ? `#sessionScroll .ap-todo-card[data-todo-task="${CSS.escape(tid)}"], #sessionScroll .ap-todo-card[data-todo-done="${CSS.escape(tid)}"]`
      : '#sessionScroll .ap-todo-card';
    const card = typeof document !== 'undefined' ? (document.querySelector(sel) || document.querySelector('#sessionScroll .ap-todo-card')) : null;
    if (card) {
      if (card.tagName === 'DETAILS' && !card.open) card.open = true;
      card.scrollIntoView({ behavior: 'smooth', block: 'center' });
      card.classList.remove('is-highlight');
      void card.offsetWidth;
      card.classList.add('is-highlight');
      setTimeout(() => card.classList.remove('is-highlight'), 900);
    }
    return;
  }
  if (cmd === 'bottoggleupstream') {
    const k = String(key || '');
    botState.upstreamOpen[k] = !botState.upstreamOpen[k];
    if (typeof render === 'function') render();
    return;
  }
  if (cmd === 'bottogglelivelogs') {
    const k = String(key || '');
    const det = botState.activeDetail;
    const isSingleActiveDefault = Boolean(k.includes(':task:') && det?.task_live?.live_active && (det.task_live.live_steps?.length || det.task_live.stream_lines?.length));
    const currentOpen = botState.liveLogsOpen[k] !== undefined ? Boolean(botState.liveLogsOpen[k]) : isSingleActiveDefault;
    const opening = !currentOpen;
    botState.liveLogsOpen[k] = opening;
    if (typeof render === 'function') render();
    if (opening && typeof requestAnimationFrame === 'function' && typeof document !== 'undefined') {
      requestAnimationFrame(() => {
        const sc = document.querySelector('.bot-v4-stream-scroll.is-node-live');
        const box = document.querySelector('.bot-v4-main .bot-node-logs-box.is-open');
        if (!sc || !box) return;
        const scR = sc.getBoundingClientRect();
        const bR = box.getBoundingClientRect();
        if (bR.bottom > scR.bottom) {
          sc.scrollTop += Math.min(bR.bottom - scR.bottom + 16, Math.max(0, bR.top - scR.top - 12));
        }
      });
    }
    return;
  }
  if (cmd === 'botclearmatterfocus') {
    _botDetailSeq += 1;
    botState.rightMode = 'chat';
    botState.selectedMatterId = '';
    botState.selectedNodeId = '';
    botState.activeDetail = null;
    _botCloseStreams();
    await ensureBotThread(false);
    if (typeof render === 'function') render();
    return;
  }
  if (cmd === 'botclearnodefocus') {
    botState.selectedNodeId = '';
    if (typeof render === 'function') render();
    return;
  }
  if (cmd === 'botignorenoteopen') {
    const mid = el?.dataset?.matter || botState.selectedMatterId;
    if (!mid) return;
    if (botState.ignoreNoteMatterId === mid) {
      botState.ignoreNoteMatterId = '';
      botState.ignoreNoteText = '';
      botState.ignoreNotePreset = '';
      if (typeof render === 'function') render();
      return;
    }
    botState.ignoreNoteMatterId = mid;
    botState.ignoreNoteText = '';
    botState.ignoreNotePreset = '';
    if (typeof render === 'function') render();
    setTimeout(() => document.getElementById('botIgnoreNoteInput')?.focus(), 20);
    return;
  }
  if (cmd === 'botignorepreset') {
    const preset = String(el?.dataset?.preset || '').trim();
    if (!preset) return;
    const curVal = String(document.getElementById('botIgnoreNoteInput')?.value ?? botState.ignoreNoteText ?? '').trim();
    if (botState.ignoreNotePreset === preset && curVal === preset) {
      botState.ignoreNotePreset = '';
      botState.ignoreNoteText = '';
    } else {
      botState.ignoreNotePreset = preset;
      botState.ignoreNoteText = preset;
    }
    if (typeof render === 'function') render();
    setTimeout(() => {
      const inp = document.getElementById('botIgnoreNoteInput');
      if (inp) {
        inp.focus();
        try { inp.setSelectionRange(inp.value.length, inp.value.length); } catch (_) {}
      }
    }, 20);
    return;
  }
  if (cmd === 'botignorenotecancel') {
    botState.ignoreNoteMatterId = '';
    botState.ignoreNoteText = '';
    botState.ignoreNotePreset = '';
    if (typeof render === 'function') render();
    return;
  }
  if (cmd === 'botignorenotesubmit') {
    const mid = el?.dataset?.matter || botState.ignoreNoteMatterId || botState.selectedMatterId;
    const rev = Number(el?.dataset?.rev || botState.activeDetail?.matter?.revision || 0) || undefined;
    const inp = document.getElementById('botIgnoreNoteInput');
    const note = String(inp ? inp.value : botState.ignoreNoteText || '').trim();
    if (!mid) return;
    try {
      await api(`/api/bot/matters/${encodeURIComponent(mid)}/action`, {
        action: 'ignore',
        revision: rev,
        note,
      });
      botState.ignoreNoteMatterId = '';
      botState.ignoreNoteText = '';
      botState.ignoreNotePreset = '';
      if (typeof toast === 'function') {
        toast(note ? `已忽略并记录备注：${note.slice(0, 28)}` : '已忽略并归档');
      }
      await loadBotWorkspace(true, { activeOnly: true });
    } catch (err) {
      if (typeof toast === 'function') toast(err?.message || '忽略失败');
    }
    return;
  }
  if (cmd === 'botmatteract') {
    const mid = el?.dataset?.matter || botState.selectedMatterId;
    const action = el?.dataset?.action || '';
    const rev = Number(el?.dataset?.rev || 0) || undefined;
    if (!mid || !action) return;
    if (action === 'open_task') {
      const tid = el?.dataset?.task
        || (botState.activeDetail?.links || []).find(l => l && l.source_kind === 'task')?.source_id
        || '';
      if (tid && typeof openSession === 'function') {
        await openSession('task', tid);
      }
      return;
    }
    try {
      const payload = { action, revision: rev };
      if (el?.dataset?.cand) payload.candidate_id = el.dataset.cand;
      if (el?.dataset?.task) payload.task_id = el.dataset.task;
      if (el?.dataset?.ver) payload.version = Number(el.dataset.ver);
      if (el?.dataset?.draft) payload.draft_body = el.dataset.draft;
      await api(`/api/bot/matters/${encodeURIComponent(mid)}/action`, payload);
      if (action === 'ignore' || action === 'dismiss') {
        botState.ignoreNoteMatterId = '';
        botState.ignoreNoteText = '';
        botState.ignoreNotePreset = '';
      }
      if (typeof toast === 'function') {
        const msg = action === 'upgrade_l2_verify'
          ? '已追加独立验收阶段，收尾将自动交叉复核'
          : (action === 'retry_task'
            ? '已重新入队执行'
            : (action === 'accept'
              ? '已验收并移入「已完成」'
              : (action === 'archive'
                ? '已移入「已完成」'
                : (action === 'ignore' || action === 'dismiss'
                  ? '已忽略并归档'
                  : (action === 'snooze'
                    ? '已暂时挂起，移入信息摘要'
                    : (action === 'restore_matter'
                      ? '已恢复至「待处理」'
                      : (action === 'reopen_verify' ? '已移入「待处理 → 待验收」' : '已处理')))))));
        toast(msg);
      }
      if (action === 'accept' || action === 'archive' || action === 'ignore' || action === 'dismiss' || action === 'snooze' || action === 'send_feishu') {
        await loadBotWorkspace(true, { activeOnly: true });
      } else {
        if (action === 'reopen_verify' || action === 'restore_matter') {
          if (botState.tab !== 'all' && botState.tab !== 'todo') {
            botState.tab = 'all';
            botState._prevMainTab = 'all';
          }
          botState.sub = 'all';
          botState._prevMainSub = 'all';
          if (action === 'reopen_verify') botState.collapsedGroups.verify = false;
          if (action === 'restore_matter') botState.collapsedGroups.decision = false;
        }
        await loadBotWorkspace(true, { keepSelection: true });
        if (botState.selectedMatterId === mid) {
          await loadBotMatterDetail(mid, botState.selectedNodeId, false);
        }
      }
    } catch (err) {
      if (typeof toast === 'function') toast(err?.message || '操作失败');
    }
    return;
  }
  if (cmd === 'botnodecontrol') {
    const mid = el?.dataset?.matter || botState.selectedMatterId;
    const nid = el?.dataset?.node || botState.selectedNodeId;
    const op = el?.dataset?.op || '';
    if (!mid || !nid || !op) return;
    try {
      await api(`/api/bot/matters/${encodeURIComponent(mid)}/nodes/${encodeURIComponent(nid)}/control`, { op });
      if (typeof toast === 'function') toast(op === 'unblock' ? '已解阻并唤醒下游节点' : '节点状态已更新');
      await loadBotMatterDetail(mid, nid, false);
      await loadBotWorkspace(true);
    } catch (err) {
      if (typeof toast === 'function') toast(err?.message || '节点控制失败');
    }
    return;
  }
  if (cmd === 'botcooltogglepanel') {
    botState.cooldownPanelOpen = !botState.cooldownPanelOpen;
    if (typeof render === 'function') render();
    return;
  }
  if (cmd === 'botcoolglobalpause') {
    const wantPause = String(key || '') === 'pause';
    try {
      await api('/api/bot/config', { auto_paused: wantPause });
      if (typeof toast === 'function') toast(wantPause ? '已全局暂停自动执行' : '已恢复自动执行');
      await loadBotWorkspace(true);
    } catch (err) {
      if (typeof toast === 'function') toast(err?.message || '切换自动暂停失败');
    }
    return;
  }
  if (cmd === 'botcoolop') {
    const cid = el?.dataset?.id || '';
    const op = el?.dataset?.op || '';
    const rev = Number(el?.dataset?.rev || 0) || undefined;
    if (!cid || !op) return;
    try {
      await api(`/api/bot/cooldown/${encodeURIComponent(cid)}/${encodeURIComponent(op)}`, { revision: rev });
      if (typeof toast === 'function') toast(op === 'cancel' ? '已撤回自动执行' : '已提交执行');
      await loadBotWorkspace(true);
    } catch (err) {
      if (typeof toast === 'function') toast(err?.message || '冷静期操作失败');
    }
    return;
  }
  if (cmd === 'botpropop') {
    const pid = el?.dataset?.id || '';
    const op = el?.dataset?.op || '';
    const rev = Number(el?.dataset?.rev || 0) || undefined;
    if (!pid || !op) return;
    try {
      await api(`/api/bot/proposals/${encodeURIComponent(pid)}/${encodeURIComponent(op)}`, { revision: rev });
      const labels = { approve: '已批准自动执行白名单', ignore: '已忽略提案', pause: '已暂停规则', revoke: '已撤销白名单规则' };
      if (typeof toast === 'function') toast(labels[op] || '已更新');
      await loadBotWorkspace(true);
    } catch (err) {
      if (typeof toast === 'function') toast(err?.message || '提案操作失败');
    }
    return;
  }
  if (cmd === 'bothabitnew') {
    if (botState.newHabitOpen) {
      botState.newHabitOpen = false;
      botState.newHabitForm = null;
    } else {
      botState.editingHabitId = '';
      botState.editingHabitForm = null;
      botState.revokingHabitId = '';
      botState.newHabitOpen = true;
      botState.newHabitForm = {
        kind: 'filter',
        line: botState.line || '',
        title: '',
        instruction_text: '',
        keywords: '',
        action: 'mute',
      };
    }
    if (typeof render === 'function') render();
    if (botState.newHabitOpen) {
      setTimeout(() => document.getElementById('botHabitTitleInput')?.focus(), 20);
    }
    return;
  }
  if (cmd === 'bothabitformkind') {
    _botSyncActiveHabitFormFromDom();
    const form = botState.editingHabitId ? botState.editingHabitForm : botState.newHabitForm;
    if (!form) return;
    form.kind = String(key || 'filter');
    if (typeof render === 'function') render();
    return;
  }
  if (cmd === 'bothabitformaction') {
    _botSyncActiveHabitFormFromDom();
    const form = botState.editingHabitId ? botState.editingHabitForm : botState.newHabitForm;
    if (!form) return;
    form.action = String(key || 'mute');
    if (typeof render === 'function') render();
    return;
  }
  if (cmd === 'bothabitnewsave') {
    _botSyncActiveHabitFormFromDom();
    const form = botState.newHabitForm;
    if (!form) return;
    const kind = form.kind || 'filter';
    const kws = kind === 'filter'
      ? String(form.keywords || '').split(/[,，、;\s]+/).map(s => s.trim()).filter(Boolean).slice(0, 8)
      : [];
    let title = String(form.title || '').trim();
    const instr = String(form.instruction_text || '').trim();
    if (kind === 'filter' && !title && kws.length) {
      title = `含「${kws.slice(0, 3).join(' / ')}」→ ${_botHabitActionLabel(form.action)}`;
    }
    if (!title && !instr) {
      if (typeof toast === 'function') toast('请填写规则标题、关键词或详细指令');
      document.getElementById('botHabitTitleInput')?.focus();
      return;
    }
    const payload = {
      kind,
      line: String(form.line || ''),
      title: title || instr.slice(0, 60),
      instruction_text: instr || title,
      match: kind === 'filter' ? { keywords: kws, action: form.action || 'mute', source: '', sender_kind: '' } : {},
      origin: 'user_explicit',
      enabled: true,
      record_revision: true,
    };
    try {
      await api('/api/bot/habits', payload);
      botState.newHabitOpen = false;
      botState.newHabitForm = null;
      if (typeof toast === 'function') toast('已保存新习惯并生效');
      await loadBotWorkspace(true);
    } catch (err) {
      if (typeof toast === 'function') toast(err?.message || '创建规则失败');
    }
    return;
  }
  if (cmd === 'bothabitedit') {
    const hid = el?.dataset?.id || '';
    const hab = (botState.workspace?.habits || []).find(h => h.id === hid);
    if (!hab) return;
    const isSec = hab.origin === 'auto_learned' || hab.origin === 'rescue_feedback';
    botState.newHabitOpen = false;
    botState.newHabitForm = null;
    botState.revokingHabitId = '';
    botState.editingHabitId = hid;
    botState.editingHabitText = hab.title || '';
    botState.editingHabitForm = {
      kind: hab.kind || 'filter',
      line: hab.line || '',
      title: hab.title || '',
      instruction_text: hab.instruction_text || '',
      keywords: Array.isArray(hab.match?.keywords) ? hab.match.keywords.join(', ') : '',
      action: hab.match?.action || 'mute',
      reason: '',
      prevent_recurrence: isSec,
      isSecretaryLearned: isSec,
    };
    if (typeof render === 'function') render();
    setTimeout(() => document.getElementById('botHabitTitleInput')?.focus(), 20);
    return;
  }
  if (cmd === 'bothabitcancel') {
    botState.editingHabitId = '';
    botState.editingHabitText = '';
    botState.editingHabitForm = null;
    botState.newHabitOpen = false;
    botState.newHabitForm = null;
    if (typeof render === 'function') render();
    return;
  }
  if (cmd === 'bothabitsave') {
    _botSyncActiveHabitFormFromDom();
    const hid = el?.dataset?.id || botState.editingHabitId;
    const form = botState.editingHabitForm;
    if (!hid || !form) return;
    const hab = (botState.workspace?.habits || []).find(h => h.id === hid);
    const kind = form.kind || hab?.kind || 'filter';
    const kws = kind === 'filter'
      ? String(form.keywords || '').split(/[,，、;\s]+/).map(s => s.trim()).filter(Boolean).slice(0, 8)
      : [];
    let title = String(form.title || '').trim();
    const instr = String(form.instruction_text || '').trim();
    if (kind === 'filter' && !title && kws.length) {
      title = `含「${kws.slice(0, 3).join(' / ')}」→ ${_botHabitActionLabel(form.action)}`;
    }
    if (!title && !instr) {
      if (typeof toast === 'function') toast('规则标题或指令不能为空');
      return;
    }
    const baseMatch = (hab && hab.match && typeof hab.match === 'object') ? { ...hab.match } : {};
    const nextMatch = kind === 'filter'
      ? { ...baseMatch, keywords: kws, action: form.action || 'mute' }
      : baseMatch;
    try {
      await api(`/api/bot/habits/${encodeURIComponent(hid)}`, {
        kind,
        line: String(form.line || ''),
        title: title || instr.slice(0, 60),
        instruction_text: instr || title,
        match: nextMatch,
        reason: String(form.reason || '').trim(),
        prevent_recurrence: Boolean(form.prevent_recurrence),
        record_lesson: Boolean(form.prevent_recurrence || form.reason || form.isSecretaryLearned),
      }, { method: 'PATCH' });
      const wasSec = Boolean(form.isSecretaryLearned);
      botState.editingHabitId = '';
      botState.editingHabitText = '';
      botState.editingHabitForm = null;
      if (typeof toast === 'function') toast(wasSec ? '已修正 Bot 总结并沉淀避坑经验' : '已更新习惯规则');
      await loadBotWorkspace(true);
    } catch (err) {
      if (typeof toast === 'function') toast(err?.message || '保存失败');
    }
    return;
  }
  if (cmd === 'bothabittoggle') {
    const hid = el?.dataset?.id || '';
    const hab = (botState.workspace?.habits || []).find(h => h.id === hid);
    if (!hab) return;
    try {
      await api(`/api/bot/habits/${encodeURIComponent(hid)}`, { enabled: !hab.enabled }, { method: 'PATCH' });
      if (typeof toast === 'function') toast(hab.enabled ? '已暂停该规则' : '已重新启用该规则');
      await loadBotWorkspace(true);
    } catch (err) {
      if (typeof toast === 'function') toast(err?.message || '切换状态失败');
    }
    return;
  }
  if (cmd === 'bothabitrevokestart') {
    const hid = el?.dataset?.id || '';
    if (!hid) return;
    botState.editingHabitId = '';
    botState.editingHabitForm = null;
    botState.revokingHabitId = botState.revokingHabitId === hid ? '' : hid;
    if (typeof render === 'function') render();
    if (botState.revokingHabitId) {
      setTimeout(() => document.getElementById('botHabitRevokeReasonInput')?.focus(), 20);
    }
    return;
  }
  if (cmd === 'bothabitrevokecancel') {
    botState.revokingHabitId = '';
    if (typeof render === 'function') render();
    return;
  }
  if (cmd === 'bothabitdel') {
    const hid = el?.dataset?.id || botState.revokingHabitId || '';
    if (!hid) return;
    const reasonEl = document.getElementById('botHabitRevokeReasonInput');
    const prevEl = document.getElementById('botHabitRevokePreventChk');
    const reason = reasonEl ? String(reasonEl.value || '').trim() : '';
    const preventRecurrence = prevEl ? Boolean(prevEl.checked) : true;
    try {
      await api(`/api/bot/habits/${encodeURIComponent(hid)}`, { reason, prevent_recurrence: preventRecurrence }, { method: 'DELETE' });
      botState.revokingHabitId = '';
      if (typeof toast === 'function') toast(preventRecurrence ? '已撤销规则并记录防复发经验' : '已撤销习惯规则');
      await loadBotWorkspace(true);
    } catch (err) {
      if (typeof toast === 'function') toast(err?.message || '撤销失败');
    }
    return;
  }
  if (cmd === 'bothabitrevtoggle') {
    const hid = el?.dataset?.id || '';
    if (!hid) return;
    botState.expandedHabitRevs[hid] = !botState.expandedHabitRevs[hid];
    if (typeof render === 'function') render();
    return;
  }
  if (cmd === 'botquickconfirm') {
    const qd = botState.quickHabitDraft;
    if (!qd || !qd.draft) return;
    const d = qd.draft;
    try {
      if (qd.mode === 'correct' && qd.matched_existing?.id) {
        await api(`/api/bot/habits/${encodeURIComponent(qd.matched_existing.id)}`, {
          kind: d.kind,
          line: d.line || '',
          title: d.title,
          instruction_text: d.instruction_text,
          match: d.match || {},
          reason: `快录修正：${qd.rawText || ''}`,
          prevent_recurrence: true,
          record_lesson: true,
        }, { method: 'PATCH' });
        if (typeof toast === 'function') toast('已修正习惯并沉淀经验');
      } else {
        await api('/api/bot/habits', { ...d, record_revision: true });
        if (typeof toast === 'function') toast('已保存新规则并生效');
      }
      botState.quickHabitDraft = null;
      await loadBotWorkspace(true);
    } catch (err) {
      if (typeof toast === 'function') toast(err?.message || '保存失败');
    }
    return;
  }
  if (cmd === 'botquickrefine') {
    const qd = botState.quickHabitDraft;
    if (!qd || !qd.draft) return;
    const d = qd.draft;
    const formObj = {
      kind: d.kind || 'filter',
      line: d.line || '',
      title: d.title || '',
      instruction_text: d.instruction_text || '',
      keywords: Array.isArray(d.match?.keywords) ? d.match.keywords.join(', ') : '',
      action: d.match?.action || 'mute',
    };
    if (qd.mode === 'correct' && qd.matched_existing?.id) {
      const m = qd.matched_existing;
      botState.newHabitOpen = false;
      botState.newHabitForm = null;
      botState.editingHabitId = m.id;
      botState.editingHabitForm = {
        ...formObj,
        reason: qd.rawText || '',
        prevent_recurrence: true,
        isSecretaryLearned: m.origin === 'auto_learned' || m.origin === 'rescue_feedback',
      };
    } else {
      botState.editingHabitId = '';
      botState.editingHabitForm = null;
      botState.newHabitOpen = true;
      botState.newHabitForm = formObj;
    }
    botState.quickHabitDraft = null;
    if (typeof render === 'function') render();
    setTimeout(() => document.getElementById('botHabitTitleInput')?.focus(), 20);
    return;
  }
  if (cmd === 'botquicktogglecreate') {
    if (botState.quickHabitDraft) {
      botState.quickHabitDraft = { ...botState.quickHabitDraft, mode: 'create', matched_existing: null };
      if (typeof render === 'function') render();
    }
    return;
  }
  if (cmd === 'botquickcancel') {
    botState.quickHabitDraft = null;
    if (typeof render === 'function') render();
    return;
  }
  if (cmd === 'botlessonsfold') {
    botState.lessonsSectionOpen = !botState.lessonsSectionOpen;
    if (typeof render === 'function') render();
    return;
  }
  if (cmd === 'botlessontoggle') {
    const rid = el?.dataset?.id || '';
    const curOn = el?.dataset?.enabled === '1';
    if (!rid) return;
    try {
      await api(`/api/bot/habit-lessons/${encodeURIComponent(rid)}`, { lesson_enabled: !curOn }, { method: 'PATCH' });
      if (typeof toast === 'function') toast(curOn ? '已停用该条经验（不再注入反例或防复发）' : '已重新启用该条经验');
      await loadBotWorkspace(true);
    } catch (err) {
      if (typeof toast === 'function') toast(err?.message || '更新经验状态失败');
    }
    return;
  }
  if (cmd === 'botlessonedit') {
    const rid = el?.dataset?.id || '';
    const ls = (botState.workspace?.habit_lessons || []).find(x => x.id === rid);
    if (!ls) return;
    botState.editingLessonId = rid;
    botState.editingLessonText = ls.lesson_text || '';
    if (typeof render === 'function') render();
    setTimeout(() => document.getElementById('botLessonEditInput')?.focus(), 20);
    return;
  }
  if (cmd === 'botlessoncancel') {
    botState.editingLessonId = '';
    botState.editingLessonText = '';
    if (typeof render === 'function') render();
    return;
  }
  if (cmd === 'botlessonsave') {
    const rid = el?.dataset?.id || botState.editingLessonId;
    const inp = document.getElementById('botLessonEditInput');
    const txt = String(inp ? inp.value : botState.editingLessonText).trim();
    if (!rid || !txt) return;
    try {
      await api(`/api/bot/habit-lessons/${encodeURIComponent(rid)}`, { lesson_text: txt }, { method: 'PATCH' });
      botState.editingLessonId = '';
      botState.editingLessonText = '';
      if (typeof toast === 'function') toast('已更新沉淀经验');
      await loadBotWorkspace(true);
    } catch (err) {
      if (typeof toast === 'function') toast(err?.message || '保存经验失败');
    }
    return;
  }
  if (cmd === 'botlessonrestore') {
    const rid = el?.dataset?.id || '';
    if (!rid) return;
    try {
      await api(`/api/bot/habit-lessons/${encodeURIComponent(rid)}/restore`, {});
      if (typeof toast === 'function') toast('已恢复规则并解除防复发屏蔽');
      await loadBotWorkspace(true);
    } catch (err) {
      if (typeof toast === 'function') toast(err?.message || '恢复规则失败');
    }
    return;
  }
  if (cmd === 'botlessondel') {
    const rid = el?.dataset?.id || '';
    if (!rid) return;
    try {
      await api(`/api/bot/habit-lessons/${encodeURIComponent(rid)}`, undefined, { method: 'DELETE' });
      if (typeof toast === 'function') toast('已删除该条修正记录');
      await loadBotWorkspace(true);
    } catch (err) {
      if (typeof toast === 'function') toast(err?.message || '删除失败');
    }
    return;
  }
}

async function handleBotRulesQuickInput(rawText, opts = {}) {
  const txt = String(rawText || '').trim();
  if (!txt) return;
  try {
    const res = await api('/api/bot/habits/parse', { text: txt, line: botState.line || '' });
    botState.quickHabitDraft = { rawText: txt, ...res };
    if (opts.inputEl) {
      opts.inputEl.value = '';
      if (typeof syncComposerTextareaHeight === 'function') {
        syncComposerTextareaHeight(opts.inputEl, { keepScrollPinned: false });
      }
    }
    if (opts.scopeKey && typeof clearAgentComposerDraft === 'function') {
      clearAgentComposerDraft(opts.scopeKey);
    }
    if (typeof render === 'function') render();
  } catch (err) {
    if (typeof toast === 'function') toast(err?.message || '解析规则失败');
  }
}

if (typeof window !== 'undefined') {
  window.botState = botState;
  window.botView = botView;
  window.getBotEmbeddedTaskId = getBotEmbeddedTaskId;
  window.handleBotRightPanelAutoYield = handleBotRightPanelAutoYield;
  window.renderBotSidebarPinHtml = renderBotSidebarPinHtml;
  window.loadBotOverview = loadBotOverview;
  window.loadBotWorkspace = loadBotWorkspace;
  window.ensureBotThread = ensureBotThread;
  window.buildBotFocusedContextPayload = buildBotFocusedContextPayload;
  window.handleBotCommand = handleBotCommand;
  window.handleBotRulesQuickInput = handleBotRulesQuickInput;
  window.postRenderBotWorkspace = postRenderBotWorkspace;
  window.tryPatchBotViewInPlace = tryPatchBotViewInPlace;
  window.buildBotLinePickerFooterHtml = buildBotLinePickerFooterHtml;
  window.openBotRouteChoice = openBotRouteChoice;
  window.resolveBotRouteChoice = resolveBotRouteChoice;
  window.cancelBotRouteChoice = cancelBotRouteChoice;
  window._botSaveMemberViewPref = _botSaveMemberViewPref;
  window.setBotQuickFollowupTarget = setBotQuickFollowupTarget;
  window.clearBotQuickFollowupTarget = clearBotQuickFollowupTarget;
  window.setBotThinkingPhase = setBotThinkingPhase;
  window.clearBotThinkingState = clearBotThinkingState;
  window.isBotThinkingForCurrentView = isBotThinkingForCurrentView;
}
