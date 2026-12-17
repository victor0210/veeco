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
  let enrichTimer=null,enrichGoal='';
  function progressText({phase,count,reused,attempt,phases,done,total}={}){
    let hint='';
    const labels={
      prepare:t('正在读取目标','is reading the goal'),
      draft:t('正在起草方案','is drafting the plan'),
      adjust:t('正在按你的选择修改方案','is updating the plan'),
      clarify:t('正在整理待确认问题','is listing open questions'),
      image:t('正在查看图片','is reviewing your images'),
      reply:t('正在处理你的消息','is preparing a reply'),
      dependencies:t('正在检查先后顺序','is checking task order'),
      verify_angles:t('正在检查方案细节','is checking plan details'),
      verify_adversarial:t('正在复查风险点','is checking edge cases'),
      hydrate:t('正在补充执行细节','is detailing tasks'),
      review:t('正在检查方案可行性','is checking feasibility'),
      retest:t('正在重新检查方案','is rechecking the plan'),
      save:t('正在保存方案','is saving this turn'),
      sync:t('正在同步最新内容','is refreshing')
    };
    if(phase==='draft'){
      hint=attempt>1
        ?t(`已读取目标 · 正在第 ${attempt} 轮调整`,`Goal read · refining draft (attempt ${attempt})`)
        :t('已读取目标 · 正在拆分阶段和任务','Goal read · breaking down stages and tasks');
    }
    if(phase==='adjust')hint=t('已收到你的选择，只更新方案，不会启动任务','Choices received. Updating the plan without starting tasks.');
    if(phase==='dependencies'&&count>0)hint=t(`已核对 ${phases?phases+' 个阶段 · ':''}${count} 项任务`,`Checked ${count} tasks`);
    if(phase==='verify_angles')hint=total>0&&done>0?t(`已检查 ${done}/${total} 项视角`,`Checked ${done}/${total} views`):t('检查步骤顺序、可行性和人工确认点','Checking order, feasibility & sign-offs');
    if(phase==='verify_adversarial'&&count>0)hint=t(`复查 ${count} 项疑点`,`Checking ${count} flagged items`);
    if(phase==='offline')hint=t('暂时连不上进度，仍在等待回复','Live progress unavailable; still waiting');
    if((phase==='review'||phase==='retest')&&count>0){
      hint=t(`正在检查 ${count} 项任务`,`Checking ${count} task${count===1?'':'s'}`);
      if(reused)hint+=t(` · 沿用 ${reused} 项结果`,` · Reusing ${reused}`);
      if(attempt>1)hint+=t(` · 第 ${attempt} 次补充检查`,` · Follow-up ${attempt}`);
    }
    return ['Vixi '+(labels[phase]||t('正在处理你的消息','is processing your message')),hint];
  }
  function stepLabel(step){
    const ph=step?.phase||'';
    const map={
      prepare:t('读取目标信息','Read goal info'),
      draft:t('拆分阶段和任务','Break down stages & tasks'),
      adjust:t('按你的选择更新方案','Update plan from choices'),
      clarify:t('整理待确认问题','List open questions'),
      image:t('查看上传图片','Inspect uploaded images'),
      reply:t('生成回复与建议','Prepare reply'),
      dependencies:t('检查先后顺序','Check task order'),
      verify_angles:t('检查方案细节','Check plan details'),
      verify_adversarial:t('复查风险点','Check risk points'),
      hydrate:t('补充执行细节','Fill in task details'),
      review:t('检查方案可行性','Check feasibility'),
      retest:t('重新检查方案','Recheck revised plan'),
      save:t('保存并更新界面','Save & update UI'),
      sync:t('同步最新内容','Sync conversation')
    };
    return map[ph]||t('处理当前回合','Process turn');
  }
  function stepMeta(step){
    const ph=step?.phase||'';
    if(ph==='draft'||ph==='dependencies'){
      if(step.phases&&step.count)return t(`${step.phases} 阶段 · ${step.count} 节点`,`${step.phases} stages · ${step.count} tasks`);
      if(step.attempt>1)return t(`第 ${step.attempt} 轮修正`,`Attempt ${step.attempt}`);
      if(ph==='draft'&&step.status==='running')return t('已读取目标','Goal read');
    }
    if(ph==='verify_angles'&&step.total>0)return step.done>0?`${step.done}/${step.total}`:t('3 视角','3 angles');
    if(ph==='verify_adversarial'&&step.count>0)return t(`${step.count} 项疑点`,`${step.count} items`);
    if((ph==='review'||ph==='retest')&&step.count>0)return t(`${step.count} 项任务`,`${step.count} tasks`);
    return '';
  }
  function renderSteps(steps){
    if(!Array.isArray(steps)||!steps.length)return '';
    const checkSvg='<svg class="gchat-step-check" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3.5 8.5L6.5 11.5L12.5 4.5"/></svg>';
    const rows=steps.map(st=>{
      const done=st.status==='done';
      const meta=stepMeta(st);
      const sec=done?`${Math.max(0,Math.round(Number(st.duration_ms||0)/1000))}s`:'';
      const sinceMs=(botGoalsState.pmBusySince||Date.now())+Number(st.started_ms||0);
      const timerHtml=done
        ?`<time class="gchat-step-dur">${sec}</time>`
        :`<time class="gchat-step-dur" data-gchat-step-elapsed="${Math.round(sinceMs)}">0s</time>`;
      const iconHtml=done?`<span class="gchat-step-ico is-done">${checkSvg}</span>`:'<span class="gchat-step-ico is-running"><span class="a2ui-tool-live-dot"></span></span>';
      return `<li class="gchat-step ${done?'is-done':'is-running'}">${iconHtml}<span class="gchat-step-name">${h(stepLabel(st))}</span>${meta?`<span class="gchat-step-meta">${h(meta)}</span>`:''}${timerHtml}</li>`;
    }).join('');
    return `<ol class="gchat-steps">${rows}</ol>`;
  }
  function working(g){
    const cur=turn?.goal===g.id?turn:null;
    const st=cur?.status;
    const [label,hint]=progressText(st);
    const stepsHtml=renderSteps(cur?.lastSteps||(st?.phase?[{phase:st.phase,status:'running',started_ms:0,count:st.count||0,reused:st.reused||0,attempt:st.attempt||0,phases:st.phases||0,done:st.done||0,total:st.total||0}]:[]));
    const sec=Math.max(0,Math.floor((Date.now()-botGoalsState.pmBusySince)/1000));
    return `<div class="gchat-work" role="status" data-working-goal="${h(g.id)}" data-bot-key="working:${botGoalsState.pmBusySince}">
      ${A2UI_LIVE_THINK_GLYPH}
      <span class="gchat-line"><span class="gchat-current" aria-live="polite">${h(label)}</span><time data-bgt-elapsed aria-hidden="true">${sec}s</time></span>
      <div class="gchat-steps-wrap">${stepsHtml}</div>
      <small class="gchat-work-note">${h(hint)}</small></div>`;
  }
  async function send(payload,opts={}){
    const {goal_id,request_id}=payload;
    const peerId=activePeerId;
    const watch_id=_bgtReqId();
    const current=turn={goal:goal_id,peer:peerId,lastSteps:[]};
    const stale=()=>turn!==current||activePeerId!==peerId;
    const controller=new AbortController();
    let timer,misses=0;
    function show(status){
      if(stale()||!busy({id:goal_id}))return;
      current.status=status;
      if(Array.isArray(status?.steps)&&status.steps.length){
        current.lastSteps=status.steps;
      }else if(status?.phase&&status.phase!=='offline'){
        const prev=current.lastSteps||[];
        const nowRel=Math.max(0,Date.now()-(botGoalsState.pmBusySince||Date.now()));
        const last=prev.at(-1);
        if(!last||last.phase!==status.phase){
          current.lastSteps=[
            ...prev.map(x=>x.status==='running'?{...x,status:'done',duration_ms:Math.max(0,nowRel-(x.started_ms||0))}:x),
            {phase:status.phase,status:'running',started_ms:nowRel,count:status.count||0,reused:status.reused||0,attempt:status.attempt||0,phases:status.phases||0,done:status.done||0,total:status.total||0}
          ];
        }else{
          last.count=status.count||0;last.reused=status.reused||0;last.attempt=status.attempt||0;
        }
      }
      const row=document.querySelector('.gchat-work');
      if(row?.dataset.workingGoal!==goal_id)return;
      const [label,hint]=progressText(status);
      const stream=row.closest('.gchat-stream');
      const name=row.querySelector('.gchat-current');
      const wrap=row.querySelector('.gchat-steps-wrap');
      const detail=row.querySelector('.gchat-work-note');
      if(!name||!detail)return;
      const nextSteps=renderSteps(current.lastSteps);
      if(name.textContent===label&&detail.textContent===hint&&(!wrap||wrap.innerHTML===nextSteps))return;
      const pinned=stream&&stream.scrollHeight-stream.scrollTop-stream.clientHeight<40;
      if(name.textContent!==label)name.textContent=label;
      if(detail.textContent!==hint)detail.textContent=hint;
      if(wrap&&wrap.innerHTML!==nextSteps)wrap.innerHTML=nextSteps;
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
      const result=await api('/api/goal/pm-chat',{...payload,watch_id},{timeoutMs:360000,...opts,peerId});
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
    const maxLen=kind==='phases'?8:10;
    const saved=g.chat_labels?.[kind+':'+item.id];
    if(saved?.[0]===item.title&&saved[1]){
      const su=Array.from(String(saved[1]).trim());
      if(su.length<=maxLen)return su.join('');
    }
    const full=item.title.trim();
    const text=full.replace(/^[^·|｜]{1,12}\s*[·|｜]\s*/u,match=>/\d/.test(match)?'':match);
    const units=Array.from(text);
    if(units.length<=maxLen)return text;
    if(kind==='phases')return units.slice(0,maxLen-1).join('')+'…';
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
    const s=VeecoCanvas.state(g);
    const stageIdx=map.groups.findIndex(gr=>gr.id===group.id);
    const totalStages=map.groups.length;
    const prevStage=stageIdx>0?map.groups[stageIdx-1]:null;
    const nextStage=stageIdx>=0&&stageIdx<totalStages-1?map.groups[stageIdx+1]:null;
    const quoteActive=s.quote?.kind==='group'&&s.quote?.id===group.id&&s.quote?.version===map.version;
    const quoteBtn=pick(map.version,'group',group.id,quoteActive?t('已引用到对话','Quoted in chat'):t('引用到对话','Quote in chat'),'bgt-btn-text',quoteActive,group.title);
    const rows=group.tasks.map((task,i)=>{
      const m=g.milestones?.find(n=>n.id===task.id)||{};
      const who=steps.get(task.id)?.owner_label||m.owner_label||'';
      const picked=g.status==='planning'&&s.phaseTask===task.id;
      const body=`<span class="gchat-brief-idx">${String(i+1).padStart(2,'0')}</span>`
        +`<span class="gchat-brief-title">${h(task.title)}</span>`
        +(who?`<span class="gchat-brief-owner">${h(who)}</span>`:'');
      return control('phaseTask',task.id,body,'gchat-brief-row'+(picked?' picked':''),
        `data-version="${h(map.version)}" title="${h(task.title)}" aria-pressed="${picked?'true':'false'}"`);
    }).join('');
    const nav=totalStages>1?`<div class="gchat-brief-foot">
      ${prevStage?control('phaseInfo',prevStage.id,'‹ '+t('上一阶段：','Prev: ')+h(compactName(g,'phases',prevStage)),'bgt-btn-text',`data-version="${h(map.version)}"`):''}
      ${nextStage?control('phaseInfo',nextStage.id,t('下一阶段：','Next: ')+h(compactName(g,'phases',nextStage))+' ›','bgt-btn-text gchat-brief-next',`data-version="${h(map.version)}"`):''}
    </div>`:'';
    const stagePrefix=totalStages>1?t(`第 ${stageIdx+1}/${totalStages} 阶段 · `,`Stage ${stageIdx+1}/${totalStages} · `):'';
    return `<div class="gchat-brief"><div class="gchat-brief-head"><span>${stagePrefix}${h(group.title)}</span>${quoteBtn}</div>${rows}${nav}</div>`;
  }
  function taskPanel(g,s){
    const map=g?.chat_map;
    if(!map||!s?.phaseTask)return '';
    const all=map.groups.flatMap((gr,gi)=>gr.tasks.map((tk,ti)=>({gr,gi,tk,ti})));
    const gIdx=all.findIndex(x=>x.tk.id===s.phaseTask);
    if(gIdx<0)return '';
    const {gr:group,gi:stageIdx,tk:task}=all[gIdx];
    const {names,steps}=stageContext(g,map);
    const m=g.milestones?.find(n=>n.id===task.id)||{};
    const book=m.playbook||{};
    const step=steps.get(task.id);
    const ownerType=step?.owner_type||m.owner_type||'agent';
    const who=step?.owner_label||m.owner_label||(ownerType==='me'?t('我','Me'):t('本地 Agent','Local Agent'));
    const cadMode=step?.cadence?.mode||m.cadence?.mode;
    const cadText=cadMode==='batch'?t('按批执行','Batch'):cadMode==='window'?t('每日窗口 ','Daily ')+(m.cadence?.at||'18:00'):'';
    const deps=task.deps.map(k=>names.get(k)).filter(Boolean);
    const waitText=deps.length?(deps.length>1?t('全部完成 · ','All · '):'')+deps.join('、'):'';
    const seen=new Set();
    const take=val=>{if(!val||seen.has(val))return '';seen.add(val);return String(val);};
    const outputText=take(book.output||m.criteria||'');
    const methodText=take(book.method||m.body||'');
    const needsText=take(book.resource||book.input);
    const waitVal=take(waitText);
    const checkText=take(book.test);
    const stopText=take(book.stop);
    const detailRows=[
      [t('做法','Method'),methodText],
      [t('所需','Needs'),needsText],
      [t('等待','Wait for'),waitVal],
      [t('核验','Check'),checkText],
    ].filter(([,v])=>v);
    const detailKey='tf:'+task.id;
    const moreOpen=s.disclosures?.revision===g.revision&&s.disclosures.open.has(detailKey);
    const trialRun=g.journey?.runs?.[0]?.current?g.journey.runs[0]:null;
    const trialChk=trialRun?.checks?.find(c=>c.id===task.id);
    const rep=g.draft_review||g.pm_feed?.at(-1)?.design_review;
    const finding=(rep?.verifier_findings||[]).find(f=>f?.node_id===task.id&&f?.verdict==='confirmed'&&f?.reason);
    const chkMap={ok:[t('模拟通过','Simulated'),'is-ok'],revise:[t('需修正','Revise'),'is-warn'],held:[t('等待上游','Held'),''],unknown:[t('待实证','Unverified'),'']};
    let findingHtml='';
    if(trialChk&&trialChk.result&&trialChk.result!=='ok'){
      const [lbl,cls]=chkMap[trialChk.result]||[trialChk.result,''];
      const msg=trialChk.sample?.check||trialChk.sample?.output||(trialChk.unsafe?t('外部动作由 Agent 自动执行，建议改为人工确认','External action assigned to Agent; add human confirmation'):trialChk.result==='held'?t('依赖的上游节点尚未通过','Blocked by an upstream node'):t('缺少实证样本','No verification sample yet'));
      const fixBtn=trialChk.result==='revise'?control('fixIssue',task.id,t('让 Vixi 修','Ask Vixi to fix'),'bgt-btn-text',`data-prompt="${h(t(`请帮我修改任务「${task.title}」的演练问题：${msg}`,`Fix trial issue on "${task.title}": ${msg}`))}"`):'';
      findingHtml=`<div class="gchat-tf-card ${cls}"><div class="gchat-tf-card-head"><span class="gchat-tf-label">${t('演练检查','Trial check')} · ${h(lbl)}</span>${fixBtn}</div><p>${h(msg)}</p></div>`;
    }else if(finding){
      const fixBtn=control('fixIssue',task.id,t('让 Vixi 修','Ask Vixi to fix'),'bgt-btn-text',`data-prompt="${h(t(`请帮我修改任务「${task.title}」的检查问题：${finding.reason}`,`Fix review issue on "${task.title}": ${finding.reason}`))}"`);
      findingHtml=`<div class="gchat-tf-card is-warn"><div class="gchat-tf-card-head"><span class="gchat-tf-label">${t('AI 体检发现','Review finding')}</span>${fixBtn}</div><p>${h(finding.reason)}</p></div>`;
    }else if(trialChk?.result==='ok'){
      findingHtml=`<div class="gchat-tf-card is-ok"><div class="gchat-tf-card-head"><span class="gchat-tf-label">${t('演练检查','Trial check')} · ${t('模拟通过','Simulated')}</span></div><p>${h(trialChk.sample?.check||t('交接与核验通过推演','Handoff and check passed simulation'))}</p></div>`;
    }
    const prevId=gIdx>0?all[gIdx-1].tk.id:'';
    const nextId=gIdx<all.length-1?all[gIdx+1].tk.id:'';
    const quoteActive=s.quote?.kind==='task'&&s.quote?.id===task.id&&s.quote?.version===map.version;
    const quote=pick(map.version,'task',task.id,quoteActive?t('已引用到对话','Quoted in chat'):t('引用到对话','Quote in chat'),'bgt-btn-subtle',quoteActive,task.title);
    const editBtn=g.status==='planning'?`<button type="button" class="bgt-btn-subtle" data-cmd="botgoaleditnodeopen" data-goal="${h(g.id)}" data-node="${h(task.id)}">${t('编辑任务','Edit task')}</button>`:'';
    const crumbPrefix=map.groups.length>1?t(`第 ${stageIdx+1}/${map.groups.length} 阶段 · `,`Stage ${stageIdx+1}/${map.groups.length} · `):'';
    return `<div class="bgt-rp-stream gchat-task-focus" data-bot-key="gchat-ptask:${h(task.id)}">
      <div class="gchat-tf-crumb">
        <span>${crumbPrefix}${h(compactName(g,'phases',group))}</span>
        <div class="gchat-tf-pager">
          <button type="button" class="bgt-btn-text" ${prevId?`data-cmd="botgoalcanvas" data-act="phaseTask" data-key="${h(prevId)}" data-version="${h(map.version)}"`:'disabled'} aria-label="${t('上一项','Previous')}">‹</button>
          <span>${gIdx+1}/${all.length}</span>
          <button type="button" class="bgt-btn-text" ${nextId?`data-cmd="botgoalcanvas" data-act="phaseTask" data-key="${h(nextId)}" data-version="${h(map.version)}"`:'disabled'} aria-label="${t('下一项','Next')}">›</button>
        </div>
      </div>
      <div class="gchat-tf-title">
        <h3>${h(task.title)}</h3>
        <div class="gchat-tf-badges">
          ${who?`<span class="gchat-tf-badge${ownerType==='me'?' is-me':''}">${h(who)}</span>`:''}
          ${cadText?`<span class="gchat-tf-badge">${h(cadText)}</span>`:''}
        </div>
      </div>
      ${findingHtml}
      ${outputText?`<div class="gchat-tf-card"><span class="gchat-tf-label">${t('要交什么','Deliverable')}</span><p>${h(outputText)}</p></div>`:''}
      ${stopText?`<div class="gchat-tf-card is-warn"><span class="gchat-tf-label">${t('风险 / 暂停条件','Stop when / risk')}</span><p>${h(stopText)}</p></div>`:''}
      ${detailRows.length?`<details class="gchat-tf-more" data-disc="${h(detailKey)}"${moreOpen?' open':''}><summary>${t('查看执行细则','Execution details')} <small>${detailRows.map(([k])=>h(k)).join(' · ')}</small></summary><dl class="gchat-tf-grid">${detailRows.map(([k,v])=>`<dt>${h(k)}</dt><dd>${h(v)}</dd>`).join('')}</dl></details>`:''}
      <div class="gchat-tf-actions">${quote}${editBtn}</div>
    </div>`;
  }
  function contextPanel(g,s,mode){
    if(mode==='criteria'){
      const cr=g.criteria||[],sum=g.scale_summary;
      const scHtml=sum?.has_target?`<p class="gchat-ctx-scale"><b>${t('规模估算','Scale')}</b> ${h(scaleLine(sum))}</p>`:'';
      const list=cr.length?cr.map(c=>{
        const unconf=c.definition_basis==='assumed';
        return `<div class="gchat-ctx-item">
          <div class="gchat-ctx-item-head">
            <span class="gchat-ctx-tag${unconf?' is-warn':''}">${unconf?t('待确认','Open'):t('已确认','Confirmed')}</span>
            ${unconf&&g.status==='planning'?control('confirmCriterion',c.id,t('同意','Accept'),'bgt-btn-text'):''}
          </div>
          <p>${h(c.text)}</p>
        </div>`;
      }).join(''):`<p class="gchat-ctx-empty">${t('暂无完成标准，可在对话中补充。','No success criteria yet.')}</p>`;
      return `<div class="bgt-rp-stream gchat-ctx-list">${scHtml}${list}</div>`;
    }
    if(mode==='checks'){
      const r=g.status==='planning'&&g.readiness;
      const rows=[];
      if(r?.stale_review)rows.push(`<div class="gchat-ctx-item"><div class="gchat-ctx-item-head"><span class="gchat-ctx-tag is-warn">${t('方案已改动','Plan changed')}</span>${control('recheck','',t('重新检查','Recheck'),'bgt-btn-text')}</div><p>${t('方案有变动，建议重新检查一次。','Plan changed since last check.')}</p></div>`);
      for(const m of r?.structure_missing||[]){
        const src=m.needs?.[0]||'';
        rows.push(`<div class="gchat-ctx-item"><p><b>${h(m.title)}</b> ${t('可能还需要先完成：','May need first: ')}${h((m.need_titles||[]).join('、'))}</p><div class="gchat-ctx-acts">${src?control('addDep',src+'|'+m.task,t('连上顺序','Add link'),'bgt-btn-text'):''}${src?control('dismissDep',src+'|'+m.task,t('不需要','Not needed'),'bgt-btn-text'):''}${m.is_root?control('confirmRoot',m.task,t('可直接开始','Start right away'),'bgt-btn-text'):''}</div></div>`);
      }
      for(const c of r?.structure_cycle||[])rows.push(`<div class="gchat-ctx-item"><p><b>${h(c.title)}</b> ${t('存在互相等待','Circular dependency')}</p></div>`);
      for(const c of r?.criteria_unconfirmed||[])rows.push(`<div class="gchat-ctx-item"><div class="gchat-ctx-item-head"><span class="gchat-ctx-tag is-warn">${t('标准待确认','Unconfirmed criterion')}</span>${control('confirmCriterion',c.id,t('同意','Accept'),'bgt-btn-text')}</div><p>${h(c.text)}</p></div>`);
      if(r?.roots?.length)rows.push(`<div class="gchat-ctx-item"><span class="gchat-ctx-tag">${t('首批开始','Starts first')}</span><p>${h(r.roots.map(x=>x.title).join('、'))}</p></div>`);
      if(r?.scale_unverified)rows.push(`<div class="gchat-ctx-item"><span class="gchat-ctx-tag is-warn">${t('规模未核实','Unverified scale')}</span><p>${t('规模估算里还有假设项，建议先小步试点。','Contains estimates; pilot first.')}</p></div>`);
      for(const f of r?.feasibility_assumed||[])rows.push(`<div class="gchat-ctx-item"><p><b>${h(f.title)}</b> · ${h(f.resource)}</p>${control('phaseTask',f.id,t('查看任务','Open task'),'bgt-btn-text',`data-version="${h(g.chat_map?.version||'')}"`)}</div>`);
      for(const d of r?.defaults||[])rows.push(`<div class="gchat-ctx-item"><p><b>${t('已按推荐处理','Default used')}</b> ${h(d.question)} · ${h(d.chosen)}</p>${control('promoteDefault',d.question,t('修改','Change'),'bgt-btn-text')}</div>`);
      if(g.design_notes?.length)rows.push(`<div class="gchat-ctx-item"><span class="gchat-ctx-tag">${t('要求与偏好','Preferences & limits')}</span>${noteList(g)}</div>`);
      if(!rows.length)rows.push(`<p class="gchat-ctx-empty">${t('当前没有待确认事项。','Nothing pending before launch.')}</p>`);
      return `<div class="bgt-rp-stream gchat-ctx-list">${rows.join('')}</div>`;
    }
    if(mode==='reviewCtx'){
      const rep=g.draft_review||g.pm_feed?.at(-1)?.design_review;
      const enr=g.bg_enrichment;
      const parts=[];
      if(g.summary)parts.push(`<div class="gchat-ctx-item"><span class="gchat-ctx-tag">${t('整体思路','Approach')}</span><p>${h(g.summary)}</p></div>`);
      if(enr?.hydrating||enr?.verifying){
        const msg=enr.hydrating?t(`后台正在补充各阶段细节（${enr.hydrated_phases||0}/${enr.total_phases||0}）…`,`Filling in stage details (${enr.hydrated_phases||0}/${enr.total_phases||0})…`):t('正在检查整套方案…','Checking the overall plan…');
        parts.push(`<div class="gchat-ctx-item"><span class="gchat-ctx-tag">${t('后台进度','In progress')}</span><p>${h(msg)}</p></div>`);
      }
      if(rep){
        if(rep.issue)parts.push(`<div class="gchat-ctx-item"><span class="gchat-ctx-tag is-warn">${t('发现的问题','Issue')}</span><p>${h(rep.issue)}</p></div>`);
        for(const ch of rep.changes||[])parts.push(`<div class="gchat-ctx-item"><span class="gchat-ctx-tag">${h(ch.title||'')}</span><p>${h((ch.updated||[]).join(' · '))}</p></div>`);
        if(rep.example)parts.push(`<div class="gchat-ctx-item"><span class="gchat-ctx-tag">${t('模拟案例','Example')}</span><p>${h(rep.example)}</p></div>`);
        if(rep.observed)parts.push(`<div class="gchat-ctx-item"><span class="gchat-ctx-tag">${t('检查结果','Finding')}</span><p>${h(rep.observed)}</p></div>`);
        if(rep.advice)parts.push(`<div class="gchat-ctx-item"><span class="gchat-ctx-tag${rep.state==='review'?' is-warn':''}">${t('检查建议','Advice')}</span><p>${h(rep.advice)}</p></div>`);
        const assumptions=(g.milestones||[]).filter(n=>rep.state==='simulated'&&rep.feasibility?.[n.id]?.basis==='assumed');
        for(const n of assumptions){
          const book=n.playbook||{};
          parts.push(`<div class="gchat-ctx-item"><div class="gchat-ctx-item-head"><span class="gchat-ctx-tag">${h(n.title)}</span>${control('phaseTask',n.id,t('查看任务','Open task'),'bgt-btn-text',`data-version="${h(g.chat_map?.version||'')}"`)}</div><p>${h([book.resource,book.test?`${t('检查','Check')}: ${book.test}`:''].filter(Boolean).join(' · '))}</p></div>`);
        }
      }
      const nodeNames=new Map((g.nodes||[]).map(n=>[n.id,n.title]));
      for(const f of rep?.verifier_findings||[]){
        if(!f?.reason)continue;
        const label=nodeNames.get(f.node_id)||f.node_id||'';
        parts.push(`<div class="gchat-ctx-item"><span class="gchat-ctx-tag${f.verdict==='confirmed'?' is-warn':''}">${h(label)} · ${h(f.verdict||'')}</span><p>${h(f.reason)}</p></div>`);
      }
      if(g.status==='planning')parts.push(`<div class="gchat-tf-actions">${control('recheck','',t('重新检查','Recheck'),'bgt-btn-subtle')}</div>`);
      return `<div class="bgt-rp-stream gchat-ctx-list">${parts.join('')||`<p class="gchat-ctx-empty">${t('暂无检查记录。','No check details yet.')}</p>`}</div>`;
    }
    return '';
  }

  function diagram(g,s,map,live,changes=[]){
    const groups=map.groups;
    if(!groups.length)return '';
    const q=s.quote?.version===map.version?s.quote:null;
    const {names,steps}=stageContext(g,map);
    const title=live?t('当前流程','Current workflow'):map.proposal?t('待核对的变更','Proposed changes'):t('历史方案','Previous plan');
    const meta=groups.length+t(' 个环节',' stages')+' · '+names.size+t(' 项任务',' tasks');
    const planning=g.status==='planning';
    const expanded=!planning||s.graphVersion===map.version||(Boolean(s.graphVersion)&&s.graphRevision===g.revision);
    const openStage=(s.stageOpen?.version===map.version||(s.stageOpen?.id&&s.stageOpen?.revision===g.revision))?find(map,'group',s.stageOpen.id):null;
    const drawerGroup=planning&&_isBotRightPanelOpen()&&['taskFocus','phase'].includes(botGoalsState.rpTab)&&(s.phase?.version===map.version||(s.phase?.id&&s.phase?.revision===g.revision))?find(map,'group',s.phase.id):null;
    const group=openStage;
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
    const header=groups.map((a,i)=>{
      const active=q?.kind==='group'?q.id===a.id:a.tasks.some(x=>selected.has(x.id));
      const label=h(compactName(g,'phases',a));
      if(!planning)return pick(map.version,'group',a.id,label,'gchat-stage',active,a.title);
      const updated=changes.includes(a.id);
      const isChosen=(openStage===a)||(drawerGroup===a);
      const num=`<span class="gchat-stage-num">${String(i+1).padStart(2,'0')}</span>`;
      const dot=updated?'<span class="gchat-stage-dot" aria-hidden="true"></span>':'';
      return control('phaseInfo',a.id,`${num}<span class="gchat-stage-lbl">${label}</span>${dot}`,'gchat-stage'+(updated?' changed':'')+(isChosen?' chosen':''),
        `data-version="${h(map.version)}" title="${h(a.title)}" aria-expanded="${openStage===a}" aria-label="${h(a.title)}${updated?t('，已调整',', updated'):''}"`);
    }).join('');
    const toggle=planning?control('graph','',expanded?t('收起流程图','Hide graph'):t('查看流程图','Show graph'),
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
      <div class="gchat-caption"><strong>${planning?t('执行步骤','Workflow'):title}</strong>
        ${planning?`<span class="gchat-caption-meta">${meta}</span>${toggle}`:`<span>${meta}</span>`}
        <button type="button" class="gchat-expand" data-cmd="botgoalcanvas" data-act="journey" data-j="canvas"
          aria-label="${t('全屏流程图','Fullscreen workflow')}" title="${t('全屏流程图','Fullscreen workflow')}">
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
          action:'review_changes',request_id:_bgtReqId(),locale:globalThis.ApliotI18n?.getLocale()},{timeoutMs:360000});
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
  function forget(g,key){
    if(busy(g)||!g.design_notes?.some(n=>n.id===key))return;
    api('/api/goal/action',{id:g.id,action:'forget_preference',note_id:key,revision:g.revision}).then(result=>{
      _bgtStoreGoal(result.goal);
      if(botGoalsState.activeGoalId===g.id){
        checkEdits(result.goal);
        render();
      }
    }).catch(err=>toast(err.message));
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
  const cleanMetaText=txt=>String(txt||'').replace(/\s*[（(]M\d+[）)]/g,'').trim();
  function isChoiceAnswered(p,entry,i){
    const v=p.selected[i];
    if(v<0)return false;
    if(v===entry.decisions[i].options.length)return Boolean((p.custom[i]||'').trim());
    return true;
  }
  function nextChoiceStep(p,entry,fromIdx){
    const n=entry.decisions.length;
    for(let i=fromIdx+1;i<n;i++)if(!isChoiceAnswered(p,entry,i)&&!p.skipped?.[i])return i;
    for(let i=0;i<fromIdx;i++)if(!isChoiceAnswered(p,entry,i)&&!p.skipped?.[i])return i;
    return n>1?n:0;
  }
  function optionsFor(g,s,entry){
    if(s.picks?.mid!==entry.id||s.picks.revision!==g.revision){
      const open=entry.decisions.findIndex(q=>!g.deferred?.some(d=>d.question===q.question&&d.phase_id===q.phase_id));
      s.picks={mid:entry.id,revision:g.revision,open,selected:entry.decisions.map(()=>-1),skipped:entry.decisions.map(()=>false),custom:[]};
    }
    return s.picks;
  }
  function choices(g,s,entry){
    const pick=optionsFor(g,s,entry);
    const disabled=botGoalsState.pmBusy?'disabled':'';
    const N=entry.decisions.length;
    const count=entry.decisions.filter((_,i)=>isChoiceAnswered(pick,entry,i)).length;
    const stepPills=N>1?`<div class="gchat-sf-steps">${entry.decisions.map((_,i)=>{
      const done=isChoiceAnswered(pick,entry,i);
      const skip=pick.skipped?.[i]&&!done;
      const cur=pick.open===i;
      const cls='gchat-sf-step'+(cur?' is-current':'')+(done?' is-done':'')+(skip?' is-skip':'');
      return control('unfold',i,done?'✓':String(i+1),cls,`title="${h(entry.decisions[i].question)}" aria-current="${cur?'step':'false'}" ${disabled}`);
    }).join('')}</div>`:'';

    if(pick.open<0){
      return `<section class="gchat-decide" data-mid="${h(entry.id)}" data-bot-key="choose:${h(entry.id)}" aria-label="${t('待确认','Your choices')}">
        <div class="gchat-sf-collapsed">
          <span>${t(`已暂缓 ${N} 个待确认问题`,`${N} open question${N===1?'':'s'} held`)}</span>
          ${control('unfold',0,t('展开逐题确认','Answer now'),'bgt-btn-subtle',disabled)}
        </div>
      </section>`;
    }

    const errHtml=pick.error?`<div class="gchat-sf-error" role="alert">${h(pick.error)}</div>`:'';
    if(pick.open>=N&&N>1){
      const rows=entry.decisions.map((q,i)=>{
        const v=pick.selected[i];
        const chosen=isChoiceAnswered(pick,entry,i)?(q.options[v]??pick.custom[i]):'';
        return control('unfold',i,
          `<span class="gchat-sf-sum-idx">${i+1}.</span>`
          +`<span class="gchat-sf-sum-q">${h(q.question)}</span>`
          +`<span class="gchat-sf-sum-a${chosen?'':' is-skip'}">${h(chosen||t('先跳过','Skipped'))}</span>`
          +`<span class="gchat-sf-sum-edit">${t('修改','Edit')}</span>`,
          'gchat-sf-sum-row',disabled);
      }).join('');
      const submitLbl=count?t('按选择更新','Update plan'):t('全部先跳过','Skip all');
      return `<section class="gchat-decide" data-mid="${h(entry.id)}" data-bot-key="choose:${h(entry.id)}" aria-label="${t('待确认','Your choices')}">
        <div class="gchat-sf-head">
          <span class="gchat-sf-counter">${t(`已选 ${count} / ${N} 项`,`${count} / ${N} selected`)}</span>
          ${stepPills}
        </div>
        <div class="gchat-sf-summary">${rows}</div>
        ${errHtml}
        <div class="gchat-send-answers gchat-sf-submit-row">
          ${control('answer','',submitLbl,(count?'bgt-btn-primary':'bgt-btn-subtle')+' gchat-sf-submit',disabled)}
        </div>
      </section>`;
    }

    const idx=Math.max(0,Math.min(N-1,pick.open));
    const q=entry.decisions[idx];
    const groups=g.chat_map?.groups||[];
    const gIdx=groups.findIndex(a=>a.id===q.phase_id);
    const scope=gIdx>=0?t(`第 ${gIdx+1} 阶段 · `,`Stage ${gIdx+1} · `)+compactName(g,'phases',groups[gIdx]):t('整体方案','Overall plan');
    const held=g.deferred?.some(d=>d.question===q.question&&d.phase_id===q.phase_id);
    const value=pick.selected[idx];
    const answers=[...q.options,t('自定义','Custom')].map((name,k)=>{
      const active=k===value;
      const suggested=k===0?`<small>${t('推荐','Suggested')}</small>`:'';
      return control('decision',idx,`<span class="gchat-mark" aria-hidden="true"></span><span>${h(name)}${suggested}</span>`,
        'gchat-option'+(active?' picked':''),`data-option="${k}" aria-pressed="${active}" ${disabled}`);
    }).join('');
    const reason=[cleanMetaText(q.reason),cleanMetaText(q.when)].filter(Boolean).join(' · ');
    const isCustom=value===q.options.length;
    const hasMoreUnanswered=entry.decisions.some((_,i)=>i!==idx&&!isChoiceAnswered(pick,entry,i)&&!pick.skipped?.[i]);
    const foot=N===1
      ?`<div class="gchat-send-answers gchat-sf-submit-row">${control('answer','',count?t('按选择更新','Update plan'):t('先跳过','Skip'),(count?'bgt-btn-primary':'bgt-btn-subtle')+' gchat-sf-submit',disabled)}</div>`
      :`<div class="gchat-sf-foot">
        <div class="gchat-sf-nav">
          ${idx>0?control('unfold',idx-1,'‹ '+t('上一题','Prev'),'bgt-btn-text',disabled):''}
          ${control('stepSkip',idx,t('跳过这题','Skip this'),'bgt-btn-text',disabled)}
        </div>
        <div class="gchat-sf-nav">
          ${control('answer','',count?t(`只按已选 (${count}/${N}) 更新`,`Update with ${count}/${N}`):t('全部先跳过','Skip all'),'bgt-btn-text',disabled)}
          ${(isCustom||isChoiceAnswered(pick,entry,idx))?control('stepNext',idx,hasMoreUnanswered?t('下一题 ›','Next ›'):t('确认已选 ›','Review ›'),isCustom?'bgt-btn-primary':'bgt-btn-subtle',disabled):''}
        </div>
      </div>`;

    return `<section class="gchat-decide" data-mid="${h(entry.id)}" data-bot-key="choose:${h(entry.id)}" aria-label="${t('待确认','Your choices')}">
      <div class="gchat-sf-head">
        <span class="gchat-sf-counter">${N>1?t(`待确认 · 第 ${idx+1} / ${N} 题`,`Question ${idx+1} of ${N}`):t('待确认','Decision')}</span>
        ${stepPills}
      </div>
      <div class="gchat-field" role="group" aria-label="${h(q.question)}">
        <div class="gchat-sf-meta"><span class="gchat-scope">${h(scope)}${held&&value<0?t(' · 上次未定',' · Pending'):''}</span></div>
        <div class="gchat-sf-q">${h(q.question)}</div>
        ${reason?`<small class="gchat-sf-reason">${h(reason)}</small>`:''}
        <div class="gchat-picks">${answers}</div>
        ${isCustom?`<input class="bgt-input" data-custom="${idx}" aria-label="${h(q.question)}" value="${h(pick.custom[idx]||'')}" placeholder="${t('输入你的选择，按回车继续','Type your choice, press Enter')}" maxlength="120" ${disabled}>`:''}
      </div>
      ${errHtml}
      ${foot}
    </section>`;
  }
  function planText(entry,hasPlan){
    const body=entry.body||'';
    if(!hasPlan&&!entry.decisions)return _bgtDiscussionBody(entry);
    const paragraphs=body.trim().split(/\n\s*\n/);
    const long=Array.from(body).length>110||paragraphs.length>1||body.includes('\n');
    if(!long)return _bgtDiscussionBody(entry);
    const firstSentence=paragraphs[0].split(/(?<=[。！？!?])\s*|(?<=\.)(?:\s+|$)/u)[0]||'';
    const leadText=paragraphs.length>1&&Array.from(paragraphs[0]).length<=86&&!paragraphs[0].includes('\n')
      ?paragraphs[0]
      :(Array.from(firstSentence).length>=6&&Array.from(firstSentence).length<=86?firstSentence:'');
    const lead=leadText?_bgtProse(leadText):'';
    return `${lead}<details class="gchat-original"><summary>${t('查看完整说明','Read full explanation')}</summary>${_bgtDiscussionBody(entry)}</details>`;
  }
  async function decide(g,s,act,key,el){
    if(botGoalsState.pmBusy||g.status!=='planning')return;
    const entry=g.pm_feed.at(-1);
    let selections,answers,preview=t('提炼待确认项','Identify open decisions');
    if(act!=='clarify'){
      if(!entry?.decisions||entry.id!==el.closest('[data-mid]')?.dataset.mid)return;
      const p=optionsFor(g,s,entry);
      p.error='';
      const N=entry.decisions.length;
      if(act==='unfold'){
        p.open=Math.max(0,Math.min(N,+key));
        render();
        const focusEl=p.open>=N?document.querySelector('.gchat-decide [data-act="answer"]'):document.querySelector('.gchat-decide .gchat-option');
        focusEl?.focus({preventScroll:true});
        return;
      }
      if(act==='decision'){
        const idx=+key,k=+el.dataset.option,q=entry.decisions[idx];
        p.selected[idx]=k;
        if(p.skipped)p.skipped[idx]=false;
        if(k===q.options.length){
          p.open=idx;
          render();
          document.querySelector(`.gchat-decide [data-custom="${idx}"]`)?.focus();
        }else{
          p.open=nextChoiceStep(p,entry,idx);
          render();
          const focusEl=p.open>=N?document.querySelector('.gchat-decide [data-act="answer"]'):document.querySelector('.gchat-decide .gchat-option');
          focusEl?.focus({preventScroll:true});
        }
        return;
      }
      if(act==='stepSkip'){
        const idx=+key;
        p.selected[idx]=-1;
        if(p.skipped)p.skipped[idx]=true;
        p.open=nextChoiceStep(p,entry,idx);
        render();
        return;
      }
      if(act==='stepNext'){
        const idx=+key,q=entry.decisions[idx];
        if(p.selected[idx]===q.options.length&&!(p.custom[idx]||'').trim()){
          document.querySelector(`.gchat-decide [data-custom="${idx}"]`)?.focus();
          return;
        }
        p.open=nextChoiceStep(p,entry,idx);
        render();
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
        auto_review:!!selections,action:selections?'answer_plan':'clarify_plan',message_id:entry?.id,selections,locale:globalThis.ApliotI18n?.getLocale()},{timeoutMs:360000});
      if(!res)return;
      if(res.goal)_bgtStoreGoal(res.goal);
      if(res?.no_decisions)toast(t('暂无需要你决定的问题，可直接补充偏好。','No open decisions. You can still add preferences.'));
      s.picks=null;s.decisionRetry=null;
    }catch(err){
      const msg=err?.message||t('更新失败，请重试','Update failed. Please try again.');
      if(s.picks)s.picks.error=msg;
      toast(msg);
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
      return `<div class="gchat-next">${control('check','',t('查看可先开始的阶段','Check stages ready to start'),'bgt-btn-text')}</div>`;
    }
    const trial=g.journey?.runs?.[0];
    if(g.status==='planning'){
      const reviewed=latest?.design_review?.state==='simulated';
      const r=g.readiness;
      const needs=Number(r?.needs_count||0);
      const keepClarify=(!reviewed&&!latest?.diagram?.proposal)||(r&&(r.needs_count||r.unverified_count));
      const nextHint=needs>0
        ?t(`还有 ${needs} 项可先确认，点此可一并核对后启动`,`${needs} item${needs===1?'':'s'} to review before starting`)
        :t('方案已更新，点击后会先让你核对范围，不会立刻外发','Click to review scope before starting');
      return `<div class="gchat-next">
        ${control('check','',t('确认并启动','Review & start'),'bgt-btn-primary')}
        ${GoalJourney.action('full',reviewed?t('再演练一次','Test again'):t('模拟演练','Test run'),'','bgt-btn-subtle')}
        ${keepClarify?control('clarify','',t('整理待确认问题','List open questions'),'bgt-btn-text'):''}
        <small class="gchat-next-hint">${h(nextHint)}</small>
      </div>`;
    }
    if(g.canvas_proposal?.milestones?.length)return control('tab','changes',t('查看方案改动','Review changes'),'bgt-btn-subtle');
    if(g.deferred?.length)return `<div class="gchat-next">${[...new Set(g.deferred.map(q=>q.phase_id))].map(id=>
      control('reviewHeld',id,h(g.phases.find(p=>p.id===id)?.title||id)+t(' · 待确认',' · Pending'),'bgt-btn-subtle')).join('')}</div>`;
    if(trial?.current&&trial.status==='review')return GoalJourney.action('result',t('查看演练问题','Review test issue'));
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
  function extras(g,report){
    if(g.status!=='planning')return '';
    const cr=g.criteria||[],r=g.readiness||{},enr=g.bg_enrichment;
    const unconfCr=cr.filter(c=>c.definition_basis==='assumed').length;
    const scaleWarn=Boolean(r.scale_unverified);
    const pills=[];
    if(cr.length||g.scale_summary?.has_target){
      const warn=(unconfCr>0||scaleWarn)?'<span class="gchat-sdot is-warn" aria-hidden="true"></span>':'';
      const label=`${t('完成标准','Criteria')} ${cr.length}`+(unconfCr?` (${t('待确认','Open')} ${unconfCr})`:'');
      pills.push(control('drawerCtx','criteria',`${warn}<span>${h(label)}</span>`,'gchat-pill'));
    }
    const checkCnt=Number(r.needs_count||0)+Number(r.unverified_count||0);
    const noteCnt=(g.design_notes||[]).length;
    if(checkCnt||noteCnt||scaleWarn){
      const warn=(r.needs_count>0||scaleWarn)?'<span class="gchat-sdot is-warn" aria-hidden="true"></span>':'';
      const parts=[];
      if(r.needs_count)parts.push(`${r.needs_count} ${t('项待确认','to confirm')}`);
      else if(r.unverified_count)parts.push(`${r.unverified_count} ${t('项待验证','to verify')}`);
      if(noteCnt)parts.push(`${t('偏好','Notes')} ${noteCnt}`);
      pills.push(control('drawerCtx','checks',`${warn}<span>${h(parts.join(' · ')||t('启动前确认','Checks'))}</span>`,'gchat-pill'));
    }
    const rechecking=checks.get(g.id)?.revision===g.revision;
    if(enr?.hydrating){
      pills.push(control('drawerCtx','reviewCtx',`<span class="gchat-sdot is-live" aria-hidden="true"></span><span>${h(t(`补充细节 ${enr.hydrated_phases||0}/${enr.total_phases||0}`,`Detailing ${enr.hydrated_phases||0}/${enr.total_phases||0}`))}</span>`,'gchat-pill'));
    }else if(enr?.verifying||rechecking||(report?.state==='pending'&&enr?.status!=='failed')){
      pills.push(control('drawerCtx','reviewCtx',`<span class="gchat-sdot is-live" aria-hidden="true"></span><span>${h(t('检查中','Checking'))}</span>`,'gchat-pill'));
    }else if(report||r.stale_review||g.summary||enr?.status==='failed'){
      const warn=(report?.state==='review'||r.stale_review||enr?.status==='failed')?'<span class="gchat-sdot is-warn" aria-hidden="true"></span>':'';
      const label=report?.state==='simulated'?t('已检查','Checked'):report?.state==='review'?t('发现问题','Needs revision'):(report||r.stale_review||enr?.status==='failed')?t('未检查','Unchecked'):t('方案说明','Summary');
      pills.push(control('drawerCtx','reviewCtx',`${warn}<span>${h(label)}</span>`,'gchat-pill'));
    }
    const map=g.chat_map;
    let checkup='';
    if(map?.groups?.length){
      const {names,steps}=stageContext(g,map);
      const allTasks=map.groups.flatMap(gr=>gr.tasks);
      const total=allTasks.length;
      const isMe=tk=>{
        const m=g.milestones?.find(n=>n.id===tk.id);
        return (steps.get(tk.id)?.owner_type||m?.owner_type)==='me';
      };
      const meTasks=allTasks.filter(isMe);
      const meCnt=meTasks.length, agentCnt=total-meCnt;
      const trialRun=g.journey?.runs?.[0]?.current?g.journey.runs[0]:null;
      const reviseChk=trialRun?.checks?.find(c=>c.result==='revise');
      const confirmed=(report?.verifier_findings||[]).filter(f=>f?.verdict==='confirmed'&&f?.reason);
      const cycle=r.structure_cycle?.[0];
      const checking=Boolean(enr?.hydrating||enr?.verifying||rechecking||(report?.state==='pending'&&enr?.status!=='failed'));
      let topIssue='';
      if(reviseChk){
        const nm=names.get(reviseChk.id)||reviseChk.title||reviseChk.id;
        topIssue=`${nm}：${reviseChk.sample?.check||t('演练未通过','Failed trial')}`;
      }else if(confirmed.length){
        const f=confirmed[0];
        const nm=names.get(f.node_id)||f.node_id;
        topIssue=nm?`${nm}：${f.reason}`:f.reason;
      }else if(cycle){
        topIssue=`${cycle.title} ${t('存在互相等待','has circular dependency')}`;
      }else if(report?.issue){
        topIssue=String(report.issue);
      }
      const shortIssue=Array.from(topIssue).length>46?Array.from(topIssue).slice(0,45).join('')+'…':topIssue;
      let healthHtml='';
      if(checking){
        const msg=enr?.hydrating?t(`正在补充细节 ${enr.hydrated_phases||0}/${enr.total_phases||0}…`,`Detailing ${enr.hydrated_phases||0}/${enr.total_phases||0}…`):t('正在审查方案…','Reviewing plan…');
        healthHtml=`<span class="gchat-sdot is-live" aria-hidden="true"></span><span class="gchat-ck-val">${h(msg)}</span>`;
      }else if(topIssue||report?.state==='review'){
        const cnt=Math.max(1,confirmed.length+(reviseChk?1:0)+(r.structure_cycle?.length||0));
        const txt=shortIssue||(cnt>1?t(`发现 ${cnt} 个问题`,`${cnt} issues found`):t('发现需调整的问题','Needs revision'));
        healthHtml=`<span class="gchat-sdot is-warn" aria-hidden="true"></span><span class="gchat-ck-val" title="${h(topIssue)}">${h(txt)}</span>${control('fixIssue','top',t('让 Vixi 修','Ask Vixi to fix'),'bgt-btn-text gchat-ck-act',`data-prompt="${h(t(`请帮我修复方案检查发现的问题：${topIssue||'见检查详情'}`,`Please fix the plan review issue: ${topIssue||'see details'}`))}"`)}`;
      }else if(report?.state==='simulated'){
        const txt=r.needs_count?t(`已通过检查 · ${r.needs_count} 项待确认`,`Passed · ${r.needs_count} to confirm`):t('已通过检查，无结构阻断','Passed, no structural blockers');
        healthHtml=`<span class="gchat-sdot is-ok" aria-hidden="true"></span><span class="gchat-ck-val">${h(txt)}</span>`;
      }else{
        healthHtml=`<span class="gchat-sdot is-warn" aria-hidden="true"></span><span class="gchat-ck-val">${t('还未运行体检','Not checked yet')}</span>${control('recheck','',t('立即检查','Check now'),'bgt-btn-text gchat-ck-act')}`;
      }
      const focusTask=reviseChk?allTasks.find(x=>x.id===reviseChk.id):meTasks[0];
      const openCr=r.criteria_unconfirmed?.[0];
      let nextHtml='';
      if(focusTask){
        const tag=reviseChk?t('先修问题：','Fix first: '):t('先处理：','First up: ');
        nextHtml=`<span class="gchat-ck-val" title="${h(focusTask.title)}">${h(tag+focusTask.title)}</span>${control('phaseTask',focusTask.id,t('查看 ›','Open ›'),'bgt-btn-text gchat-ck-act',`data-version="${h(map.version)}"`)}`;
      }else if(openCr){
        nextHtml=`<span class="gchat-ck-val" title="${h(openCr.text)}">${h(t('确认标准：','Confirm: ')+openCr.text)}</span>${control('openChecks','',t('核对 ›','Review ›'),'bgt-btn-text gchat-ck-act')}`;
      }else{
        nextHtml=`<span class="gchat-ck-val">${t('无需你提前介入，可直接启动','No manual step needed first')}</span>`;
      }
      const planSummary=t(`${map.groups.length} 阶段 · ${total} 项 · Agent ${agentCnt} / 我 ${meCnt}`,`${map.groups.length} stages · ${total} tasks · Agent ${agentCnt} / You ${meCnt}`);
      checkup=`<div class="gchat-checkup">
        <div class="gchat-ck-row"><span class="gchat-ck-k">${t('怎么干','Plan')}</span><span class="gchat-ck-val">${h(planSummary)}</span>${control('view','',t('打开大盘 ›','Canvas ›'),'bgt-btn-text gchat-ck-act')}</div>
        <div class="gchat-ck-row"><span class="gchat-ck-k">${t('AI 体检','Check')}</span>${healthHtml}</div>
        <div class="gchat-ck-row"><span class="gchat-ck-k">${t('先看这里','Next')}</span>${nextHtml}</div>
      </div>`;
    }
    if(!checkup&&!pills.length)return '';
    return `<div class="gchat-status-strip">${checkup}${pills.length?`<div class="gchat-pills">${pills.join('')}</div>`:''}</div>`;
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
    if(s.disclosures?.revision!==g.revision)s.disclosures={revision:g.revision,open:new Set()};
    const expanded=s.disclosures.open;
    const rp=document.getElementById('botTaskPanel');
    if(rp){
      for(const detail of rp.querySelectorAll('details[data-disc]')){
        const key=detail.dataset.disc;
        detail.open=expanded.has(key);
        const sum=detail.querySelector('summary');
        if(sum)sum.onclick=()=>{if(detail.open)expanded.delete(key);else expanded.add(key);};
      }
    }
    if(!view.classList.contains('gchat'))return;
    const stream=view.querySelector('.gchat-stream');
    const mark=[g.id,g.pm_feed?.at(-1)?.id,busy(g),g.revision].join(':');
    if(!stream)return;
    // Preserve expansion across workspace refreshes for this revision only.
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
      input.onkeydown=e=>{
        if(e.key==='Enter'&&!e.isComposing){
          e.preventDefault();
          const btn=view.querySelector('.gchat-decide [data-act="stepNext"], .gchat-decide [data-act="answer"]');
          btn?.click();
        }
      };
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
    const needBg=g.status==='planning'&&Boolean(g.bg_enrichment?.hydrating||g.bg_enrichment?.verifying);
    if(needBg){
      if(!enrichTimer||enrichGoal!==g.id){
        if(enrichTimer)clearTimeout(enrichTimer);
        enrichGoal=g.id;
        enrichTimer=setTimeout(async()=>{
          enrichTimer=null;
          if(botGoalsState.activeGoalId!==g.id||busy(g))return;
          try{await loadBotGoalDetail(g.id,{silent:true});}catch{}
        },2500);
      }
    }else if(enrichTimer&&enrichGoal===g.id){
      clearTimeout(enrichTimer);enrichTimer=null;
    }
  }
  function select(g,s,act,key,el){
    if(act==='phaseInfo'||act==='phaseTask'||act==='graph'||act==='drawerCtx'||act==='openChecks'||act==='fixIssue'){
      if(act==='openChecks'){
        botGoalsState.rpTab='checks';
        panel(true);
        render();
        return;
      }
      if(act==='fixIssue'){
        const prompt=el.dataset.prompt||'';
        s.home=true;s.section='chat';
        if(_botIsNarrow())panel(false);
        render();
        const input=document.getElementById('agentInput');
        if(input&&prompt){
          input.value=prompt;
          input.dispatchEvent(new Event('input',{bubbles:true}));
          input.focus({preventScroll:true});
        }
        return;
      }
      if(act==='drawerCtx'){
        const active=_isBotRightPanelOpen()&&botGoalsState.rpTab===key;
        if(active){
          botGoalsState.rpTab='guide';
          panel(false);
        }else{
          botGoalsState.rpTab=key;
          panel(true);
        }
        render();
        return;
      }
      const version=el.dataset.version;
      if(!version||version!==g.chat_map?.version)return;
      if(act==='graph'){
        const wasOpen=s.graphVersion===version||(Boolean(s.graphVersion)&&s.graphRevision===g.revision);
        s.graphVersion=wasOpen?'':version;
        s.graphRevision=wasOpen?null:g.revision;
        s.phase=null;
        s.stageOpen=null;
        s.phaseTask='';
        if(botGoalsState.rpTab==='taskFocus'||botGoalsState.rpTab==='phase'){
          botGoalsState.rpTab='guide';
          panel(false);
        }
      }else if(act==='phaseTask'){
        const group=g.chat_map.groups.find(a=>a.tasks.some(x=>x.id===key));
        if(!group)return;
        s.phase={id:group.id,version,revision:g.revision};
        s.stageOpen={id:group.id,version,revision:g.revision};
        s.phaseTask=key;
        s.graphVersion='';
        s.graphRevision=null;
        botGoalsState.rpTab='taskFocus';
        panel(true);
        render();
        return;
      }else{
        const same=s.stageOpen?.id===key&&(s.stageOpen?.version===version||s.stageOpen?.revision===g.revision);
        s.stageOpen=same?null:{id:key,version,revision:g.revision};
        s.phaseTask='';
        s.graphVersion='';
        s.graphRevision=null;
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
  return {busy,send,userBody,checkEdits,forget,layout,curve,center,chip,sync,select,isChat,working,quoted,find,decide,panel,phasePanel:taskPanel,taskPanel,contextPanel,toggle,dock};
})();
