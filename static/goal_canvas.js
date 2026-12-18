'use strict';

// A canvas is a view of the persisted goal. Positions are private to this device.
const VeecoCanvas = (() => {
  const h = _bgtEsc;
  const lang = (zh, en) => globalThis.ApliotI18n?.getLocale() === 'en' ? en : zh;
  const views = new Map();
  const state = g => {
    if (!views.has(g.id)) {
      let pos = {};
      try { pos = JSON.parse(localStorage.getItem('goal.chains.v1.' + g.id) || '{}') || {}; } catch {}
      views.set(g.id, { home:true, section:'chat', pos, zoom: 1, x: 0, y: 0, auto: true, focus: '', task: '', filter: 'all', text: '', closed: new Set(['done','wait']) });
    }
    return views.get(g.id);
  };
  const button = (act, text, key = '', cls = 'bgt-btn-subtle', extra = '') =>
    `<button type="button" class="${cls}" data-cmd="botgoalcanvas" data-act="${act}" data-key="${h(key)}" ${extra}>${h(text)}</button>`;
  const native = (cmd, text, gid, attrs = '', cls = 'bgt-btn-subtle') =>
    `<button type="button" data-cmd="${cmd}" data-key="${h(gid)}" class="${cls}" ${attrs}>${h(text)}</button>`;
  const isPlan = g => g.status === 'planning';
  const mutable = g => ['active','blocked'].includes(g.status);
  const statuses = () => ({
    need: lang('需介入','Action needed'), running: lang('执行中','Running'), queued: lang('排队中','Queued'),
    wait: lang('等待中','Waiting'), paused: lang('已暂停','Paused'), done: lang('已完成','Done'),
  });
  const held = (g, id) => (g.canvas_holds || []).includes(id);
  const deps = (g, n) => (n.deps || []).map(id => g.nodes.find(m => m.id === id)).filter(Boolean);
  function status(g, n) {
    const runs = Array.isArray(n.runs) ? n.runs : [];
    const mode = n.cadence?.mode || 'once';
    const st = n.execution?.status || n.status;
    if (n.pending_verify || n.delegation_status === 'waiting_review'
      || runs.some(r => r.pending_verify || r.delegation_status === 'waiting_review')) return 'need';
    if (st === 'done') return 'done';
    if (g.status === 'paused' || held(g, n.phase_id) || st === 'paused') return 'paused';
    if (runs.some(r => r.status === 'blocked')) return 'need';
    if (st === 'blocked' || (n.execution?.status === 'waiting' && ['agent_question', 'plan_confirm'].includes(n.execution?.reason))) return 'need';
    if (n.owner_type !== 'agent' && runs.some(r => r.status === 'pending')) return 'need';
    if (st === 'queued') return 'queued';
    if (['running', 'remote', 'publishing'].includes(st) || runs.some(r => r.status === 'running')) return 'running';
    const up = deps(g, n);
    if (!isPlan(g) && mode === 'once' && !n.task_id && n.owner_type !== 'agent' && up.every(m => m.status === 'done')) return 'need';
    if (!isPlan(g) && mode === 'batch' && !n.source_closed && runs.length === 0
      && !up.some(m => m.cadence?.mode === 'batch') && up.every(m => m.status === 'done')) return 'need';
    return 'wait';
  }
  function groups(g) {
    const map = new Map();
    for(const p of g.phases||[]){
      const tasks=(g.nodes||[]).filter(n=>n.phase_id===p.id);
      if(tasks.length)map.set(p.id,{id:p.id,name:p.title,tasks});
    }
    for(const n of g.nodes||[]){
      const id=n.phase_id||n.id;
      if(!map.has(id))map.set(id,{id,name:n.phase_title||n.title,tasks:[n]});
    }
    return map;
  }
  function activity(g, list) {
    const labels = statuses();
    const counts = Object.keys(labels).map(k => [k, list.filter(n => status(g,n) === k).length]).filter(([,v]) => v);
    return counts.map(([k,v]) => `<span class="gc-state is-${k}">${h(labels[k])} ${v}</span>`).join('');
  }
  const viewing = g => !g.weekly && (state(g).view ?? (!!g.canvas || ['active','paused','blocked','review'].includes(g.status)));
  const glyph = (path) => `<svg class="gc-ico" viewBox="0 0 24 24" aria-hidden="true"><path d="${path}"/></svg>`;
  const glyphs = {
    source:'M22 12A10 10 0 1 0 2 12A10 10 0 1 0 22 12M2 12H22M12 2C5 6 5 18 12 22C19 18 19 6 12 2',
    tasks:'M3 5H7V9H3ZM3 15H7V19H3ZM11 7H21M11 17H21',
    person:'M4 21V19Q4 15 12 15Q20 15 20 19V21M16 7A4 4 0 1 1 8 7A4 4 0 1 1 16 7',
    join:'M4 5H6C11 5 10 12 15 12H21M4 19H6C11 19 10 12 15 12M17 8L21 12L17 16',
    focus:'M4 9V4H9 M15 4H20V9 M20 15V20H15 M4 15V20H9 M9 9H15V15H9Z',
    pin:'M5 10L10 7V3H14V7L19 10V13H5ZM12 13V21'
  };
  function create(d, picker) {
    const bot=_getActiveBotMember();
    const key=_bgtStartScope(d.line);
    const close=lang('返回','Back');
    const back=native('botgoalclosecreate',close,'',botGoalsState.createLoading?'disabled':'','bgt-head-back');
    if(typeof _applyBotDesktopTitlebar==='function'){
      _applyBotDesktopTitlebar({title:lang('新专项','New goal'),customCrumbHtml:back+'<span class="bgt-head-title">'+lang('新专项','New goal')+'</span>',actions:''});
    }
    const form=renderStandardAgentComposerHtml({
      isBot:true, variant:'pill', composerMode:'goal', goalStart:true, targetLine:d.line,
      draftScope:key, botExecKey:key, sending:botGoalsState.createLoading||botGoalsState.pmBusy,
      inlineFocusChipHtml:`<div class="gc-chat-project">${picker}</div>`,
      inputPlaceholder:lang('跟 Vixi 说说目标，或直接粘贴流程图…','Describe your goal or paste a diagram…'),
    });
    return `<main class="bot-v4-main gc-start" data-bot-key="goal-start">
      <div class="gc-start-mobile">${back}</div>
      <section class="gc-chat" data-bot-key="${h(key)}" aria-labelledby="gc-greeting">
        ${_renderBotMascot(bot?.shape,bot?.color,'gc-chat-avatar',bot?.is_master)}
        <h2 id="gc-greeting">${lang('这次，想一起做成什么？','What should we work on?')}</h2>
        <div class="bot-v4-composer-dock"><div class="composer-inner">${form}</div></div>
        ${!botGoalsState.createLoading && !botGoalsState.pmBusy ? `<button type="button" class="bgt-btn-text gc-start-more" data-cmd="botgoalopencreate">${lang('更多方式 · 团队专项或每周打卡','More options · Team goal or weekly check-in')}</button>` : ''}
        ${botGoalsState.createLoading?`<div class="gc-chat-wait" role="status">${lang('正在创建专项…','Creating your goal…')}</div>`:''}
      </section>
    </main>`;
  }
  function localEditor(g,s,all){
    const group=all.get(s.editGroup);
    if(!group||!s.edit||!isPlan(g))return '';
    const d=s.edit;
    const close=button('cancelEdit',lang('取消','Cancel'),'','bgt-btn-text');
    const fields=`<label for="gcEditTitle">${lang('任务名称','Task name')}</label>
      <input id="gcEditTitle" class="bgt-input" maxlength="120" value="${h(d.title)}">
      <label for="gcEditBody">${lang('任务说明与交付要求','Instructions and deliverables')}</label>
      <textarea id="gcEditBody" class="bgt-textarea" rows="4" maxlength="2000">${h(d.body)}</textarea>
      <div class="gc-actions">${button('advanced',lang('汇报、执行方与依赖','Reporting and links'),d.id,'bgt-btn-text')}
      <span class="gc-flex"></span>${close}${button('saveEdit',lang('保存','Save'),d.id,'bgt-btn-primary',s.saving?'disabled':'')}</div>`;
    return `<div class="gc-editor" data-bot-key="gc-edit:${h(s.editGroup)}" role="group" aria-label="${lang('就地编辑任务','Edit task on canvas')}">
      <strong>${h(group.name)}</strong>${fields}</div>`;
  }
  async function inlineAction(g,s,act,key){
    const all=groups(g);
    if(!isPlan(g)||s.saving)return;
    if(act==='edit'){
      if(s.edit){document.getElementById('gcEditTitle')?.focus();return;}
      s.editGroup=g.nodes.find(n=>n.id===key)?.phase_id;
      const group=all.get(s.editGroup);
      if(!group)return;
      const item=group.tasks.find(t=>t.id===key);
      if(item)s.edit={id:item.id,title:item.title,body:item.body||'',revision:g.revision};
      render();
      // Do not steal focus from the body if the user has already moved on.
      const title=document.getElementById('gcEditTitle');
      if(title)title.focus({preventScroll:true});
      return;
    }
    if(act==='cancelEdit'){s.edit=null;s.editGroup='';render();return;}
    const d=s.edit;
    if(!d||key!==d.id)return;
    const titleInput=document.getElementById('gcEditTitle'), bodyInput=document.getElementById('gcEditBody');
    if(titleInput&&bodyInput){d.title=titleInput.value;d.body=bodyInput.value;}
    if(d.revision!==g.revision){toast(lang('方案已更新，请先复制修改内容并重新打开','Plan changed. Copy your edits before reopening.'));return;}
    if(act==='advanced'){
      await handleBotGoalCommand('botgoaleditnodeopen',g.id,{dataset:{node:d.id,goal:g.id}});
      Object.assign(botGoalsState.addNodeDraft,{title:d.title,body:d.body});
      s.edit=null;s.editGroup='';render();return;
    }
    if(!d.title.trim()){document.getElementById('gcEditTitle')?.focus();return;}
    s.saving=true;
    try{
      const updated=await api('/api/goal/node/update',{goal_id:g.id,revision:d.revision,node_id:d.id,title:d.title.trim(),body:d.body.trim()});
      _bgtStoreGoal(updated.goal);GoalChat.checkEdits(updated.goal);s.editGroup='';s.edit=null;
      toast(lang('已保存到方案草稿','Draft updated'));
    }catch(err){toast(err.message);}
    finally{s.saving=false;render();}
  }

  function openWire(g,source,target,point,inspect=false){
    const s=state(g);
    if(!isPlan(g)||s.saving||s.edit||s.wire)return;
    if(source&&source===target)return;
    const dst=g.nodes.find(n=>n.id===target);
    if(!inspect && dst?.deps.includes(source)){inspect=true;}
    s.wire={source,target,point,inspect,revision:g.revision,title:'',body:'',insert:false};
    render();
    requestAnimationFrame(()=>document.getElementById('gcNewName')?.focus());
  }
  function wireEditor(g,s){
    const w=s.wire;
    if(!w)return '';
    const src=g.nodes.find(n=>n.id===w.source), dst=g.nodes.find(n=>n.id===w.target);
    const adding=!w.target||w.insert;
    const warn=w.inspect&&!adding&&dst?.deps.length===1;
    return `<div class="gc-editor gc-wire-editor" data-bot-key="gc-wire:${h(g.id)}" role="dialog" aria-label="${lang('编辑依赖','Edit dependency')}">
      <strong>${adding?lang('新建阶段与任务','New stage and task'):lang('任务依赖','Task dependency')}</strong>
      ${src?`<div>${lang('前置','Prerequisite')} · ${h(src.title)}</div>`:''}
      ${dst?`<div>${lang('下游','Dependent task')} · ${h(dst.title)}</div>`:''}
      ${adding?`<label for="gcNewName">${lang('阶段及首个任务名称','Stage and first task')}</label>
        <input id="gcNewName" class="bgt-input" maxlength="80" value="${h(w.title)}">
        <label for="gcNewBody">${lang('交付要求','Deliverables')}</label>
        <textarea id="gcNewBody" class="bgt-textarea" rows="3" maxlength="2000">${h(w.body)}</textarea>`:''}
      <small>${warn?lang('断开后下游将无前置。','Unlinking removes the last prerequisite.'):lang('只改草稿，保留其他依赖。','Draft only. Other dependencies stay intact.')}</small>
      <div class="gc-actions">${button('cancelWire',lang('取消','Cancel'),'','bgt-btn-text')}<span class="gc-flex"></span>
      ${!adding&&w.inspect?button('unlink',lang('断开','Unlink'),'','bgt-btn-text is-warn'):''}
      ${button(adding?'place':w.inspect?'split':'link',adding?lang('保存','Save'):w.inspect?lang('插入阶段','Insert stage'):lang('确认连接','Connect'),'','bgt-btn-primary',s.saving?'disabled':'')}</div>
    </div>`;
  }

  async function wireAction(g,s,act,key){
    const w=s.wire;
    if(s.saving||!w)return;
    if(act==='cancelWire')s.wire=null;
    else if(act==='split'){w.insert=true;}
    else{
      if(w.revision!==g.revision){toast(lang('草稿已更新，请重新选择连线','Draft changed. Select the link again.'));return;}
      if(act==='place'&&!w.title.trim()){document.getElementById('gcNewName')?.focus();return;}
      const operation=act==='place'?(w.insert?'insert':'create'):act==='unlink'?'remove':'add';
      s.saving=true;
      try{
        const res=await api('/api/goal/action',{id:g.id,revision:w.revision,action:'canvas_link',
          operation,source:w.source,target:w.target,title:w.title.trim(),body:w.body.trim()});
        _bgtStoreGoal(res.goal);
        GoalChat.checkEdits(res.goal);
        s.wire=null;s.task='';s.focus='';s.from='';s.filter='all';
        if(res.new_group&&w.point&&!w.insert){
          const next={x:w.point.x-planWidth/2-pad,y:w.point.y-header-planHeight/2};
          const prior=graphLayout(g,groups(g)).phases;
          while([...prior.values()].some(p=>next.x<p.x+p.width+12&&next.x+stageWidth+12>p.x&&next.y<p.y+p.height+12&&next.y+header+stepY+12>p.y))next.y+=header+stepY+12;
          s.pos={...s.pos,[res.new_group]:next};
          savePositions(g,s);
        }
        if(res.new_group)s.auto=true;
        toast(lang('已更新草稿','Draft updated'));
      }catch(err){toast(err.message);}
      finally{s.saving=false;}
    }
    render();
    if(act==='split')requestAnimationFrame(()=>document.getElementById('gcNewName')?.focus());
  }
  function savePositions(g,s){
    try{localStorage.setItem('goal.chains.v1.'+g.id,JSON.stringify(s.pos));}catch{}
  }
  function bindWire(view,world,g,s,layout){
    const local=(x,y)=>{
      const rect=view.getBoundingClientRect();
      return {x:(x-rect.left-s.x)/s.zoom, y:(y-rect.top-s.y)/s.zoom};
    };
    const cancel=()=>{
      view.gcLine?.path.remove();
      view.gcLine=null;
      view.classList.remove('wiring');
      view.querySelectorAll('.drop-target').forEach(el=>el.classList.remove('drop-target'));
      window.removeEventListener('blur',cancel);
    };
    view.gcCancel=cancel;
    view.ondblclick=e=>{
      if(e.target.closest('.gc-frame,.gc-stage,.gc-hit,.gc-intent'))return;
      openWire(g,'','',local(e.clientX,e.clientY));
    };
    view.gcStart=e=>{
      const handle=e.target.closest('.gc-port');
      if(!handle)return false;
      if(s.wire||s.edit||view.gcLine)return true;
      const id=handle.parentNode.dataset.task,pt=layout.locate(id);
      const path=document.createElementNS('http://www.w3.org/2000/svg','path');
      path.setAttribute('class','gc-edge gc-preview');
      path.setAttribute('marker-end','url(#gcArrow)');
      world.querySelector('svg.gc-edges').append(path);
      view.gcLine={id,path,port:handle.dataset.port,point:pt,pointer:e.pointerId,startX:e.clientX,startY:e.clientY,revision:g.revision};
      view.setPointerCapture(e.pointerId);
      view.classList.add('wiring');
      window.addEventListener('blur',cancel,{once:true});
      e.preventDefault();return true;
    };
    view.gcMove=e=>{
      const line=view.gcLine;if(!line||line.pointer!==e.pointerId)return false;
      const end=local(e.clientX,e.clientY);
      const x=line.point.x+(line.port==='in'?0:line.point.width),y=line.point.y+line.point.height/2,m=(x+end.x)/2;
      line.path.setAttribute('d',`M ${x} ${y} C ${m} ${y} ${m} ${end.y} ${end.x} ${end.y}`);
      const dest=document.elementFromPoint(e.clientX,e.clientY)?.closest('.gc-frame');
      world.querySelectorAll('.gc-frame').forEach(el=>el.classList.toggle('drop-target',dest===el&&el.dataset.task!==line.id));
      return true;
    };
    view.gcEnd=e=>{
      const line=view.gcLine;if(!line||line.pointer!==e.pointerId)return false;
      cancel();
      if(e.type==='pointercancel'||line.revision!==_bgtGetGoal(g.id)?.revision)return true;
      const to=document.elementFromPoint(e.clientX,e.clientY);
      if(!view.contains(to))return true;
      const dest=to?.closest('.gc-frame')?.dataset.task;
      if(!dest&&to.closest('.gc-stage'))return true;
      if(Math.hypot(e.clientX-line.startX,e.clientY-line.startY)<6){
        toast(lang('拖到另一项任务建立依赖，拖到空白处新增下游','Drag to another card or to empty space'));return true;
      }
      if(line.port==='in'&&dest)openWire(g,dest,line.id);
      else if(line.port==='out')openWire(g,line.id,dest||'',local(e.clientX,e.clientY));
      return true;
    };
  }

  // A read-only projection of parallel task families. A shared label alone
  // cannot merge tasks: require the same stage, dependency depth and distinct lanes.
  function overview(g,s){
    if(s.edit||s.wire||!g.nodes?.length)return null;
    const buckets=new Map(), depth=new Map(), lanes=new Map();
    function level(n){
      if(!depth.has(n.id)){
        depth.set(n.id,0);
        depth.set(n.id,Math.max(0,...deps(g,n).map(up=>level(up)+1)));
      }
      return depth.get(n.id);
    }
    for(const n of g.nodes){
      const parts=n.title.split(' · ');
      if(parts.length<2)continue;
      const lane=parts.shift().trim(), title=parts.join(' · ').trim();
      if(!lane||!title)continue;
      const key=JSON.stringify([n.phase_id,level(n),title]);
      if(!buckets.has(key))buckets.set(key,{title,items:[]});
      buckets.get(key).items.push({lane,n});
    }
    // Group only repeated, structurally parallel operations. Never persist a group id.
    const grouped=new Map();
    for(const bucket of buckets.values()){
      const names=new Set(bucket.items.map(item=>item.lane));
      if(names.size<3||names.size!==bucket.items.length)continue;
      for(const item of bucket.items){
        grouped.set(item.n.id,bucket);
        lanes.set(item.lane,(lanes.get(item.lane)||0)+1);
      }
    }
    if(!grouped.size)return null;
    const choices=[...lanes.keys()].filter(key=>lanes.get(key)>1);
    const filter=choices.includes(s.lane)?s.lane:'';
    const byMember=new Map(), nodes=[], branch=[], laneNames=new Map();
    for(const n of g.nodes){
      const bucket=grouped.get(n.id);
      if(byMember.has(n.id))continue;
      const items=bucket?.items||[{n}];
      const picked=filter&&items.find(item=>item.lane===filter);
      if(picked)branch.push(picked.n);
      const members=picked?[picked.n]:items.map(item=>item.n);
      const node={id:n.id,phase_id:n.phase_id,title:bucket?.title||n.title,members,deps:[]};
      nodes.push(node);
      for(const item of items){
        byMember.set(item.n.id,node);
        if(item.lane)laneNames.set(item.n.id,item.lane);
      }
    }
    for(const node of nodes){
      const inputs=new Set();
      for(const m of node.members)for(const id of m.deps||[]){
        const up=byMember.get(id);
        if(up&&up!==node&&up.members.some(item=>item.id===id))inputs.add(up.id);
      }
      node.deps=[...inputs];
    }
    return {nodes,choices,filter,branch,laneNames,phases:g.phases,id:g.id};
  }

  function overviewCard(g,s,n,summary){
    const many=n.members.length>1, active=n.members.some(t=>s.task===t.id);
    const caption=many?lang(n.members.length+' 项任务',n.members.length+' tasks'):n.members[0].owner_label;
    const meta=isPlan(g)?h(caption):many?GoalReporting.rollup(n.members):h(GoalReporting.progress(g,n.members[0]).text);
    const expanded=many&&s.openBundle===n.id;
    return `<div class="gc-frame gc-summary-node${expanded?' expanded':''}" data-task="${h(n.id)}" data-bot-key="summary:${h(n.id)}">
      <button class="gc-summary-card${active?' picked':''}" data-cmd="botgoalcanvas" data-act="${many?'bundle':'task'}"
        data-key="${h(many?n.id:n.members[0].id)}" title="${h(n.members.map(t=>t.title).join(' · '))}" ${many?'aria-expanded="'+expanded+'"':''}>
        <strong>${h(n.title)}</strong>
        <span>${many?glyph(glyphs.tasks):''}${meta}${many?glyph('M6 9L12 15L18 9'):''}</span>
      </button>
      ${expanded?`<div class="gc-members">${n.members.map(m=>button('task',summary.laneNames.get(m.id)||m.title,m.id,'gc-member','title="'+h(m.title)+'"')).join('')}</div>`:''}
    </div>`;
  }


  // Keep the same commands in the full toolbar and the compact chat menu.
  function toolsFor(g,s) {
    return (GoalChat.isChat(s)?GoalJourney.action('open',lang('业务流程','Workflow')):GoalChat.toggle(g))
      + GoalJourney.action(s.home?'canvas':'open',s.home?lang('画布','Canvas'):lang('业务流程','Workflow'))
      + GoalReporting.repeatButton(g) + button('tree',lang('阶段树','Tree'))
      + (isPlan(g)?native('botgoaladdnodeopen',lang('添加任务','Add task'),g.id):'');
  }

  const useMenu=(g,s)=>GoalChat.isChat(s)||(!s.home&&isPlan(g));
  function menuTrigger(g) {
    const approvals=g.pending_approvals?.filter(item=>item.status==='pending').length;
    const firstDraft=!g.nodes?.length && (botGoalsState.draftingGoalId===g.id ||
      (botGoalsState.pmBusy && botGoalsState.pmBusyGoalId===g.id));
    const title=lang('更多专项操作','More goal actions');
    const more=`<button type="button" class="tb-btn gchat-more" data-cmd="botgoalcanvas" data-act="more"
      data-key="${h(g.id)}" aria-haspopup="menu" aria-expanded="false" aria-label="${title}" title="${title}">${ICONS.moreDots}</button>`;
    return (approvals?button('tab',lang(`${approvals} 项待审批`,`${approvals} pending`),'tasks'):'')+(firstDraft?'':more);
  }

  function openGoalTools(g,trigger) {
    const closing=trigger.getAttribute('aria-expanded')==='true';
    closeApPicker();
    if(closing||trigger.dataset.key!==g.id||!useMenu(g,state(g)))return;
    const menu=document.createElement('div');
    menu.id='apPopover';
    menu.className='ap-popover gchat-menu '+(isPickerDarkContext(trigger)?'is-dark':'is-light');
    menu.setAttribute('role','menu');
    menu.setAttribute('aria-label',trigger.getAttribute('aria-label'));
    menu.innerHTML=toolsFor(g,state(g));
    const icons={overview:ICONS.list,journey:ICONS.grid,tree:ICONS.branch,botgoalrepeat:ICONS.calendar,botgoaladdnodeopen:ICONS.plus};
    const items=Array.from(menu.querySelectorAll('button'));
    for(const item of items){
      item.className='ap-org-menu-item';
      item.setAttribute('role','menuitem');
      item.tabIndex=-1;
      item.insertAdjacentHTML('afterbegin',icons[item.dataset.act||item.dataset.cmd]||'');
    }
    menu.addEventListener('keydown',event=>{
      const index=items.indexOf(document.activeElement);
      const target={ArrowDown:(index+1)%items.length,ArrowUp:(index+items.length-1)%items.length,
                    Home:0,End:items.length-1}[event.key];
      if(target===undefined)return;
      event.preventDefault();
      items[target].focus();
    });
    menu.addEventListener('click',event=>{
      if(!event.target.closest('button'))return;
      if(botGoalsState.activeGoalId!==g.id||!useMenu(g,state(g)))event.stopPropagation();
      closeApPicker();
      trigger.focus({preventScroll:true});
    });
    document.body.appendChild(menu);
    _apOpenTrigger=trigger;
    trigger.setAttribute('aria-expanded','true');
    positionApPopover(menu,trigger,'right',false);
    items[0].focus({preventScroll:true});
  }

  function center(g) {
    const s=state(g), all=groups(g), planning=isPlan(g);
    const summary=s.home?null:overview(g,s), compact=summary&&s.mode!=='full';
    const shown=compact?groups(summary):all;
    const tabs=summary?`<div class="bgt-seg gc-modes">
      ${button('mode',lang('概览','Overview'),'overview','bgt-seg-btn'+(compact?' is-active':''),'aria-pressed="'+!!compact+'"')}
      ${button('mode',lang('完整图','Full graph'),'full','bgt-seg-btn'+(!compact?' is-active':''),'aria-pressed="'+!compact+'"')}
    </div>`:'';
    const lanes=compact&&summary.choices.length?`<div class="gc-lanes">
      ${['',...summary.choices].map(key=>button('lane',key||lang('全部','All'),key,'gc-lane'+(summary.filter===key?' active':''),'aria-pressed="'+(summary.filter===key)+'"')).join('')}
    </div>`:'';


    const tools=`<div class="gc-tools">${planning&&!compact?button('newGroup',lang('＋ 阶段','＋ Stage')):''}${button('fit',lang('全图','Fit'))}${button('minus','−')}<small class="gc-zoom"></small>${button('plus','+')}</div>`;
    const back = native('botgoalback',lang('返回 Vixi','Back to Vixi'),g.id,'','bgt-head-back');
    const actions = `${useMenu(g,s)?menuTrigger(g):toolsFor(g,s)}
      ${planning && !s.home ? button('check',lang('核对并启动','Review and start'),'','bgt-btn-primary',!all.size || botGoalsState.pmBusy ? 'disabled' : '') : ''}
      ${mutable(g) || g.status === 'paused' ? button(g.status === 'paused'?'resume':'pause',g.status === 'paused'?lang('恢复专项','Resume'):lang('暂停专项','Pause')) : ''}
      ${g.status === 'review' ? button('finish',lang('验收专项','Review goal'),'','bgt-btn-primary') : ''}`;
    if (typeof _applyBotDesktopTitlebar === 'function') _applyBotDesktopTitlebar({title:g.title,
      customCrumbHtml: back + `<span class="bgt-head-title">${h(g.title)}</span>`, actions: `<div class="bgt-head-actions">${actions}</div>`});
    if(s.home)return GoalJourney.center(g,s,all,status,back,actions);
    const columnar=isColumnar(g,all,compact);
    const trialRun=latestTrial(g);
    const chkMap=trialCheckMap(g,trialRun);
    const riskIds=riskNodeIds(g,chkMap);
    const cfilter=planning?(s.cfilter||'all'):'all';
    const meCnt=planning?g.nodes.filter(n=>n.owner_type==='me').length:0;
    const riskCnt=planning?g.nodes.filter(n=>riskIds.has(n.id)).length:0;
    const filterBar=planning&&!compact&&g.nodes.length?`<div class="gc-cfilters">
      ${button('cfilter',lang('全部','All'),'all','gc-cf'+(cfilter==='all'?' is-active':''),'aria-pressed="'+(cfilter==='all')+'"')}
      ${button('cfilter',lang('需我','Mine')+' '+meCnt,'me','gc-cf'+(cfilter==='me'?' is-active':''),'aria-pressed="'+(cfilter==='me')+'"')}
      ${riskCnt?button('cfilter',lang('有风险','Risk')+' '+riskCnt,'risk','gc-cf is-warn'+(cfilter==='risk'?' is-active':''),'aria-pressed="'+(cfilter==='risk')+'"'):''}
    </div>`:'';
    const liveRes=(planning&&s.trialBusy&&s.trialLiveResults)||{};
    const liveActiveNodes=(planning&&s.trialBusy&&s.trialActiveNodes)||new Set();
    const cards = [...shown.values()].map((b,i) => {
      const folded = collapsed(g,b.id);
      const stageTasks=all.get(b.id).tasks;
      const total = stageTasks.length;
      const done = stageTasks.filter(n=>n.status==='done').length;
      const stageSim=planning&&s.trialBusy&&(s.trialActivePhase===b.id||stageTasks.some(t=>liveActiveNodes.has(t.id)));
      const head=`<div class="gc-stage${s.focus===b.id?' picked':''}" data-stage="${h(b.id)}" data-bot-key="stage:${h(b.id)}">
        <div class="gc-stage-head${stageSim?' is-simulating':''}" data-drag="${h(b.id)}">
          <button class="gc-fold" data-cmd="botgoalcanvas" data-act="collapse" data-key="${h(b.id)}" aria-expanded="${!folded}" aria-label="${h(b.name)}">${glyph('M6 9L12 15L18 9')}</button>
          ${planning&&!compact?`<span class="gc-stage-no">${String(i+1).padStart(2,'0')}</span>`:''}
          ${button('scope',b.name,b.id,'gc-stage-title','title="'+h(b.name)+'"')}
          ${stageSim?`<span class="gc-sim-pill">${lang('演练中','Running')}</span>`:`<span class="gc-count">${planning?total:lang('完成 ','Done ')+done+'/'+total}</span>`}
          ${planning&&!compact?native('botgoaladdnodeopen','＋',g.id,'data-phase-id="'+h(b.id)+'" title="'+lang('添加阶段任务','Add task to stage')+'"','gc-fold'):''}
        </div></div>`;
      if(folded)return head;
      if(compact)return head+b.tasks.map(n=>overviewCard(g,s,n,summary)).join('');
      return head+b.tasks.map(n=>{
        const selected=s.task===n.id, st=status(g,n);
        const progress=planning?null:GoalReporting.progress(g,n);
        const owner=n.owner_label||lang('待分配','Unassigned');
        const short=g.chat_labels?.['tasks:'+n.id];
        const display=planning&&short?.[0]===n.title&&short[1]?short[1]:n.title;
        const title=planning?`${n.title} · ${owner}`:n.title;
        const isSimNode=planning&&s.trialBusy&&liveActiveNodes.has(n.id);
        const chk=planning?(s.trialBusy?(liveRes[n.id]?{result:liveRes[n.id]}:null):chkMap.get(n.id)):null;
        const hasRisk=planning&&!s.trialBusy&&riskIds.has(n.id);
        const dimmed=cfilter==='me'?n.owner_type!=='me':cfilter==='risk'?!hasRisk:false;
        const dotCls=isSimNode?'is-live':chk?.result==='ok'?'is-ok':(chk?.result==='revise'||hasRisk)?'is-warn':chk?.result==='held'?'is-held':chk?.result==='unknown'?'is-unknown':'';
        const m=planning?(g.milestones?.find(x=>x.id===n.id)||n):null;
        const simOut=chk?.sample?.output||'';
        const outSnippet=columnar?(isSimNode?lang('正在推演输入与交接…','Simulating handoff…'):(simOut||m?.playbook?.output||m?.criteria||'')):'';
        const ownerShort=n.owner_type==='me'?lang('我','Me'):'Agent';
        const resTag=isSimNode?`<span class="gc-col-res is-live">${lang('演练中','Testing')}</span>`
          :chk?.result==='ok'?`<span class="gc-col-res is-ok">${lang('通过','OK')}</span>`
          :chk?.result==='revise'?`<span class="gc-col-res is-warn">${lang('需修','Fix')}</span>`
          :chk?.result==='held'?`<span class="gc-col-res">${lang('等上游','Held')}</span>`:'';
        const cardInner=columnar
          ?`<div class="gc-col-top">${dotCls?`<span class="gc-tdot ${dotCls}" aria-hidden="true"></span>`:'<span class="gchat-pin" aria-hidden="true"></span>'}<span class="gc-task-title">${h(display)}${_bgtCadenceBadgeHtml(n)}</span>${resTag}</div>
            <div class="gc-col-bot"><span class="gc-col-out">${h(outSnippet||owner)}</span><span class="gc-col-own${n.owner_type==='me'?' is-me':''}">${h(ownerShort)}</span></div>`
          :`${planning?(isSimNode?'<span class="gc-tdot is-live" aria-hidden="true"></span>':dotCls?`<span class="gc-tdot ${dotCls}" aria-hidden="true"></span>`:(n.owner_type==='me'?glyph(glyphs.person):'<span class="gchat-pin" aria-hidden="true"></span>')):''}
          <span class="gc-task-title">${h(display)}${_bgtCadenceBadgeHtml(n)}</span>
          ${planning?'':`<span class="gc-meta"><span class="gc-state is-${st}">${h(statuses()[st])}</span>
          <span class="gr-card-value" title="${h(progress.text)}">${h(n.run_summary?.total?`${n.run_summary.done}/${n.run_summary.total} ${n.cadence?.mode==='window'?lang('期','runs'):lang('批','runs')}`:(st==='done'&&!n.progress_report?n.due||'':progress.text))}</span></span>
          ${['running','need','paused'].includes(st)?progress.bar:''}`}`;
        return `<div class="gc-frame${dimmed?' is-dimmed':''}" data-bot-key="task:${h(n.id)}" data-phase="${h(b.id)}" data-task="${h(n.id)}">
          <button type="button" class="gc-card${selected?' picked':''}${isSimNode?' is-simulating':''}${chk?.result?' is-chk-'+h(chk.result):''}${hasRisk?' is-risk':''}" data-cmd="botgoalcanvas" data-act="task" data-key="${h(n.id)}" title="${h(title)}" aria-label="${h(title)}">
          ${cardInner}</button>
          ${planning?button('edit',lang('编辑','Edit'),n.id,'gc-pencil'):''}
          ${planning?`<button class="gc-port in" data-port="in" aria-label="${lang('前置连接点','Input port')}"></button><button class="gc-port out" data-port="out" title="${lang('拖到下游任务或空白处','Drag to another task or empty space')}" aria-label="${lang('下游连接点','Output port')}"></button>`: ''}
        </div>`;
      }).join('');
    }).join('');
    const empty = `<div class="gc-intent"><strong>${h(g.title)}</strong><p>${h(g.brief || '')}</p>
      <p>${h(botGoalsState.draftingGoalId===g.id ? lang('Vixi 正在拟定事项、任务与交接关系…','Vixi is drafting the plan…') : lang('先和 Vixi 讨论，或手动添加任务。确认方案前不会派工。','Discuss the plan or add a task. Work starts only after confirmation.'))}</p>
      ${native('botgoaldraftplan',lang('生成方案','Draft plan'),g.id,botGoalsState.pmBusy?'disabled':'','bgt-btn-primary')}</div>`;
    const trialBar=planning?renderTrialBar(g,s,trialRun):'';
    return `<div class="bot-v4-main bgt-center-shell gc-shell${compact?' gc-overview':planning?' gc-draft':''}${columnar?' gc-columnar':''}" data-bot-key="gc:${h(g.id)}">
      <div class="gc-mobile">${back}${actions}</div>
      <div class="gc-bar">${planning?button('tab',lang('返回对话','Chat'),'feed','bgt-btn-text'):''}${tabs}${tools}<span class="bgt-badge">${h(planning?lang('草稿','Draft'):g.status==='done'?lang('已验收','Accepted'):g.status==='review'?lang('待验收','Review'):g.status==='paused'?lang('已暂停','Paused'):lang('专项画布','Goal canvas'))}</span>
      <span class="gc-bar-stat">${lang('阶段','Stages')} ${all.size}</span>${planning?'<span class="gc-bar-stat">'+lang('任务','Tasks')+' '+g.nodes.length+'</span>':GoalReporting.rollup(g.nodes)+activity(g,g.nodes.filter(n=>n.status!=='done'))}
      ${filterBar}
      <span class="gc-flex"></span>${!g.canvas?'<small>'+lang('沿用原调度','Original scheduling')+'</small>':''}${planning&&!compact&&g.nodes.length?button('quickTrial',s.trialBusy?lang('演练中…','Running…'):(trialRun?lang('重新演练','Re-test'):lang('模拟演练','Test run')),'','bgt-btn-subtle',s.trialBusy||botGoalsState.pmBusy?'disabled':''):''}${button('tab',lang('所有任务','All tasks'),'tasks')}${compact?'':button('layout',lang('自动排列','Arrange'))}</div>
      ${lanes}${trialBar}
      <div class="gc-view" data-bot-key="gc-view:${compact?'overview':'full'}" data-id="${h(g.id)}">${all.size ? `<div class="gc-world"><svg class="gc-edges" aria-hidden="true"></svg>${cards}</div>` : empty}</div>
      ${localEditor(g,s,all)}${wireEditor(g,s,all)}
      ${planning?'':`<div class="gc-foot"><span>${compact?lang('点击任务组查看明细','Open a group for details'):h(g.pm_feed?.at(-1)?.time_label || '')+' · '+lang('最近更新','Last update')}</span>${button('tab',lang('返回对话','Chat'),'feed')}</div>`}
      ${GoalChat.dock(g,canvasTopic(g,s))}</div>`;
  }
  const W=208,H=72,pad=16,gap=44,stepY=H+18,header=62,stageWidth=W+2*pad;
  const planWidth=166,planHeight=52,colW=208,colH=74;
  const collapsed=(g,id)=>!!botGoalsState.collapsedBranches[g.id+':'+id];
  const latestTrial=g=>{const r=g?.journey?.runs?.[0];return r&&r.current?r:null;};
  function trialCheckMap(g,run){
    const m=new Map();
    for(const c of (run||latestTrial(g))?.checks||[])if(c?.id)m.set(c.id,c);
    return m;
  }
  function riskNodeIds(g,chkMap){
    const ids=new Set();
    for(const [id,c] of chkMap)if(c.result==='revise'||c.unsafe)ids.add(id);
    const rep=g?.draft_review||g?.pm_feed?.at(-1)?.design_review;
    for(const f of rep?.verifier_findings||[])if(f?.node_id&&f?.verdict==='confirmed')ids.add(f.node_id);
    for(const c of g?.readiness?.structure_cycle||[])if(c?.id)ids.add(c.id);
    return ids;
  }
  function isColumnar(g,map,compact){
    if(compact||!isPlan(g)||!map||!map.size)return false;
    let totalCols=0;
    for(const b of map.values()){
      if(collapsed(g,b.id))continue;
      totalCols+=stageGrid(b.tasks).columns;
    }
    return totalCols>6;
  }
  function renderTrialBar(g,s,run){
    if(s.trialBusy){
      const stageName=s.trialActivePhase?(g.phases?.find(p=>p.id===s.trialActivePhase)?.title||''):'';
      const total=s.trialTotal||s.trialCount||g.nodes.length||0;
      const done=Math.min(total,s.trialDone||0);
      const progTxt=total?` (${done}/${total})`:'';
      const labels={
        prepare:lang('准备结构检查…','Checking structure…'),
        table:lang('核对本地表格…','Checking local table…'),
        simulate:stageName?lang(`正在演练「${stageName}」${progTxt}…`,`Simulating "${stageName}"${progTxt}…`):lang(`正在逐阶段推演交接${progTxt}…`,`Simulating stages${progTxt}…`),
        verify:lang('汇总演练结果…','Summarizing results…'),
        save:lang('保存演练记录…','Saving trial…'),
      };
      const label=labels[s.trialPhase]||lang('正在演练方案…','Rehearsing plan…');
      const sec=Math.max(0,Math.floor((s.trialElapsedMs||0)/1000));
      const meterAttr=total&&done>0?` value="${done}" max="${total}"`:'';
      return `<div class="gc-trial-bar is-busy" role="status"><span class="gchat-sdot is-live" aria-hidden="true"></span><span class="gc-tb-label">${h(label)}</span><span class="gc-tb-time">${sec}s</span><progress class="gc-trial-meter"${meterAttr}></progress></div>`;
    }
    if(!run)return '';
    const dismissKey=`${g.revision}:${run.created||run.request||run.status}`;
    if(s.trialBarDismissed===dismissKey)return '';
    const counts={ok:0,revise:0,held:0,unknown:0};
    for(const c of run.checks||[])if(c?.result in counts)counts[c.result]++;
    const parts=[lang(`通过 ${counts.ok}`,`OK ${counts.ok}`)];
    if(counts.revise)parts.push(lang(`需修正 ${counts.revise}`,`Revise ${counts.revise}`));
    if(counts.held)parts.push(lang(`等待上游 ${counts.held}`,`Held ${counts.held}`));
    if(counts.unknown)parts.push(lang(`待实证 ${counts.unknown}`,`Unverified ${counts.unknown}`));
    const dotCls=counts.revise?'is-warn':counts.ok&&!counts.held&&!counts.unknown?'is-ok':'';
    const actBtn=counts.revise
      ?button('fixTrial',lang('让 Vixi 修','Ask Vixi to fix'),'','bgt-btn-primary')
      :button('check',lang('核对并启动','Review & start'),'','bgt-btn-primary');
    const retryBtn=button('quickTrial',lang('重新演练','Re-test'),'','bgt-btn-subtle');
    return `<div class="gc-trial-bar${counts.revise?' is-warn':''}" role="status">${dotCls?`<span class="gchat-sdot ${dotCls}" aria-hidden="true"></span>`:''}<span class="gc-tb-label">${lang('演练完成：','Trial done: ')}${h(parts.join(' · '))}</span><span class="gc-flex"></span>${retryBtn}${actBtn}${GoalJourney.action('result',lang('查看报告','Full report'),'','bgt-btn-text')}${button('dismissTrialBar','×',dismissKey,'bot-icon-btn gc-tb-close','aria-label="'+lang('关闭','Dismiss')+'"')}</div>`;
  }

  // Only dependencies inside this stage determine its columns. Keep independent
  // chains together, even when the tree lists all sources before all handoffs.
  function stageGrid(nodes){
    const ids=new Set(nodes.map(n=>n.id));
    const parents=new Map(),neighbors=new Map(nodes.map(n=>[n.id,[]]));
    for(const n of nodes){
      const inputs=(n.deps||[]).filter(id=>ids.has(id));
      parents.set(n.id,inputs);
      for(const id of inputs){
        neighbors.get(id).push(n.id);
        neighbors.get(n.id).push(id);
      }
    }
    const depth=new Map(), cells=new Map();
    function column(id){
      if(depth.has(id))return depth.get(id);
      depth.set(id,0); // Terminate even for malformed legacy cycles.
      const value=Math.max(0,...parents.get(id).map(p=>column(p)+1));
      depth.set(id,value);
      return value;
    }
    let rows=0,columns=1;
    for(const root of nodes){
      if(cells.has(root.id))continue;
      const component=new Set([root.id]);
      for(const id of component)for(const peer of neighbors.get(id))component.add(peer);
      const layers=[];
      for(const n of nodes){
        if(component.has(n.id))(layers[column(n.id)]??=[]).push(n.id);
      }
      const height=Math.max(...layers.map(layer=>layer.length));
      const inputRow=id=>{
        const inputs=parents.get(id);
        return inputs.reduce((sum,p)=>sum+(cells.get(p)?.row??0),0)/Math.max(1,inputs.length);
      };
      layers.forEach((layer,col)=>{
        // Stable ties preserve tree order for parallel branches.
        if(col)layer.sort((a,b)=>inputRow(a)-inputRow(b));
        layer.forEach((id,i)=>cells.set(id,{col,row:rows+i+(height-layer.length)/2}));
      });
      columns=Math.max(columns,layers.length);
      rows+=height;
    }
    return {cells,rows,columns};
  }

  function graphLayout(g,map,compact=false){
    const columnar=isColumnar(g,map,compact);
    const draft=!compact&&isPlan(g);
    const s=state(g), phases=new Map(), tasks=new Map();
    if(columnar){
      const spaceX=16, spaceY=14, stageGapX=32, stageGapY=36, maxRows=8, maxPerRow=map.size>6?5:map.size;
      let left=0, top=0, rowMaxH=0, inRow=0;
      for(const b of map.values()){
        const folded=collapsed(g,b.id), saved=s.pos[b.id];
        const stageCols=folded?1:Math.min(4,Math.max(1,Math.ceil(b.tasks.length/maxRows)));
        const rowsPerCol=folded?0:Math.max(1,Math.ceil(b.tasks.length/stageCols));
        const bw=pad*2+stageCols*colW+(stageCols-1)*spaceX;
        const bh=folded?52:header+rowsPerCol*colH+Math.max(0,rowsPerCol-1)*spaceY+14;
        if(inRow>=maxPerRow){left=0;top+=rowMaxH+stageGapY;rowMaxH=0;inRow=0;}
        const box={x:left,y:top,width:bw,height:bh,folded};
        if(Number.isFinite(saved?.x)&&Number.isFinite(saved?.y))Object.assign(box,{x:saved.x,y:saved.y});
        phases.set(b.id,box);
        b.tasks.forEach((t,idx)=>{
          const col=Math.floor(idx/rowsPerCol), row=idx%rowsPerCol;
          tasks.set(t.id,{box,col,row});
        });
        left+=bw+stageGapX;
        rowMaxH=Math.max(rowMaxH,bh);
        inRow++;
      }
      const locate=id=>{
        const item=tasks.get(id);
        if(!item)return null;
        if(item.box.folded)return item.box;
        return {x:item.box.x+pad+item.col*(colW+spaceX),y:item.box.y+header+item.row*(colH+spaceY),width:colW,height:colH,box:item.box};
      };
      return {phases,locate,via:()=>null,columnar:true};
    }
    const width=compact?146:draft?planWidth:W, height=compact?104:draft?planHeight:H, space=compact?30:gap;
    const ranks=new Map(),slots=[];
    let left=0;
    for(const b of map.values()){
      const folded=collapsed(g,b.id),saved=!compact&&s.pos[b.id],grid=stageGrid(b.tasks);
      const box={x:left,y:0,width:width+2*pad+(folded?0:(grid.columns-1)*(width+space)),
        height:folded?52:header+grid.rows*(height+18),folded};
      if(Number.isFinite(saved?.x)&&Number.isFinite(saved?.y))Object.assign(box,{x:saved.x,y:saved.y});
      phases.set(b.id,box);
      for(const [id,cell] of grid.cells){
        tasks.set(id,{box,...cell});
        ranks.set(id,slots.length+cell.col);
      }
      for(let col=0;col<grid.columns;col++)slots.push({box,col});
      left+=box.width+space;
    }
    // Reserve through-lanes before placing nodes. Manual and folded layouts
    // retain their own coordinates and use the obstacle router below.
    const automatic=draft && ![...phases.values()].some(b=>b.folded);
    const layers=automatic&&GoalChat.layout([...map.values()],ranks);
    // Preserve separate components in a single stage without through-lanes.
    const graph=layers&&(map.size>1||layers.edges.some(e=>e.waypoints.length>2))?layers:null;
    const routes=new Map();
    if(graph){
      const rows=Math.max(...graph.columns.map(c=>c.length));
      for(const box of phases.values())box.height=header+rows*(height+32);
      for(const col of graph.columns)col.forEach((node,i)=>{
        const stride=col.length===1?1:Math.min(2,(rows-1)/(col.length-1));
        node.row=(rows-1)/2+(i-(col.length-1)/2)*stride;
        if(!node.route)tasks.get(node.id).row=node.row;
      });
      // A single root or tail can line up with its only neighbour.
      for(const col of graph.columns){
        if(col.length!==1)continue;
        const n=col[0];
        const peers=n.before||n.after;
        if(!n.route&&(!n.before||!n.after)&&peers?.size===1){
          n.row=peers.values().next().value.row;
          tasks.get(n.id).row=n.row;
        }
      }
      for(const edge of graph.edges){
        if(edge.waypoints.length<3)continue;
        if(!routes.has(edge.from))routes.set(edge.from,new Map());
        routes.get(edge.from).set(edge.to,edge.waypoints.slice(1,-1));
      }
    }
    const point=({box,col,row})=>({x:box.x+pad+col*(width+space),y:box.y+header+row*(height+(graph?32:18)),width,height,box});
    const via=(from,to)=>{
      const waypoints=routes.get(from)?.get(to);
      return waypoints&&!Object.keys(s.pos).length?waypoints.map(n=>point({...slots[n.rank],row:n.row})):null;
    };
    const locate=id=>{
      const item=tasks.get(id);
      if(!item)return null;
      const {box}=item;
      return box.folded?box:point(item);
    };
    return {phases,locate,via};
  }

  function connector(a,b,layout){
    if(layout.columnar&&Math.abs(a.x-b.x)<4&&b.y>a.y&&a.box===b.box){
      const cx=a.x+a.width/2, ay=a.y+a.height, by=b.y;
      if(by-ay<=28)return `M${cx} ${ay} L${cx} ${by}`;
      const gx=a.x+a.width+8, y1=a.y+a.height/2, y2=b.y+b.height/2, r=6;
      return `M${a.x+a.width} ${y1} H${gx-r} Q${gx} ${y1} ${gx} ${y1+r} V${y2-r} Q${gx} ${y2} ${gx-r} ${y2} H${b.x+b.width}`;
    }
    const right=a.x+a.width,y=a.y+a.height/2,x=b.x,z=b.y+b.height/2;
    const direct=()=>{
      const bend=Math.min(65,(x-right)*.52);
      return `M${right} ${y} C${right+bend} ${y},${x-bend} ${z},${x} ${z}`;
    };
    const from=a.box||a,to=b.box||b;
    // Neighboring columns have a clear corridor between the two side ports.
    if(x>right && x-right<=gap+2*pad)return direct();
    const middle=[...layout.phases.values()].filter(p=>p.x>right && p.x+p.width<x);
    const interior=right<from.x+from.width-pad || x>to.x+pad;
    const under=Math.max(...middle.map(p=>p.y+p.height+14));
    if(x>right && !interior && Math.min(y,z)>=under)return direct();
    // Skip-level links travel in the gap under the header, or outside the
    // intervening stages. This keeps the lines off titles and task bodies.
    const top=Math.min(...[...layout.phases.values()].map(p=>p.y))-14;
    const via=x<=right?top:interior?(!middle.length&&from.y===to.y?from.y+header-8:top):under;
    const u=right+gap/2,v=x-gap/2,sign=u<v?1:-1;
    const dy=Math.sign(via-y),dz=Math.sign(z-via);
    const r=Math.min(8,Math.abs(via-y)/2,Math.abs(via-z)/2,Math.abs(v-u)/2);
    return `M${right} ${y} H${u-r} Q${u} ${y} ${u} ${y+dy*r}
      V${via-dy*r} Q${u} ${via} ${u+sign*r} ${via}
      H${v-sign*r} Q${v} ${via} ${v} ${via+dz*r}
      V${z-dz*r} Q${v} ${z} ${v+r} ${z} H${x}`;
  }

  function drawTaskLinks(world,g,s,layout,compact){
    const svg=world.querySelector('.gc-edges');
    let paths='<defs><marker id="gcArrow" markerWidth="7" markerHeight="7" refX="6" refY="3.5" orient="auto"><path d="M1 1L6 3.5L1 6" fill="none" stroke="currentColor"/></marker></defs>';
    const summaries=new Set();
    const marker=isPlan(g)?'':'marker-end="url(#gcArrow)"';
    const riskIds=isPlan(g)?riskNodeIds(g,trialCheckMap(g)):new Set();
    const liveActive=(isPlan(g)&&s.trialBusy&&s.trialActiveNodes)||new Set();
    const liveRes=(isPlan(g)&&s.trialBusy&&s.trialLiveResults)||{};
    for(const task of g.nodes)for(const parent of deps(g,task)){
      let a=layout.locate(parent.id),b=layout.locate(task.id);
      if(!a||!b||a===b)continue;
      const folded=a.folded||b.folded;
      if(folded){
        const pair=JSON.stringify([parent.phase_id,task.phase_id]);
        a=layout.phases.get(parent.phase_id);
        b=layout.phases.get(task.phase_id);
        if(summaries.has(pair))continue;
        summaries.add(pair);
      }
      const path=layout.via(parent.id,task.id);
      const d=path?GoalChat.curve([a,...path,b].map(p=>({l:p.x,r:p.x+p.width,y:p.y+p.height/2}))):connector(a,b,layout);
      const flowing=s.trialBusy&&(liveActive.has(task.id)||(liveActive.has(parent.id)&&liveActive.has(task.id)));
      const doneEdge=s.trialBusy&&liveRes[parent.id]==='ok'&&liveRes[task.id]==='ok';
      const selected=s.task? [task,parent].some(n=>n.members?n.members.some(m=>m.id===s.task):n.id===s.task):([task.phase_id,parent.phase_id].includes(s.focus)||riskIds.has(task.id)||riskIds.has(parent.id));
      paths+=`<path class="gc-edge${flowing?' is-flowing':doneEdge?' is-passed':selected?' on':s.task?' muted':''}${folded?' summary':''}" data-from="${h(parent.id)}" data-to="${h(task.id)}" d="${d}" ${marker}/>`;
      if(!folded&&!compact)paths+=`<path class="gc-hit" data-from="${h(parent.id)}" data-to="${h(task.id)}" d="${d}"><title>${h(parent.title)} → ${h(task.title)}</title></path>`;
    }
    svg.innerHTML=paths;
  }

  function sync() {
    const view=document.querySelector('.gc-view,.gj-shell'), g=view&&_bgtGetGoal(view.dataset.id);
    if(!g)return;
    const s=state(g), world=view.querySelector('.gc-world');
    const projection=view.closest('.gc-overview')&&overview(g,s);
    const graph=projection||g, compact=!!projection, map=groups(graph);
    const shell=view.closest('.bot-v4-shell');
    if(shell)shell.classList.remove('gc-planning');
    GoalChat.sync(view,g,s);
    const editor=document.getElementById('agentInput');
    const editBox=shell?.querySelector('.gc-editor');
    if(editBox&&s.edit){
      const title=editBox.querySelector('#gcEditTitle'),body=editBox.querySelector('#gcEditBody');
      if(title&&body){
        title.oninput=()=>{s.edit.title=title.value;};
        body.oninput=()=>{s.edit.body=body.value;};
        editBox.onkeydown=e=>{
          if(e.isComposing)return;
          if(e.key==='Escape'){e.preventDefault();inlineAction(g,s,'cancelEdit');}
          if(e.key==='Enter'&&(e.metaKey||e.ctrlKey)){e.preventDefault();inlineAction(g,s,'saveEdit',s.edit.id);}
        };
      }
    }
    const input=document.getElementById('gcMatterName');
    if(input)input.oninput=()=>{botGoalsState.addNodeDraft.newMatter=input.value;};
    if( !isPlan(g) && ['active','blocked'].includes(g.status) && !s.polling) {
      s.polling=setInterval(async()=>{
        if(!document.querySelector('.gc-view,.gj-shell')||botGoalsState.activeGoalId!==g.id){
          clearInterval(s.polling);s.polling=null;return;
        }
        if(document.hidden||s.loading||botGoalsState.pmBusy||s.saving)return;
        const current=_bgtGetGoal(g.id);
        if(!mutable(current))return;
        s.loading=true;
        try{
          const fresh=await loadBotGoalDetail(g.id,{silent:true});
          if(fresh&&botGoalsState.activeGoalId===g.id&&botState.rightMode==='goal'&&
            (fresh.revision!==current.revision||JSON.stringify(fresh.nodes)!==JSON.stringify(current.nodes)||JSON.stringify(fresh.repeat)!==JSON.stringify(current.repeat)||JSON.stringify(fresh.journey)!==JSON.stringify(current.journey)))render();
        }finally{s.loading=false;}
      },5000);
    }
    if(editBox && s.wire){
      const title=editBox.querySelector('#gcNewName'),body=editBox.querySelector('#gcNewBody');
      if(title)title.oninput=()=>{s.wire.title=title.value;};
      if(body)body.oninput=()=>{s.wire.body=body.value;};
      editBox.onkeydown=e=>{if(e.key==='Escape'&&!e.isComposing)wireAction(g,s,'cancelWire');};
    }
    if(!world)return;
    const expanded=world.querySelector('.gc-members');
    if(expanded)expanded.onkeydown=e=>{
      if(e.key==='Escape'){s.openBundle='';render();}
    };
    const layout=graphLayout(g,map,compact);
    const transform=()=>{
      world.style.transform=`translate(${s.x}px,${s.y}px) scale(${s.zoom})`;
      const zoomLabel=view.parentElement.querySelector('.gc-zoom');
      if(zoomLabel)zoomLabel.textContent=Math.round(s.zoom*100)+'%';
      if(editBox){
        const p=layout.locate(s.edit?.id||s.wire?.target||s.wire?.source)||s.wire?.point||{x:0,y:0};
        if(p){
          const left=p.x*s.zoom+s.x,top=p.y*s.zoom+s.y;
          const width=editBox.offsetWidth;
          const right=left+(p.width||planWidth)*s.zoom;
          const x=right+width+24<=view.clientWidth?right+10:left-width-10;
          editBox.style.left=Math.max(8,Math.min(view.clientWidth-width-8,x))+'px';
          editBox.style.top=Math.max(8,Math.min(view.parentElement.clientHeight-editBox.offsetHeight-8,view.offsetTop+top))+'px';
        }
      }
      view.style.backgroundPosition=`${s.x}px ${s.y}px`;
    };
    const draw=()=>{
      if(!view.isConnected||!layout.phases.size)return;
      const pts=[...layout.phases.values()];
      if(s.auto&&view.clientWidth&&view.clientHeight){
        const x=Math.min(...pts.map(p=>p.x)),y=Math.min(...pts.map(p=>p.y));
        const w=Math.max(...pts.map(p=>p.x+p.width))-x,ht=Math.max(...pts.map(p=>p.y+p.height))-y;
        const available=Math.max(120,view.clientWidth-40);
        const fit=Math.min(1,available/w,Math.max(80,view.clientHeight-84)/ht);
        // Show every stage when possible, but don't shrink a wide plan to a thumbnail.
        const byWidth=Math.min(1,available/w);
        s.zoom=(s.fitAll||layout.columnar)?fit:byWidth>=(isPlan(g) ? .74 : .6)?byWidth:Math.min(.78,available/stageWidth);
        s.x=Math.max(20,(view.clientWidth-w*s.zoom)/2)-x*s.zoom;
        const room=view.clientHeight-ht*s.zoom;
        s.y=Math.max(16,room*.44)-y*s.zoom;
      }
      for(const el of world.querySelectorAll('.gc-stage')){
        const box=layout.phases.get(el.dataset.stage);
        if(box)Object.assign(el.style,{width:box.width+'px',height:box.height+'px',transform:`translate(${box.x}px,${box.y}px)`});
      }
      for(const el of world.querySelectorAll('.gc-frame')){
        const p=layout.locate(el.dataset.task);
        if(p)el.style.transform=`translate(${p.x}px,${p.y}px)`;
      }
      drawTaskLinks(world,graph,s,layout,compact);
      transform();
      if(expanded){
        const bounds=view.getBoundingClientRect(),card=expanded.parentElement.getBoundingClientRect();
        const below=bounds.bottom-card.bottom-10,above=card.top-bounds.top-10;
        const up=below<145 && above>below;
        expanded.classList.toggle('open-up',up);
        expanded.style.maxHeight=Math.max(52,(up?above:below)/s.zoom)+'px';
        expanded.style.left=Math.min(0,(bounds.right-card.left-10)/s.zoom-expanded.offsetWidth)+'px';
      }
    };

    const zoom=(factor,x=view.clientWidth/2,y=view.clientHeight/2)=>{
      const z=Math.max(.05,Math.min(2.4,s.zoom*factor));
      s.x=x-(x-s.x)*z/s.zoom;s.y=y-(y-s.y)*z/s.zoom;s.zoom=z;s.auto=false;transform();
    };
    const canWire=isPlan(g)&&!compact;
    if(canWire)bindWire(view,world,g,s,layout);
    else view.ondblclick=null;
    view.gcZoom=zoom;
    view.onwheel=e=>{
      if(e.target.closest('.gc-members'))return;
      e.preventDefault();const box=view.getBoundingClientRect();
      if(e.ctrlKey||e.metaKey){zoom(Math.exp(-e.deltaY*.0015),e.clientX-box.left,e.clientY-box.top);return;}
      s.x-=e.deltaX;s.y-=e.deltaY;s.auto=false;transform();};
    view.onpointerdown=e=>{
      if(e.button!==0||e.target.closest('.gc-hit,.gc-pencil,.gc-fold'))return;
      if(canWire&&view.gcStart(e))return;
      if(compact&&e.target.closest('.gc-frame,.gc-stage-head')){view.gcMoved=false;return;}
      if(compact&&s.openBundle){s.openBundle='';render();return;}
      const card=compact?null:e.target.closest('.gc-frame,.gc-stage'),id=card?.dataset.stage||card?.dataset.phase,pt=layout.phases.get(id);
      view.gcMoved=false;view.gcDrag={id,x:e.clientX,y:e.clientY,ox:pt?.x??s.x,oy:pt?.y??s.y};
      if(!card)view.setPointerCapture(e.pointerId);
    };
    view.onpointermove=e=>{
      if(canWire&&view.gcMove(e))return;
      const d=view.gcDrag;if(!d||!e.buttons)return;
      const dx=e.clientX-d.x,dy=e.clientY-d.y;
      if(!d.moved&&Math.hypot(dx,dy)<5)return;
      view.gcMoved=d.moved=true;s.auto=false;view.setPointerCapture(e.pointerId);
      if(d.id){const p={x:d.ox+dx/s.zoom,y:d.oy+dy/s.zoom};Object.assign(layout.phases.get(d.id),p);s.pos={...s.pos,[d.id]:p};draw();}
      else{s.x=d.ox+dx;s.y=d.oy+dy;transform();}
    };
    view.onpointerup=view.onpointercancel=e=>{
      if(canWire&&view.gcEnd(e))return;
      if(view.gcDrag?.moved){try{localStorage.setItem('goal.chains.v1.'+g.id,JSON.stringify(s.pos));}catch{}}
      view.gcDrag=null;
    };
    view.onclick=e=>{
      if(view.gcMoved){e.stopPropagation();view.gcMoved=false;return;}
      const hit=e.target.closest('.gc-hit');
      if(hit&&isPlan(g)){openWire(g,hit.dataset.from,hit.dataset.to,null,true);return;}
      if(hit){selectTask(g,s,hit.dataset.to);}
    };
    if(!view.gcObserved){
      view.gcObserved=new ResizeObserver(()=>{if(view.isConnected)view.redraw?.();else view.gcObserved.disconnect();});
      view.gcObserved.observe(view);
    }
    if(!world.dataset.hoverBound){
      world.dataset.hoverBound='1';
      let litId='';
      const setLit=id=>{
        if(id===litId)return;
        litId=id;
        for(const p of world.querySelectorAll('.gc-edge.is-lit'))p.classList.remove('is-lit');
        if(id)for(const p of world.querySelectorAll(`.gc-edge[data-from="${CSS.escape(id)}"],.gc-edge[data-to="${CSS.escape(id)}"]`))p.classList.add('is-lit');
      };
      world.addEventListener('pointerover',e=>{const f=e.target.closest('.gc-frame');if(f)setLit(f.dataset.task||'');});
      world.addEventListener('pointerout',e=>{const f=e.target.closest('.gc-frame');if(f&&!f.contains(e.relatedTarget))setLit('');});
    }
    view.redraw=draw;draw();
  }
  function row(g,n,s) {
    const st = status(g,n), t = n.execution || {};
    const p=GoalReporting.progress(g,n);
    const parent=groups(g).get(n.phase_id)?.name||'';
    const busy=st==='running'||st==='need'||st==='paused';
    const upstream = deps(g,n);
    const hasRuns = (n.cadence?.mode && n.cadence.mode !== 'once') || (Array.isArray(n.runs) && n.runs.length > 0);
    const hint=(n.pending_verify||n.delegation_status==='waiting_review'||(n.runs||[]).some(r=>r.pending_verify))?lang('请验收交付','Review delivery'):
      (!isPlan(g)&&n.cadence?.mode==='batch'&&!n.source_closed&&!(n.runs||[]).length&&!upstream.some(m=>m.cadence?.mode==='batch')&&upstream.every(m=>m.status==='done'))?lang('可新增批次或结束来源','Add batch or close source'):
      t.reason==='agent_question'?lang('请回答执行方的问题','Answer the pending question'):
      t.reason==='plan_confirm'?lang('请确认方案','Review the plan'):
      n.owner_type==='me'?lang('请完成并确认','Complete and confirm'):
      n.owner_type==='external'?lang('请确认委派','Confirm delegation'):t.reason||n.wait_text||lang('查看卡点','Check blocker');
    const labels = statuses(), selected = s.task===n.id;
    const hold = held(g,n.phase_id), done = n.status==='done';
    const enabled = (!n.cadence || n.cadence.mode === 'once') && !n.task_id && !hold && mutable(g) && !done && upstream.every(m=>m.status==='done');
    const attrs = `data-node="${h(n.id)}" data-goal="${h(g.id)}"`;
    const meta=isPlan(g)?((n.progress_plan?.mode&&n.progress_plan.mode!=='auto')?p.text:(!s.focus?parent:'')):st==='need'?hint:busy?[p.phase!==p.text?p.phase:'',p.kind==='report'&&selected?'':p.step].filter(Boolean).join(' · '):
      [!s.focus?parent:'',st==='done'?n.owner_label:p.text].filter(Boolean).join(' · ');
    const chkNote=(()=>{
      if(!isPlan(g)||!selected)return '';
      const c=trialCheckMap(g).get(n.id);
      if(!c||c.result==='ok')return '';
      const txt=c.sample?.check||c.sample?.output||(c.unsafe?lang('外部动作建议改为人工确认','Add human gate for external action'):c.result==='held'?lang('等待上游节点通过','Waiting on upstream node'):lang('缺少实证样本','Unverified'));
      return `<p class="gc-detail-chk is-${h(c.result)}"><b>${h(lang('演练：','Trial: '))}</b>${h(txt)}</p>`;
    })();
    const detail = selected ? `<div class="gc-detail">
        ${chkNote}
        ${GoalReporting.detail(g,n,p)}
        ${hasRuns?_bgtRenderNodeRunsHtml(g,n):''}
        ${n.body && n.body!==n.title?(isPlan(g)?_bgtProse(n.body):
          '<details class="gr-description"><summary>'+lang('任务说明','Instructions')+'</summary>'+_bgtProse(n.body)+'</details>'):''}
        ${_bgtDeliveryPreview(g,n)}
        ${t.reason?'<p>'+h(t.reason)+'</p>':''}
        ${upstream.length?'<p>'+lang('前置','Inputs')+' · '+upstream.map(p=>h(p.title)+(p.status==='done'?' ✓':'')).join(' / ')+'</p>':''}
        <div class="gc-actions">
        ${isPlan(g)? native('botgoaleditnodeopen',lang('编辑任务和依赖','Edit task and links'),g.id,attrs)+native('botgoaldeletenode',lang('移除','Remove'),g.id,attrs,'bgt-btn-text'):''}
        ${n.pending_verify&&n.verify_matter_id?native('botgoalnodeverify',lang('验收通过','Accept'),g.id,attrs+' data-matter="'+h(n.verify_matter_id)+'" data-rev="'+h(n.verify_matter_revision)+'"','bgt-btn-primary'):''}
        ${n.task_id?native('botopentaskdetail',lang('打开任务','Open task'),n.task_id,'data-kind="task"','bgt-btn-primary'):''}
        ${enabled&&n.owner_type==='me'?native('botgoalnodedone',lang('确认本人已完成','Confirm my work'),g.id,attrs,'bgt-btn-primary'):''}
        ${n.owner_type==='external'&&(enabled||n.delegation_id)?button('delegation',lang('查看委派','View delegation'),n.id):''}
        ${button('discuss',lang('问 Vixi','Ask Vixi'),n.id)}
        </div></div>`:'';
    return `<div class="gc-item gr-${st}${selected?' picked':''}" data-bot-key="gc-task:${h(n.id)}">
      <button type="button" data-cmd="botgoalcanvas" data-act="row" data-key="${h(n.id)}" class="gc-row" aria-expanded="${selected}">
        <span class="gc-state is-${st}" aria-label="${h(labels[st])}"></span>
        <span class="gc-elide"><strong>${h(n.title)}${_bgtCadenceBadgeHtml(n)}</strong>${meta?`<small title="${h(meta)}">${h(meta)}</small>`:''}</span>
        <span class="gc-end">${h(n.run_summary?.total?`${n.run_summary.done}/${n.run_summary.total}`:(isPlan(g)?n.owner_label:labels[st]))}</span>
        ${busy&&!isPlan(g)?`<span class="gr-row-meter"><b>${h(p.text)}</b>${p.bar}
          <time>${p.updated?new Date(p.updated*1000).toLocaleTimeString([],{hour:'2-digit',minute:'2-digit'}):''}</time></span>`:''}
      </button>${detail}</div>`;
  }
  function tasks(g,s,approvals='') {
    const summary=s.mode!=='full'&&s.lane&&overview(g,s);
    const lane=summary?.filter, focus=!lane&&groups(g).get(s.focus);
    const items=lane?summary.branch:(focus?.tasks||g.nodes||[]);
    const options=Object.entries(statuses());
    const order=isPlan(g)?[['plan',lang('全部任务','All tasks')]]:options;
    const blocks=order.map(([key,label])=>{
      if(s.filter!=='all'&&s.filter!==key)return '';
      const list=items.filter(n=>key==='plan'||status(g,n)===key);
      if(!list.length)return '';
      const closed=s.filter==='all'&&s.closed.has(key)&&!list.some(n=>n.id===s.task);
      return `<section class="gc-section gr-section-${key}">
       ${button('fold',(closed?'＋ ':'− ')+label+'  '+list.length,key,'bgt-btn-text')}
       ${closed?'':list.map(n=>row(g,n,s)).join('')}</section>`;
    }).join('');
    return `<div class="gc-list" data-bot-key="gc-list:${h(g.id)}">${approvals}
      ${lane?`<div class="gc-scope">${button('clear',lang('全部','All'),'','bgt-btn-text')}<strong>${h(lane)} · ${items.length}</strong></div>`:''}
      ${focus?`<div class="gc-scope">${button('clear',lang('全部','All'),'','bgt-btn-text')}
        <strong>${s.from?h(groups(g).get(s.from)?.name)+' › ':''}${h(focus.name)}</strong>
        ${g.canvas&&mutable(g)?(g.deferred?.some(q=>q.phase_id===s.focus)?
          button('reviewHeld',lang('核对待定项','Review pending choices'),s.focus):
          button(held(g,s.focus)?'resume_phase':'hold_phase',held(g,s.focus)?lang('恢复事项','Resume'):lang('暂停事项','Pause'),s.focus)):''}</div>`:''}
      ${focus&&mutable(g)&&s.reviewHeld?.phase===s.focus&&s.reviewHeld.revision===g.revision?
        `<div class="gc-review">${g.deferred.filter(q=>q.phase_id===s.focus).map(q=>`<p>${h(q.question)}</p>`).join('')}
        <p>${lang('先核对下方任务。需要调整时，请在对话中改稿并采用变更。确认后按当前方案恢复本环节。','Review the tasks below. Apply changes first if needed. Confirm to resume this stage as shown.')}</p>
        ${button('resume_phase',lang('已核对，按当前方案恢复','Resume as reviewed'),s.focus,'bgt-btn-primary')}</div>`:''}
      ${!isPlan(g)?`<div class="gr-scope-progress">${lane||focus?lang('当前范围','Selection'):lang('专项进度','Goal progress')}${GoalReporting.rollup(items)}</div>`:''}
      ${!isPlan(g)?`<div class="gc-filters">${[['all',lang('全部','All')],...options].filter(([k])=>k==='all'||s.filter===k||items.some(n=>status(g,n)===k)).map(([k,label])=>button('filter',label,k,'gc-filter'+(s.filter===k?' on':''))).join('')}</div>`:''}
      ${blocks||'<p class="gc-sub">'+lang('没有匹配的任务','No matching tasks')+'</p>'}
      ${(!lane&&!focus&&typeof renderGoalSchedulesSectionHtml==='function')?renderGoalSchedulesSectionHtml(g,{hideWhenEmpty:true}):''}
      ${isPlan(g)?native('botgoaladdnodeopen',lang('＋ 添加任务','＋ Add task'),g.id):''}
    </div>`;
  }
  function topoSort(ms){
    const map=new Map((ms||[]).map(m=>[m.id,m])), seen=new Set(), out=[];
    while(out.length<map.size){
      const layer=[...map.values()].filter(m=>!seen.has(m.id)&&(m.deps||[]).every(d=>!map.has(d)||seen.has(d)));
      if(!layer.length){out.push(...[...map.values()].filter(m=>!seen.has(m.id)));break;}
      for(const m of layer){seen.add(m.id);out.push(m);}
    }
    return out;
  }
  function review(g, change) {
    const proposal=change?g.canvas_proposal:g;
    const ms=topoSort(proposal?.milestones||[]);
    const names=new Map(ms.map(n=>[n.id,n.title]));
    const title=change?lang('待采用的完整方案','Proposed plan'):lang('启动前核对','Review before starting');
    const removed=(g.milestones||[]).filter(n=>!names.has(n.id));
    const r=!change&&g.readiness;
    const roots=r?.roots?.length?r.roots.map(x=>x.title).join('、'):'';
    const scaleWarn=!change&&g.scale_summary?.has_target&&!g.scale_summary.committable;
    return `<div class="bgt-rp-stream gc-review"><strong>${title}</strong>
     <p>${lang('确认后，已列出的本地任务按依赖自动排队。本人事项与委派单独确认。外发与付费不包含在本次授权中。','Confirmed local tasks queue when ready. Manual work and delegation require separate approval. This does not authorize sending or payment.')}</p>
     ${roots?`<p><small>${lang('启动即开始：','Starts at launch: ')}${h(roots)}</small></p>`:''}
     ${r?.structure_missing?.length?`<div class="gc-review-warn">${r.structure_missing.map(m=>{
       const src=m.needs?.[0]||'';
       return `<p>${h(m.title)} ${lang('怀疑缺少前置：','Missing input: ')}${h((m.need_titles||[]).join('、'))}
         ${src?button('addDep',lang('加上依赖','Add link'),src+'|'+m.task,'bgt-btn-text'):''}
         ${m.is_root?button('confirmRoot',lang('确认可立即开始','Start at launch'),m.task,'bgt-btn-text'):''}</p>`;
     }).join('')}</div>`:''}
     ${r?.verifier_findings?.length?`<div class="gc-review-warn">${r.verifier_findings.map(f=>`<p>${h(f.node_id||'')}: ${h(f.reason||f.defect_type||'')}</p>`).join('')}</div>`:''}
     ${r?.verifier_missing_dims?.length?`<div class="gc-review-warn"><p>${lang('复核未完整覆盖：','Partial review (missing checks): ')}${h(r.verifier_missing_dims.join(', '))}</p></div>`:''}
     ${scaleWarn?`<p><small>${lang('规模含假设或未知项，仅可小步推进，不可据此承诺周期。','Scale includes assumptions/unknowns. Pilot only; do not commit to a timeline.')}</small></p>`:''}
     ${!change&&g.deferred?.length?`<div>${g.deferred.map(q=>{
        const phase=g.phases.find(p=>p.id===q.phase_id);
        return `<p>${phase?h(phase.title)+lang(' 将暂停',' will wait'):lang('先确认整体方案','Resolve before launch')} · ${h(q.question)}</p>`;
     }).join('')}</div>`:''}
     ${removed.map(n=>'<del>'+h(n.title)+'</del>').join('')}
     ${ms.map((n,i)=>`<div><strong>${i+1}. ${h(n.title)}${n.cadence?.mode==='batch'?` <small>${lang('按批','Batch')}</small>`:n.cadence?.mode==='window'?` <small>${lang('每日','Daily')}</small>`:''}</strong>
       <small>${h(n.owner_label)} · ${h((proposal.phases||[]).find(p=>p.id===n.phase_id)?.title||n.phase_id)}</small>
       ${_bgtProse(n.body)}<small>${h(n.criteria)}</small>
       <small class="gr-review">${lang('进度汇报 · ','Reporting · ')}${h(GoalReporting.describe(n.progress_plan))}</small>
       ${n.deps?.length?'<p>'+lang('需要','Requires')+' · '+n.deps.map(k=>h(names.get(k))).join(' / ')+'</p>':''}</div>`).join('')}
     <strong>${lang('验收标准','Success criteria')}</strong>
     ${(g.criteria||[]).map(c=>'<div>'+h(c.text)+'</div>').join('')||h(g.metric)}
     <div class="gc-actions">${button('tab',lang('继续讨论','Discuss'),'feed')}
     ${change?button('discard_plan',lang('放弃','Discard')):''}
     ${button(change?'apply_plan':'finalize',change?lang('采用变更','Apply changes'):lang('确认并启动','Confirm and start'),String(g.revision),'bgt-btn-primary',botGoalsState.pmBusy||!ms.length?'disabled':'')}</div></div>`;
  }
  function canvasTopic(g,s){
    const topic=g.nodes?.find(n=>n.id===s.task)?.title||groups(g).get(s.focus)?.name;
    return topic?`<div class="gc-actions">${glyph(glyphs.pin)}${button('whole',topic+' ×','','bgt-quick-chip')}</div>`:'';
  }
  function panel(g, body, cls, approvals='') {
    const s=state(g), nodes=g.nodes||[], proposal=g.canvas_proposal?.milestones;
    const chat=GoalChat.isChat(s);
    const tab=botGoalsState.rpTab==='feed'?'guide':botGoalsState.rpTab;
    if(chat&&!_isBotRightPanelOpen())return '';
    // In conversation the requested inspector context renders cleanly in a single-context drawer.
    const ctxBody=chat&&['criteria','checks','reviewCtx'].includes(tab)?GoalChat.contextPanel(g,s,tab):'';
    const stageBody=(chat||(isPlan(g)&&tab==='taskFocus'))&&['taskFocus','phase'].includes(tab)?GoalChat.phasePanel(g,s):'';
    if(chat&&(['guide','tasks'].includes(tab)||(['taskFocus','phase'].includes(tab)&&!stageBody)))body=tasks(g,s,approvals);
    if(ctxBody)body=ctxBody;
    else if(stageBody)body=stageBody;
    const stats=renderA2uiSurface({type:'a2ui',component:'veeco.metric_grid',props:{items:[
      {label:lang('已交付任务','Delivered'),value:nodes.filter(n=>status(g,n)==='done').length+'/'+nodes.length},
      {label:lang('执行中','Running'),value:nodes.filter(n=>status(g,n)==='running').length},
      {label:lang('需介入','Action needed'),value:nodes.filter(n=>status(g,n)==='need').length},
    ]}});
    if(!chat&&tab==='guide')body=GoalJourney.advice(g,s,status,button,native,approvals);
    if(!chat&&tab==='tasks')body=tasks(g,s);
    if(!chat&&tab==='criteria' && g.canvas && !['review','blocked','done'].includes(g.status)){
      body=`<div class="bgt-rp-stream gc-review">${stats}<strong>${lang('验收标准','Success criteria')}</strong>
        ${(g.criteria||[]).map(c=>'<div>'+h(c.text)+'</div>').join('')||h(g.metric)}
        <p>${lang('所有任务交付后可核验。','Review after all tasks deliver.')}</p></div>`;
    }
    if(tab==='check'||tab==='changes')body=review(g,tab==='changes');
    if(tab==='finish')body=`<div class="bgt-rp-stream gc-review">${stats}
      <strong>${lang('核对实际交付后确认','Check deliveries before accepting')}</strong>
      ${nodes.map(n=>`<div><b>${h(n.title)}</b>${_bgtDeliveryPreview(g,n)||'<p>'+h(n.status_text)+'</p>'}${n.task_id?native('botopentaskdetail',lang('打开交付','Open delivery'),n.task_id,'data-kind="task"'):''}</div>`).join('')}
      ${(g.criteria||[]).map(c=>'<p>'+h(c.text)+'</p>').join('')}
      ${button('complete',lang('确认验收达成','Confirm completion'),String(g.revision),'bgt-btn-primary')}</div>`;
    const tabs=[['guide',lang('建议','Guide')],['tasks',lang('任务','Tasks')+' '+nodes.filter(n=>status(g,n)!=='done').length],['criteria',lang('验收','Review')]];
    if(proposal)tabs.push(['changes',lang('变更','Changes')]);
    return `<aside id="botTaskPanel" class="${cls} gc-rail" aria-label="${lang('专项任务与讨论','Goal tasks and discussion')}">
      ${chat?`<div class="gc-context-head"><strong>${(ctxBody?({criteria:lang('完成标准','Success criteria'),checks:lang('启动前确认','Before starting'),reviewCtx:lang('方案检查','Plan check')})[tab]:stageBody?lang('任务详情','Task detail'):({check:lang('启动前确认','Before starting'),changes:lang('方案改动','Plan changes'),finish:lang('确认完成','Finish goal')})[tab])||lang('任务清单','Tasks')}</strong>
        ${button('overview','×','','bot-icon-btn','aria-label="'+lang('关闭','Close')+'"')}</div>`:`<div class="bgt-rail-tabs">${tabs.map(([k,label])=>button('tab',label,k,'bgt-rail-tab'+(tab===k?' is-active':''))).join('')}
        <span class="gc-flex"></span>${native('botmobrailclose','×',g.id,'','bot-icon-btn mobile-only gc-dismiss')}</div>`}
      ${body}
</aside>`;
  }
  function scope(g,id,keepEdge=false){
    const s=state(g);
    s.openBundle='';s.lane='';s.focus=id;s.task='';s.filter='all';if(!keepEdge)s.from='';
    s.closed=new Set(['wait','done']);botGoalsState.rpTab='tasks';GoalChat.panel(true);render();
  }
  function selectTask(g,s,id){
    const n=g.nodes.find(n=>n.id===id);
    if(!n)return;
    if(s.lane&&!overview(g,s)?.branch.some(t=>t.id===id))s.lane='';
    s.openBundle='';s.focus=n.phase_id;s.task=id;s.filter='all';s.from='';
    botGoalsState.selectedNodeId=id;
    botGoalsState.rpTab='tasks';GoalChat.panel(true);
    render();
  }
  async function command(key,el){
    const g=_bgtGetGoal(botGoalsState.activeGoalId);
    if (!g) return true;
    if(el.dataset.act==='forget'){await GoalChat.forget(g,key);return true;}
    if(el.dataset.act==='more'){openGoalTools(g,el);return true;}
    if(['tree','journey'].includes(el.dataset.act)&&(state(g).edit||state(g).wire)){toast(lang('请先保存或取消编辑','Save or cancel your edits first'));return true;}
    if(['quote','unquote','phaseInfo','phaseTask','graph','drawerCtx','openChecks','fixIssue'].includes(el.dataset.act)){
      if(el.dataset.act==='unquote'&&!state(g).home){state(g).focus='';state(g).task='';}
      if(el.dataset.act==='phaseTask'&&!state(g).home){state(g).task=key;botGoalsState.selectedNodeId=key;}
      GoalChat.select(g,state(g),el.dataset.act,key,el);return true;
    }
    if(el.dataset.act==='cfilter'){
      state(g).cfilter=key||'all';render();return true;
    }
    if(el.dataset.act==='quickTrial'){
      await GoalJourney.quickSimulate(g,state(g));return true;
    }
    if(el.dataset.act==='dismissTrialBar'){
      state(g).trialBarDismissed=key||'1';render();return true;
    }
    if(el.dataset.act==='fixTrial'){
      const s=state(g), run=latestTrial(g);
      const issues=(run?.checks||[]).filter(c=>c.result==='revise').map(c=>`「${c.title||c.id}」：${c.sample?.check||lang('需修正','revise')}`);
      const prompt=issues.length?lang(`请帮我修复演练发现的问题：\n${issues.join('\n')}`,`Please fix the trial issues:\n${issues.join('\n')}`):lang('请帮我修复演练发现的问题','Please fix the trial issues');
      s.home=true;s.section='chat';
      if(_botIsNarrow())GoalChat.panel(false);
      render();
      const input=document.getElementById('agentInput');
      if(input){input.value=prompt;input.dispatchEvent(new Event('input',{bubbles:true}));input.focus({preventScroll:true});}
      return true;
    }
    if(['clarify','answer','decision','unfold','stepSkip','stepNext'].includes(el.dataset.act)){
      await GoalChat.decide(g,state(g),el.dataset.act,key,el);return true;
    }
    if(el.dataset.act==='treeClear'){
      botGoalsState.rpTab='feed';render();return true;
    }
    if(el.dataset.act==='recheck'){GoalChat.checkEdits(g,true);return true;}
    if(['addDep','dismissDep','confirmRoot','confirmCriterion','promoteDefault'].includes(el.dataset.act)){
      const act=el.dataset.act;
      const body={id:g.id,revision:g.revision};
      if(act==='confirmCriterion'){body.action='confirm_criterion';body.criterion_id=key;}
      else if(act==='confirmRoot'){body.action='confirm_root';body.node_id=key;}
      else if(act==='promoteDefault'){body.action='promote_default';body.question=key;}
      else{
        const [src,tgt]=String(key||'').split('|');
        body.action='resolve_structure';
        body.operation=act==='addDep'?'add_dep':'dismiss_dep';
        body.source=src;body.target=tgt;
      }
      try{
        const res=await api('/api/goal/action',body);
        if(res?.goal)_bgtStoreGoal(res.goal);
        if(act==='addDep'&&res?.goal)GoalChat.checkEdits(res.goal);
        render();
      }catch(err){toast(err.message);await loadBotGoalDetail(g.id,{silent:true});}
      return true;
    }
    if(el.dataset.act==='overview'){
      if(!_isBotRightPanelOpen())botGoalsState.rpTab='guide';
      GoalChat.panel(!_isBotRightPanelOpen());render();return true;
    }
    if(el.dataset.act==='journey')return GoalJourney.command(g,state(g),key,el,groups(g));
    if (el.dataset.act === 'view' || el.dataset.act === 'tree') {
      const view = state(g);
      view.home=false;view.openBundle='';GoalChat.panel(false);
      view.view = el.dataset.act === 'view';
      if(view.view){
        const node=botGoalsState.rpTab==='node'&&g.nodes.find(n=>n.id===botGoalsState.selectedNodeId);
        if(node){view.mode='full';selectTask(g,view,node.id);return true;}
        if(!['feed','criteria'].includes(botGoalsState.rpTab))botGoalsState.rpTab='tasks';
      }else{
        botGoalsState.groupBy='phase';
        if(view.task&&botGoalsState.rpTab==='tasks'){
          botGoalsState.selectedNodeId=view.task;botGoalsState.rpTab='node';
        }else if(botGoalsState.rpTab!=='criteria')botGoalsState.rpTab='feed';
      }
      render();
      return true;
    }
    if(!g.canvas&&!viewing(g))return true;
    const s=state(g), act=el.dataset.act;
    if(act==='mode'||act==='lane'){
      if(s.wire||s.edit)return true;
      if(act==='mode')s.mode=key;
      s.lane=act==='lane'?key:'';
      if(s.lane){botGoalsState.rpTab='tasks';s.closed.clear();GoalChat.panel(true);}
      s.openBundle='';s.auto=true;s.fitAll=false;
      s.focus='';s.task='';s.filter='all';
      render();return true;
    }
    if(act==='bundle'){
      s.openBundle=s.openBundle===key?'':key;
      render();return true;
    }
    if(act==='delegation'){
      s.view=false;botGoalsState.groupBy='phase';botGoalsState.selectedNodeId=key;botGoalsState.rpTab='node';
      render();return true;
    }
    if(act==='collapse'){
      if(s.wire||s.edit){toast(lang('请先结束编辑','Finish editing first'));return true;}
      const id=g.id+':'+key;
      botGoalsState.collapsedBranches[id]=!botGoalsState.collapsedBranches[id];
      render();return true;
    }
    if(act==='task'){
      if(s.openBundle){
        const summary=overview(g,s);
        const name=summary?.laneNames.get(key);
        if(summary?.choices.includes(name))s.lane=name;
      }
      selectTask(g,s,key);return true;
    }
    if(['split','unlink','link','place','cancelWire'].includes(act)){
      await wireAction(g,s,act,key);return true;
    }
    if(s.wire && ['check','finalize','edit','layout','newGroup'].includes(act)){
      toast(lang('请先保存或取消当前交接','Save or cancel this link first'));return true;
    }
    if(act==='newGroup'){
      const view=document.querySelector('.gc-view');
      openWire(g,'','',{x:(view.clientWidth/2-s.x)/s.zoom,y:(view.clientHeight/2-s.y)/s.zoom});
      return true;
    }
    if(['edit','advanced','saveEdit','cancelEdit'].includes(act)){await inlineAction(g,s,act,key);return true;}
    if(s.edit&&['check','finalize','tree'].includes(act)){toast(lang('请先保存或取消画布中的编辑','Save or cancel your canvas edits first'));return true;}
    if(act==='tab'){
      if(key==='feed'){s.home=true;s.section='chat';botGoalsState.rpTab='guide';GoalChat.panel(false);render();return true;}
      if(key==='tasks'&&el.closest('.gc-bar')){s.lane='';s.openBundle='';s.focus='';s.task='';s.from='';s.filter='all';}
      botGoalsState.rpTab=key;
    }else if(act==='scope'){scope(g,key);return true;}
    else if(act==='clear'||act==='whole'){s.quote=null;s.lane='';s.openBundle='';s.focus='';s.task='';s.filter='all';s.from='';}
    else if(act==='filter'){s.filter=key;s.closed.delete(key);s.task='';}
    else if(act==='fold'){s.closed.has(key)?s.closed.delete(key):s.closed.add(key);s.task='';}
    else if(act==='row'||act==='discuss'){
      s.openBundle='';
      const laneTask=s.mode!=='full'&&s.lane&&overview(g,s)?.branch.some(n=>n.id===key);
      if(!laneTask && overview(g,s)){s.mode='full';s.lane='';}
      s.task=act==='row'&&s.task===key?'':key;botGoalsState.selectedNodeId=s.task;
      if(act==='discuss'){
        botGoalsState.rpTab='feed';
        const target=GoalChat.find(g.chat_map,'task',key);
        s.quote=target?{id:key,kind:'task',version:g.chat_map.version,title:target.title}:null;
        s.home=true;s.section='chat';GoalChat.panel(false);
      }
      const n=g.nodes.find(x=>x.id===key);
      const view=document.querySelector('.gc-view');
      if(n)delete botGoalsState.collapsedBranches[g.id+':'+n.phase_id];
      if(laneTask){render();return true;}
      const p=graphLayout(g,groups(g)).locate(key);
      if(view&&p){
        const x=p.x*s.zoom+s.x,y=p.y*s.zoom+s.y;
        if(s.zoom<.7||x<0||y<0||x+p.width*s.zoom>view.clientWidth||y+p.height*s.zoom>view.clientHeight){
          s.auto=false;s.zoom=Math.max(.9,s.zoom);s.x=view.clientWidth/2-(p.x+p.width/2)*s.zoom;s.y=view.clientHeight/2-(p.y+p.height/2)*s.zoom;
        }
      }
    }else if(act==='minus'||act==='plus'){
      document.querySelector('.gc-view')?.gcZoom?.(act==='minus'?.84:1.18);return true;
    }else if(act==='fit'||act==='layout'){
      s.fitAll=act==='fit';
      if(act==='layout'){s.pos={};try{localStorage.removeItem('goal.chains.v1.'+g.id);}catch{}}
      s.auto=true;render();return true;
    }else if(act==='check'||act==='finish'){
      botGoalsState.rpTab=act;
    }else if(act==='reviewHeld'){
      if(!g.deferred?.some(q=>q.phase_id===key))return true;
      s.reviewHeld={phase:key,revision:g.revision};
      s.focus=key;s.filter='all';s.lane='';s.task='';botGoalsState.rpTab='tasks';
      GoalChat.panel(true);render();return true;
    }else if(['hold_phase','resume_phase','apply_plan','discard_plan','pause','resume','finalize','complete'].includes(act)){
      if(s.saving)return true;
      if(['finalize','apply_plan','complete'].includes(act)&&Number(key)!==g.revision){toast(lang('方案已更新，请重新核对','Review the updated plan'));return true;}
      s.saving=true;
      try{
        const reviewed=act==='resume_phase'&&s.reviewHeld?.phase===key&&s.reviewHeld.revision===g.revision?
          g.deferred?.filter(q=>q.phase_id===key).map(q=>q.question):undefined;
        const res=await api('/api/goal/action',{id:g.id,revision:g.revision,action:act,phase_id:key,reviewed_questions:reviewed});
        s.reviewHeld=null;
        if(res.goal)_bgtStoreGoal(res.goal);
        if(botGoalsState.activeGoalId===g.id){
          botGoalsState.rpTab=act==='complete'?'criteria':s.home?'guide':'tasks';if(s.home)s.section='overview';s.filter='all';s.task='';s.focus=act.endsWith('_phase')?key:'';s.from='';
        }
        await refresh(true);
      }catch(err){toast(err.message);await loadBotGoalDetail(g.id,{silent:true});}
      finally{s.saving=false;}
    }
    if(['tab','check','finish'].includes(act))GoalChat.panel(true);
    render();
    if(act==='discuss')document.getElementById('agentInput')?.focus();
    return true;
  }
  if(typeof document!=='undefined')document.addEventListener('keydown',e=>{
    if(e.key==='Escape')document.querySelector('.gc-view')?.gcCancel?.();
  });
  return {center,panel,sync,state,command,lang,viewing,create};
})();
