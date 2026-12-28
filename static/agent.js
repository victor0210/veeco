'use strict';
function agentUiText(source) { return globalThis.ApliotI18n?.label?.(source) ?? source; }

const _taskSubagentsCache = new Map();
const _subagentTimelinesCache = new Map();
const _openSubagentFoldTasks = new Set();
const _openSubagentDetailIds = new Set();
const _SUBAGENT_HINT_RE = /(?:invoke_subagent|define_subagent|send_message|manage_subagents|spawn_agent|send_input|followup_task|close_agent|collab|^task$|^agent$)/i;

function _taskLikelyHasSubagents(t, detail, streamSnap) {
  if (!t || !t.id) return false;
  if (streamSnap?.has_subagents) return true;
  const cached = _taskSubagentsCache.get(t.id);
  if (cached?.data?.has_subagents) return true;
  const checkBlocks = (blks) => {
    if (!Array.isArray(blks)) return false;
    for (const b of blks) {
      if (b?.type === 'tool_group' && Array.isArray(b.tools)) {
        for (const tl of b.tools) {
          const nm = String(tl?.name || '').replace(/^run\s+/i, '').trim();
          if (_SUBAGENT_HINT_RE.test(nm) || tl?.subagent_id) return true;
        }
      }
    }
    return false;
  };
  if (checkBlocks(streamSnap?.blocks)) return true;
  for (const turn of (detail?.turns || [])) {
    if (checkBlocks(turn?.blocks)) return true;
  }
  const bodyTxt = String(detail?.delivery?.body || '');
  if (/子\s*agent|subagent/i.test(bodyTxt)) return true;
  return false;
}

function _maybeFetchTaskSubagents(tid, t, opts = {}) {
  if (!tid || typeof api !== 'function') return;
  const isRunning = t?.status === 'running';
  const updatedKey = `${t?.status || ''}:${t?.updated || 0}`;
  const existing = _taskSubagentsCache.get(tid);
  const nowMs = Date.now();
  if (existing?.loading) return;
  if (!opts.force && existing) {
    if (!isRunning && existing.updatedKey === updatedKey && existing.data) return;
    if (isRunning && (nowMs - Number(existing.fetchedAt || 0)) < 2500) return;
  }
  const openSubId = opts.subId || [..._openSubagentDetailIds].find(k => k.startsWith(`${tid}:`))?.slice(tid.length + 1) || '';
  const qs = openSubId ? `?sub_id=${encodeURIComponent(openSubId)}` : '';
  const prevSig = existing?.data ? JSON.stringify((existing.data.items || []).map(x => [x.id, x.status, x.turn_count, x.step_count, x.latest_activity, (x.timeline || []).length])) : '';
  _taskSubagentsCache.set(tid, { updatedKey, loading: true, data: existing?.data || null, fetchedAt: nowMs });
  api(`/api/task/${encodeURIComponent(tid)}/subagents${qs}`).then(res => {
    const nextSig = res ? JSON.stringify((res.items || []).map(x => [x.id, x.status, x.turn_count, x.step_count, x.latest_activity, (x.timeline || []).length])) : '';
    _taskSubagentsCache.set(tid, { updatedKey, loading: false, data: res, fetchedAt: Date.now() });
    for (const it of (res?.items || [])) {
      if (it?.timeline_loaded && Array.isArray(it.timeline)) {
        _subagentTimelinesCache.set(`${tid}:${it.id}`, { loading: false, timeline: it.timeline, fetchedAt: Date.now() });
      }
    }
    if (nextSig !== prevSig && typeof render === 'function') render();
  }).catch(() => {
    _taskSubagentsCache.set(tid, { updatedKey, loading: false, data: existing?.data || null, fetchedAt: Date.now() });
  });
}

function _renderSubagentTimelineHtml(tid, item) {
  const tlKey = `${tid}:${item.id}`;
  const cachedTl = _subagentTimelinesCache.get(tlKey);
  const rows = (item.timeline_loaded && Array.isArray(item.timeline))
    ? item.timeline
    : (Array.isArray(cachedTl?.timeline) ? cachedTl.timeline : null);
  if (cachedTl?.loading && !rows) {
    return '<div class="cf-subagent-tl-empty">正在加载子 Agent 详情…</div>';
  }
  if (!rows || !rows.length) {
    return '<div class="cf-subagent-tl-empty">暂无可展示的详细交互记录</div>';
  }
  const kindLbl = { delegated: '主 Agent 交办', thinking: '思考摘要', tool: '工具步骤', reply: '子 Agent 回复' };
  return `<div class="cf-subagent-timeline">${rows.map(r => {
    const k = String(r?.kind || 'reply');
    const lbl = kindLbl[k] || '交互';
    return `<div class="cf-subagent-tl-row is-${esc(k)}">
      <span class="cf-subagent-tl-kind">${esc(lbl)}</span>
      <span class="cf-subagent-tl-text">${esc(String(r?.text || ''))}</span>
    </div>`;
  }).join('')}</div>`;
}

function renderTaskSubagentsSection(t, detail, streamSnap, opts = {}) {
  if (!t || !t.id) return '';
  if (!_taskLikelyHasSubagents(t, detail, streamSnap)) return '';
  _maybeFetchTaskSubagents(t.id, t);
  const entry = _taskSubagentsCache.get(t.id);
  const items = Array.isArray(entry?.data?.items) ? entry.data.items : [];
  if (!items.length) return '';

  const isLive = !opts.hasDelivery;
  const runCnt = Number(entry.data.running_count || 0);
  const totalTurns = Number(entry.data.total_turns || 0);
  const summaryText = isLive
    ? (runCnt > 0 ? `子 Agent 协作 · ${runCnt} 个运行中` : `子 Agent 协作 · 共 ${items.length} 个`)
    : `已协作 ${items.length} 个子 Agent${totalTurns > 0 ? `（共 ${totalTurns} 轮交互）` : ''}`;

  const rowsHtml = items.map(it => {
    const subKey = `${t.id}:${it.id}`;
    const isExp = _openSubagentDetailIds.has(subKey);
    const isRun = it.status === 'running';
    const metaParts = [];
    if (it.turn_count > 0) metaParts.push(`${it.turn_count} 轮交互`);
    if (it.step_count > 0) metaParts.push(`${it.step_count} 步`);
    if (it.tool_count > 0) metaParts.push(`${it.tool_count} 次工具`);
    const metaText = isRun ? `执行中${metaParts.length ? ` · ${metaParts.join(' · ')}` : ''}` : (metaParts.join(' · ') || '已完成');
    const dotHtml = isRun
      ? '<span class="a2ui-tool-live-dot" aria-hidden="true"></span>'
      : '<span class="cf-subagent-done-dot" aria-hidden="true">✓</span>';
    return `<div class="cf-subagent-row${isExp ? ' is-open' : ''}${isRun ? ' is-running' : ''}">
      <button type="button" class="cf-subagent-row-btn" data-cmd="togglesubagentdetail" data-task="${esc(t.id)}" data-sub="${esc(it.id)}" aria-expanded="${isExp ? 'true' : 'false'}">
        <span class="cf-subagent-status">${dotHtml}</span>
        <span class="cf-subagent-main">
          <span class="cf-subagent-head">
            <span class="cf-subagent-role truncate">${esc(it.role || it.type_name || '子 Agent')}</span>
            ${it.type_name ? `<span class="cf-subagent-tag">${esc(it.type_name)}</span>` : ''}
            ${it.model ? `<span class="cf-subagent-tag is-dim">${esc(it.model)}</span>` : ''}
          </span>
          <span class="cf-subagent-meta truncate">${esc(metaText)}${it.latest_activity ? ` · ${esc(it.latest_activity)}` : ''}</span>
        </span>
        <span class="cf-subagent-chev" aria-hidden="true">${isExp ? '收起' : '详情'} ›</span>
      </button>
      ${isExp ? _renderSubagentTimelineHtml(t.id, it) : ''}
    </div>`;
  }).join('');

  if (isLive) {
    const foldOpen = !_openSubagentFoldTasks.has(`closed:${t.id}`);
    return `<details class="cf-subagents-sec is-live" data-subagent-fold="${esc(t.id)}"${foldOpen ? ' open' : ''}>
      <summary class="cf-subagents-sum">${runCnt > 0 ? '<span class="a2ui-tool-live-dot" aria-hidden="true"></span>' : ''}<span>${esc(summaryText)}</span><span class="a2ui-tool-chev" aria-hidden="true">›</span></summary>
      <div class="cf-subagents-list">${rowsHtml}</div>
    </details>`;
  }
  const foldOpen = _openSubagentFoldTasks.has(`open:${t.id}`);
  return `<details class="a2ui-worked-fold cf-subagents-fold" data-subagent-fold="${esc(t.id)}"${foldOpen ? ' open' : ''}>
    <summary class="a2ui-worked-sum"><span>${esc(summaryText)}</span><span class="a2ui-tool-chev" aria-hidden="true">›</span></summary>
    <div class="cf-subagents-list">${rowsHtml}</div>
  </details>`;
}

if (typeof document !== 'undefined' && !globalThis.__veecoSubagentEventsBound) {
  globalThis.__veecoSubagentEventsBound = true;
  document.addEventListener('toggle', e => {
    const det = e.target;
    if (!det?.matches?.('details[data-subagent-fold]')) return;
    const tid = det.dataset.subagentFold || '';
    if (!tid) return;
    if (det.classList.contains('is-live')) {
      if (det.open) _openSubagentFoldTasks.delete(`closed:${tid}`);
      else _openSubagentFoldTasks.add(`closed:${tid}`);
    } else {
      if (det.open) _openSubagentFoldTasks.add(`open:${tid}`);
      else _openSubagentFoldTasks.delete(`open:${tid}`);
    }
  }, true);
}

const KB_CONNECTOR_LABELS={
  local_fs:'本地文件',
  public_web:'公网文档',
  feishu_doc:'飞书文档',
  dingtalk_doc:'钉钉文档',
  browser_session:'登录态网页',
  mcp_source:'MCP 源',
};
const KB_TRIGGER_LABELS={
  on_demand:'按需检索',
  always_attach:'常驻参考',
  explicit_only:'仅 @ 引用',
};
const CTX_AGENT_PRESETS={
  knowledge:{
    label:'知识库助手',
    placeholder:'粘贴文档链接，或告诉我你想接入什么…',
    chips:[
      {label:'接入飞书文档',text:'接入飞书知识库 https://example.feishu.cn/wiki/demo ，只读'},
      {label:'挂载本地文档',text:'挂载本地文档 研发规范.md'},
      {label:'接入网页文档',text:'接入需要登录的文档 https://docs.example.com/internal'},
    ],
  },
  projects:{
    label:'专项助手',
    placeholder:'输入需持续跟进与验收的专项…',
    chips:[
      {label:'发起专项',text:'发起一个专项：本周完成核心页面体验优化并补齐回归测试'},
      {label:'安排周复盘',text:'每周五下午 5 点汇总本周专项进度'},
    ],
  },
  schedules:{
    label:'定时助手',
    placeholder:'例如：每天早上 9 点汇总进度…',
    chips:[
      {label:'每天早 9 点汇总',text:'每天早上 9 点汇总当前任务进度'},
      {label:'每周一巡检竞品',text:'每周一下午 3 点调研竞品最新动态'},
    ],
  },
  skills:{
    label:'对话助手',
    placeholder:'告诉我你想做什么…',
    chips:[
      {label:'新建任务',text:'创建一个研发任务：梳理当前项目常用 Skills'},
      {label:'接入文档',text:'挂载本地文档 团队规范.md'},
    ],
  },
};

const _COMPOSER_PULSE_SLASH_CMDS=new Set(['goals','risk','risks','today','agenda','projects','pulse']);
const _COMPOSER_FALLBACK_SLASH_CMDS=['queue','steer','plan','goal','schedule','ask','review','compact','stop'];

function _resolveComposerBuiltinSlashSet(){
  const set=new Set(_COMPOSER_PULSE_SLASH_CMDS);
  const defs=(typeof AP_SLASH_COMMANDS!=='undefined'&&Array.isArray(AP_SLASH_COMMANDS))?AP_SLASH_COMMANDS:null;
  if(defs){
    for(const c of defs){
      const nm=String(c?.name||'').trim().toLowerCase();
      if(nm)set.add(nm);
    }
  }else{
    for(const nm of _COMPOSER_FALLBACK_SLASH_CMDS)set.add(nm);
  }
  return set;
}

function _resolveComposerSkillSlugSet(lineId,{includeAllLines=false}={}){
  const set=new Set();
  const cleanLine=String(lineId||'').trim();
  if(typeof skillsState!=='undefined'&&skillsState){
    if(Array.isArray(skillsState.items)){
      for(const it of skillsState.items){
        if(!it||it.enabled===false||it.broken)continue;
        const slug=String(it.slug||'').trim().toLowerCase();
        if(!slug)continue;
        if(includeAllLines||it.scope==='global'||(it.scope==='project'&&(!cleanLine||it.line===cleanLine))){
          set.add(slug);
        }
      }
    }
    if(Array.isArray(skillsState.recent)){
      for(const r of skillsState.recent){
        const slug=String(r?.slug||'').trim().toLowerCase();
        if(slug)set.add(slug);
      }
    }
  }
  return set;
}

function _resolveLineIdForComposerEl(el){
  if(!el)return (typeof line!=='undefined'&&line)?String(line):'';
  const id=el.id||'';
  const form=el.closest?.('form');
  if(id==='todoDispatchInput'||id==='ceoDispatchInput'){
    return String(form?.querySelector?.('[name="line"]')?.value||(typeof line!=='undefined'&&line)||'');
  }
  if(id==='agentInput'){
    if(form?.dataset?.goalId||form?.dataset?.goalStart)return form.dataset.goalLine;
    if(form?.dataset?.botComposer==='1'&&typeof botState!=='undefined'&&botState?.dispatchLine)return String(botState.dispatchLine);
    if(typeof activeThread!=='undefined'&&activeThread?.line)return String(activeThread.line);
    return (typeof line!=='undefined'&&line)?String(line):'';
  }
  if(id==='sessionFollowupInput')return String(form?.dataset?.originLine||(typeof line!=='undefined'&&line)||'');
  if(id==='officeBriefingReplyInput'||id==='officeComposerInput')return String(form?.dataset?.taskLine||(typeof line!=='undefined'&&line)||'');
  if(id==='officeOmniInput'&&typeof selectedOmniLine==='function')return String(selectedOmniLine()||'');
  if(id==='mcComposeInput'&&typeof mobileCodexState!=='undefined'&&mobileCodexState?.compose?.line)return String(mobileCodexState.compose.line);
  return (typeof line!=='undefined'&&line)?String(line):'';
}

function _collectComposerKeywordSpans(rawText, { mode = 'pill', atStart = true, lineId = '' } = {}){
  const text=String(rawText||'');
  if(!text||(!text.includes('/')&&!text.includes('@')&&!text.includes('#')))return [];
  const spans=[];
  const escRe=s=>s.replace(/[.*+?^${}()|[\]\\]/g,'\\$&');

  if(text.includes('/')){
    const builtinSet=_resolveComposerBuiltinSlashSet();
    if(atStart!==false){
      const leadM=text.match(/^(\s*)(\/([A-Za-z][A-Za-z0-9_-]*))(?=$|\s|[\u4e00-\u9fa5，,。：:；;！!？?）)\]】])/);
      if(leadM){
        const cmdName=leadM[3].toLowerCase();
        if(builtinSet.has(cmdName)){
          const start=leadM[1].length;
          spans.push({start,end:start+leadM[2].length,tone:cmdName==='stop'?'is-slash-danger':'is-slash-cmd'});
        }
      }
    }
    const skillSet=_resolveComposerSkillSlugSet(lineId,{includeAllLines:mode==='pill'});
    if(skillSet.size>0){
      const skRe=/(^|[\s(（\[【])(\/([A-Za-z0-9][A-Za-z0-9_-]{0,63}))(?![A-Za-z0-9_\/-])/g;
      let m;
      while((m=skRe.exec(text))!==null){
        const slug=m[3].toLowerCase();
        if(!builtinSet.has(slug)&&skillSet.has(slug)){
          const start=m.index+m[1].length;
          spans.push({start,end:start+m[2].length,tone:'is-slash-skill'});
        }
      }
    }
  }

  if(text.includes('@')){
    const sources=((typeof data!=='undefined'&&data?.knowledge_sources)||[])
      .filter(s=>s&&String(s.name||'').trim()&&(mode==='pill'||s.enabled))
      .map(s=>String(s.name).trim());
    const uniqueNames=Array.from(new Set(sources)).sort((a,b)=>b.length-a.length);
    if(uniqueNames.length){
      const kbRe=new RegExp(`@(?:${uniqueNames.map(escRe).join('|')})(?![A-Za-z0-9_])`,'gi');
      let m;
      while((m=kbRe.exec(text))!==null){
        const start=m.index;
        if(start>0&&/[A-Za-z0-9._%+-]/.test(text[start-1]))continue;
        spans.push({start,end:start+m[0].length,tone:'is-kb-mention'});
      }
    }
    const atTaskRe=/@任务「[^」\r\n]{1,120}」/g;
    let tm;
    while((tm=atTaskRe.exec(text))!==null){
      const start=tm.index;
      if(start>0&&/[A-Za-z0-9._%+-]/.test(text[start-1]))continue;
      spans.push({start,end:start+tm[0].length,tone:'is-task-ref'});
    }
    const atFileRe=/(^|[\s(（\[【，,。：:])(@(?:[A-Za-z0-9_.\-\u4e00-\u9fa5]+(?:\/[A-Za-z0-9_.\-\u4e00-\u9fa5]+)+\/?|(?:Makefile|Dockerfile|AGENTS\.md|CLAUDE\.md|README(?:\.[A-Za-z0-9_-]+)?\.md|VERSION|LICENSE)(?![A-Za-z0-9_.-])|[A-Za-z0-9_.\-\u4e00-\u9fa5]+\.(?:py|js|mjs|cjs|ts|tsx|jsx|css|scss|less|html|htm|md|mdx|txt|csv|tsv|json|jsonl|ya?ml|toml|ini|cfg|conf|sh|bash|zsh|sql|swift|kt|kts|go|rs|java|c|cc|cpp|h|hpp|rb|php|vue|svelte|astro|xml|svg|pdf|png|jpe?g|webp|gif)(?![A-Za-z0-9_.-])))/g;
    let fm;
    while((fm=atFileRe.exec(text))!==null){
      const start=fm.index+fm[1].length;
      spans.push({start,end:start+fm[2].length,tone:'is-at-file'});
    }
  }

  if(text.includes('#')){
    const hashTaskRe=/(^|[\s(（\[【，,。：:])(#task\d+)\b/gi;
    let hm;
    while((hm=hashTaskRe.exec(text))!==null){
      const start=hm.index+hm[1].length;
      spans.push({start,end:start+hm[2].length,tone:'is-task-ref'});
    }
  }

  if(!spans.length)return [];
  spans.sort((a,b)=>a.start-b.start||(b.end-b.start)-(a.end-a.start));
  const merged=[];
  let cursor=0;
  for(const sp of spans){
    if(sp.start<cursor)continue;
    merged.push(sp);
    cursor=sp.end;
  }
  return merged;
}

function formatKbMentionsHtml(rawText, { mode = 'pill', atStart = true, lineId = '' } = {}){
  const text=String(rawText||'');
  const trail=mode==='backdrop'&&text.endsWith('\n')?'\u200b':'';
  const merged=_collectComposerKeywordSpans(text,{mode,atStart,lineId});
  if(!merged.length)return esc(text)+trail;

  const tag=mode==='backdrop'?'mark':'span';
  const cls=mode==='backdrop'?'kb-mention-hl':'kb-mention-pill';
  let out='';
  let last=0;
  for(let i=0;i<merged.length;i++){
    const sp=merged[i];
    const tokText=text.slice(sp.start,sp.end);
    const escTok=esc(tokText);
    out+=esc(text.slice(last,sp.start));
    let extraCls=sp.tone?(' '+sp.tone):'';
    if(mode==='backdrop'){
      const prev=i>0?merged[i-1]:null;
      const next=i+1<merged.length?merged[i+1]:null;
      const chBefore=sp.start>0?text[sp.start-1]:'';
      const chAfter=sp.end<text.length?text[sp.end]:'';
      if(!chBefore||chBefore==='\n'||(sp.start>=2&&chBefore===' '&&text[sp.start-2]===' '))extraCls+=' is-open-left';
      else if(prev&&sp.start-prev.end===1&&text[prev.end]===' ')extraCls+=' is-adj-left';
      else if(chBefore!==' '&&chBefore!=='\t')extraCls+=' is-tight-left';
      if(!chAfter||chAfter==='\n')extraCls+=' is-open-right';
      else if(next&&next.start-sp.end===1&&text[sp.end]===' ')extraCls+=' is-adj-right';
      else if(chAfter!==' '&&chAfter!=='\t')extraCls+=' is-tight-right';
    }
    out+=`<${tag} class="${cls}${extraCls}">${escTok}</${tag}>`;
    last=sp.end;
  }
  out+=esc(text.slice(last));
  return out+trail;
}

function _syncComposerCaretSolidState(el,spansOpt){
  const wrap=el?.closest?.('.kb-mention-wrap');
  if(!wrap)return;
  if(!wrap.classList.contains('has-kw-hl')){
    wrap.classList.remove('is-caret-on-solid');
    return;
  }
  const s=typeof el.selectionStart==='number'?el.selectionStart:-1;
  const e=typeof el.selectionEnd==='number'?el.selectionEnd:-1;
  if(s<0||s!==e){
    wrap.classList.remove('is-caret-on-solid');
    return;
  }
  const spans=Array.isArray(spansOpt)?spansOpt:_collectComposerKeywordSpans(el.value||'',{mode:'backdrop',lineId:_resolveLineIdForComposerEl(el)});
  const onSolid=spans.some(sp=>{
    if(!((s>sp.start||sp.start===0)&&s<=sp.end))return false;
    if(sp.tone==='is-at-file'||sp.tone==='is-task-ref'){
      const isDark=typeof document!=='undefined'&&(document.documentElement?.dataset?.theme==='dark'||Boolean(el.closest?.('.skin-codex,.theme-atc,.skin-dark,.skin-midnight')));
      return isDark;
    }
    return true;
  });
  wrap.classList.toggle('is-caret-on-solid',onSolid);
}

const _composerSpellcheck=new WeakMap();
function syncKbMentionBackdrop(el){
  if(!el||!el.matches?.('textarea[data-kb-mention="1"]'))return;
  const wrap=el.closest?.('.kb-mention-wrap');
  const backdrop=wrap?.querySelector?.('.kb-mention-backdrop');
  if(!backdrop)return;
  const lineId=_resolveLineIdForComposerEl(el);
  const val=el.value||'';
  const html=formatKbMentionsHtml(val,{mode:'backdrop',lineId});
  backdrop.innerHTML=html;
  const hasHl=Boolean(backdrop.querySelector('.kb-mention-hl'));
  // Native spelling markers can paint through transparent text in Electron.
  const typingSlash=val.includes('/')&&window.slashTokenAtCursor?.(el);
  if(hasHl||typingSlash){
    if(el.spellcheck){
      _composerSpellcheck.set(el,el.getAttribute('spellcheck'));
      el.spellcheck=false;
    }
  }else if(_composerSpellcheck.has(el)){
    const original=_composerSpellcheck.get(el);
    if(original===null)el.removeAttribute('spellcheck');
    else el.setAttribute('spellcheck',original);
    _composerSpellcheck.delete(el);
  }
  wrap.classList.toggle('has-kw-hl',hasHl);
  _syncComposerCaretSolidState(el);
  if(el.clientWidth>0&&el.offsetWidth>el.clientWidth+1){
    backdrop.style.width=`${el.clientWidth}px`;
  }else if(backdrop.style.width){
    backdrop.style.width='';
  }
  backdrop.scrollTop=el.scrollTop||0;
  backdrop.scrollLeft=el.scrollLeft||0;
}

function syncAllKbMentionBackdrops(rootEl){
  const scope=rootEl||document;
  scope.querySelectorAll?.('textarea[data-kb-mention="1"]').forEach(syncKbMentionBackdrop);
}

const _openStageDraftTasks=new Set();
if(typeof document!=='undefined'){
  document.addEventListener('toggle',e=>{
    const det=e.target;
    const tid=det?.dataset?.stageDraftTask;
    if(!tid)return;
    if(det.open)_openStageDraftTasks.add(tid);
    else _openStageDraftTasks.delete(tid);
  },true);
}

function renderBoundKbChips({ lineId = '', threadId = '', taskId = '', inline = false } = {}){
  const bindings=data?.knowledge_bindings||{};
  const allSources=(data?.knowledge_sources||[]).filter(s=>s&&s.enabled);
  if(!allSources.length)return '';
  const byId=new Map(allSources.map(s=>[s.id,s]));
  const threadSet=new Set((threadId&&bindings.threads?.[threadId])||[]);
  const taskSet=new Set((taskId&&bindings.tasks?.[taskId])||[]);
  const ordered=[];
  const seen=new Set();
  for(const id of [...threadSet,...taskSet]){
    if(seen.has(id)||!byId.has(id))continue;
    seen.add(id);
    const scopeKind=taskSet.has(id)?'task':'thread';
    const scopeId=taskSet.has(id)?taskId:threadId;
    ordered.push({src:byId.get(id),scopeKind,scopeId});
  }
  if(!ordered.length)return '';
  const chips=ordered.map(it=>{
    const scopeTip='本会话引用 · 点击 × 取消';
    const unbindKey=`${it.scopeKind}:${it.scopeId}:${it.src.id}`;
    return `<span class="kb-ref-chip" title="${esc(scopeTip)}"><span class="kb-ref-name truncate">@${esc(it.src.name)}</span><button type="button" class="kb-ref-x" data-cmd="kbunbind" data-key="${esc(unbindKey)}" aria-label="取消引用 ${esc(it.src.name)}" title="${esc(scopeTip)}">×</button></span>`;
  }).join('');
  if(inline)return `<span class="kb-ref-inline" aria-label="已引用知识库">${chips}</span>`;
  return `<div class="kb-ref-strip" aria-label="已引用知识库">${chips}</div>`;
}

function renderProposalCard(kind, pid){
  const prop=data?.agent_proposals?.[pid];
  if(!prop)return `<div class="inline-retired">${pill('该提案记录已归档或不可用','muted')}</div>`;
  const st=prop.status||'pending';
  const basePayload=prop.payload||{};
  const ov=(typeof ctxAgentDockState!=='undefined'&&ctxAgentDockState.proposalOv?.[pid])||{};
  const p={...basePayload,...ov};

  if(kind==='knowledge_proposal'){
    const connLbl=KB_CONNECTOR_LABELS[p.connector]||p.provider||'知识源';
    const shareInLine=Boolean(p.share_in_line);
    const shareLbl=shareInLine?'本项目共享':'@ 引用';
    if(st==='confirmed'){
      return `<article class="card inline-settled proposal-card"><div class="row">${org(p.line||prop.line)}${pill('✓ 已接入知识库','ok')}<span class="chip">${esc(connLbl)}</span><span class="chip">${esc(shareLbl)}</span></div><div class="row"><h3>${esc(p.name||'外部知识源')}</h3><div class="actions">${button('查看知识库','page','knowledge','btn-ghost btn-sm')}</div></div></article>`;
    }
    if(st==='dismissed'){
      return `<div class="inline-retired">${pill('已取消该知识源接入提案','muted')}</div>`;
    }
    const authTone=p.auth_state==='ready'?'ok':(p.auth_state==='error'?'warn':'run');
    const authLbl=p.auth_state==='ready'?'可接入':(p.auth_state==='needs_auth'?'需授权':(p.auth_state==='error'?'地址异常':agentUiText('待确认')));
    const showAuthNote=Boolean(p.auth_hint&&p.auth_state!=='ready');
    const authAction=p.auth_state==='needs_auth'
      ?(p.provider==='browser'
        ?button('打开隔离浏览器','page','settings','btn-sm subtle')
        :button('去配置凭证','page','settings','btn-sm subtle'))
      :'';
    return `<article class="card proposal-card is-kb" data-proposal-id="${esc(pid)}">
      <div class="row"><div class="marks">${org(p.line||prop.line)}${pill(authLbl,authTone)}<span class="chip">${esc(connLbl)}</span></div></div>
      <h3>${esc(p.name||'外部知识源')}</h3>
      <label class="proposal-field"><span>文档地址</span><input type="text" class="proposal-locator-in" data-proposal-field="locator" data-proposal-id="${esc(pid)}" value="${esc(p.locator||'')}" placeholder="文档链接或本地 .md 文件名"></label>
      ${showAuthNote?`<div class="proposal-auth-note"><span>${esc(p.auth_hint)}</span>${authAction}</div>`:''}
      ${p.preview?`<div class="proposal-preview"><small>内容预览</small><p>${esc(p.preview)}</p></div>`:''}
      <div class="proposal-policy-row">
        <span class="proposal-policy-lbl">引用方式</span>
        <div class="proposal-seg">
          <button type="button" class="proposal-seg-btn ${!shareInLine?'is-active':''}" data-cmd="proposalshareline" data-key="${esc(pid)}:0">@ 引用</button>
          <button type="button" class="proposal-seg-btn ${shareInLine?'is-active':''}" data-cmd="proposalshareline" data-key="${esc(pid)}:1">本项目共享</button>
        </div>
      </div>
      <div class="actions">
        ${button('确认接入','proposalconfirm',pid,'primary btn-sm')}
        ${button(agentUiText('取消'),'proposaldismiss',pid,'btn-ghost btn-sm')}
      </div>
    </article>`;
  }

  if(kind==='goal_proposal'){
    if(st==='confirmed'){
      return `<article class="card inline-settled proposal-card"><div class="row">${org(p.line||prop.line)}${pill('✓ 已立项并启动推进','ok')}</div><div class="row"><h3>${esc(p.title||'新专项')}</h3><div class="actions">${prop.result_id?button('打开专项详情','goaldetail',prop.result_id,'btn-ghost btn-sm'):button('前往专项页','page','projects','btn-ghost btn-sm')}</div></div></article>`;
    }
    if(st==='dismissed'){
      return `<div class="inline-retired">${pill('已取消该专项立项提案','muted')}</div>`;
    }
    const ms=Array.isArray(p.milestones)?p.milestones.slice(0,3):[];
    return `<article class="card proposal-card is-goal" data-proposal-id="${esc(pid)}">
      <div class="row"><div class="marks">${org(p.line||prop.line)}${pill(agentUiText('专项'),'run')}<span class="chip">${ms.length} 个里程碑</span></div></div>
      <h3>${esc(p.title||agentUiText('发起专项'))}</h3>
      ${p.summary?`<p class="hint">${esc(p.summary)}</p>`:''}
      ${ms.length?`<ul class="proposal-ms-list">${ms.map((m,i)=>`<li><span class="mono">M${i+1}</span><span>${esc(m.title||'')}</span></li>`).join('')}</ul>`:''}
      <div class="actions">
        ${button('确认立项','proposalconfirm',pid,'primary btn-sm')}
        ${button(agentUiText('取消'),'proposaldismiss',pid,'btn-ghost btn-sm')}
      </div>
    </article>`;
  }

  if(kind==='schedule_proposal'){
    if(st==='confirmed'){
      return `<article class="card inline-settled proposal-card"><div class="row">${org(p.line||prop.line)}${pill('✓ 已创建定时任务','ok')}<span class="chip">${esc(p.summary||'')}</span></div><div class="row"><h3>${esc(p.title||agentUiText('定时任务'))}</h3><div class="actions">${button('查看定时任务','page','schedules','btn-ghost btn-sm')}</div></div></article>`;
    }
    if(st==='dismissed'){
      return `<div class="inline-retired">${pill('已取消该定时任务提案','muted')}</div>`;
    }
    return `<article class="card proposal-card is-sched" data-proposal-id="${esc(pid)}">
      <div class="row"><div class="marks">${org(p.line||prop.line)}${pill(agentUiText('定时任务'),'run')}<span class="chip">${esc(p.summary||'每天 09:00')}</span></div></div>
      <h3>${esc(p.title||agentUiText('定时任务'))}</h3>
      ${p.instructions?`<p class="hint">${esc(String(p.instructions).slice(0,180))}</p>`:''}
      <div class="actions">
        ${button('确认创建定时任务','proposalconfirm',pid,'primary btn-sm')}
        ${button(agentUiText('取消'),'proposaldismiss',pid,'btn-ghost btn-sm')}
      </div>
    </article>`;
  }

  if(kind==='mcp_tool_proposal'){
    const srvLabel=p.server_name||p.server_id||'MCP';
    const toolLabel=p.tool_name||'tool';
    if(st==='confirmed'){
      return `<article class="card inline-settled proposal-card"><div class="row">${org(prop.line)}${pill('✓ 已执行 MCP 写操作','ok')}<span class="chip">${esc(srvLabel)}</span></div><div class="row"><h3>${esc(toolLabel)}</h3></div></article>`;
    }
    if(st==='dismissed'){
      return `<div class="inline-retired">${pill('已取消该 MCP 写操作提案','muted')}</div>`;
    }
    const argPreview=JSON.stringify(p.arguments||{}).slice(0,220);
    return `<article class="card proposal-card is-mcp" data-proposal-id="${esc(pid)}">
      <div class="row"><div class="marks">${org(prop.line)}${pill('MCP 写操作确认','warn')}<span class="chip">${esc(srvLabel)}</span></div></div>
      <h3>${esc(toolLabel)}</h3>
      <p class="hint">参数：${esc(argPreview)}</p>
      <div class="actions">
        ${button(agentUiText('确认执行'),'proposalconfirm',pid,'primary btn-sm')}
        ${button(agentUiText('取消'),'proposaldismiss',pid,'btn-ghost btn-sm')}
      </div>
    </article>`;
  }
  return '';
}

function renderContextualAgentDock(pageCtx){
  const ctx=String(pageCtx||'knowledge');
  const preset=CTX_AGENT_PRESETS[ctx]||CTX_AGENT_PRESETS.knowledge;
  const st=(typeof ctxAgentDockState!=='undefined')?ctxAgentDockState:{threads:{},open:{},sending:'',drafts:{}};
  const thread=st.threads?.[ctx]||null;
  const msgs=Array.isArray(thread?.messages)?thread.messages:[];
  const isSending=st.sending===ctx;
  const isOpen=Boolean(st.open?.[ctx]&&(msgs.length>0||isSending));
  const draft=String(st.drafts?.[ctx]||'');
  const latestCardIdx=new Map();
  msgs.forEach((m,i)=>{
    for(const c of (m.cards||[]))if(c?.kind)latestCardIdx.set(c.kind+':'+(c.id||''),i);
  });
  const streamHtml=isOpen
    ?`<div class="ctx-agent-thread" data-ctx-drawer="${esc(ctx)}">
        <div class="ctx-agent-thread-bar">
          <span class="ctx-agent-thread-meta">${esc(agentUiText(preset.label))}</span>
          <div class="ctx-agent-thread-acts">
            ${thread?.id?`<button type="button" class="btn-ghost btn-sm" data-cmd="ctxagentopen" data-key="${esc(ctx)}">在会话中打开 ›</button>`:''}
            <button type="button" class="btn-ghost btn-sm" data-cmd="ctxagentnew" data-key="${esc(ctx)}">${agentUiText('新对话')}</button>
            <button type="button" class="icon-btn-xs" data-cmd="ctxagenttoggle" data-key="${esc(ctx)}" aria-label="收起对话">×</button>
          </div>
        </div>
        <div class="chat-stream ctx-agent-stream" id="ctxAgentScroll_${esc(ctx)}">
          ${msgs.slice(-8).map((m,i)=>renderMessage(m,Math.max(0,msgs.length-8)+i,latestCardIdx,msgs)).join('')}
          ${isSending?`<div class="cf-work-stream ctx-agent-working"><span class="cf-work-dot" aria-hidden="true"></span><span>思考与处理中…</span></div>`:''}
        </div>
      </div>`
    :(msgs.length
      ?`<div class="ctx-agent-collapsed-bar">
          <button type="button" class="ctx-agent-pill-toggle" data-cmd="ctxagenttoggle" data-key="${esc(ctx)}"><span>继续对话 (${msgs.length})</span></button>
          ${thread?.id?`<button type="button" class="btn-ghost btn-sm" data-cmd="ctxagentopen" data-key="${esc(ctx)}">在会话中打开 ›</button>`:''}
        </div>`
      :'');
  const chipsHtml=(!isOpen&&!msgs.length)
    ?`<div class="ctx-agent-chips">${preset.chips.map(ch=>`<button type="button" class="ctx-agent-chip" data-cmd="ctxagentchip" data-key="${esc(ctx)}" data-prompt="${esc(ch.text)}">${esc(agentUiText(ch.label))}</button>`).join('')}</div>`
    :'';
  const boundKbHtml=renderBoundKbChips({lineId:line||'',threadId:thread?.id||''});
  return `<section class="ctx-agent-dock ${isOpen?'is-conversing':''}" data-ctx-agent-dock="${esc(ctx)}" aria-label="${esc(agentUiText(preset.label))}">
    ${streamHtml}
    <div class="ctx-agent-composer-wrap">
      <div class="ctx-agent-composer-inner">
        ${boundKbHtml}
        ${chipsHtml}
        <form class="composer-box ctx-agent-form" data-ctx-page="${esc(ctx)}">
          <div class="kb-mention-wrap">
            <div class="kb-mention-backdrop" aria-hidden="true">${formatKbMentionsHtml(draft,{mode:'backdrop'})}</div>
            <textarea id="ctxAgentInput_${esc(ctx)}" class="ctx-agent-input" name="message" rows="1" data-kb-mention="1" placeholder="${esc(agentUiText(preset.placeholder))}" aria-label="${esc(agentUiText(preset.label))}" ${isSending?'disabled':''}>${esc(draft)}</textarea>
          </div>
          <div class="composer-bar">
            <div class="composer-meta"></div>
            <div class="composer-actions">
              <button type="submit" class="composer-send-btn" aria-label="${agentUiText('发送')}" ${isSending?'disabled':''}>${ICONS.send}</button>
            </div>
          </div>
        </form>
      </div>
    </div>
  </section>`;
}

function renderBotInlineTaskCard(t, opts = {}){
  if(!t)return '';
  const detail=(typeof botState!=='undefined'&&botState.taskDetails&&botState.taskDetails[t.id])||null;
  if((t.status==='done'||t.status==='running'||t.status==='waiting'||t.status==='blocked')&&typeof ensureBotTaskDetail==='function'){
    ensureBotTaskDetail(t.id,t.revision||0);
  }
  const steps=typeof taskPhases==='function'?taskPhases(t):(data.flows[t.flow]||[]);
  const exc=t.status==='blocked';
  const isWaitQ=t.status==='waiting'&&t.reason==='agent_question';
  const isWaitPlan=t.status==='waiting'&&t.reason==='plan_confirm';
  const isDone=t.status==='done';
  const isActive=['running','queued','publishing','remote'].includes(t.status);
  const stLabel=typeof getTaskStatusLabel==='function'?getTaskStatusLabel(t):(isWaitQ?agentUiText('等你回答'):(isWaitPlan?agentUiText('方案待确认'):(statuses[t.status]||t.status)));
  const isInfoTask=typeof isInfoSummaryTask==='function'&&isInfoSummaryTask(t);
  const tone=isDone?'ok':((exc||isWaitQ||isWaitPlan)?'warn':'run');
  const delivBody=String(detail?.delivery?.body||'').trim();
  const hasLongDeliv=delivBody.length>420;
  const delivPreview=hasLongDeliv?(delivBody.slice(0,420).trimEnd()+'…'):delivBody;
  const delivHtml=isDone
    ?(delivBody
      ?`<div class="bot-inline-delivery md">${typeof markdown==='function'?markdown(delivPreview,{suppressDiff:true}):esc(delivPreview)}</div>`+
        (hasLongDeliv?`<details class="bot-inline-deliv-more" data-disclosure="bot-deliv-${esc(t.id)}"><summary>${isInfoTask?'展开完整内容':'展开完整交付正文'}</summary><div class="bot-inline-delivery is-full md">${typeof markdown==='function'?markdown(delivBody,{suppressDiff:true}):esc(delivBody)}</div></details>`:'')
      :`<p class="hint">${isInfoTask?'已完成，正在加载内容…':'已完成交付，正在加载交付正文…'}</p>`)
    :'';
  const stepsHtml=(!isDone&&steps.length)
    ?`<div class="bot-inline-steps">${steps.map((s,i)=>`<span class="bot-inline-step ${i<t.stage?'is-done':(i===t.stage?(exc?'is-halt':'is-cur'):'')}">${esc(s)}</span>`).join('')}</div>`
    :'';
  return `<article class="card bot-inline-task-card is-${esc(tone)}" data-bot-live-task="${esc(t.id)}">
    <div class="bot-inline-task-head">
      <div class="marks">${org(t.line)}${pill(stLabel,tone)}${isActive?'<span class="lw-health-spin" aria-hidden="true"><i></i><i></i><i></i><i></i></span>':''}</div>
      <span class="bot-card-time">${t.updated?time(t.updated):''}</span>
    </div>
    <h3 class="bot-inline-task-title">${esc(_agDisplayTaskTitle(t))}</h3>
    ${stepsHtml}
    ${(!isDone&&t.reason&&!['agent_question','plan_confirm'].includes(t.reason))?`<p class="${exc?'warn-note':'hint'}">${esc(t.reason)}</p>`:''}
    ${delivHtml}
    <div class="bot-card-actions">
      ${isDone
        ?`${button('右栏完整阅读','canvas',t.id,'desktop-only btn-sm primary')}${button('打开完整会话','session','task:'+t.id,'btn-sm subtle')}<button type="button" class="btn-sm subtle" data-cmd="botfollowuptask" data-key="${esc(t.id)}">继续追问</button>`
        :(isWaitQ||isWaitPlan||exc
          ?`${button(isWaitQ?'去回答问题':(isWaitPlan?agentUiText('确认方案'):'打开接管'),'session','task:'+t.id,'btn-sm primary')}${exc?button(agentUiText('重试执行'),'resumetask',t.id,'btn-sm subtle'):''}${button('右栏查看','canvas',t.id,'desktop-only btn-sm subtle')}`
          :`${button('右栏查看','canvas',t.id,'desktop-only btn-sm subtle')}${button('打开完整会话','session','task:'+t.id,'btn-sm subtle')}`)}
    </div>
  </article>`;
}

function _agDisplayTaskTitle(item, fallback = ''){
  const raw = String(fallback || item?.title || '').trim();
  if (!raw) return '';
  if (typeof resolveMatterDisplayTitle === 'function') return resolveMatterDisplayTitle(item, raw);
  return raw;
}

function renderInlineCard(card){
  if(!card||!card.kind)return '';
  if(card.kind==='goal_blueprint'){
    const crits=Array.isArray(card.criteria)?card.criteria.slice(0,4):[];
    return `<article class="card bot-inline-task-card is-goal-bp">
      <div class="bot-inline-task-head"><div class="marks">${org(card.line||'personal')}${pill('目标工程立项','accent')}</div></div>
      <h3 class="bot-inline-task-title">${esc(card.title||'新建专项')}</h3>
      ${card.summary?`<p class="hint">${esc(String(card.summary).slice(0,220))}</p>`:''}
      ${crits.length?`<ul class="bot-goal-bp-crits">${crits.map(c=>`<li>${esc(c)}</li>`).join('')}</ul>`:''}
      <div class="bot-card-actions">
        <button type="button" class="btn-sm primary" data-cmd="botgoalopenproposal" data-line="${esc(card.line||'personal')}" data-title="${esc(card.title||'')}" data-intent="${esc(card.intent||card.title||'')}">立项并聊方案</button>
      </div>
    </article>`;
  }
  if(['knowledge_proposal','goal_proposal','schedule_proposal','mcp_tool_proposal'].includes(card.kind)){
    return renderProposalCard(card.kind,card.id);
  }
  const inBot=(typeof page!=='undefined'&&(page==='bot'||page==='today'));
  if(card.kind==='bot_task'||card.kind==='candidate'){
    const c=data.candidates.find(x=>x.id===card.id);
    if(c){
      if(inBot||card.kind==='bot_task'){
        return `<article class="card bot-inline-task-card is-cand" data-inline-candidate="${esc(c.id)}">
          <div class="bot-inline-task-head"><div class="marks">${org(c.line)}${pill('待你 1 键确认','warn')}</div><span class="bot-card-time">${c.created?time(c.created):''}</span></div>
          <h3 class="bot-inline-task-title">${esc(_agDisplayTaskTitle(c))}</h3>
          ${c.body&&c.body!==c.title?`<p class="hint">${esc(String(c.body).slice(0,220))}</p>`:''}
          <div class="bot-card-actions">
            <button type="button" class="btn-sm primary" data-cmd="botconfirmcand" data-key="${esc(c.id)}" data-ver="${esc(c.version||1)}">1 键确认启动</button>
            <button type="button" class="btn-sm subtle" data-cmd="session" data-key="candidate:${esc(c.id)}">调整详情</button>
            <button type="button" class="btn-sm subtle" data-cmd="botdismisscand" data-key="${esc(c.id)}">忽略</button>
          </div>
        </article>`;
      }
      return `<div class="inline-card-wrap" data-inline-candidate="${esc(c.id)}">${focusCard(c)}</div>`;
    }
    const t=data.tasks.find(x=>x.id===card.id);
    if(t){
      if(inBot||card.kind==='bot_task'){
        return renderBotInlineTaskCard(t);
      }
      const tone=t.status==='done'?'ok':t.status==='blocked'?'warn':'run';
      const doneLbl=typeof getTaskStatusLabel==='function'?getTaskStatusLabel(t,'done'):agentUiText('已交付');
      return `<article class="card inline-settled"><div class="row">${org(t.line)}${pill(t.status==='done'?doneLbl:'✓ 已确认并派工',tone)}</div><div class="row"><h3>${esc(_agDisplayTaskTitle(t))}</h3><div class="actions">${button(t.status==='done'?agentUiText('查看详情'):agentUiText('查看进度'),'session','task:'+t.id,'btn-ghost')}${button('右栏查看','canvas',t.id,'desktop-only textlink')}</div></div></article>`;
    }
    return `<div class="inline-retired">${pill('该候选已忽略或已更新','muted')}</div>`;
  }
  if(card.kind==='exception'||card.kind==='task'||card.kind==='deliverable'){
    const t=data.tasks.find(x=>x.id===card.id);
    if(!t)return '';
    if(inBot)return renderBotInlineTaskCard(t);
    if(t.status==='done'||card.kind==='deliverable'){
      const doneLbl=typeof getTaskStatusLabel==='function'?getTaskStatusLabel(t,'done'):agentUiText('已交付');
      const isInfo=typeof isInfoSummaryTask==='function'&&isInfoSummaryTask(t);
      const sum=isInfo&&typeof extractTaskSummaryFallback==='function'?extractTaskSummaryFallback(t):null;
      const descText=(isInfo&&sum&&sum.headline)?sum.headline:'已归档至当前组织线工作台，附带完整过程记录与 SHA-256 凭证。';
      return `<article class="focus-stage inline-deliverable"><div class="row">${org(t.line)}${pill(doneLbl,'ok')}</div><h3>${esc(_agDisplayTaskTitle(t))}</h3><p class="hint">${esc(descText)}</p><div class="actions">${button('右栏预览','canvas',t.id,'desktop-only')}${button(agentUiText('查看详情'),'session','task:'+t.id,'primary')}</div></article>`;
    }
    const exc=t.status==='blocked';
    const steps=typeof taskPhases==='function'?taskPhases(t):(data.flows[t.flow]||[]);
    const curLbl=typeof getTaskStatusLabel==='function'?getTaskStatusLabel(t):(statuses[t.status]||t.status);
    return `<article class="focus-stage inline-task"><div class="row">${org(t.line)}${pill(curLbl,exc?'warn':'run')}</div><h3>${esc(_agDisplayTaskTitle(t))}</h3>
      <div class="pipeline-4">${steps.map((s,i)=>`<div class="pipe-box ${i<t.stage?'done':i===t.stage?(exc?'halt':'current-stage'):''}"><small>阶段 ${i+1}</small><strong>${esc(s)}</strong></div>`).join('')}</div>
      ${t.reason?`<p class="${exc?'warn-note':'hint'}">${esc(t.reason)}</p>`:''}
      <div class="actions">${button('右栏详情','canvas',t.id,'desktop-only')}${button(exc?'查看并处理例外 →':'查看执行与控制','task',t.id,exc?'btn-warn':'')}</div></article>`;
  }
  if(card.kind==='engine_status'){
    return `<article class="card inline-engine"><div class="row"><h3>对话引擎状态</h3>${pill(agentBadgeLabel(),'run')}</div>${agentCorePanel()}<div class="actions">${button('前往接入与设置','page','settings','btn-sm')}</div></article>`;
  }
  return '';
}

function renderMessage(msg, idx, latestCardIdx, allMsgs = null){
  if(msg.role==='user'){
    const userAtts=Array.isArray(msg.attachments)?msg.attachments:[];
    const attHtml=userAtts.length?renderCfAttachments(userAtts):'';
    const parsed=typeof parseUiAnnotationsFromText==='function'?parseUiAnnotationsFromText(msg.content||''):{cleanText:msg.content||'',payload:null};
    const annHtml=parsed.payload&&typeof renderUiAnnotationsCardHtml==='function'?renderUiAnnotationsCardHtml(parsed.payload):'';
    const ctxParsed=typeof parseComposerCtxFromText==='function'?parseComposerCtxFromText(parsed.cleanText):{cleanText:parsed.cleanText,folders:[],browsers:[],taskRefs:[]};
    const ctxHtml=typeof renderCfContextCardsHtml==='function'?renderCfContextCardsHtml(ctxParsed.folders,ctxParsed.browsers,ctxParsed.taskRefs):'';
    const visibleText=(typeof isAutoAttachmentPlaceholder==='function'&&isAutoAttachmentPlaceholder(ctxParsed.cleanText,userAtts))?'':ctxParsed.cleanText;
    const bubbleBody=visibleText
      ?(typeof formatUserTextWithTaskRefs==='function'?formatUserTextWithTaskRefs(visibleText,ctxParsed.taskRefs):formatKbMentionsHtml(visibleText,{mode:'pill'}))
      :'';
    const bubbleHtml=bubbleBody?`<div class="msg-bubble-user">${bubbleBody}</div>`:'';
    return `<div class="msg-row msg-user" data-turn-anchor="chat-u-${idx}" data-msg-id="${esc(msg.id||'')}">${attHtml}${ctxHtml}${annHtml}${bubbleHtml}</div>`;
  }
  const tools=Array.isArray(msg.tools)?msg.tools:[];
  const rawCards=Array.isArray(msg.cards)?msg.cards:[];
  const shouldRenderCard=key=>!latestCardIdx||latestCardIdx.get(key)===idx;
  const prevMsg=(Array.isArray(allMsgs)&&idx>0)?allMsgs[idx-1]:null;
  const workedSec=(prevMsg?.role==='user'&&prevMsg.created&&msg.created&&Number(msg.created)>=Number(prevMsg.created))
    ?Math.max(1,Number(msg.created)-Number(prevMsg.created))
    :0;
  let bodyFlowHtml='';
  if(typeof partitionTurnBlocks==='function'&&Array.isArray(msg.blocks)&&msg.blocks.length){
    const part=partitionTurnBlocks(msg.blocks,msg.content||'',{
      keyPrefix:`chat-m-${msg.id||idx}`,
      separateFinalText:false,
      renderRichText:false,
      dedupeCardKey:true,
      shouldRenderCard,
      workedSec,
    });
    bodyFlowHtml=`${part.leadHtml}${part.tailCardsHtml}`;
  }else{
    const traceHtml=tools.length
      ?(typeof renderA2uiToolGroupRow==='function'
        ?renderA2uiToolGroupRow({type:'tool_group',tools},`chat-m-${msg.id||idx}`,0)
        :`<details class="tool-trace"><summary>已调用 ${tools.length} 项工作台工具</summary><div class="trace-list">${tools.map(t=>`<div class="trace-row"><span class="trace-sum">${esc(t.summary||t.name||agentUiText('完成'))}</span></div>`).join('')}</div></details>`)
      :'';
    const cards=rawCards.map(c=>{
      const key=c.kind+':'+(c.id||'');
      if(!shouldRenderCard(key))return '';
      return renderInlineCard(c);
    }).filter(Boolean).join('');
    bodyFlowHtml=`${traceHtml}<div class="msg-body">${markdown(msg.content,{suppressDiff:true})}</div>${cards?`<div class="inline-cards a2ui-cards-stack">${cards}</div>`:''}`;
  }
  const showModel=msg.model&&!['local-deterministic','briefing'].includes(msg.runtime);
  const rawCopyText=String(msg.content||'').trim();
  const metaParts=[
    rawCopyText?`<button type="button" class="a2ui-meta-copy" data-a2ui-copy="${esc(rawCopyText)}" title="复制回复" aria-label="复制回复">${ICONS.copy}</button>`:'',
    showModel?`<span class="a2ui-meta-model">${esc(msg.model)}</span>`:'',
    msg.created?`<span class="a2ui-meta-time">${time(msg.created)}</span>`:'',
  ].filter(Boolean).join('');
  return `<article class="msg-row msg-assistant a2ui-turn-flow" data-msg-id="${esc(msg.id||'')}">
    ${bodyFlowHtml}
    ${metaParts?`<div class="a2ui-msg-meta">${metaParts}</div>`:''}
  </article>`;
}

function renderContextualCanvas(){
  if(!canvasTask)return '';
  const t=canvasTask;
  const delivery=t.delivery;
  const exc=t.status==='blocked';
  const steps=typeof taskPhases==='function'?taskPhases(t):(data.flows[t.flow]||[]);
  return `<aside class="agent-canvas" aria-label="右侧预览画布">
    <div class="canvas-head">
      <div><div class="marks">${org(t.line)} ${pill(typeof getTaskStatusLabel==='function'?getTaskStatusLabel(t):(statuses[t.status]||t.status),delivery?'ok':exc?'warn':'run')}</div><h3>${esc(_agDisplayTaskTitle(t))}</h3></div>
      <button type="button" class="btn-ghost btn-sm" data-cmd="closecanvas" aria-label="收起画布">×</button>
    </div>
    <div class="canvas-body">
      <div class="pipeline-4">${steps.map((s,i)=>`<div class="pipe-box ${i<t.stage?'done':i===t.stage?(exc?'halt':'current-stage'):''}"><small>阶段 ${i+1}</small><strong>${esc(s)}</strong></div>`).join('')}</div>
      ${t.reason?`<div class="${exc?'warn-box':'block-lite'}"><strong>当前说明</strong><p class="hint">${esc(t.reason)}</p></div>`:''}
      ${delivery?`<div class="receipt">✓ 已交付至 ${esc(t.release?.destination||'本工作台')} · ${time(delivery.created)}</div><div class="canvas-reading reading">${t.flow==='archive'?'<pre>'+esc(delivery.body)+'</pre>':markdown(delivery.body)}</div><details><summary>SHA-256 内容校验</summary><code class="hash">${esc(delivery.hash)}</code></details>`
      :`<div class="canvas-controls">${taskControls(t)}</div>${auditDetails(t)}`}
    </div>
    <div class="canvas-foot">
      ${button(delivery?'全屏阅读与反馈':'打开完整详情','task',t.id,'primary')}
      ${button(agentUiText('收起'),'closecanvas','','btn-ghost')}
    </div>
  </aside>`;
}

function liveWelcomeCards(g, msgs){
  const alreadyShown=new Set();
  for(const m of msgs)for(const c of (m.cards||[]))if(c.id)alreadyShown.add(c.id);
  const autoCards=[];
  for(const t of g.blocked){
    if(!alreadyShown.has(t.id)){autoCards.push({kind:'exception',id:t.id});break;}
  }
  for(const c of g.candidates){
    if(!alreadyShown.has(c.id)){autoCards.push({kind:'candidate',id:c.id});break;}
  }
  return autoCards.map(renderInlineCard).filter(Boolean).join('');
}

function renderSessionSchedulesStrip(kind, id){
  if(!kind||!id)return '';
  const items=(data?.schedules||[]).filter(s=>s.session_kind===kind&&s.session_id===id);
  if(!items.length)return '';
  return `<div class="sched-inline-list" aria-label="关联定时任务">${items.map(s=>{
    const sub=s.status==='paused'
      ?`${s.summary||''} · 已暂停`
      :(s.status==='completed'
        ?`${s.summary||''} · 已完成`
        :`${s.summary||''}${s.next_run_at?` · ${typeof formatScheduleNext==='function'?formatScheduleNext(s):''}`:''}`);
    return `<article class="sched-inline-card ${s.status==='paused'?'is-paused':''}">
      <span class="sched-inline-ico" aria-hidden="true">${ICONS.clock}</span>
      <div class="sched-inline-meta">
        <strong class="truncate">${esc(s.title)}</strong>
        <small class="truncate">${esc(sub)}</small>
      </div>
      <button type="button" class="sched-inline-open" data-cmd="schededit" data-key="${esc(s.id)}">${agentUiText('打开')}</button>
    </article>`;
  }).join('')}</div>`;
}

function agentHeroMarkSvg(){
  if(typeof ICONS!=='undefined'&&ICONS.logo)return ICONS.logo;
  return `<svg width="16" height="16" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path fill-rule="evenodd" d="M3.8 6.2H7.9C8.6 6.2 9.2 6.6 9.5 7.2L12.4 13.7L15.4 9.2V4.5C15.4 3.4 16.5 2.8 17.4 3.4L21.3 6.1C21.9 6.5 22.1 7.3 21.8 8.0L16.0 19.8C15.6 20.5 14.9 21.0 14.1 21.0H9.7C8.9 21.0 8.2 20.5 7.8 19.8L2.3 8.4C1.8 7.3 2.6 6.2 3.8 6.2ZM21.5 7.2L15.7 9.6L9.7 20.5L16.2 10.6Z"/></svg>`;
}

function renderStandardAgentComposerHtml(opts = {}){
  const sendingHere=typeof composerSendingSnapshot==="function"?composerSendingSnapshot():isChatSending;
  const isBot=Boolean(opts.isBot);
  const g=opts.groupsObj||groups();
  const ac=data.agent_core||{};
  const thread=opts.thread||{title:(isBot?'Veeco Bot':(typeof tr==='function'?tr('sidebar.newSessionShort',{},'新会话'):agentUiText('新会话'))),line:isBot?'':line,model:ac.default_model||'deepseek-chat',execAgent:'auto',execMode:'turbo',execEnv:'local',messages:[]};
  const isDraftNew=!isBot&&Boolean(thread.isDraft||!thread.id);
  const draftAgent=thread.execAgent||'auto';
  const draftMode=thread.execMode||'turbo';
  const draftEnv=thread.execEnv||'local';
  const curLine=(opts.targetLine!==undefined&&opts.targetLine!==null)
    ?String(opts.targetLine)
    :((thread.line!==undefined&&thread.line!==null)?String(thread.line):String(line||''));
  const activeLineObj=curLine?(data.lines||[]).find(l=>l.id===curLine):null;
  const avail=typeof engineAvailability==='function'?engineAvailability():{};
  const layout=typeof activeOfficeLayout==='function'?activeOfficeLayout():{profiles:{}};
  const rMeta=typeof routingAutoSummary==='function'?routingAutoSummary():{effective:false,summary:'',shortBadge:''};
  const cu=typeof computerUseCaps==='function'?computerUseCaps():{enabled:false};
  const modelEntries=typeof enabledModelAgentEntries==='function'?enabledModelAgentEntries():[];
  const localHostLabel=typeof tr==='function'?tr('agent.localHost',{},'本机电脑'):'本机电脑';
  const noProjectLabel=isBot?'全局上下文（自动识别项目）':(typeof tr==='function'?tr('agent.noProject',{},'不关联项目'):'不关联项目');
  const newProjectLabel=typeof tr==='function'?tr('agent.newProject',{},'新建或导入项目'):'新建或导入项目';
  const inputPh=opts.inputPlaceholder||(typeof tr==='function'?tr('agent.inputPlaceholder',{},'直接描述你想交办的任务、粘贴反馈，或选择 Agent 开始执行…'):'直接描述你想交办的任务、粘贴反馈，或选择 Agent 开始执行…');

  const envPickerOpts=[
    {value:'local',label:localHostLabel,shortLabel:localHostLabel,desc:'在这台电脑上直接运行本机 Agent 与工具',icon:'laptop',selected:draftEnv==='local'},
    {value:'computer_use',label:'桌面与专属浏览器',shortLabel:'桌面与浏览器',desc:cu.enabled?'授权通过 Cua 与隔离 Chrome 窗口执行':'未启用电脑操控，请在设置检查驱动',icon:'globe',badge:cu.enabled?agentUiText('就绪'):'未就绪',disabled:!cu.enabled,selected:draftEnv==='computer_use'},
    {value:'__browser_pool__',label:'专属浏览器实况…',shortLabel:'专属浏览器',desc:'查看或接管隔离浏览器窗口',icon:'external',sepBefore:true,selected:false},
  ];
  const linePickerOpts=[
    ...(data.lines||[]).map(l=>({
      value:l.id,
      label:l.name,
      shortLabel:l.name,
      badge:l.context?.root_path&&l.context.path_exists===false?'不可达':'',
      icon:'folder',
      selected:curLine===l.id,
    })),
    {value:'__new_project__',label:newProjectLabel,shortLabel:newProjectLabel,icon:'plus',sepBefore:true,selected:false},
    {value:'',label:noProjectLabel,shortLabel:noProjectLabel,icon:'minus',selected:!curLine},
  ];
  const branchLabel='当前目录';
  const curGitMode=activeLineObj?.context?.git_mode||'direct';
  const gitPickerOpts=activeLineObj?.context?.root_path?[
    {value:'direct',label:branchLabel,shortLabel:branchLabel,desc:'直接在当前目录执行（默认）',icon:'branch',selected:curGitMode==='direct'},
    {value:'serial',label:'串行保护模式',shortLabel:`${branchLabel} · 串行`,desc:'同项目写操作排队执行，避免多任务冲突',icon:'lock',sepBefore:true,selected:curGitMode==='serial'},
    {value:'readonly',label:'仅只读访问',shortLabel:`${branchLabel} · 只读`,desc:'仅阅读代码与文档，禁止修改仓库',icon:'eye',selected:curGitMode==='readonly'},
    {value:'__line_cfg__',label:'项目设置与目录…',shortLabel:branchLabel,icon:'sliders',sepBefore:true,selected:false},
  ]:[];
  const execAgentOpts=[
    {value:'auto',label:rMeta.effective?`自动调度 · ${rMeta.summary}`:'自动调度 (Auto)',shortLabel:rMeta.effective?`自动 · ${rMeta.shortBadge}`:agentUiText('自动调度'),badge:rMeta.effective?'角色分工':agentUiText('推荐'),badgeTone:'accent',icon:'spark',selected:draftAgent==='auto'},
    {value:'antigravity',label:`${layout.profiles?.antigravity?.alias||'Antigravity'}${avail.antigravity?'':' (未配置)'}`,shortLabel:layout.profiles?.antigravity?.alias||'Antigravity',badge:avail.antigravity?'':agentUiText('未配置'),dot:avail.antigravity?'ok':'off',selected:draftAgent==='antigravity',disabled:!avail.antigravity},
    {value:'codex',label:`${layout.profiles?.codex?.alias||'Codex'}${avail.codex?'':' (未配置)'}`,shortLabel:layout.profiles?.codex?.alias||'Codex',badge:avail.codex?'':agentUiText('未配置'),dot:avail.codex?'ok':'off',selected:draftAgent==='codex',disabled:!avail.codex},
    {value:'claude',label:`${layout.profiles?.claude?.alias||'Claude Code'}${avail.claude?'':' (未配置)'}`,shortLabel:layout.profiles?.claude?.alias||'Claude Code',badge:avail.claude?'':agentUiText('未配置'),dot:avail.claude?'ok':'off',selected:draftAgent==='claude',disabled:!avail.claude},
    {value:'local',label:`${layout.profiles?.local?.alias||'Local 本机'} (归档)`,shortLabel:layout.profiles?.local?.alias||'Local 本机',badge:'',dot:'muted',selected:draftAgent==='local'},
    ...(avail.grokbot?[{value:'grokbot',label:layout.profiles?.grokbot?.alias||'Grok Bot',shortLabel:layout.profiles?.grokbot?.alias||'Grok Bot',badge:'',dot:'ok',selected:draftAgent==='grokbot'}]:[]),
    ...(avail.deepseek?[{value:'deepseek',label:layout.profiles?.deepseek?.alias||'DeepSeek',shortLabel:layout.profiles?.deepseek?.alias||'DeepSeek',badge:'',dot:'ok',selected:draftAgent==='deepseek'}]:[]),
    ...modelEntries.map(p=>({
      value:p.agent_id,
      label:`${p.label} · ${p.model}`,
      shortLabel:p.label,
      badge:'',
      dot:'ok',
      selected:draftAgent===p.agent_id,
    })),
  ];

  const hasCtxStats=g.candidates.length>0||g.blocked.length>0;
  const botExecKey=opts.botExecKey||'';
  const resolvedExec=botExecKey
    ?resolveBotComposerExec(botExecKey)
    :(typeof resolveThreadExecState==='function')
    ?resolveThreadExecState(thread,ac,isDraftNew)
    :{
      agent:isDraftNew?(thread.execAgent||'auto'):(thread.execAgent||thread.exec_agent||(ac.active_provider?('model:'+ac.active_provider):'chat')),
      params:isDraftNew?normalizeClientModelParams(thread.execParams):normalizeClientModelParams(thread.execParams||thread.exec_params),
    };
  const curExecAgent=resolvedExec.agent;
  const curExecParams=resolvedExec.params;
  const projDef=(curLine&&typeof getProjectDefaultExec==='function')?getProjectDefaultExec(curLine):null;
  const isTempOverride=Boolean(projDef&&typeof isSameExecConfig==='function'&&!isSameExecConfig(curExecAgent,curExecParams,projDef.agent,projDef.params));
  const execPickerTitle=botExecKey
    ?(resolvedExec.turn?agentUiText('模型 · 当前对话'):(resolvedExec.quickRule?agentUiText('模型 · Bot 执行默认'):(resolvedExec.saved?agentUiText('模型 · Bot 默认'):agentUiText('模型 · 跟随工作台'))))
    :projDef
    ?(isTempOverride
      ?`本次临时切换（${projDef.lineName} 默认：${typeof formatExecCascadeTrigger==='function'?formatExecCascadeTrigger(projDef.agent,projDef.params,{compact:true}).label:projDef.agent}）`
      :`项目默认 · ${projDef.lineName}`)
    :agentUiText('调度模式与执行引擎');
  const willDispatchTask=curExecAgent!=='chat'&&(isDraftNew||!curExecAgent.startsWith('model:'));
  const isDirectModel=curExecAgent.startsWith('model:');
  const isModelCoreOn=isDirectModel&&typeof resolveModelAgentCoreEnabled==='function'&&resolveModelAgentCoreEnabled(curExecAgent,curExecParams);
  const showApprovalAndEnv=willDispatchTask&&(!isDirectModel||isModelCoreOn);
  const execSelectorHtml=(typeof renderExecCascadePicker==='function')
    ?renderExecCascadePicker({
      id:'agentExecAgent',name:'agent',scope:botExecKey?'bot':'agent',
      title:execPickerTitle,
      lineId:curLine,
      isTempOverride:botExecKey?Boolean(resolvedExec.turn):isTempOverride,
      agentId:curExecAgent,modelParams:curExecParams,
      threadId:botExecKey||(isDraftNew?'':(thread.id||'')),
      disabled:sendingHere,
      includeChat:false,includeLocal:!botExecKey&&isDraftNew,useLogos:true,
      extraClass:'select-pill-inline select-pill-ghost select-pill-exec',
      btnClass:'composer-picker-btn composer-ghost-picker',
    })
    :richPicker({id:'agentExecAgent',name:'agent',title:'执行 Agent',ariaLabel:'选择执行 Agent',layout:'compact',extraClass:'select-pill-inline select-pill-ghost',btnClass:'composer-picker-btn composer-ghost-picker',disabled:sendingHere,options:execAgentOpts});
  const agentBranchInlineHtml=typeof renderChatBranchTrigger==='function'
    ?renderChatBranchTrigger({lineId:curLine,inline:true})
    :'';
  const draftScopeKey=opts.draftScope||(typeof resolveActiveAgentDraftScope==='function'
    ?resolveActiveAgentDraftScope({isBot,thread,isDraft:isDraftNew,line:curLine,matterId:opts.matterId||'',mode:opts.composerMode||'',botId:opts.botId||''})
    :(isBot?(opts.composerMode==='rules'?'bot:rules':('bot:'+(opts.matterId?('matter:'+opts.matterId):'global'))):(isDraftNew?('draft:'+(thread.line||'__global__')):('thread:'+(thread.id||'')))));
  const savedScopedDraft=(!isDraftNew&&typeof loadAgentScopeDraft==='function')?loadAgentScopeDraft(draftScopeKey):'';
  const draftVal=isDraftNew
    ?String(thread.draftText||'')
    :(typeof loadAgentScopeDraft==='function'
      ?savedScopedDraft
      :(isBot&&draftScopeKey==='bot:global'?String(botState?.draftInput||''):''));
  const agentAttBucket=typeof getComposerAttBucket==='function'?getComposerAttBucket('agent',draftScopeKey):{items:[],uploading:false};
  const focusedChipHtml=opts.focusedChipHtml||'';

  if(opts.variant==='pill'){
    const goalAttrs=opts.goalStart?' data-goal-start="1"':opts.goalId?` data-goal-id="${esc(opts.goalId)}"`:'';
    const aboveChipHtml=opts.aboveFocusChipHtml||focusedChipHtml||'';
    const inlineChipHtml=opts.inlineFocusChipHtml||'';
    const attStripHtml=typeof renderComposerAttStrip==='function'?renderComposerAttStrip('agent',{scopeKey:draftScopeKey,showVisionHint:false}):'';
    const hasExecOverride=Boolean(botExecKey?(resolvedExec.turn||resolvedExec.saved):isTempOverride);
    const showBotApprovalPicker=Boolean(isBot&&data?.access_scope!=='lines'&&(typeof botModeOptions==='function'||typeof officeModeOptions==='function'));
    const botApprovalMode=showBotApprovalPicker?(typeof getBotApprovalMode==='function'?getBotApprovalMode():'turbo'):'turbo';
    return `<div class="composer-shell is-pill-variant">
      ${aboveChipHtml?`<div class="bot-pill-above-row">${aboveChipHtml}</div>`:''}
      <form id="agentForm" class="session-composer-box bot-pill-box" data-bot-composer="${isBot?'1':'0'}" data-bot-exec-key="${esc(botExecKey)}"${goalAttrs}${goalAttrs?` data-goal-line="${esc(curLine)}"`:''}>
        ${attStripHtml}
        <div class="bot-pill-row">
          <input id="agentImageFile" type="file" accept="${esc(goalAttrs?'image/png,image/jpeg,image/webp,image/gif':typeof CHAT_FILE_ACCEPT==='string'?CHAT_FILE_ACCEPT:'image/*')}" multiple hidden>
          <div class="kb-mention-wrap bot-pill-input-wrap">
            <div class="kb-mention-backdrop" aria-hidden="true">${formatKbMentionsHtml(draftVal,{mode:'backdrop',lineId:curLine})}</div>
            <textarea id="agentInput" name="message" rows="2" data-slash-input="1" data-kb-mention="1" data-draft-scope="${esc(draftScopeKey)}" placeholder="${esc(inputPh)}" aria-label="${agentUiText('给 Veeco Bot 发消息')}">${esc(draftVal)}</textarea>
          </div>
          <div class="session-composer-bar bot-pill-actions">
            <div class="composer-meta">
              <button type="button" class="composer-plus-btn bot-pill-plus-btn${hasExecOverride?' has-exec-override':''}" data-cmd="agentplus" data-tip="${agentUiText('添加附件或引用')}" data-tip-pos="top" aria-label="${agentUiText('添加上下文或切换执行引擎')}" aria-haspopup="menu" aria-expanded="false">${ICONS.plus}${hasExecOverride?'<i class="bot-plus-override-pip" aria-hidden="true"></i>':''}</button>
              ${inlineChipHtml}
              ${botExecKey?execSelectorHtml:''}
            </div>
            <div class="composer-actions">
              ${showBotApprovalPicker?richPicker({id:'botApprovalMode',name:'approval_mode',title:agentUiText('审批模式'),ariaLabel:agentUiText('审批模式'),layout:'detailed',align:'right',extraClass:`select-pill-inline select-pill-ghost select-pill-mode mode-${esc(botApprovalMode)}`,btnClass:`composer-picker-btn composer-ghost-picker mode-${esc(botApprovalMode)}`,disabled:sendingHere,options:(typeof botModeOptions==='function'?botModeOptions(cu.enabled,true,botApprovalMode):officeModeOptions(cu.enabled,true,botApprovalMode))}):''}
              ${(!goalAttrs&&sendingHere&&(!isBot||typeof isBotThinkingForCurrentView!=='function'||isBotThinkingForCurrentView({matterId:opts.matterId||''})))
                ?`<button type="button" id="agentStop" class="composer-stop-btn bot-pill-send-btn" data-cmd="stopchat" data-tip="停止回复" data-tip-pos="top" aria-label="停止回复">${ICONS.stop}</button>`
                :`<button type="submit" id="agentSend" class="composer-send-btn bot-pill-send-btn" ${agentAttBucket.uploading||opts.sending?'disabled':''} aria-label="${agentUiText('发送消息')}" data-tip="${agentUiText('发送')} (Enter)" data-tip-pos="top">${opts.goalStart?ICONS.arrowRight:ICONS.send}</button>`}
            </div>
          </div>
        </div>
      </form>
    </div>`;
  }

  return `<div class="composer-shell">
    <div class="composer-context-bar">
      <div class="composer-ctx-left">
        ${focusedChipHtml}
        ${(showApprovalAndEnv&&curExecAgent!=='local')
          ?richPicker({id:'agentEnv',name:'env',title:agentUiText('运行环境'),ariaLabel:agentUiText('切换运行环境'),layout:'detailed',extraClass:'select-pill-ctx',btnClass:'composer-ctx-picker',disabled:sendingHere,options:envPickerOpts})
          :`<span class="composer-ctx-item is-host">${ICONS.laptop}<span>${esc(localHostLabel)}</span></span>`}
        ${richPicker({
          id:'agentLine',name:'line',title:agentUiText('关联项目'),ariaLabel:agentUiText('切换项目上下文'),layout:'compact',
          extraClass:'select-pill-ctx',btnClass:'composer-ctx-picker',disabled:sendingHere,
          options:linePickerOpts
        })}
        ${gitPickerOpts.length
          ?richPicker({id:'agentGitMode',name:'git_mode',title:activeLineObj.name,ariaLabel:'切换项目分支与隔离模式',layout:'detailed',extraClass:'select-pill-ctx',btnClass:'composer-ctx-picker',disabled:sendingHere,options:gitPickerOpts})
          :''}
        ${agentBranchInlineHtml}
        ${renderBoundKbChips({lineId:curLine,threadId:isDraftNew?'':(thread.id||''),inline:true})}
      </div>
      ${!isBot&&hasCtxStats?`<div class="composer-ctx-right desktop-only">
        ${g.candidates.length?`<button type="button" class="composer-ctx-stat" data-cmd="summon" data-key="candidates"><i></i><span>${agentUiText('待确认')} ${g.candidates.length}</span></button>`:''}
        ${g.blocked.length?`<button type="button" class="composer-ctx-stat is-warn" data-cmd="summon" data-key="blocked"><i></i><span>例外 ${g.blocked.length}</span></button>`:''}
      </div>`:''}
      ${isBot&&opts.composerRightHtml?`<div class="composer-ctx-right desktop-only">${opts.composerRightHtml}</div>`:''}
    </div>
    <form id="agentForm" class="composer-box" data-bot-composer="${isBot?'1':'0'}">
      ${typeof renderComposerAttStrip==='function'?renderComposerAttStrip('agent',{scopeKey:draftScopeKey,showVisionHint:willDispatchTask&&curExecAgent==='auto'&&avail.antigravity}):''}
      <div class="kb-mention-wrap">
        <div class="kb-mention-backdrop" aria-hidden="true">${formatKbMentionsHtml(draftVal,{mode:'backdrop',lineId:curLine})}</div>
        <textarea id="agentInput" name="message" rows="${opts.rows||2}" data-slash-input="1" data-kb-mention="1" data-draft-scope="${esc(draftScopeKey)}" placeholder="${esc(inputPh)}" aria-label="${isBot?agentUiText('给 Veeco Bot 发消息'):agentUiText('向 Veeco 对话交办')}">${esc(draftVal)}</textarea>
      </div>
      <div class="composer-bar">
        <div class="composer-meta">
          <input id="agentImageFile" type="file" accept="${esc(typeof CHAT_FILE_ACCEPT==='string'?CHAT_FILE_ACCEPT:'image/*')}" multiple hidden>
          <button type="button" class="composer-plus-btn" data-cmd="agentplus" data-tip="${agentUiText('添加上下文与更多操作')}" data-tip-pos="top" aria-label="${agentUiText('添加上下文')}" aria-haspopup="menu" aria-expanded="false">${ICONS.plus}</button>
          ${execSelectorHtml}
        </div>
        <div class="composer-actions">
          ${isDirectModel
            ?richPicker({id:'agentModelRuntime',name:'model_runtime',title:'模型运行模式',ariaLabel:'模型运行模式',layout:'detailed',align:'right',extraClass:`select-pill-inline select-pill-ghost select-pill-mode${isModelCoreOn?' mode-turbo':''}`,btnClass:`composer-picker-btn composer-ghost-picker${isModelCoreOn?' mode-turbo':''}`,disabled:sendingHere,options:modelRuntimeModeOptions(isModelCoreOn)})
            :''}
          ${showApprovalAndEnv
            ?richPicker({id:'agentExecMode',name:'exec_mode',title:agentUiText('审批模式'),ariaLabel:agentUiText('审批模式'),layout:'detailed',align:'right',extraClass:`select-pill-inline select-pill-ghost select-pill-mode mode-${esc(draftMode)}`,btnClass:`composer-picker-btn composer-ghost-picker mode-${esc(draftMode)}`,disabled:sendingHere,options:officeModeOptions(cu.enabled,true,draftMode)})
            :''}
          ${sendingHere
            ?`<button type="button" id="agentStop" class="composer-stop-btn" data-cmd="stopchat" data-tip="停止回复" data-tip-pos="top" aria-label="停止回复">${ICONS.stop}</button>`
            :`<button type="submit" id="agentSend" class="composer-send-btn" ${agentAttBucket.uploading?'disabled':''} aria-label="${willDispatchTask?agentUiText('派发执行任务'):'发送对话'}" data-tip="${willDispatchTask?agentUiText('派发任务 (Enter)'):'发送对话 (Enter)'}" data-tip-pos="top">${ICONS.send}</button>`}
        </div>
      </div>
    </form>
  </div>`;
}

function agentView(opts = {}){
  const sendingHere=typeof composerSendingSnapshot==="function"?composerSendingSnapshot():isChatSending;
  const isBot=Boolean(opts.isBot);
  const g=groups();
  const ac=data.agent_core||{};
  const baseThread=opts.thread||activeThread;
  const thread=baseThread||{title:(isBot?'Veeco Bot':(typeof tr==='function'?tr('sidebar.newSessionShort',{},'新会话'):agentUiText('新会话'))),line:isBot?'':line,model:ac.default_model||'deepseek-chat',execAgent:'auto',execMode:'turbo',execEnv:'local',messages:[]};
  const msgs=thread.messages||[];
  const isDraftNew=!isBot&&Boolean(thread.isDraft||!thread.id);
  const isBlank=!sendingHere&&msgs.length===0;
  const curLine=(opts.targetLine!==undefined&&opts.targetLine!==null)
    ?String(opts.targetLine)
    :((thread.line!==undefined&&thread.line!==null)?String(thread.line):String(line||''));
  const liveExtra=(isBlank||isBot)?'':liveWelcomeCards(g,msgs);
  const scheds=scoped(data.schedules||[]).filter(s=>s.status==='active');
  const starterRows=Array.isArray(opts.starters)&&opts.starters.length
    ?opts.starters
    :[
      g.blocked.length
        ?{icon:ICONS.alert,label:`排查当前 ${g.blocked.length} 项例外停靠任务`,cmd:'prompt',key:'排查例外停靠任务'}
        :(g.candidates.length
          ?{icon:ICONS.inbox,label:`梳理当前 ${g.candidates.length} 项待确认事项与周报线索`,cmd:'prompt',key:'梳理待确认与周报线索'}
          :{icon:ICONS.spark,label:agentUiText('梳理当前工作台进展与最新交付'),cmd:'prompt',key:'梳理当前工作台进展与最新交付'}),
      scheds.length
        ?{icon:ICONS.calendarCheck,label:`查看定时任务：${scheds[0].title}`,cmd:'schedopen',key:scheds[0].id}
        :{icon:ICONS.calendarCheck,label:agentUiText('新建定时任务，按周期自动执行'),cmd:'schednew',key:''},
      {icon:ICONS.cpu,label:agentUiText('核对本机 Agent 引擎与工作台状态'),cmd:'prompt',key:'核对本机 Agent 引擎与工作台状态'},
    ];
  const heroTitle=opts.heroTitle||(typeof tr==='function'?tr('agent.heroTitle',{},'你好，接下来推进什么？'):'你好，接下来推进什么？');
  const heroSub=opts.heroSub||'';
  const heroMarkHtml=opts.heroMarkHtml||agentHeroMarkSvg();

  const latestCardIdx=new Map();
  msgs.forEach((m,i)=>{
    for(const c of (m.cards||[]))if(c?.kind)latestCardIdx.set(c.kind+':'+(c.id||''),i);
  });
  const skin=(typeof currentBubbleSkin==='function')?currentBubbleSkin():'auto';
  const agentTurnItems=isBlank?[]:msgs.reduce((acc,m,i)=>{
    if(m&&m.role==='user')acc.push({id:`chat-u-${i}`,text:String(m.content||''),at:Number(m.created||0),kind:''});
    return acc;
  },[]);
  const headerHtml=opts.headerHtml!==undefined
    ?opts.headerHtml
    :`<header class="topbar agent-topbar mobile-only">
    <div class="topbar-left">
      <button type="button" class="icon-btn mobile-only mc-drawer-btn" data-cmd="mopendrawer" title="菜单" aria-label="${agentUiText('打开菜单')}">${ICONS.mcMenu}</button>
      ${thread.archived_at?pill(agentUiText('已归档'),'muted'):''}
      <h1 class="topbar-title truncate">${esc(thread.title||'Agent 工作台')}</h1>
    </div>
    <div class="topbar-right">
      ${button('＋ 表单交办','new','','primary btn-sm')}
    </div>
  </header>`;
  const topDockHtml=opts.topDockHtml||'';
  const composerShellHtml=renderStandardAgentComposerHtml({
    isBot,
    groupsObj:g,
    thread,
    targetLine:curLine,
    inputPlaceholder:opts.inputPlaceholder,
    composerRightHtml:opts.composerRightHtml,
    focusedChipHtml:opts.focusedChipHtml,
  });
  return `${headerHtml}
    <div class="agent-workspace${isBot?' is-bot-workspace':''} skin-${esc(skin)} ${canvasTask?'canvas-open':''}">
      <section class="agent-stage ${isBlank?'is-blank':''}">
        ${topDockHtml}
        <div class="chat-scroll" id="chatScroll" data-chat-scroll="1" data-chat-scroll-key="agent:${esc(thread?.id||(isDraftNew?'draft':'active'))}" data-scroll-scope="agent:${esc(thread?.id||(isDraftNew?'draft':'active'))}">
          <div class="chat-stream">
            ${isBlank
              ?`<div class="agent-hero${isBot?' is-bot-hero':''}">
                  <div class="agent-hero-mark">${heroMarkHtml}</div>
                  <h2 class="agent-hero-title">${esc(heroTitle)}</h2>
                  ${heroSub?`<p class="agent-hero-sub">${esc(heroSub)}</p>`:''}
                </div>`
              :`${msgs.map((m,i)=>renderMessage(m,i,latestCardIdx,msgs)).join('')}
                ${(!isDraftNew&&!isBot&&thread.id)?renderSessionSchedulesStrip('thread',thread.id):''}
                ${liveExtra?`<section class="live-pinned"><div class="section-row-head"><h2>当前工作台待办卡</h2><small>实时状态 · 须本人按钮确认</small></div><div class="inline-cards">${liveExtra}</div></section>`:''}
                ${sendingHere?`<div class="msg-row msg-assistant msg-typing a2ui-turn-flow"><div class="a2ui-tool-row is-static is-running"><span class="a2ui-tool-sum">${typeof A2UI_LIVE_CODE_GLYPH==='string'?A2UI_LIVE_CODE_GLYPH:'<span class="sb-st sb-st-spin" aria-hidden="true"><i></i><i></i><i></i><i></i></span>'}<span class="a2ui-tool-text is-shimmer">${isBot?'Veeco Bot 正在结合全局上下文与策略组织回复…':'正在核对工作台上下文并组织回复…'}</span></span></div></div>`:''}`}
          </div>
        </div>
        ${typeof renderTurnDotRail==='function'?renderTurnDotRail(agentTurnItems,'chatScroll'):''}
        <footer class="composer-dock">
          <div class="composer-inner">
            ${isBlank?`<div class="agent-starters" aria-label="${agentUiText('快捷起点')}">${starterRows.map(s=>`<button type="button" class="agent-starter-row" data-cmd="${esc(s.cmd)}" data-key="${esc(s.key)}"><span class="agent-starter-ico">${s.icon}</span><span class="agent-starter-label truncate">${esc(s.label)}</span></button>`).join('')}</div>`:''}
            ${composerShellHtml}
          </div>
        </footer>
      </section>
      ${renderContextualCanvas()}
    </div>`;
}

function renderSessionTraceModalHtml(t,detail){
  const {steps}=typeof stageProgressParts==='function'?stageProgressParts(t||detail||{}):{steps:['草稿','核对']};
  const eng=t?.agent||'codex';
  const layout=(typeof officeState!=='undefined'&&officeState.layout)||data?.office_layout||{};
  const isQuick=typeof isQuickTaskDelivery==='function'?isQuickTaskDelivery(t,steps):(t?.flow==='quick');
  const reviewStep=(!isQuick&&steps.length>1)?(detail?.steps||[]).find(s=>s.stage===steps.length-1):null;
  const delivery=detail?.delivery||null;
  const auditHtml=(reviewStep||delivery?.hash)
    ?`<section class="session-trace-sec">
        <h3 class="session-trace-sec-title">依据与校验</h3>
        ${reviewStep?`<div class="cf-prose reading">${renderOfficeRichText('brief',reviewStep.output)}</div>`:''}
        ${t?.criteria?`<p class="hint">验收条件：${esc(t.criteria)}</p>`:''}
        ${delivery?.hash?`<div class="theater-hash"><code class="hash">SHA-256: ${esc(delivery.hash)}</code></div>`:''}
      </section>`
    :'';
  const procSteps=(detail?.steps||[]).map(s=>{
    const stepEng=s.agent||eng;
    const stepAlias=typeof agentDisplayLabel==='function'?agentDisplayLabel(stepEng):(layout.profiles?.[stepEng]?.alias||names[stepEng]||stepEng);
    const phaseName=steps[s.stage]||`阶段 ${s.stage+1}`;
    return `<div class="session-process-step">
      <div class="cf-trace-line">${esc(stepAlias)} · ${esc(phaseName)} · ${time(s.created)}</div>
      <div class="cf-prose reading">${renderOfficeRichText(t?.flow||'brief',s.output)}</div>
    </div>`;
  }).join('');
  const memoryItems=[];
  const seenMemIds=new Set();
  (detail?.events||[]).forEach(e=>{
    if(e.kind!=='memory')return;
    try{
      const parsed=JSON.parse(e.body||'{}');
      const arr=Array.isArray(parsed?.items)?parsed.items:[];
      arr.forEach(it=>{
        const mid=String(it?.id||'');
        if(mid&&seenMemIds.has(mid))return;
        if(mid)seenMemIds.add(mid);
        memoryItems.push(it);
      });
    }catch{}
  });
  const memKindLbl={tip:'避坑',feedback:'反馈',note:'历史'};
  const memTraceHtml=memoryItems.length
    ?`<div class="mem-trace-box">
        <div class="mem-trace-head"><span>自动参考了 ${memoryItems.length} 条历史经验</span></div>
        <div class="mem-trace-list">${memoryItems.map(it=>{
          const tipObj=it.kind==='tip'?(data?.tips||[]).find(x=>x.id===it.id):null;
          const canDisable=it.kind==='tip'&&(!tipObj||['trial','active'].includes(tipObj.state));
          return `<div class="mem-trace-row">`+
            `<span class="chip">${esc(memKindLbl[it.kind]||'经验')}</span>`+
            (it.shared?`<span class="chip">跨线通用</span>`:'')+
            `<span class="mem-trace-text">${esc(it.summary||'')}</span>`+
            (canDisable?`<button type="button" class="btn-sm subtle" data-cmd="disabletip" data-key="${esc(it.id)}">${agentUiText('停用')}</button>`:'')+
          `</div>`;
        }).join('')}</div>
      </div>`
    :'';
  const regularEvents=(detail?.events||[]).filter(e=>e.kind!=='memory');
  const procEvents=regularEvents.length
    ?`<div class="theater-trace-list">${regularEvents.map(e=>{
        const fe=typeof formatTraceEvent==='function'?formatTraceEvent(e):{label:e.kind,text:String(e.body||'').slice(0,180)};
        return `<div class="theater-trace-row"><span class="chip">${esc(fe.label)}</span><span>${esc(fe.text)}</span><small class="hint">${time(e.created)}</small></div>`;
      }).join('')}</div>`
    :'';
  const procHtml=(procSteps||procEvents||memTraceHtml)
    ?`<section class="session-trace-sec" id="sessionProcessDetails">
        <h3 class="session-trace-sec-title">执行与验收过程 (${(detail?.steps||[]).length} 阶段)</h3>
        ${memTraceHtml}
        ${procSteps}
        ${procEvents}
      </section>`
    :'';
  if(!auditHtml&&!procHtml){
    return `<p class="hint">暂无执行与验收过程记录。</p>`;
  }
  return `<div class="session-trace-modal">${auditHtml}${procHtml}</div>`;
}

function renderDeliveryHistory(task,detail){
  if(!detail)return '';
  const turns=(detail.turns||[]).filter(t=>t.role==='assistant'&&t.text);
  const status=task.status==='waiting'?
    (task.reason==='plan_confirm'?'需要你确认方案':task.reason==='agent_question'?'需要你回答问题':
      task.wake||String(task.reason||'').startsWith('peer_inquiry:')?'等待回复或定时恢复，无需操作':'等待中，请查看当前任务说明'):
    task.status==='blocked'?'需要处理：'+(task.reason||'请查看执行记录'):'';
  const stages=detail.steps||[];
  const actors=stages.map(s=>`${detail.phases?.[s.stage]||'阶段 '+(s.stage+1)} · ${s.agent}`).join(' / ');
  const acceptance=detail.acceptance||{};
  const results=(acceptance.items||[]).map(item=>{
    const check=[...(acceptance.checks||[])].reverse().find(c=>c.id===item.id);
    const verdict=({pass:'通过',fail:'失败'})[check?.status]||'未测';
    return `<li>v${item.version} · ${esc(item.phase)} · ${esc(item.condition)} · ${verdict}
      ${check?esc([check.executor,check.reviewer,check.evidence].join(' / ')):''}</li>`;
  }).join('');
  const reportCount=turns.length;
  // Preserve the last readable delivered evidence even while a later round is waiting.
  const latestReport=detail.delivery?.body||turns.at(-1)?.text||'';
  const excerpt=String(latestReport).trim().slice(0,1200);
  return `<section class="task-receipts">
    ${status?`<p role="status">${esc(status)}</p>`:''}
    ${status&&excerpt?`<div class="task-receipt-excerpt"><strong>上次交付摘要（非本轮验收）</strong><div class="task-receipt-excerpt-body">${esc(excerpt)}${latestReport.length>1200?'…':''}</div></div>`:''}
    ${actors?`<small>${esc(actors)}</small>`:''}
    ${reportCount||detail.artifacts?.length?`<button type="button" class="chip" data-cmd="reporthistory" data-key="${esc(task.id)}">完整交付与文件 · ${reportCount} 轮</button>`:''}
    ${detail.flow!=='archive'&&data?.access_scope!=='lines'?`<button type="button" class="chip" data-cmd="amendacceptance" data-key="${esc(task.id)}">增补验收 · v${acceptance.version||0}</button>`:''}
    ${results?`<details><summary>逐项验收与证据</summary><ol>${results}</ol></details>`:''}
  </section>`;
}

function renderTaskCoreConversation(live, detail, opts = {}){
  const followBusy=typeof followupFlights!=="undefined"?followupFlights.has(taskDraftKey(live.id)):sessionFollowupBusy;
  const t=typeof mergeTaskWithDetail==='function'?mergeTaskWithDetail(detail,live):(detail?{...detail,...live}:live);
  const embeddedInBot=Boolean(opts.embeddedInBot);
  const leadBannerHtml=String(opts.leadBannerHtml||'');
  const tailActionsHtml=String(opts.tailActionsHtml||'');
  const composerAboveHtml=String(opts.composerAboveHtml||'');
  const composerPlaceholder=String(opts.composerPlaceholder||'');
  const hideFootbar=Boolean(opts.hideFootbar);
  const avail=engineAvailability();
  const eng=resolveTaskEngine(t,avail);
  const engOk=avail[eng];
  const layout=activeOfficeLayout();
  const profAlias=typeof agentDisplayLabel==='function'?agentDisplayLabel(eng):(layout.profiles?.[eng]?.alias||names[eng]||eng);
  const {steps,total,doneCount,currentStep}=stageProgressParts(t);
  const exc=t.status==='blocked';
  const hasDelivery=t.status==='done'&&Boolean(detail?.delivery);
  const verdict=latestIssueText(t,detail);
  const canPause=!['done','paused','waiting','blocked'].includes(t.status)&&(!detail?.release||detail.release.state==='ready');
  const canResume=typeof isTaskResumable==='function'
    ?isTaskResumable(t)
    :(['paused','waiting','blocked'].includes(t.status)&&!(t.status==='waiting'&&(t.reason==='plan_confirm'||t.reason==='agent_question')));
  const verifyReceipt=detail?.release?.state==='checking'&&exc;
  const cu=computerUseCaps();
  const turns=Array.isArray(detail?.turns)?detail.turns:[];
  const userTurns=turns.filter(x=>x.role==='user');
  const roundCount=Math.max(userTurns.length,Number(t.turns_count||1),1);
  const latestUser=userTurns.length?userTurns[userTurns.length-1]:null;
  const sessionTurnItems=[];
  let priorThreadHtml='';
  if(userTurns.length>1&&latestUser){
    const priorMap=new Map();
    for(const item of turns){
      if(item.round<latestUser.round){
        if(!priorMap.has(item.round))priorMap.set(item.round,{});
        priorMap.get(item.round)[item.role]=item;
      }
    }
    const pairs=[...priorMap.entries()].sort((a,b)=>a[0]-b[0]).map(([rno,pair])=>{
      const u=pair.user,a=pair.assistant;
      const aEng=a?.agent||eng;
      const aAlias=typeof agentDisplayLabel==='function'?agentDisplayLabel(aEng):(layout.profiles?.[aEng]?.alias||names[aEng]||aEng||profAlias);
      const aIcon=typeof vendorIconHtml==='function'?vendorIconHtml(aEng,aAlias):'';
      const aid=u?`ses-r-${rno}`:'';
      if(u)sessionTurnItems.push({id:aid,text:String(u.text||''),at:Number(u.at||0),kind:''});
      const pDurSec=(u?.at&&a?.at&&Number(a.at)>=Number(u.at))?Math.max(1,Number(a.at)-Number(u.at)):0;
      const priorPart=(a&&typeof partitionTurnBlocks==='function')
        ?partitionTurnBlocks(a.blocks,a.text||'',{keyPrefix:`ses-p-${t.id}-${rno}`,flow:t.flow,separateFinalText:true,renderRichText:true,workedSec:pDurSec})
        :{leadHtml:'',finalText:a?.text||'',tailCardsHtml:''};
      const priorActionsHtml=`<div class="cf-prior-actions" aria-label="本轮操作">
            <button type="button" class="icon-btn" data-cmd="copyturn" data-key="${esc(t.id)}:${rno}" data-tip="复制本轮正文" data-tip-pos="top" aria-label="复制本轮正文">${ICONS.copy}</button>
            <button type="button" class="icon-btn" data-cmd="quoteturn" data-key="${esc(t.id)}:${rno}:assistant" data-tip="引用此轮继续追问" data-tip-pos="top" aria-label="引用此轮">${ICONS.quoteReply}</button>
            <button type="button" class="icon-btn" data-cmd="forkturn" data-key="${esc(t.id)}:${rno}" data-tip="从此节点开新分支（隔离后续轮次）" data-tip-pos="top" aria-label="从此节点分支">${ICONS.fork}</button>
          </div>`;
      return `<div class="turn-pair cf-round"${aid?` data-turn-anchor="${esc(aid)}"`:''} data-turn-round="${rno}">
        ${u?renderCfUserTurn(u.text||'',u.attachments||[],execModeChip(u.exec_mode)?`<div class="cf-meta-right">${execModeChip(u.exec_mode)}</div>`:'',u.quotes||[],u.referenced_task_ids||[]):''}
        ${a?`<div class="cf-agent is-prior a2ui-turn-flow" data-turn-round="${rno}">
          ${priorPart.leadHtml}
          <div class="cf-prose reading">${typeof renderDistilledProseBlock==='function'?renderDistilledProseBlock(priorPart.finalText,t.flow,{distill:a.distill,proseKey:`ses-p-${t.id}-${rno}`,taskId:t.id,allowQuickFollowup:false}):renderOfficeRichText(t.flow,priorPart.finalText)}</div>
          ${priorPart.tailCardsHtml}
          ${renderArtifactStrip(t,detail,{round:Number(rno),userTurns})}
          ${typeof renderTurnChangesCard==='function'?renderTurnChangesCard(t,detail,{round:Number(rno)}):''}
          <div class="cf-prior-footer">${priorActionsHtml}<div class="cf-trace-line is-inline-meta">${aIcon}<span>${esc(aAlias)}</span>${a.at?` · ${time(a.at)}`:''}</div></div>
        </div>`:''}
      </div>`;
    }).join('');
    if(pairs)priorThreadHtml=`<div class="turn-history-thread">${pairs}</div>`;
  }

  const curRoundNo=Number(latestUser?.round||roundCount||1);
  const curAnchorId=`ses-r-${curRoundNo}`;
  const forkOrigin=detail?.fork_origin&&detail.fork_origin.parent_task?detail.fork_origin:null;
  const forkOriginHtml=forkOrigin
    ?`<div class="cf-fork-origin">
        ${ICONS.fork}
        <span>分支自</span>
        <button type="button" class="cf-fork-origin-btn truncate" data-cmd="session" data-key="task:${esc(forkOrigin.parent_task)}" title="${esc('返回原会话：'+(forkOrigin.parent_title||'原任务'))}">${esc(forkOrigin.parent_title||'原会话')} · 第 ${Number(forkOrigin.round||1)} 轮 ↗</button>
      </div>`
    :'';
  const promptText=latestUser?.text||t.body||t.title||'';
  const cleanLatestText=typeof stripSystemContextFooter==='function'
    ?stripSystemContextFooter(promptText):String(promptText);
  sessionTurnItems.push({id:curAnchorId,text:cleanLatestText,at:Number(latestUser?.at||t.created||0),kind:''});
  const materialAttIds=new Set();
  for(const ev of (detail?.events||[])){
    if(ev.kind==='material'&&Array.isArray(ev.attachments)){
      for(const a of ev.attachments){if(a?.id)materialAttIds.add(a.id);}
    }
  }
  const latestAtts=Array.isArray(latestUser?.attachments)
    ?latestUser.attachments
    :(Array.isArray(t.attachments)?t.attachments.filter(a=>!materialAttIds.has(a?.id)):[]);
  const isBoilerplateCriteria=c=>{
    const s=String(c||'').trim();
    return !s||s==='完整回应交办内容，注明依据和待验证事项'||s==='附真实构建验证与改动说明'||s==='逐字保留原文并校验内容摘要';
  };
  const customCriteria=isBoilerplateCriteria(t.criteria)?'':String(t.criteria||'').trim();
  const destLabel=detail?.release?.destination||'本工作台';
  const hasExtDest=Boolean(destLabel&&destLabel!=='本工作台');
  const runMetaChips=[
    execModeChip(t.exec_mode),
    customCriteria?`<span class="chip">验收：${esc(customCriteria)}</span>`:'',
    hasExtDest?`<span class="chip">交付：${esc(destLabel)}</span>`:'',
  ].filter(Boolean).join('');
  const latestRefTaskIds=Array.isArray(latestUser?.referenced_task_ids)?latestUser.referenced_task_ids:[];
  let promptMeta=runMetaChips?`<div class="cf-meta-right">${runMetaChips}</div>`:'';
  if(hasDelivery&&(customCriteria||hasExtDest)){
    const label=customCriteria?(hasExtDest?'验收标准与交付目标':agentUiText('验收标准')):agentUiText('交付目标');
    promptMeta=`<details class="session-prompt-more cf-trace cf-trace-right"><summary>${label} ›</summary>
      <div class="cf-trace-body"><div class="theater-meta-chips">${runMetaChips}</div></div>
    </details>`;
  }
  const userPromptCard=`<div class="cf-round-cur" data-cf-latest="1" data-turn-anchor="${esc(curAnchorId)}" data-turn-round="${curRoundNo}">${renderCfUserTurn(
    promptText,latestAtts,promptMeta,latestUser?.quotes||[],latestRefTaskIds,{foldLongPrompt:true}
  )}</div>`;

  const engineWarn=!engOk&&!['done','running','publishing'].includes(t.status)
    ?`<div class="warn-box"><strong>${eng==='deepseek'?'纯文本 DeepSeek 执行器已禁用':'当前节点暂不可用：'+esc(profAlias)}</strong><p class="hint">${eng==='deepseek'?'默认由具备本机环境的 Codex / Antigravity 承接任务；如需单独启用，请在启动环境设置 APLIOT_ENABLE_DEEPSEEK_WORKER=1。':eng==='grokbot'?'请配置 APLIOT_GROKBOT_ADAPTER 或 APLIOT_GROK_ROUTINES 后重启服务，或切换可用引擎。':'请前往「设置 → 本机 Agent」完成登录/修复，或在下方切换其他可用 Agent。'}</p><div>${button('前往本机 Agent 设置','opensettings','set-sec-ai','btn-sm')}</div></div>`
    :'';
  const curArtOpts=userTurns.length?{round:Number(latestUser?.round||1),userTurns}:{};
  let streamBody='';
  let qaDockHtml='';
  if(hasDelivery){
    const isQuick=typeof isQuickTaskDelivery==='function'?isQuickTaskDelivery(t,steps):(t.flow==='quick');
    const bodyContent=detail.delivery.body;
    const latestRoundAt=Number(latestUser?.at||0);
    let supIdx=0;
    const curRoundSupplementsHtml=(detail?.events||[]).filter(ev=>{
      const bodyStr=String(ev.body||'');
      const evTs=Number(ev.created||0);
      return ev.kind==='material'&&!bodyStr.startsWith('验收返工：')&&!bodyStr.startsWith('【用户已批准执行方案】')&&!bodyStr.startsWith('【中枢预检已自动拍板】')&&!bodyStr.startsWith('【未竟事项自审已自动续做】')&&(userTurns.length<=1||evTs>=latestRoundAt);
    }).map(ev=>{
      const supId=`ses-sup-${ev.id||(supIdx++)}`;
      const bodyStr=String(ev.body||'');
      const supAtts=Array.isArray(ev.attachments)?ev.attachments:[];
      const railText=(typeof isAutoAttachmentPlaceholder==='function'&&isAutoAttachmentPlaceholder(bodyStr,supAtts))
        ?`附带 ${supAtts.length} 个附件`
        :bodyStr;
      sessionTurnItems.push({id:supId,text:railText,at:Number(ev.created||0),kind:'supplement'});
      return `<div class="cf-round-cur" data-cf-supplement="1" data-turn-anchor="${esc(supId)}">${renderCfUserTurn(bodyStr,supAtts,`<div class="cf-meta-right"><span class="hint">补充说明 · ${time(ev.created)}</span></div>`)}</div>`;
    }).join('');
    const engIcon=typeof vendorIconHtml==='function'?vendorIconHtml(eng,profAlias):ICONS.cpu;
    const latestAsst=[...turns].reverse().find(x=>x&&x.role==='assistant'&&(!latestUser||x.round>=latestUser.round))||null;
    const curStartAt=Number(latestUser?.at||t.created||0);
    const curEndAt=Number(latestAsst?.at||detail.delivery.created||t.updated||0);
    const curDurSec=(curStartAt>0&&curEndAt>=curStartAt)?Math.max(1,curEndAt-curStartAt):0;
    const curTurnPart=(typeof partitionTurnBlocks==='function'&&latestAsst?.blocks?.length)
      ?partitionTurnBlocks(latestAsst.blocks,bodyContent,{keyPrefix:`ses-cur-${t.id}`,flow:t.flow,separateFinalText:true,renderRichText:true,workedSec:curDurSec})
      :{leadHtml:'',finalText:bodyContent,tailCardsHtml:''};
    const finalDelivText=curTurnPart.finalText||bodyContent;
    const curDistill=detail?.delivery_distill||latestAsst?.distill||null;
    const renderCurDelivProse=()=>typeof renderDistilledProseBlock==='function'
      ?renderDistilledProseBlock(finalDelivText,t.flow,{distill:curDistill,proseKey:`ses-cur-${t.id}-${curRoundNo}`,taskId:t.id,allowQuickFollowup:t.status==='done'})
      :renderOfficeRichText(t.flow,finalDelivText);
    const traceMetaInline=`<div class="cf-trace-line is-inline-meta">${engIcon}<span>${esc(profAlias)}</span>${(!isQuick&&hasExtDest)?` · ${esc(destLabel)}`:''} · ${time(detail.delivery.created)}</div>`;
    const actionsRow=`<div class="session-msg-actions" aria-label="消息操作">
          <button type="button" class="icon-btn" data-cmd="copy" data-key="${esc(t.id)}" data-tip="复制正文" data-tip-pos="top" aria-label="复制正文">${ICONS.copy}</button>
          <button type="button" class="icon-btn" data-cmd="quoteturn" data-key="${esc(t.id)}:${curRoundNo}:assistant" data-tip="引用此轮继续追问" data-tip-pos="top" aria-label="引用此轮">${ICONS.quoteReply}</button>
          <button type="button" class="icon-btn" data-cmd="feedback" data-key="${esc(t.id)}" data-tip="记录使用反馈" data-tip-pos="top" aria-label="记录使用反馈">${ICONS.feedback}</button>
          <button type="button" class="icon-btn" data-cmd="msgmoremenu" data-key="${esc(t.id)}:${curRoundNo}" data-tip="${agentUiText('更多操作')}" data-tip-pos="top" aria-label="${agentUiText('更多操作')}" aria-haspopup="menu" aria-expanded="false">${ICONS.moreDots}</button>
        </div>`;
    const answerFooterHtml=`<div class="session-answer-footer"><div class="session-footer-left">${actionsRow}${traceMetaInline}</div></div>`;
    const todoCardHtml=typeof renderTaskTodolistCard==='function'?renderTaskTodolistCard(t,detail):'';
    const subagentsFoldHtml=renderTaskSubagentsSection(t,detail,null,{hasDelivery:true});
    if(isQuick){
      streamBody=`<div class="session-stream${embeddedInBot?' is-bot-embedded':''}">
      ${leadBannerHtml}
      ${forkOriginHtml}
      ${priorThreadHtml}
      ${userPromptCard}
      ${curRoundSupplementsHtml}
      <div class="cf-agent a2ui-turn-flow" data-turn-round="${curRoundNo}">
        ${todoCardHtml}
        ${subagentsFoldHtml}
        ${curTurnPart.leadHtml}
        <article class="theater-msg is-delivery">
          <div class="theater-msg-body reading">${renderCurDelivProse()}</div>
        </article>
        ${curTurnPart.tailCardsHtml}
        ${renderArtifactStrip(t,detail,curArtOpts)}
        ${typeof renderTurnChangesCard==='function'?renderTurnChangesCard(t,detail,curArtOpts):''}
        ${tailActionsHtml}
        ${answerFooterHtml}
      </div>
      ${renderSessionSchedulesStrip('task',t.id)}
    </div>`;
    }else{
      const planCardHtml=typeof renderPlanConfirmCard==='function'?renderPlanConfirmCard(t,detail):'';
      streamBody=`<div class="session-stream${embeddedInBot?' is-bot-embedded':''}">
      ${leadBannerHtml}
      ${forkOriginHtml}
      ${priorThreadHtml}
      ${userPromptCard}
      ${curRoundSupplementsHtml}
      <div class="cf-agent a2ui-turn-flow" data-turn-round="${curRoundNo}">
        ${planCardHtml}
        ${todoCardHtml}
        ${subagentsFoldHtml}
        ${curTurnPart.leadHtml}
        ${finalDelivText?`<article class="theater-msg is-delivery">
          <div class="theater-msg-body reading">${renderCurDelivProse()}</div>
        </article>`:''}
        ${curTurnPart.tailCardsHtml}
        ${renderArtifactStrip(t,detail,curArtOpts)}
        ${typeof renderTurnChangesCard==='function'?renderTurnChangesCard(t,detail,curArtOpts):''}
        ${renderCollabStrip(t,detail)}
        ${tailActionsHtml}
        ${answerFooterHtml}
      </div>
      ${renderSessionSchedulesStrip('task',t.id)}
    </div>`;
    }
  }else{
    const convoItems=[];
    const stageDraftBlocks=[];
    const hasPendingPlan=(detail?.plan||t.plan)?.status==='awaiting_confirm';
    let maxStepTs=0;
    for(const s of (detail?.steps||[])){
      const isPassStage=hasDelivery&&s.stage===steps.length-1;
      if(!hasDelivery&&isPassStage)continue;
      const stepEng=s.agent||eng;
      const stepAlias=typeof agentDisplayLabel==='function'?agentDisplayLabel(stepEng):(layout.profiles?.[stepEng]?.alias||names[stepEng]||stepEng);
      const phaseName=steps[s.stage]||`阶段 ${s.stage+1}`;
      if(phaseName==='制定方案'&&hasPendingPlan)continue;
      const stTs=Number(s.created||0);
      if(stTs>maxStepTs)maxStepTs=stTs;
      stageDraftBlocks.push({
        phaseName,
        html:`<div class="session-process-step">
          <div class="cf-trace-line">${esc(stepAlias)} · ${esc(phaseName)} · ${time(s.created)}</div>
          <div class="cf-prose reading">${renderOfficeRichText(t.flow,s.output)}</div>
        </div>`,
      });
    }
    const latestRoundAt=Number(latestUser?.at||0);
    let lastStartAt=0;
    let firstCollabAt=0;
    let supIdx=0;
    for(const ev of (detail?.events||[])){
      const evTs=Number(ev.created||0);
      if(ev.kind==='start'&&evTs>lastStartAt)lastStartAt=evTs;
      if(ev.kind==='collab'&&!firstCollabAt)firstCollabAt=evTs;
      const bodyStr=String(ev.body||'');
      if(ev.kind==='material'&&!bodyStr.startsWith('验收返工：')&&!bodyStr.startsWith('【用户已批准执行方案】')&&!bodyStr.startsWith('【中枢预检已自动拍板】')&&!bodyStr.startsWith('【未竟事项自审已自动续做】')&&(userTurns.length<=1||evTs>=latestRoundAt)){
        const supId=`ses-sup-${ev.id||supIdx}`;
        supIdx++;
        const supAtts=Array.isArray(ev.attachments)?ev.attachments:[];
        const railText=(typeof isAutoAttachmentPlaceholder==='function'&&isAutoAttachmentPlaceholder(bodyStr,supAtts))
          ?`附带 ${supAtts.length} 个附件`
          :bodyStr;
        convoItems.push({
          ts:evTs,
          seq:90+Number(ev.id||0),
          turnAnchor:{id:supId,text:railText,at:evTs,kind:'supplement'},
          html:`<div class="cf-round-cur" data-cf-supplement="1" data-turn-anchor="${esc(supId)}">${renderCfUserTurn(bodyStr,supAtts,`<div class="cf-meta-right"><span class="hint">补充说明 · ${time(ev.created)}</span></div>`)}</div>`,
        });
      }
    }

    const planCardHtml=typeof renderPlanConfirmCard==='function'?renderPlanConfirmCard(t,detail):'';
    const qaCardHtml=typeof renderAgentQuestionCard==='function'?renderAgentQuestionCard(t,detail):'';
    const qaProseHtml=(qaCardHtml&&typeof renderAgentQuestionProseHtml==='function')?renderAgentQuestionProseHtml(t,detail):'';
    if(qaCardHtml)qaDockHtml=qaCardHtml;
    const todoCardHtml=typeof renderTaskTodolistCard==='function'?renderTaskTodolistCard(t,detail):'';
    const hideWorkForPlanConfirm=(t.status==='waiting'&&t.reason==='plan_confirm'&&Boolean(planCardHtml))||(t.status==='waiting'&&t.reason==='agent_question'&&Boolean(qaCardHtml));
    const draftFoldOpen=_openStageDraftTasks.has(t.id);
    const stageDraftFoldHtml=(!hasDelivery&&stageDraftBlocks.length)
      ?`<details class="cf-trace session-stage-drafts" data-stage-draft-task="${esc(t.id)}" ${draftFoldOpen?'open':''}>
          <summary>阶段草稿 · 已完成 ${stageDraftBlocks.length} 阶段（${t.status==='running'?'复核与推进中，展开可预览':'待继续推进，展开可查看'}） ›</summary>
          <div class="cf-trace-body">${stageDraftBlocks.map(b=>b.html).join('')}</div>
        </details>`
      :'';
    const streamSnap=(typeof liveTaskStreams!=='undefined')?liveTaskStreams.get(t.id):null;
    const rawStreamTxt=String(streamSnap?.text||'');
    const liveDraftText=(typeof streamSnap?.shownLen==='number')?rawStreamTxt.slice(0,streamSnap.shownLen):rawStreamTxt;
    const hasLiveToolBlocks=Boolean(Array.isArray(streamSnap?.blocks)&&streamSnap.blocks.some(b=>b.type==='tool_group'));
    const hasLiveStream=Boolean(liveDraftText.trim()||hasLiveToolBlocks);
    const liveSinceTs=Number(t.updated||t.created||0);
    const liveInnerHtml=(liveDraftText||hasLiveToolBlocks)
      ?(typeof renderLiveInterleavedStreamHtml==='function'
        ?renderLiveInterleavedStreamHtml(t.id,t.flow,streamSnap,{isLive:true,startedAt:liveSinceTs,alias:profAlias})
        :`<div class="a2ui-prose-seg reading">${renderOfficeRichText(t.flow,liveDraftText)}</div>`)
      :'';
    const liveDraftHtml=(!hasDelivery&&!hideWorkForPlanConfirm&&['queued','running','publishing'].includes(t.status))
      ?`<div id="sessionLiveDraft" class="session-live-draft a2ui-turn-flow${(liveDraftText||hasLiveToolBlocks)?'':' is-empty'}${hasLiveToolBlocks?' is-interleaved':''}" data-stream-tid="${esc(t.id)}" data-flow="${esc(t.flow)}" data-live-since="${esc(liveSinceTs)}" data-live-alias="${esc(profAlias)}">${liveInnerHtml}</div>`
      :'';
    const subagentsLiveHtml=renderTaskSubagentsSection(t,detail,streamSnap,{hasDelivery:false});
    const inlineWorkHtml=(!hasDelivery&&!hideWorkForPlanConfirm)
      ?`<div class="cf-agent a2ui-turn-flow">${todoCardHtml}${subagentsLiveHtml}${renderInlineWorkStream(t,detail,{engOk,verifyReceipt,profAlias,steps,showEvents:true,hasInterleavedLive:hasLiveStream})}${liveDraftHtml}${stageDraftFoldHtml}</div>`
      :(todoCardHtml&&!hideWorkForPlanConfirm?`<div class="cf-agent a2ui-turn-flow">${todoCardHtml}${subagentsLiveHtml}${stageDraftFoldHtml}</div>`:(stageDraftFoldHtml||subagentsLiveHtml?`<div class="cf-agent a2ui-turn-flow">${subagentsLiveHtml}${stageDraftFoldHtml}</div>`:''));

    const artifactStripHtml=renderArtifactStrip(t,detail,curArtOpts);
    const turnChangesHtml=typeof renderTurnChangesCard==='function'?renderTurnChangesCard(t,detail,curArtOpts):'';
    const collabStripHtml=renderCollabStrip(t,detail);
    let tailInlineWorkHtml='';
    if(inlineWorkHtml){
      tailInlineWorkHtml=inlineWorkHtml;
    }

    convoItems.sort((a,b)=>a.ts-b.ts||a.seq-b.seq);
    for(const item of convoItems){
      if(item.turnAnchor)sessionTurnItems.push(item.turnAnchor);
    }

    const eventsHtml=hasDelivery&&detail?.events?.length
      ?`<details class="theater-trace cf-trace"><summary>执行轨迹与系统事件 (${detail.events.length}) ›</summary><div class="theater-trace-list cf-trace-body">${detail.events.map(e=>{
          const fe=typeof formatTraceEvent==='function'?formatTraceEvent(e):{label:e.kind,text:String(e.body||'').slice(0,180)};
          return `<div class="theater-trace-row"><span class="chip">${esc(fe.label)}</span><span>${esc(fe.text)}</span><small class="hint">${time(e.created)}</small></div>`;
        }).join('')}</div></details>`
      :'';

    streamBody=`<div class="session-stream${embeddedInBot?' is-bot-embedded':''}">
      ${leadBannerHtml}
      ${forkOriginHtml}
      ${priorThreadHtml}
      ${userPromptCard}
      ${engineWarn}
      ${convoItems.map(x=>x.html).join('')}
      ${planCardHtml?`<div class="cf-agent">${planCardHtml}</div>`:''}
      ${qaProseHtml}
      ${tailInlineWorkHtml}
      ${artifactStripHtml}
      ${turnChangesHtml}
      ${collabStripHtml}
      ${tailActionsHtml}
      ${renderSessionSchedulesStrip('task',t.id)}
      ${eventsHtml}
    </div>`;
  }

  const savedTaskAgent=(t.flow==='archive'||t.agent==='local')?'local':(t.agent||'auto');
  const followExec=(typeof resolveSessionFollowupExecState==='function')
    ?resolveSessionFollowupExecState(t)
    :{
      agent:(typeof sessionFollowupAgentVal!=='undefined'&&sessionFollowupAgentVal)?sessionFollowupAgentVal:(savedTaskAgent==='local'?'auto':savedTaskAgent),
      params:(typeof normalizeClientModelParams==='function'?normalizeClientModelParams(t.model_params):{}),
    };
  const curFollowAgent=followExec.agent;
  const curFollowParams=followExec.params;
  const scene=taskComposerScene(t);
  const inherited=t.composer_models?.[scene];
  const savedNorm=String(savedTaskAgent||'auto').trim().toLowerCase();
  const isConcreteSaved=Boolean(savedNorm&&savedNorm!=='auto'&&savedNorm!=='local'&&!savedNorm.startsWith('route:'));
  const rawRev=String(t.reviewer||'').trim().toLowerCase();
  const effReviewer=(rawRev&&!(rawRev==='auto'&&isConcreteSaved))?rawRev:savedNorm;
  const activeCfgAgent=inherited?.agent||(scene==='review'?effReviewer:savedNorm);
  const activeCfgParams=normalizeClientModelParams(inherited?.params||(activeCfgAgent===savedNorm?t.model_params:{}));
  const taskProjDef=(t.line&&typeof getProjectDefaultExec==='function')?getProjectDefaultExec(t.line):null;
  const followTempOverride=Boolean(taskProjDef&&typeof isSameExecConfig==='function'&&!isSameExecConfig(curFollowAgent,curFollowParams,taskProjDef.agent,taskProjDef.params));
  const activeTempOverride=Boolean(taskProjDef&&typeof isSameExecConfig==='function'&&!isSameExecConfig(activeCfgAgent,activeCfgParams,taskProjDef.agent,taskProjDef.params));
  const followupExecHtml=(typeof renderExecCascadePicker==='function')
    ?renderExecCascadePicker({
      id:'sessionFollowupAgent',scope:'followup',taskId:t.id,lineId:t.line||'',scene,
      isTempOverride:followTempOverride,
      agentId:curFollowAgent,modelParams:curFollowParams,
      disabled:followBusy,useLogos:true,
      extraClass:'select-pill-inline select-pill-ghost select-pill-exec',
      btnClass:'composer-picker-btn composer-ghost-picker',
    })
    :'';
  const activeExecHtml=(t.flow!=='archive'&&typeof renderExecCascadePicker==='function')
    ?renderExecCascadePicker({
      id:'sessionActiveAgent',scope:'session-active',taskId:t.id,lineId:t.line||'',scene,
      runningParams:t.status==='running'?t.live_activity?.model_params:null,
      runningAgent:t.status==='running'?(t.live_activity?.runner||t.last_start?.split(' · ')[1]||''):'',
      isTempOverride:activeTempOverride,
      agentId:activeCfgAgent,modelParams:activeCfgParams,
      disabled:t.status==='publishing',useLogos:true,
      extraClass:'select-pill-inline select-pill-ghost select-pill-exec',
      btnClass:'composer-picker-btn composer-ghost-picker',
    })
    :'';

  const isMob=(typeof isMobileViewport==='function'&&isMobileViewport());
  const termAddr=typeof terminalDisplayAddr==='function'?terminalDisplayAddr():'本机终端';
  const defaultFollowupPh=isMob?(embeddedInBot?'继续追问或下发下一步…':`在 ${termAddr} 上工作`):'基于此结果继续追问、补充要求或下发下一步任务（Enter 下发，Shift+Enter 换行）…';
  const followupHint=(typeof resolveFollowupPlaceholder==='function')
    ?resolveFollowupPlaceholder(t,detail,{isMobile:isMob,defaultPlaceholder:defaultFollowupPh})
    :{placeholder:defaultFollowupPh,suggestion:'',fp:'',source:''};
  const followupPh=composerPlaceholder||followupHint.placeholder||defaultFollowupPh;
  const composePh=composerPlaceholder||(isMob
    ?(canResume?agentUiText('补充说明，或直接点发送恢复执行'):(embeddedInBot?agentUiText('补充要求立即插话，或 /queue 排队…'):`在 ${termAddr} 上工作`))
    :(canResume
      ?agentUiText('补充说明后发送，或留空直接点发送 / 按 Enter 恢复执行…')
      :(['running','remote','queued','publishing'].includes(t.status)
        ?agentUiText('补充要求立即插话（Enter 立即转向，/queue 排队接续，/steer 显式插话）…')
        :agentUiText('直接补充参数、城市、背景材料或修订要求（Enter 发送，Shift+Enter 换行）…'))));

  const canStop=['running','queued','remote'].includes(t.status)&&(!detail?.release||detail.release.state==='ready');
  const queueBarHtml=typeof renderTaskQueueBar==='function'?renderTaskQueueBar(t,detail):'';
  const boundTaskKbHtml=renderBoundKbChips({lineId:t.line||'',taskId:t.id||''});
  const followAttBucket=typeof getComposerAttBucket==='function'?getComposerAttBucket('followup',t.id):{items:[],uploading:false};
  const supAttBucket=typeof getComposerAttBucket==='function'?getComposerAttBucket('supplement',t.id):{items:[],uploading:false};
  const supCtxCount=typeof getComposerCtxItems==='function'?getComposerCtxItems('supplement',t.id).length:0;
  const hasSupAtts=Boolean(supAttBucket.items?.length||supCtxCount);
  const curSessionMode=(typeof resolveSessionModeForTask==='function')?resolveSessionModeForTask(t):(t.exec_mode==='sandbox'?'sandbox':'turbo');
  const isFollowDirectModel=String(curFollowAgent||'').startsWith('model:');
  const isFollowCoreOn=isFollowDirectModel&&typeof resolveModelAgentCoreEnabled==='function'&&resolveModelAgentCoreEnabled(curFollowAgent,curFollowParams);
  const isActiveDirectModel=String(activeCfgAgent||'').startsWith('model:');
  const isActiveCoreOn=isActiveDirectModel&&typeof resolveModelAgentCoreEnabled==='function'&&resolveModelAgentCoreEnabled(activeCfgAgent,activeCfgParams);
  const sessionFootbarHtml=(!hideFootbar&&typeof renderChatBranchFootbar==='function')
    ?renderChatBranchFootbar({lineId:t.line||'',task:t,detail,variant:'session'})
    :'';
  const embeddedAttr=embeddedInBot?' data-embedded-bot="1"':'';
  const isDirectFlow=String(t.flow||'').trim().toLowerCase()==='direct';
  const receiptHtml=isDirectFlow?'':renderDeliveryHistory(t,detail);
  const composerAboveBlock=composerAboveHtml?`<div class="bot-core-composer-above">${composerAboveHtml}</div>`:'';
  const composerHtml=t.status==='done'
    ?`${receiptHtml}${composerAboveBlock}${boundTaskKbHtml}${sessionFootbarHtml}<form id="sessionFollowupForm" data-peer="${esc(typeof activePeerId==='undefined'?'':activePeerId)}" class="session-composer-box${embeddedInBot?' is-bot-embedded':''}" data-origin-task="${esc(t.id)}" data-origin-line="${esc(t.line)}"${embeddedAttr}>
        ${typeof renderComposerAttStrip==='function'?renderComposerAttStrip('followup',{taskId:t.id}):''}
        <div class="kb-mention-wrap">
          <div class="kb-mention-backdrop" aria-hidden="true"></div>
          <textarea id="sessionFollowupInput" name="body" rows="2" data-slash-input="1" data-kb-mention="1"${followupHint.suggestion?` data-tab-suggestion="${esc(followupHint.suggestion)}" data-tab-hint-fp="${esc(followupHint.fp)}"`:''} placeholder="${esc(followupPh)}"></textarea>
        </div>
        <div class="session-composer-bar">
          <div class="composer-meta">
            <input id="sessionFollowupFile" type="file" accept="${esc(typeof CHAT_FILE_ACCEPT==='string'?CHAT_FILE_ACCEPT:'image/*')}" multiple hidden>
            <button type="button" class="icon-btn mobile-only mc-ses-plus" data-cmd="mattachmenu" data-key="session" title="添加附件或上传文件" aria-label="${agentUiText('添加附件')}">${ICONS.plus}</button>
            <button type="button" class="composer-plus-btn desktop-only" data-cmd="composerctx" data-key="followup" data-tip="${agentUiText('添加上下文（文件 / 目录 / @ / / / 浏览器）')}" data-tip-pos="top" aria-label="${agentUiText('添加上下文')}" aria-haspopup="menu" aria-expanded="false">${ICONS.plus}</button>
            ${followupExecHtml}
          </div>
          <div class="composer-actions">
            ${isFollowDirectModel?richPicker({id:'sessionFollowupModelRuntime',name:'model_runtime',title:'模型运行模式',ariaLabel:'模型运行模式',layout:'detailed',align:'right',extraClass:`select-pill-inline select-pill-ghost select-pill-mode${isFollowCoreOn?' mode-turbo':''}`,btnClass:`composer-picker-btn composer-ghost-picker${isFollowCoreOn?' mode-turbo':''}`,disabled:followBusy,options:modelRuntimeModeOptions(isFollowCoreOn)}):''}
            ${(!isDirectFlow&&(!isFollowDirectModel||isFollowCoreOn))?richPicker({id:'sessionFollowupMode',title:agentUiText('审批模式'),ariaLabel:agentUiText('审批模式'),layout:'detailed',align:'right',extraClass:`select-pill-inline select-pill-ghost select-pill-mode mode-${esc(curSessionMode)}`,btnClass:`composer-picker-btn composer-ghost-picker mode-${esc(curSessionMode)}`,disabled:followBusy,options:officeModeOptions(cu.enabled,t.flow!=='archive',curSessionMode)}):''}
            <button type="submit" id="sessionFollowupSend" class="composer-send-btn" ${followBusy||followAttBucket.uploading?'disabled':''} aria-label="发送追问任务">${ICONS.send}</button>
          </div>
        </div>
      </form>`
    :`${receiptHtml}${composerAboveBlock}${boundTaskKbHtml}${queueBarHtml}${sessionFootbarHtml}<form id="officeComposerForm" data-peer="${esc(typeof activePeerId==='undefined'?'':activePeerId)}" class="session-composer-box${embeddedInBot?' is-bot-embedded':''} ${canStop?'is-running-task':''} ${hasSupAtts?'has-draft':''}" data-task-id="${esc(t.id)}" data-task-line="${esc(t.line)}"${embeddedAttr}>
        ${typeof renderComposerAttStrip==='function'?renderComposerAttStrip('supplement',{taskId:t.id}):''}
        <div class="kb-mention-wrap">
          <div class="kb-mention-backdrop" aria-hidden="true"></div>
          <textarea id="officeComposerInput" name="body" rows="2" data-slash-input="1" data-kb-mention="1" placeholder="${esc(composePh)}"></textarea>
        </div>
        <div class="session-composer-bar">
          <div class="composer-meta">
            <input id="sessionSupplementFile" type="file" accept="${esc(typeof CHAT_FILE_ACCEPT==='string'?CHAT_FILE_ACCEPT:'image/*')}" multiple hidden>
            <button type="button" class="icon-btn mobile-only mc-ses-plus" data-cmd="mattachmenu" data-key="session" title="添加附件或上传文件" aria-label="${agentUiText('添加附件')}">${ICONS.plus}</button>
            <button type="button" class="composer-plus-btn desktop-only" data-cmd="composerctx" data-key="supplement" data-tip="${agentUiText('添加上下文（文件 / 目录 / @ / / / 浏览器）')}" data-tip-pos="top" aria-label="${agentUiText('添加上下文')}" aria-haspopup="menu" aria-expanded="false">${ICONS.plus}</button>
            ${activeExecHtml}
          </div>
          <div class="composer-actions">
            ${isActiveDirectModel?richPicker({id:'sessionActiveModelRuntime',name:'model_runtime',title:'模型运行模式',ariaLabel:'模型运行模式',layout:'detailed',align:'right',extraClass:`select-pill-inline select-pill-ghost select-pill-mode${isActiveCoreOn?' mode-turbo':''}`,btnClass:`composer-picker-btn composer-ghost-picker${isActiveCoreOn?' mode-turbo':''}`,disabled:t.status==='publishing',options:modelRuntimeModeOptions(isActiveCoreOn)}):''}
            ${(!isDirectFlow&&(!isActiveDirectModel||isActiveCoreOn))?richPicker({id:'sessionActiveMode',title:agentUiText('审批模式'),ariaLabel:agentUiText('审批模式'),layout:'detailed',align:'right',extraClass:`select-pill-inline select-pill-ghost select-pill-mode mode-${esc(curSessionMode)}`,btnClass:`composer-picker-btn composer-ghost-picker mode-${esc(curSessionMode)}`,disabled:t.status==='publishing',options:officeModeOptions(cu.enabled,t.flow!=='archive',curSessionMode)}):''}
            ${canStop?`<button type="button" class="composer-stop-btn" data-cmd="stoptask" data-key="${esc(t.id)}" data-tip="${agentUiText('停止当前任务')}" data-tip-pos="top" aria-label="${agentUiText('停止当前任务')}">${ICONS.stop}</button>`:''}
            <button type="submit" class="composer-send-btn" ${supAttBucket.uploading?'disabled':''} data-tip="${canResume?'留空直接恢复执行，或补充并恢复 (Enter)':'追加材料给员工 (Enter)'}" data-tip-pos="top" aria-label="${canResume?'恢复执行或补充材料':'追加材料'}">${ICONS.send}</button>
          </div>
        </div>
      </form>`;

  return {
    t,
    hasDelivery,
    roundCount,
    profAlias,
    eng,
    termAddr,
    streamBody,
    qaDockHtml,
    composerHtml,
    sessionTurnItems,
  };
}

function sessionView(){
  const target=sessionTarget;
  const g=groups();
  const skin=(typeof currentBubbleSkin==='function')?currentBubbleSkin():'auto';
  if(!target||!target.id){
    return agentView();
  }

  let kind=target.kind;
  let candidate=kind==='candidate'?data.candidates.find(x=>x.id===target.id):null;
  let live=kind==='task'?data.tasks.find(x=>x.id===target.id):null;
  if(kind==='task'&&!live&&sessionTaskDetail&&sessionTaskDetail.id===target.id)live=sessionTaskDetail;
  if(kind==='candidate'&&!candidate){
    const promoted=data.tasks.find(x=>x.id===target.id);
    if(promoted){
      kind='task';
      live=promoted;
      sessionTarget={kind:'task',id:promoted.id};
    }
  }

  if(kind==='candidate'&&candidate){
    const atts=renderOfficeAttachments(candidate.attachments);
    const termAddr=typeof terminalDisplayAddr==='function'?terminalDisplayAddr():'本机终端';
    const candFootbarHtml=typeof renderChatBranchFootbar==='function'
      ?renderChatBranchFootbar({lineId:candidate.line||'',task:candidate,variant:'candidate'})
      :'';
    return `<div class="session-shell skin-${esc(skin)}"><header class="topbar session-topbar mobile-only">
      <div class="topbar-left">
        <button type="button" class="icon-btn mobile-only mc-circle-btn" data-cmd="mback" title="${agentUiText('返回')}" aria-label="${agentUiText('返回')}">${ICONS.back}</button>
        <div class="mc-ses-titlebox mobile-only">
          <h1 class="topbar-title truncate">${esc(candidate.title)}</h1>
          <div class="mc-ses-sub truncate">${esc(lineName(candidate.line))} · ${esc(termAddr)} · 待确认</div>
        </div>
      </div>
      <div class="topbar-right">
        <div class="mc-ses-pill mobile-only">
          <button type="button" class="mc-ses-pill-btn" data-cmd="mopencompose" title="${agentUiText('新建任务')}" aria-label="${agentUiText('新建任务')}">${ICONS.compose}</button>
          <button type="button" class="mc-ses-pill-btn" data-cmd="msessionmenu" data-key="${esc(candidate.id)}" title="${agentUiText('更多操作')}" aria-label="${agentUiText('更多操作')}">${ICONS.moreDots}</button>
        </div>
      </div>
    </header>
    <div class="session-workspace">
      <div class="session-scroll" id="sessionScroll">
        <div class="session-stream">
          ${atts?`<div class="session-att-card"><strong>附带图片材料</strong>${atts}</div>`:''}
          ${candFootbarHtml}
          ${focusCard(candidate)}
        </div>
      </div>
    </div></div>`;
  }

  if(!live){
    return `<div class="session-shell skin-${esc(skin)}"><header class="topbar session-topbar mobile-only"><div class="topbar-left"><button type="button" class="icon-btn mobile-only mc-circle-btn" data-cmd="mback" title="${agentUiText('返回')}" aria-label="${agentUiText('返回')}">${ICONS.back}</button><div class="mc-ses-titlebox mobile-only"><h1 class="topbar-title truncate">任务会话</h1></div></div></header>`+
      `<div class="session-workspace"><div class="session-scroll"><div class="session-stream">${empty('该任务或会话已更新或移出当前队列','可以返回 Veeco Bot 查看最新调度，或开启新的对话。',button('返回 Veeco Bot','page','bot','primary'))}</div></div></div></div>`;
  }

  const rawDetail=sessionTaskDetail?.id===live.id?sessionTaskDetail:null;
  if(typeof isTaskDetailStale==='function'?isTaskDetailStale(rawDetail,live):(!rawDetail||rawDetail.revision!==live.revision)){
    fetchSessionTaskDetail(live.id);
  }
  const detail=rawDetail;
  const rendered=renderTaskCoreConversation(live,detail);
  const {t,hasDelivery,roundCount,termAddr,streamBody,qaDockHtml,composerHtml,sessionTurnItems}=rendered;
  editingTask=t;

  return `<div class="session-shell skin-${esc(skin)}"><header class="topbar session-topbar mobile-only">
    <div class="topbar-left">
      <button type="button" class="icon-btn mobile-only mc-circle-btn" data-cmd="mback" title="${agentUiText('返回')}" aria-label="${agentUiText('返回')}">${ICONS.back}</button>
      <div class="mc-ses-titlebox mobile-only">
        <h1 class="topbar-title truncate">${esc(_agDisplayTaskTitle(t))}</h1>
        <div class="mc-ses-sub truncate">${esc(lineName(t.line))} · ${esc(termAddr)}${roundCount>1?` · 第 ${roundCount} 轮`:''}</div>
      </div>
    </div>
    <div class="topbar-right">
      <div class="mc-ses-pill mobile-only">
        <button type="button" class="mc-ses-pill-btn" data-cmd="mopencompose" title="${agentUiText('新建任务')}" aria-label="${agentUiText('新建任务')}">${ICONS.compose}</button>
        <button type="button" class="mc-ses-pill-btn" data-cmd="msessionmenu" data-key="${esc(t.id)}" title="${agentUiText('更多操作')}" aria-label="${agentUiText('更多操作')}">${ICONS.moreDots}</button>
      </div>
    </div>
  </header>
  <div class="session-workspace">
    ${backgroundButton(live)}
    <div class="session-scroll" id="sessionScroll" data-task-id="${esc(t.id)}" data-task-status="${esc(t.status)}" data-task-reason="${esc(t.reason||'')}" data-tab="${hasDelivery?'result':'process'}">${streamBody}</div>
    ${typeof renderTurnDotRail==='function'?renderTurnDotRail(sessionTurnItems,'sessionScroll'):''}
    <footer class="session-composer${qaDockHtml?' has-qa-dock':''}">${qaDockHtml}${composerHtml}</footer>
  </div></div>`;
}

(function initKbAtMentionPopover(){
  if(typeof document==='undefined')return;
  let activeEl=null;
  let activeToken=null;
  let matches=[];
  let hiIdx=0;
  let fileFetchSeq=0;
  let fileFetchTimer=0;
  const lineFilesCache=new Map();

  function closeAtPopover(){
    if(fileFetchTimer){clearTimeout(fileFetchTimer);fileFetchTimer=0;}
    const pop=document.getElementById('apAtPopover');
    if(pop)pop.remove();
    activeEl=null;
    activeToken=null;
    matches=[];
    hiIdx=0;
  }
  function isAtPopoverOpen(){
    return Boolean(document.getElementById('apAtPopover'));
  }
  function atTokenAtCursor(el){
    if(!el)return null;
    const val=String(el.value||'');
    const pos=typeof el.selectionStart==='number'?el.selectionStart:val.length;
    const before=val.slice(0,pos);
    const m=before.match(/(?:^|[\s(（\[【，,。])@([^\s@]{0,48})$/);
    if(!m)return null;
    const query=m[1]||'';
    const start=pos-query.length-1;
    return {query,start,end:pos};
  }
  function resolveContextLine(el){
    const form=el?.closest?.('form');
    if(form?.dataset?.originLine)return form.dataset.originLine;
    if(form?.dataset?.taskLine)return form.dataset.taskLine;
    if(el?.id==='officeOmniInput'&&typeof activeOmniLine==='function')return String(activeOmniLine()||'');
    if(el?.id==='agentInput'){
      const thLine=typeof activeThread!=='undefined'?String(activeThread?.line||''):'';
      if(thLine)return thLine;
      const botLine=typeof botState!=='undefined'?String(botState?.line||''):'';
      if(botLine)return botLine;
    }
    return typeof line!=='undefined'?String(line||''):'';
  }
  function resolveCurrentTaskId(el){
    const form=el?.closest?.('form');
    return String(form?.dataset?.originTask||form?.dataset?.taskId||'');
  }
  function kbSourceVisual(s){
    const conn=String(s?.connector||'').toLowerCase();
    const prov=String(s?.provider||'').toLowerCase();
    if(conn==='feishu_doc'||prov==='feishu')return {icon:ICONS.feishu,icoTone:'is-brand'};
    if(conn==='public_web'||conn==='browser_session')return {icon:ICONS.globe,icoTone:'is-info'};
    if(conn==='mcp_source')return {icon:ICONS.plug,icoTone:'is-violet'};
    if(conn==='local_fs')return {icon:ICONS.folderOpen,icoTone:'is-ok'};
    if(conn==='dingtalk_doc'||prov==='dingtalk')return {icon:ICONS.book,icoTone:'is-accent'};
    return {icon:ICONS.book,icoTone:'is-ok'};
  }
  function fileAtMeta(f){
    if(f?.is_dir)return {label:'目录',tone:'is-dir'};
    const raw=String(f?.name||f?.path||'').trim().toLowerCase();
    const base=raw.includes('/')?raw.slice(raw.lastIndexOf('/')+1):raw;
    const dot=base.lastIndexOf('.');
    const ext=dot>0?base.slice(dot+1):'';
    if(base==='license'||base.startsWith('license.'))return {label:'协议',tone:'is-warn'};
    if(base==='version')return {label:'版本',tone:'is-info'};
    if(base==='makefile'||base==='justfile')return {label:'脚本',tone:'is-sh'};
    if(base==='dockerfile'||base.startsWith('dockerfile.'))return {label:'Docker',tone:'is-ts'};
    if(base==='.env'||base.startsWith('.env.')||ext==='env')return {label:agentUiText('配置'),tone:'is-yml'};
    if(ext==='py')return {label:'Python',tone:'is-py'};
    if(ext==='js'||ext==='mjs'||ext==='cjs')return {label:'JS',tone:'is-js'};
    if(ext==='ts'||ext==='tsx'||ext==='jsx')return {label:'TS',tone:'is-ts'};
    if(ext==='md'||ext==='markdown')return {label:'MD',tone:'is-md'};
    if(ext==='css'||ext==='scss'||ext==='less')return {label:'CSS',tone:'is-css'};
    if(ext==='html'||ext==='htm'||ext==='xml')return {label:'HTML',tone:'is-html'};
    if(ext==='json'||ext==='jsonl')return {label:'JSON',tone:'is-json'};
    if(ext==='yml'||ext==='yaml'||ext==='toml'||ext==='ini'||ext==='conf')return {label:agentUiText('配置'),tone:'is-yml'};
    if(ext==='sh'||ext==='zsh'||ext==='bash'||ext==='command')return {label:'脚本',tone:'is-sh'};
    if(ext==='sql')return {label:'SQL',tone:'is-sql'};
    if(ext==='swift')return {label:'Swift',tone:'is-html'};
    if(ext==='go')return {label:'Go',tone:'is-sql'};
    if(ext==='rs')return {label:'Rust',tone:'is-html'};
    if(ext==='vue')return {label:'Vue',tone:'is-ok'};
    if(ext==='csv'||ext==='tsv')return {label:'表格',tone:'is-ok'};
    if(ext==='pdf')return {label:'PDF',tone:'is-danger'};
    if(ext==='svg'||['png','jpg','jpeg','webp','gif','icns','ico','bmp'].includes(ext))return {label:agentUiText('图片'),tone:'is-ok'};
    if(ext==='txt'||ext==='log')return {label:'文本',tone:'is-muted'};
    return {label:ext?ext.toUpperCase().slice(0,6):agentUiText('文件'),tone:'is-muted'};
  }
  function filterKbSources(query,curLine){
    const all=(data?.knowledge_sources||[]).filter(s=>s&&s.enabled);
    const scopedList=curLine?all.filter(s=>s.line===curLine):all;
    const pool=scopedList.length?scopedList:all;
    const q=String(query||'').trim().toLowerCase();
    const list=q
      ?pool.filter(s=>String(s.name||'').toLowerCase().includes(q)||String(s.locator||'').toLowerCase().includes(q))
      :pool;
    const lineMap=data?.knowledge_bindings?.lines||{};
    return list.slice(0,6).map(s=>{
      const connLbl=KB_CONNECTOR_LABELS[s.connector]||s.provider||'文档';
      const shared=Array.isArray(lineMap[s.line])&&lineMap[s.line].includes(s.id);
      const vis=kbSourceVisual(s);
      const ln=lineName(s.line);
      return {
        kind:'kb',
        insert:`@${s.name} `,
        title:s.name,
        sub:ln?`${connLbl} · ${ln}`:connLbl,
        badge:shared?'已共享':agentUiText('知识库'),
        badgeTone:shared?'is-ok':'is-accent',
        icon:vis.icon,
        icoTone:vis.icoTone,
        tooltip:`${s.name}（${connLbl}${ln?` · ${ln}`:''}）`,
      };
    });
  }
  function filterCachedFiles(query,curLine){
    if(!curLine)return [];
    const q=String(query||'').trim().toLowerCase();
    const exactKey=`${curLine}:${q}`;
    const baseKey=`${curLine}:`;
    const cached=lineFilesCache.get(exactKey)||lineFilesCache.get(baseKey);
    if(!cached||!Array.isArray(cached.items))return [];
    const items=q
      ?cached.items.filter(f=>String(f.path||'').toLowerCase().includes(q)||String(f.name||'').toLowerCase().includes(q))
      :cached.items;
    return items.slice(0,10).map(f=>{
      const rawPath=String(f.path||'');
      const title=String(f.name||rawPath);
      const slash=rawPath.lastIndexOf('/');
      const parentDir=slash>0?rawPath.slice(0,slash+1):'';
      const meta=fileAtMeta(f);
      const iconHtml=f.is_dir
        ?ICONS.folder
        :(typeof fileTypeIconHtml==='function'?fileTypeIconHtml(title):ICONS.fileText);
      return {
        kind:'file',
        insert:`@${rawPath} `,
        title,
        sub:parentDir,
        subMono:Boolean(parentDir),
        badge:meta.label,
        badgeTone:meta.tone,
        icon:iconHtml,
        icoTone:f.is_dir?'is-dir':'is-ft',
        tooltip:rawPath||title,
      };
    });
  }
  function filterRecentTasks(query,curLine,excludeTaskId){
    const all=(data?.tasks||[]).filter(t=>t&&!t.archived_at&&t.id!==excludeTaskId);
    const scopedList=curLine?all.filter(t=>t.line===curLine):all;
    const q=String(query||'').trim().toLowerCase();
    const matchTask=t=>{
      const rawTtl=String(t.current_title||t.title||'');
      const dispTtl=_agDisplayTaskTitle(t,rawTtl);
      const goalTtl=typeof findGoalTitleForItem==='function'?findGoalTitleForItem(t):'';
      const ttl=`${dispTtl} ${rawTtl} ${goalTtl}`.toLowerCase();
      const ln=String(lineName(t.line)||t.line||'').toLowerCase();
      const tid=String(t.id||'').toLowerCase();
      return ttl.includes(q)||ln.includes(q)||tid.includes(q);
    };
    let list;
    if(q){
      const primary=scopedList.filter(matchTask);
      const seen=new Set(primary.map(t=>t.id));
      const secondary=all.filter(t=>!seen.has(t.id)&&matchTask(t));
      list=[...primary,...secondary];
    }else{
      list=scopedList.length?scopedList:all;
    }
    return list.slice(0,8).map(t=>{
      const rawLabel=String(t.current_title||t.title||agentUiText('任务')).replace(/\s+/g,' ').trim();
      const label=(_agDisplayTaskTitle(t,rawLabel)||rawLabel).replace(/\s+/g,' ').trim();
      const st=String(t.status||'').toLowerCase();
      let icon=ICONS.bolt,icoTone='is-info',badge=agentUiText('进行中'),badgeTone='is-info';
      if(st==='done'){icon=ICONS.check;icoTone='is-ok';badge=typeof getTaskStatusLabel==='function'?getTaskStatusLabel(t,'done'):agentUiText('已完成');badgeTone='is-ok';}
      else if(st==='blocked'||st==='failed'){icon=ICONS.alert;icoTone='is-danger';badge='阻塞';badgeTone='is-danger';}
      else if(st==='waiting'||st==='needs_review'||st==='pending_confirm'||st==='candidate'){icon=ICONS.clock;icoTone='is-warn';badge=agentUiText('待处理');badgeTone='is-warn';}
      const phases=typeof taskPhases==='function'?taskPhases(t):(data?.flows?.[t.flow]||[]);
      const phase=(st!=='done'&&Array.isArray(phases)&&Number(t.stage)>=0&&Number(t.stage)<phases.length)?String(phases[Number(t.stage)]||''):'';
      const rawSum=String(t.delivery_excerpt||t.reason||t.body||'').trim();
      const cleanSum=rawSum
        ?String(typeof stripSystemContextFooter==='function'?stripSystemContextFooter(rawSum):rawSum).replace(/\s+/g,' ').trim()
        :'';
      const summary=(cleanSum&&cleanSum!==label)?cleanSum.slice(0,180):'';
      const ln=lineName(t.line)||'';
      return {
        kind:'task',
        taskId:t.id,
        line:t.line||'',
        lineName:ln,
        status:st,
        statusLabel:badge,
        statusTone:badgeTone,
        phase,
        agent:t.agent||'',
        updated:Number(t.updated||t.created||0),
        summary,
        insert:`@任务「${label}」 `,
        title:label,
        sub:ln,
        badge,
        badgeTone,
        icon,
        icoTone,
        tooltip:`${label}（${badge}）`,
      };
    });
  }
  function lineHasRootPath(curLine){
    if(!curLine)return false;
    const ln=(data?.lines||[]).find(l=>l&&l.id===curLine);
    return Boolean(ln?.context?.root_path);
  }
  function maybeFetchLineFiles(el,token,curLine){
    if(!curLine||!lineHasRootPath(curLine)||typeof api!=='function')return;
    const q=String(token?.query||'').trim().toLowerCase();
    const key=`${curLine}:${q}`;
    const prev=lineFilesCache.get(key);
    if(prev&&Date.now()-prev.at<15000)return;
    if(fileFetchTimer){clearTimeout(fileFetchTimer);fileFetchTimer=0;}
    const seq=++fileFetchSeq;
    fileFetchTimer=setTimeout(async()=>{
      try{
        const res=await api(`/api/line/files?line=${encodeURIComponent(curLine)}&q=${encodeURIComponent(q)}&limit=16`);
        lineFilesCache.set(key,{items:Array.isArray(res?.items)?res.items:[],at:Date.now()});
        if(seq===fileFetchSeq&&activeEl===el&&isAtPopoverOpen()){
          const freshTok=atTokenAtCursor(el);
          if(freshTok)renderAtPopover(el,freshTok,{skipFetch:true,forceShow:true});
        }
      }catch{}
    },q?90:0);
  }
  function filterSessionTurns(query,el){
    const curTid=resolveCurrentTaskId(el);
    if(!curTid||typeof sessionTaskDetail==='undefined'||!sessionTaskDetail||sessionTaskDetail.id!==curTid)return [];
    const rawTurns=Array.isArray(sessionTaskDetail.turns)?sessionTaskDetail.turns:[];
    if(!rawTurns.length)return [];
    const byRound=new Map();
    for(const tr of rawTurns){
      const rno=Number(tr?.round||0);
      if(rno<1)continue;
      if(!byRound.has(rno))byRound.set(rno,{round:rno,user:null,assistant:null});
      byRound.get(rno)[tr.role==='user'?'user':'assistant']=tr;
    }
    const rounds=[...byRound.values()].sort((a,b)=>a.round-b.round);
    const q=String(query||'').trim().toLowerCase();
    const out=[];
    for(const pair of rounds){
      const uTxt=String(typeof stripSystemContextFooter==='function'?stripSystemContextFooter(pair.user?.text||''):(pair.user?.text||'')).replace(/\s+/g,' ').trim();
      const aTxt=String(pair.assistant?.text||'').replace(/[#*`>\n\r]+/g,' ').replace(/\s+/g,' ').trim();
      const title=uTxt?uTxt.slice(0,56):`第 ${pair.round} 轮`;
      const sub=aTxt?aTxt.slice(0,72):(uTxt?'':'等待回复');
      const hay=`#${pair.round} 第${pair.round}轮 r${pair.round} ${uTxt} ${aTxt}`.toLowerCase();
      if(q&&!hay.includes(q))continue;
      out.push({
        kind:'turn',
        taskId:curTid,
        round:pair.round,
        role:pair.assistant?'assistant':'user',
        title:`第 ${pair.round} 轮 · ${title}`,
        sub,
        excerpt:(aTxt||uTxt).slice(0,220),
        anchor:`ses-r-${pair.round}`,
        badge:`#${pair.round}`,
        badgeTone:'is-accent',
        icon:ICONS.quoteReply,
        icoTone:'is-turn',
        tooltip:`第 ${pair.round} 轮 · ${title}`,
      });
    }
    return out.slice(0,8);
  }
  function resolveComposerScopeForInput(el){
    if(!el)return null;
    const form=el.closest?.('form');
    if(el.id==='agentInput'){
      const sk=String(el.dataset?.draftScope||(typeof resolveActiveAgentDraftScope==='function'?resolveActiveAgentDraftScope({isBot:form?.dataset?.botComposer==='1'||page==='bot'||page==='today'}):'')).trim();
      return {scope:'agent',scopeKey:sk};
    }
    if(el.id==='sessionFollowupInput'){
      return {scope:'followup',scopeKey:String(form?.dataset?.originTask||'').trim()};
    }
    if(el.id==='officeComposerInput'){
      return {scope:'supplement',scopeKey:String(form?.dataset?.taskId||'').trim()};
    }
    if(el.id==='officeOmniInput'){
      return {scope:'omni',scopeKey:''};
    }
    if(el.id==='officeBriefingReplyInput'){
      return {scope:'briefing',scopeKey:String(form?.dataset?.taskId||'').trim()};
    }
    return null;
  }
  function commitSelection(item){
    if(!activeEl||!activeToken||!item)return;
    const el=activeEl;
    const val=String(el.value||'');
    if(item.kind==='turn'){
      const nextVal=(val.slice(0,activeToken.start)+val.slice(activeToken.end)).replace(/^\s+/,'');
      const nextPos=Math.min(activeToken.start,nextVal.length);
      el.value=nextVal;
      const scope=el.id==='sessionFollowupInput'?'followup':(el.id==='officeComposerInput'?'supplement':(el.id==='officeBriefingReplyInput'?'briefing':'followup'));
      if(typeof addComposerCtxItem==='function'){
        addComposerCtxItem(scope,{
          kind:'quote',
          round:item.round,
          role:item.role||'assistant',
          title:item.title,
          label:item.title,
          excerpt:item.excerpt||item.sub||item.title,
          anchor:item.anchor||`ses-r-${item.round}`,
        },item.taskId||'');
        if(typeof syncComposerAttStripDom==='function')syncComposerAttStripDom(scope,item.taskId||'');
      }
      el.focus();
      try{el.setSelectionRange(nextPos,nextPos);}catch{}
      el.dispatchEvent(new Event('input',{bubbles:true}));
      closeAtPopover();
      return;
    }
    if(item.kind==='task'&&item.taskId&&typeof addComposerCtxItem==='function'){
      const target=resolveComposerScopeForInput(el);
      if(target){
        const before=val.slice(0,activeToken.start);
        const after=val.slice(activeToken.end);
        const added=addComposerCtxItem(target.scope,{
          kind:'task_ref',
          taskId:item.taskId,
          title:item.title,
          label:item.title,
          line:item.line||'',
          lineName:item.lineName||'',
          status:item.status||'',
          statusLabel:item.statusLabel||'',
          statusTone:item.statusTone||'',
          phase:item.phase||'',
          agent:item.agent||'',
          updated:item.updated||0,
          summary:item.summary||'',
        },target.scopeKey);
        const curItem=typeof getComposerCtxItems==='function'
          ?getComposerCtxItems(target.scope,target.scopeKey).find(x=>x&&x.kind==='task_ref'&&x.taskId===item.taskId)
          :null;
        const resolvedTag=String(curItem?.tag||'#task1').trim();
        const isMidSentence=before.trim().length>0;
        let nextVal,nextPos;
        if(isMidSentence){
          const needTrailSpace=after.length===0||!/^[\s,，。！？；：、)]/.test(after);
          const inlineTok=resolvedTag+(needTrailSpace?' ':'');
          nextVal=before+inlineTok+after;
          nextPos=before.length+inlineTok.length;
        }else{
          nextVal=(before.endsWith(' ')&&after.startsWith(' '))
            ?(before+after.slice(1))
            :(before+after);
          nextPos=Math.min(before.length,nextVal.length);
        }
        el.value=nextVal;
        if(target.scope==='omni'&&typeof officeState!=='undefined')officeState.omniDraft=nextVal;
        if(target.scope==='briefing'&&typeof officeState!=='undefined')officeState.briefingReplyDraft=nextVal;
        if(!added&&!isMidSentence&&curItem&&typeof toast==='function'){
          toast(`已引用 ${resolvedTag}`);
        }
        const synced=typeof syncComposerAttStripDom==='function'?syncComposerAttStripDom(target.scope,target.scopeKey):false;
        if(!synced&&typeof render==='function'){
          render();
          const freshEl=el.id?document.getElementById(el.id):null;
          if(freshEl){
            freshEl.value=nextVal;
            freshEl.focus();
            try{freshEl.setSelectionRange(nextPos,nextPos);}catch{}
            freshEl.dispatchEvent(new Event('input',{bubbles:true}));
          }
          closeAtPopover();
          return;
        }
        el.focus();
        try{el.setSelectionRange(nextPos,nextPos);}catch{}
        el.dispatchEvent(new Event('input',{bubbles:true}));
        closeAtPopover();
        return;
      }
    }
    const insert=item.insert||`@${item.title} `;
    const nextVal=val.slice(0,activeToken.start)+insert+val.slice(activeToken.end);
    const nextPos=activeToken.start+insert.length;
    el.value=nextVal;
    el.focus();
    try{el.setSelectionRange(nextPos,nextPos);}catch{}
    el.dispatchEvent(new Event('input',{bubbles:true}));
    closeAtPopover();
  }
  function highlightItem(nextIdx){
    if(!matches.length)return;
    hiIdx=(nextIdx+matches.length)%matches.length;
    const pop=document.getElementById('apAtPopover');
    if(!pop)return;
    pop.querySelectorAll('.ap-at-item').forEach((btn,i)=>{
      const on=i===hiIdx;
      btn.classList.toggle('is-active',on);
      btn.setAttribute('aria-selected',on?'true':'false');
      if(on&&typeof btn.scrollIntoView==='function')btn.scrollIntoView({block:'nearest'});
    });
  }
  function renderAtPopover(el,token,{skipFetch=false,forceShow=false}={}){
    const curLine=resolveContextLine(el);
    const excludeTid=resolveCurrentTaskId(el);
    if(!skipFetch)maybeFetchLineFiles(el,token,curLine);
    const turnItems=filterSessionTurns(token.query,el);
    const kbItems=filterKbSources(token.query,curLine);
    const fileItems=filterCachedFiles(token.query,curLine);
    const taskItems=filterRecentTasks(token.query,curLine,excludeTid);
    matches=[...turnItems,...kbItems,...fileItems,...taskItems];
    if(!matches.length&&!forceShow&&!lineHasRootPath(curLine)){closeAtPopover();return;}
    activeEl=el;
    activeToken=token;
    hiIdx=Math.min(hiIdx,Math.max(0,matches.length-1));
    const host=el.closest?.('dialog')||(document.fullscreenElement&&document.fullscreenElement.contains(el)?document.fullscreenElement:document.body);
    let pop=document.getElementById('apAtPopover');
    if(!pop){
      pop=document.createElement('div');
      pop.id='apAtPopover';
      pop.setAttribute('role','listbox');
      pop.setAttribute('aria-label','选择要引用的上下文');
      host.appendChild(pop);
    }else if(pop.parentNode!==host){
      host.appendChild(pop);
    }
    const isDark=typeof isPickerDarkContext==='function'
      ?isPickerDarkContext(el)
      :(document.documentElement.dataset.theme==='dark');
    pop.className=`ap-at-popover ${isDark?'is-dark':'is-light'}`;
    const groupsHtml=[];
    let idx=0;
    const pushGroup=(groupKey,title,list)=>{
      if(!list.length)return;
      const rows=[];
      for(const it of list){
        const curIdx=idx++;
        const subHtml=it.sub
          ?`<small class="ap-at-sub truncate${it.subMono?' mono':''}">${esc(it.sub)}</small>`
          :'';
        rows.push(
          `<button type="button" class="ap-at-item ${curIdx===hiIdx?'is-active':''}" data-at-idx="${curIdx}" data-at-kind="${esc(it.kind||groupKey)}" role="option" aria-selected="${curIdx===hiIdx}" title="${esc(it.tooltip||it.title)}">`+
            `<span class="ap-at-ico ${esc(it.icoTone||'')}" aria-hidden="true">${it.icon}</span>`+
            `<span class="ap-at-main"><strong class="ap-at-title truncate">${esc(it.title)}</strong>${subHtml}</span>`+
            (it.badge?`<span class="ap-at-badge ${esc(it.badgeTone||'')}">${esc(it.badge)}</span>`:'')+
          `</button>`
        );
      }
      groupsHtml.push(
        `<div class="ap-at-group" data-at-group="${esc(groupKey)}">`+
          `<div class="ap-at-head is-${esc(groupKey)}">`+
            `<span class="ap-at-head-dot" aria-hidden="true"></span>`+
            `<span class="ap-at-head-lbl">${esc(title)}</span>`+
            `<span class="ap-at-head-cnt">${list.length}</span>`+
          `</div>`+
          rows.join('')+
        `</div>`
      );
    };
    pushGroup('turn','本会话轮次',turnItems);
    pushGroup('kb',agentUiText('知识库'),kbItems);
    pushGroup('file','项目文件',fileItems);
    pushGroup('task','近期任务',taskItems);
    if(!groupsHtml.length){
      groupsHtml.push(`<div class="ap-at-head"><span class="ap-at-head-lbl">@ 引用上下文</span></div><div class="ap-at-empty">${token.query?'未找到匹配的知识库、项目文件或任务':'暂无可引用项，可在项目设置绑定本地目录或添加知识库'}</div>`);
    }
    pop.innerHTML=groupsHtml.join('');
    const anchor=el.closest('.composer-box,.session-composer-box,.briefing-composer-card,.bot-pill-box')||el;
    const rect=typeof zoomedRect==='function'?zoomedRect(anchor):anchor.getBoundingClientRect();
    const vp=typeof zoomedViewport==='function'?zoomedViewport():{w:window.innerWidth,h:window.innerHeight};
    const vpW=Number(vp.w||vp.width||window.innerWidth);
    const vpH=Number(vp.h||vp.height||window.innerHeight);
    const idealW=vpW<=560?Math.round(rect.width):Math.max(280,Math.round(rect.width*0.58));
    const popW=Math.min(400,Math.max(220,vpW-20),Math.max(240,idealW));
    pop.style.width=popW+'px';
    const left=Math.max(10,Math.min(vpW-popW-10,rect.left));
    pop.style.left=left+'px';
    const popH=Math.min(300,pop.offsetHeight||120);
    const openUp=rect.top>popH+16;
    pop.style.top=(openUp?Math.max(10,rect.top-popH-6):Math.min(vpH-popH-10,rect.bottom+6))+'px';
  }

  window.openComposerAtMention=function openComposerAtMention(el){
    if(!el)return;
    el.focus({preventScroll:true});
    const val=String(el.value||'');
    const pos=typeof el.selectionStart==='number'?el.selectionStart:val.length;
    const before=val.slice(0,pos);
    const after=val.slice(pos);
    const existingTok=atTokenAtCursor(el);
    if(existingTok){
      hiIdx=0;
      renderAtPopover(el,existingTok,{forceShow:true});
      return;
    }
    const needSpace=before.length>0&&!/[\s(（\[【，,。]$/.test(before);
    const ins=needSpace?' @':'@';
    el.value=before+ins+after;
    const nextPos=pos+ins.length;
    try{el.setSelectionRange(nextPos,nextPos);}catch{}
    syncKbMentionBackdrop(el);
    const tok=atTokenAtCursor(el);
    if(tok){
      hiIdx=0;
      renderAtPopover(el,tok,{forceShow:true});
    }
    el.dispatchEvent(new Event('input',{bubbles:true}));
  };

  document.addEventListener('input',e=>{
    const t=e.target;
    if(!t?.matches?.('textarea[data-kb-mention="1"]'))return;
    syncKbMentionBackdrop(t);
    const tok=atTokenAtCursor(t);
    if(!tok){
      if(activeEl===t)closeAtPopover();
      return;
    }
    hiIdx=0;
    renderAtPopover(t,tok,{forceShow:true});
  });
  document.addEventListener('scroll',e=>{
    const t=e.target;
    if(!t?.matches?.('textarea[data-kb-mention="1"]'))return;
    const backdrop=t.closest?.('.kb-mention-wrap')?.querySelector?.('.kb-mention-backdrop');
    if(backdrop){
      backdrop.scrollTop=t.scrollTop||0;
      backdrop.scrollLeft=t.scrollLeft||0;
    }
  },true);
  document.addEventListener('selectionchange',()=>{
    const ae=document.activeElement;
    if(ae?.matches?.('textarea[data-kb-mention="1"]'))_syncComposerCaretSolidState(ae);
  });
  document.addEventListener('keydown',e=>{
    if(!isAtPopoverOpen()||!activeEl||e.target!==activeEl)return;
    if(typeof window.isImeEnter==='function'&&window.isImeEnter(e))return;
    if(e.key==='Escape'){
      e.preventDefault();e.stopImmediatePropagation();closeAtPopover();return;
    }
    if(!matches.length)return;
    if(e.key==='ArrowDown'){
      e.preventDefault();e.stopImmediatePropagation();highlightItem(hiIdx+1);return;
    }
    if(e.key==='ArrowUp'){
      e.preventDefault();e.stopImmediatePropagation();highlightItem(hiIdx-1);return;
    }
    if(e.key==='Tab'||(e.key==='Enter'&&!e.shiftKey&&!e.metaKey&&!e.ctrlKey)){
      e.preventDefault();e.stopImmediatePropagation();
      const chosen=matches[hiIdx]||matches[0];
      if(chosen)commitSelection(chosen);
    }
  },true);
  document.addEventListener('mousedown',e=>{
    const pop=document.getElementById('apAtPopover');
    if(!pop)return;
    const item=e.target.closest?.('.ap-at-item');
    if(item&&pop.contains(item)){
      e.preventDefault();
      const idx=Number(item.dataset.atIdx||0);
      if(matches[idx])commitSelection(matches[idx]);
      return;
    }
    if(e.target!==activeEl&&!pop.contains(e.target))closeAtPopover();
  });
})();

/* ============================================================================
   BaoCode-style Chat Bottom Branch Bar & Interactive Git Branch Popover
   ============================================================================ */
(function initChatGitBranchBar(){
  const GIT_CACHE_TTL_MS=15000;
  const GIT_SUBREPO_STORE_KEY='apliot.gitSubrepo.v1';
  const _gitCache=new Map();
  let _subrepoMap=null;
  let _popState=null;
  let _lastFocusRefreshAt=0;

  function _loadSubrepoMap(){
    if(_subrepoMap)return _subrepoMap;
    _subrepoMap={};
    try{
      const raw=typeof localStorage!=='undefined'?localStorage.getItem(GIT_SUBREPO_STORE_KEY):'';
      if(raw){
        const parsed=JSON.parse(raw);
        if(parsed&&typeof parsed==='object'&&!Array.isArray(parsed)){
          for(const [k,v] of Object.entries(parsed)){
            if(k&&typeof v==='string'&&v.trim())_subrepoMap[k]=v.trim();
          }
        }
      }
    }catch{}
    return _subrepoMap;
  }

  function getSelectedGitSubrepo(lineId){
    const lid=String(lineId||'').trim();
    if(!lid)return '';
    return String(_loadSubrepoMap()[lid]||'');
  }

  function setSelectedGitSubrepo(lineId,subrepo){
    const lid=String(lineId||'').trim();
    if(!lid)return;
    const map=_loadSubrepoMap();
    const clean=String(subrepo||'').trim();
    if(clean)map[lid]=clean;
    else delete map[lid];
    try{
      if(typeof localStorage!=='undefined')localStorage.setItem(GIT_SUBREPO_STORE_KEY,JSON.stringify(map));
    }catch{}
  }

  function _findLineObj(lineId){
    const lid=String(lineId||'').trim();
    if(!lid||typeof data==='undefined'||!data?.lines)return null;
    return data.lines.find(l=>l&&l.id===lid)||null;
  }

  function _isCodeDevTask(task,detail){
    if(!task||typeof task!=='object')return false;
    const flow=String(task.flow||detail?.flow||'').trim().toLowerCase();
    if(flow==='build')return true;
    const sem=String(task.semantic_kind||detail?.semantic_kind||'').trim().toLowerCase();
    if(sem==='build')return true;
    if(Number(task.changed_files_count||detail?.changed_files_count||0)>0)return true;
    if(Array.isArray(detail?.turn_changes)&&detail.turn_changes.some(tc=>Number(tc?.files_count||0)>0))return true;
    return false;
  }

  function _hasIsolatedWorktree(task,detail,activeSub,cached){
    const sub=String(activeSub||cached?.active_subrepo||'').trim();
    if(sub)return true;
    return Boolean(String(task?.worktree_path||task?.worktree||detail?.worktree_path||detail?.worktree||'').trim());
  }

  function _isDarkSurface(anchor){
    if(typeof document==='undefined')return false;
    if(document.documentElement.getAttribute('data-theme')==='dark')return true;
    if(anchor?.closest?.('.skin-codex,.is-dark'))return true;
    return Boolean(document.querySelector('.session-shell.skin-codex,.agent-workspace.skin-codex'));
  }

  function _formatDirtyBreakdown(info){
    if(!info||!info.is_git)return '';
    if(info.unborn){
      const staged=Number(info.staged_count||0);
      const untracked=Number(info.untracked_count||0);
      if(staged>0)return `尚未建立首次提交（已暂存 ${staged}）`;
      return untracked>0
        ?`尚未建立首次提交（${untracked} 项未跟踪未计入变更）`
        :'尚未建立首次提交（空仓库）';
    }
    const total=Number(info.dirty_count||0);
    if(total<=0)return '工作区干净';
    const parts=[];
    if(Number(info.staged_count||0)>0)parts.push(`已暂存 ${info.staged_count}`);
    if(Number(info.unstaged_count||0)>0)parts.push(`未暂存 ${info.unstaged_count}`);
    if(Number(info.untracked_count||0)>0)parts.push(`未跟踪 ${info.untracked_count}`);
    return parts.length?`${total} 处未提交（${parts.join(' · ')}）`:`${total} 处未提交改动`;
  }

  function _buildBranchTooltip(lineObj,ctx,info){
    const activeSub=String(info?.active_subrepo||'').trim();
    const subLabel=String(info?.active_subrepo_label||activeSub||'').trim();
    const nestedCount=Number(info?.nested_count||0);
    const branch=(info&&info.is_git)?String(info.branch||''):(!activeSub?String(ctx?.git_branch||''):'');
    const parts=[];
    if(activeSub){
      parts.push(`隔离工作区（Worktree）：${subLabel}`);
    }
    if(branch){
      if(info?.unborn){
        parts.push(`Git 分支：${branch}（共享工作区）`);
        if(nestedCount>0){
          parts.push(`未启用独立 Worktree 隔离，当前根目录尚无提交记录，下拉面板可切换 ${nestedCount} 个可用 Worktree`);
        }else{
          parts.push('未启用独立 Worktree 隔离，当前目录尚无提交记录，仅统计已暂存改动');
        }
      }else{
        const tag=info?.detached?'（游离 HEAD）':'';
        parts.push(`Git 分支：${branch}${tag}`);
      }
    }else if(nestedCount>0){
      parts.push(`工作区状态：共享工作区（未启用独立 Worktree 隔离，当前根目录非 Git 仓库，下拉面板可切换 ${nestedCount} 个可用 Worktree）`);
    }
    if(info?.is_git&&!info?.unborn){
      parts.push(_formatDirtyBreakdown(info));
      if(info.upstream){
        const sync=[];
        if(Number(info.ahead||0)>0)sync.push(`领先 ${info.ahead}`);
        if(Number(info.behind||0)>0)sync.push(`落后 ${info.behind}`);
        parts.push(sync.length?`上游 ${info.upstream}（${sync.join(' / ')}）`:`已与 ${info.upstream} 同步`);
      }
    }
    if(!activeSub&&nestedCount>0&&branch&&!info?.unborn){
      parts.push(`当前位于共享工作区根目录（未启用独立 Worktree 隔离），下拉面板可切换 ${nestedCount} 个可用 Worktree`);
    }
    const gm=ctx?.git_mode||'direct';
    if(gm==='readonly')parts.push('仅只读访问');
    else if(gm==='serial')parts.push('串行保护模式');
    if(lineObj?.name)parts.push(`项目：${lineObj.name}`);
    parts.push(nestedCount>0?'点击切换 Worktree 或分支':'点击查看或切换分支');
    return parts.join('；');
  }

  function _branchBtnInnerHtml(branchName,info,gitMode,opts={}){
    const activeSub=String(info?.active_subrepo||'').trim();
    const subShort=String(info?.active_subrepo_name||info?.active_subrepo_label||'').trim();
    const isGit=info?Boolean(info.is_git):Boolean(branchName);
    const isDirty=Boolean(info?.dirty);
    const isUnborn=Boolean(info?.unborn);
    const ahead=Number(info?.ahead||0);
    const behind=Number(info?.behind||0);
    const modeBadge=opts.hideModeBadge?'':(gitMode==='readonly'?agentUiText('只读'):(gitMode==='serial'?'串行':''));
    const brIco=(typeof ICONS!=='undefined'&&(ICONS.gitBranch||ICONS.branch))||'';
    const caretIco=(typeof ICONS!=='undefined'&&ICONS.chevronDown)||'';
    if(activeSub&&subShort&&branchName){
      return `<span class="ap-branch-ico" aria-hidden="true">${brIco}</span>`
        +`<span class="ap-branch-subrepo truncate">${esc(subShort)}</span>`
        +`<span class="ap-branch-sep" aria-hidden="true">/</span>`
        +`<span class="ap-branch-name truncate">${esc(branchName)}</span>`
        +(isDirty?'<span class="ap-branch-dirty" aria-label="存在未提交改动">*</span>':'')
        +(ahead>0?`<span class="ap-branch-sync" aria-label="领先远端 ${ahead} 个提交">↑${ahead}</span>`:'')
        +(behind>0?`<span class="ap-branch-sync" aria-label="落后远端 ${behind} 个提交">↓${behind}</span>`:'')
        +(modeBadge?`<span class="ap-branch-mode">${esc(modeBadge)}</span>`:'')
        +`<span class="ap-branch-caret" aria-hidden="true">${caretIco}</span>`;
    }
    if(!isGit||!branchName){
      return `<span class="ap-branch-ico" aria-hidden="true">${brIco}</span>`
        +`<span class="ap-branch-name truncate">共享工作区</span>`
        +(modeBadge?`<span class="ap-branch-mode">${esc(modeBadge)}</span>`:'')
        +`<span class="ap-branch-caret" aria-hidden="true">${caretIco}</span>`;
    }
    return `<span class="ap-branch-ico" aria-hidden="true">${brIco}</span>`
      +`<span class="ap-branch-name truncate">${esc(branchName)}</span>`
      +(isDirty?'<span class="ap-branch-dirty" aria-label="存在未提交改动">*</span>':'')
      +(isUnborn?'<span class="ap-branch-mode" aria-label="共享工作区（未启用独立 Worktree 隔离，当前根目录尚无提交记录）">共享工作区</span>':'')
      +(ahead>0?`<span class="ap-branch-sync" aria-label="领先远端 ${ahead} 个提交">↑${ahead}</span>`:'')
      +(behind>0?`<span class="ap-branch-sync" aria-label="落后远端 ${behind} 个提交">↓${behind}</span>`:'')
      +(modeBadge?`<span class="ap-branch-mode">${esc(modeBadge)}</span>`:'')
      +`<span class="ap-branch-caret" aria-hidden="true">${caretIco}</span>`;
  }

  function _branchDiffBtnInnerHtml(info){
    if(!info||!info.is_git)return '';
    const hasExplicitDiff=info.diff_files!==undefined&&info.diff_files!==null;
    const files=hasExplicitDiff?Number(info.diff_files||0):(info.unborn?0:Number(info.dirty_count||0));
    if(files<=0)return '';
    const trunc=Boolean(info.diff_truncated);
    const added=Number(info.diff_added||0);
    const removed=Number(info.diff_removed||0);
    const hasLineStats=added>0||removed>0;
    return `<span class="ap-branch-diff-files">${files}${trunc?'+':''} 个文件变更</span>`
      +(hasLineStats
        ?`<span class="cf-chg-add">+${added}</span><span class="cf-chg-del">-${removed}</span>`
        :'');
  }

  function _buildBranchDiffTooltip(info){
    if(!info||!info.is_git)return '查看当前分支未提交代码变更';
    const parts=[];
    if(info.active_subrepo_label){
      parts.push(`Worktree：${info.active_subrepo_label}`);
    }
    const breakdown=_formatDirtyBreakdown(info);
    if(breakdown)parts.push(`当前分支未提交：${breakdown}`);
    const added=Number(info.diff_added||0);
    const removed=Number(info.diff_removed||0);
    if(added>0||removed>0)parts.push(`代码行变更：+${added} / -${removed}`);
    if(info.diff_truncated){
      const shown=Number(info.diff_files||0);
      parts.push(`未跟踪文件超出统计上限，当前仅统计前 ${shown} 个文件（文件数与行变更口径一致）`);
    }
    parts.push('点击查看完整 Diff Review');
    return parts.join('\n');
  }

  function _syncBranchDom(lineId,info){
    if(typeof document==='undefined'||!lineId||!info)return;
    const lineObj=_findLineObj(lineId);
    const ctx=lineObj?.context||{};
    const gitMode=ctx.git_mode||'direct';
    const activeSub=String(info.active_subrepo||'').trim();
    const nestedCount=Number(info.nested_count||0);
    if(lineObj&&ctx){
      if(!activeSub&&info.is_git&&info.branch&&ctx.git_branch!==info.branch){
        ctx.git_branch=info.branch;
      }else if(activeSub&&info.root_is_git&&info.root_branch&&ctx.git_branch!==info.root_branch){
        ctx.git_branch=info.root_branch;
      }
      ctx.has_nested_git=nestedCount>0;
    }
    const hasDisplayable=Boolean((info.is_git&&info.branch)||nestedCount>0);
    const btns=document.querySelectorAll(`[data-git-branch-trigger="1"][data-git-line="${CSS.escape(lineId)}"]`);
    for(const btn of btns){
      const requireIsolationHidden=btn.dataset.gitRequireIsolation==='1'&&!activeSub;
      if(!hasDisplayable||requireIsolationHidden){
        const bar=btn.closest('.ap-chat-footbar');
        if(bar){
          for(const d of bar.querySelectorAll(`[data-git-diff-trigger="1"][data-git-line="${CSS.escape(lineId)}"]`)){
            d.remove();
          }
        }
        btn.remove();
        if(bar&&!bar.querySelector('.ap-footbar-left')?.children.length&&!bar.querySelector('.ap-footbar-right')?.children.length){
          bar.remove();
        }
        continue;
      }
      const hideModeBadge=btn.dataset.gitInline==='1';
      const tip=_buildBranchTooltip(lineObj,ctx,info);
      btn.classList.toggle('is-dirty',Boolean(info.is_git&&info.dirty));
      btn.classList.toggle('is-readonly',gitMode==='readonly');
      btn.classList.toggle('is-subrepo',Boolean(activeSub));
      btn.dataset.gitSubrepo=activeSub;
      btn.dataset.tip=tip;
      btn.dataset.tipPos='top';
      btn.dataset.tipWrap='1';
      if(btn.hasAttribute('title'))btn.title=tip;
      btn.innerHTML=_branchBtnInnerHtml(info.is_git?info.branch:'',info,gitMode,{hideModeBadge});
    }
    const diffBtns=document.querySelectorAll(`[data-git-diff-trigger="1"][data-git-line="${CSS.escape(lineId)}"]`);
    const diffHtml=_branchDiffBtnInnerHtml(info);
    const diffTip=_buildBranchDiffTooltip(info);
    for(const dbtn of diffBtns){
      dbtn.dataset.gitSubrepo=activeSub;
      if(!info.is_git||!diffHtml){
        dbtn.hidden=true;
        dbtn.innerHTML='';
      }else{
        dbtn.hidden=false;
        dbtn.title=diffTip;
        dbtn.innerHTML=diffHtml;
      }
    }
    const metas=document.querySelectorAll(`[data-git-meta-line="${CSS.escape(lineId)}"]`);
    for(const el of metas){
      const cnt=Number(info.dirty_count||0);
      el.textContent=cnt>0?`${cnt} 处未提交`:'';
      el.hidden=cnt<=0;
    }
    if(_popState&&_popState.lineId===lineId){
      _popState.git=info;
      _renderGitBranchPopoverContent();
    }
  }

  async function ensureLineGitStatus(lineId,opts={}){
    const lid=String(lineId||'').trim();
    if(!lid||typeof api!=='function')return null;
    const lineObj=_findLineObj(lid);
    if(!lineObj?.context?.root_path||lineObj.context.path_exists===false)return null;
    const wantBranches=Boolean(opts.includeBranches);
    const force=Boolean(opts.force);
    const subrepo=opts.subrepo!==undefined?String(opts.subrepo||'').trim():getSelectedGitSubrepo(lid);
    const entry=_gitCache.get(lid);
    const nowMs=Date.now();
    if(!force&&entry?.data&&entry.subrepo===subrepo&&(nowMs-entry.fetchedAt)<GIT_CACHE_TTL_MS&&(!wantBranches||entry.hasBranches)){
      return entry.data;
    }
    if(!force&&entry?.inflight&&entry.inflightSubrepo===subrepo&&(!wantBranches||entry.inflightBranches)){
      return entry.inflight;
    }
    const qs=`line=${encodeURIComponent(lid)}&branches=${wantBranches?'1':'0'}${subrepo?`&subrepo=${encodeURIComponent(subrepo)}`:''}`;
    const req=api(`/api/line/git?${qs}`)
      .then(res=>{
        if(res?.subrepo_fallback&&subrepo){
          setSelectedGitSubrepo(lid,'');
        }
        const effectiveSub=String(res?.active_subrepo||'').trim();
        const curWanted=getSelectedGitSubrepo(lid);
        if(opts.subrepo===undefined&&!res?.subrepo_fallback&&curWanted!==effectiveSub){
          return res;
        }
        const curEntry=_gitCache.get(lid);
        const samePrevSub=curEntry&&curEntry.subrepo===effectiveSub;
        const prevBranches=samePrevSub?(curEntry?.data?.branches||[]):[];
        const merged=(!wantBranches&&prevBranches.length&&(!res?.branches||!res.branches.length))
          ?{...res,branches:prevBranches}
          :res;
        _gitCache.set(lid,{
          data:merged,
          subrepo:effectiveSub,
          fetchedAt:Date.now(),
          hasBranches:wantBranches||(samePrevSub&&Boolean(curEntry?.hasBranches)),
          inflight:null,
          inflightBranches:false,
          inflightSubrepo:effectiveSub,
        });
        _syncBranchDom(lid,merged);
        return merged;
      })
      .catch(()=>{
        const cur=_gitCache.get(lid);
        if(cur&&cur.inflight===req)cur.inflight=null;
        return null;
      });
    _gitCache.set(lid,{
      data:entry?.data||null,
      subrepo:entry?.subrepo||'',
      fetchedAt:entry?.fetchedAt||0,
      hasBranches:Boolean(entry?.hasBranches),
      inflight:req,
      inflightBranches:wantBranches,
      inflightSubrepo:subrepo,
    });
    return req;
  }

  function invalidateLineGitStatus(lineId){
    if(lineId){
      const lid=String(lineId).trim();
      const entry=_gitCache.get(lid);
      if(entry)entry.fetchedAt=0;
      if(typeof document!=='undefined'&&document.querySelector(`[data-git-branch-trigger="1"][data-git-line="${CSS.escape(lid)}"]`)){
        ensureLineGitStatus(lid,{force:true});
      }
      return;
    }
    for(const entry of _gitCache.values())entry.fetchedAt=0;
    if(typeof document!=='undefined'){
      const seen=new Set();
      for(const el of document.querySelectorAll('[data-git-branch-trigger="1"][data-git-line]')){
        const lid=String(el.dataset.gitLine||'').trim();
        if(lid&&!seen.has(lid)){
          seen.add(lid);
          ensureLineGitStatus(lid,{force:true});
        }
      }
    }
  }

  function renderChatBranchTrigger(opts={}){
    const lineId=String(opts.lineId||'').trim();
    const inline=Boolean(opts.inline);
    const requireIsolation=Boolean(opts.requireIsolation);
    const lineObj=lineId?_findLineObj(lineId):null;
    const ctx=lineObj?.context||{};
    const activeSub=getSelectedGitSubrepo(lineId);
    const cachedEntry=_gitCache.get(lineId);
    const cached=(cachedEntry&&cachedEntry.subrepo===activeSub)?cachedEntry.data:(cachedEntry?.data||null);
    if(!lineObj||!ctx.root_path)return '';
    if(ctx.path_exists===false){
      const brIco=(typeof ICONS!=='undefined'&&(ICONS.gitBranch||ICONS.branch))||'';
      return `<button type="button" class="ap-branch-btn is-warn${inline?' is-inline':''}" data-git-open-cfg="${esc(lineId)}" title="项目目录不可达：${esc(ctx.root_path)}&#10;点击打开项目设置">
        <span class="ap-branch-ico" aria-hidden="true">${brIco}</span>
        <span class="ap-branch-name">目录不可达</span>
      </button>`;
    }
    const isGit=cached?Boolean(cached.is_git):Boolean(ctx.git_branch);
    const hasNested=cached?Number(cached.nested_count||0)>0:Boolean(ctx.has_nested_git);
    const branchName=String((cached&&cached.is_git?cached.branch:'')||(!activeSub?ctx.git_branch:'')||'').trim();
    if((!isGit||!branchName)&&!hasNested&&!activeSub)return '';
    const gitMode=ctx.git_mode||'direct';
    const isDirty=Boolean(cached?.is_git&&cached?.dirty);
    const tip=_buildBranchTooltip(lineObj,ctx,cached);
    if(typeof window!=='undefined'){
      Promise.resolve().then(()=>ensureLineGitStatus(lineId,{includeBranches:false}));
    }
    return `<button type="button" class="ap-branch-btn${inline?' is-inline':''}${isDirty?' is-dirty':''}${gitMode==='readonly'?' is-readonly':''}${activeSub?' is-subrepo':''}" data-git-branch-trigger="1" data-git-line="${esc(lineId)}" data-git-subrepo="${esc(activeSub)}"${inline?' data-git-inline="1"':''}${requireIsolation?' data-git-require-isolation="1"':''} aria-haspopup="dialog" aria-expanded="false" data-tip="${esc(tip)}" data-tip-pos="top" data-tip-wrap="1" title="${esc(tip)}">${_branchBtnInnerHtml(branchName,cached,gitMode,{hideModeBadge:inline})}</button>`;
  }

  function renderChatBranchFootbar(opts={}){
    const variant=String(opts.variant||'session');
    const lineId=String(opts.lineId||'').trim();
    const activeSub=getSelectedGitSubrepo(lineId);
    const cachedEntry=_gitCache.get(lineId);
    const cached=(cachedEntry&&cachedEntry.subrepo===activeSub)?cachedEntry.data:null;
    const task=opts.task||null;
    const detail=opts.detail||null;
    const isCodeTask=!task||_isCodeDevTask(task,detail);
    const hasIsolatedWt=_hasIsolatedWorktree(task,detail,activeSub,cached);
    const showBranchBar=isCodeTask||hasIsolatedWt;
    const requireIsolation=Boolean(task&&!isCodeTask);
    const branchBtnHtml=showBranchBar?renderChatBranchTrigger({lineId,inline:false,requireIsolation}):'';
    const diffInnerHtml=branchBtnHtml?_branchDiffBtnInnerHtml(cached):'';
    const diffBtnHtml=(branchBtnHtml&&lineId)
      ?`<button type="button" class="ap-branch-diff-btn" data-git-diff-trigger="1" data-git-line="${esc(lineId)}" data-git-subrepo="${esc(activeSub)}" data-cmd="openlinegitdiff" data-key="${esc(lineId)}" title="${esc(_buildBranchDiffTooltip(cached))}" aria-label="查看当前分支未提交代码变更"${diffInnerHtml?'':' hidden'}>${diffInnerHtml}</button>`
      :'';
    const leftHtml=branchBtnHtml?(branchBtnHtml+diffBtnHtml):'';

    let rightHtml='';
    if((variant==='session'||variant==='briefing')&&opts.task&&typeof renderFootbarContextRing==='function'){
      rightHtml=renderFootbarContextRing(opts.task,opts.detail);
    }

    if(!leftHtml&&!rightHtml)return '';
    const modCls=variant==='briefing'?' is-briefing':(variant==='candidate'?' is-candidate':'');
    return `<div class="ap-chat-footbar${modCls}" data-footbar-variant="${esc(variant)}">
      <div class="ap-footbar-left">${leftHtml}</div>
      <div class="ap-footbar-right">${rightHtml}</div>
    </div>`;
  }

  function closeGitBranchPopover(opts={}){
    if(typeof document==='undefined')return;
    const pop=document.getElementById('apGitBranchPopover');
    if(pop)pop.remove();
    const prevTrigger=_popState?.trigger||null;
    if(prevTrigger){
      prevTrigger.setAttribute('aria-expanded','false');
      prevTrigger.classList.remove('is-open');
    }
    _popState=null;
    if(opts.restoreFocus&&prevTrigger&&document.body.contains(prevTrigger)){
      try{prevTrigger.focus({preventScroll:true});}catch{}
    }
    if(typeof _apDeferredRenderAfterPopover!=='undefined'&&_apDeferredRenderAfterPopover){
      _apDeferredRenderAfterPopover=false;
      if(typeof render==='function')render({quietPoll:true});
    }
  }

  function _positionGitPopover(pop,trigger){
    if(!pop||!trigger)return;
    const tr=trigger.getBoundingClientRect();
    const vw=window.innerWidth||1200;
    const vh=window.innerHeight||800;
    const pad=10;
    const hasNested=Boolean(Number(_popState?.git?.nested_count||0)>0);
    const w=Math.min(hasNested?380:336,Math.max(276,vw-pad*2));
    pop.style.width=`${w}px`;
    const spaceAbove=tr.top-pad;
    const spaceBelow=vh-tr.bottom-pad;
    const openUp=spaceAbove>=220||spaceAbove>=spaceBelow;
    const maxH=Math.max(180,Math.min(hasNested?440:380,(openUp?spaceAbove:spaceBelow)-8));
    pop.style.maxHeight=`${maxH}px`;
    let left=tr.left;
    if(left+w>vw-pad)left=vw-pad-w;
    if(left<pad)left=pad;
    pop.style.left=`${Math.round(left)}px`;
    if(openUp){
      pop.classList.add('open-up');
      pop.classList.remove('open-down');
      pop.style.top='auto';
      pop.style.bottom=`${Math.round(vh-tr.top+6)}px`;
    }else{
      pop.classList.add('open-down');
      pop.classList.remove('open-up');
      pop.style.bottom='auto';
      pop.style.top=`${Math.round(tr.bottom+6)}px`;
    }
  }

  function _isCreatableBranchName(raw){
    const s=String(raw||'').trim();
    if(!s||s.length>120)return false;
    if(s.startsWith('-')||s.startsWith('/')||s.endsWith('/')||s.endsWith('.')||s.endsWith('.lock'))return false;
    if(s.includes('..')||s.includes('@{'))return false;
    return !/[\s\x00-\x1f\x7f~^:?*\[\\]/.test(s);
  }

  function _renderGitBranchPopoverContent(){
    if(!_popState)return;
    const pop=document.getElementById('apGitBranchPopover');
    if(!pop)return;
    const {lineId,git,loading,busy,busyKind,error,query,createFocus,hiIdx}=_popState;
    const lineObj=_findLineObj(lineId);
    const ctx=lineObj?.context||{};
    const gitMode=ctx.git_mode||'direct';
    const isReadonly=gitMode==='readonly';
    const activeSub=String(git?.active_subrepo||getSelectedGitSubrepo(lineId)||'').trim();
    const nestedRepos=Array.isArray(git?.nested_repos)?git.nested_repos:[];
    const nestedCount=nestedRepos.length||Number(git?.nested_count||0);
    const hasNested=nestedCount>0||Boolean(activeSub);
    const curTab=(hasNested&&_popState.tab==='worktrees')?'worktrees':'branches';
    const curBranch=(git&&git.is_git)?String(git.branch||''):(!activeSub?String(ctx.git_branch||''):'');
    const branches=Array.isArray(git?.branches)?git.branches:[];
    const cleanQ=String(query||'').trim();
    const lowQ=cleanQ.toLowerCase();

    const headSubBase=busy
      ?(busyKind==='subrepo'?'正在切换 Worktree…':'正在切换分支…')
      :(loading&&!git?.is_git&&!nestedCount?'正在读取 Git 信息…':(git?.is_git?_formatDirtyBreakdown(git):(nestedCount>0?`检测到 ${nestedCount} 个嵌套 Worktree`:'')));
    const diffStatText=(!busy&&git?.is_git&&((git.diff_added||0)>0||(git.diff_removed||0)>0))
      ?`+${Number(git.diff_added||0)} -${Number(git.diff_removed||0)}`
      :'';
    const syncText=git?.upstream&&((git.ahead||0)>0||(git.behind||0)>0)
      ?`${git.ahead>0?`↑${git.ahead}`:''}${git.ahead>0&&git.behind>0?' ':''}${git.behind>0?`↓${git.behind}`:''}`
      :'';
    const headParts=[];
    if(activeSub&&git?.active_subrepo_group)headParts.push(git.active_subrepo_group);
    if(!activeSub&&nestedCount>0&&(!git?.is_git||git?.unborn)){
      headParts.push(git?.is_git?'共享工作区（根目录尚无提交）':'多仓共享工作区');
      headParts.push(`共 ${nestedCount} 个 Worktree`);
    }else{
      if(headSubBase)headParts.push(headSubBase);
      if(diffStatText)headParts.push(diffStatText);
      if(syncText)headParts.push(syncText);
    }

    const headMeta=pop.querySelector('.ap-git-pop-sub');
    if(headMeta)headMeta.textContent=headParts.join(' · ');
    const headTitle=pop.querySelector('.ap-git-pop-title');
    if(headTitle){
      if(activeSub){
        const subName=git?.active_subrepo_name||git?.active_subrepo_label||activeSub;
        headTitle.textContent=`${subName} · ${curBranch||'HEAD'}`;
        headTitle.title=git?.active_subrepo_label||activeSub;
      }else{
        const baseName=lineObj?.name||git?.repo_root_name||'Git 仓库';
        headTitle.textContent=`${baseName} · ${curBranch||(hasNested?'工作区根目录':'HEAD')}`;
        headTitle.title=headTitle.textContent;
      }
    }
    const tabsEl=pop.querySelector('.ap-git-pop-tabs');
    if(tabsEl){
      tabsEl.hidden=!hasNested;
      const wtTab=tabsEl.querySelector('[data-git-pop-tab="worktrees"]');
      const brTab=tabsEl.querySelector('[data-git-pop-tab="branches"]');
      if(wtTab){
        wtTab.textContent=`Worktree (${nestedCount})`;
        wtTab.classList.toggle('is-active',curTab==='worktrees');
        wtTab.setAttribute('aria-selected',curTab==='worktrees'?'true':'false');
      }
      if(brTab){
        brTab.textContent=git?.is_git?`分支 (${branches.length})`:'分支';
        brTab.classList.toggle('is-active',curTab==='branches');
        brTab.setAttribute('aria-selected',curTab==='branches'?'true':'false');
      }
    }
    const errEl=pop.querySelector('.ap-git-pop-err');
    if(errEl){
      errEl.textContent=error||'';
      errEl.hidden=!error;
    }
    const roEl=pop.querySelector('.ap-git-pop-ro');
    if(roEl)roEl.hidden=!(isReadonly&&curTab==='branches');
    const listEl=pop.querySelector('.ap-git-pop-list');
    if(!listEl)return;

    const brIco=(typeof ICONS!=='undefined'&&(ICONS.gitBranch||ICONS.branch))||'';
    const fldIco=(typeof ICONS!=='undefined'&&ICONS.folder)||brIco;
    const chkIco=(typeof ICONS!=='undefined'&&ICONS.check)||'✓';
    const plusIco=(typeof ICONS!=='undefined'&&ICONS.plus)||'+';

    const rows=[];
    if(curTab==='worktrees'){
      if(loading&&!nestedRepos.length&&!activeSub){
        rows.push('<div class="ap-git-pop-empty ap-loading-inline"><span class="lw-health-spin" aria-hidden="true"><i></i><i></i><i></i><i></i></span><span>正在扫描嵌套 Worktree…</span></div>');
      }else{
        let idx=0;
        const showRootRow=Boolean(git?.root_is_git||activeSub);
        const rootBranch=String(git?.root_branch||(!activeSub&&git?.is_git?git.branch:'')||ctx.git_branch||'');
        const rootSearchHay=`工作区根目录 root ${lineObj?.name||''} ${rootBranch}`.toLowerCase();
        if(showRootRow&&(!lowQ||rootSearchHay.includes(lowQ))){
          const isAct=!activeSub;
          const rootTag=git?.root_is_git
            ?(git?.root_unborn?(rootBranch?`${rootBranch} · 共享工作区`:'共享工作区'):(rootBranch||'共享工作区'))
            :'共享工作区';
          const rTip=git?.root_unborn
            ?`共享工作区根目录（未启用独立隔离 · 尚无提交记录）：${ctx.root_path||lineObj?.name||''}`
            :`工作区根目录：${ctx.root_path||lineObj?.name||''}`;
          rows.push(`<button type="button" class="ap-git-branch-row is-subrepo${isAct?' is-current':''}${idx===hiIdx?' is-highlighted':''}" data-git-subrepo="" data-git-idx="${idx}" ${busy?'disabled':''} title="${esc(rTip)}">
            <span class="ap-git-row-ico" aria-hidden="true">${isAct?chkIco:fldIco}</span>
            <span class="ap-git-subrepo-main">
              <span class="ap-git-subrepo-name truncate">工作区根目录</span>
              ${lineObj?.name?`<span class="ap-git-subrepo-group truncate">${esc(lineObj.name)}</span>`:''}
            </span>
            <span class="ap-git-row-badge ap-git-wt-br truncate">${esc(rootTag)}</span>
          </button>`);
          idx++;
        }
        const filteredWt=lowQ
          ?nestedRepos.filter(item=>{
              const hay=`${item.path||''} ${item.label||''} ${item.group||''} ${item.name||''} ${item.branch||''}`.toLowerCase();
              return hay.includes(lowQ);
            })
          :nestedRepos;
        for(const item of filteredWt){
          const isAct=Boolean(activeSub&&item.path===activeSub);
          const tip=`${item.path}${item.branch?`\n分支：${item.branch}`:''}`;
          rows.push(`<button type="button" class="ap-git-branch-row is-subrepo${isAct?' is-current':''}${idx===hiIdx?' is-highlighted':''}" data-git-subrepo="${esc(item.path)}" data-git-idx="${idx}" ${busy?'disabled':''} title="${esc(tip)}">
            <span class="ap-git-row-ico" aria-hidden="true">${isAct?chkIco:fldIco}</span>
            <span class="ap-git-subrepo-main">
              <span class="ap-git-subrepo-name truncate">${esc(item.name||item.label||item.path)}</span>
              ${item.group?`<span class="ap-git-subrepo-group truncate">${esc(item.group)}</span>`:''}
            </span>
            ${item.branch?`<span class="ap-git-row-badge ap-git-wt-br truncate" title="${esc(item.branch)}">${esc(item.branch)}</span>`:''}
          </button>`);
          idx++;
        }
        if(!rows.length){
          rows.push(`<div class="ap-git-pop-empty">${cleanQ?'未找到匹配的 Worktree':'暂未检测到嵌套 Worktree'}</div>`);
        }
      }
    }else{
      const filtered=lowQ
        ?branches.filter(b=>String(b.name||'').toLowerCase().includes(lowQ)||String(b.subject||'').toLowerCase().includes(lowQ))
        :branches;
      const exactMatch=Boolean(cleanQ&&branches.some(b=>b.name===cleanQ));
      const showCreateRow=Boolean(!isReadonly&&git?.is_git&&cleanQ&&!exactMatch&&_isCreatableBranchName(cleanQ));
      if(loading&&!branches.length){
        rows.push('<div class="ap-git-pop-empty ap-loading-inline"><span class="lw-health-spin" aria-hidden="true"><i></i><i></i><i></i><i></i></span><span>正在加载本地分支…</span></div>');
      }else{
        let idx=0;
        for(const b of filtered){
          const lockedWt=Boolean(b.other_worktree&&!b.current);
          const rowDisabled=busy||isReadonly||lockedWt;
          const rowCls=[
            'ap-git-branch-row',
            b.current?'is-current':'',
            lockedWt?'is-worktree':'',
            idx===hiIdx?'is-highlighted':'',
          ].filter(Boolean).join(' ');
          const tip=lockedWt
            ?`分支 ${b.name} 已在其他 Worktree（${b.other_worktree}）中检出`
            :(b.subject?`${b.name} · ${b.commit}\n${b.subject}`:`${b.name}${b.commit?` · ${b.commit}`:''}`);
          const rightMeta=lockedWt
            ?`<span class="ap-git-row-badge" title="${esc(tip)}">worktree</span>`
            :`<span class="ap-git-row-commit">${esc(b.commit||'')}</span>`;
          rows.push(`<button type="button" class="${rowCls}" data-git-switch="${esc(b.name)}" data-git-idx="${idx}" ${rowDisabled?'disabled':''} title="${esc(tip)}">
            <span class="ap-git-row-ico" aria-hidden="true">${b.current?chkIco:brIco}</span>
            <span class="ap-git-row-name truncate">${esc(b.name)}</span>
            ${rightMeta}
          </button>`);
          idx++;
        }
        if(showCreateRow){
          rows.push(`<button type="button" class="ap-git-branch-row is-create${idx===hiIdx?' is-highlighted':''}" data-git-create="${esc(cleanQ)}" data-git-idx="${idx}" ${busy?'disabled':''}>
            <span class="ap-git-row-ico" aria-hidden="true">${plusIco}</span>
            <span class="ap-git-row-name truncate">新建并切换到「${esc(cleanQ)}」</span>
          </button>`);
          idx++;
        }
        if(!rows.length){
          const emptyMsg=cleanQ
            ?(isReadonly?'未找到匹配分支（只读模式不可新建）':(git?.is_git?'未找到匹配分支，请输入合法分支名后回车新建':'当前目录不是 Git 仓库'))
            :(!git?.is_git&&hasNested
              ?'根目录不是 Git 仓库，请切到「Worktree」选择子仓库'
              :(git?.unborn
                ?(hasNested?'当前为共享工作区（根目录尚无提交记录），可切到「Worktree」切换隔离工作区':'当前为共享工作区（尚无提交记录），暂无可切换分支')
                :'暂无本地分支'));
          rows.push(`<div class="ap-git-pop-empty">${emptyMsg}</div>`);
        }
      }
    }
    listEl.innerHTML=rows.join('');
    listEl.setAttribute('aria-label',curTab==='worktrees'?'嵌套 Worktree 列表':'本地分支列表');
    const inp=pop.querySelector('.ap-git-search-inp');
    if(inp){
      inp.placeholder=curTab==='worktrees'
        ?'搜索 Worktree 目录或分支名…'
        :(createFocus?'输入新分支名后按 Enter 创建…':'搜索或输入新分支名…');
    }
    const newBtn=pop.querySelector('[data-git-pop-new="1"]');
    if(newBtn){
      newBtn.hidden=curTab==='worktrees';
      newBtn.disabled=busy||isReadonly||!git?.is_git;
    }
    const wtHint=pop.querySelector('.ap-git-foot-hint');
    if(wtHint){
      wtHint.hidden=curTab!=='worktrees';
      wtHint.textContent='按最近修改排序';
    }
    const refBtn=pop.querySelector('[data-git-pop-refresh="1"]');
    if(refBtn)refBtn.disabled=busy||loading;
  }

  async function _performSubrepoSelect(subrepoPath){
    if(!_popState||_popState.busy)return;
    const {lineId}=_popState;
    const target=String(subrepoPath||'').trim();
    const prev=getSelectedGitSubrepo(lineId);
    if(target===prev&&_popState.git){
      if(_popState.git.is_git){
        _popState.tab='branches';
        _popState.userPickedTab=true;
        _popState.query='';
        _popState.hiIdx=0;
        const inp=document.querySelector('#apGitBranchPopover .ap-git-search-inp');
        if(inp)inp.value='';
        _renderGitBranchPopoverContent();
      }else{
        closeGitBranchPopover({restoreFocus:true});
      }
      return;
    }
    _popState.busy=true;
    _popState.busyKind='subrepo';
    _popState.error='';
    _renderGitBranchPopoverContent();
    setSelectedGitSubrepo(lineId,target);
    try{
      const fresh=await ensureLineGitStatus(lineId,{includeBranches:true,force:true,subrepo:target});
      if(!fresh){
        throw new Error('无法读取目标 Worktree 状态');
      }
      closeGitBranchPopover({restoreFocus:false});
      if(typeof ctxReviewState!=='undefined'&&ctxReviewState&&ctxReviewState.scope==='working_tree'&&ctxReviewState.line===lineId&&typeof openLineGitDiffReview==='function'){
        openLineGitDiffReview(lineId,{refreshGit:false,subrepo:String(fresh.active_subrepo||'')});
      }
      if(typeof toast==='function'){
        if(fresh.active_subrepo){
          const lbl=fresh.active_subrepo_label||fresh.active_subrepo;
          toast(`已切换 Worktree：${lbl}${fresh.branch?`（${fresh.branch}）`:''}`);
        }else{
          toast('已切回工作区根目录');
        }
      }
    }catch(err){
      setSelectedGitSubrepo(lineId,prev);
      if(_popState){
        _popState.busy=false;
        _popState.busyKind='';
        _popState.error=err?.message||'切换 Worktree 失败';
        _renderGitBranchPopoverContent();
      }
      if(typeof toast==='function')toast(err?.message||'切换 Worktree 失败');
    }
  }

  async function _performBranchCheckout(branchName,create=false){
    if(!_popState||_popState.busy)return;
    const {lineId,git}=_popState;
    const target=String(branchName||'').trim();
    const activeSub=String(git?.active_subrepo||getSelectedGitSubrepo(lineId)||'').trim();
    if(!target)return;
    if(!create&&git?.branch===target&&!git?.detached){
      closeGitBranchPopover({restoreFocus:true});
      return;
    }
    _popState.busy=true;
    _popState.busyKind='branch';
    _popState.error='';
    _renderGitBranchPopoverContent();
    try{
      const payload={line:lineId,branch:target,create:Boolean(create)};
      if(activeSub)payload.subrepo=activeSub;
      const res=await api('/api/line/git/checkout',payload);
      if(res?.git){
        const effSub=String(res.subrepo||res.git.active_subrepo||'').trim();
        _gitCache.set(lineId,{
          data:res.git,
          subrepo:effSub,
          fetchedAt:Date.now(),
          hasBranches:true,
          inflight:null,
          inflightBranches:false,
          inflightSubrepo:effSub,
        });
      }
      if(res?.state&&typeof data!=='undefined'){
        data=res.state;
      }else if(res?.context){
        const lo=_findLineObj(lineId);
        if(lo)lo.context={...(lo.context||{}),...res.context};
      }
      if(typeof ctxLineDetailCache!=='undefined')ctxLineDetailCache.delete(lineId);
      closeGitBranchPopover({restoreFocus:false});
      if(typeof render==='function')render();
      if(res?.git)_syncBranchDom(lineId,res.git);
      if(typeof toast==='function')toast(create?`已新建并切换到分支 ${target}`:`已切换到分支 ${target}`);
    }catch(err){
      if(_popState){
        _popState.busy=false;
        _popState.busyKind='';
        _popState.error=err?.message||'切换分支失败';
        _renderGitBranchPopoverContent();
      }
      if(typeof toast==='function')toast(err?.message||'切换分支失败');
    }
  }

  function openGitBranchPopover(trigger,lineId){
    if(typeof document==='undefined'||!trigger||!lineId)return;
    if(_popState&&_popState.trigger===trigger){
      closeGitBranchPopover({restoreFocus:true});
      return;
    }
    if(typeof closeApPicker==='function')closeApPicker();
    closeGitBranchPopover();
    if(typeof hideApActionTooltip==='function')hideApActionTooltip();
    const activeSub=getSelectedGitSubrepo(lineId);
    const cachedEntry=_gitCache.get(lineId);
    const cached=(cachedEntry&&cachedEntry.subrepo===activeSub)?cachedEntry.data:(cachedEntry?.data||null);
    const lineObj=_findLineObj(lineId);
    const isDark=_isDarkSurface(trigger);
    const pop=document.createElement('div');
    pop.id='apGitBranchPopover';
    pop.className=`ap-popover ap-git-popover ${isDark?'is-dark':'is-light'}`;
    pop.setAttribute('role','dialog');
    pop.setAttribute('aria-label','切换 Git 分支或 Worktree');
    const refIco=(typeof ICONS!=='undefined'&&(ICONS.refresh||ICONS.wrapLines))||'↻';
    const plusIco=(typeof ICONS!=='undefined'&&ICONS.plus)||'+';
    const setIco=(typeof ICONS!=='undefined'&&ICONS.sliders)||'';
    pop.innerHTML=`<div class="ap-git-pop-head">
      <div class="ap-git-pop-head-txt">
        <div class="ap-git-pop-title truncate"></div>
        <div class="ap-git-pop-sub truncate"></div>
      </div>
      <button type="button" class="ap-git-pop-icon-btn" data-git-pop-refresh="1" title="${agentUiText('刷新')} Git ${agentUiText('状态')}" aria-label="${agentUiText('刷新')} Git ${agentUiText('状态')}">${refIco}</button>
    </div>
    <div class="ap-git-pop-tabs" role="tablist" aria-label="切换视图" hidden>
      <button type="button" class="ap-git-tab-btn" role="tab" data-git-pop-tab="worktrees" aria-selected="false">Worktree</button>
      <button type="button" class="ap-git-tab-btn" role="tab" data-git-pop-tab="branches" aria-selected="true">分支</button>
    </div>
    <div class="ap-git-pop-ro" hidden>仅只读模式：可查看分支，切换已锁定</div>
    <div class="ap-git-pop-err" hidden></div>
    <div class="ap-git-pop-search-wrap">
      <input type="text" class="ap-git-search-inp" id="apGitBranchSearch" placeholder="搜索或输入新分支名…" autocomplete="off" spellcheck="false">
    </div>
    <div class="ap-git-pop-list" role="listbox" aria-label="本地分支列表"></div>
    <div class="ap-git-pop-foot">
      <button type="button" class="ap-git-foot-btn" data-git-pop-new="1">${plusIco}<span>新建分支</span></button>
      <span class="ap-git-foot-hint" hidden>按最近修改排序</span>
      ${lineObj?`<button type="button" class="ap-git-foot-btn is-muted" data-git-pop-cfg="${esc(lineId)}">${setIco}<span>项目设置…</span></button>`:''}
    </div>`;

    const host=document.fullscreenElement||document.body;
    host.appendChild(pop);
    trigger.setAttribute('aria-expanded','true');
    trigger.classList.add('is-open');

    const preferWt=Boolean(cached&&Number(cached.nested_count||0)>0&&!cached.active_subrepo&&(cached.unborn||!cached.is_git));
    _popState={
      trigger,
      lineId,
      git:cached,
      tab:preferWt?'worktrees':'branches',
      userPickedTab:false,
      loading:true,
      busy:false,
      busyKind:'',
      error:'',
      query:'',
      createFocus:false,
      hiIdx:0,
    };
    _renderGitBranchPopoverContent();
    _positionGitPopover(pop,trigger);
    const inp=pop.querySelector('.ap-git-search-inp');
    if(inp){
      try{inp.focus({preventScroll:true});}catch{}
    }
    ensureLineGitStatus(lineId,{includeBranches:true,force:true}).then(fresh=>{
      if(!_popState||_popState.lineId!==lineId)return;
      _popState.loading=false;
      if(fresh){
        _popState.git=fresh;
        if(!_popState.userPickedTab&&Number(fresh.nested_count||0)>0&&!fresh.active_subrepo&&(fresh.unborn||!fresh.is_git)){
          _popState.tab='worktrees';
        }
      }
      _renderGitBranchPopoverContent();
      _positionGitPopover(pop,trigger);
    });
  }

  if(typeof document!=='undefined'){
    document.addEventListener('click',e=>{
      const cfgTrigger=e.target.closest?.('[data-git-open-cfg]');
      if(cfgTrigger){
        e.preventDefault();
        e.stopPropagation();
        const lo=_findLineObj(cfgTrigger.dataset.gitOpenCfg);
        if(lo&&typeof openLineModal==='function')openLineModal(lo);
        return;
      }
      const trig=e.target.closest?.('[data-git-branch-trigger="1"]');
      if(trig){
        e.preventDefault();
        e.stopPropagation();
        openGitBranchPopover(trig,trig.dataset.gitLine);
        return;
      }
      const pop=document.getElementById('apGitBranchPopover');
      if(!pop)return;
      if(!pop.contains(e.target)){
        closeGitBranchPopover();
        return;
      }
      const tabBtn=e.target.closest?.('[data-git-pop-tab]');
      if(tabBtn&&_popState&&!_popState.busy){
        e.preventDefault();
        const nextTab=tabBtn.dataset.gitPopTab==='worktrees'?'worktrees':'branches';
        if(_popState.tab!==nextTab){
          _popState.tab=nextTab;
          _popState.userPickedTab=true;
          _popState.query='';
          _popState.hiIdx=0;
          _popState.createFocus=false;
          _popState.error='';
          const inp=pop.querySelector('.ap-git-search-inp');
          if(inp){inp.value='';try{inp.focus({preventScroll:true});}catch{}}
          _renderGitBranchPopoverContent();
          _positionGitPopover(pop,_popState.trigger);
        }
        return;
      }
      const subRow=e.target.closest?.('[data-git-subrepo]');
      if(subRow&&!subRow.disabled){
        e.preventDefault();
        _performSubrepoSelect(subRow.dataset.gitSubrepo||'');
        return;
      }
      const sw=e.target.closest?.('[data-git-switch]');
      if(sw&&!sw.disabled){
        e.preventDefault();
        _performBranchCheckout(sw.dataset.gitSwitch,false);
        return;
      }
      const cr=e.target.closest?.('[data-git-create]');
      if(cr&&!cr.disabled){
        e.preventDefault();
        _performBranchCheckout(cr.dataset.gitCreate,true);
        return;
      }
      if(e.target.closest?.('[data-git-pop-refresh="1"]')){
        e.preventDefault();
        if(!_popState||_popState.busy)return;
        _popState.loading=true;
        _popState.error='';
        _renderGitBranchPopoverContent();
        ensureLineGitStatus(_popState.lineId,{includeBranches:true,force:true}).then(fresh=>{
          if(!_popState)return;
          _popState.loading=false;
          if(fresh)_popState.git=fresh;
          _renderGitBranchPopoverContent();
        });
        return;
      }
      if(e.target.closest?.('[data-git-pop-new="1"]')){
        e.preventDefault();
        if(!_popState||_popState.busy)return;
        const inp=pop.querySelector('.ap-git-search-inp');
        const val=String(inp?.value||'').trim();
        if(val&&_isCreatableBranchName(val)&&!(_popState.git?.branches||[]).some(b=>b.name===val)){
          _performBranchCheckout(val,true);
          return;
        }
        _popState.createFocus=true;
        _renderGitBranchPopoverContent();
        if(inp){inp.focus();inp.select();}
        return;
      }
      const popCfg=e.target.closest?.('[data-git-pop-cfg]');
      if(popCfg){
        e.preventDefault();
        const lid=popCfg.dataset.gitPopCfg;
        closeGitBranchPopover();
        const lo=_findLineObj(lid);
        if(lo&&typeof openLineModal==='function')openLineModal(lo);
      }
    });

    document.addEventListener('input',e=>{
      const inp=e.target.closest?.('#apGitBranchSearch');
      if(!inp||!_popState)return;
      _popState.query=inp.value;
      _popState.hiIdx=0;
      _popState.error='';
      _renderGitBranchPopoverContent();
    });

    document.addEventListener('keydown',e=>{
      if(!_popState)return;
      const pop=document.getElementById('apGitBranchPopover');
      if(!pop)return;
      if(e.key==='Escape'){
        e.preventDefault();
        e.stopPropagation();
        closeGitBranchPopover({restoreFocus:true});
        return;
      }
      if(!pop.contains(e.target))return;
      if(typeof window.isImeEnter==='function'&&window.isImeEnter(e))return;
      const enabledRows=Array.from(pop.querySelectorAll('.ap-git-branch-row:not(:disabled)'));
      if(!enabledRows.length)return;
      if(e.key==='ArrowDown'||e.key==='ArrowUp'){
        e.preventDefault();
        const curIdx=enabledRows.findIndex(r=>r.classList.contains('is-highlighted'));
        const nextPos=e.key==='ArrowDown'
          ?(curIdx<0?0:(curIdx+1)%enabledRows.length)
          :(curIdx<0?enabledRows.length-1:(curIdx-1+enabledRows.length)%enabledRows.length);
        enabledRows.forEach((r,i)=>r.classList.toggle('is-highlighted',i===nextPos));
        _popState.hiIdx=Number(enabledRows[nextPos].dataset.gitIdx||0);
        enabledRows[nextPos].scrollIntoView({block:'nearest'});
        return;
      }
      if(e.key==='Enter'){
        e.preventDefault();
        const targetRow=enabledRows.find(r=>r.classList.contains('is-highlighted'))||enabledRows[0];
        if(targetRow&&targetRow.hasAttribute('data-git-subrepo'))_performSubrepoSelect(targetRow.dataset.gitSubrepo||'');
        else if(targetRow?.dataset.gitSwitch)_performBranchCheckout(targetRow.dataset.gitSwitch,false);
        else if(targetRow?.dataset.gitCreate)_performBranchCheckout(targetRow.dataset.gitCreate,true);
      }
    },true);

    window.addEventListener('resize',()=>{if(_popState)closeGitBranchPopover();});
    window.addEventListener('focus',()=>{
      const nowMs=Date.now();
      if(nowMs-_lastFocusRefreshAt<6000)return;
      _lastFocusRefreshAt=nowMs;
      invalidateLineGitStatus();
    });
  }

  globalThis.renderChatBranchTrigger=renderChatBranchTrigger;
  globalThis.renderChatBranchFootbar=renderChatBranchFootbar;
  globalThis.ensureLineGitStatus=ensureLineGitStatus;
  globalThis.invalidateLineGitStatus=invalidateLineGitStatus;
  globalThis.closeGitBranchPopover=closeGitBranchPopover;
  globalThis.getSelectedGitSubrepo=getSelectedGitSubrepo;
  globalThis.setSelectedGitSubrepo=setSelectedGitSubrepo;
})();
