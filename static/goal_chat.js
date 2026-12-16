'use strict';

// Only the host-saved diagram is interactive. Neither Markdown nor model JSON defines controls.
const GoalChat=(()=>{
  const h=_bgtEsc;
  const t=(zh,en)=>globalThis.ApliotI18n?.getLocale()==='en'?en:zh;
  const icon='<svg width="15" height="15" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" aria-hidden="true"><path d="M8 5H4v6h4V5m0 6q0 3-3 4M16 5h-4v6h4V5m0 6q0 3-3 4"/></svg>';
  const isChat=s=>s.home&&s.section==='chat';
  const busy=g=>botGoalsState.pmBusy&&botGoalsState.pmBusyGoalId===g.id;
  const control=(act,key,body,cls='',args='')=>`<button type="button" data-cmd="botgoalcanvas" data-act="${act}" data-key="${h(key)}" class="${cls}" ${args}>${body}</button>`;
  const quoteLabel=q=>(q.kind==='group'?t('环节','Stage'):t('任务','Task'))+' · '+q.title;
  const quoted=q=>q?`<span class="gchat-quoted">${icon}${h(quoteLabel(q))}</span>`:'';
  const pick=(version,kind,key,text,cls,active)=>control('quote',key,text,cls+(active?' chosen':''),
    `data-kind="${kind}" data-version="${h(version)}" aria-pressed="${active?'true':'false'}"`);
  function find(map,kind,id){
    for(const group of map?.groups||[]){
      if(kind==='group'&&group.id===id)return group;
      if(kind==='task'){
        const task=group.tasks.find(x=>x.id===id);
        if(task)return task;
      }
    }
  }
  function chip(g,s){
    const q=s.quote;
    if(!q)return '';
    const stale=q.version!==g.chat_map?.version;
    return `<div class="gchat-focus${stale?' stale':''}">${quoted(q)}${stale?`<small>${t('方案已更新，请重新引用','Plan changed. Select again.')}</small>`:''}
      ${control('unquote','', '×','gchat-clear',`aria-label="${t('取消引用','Remove reference')}"`)}</div>`;
  }
  function working(g){
    const img=botGoalsState.pmPendingAttachments?.length;
    const drafting=botGoalsState.draftingGoalId===g.id||!g.nodes?.length;
    const text=img?t('Vixi 正在查看图片','Vixi is reviewing your images'):
      drafting?t('Vixi 正在设计业务流程','Vixi is drafting the workflow'):
      t('Vixi 正在思考','Vixi is thinking');
    const sec=Math.max(0,Math.floor((Date.now()-botGoalsState.pmBusySince)/1000));
    return `<div class="gchat-work" role="status" data-bot-key="working:${botGoalsState.pmBusySince}">
      <span class="gchat-wave" aria-hidden="true"><i></i><i></i><i></i><i></i></span>
      <span class="gchat-glint">${text}</span><time data-bgt-elapsed aria-hidden="true">${sec}s</time></div>`;
  }

  // Project the actual cross-stage task links onto the numbered nodes. No inferred sequence.
  function connections(groups){
    const parent=new Map(),seen=new Set(),edges=[];
    groups.forEach((g,i)=>g.tasks.forEach(n=>parent.set(n.id,i)));
    groups.forEach((g,j)=>g.tasks.forEach(n=>(n.deps||[]).forEach(id=>{
      const i=parent.get(id),k=i+'-'+j;
      if(i==null||i===j||seen.has(k))return;
      seen.add(k);
      const dir=i<j?1:-1,x=100*i+50+dir*12,y=100*j+50-dir*13;
      const lift= Math.abs(i-j)===1?0:Math.min(29,8+Math.abs(i-j)*4);
      const d=lift?`M${x},33 C${x+dir*18},${33-lift} ${y-dir*18},${33-lift} ${y},33`:`M${x},33H${y}`;
      edges.push(`<path d="${d}"/><path d="M${y-dir*4},29L${y},33L${y-dir*4},37"/>`);
    })));
    return `<svg aria-hidden="true" viewBox="0 0 ${groups.length*100} 50" preserveAspectRatio="none">${edges.join('')}</svg>`;
  }
  function diagram(g,s,map,live){
    const groups=map.groups;
    if(!groups.length)return '';
    const selected=s.expanded, q=s.quote?.version===map.version?s.quote:null;
    const names=new Map(groups.flatMap(a=>a.tasks.map(n=>[n.id,n.title])));
    const title=live?t('当前流程','Current workflow'):map.proposal?t('待核对的变更','Proposed changes'):t('历史方案','Previous plan');
    const meta=groups.length+t(' 个环节',' stages')+' · '+names.size+t(' 项任务',' tasks');
    if(!live){
      return `<details class="gchat-old"><summary>${title} · ${meta}</summary>${groups.map(a=>`<p><b>${h(a.title)}</b>　${a.tasks.map(x=>h(x.title)).join(' · ')}</p>`).join('')}</details>`;
    }
    const steps=new Map((g.nodes||[]).map(n=>[n.id,n]));
    const stageOf=new Map(groups.flatMap((group,i)=>group.tasks.map(n=>[n.id,i+1])));
    const columns=groups.map((a,i)=>{
      const active=q?.kind==='group'?q.id===a.id:a.tasks.some(n=>q?.id===n.id);
      const completed=a.tasks.filter(x=>steps.get(x.id)?.status==='done').length;
      const count=g.status==='planning'?a.tasks.length:completed+'/'+a.tasks.length;
      const upstream=[...new Set(a.tasks.flatMap(n=>n.deps.map(id=>stageOf.get(id))).filter(x=>x&&x!==i+1))];
      const incoming=upstream.length?`<small class="gchat-inputs">← ${upstream.join(', ')}</small>`:'';
      const text=`<span class="gchat-num">${i+1}</span><b title="${h(a.title)}">${h(a.title)}</b><small class="gchat-count">${count}</small>${incoming}`;
      const phase=pick(map.version,'group',a.id,text,'gchat-stage',active);
      const expanded=selected===a.id;
      const listed=expanded?a.tasks:a.tasks.slice(0,2);
      const tasks=listed.map(n=>{
        const item=steps.get(n.id);
        const state=item?.pending_verify?'review':item?.execution?.status||item?.status;
        const prefix=state==='done'?'✓':state==='paused'?'Ⅱ':state==='blocked'||state==='review'?'!':state==='running'?'▶':'·';
        const deps=n.deps.map(id=>names.get(id)).filter(Boolean);
        const hint=(deps.length?t('前置','After')+' · '+deps.join(' / ')+'　':'')+n.title;
        const body=`<span class="gchat-sign" aria-hidden="true">${prefix}</span><span class="gchat-name" title="${h(hint)}">${h(n.title)}</span>`;
        return pick(map.version,'task',n.id,body,'gchat-task gchat-'+h(state||'idle'),q?.kind==='task'&&q.id===n.id);
      }).join('');
      const more=a.tasks.length>2?control('toggleTasks',a.id,expanded?t('收起','Less'):'+'+(a.tasks.length-2)+t(' 项',' more'),'gchat-more',`aria-expanded="${expanded}"`):'';
      return `<div class="gchat-column${active?' picked':''}">${phase}<div class="gchat-tasks">${tasks}${more}</div></div>`;
    }).join('');
    const item=q&&q.kind==='task'?find(map,'task',q.id):null;
    const parents=item?.deps.map(id=>names.get(id)).filter(Boolean)||[];
    const sub=parents.length?`<span class="gchat-parent" title="${h(parents.join(' / '))}">${t('前置','After')} · ${h(parents.join(' / '))}</span>`:'';
    return `<section class="gchat-map" data-bot-key="diagram:${map.version}" aria-label="${title}">
      <div class="gchat-caption"><strong>${title}</strong><span>${meta}</span>
        ${GoalJourney.action('canvas',t('画布 ↗','Canvas ↗'),'','bgt-btn-text')}</div>
      <div class="gchat-track" data-scroll-scope="map-${h(g.id)}-${map.version}"><div class="gchat-columns">${connections(groups)}${columns}</div></div>
      <div class="gchat-foot">${sub||`<span>${icon} ${t('点环节或任务即可引用','Select a stage or task to quote it')}</span>`}</div>
    </section>`;
  }
  function feed(g,s){
    const list=g.pm_feed||[], map=g.chat_map, pending=busy(g);
    const attached=map?list.findLastIndex(e=>e.diagram?.version===map.version&&!e.diagram.proposal):-1;
    const history=list.map((entry,i)=>{
      if(entry.role==='user')return `<div class="bgt-v4-user-msg" data-bot-key="pm:${h(entry.id)}">${quoted(entry.quote)}${_renderBotMsgAttachmentsHtml(entry)}${entry.attachments?.length&&entry.image_only?'':h(entry.body)}</div>`;
      if(entry.id?.startsWith('pm_init_')&&(pending||list.length>1))return '';
      return `<div class="gchat-reply" data-bot-key="pm:${h(entry.id)}">
        <div class="gchat-author">Vixi <small>${h(entry.time_label||'')}</small></div>
        ${_bgtDiscussionBody(entry)}
        ${entry.diagram?diagram(g,s,entry.diagram,i===attached):''}</div>`;
    }).join('');
    const fallback=attached<0&&map?.groups?.length?diagram(g,s,map,true):'';
    const sent=pending&&!!(botGoalsState.pmPendingUserText||botGoalsState.pmPendingAttachments?.length);
    const draft=!map?.groups.length&&!pending&&g.status==='planning'?'<div class="gchat-suggest"><button type="button" class="bgt-btn-subtle" data-cmd="botgoaldraftplan" data-key="'+h(g.id)+'">'+t('请 Vixi 拟一版方案','Draft with Vixi')+'</button></div>':'';
    return history+fallback+draft+(sent?`<div class="bgt-v4-user-msg" data-bot-key="pm:pending-user">${quoted(botGoalsState.pmQuote)}${_renderBotMsgAttachmentsHtml({attachments:botGoalsState.pmPendingAttachments})}${h(botGoalsState.pmPendingUserText||'')}</div>`:'')+(pending?working(g):'');
  }
  function center(g,s,toolbar,tabs){
    const content=feed(g,s);
    return `<div class="bot-v4-main bgt-center-shell gc-shell gj-shell gchat" data-id="${h(g.id)}" data-bot-key="gchat:${h(g.id)}">
      ${toolbar}${g.nodes?.length?tabs:''}
      <div id="bgtRpFeedView" class="gchat-stream" data-scroll-scope="gchat-${h(g.id)}"><div class="gchat-thread">${content}</div></div>
      ${_bgtComposer(g,chip(g,s))}
    </div>`;
  }
  function sync(view,g,s){
    if(!view.classList.contains('gchat'))return;
    const stream=view.querySelector('.gchat-stream');
    const mark=[g.id,g.pm_feed?.at(-1)?.id,busy(g),g.chat_map?.version].join(':');
    if(!stream)return;
    const first=!stream._chatMark;
    if(stream._chatMark!==mark){
      stream._chatMark=mark;
      if(first||s.followChat!==false||busy(g)){
        requestAnimationFrame(()=>{if(stream.isConnected)stream.scrollTop=stream.scrollHeight});
      }
    }
    stream.onscroll=()=>{s.followChat=stream.scrollHeight-stream.clientHeight-stream.scrollTop<72};
  }
  function select(g,s,act,key,el){
    if(act==='quote'){
      const {kind,version}=el.dataset;
      const node=find(g.chat_map,kind,key);
      if(!node||g.chat_map.version!==version){toast(t('流程已更新，请重新引用','Plan changed. Select again.'));return}
      s.quote={id:key,kind,version,title:node.title};
      if(kind==='group')s.expanded=key;
    }else if(act==='unquote')s.quote=null;
    else if(act==='toggleTasks')s.expanded=s.expanded===key?'':key;
    render();
    if(act!=='toggleTasks')document.getElementById('agentInput')?.focus({preventScroll:true});
  }
  return {center,chip,sync,select,isChat,working,quoted,find};
})();
