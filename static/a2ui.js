'use strict';

/* ============================================================================
   Veeco AG-UI Interleaved Timeline & A2UI 1.0 Component Catalog Renderer
   Strict CSP compliant (zero inline style="", zero data:/blob: URLs).
   ============================================================================ */

const A2UI_OPEN_TOOL_GROUPS = new Set();
const A2UI_OPEN_WORKED_FOLDS = new Set();
const A2UI_EXPANDED_PROSE = new Set();

const A2UI_ICONS = {
  wrench: '<svg class="icon a2ui-ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M14.7 6.3a1 1 0 0 0 0 1.4l1.6 1.6a1 1 0 0 0 1.4 0l3.77-3.77a6 6 0 0 1-7.94 7.94l-6.91 6.91a2.12 2.12 0 0 1-3-3l6.91-6.91a6 6 0 0 1 7.94-7.94l-3.76 3.76Z"/></svg>',
  search: '<svg class="icon a2ui-ico" viewBox="0 0 24 24" aria-hidden="true"><circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/></svg>',
  book: '<svg class="icon a2ui-ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M2 4h6a4 4 0 0 1 4 4v13a3 3 0 0 0-3-3H2z"/><path d="M22 4h-6a4 4 0 0 0-4 4v13a3 3 0 0 1 3-3h7z"/></svg>',
  terminal: '<svg class="icon a2ui-ico" viewBox="0 0 24 24" aria-hidden="true"><rect x="3" y="4" width="18" height="16" rx="2.5"/><path d="m7.5 9.5 3 2.5-3 2.5"/><path d="M12.5 14.5h4"/></svg>',
  edit: '<svg class="icon a2ui-ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 20h9"/><path d="M16.5 3.5a2.12 2.12 0 0 1 3 3L7 19l-4 1 1-4Z"/></svg>',
  browser: '<svg class="icon a2ui-ico" viewBox="0 0 24 24" aria-hidden="true"><rect x="3" y="4" width="18" height="16" rx="2.5"/><path d="M3 9h18"/></svg>',
  codeProto: '<svg class="icon a2ui-ico" viewBox="0 0 24 24" aria-hidden="true"><polyline points="16 18 22 12 16 6"/><polyline points="8 6 2 12 8 18"/><line x1="14" y1="4" x2="10" y2="20"/></svg>',
  doc: '<svg class="icon a2ui-ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/></svg>',
  alert: '<svg class="icon a2ui-ico" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9"/><line x1="12" y1="8" x2="12" y2="12"/><line x1="12" y1="16" x2="12.01" y2="16"/></svg>',
};

const A2UI_MCP_TOOL_MAP = {
  get_workspace_overview: ['核对', '工作台全局进展'],
  list_tasks: ['核对', '当前任务队列'],
  get_task_detail: ['查看', '任务详情与上下文'],
  list_candidates: ['查看', '待确认事项'],
  list_knowledge_sources: ['检索', '已挂载知识源'],
  search_knowledge: ['检索', '项目知识库'],
  read_knowledge_source: ['阅读', '知识库文档'],
  draft_candidate_task: ['起草', '待确认任务提案'],
  draft_knowledge_proposal: ['起草', '知识源接入提案'],
  draft_goal_proposal: ['起草', '长期目标提案'],
  draft_schedule_proposal: ['起草', '定时任务提案'],
  list_schedules: ['查看', '定时任务计划'],
  get_engine_status: ['检查', '本机 Agent 引擎状态'],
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
    const tgKey = det?.dataset?.a2uiToolKey;
    if (!tgKey) return;
    if (det.open) {
      A2UI_OPEN_TOOL_GROUPS.add(tgKey);
      if (det.classList.contains('a2ui-live-tail')) {
        const dr = det.querySelector('.a2ui-tool-drawer');
        if (dr && typeof requestAnimationFrame === 'function') {
          requestAnimationFrame(() => { dr.scrollTop = dr.scrollHeight; });
        } else if (dr) {
          dr.scrollTop = dr.scrollHeight;
        }
      }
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
    }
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
  const lowName = baseName.toLowerCase();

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
    if (/\b(?:pytest|unittest|node\s+--test|npm\s+test|ui_smoke|flow_review|verify_[a-z0-9_]+\.py)\b/.test(cmdSrc)) {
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
  const looksLikeShellCmd = (
    /(?:\s--?[a-zA-Z0-9]|&&|\|\||[|><]|\$\()/.test(stripped)
    || /^(?:rg|grep|egrep|fgrep|find|fd|python3?|node|npm|npx|git|cat|head|tail|sed|awk|ls|pwd|date|sleep|echo|curl|bash|sh|zsh|pytest|unittest|make|cargo|go)\b/i.test(stripped)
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
  <path class="tg-main" d="M10.5 4.2 12.2 9.4 17.4 11.1 12.2 12.8 10.5 18 8.8 12.8 3.6 11.1 8.8 9.4Z"/>
  <path class="tg-sub" d="M17.8 4.4 18.6 6.7 20.9 7.5 18.6 8.3 17.8 10.6 17 8.3 14.7 7.5 17 6.7Z"/>
</svg>`;

const A2UI_LIVE_BOOK_GLYPH = `<svg class="icon a2ui-live-glyph a2ui-book-glyph" data-glyph="book" viewBox="0 0 24 24" aria-hidden="true">
  <path class="bk-left" d="M2.6 5.6h6.4a3 3 0 0 1 3 3v10.4a2.4 2.4 0 0 0-2.4-2.4h-7Z"/>
  <path class="bk-right" d="M21.4 5.6H15a3 3 0 0 0-3 3v10.4a2.4 2.4 0 0 1 2.4-2.4h7Z"/>
  <path class="bk-leaf" d="M12 8.6a2.8 2.8 0 0 1 2.8-2.6h4.2v8.8h-4.2A2.8 2.8 0 0 0 12 17.4Z"/>
</svg>`;

const A2UI_LIVE_TOOL_GLYPH = `<svg class="icon a2ui-live-glyph a2ui-tool-glyph" data-glyph="tool" viewBox="0 0 24 24" aria-hidden="true">
  <g class="tl-body">
    <path d="M14.7 6.3a1 1 0 0 0 0 1.4l1.6 1.6a1 1 0 0 0 1.4 0l3.4-3.4a5.5 5.5 0 0 1-7.3 7.3l-6.6 6.6a2 2 0 0 1-2.8-2.8l6.6-6.6a5.5 5.5 0 0 1 7.3-7.3l-3.6 3.2Z"/>
  </g>
</svg>`;

const A2UI_LIVE_SEARCH_GLYPH = `<svg class="icon a2ui-live-glyph a2ui-search-glyph" data-glyph="search" viewBox="0 0 24 24" aria-hidden="true">
  <g class="sr-scope">
    <circle cx="10.5" cy="10.5" r="5.8"/>
    <path d="m14.8 14.8 4.4 4.4"/>
    <path class="sr-glint" d="M8.1 8.5a3.1 3.1 0 0 1 3.5-.7"/>
  </g>
</svg>`;

const A2UI_LIVE_EDIT_GLYPH = `<svg class="icon a2ui-live-glyph a2ui-edit-glyph" data-glyph="edit" viewBox="0 0 24 24" aria-hidden="true">
  <path class="ed-line" d="M4.2 19.6h15.6"/>
  <g class="ed-pen">
    <path d="M15.8 4.3a2 2 0 0 1 2.8 2.8l-9.1 9.1-3.8.9.9-3.8Z"/>
  </g>
</svg>`;

const A2UI_LIVE_CODE_GLYPH = `<svg class="icon a2ui-live-glyph a2ui-code-glyph" data-glyph="code" viewBox="0 0 24 24" aria-hidden="true">
  <rect class="cg-frame" x="2.5" y="3.5" width="19" height="17" rx="3.6"/>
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
  <circle class="br-dot" cx="9" cy="14.2" r="1.5"/>
</svg>`;

const A2UI_LIVE_ORGANIZE_GLYPH = `<svg class="icon a2ui-live-glyph a2ui-organize-glyph" data-glyph="organize" viewBox="0 0 24 24" aria-hidden="true">
  <path class="og-l1" d="M4.5 7h15"/>
  <path class="og-l2" d="M4.5 12h12"/>
  <path class="og-l3" d="M4.5 17h8.5"/>
  <circle class="og-dot" cx="17.8" cy="17" r="1.4"/>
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

  if (/(?:阅读|读取|翻阅|查阅).*(?:技能|skill|文档|规范|手册|说明|知识库|文件)|skill\.md/i.test(txt)) return 'book';
  if (/(?:加载|调用|连接|初始化|挂载|装配).*(?:工具|tool|mcp|插件|服务|引擎)|^(?:正在)?(?:调用|加载)\b/i.test(txt)) return 'tool';
  if (/(?:检索|搜索|调研|查找|查询|扫描|定位引用|grep|search)/i.test(txt)) return 'search';
  if (/(?:修改|编辑|写入|更新|重构|修复|补齐|编写|创建文件|应用补丁)/u.test(txt)) return 'edit';
  if (/(?:浏览器|网页|页面|截屏|截图|视口|点击页面|打开网页)/u.test(txt)) return 'browser';
  if (isStreamingFinal || /(?:整理|梳理|汇总|总结|归纳|归类|排版|组织|起草|撰写|输出回复|复核|核对|对比|清单|结论)/u.test(txt)) return 'organize';
  if (/(?:运行|执行|测试|验证|回归|编译|构建|语法|检查|终端|命令|单测|e2e)/i.test(txt)) return 'code';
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

  const detailItemsHtml = tools.map(t => {
    const p = a2uiHumanizeTool(t);
    const diffHtml = (Number(t.added) > 0 || Number(t.removed) > 0)
      ? `<span class="a2ui-tool-diff"><span class="is-add">+${Number(t.added || 0)}</span><span class="is-del">-${Number(t.removed || 0)}</span></span>`
      : '';
    const cmdLine = String(t.cmd || '').trim();
    const outTxt = String(t.output || '').trim();
    return `<div class="a2ui-tool-item is-${esc(p.status)}">
      <div class="a2ui-tool-item-main">
        ${p.verb ? `<span class="a2ui-tool-verb">${esc(p.verb)}</span>` : ''}
        <span class="a2ui-tool-target truncate">${esc(p.target)}</span>
        ${t.range ? `<span class="a2ui-tool-range">${esc(t.range)}</span>` : ''}
        ${diffHtml}
      </div>
      ${cmdLine ? `<code class="a2ui-tool-cmd truncate">$ ${esc(cmdLine)}</code>` : ''}
      ${outTxt ? `<pre class="a2ui-tool-out">${esc(outTxt.slice(0, 480))}</pre>` : ''}
    </div>`;
  }).join('');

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
      <button type="button" class="a2ui-proto-link" ${aid ? `data-cmd="previewartifact" data-key="${esc(aid)}"` : ''}>
        ${A2UI_ICONS.codeProto}
        <span class="a2ui-proto-link-title">${esc(title)}</span>
      </button>
      ${subtitle ? `<span class="a2ui-proto-sep" aria-hidden="true">·</span><span class="a2ui-proto-desc">${esc(subtitle)}</span>` : ''}
    </div>`;
  }

  return '';
}

function renderA2uiProseHtml(text, flow = 'brief', opts = {}) {
  let raw = String(text || '');
  if (!raw.trim()) return '';
  if (opts.isStreaming && typeof stabilizeStreamingMarkdown === 'function') {
    raw = stabilizeStreamingMarkdown(raw);
    if (!raw.trim()) return '';
  }
  if (opts.renderRichText && typeof renderOfficeRichText === 'function') {
    return renderOfficeRichText(flow || 'brief', raw);
  }
  if (typeof markdown === 'function') {
    return markdown(raw);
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

function a2uiRenderToolItemsHtml(tools) {
  const arr = Array.isArray(tools) ? tools : [];
  return arr.map(t => {
    const p = a2uiHumanizeTool(t);
    const diffHtml = (Number(t.added) > 0 || Number(t.removed) > 0)
      ? `<span class="a2ui-tool-diff"><span class="is-add">+${Number(t.added || 0)}</span><span class="is-del">-${Number(t.removed || 0)}</span></span>`
      : '';
    const cmdLine = String(t.cmd || '').trim();
    const outTxt = String(t.output || '').trim();
    return `<div class="a2ui-tool-item is-${esc(p.status)}">
      <div class="a2ui-tool-item-main">
        ${p.verb ? `<span class="a2ui-tool-verb">${esc(p.verb)}</span>` : ''}
        <span class="a2ui-tool-target truncate">${esc(p.target)}</span>
        ${t.range ? `<span class="a2ui-tool-range">${esc(t.range)}</span>` : ''}
        ${diffHtml}
      </div>
      ${cmdLine ? `<code class="a2ui-tool-cmd truncate">$ ${esc(cmdLine)}</code>` : ''}
      ${outTxt ? `<pre class="a2ui-tool-out">${esc(outTxt.slice(0, 480))}</pre>` : ''}
    </div>`;
  }).join('');
}

function a2uiFormatCompactElapsed(sec) {
  const s = Math.max(0, Math.round(Number(sec) || 0));
  return s < 60 ? `${s}s` : `${Math.floor(s / 60)}m ${String(s % 60).padStart(2, '0')}s`;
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
  const holdWorking = Boolean(
    !hasRunningTool
    && !isStreamingFinal
    && st?._toolEndHoldUntil
    && Date.now() < Number(st._toolEndHoldUntil)
    && st?._lastWorkingLabel
  );
  const mode = (hasRunningTool || holdWorking) ? 'working' : 'thinking';
  let label = '';
  let liveKind = 'think';
  if (hasRunningTool) {
    const computed = trailingTools.length ? a2uiSummarizeToolGroup(trailingTools) : null;
    const rawRun = explicitRunningSummary || computed?.summary || String(st?.statusLine || '').trim();
    label = a2uiSanitizeLiveStatus(rawRun, '正在执行任务步骤') || '正在执行任务步骤';
    liveKind = a2uiResolveLiveActivityKind('working', label, trailingTools, false);
    if (st) {
      st._lastWorkingLabel = label;
      st._lastWorkingKind = liveKind;
    }
  } else if (holdWorking) {
    label = String(st._lastWorkingLabel || '正在执行任务步骤');
    liveKind = String(st._lastWorkingKind || a2uiResolveLiveActivityKind('working', label, trailingTools, false));
  } else if (isStreamingFinal) {
    label = '正在输出回复';
    liveKind = 'organize';
  } else {
    const rawStatus = String(st?.statusLine || '').trim();
    label = a2uiSanitizeLiveStatus(rawStatus, '思考中') || '思考中';
    liveKind = a2uiResolveLiveActivityKind('thinking', label, [], false);
  }
  if (mode === 'thinking') {
    label = label.replace(/(?:\.\.\.|…)+$/g, '').trim() || '思考中';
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
    liveKind,
    label,
    startedAt,
    clockLabel,
    hasDrawer,
    tools: trailingTools,
    drawerSig,
    tgKey: `live-tail:${tid}`,
  };
}

function a2uiRenderLiveTailHtml(spec) {
  const isOpen = spec.hasDrawer && A2UI_OPEN_TOOL_GROUPS.has(spec.tgKey);
  const cls = `a2ui-live-tail is-${spec.mode}${spec.hasDrawer ? '' : ' is-static'}`;
  const drawerHtml = spec.hasDrawer ? `<div class="a2ui-tool-drawer">${a2uiRenderToolItemsHtml(spec.tools)}</div>` : '';
  return `<details class="${cls}" data-live-key="tail" data-live-kind="${esc(spec.liveKind || 'think')}" data-a2ui-tool-key="${esc(spec.tgKey)}" data-tail-drawer-sig="${esc(spec.drawerSig)}"${isOpen ? ' open' : ''}>
    <summary class="a2ui-live-tail-sum" role="status" aria-live="polite">
      <span class="a2ui-live-glyph-slot" aria-hidden="true">${A2UI_ALL_LIVE_GLYPHS_HTML}</span>
      <span class="a2ui-live-tail-text is-shimmer">${esc(spec.label)}</span>
      <span class="a2ui-live-dots" aria-hidden="true"><span>.</span><span>.</span><span>.</span></span>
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
    return `<div class="a2ui-prose-seg reading${item.role === 'commentary' ? ' is-commentary' : ''}" data-live-key="${esc(item.key)}">${renderA2uiProseHtml(item.text, flow, { renderRichText: true, isStreaming: isActiveSeg })}</div>`;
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
          renderInner: () => renderA2uiProseHtml(take, flow, { renderRichText: true, isStreaming: isActiveSeg }),
          render: () => `<div class="a2ui-prose-seg reading${role === 'commentary' ? ' is-commentary' : ''}" data-live-key="${esc(key)}">${renderA2uiProseHtml(take, flow, { renderRichText: true, isStreaming: isActiveSeg })}</div>`,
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
        node.classList.toggle('is-static', !spec.hasDrawer);
        if (node.dataset.liveKind !== spec.liveKind) {
          node.dataset.liveKind = spec.liveKind || 'think';
        }
        setTextCalm(node.querySelector('.a2ui-live-tail-text'), spec.label);
        const clockEl = node.querySelector('.a2ui-live-clock');
        if (clockEl && spec.startedAt) {
          const nextElapsed = String(spec.startedAt);
          if (clockEl.dataset.liveElapsed !== nextElapsed) {
            clockEl.dataset.liveElapsed = nextElapsed;
            setTextCalm(clockEl, spec.clockLabel);
          }
        }
        if (spec.hasDrawer) {
          if (node.dataset.tailDrawerSig !== spec.drawerSig) {
            let drawer = node.querySelector('.a2ui-tool-drawer');
            if (!drawer) {
              drawer = document.createElement('div');
              drawer.className = 'a2ui-tool-drawer';
              node.appendChild(drawer);
            }
            const wasOpen = Boolean(node.open);
            const prevTop = drawer.scrollTop || 0;
            const wasNearBottom = !wasOpen || prevTop <= 2 || (drawer.scrollHeight - prevTop - drawer.clientHeight) < 36;
            drawer.innerHTML = a2uiRenderToolItemsHtml(spec.tools);
            node.dataset.tailDrawerSig = spec.drawerSig;
            if (wasOpen) {
              drawer.scrollTop = wasNearBottom ? drawer.scrollHeight : prevTop;
            }
          }
        } else {
          const drawer = node.querySelector('.a2ui-tool-drawer');
          if (drawer) drawer.remove();
          if (node.open) node.open = false;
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
    }
  }
  return true;
}

/* Client-side incremental `st.blocks` maintenance for real-time SSE events */
function a2uiResetClientStreamState(phase = '', runner = '') {
  return {
    text: '',
    shownLen: 0,
    _lastRenderedLen: -1,
    _lastBlocksSig: '',
    thinking: '',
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
