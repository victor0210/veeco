'use strict';

// One persisted graph. This surface never owns the queue, approvals or external delivery.
const GoalJourney=(()=>{
  const h=_bgtEsc, tr=(zh,en)=>globalThis.ApliotI18n?.getLocale()==='en'?en:zh;
  const action=(name,text,key='',cls='bgt-btn-subtle',disabled=false)=>
    `<button type="button" data-cmd="botgoalcanvas" data-act="journey" data-j="${name}" data-key="${h(key)}" class="${cls}" ${disabled?'disabled':''}>${text}</button>`;
  const primary=(a,t,k='',off=false)=>action(a,t,k,'bgt-btn-primary',off);
  const link=(a,t,k='')=>action(a,t,k,'bgt-btn-text');
  const mainTabs=()=>[['chat',tr('对话','Chat')],['overview',tr('业务流程','Workflow')],['detail',tr('环节方案','Approach')],['ledger',tr('业务数据','Results')],['events',tr('动态','Activity')]];
  const props=list=>'<dl>'+list.filter(x=>x[1]).map(([a,b])=>'<div><dt>'+h(a)+'</dt><dd>'+h(b)+'</dd></div>').join('')+'</dl>';
  const date=epoch=>new Date(epoch*1000).toLocaleString([], {month:'short',day:'numeric',hour:'2-digit',minute:'2-digit'});
  const info=(name,desc,end='')=>`<div class="gj-line"><div><b>${h(name)}</b><small>${h(desc||'')}</small></div>${end}</div>`;
  const note=(title,desc,warn=false)=>`<div class="gj-note${warn?' warn':''}"><strong>${h(title)}</strong><p>${h(desc)}</p></div>`;
  const latest=g=>g.journey?.runs?.[0];
  const item=(g,n)=>g.milestones?.find(x=>x.id===n.id)||n;
  const book=(g,n)=>item(g,n).playbook||{};
  const label=status=>({review:tr('需介入','Action needed'),simulated:tr('演练通过','Simulation passed'),partial:tr('部分实测','Partially verified'),unchecked:tr('仅结构检查','Structure only'),held:tr('等待上游','Held'),ok:tr('模拟通过','Simulated'),revise:tr('需修正','Revise'),unknown:tr('缺少实证','Unverified')})[status]||status;
  const scope=(g,r)=>r.phase?g.phases?.find(p=>p.id===r.phase)?.title||r.phase:tr('全流程','Full workflow');
  function counts(values){
    return '<div class="gj-stats">'+values.map(([k,v])=>'<div><small>'+h(k)+'</small><b>'+h(v??'—')+'</b></div>').join('')+'</div>';
  }
  const repeatPolicies=()=>[
    ['undecided',tr('暂不决定，重叠记录单列','Keep overlaps pending')],
    ['once',tr('同一主体仅计一次','Once per subject')],
    ['per_action',tr('同一主体可有多次独立动作','Allow distinct actions for one subject')]
  ];
  const pendingRows=m=>Object.values(m?.pending||{}).reduce((a,b)=>a+b,0);
  function policyMeasurement(run){
    const m=run.measure,r=m.rejected,p=m.pending,waiting=pendingRows(m);
    const policy=repeatPolicies().find(([key])=>key===m.repeat_policy)?.[1];
    const details=[
      [tr('本次口径','Trial policy'),policy],
      [tr('来源','Source'),run.filename+' · '+m.sha.slice(0,10)],
      [tr('主体数','Subjects'),tr('纳入的独立主体 ','Distinct included subjects ')+m.subjects],
      [tr('重叠待判','Pending overlaps'),(p.duplicate||p.prior)?tr('本批重复 ','Current duplicates ')+(p.duplicate||0)+tr(' · 历史重叠 ',' · Historical matches ')+(p.prior||0):''],
      [tr('需核实标识','Check identifiers'),(p.shared||p.conflict||p.unverified_action)?tr('共用入口 ','Shared paths ')+(p.shared||0)+tr(' · 字段冲突 ',' · Conflicts ')+(p.conflict||0)+tr(' · 动作不明 ',' · Unverified actions ')+(p.unverified_action||0):''],
      [tr('未纳入','Not included'),tr('缺失 ','Missing ')+(r.missing||0)+tr(' · 排除 ',' · Excluded ')+(r.excluded||0)+tr(' · 未达标 ',' · Unqualified ')+(r.unqualified||0)+tr(' · 已执行 ',' · Completed ')+(r.completed||0)+tr(' · 已计入或重试 ',' · Already counted or retried ')+((r.once||0)+(r.replay||0))],
      [tr('历史核对','History'),m.prior_batches?tr('已核对表格数 ','Sources checked ')+m.prior_batches:tr('无历史记录依据','No prior records verified')],
      [tr('表内标记','Source flags'),tr('已执行 ','Performed ')+(m.recorded_actions??'—')+tr(' · 结果 ',' · Outcomes ')+(m.recorded_outcomes??'—')+tr(' · 纳入行有授权标记 ',' · Included with approval flag ')+(m.approved??'—')],
      [tr('判定依据','Criteria'),run.source.eligible+' = '+run.source.eligible_yes+(m.minimum?tr(' · 最低占比 ',' · Minimum ')+m.minimum+'%':'')]
    ];
    return counts([[tr('样本行','Rows'),m.total],[tr('纳入模拟','Included'),m.usable],
      [tr('待判断','Pending'),waiting],[tr('纳入占比','Share of rows'),m.rate+'%']])+props(details)+
      '<small>'+tr('仅模拟本表的处理规则。标记不能证明结果或授权，未写入正式进度。','Local policy simulation only. Flags do not prove outcomes or grant permission. No progress recorded.')+'</small>'+
      (waiting&&run.current?'<div class="gj-actions">'+action('sample',tr('核对重叠规则','Review overlap policy'),run.source.artifact)+'</div>':'');
  }
  function measurement(run){
    const m=run?.measure;if(!m)return '';
    if(m.repeat_policy)return policyMeasurement(run);
    const r=m.rejected||{},map=run.source;
    return counts([[tr('样本行','Rows'),m.total],[tr('联系字段有值','Contact filled'),m.contacts],[tr('合格且唯一','Qualified unique'),m.usable],[tr('合格率','Qualified rate'),m.rate+'%']])+
      props([[tr('来源','Source'),run.filename+' · '+m.sha.slice(0,10)],
        [tr('排除明细','Excluded'),tr('缺失 ','Missing ')+(r.missing||0)+tr(' · 重复 ',' · Duplicates ')+(r.duplicate||0)+tr(' · 排除 ',' · Exclusions ')+(r.excluded||0)+tr(' · 未达标 ',' · Not qualified ')+(r.unqualified||0)],
        [tr('跨轮核对','History'),m.prior_batches?tr('已核对近 12 轮中的已发名单 ','Prior sent lists checked (last 12 runs) · ')+m.prior_batches+tr(' · 排除 ',' · Excluded ')+(r.prior||0):tr('无已发名单证据，未核对','No sent-list evidence')],
        [tr('判定依据','Criteria'),map.eligible+' = '+map.eligible_yes+' · '+map.identity+' / '+map.contact+(m.minimum?' · ≥ '+m.minimum+'%':'')],
        [tr('样本授权标记','Marked authorized'),m.approved==null?tr('未提供','Unknown'):String(m.approved)],
        [tr('样本结果标记','Marked successful'),m.outcomes==null?tr('未提供','Unknown'):String(m.outcomes)]])+
      '<small>'+tr('仅核对来源表的标记与重复项，未验证送达或授权。不会写入正式进度。','Checks source flags and duplicates only. No delivery, authorization or production credit.')+'</small>';
  }
  function trial(g,r){
    if(!r)return '';
    const summary=r.current?label(r.status):tr('历史版本 · 请重测','Outdated · retest');
    return `<section class="gj-trial"><div class="gj-head"><h3>${h(scope(g,r))} · ${tr('试跑','Trial')}</h3><b class="${!r.current||r.status==='review'?'gj-warn':''}">${summary}</b></div>
      <small>${h(date(r.created))} · ${tr('试跑与正式业务进度分开记录','Trial is separate from production')}</small>
      ${measurement(r)}
      ${r.advice?note(tr('Vixi 建议','Vixi suggests'),r.advice,r.status==='review'):''}
      ${r.requested_simulation&&!r.checks.some(x=>x.sample)?note(tr('未收到完整演练结果','No complete simulation'),tr('仅显示已执行的本地检查。请检查所选模型后重试。','Only local checks are shown. Check the selected model and retry.'),true):''}
      ${r.checks.map(x=>`<details><summary>${h(x.title)}　<span class="${x.result==='revise'?'gj-warn':''}">${label(x.result)}</span></summary>
        ${x.manual?'<p>'+tr('人工环节 · 未执行外部操作','Manual gate · no external action')+'</p>':''}
        ${x.upstream.length?'<small>'+tr('仅模拟上游输入','Synthetic upstream input')+'</small>':''}
        ${x.unsafe?'<p>'+tr('外部操作必须由本人确认','External action requires a manual gate')+'</p>':''}
        ${x.sample?props([[tr('模拟输入','Example'),x.sample.input],[tr('模拟输出','Output'),x.sample.output],[tr('检查','Check'),x.sample.check]]):'<p>'+tr('未执行此任务，不能认定为已交付。','No actual work or delivery.')+'</p>'}</details>`).join('')}
      </section>`;
  }
  function ledger(g,status){
    const r=g.repeat,runs=g.journey?.runs||[];
    const reports=(g.nodes||[]).filter(n=>n.progress_report||n.execution||n.status==='done');
    const measured=runs.find(v=>v.measure&&v.current);
    return `<section><h3>${tr('正式进度','Production progress')}</h3>
    ${counts([[tr('已交付','Delivered'),g.nodes.filter(n=>n.status==='done').length+' / '+g.nodes.length],
      [tr('任务实报','Reported'),g.nodes.filter(n=>n.progress_report).length],
      [tr('周期轮次','Runs'),r?.total],[r?.rule?.plan?.label||tr('累计','Cumulative'),r?.rule?.counter&&r.reported?r.amount+(r.rule.limit?' / '+r.rule.limit:''):'—']])}
    ${r?.runs?.length?'<div class="gj-head"><b>'+tr('每轮实报','Per-run reports')+'</b>'+GoalReporting.repeatButton(g)+'</div>'+r.runs.map(x=>info(x.slot==='initial'?tr('首轮','Initial'):x.slot, x.amount==null?tr('尚未上报','No report'):String(x.amount))).join(''):''}
    ${reports.length?reports.map(n=>info(n.title,attention(g,n,status),link('task',tr('查看','View'),n.id))).join(''):'<p>'+tr('等待正式执行。演练数字不会计入目标。','Awaiting execution. Trials are excluded.')+'</p>'}
    ${measured?'<h3>'+tr('真实样本核对 · 独立于正式计数','Source check · separate from actual totals')+'</h3>'+measurement(measured):''}
    ${samples(g)}</section>`;
  }
  function samples(g){
    const files=g.journey?.files||[];
    if(!files.length)return '';
    return '<details><summary>'+tr('已交付表格','Delivered tables')+' · '+files.length+'</summary>'+
      files.map(f=>info(f.name,g.nodes.find(n=>n.id===f.node)?.title,link('sample',tr('核验样本','Check sample'),f.id))).join('')+'</details>';
  }
  function events(g){
    return '<h3>'+tr('试跑记录','Rehearsals')+'</h3>'+(g.journey?.runs||[]).map(r=>
      '<details><summary>'+h(date(r.created)+' · '+scope(g,r)+' · '+label(r.status)+(r.current?'':tr(' · 历史',' · Outdated')))+'</summary>'+trial(g,r)+'</details>').join('')+
      '<h3>'+tr('专项动态','Activity')+'</h3>'+(g.pm_feed||[]).slice().reverse().slice(0,30).map(e=>'<div class="gj-event"><small>'+h((e.time_label||'')+' · '+(e.role==='user'?tr('我','You'):'Vixi'))+'</small>'+_bgtProse(e.body||'')+'</div>').join('');
  }
  function attention(g,n,status){
    if(n.pending_verify||n.delegation_status==='waiting_review')return tr('已交付，待验收','Delivered · review needed');
    if(status(g,n)==='paused')return tr('已暂停','Paused')+' · '+GoalReporting.progress(g,n).text;
    return GoalReporting.progress(g,n).text;
  }
  function priority(g,status){
    const nodes=g.nodes||[];
    return ['need','paused','running','queued'].map(k=>nodes.find(n=>status(g,n)===k)).find(Boolean)||nodes.find(n=>n.status!=='done')||nodes[0];
  }
  function details(g,s,group,n){
    const m=item(g,n),p=book(g,n),inputs=(n.deps||[]).map(id=>g.nodes.find(u=>u.id===id)?.title).filter(Boolean);
    const row=(id,name)=>action('node',h(name),id,'gj-task'+(id===n.id?' selected':''));
    return `<div class="gj-head"><h3>${h(group.name)}</h3>${link('local',tr('单独试跑','Test stage'),group.id)}</div>
      <div class="gj-split"><div>${group.tasks.map(t=>row(t.id,t.title)).join('')}</div>
      <article><b>${h(n.title)}</b>${props([[tr('执行方','Owner'),n.owner_label],[tr('输入','Inputs'),p.input||inputs.join(' / ')||g.brief],
        [tr('做法','Method'),p.method||n.body||m.body],[tr('交付','Deliverable'),p.output||m.criteria],
        [tr('试跑标准','Trial check'),p.test],[tr('验收','Acceptance'),p.output&&m.criteria],[tr('进度','Progress'),GoalReporting.progress(g,n).text],
        [tr('暂停条件','Stop when'),p.stop||tr('尚未约定，可让 Vixi 补充','Not specified')]])}
        ${_bgtDeliveryPreview(g,n)}<div class="gj-head">${link('task',tr('任务详情','Task details'),n.id)}
        ${link('discuss',tr('与 Vixi 讨论','Discuss with Vixi'),n.id)}</div></article></div>
      <details><summary>${tr('资料、账号与运行环境','Resources and environment')}</summary>
      ${props([[tr('所属项目','Project'),g.line_name||g.line],[tr('需要的资源','Expected resources'),p.resource||tr('未指定','Not specified')],
        [tr('前置交付','Handoffs'),inputs.join(' / ')],[tr('执行器','Executor'),n.execution?.agent||tr('尚未分配','Not assigned')],
        [tr('边界','Limits'),(g.boundaries||[]).join(' / ')]])}
      <small>${tr('资源需求不代表账号已登录或具有权限。','Requirements do not imply login or permission.')}</small></details>`;
  }
  function center(g,s,map,status,back,actions){
    const all=[...map.values()], nodes=g.nodes||[], busy=botGoalsState.pmBusyGoalId===g.id&&botGoalsState.pmBusy;
    const tab=s.section||'overview',n=nodes.find(x=>x.id===s.task)||priority(g,status);
    const where=map.get(s.focus)||all.find(a=>a.tasks.includes(n))||all[0];
    const title=g.brief||g.summary||g.title, r=latest(g);
    const tabs=`<div class="gj-tabs">${mainTabs().map(([id,t])=>action('section',t,id,'gj-tab '+(tab===id||tab==='trial'&&id==='overview'?'selected':''))).join('')}</div>`;
    if(GoalChat.isChat(s)){
      const toolbar=`<div class="gc-mobile">${back}${actions}</div>`;
      return GoalChat.center(g,s,toolbar);
    }
    const flow=all.map((a,i)=>{
      const done=a.tasks.filter(x=>status(g,x)==='done').length;
      const state=['need','paused','running'].find(k=>a.tasks.some(x=>status(g,x)===k));
      const txt=state==='need'?tr('需介入','Action needed'):state==='paused'?tr('已暂停','Paused'):state==='running'?tr('执行中','Running'):
        g.status==='planning'?a.tasks.length+tr(' 项',' tasks'):done+'/'+a.tasks.length;
      return action('phase','<span><i>'+String(i+1).padStart(2,'0')+'</i><small>'+txt+'</small></span><b>'+h(a.name)+'</b>',a.id,
       'gj-phase '+(where===a?' selected ':'')+(state==='need'||state==='paused'?' problem':''));
    }).join('');
    let content='';
    if(tab==='ledger')content=ledger(g,status);
    else if(tab==='events')content=events(g);
    else if(tab==='detail'&&where)content=details(g,s,where,where.tasks.includes(n)?n:where.tasks[0]);
    else if(s.trialBusy)content=note(tr('Vixi 正在逐项演练','Rehearsing the plan'),tr('只检查交接与样本，不派发正式任务。','No production dispatch.'));
    else if(s.section==='trial'&&r)content=trial(g,r);
    else if(!nodes.length)content=note(busy?tr('Vixi 正在设计业务流程…','Planning…'):tr('从你的目标开始','Start with your goal'),g.brief||g.title);
    else {
      const live=nodes.find(t=>status(g,t)==='paused'&&t.execution?.status==='paused')||
        nodes.find(t=>status(g,t)==='running')||n;
      const current=g.status!=='planning'&&live?GoalReporting.progress(g,live):null;
      content=(current&&live.status!=='done'?note(live.title,[current.phase,attention(g,live,status),current.step].filter((x,i,a)=>x&&a.indexOf(x)===i).join(' · '),['need','paused'].includes(status(g,live))):'')+
        '<div class="gj-head"><h3>'+tr('这条流程怎样运转','How it works')+'</h3>'+link('goal',tr('对照原始目标','Original goal'))+'</div>'+
        all.map((a,i)=>{const last=a.tasks.at(-1),first=a.tasks[0];
          return action('phase','<i>'+String(i+1).padStart(2,'0')+'</i><span><b>'+h(a.name)+'</b><small>'+h(book(g,last).output||item(g,last).criteria||first.body||first.title)+'</small></span><em>›</em>',a.id,'gj-overrow')}).join('')+
        (r?link('result',tr('最近试跑','Latest trial')+' · '+label(r.status)):'');
    }
    return `<div class="bot-v4-main bgt-center-shell gc-shell gj-shell" data-id="${h(g.id)}" data-bot-key="journey:${h(g.id)}">
      <div class="gc-mobile">${back}${actions}</div>
      <div class="gj-scroll" data-scroll-scope="journey-${h(g.id)}-${h(tab)}">
      <div class="gj-head"><small>${tr('专项','Goal')} · ${h(g.line_name||'')}</small>${GoalReporting.rollup(nodes)}</div>
      <h2>${h(g.title)}</h2><p class="gj-lead">${h(title===g.title?'':title)}</p>
      ${tabs}
      ${!['ledger','events'].includes(tab)&&flow?'<div class="gj-flow">'+flow+'</div>':''}
      ${content}</div>${GoalChat.dock(g)}</div>`;
  }

  function advice(g,s,status,button,native,approvals){
    const r=latest(g), n=priority(g,status), draft=g.status==='planning';
    const hot=(g.nodes||[]).filter(t=>status(g,t)==='need'||status(g,t)==='paused');
    const busy=botGoalsState.pmBusyGoalId===g.id&&botGoalsState.pmBusy;
    const fresh=r?.current, trialMode=s.section==='trial',warn=fresh&&r.status==='review';
    let title='',desc='',actions='',more='';
    const discuss=link('discuss',tr('和 Vixi 调整','Discuss with Vixi'));
    if(s.trialBusy||busy){
      title=s.trialBusy?tr('正在演练方案…','Rehearsing…'):tr('Vixi 正在整理…','Planning…');
      desc=tr('完成后会显示结果。','Results will appear here.');
    }else if(!n){
      title=tr('先明确业务目标','Start with your goal');
      desc=g.brief||g.title;
      actions=native('botgoaldraftplan',tr('让 Vixi 拟方案','Draft with Vixi'),g.id,'','bgt-btn-primary');
    }else if(s.problem){
      title=tr('试跑未完成','Trial incomplete');desc=s.problem;
      actions=primary('local',tr('重新试跑','Retry'),s.lastPhase||'');
    }else if(warn&&(draft||trialMode||!hot.length)){
      title=tr('需要你判断','Decision needed');
      const m=r.measure, dup=(m?.rejected?.duplicate||0)+(m?.rejected?.prior||0);
      if(m?.repeat_policy&&pendingRows(m)){
        title=m.pending.duplicate||m.pending.prior?tr('同一主体再次出现时如何处理？','How should repeat records be handled?'):tr('需要核对标识','Check identifiers');
        desc=tr('有 ','There are ')+pendingRows(m)+tr(' 条待判断，其他已纳入的记录可继续核对。',' pending records. Other included rows can still be reviewed.');
      }else if(dup){
        title=tr('发现重复或历史触达','Potential repeat contacts');
        desc=tr('先隔离 ','Set aside ')+dup+tr(' 条重叠记录，按主体与联系入口核对归属。剩余 ',' overlapping rows. Review identities and contact paths. ')+m.usable+tr(' 条可继续审核。试跑不会改动已在运行的任务。',' rows remain for review. A rehearsal does not pause live tasks.');
      }else if(m?.approved===0){
        title=tr('尚无授权记录','No approval on file');
        desc=tr('合格不代表获准联系。先核对退订记录和本批权限，暂不外发。','Eligibility does not grant consent. Check opt-outs and approval before sending.');
      }else desc=r.advice||r.checks.find(x=>x.result==='revise')?.sample?.check||tr('请核对异常项和下游影响。','Review exceptions and affected tasks.');
      actions=m?.repeat_policy&&pendingRows(m)?action('sample',tr('核对重叠规则','Review overlap policy'),r.source.artifact):primary('revise',draft?tr('请 Vixi 修正草稿','Revise with Vixi'):tr('和 Vixi 核对影响','Review impact with Vixi'))+action('local',tr('复测原范围','Retest'),r.phase);
    }else if(draft){
      const alone=fresh&&!!r.phase;
      title=!fresh?tr('建议先做一次隔离试跑','Rehearse before launch'):alone?tr('下一步检查环节间交接','Check the full handoff'):label(r.status);
      desc=!fresh?tr('按任务依赖逐步演练，检查输入、交付与暂停条件。不发信，不写正式进度。','Check inputs, handoffs and stop rules. No sending or production credit.'):
        r.advice||tr('模型演练与表格核对不能证明真实效果，建议先核准一个小批次。','Validate a small batch before scaling.');
      if(!fresh||alone)actions=primary('full',tr('确认并试跑全流程','Rehearse all'));
      else actions=action('full',tr('重新试跑','Rehearse again'));
      actions+=button('check',tr('核对正式执行范围','Review launch'),'',fresh&&!alone?'bgt-btn-primary':'bgt-btn-subtle')+discuss;
      if(g.repeat_hint&&!g.repeat)more=note(tr('每周运行建议 · 尚未开启','Weekly suggestion · off'),g.repeat_hint.instructions||tr('在运行周期里核对时间与停止条件。','Review the schedule.'));
    }else{
      const st=status(g,n),p=GoalReporting.progress(g,n);
      title=st==='paused'?tr('已暂停','Paused'):st==='need'?tr('需介入','Action needed'):g.status==='review'?tr('等待验收','Ready for review'):st==='done'?tr('已交付','Delivered'):tr('当前任务','Current task');
      desc=n.title;
      more=note(p.text,[p.phase!==p.text?p.phase:'',p.step,n.execution?.reason||n.wait_text].filter(Boolean).join(' · '),hot.length>0)+p.bar;
      if(n.pending_verify||n.delegation_status==='waiting_review'){
        title=tr('请验收交付','Review delivery');
        more=note(attention(g,n,status),tr('请核对实际交付和验收标准。验收不会授权外发。','Check evidence against the criteria. Acceptance does not authorize sending.'),true);
      }
      for(const other of hot.filter(x=>x.id!==n.id).slice(0,2)){
        const state=attention(g,other,status);
        more+=info(other.title,state,link('task',tr('查看','Inspect'),other.id));
      }
      if(hot.length>3)more+='<small>'+tr('另有待处理任务 ','More to review ')+(hot.length-3)+'</small>';
      if(g.status==='review')actions=button('finish',tr('核对交付','Review'),'', 'bgt-btn-primary');
      else actions=primary('task',tr('查看任务与交付','Inspect task'),n.id);
      actions+=discuss+action('full',tr('隔离试跑','Rehearse'));
    }
    if(fresh&&r.measure&&!trialMode){
      const m=r.measure;
      more+=note(tr('上次样本核验 · 不计入正式进度','Last source check · separate from production'),
        (m.repeat_policy?tr('纳入模拟 ','Included '):tr('合格且唯一 ','Qualified and unique '))+m.usable+' / '+m.total+
        (m.approved==null?'':tr(' · 有授权标记 ',' · Approval flag ')+m.approved),m.approved===0||m.status==='review');
    }
    if(fresh&&!trialMode)actions+=link('result',tr('最近试跑 · ','Trial · ')+label(r.status));
    if(r&&!fresh)more+=note(tr('旧结论已失效','Trial stale'),tr('方案或证据版本已变化，请按当前内容重测。','Plan or evidence changed. Retest.'),true);
    return `<div class="bgt-rp-stream gj-side" data-scroll-scope="gj-side-${h(g.id)}">${approvals}<small>${tr('Vixi 的建议','Vixi suggests')}</small>
      <h3>${h(title)}</h3><p>${h(desc)}</p>${more}<div class="gj-actions">${actions}</div>
      ${g.repeat?.error?note(tr('周期暂停','Cycle paused'),g.repeat.error,true):''}
      ${typeof renderGoalSchedulesSectionHtml==='function'?renderGoalSchedulesSectionHtml(g):''}
      ${g.nodes.length?'<div class="gj-bottom">'+GoalReporting.repeatButton(g)+link('goal',tr('查看原始目标','Original goal'))+'</div>':''}
      </div>`;
  }

  async function execute(g,s,phase,source,simulate){
    if(s.trialBusy||botGoalsState.pmBusy)return;
    const fromChatOrCanvas=simulate===true&&(GoalChat.isChat(s)||!s.home);
    const request_id=_bgtReqId(), watch_id=_bgtReqId();
    const peerId=typeof activePeerId!=='undefined'?activePeerId:'';
    const started=Date.now();
    s.problem='';s.lastPhase=phase;s.trialBusy=true;s.trialPhase='prepare';s.trialElapsedMs=0;
    s.trialCount=(g.nodes||[]).length;s.trialDone=0;s.trialTotal=s.trialCount;
    s.trialActivePhase='';s.trialActiveNodes=new Set();s.trialLiveResults={};s.trialBarDismissed='';
    if(fromChatOrCanvas){s.home=false;s.view=true;GoalChat.panel(false);}
    else{s.section='trial';botGoalsState.rpTab='guide';}
    render();
    const ctrl=typeof AbortController!=='undefined'?new AbortController():null;
    let timer=null, tickTimer=null, lastSig='';
    const updateBar=()=>{
      s.trialElapsedMs=Date.now()-started;
      const el=document.querySelector('.gc-tb-time');
      if(el)el.textContent=Math.max(0,Math.floor(s.trialElapsedMs/1000))+'s';
    };
    const poll=async()=>{
      if(!s.trialBusy||ctrl?.signal?.aborted)return;
      try{
        const st=await api('/api/goal/pm-chat/progress',{goal_id:g.id,request_id,watch_id},{peerId,timeoutMs:3000,signal:ctrl?.signal});
        if(!st?.phase)return;
        const activeList=Array.isArray(st.active_nodes)?st.active_nodes:[];
        const resObj=(st.node_results&&typeof st.node_results==='object')?st.node_results:{};
        const sig=JSON.stringify([st.phase,st.done||0,st.total||0,st.active_phase||'',activeList,resObj]);
        if(sig!==lastSig){
          lastSig=sig;
          s.trialPhase=st.phase;
          if(st.count)s.trialCount=st.count;
          if(typeof st.done==='number')s.trialDone=st.done;
          if(st.total)s.trialTotal=st.total;
          s.trialActivePhase=st.active_phase||'';
          s.trialActiveNodes=new Set(activeList);
          s.trialLiveResults=resObj;
          render();
        }
      }catch{/* Ignore transient progress poll errors; never abort trial. */}
    };
    if(fromChatOrCanvas){
      tickTimer=setInterval(updateBar,1000);
      timer=setInterval(poll,700);
    }
    try{
      const payload={..._bgtResolveActiveExec(),id:g.id,confirmed:true,revision:g.revision,request_id,watch_id,phase,simulate,source};
      const res=await api('/api/goal/trial',payload,{timeoutMs:360000});
      if(botGoalsState.activeGoalId===g.id){
        const current=_bgtGetGoal(g.id);
        if(current.line===g.line&&current.revision===g.revision)current.journey=res;
        await loadBotGoalDetail(g.id,{silent:true});
        if(fromChatOrCanvas){
          const updated=_bgtGetGoal(g.id);
          const run=latest(updated);
          const firstRev=run?.current?run.checks?.find(c=>c.result==='revise'):null;
          if(firstRev){
            s.task=firstRev.id;s.phaseTask=firstRev.id;s.focus=firstRev.phase||'';
            s.phase={id:firstRev.phase||'',version:updated?.chat_map?.version||'',revision:updated?.revision};
            botGoalsState.selectedNodeId=firstRev.id;botGoalsState.rpTab='taskFocus';
            GoalChat.panel(true);
          }
        }
      }
    }catch(err){s.problem=err.message;toast(err.message)}
    finally{
      if(timer)clearInterval(timer);
      if(tickTimer)clearInterval(tickTimer);
      ctrl?.abort();
      s.trialBusy=false;
      s.trialActivePhase='';
      s.trialActiveNodes=new Set();
      render();
    }
  }
  async function quickSimulate(g,s){
    const r=(g.journey?.runs||[]).find(x=>x.source&&x.current);
    return execute(g,s,'',r?.source,true);
  }
  function sampleForm(g,file,suggested){
    const previous=(g.journey.runs||[]).find(r=>r.current&&r.source?.artifact===file.id);
    const prev=suggested||previous?.source||{};
    const policy=prev.repeat_policy||'undecided';
    const fields=[['identity',tr('主体唯一标识列','Identity column')],['contact',tr('联系方式列','Contact column')],
      ['eligible',tr('合格标记列','Qualified flag')],['eligible_yes',tr('合格值','Positive value')],
      ['minimum',tr('最低合格率 (%)','Minimum (%)')],['excluded',tr('排除标记列（选填）','Exclusion column (optional)')],
      ['excluded_yes',tr('排除值','Exclusion value')],['approved',tr('授权标记列（选填）','Consent flag (optional)')],
      ['approved_yes',tr('授权值','Consent value')],['contacted',tr('已发标记列（选填）','Sent flag (optional)')],['contacted_yes',tr('已发值','Sent value')],['outcome',tr('结果标记列（选填）','Outcome flag (optional)')],['outcome_yes',tr('达成值','Outcome value')]];
    const fieldsHtml=fields.map(([k,t])=>`<label>${h(t)}<input class="bgt-input" data-col="${k}" maxlength="120" value="${h(prev[k]??(k==='minimum'?0:''))}"></label>`);
    show(tr('本地核对 · ','Verify locally · ')+h(file.name),`<div class="gj-source" data-id="${h(g.id)}" data-rev="${g.revision}">
      <p>${tr('只读本专项已交付表格。重叠处理规则可选，仅用于本次模拟。不会上传表格、发送消息或计入正式进度。','Local check only. Optional overlap rules apply to this simulation only. No sends or production credit.')}</p>
      ${suggested?note(tr('Vixi 已拟好对应关系','Mapping suggested'),tr('请核对判定值，特别是授权与实际已发的区别。','Check the values, especially approval versus actual sending.')):
        action('suggest',tr('预览表头，让 Vixi 建议','Preview headers for suggestions'),file.id)}
      <small>${tr('建议功能仅向所选模型提供列名。本地核验不会调用模型。','Suggestions share only column names. Local checks do not call models.')}</small>
      <div class="gr-grid">${fieldsHtml.slice(0,5).join('')}</div>
      <details ${suggested||prev.contacted?'open':''}><summary>${tr('排除、授权与结果列（可选）','Exclusions, permissions and outcomes (optional)')}</summary>
      <div class="gr-grid">${fieldsHtml.slice(5).join('')}</div></details>
      <details ${pendingRows(previous?.measure)||policy!=='undecided'?'open':''}>
        <summary>${tr('同一主体多次出现时如何核对？','How should repeats be checked?')}</summary>
        <fieldset class="gj-policy" aria-label="${tr('重叠规则','Overlap policy')}">
          ${repeatPolicies().map(([k,text])=>`<label><input type="radio" name="repeat_policy" value="${k}" ${policy===k?'checked':''}>${text}</label>`).join('')}
          <label class="gj-action-key">${tr('动作唯一标识列（重试沿用相同标识）','Action ID column (reuse the ID on retries)')}<input class="bgt-input" data-action-id maxlength="120" value="${h(prev.action_id||'')}"></label>
        </fieldset>
      </details>
      <p>${tr('已执行和排除标记会用于同一周期后续 12 轮核对。仅填写有记录依据的列。','Action and exclusion flags inform the next 12 runs in this series. Only use recorded evidence.')}</p>
      ${primary('verify',tr('核验表格','Verify table'),file.id)}</div>`);
  }
  async function command(g,s,key,el,map){
    const act=el.dataset.j;
    if(act==='open'){GoalChat.panel(false);s.view=true;s.home=true;s.section='overview';botGoalsState.rpTab='guide'}
    if(act==='canvas'){
      const stream=document.querySelector('.gchat-stream');
      if(stream)s.chatPosition={mark:stream._chatMark,top:stream.scrollTop,left:stream.querySelector('.gchat-track')?.scrollLeft||0};
      GoalChat.panel(false);s.view=true;s.home=false;s.auto=true;botGoalsState.rpTab=g.status==='planning'?'feed':'tasks'}
    if(act==='section'){s.section=key;if(key==='chat')GoalChat.panel(false);if(key==='overview'){s.task='';s.focus=''}botGoalsState.rpTab='guide'}
    if(act==='inspect'){
      s.task=key;s.focus=g.nodes.find(n=>n.id===key)?.phase_id||'';
      s.section='detail';
      botGoalsState.rpTab='guide';GoalChat.panel(false);
    }
    if(act==='phase'||act==='node'){
      s.section='detail';
      if(act==='phase'){s.focus=key;s.task=map.get(key)?.tasks[0]?.id||''}
      else{s.task=key;s.focus=g.nodes.find(n=>n.id===key)?.phase_id||''}
    }
    if(act==='task'){
      const n=g.nodes.find(x=>x.id===key);
      if(!n)return true;
      s.task=n.id;s.focus=n.phase_id;s.closed.clear();s.filter='all';s.lane='';s.from='';
      botGoalsState.selectedNodeId=n.id;botGoalsState.rpTab='tasks';GoalChat.panel(true);
    }
    if(act==='goal'){
      show(tr('最初的目标','Original goal'),'<p class="gj-quote">'+h(g.brief||g.title)+'</p>'+props([[tr('边界','Limits'),(g.boundaries||[]).join(' / ')],[tr('验收','Review'),(g.criteria||[]).map(c=>c.text).join(' / ')]]));return true;
    }
    if(act==='sample'){
      const file=g.journey.files.find(f=>f.id===key);
      if(file)sampleForm(g,file);return true;
    }
    if(act==='suggest'||act==='mapColumns'){
      const file=g.journey.files.find(f=>f.id===key);
      const form=el.closest('.gj-source');
      if(!file||form.dataset.id!==g.id||Number(form.dataset.rev)!==g.revision)return true;
      el.disabled=true;el.textContent=tr('正在核对表头…','Reading headers…');
      try{
        const result=await api('/api/goal/trial',{..._bgtResolveActiveExec(),id:g.id,revision:g.revision,
          confirmed:true,simulate:act==='mapColumns',suggest_columns:true,approved_columns:act==='mapColumns'?form.columnPreview:undefined,source:{artifact:key},request_id:_bgtReqId()},{timeoutMs:360000});
        if(form.isConnected&&botGoalsState.activeGoalId===g.id&&document.querySelector('.gj-source')===form){
          if(result.preview){
            form.columnPreview=result.preview;
            const box=document.createElement('div');
            box.innerHTML=note(tr('核对第一行，仅发送列名','Check first row before sending'),result.preview.join(' · '))+
              action('mapColumns',tr('确认只有列名，发给 Vixi 建议','Only labels. Send to Vixi'),key);
            el.replaceWith(box);
          }else if(result.mapping?.identity&&result.mapping?.contact&&result.mapping?.eligible)sampleForm(g,file,result.mapping);
          else toast(tr('未能可靠识别，请核对列名','Check the column names manually'));
        }
      }catch(err){toast(err.message)}
      finally{el.disabled=false;el.textContent=act==='mapColumns'?tr('确认发送列名','Confirm sharing labels'):tr('预览表头','Preview headers')}
      return true;
    }
    if(act==='verify'){
      const form=el.closest('.gj-source');
      if(!form||form.dataset.id!==g.id||Number(form.dataset.rev)!==g.revision)return true;
      const source={artifact:key,repeat_policy:form.querySelector('[name=repeat_policy]:checked')?.value||'undecided'};
      if(source.repeat_policy==='per_action'){
        const field=form.querySelector('[data-action-id]');
        source.action_id=field.value.trim();
        if(!source.action_id){field.focus();toast(tr('请指定动作唯一标识列','Choose an action ID column'));return true;}
      }
      form.querySelectorAll('[data-col]').forEach(input=>source[input.dataset.col]=input.value.trim());
      source.minimum=Number(source.minimum);
      if(!source.identity||!source.contact||!source.eligible||!source.eligible_yes||!Number.isInteger(source.minimum)||source.minimum<0||source.minimum>100){
        toast(tr('请检查核验列与合格率','Check the columns and rate'));return true;
      }
      document.getElementById('close')?.click();
      await execute(g,s,'',source,false);return true;
    }
    if(act==='full'||act==='local'){
      const phase=act==='local'?key:'';
      const r=(g.journey?.runs||[]).find(x=>x.source&&x.current&&(!phase||map.get(phase)?.tasks.some(n=>n.id===x.node)));
      const source=r?.source;
      show(tr('确认试跑','Review trial'),`<div class="gj-confirm" data-gid="${h(g.id)}" data-rev="${g.revision}" data-source="${h(source?.artifact||'')}">
        <h3>${h(map.get(phase)?.name||tr('全流程','Full workflow'))}</h3>
        <p>${tr('用当前所选模型和虚构输入演练，按依赖检查交接。模型调用可能消耗额度。不会新建正式任务、外发或恢复暂停。','The selected model will exercise synthetic inputs; usage may apply. No dispatch, sends or resume.')}</p>
        ${source?note(tr('复用上次表格定义','Recheck source'),r.filename+' · '+tr('仅向模型提供汇总数字','Aggregates only')):''}
        ${primary('run',tr('开始隔离演练','Rehearse'),phase)}
        ${source?action('offline',tr('只复核本地表格','Local table only'),phase):''}</div>`);
      return true;
    }
    if(act==='run'||act==='offline'){
      const box=el.closest('.gj-confirm');
      if(!box||box.dataset.gid!==g.id||Number(box.dataset.rev)!==g.revision){toast(tr('方案已变化，请重试','Plan changed. Retry.'));return true}
      const source=g.journey?.runs?.find(x=>x.source?.artifact===box.dataset.source&&x.current)?.source;
      if(box.dataset.source&&!source){toast(tr('核对来源已变化','Source changed'));return true}
      document.getElementById('close')?.click();
      await execute(g,s,key,source,act==='run');return true;
    }
    if(act==='result'){s.home=true;s.section='trial';botGoalsState.rpTab='guide'}
    if(act==='discuss'||act==='revise'){
      if(key)s.task=key;
      const target=key&&GoalChat.find(g.chat_map,'task',key);
      s.quote=target?{id:key,kind:'task',version:g.chat_map.version,title:target.title}:null;
      s.home=true;s.section='chat';botGoalsState.rpTab='guide';GoalChat.panel(false);render();
      const input=document.querySelector('#agentForm[data-goal-id] #agentInput');
      if(act==='revise'&&input&&!input.value.trim()){
        input.value=g.status==='planning'?tr('根据最近的试跑结果修订受影响的环节，保持其他环节与授权边界，说明改动和复测标准。','Revise affected steps from the latest trial, preserving permissions. Explain changes and retest criteria.'):tr('分析最近试跑对当前批次的影响，先提出修正建议，不改计划、不派工。','Discuss the impact of the last trial. Do not change the plan or dispatch work.');
        input.dispatchEvent(new Event('input',{bubbles:true}));
      }
      input?.focus();return true;
    }
    render();return true;
  }
  return {action,center,command,advice,quickSimulate};
})();
