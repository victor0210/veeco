'use strict';

/* ============================================================================
   Veeco AG-UI Interleaved Timeline & A2UI 1.0 Component Catalog Renderer
   Strict CSP compliant (zero inline style="", zero data:/blob: URLs).
   ============================================================================ */

const A2UI_OPEN_TOOL_GROUPS = new Set();
const A2UI_COLLAPSED_LIVE_TAILS = new Set();
const A2UI_OPEN_LIVE_TOOL_ITEMS = new Set();
const A2UI_OPEN_WORKED_FOLDS = new Set();
const A2UI_EXPANDED_PROSE = new Set();
const A2UI_TODO_DONE_KEY = 'veeco_distill_todo_done_v1';
const A2UI_TODO_DONE = (() => {
  const s = new Set();
  try {
    if (typeof localStorage !== 'undefined') {
      const raw = JSON.parse(localStorage.getItem(A2UI_TODO_DONE_KEY) || '[]');
      if (Array.isArray(raw)) raw.slice(-240).forEach(k => { if (typeof k === 'string' && k) s.add(k); });
    }
  } catch (_) {}
  return s;
})();
const A2UI_TODO_SELECTED = new Map();
const A2UI_TODO_DRAFTS = new Map();

function _a2uiPersistTodoDone() {
  try {
    if (typeof localStorage !== 'undefined') {
      localStorage.setItem(A2UI_TODO_DONE_KEY, JSON.stringify([...A2UI_TODO_DONE].slice(-240)));
    }
  } catch (_) {}
}

async function _a2uiDispatchFollowup(tid, promptTxt, triggerEl, toastOk) {
  const cleanId = String(tid || '').trim();
  const cleanPrompt = String(promptTxt || '').trim();
  if (!cleanId || !cleanPrompt || typeof api !== 'function') return false;
  if (triggerEl && triggerEl.dataset.busy === '1') return false;
  if (triggerEl) {
    triggerEl.dataset.busy = '1';
    if ('disabled' in triggerEl) triggerEl.disabled = true;
  }
  try {
    let curRev = null;
    if (typeof sessionTaskDetail !== 'undefined' && sessionTaskDetail?.id === cleanId && sessionTaskDetail.revision !== undefined) {
      curRev = Number(sessionTaskDetail.revision);
    } else if (typeof data !== 'undefined' && Array.isArray(data?.tasks)) {
      const hitT = data.tasks.find(x => x && x.id === cleanId);
      if (hitT && hitT.revision !== undefined) curRev = Number(hitT.revision);
    }
    await api('/api/task/followup', {
      id: cleanId,
      prompt: cleanPrompt,
      ...(Number.isFinite(curRev) ? { revision: curRev } : {}),
    });
    if (typeof data !== 'undefined') data = await api('/api/state');
    const fresh = await api('/api/task/' + encodeURIComponent(cleanId));
    if (typeof sessionTaskDetail !== 'undefined' && typeof sessionTarget !== 'undefined' && sessionTarget?.id === cleanId) {
      sessionTaskDetail = fresh;
    }
    if (typeof officeState !== 'undefined' && officeState.taskDetail?.id === cleanId) {
      officeState.taskDetail = fresh;
    }
    if (typeof editingTask !== 'undefined' && editingTask?.id === cleanId) {
      editingTask = fresh;
    }
    if (typeof render === 'function') render();
    if (typeof scheduleNextRefresh === 'function') scheduleNextRefresh();
    if (typeof toast === 'function') toast(toastOk || '已按所选待办继续推进');
    return true;
  } catch (err) {
    if (typeof toast === 'function') toast(err?.message || '触发追问失败');
    return false;
  } finally {
    if (triggerEl) {
      delete triggerEl.dataset.busy;
      if ('disabled' in triggerEl) triggerEl.disabled = false;
    }
  }
}

const A2UI_ICONS = {
  wrench: '<svg class="icon a2ui-ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M14.7 6.3a1 1 0 0 0 0 1.4l1.6 1.6a1 1 0 0 0 1.4 0l3.77-3.77a6 6 0 0 1-7.94 7.94l-6.91 6.91a2.12 2.12 0 0 1-3-3l6.91-6.91a6 6 0 0 1 7.94-7.94l-3.76 3.76Z"/></svg>',
  search: '<svg class="icon a2ui-ico" viewBox="0 0 24 24" aria-hidden="true"><circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/></svg>',
  book: '<svg class="icon a2ui-ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M2 4h6a4 4 0 0 1 4 4v13a3 3 0 0 0-3-3H2z"/><path d="M22 4h-6a4 4 0 0 0-4 4v13a3 3 0 0 1 3-3h7z"/></svg>',
  terminal: '<svg class="icon a2ui-ico" viewBox="0 0 24 24" aria-hidden="true"><rect x="3" y="4" width="18" height="16" rx="2.5"/><path d="m7.5 9.5 3 2.5-3 2.5"/><path d="M12.5 14.5h4"/></svg>',
  edit: '<svg class="icon a2ui-ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 20h9"/><path d="M16.5 3.5a2.12 2.12 0 0 1 3 3L7 19l-4 1 1-4Z"/></svg>',
  browser: '<svg class="icon a2ui-ico" viewBox="0 0 24 24" aria-hidden="true"><rect x="3" y="4" width="18" height="16" rx="2.5"/><path d="M3 9h18"/></svg>',
  codeProto: '<svg class="icon a2ui-ico" viewBox="0 0 24 24" aria-hidden="true"><polyline points="16 18 22 12 16 6"/><polyline points="8 6 2 12 8 18"/><line x1="14" y1="4" x2="10" y2="20"/></svg>',
  doc: '<svg class="icon a2ui-ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/></svg>',
  check: '<svg class="icon a2ui-ico" viewBox="0 0 24 24" aria-hidden="true"><polyline points="20 6 9 17 4 12"/></svg>',
  checkCircle: '<svg class="icon a2ui-ico" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="m8.5 12.4 2.3 2.3 4.8-5"/></svg>',
  alert: '<svg class="icon a2ui-ico" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9"/><line x1="12" y1="8" x2="12" y2="12"/><line x1="12" y1="16" x2="12.01" y2="16"/></svg>',
  alertTri: '<svg class="icon a2ui-ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M10.3 3.9 2.4 17.5a2 2 0 0 0 1.7 3h15.8a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0Z"/><line x1="12" y1="9.5" x2="12" y2="13.5"/><line x1="12" y1="17" x2="12.01" y2="17"/></svg>',
  xCircle: '<svg class="icon a2ui-ico" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9"/><line x1="15" y1="9" x2="9" y2="15"/><line x1="9" y1="9" x2="15" y2="15"/></svg>',
  info: '<svg class="icon a2ui-ico" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9"/><line x1="12" y1="11" x2="12" y2="16"/><line x1="12" y1="8" x2="12.01" y2="8"/></svg>',
  sparkles: '<svg class="icon a2ui-ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3l1.9 5.1L19 10l-5.1 1.9L12 17l-1.9-5.1L5 10l5.1-1.9L12 3z"/><path d="M19 15l.7 2 2 .7-2 .7-.7 2-.7-2-2-.7 2-.7.7-2z"/></svg>',
  listChecks: '<svg class="icon a2ui-ico" viewBox="0 0 24 24" aria-hidden="true"><path d="m3.5 7 1.8 1.8 3.5-3.6"/><path d="m3.5 16.5 1.8 1.8 3.5-3.6"/><path d="M12.5 7H20.5"/><path d="M12.5 12H20.5"/><path d="M12.5 17H20.5"/></svg>',
  arrowRight: '<svg class="icon a2ui-ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M5 12h14"/><path d="m13 6 6 6-6 6"/></svg>',
  star: '<svg class="icon a2ui-ico" viewBox="0 0 24 24" aria-hidden="true"><polygon points="12 3 14.8 8.7 21 9.6 16.5 14 17.6 20.2 12 17.3 6.4 20.2 7.5 14 3 9.6 9.2 8.7 12 3"/></svg>',
  send: '<svg class="icon a2ui-ico" viewBox="0 0 24 24" aria-hidden="true"><path d="m21.5 2.5-6.8 19-3.9-8.3-8.3-3.9Z"/><path d="M21.5 2.5 10.8 13.2"/></svg>',
  zap: '<svg class="icon a2ui-ico" viewBox="0 0 24 24" aria-hidden="true"><polygon points="13 2 3.5 14 12 14 11 22 20.5 10 12 10 13 2"/></svg>',
  circleOpt: '<svg class="icon a2ui-ico" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="8.5"/></svg>',
  switchAlt: '<svg class="icon a2ui-ico" viewBox="0 0 24 24" aria-hidden="true"><path d="m16 3 4 4-4 4"/><path d="M20 7H4"/><path d="m8 21-4-4 4-4"/><path d="M4 17h16"/></svg>',
  chevRight: '<svg class="icon a2ui-ico" viewBox="0 0 24 24" aria-hidden="true"><polyline points="9 6 15 12 9 18"/></svg>',
  chevUp: '<svg class="icon a2ui-ico" viewBox="0 0 24 24" aria-hidden="true"><polyline points="18 15 12 9 6 15"/></svg>',
};

const A2UI_MCP_TOOL_MAP = {
  get_workspace_overview: ['核对', '工作台全局进展'],
  list_tasks: ['核对', '当前任务队列'],
  get_task_detail: ['查看', '任务详情与上下文'],
  list_candidates: ['查看', '待确认任务'],
  list_knowledge_sources: ['检索', '已挂载知识源'],
  search_knowledge: ['检索', '项目知识库'],
  read_knowledge_source: ['阅读', '知识库文档'],
  draft_candidate_task: ['起草', '待确认任务提案'],
  draft_knowledge_proposal: ['起草', '知识源接入提案'],
  draft_goal_proposal: ['起草', '专项立项提案'],
  draft_schedule_proposal: ['起草', '定时任务提案'],
  list_schedules: ['查看', '定时任务计划'],
  get_engine_status: ['检查', '本机 Agent 引擎状态'],
  list_goals: ['核对', '专项进展与风险状态'],
  get_today_focus: ['核对', '今日行动与优先级'],
};

if (typeof document !== 'undefined') {
  document.addEventListener('toggle', e => {
    const det = e.target;
    const wfKey = det?.dataset?.a2uiWorkedKey;
    if (wfKey) {
      if (det.open) A2UI_OPEN_WORKED_FOLDS.add(wfKey);
      else A2UI_OPEN_WORKED_FOLDS.delete(wfKey);
      return;
    }
    const itemKey = det?.dataset?.toolItemKey;
    if (itemKey) {
      if (det.open) A2UI_OPEN_LIVE_TOOL_ITEMS.add(itemKey);
      else A2UI_OPEN_LIVE_TOOL_ITEMS.delete(itemKey);
      return;
    }
    const tgKey = det?.dataset?.a2uiToolKey;
    if (!tgKey) return;
    if (det.classList.contains('a2ui-live-tail')) {
      if (det.open) {
        A2UI_COLLAPSED_LIVE_TAILS.delete(tgKey);
        const dr = det.querySelector('.a2ui-tool-drawer');
        if (dr && typeof requestAnimationFrame === 'function') {
          requestAnimationFrame(() => { if (dr.isConnected && det.open) dr.scrollTop = dr.scrollHeight; });
        } else if (dr) {
          dr.scrollTop = dr.scrollHeight;
        }
      } else if (!det.classList.contains('is-static') && !det._a2uiProgrammaticClose) {
        A2UI_COLLAPSED_LIVE_TAILS.add(tgKey);
      }
      return;
    }
    if (det.open) {
      A2UI_OPEN_TOOL_GROUPS.add(tgKey);
    } else {
      A2UI_OPEN_TOOL_GROUPS.delete(tgKey);
    }
  }, true);

  document.addEventListener('click', e => {
    const expBtn = e.target?.closest?.('[data-a2ui-expand]');
    if (expBtn) {
      const key = expBtn.dataset.a2uiExpand || '';
      if (key) {
        if (A2UI_EXPANDED_PROSE.has(key)) A2UI_EXPANDED_PROSE.delete(key);
        else A2UI_EXPANDED_PROSE.add(key);
        if (typeof render === 'function') render();
      }
      return;
    }
    const copyMsgBtn = e.target?.closest?.('[data-a2ui-copy]');
    if (copyMsgBtn) {
      const rawTxt = copyMsgBtn.dataset.a2uiCopy || '';
      if (rawTxt && navigator.clipboard?.writeText) {
        navigator.clipboard.writeText(rawTxt).then(() => {
          if (typeof toast === 'function') toast('已复制回复内容');
        }).catch(() => {});
      }
      return;
    }
    const stepToggleBtn = e.target?.closest?.('[data-a2ui-step-toggle]');
    if (stepToggleBtn) {
      const skey = stepToggleBtn.dataset.a2uiStepToggle || '';
      if (skey) {
        const initDone = stepToggleBtn.dataset.a2uiStepDefault === '1';
        const curDone = A2UI_TODO_DONE.has(skey) ? !initDone : initDone;
        if (curDone === initDone) A2UI_TODO_DONE.add(skey);
        else A2UI_TODO_DONE.delete(skey);
        _a2uiPersistTodoDone();
        if (typeof render === 'function') render();
      }
      return;
    }
    const todoOptBtn = e.target?.closest?.('[data-a2ui-todo-opt]');
    if (todoOptBtn) {
      if (todoOptBtn.disabled) return;
      const pkey = todoOptBtn.dataset.a2uiProseKey || '';
      const optId = todoOptBtn.dataset.a2uiTodoOpt || '';
      const optPrompt = todoOptBtn.dataset.a2uiOptPrompt || '';
      const card = todoOptBtn.closest('.a2ui-distill-todo');
      if (pkey) A2UI_TODO_SELECTED.set(pkey, optId);
      if (card) {
        card.querySelectorAll('[data-a2ui-todo-opt]').forEach(btn => {
          const on = btn === todoOptBtn;
          btn.classList.toggle('is-selected', on);
          btn.setAttribute('aria-pressed', on ? 'true' : 'false');
          const icoWrap = btn.querySelector('.a2ui-todo-opt-ico');
          if (icoWrap) {
            icoWrap.innerHTML = on
              ? A2UI_ICONS.checkCircle
              : (btn.classList.contains('is-rec') ? A2UI_ICONS.star : A2UI_ICONS.circleOpt);
          }
        });
        const inp = card.querySelector('[data-a2ui-todo-input]');
        if (inp) {
          inp.value = optPrompt;
          if (pkey) A2UI_TODO_DRAFTS.set(pkey, optPrompt);
          inp.focus();
        } else if (todoOptBtn.dataset.a2uiTask && optPrompt) {
          _a2uiDispatchFollowup(todoOptBtn.dataset.a2uiTask, optPrompt, todoOptBtn, '已按所选方案继续推进');
        }
      }
      return;
    }
    const quickBtn = e.target?.closest?.('[data-a2ui-quick-followup]');
    if (quickBtn) {
      const tid = quickBtn.dataset.a2uiTask || '';
      const promptTxt = String(quickBtn.dataset.a2uiQuickFollowup || '').trim();
      if (!tid || !promptTxt) return;
      // Prompts ending with a colon expect user input — prefill the main composer instead of firing an unfinished sentence
      if (/[：:]$/.test(promptTxt)) {
        const composer = document.getElementById('sessionFollowupInput') || document.getElementById('officeComposerInput');
        if (composer) {
          composer.value = promptTxt;
          composer.dispatchEvent(new Event('input', { bubbles: true }));
          composer.focus();
          if (typeof toast === 'function') toast('已填入下方输入框，补充后发送');
          return;
        }
      }
      _a2uiDispatchFollowup(tid, promptTxt, quickBtn, '已按所选方案继续推进');
    }
  });

  document.addEventListener('dblclick', e => {
    const todoOptBtn = e.target?.closest?.('[data-a2ui-todo-opt]');
    if (!todoOptBtn || todoOptBtn.disabled) return;
    const tid = todoOptBtn.dataset.a2uiTask || '';
    const promptTxt = todoOptBtn.dataset.a2uiOptPrompt || '';
    const pkey = todoOptBtn.dataset.a2uiProseKey || '';
    if (!tid || !promptTxt) return;
    if (pkey) {
      A2UI_TODO_DRAFTS.delete(pkey);
      A2UI_TODO_SELECTED.delete(pkey);
    }
    _a2uiDispatchFollowup(tid, promptTxt, todoOptBtn, '已按所选方案继续推进');
  });

  document.addEventListener('input', e => {
    const inp = e.target?.closest?.('[data-a2ui-todo-input]');
    if (!inp) return;
    const pkey = inp.dataset.a2uiProseKey || '';
    if (pkey) A2UI_TODO_DRAFTS.set(pkey, inp.value);
  });

  document.addEventListener('submit', e => {
    const form = e.target?.closest?.('[data-a2ui-todo-form]');
    if (!form) return;
    e.preventDefault();
    e.stopImmediatePropagation();
    const tid = form.dataset.a2uiTask || '';
    const pkey = form.dataset.a2uiProseKey || '';
    const inp = form.querySelector('[data-a2ui-todo-input]');
    const sendBtn = form.querySelector('[data-a2ui-todo-send]');
    let text = String(inp?.value || '').trim();
    if (!text) {
      const sel = form.closest('.a2ui-distill-todo')?.querySelector('[data-a2ui-todo-opt].is-selected');
      text = String(sel?.dataset?.a2uiOptPrompt || '').trim();
    }
    if (!tid || !text) {
      if (inp) inp.focus();
      return;
    }
    if (pkey) A2UI_TODO_DRAFTS.set(pkey, text);
    _a2uiDispatchFollowup(tid, text, sendBtn || form, '已发送待办指令并继续推进').then(ok => {
      if (ok && pkey) {
        A2UI_TODO_DRAFTS.delete(pkey);
        A2UI_TODO_SELECTED.delete(pkey);
      } else if (!ok && inp && !inp.value) {
        inp.value = text;
        inp.focus();
      }
    });
  });
}

function a2uiShortPath(rawPath) {
  const p = String(rawPath || '').trim().replace(/^['"]|['"]$/g, '');
  if (!p) return '';
  const segs = p.replace(/\\/g, '/').split('/').filter(x => x && x !== '.');
  if (!segs.length) return p.slice(0, 48);
  if (segs.length === 1) return segs[0].slice(0, 56);
  return `${segs[segs.length - 2]}/${segs[segs.length - 1]}`.slice(0, 64);
}

function a2uiExtractSkillName(rawText) {
  const s = String(rawText || '').replace(/\\/g, '/');
  const m = s.match(/(?:^|[/'"\s])([A-Za-z0-9._-]+)\/SKILL\.md\b/i);
  if (!m) return '';
  const slug = m[1].trim();
  if (!slug || slug === '.' || slug === '..' || slug === 'skills') return '';
  return /^[a-z]+$/.test(slug) ? `${slug[0].toUpperCase()}${slug.slice(1)}` : slug;
}

function a2uiFormatWorkedDuration(sec) {
  const s = Math.max(0, Math.round(Number(sec) || 0));
  if (s <= 0) return '';
  if (s < 60) return `${s}s`;
  const m = Math.floor(s / 60);
  const rem = s % 60;
  if (m < 60) return rem === 0 ? `${m}m` : `${m}m ${rem}s`;
  const h = Math.floor(m / 60);
  const rm = m % 60;
  return rm === 0 ? `${h}h` : `${h}h ${rm}m`;
}

function a2uiHumanizeTool(tool) {
  const t = tool || {};
  const rawName = String(t.name || '').trim();
  const rawLabel = String(t.label || t.summary || '').trim();
  const rawKind = String(t.kind || '').trim().toLowerCase();
  const rawPath = String(t.path || '').trim();
  const rawCmd = String(t.cmd || '').trim();
  const status = (t.status === 'running' || t.status === 'error') ? t.status : 'ok';

  let baseName = rawName;
  if (baseName.includes('__')) baseName = baseName.split('__').pop();
  baseName = baseName.replace(/^run\s+/i, '').trim();
  const lowName = baseName.toLowerCase();

  const ORCHESTRATION_TOOL_MAP = {
    define_subagent: ['定义', '协作子 Agent'],
    invoke_subagent: ['启动', '子 Agent'],
    spawn_agent: ['启动', '子 Agent'],
    send_message: ['发送', '子 Agent 协作消息'],
    send_input: ['发送', '子 Agent 协作消息'],
    followup_task: ['派发', '子 Agent 后续任务'],
    manage_subagents: ['核对', '子 Agent 状态'],
    close_agent: ['回收', '子 Agent 实例'],
    update_steps: ['更新', '执行清单'],
    update_focus: ['更新', '当前执行焦点'],
    update_plan: ['更新', '执行清单'],
    todowrite: ['更新', '执行清单'],
  };
  if (ORCHESTRATION_TOOL_MAP[lowName]) {
    let [verb, tgt] = ORCHESTRATION_TOOL_MAP[lowName];
    const subRole = String(t.subagent_role || t.subagent_type || '').trim();
    if ((lowName === 'invoke_subagent' || lowName === 'spawn_agent') && subRole) {
      tgt = `子 Agent · ${subRole.slice(0, 40)}`;
    }
    return { category: 'organize', verb, target: tgt, status };
  }

  if (A2UI_MCP_TOOL_MAP[lowName]) {
    const [verb, defTarget] = A2UI_MCP_TOOL_MAP[lowName];
    const sumHint = String(t.summary || '').trim();
    const tgt = (sumHint && sumHint !== '完成') ? sumHint.slice(0, 64) : defTarget;
    const mcpCat = verb === '阅读'
      ? 'read'
      : (verb === '检索' ? 'research' : (verb === '起草' ? 'organize' : 'action'));
    return {
      category: mcpCat,
      verb,
      target: tgt,
      status,
    };
  }

  const cleanLbl = rawLabel.replace(/^(?:正在执行|已完成|调用工具|执行命令|运行命令)[:：\s]*/u, '').trim();

  if (
    ['search', 'fetch', 'web'].includes(rawKind)
    || /search|web|fetch|grep|glob|find|research/.test(lowName)
    || /^(?:搜索|检索|查询|调研|抓取)/u.test(cleanLbl)
  ) {
    let tgt = cleanLbl.replace(/^(?:搜索|检索|查询|调研|抓取)\s*/u, '').trim();
    if (!tgt || tgt.toLowerCase() === lowName) tgt = a2uiShortPath(rawPath) || '相关资料与代码';
    return {
      category: 'research',
      verb: /web|search/.test(lowName) ? '调研' : '检索',
      target: tgt.slice(0, 68),
      status,
    };
  }

  if (
    ['read', 'view'].includes(rawKind)
    || ['read', 'read_file', 'view_file', 'cat', 'head', 'tail', 'ls', 'list_dir'].includes(lowName)
    || /^(?:查看|读取|浏览|阅读)/u.test(cleanLbl)
  ) {
    const skillName = a2uiExtractSkillName(rawPath || cleanLbl);
    if (skillName) {
      return { category: 'skill', verb: '阅读', target: `${skillName} 技能`, status };
    }
    let tgt = a2uiShortPath(rawPath) || cleanLbl.replace(/^(?:查看|读取|浏览|阅读)\s*/u, '').trim();
    if (!tgt || tgt.toLowerCase() === lowName) tgt = '项目文件';
    return { category: 'read', verb: '查看', target: tgt.slice(0, 68), status };
  }

  if (
    ['edit', 'write', 'patch', 'delete'].includes(rawKind)
    || ['edit', 'edit_file', 'write', 'write_file', 'apply_patch', 'multiedit'].includes(lowName)
    || /^(?:修改|编辑|写入|更新|创建)/u.test(cleanLbl)
  ) {
    let tgt = a2uiShortPath(rawPath) || cleanLbl.replace(/^(?:修改|编辑|写入|更新|创建)\s*/u, '').trim();
    if (!tgt || tgt.toLowerCase() === lowName) tgt = '代码与配置文件';
    return { category: 'edit', verb: '更新', target: tgt.slice(0, 68), status };
  }

  if (
    ['execute', 'command', 'bash', 'shell', 'terminal'].includes(rawKind)
    || ['bash', 'run_command', 'exec', 'shell', 'exec_command'].includes(lowName)
    || Boolean(rawCmd)
  ) {
    const cmdSrc = rawCmd || cleanLbl;
    if (/\b(?:pytest|unittest|node\s+--test|npm\s+test|ui_smoke|flow_review|verify_[a-z0-9_]+(?:\.py)?)\b/.test(cmdSrc)) {
      return { category: 'command', verb: '运行', target: '自动化测试验证', status };
    }
    if (/\b(?:py_compile|node\s+--check|tsc|eslint|ruff|flake8)\b/.test(cmdSrc)) {
      return { category: 'command', verb: '检查', target: '代码语法与静态规则', status };
    }
    if (/\b(?:rg|grep|find|fd)\b/.test(cmdSrc)) {
      return { category: 'research', verb: '检索', target: '仓库代码引用', status };
    }
    if (/\bgit\s+(?:status|diff|log|show)\b/.test(cmdSrc)) {
      return { category: 'read', verb: '核对', target: 'Git 变更状态', status };
    }
    if (!/[|>;]|&&/.test(cmdSrc) && /^\s*(?:cat|head|tail|sed\s+-n)\b/.test(cmdSrc)) {
      const skillName = a2uiExtractSkillName(cmdSrc);
      if (skillName) {
        return { category: 'skill', verb: '阅读', target: `${skillName} 技能`, status };
      }
      const tailArgs = cmdSrc.replace(/^\s*(?:cat|head|tail|sed\s+-n)\b/, '').trim();
      const tokens = tailArgs
        .split(/\s+/)
        .map(tok => tok.replace(/^['"]|['"]$/g, ''))
        .filter(tok => tok && !tok.startsWith('-') && !/^\d+(?:,\d+)?p$/i.test(tok));
      const readTgt = tokens.length ? a2uiShortPath(tokens[tokens.length - 1]) : '';
      if (readTgt) {
        return { category: 'read', verb: '查看', target: readTgt.slice(0, 68), status };
      }
    }
    const shortCmd = cmdSrc.replace(/\s+/g, ' ').trim().slice(0, 52);
    return { category: 'command', verb: '执行', target: shortCmd || '终端命令', status };
  }

  if (/browser|cua|navigate|screenshot|snapshot|click/.test(lowName)) {
    const tgt = (cleanLbl && cleanLbl.toLowerCase() !== lowName) ? cleanLbl : '页面与界面状态';
    return { category: 'browser', verb: '操作', target: tgt.slice(0, 68), status };
  }

  if (cleanLbl && cleanLbl.toLowerCase() !== lowName && !cleanLbl.startsWith('mcp__')) {
    return { category: 'action', verb: '', target: cleanLbl.slice(0, 72), status };
  }
  const pretty = baseName.replace(/_/g, ' ').trim() || '工作台工具';
  return { category: 'action', verb: '调用', target: pretty.slice(0, 56), status };
}

function a2uiSummarizeToolGroup(tools) {
  const arr = Array.isArray(tools) ? tools.filter(Boolean) : [];
  if (!arr.length) return { summary: '', status: 'ok', icon: 'wrench' };
  const parsed = arr.map(a2uiHumanizeTool);
  const runningItem = [...parsed].reverse().find(p => p.status === 'running') || null;
  const hasError = parsed.some(p => p.status === 'error');
  const status = runningItem ? 'running' : (hasError ? 'error' : 'ok');

  const cats = new Set(parsed.map(p => p.category));
  let icon = 'wrench';
  if (cats.size === 1 && cats.has('skill')) icon = 'book';
  else if (cats.size === 1 && cats.has('command')) icon = 'terminal';
  else if (cats.has('edit')) icon = 'edit';
  else if (cats.has('browser')) icon = 'browser';
  else if ([...cats].every(c => c === 'research' || c === 'read' || c === 'skill')) icon = 'search';

  if (runningItem) {
    const phrase = runningItem.verb
      ? `正在${runningItem.verb} ${runningItem.target}`.trim()
      : (runningItem.target.startsWith('正在') ? runningItem.target : `正在处理 ${runningItem.target}`);
    const runIcon = runningItem.category === 'skill'
      ? 'book'
      : (runningItem.category === 'command' ? 'terminal' : icon);
    return {
      summary: phrase.slice(0, 88),
      status,
      icon: runIcon,
    };
  }

  if (parsed.length === 1) {
    const p0 = parsed[0];
    if (status === 'error') {
      return { summary: `执行异常：${p0.verb} ${p0.target}`.replace(/\s+/g, ' ').trim().slice(0, 88), status, icon: 'alert' };
    }
    const phrase = p0.verb
      ? `已${p0.verb} ${p0.target}`
      : (p0.target.startsWith('已') ? p0.target : `已完成 ${p0.target}`);
    return { summary: phrase.slice(0, 88), status, icon };
  }

  const uniqueTargets = [];
  for (const p of parsed) {
    if (p.target && !uniqueTargets.includes(p.target)) uniqueTargets.push(p.target);
  }

  if (cats.size === 1 && cats.has('skill')) {
    const lead = uniqueTargets[0] || '技能说明';
    const extra = uniqueTargets.length > 1 ? ` 等 ${uniqueTargets.length} 项技能` : '';
    return { summary: `已阅读 ${lead}${extra}`.slice(0, 88), status, icon: 'book' };
  }

  if ([...cats].every(c => c === 'research' || c === 'read' || c === 'skill')) {
    const resTargets = parsed
      .filter(p => p.category === 'research' && p.target !== '相关资料与代码' && p.target !== '仓库代码引用')
      .map(p => p.target);
    if (resTargets.length) {
      const extra = uniqueTargets.length > 1 ? ` 等 ${parsed.length} 项内容` : '';
      return { summary: `已调研 ${resTargets[0]}${extra}`.slice(0, 88), status, icon: 'search' };
    }
    const lead = uniqueTargets[0] || '项目上下文';
    const extra = uniqueTargets.length > 1 ? ` 等 ${uniqueTargets.length} 处文件与资料` : '';
    return { summary: `已查看 ${lead}${extra}`.slice(0, 88), status, icon: 'search' };
  }

  if (cats.has('edit')) {
    const editTargets = [];
    for (const p of parsed) {
      if (p.category === 'edit' && !editTargets.includes(p.target)) editTargets.push(p.target);
    }
    const lead = editTargets[0] || uniqueTargets[0] || '代码文件';
    const extra = editTargets.length > 1 ? ` 等 ${editTargets.length} 个文件` : '';
    const tail = cats.has('command') ? ' 并运行验证' : '';
    return { summary: `已更新 ${lead}${extra}${tail}`.slice(0, 88), status, icon: 'edit' };
  }

  const p0 = parsed[0];
  if (p0.verb) {
    return { summary: `已${p0.verb} ${p0.target} 等 ${parsed.length} 步操作`.slice(0, 88), status, icon };
  }
  return { summary: `已完成 ${p0.target} 等 ${parsed.length} 步操作`.slice(0, 88), status, icon };
}

function a2uiSanitizeLiveStatus(rawStatus, fallbackLabel = '') {
  const s = String(rawStatus || '').replace(/\s+/g, ' ').trim();
  if (!s) return String(fallbackLabel || '').trim();
  // Never echo past-tense completed tool summaries inside the active running tail.
  if (/^(?:已完成|已执行|已查看|已检索|已更新|已读取|已调研|已核对|已运行|completed|done)\b/iu.test(s) || /^已完成[:：\s]/u.test(s)) {
    return String(fallbackLabel || '').trim();
  }
  const stripped = s.replace(/^(?:正在执行|正在运行|运行命令|执行命令|调用工具)[:：\s]*/u, '').trim();
  const strippedNoEnv = stripped.replace(/^(?:[A-Za-z_][A-Za-z0-9_]*=\S+\s+)+/, '').trim();
  const looksLikeShellCmd = (
    /(?:\s--?[a-zA-Z0-9]|&&|\|\||[|><]|\$\()/.test(stripped)
    || /^(?:rg|grep|egrep|fgrep|find|fd|python3?|node|npm|npx|git|cat|head|tail|sed|awk|ls|pwd|date|sleep|echo|curl|bash|sh|zsh|pytest|unittest|make|cargo|go)\b/i.test(strippedNoEnv)
  );
  if (looksLikeShellCmd) {
    const p = a2uiHumanizeTool({ name: 'run_command', kind: 'execute', cmd: stripped, label: stripped, status: 'running' });
    if (p.verb && p.target && !/(?:\s--?[a-zA-Z0-9]|[|><])/.test(p.target)) {
      return `正在${p.verb} ${p.target}`.slice(0, 64);
    }
    return '正在执行终端命令';
  }
  if (stripped.startsWith('mcp__')) {
    const p = a2uiHumanizeTool({ name: stripped, label: stripped, status: 'running' });
    return p.verb ? `正在${p.verb} ${p.target}`.slice(0, 64) : '正在调用工作台工具';
  }
  return s.slice(0, 72);
}

const A2UI_LIVE_THINK_GLYPH = `<svg class="icon a2ui-live-glyph a2ui-think-glyph" data-glyph="think" viewBox="0 0 24 24" aria-hidden="true">
  <circle class="tg-ring" cx="11.2" cy="11.6" r="7.2"/>
  <path class="tg-main" d="M10.5 4.2 12.2 9.4 17.4 11.1 12.2 12.8 10.5 18 8.8 12.8 3.6 11.1 8.8 9.4Z"/>
  <path class="tg-sub" d="M17.8 4.4 18.6 6.7 20.9 7.5 18.6 8.3 17.8 10.6 17 8.3 14.7 7.5 17 6.7Z"/>
  <circle class="tg-orbit" cx="17.8" cy="16.8" r="1.35"/>
</svg>`;

const A2UI_LIVE_BOOK_GLYPH = `<svg class="icon a2ui-live-glyph a2ui-book-glyph" data-glyph="book" viewBox="0 0 24 24" aria-hidden="true">
  <path class="bk-left" d="M2.6 5.6h6.4a3 3 0 0 1 3 3v10.4a2.4 2.4 0 0 0-2.4-2.4h-7Z"/>
  <path class="bk-right" d="M21.4 5.6H15a3 3 0 0 0-3 3v10.4a2.4 2.4 0 0 1 2.4-2.4h7Z"/>
  <g class="bk-s1">
    <path class="bk-leaf" d="M12 8.6a2.8 2.8 0 0 1 2.8-2.6h4.2v8.8h-4.2A2.8 2.8 0 0 0 12 17.4Z"/>
    <path class="bk-leaf2" d="M12 8.6a2.8 2.8 0 0 1 2.8-2.6h4.2v8.8h-4.2A2.8 2.8 0 0 0 12 17.4Z"/>
  </g>
  <g class="bk-s2">
    <path class="bk-scan1" d="M5.2 9.4h4.2"/>
    <path class="bk-scan2" d="M5.2 12.6h3.8"/>
    <path class="bk-scan3" d="M14.8 9.4h4"/>
    <path class="bk-scan4" d="M14.8 12.6h3.6"/>
    <circle class="bk-mark" cx="18.6" cy="5.4" r="1.4"/>
  </g>
</svg>`;

const A2UI_LIVE_TOOL_GLYPH = `<svg class="icon a2ui-live-glyph a2ui-tool-glyph" data-glyph="tool" viewBox="0 0 24 24" aria-hidden="true">
  <g class="tl-s1">
    <g class="tl-body">
      <path d="M14.7 6.3a1 1 0 0 0 0 1.4l1.6 1.6a1 1 0 0 0 1.4 0l3.4-3.4a5.5 5.5 0 0 1-7.3 7.3l-6.6 6.6a2 2 0 0 1-2.8-2.8l6.6-6.6a5.5 5.5 0 0 1 7.3-7.3l-3.6 3.2Z"/>
    </g>
    <path class="tl-sp1" d="M5.2 6.8 7 8.2"/>
    <path class="tl-sp2" d="M8.6 3.8 9.2 6"/>
  </g>
  <g class="tl-s2">
    <g class="tl-gear">
      <circle cx="12" cy="12" r="4.6"/>
      <path d="M12 4.6v2.1M12 17.3v2.1M4.6 12h2.1M17.3 12h2.1M6.8 6.8l1.5 1.5M15.7 15.7l1.5 1.5M17.2 6.8l-1.5 1.5M8.3 15.7l-1.5 1.5"/>
    </g>
    <circle class="tl-core" cx="12" cy="12" r="1.7"/>
  </g>
</svg>`;

const A2UI_LIVE_SEARCH_GLYPH = `<svg class="icon a2ui-live-glyph a2ui-search-glyph" data-glyph="search" viewBox="0 0 24 24" aria-hidden="true">
  <g class="sr-s1">
    <g class="sr-scope">
      <circle cx="10.5" cy="10.5" r="5.8"/>
      <path d="m14.8 14.8 4.4 4.4"/>
      <path class="sr-glint" d="M8.1 8.5a3.1 3.1 0 0 1 3.5-.7"/>
      <circle class="sr-hit" cx="10.5" cy="10.5" r="1.5"/>
    </g>
  </g>
  <g class="sr-s2">
    <circle class="sr-wave1" cx="12" cy="12" r="4.6"/>
    <circle class="sr-wave2" cx="12" cy="12" r="8.2"/>
    <path class="sr-sweep" d="M12 12 17.2 6.8"/>
    <circle class="sr-core" cx="12" cy="12" r="1.7"/>
  </g>
</svg>`;

const A2UI_LIVE_EDIT_GLYPH = `<svg class="icon a2ui-live-glyph a2ui-edit-glyph" data-glyph="edit" viewBox="0 0 24 24" aria-hidden="true">
  <g class="ed-s1">
    <path class="ed-line" d="M4.2 19.6h15.6"/>
    <path class="ed-line2" d="M4.2 15.8h7.2"/>
    <g class="ed-pen">
      <path d="M15.8 4.3a2 2 0 0 1 2.8 2.8l-9.1 9.1-3.8.9.9-3.8Z"/>
    </g>
    <circle class="ed-spark" cx="18.6" cy="16.2" r="1.35"/>
  </g>
  <g class="ed-s2">
    <path class="ed-plus" d="M6.2 7.4v4.4M4 9.6h4.4"/>
    <path class="ed-b1" d="M11.2 9.6h8.6"/>
    <path class="ed-b2" d="M5.2 14.4h12.6"/>
    <path class="ed-b3" d="M5.2 18.4h8.4"/>
  </g>
</svg>`;

const A2UI_LIVE_CODE_GLYPH = `<svg class="icon a2ui-live-glyph a2ui-code-glyph" data-glyph="code" viewBox="0 0 24 24" aria-hidden="true">
  <rect class="cg-frame" x="2.5" y="3.5" width="19" height="17" rx="3.6"/>
  <circle class="cg-led" cx="17.8" cy="7.2" r="1.15"/>
  <g class="cg-s1">
    <path class="cg-s1-p" d="M7.2 9.2 10.6 12.2 7.2 15.2"/>
    <path class="cg-s1-c" d="M12.6 15.2h4.4"/>
  </g>
  <g class="cg-s2">
    <path class="cg-s2-l" d="M8.6 9.3 6.1 12l2.5 2.7"/>
    <path class="cg-s2-m" d="M13.1 8.8 10.9 15.2"/>
    <path class="cg-s2-r" d="M15.4 9.3 17.9 12l-2.5 2.7"/>
  </g>
  <g class="cg-s3">
    <path class="cg-s3-1" d="M6.8 9.2h7.6"/>
    <path class="cg-s3-2" d="M6.8 12.2h10.4"/>
    <path class="cg-s3-3" d="M6.8 15.2h5.4"/>
  </g>
</svg>`;

const A2UI_LIVE_BROWSER_GLYPH = `<svg class="icon a2ui-live-glyph a2ui-browser-glyph" data-glyph="browser" viewBox="0 0 24 24" aria-hidden="true">
  <rect x="2.8" y="4" width="18.4" height="16" rx="3"/>
  <path d="M2.8 8.8h18.4"/>
  <g class="br-s1">
    <circle class="br-ripple" cx="14.2" cy="13.2" r="2.8"/>
    <circle class="br-dot" cx="9" cy="14.2" r="1.55"/>
  </g>
  <g class="br-s2">
    <path class="br-prog" d="M5.2 6.4h13.6"/>
    <rect class="br-card1" x="5.4" y="11.2" width="5.4" height="5.8" rx="1.2"/>
    <path class="br-card2" d="M13.2 12.4h5.4"/>
    <path class="br-card3" d="M13.2 15.6h3.8"/>
  </g>
</svg>`;

const A2UI_LIVE_ORGANIZE_GLYPH = `<svg class="icon a2ui-live-glyph a2ui-organize-glyph" data-glyph="organize" viewBox="0 0 24 24" aria-hidden="true">
  <g class="og-s1">
    <g class="og-grid">
      <rect class="og-t1" x="5.2" y="5.2" width="5.2" height="5.2" rx="1.5"/>
      <rect class="og-t2" x="13.6" y="5.2" width="5.2" height="5.2" rx="1.5"/>
      <rect class="og-t3" x="13.6" y="13.6" width="5.2" height="5.2" rx="1.5"/>
      <rect class="og-t4" x="5.2" y="13.6" width="5.2" height="5.2" rx="1.5"/>
    </g>
  </g>
  <g class="og-s2">
    <path class="og-e1" d="M12 5.4 18.2 16.4"/>
    <path class="og-e2" d="M18.2 16.4 5.8 16.4"/>
    <path class="og-e3" d="M5.8 16.4 12 5.4"/>
    <circle class="og-n1" cx="12" cy="5.4" r="1.85"/>
    <circle class="og-n2" cx="18.2" cy="16.4" r="1.85"/>
    <circle class="og-n3" cx="5.8" cy="16.4" r="1.85"/>
    <circle class="og-nc" cx="12" cy="12.6" r="1.55"/>
  </g>
  <g class="og-s3">
    <path class="og-w1" d="M5.6 6.4v11.2"/>
    <path class="og-w2" d="M9.9 5.2v13.6"/>
    <path class="og-w3" d="M14.1 5.2v13.6"/>
    <path class="og-w4" d="M18.4 6.4v11.2"/>
  </g>
  <g class="og-s4">
    <path class="og-l1" d="M4.4 6.8h15.2"/>
    <path class="og-l2" d="M4.4 12h11.8"/>
    <path class="og-l3" d="M4.4 17.2h8.2"/>
    <path class="og-dot" d="M17.6 13.6 18.4 16 20.8 16.8 18.4 17.6 17.6 20 16.8 17.6 14.4 16.8 16.8 16Z"/>
  </g>
</svg>`;

const A2UI_LIVE_VERIFY_GLYPH = `<svg class="icon a2ui-live-glyph a2ui-verify-glyph" data-glyph="verify" viewBox="0 0 24 24" aria-hidden="true">
  <path class="vf-shield" d="M12 2.8 4.4 6v5.4c0 4.6 3.2 8.2 7.6 9.8 4.4-1.6 7.6-5.2 7.6-9.8V6Z"/>
  <path class="vf-scan" d="M7.4 9.2h9.2"/>
  <path class="vf-check" d="M8.4 12.2 10.9 14.7 15.8 9.5"/>
</svg>`;

const A2UI_LIVE_REPLY_GLYPH = `<svg class="icon a2ui-live-glyph a2ui-reply-glyph" data-glyph="reply" viewBox="0 0 24 24" aria-hidden="true">
  <path class="rp-bubble" d="M4 6.2A2.8 2.8 0 0 1 6.8 3.4h10.4A2.8 2.8 0 0 1 20 6.2v7.2a2.8 2.8 0 0 1-2.8 2.8H9.8l-4 3.2c-.45.36-1.12.04-1.12-.54V16A2.6 2.6 0 0 1 4 13.4Z"/>
  <circle class="rp-d1" cx="8.6" cy="9.8" r="1.2"/>
  <circle class="rp-d2" cx="12" cy="9.8" r="1.2"/>
  <circle class="rp-d3" cx="15.4" cy="9.8" r="1.2"/>
</svg>`;

const A2UI_LIVE_GLYPH_MAP = {
  think: A2UI_LIVE_THINK_GLYPH,
  book: A2UI_LIVE_BOOK_GLYPH,
  tool: A2UI_LIVE_TOOL_GLYPH,
  search: A2UI_LIVE_SEARCH_GLYPH,
  edit: A2UI_LIVE_EDIT_GLYPH,
  code: A2UI_LIVE_CODE_GLYPH,
  browser: A2UI_LIVE_BROWSER_GLYPH,
  organize: A2UI_LIVE_ORGANIZE_GLYPH,
  verify: A2UI_LIVE_VERIFY_GLYPH,
  reply: A2UI_LIVE_REPLY_GLYPH,
};

const A2UI_ALL_LIVE_GLYPHS_HTML = [
  A2UI_LIVE_THINK_GLYPH,
  A2UI_LIVE_BOOK_GLYPH,
  A2UI_LIVE_TOOL_GLYPH,
  A2UI_LIVE_SEARCH_GLYPH,
  A2UI_LIVE_EDIT_GLYPH,
  A2UI_LIVE_CODE_GLYPH,
  A2UI_LIVE_BROWSER_GLYPH,
  A2UI_LIVE_ORGANIZE_GLYPH,
].join('');

function a2uiResolveLiveActivityKind(mode, label, trailingTools, isStreamingFinal) {
  const arr = Array.isArray(trailingTools) ? trailingTools.filter(Boolean) : [];
  const runningTool = [...arr].reverse().find(t => t?.status === 'running') || null;
  const txt = String(label || '').trim();

  if (mode === 'working' && runningTool) {
    const p = a2uiHumanizeTool(runningTool);
    if (p.category === 'skill' || p.category === 'read') return 'book';
    if (p.category === 'research') return 'search';
    if (p.category === 'edit') return 'edit';
    if (p.category === 'browser') return 'browser';
    if (p.category === 'organize') return 'organize';
    if (p.category === 'action') return 'tool';
    if (p.category === 'command') return 'code';
  }

  if (/(?:阅读|读取|翻阅|查阅).*(?:技能|skill|文档|规范|手册|说明|知识库|文件)|skill\.md|\b(?:read_file|view_file|reading|inspecting|reviewing\s+(?:docs?|spec|skill|file|guide))\b/i.test(txt)) return 'book';
  if (/(?:加载|调用|连接|初始化|挂载|装配).*(?:工具|tool|mcp|插件|服务|引擎)|^(?:正在)?(?:调用|加载)\b|\b(?:mcp__|tool_call|plugin|webhook|connector|invoking)\b/i.test(txt)) return 'tool';
  if (/(?:检索|搜索|调研|查找|查询|扫描|定位引用|grep|search)|\b(?:find_by_name|ripgrep|lookup|scanning|investigating|querying|searching)\b/i.test(txt)) return 'search';
  if (/(?:修改|编辑|写入|更新|重构|修复|补齐|编写|创建文件|应用补丁)|\b(?:edit_file|write_file|patch|refactor|refactoring|updating|modifying|fixing|implementing|undo\s+history|value\s+assignment)/i.test(txt)) return 'edit';
  if (/(?:浏览器|网页|页面|截屏|截图|视口|点击页面|打开网页)|\b(?:browser|playwright|viewport|screenshot|navigate|clicking|webpage|dom\s+node)\b/i.test(txt)) return 'browser';
  if (isStreamingFinal || /(?:整理|梳理|汇总|总结|归纳|归类|排版|组织|起草|撰写|输出回复|复核|核对|对比|清单|结论)|\b(?:summariz\w*|synthesiz\w*|organiz\w*|drafting|compos\w*|verifying\s+result\w*|wrapping\s+up)\b/i.test(txt)) return 'organize';
  if (/(?:运行|执行|测试|验证|回归|编译|构建|语法|检查|终端|命令|单测|e2e)|\b(?:run_command|pytest|unittest|npm\s+run|tsc|eslint|compile|building|running\s+tests?|terminal|shell)\b/i.test(txt)) return 'code';
  if (mode === 'working') {
    if (arr.length) {
      const sum = a2uiSummarizeToolGroup(arr);
      if (sum.icon === 'book') return 'book';
      if (sum.icon === 'search') return 'search';
      if (sum.icon === 'edit') return 'edit';
      if (sum.icon === 'browser') return 'browser';
      if (sum.icon === 'wrench') return 'tool';
    }
    return 'code';
  }
  return 'think';
}

function renderA2uiToolGroupRow(block, keyPrefix = 'tg', idx = 0, opts = {}) {
  const tools = Array.isArray(block?.tools) ? block.tools : [];
  if (!tools.length && !block?.summary) return '';
  const computed = a2uiSummarizeToolGroup(tools);
  const status = block?.status || computed.status || 'ok';
  const summary = String(block?.summary || computed.summary || '已完成工具操作').trim();
  const rawIcon = block?.icon || computed.icon || '';
  const iconKind = status === 'error'
    ? 'alert'
    : ((rawIcon && rawIcon !== 'tool') ? rawIcon : (status === 'running' ? 'terminal' : 'wrench'));
  const liveKind = status === 'running'
    ? a2uiResolveLiveActivityKind('working', summary, tools, false)
    : '';
  const iconSvg = status === 'running'
    ? (A2UI_LIVE_GLYPH_MAP[liveKind] || A2UI_LIVE_CODE_GLYPH)
    : (A2UI_ICONS[iconKind] || A2UI_ICONS.wrench);
  const clockHtml = (status === 'running' && opts?.liveClockHtml) ? opts.liveClockHtml : '';
  const tgKey = `${keyPrefix}:${idx}`;
  const isOpen = A2UI_OPEN_TOOL_GROUPS.has(tgKey);

  if (!tools.length) {
    return `<div class="a2ui-tool-row is-static is-${esc(status)}">
      <span class="a2ui-tool-sum">${iconSvg}<span class="a2ui-tool-text${status === 'running' ? ' is-shimmer' : ''}">${esc(summary)}</span>${clockHtml}</span>
    </div>`;
  }

  const detailItemsHtml = a2uiRenderToolItemsHtml(tools);

  return `<details class="a2ui-tool-row is-${esc(status)}" data-a2ui-tool-key="${esc(tgKey)}"${isOpen ? ' open' : ''}>
    <summary class="a2ui-tool-sum">
      ${iconSvg}
      <span class="a2ui-tool-text${status === 'running' ? ' is-shimmer' : ''}">${esc(summary)}</span>
      ${clockHtml}
      <span class="a2ui-tool-chev" aria-hidden="true">›</span>
    </summary>
    <div class="a2ui-tool-drawer">${detailItemsHtml}</div>
  </details>`;
}

function renderA2uiSurface(block, opts = {}) {
  if (!block || block.type !== 'a2ui') return '';
  const comp = String(block.component || '').trim();
  const p = block.props && typeof block.props === 'object' ? block.props : {};

  if (['veeco.proposal', 'veeco.task_candidate', 'veeco.task_status', 'veeco.engine_status'].includes(comp)) {
    const legacyKind = String(p.kind || '').trim();
    const legacyId = String(p.id || '').trim();
    if (opts.dedupeCardKey && typeof opts.shouldRenderCard === 'function') {
      if (!opts.shouldRenderCard(`${legacyKind}:${legacyId}`)) return '';
    }
    if (typeof renderInlineCard === 'function') {
      return renderInlineCard({ kind: legacyKind, id: legacyId, note: p.note || '' });
    }
    return '';
  }

  if (comp === 'veeco.metric_grid') {
    const items = Array.isArray(p.items) ? p.items.slice(0, 6) : [];
    if (!items.length) return '';
    return `<section class="a2ui-card a2ui-metric-grid" aria-label="${esc(p.title || '关键指标')}">
      ${p.title ? `<div class="a2ui-card-kicker">${esc(p.title)}</div>` : ''}
      <div class="a2ui-metrics">
        ${items.map(it => {
          const tone = ['ok', 'warn', 'err'].includes(it?.tone) ? ` is-${it.tone}` : '';
          return `<div class="a2ui-metric-cell">
            <span class="a2ui-metric-lbl">${esc(it?.label || '')}</span>
            <strong class="a2ui-metric-val">${esc(it?.value ?? '')}</strong>
            ${it?.delta ? `<small class="a2ui-metric-delta${tone}">${esc(it.delta)}</small>` : ''}
          </div>`;
        }).join('')}
      </div>
    </section>`;
  }

  if (comp === 'veeco.callout') {
    const tone = ['ok', 'warn', 'err', 'info'].includes(p.tone) ? p.tone : 'neutral';
    return `<aside class="a2ui-card a2ui-callout is-${esc(tone)}">
      ${p.title ? `<strong class="a2ui-callout-title">${esc(p.title)}</strong>` : ''}
      ${p.body ? `<p class="a2ui-callout-body">${esc(p.body)}</p>` : ''}
    </aside>`;
  }

  if (comp === 'veeco.decision_matrix') {
    const cols = Array.isArray(p.columns) ? p.columns.slice(0, 6) : [];
    const rows = Array.isArray(p.rows) ? p.rows.slice(0, 12) : [];
    if (!cols.length || !rows.length) return '';
    return `<section class="a2ui-card a2ui-matrix">
      ${p.title ? `<div class="a2ui-card-kicker">${esc(p.title)}</div>` : ''}
      <div class="doc-table-wrap">
        <table class="doc-table">
          <thead><tr>${cols.map(c => `<th>${esc(c)}</th>`).join('')}</tr></thead>
          <tbody>
            ${rows.map(r => {
              const cells = Array.isArray(r) ? r : (Array.isArray(r?.cells) ? r.cells : []);
              return `<tr>${cols.map((_, ci) => `<td>${esc(cells[ci] ?? '')}</td>`).join('')}</tr>`;
            }).join('')}
          </tbody>
        </table>
      </div>
      ${p.recommendation ? `<p class="a2ui-matrix-rec">${esc(p.recommendation)}</p>` : ''}
    </section>`;
  }

  if (comp === 'veeco.artifact_preview') {
    const aid = String(p.artifact_id || p.id || '').trim();
    const title = String(p.title || p.name || '打开产物预览').trim();
    const subtitle = String(p.subtitle || p.summary || '').trim();
    return `<div class="a2ui-proto-inline">
      <button type="button" class="a2ui-proto-link" ${aid ? `data-cmd="ctxpreviewartifact" data-key="${esc(aid)}"` : ''}>
        ${A2UI_ICONS.codeProto}
        <span class="a2ui-proto-link-title">${esc(title)}</span>
      </button>
      ${subtitle ? `<span class="a2ui-proto-sep" aria-hidden="true">·</span><span class="a2ui-proto-desc">${esc(subtitle)}</span>` : ''}
    </div>`;
  }

  if (comp === 'veeco.goal_pulse') {
    const items = Array.isArray(p.items) ? p.items.slice(0, 12) : [];
    const scopeLbl = String(p.scope_label || '全部工作线').trim();
    const riskCnt = Number(p.risk_count || 0);
    const inProgCnt = Number(p.in_progress_count || 0);
    const notStartedCnt = Number(p.not_started_count || 0);
    const verifyCnt = Number(p.verify_count || 0);
    const doneCnt = Number(p.done_count || 0);
    const escalatePrompt = String(p.escalate_prompt || '').trim();
    const statPills = [];
    if (riskCnt > 0) statPills.push(`<span class="a2ui-pv-pill is-risk">${riskCnt} 风险</span>`);
    if (inProgCnt > 0) statPills.push(`<span class="a2ui-pv-pill is-run">${inProgCnt} 进行中</span>`);
    if (notStartedCnt > 0) statPills.push(`<span class="a2ui-pv-pill is-idle">${notStartedCnt} 未开始</span>`);
    if (verifyCnt > 0) statPills.push(`<span class="a2ui-pv-pill is-warn">${verifyCnt} 待验收</span>`);
    if (doneCnt > 0) statPills.push(`<span class="a2ui-pv-pill is-muted">已完成 ${doneCnt}</span>`);

    const rowsHtml = items.length
      ? items.map(it => {
          const gid = String(it?.goal_id || '').trim();
          const st = ['risk', 'verify', 'in_progress', 'not_started'].includes(it?.state) ? it.state : 'in_progress';
          const pct = Math.max(0, Math.min(100, Number(it?.pct || 0)));
          const tPct = Number(it?.time_pct);
          const showTick = Number.isFinite(tPct) && tPct >= 2 && tPct <= 99;
          const focusNode = String(it?.focus_node_id || '').trim();
          const launchNode = String(it?.launch_node_id || '').trim();
          const lineName = String(it?.line_name || '').trim();
          const detailTxt = String(it?.detail_text || '').trim();
          const nodeSum = String(it?.node_summary || '').trim();
          let primaryBtn = '';
          if (st === 'not_started' && gid && launchNode) {
            primaryBtn = `<button type="button" class="a2ui-pv-btn is-primary" data-cmd="botgoalnodelaunch" data-goal="${esc(gid)}" data-node="${esc(launchNode)}">启动首节点</button>`;
          } else if (st === 'verify' && gid) {
            primaryBtn = `<button type="button" class="a2ui-pv-btn is-primary" data-cmd="botgoalact" data-key="${esc(gid)}" data-act="complete">验收达成</button>`;
          } else if (gid) {
            primaryBtn = `<button type="button" class="a2ui-pv-btn" data-cmd="botgoalact" data-key="${esc(gid)}" data-act="complete" title="直接标记专项验收达成">验收</button>`;
          }
          const openBtn = gid
            ? `<button type="button" class="a2ui-pv-btn" data-cmd="botgoalopen" data-key="${esc(gid)}" data-node="${esc(focusNode)}">${st === 'risk' ? '排查卡点 ↗' : '专项树 ↗'}</button>`
            : '';
          return `<div class="a2ui-gp-row is-${st}" data-goal-id="${esc(gid)}">
            <div class="a2ui-gp-top">
              <div class="a2ui-gp-title-wrap">
                <span class="a2ui-pv-dot is-${st}" aria-hidden="true"></span>
                <span class="a2ui-gp-badge is-${st}">${esc(it?.state_label || '')}</span>
                <button type="button" class="a2ui-gp-title-btn" ${gid ? `data-cmd="botgoalopen" data-key="${esc(gid)}" data-node="${esc(focusNode)}"` : ''}>${esc(it?.title || '')}</button>
              </div>
              <div class="a2ui-gp-meta-r">
                ${lineName ? `<span class="a2ui-pv-proj">${esc(lineName)}</span>` : ''}
                <strong class="a2ui-gp-pct is-${st}">${pct}%</strong>
              </div>
            </div>
            <div class="a2ui-gp-bar" role="progressbar" aria-valuenow="${pct}" aria-valuemin="0" aria-valuemax="100">
              <div class="a2ui-gp-fill is-${st}" data-bgt-width="${pct}%"></div>
              ${showTick ? `<div class="a2ui-gp-tick" data-bgt-left="${Math.round(tPct)}%" title="时间已消耗 ${Math.round(tPct)}%"></div>` : ''}
            </div>
            <div class="a2ui-gp-foot">
              <div class="a2ui-gp-sub">
                ${nodeSum ? `<span class="a2ui-gp-nodes">${esc(nodeSum)}</span>` : ''}
                ${detailTxt ? `<span class="a2ui-gp-detail${st === 'risk' ? ' is-risk' : ''}">${esc(detailTxt)}</span>` : ''}
              </div>
              <div class="a2ui-pv-acts">${primaryBtn}${openBtn}</div>
            </div>
          </div>`;
        }).join('')
      : `<div class="a2ui-pv-empty">
          <span>当前范围内暂无进行中专项${doneCnt > 0 ? `（已有 ${doneCnt} 个专项达成）` : ''}。</span>
          <button type="button" class="a2ui-pv-btn is-primary" data-cmd="botgoalopencreate">+ 发起专项</button>
        </div>`;

    const escalateHtml = escalatePrompt
      ? `<div class="a2ui-pv-foot-bar">
          <button type="button" class="a2ui-pv-escalate" data-cmd="botpulseescalate" data-prompt="${esc(escalatePrompt)}">
            <span>交由执行工位生成滞后专项排雷与赶工方案</span>
            <span aria-hidden="true">↗</span>
          </button>
        </div>`
      : '';

    if (typeof requestAnimationFrame === 'function' && typeof syncBotGoalsDom === 'function') {
      requestAnimationFrame(() => { if (typeof document !== 'undefined') syncBotGoalsDom(document); });
    }
    return `<section class="a2ui-card a2ui-pulse-card a2ui-goal-pulse" aria-label="专项与进展速览">
      <header class="a2ui-pv-head">
        <div class="a2ui-pv-head-l">
          <span class="a2ui-pv-kicker">专项与进展速览</span>
          <span class="a2ui-pv-scope">${esc(scopeLbl)}</span>
        </div>
        <div class="a2ui-pv-head-r">${statPills.join('')}</div>
      </header>
      <div class="a2ui-pv-list">${rowsHtml}</div>
      ${escalateHtml}
    </section>`;
  }

  if (comp === 'veeco.today_agenda') {
    const items = Array.isArray(p.items) ? p.items.slice(0, 10) : [];
    const scopeLbl = String(p.scope_label || '全部工作线').trim();
    const blkCnt = Number(p.blocker_count || 0);
    const verCnt = Number(p.verify_count || 0);
    const focCnt = Number(p.focus_count || 0);
    const pills = [];
    if (blkCnt > 0) pills.push(`<span class="a2ui-pv-pill is-risk">${blkCnt} 需清障</span>`);
    if (verCnt > 0) pills.push(`<span class="a2ui-pv-pill is-warn">${verCnt} 待验收/拍板</span>`);
    if (focCnt > 0) pills.push(`<span class="a2ui-pv-pill is-run">${focCnt} 待启动/推进</span>`);

    const rowsHtml = items.length
      ? items.map(it => {
          const lane = ['blocker', 'verify', 'launch', 'running'].includes(it?.lane) ? it.lane : 'running';
          const kind = String(it?.kind || 'matter').trim();
          const mid = String(it?.matter_id || '').trim();
          const gid = String(it?.goal_id || '').trim();
          const nid = String(it?.node_id || '').trim();
          const rev = Number(it?.revision || 1);
          const lineName = String(it?.line_name || '').trim();
          let actBtn = '';
          if (kind === 'matter_verify' && mid) {
            actBtn = `<button type="button" class="a2ui-pv-btn is-primary" data-cmd="botmatteract" data-matter="${esc(mid)}" data-action="accept" data-rev="${rev}">验收通过</button>`;
          } else if (kind === 'goal_node' && gid && nid) {
            actBtn = `<button type="button" class="a2ui-pv-btn is-primary" data-cmd="botgoalnodelaunch" data-goal="${esc(gid)}" data-node="${esc(nid)}">立即启动</button>`;
          } else if (kind === 'goal_risk' && gid) {
            actBtn = `<button type="button" class="a2ui-pv-btn" data-cmd="botgoalopen" data-key="${esc(gid)}" data-node="${esc(nid)}">查看风险 ↗</button>`;
          } else if (mid) {
            actBtn = `<button type="button" class="a2ui-pv-btn" data-cmd="botselectmatter" data-key="${esc(mid)}">${lane === 'blocker' ? '去处理' : '查看进度'}</button>`;
          }
          return `<div class="a2ui-ta-row is-${lane}">
            <div class="a2ui-ta-main">
              <div class="a2ui-ta-line1">
                <span class="a2ui-gp-badge is-lane-${lane}">${esc(it?.lane_label || '')}</span>
                <span class="a2ui-ta-title">${esc(it?.title || '')}</span>
              </div>
              ${it?.sub_text ? `<div class="a2ui-ta-sub">${esc(it.sub_text)}</div>` : ''}
            </div>
            <div class="a2ui-ta-right">
              ${lineName ? `<span class="a2ui-pv-proj">${esc(lineName)}</span>` : ''}
              ${actBtn}
            </div>
          </div>`;
        }).join('')
      : `<div class="a2ui-pv-empty"><span>今日暂无阻塞、待验收或急需启动的积压任务。</span></div>`;

    return `<section class="a2ui-card a2ui-pulse-card a2ui-today-agenda" aria-label="今日行动清单">
      <header class="a2ui-pv-head">
        <div class="a2ui-pv-head-l">
          <span class="a2ui-pv-kicker">今日优先行动清单</span>
          <span class="a2ui-pv-scope">${esc(scopeLbl)}</span>
        </div>
        <div class="a2ui-pv-head-r">${pills.join('')}</div>
      </header>
      <div class="a2ui-pv-list">${rowsHtml}</div>
    </section>`;
  }

  if (comp === 'veeco.project_radar') {
    const items = Array.isArray(p.items) ? p.items.slice(0, 8) : [];
    if (!items.length) return '';
    const riskP = Number(p.risk_projects || 0);
    const actP = Number(p.active_projects || 0);
    const unsP = Number(p.unstarted_projects || 0);
    const pills = [];
    if (riskP > 0) pills.push(`<span class="a2ui-pv-pill is-risk">${riskP} 风险</span>`);
    if (actP > 0) pills.push(`<span class="a2ui-pv-pill is-run">${actP} 推进中</span>`);
    if (unsP > 0) pills.push(`<span class="a2ui-pv-pill is-idle">${unsP} 未开始/待启动</span>`);

    const rowsHtml = items.map(it => {
      const lid = String(it?.line || '').trim();
      const topGid = String(it?.top_goal_id || '').trim();
      const st = ['risk', 'running', 'not_started', 'idle'].includes(it?.state) ? it.state : 'idle';
      const dotSt = st === 'running' ? 'in_progress' : st;
      return `<div class="a2ui-pr-row is-${st}">
        <div class="a2ui-pr-main">
          <div class="a2ui-ta-line1">
            <span class="a2ui-pv-dot is-${dotSt}" aria-hidden="true"></span>
            <strong class="a2ui-pr-name">${esc(it?.line_name || lid)}</strong>
            <span class="a2ui-gp-badge is-${dotSt}">${esc(it?.state_label || '')}</span>
          </div>
          <div class="a2ui-ta-sub">${esc(it?.summary_text || '')}</div>
          ${it?.risk_text ? `<div class="a2ui-gp-detail is-risk">${esc(it.risk_text)}</div>` : ''}
        </div>
        <div class="a2ui-pv-acts">
          ${topGid ? `<button type="button" class="a2ui-pv-btn" data-cmd="botgoalopen" data-key="${esc(topGid)}">专项树 ↗</button>` : ''}
          ${lid ? `<button type="button" class="a2ui-pv-btn" data-cmd="botpulseline" data-line="${esc(lid)}">聚焦项目</button>` : ''}
        </div>
      </div>`;
    }).join('');

    return `<section class="a2ui-card a2ui-pulse-card a2ui-project-radar" aria-label="项目推进盘点">
      <header class="a2ui-pv-head">
        <div class="a2ui-pv-head-l">
          <span class="a2ui-pv-kicker">项目进展与未开始盘点</span>
        </div>
        <div class="a2ui-pv-head-r">${pills.join('')}</div>
      </header>
      <div class="a2ui-pv-list">${rowsHtml}</div>
    </section>`;
  }

  return '';
}

function renderA2uiProseHtml(text, flow = 'brief', opts = {}) {
  let raw = String(text || '');
  if (!raw.trim()) return '';
  if (opts.isStreaming && typeof stabilizeStreamingMarkdown === 'function') {
    raw = stabilizeStreamingMarkdown(raw);
    if (!raw.trim()) return '';
  } else if (opts.stripProtocol && typeof stripStreamingProtocolTags === 'function') {
    raw = stripStreamingProtocolTags(raw);
    if (!raw.trim()) return '';
  }
  const suppressDiff = opts?.suppressDiff !== false;
  if (opts.renderRichText && typeof renderOfficeRichText === 'function') {
    return renderOfficeRichText(flow || 'brief', raw, 0, { suppressDiff });
  }
  if (typeof markdown === 'function') {
    return markdown(raw, { suppressDiff });
  }
  return `<p>${esc(raw)}</p>`;
}

/**
 * In-place child differ for a streaming `.a2ui-prose-seg`: preserves already-settled
 * paragraphs, headings, code cards, diff cards, and earlier `<li>` items untouched in DOM
 * so horizontal scroll, text selection, and layout stay completely stable while trailing text streams.
 */
function a2uiPatchProseChildren(segEl, innerHtml) {
  if (!segEl) return;
  const tpl = document.createElement('template');
  tpl.innerHTML = String(innerHtml || '').trim();
  const nextChildren = Array.from(tpl.content.children);
  const patchListInPlace = (curList, nextList) => {
    const nextItems = Array.from(nextList.children);
    while (curList.children.length > nextItems.length) {
      curList.lastElementChild.remove();
    }
    for (let j = 0; j < nextItems.length; j++) {
      const curLi = curList.children[j];
      const nextLi = nextItems[j];
      if (!curLi) {
        curList.appendChild(nextLi);
      } else if (curLi.outerHTML !== nextLi.outerHTML) {
        curLi.replaceWith(nextLi);
      }
    }
  };
  while (segEl.children.length > nextChildren.length) {
    segEl.lastElementChild.remove();
  }
  for (let i = 0; i < nextChildren.length; i++) {
    const curChild = segEl.children[i];
    const nextChild = nextChildren[i];
    if (!curChild) {
      segEl.appendChild(nextChild);
    } else if (curChild.outerHTML === nextChild.outerHTML) {
      // Already settled block (diff card, code card, heading, paragraph, list): keep exact DOM node!
      continue;
    } else if (
      (curChild.tagName === 'UL' || curChild.tagName === 'OL')
      && curChild.tagName === nextChild.tagName
      && curChild.className === nextChild.className
    ) {
      patchListInPlace(curChild, nextChild);
    } else {
      curChild.replaceWith(nextChild);
    }
  }
}

/**
 * Split a turn's `blocks[]` into:
 *  - `leadHtml`: interleaved commentary prose + compact tool_group rows + mid-turn A2UI surfaces
 *  - `finalText`: final deliverable prose (so callers like `sessionView` can keep `.theater-msg.is-delivery` around it)
 *  - `tailCardsHtml`: trailing A2UI catalog cards
 */
function partitionTurnBlocks(blocks, fallbackText = '', opts = {}) {
  const keyPrefix = opts.keyPrefix || 'turn';
  const flow = opts.flow || 'brief';
  const list = Array.isArray(blocks) && blocks.length
    ? blocks
    : (fallbackText ? [{ type: 'text', text: fallbackText, role: 'final' }] : []);

  // Find index of the last text block (represents final synthesis when force_done)
  let lastTextIdx = -1;
  let lastToolGroupIdx = -1;
  for (let i = list.length - 1; i >= 0; i--) {
    if (lastTextIdx < 0 && list[i] && list[i].type === 'text' && String(list[i].text || '').trim()) {
      lastTextIdx = i;
    }
    if (lastToolGroupIdx < 0 && list[i] && list[i].type === 'tool_group') {
      lastToolGroupIdx = i;
    }
  }

  const processParts = [];
  const deliverableLeadParts = [];
  const tailCards = [];
  let finalText = '';

  const resolvedFinal = (opts.separateFinalText && lastTextIdx >= 0)
    ? String(list[lastTextIdx]?.text || '')
    : '';

  list.forEach((blk, idx) => {
    if (!blk || typeof blk !== 'object') return;
    if (blk.type === 'tool_group') {
      const html = renderA2uiToolGroupRow(blk, keyPrefix, idx);
      if (html) processParts.push(html);
      return;
    }
    if (blk.type === 'text') {
      const txt = String(blk.text || '');
      if (!txt.trim()) return;
      if (opts.separateFinalText && idx === lastTextIdx && (!opts.isLive || blk.role !== 'commentary')) {
        finalText = txt;
        return;
      }
      if (resolvedFinal && txt.trim() === resolvedFinal.trim()) return;
      const hasLaterA2ui = list.some((b, j) => j > idx && b && b.type === 'a2ui');
      const isPreFinalProcess = !opts.isLive && (
        idx <= lastToolGroupIdx
        || (blk.role === 'commentary' && lastTextIdx >= 0 && idx < lastTextIdx && !hasLaterA2ui)
      );
      const segHtml = `<div class="a2ui-prose-seg reading${isPreFinalProcess ? ' is-commentary' : ''}">${renderA2uiProseHtml(txt, flow, { renderRichText: opts.renderRichText !== false })}</div>`;
      if (isPreFinalProcess) processParts.push(segHtml);
      else deliverableLeadParts.push(segHtml);
      return;
    }
    if (blk.type === 'a2ui') {
      const cardHtml = renderA2uiSurface(blk, opts);
      if (!cardHtml) return;
      if (lastTextIdx >= 0 && idx > lastTextIdx) tailCards.push(cardHtml);
      else if (!opts.isLive && idx < lastToolGroupIdx) processParts.push(cardHtml);
      else deliverableLeadParts.push(cardHtml);
    }
  });

  if (opts.separateFinalText && !finalText && fallbackText) {
    finalText = fallbackText;
  }

  const hasDeliverable = Boolean(
    deliverableLeadParts.length
    || String(finalText || '').trim()
    || tailCards.length
  );
  let processFoldHtml = '';
  if (processParts.length) {
    const wfKey = `wf:${keyPrefix}`;
    const isWfOpen = !hasDeliverable || A2UI_OPEN_WORKED_FOLDS.has(wfKey);
    const durLabel = a2uiFormatWorkedDuration(opts.workedSec);
    const sumLabel = durLabel ? `已工作 ${durLabel}` : '查看思考与执行过程';
    processFoldHtml = `<details class="a2ui-worked-fold" data-a2ui-worked-key="${esc(wfKey)}"${isWfOpen ? ' open' : ''}>
      <summary class="a2ui-worked-sum">
        <span class="a2ui-worked-label">${esc(sumLabel)}</span>
        <span class="a2ui-worked-chev" aria-hidden="true">›</span>
      </summary>
      <div class="a2ui-worked-body">${processParts.join('')}</div>
    </details>`;
  }

  const combinedLead = (processFoldHtml ? [processFoldHtml, ...deliverableLeadParts] : deliverableLeadParts).join('');
  return {
    leadHtml: combinedLead,
    finalText,
    tailCardsHtml: tailCards.length ? `<div class="inline-cards a2ui-cards-stack">${tailCards.join('')}</div>` : '',
    hasInterleavedLead: Boolean(combinedLead),
  };
}

function a2uiExtractThinkingSummary(rawThinking) {
  const src = String(rawThinking || '').trim();
  if (!src) return '';
  const lines = src.split('\n').map(x => x.trim()).filter(Boolean);
  if (!lines.length) return '';
  const isTrivial = (s) => /^(?:思考中|思考|分析中|推理中|thinking|thought|plan|reasoning)[.。…:：]*$/iu.test(s);
  const stripMd = (s) => s
    .replace(/^\s*(?:#{1,6}\s+|[-*•+]\s+|\d+[.)、]\s+|>\s+)+/, '')
    .replace(/\*\*([^*]+)\*\*/g, '$1')
    .replace(/`([^`]+)`/g, '$1')
    .replace(/\[([^\]]+)\]\([^)]+\)/g, '$1')
    .replace(/\s+/g, ' ')
    .trim();
  const isNoisyLine = (s) => (
    !s
    || s.length < 3
    || /^```/.test(s)
    || /^[{\[}|<>]/.test(s)
    || /^https?:\/\//i.test(s)
    || /\bmcp__[a-z0-9_]+/i.test(s)
    || /^(?:file:\/\/|\/Users\/|\/tmp\/|\/var\/)/i.test(s)
    || /(?:\s--[a-z0-9-]+|\s&&\s|\|\||<\/?[a-z]+>)/i.test(s)
  );
  // 1) Prefer latest standalone bold heading (**...**) or markdown heading (### ...)
  for (let i = lines.length - 1; i >= 0; i--) {
    const ln = lines[i];
    if (ln.startsWith('**') && ln.endsWith('**') && ln.length > 4 && ln.length <= 104) {
      const head = ln.replace(/^\*+|\*+$/g, '').trim();
      if (head && !isTrivial(head) && !isNoisyLine(head)) return head.slice(0, 44);
    }
    if (/^#{1,4}\s+\S/.test(ln) && ln.length <= 104) {
      const head = stripMd(ln);
      if (head && !isTrivial(head) && !isNoisyLine(head)) return head.slice(0, 44);
    }
  }
  // 2) Fallback: latest clean prose clause from recent reasoning lines
  const tailLines = lines.slice(-8);
  let inFence = false;
  for (let i = tailLines.length - 1; i >= 0; i--) {
    const rawLn = tailLines[i];
    if (/^```/.test(rawLn)) { inFence = !inFence; continue; }
    if (inFence) continue;
    let clean = stripMd(rawLn);
    if (isNoisyLine(clean) || isTrivial(clean)) continue;
    clean = clean
      .replace(/^(?:(?:好的|嗯|现在|接下来|那么|另外|注意)[,，:：\s]*|(?:好|行|先)[,，:：\s]+|(?:Let me|I will|I'll|I need to|Now let's|Now|First|Next|Okay|Wait|Alright)[,，:：\s]+)/iu, '')
      .trim();
    if (!clean || clean.length < 3 || isTrivial(clean)) continue;
    // Prefer first concise clause if line is long
    const clauseM = clean.match(/^(.{6,44}?)(?:[。！？；.!?;]|$)/u);
    const picked = (clauseM ? clauseM[1] : clean.slice(0, 44)).replace(/[,，:：、\s]+$/u, '').trim();
    if (picked.length >= 3 && !isTrivial(picked)) {
      return picked.length > 44 ? `${picked.slice(0, 43)}…` : picked;
    }
  }
  return '';
}

function a2uiRenderToolItemsHtml(tools, opts = {}) {
  const arr = Array.isArray(tools) ? tools : [];
  const isLive = Boolean(opts?.isLive);
  const keyPrefix = String(opts?.keyPrefix || '');
  const catIconMap = {
    skill: 'book',
    research: 'search',
    read: 'doc',
    edit: 'edit',
    execute: 'terminal',
    browser: 'browser',
    organize: 'doc',
    action: 'wrench',
  };
  return arr.map((t, idx) => {
    const p = a2uiHumanizeTool(t);
    let icoCls = 'a2ui-tool-item-ico';
    let icoHtml = '';
    if (isLive) {
      if (p.status === 'running') {
        icoCls += ' is-running';
        icoHtml = '<span class="a2ui-tool-live-dot"></span>';
      } else if (p.status === 'error') {
        icoCls += ' is-error';
        icoHtml = A2UI_ICONS.alert;
      } else {
        icoCls += ' is-done';
        icoHtml = A2UI_ICONS.check;
      }
    } else {
      const icoKey = p.status === 'error' ? 'alert' : (catIconMap[p.category] || 'wrench');
      icoHtml = A2UI_ICONS[icoKey] || A2UI_ICONS.wrench;
    }
    const diffHtml = (Number(t.added) > 0 || Number(t.removed) > 0)
      ? `<span class="a2ui-tool-diff"><span class="is-add">+${Number(t.added || 0)}</span><span class="is-del">-${Number(t.removed || 0)}</span></span>`
      : '';
    const cmdLine = String(t.cmd || '').trim();
    const outTxt = String(t.output || '').trim();
    const verbTxt = (isLive && p.status === 'running' && p.verb) ? `正在${p.verb}` : p.verb;
    const rowInner = `<span class="${icoCls}" aria-hidden="true">${icoHtml}</span>${verbTxt ? `<span class="a2ui-tool-verb">${esc(verbTxt)}</span>` : ''}<span class="a2ui-tool-target truncate">${esc(p.target)}</span>${t.range ? `<span class="a2ui-tool-range">${esc(t.range)}</span>` : ''}${diffHtml}`;
    if (cmdLine || outTxt) {
      const itemKey = (isLive && keyPrefix) ? `${keyPrefix}:${t.call_id || idx}` : '';
      const isItemOpen = itemKey && A2UI_OPEN_LIVE_TOOL_ITEMS.has(itemKey);
      return `<details class="a2ui-tool-item is-expandable is-${esc(p.status)}"${itemKey ? ` data-tool-item-key="${esc(itemKey)}"` : ''}${isItemOpen ? ' open' : ''}>
        <summary class="a2ui-tool-item-main">${rowInner}<span class="a2ui-tool-item-chev" aria-hidden="true">›</span></summary>
        <div class="a2ui-tool-item-body">
          ${cmdLine ? `<code class="a2ui-tool-cmd truncate">$ ${esc(cmdLine)}</code>` : ''}
          ${outTxt ? `<pre class="a2ui-tool-out">${esc(outTxt.slice(0, 480))}</pre>` : ''}
        </div>
      </details>`;
    }
    return `<div class="a2ui-tool-item is-${esc(p.status)}"><div class="a2ui-tool-item-main">${rowInner}</div></div>`;
  }).join('');
}

function a2uiLiveMotifIndex(tid) {
  const s = String(tid || '');
  let h = 0;
  for (let i = 0; i < s.length; i += 1) {
    h = ((h * 31) + s.charCodeAt(i)) & 0x7fffffff;
  }
  return String(h % 4);
}

function a2uiFormatCompactElapsed(sec) {
  const s = Math.max(0, Math.round(Number(sec) || 0));
  return s < 60 ? `${s}s` : `${Math.floor(s / 60)}m ${String(s % 60).padStart(2, '0')}s`;
}

function a2uiInferAdvancingPhrase(trailingTools, allTools) {
  const pool = (Array.isArray(trailingTools) && trailingTools.length)
    ? trailingTools
    : (Array.isArray(allTools) ? allTools : []);
  const lastDone = [...pool].reverse().find(t => t && t.status !== 'running') || null;
  if (!lastDone) return '处理执行结果并推进下一步';
  const p = a2uiHumanizeTool(lastDone);
  if (p.category === 'command') return '核对运行结果并推进';
  if (p.category === 'edit') return '核对改动并继续执行';
  if (p.category === 'browser') return '核对页面状态并继续';
  if (p.category === 'research' || p.category === 'read' || p.category === 'skill') {
    return '结合查阅结果推进下一步';
  }
  return '处理执行结果并推进下一步';
}

function a2uiBuildLiveTailSpec(tid, st, trailingToolBlocks, isStreamingFinal, opts = {}) {
  const trailingTools = [];
  let explicitRunningSummary = '';
  for (const tb of (Array.isArray(trailingToolBlocks) ? trailingToolBlocks : [])) {
    if (Array.isArray(tb?.tools) && tb.tools.length) {
      trailingTools.push(...tb.tools);
    }
    const isBlkRunning = tb?.status === 'running' || (Array.isArray(tb?.tools) && tb.tools.some(t => t?.status === 'running'));
    if (isBlkRunning && tb?.summary) explicitRunningSummary = String(tb.summary).trim();
  }
  const hasRunningTool = trailingTools.some(t => t?.status === 'running')
    || (Array.isArray(trailingToolBlocks) && trailingToolBlocks.some(tb => tb?.status === 'running'));
  const doneCount = trailingTools.filter(t => t?.status !== 'running').length;
  const totalCount = trailingTools.length;
  const priorDoneCount = Array.isArray(st?.tools)
    ? st.tools.filter(t => t && t.status !== 'running').length
    : 0;
  const effectiveDoneCount = Math.max(doneCount, priorDoneCount);
  const holdWorking = Boolean(
    !hasRunningTool
    && !isStreamingFinal
    && st?._toolEndHoldUntil
    && Date.now() < Number(st._toolEndHoldUntil)
    && st?._lastWorkingLabel
  );
  const rawThinkingSlice = String(st?.thinking || '').slice(Number(st?._thinkingBaseLen || 0));
  const thinkingHint = String(st?.thinkingHint || '').trim() || a2uiExtractThinkingSummary(rawThinkingSlice);
  const isGenericThinkingText = (s) => /^(?:思考中|正在思考|继续思考中?|分析中|推理中|thinking)[.。…:：\s]*$/iu.test(String(s || '').trim());

  let phase = 'thinking';
  let phaseLabel = '思考中';
  let mode = 'thinking';
  let label = '';
  let liveKind = 'think';

  if (hasRunningTool) {
    phase = 'executing';
    phaseLabel = '执行中';
    mode = 'working';
    const computed = trailingTools.length ? a2uiSummarizeToolGroup(trailingTools) : null;
    const rawRun = explicitRunningSummary || computed?.summary || String(st?.statusLine || '').trim();
    label = a2uiSanitizeLiveStatus(rawRun, '正在执行任务步骤') || '正在执行任务步骤';
    liveKind = a2uiResolveLiveActivityKind('working', label, trailingTools, false);
    if (st) {
      st._lastWorkingLabel = label;
      st._lastWorkingKind = liveKind;
    }
  } else if (holdWorking) {
    phase = 'executing';
    phaseLabel = '执行中';
    mode = 'working';
    label = String(st._lastWorkingLabel || '正在执行任务步骤');
    liveKind = String(st._lastWorkingKind || a2uiResolveLiveActivityKind('working', label, trailingTools, false));
  } else if (isStreamingFinal) {
    phase = 'responding';
    phaseLabel = '回复中';
    mode = 'working';
    const rawStreamTxt = String(st?.text || '');
    const isGeneratingQa = typeof hasStreamingQuestionTag === 'function'
      ? hasStreamingQuestionTag(rawStreamTxt)
      : (rawStreamTxt.includes('[VEECO_QUESTION') && /\[VEECO_QUESTION\]/i.test(
        rawStreamTxt.split(/(```[\s\S]*?(?:```|$))/g).filter((_, idx) => idx % 2 === 0).join('\n')
      ));
    label = isGeneratingQa ? '正在生成交互式选项…' : '正在输出回复';
    liveKind = 'organize';
  } else if (effectiveDoneCount > 0) {
    phase = 'advancing';
    phaseLabel = '执行中';
    mode = 'working';
    const rawStatus = String(st?.statusLine || '').trim();
    const cleanStatus = a2uiSanitizeLiveStatus(rawStatus, '');
    const cleanNoDots = cleanStatus.replace(/(?:\.\.\.|…)+$/g, '').trim();
    if (cleanNoDots && !isGenericThinkingText(cleanNoDots)) {
      label = cleanNoDots;
    } else if (thinkingHint) {
      label = thinkingHint;
    } else {
      label = a2uiInferAdvancingPhrase(trailingTools, st?.tools);
    }
    const inferredKind = a2uiResolveLiveActivityKind('thinking', label, [], false);
    liveKind = (inferredKind && inferredKind !== 'think') ? inferredKind : 'organize';
  } else {
    phase = 'thinking';
    phaseLabel = '思考中';
    mode = 'thinking';
    const rawStatus = String(st?.statusLine || '').trim();
    const cleanStatus = a2uiSanitizeLiveStatus(rawStatus, '');
    const cleanNoDots = cleanStatus.replace(/(?:\.\.\.|…)+$/g, '').trim();
    if (cleanNoDots && !isGenericThinkingText(cleanNoDots)) {
      label = cleanNoDots;
      liveKind = a2uiResolveLiveActivityKind('thinking', label, [], false);
    } else if (thinkingHint) {
      label = thinkingHint;
      liveKind = 'think';
    } else {
      label = '分析问题与上下文';
      liveKind = 'think';
    }
  }
  if (phase === 'thinking' || phase === 'advancing') {
    label = label.replace(/(?:\.\.\.|…)+$/g, '').trim() || (phase === 'advancing' ? '处理执行结果并推进下一步' : '分析问题与上下文');
  }
  let stepMeta = '';
  if (phase === 'executing' && totalCount > 0) {
    stepMeta = `第 ${doneCount + 1} 步`;
  } else if (effectiveDoneCount > 0) {
    stepMeta = `已完成 ${doneCount > 0 ? doneCount : effectiveDoneCount} 步`;
  }
  const nowSec = Math.floor(Date.now() / 1000);
  const rawStarted = Number(opts?.startedAt || 0);
  if (st) {
    if (!st._startedAt) {
      st._startedAt = rawStarted > 0 ? rawStarted : nowSec;
    } else if (rawStarted > 0 && rawStarted < st._startedAt) {
      st._startedAt = rawStarted;
    }
  }
  const startedAt = Number(st?._startedAt || rawStarted || nowSec);
  const clockLabel = a2uiFormatCompactElapsed(Math.max(0, nowSec - startedAt));
  const hasDrawer = trailingTools.length > 0;
  const drawerSig = trailingTools.map(t => `${t.status || ''}:${t.label || t.name || ''}:${(t.output || '').length}:${t.added || 0}:${t.removed || 0}`).join(',');
  return {
    mode,
    phase,
    phaseLabel,
    liveKind,
    motif: a2uiLiveMotifIndex(tid),
    label,
    stepMeta,
    startedAt,
    clockLabel,
    hasDrawer,
    tools: trailingTools,
    drawerSig,
    tgKey: `live-tail:${tid}`,
  };
}

function a2uiRenderLiveTailHtml(spec) {
  const isOpen = spec.hasDrawer && !A2UI_COLLAPSED_LIVE_TAILS.has(spec.tgKey);
  const phaseCls = spec.phase === 'advancing'
    ? ' is-advancing'
    : (spec.phase === 'responding' ? ' is-responding' : '');
  const cls = `a2ui-live-tail is-${spec.mode}${phaseCls}${spec.hasDrawer ? '' : ' is-static'}`;
  const drawerHtml = spec.hasDrawer
    ? `<div class="a2ui-tool-drawer is-live-steps">${a2uiRenderToolItemsHtml(spec.tools, { isLive: true, keyPrefix: spec.tgKey })}</div>`
    : '';
  return `<details class="${cls}" data-live-key="tail" data-live-phase="${esc(spec.phase || 'thinking')}" data-live-kind="${esc(spec.liveKind || 'think')}" data-live-motif="${esc(spec.motif || '0')}" data-a2ui-tool-key="${esc(spec.tgKey)}" data-tail-drawer-sig="${esc(spec.drawerSig)}"${isOpen ? ' open' : ''}>
    <summary class="a2ui-live-tail-sum" role="status" aria-live="polite">
      <span class="a2ui-live-glyph-slot" aria-hidden="true">${A2UI_ALL_LIVE_GLYPHS_HTML}</span>
      <span class="a2ui-live-phase-pill" data-phase="${esc(spec.phase || 'thinking')}">${esc(spec.phaseLabel || '思考中')}</span>
      <span class="a2ui-live-tail-text is-shimmer">${esc(spec.label)}</span>
      <span class="a2ui-live-dots" aria-hidden="true"><span>.</span><span>.</span><span>.</span></span>
      <span class="a2ui-live-step-meta"${spec.stepMeta ? '' : ' hidden'}>${esc(spec.stepMeta || '')}</span>
      <span class="a2ui-live-clock" data-compact="1" data-live-elapsed="${esc(spec.startedAt)}">${esc(spec.clockLabel)}</span>
      <span class="a2ui-live-chev" aria-hidden="true">›</span>
    </summary>
    ${drawerHtml}
  </details>`;
}

/**
 * Render live SSE streaming `st.blocks` (settled milestone prose/tools + one fixed bottom Thinking/Working status slot).
 */
function renderLiveInterleavedStreamHtml(tid, flow, streamState, opts = {}) {
  const st = streamState || {};
  const blocks = Array.isArray(st.blocks) ? st.blocks : [];
  const fullTxt = String(st.text || '');
  const shownLen = typeof st.shownLen === 'number' ? st.shownLen : fullTxt.length;
  const isLive = opts?.isLive !== false;

  // Fallback when backend has no structured blocks yet
  if (!blocks.length) {
    const visibleTxt = fullTxt.slice(0, shownLen);
    if (!visibleTxt.trim()) return '';
    const tailSpec = a2uiBuildLiveTailSpec(tid, st, [], true, opts);
    return `<div class="a2ui-prose-seg reading" data-live-key="b:0">${renderA2uiProseHtml(visibleTxt, flow, { renderRichText: true, isStreaming: isLive })}</div>${isLive ? a2uiRenderLiveTailHtml(tailSpec) : ''}`;
  }

  let lastSettledIdx = -1;
  for (let i = blocks.length - 1; i >= 0; i--) {
    if (blocks[i] && blocks[i].type !== 'tool_group') {
      lastSettledIdx = i;
      break;
    }
  }
  const trailingToolBlocks = [];
  let budget = shownLen;
  const parts = [];

  blocks.forEach((blk, idx) => {
    if (!blk) return;
    if (blk.type === 'tool_group') {
      // Absorb trailing tool_group(s) (no prose/card after them) into the single fixed bottom status slot
      // so live view never flip-flops between 1 line and 2 lines during tool calls.
      if (isLive && idx > lastSettledIdx) {
        trailingToolBlocks.push(blk);
        return;
      }
      const tgHtml = renderA2uiToolGroupRow(blk, `live:${tid}`, idx, {});
      if (tgHtml) parts.push({ key: `b:${idx}`, html: tgHtml });
      return;
    }
    if (blk.type === 'text') {
      const raw = String(blk.text || '');
      if (!raw) return;
      const take = budget >= raw.length ? raw : raw.slice(0, Math.max(0, budget));
      budget = Math.max(0, budget - raw.length - 2);
      if (!take.trim()) return;
      parts.push({
        key: `b:${idx}`,
        isText: true,
        role: blk.role || 'final',
        text: take,
      });
      return;
    }
    if (blk.type === 'a2ui') {
      const cHtml = renderA2uiSurface(blk, {});
      if (cHtml) parts.push({ key: `b:${idx}`, html: cHtml });
    }
  });

  const bodyHtml = parts.map((item, pIdx) => {
    if (!item.isText) return item.html.replace(/^<([a-z0-9-]+)/i, `<$1 data-live-key="${esc(item.key)}"`);
    const isActiveSeg = isLive && pIdx === parts.length - 1 && !trailingToolBlocks.length && !st._textClosed;
    return `<div class="a2ui-prose-seg reading${item.role === 'commentary' ? ' is-commentary' : ''}" data-live-key="${esc(item.key)}">${renderA2uiProseHtml(item.text, flow, { renderRichText: true, isStreaming: isActiveSeg, stripProtocol: isLive })}</div>`;
  }).join('');

  if (isLive && (parts.length || trailingToolBlocks.length)) {
    const lastBlk = blocks[blocks.length - 1];
    const isStreamingFinal = Boolean(lastBlk?.type === 'text' && !st._textClosed && !trailingToolBlocks.length);
    const tailSpec = a2uiBuildLiveTailSpec(tid, st, trailingToolBlocks, isStreamingFinal, opts);
    return bodyHtml + a2uiRenderLiveTailHtml(tailSpec);
  }
  return bodyHtml;
}

/**
 * In-place incremental live DOM patcher: keeps settled prose/tool blocks immutable
 * and mutates the single persistent `.a2ui-live-tail` slot in place between
 * `Thinking` (pure shimmer) and `Working` (animated code glyph + action),
 * achieving 0px vertical jitter and 0% animation reset.
 */
function patchLiveInterleavedStreamDom(draftEl, tid, flow, streamState, opts = {}) {
  if (!draftEl) return false;
  const st = streamState || {};
  const blocks = Array.isArray(st.blocks) ? st.blocks : [];
  const fullTxt = String(st.text || '');
  const shownLen = typeof st.shownLen === 'number' ? st.shownLen : fullTxt.length;
  const isLive = opts?.isLive !== false;

  const desired = [];
  const makeEl = (html) => {
    const tpl = document.createElement('template');
    tpl.innerHTML = html.trim();
    return tpl.content.firstElementChild;
  };
  const setTextCalm = (el, nextTxt) => {
    if (!el || el.textContent === nextTxt) return;
    el.textContent = nextTxt;
  };

  if (!blocks.length) {
    const visibleTxt = fullTxt.slice(0, shownLen);
    if (visibleTxt.trim()) {
      desired.push({
        key: 'b:0',
        kind: 'text',
        role: 'final',
        sig: `t:final:${isLive ? 1 : 0}:${visibleTxt.length}:${visibleTxt.slice(0, 24)}:${visibleTxt.slice(-24)}`,
        renderInner: () => renderA2uiProseHtml(visibleTxt, flow, { renderRichText: true, isStreaming: isLive }),
        render: () => `<div class="a2ui-prose-seg reading" data-live-key="b:0">${renderA2uiProseHtml(visibleTxt, flow, { renderRichText: true, isStreaming: isLive })}</div>`,
      });
      if (isLive) {
        const tailSpec = a2uiBuildLiveTailSpec(tid, st, [], true, opts);
        desired.push({
          key: 'tail',
          kind: 'tail',
          spec: tailSpec,
          render: () => a2uiRenderLiveTailHtml(tailSpec),
        });
      }
    }
  } else {
    let lastSettledIdx = -1;
    for (let i = blocks.length - 1; i >= 0; i--) {
      if (blocks[i] && blocks[i].type !== 'tool_group') {
        lastSettledIdx = i;
        break;
      }
    }
    const trailingToolBlocks = [];
    let budget = shownLen;

    blocks.forEach((blk, idx) => {
      if (!blk) return;
      const key = `b:${idx}`;
      if (blk.type === 'tool_group') {
        if (isLive && idx > lastSettledIdx) {
          trailingToolBlocks.push(blk);
          return;
        }
        const tools = Array.isArray(blk.tools) ? blk.tools : [];
        if (!tools.length && !blk.summary) return;
        const computed = a2uiSummarizeToolGroup(tools);
        const status = blk.status || computed.status || 'ok';
        const summary = String(blk.summary || computed.summary || '已完成工具操作').trim();
        const sig = `tg:${status}:${summary}:${tools.length}:${tools.map(t => `${t.status || ''}:${(t.output || '').length}:${t.added || 0}:${t.removed || 0}`).join(',')}`;
        desired.push({
          key,
          kind: 'tool_group',
          sig,
          render: () => {
            const html = renderA2uiToolGroupRow(blk, `live:${tid}`, idx, {});
            return html ? html.replace(/^<([a-z0-9-]+)/i, `<$1 data-live-key="${esc(key)}"`) : '';
          },
        });
        return;
      }
      if (blk.type === 'text') {
        const raw = String(blk.text || '');
        if (!raw) return;
        const take = budget >= raw.length ? raw : raw.slice(0, Math.max(0, budget));
        budget = Math.max(0, budget - raw.length - 2);
        if (!take.trim()) return;
        const role = blk.role || 'final';
        const isActiveSeg = isLive && idx === blocks.length - 1 && !st._textClosed;
        desired.push({
          key,
          kind: 'text',
          role,
          sig: `t:${role}:${isActiveSeg ? 1 : 0}:${take.length}:${take.slice(0, 24)}:${take.slice(-24)}`,
          renderInner: () => renderA2uiProseHtml(take, flow, { renderRichText: true, isStreaming: isActiveSeg, stripProtocol: isLive }),
          render: () => `<div class="a2ui-prose-seg reading${role === 'commentary' ? ' is-commentary' : ''}" data-live-key="${esc(key)}">${renderA2uiProseHtml(take, flow, { renderRichText: true, isStreaming: isActiveSeg, stripProtocol: isLive })}</div>`,
        });
        return;
      }
      if (blk.type === 'a2ui') {
        const cHtml = renderA2uiSurface(blk, {});
        if (!cHtml) return;
        desired.push({
          key,
          kind: 'a2ui',
          sig: `a2ui:${cHtml.length}`,
          render: () => cHtml.replace(/^<([a-z0-9-]+)/i, `<$1 data-live-key="${esc(key)}"`),
        });
      }
    });

    if (isLive && (desired.length || trailingToolBlocks.length)) {
      const lastBlk = blocks[blocks.length - 1];
      const isStreamingFinal = Boolean(lastBlk?.type === 'text' && !st._textClosed && !trailingToolBlocks.length);
      const tailSpec = a2uiBuildLiveTailSpec(tid, st, trailingToolBlocks, isStreamingFinal, opts);
      desired.push({
        key: 'tail',
        kind: 'tail',
        spec: tailSpec,
        render: () => a2uiRenderLiveTailHtml(tailSpec),
      });
    }
  }

  // Index existing keyed children; drop stale keys not in desired.
  const existingByKey = new Map();
  for (const ch of Array.from(draftEl.children)) {
    const k = ch.getAttribute('data-live-key');
    if (k) existingByKey.set(k, ch);
    else ch.remove();
  }
  const keepKeys = new Set(desired.map(d => d.key));
  for (const [k, node] of existingByKey) {
    if (!keepKeys.has(k)) {
      node.remove();
      existingByKey.delete(k);
    }
  }

  for (let i = 0; i < desired.length; i++) {
    const item = desired[i];
    const refChild = draftEl.children[i] || null;
    let node = existingByKey.get(item.key) || null;
    if (node) {
      if (item.kind === 'tail') {
        const spec = item.spec;
        // Mutate persistent tail node in place — SVG glyph & shimmer NEVER tear down or reset!
        node.classList.toggle('is-working', spec.mode === 'working');
        node.classList.toggle('is-thinking', spec.mode === 'thinking');
        node.classList.toggle('is-advancing', spec.phase === 'advancing');
        node.classList.toggle('is-responding', spec.phase === 'responding');
        node.classList.toggle('is-static', !spec.hasDrawer);
        if (node.dataset.livePhase !== spec.phase) {
          node.dataset.livePhase = spec.phase || 'thinking';
        }
        if (node.dataset.liveKind !== spec.liveKind) {
          node.dataset.liveKind = spec.liveKind || 'think';
        }
        if (!node.dataset.liveMotif || node.dataset.a2uiToolKey !== spec.tgKey) {
          node.dataset.liveMotif = spec.motif || '0';
          node.dataset.a2uiToolKey = spec.tgKey || '';
        }
        const phasePillEl = node.querySelector('.a2ui-live-phase-pill');
        if (phasePillEl) {
          if (phasePillEl.dataset.phase !== spec.phase) {
            phasePillEl.dataset.phase = spec.phase || 'thinking';
          }
          setTextCalm(phasePillEl, spec.phaseLabel || '思考中');
        }
        setTextCalm(node.querySelector('.a2ui-live-tail-text'), spec.label);
        const stepMetaEl = node.querySelector('.a2ui-live-step-meta');
        if (stepMetaEl) {
          setTextCalm(stepMetaEl, spec.stepMeta || '');
          stepMetaEl.hidden = !spec.stepMeta;
        }
        const clockEl = node.querySelector('.a2ui-live-clock');
        if (clockEl && spec.startedAt) {
          const nextElapsed = String(spec.startedAt);
          if (clockEl.dataset.liveElapsed !== nextElapsed) {
            clockEl.dataset.liveElapsed = nextElapsed;
            setTextCalm(clockEl, spec.clockLabel);
          }
        }
        if (spec.hasDrawer) {
          const hadDrawerBefore = Boolean(node.querySelector('.a2ui-tool-drawer'));
          if (node.dataset.tailDrawerSig !== spec.drawerSig || !hadDrawerBefore) {
            let drawer = node.querySelector('.a2ui-tool-drawer');
            if (!drawer) {
              drawer = document.createElement('div');
              drawer.className = 'a2ui-tool-drawer is-live-steps';
              node.appendChild(drawer);
            } else if (!drawer.classList.contains('is-live-steps')) {
              drawer.classList.add('is-live-steps');
            }
            const wasOpen = Boolean(node.open);
            const prevTop = drawer.scrollTop || 0;
            const wasNearBottom = !wasOpen || prevTop <= 2 || (drawer.scrollHeight - prevTop - drawer.clientHeight) < 36;
            drawer.innerHTML = a2uiRenderToolItemsHtml(spec.tools, { isLive: true, keyPrefix: spec.tgKey });
            node.dataset.tailDrawerSig = spec.drawerSig;
            if (!hadDrawerBefore && !A2UI_COLLAPSED_LIVE_TAILS.has(spec.tgKey)) {
              node.open = true;
            }
            if (node.open) {
              if (wasNearBottom || !hadDrawerBefore) {
                drawer.scrollTop = drawer.scrollHeight;
                if (typeof requestAnimationFrame === 'function') {
                  requestAnimationFrame(() => { if (drawer.isConnected && node.open) drawer.scrollTop = drawer.scrollHeight; });
                }
              } else {
                drawer.scrollTop = prevTop;
              }
            }
          }
        } else {
          const drawer = node.querySelector('.a2ui-tool-drawer');
          if (drawer) drawer.remove();
          if (node.open) {
            node._a2uiProgrammaticClose = true;
            node.open = false;
            setTimeout(() => { node._a2uiProgrammaticClose = false; }, 0);
          }
          node.dataset.tailDrawerSig = '';
        }
      } else if (item.kind === 'text' && node.classList.contains('a2ui-prose-seg')) {
        if (node.dataset.liveSig !== item.sig) {
          node.classList.toggle('is-commentary', item.role === 'commentary');
          a2uiPatchProseChildren(node, item.renderInner());
          node.dataset.liveSig = item.sig;
        }
      } else if (node.dataset.liveSig !== item.sig) {
        const html = item.render();
        const fresh = html ? makeEl(html) : null;
        if (fresh) {
          fresh.dataset.liveSig = item.sig;
          if (node.tagName === 'DETAILS' && fresh.tagName === 'DETAILS' && node.open) {
            fresh.open = true;
          }
          node.replaceWith(fresh);
          node = fresh;
          existingByKey.set(item.key, node);
        }
      }
      if (draftEl.children[i] !== node) {
        draftEl.insertBefore(node, draftEl.children[i] || null);
      }
    } else {
      const html = item.render();
      node = html ? makeEl(html) : null;
      if (!node) continue;
      if (item.sig) node.dataset.liveSig = item.sig;
      existingByKey.set(item.key, node);
      draftEl.insertBefore(node, refChild);
      if (item.kind === 'tail' && node.open) {
        const dr = node.querySelector('.a2ui-tool-drawer');
        if (dr) {
          dr.scrollTop = dr.scrollHeight;
          if (typeof requestAnimationFrame === 'function') {
            requestAnimationFrame(() => { if (dr.isConnected && node.open) dr.scrollTop = dr.scrollHeight; });
          }
        }
      }
    }
  }
  return true;
}

function a2uiScrollOpenLiveDrawers(scope) {
  const rootEl = scope || (typeof document !== 'undefined' ? document : null);
  if (!rootEl || typeof rootEl.querySelectorAll !== 'function') return;
  for (const dr of rootEl.querySelectorAll('.a2ui-live-tail[open] > .a2ui-tool-drawer.is-live-steps')) {
    if (dr.dataset.liveAutoScrolled === '1') continue;
    dr.dataset.liveAutoScrolled = '1';
    dr.scrollTop = dr.scrollHeight;
    if (typeof requestAnimationFrame === 'function') {
      requestAnimationFrame(() => { if (dr.isConnected) dr.scrollTop = dr.scrollHeight; });
    }
  }
}

/* Client-side incremental `st.blocks` maintenance for real-time SSE events */
function a2uiResetClientStreamState(phase = '', runner = '') {
  return {
    text: '',
    shownLen: 0,
    _lastRenderedLen: -1,
    _lastBlocksSig: '',
    thinking: '',
    thinkingHint: '',
    _thinkingBaseLen: 0,
    tools: [],
    blocks: [],
    _textClosed: false,
    _needsParaSep: false,
    _toolEndHoldUntil: 0,
    _toolEndTimer: 0,
    _lastWorkingLabel: '',
    statusLine: '',
    phase: String(phase || ''),
    runner: String(runner || ''),
  };
}

function a2uiApplyTextDelta(st, deltaStr) {
  const d = String(deltaStr || '');
  if (!d) return;
  if (st._needsParaSep && st.text && !st.text.endsWith('\n\n') && !d.startsWith('\n')) {
    const sep = st.text.endsWith('\n') ? '\n' : '\n\n';
    st.text += sep;
    if (typeof st.shownLen === 'number' && st.shownLen >= st.text.length - sep.length - d.length) {
      st.shownLen += sep.length;
    }
  }
  st._needsParaSep = false;
  st.text += d;
  if (!Array.isArray(st.blocks)) st.blocks = [];
  const last = st.blocks[st.blocks.length - 1];
  if (!last || last.type !== 'text' || st._textClosed) {
    st.blocks.push({ type: 'text', text: d, role: 'final' });
    st._textClosed = false;
  } else {
    last.text += d;
  }
}

function a2uiApplySegmentBreak(st) {
  if (!st) return;
  st._textClosed = true;
  if (st.text) st._needsParaSep = true;
  if (Array.isArray(st.blocks) && st.blocks.length && st.blocks[st.blocks.length - 1].type === 'text') {
    st.blocks[st.blocks.length - 1].role = 'commentary';
  }
}

function a2uiApplyToolEvent(st, d, isEnd = false) {
  if (!st || !d) return;
  if (!Array.isArray(st.blocks)) st.blocks = [];
  const cid = String(d.call_id || '');
  const name = String(d.name || '');
  const label = String(d.label || name || '');
  const kind = String(d.kind || '');
  const status = isEnd ? (d.ok === false ? 'error' : 'ok') : 'running';

  const mergeMeta = (dst, src) => {
    for (const k of ['cmd', 'cwd', 'output', 'path', 'range']) {
      if (src[k]) dst[k] = String(src[k]);
    }
    if (Number(src.added) > 0) dst.added = Number(src.added);
    if (Number(src.removed) > 0) dst.removed = Number(src.removed);
  };

  if (!isEnd) {
    st._textClosed = true;
    if (st.text) st._needsParaSep = true;
    if (st.blocks.length && st.blocks[st.blocks.length - 1].type === 'text') {
      st.blocks[st.blocks.length - 1].role = 'commentary';
    }
  }

  let updatedGroup = null;
  if (cid) {
    for (let bi = st.blocks.length - 1; bi >= 0; bi--) {
      const blk = st.blocks[bi];
      if (blk.type !== 'tool_group' || !Array.isArray(blk.tools)) continue;
      const hit = [...blk.tools].reverse().find(x => x.call_id && x.call_id === cid);
      if (hit) {
        hit.status = status;
        if (label) hit.label = label;
        if (kind) hit.kind = kind;
        mergeMeta(hit, d);
        updatedGroup = blk;
        break;
      }
    }
  }
  if (!updatedGroup && isEnd) {
    for (let bi = st.blocks.length - 1; bi >= 0; bi--) {
      const blk = st.blocks[bi];
      if (blk.type !== 'tool_group' || !Array.isArray(blk.tools)) continue;
      const hit = [...blk.tools].reverse().find(x => x.status === 'running' && (!name || x.name === name));
      if (hit) {
        hit.status = status;
        if (label) hit.label = label;
        if (kind) hit.kind = kind;
        mergeMeta(hit, d);
        updatedGroup = blk;
        break;
      }
    }
  }
  if (!updatedGroup && (label || name)) {
    const newTool = { call_id: cid, name, kind, label: label || name, status };
    mergeMeta(newTool, d);
    const tail = st.blocks[st.blocks.length - 1];
    if (tail && tail.type === 'tool_group') {
      tail.tools.push(newTool);
      if (tail.tools.length > 40) tail.tools.splice(0, tail.tools.length - 40);
      updatedGroup = tail;
    } else {
      updatedGroup = { type: 'tool_group', tools: [newTool] };
      st.blocks.push(updatedGroup);
    }
  }
  if (updatedGroup) {
    const meta = a2uiSummarizeToolGroup(updatedGroup.tools);
    updatedGroup.summary = meta.summary;
    updatedGroup.status = meta.status;
    updatedGroup.icon = meta.icon;
  }
}

function _a2uiClassifyBulletTone(rawText) {
  const s = String(rawText || '').trim();
  if (!s) return 'info';
  const unquoted = s.replace(/[「“"][^」”"]*[」”"]/g, '');
  const colonIdx = s.search(/[：:]/);
  const head = (colonIdx > 0 && colonIdx <= 34) ? s.slice(0, colonIdx) : unquoted.slice(0, 36);
  if (/(?:卡点|必查|注意|风险|待处理|先修|必须先|前提|警告|待验证|待核实|待确认|断连|打不开|未配置|尚未|阻塞|blocker|warning|caveat|caution)/i.test(head)) {
    return 'warn';
  }
  if (/(?:失败|报错|异常|错误|高危|漏洞|崩溃|不可逆|严禁|error|failed|fatal|critical)/i.test(head)) {
    return 'danger';
  }
  if (/(?:接下来|下一步|核心主线|主线|后续|待办|计划|路线|建议|推进|步骤|next\s*step|roadmap|todo)/i.test(head)) {
    return 'next';
  }
  if (/(?:已完成|已通过|全部通过|测试通过|验证通过|已修复|已解决|已接入|已上线|已开启|成果|亮点|优势|兼容|零依赖|无损|结论|done|passed|fixed|verified)/i.test(head)) {
    return 'ok';
  }
  if (/(?:卡点|必查|必须先|无法公开访问|断连|会被卡|待验证|注意|风险)/.test(unquoted)) return 'warn';
  if (/(?:报错|失败|异常|崩溃)/.test(unquoted)) return 'danger';
  if (/(?:接下来|下一步|核心主线|后续建议|步骤)/.test(unquoted)) return 'next';
  if (/(?:已通过|全部通过|测试通过|验证通过|已完成|已修复|已解决|无损兼容)/.test(unquoted)) return 'ok';
  return 'info';
}

function _a2uiBulletToneIcon(tone) {
  if (tone === 'warn') return A2UI_ICONS.alertTri;
  if (tone === 'danger') return A2UI_ICONS.xCircle;
  if (tone === 'ok') return A2UI_ICONS.checkCircle;
  if (tone === 'next') return A2UI_ICONS.arrowRight;
  return A2UI_ICONS.info;
}

function _a2uiFormatBulletHtml(rawText) {
  const s = String(rawText || '').trim();
  if (!s) return '';
  const m = s.match(/^([^：:]{2,34})([：:])\s*(.+)$/);
  if (m && m[1] && m[3] && !/^https?$/i.test(m[1].trim())) {
    return `<strong class="a2ui-distill-bkey">${esc(m[1].trim())}${esc(m[2])}</strong><span class="a2ui-distill-bval">${esc(m[3].trim())}</span>`;
  }
  return `<span class="a2ui-distill-bval">${esc(s)}</span>`;
}

function _a2uiRenderDistillBulletItem(rawText) {
  const tone = _a2uiClassifyBulletTone(rawText);
  const markerHtml = tone === 'info'
    ? '<span class="a2ui-distill-bdot" aria-hidden="true"></span>'
    : `<span class="a2ui-distill-bico" aria-hidden="true">${_a2uiBulletToneIcon(tone)}</span>`;
  return `<li class="a2ui-distill-bullet is-${tone}">
    ${markerHtml}
    <span class="a2ui-distill-btxt">${_a2uiFormatBulletHtml(rawText)}</span>
  </li>`;
}

const _A2UI_TRIVIAL_STEP_RE = /(?:按\s*[⌘cmdctrl]+\s*r|硬?刷新(?:页面|原会话|工作台|浏览器|当前页|查看)|重新加载页面|验收(?:视觉|样式|效果|UI)|核对(?:顶栏|卡片|字号|样式|玻璃质感|原会话的新版)|launchctl\s+kickstart[^\n]{0,60}local\.apliot\.server|(?:重载|重启)(?:本地)?(?:服务|守护进程|后端)(?:以加载|启用|生效|让历史|使\s*[0-9a-f]{6,})|^(?:查看|核对)(?:截图|产物|对比图|原文|效果)|^(?:反馈(?:微调)?意见|反馈调整|告知微调|继续微调|如有(?:问题|需要).*?(?:告知|告诉我|联系))$)/i;
const _A2UI_TRIVIAL_STEP_ACT_RE = /(?:^(?:反馈(?:微调)?意见|反馈调整|帮我(?:重载|重启)(?:服务)?)$|(?:刷新看了|看过新版).{0,24}(?:微调|调整))/i;
const _A2UI_TRIVIAL_OPT_RE = /(?:保持当前|保持现状|维持现状|维持当前|满意(?:保持|即可)|无需(?:调整|修改)|就这样(?:吧|即可)?|^(?:字号或布局再微调|样式再微调|继续微调|反馈(?:微调)?意见|反馈调整|微调(?:样式|字号|布局))$)/i;

function _a2uiIsTrivialStep(st) {
  if (!st || !st.title) return true;
  const t = String(st.title || '').trim();
  const d = String(st.detail || '').trim();
  const lbl = String(st.action_label || '').trim();
  const prm = String(st.action_prompt || '').trim();
  return _A2UI_TRIVIAL_STEP_RE.test(t)
    || (d && _A2UI_TRIVIAL_STEP_RE.test(d))
    || (lbl && _A2UI_TRIVIAL_STEP_ACT_RE.test(lbl))
    || (prm && _A2UI_TRIVIAL_STEP_ACT_RE.test(prm));
}

function _a2uiIsTrivialOption(opt) {
  if (!opt || !opt.label) return true;
  if (String(opt.kind || '') === 'switch') return false;
  const lbl = String(opt.label || '').trim();
  const prm = String(opt.prompt || '').trim();
  return _A2UI_TRIVIAL_OPT_RE.test(lbl)
    || (prm && /(?:保持现状即可|满意，?保持|继续微调.{0,20}[：:]$)/.test(prm));
}

function _a2uiRenderDistillTodoBlock(todo, opts = {}) {
  if (!todo || typeof todo !== 'object') return '';
  const steps = Array.isArray(todo.steps) ? todo.steps.filter(s => !_a2uiIsTrivialStep(s)).slice(0, 6) : [];
  const options = Array.isArray(todo.options) ? todo.options.filter(o => !_a2uiIsTrivialOption(o)).slice(0, 4) : [];
  // Inline input only accompanies selectable options (options/hybrid) or explicit need_input;
  // pure step-action checklists sit right above Veeco's main chat composer.
  const allowInput = options.length
    ? (todo.allow_input !== false)
    : Boolean(todo.need_input);
  if (!steps.length && !options.length) return '';

  const proseKey = String(opts.proseKey || '');
  const taskId = String(opts.taskId || '').trim();
  const canFollowup = Boolean(taskId && opts.allowQuickFollowup !== false);
  const title = String(todo.title || (steps.length && options.length ? '待办与选择' : (options.length ? '下一步选择' : '下一步 TODO'))).trim();
  const hint = String(todo.prompt || '').trim();
  const placeholder = String(todo.input_placeholder || '输入你的选择、已完成进度或下一步指令…').trim();

  // Compute checked progress & highlight the first pending step as active next action
  let doneCount = 0;
  let firstPendingIdx = -1;
  const resolvedSteps = steps.map((st, idx) => {
    const sid = String(st.id || `step-${idx + 1}`);
    const stepKey = `${proseKey}:step:${sid}`;
    const initDone = Boolean(st.done);
    const isDone = A2UI_TODO_DONE.has(stepKey) ? !initDone : initDone;
    if (isDone) doneCount++;
    else if (firstPendingIdx < 0) firstPendingIdx = idx;
    return { st, idx, sid, stepKey, initDone, isDone };
  });

  const stepsHtml = resolvedSteps.length
    ? `<ol class="a2ui-todo-steps" aria-label="行动步骤清单">${resolvedSteps.map(({ st, idx, stepKey, initDone, isDone }) => {
        const isNext = !isDone && idx === firstPendingIdx;
        const stepNo = Number(st.index || (idx + 1));
        const actLabel = String(st.action_label || '推进').trim() || '推进';
        const actPrompt = String(st.action_prompt || `请协助推进第 ${stepNo} 步：${st.title}`).trim();
        return `<li class="a2ui-todo-step${isDone ? ' is-done' : ''}${isNext ? ' is-next' : ''}">
          <button type="button" class="a2ui-step-check${isDone ? ' is-checked' : ''}" data-a2ui-step-toggle="${esc(stepKey)}" data-a2ui-step-default="${initDone ? '1' : '0'}" aria-pressed="${isDone ? 'true' : 'false'}" aria-label="标记第 ${stepNo} 步${isDone ? '未完成' : '已完成'}">
            ${isDone ? A2UI_ICONS.check : `<span class="a2ui-step-num">${stepNo}</span>`}
          </button>
          <div class="a2ui-step-body">
            <div class="a2ui-step-title"><span class="a2ui-step-name">${esc(st.title)}</span></div>
            ${st.detail ? `<div class="a2ui-step-detail">${esc(st.detail)}</div>` : ''}
          </div>
          ${canFollowup ? `<button type="button" class="a2ui-step-act-btn${isNext ? ' is-next' : ''}" data-a2ui-task="${esc(taskId)}" data-a2ui-quick-followup="${esc(actPrompt)}" title="让工作台协助推进这一步"><span>${esc(actLabel)}</span>${A2UI_ICONS.arrowRight}</button>` : ''}
        </li>`;
      }).join('')}</ol>`
    : '';

  const selectedOptId = proseKey ? (A2UI_TODO_SELECTED.get(proseKey) || '') : '';
  const optionsHtml = options.length
    ? `<div class="a2ui-todo-opts" role="group" aria-label="可选方案">${options.map((opt, idx) => {
        const oid = String(opt.id || `opt-${idx + 1}`);
        const isSel = Boolean(selectedOptId && selectedOptId === oid);
        const optPrompt = String(opt.prompt || opt.label).trim();
        const leadIcon = isSel
          ? A2UI_ICONS.checkCircle
          : (opt.recommended ? A2UI_ICONS.star : A2UI_ICONS.circleOpt);
        return `<button type="button" class="a2ui-todo-opt${isSel ? ' is-selected' : ''}${opt.recommended ? ' is-rec' : ''}" data-a2ui-todo-opt="${esc(oid)}" data-a2ui-prose-key="${esc(proseKey)}" data-a2ui-task="${esc(taskId)}" data-a2ui-opt-prompt="${esc(optPrompt)}" aria-pressed="${isSel ? 'true' : 'false'}"${canFollowup ? ' title="单击选中并填入输入框，双击直接发送"' : ' disabled'}>
          <span class="a2ui-todo-opt-top">
            <span class="a2ui-todo-opt-ico" aria-hidden="true">${leadIcon}</span>
            <span class="a2ui-todo-opt-lbl">${esc(opt.label)}</span>
            ${opt.recommended ? `<span class="a2ui-todo-rec">${A2UI_ICONS.star}<span>推荐</span></span>` : ''}
          </span>
          ${opt.detail ? `<span class="a2ui-todo-opt-detail">${esc(opt.detail)}</span>` : ''}
        </button>`;
      }).join('')}</div>`
    : '';

  const draftVal = proseKey ? (A2UI_TODO_DRAFTS.get(proseKey) || '') : '';
  const inputFormHtml = (canFollowup && allowInput)
    ? `<form class="a2ui-todo-form" data-a2ui-todo-form="1" data-a2ui-task="${esc(taskId)}" data-a2ui-prose-key="${esc(proseKey)}">
        <input type="text" class="a2ui-todo-input" data-a2ui-todo-input="1" data-a2ui-prose-key="${esc(proseKey)}" value="${esc(draftVal)}" placeholder="${esc(placeholder)}" maxlength="2000" autocomplete="off">
        <button type="submit" class="a2ui-todo-send-btn" data-a2ui-todo-send="1"><span>发送</span>${A2UI_ICONS.arrowRight}</button>
      </form>`
    : '';

  const progTone = !steps.length
    ? ''
    : (doneCount >= steps.length ? ' is-all-done' : (doneCount > 0 ? ' is-active' : ''));
  const progressText = doneCount > 0
    ? `已完成 ${doneCount}/${steps.length}`
    : `0/${steps.length}`;
  const progressHtml = steps.length
    ? `<span class="a2ui-todo-progress${progTone}">${doneCount >= steps.length ? A2UI_ICONS.checkCircle : ''}<span>${progressText}</span></span>`
    : '';

  return `<div class="a2ui-distill-todo" data-todo-mode="${esc(todo.mode || 'steps')}">
    <div class="a2ui-todo-head">
      <span class="a2ui-todo-ico" aria-hidden="true">${A2UI_ICONS.listChecks}</span>
      <span class="a2ui-todo-title">${esc(title)}</span>
      ${progressHtml}
    </div>
    ${hint ? `<p class="a2ui-todo-hint">${esc(hint)}</p>` : ''}
    ${stepsHtml}
    ${optionsHtml}
    ${inputFormHtml}
  </div>`;
}

/**
 * Direct model prose renderer for completed turns.
 * Always renders the model's direct Markdown output cleanly without collapsing
 * or re-packaging prose into heuristic summary/TODO cards. Only surfaces a
 * subtle preflight auto-decision notice (and optional alternative-switch chips)
 * when the central preflight actually auto-resolved a low-risk choice.
 * Strictly CSP-compliant (zero inline styles).
 */
function renderDistilledProseBlock(rawText, flow = 'brief', opts = {}) {
  const src = String(rawText || '');
  const renderFull = () => renderA2uiProseHtml(src, flow, {
    renderRichText: opts.renderRichText !== false,
    suppressDiff: opts.suppressDiff,
  });
  if (!src.trim() || flow === 'archive') return renderFull();

  const distill = (opts.distill && typeof opts.distill === 'object') ? opts.distill : null;
  if (!distill) return renderFull();

  const autoDecs = Array.isArray(distill.auto_decisions) ? distill.auto_decisions.filter(d => d && d.chosen) : [];
  const switchChips = Array.isArray(distill.quick_options)
    ? distill.quick_options.filter(q => q && q.kind === 'switch' && q.label && q.prompt && !_a2uiIsTrivialOption(q))
    : [];
  const taskId = String(opts.taskId || '').trim();
  const canQuickFollowup = Boolean(taskId && opts.allowQuickFollowup !== false);

  const trackAutoDecs = autoDecs.filter(d => String(d.kind || '') === 'track_auto_review');
  const pfAutoDecs = autoDecs.filter(d => String(d.kind || '') !== 'track_auto_review');
  const stripParts = [];
  if (pfAutoDecs.length) {
    stripParts.push(`中枢预检已自动按最优方案推进：${pfAutoDecs.map(d => `<strong>${esc(d.chosen)}</strong>`).join(' · ')}（低风险可逆）`);
  }
  if (trackAutoDecs.length) {
    stripParts.push(`未竟项自审已免审批自动续做：${trackAutoDecs.map(d => `<strong>${esc(d.chosen)}</strong>`).join(' · ')}`);
  }
  const preflightStripHtml = stripParts.length
    ? `<div class="a2ui-preflight-strip" role="note">
        <span class="a2ui-preflight-ico" aria-hidden="true">${A2UI_ICONS.zap}</span>
        <span class="a2ui-preflight-text">${stripParts.join(' ｜ ')}</span>
      </div>`
    : '';

  const quickOptsHtml = (canQuickFollowup && switchChips.length)
    ? `<div class="a2ui-quick-opts" aria-label="切换备选方案">
        ${switchChips.slice(0, 3).map(q => `<button type="button" class="a2ui-quick-opt-btn${q.recommended ? ' is-rec' : ''}" data-a2ui-task="${esc(taskId)}" data-a2ui-quick-followup="${esc(q.prompt)}">${A2UI_ICONS.switchAlt}<span>${esc(q.label)}</span></button>`).join('')}
      </div>`
    : '';

  if (!preflightStripHtml && !quickOptsHtml) return renderFull();
  return `${preflightStripHtml}${renderFull()}${quickOptsHtml}`;
}
