'use strict';

// Only the host-saved diagram is interactive. Neither Markdown nor model JSON defines controls.
const GoalChat=(()=>{
  const h=_bgtEsc;
  const t=(zh,en)=>globalThis.ApliotI18n?.getLocale()==='en'?en:zh;
  const icon='<svg width="15" height="15" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" aria-hidden="true"><path d="M8 5H4v6h4V5m0 6q0 3-3 4M16 5h-4v6h4V5m0 6q0 3-3 4"/></svg>';
  const isChat=s=>s.home&&s.section==='chat';
  const busy=g=>botGoalsState.pmBusy&&botGoalsState.pmBusyGoalId===g.id&&(!turn||turn.peer===activePeerId);
  const control=(act,key,body,cls='',args='')=>`<button type="button" data-cmd="botgoalcanvas" data-act="${act}" data-key="${h(key)}" class="${cls}" ${args}>${body}</button>`;
  const quoteLabel=q=>(q.kind==='group'?t('环节','Stage'):t('任务','Task'))+' · '+q.title;
  const quoted=q=>q?`<span class="gchat-quoted">${icon}${h(quoteLabel(q))}</span>`:'';
  const pick=(version,kind,key,text,cls,active,name,slot)=>control('quote',key,text,cls+(active?' chosen':''),
    `title="${h(name)}" aria-label="${h(name)}" ${slot==null?'':'data-slot="'+slot+'"'} data-kind="${kind}" data-version="${h(version)}" aria-pressed="${active?'true':'false'}"`);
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
  // The foreground conversation has one active turn. A retry gets its own watcher,
  // independent of the id used to deduplicate the submitted message.
  let turn=null;
  function progressText({phase,count,reused,attempt}={}){
    let hint='';
    const labels={
      prepare:t('正在整理专项信息','is preparing the context'),
      draft:t('正在拟定方案','is drafting the plan'),
      adjust:t('正在根据你的选择调整方案','is updating the plan with your choices'),
      clarify:t('正在梳理待确认项','is identifying open decisions'),
      image:t('正在查看图片','is reviewing your images'),
      reply:t('正在处理你的消息','is preparing a reply'),
      dependencies:t('正在核对任务依赖','is checking task dependencies'),
      review:t('正在方案推演','is rehearsing the plan'),
      retest:t('正在复核修订后的方案','is rechecking the revised plan'),
      save:t('正在保存本轮结果','is saving this turn'),
      sync:t('正在同步最新内容','is refreshing the conversation')
    };
    if(phase==='draft')hint=t('已读取目标 · 下一步核对任务依赖','Goal received. Task dependencies will be checked once the draft is ready.');
    if(phase==='adjust')hint=t('已收到回答，本次仅更新草稿','Answers received. Updating the draft without starting tasks.');
    if(phase==='offline')hint=t('暂时无法获取进度','Progress temporarily unavailable');
    if((phase==='review'||phase==='retest')&&count>0){
      hint=t(`本轮检查 ${count} 项任务`,`Checking ${count} task${count===1?'':'s'}`);
      if(reused)hint+=t(` · 沿用 ${reused} 项结果`,` · Reusing ${reused} results`);
      if(attempt>1)hint+=t(` · 第 ${attempt} 次追加检查`,` · Follow-up ${attempt}`);
    }
    return ['Vixi '+(labels[phase]||t('正在处理你的消息','is processing your message')),hint];
  }
  function working(g){
    const [label,hint]=progressText(turn?.goal===g.id?turn.status:undefined);
    const sec=Math.max(0,Math.floor((Date.now()-botGoalsState.pmBusySince)/1000));
    return `<div class="gchat-work" role="status" data-working-goal="${h(g.id)}" data-bot-key="working:${botGoalsState.pmBusySince}">
      ${A2UI_LIVE_THINK_GLYPH}
      <span class="gchat-line"><span class="gchat-current">${h(label)}</span><time data-bgt-elapsed aria-hidden="true">${sec}s</time></span>
      <small>${h(hint)}</small></div>`;
  }
  async function send(payload,opts={}){
    const {goal_id,request_id}=payload;
    const peerId=activePeerId;
    const watch_id=_bgtReqId();
    const current=turn={goal:goal_id,peer:peerId};
    const stale=()=>turn!==current||activePeerId!==peerId;
    const controller=new AbortController();
    let timer,misses=0;
    function show(status){
      if(stale()||!busy({id:goal_id}))return;
      current.status=status;
      const row=document.querySelector('.gchat-work');
      if(row?.dataset.workingGoal!==goal_id)return;
      const [label,hint]=progressText(status);
      const stream=row.closest('.gchat-stream');
      const name=row.querySelector('.gchat-current'),detail=row.querySelector('small');
      if(!name||!detail||name.textContent===label&&detail.textContent===hint)return;
      const pinned=stream&&stream.scrollHeight-stream.scrollTop-stream.clientHeight<40;
      if(name.textContent!==label)name.textContent=label;
      if(detail.textContent!==hint)detail.textContent=hint;
      if(pinned)stream.scrollTop=stream.scrollHeight;
    }
    async function poll(){
      if(turn!==current||controller.signal.aborted)return;
      let status;
      try{
        status=await api('/api/goal/pm-chat/progress',{goal_id,request_id,watch_id},
          {peerId,timeoutMs:3000,signal:controller.signal});
      }catch{/* Progress loss must never retry or interrupt a submitted turn. */}
      if(turn!==current||controller.signal.aborted)return;
      if(status?.phase){misses=0;show(status)}
      else if(++misses>=2)show({phase:'offline'});
      timer=setTimeout(poll,misses>=2?3500:1100);
    }
    timer=setTimeout(poll,350);
    try{
      const result=await api('/api/goal/pm-chat',{...payload,watch_id},{timeoutMs:105000,...opts,peerId});
      if(stale())return null;
      show({phase:'sync'});
      return result;
    }catch(err){
      if(stale())return null;
      throw err;
    }finally{
      clearTimeout(timer);
      controller.abort();
      if(turn===current)turn=null;
    }
  }
  function userBody(text,answers){
    if(!answers?.length)return h(text||'');
    return '<dl class="gchat-answers">'+answers.map(({question,answer,phase_title})=>
      `<div><dt>${phase_title?h(phase_title)+' · ':''}${h(question)}</dt><dd>${h(answer)}</dd></div>`).join('')+'</dl>';
  }

  // Topological columns, with empty routing slots for links that skip columns.
  function layout(groups,ranks){
    const nodes=groups.flatMap(group=>group.tasks.map(task=>({group,task,id:task.id})));
    const index=new Map(nodes.map(node=>[node.id,node]));
    if(index.size!==nodes.length)return null;
    const columns=[],edges=[];
    // Explicit stage columns in the editor, minimum dependency depth in chat.
    if(ranks)for(const n of nodes){
      n.rank=ranks.get(n.id);
      if(!Number.isInteger(n.rank))return null;
      (columns[n.rank]??=[]).push(n);
    }
    let pending=ranks?[]:nodes.slice();
    while(pending.length){
      const ready=pending.filter(n=>n.task.deps.every(k=>index.get(k)?.rank!=null));
      if(!ready.length)return null;
      for(const n of ready)n.rank=columns.length;
      columns.push(ready);
      pending=pending.filter(n=>n.rank==null);
    }
    // Shared long links leave the same source together. Keep every real dependency.
    const lanes=new Map();
    for(const n of nodes)for(const from of n.task.deps||[]){
      const p=index.get(from);
      if(!p||p.rank>=n.rank)return null;
      const waypoints=[p];
      if(!lanes.has(p))lanes.set(p,[]);
      const lane=lanes.get(p);
      for(let r=p.rank+1;r<n.rank;r++){
        if(!lane[r]){
          lane[r]={rank:r,route:true};
          columns[r].push(lane[r]);
        }
        waypoints.push(lane[r]);
      }
      waypoints.push(n);
      edges.push({from,to:n.id,waypoints});
      for(let i=1;i<waypoints.length;i++){
        const a=waypoints[i-1],b=waypoints[i];
        (b.before??=new Set()).add(a);
        (a.after??=new Set()).add(b);
      }
    }
    function order(column,key){
      const weight=n=>n[key]?.size?[...n[key]].reduce((sum,v)=>sum+v.row,0)/n[key].size:n.row;
      column.sort((a,b)=>weight(a)-weight(b));
      column.forEach((n,i)=>{n.row=(i+.5)/column.length});
    }
    let seq=0;
    for(const column of columns)column.forEach((n,i)=>{n.slot=seq++;n.row=(i+.5)/column.length});
    for(const column of columns.slice(1))order(column,'before');
    for(const column of columns.slice().reverse())order(column,'after');
    return {columns,edges};
  }

  function curve(route){
    let d=`M${route[0].r} ${route[0].y}`;
    for(let i=1;i<route.length;i++){
      const a=route[i-1],b=route[i],mid=(a.r+b.l)/2;
      d+=` C${mid} ${a.y} ${mid} ${b.y} ${b.l} ${b.y}`;
      if(i<route.length-1)d+=` H${b.r}`;
    }
    return d;
  }

  function draw(graph){
    const svg=graph.querySelector('svg');
    const origin=graph.getBoundingClientRect();
    if(!svg||!origin.width)return;
    const boxes=new Map();
    for(const slot of graph.querySelectorAll('[data-slot]')){
      const rect=slot.getBoundingClientRect();
      boxes.set(slot.dataset.slot,{l:rect.left-origin.left,r:rect.right-origin.left,y:rect.top-origin.top+rect.height/2});
    }
    for(const path of svg.querySelectorAll('path')){
      const route=path.dataset.route.split(',').map(k=>boxes.get(k));
      if(route.some(v=>!v))continue;
      const d=curve(route);
      if(path.getAttribute('d')!==d)path.setAttribute('d',d);
    }
  }

  let observed=null,resize=null;
  function syncGraph(view){
    const graph=view?.querySelector('.gchat-dag');
    if(observed!==graph){
      resize?.disconnect();
      observed=graph;
      if(graph&&typeof ResizeObserver==='function'){
        resize??=new ResizeObserver(()=>{if(observed?.isConnected)draw(observed)});
        resize.observe(graph);
      }
    }
    if(graph)draw(graph);
  }

  function compactName(g,kind,item){
    const saved=g.chat_labels?.[kind+':'+item.id];
    if(saved?.[0]===item.title)return saved[1];
    const full=item.title.trim();
    const text=full.replace(/^[^·|｜]{1,12}\s*[·|｜]\s*/u,match=>/\d/.test(match)?'':match);
    const units=Array.from(text);
    if(units.length<=10)return text;
    // Keep both the source/actor and the final action in older, unlabelled plans.
    return units.slice(0,5).join('')+'…'+units.slice(-3).join('');
  }
  function stageContext(g,map){
    const groups=map?.groups||[];
    const names=new Map(groups.flatMap(a=>a.tasks.map(n=>[n.id,compactName(g,'tasks',n)])));
    const steps=new Map((g.nodes||[]).map(n=>[n.id,n]));
    return {names,steps};
  }
  function phaseBrief(g,map,group,steps){
    if(!group)return '';
    const rows=group.tasks.map((task,i)=>{
      const m=g.milestones?.find(n=>n.id===task.id)||{};
      const who=steps.get(task.id)?.owner_label||m.owner_label||'';
      const picked=g.status==='planning'&&VeecoCanvas.state(g).phaseTask===task.id;
      const body=`<span class="gchat-brief-idx">${String(i+1).padStart(2,'0')}</span>`
        +`<span class="gchat-brief-title">${h(task.title)}</span>`
        +(who?`<span class="gchat-brief-owner">${h(who)}</span>`:'');
      return control('phaseTask',task.id,body,'gchat-brief-row'+(picked?' picked':''),
        `data-version="${h(map.version)}" title="${h(task.title)}" aria-pressed="${picked?'true':'false'}"`);
    }).join('');
    return `<div class="gchat-brief">${rows}</div>`;
  }
  function phasePanel(g,s){
    const map=g?.chat_map;
    if(!map||!s?.phase||s.phase.version!==map.version)return '';
    const group=find(map,'group',s.phase.id);
    if(!group)return '';
    const {names,steps}=stageContext(g,map);
    const ownerCounts=new Map();
    const rows=group.tasks.map((task,i)=>{
      const m=g.milestones?.find(n=>n.id===task.id)||{};
      const book=m.playbook||{};
      const step=steps.get(task.id);
      const ownerType=step?.owner_type||m.owner_type||'agent';
      const who=step?.owner_label||m.owner_label||(ownerType==='me'?t('我','Me'):t('本地 Agent','Local Agent'));
      ownerCounts.set(who,(ownerCounts.get(who)||0)+1);
      const isMe=ownerType==='me'||who==='我';
      const picked=s.phaseTask===task.id;
      const deps=task.deps.map(k=>names.get(k)).filter(Boolean);
      const waitText=deps.length?(deps.length>1?t('全部完成 · ','All · '):'')+deps.join('、'):'';
      const seen=new Set();
      const take=val=>{if(!val||seen.has(val))return '';seen.add(val);return val;};
      const outVal=take(book.output||m.criteria||'');
      const methodVal=take(book.method||m.body||'');
      const metaFacts=[
        [t('所需','Needs'),take(book.resource||book.input)],
        [t('等待','Wait for'),take(waitText)],
        [t('核验','Check'),take(book.test)]
      ].filter(([,v])=>v);
      const stopVal=take(book.stop);
      return `<article class="gchat-pp-task${picked?' picked':''}" data-bot-key="gchat-ptask:${h(task.id)}">
        <div class="gchat-pp-title">
          <span class="gchat-pp-idx">${String(i+1).padStart(2,'0')}</span>
          <div class="gchat-pp-heading">
            <strong>${h(task.title)}</strong>
            ${who?`<span class="gchat-pp-owner${isMe?' is-me':''}">${h(who)}</span>`:''}
          </div>
          ${GoalJourney.action('inspect',t('详情','Details'),task.id,'bgt-btn-text gchat-pp-detail')}
        </div>
        ${outVal?`<div class="gchat-pp-output"><span class="gchat-pp-tag">${t('交付','Output')}</span><p>${h(outVal)}</p></div>`:''}
        ${methodVal?`<p class="gchat-pp-method">${h(methodVal)}</p>`:''}
        ${metaFacts.length?`<dl class="gchat-pp-meta-grid">${metaFacts.map(([k,v])=>`<dt>${k}</dt><dd>${h(v)}</dd>`).join('')}</dl>`:''}
        ${stopVal?`<div class="gchat-pp-stop"><span>${t('暂停条件','Stop when')}</span><p>${h(stopVal)}</p></div>`:''}
      </article>`;
    }).join('');
    const ownerSummary=[...ownerCounts.entries()].map(([k,v])=>`${k} ${v}`).join(' / ');
    const meta=`${group.tasks.length}${t(' 项任务',' tasks')}${ownerSummary?' · '+ownerSummary:''}`;
    const quoteActive=s.quote?.kind==='group'&&s.quote?.id===group.id&&s.quote?.version===map.version;
    const quote=pick(map.version,'group',group.id,t('引用到对话','Quote in chat'),'bgt-btn-text',quoteActive,group.title);
    return `<div class="bgt-rp-stream gchat-pp">
      <div class="gchat-pp-head">
        <div class="gchat-pp-head-main">
          <h3>${h(group.title)}</h3>
          <span class="gchat-pp-meta">${h(meta)}</span>
        </div>
        ${quote}
      </div>
      <div class="gchat-pp-list">${rows}</div>
    </div>`;
  }

  function diagram(g,s,map,live,changes=[]){
    const groups=map.groups;
    if(!groups.length)return '';
    const q=s.quote?.version===map.version?s.quote:null;
    const {names,steps}=stageContext(g,map);
    const title=live?t('当前流程','Current workflow'):map.proposal?t('待核对的变更','Proposed changes'):t('历史方案','Previous plan');
    const meta=groups.length+t(' 个环节',' stages')+' · '+names.size+t(' 项任务',' tasks');
    const planning=g.status==='planning';
    const expanded=!planning||s.graphVersion===map.version;
    const group=planning&&_isBotRightPanelOpen()&&botGoalsState.rpTab==='phase'&&s.phase?.version===map.version?find(map,'group',s.phase.id):null;
    const graph=live&&layout(groups);
    if(!graph){
      return `<details class="gchat-old"><summary>${title} · ${meta}</summary>${groups.map(a=>`<p><b>${h(a.title)}</b>　${a.tasks.map(x=>h(x.title)).join(' · ')}</p>`).join('')}</details>`;
    }
    const selected=new Set(q?.kind==='group'?(find(map,'group',q.id)?.tasks||[]).map(x=>x.id):q?[q.id]:[]);
    const related=new Set();
    for(const direction of ['from','to']){
      const visited=new Set(selected),queue=[...selected];
      while(queue.length){
        const key=queue.pop();
        for(const e of graph.edges){
          if(e[direction]!==key)continue;
          const id=direction==='from'?e.to:e.from;
          related.add(e);
          if(!visited.has(id)){queue.push(id);visited.add(id)}
        }
      }
    }
    const header=groups.map(a=>{
      const active=q?.kind==='group'?q.id===a.id:a.tasks.some(x=>selected.has(x.id));
      const label=h(compactName(g,'phases',a));
      if(!planning)return pick(map.version,'group',a.id,label,'gchat-stage',active,a.title);
      const updated=changes.includes(a.id);
      return control('phaseInfo',a.id,label,'gchat-stage'+(updated?' changed':'')+(group===a?' chosen':''),
        `data-version="${h(map.version)}" title="${h(a.title)}" aria-expanded="${group===a}" aria-label="${h(a.title)}${updated?t('，已调整',', updated'):''}"`);
    }).join('');
    const toggle=planning?control('graph','',expanded?t('收起任务','Hide tasks'):t('查看任务','Show tasks'),
      'gchat-switch',`aria-expanded="${expanded}" data-version="${h(map.version)}"`):'';
    const missingSet=new Set((g.readiness?.structure_missing||[]).map(x=>x.task));
    const cycleSet=new Set((g.readiness?.structure_cycle||[]).map(x=>x.task));
    const slotOf=new Map();
    const columns=graph.columns.map(column=>{
      const items=column.map(n=>{
        if(n.route)return `<span class="gchat-bypass" data-slot="${n.slot}"></span>`;
        slotOf.set(n.id,n.slot);
        const node=steps.get(n.id);
        const st=node?.pending_verify?'review':node?.execution?.status||node?.status;
        const hasIssue=planning&&(missingSet.has(n.id)||cycleSet.has(n.id));
        const status=hasIssue?'attention':st==='done'?'done':st==='running'?'running':['paused','blocked','review'].includes(st)?'attention':'waiting';
        const state={done:t('已交付','Delivered'),running:t('执行中','Running'),attention:t('需关注','Attention'),waiting:t('待启动','Pending')}[status];
        const cadMode=node?.cadence?.mode||n.task?.cadence?.mode;
        const cadBadge=cadMode==='batch'?t(' · 按批',' · Batch'):cadMode==='window'?t(' · 每日',' · Daily'):'';
        const label=compactName(g,'tasks',n.task);
        const body=`<span class="gchat-pin" aria-hidden="true"></span><span class="gchat-name">${h(label)}${cadBadge?`<small class="gchat-cadence">${h(cadBadge)}</small>`:''}</span>`;
        return pick(map.version,'task',n.id,body,'gchat-task is-'+status,selected.has(n.id),n.task.title+cadBadge+' · '+state,n.slot);
      }).join('');
      return `<div class="gchat-rank">${items}</div>`;
    }).join('');
    const suggestedPaths=planning?(g.readiness?.structure_missing||[]).flatMap(item=>
      (item.needs||[]).map(src=>{
        const a=slotOf.get(src),b=slotOf.get(item.task);
        return a&&b?`<path data-from="${h(src)}" data-to="${h(item.task)}" data-route="${a},${b}" class="gchat-suggested"/>`:'';
      })).join(''):'';
    const paths=graph.edges.map(e=>`<path data-from="${h(e.from)}" data-to="${h(e.to)}" data-route="${e.waypoints.map(w=>w.slot).join(',')}" class="${related.has(e)?'lit':''}"/>`).join('')+suggestedPaths;
    const node=q&&q.kind==='task'?find(map,'task',q.id):null;
    const current=node&&steps.get(node.id);
    const linked=node?node.deps.map(id=>names.get(id)).filter(Boolean):[];
    const next=node?graph.edges.filter(e=>e.from===node.id).map(e=>names.get(e.to)):[];
    const help=node?[current?.owner_label,linked.length?t('前置 ','After ')+linked.join('、'):'',next.length?t('后续 ','Next ')+next.join('、'):''].filter(Boolean).join('　·　'):'';
    return `<section class="gchat-map" data-bot-key="diagram:${map.version}" aria-label="${title}">
      <div class="gchat-caption"><strong>${planning?t('主流程','Workflow'):title}</strong>
        ${planning?toggle:`<span>${meta}</span>`}
        <button type="button" class="gchat-expand" data-cmd="botgoalcanvas" data-act="journey" data-j="canvas"
          aria-label="${t('放大流程图','Expand workflow')}" title="${t('放大流程图','Expand workflow')}">
          <svg class="gc-ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M4 10V4h6m4 0h6v6m0 4v6h-6m-4 0H4v-6"/></svg>
        </button></div>
      <div class="gchat-stages${planning?' overview':''}">${header}</div>
      ${phaseBrief(g,map,group,steps)}
      ${expanded?`<div class="gchat-track" tabindex="0" role="group" aria-label="${title}" data-scroll-scope="map-${h(g.id)}-${map.version}"><div class="gchat-dag">
        <svg aria-hidden="true">${paths}</svg>${columns}
      </div></div>`:''}
      ${expanded&&node?`<div class="gchat-foot"><span>${h(help||node.title)}</span>${GoalJourney.action('inspect',t('详情','Details'),node.id,'bgt-btn-text')}</div>`:''}
    </section>`;
  }
  // Rapid direct edits share one review. Never apply a late result over a new revision.
  const checks=new Map();
  function checkEdits(g,immediate=false){
    if(!g?.canvas||g.status!=='planning'||!g.nodes?.length)return;
    const prior=checks.get(g.id);
    if(prior)clearTimeout(prior.timer);
    const exec=_bgtResolveActiveExec();
    const job={revision:g.revision,peer:activePeerId};
    checks.set(g.id,job);
    job.timer=setTimeout(async()=>{
      try{
        if(activePeerId!==job.peer||_bgtGetGoal(g.id)?.revision!==job.revision)return;
        const result=await api('/api/goal/pm-chat',{...exec,goal_id:g.id,revision:job.revision,
          action:'review_changes',request_id:_bgtReqId(),locale:globalThis.ApliotI18n?.getLocale()},{timeoutMs:105000});
        if(activePeerId===job.peer&&checks.get(g.id)===job&&result?.goal)_bgtStoreGoal(result.goal);
      }catch(err){
        if(activePeerId===job.peer&&checks.get(g.id)===job&&_bgtGetGoal(g.id)?.revision===job.revision&&botGoalsState.activeGoalId===g.id)
          toast(t('草稿已保存，本次复核未完成','Draft saved. Review incomplete.'));
      }finally{
        if(checks.get(g.id)===job){
          checks.delete(g.id);
          if(botGoalsState.activeGoalId===g.id&&botState.rightMode==='goal')render();
        }
      }
    },immediate?0:650);
    if(immediate)render();
  }
  async function forget(g,key){
    if(busy(g)||!g.design_notes?.some(n=>n.id===key))return;
    try{
      const result=await api('/api/goal/action',{id:g.id,action:'forget_preference',note_id:key,revision:g.revision});
      _bgtStoreGoal(result.goal);
      if(botGoalsState.activeGoalId===g.id){
        checkEdits(result.goal);
        render();
      }
    }catch(err){toast(err.message);}
  }
  function notes(g){
    if(g.status!=='planning'||!g.design_notes?.length)return '';
    return `<details class="gchat-original gchat-prefs"><summary>${t('偏好与限制','Preferences & limits')} · ${g.design_notes.length}</summary>${noteList(g)}</details>`;
  }
  function noteList(g){
    if(g.status!=='planning'||!g.design_notes?.length)return '';
    return `<div class="gchat-notes" data-bot-key="preferences:${h(g.id)}">

      ${g.design_notes.map(n=>{
        const scope=n.tasks.map(id=>g.nodes?.find(task=>task.id===id)?.title).filter(Boolean).join(' · ');
        const hint=(scope||t('整个专项','Whole goal'))+' · '+n.quote;
        return `<span class="gchat-note" title="${h(hint)}"><span>${h(n.quote)}</span>${control('forget',n.id,'×','gchat-clear',
          `aria-label="${h(t('移除','Remove')+' '+hint)}" ${busy(g)?'disabled':''}`)}</span>`;
      }).join('')}
    </div>`;
  }
  function review(g,report){
    if(checks.get(g.id)?.revision===g.revision)return `<p class="gchat-review" role="status">${t('正在复核改动…','Checking changes…')}</p>`;
    if(!report)return '';
    const tested=report.state==='simulated', fixed=report.corrected||[];
    const assumptions=(g.milestones||[]).filter(n=>tested&&report.feasibility?.[n.id]?.basis==='assumed');
    const status=tested&&report.reused?
      t(`本次复核 ${report.count} 项 · 沿用 ${report.reused} 项`,`Rechecked ${report.count} · Reused ${report.reused}`):
      tested?(fixed.length?t('已调整 '+fixed.length+' 项并复检','Rechecked '+fixed.length+' changes'):
      (assumptions.length?t('流程可走通','Flow walked through'):t('已演练 '+report.count+' 项任务','Rehearsed '+report.count+' tasks'))):
      report.state==='review'?t('演练发现问题','Issue found'):t('草稿待复核','Draft needs review');
    const changed=(report.reviewed||[]).map(id=>g.nodes?.find(task=>task.id===id)?.title).filter(Boolean);
    const lines=[
      [t('本次复核','Rechecked'),changed.join(' · ')],
      [t('牵动上游','Pulled upstream'),(report.pulled_upstreams||[]).join(' · ')],
      [t('未复核上游','Unchecked upstream'),(report.upstream_unchecked||[]).join(' · ')],
      [t('发现的问题','Issue'),report.issue],
      ...(report.changes||[]).map(change=>[change.title,change.updated.join(' · ')]),
      [t('模拟情况','Example'),report.example],
      [t('检查结果','Finding'),report.observed],
      [t('建议','Advice'),report.advice]
    ].filter(([,text])=>text).map(([label,text])=>`<p><b>${h(label)}</b>　${h(text)}</p>`).join('');
    const resources=assumptions.map(n=>{
      const book=n.playbook||{};
      const detail=GoalJourney.action('inspect',t('详情','Details'),n.id,'bgt-btn-text');
      return `<p><b>${h(n.title)}</b>　${h(book.resource)}${detail}<br>
        ${t('验证','Check')} · ${h(book.test)}${book.stop?'　'+t('暂停','Pause')+' · '+h(book.stop):''}</p>`;
    }).join('');
    const pending=assumptions.length?t(' · '+assumptions.length+' 项依据待验证',' · Unverified basis: '+assumptions.length):'';
    const affected=report.missing_feasibility?t(' · 执行依据不足',' · Missing feasibility evidence'):
      report.missing_evidence?t(' · 缺少验收依据',' · Missing acceptance evidence'):
      !tested&&report.affected?' · '+h(report.affected):'';
    return `<details class="gchat-original gchat-review">
      <summary>${t('方案推演','Rehearsal')} · ${h(status)}${affected}${pending}</summary>${resources}
      ${lines}<p>${tested?t('仅用虚构样例检查方案，未验证真实账号或业务效果。','Synthetic only. Access and real outcomes remain unverified.'):
      t('本轮未完成全部检查，已保留草稿。未执行真实操作。','Checks are incomplete. Draft kept. No actions taken.')}</p>
    </details>`;
  }
  function optionsFor(g,s,entry){
    if(s.picks?.mid!==entry.id||s.picks.revision!==g.revision){
      const open=entry.decisions.findIndex(q=>!g.deferred?.some(d=>d.question===q.question&&d.phase_id===q.phase_id));
      s.picks={mid:entry.id,revision:g.revision,open,selected:entry.decisions.map(()=>-1),custom:[]};
    }
    return s.picks;
  }
  function choices(g,s,entry){
    const pick=optionsFor(g,s,entry);
    const disabled=botGoalsState.pmBusy?'disabled':'';
    const count=pick.selected.filter(v=>v>=0).length;
    const fields=entry.decisions.map((q,i)=>{
      const group=g.chat_map?.groups.find(a=>a.id===q.phase_id);
      const scope=group?compactName(g,'phases',group):t('整体方案','Overall plan');
      const held=g.deferred?.some(d=>d.question===q.question&&d.phase_id===q.phase_id);
      const value=pick.selected[i],open=pick.open===i;
      const short=value<0?'':q.options[value]??pick.custom[i];
      const summary=control('unfold',i,`<span class="gchat-scope">${h(scope)}${held&&value<0?t(' · 待定',' · Pending'):''}</span><span>${h(q.question)}</span><span aria-hidden="true">${open?'−':'+'}</span>`,
        'gchat-question',`aria-expanded="${open}" ${disabled}`);
      const answers=[...q.options,t('自定义','Custom')].map((name,k)=>{
        const active=k===value;
        const suggested=k===0?`<small>${t('推荐','Suggested')}</small>`:'';
        return control('decision',i,`<span class="gchat-mark" aria-hidden="true"></span><span>${h(name)}${suggested}</span>`,
          'gchat-option'+(active?' picked':''),`data-option="${k}" aria-pressed="${active}" ${disabled}`);
      }).join('');
      const reason=[q.reason,q.when].filter(Boolean).join(' · ');
      return `<div class="gchat-field" role="group" aria-label="${h(q.question)}">${summary}
        ${open?`${reason?`<small>${h(reason)}</small>`:''}<div class="gchat-picks">${answers}</div>
        ${value===q.options.length?`<input class="bgt-input" data-custom="${i}" aria-label="${h(q.question)}" value="${h(pick.custom[i]||'')}" placeholder="${t('输入你的选择','Your preference')}" maxlength="120" ${disabled}>`:''}`:
        short?`<small>${h(short)}</small>`:''}</div>`;
    }).join('');
    const partial=count<entry.decisions.length;
    const quiet=pick.open<0&&!count;
    const label=count?t('更新方案','Update plan'):t('暂缓决定','Decide later');
    const hint=partial?(count?t('未选项保留待定','Unanswered choices stay open'):t('保留当前草稿','Keep current draft')):t('仅更新草稿','Draft only');
    return `<section class="gchat-decide" data-mid="${h(entry.id)}" data-bot-key="choose:${h(entry.id)}" aria-label="${t('待确认','Your choices')}">
      ${fields}
      ${quiet?'':`<div class="gchat-send-answers">${control('answer','',label,count?'bgt-btn-primary':'bgt-btn-subtle',disabled)}
      <small>${hint}</small></div>`}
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
    let selections,answers,preview=t('提炼待确认项','Identify open decisions');
    if(act!=='clarify'){
      if(!entry?.decisions||entry.id!==el.closest('[data-mid]')?.dataset.mid)return;
      const p=optionsFor(g,s,entry);
      if(act==='unfold'){
        p.open=p.open===+key?-1:+key;
        render();
        document.querySelectorAll('.gchat-question')[key]?.focus({preventScroll:true});
        return;
      }
      if(act==='decision'){
        const k=+el.dataset.option;
        p.selected[key]=p.selected[key]===k?-1:k;
        render();
        const field=document.querySelector('.gchat-decide')?.querySelectorAll('.gchat-field')[key];
        const target=k===entry.decisions[key].options.length?'input':`[data-option="${k}"]`;
        field?.querySelector(target)?.focus();
        return;
      }
      selections=p.selected.map((k,i)=>k<0?{defer:true}:k===entry.decisions[i].options.length?{custom:(p.custom[i]||'').trim()}:k);
      const empty=selections.findIndex(v=>typeof v==='object'&&!v.defer&&!v.custom);
      if(empty>=0){p.open=empty;render();document.querySelector(`.gchat-decide [data-custom="${empty}"]`)?.focus();return}
      answers=entry.decisions.flatMap((q,i)=>selections[i].defer?[]:[{question:q.question,phase_title:g.phases?.find(a=>a.id===q.phase_id)?.title,answer:q.options[selections[i]]??selections[i].custom}]);
      preview=answers.map(q=>q.question+' · '+q.answer).join('\n');
    }
    const signature=JSON.stringify([g.revision,entry?.id,act,selections]);
    const request=s.decisionRetry?.signature===signature?s.decisionRetry.id:_bgtReqId();
    s.decisionRetry={signature,id:request};
    const exec=_bgtResolveActiveExec();
    Object.assign(botGoalsState,{pmBusy:true,pmBusyGoalId:g.id,pmBusySince:Date.now(),pmPendingAnswers:answers,pmPendingUserText:preview});
    s.followChat=true;
    _bgtSyncElapsedTimer();
    render();
    try{
      const res=await send({...exec,goal_id:g.id,revision:g.revision,request_id:request,
        auto_review:!!selections,action:selections?'answer_plan':'clarify_plan',message_id:entry?.id,selections,locale:globalThis.ApliotI18n?.getLocale()},{timeoutMs:105000});
      if(!res)return;
      if(res.goal)_bgtStoreGoal(res.goal);
      if(res?.no_decisions)toast(t('暂无需要你决定的问题，可直接补充偏好。','No open decisions. You can still add preferences.'));
      s.picks=null;s.decisionRetry=null;
    }catch(err){
      toast(err.message);
      await loadBotGoalDetail(g.id,{silent:true});
    }finally{
      Object.assign(botGoalsState,{pmBusy:false,pmBusyGoalId:'',pmBusySince:0,pmPendingAnswers:null,pmPendingUserText:''});
      _bgtSyncElapsedTimer();render();
    }
  }
  function actions(g,s){
    if(!g.nodes?.length||busy(g))return '';
    const latest=g.pm_feed?.at(-1);
    if(latest?.decisions){
      if(!g.deferred?.length||g.deferred.some(q=>!q.phase_id))return '';
      return `<div class="gchat-next">${control('check','',t('核对可先行的环节','Review independent stages'),'bgt-btn-text')}</div>`;
    }
    const trial=g.journey?.runs?.[0];
    if(g.status==='planning'){
      const reviewed=latest?.design_review?.state==='simulated';
      const r=g.readiness;
      const keepClarify=(!reviewed&&!latest?.diagram?.proposal)||(r&&(r.needs_count||r.unverified_count));
      return `<div class="gchat-next">
        ${keepClarify?control('clarify','',t('提炼待确认项','Review open decisions'),'bgt-btn-subtle'):''}
        ${GoalJourney.action('full',reviewed?t('再做一次隔离演练','Rehearse again'):t('隔离试跑','Rehearse'),'','bgt-btn-text')}
        ${control('check','',t('核对并启动','Review launch'),'bgt-btn-text')}
      </div>`;
    }
    if(g.canvas_proposal?.milestones?.length)return control('tab','changes',t('核对方案变更','Review changes'),'bgt-btn-subtle');
    if(g.deferred?.length)return `<div class="gchat-next">${[...new Set(g.deferred.map(q=>q.phase_id))].map(id=>
      control('reviewHeld',id,h(g.phases.find(p=>p.id===id)?.title||id)+t(' · 核对待定项',' · Review pending'),'bgt-btn-subtle')).join('')}</div>`;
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
  function scaleLine(sum){
    if(!sum?.has_target)return '';
    const head=`${sum.target}${sum.unit?' '+sum.unit:''}`;
    if(sum.status==='unit_mismatch')return `${head} · `+t('单位不一致，未核算','Unit mismatch');
    if(sum.status==='unassessed'||!sum.steps?.length)return `${head} · `+t('规模未核算','Scale unassessed');
    const b=sum.bottleneck;
    const cap=b?.per_day_capacity!=null?(b.basis==='given'?`${b.per_day_capacity}/天`:t(`假设 ${b.per_day_capacity}/天`,`assumed ${b.per_day_capacity}/d`)):t('假设 ?/天','assumed ?/d');
    const days=sum.days!=null?t(`约 ${sum.days} 天`,`~${sum.days}d`):t('周期未知','duration unknown');
    const tail=sum.committable?'':sum.exceeds_due?t(' · 超出期限（不可承诺）',' · Exceeds due'):t(' · 含假设（不可承诺）',' · Assumed (not committable)');
    return `${head} ← ${b?.title||''} ${cap} · ${days}${tail}`;
  }
  function criteriaBar(g){
    if(g.status!=='planning')return '';
    const cr=g.criteria||[], sum=g.scale_summary;
    if(!cr.length&&!sum?.has_target)return '';
    const out=cr.length?`<div class="gchat-outcome-line"><b>${t('验收','Criteria')}</b><span>${cr.map(c=>{
      const warn=c.definition_basis==='assumed'?`<small class="gchat-tag-warn">${t('待确认','Unconfirmed')}</small>${control('confirmCriterion',c.id,t('按此口径','Accept'),'bgt-btn-text')}`:'';
      return h(c.text)+warn;
    }).join('；')}</span></div>`:'';
    const sc=sum?.has_target?`<div class="gchat-outcome-line"><b>${t('规模','Scale')}</b><span>${h(scaleLine(sum))}</span></div>`:'';
    return `<div class="gchat-criteria-bar">${out}${sc}</div>`;
  }
  function readinessBar(g){
    const r=g.status==='planning'&&g.readiness;
    if(!r||!(r.needs_count||r.decisions_count||r.unverified_count))return '';
    const chips=[
      r.needs_count?t(`需处理 ${r.needs_count}`,`Needs action ${r.needs_count}`):'',
      r.decisions_count?t(`待你决定 ${r.decisions_count}`,`Decisions ${r.decisions_count}`):'',
      r.unverified_count?t(`待验证 ${r.unverified_count}`,`Unverified ${r.unverified_count}`):''
    ].filter(Boolean).join(' · ');
    const rows=[];
    if(r.stale_review)rows.push(`<p><b>${t('草稿待复核','Stale check')}</b> ${t('方案已改，需重新核对。','Plan changed.')} ${control('recheck','',t('重新核对','Recheck'),'bgt-btn-text')}</p>`);
    for(const m of r.structure_missing||[]){
      const src=m.needs?.[0]||'';
      rows.push(`<p><b>${h(m.title)}</b> ${t('怀疑缺少前置：','Missing input: ')}${h((m.need_titles||[]).join('、'))}
        ${src?control('addDep',src+'|'+m.task,t('加上依赖','Add link'),'bgt-btn-text'):''}
        ${src?control('dismissDep',src+'|'+m.task,t('不需要','Not needed'),'bgt-btn-text'):''}
        ${m.is_root?control('confirmRoot',m.task,t('确认可立即开始','Start at launch'),'bgt-btn-text'):''}</p>`);
    }
    for(const c of r.structure_cycle||[])rows.push(`<p><b>${h(c.title)}</b> ${t('存在循环依赖','Cyclic handoff')}</p>`);
    for(const c of r.criteria_unconfirmed||[])rows.push(`<p><b>${t('验收口径待确认','Unconfirmed criterion')}</b> ${h(c.text)} ${control('confirmCriterion',c.id,t('按此口径','Accept'),'bgt-btn-text')}</p>`);
    if(r.roots?.length)rows.push(`<p><b>${t('启动即开始','Starts at launch')}</b> ${h(r.roots.map(x=>x.title).join('、'))}</p>`);
    if(r.scale_unverified)rows.push(`<p><b>${t('规模待核实','Unverified scale')}</b> ${t('含未实测假设或未知产能，仅可小步试点，不可承诺周期。','Assumed or unknown capacity. Pilot only.')}</p>`);
    for(const f of r.feasibility_assumed||[]){
      rows.push(`<p><b>${h(f.title)}</b> ${h(f.resource)} ${GoalJourney.action('inspect',t('详情','Details'),f.id,'bgt-btn-text')}</p>`);
    }
    for(const d of r.defaults||[]){
      rows.push(`<p><b>${t('已按默认处理','Default applied')}</b> ${h(d.question)} · ${h(d.chosen)} ${control('promoteDefault',d.question,t('改','Change'),'bgt-btn-text')}</p>`);
    }
    return `<details class="gchat-original gchat-ready"><summary>${h(chips)}</summary>${rows.join('')}</details>`;
  }
  function extras(g,report){
    const outcome=g.status==='planning'?(g.criteria||[]).map(c=>c.text).filter(Boolean):[];
    const basis=g.status==='planning'&&(g.summary||outcome.length)?`<details class="gchat-original gchat-basis">
      <summary>${t('思路与验收','Approach & criteria')}</summary>
      ${g.summary?`<p>${h(g.summary)}</p>`:''}${outcome.map(text=>`<p>${h(text)}</p>`).join('')}</details>`:'';
    const content=criteriaBar(g)+readinessBar(g)+basis+review(g,report)+notes(g);
    return content?`<div class="gchat-extras">${content}</div>`:'';
  }
  function feed(g,s){
    const list=g.pm_feed||[], map=g.chat_map, pending=busy(g);
    const attached=map?list.findLastIndex(e=>e.diagram?.version===map.version&&!e.diagram.proposal):-1;
    const legacy=attached<0&&map?.groups?.length&&!list.some(e=>e.diagram)?list.findLastIndex(e=>e.role==='vixi'&&e.kind==='action'&&!e.diagram):-1;
    const history=list.map((entry,i)=>{
      if(entry.role==='user')return `<div class="bgt-v4-user-msg" data-bot-key="pm:${h(entry.id)}">${quoted(entry.quote)}${_renderBotMsgAttachmentsHtml(entry)}${entry.attachments?.length&&entry.image_only?'':userBody(entry.body,entry.answers)}</div>`;
      if(entry.id?.startsWith('pm_init_')&&(pending||list.length>1))return '';
      const compact=entry.diagram||entry.decisions||i===legacy||(map?.groups.length&&attached<0&&i===list.length-1&&g.status==='planning');
      return `<div class="gchat-reply" data-bot-key="pm:${h(entry.id)}">
        <div class="gchat-author">Vixi <small>${h(entry.time_label||'')}</small></div>
        ${planText(entry,compact)}
        ${entry.diagram?diagram(g,s,entry.diagram,i===attached,entry.changes):i===legacy?diagram(g,s,map,true):''}
        ${i===attached||i===legacy?extras(g,g.draft_review||entry.design_review):''}
        ${entry.decisions&&!pending?choices(g,s,entry):''}</div>`;
    }).join('');
    const fallback=attached<0&&legacy<0&&map?.groups?.length?diagram(g,s,map,true):'';
    const sent=pending&&!!(botGoalsState.pmPendingUserText||botGoalsState.pmPendingAttachments?.length);
    const draft=!map?.groups.length&&!pending&&g.status==='planning'?'<div class="gchat-suggest"><button type="button" class="bgt-btn-subtle" data-cmd="botgoaldraftplan" data-key="'+h(g.id)+'">'+t('请 Vixi 拟一版方案','Draft with Vixi')+'</button></div>':'';
    const extra=attached<0&&legacy<0?extras(g,g.draft_review):'';
    return history+fallback+extra+draft+actions(g,s)+(sent?`<div class="bgt-v4-user-msg" data-bot-key="pm:pending-user">${quoted(botGoalsState.pmQuote)}${_renderBotMsgAttachmentsHtml({attachments:botGoalsState.pmPendingAttachments})}${userBody(botGoalsState.pmPendingUserText,botGoalsState.pmPendingAnswers)}</div>`:'')+(pending?working(g):'');
  }
  function center(g,s,toolbar){
    const content=feed(g,s);
    return `<div class="bot-v4-main bgt-center-shell gc-shell gj-shell gchat" data-id="${h(g.id)}" data-bot-key="gchat:${h(g.id)}">
      ${toolbar}
      <div id="bgtRpFeedView" class="gchat-stream" data-scroll-scope="gchat-${h(g.id)}"><div class="gchat-thread">${content}</div></div>
      ${_bgtComposer(g,chip(g,s))}
    </div>`;
  }
  function sync(view,g,s){
    syncGraph(view);
    if(!view.classList.contains('gchat'))return;
    const stream=view.querySelector('.gchat-stream');
    const mark=[g.id,g.pm_feed?.at(-1)?.id,busy(g),g.chat_map?.version].join(':');
    if(!stream)return;
    // Preserve expansion across workspace refreshes for this revision only.
    if(s.disclosures?.revision!==g.revision)s.disclosures={revision:g.revision,open:new Set()};
    const expanded=s.disclosures.open;
    for(const detail of stream.querySelectorAll('.gchat-extras details')){
      const key=detail.className;
      detail.open=expanded.has(key);
      detail.querySelector('summary').onclick=()=>{
        if(detail.open)expanded.delete(key);
        else expanded.add(key);
      };
    }
    for(const input of stream.querySelectorAll('[data-custom]')){
      input.oninput=()=>{if(s.picks)s.picks.custom[input.dataset.custom]=input.value;};
    }
    const first=!stream._chatMark;
    const restore=first&&s.chatPosition?.mark===mark?s.chatPosition:null;
    s.chatPosition=null;
    if(stream._chatMark!==mark){
      stream._chatMark=mark;
      if(first||s.followChat!==false||busy(g)){
        requestAnimationFrame(()=>{
          if(!stream.isConnected||stream._chatMark!==mark)return;
          if(restore){
            stream.scrollTop=restore.top;
            const track=stream.querySelector('.gchat-track');
            if(track)track.scrollLeft=restore.left;
            return;
          }
          const reply=stream.querySelector('.gchat-reply:last-child:has(.gchat-decide,.gchat-map)');
          stream.scrollTop=reply?stream.scrollTop+reply.getBoundingClientRect().top-stream.getBoundingClientRect().top-14:stream.scrollHeight;
        });
      }
    }
    stream.onscroll=()=>{s.followChat=stream.scrollHeight-stream.clientHeight-stream.scrollTop<72};
  }
  function select(g,s,act,key,el){
    if(act==='phaseInfo'||act==='phaseTask'||act==='graph'){
      const version=el.dataset.version;
      if(!version||version!==g.chat_map?.version)return;
      if(act==='graph'){
        s.graphVersion=s.graphVersion===version?'':version;
        s.phase=null;
        s.phaseTask='';
        if(botGoalsState.rpTab==='phase'){
          botGoalsState.rpTab='guide';
          panel(false);
        }
      }else if(act==='phaseTask'){
        const group=g.chat_map.groups.find(a=>a.tasks.some(x=>x.id===key));
        if(!group)return;
        s.phase={id:group.id,version};
        s.phaseTask=key;
        s.graphVersion='';
        botGoalsState.rpTab='phase';
        panel(true);
        render();
        requestAnimationFrame(()=>{
          const target=Array.from(document.querySelectorAll('#botTaskPanel [data-bot-key]')).find(n=>n.dataset.botKey==='gchat-ptask:'+key);
          target?.scrollIntoView({block:'nearest'});
        });
        return;
      }else{
        const active=_isBotRightPanelOpen()&&botGoalsState.rpTab==='phase'&&s.phase?.id===key&&s.phase.version===version;
        if(active){
          s.phase=null;
          s.phaseTask='';
          panel(false);
        }else{
          s.phase={id:key,version};
          s.phaseTask='';
          s.graphVersion='';
          botGoalsState.rpTab='phase';
          panel(true);
        }
      }
      render();
      const button=Array.from(document.querySelectorAll('.gchat-map button')).find(b=>b.dataset.act===act&&b.dataset.key===key);
      button?.focus({preventScroll:true});
      return;
    }
    if(act==='quote'){
      const {kind,version}=el.dataset;
      const node=find(g.chat_map,kind,key);
      if(!node||g.chat_map.version!==version){toast(t('流程已更新，请重新引用','Plan changed. Select again.'));return}
      s.quote={id:key,kind,version,title:node.title};
      if(_botIsNarrow())panel(false);

    }else if(act==='unquote')s.quote=null;

    render();
    document.getElementById('agentInput')?.focus({preventScroll:true});
  }
  return {busy,send,userBody,checkEdits,forget,layout,curve,center,chip,sync,select,isChat,working,quoted,find,decide,panel,phasePanel,toggle,dock};
})();
