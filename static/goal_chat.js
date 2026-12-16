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
  function optionsFor(s,entry){
    if(s.picks?.mid!==entry.id){
      s.picks={mid:entry.id,selected:entry.decisions.map(()=>0),custom:[]};
    }
    return s.picks;
  }
  function choices(s,entry){
    const pick=optionsFor(s,entry);
    const disabled=botGoalsState.pmBusy?'disabled':'';
    const fields=entry.decisions.map((q,i)=>{
      const value=pick.selected[i];
      const answers=[...q.options,t('自定义','Custom')].map((name,k)=>{
        const active=k===value;
        return control('decision',i,`${h(name)}${k===0?`<small>${t('推荐','Suggested')}</small>`:''}`,
          'gchat-option'+(active?' picked':''),`data-option="${k}" aria-pressed="${active}" ${disabled}`);
      }).join('');
      return `<div class="gchat-field" role="group" aria-label="${h(q.question)}"><span class="gchat-question">${h(q.question)}</span><div class="gchat-picks">${answers}</div>
        ${value===q.options.length?`<input class="bgt-input" data-custom="${i}" aria-label="${h(q.question)}" value="${h(pick.custom[i]||'')}" placeholder="${t('输入你的选择','Your preference')}" maxlength="120" ${disabled}>`:''}
        ${value===0&&q.reason?`<small>${h(q.reason)}</small>`:''}</div>`;
    }).join('');
    return `<section class="gchat-decide" data-mid="${h(entry.id)}" data-bot-key="choose:${h(entry.id)}">
      <div class="gchat-decision-title">${t('待确认','Your choices')} · ${entry.decisions.length}</div>
      ${fields}
      <div class="gchat-send-answers">${control('answer','',t('按选择更新草稿','Update draft'),'bgt-btn-primary',disabled)}
      <small>${t('只改草稿，不启动','Draft only · no launch')}</small></div>
    </section>`;
  }
  function planText(entry,hasPlan){
    const body=entry.body||'';
    if(!hasPlan&&!entry.decisions)return _bgtDiscussionBody(entry);
    const paragraphs=body.trim().split(/\n\s*\n/);
    const long=Array.from(body).length>110||paragraphs.length>1||body.includes('\n');
    if(!long)return _bgtDiscussionBody(entry);
    const lead=paragraphs.length>1&&Array.from(paragraphs[0]).length<=86&&!paragraphs[0].includes('\n')?
      _bgtProse(paragraphs[0]):'';
    return `${lead}<details class="gchat-original"><summary>${t('查看完整说明','Read full explanation')}</summary>${_bgtDiscussionBody(entry)}</details>`;
  }
  async function decide(g,s,act,key,el){
    if(botGoalsState.pmBusy||g.status!=='planning')return;
    const entry=g.pm_feed.at(-1);
    let selections,preview=t('提炼待确认项','Identify open decisions');
    if(act!=='clarify'){
      if(!entry?.decisions||entry.id!==el.closest('[data-mid]')?.dataset.mid)return;
      const p=optionsFor(s,entry);
      if(act==='decision'){
        const k=+el.dataset.option;
        p.selected[key]=k;
        render();
        if(k===entry.decisions[key].options.length)document.querySelector(`.gchat-decide [data-custom="${key}"]`)?.focus();
        return;
      }
      selections=p.selected.map((k,i)=>k===entry.decisions[i].options.length?{custom:(p.custom[i]||'').trim()}:k);
      const empty=selections.findIndex(v=>typeof v==='object'&&!v.custom);
      if(empty>=0){document.querySelector(`.gchat-decide [data-custom="${empty}"]`)?.focus();return}
      preview=entry.decisions.map((q,i)=>q.question+' · '+(q.options[selections[i]]??selections[i].custom)).join('\n');
    }
    const signature=JSON.stringify([g.revision,entry?.id,act,selections]);
    const request=s.decisionRetry?.signature===signature?s.decisionRetry.id:_bgtReqId();
    s.decisionRetry={signature,id:request};
    const exec=_bgtResolveActiveExec();
    Object.assign(botGoalsState,{pmBusy:true,pmBusyGoalId:g.id,pmBusySince:Date.now(),pmPendingUserText:preview});
    s.followChat=true;
    _bgtSyncElapsedTimer();
    render();
    try{
      const res=await api('/api/goal/pm-chat',{...exec,goal_id:g.id,revision:g.revision,request_id:request,
        action:selections?'answer_plan':'clarify_plan',message_id:entry?.id,selections,locale:globalThis.ApliotI18n?.getLocale()},{timeoutMs:105000});
      if(res?.goal)_bgtStoreGoal(res.goal);
      s.picks=null;s.decisionRetry=null;
    }catch(err){
      toast(err.message);
      await loadBotGoalDetail(g.id,{silent:true});
    }finally{
      Object.assign(botGoalsState,{pmBusy:false,pmBusyGoalId:'',pmBusySince:0,pmPendingUserText:''});
      _bgtSyncElapsedTimer();render();
    }
  }
  function actions(g,s){
    if(!g.nodes?.length||busy(g))return '';
    const latest=g.pm_feed?.at(-1);
    if(latest?.decisions)return '';
    const trial=g.journey?.runs?.[0];
    if(g.status==='planning'){
      return `<div class="gchat-next">
        ${!latest?.diagram?.proposal?control('clarify','',t('提炼待确认项','Review open decisions'),'bgt-btn-subtle'):''}
        ${GoalJourney.action('full',t('隔离试跑','Rehearse'),'','bgt-btn-text')}
        ${control('check','',t('核对并启动','Review launch'),'bgt-btn-text')}
      </div>`;
    }
    if(g.canvas_proposal?.milestones?.length)return control('tab','changes',t('核对方案变更','Review changes'),'bgt-btn-subtle');
    if(trial?.current&&trial.status==='review')return GoalJourney.action('result',t('查看试跑异常','Review trial'));
    return '';
  }

  function panel(open){
    botGoalsState.panelOpen=!!open;
    botState.mobileRailOpen=!!open&&_botIsNarrow();
  }
  function toggle(g){
    const n=(g.pending_approvals||[]).filter(x=>x.status==='pending').length;
    const name=_isBotRightPanelOpen()?t('收起总览','Hide overview'):t('总览','Overview');
    return control('overview','',name+(n?' · '+n:''),'bgt-btn-subtle','aria-expanded="'+_isBotRightPanelOpen()+'"');
  }
  function dock(g,context=''){
    const s=VeecoCanvas.state(g);
    if(!VeecoCanvas.viewing(g)&&!s.quote&&botGoalsState.rpTab==='node'){
      const node=g.nodes?.find(n=>n.id===botGoalsState.selectedNodeId);
      if(node)context=control('treeClear','',h(node.title)+' ×','bgt-quick-chip');
    }
    return `<div class="gchat-dock">${_bgtComposer(g,s.quote?chip(g,s):context)}</div>`;
  }
  function feed(g,s){
    const list=g.pm_feed||[], map=g.chat_map, pending=busy(g);
    const attached=map?list.findLastIndex(e=>e.diagram?.version===map.version&&!e.diagram.proposal):-1;
    const legacy=attached<0&&map?.groups?.length?list.findLastIndex(e=>e.role==='vixi'&&e.kind==='action'&&!e.diagram):-1;
    const history=list.map((entry,i)=>{
      if(entry.role==='user')return `<div class="bgt-v4-user-msg" data-bot-key="pm:${h(entry.id)}">${quoted(entry.quote)}${_renderBotMsgAttachmentsHtml(entry)}${entry.attachments?.length&&entry.image_only?'':h(entry.body)}</div>`;
      if(entry.id?.startsWith('pm_init_')&&(pending||list.length>1))return '';
      const compact=entry.diagram||entry.decisions||i===legacy||(map?.groups.length&&attached<0&&i===list.length-1&&g.status==='planning');
      return `<div class="gchat-reply" data-bot-key="pm:${h(entry.id)}">
        <div class="gchat-author">Vixi <small>${h(entry.time_label||'')}</small></div>
        ${planText(entry,compact)}
        ${entry.diagram?diagram(g,s,entry.diagram,i===attached):i===legacy?diagram(g,s,map,true):''}
        ${entry.decisions&&!pending?choices(s,entry):''}</div>`;
    }).join('');
    const fallback=attached<0&&legacy<0&&map?.groups?.length?diagram(g,s,map,true):'';
    const sent=pending&&!!(botGoalsState.pmPendingUserText||botGoalsState.pmPendingAttachments?.length);
    const draft=!map?.groups.length&&!pending&&g.status==='planning'?'<div class="gchat-suggest"><button type="button" class="bgt-btn-subtle" data-cmd="botgoaldraftplan" data-key="'+h(g.id)+'">'+t('请 Vixi 拟一版方案','Draft with Vixi')+'</button></div>':'';
    return history+fallback+draft+actions(g,s)+(sent?`<div class="bgt-v4-user-msg" data-bot-key="pm:pending-user">${quoted(botGoalsState.pmQuote)}${_renderBotMsgAttachmentsHtml({attachments:botGoalsState.pmPendingAttachments})}${h(botGoalsState.pmPendingUserText||'')}</div>`:'')+(pending?working(g):'');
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
    for(const input of stream.querySelectorAll('[data-custom]')){
      input.oninput=()=>{if(s.picks)s.picks.custom[input.dataset.custom]=input.value;};
    }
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
  return {center,chip,sync,select,isChat,working,quoted,find,decide,panel,toggle,dock};
})();
