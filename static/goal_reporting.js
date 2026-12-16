'use strict';

// The same evidence is used by the canvas, tree, inspector and task rail.
const GoalReporting = (()=>{
  const h=_bgtEsc;
  const tr=(zh,en)=>globalThis.ApliotI18n?.getLocale()==='en'?en:zh;
  const label=(v)=>typeof goalUiText==='function'?goalUiText(v):v;
  const ratio=(value,total)=>value.toLocaleString()+(total?' / '+total.toLocaleString():'');
  const valid=n=>Number.isSafeInteger(n)&&n>=0;
  const empty={mode:'auto'};
  const modes=()=>({auto:tr('自动','Auto'),count:tr('数量','Count'),percent:tr('百分比','Percent'),steps:tr('里程碑','Steps')});
  function describe(plan=empty){
    if(plan.mode==='count')return plan.label+' · '+(plan.target?tr('目标 ','Target ')+plan.target+(plan.unit||''):tr('累计','Cumulative')+(plan.unit?'（'+plan.unit+'）':''));
    if(plan.mode==='percent')return plan.label+' · 0–100%';
    if(plan.mode==='steps')return plan.steps.join(' → ');
    return tr('自动跟踪执行清单与阶段','Track checklist and stages automatically');
  }
  function meter(value,total,title){
    if(!valid(value)||!valid(total)||!total)return '';
    return `<progress class="gr-meter" max="${total}" value="${Math.min(value,total)}" aria-label="${h(title)}" aria-valuetext="${h(title)}"></progress>`;
  }
  function rollup(nodes){
    const done=nodes.filter(n=>n.status==='done').length;
    const total=nodes.length;
    const text=tr('已完成 ','Done ')+ratio(done,total)+tr(' 项',' tasks');
    return `<span class="gr-total"><b>${h(text)}</b>${meter(done,total,text)}</span>`;
  }
  function progress(g,n){
    const plan=n.progress_plan||empty, report=n.progress_report;
    const raw=n.execution||{};
    const live=n.task_id&&typeof data!=='undefined'&&data?.tasks?.find(t=>t.id===n.task_id&&t.goal===g.id&&t.line===g.line);
    const t=live && (live.revision||0)>=(raw.revision||0)?{...raw,...live}:raw;
    const todo=(raw.todolist?.version||0)>(t.todolist?.version||0)?raw.todolist:t.todolist;
    const items=(todo?.items||[]).filter(i=>i.status!=='skipped');
    const active=items.find(i=>i.status==='in_progress');
    const phases=t.phases||[];
    const total=phases.length||t.total, stage=t.stage;
    const hasPhase=valid(stage)&&valid(total)&&stage<total;
    const name=hasPhase?label(phases[stage]||t.phase||''):'';
    const phase=hasPhase?[name,tr('阶段 ','Stage ')+(stage+1)+'/'+total].filter(Boolean).join(' · '):'';
    const ready=(n.deps||[]).filter(id=>g.nodes.some(m=>m.id===id&&m.status==='done')).length;
    const count=n.deps?.length||0;
    const done=n.status==='done';
    const result=(text,value,max,step='',kind='')=>({text,value,max,step,kind,phase,bar:meter(value,max,text),
      pct:max?Math.min(100,Math.floor(100*value/max)):0, updated:report?.updated||todo?.updated_at||t.updated});
    if(g.status==='planning')return result(describe(plan),0,0);
    if(valid(report?.value)&&plan.mode!=='auto'){
      const v=report.value;
      if(plan.mode==='count')return result(plan.label+' '+ratio(v,plan.target)+(plan.unit||''),v,plan.target,active?.title,'report');
      if(plan.mode==='percent')return result(plan.label+' '+v+'%',v,100,active?.title,'report');
      if(plan.mode==='steps')return result(tr('里程碑 ','Milestones ')+ratio(v,plan.steps.length),v,plan.steps.length,done?'':plan.steps[v],'report');
    }
    if(done)return result(tr('已完成','Done'),1,1);
    if(t.status==='running' && plan.mode==='auto'){
      const bg=live?.background_activity;
      if(bg?.state==='live'&&valid(bg.completed)&&valid(bg.total)&&bg.total>0&&bg.completed<=bg.total&&
        bg.updated_at>=(live.background_instruction_at||0)){
        return result(tr('已处理 ','Processed ')+ratio(bg.completed,bg.total),bg.completed,bg.total,active?.title,'report');
      }
    }
    if(t.status==='queued'&&!stage)return result(tr('等待执行器','Awaiting worker'),0,1);
    if(items.length){
      const completed=items.filter(i=>i.status==='done').length;
      return result(tr('清单 ','Checklist ')+ratio(completed,items.length)+tr(' 步',' steps'),completed,items.length,active?.title,'checklist');
    }
    if(hasPhase)return result(phase,stage,total,'','stage');
    if(n.delegation_status){
      const step=typeof _bgtDelegationStatusLabel==='function'?_bgtDelegationStatusLabel(n.delegation_status):n.delegation_status;
      return result(step,0,0);
    }
    const manual=g.milestones?.find(m=>m.id===n.id)?.progress;
    if(valid(manual)&&manual<=100 && !n.delegation_id)return result(tr('已报 ','Reported ')+manual+'%',manual,100);
    if(count&&ready<count)return result(tr('前置 ','Inputs ')+ratio(ready,count)+tr(' 就绪',' ready'),0,0);
    if(n.owner_type==='me')return result(tr('待本人确认 · 0/1','Your confirmation · 0/1'),0,1);
    if(n.owner_type==='external')return result(tr('待委派 · 0/1','Awaiting delegation · 0/1'),0,1);
    return result(n.status==='running'?tr('执行中 · 待回报','Running · awaiting update'):tr('待启动 · 0/1','Not started · 0/1'),0,1);
  }

  function planEditor(d){
    const p=d.measure||empty;
    const input=(key,title,max,ph='')=>`<label class="bgt-field">${title}<input class="bgt-input" data-gr="${key}" maxlength="${max}" value="${h(p[key]??'')}" placeholder="${h(ph)}"></label>`;
    return `<div class="gr-editor"><div class="gc-actions"><b>${tr('进度汇报','Progress reporting')}</b>
      <div class="bgt-seg">${Object.entries(modes()).map(([k,v])=>`<button type="button" class="bgt-seg-btn${p.mode===k?' is-active':''}" data-cmd="botgoalmeasure" data-key="${k}" aria-pressed="${p.mode===k}">${v}</button>`).join('')}</div></div>
      ${p.mode==='auto'?`<small>${tr('按执行清单与阶段更新。人工任务按确认状态跟踪。','Use actual checklist, stage or manual confirmation.')}</small>`:
      p.mode==='steps'?`<label class="bgt-field">${tr('按完成顺序，每行一个里程碑（2–8 个）','One milestone per line, in order (2–8)')}<textarea data-gr="steps" class="bgt-textarea" rows="3" maxlength="392">${h(Array.isArray(p.steps)?p.steps.join('\n'):p.steps||'')}</textarea></label>`:
      `<div class="gr-fields">${input('label',p.mode==='percent'?tr('指标与计算依据','Metric and basis'):tr('累计指标','Metric'),48,tr('例如已核验频道','Verified channels'))}
      ${p.mode==='count'?input('unit',tr('单位','Unit'),12)+input('target',tr('目标（可空）','Target (optional)'),16):''}</div>`}
    </div>`;
  }
  function readEditor(){
    const draft=botGoalsState.addNodeDraft;
    document.querySelectorAll('.gr-editor [data-gr]').forEach(input=>{
      draft.measure ||= {mode:'auto'};
      draft.measure[input.dataset.gr]=input.value;
    });
  }
  function serialize(d){
    const p=d.measure||empty;
    if(p.mode==='steps')return {mode:p.mode,steps:Array.isArray(p.steps)?p.steps:String(p.steps||'').split('\n').map(s=>s.trim()).filter(Boolean)};
    if(p.mode==='count')return {mode:p.mode,label:p.label,unit:p.unit,target:String(p.target??'').trim()?Number(p.target)||-1:null};
    if(p.mode==='percent')return {mode:p.mode,label:p.label};
    return empty;
  }
  function detail(g,n,p=progress(g,n)){
    const plan=n.progress_plan||empty;
    const active=g.status!=='planning'&&n.status!=='done';
    const custom=plan.mode!=='auto';
    const canReport=custom&&['active','blocked'].includes(g.status)&&n.owner_type==='me'&&n.status==='waiting'&&!n.task_id&&!n.delegation_id&&
      !g.canvas_holds?.includes(n.phase_id)&&(n.deps||[]).every(id=>g.nodes.some(t=>t.id===id&&t.status==='done'));
    return `<div class="gr-detail">
      ${active&&p.phase&&p.phase!==p.text&&!VeecoCanvas.viewing(g)?`<div>${h(p.phase)}</div>`:''}
      ${active&&p.step&&(!VeecoCanvas.viewing(g)||p.kind==='report')?`<strong>${tr('当前 · ','Current · ')}${h(label(p.step))}</strong>`:''}
      ${custom||!active?`<small>${tr('汇报方式 · ','Reporting · ')}${h(describe(plan))}${custom&&active&&!n.progress_report?tr(' · 尚未上报',' · No report yet'):''}</small>`:''}
      ${canReport?`<div class="gc-actions"><input class="bgt-input" type="number" id="grValue" min="0" step="1" ${plan.mode!=='count'?'max="'+(plan.mode==='steps'?plan.steps.length:100)+'"':''} required placeholder="${plan.mode==='steps'?tr('已完成几个里程碑','Milestones done'):tr('当前累计值','Current value')}" aria-label="${tr('实际进度','Reported progress')}">
      <button type="button" class="bgt-btn-subtle" data-cmd="botgoalreport" data-key="${h(n.id)}">${tr('上报进度','Report')}</button></div>`:''}
    </div>`;
  }
  async function report(id){
    const input=document.getElementById('grValue');
    const g=_bgtGetGoal(botGoalsState.activeGoalId);
    if(!g||!input?.reportValidity())return true;
    try{
      const res=await api('/api/goal/action',{id:g.id,action:'report_progress',revision:g.revision,node_id:id,value:input.valueAsNumber});
      _bgtStoreGoal(res.goal);await loadBotGoalDetail(g.id,{silent:true});render();
      toast(tr('进度已更新，任务仍待确认','Progress updated. Completion is separate.'));
    }catch(e){toast(e.message);}
    return true;
  }
  function repeatButton(g){
    const r=g.repeat;
    if(g.weekly||!g.nodes?.length||g.status==='archived')return '';
    const text=r?.root?tr('查看主专项','Parent goal'):r?.status==='active'?tr('每周运行','Weekly'):
      r?.status==='paused'?tr('周期已暂停','Cycle paused'):r?.status==='armed'?tr('每周 · 待启动','Weekly · pending'):
      r?.status==='stopped'?tr('周期已停止','Stopped'):g.repeat_hint?tr('确认每周运行','Review weekly run'):tr('运行周期','Schedule');
    return `<button class="bgt-btn-subtle gr-repeat" data-cmd="botgoalrepeat" data-key="open">${h(text)}</button>`;
  }
  function showRepeat(g){
    const r=g.repeat;
    if(r?.root){openBotGoalTree(r.root);return;}
    const rule=r?.rule||g.repeat_hint||{};
    const zone=rule.timezone||Intl.DateTimeFormat().resolvedOptions().timeZone||'UTC';
    const format=t=>new Date(t*1000).toLocaleString(tr('zh-CN','en'),{timeZone:zone,dateStyle:'medium',timeStyle:'short'});
    const days=tr(['周一','周二','周三','周四','周五','周六','周日'],['Monday','Tuesday','Wednesday','Thursday','Friday','Saturday','Sunday']);
    const picker=(id,name,options)=>richPicker({id,name:id,title:name,ariaLabel:name,layout:'compact',align:'left',extraClass:'is-block',options});
    const counters=g.nodes.filter(n=>n.owner_type!=='external'&&n.progress_plan?.mode==='count');
    const missing=Boolean(rule.limit&&!counters.some(n=>n.id===rule.counter));
    const action=(key,text,primary=false)=>`<button type="button" class="${primary?'bgt-btn-primary':'bgt-btn-subtle'}" data-cmd="botgoalrepeat" data-key="${key}">${text}</button>`;
    const labels={active:tr('每周运行','Weekly'),paused:tr('已暂停','Paused'),armed:tr('专项启动后生效','Starts on launch'),stopped:tr('已停止','Stopped')};
    const reason={limit:tr('累计数量已达标','Count reached'),deadline:tr('已到截止时间','Deadline reached'),manual:tr('手动停止','Stopped manually'),archived:tr('主专项已归档','Parent archived')};
    const locked=r?.status==='stopped'&&['limit','deadline'].includes(r.reason);
    const next=r?.next_at&&r.status==='active'?format(r.next_at):'';
    const first=g.nodes.filter(n=>!n.deps?.length);
    const manualStart=first.length&&!first.some(n=>n.owner_type==='agent'&&!['external'].includes(n.risk));
    show(tr('运行周期','Run schedule'),`<div class="gr-schedule" data-goal="${h(g.id)}" data-revision="${g.revision}" data-zone="${h(zone)}">
      <strong>${h(g.title)}</strong>
      ${r?`<div class="gr-note"><b>${labels[r.status]} · ${r.total} ${tr('轮','runs')}</b>
        ${next?`<div>${tr('下次触发 · ','Next · ')}${h(next)}</div>`:''}
        ${r.reason?h(reason[r.reason]||''):''}${r.error?h(r.error):''}
        ${rule.limit?`<div>${h(rule.plan.label)} · ${ratio(r.amount,rule.limit)} · ${r.reported}/${r.total} ${tr('轮已上报','reported')}</div>`:''}
        <div class="gc-actions">${r.status==='active'?action('pause',tr('暂停周期','Pause schedule')):''}
          ${r.status==='paused'?action('resume',tr('恢复周期','Resume schedule')):''}
          ${r.status!=='stopped'?action('stop',tr('停止周期','Stop schedule')):''}</div></div>`:
        `<small>${g.repeat_hint?tr('Vixi 的建议，尚未启用','Vixi suggestion, not enabled'):tr('当前只运行一次','Currently runs once')}</small>`}
      ${!locked?`<div class="gr-grid">
        <div class="bgt-field"><label>${tr('每周','Every week')}</label>
        ${picker('grDay',tr('星期','Weekday'),days.map((name,i)=>({value:String(i+1),label:name,selected:i+1===Number(rule.weekday||1)})))}</div>
        <label>${tr('触发时间','Time')}<input id="grTime" type="time" required value="${h(rule.time_of_day||'09:00')}"></label></div>
      <small>${h(zone)} · ${tr('按过去 7 天取数，上一轮未结束也会新开一轮。','Use the preceding 7 days. Runs may overlap.')}</small>
      <label>${tr('每轮输入与交付要求','Inputs and outputs per run')}<textarea id="grInstructions" rows="3" maxlength="600" placeholder="${tr('例如根据本周已授权的付费内容汇总寻找相似频道，跳过已联系主体','Use authorized weekly inputs. Exclude prior contacts.')}">${h(rule.instructions||'')}</textarea></label>
      <label>${tr('停止触发时间（可选）','Stop at (optional)')}<input id="grUntil" type="datetime-local" value="${h(rule.until||(!r&&g.due?g.due+'T23:59':''))}"></label>
      ${missing?`<small class="gr-gate">${tr('原指标已变化，请重新选择计数任务。若要取消上限，请明确清空数量。','Re-select the missing metric or clear the limit explicitly.')}</small>`:''}
      ${counters.length||rule.limit?`<div class="gr-grid">
        <div class="bgt-field"><label>${tr('跨轮累计指标','Cumulative metric')}</label>${picker('grCounter',tr('累计指标','Metric'),[
          {value:'none',label:tr('不设数量上限','No limit'),selected:missing||!rule.counter},
          ...counters.map(n=>({value:n.id,label:n.title+' · '+n.progress_plan.label,selected:n.id===rule.counter}))])}</div>
        <label>${tr('累计达到后停止','Stop at total')}<input type="number" id="grLimit" min="1" step="1" value="${h(rule.limit??'')}"></label></div>`:
         `<small>${tr('配置数量上限前，需在任务中选择「数量」汇报。','Choose count reporting on a task to use a cumulative limit.')}</small>`}
      ${manualStart?`<div class="gr-gate">${tr('首个环节需要人工处理。每周将自动建轮，需人工确认后才会继续。','Each weekly run begins with a manual gate.')}</div>`:''}
      <div class="gr-note">${tr('按当前方案重复全部','Repeat all')} ${g.nodes.length} ${tr('项任务，保留人工确认和外发审批。首轮计入累计，只统计实报。任一条件满足即停止新轮次，已启动任务继续。未设条件时持续到手动停止。','tasks with manual approvals. Counts include initial reports. Either limit stops future runs only. Without limits, repeats until stopped.')}</div>
      ${action('enable',r?tr('确认更新每周方案','Confirm weekly plan'):tr('确认启用每周运行','Enable weekly runs'),true)}`:''}
      ${r?.runs?.length?`<b>${tr('最近轮次','Recent runs')}</b>${r.runs.map(run=>`<button type="button" data-cmd="botgoalrepeat" data-key="visit" data-child="${h(run.child)}" class="gr-run" ${run.status?'':'disabled'}><span>${run.slot==='initial'?tr('首轮','Initial'):h(run.slot)}</span><span>${run.amount??''} · ${h(({active:tr('推进中','Active'),review:tr('待验收','Review'),done:tr('已完成','Done'),blocked:tr('需介入','Blocked'),paused:tr('已暂停','Paused'),archived:tr('已归档','Archived'),planning:tr('草稿','Draft')})[run.status]||tr('已移除','Removed'))}</span></button>`).join('')}`:''}
    </div>`);
  }
  async function repeat(key,el){
    const g=_bgtGetGoal(botGoalsState.activeGoalId);
    if(!g)return true;
    if(key==='open'){
      const fresh=await loadBotGoalDetail(g.id,{silent:true});
      if(botGoalsState.activeGoalId===g.id)showRepeat(fresh||g);
      return true;
    }
    const box=document.querySelector('.gr-schedule');
    if(!box||box.dataset.goal!==g.id||box.dataset.saving)return true;
    if(key==='visit'){close();openBotGoalTree(el.dataset.child);return true;}
    const val=id=>document.getElementById(id)?.value||'';
    const payload={id:g.id,action:'repeat',operation:key,revision:Number(box.dataset.revision)};
    if(key==='enable'){
      const counter=val('grCounter');
      const limit=val('grLimit');
      if(Boolean(limit)!==Boolean(counter&&counter!=='none')){
        toast(tr('请同时选择累计指标并填写上限','Select a metric and enter a limit together'));return true;
      }
      const old=g.repeat?.rule||g.repeat_hint||{};
      const clear_limit=!!old.limit&&!limit, clear_until=!!old.until&&!val('grUntil');
      const removal=JSON.stringify([clear_limit,clear_until]);
      if((clear_limit||clear_until)&&box.dataset.reviewed!==removal){
        box.dataset.reviewed=removal;
        el.textContent=tr('确认移除已清空的停止条件并启用','Remove cleared limits and enable');
        return true;
      }
      Object.assign(payload,{clear_limit,clear_until,weekday:Number(val('grDay')),time_of_day:val('grTime'),timezone:box.dataset.zone,
        instructions:val('grInstructions'),until:val('grUntil'),confirmed:true,
        ...(limit?{counter,limit:Number(limit)}:{})});
    }
    box.dataset.saving="1";
    try{
      const res=await api('/api/goal/action',payload);
      _bgtStoreGoal(res.goal);
      const fresh=await loadBotGoalDetail(g.id,{silent:true});
      if(box.isConnected&&botGoalsState.activeGoalId===g.id){close();render();showRepeat(fresh||res.goal);}
    }catch(e){delete box.dataset.saving;toast(e.message);}
    return true;
  }

  return {progress,meter,rollup,describe,planEditor,readEditor,serialize,detail,report,repeatButton,repeat};
})();
