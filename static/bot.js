'use strict';
function botUiText(source) { return globalThis.ApliotI18n?.label?.(source) ?? source; }

/**
 * Veeco Secretary (Veeco Bot v4) — Unified Local Chief-of-Staff Workspace.
 *
 * Layout:
 * - Merged single right task panel (304px, mobile slide-over drawer <= 768px):
 *   project richPicker + topbar tools (搜索 / 筛选 / 信息箱 Inbox / 新会话) + L2 cooldown bar
 *   + unified urgency-ordered cardless one-line matter list (with compact child-node tree under 执行中)
 *   + Bot Habits in Settings (单 Bot 习惯 + 全局规则); 团队与飞书 moved to left unified rail (#railTeamBtn)
 * - Right 3-in-1 workspace:
 *   1. Matter Conversation (pre-digested briefing + collapsible evidence + actions + pure chat)
 *   2. Tracking Multi-Task DAG + Frameless Node Live Stream (compact / panoramic / collapsed)
 *   3. Habits & Rules (global default model + cooldown duration + pause toggle + Track B proposals + Track A habits)
 * - Bottom Dots single-line pill composer (100% reuses #agentForm / #agentInput + single-turn model override in '+')
 */

const _BOT_RAIL_GROUPS_KEY = 'veeco.botRailGroups.v1';

function _readBotRailGroupPrefs() {
  const fallback = { collapsedGroups: {}, completedOpen: false };
  try {
    if (typeof localStorage === 'undefined') return fallback;
    const raw = JSON.parse(localStorage.getItem(_BOT_RAIL_GROUPS_KEY) || 'null');
    if (!raw || typeof raw !== 'object') return fallback;
    const collapsedGroups = {};
    if (raw.collapsedGroups && typeof raw.collapsedGroups === 'object') {
      for (const [k, v] of Object.entries(raw.collapsedGroups)) {
        const gid = String(k || '').trim();
        if (gid && gid !== 'digest' && v === true) {
          collapsedGroups[gid] = true;
        }
      }
    }
    return {
      collapsedGroups,
      completedOpen: raw.completedOpen === true,
    };
  } catch (_) {
    return fallback;
  }
}

function _writeBotRailGroupPrefs() {
  try {
    if (typeof localStorage === 'undefined') return;
    const collapsedGroups = {};
    for (const [k, v] of Object.entries(botState.collapsedGroups || {})) {
      const gid = String(k || '').trim();
      if (gid && gid !== 'digest' && v === true) {
        collapsedGroups[gid] = true;
      }
    }
    localStorage.setItem(_BOT_RAIL_GROUPS_KEY, JSON.stringify({
      collapsedGroups,
      completedOpen: Boolean(botState.completedOpen),
    }));
  } catch (_) {}
}

const _botRailGroupInit = _readBotRailGroupPrefs();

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
  mobileSwitcherOpen: false,
  mobileMoreOpen: false,
  bgTrayOpen: false,
  // Bot Group (narrow left rail + right-side task panel + dual-layer context)
  activeBotId: 'master',
  rightPanelOpen: null,     // null = auto (>1120px open, <=1120px collapsed); true/false = explicit
  _autoYieldedRightPanel: false, // true when #botTaskPanel was auto-collapsed for Diff/Browser/File #contextSidePanel
  rightScope: 'auto',       // 'auto' | 'current' | 'all' (explicit picker choice per Bot)
  softLinePrefDismissed: false, // true when user clicked × to dismiss soft default project hint on Bot composer
  followupTaskId: '',       // explicitly pinned task ID for quick follow-up from Bot chat card
  memberViewPrefs: {},      // botId -> { line, rightScope, softLinePrefDismissed, followupTaskId }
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
  collapsedGroups: _botRailGroupInit.collapsedGroups, // grpId -> true (persisted collapsed section groups)
  completedOpen: _botRailGroupInit.completedOpen,     // bottom '已完成' time-grouped task history (collapsed by default, persisted)
  completedShowAll: false,  // expand beyond first 16 items inside '已完成'
  expandedTreeStages: {},   // `${matterId}:${stageIdx}` -> boolean (explicit stage fold override)
  expandedTreeStageAll: {}, // `${matterId}:${stageIdx}` -> true (show all children in stage)
  evidenceOpen: {},         // matterId -> true
  researchProjectByMatter: {},
  ignoreNoteMatterId: '',   // matterId currently expanding inline ignore-with-note bar
  ignoreNoteText: '',       // live draft text inside inline ignore-with-note input
  ignoreNotePreset: '',     // selected quick preset tag (e.g. '已在外部处理' | '已转他人处理' | '无需跟进')
  upstreamOpen: {},         // `${matterId}:${nodeId}` -> true
  liveLogsOpen: {},         // `${matterId}:${nodeId}` -> true (collapsed by default)
  cooldownPanelOpen: false,
  expandedActivity: new Set(),
  rulesTab: 'bot',          // 'bot' (<当前Bot> 习惯) | 'global' (全局规则)
  botMemoryFoldOpen: false, // secondary weakened collapsible dialogue memory ref in Bot Habits tab
  taskTipsFoldOpen: false,
  routingRulesExpanded: false,
  taskTipsLine: '',
  expandedTaskTipId: '',
  routingCorrectionForm: null,
  rulesQuickInput: null,
  editingHabitId: '',
  editingHabitText: '',
  editingHabitForm: null,   // { kind, line, title, instruction_text, keywords, action, reason, prevent_recurrence, isSecretaryLearned }
  newHabitOpen: false,
  newHabitForm: null,       // { kind, line, title, instruction_text, keywords, action }
  revokingHabitId: '',      // habitId currently showing inline revoke bar
  expandedHabitRevs: {},    // habitId -> true (single-row revision trajectory)
  lessonsSectionOpen: false,// bottom collapsible '修正与经验' section
  editingLessonId: '',
  editingLessonText: '',
  conversationExec: new Map(),
  draftInput: '',
  dispatchLine: '',
  pendingRouteChoice: null, // { id, rawText, opts, preview, defaultLine, defaultLineName, candidates, reason, totalSec, remainSec, paused, ... }
  ob: {
    simMode: '',            // '' | 'ready' | 'empty' (non-destructive new-user preview inside Vixi)
    simConnectedLabel: '',  // simulated connected feedback inside simMode
    tab: 'api',             // 'api' | 'local'
    preset: 'deepseek',     // 'deepseek' | 'openai' | 'anthropic' | 'openrouter' | 'siliconflow' | 'custom_api'
    apiKey: '',
    model: 'deepseek-chat',
    customModelOpen: false,
    customModel: '',
    baseUrl: '',
    busy: false,
    detectBusy: false,
    error: '',
    localModels: null,      // cached local runtime probe list
    localProbed: false,
    ecoAgents: null,        // cached ecosystem CLI probe list
    ecoProbed: false,
    ecoProbeBusy: false,
    localShowAll: false,    // expand >8 detected local CLI/model tiles
    userPickedTab: false,   // true once user manually clicks API vs Local tab
    skillRowDismissed: false,
    simSkillMigrated: false,
    syncedSkillCount: 0,
    justConnectedLabel: '', // 1-line confirmation strip right after zero-engine setup succeeds
    pendingAutoSend: null,  // { rawMsg, scopeKey } stashed when user hit Enter before connecting engine
  },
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
const _botThreadPromises = Object.create(null);
const _botInlineConfirmingIds = new Set();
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

function _renderBotUserMsgInnerHtml(msg) {
  const attHtml = _renderBotMsgAttachmentsHtml(msg);
  const rawContent = String(msg?.content || '');
  const parsedAnn = typeof parseUiAnnotationsFromText === 'function'
    ? parseUiAnnotationsFromText(rawContent)
    : { cleanText: rawContent, payload: null };
  const annHtml = parsedAnn.payload && typeof renderUiAnnotationsCardHtml === 'function'
    ? renderUiAnnotationsCardHtml(parsedAnn.payload)
    : '';
  const ctxParsed = typeof parseComposerCtxFromText === 'function'
    ? parseComposerCtxFromText(parsedAnn.cleanText)
    : { cleanText: parsedAnn.cleanText, folders: [], browsers: [], taskRefs: [] };
  const ctxHtml = typeof renderCfContextCardsHtml === 'function'
    ? renderCfContextCardsHtml(ctxParsed.folders, ctxParsed.browsers, ctxParsed.taskRefs)
    : '';
  const userAtts = Array.isArray(msg?.attachments) ? msg.attachments : [];
  const visibleText = (typeof isAutoAttachmentPlaceholder === 'function' && isAutoAttachmentPlaceholder(ctxParsed.cleanText, userAtts))
    ? ''
    : String(ctxParsed.cleanText || '').trim();
  const bodyHtml = visibleText
    ? (typeof formatUserTextWithTaskRefs === 'function'
      ? formatUserTextWithTaskRefs(visibleText, ctxParsed.taskRefs)
      : _botUserTextHtml(visibleText))
    : '';
  const bubbleHtml = bodyHtml ? `<div class="bot-user-bubble cf-user-pill">${bodyHtml}</div>` : '';
  return `${attHtml}${ctxHtml}${annHtml}${bubbleHtml}`;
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
    if (isYest) return (globalThis.ApliotI18n?.getLocale?.() === 'en' ? `Yesterday ${hhmm}` : `昨天 ${hhmm}`);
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

function _goalPanelMode(){
  return botState.rightMode==='goal' && typeof botGoalsState!=='undefined' &&
    botGoalsState.activeGoalId && !_bgtGetGoal(botGoalsState.activeGoalId)?.weekly;
}

function _isBotRightPanelOpen() {
  if (_botIsNarrow()) return Boolean(botState.mobileRailOpen);
  if (_goalPanelMode()) return Boolean(botGoalsState.panelOpen);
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
      if (_goalPanelMode()) botGoalsState.panelOpen=false;
      else botState.rightPanelOpen = false;
      if (panelEl) panelEl.classList.add('is-collapsed');
    }
  } else if (botState._autoYieldedRightPanel) {
    botState._autoYieldedRightPanel = false;
    if (_goalPanelMode()) botGoalsState.panelOpen=true;
    else botState.rightPanelOpen = true;
    if (panelEl) panelEl.classList.remove('is-collapsed');
  }
}

function _renderBotBackToChatBtnHtml() {
  const backIco = (typeof ICONS !== 'undefined' && ICONS.back) ? ICONS.back : '←';
  return `<button type="button" class="bot-back-chat-btn" data-cmd="botbacktochat" aria-label="${botUiText('返回 Bot 对话')}" title="${botUiText('返回 Bot 对话')}">${backIco}<span>${botUiText('返回 Bot 对话')}</span></button>`;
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
      sort_order: isMaster ? 0 : Number(m.sort_order || 0),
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
  const sig = clean.map(m => `${m.id}|${m.name}|${m.shape}|${m.color}|${m.line}|${m.is_master ? 1 : 0}|${m.sort_order}`).join(';');
  _botCachedRoster = clean;
  if (sig === _botCachedRosterSig) return;
  _botCachedRosterSig = sig;
  try {
    if (typeof localStorage !== 'undefined') {
      localStorage.setItem(_BOT_ROSTER_CACHE_KEY, JSON.stringify(clean));
    }
  } catch (_) {}
}

let _botReorderInflightCount = 0;
let _botOptimisticSubOrder = null;

function _reorderBotMembersBySubIds(members, subIds) {
  if (!Array.isArray(members) || !members.length || !Array.isArray(subIds) || !subIds.length) return members;
  const master = members.find(m => m && m.is_master) || members[0];
  if (!master) return members;
  const subById = new Map();
  for (const m of members) {
    if (m && m.id && m.id !== master.id) subById.set(String(m.id), m);
  }
  const orderedSubs = [];
  const seen = new Set();
  for (const rawId of subIds) {
    const sid = String(rawId || '').trim();
    if (!sid || sid === master.id || seen.has(sid)) continue;
    const hit = subById.get(sid);
    if (hit) {
      seen.add(sid);
      orderedSubs.push(hit);
    }
  }
  for (const [sid, m] of subById.entries()) {
    if (!seen.has(sid)) orderedSubs.push(m);
  }
  return [
    { ...master, sort_order: 0 },
    ...orderedSubs.map((m, idx) => ({ ...m, sort_order: idx + 1 })),
  ];
}

function _applyBotGroupUpdate(grp) {
  if (!grp || typeof grp !== 'object') return;
  const nextMembers = (_botReorderInflightCount > 0 && Array.isArray(_botOptimisticSubOrder) && Array.isArray(grp.members))
    ? _reorderBotMembersBySubIds(grp.members, _botOptimisticSubOrder)
    : grp.members;
  const nextGrp = Array.isArray(nextMembers) ? { ...grp, members: nextMembers } : grp;
  if (botState.workspace) botState.workspace.bot_group = nextGrp;
  if (Array.isArray(nextMembers) && nextMembers.length) {
    _writeBotRosterCache(nextMembers);
    if (typeof data !== 'undefined' && data?.bot) {
      data.bot.members = _sanitizeCachedRoster(nextMembers);
    }
  }
}

function _getBotGroupMembers() {
  const applyOpt = list => (
    (_botReorderInflightCount > 0 && Array.isArray(_botOptimisticSubOrder))
      ? _reorderBotMembersBySubIds(list, _botOptimisticSubOrder)
      : list
  );
  const raw = botState.workspace?.bot_group?.members;
  if (Array.isArray(raw) && raw.length) return applyOpt(raw);
  const fromState = (typeof data !== 'undefined' && Array.isArray(data?.bot?.members) && data.bot.members.length)
    ? applyOpt(data.bot.members)
    : null;
  if (fromState) {
    _writeBotRosterCache(fromState);
    return fromState;
  }
  const stateHasBotSection = typeof data !== 'undefined' && data && data.bot && Array.isArray(data.bot.members);
  if (!botState.loaded && !stateHasBotSection && Array.isArray(_botCachedRoster) && _botCachedRoster.length) {
    return applyOpt(_botCachedRoster);
  }
  return [{
    id: 'master',
    name: 'Veeco Bot',
    role: '跨工作线全局调度',
    shape: 'closeup-rabbit',
    color: 'berry',
    line: '',
    line_name: botUiText('全部工作线'),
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
  attention: '有任务待处理',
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

function _botEffectiveOwnerId(item) {
  const eff = String(item?.effective_owner_bot_id || item?.owner_bot_id || '').trim();
  return eff || 'master';
}

function _isItemOwnedByBot(item, bot) {
  if (!item || !bot) return false;
  const bid = (bot.is_master || bot.id === 'master') ? 'master' : String(bot.id || '').trim();
  if (!bid) return false;
  if (item.effective_owner_bot_id || item.owner_bot_id) {
    return _botEffectiveOwnerId(item) === bid;
  }
  const ownedMatterIds = Array.isArray(bot.owned_matter_ids) ? bot.owned_matter_ids.map(x => String(x || '')) : [];
  const ownedTaskIds = Array.isArray(bot.owned_task_ids) ? bot.owned_task_ids.map(x => String(x || '')) : [];
  const fp = String(item.source_fingerprint || '');
  const tid = String(item.task_id || (fp.startsWith('task:') ? fp.slice(5) : (fp.startsWith('cand:') ? fp.slice(5) : '')) || item.id || '');
  if (ownedMatterIds.includes(String(item.id || '')) || (tid && ownedTaskIds.includes(tid))) {
    return true;
  }
  return Boolean(bot.is_master || bid === 'master');
}

// The master overview aggregates the session's visible items. Keep ownership
// itself unchanged for the titlebar, avatar status, conversations and actions.
function _botRailScope(bot, hasSubBots = _getBotGroupMembers().some(b => !b.is_master)) {
  if (!hasSubBots) return 'all';
  if (botState.rightScope !== 'auto') return botState.rightScope;
  return (bot?.is_master || bot?.id === 'master') && !botState.line ? 'all' : 'current';
}

// Binding limits the current Bot's rail. An explicit group view uses the
// workspace's visible projects and never changes the Bot's dispatch binding.
function _botRailBoundLine(bot, scope = _botRailScope(bot)) {
  return scope === 'current' && bot && !bot.is_master ? String(bot.line || '').trim() : '';
}

function _isCurrentBotRailItem(item, bot) {
  // The previous workspace may still be on screen during a member switch.
  const boundLine = _botRailBoundLine(bot, 'current');
  return _isItemOwnedByBot(item, bot) && (!boundLine || item.line === boundLine);
}

function _computeScopedMatterCounts(matters = [], archivedMatters = []) {
  const active = Array.isArray(matters) ? matters : [];
  const archived = Array.isArray(archivedMatters) ? archivedMatters : [];
  const todoAll = active.filter(m => m && m.bucket === 'todo');
  const todoActionable = todoAll.filter(m => m.sub_bucket !== 'recent_done');
  const todoRecent = todoAll.filter(m => m.sub_bucket === 'recent_done');
  const trackingAll = active.filter(m => m && m.bucket === 'tracking');
  const infoAll = active.filter(m => m && m.bucket === 'info');
  return {
    all: todoActionable.length + trackingAll.length,
    todo: todoActionable.length,
    todo_urgent: todoAll.filter(m => m.sub_bucket === 'urgent').length,
    todo_decision: todoAll.filter(m => m.sub_bucket === 'decision').length,
    todo_verify: todoAll.filter(m => m.sub_bucket === 'verify').length,
    todo_recent_done: todoRecent.length,
    todo_recent_done_unread: todoRecent.filter(m => !m.is_seen).length,
    tracking: trackingAll.length,
    tracking_blocked: trackingAll.filter(m => m.sub_bucket === 'blocked' || Number(m.node_stats?.blocked || 0) > 0).length,
    tracking_running: trackingAll.filter(m => m.sub_bucket === 'running').length,
    tracking_followup: trackingAll.filter(m => m.sub_bucket === 'followup').length,
    tracking_waiting_ext: trackingAll.filter(m => m.sub_bucket === 'waiting_ext').length,
    info: infoAll.length,
    info_digest: infoAll.filter(m => m.sub_bucket === 'digest').length,
    info_muted: infoAll.filter(m => m.sub_bucket === 'muted').length,
    archived: archived.length,
    archived_matched: archived.length,
  };
}

function _resolveBotWorkMotionState(bot) {
  const isMaster = Boolean(bot?.is_master || !bot || bot.id === 'master');
  const botId = isMaster ? 'master' : String(bot?.id || 'master');

  // 1. Active direct chat thinking takes highest priority (strictly per target Bot)
  const thinkingActive = _isBotThinkingMatch({ botId })
    || (isMaster && !botState.thinking?.targetBotId && typeof isChatSending !== 'undefined' && Boolean(isChatSending) && Boolean(botState.thinking?.active));
  if (thinkingActive) {
    const ph = String(botState.thinking?.phase || '').trim().toLowerCase();
    let mode = 'think';
    if (ph === 'route_vision') mode = 'search';
    else if (ph === 'upload') mode = 'browser';
    else if (ph === 'dispatch' || ph === 'record') mode = 'dispatch';
    else if (ph === 'followup') mode = 'verify';
    return { mode, modes: [mode], activeCount: 1, label: _BOT_WORK_MODE_LABELS[mode] || '处理中' };
  }

  // 2. Fresh delivery celebration shimmer (T3 ok flash) scoped to owning Bot
  const flash = (typeof _taskIslandFlash !== 'undefined' && _taskIslandFlash && _taskIslandFlash.text) ? _taskIslandFlash : null;
  if (flash && flash.tone !== 'warn') {
    let flashOwner = String(flash.ownerBotId || '').trim();
    if (!flashOwner && flash.taskId && typeof data !== 'undefined') {
      const fTask = (Array.isArray(data?.tasks) ? data.tasks : []).find(x => x && String(x.id) === String(flash.taskId));
      const fCand = !fTask ? (Array.isArray(data?.candidates) ? data.candidates : []).find(x => x && String(x.id) === String(flash.taskId)) : null;
      if (fTask || fCand) flashOwner = _botEffectiveOwnerId(fTask || fCand);
    }
    if ((flashOwner && flashOwner === botId) || (!flashOwner && isMaster)) {
      return { mode: 'celebrate', modes: ['celebrate'], activeCount: 1, label: _BOT_WORK_MODE_LABELS.celebrate };
    }
  }

  // 3. Running background tasks / matters strictly owned by this Bot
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
    if (!_isItemOwnedByBot(m, bot)) continue;
    activeCount++;
    const fp = String(m.source_fingerprint || '');
    const mTid = String(m.task_id || (fp.startsWith('task:') ? fp.slice(5) : '') || '');
    if (mTid) seenTaskIds.add(mTid);
    pushMode(_botKindToWorkMode(_botResolveMatterGlyphKind(m)));
  }

  const stateTasks = (typeof data !== 'undefined' && Array.isArray(data?.tasks)) ? data.tasks : [];
  for (const t of stateTasks) {
    if (!t || t.archived_at || t.status !== 'running') continue;
    if (!_isItemOwnedByBot(t, bot)) continue;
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
      label: _BOT_WORK_MODE_LABELS[chosen] || botUiText('推进中'),
    };
  }

  // 4. Gentle infrequent peek nudge when waiting on user attention for this Bot (and nothing running)
  const islandSnap = (typeof getInAppTaskIslandSnapshot === 'function' && typeof data !== 'undefined')
    ? getInAppTaskIslandSnapshot(data, { botId })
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
    || document.getElementById('apBrowserOverlay')
    || document.querySelector('#routingCanvasFsRoot:not([hidden])')
    || document.querySelector('#workflowOnboardRoot:not([hidden])')
  );
}

function _isBotShortcutContextActive() {
  if (typeof data !== 'undefined' && !data) return false;
  if (typeof document !== 'undefined') {
    const rail = document.querySelector('.bot-group-rail');
    if (!rail) return false;
    const sb = rail.closest('#sidebar');
    if (sb && sb.hidden) return false;
  }
  if (typeof settingsOpen !== 'undefined' && settingsOpen) return false;
  return !_hasBotShortcutBlockingModal();
}

function _dismissBotShortcutPopovers() {
  if (typeof closeApPicker === 'function') closeApPicker();
  if (typeof closeModelParamsPopover === 'function') closeModelParamsPopover();
  if (typeof closeOverviewPopover === 'function') closeOverviewPopover();
  if (typeof closeSettingsQuickMenu === 'function') closeSettingsQuickMenu();
  if (typeof hideBotHoverCard === 'function') hideBotHoverCard(true);
  if (typeof hideApPreviewCard === 'function') hideApPreviewCard();
  if (typeof closeAtPopover === 'function') closeAtPopover();
  const extraIds = ['apAgentPlusMenu', 'apItemMenu', 'apOrgMenu', 'apSessionMenu', 'apMsgActionsMenu', 'apTaskIslandPopover', 'apSettingsQuickMenu'];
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

const _BOT_APPROVAL_MODES = ['turbo', 'sandbox', 'review'];
let _botApprovalSaveSeq = 0;
let _botApprovalPending = 0;
let _botApprovalUserTouched = false;

function _normBotApprovalMode(raw, fallback = 'turbo') {
  const v = String(raw || '').trim().toLowerCase();
  return _BOT_APPROVAL_MODES.includes(v) ? v : fallback;
}

function getBotApprovalMode() {
  const cfg = botState.workspace?.config;
  if (cfg && typeof cfg === 'object') {
    const raw = String(cfg.approval_mode || '').trim().toLowerCase();
    if (_BOT_APPROVAL_MODES.includes(raw)) return raw;
    if (cfg.auto_start_low_risk === false) return 'review';
  }
  return 'turbo';
}

function hasResolvedBotApprovalMode() {
  if (_botApprovalUserTouched) return true;
  const cfg = botState.workspace?.config;
  return Boolean(botState.loaded && cfg && typeof cfg === 'object' && ('approval_mode' in cfg || 'auto_start_low_risk' in cfg));
}

function _syncBotApprovalPickersDom(mode) {
  if (typeof document === 'undefined') return;
  const eff = _normBotApprovalMode(mode, getBotApprovalMode());
  for (const id of ['botApprovalMode', 'botStartPolicyPicker']) {
    const sel = document.getElementById(id);
    if (!sel) continue;
    if (sel.value !== eff) sel.value = eff;
    const wrap = sel.closest('.select-pill');
    if (wrap && wrap.classList.contains('select-pill-mode')) {
      wrap.classList.remove('mode-turbo', 'mode-sandbox', 'mode-review', 'mode-plan', 'mode-computer_use');
      wrap.classList.add('mode-' + eff);
    }
    const btn = wrap?.querySelector('.ap-picker-btn');
    if (btn && (wrap?.classList.contains('select-pill-mode') || btn.classList.contains('composer-ghost-picker'))) {
      btn.classList.remove('mode-turbo', 'mode-sandbox', 'mode-review', 'mode-plan', 'mode-computer_use');
      btn.classList.add('mode-' + eff);
    }
    if (typeof syncApPickerButton === 'function') syncApPickerButton(sel);
  }
}

async function setBotApprovalMode(nextRaw) {
  const nextMode = _normBotApprovalMode(nextRaw, '');
  if (!nextMode) return;
  if (typeof data !== 'undefined' && data?.access_scope === 'lines') {
    _syncBotApprovalPickersDom(getBotApprovalMode());
    return;
  }
  const prevCfg = botState.workspace?.config ? { ...botState.workspace.config } : null;
  const prevMode = getBotApprovalMode();
  if (nextMode === prevMode && hasResolvedBotApprovalMode() && _botApprovalPending === 0) {
    _syncBotApprovalPickersDom(nextMode);
    return;
  }
  _botApprovalUserTouched = true;
  const seq = ++_botApprovalSaveSeq;
  _botApprovalPending += 1;
  const optimisticCfg = {
    ...(prevCfg || {}),
    approval_mode: nextMode,
    auto_start_low_risk: nextMode !== 'review',
    auto_start_feedback: nextMode !== 'review',
  };
  botState.workspace = { ...(botState.workspace || {}), config: optimisticCfg };
  _syncBotApprovalPickersDom(nextMode);
  if (typeof render === 'function') render({ afterInteraction: true });
  try {
    const result = await api('/api/bot/config', { approval_mode: nextMode });
    if (seq === _botApprovalSaveSeq && result?.config) {
      botState.workspace = { ...(botState.workspace || {}), config: result.config };
      _syncBotApprovalPickersDom(getBotApprovalMode());
    }
  } catch (err) {
    if (seq === _botApprovalSaveSeq) {
      if (prevCfg) botState.workspace = { ...(botState.workspace || {}), config: prevCfg };
      else if (botState.workspace) delete botState.workspace.config;
      _syncBotApprovalPickersDom(getBotApprovalMode());
      if (typeof toast === 'function') toast(err?.message || '审批模式保存失败，已还原');
      if (typeof render === 'function') render({ afterInteraction: true });
    }
  } finally {
    _botApprovalPending = Math.max(0, _botApprovalPending - 1);
  }
}

function setBotConversationExec(scope, selection) {
  if (selection) botState.conversationExec.set(scope, selection);
  else botState.conversationExec.delete(scope);
  try {
    const key = 'veeco.bot.composer.' + scope;
    if (selection) sessionStorage.setItem(key, JSON.stringify(selection));
    else sessionStorage.removeItem(key);
  } catch {}
}

function resolveBotComposerExec(scope = '', { task = false } = {}) {
  let turn = botState.conversationExec.get(scope);
  if (!turn && scope) {
    try {
      const cached = JSON.parse(sessionStorage.getItem('veeco.bot.composer.' + scope));
      if (cached?.agent) {
        turn = {agent: cached.agent, params: normalizeClientModelParams(cached.params)};
        botState.conversationExec.set(scope, turn);
      }
    } catch {}
  }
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
  const member = _getActiveBotMember();
  const quick = !task && !scope.startsWith('matter:') && cfg.quick_models?.[member?.id || 'master'];
  const quickRule = quick && isExecAgentSelectable(quick.agent) ? quick : null;
  const legacy = defaultAvailable
    ? { agent: defaultAgent, params: normalizeClientModelParams({ model: configuredModel, ...cfg.default_model_params }) }
    : null;
  const saved = quickRule || legacy;
  return { ...(turn || saved || fallback), turn, saved, quickRule, scope };
}

async function saveBotComposerDefault(config, scope, member) {
  const current = resolveBotComposerExec(scope);
  const result = await api('/api/bot/config', {quick_model_member: member, quick_model: config});
  botState.workspace = {...botState.workspace, config: result.config};
  if (config) {
    if ((_getActiveBotMember()?.id || 'master') === member) {
      setBotConversationExec(scope, null);
      const next = resolveBotComposerExec(scope);
      const targetParams = normalizeClientModelParams(config.params);
      if (!isSameExecConfig(next.agent, next.params, config.agent, targetParams)) {
        setBotConversationExec(scope, {agent: config.agent, params: targetParams});
      }
    }
  } else if (!current.turn && !botState.conversationExec.has(scope) && (_getActiveBotMember()?.id || 'master') === member) {
    const next = resolveBotComposerExec(scope);
    if (!isSameExecConfig(current.agent, current.params, next.agent, next.params)) {
      setBotConversationExec(scope, {agent: current.agent, params: current.params});
    }
  }
  render({afterInteraction: true});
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
let _botGraphDriftTriedKey = '';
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
  const rawUrl = '/api/bot/v4/workspace?' + qsStr;
  const url = typeof peerApiPath === 'function' ? peerApiPath(rawUrl) : rawUrl;
  const effEtagKey = ((typeof activePeerId !== 'undefined' && activePeerId) ? activePeerId : '__local__') + '::' + qsStr;
  const headers = {};
  if (useEtag && _botWsEtag && _botWsEtagKey === effEtagKey) {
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
      _botWsEtagKey = effEtagKey;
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
    _botWsEtagKey = effEtagKey;
  } else if (_botWsEtagKey === effEtagKey) {
    _botWsEtag = '';
  }
  return result;
}

async function loadBotWorkspace(force = false, opts = {}) {
  const quiet = Boolean(opts?.quiet);
  if (_botWsPromise && !opts?.fresh && (!force || quiet)) {
    return _botWsPromise;
  }
  if (botState.loaded && !force) return;
  const seq = ++_botWsSeq;
  const boundLine = _botRailBoundLine(_getActiveBotMember());
  if (boundLine) botState.line = boundLine;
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
  qs.set('tab', reqTab === 'goals' ? 'all' : reqTab);
  if (reqSub) qs.set('sub', reqSub);
  if (reqQuery) qs.set('q', reqQuery);
  if (prevRightMode === 'rules') qs.set('rules', '1');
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
      const previousBinding = _botRailBoundLine(_getActiveBotMember());
      const nextFp = _botPayloadFingerprint(res);
      const dataChanged = !wasLoaded || !prevFp || !nextFp || nextFp !== prevFp;
      const prevApproval = getBotApprovalMode();
      const pendingApprovalCfg = (_botApprovalPending > 0 && botState.workspace?.config)
        ? {
          approval_mode: botState.workspace.config.approval_mode,
          auto_start_low_risk: botState.workspace.config.auto_start_low_risk,
          auto_start_feedback: botState.workspace.config.auto_start_feedback,
        }
        : null;
      botState.workspace = res || botState.workspace;
      if (pendingApprovalCfg && botState.workspace) {
        botState.workspace = {
          ...botState.workspace,
          config: { ...(botState.workspace.config || {}), ...pendingApprovalCfg },
        };
      }
      if (Array.isArray(botState.workspace?.bot_group?.members) && botState.workspace.bot_group.members.length) {
        _writeBotRosterCache(botState.workspace.bot_group.members);
      }
      if (nextFp) _botWsLastFp = nextFp;
      botState.loaded = true;
      const nextApproval = getBotApprovalMode();
      if (nextApproval !== prevApproval) {
        shouldRender = true;
        _syncBotApprovalPickersDom(nextApproval);
      }
      const curActiveBot = _getActiveBotMember();
      const nextBinding = _botRailBoundLine(curActiveBot);
      if (previousBinding !== nextBinding && reqLine !== nextBinding) {
        botState.line = nextBinding;
        return loadBotWorkspace(true, { ...opts, fresh: true, quiet: false });
      }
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
      } else if (botState.rightMode !== 'rules' && botState.rightMode !== 'task' && botState.rightMode !== 'goal') {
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
          const scopedFlat = (_botRailScope(curActiveBot) === 'current' && curActiveBot?.id)
            ? flat.filter(m => _isCurrentBotRailItem(m, curActiveBot))
            : flat;
          if (sameTabActiveAdvance && scopedFlat.length) {
            // After explicitly accepting/archiving an item in the active view, advance to the next item
            const pick = (botState.tab === 'tracking' ? scopedFlat.find(m => m.is_multi_task) : null) || scopedFlat[0];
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
        ae && ae.closest?.('.bot-create-modal, .bot-profile-modal')
      );
      if (!inRulesEditor && !inGroupModalOrCtx && typeof page !== 'undefined') {
        if ((page === 'bot' || page === 'today') && typeof render === 'function') {
          render({ quietPoll: quiet });
        } else if (typeof document !== 'undefined') {
          const sbEl = document.getElementById('sidebar');
          if (sbEl && !sbEl.hidden && sbEl.querySelector('.bot-group-rail') && !_isBotSortDragging() && typeof _patchSidebarContainer === 'function' && typeof window?.renderUnifiedBotRailHtml === 'function') {
            _patchSidebarContainer(sbEl, window.renderUnifiedBotRailHtml({ inSidebar: true }));
            _syncBotMascotColors(sbEl);
            syncBotHoverCardOnRender();
          }
        }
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

function _resetBotPeerState() {
  for (const k of Object.keys(_botThreadPromises)) delete _botThreadPromises[k];
  _botWsEtag = '';
  _botWsEtagKey = '';
  botState.loaded = false;
  botState.loading = false;
  botState.thread = null;
  botState.threadLoaded = false;
  botState.threadLoading = false;
  botState.memberThreads = {};
  botState.memberHistory = {};
  botState.memberViewPrefs = {};
  botState.rightScope = 'auto';
  botState.activeBotId = 'master';
  botState.line = '';
  botState.selectedMatterId = '';
  botState.selectedNodeId = '';
  botState.selectedTaskId = '';
  botState.activeDetail = null;
  botState.workspace = null;
  botState.rightMode = 'chat';
}

async function ensureBotThread(force = false, targetBotId = '') {
  let bid = String(targetBotId || botState.activeBotId || 'master').trim() || 'master';
  const isLineScopedPeer = typeof data !== 'undefined' && data?.access_scope === 'lines';
  if (isLineScopedPeer && bid === 'master') {
    const members = Array.isArray(data?.bot_group?.members) ? data.bot_group.members : [];
    const firstSpec = members.find(m => m && !m.is_master && m.id && m.id !== 'master');
    if (firstSpec) {
      bid = String(firstSpec.id);
      botState.activeBotId = bid;
    } else {
      const fallbackLine = String(botState.line || data?.allowed_lines?.[0] || data?.lines?.[0]?.id || '').trim();
      if (!fallbackLine) return null;
      botState.threadLoading = true;
      try {
        const res = await api('/api/agent/thread', { ensure: true, line: fallbackLine });
        if (res?.thread) {
          const th = { ...res.thread, _botMemberId: `line:${fallbackLine}` };
          botState.thread = th;
          botState.threadLoaded = true;
          botState.memberThreads[bid] = th;
          if (typeof activeThread !== 'undefined' && (page === 'bot' || page === 'today')) activeThread = th;
          if (typeof render === 'function' && (page === 'bot' || page === 'today')) render({ quietPoll: true });
          return th;
        }
      } catch (_) {
      } finally {
        botState.threadLoading = false;
      }
      return null;
    }
  }
  if (_botThreadPromises[bid] && !force) {
    await _botThreadPromises[bid];
    if (botState.memberThreads[bid]?.id) return botState.memberThreads[bid];
  }
  if (!force && botState.memberThreads[bid]?.id) {
    const cachedTh = botState.memberThreads[bid];
    if ((botState.activeBotId || 'master') === bid) {
      botState.thread = cachedTh;
      botState.threadLoaded = true;
      if (typeof activeThread !== 'undefined' && (page === 'bot' || page === 'today') && !botState.activeDetail?.thread?.id) {
        activeThread = cachedTh;
      }
    }
    const hist = _getBotHistoryState(bid);
    if (!hist.loading && ((hist.hasMore && !hist.initialLoaded) || (!hist.metaLoaded && cachedTh?.id))) {
      _loadBotHistoryPage(bid, { initial: true });
    }
    return cachedTh;
  }
  if (botState.threadLoaded && botState.thread?.id && !force && (botState.thread._botMemberId || 'master') === bid) {
    return botState.thread;
  }
  if ((botState.activeBotId || 'master') === bid) {
    botState.threadLoading = true;
  }
  const endpoint = bid === 'master'
    ? '/api/bot/thread'
    : `/api/bot/group/members/${encodeURIComponent(bid)}/thread`;
  const reqPromise = api(endpoint)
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
        return th;
      }
      return botState.memberThreads[bid] || null;
    })
    .catch(() => null)
    .finally(() => {
      if ((botState.activeBotId || 'master') === bid) {
        botState.threadLoading = false;
      }
      if (_botThreadPromises[bid] === reqPromise) {
        delete _botThreadPromises[bid];
      }
    });
  _botThreadPromises[bid] = reqPromise;
  return reqPromise;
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
      // Re-entering a matter restores its preference. Refreshes within the same view keep panorama open.
      if ((opts.openPanorama || prevMid !== mid || botState.rightMode !== 'tracking') && typeof setBotGraphMode === 'function') {
        setBotGraphMode(mid, opts.openPanorama ? 'panoramic' : 'restore');
      }
      botState.activeDetail = det;
      botState.selectedMatterId = mid;
      if (prevMid !== mid) _botGraphDriftTriedKey = '';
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
      if (!silent && typeof toast === 'function') toast(err?.message || '加载任务详情失败');
      return null;
    });
  _botDetailPromise = p;
  return p;
}

function _botIsTaskInActiveDetail(tid) {
  const id = String(tid || '').trim();
  if (!id) return true;
  if (getBotEmbeddedTaskId() === id) return true;
  const det = botState.activeDetail;
  if (!det) return true;
  if (String(det.task_live?.task_id || '') === id) return true;
  if (String(det.focused_node_live?.linked_task_id || '') === id) return true;
  if (Array.isArray(det.graph?.nodes) && det.graph.nodes.some(n => String(n?.linked_task_id || '') === id)) return true;
  return String(det.matter?.source_fingerprint || '') === `task:${id}`;
}

function refreshBotMatterDetailIfActive(taskId = '', { quiet = false, silent = false, refreshWorkspace = false } = {}) {
  if (typeof page !== 'undefined' && page !== 'bot' && page !== 'today') return Promise.resolve(null);
  if (refreshWorkspace && typeof loadBotWorkspace === 'function') {
    loadBotWorkspace(true, { keepSelection: true, quiet: true });
  }
  const mid = String(botState.selectedMatterId || '').trim();
  if (!mid || !_botIsTaskInActiveDetail(taskId)) return Promise.resolve(null);
  return loadBotMatterDetail(mid, botState.selectedNodeId, silent, { quiet });
}

function _botMapTaskStatusToNode(taskStatus, reason = '') {
  const st = String(taskStatus || '').trim().toLowerCase();
  if (st === 'done') return 'done';
  if (st === 'blocked') return 'blocked';
  if (st === 'running' || st === 'publishing' || st === 'remote') return 'running';
  if (st === 'paused') return 'paused';
  if (st === 'failed') return 'failed';
  if (st === 'waiting' && (reason === 'plan_confirm' || reason === 'agent_question')) return 'blocked';
  return 'waiting';
}

function syncBotGraphDriftFromTasks(tasks) {
  if (typeof page !== 'undefined' && page !== 'bot' && page !== 'today') return false;
  const mid = String(botState.selectedMatterId || '').trim();
  const det = botState.activeDetail;
  if (!mid || !det || det.matter?.id !== mid || !det.graph?.is_multi_task || !Array.isArray(det.graph.nodes)) {
    return false;
  }
  if (!Array.isArray(tasks) || !tasks.length) return false;
  const byTask = new Map();
  for (const nd of det.graph.nodes) {
    const tid = String(nd?.linked_task_id || '').trim();
    if (!tid) continue;
    if (!byTask.has(tid)) byTask.set(tid, []);
    byTask.get(tid).push(nd);
  }
  if (!byTask.size) {
    _botGraphDriftTriedKey = '';
    return false;
  }
  const drifted = [];
  for (const [tid, tNodes] of byTask.entries()) {
    const t = tasks.find(x => x && String(x.id) === tid);
    if (!t) continue;
    const mapped = _botMapTaskStatusToNode(t.status, String(t.reason || ''));
    const effMapped = (tNodes.length > 1 && mapped === 'waiting' && String(t.status || '').trim().toLowerCase() === 'queued')
      ? 'running'
      : mapped;
    let isDrift = false;
    if (tNodes.length === 1) {
      isDrift = String(tNodes[0].status || '') !== effMapped;
    } else if (effMapped === 'done') {
      isDrift = tNodes.some(n => n.status !== 'done');
    } else if (effMapped === 'blocked' || effMapped === 'failed') {
      isDrift = !tNodes.some(n => n.status === 'blocked' || n.status === 'failed');
    } else if (effMapped === 'running') {
      isDrift = tNodes.some(n => n.status === 'blocked' || n.status === 'failed')
        || !tNodes.some(n => n.status === 'running');
    } else {
      isDrift = tNodes.some(n => n.status === 'blocked' || n.status === 'failed' || n.status === 'running');
    }
    if (isDrift) {
      drifted.push(`${tid}:${t.status || ''}:${Number(t.stage || 0)}:${t.reason || ''}`);
    }
  }
  if (!drifted.length) {
    _botGraphDriftTriedKey = '';
    return false;
  }
  drifted.sort();
  const sig = `${mid}|${drifted.join(',')}`;
  if (sig === _botGraphDriftTriedKey) return false;
  _botGraphDriftTriedKey = sig;
  loadBotMatterDetail(mid, botState.selectedNodeId, false, { quiet: true });
  return true;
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
        const gsRaw = `/api/bot/matters/${encodeURIComponent(mid)}/graph-stream`;
        const es = new EventSource(typeof peerApiPath === 'function' ? peerApiPath(gsRaw) : gsRaw);
        const scheduleGraphReload = () => {
          if (_botGraphUpdateTimer) clearTimeout(_botGraphUpdateTimer);
          _botGraphUpdateTimer = setTimeout(() => {
            _botGraphUpdateTimer = 0;
            if (botState.selectedMatterId !== mid) return;
            loadBotMatterDetail(mid, botState.selectedNodeId, false, { quiet: true });
            loadBotWorkspace(true, { keepSelection: true, quiet: true });
          }, 80);
        };
        es.addEventListener('node_update', scheduleGraphReload);
        es.addEventListener('node_interject', scheduleGraphReload);
        es.addEventListener('graph_snapshot', scheduleGraphReload);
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
        const tsRaw = `/api/task/${encodeURIComponent(linkedTid)}/stream`;
        const nes = new EventSource(typeof peerApiPath === 'function' ? peerApiPath(tsRaw) : tsRaw);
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
    summary: (m.digest_md || '').slice(0, 2000),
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

function _renderBotGroupRailButtonHtml(bot, shortcutIndex = 0, { sortable = false } = {}) {
  const onBotPage = typeof page === 'undefined' || page === 'bot' || page === 'today';
  const isActive = onBotPage && botState.rightMode === 'chat' && (botState.activeBotId || 'master') === bot.id;
  const isMaster = Boolean(bot.is_master);
  let effTone = _botStatusTone(bot.status);
  let showPip = false;
  if (bot.matter_stats && typeof bot.matter_stats === 'object') {
    const ms = bot.matter_stats;
    const urgCnt = Number(ms.urgent || 0) + Number(ms.blocked || 0);
    const runCnt = Number(ms.tracking || 0) + Number(ms.todo || 0) + (Array.isArray(bot.owned_task_ids) ? bot.owned_task_ids.length : 0);
    if (effTone === 'urgent' || urgCnt > 0) {
      effTone = 'urgent';
      showPip = true;
    } else if (effTone === 'running' && runCnt > 0) {
      effTone = 'running';
      showPip = true;
    } else if (runCnt > 0) {
      effTone = 'running';
      showPip = true;
    }
  } else if (isMaster) {
    const hasHydratedWorkspace = Boolean(botState.loaded && Array.isArray(botState.workspace?.bot_group?.members));
    const hasSubBots = _getBotGroupMembers().some(m => m && !m.is_master && m.id !== 'master');
    const hasCounts = !hasSubBots && Boolean(
      (hasHydratedWorkspace && botState.workspace?.counts)
      || (typeof data !== 'undefined' && data?.bot?.counts)
    );
    const bCounts = hasSubBots ? {} : ((typeof data !== 'undefined' && data?.bot?.counts)
      ? data.bot.counts
      : (botState.workspace?.counts || {}));
    const actReq = Number(bCounts.action_required ?? bCounts.todo ?? 0);
    const inProg = Number(bCounts.in_progress ?? bCounts.tracking ?? 0);
    const runningTasksN = (typeof data !== 'undefined' && Array.isArray(data?.tasks))
      ? data.tasks.filter(t => t && !t.archived_at && t.status === 'running' && _isItemOwnedByBot(t, bot)).length
      : 0;
    if ((hasHydratedWorkspace && effTone === 'urgent') || actReq > 0) {
      effTone = 'urgent';
      showPip = true;
    } else if ((hasHydratedWorkspace && effTone === 'running') || inProg > 0 || runningTasksN > 0 || (!hasCounts && !hasSubBots && effTone === 'running' && !(typeof data !== 'undefined' && data?.bot?.counts))) {
      effTone = 'running';
      showPip = true;
    }
  } else {
    showPip = _botHasActiveStatusSignal(effTone);
  }
  const pipHtml = showPip
    ? `<span class="bot-status-pip is-${effTone}" aria-hidden="true"></span>`
    : '';
  const hasShortcut = Number.isInteger(shortcutIndex) && shortcutIndex >= 1 && shortcutIndex <= 9;
  const shortcutAttr = hasShortcut ? ` data-bot-shortcut="${shortcutIndex}"` : '';
  const sortableAttr = (!isMaster && sortable) ? ' data-bot-sortable="1"' : '';
  const shortcutBadgeHtml = hasShortcut
    ? `<span class="bot-shortcut-badge" aria-hidden="true">${shortcutIndex}</span>`
    : '';
  return `<button type="button" class="bot-avatar-btn${isMaster ? ' is-master' : ''}${isActive ? ' is-active' : ''}" data-cmd="botselectmember" data-key="${_botEsc(bot.id)}" data-bot-tip-id="${_botEsc(bot.id)}"${shortcutAttr}${sortableAttr} aria-label="${_botEsc(bot.name)}" aria-current="${isActive ? 'page' : 'false'}">` +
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
  const isMaster = Boolean(bot.is_master);
  const ownedMatters = (Array.isArray(ws.matters) ? ws.matters : []).filter(m => _isItemOwnedByBot(m, bot));
  const stats = bot.matter_stats || {
    todo: ownedMatters.filter(m => m.bucket === 'todo' && m.sub_bucket !== 'recent_done').length,
    urgent: ownedMatters.filter(m => m.bucket === 'todo' && m.sub_bucket === 'urgent').length,
    tracking: ownedMatters.filter(m => m.bucket === 'tracking').length,
    blocked: ownedMatters.filter(m => m.bucket === 'tracking' && m.sub_bucket === 'blocked').length,
  };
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
      headline = parts.length ? `当前 ${parts.join(' · ')}` : '各工作线暂无积压任务，随时待命';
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
  for (const m of ownedMatters.slice(0, 2)) {
    const tag = m.sub_bucket === 'urgent' ? botUiText('急件')
      : (m.sub_bucket === 'blocked' ? '阻塞' : (m.sub_bucket === 'followup' ? '追踪中' : (m.bucket === 'tracking' ? botUiText('进行中') : botUiText('待处理'))));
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
  const onBotPage = typeof page === 'undefined' || page === 'bot' || page === 'today';
  const isActive = onBotPage && botState.rightMode === 'chat' && (botState.activeBotId || 'master') === bot.id;
  const tone = _botStatusTone(bot.status);
  const statusLabel = bot.status_label || bot.progress_text || botUiText('就绪');
  const statusBadgeHtml = _botHasActiveStatusSignal(tone)
    ? `<span class="bot-hc-status is-${tone}"><i class="bot-hc-status-dot" aria-hidden="true"></i>${_botEsc(statusLabel)}</span>`
    : '';
  const lineLabel = bot.line_name || botUiText('全部工作线');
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
       <button type="button" class="bot-hc-act" data-cmd="botgroupeditmodal" data-key="${_botEsc(bot.id)}">${botUiText('编辑')}</button>`;
  const shortcutIdx = _getBotRailOrderedMembers().findIndex(m => m.id === bot.id) + 1;
  const modLbl = _botShortcutModLabel();
  const shortcutHintHtml = (shortcutIdx >= 1 && shortcutIdx <= 9)
    ? `<span class="bot-hc-shortcut" aria-label="${botUiText('快捷键')} ${modLbl} + ${shortcutIdx}"><kbd>${modLbl}</kbd><kbd>${shortcutIdx}</kbd><span>${botUiText('切换')}</span></span>`
    : '';

  return `<div class="bot-hc-section is-basic">
    <div class="bot-hc-head">
      <div class="bot-hc-id">
        <span class="bot-hc-avatar-wrap">${_renderBotMascot(bot.shape, bot.color, 'bot-hc-avatar', bot.is_master)}</span>
        <div class="bot-hc-title-col">
          <div class="bot-hc-name-row">
            <span class="bot-hc-name">${_botEsc(bot.name)}</span>
            ${bot.is_master ? '<span class="bot-hc-role-badge">主 Bot</span>' : (isActive ? `<span class="bot-hc-role-badge is-current">${botUiText('当前')}</span>` : '')}
          </div>
          <div class="bot-hc-sub">${_botEsc(lineLabel)} · ${_botEsc(roleLabel)}</div>
        </div>
      </div>
      ${statusBadgeHtml}
    </div>
    <div class="bot-hc-kpis">
      <div class="bot-hc-kpi">
        <span class="bot-hc-kpi-lbl">${botUiText('待处理')}</span>
        <span class="bot-hc-kpi-val">${todoN}${todoSub}</span>
      </div>
      <div class="bot-hc-kpi">
        <span class="bot-hc-kpi-lbl">${botUiText('进行中')}</span>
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
  if (_isBotSortDragging()) {
    hideBotHoverCard(true);
    return;
  }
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
  if (!btn || !btn.isConnected || _isBotSortDragging()) return;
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
  if (!document.querySelector('.bot-group-rail') || (typeof settingsOpen !== 'undefined' && settingsOpen)) {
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

function _renderBotGroupRailHtml(opts = {}) {
  _ensureBotGlobalRailBindings();
  const inSidebar = Boolean(opts && opts.inSidebar);
  const tag = inSidebar ? 'div' : 'aside';
  const ordered = _getBotRailOrderedMembers();
  const master = ordered[0] || null;
  const subs = ordered.slice(1);
  const curPage = typeof page !== 'undefined' ? String(page || '') : 'bot';
  const onBotPage = curPage === 'bot' || curPage === 'today';
  const isOverview = onBotPage && botState.rightMode === 'overview';
  const isTeam = curPage === 'team';
  const isSchedules = curPage === 'schedules' || curPage === 'flows';
  const settingsQuickOpen = typeof document !== 'undefined' && Boolean(document.getElementById('apSettingsQuickMenu'));
  const isSettingsActive = Boolean(settingsQuickOpen || (typeof settingsOpen !== 'undefined' && settingsOpen) || curPage === 'settings');

  const teamSummary = (typeof data !== 'undefined' && data?.team && typeof data.team === 'object') ? data.team : null;
  const teamPendingCount = Number(teamSummary?.pending_count || 0);
  const teamConnected = Boolean(teamSummary?.enabled || teamSummary?.connected || (Array.isArray(teamSummary?.orgs) && teamSummary.orgs.length > 0));
  const teamTip = teamPendingCount > 0
    ? (globalThis.ApliotI18n?.getLocale?.() === 'en' ? `Team and Feishu · ${teamPendingCount} pending` : `团队与飞书 · ${teamPendingCount} 项待处理`)
    : (teamConnected ? botUiText('团队与飞书 · 已连接') : botUiText('团队与飞书'));

  const allSchedules = (typeof data !== 'undefined' && Array.isArray(data?.schedules)) ? data.schedules : [];
  const activeSchedulesCount = allSchedules.filter(s => s && s.status === 'active').length;
  const schedTip = activeSchedulesCount > 0 ? (globalThis.ApliotI18n?.getLocale?.() === 'en' ? `Schedules · ${activeSchedulesCount} active` : `定时任务 · ${activeSchedulesCount} 项运行中`) : botUiText('定时任务');

  const vuSt = (typeof window !== 'undefined' && window.VeecoAppUpdate?.getState) ? window.VeecoAppUpdate.getState()?.status : null;
  const vuDl = globalThis.VeecoAppUpdate?.visibleDownload?.(vuSt) || {};
  const vuDlBusy = ['probing', 'downloading', 'verifying'].includes(vuDl.status);
  const vuDlReady = vuDl.status === 'ready' && Boolean(vuDl.file_path);
  const vuVisible = Boolean(vuSt && (vuSt.has_update || vuDlBusy || vuDlReady));
  const vuVer = vuSt ? String(vuSt.latest_tag || (vuSt.latest_version ? `v${vuSt.latest_version}` : '')) : '';
  const vuPct = Number(vuDl.percent || 0);
  const vuTip = vuDlReady
    ? `新版本 ${vuVer} 已下载，点击安装`
    : (vuDlBusy
      ? (vuDl.status === 'downloading' ? `正在下载 ${vuVer} (${vuPct}%)` : `正在准备更新 ${vuVer}…`)
      : (vuVer ? `发现新版本 ${vuVer}` : '有新版本可用'));
  const vuCls = `bot-group-action vu-rail-btn${vuDlReady ? ' is-ready' : ''}${vuDlBusy ? ' is-busy' : ''}${vuSt?.dismissed ? ' is-dismissed' : ''}`;

  const canSortSubs = subs.length >= 2;
  const pinnedHtml = master ? _renderBotGroupRailButtonHtml(master, 1) : '';
  const subsHtml = subs.map((b, i) => _renderBotGroupRailButtonHtml(b, i + 2 <= 9 ? i + 2 : 0, { sortable: canSortSubs })).join('');
  const addBotHtml = `<button type="button" class="bot-avatar-add-btn" data-cmd="botgroupopenmodal" aria-label="${botUiText('新建')} Bot" data-tip="${botUiText('新建')} Bot" data-tip-pos="right">
    <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 5.5v13M5.5 12h13"/></svg>
  </button>`;

  return `<${tag} class="bot-group-rail${_botShortcutHintVisible ? ' is-shortcut-armed' : ''}" aria-label="${botUiText('Bot 与工具导航')}">
    <div class="bot-group-pinned">${pinnedHtml}</div>
    <div class="bot-group-list">${subsHtml}${addBotHtml}</div>
    <button type="button" id="vuRailUpdateBtn" class="${vuCls}" data-vu-action="open-modal" data-tip="${_botEsc(vuTip)}" data-tip-pos="right" aria-label="${_botEsc(vuTip)}" ${vuVisible ? '' : 'hidden'}>
      <span class="vu-rail-circle" aria-hidden="true"><svg width="14" height="14" viewBox="0 0 16 16" fill="none"><path d="M8 2.4v7.1M4.85 6.85 8 10l3.15-3.15M3 11.4v1.1a1 1 0 0 0 1 1h8a1 1 0 0 0 1-1v-1.1" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round"/></svg></span>
    </button>
    <div class="bot-group-foot">
      <button type="button" class="bot-group-action${isOverview ? ' is-active' : ''}" data-cmd="botgrouptoggleoverview" aria-label="${botUiText('全组 Bot 进度总览')}" data-tip="${botUiText('全组 Bot 进度总览')}" data-tip-pos="right" aria-pressed="${isOverview}">
        <svg viewBox="0 0 24 24" aria-hidden="true"><rect x="3.5" y="3.5" width="6.8" height="6.8" rx="1.6"/><rect x="13.7" y="3.5" width="6.8" height="6.8" rx="1.6"/><rect x="3.5" y="13.7" width="6.8" height="6.8" rx="1.6"/><rect x="13.7" y="13.7" width="6.8" height="6.8" rx="1.6"/></svg>
      </button>
      <button type="button" id="railTeamBtn" class="bot-group-action${isTeam ? ' is-active' : ''}" data-cmd="page" data-key="team" aria-label="${_botEsc(teamTip)}" data-tip="${_botEsc(teamTip)}" data-tip-pos="right" ${isTeam ? 'aria-current="page"' : ''}>
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M22 21v-2a4 4 0 0 0-3-3.87"/><path d="M16 3.13a4 4 0 0 1 0 7.75"/></svg>
        ${teamPendingCount > 0 ? '<i class="bot-foot-dot is-warn" aria-hidden="true"></i>' : ''}
      </button>
      <button type="button" id="railSchedulesBtn" class="bot-group-action${isSchedules ? ' is-active' : ''}" data-cmd="page" data-key="schedules" aria-label="${_botEsc(schedTip)}" data-tip="${_botEsc(schedTip)}" data-tip-pos="right" ${isSchedules ? 'aria-current="page"' : ''}>
        <svg viewBox="0 0 24 24" aria-hidden="true"><rect x="3.5" y="4.5" width="17" height="16" rx="2.5"/><path d="M16 2.8v3.4M8 2.8v3.4M3.5 9.5h17"/><path d="m9.2 14.5 2 2 3.8-3.8"/></svg>
        ${activeSchedulesCount > 0 ? '<i class="bot-foot-dot is-ok" aria-hidden="true"></i>' : ''}
      </button>
      <button type="button" id="settingsTriggerBtn" class="bot-group-action${isSettingsActive ? ' is-active' : ''}" data-cmd="togglesettingsmenu" aria-label="${botUiText('快捷设置与偏好')}" data-tip="${botUiText('设置')} (⌘,)" data-tip-pos="right" aria-haspopup="menu" aria-expanded="${settingsQuickOpen ? 'true' : 'false'}">
        <svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="3.2"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1Z"/></svg>
      </button>
    </div>
  </${tag}>`;
}
if (typeof window !== 'undefined') {
  window.renderUnifiedBotRailHtml = _renderBotGroupRailHtml;
  window.isBotRailReordering = () => _isBotSortDragging();
  window.ensureBotWorkspaceLoaded = () => {
    if (!botState.loaded && !botState.loading) {
      setTimeout(() => loadBotWorkspace(false), 0);
    }
  };
}

// ── Right-Side Unified Task & Progress Panel (304px, Moved from Left) ────────

function _buildBotLinePickerActionHtml() {
  if (typeof data !== 'undefined' && data?.access_scope === 'lines') return '';
  const plusIcon = (typeof ICONS !== 'undefined' && ICONS.plus) ? ICONS.plus : '';
  const label = botUiText('新建或导入项目');
  return `<div class="ap-popover-sep" role="separator" data-bot-line-action-sep="1"></div>
    <div class="ap-popover-action-foot" data-bot-line-action-foot="1">
      <button type="button" class="ap-popover-action" data-cmd="line" data-bot-line-action="new-project">
        <span class="ap-opt-lead" aria-hidden="true">${plusIcon}</span>
        <span class="ap-opt-main"><span class="ap-opt-top"><span class="ap-opt-title">${_botEsc(label)}</span></span></span>
      </button>
    </div>`;
}

function _buildBotLinePickerScopeHtml() {
  const subBots = _getBotGroupMembers().filter(b => !b.is_master);
  if (!subBots.length) return '';
  const activeBot = _getActiveBotMember();
  const isCurrent = _botRailScope(activeBot, true) === 'current';
  const scopeHint = isCurrent ? `仅 ${activeBot.name}` : '全组视角';
  return `<div class="ap-popover-sep" role="separator" data-bot-scope-sep="1"></div>
    <div class="ap-popover-scope-foot" data-bot-scope-foot="1">
      <div class="ap-popover-scope-head">
        <span class="ap-popover-scope-title">Bot 视角</span>
        <span class="ap-popover-scope-hint" title="${_botEsc(scopeHint)}">${_botEsc(scopeHint)}</span>
      </div>
      <div class="ap-popover-scope-seg" role="tablist" aria-label="任务视角过滤">
        <button type="button" role="tab" class="ap-popover-scope-btn${isCurrent ? ' is-active' : ''}" aria-selected="${isCurrent}" data-cmd="botgroupscope" data-key="current">仅当前 Bot</button>
        <button type="button" role="tab" class="ap-popover-scope-btn${!isCurrent ? ' is-active' : ''}" aria-selected="${!isCurrent}" data-cmd="botgroupscope" data-key="all">${botUiText('全部')} Bot</button>
      </div>
    </div>`;
}

function buildBotLinePickerFooterHtml() {
  return _buildBotLinePickerActionHtml() + _buildBotLinePickerScopeHtml();
}

function _syncBotLinePickerPopoverScope() {
  if (typeof document === 'undefined') return;
  const pop = document.getElementById('apPopover');
  if (!pop || pop.dataset.forSelect !== 'botV4LinePicker') return;
  const html = _buildBotLinePickerScopeHtml();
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
    const activeBot = _getActiveBotMember();
    const isCurrent = _botRailScope(activeBot, true) === 'current';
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

function _applyBotLineSelection(nextLine, { reload = true } = {}) {
  const cleanLine = String(nextLine || '');
  botState.line = cleanLine;
  botState.completedShowAll = false;
  botState.softLinePrefDismissed = false;
  const curActiveBot = _getActiveBotMember();
  const curBoundLine = (curActiveBot && !curActiveBot.is_master && curActiveBot.line) ? String(curActiveBot.line).trim() : '';
  botState.dispatchLine = curBoundLine || cleanLine;
  _botSaveMemberViewPref(botState.activeBotId);
  const activeMatLine = String(botState.activeDetail?.matter?.line || '');
  if (cleanLine && botState.selectedMatterId && activeMatLine && activeMatLine !== cleanLine) {
    botState.selectedMatterId = '';
    botState.selectedNodeId = '';
    botState.activeDetail = null;
    if (botState.rightMode !== 'chat' && botState.rightMode !== 'rules' && botState.rightMode !== 'task') {
      botState.rightMode = 'chat';
    }
  }
  const keepSelection = botState.rightMode === 'chat' || botState.rightMode === 'task' || !cleanLine || activeMatLine === cleanLine;
  if (reload) {
    loadBotWorkspace(true, { keepSelection });
  }
  return keepSelection;
}

function syncBotAfterLineMutation({ createdLineId = '' } = {}) {
  const targetId = String(createdLineId || '').trim();
  const onBotPage = typeof page !== 'undefined' && (page === 'bot' || page === 'today');
  const activeBot = _getActiveBotMember();
  const boundLine = _botRailBoundLine(activeBot);
  let switched = false;
  let boundLocked = false;
  let keepSelection = true;
  if (targetId && onBotPage) {
    if (boundLine) {
      boundLocked = true;
    } else {
      keepSelection = _applyBotLineSelection(targetId, { reload: false });
      switched = true;
    }
  }
  if (onBotPage || botState.loaded) {
    loadBotWorkspace(true, { keepSelection, fresh: true, quiet: !onBotPage });
  }
  return { switched, boundLocked };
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
    const title = _botMatterDisplayTitle(m);
    const goalTitle = _botMatterGoalTitle(m);
    const digest = String(m.digest_md || '');
    const lineName = String(m.line_name || '');
    const verifyLbl = String(m.verify_label || '');
    const hay = `${title}\n${m.title || ''}\n${goalTitle}\n${digest}\n${lineName}\n${verifyLbl}`.toLowerCase();
    if (!lowTerms.every(tl => hay.includes(tl))) continue;
    out.push(m);
  }
  return out;
}

// Use the live task snapshot even when the matter response is cached (304).
let _backgroundTasksSource, _backgroundByTask, _backgroundByMatter;
function _botTaskActivityHtml(task, { inTree = false, reserveCaretSlot = false } = {}) {
  if (!task) return '';
  const jobs = task.background_reports || [];
  const process = task.background_activity?.process_groups;
  if (!jobs.length && !process) return '';
  const clock = stamp => new Date(stamp * 1000).toLocaleTimeString('zh-CN', {hour12:false});
  const failed = jobs.some(job => job.state === 'failed');
  const issue = failed || jobs.some(job => job.state === 'stale');
  const open = botState.expandedActivity.has(task.id);
  const count = job => job.total ? job.completed.toLocaleString() + ' / ' + job.total.toLocaleString() : '';
  const latest = jobs[0];
  const latestClock = latest?.updated_at ? (latest.heartbeat ? botUiText('心跳')+' ' : botUiText('更新')+' ') + clock(latest.updated_at) : '';
  const latestCount = latest ? count(latest) : '';
  const singleStateLbl = latest?.state === 'failed' ? botUiText('后台失败') : (latest?.state === 'stale' ? botUiText('心跳过期') : botUiText('后台监控'));
  const primary = jobs.length > 1 ? jobs.length + ' 项后台作业' :
    latest ? (latestCount ? botUiText('后台')+' ' + latestCount : singleStateLbl) :
    botUiText('后台进程');
  const meta = jobs.length > 1 ? (issue ? botUiText('有异常') : latestClock) :
    latest ? latestClock :
    (process > 1 ? process + ' 进程组' : botUiText('进程存活'));
  const overview = [primary, meta].filter(Boolean).join(' · ');
  const details = open ? '<div class="bot-activity-details">' + (jobs.length ? jobs : [{}]).map((r, index) => {
    const last = task.background_instruction_at;
    const stamp = r.updated_at;
    const status = r.state==='failed' ? '已报错' : r.state==='stale' ? botUiText('心跳过期') :
      r.heartbeat ? botUiText('心跳正常') : stamp ? botUiText('文件有更新') : botUiText('进程存活');
    const times = [];
    if (r.started_at) times.push('启动 '+clock(r.started_at));
    if (last) times.push('新指令 '+clock(last));
    if (r.worker_at) times.push('工作进程心跳 '+clock(r.worker_at));
    if (jobs.length > 1 && stamp) times.push('更新 '+clock(stamp));
    const relation = r.state==='failed' ? '后台报告失败，需检查原因' :
      r.worker_at && stamp-r.worker_at>=90 ? botUiText('监控仍在上报，工作进程心跳已过期') :
      r.state==='stale' ? botUiText('超过 90 秒未收到有效心跳') :
      last && stamp ? (stamp > last ? (r.started_at && r.started_at < last ? '原作业在新指令后仍有更新' : '新指令后仍有更新') : '等待新指令后的首次更新') :
      process ? '已检测到进程，暂无进度数据' : '最近一次后台上报';
    const heading = jobs.length > 1 ? ['作业 '+(index+1), status, count(r)].filter(Boolean).join(' · ') : status;
    const detCls = r.state === 'failed' ? ' is-failed' : (r.state === 'stale' ? ' is-stale' : '');
    return '<button type="button" class="bot-activity-detail'+detCls+'" data-bot-key="actdet:'+_botEsc(task.id)+':'+index+'" data-cmd="botactivityreport" data-key="'+_botEsc(task.id)+'" data-artifact="'+_botEsc(r.artifact_id || '')+'" data-report="'+index+'">'+
      '<span class="bot-activity-detail-head"><strong>'+_botEsc(heading)+`</strong><span class="bot-activity-detail-link">${botUiText('查看详情')} ›</span></span>`+
      (times.length?'<small>'+_botEsc(times.join(' · '))+'</small>':'')+
      '<small>'+_botEsc(relation)+'</small></button>';
  }).join('') + '</div>' : '';
  const cls = [
    'bot-task-activity',
    inTree ? 'is-in-tree' : 'is-standalone',
    (!inTree && reserveCaretSlot) ? 'has-caret-slot' : '',
    open ? 'is-open' : '',
    issue ? 'is-alert' : '',
    failed ? 'is-failed' : '',
  ].filter(Boolean).join(' ');
  return '<div class="'+cls+'" data-bot-key="activity:'+_botEsc(task.id)+'">'+
    '<button type="button" class="bot-activity-toggle" data-cmd="botactivitytoggle" data-key="'+_botEsc(task.id)+'" aria-expanded="'+open+'" aria-label="'+_botEsc((globalThis.ApliotI18n?.getLocale?.() === 'en' ? 'Background: ' : '后台状态，') + overview)+'" title="'+_botEsc(overview)+'">'+
    '<span class="bot-activity-caret'+(open?' is-open':'')+'" aria-hidden="true">'+_botChevronSvg('bot-chev-ico is-sm')+'</span>'+
    '<span class="bot-activity-glyph" aria-hidden="true"><span class="bot-activity-dot"></span></span>'+
    '<span class="bot-activity-label">'+_botEsc(primary)+'</span>'+
    (meta ? '<span class="bot-activity-meta'+(jobs.length > 1 && issue ? ' is-alert' : '')+'">'+_botEsc(meta)+'</span>' : '')+
    '</button>'+details+'</div>';
}


function _botBackgroundTask(m, taskId = '') {
  const tasks = typeof data !== 'undefined' && data?.tasks;
  if (!Array.isArray(tasks)) return null;
  if (tasks !== _backgroundTasksSource) {
    _backgroundTasksSource = tasks;
    _backgroundByTask = new Map();
    _backgroundByMatter = new Map();
    for (const task of tasks) {
      const t = !task.background_activity && task.background_reports?.length
        ? {...task, background_activity:task.background_reports[0]} : task;
      if (!backgroundLabel(t.background_activity)) continue;
      _backgroundByTask.set(t.id, t);
      for (const mid of t.background_activity.matter_ids || []) _backgroundByMatter.set(mid, t);
    }
  }
  const fp = String(m?.source_fingerprint || '');
  const directId = m?.task_id || (fp.startsWith('task:') || fp.startsWith('cand:') ? fp.slice(5) : '');
  const task = _backgroundByTask.get(taskId) || _backgroundByTask.get(directId) || _backgroundByMatter.get(m?.id);
  return task && (!m?.line || task.line === m.line) ? task : null;
}

function _botSearchStatusMeta(m) {
  const background = _botBackgroundTask(m);
  const b = String(m?.bucket || '').toLowerCase();
  const sb = String(m?.sub_bucket || '').toLowerCase();
  if (background) {
    const bgAct = background.background_activity || {};
    const bgLbl = backgroundLabel(bgAct);
    const bgTone = bgAct.state === 'failed' ? 'danger' : (bgAct.state === 'stale' ? 'warn' : 'active');
    const fgActive = b !== 'archived' && (
      (b === 'tracking' && (sb === 'running' || sb === 'blocked'))
      || (b === 'todo' && (sb === 'urgent' || sb === 'decision'))
    );
    if (fgActive) {
      const fgLbl = sb === 'blocked' ? botUiText('卡住') : (sb === 'urgent' ? botUiText('急件') : (sb === 'decision' ? botUiText('待拍板') : botUiText('进行中')));
      const fgTone = (sb === 'blocked' || sb === 'urgent') ? 'danger' : (sb === 'decision' ? 'warn' : bgTone);
      return { label: `${fgLbl} · ${bgLbl}`, tone: fgTone, time: '' };
    }
    return { label: bgLbl, tone: bgTone, time: '' };
  }
  const sm = m?.search_match;
  if (b === 'archived') return { label: botUiText('已完成'), tone: 'muted', time: String(m?.one_line_meta || '') };
  if (b === 'todo') {
    if (sb === 'urgent') return { label: botUiText('急件'), tone: 'danger', time: '' };
    if (sb === 'decision') return { label: botUiText('待拍板'), tone: 'warn', time: '' };
    if (sb === 'verify') return { label: botUiText('待验收'), tone: 'ok', time: '' };
    if (sb === 'recent_done') return { label: botUiText('近期完成'), tone: 'ok', time: '' };
    return { label: botUiText('待处理'), tone: 'warn', time: '' };
  }
  if (b === 'tracking') {
    if (sb === 'blocked') return { label: botUiText('卡住'), tone: 'danger', time: '' };
    if (sb === 'running') return { label: botUiText('进行中'), tone: 'active', time: '' };
    if (sb === 'followup') return { label: botUiText('未竟追踪'), tone: 'muted', time: '' };
    if (sb === 'waiting_ext') return { label: '等外部', tone: 'muted', time: '' };
    return { label: botUiText('进行中'), tone: 'active', time: '' };
  }
  return { label: sb === 'muted' ? '已静默' : '信息', tone: 'muted', time: '' };
}

function _botSearchSnippetSrcLabel(src) {
  if (src === 'digest') return '摘要';
  if (src === 'node') return '子节点';
  if (src === 'goal') return '所属专项';
  if (src === 'line') return botUiText('工作线');
  if (src === 'verify') return '验收';
  return '';
}

function _botMatterDisplayTitle(m, fallbackRaw = '') {
  if (typeof resolveMatterDisplayTitle === 'function') {
    return resolveMatterDisplayTitle(m, fallbackRaw);
  }
  return String(fallbackRaw || m?.title || '').trim();
}

function _botMatterGoalTitle(m) {
  if (typeof findGoalTitleForItem === 'function') {
    return findGoalTitleForItem(m);
  }
  return String(m?.goal_title || '').trim();
}

function _botGoalMarkedTitleHtml(titleHtml, goalTitle) {
  if (!goalTitle) return titleHtml;
  return `<span class="bot-goal-marked-title">${titleHtml}<span class="bot-row-goal-mark" role="img" aria-label="所属专项：${_botEsc(goalTitle)}">${ICONS.target}</span></span>`;
}

function _renderBotSearchMode({ ws, query, filterByBotOwner, activeBot }) {
  const cleanQ = String(query || '').trim();
  const terms = _botSearchTerms(cleanQ);
  const serverMatch = ws?.search && String(ws.search.query || '').trim() === cleanQ;
  const isPending = Boolean(botState.searchLoading || !serverMatch);
  const rawItems = serverMatch
    ? (Array.isArray(ws.search.items) ? ws.search.items : [])
    : _botFallbackSearchItems(ws, cleanQ, terms);
  const scopedItems = filterByBotOwner
    ? rawItems.filter(m => _isCurrentBotRailItem(m, activeBot))
    : rawItems;

  const bucketOrder = [
    { id: 'tracking', label: botUiText('进行中') },
    { id: 'todo', label: botUiText('待处理') },
    { id: 'info', label: '信息' },
    { id: 'archived', label: botUiText('已完成') },
  ];
  const byBucket = { tracking: [], todo: [], info: [], archived: [] };
  for (const m of scopedItems) {
    const b = String(m.bucket || 'archived').toLowerCase();
    if (byBucket[b]) byBucket[b].push(m);
    else byBucket.archived.push(m);
  }
  const serverCounts = (!filterByBotOwner && serverMatch && ws.search.counts) ? ws.search.counts : null;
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
    ? `找到 ${bucketCounts.all} 条相关任务`
    : (isPending ? '正在搜索…' : '未找到匹配任务');

  const lineList = Array.isArray(ws?.lines) ? ws.lines : [];
  const curLineObj = botState.line ? lineList.find(l => l.id === botState.line) : null;
  const scopeLabel = filterByBotOwner
    ? `仅 ${activeBot.name}`
    : (curLineObj ? `仅 ${curLineObj.name}` : '');

  const showFilterChips = bucketCounts.all > 0 && (nonEmptyBuckets.length > 1 || activeFilter !== 'all');
  const filtersHtml = showFilterChips
    ? `<div class="bot-search-filters" role="tablist" aria-label="按状态筛选搜索结果">
        <button type="button" role="tab" class="bot-search-chip${activeFilter === 'all' ? ' is-active' : ''}" aria-selected="${activeFilter === 'all'}" data-cmd="botv4searchfilter" data-key="all">${botUiText('全部')} <span class="bot-search-chip-n">${bucketCounts.all}</span></button>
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
    const canBroaden = Boolean(botState.line || filterByBotOwner);
    const emptyHtml = `<div class="bot-search-empty" data-bot-key="search-empty">
      <div class="bot-search-empty-title">${isPending ? botUiText('正在搜索相关任务…') : `未找到「${_botEsc(cleanQ)}」相关任务`}</div>
      <div class="bot-search-empty-hint">${isPending ? botUiText('请稍候') : '可尝试更换关键词，或用空格分隔多个词同时匹配标题与摘要'}</div>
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

    const displayTitle = _botMatterDisplayTitle(m);
    const focusedTitle = _botFocusTitleForSearch(displayTitle, terms);
    const titleHtml = _botHighlightSearchHtml(focusedTitle, terms);

    const rawSnippet = String(sm.snippet || '').trim();
    const snippetSource = String(sm.snippet_source || '');
    const titleMatched = sm.title_matched !== undefined
      ? Boolean(sm.title_matched)
      : terms.some(t => displayTitle.toLowerCase().includes(t.toLowerCase()));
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
    const verifyTagHtml = (isArchived && m.verify_label && !_botBackgroundTask(m))
      ? `<span class="bot-verify-tag is-${_botVerifyTagClass(m.verify_source)}">${_botHighlightSearchHtml(m.verify_label, terms)}</span>`
      : '';
    const showProj = Boolean(m.line_name && m.line_name !== '全局');
    const projHtml = showProj
      ? `<span class="bot-search-proj">${_botHighlightSearchHtml(m.line_name, terms)}</span>`
      : '';
    const timeHtml = st.time ? `<span class="bot-search-time">${_botEsc(st.time)}</span>` : '';
    const isPinnedSearch = Number(m.pinned_at || 0) > 0;
    const pinBadgeHtml = isPinnedSearch
      ? `<span class="bot-search-pin" title="${botUiText('已置顶')}" aria-label="${botUiText('已置顶')}">${_botPinIcoSvg(false, 'bot-search-pin-ico')}</span>`
      : '';
    const goalTitle = _botMatterGoalTitle(m);
    const previewAttrs = _botMatterPreviewAttrs(m, grpId, goalTitle);

    return `<button type="button" class="bot-search-item${isSel ? ' is-active' : ''}${isCursor ? ' is-cursor' : ''}${isArchived ? ' is-archived' : ''}${isPinnedSearch ? ' is-pinned' : ''}" data-cmd="botselectmatter" data-key="${_botEsc(m.id)}" data-bot-key="sitem:${_botEsc(m.id)}" data-search-idx="${idx}" aria-current="${isSel ? 'true' : 'false'}" ${previewAttrs}>
      <span class="bot-search-item-head">
        <span class="bot-search-dot is-${_botEsc(st.tone)}" aria-hidden="true"></span>
        ${_botGoalMarkedTitleHtml(`<span class="bot-search-item-title">${titleHtml}</span>`, goalTitle)}
        ${pinBadgeHtml}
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
    { tab: 'todo', sub: 'urgent', label: botUiText('急件'), count: Number(counts.todo_urgent || 0), tone: 'warn' },
    { tab: 'tracking', sub: 'blocked', label: botUiText('卡住 / 超时'), count: blockedN, tone: 'warn' },
    { tab: 'todo', sub: 'decision', label: botUiText('待拍板'), count: Number(counts.todo_decision || 0), tone: '' },
    { tab: 'todo', sub: 'verify', label: botUiText('待验收'), count: Number(counts.todo_verify || 0), tone: '' },
    { tab: 'tracking', sub: 'running', label: botUiText('执行中'), count: Number(counts.tracking_running || 0), tone: '' },
    { tab: 'tracking', sub: 'followup', label: botUiText('未竟追踪'), count: Number(counts.tracking_followup || 0), tone: '' },
    { tab: 'tracking', sub: 'waiting_ext', label: botUiText('等外部回复'), count: Number(counts.tracking_waiting_ext || 0), tone: '' },
    { tab: 'todo', sub: 'recent_done', label: botUiText('近期完成'), count: Number(counts.todo_recent_done || 0), tone: 'ok' },
  ];
  const subCandidates = rawSubs.filter(opt => opt.count > 0 || (curSub && curSub !== 'all' && curSub === opt.sub));
  const nonEmptyTodoSubs = rawSubs.filter(opt => opt.tab === 'todo' && opt.count > 0);
  const nonEmptyTrackingSubs = rawSubs.filter(opt => opt.tab === 'tracking' && opt.count > 0);
  const isTodoAggSel = curTab === 'todo' && (!curSub || curSub === 'all');
  const isTrackingAggSel = curTab === 'tracking' && (!curSub || curSub === 'all');
  const primaryOpts = [
    { tab: 'all', sub: 'all', label: botUiText('全部任务'), count: allN, tone: '' },
  ];
  const todoDistinctFromAll = allN <= 0 || todoN < allN;
  const trackingDistinctFromAll = allN <= 0 || trackingN < allN;
  const showTodoAgg = isTodoAggSel || (todoDistinctFromAll && (nonEmptyTodoSubs.length >= 2 || (todoN > 0 && nonEmptyTodoSubs.length === 0)));
  const showTrackingAgg = isTrackingAggSel || (trackingDistinctFromAll && (nonEmptyTrackingSubs.length >= 2 || (trackingN > 0 && nonEmptyTrackingSubs.length === 0)));
  if (showTodoAgg) {
    primaryOpts.push({ tab: 'todo', sub: 'all', label: botUiText('仅待处理'), count: todoN, tone: '' });
  }
  if (showTrackingAgg) {
    primaryOpts.push({ tab: 'tracking', sub: 'all', label: botUiText('仅进行中'), count: trackingN, tone: blockedN > 0 ? 'warn' : '' });
  }
  return { primaryOpts, subCandidates };
}

function _botActiveFilterLabel(tab, sub) {
  const t = String(tab || 'all');
  const s = String(sub || 'all');
  const subLabels = {
    urgent: botUiText('急件'),
    blocked: botUiText('卡住 / 超时'),
    decision: botUiText('待拍板'),
    verify: botUiText('待验收'),
    running: botUiText('执行中'),
    followup: '未竟追踪',
    waiting_ext: '等外部回复',
    recent_done: botUiText('近期完成'),
  };
  if (s && s !== 'all' && subLabels[s]) return subLabels[s];
  if (t === 'todo') return botUiText('仅待处理');
  if (t === 'tracking') return botUiText('仅进行中');
  return botUiText('全部任务');
}

function _botIsFilterActive() {
  return botState.tab !== 'info' && botState.tab !== 'goals' && (botState.tab !== 'all' || (Boolean(botState.sub) && botState.sub !== 'all'));
}

function _botWorklineIconKey(lineObj) {
  if (!lineObj || !String(lineObj.id || '').trim()) return 'layers';
  const lid = String(lineObj.id || '').trim();
  const hasRoot = Boolean(String(lineObj.root_path || lineObj?.context?.root_path || '').trim());
  if (lid === 'personal' && !hasRoot) return 'briefcase';
  return 'folder';
}

function _renderBotRecentGroup(verifyItems, recentItems, reserveCaretSlot) {
  const collapsed = Boolean(botState.collapsedGroups.recent_done);
  const archivable = recentItems.filter(m => !m._recentFallbackActive);
  const unread = archivable.filter(m => !_isBotMatterSeen(m)).length;
  const fallbackOnly = !verifyItems.length && !archivable.length;
  const pendingHint = verifyItems.length ? `<span class="bot-grp-sub-hint">${verifyItems.length} 项待验收</span>` : '';
  const unreadHint = unread ? `<span class="bot-grp-sub-hint is-unread">${unread} ${botUiText('未读')}</span>` : '';
  const batchButton = (items, cmd, label) => {
    if (!items.length) return '';
    const revisions = Object.fromEntries(items.map(m => [m.id, m.revision]));
    return `<button type="button" class="bot-grp-act-btn" data-cmd="${cmd}" data-revisions="${_botEsc(JSON.stringify(revisions))}">${label}</button>`;
  };
  const verifyBtn = batchButton(verifyItems, 'botackallverify', '全部验收');
  const archiveBtn = batchButton(archivable, 'botackallrecent', botUiText('全部归档'));
  const total = verifyItems.length + recentItems.length;
  const head = `<div class="bot-v4-grp-head is-recent-done${fallbackOnly ? ' is-fallback-only' : ''}">
    <button type="button" class="bot-v4-grp-lbl" data-cmd="bottogglegrp" data-key="recent_done" aria-expanded="${!collapsed}"><span class="bot-grp-caret${collapsed ? '' : ' is-open'}" aria-hidden="true">${_botChevronSvg('bot-chev-ico is-sm')}</span>${_botGroupGlyphHtml(verifyItems.length ? 'verify' : 'recent_done')}<span>${botUiText('近期完成')}</span>${pendingHint || unreadHint}</button>
    <span class="bot-v4-grp-right">${collapsed ? '' : verifyBtn || archiveBtn}<span class="bot-v4-grp-cnt">${total}</span></span>
  </div>`;
  const renderRows = (items, group) => items.map(m => _renderLeftMatterRowHtml(m, group, { reserveCaretSlot })).join('');
  let body = '';
  if (!collapsed) {
    if (verifyItems.length) {
      body += `<div class="bot-v4-grp-list" data-bot-key="grp:verify">${renderRows(verifyItems, 'verify')}</div>`;
    }
    if (verifyItems.length && archivable.length) {
      body += `<div class="bot-v4-grp-head"><span>可归档${unreadHint}</span>${archiveBtn}</div>`;
    }
    if (recentItems.length) {
      body += `<div class="bot-v4-grp-list" data-bot-key="recent-list">${renderRows(recentItems, 'recent_done')}</div>`;
    }
  }
  return `<section class="bot-v4-grp is-recent-done-grp${fallbackOnly ? ' is-fallback-only' : ' has-pending-recent'}${unread ? ' has-unread-recent' : ''}${collapsed ? ' is-collapsed' : ''}${reserveCaretSlot ? ' has-tree-rows' : ''}" data-bot-key="grp:recent_done">${head}${body}</section>`;
}

let _lastBotRailActiveCountCache = { key: '', countsTotal: -1, value: 0 };

function _isBotActiveActionableMatter(m) {
  if (!m || typeof m !== 'object') return false;
  if (m.bucket === 'tracking') return true;
  if (m.bucket === 'todo' && m.sub_bucket !== 'recent_done') return true;
  return false;
}

function _countActiveMattersInGroups(groups, pred = null) {
  if (!Array.isArray(groups)) return 0;
  const seen = new Set();
  for (const grp of groups) {
    if (!grp || grp.id === 'recent_done' || grp.id === 'digest' || grp.id === 'muted') continue;
    const items = Array.isArray(grp.items) ? grp.items : [];
    for (const m of items) {
      if (!m || !m.id || seen.has(m.id)) continue;
      if (!_isBotActiveActionableMatter(m)) continue;
      if (pred && !pred(m)) continue;
      seen.add(m.id);
    }
  }
  return seen.size;
}

function _resolveBotRailActiveMattersCount({
  ws,
  counts,
  effCounts,
  lines,
  activeBot,
  effectiveScope,
  rawGroups,
  scopedGroups,
  isMatterFiltered,
} = {}) {
  const safeCounts = (effCounts && typeof effCounts === 'object')
    ? effCounts
    : ((counts && typeof counts === 'object') ? counts : {});
  const countsAll = safeCounts.all !== undefined
    ? Number(safeCounts.all || 0)
    : (Number(safeCounts.todo ?? safeCounts.action_required ?? 0) + Number(safeCounts.tracking ?? safeCounts.in_progress ?? 0));
  const curLine = String(botState.line || '').trim();
  const hasWsCounts = Boolean(ws && ws.counts && typeof ws.counts === 'object');
  const wsLine = hasWsCounts ? String(ws.line || '').trim() : '';
  const wsLineAligned = hasWsCounts && wsLine === curLine;
  const hasUnfilteredGroups = !isMatterFiltered && !String(botState.query || '').trim();

  // Single-track per-Bot ownership mode (`_isItemOwnedByBot`):
  // prefer `ws.matters` (unfiltered active pool) or `scopedGroups` (when `ws.matters` is omitted).
  if (typeof _isItemOwnedByBot === 'function' && effectiveScope === 'current' && activeBot?.id) {
    const botKey = activeBot.is_master ? 'master' : String(activeBot.id || 'master');
    const cacheKey = `owner:${botKey}:${curLine}`;
    const hasWsMatters = Array.isArray(ws?.matters) && ws.matters.length > 0;
    if (wsLineAligned && (hasWsMatters || hasUnfilteredGroups)) {
      const val = hasWsMatters
        ? Number(effCounts?.all ?? ws.matters.filter(m => _isBotActiveActionableMatter(m) && _isCurrentBotRailItem(m, activeBot)).length)
        : _countActiveMattersInGroups(scopedGroups);
      _lastBotRailActiveCountCache = { key: cacheKey, countsTotal: countsAll, value: val };
      return val;
    }
    if (wsLineAligned) {
      const filteredVal = _countActiveMattersInGroups(scopedGroups);
      if (_lastBotRailActiveCountCache.key === cacheKey) {
        return Math.max(filteredVal, _lastBotRailActiveCountCache.value);
      }
      return filteredVal;
    }
    if (hasWsCounts && !wsLine && curLine && hasUnfilteredGroups) {
      return _countActiveMattersInGroups(rawGroups, m => m.line === curLine && _isCurrentBotRailItem(m, activeBot));
    }
    return 0;
  }

  // Sub-bot bound line scope
  const filterBySubBotLine = effectiveScope === 'current' && Boolean(activeBot && !activeBot.is_master && activeBot.line);
  if (filterBySubBotLine) {
    const botLine = String(activeBot.line || '').trim();
    const cacheKey = `botline:${botLine}:${curLine}`;
    if (wsLineAligned) {
      if (curLine && curLine === botLine) {
        _lastBotRailActiveCountCache = { key: cacheKey, countsTotal: countsAll, value: countsAll };
        return countsAll;
      }
      if (hasUnfilteredGroups) {
        const val = _countActiveMattersInGroups(scopedGroups);
        _lastBotRailActiveCountCache = { key: cacheKey, countsTotal: countsAll, value: val };
        return val;
      }
      if (!curLine) {
        const lineEntry = Array.isArray(lines) ? lines.find(l => l && l.id === botLine) : null;
        const est = Number(lineEntry?.todo_count || 0) + Number(activeBot?.matter_stats?.tracking || 0);
        if (_lastBotRailActiveCountCache.key === cacheKey && _lastBotRailActiveCountCache.countsTotal === countsAll) {
          return _lastBotRailActiveCountCache.value;
        }
        return est;
      }
      return _countActiveMattersInGroups(scopedGroups);
    }
    if (hasWsCounts && !wsLine && curLine && hasUnfilteredGroups) {
      return _countActiveMattersInGroups(rawGroups, m => m.line === curLine && (!m.line || m.line === botLine));
    }
    return 0;
  }

  // Global / workline-scoped view
  if (wsLineAligned) {
    return countsAll;
  }
  if (hasWsCounts && !wsLine && curLine && hasUnfilteredGroups) {
    return _countActiveMattersInGroups(rawGroups, m => m.line === curLine);
  }
  if (!hasWsCounts && !curLine && typeof data !== 'undefined' && data?.bot?.counts) {
    const bc = data.bot.counts;
    return bc.all !== undefined
      ? Number(bc.all || 0)
      : (Number(bc.todo ?? bc.action_required ?? 0) + Number(bc.tracking ?? bc.in_progress ?? 0));
  }
  return 0;
}

function _renderBotLeftRailHtml() {
  const ws = botState.workspace || {};
  const counts = ws.counts || {};
  const lines = Array.isArray(ws.lines) ? ws.lines : [];
  const cd = ws.cooldown || {};
  const hasCd = Number(cd.active_count || 0) > 0 || Boolean(cd.auto_paused);
  const pendingProps = Number(ws.pending_proposals_count || 0);
  const activeBot = _getActiveBotMember();
  const subBots = _getBotGroupMembers().filter(b => !b.is_master);
  const hasSubBots = subBots.length > 0;
  const effectiveScope = _botRailScope(activeBot, hasSubBots);
  const filterByBotOwner = effectiveScope === 'current' && Boolean(activeBot?.id);
  const activeOwnerBotId = filterByBotOwner ? (activeBot.is_master ? 'master' : String(activeBot.id || 'master')) : '';
  const showAllBotsTag = hasSubBots && effectiveScope === 'all';
  const boundLine = _botRailBoundLine(activeBot, effectiveScope);
  const pickerLines = boundLine ? lines.filter(l => l.id === boundLine) : lines;
  const scopeName = showAllBotsTag ? botUiText('全组') : (activeBot?.name || botUiText('全部'));
  const panelOpen = _isBotRightPanelOpen();
  const isNarrow = _botIsNarrow();

  const rawMattersAll = Array.isArray(ws.matters) ? ws.matters : [];
  const rawArchivedAll = Array.isArray(ws.archived_matters) ? ws.archived_matters : [];
  const scopedMattersAll = filterByBotOwner
    ? rawMattersAll.filter(m => _isCurrentBotRailItem(m, activeBot))
    : rawMattersAll;
  const scopedArchived = filterByBotOwner
    ? rawArchivedAll.filter(m => _isCurrentBotRailItem(m, activeBot))
    : rawArchivedAll;
  const effCounts = filterByBotOwner
    ? _computeScopedMatterCounts(scopedMattersAll, scopedArchived)
    : counts;
  const scopedTodoByLine = {};
  if (filterByBotOwner) {
    for (const m of scopedMattersAll) {
      if (m && m.bucket === 'todo' && m.sub_bucket !== 'recent_done') {
        const lid = String(m.line || '');
        scopedTodoByLine[lid] = (scopedTodoByLine[lid] || 0) + 1;
      }
    }
  }

  const lineOpts = [
    ...(boundLine ? [] : [{
      value: '',
      label: botUiText('全部工作线'),
      badge: globalThis.ApliotI18n?.getLocale()==='en' ? String(pickerLines.length) : `${pickerLines.length} 线`,
      shortLabel: globalThis.ApliotI18n?.getLocale()==='en' ? `${scopeName} · ${pickerLines.length}` : `${scopeName} · ${pickerLines.length} 线`,
      icon: 'layers',
      selected: !botState.line,
    }]),
    ...pickerLines.map(l => {
      const lTodo = filterByBotOwner ? Number(scopedTodoByLine[l.id] || 0) : Number(l.todo_count || 0);
      return {
        value: l.id,
        label: l.id === 'personal' ? botUiText(l.name) : l.name,
        shortLabel: showAllBotsTag ? `${botUiText('全组')} · ${l.id === 'personal' ? botUiText(l.name) : l.name}` : l.name,
        badge: lTodo > 0 ? String(lTodo) : '',
        icon: _botWorklineIconKey(l),
        selected: (boundLine || botState.line) === l.id,
      };
    }),
  ];

  if (boundLine && !lineOpts.length) {
    lineOpts.push({ value: boundLine, label: '绑定项目不可用', icon: 'folder', selected: true, disabled: true });
  }

  const linePickerHtml = typeof richPicker === 'function'
    ? richPicker({
      id: 'botV4LinePicker',
      name: 'bot_v4_line',
      title: botUiText('切换工作线'),
      ariaLabel: botUiText('切换工作线'),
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
    const timerTxt = cd.auto_paused ? botUiText('已暂停') : _botFmtCountdown(cd.next_remaining_seconds);
    cooldownHtml = `<div class="bot-cd-bar${cd.auto_paused ? ' is-paused' : ''}">
      <button type="button" class="bot-cd-main" data-cmd="botcooltogglepanel" data-key="">
        <span class="bot-cd-dot" aria-hidden="true"></span>
        <span class="bot-cd-label">${_botEsc(cdLabel)}</span>
        <span class="bot-cd-timer">${_botEsc(timerTxt)}</span>
      </button>
      <button type="button" class="bot-cd-pause-btn" data-cmd="botcoolglobalpause" data-key="${cd.auto_paused ? 'resume' : 'pause'}">${cd.auto_paused ? botUiText('恢复') : botUiText('暂停')}</button>
    </div>`;
    if (botState.cooldownPanelOpen && cdItems.length) {
      cooldownHtml += `<div class="bot-cd-drawer">${cdItems.map(it => `<div class="bot-cd-item">
        <div class="bot-cd-item-title">${_botEsc(it.title)}</div>
        <div class="bot-cd-item-acts">
          <span class="bot-cd-item-rem">${it.status === 'paused' ? botUiText('已暂停') : _botFmtCountdown(it.remaining_seconds)}</span>
          <button type="button" class="bot-mini-btn" data-cmd="botcoolop" data-id="${_botEsc(it.id)}" data-op="send_now" data-rev="${it.revision}">立即发</button>
          <button type="button" class="bot-mini-btn is-danger" data-cmd="botcoolop" data-id="${_botEsc(it.id)}" data-op="cancel" data-rev="${it.revision}">撤回</button>
        </div>
      </div>`).join('')}</div>`;
    }
  }

  const isInbox = botState.tab === 'info';
  const showHistory = Boolean(taskHistoryOpen) && !isInbox;
  const isGoalsTab = botState.tab === 'goals' && !isInbox && !showHistory;
  const isMatterFiltered = _botIsFilterActive();
  const isFiltered = isMatterFiltered || showHistory;
  const infoCount = Number(effCounts.info || 0);
  const activeFilterLbl = showHistory ? '最近会话' : _botActiveFilterLabel(botState.tab, botState.sub);
  const goalsSummary = typeof getBotGoalsSummary === 'function' ? getBotGoalsSummary(botState.line, activeOwnerBotId) : { count: 0, hasWarn: false };

  // Optional search bar
  const hasQueryText = Boolean(String(botState.query || '').length);
  const hasActiveSearch = Boolean(botState.searchOpen && String(botState.query || '').trim());
  const searchBarHtml = botState.searchOpen
    ? `<div class="bot-v4-search-row">
        <div class="bot-v4-search-box${botState.searchLoading ? ' is-loading' : ''}">
          <span class="bot-v4-search-ico" aria-hidden="true"><svg class="icon icon-xs" viewBox="0 0 24 24"><circle cx="11" cy="11" r="7"/><path d="m20 20-3.8-3.8"/></svg></span>
          <input id="botV4SearchInput" type="search" value="${_botEsc(botState.query)}" placeholder="搜索标题、摘要或项目…" aria-label="${botUiText('搜索任务')}" autocomplete="off" spellcheck="false">
          ${hasQueryText ? '<button type="button" class="bot-v4-search-clear-in" data-cmd="botv4searchclearinput" aria-label="清空关键词" title="清空关键词"><svg class="icon icon-xs" viewBox="0 0 24 24" aria-hidden="true"><path d="M18 6 6 18"/><path d="m6 6 12 12"/></svg></button>' : ''}
        </div>
        <button type="button" class="bot-v4-search-cancel" data-cmd="botv4searchclear" aria-label="关闭搜索">${botUiText('取消')}</button>
      </div>`
    : '';

  // Keep task rows, search, archived items and counts in the same scope.
  const rawGroups = Array.isArray(ws.groups) ? ws.groups : [];
  const scopedGroups = filterByBotOwner
    ? rawGroups.map(g => ({
      ...g,
      items: (Array.isArray(g.items) ? g.items : []).filter(m => _isCurrentBotRailItem(m, activeBot)),
    }))
    : rawGroups;

  const canShowPinnedGrp = !isInbox && !isGoalsTab && !showHistory;
  const includeArchivedInPinned = canShowPinnedGrp && botState.tab === 'all' && (!botState.sub || botState.sub === 'all');
  const pinnedMap = new Map();
  if (canShowPinnedGrp) {
    for (const grp of scopedGroups) {
      for (const m of (Array.isArray(grp.items) ? grp.items : [])) {
        if (m && Number(m.pinned_at || 0) > 0 && !pinnedMap.has(m.id)) pinnedMap.set(m.id, m);
      }
    }
    if (includeArchivedInPinned) {
      for (const m of scopedArchived) {
        if (m && Number(m.pinned_at || 0) > 0 && !pinnedMap.has(m.id)) pinnedMap.set(m.id, m);
      }
    }
  }
  const pinnedItems = Array.from(pinnedMap.values()).sort((a, b) => (
    (Number(b.pinned_at || 0) - Number(a.pinned_at || 0))
    || (Number(b.updated_at || b.created_at || 0) - Number(a.updated_at || a.created_at || 0))
  ));
  const pinnedIds = new Set(pinnedItems.map(m => m.id));
  let baseGroups = pinnedIds.size > 0
    ? [
      { id: 'pinned', label: botUiText('已置顶'), tone: 'pinned', items: pinnedItems },
      ...scopedGroups.map(g => ({
        ...g,
        items: (Array.isArray(g.items) ? g.items : []).filter(m => !pinnedIds.has(m.id)),
      })),
    ]
    : scopedGroups.map(g => ({ ...g, items: Array.isArray(g.items) ? [...g.items] : [] }));
  let archivedItems = (includeArchivedInPinned && pinnedIds.size > 0)
    ? scopedArchived.filter(m => !pinnedIds.has(m.id))
    : scopedArchived;
  // Preserve the owner row and its pin. Reuse normal status groups, never clone
  // a task into a second background section or mark an active job as delivered.
  if (canShowPinnedGrp) {
    const moves = new Map();
    const keep = m => {
      const task = _botBackgroundTask(m);
      if (!task) return true;
      const a = task.background_activity;
      const dest = ['failed','stale'].includes(a.state) ? 'blocked' : 'running';
      if (!moves.has(dest)) moves.set(dest, new Map());
      moves.get(dest).set(m.id,m);
      return false;
    };
    baseGroups = baseGroups.map(g => g.id === 'recent_done' ? { ...g, items: g.items.filter(keep) } : g);
    if (includeArchivedInPinned) archivedItems = archivedItems.filter(keep);
    for (const [id, targets] of moves) {
      const group = baseGroups.find(g => g.id === id);
      if (group) {
        group.items = [...group.items, ...Array.from(targets.values()).filter(m => !group.items.some(x => x.id === m.id))];
      } else {
        const label = id === 'running' ? botUiText('执行中') : botUiText('卡住 / 超时');
        baseGroups.push({id, label, items:Array.from(targets.values())});
      }
    }
  }
  const completedOpenNow = Boolean(botState.completedOpen || botState.query);
  // Active-selection fallback: if the user is viewing an older/archived unpinned completed task while
  // «已完成» is collapsed, keep that 1 active item visible in «近期完成» so the rail never loses context.
  if (canShowPinnedGrp && botState.tab === 'all' && (!botState.sub || botState.sub === 'all') && !completedOpenNow) {
    const activeVisibleIds = new Set();
    for (const g of baseGroups) {
      for (const it of (g.items || [])) {
        if (it?.id) activeVisibleIds.add(it.id);
      }
    }
    let fallbackArchived = archivedItems.find(m => m && !activeVisibleIds.has(m.id) && _isBotMatterSelected(m)) || null;
    if (!fallbackArchived) {
      const detMat = botState.activeDetail?.matter;
      const lineOk = (!botState.line || !detMat?.line || detMat.line === botState.line)
        && (!filterByBotOwner || _isCurrentBotRailItem(detMat, activeBot));
      if (detMat && detMat.bucket === 'archived' && lineOk && !pinnedIds.has(detMat.id) && !activeVisibleIds.has(detMat.id) && _isBotMatterSelected(detMat)) {
        fallbackArchived = detMat;
      }
    }
    if (fallbackArchived) {
      const fbItem = { ...fallbackArchived, _recentFallbackActive: true, is_seen: true };
      const rdIdx = baseGroups.findIndex(g => g.id === 'recent_done');
      if (rdIdx >= 0) {
        baseGroups[rdIdx] = { ...baseGroups[rdIdx], items: [fbItem, ...(baseGroups[rdIdx].items || [])] };
      } else {
        baseGroups = [...baseGroups, { id: 'recent_done', label: botUiText('近期完成'), tone: 'muted', items: [fbItem] }];
      }
    }
  }
  const nonEmptyGroups = baseGroups.filter(g => Array.isArray(g.items) && g.items.length > 0);
  const visibleItemsCount = nonEmptyGroups.reduce((acc, grp) => acc + grp.items.length, 0);
  const listHasTree = nonEmptyGroups.some(grp => grp.items.some(m => _botMatterHasTree(m)));
  const showCompletedSec = archivedItems.length > 0
    && !isInbox
    && botState.tab === 'all'
    && (!botState.sub || botState.sub === 'all');

  let listHtml = '';
  if (isGoalsTab && typeof renderBotGoalDirectoryHtml === 'function') {
    listHtml = renderBotGoalDirectoryHtml(botState.line, activeOwnerBotId);
  } else if (showHistory) {
    listHtml = renderTaskHistory({
      scopeLine: botState.line,
      botLine: '',
      ownerBotId: activeOwnerBotId,
      selectedId: getBotEmbeddedTaskId(),
      selectedCandidateId: (botState.rightMode === 'task' && botState.selectedTaskKind === 'candidate') ? String(botState.selectedTaskId || '') : '',
      selectedThreadId: (typeof page !== 'undefined' && page === 'agent' && typeof activeThread !== 'undefined' && activeThread?.id) ? String(activeThread.id) : '',
    });
  } else if (!nonEmptyGroups.length) {
    const emptyMsg = (filterByBotOwner && !isInbox && (!botState.sub || botState.sub === 'all') && botState.tab === 'all')
      ? `「${_botEsc(activeBot.name)}」暂无待处理或进行中任务`
      : (isInbox
        ? botUiText('信息箱暂无低优先信息')
        : (botState.sub && botState.sub !== 'all'
          ? `「${_botEsc(activeFilterLbl)}」暂无任务`
          : (botState.tab === 'todo'
            ? botUiText('待处理已清空')
            : (botState.tab === 'tracking' ? botUiText('暂无进行中任务') : botUiText('当前暂无待处理或进行中任务')))));
    const compactEmpty = showCompletedSec && !isInbox && !isFiltered;
    const emptyExitHtml = isInbox
      ? '<button type="button" class="bot-v4-empty-exit" data-cmd="botv4toggleinbox">返回任务列表</button>'
      : (isFiltered ? '<button type="button" class="bot-v4-empty-exit" data-cmd="botv4filterreset">查看全部任务</button>' : '');
    listHtml = `<div class="bot-v4-empty-list${compactEmpty ? ' is-compact' : ''}"><span>${emptyMsg}</span>${emptyExitHtml}</div>`;
  } else {
    const verifyGroup = nonEmptyGroups.find(g => g.id === 'verify');
    const recentGroup = nonEmptyGroups.find(g => g.id === 'recent_done');
    listHtml = nonEmptyGroups.map(grp => {
      if (grp === verifyGroup || grp === recentGroup) {
        if (verifyGroup && grp === recentGroup) return '';
        return _renderBotRecentGroup(verifyGroup?.items || [], recentGroup?.items || [], listHasTree);
      }
      const isHeadless = isInbox && grp.id === 'digest';
      const isMutedGrp = isInbox && grp.id === 'muted';
      let grpTone = { running: ' is-running', followup: ' is-followup', waiting_ext: ' is-waiting-ext' }[grp.id] || '';
      if (grp.id === 'pinned') grpTone = ' is-pinned';
      else if (grp.tone === 'danger') grpTone = ' is-danger';
      else if (grp.tone === 'warn' || grp.id === 'decision') grpTone = ' is-warn';
      else if (isMutedGrp) grpTone = ' is-muted';
      const grpCollapsed = isHeadless ? false : Boolean(botState.collapsedGroups[grp.id]);
      const rowsHtml = grpCollapsed ? '' : grp.items.map(m => _renderLeftMatterRowHtml(m, grp.id, { reserveCaretSlot: listHasTree })).join('');
      const grpGlyphHtml = _botGroupGlyphHtml(grp.id);
      const headHtml = isHeadless ? '' : `
        <div class="bot-v4-grp-head${grpTone}">
          <button type="button" class="bot-v4-grp-lbl" data-cmd="bottogglegrp" data-key="${_botEsc(grp.id)}" aria-expanded="${!grpCollapsed}"><span class="bot-grp-caret${grpCollapsed ? '' : ' is-open'}" aria-hidden="true">${_botChevronSvg('bot-chev-ico is-sm')}</span>${grpGlyphHtml}<span>${_botEsc(botUiText(grp.label))}</span></button>
          <span class="bot-v4-grp-right"><span class="bot-v4-grp-cnt">${grp.items.length}</span></span>
        </div>`;
      return `<section class="bot-v4-grp${isHeadless ? ' is-headless' : ''}${isMutedGrp ? ' is-muted-grp' : ''}${grp.id === 'pinned' ? ' is-pinned-grp' : ''}${grpCollapsed ? ' is-collapsed' : ''}${listHasTree ? ' has-tree-rows' : ''}" data-bot-key="grp:${_botEsc(grp.id)}">${headHtml}
        ${grpCollapsed ? '' : `<div class="bot-v4-grp-list">${rowsHtml}</div>`}
      </section>`;
    }).join('');
  }

  // Slim contextual bar shown ONLY for Inbox mode; list filters apply in-place via the topbar ≡ button without entering a sub-view
  const modeBarHtml = isInbox
    ? `<div class="bot-v4-inbox-bar" data-bot-key="inbox-bar">
        <span class="bot-v4-mode-title">
          <svg class="icon icon-xs" viewBox="0 0 24 24" aria-hidden="true"><polyline points="22 12 16 12 14 15 10 15 8 12 2 12"/><path d="M5.45 5.11 2 12v6a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-6l-3.45-6.89A2 2 0 0 0 16.76 4H7.24a2 2 0 0 0-1.79 1.11Z"/></svg>
          <span>${botUiText('信息箱')}</span>
          <span class="bot-v4-mode-cnt">${filterByBotOwner ? visibleItemsCount : infoCount}</span>
        </span>
        <button type="button" class="bot-v4-mode-reset is-inbox-exit" data-cmd="botv4toggleinbox" aria-label="${botUiText('退出信息箱，返回任务列表')}"><svg class="icon icon-xs" viewBox="0 0 24 24" aria-hidden="true"><path d="m15 18-6-6 6-6"/></svg><span>返回任务</span></button>
      </div>`
    : '';

  let completedHtml = '';
  if (!showHistory && !isGoalsTab && showCompletedSec) {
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
        ? `<button type="button" class="bot-completed-more" data-cmd="botexpandcompletedall">${globalThis.ApliotI18n?.getLocale?.() === 'en' ? `Show ${hiddenCompletedCount} more` : `展开其余 ${hiddenCompletedCount} 项`}</button>`
        : (botState.completedShowAll && archivedItems.length > limitN
          ? '<button type="button" class="bot-completed-more" data-cmd="botcollapsecompletedall">收起历史</button>'
          : ''))
      : '';
    const totalArchivedCnt = filterByBotOwner
      ? scopedArchived.length
      : (botState.query ? scopedArchived.length : Math.max(scopedArchived.length, Number(effCounts.archived || 0)));
    completedHtml = `<section class="bot-v4-grp bot-completed-grp${completedOpen ? ' is-open' : ' is-collapsed'}${nonEmptyGroups.length ? '' : ' is-leading'}" data-bot-key="grp:completed">
      <div class="bot-v4-grp-head is-completed">
        <button type="button" class="bot-v4-grp-lbl" data-cmd="bottogglecompleted" aria-expanded="${completedOpen}">
          <span class="bot-grp-caret${completedOpen ? ' is-open' : ''}" aria-hidden="true">${_botChevronSvg('bot-chev-ico is-sm')}</span>
          ${_botGroupGlyphHtml('completed')}
          <span>${botUiText('已完成')}</span>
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
  const filterTip = isFiltered ? (globalThis.ApliotI18n?.getLocale?.() === 'en' ? `Filter tasks (current: ${activeFilterLbl})` : `筛选任务（当前：${activeFilterLbl}）`) : botUiText('筛选任务');
  const inboxTip = isInbox
    ? botUiText('信息箱已开启 · 点击退出并返回任务列表')
    : (infoCount > 0 ? (globalThis.ApliotI18n?.getLocale?.() === 'en' ? `Inbox · ${infoCount} low-priority items` : `信息箱（${infoCount} 条低优先信息）`) : botUiText('信息箱（暂无低优先信息）'));
  const railToolsHtml = `<div class="bot-v4-rail-tools">
    <button type="button" class="bot-icon-btn${botState.searchOpen ? ' is-active' : ''}" data-cmd="botv4togglesearch" aria-label="${botUiText('搜索任务')}" title="${botUiText('搜索任务')}" data-tip="${botUiText('搜索任务')}"><svg class="icon icon-sm" viewBox="0 0 24 24" aria-hidden="true"><circle cx="11" cy="11" r="7"/><path d="m20 20-3.8-3.8"/></svg></button>
    <button type="button" class="bot-icon-btn bot-v4-filter-btn${isFiltered ? ' is-active is-filtered' : ''}" data-cmd="botv4filterpopover" data-active-filter="${isFiltered ? _botEsc(activeFilterLbl) : ''}" aria-haspopup="listbox" aria-expanded="false" aria-label="${_botEsc(filterTip)}" title="${_botEsc(filterTip)}" data-tip="${_botEsc(filterTip)}"><svg class="icon icon-sm" viewBox="0 0 24 24" aria-hidden="true"><path d="M4 6h16"/><path d="M7 12h10"/><path d="M10 18h4"/></svg>${isFiltered ? '<span class="bot-tool-dot" aria-hidden="true"></span>' : ''}</button>
    <button type="button" class="bot-icon-btn bot-v4-inbox-btn${isInbox ? ' is-active' : ''}" data-cmd="botv4toggleinbox" aria-pressed="${isInbox ? 'true' : 'false'}" aria-label="${_botEsc(inboxTip)}" title="${_botEsc(inboxTip)}" data-tip="${_botEsc(inboxTip)}"><svg class="icon icon-sm" viewBox="0 0 24 24" aria-hidden="true"><polyline points="22 12 16 12 14 15 10 15 8 12 2 12"/><path d="M5.45 5.11 2 12v6a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-6l-3.45-6.89A2 2 0 0 0 16.76 4H7.24a2 2 0 0 0-1.79 1.11Z"/></svg>${(!isInbox && infoCount > 0) ? `<span class="bot-tool-badge" aria-hidden="true">${infoCount > 99 ? '99+' : infoCount}</span>` : ''}</button>
    <button type="button" class="bot-icon-btn bot-v4-newchat${isFreeChat ? ' is-active' : ''}" data-cmd="botnewchat" aria-label="${botUiText('新会话')} (${newChatShortcut})" title="${globalThis.ApliotI18n?.getLocale?.() === 'en' ? `New chat · Scroll up for earlier chats (${newChatShortcut})` : `新会话（开启新上下文，历史会话仍可上滑查看，${newChatShortcut}）`}" data-tip="${botUiText('新会话')} (${newChatShortcut})" aria-current="${isFreeChat ? 'page' : 'false'}"><svg class="icon icon-sm" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 5v14"/><path d="M5 12h14"/></svg></button>
    <button type="button" class="bot-icon-btn mobile-only" data-cmd="botmobrailclose" aria-label="${botUiText('收起任务面板')}" title="${botUiText('收起任务面板')}"><svg class="icon icon-sm" viewBox="0 0 24 24" aria-hidden="true"><path d="M18 6 6 18"/><path d="m6 6 12 12"/></svg></button>
  </div>`;

  const railCls = [
    'bot-v4-rail',
    'is-right-panel',
    showHistory ? 'is-task-history' : '',
    !showHistory && isInbox ? 'is-inbox-mode' : '',
    (!isNarrow && !panelOpen) ? 'is-collapsed' : '',
    botState.mobileRailOpen ? 'is-mobile-open' : '',
  ].filter(Boolean).join(' ');

  const searchView = hasActiveSearch
    ? _renderBotSearchMode({ ws, query: botState.query, filterByBotOwner, activeBot })
    : null;

  const activeMattersCount = _resolveBotRailActiveMattersCount({
    ws,
    counts,
    effCounts,
    lines,
    activeBot,
    effectiveScope,
    rawGroups,
    scopedGroups,
    isMatterFiltered,
  });
  const railModeTabsHtml = (!hasActiveSearch && !isInbox)
    ? `<div class="bgt-rail-tabs" data-bot-key="rail-mode-tabs" role="tablist" aria-label="${botUiText('右侧视图切换')}">
        <button type="button" class="bgt-rail-tab${!isGoalsTab && !showHistory ? ' is-active' : ''}" data-cmd="botrailmode" data-key="matters" role="tab" aria-selected="${!isGoalsTab && !showHistory}">
          <span>${botUiText('任务')}</span>
          ${activeMattersCount > 0 ? `<span class="bgt-rail-tab-cnt">${activeMattersCount}</span>` : ''}
        </button>
        <button type="button" class="bgt-rail-tab${isGoalsTab ? ' is-active' : ''}" data-cmd="botrailmode" data-key="goals" role="tab" aria-selected="${isGoalsTab}">
          <span>${botUiText('专项')}</span>
          ${goalsSummary.count > 0 ? `<span class="bgt-rail-tab-cnt">${goalsSummary.count}</span>` : ''}
          ${goalsSummary.hasWarn ? '<span class="bgt-dot is-warn" aria-hidden="true"></span>' : ''}
        </button>
        <button type="button" class="bgt-rail-tab bgt-rail-tab-recent${showHistory ? ' is-active' : ''}" data-cmd="botrailmode" data-key="recent" role="tab" aria-selected="${showHistory}" aria-controls="botTaskList" title="${botUiText('切换最近任务与会话历史')}">
          <svg class="icon icon-xs" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/></svg>
          <span>${botUiText('最近任务')}</span>
        </button>
      </div>`
    : '';

  return `<aside id="botTaskPanel" class="${railCls}" aria-label="${botUiText('任务与进度')}">
    <div id="botTaskResizeHandle" class="ap-resize-handle is-right" data-bot-key="bot-task-resize-handle" data-resize-pane="botTask" role="separator" aria-orientation="vertical" aria-label="${botUiText('拖动调整右侧面板宽度，双击重置')}" tabindex="0"></div>
    <div class="bot-v4-rail-top">
      <div class="bot-v4-line-shell">
        <div class="bot-v4-line-wrap">${linePickerHtml}</div>
      </div>
      ${railToolsHtml}
    </div>
    ${searchBarHtml}
    ${railModeTabsHtml}
    ${hasActiveSearch ? searchView.metaHtml : `${cooldownHtml}${modeBarHtml}`}
    ${isGoalsTab && !hasActiveSearch && typeof renderBotGoalCreateHtml === 'function' ? renderBotGoalCreateHtml(goalsSummary.count) : ''}
    <div id="botTaskList" class="bot-v4-list-scroll">${hasActiveSearch ? searchView.listHtml : `${listHtml}${completedHtml}`}</div>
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

function _botPinIcoSvg(off = false, cls = 'bot-pin-ico') {
  if (off) {
    return `<svg class="${cls}" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 17v5"/><path d="M15 9.34V7a1 1 0 0 1 1-1 2 2 0 0 0 0-4H7.89"/><path d="M2 2l20 20"/><path d="M9 9v1.76a2 2 0 0 1-1.11 1.79l-1.78.9A2 2 0 0 0 5 15.24V16a1 1 0 0 0 1 1h11"/></svg>`;
  }
  return `<svg class="${cls}" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 17v5"/><path d="M9 10.76a2 2 0 0 1-1.11 1.79l-1.78.9A2 2 0 0 0 5 15.24V16a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1v-.76a2 2 0 0 0-1.11-1.79l-1.78-.9A2 2 0 0 1 15 10.76V7a1 1 0 0 1 1-1 2 2 0 0 0 0-4H8a2 2 0 0 0 0 4 1 1 0 0 1 1 1z"/></svg>`;
}

function _botPinDualGlyphHtml(isPinned) {
  if (!isPinned) return _botPinIcoSvg(false, 'bot-pin-ico');
  return `${_botPinIcoSvg(false, 'bot-pin-ico is-pin-on')}${_botPinIcoSvg(true, 'bot-pin-ico is-pin-off')}`;
}

function _botStatusLabel(st) {
  if (typeof _bgStatusLabel === 'function') return _bgStatusLabel(st);
  if (st === 'done') return botUiText('已完成');
  if (st === 'running') return botUiText('执行中');
  if (st === 'blocked' || st === 'failed') return '受阻';
  if (st === 'paused') return botUiText('已暂停');
  return botUiText('等待中');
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
  if (grpId === 'pinned') {
    return `<span class="bot-grp-glyph is-pinned" aria-hidden="true">${_botPinIcoSvg(false, 'bot-grp-pin-ico')}</span>`;
  }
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
    return `<span class="bot-grp-glyph is-ok" aria-hidden="true">${stripSvgTitle(_botStatusGlyphHtml('done'))}</span>`;
  }
  if (grpId === 'running') {
    return '';
  }
  if (grpId === 'followup') {
    return `<span class="bot-grp-glyph is-ring" aria-hidden="true">${stripSvgTitle(_botStatusGlyphHtml('waiting'))}</span>`;
  }
  if (grpId === 'waiting_ext') {
    return '<span class="bot-grp-glyph is-waiting-ext" aria-hidden="true">—</span>';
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
    today: { key: 'today', label: botUiText('今天'), items: [] },
    yesterday: { key: 'yesterday', label: botUiText('昨天'), items: [] },
    earlier: { key: 'earlier', label: botUiText('更早'), items: [] },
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
  if (
    /^L[0-3](?:\s*(?:极速(?:直出)?|直出|单体(?:追踪|直出)?|双步(?:闭环)?|编排|协同))?$/i.test(raw)
    || raw === '单任务'
    || /^待确认(?:启动|\s*[·•]\s*.*)?$/.test(raw)
  ) return '';
  const redundantByGrp = {
    pinned: new Set([
      '急件', '卡住', '待拍板', '待验收', '要求验收', '高风险', '目标终验', '待核验',
      '执行中', '进行中', '默许通过', '已完成', '未竟追踪', '追踪中', '等外部回复',
      '等待中', '信息摘要', '已折叠', '已静默', '已静默过滤',
    ]),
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

function _botMatterPreviewAttrs(m, grpId, goalTitle) {
  if (!m) return '';
  const rawTitle = _botMatterDisplayTitle(m);
  const previewRaw = String(m.preview_title || '').trim();
  const title = (previewRaw ? _botMatterDisplayTitle(m, previewRaw) : rawTitle).trim();
  if (!title) return '';
  const isArchived = m.bucket === 'archived' || grpId === 'completed';
  const sb = String(m.sub_bucket || grpId || '').trim();
  const metaParts = [
    String(m.line_name || '').trim(),
    String(m.line_short_path || '').trim(),
  ].filter(Boolean);
  const tipMeta = metaParts.join(' · ') || 'Veeco';

  const english = globalThis.ApliotI18n?.getLocale?.() === 'en';
  let tipStatus = botUiText('进行中');
  let tipTone = 'spin';
  if (isArchived) {
    tipStatus = m.verify_source === 'ignored'
      ? botUiText('已忽略')
      : (m.verify_label && m.verify_label !== '已完成' ? `${botUiText('已完成')} · ${botUiText(m.verify_label)}` : botUiText('已完成'));
    tipTone = m.verify_source === 'ignored' ? 'archived' : 'ok';
  } else if (sb === 'urgent') {
    tipStatus = botUiText('急件 · 需立即处理');
    tipTone = 'warn';
  } else if (sb === 'decision') {
    tipStatus = botUiText('待拍板');
    tipTone = 'cand';
  } else if (sb === 'verify') {
    const cleanMeta = _botVisibleRowMeta(m, 'verify');
    tipStatus = cleanMeta ? `${botUiText('待验收')} · ${botUiText(cleanMeta)}` : botUiText('待验收');
    tipTone = 'review';
  } else if (sb === 'recent_done') {
    const rdTag = botUiText(m.verify_label || '默许通过');
    tipStatus = english
      ? `Completed · ${_isBotMatterSeen(m) ? 'Read' : 'Unread'} (${rdTag})`
      : _isBotMatterSeen(m) ? `近期完成 · 已读（${rdTag}）` : `近期完成 · 未读（${rdTag}）`;
    tipTone = 'ok';
  } else if (sb === 'blocked') {
    tipStatus = botUiText('执行卡住');
    tipTone = 'warn';
  } else if (sb === 'running') {
    tipStatus = botUiText('进行中');
    tipTone = 'spin';
  } else if (sb === 'followup') {
    tipStatus = m.one_line_meta === '暂缓' ? botUiText('暂缓跟进 · 无运行中 Agent') : botUiText('未竟追踪 · 无运行中 Agent');
    tipTone = 'waiting';
  } else if (sb === 'waiting_ext') {
    tipStatus = botUiText('等待外部回复');
    tipTone = 'waiting';
  } else if (sb === 'digest') {
    tipStatus = botUiText('信息摘要');
    tipTone = 'archived';
  } else if (sb === 'muted') {
    tipStatus = '已静默';
    tipTone = 'archived';
  }

  const background = _botBackgroundTask(m);
  if (background) {
    const bgAct = background.background_activity || {};
    const bgText = backgroundLabel(bgAct) + ' · ' + backgroundSummary(bgAct);
    const hasLiveFg = !isArchived && (sb === 'running' || sb === 'blocked' || sb === 'urgent' || sb === 'decision');
    tipStatus = hasLiveFg ? `${tipStatus} · ${bgText}` : bgText;
    if (!hasLiveFg || sb === 'running') {
      tipTone = ['failed', 'stale'].includes(bgAct.state) ? 'warn' : 'spin';
    }
  }
  const dmSummary = _botDaemonSummary(m);
  if (dmSummary.running > 0) {
    const dmTxt = `${dmSummary.running} 个常驻运行中`;
    tipStatus = tipStatus ? `${tipStatus} · ${dmTxt}` : dmTxt;
    if (!isArchived || tipTone === 'archived') tipTone = dmSummary.unhealthy > 0 ? 'warn' : 'spin';
  } else if (dmSummary.abnormal > 0) {
    tipStatus = tipStatus ? `${tipStatus} · 常驻异常退出` : '常驻异常退出';
    tipTone = 'warn';
  }

  // Only surface concise step/stage progress inline inside the status row while active (never on finished/verify rows, and never append L0/L1/L2/L3 tier jargon)
  const isActiveProgress = !isArchived && (sb === 'running' || sb === 'blocked' || sb === 'waiting_ext');
  const ns = m.node_stats;
  if (isActiveProgress && m.is_multi_task && ns && Number(ns.total || 0) > 0) {
    const progText = `${Number(ns.done || 0)}/${Number(ns.total || 0)} ${english ? 'stages' : '阶段'}${m.collab_summary ? ` · ${m.collab_summary}` : ''}`;
    tipStatus = `${tipStatus} · ${progText}`;
  } else if (isActiveProgress && m.shadow_progress && Number(m.shadow_progress.total || 0) > 0) {
    const doneN = Number(m.shadow_progress.done || 0);
    const totN = Number(m.shadow_progress.total || 0);
    if (doneN < totN || sb === 'running') {
      tipStatus = `${tipStatus} · ${doneN}/${totN} ${english ? 'steps' : '步'}`;
    }
  }

  let tipSnippet = '';
  if (isArchived && m.dismiss_note) {
    tipSnippet = `${english ? 'Note: ' : '备注：'}${String(m.dismiss_note).trim()}`;
  }
  const isTaskMatter = Boolean(m.is_multi_task || m.shadow_progress || isArchived || sb === 'verify' || sb === 'recent_done' || sb === 'running' || sb === 'blocked');
  if (!tipSnippet && !goalTitle && !isTaskMatter && m.digest_md) {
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
    goalTitle ? `data-tip-goal="${_botEsc(goalTitle)}"` : '',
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
  if (!s) return botUiText('卡住');
  if (/权限|白名单|授权/.test(s)) return botUiText('缺权限');
  if (/证书|过期/.test(s)) return botUiText('证书过期');
  if (/超时|timeout/i.test(s)) return botUiText('已超时');
  if (/返工|打回|重做/.test(s)) return botUiText('待返工');
  if (/配额|限流|429/.test(s)) return botUiText('限流');
  if (/登录|扫码|验证码|2fa/i.test(s)) return botUiText('待登录');
  if (/审批|审核|拍板|确认/.test(s)) return botUiText('待确认');
  if (/报错|失败|异常|error|500/i.test(s)) return botUiText('执行报错');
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
  const titleKind = _botMatchTextTaskKind(_botMatterDisplayTitle(m));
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
    return `<span class="bot-row-glyph is-live is-kind-${_botEsc(safeKind)} is-phase-${phase}" data-glyph-kind="${_botEsc(safeKind)}" role="img" aria-label="${_botEsc(statusLbl)}" title="${_botEsc(tip)}">${svg}</span>`;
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
  const tip = semLbl ? `${botUiText('进行中')} · ${semLbl}` : botUiText('进行中');
  return `<span class="bot-row-live-ico is-kind-${_botEsc(kind)} is-phase-${phase}" data-glyph-kind="${_botEsc(kind)}" title="${_botEsc(tip)}" aria-hidden="true">${svg}</span>`;
}

function _botMatterHasTree(m) {
  if (!m || m.bucket !== 'tracking' || !m.is_multi_task) return false;
  const treeStages = Array.isArray(m.tree_stages) ? m.tree_stages : [];
  const flatPreview = Array.isArray(m.preview_nodes) ? m.preview_nodes : [];
  return treeStages.length > 0 || flatPreview.length > 0;
}

function _isBotMatterSelected(m) {
  if (!m) return false;
  if ((botState.rightMode === 'matter' || botState.rightMode === 'tracking') && botState.selectedMatterId === m.id) {
    return true;
  }
  if (botState.rightMode === 'task' && botState.selectedTaskId) {
    const fp = String(m.source_fingerprint || '');
    if (botState.selectedTaskKind === 'task' && fp === `task:${botState.selectedTaskId}`) return true;
    if (botState.selectedTaskKind === 'candidate' && fp === `cand:${botState.selectedTaskId}`) return true;
  }
  return false;
}

function _isBotMatterSeen(m) {
  if (!m) return false;
  if (m.is_seen || m._recentFallbackActive || m.bucket === 'archived') return true;
  const fp = String(m.source_fingerprint || '');
  if (fp.startsWith('task:')) {
    const tid = fp.slice(5).trim();
    if (tid && typeof data !== 'undefined' && Array.isArray(data?.tasks)) {
      const t = data.tasks.find(x => x && x.id === tid);
      const refTs = Number(t?.updated || m.updated_at || m.created_at || 0);
      if (t && Number(t.acked_at || 0) > 0 && Number(t.acked_at || 0) >= refTs) return true;
    }
  }
  return false;
}

function _renderLeftMatterRowHtml(m, grpId, opts = {}) {
  const isSel = _isBotMatterSelected(m);
  const background = _botBackgroundTask(m);
  const isFallbackActive = Boolean(m._recentFallbackActive);
  const isArchived = !background && !isFallbackActive && (m.bucket === 'archived' || grpId === 'completed');
  const isDanger = !isArchived && (m.sub_bucket === 'urgent' || m.sub_bucket === 'blocked');
  const treeStages = Array.isArray(m.tree_stages) ? m.tree_stages : [];
  const flatPreview = Array.isArray(m.preview_nodes) ? m.preview_nodes : [];
  const hasTree = !isArchived && _botMatterHasTree(m);
  const reserveCaretSlot = Boolean(opts.reserveCaretSlot) && !hasTree;
  const isExpanded = hasTree && _isBotMatterTreeExpanded(m.id);
  let hasVisibleActiveChild = false;

  const renderChildBtn = (nd, opts = {}) => {
    const ndSel = isSel && botState.selectedNodeId === nd.id;
    if (ndSel) hasVisibleActiveChild = true;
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
    const childBtnHtml = `<button type="button" class="bot-tree-child${ndSel ? ' is-active' : ''}${stCls}" data-cmd="botselectnode" data-matter="${_botEsc(m.id)}" data-node="${_botEsc(nd.id)}"${ndTitleAttr}>
      ${ndGlyphHtml}
      ${stepHtml}
      <span class="bot-row-title">${_botEsc(displayLabel)}</span>
      ${collabTagHtml}
      ${ndMeta ? `<span class="bot-row-meta">${_botEsc(ndMeta)}</span>` : ''}
    </button>`;
    if (ndStatus === 'running') {
      return `<div class="bot-tree-child-wrap">
        ${childBtnHtml}
        <button type="button" class="bot-tree-child-stop" data-cmd="botnodecontrol" data-matter="${_botEsc(m.id)}" data-node="${_botEsc(nd.id)}" data-op="pause" title="停止子任务" aria-label="停止子任务：${_botEsc(displayLabel)}">${_botStopSquareSvg('bot-stop-sq-ico')}</button>
      </div>`;
    }
    return childBtnHtml;
  };

  let treeHtml = '';
  if (isExpanded) {
    const activityInTreeHtml = background ? _botTaskActivityHtml(background, { inTree: true }) : '';
    const activityBranchHtml = activityInTreeHtml
      ? `<div class="bot-tree-branch is-activity-branch" data-bot-key="br:act:${_botEsc(background.id)}">${activityInTreeHtml}</div>`
      : '';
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
        let stageRowActive = false;
        if (stageOpen) {
          const showAll = Boolean(botState.expandedTreeStageAll[stageKey]) || sNodes.length <= 5;
          let visibleNodes = sNodes;
          let hiddenNodes = [];
          if (!showAll) {
            const rank = n => (n.id === botState.selectedNodeId ? 0 : ((n.status === 'blocked' || n.status === 'failed') ? 1 : (n.status === 'running' ? 2 : (n.status === 'paused' ? 3 : (n.status === 'waiting' ? 4 : 5)))));
            const picked = new Set([...sNodes].sort((a, b) => rank(a) - rank(b)).slice(0, 4).map(n => n.id));
            // Never fold a running node behind the stage's four-row preview.
            for (const n of sNodes) if (n.status === 'running') picked.add(n.id);
            visibleNodes = sNodes.filter(n => picked.has(n.id));
            hiddenNodes = sNodes.filter(n => !picked.has(n.id));
          }
          if (hasFocused && hiddenNodes.some(n => n.id === botState.selectedNodeId)) {
            stageRowActive = true;
            hasVisibleActiveChild = true;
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
        } else if (hasFocused) {
          stageRowActive = true;
          hasVisibleActiveChild = true;
        }

        return `<div class="bot-tree-branch is-stage-branch${stageOpen ? ' is-open' : ''}" data-bot-key="br:stg:${_botEsc(stageKey)}">
          <button type="button" class="bot-tree-stage-row${stageRowActive ? ' is-active' : ''}${stgBlk ? ' is-danger' : ''}${stgStatus === 'done' ? ' is-done' : ''}${stgStatus === 'waiting' ? ' is-waiting' : ''}" data-cmd="bottoggletreestage" data-matter="${_botEsc(m.id)}" data-stage="${_botEsc(stg.stage_idx)}" data-open="${stageOpen ? '1' : '0'}" aria-expanded="${stageOpen}">
            <span class="bot-tree-stage-caret${stageOpen ? ' is-open' : ''}" aria-hidden="true">${_botChevronSvg('bot-chev-ico is-sm')}</span>
            ${stgGlyphHtml}
            <span class="bot-tree-step">${_botEsc(stepNum)}</span>
            <span class="bot-row-title">${_botEsc(cleanLbl)}</span>
            <span class="bot-row-meta${stgBlk ? ' is-danger' : ''}">${_botEsc(stgCount)}</span>
          </button>
          ${nestedHtml}
        </div>`;
      }).join('');
      treeHtml = `<div class="bot-tree-children is-relational">${activityBranchHtml}${stageRowsHtml}</div>`;
    } else {
      const childRows = flatPreview.map(nd => `<div class="bot-tree-branch" data-bot-key="br:node:${_botEsc(nd.id)}">${renderChildBtn(nd)}</div>`).join('');
      const foldedBtn = m.folded_nodes_count > 0
        ? `<div class="bot-tree-branch"><button type="button" class="bot-tree-more" data-cmd="botopenpano" data-key="${_botEsc(m.id)}"><span class="bot-tree-more-caret" aria-hidden="true">${_botChevronSvg('bot-chev-ico is-xs')}</span><span>${_botEsc(m.folded_summary)}</span></button></div>`
        : '';
      treeHtml = `<div class="bot-tree-children is-relational">${activityBranchHtml}${childRows}${foldedBtn}</div>`;
    }
  }

  const isPinned = Number(m.pinned_at || 0) > 0;
  const isRecentDone = !background && !isArchived && (isFallbackActive || m.sub_bucket === 'recent_done' || grpId === 'recent_done');
  const isRecentSeen = isRecentDone && (isFallbackActive || _isBotMatterSeen(m));
  const isRunning = !isArchived && (m.sub_bucket === 'running' || (grpId === 'running' && !background));
  const hasLiveIco = !hasTree && isRunning;
  // Running trees carry their own spinner inside the row; keep their disclosure button independent.
  const runningTreeStatus = hasTree && isRunning
    ? `<span class="bot-grp-glyph is-active" role="img" aria-label="${botUiText('执行中')}">${_botStatusGlyphHtml('running')}</span>`
    : '';
  const isVerifyRow = !isArchived && (m.sub_bucket === 'verify' || grpId === 'verify');
  const hasOkDot = isRecentDone && !hasTree && !hasLiveIco;
  const pinnedStatusTone = (grpId === 'pinned' && !background && !hasTree && !hasLiveIco && !hasOkDot && !isArchived)
    ? (isVerifyRow ? 'verify' : (isDanger ? 'danger' : (m.sub_bucket === 'decision' ? 'warn' : '')))
    : '';
  const rowCls = [
    'bot-matter-row',
    background ? 'has-background' : '',
    isSel ? 'is-active' : '',
    isPinned ? 'is-pinned' : '',
    isArchived ? 'is-completed-row' : '',
    isRecentDone ? 'is-recent-done-row' : '',
    isRecentSeen ? 'is-seen-row' : '',
    isFallbackActive ? 'is-fallback-active' : '',
    (isSel && hasVisibleActiveChild) ? 'has-active-child' : '',
    (isDanger && !hasTree) ? 'is-danger-row' : '',
    hasTree ? 'has-tree' : '',
    reserveCaretSlot ? 'has-caret-slot' : '',
    hasLiveIco ? 'has-live-ico' : '',
    hasOkDot ? 'has-ok-dot' : '',
    pinnedStatusTone ? 'has-status-dot' : '',
    isExpanded ? 'is-expanded' : '',
  ].filter(Boolean).join(' ');
  const metaDanger = isDanger && !hasTree;
  const visibleMeta = (background || isVerifyRow) ? '' : _botVisibleRowMeta(m, grpId);
  const metaWarnPill = !metaDanger && !isArchived && visibleMeta === '高风险';
  const metaCls = metaDanger ? ' is-danger' : (metaWarnPill ? ' is-warn-pill' : '');
  const rowTitleText = _botMatterDisplayTitle(m);
  const goalTitle = _botMatterGoalTitle(m);
  const showRowProj = !botState.line && Boolean(m.line_name && m.line_name !== '全局');
  const rowProjHtml = showRowProj
    ? `<span class="bot-row-proj">${_botEsc(m.line_name)}</span>`
    : '';
  const dmInfo = _botDaemonSummary(m);
  const daemonBadgeHtml = dmInfo.running > 0
    ? `<span class="bot-row-meta is-daemon-live${dmInfo.unhealthy > 0 ? ' is-warn' : ''}" title="${dmInfo.unhealthy > 0 ? '部分常驻进程健康检查异常' : '常驻后台进程运行中'}"><span class="bot-daemon-dot ${dmInfo.unhealthy > 0 ? 'is-unhealthy' : 'is-running'}" aria-hidden="true"></span>${dmInfo.running} 个常驻运行中</span>`
    : (dmInfo.abnormal > 0
      ? `<span class="bot-row-meta is-daemon-err" title="有常驻进程异常退出，点开查看日志"><span class="bot-daemon-dot is-abnormal" aria-hidden="true"></span>常驻异常</span>`
      : '');
  const rowInnerHtml = `<span class="bot-row-body">
        <span class="bot-row-top-line">
          ${_botGoalMarkedTitleHtml(`<span class="bot-row-title">${_botEsc(rowTitleText)}</span>`, goalTitle)}
          ${rowProjHtml}
          ${daemonBadgeHtml}
          ${visibleMeta ? `<span class="bot-row-meta${metaCls}">${_botEsc(visibleMeta)}</span>` : ''}
        </span>
      </span>`;

  const previewAttrs = _botMatterPreviewAttrs(m, grpId, goalTitle);
  const liveIcoHtml = hasLiveIco ? _botSingleRunningGlyphHtml(m) : '';
  const okDotHtml = hasOkDot ? `<span class="bot-row-ok-slot" aria-hidden="true"><span class="bot-row-ok-dot${isRecentSeen ? ' is-seen' : ''}"></span></span>` : '';
  const statusDotHtml = pinnedStatusTone
    ? `<span class="bot-row-ok-slot" aria-hidden="true"><span class="bot-row-status-dot is-${pinnedStatusTone}"></span></span>`
    : '';
  const canQuickVerify = isVerifyRow || (isRecentDone && !isFallbackActive);
  const quickVerifyAction = isVerifyRow ? 'accept' : 'archive';
  const quickVerifyTip = isVerifyRow ? botUiText('直接验收通过并归档（无需进入任务详情）') : botUiText('确认归档');
  const quickVerifyBtnHtml = canQuickVerify
    ? `<button type="button" class="bot-row-quick-verify${isVerifyRow ? ' is-verify' : ''}" data-cmd="botrowquickverify" data-matter="${_botEsc(m.id)}" data-action="${quickVerifyAction}" data-rev="${m.revision}" data-inline="1" title="${quickVerifyTip}" aria-label="${quickVerifyTip}"><svg class="bot-qv-ico" viewBox="0 0 16 16" aria-hidden="true"><path d="M3.5 8.3 6.6 11.4 12.6 4.8"/></svg></button>`
    : '';
  const mFp = String(m.source_fingerprint || '');
  const directTaskId = mFp.startsWith('task:') ? mFp.slice(5).trim() : String(m.task_id || '').trim();
  const rowStopBtnHtml = isRunning
    ? `<button type="button" class="bot-row-stop-btn" data-cmd="botrowstoptask" data-matter="${_botEsc(m.id)}" data-task="${_botEsc(directTaskId)}" title="停止任务" aria-label="停止任务：${_botEsc(rowTitleText)}">${_botStopSquareSvg('bot-stop-sq-ico')}</button>`
    : '';
  const pinActionLabel = isPinned ? botUiText('取消置顶') : botUiText('置顶任务');
  const pinTip = isPinned ? botUiText('取消置顶') : botUiText('置顶此任务，持续关注');
  const pinBtnHtml = `<button type="button" class="bot-row-pin-btn${isPinned ? ' is-pinned' : ''}" data-cmd="bottogglepin" data-key="${_botEsc(m.id)}" title="${pinTip}" aria-label="${_botEsc(`${pinActionLabel} ${rowTitleText}`)}" aria-pressed="${isPinned ? 'true' : 'false'}">${_botPinDualGlyphHtml(isPinned)}</button>`;
  const rowClsFinal = [rowCls, canQuickVerify ? 'has-quick-verify' : '', isRunning ? 'has-row-stop' : ''].filter(Boolean).join(' ');
  const rowElHtml = hasTree
    ? `<div class="${rowClsFinal}" data-matter="${_botEsc(m.id)}" data-key="${_botEsc(m.id)}" data-pinned="${isPinned ? '1' : '0'}">
        <button type="button" class="bot-tree-caret-btn${isExpanded ? ' is-open' : ''}" data-cmd="bottogglemattertree" data-key="${_botEsc(m.id)}" aria-expanded="${isExpanded}" aria-label="${isExpanded ? botUiText('收起子任务') : botUiText('展开子任务')}" title="${isExpanded ? botUiText('收起子任务') : botUiText('展开子任务')}">${_botChevronSvg()}</button>
        <button type="button" class="bot-matter-main" data-cmd="botselectmatter" data-key="${_botEsc(m.id)}" aria-current="${isSel ? 'true' : 'false'}" ${previewAttrs}>${runningTreeStatus}${rowInnerHtml}</button>
        ${background ? backgroundButton(background, true) : ''}
        ${rowStopBtnHtml}
        ${pinBtnHtml}
        ${quickVerifyBtnHtml}
      </div>`
    : `<div class="${rowClsFinal}" data-matter="${_botEsc(m.id)}" data-key="${_botEsc(m.id)}" data-pinned="${isPinned ? '1' : '0'}">
        <button type="button" class="bot-matter-main is-flat-main" data-cmd="botselectmatter" data-key="${_botEsc(m.id)}" aria-current="${isSel ? 'true' : 'false'}" ${previewAttrs}>${liveIcoHtml}${okDotHtml}${statusDotHtml}${rowInnerHtml}</button>
        ${background ? backgroundButton(background, true) : ''}
        ${rowStopBtnHtml}
        ${pinBtnHtml}
        ${quickVerifyBtnHtml}
      </div>`;

  return `<div class="bot-matter-wrap${isExpanded ? ' is-expanded' : ''}" data-bot-key="mat:${_botEsc(m.id)}">
    ${rowElHtml}
    ${hasTree ? '' : _botTaskActivityHtml(background, { inTree: false, reserveCaretSlot })}
    ${treeHtml}
  </div>`;
}

function _botVerifyTagClass(source) {
  if (source === 'secretary_auto') return 'auto';
  if (source === 'implicit_pass') return 'implicit';
  if (source === 'manual_done') return 'done';
  if (source === 'direct_qa') return 'qa';
  if (source === 'ignored') return 'ignored';
  return 'manual';
}

function _renderBotDetailVerifyBadgeHtml(mat, taskId = '') {
  const background = _botBackgroundTask(mat, taskId);
  if (background) return backgroundButton(background);
  if (!mat) return '';
  if (mat.bucket === 'archived') {
    return `<span class="bot-verify-tag is-${_botVerifyTagClass(mat.verify_source)}">${_botEsc(mat.verify_label || botUiText('已完成'))}</span>`;
  }
  if (mat.sub_bucket === 'recent_done') {
    return '<span class="bot-verify-tag is-implicit">默许通过</span>';
  }
  if (mat.sub_bucket === 'verify') {
    const reason = _botVisibleRowMeta(mat, 'verify');
    if (reason) {
      const cls = reason === '高风险' ? 'is-warn' : 'is-review';
      return `<span class="bot-verify-tag ${cls}">${_botEsc(reason)}</span>`;
    }
  }
  return '';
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
    rightScope: botState.rightScope,
    line: _botRailBoundLine(_getActiveBotMember()) ? '' : String(botState.line || '').trim(),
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
  botState.rightScope = saved?.rightScope || 'auto';
  botState.softLinePrefDismissed = restoredDismissed;
  botState.followupTaskId = restoredFollowup;
  const member = targetMember || _getBotGroupMembers().find(m => m.id === bid) || null;
  const boundLine = (member && !member.is_master && member.line) ? String(member.line).trim() : '';
  botState.line = _botRailBoundLine(member) || restoredLine;
  botState.dispatchLine = boundLine || ((botState.line && !botState.softLinePrefDismissed) ? botState.line : '');
}

function _botResolveFollowupTargetTask(taskId = '') {
  const tid = String(taskId || botState.followupTaskId || '').trim();
  if (!tid) return null;
  const allTasks = (typeof data !== 'undefined' && Array.isArray(data?.tasks)) ? data.tasks : [];
  return allTasks.find(x => x && x.id === tid) || null;
}

function botReloadView() {
  const {activeBotId, rightMode, tab, sub, line, rightScope, rightPanelOpen, mobileRailOpen,
    selectedTaskId, selectedMatterId, selectedNodeId, dagComposerTarget} = botState;
  const route = {activeBotId, rightMode, tab, sub, line, rightScope, rightPanelOpen, mobileRailOpen,
    selectedTaskId, selectedMatterId, selectedNodeId, dagComposerTarget};
  if (rightMode === 'goal') route.goal = goalReloadView();
  if (botGoalsState.createModalOpen && botGoalsState.createDraft.canvas && !botGoalsState.createLoading) {
    route.startGoalLine=botGoalsState.createDraft.line;
  }
  return route;
}

async function restoreBotReloadView(route) {
  const member = _getBotGroupMembers().find(b => b.id === route.activeBotId);
  if (!member) return;
  botState.activeBotId = member.id;
  if (['current','all','auto'].includes(route.rightScope)) botState.rightScope = route.rightScope;
  botState.line = _botRailBoundLine(member) || _botValidLineId(route.line);
  botState.dispatchLine = (!member.is_master && member.line) || botState.line;
  if (['all','goals','tracking','todo','info'].includes(route.tab)) botState.tab = route.tab;
  if (typeof route.sub === 'string') botState.sub = route.sub;
  if (typeof route.rightPanelOpen === 'boolean') botState.rightPanelOpen = route.rightPanelOpen;
  botState.mobileRailOpen = route.mobileRailOpen === true;
  if (route.startGoalLine && _botValidLineId(route.startGoalLine)) {
    botGoalsState.createDraft={canvas:true,intent:'',scope:'personal',line:route.startGoalLine,due:''};
    botGoalsState.createModalOpen=true;
  }
  if (route.rightMode === 'goal' && route.goal) {
    await restoreGoalReloadView(route.goal);
  } else if (route.rightMode === 'task') {
    const task = data.tasks?.find(t => t.id === route.selectedTaskId);
    const item = task || data.candidates?.find(t => t.id === route.selectedTaskId);
    if (!item) return;
    botState.rightMode = 'task';
    botState.selectedTaskId = item.id;
    botState.selectedTaskKind = task ? 'task' : 'candidate';
    if (task) fetchSessionTaskDetail(task.id);
  } else if (['tracking','matter'].includes(route.rightMode) && route.selectedMatterId) {
    const detail = await loadBotMatterDetail(route.selectedMatterId, route.selectedNodeId, true,
      {quiet:true,acceptDetail:det=>det?.matter?.id===route.selectedMatterId});
    if (detail && route.dagComposerTarget === 'matter') botState.dagComposerTarget = 'matter';
  } else if (['rules','overview'].includes(route.rightMode)) {
    botState.rightMode = route.rightMode;
  }
}

function _botComposerUploadLine() {
  const goal = document.getElementById('agentForm')?.dataset;
  if (goal?.goalId || goal?.goalStart) return goal.goalLine;
  const task = botState.rightMode === 'chat' && botState.followupTaskId
    ? _botResolveFollowupTargetTask() : null;
  const isMatterView = botState.rightMode !== 'chat' && botState.rightMode !== 'rules' && botState.rightMode !== 'overview';
  const matterLine = isMatterView ? String(botState.activeDetail?.matter?.line || '').trim() : '';
  const member = _getActiveBotMember();
  if (member && !member.is_master && member.line) return member.line;
  return task?.line || matterLine || botState.dispatchLine || '';
}

function _botTaskFocus(task, exec, thread) {
  const explicit = exec?.turn || (exec?.saved && !exec.quickRule);
  const agent = explicit ? (exec.agent || '') : '';
  const direct = agent.startsWith('model:') && !resolveModelAgentCoreEnabled(agent, exec.params);
  const plan = !direct && thread.execMode === 'plan' && agent !== 'local';
  const mode = direct ? 'full' : thread.execMode === 'sandbox' ? 'sandbox'
    : thread.execEnv === 'computer_use' && !plan ? 'computer_use' : 'full';
  return {
    focus_kind: 'task', linked_task_id: task.id, line: task.line,
    title: task.title || '', revision: task.revision, exec_mode: mode, plan_mode: plan,
    ...(agent && agent !== 'local'
      ? { override_agent: agent, override_params: compactClientModelParams(exec.params) } : {}),
  };
}

async function _botTaskAttachmentIds(attachments, line, signal) {
  const ids = [];
  for (const item of attachments) {
    if (!item?.id) throw new Error('附件尚未上传，请稍后重试');
    if (!item.line || item.line === line) {
      ids.push(item.id);
      continue;
    }
    if (item.line !== 'personal') throw new Error('附件来自其他项目，请在目标项目重新上传');
    const rawUpUrl = '/api/office/upload/' + encodeURIComponent(item.id);
    const response = await fetch(typeof peerAssetUrl === 'function' ? peerAssetUrl(rawUpUrl) : rawUpUrl, { signal });
    if (!response.ok) throw new Error(`附件同步至目标项目失败 (HTTP ${response.status})`);
    const blob = await response.blob();
    const file = new File([blob], item.filename || 'attachment', { type: item.mime || blob.type });
    const uploaded = await uploadOfficeBinaryFile(file, line, item.kind || 'image');
    if (!uploaded?.id) throw new Error('附件同步至目标项目失败');
    ids.push(uploaded.id);
  }
  return ids;
}

function _botReplyIcoSvg(cls = 'bot-task-followup-icon') {
  return `<svg class="${cls}" viewBox="0 0 16 16" aria-hidden="true"><path d="M13.6 9.9a1.6 1.6 0 0 1-1.6 1.6H5.3L2.4 13.8V3.8a1.6 1.6 0 0 1 1.6-1.6h8a1.6 1.6 0 0 1 1.6 1.6Z"/></svg>`;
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

// Stored reasons can contain older, generated prose. Localize the recorded routing
// signal for the compact tooltip without rewriting the decision or the chat.
function _botProjectTipReason(info, level, reason) {
  if (info?.reassigned_from) return 'Reassigned manually';
  if (info?.confirmed_by === 'user' || level === 'explicit') return 'Project selected by you';
  if (info?.confirmed_by === 'countdown' || level === 'low') return 'Suggested project · Check assignment';
  const first = Array.isArray(info?.signals) && info.signals.find(s => s?.kind);
  switch (first?.kind) {
    case 'ocr_name': case 'ocr_file': case 'ocr_alias': case 'ocr_profile': case 'ocr_habit':
    case 'vision_llm': return 'Based on the attachment';
    case 'explicit_name': case 'alias_segment': case 'shared_segment': return 'Project name matched';
    case 'file_match': case 'path_match': return 'File or path matched';
    case 'habit_match': case 'learned_correction': return 'Based on your preferences';
    case 'profile_terms': return 'Project details matched';
    case 'semantic_llm': return 'Based on your request';
    case 'focused_context': case 'thread_continuity': return 'Based on this conversation';
    case 'recent_active': case 'soft_scope': return 'Based on recent work';
  }
  if (!reason) return '';
  const label = botUiText(reason);
  return /[一-龥]/.test(label) ? 'Project assignment' : label;
}

function _renderBotTaskFollowupHtml(item, linkedMat, isCandidate, card) {
  const english = globalThis.ApliotI18n?.getLocale?.() === 'en';
  const title = _botMatterDisplayTitle(item) || item.id;
  const status = isCandidate ? 'candidate' : (item.status || '');
  const needsReply = status === 'waiting' && item.reason === 'agent_question';
  const needsPlanApproval = status === 'waiting' && item.reason === 'plan_confirm';
  const isBlocked = !isCandidate && status === 'blocked';
  const isTakeover = isBlocked && (card?.attention === 'takeover' || Boolean(item.takeover));
  let attentionTone = '';
  let attentionCtaLabel = '';
  if (needsReply) {
    attentionTone = 'reply';
    attentionCtaLabel = botUiText('去回答');
  } else if (needsPlanApproval) {
    attentionTone = 'plan';
    attentionCtaLabel = botUiText('去确认');
  } else if (isTakeover) {
    attentionTone = 'blocked';
    attentionCtaLabel = botUiText('去接管');
  } else if (isBlocked) {
    attentionTone = 'blocked';
    attentionCtaLabel = botUiText('去处理');
  }
  const semKind = !isCandidate && typeof getTaskSemanticKind === 'function' ? getTaskSemanticKind(item) : '';
  const isInfoSummary = !isCandidate && typeof isInfoSummaryTask === 'function' && isInfoSummaryTask(item);
  const statusLabel = isCandidate
    ? botUiText('待确认')
    : (typeof getTaskStatusLabel === 'function'
      ? getTaskStatusLabel(item, status)
      : (needsReply ? botUiText('等你回答') : needsPlanApproval ? botUiText('方案待确认') : ((typeof statuses !== 'undefined' && statuses[status]) || status || botUiText('推进中'))));
  const openLabel = isCandidate
    ? botUiText('查看或编辑任务草案')
    : (needsReply
      ? botUiText('去回答此任务问题')
      : (needsPlanApproval
        ? botUiText('去确认执行方案')
        : (isTakeover ? botUiText('去接管浏览器验证') : (isBlocked ? botUiText('查看受阻原因并处理') : botUiText('查看任务详情与上下文')))));
  const needsTodo = status === 'done' || needsReply || needsPlanApproval;
  const jumpTab = linkedMat?.bucket || (needsTodo ? 'todo' : 'tracking');
  const stats = botState.workspace?.task_progress?.[`task:${item.id}`] ?? linkedMat?.node_stats;
  const progress = stats?.total > 1
    ? `<span class="bot-task-followup-count">${_botEsc(stats.done)}/${_botEsc(stats.total)}</span>`
    : '';
  const turnsCnt = !isCandidate ? Number(item.turns_count || 1) : 1;
  const roundsBadge = turnsCnt > 1
    ? `<span class="bot-task-followup-rounds" title="${english ? `${turnsCnt} conversation turns` : `已完成或进行至第 ${turnsCnt} 轮对话`}">${_botEsc(turnsCnt)} ${english ? 'turns' : '轮'}</span>`
    : '';
  const qLen = !isCandidate && Array.isArray(item.queued_messages) ? item.queued_messages.length : 0;
  const queuedBadge = qLen > 0
    ? `<span class="bot-task-followup-queued" title="${english ? `Queued instructions: ${qLen}` : `有 ${qLen} 条追加指令排队等待下一轮`}">+${_botEsc(qLen)} ${english ? 'queued' : '排队'}</span>`
    : '';
  const steerFb = !isCandidate && item.steer_feedback && typeof item.steer_feedback === 'object' ? item.steer_feedback : null;
  const isActiveForSteer = !isCandidate && ['running', 'queued', 'remote'].includes(status);
  const showSteerBadge = isActiveForSteer && (Boolean(steerFb) || card?.followup_mode === 'steered');
  const steerPreview = String(steerFb?.text || card?.note || '').trim();
  const steerLabel = steerFb?.state === 'restarting' ? '已插队重跑' : (steerFb?.state === 'appended' ? '已追加' : '已插队');
  const steerBadge = showSteerBadge
    ? `<span class="bot-task-followup-steered" title="${_botEsc(steerPreview ? `已插队注入：${steerPreview}` : '已插队注入当前会话')}">${_botEsc(steerLabel)}</span>`
    : '';
  const itemLine = String(item.line || card?.line || '').trim();
  const originalLineName = _botLineNameById(itemLine) || String(card?.line_name || '').trim();
  const lineLabel = itemLine === 'personal' && originalLineName === '个人工作' ? botUiText('个人工作') : originalLineName;
  const rtInfo = (item.line_routing && typeof item.line_routing === 'object') ? item.line_routing : null;
  const rtLevel = String(rtInfo?.level || card?.routing_level || '').trim().toLowerCase();
  const rtReason = String(rtInfo?.reason || card?.routing_reason || '').trim();
  const isFallback = rtLevel === 'low';
  const allLines = (typeof data !== 'undefined' && Array.isArray(data?.lines)) ? data.lines : [];
  const tipReason = english ? _botProjectTipReason(rtInfo, rtLevel, rtReason) : rtReason;
  const lineTip = english ? `Project: ${lineLabel}${tipReason ? ` (${tipReason})` : ''} · Switch project` : rtReason
    ? `所属项目：${lineLabel}（${rtReason}）· 点击切换项目`
    : `所属项目：${lineLabel} · 点击切换项目`;
  const lineBtn = (lineLabel && allLines.length > 1)
    ? `<button type="button" class="bot-task-followup-line${isFallback ? ' is-fallback' : ''}" data-cmd="botreassignlinepicker" data-key="${_botEsc(item.id)}" data-line="${_botEsc(itemLine)}" aria-label="${_botEsc(lineTip)}" title="${_botEsc(lineTip)}" aria-haspopup="listbox" aria-expanded="false">
        ${_botFolderIcoSvg('bot-task-followup-line-ico')}<span class="bot-task-followup-line-label">${_botEsc(lineLabel)}</span>${_botChevronDownSvg('bot-task-followup-line-caret')}
      </button>`
    : '';
  const isInlineConfirming = isCandidate && _botInlineConfirmingIds.has(String(item.id || ''));
  const confirmBtn = isCandidate
    ? `<button type="button" class="bot-task-followup-confirm${isInlineConfirming ? ' is-busy' : ''}" data-cmd="botinlineconfirmcand" data-key="${_botEsc(item.id)}" data-ver="${_botEsc(item.version ?? 1)}"${isInlineConfirming ? ' disabled aria-busy="true"' : ''} aria-label="${_botEsc(english ? `Confirm and start: ${title}` : `在当前会话直接确认并启动：${title}`)}" title="${botUiText('在当前会话直接确认并启动')}">${isInlineConfirming ? botUiText('启动中…') : botUiText('确认启动')}</button>`
    : '';
  const isFollowupTargeted = !isCandidate && botState.rightMode === 'chat' && botState.followupTaskId === item.id;
  const replyTip = english ? `${isFollowupTargeted ? 'Cancel follow-up on' : 'Ask about'} “${title}”` : isFollowupTargeted
    ? `取消定向追问「${title}」`
    : `向秘书追问「${title}」`;
  const replyBtn = !isCandidate
    ? `<button type="button" class="bot-task-followup-reply${isFollowupTargeted ? ' is-active' : ''}" data-cmd="botquickfollowup" data-key="${_botEsc(item.id)}" aria-label="${_botEsc(replyTip)}" title="${_botEsc(replyTip)}" aria-pressed="${isFollowupTargeted ? 'true' : 'false'}">${_botReplyIcoSvg('bot-task-followup-icon')}</button>`
    : '';
  const canStopCardTask = !isCandidate && ['running', 'queued', 'publishing', 'remote'].includes(status);
  const stopCardTaskBtn = canStopCardTask
    ? `<button type="button" class="bot-task-followup-stop" data-cmd="botstoptask" data-key="${_botEsc(item.id)}" data-rev="${_botEsc(item.revision || 0)}" title="停止任务" aria-label="停止任务：${_botEsc(title)}">${_botStopSquareSvg('bot-stop-sq-ico')}</button>`
    : '';
  const cardDmInfo = !isCandidate && status === 'done' ? _botDaemonSummary(linkedMat || item, item.id) : { running: 0, unhealthy: 0 };
  const cardDmBadge = cardDmInfo.running > 0
    ? `<span class="bot-task-followup-dm-badge${cardDmInfo.unhealthy > 0 ? ' is-warn' : ''}"><span class="bot-daemon-dot ${cardDmInfo.unhealthy > 0 ? 'is-unhealthy' : 'is-running'}" aria-hidden="true"></span>${cardDmInfo.running} 常驻</span>`
    : '';
  const stopCardDmBtn = cardDmInfo.running > 0
    ? `<button type="button" class="bot-task-followup-stop-dm" data-cmd="botstopcarddaemons" data-key="${_botEsc(item.id)}" title="停止该任务关联的常驻进程" aria-label="停服务：${_botEsc(title)}">停服务</button>`
    : '';
  const statusTip = item.reason && !needsReply && !needsPlanApproval ? ` title="${_botEsc(item.reason === '已手动停止' ? botUiText('已手动停止') : String(item.reason).slice(0, 180))}"` : '';
  const openDescription = english
    ? [`${openLabel}: ${title}`, statusLabel, turnsCnt > 1 && `${turnsCnt} turns`,
       progress && `${stats.done} of ${stats.total} completed`, qLen > 0 && `${qLen} queued`].filter(Boolean).join(', ')
    : `${openLabel}：${title}，${statusLabel}${turnsCnt > 1 ? `，共 ${turnsCnt} 轮` : ''}${progress ? `，已完成 ${stats.done} / ${stats.total} 项` : ''}${qLen > 0 ? `，排队 ${qLen} 条` : ''}`;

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
      const metaLbl = semKind === 'research' ? botUiText('整理要点') : (semKind === 'qa' ? botUiText('直接回复') : botUiText('关键信息汇总'));
      summaryBlockHtml = `<div class="bot-task-followup-summary" data-bot-key="followup-summary:${_botEsc(item.id)}">
        ${leadHtml}
        ${bulletsHtml}
        <div class="bot-task-summary-foot">
          <span class="bot-task-summary-meta">${_botEsc(metaLbl)}</span>
          <button type="button" class="bot-task-summary-more" data-cmd="botopentaskdetail" data-key="${_botEsc(item.id)}" data-kind="task" data-matter="${_botEsc(linkedMat?.id || '')}" data-tab="${_botEsc(jumpTab)}">${botUiText('查看详情')}${_botChevronSvg('bot-task-summary-more-ico')}</button>
        </div>
      </div>`;
    } else if (!isInfoSummary) {
      const changedFiles = Number(item.changed_files_count || 0);
      const artsCnt = Number(item.artifacts_count || 0);
      if (changedFiles > 0 || artsCnt > 0) {
        summaryVariantCls = ' has-summary is-summary-outcome';
        const statParts = [];
        if (changedFiles > 0) statParts.push(english ? `${changedFiles} ${changedFiles === 1 ? 'file' : 'files'} changed` : `改动 ${changedFiles} 个文件`);
        if (artsCnt > 0) statParts.push(english ? `${artsCnt} ${artsCnt === 1 ? 'file' : 'files'}` : `产出 ${artsCnt} 项文件`);
        const statChip = `<span class="bot-task-outcome-stat">${_botEsc(statParts.join(' · '))}</span>`;
        const leadTxt = sum.headline ? `<span class="bot-task-outcome-text">${_botEsc(sum.headline)}</span>` : '';
        summaryBlockHtml = `<button type="button" class="bot-task-followup-outcome" data-bot-key="followup-outcome:${_botEsc(item.id)}" data-cmd="botopentaskdetail" data-key="${_botEsc(item.id)}" data-kind="task" data-matter="${_botEsc(linkedMat?.id || '')}" data-tab="${_botEsc(jumpTab)}" aria-label="${_botEsc(english ? `View results: ${title}` : `查看成果明细：${title}`)}">
          ${statChip}
          ${leadTxt}
          <span class="bot-task-outcome-more">${changedFiles > 0 ? botUiText('查看改动') : botUiText('查看产物')}${_botChevronSvg('bot-task-summary-more-ico')}</span>
        </button>`;
      }
    }
  }

  const tailActionHtml = attentionCtaLabel
    ? `<span class="bot-task-followup-cta is-${_botEsc(attentionTone)}">${_botEsc(attentionCtaLabel)}<span class="bot-task-followup-cta-arrow" aria-hidden="true">→</span></span>`
    : _botChevronSvg('bot-task-followup-chevron');
  const attentionCls = attentionTone ? ` is-attention-active is-attention-${attentionTone}` : '';
  const attentionAttr = attentionTone ? ` data-attention="${_botEsc(attentionTone)}"` : '';

  const headContent = `<button type="button" class="bot-task-followup-main" data-cmd="botopentaskdetail" data-key="${_botEsc(item.id)}" data-kind="${isCandidate ? 'candidate' : 'task'}" data-matter="${_botEsc(linkedMat?.id || '')}" data-tab="${_botEsc(jumpTab)}" aria-label="${_botEsc(openDescription)}" title="${_botEsc(english ? `${openLabel}: ${title}` : `${openLabel}：${title}`)}">
      <span class="bot-task-followup-status"${statusTip}><span class="bot-task-followup-glyph" aria-hidden="true">${String(_botStatusGlyphHtml(status) || '').replace(/<title>[^<]*<\/title>/g, '')}</span>${_botEsc(statusLabel)}</span>
      <span class="bot-task-followup-title">${_botEsc(title)}</span>
      ${roundsBadge}
      ${steerBadge}
      ${queuedBadge}
      ${progress}
      ${cardDmBadge}
      ${tailActionHtml}
    </button>
    ${lineBtn}
    ${confirmBtn}
    ${stopCardTaskBtn}
    ${stopCardDmBtn}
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
    if (!card) continue;
    if (card.type === 'a2ui' && card.component) {
      if (card.component === 'veeco.task_status' && card.props?.id) {
        const tId = String(card.props.id).trim();
        const task = allTasks.find(x => x && x.id === tId);
        const cand = !task ? allCands.find(x => x && x.id === tId) : null;
        const linkedMat = wsMatters.find(m => m && (m.source_fingerprint === `task:${tId}` || m.source_fingerprint === `cand:${tId}`))
          || wsArchived.find(m => m && (m.source_fingerprint === `task:${tId}` || m.source_fingerprint === `cand:${tId}`));
        if (task || cand) {
          out.push(_renderBotTaskFollowupHtml(task || cand, linkedMat, !task, { kind: card.props.kind || 'task', id: tId, note: card.props.note || '' }));
          continue;
        }
      }
      if (typeof renderA2uiSurface === 'function') {
        const surfaceHtml = renderA2uiSurface(card);
        if (surfaceHtml) out.push(surfaceHtml);
      }
      continue;
    }
    if (card.kind === 'light_qa_escalate' && card.prompt) {
      const escP = String(card.prompt).trim();
      const escLbl = String(card.label || '转为项目任务深入执行').trim();
      if (escP) {
        out.push(`<div class="bot-lqa-escalate-row"><button type="button" class="a2ui-pv-escalate" data-cmd="botpulseescalate" data-prompt="${_botEsc(escP)}"><span>${_botEsc(escLbl)}</span><span aria-hidden="true">↗</span></button></div>`);
      }
      continue;
    }
    if (card.kind !== 'bot_task' && card.kind !== 'candidate' && card.kind !== 'task' && card.kind !== 'deliverable') continue;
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

function _botSparkleIcoSvg(cls) {
  return `<svg class="${cls}" viewBox="0 0 16 16" aria-hidden="true"><path d="M8 2.2 9.35 5.8 13 7.15 9.35 8.5 8 12.1 6.65 8.5 3 7.15 6.65 5.8 8 2.2Z"/><path d="M12.6 11.1 13.2 12.5 14.6 13.1 13.2 13.7 12.6 15.1 12 13.7 10.6 13.1 12 12.5 12.6 11.1Z"/></svg>`;
}

function _renderBotRightPanelToggleHtml() {
  const open = _isBotRightPanelOpen();
  const tip = open ? botUiText('收起任务与进度') : botUiText('展开任务与进度');
  return `<button type="button" class="tb-btn${open ? ' is-active' : ''}" data-cmd="botgrouptogglerightpanel" aria-label="${botUiText('任务与进度')}" data-tip="${tip}" data-tip-pos="bottom" aria-expanded="${open}" aria-controls="botTaskPanel">${ICONS.clipboardCheck || ICONS.list}</button>`;
}

function _applyBotDesktopTitlebar({ title = 'Veeco Bot', customCrumbHtml = '', actions = '' } = {}) {
  if (_botIsNarrow()) return;
  if (typeof _desktopTitlebarSlot !== 'undefined') {
    _desktopTitlebarSlot = {
      isBotUnified: true,
      title,
      customCrumbHtml,
      actions: actions + _renderBotRightPanelToggleHtml(),
      sidebarRightHtml: '',
    };
  }
}

function _openBotProfileModal(botId) {
  const bot = _getBotGroupMembers().find(member => member.id === botId);
  if (!bot || typeof show !== 'function') return;
  const id = _botEsc(bot.id);
  const name = _botEsc(bot.name || '');
  const focusName = !_botIsNarrow();
  const bodyHtml = `<div class="bot-profile-modal">
    <button type="button" class="bot-profile-avatar-btn" data-cmd="botgroupeditmodal" data-key="${id}" aria-label="编辑样式">
      ${_renderBotMascot(bot.shape, bot.color, 'bot-profile-mascot', bot.is_master)}
      <span class="bot-profile-style-label">${ICONS.palette}编辑样式</span>
    </button>
    <div class="bot-profile-controls">
      <form id="renameform" class="bot-profile-name-row" data-kind="bot" data-id="${id}">
        <div class="bot-profile-name-field">
          <input id="botProfileName" aria-label="Bot ${botUiText('名称')}" name="title" type="text" maxlength="32" value="${name}" placeholder="输入 Bot 名称…" autocomplete="off"${focusName ? ' autofocus' : ''}>
          <span class="bot-profile-count" aria-hidden="true"></span>
        </div>
        <button type="submit" class="bot-profile-save">保存名称</button>
      </form>
      <button type="button" class="bot-profile-habits" data-cmd="botopenrules" data-key="bot" data-bot="${id}" aria-label="管理 ${name} 习惯">
        ${_botSparkleIcoSvg('bot-profile-habits-icon')}
        <span class="bot-profile-habits-copy"><strong>${botUiText('管理习惯')}</strong><small>定制这个 Bot 的回复风格与行为偏好</small></span>
        <span class="bot-profile-habits-chevron" aria-hidden="true">${ICONS.chevronRight}</span>
      </button>
    </div>
  </div>`;
  show('Bot 设置', bodyHtml, { botProfile: true });
  const dlg = document.getElementById('modal');
  _syncBotMascotColors(dlg);
  dlg.querySelector('#modalTitle').insertAdjacentHTML('afterbegin', _botSparkleIcoSvg('bot-profile-title-icon'));
  const input = dlg.querySelector('#botProfileName');
  const count = dlg.querySelector('.bot-profile-count');
  const updateCount = () => { count.textContent = `${input.value.length}/${input.maxLength}`; };
  updateCount();
  input.addEventListener('input', updateCount);
  if (focusName) input.select();
}

function _botGripDotsSvg(cls = 'bot-drag-grip-svg') {
  return `<svg class="${cls}" viewBox="0 0 12 16" aria-hidden="true"><circle cx="3.8" cy="3.5" r="1.15"/><circle cx="8.2" cy="3.5" r="1.15"/><circle cx="3.8" cy="8" r="1.15"/><circle cx="8.2" cy="8" r="1.15"/><circle cx="3.8" cy="12.5" r="1.15"/><circle cx="8.2" cy="12.5" r="1.15"/></svg>`;
}

function _renderBotGroupOverviewHtml() {
  const isNarrow = _botIsNarrow();
  const members = _getBotRailOrderedMembers();
  const subCount = members.filter(m => !m.is_master).length;
  const canSortSubs = subCount >= 2;
  const sharedMems = _getBotSharedMemories();
  const mobileBtn = `<button type="button" class="bot-mob-rail-btn mobile-only" data-cmd="botmobrail" aria-label="展开任务列表">${_botListIcoSvg()}<span>${botUiText('任务')}</span></button>`;
  const crumbHtml = `<h2 class="bot-v4-top-title">${botUiText('全组 Bot 进度总览')}</h2><span class="bot-top-pill">${members.length} 个成员</span>`;
  const rightActionsHtml = `<button type="button" class="bot-btn-primary" data-cmd="botgroupopenmodal">+ 新建 Bot</button>`;
  _applyBotDesktopTitlebar({ title: '全组 Bot 进度总览', customCrumbHtml: crumbHtml, actions: rightActionsHtml });

  const cardsHtml = members.map(b => {
    const tone = _botStatusTone(b.status);
    const syncLabel = b.ctx_mode === 'rw' ? '自动回写共享' : '仅只读共享';
    const isSortable = !b.is_master && canSortSubs;
    const gripHtml = isSortable
      ? `<span class="bot-ov-drag-grip" data-bot-ov-grip="1" title="拖动调整排布顺序" aria-hidden="true">${_botGripDotsSvg()}</span>`
      : '';
    return `<div class="bot-ov-card${isSortable ? ' is-sortable' : ''}" role="button" tabindex="0" data-bot-key="ov-card:${_botEsc(b.id)}" data-cmd="botselectmember" data-key="${_botEsc(b.id)}"${isSortable ? ' data-bot-sortable="1"' : ''}>
      <div class="bot-ov-card-top">
        <div class="bot-ov-card-id">
          ${_renderBotMascot(b.shape, b.color, 'bot-ov-mascot', b.is_master)}
          <div class="bot-ov-card-meta">
            <div class="bot-ov-card-name">${_botEsc(b.name)}${b.is_master ? '<span class="bot-ov-master-tag">主 Bot</span>' : ''}</div>
            <div class="bot-ov-card-role">${_botEsc(b.line_name || botUiText('全部工作线'))} · ${_botEsc(b.role || '专项助手')}</div>
          </div>
        </div>
        <div class="bot-ov-card-top-right">
          <span class="bot-ov-status is-${tone}">${_botEsc(b.progress_text || b.status_label || botUiText('就绪'))}</span>
          ${gripHtml}
        </div>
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
    { value: '', label: '全部工作线（跨线可见）', shortLabel: botUiText('全部工作线'), icon: 'layers', selected: !d.line },
    ...lines.map(l => ({
      value: l.id,
      label: l.name,
      shortLabel: l.name,
      icon: _botWorklineIconKey(l),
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
    <div class="bot-create-modal" role="dialog" aria-modal="true" aria-label="${isEdit ? '编辑 Bot' : botUiText('新建 Bot')}">
      <div class="bot-cm-head">
        <h3 class="bot-cm-title">${isEdit ? '编辑 Bot' : botUiText('新建 Bot')}</h3>
        <button type="button" class="bot-cm-close" data-cmd="botgroupclosemodal" aria-label="${botUiText('关闭')}">×</button>
      </div>
      <div class="bot-cm-preview">${_renderBotMascot(d.shape, d.color, 'bot-cm-preview-svg', false)}</div>
      <input id="botCreateNameInput" class="bot-cm-name" type="text" maxlength="32" value="${_botEsc(d.name || '')}" placeholder="输入 Bot ${botUiText('名称')}" aria-label="Bot ${botUiText('名称')}">
      <div class="bot-cm-shapes" role="group" aria-label="${botUiText('选择')} Bot 形象">${shapesHtml}</div>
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
          <button type="button" class="bot-cm-cancel" data-cmd="botgroupclosemodal">${botUiText('取消')}</button>
          <button type="button" class="bot-cm-submit" data-cmd="botgroupsave"${canSubmit ? '' : ' disabled'}>${isEdit ? botUiText('保存') : botUiText('创建')}</button>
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

function _botMobileShortName(bot) {
  if (!bot) return 'Vixi';
  const raw = String(bot.name || '').trim();
  if (bot.is_master && (!raw || raw === 'Veeco Bot')) return 'Vixi';
  return raw || 'Vixi';
}

function _botFmtMobileDividerTime(ts) {
  const sec = Number(ts || 0);
  if (!sec || !Number.isFinite(sec)) return '';
  const d = new Date(sec * 1000);
  if (Number.isNaN(d.getTime())) return '';
  const nowD = new Date();
  const hh = String(d.getHours()).padStart(2, '0');
  const mm = String(d.getMinutes()).padStart(2, '0');
  const clock = `${hh}:${mm}`;
  const sameDay = d.getFullYear() === nowD.getFullYear() && d.getMonth() === nowD.getMonth() && d.getDate() === nowD.getDate();
  if (sameDay) return (globalThis.ApliotI18n?.getLocale?.() === 'en' ? `Today ${clock}` : `今天 ${clock}`);
  const yest = new Date(nowD.getFullYear(), nowD.getMonth(), nowD.getDate() - 1);
  if (d.getFullYear() === yest.getFullYear() && d.getMonth() === yest.getMonth() && d.getDate() === yest.getDate()) {
    return (globalThis.ApliotI18n?.getLocale?.() === 'en' ? `Yesterday ${clock}` : `昨天 ${clock}`);
  }
  const diffDays = Math.floor((nowD.getTime() - d.getTime()) / 86400000);
  if (globalThis.ApliotI18n?.getLocale?.() === 'en') {
    const fmt = diffDays >= 0 && diffDays < 7 ? {weekday:'long'} : {month:'short',day:'numeric'};
    return `${d.toLocaleDateString('en',fmt)} ${clock}`;
  }
  if (diffDays >= 0 && diffDays < 7) {
    const wk = ['星期日', '星期一', '星期二', '星期三', '星期四', '星期五', '星期六'][d.getDay()];
    return `${wk} ${clock}`;
  }
  return `${d.getMonth() + 1}月${d.getDate()}日 ${clock}`;
}

function _renderMobileGrokTopbarHtml({ activeBot, isSubMode = false } = {}) {
  const bot = activeBot || _getActiveBotMember();
  const isMaster = Boolean(bot?.is_master);
  const shortName = _botMobileShortName(bot);
  const pillColor = _resolveBotMascotHex(bot.shape, bot.color, isMaster);
  const ordered = _getBotRailOrderedMembers();
  const hasSubBotsMob = ordered.some(m => m && !m.is_master && m.id !== 'master');
  const bCounts = (!bot?.matter_stats && isMaster && !hasSubBotsMob)
    ? ((typeof data !== 'undefined' && data?.bot?.counts) ? data.bot.counts : (botState.workspace?.counts || {}))
    : {};
  const actReq = bot?.matter_stats
    ? (Number(bot.matter_stats.todo || 0) + Number(bot.matter_stats.blocked || 0))
    : Number(bCounts.action_required ?? bCounts.todo ?? 0);
  let otherTone = '';
  for (const m of ordered) {
    if (!m || m.id === bot.id) continue;
    const t = _botStatusTone(m.status);
    if (t === 'urgent') { otherTone = 'urgent'; break; }
    if (t === 'running' && !otherTone) otherTone = 'running';
  }
  const heroPipHtml = otherTone ? `<i class="bot-grok-name-pip is-${otherTone}" aria-hidden="true"></i>` : '';
  const rightPipHtml = actReq > 0 ? `<i class="bot-grok-btn-pip" aria-hidden="true"></i>` : '';
  const backCmd = isSubMode ? 'botbacktochat' : 'mhome';
  const backLbl = isSubMode ? botUiText('返回 Bot 对话') : botUiText('返回看板');
  return `<header class="bot-v4-topbar bot-grok-topbar" data-bot-mascot-color="${pillColor}">
    <button type="button" class="bot-grok-circle-btn" data-cmd="${backCmd}" aria-label="${backLbl}">
      <svg viewBox="0 0 20 20" aria-hidden="true"><path d="M12.5 4.5 7 10l5.5 5.5"/></svg>
    </button>
    <button type="button" class="bot-grok-hero-btn" data-cmd="botmobswitcher" aria-haspopup="dialog" aria-expanded="${Boolean(botState.mobileSwitcherOpen)}" aria-label="${globalThis.ApliotI18n?.getLocale?.() === 'en' ? 'Switch or create bot · ' : '切换或新建协同 Bot：'}${botUiText('当前')} ${_botEsc(shortName)}">
      <span class="bot-grok-avatar-ring">${_renderBotMascot(bot.shape, bot.color, 'bot-grok-avatar-svg', isMaster)}</span>
      <span class="bot-grok-name-pill">
        <span class="bot-grok-name-txt">${_botEsc(shortName)}</span>
        ${heroPipHtml}
        <svg class="bot-grok-name-caret" viewBox="0 0 12 12" aria-hidden="true"><path d="M3 4.5 6 7.5l3-3"/></svg>
      </span>
    </button>
    <button type="button" class="bot-grok-circle-btn" data-cmd="botmobmore" aria-haspopup="dialog" aria-expanded="${Boolean(botState.mobileMoreOpen)}" aria-label="${botUiText('更多操作与任务面板')}">
      <svg viewBox="0 0 20 20" aria-hidden="true"><circle cx="5" cy="10" r="1.45" fill="currentColor" stroke="none"/><circle cx="10" cy="10" r="1.45" fill="currentColor" stroke="none"/><circle cx="15" cy="10" r="1.45" fill="currentColor" stroke="none"/></svg>
      ${rightPipHtml}
    </button>
  </header>`;
}

function _renderMobileBotSheetsHtml() {
  if (!botState.mobileSwitcherOpen && !botState.mobileMoreOpen) return '';
  const activeBot = _getActiveBotMember();
  const ordered = _getBotRailOrderedMembers();
  const hasSubBotsSheet = ordered.some(m => m && !m.is_master && m.id !== 'master');
  const bCounts = (!activeBot?.matter_stats && Boolean(activeBot?.is_master) && !hasSubBotsSheet)
    ? ((typeof data !== 'undefined' && data?.bot?.counts) ? data.bot.counts : (botState.workspace?.counts || {}))
    : {};
  const actReq = activeBot?.matter_stats
    ? (Number(activeBot.matter_stats.todo || 0) + Number(activeBot.matter_stats.blocked || 0))
    : Number(bCounts.action_required ?? bCounts.todo ?? 0);

  if (botState.mobileSwitcherOpen) {
    const subCount = ordered.filter(m => !m.is_master).length;
    const canSortSubs = subCount >= 2;
    const rowsHtml = ordered.map(b => {
      const isMaster = Boolean(b.is_master);
      const isCur = (botState.activeBotId || 'master') === b.id && botState.rightMode === 'chat';
      const tone = _botStatusTone(b.status);
      const dispName = isMaster ? `${_botMobileShortName(b)} · 全局总秘书` : b.name;
      const subTxt = b.focus_title || b.role || (isMaster ? '跨工作线统筹与自动分流' : '专职待命中');
      const lineLbl = !isMaster && b.line_name ? b.line_name : '';
      const statTxt = isCur ? '当前对话' : (b.progress_text || b.status_label || botUiText('就绪'));
      const isSortable = !isMaster && canSortSubs;
      const gripHtml = isSortable
        ? `<span class="bot-mob-sm-grip" data-bot-mob-grip="1" aria-hidden="true">${_botGripDotsSvg()}</span>`
        : '';
      return `<button type="button" class="bot-mob-sheet-member${isCur ? ' is-selected' : ''}${isSortable ? ' is-sortable' : ''}" data-cmd="botselectmember" data-key="${_botEsc(b.id)}"${isSortable ? ' data-bot-sortable="1"' : ''}>
        <span class="bot-mob-sm-av">${_renderBotMascot(b.shape, b.color, 'bot-mob-sm-svg', isMaster)}</span>
        <span class="bot-mob-sm-body">
          <span class="bot-mob-sm-top"><strong class="truncate">${_botEsc(dispName)}</strong>${lineLbl ? `<em class="bot-mob-sm-line">${_botEsc(lineLbl)}</em>` : ''}</span>
          <small class="truncate">${_botEsc(subTxt)}</small>
        </span>
        <span class="bot-mob-sm-stat${isCur ? ' is-cur' : ` is-${tone}`}">${_botEsc(statTxt)}</span>
        ${gripHtml}
      </button>`;
    }).join('');
    return `<div class="bot-mob-sheet-backdrop" data-cmd="botmobsheetclose" aria-hidden="true"></div>
      <section class="bot-mob-sheet" role="dialog" aria-label="切换协同 Bot">
        <div class="bot-mob-sheet-grab" aria-hidden="true"></div>
        <div class="bot-mob-sheet-head"><strong>协同 Bot 群组</strong><span>${canSortSubs ? '点击切换 · 按住手柄拖动排序' : '点击即刻切换上下文'}</span></div>
        <div class="bot-mob-sheet-list">${rowsHtml}</div>
        <div class="bot-mob-sheet-foot">
          <button type="button" class="bot-mob-sheet-btn is-primary" data-cmd="botgroupopenmodal">＋ 新建专职 Bot</button>
          <button type="button" class="bot-mob-sheet-btn" data-cmd="botgrouptoggleoverview">全组进度总览</button>
        </div>
      </section>`;
  }

  const shortName = _botMobileShortName(activeBot);
  return `<div class="bot-mob-sheet-backdrop" data-cmd="botmobsheetclose" aria-hidden="true"></div>
    <section class="bot-mob-sheet" role="dialog" aria-label="${botUiText('当前')} Bot 快捷菜单">
      <div class="bot-mob-sheet-grab" aria-hidden="true"></div>
      <div class="bot-mob-sheet-head"><strong>${_botEsc(shortName)} · 快捷操作</strong><span>${_botEsc(activeBot.role || '全局智能秘书')}</span></div>
      <div class="bot-mob-action-list">
        <button type="button" class="bot-mob-act-row" data-cmd="botnewchat">
          <span>开启新会话（重置当前对话上下文）</span>
          <span class="bot-mob-act-go">${botUiText('新建')} ›</span>
        </button>
        <button type="button" class="bot-mob-act-row" data-cmd="botmobrail">
          <span>当前关联任务与专项抽屉</span>
          <span class="bot-mob-act-go">${actReq > 0 ? `${actReq} 待处理 ›` : '查看 ›'}</span>
        </button>
        <button type="button" class="bot-mob-act-row" data-cmd="botgrouprename" data-key="${_botEsc(activeBot.id)}">
          <span>${botUiText('编辑')} ${_botEsc(shortName)} 名称与样式</span>
          <span class="bot-mob-act-go">${botUiText('配置')} ›</span>
        </button>
        <button type="button" class="bot-mob-act-row" data-cmd="botopenrules">
          <span>${_botEsc(shortName)} 习惯与全局规则</span>
          <span class="bot-mob-act-go">管理 ›</span>
        </button>
        <button type="button" class="bot-mob-act-row" data-cmd="mhome">
          <span>返回任务与专项主看板</span>
          <span class="bot-mob-act-go">${botUiText('看板')} ›</span>
        </button>
      </div>
    </section>`;
}

// Keep the text of each turn. Only the latest draft revision needs action buttons.
// Project per visible session, without mutating history used by the secretary.
function _botLatestDraftCards(messages) {
  const amended = new Set();
  const tasks = typeof data !== 'undefined' && Array.isArray(data?.tasks) ? data.tasks : [];
  const pending = new Set(tasks.filter(t => t?.status === 'blocked' ||
    (t?.status === 'waiting' && t.reason === 'agent_question')).map(t => t.id));
  const shown = new Set();
  const view = messages.slice();
  for (let i = messages.length - 1; i >= 0; i--) {
    const msg = messages[i];
    if (msg?.role !== 'assistant' || !Array.isArray(msg.cards)) continue;
    const cards = msg.cards.filter(c => {
      if (!c) return true;
      if (!c.passive && !c.attention && ['candidate', 'task'].includes(c.kind) && amended.has(c.id)) return false;
      // Several messages may point at the same live question. Keep one actionable card.
      const id = c.component === 'veeco.task_status' ? c.props?.id
        : ['candidate', 'task', 'bot_task', 'deliverable'].includes(c.kind) ? c.id : null;
      if (!id || !pending.has(id)) return true;
      if (shown.has(id)) return false;
      shown.add(id);
      return true;
    });
    if (cards.length !== msg.cards.length) view[i] = { ...msg, cards };
    for (const card of cards) {
      if (card?.id && card.draft_revision && !card.passive) amended.add(card.id);
    }
  }
  return view;
}

function _renderBotChatMsgHtml(msg, idx, { activeBot, botAvHtml, keyPrefix, isHistory = false, prevCreated = 0, isMob = false }) {
  const chatMsgKey = `${keyPrefix}:${_botEsc(msg.id || idx)}`;
  const histCls = isHistory ? ' is-history-msg' : '';
  let tsDivHtml = '';
  if (isMob) {
    const curTs = Number(msg?.created || 0);
    const prevTs = Number(prevCreated || 0);
    if (curTs > 0 && (idx === 0 || !prevTs || Math.abs(curTs - prevTs) >= 600)) {
      const tsLbl = _botFmtMobileDividerTime(curTs);
      if (tsLbl) {
        tsDivHtml = `<div class="bot-grok-ts-divider" data-bot-key="${chatMsgKey}:ts"><span>${_botEsc(tsLbl)}</span></div>`;
      }
    }
  }
  if (msg.role === 'user') {
    return `${tsDivHtml}<div class="bot-chat-msg is-user cf-user${histCls}" data-bot-key="${chatMsgKey}">${_renderBotUserMsgInnerHtml(msg)}</div>`;
  }
  const cardsHtml = _renderBotMsgCardsHtml(msg);
  if (isMob) {
    return `${tsDivHtml}<div class="bot-chat-msg is-sec is-grok-card${histCls}" data-bot-key="${chatMsgKey}">
      <div class="bot-grok-card-surface">
        <div class="bot-msg-body cf-prose reading">${_botMd(msg.content)}</div>
        ${cardsHtml}
      </div>
    </div>`;
  }
  return `<div class="bot-chat-msg is-sec${histCls}" data-bot-key="${chatMsgKey}">
      <div class="bot-msg-head">${botAvHtml}<span class="bot-sec-name">${_botEsc(activeBot.name)}</span><span class="bot-msg-ts">${_botFmtClock(msg.created)}</span></div>
      <div class="bot-msg-body cf-prose reading">${_botMd(msg.content)}</div>
      ${cardsHtml}
    </div>`;
}

function _renderFreeChatRightHtml() {
  const isNarrow = _botIsNarrow();
  const isMob = typeof isMobileViewport === 'function' && isMobileViewport();
  const activeBot = _getActiveBotMember();
  const isMaster = Boolean(activeBot.is_master);
  const subBots = _getBotGroupMembers().filter(b => !b.is_master);
  const mobileBtn = `<button type="button" class="bot-mob-rail-btn mobile-only" data-cmd="botmobrail" aria-label="展开任务列表">${_botListIcoSvg()}<span>${botUiText('任务')}</span></button>`;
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
  const crumbHtml = `<button type="button" class="bot-tb-pill" data-cmd="botgrouprename" data-key="${_botEsc(activeBot.id)}" data-bot-mascot-color="${pillColor}" data-bot-work-mode="${_botEsc(workMotion.mode)}" aria-label="${botUiText('打开')} Bot ${botUiText('设置')}：${_botEsc(activeBot.name)}">${mascotWrapHtml}<span class="bot-tb-pill-name">${_botEsc(activeBot.name)}</span><span class="bot-tb-rename-icon" aria-hidden="true">${editIco}</span></button>`;
  _applyBotDesktopTitlebar({ title: activeBot.name, customCrumbHtml: crumbHtml });

  const botAvHtml = _renderBotMascot(activeBot.shape, activeBot.color, 'bot-msg-mascot', isMaster);
  const bidEsc = _botEsc(activeBot.id);

  let historyTopHtml = '';
  if (hasHistory) {
    if (loadingHist) {
      historyTopHtml = `<div class="bot-history-top is-loading" data-bot-key="chat:${bidEsc}:hist-top"><span>正在加载更早会话…</span></div>`;
    } else if (hasMoreHist) {
      historyTopHtml = `<div class="bot-history-top" data-bot-key="chat:${bidEsc}:hist-top"><button type="button" class="bot-history-more-btn" data-cmd="botloadmorehistory" aria-label="${botUiText('加载更早的历史会话')}">${botUiText('↑ 加载更早会话')}</button></div>`;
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
        ? `<div class="bot-session-divider is-history" data-bot-key="chat:${bidEsc}:sdiv:${sidEsc}"><span>${_botEsc(timeLbl ? (globalThis.ApliotI18n?.getLocale?.() === 'en' ? `Earlier chat · ${timeLbl}` : `历史会话 · ${timeLbl}`) : botUiText('历史会话'))}</span></div>`
        : '';
      const sMsgsHtml = _botLatestDraftCards(sess.messages).map((msg, mIdx) => _renderBotChatMsgHtml(msg, mIdx, {
        activeBot,
        botAvHtml,
        keyPrefix: `chat:${bidEsc}:h:${sidEsc}`,
        isHistory: true,
        prevCreated: mIdx > 0 ? sess.messages[mIdx - 1]?.created : 0,
        isMob,
      })).join('');
      return `${sDivHtml}${sMsgsHtml}`;
    }).join('');
  }

  let currentDividerHtml = '';
  if (histSessions.length > 0) {
    const curStartTs = Number(activeTh?.created || msgs[0]?.created || 0);
    const curTimeLbl = _botFmtSessionTime(curStartTs);
    const divLbl = isFreshEmpty
      ? botUiText('已开启新会话 · 上下文已重置 · 上滑查看历史')
      : (curTimeLbl ? (globalThis.ApliotI18n?.getLocale?.() === 'en' ? `New chat · ${curTimeLbl} · Context reset` : `新会话 · ${curTimeLbl} · 上下文已重置`) : botUiText('新会话 · 上下文已重置'));
    currentDividerHtml = `<div class="bot-session-divider is-current" data-bot-key="chat:${bidEsc}:sdiv:current:${_botEsc(activeTh?.id || 'active')}"><span>${_botEsc(divLbl)}</span></div>`;
  }

  const isObSim = Boolean(isMaster && botState.ob?.simMode);
  const effectiveMsgs = isObSim ? [] : msgs;
  const effectiveHistSessions = isObSim ? [] : histSessions;

  let welcomeHtml = '';
  if (isMaster && !effectiveMsgs.length) {
    const obView = _resolveBotOnboardingViewState();
    const isZeroEngine = obView.mode === 'empty';
    const crossBotHtml = (!isObSim && subBots.length && !isZeroEngine)
      ? `<div class="bot-cross-card">${subBots.slice(0, 6).map(sb => {
          const tone = _botStatusTone(sb.status);
          return `<button type="button" class="bot-cross-row" data-cmd="botselectmember" data-key="${_botEsc(sb.id)}">
            ${_renderBotMascot(sb.shape, sb.color, 'bot-cross-svg', false)}
            <span class="bot-cross-main">
              <span class="bot-cross-name">${_botEsc(sb.name)}<span class="bot-cross-line">${_botEsc(sb.line_name || botUiText('全部工作线'))}</span></span>
              <span class="bot-cross-task">${_botEsc(sb.focus_title || sb.role || '待命中')}</span>
            </span>
            <span class="bot-cross-stat is-${tone}">${_botEsc(sb.progress_text || sb.status_label || botUiText('就绪'))}</span>
          </button>`;
        }).join('')}</div>`
      : '';
    const quickPulseHtml = isZeroEngine
      ? ''
      : `<div class="bot-welcome-pulses" role="group" aria-label="${botUiText('即时状态速查')}">
        <button type="button" class="bot-pulse-chip" data-cmd="botquickpulse" data-workspace-action="pulse" data-pulse="我现在的专项进行什么情况了，今天需要做什么？">${botUiText('专项进展与今日待办')}</button>
        <button type="button" class="bot-pulse-chip" data-cmd="botquickpulse" data-workspace-action="projects" data-pulse="看看各个项目什么情况，尤其是未开始和进行中的项目和风险">${botUiText('各项目盘点')}</button>
        <button type="button" class="bot-pulse-chip" data-cmd="botquickpulse" data-workspace-action="today" data-pulse="今天有哪些待验收和阻塞的任务？">${botUiText('待验收与阻塞')}</button>
      </div>`;
    const greetCopy = isZeroEngine
      ? botUiText('你好，我是 Vixi。先连接一个 AI 引擎，我就能帮你跟进待办、查资料和执行任务。')
      : (isMob
        ? botUiText('可以问我工作进度、待办任务，也可以直接交办新任务。')
        : botUiText('可以问我工作进度、待办任务，也可以交办新任务。'));
    const obInlineHtml = _renderBotInlineOnboardingHtml(obView);
    welcomeHtml = isMob
      ? `<div class="bot-chat-msg is-sec is-grok-card" data-bot-key="chat:${bidEsc}:welcome">
          <div class="bot-grok-card-surface">
            <div class="bot-msg-body"><p>${_botEsc(greetCopy)}</p></div>
            ${obInlineHtml}
            ${quickPulseHtml}
            ${crossBotHtml}
          </div>
        </div>`
      : `<div class="bot-chat-msg is-sec" data-bot-key="chat:${bidEsc}:welcome">
          <div class="bot-msg-head">${botAvHtml}<span class="bot-sec-name">${_botEsc(activeBot.name)}</span></div>
          <div class="bot-msg-body"><p>${_botEsc(greetCopy)}</p></div>
          ${obInlineHtml}
          ${quickPulseHtml}
          ${crossBotHtml}
        </div>`;
  }

  const msgsHtml = _botLatestDraftCards(effectiveMsgs).map((msg, idx) => _renderBotChatMsgHtml(msg, idx, {
    activeBot,
    botAvHtml,
    keyPrefix: `chat:${bidEsc}`,
    isHistory: false,
    prevCreated: idx > 0 ? effectiveMsgs[idx - 1]?.created : 0,
    isMob,
  })).join('');

  const thinkingHtml = (sending && !isObSim)
    ? _renderBotThinkingRowHtml({
        key: `chat:${activeBot.id}:thinking`,
        botName: activeBot.name,
        avHtml: _renderBotMascot(activeBot.shape, activeBot.color, 'bot-thinking-mascot', isMaster),
      })
    : '';

  const proposalCardHtml = (!isObSim && typeof renderBotGoalProposalCardHtml === 'function') ? renderBotGoalProposalCardHtml() : '';
  const obSimBarHtml = isObSim ? _renderBotOnboardingSimBarHtml() : '';
  const hasHistorySessions = effectiveHistSessions.length > 0;
  const currentSectionHtml = hasHistorySessions
    ? `<div class="bot-session-current${isFreshEmpty ? ' is-fresh-empty' : ''}" data-bot-key="chat:${bidEsc}:current-wrap">${currentDividerHtml}${welcomeHtml}${msgsHtml}${proposalCardHtml}${thinkingHtml}</div>`
    : `${obSimBarHtml}${welcomeHtml}${msgsHtml}${proposalCardHtml}${thinkingHtml}`;

  const mobileTopbarHtml = isMob
    ? _renderMobileGrokTopbarHtml({ activeBot, isSubMode: false })
    : (isNarrow
      ? `<header class="bot-v4-topbar is-bot-chat-topbar">
          <div class="bot-v4-top-left" data-bot-mascot-color="${pillColor}">${crumbHtml}</div>
          <div class="bot-v4-top-right">${mobileBtn}</div>
        </header>`
      : '');

  const skin = typeof currentBubbleSkin === 'function' ? currentBubbleSkin() : 'auto';
  return `<div class="bot-v4-main skin-${_botEsc(skin)}${isMob ? ' is-grok-mobile' : ''}">
    ${mobileTopbarHtml}
    <div class="bot-v4-stream-scroll${hasHistorySessions ? ' has-bot-history' : ''}" data-chat-scroll="1" data-chat-scroll-key="bot:${bidEsc}" data-scroll-scope="bot:${bidEsc}">
      <div class="bot-v4-stream-inner">${isObSim ? '' : historyTopHtml}${isObSim ? '' : historyHtml}${currentSectionHtml}</div>
    </div>
    ${_renderBotBgTrayHtml()}
    ${_renderPillComposerDockHtml({ mode: 'global', activeBot })}
  </div>`;
}

// ── Progressive Inline Onboarding (Zero-Modal Vixi First-Run) ────────────────

const _BOT_OB_PRESETS = [
  {
    key: 'deepseek',
    label: 'DeepSeek',
    builtinId: 'deepseek',
    protocol: 'openai',
    baseUrl: 'https://api.deepseek.com',
    defaultModel: 'deepseek-chat',
    models: ['deepseek-chat', 'deepseek-reasoner'],
  },
  {
    key: 'openai',
    label: 'OpenAI',
    builtinId: 'openai',
    protocol: 'openai',
    baseUrl: 'https://api.openai.com/v1',
    defaultModel: 'gpt-4.1',
    models: ['gpt-4.1', 'gpt-4o', 'o4-mini', 'gpt-4.1-mini'],
  },
  {
    key: 'anthropic',
    label: 'Anthropic',
    builtinId: 'anthropic',
    protocol: 'anthropic',
    baseUrl: 'https://api.anthropic.com/v1',
    defaultModel: 'claude-sonnet-4-5',
    models: ['claude-sonnet-4-5', 'claude-opus-4-1', 'claude-3-5-haiku-latest'],
  },
  {
    key: 'openrouter',
    label: 'OpenRouter',
    customSlug: 'openrouter',
    protocol: 'openai',
    baseUrl: 'https://openrouter.ai/api/v1',
    defaultModel: 'anthropic/claude-sonnet-4',
    models: ['anthropic/claude-sonnet-4', 'openai/gpt-4.1', 'deepseek/deepseek-chat-v3-0324', 'google/gemini-2.5-pro'],
  },
  {
    key: 'siliconflow',
    label: '硅基流动',
    customSlug: 'siliconflow',
    protocol: 'openai',
    baseUrl: 'https://api.siliconflow.cn/v1',
    defaultModel: 'deepseek-ai/DeepSeek-V3',
    models: ['deepseek-ai/DeepSeek-V3', 'deepseek-ai/DeepSeek-R1', 'Qwen/Qwen3-235B-A22B'],
  },
  {
    key: 'custom_api',
    label: '自定义接口',
    customSlug: 'gateway',
    protocol: 'openai',
    baseUrl: '',
    defaultModel: 'gpt-4.1',
    models: ['gpt-4.1', 'claude-sonnet-4-5', 'deepseek-chat'],
    showBaseUrl: true,
  },
];

function _botObCliDisplayName(rawId, fallback = '') {
  const id = String(rawId || '').trim().toLowerCase();
  if (id === 'codex') return 'Codex';
  if (id === 'claude') return 'Claude Code';
  if (id === 'antigravity') return 'Antigravity';
  if (id === 'gemini' || id === 'gemini_cli') return 'Gemini';
  if (id.startsWith('model:')) {
    const pid = id.slice(6).split(':')[0];
    const items = Array.isArray(data?.providers?.items) ? data.providers.items : [];
    const hit = items.find(p => p && p.id === pid);
    if (hit?.label) return hit.label;
  }
  if (id.startsWith('cli:')) {
    const cList = Array.isArray(data?.providers?.custom_agents) ? data.providers.custom_agents : [];
    const hit = cList.find(c => c && c.id === id);
    if (hit?.name) return hit.name;
  }
  return fallback || rawId || '';
}

function _botObCollectReadyLabels() {
  const prov = data?.providers || {};
  const labels = [];
  const pushUnique = lbl => {
    const clean = String(lbl || '').trim();
    if (clean && !labels.includes(clean)) labels.push(clean);
  };
  const enabledClis = Array.isArray(prov.enabled_cli_agents) ? prov.enabled_cli_agents : [];
  enabledClis.forEach(cid => pushUnique(_botObCliDisplayName(cid)));
  const customAgents = Array.isArray(prov.custom_agents) ? prov.custom_agents : [];
  customAgents.filter(c => c && c.enabled).forEach(c => pushUnique(c.name || c.id));
  const provItems = Array.isArray(prov.items) ? prov.items : [];
  provItems.filter(p => p && p.ready && p.worker_enabled).forEach(p => pushUnique(p.label || p.id));
  let defaultLabel = '';
  const defAgent = String(prov.default_engine?.agent || '').trim();
  if (defAgent) defaultLabel = _botObCliDisplayName(defAgent, prov.default_engine?.label || '');
  if (!defaultLabel && labels.length) defaultLabel = labels[0];
  return { labels, defaultLabel };
}

function _resolveBotOnboardingViewState() {
  const obSt = botState.ob || {};
  const prov = data?.providers || {};
  const obMeta = data?.onboarding || {};
  const { labels: realLabels, defaultLabel: realDef } = _botObCollectReadyLabels();

  if (obSt.simMode === 'ready') {
    const simLabels = realLabels.length ? realLabels : ['Codex', 'Claude Code'];
    return {
      mode: 'ready',
      isSim: true,
      readyLabels: simLabels,
      defaultLabel: realDef || simLabels[0] || 'Codex',
    };
  }
  if (obSt.simMode === 'empty') {
    if (obSt.simConnectedLabel) {
      return { mode: 'connected', isSim: true, connectedLabel: obSt.simConnectedLabel };
    }
    return { mode: 'empty', isSim: true };
  }

  const anyReady = Boolean(prov.any_ai_ready || realLabels.length);
  if (!anyReady) {
    const detectedClis = Array.isArray(prov.detected_cli_agents) ? prov.detected_cli_agents : [];
    if (detectedClis.length > 0 && !obMeta.completed && !obMeta.dismissed && !obMeta.cli_bootstrapped) {
      const optLabels = detectedClis.map(cid => _botObCliDisplayName(cid)).filter(Boolean);
      return {
        mode: 'ready',
        isSim: false,
        readyLabels: optLabels,
        defaultLabel: optLabels[0] || 'Codex',
      };
    }
    return { mode: 'empty', isSim: false };
  }

  if (obSt.justConnectedLabel) {
    return { mode: 'connected', isSim: false, connectedLabel: obSt.justConnectedLabel };
  }

  const autoClis = Array.isArray(obMeta.auto_enabled_clis) ? obMeta.auto_enabled_clis : [];
  if (!obMeta.inline_ready_dismissed && (obMeta.is_fresh || !obMeta.completed || autoClis.length > 0)) {
    return {
      mode: 'ready',
      isSim: false,
      readyLabels: realLabels,
      defaultLabel: realDef || realLabels[0] || '',
    };
  }
  return { mode: 'none', isSim: false };
}

function _renderBotOnboardingSimBarHtml() {
  const curMode = botState.ob?.simMode || 'empty';
  return `<div class="bot-ob-sim-bar" role="region" aria-label="新用户引导预览模式" data-bot-key="bot:ob-sim-bar">
    <div class="bot-ob-sim-meta">
      <span class="bot-ob-sim-tag">${botUiText('预览')}</span>
      <span>新用户渐进式引导（不改动当前真实配置）</span>
    </div>
    <div class="bot-ob-sim-acts">
      <div class="bot-ob-sim-seg" role="tablist" aria-label="切换新用户场景">
        <button type="button" role="tab" aria-selected="${curMode === 'ready' ? 'true' : 'false'}" class="bot-ob-sim-tab${curMode === 'ready' ? ' is-active' : ''}" data-cmd="botobsimmode" data-key="ready">已装 CLI 就绪态</button>
        <button type="button" role="tab" aria-selected="${curMode === 'empty' ? 'true' : 'false'}" class="bot-ob-sim-tab${curMode === 'empty' ? ' is-active' : ''}" data-cmd="botobsimmode" data-key="empty">零引擎接入卡态</button>
      </div>
      <button type="button" class="btn-sm subtle bot-ob-sim-exit" data-cmd="botobsimexit">退出预览</button>
    </div>
  </div>`;
}

const _BOT_OB_TAB_ICONS = {
  local: '<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="2" y="2.5" width="12" height="11" rx="2.2"/><path d="M5 6.5L7.2 8.2L5 9.9"/><path d="M8.6 10H11"/></svg>',
  api: '<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="5.8" cy="8.2" r="2.8"/><path d="M8.3 6.9L13.5 4.2"/><path d="M11.6 5.2L12.5 6.8"/><path d="M13.2 4.4L14.1 6"/></svg>',
};

function _renderBotObSkeletonTilesHtml(count = 4) {
  const n = Math.max(1, Math.min(6, Number(count || 4)));
  const items = [];
  for (let i = 0; i < n; i++) {
    items.push(`<div class="bot-ob-tile-skel" aria-hidden="true">
      <div class="bot-ob-skel-lead">
        <span class="bot-ob-skel-ico"></span>
        <span class="bot-ob-skel-line ${i % 2 === 1 ? 'is-short' : ''}"></span>
      </div>
      <span class="bot-ob-skel-pill"></span>
    </div>`);
  }
  return items.join('');
}

function _maybeAutoProbeBotOnboarding(obView) {
  if (!obView || obView.mode === 'none') return;
  const obSt = botState.ob;
  if (!obSt || obView.mode !== 'empty' || obSt.ecoProbed || obSt.ecoProbeBusy || obSt.detectBusy || typeof api !== 'function') return;
  obSt.ecoProbed = true;
  obSt.ecoProbeBusy = true;
  setTimeout(() => {
    Promise.all([
      api('/api/providers/agents/custom', { action: 'scan' }).catch(() => null),
      new Promise(r => setTimeout(r, 340)),
    ])
      .then(([res]) => {
        if (res) {
          const list = Array.isArray(res.local_models) ? res.local_models : [];
          const eco = Array.isArray(res.agents) ? res.agents : [];
          obSt.localModels = list;
          obSt.localProbed = true;
          obSt.ecoAgents = eco;
          if (typeof onboardingUi !== 'undefined') {
            onboardingUi.scanResult = res;
            onboardingUi.agentsScanned = true;
            onboardingUi.localModelsScanned = true;
          }
        }
      })
      .finally(() => {
        obSt.ecoProbeBusy = false;
        if (typeof render === 'function') render();
      });
  }, 0);
}

function _collectBotObLocalCandidates(obView) {
  const obSt = botState.ob || {};
  const isSim = Boolean(obView?.isSim);
  const prov = data?.providers || {};
  const allClis = Array.isArray(prov.cli_agents) ? prov.cli_agents : [];
  const candidateClis = allClis.filter(c => c && c.installed && (isSim || !c.enabled));

  const rawEco = Array.isArray(obSt.ecoAgents)
    ? obSt.ecoAgents
    : (Array.isArray(typeof onboardingUi !== 'undefined' ? onboardingUi.scanResult?.agents : null) ? onboardingUi.scanResult.agents : []);
  const customById = Object.fromEntries(
    (Array.isArray(prov.custom_agents) ? prov.custom_agents : []).map(c => [c.id, c])
  );
  const candidateEco = rawEco.filter(a => a && a.installed && customById[a.id]?.status !== 'pending' && (isSim || !customById[a.id]?.enabled));

  const rawRuntimes = Array.isArray(obSt.localModels)
    ? obSt.localModels
    : (Array.isArray(typeof onboardingUi !== 'undefined' ? onboardingUi.scanResult?.local_models : null) ? onboardingUi.scanResult.local_models : []);
  const detectedLocal = rawRuntimes.filter(lm => lm && (lm.installed || lm.running));
  const readyCount = candidateClis.length + candidateEco.length + detectedLocal.filter(lm => lm.running).length;
  return { candidateClis, candidateEco, detectedLocal, readyCount };
}

function _renderBotObSkillMigrationRowHtml(obView) {
  const obSt = botState.ob || {};
  if (obSt.skillRowDismissed) return '';
  const mig = typeof skillsState !== 'undefined' ? skillsState.migration : null;
  const busy = Boolean(typeof skillsState !== 'undefined' && skillsState.migrateBusy);

  if (obView?.isSim && obSt.simSkillMigrated) {
    const cnt = Number(obSt.syncedSkillCount || 0);
    return `<div class="bot-ob-skill-row is-done" data-bot-key="bot:ob-skill-mig">
      <span class="bot-ob-skill-txt"><span class="bot-ob-dot is-ok" aria-hidden="true"></span>${cnt > 0 ? `已扫描检出 <strong>${cnt}</strong> 个本机 Skills` : '已完成本机 Skills 扫描'}</span>
    </div>`;
  }
  if (!obView?.isSim && Number(obSt.syncedSkillCount || 0) > 0) {
    return `<div class="bot-ob-skill-row is-done" data-bot-key="bot:ob-skill-mig">
      <span class="bot-ob-skill-txt"><span class="bot-ob-dot is-ok" aria-hidden="true"></span>已同步 <strong>${Number(obSt.syncedSkillCount)}</strong> 个本机 Skills</span>
      <button type="button" class="bot-ob-link-btn" data-cmd="botobopensettings" data-key="set-sec-skills">查看</button>
    </div>`;
  }
  if (!obView?.isSim && mig && Number(mig.migratable_count || 0) === 0) {
    return '';
  }

  return `<div class="bot-ob-skill-row" data-bot-key="bot:ob-skill-mig">
    <span class="bot-ob-skill-txt">同步本机已有 Skills，跨 CLI 免拷贝共享</span>
    <button type="button" class="bot-ob-tile-btn" data-cmd="botobsyncskills" ${busy ? 'disabled' : ''}>${busy ? '同步中…' : '一键同步本机 Skill'}</button>
  </div>`;
}

function botOnboardingCliChoices(candidateClis, candidateEco) {
  return [
    ...candidateClis.map(c => ({ id: c.id, name: _botObCliDisplayName(c.id, c.label), command: (c.executable || c.id).split('/').pop() })),
    ...candidateEco.map(a => ({ id: a.id, slug: a.slug, name: a.name, command: a.command })),
  ];
}

function _renderBotInlineOnboardingHtml(obView) {
  if (!obView || obView.mode === 'none') return '';
  _maybeAutoProbeBotOnboarding(obView);
  const skillMigHtml = _renderBotObSkillMigrationRowHtml(obView);

  if (obView.mode === 'connected') {
    return `<div class="bot-ob-ready-strip is-connected" data-bot-key="bot:ob-connected" role="status" aria-live="polite">
      <div class="bot-ob-ready-main">
        <span class="bot-ob-dot is-ok" aria-hidden="true"></span>
        <span class="bot-ob-ready-txt">${botUiText('已启用')} <strong>${_botEsc(obView.connectedLabel || 'AI 引擎')}</strong>，现在可以直接发消息了</span>
        <div class="bot-ob-ready-acts">
          <button type="button" class="bot-ob-link-btn" data-cmd="botobopensettings" data-key="set-sec-models">管理模型</button>
          <button type="button" class="bot-ob-close-btn" data-cmd="botobdismissconnected" aria-label="收起提示" title="${botUiText('收起')}">×</button>
        </div>
      </div>
    </div>`;
  }

  if (obView.mode === 'ready') {
    const labels = Array.isArray(obView.readyLabels) ? obView.readyLabels : [];
    if (!labels.length) return '';
    const joined = labels.length > 4 ? `${labels.slice(0, 3).join('、')} 等 ${labels.length} 个引擎` : labels.join('、');
    const defNote = (labels.length > 1 && obView.defaultLabel) ? `默认 ${obView.defaultLabel}` : '';
    return `<div class="bot-ob-ready-strip" data-bot-key="bot:ob-ready" role="status">
      <div class="bot-ob-ready-main">
        <span class="bot-ob-dot is-ok" aria-hidden="true"></span>
        <span class="bot-ob-ready-txt">已就绪：<strong>${_botEsc(joined)}</strong>${defNote ? `<span class="bot-ob-def-pill">${_botEsc(defNote)}</span>` : ''}</span>
        <div class="bot-ob-ready-acts">
          <button type="button" class="bot-ob-link-btn" data-cmd="botobopensettings" data-key="set-sec-ai">切换引擎</button>
          <button type="button" class="bot-ob-close-btn" data-cmd="botobdismissready" aria-label="收起就绪提示" title="${botUiText('收起')}">×</button>
        </div>
      </div>
      ${skillMigHtml}
    </div>`;
  }

  // mode === 'empty' (Zero-Engine Inline Setup Card)
  const obSt = botState.ob || {};
  const isProbing = Boolean(obSt.ecoProbeBusy || obSt.detectBusy);
  const { candidateClis, candidateEco, detectedLocal, readyCount } = _collectBotObLocalCandidates(obView);
  const cliChoices = botOnboardingCliChoices(candidateClis, candidateEco);
  const curTab = obSt.userPickedTab
    ? (obSt.tab === 'local' ? 'local' : 'api')
    : (readyCount > 0 ? 'local' : (obSt.tab === 'local' ? 'local' : 'api'));
  const presetObj = _BOT_OB_PRESETS.find(p => p.key === obSt.preset) || _BOT_OB_PRESETS[0];
  const pickerFn = typeof richPicker === 'function' ? richPicker : null;
  const activeModel = presetObj.models.includes(obSt.model) ? obSt.model : presetObj.defaultModel;
  const isCustomModel = Boolean(obSt.customModelOpen);
  const autoSendTip = obSt.pendingAutoSend?.rawMsg
    ? `<div class="bot-ob-autosend-tip" role="status">连接任意 AI 引擎后，会自动发出刚才这条消息</div>`
    : '';

  let tabBodyHtml = '';
  if (curTab === 'api') {
    const presetChipsHtml = _BOT_OB_PRESETS.map(p => {
      const isAct = p.key === presetObj.key;
      return `<button type="button" class="bot-ob-preset-chip${isAct ? ' is-active' : ''}" data-cmd="botobpreset" data-key="${_botEsc(p.key)}" aria-pressed="${isAct ? 'true' : 'false'}">${_botEsc(p.label)}</button>`;
    }).join('');

    const modelPickerOpts = [
      ...presetObj.models.map(m => ({
        value: m,
        label: m,
        shortLabel: m,
        selected: !isCustomModel && m === activeModel,
      })),
      {
        value: '__custom__',
        label: botUiText('自定义模型 ID…'),
        shortLabel: isCustomModel && obSt.customModel ? obSt.customModel : '自定义模型',
        icon: 'compose',
        sepBefore: true,
        selected: isCustomModel,
      },
    ];
    const modelFieldCtrlHtml = pickerFn
      ? pickerFn({
          id: 'botObModelPicker',
          title: botUiText('选择默认模型'),
          ariaLabel: botUiText('选择默认模型'),
          layout: 'compact',
          extraClass: 'is-block select-pill-form bot-ob-model-picker',
          btnClass: 'ap-form-picker-btn',
          options: modelPickerOpts,
        })
      : `<input id="botObCustomModel" class="bot-ob-input" type="text" value="${_botEsc(obSt.customModel || activeModel)}" placeholder="输入模型 ID" autocomplete="off">`;

    tabBodyHtml = `<div class="bot-ob-api-pane">
      <div class="bot-ob-presets" role="group" aria-label="选择模型平台">${presetChipsHtml}</div>
      ${presetObj.showBaseUrl ? `<label class="bot-ob-field">
        <span class="bot-ob-lbl">接口地址 (Base URL)</span>
        <input id="botObBaseUrl" class="bot-ob-input" type="url" value="${_botEsc(obSt.baseUrl || '')}" placeholder="https://api.openai.com/v1" autocomplete="off">
      </label>` : ''}
      <div class="bot-ob-grid">
        <label class="bot-ob-field">
          <span class="bot-ob-lbl">API Key</span>
          <input id="botObApiKey" class="bot-ob-input" type="password" value="${_botEsc(obSt.apiKey || '')}" placeholder="${botUiText('粘贴')} API Key（仅保存在本机）" autocomplete="new-password">
        </label>
        <div class="bot-ob-field">
          <span class="bot-ob-lbl">${botUiText('默认模型')}</span>
          ${modelFieldCtrlHtml}
        </div>
      </div>
      ${isCustomModel && pickerFn ? `<label class="bot-ob-field">
        <span class="bot-ob-lbl">自定义模型 ID</span>
        <input id="botObCustomModel" class="bot-ob-input" type="text" value="${_botEsc(obSt.customModel || '')}" placeholder="例如 deepseek-chat / gpt-4.1 / qwen-max" autocomplete="off">
      </label>` : ''}
      ${obSt.error ? `<div class="bot-ob-err" role="alert">${_botEsc(obSt.error)}</div>` : ''}
      <div class="bot-ob-foot">
        <button type="button" class="btn-sm primary bot-ob-submit-btn" data-cmd="botobconnectapi" ${obSt.busy ? 'disabled' : ''}>${obSt.busy ? '正在连接验证…' : '连接并开始对话'}</button>
        <button type="button" class="bot-ob-link-btn" data-cmd="botobmoreparams">更多参数…</button>
      </div>
    </div>`;
  } else {
    const cliIcoFn = typeof cliIcon === 'function' ? cliIcon : () => '';
    const provIcoFn = typeof providerIcon === 'function' ? providerIcon : () => '';
    const runningLocal = detectedLocal.filter(lm => lm && lm.running);
    const stoppedLocal = detectedLocal.filter(lm => lm && !lm.running);

    const tileItems = [];
    cliChoices.forEach(c => {
      const ico = cliIcoFn(c.slug || c.id, c.name);
      const isPrimary = cliChoices.length === 1;
      tileItems.push(`<div class="bot-ob-tool-tile bot-ob-local-row" title="${_botEsc(c.name + ' · ' + c.command)}">
        <div class="bot-ob-tile-lead">
          ${ico ? `<span class="bot-ob-tile-ico" aria-hidden="true">${ico}</span>` : ''}
          <strong class="bot-ob-tile-name">${_botEsc(c.name)}</strong>
          <code class="bot-ob-micro-tag">${_botEsc(c.command)}</code>
        </div>
        <button type="button" class="bot-ob-tile-btn${isPrimary ? ' is-primary' : ''}" data-cmd="botobenablecli" data-key="${_botEsc(c.id)}" ${obSt.busy ? 'disabled' : ''}>${botUiText('启用')}</button>
      </div>`);
    });

    runningLocal.forEach((lm, idx) => {
      const models = Array.isArray(lm.models) ? lm.models.filter(Boolean) : [];
      const canQuick = Boolean(models.length > 0 && !lm.auth_required);
      const cleanLmLabel = String(lm.label || lm.preset || '').replace(/^本机\s*/, '');
      const ico = provIcoFn(lm.preset, models[0] || '', lm.base_url);
      const isPrimary = candidateClis.length === 0 && candidateEco.length === 0 && idx === 0 && canQuick;
      const modelHint = models[0] ? ` · ${models[0]}` : ' · 未加载模型';
      const tip = `${cleanLmLabel}（运行中${modelHint}）`;
      tileItems.push(`<div class="bot-ob-tool-tile bot-ob-local-row${isPrimary ? ' is-recommended' : ''}" title="${_botEsc(tip)}">
        <div class="bot-ob-tile-lead">
          ${ico ? `<span class="bot-ob-tile-ico" aria-hidden="true">${ico}</span>` : ''}
          <strong class="bot-ob-tile-name">${_botEsc(cleanLmLabel)}</strong>
          <span class="bot-ob-micro-tag">${_botEsc(models[0] ? botUiText('运行中') : '待载模型')}</span>
        </div>
        ${canQuick
          ? `<button type="button" class="bot-ob-tile-btn${isPrimary ? ' is-primary' : ''}" data-cmd="botobconnectlocal" data-key="${_botEsc(lm.preset)}" ${obSt.busy ? 'disabled' : ''}>接入</button>`
          : `<button type="button" class="bot-ob-tile-btn" data-cmd="botobmoreparams">${botUiText('配置')}</button>`}
      </div>`);
    });

    const maxInitialTiles = 8;
    const hiddenCount = (!obSt.localShowAll && tileItems.length > maxInitialTiles) ? (tileItems.length - maxInitialTiles) : 0;
    const visibleTiles = hiddenCount > 0 ? tileItems.slice(0, maxInitialTiles) : tileItems;

    let gridBodyHtml = '';
    if (obSt.detectBusy) {
      gridBodyHtml = `<div class="bot-ob-tool-grid is-two-col">${_renderBotObSkeletonTilesHtml(4)}</div>`;
    } else if (obSt.ecoProbeBusy) {
      const padCount = visibleTiles.length === 0 ? 4 : (visibleTiles.length % 2 === 1 ? 3 : 2);
      gridBodyHtml = `<div class="bot-ob-tool-grid is-two-col">${visibleTiles.join('')}${_renderBotObSkeletonTilesHtml(padCount)}</div>`;
    } else if (visibleTiles.length > 0) {
      const gridCls = visibleTiles.length >= 2 ? 'bot-ob-tool-grid is-two-col' : 'bot-ob-tool-grid';
      gridBodyHtml = `<div class="${gridCls}">${visibleTiles.join('')}</div>`;
    }

    const probeBannerHtml = isProbing
      ? `<div class="bot-ob-probe-banner" role="status" aria-live="polite">
          <span class="lw-health-spin" aria-hidden="true"><i></i><i></i><i></i><i></i></span>
          <span>正在自动探测本机 CLI 与本地模型…</span>
        </div>`
      : '';

    tabBodyHtml = `<div class="bot-ob-local-pane">
      ${probeBannerHtml}
      ${gridBodyHtml}
      ${(!isProbing && !visibleTiles.length) ? `<p class="bot-ob-local-desc">暂未检测到已安装的 AI CLI 或运行中的本地模型，可安装启动后点下方重新检测，或切换右侧使用 API Key 直连。</p>` : ''}
      ${obSt.error ? `<div class="bot-ob-err" role="alert">${_botEsc(obSt.error)}</div>` : ''}
      <div class="bot-ob-foot is-compact">
        <div class="bot-ob-foot-left">
          <button type="button" class="bot-ob-link-btn" data-cmd="botobdetectlocal" ${isProbing ? 'disabled' : ''}>${isProbing ? '正在检测…' : '↻ 重新检测'}</button>
          ${(!isProbing && hiddenCount > 0) ? `<button type="button" class="bot-ob-link-btn" data-cmd="botoblocalmore">展开其余 ${hiddenCount} 项 ▾</button>` : ''}
        </div>
        ${cliChoices.length > 1 && !obSt.detectBusy ? `<button type="button" class="btn-sm primary" data-cmd="botobenableallcli" ${isProbing || obSt.busy ? 'disabled' : ''}>全部启用 CLI（${cliChoices.length}）</button>` : ''}
      </div>
    </div>`;
  }

  const localTabBadge = readyCount > 0 ? ` (${readyCount})` : '';
  return `<section class="bot-ob-card" data-bot-key="bot:ob-card" aria-label="连接第一个 AI 引擎">
    ${autoSendTip}
    <div class="bot-ob-head is-clean-single">
      <strong class="bot-ob-title">连接第一个 AI 引擎</strong>
      <div class="bot-ob-tabs" role="tablist" aria-label="接入方式">
        <button type="button" role="tab" aria-selected="${curTab === 'local' ? 'true' : 'false'}" class="bot-ob-tab${curTab === 'local' ? ' is-active' : ''}" data-cmd="botobtab" data-key="local"><span class="bot-ob-tab-ico">${_BOT_OB_TAB_ICONS.local}</span><span>${botUiText('本机')} CLI / 本地模型${_botEsc(localTabBadge)}</span></button>
        <button type="button" role="tab" aria-selected="${curTab === 'api' ? 'true' : 'false'}" class="bot-ob-tab${curTab === 'api' ? ' is-active' : ''}" data-cmd="botobtab" data-key="api"><span class="bot-ob-tab-ico">${_BOT_OB_TAB_ICONS.api}</span><span>API Key 直连</span></button>
      </div>
    </div>
    ${tabBodyHtml}
    ${skillMigHtml}
  </section>`;
}

function focusBotInlineOnboardingForDraft(rawMsg, opts = {}) {
  if (typeof document === 'undefined') return false;
  const activeBot = _getActiveBotMember();
  if (!activeBot || !activeBot.is_master || botState.rightMode !== 'chat') return false;
  const obView = _resolveBotOnboardingViewState();
  if (obView.mode !== 'empty') return false;
  const cleanMsg = String(rawMsg || '').trim();
  if (cleanMsg) {
    botState.ob.pendingAutoSend = {
      rawMsg: cleanMsg,
      scopeKey: String(opts?.scopeKey || ''),
    };
  }
  const { readyCount } = _collectBotObLocalCandidates(obView);
  botState.ob.tab = readyCount > 0 ? 'local' : 'api';
  botState.ob.error = '';
  if (typeof render === 'function') render();
  setTimeout(() => {
    const card = document.querySelector('.bot-ob-card');
    if (card && typeof card.scrollIntoView === 'function') {
      card.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    }
    const focusEl = document.getElementById('botObApiKey') || card?.querySelector('.bot-ob-tile-btn.is-primary, .bot-ob-tile-btn');
    if (focusEl) focusEl.focus();
  }, 20);
  return true;
}

async function _flushBotOnboardingPendingAutoSend() {
  const pending = botState.ob?.pendingAutoSend;
  if (!pending || !pending.rawMsg) return false;
  botState.ob.pendingAutoSend = null;
  const form = typeof document !== 'undefined' ? document.getElementById('agentForm') : null;
  const ta = typeof document !== 'undefined' ? document.getElementById('agentInput') : null;
  if (form && ta && typeof form.requestSubmit === 'function') {
    ta.value = pending.rawMsg;
    if (typeof syncComposerTextareaHeight === 'function') {
      syncComposerTextareaHeight(ta, { keepScrollPinned: false });
    }
    form.requestSubmit();
    return true;
  }
  if (typeof sendAgentMessage === 'function') {
    const bucket = typeof getComposerAttBucket === 'function' ? getComposerAttBucket('agent', pending.scopeKey) : null;
    await sendAgentMessage(pending.rawMsg, { isBot: true, scopeKey: pending.scopeKey, attachments: [...(bucket?.items || [])] });
    return true;
  }
  return false;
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
  if (id === 'confirm_task' || id === 'accept' || id === 'mark_done') {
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
  if (id === 'archive') {
    return '<svg class="bot-act-ico" viewBox="0 0 16 16" aria-hidden="true"><rect x="2" y="3" width="12" height="3" rx="1"/><path d="M3.5 6v6.5h9V6M6.5 8.5h3"/></svg>';
  }
  if (id === 'reopen_verify') {
    return '<svg class="bot-act-ico" viewBox="0 0 16 16" aria-hidden="true"><rect x="3" y="3" width="10" height="11" rx="1.5"/><path d="M6 2h4v2H6zM5.5 8.5l1.7 1.7 3.5-3.5"/></svg>';
  }
  if (id === 'restore_matter' || id === 'rescue' || id === 'retry_task' || id === 'reject_rework') {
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
  if (id === 'mark_done') return '标记为已完成并归档（与忽略区分，支持随时恢复）';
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
  const isManualDone = mat.verify_source === 'manual_done';
  const note = String(mat.dismiss_note || '').trim();
  if (isManualDone) {
    return `<div class="bot-dismiss-banner is-done" data-bot-key="dismiss-banner:${_botEsc(mat.id)}">
    <span class="bot-dismiss-banner-ico" aria-hidden="true">${_botActIcoSvg('mark_done')}</span>
    <span class="bot-dismiss-banner-text">${note ? `已标记完成 · 备注：${_botEsc(note)}` : '已标记完成，归档至「已完成」'}</span>
  </div>`;
  }
  if (!isIgnored && !note) return '';
  return `<div class="bot-dismiss-banner" data-bot-key="dismiss-banner:${_botEsc(mat.id)}">
    <span class="bot-dismiss-banner-ico" aria-hidden="true">${_botActIcoSvg('ignore')}</span>
    <span class="bot-dismiss-banner-text">${note ? `已忽略 · 备注：${_botEsc(note)}` : '已忽略此任务，不再提醒'}</span>
  </div>`;
}

function _renderBotMatterActionBarHtml(mat, rawActs, opts = {}) {
  if (!mat) return '';
  const isArchivedMat = mat.bucket === 'archived';
  const isIgnoredMat = isArchivedMat && mat.verify_source === 'ignored';
  const isManualDoneMat = isArchivedMat && mat.verify_source === 'manual_done';
  const defaultTaskId = String(opts.taskId || '').trim();
  const extraCls = String(opts.extraClass || '').trim();
  const sourceActs = Array.isArray(rawActs) ? rawActs.filter(Boolean) : [];

  let acts = [];
  if (isArchivedMat) {
    if (isIgnoredMat || isManualDoneMat) {
      acts = [{ id: 'restore_matter', label: '恢复待处理', style: 'secondary' }];
    } else {
      acts = [
        { id: 'reopen_verify', label: '移回待验收', style: 'secondary', task_id: defaultTaskId },
        ...sourceActs.filter(a => !['accept', 'archive', 'mark_read', 'mark_done', 'reopen_verify', 'ignore', 'dismiss', 'restore_matter'].includes(a.id)),
      ];
    }
  } else {
    acts = sourceActs.map(a => ({ ...a }));
    const hasTriageAction = acts.some(a => ['send_feishu', 'assign_research', 'snooze', 'confirm_task', 'rescue', 'mark_read'].includes(a.id));
    if (hasTriageAction && !acts.some(a => a.id === 'mark_done' || a.id === 'accept')) {
      const insIdx = acts.findIndex(a => ['snooze', 'ignore', 'dismiss', 'mute_similar'].includes(a.id));
      const doneAct = { id: 'mark_done', label: botUiText('已完成'), style: 'secondary' };
      if (insIdx >= 0) acts.splice(insIdx, 0, doneAct);
      else acts.push(doneAct);
    }
    if (hasTriageAction && !acts.some(a => a.id === 'ignore' || a.id === 'dismiss')) {
      acts.push({ id: 'ignore', label: '忽略', style: 'ghost', supports_note: true });
    }
  }

  const dismissBannerHtml = opts.includeDismissBanner === false ? '' : _renderBotDismissBannerHtml(mat);
  if (!acts.length) return dismissBannerHtml;

  const finalActionId = !isArchivedMat && ({ verify: 'accept', recent_done: 'archive' })[mat.sub_bucket];
  const finalAction = acts.find(a => a.id === finalActionId);
  const utilityIds = new Set(['snooze', 'ignore', 'dismiss', 'mute_similar', 'mark_read']);
  const mainActs = [];
  const utilActs = [];
  for (const a of acts) {
    if (a === finalAction) continue;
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

  const isRecentDelivery = !isArchivedMat && mat.sub_bucket === 'recent_done';
  const researchPicker = mainActs.some(a => a.research_project) && !mat.line_root_path
    ? richPicker({
      id: 'botResearchProject_' + mat.id, name: 'research_line', title: '排查项目',
      options: [{ value: '', label: '选择排查范围' }, { value: 'evidence-only', label: '仅分析告警原文',
        selected: botState.researchProjectByMatter[mat.id] === 'evidence-only' }, ...(botState.workspace?.lines || [])
        .filter(l => l.root_path)
        .map(l => ({ value: l.id, label: l.name, selected: l.id === botState.researchProjectByMatter[mat.id] }))],
    }) : '';
  const mainHtml = researchPicker + mainActs.map(a => renderBtn(a, a.style === 'primary' ? 'primary' : 'secondary')).join('');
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
            <button type="button" class="bot-act-btn is-ghost is-compact" data-cmd="botignorenotecancel">${botUiText('取消')}</button>
            <button type="button" class="bot-act-btn is-primary is-compact" data-cmd="botignorenotesubmit" data-matter="${_botEsc(mat.id)}" data-rev="${mat.revision}">确认忽略</button>
          </div>
        </div>
      </div>`
    : '';

  const finalHtml = finalAction ? renderBtn(finalAction, 'primary') : '';
  return `${dismissBannerHtml}<div class="bot-action-row${finalAction ? ' is-delivery-review' : ''}${isRecentDelivery ? ' is-recent-delivery' : ''}${extraCls ? ` ${extraCls}` : ''}" data-bot-key="act-row:${_botEsc(mat.id)}">${mainHtml}${sepHtml}${utilParts.join('')}${finalHtml}</div>${noteBarHtml}`;
}

// ── Right View A: Matter Conversation ────────────────────────────────────────

function _renderMatterChatRightHtml() {
  const isNarrow = _botIsNarrow();
  const det = botState.activeDetail;
  const mat = det?.matter || null;
  const mobileBtn = `<button type="button" class="bot-mob-rail-btn mobile-only" data-cmd="botmobrail" aria-label="展开任务列表">${_botListIcoSvg()}<span>${botUiText('任务')}</span></button>`;

  if (!mat) {
    return _renderFreeChatRightHtml();
  }

  // If this is a single-task matter linked to a real Agent Core task, render the unified embedded Agent Core view directly inside Bot!
  if (det?.task_live?.task_id && !(det?.graph?.is_multi_task)) {
    return _renderSingleTaskLiveViewHtml();
  }
  const fpCandId = String(mat.source_fingerprint || '').startsWith('cand:')
    ? String(mat.source_fingerprint).slice(5).trim()
    : '';
  if (fpCandId && !(det?.graph?.is_multi_task)) {
    const linkedCand = (typeof data !== 'undefined' && Array.isArray(data?.candidates))
      ? data.candidates.find(x => x && x.id === fpCandId)
      : null;
    if (linkedCand) {
      return _renderBotCandidateDraftViewHtml(linkedCand, {
        matter: mat,
        isNarrow,
        backBtnHtml: _renderBotBackToChatBtnHtml(),
        mobileBtn,
        skin: typeof currentBubbleSkin === 'function' ? currentBubbleSkin() : 'auto',
      });
    }
  }

  const isArchivedMat = mat.bucket === 'archived';
  const isDanger = !isArchivedMat && (mat.sub_bucket === 'urgent' || mat.sub_bucket === 'blocked');

  const matVerifyTagHtml = _renderBotDetailVerifyBadgeHtml(mat);
  const backBtnHtml = _renderBotBackToChatBtnHtml();
  const matTitle = _botMatterDisplayTitle(mat);
  const crumbHtml = `${backBtnHtml}<span class="bot-crumb-sep" aria-hidden="true"></span><span class="bot-top-dot${isDanger ? ' is-danger' : ''}" aria-hidden="true"></span><h2 class="bot-v4-top-title" title="${_botEsc(matTitle)}">${_botEsc(matTitle)}</h2>${matVerifyTagHtml}`;
  _applyBotDesktopTitlebar({ title: matTitle, customCrumbHtml: crumbHtml });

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
        return `<div class="bot-chat-msg is-user cf-user" data-bot-key="${msgKey}">${_renderBotUserMsgInnerHtml(msg)}</div>`;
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

  const goalLinkBarHtml = typeof renderTaskGoalLinkBarHtml === 'function'
    ? renderTaskGoalLinkBarHtml({ id: String(mat.source_fingerprint || '').replace(/^(?:task|cand):/, '') })
    : '';

  const skin = typeof currentBubbleSkin === 'function' ? currentBubbleSkin() : 'auto';
  return `<div class="bot-v4-main skin-${_botEsc(skin)}">
    ${mobileTopbarHtml}
    ${goalLinkBarHtml}
    <div class="bot-v4-stream-scroll" data-chat-scroll="1" data-chat-scroll-key="matter:${_botEsc(mat.id)}" data-scroll-scope="matter:${_botEsc(mat.id)}">
      <div class="bot-v4-stream-inner">${streamHtml}${thinkingHtml}</div>
    </div>
    ${_renderPillComposerDockHtml({ mode: 'matter', matter: mat })}
  </div>`;
}

// ── Right View B0: Embedded Agent Core Unified Task View (Single Task) ───────

function _closeBalancedTitle(rawTitle) {
  const s = String(rawTitle || '').trim();
  if (!s) return '';
  let prefix = s;
  const hadEllipsis = /[…]+$/.test(prefix);
  if (hadEllipsis) prefix = prefix.replace(/[…]+$/, '').trimEnd();
  const pairs = [['「', '」'], ['『', '』'], ['（', '）'], ['“', '”']];
  let closers = '';
  for (const [op, cl] of pairs) {
    const diff = prefix.split(op).length - prefix.split(cl).length;
    if (diff > 0) closers += cl.repeat(Math.min(diff, 2));
  }
  if (!closers && !hadEllipsis) return s;
  return `${prefix}${closers}${hadEllipsis ? '…' : ''}`;
}

function _parseBotCandidateDraftContent(cand) {
  const rawTitle = String(cand?.title || '').trim();
  const rawBody = String(cand?.body || '').trim();
  const rawCriteria = String(cand?.criteria || '').trim();

  let mainBody = rawBody;
  const limits = [];
  const limIdx = mainBody.indexOf('\n\n执行限制\n');
  if (limIdx >= 0) {
    const limTail = mainBody.slice(limIdx + '\n\n执行限制\n'.length).trim();
    mainBody = mainBody.slice(0, limIdx).trim();
    for (const ln of limTail.split('\n')) {
      const cleaned = ln.replace(/^\s*-\s*/, '').trim();
      if (cleaned) limits.push(cleaned);
    }
  }

  let rawOrigin = '';
  let specText = mainBody;
  const ctxMarker = '\n\n结合上文：';
  const ctxIdx = mainBody.indexOf(ctxMarker);
  if (ctxIdx >= 0) {
    rawOrigin = mainBody.slice(0, ctxIdx).trim();
    specText = mainBody.slice(ctxIdx + ctxMarker.length).trim();
  }
  if (!specText) specText = rawBody || rawTitle;

  let headingTitle = _botMatterDisplayTitle(cand, rawTitle || '任务草案') || '任务草案';
  const flatSpec = specText.replace(/\s+/g, ' ').trim();
  const colonLeadMatch = flatSpec.match(/^(.{10,84}?)[：:]\s*(?:1[\.、]|（1）|\(1\)|①)/);
  if (colonLeadMatch && headingTitle.length >= 60) {
    headingTitle = colonLeadMatch[1].trim();
  } else if (headingTitle.length > 88) {
    let cut = -1;
    for (const sep of '；;。！？.!?,，') {
      const pos = headingTitle.lastIndexOf(sep, 88);
      if (pos >= 54 && pos > cut) cut = pos;
    }
    headingTitle = `${(cut >= 54 ? headingTitle.slice(0, cut) : headingTitle.slice(0, 87)).trimEnd()}…`;
  }
  headingTitle = _closeBalancedTitle(headingTitle);

  let leadText = '';
  let listRaw = specText;
  const specLeadMatch = flatSpec.match(/^(.{6,140}?[：:])\s*(1[\.、]\s*[\s\S]+)$/);
  if (specLeadMatch) {
    leadText = specLeadMatch[1].replace(/[：:]\s*$/, '').trim();
    listRaw = specLeadMatch[2].trim();
  }
  let points = [];
  if (/^(?:1[\.、]|（1）|\(1\)|①)\s*/.test(listRaw)) {
    const parts = listRaw
      .split(/(?:^|\s*[；;\n]\s*)(?:(?:\d+[\.、])|(?:[（(]\d+[）)])|[①②③④⑤⑥⑦⑧⑨⑩])\s*/g)
      .map(s => s.trim())
      .filter(Boolean);
    if (parts.length >= 2) {
      points = parts;
    }
  }
  if (!points.length) leadText = '';

  const markdownBody = points.length >= 2
    ? ''
    : (typeof markdown === 'function' ? markdown(specText) : `<p>${_botEsc(specText).replace(/\n/g, '<br>')}</p>`);

  const criteriaList = rawCriteria
    ? rawCriteria.split(/[；;\n]+/).map(s => s.trim()).filter(Boolean)
    : [];

  return {
    headingTitle,
    leadText,
    points,
    specText,
    markdownBody,
    rawOrigin,
    limits,
    criteriaList,
  };
}

function _renderBotCandidateDraftViewHtml(cand, { matter = null, isNarrow = false, backBtnHtml = '', mobileBtn = '', skin = 'auto' } = {}) {
  const packets = (typeof data !== 'undefined' && Array.isArray(data?.weekly_packets)) ? data.weekly_packets : [];
  if (packets.some(p => p && p.candidate === cand.id) && typeof weeklyFocus === 'function') {
    const candTitle = _botMatterDisplayTitle(cand, cand.title || '任务草案') || '任务草案';
    const crumbHtml = `${backBtnHtml}<span class="bot-crumb-sep" aria-hidden="true"></span><h2 class="bot-v4-top-title" title="${_botEsc(candTitle)}">${_botEsc(candTitle)}</h2>`;
    _applyBotDesktopTitlebar({ title: candTitle, customCrumbHtml: crumbHtml });
    const atts = typeof renderOfficeAttachments === 'function' ? renderOfficeAttachments(cand.attachments) : '';
    const cardHtml = weeklyFocus(cand, packets.find(p => p.candidate === cand.id), typeof previousMaterial !== 'undefined' ? previousMaterial.get(cand.id) : undefined);
    return `<div class="bot-v4-main is-embedded-core skin-${_botEsc(skin)}">
      ${isNarrow ? `<header class="bot-v4-topbar"><div class="bot-v4-top-left">${backBtnHtml}<h2 class="bot-v4-top-title">${_botEsc(candTitle)}</h2></div><div class="bot-v4-top-right">${mobileBtn}</div></header>` : ''}
      <div class="session-workspace is-bot-embedded">
        <div class="session-scroll" id="sessionScroll" data-task-id="cand:${_botEsc(cand.id)}">
          <div class="session-stream is-bot-embedded">
            ${atts ? `<div class="session-att-card"><strong>附带材料</strong>${atts}</div>` : ''}
            ${cardHtml}
          </div>
        </div>
      </div>
    </div>`;
  }

  const parsed = _parseBotCandidateDraftContent(cand);
  const glyph = _botStatusGlyphHtml('candidate');
  const flowLabel = (typeof flows !== 'undefined' && flows[cand.flow]) ? flows[cand.flow] : (cand.flow || botUiText('任务'));
  const itemLine = String(cand.line || matter?.line || '').trim();
  const lineLabel = _botLineNameById(itemLine) || (matter?.line_name && matter.line_name !== '全局' ? matter.line_name : '');
  const allLines = (typeof data !== 'undefined' && Array.isArray(data?.lines)) ? data.lines : [];
  const lineSwitchHtml = (lineLabel && allLines.length > 1)
    ? `<button type="button" class="bot-core-proj-chip" data-cmd="botreassignlinepicker" data-key="${_botEsc(cand.id)}" data-line="${_botEsc(itemLine)}" title="所属项目：${_botEsc(lineLabel)} · 点击切换项目" aria-haspopup="listbox" aria-expanded="false">${_botFolderIcoSvg('bot-single-proj-ico')}<span>${_botEsc(lineLabel)}</span>${_botChevronDownSvg('bot-core-proj-caret')}</button>`
    : (lineLabel ? `<span class="bot-single-proj-tag">${_botFolderIcoSvg('bot-single-proj-ico')}<span>${_botEsc(lineLabel)}</span></span>` : '');

  const crumbHtml = isNarrow
    ? `${backBtnHtml}<span class="bot-v4-top-node" title="${_botEsc(parsed.headingTitle)}">${glyph}<span>${_botEsc(parsed.headingTitle)}</span></span>`
    : `${backBtnHtml}<span class="bot-crumb-sep" aria-hidden="true"></span><span class="bot-v4-top-node" title="${_botEsc(parsed.headingTitle)}">${glyph}<span>${_botEsc(parsed.headingTitle)}</span></span>`;
  _applyBotDesktopTitlebar({ title: parsed.headingTitle, customCrumbHtml: crumbHtml });

  const schedStripHtml = `<div class="bot-core-sched-strip" data-bot-key="cand-sched:${_botEsc(cand.id)}">
    <div class="bot-core-sched-left">
      <span class="bot-node-status-pill is-waiting">${glyph}<span>待确认草案</span></span>
      <span class="bot-core-round-pill">${_botEsc(flowLabel)}</span>
    </div>
    <div class="bot-core-sched-right">
      ${lineSwitchHtml}
    </div>
  </div>`;

  const createdStr = cand.created && typeof time === 'function' ? time(cand.created) : '';
  const metaParts = [cand.origin || cand.source || 'Agent 起草', createdStr, cand.exec_mode === 'sandbox' ? '沙盒只读' : ''].filter(Boolean);
  const attsList = Array.isArray(cand.attachments) ? cand.attachments : [];
  const attsInner = attsList.length
    ? (typeof renderCfAttachments === 'function'
      ? renderCfAttachments(attsList)
      : (typeof renderOfficeAttachments === 'function' ? renderOfficeAttachments(attsList) : ''))
    : '';
  const attsSectionHtml = attsInner
    ? `<section class="bot-draft-sec is-atts">
        <div class="bot-draft-sec-head"><span class="bot-draft-sec-lbl">附带材料</span><span class="bot-draft-sec-cnt">${attsList.length}</span></div>
        <div class="bot-draft-atts">${attsInner}</div>
      </section>`
    : '';

  const showLead = Boolean(
    parsed.leadText
    && parsed.leadText.replace(/[：:]\s*$/, '').trim() !== parsed.headingTitle.replace(/[：:]\s*$/, '').trim()
  );
  const specBodyHtml = parsed.points.length >= 2
    ? `${showLead ? `<p class="bot-draft-lead">${_botEsc(parsed.leadText)}</p>` : ''}
       <ol class="bot-draft-points">${parsed.points.map(pt => `<li>${_botEsc(pt)}</li>`).join('')}</ol>`
    : `<div class="bot-draft-md reading">${parsed.markdownBody}</div>`;

  const limitsHtml = parsed.limits.length
    ? `<div class="bot-draft-limits">
        <span class="bot-draft-limits-lbl">执行限制</span>
        <ul>${parsed.limits.map(item => `<li>${_botEsc(item)}</li>`).join('')}</ul>
      </div>`
    : '';

  const originFoldHtml = (parsed.rawOrigin && parsed.rawOrigin !== parsed.specText)
    ? `<details class="bot-draft-origin">
        <summary>查看原始交办记录</summary>
        <div class="bot-draft-origin-body">${_botEsc(parsed.rawOrigin)}</div>
      </details>`
    : '';

  const criteriaHtml = parsed.criteriaList.length
    ? `<section class="bot-draft-sec is-criteria">
        <div class="bot-draft-sec-head"><span class="bot-draft-sec-lbl">${botUiText('验收标准')}</span></div>
        ${parsed.criteriaList.length >= 2
          ? `<ul class="bot-draft-crit-list">${parsed.criteriaList.map(cItem => `<li>${_botEsc(cItem)}</li>`).join('')}</ul>`
          : `<p class="bot-draft-crit-single">${_botEsc(parsed.criteriaList[0])}</p>`}
      </section>`
    : '';

  const agentLabel = cand.flow === 'archive'
    ? '本机校验'
    : ((typeof agentDisplayLabel === 'function' ? agentDisplayLabel(cand.agent) : '')
      || (typeof names !== 'undefined' && names[cand.agent])
      || cand.agent
      || botUiText('自动'));
  const reviewerLabel = (typeof names !== 'undefined' && names[cand.reviewer])
    || (cand.reviewer === 'auto' ? '自动调优' : (cand.reviewer || '自动调优'));
  const targetLabel = cand.target && typeof targetName === 'function' ? targetName(cand.target) : '';
  const footMetaItems = [
    `<span class="bot-draft-meta-item"><span class="bot-draft-meta-k">${botUiText('执行')}</span><span class="bot-draft-meta-v">${_botEsc(agentLabel)}</span></span>`,
    `<span class="bot-draft-meta-item"><span class="bot-draft-meta-k">验收</span><span class="bot-draft-meta-v">${_botEsc(reviewerLabel)}</span></span>`,
  ];
  if (cand.target && targetLabel && targetLabel !== '本工作台') {
    footMetaItems.push(`<span class="bot-draft-meta-item"><span class="bot-draft-meta-k">交付</span><span class="bot-draft-meta-v">${_botEsc(targetLabel)}</span></span>`);
  }

  return `<div class="bot-v4-main is-embedded-core skin-${_botEsc(skin)}">
    ${isNarrow ? `<header class="bot-v4-topbar"><div class="bot-v4-top-left">${crumbHtml}</div><div class="bot-v4-top-right">${mobileBtn}</div></header>` : ''}
    <div class="session-workspace is-bot-embedded">
      <div class="session-scroll" id="sessionScroll" data-task-id="cand:${_botEsc(cand.id)}">
        <div class="session-stream is-bot-embedded">
          ${schedStripHtml}
          <article class="bot-draft-stage" data-bot-key="cand-stage:${_botEsc(cand.id)}">
            <header class="bot-draft-head">
              <div class="bot-draft-title-wrap">
                <h2 class="bot-draft-title">${_botEsc(parsed.headingTitle)}</h2>
                <div class="bot-draft-sub">${_botEsc(metaParts.join(' · '))}</div>
              </div>
              <div class="bot-draft-head-acts">
                <button type="button" class="bot-btn-ghost bot-draft-edit-btn" data-cmd="edit" data-key="${_botEsc(cand.id)}">编辑草案</button>
              </div>
            </header>
            ${attsSectionHtml}
            <section class="bot-draft-sec is-spec">
              <div class="bot-draft-sec-head"><span class="bot-draft-sec-lbl">任务内容与执行范围</span></div>
              ${specBodyHtml}
              ${limitsHtml}
              ${originFoldHtml}
            </section>
            ${criteriaHtml}
            <footer class="bot-draft-foot">
              <div class="bot-draft-meta-chips">${footMetaItems.join('')}</div>
              <div class="bot-draft-actions">
                <button type="button" class="bot-btn-ghost" data-cmd="ignore" data-key="${_botEsc(cand.id)}">忽略</button>
                <button type="button" class="primary bot-draft-confirm-btn" data-cmd="dispatch" data-key="${_botEsc(cand.id)}@${_botEsc(cand.version)}">确认并派工</button>
              </div>
            </footer>
          </article>
        </div>
      </div>
    </div>
  </div>`;
}

function _botStopSquareSvg(cls = 'bot-stop-sq-ico') {
  return `<svg class="${cls}" viewBox="0 0 16 16" aria-hidden="true"><circle cx="8" cy="8" r="6.4" fill="none" stroke="currentColor" stroke-width="1.3"/><rect x="5.4" y="5.4" width="5.2" height="5.2" rx="0.85" fill="currentColor"/></svg>`;
}

function _collectBotActiveBgItems() {
  const tasks = typeof data !== 'undefined' && Array.isArray(data?.tasks) ? data.tasks : [];
  const wsMatters = Array.isArray(botState.workspace?.matters) ? botState.workspace.matters : [];
  const wsArchived = Array.isArray(botState.workspace?.archived_matters) ? botState.workspace.archived_matters : [];
  const activeBot = _getActiveBotMember();
  const scopeLine = _botRailBoundLine(activeBot) || '';
  const matterByTask = new Map();
  for (const m of [...wsMatters, ...wsArchived]) {
    if (!m) continue;
    const fp = String(m.source_fingerprint || '');
    if (fp.startsWith('task:')) matterByTask.set(fp.slice(5).trim(), m);
  }
  const runningTasks = [];
  const runningDaemons = [];
  const seenDmIds = new Set();
  for (const t of tasks) {
    if (!t || !t.id) continue;
    if (scopeLine && t.line && t.line !== scopeLine) continue;
    const linkedMat = matterByTask.get(t.id) || null;
    if (!t.archived_at && ['running', 'queued', 'publishing', 'remote'].includes(t.status)) {
      runningTasks.push({
        kind: 'task',
        id: t.id,
        title: String(t.current_title || t.title || t.id),
        status: t.status,
        revision: Number(t.revision || 0),
        matterId: linkedMat?.id || '',
        lineName: _botLineNameById(t.line) || '',
      });
    }
    if (Array.isArray(t.daemons)) {
      for (const dm of t.daemons) {
        if (!dm || !dm.id || dm.status !== 'running' || seenDmIds.has(dm.id)) continue;
        seenDmIds.add(dm.id);
        runningDaemons.push({
          kind: 'daemon',
          id: dm.id,
          label: String(dm.label || dm.id),
          pid: Number(dm.pid || 0),
          taskId: t.id,
          taskTitle: String(t.current_title || t.title || t.id),
          matterId: linkedMat?.id || '',
          archived: Boolean(t.archived_at || linkedMat?.bucket === 'archived'),
          healthOk: dm.health_ok,
          healthUrl: dm.health_url || '',
        });
      }
    }
  }
  return { tasks: runningTasks, daemons: runningDaemons, total: runningTasks.length + runningDaemons.length };
}

function _renderBotBgTrayHtml() {
  const bg = _collectBotActiveBgItems();
  if (!bg.total) return '';
  const open = Boolean(botState.bgTrayOpen);
  const parts = [];
  if (bg.tasks.length) parts.push(`${bg.tasks.length} 个任务`);
  if (bg.daemons.length) parts.push(`${bg.daemons.length} 个常驻`);
  const summaryLbl = `${bg.total} 个后台运行中${parts.length > 1 ? ` · ${parts.join(' / ')}` : ''}`;
  let popHtml = '';
  if (open) {
    const taskRows = bg.tasks.map(t => `<div class="bot-bg-tray-row" data-bot-key="bg-t:${_botEsc(t.id)}">
      <button type="button" class="bot-bg-tray-main" data-cmd="botbgopentask" data-key="${_botEsc(t.id)}" data-matter="${_botEsc(t.matterId)}" title="点击进入任务对话">
        <span class="bot-bg-tray-dot is-task" aria-hidden="true"></span>
        <span class="bot-bg-tray-title">${_botEsc(t.title)}</span>
        ${t.lineName ? `<span class="bot-bg-tray-meta">${_botEsc(t.lineName)}</span>` : ''}
      </button>
      <button type="button" class="bot-bg-tray-stop" data-cmd="botstoptask" data-key="${_botEsc(t.id)}" data-rev="${t.revision}" title="停止任务" aria-label="停止任务：${_botEsc(t.title)}">${_botStopSquareSvg('bot-stop-sq-ico')}</button>
    </div>`).join('');
    const dmRows = bg.daemons.map(d => {
      const bad = d.healthOk === false;
      const dotCls = bad ? 'is-unhealthy' : 'is-running';
      const meta = d.archived ? '已归档任务' : (d.pid ? `PID ${d.pid}` : '');
      return `<div class="bot-bg-tray-row" data-bot-key="bg-d:${_botEsc(d.id)}">
        <button type="button" class="bot-bg-tray-main" data-cmd="botbgopendm" data-task="${_botEsc(d.taskId)}" data-matter="${_botEsc(d.matterId)}" title="点击进入关联任务查看">
          <span class="bot-daemon-dot ${dotCls}" aria-hidden="true"></span>
          <span class="bot-bg-tray-title">${_botEsc(d.label)}</span>
          ${meta ? `<span class="bot-bg-tray-meta">${_botEsc(meta)}</span>` : ''}
        </button>
        <button type="button" class="bot-bg-tray-stop-dm" data-cmd="botbgstopdm" data-daemon="${_botEsc(d.id)}" data-label="${_botEsc(d.label)}" data-pid="${d.pid}" data-health="${bad ? 'bad' : (d.healthUrl ? 'ok' : '')}" title="停止常驻服务">停服务</button>
      </div>`;
    }).join('');
    popHtml = `<div class="bot-bg-tray-pop" role="dialog" aria-label="Background Tasks">
      <div class="bot-bg-tray-pop-head">Background Tasks</div>
      <div class="bot-bg-tray-list">${taskRows}${dmRows}</div>
    </div>`;
  }
  return `<div class="bot-bg-tray${open ? ' is-open' : ''}" data-bot-key="bot-bg-tray">
    ${popHtml}
    <button type="button" class="bot-bg-tray-trigger" data-cmd="bottogglebgtray" aria-expanded="${open ? 'true' : 'false'}">
      <span class="bot-daemon-dot is-running" aria-hidden="true"></span>
      <span>${_botEsc(summaryLbl)}</span>
      <span class="bot-bg-tray-caret${open ? ' is-open' : ''}" aria-hidden="true">${_botChevronSvg('bot-chev-ico is-xs')}</span>
    </button>
  </div>`;
}

function _botDaemonSummary(m, taskId = '') {
  const fp = String(m?.source_fingerprint || '');
  const directTid = taskId || m?.task_id || (fp.startsWith('task:') || fp.startsWith('cand:') ? fp.slice(5).trim() : '');
  const tasks = typeof data !== 'undefined' && Array.isArray(data?.tasks) ? data.tasks : [];
  const liveTask = directTid ? tasks.find(t => t && t.id === directTid && (!m?.line || t.line === m.line)) : null;
  const srcList = [];
  if (Array.isArray(m?.daemons)) srcList.push(...m.daemons);
  if (Array.isArray(liveTask?.daemons)) srcList.push(...liveTask.daemons);
  const byId = new Map();
  for (const dm of srcList) {
    if (!dm || !dm.id) continue;
    byId.set(dm.id, dm);
  }
  const list = Array.from(byId.values());
  if (list.length) {
    const runningItems = list.filter(d => d.status === 'running');
    const unhealthyItems = runningItems.filter(d => d.health_ok === false && Number(d.health_fail_count || 0) >= 1);
    const abnormalItems = list.filter(d => d.status === 'exited' && Boolean(d.is_abnormal));
    return {
      running: runningItems.length,
      unhealthy: unhealthyItems.length,
      abnormal: abnormalItems.length,
      visible: [...runningItems, ...abnormalItems],
      list,
    };
  }
  const runCnt = Number(liveTask?.running_daemons_count ?? m?.running_daemons_count ?? 0);
  const abnCnt = Number(liveTask?.abnormal_daemons_count ?? m?.abnormal_daemons_count ?? 0);
  const unhCnt = Number(liveTask?.unhealthy_daemons_count ?? m?.unhealthy_daemons_count ?? 0);
  return { running: runCnt, unhealthy: unhCnt, abnormal: abnCnt, visible: [], list: [] };
}

function _renderBotDaemonStripHtml(taskId, mat, taskLive, live) {
  const byId = new Map();
  for (const src of [mat?.daemons, taskLive?.daemons, live?.daemons]) {
    if (!Array.isArray(src)) continue;
    for (const dm of src) {
      if (dm && dm.id) byId.set(dm.id, dm);
    }
  }
  const items = Array.from(byId.values()).filter(d => d.status === 'running' || (d.status === 'exited' && d.is_abnormal));
  if (!items.length) return '';
  const runningCnt = items.filter(d => d.status === 'running').length;
  const unhealthyCnt = items.filter(d => d.status === 'running' && d.health_ok === false && Number(d.health_fail_count || 0) >= 1).length;
  const abnormalCnt = items.filter(d => d.status === 'exited' && d.is_abnormal).length;
  const headParts = [];
  if (runningCnt > 0) headParts.push(`${runningCnt} 个常驻运行中`);
  if (unhealthyCnt > 0) headParts.push(`${unhealthyCnt} 个健康异常`);
  if (abnormalCnt > 0) headParts.push(`${abnormalCnt} 个异常退出`);
  const headDotCls = (unhealthyCnt > 0 || abnormalCnt > 0) ? (abnormalCnt > 0 ? 'is-abnormal' : 'is-unhealthy') : 'is-running';
  const rowsHtml = items.map(dm => {
    const isRun = dm.status === 'running';
    const isBadHealth = isRun && dm.health_ok === false && Number(dm.health_fail_count || 0) >= 1;
    const dotCls = isRun ? (isBadHealth ? 'is-unhealthy' : 'is-running') : 'is-abnormal';
    const meta = isRun
      ? [
          dm.pid ? `PID ${Number(dm.pid)}` : '',
          dm.rss_mb ? `${dm.rss_mb} MB` : '',
          isBadHealth ? '健康异常' : (dm.health_ok === true ? '健康' : ''),
          Number(dm.restart_count || 0) > 0 ? `已重启 ${Number(dm.restart_count)} 次` : '',
        ].filter(Boolean).join(' · ')
      : `异常退出${dm.exit_reason ? ` · ${dm.exit_reason}` : ''}`;
    const restartBtn = `<button type="button" class="bot-act-btn is-ghost is-compact" data-cmd="botdaemonrestart" data-daemon="${_botEsc(dm.id)}" data-task="${_botEsc(taskId)}" data-label="${_botEsc(dm.label || dm.id)}">重启</button>`;
    const stopBtn = isRun
      ? `<button type="button" class="bot-act-btn is-ghost is-compact" data-cmd="botdaemonstop" data-daemon="${_botEsc(dm.id)}" data-task="${_botEsc(taskId)}" data-label="${_botEsc(dm.label || dm.id)}">停服务</button>`
      : '';
    return `<div class="bot-daemon-row" data-bot-key="dm:${_botEsc(dm.id)}">
      <span class="bot-daemon-dot ${dotCls}" aria-hidden="true"></span>
      <span class="bot-daemon-name" title="${_botEsc(dm.label || dm.id)}">${_botEsc(dm.label || dm.id)}</span>
      ${meta ? `<span class="bot-daemon-meta${(isBadHealth || !isRun) ? ' is-warn' : ''}">${_botEsc(meta)}</span>` : ''}
      <span class="bot-daemon-acts">
        <button type="button" class="bot-act-btn is-ghost is-compact" data-cmd="botdaemonlogs" data-daemon="${_botEsc(dm.id)}" data-task="${_botEsc(taskId)}" data-label="${_botEsc(dm.label || dm.id)}">查看日志</button>
        ${restartBtn}
        ${stopBtn}
      </span>
    </div>`;
  }).join('');
  const showHead = items.length > 1 || unhealthyCnt > 0 || abnormalCnt > 0;
  return `<div class="bot-daemon-strip" data-bot-key="dm-strip:${_botEsc(taskId)}">
    ${showHead ? `<div class="bot-daemon-strip-head"><span class="bot-daemon-dot ${headDotCls}" aria-hidden="true"></span><span>${_botEsc(headParts.join(' · '))}</span></div>` : `<div class="bot-daemon-strip-head is-subtle"><span>${_botEsc(headParts.join(' · '))}</span></div>`}
    <div class="bot-daemon-list">${rowsHtml}</div>
  </div>`;
}

let _botDaemonLogTimer = null;
function _stopBotDaemonLogTimer() {
  if (_botDaemonLogTimer) {
    clearInterval(_botDaemonLogTimer);
    _botDaemonLogTimer = null;
  }
}

async function _openBotDaemonLogsModal(daemonId, label, taskId) {
  if (!daemonId || typeof show !== 'function' || typeof api !== 'function') return;
  _stopBotDaemonLogTimer();
  const modalEl = document.getElementById('modal');
  show(
    `常驻日志 · ${label || daemonId}`,
    `<div class="bot-daemon-log-modal" data-daemon-id="${_botEsc(daemonId)}">
      <div class="bot-daemon-log-bar">
        <span class="bot-daemon-log-status" id="dmLogStatus">加载中…</span>
        <div class="bot-daemon-log-btns">
          <button type="button" class="btn-ghost" id="dmLogRefreshBtn">刷新</button>
          <button type="button" class="btn-ghost" id="dmLogStopBtn" hidden>停止进程</button>
        </div>
      </div>
      <pre class="bot-daemon-log-pre" id="dmLogPre">正在读取尾行日志…</pre>
    </div>`,
    { compact: false }
  );
  if (modalEl) modalEl.dataset.daemonLogId = daemonId;
  const loadLogs = async () => {
    const pre = document.getElementById('dmLogPre');
    const st = document.getElementById('dmLogStatus');
    const stopBtn = document.getElementById('dmLogStopBtn');
    if (!pre || !modalEl?.open || modalEl.dataset.daemonLogId !== daemonId) {
      _stopBotDaemonLogTimer();
      return;
    }
    try {
      const res = await api(`/api/daemons/${encodeURIComponent(daemonId)}/logs?lines=200`);
      const nearBottom = (pre.scrollHeight - pre.scrollTop - pre.clientHeight) < 40;
      const content = String(res?.content || '');
      pre.textContent = content || '（暂无日志输出）';
      if (nearBottom) pre.scrollTop = pre.scrollHeight;
      const stateTxt = res?.status === 'running' ? '运行中 · 每 2s 自动刷新' : (res?.status === 'stopped' ? '已停止' : `已退出${res?.exit_reason ? ` (${res.exit_reason})` : ''}`);
      if (st) st.textContent = stateTxt + (res?.truncated ? ' · 仅显示尾行' : '');
      if (stopBtn) stopBtn.hidden = res?.status !== 'running';
      if (res?.status !== 'running') _stopBotDaemonLogTimer();
    } catch (err) {
      if (st) st.textContent = err?.message || '读取日志失败';
    }
  };
  document.getElementById('dmLogRefreshBtn')?.addEventListener('click', loadLogs);
  document.getElementById('dmLogStopBtn')?.addEventListener('click', async () => {
    const stopBtn = document.getElementById('dmLogStopBtn');
    if (stopBtn) stopBtn.disabled = true;
    try {
      await api(`/api/daemons/${encodeURIComponent(daemonId)}/stop`, { reason: 'stopped_by_user' });
      if (typeof toast === 'function') toast(`已停止常驻进程「${label || daemonId}」`);
      await loadLogs();
      await loadBotWorkspace(true, { keepSelection: true });
      if (botState.selectedMatterId) await loadBotMatterDetail(botState.selectedMatterId, botState.selectedNodeId, true);
      if (typeof refresh === 'function') await refresh(true);
    } catch (err) {
      if (stopBtn) stopBtn.disabled = false;
      if (typeof toast === 'function') toast(err?.message || '停止失败');
    }
  });
  modalEl?.addEventListener('close', () => {
    if (modalEl.dataset.daemonLogId === daemonId) delete modalEl.dataset.daemonLogId;
    _stopBotDaemonLogTimer();
  }, { once: true });
  await loadLogs();
  _botDaemonLogTimer = setInterval(loadLogs, 2000);
}

function _renderBotEmbeddedCoreShellHtml({
  taskId,
  matter = null,
  taskLive = null,
  isCandidate = false,
}) {
  const isNarrow = _botIsNarrow();
  const backBtnHtml = _renderBotBackToChatBtnHtml();
  const mobileBtn = `<button type="button" class="bot-mob-rail-btn mobile-only" data-cmd="botmobrail" aria-label="展开任务列表">${_botListIcoSvg()}<span>${botUiText('任务')}</span></button>`;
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
    return _renderBotCandidateDraftViewHtml(cand, { matter, isNarrow, backBtnHtml, mobileBtn, skin });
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
    const crumbHtml = `${backBtnHtml}<span class="bot-crumb-sep" aria-hidden="true"></span><h2 class="bot-v4-top-title">${_botEsc(matter?.title || botUiText('任务详情'))}</h2>`;
    _applyBotDesktopTitlebar({ title: matter?.title || botUiText('任务详情'), customCrumbHtml: crumbHtml });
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
  const statusLbl = isDone && live.background_activity ? '主回合已交付' : (isWaiting && live.reason === 'agent_question')
    ? botUiText('等你回答')
    : (isWaiting && live.reason === 'plan_confirm')
      ? botUiText('方案待确认')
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
    ? `<button type="button" class="bot-btn-primary" data-cmd="botmatteract" data-matter="${_botEsc(mat.id)}" data-action="retry_task" data-rev="${mat.revision}" data-task="${_botEsc(taskId)}">${botUiText('重试执行')}</button>`
    : '';
  const topActionsHtml = `${retryBtnHtml}${upgradeBtnHtml}`;

  const verifyBadgeHtml = _renderBotDetailVerifyBadgeHtml(mat, taskId);
  const rawLiveTitle = String(live.current_title || live.title || mat?.title || taskId);
  const titleSource = live.goal || live.display_title ? live : (mat || live);
  const titleText = _botMatterDisplayTitle(titleSource, rawLiveTitle) || rawLiveTitle;
  const crumbHtml = isNarrow
    ? `${backBtnHtml}<span class="bot-v4-top-node${isBlk ? ' is-danger' : ''}" title="${_botEsc(titleText)}">${glyph}<span>${_botEsc(titleText)}</span></span>${verifyBadgeHtml}`
    : `${backBtnHtml}<span class="bot-crumb-sep" aria-hidden="true"></span><span class="bot-v4-top-node${isBlk ? ' is-danger' : ''}" title="${_botEsc(titleText)}">${glyph}<span>${_botEsc(titleText)}</span></span>${verifyBadgeHtml}`;
  _applyBotDesktopTitlebar({ title: titleText, customCrumbHtml: crumbHtml, actions: topActionsHtml });

  const diff = tl.diff_summary || { files: 0, additions: 0, deletions: 0 };
  const diffHtml = diff.files > 0
    ? `<span class="bot-diff-inline"><span class="bot-diff-sep" aria-hidden="true">·</span><span class="bot-diff-files">已改 ${diff.files} ${botUiText('文件')}</span><span class="bot-diff-nums"><span class="bot-diff-add">+${diff.additions}</span><span class="bot-diff-del">-${diff.deletions}</span></span></span>`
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
  const daemonStripHtml = _renderBotDaemonStripHtml(taskId, mat, tl, liveForRender);
  if (mat && (isDone || isBlk)) {
    const rawSingleActs = Array.isArray(mat.actions) ? mat.actions.filter(a => a && a.id !== 'open_task') : [];
    tailActionsHtml = daemonStripHtml + _renderBotMatterActionBarHtml(mat, rawSingleActs, { taskId, extraClass: 'bot-single-acts' });
  } else if (daemonStripHtml) {
    tailActionsHtml = daemonStripHtml;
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

  const goalLinkBarHtml = typeof renderTaskGoalLinkBarHtml === 'function'
    ? renderTaskGoalLinkBarHtml(liveForRender)
    : '';

  return `<div class="bot-v4-main is-embedded-core skin-${_botEsc(skin)}">
    ${mobileTopbarHtml}
    ${goalLinkBarHtml}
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
  const mobileBtn = `<button type="button" class="bot-mob-rail-btn mobile-only" data-cmd="botmobrail" aria-label="展开任务列表">${_botListIcoSvg()}<span>${botUiText('任务')}</span></button>`;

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

  const elapsedLabel = focusNode.elapsed_text || '';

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
  const verifyBadgeHtml = _renderBotDetailVerifyBadgeHtml(mat, linkedTid);
  const dagProjMeta = [mat.line_name && mat.line_name !== '全局' ? mat.line_name : '', mat.line_short_path || ''].filter(Boolean).join(' · ');
  const topCtrlOp = isBlk ? 'retry' : (isPaused ? 'resume' : (focusNode.status === 'running' ? 'pause' : 'retry'));
  const topCtrlLabel = isBlk
    ? botUiText('重试')
    : (isPaused ? botUiText('恢复') : (focusNode.status === 'running' ? (isPano ? '暂停本节点' : botUiText('暂停')) : '重跑'));
  const showTopNodeCtrl = isPano || !canEmbedNodeCore || composerTargetsMatter;
  const topActionsHtml = showTopNodeCtrl
    ? `<button type="button" class="bot-btn-ghost" data-cmd="botnodecontrol" data-matter="${_botEsc(mat.id)}" data-node="${_botEsc(focusNode.id)}" data-op="${topCtrlOp}">${topCtrlLabel}</button>`
    : '';
  const matTitle = _botMatterDisplayTitle(mat);
  const crumbHtml = `${backBtnHtml}<span class="bot-crumb-sep" aria-hidden="true"></span><span class="bot-v4-top-crumb" title="${_botEsc(matTitle)}">${_botEsc(matTitle)}</span><span class="bot-crumb-slash" aria-hidden="true">/</span><span class="bot-v4-top-node${isBlk ? ' is-danger' : ''}" title="${_botEsc(focusNode.slug || focusNode.title)}">${glyph}<span>${_botEsc(focusNode.slug || focusNode.title)}</span></span>${verifyBadgeHtml}`;
  _applyBotDesktopTitlebar({ title: `${matTitle} / ${focusNode.slug || focusNode.title}`, customCrumbHtml: crumbHtml, actions: topActionsHtml });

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
    const upText = upNodes.length ? `承接 ${upNodes.map(u => u.slug || u.title).join(' + ')}` : `阶段：${focusNode.stage_label || botUiText('执行中')}`;
    const diffHtml = diff.files > 0
      ? `<span class="bot-diff-inline"><span class="bot-diff-sep" aria-hidden="true">·</span><span class="bot-diff-files">已改 ${diff.files} ${botUiText('文件')}</span><span class="bot-diff-nums"><span class="bot-diff-add">+${diff.additions}</span><span class="bot-diff-del">-${diff.deletions}</span></span></span>`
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

    const activity = focusNode.status === 'done' && _botBackgroundTask(mat, linkedTid)?.background_activity;
    const nodeStatusLabel = activity ? '本节点已交付' : _botStatusLabel(focusNode.status);
    const health = (liveSnap.health && typeof liveSnap.health === 'object')
      ? liveSnap.health
      : {
        code: isBlk ? 'blocked' : (focusNode.status === 'done' ? 'done' : (focusNode.status === 'waiting' ? 'waiting' : (isPaused ? 'paused' : 'normal'))),
        label: isBlk ? '进度受阻' : (focusNode.status === 'done' ? '已正常完成' : (focusNode.status === 'waiting' ? '等待上游' : (isPaused ? botUiText('已暂停') : '进度正常'))),
        detail: [focusNode.runner || '', elapsedLabel || focusNode.progress_text || ''].filter(Boolean).join(' · '),
      };
    const healthCode = activity ? 'normal' : String(health.code || 'normal');
    const healthLabel = activity ? backgroundLabel(activity) : String(health.label || '进度正常');
    const healthDetail = activity ? backgroundSummary(activity) : String(health.detail || '').trim();

    const imeta = (liveSnap.integration_meta && typeof liveSnap.integration_meta === 'object') ? liveSnap.integration_meta : null;
    const collabBannerHtml = imeta
      ? `<div class="bot-node-collab-banner is-${_botEsc(String(imeta.mode || 'collab').replace(/[^a-z0-9_-]/gi, ''))}">
          <span class="bot-node-collab-pill">${_botEsc(imeta.full_label || imeta.label || '协同任务')}</span>
          ${imeta.reason ? `<span class="bot-node-collab-reason">${_botEsc(imeta.reason)}</span>` : ''}
        </div>`
      : '';

    const showHealthPill = !(activity && verifyBadgeHtml);
    const statusBarHtml = `<div class="bot-node-status-bar is-${_botEsc(healthCode)}">
      <div class="bot-node-status-left">
        <span class="bot-node-status-pill is-${_botEsc(focusNode.status || 'running')}">${glyph}<span>${_botEsc(nodeStatusLabel)}</span></span>
        ${showHealthPill ? `<span class="bot-node-health-pill is-${_botEsc(healthCode)}"><span class="bot-health-dot" aria-hidden="true"></span><span>${_botEsc(healthLabel)}</span></span>` : ''}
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
    const nodeDaemonStripHtml = linkedTid ? _renderBotDaemonStripHtml(linkedTid, mat, null, linkedTaskLive) : '';
    const dagActsHtml = nodeDaemonStripHtml + ((isArchivedMat || dagSourceActs.length)
      ? _renderBotMatterActionBarHtml(mat, dagSourceActs, { taskId: linkedTid, extraClass: 'bot-single-acts' })
      : '');

    const unblockBarHtml = isBlk
      ? `<div class="bot-unblock-bar">
          <div class="bot-unblock-copy">
            <div class="bot-unblock-title">${_botEsc(focusNode.error_summary || '节点受阻，需要放行或补充权限')}</div>
            <div class="bot-unblock-sub">解阻后本节点将自动续跑并唤醒下游等待中的节点。</div>
          </div>
          <div class="bot-unblock-acts">
            <button type="button" class="bot-btn-primary" data-cmd="botnodecontrol" data-matter="${_botEsc(mat.id)}" data-node="${_botEsc(focusNode.id)}" data-op="unblock">1 键解阻放行</button>
            <button type="button" class="bot-btn-ghost" data-cmd="botnodecontrol" data-matter="${_botEsc(mat.id)}" data-node="${_botEsc(focusNode.id)}" data-op="retry">${botUiText('重试')}</button>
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
          <button type="button" class="bot-chip-x" data-cmd="botdagswitchglobal" aria-label="切换为整条任务全局调度" title="点 × 切换为整条任务全局调度（Bot）">×</button>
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
            : (focusNode.status === 'done' ? botUiText('已完成') : _botStatusLabel(focusNode.status)));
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

  const trackGoalTaskId = linkedTid || String(mat.source_fingerprint || '').replace(/^(?:task|cand):/, '');
  const trackGoalLinkBarHtml = typeof renderTaskGoalLinkBarHtml === 'function'
    ? renderTaskGoalLinkBarHtml({ id: trackGoalTaskId })
    : '';

  return `<div class="bot-v4-main${isPano ? ' is-panoramic-mode' : ''}${canEmbedNodeCore ? ` is-embedded-core skin-${_botEsc(skin)}` : ''}">
    ${mobileTopbarHtml}
    ${trackGoalLinkBarHtml}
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
  if (!lineId) return botUiText('全部工作线');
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

function _botNameById(botId) {
  const bid = String(botId || '').trim();
  if (!bid) return '全组通用';
  const members = _getBotGroupMembers();
  const hit = members.find(m => m && m.id === bid);
  if (hit) return String(hit.name || bid);
  return bid === 'master' ? '主 Bot' : bid;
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
  const bEl = document.getElementById('botHabitBotScopePicker');
  if (tEl) form.title = tEl.value;
  if (iEl) form.instruction_text = iEl.value;
  if (kEl) form.keywords = kEl.value;
  if (rEl) form.reason = rEl.value;
  if (pEl) form.prevent_recurrence = Boolean(pEl.checked);
  if (lEl) form.line = String(lEl.value || '');
  if (bEl) form.bot_id = String(bEl.value || '');
}

function _renderHabitEditorCardHtml(form, opts = {}) {
  const isEdit = Boolean(opts.isEdit);
  const hid = String(opts.habitId || '');
  const kind = form.kind || 'tone';
  const act = form.action || 'mute';
  const isSec = Boolean(form.isSecretaryLearned);
  const curBotId = String(form.bot_id ?? '');
  const members = _getBotGroupMembers();
  const botScopeOpts = [
    ...members.map(m => ({
      value: m.id,
      label: `仅 ${m.name} 专属`,
      shortLabel: `仅 ${m.name}`,
      selected: curBotId === m.id,
    })),
    {
      value: '',
      label: '全部 Bot 通用',
      shortLabel: '全部 Bot 通用',
      selected: !curBotId,
    },
  ];
  const botScopePickerHtml = typeof richPicker === 'function'
    ? richPicker({
      id: 'botHabitBotScopePicker',
      name: 'bot_habit_bot_id',
      title: '适用 Bot',
      ariaLabel: '选择习惯适用 Bot',
      layout: 'compact',
      extraClass: 'bot-habit-line-picker',
      btnClass: 'bot-mini-btn',
      options: botScopeOpts,
    })
    : '';
  const lines = Array.isArray(botState.workspace?.lines) ? botState.workspace.lines : [];
  const lineOpts = [
    { value: '', label: botUiText('全部工作线'), shortLabel: botUiText('全部工作线'), icon: 'layers', selected: !form.line },
    ...lines.map(l => ({
      value: l.id,
      label: l.name,
      shortLabel: l.name,
      icon: _botWorklineIconKey(l),
      selected: form.line === l.id,
    })),
  ];
  const linePickerHtml = typeof richPicker === 'function'
    ? richPicker({
      id: 'botHabitLinePicker',
      name: 'bot_habit_line',
      title: '生效项目线',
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

  const saveLabel = isEdit ? (isSec ? '保存修正并沉淀' : botUiText('保存修改')) : botUiText('保存');
  const saveCmd = isEdit ? 'bothabitsave' : 'bothabitnewsave';

  return `<div class="bot-habit-editor" data-habit-editor="${isEdit ? _botEsc(hid) : 'new'}">
    <div class="bot-habit-editor-top">
      <div class="bot-seg-group" role="group" aria-label="习惯与规则类型">
        <button type="button" class="bot-seg-btn${kind === 'tone' ? ' is-active' : ''}" data-cmd="bothabitformkind" data-key="tone">表达习惯</button>
        <button type="button" class="bot-seg-btn${kind === 'filter' ? ' is-active' : ''}" data-cmd="bothabitformkind" data-key="filter">消息过滤</button>
        <button type="button" class="bot-seg-btn${kind === 'routing' ? ' is-active' : ''}" data-cmd="bothabitformkind" data-key="routing">项目路由</button>
      </div>
      <div class="bot-habit-editor-scope">
        <span class="bot-habit-scope-lbl">范围</span>
        ${botScopePickerHtml}
        ${linePickerHtml}
      </div>
    </div>
    <div class="bot-habit-field">
      <label class="bot-habit-label" for="botHabitTitleInput">习惯 / 规则标题</label>
      <input id="botHabitTitleInput" class="bot-habit-input" type="text" value="${_botEsc(form.title || '')}" placeholder="${kind === 'filter' ? '留空将按关键词与动作自动生成，如：含「周报」→ 自动静默' : (kind === 'tone' ? '例如：汇报结论先行、去客套' : '例如：客户退款反馈统一归入客服项目')}">
    </div>
    ${filterFieldsHtml}
    <div class="bot-habit-field">
      <label class="bot-habit-label" for="botHabitInstructionInput">补充细节指令（可选）</label>
      <textarea id="botHabitInstructionInput" class="bot-habit-textarea" rows="2" placeholder="补充适用边界或例外条件，例如：仅针对内部日常同步，外部客户仍保持礼貌开场">${_botEsc(form.instruction_text || '')}</textarea>
    </div>
    ${reasonBlockHtml}
    <div class="bot-habit-editor-foot">
      <button type="button" class="bot-mini-btn" data-cmd="bothabitcancel">${botUiText('取消')}</button>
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
  const qd = _botRulesQuickInput().draft;
  if (!qd || !qd.draft) return '';
  const d = qd.draft;
  const kindLbl = d.kind === 'filter' ? '消息过滤' : (d.kind === 'tone' ? '表达习惯' : '项目路由');
  const isCorrect = qd.mode === 'correct' && qd.matched_existing;
  const kws = Array.isArray(d.match?.keywords) ? d.match.keywords : [];
  const scopeBotLbl = d.bot_id ? `${_botNameById(d.bot_id)} 专属` : '全部 Bot 通用';
  const metaBits = [scopeBotLbl, _botLineLabel(d.line)];
  if (d.kind === 'filter' && kws.length) {
    metaBits.push(`关键词：${kws.join(' / ')}`);
    metaBits.push(_botHabitActionLabel(d.match?.action));
  } else if (d.instruction_text && d.instruction_text !== d.title) {
    metaBits.push(d.instruction_text.slice(0, 48));
  }
  const matchDiffHtml = isCorrect
    ? `<div class="bot-quick-match">将修正原习惯「${_botEsc(qd.matched_existing.title)}」并沉淀防复发经验</div>`
    : '';
  return `<div class="bot-quick-confirm-bar" role="region" aria-label="快捷录入习惯确认">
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
      <button type="button" class="bot-mini-btn is-solid" data-cmd="botquickconfirm"${qd.saving ? ' disabled' : ''}>${isCorrect ? '确认修正' : '确认保存'}</button>
      ${isCorrect ? '<button type="button" class="bot-mini-btn" data-cmd="botquicktogglecreate">改作新建</button>' : ''}
      <button type="button" class="bot-mini-btn" data-cmd="botquickrefine">改细节</button>
      <button type="button" class="bot-mini-btn" data-cmd="botquickcancel">${botUiText('取消')}</button>
    </div>
  </div>`;
}

function _renderHabitListItemsHtml(items, { emptyText = '' } = {}) {
  if (!items.length) {
    return emptyText ? `<div class="bot-rule-empty">${emptyText}</div>` : '';
  }
  return items.map(h => {
    const kindLbl = h.kind === 'filter' ? '过滤' : (h.kind === 'tone' ? '风格' : '路由');
    const originLbl = _BOT_ORIGIN_LABELS[h.origin] || '规则';
    const scopeLbl = h.bot_id ? `${_botNameById(h.bot_id)} 专属` : '全组通用';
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
    if (!h.enabled) subParts.push(botUiText('已暂停'));
    const rowDetail = [h.title, scopeLbl, originLbl, ...subParts].join(' · ');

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
            <button type="button" class="bot-mini-btn" data-cmd="bothabitrevokecancel">${botUiText('取消')}</button>
          </div>
        </div>`
      : '';

    const revDrawerHtml = revOpen ? _renderHabitRevisionsDrawerHtml(h) : '';

    return `<div class="bot-habit-item${h.enabled ? '' : ' is-disabled'}">
      <div class="bot-habit-row">
        ${h.bot_id && h.kind !== 'tone' ? `<span class="bot-habit-tag">${kindLbl}</span>` : ''}
        <div class="bot-habit-title bot-rules-ellip" title="${_botEsc(rowDetail)}">${_botEsc(h.title)}</div>
        ${h.line ? `<span class="bot-rules-project" title="${_botEsc(_botLineLabel(h.line))}">${_botEsc(_botLineLabel(h.line))}</span>` : ''}
        <span class="bot-rules-meta">${h.enabled ? '' : botUiText('已暂停')}</span>
        <div class="bot-habit-acts bot-rules-row-actions">
          ${revBtnHtml}
          <button type="button" class="bot-mini-btn" data-cmd="bothabittoggle" data-id="${_botEsc(h.id)}">${h.enabled ? botUiText('暂停') : botUiText('启用')}</button>
          <button type="button" class="bot-mini-btn" data-cmd="bothabitedit" data-id="${_botEsc(h.id)}">${isSecretary ? '修正' : botUiText('编辑')}</button>
          <button type="button" class="bot-mini-btn" data-cmd="bothabitrevokestart" data-id="${_botEsc(h.id)}">撤销</button>
        </div>
      </div>
      ${revokeBarHtml}
      ${revDrawerHtml}
    </div>`;
  }).join('');
}

function _renderRulesCard(title, count, body = '', actions = '') {
  return `<section class="bot-rules-sec">
    <div class="bot-rules-sec-head">
      <h3>${title}</h3>
      ${count == null ? '' : `<span class="bot-sec-cnt">${count}</span>`}
      ${actions ? `<div class="bot-rules-head-actions">${actions}</div>` : ''}
    </div>
    ${body}
  </section>`;
}

// Settings shortcuts and in-page tabs must clear the same scope-specific editors.
function _setBotRulesTab(key) {
  const nextTab = key === 'global' ? 'global' : 'bot';
  if (botState.rightMode === 'rules' && botState.rulesTab === nextTab) return false;
  botState.rulesTab = nextTab;
  botState.newHabitOpen = false;
  botState.newHabitForm = null;
  botState.editingHabitId = '';
  botState.editingHabitForm = null;
  botState.revokingHabitId = '';
  botState.routingCorrectionForm = null;
  botState.rulesQuickInput = null;
  return true;
}

function _botRulesQuickInput() {
  const scope = botState.rulesTab === 'global' ? 'global' : _getActiveBotMember()?.id || 'master';
  if (botState.rulesQuickInput?.scope !== scope) {
    botState.rulesQuickInput = { scope, value: '', pending: false, draft: null };
  }
  return botState.rulesQuickInput;
}

function _renderRoutingCorrectionHtml(rc, lines) {
  const form = botState.routingCorrectionForm?.id === rc.id ? botState.routingCorrectionForm : null;
  const terms = rc.terms || [];
  const id = _botEsc(rc.id);
  const target = _botEsc(rc.to_name || rc.to_line);
  const source = rc.from_name && rc.from_line !== rc.to_line ? ` · 原项目 ${rc.from_name}` : '';
  const time = _botFmtRelTs(rc.at);
  const row = `<div class="bot-habit-row bot-routing-row" data-bot-key="route-${id}">
    <div class="bot-routing-terms" title="${_botEsc(terms.join(' / '))}">
      ${terms.map(term => `<span>${_botEsc(term)}</span>`).join('')}
    </div>
    <span class="bot-routing-arrow" aria-hidden="true">→</span>
    <span class="bot-rules-project" title="${target}">${target}</span>
    <span class="bot-rules-meta" title="${_botEsc(`切换项目时学习${source} · ${time}`)}">${_botEsc(time)}</span>
    <div class="bot-habit-acts bot-rules-row-actions">
      <button type="button" class="bot-mini-btn" data-cmd="botroutecorredit" data-id="${id}" aria-label="编辑项目纠偏">${botUiText('编辑')}</button>
      <button type="button" class="bot-mini-btn" data-cmd="botroutecorrdel" data-id="${id}" aria-label="移除项目纠偏" title="移除项目纠偏">×</button>
    </div>
  </div>`;
  if (!form) return row;
  const picker = richPicker({
    id: 'botRouteCorrTarget', title: '目标项目', ariaLabel: '选择目标项目', layout: 'compact',
    extraClass: 'bot-rules-picker', btnClass: 'bot-mini-btn',
    options: lines.map(line => ({ value: line.id, label: line.name, selected: line.id === form.toLine })),
  });
  return `${row}<div class="bot-routing-editor" data-bot-key="route-editor-${id}">
    <fieldset>
      <legend>保留关键词</legend>
      <div class="bot-routing-term-options">
        ${form.originalTerms.map(term => `<label><input type="checkbox" data-route-term value="${_botEsc(term)}"${form.terms.includes(term) ? ' checked' : ''}><span>${_botEsc(term)}</span></label>`).join('')}
      </div>
    </fieldset>
    <div class="bot-routing-editor-footer">
      <div class="bot-routing-target"><span>目标项目</span>${picker}</div>
      <button type="button" class="bot-mini-btn" data-cmd="botroutecorrcancel">${botUiText('取消')}</button>
      <button type="button" class="bot-mini-btn is-solid" data-cmd="botroutecorrsave"${form.pending || !form.terms.length ? ' disabled' : ''}>${botUiText('保存')}</button>
    </div>
  </div>`;
}

function _renderRulesRightHtml() {
  const ws = botState.workspace || {};
  const cfg = ws.config || {};
  const activeBot = _getActiveBotMember();
  const activeBotId = String(activeBot?.id || 'master').trim() || 'master';
  const activeBotName = String(activeBot?.name || 'Veeco Bot').trim();
  const members = _getBotGroupMembers();
  const curTab = botState.rulesTab === 'global' ? 'global' : 'bot';

  const proposals = Array.isArray(ws.proposals) ? ws.proposals : [];
  const allHabits = Array.isArray(ws.habits) ? ws.habits : [];
  const allLessons = Array.isArray(ws.habit_lessons) ? ws.habit_lessons : [];
  const routingCorrs = Array.isArray(ws.routing_corrections) ? ws.routing_corrections : [];
  const taskTips = Array.isArray(ws.task_tips) ? ws.task_tips : [];
  const lines = Array.isArray(ws.lines) ? ws.lines : [];

  const pendingProps = proposals.filter(p => p.status === 'pending');
  const activeProps = proposals.filter(p => p.status === 'approved' || p.status === 'paused');

  // Per-Bot habits: habits explicitly bound to activeBot + inherited general tone habits
  const botHabits = allHabits
    .filter(h => {
      if (!h) return false;
      const hBid = String(h.bot_id || '').trim();
      if (hBid === activeBotId) return true;
      if (hBid && hBid !== activeBotId) return false;
      // Inherited global habit: show tone habits (matching activeBot.line when bound)
      if (activeBot?.line && h.line && h.line !== activeBot.line) return false;
      return h.kind === 'tone';
    })
    .sort((a, b) => {
      const aEx = String(a.bot_id || '') === activeBotId ? 0 : 1;
      const bEx = String(b.bot_id || '') === activeBotId ? 0 : 1;
      if (aEx !== bEx) return aEx - bEx;
      const aTone = a.kind === 'tone' ? 0 : 1;
      const bTone = b.kind === 'tone' ? 0 : 1;
      return aTone - bTone;
    });

  const botScopedLessons = allLessons.filter(ls => {
    const lBid = String(ls.bot_id || '').trim();
    if (lBid === activeBotId) return true;
    if (lBid) return false;
    const lKind = String(ls.after?.kind || ls.before?.kind || '').trim();
    return ls.target_kind !== 'proposal' && (!lKind || lKind === 'tone');
  });
  const globalScopedLessons = allLessons.filter(ls => {
    const lBid = String(ls.bot_id || '').trim();
    if (lBid) return false;
    const lKind = String(ls.after?.kind || ls.before?.kind || '').trim();
    return ls.target_kind === 'proposal' || lKind === 'filter' || lKind === 'routing';
  });
  const globalFilterHabits = allHabits.filter(h => h && h.kind === 'filter' && !h.bot_id);
  const globalRoutingHabits = allHabits.filter(h => h && h.kind === 'routing' && !h.bot_id);

  const renderLessonsSectionHtml = (lessonsList) => {
    const phases = {
      trial: '试用中', stable: '用户已验证', conflict: '冲突暂停',
      expired: '过期暂停', paused: '已停用', manual: '手动调整',
    };
    const phaseOf = ls => {
      const phase = ls.target_kind === 'intent' && ls.learning?.phase;
      return typeof phase === 'string' && Object.hasOwn(phases, phase) ? phase : '';
    };
    const feedbackHtml = (learning, scope) => {
      const count = key => Number.isSafeInteger(learning[key]) && learning[key] > 0 ? learning[key] : 0;
      const observed = count('observations'), applied = count('applied');
      const accepted = count('accepted'), rejected = count('rejected');
      const stats = [
        observed && `纠正 ${observed} 次`,
        applied ? `Bot 参考 ${applied} 次` : 'Bot 尚未参考',
        accepted && `明确采纳 ${accepted} 次`,
        rejected && `明确未采纳 ${rejected} 次`,
        !accepted && !rejected && '暂无用户反馈',
      ].filter(Boolean);
      return `<div class="bot-lesson-meta">${scope}${stats.map(stat => `<span>${stat}</span>`).join(' ')}</div>`;
    };
    const activeCnt = lessonsList.filter(l => l.lesson_enabled && !['conflict', 'expired', 'paused'].includes(phaseOf(l))).length;
    const activeLabel = lessonsList.some(phaseOf) ? botUiText('已启用') : '生效中';
    const expanded = lessonsList.length > 0 && botState.lessonsSectionOpen;
    const bodyHtml = expanded
      ? `<div class="bot-lessons-body">
          <div class="bot-lessons-list">${lessonsList.map(ls => {
              const phase = phaseOf(ls);
              // The rules view shows all projects, independently of the task rail's filter.
              const scope = ls.target_kind === 'intent'
                ? `<span class="bot-rules-project bot-lesson-scope">${_botEsc(ls.line ? _botLineLabel(ls.line) : '未指定项目')}</span>`
                : '';
              const scopeClass = scope ? ' has-scope' : '';
              const opLbl = phases[phase] || _BOT_REV_OP_LABELS[ls.op] || ls.op || '修正';
              const isEditLs = botState.editingLessonId === ls.id;
              const canRestore = ls.op === 'revoke' && ls.target_kind === 'habit' && Boolean(ls.before?.title || ls.before?.instruction_text);
              const preventBadge = (!phase && ls.prevent_pattern && ls.lesson_enabled)
                ? '<span class="bot-prevent-badge">防复发</span>'
                : '';
              const metaParts = [];
              if (ls.bot_id) metaParts.push(`${_botNameById(ls.bot_id)} 专属`);
              if (ls.line) metaParts.push(_botLineLabel(ls.line));
              if (ls.reason) metaParts.push(`原因：${ls.reason}`);
              const relTs = _botFmtRelTs(ls.created_at);
              if (relTs) metaParts.push(relTs);
              if (isEditLs) {
                return `<div class="bot-lesson-row is-editing${scopeClass}">
                  ${scope}
                  <input id="botLessonEditInput" class="bot-habit-input" type="text" value="${_botEsc(botState.editingLessonText)}" aria-label="编辑经验文本">
                  <div class="bot-habit-acts">
                    <button type="button" class="bot-mini-btn is-solid" data-cmd="botlessonsave" data-id="${_botEsc(ls.id)}">${botUiText('保存')}</button>
                    <button type="button" class="bot-mini-btn" data-cmd="botlessoncancel">${botUiText('取消')}</button>
                  </div>
                </div>`;
              }
              return `<div class="bot-lesson-row${ls.lesson_enabled ? '' : ' is-disabled'}${scopeClass}">
                <div class="bot-lesson-copy">
                  <div class="bot-lesson-head">
                    <span class="bot-rev-op"${phase ? ` data-phase="${phase}"` : ''}>${_botEsc(opLbl)}</span>
                    ${preventBadge}
                    <span class="bot-lesson-text" title="${_botEsc([ls.lesson_text || ls.before?.title, ...metaParts].filter(Boolean).join(' · '))}">${_botEsc(ls.lesson_text || ls.before?.title || '已记录防复发模式')}</span>
                  </div>
                  ${phase ? feedbackHtml(ls.learning, scope) : scope}
                </div>
                <div class="bot-habit-acts">
                  <button type="button" class="bot-mini-btn" data-cmd="botlessontoggle" data-id="${_botEsc(ls.id)}" data-enabled="${ls.lesson_enabled ? '1' : '0'}">${ls.lesson_enabled ? botUiText('停用') : botUiText('启用')}</button>
                  <button type="button" class="bot-mini-btn" data-cmd="botlessonedit" data-id="${_botEsc(ls.id)}">${botUiText('编辑')}</button>
                  ${canRestore ? `<button type="button" class="bot-mini-btn" data-cmd="botlessonrestore" data-id="${_botEsc(ls.id)}">恢复规则</button>` : ''}
                  <button type="button" class="bot-mini-btn is-danger" data-cmd="botlessondel" data-id="${_botEsc(ls.id)}">${botUiText('删除')}</button>
                </div>
              </div>`;
            }).join('')}</div>
        </div>`
      : '';
    if (!lessonsList.length) return _renderRulesCard('修正与经验', 0);
    return `<section class="bot-rules-sec bot-lessons-sec">
      <button type="button" class="bot-rules-sec-head bot-lessons-toggle" data-cmd="botlessonsfold" aria-expanded="${botState.lessonsSectionOpen ? 'true' : 'false'}" title="${botState.lessonsSectionOpen ? '收起修正与经验' : '展开修正与经验'}">
        <span class="bot-rules-sec-head-left">
          <span>修正与经验</span>
          <span class="bot-sec-cnt">${lessonsList.length}</span>
          ${activeCnt > 0 ? `<span class="bot-sec-sub-pill">${activeCnt} 条${activeLabel}</span>` : ''}
        </span>
        <span class="bot-lessons-caret${botState.lessonsSectionOpen ? ' is-open' : ''}" aria-hidden="true">${_botChevronDownSvg('bot-chev-ico is-sm')}</span>
      </button>
      ${bodyHtml}
    </section>`;
  };

  const mobileBtn = `<button type="button" class="bot-mob-rail-btn mobile-only" data-cmd="botmobrail" aria-label="展开任务列表">${_botListIcoSvg()}<span>${botUiText('任务')}</span></button>`;

  const policyPicker = (id, title, options) => typeof richPicker === 'function' ? richPicker({
    id, name: id, title, ariaLabel: title, layout: 'compact', extraClass: 'bot-rules-picker',
    btnClass: 'bot-btn-ghost', options,
  }) : '';
  const curApprovalMode = getBotApprovalMode();
  const isLineScopedCfg = typeof data !== 'undefined' && data?.access_scope === 'lines';
  const cuCapsCfg = typeof computerUseCaps === 'function' ? computerUseCaps() : { enabled: false };
  const startPicker = typeof richPicker === 'function' ? richPicker({
    id: 'botStartPolicyPicker', name: 'approval_mode', title: '审批模式', ariaLabel: '审批模式',
    layout: 'detailed', align: 'right',
    extraClass: `bot-rules-picker select-pill-mode mode-${_botEsc(curApprovalMode)}`,
    btnClass: `bot-btn-ghost mode-${_botEsc(curApprovalMode)}`,
    disabled: isLineScopedCfg,
    options: typeof officeModeOptions === 'function'
      ? officeModeOptions(cuCapsCfg.enabled, true, curApprovalMode)
      : [
        { value: 'turbo', label: '自动推进', selected: curApprovalMode === 'turbo' },
        { value: 'review', label: '每次审批', selected: curApprovalMode === 'review' },
        { value: 'sandbox', label: '仅只读', selected: curApprovalMode === 'sandbox' },
      ],
  }) : '';
  const speedPicker = policyPicker('botTextPolicyPicker', '对话与意图识别使用的模型', [
    {value:'light', label:botUiText('优先用同一 CLI 的轻量模型（默认）'), shortLabel:botUiText('轻量优先'), selected: cfg.fast_text !== false},
    {value:'same', label:botUiText('沿用所选模型的低推理档'), shortLabel:botUiText('同模型低档'), selected: cfg.fast_text === false},
  ]);
  const recentReply = [...(botState.thread?.messages || [])].reverse().find(
    m => m.role === 'assistant' && m.model && String(m.runtime || '').startsWith('cli-light:'));
  const recentModel = recentReply ? '上次识别 · ' + recentReply.model : '任务按输入框选择执行';
  const curCd = Number(cfg.cooldown_seconds || 120);
  const vp = (cfg.verify_policy && typeof cfg.verify_policy === 'object') ? cfg.verify_policy : {};
  const curVpMode = String(vp.mode || 'tier_a');
  const curVpHours = Number(vp.auto_archive_hours || 24);
  const curVpMaxItems = Number(vp.max_recent_items || 20);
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
        { value: 'tier_a', label: '档位 A · 高风险 / 留尾核验 / 显式要求（默认）', shortLabel: '按风险验收', selected: curVpMode === 'tier_a' },
        { value: 'tier_b', label: '档位 B · 仅留尾待核验与显式要求', shortLabel: '按需验收', selected: curVpMode === 'tier_b' },
        { value: 'all', label: '全量待验收 · 每项交付手动签收', shortLabel: '全量待验收', selected: curVpMode === 'all' },
      ],
    })
    : '';
  const vpWindowPickerHtml = (curVpMode !== 'all' && typeof richPicker === 'function')
    ? richPicker({
      id: 'botVerifyWindowPicker',
      name: 'bot_verify_window',
      title: '近期完成缓冲保留窗口',
      ariaLabel: '选择自动归档窗口',
      layout: 'compact',
      extraClass: 'bot-rules-picker',
      btnClass: 'bot-btn-ghost',
      options: [
        { value: '1', label: '1 小时后自动沉入已完成', shortLabel: '1h 自动归档', selected: curVpHours === 1 },
        { value: '2', label: '2 小时后自动沉入已完成', shortLabel: '2h 自动归档', selected: curVpHours === 2 },
        { value: '4', label: '4 小时后自动沉入已完成', shortLabel: '4h 自动归档', selected: curVpHours === 4 },
        { value: '24', label: `24 小时内最多保留 ${curVpMaxItems} 条（默认）`, shortLabel: '24h 自动归档', selected: curVpHours === 24 },
      ],
    })
    : '';
  const vpSummaryDesc = curVpMode === 'all'
    ? '每项交付需手动验收'
    : `近期完成最多保留 ${curVpMaxItems} 条`;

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

  const pausedBtnHtml = `<button type="button" class="${cfg.auto_paused ? 'bot-btn-primary' : 'bot-btn-ghost'}" data-cmd="botcoolglobalpause" data-key="${cfg.auto_paused ? 'resume' : 'pause'}">${cfg.auto_paused ? '恢复自动' : '暂停自动'}</button>`;

  const targetBotPickerHtml = (curTab === 'bot' && members.length > 1 && typeof richPicker === 'function')
    ? richPicker({
      id: 'botRulesTargetBotPicker',
      name: 'bot_rules_target_bot',
      title: '切换查看的 Bot',
      ariaLabel: '切换查看习惯的 Bot',
      layout: 'compact',
      extraClass: 'bot-rules-picker',
      btnClass: 'bot-mini-btn',
      options: members.map(m => ({
        value: m.id,
        label: m.is_master ? `${m.name}（主 Bot）` : `${m.name}${m.line_name ? ` · ${m.line_name}` : ''}`,
        shortLabel: m.name,
        selected: m.id === activeBotId,
      })),
    })
    : '';

  const tabsBarHtml = `<div class="bot-rules-tabs-bar" data-bot-key="rules-tabs">
    <div class="bot-rules-tabs" role="tablist" aria-label="Bot 习惯与全局规则视图切换">
      <button type="button" class="bot-rules-tab${curTab === 'bot' ? ' is-active' : ''}" role="tab" aria-selected="${curTab === 'bot'}" data-cmd="botrulestab" data-key="bot">
        ${_renderBotColorDot(activeBot?.color || (activeBot?.is_master ? 'berry' : 'mist'))}
        <span>${_botEsc(activeBotName)} 习惯</span>
        <span class="bot-rules-tab-cnt">${botHabits.length}</span>
      </button>
      <button type="button" class="bot-rules-tab${curTab === 'global' ? ' is-active' : ''}" role="tab" aria-selected="${curTab === 'global'}" data-cmd="botrulestab" data-key="global">
        <span>${botUiText('全局规则')}</span>
        ${pendingProps.length > 0
          ? `<span class="bot-rules-tab-badge">${pendingProps.length}</span>`
          : ''}
      </button>
    </div>
    ${targetBotPickerHtml ? `<div class="bot-rules-tabs-right">${targetBotPickerHtml}</div>` : ''}
  </div>`;

  const newEditorHtml = botState.newHabitOpen && botState.newHabitForm
    ? _renderHabitEditorCardHtml(botState.newHabitForm, { isEdit: false })
    : '';

  let tabBodyHtml = '';
  if (curTab === 'bot') {
    const pendingBannerHtml = pendingProps.length > 0
      ? `<div class="bot-rules-prop-banner">
          <span>有 <strong>${pendingProps.length}</strong> 项自动外发提案待你审批</span>
          <button type="button" class="bot-mini-btn" data-cmd="botrulestab" data-key="global">前往全局规则 ›</button>
        </div>`
      : '';

    const p0Items = (Array.isArray(activeBot?.private_context) ? activeBot.private_context : [])
      .filter(it => it && it.kind !== 'system' && String(it.text || '').trim());
    const memBodyHtml = botState.botMemoryFoldOpen
      ? `<div class="bot-weak-mem-body">
          ${p0Items.length
            ? `<div class="bot-weak-mem-list">${p0Items.slice(0, 6).map(it => `<div class="bot-weak-mem-row"><span>${_botEsc(it.text)}</span><button type="button" class="bot-mini-btn" data-cmd="botgroupdelprivate" data-bot="${_botEsc(activeBotId)}" data-key="${_botEsc(it.id)}">${botUiText('移除')}</button></div>`).join('')}</div>`
            : '<div class="bot-rule-empty">暂无近期对话要点，日常对话后会自动提炼。</div>'}
        </div>`
      : '';

    tabBodyHtml = `${pendingBannerHtml}
      ${_renderRulesCard('专属习惯', botHabits.filter(h => h.bot_id).length,
        `<div class="bot-habits-list">${_renderHabitListItemsHtml(botHabits.filter(h => h.bot_id))}</div>`)}
      ${_renderRulesCard('通用习惯', botHabits.filter(h => !h.bot_id).length,
        `<div class="bot-habits-list">${_renderHabitListItemsHtml(botHabits.filter(h => !h.bot_id))}</div>`)}
      ${renderLessonsSectionHtml(botScopedLessons)}
      <section class="bot-rules-sec bot-lessons-sec is-subtle-fold">
        <button type="button" class="bot-rules-sec-head bot-lessons-toggle is-muted-head" data-cmd="botmemfold" aria-expanded="${botState.botMemoryFoldOpen ? 'true' : 'false'}">
          <span class="bot-rules-sec-head-left">
            <span>近期对话上下文</span>
            <span class="bot-sec-cnt">${p0Items.length}</span>
          </span>
          <span class="bot-lessons-caret${botState.botMemoryFoldOpen ? ' is-open' : ''}" aria-hidden="true">${_botChevronDownSvg('bot-chev-ico is-sm')}</span>
        </button>
        ${memBodyHtml}
      </section>`;
  } else {
    const proposalRows = [...pendingProps, ...activeProps].map(p => {
      const pending = p.status === 'pending';
      const paused = p.status === 'paused';
      const mainOp = pending || paused ? 'approve' : 'pause';
      const otherOp = pending ? 'ignore' : 'revoke';
      const meta = p.scope_desc || p.action_kind || '';
      return `<div class="bot-rule-row${pending ? ' is-proposal' : ''}">
        <div class="bot-rule-title bot-rules-ellip" title="${_botEsc([p.title, meta].filter(Boolean).join(' · '))}">${_botEsc(p.title)}</div>
        <span class="bot-rules-meta">${pending ? botUiText('待审批') : (paused ? botUiText('已暂停') : '已批准')}</span>
        <div class="bot-rule-acts${pending ? '' : ' bot-rules-row-actions'}">
          <button type="button" class="bot-mini-btn${pending ? ' is-solid' : ''}" data-cmd="botpropop" data-id="${_botEsc(p.id)}" data-op="${mainOp}" data-rev="${p.revision}">${pending ? '批准' : (paused ? botUiText('恢复') : botUiText('暂停'))}</button>
          <button type="button" class="bot-mini-btn" data-cmd="botpropop" data-id="${_botEsc(p.id)}" data-op="${otherOp}" data-rev="${p.revision}">${pending ? '忽略' : '撤销'}</button>
        </div>
      </div>`;
    }).join('');

    const routingCount = routingCorrs.length + globalRoutingHabits.length;
    const routingExpanded = botState.routingRulesExpanded;
    const visibleRouting = routingExpanded ? routingCorrs : routingCorrs.slice(0, Math.max(0, 7 - globalRoutingHabits.length));
    const visibleManual = routingExpanded ? globalRoutingHabits : globalRoutingHabits.slice(0, 7);
    const routingFooter = routingCount > 7 ? `<button type="button" class="bot-mini-btn bot-rules-show-tips" data-cmd="botroutingrulesfold" aria-expanded="${routingExpanded}">${routingExpanded ? '收起列表' : `查看全部 ${routingCount} 条`}</button>` : '';
    const routing = _renderRulesCard('项目自动归属', routingCount,
      `<div class="bot-habits-list">${_renderHabitListItemsHtml(visibleManual)}${visibleRouting.map(rc => _renderRoutingCorrectionHtml(rc, lines)).join('')}</div>${routingFooter}`);
    const inbox = _renderRulesCard('信息箱降噪', globalFilterHabits.length,
      `<div class="bot-habits-list">${_renderHabitListItemsHtml(globalFilterHabits)}</div>`);

    const tipProjects = new Map(taskTips.map(tp => [tp.line || '', tp.line_name || tp.line || '通用检查项']));
    const savedTipLine = botState.taskTipsLine;
    const chosenLine = tipProjects.has(savedTipLine === '__generic__' ? '' : savedTipLine) ? savedTipLine : '';
    const filteredTips = chosenLine ? taskTips.filter(tp => (tp.line || '__generic__') === chosenLine) : taskTips;
    const tipPicker = tipProjects.size > 1 ? richPicker({
      id: 'botTaskTipsProjectPicker', title: '按项目筛选', ariaLabel: '筛选返工检查项所属项目',
      layout: 'compact', extraClass: 'bot-rules-picker', btnClass: 'bot-mini-btn',
      options: [
        { value: '', label: botUiText('全部项目'), selected: !chosenLine },
        ...Array.from(tipProjects, ([id, name]) => ({
          value: id || '__generic__', label: name, selected: chosenLine === (id || '__generic__'),
        })),
      ],
    }) : '';
    const visibleTips = botState.taskTipsFoldOpen ? filteredTips : filteredTips.slice(0, 5);
    const tipRows = visibleTips.map(tp => {
      const expanded = botState.expandedTaskTipId === tp.id;
      const id = _botEsc(tp.id);
      const project = _botEsc(tp.line_name || tp.line || '通用');
      return `<div class="bot-rules-tip">
        <div class="bot-lesson-row">
          <span class="bot-rules-project" title="${project}">${project}</span>
          <button type="button" class="bot-rules-tip-text bot-rules-ellip" data-cmd="bottasktipdetail" data-id="${id}" aria-expanded="${expanded}" title="${_botEsc(tp.advice)}">${_botEsc(tp.advice)}</button>
          <span class="bot-tip-status${tp.state === 'active' ? ' is-active' : ''}">${tp.state === 'active' ? '生效' : '试用'}</span>
          <div class="bot-habit-acts bot-rules-row-actions">
            <button type="button" class="bot-mini-btn" data-cmd="bottasktipdisable" data-id="${id}">${botUiText('停用')}</button>
          </div>
        </div>
        ${expanded ? `<div class="bot-rules-tip-detail">${_botEsc(tp.advice)}</div>` : ''}
      </div>`;
    }).join('');
    const tipsFooter = filteredTips.length > 5 ? `<button type="button" class="bot-mini-btn bot-rules-show-tips" data-cmd="bottasktipsfold" aria-expanded="${botState.taskTipsFoldOpen}">${botState.taskTipsFoldOpen ? '收起列表' : `查看全部 ${filteredTips.length} 条`}</button>` : '';
    const tips = _renderRulesCard('项目返工检查项', taskTips.length, tipRows + tipsFooter, tipPicker);
    const approval = _renderRulesCard('自动外发审批', pendingProps.length + activeProps.length, proposalRows);
    tabBodyHtml = `<section class="bot-rules-sec bot-rules-settings" aria-label="全局控制">
        <div class="bot-rule-row">
          <div class="bot-rule-title">${botUiText('新任务')}</div>
          <span class="bot-rules-meta">与 Bot 对话框底部审批模式同步</span>
          <div class="bot-rule-acts">${startPicker}</div>
        </div>
        <div class="bot-rule-row">
          <div class="bot-rule-title">对话与意图识别</div>
          <span class="bot-rules-meta" title="${cfg.fast_text === false ? '对话和配图沿用所选模型的低推理档' : 'Antigravity 图文优先用 Hydrogen Low'}">${_botEsc(recentModel)}</span>
          <div class="bot-rule-acts">${speedPicker}</div>
        </div>
        <div class="bot-rule-row bot-verify-policy-row">
          <div class="bot-rule-title">交付与归档</div>
          <span class="bot-rules-meta">${_botEsc(vpSummaryDesc)}</span>
          <div class="bot-rule-acts">${vpModePickerHtml}${vpWindowPickerHtml}</div>
        </div>
        <div class="bot-rule-row">
          <div class="bot-rule-title">自动外发</div>
          <span class="bot-rules-meta">${cfg.auto_paused ? botUiText('已暂停') : (pendingProps.length ? `${pendingProps.length} 项待审批` : `${activeProps.filter(p => p.status === 'approved').length} 条已启用`)}</span>
          <div class="bot-rule-acts">${cdPickerHtml}${pausedBtnHtml}</div>
        </div>
      </section>
      ${pendingProps.length ? approval : ''}
      ${routingCorrs.length || globalRoutingHabits.length ? routing : ''}
      ${taskTips.length ? tips : ''}
      ${globalFilterHabits.length ? inbox : ''}
      ${!pendingProps.length ? approval : ''}
      ${routingCorrs.length || globalRoutingHabits.length ? '' : routing}
      ${taskTips.length ? '' : tips}
      ${globalFilterHabits.length ? '' : inbox}
      ${renderLessonsSectionHtml(globalScopedLessons)}`;
  }

  const quickInput = _botRulesQuickInput();
  const quickPlaceholder = curTab === 'global' ? '例如：以后把周报通知静默' : '例如：汇报先给结论';
  const quickHtml = `<div class="bot-rules-quick" data-bot-key="rules-quick-${_botEsc(quickInput.scope)}">
    <input type="text" id="botRulesQuickInput" value="${_botEsc(quickInput.value)}" maxlength="500"
      placeholder="${quickPlaceholder}" aria-label="${curTab === 'global' ? '快录全局规则' : '快录当前 Bot 习惯'}" autocomplete="off">
    <button type="button" class="bot-mini-btn is-solid" data-cmd="botquickparse"${!quickInput.value.trim() || quickInput.pending ? ' disabled' : ''}>${botUiText('预览')}</button>
    <button type="button" class="bot-mini-btn" data-cmd="bothabitnew" aria-expanded="${botState.newHabitOpen}">${botState.newHabitOpen ? '收起表单' : '手动添加'}</button>
  </div>`;

  const isNarrow = _botIsNarrow();
  const backBtnHtml = _renderBotBackToChatBtnHtml();
  _applyBotDesktopTitlebar({
    title: botUiText('Bot 习惯'),
    customCrumbHtml: `${backBtnHtml}<span class="bot-crumb-sep" aria-hidden="true"></span><h2 class="bot-v4-top-title">Bot 习惯</h2>`,
  });
  const mobileTopbarHtml = isNarrow
    ? `<header class="bot-v4-topbar is-rules-topbar">
      <div class="bot-v4-top-left">
        ${backBtnHtml}
        <h2 class="bot-v4-top-title">Bot 习惯</h2>
      </div>
      <div class="bot-v4-top-right">${mobileBtn}</div>
    </header>`
    : '';

  return `<div class="bot-v4-main">
    ${mobileTopbarHtml}
    <div class="bot-v4-stream-scroll" data-scroll-scope="rules">
      <div class="bot-rules-inner">
        ${tabsBarHtml}
        ${quickHtml}
        ${_renderQuickConfirmStripHtml()}
        ${newEditorHtml}
        ${tabBodyHtml}
      </div>
    </div>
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
    const defName = pending.defaultLineName || _botLineNameById(pending.defaultLine) || botUiText('默认项目');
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
  const defName = String(pending.defaultLineName || _botLineNameById(defLine) || cands[0]?.line_name || botUiText('个人工作'));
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
      ${isDef ? `<span class="bot-rt-def-tag">${botUiText('默认')}</span>` : ''}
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
  const defaultLineName = String(preview.default_line_name || preview.line_name || _botLineNameById(defaultLine) || botUiText('个人工作'));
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
    botId: String(payload?.botId || payload?.prevBotThread?._botMemberId || botState.activeBotId || 'master').trim() || 'master',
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
  const choiceBotId = String(cur.botId || cur.prevBotThread?._botMemberId || botState.activeBotId || 'master').trim() || 'master';
  const onChoiceBotView = (String(botState.activeBotId || 'master').trim() || 'master') === choiceBotId
    && (typeof page === 'undefined' || page === 'bot' || page === 'today')
    && (cur.isBotMatterChat
      ? (botState.activeDetail?.thread?.id === cur.prevBotThread?.id)
      : (botState.rightMode === 'chat' && !botState.activeDetail?.thread?.id));
  if (cur.isBotMatterChat && botState.activeDetail && cur.prevBotThread) {
    botState.activeDetail = { ...botState.activeDetail, thread: cur.prevBotThread };
    if (onChoiceBotView && typeof activeThread !== 'undefined') activeThread = cur.prevBotThread;
  } else if (cur.prevBotThread) {
    if (botState.memberThreads) botState.memberThreads[choiceBotId] = cur.prevBotThread;
    if (onChoiceBotView) {
      botState.thread = cur.prevBotThread;
      if (typeof activeThread !== 'undefined') activeThread = cur.prevBotThread;
    }
  }
  const liveInp = typeof document !== 'undefined' ? document.getElementById('agentInput') : null;
  const hasNewLiveDraft = onChoiceBotView && Boolean(String(liveInp?.value || '').trim());
  const restoredText = cur.rawText || cur.prevDraftText || '';
  if (!hasNewLiveDraft) {
    if (onChoiceBotView) {
      botState.draftInput = restoredText;
      if (liveInp && restoredText) {
        liveInp.value = restoredText;
        if (typeof syncComposerTextareaHeight === 'function') syncComposerTextareaHeight(liveInp, { keepScrollPinned: false });
      }
    }
    if (cur.agentScopeKey && (cur.agentScopeKey.startsWith('thread:') || cur.agentScopeKey.startsWith('bot:')) && restoredText && typeof saveAgentScopeDraft === 'function') {
      saveAgentScopeDraft(cur.agentScopeKey, restoredText);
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
  }
  if (typeof render === 'function') render();
  if (onChoiceBotView) {
    requestAnimationFrame(() => {
      const inp = document.getElementById('agentInput');
      if (inp) {
        if (!hasNewLiveDraft && !inp.value && restoredText) inp.value = restoredText;
        if (typeof syncComposerTextareaHeight === 'function') syncComposerTextareaHeight(inp, { keepScrollPinned: false });
        inp.focus();
      }
    });
  }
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
  const isMobComposer = typeof isMobileViewport === 'function' && isMobileViewport();
  const english = globalThis.ApliotI18n?.getLocale() === 'en';
  let placeholder = isMobComposer
    ? english ? `Ask ${_botMobileShortName(activeBot)}…` : `向 ${_botMobileShortName(activeBot)} 提问…`
    : (activeBot && !activeBot.is_master
      ? english ? `Message ${activeBot.name}…` : `给 ${activeBot.name} 发消息…（P0 单线高优，${activeBot.ctx_mode === 'rw' ? '每轮自动提炼回写共享层' : '只读共享层'}）`
      : english ? `Ask ${activeBot?.name || 'Veeco Bot'} a question or assign a task…`
      : `直接和 ${activeBot?.name || 'Veeco Bot'} 聊天，或交办任何新任务…`);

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
    inlineFocusChipHtml = `<span class="bot-inline-node-pill${isBlk ? ' is-danger' : ''}"><span class="bot-inline-node-lbl">${glyph}<span>${_botEsc(nd.slug || nd.title)}</span></span><button type="button" class="bot-chip-x" data-cmd="botdagswitchglobal" aria-label="切换为整条任务全局调度" title="点 × 切换为整条任务全局调度（Bot）">×</button></span>`;
    placeholder = isBlk
      ? '修改催办对象、补充说明，或说「先跳过白名单」…'
      : '直接插话，例如「第 4 条用例加测弱网 3G」…';
  } else if (mode === 'matter_global' && mat) {
    const backNodeBtn = nd
      ? `<button type="button" class="bot-dag-back-node-btn" data-cmd="botdagswitchnode" data-node="${_botEsc(nd.id)}">切回直连「${_botEsc(nd.slug || nd.title)}」</button>`
      : '';
    aboveFocusChipHtml = `<span class="bot-above-focus-chip is-dag-global">↳ 整条任务全局调度（Bot）${backNodeBtn}</span>`;
    placeholder = '围绕整条任务发全局调度指令，例如调整分支、追加子任务或汇总整体进度…';
  } else if (mode === 'matter' && mat) {
    aboveFocusChipHtml = `<span class="bot-above-focus-chip">↳ 聚焦：${_botEsc(_botMatterDisplayTitle(mat))}<button type="button" class="bot-chip-x" data-cmd="botclearmatterfocus" aria-label="取消聚焦并回到自由对话">×</button></span>`;
    placeholder = '围绕当前任务提问或补充要求…';
  } else if (mode === 'global' && pinnedFollowupTask) {
    const fTitle = _botMatterDisplayTitle(pinnedFollowupTask, String(pinnedFollowupTask.title || pinnedFollowupTask.id || '').trim());
    const fLineName = _botLineNameById(pinnedFollowupTask.line);
    const fBusy = pinnedFollowupTask.status === 'running' || pinnedFollowupTask.status === 'publishing' || pinnedFollowupTask.status === 'queued' || pinnedFollowupTask.status === 'remote';
    const fModeTag = fBusy ? `<span class="bot-followup-target-badge">${botUiText('执行中')}</span>` : '';
    const fLineTag = fLineName ? `<span class="bot-followup-target-line">${_botEsc(fLineName)}</span>` : '';
    aboveFocusChipHtml = `<span class="bot-followup-target-chip" data-followup-task-id="${_botEsc(pinnedFollowupTask.id)}" title="围绕此任务提问，点 × 或按 Esc ${botUiText('取消')}">${_botReplyIcoSvg('bot-followup-target-ico')}<span class="bot-followup-target-lbl">追问任务</span><span class="bot-followup-target-title">${_botEsc(fTitle)}</span>${fLineTag}${fModeTag}<button type="button" class="bot-chip-x" data-cmd="botclearfollowuptarget" aria-label="取消定向追问">×</button></span>`;
    const shortTitle = `${fTitle.slice(0, 22)}${fTitle.length > 22 ? '…' : ''}`;
    placeholder = fBusy
      ? `追问「${shortTitle}」（默认立即插队，/queue 排队，Esc 取消）…`
      : `追问「${shortTitle}」或补充要求（Esc 取消）…`;
  } else if (mode === 'global' && botState.line && !botState.softLinePrefDismissed && (!activeBot || activeBot.is_master || !activeBot.line)) {
    const softLineName = _botLineNameById(botState.line);
    if (softLineName) {
      aboveFocusChipHtml = `<span class="bot-soft-line-chip" title="已联动右侧看板筛选为新任务默认项目，点 × 取消联动">${_botFolderIcoSvg('bot-soft-line-ico')}<span>${botUiText('默认项目')}：${_botEsc(softLineName)}</span><button type="button" class="bot-chip-x" data-cmd="botdismisssoftline" aria-label="取消默认项目偏好">×</button></span>`;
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
      composerMode: mode,
      botId: activeBot?.id || '',
      thread: th,
      matterId: mat?.id || '',
      targetLine: pinnedFollowupTask?.line || mat?.line || effGlobalLine,
      inputPlaceholder: placeholder,
      aboveFocusChipHtml,
      inlineFocusChipHtml,
      botExecKey: mat ? 'matter:' + mat.id : 'thread:' + (activeBot?.id || 'master') + ':' + (th.id || 'new'),
    })
    : '';

  return `<div class="bot-v4-composer-dock"><div class="composer-inner">${_renderBotRouteChoiceDockHtml()}${composerHtml}</div></div>`;
}

// ── Calm In-Place DOM Patcher for Veeco Bot v4 ───────────────────────────────
// Preserves running spinner SVGs (.bg-st-ico.is-running), DAG CSSOM transforms,
// open pickers, scroll positions, and composer focus across polls & SSE updates.

const _BOT_STRUCT_CLASSES = [
  'bot-mob-backdrop', 'bot-mob-sheet-backdrop', 'bot-mob-sheet', 'bot-grok-topbar', 'bot-grok-card-surface', 'bot-grok-ts-divider',
  'bot-group-rail', 'bot-group-pinned', 'bot-group-list', 'bot-group-foot', 'bot-status-pip', 'bot-shortcut-badge',
  'bot-v4-rail', 'bot-v4-rail-top', 'bot-v4-line-shell',
  'bot-v4-brand-badge', 'bot-v4-line-wrap', 'bot-v4-rail-tools',
  'bot-v4-search-row', 'bot-v4-search-box', 'bot-search-meta-bar', 'bot-search-filters', 'bot-search-results', 'bot-search-empty', 'bot-cd-bar', 'bot-v4-inbox-bar',
  'bot-v4-list-scroll', 'bot-v4-empty-list', 'bot-v4-rail-foot',
  'bot-recent-list', 'bot-recent-sec', 'bot-recent-sec-head', 'bot-recent-rows',
  'bot-v4-grp-head', 'bot-v4-grp-right', 'bot-v4-grp-cnt', 'bot-v4-grp-list',
  'bot-completed-timeline', 'bot-completed-bucket', 'bot-completed-bucket-head', 'bot-completed-bucket-list',
  'bot-matter-row', 'bot-matter-main', 'bot-tree-children', 'bot-tree-stage-children', 'bot-activity-details',
  'bot-row-glyph', 'bot-row-live-ico', 'bot-row-ok-slot', 'bot-row-ok-dot', 'bot-row-status-dot', 'bot-row-body', 'bot-row-top-line', 'bot-row-title', 'bot-row-meta', 'bot-row-proj', 'bot-tree-step',
  'bot-v4-main', 'bot-v4-topbar', 'bot-v4-top-left', 'bot-v4-top-right', 'bot-single-strategy-strip', 'bot-single-followups', 'bot-single-user-turn', 'bot-single-delivery-flow', 'bot-single-footer', 'bot-worked-fold', 'bot-worked-body',
  'bot-ov-stage', 'bot-ov-grid', 'bot-cross-card',
  'bot-create-backdrop', 'bot-create-modal',
  'bot-v4-stream-scroll', 'bot-v4-stream-inner', 'bot-bg-tray', 'bot-bg-tray-pop', 'bot-v4-composer-dock', 'bot-rules-inner', 'bot-rules-tabs-bar',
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

const _BOT_PRESERVE_STYLE_SEL = '[data-graph-host], .bg-stage-world, .bg-swimlane, .bg-node, textarea, [data-bot-mascot-color], [data-bgt-width], [data-bgt-left], #bgtTreeBoard';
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
    const actPart = el.dataset.act ? (el.dataset.act + ':' + (el.dataset.key || '')) : '';
    return 'btn:' + el.dataset.cmd + ':' + (el.dataset.matter || '') + ':' + (actPart || el.dataset.action || el.dataset.node || el.dataset.key || el.dataset.stage || el.dataset.filter || el.dataset.mode || '');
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
    const sameTask = Boolean(curTid && nextTid && curTid === nextTid);
    const sameForm = Boolean(curForm && nextForm && curForm.id === nextForm.id && sameTask);
    const curHasQa = Boolean(curEl.querySelector('.ap-qa-card'));
    const nextHasQa = Boolean(nextEl.querySelector('.ap-qa-card'));
    if (curEl._botDockTemplateHtml === nextHtml && curHasQa === nextHasQa) {
      ctx.composerPreserved = true;
      return curEl;
    }
    if ((dockFocused || hasOpenPop) && sameForm && curHasQa === nextHasQa && ctx.quietPoll) {
      const curAbove = curEl.querySelector(':scope > .bot-core-composer-above');
      const nextAbove = nextEl.querySelector(':scope > .bot-core-composer-above');
      if (!curAbove || !activeEl || !curAbove.contains(activeEl)) {
        if (curAbove && nextAbove) {
          if (curAbove.innerHTML !== nextAbove.innerHTML) curAbove.innerHTML = nextAbove.innerHTML;
        } else if (curAbove && !nextAbove) {
          curAbove.remove();
        } else if (!curAbove && nextAbove) {
          curEl.insertBefore(nextAbove.cloneNode(true), curEl.firstChild);
        }
      }
      ctx.composerPreserved = true;
      return curEl;
    }
    const curTa = curEl.querySelector('textarea');
    const prevDraftVal = sameTask ? String(curTa?.value || '') : '';
    const focusedTa = (dockFocused && curTa && activeEl === curTa)
      ? {
        start: typeof curTa.selectionStart === 'number' ? curTa.selectionStart : null,
        end: typeof curTa.selectionEnd === 'number' ? curTa.selectionEnd : null,
      }
      : null;
    _botSyncAttrsCalm(curEl, nextEl);
    curEl._botDockTemplateHtml = nextHtml;
    curEl.innerHTML = nextHtml;
    const nextTa = curEl.querySelector('textarea');
    if (sameTask && nextTa && prevDraftVal && nextTa.value !== prevDraftVal) {
      nextTa.value = prevDraftVal;
      nextTa.closest('form')?.classList.add('has-draft');
      if (typeof saveTaskComposerDraft === 'function') saveTaskComposerDraft(nextTid, prevDraftVal);
      if (typeof syncComposerTextareaHeight === 'function') syncComposerTextareaHeight(nextTa, { keepScrollPinned: false });
      if (typeof syncKbMentionBackdrop === 'function') syncKbMentionBackdrop(nextTa);
      ctx.composerPreserved = true;
    }
    if (focusedTa && nextTa && !nextTa.disabled) {
      try {
        nextTa.focus({ preventScroll: true });
        if (focusedTa.start !== null && focusedTa.end !== null && typeof nextTa.setSelectionRange === 'function') {
          nextTa.setSelectionRange(focusedTa.start, focusedTa.end);
        }
      } catch {}
    }
    return curEl;
  }
  if (
    (curEl.classList.contains('bot-ob-card') && nextEl.classList.contains('bot-ob-card'))
    || (curEl.classList.contains('bot-ob-ready-strip') && nextEl.classList.contains('bot-ob-ready-strip'))
  ) {
    const activeEl = document.activeElement;
    const cardFocused = Boolean(activeEl && curEl.contains(activeEl));
    const obPopOpen = Boolean(document.getElementById('apPopover'));
    if ((cardFocused || obPopOpen) && ctx.quietPoll) {
      return curEl;
    }
    if (curEl.innerHTML !== nextEl.innerHTML) {
      curEl.innerHTML = nextEl.innerHTML;
    }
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
    if (sameScope) {
      const curInner = curEl.querySelector(':scope > .composer-inner');
      const nextInner = nextEl.querySelector(':scope > .composer-inner');
      const curShell = curInner?.querySelector(':scope > .composer-shell.is-pill-variant');
      const nextShell = nextInner?.querySelector(':scope > .composer-shell.is-pill-variant');
      const curForm = curShell?.querySelector(':scope > form#agentForm');
      const nextForm = nextShell?.querySelector(':scope > form#agentForm');
      const curRow = curForm?.querySelector(':scope > .bot-pill-row');
      const nextRow = nextForm?.querySelector(':scope > .bot-pill-row');
      const curWrap = curRow?.querySelector(':scope > .kb-mention-wrap');
      const nextWrap = nextRow?.querySelector(':scope > .kb-mention-wrap');
      if (curInner && nextInner && curShell && nextShell && curForm && nextForm && curRow && nextRow && curWrap && nextWrap && curWrap.contains(curTa)) {
        const curRtEl = curInner.querySelector(':scope > .bot-route-choice-dock');
        const nextRtEl = nextInner.querySelector(':scope > .bot-route-choice-dock');
        const curQcEl = curInner.querySelector(':scope > .bot-habit-quick-card');
        const nextQcEl = nextInner.querySelector(':scope > .bot-habit-quick-card');
        if (curRtId && sameRtState && curRtEl) {
          _syncBotRouteChoiceDom(curEl);
        } else if (curRtEl && nextRtEl) {
          curRtEl.replaceWith(nextRtEl.cloneNode(true));
        } else if (nextRtEl) {
          curInner.insertBefore(nextRtEl.cloneNode(true), curQcEl || curShell);
        } else if (curRtEl) {
          curRtEl.remove();
        }
        if (curQcEl && nextQcEl) {
          if (curQcEl.outerHTML !== nextQcEl.outerHTML) curQcEl.replaceWith(nextQcEl.cloneNode(true));
        } else if (nextQcEl) {
          curInner.insertBefore(nextQcEl.cloneNode(true), curShell);
        } else if (curQcEl) {
          curQcEl.remove();
        }
        _botSyncAttrsCalm(curShell, nextShell);
        const curAbove = curShell.querySelector(':scope > .bot-pill-above-row');
        const nextAbove = nextShell.querySelector(':scope > .bot-pill-above-row');
        if (curAbove && nextAbove) {
          _botSyncAttrsCalm(curAbove, nextAbove);
          if (curAbove.innerHTML !== nextAbove.innerHTML) curAbove.innerHTML = nextAbove.innerHTML;
        } else if (nextAbove) {
          curShell.insertBefore(nextAbove.cloneNode(true), curForm);
        } else if (curAbove) {
          curAbove.remove();
        }
        _botSyncAttrsCalm(curForm, nextForm);
        const curStrip = curForm.querySelector(':scope > [data-composer-att-strip]');
        const nextStrip = nextForm.querySelector(':scope > [data-composer-att-strip]');
        if (curStrip && nextStrip) {
          if (curStrip.outerHTML !== nextStrip.outerHTML) curStrip.replaceWith(nextStrip.cloneNode(true));
        } else if (nextStrip) {
          curForm.insertBefore(nextStrip.cloneNode(true), curRow);
        } else if (curStrip) {
          curStrip.remove();
        }
        const curFileInp = curRow.querySelector(':scope > #agentImageFile');
        const nextFileInp = nextRow.querySelector(':scope > #agentImageFile');
        if (curFileInp && nextFileInp) _botSyncAttrsCalm(curFileInp, nextFileInp);
        if (curTa.placeholder !== nextTa.placeholder) curTa.placeholder = nextTa.placeholder;
        const nextAria = nextTa.getAttribute('aria-label') || '';
        if ((curTa.getAttribute('aria-label') || '') !== nextAria) curTa.setAttribute('aria-label', nextAria);
        if (!curTa.value && nextTa.value && activeEl !== curTa) {
          curTa.value = nextTa.value;
          if (typeof syncComposerTextareaHeight === 'function') syncComposerTextareaHeight(curTa, { keepScrollPinned: false });
          if (typeof syncKbMentionBackdrop === 'function') syncKbMentionBackdrop(curTa);
        } else if (typeof syncKbMentionBackdrop === 'function') {
          syncKbMentionBackdrop(curTa);
        }
        const curActions = curRow.querySelector(':scope > .bot-pill-actions');
        const nextActions = nextRow.querySelector(':scope > .bot-pill-actions');
        if (curActions && nextActions && !hasOpenPop) {
          _botSyncAttrsCalm(curActions, nextActions);
          _botPatchChildrenInPlace(curActions, nextActions, ctx);
        }
        if (!hasOpenPop) curEl._botDockTemplateHtml = nextHtml;
        ctx.composerPreserved = true;
        return curEl;
      }
      const prevTaVal = String(curTa.value || '');
      const focusedTa = activeEl === curTa
        ? {
          start: typeof curTa.selectionStart === 'number' ? curTa.selectionStart : null,
          end: typeof curTa.selectionEnd === 'number' ? curTa.selectionEnd : null,
        }
        : null;
      curEl._botDockTemplateHtml = nextHtml;
      curEl.innerHTML = nextHtml;
      const afterTa = curEl.querySelector('#agentInput');
      if (afterTa && prevTaVal && afterTa.value !== prevTaVal) {
        afterTa.value = prevTaVal;
        if (typeof syncComposerTextareaHeight === 'function') syncComposerTextareaHeight(afterTa, { keepScrollPinned: false });
      }
      if (focusedTa && afterTa) {
        try {
          afterTa.focus({ preventScroll: true });
          if (focusedTa.start !== null && focusedTa.end !== null && typeof afterTa.setSelectionRange === 'function') {
            afterTa.setSelectionRange(focusedTa.start, focusedTa.end);
          }
        } catch {}
      }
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
  if (curEl.tagName === 'TEXTAREA' && nextEl.tagName === 'TEXTAREA') {
    const isFocused = document.activeElement === curEl;
    _botSyncAttrsCalm(curEl, nextEl);
    if (!isFocused && curEl.value !== nextEl.value) curEl.value = nextEl.value;
    return curEl;
  }
  if (curEl.tagName === 'SELECT' && nextEl.tagName === 'SELECT') {
    _botSyncAttrsCalm(curEl, nextEl);
    _botPatchChildrenInPlace(curEl, nextEl, ctx);
    if (curEl.value !== nextEl.value) curEl.value = nextEl.value;
    if (typeof syncApPickerButton === 'function') syncApPickerButton(curEl);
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
  const isMob = typeof isMobileViewport === 'function' && isMobileViewport();
  const groupRailHtml = '';
  // Creation owns the sole composer; never mount a second chat beneath it.
  if (typeof botGoalsState !== 'undefined' && botGoalsState.createModalOpen && botGoalsState.createDraft.canvas) {
    return `<div class="bot-workspace bot-v4-shell is-bot-group-layout" data-bot-v4="1">${renderBotGoalModalsHtml()}</div>`;
  }
  const isGoalMode = botState.rightMode === 'goal' && typeof renderBotGoalCenterHtml === 'function';
  const rightPanelHtml = (isGoalMode && typeof renderBotGoalRightPanelHtml === 'function')
    ? renderBotGoalRightPanelHtml()
    : _renderBotLeftRailHtml();
  const backdropHtml = botState.mobileRailOpen
    ? '<div class="bot-mob-backdrop mobile-only" data-cmd="botmobrailclose" aria-hidden="true"></div>'
    : '';
  let centerHtml = '';
  if (isGoalMode) {
    centerHtml = renderBotGoalCenterHtml();
  } else if (botState.rightMode === 'rules') {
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
  const goalModalsHtml = typeof renderBotGoalModalsHtml === 'function' ? renderBotGoalModalsHtml() : '';
  const mobSheetsHtml = isMob ? _renderMobileBotSheetsHtml() : '';
  const modalHtml = (botState.createModalOpen ? _renderBotCreateModalHtml() : '') + goalModalsHtml + mobSheetsHtml;
  return `<div class="bot-workspace bot-v4-shell is-bot-group-layout${isMob ? ' is-mobile-grok-shell' : ''}" data-bot-v4="1">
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

const _botSortDragState = {
  candidate: false,
  dragging: false,
  surface: '', // 'rail' | 'overview' | 'mobile'
  mode: 'vertical', // 'vertical' | 'grid'
  pointerId: null,
  pointerType: '',
  hostEl: null,
  listEl: null,
  scrollEl: null,
  dragEl: null,
  items: [],
  ids: [],
  slots: [],
  fromIdx: -1,
  toIdx: -1,
  zoom: 1,
  startClientX: 0,
  startClientY: 0,
  lastClientX: 0,
  lastClientY: 0,
  startScrollTop: 0,
  startScrollLeft: 0,
  autoScrollRaf: 0,
  suppressClickUntil: 0,
};

function _isBotSortDragging() {
  return Boolean(_botSortDragState.dragging);
}

function _botZoomFactor() {
  if (typeof webZoomFactor === 'function') {
    const z = Number(webZoomFactor());
    if (Number.isFinite(z) && z > 0) return z;
  }
  return 1;
}

function _botZoomedRect(el, z = 1) {
  const r = el.getBoundingClientRect();
  if (z === 1) {
    return { left: r.left, right: r.right, top: r.top, bottom: r.bottom, width: r.width, height: r.height };
  }
  return {
    left: r.left / z,
    right: r.right / z,
    top: r.top / z,
    bottom: r.bottom / z,
    width: r.width / z,
    height: r.height / z,
  };
}

function _patchBotRailInSidebarDom() {
  if (typeof document === 'undefined') return;
  const sbEl = document.getElementById('sidebar');
  if (sbEl && !sbEl.hidden && typeof _patchSidebarContainer === 'function' && typeof window?.renderUnifiedBotRailHtml === 'function') {
    _patchSidebarContainer(sbEl, window.renderUnifiedBotRailHtml({ inSidebar: true }));
    _syncBotMascotColors(sbEl);
  }
}

async function _commitBotSubOrder(nextSubIds) {
  if (!Array.isArray(nextSubIds) || nextSubIds.length < 2) return false;
  const prevOrdered = _getBotRailOrderedMembers();
  const prevSubIds = prevOrdered.filter(m => !m.is_master).map(m => String(m.id));
  if (prevSubIds.length === nextSubIds.length && prevSubIds.every((id, i) => id === nextSubIds[i])) {
    return false;
  }

  const prevMembersSnap = _getBotGroupMembers().map(m => ({ ...m }));
  const nextMembers = _reorderBotMembersBySubIds(prevMembersSnap, nextSubIds);

  _botReorderInflightCount += 1;
  _botOptimisticSubOrder = nextSubIds.slice();
  _botWsEtag = '';
  _botWsLastFp = '';

  if (botState.workspace) {
    botState.workspace.bot_group = {
      ...(botState.workspace.bot_group || {}),
      members: nextMembers,
    };
  }
  _writeBotRosterCache(nextMembers);
  if (typeof data !== 'undefined' && data?.bot) {
    data.bot.members = _sanitizeCachedRoster(nextMembers);
  }

  _patchBotRailInSidebarDom();
  const onBotPage = typeof page === 'undefined' || page === 'bot' || page === 'today';
  if (onBotPage && (botState.rightMode === 'overview' || botState.mobileSwitcherOpen) && typeof render === 'function') {
    render({ quietPoll: true });
  }

  try {
    const res = await api('/api/bot/group/reorder', { member_ids: nextSubIds });
    _botReorderInflightCount = Math.max(0, _botReorderInflightCount - 1);
    if (_botReorderInflightCount === 0) _botOptimisticSubOrder = null;
    if (res?.bot_group) {
      _applyBotGroupUpdate(res.bot_group);
      _patchBotRailInSidebarDom();
      if (onBotPage && (botState.rightMode === 'overview' || botState.mobileSwitcherOpen) && typeof render === 'function') {
        render({ quietPoll: true });
      }
    }
    return true;
  } catch (err) {
    _botReorderInflightCount = Math.max(0, _botReorderInflightCount - 1);
    if (_botReorderInflightCount === 0) _botOptimisticSubOrder = null;
    if (botState.workspace) {
      botState.workspace.bot_group = {
        ...(botState.workspace.bot_group || {}),
        members: prevMembersSnap,
      };
    }
    _writeBotRosterCache(prevMembersSnap);
    if (typeof data !== 'undefined' && data?.bot) {
      data.bot.members = _sanitizeCachedRoster(prevMembersSnap);
    }
    _patchBotRailInSidebarDom();
    if (onBotPage && (botState.rightMode === 'overview' || botState.mobileSwitcherOpen) && typeof render === 'function') {
      render({ quietPoll: true });
    }
    if (typeof toast === 'function') toast(err?.message || '保存 Bot 排布顺序失败');
    return false;
  }
}

function _clearBotSortDragDom(st) {
  if (st.autoScrollRaf) {
    cancelAnimationFrame(st.autoScrollRaf);
    st.autoScrollRaf = 0;
  }
  if (st.dragEl && st.pointerId !== null) {
    try { st.dragEl.releasePointerCapture?.(st.pointerId); } catch {}
  }
  if (st.hostEl) st.hostEl.classList.remove('is-reordering');
  if (st.listEl) st.listEl.classList.remove('is-reordering');
  for (const el of st.items) {
    if (!el) continue;
    el.classList.remove('is-dragging', 'is-drag-peer', 'is-drag-shifted');
    el.style.removeProperty('--bot-drag-x');
    el.style.removeProperty('--bot-drag-y');
    el.style.removeProperty('--bot-shift-x');
    el.style.removeProperty('--bot-shift-y');
    if (!el.getAttribute('style')?.trim()) el.removeAttribute('style');
  }
}

function _resetBotSortDragState({ suppressClick = false } = {}) {
  const st = _botSortDragState;
  _clearBotSortDragDom(st);
  st.candidate = false;
  st.dragging = false;
  st.surface = '';
  st.mode = 'vertical';
  st.pointerId = null;
  st.pointerType = '';
  st.hostEl = null;
  st.listEl = null;
  st.scrollEl = null;
  st.dragEl = null;
  st.items = [];
  st.ids = [];
  st.slots = [];
  st.fromIdx = -1;
  st.toIdx = -1;
  if (suppressClick) {
    st.suppressClickUntil = Date.now() + 380;
  }
}

function _enterBotSortDrag() {
  const st = _botSortDragState;
  if (st.dragging || !st.candidate || !st.dragEl) return;
  st.dragging = true;
  if (_botShortcutHintVisible || _botShortcutShowTimer) _setBotShortcutHintVisible(false);
  hideBotHoverCard(true);
  if (typeof hideApActionTooltip === 'function') hideApActionTooltip();
  if (typeof hideApPreviewCard === 'function') hideApPreviewCard();
  try { st.dragEl.setPointerCapture?.(st.pointerId); } catch {}
  if (st.hostEl) st.hostEl.classList.add('is-reordering');
  if (st.listEl) st.listEl.classList.add('is-reordering');
  st.items.forEach((el, idx) => {
    if (idx === st.fromIdx) el.classList.add('is-dragging');
    else el.classList.add('is-drag-peer');
  });
}

function _updateBotSortDragAtClient(clientX, clientY) {
  const st = _botSortDragState;
  if (!st.dragging || st.fromIdx < 0 || !st.slots.length) return;
  st.lastClientX = clientX;
  st.lastClientY = clientY;
  const z = st.zoom || 1;
  const curScrollTop = st.scrollEl ? st.scrollEl.scrollTop : 0;
  const curScrollLeft = st.scrollEl ? st.scrollEl.scrollLeft : 0;
  const scrollDeltaY = curScrollTop - st.startScrollTop;
  const scrollDeltaX = curScrollLeft - st.startScrollLeft;

  const rawDx = ((clientX - st.startClientX) / z) + scrollDeltaX;
  const rawDy = ((clientY - st.startClientY) / z) + scrollDeltaY;
  const fromSlot = st.slots[st.fromIdx];
  const firstSlot = st.slots[0];
  const lastSlot = st.slots[st.slots.length - 1];

  let dx = 0;
  let dy = rawDy;
  let nextToIdx = st.fromIdx;

  if (st.mode === 'vertical') {
    const minDy = (firstSlot.top - 5) - fromSlot.top;
    const maxDy = (lastSlot.bottom + 5) - fromSlot.bottom;
    dy = Math.max(minDy, Math.min(maxDy, rawDy));
    const dragCenterY = fromSlot.centerY + dy;
    let bestDist = Infinity;
    for (let i = 0; i < st.slots.length; i++) {
      const dist = Math.abs(dragCenterY - st.slots[i].centerY);
      if (dist < bestDist) {
        bestDist = dist;
        nextToIdx = i;
      }
    }
  } else {
    dx = rawDx;
    const ptrX = (clientX / z) + curScrollLeft;
    const ptrY = (clientY / z) + curScrollTop;
    let bestDist = Infinity;
    for (let i = 0; i < st.slots.length; i++) {
      const sl = st.slots[i];
      if (ptrX >= sl.left && ptrX <= sl.right && ptrY >= sl.top && ptrY <= sl.bottom) {
        nextToIdx = i;
        bestDist = -1;
        break;
      }
      const dist = Math.hypot(ptrX - sl.centerX, ptrY - sl.centerY);
      if (dist < bestDist) {
        bestDist = dist;
        nextToIdx = i;
      }
    }
  }

  st.toIdx = nextToIdx;
  if (st.dragEl) {
    if (st.mode === 'grid') st.dragEl.style.setProperty('--bot-drag-x', `${dx.toFixed(1)}px`);
    st.dragEl.style.setProperty('--bot-drag-y', `${dy.toFixed(1)}px`);
  }

  const perm = st.ids.map((_, i) => i);
  const [movedOrig] = perm.splice(st.fromIdx, 1);
  perm.splice(nextToIdx, 0, movedOrig);

  for (let newSlotIdx = 0; newSlotIdx < perm.length; newSlotIdx++) {
    const origIdx = perm[newSlotIdx];
    if (origIdx === st.fromIdx) continue;
    const peerEl = st.items[origIdx];
    if (!peerEl) continue;
    const origSlot = st.slots[origIdx];
    const targetSlot = st.slots[newSlotIdx];
    const shiftX = st.mode === 'grid' ? (targetSlot.left - origSlot.left) : 0;
    const shiftY = targetSlot.top - origSlot.top;
    const shifted = Math.abs(shiftX) > 0.5 || Math.abs(shiftY) > 0.5;
    peerEl.classList.toggle('is-drag-shifted', shifted);
    if (st.mode === 'grid') peerEl.style.setProperty('--bot-shift-x', `${shiftX.toFixed(1)}px`);
    peerEl.style.setProperty('--bot-shift-y', `${shiftY.toFixed(1)}px`);
  }
}

function _tickBotSortAutoScroll() {
  const st = _botSortDragState;
  st.autoScrollRaf = 0;
  if (!st.dragging || !st.scrollEl) return;
  const sc = st.scrollEl;
  if (sc.scrollHeight <= sc.clientHeight + 2) return;
  const r = sc.getBoundingClientRect();
  const edge = 28;
  let step = 0;
  if (st.lastClientY < r.top + edge) {
    step = -Math.ceil(Math.min(10, Math.max(2, (r.top + edge - st.lastClientY) * 0.32)));
  } else if (st.lastClientY > r.bottom - edge) {
    step = Math.ceil(Math.min(10, Math.max(2, (st.lastClientY - (r.bottom - edge)) * 0.32)));
  }
  if (!step) return;
  const prevTop = sc.scrollTop;
  sc.scrollTop = Math.max(0, Math.min(sc.scrollHeight - sc.clientHeight, prevTop + step));
  if (sc.scrollTop !== prevTop) {
    _updateBotSortDragAtClient(st.lastClientX, st.lastClientY);
    st.autoScrollRaf = requestAnimationFrame(_tickBotSortAutoScroll);
  }
}

function _syncBotSortAutoScroll() {
  const st = _botSortDragState;
  if (!st.dragging || !st.scrollEl || st.scrollEl.scrollHeight <= st.scrollEl.clientHeight + 2) return;
  if (!st.autoScrollRaf && typeof requestAnimationFrame === 'function') {
    st.autoScrollRaf = requestAnimationFrame(_tickBotSortAutoScroll);
  }
}

function _finishBotSortDrag({ cancel = false } = {}) {
  const st = _botSortDragState;
  if (!st.candidate) return;
  const wasDragging = st.dragging;
  const fromIdx = st.fromIdx;
  const toIdx = st.toIdx;
  const ids = st.ids.slice();
  if (wasDragging && st.surface === 'rail' && st.dragEl) {
    suppressBotHoverOnPointerDown(st.dragEl, { clientX: st.lastClientX, clientY: st.lastClientY });
  }
  _resetBotSortDragState({ suppressClick: wasDragging });
  if (cancel || !wasDragging || fromIdx < 0 || toIdx < 0 || fromIdx === toIdx) return;
  const nextIds = ids.slice();
  const [movedId] = nextIds.splice(fromIdx, 1);
  if (!movedId) return;
  nextIds.splice(toIdx, 0, movedId);
  _commitBotSubOrder(nextIds);
}

function _bindBotSortDragDelegation() {
  if (typeof document === 'undefined' || document.documentElement.dataset.botSortDragDelegated) return;
  document.documentElement.dataset.botSortDragDelegated = '1';

  document.addEventListener('dragstart', e => {
    if (e.target?.closest?.('.bot-group-rail .bot-avatar-btn, .bot-ov-card[data-bot-sortable="1"], .bot-mob-sheet-member[data-bot-sortable="1"]')) {
      e.preventDefault();
    }
  });

  document.addEventListener('click', e => {
    if (_botSortDragState.suppressClickUntil > Date.now()) {
      const hit = e.target?.closest?.('.bot-group-rail .bot-avatar-btn, .bot-ov-card, .bot-mob-sheet-member, [data-bot-mob-grip="1"], [data-bot-ov-grip="1"]');
      _botSortDragState.suppressClickUntil = 0;
      if (hit) {
        e.preventDefault();
        e.stopPropagation();
        e.stopImmediatePropagation?.();
      }
      return;
    }
    if (e.target?.closest?.('[data-bot-mob-grip="1"], [data-bot-ov-grip="1"]')) {
      e.preventDefault();
      e.stopPropagation();
      e.stopImmediatePropagation?.();
    }
  }, true);

  document.addEventListener('pointerdown', e => {
    if (e.button !== 0 || e.metaKey || e.altKey || e.shiftKey) return;
    if (e.ctrlKey && _isBotShortcutMacPlatform()) return;
    if (_hasBotShortcutBlockingModal()) return;

    let surface = '';
    let mode = 'vertical';
    let dragEl = null;
    let listEl = null;
    let hostEl = null;
    let scrollEl = null;
    let immediateGrip = false;

    const railBtn = e.target?.closest?.('.bot-group-rail .bot-group-list .bot-avatar-btn[data-bot-sortable="1"]');
    if (railBtn && !railBtn.classList.contains('is-master')) {
      surface = 'rail';
      mode = 'vertical';
      dragEl = railBtn;
      listEl = railBtn.closest('.bot-group-list');
      hostEl = railBtn.closest('.bot-group-rail') || listEl;
      scrollEl = listEl;
    } else {
      const mobGrip = e.target?.closest?.('.bot-mob-sheet-list [data-bot-mob-grip="1"]');
      if (mobGrip) {
        const mobRow = mobGrip.closest('.bot-mob-sheet-member[data-bot-sortable="1"]');
        if (mobRow) {
          surface = 'mobile';
          mode = 'vertical';
          dragEl = mobRow;
          listEl = mobRow.closest('.bot-mob-sheet-list');
          hostEl = listEl;
          scrollEl = listEl;
          immediateGrip = true;
        }
      } else {
        const ovCard = e.target?.closest?.('.bot-ov-grid .bot-ov-card[data-bot-sortable="1"]');
        if (ovCard && !e.target?.closest?.('.bot-ov-edit-btn, button, a, input, textarea, select')) {
          surface = 'overview';
          mode = 'grid';
          dragEl = ovCard;
          listEl = ovCard.closest('.bot-ov-grid');
          hostEl = listEl;
          scrollEl = ovCard.closest('.bot-v4-stream-scroll') || listEl;
          immediateGrip = Boolean(e.target?.closest?.('[data-bot-ov-grip="1"]'));
        }
      }
    }

    if (!dragEl || !listEl) return;
    const itemSelector = surface === 'rail'
      ? '.bot-avatar-btn[data-bot-sortable="1"]'
      : (surface === 'mobile' ? '.bot-mob-sheet-member[data-bot-sortable="1"]' : '.bot-ov-card[data-bot-sortable="1"]');
    const items = Array.from(listEl.querySelectorAll(itemSelector));
    if (items.length < 2) return;
    const fromIdx = items.indexOf(dragEl);
    if (fromIdx < 0) return;

    const z = _botZoomFactor();
    const startScrollTop = scrollEl ? scrollEl.scrollTop : 0;
    const startScrollLeft = scrollEl ? scrollEl.scrollLeft : 0;
    const slots = items.map(el => {
      const r = _botZoomedRect(el, z);
      const left = r.left + startScrollLeft;
      const right = r.right + startScrollLeft;
      const top = r.top + startScrollTop;
      const bottom = r.bottom + startScrollTop;
      return {
        left,
        right,
        top,
        bottom,
        width: r.width,
        height: r.height,
        centerX: (left + right) / 2,
        centerY: (top + bottom) / 2,
      };
    });

    const st = _botSortDragState;
    _resetBotSortDragState();
    st.candidate = true;
    st.dragging = false;
    st.surface = surface;
    st.mode = mode;
    st.pointerId = e.pointerId;
    st.pointerType = String(e.pointerType || '');
    st.hostEl = hostEl;
    st.listEl = listEl;
    st.scrollEl = scrollEl;
    st.dragEl = dragEl;
    st.items = items;
    st.ids = items.map(el => String(el.dataset.key || '').trim()).filter(Boolean);
    st.slots = slots;
    st.fromIdx = fromIdx;
    st.toIdx = fromIdx;
    st.zoom = z;
    st.startClientX = e.clientX;
    st.startClientY = e.clientY;
    st.lastClientX = e.clientX;
    st.lastClientY = e.clientY;
    st.startScrollTop = startScrollTop;
    st.startScrollLeft = startScrollLeft;

    if (immediateGrip) {
      e.preventDefault();
      _enterBotSortDrag();
      _updateBotSortDragAtClient(e.clientX, e.clientY);
    }
  });

  document.addEventListener('pointermove', e => {
    const st = _botSortDragState;
    if (!st.candidate || e.pointerId !== st.pointerId) return;
    const dx = e.clientX - st.startClientX;
    const dy = e.clientY - st.startClientY;
    if (!st.dragging) {
      const dist = Math.hypot(dx, dy);
      if (st.pointerType === 'touch' && st.surface !== 'mobile') {
        if (Math.abs(dx) > Math.abs(dy) + 4 && dist > 6) {
          _resetBotSortDragState();
          return;
        }
      }
      const threshold = st.mode === 'grid' ? 6 : 5;
      if (dist < threshold) return;
      _enterBotSortDrag();
    }
    if (e.cancelable) e.preventDefault();
    _updateBotSortDragAtClient(e.clientX, e.clientY);
    _syncBotSortAutoScroll();
  }, { passive: false });

  document.addEventListener('pointerup', e => {
    const st = _botSortDragState;
    if (!st.candidate || e.pointerId !== st.pointerId) return;
    _finishBotSortDrag({ cancel: false });
  });

  document.addEventListener('pointercancel', e => {
    const st = _botSortDragState;
    if (!st.candidate || e.pointerId !== st.pointerId) return;
    _finishBotSortDrag({ cancel: true });
  });

  if (typeof window !== 'undefined') {
    window.addEventListener('blur', () => {
      if (_botSortDragState.candidate) _finishBotSortDrag({ cancel: true });
    });
  }

  document.addEventListener('keydown', e => {
    if (e.key === 'Escape' && _botSortDragState.dragging) {
      e.preventDefault();
      e.stopPropagation();
      _finishBotSortDrag({ cancel: true });
      return;
    }
    if (e.altKey && !e.metaKey && !e.ctrlKey && !e.shiftKey && (e.key === 'ArrowUp' || e.key === 'ArrowDown')) {
      const focusedBtn = document.activeElement?.closest?.('.bot-group-rail .bot-group-list .bot-avatar-btn[data-bot-sortable="1"]');
      if (!focusedBtn) return;
      const bid = String(focusedBtn.dataset.key || '').trim();
      const subs = _getBotRailOrderedMembers().filter(m => !m.is_master).map(m => String(m.id));
      const idx = subs.indexOf(bid);
      const targetIdx = e.key === 'ArrowUp' ? idx - 1 : idx + 1;
      if (idx < 0 || targetIdx < 0 || targetIdx >= subs.length) return;
      e.preventDefault();
      e.stopPropagation();
      const nextSubs = subs.slice();
      const [moved] = nextSubs.splice(idx, 1);
      nextSubs.splice(targetIdx, 0, moved);
      hideBotHoverCard(true);
      _commitBotSubOrder(nextSubs).then(() => {
        const selId = typeof CSS !== 'undefined' && CSS.escape ? CSS.escape(bid) : bid;
        document.querySelector(`.bot-group-rail .bot-group-list .bot-avatar-btn[data-key="${selId}"]`)?.focus({ preventScroll: true });
      });
    }
  }, true);
}

function _ensureBotGlobalRailBindings() {
  _bindBotSortDragDelegation();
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
      const onBotPage = typeof page === 'undefined' || page === 'bot' || page === 'today';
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
            const ae = document.activeElement;
            const keepComposerFocus = ae?.id === 'agentInput' || Boolean(ae?.classList?.contains('ctx-agent-input'));
            _dismissBotShortcutPopovers();
            if (!onBotPage || botState.rightMode !== 'chat' || (botState.activeBotId || 'master') !== target.id) {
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
      if (!onBotPage) {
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
  if (typeof document !== 'undefined' && !document.documentElement.dataset.botRailCtxDelegated) {
    document.documentElement.dataset.botRailCtxDelegated = '1';
    document.addEventListener('contextmenu', e => {
      const btn = e.target?.closest?.('.bot-group-rail .bot-avatar-btn[data-key]');
      if (btn) {
        e.preventDefault();
        handleBotCommand('botgroupeditmodal', btn.dataset.key || '', btn);
        return;
      }
      const recentRow = e.target?.closest?.('#botTaskPanel .bot-recent-row');
      if (recentRow) {
        const pinBtn = recentRow.querySelector('.bot-recent-pin-btn[data-key]');
        const itemKey = String(pinBtn?.dataset?.key || '').trim();
        if (itemKey && typeof openItemMenu === 'function') {
          e.preventDefault();
          openItemMenu(itemKey, pinBtn);
        }
        return;
      }
      const matterEl = e.target?.closest?.('#botTaskPanel .bot-matter-row[data-matter], #botTaskPanel .bot-search-item[data-key]');
      if (matterEl) {
        const mid = String(matterEl.dataset.matter || matterEl.dataset.key || '').trim();
        const mat = _findBotMatterById(mid);
        if (mat) {
          e.preventDefault();
          _openBotMatterContextMenu(mat, matterEl, e);
        }
      }
    });
  }
}

if (typeof document !== 'undefined') {
  _ensureBotGlobalRailBindings();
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
  if (typeof syncBotGoalsDom === 'function') {
    syncBotGoalsDom(scope);
  }
  const obCard = scope.querySelector?.('.bot-ob-card');
  if (obCard && !obCard.dataset.botObBound) {
    obCard.dataset.botObBound = '1';
    obCard.addEventListener('input', e => {
      const t = e.target;
      if (!t || !botState.ob) return;
      if (t.id === 'botObApiKey') {
        botState.ob.apiKey = t.value;
        if (botState.ob.error) botState.ob.error = '';
      } else if (t.id === 'botObBaseUrl') {
        botState.ob.baseUrl = t.value;
        if (botState.ob.error) botState.ob.error = '';
      } else if (t.id === 'botObCustomModel') {
        botState.ob.customModel = t.value;
        if (botState.ob.error) botState.ob.error = '';
      }
    });
    obCard.addEventListener('keydown', e => {
      const t = e.target;
      if (!t || e.key !== 'Enter' || e.isComposing) return;
      if (t.id === 'botObApiKey' || t.id === 'botObBaseUrl' || t.id === 'botObCustomModel') {
        e.preventDefault();
        handleBotCommand('botobconnectapi', '', t);
      }
    });
    obCard.addEventListener('change', e => {
      const t = e.target;
      if (!t || !botState.ob) return;
      if (t.id === 'botObModelPicker') {
        const val = String(t.value || '').trim();
        if (val === '__custom__') {
          botState.ob.customModelOpen = true;
          if (typeof render === 'function') render();
          setTimeout(() => document.getElementById('botObCustomModel')?.focus(), 20);
        } else {
          botState.ob.customModelOpen = false;
          botState.ob.model = val;
        }
      }
    });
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
  _ensureBotGlobalRailBindings();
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
  for (const sel of document.querySelectorAll('select[name="research_line"]')) {
    sel.onchange = () => { botState.researchProjectByMatter[sel.id.slice('botResearchProject_'.length)] = sel.value; };
  }
  // Bind richPicker change events for v4 line / cooldown pickers
  const lineSel = document.getElementById('botV4LinePicker');
  if (lineSel && !lineSel.dataset.botBound) {
    lineSel.dataset.botBound = '1';
    lineSel.addEventListener('change', () => {
      _applyBotLineSelection(lineSel.value);
    });
  }
  for (const id of ['botStartPolicyPicker', 'botTextPolicyPicker']) {
    const picker = document.getElementById(id);
    if (!picker || picker.dataset.botBound) continue;
    picker.dataset.botBound = '1';
    picker.addEventListener('change', async () => {
      if (id === 'botStartPolicyPicker') {
        await setBotApprovalMode(picker.value);
        return;
      }
      const patch = {fast_text: picker.value === 'light'};
      try {
        const result = await api('/api/bot/config', patch);
        botState.workspace = {...botState.workspace, config: result.config};
        toast('已更新，下一轮生效');
      } catch (err) {
        toast(err?.message || '保存失败，已还原');
      } finally {
        loadBotWorkspace(true);
      }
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
  const habBotSel = document.getElementById('botHabitBotScopePicker');
  if (habBotSel && !habBotSel.dataset.botBound) {
    habBotSel.dataset.botBound = '1';
    habBotSel.addEventListener('change', () => {
      _botSyncActiveHabitFormFromDom();
      const form = botState.editingHabitId ? botState.editingHabitForm : botState.newHabitForm;
      if (form) {
        form.bot_id = String(habBotSel.value || '');
        form._manualBotScope = true;
      }
    });
  }
  const rulesBotSel = document.getElementById('botRulesTargetBotPicker');
  if (rulesBotSel && !rulesBotSel.dataset.botBound) {
    rulesBotSel.dataset.botBound = '1';
    rulesBotSel.addEventListener('change', async () => {
      const nextBid = String(rulesBotSel.value || 'master').trim() || 'master';
      if (nextBid && nextBid !== botState.activeBotId) {
        botState.activeBotId = nextBid;
        botState.newHabitOpen = false;
        botState.newHabitForm = null;
        botState.editingHabitId = '';
        botState.editingHabitForm = null;
        await ensureBotThread(false, nextBid);
        if (typeof render === 'function') render();
      }
    });
  }
  const quickInput = document.getElementById('botRulesQuickInput');
  if (quickInput && !quickInput.dataset.botBound) {
    quickInput.dataset.botBound = '1';
    quickInput.addEventListener('input', () => {
      const state = _botRulesQuickInput();
      state.value = quickInput.value;
      const button = quickInput.parentElement.querySelector('[data-cmd="botquickparse"]');
      button.disabled = state.pending || !state.value.trim();
    });
  }
  const tipsProject = document.getElementById('botTaskTipsProjectPicker');
  if (tipsProject && !tipsProject.dataset.botBound) {
    tipsProject.dataset.botBound = '1';
    tipsProject.addEventListener('change', () => {
      botState.taskTipsLine = tipsProject.value;
      botState.taskTipsFoldOpen = false;
      botState.expandedTaskTipId = '';
      render();
    });
  }
  const routeEditor = document.querySelector('.bot-routing-editor');
  if (routeEditor && !routeEditor.dataset.botBound) {
    routeEditor.dataset.botBound = '1';
    routeEditor.addEventListener('change', () => {
      const form = botState.routingCorrectionForm;
      if (!form) return;
      form.toLine = routeEditor.querySelector('#botRouteCorrTarget').value;
      form.terms = Array.from(routeEditor.querySelectorAll('[data-route-term]:checked'), input => input.value);
      routeEditor.querySelector('[data-cmd="botroutecorrsave"]').disabled = form.pending || !form.terms.length;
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
  bindRulesKeys('botRulesQuickInput', () => handleBotCommand('botquickparse', '', null), () => handleBotCommand('botquickcancel', '', null));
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

function _ensureBotPageForRailAction() {
  if (typeof closeSettingsQuickMenu === 'function') closeSettingsQuickMenu();
  if (typeof settingsOpen !== 'undefined' && settingsOpen) settingsOpen = false;
  if (typeof page !== 'undefined' && page !== 'bot' && page !== 'today') {
    if (typeof flushActiveNewChatDraft === 'function') flushActiveNewChatDraft();
    if (typeof setCtxMaximized === 'function') setCtxMaximized(false);
    if (typeof officeState !== 'undefined') officeState.theaterOpen = false;
    if (typeof sessionTarget !== 'undefined') sessionTarget = null;
    if (typeof leaveDetail === 'function') leaveDetail();
    if (typeof canvasTask !== 'undefined') canvasTask = null;
    page = 'bot';
  }
}

async function _selectBotMember(key, { focusInput = true } = {}) {
  const wasOffBotPage = typeof page !== 'undefined' && page !== 'bot' && page !== 'today';
  _ensureBotPageForRailAction();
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
  let restoredStaleScope = '';
  let restoredStaleText = '';
  if (botState.pendingRouteChoice) {
    const staleChoice = botState.pendingRouteChoice;
    _clearBotRouteChoiceTimer();
    botState.pendingRouteChoice = null;
    if (!staleChoice.isBotMatterChat && staleChoice.prevBotThread && botState.memberThreads) {
      const staleBid = String(staleChoice.botId || staleChoice.prevBotThread._botMemberId || prevBotId || 'master').trim() || 'master';
      botState.memberThreads[staleBid] = staleChoice.prevBotThread;
    }
    const staleTxt = staleChoice.rawText || staleChoice.prevDraftText || '';
    if (staleChoice.agentScopeKey && staleTxt) {
      restoredStaleScope = staleChoice.agentScopeKey;
      restoredStaleText = staleTxt;
      if (typeof saveAgentScopeDraft === 'function') {
        saveAgentScopeDraft(staleChoice.agentScopeKey, staleTxt);
      }
      if (inpBefore && inpBefore.dataset?.draftScope === staleChoice.agentScopeKey && !String(inpBefore.value || '').trim()) {
        inpBefore.value = staleTxt;
      }
    }
    if (Array.isArray(staleChoice.prevAgentAtts) && staleChoice.prevAgentAtts.length && typeof getComposerAttBucket === 'function') {
      const b = getComposerAttBucket('agent', staleChoice.agentScopeKey);
      b.items = [...staleChoice.prevAgentAtts];
      b.updatedAt = Date.now();
      if (typeof persistComposerAttBuckets === 'function') persistComposerAttBuckets();
    }
    if (Array.isArray(staleChoice.prevCtxItems) && staleChoice.prevCtxItems.length && typeof getComposerCtxBucket === 'function') {
      const cb = getComposerCtxBucket('agent', staleChoice.agentScopeKey);
      cb.items = [...staleChoice.prevCtxItems];
      cb.updatedAt = Date.now();
      if (typeof persistComposerCtxBuckets === 'function') persistComposerCtxBuckets();
    }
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
  const cachedNextTh = botState.memberThreads[nextBotId] || null;
  botState.thread = cachedNextTh;
  botState.threadLoaded = Boolean(cachedNextTh?.id);
  if (typeof activeThread !== 'undefined' && (typeof page === 'undefined' || page === 'bot' || page === 'today')) {
    activeThread = cachedNextTh;
  }
  const dlg = document.getElementById('modal');
  if (dlg?.open && dlg.classList.contains('dialog-bot-profile') && typeof close === 'function') close();
  _botRestoreMemberViewPref(nextBotId, target);
  const lineChanged = String(botState.line || '').trim() !== prevLine;
  _botCloseStreams();
  if (typeof closeTaskEventStream === 'function') closeTaskEventStream();
  if (typeof render === 'function') render();
  if (restoredStaleScope && restoredStaleText && typeof saveAgentScopeDraft === 'function') {
    saveAgentScopeDraft(restoredStaleScope, restoredStaleText);
  }
  const tasks = [ensureBotThread(false, botState.activeBotId)];
  if (lineChanged || (wasOffBotPage && !botState.loaded)) {
    tasks.push(loadBotWorkspace(lineChanged, { keepSelection: true }));
  }
  await Promise.all(tasks);
  if (typeof render === 'function') render();
  if (focusInput) {
    setTimeout(() => document.getElementById('agentInput')?.focus({ preventScroll: true }), 20);
  }
}

function _findBotMatterById(matterId) {
  const mid = String(matterId || '').trim();
  if (!mid) return null;
  const ws = botState.workspace;
  if (ws) {
    const pools = [
      Array.isArray(ws.matters) ? ws.matters : [],
      Array.isArray(ws.archived_matters) ? ws.archived_matters : [],
      Array.isArray(ws.search?.items) ? ws.search.items : [],
    ];
    for (const arr of pools) {
      const hit = arr.find(m => m && m.id === mid);
      if (hit) return hit;
    }
    for (const grp of (Array.isArray(ws.groups) ? ws.groups : [])) {
      const hit = (Array.isArray(grp?.items) ? grp.items : []).find(m => m && m.id === mid);
      if (hit) return hit;
    }
  }
  if (botState.activeDetail?.matter?.id === mid) return botState.activeDetail.matter;
  return null;
}

function _applyBotMatterPinnedAtLocal(matterId, pinnedAt) {
  const mid = String(matterId || '').trim();
  if (!mid) return;
  const ts = Math.max(0, Number(pinnedAt || 0));
  let fp = '';
  const ws = botState.workspace;
  const touch = m => {
    if (m && m.id === mid) {
      m.pinned_at = ts;
      if (!fp && m.source_fingerprint) fp = String(m.source_fingerprint);
    }
  };
  if (ws) {
    for (const arr of [ws.matters, ws.archived_matters, ws.search?.items]) {
      if (Array.isArray(arr)) arr.forEach(touch);
    }
    for (const grp of (Array.isArray(ws.groups) ? ws.groups : [])) {
      if (Array.isArray(grp?.items)) grp.items.forEach(touch);
    }
  }
  if (botState.activeDetail?.matter?.id === mid) {
    botState.activeDetail.matter.pinned_at = ts;
    if (!fp && botState.activeDetail.matter.source_fingerprint) {
      fp = String(botState.activeDetail.matter.source_fingerprint);
    }
  }
  if (fp && (fp.startsWith('task:') || fp.startsWith('cand:')) && typeof data !== 'undefined' && data) {
    const srcId = fp.slice(5).trim();
    if (srcId) {
      const tHit = (Array.isArray(data.tasks) ? data.tasks : []).find(t => t && t.id === srcId);
      if (tHit) tHit.pinned_at = ts;
      const cHit = (Array.isArray(data.candidates) ? data.candidates : []).find(c => c && c.id === srcId);
      if (cHit) cHit.pinned_at = ts;
      if (typeof sessionTaskDetail !== 'undefined' && sessionTaskDetail?.id === srcId) {
        sessionTaskDetail.pinned_at = ts;
      }
    }
  }
}

function syncBotPinFromEntity(kind, entityId, pinnedAt) {
  const cleanKind = String(kind || '').trim().toLowerCase();
  const cleanId = String(entityId || '').trim();
  if (!cleanId || (cleanKind !== 'task' && cleanKind !== 'candidate')) return;
  const ts = Math.max(0, Number(pinnedAt || 0));
  const targetFps = new Set([`task:${cleanId}`, `cand:${cleanId}`]);
  let matched = false;
  const ws = botState.workspace;
  const touch = m => {
    if (m && targetFps.has(String(m.source_fingerprint || ''))) {
      m.pinned_at = ts;
      matched = true;
    }
  };
  if (ws) {
    for (const arr of [ws.matters, ws.archived_matters, ws.search?.items]) {
      if (Array.isArray(arr)) arr.forEach(touch);
    }
    for (const grp of (Array.isArray(ws.groups) ? ws.groups : [])) {
      if (Array.isArray(grp?.items)) grp.items.forEach(touch);
    }
  }
  if (botState.activeDetail?.matter && targetFps.has(String(botState.activeDetail.matter.source_fingerprint || ''))) {
    botState.activeDetail.matter.pinned_at = ts;
    matched = true;
  }
  if (ts > 0 && botState.collapsedGroups?.pinned) {
    botState.collapsedGroups.pinned = false;
  }
  if (matched || ws) {
    loadBotWorkspace(true, { quiet: true, keepSelection: true });
  }
}

function _openBotMatterContextMenu(mat, triggerEl, ev) {
  if (!mat || typeof document === 'undefined') return;
  if (typeof closeItemMenu === 'function') closeItemMenu();
  if (typeof closeOrgMenu === 'function') closeOrgMenu();
  if (typeof closeSessionMenu === 'function') closeSessionMenu();
  if (typeof closeAutopilotMenu === 'function') closeAutopilotMenu();
  if (typeof closeBriefingMenu === 'function') closeBriefingMenu();
  if (typeof closeMsgActionsMenu === 'function') closeMsgActionsMenu();
  if (typeof closeAgentPlusMenu === 'function') closeAgentPlusMenu();
  if (typeof closeOrgViewMenu === 'function') closeOrgViewMenu();
  if (typeof closeOverviewPopover === 'function') closeOverviewPopover();
  if (typeof closeApPicker === 'function') closeApPicker();
  if (typeof hideApTooltip === 'function') hideApTooltip();
  if (typeof hideApPreviewCard === 'function') hideApPreviewCard();

  const isPinned = Number(mat.pinned_at || 0) > 0;
  const pinIcon = (typeof ICONS !== 'undefined' && (isPinned ? ICONS.pinOff : ICONS.pin))
    ? (isPinned ? ICONS.pinOff : ICONS.pin)
    : _botPinIcoSvg(isPinned);
  const copyIcon = (typeof ICONS !== 'undefined' && ICONS.copy) ? ICONS.copy : _botDocIcoSvg();
  const fp = String(mat.source_fingerprint || '').trim();
  const srcId = (fp.startsWith('task:') || fp.startsWith('cand:')) ? fp.slice(5).trim() : '';
  const taskObj = (fp.startsWith('task:') && srcId && typeof data !== 'undefined')
    ? (Array.isArray(data?.tasks) ? data.tasks : []).find(t => t && t.id === srcId)
    : null;
  const candObj = (fp.startsWith('cand:') && srcId && typeof data !== 'undefined')
    ? (Array.isArray(data?.candidates) ? data.candidates : []).find(c => c && c.id === srcId)
    : null;

  const items = [
    `<button type="button" class="ap-org-menu-item" role="menuitem" data-cmd="bottogglepin" data-key="${_botEsc(mat.id)}">${pinIcon}<span>${isPinned ? botUiText('取消置顶') : '置顶任务'}</span></button>`,
  ];
  if (taskObj && typeof ICONS !== 'undefined') {
    items.push(`<button type="button" class="ap-org-menu-item" role="menuitem" data-cmd="renameitem" data-key="task:${_botEsc(taskObj.id)}">${ICONS.compose}<span>重命名任务</span></button>`);
  } else if (candObj && typeof ICONS !== 'undefined') {
    items.push(`<button type="button" class="ap-org-menu-item" role="menuitem" data-cmd="renameitem" data-key="candidate:${_botEsc(candObj.id)}">${ICONS.compose}<span>重命名待确认项</span></button>`);
  }
  items.push(`<button type="button" class="ap-org-menu-item" role="menuitem" data-cmd="botcopymattertitle" data-key="${_botEsc(mat.id)}">${copyIcon}<span>复制标题</span></button>`);
  if (taskObj && ['running', 'queued', 'publishing', 'remote'].includes(taskObj.status) && typeof ICONS !== 'undefined') {
    items.push(`<button type="button" class="ap-org-menu-item is-stop" role="menuitem" data-cmd="stoptask" data-key="${_botEsc(taskObj.id)}">${ICONS.stopCircle}<span>停止执行</span></button>`);
  }

  const menu = document.createElement('div');
  menu.id = 'apItemMenu';
  menu.className = 'ap-org-menu';
  menu.setAttribute('role', 'menu');
  menu.dataset.itemKey = `matter:${mat.id}`;
  menu.innerHTML = items.join('');
  document.body.appendChild(menu);

  const zoom = typeof webZoomFactor === 'function' ? webZoomFactor() : 1;
  const { w: vw, h: vh } = typeof zoomedViewport === 'function'
    ? zoomedViewport()
    : { w: window.innerWidth, h: window.innerHeight };
  const rect = triggerEl ? (typeof zoomedRect === 'function' ? zoomedRect(triggerEl) : triggerEl.getBoundingClientRect()) : { left: 200, bottom: 160 };
  const hasPtr = Boolean(ev && (ev.clientX || ev.clientY));
  const rawX = hasPtr ? (ev.clientX / zoom) : rect.left;
  const rawY = hasPtr ? (ev.clientY / zoom) : rect.bottom;
  const mw = menu.offsetWidth || 176;
  const mh = menu.offsetHeight || 112;
  menu.style.left = `${Math.max(8, Math.min(vw - mw - 8, Math.round(rawX)))}px`;
  menu.style.top = `${Math.max(8, Math.min(vh - mh - 8, Math.round(rawY)))}px`;
}

async function handleBotCommand(cmd, key, el) {
  if (cmd && cmd.startsWith('botob')) {
    const obSt = botState.ob;
    if (cmd === 'botobsimstart') {
      if (typeof closeSettingsModal === 'function') closeSettingsModal();
      else if (typeof settingsOpen !== 'undefined') settingsOpen = false;
      if (typeof closeSettingsQuickMenu === 'function') closeSettingsQuickMenu();
      if (typeof modal !== 'undefined' && modal?.open && typeof close === 'function') close();
      botState.activeBotId = 'master';
      botState.rightMode = 'chat';
      obSt.tab = 'api';
      obSt.userPickedTab = false;
      obSt.ecoProbed = false;
      obSt.ecoProbeBusy = false;
      obSt.simSkillMigrated = false;
      obSt.syncedSkillCount = 0;
      obSt.preset = 'deepseek';
      obSt.model = 'deepseek-chat';
      obSt.customModelOpen = false;
      obSt.baseUrl = '';
      obSt.apiKey = '';
      obSt.simConnectedLabel = '';
      obSt.error = '';
      obSt.pendingAutoSend = null;
      obSt.simMode = 'empty';
      if (typeof page !== 'undefined') page = 'bot';
      if (typeof ensureBotThread === 'function') ensureBotThread(false, 'master');
      if (typeof render === 'function') render();
      return;
    }
    if (cmd === 'botobsimmode') {
      obSt.simMode = key === 'ready' ? 'ready' : 'empty';
      obSt.simConnectedLabel = '';
      obSt.error = '';
      if (typeof render === 'function') render();
      return;
    }
    if (cmd === 'botobsimexit') {
      obSt.simMode = '';
      obSt.simConnectedLabel = '';
      obSt.simSkillMigrated = false;
      obSt.userPickedTab = false;
      obSt.error = '';
      obSt.pendingAutoSend = null;
      if (typeof render === 'function') render();
      return;
    }
    if (cmd === 'botobdismissready') {
      if (obSt.simMode) {
        obSt.simMode = '';
        if (typeof render === 'function') render();
        return;
      }
      if (data?.onboarding) {
        data.onboarding.inline_ready_dismissed = true;
        data.onboarding.completed = true;
      }
      if (typeof render === 'function') render();
      api('/api/onboarding', { completed: true, inline_ready_dismissed: true })
        .then(r => { if (r?.onboarding && data) data.onboarding = r.onboarding; })
        .catch(() => {});
      return;
    }
    if (cmd === 'botobdismissconnected') {
      obSt.justConnectedLabel = '';
      obSt.simConnectedLabel = '';
      if (typeof render === 'function') render();
      return;
    }
    if (cmd === 'botobopensettings') {
      const targetSec = key || 'set-sec-ai';
      if (typeof command === 'function') await command('opensettings', targetSec);
      return;
    }
    if (cmd === 'botobtab') {
      obSt.tab = key === 'local' ? 'local' : 'api';
      obSt.userPickedTab = true;
      obSt.error = '';
      if (typeof render === 'function') render();
      if (obSt.tab === 'local' && !obSt.localProbed) {
        handleBotCommand('botobdetectlocal', '', null);
      }
      return;
    }
    if (cmd === 'botobpreset') {
      const hit = _BOT_OB_PRESETS.find(p => p.key === key) || _BOT_OB_PRESETS[0];
      obSt.preset = hit.key;
      obSt.model = hit.defaultModel;
      obSt.customModelOpen = false;
      obSt.error = '';
      if (!hit.showBaseUrl) obSt.baseUrl = '';
      if (typeof render === 'function') render();
      setTimeout(() => document.getElementById(hit.showBaseUrl && !obSt.baseUrl ? 'botObBaseUrl' : 'botObApiKey')?.focus(), 20);
      return;
    }
    if (cmd === 'botobmoreparams') {
      const hit = _BOT_OB_PRESETS.find(p => p.key === obSt.preset) || _BOT_OB_PRESETS[0];
      if (typeof onboardingUi !== 'undefined') {
        onboardingUi.modelFormOpen = true;
        if (hit.builtinId) {
          onboardingUi.selectedProvider = hit.builtinId;
          onboardingUi.newConnectionDraft = null;
        } else {
          onboardingUi.newConnectionDraft = {
            id: hit.key,
            slug: hit.customSlug || 'gateway',
            label: hit.label,
            protocol: hit.protocol || 'openai',
            base_url: obSt.baseUrl || hit.baseUrl || '',
            default_model: obSt.customModelOpen ? (obSt.customModel || hit.defaultModel) : (obSt.model || hit.defaultModel),
            models: hit.models,
            key_optional: false,
          };
        }
      }
      if (typeof command === 'function') await command('opensettings', 'set-sec-models');
      return;
    }
    if (cmd === 'botoblocalmore') {
      obSt.localShowAll = !obSt.localShowAll;
      if (typeof render === 'function') render();
      return;
    }
    if (cmd === 'botobcustomcli') {
      if (typeof openAgentOnboardModal === 'function') openAgentOnboardModal('scan');
      else if (typeof command === 'function') await command('opensettings', 'set-sec-ai');
      return;
    }
    if (cmd === 'botobsyncskills' || cmd === 'botobmigrateskills') {
      if (typeof runBlockingSkillSyncModal === 'function') {
        const out = await runBlockingSkillSyncModal({ isSim: Boolean(obSt.simMode) });
        if (out) {
          obSt.syncedSkillCount = Number(out.syncedCount || 0);
          if (obSt.simMode) obSt.simSkillMigrated = true;
          if (typeof render === 'function') render();
        }
      }
      return;
    }
    if (cmd === 'botobdetectlocal') {
      if (obSt.detectBusy) return;
      if (obSt.simMode) {
        obSt.detectBusy = true;
        if (typeof render === 'function') render();
        try {
          const [scanRes] = await Promise.all([
            api('/api/providers/agents/custom', { action: 'scan' }).catch(() => null),
            new Promise(r => setTimeout(r, 380)),
          ]);
          if (scanRes) {
            obSt.localModels = Array.isArray(scanRes.local_models) ? scanRes.local_models : [];
            obSt.ecoAgents = Array.isArray(scanRes.agents) ? scanRes.agents : [];
            obSt.localProbed = true;
            obSt.ecoProbed = true;
          }
          const { readyCount } = _collectBotObLocalCandidates({ isSim: true });
          if (typeof toast === 'function') toast(readyCount > 0 ? `✓ 已自动检出 ${readyCount} 项可用本机工具` : '暂未检测到已安装的 CLI 或运行中的本地模型');
        } finally {
          obSt.detectBusy = false;
          if (typeof render === 'function') render();
        }
        return;
      }
      obSt.detectBusy = true;
      obSt.error = '';
      if (typeof render === 'function') render();
      try {
        const [bootRes, scanRes] = await Promise.all([
          api('/api/onboarding', { auto_bootstrap: true, probe_local_models: true }).catch(() => null),
          api('/api/providers/agents/custom', { action: 'scan' }).catch(() => null),
          new Promise(r => setTimeout(r, 380)),
        ]);
        if (bootRes?.state) data = bootRes.state;
        else {
          const fresh = await api('/api/state').catch(() => null);
          if (fresh) data = fresh;
        }
        const list = Array.isArray(scanRes?.local_models)
          ? scanRes.local_models
          : (Array.isArray(bootRes?.local_models) ? bootRes.local_models : []);
        const eco = Array.isArray(scanRes?.agents) ? scanRes.agents : [];
        obSt.localModels = list;
        obSt.ecoAgents = eco;
        obSt.localProbed = true;
        obSt.ecoProbed = true;
        if (typeof onboardingUi !== 'undefined') {
          onboardingUi.scanResult = scanRes || { agents: eco, local_models: list, env_hints: [] };
          onboardingUi.agentsScanned = true;
          onboardingUi.localModelsScanned = true;
        }
        const { labels } = _botObCollectReadyLabels();
        if (labels.length > 0) {
          obSt.justConnectedLabel = labels[0];
          const sent = await _flushBotOnboardingPendingAutoSend();
          if (!sent && typeof toast === 'function') toast(`✓ 已连接本机 ${labels.join('、')}`);
        } else if (typeof toast === 'function') {
          const candidates = _collectBotObLocalCandidates({ isSim: false });
          toast(candidates.readyCount ? `已检测到 ${candidates.readyCount} 项本机工具` : '暂未检测到可用工具');
        }
      } catch (err) {
        obSt.error = String(err?.message || '检测失败，请稍后重试');
      } finally {
        obSt.detectBusy = false;
        if (typeof render === 'function') render();
      }
      return;
    }
    if (cmd === 'botobenablecli' || cmd === 'botobenableallcli') {
      if (obSt.busy || obSt.detectBusy) return;
      if (cmd === 'botobenableallcli' && obSt.ecoProbeBusy) return;
      const { candidateClis, candidateEco } = _collectBotObLocalCandidates({ isSim: Boolean(obSt.simMode) });
      const choices = botOnboardingCliChoices(candidateClis, candidateEco);
      const targets = cmd === 'botobenableallcli' ? choices : choices.filter(c => c.id === key);
      if (!targets.length) return;
      const label = targets.map(c => c.name).join('、');
      if (obSt.simMode) {
        obSt.simConnectedLabel = label;
        if (typeof render === 'function') render();
        return;
      }
      obSt.busy = true;
      obSt.error = '';
      if (typeof render === 'function') render();
      try {
        const enabled_agents = Object.fromEntries(targets.filter(c => !c.slug).map(c => [c.id, true]));
        const detected_presets = targets.filter(c => c.slug).map(c => c.slug);
        const res = await api('/api/providers/cli', { enabled_agents, detected_presets });
        const saved = res?.providers || res?.state?.providers || {};
        const enabled = new Set([...(saved.enabled_cli_agents || []), ...(saved.enabled_custom_agents || [])]);
        if (targets.some(c => !enabled.has(c.id))) throw new Error('部分 CLI 尚未启用，请重新检测');
        if (res?.state) data = res.state;
        const obRes = await api('/api/onboarding', { completed: true }).catch(() => null);
        if (obRes?.onboarding && data) data.onboarding = obRes.onboarding;
        obSt.justConnectedLabel = label;
        const sent = await _flushBotOnboardingPendingAutoSend();
        if (!sent && typeof toast === 'function') toast(`✓ 已启用 ${label}`);
      } catch (err) {
        obSt.error = String(err?.message || '启用失败');
      } finally {
        obSt.busy = false;
        if (typeof render === 'function') render();
      }
      return;
    }
    if (cmd === 'botobconnectlocal') {
      const preset = String(key || '').trim();
      const list = Array.isArray(obSt.localModels) ? obSt.localModels : [];
      const lm = list.find(x => x && x.preset === preset);
      if (!lm || obSt.busy) return;
      if (obSt.simMode) {
        obSt.simConnectedLabel = lm.label || preset;
        if (typeof render === 'function') render();
        if (typeof toast === 'function') toast(`预览演示：已模拟接入 ${lm.label || preset}（未写入真实配置）`);
        return;
      }
      const models = Array.isArray(lm.models) ? lm.models.filter(Boolean) : [];
      const chosenModel = models[0] || 'local-model';
      obSt.busy = true;
      obSt.error = '';
      if (typeof render === 'function') render();
      try {
        const saved = await api('/api/providers/save', {
          create_custom: true,
          slug: preset,
          label: lm.label || preset,
          protocol: 'openai',
          base_url: lm.base_url,
          model: chosenModel,
          pinned_models: models.slice(1, 8),
          key_optional: true,
          enabled: true,
          worker_enabled: true,
          set_active: true,
        });
        if (saved?.state) data = saved.state;
        const obRes = await api('/api/onboarding', { completed: true }).catch(() => null);
        if (obRes?.onboarding && data) data.onboarding = obRes.onboarding;
        obSt.justConnectedLabel = lm.label || preset;
        const sent = await _flushBotOnboardingPendingAutoSend();
        if (!sent && typeof toast === 'function') toast(`✓ 已连接 ${lm.label || preset}`);
      } catch (err) {
        obSt.error = String(err?.message || '接入本地模型失败');
      } finally {
        obSt.busy = false;
        if (typeof render === 'function') render();
      }
      return;
    }
    if (cmd === 'botobconnectapi') {
      if (obSt.busy) return;
      const hit = _BOT_OB_PRESETS.find(p => p.key === obSt.preset) || _BOT_OB_PRESETS[0];
      const keyInp = document.getElementById('botObApiKey');
      const baseInp = document.getElementById('botObBaseUrl');
      const customModInp = document.getElementById('botObCustomModel');
      const selEl = document.getElementById('botObModelPicker');
      const apiKey = String((keyInp ? keyInp.value : obSt.apiKey) || '').trim();
      const baseUrl = String((hit.showBaseUrl ? (baseInp ? baseInp.value : obSt.baseUrl) : hit.baseUrl) || '').trim();
      const rawSelVal = selEl ? String(selEl.value || '').trim() : '';
      const chosenModel = (obSt.customModelOpen || rawSelVal === '__custom__')
        ? String((customModInp ? customModInp.value : obSt.customModel) || '').trim()
        : String(rawSelVal || obSt.model || hit.defaultModel || '').trim();
      obSt.apiKey = apiKey;
      if (hit.showBaseUrl) obSt.baseUrl = baseUrl;
      if (obSt.customModelOpen) obSt.customModel = chosenModel;
      else if (chosenModel) obSt.model = chosenModel;

      if (hit.showBaseUrl && !baseUrl) {
        obSt.error = '请填写自定义接口地址（Base URL）';
        if (typeof render === 'function') render();
        document.getElementById('botObBaseUrl')?.focus();
        return;
      }
      if (!apiKey) {
        obSt.error = `请粘贴 ${hit.label} 的 API Key`;
        if (typeof render === 'function') render();
        document.getElementById('botObApiKey')?.focus();
        return;
      }
      if (!chosenModel) {
        obSt.error = '请选择或输入默认模型 ID';
        if (typeof render === 'function') render();
        document.getElementById('botObCustomModel')?.focus();
        return;
      }
      if (obSt.simMode) {
        obSt.simConnectedLabel = hit.label;
        obSt.apiKey = '';
        obSt.error = '';
        if (typeof render === 'function') render();
        if (typeof toast === 'function') toast(`预览演示：已模拟连接 ${hit.label}（未写入真实配置）`);
        return;
      }

      obSt.busy = true;
      obSt.error = '';
      if (typeof render === 'function') render();
      let savedPid = '';
      let wasCustomCreated = false;
      try {
        const savePayload = hit.builtinId
          ? {
              id: hit.builtinId,
              base_url: baseUrl,
              model: chosenModel,
              api_key: apiKey,
              enabled: true,
              worker_enabled: true,
              set_active: true,
            }
          : {
              create_custom: true,
              slug: hit.customSlug || 'gateway',
              label: hit.label,
              protocol: hit.protocol || 'openai',
              base_url: baseUrl,
              model: chosenModel,
              api_key: apiKey,
              key_optional: false,
              enabled: true,
              worker_enabled: true,
              set_active: true,
            };
        const saved = await api('/api/providers/save', savePayload);
        if (saved?.state) data = saved.state;
        savedPid = hit.builtinId || saved?.providers?.saved_id || saved?.providers?.selected || '';
        wasCustomCreated = !hit.builtinId && Boolean(savedPid);
        if (savedPid) {
          const tested = await api('/api/providers/test', { id: savedPid });
          if (tested?.state) data = tested.state;
        }
        const obRes = await api('/api/onboarding', { completed: true, inline_ready_dismissed: true }).catch(() => null);
        if (obRes?.onboarding && data) data.onboarding = obRes.onboarding;
        obSt.apiKey = '';
        obSt.error = '';
        obSt.justConnectedLabel = hit.label;
        const sent = await _flushBotOnboardingPendingAutoSend();
        if (sent) {
          obSt.justConnectedLabel = '';
        } else if (typeof toast === 'function') {
          toast(`✓ 已连接 ${hit.label}（${chosenModel}）`);
        }
      } catch (err) {
        if (savedPid) {
          try {
            const rollback = wasCustomCreated
              ? await api('/api/providers/delete', { id: savedPid })
              : await api('/api/providers/save', { id: savedPid, enabled: false, worker_enabled: false, set_active: false });
            if (rollback?.state) data = rollback.state;
          } catch {}
        }
        obSt.error = String(err?.message || '连接验证失败，请检查 API Key 或网络');
      } finally {
        obSt.busy = false;
        if (typeof render === 'function') render();
      }
      return;
    }
  }
  if (cmd && cmd.startsWith('botgoal') && typeof handleBotGoalCommand === 'function') {
    const handled = await handleBotGoalCommand(cmd, key, el);
    if (handled) return;
  }
  if (cmd === 'botrailmode') {
    if (typeof closeApPicker === 'function') closeApPicker();
    if (typeof hideApPreviewCard === 'function') hideApPreviewCard();
    if (key === 'recent') {
      const wasRecent = Boolean(typeof taskHistoryOpen !== 'undefined' && taskHistoryOpen) && botState.tab !== 'goals';
      const nextOpen = !wasRecent;
      if (typeof setBotRecentSessionsOpen === 'function') setBotRecentSessionsOpen(nextOpen);
      const needReload = (botState.tab === 'goals' && (!botState.workspace || !Array.isArray(botState.workspace.groups)))
        || botState.tab !== 'all'
        || (Boolean(botState.sub) && botState.sub !== 'all');
      botState.tab = 'all';
      botState.sub = 'all';
      botState._prevMainTab = 'all';
      botState._prevMainSub = 'all';
      if (botState.searchOpen && botState.query) {
        botState.searchOpen = false;
        botState.query = '';
        botState.searchFilter = 'all';
        botState.searchCursor = -1;
        botState.searchLoading = false;
      }
      if (needReload && !nextOpen) await loadBotWorkspace(true, { keepSelection: true });
      else if (typeof render === 'function') render();
      const listEl = document.getElementById('botTaskList');
      if (listEl) listEl.scrollTop = 0;
      return;
    }
    if (typeof setBotRecentSessionsOpen === 'function') setBotRecentSessionsOpen(false);
    if (key === 'goals') {
      botState.tab = 'goals';
      botState.sub = 'all';
      if (typeof render === 'function') render();
    } else {
      const needReload = botState.tab === 'goals' && (!botState.workspace || !Array.isArray(botState.workspace.groups));
      botState.tab = 'all';
      botState.sub = 'all';
      botState._prevMainTab = 'all';
      botState._prevMainSub = 'all';
      if (needReload) await loadBotWorkspace(true, { keepSelection: true });
      else if (typeof render === 'function') render();
    }
    const listEl = document.getElementById('botTaskList');
    if (listEl) listEl.scrollTop = 0;
    return;
  }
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
  if (cmd === 'botinlineconfirmcand') {
    const itemId = String(key || '').trim();
    if (!itemId) return;
    if (_botInlineConfirmingIds.has(itemId)) return;
    const allCands = (typeof data !== 'undefined' && Array.isArray(data?.candidates)) ? data.candidates : [];
    const cand = allCands.find(x => x && x.id === itemId);
    if (!cand) {
      const existsTask = (typeof data !== 'undefined' && Array.isArray(data?.tasks)) && data.tasks.some(x => x && x.id === itemId);
      if (existsTask) {
        if (typeof render === 'function') render({ quietPoll: true, suppressChatAutoFollow: true });
        if (typeof loadBotWorkspace === 'function') await loadBotWorkspace(true, { keepSelection: true, fresh: true, quiet: true });
        if (typeof toast === 'function') toast('该任务已在推进中');
        return;
      }
      if (typeof toast === 'function') toast('草案已失效或已移除');
      return;
    }
    if (cand.flow !== 'archive' && typeof ensureAgentReadyForAction === 'function') {
      if (!ensureAgentReadyForAction('确认并派工前，请先开启至少 1 个本机 Agent', () => handleBotCommand('botinlineconfirmcand', itemId, el))) return;
    }
    _botInlineConfirmingIds.add(itemId);
    if (el && el.isConnected) {
      el.disabled = true;
      el.classList.add('is-busy');
      el.setAttribute('aria-busy', 'true');
      el.textContent = '启动中…';
    }
    const ver = Number(el?.dataset?.ver ?? cand.version ?? 1);
    const curBid = String(botState.activeBotId || 'master').trim() || 'master';
    const findScrollEl = sKey => {
      if (typeof document === 'undefined') return null;
      if (sKey) {
        const hit = Array.from(document.querySelectorAll('.bot-v4-stream-scroll[data-chat-scroll="1"]'))
          .find(node => (node.dataset?.chatScrollKey || '') === sKey);
        if (hit) return hit;
      }
      return _getBotChatScrollEl(curBid);
    };
    const scBefore = el?.closest?.('.bot-v4-stream-scroll[data-chat-scroll="1"]') || _getBotChatScrollEl(curBid);
    const scrollKey = String(scBefore?.dataset?.chatScrollKey || '');
    const prevScrollTop = scBefore ? scBefore.scrollTop : null;
    const restoreScroll = () => {
      if (prevScrollTop === null) return;
      const scAfter = findScrollEl(scrollKey);
      if (scAfter) {
        if (typeof _markChatProgrammaticScroll === 'function') {
          _markChatProgrammaticScroll(180, { el: scAfter, top: prevScrollTop, toBottom: false });
        }
        scAfter.scrollTop = prevScrollTop;
      }
    };
    const syncInlineHistoryCard = () => {
      if (typeof _getBotHistoryState !== 'function') return;
      const hist = _getBotHistoryState(curBid);
      const pages = Array.isArray(hist?.pages) ? hist.pages : [];
      for (const pg of pages) {
        for (const msg of (Array.isArray(pg?.messages) ? pg.messages : [])) {
          for (const c of (Array.isArray(msg?.cards) ? msg.cards : [])) {
            if (c && c.kind === 'candidate' && c.id === itemId) {
              c.kind = 'task';
            }
          }
        }
      }
    };
    try {
      await api('/api/confirm', { items: [{ id: itemId, version: ver }] });
      const freshState = await api('/api/state');
      if (freshState) data = freshState;
      _botInlineConfirmingIds.delete(itemId);
      syncInlineHistoryCard();
      if (typeof render === 'function') render({ quietPoll: true, suppressChatAutoFollow: true });
      restoreScroll();
      if (typeof ensureBotThread === 'function') {
        await ensureBotThread(true, curBid);
        restoreScroll();
      }
      if (typeof loadBotWorkspace === 'function') {
        await loadBotWorkspace(true, { keepSelection: true, fresh: true, quiet: true });
        restoreScroll();
      }
      if (typeof bumpTaskIslandSnapshotCache === 'function') bumpTaskIslandSnapshotCache();
      if (typeof renderAppTitlebar === 'function') renderAppTitlebar();
      if (typeof toast === 'function') toast('已确认启动');
    } catch (err) {
      _botInlineConfirmingIds.delete(itemId);
      try {
        const freshState = await api('/api/state');
        if (freshState) data = freshState;
      } catch {}
      const inTasks = Array.isArray(data?.tasks) && data.tasks.some(x => x && x.id === itemId);
      const inCands = Array.isArray(data?.candidates) && data.candidates.some(x => x && x.id === itemId);
      if (inTasks) syncInlineHistoryCard();
      if (typeof render === 'function') render({ quietPoll: true, suppressChatAutoFollow: true });
      restoreScroll();
      if (inTasks && typeof ensureBotThread === 'function') {
        await ensureBotThread(true, curBid);
        restoreScroll();
      }
      if (typeof loadBotWorkspace === 'function') {
        await loadBotWorkspace(true, { keepSelection: true, fresh: true, quiet: true });
        restoreScroll();
      }
      if (typeof bumpTaskIslandSnapshotCache === 'function') bumpTaskIslandSnapshotCache();
      if (typeof renderAppTitlebar === 'function') renderAppTitlebar();
      if (inTasks) {
        if (typeof toast === 'function') toast('该任务已确认启动');
      } else if (err?.status === 409 || String(err?.message || '').includes('候选已变化')) {
        if (typeof toast === 'function') toast(inCands ? '草案已更新，请核对后重试' : '草案已失效或已移除');
      } else if (typeof toast === 'function') {
        toast(err?.message || '确认启动失败');
      }
    } finally {
      _botInlineConfirmingIds.delete(itemId);
    }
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
  if (cmd === 'botmobswitcher') {
    botState.mobileMoreOpen = false;
    botState.mobileRailOpen = false;
    botState.mobileSwitcherOpen = !botState.mobileSwitcherOpen;
    if (typeof render === 'function') render();
    return;
  }
  if (cmd === 'botmobmore') {
    botState.mobileSwitcherOpen = false;
    botState.mobileRailOpen = false;
    botState.mobileMoreOpen = !botState.mobileMoreOpen;
    if (typeof render === 'function') render();
    return;
  }
  if (cmd === 'botmobsheetclose') {
    botState.mobileSwitcherOpen = false;
    botState.mobileMoreOpen = false;
    if (typeof render === 'function') render();
    return;
  }
  if (cmd === 'botselectmember') {
    botState.mobileSwitcherOpen = false;
    botState.mobileMoreOpen = false;
    await _selectBotMember(key, { focusInput: !(_botIsNarrow()) });
    return;
  }
  if (cmd === 'botgrouptoggleoverview') {
    const wasOffBotPage = typeof page !== 'undefined' && page !== 'bot' && page !== 'today';
    _ensureBotPageForRailAction();
    botState.mobileRailOpen = false;
    botState.mobileSwitcherOpen = false;
    botState.mobileMoreOpen = false;
    if (!wasOffBotPage && botState.rightMode === 'overview') {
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
      if (_goalPanelMode()) botGoalsState.panelOpen=nextOpen;
      else botState.rightPanelOpen = nextOpen;
    }
    if (typeof render === 'function') render();
    return;
  }
  if (cmd === 'botgroupscope') {
    const sc = String(key || 'all') === 'current' ? 'current' : 'all';
    const member = _getActiveBotMember();
    const wasBound = _botRailBoundLine(member);
    const prevLine = botState.line;
    botState.rightScope = sc;
    const bound = _botRailBoundLine(member, sc);
    if (wasBound || bound) botState.line = bound;
    _botSaveMemberViewPref(botState.activeBotId);
    const picker = document.querySelector('#apPopover[data-for-select="botV4LinePicker"]');
    if (prevLine !== botState.line) {
      await loadBotWorkspace(true, { keepSelection: true });
      if (botState.rightScope !== sc || botState.activeBotId !== member.id) return;
    }
    // richPicker keeps an open list separate from the select. Rebuild it
    // too, including the selected project and per-owner badges.
    const refreshPicker = picker?.isConnected;
    if (refreshPicker) closeApPicker();
    if (typeof render === 'function') render();
    if (refreshPicker) {
      openApPicker(document.querySelector('[data-picker-trigger="botV4LinePicker"]'));
      document.querySelector(`#apPopover [data-cmd="botgroupscope"][data-key="${sc}"]`)?.focus({ preventScroll: true });
    }
    return;
  }
  if (cmd === 'botgroupopenmodal') {
    _ensureBotPageForRailAction();
    botState.mobileSwitcherOpen = false;
    botState.mobileMoreOpen = false;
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
    if (!target) return;
    const hadMobileSheet = botState.mobileSwitcherOpen || botState.mobileMoreOpen;
    botState.mobileSwitcherOpen = false;
    botState.mobileMoreOpen = false;
    if (hadMobileSheet && typeof render === 'function') render();
    _openBotProfileModal(target.id);
    return;
  }
  if (cmd === 'botgroupeditmodal') {
    _ensureBotPageForRailAction();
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
        const prevBinding = _botRailBoundLine(_getActiveBotMember());
        if (res?.bot_group) _applyBotGroupUpdate(res.bot_group);
        const nextBinding = _botRailBoundLine(_getActiveBotMember());
        if (prevBinding !== nextBinding) {
          botState.line = nextBinding;
          loadBotWorkspace(true, { keepSelection: true });
        }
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
        botState.rightScope = 'auto';
      }
      if (typeof toast === 'function') toast('已移除该 Bot');
      if (typeof render === 'function') render();
    } catch (err) {
      if (typeof toast === 'function') toast(err?.message || '移除 Bot 失败');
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
      if (typeof render === 'function') render();
    } catch (err) {
      if (typeof toast === 'function') toast(err?.message || '删除 P0 上下文失败');
    }
    return;
  }

  if (cmd === 'botv4tab') {
    const nextTab = String(key || 'all');
    if (nextTab === 'info' && botState.tab !== 'info') {
      botState._prevMainTab = botState.tab || 'all';
      botState._prevMainSub = botState.sub || 'all';
    } else if (nextTab !== 'info') {
      if (typeof setBotRecentSessionsOpen === 'function') setBotRecentSessionsOpen(false);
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
    const wasRecent = Boolean(typeof taskHistoryOpen !== 'undefined' && taskHistoryOpen);
    if (typeof setBotRecentSessionsOpen === 'function') setBotRecentSessionsOpen(false);
    botState.tab = 'all';
    botState.sub = 'all';
    botState._prevMainTab = 'all';
    botState._prevMainSub = 'all';
    if (wasRecent && typeof render === 'function') render();
    await loadBotWorkspace(true, { keepSelection: true });
    const listEl = document.getElementById('botTaskList');
    if (listEl) listEl.scrollTop = 0;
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
    const activeBot = _getActiveBotMember();
    const filterByBotOwner = _botRailScope(activeBot) === 'current' && Boolean(activeBot?.id);
    const activeOwnerBotId = filterByBotOwner ? (activeBot.is_master ? 'master' : String(activeBot.id || 'master')) : '';
    const rawCounts = botState.workspace?.counts || {};
    const counts = filterByBotOwner
      ? _computeScopedMatterCounts(
          (Array.isArray(botState.workspace?.matters) ? botState.workspace.matters : []).filter(m => _isCurrentBotRailItem(m, activeBot)),
          (Array.isArray(botState.workspace?.archived_matters) ? botState.workspace.archived_matters : []).filter(m => _isCurrentBotRailItem(m, activeBot))
        )
      : rawCounts;
    const isRecentOpen = Boolean(typeof taskHistoryOpen !== 'undefined' && taskHistoryOpen) && botState.tab !== 'info';
    const curTab = botState.tab === 'info' ? '' : String(botState.tab || 'all');
    const curSub = botState.tab === 'info' ? '' : String(botState.sub || 'all');
    const { primaryOpts, subCandidates } = _buildBotFilterMenuOptions(counts, curTab, curSub);
    const recentCount = typeof collectRecentSessionItems === 'function'
      ? collectRecentSessionItems({ scopeLine: botState.line, botLine: '', ownerBotId: activeOwnerBotId }).all.length
      : 0;
    const checkSvg = (typeof ICONS !== 'undefined' && ICONS.check) ? ICONS.check : '✓';
    const renderFilterOpt = opt => {
      const isSel = opt.tab === 'recent'
        ? isRecentOpen
        : (!isRecentOpen && (opt.sub === 'all'
          ? (curTab === opt.tab && (!curSub || curSub === 'all'))
          : (curSub === opt.sub)));
      const toneCls = opt.tone ? ` tone-${opt.tone}` : '';
      return `<button type="button" class="ap-popover-opt${toneCls}${isSel ? ' is-selected is-highlighted' : ''}" role="option" aria-selected="${isSel ? 'true' : 'false'}" data-filter-tab="${_botEsc(opt.tab)}" data-filter-sub="${_botEsc(opt.sub)}">
        <span class="ap-opt-main"><span class="ap-opt-top"><span class="ap-opt-title">${_botEsc(opt.label)}</span><span class="ap-opt-badge tone-neutral">${opt.count}</span></span></span>
        <span class="ap-opt-check" aria-hidden="true">${isSel ? checkSvg : ''}</span>
      </button>`;
    };
    const subBlockHtml = subCandidates.length
      ? `<div class="ap-popover-sep" role="separator"></div>${subCandidates.map(renderFilterOpt).join('')}`
      : '';
    const recentBlockHtml = `<div class="ap-popover-sep" role="separator"></div>${renderFilterOpt({ tab: 'recent', sub: 'all', label: '最近会话', count: recentCount, tone: '' })}`;
    const dark = typeof isPickerDarkContext === 'function' ? isPickerDarkContext(el) : true;
    const pop = document.createElement('div');
    pop.id = 'apPopover';
    pop.className = `ap-popover ${dark ? 'is-dark' : 'is-light'} is-dense bot-v4-filter-pop`;
    pop.setAttribute('role', 'listbox');
    pop.setAttribute('aria-label', '筛选任务');
    pop.dataset.botV4Filter = '1';
    pop.innerHTML = `<div class="ap-popover-head">筛选任务</div><div class="ap-popover-list">${primaryOpts.map(renderFilterOpt).join('')}${subBlockHtml}${recentBlockHtml}</div>`;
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
      const wasSelected = opt.getAttribute('aria-selected') === 'true';
      let nextTab = String(opt.dataset.filterTab || 'all');
      let nextSub = String(opt.dataset.filterSub || 'all');
      if (wasSelected && (nextTab !== 'all' || (nextSub && nextSub !== 'all'))) {
        nextTab = 'all';
        nextSub = 'all';
      }
      if (typeof closeApPicker === 'function') closeApPicker();
      else pop.remove();
      if (nextTab === 'recent') {
        if (typeof setBotRecentSessionsOpen === 'function') setBotRecentSessionsOpen(true);
        const needReload = botState.tab !== 'all' || (Boolean(botState.sub) && botState.sub !== 'all');
        botState.tab = 'all';
        botState.sub = 'all';
        botState._prevMainTab = 'all';
        botState._prevMainSub = 'all';
        if (botState.searchOpen && botState.query) {
          botState.searchOpen = false;
          botState.query = '';
          botState.searchFilter = 'all';
          botState.searchCursor = -1;
          botState.searchLoading = false;
        }
        if (needReload) await loadBotWorkspace(true, { keepSelection: true });
        else if (typeof render === 'function') render();
        const listEl = document.getElementById('botTaskList');
        if (listEl) listEl.scrollTop = 0;
        return;
      }
      const wasRecent = Boolean(typeof taskHistoryOpen !== 'undefined' && taskHistoryOpen);
      if (typeof setBotRecentSessionsOpen === 'function') setBotRecentSessionsOpen(false);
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
      if (typeof render === 'function') render();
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
    botState.mobileSwitcherOpen = false;
    botState.mobileMoreOpen = false;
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
        if ((botState.activeBotId || 'master') === bid) {
          botState.thread = th;
          botState.threadLoaded = true;
          if (typeof activeThread !== 'undefined' && (typeof page === 'undefined' || page === 'bot' || page === 'today') && botState.rightMode === 'chat' && !botState.activeDetail?.thread?.id) {
            activeThread = th;
          }
        }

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
  if (cmd === 'botackallverify' || cmd === 'botackallrecent') {
    const verify = cmd === 'botackallverify';
    try {
      const revisions = JSON.parse(el?.dataset.revisions || '{}');
      if (!Object.keys(revisions).length) return;
      const res = await api('/api/bot/v4/verify/ack-all', {
        line: botState.line || '', scope: verify ? 'verify' : 'recent_done', revisions,
      });
      const count = Number(res?.acked || 0);
      if (typeof toast === 'function') toast(verify ? `已验收 ${count} 项交付` : `已归档 ${count} 项近期完成`);
      if (res?.acked_ids?.includes(botState.activeDetail?.matter?.id)) {
        botState.selectedMatterId = '';
        botState.activeDetail = null;
        botState.rightMode = 'chat';
      }
      await loadBotWorkspace(true);
      if (typeof refresh === 'function') await refresh(true);
    } catch (err) {
      if (typeof toast === 'function') toast(err?.message || (verify ? '批量验收失败' : '批量归档失败'));
    }
    return;
  }
  if (cmd === 'botmobrail') {
    botState.mobileSwitcherOpen = false;
    botState.mobileMoreOpen = false;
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
    _ensureBotPageForRailAction();
    if (typeof closeAgentPlusMenu === 'function') closeAgentPlusMenu();
    const dlg = typeof document !== 'undefined' ? document.getElementById('modal') : null;
    if (dlg?.open && typeof close === 'function') close();
    const targetBid = String(el?.dataset?.bot || '').trim();
    if (targetBid && targetBid !== botState.activeBotId) {
      botState.activeBotId = targetBid;
    }
    const nextTab = key || (botState.rightMode === 'rules' ? botState.rulesTab : 'bot');
    _setBotRulesTab(nextTab);
    botState.rightMode = 'rules';
    botState.mobileRailOpen = false;
    botState.mobileSwitcherOpen = false;
    botState.mobileMoreOpen = false;
    _botCloseStreams();
    await loadBotWorkspace(true);
    if (typeof render === 'function') render();
    return;
  }
  if (cmd === 'botrulestab') {
    if (_setBotRulesTab(key) && typeof render === 'function') render();
    return;
  }
  if (cmd === 'botmemfold') {
    botState.botMemoryFoldOpen = !botState.botMemoryFoldOpen;
    if (typeof render === 'function') render();
    return;
  }
  if (cmd === 'bottasktipsfold') {
    botState.taskTipsFoldOpen = !botState.taskTipsFoldOpen;
    if (typeof render === 'function') render();
    return;
  }
  if (cmd === 'botroutingrulesfold') {
    botState.routingRulesExpanded = !botState.routingRulesExpanded;
    if (!botState.routingRulesExpanded) botState.routingCorrectionForm = null;
    render();
    return;
  }
  if (cmd === 'bottasktipdetail') {
    const id = el?.dataset?.id || '';
    botState.expandedTaskTipId = botState.expandedTaskTipId === id ? '' : id;
    render();
    return;
  }
  if (cmd === 'botroutecorredit') {
    const correction = botState.workspace?.routing_corrections?.find(rc => rc.id === el?.dataset?.id);
    if (!correction) return;
    const terms = [...new Set([...(correction.terms || []), ...(correction.editable_terms || [])])];
    botState.routingCorrectionForm = {
      id: correction.id, toLine: correction.to_line, revision: correction.revision ?? 0,
      originalTerms: terms, terms, pending: false,
    };
    render();
    document.querySelector('.bot-routing-editor [data-route-term]')?.focus();
    return;
  }
  if (cmd === 'botroutecorrcancel') {
    const id = botState.routingCorrectionForm?.id;
    botState.routingCorrectionForm = null;
    render();
    Array.from(document.querySelectorAll('[data-cmd="botroutecorredit"]')).find(btn => btn.dataset.id === id)?.focus();
    return;
  }
  if (cmd === 'botroutecorrsave') {
    const form = botState.routingCorrectionForm;
    if (!form || form.pending || !form.terms.length) return;
    form.pending = true;
    el.disabled = true;
    try {
      await api(`/api/bot/routing-corrections/${encodeURIComponent(form.id)}`, {
        to_line: form.toLine, terms: form.terms, revision: form.revision,
      }, { method: 'PATCH' });
      if (botState.routingCorrectionForm === form) botState.routingCorrectionForm = null;
      toast('已更新项目纠偏');
      await loadBotWorkspace(true);
    } catch (err) {
      toast(err?.message || '保存项目纠偏失败');
    } finally {
      form.pending = false;
      render();
    }
    return;
  }
  if (cmd === 'botroutecorrdel') {
    const cid = String(el?.dataset?.id || key || '').trim();
    if (!cid) return;
    try {
      const result = await api(`/api/bot/routing-corrections/${encodeURIComponent(cid)}`, undefined, { method: 'DELETE' });
      if (botState.routingCorrectionForm?.id === cid) botState.routingCorrectionForm = null;
      if (typeof toast === 'function') toast(result.deleted ? '已移除该条项目路由纠偏' : '该条项目路由纠偏已不存在');
      await loadBotWorkspace(true);
    } catch (err) {
      if (typeof toast === 'function') toast(err?.message || '移除路由纠偏失败');
    }
    return;
  }
  if (cmd === 'bottasktipdisable') {
    const tid = String(el?.dataset?.id || key || '').trim();
    if (!tid) return;
    try {
      await api(`/api/bot/task-tips/${encodeURIComponent(tid)}/disable`, {});
      if (typeof toast === 'function') toast('已停用该条返工检查项');
      await loadBotWorkspace(true);
    } catch (err) {
      if (typeof toast === 'function') toast(err?.message || '停用检查项失败');
    }
    return;
  }
  if (cmd === 'bottogglegrp') {
    const gid = String(key || '').trim();
    if (!gid || gid === 'digest') return;
    if (botState.collapsedGroups[gid]) delete botState.collapsedGroups[gid];
    else botState.collapsedGroups[gid] = true;
    _writeBotRailGroupPrefs();
    if (typeof render === 'function') render();
    return;
  }
  if (cmd === 'bottogglecompleted') {
    botState.completedOpen = !botState.completedOpen;
    if (!botState.completedOpen) botState.completedShowAll = false;
    _writeBotRailGroupPrefs();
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
        <span class="ap-opt-main"><span class="ap-opt-top"><span class="ap-opt-title">${_botEsc(lname)}</span>${isDef ? `<span class="ap-opt-badge tone-neutral">${botUiText('默认')}</span>` : ''}</span></span>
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
      const icoKey = _botWorklineIconKey(ln);
      const leadHtml = (typeof apLeadHtml === 'function')
        ? apLeadHtml(icoKey, '', '')
        : ((typeof ICONS !== 'undefined' && ICONS[icoKey]) ? `<span class="ap-opt-lead">${ICONS[icoKey]}</span>` : '');
      return `<button type="button" class="ap-popover-opt${isSel ? ' is-selected is-highlighted' : ''}" role="option" aria-selected="${isSel ? 'true' : 'false'}" data-value="${_botEsc(lid)}">
        ${leadHtml}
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
            if (botState.memberThreads) botState.memberThreads[curBotId] = nextTh;
            if ((botState.activeBotId || 'master') === curBotId) {
              botState.thread = nextTh;
            }
          }
          if (typeof activeThread !== 'undefined' && activeThread?.id === res.thread.id && (botState.activeBotId || 'master') === curBotId) {
            activeThread = nextTh;
          }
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
        toast('当前工作线未找到该任务卡片，可打开完整会话');
        return;
      }
      const detail = await loadBotMatterDetail(found.matter.id, found.nodeId || '', true, {
        acceptDetail: det => isCurrent() && ['todo', 'tracking', 'info', 'archived'].includes(det?.matter?.bucket),
      });
      if (!detail) {
        if (isCurrent() && seq + 1 === _botDetailSeq) toast('任务暂不可用，可打开完整会话');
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
        botState.collapsedGroups[detail.matter.sub_bucket === 'verify' ? 'recent_done' : detail.matter.sub_bucket] = false;
      }
      botState.query = '';
      botState.searchOpen = false;
      botState.mobileRailOpen = false;
      await loadBotWorkspace(true, { keepSelection: true });
    } catch (err) {
      if (isCurrent() && seq === _botDetailSeq) toast(err?.message || '加载任务失败');
    }
    return;
  }
  if (cmd === 'botquickpulse') {
    const pulseTxt = String(el?.dataset?.pulse || key || '').trim();
    const workspaceAction = el?.dataset?.workspaceAction;
    if (!pulseTxt || !workspaceAction || typeof sendAgentMessage !== 'function') return;
    await sendAgentMessage(pulseTxt, { isBot: true, instantPulse: true, workspaceAction });
    return;
  }
  if (cmd === 'botpulseescalate') {
    const escPrompt = String(el?.dataset?.prompt || '').trim();
    if (!escPrompt || typeof sendAgentMessage !== 'function') return;
    await sendAgentMessage('请把以下问题起草为待确认的项目任务：\n' + escPrompt, { isBot: true, fromButton: true });
    return;
  }
  if (cmd === 'botpulseline') {
    const targetLid = String(el?.dataset?.line || key || '').trim();
    if (!targetLid) return;
    botState.line = targetLid;
    botState.completedShowAll = false;
    botState.softLinePrefDismissed = false;
    const curActiveBot = _getActiveBotMember();
    const curBoundLine = (curActiveBot && !curActiveBot.is_master && curActiveBot.line) ? String(curActiveBot.line).trim() : '';
    botState.dispatchLine = curBoundLine || targetLid;
    _botSaveMemberViewPref(botState.activeBotId);
    const pickerEl = document.getElementById('botV4LinePicker');
    if (pickerEl) {
      pickerEl.value = targetLid;
      if (typeof syncApPickerButton === 'function') syncApPickerButton(pickerEl);
    }
    await loadBotWorkspace(true, { keepSelection: true });
    if (typeof toast === 'function') toast(`已聚焦项目「${_botLineNameById(targetLid) || targetLid}」`);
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
    if (mat && mat.sub_bucket === 'recent_done') {
      mat.is_seen = true;
      const fpSel = String(mat.source_fingerprint || '');
      if (fpSel.startsWith('task:')) {
        const tidSel = fpSel.slice(5).trim();
        if (tidSel && typeof autoAckDeliveredTask === 'function') {
          autoAckDeliveredTask(tidSel);
        }
      }
    }
    _freezeExpandedMatterBeforeSwitch(botState.selectedMatterId);
    if (hasTree) {
      botState.expandedMatterTrees[mid] = true;
    }
    await loadBotMatterDetail(mid, '', false);
    return;
  }
  if (cmd === 'bottogglepin') {
    if (typeof closeItemMenu === 'function') closeItemMenu();
    if (typeof hideApTooltip === 'function') hideApTooltip();
    if (typeof hideApPreviewCard === 'function') hideApPreviewCard();
    const mid = String(key || el?.dataset?.matter || '').trim();
    if (!mid) return;
    const mat = _findBotMatterById(mid);
    const willPin = !(Number(mat?.pinned_at || 0) > 0);
    const optimisticTs = willPin ? Math.floor(Date.now() / 1000) : 0;
    _applyBotMatterPinnedAtLocal(mid, optimisticTs);
    if (willPin && botState.collapsedGroups?.pinned) {
      botState.collapsedGroups.pinned = false;
    }
    if (typeof render === 'function') render();
    try {
      const res = await api('/api/pin', { kind: 'matter', id: mid, pinned: willPin });
      if (res?.state && typeof data !== 'undefined') data = res.state;
      _applyBotMatterPinnedAtLocal(mid, Number(res?.pinned_at || 0));
      if (typeof render === 'function') render();
      loadBotWorkspace(true, { quiet: true, keepSelection: true });
      if (typeof toast === 'function') toast(willPin ? '已置顶任务' : '已取消置顶');
    } catch (err) {
      _applyBotMatterPinnedAtLocal(mid, willPin ? 0 : (Number(mat?.pinned_at || 0) || Math.floor(Date.now() / 1000)));
      if (typeof render === 'function') render();
      if (typeof toast === 'function') toast(err?.message || '置顶操作失败');
    }
    return;
  }
  if (cmd === 'botcopymattertitle') {
    if (typeof closeItemMenu === 'function') closeItemMenu();
    const mid = String(key || '').trim();
    const mat = _findBotMatterById(mid);
    const txt = String(mat ? _botMatterDisplayTitle(mat) : '').trim();
    if (!txt) return;
    try { await navigator.clipboard.writeText(txt); } catch (_) {}
    if (typeof toast === 'function') toast('已复制标题');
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
    await loadBotMatterDetail(mid, '', false, { openPanorama: true });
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
  if (cmd === 'bottogglebgtray') {
    botState.bgTrayOpen = !botState.bgTrayOpen;
    if (typeof render === 'function') render();
    return;
  }
  if (cmd === 'botbgopentask' || cmd === 'botbgopendm') {
    const tid = el?.dataset?.key || el?.dataset?.task || '';
    const mid = el?.dataset?.matter || '';
    botState.bgTrayOpen = false;
    if (tid) {
      botState.selectedTaskId = tid;
      botState.selectedTaskKind = 'task';
      if (mid) botState.selectedMatterId = mid;
      botState.rightMode = 'task';
      if (mid) await loadBotMatterDetail(mid, '', true);
      if (typeof fetchSessionTaskDetail === 'function') await fetchSessionTaskDetail(tid);
      if (typeof render === 'function') render();
    } else if (mid) {
      await handleBotCommand('botselectmatter', mid, el);
    }
    return;
  }
  if (cmd === 'botstoptask') {
    const tid = el?.dataset?.key || '';
    const liveObj = (typeof data !== 'undefined' && Array.isArray(data?.tasks)) ? data.tasks.find(x => x && x.id === tid) : null;
    const rev = Number(el?.dataset?.rev || liveObj?.revision || 0) || undefined;
    if (!tid) return;
    if (el) el.disabled = true;
    try {
      await api('/api/task/action', { id: tid, action: 'stop', revision: rev });
      if (typeof toast === 'function') toast('已停止任务（关联常驻进程保持运行）');
      if (typeof refresh === 'function') await refresh(true);
      await loadBotWorkspace(true, { keepSelection: true });
      if (botState.selectedMatterId) await loadBotMatterDetail(botState.selectedMatterId, botState.selectedNodeId, true);
    } catch (err) {
      if (el) el.disabled = false;
      if (typeof toast === 'function') toast(err?.message || '停止任务失败');
    }
    return;
  }
  if (cmd === 'botrowstoptask') {
    const mid = el?.dataset?.matter || '';
    const tid = el?.dataset?.task || '';
    if (el) el.disabled = true;
    try {
      if (tid) {
        const liveObj = (typeof data !== 'undefined' && Array.isArray(data?.tasks)) ? data.tasks.find(x => x && x.id === tid) : null;
        await api('/api/task/action', { id: tid, action: 'stop', revision: Number(liveObj?.revision || 0) || undefined });
      } else if (mid) {
        const det = await api(`/api/bot/matters/${encodeURIComponent(mid)}`);
        const activeNodes = (det?.graph?.nodes || []).filter(n => n && n.status === 'running');
        for (const n of activeNodes) {
          await api(`/api/bot/matters/${encodeURIComponent(mid)}/nodes/${encodeURIComponent(n.id)}/control`, { op: 'pause', note: '已手动停止' });
        }
      }
      if (typeof toast === 'function') toast('已停止任务（关联常驻进程保持运行）');
      if (typeof refresh === 'function') await refresh(true);
      await loadBotWorkspace(true, { keepSelection: true });
      if (botState.selectedMatterId) await loadBotMatterDetail(botState.selectedMatterId, botState.selectedNodeId, true);
    } catch (err) {
      if (el) el.disabled = false;
      if (typeof toast === 'function') toast(err?.message || '停止任务失败');
    }
    return;
  }
  if (cmd === 'botstopcarddaemons') {
    const tid = el?.dataset?.key || '';
    if (!tid) return;
    const tObj = (typeof data !== 'undefined' && Array.isArray(data?.tasks)) ? data.tasks.find(x => x && x.id === tid) : null;
    const runDms = (Array.isArray(tObj?.daemons) ? tObj.daemons : []).filter(d => d && d.status === 'running');
    if (!runDms.length) return;
    const doStopAll = async () => {
      for (const dm of runDms) {
        await api(`/api/daemons/${encodeURIComponent(dm.id)}/stop`, { reason: 'stopped_by_user' });
      }
      if (typeof toast === 'function') toast(`已停止 ${runDms.length} 个常驻进程`);
      await loadBotWorkspace(true, { keepSelection: true });
      if (botState.selectedMatterId) await loadBotMatterDetail(botState.selectedMatterId, botState.selectedNodeId, true);
      if (typeof refresh === 'function') await refresh(true);
    };
    if (typeof window.veecoConfirmStopDaemons === 'function') {
      window.veecoConfirmStopDaemons(runDms, { title: '确认停服务', onConfirm: doStopAll });
    } else {
      await doStopAll();
    }
    return;
  }
  if (cmd === 'botbgstopdm') {
    const did = el?.dataset?.daemon || '';
    const lbl = el?.dataset?.label || did;
    const pid = Number(el?.dataset?.pid || 0);
    const bad = el?.dataset?.health === 'bad';
    if (!did) return;
    const dmObj = { id: did, label: lbl, pid, health_ok: bad ? false : true };
    const doStopOne = async () => {
      await api(`/api/daemons/${encodeURIComponent(did)}/stop`, { reason: 'stopped_by_user' });
      if (typeof toast === 'function') toast(`已停止常驻进程「${lbl}」`);
      await loadBotWorkspace(true, { keepSelection: true });
      if (botState.selectedMatterId) await loadBotMatterDetail(botState.selectedMatterId, botState.selectedNodeId, true);
      if (typeof refresh === 'function') await refresh(true);
    };
    if (typeof window.veecoConfirmStopDaemons === 'function') {
      window.veecoConfirmStopDaemons([dmObj], { title: '确认停服务', onConfirm: doStopOne });
    } else {
      await doStopOne();
    }
    return;
  }
  if (cmd === 'botdaemonrestart') {
    const did = el?.dataset?.daemon || '';
    const lbl = el?.dataset?.label || did;
    if (!did) return;
    if (el) el.disabled = true;
    try {
      await api(`/api/daemons/${encodeURIComponent(did)}/restart`, { reason: 'restarted_by_user' });
      if (typeof toast === 'function') toast(`已重启常驻进程「${lbl}」`);
      await loadBotWorkspace(true, { keepSelection: true });
      if (botState.selectedMatterId) await loadBotMatterDetail(botState.selectedMatterId, botState.selectedNodeId, true);
      if (typeof refresh === 'function') await refresh(true);
    } catch (err) {
      if (el) el.disabled = false;
      if (typeof toast === 'function') toast(err?.message || '重启常驻进程失败');
    }
    return;
  }
  if (cmd === 'botdaemonlogs') {
    const did = el?.dataset?.daemon || '';
    const lbl = el?.dataset?.label || did;
    const tid = el?.dataset?.task || '';
    if (did) await _openBotDaemonLogsModal(did, lbl, tid);
    return;
  }
  if (cmd === 'botdaemonstop') {
    const did = el?.dataset?.daemon || '';
    const lbl = el?.dataset?.label || did;
    if (!did) return;
    if (el) el.disabled = true;
    try {
      await api(`/api/daemons/${encodeURIComponent(did)}/stop`, { reason: 'stopped_by_user' });
      if (typeof toast === 'function') toast(`已停止常驻进程「${lbl}」`);
      await loadBotWorkspace(true, { keepSelection: true });
      if (botState.selectedMatterId) await loadBotMatterDetail(botState.selectedMatterId, botState.selectedNodeId, true);
      if (typeof refresh === 'function') await refresh(true);
    } catch (err) {
      if (el) el.disabled = false;
      if (typeof toast === 'function') toast(err?.message || '停止常驻进程失败');
    }
    return;
  }
  if (cmd === 'botmatteract' || cmd === 'botrowquickverify') {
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
      if (action === 'assign_research') {
        const picker = el.closest('.bot-action-row')?.querySelector('[name="research_line"]');
        if (picker && !picker.value && picker.options.length > 1) {
          picker.closest('.select-pill')?.querySelector('[data-picker-trigger]')?.click();
          return;
        }
        if (picker && picker.value !== 'evidence-only') payload.research_line = picker.value;
      }
      if (el?.dataset?.cand) payload.candidate_id = el.dataset.cand;
      if (el?.dataset?.task) payload.task_id = el.dataset.task;
      if (el?.dataset?.ver) payload.version = Number(el.dataset.ver);
      if (el?.dataset?.draft) payload.draft_body = el.dataset.draft;
      const executeAct = async (extraPayload = {}) => {
        const resAct = await api(`/api/bot/matters/${encodeURIComponent(mid)}/action`, { ...payload, ...extraPayload });
        if (action === 'ignore' || action === 'dismiss' || action === 'mark_done') {
          botState.ignoreNoteMatterId = '';
          botState.ignoreNoteText = '';
          botState.ignoreNotePreset = '';
        }
        if (typeof toast === 'function') {
          const msg = resAct?.kept_in_recent_done
            ? `已验收，仍有 ${Array.isArray(resAct.running_daemons) ? resAct.running_daemons.length : 1} 个常驻运行中，保留在「近期完成」`
            : (action === 'upgrade_l2_verify'
              ? '已追加独立验收阶段，收尾将自动交叉复核'
              : (action === 'retry_task'
                ? '已重新入队执行'
                : (action === 'accept'
                  ? '已验收并移入「已完成」'
                  : (action === 'mark_done'
                    ? '已标记完成并移入「已完成」'
                    : (action === 'archive'
                      ? '已移入「已完成」'
                      : (action === 'ignore' || action === 'dismiss'
                        ? '已忽略并归档'
                        : (action === 'snooze'
                          ? '已暂时挂起，移入信息摘要'
                          : (action === 'restore_matter'
                            ? '已恢复至「待处理」'
                            : (action === 'reopen_verify' ? '已移入「待处理 → 待验收」' : '已处理')))))))));
          toast(msg);
        }
        const isInlineRowAct = String(el?.dataset?.inline || '') === '1';
        if (action === 'accept' || action === 'archive' || action === 'mark_done' || action === 'ignore' || action === 'dismiss' || action === 'snooze' || action === 'send_feishu') {
          const wasViewingMid = botState.selectedMatterId === mid;
          await loadBotWorkspace(true, { activeOnly: true, keepSelection: isInlineRowAct && !wasViewingMid });
          if (wasViewingMid && botState.rightMode === 'task') {
            await loadBotMatterDetail(mid, '', true);
          }
          if (action === 'accept' || action === 'mark_done' || action === 'archive') {
            if (typeof refresh === 'function') await refresh(true);
            if (botState.rightMode === 'goal' && typeof botGoalsState !== 'undefined' && botGoalsState.activeGoalId && typeof loadBotGoalDetail === 'function') {
              await loadBotGoalDetail(botGoalsState.activeGoalId, { silent: true });
            }
          }
        } else {
          if (action === 'reopen_verify' || action === 'restore_matter') {
            if (botState.tab !== 'all' && botState.tab !== 'todo') {
              botState.tab = 'all';
              botState._prevMainTab = 'all';
            }
            botState.sub = 'all';
            botState._prevMainSub = 'all';
            if (action === 'reopen_verify') delete botState.collapsedGroups.recent_done;
            if (action === 'restore_matter') delete botState.collapsedGroups.decision;
            _writeBotRailGroupPrefs();
          }
          await loadBotWorkspace(true, { keepSelection: true });
          if (botState.selectedMatterId === mid) {
            await loadBotMatterDetail(mid, botState.selectedNodeId, false);
          }
        }
      };
      try {
        await executeAct();
      } catch (err) {
        if (err?.status === 409 && err?.data?.code === 'active_daemons' && typeof window.veecoConfirmArchiveWithDaemons === 'function') {
          window.veecoConfirmArchiveWithDaemons(err.data.running_daemons || [], {
            onKeepArchive: () => executeAct({ force: true }),
            onStopAllAndArchive: () => executeAct({ force: true }),
          });
          return;
        }
        throw err;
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
  if (cmd === 'botactivitytoggle') {
    if (botState.expandedActivity.has(key)) botState.expandedActivity.delete(key);
    else botState.expandedActivity.add(key);
    render();
    return;
  }
  if (cmd === 'botactivityreport') {
    await openTaskBackground(key, el?.dataset?.artifact || '', Number(el?.dataset?.report));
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
    const quickInput = _botRulesQuickInput();
    if (quickInput.pending || quickInput.draft?.saving) return;
    const reqKind = String(el?.dataset?.kind || '').trim();
    const activeBot = _getActiveBotMember();
    const activeBid = String(activeBot?.id || 'master').trim() || 'master';
    const isGlobalTab = botState.rulesTab === 'global';
    const defaultKind = reqKind || (isGlobalTab ? 'filter' : 'tone');
    const isSameToggle = botState.newHabitOpen && (!reqKind || botState.newHabitForm?.kind === reqKind);
    if (isSameToggle) {
      botState.newHabitOpen = false;
      botState.newHabitForm = null;
    } else {
      quickInput.draft = null;
      botState.editingHabitId = '';
      botState.editingHabitForm = null;
      botState.revokingHabitId = '';
      botState.newHabitOpen = true;
      botState.newHabitForm = {
        kind: defaultKind,
        bot_id: defaultKind === 'tone' && !isGlobalTab ? activeBid : '',
        line: (!isGlobalTab && activeBot?.line) ? activeBot.line : (botState.line || ''),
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
    const nextKind = String(key || 'tone');
    form.kind = nextKind;
    if (!botState.editingHabitId && !form._manualBotScope) {
      const activeBid = String(_getActiveBotMember()?.id || 'master').trim() || 'master';
      form.bot_id = (nextKind === 'tone' && botState.rulesTab !== 'global') ? activeBid : '';
    }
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
      bot_id: String(form.bot_id || ''),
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
      const isGlobalKind = !payload.bot_id && (payload.kind === 'filter' || payload.kind === 'routing');
      if (isGlobalKind && botState.rulesTab !== 'global') {
        botState.rulesTab = 'global';
      } else if (!isGlobalKind && botState.rulesTab === 'global') {
        botState.rulesTab = 'bot';
        if (payload.bot_id) botState.activeBotId = payload.bot_id;
      }
      if (typeof toast === 'function') toast(isGlobalKind ? '已保存到全局规则并生效' : '已保存新习惯并生效');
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
      bot_id: String(hab.bot_id || ''),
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
        bot_id: String(form.bot_id || ''),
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
  if (cmd === 'botquickparse') {
    await _previewBotRulesQuickInput();
    return;
  }
  if (cmd === 'botquickconfirm') {
    const input = _botRulesQuickInput();
    const qd = input.draft;
    if (!qd?.draft || qd.saving) return;
    const d = qd.draft;
    qd.saving = true;
    render();
    try {
      if (qd.mode === 'correct' && qd.matched_existing?.id) {
        await api(`/api/bot/habits/${encodeURIComponent(qd.matched_existing.id)}`, {
          kind: d.kind,
          line: d.line || '',
          bot_id: d.bot_id ?? qd.matched_existing.bot_id ?? '',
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
        const isGlobalKind = !d.bot_id && (d.kind === 'filter' || d.kind === 'routing');
        const stillOnRulesScope = botState.rightMode === 'rules' && botState.rulesQuickInput === input;
        if (stillOnRulesScope && isGlobalKind && botState.rulesTab !== 'global') {
          botState.rulesTab = 'global';
        } else if (stillOnRulesScope && !isGlobalKind && botState.rulesTab === 'global') {
          botState.rulesTab = 'bot';
          if (d.bot_id) botState.activeBotId = d.bot_id;
        }
        if (typeof toast === 'function') toast(isGlobalKind ? '已保存到全局规则并生效' : '已保存新习惯并生效');
      }
      input.draft = null;
      await loadBotWorkspace(true);
    } catch (err) {
      toast(err?.message || '保存失败');
    } finally {
      qd.saving = false;
      render();
    }
    return;
  }
  if (cmd === 'botquickrefine') {
    const input = _botRulesQuickInput();
    const qd = input.draft;
    if (!qd?.draft || qd.saving) return;
    const d = qd.draft;
    const formObj = {
      kind: d.kind || 'tone',
      line: d.line || '',
      bot_id: String(d.bot_id || ''),
      title: d.title || '',
      instruction_text: d.instruction_text || '',
      keywords: Array.isArray(d.match?.keywords) ? d.match.keywords.join(', ') : '',
      action: d.match?.action || 'mute',
    };
    if (qd.mode === 'correct' && qd.matched_existing?.id) {
      const m = qd.matched_existing;
      botState.newHabitOpen = false;
      botState.newHabitForm = null;
      if (m.bot_id || m.kind === 'tone') {
        botState.rulesTab = 'bot';
        if (m.bot_id) botState.activeBotId = m.bot_id;
      } else {
        botState.rulesTab = 'global';
      }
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
    input.draft = null;
    render();
    document.getElementById('botHabitTitleInput')?.focus();
    return;
  }
  if (cmd === 'botquicktogglecreate') {
    const input = _botRulesQuickInput();
    if (input.draft && !input.draft.saving) {
      input.draft = { ...input.draft, mode: 'create', matched_existing: null };
      render();
    }
    return;
  }
  if (cmd === 'botquickcancel') {
    const input = _botRulesQuickInput();
    if (input.draft?.saving) return;
    if (input.draft && !input.value) input.value = input.draft.rawText;
    input.draft = null;
    render();
    document.getElementById('botRulesQuickInput')?.focus();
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

async function _previewBotRulesQuickInput() {
  const input = _botRulesQuickInput();
  const txt = input.value.trim();
  if (!txt || input.pending || input.draft?.saving) return;
  const activeBot = _getActiveBotMember();
  const isGlobal = botState.rulesTab === 'global';
  const botId = isGlobal ? '' : (activeBot?.id || 'master');
  const line = isGlobal ? '' : (activeBot?.line || botState.line || '');
  input.pending = true;
  input.draft = null;
  render();
  try {
    const res = await api('/api/bot/habits/parse', { text: txt, line, bot_id: botId });
    if (botState.rightMode !== 'rules' || botState.rulesQuickInput !== input || input.value.trim() !== txt) return;
    if (!res?.draft) {
      toast('请输入一条习惯或规则');
      return;
    }
    if (res.matched_existing && (
      res.matched_existing.kind !== res.draft.kind ||
      (res.matched_existing.bot_id || '') !== (res.draft.bot_id || '') ||
      (res.matched_existing.line || '') !== (res.draft.line || '')
    )) {
      res.mode = 'create';
      res.matched_existing = null;
    }
    botState.newHabitOpen = false;
    botState.newHabitForm = null;
    input.draft = { rawText: txt, ...res };
    input.value = '';
    const field = document.getElementById('botRulesQuickInput');
    if (field) field.value = '';
  } catch (err) {
    toast(err?.message || '解析规则失败');
  } finally {
    input.pending = false;
    if (botState.rightMode === 'rules' && botState.rulesQuickInput === input) render();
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
  window.refreshBotMatterDetailIfActive = refreshBotMatterDetailIfActive;
  window.syncBotGraphDriftFromTasks = syncBotGraphDriftFromTasks;
  window.ensureBotThread = ensureBotThread;
  window.buildBotFocusedContextPayload = buildBotFocusedContextPayload;
  window.handleBotCommand = handleBotCommand;
  window.postRenderBotWorkspace = postRenderBotWorkspace;
  window.tryPatchBotViewInPlace = tryPatchBotViewInPlace;
  window.buildBotLinePickerFooterHtml = buildBotLinePickerFooterHtml;
  window.syncBotAfterLineMutation = syncBotAfterLineMutation;
  window.openBotRouteChoice = openBotRouteChoice;
  window.resolveBotRouteChoice = resolveBotRouteChoice;
  window.cancelBotRouteChoice = cancelBotRouteChoice;
  window._botSaveMemberViewPref = _botSaveMemberViewPref;
  window.setBotQuickFollowupTarget = setBotQuickFollowupTarget;
  window.clearBotQuickFollowupTarget = clearBotQuickFollowupTarget;
  window.setBotThinkingPhase = setBotThinkingPhase;
  window.clearBotThinkingState = clearBotThinkingState;
  window.isBotThinkingForCurrentView = isBotThinkingForCurrentView;
  window._applyBotGroupUpdate = _applyBotGroupUpdate;
  window.focusBotInlineOnboardingForDraft = focusBotInlineOnboardingForDraft;
}
