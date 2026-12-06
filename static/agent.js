'use strict';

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
    label:'目标助手',
    placeholder:'输入想达成的目标…',
    chips:[
      {label:'设定长期目标',text:'设定一个目标：本周完成核心页面体验优化并补齐回归测试'},
      {label:'安排周复盘',text:'每周五下午 5 点汇总本周目标进度'},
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

function formatKbMentionsHtml(rawText, { mode = 'pill' } = {}){
  const text=String(rawText||'');
  const sources=(data?.knowledge_sources||[])
    .filter(s=>s&&String(s.name||'').trim()&&(mode==='pill'||s.enabled))
    .map(s=>String(s.name).trim());
  const uniqueNames=Array.from(new Set(sources)).sort((a,b)=>b.length-a.length);
  const trail=mode==='backdrop'&&text.endsWith('\n')?'\u200b':'';
  if(!text||!uniqueNames.length||!text.includes('@'))return esc(text)+trail;
  const escRe=s=>s.replace(/[.*+?^${}()|[\]\\]/g,'\\$&');
  const re=new RegExp(`@(?:${uniqueNames.map(escRe).join('|')})(?![A-Za-z0-9_])`,'gi');
  const tag=mode==='backdrop'?'mark':'span';
  const cls=mode==='backdrop'?'kb-mention-hl':'kb-mention-pill';
  let out='';
  let last=0;
  let m;
  while((m=re.exec(text))!==null){
    const start=m.index;
    if(start>0&&/[A-Za-z0-9._%+-]/.test(text[start-1]))continue;
    const mention=m[0];
    out+=esc(text.slice(last,start));
    out+=`<${tag} class="${cls}">${esc(mention)}</${tag}>`;
    last=start+mention.length;
  }
  out+=esc(text.slice(last));
  return out+trail;
}

function syncKbMentionBackdrop(el){
  if(!el||!el.matches?.('textarea[data-kb-mention="1"]'))return;
  const wrap=el.closest?.('.kb-mention-wrap');
  const backdrop=wrap?.querySelector?.('.kb-mention-backdrop');
  if(!backdrop)return;
  backdrop.innerHTML=formatKbMentionsHtml(el.value||'',{mode:'backdrop'});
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
    const authLbl=p.auth_state==='ready'?'可接入':(p.auth_state==='needs_auth'?'需授权':(p.auth_state==='error'?'地址异常':'待确认'));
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
        ${button('取消','proposaldismiss',pid,'btn-ghost btn-sm')}
      </div>
    </article>`;
  }

  if(kind==='goal_proposal'){
    if(st==='confirmed'){
      return `<article class="card inline-settled proposal-card"><div class="row">${org(p.line||prop.line)}${pill('✓ 已立项并启动推进','ok')}</div><div class="row"><h3>${esc(p.title||'新目标')}</h3><div class="actions">${prop.result_id?button('打开目标详情','goaldetail',prop.result_id,'btn-ghost btn-sm'):button('前往目标页','page','projects','btn-ghost btn-sm')}</div></div></article>`;
    }
    if(st==='dismissed'){
      return `<div class="inline-retired">${pill('已取消该目标立项提案','muted')}</div>`;
    }
    const ms=Array.isArray(p.milestones)?p.milestones.slice(0,3):[];
    return `<article class="card proposal-card is-goal" data-proposal-id="${esc(pid)}">
      <div class="row"><div class="marks">${org(p.line||prop.line)}${pill('长期目标','run')}<span class="chip">${ms.length} 个里程碑</span></div></div>
      <h3>${esc(p.title||'新建目标')}</h3>
      ${p.summary?`<p class="hint">${esc(p.summary)}</p>`:''}
      ${ms.length?`<ul class="proposal-ms-list">${ms.map((m,i)=>`<li><span class="mono">M${i+1}</span><span>${esc(m.title||'')}</span></li>`).join('')}</ul>`:''}
      <div class="actions">
        ${button('确认立项','proposalconfirm',pid,'primary btn-sm')}
        ${button('取消','proposaldismiss',pid,'btn-ghost btn-sm')}
      </div>
    </article>`;
  }

  if(kind==='schedule_proposal'){
    if(st==='confirmed'){
      return `<article class="card inline-settled proposal-card"><div class="row">${org(p.line||prop.line)}${pill('✓ 已创建定时任务','ok')}<span class="chip">${esc(p.summary||'')}</span></div><div class="row"><h3>${esc(p.title||'定时任务')}</h3><div class="actions">${button('查看定时任务','page','schedules','btn-ghost btn-sm')}</div></div></article>`;
    }
    if(st==='dismissed'){
      return `<div class="inline-retired">${pill('已取消该定时任务提案','muted')}</div>`;
    }
    return `<article class="card proposal-card is-sched" data-proposal-id="${esc(pid)}">
      <div class="row"><div class="marks">${org(p.line||prop.line)}${pill('定时任务','run')}<span class="chip">${esc(p.summary||'每天 09:00')}</span></div></div>
      <h3>${esc(p.title||'定时任务')}</h3>
      ${p.instructions?`<p class="hint">${esc(String(p.instructions).slice(0,180))}</p>`:''}
      <div class="actions">
        ${button('确认创建定时任务','proposalconfirm',pid,'primary btn-sm')}
        ${button('取消','proposaldismiss',pid,'btn-ghost btn-sm')}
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
        ${button('确认执行','proposalconfirm',pid,'primary btn-sm')}
        ${button('取消','proposaldismiss',pid,'btn-ghost btn-sm')}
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
          <span class="ctx-agent-thread-meta">${esc(preset.label)}</span>
          <div class="ctx-agent-thread-acts">
            ${thread?.id?`<button type="button" class="btn-ghost btn-sm" data-cmd="ctxagentopen" data-key="${esc(ctx)}">在会话中打开 ›</button>`:''}
            <button type="button" class="btn-ghost btn-sm" data-cmd="ctxagentnew" data-key="${esc(ctx)}">新对话</button>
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
    ?`<div class="ctx-agent-chips">${preset.chips.map(ch=>`<button type="button" class="ctx-agent-chip" data-cmd="ctxagentchip" data-key="${esc(ctx)}" data-prompt="${esc(ch.text)}">${esc(ch.label)}</button>`).join('')}</div>`
    :'';
  const boundKbHtml=renderBoundKbChips({lineId:line||'',threadId:thread?.id||''});
  return `<section class="ctx-agent-dock ${isOpen?'is-conversing':''}" data-ctx-agent-dock="${esc(ctx)}" aria-label="${esc(preset.label)}">
    ${streamHtml}
    <div class="ctx-agent-composer-wrap">
      <div class="ctx-agent-composer-inner">
        ${boundKbHtml}
        ${chipsHtml}
        <form class="composer-box ctx-agent-form" data-ctx-page="${esc(ctx)}">
          <div class="kb-mention-wrap">
            <div class="kb-mention-backdrop" aria-hidden="true">${formatKbMentionsHtml(draft,{mode:'backdrop'})}</div>
            <textarea id="ctxAgentInput_${esc(ctx)}" class="ctx-agent-input" name="message" rows="1" data-kb-mention="1" placeholder="${esc(preset.placeholder)}" aria-label="${esc(preset.label)}" ${isSending?'disabled':''}>${esc(draft)}</textarea>
          </div>
          <div class="composer-bar">
            <div class="composer-meta"></div>
            <div class="composer-actions">
              <button type="submit" class="composer-send-btn" aria-label="发送" ${isSending?'disabled':''}>${ICONS.send}</button>
            </div>
          </div>
        </form>
      </div>
    </div>
  </section>`;
}

function renderInlineCard(card){
  if(!card||!card.kind)return '';
  if(['knowledge_proposal','goal_proposal','schedule_proposal','mcp_tool_proposal'].includes(card.kind)){
    return renderProposalCard(card.kind,card.id);
  }
  if(card.kind==='candidate'){
    const c=data.candidates.find(x=>x.id===card.id);
    if(c)return `<div class="inline-card-wrap" data-inline-candidate="${esc(c.id)}">${focusCard(c)}</div>`;
    const t=data.tasks.find(x=>x.id===card.id);
    if(t){
      const tone=t.status==='done'?'ok':t.status==='blocked'?'warn':'run';
      const doneLbl='已交付';
      return `<article class="card inline-settled"><div class="row">${org(t.line)}${pill(t.status==='done'?doneLbl:'✓ 已确认并派工',tone)}</div><div class="row"><h3>${esc(t.title)}</h3><div class="actions">${button(t.status==='done'?'查看详情':'查看进度','session','task:'+t.id,'btn-ghost')}${button('右栏查看','canvas',t.id,'desktop-only textlink')}</div></div></article>`;
    }
    return `<div class="inline-retired">${pill('该候选已忽略或已更新','muted')}</div>`;
  }
  if(card.kind==='exception'||card.kind==='task'||card.kind==='deliverable'){
    const t=data.tasks.find(x=>x.id===card.id);
    if(!t)return '';
    if(t.status==='done'||card.kind==='deliverable'){
      return `<article class="focus-stage inline-deliverable"><div class="row">${org(t.line)}${pill('已交付','ok')}</div><h3>${esc(t.title)}</h3><p class="hint">已归档至当前组织线工作台，附带完整过程记录与 SHA-256 凭证。</p><div class="actions">${button('右栏预览','canvas',t.id,'desktop-only')}${button('查看详情','session','task:'+t.id,'primary')}</div></article>`;
    }
    const exc=t.status==='blocked';
    const steps=typeof taskPhases==='function'?taskPhases(t):(data.flows[t.flow]||[]);
    return `<article class="focus-stage inline-task"><div class="row">${org(t.line)}${pill(statuses[t.status]||t.status,exc?'warn':'run')}</div><h3>${esc(t.title)}</h3>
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
    const ctxParsed=typeof parseComposerCtxFromText==='function'?parseComposerCtxFromText(parsed.cleanText):{cleanText:parsed.cleanText,folders:[],browsers:[]};
    const ctxHtml=typeof renderCfContextCardsHtml==='function'?renderCfContextCardsHtml(ctxParsed.folders,ctxParsed.browsers):'';
    const visibleText=(typeof isAutoAttachmentPlaceholder==='function'&&isAutoAttachmentPlaceholder(ctxParsed.cleanText,userAtts))?'':ctxParsed.cleanText;
    const bubbleHtml=visibleText?`<div class="msg-bubble-user">${formatKbMentionsHtml(visibleText,{mode:'pill'})}</div>`:'';
    return `<div class="msg-row msg-user" data-turn-anchor="chat-u-${idx}">${attHtml}${ctxHtml}${annHtml}${bubbleHtml}</div>`;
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
        :`<details class="tool-trace"><summary>已调用 ${tools.length} 项工作台工具</summary><div class="trace-list">${tools.map(t=>`<div class="trace-row"><span class="trace-sum">${esc(t.summary||t.name||'完成')}</span></div>`).join('')}</div></details>`)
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
  return `<article class="msg-row msg-assistant a2ui-turn-flow">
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
      <div><div class="marks">${org(t.line)} ${pill(statuses[t.status]||t.status,delivery?'ok':exc?'warn':'run')}</div><h3>${esc(t.title)}</h3></div>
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
      ${button('收起','closecanvas','','btn-ghost')}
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
      <button type="button" class="sched-inline-open" data-cmd="schededit" data-key="${esc(s.id)}">打开</button>
    </article>`;
  }).join('')}</div>`;
}

function agentHeroMarkSvg(){
  if(typeof ICONS!=='undefined'&&ICONS.logo)return ICONS.logo;
  return `<svg width="16" height="16" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path fill-rule="evenodd" d="M3.8 6.2H7.9C8.6 6.2 9.2 6.6 9.5 7.2L12.4 13.7L15.4 9.2V4.5C15.4 3.4 16.5 2.8 17.4 3.4L21.3 6.1C21.9 6.5 22.1 7.3 21.8 8.0L16.0 19.8C15.6 20.5 14.9 21.0 14.1 21.0H9.7C8.9 21.0 8.2 20.5 7.8 19.8L2.3 8.4C1.8 7.3 2.6 6.2 3.8 6.2ZM21.5 7.2L15.7 9.6L9.7 20.5L16.2 10.6Z"/></svg>`;
}

function agentView(){
  const g=groups();
  const ac=data.agent_core||{};
  const thread=activeThread||{title:(typeof tr==='function'?tr('sidebar.newSessionShort',{},'新会话'):'新会话'),line:line,model:ac.default_model||'deepseek-chat',execAgent:'auto',execMode:'turbo',execEnv:'local',messages:[]};
  const msgs=thread.messages||[];
  const isDraftNew=Boolean(thread.isDraft||!thread.id);
  const draftAgent=thread.execAgent||'auto';
  const draftMode=thread.execMode||'turbo';
  const draftEnv=thread.execEnv||'local';
  const isBlank=!isChatSending&&msgs.length===0;
  const rtLabel=typeof agentBadgeLabel==='function'?agentBadgeLabel():'Agent';
  const curLine=(thread.line!==undefined&&thread.line!==null)?String(thread.line):String(line||'');
  const activeLineObj=curLine?(data.lines||[]).find(l=>l.id===curLine):null;
  const liveExtra=isBlank?'':liveWelcomeCards(g,msgs);
  const scheds=scoped(data.schedules||[]).filter(s=>s.status==='active');
  const starterRows=[
    g.blocked.length
      ?{icon:ICONS.alert,label:`排查当前 ${g.blocked.length} 项例外停靠任务`,cmd:'prompt',key:'排查例外停靠任务'}
      :(g.candidates.length
        ?{icon:ICONS.inbox,label:`梳理当前 ${g.candidates.length} 项待确认事项与周报线索`,cmd:'prompt',key:'梳理待确认与周报线索'}
        :{icon:ICONS.spark,label:'梳理当前工作台进展与最新交付',cmd:'prompt',key:'梳理当前工作台进展与最新交付'}),
    scheds.length
      ?{icon:ICONS.calendarCheck,label:`查看定时任务：${scheds[0].title}`,cmd:'schedopen',key:scheds[0].id}
      :{icon:ICONS.calendarCheck,label:'新建定时任务，按周期自动执行',cmd:'schednew',key:''},
    {icon:ICONS.cpu,label:'核对本机 Agent 引擎与工作台状态',cmd:'prompt',key:'核对本机 Agent 引擎与工作台状态'},
  ];
  const models=(ac.models&&ac.models.length?ac.models:['deepseek-chat','deepseek-reasoner']);
  const curModel=models.includes(thread.model)?thread.model:(ac.default_model||models[0]||'deepseek-chat');
  const avail=typeof engineAvailability==='function'?engineAvailability():{};
  const layout=typeof activeOfficeLayout==='function'?activeOfficeLayout():{profiles:{}};
  const rMeta=typeof routingAutoSummary==='function'?routingAutoSummary():{effective:false,summary:'',shortBadge:''};
  const cu=typeof computerUseCaps==='function'?computerUseCaps():{enabled:false};
  const modelEntries=typeof enabledModelAgentEntries==='function'?enabledModelAgentEntries():[];
  const heroTitle=typeof tr==='function'?tr('agent.heroTitle',{},'你好，接下来推进什么？'):'你好，接下来推进什么？';
  const localHostLabel=typeof tr==='function'?tr('agent.localHost',{},'本机电脑'):'本机电脑';
  const noProjectLabel=typeof tr==='function'?tr('agent.noProject',{},'不关联项目'):'不关联项目';
  const newProjectLabel=typeof tr==='function'?tr('agent.newProject',{},'新建或导入项目'):'新建或导入项目';
  const inputPh=typeof tr==='function'?tr('agent.inputPlaceholder',{},'直接描述你想交办的任务、粘贴反馈，或选择 Agent 开始执行…'):'直接描述你想交办的任务、粘贴反馈，或选择 Agent 开始执行…';

  const envPickerOpts=[
    {value:'local',label:localHostLabel,shortLabel:localHostLabel,desc:'在这台电脑上直接运行本机 Agent 与工具',icon:'laptop',selected:draftEnv==='local'},
    {value:'computer_use',label:'桌面与专属浏览器',shortLabel:'桌面与浏览器',desc:cu.enabled?'授权通过 Cua 与隔离 Chrome 窗口执行':'未启用电脑操控，请在设置检查驱动',icon:'globe',badge:cu.enabled?'就绪':'未就绪',disabled:!cu.enabled,selected:draftEnv==='computer_use'},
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
    {value:'auto',label:rMeta.effective?`自动调度 · ${rMeta.summary}`:'自动调度 (Auto)',shortLabel:rMeta.effective?`自动 · ${rMeta.shortBadge}`:'自动调度',badge:rMeta.effective?'角色分工':'推荐',badgeTone:'accent',icon:'spark',selected:draftAgent==='auto'},
    {value:'antigravity',label:`${layout.profiles?.antigravity?.alias||'Antigravity'}${avail.antigravity?'':' (未配置)'}`,shortLabel:layout.profiles?.antigravity?.alias||'Antigravity',badge:avail.antigravity?'':'未配置',dot:avail.antigravity?'ok':'off',selected:draftAgent==='antigravity',disabled:!avail.antigravity},
    {value:'codex',label:`${layout.profiles?.codex?.alias||'Codex'}${avail.codex?'':' (未配置)'}`,shortLabel:layout.profiles?.codex?.alias||'Codex',badge:avail.codex?'':'未配置',dot:avail.codex?'ok':'off',selected:draftAgent==='codex',disabled:!avail.codex},
    {value:'claude',label:`${layout.profiles?.claude?.alias||'Claude Code'}${avail.claude?'':' (未配置)'}`,shortLabel:layout.profiles?.claude?.alias||'Claude Code',badge:avail.claude?'':'未配置',dot:avail.claude?'ok':'off',selected:draftAgent==='claude',disabled:!avail.claude},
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

  const latestCardIdx=new Map();
  msgs.forEach((m,i)=>{
    for(const c of (m.cards||[]))if(c?.kind)latestCardIdx.set(c.kind+':'+(c.id||''),i);
  });
  const hasCtxStats=g.candidates.length>0||g.blocked.length>0;
  const skin=(typeof currentBubbleSkin==='function')?currentBubbleSkin():'auto';
  const agentTurnItems=isBlank?[]:msgs.reduce((acc,m,i)=>{
    if(m&&m.role==='user')acc.push({id:`chat-u-${i}`,text:String(m.content||''),at:Number(m.created||0),kind:''});
    return acc;
  },[]);
  const resolvedExec=(typeof resolveThreadExecState==='function')
    ?resolveThreadExecState(thread,ac,isDraftNew)
    :{
      agent:isDraftNew?(thread.execAgent||'auto'):(thread.execAgent||thread.exec_agent||(ac.active_provider?('model:'+ac.active_provider):'chat')),
      params:isDraftNew?normalizeClientModelParams(thread.execParams):normalizeClientModelParams(thread.execParams||thread.exec_params),
    };
  const curExecAgent=resolvedExec.agent;
  const curExecParams=resolvedExec.params;
  const willDispatchTask=curExecAgent!=='chat'&&(isDraftNew||!curExecAgent.startsWith('model:'));
  const execSelectorHtml=(typeof renderExecCascadePicker==='function')
    ?renderExecCascadePicker({
      id:'agentExecAgent',name:'agent',scope:'agent',
      agentId:curExecAgent,modelParams:curExecParams,
      threadId:isDraftNew?'':(thread.id||''),
      disabled:isChatSending,
      includeChat:false,includeLocal:isDraftNew,useLogos:true,
      extraClass:'select-pill-inline select-pill-ghost select-pill-exec',
      btnClass:'composer-picker-btn composer-ghost-picker',
    })
    :richPicker({id:'agentExecAgent',name:'agent',title:'执行 Agent',ariaLabel:'选择执行 Agent',layout:'compact',extraClass:'select-pill-inline select-pill-ghost',btnClass:'composer-picker-btn composer-ghost-picker',disabled:isChatSending,options:execAgentOpts});
  return `<header class="topbar agent-topbar mobile-only">
    <div class="topbar-left">
      <button type="button" class="icon-btn mobile-only mc-drawer-btn" data-cmd="mopendrawer" title="菜单" aria-label="打开菜单">${ICONS.mcMenu}</button>
      ${thread.archived_at?pill('已归档','muted'):''}
      <h1 class="topbar-title truncate">${esc(thread.title||'Agent 工作台')}</h1>
    </div>
    <div class="topbar-right">
      ${button('＋ 表单交办','new','','primary btn-sm')}
    </div>
  </header>
    <div class="agent-workspace skin-${esc(skin)} ${canvasTask?'canvas-open':''}">
      <section class="agent-stage ${isBlank?'is-blank':''}">
        <div class="chat-scroll" id="chatScroll">
          <div class="chat-stream">
            ${isBlank
              ?`<div class="agent-hero">
                  <div class="agent-hero-mark">${agentHeroMarkSvg()}</div>
                  <h2 class="agent-hero-title">${esc(heroTitle)}</h2>
                </div>`
              :`${msgs.map((m,i)=>renderMessage(m,i,latestCardIdx,msgs)).join('')}
                ${(!isDraftNew&&thread.id)?renderSessionSchedulesStrip('thread',thread.id):''}
                ${liveExtra?`<section class="live-pinned"><div class="section-row-head"><h2>当前工作台待办卡</h2><small>实时状态 · 须本人按钮确认</small></div><div class="inline-cards">${liveExtra}</div></section>`:''}
                ${isChatSending?`<div class="msg-row msg-assistant msg-typing a2ui-turn-flow"><div class="a2ui-tool-row is-static is-running"><span class="a2ui-tool-sum">${typeof A2UI_LIVE_CODE_GLYPH==='string'?A2UI_LIVE_CODE_GLYPH:'<span class="a2ui-live-spinner" aria-hidden="true"></span>'}<span class="a2ui-tool-text is-shimmer">正在核对工作台上下文并组织回复…</span></span></div></div>`:''}`}
          </div>
        </div>
        ${typeof renderTurnDotRail==='function'?renderTurnDotRail(agentTurnItems,'chatScroll'):''}
        <footer class="composer-dock">
          <div class="composer-inner">
            ${isBlank?`<div class="agent-starters" aria-label="快捷起点">${starterRows.map(s=>`<button type="button" class="agent-starter-row" data-cmd="${esc(s.cmd)}" data-key="${esc(s.key)}"><span class="agent-starter-ico">${s.icon}</span><span class="agent-starter-label truncate">${esc(s.label)}</span></button>`).join('')}</div>`:''}
            <div class="composer-shell">
              <div class="composer-context-bar">
                <div class="composer-ctx-left">
                  ${(willDispatchTask&&curExecAgent!=='local')
                    ?richPicker({id:'agentEnv',name:'env',title:'运行环境',ariaLabel:'切换运行环境',layout:'detailed',extraClass:'select-pill-ctx',btnClass:'composer-ctx-picker',disabled:isChatSending,options:envPickerOpts})
                    :`<span class="composer-ctx-item is-host">${ICONS.laptop}<span>${esc(localHostLabel)}</span></span>`}
                  ${richPicker({
                    id:'agentLine',name:'line',title:'关联项目',ariaLabel:'切换项目上下文',layout:'compact',
                    extraClass:'select-pill-ctx',btnClass:'composer-ctx-picker',disabled:isChatSending,
                    options:linePickerOpts
                  })}
                  ${gitPickerOpts.length
                    ?richPicker({id:'agentGitMode',name:'git_mode',title:activeLineObj.name,ariaLabel:'切换项目分支与隔离模式',layout:'detailed',extraClass:'select-pill-ctx',btnClass:'composer-ctx-picker',disabled:isChatSending,options:gitPickerOpts})
                    :''}
                  ${renderBoundKbChips({lineId:curLine,threadId:isDraftNew?'':(thread.id||''),inline:true})}
                </div>
                ${hasCtxStats?`<div class="composer-ctx-right desktop-only">
                  ${g.candidates.length?`<button type="button" class="composer-ctx-stat" data-cmd="summon" data-key="candidates"><i></i><span>待确认 ${g.candidates.length}</span></button>`:''}
                  ${g.blocked.length?`<button type="button" class="composer-ctx-stat is-warn" data-cmd="summon" data-key="blocked"><i></i><span>例外 ${g.blocked.length}</span></button>`:''}
                </div>`:''}
              </div>
              <form id="agentForm" class="composer-box">
                ${typeof renderComposerAttStrip==='function'?renderComposerAttStrip('agent',{showVisionHint:willDispatchTask&&curExecAgent==='auto'&&avail.antigravity}):''}
                <div class="kb-mention-wrap">
                  <div class="kb-mention-backdrop" aria-hidden="true">${formatKbMentionsHtml(isDraftNew?String(thread.draftText||''):'',{mode:'backdrop'})}</div>
                  <textarea id="agentInput" name="message" rows="2" data-slash-input="1" data-kb-mention="1" data-draft-scope="${esc(isDraftNew?('draft:'+(thread.line||'__global__')):('thread:'+(thread.id||'')))}" placeholder="${esc(inputPh)}" aria-label="向 Veeco 对话交办">${esc(isDraftNew?String(thread.draftText||''):'')}</textarea>
                </div>
                <div class="composer-bar">
                  <div class="composer-meta">
                    <input id="agentImageFile" type="file" accept="${esc(typeof CHAT_FILE_ACCEPT==='string'?CHAT_FILE_ACCEPT:'image/*')}" multiple hidden>
                    <button type="button" class="composer-plus-btn" data-cmd="agentplus" data-tip="添加上下文与更多操作" data-tip-pos="top" aria-label="添加上下文" aria-haspopup="menu" aria-expanded="false">${ICONS.plus}</button>
                    ${execSelectorHtml}
                  </div>
                  <div class="composer-actions">
                    ${willDispatchTask
                      ?richPicker({id:'agentExecMode',name:'exec_mode',title:'审批模式',ariaLabel:'审批模式',layout:'detailed',align:'right',extraClass:`select-pill-inline select-pill-ghost select-pill-mode mode-${esc(draftMode)}`,btnClass:`composer-picker-btn composer-ghost-picker mode-${esc(draftMode)}`,disabled:isChatSending,options:officeModeOptions(cu.enabled,true,draftMode)})
                      :''}
                    ${isChatSending
                      ?`<button type="button" id="agentStop" class="composer-stop-btn" data-cmd="stopchat" data-tip="停止回复" data-tip-pos="top" aria-label="停止回复">${ICONS.stop}</button>`
                      :`<button type="submit" id="agentSend" class="composer-send-btn" ${typeof chatComposerAtts!=='undefined'&&chatComposerAtts.agent?.uploading?'disabled':''} aria-label="${willDispatchTask?'派发执行任务':'发送对话'}" data-tip="${willDispatchTask?'派发任务 (Enter)':'发送对话 (Enter)'}" data-tip-pos="top">${ICONS.send}</button>`}
                  </div>
                </div>
              </form>
            </div>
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
            (canDisable?`<button type="button" class="btn-sm subtle" data-cmd="disabletip" data-key="${esc(it.id)}">停用</button>`:'')+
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
    return `<div class="session-shell skin-${esc(skin)}"><header class="topbar session-topbar mobile-only">
      <div class="topbar-left">
        <button type="button" class="icon-btn mobile-only mc-circle-btn" data-cmd="mback" title="返回" aria-label="返回">${ICONS.back}</button>
        <div class="mc-ses-titlebox mobile-only">
          <h1 class="topbar-title truncate">${esc(candidate.title)}</h1>
          <div class="mc-ses-sub truncate">${esc(lineName(candidate.line))} · ${esc(termAddr)} · 待确认</div>
        </div>
      </div>
      <div class="topbar-right">
        <div class="mc-ses-pill mobile-only">
          <button type="button" class="mc-ses-pill-btn" data-cmd="mopencompose" title="新建任务" aria-label="新建任务">${ICONS.compose}</button>
          <button type="button" class="mc-ses-pill-btn" data-cmd="msessionmenu" data-key="${esc(candidate.id)}" title="更多操作" aria-label="更多操作">${ICONS.moreDots}</button>
        </div>
      </div>
    </header>
    <div class="session-workspace">
      <div class="session-scroll" id="sessionScroll">
        <div class="session-stream">
          ${atts?`<div class="session-att-card"><strong>附带图片材料</strong>${atts}</div>`:''}
          ${focusCard(candidate)}
        </div>
      </div>
    </div></div>`;
  }

  if(!live){
    return `<div class="session-shell skin-${esc(skin)}"><header class="topbar session-topbar mobile-only"><div class="topbar-left"><button type="button" class="icon-btn mobile-only mc-circle-btn" data-cmd="mback" title="返回" aria-label="返回">${ICONS.back}</button><div class="mc-ses-titlebox mobile-only"><h1 class="topbar-title truncate">任务会话</h1></div></div></header>`+
      `<div class="session-workspace"><div class="session-scroll"><div class="session-stream">${empty('该任务或会话已更新或移出当前队列','可以返回像素办公室查看最新调度，或开启新的对话。',button('返回像素办公室','mode','office','primary'))}</div></div></div></div>`;
  }

  const rawDetail=sessionTaskDetail?.id===live.id?sessionTaskDetail:null;
  if(typeof isTaskDetailStale==='function'?isTaskDetailStale(rawDetail,live):(!rawDetail||rawDetail.revision!==live.revision)){
    fetchSessionTaskDetail(live.id);
  }
  const detail=rawDetail;
  const t=detail?{...detail,...live}:live;
  editingTask=t;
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
        ${u?renderCfUserTurn(u.text||'',u.attachments||[],execModeChip(u.exec_mode)?`<div class="cf-meta-right">${execModeChip(u.exec_mode)}</div>`:'',u.quotes||[]):''}
        ${a?`<div class="cf-agent is-prior a2ui-turn-flow" data-turn-round="${rno}">
          ${priorPart.leadHtml}
          <div class="cf-prose reading">${renderOfficeRichText(t.flow,priorPart.finalText)}</div>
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
  const cleanLatestText=typeof stripSystemContextFooter==='function'
    ?stripSystemContextFooter(latestUser?.text||t.body||t.title||'')
    :String(latestUser?.text||t.body||t.title||'');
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
  const userPromptCard=`<div class="cf-round-cur" data-cf-latest="1" data-turn-anchor="${esc(curAnchorId)}" data-turn-round="${curRoundNo}">${renderCfUserTurn(latestUser?.text||t.body||t.title,latestAtts,
    runMetaChips?`<div class="cf-meta-right">${runMetaChips}</div>`:'',latestUser?.quotes||[]
  )}</div>`;

  const engineWarn=!engOk&&!['done','running','publishing'].includes(t.status)
    ?`<div class="warn-box"><strong>${eng==='deepseek'?'纯文本 DeepSeek 执行器已禁用':'当前节点暂不可用：'+esc(profAlias)}</strong><p class="hint">${eng==='deepseek'?'默认由具备本机环境的 Codex / Antigravity 承接任务；如需单独启用，请在启动环境设置 APLIOT_ENABLE_DEEPSEEK_WORKER=1。':eng==='grokbot'?'请配置 APLIOT_GROKBOT_ADAPTER 或 APLIOT_GROK_ROUTINES 后重启服务，或切换可用引擎。':'请前往「设置 → 本机 Agent」完成登录/修复，或在下方切换其他可用 Agent。'}</p><div>${button('前往本机 Agent 设置','opensettings','set-sec-ai','btn-sm')}</div></div>`
    :'';
  const ctxMeterHtml=typeof renderContextMeterPill==='function'?renderContextMeterPill(t,detail):'';

  const curArtOpts=userTurns.length?{round:Number(latestUser?.round||1),userTurns}:{};
  let streamBody='';
  if(hasDelivery){
    const isQuick=typeof isQuickTaskDelivery==='function'?isQuickTaskDelivery(t,steps):(t.flow==='quick');
    const bodyContent=detail.delivery.body;
    const curAsk=(roundCount>1||forkOrigin)?(latestUser?.text||t.body||t.title):t.title;
    const rawPromptText=(latestUser?.text||t.body||t.title||'').trim();
    const needPromptDetails=rawPromptText!==String(curAsk||'').trim()||Boolean(customCriteria)||hasExtDest;
    const promptMetaChips=[
      execModeChip(t.exec_mode),
      customCriteria?`<span class="chip">验收：${esc(customCriteria)}</span>`:'',
      hasExtDest?`<span class="chip">交付：${esc(destLabel)}</span>`:'',
    ].filter(Boolean).join('');
    const promptMeta=needPromptDetails
      ?`<details class="session-prompt-more cf-trace cf-trace-right"><summary>原文与验收标准 ›</summary>
        <div class="cf-trace-body">
          <pre class="theater-raw">${esc(latestUser?.text||t.body||t.title)}</pre>
          ${promptMetaChips?`<div class="theater-meta-chips">${promptMetaChips}</div>`:''}
        </div>
      </details>`
      :'';
    const promptStrip=`<div class="cf-round-cur" data-cf-latest="1" data-turn-anchor="${esc(curAnchorId)}" data-turn-round="${curRoundNo}">${renderCfUserTurn(curAsk,latestAtts,promptMeta,latestUser?.quotes||[])}</div>`;
    const latestRoundAt=Number(latestUser?.at||0);
    let supIdx=0;
    const curRoundSupplementsHtml=(detail?.events||[]).filter(ev=>{
      const bodyStr=String(ev.body||'');
      const evTs=Number(ev.created||0);
      return ev.kind==='material'&&!bodyStr.startsWith('验收返工：')&&!bodyStr.startsWith('【用户已批准执行方案】')&&(userTurns.length<=1||evTs>=latestRoundAt);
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
    const traceMetaInline=`<div class="cf-trace-line is-inline-meta">${engIcon}<span>${esc(profAlias)}</span>${(!isQuick&&hasExtDest)?` · ${esc(destLabel)}`:''} · ${time(detail.delivery.created)}</div>`;
    const actionsRow=`<div class="session-msg-actions" aria-label="消息操作">
          <button type="button" class="icon-btn" data-cmd="copy" data-key="${esc(t.id)}" data-tip="复制正文" data-tip-pos="top" aria-label="复制正文">${ICONS.copy}</button>
          <button type="button" class="icon-btn" data-cmd="quoteturn" data-key="${esc(t.id)}:${curRoundNo}:assistant" data-tip="引用此轮继续追问" data-tip-pos="top" aria-label="引用此轮">${ICONS.quoteReply}</button>
          <button type="button" class="icon-btn" data-cmd="feedback" data-key="${esc(t.id)}" data-tip="记录使用反馈" data-tip-pos="top" aria-label="记录使用反馈">${ICONS.feedback}</button>
          <button type="button" class="icon-btn" data-cmd="msgmoremenu" data-key="${esc(t.id)}:${curRoundNo}" data-tip="更多操作" data-tip-pos="top" aria-label="更多操作" aria-haspopup="menu" aria-expanded="false">${ICONS.moreDots}</button>
        </div>`;
    const answerFooterHtml=`<div class="session-answer-footer"><div class="session-footer-left">${actionsRow}${traceMetaInline}</div>${ctxMeterHtml}</div>`;
    const todoCardHtml=typeof renderTaskTodolistCard==='function'?renderTaskTodolistCard(t,detail):'';
    if(isQuick){
      streamBody=`<div class="session-stream">
      ${forkOriginHtml}
      ${priorThreadHtml}
      ${promptStrip}
      ${curRoundSupplementsHtml}
      <div class="cf-agent a2ui-turn-flow" data-turn-round="${curRoundNo}">
        ${todoCardHtml}
        ${curTurnPart.leadHtml}
        <article class="theater-msg is-delivery">
          <div class="theater-msg-body reading">${renderOfficeRichText(t.flow,finalDelivText)}</div>
        </article>
        ${curTurnPart.tailCardsHtml}
        ${renderArtifactStrip(t,detail,curArtOpts)}
        ${typeof renderTurnChangesCard==='function'?renderTurnChangesCard(t,detail,curArtOpts):''}
        ${answerFooterHtml}
      </div>
      ${renderSessionSchedulesStrip('task',t.id)}
    </div>`;
    }else{
      const planCardHtml=typeof renderPlanConfirmCard==='function'?renderPlanConfirmCard(t,detail):'';
      streamBody=`<div class="session-stream">
      ${forkOriginHtml}
      ${priorThreadHtml}
      ${promptStrip}
      ${curRoundSupplementsHtml}
      <div class="cf-agent a2ui-turn-flow" data-turn-round="${curRoundNo}">
        ${planCardHtml}
        ${todoCardHtml}
        ${curTurnPart.leadHtml}
        ${finalDelivText?`<article class="theater-msg is-delivery">
          <div class="theater-msg-body reading">${renderOfficeRichText(t.flow,finalDelivText)}</div>
        </article>`:''}
        ${curTurnPart.tailCardsHtml}
        ${renderArtifactStrip(t,detail,curArtOpts)}
        ${typeof renderTurnChangesCard==='function'?renderTurnChangesCard(t,detail,curArtOpts):''}
        ${renderCollabStrip(t,detail)}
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
      if(ev.kind==='material'&&!bodyStr.startsWith('验收返工：')&&!bodyStr.startsWith('【用户已批准执行方案】')&&(userTurns.length<=1||evTs>=latestRoundAt)){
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
    const inlineWorkHtml=(!hasDelivery&&!hideWorkForPlanConfirm)
      ?`<div class="cf-agent a2ui-turn-flow">${todoCardHtml}${renderInlineWorkStream(t,detail,{engOk,verifyReceipt,profAlias,steps,showEvents:true,hasInterleavedLive:hasLiveStream})}${liveDraftHtml}${stageDraftFoldHtml}</div>`
      :(todoCardHtml&&!hideWorkForPlanConfirm?`<div class="cf-agent a2ui-turn-flow">${todoCardHtml}${stageDraftFoldHtml}</div>`:(stageDraftFoldHtml?`<div class="cf-agent a2ui-turn-flow">${stageDraftFoldHtml}</div>`:''));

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

    streamBody=`<div class="session-stream">
      ${forkOriginHtml}
      ${priorThreadHtml}
      ${userPromptCard}
      ${engineWarn}
      ${convoItems.map(x=>x.html).join('')}
      ${planCardHtml?`<div class="cf-agent">${planCardHtml}</div>`:''}
      ${qaCardHtml?`<div class="cf-agent">${qaCardHtml}</div>`:''}
      ${tailInlineWorkHtml}
      ${artifactStripHtml}
      ${turnChangesHtml}
      ${collabStripHtml}
      ${renderSessionSchedulesStrip('task',t.id)}
      ${eventsHtml}
      ${ctxMeterHtml?`<div class="session-answer-footer is-live">${ctxMeterHtml}</div>`:''}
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
  const activeCfgAgent=savedTaskAgent;
  const activeCfgParams=(typeof normalizeClientModelParams==='function')?normalizeClientModelParams(t.model_params):{};
  const followupExecHtml=(typeof renderExecCascadePicker==='function')
    ?renderExecCascadePicker({
      id:'sessionFollowupAgent',scope:'followup',taskId:t.id,
      agentId:curFollowAgent,modelParams:curFollowParams,
      disabled:sessionFollowupBusy,useLogos:true,
      extraClass:'select-pill-inline select-pill-ghost select-pill-exec',
      btnClass:'composer-picker-btn composer-ghost-picker',
    })
    :'';
  const activeExecHtml=(t.flow!=='archive'&&typeof renderExecCascadePicker==='function')
    ?renderExecCascadePicker({
      id:'sessionActiveAgent',scope:'session-active',taskId:t.id,
      agentId:activeCfgAgent,modelParams:activeCfgParams,
      disabled:t.status==='publishing',useLogos:true,
      extraClass:'select-pill-inline select-pill-ghost select-pill-exec',
      btnClass:'composer-picker-btn composer-ghost-picker',
    })
    :'';

  const isMob=(typeof isMobileViewport==='function'&&isMobileViewport());
  const termAddr=typeof terminalDisplayAddr==='function'?terminalDisplayAddr():'本机终端';
  const defaultFollowupPh=isMob?`在 ${termAddr} 上工作`:'基于此结果继续追问、补充要求或下发下一步任务（Enter 下发，Shift+Enter 换行）…';
  const followupHint=(typeof resolveFollowupPlaceholder==='function')
    ?resolveFollowupPlaceholder(t,detail,{isMobile:isMob,defaultPlaceholder:defaultFollowupPh})
    :{placeholder:defaultFollowupPh,suggestion:'',fp:'',source:''};
  const followupPh=followupHint.placeholder||defaultFollowupPh;
  const composePh=isMob
    ?(canResume?'补充说明，或直接点发送恢复执行':`在 ${termAddr} 上工作`)
    :(canResume
      ?'补充说明后发送，或留空直接点发送 / 按 Enter 恢复执行…'
      :(['running','remote','queued','publishing'].includes(t.status)
        ?'补充要求立即插话（Enter 立即转向，/queue 排队接续，/steer 显式插话）…'
        :'直接补充参数、城市、背景材料或修订要求（Enter 发送，Shift+Enter 换行）…'));

  const canStop=['running','queued','remote'].includes(t.status)&&(!detail?.release||detail.release.state==='ready');
  const queueBarHtml=typeof renderTaskQueueBar==='function'?renderTaskQueueBar(t,detail):'';
  const boundTaskKbHtml=renderBoundKbChips({lineId:t.line||'',taskId:t.id||''});
  const followAttBucket=typeof getComposerAttBucket==='function'?getComposerAttBucket('followup',t.id):{items:[],uploading:false};
  const supAttBucket=typeof getComposerAttBucket==='function'?getComposerAttBucket('supplement',t.id):{items:[],uploading:false};
  const supCtxCount=typeof getComposerCtxItems==='function'?getComposerCtxItems('supplement',t.id).length:0;
  const hasSupAtts=Boolean(supAttBucket.items?.length||supCtxCount);
  const curSessionMode=(typeof resolveSessionModeForTask==='function')?resolveSessionModeForTask(t):(t.exec_mode==='sandbox'?'sandbox':'turbo');
  const composerHtml=t.status==='done'
    ?`${boundTaskKbHtml}<form id="sessionFollowupForm" class="session-composer-box" data-origin-task="${esc(t.id)}" data-origin-line="${esc(t.line)}">
        ${typeof renderComposerAttStrip==='function'?renderComposerAttStrip('followup',{taskId:t.id}):''}
        <div class="kb-mention-wrap">
          <div class="kb-mention-backdrop" aria-hidden="true"></div>
          <textarea id="sessionFollowupInput" name="body" rows="2" data-slash-input="1" data-kb-mention="1"${followupHint.suggestion?` data-tab-suggestion="${esc(followupHint.suggestion)}" data-tab-hint-fp="${esc(followupHint.fp)}"`:''} placeholder="${esc(followupPh)}"></textarea>
        </div>
        <div class="session-composer-bar">
          <div class="composer-meta">
            <input id="sessionFollowupFile" type="file" accept="${esc(typeof CHAT_FILE_ACCEPT==='string'?CHAT_FILE_ACCEPT:'image/*')}" multiple hidden>
            <button type="button" class="icon-btn mobile-only mc-ses-plus" data-cmd="mattachmenu" data-key="session" title="添加附件或上传文件" aria-label="添加附件">${ICONS.plus}</button>
            <button type="button" class="composer-plus-btn desktop-only" data-cmd="composerctx" data-key="followup" data-tip="添加上下文（文件 / 目录 / @ / / / 浏览器）" data-tip-pos="top" aria-label="添加上下文" aria-haspopup="menu" aria-expanded="false">${ICONS.plus}</button>
            ${followupExecHtml}
          </div>
          <div class="composer-actions">
            ${richPicker({id:'sessionFollowupMode',title:'审批模式',ariaLabel:'审批模式',layout:'detailed',align:'right',extraClass:`select-pill-inline select-pill-ghost select-pill-mode mode-${esc(curSessionMode)}`,btnClass:`composer-picker-btn composer-ghost-picker mode-${esc(curSessionMode)}`,disabled:sessionFollowupBusy,options:officeModeOptions(cu.enabled,t.flow!=='archive',curSessionMode)})}
            <button type="submit" id="sessionFollowupSend" class="composer-send-btn" ${sessionFollowupBusy||followAttBucket.uploading?'disabled':''} aria-label="发送追问任务">${ICONS.send}</button>
          </div>
        </div>
      </form>`
    :`${boundTaskKbHtml}${queueBarHtml}<form id="officeComposerForm" class="session-composer-box ${canStop?'is-running-task':''} ${hasSupAtts?'has-draft':''}" data-task-id="${esc(t.id)}" data-task-line="${esc(t.line)}">
        ${typeof renderComposerAttStrip==='function'?renderComposerAttStrip('supplement',{taskId:t.id}):''}
        <div class="kb-mention-wrap">
          <div class="kb-mention-backdrop" aria-hidden="true"></div>
          <textarea id="officeComposerInput" name="body" rows="2" data-slash-input="1" data-kb-mention="1" placeholder="${esc(composePh)}"></textarea>
        </div>
        <div class="session-composer-bar">
          <div class="composer-meta">
            <input id="sessionSupplementFile" type="file" accept="${esc(typeof CHAT_FILE_ACCEPT==='string'?CHAT_FILE_ACCEPT:'image/*')}" multiple hidden>
            <button type="button" class="icon-btn mobile-only mc-ses-plus" data-cmd="mattachmenu" data-key="session" title="添加附件或上传文件" aria-label="添加附件">${ICONS.plus}</button>
            <button type="button" class="composer-plus-btn desktop-only" data-cmd="composerctx" data-key="supplement" data-tip="添加上下文（文件 / 目录 / @ / / / 浏览器）" data-tip-pos="top" aria-label="添加上下文" aria-haspopup="menu" aria-expanded="false">${ICONS.plus}</button>
            ${activeExecHtml}
          </div>
          <div class="composer-actions">
            ${richPicker({id:'sessionActiveMode',title:'审批模式',ariaLabel:'审批模式',layout:'detailed',align:'right',extraClass:`select-pill-inline select-pill-ghost select-pill-mode mode-${esc(curSessionMode)}`,btnClass:`composer-picker-btn composer-ghost-picker mode-${esc(curSessionMode)}`,disabled:t.status==='publishing',options:officeModeOptions(cu.enabled,t.flow!=='archive',curSessionMode)})}
            ${canStop?`<button type="button" class="composer-stop-btn" data-cmd="stoptask" data-key="${esc(t.id)}" data-tip="停止当前任务" data-tip-pos="top" aria-label="停止当前任务">${ICONS.stop}</button>`:''}
            <button type="submit" class="composer-send-btn" ${supAttBucket.uploading?'disabled':''} data-tip="${canResume?'留空直接恢复执行，或补充并恢复 (Enter)':'追加材料给员工 (Enter)'}" data-tip-pos="top" aria-label="${canResume?'恢复执行或补充材料':'追加材料'}">${ICONS.send}</button>
          </div>
        </div>
      </form>`;

  return `<div class="session-shell skin-${esc(skin)}"><header class="topbar session-topbar mobile-only">
    <div class="topbar-left">
      <button type="button" class="icon-btn mobile-only mc-circle-btn" data-cmd="mback" title="返回" aria-label="返回">${ICONS.back}</button>
      <div class="mc-ses-titlebox mobile-only">
        <h1 class="topbar-title truncate">${esc(t.title)}</h1>
        <div class="mc-ses-sub truncate">${esc(lineName(t.line))} · ${esc(termAddr)}${roundCount>1?` · 第 ${roundCount} 轮`:''}</div>
      </div>
    </div>
    <div class="topbar-right">
      <div class="mc-ses-pill mobile-only">
        <button type="button" class="mc-ses-pill-btn" data-cmd="mopencompose" title="新建任务" aria-label="新建任务">${ICONS.compose}</button>
        <button type="button" class="mc-ses-pill-btn" data-cmd="msessionmenu" data-key="${esc(t.id)}" title="更多操作" aria-label="更多操作">${ICONS.moreDots}</button>
      </div>
    </div>
  </header>
  <div class="session-workspace">
    <div class="session-scroll" id="sessionScroll" data-task-id="${esc(t.id)}" data-tab="${hasDelivery?'result':'process'}">${streamBody}</div>
    ${typeof renderTurnDotRail==='function'?renderTurnDotRail(sessionTurnItems,'sessionScroll'):''}
    <footer class="session-composer">${composerHtml}</footer>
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
    if(el?.id==='agentInput'&&typeof activeThread!=='undefined'&&activeThread?.line!==undefined){
      return String(activeThread.line||'');
    }
    return typeof line!=='undefined'?String(line||''):'';
  }
  function resolveCurrentTaskId(el){
    const form=el?.closest?.('form');
    return String(form?.dataset?.originTask||form?.dataset?.taskId||'');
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
      return {
        kind:'kb',
        insert:`@${s.name} `,
        title:s.name,
        sub:`${connLbl} · ${lineName(s.line)}`,
        badge:shared?'已共享':'知识库',
        icon:ICONS.book,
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
    return items.slice(0,8).map(f=>({
      kind:'file',
      insert:`@${f.path} `,
      title:f.name||f.path,
      sub:f.path,
      badge:f.is_dir?'目录':'文件',
      icon:f.is_dir?ICONS.folder:ICONS.fileText,
    }));
  }
  function filterRecentTasks(query,curLine,excludeTaskId){
    const all=(data?.tasks||[]).filter(t=>t&&!t.archived_at&&t.id!==excludeTaskId);
    const scopedList=curLine?all.filter(t=>t.line===curLine):all;
    const pool=scopedList.length?scopedList:all;
    const q=String(query||'').trim().toLowerCase();
    const list=q
      ?pool.filter(t=>String(t.current_title||t.title||'').toLowerCase().includes(q))
      :pool;
    return list.slice(0,4).map(t=>{
      const label=String(t.current_title||t.title||'任务').replace(/\s+/g,' ').trim();
      return {
        kind:'task',
        insert:`@任务「${label}」 `,
        title:label,
        sub:`${lineName(t.line)} · ${t.status==='done'?'已交付':'进行中'}`,
        badge:'任务',
        icon:ICONS.chat,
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
      const sub=aTxt?aTxt.slice(0,72):(uTxt.slice(0,72)||'等待回复');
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
        icon:ICONS.quoteReply,
      });
    }
    return out.slice(0,8);
  }
  function commitSelection(item){
    if(!activeEl||!activeToken||!item)return;
    const el=activeEl;
    const val=String(el.value||'');
    if(item.kind==='turn'){
      const nextVal=(val.slice(0,activeToken.start)+val.slice(activeToken.end)).replace(/^\s+/,'');
      const nextPos=Math.min(activeToken.start,nextVal.length);
      el.value=nextVal;
      const scope=el.id==='sessionFollowupInput'?'followup':(el.id==='officeComposerInput'?'supplement':(el.id==='briefingFollowupInput'?'briefing':'followup'));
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
      btn.classList.toggle('is-active',i===hiIdx);
      btn.setAttribute('aria-selected',i===hiIdx?'true':'false');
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
    let pop=document.getElementById('apAtPopover');
    if(!pop){
      pop=document.createElement('div');
      pop.id='apAtPopover';
      pop.className='ap-at-popover';
      pop.setAttribute('role','listbox');
      pop.setAttribute('aria-label','选择要引用的上下文');
      document.body.appendChild(pop);
    }
    const groupsHtml=[];
    let idx=0;
    const pushGroup=(title,list)=>{
      if(!list.length)return;
      groupsHtml.push(`<div class="ap-at-head">${esc(title)}</div>`);
      for(const it of list){
        const curIdx=idx++;
        groupsHtml.push(
          `<button type="button" class="ap-at-item ${curIdx===hiIdx?'is-active':''}" data-at-idx="${curIdx}" role="option" aria-selected="${curIdx===hiIdx}">`+
            `<span class="ap-at-ico">${it.icon}</span>`+
            `<span class="ap-at-main"><strong class="truncate">${esc(it.title)}</strong><small class="truncate">${esc(it.sub||'')}</small></span>`+
            (it.badge?`<span class="ap-at-badge">${esc(it.badge)}</span>`:'')+
          `</button>`
        );
      }
    };
    pushGroup('本会话轮次',turnItems);
    pushGroup('知识库',kbItems);
    pushGroup('项目文件',fileItems);
    pushGroup('近期任务',taskItems);
    if(!groupsHtml.length){
      groupsHtml.push(`<div class="ap-at-head">@ 引用上下文</div><div class="ap-at-empty">${token.query?'未找到匹配的知识库、项目文件或任务':'暂无可引用项，可在项目设置绑定本地目录或添加知识库'}</div>`);
    }
    pop.innerHTML=groupsHtml.join('');
    const anchor=el.closest('.composer-box,.session-composer-box,.briefing-composer-card')||el;
    const rect=typeof zoomedRect==='function'?zoomedRect(anchor):anchor.getBoundingClientRect();
    const vp=typeof zoomedViewport==='function'?zoomedViewport():{w:window.innerWidth,h:window.innerHeight};
    const vpW=Number(vp.w||vp.width||window.innerWidth);
    const vpH=Number(vp.h||vp.height||window.innerHeight);
    const popW=Math.min(380,Math.max(250,Math.round(rect.width*0.54)));
    pop.style.width=popW+'px';
    const left=Math.max(10,Math.min(vpW-popW-10,rect.left));
    pop.style.left=left+'px';
    const popH=Math.min(280,pop.offsetHeight||120);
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
