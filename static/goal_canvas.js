'use strict';

// A canvas is a view of the persisted goal. Positions are private to this device.
const VeecoCanvas = (() => {
  const h = _bgtEsc;
  const lang = (zh, en) => globalThis.ApliotI18n?.getLocale() === 'en' ? en : zh;
  const views = new Map();
  const state = g => {
    if (!views.has(g.id)) {
      let pos = {};
      try { pos = JSON.parse(localStorage.getItem('goal.layout.' + g.id) || '{}') || {}; } catch {}
      views.set(g.id, { pos, zoom: 1, x: 0, y: 0, auto: true, focus: '', task: '', filter: 'all', text: '', closed: new Set(['done']) });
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
    const st = n.execution?.status || n.status;
    if (st === 'done') return 'done';
    if (g.status === 'paused' || held(g,n.phase_id) || st === 'paused') return 'paused';
    if (st === 'blocked') return 'need';
    if (st === 'queued') return 'queued';
    if (['running','remote','publishing'].includes(st)) return 'running';
    if (!isPlan(g) && !n.task_id && n.owner_type !== 'agent' && deps(g,n).every(m => m.status === 'done')) return 'need';
    return 'wait';
  }
  function groups(g) {
    const map = new Map();
    for (const n of g.nodes || []) {
      const id = n.phase_id || n.id;
      if (!map.has(id)) map.set(id, {id, name: g.phases?.find(p => p.id === id)?.title || n.title, tasks: [], upstream: new Set()});
      map.get(id).tasks.push(n);
    }
    for (const group of map.values()) for (const n of group.tasks) {
      for (const parent of deps(g,n)) if (map.has(parent.phase_id) && parent.phase_id !== group.id) group.upstream.add(parent.phase_id);
    }
    return map;
  }
  function activity(g, list) {
    const labels = statuses();
    const counts = Object.keys(labels).map(k => [k, list.filter(n => status(g,n) === k).length]).filter(([,v]) => v);
    return counts.map(([k,v]) => `<span class="gc-state is-${k}">${h(labels[k])} ${v}</span>`).join('');
  }
  const viewing = g => !g.weekly && state(g).view === true;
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
    const locked=botGoalsState.createLoading?'disabled':'';
    return `<div class="bgt-modal-backdrop gc-create" data-bgt-backdrop="create">
      <div class="gc-create-body" role="dialog" aria-modal="true" aria-labelledby="gc-create-title">
        <div class="gc-actions">${glyph(glyphs.person)} ${lang('个人专项　/　画布','Personal goal　/　Canvas')}
          <span class="gc-flex"></span>${native('botgoalclosecreate','×','','','bgt-icon-close')}</div>
        <h2 id="gc-create-title">${lang('这次想达成什么？','What do you want to achieve?')}</h2>
        <p>${lang('先定结果。Vixi 会起草事项、任务和交接关系，和你一起调整。','Start with the outcome. Vixi will draft the steps, tasks and handoffs with you.')}</p>
        <label for="bgtCreateIntentInput">${lang('专项目标与验收标准','Goal and success criteria')}</label>
        <textarea id="bgtCreateIntentInput" maxlength="2000" class="bgt-textarea" rows="4" placeholder="${lang('写下目标、判断标准和不允许做的事…','Describe the outcome, evidence and limits…')}">${h(d.intent||'')}</textarea>
        ${native('botgoalexample',lang('填入 Outreach 示例','Use Outreach example'),'','','bgt-btn-text')}
        <label>${lang('所属工作线','Project')}</label>${picker}
        <div class="gc-plan-note"><b>${lang('先讨论，再确认启动','Discuss, then confirm')}</b>
        <p>${lang('已列入方案的独立分支可以并行，按具体任务交接。本轮完成后由你验收，可继续追加批次。','Independent branches queue together. Review deliveries or propose another batch.')}</p></div>
        ${native('botgoalnewcanvas',locked?lang('正在立项…','Creating…'):lang('创建草稿，讨论方案','Create draft and discuss'),'',locked,'bgt-btn-primary gc-submit')}
        <p>${lang('会使用当前配置的模型生成草稿。确认启动前不会派工。','Uses the configured model to plan. No work starts before confirmation.')}</p>
      </div></div>`;
  }
  function localEditor(g,s,all){
    const group=all.get(s.editGroup);
    if(!group||!isPlan(g))return '';
    const d=s.edit;
    const close=button('cancelEdit',lang('取消','Cancel'),'','bgt-btn-text');
    const rows=group.tasks.map(n=>button('pickEdit',n.title,n.id,'gc-choose')).join('');
    const fields=d?`<label for="gcEditTitle">${lang('任务名称','Task name')}</label>
      <input id="gcEditTitle" class="bgt-input" maxlength="120" value="${h(d.title)}">
      <label for="gcEditBody">${lang('任务说明与交付要求','Instructions and deliverables')}</label>
      <textarea id="gcEditBody" class="bgt-textarea" rows="4" maxlength="2000">${h(d.body)}</textarea>
      <div class="gc-actions">${button('advanced',lang('执行方与依赖','Owner and links'),d.id,'bgt-btn-text')}
      <span class="gc-flex"></span>${close}${button('saveEdit',lang('保存','Save'),d.id,'bgt-btn-primary',s.saving?'disabled':'')}</div>`:
      `<small>${lang('选择要编辑的任务','Choose a task to edit')}</small>${rows}${close}`;
    return `<div class="gc-editor" data-bot-key="gc-edit:${h(s.editGroup)}" role="group" aria-label="${lang('就地编辑任务','Edit task on canvas')}">
      <strong>${h(group.name)}</strong>${fields}</div>`;
  }
  async function inlineAction(g,s,act,key){
    const all=groups(g);
    if(!isPlan(g)||s.saving)return;
    if(act==='edit'||act==='pickEdit'){
      if(s.edit){document.getElementById('gcEditTitle')?.focus();return;}
      if(act==='edit')s.editGroup=key;
      const group=all.get(s.editGroup);
      if(!group)return;
      const item=act==='pickEdit'?group.tasks.find(t=>t.id===key):(group.tasks.length===1?group.tasks[0]:null);
      if(item)s.edit={id:item.id,title:item.title,body:item.body||'',revision:g.revision};
      render();
      requestAnimationFrame(()=>document.getElementById('gcEditTitle')?.focus());
      return;
    }
    if(act==='cancelEdit'){s.edit=null;s.editGroup='';render();return;}
    const d=s.edit;
    if(!d||key!==d.id)return;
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
      _bgtStoreGoal(updated.goal);s.editGroup='';s.edit=null;
      toast(lang('已保存到方案草稿','Draft updated'));
    }catch(err){toast(err.message);}
    finally{s.saving=false;render();}
  }

  function openWire(g,from,to,point,inspect=false){
    const s=state(g);
    if(!isPlan(g)||s.saving||s.edit||s.wire)return;
    if(from&&from===to){toast(lang('请选择另一张事项卡片','Choose another group'));return;}
    const map=groups(g),src=map.get(from),dst=map.get(to);
    const pairs=[];
    if(inspect)for(const n of dst.tasks)for(const d of deps(g,n)){
      if(d.phase_id===from)pairs.push([d.id,n.id]);
    }
    const pair=pairs.length===1?pairs[0]:null;
    s.wire={from,to,point,inspect,pairs,revision:g.revision,
      source:pair?.[0]||(!inspect&&src?.tasks.length===1?src.tasks[0].id:''),
      target:pair?.[1]||(!inspect&&dst?.tasks.length===1?dst.tasks[0].id:''),
      title:'',body:'',insert:false};
    render();
    requestAnimationFrame(()=>document.getElementById('gcNewName')?.focus());
  }

  function wireEditor(g,s,all){
    const w=s.wire;
    if(!w)return '';
    const left=all.get(w.from),right=all.get(w.to);
    const find=id=>g.nodes.find(t=>t.id===id);
    const pick=(group,field,caption)=>{
      if(!group)return '';
      return `<strong>${caption} · ${h(group.name)}</strong>`+group.tasks.map(t=>
        button(field,t.title,t.id,'gc-choose'+(t.id===w[field]?' selected':''))).join('');
    };
    const adding=!w.to||w.insert;
    const ready=(!w.from||w.source)&&(!w.to||w.target);
    const duplicate=find(w.target)?.deps?.includes(w.source);
    const warn=duplicate&&find(w.target)?.deps?.length===1;
    return `<div class="gc-editor gc-wire-editor" data-bot-key="gc-wire:${h(g.id)}" role="dialog" aria-label="${lang('编辑交接','Edit handoff')}">
      <strong>${adding?(w.insert?lang('在线上插入事项','Insert step'):lang('新建事项','New group')):lang('交接关系','Handoff')}</strong>
      ${w.inspect?w.pairs.map(([a,b],i)=>button('pair',(find(a)?.title||a)+' → '+(find(b)?.title||b),i,'gc-choose'+(a===w.source&&b===w.target?' selected':''))).join(''):
        pick(left,'source',lang('前置','From'))+pick(right,'target',lang('下游','To'))}
      ${adding?`<label for="gcNewName">${lang('事项及首个任务名称','Group and first task')}</label>
        <input id="gcNewName" class="bgt-input" maxlength="80" value="${h(w.title)}">
        <label for="gcNewBody">${lang('交付要求','Deliverables')}</label>
        <textarea id="gcNewBody" rows="3" class="bgt-textarea" maxlength="2000">${h(w.body)}</textarea>`:''}
      <small>${!ready?lang('请选择具体任务。','Select the tasks.'):w.inspect&&!w.insert?
        (lang('只修改选中的交接。其余保留 ','Other links kept: ')+(w.pairs.length-1)+(warn?lang('。断开后下游将无前置。',' · Unlinking leaves no prerequisites.'):''))
        :lang('仅更新草稿，核对启动前不会派工。','Draft only. No work starts before confirmation.')}</small>
      <div class="gc-actions">${button('cancelWire',lang('取消','Cancel'),'','bgt-btn-text')}<span class="gc-flex"></span>
      ${!adding&&w.inspect?button('unlink',lang('断开','Unlink'),'','bgt-btn-text is-warn',ready?'':'disabled'):''}
      ${button(adding?'place':w.inspect?'split':'link',adding?lang('保存事项','Save step'):w.inspect?lang('插入事项','Insert step'):lang('确认连接','Connect'),'','bgt-btn-primary',ready&&!s.saving?'':'disabled')}</div>
    </div>`;
  }
  async function wireAction(g,s,act,key){
    const w=s.wire;
    if(s.saving||!w)return;
    if(act==='cancelWire')s.wire=null;
    else if(act==='source'||act==='target')w[act]=key;
    else if(act==='pair'){[w.source,w.target]=w.pairs[Number(key)];}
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
        s.wire=null;s.task='';s.focus='';s.from='';s.filter='all';
        if(res.new_group&&w.point&&!w.insert){
          const next={x:w.point.x-109,y:w.point.y-47};
          const prior=graphLayout(g,groups(g));
          while([...prior.values()].some(p=>Math.abs(p.x-next.x)<236 && Math.abs(p.y-next.y)<112))next.y+=130;
          s.pos={...s.pos,[res.new_group]:next};
          s.auto=next.y!==w.point.y-47;savePositions(g,s);
        }else if(w.insert){
          const places=graphLayout(res.goal,groups(res.goal));
          const p=places.get(res.new_group);
          const occupied=[...places].filter(([id])=>id!==res.new_group).map(([,pt])=>pt);
          if(p){
            let y=p.y;
            while(occupied.some(pt=>Math.abs(pt.x-p.x)<240&&Math.abs(pt.y-y)<110))y+=135;
            s.pos={...s.pos,[res.new_group]:{x:p.x,y}};savePositions(g,s);
          }
          s.auto=true;
        }
        toast(lang('已更新草稿','Draft updated'));
      }catch(err){toast(err.message);}
      finally{s.saving=false;}
    }
    render();
    if(act==='split')requestAnimationFrame(()=>document.getElementById('gcNewName')?.focus());
  }
  function savePositions(g,s){
    try{localStorage.setItem('goal.layout.'+g.id,JSON.stringify(s.pos));}catch{}
  }
  function bindWire(view,world,g,s,pos){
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
      if(e.target.closest('.gc-frame,.gc-hit,.gc-intent'))return;
      openWire(g,'','',local(e.clientX,e.clientY));
    };
    view.gcStart=e=>{
      const handle=e.target.closest('.gc-port');
      if(!handle)return false;
      if(s.wire||s.edit||view.gcLine)return true;
      const id=handle.parentNode.dataset.phase,pt=pos.get(id);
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
      const x=line.point.x+(line.port==='in'?0:218),y=line.point.y+47,m=(x+end.x)/2;
      line.path.setAttribute('d',`M ${x} ${y} C ${m} ${y} ${m} ${end.y} ${end.x} ${end.y}`);
      const dest=document.elementFromPoint(e.clientX,e.clientY)?.closest('.gc-frame');
      world.querySelectorAll('.gc-frame').forEach(el=>el.classList.toggle('drop-target',dest===el&&el.dataset.phase!==line.id));
      return true;
    };
    view.gcEnd=e=>{
      const line=view.gcLine;if(!line||line.pointer!==e.pointerId)return false;
      cancel();
      if(e.type==='pointercancel'||line.revision!==_bgtGetGoal(g.id)?.revision)return true;
      const to=document.elementFromPoint(e.clientX,e.clientY);
      if(!view.contains(to))return true;
      const dest=to?.closest('.gc-frame')?.dataset.phase;
      if(Math.hypot(e.clientX-line.startX,e.clientY-line.startY)<6){
        toast(lang('拖到另一张卡片建立依赖，拖到空白处新增下游','Drag to another card or to empty space'));return true;
      }
      if(line.port==='in'&&dest)openWire(g,dest,line.id);
      else if(line.port==='out')openWire(g,line.id,dest||'',local(e.clientX,e.clientY));
      return true;
    };
  }

  function center(g) {
    const s = state(g), all = groups(g), planning = isPlan(g);
    const back = native('botgoalback',lang('返回 Vixi','Back to Vixi'),g.id,'','bgt-head-back');
    const actions = `${!g.canvas ? button('tree',lang('阶段树','Tree')) : ''}${planning ? native('botgoaladdnodeopen',lang('添加任务','Add task'),g.id) : ''}
      ${planning ? button('check',lang('核对并启动','Review and start'),'','bgt-btn-primary',!all.size || botGoalsState.pmBusy ? 'disabled' : '') : ''}
      ${mutable(g) || g.status === 'paused' ? button(g.status === 'paused'?'resume':'pause',g.status === 'paused'?lang('恢复专项','Resume'):lang('暂停专项','Pause')) : ''}
      ${g.status === 'review' ? button('finish',lang('验收专项','Review goal'),'','bgt-btn-primary') : ''}`;
    if (typeof _applyBotDesktopTitlebar === 'function') _applyBotDesktopTitlebar({title:g.title,
      customCrumbHtml: back + `<span class="bgt-head-title">${h(g.title)}</span>`, actions: `<div class="bgt-head-actions">${actions}</div>`});
    const cards = [...all.values()].map(b => {
      const hint = b.tasks.find(n=>n.execution?.status==='running') || b.tasks.find(n=>n.status!=='done') || b.tasks[0];
      return `<div class="gc-frame" data-phase="${h(b.id)}"><button type="button" class="gc-card${s.focus===b.id ? ' picked':''}" data-cmd="botgoalcanvas" data-act="scope" data-key="${h(b.id)}">
        <span class="gc-name">${glyph(b.tasks.every(n=>n.owner_type==='me')?glyphs.person:b.upstream.size>1?glyphs.join:b.upstream.size?glyphs.tasks:glyphs.source)}<span>${h(b.name)}</span></span>
        <span class="gc-sub">${h(hint.title)}</span>
        <span class="gc-states">${planning ? h(lang('草稿 · '+b.tasks.length+' 项任务','Draft · '+b.tasks.length+' tasks')) : activity(g,b.tasks)}</span></button>
        ${planning?button('edit',lang('编辑','Edit'),b.id,'gc-pencil'):''}
        ${planning?`<button class="gc-port in" data-port="in" aria-label="${lang('前置连接点','Input port')}"></button><button class="gc-port out" data-port="out" title="${lang('拖到下一事项或空白处','Drag to the next step or empty space')}" aria-label="${lang('下游连接点','Output port')}"></button>`:''}</div>`;
    }).join('');
    const empty = `<div class="gc-intent"><strong>${h(g.title)}</strong><p>${h(g.brief || '')}</p>
      <p>${h(botGoalsState.draftingGoalId===g.id ? lang('Vixi 正在拟定事项、任务与交接关系…','Vixi is drafting the plan…') : lang('先和 Vixi 讨论，或手动添加任务。确认方案前不会派工。','Discuss the plan or add a task. Work starts only after confirmation.'))}</p>
      ${native('botgoaldraftplan',lang('生成方案','Draft plan'),g.id,botGoalsState.pmBusy?'disabled':'','bgt-btn-primary')}</div>`;
    return `<div class="bot-v4-main bgt-center-shell gc-shell" data-bot-key="gc:${h(g.id)}">
      <div class="gc-mobile">${back}${actions}${native('botmobrail',lang('讨论与任务','Open panel'),g.id)}</div>
      <div class="gc-bar"><span class="bgt-badge">${h(planning?lang('草稿','Draft'):g.status==='done'?lang('已验收','Accepted'):g.status==='review'?lang('待验收','Review'):g.status==='paused'?lang('已暂停','Paused'):lang('专项画布','Goal canvas'))}</span>
      <span>${lang('事项','Groups')} ${all.size}</span>${planning?'<span>'+lang('任务','Tasks')+' '+g.nodes.length+'</span>':activity(g,g.nodes)}
      <span class="gc-flex"></span>${!g.canvas?'<small>'+lang('沿用原调度','Original scheduling')+'</small>':''}${button('tab',lang('所有任务','All tasks'),'tasks')}${button('layout',lang('自动排列','Arrange'))}</div>
      <div class="gc-tools">${planning?button('newGroup',lang('＋ 事项','＋ Group')):''}${button('fit',lang('全图','Fit'))}${button('minus','−')}<small class="gc-zoom"></small>${button('plus','+')}</div>
      <div class="gc-view" data-id="${h(g.id)}">${all.size ? `<div class="gc-world"><svg class="gc-edges" aria-hidden="true"></svg>${cards}</div>` : empty}</div>
      ${localEditor(g,s,all)}${wireEditor(g,s,all)}
      <div class="gc-foot"><span>${planning ? lang('拖动事项调整布局 · 点击连线查看交接','Drag to arrange · Select a link to review handoffs') : h(g.pm_feed?.at(-1)?.time_label || '')+' · '+lang('最近更新','Last update')}</span>${button('tab',lang('看动态','Activity'),'feed')}</div></div>`;
  }
  function graphLayout(g, map) {
    const s=state(g), cols = new Map(), buckets = new Map();
    // Task dependencies can alternate between the same two groups. A group cycle
    // does not imply a task cycle. Keep those groups in stable plan order.
    const level=(id,path=new Set())=>{
      if(cols.has(id))return cols.get(id);
      if(path.has(id))return -1;
      const seen=new Set(path).add(id);
      const x=Math.max(0,...[...map.get(id).upstream].map(p=>level(p,seen)+1));
      cols.set(id,x);return x;
    };
    for(const id of map.keys()){
      const col=level(id);
      if(!buckets.has(col))buckets.set(col,[]);
      buckets.get(col).push(id);
    }
    const pos=new Map();
    for(const [col,ids] of buckets)ids.forEach((id,i)=>{
      const saved=Object.hasOwn(s.pos,id)?s.pos[id]:null;
      pos.set(id,saved&&Number.isFinite(saved.x)&&Number.isFinite(saved.y)?saved:{x:col*290,y:(i-(ids.length-1)/2)*140});
    });
    return pos;
  }
  function sync() {
    const view=document.querySelector('.gc-view'), g=view&&_bgtGetGoal(view.dataset.id);
    if(!g)return;
    const s=state(g), map=groups(g), world=view.querySelector('.gc-world');
    const shell=view.closest('.bot-v4-shell');
    if(shell)shell.classList.toggle('gc-planning',isPlan(g));
    const editor=document.getElementById('bgtRpGoalInput');
    if(editor&&editor!==document.activeElement&&editor.value!==s.text)editor.value=s.text;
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
    if( editor && !isPlan(g) && ['active','blocked'].includes(g.status) && !s.polling) {
      s.polling=setInterval(async()=>{
        if(!document.querySelector('.gc-view')||botGoalsState.activeGoalId!==g.id){
          clearInterval(s.polling);s.polling=null;return;
        }
        if(document.hidden||s.loading||botGoalsState.pmBusy||s.saving)return;
        const current=_bgtGetGoal(g.id);
        if(!mutable(current))return;
        s.loading=true;
        try{
          const fresh=await loadBotGoalDetail(g.id,{silent:true});
          if(fresh&&botGoalsState.activeGoalId===g.id&&botState.rightMode==='goal'&&
            (fresh.revision!==current.revision||JSON.stringify(fresh.nodes)!==JSON.stringify(current.nodes)))render();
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
    const pos=graphLayout(g,map);
    const transform=()=>{
      world.style.transform=`translate(${s.x}px,${s.y}px) scale(${s.zoom})`;
      const zoomLabel=view.parentElement.querySelector('.gc-zoom');
      if(zoomLabel)zoomLabel.textContent=Math.round(s.zoom*100)+'%';
      if(editBox){
        const p=pos.get(s.editGroup||s.wire?.to||s.wire?.from)||{x:0,y:0};
        if(p){
          const left=p.x*s.zoom+s.x,top=p.y*s.zoom+s.y;
          const width=editBox.offsetWidth;
          const x=left+218*s.zoom+width+24<=view.clientWidth?left+218*s.zoom+10:left-width-10;
          editBox.style.left=Math.max(8,Math.min(view.clientWidth-width-8,x))+'px';
          editBox.style.top=Math.max(8,Math.min(view.parentElement.clientHeight-editBox.offsetHeight-8,view.offsetTop+top))+'px';
        }
      }
      view.style.backgroundPosition=`${s.x}px ${s.y}px`;
    };
    const draw=()=>{
      if(!view.isConnected||!pos.size)return;
      const pts=[...pos.values()];
      if(s.auto&&view.clientWidth&&view.clientHeight){
        const x=Math.min(...pts.map(p=>p.x)),y=Math.min(...pts.map(p=>p.y));
        const w=Math.max(...pts.map(p=>p.x))-x+218,ht=Math.max(...pts.map(p=>p.y))-y+94;
        s.zoom=Math.max(view.clientWidth<600?.42:.48,Math.min(1,(view.clientWidth-42)/w,(view.clientHeight-46)/ht));
        s.x=(view.clientWidth-w*s.zoom)/2-x*s.zoom;s.y=(view.clientHeight-ht*s.zoom)/2-y*s.zoom;
      }
      for(const el of world.querySelectorAll('.gc-frame')){
        const p=pos.get(el.dataset.phase);if(p)el.style.transform=`translate(${p.x}px,${p.y}px)`;
      }
      world.querySelectorAll('.gc-link-label,.gc-cluster').forEach(e=>e.remove());
      const layers=new Map();
      for(const [id,p] of pos){
        if(!layers.has(p.x))layers.set(p.x,[]);
        layers.get(p.x).push([id,p]);
      }
      for(const layer of layers.values()){
        if(layer.length<2||layer.some(([id])=>Object.hasOwn(s.pos,id)))continue;
        const box=document.createElement('div'),ys=layer.map(([,p])=>p.y);
        box.className='gc-cluster';
        box.textContent=lang('并列事项','Parallel groups');
        Object.assign(box.style,{left:(layer[0][1].x-14)+'px',top:(Math.min(...ys)-32)+'px',height:(Math.max(...ys)-Math.min(...ys)+140)+'px'});
        world.prepend(box);
      }
      let svg='<defs><marker id="gcArrow" markerWidth="7" markerHeight="7" refX="6" refY="3.5" orient="auto"><path d="M1 1L6 3.5L1 6" fill="none" stroke="currentColor"/></marker></defs>';
      for(const b of map.values())for(const a of b.upstream){
        const p=pos.get(a),r=pos.get(b.id);
        const sign=r.x>=p.x?1:-1;
        const x=p.x+(sign>0?218:0), y=p.y+47, l=r.x+(sign>0?0:218), z=r.y+47;
        const delta=sign*Math.max(42,Math.abs(l-x)*.48);
        const d=`M ${x} ${y} C ${x+delta} ${y},${l-delta} ${z},${l} ${z}`;
        const selected=s.focus===b.id||s.focus===a;
        if(Math.abs(l-x)>62&&Math.abs(r.x-p.x)>=280){
          const label=document.createElement('button');
          label.className='gc-link-label gc-hit';
          label.type='button';
          label.dataset.from=a;
          label.dataset.to=b.id;
          const join=b.tasks.some(n=>(n.deps||[]).length>1 && deps(g,n).some(up=>up.phase_id===a));
          label.textContent=join?lang('等齐前置','Join'):lang('交付后','On done');
          label.title=lang('查看具体交接任务','Review handoff tasks');
          Object.assign(label.style,{left:(x+l)/2+'px',top:(y+z)/2+'px'});
          world.append(label);
        }
        svg+=`<path class="gc-edge${selected?' on':''}" d="${d}" marker-end="url(#gcArrow)"/><path class="gc-hit" data-from="${h(a)}" data-to="${h(b.id)}" d="${d}"/>`;
      }
      world.querySelector('.gc-edges').innerHTML=svg;
      transform();
    };
    const zoom=(factor,x=view.clientWidth/2,y=view.clientHeight/2)=>{
      const z=Math.max(.32,Math.min(2.4,s.zoom*factor));
      s.x=x-(x-s.x)*z/s.zoom;s.y=y-(y-s.y)*z/s.zoom;s.zoom=z;s.auto=false;transform();
    };
    if(isPlan(g))bindWire(view,world,g,s,pos);
    view.gcZoom=zoom;
    view.onwheel=e=>{e.preventDefault();const box=view.getBoundingClientRect();zoom(Math.exp(-e.deltaY*.0015),e.clientX-box.left,e.clientY-box.top);};
    view.onpointerdown=e=>{
      if(e.button!==0||e.target.closest('.gc-hit,.gc-pencil'))return;
      if(isPlan(g)&&view.gcStart(e))return;
      const card=e.target.closest('.gc-card'),id=card?.dataset.key,pt=pos.get(id);
      view.gcDrag={id,x:e.clientX,y:e.clientY,ox:pt?.x??s.x,oy:pt?.y??s.y};
      if(!card)view.setPointerCapture(e.pointerId);
    };
    view.onpointermove=e=>{
      if(isPlan(g)&&view.gcMove(e))return;
      const d=view.gcDrag;if(!d||!e.buttons)return;
      const dx=e.clientX-d.x,dy=e.clientY-d.y;
      if(!d.moved&&Math.hypot(dx,dy)<5)return;
      d.moved=true;s.auto=false;view.setPointerCapture(e.pointerId);
      if(d.id){const p={x:d.ox+dx/s.zoom,y:d.oy+dy/s.zoom};pos.set(d.id,p);s.pos={...s.pos,[d.id]:p};draw();}
      else{s.x=d.ox+dx;s.y=d.oy+dy;transform();}
    };
    view.onpointerup=view.onpointercancel=e=>{
      if(isPlan(g)&&view.gcEnd(e))return;
      if(view.gcDrag?.moved){try{localStorage.setItem('goal.layout.'+g.id,JSON.stringify(s.pos));}catch{}}
      view.gcDrag=null;
    };
    view.onclick=e=>{
      const hit=e.target.closest('.gc-hit');
      if(hit&&isPlan(g)){openWire(g,hit.dataset.from,hit.dataset.to,null,true);return;}
      if(hit){s.from=hit.dataset.from;scope(g,hit.dataset.to,true);}
    };
    if(!view.gcObserved){
      view.gcObserved=new ResizeObserver(()=>{if(view.isConnected)view.redraw?.();else view.gcObserved.disconnect();});
      view.gcObserved.observe(view);
    }
    view.redraw=draw;draw();
  }
  function row(g,n,s) {
    const st = status(g,n), t = n.execution || {};
    const bar = st==='running' && t.total>1 ? `<progress class="gc-progress" max="${Number(t.total)}" value="${Math.max(0,Number(t.stage))}"></progress>` : '';
    const parent = groups(g).get(n.phase_id)?.name || '';
    const phase = t.phase ? `${goalUiText(t.phase)} · ${Math.min(t.total,t.stage+1)}/${t.total}` : '';
    const labels = statuses(), selected = s.task===n.id;
    const upstream = deps(g,n);
    const hold = held(g,n.phase_id), done = n.status==='done';
    const enabled = !n.task_id && !hold && mutable(g) && !done && upstream.every(m=>m.status==='done');
    const attrs = `data-node="${h(n.id)}" data-goal="${h(g.id)}"`;
    const meta = [parent,phase || t.reason || n.wait_text || (n.owner_type==='me'?lang('本人','Me'):n.owner_label)].filter(Boolean).join(' / ');
    const detail = selected ? `<div class="gc-detail">
        ${n.body && n.body!==n.title?'<p>'+h(n.body)+'</p>':''}
        ${n.excerpt?'<p>'+h(n.excerpt)+'</p>':''}
        ${t.reason?'<p>'+h(t.reason)+'</p>':''}
        ${upstream.length?'<p>'+lang('等待全部前置','All prerequisites')+' · '+upstream.map(p=>h(p.title)+(p.status==='done'?' ✓':'')).join(' / ')+'</p>':''}
        <div class="gc-actions">
        ${isPlan(g)? native('botgoaleditnodeopen',lang('编辑任务和依赖','Edit task and links'),g.id,attrs)+native('botgoaldeletenode',lang('移除','Remove'),g.id,attrs,'bgt-btn-text'):''}
        ${n.task_id?native('botopentaskdetail',lang('打开任务','Open task'),n.task_id,'data-kind="task"','bgt-btn-primary'):''}
        ${enabled&&n.owner_type==='me'?native('botgoalnodedone',lang('确认本人已完成','Confirm my work'),g.id,attrs,'bgt-btn-primary'):''}
        ${enabled&&n.owner_type==='external'?native('botgoalselectnode',lang('查看委派','View delegation'),n.id):''}
        ${button('discuss',lang('问 Vixi','Ask Vixi'),n.id)}
        </div></div>`:'';
    return `<div class="gc-item${selected?' picked':''}" data-bot-key="gc-task:${h(n.id)}">
      <button type="button" data-cmd="botgoalcanvas" data-act="row" data-key="${h(n.id)}" class="gc-row" aria-expanded="${selected}">
        <span class="gc-state is-${st}" aria-label="${h(labels[st])}"></span>
        <span class="gc-elide"><strong>${h(n.title)}</strong><small>${h(meta)}</small></span>
        <span class="gc-end">${h(t.agent && t.agent!=='auto' ? t.agent : labels[st])}
        <small>${bar}${t.updated?new Date(t.updated*1000).toLocaleTimeString([],{hour:'2-digit',minute:'2-digit'}):''}</small></span>
      </button>${detail}</div>`;
  }
  function tasks(g,s) {
    const focus = groups(g).get(s.focus), all=g.nodes||[];
    const items=(focus?.tasks || all).filter(n=>!s.from || deps(g,n).some(p=>p.phase_id===s.from));
    const options=Object.entries(statuses());
    const order=isPlan(g)?[['plan',lang('拟定任务','Proposed tasks')]]:options;
    const blocks=order.map(([key,label])=>{
      if(s.filter!=='all'&&s.filter!==key)return '';
      const list=items.filter(n=>key==='plan'||status(g,n)===key);
      if(!list.length)return '';
      const closed=s.closed.has(key)&&!list.some(n=>n.id===s.task);
      return `<section class="gc-section">
       ${button('fold',(closed?'＋ ':'− ')+label+'  '+list.length,key,'bgt-btn-text')}
       ${closed?'':list.map(n=>row(g,n,s)).join('')}</section>`;
    }).join('');
    return `<div class="gc-list" data-bot-key="gc-list:${h(g.id)}">
      ${focus?`<div class="gc-scope">${button('clear',lang('全部','All'),'','bgt-btn-text')}
        <strong>${s.from?h(groups(g).get(s.from)?.name)+' › ':''}${h(focus.name)}</strong>
        ${g.canvas&&mutable(g)?button(held(g,s.focus)?'resume_phase':'hold_phase',held(g,s.focus)?lang('恢复事项','Resume'):lang('暂停事项','Pause'),s.focus):''}</div>`:''}
      ${!isPlan(g)?`<div class="gc-filters">${[['all',lang('全部','All')],...options].filter(([k])=>k==='all'||s.filter===k||items.some(n=>status(g,n)===k)).map(([k,label])=>button('filter',label,k,'gc-filter'+(s.filter===k?' on':''))).join('')}</div>`:''}
      ${blocks||'<p class="gc-sub">'+lang('没有匹配的任务','No matching tasks')+'</p>'}
      ${isPlan(g)?native('botgoaladdnodeopen',lang('＋ 添加任务','＋ Add task'),g.id):''}
    </div>`;
  }
  function review(g, change) {
    const proposal=change?g.canvas_proposal:g;
    const ms=proposal?.milestones||[];
    const names=new Map(ms.map(n=>[n.id,n.title]));
    const title=change?lang('待采用的完整方案','Proposed plan'):lang('启动前核对','Review before starting');
    const removed=(g.milestones||[]).filter(n=>!names.has(n.id));
    return `<div class="bgt-rp-stream gc-review"><strong>${title}</strong>
     <p>${lang('确认后，已列出的本地任务按依赖自动排队。本人事项与委派单独确认。外发与付费不包含在本次授权中。','Confirmed local tasks queue when ready. Manual work and delegation require separate approval. This does not authorize sending or payment.')}</p>
     ${removed.map(n=>'<del>'+h(n.title)+'</del>').join('')}
     ${ms.map((n,i)=>`<div><strong>${i+1}. ${h(n.title)}</strong>
       <small>${h(n.owner_label)} · ${h((proposal.phases||[]).find(p=>p.id===n.phase_id)?.title||n.phase_id)}</small>
       <p>${h(n.body)}</p><small>${h(n.criteria)}</small>
       ${n.deps?.length?'<p>'+lang('需要','Requires')+' · '+n.deps.map(k=>h(names.get(k))).join(' / ')+'</p>':''}</div>`).join('')}
     <strong>${lang('验收标准','Success criteria')}</strong>
     ${(g.criteria||[]).map(c=>'<div>'+h(c.text)+'</div>').join('')||h(g.metric)}
     <div class="gc-actions">${button('tab',lang('继续讨论','Discuss'),'feed')}
     ${change?button('discard_plan',lang('放弃','Discard')):''}
     ${button(change?'apply_plan':'finalize',change?lang('采用变更','Apply changes'):lang('确认并启动','Confirm and start'),String(g.revision),'bgt-btn-primary',botGoalsState.pmBusy||!ms.length?'disabled':'')}</div></div>`;
  }
  function panel(g, body, cls) {
    const s=state(g), tab=botGoalsState.rpTab, nodes=g.nodes||[], proposal=g.canvas_proposal?.milestones;
    const focus=groups(g).get(s.focus);
    const topic=nodes.find(n=>n.id===s.task)?.title||focus?.name;
    const busy=botGoalsState.pmBusy && botGoalsState.pmBusyGoalId===g.id;
    const stats=renderA2uiSurface({type:'a2ui',component:'veeco.metric_grid',props:{items:[
      {label:lang('已交付任务','Delivered'),value:nodes.filter(n=>status(g,n)==='done').length+'/'+nodes.length},
      {label:lang('执行中','Running'),value:nodes.filter(n=>status(g,n)==='running').length},
      {label:lang('需介入','Action needed'),value:nodes.filter(n=>status(g,n)==='need').length},
    ]}});
    if(tab==='tasks')body=tasks(g,s);
    if (tab==='feed' && isPlan(g) && nodes.length) body+=`<div class="gc-actions gc-plan-actions">${button('tab',lang('调整任务','Edit tasks'),'tasks')}${button('check',lang('核对方案','Review plan'),'','bgt-btn-primary')}</div>`;
    if(tab==='criteria' && g.canvas && !['review','blocked','done'].includes(g.status)){
      body=`<div class="bgt-rp-stream gc-review">${stats}<strong>${lang('验收标准','Success criteria')}</strong>
        ${(g.criteria||[]).map(c=>'<div>'+h(c.text)+'</div>').join('')||h(g.metric)}
        <p>${lang('所有任务交付后可核验。','Review after all tasks deliver.')}</p></div>`;
    }
    if(tab==='check'||tab==='changes')body=review(g,tab==='changes');
    if(tab==='finish')body=`<div class="bgt-rp-stream gc-review">${stats}
      <strong>${lang('核对实际交付后确认','Check deliveries before accepting')}</strong>
      ${nodes.map(n=>`<div><b>${h(n.title)}</b><p>${h(n.excerpt||n.status_text)}</p>${n.task_id?native('botopentaskdetail',lang('打开交付','Open delivery'),n.task_id,'data-kind="task"'):''}</div>`).join('')}
      ${(g.criteria||[]).map(c=>'<p>'+h(c.text)+'</p>').join('')}
      ${button('complete',lang('确认验收达成','Confirm completion'),String(g.revision),'bgt-btn-primary')}</div>`;
    const tabs=[['tasks',lang('任务','Tasks')+' '+nodes.filter(n=>status(g,n)!=='done').length],['feed','Vixi'],['criteria',lang('验收','Review')]];
    if(proposal)tabs.push(['changes',lang('变更','Changes')]);
    return `<aside id="botTaskPanel" class="${cls} gc-rail" aria-label="${lang('专项任务与讨论','Goal tasks and discussion')}">
      <div class="bgt-rail-tabs">${tabs.map(([k,label])=>button('tab',label,k,'bgt-rail-tab'+(tab===k?' is-active':''))).join('')}
        <span class="gc-flex"></span>${native('botmobrailclose','×',g.id,'','bot-icon-btn mobile-only gc-dismiss')}</div>
      ${body}
      <div class="bgt-rp-composer" data-bot-key="gc-chat:${h(g.id)}">
        <div class="bgt-rp-comp-box">
        <div class="gc-actions">${glyph(glyphs.pin)}
          ${isPlan(g)?native('botgoaldraftplan',nodes.length?lang('重拟方案','Redraft'):lang('生成方案','Draft plan'),g.id,botGoalsState.pmBusy?'disabled':'','bgt-quick-chip'):''}
          ${topic?button('whole',topic+' ×','','bgt-quick-chip'):'<small>'+lang('整个专项','Whole goal')+'</small>'}
          ${busy?'<small>'+lang('Vixi 正在处理…','Vixi is working…')+'</small>':''}
        </div>
          <textarea id="bgtRpGoalInput" rows="2" maxlength="1200" class="bgt-rp-comp-input" placeholder="${lang('与 Vixi 讨论目标、任务和交接…','Discuss goals, tasks and handoffs…')}" aria-label="Vixi">${h(s.text)}</textarea>
          <button type="button" class="bgt-send-circle" data-cmd="botgoalpmsend" aria-label="${lang('发送','Send')}" ${botGoalsState.pmBusy?'disabled':''}>${_BGT_SEND_UP_SVG}</button>
        </div>
      </div></aside>`;
  }
  function scope(g,id,keepEdge=false){
    const s=state(g);
    s.focus=id;s.task='';s.filter='all';if(!keepEdge)s.from='';
    s.closed.clear();botGoalsState.rpTab='tasks';botState.mobileRailOpen=true;render();
  }
  async function command(key,el){
    const g=_bgtGetGoal(botGoalsState.activeGoalId);
    if (!g) return true;
    if(el.dataset.act==='tree'&&(state(g).edit||state(g).wire)){toast(lang('请先保存或取消编辑','Save or cancel your edits first'));return true;}
    if (el.dataset.act === 'view' || el.dataset.act === 'tree') {
      const view = state(g);
      view.view = el.dataset.act === 'view';
      if (view.view) view.text = botGoalsState.pmDraft || '';
      else botGoalsState.pmDraft = view.text;
      botGoalsState.rpTab = view.view && !isPlan(g) ? 'tasks' : 'feed';
      render();
      return true;
    }
    if(!g.canvas&&!viewing(g))return true;
    const s=state(g), act=el.dataset.act;
    if(['source','target','pair','split','unlink','link','place','cancelWire'].includes(act)){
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
    if(['edit','pickEdit','advanced','saveEdit','cancelEdit'].includes(act)){await inlineAction(g,s,act,key);return true;}
    if(s.edit&&['check','finalize','tree'].includes(act)){toast(lang('请先保存或取消画布中的编辑','Save or cancel your canvas edits first'));return true;}
    if(act==='tab'){
      if(key==='tasks'&&el.closest('.gc-bar')){s.focus='';s.task='';s.from='';s.filter='all';}
      botGoalsState.rpTab=key;
    }else if(act==='scope'){scope(g,key);return true;}
    else if(act==='clear'||act==='whole'){s.focus='';s.task='';s.filter='all';s.from='';}
    else if(act==='filter'){s.filter=key;s.closed.delete(key);s.task='';}
    else if(act==='fold'){s.closed.has(key)?s.closed.delete(key):s.closed.add(key);s.task='';}
    else if(act==='row'||act==='discuss'){
      s.task=act==='row'&&s.task===key?'':key;
      if(act==='discuss')botGoalsState.rpTab='feed';
      const n=g.nodes.find(x=>x.id===key);
      const view=document.querySelector('.gc-view');
      const p=graphLayout(g,groups(g)).get(n?.phase_id);
      if(view&&p){
        const x=p.x*s.zoom+s.x,y=p.y*s.zoom+s.y;
        if(x<0||y<0||x+218*s.zoom>view.clientWidth||y+94*s.zoom>view.clientHeight){
          s.auto=false;s.x=view.clientWidth/2-(p.x+109)*s.zoom;s.y=view.clientHeight/2-(p.y+47)*s.zoom;
        }
      }
    }else if(act==='minus'||act==='plus'){
      document.querySelector('.gc-view')?.gcZoom?.(act==='minus'?.84:1.18);return true;
    }else if(act==='fit'||act==='layout'){
      if(act==='layout'){s.pos={};try{localStorage.removeItem('goal.layout.'+g.id);}catch{}}
      s.auto=true;document.querySelector('.gc-view')?.redraw?.();return true;
    }else if(act==='check'||act==='finish'){
      botGoalsState.rpTab=act;
    }else if(['hold_phase','resume_phase','apply_plan','discard_plan','pause','resume','finalize','complete'].includes(act)){
      if(s.saving)return true;
      if(['finalize','apply_plan','complete'].includes(act)&&Number(key)!==g.revision){toast(lang('方案已更新，请重新核对','Review the updated plan'));return true;}
      s.saving=true;
      try{
        const res=await api('/api/goal/action',{id:g.id,revision:g.revision,action:act,phase_id:key});
        if(res.goal)_bgtStoreGoal(res.goal);
        if(botGoalsState.activeGoalId===g.id){
          botGoalsState.rpTab=act==='complete'?'criteria':'tasks';s.filter='all';s.task='';s.focus=act.endsWith('_phase')?key:'';s.from='';
        }
        await refresh(true);
      }catch(err){toast(err.message);await loadBotGoalDetail(g.id,{silent:true});}
      finally{s.saving=false;}
    }
    if(['tab','check','finish'].includes(act))botState.mobileRailOpen=true;
    render();
    if(act==='discuss')document.getElementById('bgtRpGoalInput')?.focus();
    return true;
  }
  if(typeof document!=='undefined')document.addEventListener('keydown',e=>{
    if(e.key==='Escape')document.querySelector('.gc-view')?.gcCancel?.();
  });
  return {center,panel,sync,state,command,lang,viewing,create};
})();
