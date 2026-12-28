'use strict';
function appUiText(source) { return globalThis.ApliotI18n?.label?.(source) ?? source; }
const $ = s => document.querySelector(s);
const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const options = pairs => pairs.map(([v,t])=>'<option value="'+esc(v)+'">'+esc(t)+'</option>').join('');
const button = (label, cmd, key='', style='') => '<button type="button" data-cmd="'+cmd+'" data-key="'+esc(key)+'" class="'+style+'">'+esc(label)+'</button>';
const field = (label,name,value='',multi=false,required=true,placeholder='') => '<label>'+esc(label)+(multi?'<textarea rows="3"':'<input')+' name="'+name+'" '+(placeholder?'placeholder="'+esc(placeholder)+'" ':'')+(required?'required ':'')+(multi?'>'+esc(value)+'</textarea>':'value="'+esc(value)+'">')+'</label>';
const select = (label,name,pairs) => '<label>'+esc(label)+richPicker({id:'apSel_'+name,name,title:label,ariaLabel:label,layout:'compact',extraClass:'is-block select-pill-form',btnClass:'ap-form-picker-btn',options:pairs.map(([v,t])=>({value:String(v),label:String(t)}))})+'</label>';
const hint = t=>'<p class="hint">'+esc(t)+'</p>';
const chips = (...texts)=>'<div class="marks">'+texts.filter(Boolean).map(t=>'<span class="chip">'+esc(t)+'</span>').join('')+'</div>';
const section = t=>'<h2 class="section">'+esc(t)+'</h2>';
const empty = (title,body,action='')=>'<div class="empty"><h3>'+esc(title)+'</h3>'+hint(body)+action+'</div>';
const statuses={queued:'待执行',running:'执行中',waiting:'等待材料或复查',paused:'已暂停',blocked:'需处理',done:'已交付',publishing:'发布核实中',remote:'等待云端回执'};
const flows={quick:'快速回复',brief:'文稿交付',research:'调研报告',build:'研发交付',archive:'原文归档'};
const _TASK_SUMMARY_CUE_RE=/(?:进展|进度|状态|近况|情况|汇总|总结|梳理|盘点|概览|概况|列出|统计|有哪些|做了哪些|到哪|版本|回顾|整理)/i;
function getTaskSemanticKind(item){
  if(!item||typeof item!=='object')return 'summary';
  const explicit=String(item.semantic_kind||'').trim().toLowerCase();
  if(explicit==='delivery'||explicit==='build'||explicit==='research'||explicit==='summary'||explicit==='qa')return explicit;
  const flow=String(item.flow||'').trim().toLowerCase();
  const changed=Number(item.changed_files_count||0);
  const arts=Number(item.artifacts_count||0);
  const hasTarget=Boolean(item.has_target||item.target);
  if(hasTarget||arts>0)return 'delivery';
  if(flow==='build'||changed>0)return 'build';
  if(flow==='research'||flow==='archive')return 'research';
  const combined=`${item.title||''} ${item.body_excerpt||item.body||''}`;
  if(flow==='quick')return _TASK_SUMMARY_CUE_RE.test(combined)?'summary':'qa';
  return 'summary';
}
function isInfoSummaryTask(item){
  const k=getTaskSemanticKind(item);
  return k==='qa'||k==='summary'||k==='research';
}
function backgroundLabel(activity){
  if(!activity)return '';
  if(activity.state==='failed')return appUiText('后台失败');
  if(activity.state==='stale')return appUiText('心跳过期');
  if(activity.artifact_id||activity.state==='live')return appUiText('监控中');
  if(activity.process_groups)return appUiText('后台运行中');
  return '';
}
function backgroundSummary(activity){
  if(activity.artifact_id||activity.updated_at){
    const count=activity.total?activity.completed.toLocaleString()+' / '+activity.total.toLocaleString()+' · ':'';
    return count+(globalThis.ApliotI18n?.getLocale?.() === 'en' ? 'Updated ' : '进度更新于 ')+time(activity.updated_at);
  }
  if(activity.process_groups)return appUiText('本机进程仍在运行');
  return '';
}
function backgroundButton(task,compact=false){
  const activity=task?.background_activity||task?.background_reports?.[0];
  const label=backgroundLabel(activity);
  if(!label)return '';
  const failed=activity.state==='failed';
  const issue=failed||activity.state==='stale';
  const action=issue?appUiText('查看状态'):activity.process_groups&&!activity.artifact_id?appUiText('查看运行状态'):appUiText('查看进度');
  const tip=backgroundSummary(activity);
  return `<button type="button" class="task-background${issue?' is-alert':''}${failed?' is-failed':''}${compact?' is-compact':''}" data-cmd="taskbackground" data-key="${esc(task.id)}" title="${esc(tip)}" aria-label="${label}，${action}"><span>${label}</span>${compact?'':`<span class="task-background-action">${action} ›</span>`}</button>`;
}
async function openTaskBackground(id,artifactId="",index=-1){
  const task=await api('/api/task/'+encodeURIComponent(id));
  const activity=artifactId ? task.background_reports?.find(r=>r.artifact_id===artifactId)
    : task.background_reports?.[index]||task.background_activity||task.background_reports?.[0];
  if(!activity){
    toast('当前未检测到后台活动');
    await refresh(true);
    return;
  }
  if(activity.state==='stale'||activity.state==='failed'||(activity.state==='live'&&!activity.artifact_id)){
    const note=activity.state==='stale'?'超过 90 秒没有有效心跳，暂时无法确认是否仍在运行。':
      activity.state==='failed'?'后台作业报告失败。请在原任务里查看原因。':'检测到任务目录中的最新心跳，进度文件尚未进入产物列表。';
    show(backgroundLabel(activity),'<strong>'+esc(task.title)+'</strong>'+hint(esc(backgroundSummary(activity)))+hint(note),{compact:true});
    return;
  }
  if(activity.artifact_id)return openArtifactPreviewModal(activity.artifact_id,activity);
  if(!activity.process_groups)return;
  const links=(task.artifacts||[]).filter(a=>a.previewable).map(a=>button(esc(a.name),'previewartifact',a.id,'btn-ghost btn-sm'));
  show(appUiText('后台运行中'),`<strong>${esc(task.title)}</strong>${hint('检测到本机有 '+activity.process_groups+' 个进程组在运行。')}${links.join('')}`,{compact:true});
}
function getTaskStatusLabel(item,statusOverride=''){
  const st=String(statusOverride||item?.status||'').trim().toLowerCase();
  if(st==='candidate')return appUiText('待确认');
  if(st==='waiting'&&item?.reason==='agent_question')return appUiText('等你回答');
  if(st==='waiting'&&item?.reason==='plan_confirm')return appUiText('方案待确认');
  const kind=getTaskSemanticKind(item);
  const flow=String(item?.flow||'').trim().toLowerCase();
  if(st==='done'){
    if(item?.background_activity||item?.background_reports?.length)return backgroundLabel(item.background_activity||item.background_reports[0]);
    if(kind==='qa')return appUiText('已回复');
    if(kind==='summary')return appUiText('已汇总');
    if(kind==='research')return appUiText('已整理');
    if(kind==='build')return appUiText('已完成');
    return appUiText('已交付');
  }
  if(st==='queued'&&item?.steer_feedback?.state==='restarting')return '插队重排中';
  if(st==='running'){
    if(flow==='archive')return appUiText('整理中');
    if(kind==='research')return appUiText('调研中');
    if(flow==='quick')return appUiText('查询中');
    return appUiText('执行中');
  }
  return appUiText(statuses[st])||st||appUiText('推进中');
}
function extractTaskSummaryFallback(item){
  const srv=item?.delivery_summary;
  if(srv&&typeof srv==='object'&&(srv.headline||(Array.isArray(srv.bullets)&&srv.bullets.length))){
    return {
      headline:String(srv.headline||'').trim(),
      bullets:Array.isArray(srv.bullets)?srv.bullets.map(x=>String(x||'').trim()).filter(Boolean):[],
      truncated:Boolean(srv.truncated),
    };
  }
  const raw=String(item?.delivery_excerpt||'').trim();
  if(!raw)return {headline:'',bullets:[],truncated:false};
  const cleaned=raw.replace(/```[\s\S]*?```/g,'').replace(/\[([^\]]+)\]\([^)]+\)/g,'$1').replace(/\*\*([^*]+)\*\*/g,'$1').replace(/`([^`]+)`/g,'$1');
  let headline='';
  const bullets=[];
  for(const rawLn of cleaned.split(/\r?\n/)){
    const s=rawLn.trim();
    if(!s||/^[-*_]{3,}$/.test(s))continue;
    if(/^(?:#{1,5}\s*)?(?:依据与备注|核查依据|待验证事项|参考依据)/.test(s))break;
    const isBullet=/^(?:[-*+•]|\d+[.)、])\s+/.test(s);
    const txt=s.replace(/^(?:#{1,6}\s+|>\s*|(?:[-*+•]|\d+[.)、])\s+)/,'').replace(/\s+/g,' ').trim();
    if(!txt||txt.length<2)continue;
    const clipped=txt.length>120?txt.slice(0,119).trimEnd()+'…':txt;
    if(!headline&&!isBullet)headline=clipped;
    else if(bullets.length<3)bullets.push(clipped);
    if(headline&&bullets.length>=3)break;
  }
  if(!headline&&bullets.length)headline=bullets.shift();
  return {headline,bullets,truncated:raw.length>=260};
}
const names={local:'本机',codex:'Codex',claude:'Claude Code',deepseek:'DeepSeek',antigravity:'Antigravity',grokbot:'Grok Bot','model:openai':'OpenAI 模型','model:anthropic':'Anthropic 模型','model:gemini':'Gemini 模型','model:grok':'Grok 模型','model:deepseek':'DeepSeek 模型','model:qwen':'通义千问','model:custom':'自定义模型'};
const menus={bot:'Veeco Bot',agent:'Agent 工作台',office:'像素办公室',workflow:'工作流',skins:'皮肤市场',today:'Veeco Bot',team:'团队配置',schedules:'定时任务',projects:'目标',skills:'Skills',knowledge:'知识库',usage:'用量',debug:'开发者调试',settings:'接入与设置'};
const usageViewState={days:30,line:'',data:null,loading:false};
const usageQuotaState={refreshing:false,refreshingAgent:''};
let todayLineFilter='';
function todayScopeLine(){
  if(!todayLineFilter)return '';
  if(Array.isArray(data?.lines)&&!data.lines.some(l=>l.id===todayLineFilter))return '';
  return todayLineFilter;
}
function isUsageViewVisible(){
  const sec=typeof normalizeSettingsSection==='function'?normalizeSettingsSection(settingsSection):settingsSection;
  return page==='usage'||((settingsOpen||page==='settings')&&sec==='set-sec-usage');
}
let quotaPollTimer=0;
function scheduleQuotaPollIfNeeded(){
  if(quotaPollTimer){clearTimeout(quotaPollTimer);quotaPollTimer=0;}
  if(!data?.agent_quotas?.refreshing)return;
  quotaPollTimer=setTimeout(async()=>{
    quotaPollTimer=0;
    try{
      const q=await api('/api/usage/quotas');
      if(q&&typeof q==='object'&&data){
        data.agent_quotas=q;
        if(typeof syncAllApPickers==='function')syncAllApPickers();
        if(typeof refreshExecCascadePopoverInPlace==='function')refreshExecCascadePopoverInPlace();
        if(isUsageViewVisible())render();
        if(q.refreshing)scheduleQuotaPollIfNeeded();
      }
    }catch(_){}
  },2500);
}
async function refreshAgentQuotas(agentId='',{silent=false}={}){
  const aid=String(agentId||'').trim().toLowerCase();
  if(usageQuotaState.refreshing)return;
  usageQuotaState.refreshing=true;
  usageQuotaState.refreshingAgent=aid;
  if(isUsageViewVisible())render();
  if(typeof refreshExecCascadePopoverInPlace==='function')refreshExecCascadePopoverInPlace();
  try{
    const res=await api('/api/usage/quotas/refresh',aid?{agent:aid}:{});
    if(res&&typeof res==='object'&&data){
      data.agent_quotas=res;
    }
    if(!silent)toast(aid?'已刷新该 Agent 实时额度':'已刷新 Coding Agent 实时额度');
  }catch(err){
    if(!silent)fail(err);
  }finally{
    usageQuotaState.refreshing=false;
    usageQuotaState.refreshingAgent='';
    if(typeof syncAllApPickers==='function')syncAllApPickers();
    if(typeof refreshExecCascadePopoverInPlace==='function')refreshExecCascadePopoverInPlace();
    if(isUsageViewVisible())render();
  }
}
const ctxAgentDockState={threads:{},open:{},sending:'',drafts:{},proposalOv:{}};
async function sendContextualAgentTurn(pageCtx,rawText){
  const ctx=String(pageCtx||'knowledge');
  const text=String(rawText||'').trim();
  if(!text||ctxAgentDockState.sending)return;
  const existing=ctxAgentDockState.threads[ctx];
  const prevThreadSnapshot=existing?{...existing,messages:[...(existing.messages||[])]}:null;
  const curLine=line||'';
  const reuseThread=existing&&existing.id&&String(existing.line||'')===String(curLine||'');
  const optimisticMsg={role:'user',content:text,created:Math.floor(Date.now()/1000)};
  if(reuseThread){
    existing.messages=[...(existing.messages||[]),optimisticMsg];
  }else{
    ctxAgentDockState.threads[ctx]={id:'',line:curLine,title:text.slice(0,24),messages:[optimisticMsg]};
  }
  ctxAgentDockState.drafts[ctx]='';
  ctxAgentDockState.open[ctx]=true;
  ctxAgentDockState.sending=ctx;
  render();
  const scrollDock=()=>{
    const sc=document.getElementById('ctxAgentScroll_'+ctx);
    if(sc)sc.scrollTop=sc.scrollHeight;
  };
  scrollDock();
  try{
    const payload={
      message:text,
      line:curLine,
      page_context:ctx,
      ...(reuseThread?{thread_id:existing.id}:{create_new:true}),
    };
    const res=await api('/api/agent/chat',payload);
    if(res?.thread)ctxAgentDockState.threads[ctx]=res.thread;
    if(res?.state)data=res.state;
  }catch(err){
    if(prevThreadSnapshot)ctxAgentDockState.threads[ctx]=prevThreadSnapshot;
    else delete ctxAgentDockState.threads[ctx];
    ctxAgentDockState.drafts[ctx]=text;
    fail(err);
  }finally{
    ctxAgentDockState.sending='';
    render();
    scrollDock();
  }
}
async function loadUsageSummary(days,lineId){
  const d=Math.max(1,Math.min(365,Number(days||usageViewState.days||30)));
  const l=String(lineId!==undefined?lineId:(usageViewState.line||''));
  usageViewState.days=d;
  usageViewState.line=l;
  usageViewState.loading=true;
  if(isUsageViewVisible())render();
  try{
    const qs=`days=${encodeURIComponent(String(d))}`+(l?`&line=${encodeURIComponent(l)}`:'');
    usageViewState.data=await api('/api/usage/summary?'+qs);
  }catch(err){
    fail(err);
  }finally{
    usageViewState.loading=false;
    if(isUsageViewVisible())render();
    scheduleQuotaPollIfNeeded();
  }
}
names.auto='自动调度';
function enabledModelAgentEntries(){
  const items=Array.isArray(data?.providers?.items)?data.providers.items:[];
  return items.filter(p=>p&&p.ready&&p.worker_enabled);
}
function syncAgentNamesFromState(st){
  const prov=st?.providers;
  if(!prov||typeof prov!=='object')return;
  for(const ca of (Array.isArray(prov.custom_agents)?prov.custom_agents:[])){
    if(ca?.id&&ca?.name)names[ca.id]=ca.name;
  }
  for(const pr of (Array.isArray(prov.routing?.profiles)?prov.routing.profiles:[])){
    if(pr?.id&&pr?.name)names['route:'+pr.id]=pr.name;
  }
  for(const m of (Array.isArray(prov.items)?prov.items:[])){
    if(m?.agent_id&&m?.label)names[m.agent_id]=m.label;
  }
}
const _CLI_FALLBACK_LABELS={
  cursor_agent:'Cursor',hermes:'Hermes',openclaw:'OpenClaw',opencode:'OpenCode',
  pi:'Pi Coding',aider:'Aider',goose:'Goose',amp:'Amp',cline:'Cline',kiro:'Kiro',
  qwen:'Qwen',crush:'Crush',droid:'Factory Droid',copilot:'Copilot',kimi:'Kimi',qoder:'Qoder',
};
function agentDisplayLabel(id){
  const key=String(id||'').trim();
  if(!key)return '';
  const layout=(typeof activeOfficeLayout==='function')?activeOfficeLayout():null;
  const alias=layout?.profiles?.[key]?.alias;
  if(alias&&alias.toLowerCase()!==key.toLowerCase())return alias;
  if(names[key])return names[key];
  if(alias)return alias;
  if(key.startsWith('cli:')){
    const cList=Array.isArray(data?.providers?.custom_agents)?data.providers.custom_agents:[];
    const hit=cList.find(c=>c&&c.id===key);
    if(hit?.name)return hit.name;
    const slug=key.slice(4).toLowerCase();
    if(_CLI_FALLBACK_LABELS[slug])return _CLI_FALLBACK_LABELS[slug];
    return slug.replace(/[_-]+/g,' ').replace(/\b\w/g,ch=>ch.toUpperCase());
  }
  if(key.startsWith('route:')){
    const profs=Array.isArray(data?.providers?.routing?.profiles)?data.providers.routing.profiles:[];
    const hit=profs.find(p=>p&&p.id===key.slice(6));
    if(hit?.name)return hit.name;
  }
  if(key.startsWith('model:')){
    const pid=key.slice(6).split(':')[0];
    const items=Array.isArray(data?.providers?.items)?data.providers.items:[];
    const hit=items.find(p=>p&&p.id===pid);
    if(hit?.label)return hit.label;
    if(names['model:'+pid])return names['model:'+pid];
  }
  return key;
}
const agentPairs=Object.entries(names).filter(([k])=>k!=='local'&&!k.startsWith('model:'));
const root=$('#root'), modal=$('#modal');
let data, page=(typeof isMobileViewport==='function'&&isMobileViewport())?'mhome':'bot', tab='candidates', line='', selected=new Set(), openWorkStreams=new Set(), openStepCmdKeys=new Set(), liveTaskStreams=new Map(), _taskStreamES=null, _taskStreamTid='', _taskStreamRaf=0, _taskStreamLastPaint=0, _streamUserScrolledUp=false, _stateEtag='', _lastRenderedStateEtag='', _lastStateFetchAt=0, _stateStaticCache={}, toastTimer, pollTimer, editingTask=null, canvasTask=null, activeThread=null, sessionTarget=null, sessionTaskDetail=null, sessionTaskLoading='', sessionTab='result', sessionFollowupBusy=false, isChatSending=false, agentChatAbort=null, pinChatBottom=true, draftKey='', pendingArtifactTaskId='', artLibItems=[], artLibRootDir='', artLibScope=null, artLibLoading=false, ctxArtKind='', ovArtKind='', selectedScheduleId='', isLoading=false;
function clearWorkStreamOpen(tid){
  const clean=String(tid||'').trim();
  if(!clean||typeof openWorkStreams==='undefined')return;
  for(const k of [...openWorkStreams]){
    if(k===clean||k.startsWith(clean+':'))openWorkStreams.delete(k);
  }
}
function syncTurnRailForElement(el){
  if(!el||typeof syncTurnRailActive!=='function')return;
  const scrollEl=el.closest?.('#sessionScroll, #chatScroll, .briefing-body');
  const rail=scrollEl?.parentElement?.querySelector?.('.ap-turn-rail');
  if(!scrollEl||!rail)return;
  const run=()=>syncTurnRailActive(scrollEl,rail);
  if(typeof requestAnimationFrame==='function')requestAnimationFrame(run);
  else run();
}
const ctxLineDetailCache=new Map();
const autoAckInFlight=new Set();
const autoAckRecent=new Map();
const notchSeenInFlight=new Set();
const notchSeenRecent=new Map();
let _lastNativeActiveViewKey='';
let _artFetchSeq=0;
const NAV_STATE_KEY='apliot.navState.v1';
const LAST_CHAT_STATE_KEY='apliot.lastChatState.v1';
let navHistory=[], navIdx=-1, navSuppress=false, navStateRestored=false, lastChatView=null;
const _veecoNavTrace=[];
function _recordNavTrace(reason,extra={}){
  try{
    _veecoNavTrace.push({
      at:Date.now(),
      reason:String(reason||''),
      page:typeof page!=='undefined'?page:'',
      sessionId:sessionTarget?.id||'',
      ...(extra&&typeof extra==='object'?extra:{}),
    });
    if(_veecoNavTrace.length>40)_veecoNavTrace.shift();
    if(typeof window!=='undefined')window.__veecoNavTrace=_veecoNavTrace;
  }catch{}
}
if(typeof window!=='undefined'){
  window.__veecoNavTrace=_veecoNavTrace;
  window.__veecoRecordNavTrace=_recordNavTrace;
}
const canNavBack=()=>navIdx>0;
const canNavForward=()=>navIdx>=0&&navIdx<navHistory.length-1;
function resetPageScroll(){
  if(root)root.scrollTop=0;
  window.scrollTo(0,0);
}
function loadPersistedLastChatView(){
  try{
    const v=JSON.parse(localStorage.getItem(LAST_CHAT_STATE_KEY)||'null');
    if(!v||typeof v!=='object')return null;
    if(v.page==='session'&&v.sessionId)return v;
    if(v.page==='agent'&&(v.threadId==='__draft__'||v.threadId))return v;
  }catch{}
  return null;
}
function persistLastChatView(snap){
  if(!snap)return;
  if(snap.page==='session'&&snap.sessionId){
    lastChatView={page:'session',line:snap.line||'',sessionKind:snap.sessionKind||'task',sessionId:snap.sessionId};
  }else if(snap.page==='agent'&&(snap.threadId==='__draft__'||snap.threadId)){
    const chatLine=snap.threadLine!==undefined?snap.threadLine:(snap.line||'');
    lastChatView={
      page:'agent',
      line:chatLine,
      threadId:snap.threadId,
      ...(snap.draftAgent?{draftAgent:snap.draftAgent}:{}),
      ...(snap.draftParams&&Object.keys(snap.draftParams).length?{draftParams:snap.draftParams}:{}),
    };
  }else{
    return;
  }
  try{localStorage.setItem(LAST_CHAT_STATE_KEY,JSON.stringify(lastChatView));}catch{}
}
function clearLastChatViewIfMatches({id='',lineId=''}={}){
  if(!lastChatView)return;
  const hitId=Boolean(id&&(lastChatView.sessionId===id||lastChatView.threadId===id));
  const hitLine=Boolean(lineId&&lastChatView.line===lineId);
  if(!hitId&&!hitLine)return;
  lastChatView=null;
  try{localStorage.removeItem(LAST_CHAT_STATE_KEY);}catch{}
}
function navSnapshot(){
  const sk=page==='session'?(sessionTarget?.kind||''):'';
  const sid=page==='session'?(sessionTarget?.id||''):'';
  const isDraft=Boolean(page==='agent'&&activeThread?.isDraft);
  const tid=page==='agent'?(activeThread?.id||(isDraft?'__draft__':'')):'';
  const draftAgent=isDraft?(activeThread?.execAgent||''):'';
  const draftParams=(isDraft&&typeof compactClientModelParams==='function')?compactClientModelParams(activeThread?.execParams):{};
  const key=[page,line||'',page==='today'?(tab||''):'',sk,sid,tid].join('|');
  return {key,page,line:line||'',...(page==='agent'&&activeThread?{threadLine:activeThread.line||''}:{}),tab:tab||'candidates',sessionKind:sk,sessionId:sid,threadId:tid,...(draftAgent?{draftAgent}:{}),...(Object.keys(draftParams).length?{draftParams}:{})};
}
function persistNavSnapshot(snap){
  if(!snap)return;
  try{localStorage.setItem(NAV_STATE_KEY,JSON.stringify(snap));}catch{}
  persistLastChatView(snap);
}
// Only a reload of this tab may recover the inner route. Cold starts keep the
// existing home-page policy. Never store messages, actions or approval state.
const reloadKey = 'veeco.reloadView.v1';
window.addEventListener('pagehide',()=>{
  try{
    if(!data){sessionStorage.removeItem(reloadKey);return;}
    const snap={...navSnapshot(),peer:activePeerId,sessionTab,settingsOpen,settingsSection,selectedScheduleId};
    if(page==='workflow'&&typeof myWorkflowsState!=='undefined'){
      const {activeId,viewMode,surface}=myWorkflowsState;
      snap.workflow={activeId,viewMode,surface};
    }
    if((page==='bot'||page==='today')&&typeof botReloadView==='function')snap.bot=botReloadView();
    sessionStorage.setItem(reloadKey,JSON.stringify(snap));
  }catch{}
});
function takeReloadView(){
  try{
    const saved=sessionStorage.getItem(reloadKey);
    sessionStorage.removeItem(reloadKey);
    if(!saved||performance.getEntriesByType('navigation')[0]?.type!=='reload')return null;
    const view=JSON.parse(saved);
    if(view?.peer!==activePeerId||!view.page)return null;
    return view;
  }catch{return null;}
}

async function restorePersistedNavState(){
  if(navStateRestored||!data)return;
  navStateRestored=true;
  lastChatView=loadPersistedLastChatView();
  const reload=takeReloadView();
  let snap=reload;
  if(!snap)try{snap=JSON.parse(localStorage.getItem(NAV_STATE_KEY)||'null');}catch{snap=null;}
  if(!snap||typeof snap!=='object')return;
  const isMob=typeof isMobileViewport==='function'&&isMobileViewport();
  const validPages=new Set(['bot','agent','session','office','workflow','skins','today','team','schedules','projects','skills','knowledge','usage','settings','mhome','mdeliveries','mterminal']);
  let nextPage=String(snap.page||'').trim();
  if(!validPages.has(nextPage))return;
  if(nextPage==='projects'||(!reload&&['today','workflow','office','skins'].includes(nextPage)))nextPage='bot';
  if(!reload&&!isMob&&nextPage==='agent')nextPage='bot';
  if(reload){
    if(['process','result'].includes(reload.sessionTab))sessionTab=reload.sessionTab;
    if(nextPage==='schedules')selectedScheduleId=reload.selectedScheduleId||'';
    if(nextPage==='workflow'&&reload.workflow&&typeof myWorkflowsState!=='undefined'){
      const {activeId,viewMode,surface}=reload.workflow;
      if(typeof activeId==='string')myWorkflowsState.activeId=activeId;
      if(['canvas','list','runs'].includes(viewMode))myWorkflowsState.viewMode=viewMode;
      if(surface==='system_hub')myWorkflowsState.surface=surface;
    }
    if(reload.settingsOpen||nextPage==='settings'){
      settingsSection=normalizeSettingsSection(reload.settingsSection);
      settingsOpen=!isMob;
    }
  }
  if(!isMob&&(nextPage==='mhome'||nextPage==='mdeliveries'||nextPage==='mterminal'))nextPage='bot';
  if(snap.line&&(data.lines||[]).some(l=>l.id===snap.line))line=snap.line;
  else if(snap.line==='')line='';
  if(snap.tab)tab=String(snap.tab);
  if(nextPage==='session'&&snap.sessionId){
    const matchTask=(data.tasks||[]).find(x=>x.id===snap.sessionId);
    const matchCand=(data.candidates||[]).find(x=>x.id===snap.sessionId);
    if(matchTask||matchCand){
      const rKind=matchTask?'task':'candidate';
      sessionTarget={kind:rKind,id:snap.sessionId};
      page='session';
      persistLastChatView({page:'session',line:matchTask?.line||matchCand?.line||line||'',sessionKind:rKind,sessionId:snap.sessionId});
      if(rKind==='task'){
        try{sessionTaskDetail=await api('/api/task/'+snap.sessionId);editingTask=sessionTaskDetail;}catch{}
        if(canAutoAckInForeground()&&matchTask?.status==='done'&&!matchTask.acked_at)autoAckDeliveredTask(snap.sessionId);
      }
      if(canAutoAckInForeground())markNotchAttentionSeen([{kind:rKind,id:snap.sessionId}]);
      return;
    }
    nextPage='agent';
  }
  if(nextPage==='agent'){
    page='agent';
    const dLine=(snap.threadLine!==undefined)?((snap.threadLine&&(data.lines||[]).some(l=>l.id===snap.threadLine))?snap.threadLine:''):line;
    if(snap.threadId==='__draft__'){
      sessionTarget=null;
      activeThread=makeDraftThread(dLine,'',{execAgent:snap.draftAgent||'',execParams:snap.draftParams||null});
      persistLastChatView({page:'agent',threadLine:activeThread.line||'',threadId:'__draft__',draftAgent:activeThread.execAgent||'',draftParams:typeof compactClientModelParams==='function'?compactClientModelParams(activeThread.execParams):{}});
    }else if(snap.threadId){
      const exists=(data.agent_threads||[]).some(t=>t.id===snap.threadId);
      if(exists){
        try{
          activeThread=await api('/api/agent/thread/'+snap.threadId);
          sessionTarget={kind:'thread',id:activeThread.id};
          persistLastChatView({page:'agent',threadLine:activeThread.line||'',threadId:activeThread.id});
        }catch{
          sessionTarget=null;
          activeThread=makeDraftThread(line);
        }
      }else{
        sessionTarget=null;
        activeThread=makeDraftThread(line);
      }
    }
    return;
  }
  if(nextPage==='usage'){
    settingsSection='set-sec-usage';
    if(isMob){page='settings';settingsOpen=false;}
    else{page='bot';settingsOpen=true;}
    if(typeof loadUsageSummary==='function')loadUsageSummary(usageViewState.days,usageViewState.line);
    return;
  }
  if(nextPage==='skills'){
    settingsSection='set-sec-skills';
    if(isMob){page='settings';settingsOpen=false;}
    else{page='bot';settingsOpen=true;}
    if(typeof loadSkills==='function')loadSkills(false);
    return;
  }
  if(nextPage==='knowledge'){
    settingsSection='set-sec-knowledge';
    if(isMob){page='settings';settingsOpen=false;}
    else{page='bot';settingsOpen=true;}
    return;
  }
  page=nextPage;
  if(page==='settings'){
    const sec=normalizeSettingsSection?.(settingsSection);
    if(sec==='set-sec-usage'&&typeof loadUsageSummary==='function')loadUsageSummary(usageViewState.days,usageViewState.line);
    if(sec==='set-sec-skills'&&typeof loadSkills==='function')loadSkills(false);
  }
  if(page==='bot'||page==='today'){
    if(reload?.bot&&typeof restoreBotReloadView==='function'){
      try{await restoreBotReloadView(reload.bot);}catch{botState.rightMode='chat';}
    }
    if(typeof ensureBotThread==='function')ensureBotThread(false);
    if(typeof loadBotOverview==='function')loadBotOverview(false);
  }
  if(page==='team'&&typeof loadTeamOverview==='function')loadTeamOverview(false);
  if(page==='debug'&&typeof loadDebugOverview==='function')loadDebugOverview({silent:false});
}
function recordNavSnapshot(){
  if(!data||navSuppress)return;
  const snap=navSnapshot();
  persistNavSnapshot(snap);
  if(navIdx>=0&&navHistory[navIdx]?.key===snap.key)return;
  navHistory=navHistory.slice(0,navIdx+1);
  navHistory.push(snap);
  if(navHistory.length>40)navHistory.shift();
  navIdx=navHistory.length-1;
}
async function navigateHistory(delta){
  const nextIdx=navIdx+delta;
  if(nextIdx<0||nextIdx>=navHistory.length)return;
  flushActiveNewChatDraft();
  const snap=navHistory[nextIdx];
  navIdx=nextIdx;
  navSuppress=true;
  try{
    if(modal.open)close();
    leaveDetail();
    canvasTask=null;
    if(typeof officeState!=='undefined'){
      officeState.theaterOpen=false;
      officeState.fullStage=false;
      if(document.fullscreenElement)document.exitFullscreen().catch(()=>{});
    }
    if(line!==snap.line&&typeof resetOfficeDraftOnOrgSwitch==='function')resetOfficeDraftOnOrgSwitch();
    line=snap.line||'';
    tab=snap.tab||'candidates';
    if(snap.page==='session'&&snap.sessionId){
      const matchTask=data?.tasks?.find(x=>x.id===snap.sessionId);
      const matchCand=data?.candidates?.find(x=>x.id===snap.sessionId);
      const rKind=matchTask?'task':(matchCand?'candidate':(snap.sessionKind||'task'));
      sessionTarget={kind:rKind,id:snap.sessionId};
      page='session';
      if(rKind==='task'&&(!sessionTaskDetail||sessionTaskDetail.id!==snap.sessionId)){
        try{sessionTaskDetail=await api('/api/task/'+snap.sessionId);editingTask=sessionTaskDetail;}catch{}
      }
      if(rKind==='task'&&matchTask?.status==='done'&&!matchTask.acked_at)autoAckDeliveredTask(snap.sessionId);
      markNotchAttentionSeen([{kind:rKind,id:snap.sessionId}]);
    }else if(snap.page==='agent'){
      page='agent';
      if(snap.threadId==='__draft__'){
        sessionTarget=null;
        const dLine=snap.threadLine!==undefined?snap.threadLine:line;
        activeThread=makeDraftThread(dLine,'',{execAgent:snap.draftAgent||'',execParams:snap.draftParams||null});
      }else if(snap.threadId&&activeThread?.id!==snap.threadId){
        try{activeThread=await api('/api/agent/thread/'+snap.threadId);sessionTarget={kind:'thread',id:activeThread.id};}catch{sessionTarget=null;await ensureActiveThread(false,false);if(!activeThread)activeThread=makeDraftThread(line);}
      }else if(!activeThread){
        await ensureActiveThread(false,false);
        if(!activeThread)activeThread=makeDraftThread(line);
      }else if(activeThread.id&&!activeThread.isDraft){
        sessionTarget={kind:'thread',id:activeThread.id};
      }
    }else{
      page=snap.page||'agent';
    }
    render();
    persistNavSnapshot(navSnapshot());
    resetPageScroll();
  }finally{
    navSuppress=false;
  }
}
const lineName=id=>data.lines.find(x=>x.id===id)?.name||id;
const scoped=items=>items.filter(x=>!line||x.line===line);
const linePairs=()=>data.lines.map(x=>[x.id,x.name]);
const time=t=>new Date(t*1000).toLocaleString(globalThis.ApliotI18n?.getLocale?.() || 'zh-CN',{month:'short',day:'numeric',hour:'2-digit',minute:'2-digit'});
let _streamProgrammaticScrollUntil=0;
let _streamProgrammaticTarget=null;
let _streamScrollPinSeq=0;
function _markProgrammaticScroll(ms=140,target=null){
  _streamProgrammaticScrollUntil=Math.max(_streamProgrammaticScrollUntil,Date.now()+ms);
  _streamProgrammaticTarget=target;
}
function cancelSessionBottomPin(){
  _streamScrollPinSeq+=1;
}
function scrollSessionPane(toBottom=true){
  const sc=document.getElementById('sessionScroll');
  if(!sc)return;
  const seq=++_streamScrollPinSeq;
  const initTaskId=String(sc.dataset?.taskId||'');
  const pinBottom=()=>{
    if(seq!==_streamScrollPinSeq||_streamUserScrolledUp)return;
    const cur=document.getElementById('sessionScroll');
    if(!cur||cur!==sc||!cur.isConnected)return;
    if(initTaskId&&String(cur.dataset?.taskId||'')!==initTaskId)return;
    _markProgrammaticScroll(120,{el:cur,toBottom:true});
    cur.scrollTop=cur.scrollHeight;
  };
  if(toBottom){
    _streamUserScrolledUp=false;
    pinBottom();
    if(typeof requestAnimationFrame==='function'){
      requestAnimationFrame(()=>{
        pinBottom();
        requestAnimationFrame(pinBottom);
      });
    }
    const scTop=sc.getBoundingClientRect?.().top||0;
    const imgs=sc.querySelectorAll('img');
    for(const img of imgs){
      if(img.complete)continue;
      if(img.getAttribute('loading')==='lazy'){
        const ir=img.getBoundingClientRect?.();
        if(ir&&ir.bottom<scTop-120)continue;
      }
      img.addEventListener('load',()=>{if(seq===_streamScrollPinSeq&&!_streamUserScrolledUp)pinBottom();},{once:true});
    }
    return;
  }
  const latest=sc.querySelector('[data-cf-latest="1"]');
  const hasHistory=Boolean(sc.querySelector('.turn-history-thread'));
  if(hasHistory&&latest){
    const maxTop=Math.max(0,sc.scrollHeight-sc.clientHeight);
    const latestTop=Math.max(0,latest.offsetTop-16);
    const dest=(sc.scrollHeight-latestTop<=sc.clientHeight)?sc.scrollHeight:Math.min(maxTop,latestTop);
    _markProgrammaticScroll(120,{el:sc,top:dest,toBottom:false});
    sc.scrollTop=dest;
    return;
  }
  _markProgrammaticScroll(120,{el:sc,toBottom:true});
  sc.scrollTop=sc.scrollHeight;
}
function veecoConfirmArchiveWithDaemons(runningDaemons,{onKeepArchive,onStopAllAndArchive}={}){
  const list=Array.isArray(runningDaemons)?runningDaemons.filter(Boolean):[];
  const rowsHtml=list.map(dm=>{
    const bad=dm.health_ok===false;
    const dotCls=bad?'is-unhealthy':'is-running';
    const meta=[dm.pid?`PID ${Number(dm.pid)}`:'',bad?'健康异常':(dm.health_url?'健康':'运行中')].filter(Boolean).join(' · ');
    return `<li class="dm-confirm-item"><span class="bot-daemon-dot ${dotCls}" aria-hidden="true"></span><span class="dm-confirm-label">${esc(dm.label||dm.id)}</span><span class="dm-confirm-meta">${esc(meta)}</span></li>`;
  }).join('');
  show(
    '归档前确认常驻进程',
    `<div class="dm-confirm-body">
      <p>该任务仍有 <strong>${list.length}</strong> 个常驻进程运行中，归档不会停止它们。归档后仍可从任务卡片徽标查看或管理。</p>
      <ul class="dm-confirm-list">${rowsHtml}</ul>
      <div class="dm-confirm-actions">
        <button type="button" class="btn-ghost" id="dmArchiveCancel">取消</button>
        <button type="button" class="btn-secondary" id="dmArchiveKeep">保留进程归档</button>
        <button type="button" class="primary" id="dmArchiveStopAll">停止全部并归档</button>
      </div>
    </div>`,
    {compact:true}
  );
  const busySet=(flag)=>{
    ['dmArchiveCancel','dmArchiveKeep','dmArchiveStopAll'].forEach(id=>{
      const btn=document.getElementById(id);
      if(btn)btn.disabled=flag;
    });
  };
  document.getElementById('dmArchiveCancel')?.addEventListener('click',()=>modal.close());
  document.getElementById('dmArchiveKeep')?.addEventListener('click',async()=>{
    busySet(true);
    try{
      if(typeof onKeepArchive==='function')await onKeepArchive();
      if(modal.open)modal.close();
    }catch(err){
      busySet(false);
      const fb=modal.querySelector('.feedback');
      if(fb)fb.textContent=err?.message||'归档失败';
    }
  });
  document.getElementById('dmArchiveStopAll')?.addEventListener('click',async()=>{
    busySet(true);
    try{
      for(const dm of list){
        if(dm?.id)await api(`/api/daemons/${encodeURIComponent(dm.id)}/stop`,{reason:'stopped_before_archive'});
      }
      if(typeof onStopAllAndArchive==='function')await onStopAllAndArchive();
      if(modal.open)modal.close();
    }catch(err){
      busySet(false);
      const fb=modal.querySelector('.feedback');
      if(fb)fb.textContent=err?.message||'停止进程或归档失败';
    }
  });
}
window.veecoConfirmArchiveWithDaemons=veecoConfirmArchiveWithDaemons;
function veecoConfirmStopDaemons(daemonsList,{title='确认停止常驻进程',onConfirm}={}){
  const list=Array.isArray(daemonsList)?daemonsList.filter(Boolean):[];
  if(!list.length)return;
  const rowsHtml=list.map(dm=>{
    const bad=dm.health_ok===false;
    const dotCls=bad?'is-unhealthy':'is-running';
    const meta=[dm.pid?`PID ${Number(dm.pid)}`:'',bad?'健康异常':'运行中'].filter(Boolean).join(' · ');
    return `<li class="dm-confirm-item"><span class="bot-daemon-dot ${dotCls}" aria-hidden="true"></span><span class="dm-confirm-label">${esc(dm.label||dm.id)}</span><span class="dm-confirm-meta">${esc(meta)}</span></li>`;
  }).join('');
  show(
    title,
    `<div class="dm-confirm-body">
      <p>即将停止以下 <strong>${list.length}</strong> 个常驻后台进程，确认继续吗？</p>
      <ul class="dm-confirm-list">${rowsHtml}</ul>
      <div class="dm-confirm-actions">
        <button type="button" class="btn-ghost" id="dmStopCancel">取消</button>
        <button type="button" class="primary" id="dmStopConfirm">确认停服务</button>
      </div>
    </div>`,
    {compact:true}
  );
  const busySet=(flag)=>{
    ['dmStopCancel','dmStopConfirm'].forEach(id=>{
      const btn=document.getElementById(id);
      if(btn)btn.disabled=flag;
    });
  };
  document.getElementById('dmStopCancel')?.addEventListener('click',()=>modal.close());
  document.getElementById('dmStopConfirm')?.addEventListener('click',async()=>{
    busySet(true);
    try{
      if(typeof onConfirm==='function')await onConfirm();
      if(modal.open)modal.close();
    }catch(err){
      busySet(false);
      const fb=modal.querySelector('.feedback');
      if(fb)fb.textContent=err?.message||'停止失败';
    }
  });
}
window.veecoConfirmStopDaemons=veecoConfirmStopDaemons;
function mergeTaskWithDetail(detail,live){
  if(!detail)return live;
  if(!live)return detail;
  const dRev=Number(detail.revision||0),lRev=Number(live.revision||0);
  const dUpd=Number(detail.updated||0),lUpd=Number(live.updated||0);
  const liveActive=['queued','running','publishing'].includes(live.status);
  const detailActive=['queued','running','publishing'].includes(detail.status);
  const detailNewer=dRev>lRev
    ||(dRev===lRev&&dUpd>lUpd)
    ||(dRev===lRev&&dUpd===lUpd&&liveActive&&!detailActive);
  const merged=detailNewer?{...live,...detail}:{...detail,...live};
  merged.background_activity=live.background_activity;
  merged.background_reports=live.background_reports;
  merged.background_instruction_at=live.background_instruction_at;
  if(live.running_daemons_count!==undefined||detail.running_daemons_count!==undefined){
    merged.running_daemons_count=live.running_daemons_count!==undefined?live.running_daemons_count:detail.running_daemons_count;
    merged.abnormal_daemons_count=live.abnormal_daemons_count!==undefined?live.abnormal_daemons_count:detail.abnormal_daemons_count;
    merged.unhealthy_daemons_count=live.unhealthy_daemons_count!==undefined?live.unhealthy_daemons_count:detail.unhealthy_daemons_count;
    merged.daemons=Array.isArray(live.daemons)?live.daemons:(Array.isArray(detail.daemons)?detail.daemons:undefined);
  }
  if(detailNewer&&live.acked_at&&Number(live.acked_at)>Number(merged.acked_at||0)){
    merged.acked_at=live.acked_at;
  }
  if(detail.todolist&&live.todolist){
    const dVer=Number(detail.todolist.version||0),lVer=Number(live.todolist.version||0);
    const dAt=Number(detail.todolist.updated_at||0),lAt=Number(live.todolist.updated_at||0);
    merged.todolist=(lVer>dVer||(lVer===dVer&&lAt>dAt))?live.todolist:detail.todolist;
  }else if(live.todolist||detail.todolist){
    merged.todolist=live.todolist||detail.todolist;
  }
  return merged;
}
function isTaskDetailStale(detail,live){
  if(!live)return false;
  if(!detail||detail.id!==live.id)return true;
  const dRev=Number(detail.revision||0),lRev=Number(live.revision||0);
  const dUpd=Number(detail.updated||0),lUpd=Number(live.updated||0);
  const liveActive=['queued','running','publishing'].includes(live.status);
  const detailActive=['queued','running','publishing'].includes(detail.status);
  if(dRev>lRev||(dRev===lRev&&dUpd>lUpd)||(dRev===lRev&&dUpd===lUpd&&liveActive&&!detailActive)){
    return false;
  }
  const detailTurns=detail.turns_count!==undefined
    ?Number(detail.turns_count||1)
    :(Array.isArray(detail.turns)?Math.max(detail.turns.filter(x=>x.role==='user').length,1):1);
  return detail.revision!==live.revision
    ||detail.status!==live.status
    ||detail.stage!==live.stage
    ||detail.updated!==live.updated
    ||String(detail.reason||'')!==String(live.reason||'')
    ||String(detail.pending_question?.id||'')!==String(live.pending_question?.id||'')
    ||String(detail.plan?.status||'')!==String(live.plan_status||live.plan?.status||'')
    ||Number(detail.plan?.revision||0)!==Number(live.plan_revision||live.plan?.revision||0)
    ||String(detail.peer_inquiry?.id||'')!==String(live.peer_inquiry?.id||'')
    ||Number(detail.takeover?.blocked_at||0)!==Number(live.takeover?.blocked_at||0)
    ||Number(detail.tries||0)!==Number(live.tries||0)
    ||Number(detail.live_activity?.seq||0)!==Number(live.live_seq||0)
    ||Number(detail.todolist?.version||0)!==Number(live.todolist_version||live.todolist?.version||0)
    ||Number(detail.artifacts?.length||0)!==Number(live.artifacts_count||0)
    ||Number(detail.collab_links?.length||0)!==Number(live.collab_count||0)
    ||detailTurns!==Number(live.turns_count||1);
}
function closeTaskEventStream(opts={}){
  if(_taskStreamRaf){cancelAnimationFrame(_taskStreamRaf);_taskStreamRaf=0;}
  if(_taskStreamTid){
    const prevSt=liveTaskStreams.get(_taskStreamTid);
    if(prevSt?._toolEndTimer){clearTimeout(prevSt._toolEndTimer);prevSt._toolEndTimer=0;}
    if(prevSt)prevSt._toolEndHoldUntil=0;
  }
  if(_taskStreamES){
    try{_taskStreamES.close();}catch{}
    _taskStreamES=null;
  }
  _taskStreamTid='';
  if(!opts?.preserveScrollIntent)_streamUserScrolledUp=false;
}
function _liveBlocksSig(st){
  const blks=Array.isArray(st?.blocks)?st.blocks:[];
  if(!blks.length)return '';
  return blks.map(b=>{
    if(b.type!=='tool_group')return `${b.type}:${(b.text||'').length}:${b.role||''}`;
    const tools=Array.isArray(b.tools)?b.tools:[];
    const active=[...tools].reverse().find(t=>t?.status==='running')||tools[tools.length-1]||null;
    const aSig=active?`${active.status||''}:${active.name||''}:${active.kind||''}:${(active.label||active.cmd||active.path||'').slice(0,48)}`:'';
    return `tg:${b.status||''}:${b.summary||''}:${tools.length}:${aSig}`;
  }).join('|');
}
function _patchStreamDraftTarget(draftEl,scEl,tid,fullTxt,st){
  if(!draftEl||draftEl.dataset.streamTid!==tid)return;
  const visibleTxt=fullTxt.slice(0,st.shownLen);
  const blks=Array.isArray(st?.blocks)?st.blocks:[];
  const hasToolBlocks=Boolean(blks.some(b=>b.type==='tool_group'));
  const hasLiveStream=Boolean(visibleTxt.trim()||hasToolBlocks);
  const blkSig=_liveBlocksSig(st);
  const holdTailBit=(st?._toolEndHoldUntil&&Date.now()<Number(st._toolEndHoldUntil))?1:0;
  const renderKey=`${st.shownLen}#${st?._textClosed?1:0}#${holdTailBit}#${st?.statusLine||''}#${st?.thinkingHint||''}#${blkSig}`;
  const siblingWork=draftEl.parentElement?.querySelector?.('.cf-work-stream');
  if(siblingWork)siblingWork.classList.toggle('has-interleaved-live',hasLiveStream);
  if(visibleTxt||hasToolBlocks){
    if(draftEl.dataset.renderedKey!==renderKey){
      // Measure whether viewport is pinned near bottom BEFORE injecting new stream DOM
      // (otherwise a large SSE snapshot/block immediately expands scrollHeight > 140px and breaks auto-follow).
      const wasNearBottom=Boolean(scEl&&(scEl.scrollHeight-scEl.scrollTop-scEl.clientHeight)<140);
      const shouldPin=Boolean(scEl&&!_streamUserScrolledUp&&(wasNearBottom||st._forcePinOnce));
      draftEl.dataset.renderedKey=renderKey;
      draftEl.dataset.renderedLen=String(st.shownLen);
      draftEl.classList.remove('is-empty');
      draftEl.classList.toggle('is-interleaved',hasToolBlocks);
      const flow=draftEl.dataset.flow||'quick';
      const sinceTs=Number(draftEl.dataset.liveSince||0);
      const alias=String(draftEl.dataset.liveAlias||'');
      if(typeof patchLiveInterleavedStreamDom==='function'){
        patchLiveInterleavedStreamDom(draftEl,tid,flow,st,{isLive:true,startedAt:sinceTs,alias});
      }else if(typeof renderLiveInterleavedStreamHtml==='function'){
        draftEl.innerHTML=renderLiveInterleavedStreamHtml(tid,flow,st,{isLive:true,startedAt:sinceTs,alias});
      }else{
        const rendered=typeof renderOfficeRichText==='function'?renderOfficeRichText(flow,visibleTxt):`<p>${esc(visibleTxt)}</p>`;
        draftEl.innerHTML=`<div class="a2ui-prose-seg reading">${rendered}</div>`;
      }
      if(shouldPin){
        st._forcePinOnce=false;
        const pinSeq=_streamScrollPinSeq;
        const pinNow=()=>{
          if(pinSeq!==_streamScrollPinSeq||!scEl||!scEl.isConnected||_streamUserScrolledUp)return;
          _markProgrammaticScroll(120,{el:scEl,toBottom:true});
          scEl.scrollTop=scEl.scrollHeight;
        };
        pinNow();
        if(typeof requestAnimationFrame==='function'){
          requestAnimationFrame(pinNow);
        }
        for(const img of draftEl.querySelectorAll('img')){
          if(!img.complete)img.addEventListener('load',pinNow,{once:true});
        }
      }
    }
  }else{
    draftEl.dataset.renderedKey='0';
    draftEl.dataset.renderedLen='0';
    draftEl.classList.add('is-empty');
    draftEl.classList.remove('is-interleaved');
    draftEl.innerHTML='';
  }
}
function _advanceStreamShownLen(fullTxt,curLen){
  const gap=fullTxt.length-curLen;
  if(gap<=0)return curLen;
  const step=gap<=18?gap:(gap<=120?Math.max(6,Math.ceil(gap*0.28)):Math.ceil(gap*0.42));
  let nextLen=Math.min(fullTxt.length,curLen+step);
  if(nextLen>=fullTxt.length)return fullTxt.length;
  // Never slice inside an already-complete inline token ([label](url), `code`, **bold**) present in fullTxt.
  const lineStart=fullTxt.lastIndexOf('\n',Math.max(0,nextLen-1))+1;
  const lineEndIdx=fullTxt.indexOf('\n',nextLen);
  const lineEnd=lineEndIdx>=0?lineEndIdx:fullTxt.length;
  const curLinePrefix=fullTxt.slice(lineStart,nextLen);
  // 1) Inside [label](url...) where closing ')' already exists on this line
  const openLinkM=curLinePrefix.match(/!?\[[^\]\n]+\]\([^)\n]*$/);
  if(openLinkM){
    const closeParen=fullTxt.indexOf(')',nextLen);
    if(closeParen>=0&&closeParen<=lineEnd&&(closeParen-nextLen)<=220){
      return closeParen+1;
    }
  }
  // 2) Inside unclosed `code` where matching closing backticks already exist on this line
  const tickRe=/`+/g;
  let openTick=null,tm;
  while((tm=tickRe.exec(curLinePrefix))!==null){
    if(!openTick)openTick={idx:tm.index,len:tm[0].length};
    else if(tm[0].length===openTick.len)openTick=null;
  }
  if(openTick){
    const closer='`'.repeat(openTick.len);
    const closeTick=fullTxt.indexOf(closer,nextLen);
    if(closeTick>=0&&closeTick<=lineEnd&&(closeTick-nextLen)<=120){
      return closeTick+openTick.len;
    }
  }
  // 3) Inside unclosed **bold** where closing '**' already exists on this line
  const boldCount=(curLinePrefix.replace(/`+[^`]*`+/g,'').match(/\*\*/g)||[]).length;
  if(boldCount%2===1){
    const closeBold=fullTxt.indexOf('**',nextLen);
    if(closeBold>=0&&closeBold<=lineEnd&&(closeBold-nextLen)<=64){
      return closeBold+2;
    }
  }
  return nextLen;
}
function patchLiveTaskStreamDom(tid){
  const st=liveTaskStreams.get(tid);
  if(!st)return false;
  const fullTxt=String(st.text||'');
  if(typeof st.shownLen!=='number'||st.shownLen>fullTxt.length)st.shownLen=fullTxt.length;
  const gap=fullTxt.length-st.shownLen;
  if(gap>0){
    st.shownLen=_advanceStreamShownLen(fullTxt,st.shownLen);
  }
  _patchStreamDraftTarget(document.getElementById('sessionLiveDraft'),document.getElementById('sessionScroll'),tid,fullTxt,st);
  _patchStreamDraftTarget(document.getElementById('officeBriefingLiveDraft'),document.querySelector('#officeBriefingBubble .briefing-body'),tid,fullTxt,st);
  st._lastRenderedLen=st.shownLen;

  const tObj=data?.tasks?.find(x=>x.id===tid)||null;
  const detObj=(sessionTaskDetail&&sessionTaskDetail.id===tid)?sessionTaskDetail:((typeof officeState!=='undefined'&&officeState.taskDetail?.id===tid)?officeState.taskDetail:null);
  let latestStepsInfo=null;
  const stepsHosts=document.querySelectorAll(`.cf-work-steps-host[data-steps-tid="${CSS.escape(tid)}"]`);
  if(stepsHosts.length&&typeof buildWorkSteps==='function'&&typeof renderWorkStepsHtml==='function'){
    const info=buildWorkSteps(tObj||{status:'running'},detObj,st);
    latestStepsInfo=info;
    const sig=JSON.stringify([info.steps.map(x=>[x.verb,x.target,x.status,x.range,x.count,x.added||0,x.removed||0,(x.output||'').length]),info.isThinking]);
    for(const stepsHost of stepsHosts){
      if(stepsHost.dataset.stepsSig!==sig){
        stepsHost.dataset.stepsSig=sig;
        stepsHost.innerHTML=renderWorkStepsHtml(info,tObj||{status:'running'});
        const listEl=stepsHost.querySelector('.cf-step-list');
        if(listEl)listEl.scrollTop=listEl.scrollHeight;
      }
    }
    const rawStatus=String(st.statusLine||'').trim();
    const parsedStatus=(rawStatus&&typeof parseWorkStepEntry==='function')?parseWorkStepEntry(rawStatus):null;
    const safeStatus=parsedStatus
      ?(!parsedStatus.isThinkingProse
        ?(parsedStatus.verb?`${parsedStatus.verb} ${parsedStatus.target}`:parsedStatus.target)
        :(parsedStatus.thinkingHeadline||''))
      :'';
    const subLiveLine=info.activeHeadline||info.thinkingHeadline||safeStatus||'';
    if(!fullTxt.trim()){
      for(const btnEl of document.querySelectorAll('.session-stream .cf-work-live-line, #officeBriefingBubble .cf-work-live-line')){
        if(btnEl.hidden)btnEl.hidden=false;
      }
      if(subLiveLine){
        for(const liveEl of document.querySelectorAll('.session-stream .cf-work-live-text, #officeBriefingBubble .cf-work-live-text')){
          if(liveEl.textContent!==subLiveLine)liveEl.textContent=subLiveLine;
        }
      }
    }
  }
  if(fullTxt.trim()){
    for(const btnEl of document.querySelectorAll('.session-stream .cf-work-live-line, #officeBriefingBubble .cf-work-live-line')){
      btnEl.hidden=true;
    }
  }
  for(const titleEl of document.querySelectorAll(`.cf-work-title[data-work-title-tid="${CSS.escape(tid)}"]`)){
    if(typeof resolveLiveWorkTitle==='function'&&(!tObj||tObj.status==='running')){
      const nextTitle=resolveLiveWorkTitle(titleEl.dataset.workAlias||'Agent',{
        isVerify:titleEl.dataset.workVerify==='1',
        isQuickFlow:titleEl.dataset.workQuick==='1',
        stepsInfo:latestStepsInfo,
        streamSnap:st,
        rawRealLive:st.statusLine||'',
      });
      if(nextTitle&&titleEl.textContent!==nextTitle)titleEl.textContent=nextTitle;
    }
  }
  return st.shownLen<fullTxt.length;
}
function scheduleLiveStreamPatch(tid){
  if(_taskStreamRaf)return;
  const tick=(nowTs)=>{
    _taskStreamRaf=0;
    // Throttle full markdown re-parse to ~15Hz (65ms) to keep typing/scrolling silky smooth.
    if(_taskStreamLastPaint&&(nowTs-_taskStreamLastPaint)<65){
      _taskStreamRaf=requestAnimationFrame(tick);
      return;
    }
    _taskStreamLastPaint=nowTs;
    const more=patchLiveTaskStreamDom(tid);
    if(more)_taskStreamRaf=requestAnimationFrame(tick);
  };
  _taskStreamRaf=requestAnimationFrame(tick);
}
function syncTaskEventStream(){
  if(typeof EventSource==='undefined'){closeTaskEventStream();return;}
  let targetTid='';
  if(page==='session'&&sessionTarget?.kind==='task'&&sessionTarget.id){
    const tObj=data?.tasks?.find(x=>x.id===sessionTarget.id);
    if(tObj&&['queued','running','publishing'].includes(tObj.status))targetTid=tObj.id;
  }else if((page==='bot'||page==='today')&&typeof getBotEmbeddedTaskId==='function'){
    const embTid=getBotEmbeddedTaskId();
    if(embTid){
      const tObj=data?.tasks?.find(x=>x.id===embTid);
      if(tObj&&['queued','running','publishing'].includes(tObj.status))targetTid=tObj.id;
    }
  }else if(page==='office'&&typeof officeState!=='undefined'&&officeState.briefingTaskId){
    const tObj=data?.tasks?.find(x=>x.id===officeState.briefingTaskId);
    if(tObj&&['queued','running','publishing'].includes(tObj.status))targetTid=tObj.id;
  }
  if(!targetTid){
    if(_taskStreamES){
      const curSc=document.getElementById('sessionScroll');
      const keepIntent=Boolean(curSc&&_taskStreamTid&&String(curSc.dataset?.taskId||'')===String(_taskStreamTid));
      closeTaskEventStream({preserveScrollIntent:keepIntent});
    }
    return;
  }
  if(_taskStreamTid===targetTid&&_taskStreamES&&_taskStreamES.readyState!==2)return;
  const prevStreamTid=_taskStreamTid;
  const curScForStream=document.getElementById('sessionScroll');
  const curScSameTask=Boolean(curScForStream&&String(curScForStream.dataset?.taskId||'')===String(targetTid));
  const curScScrolledUp=Boolean(curScSameTask&&(curScForStream.scrollHeight-curScForStream.scrollTop-curScForStream.clientHeight)>32);
  const preserveScroll=Boolean(prevStreamTid===targetTid||curScSameTask);
  closeTaskEventStream({preserveScrollIntent:preserveScroll});
  _taskStreamTid=targetTid;
  if(!preserveScroll)_streamUserScrolledUp=false;
  else if(curScScrolledUp)_streamUserScrolledUp=true;
  if(!liveTaskStreams.has(targetTid)){
    liveTaskStreams.set(targetTid,typeof a2uiResetClientStreamState==='function'?a2uiResetClientStreamState():{text:'',shownLen:0,_lastRenderedLen:-1,thinking:'',tools:[],blocks:[],statusLine:'',phase:'',runner:''});
  }
  const streamUrl=typeof peerApiPath==='function'?peerApiPath('/api/task/'+encodeURIComponent(targetTid)+'/stream'):('/api/task/'+encodeURIComponent(targetTid)+'/stream');
  const es=new EventSource(streamUrl);
  _taskStreamES=es;
  const ensureState=()=>{
    let st=liveTaskStreams.get(targetTid);
    if(!st){st=typeof a2uiResetClientStreamState==='function'?a2uiResetClientStreamState():{text:'',shownLen:0,_lastRenderedLen:-1,thinking:'',tools:[],blocks:[],statusLine:'',phase:'',runner:''};liveTaskStreams.set(targetTid,st);}
    return st;
  };
  es.addEventListener('snapshot',ev=>{
    try{
      const d=JSON.parse(ev.data||'{}');
      const st=ensureState();
      st.text=String(d.text||'');
      st.shownLen=st.text.length;
      st._lastRenderedLen=-1;
      st.thinking=String(d.thinking||'');
      st._thinkingBaseLen=0;
      st.thinkingHint=typeof a2uiExtractThinkingSummary==='function'?a2uiExtractThinkingSummary(st.thinking):'';
      st.tools=Array.isArray(d.tools)?d.tools:[];
      st.blocks=Array.isArray(d.blocks)?d.blocks:[];
      const lastBlk=st.blocks.length?st.blocks[st.blocks.length-1]:null;
      st._textClosed=Boolean(d.text_closed||(lastBlk&&(lastBlk.type!=='text'||lastBlk.role==='commentary')));
      const rawSnapStatus=String(d.status_line||'');
      const snapHasRunning=st.tools.some(x=>x&&x.status==='running');
      const lastDoneTool=!snapHasRunning&&st.tools.length?st.tools[st.tools.length-1]:null;
      const isStaleToolStatus=Boolean(
        !snapHasRunning
        && rawSnapStatus
        && (
          (lastDoneTool&&(rawSnapStatus===String(lastDoneTool.label||'')||rawSnapStatus===String(lastDoneTool.name||'')))
          || st.thinkingHint
        )
      );
      st.statusLine=isStaleToolStatus?'':(typeof a2uiSanitizeLiveStatus==='function'?a2uiSanitizeLiveStatus(rawSnapStatus,''):rawSnapStatus);
      st._toolEndHoldUntil=0;
      if(st._toolEndTimer){clearTimeout(st._toolEndTimer);st._toolEndTimer=0;}
      st.phase=String(d.phase||'');
      st.runner=String(d.runner||'');
      if(!_streamUserScrolledUp)st._forcePinOnce=true;
      scheduleLiveStreamPatch(targetTid);
    }catch{}
  });
  es.addEventListener('stage_start',ev=>{
    try{
      const d=JSON.parse(ev.data||'{}');
      const prevSt=liveTaskStreams.get(targetTid);
      if(prevSt?._toolEndTimer){clearTimeout(prevSt._toolEndTimer);prevSt._toolEndTimer=0;}
      liveTaskStreams.set(targetTid,typeof a2uiResetClientStreamState==='function'?a2uiResetClientStreamState(d.phase,d.runner):{text:'',shownLen:0,_lastRenderedLen:-1,thinking:'',tools:[],blocks:[],statusLine:'',phase:String(d.phase||''),runner:String(d.runner||'')});
      scheduleLiveStreamPatch(targetTid);
      if(typeof refreshBotMatterDetailIfActive==='function')refreshBotMatterDetailIfActive(targetTid,{quiet:true,refreshWorkspace:true});
    }catch{}
  });
  es.addEventListener('text_delta',ev=>{
    try{
      const d=JSON.parse(ev.data||'{}');
      if(d.delta){
        const st=ensureState();
        st._toolEndHoldUntil=0;
        if(st._toolEndTimer){clearTimeout(st._toolEndTimer);st._toolEndTimer=0;}
        if(typeof a2uiApplyTextDelta==='function')a2uiApplyTextDelta(st,d.delta);
        else st.text+=String(d.delta);
        if(!st.statusLine)st.statusLine='正在实时生成回复…';
        scheduleLiveStreamPatch(targetTid);
      }
    }catch{}
  });
  es.addEventListener('segment_break',()=>{
    const st=ensureState();
    if(typeof a2uiApplySegmentBreak==='function')a2uiApplySegmentBreak(st);
    scheduleLiveStreamPatch(targetTid);
  });
  es.addEventListener('text_reset',()=>{
    const st=ensureState();
    st.text='';
    st.shownLen=0;
    st._lastRenderedLen=-1;
    if(typeof a2uiApplySegmentBreak==='function')a2uiApplySegmentBreak(st);
    scheduleLiveStreamPatch(targetTid);
  });
  es.addEventListener('thinking_delta',ev=>{
    try{
      const d=JSON.parse(ev.data||'{}');
      if(d.delta){
        const st=ensureState();
        st._toolEndHoldUntil=0;
        if(st._toolEndTimer){clearTimeout(st._toolEndTimer);st._toolEndTimer=0;}
        st.thinking+=String(d.delta);
        const recentTh=st.thinking.slice(Number(st._thinkingBaseLen||0));
        const hint=typeof a2uiExtractThinkingSummary==='function'?a2uiExtractThinkingSummary(recentTh):'';
        if(hint)st.thinkingHint=hint;
        const lines=recentTh.split('\n').map(x=>x.trim()).filter(Boolean);
        const lastLn=lines.length?lines[lines.length-1]:'';
        const anyRunning=Array.isArray(st.tools)&&st.tools.some(x=>x.status==='running');
        const hasAnyTools=Boolean((Array.isArray(st.tools)&&st.tools.length)||(Array.isArray(st.blocks)&&st.blocks.some(b=>b.type==='tool_group')));
        if(!anyRunning){
          if(lastLn.startsWith('**')&&lastLn.endsWith('**')&&lastLn.length<=96){
            st.statusLine=lastLn.replace(/^\*+|\*+$/g,'').trim();
          }else if(hint&&!hasAnyTools){
            st.statusLine=hint;
          }else if(!st.statusLine&&!hasAnyTools){
            st.statusLine='思考中…';
          }
        }
        scheduleLiveStreamPatch(targetTid);
      }
    }catch{}
  });
  const _mergeToolMeta=(dst,src)=>{
    for(const k of ['cmd','cwd','output','path','range']){if(src[k])dst[k]=String(src[k]);}
    if(Number(src.added)>0)dst.added=Number(src.added);
    if(Number(src.removed)>0)dst.removed=Number(src.removed);
  };
  es.addEventListener('tool_start',ev=>{
    try{
      const d=JSON.parse(ev.data||'{}');
      const st=ensureState();
      st._toolEndHoldUntil=0;
      if(st._toolEndTimer){clearTimeout(st._toolEndTimer);st._toolEndTimer=0;}
      st._thinkingBaseLen=String(st.thinking||'').length;
      st.thinkingHint='';
      const cid=String(d.call_id||'');
      const name=String(d.name||'');
      const label=String(d.label||name||'');
      const kind=String(d.kind||'');
      if(label){
        let hit=null;
        if(cid)hit=st.tools.find(x=>x.call_id&&x.call_id===cid);
        if(hit){hit.label=label;hit.status='running';if(kind)hit.kind=kind;_mergeToolMeta(hit,d);}
        else{const item={call_id:cid,name,kind,label,status:'running'};_mergeToolMeta(item,d);st.tools.push(item);if(st.tools.length>40)st.tools.splice(0,st.tools.length-40);}
        const humanized=typeof a2uiHumanizeTool==='function'?a2uiHumanizeTool({...d,label,name,kind,status:'running'}):null;
        const nextLine=humanized?(humanized.verb?`正在${humanized.verb} ${humanized.target}`:humanized.target):label;
        st.statusLine=typeof a2uiSanitizeLiveStatus==='function'?a2uiSanitizeLiveStatus(nextLine,'正在处理任务步骤'):nextLine.slice(0,80);
      }
      if(typeof a2uiApplyToolEvent==='function')a2uiApplyToolEvent(st,d,false);
      scheduleLiveStreamPatch(targetTid);
    }catch{}
  });
  es.addEventListener('tool_end',ev=>{
    try{
      const d=JSON.parse(ev.data||'{}');
      const st=ensureState();
      const cid=String(d.call_id||'');
      const name=String(d.name||'');
      const label=String(d.label||name||'');
      const kind=String(d.kind||'');
      const nextStatus=d.ok===false?'error':'ok';
      let updated=false;
      if(cid){
        for(let i=st.tools.length-1;i>=0;i--){
          if(st.tools[i].call_id&&st.tools[i].call_id===cid){
            st.tools[i].status=nextStatus;
            if(label)st.tools[i].label=label;
            _mergeToolMeta(st.tools[i],d);
            updated=true;break;
          }
        }
      }
      if(!updated){
        for(let i=st.tools.length-1;i>=0;i--){
          if(st.tools[i].status==='running'&&(!name||st.tools[i].name===name)){
            st.tools[i].status=nextStatus;
            if(label)st.tools[i].label=label;
            _mergeToolMeta(st.tools[i],d);
            updated=true;break;
          }
        }
      }
      if(!updated&&label){
        const item={call_id:cid,name,kind,label,status:nextStatus};
        _mergeToolMeta(item,d);
        st.tools.push(item);
        if(st.tools.length>40)st.tools.splice(0,st.tools.length-40);
      }
      if(typeof a2uiApplyToolEvent==='function')a2uiApplyToolEvent(st,d,true);
      const anyRunning=st.tools.some(x=>x.status==='running');
      if(!anyRunning){
        // Clear finished tool status so stale "已完成: ..." never echoes in the active live tail,
        // and briefly hold mounting the tail row so back-to-back tool calls do not bounce vertically.
        st.statusLine='';
        st._toolEndHoldUntil=Date.now()+420;
        if(st._toolEndTimer)clearTimeout(st._toolEndTimer);
        st._toolEndTimer=setTimeout(()=>{
          st._toolEndTimer=0;
          st._toolEndHoldUntil=0;
          scheduleLiveStreamPatch(targetTid);
        },430);
      }
      scheduleLiveStreamPatch(targetTid);
    }catch{}
  });
  es.addEventListener('a2ui_block',ev=>{
    try{
      const d=JSON.parse(ev.data||'{}');
      const st=ensureState();
      if(!Array.isArray(st.blocks))st.blocks=[];
      st._textClosed=true;
      st.blocks.push(d);
      scheduleLiveStreamPatch(targetTid);
    }catch{}
  });
  es.addEventListener('status',ev=>{
    try{
      const d=JSON.parse(ev.data||'{}');
      const st=ensureState();
      const ln=String(d.line||d.current||'').trim();
      const clean=typeof a2uiSanitizeLiveStatus==='function'?a2uiSanitizeLiveStatus(ln,''):ln.slice(0,80);
      if(clean){
        st.statusLine=clean;
        st._toolEndHoldUntil=0;
        if(st._toolEndTimer){clearTimeout(st._toolEndTimer);st._toolEndTimer=0;}
      }
      scheduleLiveStreamPatch(targetTid);
    }catch{}
  });
  es.addEventListener('stage_done',()=>{
    refresh(true,{forceRender:true});
  });
  es.addEventListener('done',()=>{
    // Keep liveTaskStreams text until final delivery loads in refresh() to prevent live-to-done blank flicker.
    const curSt=liveTaskStreams.get(targetTid);
    if(curSt)curSt._finishing=true;
    if(typeof A2UI_COLLAPSED_LIVE_TAILS!=='undefined')A2UI_COLLAPSED_LIVE_TAILS.delete(`live-tail:${targetTid}`);
    closeTaskEventStream();
    refresh(true,{forceRender:true}).finally(()=>{
      if(isLoading||_refreshPending)return;
      const stAfter=liveTaskStreams.get(targetTid);
      const tAfter=data?.tasks?.find(x=>x.id===targetTid);
      if(stAfter&&stAfter._finishing){
        if(tAfter&&['queued','running','publishing'].includes(tAfter.status)){
          liveTaskStreams.set(targetTid,{text:'',shownLen:0,_lastRenderedLen:-1,thinking:'',tools:[],blocks:[],statusLine:'',phase:'',runner:''});
        }else{
          liveTaskStreams.delete(targetTid);
        }
      }
      if(liveTaskStreams.size>16){
        const activeIds=new Set((data?.tasks||[]).filter(t=>!t.archived_at&&['queued','running','publishing'].includes(t.status)).map(t=>t.id));
        for(const k of liveTaskStreams.keys()){
          if(!activeIds.has(k))liveTaskStreams.delete(k);
          if(liveTaskStreams.size<=16)break;
        }
        while(liveTaskStreams.size>16){
          const firstKey=liveTaskStreams.keys().next().value;
          if(firstKey===undefined)break;
          liveTaskStreams.delete(firstKey);
        }
      }
    });
  });
  es.addEventListener('error',()=>{
    if(es.readyState===2&&_taskStreamES===es){
      _taskStreamES=null;
      _taskStreamTid='';
    }
  });
}
let _initialNativeNotchSynced=false;
function syncInitialNativeNotchState(st){
  if(_initialNativeNotchSynced||!st?.notch_pet||typeof window==='undefined')return;
  const native=window.apliotNative;
  if(!native)return;
  _initialNativeNotchSynced=true;
  const enabled=st.notch_pet.enabled!==false;
  const autoExpand=st.notch_pet.auto_expand!==false;
  if(typeof native.setNotchConfig==='function'){
    native.setNotchConfig({enabled,auto_expand:autoExpand,syncBackend:false}).catch(()=>{});
  }else if(typeof native.setNotchPet==='function'){
    native.setNotchPet(enabled).catch(()=>{});
  }
}
function notifyNativeNotchRefresh(){
  try{
    if(typeof window!=='undefined'&&typeof window.apliotNative?.refreshNotch==='function'){
      window.apliotNative.refreshNotch().catch(()=>{});
    }
  }catch{}
}
function applyOptimisticAcks(state){
  if(!state||!Array.isArray(state.tasks)||!autoAckRecent.size)return;
  const nowMs=Date.now();
  for(const [tid,rec] of autoAckRecent.entries()){
    if(!rec||(nowMs-rec.at>15000&&!autoAckInFlight.has(tid))){
      autoAckRecent.delete(tid);
      continue;
    }
    const t=state.tasks.find(x=>x.id===tid);
    if(!t)continue;
    if(t.status!=='done'){
      if(!autoAckInFlight.has(tid))autoAckRecent.delete(tid);
      continue;
    }
    if(t.acked_at){
      if(!autoAckInFlight.has(tid))autoAckRecent.delete(tid);
      continue;
    }
    const sameDelivery=Number(t.revision||0)===rec.rev&&Number(t.delivered_at||0)===rec.deliveredAt;
    if(sameDelivery)t.acked_at=rec.ts;
    else if(!autoAckInFlight.has(tid))autoAckRecent.delete(tid);
  }
}
function canAutoAckInForeground(){
  if(typeof document==='undefined')return true;
  if(document.hidden)return false;
  if(typeof document.hasFocus==='function'&&!document.hasFocus())return false;
  return true;
}
function activeViewedTaskId(){
  if(modal.open)return '';
  if(detailId)return detailId;
  if(canvasTask?.id)return canvasTask.id;
  if(page==='session'&&sessionTarget?.kind==='task'&&sessionTarget.id)return sessionTarget.id;
  if((page==='bot'||page==='today')&&typeof getBotEmbeddedTaskId==='function'){
    const embTid=getBotEmbeddedTaskId();
    if(embTid)return embTid;
  }
  if(page==='office'&&typeof officeState!=='undefined'){
    if(officeState.briefingTaskId)return officeState.briefingTaskId;
    if((officeState.theaterOpen||officeState.floatDrawerOpen)&&['task','done'].includes(officeState.selected?.kind)&&officeState.selected?.id){
      return officeState.selected.id;
    }
  }
  return '';
}
function activeViewedNotchItems(){
  if(modal.open)return [];
  const out=[];
  const push=(kind,id)=>{
    const k=String(kind||'task').trim();
    const v=String(id||'').trim();
    if(v&&!out.some(x=>x.kind===k&&x.id===v))out.push({kind:k,id:v});
  };
  if(detailId)push('task',detailId);
  if(canvasTask?.id)push('task',canvasTask.id);
  if(page==='session'&&sessionTarget?.id){
    push(sessionTarget.kind==='candidate'?'candidate':'task',sessionTarget.id);
  }
  if(page==='bot'||page==='today'){
    if(typeof getBotEmbeddedTaskId==='function'){
      const embTid=getBotEmbeddedTaskId();
      if(embTid)push('task',embTid);
    }
    if(typeof botState!=='undefined'&&botState.rightMode==='task'&&botState.selectedTaskKind==='candidate'&&botState.selectedTaskId){
      push('candidate',botState.selectedTaskId);
    }
  }
  if(page==='office'&&typeof officeState!=='undefined'){
    if(officeState.briefingTaskId)push('task',officeState.briefingTaskId);
    if((officeState.theaterOpen||officeState.floatDrawerOpen)&&officeState.selected?.id){
      const sk=officeState.selected.kind;
      if(['task','done'].includes(sk))push('task',officeState.selected.id);
      else if(['candidate','candidates'].includes(sk))push('candidate',officeState.selected.id);
    }
  }
  if(page==='workflow'&&typeof myWorkflowsState!=='undefined'&&myWorkflowsState?.selectedWorkflowId){
    const wfId=String(myWorkflowsState.selectedWorkflowId);
    for(const g of (data?.pending_workflow_gates||[])){
      if(g&&String(g.workflow_id||'')===wfId&&g.run_id){
        push('workflow_gate',`${wfId}:${g.run_id}`);
      }
    }
  }
  return out;
}
function syncNativeActiveView(){
  try{
    if(typeof window==='undefined'||typeof window.apliotNative?.setActiveView!=='function')return;
    const focused=canAutoAckInForeground();
    const items=activeViewedNotchItems();
    const key=`${focused?1:0}|${items.map(x=>`${x.kind}:${x.id}`).join(',')}`;
    if(key===_lastNativeActiveViewKey)return;
    _lastNativeActiveViewKey=key;
    window.apliotNative.setActiveView({focused,items}).catch(()=>{});
  }catch{}
}
function _clientAttentionSig(kind,id){
  if(!data)return '';
  if(kind==='task'){
    const t=(data.tasks||[]).find(x=>x&&x.id===id);
    if(!t||t.archived_at)return '';
    const rsn=String(t.reason||'').trim();
    const isAttn=t.status==='blocked'||(t.status==='waiting'&&(rsn==='plan_confirm'||rsn==='agent_question'));
    if(!isAttn)return '';
    return `${t.status}:${Number(t.revision||0)}:${Number(t.updated||0)}:${rsn.slice(0,80)}`;
  }
  if(kind==='candidate'){
    const c=(data.candidates||[]).find(x=>x&&x.id===id);
    if(!c||c.archived_at||(c.status&&c.status!=='pending'))return '';
    return `pending:${Number(c.version||1)}:${Number(c.created||0)}`;
  }
  if(kind==='workflow_gate'){
    const g=(data.pending_workflow_gates||[]).find(x=>x&&`${x.workflow_id||''}:${x.run_id||''}`===id);
    if(!g)return '';
    return `pending:${String(g.node_id||g.node_title||'').trim()}:${Number(g.started_at||0)}`;
  }
  return '';
}
function markNotchAttentionSeen(items,opts={}){
  const forceSend=Boolean(opts?.force);
  if(!Array.isArray(items)||!items.length)return false;
  const toSend=[];
  const keys=[];
  for(const raw of items){
    if(!raw)continue;
    const kind=String(raw.kind||'task').trim();
    const id=String(raw.id||'').trim();
    if(!id)continue;
    const key=`${kind}:${id}`;
    if(notchSeenInFlight.has(key))continue;
    const sig=_clientAttentionSig(kind,id);
    if(!sig&&!forceSend)continue;
    const effectiveSig=sig||`force:${Date.now()}`;
    if(!forceSend&&notchSeenRecent.get(key)===effectiveSig)continue;
    notchSeenInFlight.add(key);
    if(sig){
      notchSeenRecent.set(key,sig);
      if(data&&typeof data==='object'){
        if(!data.notch_seen||typeof data.notch_seen!=='object')data.notch_seen={};
        data.notch_seen[key]=sig;
      }
    }
    toSend.push({kind,id});
    keys.push(key);
  }
  if(!toSend.length)return false;
  if(typeof bumpTaskIslandSnapshotCache==='function')bumpTaskIslandSnapshotCache();
  if(typeof renderAppTitlebar==='function')renderAppTitlebar();
  if(document.getElementById('apTaskIslandPopover')&&typeof refreshTaskIslandPopoverInPlace==='function')refreshTaskIslandPopoverInPlace();
  api('/api/notch/seen',{items:toSend}).then(()=>{
    notifyNativeNotchRefresh();
  }).catch(()=>{
    for(const k of keys){
      notchSeenRecent.delete(k);
      if(data?.notch_seen)delete data.notch_seen[k];
    }
    if(typeof bumpTaskIslandSnapshotCache==='function')bumpTaskIslandSnapshotCache();
    if(typeof renderAppTitlebar==='function')renderAppTitlebar();
  }).finally(()=>{
    for(const k of keys)notchSeenInFlight.delete(k);
  });
  return true;
}
function autoSeenActiveAttention(force=false){
  syncNativeActiveView();
  if(!force&&!canAutoAckInForeground())return false;
  const items=activeViewedNotchItems();
  if(!items.length)return false;
  return markNotchAttentionSeen(items);
}
function autoAckActiveViewTask(force=false){
  const seenNow=autoSeenActiveAttention(force);
  if(!force&&!canAutoAckInForeground())return seenNow;
  const tid=activeViewedTaskId();
  if(!tid)return seenNow;
  const live=data?.tasks?.find(x=>x.id===tid);
  if(!live||live.status!=='done'||live.acked_at)return seenNow;
  return autoAckDeliveredTask(tid)||seenNow;
}
function autoAckDeliveredTask(id){
  if(!id||autoAckInFlight.has(id))return false;
  const live=data?.tasks?.find(x=>x.id===id);
  if(!live||live.status!=='done'||live.acked_at)return false;
  autoAckInFlight.add(id);
  const ts=Math.floor(Date.now()/1000);
  const rev=Number(live.revision||0);
  const deliveredAt=Number(live.delivered_at||0);
  autoAckRecent.set(id,{ts,rev,deliveredAt,at:Date.now()});
  live.acked_at=ts;
  if(sessionTaskDetail?.id===id)sessionTaskDetail.acked_at=ts;
  if(editingTask?.id===id)editingTask.acked_at=ts;
  if(typeof officeState!=='undefined'&&officeState.taskDetail?.id===id)officeState.taskDetail.acked_at=ts;
  if(typeof _stateEtag!=='undefined')_stateEtag='';
  if(typeof bumpTaskIslandSnapshotCache==='function')bumpTaskIslandSnapshotCache();
  if(typeof shell==='function'&&data)shell();
  api('/api/task/ack',{id,acked:true}).then(res=>{
    const item=Array.isArray(res?.items)?res.items.find(x=>x.id===id):null;
    const ackTs=Number(item?.acked_at||ts)||ts;
    const cur=data?.tasks?.find(x=>x.id===id);
    if(cur&&cur.status==='done'&&Number(cur.revision||0)===rev)cur.acked_at=ackTs;
    if(sessionTaskDetail?.id===id&&Number(sessionTaskDetail.revision||0)===rev)sessionTaskDetail.acked_at=ackTs;
    if(editingTask?.id===id&&Number(editingTask.revision||0)===rev)editingTask.acked_at=ackTs;
    if(typeof officeState!=='undefined'&&officeState.taskDetail?.id===id&&Number(officeState.taskDetail.revision||0)===rev){
      officeState.taskDetail.acked_at=ackTs;
    }
    autoAckRecent.set(id,{ts:ackTs,rev,deliveredAt,at:Date.now()});
    if(typeof _stateEtag!=='undefined')_stateEtag='';
    if(typeof shell==='function'&&data)shell();
    notifyNativeNotchRefresh();
  }).catch(()=>{
    autoAckRecent.delete(id);
    const cur=data?.tasks?.find(x=>x.id===id);
    if(cur&&Number(cur.revision||0)===rev)cur.acked_at=0;
    if(sessionTaskDetail?.id===id&&Number(sessionTaskDetail.revision||0)===rev)sessionTaskDetail.acked_at=0;
    if(editingTask?.id===id&&Number(editingTask.revision||0)===rev)editingTask.acked_at=0;
    if(typeof officeState!=='undefined'&&officeState.taskDetail?.id===id&&Number(officeState.taskDetail.revision||0)===rev){
      officeState.taskDetail.acked_at=0;
    }
    if(typeof bumpTaskIslandSnapshotCache==='function')bumpTaskIslandSnapshotCache();
    if(typeof shell==='function'&&data)shell();
  }).finally(()=>{autoAckInFlight.delete(id);});
  return true;
}
function fetchSessionTaskDetail(id,retry=false){
  if(!id)return;
  const peer=typeof activePeerId==='undefined'?'':activePeerId;
  const loader=fetchSessionTaskDetail;
  const flights=loader.flights??=new Map();
  const key=JSON.stringify([peer,id]);
  if(flights.has(key))return flights.get(key);
  if(retry)loader.failed='';
  if(loader.failed===key)return;
  if(!retry&&sessionTaskDetail?.id===id){
    const live=data?.tasks?.find(x=>x.id===id);
    if(!live||!isTaskDetailStale(sessionTaskDetail,live))return;
  }
  const current=()=>flights.get(key)===request &&
    (typeof activePeerId==='undefined'||peer===activePeerId) &&
    (page==='session'?sessionTarget?.id===id:
      (page==='bot'||page==='today')&&getBotEmbeddedTaskId()===id);
  sessionTaskLoading=id;
  const request=api('/api/task/'+encodeURIComponent(id)).then(detail=>{
    if(!current()||detail?.id!==id)return;
    if(sessionTaskDetail?.id===id&&Number(sessionTaskDetail.revision)>Number(detail.revision))return;
    sessionTaskDetail=detail;
    editingTask=detail;
    if(canAutoAckInForeground()){
      if(detail.status==='done'&&!detail.acked_at)autoAckDeliveredTask(id);
      markNotchAttentionSeen([{kind:'task',id}]);
    }
    render({quietPoll:page!=='session'});
    return detail;
  },()=>{
    if(!current())return;
    loader.failed=key;
    toast('详情加载失败，请重试');
    render();
  }).finally(()=>{
    if(flights.get(key)===request){
      flights.delete(key);
      if(sessionTaskLoading===id)sessionTaskLoading='';
    }
  });
  flights.set(key,request);
  return request;
}
async function openSession(kind,id,opts={}){
  flushActiveNewChatDraft();
  if(typeof setCtxMaximized==='function')setCtxMaximized(false);
  if(typeof mobileCodexState!=='undefined')mobileCodexState.drawerOpen=false;
  const normKind=kind==='done'?'task':(kind==='candidates'?'candidate':kind);
  if(normKind==='thread'){await command('thread',id);return;}
  if(!id){await switchMainMode('session');return;}
  const candItem=data?.candidates?.find(x=>x.id===id);
  const taskItem=data?.tasks?.find(x=>x.id===id);
  const resolvedKind=taskItem?'task':(candItem?'candidate':normKind);
  const matched=taskItem||candItem;
  const prevLine=line;
  if(line&&matched?.line&&matched.line!==line){
    line=matched.line;
    if(typeof resetOfficeDraftOnOrgSwitch==='function')resetOfficeDraftOnOrgSwitch();
  }
  if(typeof officeState!=='undefined'){
    officeState.fullStage=false;
    officeState.theaterOpen=false;
    officeState.floatDrawerOpen=false;
    officeState.briefingTaskId='';
    if(document.fullscreenElement)document.exitFullscreen().catch(()=>{});
  }
  if(modal.open)close();
  leaveDetail();
  canvasTask=null;
  if(sessionTarget?.id!==id){
    sessionTab='result';
    sessionTaskDetail=null;
    if(typeof resetSessionFollowupExecState==='function'){
      resetSessionFollowupExecState();
    }else{
      if(typeof sessionFollowupParams!=='undefined')sessionFollowupParams=emptyModelParams();
      if(typeof sessionFollowupAgentVal!=='undefined')sessionFollowupAgentVal='';
    }
  }
  const prevPage=page;
  sessionTarget={kind:resolvedKind,id};
  page='session';
  _recordNavTrace(opts?.traceReason||'openSession',{fromPage:prevPage,toPage:'session',kind:resolvedKind,targetId:id});
  _streamUserScrolledUp=false;
  const canSyncSb=typeof syncSidebarActiveSelection==='function'&&syncSidebarActiveSelection('session',`${resolvedKind}:${id}`);
  if(resolvedKind==='task'){
    const live=data?.tasks?.find(x=>x.id===id);
    if((!live&&sessionTaskDetail?.id!==id)||(live&&isTaskDetailStale(sessionTaskDetail,live))){
      const peer=activePeerId;
      const loading=fetchSessionTaskDetail(id,Boolean(fetchSessionTaskDetail.failed));
      render();
      const detail=await loading;
      if(peer!==activePeerId||page!=='session'||sessionTarget?.id!==id)return;
      if(line&&detail?.line&&detail.line!==line){
        line=detail.line;
        if(typeof resetOfficeDraftOnOrgSwitch==='function')resetOfficeDraftOnOrgSwitch();
      }
    }else if(sessionTaskDetail?.id===id){
      editingTask=sessionTaskDetail;
    }
    const didAutoAck=Boolean(live?.status==='done'&&!live?.acked_at&&autoAckDeliveredTask(id));
    markNotchAttentionSeen([{kind:'task',id}]);
    syncNativeActiveView();
    render({syncSidebarOnly:canSyncSb&&!didAutoAck});
    const targetAnchor=String(opts?.targetAnchor||'').trim();
    if(targetAnchor&&typeof jumpToTurnAnchor==='function'){
      requestAnimationFrame(()=>{
        if(jumpToTurnAnchor(targetAnchor,'sessionScroll')){
          _streamUserScrolledUp=true;
        }else{
          scrollSessionPane(true);
        }
      });
    }else{
      scrollSessionPane(true);
    }
    return;
  }
  focusedId=id;
  editingTask=null;
  markNotchAttentionSeen([{kind:resolvedKind,id}]);
  syncNativeActiveView();
  render({syncSidebarOnly:canSyncSb});
  resetPageScroll();
}
async function switchMainMode(targetMode){
  if(targetMode==='office'||targetMode==='workflow'){
    if(modal.open)close();
    leaveDetail();
    canvasTask=null;
    if(targetMode==='workflow'&&typeof officeState!=='undefined'){
      officeState.fullStage=false;
      officeState.theaterOpen=false;
      officeState.floatDrawerOpen=false;
      officeState.briefingTaskId='';
      if(document.fullscreenElement)document.exitFullscreen().catch(()=>{});
    }
    page=targetMode;
    render();
    return;
  }
  if(typeof officeState!=='undefined'){
    officeState.fullStage=false;
    officeState.theaterOpen=false;
    officeState.floatDrawerOpen=false;
    officeState.briefingTaskId='';
    if(document.fullscreenElement)document.exitFullscreen().catch(()=>{});
  }
  if(modal.open)close();
  if(sessionTarget?.kind==='task'&&data?.tasks?.some(x=>x.id===sessionTarget.id)){
    await openSession('task',sessionTarget.id);
    return;
  }
  if(sessionTarget?.kind==='candidate'){
    if(data?.candidates?.some(x=>x.id===sessionTarget.id)){
      await openSession('candidate',sessionTarget.id);
      return;
    }
    if(data?.tasks?.some(x=>x.id===sessionTarget.id)){
      await openSession('task',sessionTarget.id);
      return;
    }
  }
  leaveDetail();
  canvasTask=null;
  page='agent';
  await ensureActiveThread(false,false);
  if(!activeThread)activeThread=makeDraftThread(line);
  render();
  scrollChatBottom();
}
async function restoreLastChatView({allowSamePageNoop=true}={}){
  const isMob=typeof isMobileViewport==='function'&&isMobileViewport();
  if(isMob){
    page='agent';
    await ensureActiveThread(false,false);
    if(!activeThread)activeThread=makeDraftThread(line);
    render();
    resetPageScroll();
    return;
  }
  const hasTask=id=>Boolean(id&&data?.tasks?.some(x=>x.id===id));
  const hasCand=id=>Boolean(id&&data?.candidates?.some(x=>x.id===id));
  const hasThread=id=>Boolean(id&&(data?.agent_threads||[]).some(t=>t.id===id));
  const resolveValidLine=l=>(l&&(data?.lines||[]).some(x=>x.id===l))?l:(l===''?'':line);

  if(allowSamePageNoop){
    if(page==='session'&&sessionTarget?.id){
      if(sessionTarget.kind==='task'&&hasTask(sessionTarget.id)){render();return;}
      if(sessionTarget.kind==='candidate'&&hasCand(sessionTarget.id)){render();return;}
      if(sessionTarget.kind==='candidate'&&hasTask(sessionTarget.id)){await openSession('task',sessionTarget.id);return;}
    }
    if(page==='agent'&&(activeThread?.isDraft||hasThread(activeThread?.id))){
      render();
      return;
    }
  }

  if(sessionTarget?.kind==='task'&&hasTask(sessionTarget.id)){
    await openSession('task',sessionTarget.id);
    return;
  }
  if(sessionTarget?.kind==='candidate'){
    if(hasCand(sessionTarget.id)){await openSession('candidate',sessionTarget.id);return;}
    if(hasTask(sessionTarget.id)){await openSession('task',sessionTarget.id);return;}
  }
  if(activeThread?.isDraft){
    sessionTarget=null;
    page='agent';
    render();
    resetPageScroll();
    return;
  }
  if(sessionTarget?.kind==='thread'&&hasThread(sessionTarget.id)){
    page='agent';
    if(!activeThread||activeThread.id!==sessionTarget.id){
      try{activeThread=await api('/api/agent/thread/'+sessionTarget.id);}catch{activeThread=null;}
    }
    await ensureActiveThread(false,false);
    if(!activeThread)activeThread=makeDraftThread(line);
    render();
    scrollChatBottom();
    return;
  }

  const saved=lastChatView||loadPersistedLastChatView();
  if(saved){
    if(saved.page==='session'&&saved.sessionId){
      if(hasTask(saved.sessionId)){await openSession('task',saved.sessionId);return;}
      if(hasCand(saved.sessionId)){await openSession('candidate',saved.sessionId);return;}
    }
    if(saved.page==='agent'){
      if(saved.threadId==='__draft__'){
        sessionTarget=null;
        page='agent';
        activeThread=makeDraftThread(resolveValidLine(saved.line),'',{execAgent:saved.draftAgent||'',execParams:saved.draftParams||null});
        render();
        resetPageScroll();
        return;
      }
      if(hasThread(saved.threadId)){
        page='agent';
        try{
          activeThread=await api('/api/agent/thread/'+saved.threadId);
          sessionTarget={kind:'thread',id:activeThread.id};
        }catch{
          sessionTarget=null;
          activeThread=makeDraftThread(line);
        }
        render();
        scrollChatBottom();
        return;
      }
    }
  }

  page='agent';
  await ensureActiveThread(false,false);
  if(!activeThread)activeThread=makeDraftThread(line);
  render();
  resetPageScroll();
}
function toast(t){
  const el=$('#toast');
  if(!el)return;
  const txt=String(t||'');
  el.textContent=txt;
  if(!txt){
    delete el.dataset.tone;
    try{if(typeof el.hidePopover==='function'&&el.matches(':popover-open'))el.hidePopover();}catch{}
    return;
  }
  if(txt.startsWith('✓')){el.dataset.tone='ok';}
  else if(/失败|错误|尚未|无法|无效/.test(txt)){el.dataset.tone='err';}
  else{el.dataset.tone='info';}
  try{
    if(typeof el.showPopover==='function'){
      if(el.matches(':popover-open'))el.hidePopover();
      el.showPopover();
    }
  }catch{}
  clearTimeout(toastTimer);
  toastTimer=setTimeout(()=>{
    el.textContent='';
    delete el.dataset.tone;
    try{if(typeof el.hidePopover==='function'&&el.matches(':popover-open'))el.hidePopover();}catch{}
  },3500);
}
let _imgLbCleanup=null;
function show(title,body,opts={}){if(typeof closeSettingsQuickMenu==='function')closeSettingsQuickMenu();if(_imgLbCleanup){_imgLbCleanup();_imgLbCleanup=null;}modal.classList.remove('sheet','assign-mode','review-step','art-modal','mc-bottom-sheet','dialog-compact','dialog-peer','dialog-qr','dialog-jump','dialog-line-modal','dialog-bot-profile','is-import','launch-wizard-modal','img-lightbox-modal','routing-profile-modal','is-skill-dispatch','is-skill-fullscreen','session-trace-dialog','is-blocking-sync');delete modal.dataset.blockingSync;const cBtn0=document.getElementById('close');if(cBtn0)cBtn0.disabled=false;if(opts?.compact)modal.classList.add('dialog-compact');if(opts?.peerModal)modal.classList.add('dialog-peer');if(opts?.qr)modal.classList.add('dialog-qr');if(opts?.jump)modal.classList.add('dialog-jump');if(opts?.lineModal)modal.classList.add('dialog-line-modal');if(opts?.botProfile)modal.classList.add('dialog-bot-profile');if(opts?.importMode)modal.classList.add('is-import');if(opts?.traceModal)modal.classList.add('session-trace-dialog');delete modal.dataset.material;delete modal.dataset.artifactTask;delete modal.dataset.traceTask;$('#modalTitle').textContent=title;$('#modalBody').innerHTML=body+'<div class="feedback error" role="alert"></div>';if(!modal.open)modal.showModal();const autoEl=modal.querySelector('#modalBody [autofocus]');if(autoEl&&typeof autoEl.focus==='function'){autoEl.focus({preventScroll:true});}else if(document.activeElement===modal.querySelector('#close')){modal.focus({preventScroll:true});}$('#workspace').inert=true;$('#mobileNav').inert=true;const dr=document.getElementById('mobileDrawerRoot');if(dr)dr.inert=true;const mt=document.getElementById('mobileTabbarHost');if(mt)mt.inert=true;const sm=document.getElementById('settingsModalRoot');if(sm)sm.inert=true;}
function _clearModalInert(){$('#workspace').inert=false;$('#mobileNav').inert=false;const dr=document.getElementById('mobileDrawerRoot');if(dr)dr.inert=false;const mt=document.getElementById('mobileTabbarHost');if(mt)mt.inert=false;const sm=document.getElementById('settingsModalRoot');if(sm)sm.inert=false;}
function close(){if(_imgLbCleanup){_imgLbCleanup();_imgLbCleanup=null;}_modalArtifactState=null;if(modal?.dataset){delete modal.dataset.artifactTask;delete modal.dataset.artifactPeer;delete modal.dataset.artifactRelPath;delete modal.dataset.artifactRound;delete modal.dataset.artifactId;}if(typeof closeApPicker==='function')closeApPicker();if(typeof closeItemMenu==='function')closeItemMenu();if(typeof closeMsgActionsMenu==='function')closeMsgActionsMenu();if(typeof closeAgentPlusMenu==='function')closeAgentPlusMenu();if(typeof closeOrgViewMenu==='function')closeOrgViewMenu();if(modal.open)modal.close();_clearModalInert();if(!detailId&&!canvasTask)editingTask=null;}
function handleNativeCloseSurface(payload={}){
  if(document.getElementById('apBrowserOverlay')){
    if(typeof window.onNativeBrowserCloseTab==='function'){
      Promise.resolve(window.onNativeBrowserCloseTab(payload)).catch(()=>{});
    }else if(typeof closeBrowserLiveModal==='function'){
      closeBrowserLiveModal();
    }
    return {handled:true,closed:'browser-modal'};
  }
  if(typeof modal!=='undefined'&&modal?.open){
    close();
    return {handled:true,closed:'modal'};
  }
  if(typeof settingsOpen!=='undefined'&&settingsOpen){
    settingsOpen=false;
    const sm=document.getElementById('settingsModalRoot');
    if(sm){sm.hidden=true;sm.innerHTML='';}
    if(typeof render==='function'&&typeof data!=='undefined'&&data)render();
    return {handled:true,closed:'settings'};
  }
  const ctxPanelEl=document.getElementById('contextSidePanel');
  const ctxVisible=Boolean(ctxPanelEl&&!ctxPanelEl.hidden&&typeof isCtxPanelOpen==='function'&&isCtxPanelOpen());
  if(ctxVisible){
    const mode=typeof ctxPanelMode!=='undefined'?ctxPanelMode:'home';
    if(mode==='browser'){
      if(typeof window.onNativeBrowserCloseTab==='function'){
        Promise.resolve(window.onNativeBrowserCloseTab(payload)).catch(()=>{});
      }else if(typeof closeCtxPaneTab==='function'){
        closeCtxPaneTab('browser');
      }
      return {handled:true,closed:'ctx-browser'};
    }
    if(mode==='file'||mode==='review'){
      if(typeof closeCtxPaneTab==='function')closeCtxPaneTab(mode);
      if(typeof ctxPanelMode!=='undefined'&&ctxPanelMode==='home'&&typeof setCtxPanelOpen==='function'&&isCtxPanelOpen()){
        setCtxPanelOpen(false);
        if(typeof render==='function'&&typeof data!=='undefined'&&data)render();
      }
      return {handled:true,closed:'ctx-'+mode};
    }
    if(typeof setCtxPanelOpen==='function'){
      setCtxPanelOpen(false);
      if(typeof render==='function'&&typeof data!=='undefined'&&data)render();
    }
    return {handled:true,closed:'ctx-panel'};
  }
  if(typeof page!=='undefined'&&page==='office'&&typeof officeState!=='undefined'&&officeState){
    if(officeState.theaterOpen){
      officeState.theaterOpen=false;
      if(typeof render==='function'&&typeof data!=='undefined'&&data)render();
      return {handled:true,closed:'office-theater'};
    }
    if(officeState.diyMode||officeState.floatDrawerOpen||!officeState.drawerCollapsed){
      officeState.diyMode=false;
      officeState.floatDrawerOpen=false;
      officeState.drawerCollapsed=true;
      if(typeof render==='function'&&typeof data!=='undefined'&&data)render();
      return {handled:true,closed:'office-drawer'};
    }
  }
  return {handled:false,closed:''};
}
if(typeof window!=='undefined'){
  window.onNativeCloseSurface=handleNativeCloseSurface;
}
function renderZoomableImageStageHtml(url,label){
  const resolvedUrl=typeof peerAssetUrl==='function'?peerAssetUrl(url):url;
  return '<div class="img-lb-stage is-loading" data-lb-stage="1"><img class="img-lb-img" src="'+esc(resolvedUrl)+'" alt="'+esc(label)+'" draggable="false"></div>';
}
function renderImageZoomBarHtml(){
  return '<div class="img-lb-zoom-bar" role="toolbar" aria-label="图片缩放控制">'+
    `<button type="button" class="img-lb-tool-btn" data-lb-zoom="out" title="${appUiText('缩小')} (-)" aria-label="${appUiText('缩小')}">−</button>`+
    '<button type="button" class="img-lb-pct" data-lb-zoom="fit" title="重置适应窗口 (0)" aria-label="重置适应窗口">100%</button>'+
    `<button type="button" class="img-lb-tool-btn" data-lb-zoom="in" title="${appUiText('放大')} (+)" aria-label="${appUiText('放大')}">＋</button>`+
    '<span class="img-lb-sep" aria-hidden="true"></span>'+
    '<button type="button" class="img-lb-mode-btn" data-lb-zoom="width" title="适应宽度并从顶部阅读">适宽</button>'+
    '<button type="button" class="img-lb-mode-btn" data-lb-zoom="actual" title="原始尺寸 1:1 (1)">1:1</button>'+
  '</div>';
}
function mountImageZoomStage(modalRoot){
  const stage=modalRoot?.querySelector?.('[data-lb-stage="1"]');
  const img=stage?.querySelector?.('.img-lb-img');
  if(!stage||!img)return()=>{};
  const pctBtn=modalRoot.querySelector('.img-lb-pct');
  const widthBtn=modalRoot.querySelector('[data-lb-zoom="width"]');
  const actualBtn=modalRoot.querySelector('[data-lb-zoom="actual"]');
  let natW=0,natH=0,scale=1,tx=0,ty=0,fitScale=1,fitWidthScale=1,minScale=0.25,maxScale=5,initialized=false;
  let gestureActive=false,gestureStartScale=1;
  const activePointers=new Map();
  let dragActive=false,dragStartX=0,dragStartY=0,origTx=0,origTy=0,pinchStartDist=0,pinchStartScale=1;

  const computeMetrics=()=>{
    const sw=stage.clientWidth,sh=stage.clientHeight;
    if(!natW||!natH||sw<16||sh<16)return false;
    fitScale=Math.min(1,Math.max(0.05,(sw-24)/natW),Math.max(0.05,(sh-24)/natH));
    fitWidthScale=Math.min(2,Math.max(fitScale,(sw-24)/natW));
    minScale=Math.min(fitScale*0.5,0.25);
    maxScale=Math.max(fitScale*10,5);
    return true;
  };
  const clampPan=()=>{
    const sw=stage.clientWidth,sh=stage.clientHeight;
    const rw=natW*scale,rh=natH*scale,m=12;
    if(rw<=sw)tx=(sw-rw)/2;
    else tx=Math.min(m,Math.max(sw-rw-m,tx));
    if(rh<=sh)ty=(sh-rh)/2;
    else ty=Math.min(m,Math.max(sh-rh-m,ty));
  };
  const applyTransform=()=>{
    if(!initialized)return;
    clampPan();
    img.style.width=natW+'px';
    img.style.height=natH+'px';
    img.style.transform=`translate3d(${tx.toFixed(2)}px, ${ty.toFixed(2)}px, 0) scale(${scale.toFixed(5)})`;
    const sw=stage.clientWidth,sh=stage.clientHeight;
    stage.classList.toggle('is-zoomed',natW*scale>sw+2||natH*scale>sh+2);
    if(pctBtn)pctBtn.textContent=Math.round(scale*100)+'%';
    if(widthBtn)widthBtn.classList.toggle('is-active',Math.abs(scale-fitWidthScale)<0.025&&Math.abs(fitWidthScale-fitScale)>0.02);
    if(actualBtn)actualBtn.classList.toggle('is-active',Math.abs(scale-1)<0.025&&fitScale<0.98);
  };
  const resetToFit=()=>{
    if(!computeMetrics())return;
    scale=fitScale;
    tx=(stage.clientWidth-natW*scale)/2;
    ty=(stage.clientHeight-natH*scale)/2;
    initialized=true;
    stage.classList.remove('is-loading');
    applyTransform();
  };
  const setPresetMode=mode=>{
    if(!initialized&&!computeMetrics())return;
    const sw=stage.clientWidth,sh=stage.clientHeight;
    if(mode==='fit'){resetToFit();return;}
    if(mode==='width'){
      scale=Math.min(maxScale,Math.max(minScale,fitWidthScale));
      tx=(sw-natW*scale)/2;
      ty=natH*scale>sh?12:(sh-natH*scale)/2;
      initialized=true;stage.classList.remove('is-loading');applyTransform();return;
    }
    if(mode==='actual'){
      scale=Math.min(maxScale,Math.max(minScale,1));
      tx=(sw-natW*scale)/2;
      ty=natH*scale>sh?12:(sh-natH*scale)/2;
      initialized=true;stage.classList.remove('is-loading');applyTransform();
    }
  };
  const zoomAt=(clientX,clientY,nextScale)=>{
    if(!initialized)return;
    const rect=stage.getBoundingClientRect();
    const px=clientX-rect.left,py=clientY-rect.top;
    const clamped=Math.min(maxScale,Math.max(minScale,nextScale));
    const ix=(px-tx)/scale,iy=(py-ty)/scale;
    scale=clamped;
    tx=px-ix*scale;
    ty=py-iy*scale;
    applyTransform();
  };
  const zoomByCenter=factor=>{
    const rect=stage.getBoundingClientRect();
    zoomAt(rect.left+rect.width/2,rect.top+rect.height/2,scale*factor);
  };
  const onImgLoad=()=>{
    natW=img.naturalWidth||img.width||0;
    natH=img.naturalHeight||img.height||0;
    if(natW>0&&natH>0)resetToFit();
  };
  const onWheel=ev=>{
    ev.preventDefault();
    if(!initialized)return;
    if(ev.ctrlKey||ev.metaKey){
      if(gestureActive)return;
      const delta=Math.max(-80,Math.min(80,ev.deltaY));
      zoomAt(ev.clientX,ev.clientY,scale*Math.exp(-delta*0.01));
      return;
    }
    const sw=stage.clientWidth,sh=stage.clientHeight;
    const overflowing=natW*scale>sw+2||natH*scale>sh+2;
    if(overflowing){
      tx-=ev.deltaX;
      ty-=ev.deltaY;
      applyTransform();
      return;
    }
    if(ev.deltaMode===1){
      const delta=Math.max(-4,Math.min(4,ev.deltaY));
      zoomAt(ev.clientX,ev.clientY,scale*Math.exp(-delta*0.14));
    }
  };
  const eventCenter=ev=>{
    const rect=stage.getBoundingClientRect();
    const cx=Number.isFinite(ev.clientX)&&ev.clientX>0?ev.clientX:(rect.left+rect.width/2);
    const cy=Number.isFinite(ev.clientY)&&ev.clientY>0?ev.clientY:(rect.top+rect.height/2);
    return[cx,cy];
  };
  const onGestureStart=ev=>{
    ev.preventDefault();
    if(!initialized)return;
    gestureActive=true;
    gestureStartScale=scale;
  };
  const onGestureChange=ev=>{
    ev.preventDefault();
    if(!initialized)return;
    const[cx,cy]=eventCenter(ev);
    const gScale=Number(ev.scale);
    if(Number.isFinite(gScale)&&gScale>0)zoomAt(cx,cy,(gestureActive?gestureStartScale:scale)*gScale);
  };
  const onGestureEnd=ev=>{
    ev.preventDefault();
    gestureActive=false;
  };
  const onPointerDown=ev=>{
    if(!initialized)return;
    if(ev.pointerType==='touch'){
      activePointers.set(ev.pointerId,{x:ev.clientX,y:ev.clientY});
      if(activePointers.size===2){
        const[p1,p2]=Array.from(activePointers.values());
        pinchStartDist=Math.max(1,Math.hypot(p2.x-p1.x,p2.y-p1.y));
        pinchStartScale=scale;
        dragActive=false;
        return;
      }
    }
    const sw=stage.clientWidth,sh=stage.clientHeight;
    const overflowing=natW*scale>sw+2||natH*scale>sh+2;
    if(!overflowing||(ev.button!==undefined&&ev.button!==0&&ev.pointerType!=='touch'))return;
    dragActive=true;
    dragStartX=ev.clientX;
    dragStartY=ev.clientY;
    origTx=tx;
    origTy=ty;
    stage.classList.add('is-panning');
    stage.setPointerCapture?.(ev.pointerId);
  };
  const onPointerMove=ev=>{
    if(ev.pointerType==='touch'&&activePointers.has(ev.pointerId)){
      activePointers.set(ev.pointerId,{x:ev.clientX,y:ev.clientY});
      if(activePointers.size===2&&pinchStartDist>0){
        const[p1,p2]=Array.from(activePointers.values());
        const dist=Math.hypot(p2.x-p1.x,p2.y-p1.y);
        zoomAt((p1.x+p2.x)/2,(p1.y+p2.y)/2,pinchStartScale*(dist/pinchStartDist));
        return;
      }
    }
    if(!dragActive)return;
    tx=origTx+(ev.clientX-dragStartX);
    ty=origTy+(ev.clientY-dragStartY);
    applyTransform();
  };
  const endPointer=ev=>{
    if(ev.pointerType==='touch')activePointers.delete(ev.pointerId);
    if(activePointers.size<2)pinchStartDist=0;
    if(dragActive){
      dragActive=false;
      stage.classList.remove('is-panning');
      try{if(stage.hasPointerCapture?.(ev.pointerId))stage.releasePointerCapture(ev.pointerId);}catch{}
    }
  };
  const onDblClick=ev=>{
    if(!initialized)return;
    if(Math.abs(scale-fitScale)<=0.025){
      const target=fitScale<0.85?Math.max(fitWidthScale,Math.min(1,fitScale*2.5)):Math.min(maxScale,fitScale*2);
      zoomAt(ev.clientX,ev.clientY,target);
    }else{
      resetToFit();
    }
  };
  const onModalClick=ev=>{
    const btn=ev.target?.closest?.('[data-lb-zoom]');
    if(!btn)return;
    const act=btn.dataset.lbZoom;
    if(act==='in')zoomByCenter(1.25);
    else if(act==='out')zoomByCenter(1/1.25);
    else if(act==='fit'||act==='width'||act==='actual')setPresetMode(act);
  };
  const onKeyDown=ev=>{
    if(!modalRoot.open||!stage.isConnected)return;
    const tag=document.activeElement?.tagName;
    if(tag==='INPUT'||tag==='TEXTAREA'||tag==='SELECT')return;
    if(ev.key==='+'||ev.key==='='){ev.preventDefault();zoomByCenter(1.25);}
    else if(ev.key==='-'||ev.key==='_'){ev.preventDefault();zoomByCenter(1/1.25);}
    else if(ev.key==='0'){ev.preventDefault();resetToFit();}
    else if(ev.key==='1'){ev.preventDefault();if(Math.abs(scale-1)<0.025)resetToFit();else setPresetMode('actual');}
  };
  const ro=typeof ResizeObserver==='function'?new ResizeObserver(()=>{
    if(!natW||!natH)return;
    const wasAtFit=initialized&&Math.abs(scale-fitScale)<0.015;
    if(wasAtFit)resetToFit();
    else if(computeMetrics())applyTransform();
  }):null;
  ro?.observe(stage);
  img.addEventListener('load',onImgLoad);
  stage.addEventListener('wheel',onWheel,{passive:false});
  stage.addEventListener('gesturestart',onGestureStart,{passive:false});
  stage.addEventListener('gesturechange',onGestureChange,{passive:false});
  stage.addEventListener('gestureend',onGestureEnd,{passive:false});
  stage.addEventListener('pointerdown',onPointerDown);
  stage.addEventListener('pointermove',onPointerMove);
  stage.addEventListener('pointerup',endPointer);
  stage.addEventListener('pointercancel',endPointer);
  stage.addEventListener('dblclick',onDblClick);
  modalRoot.addEventListener('click',onModalClick);
  document.addEventListener('keydown',onKeyDown);
  if(img.complete&&img.naturalWidth>0)onImgLoad();
  else requestAnimationFrame(()=>{if(!initialized&&img.complete&&img.naturalWidth>0)onImgLoad();});
  return()=>{
    ro?.disconnect();
    img.removeEventListener('load',onImgLoad);
    stage.removeEventListener('wheel',onWheel);
    stage.removeEventListener('gesturestart',onGestureStart);
    stage.removeEventListener('gesturechange',onGestureChange);
    stage.removeEventListener('gestureend',onGestureEnd);
    stage.removeEventListener('pointerdown',onPointerDown);
    stage.removeEventListener('pointermove',onPointerMove);
    stage.removeEventListener('pointerup',endPointer);
    stage.removeEventListener('pointercancel',endPointer);
    stage.removeEventListener('dblclick',onDblClick);
    modalRoot.removeEventListener('click',onModalClick);
    document.removeEventListener('keydown',onKeyDown);
  };
}
const _LB_ICONS={
  image:'<svg class="icon icon-sm" viewBox="0 0 24 24"><rect x="3" y="4" width="18" height="16" rx="2.5"/><circle cx="8.5" cy="9.5" r="1.5"/><path d="M21 16l-5-5-6.5 6.5L7 15l-4 4"/></svg>',
  markup:'<svg class="icon icon-sm" viewBox="0 0 24 24"><path d="M12 20h9"/><path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4Z"/></svg>',
  comment:'<svg class="icon icon-sm" viewBox="0 0 24 24"><path d="M21 12a8.5 8.5 0 0 1-8.5 8.5c-1.4 0-2.7-.3-3.9-.9L3 21l1.4-5.1A8.5 8.5 0 1 1 21 12z"/><path d="M12 8v5M12 16h.01"/></svg>',
  erase:'<svg class="icon icon-sm" viewBox="0 0 24 24"><path d="M20 20H9l-5.5-5.5a2.1 2.1 0 0 1 0-3L12 3a2.1 2.1 0 0 1 3 0l5.5 5.5a2.1 2.1 0 0 1 0 3L13 19"/><path d="M7 11l6 6"/></svg>',
  crop:'<svg class="icon icon-sm" viewBox="0 0 24 24"><path d="M6 2v14a2 2 0 0 0 2 2h14"/><path d="M18 22V8a2 2 0 0 0-2-2H2"/></svg>',
  rotate:'<svg class="icon icon-sm" viewBox="0 0 24 24"><path d="M21 12a9 9 0 1 1-2.6-6.4L21 8"/><path d="M21 3v5h-5"/></svg>',
  undo:'<svg class="icon icon-sm" viewBox="0 0 24 24"><path d="M9 14L4 9l5-5"/><path d="M20 20v-7a4 4 0 0 0-4-4H4"/></svg>',
  reset:'<svg class="icon icon-sm" viewBox="0 0 24 24"><path d="M3 12a9 9 0 1 0 3-6.7L3 8"/><path d="M3 3v5h5"/></svg>',
  rect:'<svg class="icon icon-sm" viewBox="0 0 24 24"><rect x="4" y="5" width="16" height="14" rx="2"/></svg>',
  arrowDraw:'<svg class="icon icon-sm" viewBox="0 0 24 24"><path d="M5 19L19 5M11 5h8v8"/></svg>',
  pen:'<svg class="icon icon-sm" viewBox="0 0 24 24"><path d="M4 20c3-1 5-4 7-8s4-7 9-8"/></svg>',
  text:'<svg class="icon icon-sm" viewBox="0 0 24 24"><path d="M4 6h16M12 6v13M9 19h6"/></svg>',
  prev:'<svg class="icon icon-sm" viewBox="0 0 24 24"><path d="M15 6l-6 6 6 6"/></svg>',
  next:'<svg class="icon icon-sm" viewBox="0 0 24 24"><path d="M9 6l6 6-6 6"/></svg>',
  sendUp:'<svg class="icon icon-send" viewBox="0 0 24 24" aria-hidden="true"><rect x="3.7" y="9.8" width="2.4" height="9.0" rx="1.2" fill="currentColor" stroke="none"/><rect x="8.8" y="7.1" width="2.4" height="14.2" rx="1.2" fill="currentColor" stroke="none"/><rect x="13.9" y="11.4" width="2.4" height="5.8" rx="1.2" fill="currentColor" stroke="none"/><path d="M17.85 1.5C18.4 3.85 19.55 5.0 21.95 5.6C19.55 6.2 18.4 7.35 17.85 9.7C17.3 7.35 16.15 6.2 13.75 5.6C16.15 5.0 17.3 3.85 17.85 1.5Z" fill="currentColor" stroke="none"/></svg>',
};
const _LB_COLORS={red:'#EF4444',amber:'#F59E0B',blue:'#3B82F6',green:'#10B981',white:'#F4F4F5'};
const _LB_WIDTHS={sm:2.5,md:4.5,lg:8};

function _collectLightboxGallery(url,caption,triggerEl){
  const rawClean=String(url||'').trim();
  const cleanUrl=typeof peerAssetUrl==='function'?peerAssetUrl(rawClean):rawClean;
  const label=String(caption||'图片预览').trim()||'图片预览';
  const scope=triggerEl?.closest?.('.session-workspace,.agent-stage,.bot-v4-stream,#officeBriefingBubble,#contextSidePanel')||document;
  const seen=new Set();
  const items=[];
  for(const el of scope.querySelectorAll('[data-cmd="imgpreview"]')){
    const rawU=String(el.dataset.key||'').trim();
    const u=typeof peerAssetUrl==='function'?peerAssetUrl(rawU):rawU;
    if(!u||seen.has(u))continue;
    seen.add(u);
    items.push({url:u,caption:String(el.dataset.caption||el.querySelector('img')?.alt||'图片预览').trim()||'图片预览'});
  }
  let idx=items.findIndex(x=>x.url===cleanUrl);
  if(idx<0){items.unshift({url:cleanUrl,caption:label});idx=0;}
  return {items,index:idx};
}

function _detectActiveComposerTarget(){
  const checks=[
    {formId:'sessionFollowupForm',scope:'followup'},
    {formId:'officeComposerForm',scope:'supplement'},
    {formId:'officeBriefingReplyForm',scope:'briefing'},
    {formId:'agentForm',scope:'agent'},
    {formId:'officeOmniForm',scope:'omni'},
  ];
  for(const c of checks){
    const f=document.getElementById(c.formId);
    if(f&&f.offsetParent!==null){
      const meta=typeof _composerScopeMeta==='function'?_composerScopeMeta(c.scope):{scope:c.scope,inputId:'agentInput',taskId:'',line:line||defaultFallbackLine()};
      return {...meta,formId:c.formId};
    }
  }
  if(typeof page!=='undefined'&&(page==='bot'||page==='today')){
    const botFallback=typeof _composerScopeMeta==='function'?_composerScopeMeta('agent'):{scope:'agent',inputId:'agentInput',taskId:'',line:line||defaultFallbackLine()};
    return {...botFallback,formId:'agentForm',ensureBotChat:true};
  }
  const fallback=typeof _composerScopeMeta==='function'?_composerScopeMeta('agent'):{scope:'agent',inputId:'agentInput',taskId:'',line:line||defaultFallbackLine()};
  return {...fallback,formId:'agentForm',switchToAgent:true};
}

async function openImageInSidePanel(url,caption='图片预览'){
  const rawClean=String(url||'').trim();
  if(!rawClean)return;
  const cleanUrl=typeof peerAssetUrl==='function'?peerAssetUrl(rawClean):rawClean;
  const artMatch=rawClean.match(/^(?:\/api\/peers\/[^/?#]+\/proxy)?\/api\/artifact\/([^/?#]+)\/(?:raw|download)/);
  if(artMatch)return openArtifactPreviewInline(decodeURIComponent(artMatch[1]));
  if(rawClean.startsWith('/api/line/file-raw?')||rawClean.includes('/proxy/api/line/file-raw?')){
    try{
      const sp=new URLSearchParams(rawClean.split('?')[1]||'');
      const lid=sp.get('line')||'',rel=sp.get('path')||'';
      if(lid&&rel)return openWorkspaceFilePreviewInline(lid,rel);
    }catch{}
  }
  const label=String(caption||'图片预览').trim()||'图片预览';
  const imgId='img:'+cleanUrl;
  const meta={name:label,rel_path:label,size:0,download_url:cleanUrl,is_workspace_file:true};
  const res={kind:'image',url:cleanUrl,meta};
  ctxFileViewMode='preview';
  ctxFilePreview={id:imgId,name:label,meta,res,loading:false,isWorkspaceFile:true};
  if(typeof setCtxPanelOpen==='function'&&!isCtxPanelOpen())setCtxPanelOpen(true);
  if(page==='office'&&typeof officeState!=='undefined'){
    officeState.drawerCollapsed=true;officeState.floatDrawerOpen=false;
  }
  if(typeof renderContextSidePanel==='function')renderContextSidePanel();
  if(typeof setCtxPanelMode==='function')setCtxPanelMode('file');
  if(typeof refreshContextSideHead==='function')refreshContextSideHead();
  renderInlineFilePreviewPane(res,imgId);
}

function openVideoLightbox(url,caption='视频预览',posterUrl=''){
  const rawClean=String(url||'').trim();
  if(!rawClean)return;
  const cleanUrl=typeof peerAssetUrl==='function'?peerAssetUrl(rawClean):rawClean;
  const cleanCaption=String(caption||'视频预览').trim()||'视频预览';
  const rawPoster=String(posterUrl||'').trim();
  const cleanPoster=rawPoster?(typeof peerAssetUrl==='function'?peerAssetUrl(rawPoster):rawPoster):'';
  const safeDlName=String(cleanCaption||'video').replace(/[^a-zA-Z0-9._\u4e00-\u9fa5-]/g,'_')||'video';
  const studioHtml=`<div class="vid-lb-studio">
    <header class="img-lb-topbar">
      <div class="img-lb-top-left">
        <span class="img-lb-kind-badge">${ICONS.video}</span>
        <span class="img-lb-title truncate" title="${esc(cleanCaption)}">${esc(cleanCaption)}</span>
      </div>
      <div class="img-lb-top-right">
        <a class="img-lb-top-btn" href="${esc(cleanUrl)}" download="${esc(safeDlName)}" title="下载视频">${ICONS.download}<span>${appUiText('下载')}</span></a>
        <button type="button" class="img-lb-icon-btn" data-vid-open="1" title="在右侧窗口打开（⌘/Ctrl+点击外部打开）" aria-label="在右侧窗口打开视频">${ICONS.external}</button>
        <button type="button" class="img-lb-close" data-close-modal="1" title="关闭预览 (Esc)" aria-label="关闭预览">×</button>
      </div>
    </header>
    <div class="vid-lb-stage">
      <video class="vid-lb-player" controls playsinline preload="metadata"${cleanPoster?` poster="${esc(cleanPoster)}"`:''} src="${esc(cleanUrl)}"></video>
      <div class="vid-lb-error" data-vid-err="1" hidden>当前浏览器暂不支持在线解码此视频格式，可点击右上角「${appUiText('下载')}」或「新窗口打开」。</div>
    </div>
  </div>`;
  show(cleanCaption,studioHtml);
  modal.classList.add('img-lightbox-modal');
  const videoEl=modal.querySelector('.vid-lb-player');
  const errEl=modal.querySelector('[data-vid-err="1"]');
  const openBtn=modal.querySelector('[data-vid-open="1"]');
  const onErr=()=>{if(errEl)errEl.hidden=false;};
  const onOpen=ev=>{
    const ext=Boolean(ev?.metaKey||ev?.ctrlKey);
    if(typeof window.openWorkbenchLink==='function'){
      window.openWorkbenchLink(cleanUrl,{external:ext});
    }else{
      window.open(cleanUrl,'_blank','noopener,noreferrer');
    }
  };
  videoEl?.addEventListener('error',onErr);
  openBtn?.addEventListener('click',onOpen);
  _imgLbCleanup=()=>{
    videoEl?.removeEventListener('error',onErr);
    openBtn?.removeEventListener('click',onOpen);
    if(videoEl){
      try{videoEl.pause();}catch{}
      videoEl.removeAttribute('src');
      try{videoEl.load();}catch{}
    }
  };
}

async function writeClipboardPng(makeCanvas){
  if(!navigator.clipboard?.write||typeof ClipboardItem==='undefined'){
    throw new Error(appUiText('当前浏览器不支持复制图片'));
  }
  // Start the write within the user's click, even if decoding or PNG encoding takes time.
  const png=Promise.resolve().then(makeCanvas).then(canvas=>new Promise((resolve,reject)=>{
    canvas.toBlob(blob=>blob?resolve(blob):reject(new Error('生成图片失败')),'image/png');
  }));
  await navigator.clipboard.write([new ClipboardItem({'image/png':png})]);
}

async function copyPreviewImage(img){
  if(!img)return;
  try{
    await writeClipboardPng(async()=>{
      await img.decode();
      const canvas=document.createElement('canvas');
      canvas.width=img.naturalWidth;
      canvas.height=img.naturalHeight;
      canvas.getContext('2d').drawImage(img,0,0);
      return canvas;
    });
    toast('已复制原图到剪贴板');
  }catch(err){
    toast(err?.name==='NotAllowedError'?'剪贴板写入被浏览器阻止':err?.message||appUiText('复制图片失败'));
  }
}

function closeImageCopyMenu(){
  const menu=document.getElementById('apImageCopyMenu');
  if(!menu)return false;
  if(menu.matches(':popover-open'))menu.hidePopover();
  menu.remove();
  return true;
}

document.addEventListener('contextmenu',ev=>{
  const preview=ev.target.closest?.('.image-copy-wrap')?.querySelector('[data-cmd="imgpreview"]');
  const img=preview?.querySelector('img');
  if(!img||!HTMLElement.prototype.showPopover)return;
  ev.preventDefault();
  closeImageCopyMenu();
  hideApTooltip();

  const menu=document.createElement('div');
  menu.id='apImageCopyMenu';
  menu.className='ap-org-menu ap-msg-actions-menu image-copy-menu';
  if(preview.closest('.skin-codex'))menu.classList.add('is-dark');
  // The right button can still be down when contextmenu fires on macOS.
  menu.setAttribute('popover','manual');
  menu.innerHTML=`<button type="button" class="ap-org-menu-item" autofocus>${ICONS.copy}<span>${appUiText('复制图片')}</span></button>`;
  menu.firstElementChild.addEventListener('click',()=>{
    copyPreviewImage(img);
    closeImageCopyMenu();
  });
  (preview.closest('dialog[open]')||document.fullscreenElement||document.body).appendChild(menu);
  menu.showPopover();

  const rect=preview.getBoundingClientRect();
  const zoom=webZoomFactor();
  const {w,h}=zoomedViewport();
  const hasPointerPosition=ev.clientX||ev.clientY;
  const x=(hasPointerPosition?ev.clientX:rect.left)/zoom;
  const y=(hasPointerPosition?ev.clientY:rect.bottom)/zoom;
  menu.style.left=Math.max(8,Math.min(x,w-menu.offsetWidth-8))+'px';
  menu.style.top=Math.max(8,Math.min(y,h-menu.offsetHeight-8))+'px';
});

function openImageLightbox(url,caption='图片预览',triggerEl=null){
  const rawClean=String(url||'').trim();
  if(!rawClean)return;
  const cleanUrl=typeof peerAssetUrl==='function'?peerAssetUrl(rawClean):rawClean;
  const gallery=_collectLightboxGallery(cleanUrl,caption,triggerEl);
  const first=gallery.items[gallery.index]||{url:cleanUrl,caption:caption||appUiText('图片预览')};
  const safeName=n=>String(n||'image').replace(/[^a-zA-Z0-9._\u4e00-\u9fa5-]/g,'_')||'image';
  const hasGallery=gallery.items.length>1;
  const studioHtml=`<div class="img-lb-studio">
    <header class="img-lb-topbar">
      <div class="img-lb-top-left">
        <span class="img-lb-kind-badge">${_LB_ICONS.image}</span>
        <span class="img-lb-title truncate" title="${esc(first.caption)}">${esc(first.caption)}</span>
        <span class="img-lb-dim" data-lb-dim="1"></span>
        <span class="img-lb-edited-pill" data-lb-edited="1" hidden>已编辑</span>
        <div class="img-lb-nav" data-lb-nav-wrap="1"${hasGallery?'':' hidden'}>
          <button type="button" class="img-lb-icon-btn" data-lb-nav="prev" title="上一张 (←)" aria-label="上一张">${_LB_ICONS.prev}</button>
          <span class="img-lb-nav-idx" data-lb-nav-idx="1">${gallery.index+1} / ${gallery.items.length}</span>
          <button type="button" class="img-lb-icon-btn" data-lb-nav="next" title="下一张 (→)" aria-label="下一张">${_LB_ICONS.next}</button>
        </div>
      </div>
      <div class="img-lb-top-right">
        ${renderImageZoomBarHtml()}
        <button type="button" class="img-lb-top-btn" data-lb-action="copy" title="${appUiText('复制图片到剪贴板 (⌘C)')}">${ICONS.copy}<span>${appUiText('复制')}</span></button>
        <button type="button" class="img-lb-top-btn" data-lb-action="download" title="下载图片">${ICONS.download}<span>${appUiText('下载')}</span></button>
        <button type="button" class="img-lb-top-btn img-lb-desktop-only" data-lb-action="sidepanel" title="在右侧面板打开，边看边聊">${ICONS.sidebar}<span>右侧打开</span></button>
        <button type="button" class="img-lb-icon-btn" data-lb-action="open" title="在右侧窗口打开原图（⌘/Ctrl+点击外部打开）" aria-label="在右侧窗口打开原图">${ICONS.external}</button>
        <button type="button" class="img-lb-close" data-close-modal="1" title="关闭预览 (Esc)" aria-label="关闭预览">×</button>
      </div>
    </header>
    <div class="img-lb-stage is-loading" data-lb-stage="1">
      <img class="img-lb-img" src="${esc(first.url)}" alt="${esc(first.caption)}" draggable="false">
      <canvas class="img-lb-base-canvas" hidden></canvas>
      <canvas class="img-lb-overlay"></canvas>
      <div class="img-lb-crop-layer" data-lb-crop-layer="1" hidden>
        <div class="img-lb-crop-box" data-lb-crop-box="1">
          <span class="img-lb-crop-size" data-lb-crop-size="1"></span>
          <span class="img-lb-crop-h is-nw" data-crop-h="nw"></span>
          <span class="img-lb-crop-h is-ne" data-crop-h="ne"></span>
          <span class="img-lb-crop-h is-sw" data-crop-h="sw"></span>
          <span class="img-lb-crop-h is-se" data-crop-h="se"></span>
        </div>
      </div>
      <div class="img-lb-pop" data-lb-comment-pop="1" hidden>
        <div class="img-lb-pop-head"><span data-lb-comment-title="1">批注 #1</span><button type="button" class="img-lb-pop-del" data-lb-comment-del="1">${appUiText('删除')}</button></div>
        <input type="text" class="img-lb-pop-input" data-lb-comment-input="1" placeholder="说明此处问题或修改要求…" autocomplete="off">
        <div class="img-lb-pop-foot">
          <button type="button" class="img-lb-sub-btn" data-lb-comment-cancel="1">${appUiText('取消')}</button>
          <button type="button" class="img-lb-sub-btn is-primary" data-lb-comment-save="1">确定</button>
        </div>
      </div>
      <div class="img-lb-pop" data-lb-text-pop="1" hidden>
        <div class="img-lb-pop-head"><span>添加文字标注</span></div>
        <input type="text" class="img-lb-pop-input" data-lb-text-input="1" placeholder="输入标注文字…" autocomplete="off">
        <div class="img-lb-pop-foot">
          <button type="button" class="img-lb-sub-btn" data-lb-text-cancel="1">${appUiText('取消')}</button>
          <button type="button" class="img-lb-sub-btn is-primary" data-lb-text-save="1">确定</button>
        </div>
      </div>
    </div>
    <footer class="img-lb-bottom">
      <div class="img-lb-subbar" data-lb-subbar="markup" hidden>
        <div class="img-lb-sub-grp">
          <button type="button" class="img-lb-sub-btn is-active" data-lb-shape="rect">${_LB_ICONS.rect}<span>矩形</span></button>
          <button type="button" class="img-lb-sub-btn" data-lb-shape="arrow">${_LB_ICONS.arrowDraw}<span>箭头</span></button>
          <button type="button" class="img-lb-sub-btn" data-lb-shape="pen">${_LB_ICONS.pen}<span>画笔</span></button>
          <button type="button" class="img-lb-sub-btn" data-lb-shape="text">${_LB_ICONS.text}<span>文字</span></button>
        </div>
        <span class="img-lb-sep" aria-hidden="true"></span>
        <div class="img-lb-sub-grp" role="radiogroup" aria-label="标注颜色">
          <button type="button" class="img-lb-swatch is-c-red is-active" data-lb-color="red" aria-label="红色"></button>
          <button type="button" class="img-lb-swatch is-c-amber" data-lb-color="amber" aria-label="橙色"></button>
          <button type="button" class="img-lb-swatch is-c-blue" data-lb-color="blue" aria-label="蓝色"></button>
          <button type="button" class="img-lb-swatch is-c-green" data-lb-color="green" aria-label="绿色"></button>
          <button type="button" class="img-lb-swatch is-c-white" data-lb-color="white" aria-label="白色"></button>
        </div>
        <span class="img-lb-sep" aria-hidden="true"></span>
        <div class="img-lb-sub-grp">
          <button type="button" class="img-lb-sub-btn" data-lb-stroke="sm">细</button>
          <button type="button" class="img-lb-sub-btn is-active" data-lb-stroke="md">中</button>
          <button type="button" class="img-lb-sub-btn" data-lb-stroke="lg">粗</button>
        </div>
      </div>
      <div class="img-lb-subbar" data-lb-subbar="comment" hidden>
        <span class="img-lb-sub-hint">点击或框选区域添加编号批注，发送时自动汇总给 Agent</span>
        <span class="img-lb-sub-count" data-lb-comment-count="1">已标 0 条</span>
        <button type="button" class="img-lb-sub-btn" data-lb-action="clear-comments">清空批注</button>
      </div>
      <div class="img-lb-subbar" data-lb-subbar="erase" hidden>
        <div class="img-lb-sub-grp">
          <button type="button" class="img-lb-sub-btn is-active" data-lb-erase="mosaic">马赛克</button>
          <button type="button" class="img-lb-sub-btn" data-lb-erase="solid">黑条遮盖</button>
        </div>
        <span class="img-lb-sub-hint">拖拽框选敏感信息区域打码</span>
      </div>
      <div class="img-lb-subbar" data-lb-subbar="crop" hidden>
        <div class="img-lb-sub-grp">
          <button type="button" class="img-lb-sub-btn is-active" data-lb-aspect="free">自由</button>
          <button type="button" class="img-lb-sub-btn" data-lb-aspect="16:9">16:9</button>
          <button type="button" class="img-lb-sub-btn" data-lb-aspect="4:3">4:3</button>
          <button type="button" class="img-lb-sub-btn" data-lb-aspect="1:1">1:1</button>
        </div>
        <span class="img-lb-sep" aria-hidden="true"></span>
        <div class="img-lb-sub-grp">
          <button type="button" class="img-lb-sub-btn is-active" data-lb-scale="1">100%</button>
          <button type="button" class="img-lb-sub-btn" data-lb-scale="0.75">75%</button>
          <button type="button" class="img-lb-sub-btn" data-lb-scale="0.5">50%</button>
        </div>
        <span class="img-lb-sub-count" data-lb-crop-out="1"></span>
        <button type="button" class="img-lb-sub-btn is-primary" data-lb-action="apply-crop">${appUiText('应用')}</button>
        <button type="button" class="img-lb-sub-btn" data-lb-action="cancel-crop">${appUiText('取消')}</button>
      </div>
      <div class="img-lb-dock" role="toolbar" aria-label="图片操作工具栏">
        <button type="button" class="img-lb-dock-btn" data-lb-tool="markup" aria-pressed="false">${_LB_ICONS.markup}<span>标注</span></button>
        <button type="button" class="img-lb-dock-btn" data-lb-tool="comment" aria-pressed="false">${_LB_ICONS.comment}<span>批注</span><i class="img-lb-badge" data-lb-comment-badge="1" hidden>0</i></button>
        <button type="button" class="img-lb-dock-btn" data-lb-tool="erase" aria-pressed="false">${_LB_ICONS.erase}<span>打码</span></button>
        <button type="button" class="img-lb-dock-btn" data-lb-tool="crop" aria-pressed="false">${_LB_ICONS.crop}<span>裁剪缩放</span></button>
        <button type="button" class="img-lb-dock-btn" data-lb-action="rotate" title="顺时针旋转 90° (R)">${_LB_ICONS.rotate}<span>旋转</span></button>
        <span class="img-lb-sep" aria-hidden="true"></span>
        <button type="button" class="img-lb-dock-btn" data-lb-action="undo" title="撤销 (⌘Z)" disabled>${_LB_ICONS.undo}<span>撤销</span></button>
        <button type="button" class="img-lb-dock-btn" data-lb-action="reset" title="还原为原图" hidden>${_LB_ICONS.reset}<span>还原</span></button>
      </div>
      <div class="img-lb-prompt-bar">
        <input type="text" class="img-lb-prompt-input" data-lb-prompt="1" placeholder="针对此图继续追问或说明修改需求…" autocomplete="off">
        <button type="button" class="img-lb-prompt-attach" data-lb-action="attach" title="将图片（含标注与批注）带入当前输入框">${appUiText('带入对话')}</button>
        <button type="button" class="img-lb-prompt-send" data-lb-action="send" title="附带此图直接发送给 Agent (Enter)" aria-label="发送给 Agent">${_LB_ICONS.sendUp}</button>
      </div>
    </footer>
  </div>`;
  show(first.caption,studioHtml);
  modal.classList.add('img-lightbox-modal');
  _imgLbCleanup=mountImageStudioLightbox(modal,gallery,safeName);
}

function mountImageStudioLightbox(modalRoot,gallery,safeName){
  const stage=modalRoot?.querySelector?.('[data-lb-stage="1"]');
  const img=stage?.querySelector?.('.img-lb-img');
  const baseCanvas=stage?.querySelector?.('.img-lb-base-canvas');
  const overlay=stage?.querySelector?.('.img-lb-overlay');
  const cropLayer=stage?.querySelector?.('[data-lb-crop-layer="1"]');
  const cropBox=stage?.querySelector?.('[data-lb-crop-box="1"]');
  const cropSizeEl=stage?.querySelector?.('[data-lb-crop-size="1"]');
  const commentPop=stage?.querySelector?.('[data-lb-comment-pop="1"]');
  const commentTitleEl=stage?.querySelector?.('[data-lb-comment-title="1"]');
  const commentInput=stage?.querySelector?.('[data-lb-comment-input="1"]');
  const textPop=stage?.querySelector?.('[data-lb-text-pop="1"]');
  const textInput=stage?.querySelector?.('[data-lb-text-input="1"]');
  if(!stage||!img||!baseCanvas||!overlay)return()=>{};

  const titleEl=modalRoot.querySelector('.img-lb-title');
  const dimEl=modalRoot.querySelector('[data-lb-dim="1"]');
  const editedEl=modalRoot.querySelector('[data-lb-edited="1"]');
  const navIdxEl=modalRoot.querySelector('[data-lb-nav-idx="1"]');
  const pctBtn=modalRoot.querySelector('.img-lb-pct');
  const widthBtn=modalRoot.querySelector('[data-lb-zoom="width"]');
  const actualBtn=modalRoot.querySelector('[data-lb-zoom="actual"]');
  const undoBtn=modalRoot.querySelector('[data-lb-action="undo"]');
  const resetBtn=modalRoot.querySelector('[data-lb-action="reset"]');
  const commentBadge=modalRoot.querySelector('[data-lb-comment-badge="1"]');
  const commentCountEl=modalRoot.querySelector('[data-lb-comment-count="1"]');
  const cropOutEl=modalRoot.querySelector('[data-lb-crop-out="1"]');
  const promptInput=modalRoot.querySelector('[data-lb-prompt="1"]');
  const attachBtn=modalRoot.querySelector('[data-lb-action="attach"]');
  const sendBtn=modalRoot.querySelector('[data-lb-action="send"]');

  let curIdx=gallery.index||0;
  let curItem=gallery.items[curIdx]||{url:img.getAttribute('src')||'',caption:img.alt||'图片预览'};
  let curW=0,curH=0,scale=1,tx=0,ty=0,fitScale=1,fitWidthScale=1,minScale=0.25,maxScale=5,initialized=false;
  let gestureActive=false,gestureStartScale=1;
  const activePointers=new Map();
  let dragActive=false,dragStartX=0,dragStartY=0,origTx=0,origTy=0,pinchStartDist=0,pinchStartScale=1;
  let spacePan=false;

  let activeTool='';
  let markupShape='rect';
  let markupColor='red';
  let markupStroke='md';
  let eraseMode='mosaic';
  let cropAspect='free';
  let cropScale=1;
  let hasWorkBase=false;
  let ops=[];
  let undoStack=[];
  let draftOp=null;
  let drawing=false;
  let cropRect=null;
  let cropDrag=null;
  let editingCommentId='';
  let pendingTextPt=null;
  let busyExport=false;

  const baseSource=()=>hasWorkBase?baseCanvas:img;
  const isEdited=()=>hasWorkBase||ops.length>0;
  const cloneCanvas=src=>{
    const c=document.createElement('canvas');
    c.width=src.width||curW;c.height=src.height||curH;
    c.getContext('2d')?.drawImage(src,0,0,c.width,c.height);
    return c;
  };
  const scaleUnit=()=>Math.max(1,Math.min(curW||800,curH||600)/420);

  const syncMetaUi=()=>{
    if(dimEl)dimEl.textContent=(curW&&curH)?`${curW} × ${curH}`:'';
    const ed=isEdited();
    if(editedEl)editedEl.hidden=!ed;
    if(resetBtn)resetBtn.hidden=!ed;
    if(undoBtn)undoBtn.disabled=undoStack.length===0;
    const comments=ops.filter(o=>o.kind==='comment');
    if(commentBadge){commentBadge.textContent=String(comments.length);commentBadge.hidden=comments.length===0;}
    if(commentCountEl)commentCountEl.textContent=`已标 ${comments.length} 条`;
    if(promptInput){
      promptInput.placeholder=comments.length
        ?`已附带 ${comments.length} 条批注，可补充说明或直接发送…`
        :(ed?'已包含图片标注/编辑，输入说明后发给 Agent…':'针对此图继续追问或说明修改需求…');
    }
    if(cropOutEl&&cropRect){
      const ow=Math.max(1,Math.round(cropRect.w*cropScale));
      const oh=Math.max(1,Math.round(cropRect.h*cropScale));
      cropOutEl.textContent=`输出 ${ow} × ${oh}`;
    }
  };

  const computeMetrics=()=>{
    const sw=stage.clientWidth,sh=stage.clientHeight;
    if(!curW||!curH||sw<16||sh<16)return false;
    fitScale=Math.min(1,Math.max(0.05,(sw-32)/curW),Math.max(0.05,(sh-32)/curH));
    fitWidthScale=Math.min(2,Math.max(fitScale,(sw-32)/curW));
    minScale=Math.min(fitScale*0.5,0.25);
    maxScale=Math.max(fitScale*10,5);
    return true;
  };

  const clampPan=()=>{
    const sw=stage.clientWidth,sh=stage.clientHeight;
    const rw=curW*scale,rh=curH*scale,m=16;
    if(rw<=sw)tx=(sw-rw)/2;
    else tx=Math.min(m,Math.max(sw-rw-m,tx));
    if(rh<=sh)ty=(sh-rh)/2;
    else ty=Math.min(m,Math.max(sh-rh-m,ty));
  };

  const syncCropBoxUi=()=>{
    if(!cropLayer||!cropBox||!cropRect||activeTool!=='crop')return;
    const lx=tx+cropRect.x*scale;
    const ly=ty+cropRect.y*scale;
    const lw=Math.max(16,cropRect.w*scale);
    const lh=Math.max(16,cropRect.h*scale);
    cropBox.style.left=lx.toFixed(1)+'px';
    cropBox.style.top=ly.toFixed(1)+'px';
    cropBox.style.width=lw.toFixed(1)+'px';
    cropBox.style.height=lh.toFixed(1)+'px';
    const ow=Math.max(1,Math.round(cropRect.w*cropScale));
    const oh=Math.max(1,Math.round(cropRect.h*cropScale));
    if(cropSizeEl)cropSizeEl.textContent=`${ow} × ${oh}`;
    if(cropOutEl)cropOutEl.textContent=`输出 ${ow} × ${oh}`;
  };

  const applyTransform=()=>{
    if(!initialized)return;
    clampPan();
    const tf=`translate3d(${tx.toFixed(2)}px, ${ty.toFixed(2)}px, 0) scale(${scale.toFixed(5)})`;
    img.style.width=curW+'px';
    img.style.height=curH+'px';
    img.style.transform=tf;
    baseCanvas.style.width=curW+'px';
    baseCanvas.style.height=curH+'px';
    baseCanvas.style.transform=tf;
    overlay.style.width=curW+'px';
    overlay.style.height=curH+'px';
    overlay.style.transform=tf;
    const sw=stage.clientWidth,sh=stage.clientHeight;
    stage.classList.toggle('is-zoomed',!activeTool&&(curW*scale>sw+2||curH*scale>sh+2));
    if(pctBtn)pctBtn.textContent=Math.round(scale*100)+'%';
    if(widthBtn)widthBtn.classList.toggle('is-active',Math.abs(scale-fitWidthScale)<0.025&&Math.abs(fitWidthScale-fitScale)>0.02);
    if(actualBtn)actualBtn.classList.toggle('is-active',Math.abs(scale-1)<0.025&&fitScale<0.98);
    syncCropBoxUi();
  };

  const resetToFit=()=>{
    if(!computeMetrics())return;
    scale=fitScale;
    tx=(stage.clientWidth-curW*scale)/2;
    ty=(stage.clientHeight-curH*scale)/2;
    initialized=true;
    stage.classList.remove('is-loading');
    applyTransform();
  };

  const setPresetMode=mode=>{
    if(!initialized&&!computeMetrics())return;
    const sw=stage.clientWidth,sh=stage.clientHeight;
    if(mode==='fit'){resetToFit();return;}
    if(mode==='width'){
      scale=Math.min(maxScale,Math.max(minScale,fitWidthScale));
      tx=(sw-curW*scale)/2;
      ty=curH*scale>sh?16:(sh-curH*scale)/2;
      initialized=true;stage.classList.remove('is-loading');applyTransform();return;
    }
    if(mode==='actual'){
      scale=Math.min(maxScale,Math.max(minScale,1));
      tx=(sw-curW*scale)/2;
      ty=curH*scale>sh?16:(sh-curH*scale)/2;
      initialized=true;stage.classList.remove('is-loading');applyTransform();
    }
  };

  const zoomAt=(clientX,clientY,nextScale)=>{
    if(!initialized)return;
    const rect=stage.getBoundingClientRect();
    const px=clientX-rect.left,py=clientY-rect.top;
    const clamped=Math.min(maxScale,Math.max(minScale,nextScale));
    const ix=(px-tx)/scale,iy=(py-ty)/scale;
    scale=clamped;
    tx=px-ix*scale;
    ty=py-iy*scale;
    applyTransform();
  };

  const zoomByCenter=factor=>{
    const rect=stage.getBoundingClientRect();
    zoomAt(rect.left+rect.width/2,rect.top+rect.height/2,scale*factor);
  };

  const clientToImg=(clientX,clientY)=>{
    const rect=stage.getBoundingClientRect();
    const x=(clientX-rect.left-tx)/scale;
    const y=(clientY-rect.top-ty)/scale;
    return {x:Math.max(0,Math.min(curW,x)),y:Math.max(0,Math.min(curH,y))};
  };

  const imgToStage=(ix,iy)=>({x:tx+ix*scale,y:ty+iy*scale});

  const drawOp=(ctx,op,srcBmp)=>{
    const u=scaleUnit();
    ctx.save();
    if(op.kind==='erase'){
      const rx=Math.round(Math.min(op.x,op.x+op.w));
      const ry=Math.round(Math.min(op.y,op.y+op.h));
      const rw=Math.max(1,Math.round(Math.abs(op.w)));
      const rh=Math.max(1,Math.round(Math.abs(op.h)));
      if(op.mode==='solid'){
        ctx.fillStyle='#111215';
        ctx.fillRect(rx,ry,rw,rh);
      }else{
        const blk=Math.max(8,Math.round(u*7));
        const sw=Math.max(1,Math.ceil(rw/blk));
        const sh=Math.max(1,Math.ceil(rh/blk));
        const tmp=document.createElement('canvas');
        tmp.width=sw;tmp.height=sh;
        const tctx=tmp.getContext('2d');
        if(tctx&&srcBmp){
          tctx.imageSmoothingEnabled=true;
          tctx.drawImage(srcBmp,rx,ry,rw,rh,0,0,sw,sh);
          ctx.imageSmoothingEnabled=false;
          ctx.drawImage(tmp,0,0,sw,sh,rx,ry,rw,rh);
        }
      }
      ctx.restore();
      return;
    }
    const color=_LB_COLORS[op.color]||op.color||'#EF4444';
    const lw=(op.width||4)*u;
    ctx.strokeStyle=color;
    ctx.fillStyle=color;
    ctx.lineWidth=lw;
    ctx.lineCap='round';
    ctx.lineJoin='round';
    if(op.kind==='rect'){
      ctx.strokeRect(op.x,op.y,op.w,op.h);
    }else if(op.kind==='arrow'){
      const dx=op.x2-op.x1,dy=op.y2-op.y1;
      const ang=Math.atan2(dy,dx);
      const head=Math.max(12*u,lw*3.4);
      ctx.beginPath();
      ctx.moveTo(op.x1,op.y1);
      ctx.lineTo(op.x2,op.y2);
      ctx.stroke();
      ctx.beginPath();
      ctx.moveTo(op.x2,op.y2);
      ctx.lineTo(op.x2-head*Math.cos(ang-Math.PI/6),op.y2-head*Math.sin(ang-Math.PI/6));
      ctx.lineTo(op.x2-head*Math.cos(ang+Math.PI/6),op.y2-head*Math.sin(ang+Math.PI/6));
      ctx.closePath();
      ctx.fill();
    }else if(op.kind==='pen'&&op.points?.length){
      ctx.beginPath();
      ctx.moveTo(op.points[0].x,op.points[0].y);
      for(let i=1;i<op.points.length;i++)ctx.lineTo(op.points[i].x,op.points[i].y);
      ctx.stroke();
    }else if(op.kind==='text'&&op.text){
      const fs=Math.max(16,Math.round((op.size||18)*u));
      ctx.font=`600 ${fs}px -apple-system,BlinkMacSystemFont,"SF Pro Text","PingFang SC",sans-serif`;
      ctx.textBaseline='top';
      const padX=Math.round(6*u),padY=Math.round(3*u);
      const tw=ctx.measureText(op.text).width;
      ctx.fillStyle='rgba(15,17,21,0.78)';
      ctx.fillRect(op.x-padX,op.y-padY,tw+padX*2,fs+padY*2);
      ctx.fillStyle=color;
      ctx.fillText(op.text,op.x,op.y);
    }else if(op.kind==='comment'){
      const hasBox=Math.abs(op.w)>10&&Math.abs(op.h)>10;
      const bx=hasBox?Math.min(op.x,op.x+op.w):op.x;
      const by=hasBox?Math.min(op.y,op.y+op.h):op.y;
      const bw=Math.abs(op.w),bh=Math.abs(op.h);
      if(hasBox){
        ctx.fillStyle='rgba(239,68,68,0.10)';
        ctx.fillRect(bx,by,bw,bh);
        ctx.strokeStyle='#EF4444';
        ctx.lineWidth=Math.max(2.5,3*u);
        ctx.strokeRect(bx,by,bw,bh);
      }
      const r=Math.max(12,13*u);
      const cx=hasBox?Math.max(r+2,bx):Math.max(r+2,Math.min(curW-r-2,op.x));
      const cy=hasBox?Math.max(r+2,by):Math.max(r+2,Math.min(curH-r-2,op.y));
      ctx.beginPath();
      ctx.arc(cx,cy,r,0,Math.PI*2);
      ctx.fillStyle='#EF4444';
      ctx.fill();
      ctx.lineWidth=Math.max(2,2*u);
      ctx.strokeStyle='#FFFFFF';
      ctx.stroke();
      ctx.fillStyle='#FFFFFF';
      ctx.font=`700 ${Math.round(r*1.12)}px -apple-system,BlinkMacSystemFont,sans-serif`;
      ctx.textAlign='center';
      ctx.textBaseline='middle';
      ctx.fillText(String(op.num||1),cx,cy+0.5);
    }
    ctx.restore();
  };

  const renderOverlay=()=>{
    if(!curW||!curH)return;
    if(overlay.width!==curW||overlay.height!==curH){overlay.width=curW;overlay.height=curH;}
    const ctx=overlay.getContext('2d');
    if(!ctx)return;
    ctx.clearRect(0,0,curW,curH);
    const src=baseSource();
    for(const op of ops)drawOp(ctx,op,src);
    if(draftOp)drawOp(ctx,draftOp,src);
    syncMetaUi();
  };

  const renumberComments=()=>{
    let n=1;
    for(const o of ops){if(o.kind==='comment')o.num=n++;}
  };

  const exportCompositeCanvas=(scaleFactor=1)=>{
    const ow=Math.max(1,Math.round(curW*scaleFactor));
    const oh=Math.max(1,Math.round(curH*scaleFactor));
    const out=document.createElement('canvas');
    out.width=ow;out.height=oh;
    const ctx=out.getContext('2d');
    if(!ctx)return out;
    ctx.imageSmoothingEnabled=true;
    ctx.imageSmoothingQuality='high';
    ctx.drawImage(baseSource(),0,0,ow,oh);
    if(ops.length>0)ctx.drawImage(overlay,0,0,ow,oh);
    return out;
  };

  const hidePopovers=()=>{
    if(commentPop)commentPop.hidden=true;
    if(textPop)textPop.hidden=true;
    editingCommentId='';
    pendingTextPt=null;
  };

  const positionPopover=(pop,ix,iy)=>{
    if(!pop)return;
    const pt=imgToStage(ix,iy);
    const sw=stage.clientWidth,sh=stage.clientHeight;
    pop.hidden=false;
    const pw=pop.offsetWidth||264,ph=pop.offsetHeight||112;
    const left=Math.max(12,Math.min(sw-pw-12,pt.x+14));
    const top=Math.max(12,Math.min(sh-ph-12,pt.y-12));
    pop.style.left=left.toFixed(0)+'px';
    pop.style.top=top.toFixed(0)+'px';
  };

  const openCommentEditor=op=>{
    if(!op||!commentPop||!commentInput)return;
    hidePopovers();
    editingCommentId=op.id;
    if(commentTitleEl)commentTitleEl.textContent=`批注 #${op.num}`;
    commentInput.value=op.text||'';
    positionPopover(commentPop,op.x+(op.w>0?op.w:0),op.y);
    commentInput.focus({preventScroll:true});
  };

  const openTextEditor=pt=>{
    if(!textPop||!textInput)return;
    hidePopovers();
    pendingTextPt=pt;
    textInput.value='';
    positionPopover(textPop,pt.x,pt.y);
    textInput.focus({preventScroll:true});
  };

  const initCropRect=aspect=>{
    cropAspect=aspect||'free';
    if(!curW||!curH)return;
    if(cropAspect==='free'){
      const padX=Math.round(curW*0.06),padY=Math.round(curH*0.06);
      cropRect={x:padX,y:padY,w:Math.max(24,curW-padX*2),h:Math.max(24,curH-padY*2)};
    }else{
      const [rw,rh]=cropAspect.split(':').map(Number);
      const ratio=(rw&&rh)?rw/rh:1;
      let w=curW*0.86,h=w/ratio;
      if(h>curH*0.86){h=curH*0.86;w=h*ratio;}
      cropRect={x:Math.round((curW-w)/2),y:Math.round((curH-h)/2),w:Math.max(24,Math.round(w)),h:Math.max(24,Math.round(h))};
    }
    syncCropBoxUi();
  };

  const setActiveTool=tool=>{
    hidePopovers();
    const next=(activeTool===tool)?'':tool;
    activeTool=next;
    stage.dataset.lbMode=activeTool||'view';
    for(const b of modalRoot.querySelectorAll('[data-lb-tool]')){
      const on=b.dataset.lbTool===activeTool;
      b.classList.toggle('is-active',on);
      b.setAttribute('aria-pressed',on?'true':'false');
    }
    for(const sb of modalRoot.querySelectorAll('[data-lb-subbar]')){
      sb.hidden=sb.dataset.lbSubbar!==activeTool;
    }
    if(cropLayer)cropLayer.hidden=activeTool!=='crop';
    if(activeTool==='crop'){
      cropScale=1;
      for(const b of modalRoot.querySelectorAll('[data-lb-scale]'))b.classList.toggle('is-active',b.dataset.lbScale==='1');
      for(const b of modalRoot.querySelectorAll('[data-lb-aspect]'))b.classList.toggle('is-active',b.dataset.lbAspect==='free');
      initCropRect('free');
    }
    applyTransform();
  };

  const pushBaseUndo=()=>{
    undoStack.push({
      kind:'base',
      prevHasBase:hasWorkBase,
      prevCanvas:hasWorkBase?cloneCanvas(baseCanvas):null,
      prevW:curW,
      prevH:curH,
      prevOps:ops.map(o=>({...o,points:o.points?o.points.map(p=>({...p})):undefined})),
    });
  };

  const applyRotate=()=>{
    if(!curW||!curH)return;
    hidePopovers();
    pushBaseUndo();
    const comp=exportCompositeCanvas(1);
    const nw=comp.height,nh=comp.width;
    baseCanvas.width=nw;baseCanvas.height=nh;
    const bctx=baseCanvas.getContext('2d');
    if(bctx){
      bctx.save();
      bctx.translate(nw/2,nh/2);
      bctx.rotate(Math.PI/2);
      bctx.drawImage(comp,-comp.width/2,-comp.height/2);
      bctx.restore();
    }
    hasWorkBase=true;
    baseCanvas.hidden=false;
    stage.classList.add('has-work-base');
    curW=nw;curH=nh;
    ops=[];draftOp=null;
    if(activeTool==='crop')initCropRect(cropAspect);
    renderOverlay();
    resetToFit();
  };

  const applyCropAndResize=()=>{
    if(!cropRect||!curW||!curH)return;
    hidePopovers();
    pushBaseUndo();
    const comp=exportCompositeCanvas(1);
    const sx=Math.max(0,Math.round(cropRect.x));
    const sy=Math.max(0,Math.round(cropRect.y));
    const sw=Math.max(1,Math.min(curW-sx,Math.round(cropRect.w)));
    const sh=Math.max(1,Math.min(curH-sy,Math.round(cropRect.h)));
    const nw=Math.max(1,Math.round(sw*cropScale));
    const nh=Math.max(1,Math.round(sh*cropScale));
    baseCanvas.width=nw;baseCanvas.height=nh;
    const bctx=baseCanvas.getContext('2d');
    if(bctx){
      bctx.imageSmoothingEnabled=true;
      bctx.imageSmoothingQuality='high';
      bctx.drawImage(comp,sx,sy,sw,sh,0,0,nw,nh);
    }
    hasWorkBase=true;
    baseCanvas.hidden=false;
    stage.classList.add('has-work-base');
    curW=nw;curH=nh;
    ops=[];draftOp=null;
    setActiveTool('');
    renderOverlay();
    resetToFit();
    toast(`已应用裁剪缩放 (${nw} × ${nh})`);
  };

  const performUndo=()=>{
    if(!undoStack.length)return;
    hidePopovers();
    const entry=undoStack.pop();
    if(entry.kind==='op'){
      ops=ops.filter(o=>o.id!==entry.id);
      renumberComments();
      renderOverlay();
    }else if(entry.kind==='ops-batch'){
      ops=entry.prevOps;
      renumberComments();
      renderOverlay();
    }else if(entry.kind==='base'){
      hasWorkBase=entry.prevHasBase;
      curW=entry.prevW;curH=entry.prevH;
      ops=entry.prevOps||[];
      if(hasWorkBase&&entry.prevCanvas){
        baseCanvas.width=curW;baseCanvas.height=curH;
        baseCanvas.getContext('2d')?.drawImage(entry.prevCanvas,0,0);
        baseCanvas.hidden=false;
        stage.classList.add('has-work-base');
      }else{
        baseCanvas.hidden=true;
        stage.classList.remove('has-work-base');
      }
      renumberComments();
      renderOverlay();
      resetToFit();
    }
  };

  const resetAllEdits=()=>{
    hidePopovers();
    hasWorkBase=false;
    baseCanvas.hidden=true;
    stage.classList.remove('has-work-base');
    ops=[];undoStack=[];draftOp=null;
    curW=img.naturalWidth||img.width||0;
    curH=img.naturalHeight||img.height||0;
    setActiveTool('');
    renderOverlay();
    resetToFit();
    toast('已还原为原图');
  };

  const copyImageToClipboard=async()=>{
    if(!curW||!curH)return;
    try{
      const edited=isEdited();
      const comp=exportCompositeCanvas(1);
      await writeClipboardPng(()=>comp);
      toast(edited?'已复制编辑后的图片到剪贴板':'已复制原图到剪贴板');
    }catch(err){
      toast(err?.message||'复制图片失败');
    }
  };

  const uploadCurrentImage=async(targetLine)=>{
    const comp=exportCompositeCanvas(1);
    const dataUrl=comp.toDataURL('image/png');
    const baseName=safeName(curItem.caption||'image').replace(/\.(png|jpe?g|webp|gif)$/i,'');
    const filename=(isEdited()?`${baseName}_annotated`:baseName)+'.png';
    return await api('/api/office/upload',{
      line:targetLine||line||defaultFallbackLine(),
      filename,
      data_base64:dataUrl,
    });
  };

  const triggerSameOriginDownload=(dlUrl,dlName)=>{
    const a=document.createElement('a');
    a.href=dlUrl;
    a.download=dlName;
    document.body.appendChild(a);
    a.click();
    a.remove();
  };

  const downloadImage=async()=>{
    if(busyExport)return;
    const dlName=safeName(curItem.caption||'image');
    if(!isEdited()){
      triggerSameOriginDownload(curItem.url,dlName);
      return;
    }
    busyExport=true;
    try{
      const uploaded=await uploadCurrentImage();
      triggerSameOriginDownload(uploaded.url,uploaded.filename||`${dlName}_edited.png`);
      toast('已开始下载编辑后的图片');
    }catch(err){
      toast(err?.message||'导出下载失败');
    }finally{
      busyExport=false;
    }
  };

  const dispatchToComposer=async(autoSend)=>{
    if(busyExport||!curW||!curH)return;
    const target=_detectActiveComposerTarget();
    const comments=ops.filter(o=>o.kind==='comment');
    const typed=String(promptInput?.value||'').trim();
    const lines=[];
    if(comments.length){
      lines.push('针对截图中的编号批注：');
      comments.forEach(c=>lines.push(`${c.num}. ${c.text||'请查看此标注位置'}`));
    }
    if(typed)lines.push(typed);
    const composedText=lines.join('\n').trim();
    busyExport=true;
    if(attachBtn)attachBtn.disabled=true;
    if(sendBtn)sendBtn.disabled=true;
    try{
      const uploaded=await uploadCurrentImage(target.line);
      if(target.ensureBotChat&&typeof botState!=='undefined'){
        botState.rightMode='chat';
        botState.selectedMatterId='';
        botState.selectedNodeId='';
        botState.activeDetail=null;
      }else if(target.switchToAgent){
        if(target.formId==='agentForm'){
          leaveDetail();
          canvasTask=null;
          sessionTarget=null;
          page='agent';
          if(typeof ensureActiveThread==='function')await ensureActiveThread(false,false);
          if(!activeThread)activeThread=makeDraftThread(target.line||line);
          _recordNavTrace('dispatchToComposer',{toPage:'agent'});
        }else if(typeof switchMainMode==='function'){
          await switchMainMode('agent');
        }
      }
      if(typeof addComposerAttachment==='function'){
        addComposerAttachment(target.scope,uploaded,target.scopeKey||target.taskId,target.line);
      }else{
        const bucket=typeof getComposerAttBucket==='function'?getComposerAttBucket(target.scope,target.scopeKey||target.taskId):null;
        if(bucket){
          bucket.items=bucket.items||[];
          if(target.scope==='agent')bucket.line=target.line;
          if(target.scope==='followup'||target.scope==='supplement')bucket.taskId=target.taskId||bucket.taskId||'';
          bucket.items.push(uploaded);
        }
      }
      close();
      render();
      const inputEl=document.getElementById(target.inputId);
      if(inputEl&&composedText){
        const prev=String(inputEl.value||'').trim();
        inputEl.value=prev?(prev+'\n'+composedText):composedText;
        inputEl.dispatchEvent(new Event('input',{bubbles:true}));
      }
      if(autoSend){
        const formEl=document.getElementById(target.formId);
        if(formEl&&typeof formEl.requestSubmit==='function'){
          formEl.requestSubmit();
          return;
        }
      }
      inputEl?.focus?.({preventScroll:true});
      toast(isEdited()?'已将标注图片带入输入框':'已将图片带入输入框');
    }catch(err){
      toast(err?.message||'带入对话失败');
    }finally{
      busyExport=false;
      if(attachBtn)attachBtn.disabled=false;
      if(sendBtn)sendBtn.disabled=false;
    }
  };

  const switchGallery=delta=>{
    if(gallery.items.length<=1)return;
    hidePopovers();
    curIdx=(curIdx+delta+gallery.items.length)%gallery.items.length;
    curItem=gallery.items[curIdx];
    hasWorkBase=false;
    baseCanvas.hidden=true;
    stage.classList.remove('has-work-base');
    ops=[];undoStack=[];draftOp=null;
    setActiveTool('');
    if(titleEl){titleEl.textContent=curItem.caption;titleEl.title=curItem.caption;}
    if(navIdxEl)navIdxEl.textContent=`${curIdx+1} / ${gallery.items.length}`;
    initialized=false;
    stage.classList.add('is-loading');
    img.src=curItem.url;
    img.alt=curItem.caption;
    if(img.complete&&img.naturalWidth>0)onImgLoad();
  };

  const onImgLoad=()=>{
    curW=img.naturalWidth||img.width||0;
    curH=img.naturalHeight||img.height||0;
    if(curW>0&&curH>0){
      overlay.width=curW;overlay.height=curH;
      renderOverlay();
      resetToFit();
    }
  };

  const onWheel=ev=>{
    ev.preventDefault();
    if(!initialized)return;
    if(ev.ctrlKey||ev.metaKey){
      if(gestureActive)return;
      const delta=Math.max(-80,Math.min(80,ev.deltaY));
      zoomAt(ev.clientX,ev.clientY,scale*Math.exp(-delta*0.01));
      return;
    }
    const sw=stage.clientWidth,sh=stage.clientHeight;
    const overflowing=curW*scale>sw+2||curH*scale>sh+2;
    if(overflowing){
      tx-=ev.deltaX;ty-=ev.deltaY;applyTransform();return;
    }
    if(ev.deltaMode===1){
      const delta=Math.max(-4,Math.min(4,ev.deltaY));
      zoomAt(ev.clientX,ev.clientY,scale*Math.exp(-delta*0.14));
    }
  };

  const eventCenter=ev=>{
    const rect=stage.getBoundingClientRect();
    const cx=Number.isFinite(ev.clientX)&&ev.clientX>0?ev.clientX:(rect.left+rect.width/2);
    const cy=Number.isFinite(ev.clientY)&&ev.clientY>0?ev.clientY:(rect.top+rect.height/2);
    return[cx,cy];
  };
  const onGestureStart=ev=>{ev.preventDefault();if(!initialized)return;gestureActive=true;gestureStartScale=scale;};
  const onGestureChange=ev=>{ev.preventDefault();if(!initialized)return;const[cx,cy]=eventCenter(ev);const gScale=Number(ev.scale);if(Number.isFinite(gScale)&&gScale>0)zoomAt(cx,cy,(gestureActive?gestureStartScale:scale)*gScale);};
  const onGestureEnd=ev=>{ev.preventDefault();gestureActive=false;};

  const hitCommentPin=pt=>{
    const hitR=Math.max(16,18*scaleUnit());
    for(let i=ops.length-1;i>=0;i--){
      const o=ops[i];
      if(o.kind!=='comment')continue;
      const hasBox=Math.abs(o.w)>10&&Math.abs(o.h)>10;
      const cx=hasBox?Math.min(o.x,o.x+o.w):o.x;
      const cy=hasBox?Math.min(o.y,o.y+o.h):o.y;
      if(Math.hypot(pt.x-cx,pt.y-cy)<=hitR)return o;
    }
    return null;
  };

  const onPointerDown=ev=>{
    if(!initialized)return;
    if(ev.target?.closest?.('.img-lb-pop'))return;
    if(ev.pointerType==='touch'){
      activePointers.set(ev.pointerId,{x:ev.clientX,y:ev.clientY});
      if(activePointers.size===2){
        const[p1,p2]=Array.from(activePointers.values());
        pinchStartDist=Math.max(1,Math.hypot(p2.x-p1.x,p2.y-p1.y));
        pinchStartScale=scale;
        dragActive=false;drawing=false;draftOp=null;
        return;
      }
    }
    if(ev.button!==undefined&&ev.button!==0&&ev.pointerType!=='touch')return;

    if(activeTool==='crop'&&!spacePan){
      const handleEl=ev.target?.closest?.('[data-crop-h]');
      const inBox=ev.target?.closest?.('[data-lb-crop-box="1"]');
      if(handleEl||inBox){
        ev.preventDefault();
        cropDrag={
          mode:handleEl?handleEl.dataset.cropH:'move',
          startX:ev.clientX,startY:ev.clientY,
          orig:{...cropRect},
        };
        stage.setPointerCapture?.(ev.pointerId);
      }
      return;
    }

    if((activeTool==='markup'||activeTool==='comment'||activeTool==='erase')&&!spacePan){
      ev.preventDefault();
      hidePopovers();
      const pt=clientToImg(ev.clientX,ev.clientY);
      if(activeTool==='comment'){
        const hit=hitCommentPin(pt);
        if(hit){openCommentEditor(hit);return;}
        drawing=true;
        const nextNum=ops.filter(o=>o.kind==='comment').length+1;
        draftOp={id:'op_'+Date.now()+'_'+Math.random().toString(36).slice(2,6),kind:'comment',num:nextNum,x:pt.x,y:pt.y,w:0,h:0,text:''};
        stage.setPointerCapture?.(ev.pointerId);
        renderOverlay();
        return;
      }
      if(activeTool==='markup'&&markupShape==='text'){
        openTextEditor(pt);
        return;
      }
      drawing=true;
      const id='op_'+Date.now()+'_'+Math.random().toString(36).slice(2,6);
      const wVal=_LB_WIDTHS[markupStroke]||4.5;
      if(activeTool==='erase'){
        draftOp={id,kind:'erase',mode:eraseMode,x:pt.x,y:pt.y,w:0,h:0};
      }else if(markupShape==='rect'){
        draftOp={id,kind:'rect',x:pt.x,y:pt.y,w:0,h:0,color:markupColor,width:wVal};
      }else if(markupShape==='arrow'){
        draftOp={id,kind:'arrow',x1:pt.x,y1:pt.y,x2:pt.x,y2:pt.y,color:markupColor,width:wVal};
      }else if(markupShape==='pen'){
        draftOp={id,kind:'pen',points:[pt],color:markupColor,width:wVal};
      }
      stage.setPointerCapture?.(ev.pointerId);
      renderOverlay();
      return;
    }

    const sw=stage.clientWidth,sh=stage.clientHeight;
    const overflowing=curW*scale>sw+2||curH*scale>sh+2;
    if(!overflowing&&!spacePan)return;
    dragActive=true;
    dragStartX=ev.clientX;dragStartY=ev.clientY;
    origTx=tx;origTy=ty;
    stage.classList.add('is-panning');
    stage.setPointerCapture?.(ev.pointerId);
  };

  const onPointerMove=ev=>{
    if(ev.pointerType==='touch'&&activePointers.has(ev.pointerId)){
      activePointers.set(ev.pointerId,{x:ev.clientX,y:ev.clientY});
      if(activePointers.size===2&&pinchStartDist>0){
        const[p1,p2]=Array.from(activePointers.values());
        const dist=Math.hypot(p2.x-p1.x,p2.y-p1.y);
        zoomAt((p1.x+p2.x)/2,(p1.y+p2.y)/2,pinchStartScale*(dist/pinchStartDist));
        return;
      }
    }
    if(cropDrag&&cropRect){
      const dx=(ev.clientX-cropDrag.startX)/scale;
      const dy=(ev.clientY-cropDrag.startY)/scale;
      const o=cropDrag.orig;
      const minSz=24;
      let {x,y,w,h}=o;
      if(cropDrag.mode==='move'){
        x=Math.max(0,Math.min(curW-w,o.x+dx));
        y=Math.max(0,Math.min(curH-h,o.y+dy));
      }else{
        if(cropDrag.mode.includes('e'))w=Math.max(minSz,Math.min(curW-o.x,o.w+dx));
        if(cropDrag.mode.includes('s'))h=Math.max(minSz,Math.min(curH-o.y,o.h+dy));
        if(cropDrag.mode.includes('w')){
          const nx=Math.max(0,Math.min(o.x+o.w-minSz,o.x+dx));
          w=o.w+(o.x-nx);x=nx;
        }
        if(cropDrag.mode.includes('n')){
          const ny=Math.max(0,Math.min(o.y+o.h-minSz,o.y+dy));
          h=o.h+(o.y-ny);y=ny;
        }
        if(cropAspect!=='free'){
          const [rw,rh]=cropAspect.split(':').map(Number);
          if(rw&&rh){
            const ratio=rw/rh;
            h=Math.min(curH-y,Math.max(minSz,w/ratio));
            w=Math.min(curW-x,h*ratio);
          }
        }
      }
      cropRect={x,y,w,h};
      syncCropBoxUi();
      return;
    }
    if(drawing&&draftOp){
      const pt=clientToImg(ev.clientX,ev.clientY);
      if(draftOp.kind==='rect'||draftOp.kind==='erase'||draftOp.kind==='comment'){
        draftOp.w=pt.x-draftOp.x;
        draftOp.h=pt.y-draftOp.y;
      }else if(draftOp.kind==='arrow'){
        draftOp.x2=pt.x;draftOp.y2=pt.y;
      }else if(draftOp.kind==='pen'){
        draftOp.points.push(pt);
      }
      renderOverlay();
      return;
    }
    if(!dragActive)return;
    tx=origTx+(ev.clientX-dragStartX);
    ty=origTy+(ev.clientY-dragStartY);
    applyTransform();
  };

  const endPointer=ev=>{
    if(ev.pointerType==='touch')activePointers.delete(ev.pointerId);
    if(activePointers.size<2)pinchStartDist=0;
    if(cropDrag){
      cropDrag=null;
      try{if(stage.hasPointerCapture?.(ev.pointerId))stage.releasePointerCapture(ev.pointerId);}catch{}
      return;
    }
    if(drawing&&draftOp){
      drawing=false;
      try{if(stage.hasPointerCapture?.(ev.pointerId))stage.releasePointerCapture(ev.pointerId);}catch{}
      const op=draftOp;draftOp=null;
      const valid=op.kind==='comment'
        ||(op.kind==='pen'&&op.points.length>=2)
        ||(op.kind==='arrow'&&Math.hypot(op.x2-op.x1,op.y2-op.y1)>=4)
        ||((op.kind==='rect'||op.kind==='erase')&&Math.abs(op.w)>=4&&Math.abs(op.h)>=4);
      if(valid){
        ops.push(op);
        undoStack.push({kind:'op',id:op.id});
        renumberComments();
        renderOverlay();
        if(op.kind==='comment')openCommentEditor(op);
      }else{
        renderOverlay();
      }
      return;
    }
    if(dragActive){
      dragActive=false;
      stage.classList.remove('is-panning');
      try{if(stage.hasPointerCapture?.(ev.pointerId))stage.releasePointerCapture(ev.pointerId);}catch{}
    }
  };

  const onDblClick=ev=>{
    if(!initialized||activeTool)return;
    if(Math.abs(scale-fitScale)<=0.025){
      const target=fitScale<0.85?Math.max(fitWidthScale,Math.min(1,fitScale*2.5)):Math.min(maxScale,fitScale*2);
      zoomAt(ev.clientX,ev.clientY,target);
    }else{
      resetToFit();
    }
  };

  const onModalClick=ev=>{
    const zoomBtn=ev.target?.closest?.('[data-lb-zoom]');
    if(zoomBtn){
      const act=zoomBtn.dataset.lbZoom;
      if(act==='in')zoomByCenter(1.25);
      else if(act==='out')zoomByCenter(1/1.25);
      else if(act==='fit'||act==='width'||act==='actual')setPresetMode(act);
      return;
    }
    const navBtn=ev.target?.closest?.('[data-lb-nav]');
    if(navBtn){switchGallery(navBtn.dataset.lbNav==='prev'?-1:1);return;}
    const toolBtn=ev.target?.closest?.('button[data-lb-tool]');
    if(toolBtn){setActiveTool(toolBtn.dataset.lbTool);return;}
    const shapeBtn=ev.target?.closest?.('[data-lb-shape]');
    if(shapeBtn){
      markupShape=shapeBtn.dataset.lbShape;
      for(const b of modalRoot.querySelectorAll('[data-lb-shape]'))b.classList.toggle('is-active',b===shapeBtn);
      return;
    }
    const colorBtn=ev.target?.closest?.('[data-lb-color]');
    if(colorBtn){
      markupColor=colorBtn.dataset.lbColor;
      for(const b of modalRoot.querySelectorAll('[data-lb-color]'))b.classList.toggle('is-active',b===colorBtn);
      return;
    }
    const strokeBtn=ev.target?.closest?.('[data-lb-stroke]');
    if(strokeBtn){
      markupStroke=strokeBtn.dataset.lbStroke;
      for(const b of modalRoot.querySelectorAll('[data-lb-stroke]'))b.classList.toggle('is-active',b===strokeBtn);
      return;
    }
    const eraseBtn=ev.target?.closest?.('[data-lb-erase]');
    if(eraseBtn){
      eraseMode=eraseBtn.dataset.lbErase;
      for(const b of modalRoot.querySelectorAll('[data-lb-erase]'))b.classList.toggle('is-active',b===eraseBtn);
      return;
    }
    const aspectBtn=ev.target?.closest?.('[data-lb-aspect]');
    if(aspectBtn){
      for(const b of modalRoot.querySelectorAll('[data-lb-aspect]'))b.classList.toggle('is-active',b===aspectBtn);
      initCropRect(aspectBtn.dataset.lbAspect);
      return;
    }
    const scaleBtn=ev.target?.closest?.('[data-lb-scale]');
    if(scaleBtn){
      cropScale=Number(scaleBtn.dataset.lbScale)||1;
      for(const b of modalRoot.querySelectorAll('[data-lb-scale]'))b.classList.toggle('is-active',b===scaleBtn);
      syncCropBoxUi();
      return;
    }
    if(ev.target?.closest?.('[data-lb-comment-save="1"]')){
      const op=ops.find(o=>o.id===editingCommentId);
      if(op)op.text=String(commentInput?.value||'').trim();
      hidePopovers();
      renderOverlay();
      return;
    }
    if(ev.target?.closest?.('[data-lb-comment-cancel="1"]')){hidePopovers();return;}
    if(ev.target?.closest?.('[data-lb-comment-del="1"]')){
      if(editingCommentId){
        undoStack.push({kind:'ops-batch',prevOps:ops.map(o=>({...o}))});
        ops=ops.filter(o=>o.id!==editingCommentId);
        renumberComments();
      }
      hidePopovers();renderOverlay();return;
    }
    if(ev.target?.closest?.('[data-lb-text-save="1"]')){
      const txt=String(textInput?.value||'').trim();
      if(txt&&pendingTextPt){
        const id='op_'+Date.now()+'_'+Math.random().toString(36).slice(2,6);
        ops.push({id,kind:'text',x:pendingTextPt.x,y:pendingTextPt.y,text:txt,color:markupColor,size:markupStroke==='lg'?24:(markupStroke==='sm'?14:18)});
        undoStack.push({kind:'op',id});
      }
      hidePopovers();renderOverlay();return;
    }
    if(ev.target?.closest?.('[data-lb-text-cancel="1"]')){hidePopovers();return;}

    const actBtn=ev.target?.closest?.('[data-lb-action]');
    if(!actBtn)return;
    const act=actBtn.dataset.lbAction;
    if(act==='copy')copyImageToClipboard();
    else if(act==='download')downloadImage();
    else if(act==='sidepanel'){
      const u=curItem.url,c=curItem.caption;
      close();
      openImageInSidePanel(u,c);
    }else if(act==='open'){
      const ext=Boolean(ev?.metaKey||ev?.ctrlKey);
      if(typeof window.openWorkbenchLink==='function'){
        window.openWorkbenchLink(curItem.url,{external:ext});
      }else{
        window.open(curItem.url,'_blank','noopener,noreferrer');
      }
    }else if(act==='rotate')applyRotate();
    else if(act==='undo')performUndo();
    else if(act==='reset')resetAllEdits();
    else if(act==='clear-comments'){
      if(ops.some(o=>o.kind==='comment')){
        undoStack.push({kind:'ops-batch',prevOps:ops.map(o=>({...o}))});
        ops=ops.filter(o=>o.kind!=='comment');
        hidePopovers();renderOverlay();
      }
    }else if(act==='apply-crop')applyCropAndResize();
    else if(act==='cancel-crop')setActiveTool('');
    else if(act==='attach')dispatchToComposer(false);
    else if(act==='send')dispatchToComposer(true);
  };

  const onKeyDown=ev=>{
    if(!modalRoot.open||!stage.isConnected)return;
    const tag=document.activeElement?.tagName;
    if(ev.target===commentInput&&ev.key==='Enter'){
      ev.preventDefault();
      modalRoot.querySelector('[data-lb-comment-save="1"]')?.click();
      return;
    }
    if(ev.target===textInput&&ev.key==='Enter'){
      ev.preventDefault();
      modalRoot.querySelector('[data-lb-text-save="1"]')?.click();
      return;
    }
    if(ev.target===promptInput&&ev.key==='Enter'&&!ev.shiftKey&&!window.isImeEnter?.(ev)){
      ev.preventDefault();
      dispatchToComposer(true);
      return;
    }
    if(ev.key==='Escape'){
      if((commentPop&&!commentPop.hidden)||(textPop&&!textPop.hidden)){
        ev.preventDefault();ev.stopPropagation();hidePopovers();return;
      }
      if(activeTool){
        ev.preventDefault();ev.stopPropagation();setActiveTool('');return;
      }
      return;
    }
    if(tag==='INPUT'||tag==='TEXTAREA'||tag==='SELECT')return;
    if((ev.metaKey||ev.ctrlKey)&&ev.key.toLowerCase()==='z'){ev.preventDefault();performUndo();return;}
    if((ev.metaKey||ev.ctrlKey)&&ev.key.toLowerCase()==='c'){ev.preventDefault();copyImageToClipboard();return;}
    if(ev.code==='Space'&&activeTool){ev.preventDefault();spacePan=true;stage.classList.add('is-space-pan');return;}
    if(ev.key==='+'||ev.key==='='){ev.preventDefault();zoomByCenter(1.25);}
    else if(ev.key==='-'||ev.key==='_'){ev.preventDefault();zoomByCenter(1/1.25);}
    else if(ev.key==='0'){ev.preventDefault();resetToFit();}
    else if(ev.key==='1'){ev.preventDefault();if(Math.abs(scale-1)<0.025)resetToFit();else setPresetMode('actual');}
    else if(ev.key.toLowerCase()==='r'&&!ev.metaKey&&!ev.ctrlKey){ev.preventDefault();applyRotate();}
    else if(ev.key==='ArrowLeft'&&!activeTool&&gallery.items.length>1){ev.preventDefault();switchGallery(-1);}
    else if(ev.key==='ArrowRight'&&!activeTool&&gallery.items.length>1){ev.preventDefault();switchGallery(1);}
  };
  const onKeyUp=ev=>{
    if(ev.code==='Space'){spacePan=false;stage.classList.remove('is-space-pan');}
  };

  const ro=typeof ResizeObserver==='function'?new ResizeObserver(()=>{
    if(!curW||!curH)return;
    const wasAtFit=initialized&&Math.abs(scale-fitScale)<0.015;
    if(wasAtFit)resetToFit();
    else if(computeMetrics())applyTransform();
  }):null;
  ro?.observe(stage);
  img.addEventListener('load',onImgLoad);
  stage.addEventListener('wheel',onWheel,{passive:false});
  stage.addEventListener('gesturestart',onGestureStart,{passive:false});
  stage.addEventListener('gesturechange',onGestureChange,{passive:false});
  stage.addEventListener('gestureend',onGestureEnd,{passive:false});
  stage.addEventListener('pointerdown',onPointerDown);
  stage.addEventListener('pointermove',onPointerMove);
  stage.addEventListener('pointerup',endPointer);
  stage.addEventListener('pointercancel',endPointer);
  stage.addEventListener('dblclick',onDblClick);
  modalRoot.addEventListener('click',onModalClick);
  document.addEventListener('keydown',onKeyDown,true);
  document.addEventListener('keyup',onKeyUp);
  if(img.complete&&img.naturalWidth>0)onImgLoad();
  else requestAnimationFrame(()=>{if(!initialized&&img.complete&&img.naturalWidth>0)onImgLoad();});
  return()=>{
    ro?.disconnect();
    img.removeEventListener('load',onImgLoad);
    stage.removeEventListener('wheel',onWheel);
    stage.removeEventListener('gesturestart',onGestureStart);
    stage.removeEventListener('gesturechange',onGestureChange);
    stage.removeEventListener('gestureend',onGestureEnd);
    stage.removeEventListener('pointerdown',onPointerDown);
    stage.removeEventListener('pointermove',onPointerMove);
    stage.removeEventListener('pointerup',endPointer);
    stage.removeEventListener('pointercancel',endPointer);
    stage.removeEventListener('dblclick',onDblClick);
    modalRoot.removeEventListener('click',onModalClick);
    document.removeEventListener('keydown',onKeyDown,true);
    document.removeEventListener('keyup',onKeyUp);
  };
}
$('#close').onclick=()=>{if(modal.dataset.blockingSync==='1')return;close();};
modal.addEventListener('click',e=>{if(e.target===modal){if(modal.dataset.blockingSync==='1')return;if(modal.classList.contains('is-skill-fullscreen')&&window._routingProfileModalState?.skillFullscreen){const ed=document.getElementById('rpmDispatchSkill');if(ed)window._routingProfileModalState.dispatchSkill=ed.value;window._routingProfileModalState.skillFullscreen=false;if(typeof renderRoutingProfileModalBody==='function')renderRoutingProfileModalBody();return;}close();}});
modal.addEventListener('cancel',e=>{if(modal.dataset.blockingSync==='1'){e.preventDefault();return;}if(modal.classList.contains('routing-profile-modal')&&window._routingProfileModalState){const st=window._routingProfileModalState;if(st.previewTemplateKey){e.preventDefault();st.previewTemplateKey='';if(typeof renderRoutingProfileModalBody==='function')renderRoutingProfileModalBody();document.getElementById('rpmDispatchSkill')?.focus({preventScroll:true});return;}if(modal.classList.contains('is-skill-fullscreen')&&st.skillFullscreen){e.preventDefault();const ed=document.getElementById('rpmDispatchSkill');if(ed)st.dispatchSkill=ed.value;st.skillFullscreen=false;if(typeof renderRoutingProfileModalBody==='function')renderRoutingProfileModalBody();document.getElementById('rpmDispatchSkill')?.focus({preventScroll:true});}}});
modal.addEventListener('close',()=>{if(!modal.open){if(window._routingProfileModalState){window._routingProfileModalState.skillFullscreen=false;window._routingProfileModalState.previewTemplateKey='';window._routingProfileModalState.modalSkillView='edit';}modal.classList.remove('is-skill-fullscreen');if(_imgLbCleanup){_imgLbCleanup();_imgLbCleanup=null;}if(typeof stopWizardScanTimer==='function')stopWizardScanTimer();_clearModalInert();if(!detailId&&!canvasTask)editingTask=null;window.resumeOfficeLoopIfNeeded?.();if(typeof onboardingUi!=='undefined'&&onboardingUi.gateMode){const cb=onboardingUi.onGateReady;onboardingUi.gateMode=false;onboardingUi.gateReason='';onboardingUi.onGateReady=null;if(typeof cb==='function'&&typeof hasEnabledCliAgent==='function'&&hasEnabledCliAgent()){Promise.resolve(cb()).catch(()=>{});}}}});

let _rpmPreviewRaf=0;
function _rpmSyncSkillCounterAndPreview(val){
  const cntEl=document.getElementById('rpmDispatchSkillCount');
  if(cntEl){
    const lines=val?val.split('\n').length:0;
    cntEl.textContent=`${lines} 行 · ${val.length} / 12000`;
  }
  const mdPrev=document.getElementById('rpmSkillMdPreview');
  if(mdPrev){
    if(_rpmPreviewRaf)cancelAnimationFrame(_rpmPreviewRaf);
    _rpmPreviewRaf=requestAnimationFrame(()=>{
      _rpmPreviewRaf=0;
      const el=document.getElementById('rpmSkillMdPreview');
      if(!el)return;
      if(typeof _renderDispatchSkillPreviewHtml==='function'){
        el.innerHTML=_renderDispatchSkillPreviewHtml(val);
      }else if(typeof markdown==='function'){
        el.innerHTML=markdown(val||'');
      }
    });
  }
}

function _rpmExecInsertText(ta,text,selStartOffset,selEndOffset){
  if(!ta)return;
  const start=ta.selectionStart??ta.value.length;
  const end=ta.selectionEnd??start;
  ta.focus({preventScroll:true});
  let inserted=false;
  try{
    ta.setSelectionRange(start,end);
    inserted=document.execCommand('insertText',false,text);
  }catch{inserted=false;}
  if(!inserted){
    ta.setRangeText(text,start,end,'end');
  }
  const sOff=typeof selStartOffset==='number'?start+selStartOffset:start+text.length;
  const eOff=typeof selEndOffset==='number'?start+selEndOffset:sOff;
  try{ta.setSelectionRange(sOff,eOff);}catch{}
  if(window._routingProfileModalState){
    window._routingProfileModalState.dispatchSkill=ta.value;
  }
  _rpmSyncSkillCounterAndPreview(ta.value);
}

function _rpmEnsureEditorVisible(){
  const st=window._routingProfileModalState;
  if(!st)return null;
  let needRender=false;
  if(st.previewTemplateKey&&!st.skillFullscreen){
    st.previewTemplateKey='';
    needRender=true;
  }
  if(!st.skillFullscreen&&st.modalSkillView==='preview'){
    st.modalSkillView='edit';
    needRender=true;
  }
  if(st.skillFullscreen&&st.skillFsView==='preview'){
    st.skillFsView='split';
    needRender=true;
  }
  if(needRender&&typeof renderRoutingProfileModalBody==='function'){
    renderRoutingProfileModalBody();
  }
  return document.getElementById('rpmDispatchSkill');
}

function _rpmApplyMdAction(action){
  const st=window._routingProfileModalState;
  const ta=_rpmEnsureEditorVisible();
  if(!ta||!st)return;
  const val=ta.value;
  const start=ta.selectionStart??val.length;
  const end=ta.selectionEnd??start;
  const sel=val.slice(start,end);
  const lineStart=val.lastIndexOf('\n',Math.max(0,start-1))+1;
  const atLineStart=start===lineStart;

  if(action==='bold'||action==='code'){
    const mark=action==='bold'?'**':'`';
    const placeholder=action==='bold'?'重点规则':'agent_id';
    const mLen=mark.length;
    if(sel&&sel.startsWith(mark)&&sel.endsWith(mark)&&sel.length>=mLen*2){
      const inner=sel.slice(mLen,-mLen);
      _rpmExecInsertText(ta,inner,0,inner.length);
      return;
    }
    const before=val.slice(Math.max(0,start-mLen),start);
    const after=val.slice(end,end+mLen);
    if(before===mark&&after===mark){
      ta.setSelectionRange(start-mLen,end+mLen);
      _rpmExecInsertText(ta,sel,0,sel.length);
      return;
    }
    const body=sel||placeholder;
    _rpmExecInsertText(ta,`${mark}${body}${mark}`,mLen,mLen+body.length);
    return;
  }
  if(action==='h2'||action==='h3'){
    const prefix=action==='h2'?'## ':'### ';
    const body=sel||'调度规则';
    const lead=atLineStart?'':'\n\n';
    _rpmExecInsertText(ta,`${lead}${prefix}${body}`,lead.length+prefix.length,lead.length+prefix.length+body.length);
    return;
  }
  if(action==='ul'||action==='ol'){
    if(sel.includes('\n')){
      const lines=sel.split('\n');
      const formatted=lines.map((ln,i)=>ln.trim()?(action==='ol'?`${i+1}. ${ln.replace(/^\s*(\d+\.\s+|[-*+]\s+)/,'')}`:`- ${ln.replace(/^\s*([-*+]\s+|\d+\.\s+)/,'')}`):ln).join('\n');
      _rpmExecInsertText(ta,formatted,0,formatted.length);
      return;
    }
    const prefix=action==='ol'?'1. ':'- ';
    const body=sel||'规则说明';
    const lead=atLineStart?'':'\n';
    _rpmExecInsertText(ta,`${lead}${prefix}${body}`,lead.length+prefix.length,lead.length+prefix.length+body.length);
    return;
  }
  if(action==='dispatch'){
    const pool=Array.isArray(st.modelPool)?st.modelPool:[];
    const thinkId=st.thinkingModel||pool[0]?.agent||'claude';
    const execItem=pool.find(m=>m&&m.agent&&m.agent!==thinkId)||pool[0];
    const execId=execItem?.agent||thinkId;
    const reason='一句选型理由';
    const snippet=`<!-- VEECO_DISPATCH: {"executor":"${execId}","reviewer":"${thinkId}","reason":"${reason}"} -->`;
    const lead=val.slice(0,start).endsWith('\n')||start===0?'':'\n';
    const rIdx=lead.length+snippet.indexOf(reason);
    _rpmExecInsertText(ta,`${lead}${snippet}`,rIdx,rIdx+reason.length);
    return;
  }
  if(action==='stages'){
    const lead=start===0?'':(val.slice(0,start).endsWith('\n\n')?'':(val.slice(0,start).endsWith('\n')?'\n':'\n\n'));
    const snippet='## 阶段分工\n1. **方案拆解（Thinking 模型）**：理解需求与约束，给出执行步骤。\n2. **主体执行（主力执行模型）**：按方案落地并完成基础检查。\n3. **独立复核（Thinking 模型）**：对照验收标准核验无遗漏后再交付。';
    _rpmExecInsertText(ta,`${lead}${snippet}`);
    return;
  }
  if(action==='guardrail'){
    const lead=start===0?'':(val.slice(0,start).endsWith('\n\n')?'':(val.slice(0,start).endsWith('\n')?'\n':'\n\n'));
    const snippet='## 边界与红线\n- 严格只在已配置模型集合内选型，不虚构未接入的模型能力。\n- 遇到登录、验证码、付款或高风险对外发送操作时立即暂停并交回人工确认。';
    _rpmExecInsertText(ta,`${lead}${snippet}`);
    return;
  }
}

function _rpmInsertModelRef(poolIdx){
  const st=window._routingProfileModalState;
  if(!st||!Array.isArray(st.modelPool)||!st.modelPool[poolIdx])return;
  const item=st.modelPool[poolIdx];
  const trigMeta=typeof formatExecCascadeTrigger==='function'?formatExecCascadeTrigger(item.agent,item.model_params||{}):{label:item.agent};
  const label=trigMeta.label||item.agent;
  const ta=_rpmEnsureEditorVisible();
  if(!ta)return;
  const token=label.toLowerCase()===String(item.agent).toLowerCase()?`\`${item.agent}\``:`\`${label}\` (\`${item.agent}\`)`;
  const val=ta.value||'';
  let start=ta.selectionStart??val.length;
  let end=ta.selectionEnd??start;
  if(start===0&&end===0&&val.trim()){
    start=val.length;
    end=val.length;
    ta.setSelectionRange(start,end);
    const lead=val.endsWith('\n')?'- ':'\n- ';
    _rpmExecInsertText(ta,`${lead}${token}：`);
    return;
  }
  const prevCh=start>0?val[start-1]:'';
  const nextCh=end<val.length?val[end]:'';
  const padL=prevCh&&!/[\s([{\n]/.test(prevCh)?' ':'';
  const padR=nextCh&&!/[\s)\]},.;:，。；：\n]/.test(nextCh)?' ':'';
  _rpmExecInsertText(ta,`${padL}${token}${padR}`);
}
document.addEventListener('scroll',e=>{
  const ta=e.target;
  if(!ta||ta.id!=='rpmDispatchSkill'||!ta.classList.contains('is-fs'))return;
  const prev=document.getElementById('rpmSkillMdPreview');
  if(!prev)return;
  const maxTa=ta.scrollHeight-ta.clientHeight;
  const maxPrev=prev.scrollHeight-prev.clientHeight;
  if(maxTa>0&&maxPrev>0){
    prev.scrollTop=(ta.scrollTop/maxTa)*maxPrev;
  }
},true);
let activePeerId=(()=>{try{return String(sessionStorage.getItem('veeco.activePeerId')||'').trim();}catch{return '';}})();
let localPeersRoster=[];
let loadedStatePeer=null,peerSwitchEpoch=0,artifactPreviewSequence=0;
const nativeNotificationKeys=new Set();
let localHostTerminal=null;
let peersOverviewState={loaded:false,loading:false,lastAt:0,self:null,peers:[],attention_items:[],total_attention:0,online_count:0};
let browserAuthPolicyState={loaded:false,loading:false,global_default_mode:'ask_on_auth_wall',rules:[],probe:{},ext_bridge:{}};
let lanDiscoveredPeers=[];
let lanDiscoverBusy=false;
const _stateEtagByPeer=new Map();

function isLocalOnlyApiPath(rawPath){
  const p=String(rawPath||'');
  return p.startsWith('/api/peers/')
    ||p.startsWith('/api/notch/')
    ||p.startsWith('/api/update/')
    ||p.startsWith('/api/desktop/')
    ||p.startsWith('/api/browser/ext/')
    ||p.startsWith('/api/composer/')
    ||p.startsWith('/api/remote-screen/');
}
function peerApiPath(rawPath,overridePeerId){
  const p=String(rawPath||'');
  const pid=overridePeerId!==undefined?String(overridePeerId||''):String(activePeerId||'');
  if(!pid||!p.startsWith('/api/')||p.includes('/proxy/api/')||isLocalOnlyApiPath(p))return p;
  return '/api/peers/'+encodeURIComponent(pid)+'/proxy'+p;
}
function peerAssetUrl(rawUrl,overridePeerId){
  const u=String(rawUrl||'').trim();
  if(!u)return '';
  if(u.startsWith('/api/office/upload/')||u.startsWith('/api/artifact/')||u.startsWith('/api/line/file-raw')){
    return peerApiPath(u,overridePeerId);
  }
  return u;
}
function peerReachability(p){
  const stale=Date.now()-(peersOverviewState.lastAt||0)>30000;
  const status=String(p?.status||'unknown');
  const checked=Number(p?.checked_at||0);
  const oldStamp=checked&&Date.now()/1000-checked>30;
  const state=status==='online'&&(stale||oldStamp||peersOverviewState.failed)?'stale':status;
  const labels={online:'在线',stale:'状态待刷新',unauthorized:'授权需检查',timeout:'同步超时',unavailable:'服务暂不可用',unreachable:'连接不可达',offline:'离线（旧版探测）',unknown:'尚未确认'};
  return {status:state,label:labels[state]||labels.unknown,dot:state==='online'?'is-ok':state==='offline'?'is-off':'is-warn',
    lastSuccess:p?.last_success_at?' · 上次确认 '+new Date(p.last_success_at*1000).toLocaleTimeString():'',online:state==='online'};
}
function getActivePeerRecord(){
  if(!activePeerId)return null;
  return (peersOverviewState.peers||[]).find(p=>p&&p.id===activePeerId)
    ||(localPeersRoster||[]).find(p=>p&&p.id===activePeerId)
    ||null;
}
async function refreshPeersOverviewInBg(force=false){
  if(peersOverviewState.loading)return peersOverviewState;
  const nowMs=Date.now();
  if(!force&&peersOverviewState.loaded&&(nowMs-peersOverviewState.lastAt)<4000)return peersOverviewState;
  peersOverviewState.loading=true;
  try{
    const ov=await api(force?'/api/peers/overview?force=1':'/api/peers/overview',undefined,{localHost:true,timeoutMs:16000});
    if(ov&&typeof ov==='object'){
      peersOverviewState={
        failed:false,
        loaded:true,
        loading:false,
        lastAt:Date.now(),
        self:ov.self||peersOverviewState.self,
        peers:Array.isArray(ov.peers)?ov.peers:[],
        attention_items:Array.isArray(ov.attention_items)?ov.attention_items:[],
        total_attention:Number(ov.total_attention||0),
        online_count:Number(ov.online_count||0),
      };
      if(Array.isArray(ov.peers)&&ov.peers.length)localPeersRoster=ov.peers;
      if(typeof renderAppTitlebar==='function'&&data&&!$('#appTitlebar')?.hidden)renderAppTitlebar();
      if(settingsOpen&&settingsSection==='set-sec-devices'&&typeof renderSettingsModal==='function')renderSettingsModal();
      if((page==='mhome'||page==='mterminal')&&typeof render==='function')render({quietPoll:true});
    }
  }catch{
    peersOverviewState.loading=false;
    peersOverviewState.failed=true;
    if(typeof renderAppTitlebar==='function'&&data&&!$('#appTitlebar')?.hidden)renderAppTitlebar();
    if(settingsOpen&&settingsSection==='set-sec-devices'&&typeof renderSettingsModal==='function')renderSettingsModal();
  }
  return peersOverviewState;
}
async function loadDevicesSecurityState(force=false,opts={}){
  if(!activePeerId){
    if(!browserAuthPolicyState.loading&&(force||!browserAuthPolicyState.loaded)){
      browserAuthPolicyState.loading=true;
      api('/api/browser/auth-policy',undefined,{localHost:true}).then(pol=>{
        browserAuthPolicyState={
          loaded:true,
          loading:false,
          global_default_mode:String(pol?.global_default_mode||'ask_on_auth_wall'),
          rules:Array.isArray(pol?.rules)?pol.rules:[],
          probe:pol?.probe||{},
          ext_bridge:pol?.ext_bridge||{},
        };
        if((settingsOpen||page==='settings')&&typeof render==='function')render();
      }).catch(()=>{browserAuthPolicyState.loading=false;});
    }
  }
  refreshPeersOverviewInBg(force);
  if(opts.discoverLan&&!lanDiscoverBusy){
    lanDiscoverBusy=true;
    if((settingsOpen||page==='settings')&&typeof render==='function')render();
    try{
      const d=await api('/api/peers/discover',undefined,{localHost:true,timeoutMs:5000});
      lanDiscoveredPeers=Array.isArray(d?.discovered)?d.discovered:[];
    }catch{
      lanDiscoveredPeers=[];
    }finally{
      lanDiscoverBusy=false;
      if((settingsOpen||page==='settings')&&typeof render==='function')render();
    }
  }
}
async function switchActivePeer(nextPeerId){
  const cleanNext=String(nextPeerId||'').trim();
  closeHostSwitcherPopover();
  if(cleanNext===activePeerId){
    if(loadedStatePeer!==cleanNext)await refresh(true,{forceRender:true});
    return loadedStatePeer===cleanNext;
  }
  if(typeof closeTaskEventStream==='function')closeTaskEventStream();
  if(typeof _botGraphEs!=='undefined'&&_botGraphEs){try{_botGraphEs.close();}catch{}_botGraphEs=null;_botGraphEsMatter='';}
  if(typeof _botNodeEs!=='undefined'&&_botNodeEs){try{_botNodeEs.close();}catch{}_botNodeEs=null;_botNodeEsTask='';}
  liveTaskStreams.clear();
  flushActiveNewChatDraft();
  for(const id of ['agentInput','officeComposerInput','sessionFollowupInput','officeBriefingReplyInput']){
    const box=document.getElementById(id);
    if(!box)continue;
    const tid=box.form?.dataset?.taskId||box.form?.dataset?.originTask;
    if(tid)saveTaskComposerDraft(tid,box.value);
    else if(box.dataset.draftScope)saveAgentScopeDraft(box.dataset.draftScope,box.value);
    box.dataset.departedPeer='1';
  }
  fetchSessionTaskDetail.flights?.clear();
  fetchSessionTaskDetail.failed='';
  sessionTaskLoading='';
  activePeerId=cleanNext;
  peerSwitchEpoch++;
  loadedStatePeer=null;
  artifactPreviewSequence++;
  _srcPreviewSeq++;
  _modalArtifactState=null;
  ctxFilePreview=null;
  const _staleFilePane=document.getElementById('ctxPaneFile');
  if(_staleFilePane){_staleFilePane.innerHTML='';delete _staleFilePane.dataset.artifactTask;delete _staleFilePane.dataset.artifactPeer;delete _staleFilePane.dataset.artifactRelPath;delete _staleFilePane.dataset.artifactRound;delete _staleFilePane.dataset.artifactId;}
  ++_artFetchSeq;artLibScope=null;artLibItems=[];artLibRootDir='';artLibLoading=false;
  if(modal.open)close();
  try{
    if(cleanNext)sessionStorage.setItem('veeco.activePeerId',cleanNext);
    else sessionStorage.removeItem('veeco.activePeerId');
  }catch{}
  _stateEtag='';_stateStaticCache={};
  if(typeof _botWsEtag!=='undefined'){_botWsEtag='';_botWsEtagKey='';}
  line='';
  sessionTarget=null;
  sessionTaskDetail=null;
  editingTask=null;
  activeThread=null;
  detailId='';
  if(typeof _resetBotPeerState==='function'){
    _resetBotPeerState();
  }else if(typeof botState!=='undefined'){
    botState.line='';
    botState.selectedMatterId='';
    botState.activeDetail=null;
    botState.thread=null;
    botState.threadLoaded=false;
    botState.memberThreads={};
    botState.memberHistory={};
    botState.activeBotId='master';
    botState.rightMode='chat';
  }
  const switchEpoch=peerSwitchEpoch;
  await refresh(true,{forceRender:true});
  // An earlier refresh may still be unwinding. Wait only for this source, not another computer.
  for(let i=0;activePeerId===cleanNext&&peerSwitchEpoch===switchEpoch&&isLoading&&i<100;i++)
    await new Promise(resolve=>setTimeout(resolve,50));
  if(activePeerId!==cleanNext||loadedStatePeer!==cleanNext||switchEpoch!==peerSwitchEpoch||isLoading)return false;
  if(data?.access_scope==='lines'){
    const firstAllowed=(Array.isArray(data.allowed_lines)&&data.allowed_lines[0])||(data.lines?.[0]?.id)||'';
    if(firstAllowed&&!line)line=firstAllowed;
    if(typeof botState!=='undefined'){
      if(firstAllowed&&!botState.line)botState.line=firstAllowed;
      const sp=(Array.isArray(data?.bot_group?.members)?data.bot_group.members:[]).find(m=>m&&!m.is_master&&m.id&&m.id!=='master');
      if(sp)botState.activeBotId=String(sp.id);
    }
  }
  if((page==='bot'||page==='today')){
    if(typeof ensureBotThread==='function')ensureBotThread(true);
    if(typeof loadBotWorkspace==='function')loadBotWorkspace(true,{quiet:true});
  }
  const peerRec=getActivePeerRecord();
  toast(cleanNext?`已切换至远端电脑「${peerRec?.name||cleanNext}」`:'已切回本机工作台');
  return true;
}

// One logical operation survives a transient disconnect. Never replay a write
// against a different peer, or when an older server cannot confirm receipt.
const pendingWrites=new Map();
async function api(path,payload,opts={}){
  const tracked=payload&&(['/api/agent/chat','/api/task/followup','/api/task/queue/add',
    '/api/task/queue/steer','/api/task/acceptance'].includes(path) ||
    (path==='/api/task/action'&&['material','resume'].includes(payload.action)) ||
    (['/api/candidate','/api/candidate/run'].includes(path)&&payload.request_id));
  if(!tracked)return apiTransport(path,payload,opts);
  const peerId=opts.peerId??activePeerId;
  const {request_id,revision,...intent}=payload;
  const key=JSON.stringify(opts.operation?[peerId,path,intent,opts.operation]:[peerId,path,intent]);
  if(pendingWrites.has(key))return pendingWrites.get(key);
  const operation=(async()=>{
    const index='veeco.pending.v1';
    const read=()=>{try{return JSON.parse(sessionStorage.getItem(index)||'{}');}catch{return {};}};
    const save=rec=>{const all=read();if(rec)all[key]=rec;else delete all[key];
      try{sessionStorage.setItem(index,JSON.stringify(all));}catch{}};
    const old=read()[key];
    const record=old||{request_id:request_id||crypto.randomUUID(),revision};
    const body={...payload,...record};
    const query=async()=>{
      for(const delay of [0,1000,2000]){
        if(delay)await new Promise(resolve=>setTimeout(resolve,delay));
        const receipt=await apiTransport('/api/send/receipt',{request_id:record.request_id},{peerId,timeoutMs:5000});
        if(receipt?.status!=='pending')return receipt;
      }
      return {status:'pending'};
    };
    const recover=receipt=>{
      if(receipt?.status!=='accepted')throw new Error('送达状态待核对，请稍后重试，未重复提交');
      return {...receipt.result,replayed:true};
    };
    if(old){
      const receipt=await query().catch(()=>null);
      if(receipt?.status!=='missing'){
        const result=recover(receipt);
        save(null);
        return result;
      }
    }
    save(record);
    try{
      const res=await apiTransport(path,body,{...opts,peerId});
      save(null);
      return res;
    }catch(err){
      if(err.data?.accepted_receipt){save(null);return {...err.data.accepted_receipt,replayed:true};}
      if(err.status>=400&&err.status<500&&!err.data?.pending_receipt&&err.status!==408&&path!=='/api/agent/chat'){
        save(null);throw err;
      }
      toast('正在核对是否送达');
      const receipt=await query().catch(()=>null);
      if(receipt?.status==='missing'&&err.status>=400&&err.status<500&&err.status!==408){
        save(null);
        throw err;
      }
      const result=recover(receipt);
      save(null);
      return result;
    }
  })();
  pendingWrites.set(key,operation);
  try{return await operation;}finally{pendingWrites.delete(key);}
}
async function apiTransport(path,payload,opts={}){
  const effPath=(opts&&opts.localHost)?path:peerApiPath(path,opts?.peerId);
  const explicitMethod=opts&&opts.method?String(opts.method).toUpperCase():'';
  const config=payload===undefined
    ?(explicitMethod?{method:explicitMethod}:{})
    :{method:explicitMethod||'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)};
  if(opts&&opts.headers)config.headers={...(config.headers||{}),...opts.headers};
  const isLong=path.startsWith('/api/agent/chat')||path.startsWith('/api/providers/test')||path.startsWith('/api/mcp/probe')||path.startsWith('/api/workflow/hub/discover')||path.startsWith('/api/goal/propose')||path.startsWith('/api/goal/pm-chat')||path.startsWith('/api/goal/trial')||path.startsWith('/api/providers/cli-models')||path.startsWith('/api/providers/agents/custom')||path.startsWith('/api/peers/pair');
  const explicitTimeoutMs=Number(opts?.timeoutMs||0);
  const effectiveTimeoutMs=explicitTimeoutMs>0?explicitTimeoutMs:(isLong?0:45000);
  let fallbackTimer=null;
  let fallbackCtrl=null;
  if(opts&&opts.signal){
    if(effectiveTimeoutMs>0&&typeof AbortSignal!=='undefined'&&typeof AbortSignal.timeout==='function'&&typeof AbortSignal.any==='function'){
      config.signal=AbortSignal.any([opts.signal,AbortSignal.timeout(effectiveTimeoutMs)]);
    }else if(effectiveTimeoutMs>0&&typeof AbortController!=='undefined'){
      fallbackCtrl=new AbortController();
      const onParentAbort=()=>fallbackCtrl.abort(opts.signal.reason);
      if(opts.signal.aborted)fallbackCtrl.abort(opts.signal.reason);
      else opts.signal.addEventListener('abort',onParentAbort,{once:true});
      fallbackTimer=setTimeout(()=>fallbackCtrl.abort(new DOMException('请求超时','TimeoutError')),effectiveTimeoutMs);
      config.signal=fallbackCtrl.signal;
    }else{
      config.signal=opts.signal;
    }
  }else if(effectiveTimeoutMs>0&&typeof AbortSignal!=='undefined'&&typeof AbortSignal.timeout==='function'){
    config.signal=AbortSignal.timeout(effectiveTimeoutMs);
  }
  let res;
  try{
    res=await fetch(effPath,config);
  }finally{
    if(fallbackTimer)clearTimeout(fallbackTimer);
  }
  const txt=await res.text();
  let result={};
  if(txt){
    try{result=JSON.parse(txt);}
    catch{
      if(!res.ok){const e=new Error(`请求失败 (HTTP ${res.status})`);e.status=res.status;throw e;}
      throw new Error('服务返回了非 JSON 响应');
    }
  }
  if(!res.ok){const e=new Error(result.error||`请求失败 (HTTP ${res.status})`);e.status=res.status;e.data=result;throw e;}
  return result;
}
async function fetchAppState({lite=false,useEtag=false}={}){
  const requestedPeer=activePeerId,requestEpoch=peerSwitchEpoch;
  const peerKey=requestedPeer||'__local__';
  const canLite=Boolean(!activePeerId&&lite&&_stateStaticCache.office_skins&&_stateStaticCache.my_workflow_registry&&_stateStaticCache.my_workflow_templates);
  const url=peerApiPath(canLite?'/api/state?lite=1':'/api/state');
  const headers={};
  const prevEtag=_stateEtagByPeer.get(peerKey)||'';
  if(useEtag&&prevEtag)headers['If-None-Match']=prevEtag;
  const config={headers};
  if(typeof AbortSignal!=='undefined'&&typeof AbortSignal.timeout==='function')config.signal=AbortSignal.timeout(25000);
  const res=await fetch(url,config);
  if(requestEpoch!==peerSwitchEpoch||requestedPeer!==activePeerId)return null;
  if(res.status===304){
    _lastStateFetchAt=Date.now();
    if(localPeersRoster.length>0||activePeerId)refreshPeersOverviewInBg(false);
    return null;
  }
  const txt=await res.text();
  let result={};
  if(txt){
    try{result=JSON.parse(txt);}
    catch{
      const e=new Error(`状态加载失败 (HTTP ${res.status})`);e.status=res.status;throw e;
    }
  }
  if(!res.ok){const e=new Error(result.error||`状态加载失败 (HTTP ${res.status})`);e.status=res.status;throw e;}
  if(requestEpoch!==peerSwitchEpoch||requestedPeer!==activePeerId)return null;
  const etag=res.headers.get('ETag');
  if(etag){_stateEtag=etag;_stateEtagByPeer.set(peerKey,etag);}
  _lastStateFetchAt=Date.now();
  if(!activePeerId){
    if(Array.isArray(result.peers))localPeersRoster=result.peers;
    if(result.terminal)localHostTerminal=result.terminal;
  }
  if(localPeersRoster.length>0||activePeerId)refreshPeersOverviewInBg(false);
  if(result._lite){
    result.office_skins=_stateStaticCache.office_skins||[];
    result.my_workflow_registry=_stateStaticCache.my_workflow_registry||{};
    result.my_workflow_templates=_stateStaticCache.my_workflow_templates||[];
    if(result.mcp_hub&&!Array.isArray(result.mcp_hub.audit)&&Array.isArray(_stateStaticCache.mcp_audit)){
      result.mcp_hub.audit=_stateStaticCache.mcp_audit;
    }
    delete result._lite;
  }else{
    if(Array.isArray(result.office_skins))_stateStaticCache.office_skins=result.office_skins;
    if(result.my_workflow_registry)_stateStaticCache.my_workflow_registry=result.my_workflow_registry;
    if(Array.isArray(result.my_workflow_templates))_stateStaticCache.my_workflow_templates=result.my_workflow_templates;
    if(Array.isArray(result.mcp_hub?.audit))_stateStaticCache.mcp_audit=result.mcp_hub.audit;
  }
  return result;
}
function defaultFallbackLine(){
  const lines=data?.lines||[];
  if(lines.some(l=>l.id==='personal'))return 'personal';
  return lines[0]?.id||'personal';
}
let _chatUserScrolledUp=false;
let _chatProgrammaticScrollUntil=0;
let _chatProgrammaticTarget=null;
let _chatScrollPinSeq=0;
function _markChatProgrammaticScroll(ms=160,target=null){
  _chatProgrammaticScrollUntil=Math.max(_chatProgrammaticScrollUntil,Date.now()+ms);
  _chatProgrammaticTarget=target;
}
function getChatScrollEl(scopeEl){
  const base=(scopeEl&&typeof scopeEl.querySelector==='function')?scopeEl:document;
  return base.querySelector('#chatScroll, .bot-v4-stream-scroll[data-chat-scroll="1"]');
}
function cancelChatBottomPin(){
  _chatScrollPinSeq+=1;
  pinChatBottom=false;
}
function scrollChatBottom(){
  const sc=getChatScrollEl();
  if(!sc)return;
  const seq=++_chatScrollPinSeq;
  const initKey=String(sc.dataset?.chatScrollKey||'');
  _chatUserScrolledUp=false;
  const pin=()=>{
    if(seq!==_chatScrollPinSeq||_chatUserScrolledUp)return;
    const cur=getChatScrollEl();
    if(!cur||cur!==sc||!cur.isConnected)return;
    if(initKey&&String(cur.dataset?.chatScrollKey||'')!==initKey)return;
    _markChatProgrammaticScroll(160,{el:cur,toBottom:true});
    cur.scrollTop=cur.scrollHeight;
  };
  pin();
  if(typeof requestAnimationFrame==='function'){
    requestAnimationFrame(()=>{
      pin();
      requestAnimationFrame(pin);
    });
  }
  const scTop=sc.getBoundingClientRect?.().top||0;
  for(const img of sc.querySelectorAll('img')){
    if(img.complete)continue;
    if(img.getAttribute('loading')==='lazy'){
      const ir=img.getBoundingClientRect?.();
      if(ir&&ir.bottom<scTop-120)continue;
    }
    img.addEventListener('load',()=>{
      if(seq!==_chatScrollPinSeq||_chatUserScrolledUp)return;
      pin();
    },{once:true});
  }
}
function buildDraftBriefingText(targetLine=''){
  const cleanLine=String(targetLine||'').trim();
  const lineLabel=cleanLine?lineName(cleanLine):'全部组织线';
  const scopeMatch=x=>!x.archived_at&&(!cleanLine||x.line===cleanLine);
  const cands=(data?.candidates||[]).filter(scopeMatch);
  const tasks=(data?.tasks||[]).filter(scopeMatch);
  const blockedN=tasks.filter(t=>t.status==='blocked').length;
  const activeN=tasks.filter(t=>!['blocked','done'].includes(t.status)).length;
  const doneN=tasks.filter(t=>t.status==='done').length;
  const parts=[`当前工作范围：**${lineLabel}**。`];
  if(blockedN||cands.length){
    parts.push(`工作台目前有 **${cands.length}** 项待确认、**${blockedN}** 项例外停靠、**${activeN}** 项推进中、**${doneN}** 项已交付。我已把最需要你关注 live 卡片放在下面，你可以直接点按处理，或用自然语言让我起草交办、梳理周报线索、查询知识经验。`);
  }else{
    parts.push(`工作台目前没有待确认或阻塞事项（进行中 ${activeN} · 已交付 ${doneN}）。你可以直接告诉我你想交办什么任务、贴入一段客户反馈，或让我查看已绑定流程和引擎状态。`);
  }
  return parts.join('\n\n');
}
const NEW_CHAT_DRAFTS_KEY='apliot.newChatDrafts.v1';
const LAST_EXEC_KEY='apliot.lastExec.v1';
function _draftLineKey(rawLine){
  return String(rawLine||'').trim()||'__global__';
}
function _loadJsonStorage(key,fallback){
  try{
    const raw=localStorage.getItem(key);
    const parsed=raw?JSON.parse(raw):null;
    return (parsed&&typeof parsed==='object')?parsed:fallback;
  }catch{return fallback;}
}
function _saveJsonStorage(key,obj){
  try{localStorage.setItem(key,JSON.stringify(obj));}catch{}
}
function isExecAgentSelectable(agentId){
  const a=String(agentId||'').trim().toLowerCase();
  if(!a||a==='chat'||a==='local')return false;
  const prov=data?.providers||{};
  if(a==='auto'){
    return Boolean(prov?.routing?.mode==='role'&&prov?.routing?.effective);
  }
  if(a.startsWith('model:')){
    if(typeof isExecModelProviderReady==='function')return isExecModelProviderReady(a);
    const pid=a.slice(6);
    return (prov.items||[]).some(p=>p&&p.id===pid&&p.ready);
  }
  if(a.startsWith('cli:')){
    const custom=Array.isArray(prov.enabled_custom_agents)?prov.enabled_custom_agents:[];
    if(custom.length)return custom.some(x=>String(x||'').trim().toLowerCase()===a);
    return true;
  }
  const enabledClis=Array.isArray(prov.enabled_cli_agents)?prov.enabled_cli_agents:[];
  if(enabledClis.length)return enabledClis.some(x=>String(x||'').trim().toLowerCase()===a);
  return true;
}
function readNewChatDraft(targetLine=''){
  const all=_loadJsonStorage(NEW_CHAT_DRAFTS_KEY,{});
  const rec=all[taskDraftKey(_draftLineKey(targetLine))];
  if(!rec||typeof rec!=='object')return {text:'',execAgent:'',execParams:null,execMode:'',execEnv:'',updatedAt:0};
  return {
    text:String(rec.text||''),
    execAgent:String(rec.execAgent||'').trim().toLowerCase(),
    execParams:(rec.execParams&&typeof rec.execParams==='object')?rec.execParams:null,
    execMode:String(rec.execMode||''),
    execEnv:String(rec.execEnv||''),
    updatedAt:Number(rec.updatedAt||0),
  };
}
function saveNewChatDraft(targetLine='',patch={}){
  const k=taskDraftKey(_draftLineKey(targetLine));
  const all=_loadJsonStorage(NEW_CHAT_DRAFTS_KEY,{});
  const prev=(all[k]&&typeof all[k]==='object')?all[k]:{};
  const next={...prev,...patch,updatedAt:Date.now()};
  if(next.execParams&&typeof compactClientModelParams==='function'){
    const c=compactClientModelParams(next.execParams);
    next.execParams=Object.keys(c).length?c:null;
  }
  const hasAnything=Boolean(String(next.text||'').trim()||next.execAgent||next.execMode||next.execEnv||(next.execParams&&Object.keys(next.execParams).length));
  if(hasAnything)all[k]=next;
  else delete all[k];
  _saveJsonStorage(NEW_CHAT_DRAFTS_KEY,all);
  return next;
}
function clearNewChatDraftText(targetLine=''){
  saveNewChatDraft(targetLine,{text:''});
}
function clearNewChatDraftAfterSend(targetLine=''){
  saveNewChatDraft(targetLine,{text:'',execAgent:'',execParams:null});
}
function getProjectDefaultExec(targetLine=''){
  const cleanLine=String(targetLine||'').trim();
  if(!cleanLine)return null;
  const lineObj=(data?.lines||[]).find(l=>l&&l.id===cleanLine);
  if(!lineObj)return null;
  const rawAgent=String(lineObj.context?.default_agent||lineObj.default_agent||'').trim().toLowerCase();
  if(!rawAgent||rawAgent==='none'||rawAgent==='local'||rawAgent==='chat')return null;
  const norm=typeof normalizeClientModelParams==='function'?normalizeClientModelParams:(p=>({model:'',effort:'',speed:'',context_window:'',...(p||{})}));
  const rawParams=lineObj.context?.default_model_params||lineObj.default_model_params||{};
  return {
    configured:true,
    lineId:cleanLine,
    lineName:String(lineObj.name||cleanLine),
    agent:rawAgent,
    params:norm(rawParams),
  };
}
function isSameExecConfig(aAgent,aParams,bAgent,bParams){
  const ag1=String(aAgent||'').trim().toLowerCase();
  const ag2=String(bAgent||'').trim().toLowerCase();
  if(ag1!==ag2)return false;
  const compact=typeof compactClientModelParams==='function'?compactClientModelParams:(p=>p||{});
  const c1=compact(aParams);
  const c2=compact(bParams);
  const keys=['model','effort','speed','context_window'];
  if(!keys.every(k=>String(c1[k]||'')===String(c2[k]||'')))return false;
  if(ag1.startsWith('model:')&&typeof resolveModelAgentCoreEnabled==='function'){
    return resolveModelAgentCoreEnabled(ag1,c1)===resolveModelAgentCoreEnabled(ag2,c2);
  }
  return String(c1.agent_core||'')===String(c2.agent_core||'');
}
function resolveDefaultExecForLine(targetLine=''){
  const cleanLine=String(targetLine||'').trim();
  const projDef=getProjectDefaultExec(cleanLine);
  if(projDef&&isExecAgentSelectable(projDef.agent)){
    return {agent:projDef.agent,params:projDef.params,source:'project_default',projectDefault:projDef};
  }
  const last=readLastExecSelection(cleanLine);
  if(last&&last.agent){
    return {agent:last.agent,params:last.params,source:last.source||'last_exec',projectDefault:projDef};
  }
  return {agent:'',params:typeof emptyModelParams==='function'?emptyModelParams():{model:'',effort:'',speed:'',context_window:''},source:'fallback',projectDefault:projDef};
}
async function saveProjectDefaultExec(targetLine='',agent='',params=null){
  const cleanLine=String(targetLine||'').trim();
  if(!cleanLine)return;
  const lineObj=(data?.lines||[]).find(l=>l&&l.id===cleanLine);
  if(!lineObj)return;
  const cleanAgent=String(agent||'').trim().toLowerCase();
  const nextAgent=(!cleanAgent||cleanAgent==='none'||cleanAgent==='local'||cleanAgent==='chat')?'':cleanAgent;
  const compact=nextAgent&&(typeof compactClientModelParams==='function')?compactClientModelParams(params):{};
  try{
    const res=await api('/api/line/context',{
      line:cleanLine,
      default_agent:nextAgent,
      default_model_params:compact,
    });
    if(res?.context){
      lineObj.context={...(lineObj.context||{}),...res.context};
      lineObj.default_agent=res.context.default_agent||'';
      lineObj.default_model_params=res.context.default_model_params||{};
    }
    ctxLineDetailCache.delete(cleanLine);
    if(activeThread?.isDraft&&(activeThread.line||'')===cleanLine){
      activeThread._modelTouched=false;
      saveNewChatDraft(cleanLine,{execAgent:'',execParams:null});
    }
    const lbl=nextAgent
      ?(typeof formatExecCascadeTrigger==='function'?formatExecCascadeTrigger(nextAgent,compact).label:nextAgent)
      :'跟随全局';
    render();
    toast(nextAgent?`✓ 已将 ${lbl} 设为「${lineObj.name}」默认模型`:`✓ 已清除「${lineObj.name}」默认模型`);
  }catch(err){
    toast(err?.message||'保存项目默认模型失败');
  }
}
function flushActiveNewChatDraft(){
  if(!activeThread?.isDraft)return;
  const el=document.getElementById('agentInput');
  if(el){
    const val=String(el.value||'');
    activeThread.draftText=val;
    const projDef=getProjectDefaultExec(activeThread.line||'');
    const keepDraftExec=!projDef||Boolean(val.trim());
    saveNewChatDraft(activeThread.line||'',{
      text:val,
      execAgent:(keepDraftExec&&activeThread.execAgent)?activeThread.execAgent:'',
      execParams:(keepDraftExec&&activeThread.execParams)?activeThread.execParams:null,
      ...(activeThread.execMode?{execMode:activeThread.execMode}:{}),
      ...(activeThread.execEnv?{execEnv:activeThread.execEnv}:{}),
    });
  }
}
function readLastExecSelection(targetLine=''){
  const store=_loadJsonStorage(LAST_EXEC_KEY,{global:null,byLine:{}});
  const byLine=(store.byLine&&typeof store.byLine==='object')?store.byLine:{};
  const norm=typeof normalizeClientModelParams==='function'?normalizeClientModelParams:(p=>({model:'',effort:'',speed:'',context_window:'',...(p||{})}));
  const cleanLine=String(targetLine||'').trim();
  const k=_draftLineKey(cleanLine);
  const srvMap=(data?.line_last_exec&&typeof data.line_last_exec==='object')?data.line_last_exec:{};
  const candidates=[];
  // Strict per-project priority first (local project memory -> server project memory)
  if(byLine[k]?.agent)candidates.push({...byLine[k],source:cleanLine?'line_local':'global_local'});
  if(cleanLine&&srvMap[cleanLine]?.agent)candidates.push({agent:srvMap[cleanLine].agent,params:srvMap[cleanLine].model_params,source:'line_server'});
  // Global fallback only when this project has no own history yet
  if(k!=='__global__'&&store.global?.agent)candidates.push({...store.global,source:'global_local'});
  const srvPref=String(data?.ui_prefs?.preferred_exec_agent||'').trim();
  if(srvPref)candidates.push({agent:srvPref,params:null,source:'global_server'});
  const srvEntries=Object.values(srvMap).filter(v=>v&&v.agent).sort((a,b)=>Number(b.updated||0)-Number(a.updated||0));
  if(srvEntries.length)candidates.push({agent:srvEntries[0].agent,params:srvEntries[0].model_params,source:'recent_server'});
  for(const cand of candidates){
    const ag=String(cand.agent||'').trim().toLowerCase();
    if(ag&&isExecAgentSelectable(ag)){
      return {agent:ag,params:norm(cand.params),source:cand.source||'last_exec'};
    }
  }
  return null;
}
let _lastSyncedPrefExecKey='';
function recordLastExecSelection(targetLine='',agent='',params=null){
  const ag=String(agent||'').trim().toLowerCase();
  if(!ag||ag==='chat'||ag==='local'||ag==='none')return;
  const cleanLine=String(targetLine||'').trim();
  // When a project has an explicit default model, temporary switches stay strictly session-only
  // and must never overwrite project history or global defaults.
  if(cleanLine&&getProjectDefaultExec(cleanLine))return;
  const compact=typeof compactClientModelParams==='function'?compactClientModelParams(params):{};
  const entry={agent:ag,params:compact,updatedAt:Date.now()};
  const store=_loadJsonStorage(LAST_EXEC_KEY,{global:null,byLine:{}});
  const byLine=(store.byLine&&typeof store.byLine==='object')?{...store.byLine}:{};
  byLine[_draftLineKey(cleanLine)]=entry;
  // Project-scoped changes NEVER overwrite global memory; only no-project ("global") changes update global.
  const nextGlobal=cleanLine?(store.global||null):entry;
  _saveJsonStorage(LAST_EXEC_KEY,{global:nextGlobal,byLine});
  if(data&&typeof data==='object'){
    if(!cleanLine){
      if(!data.ui_prefs||typeof data.ui_prefs!=='object')data.ui_prefs={};
      data.ui_prefs.preferred_exec_agent=ag;
    }else{
      if(!data.line_last_exec||typeof data.line_last_exec!=='object')data.line_last_exec={};
      data.line_last_exec[cleanLine]={agent:ag,model_params:compact,updated:Math.floor(Date.now()/1000)};
    }
  }
  const paramKey=Object.keys(compact).length?JSON.stringify(compact):'';
  const syncKey=`${cleanLine}|${ag}|${paramKey}`;
  if(syncKey!==_lastSyncedPrefExecKey&&typeof api==='function'){
    _lastSyncedPrefExecKey=syncKey;
    if(cleanLine){
      api('/api/ui/prefs',{line:cleanLine,line_exec_agent:ag,line_exec_params:compact,light:true}).catch(()=>{});
    }else{
      api('/api/ui/prefs',{preferred_exec_agent:ag,model_params:compact,line:'',light:true}).catch(()=>{});
    }
  }
}
if(typeof window!=='undefined'){
  window.readNewChatDraft=readNewChatDraft;
  window.saveNewChatDraft=saveNewChatDraft;
  window.clearNewChatDraftAfterSend=clearNewChatDraftAfterSend;
  window.getProjectDefaultExec=getProjectDefaultExec;
  window.isSameExecConfig=isSameExecConfig;
  window.resolveDefaultExecForLine=resolveDefaultExecForLine;
  window.saveProjectDefaultExec=saveProjectDefaultExec;
  window.readLastExecSelection=readLastExecSelection;
  window.recordLastExecSelection=recordLastExecSelection;
}
function makeDraftThread(targetLine=line,modelOverride='',opts={}){
  const cleanLine=String(targetLine||'').trim();
  const ac=data?.agent_core||{};
  const models=(ac.models&&ac.models.length?ac.models:['deepseek-chat','deepseek-reasoner']);
  const chosen=(modelOverride&&models.includes(modelOverride))?modelOverride:(ac.default_model||models[0]||'deepseek-chat');
  const stamp=Math.floor(Date.now()/1000);
  const draftTitle=typeof tr==='function'?tr('sidebar.newSessionShort',{},'新会话'):appUiText('新会话');
  const savedDraft=opts.ignoreSavedDraft?null:readNewChatDraft(cleanLine);
  const projDef=data?.project_model_rules?.[cleanLine]?.execute||getProjectDefaultExec(cleanLine);
  const lastExec=readLastExecSelection(cleanLine);
  const norm=typeof normalizeClientModelParams==='function'?normalizeClientModelParams:(p=>({model:'',effort:'',speed:'',context_window:'',...(p||{})}));
  const hasSavedText=Boolean(String(savedDraft?.text||'').trim());
  let execAgent=String(opts.execAgent||'').trim().toLowerCase();
  let execParams=opts.execParams?norm(opts.execParams):null;
  let inferredTouched=false;
  if(!execAgent&&savedDraft?.execAgent&&isExecAgentSelectable(savedDraft.execAgent)&&(hasSavedText||!projDef)){
    execAgent=savedDraft.execAgent;
    execParams=norm(savedDraft.execParams);
    if(hasSavedText&&projDef&&!isSameExecConfig(execAgent,execParams,projDef.agent,projDef.params)){
      inferredTouched=true;
    }
  }else if(!execAgent&&projDef&&isExecAgentSelectable(projDef.agent)){
    execAgent=projDef.agent;
    execParams=norm(projDef.params);
  }else if(!execAgent&&lastExec?.agent){
    execAgent=lastExec.agent;
    execParams=norm(lastExec.params);
  }
  const draftText=opts.draftText!==undefined?String(opts.draftText):String(savedDraft?.text||'');
  return {
    id:'',
    isDraft:true,
    line:cleanLine,
    title:draftTitle,
    model:chosen,
    runtime:ac.preferred_runtime||'',
    execAgent,
    execMode:opts.execMode||savedDraft?.execMode||'turbo',
    execEnv:opts.execEnv||savedDraft?.execEnv||'local',
    execParams:execParams||{model:'',effort:'',speed:'',context_window:''},
    draftText,
    _modelTouched:opts._modelTouched!==undefined?Boolean(opts._modelTouched):inferredTouched,
    created:stamp,
    updated:stamp,
    archived_at:0,
    messages:[],
  };
}
async function ensureActiveThread(forceLine=false,allowCreate=true){
  if(!data)return;
  if(activeThread?.isDraft){
    if(forceLine&&(activeThread.line||'')!==(line||'')){
      activeThread=makeDraftThread(line,activeThread.model,{execMode:activeThread.execMode,execEnv:activeThread.execEnv});
    }
    return;
  }
  const liveThreads=(data.agent_threads||[]).filter(t=>!t.archived_at);
  if(!forceLine&&activeThread?.archived_at){
    const same=(data.agent_threads||[]).find(t=>t.id===activeThread.id);
    if(same){
      if(same.updated!==activeThread.updated||same.msg_count!==(activeThread.messages?.length||0)||Boolean(same.archived_at)!==Boolean(activeThread.archived_at)){
        activeThread=await api('/api/agent/thread/'+same.id);
      }
      return;
    }
  }
  const matching=liveThreads.find(t=>t.id===activeThread?.id&&(!forceLine||t.line===line));
  if(matching&&activeThread&&matching.updated===activeThread.updated&&matching.msg_count===(activeThread.messages?.length||0)){
    if(matching.exec_agent!==undefined&&!activeThread.execAgent){
      activeThread.exec_agent=matching.exec_agent;
      activeThread.exec_params=matching.exec_params||{};
    }
    return;
  }
  if(matching){
    activeThread=await api('/api/agent/thread/'+matching.id);
    return;
  }
  const fallback=forceLine
    ? liveThreads.find(t=>t.line===line)
    : (line ? (liveThreads.find(t=>t.line===line)||liveThreads.find(t=>!t.line)) : liveThreads[0]);
  if(fallback){
    activeThread=await api('/api/agent/thread/'+fallback.id);
    return;
  }
  if(!allowCreate){
    activeThread=null;
    return;
  }
  const res=await api('/api/agent/thread',{ensure:true,line});
  activeThread=res.thread;
  data=res.state;
}
async function commitExecCascadeSelection({scope,agent,modelParams,taskId='',threadId='',routingSlot='',triggerEl=null,keepOpen=false}={}){
  const nextAgent=String(agent||'auto').trim().toLowerCase()||'auto';
  const nextParams=typeof normalizeClientModelParams==='function'?normalizeClientModelParams(modelParams):{model:'',effort:'',speed:'',context_window:''};
  const compactParams=typeof compactClientModelParams==='function'?compactClientModelParams(nextParams):{};

  if(scope==='bot'){
    setBotConversationExec(threadId,{agent:nextAgent,params:nextParams});
    if(keepOpen&&triggerEl){
      triggerEl.closest('.select-pill').dataset.pickerTitle='模型 · 当前对话';
      triggerEl.classList.add('is-temp-override');
      syncExecCascadeTrigger(triggerEl,nextAgent,nextParams);
      refreshExecCascadePopoverInPlace();
    }else{
      render();
      document.getElementById('agentInput')?.focus({preventScroll:true});
    }
    return;
  }

  if(nextAgent.startsWith('model:')){
    const pid=nextAgent.slice(6);
    const prov=(data?.providers?.items||[]).find(p=>p&&p.id===pid);
    if(prov&&(prov.ready||prov.manually_configured)&&(!prov.ready||!prov.worker_enabled)){
      try{
        const sv=await api('/api/providers/save',{id:pid,worker_enabled:true,enabled:true,set_active:false});
        if(sv?.state)data=sv.state;
      }catch(_){}
    }
  }

  if(scope==='agent'){
    const isBotScope=(page==='bot'||page==='today')&&typeof botState!=='undefined';
    if(isBotScope&&botState.thread&&(!activeThread||activeThread.id!==botState.thread.id)){
      activeThread=botState.thread;
    }
    if(!activeThread)activeThread=makeDraftThread(isBotScope?(botState.dispatchLine||''):line);
    const prevExecAgent=String(activeThread.execAgent||activeThread.exec_agent||'').trim().toLowerCase();
    const ctx=typeof resolveModelParamsContext==='function'?resolveModelParamsContext(nextAgent):null;
    const nextModel=nextAgent.startsWith('model:')
      ?(nextParams.model||ctx?.defaults?.model||activeThread.model)
      :activeThread.model;
    const targetLineId=isBotScope?(botState.dispatchLine||''):(activeThread.line||line||'');
    const projDef=getProjectDefaultExec(targetLineId);
    const matchesProjDef=Boolean(projDef&&isSameExecConfig(nextAgent,nextParams,projDef.agent,projDef.params));
    activeThread={...activeThread,execAgent:nextAgent,execParams:nextParams,exec_agent:nextAgent,exec_params:compactParams,model:nextModel,_modelTouched:!matchesProjDef};
    if(isBotScope)botState.thread=activeThread;
    recordLastExecSelection(targetLineId,nextAgent,compactParams);
    if(activeThread.id&&!activeThread.isDraft){
      const thEntry=(data?.agent_threads||[]).find(t=>t&&t.id===activeThread.id);
      if(thEntry){
        thEntry.exec_agent=nextAgent;
        thEntry.exec_params=compactParams;
        if(nextAgent.startsWith('model:'))thEntry.model=nextModel;
      }
      api('/api/agent/thread/exec',{
        thread_id:activeThread.id,
        agent:nextAgent,
        model_params:compactParams,
        ...(nextAgent.startsWith('model:')?{model:nextModel}:{}),
      }).catch(()=>{});
    }else if(activeThread.isDraft){
      if(projDef&&matchesProjDef){
        saveNewChatDraft(activeThread.line||'',{execAgent:'',execParams:null});
      }else{
        saveNewChatDraft(activeThread.line||'',{execAgent:nextAgent,execParams:compactParams});
      }
      persistNavSnapshot(navSnapshot());
    }
    if(keepOpen){
      if(typeof syncExecCascadeTrigger==='function'){
        const wrapEl=triggerEl?.closest?.('.select-pill');
        if(wrapEl){
          if(projDef){
            const defLbl=typeof formatExecCascadeTrigger==='function'
              ?formatExecCascadeTrigger(projDef.agent,projDef.params,{compact:true}).label
              :projDef.agent;
            wrapEl.dataset.pickerTitle=matchesProjDef
              ?`项目默认 · ${projDef.lineName}`
              :`本次临时切换（${projDef.lineName} 默认：${defLbl}）`;
          }else{
            wrapEl.dataset.pickerTitle=appUiText('调度模式与执行引擎');
          }
        }
        syncExecCascadeTrigger(triggerEl,nextAgent,nextParams);
        if(triggerEl)triggerEl.classList.toggle('is-temp-override',Boolean(projDef&&!matchesProjDef));
      }
      if(typeof _apDeferredRenderAfterPopover!=='undefined')_apDeferredRenderAfterPopover=true;
    }else if(prevExecAgent.startsWith('model:')!==nextAgent.startsWith('model:')||nextAgent.startsWith('model:')||typeof syncExecCascadeTrigger!=='function'){
      render();
    }else{
      const wrapEl=triggerEl?.closest?.('.select-pill');
      if(wrapEl){
        if(projDef){
          const defLbl=typeof formatExecCascadeTrigger==='function'
            ?formatExecCascadeTrigger(projDef.agent,projDef.params,{compact:true}).label
            :projDef.agent;
          wrapEl.dataset.pickerTitle=matchesProjDef
            ?`项目默认 · ${projDef.lineName}`
            :`本次临时切换（${projDef.lineName} 默认：${defLbl}）`;
        }else{
          wrapEl.dataset.pickerTitle=appUiText('调度模式与执行引擎');
        }
      }
      syncExecCascadeTrigger(triggerEl,nextAgent,nextParams);
      if(triggerEl)triggerEl.classList.toggle('is-temp-override',Boolean(projDef&&!matchesProjDef));
    }
    return;
  }

  if(scope==='omni'){
    const omniLineId=(typeof selectedOmniLine==='function'?selectedOmniLine():(officeState?.omniLine||line||''))||'';
    const omniProjDef=getProjectDefaultExec(omniLineId);
    const omniMatchesDef=Boolean(omniProjDef&&isSameExecConfig(nextAgent,nextParams,omniProjDef.agent,omniProjDef.params));
    if(typeof officeState!=='undefined'){
      officeState.omniAgent=nextAgent;
      officeState.omniParams=nextParams;
    }
    recordLastExecSelection(omniLineId,nextAgent,compactParams);
    if(triggerEl&&typeof syncExecCascadeTrigger==='function'){
      syncExecCascadeTrigger(triggerEl,nextAgent,nextParams);
      triggerEl.classList.toggle('is-temp-override',Boolean(omniProjDef&&!omniMatchesDef));
    }else if(page==='office'&&typeof patchOfficeInPlace==='function'&&patchOfficeInPlace()){}
    else{render();}
    return;
  }

  if(scope==='mobile'){
    const mobLineId=mobileCodexState?.compose?.line||line||'';
    const mobProjDef=getProjectDefaultExec(mobLineId);
    const mobMatchesDef=Boolean(mobProjDef&&isSameExecConfig(nextAgent,nextParams,mobProjDef.agent,mobProjDef.params));
    if(typeof mobileCodexState!=='undefined'&&mobileCodexState.compose){
      mobileCodexState.compose.agent=nextAgent;
      mobileCodexState.compose.modelParams=nextParams;
      mobileCodexState.compose._agentTouched=!mobMatchesDef;
    }
    recordLastExecSelection(mobLineId,nextAgent,compactParams);
    if(typeof syncExecCascadeTrigger==='function'){
      syncExecCascadeTrigger(triggerEl,nextAgent,nextParams);
      if(triggerEl)triggerEl.classList.toggle('is-temp-override',Boolean(mobProjDef&&!mobMatchesDef));
    }else{
      render();
    }
    return;
  }

  if(scope==='followup'||scope==='session-active'||scope==='briefing'){
    const prevFollowSnap={
      taskId:typeof sessionFollowupTaskId!=='undefined'?sessionFollowupTaskId:'',
      agent:typeof sessionFollowupAgentVal!=='undefined'?sessionFollowupAgentVal:'',
      params:typeof sessionFollowupParams!=='undefined'?{...sessionFollowupParams}:emptyModelParams(),
      touched:typeof sessionFollowupParamsTouched!=='undefined'?sessionFollowupParamsTouched:false,
    };
    if(scope==='followup'||(taskId&&sessionTarget?.id===taskId)){
      if(typeof setSessionFollowupExecState==='function'){
        setSessionFollowupExecState(taskId||sessionTarget?.id||'',nextAgent,nextParams,{touched:true});
      }else{
        if(typeof sessionFollowupAgentVal!=='undefined')sessionFollowupAgentVal=nextAgent;
        if(typeof sessionFollowupParams!=='undefined')sessionFollowupParams=nextParams;
      }
    }
    if(typeof syncExecCascadeTrigger==='function'){
      syncExecCascadeTrigger(triggerEl,nextAgent,nextParams);
    }
    if(!taskId){
      if(!keepOpen)render();
      return true;
    }
    try{
      let cur=(typeof officeState!=='undefined'&&officeState.taskDetail?.id===taskId&&officeState.taskDetail)
        ||(sessionTaskDetail?.id===taskId&&sessionTaskDetail)
        ||(editingTask?.id===taskId&&editingTask)
        ||data?.tasks?.find(x=>x.id===taskId);
      if(!cur||typeof cur.revision!=='number'){
        cur=await api('/api/task/'+taskId);
      }
      if(scope==='briefing')recordLastExecSelection(cur?.line||line||'',nextAgent,compactParams);
      await api('/api/task/action',{
        id:taskId,
        action:'config',
        remember_selection:scope==='briefing',
        preserve_phases:scope!=='briefing',
        agent:nextAgent,
        model_params:compactParams,
        revision:cur.revision,
      });
      data=await fetchAppState({lite:true});
      const fresh=await api('/api/task/'+taskId);
      if(typeof officeState!=='undefined'&&officeState.taskDetail?.id===taskId)officeState.taskDetail=fresh;
      if(sessionTaskDetail?.id===taskId)sessionTaskDetail=fresh;
      if(editingTask?.id===taskId)editingTask=fresh;
      if(keepOpen&&_apCascadeState?.trigger===triggerEl&&triggerEl?.isConnected){
        syncExecCascadeTrigger(triggerEl,nextAgent,nextParams);
        if(typeof _apDeferredRenderAfterPopover!=='undefined')_apDeferredRenderAfterPopover=true;
      }else if(page==='office'&&typeof patchOfficeInPlace==='function'&&patchOfficeInPlace()){}
      else{render({afterInteraction:true});}
      if(!keepOpen){
        const lbl=typeof formatExecCascadeTrigger==='function'?formatExecCascadeTrigger(nextAgent,nextParams).label:nextAgent;
        toast('已切换为 '+lbl);
      }
      return true;
    }catch(err){
      if((scope==='followup'||(taskId&&sessionTarget?.id===taskId))&&typeof setSessionFollowupExecState==='function'){
        setSessionFollowupExecState(prevFollowSnap.taskId,prevFollowSnap.agent,prevFollowSnap.params,{touched:prevFollowSnap.touched});
      }
      toast(err?.message||'切换执行配置失败');
      if(!keepOpen)render();
      return false;
    }
  }

  if(scope==='line-modal-default'){
    const isClear=(nextAgent==='none');
    lineModalState.defaultAgent=isClear?'':nextAgent;
    lineModalState.defaultModelParams=isClear?{}:compactParams;
    if(typeof syncExecCascadeTrigger==='function'){
      syncExecCascadeTrigger(triggerEl,isClear?'none':nextAgent,isClear?emptyModelParams():nextParams);
    }
    const clrBtn=document.getElementById('lineDefaultClearBtn');
    if(clrBtn)clrBtn.hidden=isClear;
    return;
  }

  if(scope==='wf-main'||scope==='wf-ob'){
    if(typeof applyWorkflowStageEngineSelection==='function'){
      applyWorkflowStageEngineSelection({
        isOb:scope==='wf-ob',
        stageId:routingSlot,
        agent:nextAgent,
        modelParams:compactParams,
        keepOpen,
        triggerEl,
      });
    }
    return;
  }

  if(scope==='my-workflow-node'){
    if(typeof applyMyWorkflowNodeEngineSelection==='function'){
      applyMyWorkflowNodeEngineSelection(routingSlot,nextAgent);
    }
    return;
  }

  if(scope==='profile-modal-orch'||scope==='profile-modal-exec'||scope==='profile-modal-stage'||scope==='profile-modal-fallback'||scope==='profile-modal-thinking'||scope==='profile-modal-pool-add'){
    const st=window._routingProfileModalState;
    if(st){
      if(scope==='profile-modal-orch'){
        st.orchestrator=nextAgent;
        st.orchestratorParams=compactParams;
      }else if(scope==='profile-modal-exec'){
        st.executor=nextAgent;
        st.executorParams=compactParams;
      }else if(scope==='profile-modal-stage'){
        const stage=(st.stages||[]).find(s=>s&&s.id===routingSlot);
        if(stage){
          stage.agent=nextAgent;
          stage.model_params=compactParams;
        }
      }else if(scope==='profile-modal-fallback'){
        st.executorFallback=nextAgent;
        st.executorFallbackParams=compactParams;
      }else if(scope==='profile-modal-thinking'){
        if(nextAgent&&nextAgent!=='auto'&&nextAgent!=='none'){
          st.thinkingModel=nextAgent;
          st.thinkingModelParams=compactParams;
          const pool=Array.isArray(st.modelPool)?st.modelPool:[];
          const k=typeof _rpmPoolKey==='function'?_rpmPoolKey(nextAgent,compactParams):`${nextAgent}|${compactParams.model||''}|${compactParams.effort||''}`;
          if(!pool.some(m=>(typeof _rpmPoolKey==='function'?_rpmPoolKey(m.agent,m.model_params):`${m.agent}|${m.model_params?.model||''}|${m.model_params?.effort||''}`)===k)){
            pool.unshift({id:`mp_${Date.now().toString(36).slice(-5)}`,agent:nextAgent,model_params:compactParams,note:''});
            st.modelPool=pool.slice(0,16);
          }
          if(typeof renderRoutingProfileModalBody==='function')renderRoutingProfileModalBody();
          return;
        }
      }else if(scope==='profile-modal-pool-add'){
        if(nextAgent&&nextAgent!=='auto'&&nextAgent!=='none'){
          const pool=Array.isArray(st.modelPool)?st.modelPool:[];
          const k=typeof _rpmPoolKey==='function'?_rpmPoolKey(nextAgent,compactParams):`${nextAgent}|${compactParams.model||''}|${compactParams.effort||''}`;
          if(pool.some(m=>(typeof _rpmPoolKey==='function'?_rpmPoolKey(m.agent,m.model_params):`${m.agent}|${m.model_params?.model||''}|${m.model_params?.effort||''}`)===k)){
            toast('该模型已在集合中');
          }else if(pool.length>=16){
            toast('模型集合最多支持 16 个模型');
          }else{
            pool.push({id:`mp_${Date.now().toString(36).slice(-5)}`,agent:nextAgent,model_params:compactParams,note:''});
            st.modelPool=pool;
            if(typeof renderRoutingProfileModalBody==='function')renderRoutingProfileModalBody();
          }
          return;
        }
      }
    }
    if(typeof syncExecCascadeTrigger==='function'){
      syncExecCascadeTrigger(triggerEl,nextAgent,nextParams);
    }
    return;
  }

  if(scope==='routing-stage'||scope==='routing-fallback'||scope==='routing-lane'){
    if(typeof syncExecCascadeTrigger==='function'){
      syncExecCascadeTrigger(triggerEl,nextAgent,nextParams);
    }
    try{
      let r=null;
      let msg='调度策略已更新';
      if(scope==='routing-stage'){
        const curR=data?.providers?.routing||{};
        const stages=(curR.stages||[]).map(s=>({...s}));
        const st=stages.find(s=>s.id===routingSlot);
        if(st){
          st.agent=nextAgent;
          st.model_params=compactParams;
          r=await api('/api/providers/routing',{mode:'role',stages});
        }else if(['planner','executor','reviewer'].includes(routingSlot)){
          r=await api('/api/providers/routing',{mode:'role',[routingSlot]:nextAgent});
        }
        msg='已更新环节引擎与模型';
      }else if(scope==='routing-fallback'){
        r=await api('/api/providers/routing',{executor_fallback:nextAgent,executor_fallback_params:compactParams});
        msg='已更新备选顺延引擎与模型';
      }else if(scope==='routing-lane'&&routingSlot){
        r=await api('/api/providers/routing',{lane_overrides:{[routingSlot]:nextAgent},lane_override_params:{[routingSlot]:compactParams}});
        msg='已更新通道特派配置';
      }
      if(r?.state)data=r.state;
      if(keepOpen&&typeof syncExecCascadeTrigger==='function'){
        syncExecCascadeTrigger(triggerEl,nextAgent,nextParams);
      }else{
        render();
        const lbl=typeof formatExecCascadeTrigger==='function'?formatExecCascadeTrigger(nextAgent,nextParams).label:nextAgent;
        toast(`${msg}：${lbl}`);
      }
    }catch(err){
      toast(err?.message||'保存调度配置失败');
      if(!keepOpen)render();
    }
  }
}

const agentDraftEdits=new Map();
const composerFlights=new Map();
const followupFlights=new Set();
function composerFlightKey(opts={}){
  const bot=Boolean(opts.isBot||page==='bot'||page==='today');
  const member=bot?(botState.activeBotId||'master'):'';
  const matter=bot&&botState.rightMode!=='chat'?botState.activeDetail?.matter?.id:'';
  const thread=bot?(matter?botState.activeDetail?.thread:botState.memberThreads?.[member]||botState.thread):activeThread;
  return JSON.stringify([activePeerId,member,matter||'',thread?.id||'',bot?botState.followupTaskId||'':thread?.line||(typeof line==='undefined'?'':line)]);
}
function currentComposerFlight(){return composerFlights.get(composerFlightKey());}
function composerSendingSnapshot(){
  const flight=currentComposerFlight();
  return Boolean(flight&&flight.edit===agentDraftEdits.get(flight.editKey));
}
async function runComposerSend(send,text,opts){
  const key=composerFlightKey(opts);
  const existing=composerFlights.get(key);
  const scope=opts.scopeKey||document.getElementById('agentInput')?.dataset?.draftScope||'';
  const editKey=taskDraftKey(scope);
  const edit=agentDraftEdits.get(editKey);
  const attachments=JSON.stringify((opts.attachments||[]).map(item=>item.id));
  if(existing&&existing.send===send&&existing.text===text&&existing.edit===edit&&
      existing.editKey===editKey&&existing.attachments===attachments)return existing.promise;
  const flight={key,send,text,editKey,edit,attachments,
    operation:existing&&existing.text===text?crypto.randomUUID():undefined,
    controller:typeof AbortController==='undefined'?null:new AbortController()};
  composerFlights.set(key,flight);
  try{
    flight.promise=send(text,opts,flight);
    return await flight.promise;
  }finally{
    const latest=composerFlights.get(flight.key)===flight;
    if(latest)composerFlights.delete(flight.key);
    if(latest&&flight.key===composerFlightKey()){
      if(typeof clearBotThinkingState==='function')clearBotThinkingState();
      render();
    }
  }
}
function agentAttachmentReceipt(scopeKey,atts,refs){
  const att=typeof getComposerAttBucket==='function'?getComposerAttBucket('agent',scopeKey):null;
  const ctx=typeof getComposerCtxBucket==='function'?getComposerCtxBucket('agent',scopeKey):null;
  const sent=new Set([...atts,...refs]);
  return ()=>{
    for(const bucket of [att,ctx]){
      if(bucket?.items)bucket.items=bucket.items.filter(item=>!sent.has(item));
    }
    if(typeof persistComposerAttBuckets==='function')persistComposerAttBuckets();
    if(typeof persistComposerCtxBuckets==='function')persistComposerCtxBuckets();
  };
}
async function sendAgentMessage(text,opts={}){
  return runComposerSend(sendAgentMessageOnce,text,opts);
}
async function sendAgentMessageOnce(text,opts,flight){
  const agentChatAbort=flight.controller;
  const sendPeer=activePeerId;
  const isBotMode=Boolean(opts?.isBot||page==='bot'||page==='today');
  const agentScopeKey=String(opts?.scopeKey||(typeof resolveActiveAgentDraftScope==='function'?resolveActiveAgentDraftScope({isBot:isBotMode}):'')).trim();
  const inputAtSend=document.getElementById('agentInput');
  const snapshot=String(inputAtSend?.value??text??'');
  const draftKey=taskDraftKey(agentScopeKey);
  const editAtSend=agentDraftEdits.get(draftKey);
  const atts=Array.isArray(opts?.attachments)?opts.attachments:[];
  // A quick action is independent of the draft and its pending references.
  const workspaceAction=isBotMode&&!atts.length?opts.workspaceAction:'';
  const fromButton=Boolean(workspaceAction||opts.fromButton);
  const prevCtxItems=!fromButton&&typeof getComposerCtxItems==='function'?[...getComposerCtxItems('agent',agentScopeKey)]:[];
  const rawMsg=String(text||'').trim();
  const mergedMsg=!fromButton&&typeof appendComposerCtxToText==='function'?appendComposerCtxToText(rawMsg,'agent',agentScopeKey):rawMsg;
  if((!mergedMsg&&!atts.length))return;
  const pinnedId=isBotMode&&!fromButton&&botState.rightMode==='chat'?botState.followupTaskId:'';
  const pinnedTask=pinnedId?_botResolveFollowupTargetTask(pinnedId):null;
  const sendingBotId=isBotMode?(String(botState?.activeBotId||'master').trim()||'master'):'';
  const sendingIsMatterChat=Boolean(isBotMode&&typeof botState!=='undefined'&&botState.rightMode!=='chat'&&botState.rightMode!=='rules'&&botState.rightMode!=='overview'&&botState.activeDetail?.thread?.id);
  const sendingMatterId=sendingIsMatterChat?String(botState.activeDetail?.matter?.id||''):'';
  const sendingDispatchLine=isBotMode?String(botState?.dispatchLine||''):'';
  const sendingBotExec=isBotMode?(opts.botExec||resolveBotComposerExec(document.getElementById('agentForm')?.dataset.botExecKey)):null;
  const sendingBotApprovalMode=(isBotMode&&typeof hasResolvedBotApprovalMode==='function'&&hasResolvedBotApprovalMode()&&typeof getBotApprovalMode==='function')?getBotApprovalMode():'';
  const sendingMatterFocusedCtx=(!pinnedTask&&isBotMode&&typeof buildBotFocusedContextPayload==='function')?buildBotFocusedContextPayload():null;
  const _isStillOnSendingBotView=()=>Boolean(
    isBotMode&&typeof botState!=='undefined'&&(page==='bot'||page==='today')
    &&(sendingIsMatterChat
      ?(botState.activeDetail?.matter?.id===sendingMatterId)
      :((String(botState.activeBotId||'master').trim()||'master')===sendingBotId&&botState.rightMode==='chat'))
  );
  if(pinnedId){
    if(!pinnedTask?.line||!Number.isInteger(pinnedTask.revision)){
      toast('任务已变更，请刷新后重新选择');
      return;
    }
    const member=_getActiveBotMember();
    if(member&&!member.is_master&&member.line&&member.line!==pinnedTask.line){
      toast('请选择当前 Bot 所属项目的任务');
      return;
    }
  }
  const msg=mergedMsg||(typeof defaultAttachmentPrompt==='function'?defaultAttachmentPrompt(atts,'chat'):'请分析附带文件与图片');
  if(data?.onboarding&&(!data.onboarding.completed||!data.onboarding.inline_ready_dismissed)&&data?.providers?.any_ai_ready){
    data.onboarding.completed=true;
    data.onboarding.inline_ready_dismissed=true;
    if(typeof botState!=='undefined'&&botState.ob)botState.ob.justConnectedLabel='';
    api('/api/onboarding',{completed:true,inline_ready_dismissed:true}).catch(()=>{});
  }
  let sendTargetThread=isBotMode?null:activeThread;
  if(isBotMode&&typeof botState!=='undefined'){
    if(sendingIsMatterChat){
      sendTargetThread={...botState.activeDetail.thread,isBotThread:true};
    }else{
      let memberTh=botState.memberThreads?.[sendingBotId]||((botState.thread?._botMemberId||'master')===sendingBotId?botState.thread:null);
      if(!memberTh?.id&&typeof ensureBotThread==='function'){
        memberTh=await ensureBotThread(false,sendingBotId);
        if(sendPeer!==activePeerId||!_isStillOnSendingBotView())return;
        if(!memberTh?.id){toast('会话加载失败，输入已保留，请重试');return;}
        const resolvedKey=composerFlightKey(opts);
        if(resolvedKey!==flight.key&&composerFlights.get(flight.key)===flight){
          composerFlights.delete(flight.key);
          if(composerFlights.has(resolvedKey)){toast('会话已更新，输入已保留');return;}
          flight.key=resolvedKey;
          composerFlights.set(resolvedKey,flight);
        }
        if(pinnedTask&&(!memberTh?.id||(String(botState.activeBotId||'master').trim()||'master')!==sendingBotId||botState.followupTaskId!==pinnedId))return;
      }
      sendTargetThread=memberTh||null;
    }
    if(sendTargetThread&&_isStillOnSendingBotView())activeThread=sendTargetThread;
  }
  const creatingNew=isBotMode
    ?false
    :(!sendTargetThread||sendTargetThread.isDraft||!sendTargetThread.id||(sendTargetThread.line||'')!==(line||''));
  if(creatingNew&&(!sendTargetThread||!sendTargetThread.isDraft||(sendTargetThread.line||'')!==(line||''))){
    sendTargetThread=makeDraftThread(line);
    activeThread=sendTargetThread;
  }
  if(!sendTargetThread){
    sendTargetThread={id:'',isBotThread:isBotMode,isDraft:false,line:'',title:'Veeco Bot',model:data?.agent_core?.default_model||'deepseek-chat',execAgent:'auto',execMode:'turbo',execEnv:'local',messages:[],...(isBotMode?{_botMemberId:sendingBotId||'master'}:{})};
    if(!isBotMode||_isStillOnSendingBotView())activeThread=sendTargetThread;
  }
  const prevThread=sendTargetThread;
  const targetLine=pinnedTask?.line||(sendingIsMatterChat?String(botState.activeDetail?.matter?.line||sendTargetThread.line||'').trim():(isBotMode?sendingDispatchLine:(sendTargetThread.line||'')));
  const threadId=creatingNew?'':(sendTargetThread.id||'');
  const ac=data?.agent_core||{};
  const botExec=sendingBotExec;
  const resolvedExec=botExec||(typeof resolveThreadExecState==='function'
    ?resolveThreadExecState(sendTargetThread,ac,creatingNew)
    :{
      agent:sendTargetThread.execAgent||sendTargetThread.exec_agent||(ac.active_provider?('model:'+ac.active_provider):'chat'),
      params:typeof normalizeClientModelParams==='function'?normalizeClientModelParams(sendTargetThread.execParams||sendTargetThread.exec_params):{model:'',effort:'',speed:'',context_window:''},
    });
  const curExecAgent=resolvedExec.agent;
  const isModelProvider=curExecAgent.startsWith('model:');
  const cliAgentForChat=(!isModelProvider&&curExecAgent&&curExecAgent!=='chat')?curExecAgent:'';
  const curExecParams=(isModelProvider||cliAgentForChat||!isBotMode)?resolvedExec.params:emptyModelParams();
  const provCtx=(isModelProvider&&typeof resolveModelParamsContext==='function')?resolveModelParamsContext(curExecAgent):null;
  const providerId=isModelProvider?(provCtx?.providerId||curExecAgent.slice(6)):(curExecAgent==='chat'?'chat':'');
  const modelEl=document.getElementById('agentModel');
  const model=(isModelProvider?(curExecParams.model||provCtx?.defaults?.model):'')
    ||(!isBotMode&&modelEl?modelEl.value:'')
    ||(isBotMode||resolvedExec.stale?'':sendTargetThread?.model)
    ||ac.default_model
    ||'deepseek-chat';
  const firstFolder=prevCtxItems.find(x=>x&&x.kind==='folder');
  const firstTaskRef=prevCtxItems.find(x=>x&&x.kind==='task_ref'&&x.taskId);
  const refTaskIds=prevCtxItems.filter(x=>x&&x.kind==='task_ref'&&x.taskId).map(x=>String(x.taskId));
  const snippetSource=rawMsg||(firstTaskRef?`结合「${firstTaskRef.title||firstTaskRef.tag}」继续推进`:(firstFolder?`分析目录：${firstFolder.label||firstFolder.path}`:msg));
  const snippet=snippetSource.split(/\r?\n/)[0].slice(0,24).trim();
  const optimistic={id:'pending-'+Date.now(),role:'user',content:msg,attachments:atts,runtime:'',model:'',tools:[],cards:[],created:Math.floor(Date.now()/1000)};
  let optimisticThread={
    ...sendTargetThread,
    ...(sendTargetThread.isDraft?{draftText:snapshot}:{}),
    title:(creatingNew&&snippet)?snippet:sendTargetThread.title,
    messages:[...(sendTargetThread.messages||[]),optimistic],
  };
  if(isBotMode&&typeof botState!=='undefined'){
    if(sendingIsMatterChat){
      if(botState.activeDetail?.thread?.id===optimisticThread.id){
        botState.activeDetail={...botState.activeDetail,thread:optimisticThread};
      }
      if(_isStillOnSendingBotView())activeThread=optimisticThread;
    }else{
      optimisticThread={...optimisticThread,isBotThread:true,_botMemberId:sendingBotId};
      if(botState.memberThreads)botState.memberThreads[sendingBotId]=optimisticThread;
      if(_isStillOnSendingBotView()){
        botState.thread=optimisticThread;
        botState.threadLoaded=true;
        activeThread=optimisticThread;
      }
    }

    if(botState.viewMode!=='chat')botState.chatSheetOpen=true;
  }else{
    activeThread=optimisticThread;
  }
  const focusedCtx=pinnedTask?_botTaskFocus(pinnedTask,botExec,prevThread):sendingMatterFocusedCtx;
  const acknowledgeDraft=()=>{
    if(fromButton||editAtSend!==agentDraftEdits.get(draftKey)||snapshot.trim()!==rawMsg)return;
    if(sendPeer!==activePeerId){
      const saved=_loadJsonStorage(_AGENT_SCOPE_DRAFTS_LS_KEY,{})[draftKey];
      if(saved?.text===snapshot)_saveBoundedDraftMap(_AGENT_SCOPE_DRAFTS_LS_KEY,draftKey,'');
      return;
    }
    const here=isBotMode?_isStillOnSendingBotView():activeThread?.id===optimisticThread?.id;
    const input=here?document.getElementById('agentInput'):null;
    if(input&&(input.value!==snapshot||input.dataset?.draftScope&&input.dataset.draftScope!==agentScopeKey))return;
    if(input){input.value='';syncComposerTextareaHeight(input,{keepScrollPinned:false});}
    if(here&&isBotMode&&botState.draftInput===snapshot)botState.draftInput='';
    if(agentScopeKey&&loadAgentScopeDraft(agentScopeKey)===snapshot)clearAgentScopeDraft(agentScopeKey);
    if(here&&creatingNew&&typeof saveNewChatDraft==='function')saveNewChatDraft(targetLine,{text:''});
  };
  const commitAttachments=agentAttachmentReceipt(agentScopeKey,atts,prevCtxItems);
  if(!fromButton&&editAtSend===agentDraftEdits.get(draftKey)&&snapshot.trim()===rawMsg){
    if(inputAtSend&&inputAtSend.value===snapshot){
      inputAtSend.value='';
      syncComposerTextareaHeight(inputAtSend,{keepScrollPinned:false});
    }
    if(isBotMode&&typeof botState!=='undefined'&&botState.draftInput===snapshot)botState.draftInput='';
    if(agentScopeKey&&typeof loadAgentScopeDraft==='function'&&loadAgentScopeDraft(agentScopeKey)===snapshot&&typeof clearAgentScopeDraft==='function'){
      clearAgentScopeDraft(agentScopeKey);
    }
    if(creatingNew&&typeof saveNewChatDraft==='function')saveNewChatDraft(targetLine,{text:''});
  }
  let _botThinkDelayTimer=null;
  const _startBotChatThinking=()=>{
    if(currentComposerFlight()!==flight||!isBotMode||typeof setBotThinkingPhase!=='function')return;
    setBotThinkingPhase('chat',{
      hasImages:atts.length>0,
      targetBotId:sendingBotId||'master',
      targetMatterId:sendingMatterId,
      targetThreadId:threadId||optimisticThread?.id||'',
    });
  };
  if(isBotMode&&typeof setBotThinkingPhase==='function'){
    if(opts?.instantPulse&&!atts.length&&typeof setTimeout==='function'){
      _botThinkDelayTimer=setTimeout(_startBotChatThinking,120);
    }else{
      _startBotChatThinking();
    }
  }
  page=isBotMode?'bot':'agent';
  render();
  scrollChatBottom();
  let failed=false;
  let accepted=false;
  try{
    const compactP=typeof compactClientModelParams==='function'?compactClientModelParams(curExecParams):{};
    const sendParams=Object.keys(compactP).length>0||Boolean(prevThread?.execParams);
    const attIds=(pinnedTask||(sendingIsMatterChat&&targetLine))?await _botTaskAttachmentIds(atts,targetLine,agentChatAbort?.signal)
      :atts.map(a=>a.id).filter(Boolean);
    const payload={
      thread_id:threadId,message:isBotMode?mergedMsg:msg,model,line:targetLine,
      ...(creatingNew?{create_new:true}:{}),
      ...(workspaceAction?{workspace_action:workspaceAction}:{}),
      ...(pinnedTask?{bot_member_id:sendingBotId}:{}),
      ...(isBotMode?{page_context:'bot',remember_selection:false,inherit_project_exec:!(botExec?.turn || botExec?.quickRule),...(sendingBotApprovalMode?{approval_mode:sendingBotApprovalMode}:{})}:{}),
      ...(focusedCtx?{focused_context:focusedCtx}:{}),...(providerId?{provider_id:providerId}:{}),...(cliAgentForChat?{cli_agent:cliAgentForChat}:{}),
      ...(sendParams?{model_params:compactP}:{}),...(attIds.length?{attachment_ids:attIds}:{}),
      ...(refTaskIds.length?{referenced_task_ids:refTaskIds}:{}),
    };
    if(sendPeer!==activePeerId)throw new Error('设备已切换，未发送');
    const res=await api('/api/agent/chat',payload,{peerId:sendPeer,operation:flight.operation,signal:agentChatAbort?.signal});
    if(pinnedTask){
      const follow=res.followup;
      if(follow?.task_id!==pinnedId||!['queued','followup','chat','steered','material'].includes(follow.mode)){
        throw new Error(res.assistant_message?.content||'追问未送达，已保留输入');
      }
    }
    accepted=true;
    if(!fromButton)commitAttachments();
    acknowledgeDraft();
    if(currentComposerFlight()!==flight)return;
    if(sendPeer!==activePeerId||(!isBotMode&&activeThread?.id!==optimisticThread?.id))return;
    if(res.replayed){
      toast('消息已送达，正在刷新会话');
      refresh(true,{forceRender:true}).catch(()=>toast('已发送，详情刷新失败'));
      return;
    }
    if(pinnedTask){
      const follow=res.followup;
      if(botState.activeBotId!==sendingBotId||botState.thread?.id!==threadId)return;
      if(botState.followupTaskId===pinnedId){
        botState.followupTaskId='';
        _botSaveMemberViewPref(sendingBotId);
      }
      if(follow.mode==='followup'||follow.mode==='steered'){
        liveTaskStreams.delete(pinnedId);
        if(_taskStreamTid===pinnedId)closeTaskEventStream();
        autoAckRecent.delete(pinnedId);
        clearWorkStreamOpen(pinnedId);
        notifyNativeNotchRefresh();
      }
    }
    if(creatingNew){
      const liveAfterSend=String(document.getElementById('agentInput')?.value||'');
      if(!isBotMode)recordLastExecSelection(targetLine,curExecAgent,compactP);
      clearNewChatDraftAfterSend(targetLine);
      if(liveAfterSend.trim()&&res?.thread?.id&&typeof saveAgentScopeDraft==='function'){
        saveAgentScopeDraft('thread:'+String(res.thread.id),liveAfterSend);
      }
    }
    if(isBotMode&&typeof botState!=='undefined'){
      const targetBotId=sendingBotId||'master';
      const resolvedBotThread={
        ...res.thread,
        isBotThread:true,
        _botMemberId:targetBotId,
        execAgent:prevThread?.execAgent||res.thread?.exec_agent||'',
        execParams:prevThread?.execParams||res.thread?.exec_params||null,
        execMode:prevThread?.execMode||'turbo',
        execEnv:prevThread?.execEnv||'local',
        _modelTouched:Boolean(prevThread?._modelTouched),
      };
      if(sendingIsMatterChat){
        if(botState.activeDetail&&botState.activeDetail.matter?.thread_id===res.thread?.id){
          botState.activeDetail={...botState.activeDetail,thread:resolvedBotThread};
        }
        if(_isStillOnSendingBotView())activeThread=resolvedBotThread;
      }else{
        if(botState.memberThreads)botState.memberThreads[targetBotId]=resolvedBotThread;
        if((String(botState.activeBotId||'master').trim()||'master')===targetBotId){
          botState.thread=resolvedBotThread;
          botState.threadLoaded=true;
          if((page==='bot'||page==='today')&&botState.rightMode==='chat'&&!botState.activeDetail?.thread?.id)activeThread=resolvedBotThread;
        }
      }
    }else{
      activeThread=res.thread;
      sessionTarget={kind:'thread',id:res.thread.id};
    }
    trackMaterials(data,res.state);
    data=res.state;
    const dtid=isBotMode&&res?.direct_task_id?String(res.direct_task_id).trim():'';
    if(dtid&&_isStillOnSendingBotView()&&typeof botState!=='undefined'){
      botState.rightMode='task';
      botState.selectedTaskId=dtid;
      botState.selectedTaskKind='task';
      botState.selectedMatterId='';
      botState.selectedNodeId='';
      botState.activeDetail=null;
      if(typeof fetchSessionTaskDetail==='function')fetchSessionTaskDetail(dtid);
    }
    if(isBotMode&&typeof loadBotWorkspace==='function')loadBotWorkspace(true,{fresh:true,keepSelection:true,quiet:true});
    else if(isBotMode&&typeof loadBotOverview==='function')loadBotOverview(true);
  }catch(err){
    if(sendPeer!==activePeerId||currentComposerFlight()!==flight)return;
    if(accepted){toast("已发送，会话刷新失败，请刷新重试");return;}
    if(pinnedTask&&((String(botState.activeBotId||'master').trim()||'master')!==sendingBotId||botState.thread?.id!==threadId)){
      if(err?.name!=='AbortError')toast(err.message);
      return;
    }
    failed=true;
    if(!fromButton&&editAtSend===agentDraftEdits.get(draftKey)&&prevCtxItems.length&&typeof getComposerCtxBucket==='function'){
      const bucket=getComposerCtxBucket('agent',agentScopeKey);
      if(bucket&&!bucket.items?.length)bucket.items=[...prevCtxItems];
    }
    const stillOnOriginView=isBotMode?_isStillOnSendingBotView():activeThread?.id===optimisticThread?.id;
    if(!stillOnOriginView){
      if(!fromButton&&agentScopeKey&&!loadAgentScopeDraft(agentScopeKey))saveAgentScopeDraft(agentScopeKey,rawMsg);
      toast(err.message);
      return;
    }
    const liveInp=document.getElementById('agentInput');
    const hasNewLiveDraft=stillOnOriginView&&(agentDraftEdits.get(draftKey)!==editAtSend||Boolean(liveInp?.value&&liveInp.value!==snapshot));
    if(!isBotMode){
      activeThread=hasNewLiveDraft&&prevThread?.isDraft?{...prevThread,draftText:String(liveInp.value||'')}:prevThread;
    }else if(typeof botState!=='undefined'){
      const targetBotId=sendingBotId||'master';
      if(sendingIsMatterChat){
        if(botState.activeDetail?.thread?.id===prevThread?.id){
          botState.activeDetail={...botState.activeDetail,thread:prevThread};
        }
        if(stillOnOriginView)activeThread=prevThread;
      }else{
        if(botState.memberThreads)botState.memberThreads[targetBotId]=prevThread;
        if((String(botState.activeBotId||'master').trim()||'master')===targetBotId){
          botState.thread=prevThread;
          if((page==='bot'||page==='today')&&botState.rightMode==='chat'&&!botState.activeDetail?.thread?.id)activeThread=prevThread;
        }
      }
      if(!fromButton&&stillOnOriginView&&!hasNewLiveDraft)botState.draftInput=rawMsg;
    }
    if(!fromButton&&!hasNewLiveDraft){
      if(stillOnOriginView&&liveInp&&rawMsg){liveInp.value=rawMsg;syncComposerTextareaHeight(liveInp,{keepScrollPinned:false});}
      if(agentScopeKey&&(agentScopeKey.startsWith('thread:')||agentScopeKey.startsWith('bot:'))&&rawMsg)saveAgentScopeDraft(agentScopeKey,rawMsg);
    }
    if(err?.name!=='AbortError')toast(err.message);
  }finally{
    if(_botThinkDelayTimer){clearTimeout(_botThinkDelayTimer);_botThinkDelayTimer=null;}
    if(currentComposerFlight()===flight)render();
    if(failed&&!fromButton&&editAtSend===agentDraftEdits.get(draftKey)&&sendPeer===activePeerId&&(isBotMode?_isStillOnSendingBotView():activeThread?.id===prevThread?.id)){
      const restoreEl=document.getElementById('agentInput');
      if(restoreEl&&!restoreEl.value&&rawMsg){restoreEl.value=rawMsg;syncComposerTextareaHeight(restoreEl,{keepScrollPinned:false});}
    }
    if(currentComposerFlight()===flight&&(!isBotMode||_isStillOnSendingBotView())&&!_chatUserScrolledUp)scrollChatBottom();
  }
}
async function dispatchNewSessionTask(rawText,opts={}){
  return runComposerSend(dispatchNewSessionTaskOnce,rawText,opts);
}
async function dispatchNewSessionTaskOnce(rawText,opts,flight){
  const sendPeer=activePeerId;
  const agentChatAbort=flight.controller;
  const isCurrent=()=>sendPeer===activePeerId&&currentComposerFlight()===flight;
  let submittedOk=false;
  const isBotMode=Boolean(opts?.isBot||page==='bot'||page==='today');
  const agentScopeKey=String(opts?.scopeKey||(typeof resolveActiveAgentDraftScope==='function'?resolveActiveAgentDraftScope({isBot:isBotMode}):'')).trim();
  const atts=Array.isArray(opts?.attachments)?opts.attachments:[];
  const prevCtxItems=Array.isArray(opts?._ctxItems)
    ?[...opts._ctxItems]
    :(typeof getComposerCtxItems==='function'?[...getComposerCtxItems('agent',agentScopeKey)]:[]);
  const rawMsg=String(rawText||'').trim();
  const refTaskIds=prevCtxItems.filter(x=>x&&x.kind==='task_ref'&&x.taskId).map(x=>String(x.taskId));
  const mergedMsg=Array.isArray(opts?._ctxItems)
    ?(()=>{const blk=typeof formatComposerCtxBlock==='function'?formatComposerCtxBlock(prevCtxItems):'';return blk?(rawMsg?`${rawMsg}\n\n${blk}`:blk):rawMsg;})()
    :(typeof appendComposerCtxToText==='function'?appendComposerCtxToText(rawMsg,'agent',agentScopeKey):rawMsg);
  if((!mergedMsg&&!atts.length))return;
  const displayUserMsg=prevCtxItems.length?mergedMsg:rawMsg;
  const msg=mergedMsg||(typeof defaultAttachmentPrompt==='function'?defaultAttachmentPrompt(atts,'analyze'):'分析所附文件与图片内容并给出结论');
  const isBotMatterChat=isBotMode&&typeof botState!=='undefined'&&botState.rightMode!=='chat'&&botState.rightMode!=='rules'&&botState.rightMode!=='overview'&&Boolean(botState.activeDetail?.thread?.id);
  if(isBotMode&&typeof botState!=='undefined'){
    if(isBotMatterChat)activeThread={...botState.activeDetail.thread,isBotThread:true};
    else if(botState.thread)activeThread=botState.thread;
  }
  if(!activeThread)activeThread=makeDraftThread(isBotMode?(botState?.dispatchLine||''):line);
  const isDraft=!isBotMode&&(!activeThread.id||Boolean(activeThread.isDraft));
  const ac=data?.agent_core||{};
  const botExec=isBotMode?(opts.botExec||resolveBotComposerExec(document.getElementById('agentForm')?.dataset.botExecKey)) : null;
  const taskExec=botExec;
  const resolvedExec=taskExec||(typeof resolveThreadExecState==='function'
    ?resolveThreadExecState(activeThread,ac,isDraft)
    :{
      agent:activeThread.execAgent||(!isDraft?activeThread.exec_agent:'')||'auto',
      params:activeThread.execParams||(!isDraft?activeThread.exec_params:null),
    });
  const chosenAgent=resolvedExec.agent||'auto';
  const chosenParams=resolvedExec.params||null;
  const isDirectOnlyModel=chosenAgent.startsWith('model:')&&(typeof resolveModelAgentCoreEnabled==='function'?!resolveModelAgentCoreEnabled(chosenAgent,chosenParams):true);
  const mode=isDirectOnlyModel?'turbo':(activeThread.execMode||'turbo');
  const env=isDirectOnlyModel?'local':(activeThread.execEnv||'local');
  const isPlan=!isDirectOnlyModel&&mode==='plan'&&chosenAgent!=='local';
  const flow=chosenAgent==='local'?'archive':(isPlan?'brief':'auto');
  const agent=chosenAgent==='local'?'auto':chosenAgent;
  const execMode=isDirectOnlyModel?'full':(mode==='sandbox'?'sandbox':((env==='computer_use'&&!isPlan)?'computer_use':'full'));
  const run=!opts.requireConfirmation&&(isDirectOnlyModel||mode!=='review');
  if(run&&flow!=='archive'&&isBotMode&&!isBotMatterChat&&!hasEnabledCliAgent()&&typeof focusBotInlineOnboardingForDraft==='function'){
    if(focusBotInlineOnboardingForDraft(rawMsg,{scopeKey:agentScopeKey}))return;
  }
  if(run&&flow!=='archive'&&typeof ensureAgentReadyForAction==='function'){
    if(!ensureAgentReadyForAction('向工位派发任务前，请先开启至少 1 个本机 Agent',()=>{$('#agentForm')?.requestSubmit();}))return;
  }
  if(data?.onboarding&&(!data.onboarding.completed||!data.onboarding.inline_ready_dismissed)&&data?.providers?.any_ai_ready){
    data.onboarding.completed=true;
    data.onboarding.inline_ready_dismissed=true;
    if(typeof botState!=='undefined'&&botState.ob)botState.ob.justConnectedLabel='';
    api('/api/onboarding',{completed:true,inline_ready_dismissed:true}).catch(()=>{});
  }
  const _inferBotDispatchLine=txt=>{
    const low=String(txt||'').toLowerCase();
    const allLines=Array.isArray(data?.lines)?data.lines:[];
    let bestId='',bestLen=0;
    for(const l of allLines){
      const lid=String(l?.id||'').trim();
      const lname=String(l?.name||'').trim();
      for(const tok of [lname,lid]){
        const t=tok.toLowerCase();
        if(t.length>=2&&low.includes(t)&&t.length>bestLen){bestId=lid;bestLen=t.length;}
      }
    }
    return bestId;
  };
  const focusedCtx=(isBotMode&&typeof buildBotFocusedContextPayload==='function')?buildBotFocusedContextPayload():null;
  const inferredFromText=isBotMode?_inferBotDispatchLine(rawMsg):'';
  const activeBotMember=(isBotMode&&typeof _getActiveBotMember==='function')?_getActiveBotMember():null;
  const activeBotLockedLine=String((activeBotMember&&!activeBotMember.is_master&&activeBotMember.line)?activeBotMember.line:'').trim();
  const hasSoftLinePref=Boolean(isBotMode&&!activeBotLockedLine&&botState?.line&&!botState?.softLinePrefDismissed);
  const softLineOverriddenByText=Boolean(hasSoftLinePref&&inferredFromText&&inferredFromText!==String(botState.line));
  const effectiveSoftLine=(hasSoftLinePref&&!softLineOverriddenByText)?String(botState.line):'';
  const softLineAllowMediaRoute=Boolean(hasSoftLinePref&&!softLineOverriddenByText&&atts.length>0);
  const botLockedLine=isBotMode?String(activeBotLockedLine||(softLineAllowMediaRoute?'':effectiveSoftLine)).trim():'';
  const isLineLocked=isBotMode?Boolean(botLockedLine):true;
  const autoInheritedMatterLine=Boolean(isBotMode&&focusedCtx?.line&&!hasSoftLinePref&&String(botState?.dispatchLine||'')===String(focusedCtx.line));
  const explicitLine=isBotMode
    ?(botLockedLine
      ||((autoInheritedMatterLine&&inferredFromText)
        ?inferredFromText
        :(String(botState?.softLinePrefDismissed?'':(botState?.dispatchLine||''))||inferredFromText||String(focusedCtx?.line||''))))
    :((activeThread.line!==undefined&&activeThread.line!==null)?String(activeThread.line):String(line||''));
  let targetLine=explicitLine||defaultFallbackLine();
  const ctxPaths=prevCtxItems.map(x=>String(x?.path||'').trim()).filter(Boolean);
  const attNames=atts.map(a=>String(a?.filename||'').trim()).filter(Boolean);
  const firstFolder=prevCtxItems.find(x=>x&&x.kind==='folder');
  const firstTaskRef=prevCtxItems.find(x=>x&&x.kind==='task_ref'&&x.taskId);
  const titleSource=rawMsg||(firstTaskRef?`结合「${firstTaskRef.title||firstTaskRef.tag}」继续推进`:(firstFolder?`分析目录：${firstFolder.label||firstFolder.path}`:msg));
  const firstLine=titleSource.split(/\r?\n/)[0].replace(/^[#*\-\s]+/,'').trim();
  const title=(firstLine.length>80?firstLine.slice(0,79)+'…':firstLine)||'新会话任务';
  const criteria=flow==='archive'?'内容与原始输入完全一致':'';
  const refTitle=String(opts?.refTitle||'').trim();
  const refSummary=String(opts?.refSummary||'').trim();
  const bodyPayload=refTitle
    ?`${msg}\n\n---\n延续参考对话：${refTitle}${refSummary?`\n前序上下文：${refSummary.slice(0,260)}`:''}`
    :(focusedCtx?.title
      ?`${msg}\n\n---\n当前聚焦上下文：${focusedCtx.title}${focusedCtx.summary?`\n摘要：${focusedCtx.summary.slice(0,260)}`:''}${focusedCtx.why_care?`\n关注原因：${focusedCtx.why_care.slice(0,160)}`:''}`
      :msg);
  const curBotId=(isBotMode&&typeof botState!=='undefined')?(String(botState.activeBotId||'master').trim()||'master'):'master';
  const prevBotThread=opts?._prevBotThread||(isBotMode&&typeof botState!=='undefined'
    ?(isBotMatterChat?botState.activeDetail.thread:(botState.memberThreads?.[curBotId]||botState.thread))
    :null);
  const prevDraftText=activeThread?.isDraft?String(activeThread.draftText||''):'';

  if(isBotMode&&typeof botState!=='undefined'){

    if(botState.viewMode!=='chat')botState.chatSheetOpen=true;
    const baseThread=prevBotThread||{id:'',isBotThread:true,_botMemberId:curBotId,isDraft:false,line:'',title:'Veeco Bot',messages:[]};
    const curLiveThread=isBotMatterChat?botState.activeDetail?.thread:(botState.memberThreads?.[curBotId]||botState.thread);
    const lastLiveMsg=Array.isArray(curLiveThread?.messages)&&curLiveThread.messages.length
      ?curLiveThread.messages[curLiveThread.messages.length-1]
      :null;
    const alreadyHasPendingUser=Boolean(opts?._skipOptimisticAppend&&lastLiveMsg&&lastLiveMsg.role==='user'&&String(lastLiveMsg.id||'').startsWith('pending-'));
    if(!opts?._skipOptimisticAppend||!alreadyHasPendingUser){
      const optimistic={id:'pending-'+Date.now(),role:'user',content:displayUserMsg||msg,attachments:atts,runtime:'',model:'',tools:[],cards:[],created:Math.floor(Date.now()/1000)};
      const sourceThread=alreadyHasPendingUser?curLiveThread:(curLiveThread?.messages?.length?curLiveThread:baseThread);
      const nextOptimisticThread={...sourceThread,isBotThread:true,_botMemberId:curBotId,messages:[...(sourceThread.messages||[]),optimistic]};
      if(isBotMatterChat){
        botState.activeDetail={...botState.activeDetail,thread:nextOptimisticThread};
      }else{
        botState.thread=nextOptimisticThread;
        botState.threadLoaded=true;
        if(botState.memberThreads)botState.memberThreads[curBotId]=nextOptimisticThread;
      }
      activeThread=nextOptimisticThread;
    }
  }
  const prevAgentAtts=[...atts];
  const editKey=taskDraftKey(agentScopeKey);
  const editVersion=agentDraftEdits.get(editKey);
  const commitAttachments=agentAttachmentReceipt(agentScopeKey,atts,prevCtxItems);
  const commitDispatch=()=>{
    commitAttachments();
    if(agentDraftEdits.get(editKey)!==editVersion)return;
    if(sendPeer!==activePeerId){
      const saved=_loadJsonStorage(_AGENT_SCOPE_DRAFTS_LS_KEY,{})[editKey];
      if(saved?.text?.trim()===rawMsg)_saveBoundedDraftMap(_AGENT_SCOPE_DRAFTS_LS_KEY,editKey,'');
      return;
    }
    if(agentScopeKey&&loadAgentScopeDraft(agentScopeKey).trim()===rawMsg)clearAgentScopeDraft(agentScopeKey);
    if(!isCurrent())return;
    const input=document.getElementById('agentInput');
    if(input&&input.value.trim()===rawMsg){
      input.value='';
      syncComposerTextareaHeight(input,{keepScrollPinned:false});
      if(isBotMode)botState.draftInput='';
      else if(isDraft){activeThread.draftText='';saveNewChatDraft(explicitLine,{text:''});}
    }
  };
  const botThinkingScope={
    hasImages:atts.length>0,
    targetBotId:curBotId,
    targetMatterId:isBotMatterChat?(botState.activeDetail?.matter?.id||''):'',
    targetThreadId:activeThread?.id||'',
  };
  if(isBotMode&&typeof setBotThinkingPhase==='function'){
    const initialPhase=(opts?._confirmedRouting&&opts._confirmedRouting.line)||isLineLocked
      ?'dispatch'
      :(atts.length>0?'route_vision':'route_text');
    setBotThinkingPhase(initialPhase,botThinkingScope);
  }
  render();
  if(isBotMode)scrollChatBottom();
  const botThreadIdForRoute=isBotMode&&typeof botState!=='undefined'
    ?(isBotMatterChat?(botState.activeDetail?.thread?.id||''):(prevBotThread?.id||botState.thread?.id||''))
    :'';
  let routePreviewAttempted=false;
  try{
    let routingDecision=opts?._confirmedRouting||null;
    if(routingDecision&&routingDecision.line){
      targetLine=String(routingDecision.line);
    }else if(isBotMode&&!isLineLocked){
      routePreviewAttempted=true;
      try{
        const attIdsForRoute=atts.map(a=>String(a?.id||'').trim()).filter(Boolean);
        const routeModelParams=typeof compactClientModelParams==='function'?compactClientModelParams(chosenParams):{};
        const preview=await api('/api/line/route-preview',{
          title,
          text:rawMsg||msg,
          line:botLockedLine||effectiveSoftLine,
          line_locked:false,
          focused_line:String(focusedCtx?.line||firstTaskRef?.line||''),
          thread_id:botThreadIdForRoute,
          ctx_paths:ctxPaths,
          has_attachments:atts.length>0,
          attachment_names:attNames,
          attachment_ids:attIdsForRoute,
          agent:chosenAgent,
          model_params:routeModelParams,
        },agentChatAbort?{signal:agentChatAbort.signal,timeoutMs:26000}:{timeoutMs:26000});
        if(!isCurrent())return;
        if(preview&&preview.line){
          if(preview.needs_confirmation&&typeof openBotRouteChoice==='function'){
            if(typeof clearBotThinkingState==='function')clearBotThinkingState();
            const stillOnCurBot=(page==='bot'||page==='today')&&(isBotMatterChat
              ?(botState.activeDetail?.thread?.id===prevBotThread?.id)
              :((String(botState.activeBotId||'master').trim()||'master')===curBotId&&botState.rightMode==='chat'&&!botState.activeDetail?.thread?.id));
            if(!stillOnCurBot){
              if(!isBotMatterChat&&prevBotThread){
                if(botState.memberThreads)botState.memberThreads[curBotId]=prevBotThread;
                if((String(botState.activeBotId||'master').trim()||'master')===curBotId)botState.thread=prevBotThread;
              }
              if(agentScopeKey&&(agentScopeKey.startsWith('thread:')||agentScopeKey.startsWith('bot:'))&&(rawMsg||prevDraftText)){
                saveAgentScopeDraft(agentScopeKey,rawMsg||prevDraftText);
              }
              if(prevAgentAtts.length&&typeof getComposerAttBucket==='function'){
                const b=getComposerAttBucket('agent',agentScopeKey);
                b.items=[...prevAgentAtts];
                b.updatedAt=Date.now();
                if(typeof persistComposerAttBuckets==='function')persistComposerAttBuckets();
              }
              if(prevCtxItems.length&&typeof getComposerCtxBucket==='function'){
                const cb=getComposerCtxBucket('agent',agentScopeKey);
                cb.items=[...prevCtxItems];
                cb.updatedAt=Date.now();
                if(typeof persistComposerCtxBuckets==='function')persistComposerCtxBuckets();
              }
              render();
              return;
            }
            openBotRouteChoice({
              botId:curBotId,
              rawText,
              opts:{...opts,attachments:prevAgentAtts,_ctxItems:prevCtxItems},
              preview,
              isBotMatterChat,
              prevBotThread,
              prevAgentAtts,
              prevCtxItems,
              prevDraftText,
              agentScopeKey,
            });
            if(!_chatUserScrolledUp)scrollChatBottom();
            return;
          }
          routingDecision=preview;
          targetLine=String(preview.line);
        }
      }catch(_rtErr){
        if(agentChatAbort?.signal?.aborted)throw _rtErr;
        routingDecision=null;
      }
    }
    if(!isCurrent())return;
    if(agentChatAbort?.signal?.aborted){
      const abortErr=new Error('已停止回复');
      abortErr.name='AbortError';
      throw abortErr;
    }
    const scopedAttIds=[];
    let announcedUpload=false;
    for(const a of atts){
      if(!isCurrent())return;
      if(!a||!a.id)continue;
      if(a.line&&targetLine&&a.line!==targetLine&&a.url&&typeof uploadOfficeBinaryFile==='function'){
        if(isBotMode&&!announcedUpload&&typeof setBotThinkingPhase==='function'){
          announcedUpload=true;
          setBotThinkingPhase('upload',{hasImages:atts.length>0});
        }
        const fetched=await fetch(peerAssetUrl(a.url));
        if(!fetched.ok)throw new Error(`附件同步至目标工作线失败 (HTTP ${fetched.status})`);
        const blob=await fetched.blob();
        if(!isCurrent())return;
        const clonedFile=new File([blob],a.filename||'attachment',{type:a.mime||blob.type||'application/octet-stream'});
        const reup=await uploadOfficeBinaryFile(clonedFile,targetLine,a.kind||'image');
        if(reup?.id)scopedAttIds.push(reup.id);
      }else{
        scopedAttIds.push(a.id);
      }
    }
    if(!isCurrent())return;
    const attIds=scopedAttIds.filter(Boolean);
    if(isBotMode&&typeof setBotThinkingPhase==='function'){
      setBotThinkingPhase('dispatch',{hasImages:atts.length>0});
    }
    const effectiveOwnerBotId=isBotMode
      ?(isBotMatterChat
        ?String(botState?.activeDetail?.matter?.effective_owner_bot_id||curBotId||'master')
        :curBotId)
      :'';
    const submitted=await api(run?'/api/candidate/run':'/api/candidate',{
      line:targetLine,title,body:bodyPayload,flow,criteria,agent,
      exec_mode:execMode,plan_mode:isPlan,model_params:typeof compactClientModelParams==='function'?compactClientModelParams(chosenParams):{},
      attachments:attIds,
      ...(refTaskIds.length?{referenced_task_ids:refTaskIds}:{}),
      ...(run?{collab_strategy:'auto'}:{}),
      ...(isBotMode?{
        owner_bot_id:effectiveOwnerBotId,
        remember_selection:false,
        inherit_project_exec:!(taskExec?.turn || taskExec?.quickRule),
        auto_line:!isLineLocked,
        focused_line:String(focusedCtx?.line||''),
        thread_id:botThreadIdForRoute,
        ...(routePreviewAttempted&&!routingDecision?{route_preview_attempted:true}:{}),
        ...(ctxPaths.length?{ctx_paths:ctxPaths}:{}),
        ...(attNames.length?{attachment_names:attNames}:{}),
        ...(routingDecision?{routing_decision:routingDecision}:{}),
      }:{}),
      target:'',request_id:crypto.randomUUID(),
    },{peerId:sendPeer,operation:flight.operation});
    submittedOk=true;
    commitDispatch();
    if(!isCurrent())return;
    const finalLine=String(submitted?.line||targetLine);
    const finalRouting=submitted?.line_routing||routingDecision;
    if(!botExec)recordLastExecSelection(explicitLine||finalLine,chosenAgent,chosenParams);
    if(!isBotMode){
      const liveAfterDispatch=String(document.getElementById('agentInput')?.value||'');
      if(!liveAfterDispatch.trim())clearNewChatDraftAfterSend(explicitLine);
      if(activeThread?.isDraft&&!liveAfterDispatch.trim())activeThread.draftText='';
      if(liveAfterDispatch.trim()&&run&&submitted?.id&&typeof saveTaskComposerDraft==='function'){
        saveTaskComposerDraft(submitted.id,liveAfterDispatch);
      }
    }
    if(isBotMode&&typeof botState!=='undefined'){
      const isSubBotChat=!isBotMatterChat&&curBotId!=='master';
      if(typeof setBotThinkingPhase==='function'){
        setBotThinkingPhase('record',{hasImages:atts.length>0});
      }
      const mergeInfo=submitted?.merged?{
        merged:true,
        mode:submitted.mode||'',
        integration_mode:submitted.integration_mode||'',
        target_stage_name:submitted.target_stage_name||'',
        merged_item_id:submitted.merged_item_id||'',
        queue_size:Number(submitted.queue_size||0),
        target_title:submitted.target_title||'',
        reason:submitted.merge_reason||'',
        relevance_score:Number(submitted.relevance_score||0),
        conflict_score:Number(submitted.conflict_score||0),
        shared_entities:Array.isArray(submitted.shared_entities)?submitted.shared_entities:[],
        conflicts:Array.isArray(submitted.conflicts)?submitted.conflicts:[],
      }:null;
      const sequenceInfo=submitted?.sequenced?{
        wait_for_id:submitted.wait_for_id||'',
        wait_for_title:submitted.wait_for_title||'',
        conflicts:Array.isArray(submitted.conflicts)?submitted.conflicts:[],
        relevance_score:Number(submitted.relevance_score||0),
        conflict_score:Number(submitted.conflict_score||0),
      }:null;
      const parallelInfo=submitted?.parallel_branch?{
        parallel_branch:true,
        peer_id:submitted.linked_peer_id||'',
        peer_title:submitted.linked_peer_title||'',
        reason:submitted.collab_reason||'',
      }:null;
    const rec=await api('/api/bot/thread/record-task',{
        thread_id:isBotMatterChat?(botState.activeDetail?.thread?.id||''):(prevBotThread?.id||botState.thread?.id||''),
        bot_id:effectiveOwnerBotId,
        user_text:displayUserMsg||msg,
        line:finalLine,
        candidate_id:submitted.id,
        task_id:run?submitted.id:'',
        confirmed:run,
        attachment_ids:attIds,
        preserve_active_thread:isBotMatterChat||isSubBotChat,
        ...(mergeInfo?{merge_info:mergeInfo}:{}),
        ...(sequenceInfo?{sequence_info:sequenceInfo}:{}),
        ...(parallelInfo?{parallel_info:parallelInfo}:{}),
        ...(finalRouting?{routing_info:finalRouting}:{}),
      });
      if(!isCurrent())return;
      if(rec?.thread){
        const recordedThread={
          ...rec.thread,
          isBotThread:true,
          _botMemberId:curBotId,
          execMode:mode,
          execEnv:env,
          _modelTouched:Boolean(activeThread?._modelTouched),
        };
        if(isBotMatterChat){
          if(botState.activeDetail&&botState.activeDetail.matter?.thread_id===rec.thread.id){
            botState.activeDetail={...botState.activeDetail,thread:recordedThread};
            if(page==='bot'||page==='today')activeThread=recordedThread;
          }
        }else{
          if(botState.memberThreads)botState.memberThreads[curBotId]=recordedThread;
          if((String(botState.activeBotId||'master').trim()||'master')===curBotId){
            botState.thread=recordedThread;
            botState.threadLoaded=true;
            if((page==='bot'||page==='today')&&botState.rightMode==='chat'&&!botState.activeDetail?.thread?.id)activeThread=recordedThread;
          }
        }
      }
      if(rec?.overview){
        botState.overview=rec.overview;
      }
      if(rec?.state){
        data=rec.state;
      }else{
        const updatedState=await fetchAppState({lite:true});
        if(!isCurrent())return;
        data=updatedState;
      }
      if(rec?.bot_group&&typeof _applyBotGroupUpdate==='function')_applyBotGroupUpdate(rec.bot_group);
      _lastRenderedStateEtag=_stateEtag;
      if(typeof clearBotThinkingState==='function')clearBotThinkingState();
      const stayedInBot=page==='bot'||page==='today';
      if(stayedInBot)page='bot';
      // Keep the user in the current Veeco Secretary conversation instead of hijacking focus to the newly created task or yanking back if the user navigated away.
      render();
      if(stayedInBot&&!_chatUserScrolledUp)scrollChatBottom();
      if(typeof loadBotWorkspace==='function'){
        loadBotWorkspace(true,{quiet:true,fresh:true});
      }
      if(submitted?.merged){
        const tLbl=submitted.target_title||'进行中任务';
        const imode=submitted.integration_mode||'';
        if(imode==='co_design')toast(`好哒，已并入「${tLbl}」一起设计啦`);
        else if(imode==='mid_exec')toast(`收到啦，已挂入「${tLbl}」收尾前一起补改`);
        else toast(submitted.mode==='queued'?`收到啦，已排进「${tLbl}」下一轮队列`:`好哒，已并入「${tLbl}」`);
      }else if(submitted?.parallel_branch){
        toast(`好哒，已为「${submitted.linked_peer_title||'主任务'}」开了并行分支一起推进`);
      }else if(submitted?.sequenced){
        toast(`收到啦，已排在「${submitted.wait_for_title||'前置任务'}」跑完后自动接上`);
      }else{
        toast(run?'好哒，已经帮你安排开跑啦～':'好哒，任务草案理好啦，点确认就能开跑');
      }
      scheduleNextRefresh();
      return;
    }
    const updatedState=await fetchAppState({lite:true});
    if(!isCurrent())return;
    data=updatedState;
    _lastRenderedStateEtag=_stateEtag;
    if(typeof clearBotThinkingState==='function')clearBotThinkingState();
    if(page==='bot'||page==='today'){
      render();
      if(typeof loadBotWorkspace==='function')loadBotWorkspace(true,{quiet:true});
    }else{
      await openSession(run?'task':'candidate',submitted.id,{traceReason:'dispatchNewSessionTask'});
    }
    if(submitted?.merged){
      const tLbl=submitted.target_title||'进行中任务';
      toast(submitted.mode==='queued'?`已静默并入「${tLbl}」下一轮队列`:`已静默并入「${tLbl}」`);
    }else if(submitted?.sequenced){
      toast(`已排在「${submitted.wait_for_title||'前置任务'}」完成后自动接续`);
    }else if(mode==='review'){
      toast('已加入待确认清单');
    }
    scheduleNextRefresh();
  }catch(err){
    if(!isCurrent())return;
    if(submittedOk){toast('任务已提交，会话刷新失败，请刷新查看，勿重复发送');return;}
    if(typeof clearBotThinkingState==='function')clearBotThinkingState();
    const stillOnDispatchView=!isBotMode||((page==='bot'||page==='today')&&(isBotMatterChat
      ?(botState.activeDetail?.thread?.id===prevBotThread?.id)
      :((String(botState.activeBotId||'master').trim()||'master')===curBotId&&botState.rightMode==='chat'&&!botState.activeDetail?.thread?.id)));
    const liveInp=document.getElementById('agentInput');
    const hasNewLiveDraft=agentDraftEdits.get(editKey)!==editVersion||Boolean(liveInp?.value&&liveInp.value.trim()!==rawMsg);
    if(!isBotMode&&activeThread?.isDraft)activeThread={...activeThread,draftText:hasNewLiveDraft?String(liveInp.value||''):(prevDraftText||rawMsg)};
    if(isBotMode&&typeof botState!=='undefined'){
      if(isBotMatterChat&&botState.activeDetail&&prevBotThread){
        botState.activeDetail={...botState.activeDetail,thread:prevBotThread};
        if(stillOnDispatchView)activeThread=prevBotThread;
      }else if(prevBotThread){
        if(botState.memberThreads)botState.memberThreads[curBotId]=prevBotThread;
        if((String(botState.activeBotId||'master').trim()||'master')===curBotId){
          botState.thread=prevBotThread;
          if((page==='bot'||page==='today')&&botState.rightMode==='chat'&&!botState.activeDetail?.thread?.id)activeThread=prevBotThread;
        }
      }
      if(stillOnDispatchView&&!hasNewLiveDraft)botState.draftInput=rawMsg;
    }
    if(!hasNewLiveDraft){
      if(stillOnDispatchView&&liveInp&&rawMsg){liveInp.value=rawMsg;syncComposerTextareaHeight(liveInp,{keepScrollPinned:false});}
      if(agentScopeKey&&(agentScopeKey.startsWith('thread:')||agentScopeKey.startsWith('bot:'))&&rawMsg)saveAgentScopeDraft(agentScopeKey,rawMsg);
    }
    render();
    const restoreEl=document.getElementById('agentInput');
    if(stillOnDispatchView&&!hasNewLiveDraft&&restoreEl&&!restoreEl.value&&rawMsg){restoreEl.value=rawMsg;syncComposerTextareaHeight(restoreEl,{keepScrollPinned:false});}
    if(err?.name!=='AbortError')toast(err?.message||'下发失败');
  }
}
function _buildAttentionDigest(state){
  if(!state||typeof state!=='object')return '';
  const parts=[];
  for(const c of state.candidates||[]){
    if(c&&!c.archived_at)parts.push(`c:${c.id}:${c.created||0}`);
  }
  for(const g of state.pending_workflow_gates||[]){
    if(g)parts.push(`g:${g.run_id}:${g.revision||0}`);
  }
  for(const t of state.tasks||[]){
    if(!t||t.archived_at)continue;
    const isWaitApproval=t.status==='waiting'&&(t.reason==='plan_confirm'||t.reason==='agent_question');
    if(t.status==='blocked'||isWaitApproval){
      parts.push(`t:${t.id}:${t.status}:${t.reason||''}:${t.updated||0}`);
    }
  }
  return parts.sort().join('|');
}
let _taskIslandFlash=null;
let _taskIslandFlashTimer=0;
let _taskIslandFlashSeq=0;
const _taskIslandLiveCache=new Map();
function clearTaskIslandFlash(rerender=true){
  if(_taskIslandFlashTimer){clearTimeout(_taskIslandFlashTimer);_taskIslandFlashTimer=0;}
  if(!_taskIslandFlash)return;
  _taskIslandFlash=null;
  if(typeof bumpTaskIslandSnapshotCache==='function')bumpTaskIslandSnapshotCache();
  if(rerender&&typeof renderAppTitlebar==='function')renderAppTitlebar();
}
function triggerTaskIslandFlash(opts={}){
  const taskId=String(opts.taskId||'').trim();
  const kind=String(opts.kind||'task').trim()||'task';
  const tone=opts.tone==='warn'?'warn':'ok';
  const isWarn=tone==='warn';
  const fullTitle=isWarn?(String(opts.title||appUiText('任务')).replace(/\s+/g,' ').trim()||appUiText('任务')):'';
  const ownerBotId=String(opts.ownerBotId||'').trim();
  const shortTitle=isWarn?(typeof _islandClipText==='function'?_islandClipText(fullTitle,15):fullTitle.slice(0,15)):'';
  const text=isWarn
    ?`${String(opts.prefix||appUiText('等你回答')).trim()} · ${shortTitle}`
    :appUiText('新交付');
  if(_taskIslandFlashTimer){clearTimeout(_taskIslandFlashTimer);_taskIslandFlashTimer=0;}
  const seq=++_taskIslandFlashSeq;
  _taskIslandFlash={
    taskId,
    ownerBotId,
    kind,
    tone,
    text,
    fullTitle,
    showDetails:isWarn,
    seq,
    at:Date.now(),
  };
  if(typeof bumpTaskIslandSnapshotCache==='function')bumpTaskIslandSnapshotCache();
  const durationMs=Math.max(1600,Number(opts.durationMs||(isWarn?3800:1800)));
  _taskIslandFlashTimer=setTimeout(()=>{
    _taskIslandFlashTimer=0;
    clearTaskIslandFlash(true);
  },durationMs);
  if(!opts.deferRender&&typeof renderAppTitlebar==='function')renderAppTitlebar();
}
function trackInAppIslandTransitions(prevState,nextState,opts={}){
  if(!prevState||!nextState||typeof document==='undefined')return;
  const prevTasks=new Map((prevState.tasks||[]).map(t=>[t.id,t]));
  const activeTid=canAutoAckInForeground()?activeViewedTaskId():'';
  let doneCandidate=null;
  let attnCandidate=null;
  for(const t of nextState.tasks||[]){
    if(!t||t.archived_at)continue;
    if(activeTid&&String(t.id)===String(activeTid))continue;
    const was=prevTasks.get(t.id);
    const title=String(t.current_title||t.title||appUiText('未命名任务'));
    const isFreshDone=t.status==='done'&&!t.acked_at&&(
      !was
      ||was.status!=='done'
      ||Number(t.delivered_at||0)>Number(was.delivered_at||0)
    );
    if(isFreshDone){
      if(!doneCandidate||Number(t.delivered_at||t.updated||0)>Number(doneCandidate.delivered_at||doneCandidate.updated||0)){
        doneCandidate=t;
      }
      continue;
    }
    const rsn=String(t.reason||'').trim();
    const isWaitApproval=t.status==='waiting'&&(rsn==='agent_question'||rsn==='plan_confirm');
    const isAttn=t.status==='blocked'||isWaitApproval;
    const wasAttn=Boolean(was&&(was.status==='blocked'||(was.status==='waiting'&&(was.reason==='agent_question'||was.reason==='plan_confirm'))));
    if(isAttn&&(!was||!wasAttn||was.status!==t.status||String(was.reason||'')!==rsn)){
      if(!attnCandidate)attnCandidate=t;
    }
  }
  if(doneCandidate){
    const doneOwner=String(doneCandidate.effective_owner_bot_id||doneCandidate.owner_bot_id||'master').trim()||'master';
    triggerTaskIslandFlash({
      taskId:doneCandidate.id,
      ownerBotId:doneOwner,
      kind:'task',
      tone:'ok',
      title:doneCandidate.current_title||doneCandidate.title||appUiText('任务'),
      deferRender:Boolean(opts.deferRender),
    });
  }else if(attnCandidate){
    const attnOwner=String(attnCandidate.effective_owner_bot_id||attnCandidate.owner_bot_id||'master').trim()||'master';
    const rsn=String(attnCandidate.reason||'').trim();
    const prefix=attnCandidate.status==='blocked'?'需接管':(rsn==='plan_confirm'?'待批准':appUiText('等你回答'));
    triggerTaskIslandFlash({
      taskId:attnCandidate.id,
      ownerBotId:attnOwner,
      kind:'task',
      tone:'warn',
      title:attnCandidate.current_title||attnCandidate.title||appUiText('任务'),
      prefix,
      deferRender:Boolean(opts.deferRender),
    });
  }
}
function notifyNativeTaskTransitions(prevState,nextState,sourcePeer=activePeerId){
  if(typeof window==='undefined'||!window.apliotNative?.isNative)return;
  if(prevState&&nextState&&_buildAttentionDigest(prevState)!==_buildAttentionDigest(nextState))notifyNativeNotchRefresh();
  if(!document.hidden||!prevState)return;
  const oldMap=new Map((prevState.tasks||[]).map(t=>[t.id,`${t.status}:${t.reason||''}`]));
  for(const t of nextState?.tasks||[]){
    const curKey=`${t.status}:${t.reason||''}`;
    const was=oldMap.get(t.id);
    if(!was||was===curKey)continue;
    const title=t.status==='done'?'任务已完成':
      (t.status==='blocked'||(t.status==='waiting'&&['plan_confirm','agent_question'].includes(t.reason)))?'任务需要你拍板':'';
    if(!title)continue;
    const revision=String(t.revision??t.updated??'');
    const k=JSON.stringify([sourcePeer,'task',t.id,revision,curKey]);
    if(nativeNotificationKeys.has(k))continue;
    nativeNotificationKeys.add(k);
    while(nativeNotificationKeys.size>512)nativeNotificationKeys.delete(nativeNotificationKeys.values().next().value);
    window.apliotNative.notify(title,t.current_title||t.title,t.id,{peerId:sourcePeer,kind:'task',revision}).catch(()=>nativeNotificationKeys.delete(k));
  }
}
if(typeof window!=='undefined'){
  window.onVeecoNotchConfig=function onVeecoNotchConfig(cfg){
    if(!cfg||typeof cfg!=='object'||!data)return;
    const prev=data.notch_pet||{};
    const nextEnabled=typeof cfg.enabled==='boolean'?cfg.enabled:(prev.enabled!==false);
    const nextAuto=typeof cfg.auto_expand==='boolean'?cfg.auto_expand:(prev.auto_expand!==false);
    if(prev.enabled===nextEnabled&&prev.auto_expand===nextAuto)return;
    data.notch_pet={...prev,enabled:nextEnabled,auto_expand:nextAuto};
    render();
  };
}
let _srcPreviewSeq=0;
let _modalArtifactState=null;
function bindArtifactPreviewSource(res,sourcePeer){
  const meta={...(res.meta||{})};
  for(const k of ['url','raw_url','download_url','preview_url'])if(meta[k])meta[k]=peerAssetUrl(meta[k],sourcePeer);
  if(sourcePeer)delete meta.abs_path;
  const out={...res,meta,sourcePeer,url:res.url?peerAssetUrl(res.url,sourcePeer):res.url};
  if(res.preview_url)out.preview_url=peerAssetUrl(res.preview_url,sourcePeer);
  return out;
}
function buildArtifactPreviewBodyHtml(res,opts={}){
  const m=res.meta||{};
  if(res.kind==='table'){
    const hdrs=Array.isArray(res.headers)?res.headers:[];
    const rowsData=Array.isArray(res.rows)?res.rows:[];
    return `<div class="art-table-meta hint">共 ${Number(res.total_rows||rowsData.length)} 行${res.truncated?'（仅预览前 200 行）':''}</div>`
      +`<div class="art-table-wrap"><table class="art-csv-table">`
      +(hdrs.length?`<thead><tr>${hdrs.map(h=>`<th>${esc(h)}</th>`).join('')}</tr></thead>`:'')
      +`<tbody>${rowsData.map(r=>`<tr>${r.map(c=>`<td>${esc(c)}</td>`).join('')}</tr>`).join('')}</tbody>`
      +`</table></div>`;
  }
  if(res.kind==='markdown'){
    const mdTxt=String(res.content||'');
    return `<div class="art-md-wrap reading">${typeof renderOfficeRichText==='function'?renderOfficeRichText('brief',mdTxt):'<pre>'+esc(mdTxt)+'</pre>'}</div>`
      +(res.truncated?'<p class="hint">文件较大，仅展示前 128 KB 内容。</p>':'');
  }
  if(res.kind==='code'||res.kind==='text'){
    const lang=String(res.ext||'').toLowerCase();
    const langLabel=typeof codeLangDisplayName==='function'?codeLangDisplayName(lang||res.kind):(res.ext||res.kind);
    const startLine=Math.max(1,Number(res.start_line||1));
    const focusStart=Math.max(0,Number(opts?.lineStart||res.focus_start||0));
    const focusEnd=focusStart?Math.max(focusStart,Number(opts?.lineEnd||res.focus_end||focusStart)):0;
    const focusBadge=focusStart?`<span class="art-code-focus-pill">L${focusStart}${focusEnd>focusStart?'-'+focusEnd:''}</span>`:'';
    const langIco=typeof codeLangIconHtml==='function'?codeLangIconHtml(lang):'';
    const rawContent=String(res.content||'');
    const codeHtml=typeof highlightCodeLines==='function'
      ?highlightCodeLines(rawContent,lang,startLine,focusStart,focusEnd)
      :esc(rawContent);
    if(opts?.inlinePane){
      const wrapCls=opts?.wrap!==false?' is-wrap':'';
      const lineCount=rawContent?rawContent.replace(/\r\n/g,'\n').replace(/\r/g,'\n').split('\n').length:0;
      const statusLeft=res.windowed
        ?`第 ${Number(res.start_line||1)}–${Number(res.end_line||1)} 行${res.total_lines?' / 共 '+Number(res.total_lines)+' 行':''}`
        :(res.truncated?'大文件仅展示前 128 KB':(lineCount?`${lineCount} 行`:''));
      const statusRight=[langLabel,m.size?formatBytes(m.size):''].filter(Boolean).join(' · ');
      const statusHtml=(statusLeft||statusRight)
        ?`<div class="ctx-code-statusbar"><span class="ctx-code-status-l truncate">${esc(statusLeft)}</span><span class="ctx-code-status-r">${esc(statusRight)}</span></div>`
        :'';
      return `<div class="ctx-code-viewer"><pre class="ctx-code-pre${wrapCls}"><code>${codeHtml}</code></pre>${statusHtml}</div>`;
    }
    const truncHint=res.windowed
      ?`<p class="hint">大文件已定位至第 ${Number(res.start_line||1)}–${Number(res.end_line||1)} 行${res.total_lines?'（共 '+Number(res.total_lines)+' 行）':''}。</p>`
      :(res.truncated?'<p class="hint">文件较大，仅展示前 128 KB 内容。</p>':'');
    return `<div class="md-code-card art-code-box"><div class="md-code-head"><span class="md-code-head-left">${langIco}<span class="md-code-lang">${esc(langLabel)}</span>${focusBadge}</span><button type="button" class="icon-btn-xs" data-copy-code="1" title="复制代码" aria-label="复制代码">${ICONS.copy}</button></div><pre class="md-code-pre art-code-pre"><code>${codeHtml}</code></pre></div>`
      +truncHint;
  }
  if(res.kind==='audio'){
    const audioUrl=peerAssetUrl(res.url||m.raw_url,res.sourcePeer);
    if(!audioUrl)return '<p class="hint">音频未注册或已缺失，请重新核对原任务产物。</p>';
    return `<div class="art-audio-card"><strong>${esc(m.name||'音频预览')}</strong>
      <audio class="art-audio-player" controls preload="metadata" src="${esc(audioUrl)}" aria-label="${esc(m.name||'音频预览')}"></audio>
      <p class="hint">如浏览器不支持此音频编码，请下载后使用本机播放器。</p></div>`;
  }
  if(res.kind==='video'){
    const videoUrl=peerAssetUrl(res.url||m.raw_url,res.sourcePeer);
    if(!videoUrl)return '<p class="hint">视频未注册或已缺失，请重新核对原任务产物。</p>';
    return `<div class="art-audio-card"><strong>${esc(m.name||'视频预览')}</strong>
      <video class="art-video-player" controls preload="metadata" src="${esc(videoUrl)}" aria-label="${esc(m.name||'视频预览')}"></video>
      <p class="hint">如浏览器不支持此视频编码，请下载后使用本机播放器。</p></div>`;
  }
  if(res.kind==='html'){
    const previewUrl=peerAssetUrl(res.preview_url||m.preview_url,res.sourcePeer);
    if(!previewUrl)return '<p class="hint">HTML 安全预览地址不可用，请切换源码视图或下载副本。</p>';
    return `<div class="art-html-shell">
      <div class="art-html-banner hint">安全静态预览（已隔离脚本、外部网络与本地存储）；如需完整脚本交互请下载后在独立环境打开。</div>
      <iframe class="art-html-frame" sandbox="" src="${esc(previewUrl)}" title="${esc(m.name||'HTML 安全预览')}"></iframe>
    </div>`;
  }
  if(res.kind==='image'){
    const imgUrl=typeof peerAssetUrl==='function'?peerAssetUrl(res.url,res.sourcePeer):res.url;
    if(opts?.inModal)return renderZoomableImageStageHtml(imgUrl,m.name||'图片预览');
    return `<div class="art-img-wrap"><button type="button" class="md-img-trigger art-img-trigger" data-cmd="imgpreview" data-key="${esc(imgUrl)}" data-caption="${esc(m.name||'图片预览')}" title="点击放大缩放预览"><img class="art-preview-img" src="${esc(imgUrl)}" alt="${esc(m.name||'')}"></button></div>`;
  }
  return `<div class="art-bin-card"><strong>${esc(m.name||'二进制文件')}</strong><p class="hint">${esc(m.mime||'application/octet-stream')} · ${esc(formatBytes(m.size))}</p></div>`;
}
let _ctxWsSearchTimer=0;
function scrollPreviewFocusLine(rootEl){
  if(!rootEl)return;
  requestAnimationFrame(()=>{
    const hl=rootEl.querySelector?.('.code-line.is-hl');
    if(hl&&typeof hl.scrollIntoView==='function'){
      hl.scrollIntoView({block:'center',behavior:'auto'});
    }
  });
}
function renderInlineFilePreviewPane(res,keyId,opts={}){
  const curPane=document.getElementById('ctxPaneFile');
  if(!curPane||!res)return;
  const m=res.meta||{};
  const isWs=Boolean(m.is_workspace_file);
  const sourcePeer=res.sourcePeer??activePeerId;
  const isNative=Boolean(!sourcePeer&&typeof window!=='undefined'&&window.apliotNative?.isNative&&m.abs_path);
  const isMd=res.kind==='markdown';
  const isHtml=res.kind==='html';
  const hasModeSwitch=isMd||isHtml;
  const focusStart=Math.max(0,Number(opts?.lineStart||res.focus_start||0));
  const focusEnd=focusStart?Math.max(focusStart,Number(opts?.lineEnd||res.focus_end||focusStart)):0;
  const mode=(hasModeSwitch&&ctxFileViewMode==='raw')?'raw':'preview';
  const isCodeView=res.kind==='code'||res.kind==='text'||(hasModeSwitch&&mode==='raw');
  const wrapOn=typeof ctxFileWrap==='boolean'?ctxFileWrap:true;
  const viewerHtml=(hasModeSwitch&&mode==='raw')
    ?buildArtifactPreviewBodyHtml({...res,kind:'code',ext:isHtml?'html':'md'},{inlinePane:true,wrap:wrapOn,lineStart:focusStart,lineEnd:focusEnd})
    :buildArtifactPreviewBodyHtml(res,{inlinePane:true,wrap:wrapOn,lineStart:focusStart,lineEnd:focusEnd});
  const mdSwitch=hasModeSwitch
    ?`<div class="ctx-file-mode-seg" role="tablist" aria-label="${isHtml?'HTML':'Markdown'} 视图模式">
        <button type="button" class="ctx-file-mode-btn ${mode==='preview'?'is-active':''}" data-ctx-file-mode="preview" role="tab" aria-selected="${mode==='preview'?'true':'false'}">Preview</button>
        <button type="button" class="ctx-file-mode-btn ${mode==='raw'?'is-active':''}" data-ctx-file-mode="raw" role="tab" aria-selected="${mode==='raw'?'true':'false'}">Raw</button>
      </div>`
    :'';
  const relPath=String(m.rel_path||m.name||'').replace(/^\/+/,'');
  if(!isWs){
    curPane.dataset.artifactTask=String(m.task||'');
    curPane.dataset.artifactPeer=String(sourcePeer||'');
    curPane.dataset.artifactRelPath=relPath;
    curPane.dataset.artifactRound=String(m.round||'');
    curPane.dataset.artifactId=String(m.id||keyId||'');
  }else{
    delete curPane.dataset.artifactTask;
    delete curPane.dataset.artifactPeer;
    delete curPane.dataset.artifactRelPath;
    delete curPane.dataset.artifactRound;
    delete curPane.dataset.artifactId;
  }
  const parts=relPath.split('/').filter(Boolean);
  const fileName=parts.length?parts[parts.length-1]:(m.name||relPath);
  const dirs=parts.slice(0,-1);
  const ctxLine=ctxFilePreview?.line||(typeof resolveActiveProjectLine==='function'?resolveActiveProjectLine():'');
  const rootObj=ctxLine?(data?.lines||[]).find(l=>l.id===ctxLine):null;
  const rootLabel=isWs?(rootObj?.context?.root_name||rootObj?.name||''):'';
  const crumbDirs=(rootLabel&&(!dirs.length||dirs[0]!==rootLabel))?[rootLabel,...dirs]:dirs;
  const fileIco=typeof fileTypeIconHtml==='function'?fileTypeIconHtml(fileName||relPath,res.kind||''):'';
  const focusBadge=focusStart?`<span class="art-code-focus-pill">L${focusStart}${focusEnd>focusStart?'-'+focusEnd:''}</span>`:'';
  const crumbHtml=(m.task_title?`<button type="button" class="art-task-jump ctx-crumb-task truncate" data-cmd="jumpcollabtask" data-key="${esc(m.task)}">${esc(m.task_title)}</button><span class="ctx-crumb-sep" aria-hidden="true">›</span>`:'')
    +crumbDirs.map(seg=>`<span class="ctx-crumb-dir truncate">${esc(seg)}</span><span class="ctx-crumb-sep" aria-hidden="true">›</span>`).join('')
    +`<span class="ctx-crumb-file">${fileIco}<span class="ctx-crumb-name truncate">${esc(fileName)}</span></span>${focusBadge}`;
  const fullTip=relPath+(m.size?' · '+formatBytes(m.size):'');
  const canCopy=isCodeView||isMd||isHtml;
  curPane.innerHTML=`<div class="ctx-file-head">
      <div class="ctx-file-meta" data-rel-path="${esc(relPath)}" title="${esc(fullTip)}">${crumbHtml}</div>
      <div class="ctx-file-acts">
        ${mdSwitch}
        ${canCopy?`<button type="button" class="icon-btn" data-copy-code="1" data-tip="复制代码" data-tip-pos="bottom" aria-label="复制代码">${ICONS.copy}</button>`:''}
        ${isWs?`<button type="button" class="icon-btn" data-cmd="ctxfilerefresh" data-tip="重新读取文件" data-tip-pos="bottom" aria-label="重新读取文件">${ICONS.refresh}</button>`:''}
        ${isCodeView?`<button type="button" class="icon-btn ${wrapOn?'is-active':''}" data-cmd="ctxfilewrap" data-tip="${wrapOn?'关闭自动换行':'开启自动换行'}" data-tip-pos="bottom" aria-label="切换自动换行" aria-pressed="${wrapOn?'true':'false'}">${ICONS.wrapLines}</button>`:''}
        ${!isWs?`<button type="button" class="icon-btn" data-cmd="previewartifact" data-peer-id="${esc(sourcePeer)}" data-key="${esc(m.id||keyId)}" data-tip="大窗预览" data-tip-pos="bottom" aria-label="大窗预览">${ICONS.expand}</button>`:''}
        ${m.download_url?`<a class="icon-btn" href="${esc(peerAssetUrl(m.download_url,sourcePeer))}" download="${esc(m.name||'file')}" data-tip="${appUiText('下载')}" data-tip-pos="bottom" aria-label="${appUiText('下载')}">${ICONS.download}</a>`:''}
        ${isNative&&res.kind==='binary'?`<button type="button" class="icon-btn" data-cmd="nativequicklook" data-key="${esc(m.abs_path)}" data-tip="系统快速查看" data-tip-pos="bottom" aria-label="系统快速查看">${ICONS.eye}</button>`:''}
        ${isNative?`<button type="button" class="icon-btn" data-cmd="nativereveal" data-key="${esc(m.abs_path)}" data-tip="在 Finder 中显示" data-tip-pos="bottom" aria-label="在 Finder 中显示">${ICONS.external}</button>`:''}
        ${!isWs&&!sourcePeer?`<button type="button" class="icon-btn" data-cmd="deleteartifact" data-key="${esc(m.id||keyId)}" data-tip="${appUiText('删除')}" data-tip-pos="bottom" aria-label="${appUiText('删除')}">${ICONS.trash}</button>`:''}
      </div>
    </div>
    <div class="ctx-file-body${isCodeView?' is-code-viewer':''}">${viewerHtml}</div>`;
  scrollPreviewFocusLine(curPane);
}
async function ensureWorkspaceTreeDir(lineId,relDir='',force=false){
  const lid=String(lineId||'').trim();
  if(!lid)return null;
  let lineMap=ctxTreeCache.get(lid);
  if(!lineMap){lineMap=new Map();ctxTreeCache.set(lid,lineMap);}
  const normDir=String(relDir||'').replace(/^\/+|\/+$/g,'');
  const prev=lineMap.get(normDir);
  if(!force&&prev&&(prev.loading||Array.isArray(prev.entries)))return prev;
  lineMap.set(normDir,{loading:true,entries:prev?.entries||[],truncated:false,error:''});
  try{
    const res=await api(`/api/line/tree?line=${encodeURIComponent(lid)}&path=${encodeURIComponent(normDir)}`);
    const entry={loading:false,entries:Array.isArray(res?.entries)?res.entries:[],truncated:Boolean(res?.truncated),error:''};
    lineMap.set(normDir,entry);
    if(typeof refreshContextSideDynamic==='function')refreshContextSideDynamic();
    return entry;
  }catch(err){
    const entry={loading:false,entries:[],truncated:false,error:err?.message||'目录读取失败'};
    lineMap.set(normDir,entry);
    if(typeof refreshContextSideDynamic==='function')refreshContextSideDynamic();
    return entry;
  }
}
async function toggleWorkspaceTreeDir(lineId,relDir=''){
  const lid=String(lineId||'').trim();
  const normDir=String(relDir||'').replace(/^\/+|\/+$/g,'');
  if(!lid||!normDir)return;
  let expSet=ctxTreeExpanded.get(lid);
  if(!expSet){expSet=new Set();ctxTreeExpanded.set(lid,expSet);}
  if(expSet.has(normDir)){
    expSet.delete(normDir);
    if(typeof refreshContextSideDynamic==='function')refreshContextSideDynamic();
    return;
  }
  expSet.add(normDir);
  if(typeof refreshContextSideDynamic==='function')refreshContextSideDynamic();
  await ensureWorkspaceTreeDir(lid,normDir,false);
}
function ensureWorkspaceFileSearch(lineId,q){
  const lid=String(lineId||'').trim();
  const qNorm=String(q||'').trim().toLowerCase();
  if(!lid||!qNorm)return;
  const sKey=`${lid}::${qNorm}`;
  if(ctxWsSearchCache.has(sKey))return;
  if(_ctxWsSearchTimer)clearTimeout(_ctxWsSearchTimer);
  _ctxWsSearchTimer=setTimeout(async()=>{
    try{
      const res=await api(`/api/line/files?line=${encodeURIComponent(lid)}&q=${encodeURIComponent(qNorm)}&limit=36`);
      ctxWsSearchCache.set(sKey,Array.isArray(res?.items)?res.items:[]);
      if(typeof refreshContextSideDynamic==='function')refreshContextSideDynamic();
    }catch{}
  },140);
}
async function openWorkspaceFilePreviewModal(lineId,relPath,opts={}){
  const sourcePeer=activePeerId,req=++artifactPreviewSequence;
  const lid=String(lineId||'').trim();
  const cleanRel=String(relPath||'').replace(/^\/+/,'');
  if(!lid||!cleanRel)return;
  const ls=Math.max(0,Number(opts?.lineStart||0));
  const le=ls?Math.max(ls,Number(opts?.lineEnd||ls)):0;
  const q=new URLSearchParams({line:lid,path:cleanRel});
  if(ls)q.set('line_start',String(ls));
  if(le)q.set('line_end',String(le));
  const res=bindArtifactPreviewSource(await api(`/api/line/file-preview?${q.toString()}`,undefined,{peerId:sourcePeer}),sourcePeer);
  if(activePeerId!==sourcePeer||req!==artifactPreviewSequence)return;
  const m=res.meta||{};
  const isNative=Boolean(!sourcePeer&&typeof window!=='undefined'&&window.apliotNative?.isNative&&m.abs_path);
  const viewerHtml=(res.kind==='markdown'&&ls>0)
    ?buildArtifactPreviewBodyHtml({...res,kind:'code',ext:'md'},{inModal:true,lineStart:ls,lineEnd:le})
    :buildArtifactPreviewBodyHtml(res,{inModal:true,lineStart:ls,lineEnd:le});
  const acts=`<div class="art-preview-acts"><div class="art-preview-acts-right">
    ${m.download_url?`<a class="btn-sm primary art-dl-link" href="${esc(peerAssetUrl(m.download_url,sourcePeer))}" download="${esc(m.name||'file')}">${ICONS.download}<span>下载文件</span></a>`:''}
    ${isNative&&res.kind==='binary'?`<button type="button" class="btn-sm" data-cmd="nativequicklook" data-key="${esc(m.abs_path)}">系统快速查看</button>`:''}
    ${isNative?`<button type="button" class="btn-sm" data-cmd="nativereveal" data-key="${esc(m.abs_path)}">在 Finder ${appUiText('显示')}</button>`:''}
  </div></div>`;
  const locText=ls?(le>ls?`:${ls}-${le}`:`:${ls}`):'';
  show((m.name||cleanRel)+locText,`<div class="art-preview-shell"><div class="art-modal-sub"><span>${esc(m.rel_path||cleanRel)}</span>${m.size?' · <span>'+esc(formatBytes(m.size))+'</span>':''}</div>${viewerHtml}${acts}</div>`);
  modal.classList.add('art-modal');
  scrollPreviewFocusLine(modal);
}
async function openWorkspaceFilePreviewInline(lineId,relPath,opts={}){
  const sourcePeer=activePeerId,req=++artifactPreviewSequence;
  const lid=String(lineId||'').trim();
  const cleanRel=String(relPath||'').replace(/^\/+/,'');
  if(!lid||!cleanRel)return;
  if(typeof isMobileViewport==='function'&&isMobileViewport()){
    return openWorkspaceFilePreviewModal(lid,cleanRel,opts);
  }
  const ls=Math.max(0,Number(opts?.lineStart||0));
  const le=ls?Math.max(ls,Number(opts?.lineEnd||ls)):0;
  const wsId=`ws:${lid}:${cleanRel}`;
  const baseName=cleanRel.split('/').pop()||cleanRel;
  ctxFileViewMode=(ls>0&&/\.(?:md|markdown)$/i.test(baseName))?'raw':'preview';
  ctxFilePreview={id:wsId,name:baseName,line:lid,relPath:cleanRel,isWorkspaceFile:true,lineStart:ls,lineEnd:le,loading:true,sourcePeer,req};
  if(typeof setCtxPanelOpen==='function'&&!isCtxPanelOpen())setCtxPanelOpen(true);
  if(page==='office'&&typeof officeState!=='undefined'){
    officeState.drawerCollapsed=true;officeState.floatDrawerOpen=false;
  }
  if(typeof renderContextSidePanel==='function')renderContextSidePanel();
  if(typeof setCtxPanelMode==='function')setCtxPanelMode('file');
  const pane=document.getElementById('ctxPaneFile');
  if(pane)pane.innerHTML='<div class="ctx-file-loading hint"><span class="lw-health-spin" aria-hidden="true"><i></i><i></i><i></i><i></i></span><span>正在读取工作区文件…</span></div>';
  try{
    const q=new URLSearchParams({line:lid,path:cleanRel});
    if(ls)q.set('line_start',String(ls));
    if(le)q.set('line_end',String(le));
    const res=bindArtifactPreviewSource(await api(`/api/line/file-preview?${q.toString()}`,undefined,{peerId:sourcePeer}),sourcePeer);
    if(activePeerId!==sourcePeer||!ctxFilePreview||ctxFilePreview.id!==wsId||ctxFilePreview.req!==req)return;
    const m=res.meta||{};
    ctxFilePreview={id:wsId,name:m.name||baseName,line:lid,relPath:cleanRel,isWorkspaceFile:true,lineStart:ls,lineEnd:le,meta:m,res,loading:false,sourcePeer,req};
    if(typeof refreshContextSideHead==='function')refreshContextSideHead();
    renderInlineFilePreviewPane(res,wsId,{lineStart:ls,lineEnd:le});
  }catch(err){
    if(activePeerId===sourcePeer&&ctxFilePreview?.id===wsId&&ctxFilePreview.req===req){
      ctxFilePreview={id:wsId,name:baseName,line:lid,relPath:cleanRel,isWorkspaceFile:true,loading:false,error:err?.message||'无法读取文件'};
      if(typeof refreshContextSideHead==='function')refreshContextSideHead();
      const curPane=document.getElementById('ctxPaneFile');
      if(curPane)curPane.innerHTML=`<div class="ctx-file-loading error">${esc(ctxFilePreview.error)}</div>`;
    }
  }
}
async function openSourceFilePreview(rawPath,lineStart=0,lineEnd=0,preferredLine='',opts={}){
  const reqSeq=++_srcPreviewSeq;
  const triggerEl=opts?.triggerEl||null;
  let sourcePeer=String(activePeerId||'');
  let taskId='';
  let baseRel='';
  let roundNo=0;
  let sourceArtifact='';
  let fromArtifactPreview=false;
  const inModal=Boolean(triggerEl?.closest?.('dialog.art-modal'));
  const modalEl=inModal?triggerEl.closest('dialog.art-modal'):null;
  const paneEl=(!inModal)?triggerEl?.closest?.('#ctxPaneFile'):null;
  if(modalEl&&modalEl.dataset?.artifactTask){
    fromArtifactPreview=true;
    taskId=String(modalEl.dataset.artifactTask||'').trim();
    sourcePeer=String(modalEl.dataset.artifactPeer??activePeerId??'');
    baseRel=String(modalEl.dataset.artifactRelPath||'').trim();
    roundNo=Math.max(0,Number(modalEl.dataset.artifactRound||0));
    sourceArtifact=String(modalEl.dataset.artifactId||'').trim();
  }else if(paneEl&&typeof ctxFilePreview!=='undefined'&&ctxFilePreview&&!ctxFilePreview.isWorkspaceFile){
    fromArtifactPreview=true;
    taskId=String(paneEl.dataset?.artifactTask||ctxFilePreview.meta?.task||'').trim();
    sourcePeer=String(paneEl.dataset?.artifactPeer??ctxFilePreview.sourcePeer??activePeerId??'');
    baseRel=String(paneEl.dataset?.artifactRelPath||ctxFilePreview.meta?.rel_path||'').trim();
    roundNo=Math.max(0,Number(paneEl.dataset?.artifactRound||ctxFilePreview.meta?.round||0));
    sourceArtifact=String(paneEl.dataset?.artifactId||ctxFilePreview.id||'').trim();
  }else{
    const hostArt=triggerEl?.closest?.('[data-artifact-task]');
    const hostTask=triggerEl?.closest?.('[data-task-id]');
    const hostRound=triggerEl?.closest?.('[data-turn-round]');
    if(hostArt?.dataset?.artifactTask){
      taskId=String(hostArt.dataset.artifactTask||'').trim();
      if(hostArt.dataset.artifactPeer!==undefined)sourcePeer=String(hostArt.dataset.artifactPeer||'');
    }else if(hostTask?.dataset?.taskId){
      taskId=String(hostTask.dataset.taskId||'').trim();
    }else if(sessionTaskDetail?.id){
      taskId=String(sessionTaskDetail.id||'').trim();
    }else if(typeof officeState!=='undefined'&&officeState?.taskDetail?.id){
      taskId=String(officeState.taskDetail.id||'').trim();
    }else if(typeof botState!=='undefined'&&botState?.activeDetail?.task_live?.task_id){
      taskId=String(botState.activeDetail.task_live.task_id||'').trim();
    }
    if(hostRound?.dataset?.turnRound)roundNo=Math.max(0,Number(hostRound.dataset.turnRound||0));
  }
  const isStale=()=>reqSeq!==_srcPreviewSeq||String(activePeerId||'')!==sourcePeer;

  let clean=String(rawPath||'').trim();
  if(!clean)return;
  if(/^file:\/\//i.test(clean)){
    clean=clean.replace(/^file:\/\/(?:localhost)?/i,'');
    try{clean=decodeURIComponent(clean);}catch{}
    if(/^\/[a-z]:\//i.test(clean))clean=clean.slice(1);
  }
  const hadTrailingSlash=clean.length>1&&/[\\/]$/.test(clean);
  const norm=clean.replace(/\\/g,'/').replace(/(?!^)\/+$/,'');
  const ls=Math.max(0,Number(lineStart||0));
  const le=ls?Math.max(ls,Number(lineEnd||ls)):0;
  const activeLine=String(preferredLine||resolveActiveProjectLine()||'').trim();
  const linesList=(data&&Array.isArray(data.lines))?data.lines:[];
  const activeObj=activeLine?linesList.find(x=>x.id===activeLine):null;
  const hasBoundRoot=Boolean(String(activeObj?.context?.root_path||'').trim());
  let targetLine='';
  let relPath='';
  let resolvedAbsPath='';
  const isAbs=norm.startsWith('/')||/^[a-z]:\//i.test(norm);
  const wantNativeOpen=Boolean(opts?.nativeOpen||(typeof isNativeOpenPath==='function'&&isNativeOpenPath(norm)));
  if(!isAbs&&taskId){
    const q=new URLSearchParams({path:norm});
    if(baseRel)q.set('base_rel',baseRel);
    if(roundNo>0)q.set('round',String(roundNo));
    if(sourceArtifact)q.set('source_artifact',sourceArtifact);
    try{
      const resolved=await api(`/api/task/${encodeURIComponent(taskId)}/artifact-resolve?${q.toString()}`,undefined,{peerId:sourcePeer});
      if(isStale())return;
      if(resolved?.artifact?.id){
        if(inModal)await openArtifactPreviewModal(resolved.artifact.id,null,sourcePeer);
        else await openArtifactPreviewInline(resolved.artifact.id,sourcePeer);
        return;
      }
    }catch(err){
      if(isStale())return;
      const errStatus=Number(err?.status||0);
      const errMsg=err?.message||'未找到对应的已登记任务产物';
      if(errStatus===409||errStatus===403||errStatus===400||fromArtifactPreview||!hasBoundRoot||Boolean(sourcePeer)){
        toast(errMsg);
        return;
      }
    }
  }
  if(isAbs){
    resolvedAbsPath=norm;
    if(!wantNativeOpen||sourcePeer||activePeerId){
      const artPools=[
        ...(Array.isArray(sessionTaskDetail?.artifacts)?sessionTaskDetail.artifacts:[]),
        ...(typeof officeState!=='undefined'&&Array.isArray(officeState?.taskDetail?.artifacts)?officeState.taskDetail.artifacts:[]),
        ...(typeof artLibItems!=='undefined'&&Array.isArray(artLibItems)?artLibItems:[]),
      ];
      const matchedArt=artPools.find(a=>{
        if(!a||!a.id)return false;
        const ap=String(a.abs_path||'').replace(/\\/g,'/');
        if(ap&&ap===norm)return true;
        const rp=String(a.rel_path||a.name||'').replace(/\\/g,'/').replace(/^\/+/,'');
        if(rp&&a.task&&norm.endsWith(`/${a.task}/${rp}`))return true;
        return false;
      });
      if(matchedArt){
        if(inModal)await openArtifactPreviewModal(matchedArt.id,null,sourcePeer);
        else await openArtifactPreviewInline(matchedArt.id,sourcePeer);
        return;
      }
    }
    let bestLen=-1;
    const candidates=[];
    if(activeObj)candidates.push(activeObj);
    for(const l of linesList){
      if(l.id!==activeLine)candidates.push(l);
    }
    for(const l of candidates){
      const root=String(l?.context?.root_path||'').replace(/\\/g,'/').replace(/\/+$/,'');
      if(!root)continue;
      if((norm===root||norm.startsWith(root+'/'))&&root.length>bestLen){
        bestLen=root.length;
        targetLine=l.id;
        relPath=norm===root?'':norm.slice(root.length+1);
      }
    }
  }else if(activeLine&&hasBoundRoot){
    targetLine=activeLine;
    relPath=norm.replace(/^\.\//,'');
    const root=String(activeObj?.context?.root_path||'').replace(/\\/g,'/').replace(/\/+$/,'');
    if(root&&relPath)resolvedAbsPath=`${root}/${relPath}`;
  }
  if((sourcePeer||activePeerId)&&(wantNativeOpen||hadTrailingSlash||(!targetLine&&isAbs)||fromArtifactPreview)){
    toast('远端本机路径不能在此电脑直接打开。请让原任务交付该文件为任务产物，然后预览或下载副本。');
    return;
  }
  if(wantNativeOpen||hadTrailingSlash){
    const baseName=norm.split('/').filter(Boolean).pop()||norm;
    const isRevealOnly=!wantNativeOpen&&hadTrailingSlash;
    const canNative=Boolean(!sourcePeer&&!activePeerId&&window.apliotNative?.isNative&&(isRevealOnly?window.apliotNative?.capabilities?.revealInFolder:window.apliotNative?.capabilities?.openPath)&&resolvedAbsPath);
    const isLocalDesktop=Boolean(!sourcePeer&&!activePeerId&&document.documentElement.dataset.localDesktop==='on');
    if(canNative){
      try{
        const res=isRevealOnly
          ?await window.apliotNative.revealInFolder(resolvedAbsPath)
          :await window.apliotNative.openPath(resolvedAbsPath);
        if(res&&res.ok===false){
          toast(res.error||'无法用系统应用打开');
          return;
        }
        toast(isRevealOnly?`已在 Finder 中显示 ${baseName}`:`已用系统应用打开 ${baseName}`);
        return;
      }catch(err){
        toast(err?.message||'无法用系统应用打开');
        return;
      }
    }
    if(isLocalDesktop&&(targetLine||isAbs)){
      try{
        const res=await api('/api/line/open-local',{line:targetLine,path:relPath||norm,reveal:isRevealOnly});
        toast(isRevealOnly?`已在 Finder 中显示 ${res?.name||baseName}`:`已用系统应用打开 ${res?.name||baseName}`);
        return;
      }catch(err){
        toast(err?.message||'无法用系统应用打开');
        return;
      }
    }
    const copyStr=relPath||norm;
    if(navigator.clipboard?.writeText){
      navigator.clipboard.writeText(copyStr).then(()=>toast('仅支持在 Mac 桌面端一键打开（已复制路径）')).catch(()=>toast(copyStr));
    }else{
      toast('仅支持在 Mac 桌面端一键打开：'+copyStr);
    }
    return;
  }
  if(targetLine&&relPath){
    try{
      await openWorkspaceFilePreviewInline(targetLine,relPath,{lineStart:ls,lineEnd:le});
      return;
    }catch(err){
      toast(err?.message||'无法打开文件预览');
      return;
    }
  }
  const fullDisplay=norm+(ls?(le>ls?`:${ls}-${le}`:`:${ls}`):'');
  if(navigator.clipboard?.writeText){
    navigator.clipboard.writeText(fullDisplay).then(()=>toast('已复制路径（非当前工作区文件）')).catch(()=>toast(fullDisplay));
  }else{
    toast(fullDisplay);
  }
}
function getCtxReviewWrapPref(){
  try{return localStorage.getItem('apliot_rev_wrap')!=='0';}catch(_){return true;}
}
function renderCtxReviewPane(){
  const isMob=Boolean(typeof isMobileViewport==='function'&&isMobileViewport());
  const host=isMob?document.getElementById('ctxMobileReviewHost'):document.getElementById('ctxPaneReview');
  if(!host||!ctxReviewState)return;
  if(ctxReviewState.loading){
    host.innerHTML='<div class="ctx-file-loading hint"><span class="lw-health-spin" aria-hidden="true"><i></i><i></i><i></i><i></i></span><span>正在加载代码变更 Diff…</span></div>';
    return;
  }
  if(ctxReviewState.error){
    host.innerHTML=`<div class="ctx-file-loading error">${esc(ctxReviewState.error)}</div>`;
    return;
  }
  host.innerHTML=buildTurnReviewBodyHtml(ctxReviewState.data,{
    taskId:ctxReviewState.taskId,
    line:ctxReviewState.line,
    focusPath:ctxReviewState.focusPath,
    collapsedFiles:ctxReviewState.collapsedFiles,
    wrapLines:getCtxReviewWrapPref(),
  });
  if(ctxReviewState.focusPath){
    const wantPath=ctxReviewState.focusPath;
    requestAnimationFrame(()=>{
      const el=Array.from(host.querySelectorAll('[data-rev-file-path]')).find(n=>n.dataset.revFilePath===wantPath);
      if(el)el.scrollIntoView({behavior:'smooth',block:'start'});
    });
  }
}
async function openTurnChangeReview(taskId,roundParam='',focusPath=''){
  const tid=String(taskId||'').trim();
  if(!tid)return;
  const isMob=Boolean(typeof isMobileViewport==='function'&&isMobileViewport());
  const roundStr=String(roundParam||'').trim();
  const focusStr=String(focusPath||'').trim();
  const prevSame=ctxReviewState&&ctxReviewState.taskId===tid&&String(ctxReviewState.round||'')===roundStr&&!ctxReviewState.loading&&ctxReviewState.data;
  if(prevSame){
    ctxReviewState.focusPath=focusStr;
    if(focusStr&&ctxReviewState.collapsedFiles)ctxReviewState.collapsedFiles.delete(focusStr);
    if(isMob){
      show('代码变更 Review','<div id="ctxMobileReviewHost" class="ctx-rev-modal-host"></div>');
      modal.classList.add('rev-modal');
      renderCtxReviewPane();
      return;
    }
    if(typeof setCtxPanelOpen==='function'&&!isCtxPanelOpen())setCtxPanelOpen(true);
    if(typeof renderContextSidePanel==='function')renderContextSidePanel();
    if(typeof setCtxPanelMode==='function')setCtxPanelMode('review');
    renderCtxReviewPane();
    return;
  }
  const reqId=`${tid}:${roundStr}:${Date.now()}`;
  const tObj=(data?.tasks||[]).find(x=>x.id===tid);
  ctxReviewState={
    reqId,
    taskId:tid,
    line:String(tObj?.line||sessionTaskDetail?.line||resolveActiveProjectLine()||''),
    round:roundStr,
    focusPath:focusStr,
    collapsedFiles:new Set(),
    loading:true,
    data:null,
    error:'',
  };
  if(isMob){
    show('代码变更 Review','<div id="ctxMobileReviewHost" class="ctx-rev-modal-host"><div class="ctx-file-loading hint"><span class="lw-health-spin" aria-hidden="true"><i></i><i></i><i></i><i></i></span><span>正在加载代码变更 Diff…</span></div></div>');
    modal.classList.add('rev-modal');
  }else{
    if(typeof setCtxPanelOpen==='function'&&!isCtxPanelOpen())setCtxPanelOpen(true);
    if(page==='office'&&typeof officeState!=='undefined'){
      officeState.drawerCollapsed=true;officeState.floatDrawerOpen=false;
    }
    if(typeof renderContextSidePanel==='function')renderContextSidePanel();
    if(typeof setCtxPanelMode==='function')setCtxPanelMode('review');
    renderCtxReviewPane();
  }
  try{
    const qs=roundStr?`?round=${encodeURIComponent(roundStr)}`:'';
    const res=await api(`/api/task/${encodeURIComponent(tid)}/changes${qs}`);
    if(!ctxReviewState||ctxReviewState.reqId!==reqId)return;
    const files=Array.isArray(res?.files)?res.files:[];
    const collapsed=new Set();
    if(files.length>8){
      for(let i=0;i<files.length;i++){
        const fp=String(files[i]?.path||'');
        if(fp&&fp!==focusStr&&i>=5)collapsed.add(fp);
      }
    }
    ctxReviewState={
      ...ctxReviewState,
      line:String(res?.line||ctxReviewState.line||''),
      round:res?.selected_round!==null&&res?.selected_round!==undefined?String(res.selected_round):roundStr,
      collapsedFiles:collapsed,
      loading:false,
      data:res,
      error:'',
    };
    if(!isMob&&typeof refreshContextSideHead==='function')refreshContextSideHead();
    renderCtxReviewPane();
  }catch(err){
    if(ctxReviewState?.reqId===reqId){
      ctxReviewState={...ctxReviewState,loading:false,error:err?.message||'无法读取代码变更'};
      renderCtxReviewPane();
    }
  }
}
async function openLineGitDiffReview(lineId,opts={}){
  const lid=String(lineId||'').trim();
  if(!lid)return;
  const subrepo=opts.subrepo!==undefined
    ?String(opts.subrepo||'').trim()
    :(typeof getSelectedGitSubrepo==='function'?getSelectedGitSubrepo(lid):'');
  const isMob=Boolean(typeof isMobileViewport==='function'&&isMobileViewport());
  const reqId=`gitdiff:${lid}:${subrepo}:${Date.now()}`;
  ctxReviewState={
    reqId,
    scope:'working_tree',
    taskId:'',
    line:lid,
    subrepo,
    round:'working_tree',
    focusPath:'',
    collapsedFiles:new Set(),
    loading:true,
    data:null,
    error:'',
  };
  if(isMob){
    show('当前分支未提交变更','<div id="ctxMobileReviewHost" class="ctx-rev-modal-host"><div class="ctx-file-loading hint"><span class="lw-health-spin" aria-hidden="true"><i></i><i></i><i></i><i></i></span><span>正在加载当前分支 Diff…</span></div></div>');
    modal.classList.add('rev-modal');
  }else{
    if(typeof setCtxPanelOpen==='function'&&!isCtxPanelOpen())setCtxPanelOpen(true);
    if(page==='office'&&typeof officeState!=='undefined'){
      officeState.drawerCollapsed=true;officeState.floatDrawerOpen=false;
    }
    if(typeof renderContextSidePanel==='function')renderContextSidePanel();
    if(typeof setCtxPanelMode==='function')setCtxPanelMode('review');
    renderCtxReviewPane();
  }
  try{
    const qs=`line=${encodeURIComponent(lid)}${subrepo?`&subrepo=${encodeURIComponent(subrepo)}`:''}`;
    const res=await api(`/api/line/git/diff?${qs}`);
    if(!ctxReviewState||ctxReviewState.reqId!==reqId)return;
    const files=Array.isArray(res?.files)?res.files:[];
    const collapsed=new Set();
    if(files.length>8){
      for(let i=0;i<files.length;i++){
        const fp=String(files[i]?.path||'');
        if(fp&&i>=5)collapsed.add(fp);
      }
    }
    ctxReviewState={
      ...ctxReviewState,
      scope:'working_tree',
      line:String(res?.line||lid),
      subrepo:String(res?.subrepo!==undefined?res.subrepo:subrepo),
      round:'working_tree',
      collapsedFiles:collapsed,
      loading:false,
      data:res,
      error:'',
    };
    if(opts.refreshGit&&typeof invalidateLineGitStatus==='function'){
      invalidateLineGitStatus(lid);
    }
    if(!isMob&&typeof refreshContextSideHead==='function')refreshContextSideHead();
    renderCtxReviewPane();
  }catch(err){
    if(ctxReviewState?.reqId===reqId){
      ctxReviewState={...ctxReviewState,loading:false,error:err?.message||'无法读取当前分支代码变更'};
      renderCtxReviewPane();
    }
  }
}
async function openArtifactPreviewInline(aid,sourcePeer=activePeerId){
  if(sourcePeer!==activePeerId)return;
  const req=++artifactPreviewSequence;
  if(typeof isMobileViewport==='function'&&isMobileViewport())return openArtifactPreviewModal(aid,null,sourcePeer);
  const existing=(Array.isArray(sessionTaskDetail?.artifacts)?sessionTaskDetail.artifacts.find(x=>x.id===aid):null)
    ||(typeof officeState!=='undefined'&&Array.isArray(officeState?.taskDetail?.artifacts)?officeState.taskDetail.artifacts.find(x=>x.id===aid):null)
    ||((typeof artLibItems!=='undefined'&&Array.isArray(artLibItems))?artLibItems.find(x=>x.id===aid):null);
  ctxFileViewMode='preview';
  ctxFilePreview={id:aid,name:existing?.name||'文件预览',loading:true,sourcePeer,req};
  if(typeof setCtxPanelOpen==='function'&&!isCtxPanelOpen())setCtxPanelOpen(true);
  if(page==='office'&&typeof officeState!=='undefined'){
    officeState.drawerCollapsed=true;officeState.floatDrawerOpen=false;
  }
  if(typeof renderContextSidePanel==='function')renderContextSidePanel();
  if(typeof setCtxPanelMode==='function')setCtxPanelMode('file');
  const pane=document.getElementById('ctxPaneFile');
  if(pane)pane.innerHTML='<div class="ctx-file-loading hint"><span class="lw-health-spin" aria-hidden="true"><i></i><i></i><i></i><i></i></span><span>正在加载文件预览…</span></div>';
  try{
    const raw=await api('/api/artifact/'+encodeURIComponent(aid)+'/preview',undefined,{peerId:sourcePeer});
    if(activePeerId!==sourcePeer||ctxFilePreview?.req!==req||ctxFilePreview?.id!==aid)return;
    const res=bindArtifactPreviewSource(raw,sourcePeer);
    const m=res.meta||{};
    ctxFilePreview={id:aid,name:m.name||existing?.name||'文件预览',meta:m,res,loading:false,sourcePeer,req};
    if(typeof refreshContextSideHead==='function')refreshContextSideHead();
    renderInlineFilePreviewPane(res,aid);
  }catch(err){
    if(activePeerId===sourcePeer&&ctxFilePreview?.id===aid&&ctxFilePreview?.req===req){
      ctxFilePreview={id:aid,name:existing?.name||'文件预览',loading:false,error:err?.message||'无法读取文件',sourcePeer,req};
      if(typeof refreshContextSideHead==='function')refreshContextSideHead();
      const curPane=document.getElementById('ctxPaneFile');
      if(curPane)curPane.innerHTML=`<div class="ctx-file-loading error">${esc(ctxFilePreview.error)}</div>`;
    }
  }
}
// Match the decimal GB reported by macOS for disk capacity and file transfers.
function progressSize(bytes){
  const units=['B','KB','MB','GB','TB','PB'];
  let index=0;
  while(bytes>=1000&&index<units.length-1){bytes/=1000;index++;}
  return bytes.toLocaleString('zh-CN',{maximumFractionDigits:2})+' '+units[index];
}
function taskProgressMeter(current,total,bytes){
  if(!Number.isSafeInteger(current)||!Number.isSafeInteger(total)||current<0||current>total||total<=0)return '';
  const percent=current/total*100;
  const label=percent>0&&percent<0.1?'<0.1%':percent>99.9&&percent<100?'>99.9%':Number(percent.toFixed(1))+'%';
  const format=bytes?progressSize:n=>n.toLocaleString('zh-CN');
  return `<div class="progress-amount"><strong>${esc(label)}</strong><span>${format(current)} / ${format(total)}${bytes?'':' 项'}</span></div>
    <progress aria-label="任务完成进度" value="${current}" max="${total}"></progress>`;
}
function taskProgressSnapshot(res,activity){
  let p;
  try{p=JSON.parse(res.content);}catch{return null;}
  if(res.truncated||!p||typeof p!=='object'||Array.isArray(p))return null;
  const valid=n=>Number.isSafeInteger(n)&&n>=0;
  const text=v=>typeof v==='string'?v.trim():'';
  const state=text(p.status).toLowerCase();
  const running=['running','monitoring','active','in_progress'].includes(state);
  const done=['done','completed','success'].includes(state);
  const failed=['failed','error'].includes(state);
  const status=running?appUiText('运行中'):done?appUiText('已完成'):failed?'失败':state||appUiText('监控中');
  const stage=text(p.stage);
  const stages={downloading:'下载中',verifying:'校验中',uploading:'上传中',processing:'处理中',extracting:'解压中'};
  const stageLabel=Object.hasOwn(stages,stage)?stages[stage]:stage;
  const stamp=valid(p.heartbeat_at)&&p.heartbeat_at>0&&p.heartbeat_at<1e11?p.heartbeat_at:activity.updated_at;
  const updated=new Date(stamp*1000).toLocaleString('zh-CN',{month:'numeric',day:'numeric',hour:'2-digit',minute:'2-digit',second:'2-digit',hour12:false});
  const byteMeter=taskProgressMeter(p.completed_bytes,p.total_bytes,true);
  const meter=byteMeter||taskProgressMeter(p.completed??p.qualified,p.total??p.target,false);
  const verified=Array.isArray(p.verified_datasets);
  const list=verified?p.verified_datasets:p.completed_files;
  const items=Array.isArray(list)?list.map(text).filter(Boolean):[];
  const count=verified?p.dataset_count:p.file_count;
  const row=(key,value)=>value?`<dt>${key}</dt><dd>${esc(value)}</dd>`:'';
  const fields=row('当前文件',text(p.current_file))
    +row('可用空间',valid(p.free_bytes_now)?progressSize(p.free_bytes_now):'')
    +row('已处理',!byteMeter&&valid(p.completed_bytes)?progressSize(p.completed_bytes):'')
    +row('错误信息',failed?text(p.error):'');
  const html=`<div class="progress-heading">
      ${pill(status,running?'run':done?'ok':failed?'warn':'muted')}
      ${stageLabel?`<strong>${esc(stageLabel)}</strong>`:''}
      <span>更新于 ${esc(updated)}</span>
    </div>
    ${meter}
    ${fields?`<dl>${fields}</dl>`:''}
    ${Array.isArray(list)?`<section><strong>${verified?'已校验数据集':'已完成文件'} · ${items.length}${valid(count)?' / '+count:''}</strong>
      <ul>${items.map(name=>`<li>${ICONS.check}<span>${esc(name)}</span></li>`).join('')}</ul></section>`:''}`;
  return {html,stamp,live:(running||!state)&&valid(p.heartbeat_at)};
}
// The workspace poll pauses while a dialog is open. Refresh only this artifact,
// and discard in-flight responses once the dialog closes or its body changes.
function watchTaskProgress(path,activity,res,sourcePeer=activePeerId){
  const panel=modal.querySelector('.task-progress');
  const warning=panel.querySelector('.progress-warning');
  const current=()=>modal.open&&panel.isConnected&&activePeerId===sourcePeer;
  function replaceBlock(selector,scrollSelector,html){
    const block=panel.querySelector(selector);
    const before=block.querySelector(scrollSelector);
    const x=before?.scrollLeft,y=before?.scrollTop;
    block.innerHTML=html;
    if(x||y)block.querySelector(scrollSelector)?.scrollTo(x,y);
  }
  async function check(){
    if(!current())return;
    if(!document.hidden){
      try{
        const next=bindArtifactPreviewSource(await api(path,undefined,{peerId:sourcePeer}),sourcePeer);
        if(!current())return;
        const snapshot=taskProgressSnapshot(next,activity);
        if(!snapshot)throw new Error('进度文件暂不可读');
        if(next.content!==res.content){
          replaceBlock('.progress-summary','ul',snapshot.html);
          replaceBlock('.progress-source','.art-code-pre',buildArtifactPreviewBodyHtml(next,{inModal:true}));
          res=next;
        }
        warning.textContent='';
        if(!snapshot.live)return;
        if(Date.now()/1000-snapshot.stamp>=90)warning.textContent='超过 90 秒未更新，显示上次进度';
      }catch{
        if(!current())return;
        warning.textContent='刷新失败，显示上次进度';
      }
    }
    setTimeout(check,10000);
  }
  setTimeout(check,10000);
}
function renderArtifactModalView(st){
  if(!st||!st.res)return;
  const {res,sourcePeer,activity}=st;
  const m=res.meta||{};
  const isNative=Boolean(!sourcePeer&&typeof window!=='undefined'&&window.apliotNative?.isNative&&m.abs_path);
  const isMd=res.kind==='markdown';
  const isHtml=res.kind==='html';
  const hasModeSwitch=isMd||isHtml;
  const mode=(hasModeSwitch&&st.mode==='raw')?'raw':'preview';
  const modeSwitch=hasModeSwitch
    ?`<div class="ctx-file-mode-seg art-modal-mode-seg" role="tablist" aria-label="${isHtml?'HTML':'Markdown'} 视图模式">
        <button type="button" class="ctx-file-mode-btn ${mode==='preview'?'is-active':''}" data-modal-file-mode="preview" role="tab" aria-selected="${mode==='preview'?'true':'false'}">Preview</button>
        <button type="button" class="ctx-file-mode-btn ${mode==='raw'?'is-active':''}" data-modal-file-mode="raw" role="tab" aria-selected="${mode==='raw'?'true':'false'}">Raw</button>
      </div>`
    :'';
  const viewerHtml=(hasModeSwitch&&mode==='raw')
    ?buildArtifactPreviewBodyHtml({...res,kind:'code',ext:isHtml?'html':'md'},{inModal:true})
    :buildArtifactPreviewBodyHtml(res,{inModal:true});
  const zoomBar=res.kind==='image'?renderImageZoomBarHtml():'';
  const dlHref=peerAssetUrl(m.download_url,sourcePeer);
  const acts=`<div class="art-preview-acts">${zoomBar}<div class="art-preview-acts-right">
    ${dlHref?`<a class="btn-sm primary art-dl-link" href="${esc(dlHref)}" download="${esc(m.name||'artifact')}">${ICONS.download}<span>下载文件</span></a>`:''}
    ${isNative&&res.kind==='binary'?`<button type="button" class="btn-sm" data-cmd="nativequicklook" data-key="${esc(m.abs_path)}">系统快速查看</button>`:''}
    ${isNative?`<button type="button" class="btn-sm" data-cmd="nativereveal" data-key="${esc(m.abs_path)}">Finder ${appUiText('显示')}</button>`:''}
    ${isNative?`<button type="button" class="btn-sm" data-cmd="nativeopen" data-key="${esc(m.abs_path)}">系统打开</button>`:''}
    ${!sourcePeer?`<button type="button" class="btn-ghost btn-sm" data-cmd="deleteartifact" data-key="${esc(m.id)}">${appUiText('删除')}</button>`:''}
  </div></div>`;
  if(activity){
    const snapshot=taskProgressSnapshot(res,activity);
    show('任务进度',`<div class="task-progress">
      <div class="progress-summary">${snapshot?.html||hint('暂时无法解析进度，请查看原始文件。')}</div>
      <div class="progress-warning" role="status"></div>
      <details class="progress-raw"${snapshot?'':' open'}>
        <summary>原始 JSON · ${esc(m.name)}</summary>
        ${m.task?button('查看所属任务','jumpcollabtask',m.task,'btn-ghost btn-sm'):''}
        <div class="progress-source">${viewerHtml}</div>
      </details>
      ${acts}
    </div>`);
    if(snapshot?.live)watchTaskProgress('/api/artifact/'+encodeURIComponent(m.id)+'/preview',activity,res,sourcePeer);
  }else{
    show(m.name||'文件产物预览',`<div class="art-modal-sub">${m.task_title?`<button type="button" class="art-task-jump" data-cmd="jumpcollabtask" data-key="${esc(m.task)}">${esc(m.task_title)}</button> · `:''}<span>${esc(m.rel_path||'')}</span> · <span>${esc(formatBytes(m.size))}</span>${modeSwitch}</div>${viewerHtml}${acts}`);
  }
  modal.classList.add('art-modal');
  modal.dataset.artifactTask=m.task||'';
  modal.dataset.artifactPeer=String(sourcePeer||'');
  modal.dataset.artifactRelPath=String(m.rel_path||m.name||'');
  modal.dataset.artifactRound=String(m.round||'');
  modal.dataset.artifactId=String(m.id||'');
  if(res.kind==='image')_imgLbCleanup=mountImageZoomStage(modal);
}
async function openArtifactPreviewModal(aid,activity=null,sourcePeer=activePeerId){
  if(sourcePeer!==activePeerId)return;
  const req=++artifactPreviewSequence;
  const path='/api/artifact/'+encodeURIComponent(aid)+'/preview';
  let res;
  try{res=bindArtifactPreviewSource(await api(path,undefined,{peerId:sourcePeer}),sourcePeer);}
  catch(e){if(req===artifactPreviewSequence&&sourcePeer===activePeerId)toast(e.message||'无法读取文件');return;}
  if(req!==artifactPreviewSequence||sourcePeer!==activePeerId)return;
  _modalArtifactState={res,sourcePeer,activity,mode:'preview'};
  renderArtifactModalView(_modalArtifactState);
}
async function ensureProjectArtifacts(scopeLine='',force=false){
  const normScope=String(scopeLine||'');
  if(!force&&artLibScope===normScope&&!artLibLoading)return artLibItems;
  const seq=++_artFetchSeq;
  artLibLoading=true;
  if(typeof refreshContextSideDynamic==='function')refreshContextSideDynamic();
  if(document.getElementById('apOverviewPopover'))refreshOverviewArtifactRows();
  try{
    const qs=normScope?('?line='+encodeURIComponent(normScope)):'';
    const res=await api('/api/artifacts'+qs);
    if(seq!==_artFetchSeq)return artLibItems;
    artLibItems=Array.isArray(res.items)?res.items:[];
    artLibRootDir=String(res.root_dir||'');
    artLibScope=normScope;
  }finally{
    if(seq===_artFetchSeq){
      artLibLoading=false;
      if(typeof refreshContextSideDynamic==='function')refreshContextSideDynamic();
      if(document.getElementById('apOverviewPopover'))refreshOverviewArtifactRows();
    }
  }
  return artLibItems;
}
async function ensureLineContextDetail(lid,force=false){
  const cleanId=String(lid||'').trim();
  if(!cleanId)return null;
  if(!force&&ctxLineDetailCache.has(cleanId))return ctxLineDetailCache.get(cleanId);
  try{
    const res=await api('/api/line/context/'+encodeURIComponent(cleanId));
    ctxLineDetailCache.set(cleanId,res);
    if(typeof refreshContextSideDynamic==='function')refreshContextSideDynamic();
    return res;
  }catch{return null;}
}
function closeTaskIslandPopover(){
  const pop=document.getElementById('apTaskIslandPopover');
  if(pop)pop.remove();
  const btn=document.getElementById('apTaskIslandTrigger');
  if(btn){btn.classList.remove('is-open');btn.setAttribute('aria-expanded','false');}
  const cl=document.querySelector('#appTitlebar .tb-island-cluster');
  if(cl)cl.classList.remove('is-open');
  if(typeof syncNativeEmbeddedBrowserFrame==='function')syncNativeEmbeddedBrowserFrame();
}
function positionTaskIslandPopover(pop,triggerEl){
  const rect=triggerEl?zoomedRect(triggerEl):null;
  const {w:vw,h:vh}=zoomedViewport();
  const popW=Math.min(440,Math.max(280,vw-24));
  const top=rect?Math.max(44,Math.round(rect.bottom+6)):46;
  let left=Math.round((vw-popW)/2);
  if(rect&&rect.width){
    const anchorCenter=(rect.left+rect.right)/2;
    left=Math.round(anchorCenter-popW/2);
  }
  left=Math.max(12,Math.min(left,Math.max(12,Math.round(vw-popW-12))));
  pop.style.top=top+'px';
  pop.style.left=left+'px';
  pop.style.maxHeight=Math.max(240,Math.min(540,vh-top-16))+'px';
}
function _islandFmtRelTime(tsSec){
  const t=Number(tsSec||0);
  if(!t)return '';
  const diff=Math.max(0,Math.floor(Date.now()/1000)-t);
  if(diff<60)return '刚刚';
  if(diff<3600)return `${Math.floor(diff/60)}m 前`;
  if(diff<86400)return `${Math.floor(diff/3600)}h 前`;
  return `${Math.floor(diff/86400)}天前`;
}
function _islandFmtElapsed(tsSec){
  const t=Number(tsSec||0);
  if(!t)return '执行中';
  const diff=Math.max(0,Math.floor(Date.now()/1000)-t);
  if(diff<60)return `${diff}s`;
  if(diff<3600)return `${Math.floor(diff/60)}m${String(diff%60).padStart(2,'0')}s`;
  return `${Math.floor(diff/3600)}h${Math.floor((diff%3600)/60)}m`;
}
function _islandResolveAgentName(item){
  const live=_taskIslandLiveCache.get(`${item.kind||'task'}:${item.id}`);
  if(live?.agentLabel)return live.agentLabel;
  const raw=String(item.agent||'').trim();
  if(!raw||raw==='auto')return item.line?lineName(item.line):'Veeco';
  if(typeof agentDisplayName==='function')return agentDisplayName(raw);
  return raw;
}
function buildTaskIslandPopoverParts(snap){
  const st=snap||getInAppTaskIslandSnapshot(data);
  const headDot=st.attnCount?'is-warn':(st.reviewCount?'is-ok':(st.runCount?'is-run':'is-idle'));
  const hasMarkable=st.reviewCount>0||st.attnCount>0;
  const renderCard=(it,section)=>{
    const live=_taskIslandLiveCache.get(`${it.kind||'task'}:${it.id}`);
    const ag=_islandResolveAgentName(it);
    const actText=live?.activity||it.sub||'';
    const timeTxt=section==='review'?_islandFmtRelTime(it.updatedAt):(section==='running'?(it.status==='queued'?appUiText('排队中'):_islandFmtElapsed(it.updatedAt)):'');
    const subParts=[ag,actText,section==='review'?timeTxt:''].filter(Boolean);
    const subLine=subParts.join(' · ');
    const isDaemon=it.kind==='daemon';
    const hasAck=section==='review';
    const hasAction=hasAck||isDaemon;
    const rowCls=[section==='attention'?'is-warn':(hasAck?'is-unread':''),hasAction?'has-ack':''].filter(Boolean).join(' ');
    const tagCls=section==='attention'?'is-warn':(hasAck?'is-ok':'is-run');
    const tagTxt=hasAck?'去查看':(isDaemon?(it.tag||'常驻'):(section==='running'?timeTxt:(it.tag||appUiText('待处理'))));
    const ackBtn=hasAck
      ?`<button type="button" class="ti-row-ack" data-cmd="taskislandackone" data-key="${esc(it.id)}" data-tip="标为已读" data-tip-pos="left" aria-label="标为已读">${ICONS.check||'✓'}</button>`
      :(isDaemon?`<button type="button" class="ti-row-ack is-stop-dm" data-cmd="taskislandstopdm" data-daemon="${esc(it.daemonId||'')}" data-label="${esc(it.title||'')}" data-pid="${Number(it.daemonPid||0)}" data-health="${it.daemonHealthBad?'bad':''}" data-tip="停止常驻服务" data-tip-pos="left" aria-label="停止常驻服务：${esc(it.title||'')}">停</button>`:'');
    return `<div class="ti-row ${rowCls}">
      <button type="button" class="ti-row-main" data-cmd="taskislandjump" data-key="${esc(it.id)}" data-island-kind="${esc(it.kind||'task')}" title="${esc(it.title||appUiText('未命名任务'))}">
        <span class="ti-row-text">
          <span class="ti-row-title truncate">${esc(it.title||appUiText('未命名任务'))}</span>
          <span class="ti-row-sub truncate">${esc(subLine)}</span>
        </span>
        <span class="ti-tag ${tagCls}">${esc(tagTxt)}</span>
      </button>
      ${ackBtn}
    </div>`;
  };
  const sections=[];
  if(st.attention.length){
    sections.push(`<section class="ti-sec" data-section="attention">
      <div class="ti-sec-head"><span class="ti-sec-label"><i class="tb-island-dot is-warn" aria-hidden="true"></i><span>${appUiText('待处理')}</span></span><span class="ti-sec-cnt">${st.attnCount}</span></div>
      <div class="ti-sec-list">${st.attention.slice(0,16).map(it=>renderCard(it,'attention')).join('')}</div>
    </section>`);
  }
  if(st.review.length){
    sections.push(`<section class="ti-sec" data-section="review">
      <div class="ti-sec-head"><span class="ti-sec-label"><i class="tb-island-dot is-ok" aria-hidden="true"></i><span>新交付（未读完成）</span></span><span class="ti-sec-cnt">${st.reviewCount}</span></div>
      <div class="ti-sec-list">${st.review.slice(0,24).map(it=>renderCard(it,'review')).join('')}</div>
    </section>`);
  }
  if(st.running.length){
    sections.push(`<section class="ti-sec" data-section="running">
      <div class="ti-sec-head"><span class="ti-sec-label"><i class="tb-island-dot is-run" aria-hidden="true"></i><span>${appUiText('进行中')}</span></span><span class="ti-sec-cnt">${st.runCount}</span></div>
      <div class="ti-sec-list">${st.running.slice(0,16).map(it=>renderCard(it,'running')).join('')}</div>
    </section>`);
  }
  const bodyHtml=sections.length
    ?sections.join('')
    :'<div class="ti-empty">当前没有未读交付或进行中任务</div>';
  const isNative=Boolean(typeof window!=='undefined'&&window.apliotNative?.isNative&&window.apliotNative?.platform!=='ios');
  const notchOn=Boolean(st.physicalNotchEnabled);
  const notchTip=notchOn?'已开启顶部物理灵动岛（点击关闭）':'已关闭顶部物理灵动岛（点击开启）';
  const footSummary=`运行 ${st.runCount} · 待处理 ${st.attnCount} · 新交付 ${st.reviewCount}`;
  const footRight=isNative
    ?`<button type="button" role="switch" aria-checked="${notchOn?'true':'false'}" aria-label="物理灵动岛开关" class="ti-foot-toggle${notchOn?' is-on':''}" data-cmd="togglenotchpet" title="${notchTip}"><span class="ti-foot-toggle-lbl">物理灵动岛</span><span class="ap-switch ti-foot-switch${notchOn?' is-on':''}" aria-hidden="true"><span class="ap-switch-thumb"></span></span></button>`
    :'<span class="ti-foot-sync">实时同步中</span>';
  const headInner=`<div class="ti-title"><i class="tb-island-dot ${headDot}" aria-hidden="true"></i><span>任务动态中心</span></div>
      <div class="ti-head-acts">
        ${hasMarkable?'<button type="button" class="ti-link" data-cmd="taskislandmarkall">全部已读</button>':''}
        <button type="button" class="ti-close" data-cmd="taskislandclose" aria-label="${appUiText('关闭')}">${ICONS.close||'×'}</button>
      </div>`;
  return {st,isNative,notchOn,notchTip,headInner,bodyHtml,footSummary,footRight};
}
function renderTaskIslandPopoverInner(snap){
  const p=buildTaskIslandPopoverParts(snap);
  return `<div class="ti-head">${p.headInner}</div>
    <div class="ti-body">${p.bodyHtml}</div>
    <div class="ti-foot">
      <span class="ti-foot-sum">${p.footSummary}</span>
      ${p.footRight}
    </div>`;
}
function _isTaskIslandDarkSurface(){
  if(typeof document==='undefined')return false;
  if(document.documentElement?.dataset?.theme==='dark')return true;
  if(typeof page!=='undefined'&&page!=='session'&&page!=='agent')return false;
  if(document.documentElement?.dataset?.bubbleSkin==='codex')return true;
  return Boolean(document.querySelector('#workspace .session-shell.skin-codex, #workspace .agent-workspace.skin-codex'));
}
function refreshTaskIslandPopoverInPlace(){
  const dark=_isTaskIslandDarkSurface();
  if(typeof _syncTaskIslandSurfaceTone==='function')_syncTaskIslandSurfaceTone();
  const pop=document.getElementById('apTaskIslandPopover');
  if(!pop)return;
  pop.classList.toggle('is-dark',dark);
  const clusterBotId=typeof getActiveTitlebarClusterBotId==='function'?getActiveTitlebarClusterBotId():'';
  const p=buildTaskIslandPopoverParts(getInAppTaskIslandSnapshot(data,clusterBotId?{botId:clusterBotId}:undefined));
  const headEl=pop.querySelector(':scope > .ti-head');
  const bodyEl=pop.querySelector(':scope > .ti-body');
  const footEl=pop.querySelector(':scope > .ti-foot');
  const sumEl=footEl?.querySelector(':scope > .ti-foot-sum, :scope > span');
  const swBtn=footEl?.querySelector(':scope > .ti-foot-toggle[role="switch"]');
  if(headEl&&bodyEl&&footEl&&sumEl&&(p.isNative?Boolean(swBtn):!swBtn)){
    if(headEl.innerHTML!==p.headInner)headEl.innerHTML=p.headInner;
    const prevScroll=bodyEl.scrollTop||0;
    if(bodyEl.innerHTML!==p.bodyHtml){
      bodyEl.innerHTML=p.bodyHtml;
      if(prevScroll>0)bodyEl.scrollTop=prevScroll;
    }
    if(sumEl.textContent!==p.footSummary)sumEl.textContent=p.footSummary;
    if(swBtn){
      swBtn.setAttribute('aria-checked',p.notchOn?'true':'false');
      swBtn.setAttribute('title',p.notchTip);
      swBtn.classList.toggle('is-on',p.notchOn);
      const track=swBtn.querySelector('.ti-foot-switch');
      if(track)track.classList.toggle('is-on',p.notchOn);
    }
  }else{
    const prevScroll=bodyEl?.scrollTop||0;
    pop.innerHTML=renderTaskIslandPopoverInner(p.st);
    const nextBody=pop.querySelector('.ti-body');
    if(nextBody&&prevScroll>0)nextBody.scrollTop=prevScroll;
  }
  const anchor=document.getElementById('apTaskIslandTrigger');
  if(anchor)positionTaskIslandPopover(pop,anchor);
}
async function hydrateTaskIslandLiveStatus(){
  try{
    const res=await api('/api/notch/status');
    const list=Array.isArray(res?.tasks)?res.tasks:[];
    _taskIslandLiveCache.clear();
    for(const t of list){
      if(!t||!t.id)continue;
      const key=`${t.kind||'task'}:${t.id}`;
      _taskIslandLiveCache.set(key,{
        activity:String(t.activity||''),
        agentLabel:String(t.agent_label||t.agent||''),
      });
    }
    if(document.getElementById('apTaskIslandPopover'))refreshTaskIslandPopoverInPlace();
  }catch{}
}
async function openTaskInBotWorkspace(kind,id,opts={}){
  const cleanId=String(id||'').trim();
  if(!cleanId)return false;
  const isMob=typeof isMobileViewport==='function'&&isMobileViewport();
  if(isMob||typeof handleBotCommand!=='function'||typeof botView!=='function'){
    return false;
  }
  const explicit=String(kind||'').trim().toLowerCase();
  let resolvedKind=explicit==='candidate'?'candidate':(explicit==='task'?'task':'');
  if(!resolvedKind&&data){
    if(Array.isArray(data.tasks)&&data.tasks.some(t=>t&&t.id===cleanId))resolvedKind='task';
    else if(Array.isArray(data.candidates)&&data.candidates.some(c=>c&&c.id===cleanId))resolvedKind='candidate';
  }
  resolvedKind=resolvedKind||'task';
  if(resolvedKind==='candidate'&&Array.isArray(data?.tasks)&&data.tasks.some(t=>t&&t.id===cleanId)){
    resolvedKind='task';
  }
  flushActiveNewChatDraft();
  if(typeof setCtxMaximized==='function')setCtxMaximized(false);
  // 新交付先读正文。只收起右栏，保留浏览器标签和项目隔离，避免切换时闪现空白页。
  if(resolvedKind==='task'&&ctxPanelMode==='browser'&&isCtxPanelOpen()){
    const task=data?.tasks?.find(t=>t.id===cleanId);
    if(!task||task.status==='done')setCtxPanelOpen(false);
  }
  if(typeof mobileCodexState!=='undefined')mobileCodexState.drawerOpen=false;
  if(settingsOpen){
    settingsOpen=false;
    const sm=document.getElementById('settingsModalRoot');
    if(sm){sm.hidden=true;sm.innerHTML='';}
  }
  if(typeof officeState!=='undefined'){
    officeState.fullStage=false;
    officeState.theaterOpen=false;
    officeState.floatDrawerOpen=false;
    officeState.briefingTaskId='';
    if(document.fullscreenElement)document.exitFullscreen().catch(()=>{});
  }
  if(modal.open)close();
  if(typeof closeTaskIslandPopover==='function')closeTaskIslandPopover();
  if(typeof closeOverviewPopover==='function')closeOverviewPopover();
  if(typeof closeAgentPlusMenu==='function')closeAgentPlusMenu();
  if(typeof closeItemMenu==='function')closeItemMenu();
  if(typeof closeOrgViewMenu==='function')closeOrgViewMenu();
  leaveDetail();
  canvasTask=null;
  sessionTarget=null;
  if(sessionTaskDetail?.id!==cleanId){
    sessionTab='result';
  }
  const prevPage=page;
  page='bot';
  _recordNavTrace(opts?.traceReason||'openTaskInBot',{fromPage:prevPage,toPage:'bot',kind:resolvedKind,targetId:cleanId});
  if(resolvedKind==='task'){
    autoAckDeliveredTask(cleanId);
  }
  markNotchAttentionSeen([{kind:resolvedKind,id:cleanId}],{force:true});
  await handleBotCommand('botopentaskdetail',cleanId,{dataset:{kind:resolvedKind}});
  syncNativeActiveView();
  if(typeof bumpTaskIslandSnapshotCache==='function')bumpTaskIslandSnapshotCache();
  if(typeof renderAppTitlebar==='function')renderAppTitlebar();
  return true;
}
if(typeof window!=='undefined'){
  window.openTaskInBotWorkspace=openTaskInBotWorkspace;
}
async function jumpToTaskIslandItem(id,kind='task'){
  const cleanId=String(id||'').trim();
  if(!cleanId)return;
  const cleanKind=String(kind||'task').trim().toLowerCase()||'task';
  clearTaskIslandFlash(false);
  closeTaskIslandPopover();
  if(cleanKind==='workflow_gate'){
    const wfId=cleanId.split(':',1)[0];
    markNotchAttentionSeen([{kind:'workflow_gate',id:cleanId}],{force:true});
    page='workflow';
    if(typeof myWorkflowsState!=='undefined'){
      myWorkflowsState.surface='my';
      myWorkflowsState.viewMode='runs';
    }
    if(wfId&&typeof _mwSelectWorkflow==='function')_mwSelectWorkflow(wfId);
    else render();
    return;
  }
  const resolvedKind=cleanKind==='candidate'?'candidate':'task';
  if(await openTaskInBotWorkspace(resolvedKind,cleanId,{traceReason:'inAppTaskIsland'})){
    return;
  }
  if(resolvedKind==='task'){
    autoAckDeliveredTask(cleanId);
  }
  markNotchAttentionSeen([{kind:resolvedKind,id:cleanId}],{force:true});
  if(typeof openSession==='function'){
    await openSession(resolvedKind,cleanId,{traceReason:'inAppTaskIsland'});
  }else if(typeof selectOfficeItem==='function'){
    selectOfficeItem(resolvedKind,cleanId,false);
  }
}
async function markAllTaskIslandRead(){
  const clusterBotId=typeof getActiveTitlebarClusterBotId==='function'?getActiveTitlebarClusterBotId():'';
  const snap=getInAppTaskIslandSnapshot(data,clusterBotId?{botId:clusterBotId}:undefined);
  const toMark=[];
  const nowTs=Math.floor(Date.now()/1000);
  if(data&&typeof data==='object'&&(!data.notch_seen||typeof data.notch_seen!=='object'))data.notch_seen={};
  for(const it of snap.review){
    toMark.push({kind:'task',id:it.id});
    const t=(data?.tasks||[]).find(x=>x&&String(x.id)===it.id);
    if(t&&!t.acked_at){
      t.acked_at=nowTs;
      autoAckRecent.set(it.id,{ts:nowTs,rev:Number(t.revision||0),deliveredAt:Number(t.delivered_at||0),at:Date.now()});
    }
  }
  for(const it of snap.attention){
    toMark.push({kind:it.kind||'task',id:it.id});
    const sig=_clientAttentionSig(it.kind||'task',it.id);
    if(sig){
      const key=`${it.kind||'task'}:${it.id}`;
      notchSeenRecent.set(key,sig);
      if(data?.notch_seen)data.notch_seen[key]=sig;
    }
  }
  clearTaskIslandFlash(false);
  if(typeof bumpTaskIslandSnapshotCache==='function')bumpTaskIslandSnapshotCache();
  if(typeof _stateEtag!=='undefined')_stateEtag='';
  if(typeof shell==='function'&&data)shell();
  refreshTaskIslandPopoverInPlace();
  if(!toMark.length)return;
  try{
    await api('/api/notch/seen',{items:toMark});
    notifyNativeNotchRefresh();
  }catch{}
}
async function toggleTaskIslandPopover(triggerEl=null){
  const flashId=triggerEl?.dataset?.islandFlashId||_taskIslandFlash?.taskId||'';
  const flashKind=triggerEl?.dataset?.islandFlashKind||_taskIslandFlash?.kind||'task';
  if(_taskIslandFlash&&_taskIslandFlash.tone==='warn'&&flashId){
    await jumpToTaskIslandItem(flashId,flashKind);
    return;
  }
  if(_taskIslandFlash&&_taskIslandFlash.tone!=='warn'){
    clearTaskIslandFlash(false);
  }
  const existing=document.getElementById('apTaskIslandPopover');
  if(existing){closeTaskIslandPopover();return;}
  closeOverviewPopover();
  closeSettingsQuickMenu();
  closeAgentPlusMenu();
  closeItemMenu();
  closeOrgViewMenu();
  if(modal.open)close();
  const anchor=(triggerEl&&triggerEl.closest?.('#appTitlebar'))?triggerEl:document.getElementById('apTaskIslandTrigger');
  const pop=document.createElement('div');
  pop.id='apTaskIslandPopover';
  pop.className='ap-task-island-pop'+(_isTaskIslandDarkSurface()?' is-dark':'');
  pop.setAttribute('role','dialog');
  pop.setAttribute('aria-label','任务动态中心');
  const clusterBotId=typeof getActiveTitlebarClusterBotId==='function'?getActiveTitlebarClusterBotId():'';
  pop.innerHTML=renderTaskIslandPopoverInner(getInAppTaskIslandSnapshot(data,clusterBotId?{botId:clusterBotId}:undefined));
  const host=document.fullscreenElement||document.body;
  host.appendChild(pop);
  positionTaskIslandPopover(pop,anchor);
  if(anchor){anchor.classList.add('is-open');anchor.setAttribute('aria-expanded','true');}
  const cl=document.querySelector('#appTitlebar .tb-island-cluster');
  if(cl)cl.classList.add('is-open');
  if(typeof syncNativeEmbeddedBrowserFrame==='function')syncNativeEmbeddedBrowserFrame();
  hydrateTaskIslandLiveStatus();
}
if(typeof window!=='undefined'){
  window.__veecoTaskIslandTest={
    triggerFlash:opts=>triggerTaskIslandFlash(opts),
    clearFlash:()=>clearTaskIslandFlash(true),
    getSnapshot:()=>typeof getInAppTaskIslandSnapshot==='function'?getInAppTaskIslandSnapshot(data):null,
    openPopover:()=>toggleTaskIslandPopover(document.getElementById('apTaskIslandTrigger')),
    closePopover:()=>closeTaskIslandPopover(),
  };
}
let _sqmFlyoutOpen=false;
let _sqmFlyoutPinned=false;
let _sqmFlyoutTimer=0;
let _sqmHoverSuppressed=false;
let _connLiveState={tone:'ok',label:'已连接',tip:'已连接本机 Veeco 后台服务'};
let _lastConnLiveSig='';

function _extractSqmReleaseHighlights(rawNotes){
  const lines=String(rawNotes||'').split(/\r?\n/);
  const items=[];
  for(const raw of lines){
    const s=raw.trim();
    if(!s||/^#{1,6}\s/.test(s))continue;
    const m=s.match(/^(?:[-*•]|\d+[.)])\s+(.+)$/);
    if(!m)continue;
    const clean=m[1].replace(/\[([^\]]+)\]\([^)]*\)/g,'$1').replace(/[`*_~]/g,'').replace(/\s+/g,' ').trim();
    if(clean.length>=4){
      items.push(clean.length>42?clean.slice(0,41).trimEnd()+'…':clean);
      if(items.length>=4)break;
    }
  }
  if(items.length)return items;
  return [
    '左侧单栏极简导航与两级快捷设置',
    '多 Bot 协同分组与目标树推进看板',
    '飞书长连接回调与智能任务分流',
  ];
}

function _buildSettingsQuickMenuModel(){
  const domTheme=typeof document!=='undefined'?document.documentElement?.dataset?.theme:'';
  const isDark=domTheme==='dark'||(domTheme!=='light'&&typeof currentTheme==='function'&&currentTheme()==='dark');
  const notchOn=data?.notch_pet?.enabled!==false;
  const uTot=data?.usage_summary?.totals||{};
  const uTok=Number(uTot.total_tokens||0);
  const tokLabel=typeof formatCompactTokens==='function'?formatCompactTokens(uTok):String(uTok);
  const unhealthyStatuses=['auth_required','config_error','error','missing'];
  const cliList=Array.isArray(data?.providers?.cli_agents)?data.providers.cli_agents:[];
  const customList=Array.isArray(data?.providers?.custom_agents)?data.providers.custom_agents:[];
  const modelList=Array.isArray(data?.providers?.items)?data.providers.items:[];
  const healthyClis=cliList.filter(c=>c&&c.installed&&c.enabled&&!unhealthyStatuses.includes(c.health_status)).length;
  const healthyCustom=customList.filter(c=>c&&c.enabled&&!unhealthyStatuses.includes(c.health_status)).length;
  const enabledModels=modelList.filter(m=>m&&m.enabled&&m.configured!==false).length;
  const readyEngines=healthyClis+healthyCustom+enabledModels;

  const kbAll=Array.isArray(data?.knowledge_sources)?data.knowledge_sources:[];
  const kbEnabled=kbAll.filter(s=>s&&s.enabled).length;
  const ws=typeof botState!=='undefined'?botState.workspace:null;
  const pending=Number(ws?.pending_proposals_count??ws?.proposals?.filter(p=>p.status==='pending').length??0);
  const kbBadge=kbEnabled>0?(globalThis.ApliotI18n?.getLocale?.() === 'en' ? `${kbEnabled} enabled` : `${kbEnabled} 启用`):(kbAll.length>0?(globalThis.ApliotI18n?.getLocale?.() === 'en' ? `${kbAll.length} sources` : `${kbAll.length} 项`):appUiText('配置'));

  const vuState=(typeof window!=='undefined'&&window.VeecoAppUpdate?.getState)?window.VeecoAppUpdate.getState():null;
  const vuSt=vuState?.status||null;
  const curVer=String(vuSt?.current_version||data?.version||'0.1.2').replace(/^v/i,'');
  const latestVer=String(vuSt?.latest_version||curVer).replace(/^v/i,'');
  const hasUpd=Boolean(vuSt?.has_update);
  const checkingUpd=Boolean(vuState?.checking);
  const dl=vuSt?.download||{};
  const isDlReady=dl.status==='ready'&&Boolean(dl.file_path);
  const isDlBusy=['probing','downloading','verifying'].includes(dl.status);
  const dlPct=Number(dl.percent||0);
  const highlights=_extractSqmReleaseHighlights(vuSt?.release_notes||'');

  const verRightHtml=isDlReady
    ?`<span class="ap-sqm-ver-pill is-ready"><i class="ap-sqm-dot is-ok" aria-hidden="true"></i><span>v${esc(latestVer)} ${appUiText("待安装")}</span></span>`
    :(isDlBusy
      ?`<span class="ap-sqm-ver-pill is-busy"><span>${appUiText('下载中')} ${dlPct}%</span></span>`
      :(hasUpd
        ?`<span class="ap-sqm-ver-pill is-new"><i class="ap-sqm-dot is-accent" aria-hidden="true"></i><span>${appUiText('新版本')} v${esc(latestVer)}</span></span>`
        :`<span class="ap-sqm-meta">v${esc(curVer)}</span>`));

  const connTone=String(_connLiveState.tone||'ok');
  const connLbl=_connLiveState.tone==='ok'?appUiText('本机服务运行中'):(_connLiveState.label||appUiText('连接中'));
  const platRaw=(typeof navigator!=='undefined'&&navigator?.platform)?String(navigator.platform):'';
  const platLbl=/linux/i.test(platRaw)?'Linux Desktop':(/win/i.test(platRaw)?'Windows Desktop':'macOS Desktop');
  const flyVerTitle=`Veeco v${hasUpd?latestVer:curVer}`;
  const flyVerSub=hasUpd?(globalThis.ApliotI18n?.getLocale?.() === 'en' ? `Current v${curVer}` : `当前 v${curVer}`):platLbl;
  const flyBadgeText=hasUpd?(globalThis.ApliotI18n?.getLocale?.() === 'en' ? `v${latestVer} available` : `发现 v${latestVer}`):appUiText('已是最新');
  const flyListHtml=highlights.map(item=>`<li><i class="ap-sqm-fly-bullet" aria-hidden="true"></i><span>${esc(item)}</span></li>`).join('');
  const flyCheckText=checkingUpd?appUiText('正在检查更新…'):appUiText('检查更新');
  const flyModalText=hasUpd?(globalThis.ApliotI18n?.getLocale?.() === 'en' ? `Update to v${latestVer}` : `更新至 v${latestVer} 与镜像下载`):appUiText('版本与高速下载中心');

  return {
    isDark,
    notchOn,
    tokText:`${tokLabel} tokens`,
    enginesText:(globalThis.ApliotI18n?.getLocale?.() === 'en' ? `${readyEngines} ready` : `${readyEngines} 已就绪`),
    kbBadge,
    habitsBadge:pending>0?(globalThis.ApliotI18n?.getLocale?.() === 'en' ? `${pending} pending` : `${pending} 项待审批`):appUiText('全局规则'),
    curVer,
    latestVer,
    hasUpd,
    checkingUpd,
    verRightHtml,
    connTone,
    connLbl,
    flyVerTitle,
    flyVerSub,
    flyBadgeText,
    flyListHtml,
    flyCheckText,
    flyModalText,
  };
}

function renderSettingsQuickMenuInnerHtml(model=null){
  const m=model||_buildSettingsQuickMenuModel();
  const flyoutHtml=`<aside class="ap-sqm-flyout${_sqmFlyoutOpen?' is-open':''}" id="apSettingsQuickFlyout" aria-label="${appUiText('版本与更新动态')}">
    <div class="ap-sqm-fly-head">
      <span class="ap-sqm-fly-kicker">${appUiText("版本动态 · What's new")}</span>
      <span class="ap-sqm-fly-badge${m.hasUpd?' is-new':''}" data-sqm-slot="fly-badge">${esc(m.flyBadgeText)}</span>
    </div>
    <div class="ap-sqm-fly-ver">
      <strong data-sqm-slot="fly-ver-title">${esc(m.flyVerTitle)}</strong>
      <span data-sqm-slot="fly-ver-sub">${esc(m.flyVerSub)}</span>
    </div>
    <ul class="ap-sqm-fly-list" data-sqm-slot="fly-list">${m.flyListHtml}</ul>
    <div class="ap-sqm-sep" role="separator"></div>
    <button type="button" class="ap-sqm-row ap-sqm-fly-act" data-cmd="sqmcheckupdate" ${m.checkingUpd?'disabled':''}>
      <span class="ap-sqm-ico" aria-hidden="true">${ICONS.refresh}</span>
      <span class="ap-sqm-lbl" data-sqm-slot="fly-check-lbl">${esc(m.flyCheckText)}</span>
    </button>
    <button type="button" class="ap-sqm-row ap-sqm-fly-act" data-cmd="sqmopenupdatemodal">
      <span class="ap-sqm-ico" aria-hidden="true">${ICONS.globe}</span>
      <span class="ap-sqm-lbl" data-sqm-slot="fly-modal-lbl">${esc(m.flyModalText)}</span>
      <span class="ap-sqm-trail" aria-hidden="true">↗</span>
    </button>
  </aside>`;

  return `<div class="ap-sqm-card">
    <div class="ap-sqm-head">
      <span class="ap-sqm-brand-badge" aria-hidden="true">${ICONS.logo}</span>
      <div class="ap-sqm-head-copy">
        <div class="ap-sqm-head-title">Veeco ${appUiText('工作台')}</div>
        <div class="ap-sqm-head-sub"><i class="conn-dot is-${esc(m.connTone)}" data-sqm-slot="conn-dot" aria-hidden="true"></i><span data-sqm-slot="conn-lbl">${esc(m.connLbl)}</span></div>
      </div>
      <span class="ap-sqm-ver-tag" data-sqm-slot="cur-ver">v${esc(m.curVer)}</span>
    </div>
    <div class="ap-sqm-sep" role="separator"></div>
    <button type="button" class="ap-sqm-usage" data-cmd="opensettings" data-key="set-sec-usage">
      <div class="ap-sqm-usage-top">
        <span class="ap-sqm-ico" aria-hidden="true">${ICONS.barChart}</span>
        <span class="ap-sqm-lbl">${appUiText('用量与额度')}</span>
        <span class="ap-sqm-trail" aria-hidden="true">${ICONS.chevronRight}</span>
      </div>
      <div class="ap-sqm-usage-kv"><span>${appUiText('近 30 天消耗')}</span><strong data-sqm-slot="usage-tokens">${esc(m.tokText)}</strong></div>
      <div class="ap-sqm-usage-kv"><span>${appUiText('可用执行引擎')}</span><strong data-sqm-slot="usage-engines">${esc(m.enginesText)}</strong></div>
    </button>
    <div class="ap-sqm-sep" role="separator"></div>
    <div class="ap-sqm-ctrl-row" data-sqm-ctrl="pet">
      <button type="button" class="ap-sqm-ctrl-lead" data-cmd="togglenotchpet" aria-label="${appUiText('切换灵动岛桌宠')}">
        <span class="ap-sqm-ico" aria-hidden="true">${ICONS.pet}</span>
        <span class="ap-sqm-lbl">${appUiText('灵动岛桌宠')}</span>
      </button>
      <button type="button" role="switch" aria-checked="${m.notchOn}" aria-label="${appUiText('灵动岛桌宠开关')}" class="ap-switch ap-sqm-switch${m.notchOn?' is-on':''}" data-cmd="togglenotchpet"><span class="ap-switch-thumb" aria-hidden="true"></span></button>
    </div>
    <div class="ap-sqm-ctrl-row" data-sqm-ctrl="theme">
      <div class="ap-sqm-ctrl-lead is-static">
        <span class="ap-sqm-ico" data-sqm-slot="theme-ico" data-theme-key="${m.isDark?'dark':'light'}" aria-hidden="true">${m.isDark?ICONS.moon:ICONS.sun}</span>
        <span class="ap-sqm-lbl">${appUiText('外观主题')}</span>
      </div>
      <div class="ap-sqm-theme-seg" role="group" aria-label="${appUiText('外观主题模式')}">
        <button type="button" class="ap-sqm-seg-btn${!m.isDark?' is-active':''}" data-cmd="settheme" data-key="light" aria-pressed="${!m.isDark}">${ICONS.sun}<span>${appUiText('浅色')}</span></button>
        <button type="button" class="ap-sqm-seg-btn${m.isDark?' is-active':''}" data-cmd="settheme" data-key="dark" aria-pressed="${m.isDark}">${ICONS.moon}<span>${appUiText('暗色')}</span></button>
      </div>
    </div>
    <div class="ap-sqm-sep" role="separator"></div>
    <button type="button" class="ap-sqm-row" data-cmd="botopenrules" data-key="bot">
      <span class="ap-sqm-ico" aria-hidden="true">${ICONS.robot}</span>
      <span class="ap-sqm-lbl">${appUiText('Bot 习惯')}</span>
      <span class="ap-sqm-meta" data-sqm-slot="habits-badge">${esc(m.habitsBadge)}</span>
    </button>
    <button type="button" class="ap-sqm-row" data-cmd="opensettings" data-key="set-sec-knowledge">
      <span class="ap-sqm-ico" aria-hidden="true">${ICONS.book}</span>
      <span class="ap-sqm-lbl">${appUiText('上下文与知识库')}</span>
      <span class="ap-sqm-meta" data-sqm-slot="kb-badge">${esc(m.kbBadge)}</span>
    </button>
    <button type="button" class="ap-sqm-row" data-cmd="connectmobile">
      <span class="ap-sqm-ico" aria-hidden="true">${ICONS.phone}</span>
      <span class="ap-sqm-lbl">${appUiText('连接手机端')}</span>
      <span class="ap-sqm-meta">${appUiText('扫码')}</span>
    </button>
    <div class="ap-sqm-sep" role="separator"></div>
    <button type="button" class="ap-sqm-row ap-sqm-ver-trigger${_sqmFlyoutOpen?' is-open':''}" data-cmd="sqmtoggleflyout" aria-expanded="${_sqmFlyoutOpen}">
      <span class="ap-sqm-ico" aria-hidden="true">${ICONS.spark}</span>
      <span class="ap-sqm-lbl">${appUiText('版本与更新')}</span>
      <span class="ap-sqm-ver-slot" data-sqm-slot="ver-right">${m.verRightHtml}</span>
      <span class="ap-sqm-trail" aria-hidden="true">${ICONS.chevronRight}</span>
    </button>
    <button type="button" class="ap-sqm-row is-strong" data-cmd="opensettings" data-key="">
      <span class="ap-sqm-ico" aria-hidden="true">${ICONS.settings}</span>
      <span class="ap-sqm-lbl">${appUiText('全部设置…')}</span>
      <kbd class="ap-sqm-kbd">⌘,</kbd>
    </button>
  </div><span class="ap-sqm-gap-bridge" aria-hidden="true"></span>${flyoutHtml}`;
}

function _syncSqmFlyoutVisibility(pop,nextOpen){
  if(!pop)return;
  const open=Boolean(nextOpen);
  pop.classList.toggle('is-flyout-open',open);
  const fly=pop.querySelector('#apSettingsQuickFlyout');
  if(fly){
    const wasOpen=fly.classList.contains('is-open');
    if(open&&!wasOpen){
      fly.classList.add('is-open','is-entering');
    }else if(!open&&wasOpen){
      fly.classList.remove('is-open','is-entering');
    }
  }
  const tr=pop.querySelector('.ap-sqm-ver-trigger');
  if(tr){
    tr.classList.toggle('is-open',open);
    const expStr=open?'true':'false';
    if(tr.getAttribute('aria-expanded')!==expStr)tr.setAttribute('aria-expanded',expStr);
  }
}

function positionSettingsQuickMenu(pop,triggerEl){
  if(!pop)return;
  const anchor=triggerEl||document.getElementById('settingsTriggerBtn');
  const rect=anchor?zoomedRect(anchor):null;
  const rail=anchor?.closest?.('.bot-group-rail,#sidebar')||document.getElementById('sidebar');
  const railRect=rail?zoomedRect(rail):null;
  const {w:vw,h:vh}=zoomedViewport();
  const left=railRect?Math.max(10,Math.round(railRect.right+8)):(rect?Math.max(10,Math.round(rect.right+8)):72);
  const bottom=rect?Math.max(10,Math.round(vh-rect.bottom)):12;
  const nextLeft=Math.min(left,Math.max(10,vw-292))+'px';
  const nextBottom=bottom+'px';
  if(pop.style.left!==nextLeft)pop.style.left=nextLeft;
  if(pop.style.bottom!==nextBottom)pop.style.bottom=nextBottom;
  const flipLeft=(left+276+8+244)>vw-8;
  pop.classList.toggle('is-flip-left',flipLeft);
  const fly=pop.querySelector('.ap-sqm-flyout');
  if(fly)fly.classList.toggle('is-flip-left',flipLeft);
}

function closeSettingsQuickMenu(){
  clearTimeout(_sqmFlyoutTimer);
  _sqmFlyoutTimer=0;
  _sqmFlyoutOpen=false;
  _sqmFlyoutPinned=false;
  _sqmHoverSuppressed=false;
  const pop=document.getElementById('apSettingsQuickMenu');
  if(pop)pop.remove();
  const btn=document.getElementById('settingsTriggerBtn');
  if(btn){
    btn.setAttribute('aria-expanded','false');
    const stillActive=Boolean((typeof settingsOpen!=='undefined'&&settingsOpen)||page==='settings');
    btn.classList.toggle('is-active',stillActive);
  }
  if(typeof syncNativeEmbeddedBrowserFrame==='function')syncNativeEmbeddedBrowserFrame();
}

function refreshSettingsQuickMenuInPlace(){
  const pop=document.getElementById('apSettingsQuickMenu');
  if(!pop)return;
  const card=pop.querySelector('.ap-sqm-card');
  const fly=pop.querySelector('#apSettingsQuickFlyout');
  if(!card||!fly||!card.querySelector('[data-sqm-slot="ver-right"]')){
    const m=_buildSettingsQuickMenuModel();
    pop.classList.toggle('is-dark',m.isDark);
    pop.innerHTML=renderSettingsQuickMenuInnerHtml(m);
    const verSlot=pop.querySelector('[data-sqm-slot="ver-right"]');
    if(verSlot)verSlot._sqmHtml=m.verRightHtml;
    const flyListSlot=pop.querySelector('[data-sqm-slot="fly-list"]');
    if(flyListSlot)flyListSlot._sqmHtml=m.flyListHtml;
    _syncSqmFlyoutVisibility(pop,_sqmFlyoutOpen);
    positionSettingsQuickMenu(pop,document.getElementById('settingsTriggerBtn'));
    return;
  }
  const m=_buildSettingsQuickMenuModel();
  pop.classList.toggle('is-dark',m.isDark);

  const setText=(sel,val)=>{
    const el=pop.querySelector(sel);
    if(el&&el.textContent!==val)el.textContent=val;
  };
  const setHtml=(sel,html)=>{
    const el=pop.querySelector(sel);
    if(el&&el._sqmHtml!==html){
      el._sqmHtml=html;
      el.innerHTML=html;
    }
  };

  const connDot=card.querySelector('[data-sqm-slot="conn-dot"]');
  const wantDotCls=`conn-dot is-${m.connTone}`;
  if(connDot&&connDot.className!==wantDotCls)connDot.className=wantDotCls;
  setText('[data-sqm-slot="conn-lbl"]',m.connLbl);
  setText('[data-sqm-slot="cur-ver"]',`v${m.curVer}`);
  setText('[data-sqm-slot="usage-tokens"]',m.tokText);
  setText('[data-sqm-slot="usage-engines"]',m.enginesText);
  setText('[data-sqm-slot="kb-badge"]',m.kbBadge);
  setText('[data-sqm-slot="habits-badge"]',m.habitsBadge);
  setHtml('[data-sqm-slot="ver-right"]',m.verRightHtml);

  const petSw=card.querySelector('.ap-sqm-switch[data-cmd="togglenotchpet"]');
  if(petSw){
    const chkStr=m.notchOn?'true':'false';
    if(petSw.getAttribute('aria-checked')!==chkStr)petSw.setAttribute('aria-checked',chkStr);
    petSw.classList.toggle('is-on',m.notchOn);
  }
  const themeIco=card.querySelector('[data-sqm-slot="theme-ico"]');
  const wantThemeKey=m.isDark?'dark':'light';
  if(themeIco&&themeIco.dataset.themeKey!==wantThemeKey){
    themeIco.dataset.themeKey=wantThemeKey;
    themeIco.innerHTML=m.isDark?ICONS.moon:ICONS.sun;
  }
  const lightBtn=card.querySelector('[data-cmd="settheme"][data-key="light"]');
  if(lightBtn){
    lightBtn.classList.toggle('is-active',!m.isDark);
    const p=!m.isDark?'true':'false';
    if(lightBtn.getAttribute('aria-pressed')!==p)lightBtn.setAttribute('aria-pressed',p);
  }
  const darkBtn=card.querySelector('[data-cmd="settheme"][data-key="dark"]');
  if(darkBtn){
    darkBtn.classList.toggle('is-active',m.isDark);
    const p=m.isDark?'true':'false';
    if(darkBtn.getAttribute('aria-pressed')!==p)darkBtn.setAttribute('aria-pressed',p);
  }

  const flyBadge=fly.querySelector('[data-sqm-slot="fly-badge"]');
  if(flyBadge){
    flyBadge.classList.toggle('is-new',m.hasUpd);
    if(flyBadge.textContent!==m.flyBadgeText)flyBadge.textContent=m.flyBadgeText;
  }
  setText('[data-sqm-slot="fly-ver-title"]',m.flyVerTitle);
  setText('[data-sqm-slot="fly-ver-sub"]',m.flyVerSub);
  setHtml('[data-sqm-slot="fly-list"]',m.flyListHtml);

  const checkBtn=fly.querySelector('[data-cmd="sqmcheckupdate"]');
  if(checkBtn&&checkBtn.disabled!==m.checkingUpd)checkBtn.disabled=m.checkingUpd;
  setText('[data-sqm-slot="fly-check-lbl"]',m.flyCheckText);
  setText('[data-sqm-slot="fly-modal-lbl"]',m.flyModalText);

  _syncSqmFlyoutVisibility(pop,_sqmFlyoutOpen);
  positionSettingsQuickMenu(pop,document.getElementById('settingsTriggerBtn'));
}
if(typeof window!=='undefined'){
  window.refreshSettingsQuickMenuInPlace=refreshSettingsQuickMenuInPlace;
}

function toggleSettingsQuickMenu(triggerEl=null){
  if(typeof isMobileViewport==='function'&&isMobileViewport()){
    command('page','settings');
    return;
  }
  const existing=document.getElementById('apSettingsQuickMenu');
  if(existing){
    closeSettingsQuickMenu();
    return;
  }
  closeOverviewPopover();
  closeTaskIslandPopover();
  closeAgentPlusMenu();
  closeItemMenu();
  closeOrgViewMenu();
  closeSessionMenu();
  if(typeof hideBotHoverCard==='function')hideBotHoverCard(true);
  if(typeof hideApTooltip==='function')hideApTooltip();
  if(modal.open)close();
  _sqmFlyoutOpen=false;
  _sqmFlyoutPinned=false;
  _sqmHoverSuppressed=false;
  const anchor=triggerEl||document.getElementById('settingsTriggerBtn');
  const pop=document.createElement('div');
  pop.id='apSettingsQuickMenu';
  const m=_buildSettingsQuickMenuModel();
  pop.className='ap-settings-quick-menu'+(m.isDark?' is-dark':'');
  pop.setAttribute('role','menu');
  pop.setAttribute('aria-label',appUiText('快捷设置菜单'));
  pop.innerHTML=renderSettingsQuickMenuInnerHtml(m);
  const verSlot=pop.querySelector('[data-sqm-slot="ver-right"]');
  if(verSlot)verSlot._sqmHtml=m.verRightHtml;
  const flyListSlot=pop.querySelector('[data-sqm-slot="fly-list"]');
  if(flyListSlot)flyListSlot._sqmHtml=m.flyListHtml;
  pop.addEventListener('animationend',ev=>{
    if(ev.target?.id==='apSettingsQuickFlyout'){
      ev.target.classList.remove('is-entering');
    }
  });
  pop.addEventListener('pointerover',ev=>{
    const onVer=Boolean(ev.target?.closest?.('.ap-sqm-ver-trigger, .ap-sqm-flyout, .ap-sqm-gap-bridge'));
    if(onVer){
      clearTimeout(_sqmFlyoutTimer);
      _sqmFlyoutTimer=0;
      if(!_sqmFlyoutOpen&&!_sqmHoverSuppressed){
        _sqmFlyoutOpen=true;
        _syncSqmFlyoutVisibility(pop,true);
        positionSettingsQuickMenu(pop,document.getElementById('settingsTriggerBtn'));
      }
    }else if(_sqmFlyoutOpen&&!_sqmFlyoutPinned&&ev.target?.closest?.('.ap-sqm-card')){
      if(!_sqmFlyoutTimer){
        _sqmFlyoutTimer=setTimeout(()=>{
          _sqmFlyoutTimer=0;
          if(_sqmFlyoutPinned)return;
          _sqmFlyoutOpen=false;
          _syncSqmFlyoutVisibility(pop,false);
        },260);
      }
    }
  });
  pop.addEventListener('pointerout',ev=>{
    const fromTrigger=ev.target?.closest?.('.ap-sqm-ver-trigger');
    if(fromTrigger&&!ev.relatedTarget?.closest?.('.ap-sqm-ver-trigger, .ap-sqm-flyout, .ap-sqm-gap-bridge')){
      _sqmHoverSuppressed=false;
    }
    if(_sqmFlyoutOpen&&!_sqmFlyoutPinned&&!ev.relatedTarget?.closest?.('#apSettingsQuickMenu')){
      clearTimeout(_sqmFlyoutTimer);
      _sqmFlyoutTimer=setTimeout(()=>{
        _sqmFlyoutTimer=0;
        if(_sqmFlyoutPinned)return;
        _sqmFlyoutOpen=false;
        _syncSqmFlyoutVisibility(pop,false);
      },260);
    }
  });
  const host=document.fullscreenElement||document.body;
  host.appendChild(pop);
  positionSettingsQuickMenu(pop,anchor);
  if(anchor){
    anchor.classList.add('is-active');
    anchor.setAttribute('aria-expanded','true');
  }
  if(typeof syncNativeEmbeddedBrowserFrame==='function')syncNativeEmbeddedBrowserFrame();
}

function closeOverviewPopover(){
  const pop=document.getElementById('apOverviewPopover');
  if(pop)pop.remove();
  const btn=document.querySelector('#appTitlebar [data-cmd="artifacts"]');
  if(btn){btn.classList.remove('is-active');btn.setAttribute('aria-expanded','false');}
}
function positionOverviewPopover(pop,triggerEl){
  const rect=triggerEl?zoomedRect(triggerEl):null;
  const {w:vw,h:vh}=zoomedViewport();
  const top=rect?Math.max(44,Math.round(rect.bottom+6)):46;
  const right=rect?Math.max(10,Math.round(vw-rect.right)):12;
  pop.style.top=top+'px';
  pop.style.right=right+'px';
  pop.style.maxHeight=Math.max(260,vh-top-14)+'px';
}
function renderOverviewArtifactListHtml(scopeLine){
  const q=String(document.getElementById('ovArtSearch')?.value||'').trim().toLowerCase();
  const k=ovArtKind||'';
  const scopedItems=artLibItems.filter(it=>!scopeLine||!it.line||it.line===scopeLine);
  const filtered=scopedItems.filter(it=>(!k||it.kind===k)&&(!q||it.name.toLowerCase().includes(q)||it.rel_path.toLowerCase().includes(q)||(it.task_title||'').toLowerCase().includes(q)));
  const isNative=Boolean(typeof window!=='undefined'&&window.apliotNative?.isNative);
  const countEl=document.getElementById('ovArtCount');
  if(countEl)countEl.textContent=String(filtered.length);
  if(artLibLoading&&!scopedItems.length)return '<p class="hint ov-empty-hint ap-loading-inline"><span class="lw-health-spin" aria-hidden="true"><i></i><i></i><i></i><i></i></span><span>正在加载文件产物…</span></p>';
  if(!filtered.length)return `<p class="hint ov-empty-hint">${q||k?'无匹配文件产物':'暂无文件产物'}</p>`;
  return filtered.slice(0,6).map(it=>`<div class="art-ov-row">
    <button type="button" class="art-ov-main" data-cmd="ctxpreviewartifact" data-key="${esc(it.id)}">
      ${artifactKindIcon(it.kind)}
      <span class="art-ov-info"><strong class="truncate">${esc(it.name)}</strong><small class="truncate">${esc(it.task_title||appUiText('任务'))} · ${esc(formatBytes(it.size))}</small></span>
    </button>
    <div class="art-ov-acts">
      <a class="icon-btn" href="${esc(peerAssetUrl(it.download_url))}" download="${esc(it.name)}" title="${appUiText('下载')}">${ICONS.download}</a>
      ${isNative&&it.abs_path?`<button type="button" class="icon-btn" data-cmd="nativereveal" data-key="${esc(it.abs_path)}" title="在 Finder ${appUiText('显示')}">${ICONS.external}</button>`:''}
    </div>
  </div>`).join('');
}
function refreshOverviewArtifactRows(){
  const pop=document.getElementById('apOverviewPopover');
  const list=document.getElementById('ovArtList');
  if(!pop||!list)return;
  const scopeLine=typeof resolveActiveProjectLine==='function'?resolveActiveProjectLine():(line||'');
  list.innerHTML=renderOverviewArtifactListHtml(scopeLine);
}
async function toggleOverviewPopover(triggerEl=null){
  const existing=document.getElementById('apOverviewPopover');
  if(existing){closeOverviewPopover();return;}
  closeTaskIslandPopover();
  closeSettingsQuickMenu();
  closeAgentPlusMenu();
  closeItemMenu();
  closeOrgViewMenu();
  if(modal.open)close();
  const anchor=(triggerEl&&triggerEl.closest?.('#appTitlebar'))?triggerEl:document.querySelector('#appTitlebar [data-cmd="artifacts"]');
  const scopeLine=typeof resolveActiveProjectLine==='function'?resolveActiveProjectLine():(line||'');
  const activeObj=scopeLine?(data?.lines||[]).find(l=>l.id===scopeLine):null;
  const ctx=activeObj?.context||{};
  const isNative=Boolean(typeof window!=='undefined'&&window.apliotNative?.isNative);
  const runningN=(data?.tasks||[]).filter(t=>!t.archived_at&&(!scopeLine||t.line===scopeLine)&&t.status!=='done').length;
  const candN=(data?.candidates||[]).filter(c=>!c.archived_at&&(!scopeLine||c.line===scopeLine)).length;
  const kindPills=[['',appUiText('全部')],['table','表格'],['markdown','文档'],['code','代码'],['image',appUiText('图片')]];
  const scopeTitle=scopeLine?lineName(scopeLine):appUiText('全部项目');
  const branchTag=ctx.root_path&&ctx.git_branch?`<span class="ctx-pill">${ICONS.branch}<span>${esc(ctx.git_branch)}</span></span>`:'';
  const pop=document.createElement('div');
  pop.id='apOverviewPopover';
  pop.className='ap-overview-pop';
  pop.setAttribute('role','dialog');
  pop.setAttribute('aria-label',appUiText('项目总览与文件产物'));
  pop.innerHTML=`<div class="ov-head">
      <div class="ov-head-left"><strong>${appUiText('总览')}</strong><span class="ctx-pill">${esc(scopeTitle)}</span>${branchTag}</div>
      ${scopeLine?`<button type="button" class="ov-head-btn" data-cmd="linecfg" data-key="${esc(scopeLine)}" title="项目上下文设置">${ICONS.sliders}</button>`:''}
    </div>
    <div class="ov-group">
      ${scopeLine&&ctx.root_path&&ctx.path_exists&&isNative?`<button type="button" class="ov-row" data-cmd="nativereveal" data-key="${esc(ctx.root_path)}"><span class="ov-row-l">${ICONS.folder}<span>打开项目目录</span></span><small class="truncate">${esc(ctx.root_name||ctx.root_path)}</small></button>`:''}
      <button type="button" class="ov-row" data-cmd="ctxpanel" data-key="all"><span class="ov-row-l">${ICONS.sidebar}<span>右侧项目上下文面板</span></span><kbd>⇧⌘B</kbd></button>
      <button type="button" class="ov-row" data-cmd="browserpool" data-key="antigravity"><span class="ov-row-l">${ICONS.globe}<span>专属浏览器实况</span></span>${ICONS.chevronRight}</button>
    </div>
    <div class="ov-sep"></div>
    <div class="ov-group">
      <button type="button" class="ov-row" data-cmd="ctxpanel" data-key="tasks"><span class="ov-row-l">${ICONS.play}<span>进行中任务</span></span><span class="ov-count">${runningN}</span></button>
      <button type="button" class="ov-row" data-cmd="summon" data-key="candidates"><span class="ov-row-l">${ICONS.inbox}<span>待确认事项</span></span><span class="ov-count">${candN}</span></button>
    </div>
    <div class="ov-sep"></div>
    <div class="ov-sec-title"><span>文件产物</span><span id="ovArtCount" class="ov-count">0</span></div>
    <div class="ov-search-wrap">${ICONS.search}<input id="ovArtSearch" type="search" autocomplete="off" placeholder="过滤文件名或任务…"></div>
    <div class="ov-kind-pills" role="group" aria-label="筛选产物类型">
      ${kindPills.map(([v,lbl])=>`<button type="button" class="ctx-kind-pill ${(ovArtKind||'')===v?'is-active':''}" data-ov-art-kind="${esc(v)}">${esc(lbl)}</button>`).join('')}
    </div>
    <div id="ovArtList" class="ov-art-list">${renderOverviewArtifactListHtml(scopeLine)}</div>
    <div class="ov-foot">
      <button type="button" class="ov-foot-btn" data-cmd="ctxpanel" data-key="files">查看全部产物 →</button>
      ${isNative&&artLibRootDir?`<button type="button" class="ov-foot-link" data-cmd="nativereveal" data-key="${esc(artLibRootDir)}" title="在 Finder 打开产物根目录">${ICONS.folder}<span>根目录</span></button>`:''}
    </div>`;
  const host=document.fullscreenElement||document.body;
  host.appendChild(pop);
  positionOverviewPopover(pop,anchor);
  if(anchor){anchor.classList.add('is-active');anchor.setAttribute('aria-expanded','true');}
  const searchEl=document.getElementById('ovArtSearch');
  if(searchEl){
    searchEl.oninput=()=>refreshOverviewArtifactRows();
    searchEl.focus({preventScroll:true});
  }
  await ensureProjectArtifacts(scopeLine,true);
  if(isNative&&artLibRootDir){
    const foot=pop.querySelector('.ov-foot');
    if(foot&&!foot.querySelector('[data-cmd="nativereveal"]')){
      const rb=document.createElement('button');
      rb.type='button';
      rb.className='ov-foot-link';
      rb.dataset.cmd='nativereveal';
      rb.dataset.key=artLibRootDir;
      rb.title='在 Finder 打开产物根目录';
      rb.innerHTML=`${ICONS.folder}<span>根目录</span>`;
      foot.appendChild(rb);
    }
  }
}
async function openArtifactsLibraryModal(triggerEl=null){
  return toggleOverviewPopover(triggerEl);
}
let customAgentDeleteSeq=0;
function sanitizeCustomAgentState(st,includeDeleted=false){
  if(!st||!st.providers||typeof onboardingUi==='undefined')return st;
  const deleting=onboardingUi.deletingAgentIds instanceof Set?onboardingUi.deletingAgentIds:null;
  const deleted=includeDeleted&&onboardingUi.deletedAgentIds instanceof Set?onboardingUi.deletedAgentIds:null;
  const hasDeleting=Boolean(deleting&&deleting.size);
  const hasDeleted=Boolean(deleted&&deleted.size);
  if(!hasDeleting&&!hasDeleted)return st;
  const drop=id=>Boolean((hasDeleting&&deleting.has(id))||(hasDeleted&&deleted.has(id)));
  if(Array.isArray(st.providers.custom_agents)){
    st.providers.custom_agents=st.providers.custom_agents.filter(x=>x&&!drop(x.id));
  }
  if(Array.isArray(st.providers.enabled_custom_agents)){
    st.providers.enabled_custom_agents=st.providers.enabled_custom_agents.filter(id=>!drop(id));
  }
  return st;
}
let _refreshPending=false, _refreshPendingForce=false;
async function refresh(quiet=false,opts={}){
  const forceRender=Boolean(opts?.forceRender);
  const preloadedState=opts?.preloadedState||null;
  if(isLoading){
    _refreshPending=true;
    if(forceRender)_refreshPendingForce=true;
    return;
  }
  isLoading=true;
  const refreshPeer=activePeerId,refreshEpoch=peerSwitchEpoch;
  try{
    const prevUpdated=activeThread?.updated,prevCount=activeThread?.messages?.length||0;
    const prevSesTask=(page==='session'&&sessionTarget?.kind==='task')?data?.tasks?.find(x=>x.id===sessionTarget.id):null;
    const reqDeleteSeq=customAgentDeleteSeq;
    const rawNext=preloadedState||(await fetchAppState({lite:Boolean(quiet&&data),useEtag:Boolean(quiet&&data&&!forceRender&&loadedStatePeer===refreshPeer)}));
    if(refreshPeer!==activePeerId||refreshEpoch!==peerSwitchEpoch)return;
    if(rawNext===null){
      setConnectionState('ok', '服务在线', '本机 Veeco 后台服务心跳正常，任务调度与状态实时同步中');
      if(page==='session'&&sessionTarget?.kind==='task'&&data&&!modal.open&&!currentComposerFlight()&&!followupFlights.size){
        const cur304=data.tasks?.find(x=>x.id===sessionTarget.id);
        const sc304=document.getElementById('sessionScroll');
        if(cur304&&sc304&&String(sc304.dataset.taskId||'')===String(cur304.id||'')){
          const m304=mergeTaskWithDetail(sessionTaskDetail?.id===cur304.id?sessionTaskDetail:null,cur304);
          const active304=['queued','running','publishing'].includes(m304.status);
          const q304=m304.pending_question;
          const expectsQa304=Boolean(q304&&q304.question&&((m304.status==='waiting'&&(!m304.reason||m304.reason==='agent_question'))||(m304.status==='blocked'&&!m304.takeover)));
          const drift304=(!active304&&Boolean(sc304.querySelector('#sessionLiveDraft')))
            ||(Boolean(sc304.dataset.taskStatus)&&sc304.dataset.taskStatus!==String(m304.status||''))
            ||(expectsQa304&&!document.querySelector('.session-workspace footer.session-composer .ap-qa-card'));
          if(drift304){
            if(!active304&&_taskStreamES&&_taskStreamTid===cur304.id)closeTaskEventStream();
            render({quietPoll:true});
          }
        }
      }
      return;
    }
    const next=sanitizeCustomAgentState(rawNext,reqDeleteSeq!==customAgentDeleteSeq);
    applyOptimisticAcks(next);
    const stateChanged=!data||Boolean(preloadedState)||Boolean(forceRender)||!_stateEtag||_stateEtag!==_lastRenderedStateEtag;
    const prevData=data;
    if(loadedStatePeer===refreshPeer){trackMaterials(prevData,next);notifyNativeTaskTransitions(prevData,next,refreshPeer);}data=next;loadedStatePeer=refreshPeer;if(typeof bumpTaskIslandSnapshotCache==='function')bumpTaskIslandSnapshotCache();trackInAppIslandTransitions(prevData,data,{deferRender:true});_lastRenderedStateEtag=preloadedState?'':_stateEtag;syncAgentNamesFromState(data);syncInitialNativeNotchState(data);if(document.getElementById('apTaskIslandPopover'))refreshTaskIslandPopoverInPlace();
    await restorePersistedNavState();
    if((page==='bot'||page==='today')&&stateChanged&&typeof loadBotOverview==='function')loadBotOverview(true,{quiet:Boolean(quiet&&!forceRender)});
    if(page==='agent'||(activeThread&&!activeThread.isBotThread))await ensureActiveThread(false,false);
    if(page==='agent'&&!activeThread)activeThread=makeDraftThread(line);
    let officeDetailRefreshed=false;
    const sseOwnsCurrentTask=(tid,taskObj)=>Boolean(
      quiet&&!forceRender&&_taskStreamES&&_taskStreamES.readyState!==2&&_taskStreamTid===tid
      &&(!taskObj||['queued','running','publishing'].includes(taskObj.status))
    );
    const hasCoreTaskChange=(detail,live)=>Boolean(
      !detail||detail.id!==live.id
      ||detail.revision!==live.revision
      ||detail.status!==live.status
      ||detail.stage!==live.stage
      ||String(detail.reason||'')!==String(live.reason||'')
      ||String(detail.pending_question?.id||'')!==String(live.pending_question?.id||'')
      ||String(detail.plan?.status||'')!==String(live.plan_status||live.plan?.status||'')
      ||Number(detail.plan?.revision||0)!==Number(live.plan_revision||live.plan?.revision||0)
      ||String(detail.peer_inquiry?.id||'')!==String(live.peer_inquiry?.id||'')
      ||Number(detail.takeover?.blocked_at||0)!==Number(live.takeover?.blocked_at||0)
      ||Number(detail.tries||0)!==Number(live.tries||0)
      ||Number(detail.todolist?.version||0)!==Number(live.todolist_version||live.todolist?.version||0)
      ||Number(detail.artifacts?.length||0)!==Number(live.artifacts_count||0)
      ||Number(detail.collab_links?.length||0)!==Number(live.collab_count||0)
      ||Number(detail.turns_count||Math.max((detail.turns||[]).filter(x=>x.role==='user').length,1))!==Number(live.turns_count||1)
    );
    const isSessionDomOutOfSync=(live,detail)=>{
      if(page!=='session'||sessionTarget?.kind!=='task'||!live)return false;
      const sc=document.getElementById('sessionScroll');
      if(!sc||String(sc.dataset.taskId||'')!==String(live.id||''))return true;
      const merged=mergeTaskWithDetail(detail,live);
      const isActiveStatus=['queued','running','publishing'].includes(merged.status);
      const renderedStatus=String(sc.dataset.taskStatus||'');
      const renderedReason=String(sc.dataset.taskReason||'');
      if(renderedStatus&&renderedStatus!==String(merged.status||''))return true;
      if(renderedStatus&&renderedReason!==String(merged.reason||''))return true;
      if(!isActiveStatus&&sc.querySelector('#sessionLiveDraft'))return true;
      const q=merged.pending_question||detail?.pending_question||live?.pending_question;
      const expectsQa=Boolean(
        q&&q.question&&(
          (merged.status==='waiting'&&(!merged.reason||merged.reason==='agent_question'))
          ||(merged.status==='blocked'&&!merged.takeover&&!detail?.takeover)
        )
      );
      const mountedQa=document.querySelector('.session-workspace footer.session-composer .ap-qa-card');
      if(expectsQa&&!mountedQa)return true;
      if(!expectsQa&&mountedQa&&!String(merged.reason||'').startsWith('peer_inquiry:'))return true;
      if(expectsQa&&mountedQa){
        const wantKey=`${merged.id}:${q.id||Number(merged.revision??1)}`;
        if(String(mountedQa.dataset.qaKey||'')!==wantKey)return true;
      }
      const expectsPlan=Boolean(merged.status==='waiting'&&merged.reason==='plan_confirm'&&(merged.plan||detail?.plan));
      if(expectsPlan&&!sc.querySelector('.ap-plan-card'))return true;
      return false;
    };
    const isOfficeBriefingDomOutOfSync=(live,detail)=>{
      if(page!=='office'||typeof officeState==='undefined'||!officeState.briefingTaskId||!live)return false;
      const bEl=document.getElementById('officeBriefingBubble');
      if(!bEl)return false;
      const merged=mergeTaskWithDetail(detail,live);
      const isActiveStatus=['queued','running','publishing'].includes(merged.status);
      if(!isActiveStatus&&bEl.querySelector('#officeBriefingLiveDraft'))return true;
      const q=merged.pending_question||detail?.pending_question||live?.pending_question;
      const expectsQa=Boolean(
        q&&q.question&&(
          (merged.status==='waiting'&&(!merged.reason||merged.reason==='agent_question'))
          ||(merged.status==='blocked'&&!merged.takeover&&!detail?.takeover)
        )
      );
      const mountedQa=bEl.querySelector('.ap-qa-card');
      if(expectsQa&&!mountedQa)return true;
      return false;
    };
    let sseHandledQuietly=false;
    let sessionStableQuietly=false;
    let botGraphSynced=false;
    if(detailId&&!modal.open){
      const current=data.tasks.find(t=>t.id===detailId);
      if(current&&editingTask?.revision!==current.revision){
        const id=detailId,detail=await api('/api/task/'+id);
        if(detailId===id){editingTask=detail;tab=detail.delivery?'done':detail.status==='blocked'?'blocked':'active';}
      }
    }else if(canvasTask&&!modal.open){
      const current=data.tasks.find(t=>t.id===canvasTask.id);
      if(current&&canvasTask.revision!==current.revision){
        const detail=await api('/api/task/'+canvasTask.id);
        canvasTask=detail;editingTask=detail;
      }
    }else if(page==='session'&&sessionTarget&&!modal.open){
      if(sessionTarget.kind==='candidate'){
        const promoted=data.tasks.find(t=>t.id===sessionTarget.id);
        if(promoted)sessionTarget={kind:'task',id:promoted.id};
      }
      if(sessionTarget.kind==='task'){
        const current=data.tasks.find(t=>t.id===sessionTarget.id);
        if(current&&_taskStreamES&&_taskStreamTid===current.id&&!['queued','running','publishing'].includes(current.status)){
          closeTaskEventStream({preserveScrollIntent:true});
        }
        if(current&&sseOwnsCurrentTask(current.id,current)&&!hasCoreTaskChange(sessionTaskDetail,current)){
          sseHandledQuietly=true;
        }else if(current&&isTaskDetailStale(sessionTaskDetail,current)){
          const id=current.id,detail=await api('/api/task/'+id);
          if(sessionTarget?.id===id){sessionTaskDetail=detail;editingTask=detail;officeDetailRefreshed=true;}
        }else if(quiet&&!forceRender&&current&&sessionTaskDetail&&sessionTaskDetail.id===current.id&&!hasCoreTaskChange(sessionTaskDetail,current)&&String(sessionTaskDetail.reason||'')===String(current.reason||'')&&Number(sessionTaskDetail.wake||0)===Number(current.wake||0)){
          // Viewed task is completely unchanged; skip tearing down #sessionScroll on unrelated state polls.
          sessionStableQuietly=true;
        }
      }
    }else if((page==='bot'||page==='today')&&typeof getBotEmbeddedTaskId==='function'&&getBotEmbeddedTaskId()&&!modal.open){
      const watchId=getBotEmbeddedTaskId();
      const current=data.tasks.find(t=>t.id===watchId);
      const prevDet=sessionTaskDetail?.id===watchId?sessionTaskDetail:null;
      if(current&&_taskStreamES&&_taskStreamTid===current.id&&!['queued','running','publishing'].includes(current.status)){
        closeTaskEventStream({preserveScrollIntent:true});
      }
      if(current&&sseOwnsCurrentTask(current.id,current)&&!hasCoreTaskChange(sessionTaskDetail,current)){
        sseHandledQuietly=true;
      }else if(current&&isTaskDetailStale(sessionTaskDetail,current)){
        const id=current.id,detail=await api('/api/task/'+id);
        if(getBotEmbeddedTaskId()===id){sessionTaskDetail=detail;editingTask=detail;officeDetailRefreshed=true;}
      }
      const statusOrStageChanged=Boolean(
        officeDetailRefreshed&&current&&prevDet&&(
          prevDet.status!==current.status
          ||prevDet.stage!==current.stage
          ||String(prevDet.reason||'')!==String(current.reason||'')
          ||String(prevDet.pending_question?.id||'')!==String(current.pending_question?.id||'')
        )
      );
      if(statusOrStageChanged&&typeof refreshBotMatterDetailIfActive==='function'){
        refreshBotMatterDetailIfActive(watchId,{quiet:true});
        botGraphSynced=true;
      }
    }else if(page==='office'&&typeof officeState!=='undefined'&&(officeState.briefingTaskId||['task','done'].includes(officeState.selected?.kind))&&!modal.open){
      const watchId=officeState.briefingTaskId||officeState.selected?.id;
      const current=data.tasks.find(t=>t.id===watchId);
      if(current&&_taskStreamES&&_taskStreamTid===current.id&&!['queued','running','publishing'].includes(current.status)){
        closeTaskEventStream({preserveScrollIntent:true});
      }
      if(current&&sseOwnsCurrentTask(current.id,current)&&!hasCoreTaskChange(officeState.taskDetail,current)){
        sseHandledQuietly=true;
      }else if(current&&isTaskDetailStale(officeState.taskDetail,current)){
        const id=current.id,detail=await api('/api/task/'+id);
        if((officeState.briefingTaskId||officeState.selected?.id)===id){officeState.taskDetail=detail;officeDetailRefreshed=true;}
      }
    }
    if(!botGraphSynced&&(page==='bot'||page==='today')&&!modal.open&&typeof syncBotGraphDriftFromTasks==='function'){
      syncBotGraphDriftFromTasks(data.tasks);
    }
    const autoAckedNow=autoAckActiveViewTask();
    const nextSesTask=(page==='session'&&sessionTarget?.kind==='task')?data?.tasks?.find(x=>x.id===sessionTarget.id):null;
    const nextOfficeTask=(page==='office'&&typeof officeState!=='undefined'&&officeState.briefingTaskId)?data?.tasks?.find(x=>x.id===officeState.briefingTaskId):null;
    const sessionDomDrifted=isSessionDomOutOfSync(nextSesTask,sessionTaskDetail)||isOfficeBriefingDomOutOfSync(nextOfficeTask,typeof officeState!=='undefined'?officeState.taskDetail:null);
    if(sessionDomDrifted){
      sseHandledQuietly=false;
      sessionStableQuietly=false;
    }
    const sesStatusChanged=Boolean(
      sessionDomDrifted
      ||(prevSesTask&&nextSesTask&&(
        prevSesTask.status!==nextSesTask.status
        ||JSON.stringify(prevSesTask.background_activity)!==JSON.stringify(nextSesTask.background_activity)
        ||JSON.stringify(prevSesTask.background_reports)!==JSON.stringify(nextSesTask.background_reports)
        ||Number(prevSesTask.running_daemons_count||0)!==Number(nextSesTask.running_daemons_count||0)
        ||Number(prevSesTask.abnormal_daemons_count||0)!==Number(nextSesTask.abnormal_daemons_count||0)
        ||JSON.stringify(prevSesTask.daemons)!==JSON.stringify(nextSesTask.daemons)
        ||prevSesTask.stage!==nextSesTask.stage
        ||String(prevSesTask.reason||'')!==String(nextSesTask.reason||'')
        ||String(prevSesTask.pending_question?.id||'')!==String(nextSesTask.pending_question?.id||'')
        ||Number(prevSesTask.plan_revision||0)!==Number(nextSesTask.plan_revision||0)
        ||Number(prevSesTask.revision||0)!==Number(nextSesTask.revision||0)
      ))
    );
    const activeEl=document.activeElement;
    const activeId=activeEl?.id||'';
    const isSessionComposerEl=['officeComposerInput','sessionFollowupInput'].includes(activeId);
    const activeInSessionComposer=Boolean(page==='session'&&activeEl?.closest?.('footer.session-composer'));
    const hasOpenInteractivePop=Boolean(
      document.getElementById('apPopover')
      ||document.getElementById('apAtPopover')
      ||document.getElementById('apModelParamsPopover')
      ||document.getElementById('apSessionMenu')
      ||document.getElementById('apMsgActionsMenu')
      ||document.getElementById('apAgentPlusMenu')
      ||document.getElementById('apGitBranchPopover')
    );
    const canPatchSessionInPlace=Boolean(
      page==='session'
      &&sessionTarget?.kind==='task'
      &&document.querySelector('.session-workspace footer.session-composer')
      &&document.getElementById('sessionScroll')?.dataset.taskId===String(sessionTarget.id||'')
    );
    const composerHasText=isSessionComposerEl&&Boolean(String(activeEl?.value||'').trim());
    const changed=stateChanged||officeDetailRefreshed||autoAckedNow||forceRender||sessionDomDrifted||activeThread?.updated!==prevUpdated||(activeThread?.messages?.length||0)!==prevCount;
    const activeIsEditable=Boolean(activeEl&&(activeEl.matches?.('input:not([type="checkbox"]):not([type="radio"]):not([type="button"]):not([type="submit"]),textarea,[contenteditable="true"]'))&&!isSessionComposerEl);
    const busyOfficeInput=(typeof officeState!=='undefined'&&officeState.diyMode&&['diyPetName','diyProfileAlias','diyStationLabel','diyBlueprintBox'].includes(activeId))
      ||(!canPatchSessionInPlace&&hasOpenInteractivePop)
      ||Boolean(document.getElementById('apOverviewPopover'))
      ||Boolean(document.getElementById('apTaskIslandPopover'))
      ||Boolean(document.getElementById('apBrowserOverlay'))
      ||Boolean(document.getElementById('apLiveMenu'))
      ||Boolean(activeEl?.closest?.('#ctxPaneBrowser,#routingCanvasFsRoot,.rc-stage-inspector,#agentOnboardBody,.lw-model-form,.mcp-form-card,.rc-profiles-bar,.rc-compose-editor,.ctx-agent-dock,.proposal-card,#settingsModalRoot'))
      ||(!canPatchSessionInPlace&&isSessionComposerEl&&composerHasText&&!forceRender&&!sesStatusChanged)
      ||(quiet&&activeIsEditable&&!forceRender)
      ||(!canPatchSessionInPlace&&['sessionActiveAgent','sessionActiveMode','sessionActiveModelRuntime','sessionFollowupAgent','sessionFollowupMode','sessionFollowupModelRuntime'].includes(activeId))
      ||['agentInput','agentModel','agentLine','agentEnv','agentGitMode','agentExecAgent','agentExecMode','botApprovalMode','agentModelRuntime','briefingTaskAgent','ceoDispatchInput','todoDispatchInput','stationQuickInput','ceoAgenticChannelInput','ceoFeishuAppId','ceoFeishuAppSecret','ceoGoalTitle','ceoGoalMetric','officeOmniInput','officeOmniEnv','officeOmniAgent','officeOmniMode','officeOmniLine','officeOmniGitMode','officeBriefingReplyInput','briefingReplyMode','provModelPicker','provCustomModel','provBaseUrl','provApiKey','wizardLineInput','routingProfileName','rpmNlPref','rpmDispatchSkill','routingPlanner','routingExecutor','routingFallback','routingReviewer','routingNlPref','routingSimInput','routingFsNlPref','routingFsSimInput','routingFsFallback','rcStageNameInput','rcStageRoleLabelInput','rcStageDutyInput','rcFsStageNameInput','rcFsStageRoleLabelInput','rcFsStageDutyInput','routingLaneComputerUse','routingLaneCode','routingLaneAnalysis','routingLaneQuick','standaloneConnLabel','standaloneModelInput','standaloneBaseUrl','standaloneApiKey','uiLocalePicker','ctxPanelSearch','ovArtSearch','lineImpSearch','apLiveUrlInput','apLiveTextInput','apLiveImeProxy','skillsSearchInput','mwWorkflowNameInput','mwNodeTitleInput','mwPromptInput','mwRunInput','mwGateComment'].includes(activeId)
      ||Boolean(activeEl?.closest?.('#mwInspectorBody,#routingProfileModalBody'));
    const closingAnim=typeof officeState!=='undefined'&&officeState.briefingClosing;
    if((sseHandledQuietly||sessionStableQuietly)&&!officeDetailRefreshed&&!forceRender&&!sesStatusChanged){
      if(typeof shell==='function')shell({syncSidebarOnly:Boolean(sseHandledQuietly&&!autoAckedNow&&!stateChanged)});
    }else if(!modal.open&&(!quiet||changed)&&!currentComposerFlight()&&!followupFlights.size&&!closingAnim){
      if(sesStatusChanged&&nextSesTask?.line&&typeof invalidateLineGitStatus==='function'){
        invalidateLineGitStatus(nextSesTask.line);
      }
      const patchedOffice=quiet&&page==='office'&&changed&&typeof patchOfficeInPlace==='function'&&patchOfficeInPlace();
      if(!patchedOffice){
        if(!canPatchSessionInPlace&&hasOpenInteractivePop){
          if(typeof _apDeferredRenderAfterPopover!=='undefined')_apDeferredRenderAfterPopover=true;
        }else if(!busyOfficeInput||forceRender||sesStatusChanged||canPatchSessionInPlace){
          const savedFocus=isSessionComposerEl
            ?{id:activeId,el:activeEl,val:String(activeEl.value||''),start:activeEl.selectionStart,end:activeEl.selectionEnd}
            :null;
          const keepComposerQuiet=Boolean(
            (quiet&&!forceRender)
            ||(canPatchSessionInPlace&&(hasOpenInteractivePop||activeInSessionComposer||quiet))
          );
          render({quietPoll:keepComposerQuiet});
          if(nextSesTask&&!['queued','running','publishing'].includes(nextSesTask.status)&&liveTaskStreams.has(nextSesTask.id)){
            liveTaskStreams.delete(nextSesTask.id);
          }
          if(nextOfficeTask&&!['queued','running','publishing'].includes(nextOfficeTask.status)&&liveTaskStreams.has(nextOfficeTask.id)){
            liveTaskStreams.delete(nextOfficeTask.id);
          }
          if(savedFocus&&!savedFocus.el?.isConnected){
            const targetId=document.getElementById(savedFocus.id)
              ?savedFocus.id
              :(savedFocus.id==='officeComposerInput'?'sessionFollowupInput':'officeComposerInput');
            const nextEl=document.getElementById(targetId);
            if(nextEl&&!nextEl.disabled){
              if(savedFocus.val&&!nextEl.value){
                nextEl.value=savedFocus.val;
                syncComposerTextareaHeight(nextEl,{keepScrollPinned:false});
              }
              try{
                nextEl.focus({preventScroll:true});
                if(typeof savedFocus.start==='number'&&typeof savedFocus.end==='number'){
                  nextEl.setSelectionRange(savedFocus.start,savedFocus.end);
                }
              }catch{}
            }
          }
        }
      }
    }
    if(modal.open&&modal.dataset.material){
      const c=data.candidates.find(x=>x.id===modal.dataset.material);
      const action=modal.querySelector('[data-cmd=dispatch]');
      if(action&&(!c||action.dataset.key!==c.id+'@'+c.version)){
        action.disabled=true;
        const msg=modal.querySelector('.feedback');
        msg.innerHTML=c?'材料有更新。'+button('核对最新材料','materials',c.id):'这份待确认事项已更新，请返回工作台。';
      }
    }
    setConnectionState('ok', '服务在线', '本机 Veeco 后台服务心跳正常，任务调度与状态实时同步中');
  }
  catch(e){
    if(refreshPeer!==activePeerId||refreshEpoch!==peerSwitchEpoch)return;
    if(e.status===401||e.status===403){
      if(activePeerId){
        loadedStatePeer=null;
        setConnectionState('err','远端授权需检查','无法读取原电脑，请核对授权或主动切回本机');
        if(!quiet)toast('远端电脑授权需检查；未自动切换设备');

      }else{
        if(modal.open)close();
        login();
      }
    }else{
      if(activePeerId)refreshPeersOverviewInBg(true);
      const peerRec=getActivePeerRecord();
      setConnectionState('err', activePeerId?'远端同步失败':'服务断开', activePeerId?`无法连接远端电脑「${peerRec?.name||activePeerId}」，可点击顶栏切回本机`:'无法连接本机 Veeco 后台服务，请检查服务进程是否运行');
      if(!quiet)toast(e.message);
    }
  }
  finally{
    isLoading=false;
    if(_refreshPending){
      const nextForce=_refreshPendingForce;
      _refreshPending=false;
      _refreshPendingForce=false;
      refresh(true,{forceRender:nextForce});
    }
  }
}
function setConnectionState(tone,label,title){
  const tip=title||label;
  const sig=`${tone}\0${label}\0${tip}`;
  if(_lastConnLiveSig!==sig){
    _lastConnLiveSig=sig;
    _connLiveState={tone:tone||'ok',label:label||'',tip};
    if(typeof refreshSettingsQuickMenuInPlace==='function'&&document.getElementById('apSettingsQuickMenu')){
      refreshSettingsQuickMenuInPlace();
    }
  }
  const el=$('#connection');
  if(el&&el._lastConnSig!==sig){
    el._lastConnSig=sig;
    el.className='conn-status';
    el.dataset.tip=tip;
    el.dataset.tipPos='top';
    el.removeAttribute('title');
    el.innerHTML=`<i class="conn-dot is-${esc(tone)}" aria-hidden="true"></i><span>${esc(label)}</span>`;
  }
  const railEl=$('#railConnection');
  if(railEl&&railEl._lastConnSig!==sig){
    railEl._lastConnSig=sig;
    const phoneSvg=(typeof ICONS!=='undefined'&&ICONS.phone)
      ?ICONS.phone
      :'<svg class="icon icon-sm" viewBox="0 0 24 24" aria-hidden="true"><rect x="7" y="2.5" width="10" height="19" rx="2.5"/><path d="M11 18h2"/></svg>';
    const railHint=tone==='ok'?'点击连接手机端':tip;
    railEl.dataset.tip=railHint===label?label:`${label} · ${railHint}`;
    railEl.dataset.tipPos='right';
    railEl.setAttribute('aria-label',`${label}，点击连接手机端`);
    railEl.innerHTML=`${phoneSvg}<i class="conn-dot is-${esc(tone)}" aria-hidden="true"></i>`;
  }
}
const onMacLoopback=document.documentElement.dataset.localDesktop==='on'&&location.protocol==='http:'&&['127.0.0.1','localhost'].includes(location.hostname);
const _followupHintCache=new Map();
const _followupHintInflight=new Set();
const _followupHintResolved=new Set();
function formatFollowupHintPlaceholder(text,isMobile){
  const clean=String(text||'').trim();
  if(!clean)return '';
  return isMobile?clean:`${clean}  （Tab 填入）`;
}
function applyLiveFollowupHintToInputs(tid,hint){
  if(typeof document==='undefined'||!tid||!hint?.text)return;
  const text=String(hint.text||'').trim();
  const fp=String(hint.fp||'').trim();
  if(!text)return;
  const isMob=(typeof isMobileViewport==='function'&&isMobileViewport());
  const ph=formatFollowupHintPlaceholder(text,isMob);
  const sesForm=document.getElementById('sessionFollowupForm');
  if(sesForm&&String(sesForm.dataset.originTask||'')===String(tid)){
    const ta=sesForm.querySelector('#sessionFollowupInput');
    if(ta&&(!ta.dataset.tabHintFp||!fp||ta.dataset.tabHintFp===fp)){
      ta.dataset.tabSuggestion=text;
      if(fp)ta.dataset.tabHintFp=fp;
      ta.placeholder=ph;
    }
  }
  const brForm=document.getElementById('officeBriefingReplyForm');
  if(brForm&&String(brForm.dataset.taskId||'')===String(tid)&&String(brForm.dataset.taskStatus||'')==='done'){
    const ta=brForm.querySelector('#officeBriefingReplyInput');
    if(ta&&(!ta.dataset.tabHintFp||!fp||ta.dataset.tabHintFp===fp)){
      ta.dataset.tabSuggestion=text;
      if(fp)ta.dataset.tabHintFp=fp;
      ta.placeholder=formatFollowupHintPlaceholder(text,false);
    }
  }
}
function scheduleFollowupHintUpgrade(tid,fp){
  const cleanTid=String(tid||'').trim();
  const cleanFp=String(fp||'').trim();
  if(!cleanTid||!cleanFp)return;
  const cacheKey=`${cleanTid}:${cleanFp}`;
  if(_followupHintInflight.has(cacheKey)||_followupHintResolved.has(cacheKey))return;
  const cached=_followupHintCache.get(cacheKey);
  if(cached&&cached.source==='llm')return;
  _followupHintInflight.add(cacheKey);
  api('/api/task/'+encodeURIComponent(cleanTid)+'/followup-hint?wait=1').then(res=>{
    const nextHint=res&&typeof res==='object'?res.hint:null;
    if(nextHint&&nextHint.text&&(!nextHint.fp||String(nextHint.fp)===cleanFp)){
      const norm={text:String(nextHint.text).trim(),source:String(nextHint.source||'heuristic'),fp:String(nextHint.fp||cleanFp),pending:false};
      _followupHintCache.set(cacheKey,norm);
      if(_followupHintCache.size>120){
        const oldest=_followupHintCache.keys().next().value;
        if(oldest)_followupHintCache.delete(oldest);
      }
      if(sessionTaskDetail&&String(sessionTaskDetail.id||'')===cleanTid){
        sessionTaskDetail.followup_hint=norm;
      }
      if(typeof officeState!=='undefined'&&officeState?.taskDetail&&String(officeState.taskDetail.id||'')===cleanTid){
        officeState.taskDetail.followup_hint=norm;
      }
      applyLiveFollowupHintToInputs(cleanTid,norm);
    }
  }).catch(()=>{}).finally(()=>{
    _followupHintInflight.delete(cacheKey);
    _followupHintResolved.add(cacheKey);
    if(_followupHintResolved.size>240){
      const oldest=_followupHintResolved.values().next().value;
      if(oldest)_followupHintResolved.delete(oldest);
    }
  });
}
function resolveFollowupPlaceholder(taskObj,detailObj,opts={}){
  const fallback=String(opts?.defaultPlaceholder||'');
  const isMob=Boolean(opts?.isMobile);
  if(!taskObj||taskObj.status!=='done'){
    return {placeholder:fallback,suggestion:'',fp:'',source:''};
  }
  const tid=String(taskObj.id||'').trim();
  const rawHint=(detailObj&&String(detailObj.id||'')===tid)?detailObj.followup_hint:null;
  let active=null;
  if(rawHint&&typeof rawHint==='object'&&rawHint.text){
    const fp=String(rawHint.fp||'').trim();
    const cacheKey=fp?`${tid}:${fp}`:'';
    const cached=cacheKey?_followupHintCache.get(cacheKey):null;
    if(cached&&cached.source==='llm'){
      active=cached;
    }else{
      active={text:String(rawHint.text).trim(),source:String(rawHint.source||'heuristic'),fp,pending:Boolean(rawHint.pending)};
      if(cacheKey&&(!cached||active.source==='llm')){
        _followupHintCache.set(cacheKey,active);
      }
    }
    if(active.pending&&active.source!=='llm'&&fp){
      scheduleFollowupHintUpgrade(tid,fp);
    }
  }
  if(!active||!active.text){
    return {placeholder:fallback,suggestion:'',fp:'',source:''};
  }
  return {
    placeholder:formatFollowupHintPlaceholder(active.text,isMob),
    suggestion:active.text,
    fp:active.fp||'',
    source:active.source||'heuristic',
  };
}
function tryAcceptFollowupTabSuggestion(el,e){
  if(!el||!e)return false;
  if(e.key!=='Tab'||e.shiftKey||e.ctrlKey||e.metaKey||e.altKey)return false;
  if(typeof window.isImeEnter==='function'&&window.isImeEnter(e))return false;
  if(e.isComposing)return false;
  if(el.id!=='sessionFollowupInput'&&el.id!=='officeBriefingReplyInput')return false;
  if(el.disabled||el.readOnly)return false;
  if(String(el.value||'')!=='')return false;
  if(document.getElementById('apAtPopover'))return false;
  if(typeof isSlashMenuSelectable==='function'&&isSlashMenuSelectable())return false;
  const suggestion=String(el.dataset?.tabSuggestion||'').trim();
  if(!suggestion)return false;
  e.preventDefault();
  let inserted=false;
  try{
    el.focus({preventScroll:true});
    el.setSelectionRange(0,0);
    if(typeof document.execCommand==='function'){
      inserted=Boolean(document.execCommand('insertText',false,suggestion));
    }
  }catch{}
  if(!inserted||el.value!==suggestion){
    el.value=suggestion;
  }
  try{el.setSelectionRange(el.value.length,el.value.length);}catch{}
  el.dispatchEvent(new Event('input',{bubbles:true}));
  return true;
}

function login(){if(typeof closeTaskEventStream==='function')closeTaskEventStream();liveTaskStreams.clear();_followupHintCache.clear();_followupHintInflight.clear();_followupHintResolved.clear();data=null;settingsOpen=false;activeThread=null;canvasTask=null;detailId='';editingTask=null;sessionTarget=null;sessionTaskDetail=null;lastChatView=null;navHistory=[];navIdx=-1;if(typeof ctxPanelMode!=='undefined'){ctxPanelMode='home';ctxBrowserOpen=false;ctxFilePreview=null;ctxReviewState=null;ctxTasksExpanded=false;ctxFilesExpanded=false;}if(typeof detachBrowserLiveStream==='function')detachBrowserLiveStream();clearTaskIslandFlash(false);closeTaskIslandPopover();closeSettingsQuickMenu();closeOverviewPopover();closeItemMenu();closeOrgMenu();closeSessionMenu();closeMsgActionsMenu();if(typeof closeMobileOverlays==='function')closeMobileOverlays(true);document.body.classList.remove('mc-drawer-open');const dr=document.getElementById('mobileDrawerRoot');if(dr){dr.hidden=true;dr.innerHTML='';}if(typeof renderMobileTabbar==='function')renderMobileTabbar();const sm=document.getElementById('settingsModalRoot');if(sm){sm.hidden=true;sm.innerHTML='';}const tb=$('#appTitlebar');if(tb)tb.hidden=true;const sbMob=$('#sbMobileConnect');if(sbMob)sbMob.hidden=true;const cp=$('#contextSidePanel');if(cp)cp.hidden=true;$('#workspace')?.classList.remove('sidebar-collapsed','has-ctx-panel','has-ctx-file','has-ctx-browser','ctx-maximized');$('#sidebar').hidden=true;$('#mobileNav').hidden=true;const navEl=$('#nav');if(navEl)navEl.hidden=true;const refEl=$('#refresh');if(refEl)refEl.hidden=true;setConnectionState('warn', '待配对', '请使用配对码或局域网链接完成设备授权');
  if(onMacLoopback){
    setConnectionState('warn', '本机工作台', '点击重新进入本机桌面工作台');
    root.innerHTML='<section class="login"><h1>'+appUiText('在这台 Mac 上打开工作台')+'</h1>'+hint(appUiText('双击「打开电脑工作台.command」即可进入。'))+button(appUiText('重新进入'),'desktoplogin')+'</section>';return;
  }
  root.innerHTML='<form class="login mc-login" id="pair"><h1>'+appUiText('手动配对')+'</h1>'+hint(appUiText('请输入桌面上显示的配对码（15 分钟有效），或扫描局域网入口打开。'))+field(appUiText('配对码'),'code')+'<button class="primary mc-login-btn">'+appUiText('配对')+'</button><div class="error" role="alert"></div></form>';
}
const CLIENT_DEVICE_ID_KEY='veeco.clientDeviceId.v1';
function getWebClientDeviceId(){
  try{
    const existing=String(localStorage.getItem(CLIENT_DEVICE_ID_KEY)||'').trim();
    if(existing)return existing.slice(0,64);
    const rand=(typeof crypto!=='undefined'&&typeof crypto.randomUUID==='function')
      ?crypto.randomUUID().replace(/-/g,'')
      :(Date.now().toString(36)+Math.random().toString(36).slice(2,14)+Math.random().toString(36).slice(2,14));
    const next=('web_'+rand).slice(0,48);
    localStorage.setItem(CLIENT_DEVICE_ID_KEY,next);
    return next;
  }catch{return '';}
}
let _pairInflight=null;
let _pairInflightCode='';
async function pair(code){
  const clean=String(code||'').trim();
  if(_pairInflight){
    if(clean&&clean===_pairInflightCode)return _pairInflight;
    return;
  }
  _pairInflightCode=clean;
  const payload={code:clean};
  const devId=getWebClientDeviceId();
  if(devId)payload.device_id=devId;
  _pairInflight=(async()=>{await api('/api/pair',payload);await refresh();})();
  try{return await _pairInflight;}
  finally{_pairInflight=null;_pairInflightCode='';}
}
const kbProviders={local:'本地文件',feishu:'飞书文档',dingtalk:'钉钉文档',web:'外部网页/腾讯文档'};
const sourceNames={'lark-weekly':'飞书周报','lark-poll':'飞书会话',feishu:'飞书',dingtalk:'钉钉',wechat:'微信桥接',imap:'邮件',webhook:'Webhook',okr:'OKR'};
const isImSource=s=>['lark-poll','lark-weekly','feishu','dingtalk','wechat'].includes(s.kind);
function sourceCards(sources){
  return '<div class="list">'+sources.map(s=>'<article class="card">'+chips(lineName(s.line),sourceNames[s.kind]||s.kind,s.enabled?s.health:'已停用')+'<h3>'+esc(s.name)+'</h3><p>'+esc(s.scope)+'</p>'+button(s.enabled?appUiText('停用'):appUiText('启用'),'toggle',s.id)+'</article>').join('')+'</div>';
}
function kbCards(){
  const sources=scoped(data.knowledge_sources||[]);
  if(!sources.length){
    return `<div class="kb-empty-inline"><span>${appUiText('暂无知识源')}</span><small>${appUiText('点击上方「添加知识源」挂载本地文档、飞书知识库或网页参考资料，或在与 Bot 对话时直接发送文档链接接入')}</small></div>`;
  }
  const connMap={local_fs:'本地文件',public_web:'公网文档',feishu_doc:'飞书文档',dingtalk_doc:'钉钉文档',browser_session:'登录态网页',mcp_source:'MCP 源'};
  const lineBindings=data?.knowledge_bindings?.lines||{};
  return '<div class="kb-list">'+sources.map(s=>{
    const connLbl=connMap[s.connector]||kbProviders[s.provider]||s.provider;
    const isLineShared=Array.isArray(lineBindings[s.line])&&lineBindings[s.line].includes(s.id);
    const shareLbl=isLineShared?'本项目共享':'@ 引用';
    const isOk=Boolean(s.enabled)&&s.health==='已同步';
    const isWarn=Boolean(s.enabled)&&s.health&&s.health!=='已同步'&&s.health!=='待同步';
    const dotCls=isOk?'is-ok':(isWarn?'is-warn':'is-off');
    const stText=!s.enabled?'已停用':(s.health||'待同步');
    const subParts=[connLbl,lineName(s.line),stText];
    if(s.synced)subParts.push('更新于 '+time(s.synced));
    if(s.writable)subParts.push('允许回写');
    const canWrite=s.provider==='local'||s.writable;
    return `<article class="kb-source-row ${s.enabled?'':'is-disabled'}">`+
      `<div class="kb-row-main">`+
        `<div class="kb-row-title-line">`+
          `<span class="kb-status-dot ${dotCls}" title="${esc(stText)}" aria-hidden="true"></span>`+
          `<h3 class="kb-row-title">${esc(s.name)}</h3>`+
          `<span class="kb-row-meta">${esc(subParts.join(' · '))}</span>`+
        `</div>`+
        `<p class="kb-row-locator truncate" title="${esc(s.locator)}">${esc(s.locator)}</p>`+
      `</div>`+
      `<div class="kb-row-acts">`+
        `<button type="button" class="kb-mode-pill ${isLineShared?'is-shared':''}" data-cmd="kbtogglelineshare" data-key="${esc(s.id)}" title="${isLineShared?'当前项目会话与任务已共享，点击切回 @ 引用':'点击开启同项目共享（或在对话中 @ 一次自动共享）'}">${esc(shareLbl)}</button>`+
        (s.enabled?button('同步','kbrefresh',s.id,'btn-ghost btn-sm'):'')+
        button(s.enabled?appUiText('停用'):appUiText('启用'),'kbenabled',s.id,'btn-ghost btn-sm')+
        (canWrite?button(s.writable?'关闭回写':'开启回写','kbwritable',s.id,'btn-ghost btn-sm'):'')+
        button(appUiText('移除'),'kbremove',s.id,'btn-danger-ghost btn-sm')+
      `</div>`+
    `</article>`;
  }).join('')+'</div>';
}
function form(id,body,submit,opts={}){const acts=opts.compact?`<div class="modal-actions"><button type="button" class="btn-ghost" data-close-modal="1">${appUiText('取消')}</button><button type="submit" class="primary">`+esc(submit)+'</button></div>':'<button class="primary">'+esc(submit)+'</button>';return '<form id="'+id+'">'+body+acts+'</form>';}
let _connectMobileBusy=false;
async function openConnectMobileModal(){
  if(_connectMobileBusy)return;
  _connectMobileBusy=true;
  let r;
  try{r=await api('/api/device/pair',{});}
  finally{_connectMobileBusy=false;}
  const term=r.terminal||{};
  const remoteUrl=String(term.remote_url||term.tailscale_url||'').trim().replace(/\/$/,'');
  const lanUrl=String(term.lan_url||(term.lan_ip?'https://'+term.lan_ip+':8766':'')).trim().replace(/\/$/,'');
  const remoteKind=String(term.remote_kind||'');
  const isRelayRemote=remoteKind==='relay'||remoteUrl.includes('/t/');
  const isTsRemote=remoteKind==='tailscale'||remoteUrl.includes('.ts.net');
  const relayConnected=Boolean(term.relay_connected);
  const relayEnabled=Boolean(term.relay_enabled);
  const primaryWebUrl=isRelayRemote?lanUrl:(remoteUrl||lanUrl);
  const pairUrl=primaryWebUrl?(primaryWebUrl+'/#pair='+encodeURIComponent(r.code)):'';
  const appUri=String(r.app_pair_uri||'').trim();
  const isLive=Boolean(term.lan_listening&&lanUrl);
  const hasRemote=Boolean(remoteUrl);
  const lanStat=isLive
    ?`<span class="connect-stat is-ok"><i class="connect-stat-dot" aria-hidden="true"></i>${appUiText('局域网')}</span>`
    :(lanUrl
      ?'<span class="connect-stat is-warn"><i class="connect-stat-dot" aria-hidden="true"></i>' + appUiText('局域网待确认') + '</span>'
      :'<span class="connect-stat is-off"><i class="connect-stat-dot" aria-hidden="true"></i>' + appUiText('无局域网') + '</span>');
  const region=['CN','US'].includes(term.remote_region)?' · '+term.remote_region:'';
  const remoteStat=isRelayRemote
    ?(relayConnected
      ?`<span class="connect-stat is-ok"><i class="connect-stat-dot" aria-hidden="true"></i>${appUiText('云中继')}${region}</span>`
      :'<span class="connect-stat is-warn"><i class="connect-stat-dot" aria-hidden="true"></i>'+appUiText('连接中')+region+'</span>')
    :(hasRemote
      ?`<span class="connect-stat is-ok"><i class="connect-stat-dot" aria-hidden="true"></i>${isTsRemote?'Tailscale':appUiText('远程')}</span>`
      :(relayEnabled
        ?'<span class="connect-stat is-warn"><i class="connect-stat-dot" aria-hidden="true"></i>' + appUiText('云中继待连通') + '</span>'
        :'<span class="connect-stat is-off"><i class="connect-stat-dot" aria-hidden="true"></i>' + appUiText('仅局域网') + '</span>'));
  const statusBar='<div class="connect-status-bar">'
    +'<div class="connect-status-items">'+lanStat+remoteStat+'</div>'
    +'<button type="button" class="connect-link-btn" data-cmd="relaytunnelcfg">'+appUiText('中继设置')+'</button>'
    +'</div>';
  const preferAppQr=Boolean(appUri&&(isRelayRemote||!pairUrl));
  const defaultQrVal=preferAppQr?appUri:(pairUrl||appUri);
  const qrTabs=(pairUrl&&appUri)
    ?'<div class="connect-qr-tabs" role="tablist" aria-label="' + appUiText('扫码方式') + '">'
      +`<button type="button" class="connect-qr-tab${preferAppQr?' is-active':''}" data-qr-mode="app" role="tab" aria-selected="${preferAppQr?'true':'false'}">Veeco App</button>`
      +`<button type="button" class="connect-qr-tab${preferAppQr?'':' is-active'}" data-qr-mode="web" role="tab" aria-selected="${preferAppQr?'false':'true'}">${appUiText('Safari 网页')}</button>`
    +'</div>'
    :'';
  const appQrCaption=appUiText('Veeco App 扫码连接 · 15 分钟有效');
  const webQrCaption=appUiText('手机相机扫码打开 · 15 分钟有效');
  const qrHtml=defaultQrVal
    ?'<div class="qr-card">'+qrTabs+'<canvas id="mobilePairQrCanvas" class="qr-canvas" width="192" height="192" aria-label="' + appUiText('手机扫码连接二维码') + '"></canvas><span id="mobilePairQrCaption" class="qr-caption">'+(preferAppQr?appQrCaption:webQrCaption)+'</span></div>'
    :'<div class="qr-empty">'+hint(term.lan_error||appUiText('请连接 Wi-Fi 或开启云中继'))+'</div>';
  const codeRow='<div class="connect-code-bar">'
    +'<span class="connect-code-label">' + appUiText('配对码') + '</span>'
    +'<code id="mobilePairCodeVal" class="mono connect-code">'+esc(r.code)+'</code>'
    +'<button type="button" class="btn-ghost btn-sm connect-copy-btn" data-copy-val="'+esc(r.code)+'">' + appUiText('复制') + '</button>'
    +'</div>';
  const copyLinkBtn=defaultQrVal
    ?'<button id="mobileCopyLinkBtn" type="button" class="btn-ghost" data-copy-val="'+esc(defaultQrVal)+'">' + appUiText('复制链接') + '</button>'
    :'<span></span>';
  const footer='<div class="modal-actions connect-footer">'
    +copyLinkBtn
    +'<div class="connect-footer-right">'
      +`<button type="button" class="btn-ghost" data-cmd="connectmobile">${appUiText('刷新')}</button>`
      +`<button type="button" class="primary" data-close-modal="1">${appUiText('完成')}</button>`
    +'</div>'
    +'</div>';
  const readinessBar='<div id="mobileLiveReadiness" class="connect-status-bar">'
    +'<div class="connect-status-items"><span class="connect-stat is-off"><i class="connect-stat-dot" aria-hidden="true"></i>'+appUiText('外出就绪自检：检测中…')+'</span></div>'
    +'</div>';
  show(appUiText('连接手机端'),statusBar+readinessBar+qrHtml+codeRow+footer,{qr:true});
  fetch('/api/live-stage/preflight',{credentials:'same-origin'}).then(res=>res.ok?res.json():null).then(pf=>{
    const el=document.getElementById('mobileLiveReadiness');
    if(!el||!pf)return;
    const item=(ok,label)=>`<span class="connect-stat ${ok?'is-ok':'is-warn'}"><i class="connect-stat-dot" aria-hidden="true"></i>${appUiText(label)}</span>`;
    const rOk=Boolean(pf.relay&&pf.relay.live_stage);
    el.innerHTML='<div class="connect-status-items">'
      +item(Boolean(pf.screen_recording),'屏幕录制')
      +item(Boolean(pf.accessibility),'辅助功能')
      +item(Boolean(pf.keep_awake_supported),'防休眠')
      +item(rOk,rOk?'云中继 v2 就绪':'云中继待升 v2')
      +'</div>';
  }).catch(()=>{});
  const cv=document.getElementById('mobilePairQrCanvas');
  const cap=document.getElementById('mobilePairQrCaption');
  const linkBtn=document.getElementById('mobileCopyLinkBtn');
  if(cv&&defaultQrVal&&typeof window.renderQrCanvas==='function'){
    window.renderQrCanvas(cv,defaultQrVal);
  }
  document.querySelectorAll('.connect-qr-tab').forEach(btn=>{
    btn.addEventListener('click',()=>{
      const mode=btn.dataset.qrMode||'web';
      document.querySelectorAll('.connect-qr-tab').forEach(x=>{
        const act=x===btn;
        x.classList.toggle('is-active',act);
        x.setAttribute('aria-selected',act?'true':'false');
      });
      const val=mode==='app'?(appUri||pairUrl):(pairUrl||appUri);
      if(cv&&val&&typeof window.renderQrCanvas==='function')window.renderQrCanvas(cv,val);
      if(cap){
        cap.textContent=mode==='app'?appQrCaption:webQrCaption;
      }
      if(linkBtn&&val){
        linkBtn.dataset.copyVal=val;
      }
    });
  });
}
function closeHostSwitcherPopover(){
  const pop=document.getElementById('apHostSwitcherPopover');
  if(pop)pop.remove();
  const btn=document.querySelector('#appTitlebar [data-cmd="hostswitcher"]');
  if(btn)btn.setAttribute('aria-expanded','false');
}
function toggleHostSwitcherPopover(triggerEl){
  const existing=document.getElementById('apHostSwitcherPopover');
  if(existing){
    closeHostSwitcherPopover();
    return;
  }
  closeOverviewPopover();
  closeTaskIslandPopover();
  closeSessionMenu();
  const anchor=triggerEl||document.querySelector('#appTitlebar [data-cmd="hostswitcher"]');
  if(!anchor)return;
  anchor.setAttribute('aria-expanded','true');
  refreshPeersOverviewInBg(true);
  const pop=document.createElement('div');
  pop.id='apHostSwitcherPopover';
  pop.className='ap-overview-popover ap-host-switcher-pop';
  pop.setAttribute('role','dialog');
  pop.setAttribute('aria-label','切换多端电脑与待拍板');
  const selfName=esc(peersOverviewState.self?.display_name||localHostTerminal?.device_name||localHostTerminal?.hostname||'当前本机');
  const peersList=peersOverviewState.peers?.length?peersOverviewState.peers:localPeersRoster;
  const attnItems=Array.isArray(peersOverviewState.attention_items)?peersOverviewState.attention_items:[];
  const hostRowsHtml=`
    <button type="button" class="host-pop-row ${!activePeerId?'is-active':''}" data-cmd="switchpeer" data-key="">
      <span class="host-pop-dot is-ok" aria-hidden="true"></span>
      <span class="host-pop-main">
        <strong>${selfName}</strong>
        <small>本机宿主 · 全部工作线</small>
      </span>
      <span class="host-pop-tag">${!activePeerId?appUiText('当前'):appUiText('切换')}</span>
    </button>
    ${(peersList||[]).map(p=>{
      const isAct=activePeerId===p.id;
      const reach=peerReachability(p),isOnline=reach.online,dotCls=reach.dot;
      const chTxt=isOnline?(p.active_channel==='lan'?appUiText('局域网'):(p.active_channel==='relay'?appUiText('云中继'):(p.active_channel==='remote'?'Tailscale':reach.label))):reach.label+reach.lastSuccess;
      const scopeTxt=p.access_scope==='lines'?`协作线 (${(p.allowed_lines||[]).join(', ')||'受限'})`:appUiText('全部工作线');
      const latTxt=isOnline&&p.last_latency_ms?` · ${p.last_latency_ms}ms`:'';
      const runBadge=isOnline&&Number(p.running_count||0)>0?`<span class="host-pop-stat">${p.running_count} ${appUiText('运行')}</span>`:'';
      const attnBadge=isOnline&&Number(p.attention_count||0)>0?`<span class="host-pop-stat is-warn">${p.attention_count} ${appUiText('待拍板')}</span>`:'';
      return `<button type="button" class="host-pop-row ${isAct?'is-active':''}" data-cmd="switchpeer" data-key="${esc(p.id)}">
        <span class="host-pop-dot ${dotCls}" aria-hidden="true"></span>
        <span class="host-pop-main">
          <strong>${esc(p.name)}</strong>
          <small>${esc(chTxt)}${esc(latTxt)} · ${esc(scopeTxt)}</small>
        </span>
        <span class="host-pop-badges">${attnBadge}${runBadge}<span class="host-pop-tag">${isAct?appUiText('当前'):'进入'}</span></span>
      </button>`;
    }).join('')}`;
  const attnHtml=attnItems.length
    ?`<div class="host-pop-sec">跨电脑待拍板 (${attnItems.length})</div>
      <div class="host-pop-attn-list">
        ${attnItems.slice(0,6).map(it=>`<button type="button" class="host-pop-attn-item" data-cmd="peerjumpitem" data-key="${esc(it.peer_id)}:${esc(it.kind==='candidate'?'candidate':'task')}:${esc(it.id)}">
          <span class="host-pop-attn-head"><span class="host-pop-peer-chip">${esc(it.peer_name)}</span><span class="host-pop-attn-badge">${esc(it.badge||appUiText('待处理'))}</span></span>
          <strong class="truncate">${esc(it.title)}</strong>
          ${(it.question||it.reason)?`<small class="truncate">${esc(it.question||it.reason)}</small>`:''}
        </button>`).join('')}
      </div>`
    :'';
  pop.innerHTML=`
    <div class="host-pop-head">
      <span>多端电脑工作台</span>
      <button type="button" class="btn-ghost btn-sm" data-cmd="connectpeer">+ 连接电脑</button>
    </div>
    <div class="host-pop-list">${hostRowsHtml}</div>
    ${attnHtml}
    <div class="host-pop-foot">
      <button type="button" class="btn-ghost btn-sm" data-cmd="scopedpairmodal">生成跨端配对码</button>
      <button type="button" class="btn-ghost btn-sm" data-cmd="opensettings" data-key="set-sec-devices">互联与安全设置</button>
    </div>`;
  const host=document.fullscreenElement||document.body;
  host.appendChild(pop);
  setTimeout(()=>{
    const onDocClick=ev=>{
      if(!pop.isConnected){document.removeEventListener('mousedown',onDocClick,true);return;}
      if(!pop.contains(ev.target)&&!anchor.contains(ev.target)){
        closeHostSwitcherPopover();
        document.removeEventListener('mousedown',onDocClick,true);
      }
    };
    document.addEventListener('mousedown',onDocClick,true);
  },0);
}

async function openScopedPairModal(){
  closeHostSwitcherPopover();
  const localLines=(!activePeerId?data?.lines:null)||[];
  let linesForPair=localLines;
  if(activePeerId||!linesForPair.length){
    try{
      const stLocal=await api('/api/state?scope=mobile&lite=1',undefined,{localHost:true});
      linesForPair=Array.isArray(stLocal?.lines)?stLocal.lines:[];
    }catch{}
  }
  const collabLines=linesForPair.filter(l=>l&&l.id&&l.id!=='personal');
  const scopePicker=typeof richPicker==='function'
    ?richPicker({
      id:'scopedPairScopeSel',
      name:'access_scope',
      ariaLabel:'配对权限范围',
      title:'选择配对权限范围',
      options:[
        {value:'full',label:'本人设备 · 全部工作线（支持双向互配）',shortLabel:'本人设备（全部工作线）',selected:true},
        {value:'lines',label:'同事协作 · 仅授权勾选的项目工作线（隔离个人工作与宿主设置）',shortLabel:'同事协作（指定项目工作线）',disabled:!collabLines.length},
      ],
    })
    :'';
  const linesChecklist=collabLines.length
    ?`<div id="scopedPairLinesWrap" class="peer-lines-box" hidden>
        <div class="peer-lines-title">勾选允许同事访问的项目工作线（自动排除「${appUiText('个人工作')}」）</div>
        <div class="peer-lines-grid">
          ${collabLines.map((l,i)=>`<label class="peer-line-chk"><input type="checkbox" name="pair_line" value="${esc(l.id)}" ${i===0?'checked':''}><span>${esc(l.name||l.id)}</span></label>`).join('')}
        </div>
      </div>`
    :`<p id="scopedPairLinesWrap" class="hint" hidden>当前尚无非「${appUiText('个人工作')}」的项目工作线，请先新建项目工作线后再生成同事协作码。</p>`;
  const bodyHtml=`
    <div class="peer-modal-body">
      <label class="field"><span>授权模式</span>${scopePicker}</label>
      ${linesChecklist}
      <div id="scopedPairResultBox" class="peer-pair-result" hidden></div>
    </div>`;
  show('生成跨端 / 同事协作配对码',form('scopedPairGenForm',bodyHtml,'生成一次性配对码',{compact:true}),{peerModal:true});
  const box=document.getElementById('modal');
  if(box&&typeof syncAllApPickers==='function')syncAllApPickers(box);
  const scopeSel=document.getElementById('scopedPairScopeSel');
  const linesWrap=document.getElementById('scopedPairLinesWrap');
  if(scopeSel&&linesWrap){
    scopeSel.addEventListener('change',()=>{
      linesWrap.hidden=scopeSel.value!=='lines';
    });
  }
  const f=document.getElementById('scopedPairGenForm');
  if(f){
    f.addEventListener('submit',async ev=>{
      ev.preventDefault();
      ev.stopPropagation();
      if(f.dataset.busy)return;
      const sc=scopeSel?.value||'full';
      const pickedLines=Array.from(f.querySelectorAll('input[name="pair_line"]:checked')).map(x=>x.value);
      if(sc==='lines'&&!pickedLines.length){
        toast('请至少勾选 1 条项目工作线');
        return;
      }
      const btns=f.querySelectorAll('button:not([disabled])');
      f.dataset.busy='1';
      btns.forEach(b=>b.disabled=true);
      try{
        const r=await api('/api/device/pair',{
          access_scope:sc,
          allowed_lines:sc==='lines'?pickedLines:[],
          allow_reciprocal:sc==='full',
        },{localHost:true});
        const resBox=document.getElementById('scopedPairResultBox');
        if(resBox){
          resBox.hidden=false;
          resBox.innerHTML=`
            <div class="connect-code-bar">
              <span class="connect-code-label">${sc==='lines'?'同事协作配对码':'全权限配对码'}</span>
              <code class="mono connect-code">${esc(r.code)}</code>
              <button type="button" class="btn-ghost btn-sm" data-copy-val="${esc(r.code)}">复制配对码</button>
            </div>
            ${r.app_pair_uri?`<div class="connect-code-bar">
              <span class="connect-code-label">一键互联链接</span>
              <code class="mono truncate peer-uri-preview">${esc(r.app_pair_uri)}</code>
              <button type="button" class="btn-ghost btn-sm" data-copy-val="${esc(r.app_pair_uri)}">${appUiText('复制链接')}</button>
            </div>`:''}
            <p class="hint">15 分钟内单次有效。对方在 Veeco「${appUiText('连接其他电脑')}」或手机 App 中粘贴链接/配对码即可连入。</p>`;
        }
      }catch(err){
        toast(err?.message||'生成配对码失败');
      }finally{
        delete f.dataset.busy;
        btns.forEach(b=>b.disabled=false);
      }
    });
  }
}

async function openConnectPeerModal(prefillUri=''){
  closeHostSwitcherPopover();
  const DiscHtml=lanDiscoveredPeers.length
    ?`<div class="peer-disc-strip">
        <span class="field-label">局域网发现的 Veeco 电脑（点击填入地址）</span>
        <div class="peer-disc-chips">
          ${lanDiscoveredPeers.map(d=>`<button type="button" class="btn-sm btn-ghost" data-fill-peer-lan="${esc(d.lan_url)}" data-fill-peer-fp="${esc(d.cert_sha256||'')}" data-fill-peer-name="${esc(d.name||'')}">${ICONS.laptop}<span>${esc(d.name||d.lan_url)}</span></button>`).join('')}
        </div>
      </div>`
    :'';
  const bodyHtml=`
    <div class="peer-modal-body">
      ${DiscHtml}
      <label class="field">
        <span>配对链接或对端地址</span>
        <input id="peerConnectAddrInp" name="address" value="${esc(prefillUri||'')}" placeholder="${appUiText('粘贴')} veeco://pair?... 链接，或填局域网 IP / Tailscale 地址" autocomplete="off">
      </label>
      <label class="field">
        <span>一次性配对码 <small class="peer-opt-hint">已粘贴完整 veeco://pair 链接可留空</small></span>
        <input id="peerConnectCodeInp" name="code" placeholder="输入对端电脑生成的 6 位或一次性配对码" autocomplete="off">
      </label>
      <input type="hidden" id="peerConnectFpInp" name="cert_sha256" value="">
      <input type="hidden" id="peerConnectNameInp" name="name" value="">
      <label class="peer-bidir-chk">
        <input type="checkbox" name="bidirectional" checked>
        <span class="peer-bidir-copy">
          <strong>同时完成双向互配</strong>
          <small>让对方电脑也能一键切回查看本机（使用全权限配对码时自动生效）</small>
        </span>
      </label>
    </div>`;
  show(appUiText('连接其他电脑'),form('connectPeerForm',bodyHtml,'立即连接',{compact:true}),{peerModal:true});
  document.querySelectorAll('[data-fill-peer-lan]').forEach(btn=>{
    btn.addEventListener('click',()=>{
      const aInp=document.getElementById('peerConnectAddrInp');
      const fpInp=document.getElementById('peerConnectFpInp');
      const nmInp=document.getElementById('peerConnectNameInp');
      if(aInp)aInp.value=btn.dataset.fillPeerLan||'';
      if(fpInp)fpInp.value=btn.dataset.fillPeerFp||'';
      if(nmInp)nmInp.value=btn.dataset.fillPeerName||'';
      document.getElementById('peerConnectCodeInp')?.focus();
    });
  });
  const f=document.getElementById('connectPeerForm');
  if(f){
    f.addEventListener('submit',async ev=>{
      ev.preventDefault();
      ev.stopPropagation();
      const addr=String(f.elements.address?.value||'').trim();
      const code=String(f.elements.code?.value||'').trim();
      const fp=String(f.elements.cert_sha256?.value||'').trim();
      const nm=String(f.elements.name?.value||'').trim();
      const bi=Boolean(f.elements.bidirectional?.checked);
      if(!addr&&!code){
        toast('请粘贴 veeco://pair 链接或填写对端地址与配对码');
        return;
      }
      const subBtn=f.querySelector('button[type="submit"]');
      if(subBtn)subBtn.disabled=true;
      try{
        const res=await api('/api/peers/pair',{
          address:addr,
          code,
          cert_sha256:fp,
          name:nm,
          bidirectional:bi,
        },{localHost:true});
        close();
        await refreshPeersOverviewInBg(true);
        if(!activePeerId)await refresh(true);
        else render();
        toast(res?.reciprocal_paired?`已与「${res.peer?.name||'对端电脑'}」完成双向互联`:`已连接「${res.peer?.name||'对端电脑'}」`);
      }catch(err){
        toast(err?.message||'连接对端电脑失败');
      }finally{
        if(subBtn)subBtn.disabled=false;
      }
    });
  }
}

function openRenameModal(kind,id,currentTitle,modalTitle,placeholder,maxLen=180){
  show(modalTitle,form('renameform',field(appUiText('名称'),'title',currentTitle||'',false,false,placeholder||'输入新名称…'),appUiText('保存'),{compact:true}),{compact:true});
  const f=document.getElementById('renameform');
  if(f){
    f.dataset.kind=kind;
    f.dataset.id=id;
    const inp=f.elements.title;
    if(inp){
      inp.maxLength=maxLen;
      setTimeout(()=>{inp.focus();inp.select();},20);
    }
  }
}
function closeItemMenu(){
  const m=document.getElementById('apItemMenu');
  if(m)m.remove();
  document.querySelectorAll('.sb-tree-row.is-menu-open').forEach(el=>el.classList.remove('is-menu-open'));
  document.querySelectorAll('.sb-row-act[data-cmd="itemmenu"][aria-expanded="true"]').forEach(el=>el.setAttribute('aria-expanded','false'));
}
function findSidebarItem(itemKey){
  const [kind,...rest]=String(itemKey||'').split(':'),id=rest.join(':');
  if(!kind||!id)return null;
  const item=kind==='thread'
    ?(data?.agent_threads||[]).find(x=>x.id===id)
    :(kind==='candidate'
      ?(data?.candidates||[]).find(x=>x.id===id)
      :(data?.tasks||[]).find(x=>x.id===id));
  return item?{kind,id,item}:null;
}
function openItemMenu(itemKey,triggerEl){
  const existing=document.getElementById('apItemMenu');
  if(existing&&existing.dataset.itemKey===itemKey){closeItemMenu();return;}
  closeItemMenu();
  closeItemMenu();
  closeOrgMenu();
  closeSessionMenu();
  closeAutopilotMenu();
  if(typeof closeBriefingMenu==='function')closeBriefingMenu();
  if(typeof closeMsgActionsMenu==='function')closeMsgActionsMenu();
  closeAgentPlusMenu();
  closeOrgViewMenu();
  if(typeof closeOverviewPopover==='function')closeOverviewPopover();
  if(typeof closeApPicker==='function')closeApPicker();
  if(typeof hideApTooltip==='function')hideApTooltip();
  const found=findSidebarItem(itemKey);
  if(!found)return;
  const {kind,id,item}=found;
  const isArchived=Boolean(item.archived_at);
  const isPinned=Boolean(item.pinned_at);
  const isLive=kind==='task'&&['running','queued','publishing','remote'].includes(item.status);
  const archivable=kind!=='task'||['done','blocked','paused','waiting'].includes(item.status);
  const pinLabel=isPinned?appUiText('取消置顶'):(kind==='thread'?'置顶会话':(kind==='candidate'?'置顶条目':'置顶任务'));
  const renameLabel=kind==='thread'?'重命名会话':(kind==='candidate'?'重命名待确认项':'重命名任务');
  const delLabel=kind==='thread'?'删除会话':(kind==='candidate'?'删除待确认项':(isArchived?'永久删除':(isLive?'中止并删除任务':'删除任务')));
  const items=[];
  if(!isArchived){
    items.push(`<button type="button" class="ap-org-menu-item" role="menuitem" data-cmd="togglepin" data-key="${esc(kind)}:${esc(id)}">${isPinned?ICONS.pinOff:ICONS.pin}<span>${pinLabel}</span></button>`);
  }
  items.push(
    `<button type="button" class="ap-org-menu-item" role="menuitem" data-cmd="renameitem" data-key="${esc(kind)}:${esc(id)}">${ICONS.compose}<span>${renameLabel}</span></button>`,
    `<button type="button" class="ap-org-menu-item" role="menuitem" data-cmd="copyitemtitle" data-key="${esc(kind)}:${esc(id)}">${ICONS.copy}<span>复制标题</span></button>`,
  );
  if(isLive||(kind==='task'&&['blocked','waiting'].includes(item.status)&&!item.release)){
    items.push(`<button type="button" class="ap-org-menu-item is-stop" role="menuitem" data-cmd="stoptask" data-key="${esc(id)}">${ICONS.stopCircle}<span>停止此运行（保留产物）</span></button>`);
  }
  if(isArchived){
    items.push(`<button type="button" class="ap-org-menu-item" role="menuitem" data-cmd="unarchive" data-key="${esc(kind)}:${esc(id)}">${ICONS.restore}<span>恢复显示</span></button>`);
  }
  items.push(`<div class="ap-org-menu-sep" role="separator"></div>`);
  items.push(`<button type="button" class="ap-org-menu-item is-danger" role="menuitem" data-cmd="deleteitem" data-key="${esc(kind)}:${esc(id)}">${ICONS.trash}<span>${delLabel}</span></button>`);
  const menu=document.createElement('div');
  menu.id='apItemMenu';
  menu.className='ap-org-menu';
  menu.setAttribute('role','menu');
  menu.dataset.itemKey=`${kind}:${id}`;
  menu.innerHTML=items.join('');
  document.body.appendChild(menu);
  const row=triggerEl?.closest?.('.sb-tree-row');
  if(row)row.classList.add('is-menu-open');
  if(triggerEl)triggerEl.setAttribute('aria-expanded','true');
  const rect=triggerEl?zoomedRect(triggerEl):{left:200,right:226,top:160,bottom:186};
  const {w:vw,h:vh}=zoomedViewport();
  const mw=menu.offsetWidth||188,mh=menu.offsetHeight||150;
  const left=Math.max(8,Math.min(vw-mw-8,Math.round(rect.right-mw+6)));
  const top=(rect.bottom+6+mh>vh)?Math.max(8,Math.round(rect.top-mh-6)):Math.round(rect.bottom+6);
  menu.style.left=left+'px';
  menu.style.top=top+'px';
}

function closeOrgMenu(){
  const m=document.getElementById('apOrgMenu');
  if(m)m.remove();
  document.querySelectorAll('.sb-org-head.is-menu-open').forEach(el=>el.classList.remove('is-menu-open'));
}
function openOrgMenu(lineId,triggerEl){
  const targetLine=data?.lines?.find(l=>l.id===lineId);
  if(!targetLine)return;
  const existing=document.getElementById('apOrgMenu');
  if(existing&&existing.dataset.lineId===lineId){closeOrgMenu();return;}
  closeItemMenu();
  closeItemMenu();
  closeOrgMenu();
  closeSessionMenu();
  closeAutopilotMenu();
  if(typeof closeBriefingMenu==='function')closeBriefingMenu();
  if(typeof closeMsgActionsMenu==='function')closeMsgActionsMenu();
  closeAgentPlusMenu();
  closeItemMenu();
  closeOrgViewMenu();
  const ctx=targetLine.context||{};
  const dirPath=ctx.root_path||ctx.managed_root_path||'';
  const menu=document.createElement('div');
  menu.id='apOrgMenu';
  menu.className='ap-org-menu';
  menu.setAttribute('role','menu');
  menu.dataset.lineId=lineId;
  const isPersonal=lineId==='personal';
  const isPinned=Boolean(targetLine.pinned_at);
  const revealLabel=window.apliotNative?.revealInFolder?'在 Finder 中显示':'复制目录路径';
  const runningN=(data?.tasks||[]).filter(t=>!t.archived_at&&t.line===lineId&&['queued','running','waiting','remote'].includes(t.status)).length;
  menu.innerHTML=
    `<button type="button" class="ap-org-menu-item" role="menuitem" data-cmd="togglepin" data-key="line:${esc(lineId)}">${isPinned?ICONS.pinOff:ICONS.pin}<span>${isPinned?appUiText('取消置顶'):'置顶项目'}</span></button>`+
    `<button type="button" class="ap-org-menu-item" role="menuitem" data-cmd="renameorg" data-key="${esc(lineId)}">${ICONS.compose}<span>重命名项目</span></button>`+
    `<button type="button" class="ap-org-menu-item" role="menuitem" data-cmd="copyorgname" data-key="${esc(lineId)}">${ICONS.copy}<span>复制项目名称</span></button>`+
    `<button type="button" class="ap-org-menu-item" role="menuitem" data-cmd="linecfg" data-key="${esc(lineId)}">${ICONS.sliders}<span>${appUiText('项目设置')}</span></button>`+
    (dirPath?`<button type="button" class="ap-org-menu-item" role="menuitem" data-cmd="revealorgdir" data-key="${esc(lineId)}">${ICONS.folder}<span>${revealLabel}</span></button>`:'')+
    (runningN?`<button type="button" class="ap-org-menu-item is-stop" role="menuitem" data-cmd="stopline" data-key="${esc(lineId)}">${ICONS.stopCircle}<span>停止进行中任务 (${runningN})</span></button>`:'')+
    (!isPersonal?`<div class="ap-org-menu-sep" role="separator"></div><button type="button" class="ap-org-menu-item is-danger" role="menuitem" data-cmd="deleteorg" data-key="${esc(lineId)}">${ICONS.trash||ICONS.close}<span>删除项目</span></button>`:'');
  document.body.appendChild(menu);
  const head=triggerEl?.closest?.('.sb-org-head');
  if(head)head.classList.add('is-menu-open');
  const rect=triggerEl?zoomedRect(triggerEl):{left:180,right:200,top:140,bottom:164};
  const {w:vw,h:vh}=zoomedViewport();
  const mw=menu.offsetWidth||196,mh=menu.offsetHeight||160;
  const left=Math.max(8,Math.min(vw-mw-8,Math.round(rect.right-mw+6)));
  const top=(rect.bottom+6+mh>vh)?Math.max(8,Math.round(rect.top-mh-6)):Math.round(rect.bottom+6);
  menu.style.left=left+'px';
  menu.style.top=top+'px';
}

function closeOrgViewSubmenu(){
  const sub=document.getElementById('apOrgViewSubmenu');
  if(sub)sub.remove();
  document.querySelectorAll('#apOrgViewMenu .ap-org-menu-item.is-sub-open').forEach(el=>el.classList.remove('is-sub-open'));
}
function closeOrgViewMenu(){
  closeOrgViewSubmenu();
  const m=document.getElementById('apOrgViewMenu');
  if(m)m.remove();
  const btn=document.querySelector('#orgs [data-cmd="orgviewmenu"]');
  if(btn){btn.classList.remove('is-open');btn.setAttribute('aria-expanded','false');}
}
function openOrgViewSubmenu(subKey,rowEl){
  const parentMenu=document.getElementById('apOrgViewMenu');
  if(!parentMenu||!rowEl)return;
  const existing=document.getElementById('apOrgViewSubmenu');
  if(existing&&existing.dataset.subKey===subKey){return;}
  closeOrgViewSubmenu();
  rowEl.classList.add('is-sub-open');
  const sub=document.createElement('div');
  sub.id='apOrgViewSubmenu';
  sub.className='ap-org-menu ap-view-submenu';
  sub.setAttribute('role','menu');
  sub.dataset.subKey=subKey;
  const radioRow=(cmd,key,label,checked)=>`<button type="button" class="ap-org-menu-item" role="menuitemradio" aria-checked="${checked}" data-cmd="${cmd}" data-key="${esc(key)}"><span class="truncate">${esc(label)}</span><span class="ap-view-check">${checked?ICONS.check:''}</span></button>`;
  let html='';
  if(subKey==='groupBy'){
    html=[['flat','最近任务流'],['project','按项目分组']].map(([v,lbl])=>radioRow('sbviewset','groupBy:'+v,lbl,sbView.groupBy===v)).join('');
  }else if(subKey==='itemSort'){
    html=[['updated','按最近更新'],['status','按状态优先']].map(([v,lbl])=>radioRow('sbviewset','itemSort:'+v,lbl,sbView.itemSort===v)).join('');
  }else if(subKey==='projectSort'){
    html=[['default','默认顺序'],['recent','按最近活跃'],['name','按名称 A–Z']].map(([v,lbl])=>radioRow('sbviewset','projectSort:'+v,lbl,sbView.projectSort===v)).join('');
  }else if(subKey==='statusFilter'){
    html=[['all',appUiText('全部')],['attention','仅需关注'],['active','仅进行中'],['threads','仅对话会话']].map(([v,lbl])=>radioRow('sbviewset','statusFilter:'+v,lbl,sbView.statusFilter===v)).join('');
  }else if(subKey==='scope'){
    const curProj=sbView.projectFilter||'';
    const linesList=(data?.lines||[]).map(l=>radioRow('sbviewset','projectFilter:'+l.id,l.name,curProj===l.id)).join('');
    html=radioRow('sbviewset','projectFilter:',appUiText('全部项目'),!curProj)+(linesList?`<div class="ap-org-menu-sep" role="separator"></div>${linesList}`:'');
  }
  if(!html)return;
  sub.innerHTML=html;
  document.body.appendChild(sub);
  const menuRect=zoomedRect(parentMenu);
  const rowRect=zoomedRect(rowEl);
  const {w:vw,h:vh}=zoomedViewport();
  const sw=sub.offsetWidth||180,sh=sub.offsetHeight||140;
  let left=Math.round(menuRect.right+6);
  if(left+sw>vw-8)left=Math.max(8,Math.round(menuRect.left-sw-6));
  const top=Math.max(8,Math.min(vh-sh-8,Math.round(rowRect.top-5)));
  sub.style.left=left+'px';
  sub.style.top=top+'px';
}
function openOrgViewMenu(triggerEl){
  const existing=document.getElementById('apOrgViewMenu');
  if(existing){closeOrgViewMenu();return;}
  closeItemMenu();
  closeOrgMenu();
  closeSessionMenu();
  closeAutopilotMenu();
  closeMsgActionsMenu();
  closeAgentPlusMenu();
  if(typeof closeOverviewPopover==='function')closeOverviewPopover();
  if(typeof closeApPicker==='function')closeApPicker();
  if(typeof hideApTooltip==='function')hideApTooltip();
  const groupLabels={flat:appUiText('最近任务'),project:'按项目'};
  const itemSortLabels={updated:'最近更新',status:'按状态'};
  const projSortLabels={default:'默认顺序',recent:'最近活跃',name:'按名称'};
  const filterLabels={all:appUiText('全部'),attention:'需关注',active:appUiText('进行中'),threads:'仅会话'};
  const scopeLabel=sbView.projectFilter?lineName(sbView.projectFilter):appUiText('全部项目');
  const allLines=data?.lines||[];
  const anyExpanded=allLines.some(l=>!collapsedOrgs.has(l.id));
  const isFlat=sbView.groupBy==='flat';
  const resetDisabled=typeof isSbViewDefault==='function'?isSbViewDefault():!isSbViewFiltered();
  const subRow=(subKey,label,val)=>`<button type="button" class="ap-org-menu-item" role="menuitem" aria-haspopup="menu" data-cmd="sbviewsub" data-submenu="${subKey}"><span>${label}</span><span class="ap-view-menu-val"><span class="truncate">${esc(val)}</span>${ICONS.chevronRight}</span></button>`;
  const menu=document.createElement('div');
  menu.id='apOrgViewMenu';
  menu.className='ap-org-menu ap-view-menu';
  menu.setAttribute('role','menu');
  menu.innerHTML=
    subRow('groupBy','视图模式',groupLabels[sbView.groupBy]||appUiText('最近任务'))+
    subRow('itemSort','条目排序',itemSortLabels[sbView.itemSort]||'最近更新')+
    (isFlat?'':subRow('projectSort','项目排序',projSortLabels[sbView.projectSort]||'默认顺序'))+
    `<div class="ap-org-menu-sep" role="separator"></div>`+
    subRow('statusFilter','状态筛选',filterLabels[sbView.statusFilter]||appUiText('全部'))+
    subRow('scope','项目筛选',scopeLabel)+
    `<button type="button" class="ap-org-menu-item" role="menuitemcheckbox" aria-checked="${Boolean(sbView.archivedOnly)}" data-cmd="sbviewtoggle" data-key="archivedOnly"><span>仅看已归档</span><span class="ap-view-check">${sbView.archivedOnly?ICONS.check:''}</span></button>`+
    `<div class="ap-org-menu-sep" role="separator"></div>`+
    (isFlat
      ?`<button type="button" class="ap-org-menu-item" role="menuitem" data-cmd="line"><span>${appUiText('新建或导入项目')}</span></button>`
      :`<button type="button" class="ap-org-menu-item" role="menuitem" data-cmd="${anyExpanded?'sbcollapseall':'sbexpandall'}" ${!allLines.length?'disabled':''}><span>${anyExpanded?'全部折叠':'全部展开'}</span></button>`)+
    `<button type="button" class="ap-org-menu-item" role="menuitem" data-cmd="sbviewreset" ${resetDisabled?'disabled':''}><span>重置默认视图</span></button>`;
  document.body.appendChild(menu);
  const btn=triggerEl||document.querySelector('#orgs [data-cmd="orgviewmenu"]');
  if(btn){btn.classList.add('is-open');btn.setAttribute('aria-expanded','true');}
  const rect=btn?zoomedRect(btn):{left:210,right:236,top:150,bottom:176};
  const {w:vw,h:vh}=zoomedViewport();
  const mw=menu.offsetWidth||236,mh=menu.offsetHeight||280;
  const left=Math.max(8,Math.min(vw-mw-8,Math.round(rect.left)));
  const top=(rect.bottom+6+mh>vh)?Math.max(8,Math.round(rect.top-mh-6)):Math.round(rect.bottom+6);
  menu.style.left=left+'px';
  menu.style.top=top+'px';
  menu.querySelectorAll('.ap-org-menu-item').forEach(row=>{
    row.addEventListener('pointerenter',()=>{
      if(row.dataset.submenu)openOrgViewSubmenu(row.dataset.submenu,row);
      else closeOrgViewSubmenu();
    });
  });
}

function closeSessionMenu(){
  const m=document.getElementById('apSessionMenu');
  if(m)m.remove();
  const btn=document.querySelector('#appTitlebar [data-cmd="sessionmenu"]');
  if(btn){btn.classList.remove('is-active');btn.setAttribute('aria-expanded','false');}
}
function openSessionMenu(triggerEl){
  const existing=document.getElementById('apSessionMenu');
  if(existing){closeSessionMenu();return;}
  closeItemMenu();
  closeOrgMenu();
  if(typeof closeBriefingMenu==='function')closeBriefingMenu();
  if(typeof closeMsgActionsMenu==='function')closeMsgActionsMenu();
  closeAgentPlusMenu();
  closeItemMenu();
  closeOrgViewMenu();
  if(typeof closeOverviewPopover==='function')closeOverviewPopover();
  const items=[];
  if(page==='session'&&sessionTarget?.id){
    const task=(data?.tasks||[]).find(x=>x.id===sessionTarget.id);
    const cand=(data?.candidates||[]).find(x=>x.id===sessionTarget.id);
    if(task){
      const detailObj=sessionTaskDetail?.id===task.id?sessionTaskDetail:null;
      const hasDel=task.status==='done'&&Boolean(detailObj?.delivery||task.delivery);
      const isLiveTask=['running','queued','publishing','remote'].includes(task.status);
      const isPinnedTask=Boolean(task.pinned_at);
      items.push(`<button type="button" class="ap-org-menu-item" role="menuitem" data-cmd="task" data-key="${esc(task.id)}">${ICONS.external}<span>独立阅读视图</span></button>`);
      if(!task.archived_at){
        items.push(`<button type="button" class="ap-org-menu-item" role="menuitem" data-cmd="togglepin" data-key="task:${esc(task.id)}">${isPinnedTask?ICONS.pinOff:ICONS.pin}<span>${isPinnedTask?appUiText('取消置顶'):'置顶任务'}</span></button>`);
      }
      items.push(`<button type="button" class="ap-org-menu-item" role="menuitem" data-cmd="renameitem" data-key="task:${esc(task.id)}">${ICONS.compose}<span>重命名任务</span></button>`);
      items.push(`<button type="button" class="ap-org-menu-item" role="menuitem" data-cmd="schedfromsession" data-key="task:${esc(task.id)}">${ICONS.calendarCheck}<span>创建定时任务</span></button>`);
      items.push(`<button type="button" class="ap-org-menu-item" role="menuitem" data-cmd="tasksaveworkflow" data-key="${esc(task.id)}">${ICONS.branch}<span>存为自定义流程</span></button>`);
      items.push(`<button type="button" class="ap-org-menu-item" role="menuitem" data-cmd="opendebug" data-key="${esc(task.id)}">${ICONS.clock}<span>耗时诊断 (Debug)</span></button>`);
      if(task.status!=='done'){
        if(['blocked','waiting'].includes(task.status)&&!task.release){
          items.push(`<button type="button" class="ap-org-menu-item is-stop" role="menuitem" data-cmd="stoptask" data-key="${esc(task.id)}">${ICONS.stopCircle}<span>停止此运行（保留产物）</span></button>`);
        }
        if(!task.release){
          items.push(`<button type="button" class="ap-org-menu-item" role="menuitem" data-cmd="wait" data-key="">${ICONS.clock}<span>等待或复查</span></button>`);
        }
        if(data?.notes?.length){
          items.push(`<button type="button" class="ap-org-menu-item" role="menuitem" data-cmd="reference" data-key="">${ICONS.book}<span>引用知识</span></button>`);
        }
        if(detailObj?.release?.state==='checking'&&['blocked','paused','waiting'].includes(task.status)){
          items.push(`<button type="button" class="ap-org-menu-item" role="menuitem" data-cmd="resume" data-key="">${ICONS.play}<span>重新核对回执</span></button>`);
        }
      }
      if(hasDel){
        items.push(`<button type="button" class="ap-org-menu-item" role="menuitem" data-cmd="sessiontrace" data-key="${esc(task.id)}">${ICONS.clock}<span>查看执行过程与依据校验</span></button>`);
        items.push(`<button type="button" class="ap-org-menu-item" role="menuitem" data-cmd="copy" data-key="${esc(task.id)}">${ICONS.copy}<span>复制正文</span></button>`);
        items.push(`<button type="button" class="ap-org-menu-item" role="menuitem" data-cmd="download" data-key="">${ICONS.download}<span>${appUiText('下载')} .md</span></button>`);
      }
      if(task.archived_at){
        items.push(`<button type="button" class="ap-org-menu-item" role="menuitem" data-cmd="unarchive" data-key="task:${esc(task.id)}">${ICONS.restore}<span>恢复显示</span></button>`);
      }else if(['done','blocked','paused','waiting'].includes(task.status)){
        items.push(`<button type="button" class="ap-org-menu-item" role="menuitem" data-cmd="archive" data-key="task:${esc(task.id)}">${ICONS.archive}<span>归档任务</span></button>`);
      }
      items.push(`<button type="button" class="ap-org-menu-item is-danger" role="menuitem" data-cmd="deleteitem" data-key="task:${esc(task.id)}">${ICONS.trash}<span>${isLiveTask?'中止并删除任务':'删除任务'}</span></button>`);
    }else if(cand){
      const isPinnedCand=Boolean(cand.pinned_at);
      items.push(`<button type="button" class="ap-org-menu-item" role="menuitem" data-cmd="page" data-key="today">${ICONS.inbox}<span>我的待办</span></button>`);
      if(!cand.archived_at){
        items.push(`<button type="button" class="ap-org-menu-item" role="menuitem" data-cmd="togglepin" data-key="candidate:${esc(cand.id)}">${isPinnedCand?ICONS.pinOff:ICONS.pin}<span>${isPinnedCand?appUiText('取消置顶'):'置顶条目'}</span></button>`);
      }
      items.push(`<button type="button" class="ap-org-menu-item" role="menuitem" data-cmd="renameitem" data-key="candidate:${esc(cand.id)}">${ICONS.compose}<span>重命名待确认项</span></button>`);
      if(cand.archived_at){
        items.push(`<button type="button" class="ap-org-menu-item" role="menuitem" data-cmd="unarchive" data-key="candidate:${esc(cand.id)}">${ICONS.restore}<span>恢复显示</span></button>`);
      }else{
        items.push(`<button type="button" class="ap-org-menu-item" role="menuitem" data-cmd="archive" data-key="candidate:${esc(cand.id)}">${ICONS.archive}<span>归档候选</span></button>`);
      }
      items.push(`<button type="button" class="ap-org-menu-item is-danger" role="menuitem" data-cmd="deleteitem" data-key="candidate:${esc(cand.id)}">${ICONS.trash}<span>删除待确认项</span></button>`);
    }
  }else if(page==='agent'){
    items.push(`<button type="button" class="ap-org-menu-item" role="menuitem" data-cmd="new" data-key="">${ICONS.plus}<span>新建表单交办</span></button>`);
    if(activeThread?.id&&!activeThread.isDraft){
      const isPinnedThread=Boolean(activeThread.pinned_at||(data?.agent_threads||[]).find(x=>x.id===activeThread.id)?.pinned_at);
      if(!activeThread.archived_at){
        items.push(`<button type="button" class="ap-org-menu-item" role="menuitem" data-cmd="togglepin" data-key="thread:${esc(activeThread.id)}">${isPinnedThread?ICONS.pinOff:ICONS.pin}<span>${isPinnedThread?appUiText('取消置顶'):'置顶会话'}</span></button>`);
      }
      items.push(`<button type="button" class="ap-org-menu-item" role="menuitem" data-cmd="renameitem" data-key="thread:${esc(activeThread.id)}">${ICONS.compose}<span>重命名会话</span></button>`);
      items.push(`<button type="button" class="ap-org-menu-item" role="menuitem" data-cmd="schedfromsession" data-key="thread:${esc(activeThread.id)}">${ICONS.calendarCheck}<span>创建定时任务</span></button>`);
      if(activeThread.archived_at){
        items.push(`<button type="button" class="ap-org-menu-item" role="menuitem" data-cmd="unarchive" data-key="thread:${esc(activeThread.id)}">${ICONS.restore}<span>恢复显示</span></button>`);
      }else{
        items.push(`<button type="button" class="ap-org-menu-item" role="menuitem" data-cmd="archive" data-key="thread:${esc(activeThread.id)}">${ICONS.archive}<span>归档会话</span></button>`);
      }
      items.push(`<button type="button" class="ap-org-menu-item is-danger" role="menuitem" data-cmd="deleteitem" data-key="thread:${esc(activeThread.id)}">${ICONS.trash}<span>删除会话</span></button>`);
    }
  }
  items.push(`<div class="ap-org-menu-sep" role="separator"></div>`);
  items.push(`<button type="button" class="ap-org-menu-item" role="menuitem" data-cmd="opendebug" data-key="">${ICONS.cpu}<span>开发者调试面板 (⌘⇧D)</span></button>`);
  items.push(`<button type="button" class="ap-org-menu-item" role="menuitem" data-cmd="opensettings" data-key="set-sec-appearance">${ICONS.palette}<span>外观与阅读皮肤…</span></button>`);
  const menu=document.createElement('div');
  menu.id='apSessionMenu';
  menu.className='ap-org-menu';
  menu.setAttribute('role','menu');
  menu.innerHTML=items.join('');
  document.body.appendChild(menu);
  const btn=triggerEl||document.querySelector('#appTitlebar [data-cmd="sessionmenu"]');
  if(btn){btn.classList.add('is-active');btn.setAttribute('aria-expanded','true');}
  const rect=btn?zoomedRect(btn):{left:960,right:990,top:6,bottom:36};
  const {w:vw,h:vh}=zoomedViewport();
  const mw=menu.offsetWidth||196,mh=menu.offsetHeight||180;
  const left=Math.max(8,Math.min(vw-mw-8,Math.round(rect.right-mw)));
  const top=(rect.bottom+6+mh>vh)?Math.max(8,Math.round(rect.top-mh-6)):Math.round(rect.bottom+6);
  menu.style.left=left+'px';
  menu.style.top=top+'px';
}

function closeAutopilotMenu(){
  const m=document.getElementById('apAutopilotMenu');
  if(m)m.remove();
  document.querySelectorAll('[data-cmd="autopilotmenu"]').forEach(b=>{b.classList.remove('is-active');b.setAttribute('aria-expanded','false');});
}
function openAutopilotMenu(triggerEl){
  const existing=document.getElementById('apAutopilotMenu');
  if(existing){closeAutopilotMenu();return;}
  closeAutopilotMenu();
  closeSessionMenu();
  closeItemMenu();
  closeOrgMenu();
  closeBriefingMenu();
  if(typeof closeMsgActionsMenu==='function')closeMsgActionsMenu();
  const mode=String(data?.workflow_hub?.autopilot_mode||data?.autopilot_digest?.autopilot_mode||'checkpoint')==='full_auto'?'full_auto':'checkpoint';
  const shieldOk='<svg class="icon icon-sm" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 3l7 3v5c0 4.5-3 8.3-7 9.8-4-1.5-7-5.3-7-9.8V6l7-3z"/><path d="M9.5 12.2l1.8 1.8 3.6-3.8"/></svg>';
  const shieldWarn='<svg class="icon icon-sm" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 3l7 3v5c0 4.5-3 8.3-7 9.8-4-1.5-7-5.3-7-9.8V6l7-3z"/><path d="M12 8.5v4.2"/><circle cx="12" cy="15.8" r="0.8" fill="currentColor" stroke="none"/></svg>';
  const chk='<svg class="icon icon-sm" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 12.5l4.5 4.5L19 7.5"/></svg>';
  const opts=[
    {id:'checkpoint',label:'关键点确认',desc:'常规收集、拆解、执行与自检自动推进，仅在方向拍板、高风险操作或异常时问我',tone:'default',icon:shieldOk},
    {id:'full_auto',label:'全自动托管',desc:'已授权范围内端到端自动推进并发布，仅在阻塞卡点或最终结案时提醒',tone:'warn',icon:shieldWarn},
  ];
  const menu=document.createElement('div');
  menu.id='apAutopilotMenu';
  menu.className='ap-autopilot-menu';
  menu.setAttribute('role','menu');
  menu.setAttribute('aria-label','切换自动推进模式');
  menu.innerHTML=opts.map(o=>{
    const act=mode===o.id;
    return `<button type="button" role="menuitemradio" aria-checked="${act?'true':'false'}" class="ap-autopilot-opt is-tone-${o.tone} ${act?'is-active':''}" data-cmd="autopilotmode" data-key="${o.id}">
      <span class="ap-autopilot-ico">${o.icon}</span>
      <span class="ap-autopilot-copy"><strong>${esc(o.label)}</strong><small>${esc(o.desc)}</small></span>
      <span class="ap-autopilot-check" aria-hidden="true">${act?chk:''}</span>
    </button>`;
  }).join('');
  document.body.appendChild(menu);
  const btn=triggerEl||document.querySelector('[data-cmd="autopilotmenu"]');
  if(btn){btn.classList.add('is-active');btn.setAttribute('aria-expanded','true');}
  const rect=btn?zoomedRect(btn):{left:120,right:240,top:60,bottom:92};
  const {w:vw,h:vh}=zoomedViewport();
  const mw=menu.offsetWidth||360,mh=menu.offsetHeight||156;
  const left=Math.max(8,Math.min(vw-mw-8,Math.round(rect.left)));
  const top=(rect.bottom+6+mh>vh)?Math.max(8,Math.round(rect.top-mh-6)):Math.round(rect.bottom+6);
  menu.style.left=left+'px';
  menu.style.top=top+'px';
}

function closeBriefingMenu(){
  const m=document.getElementById('apBriefingMenu');
  if(m)m.remove();
  const btn=document.querySelector('#officeBriefingBubble [data-cmd="briefingmenu"]');
  if(btn){btn.classList.remove('is-active');btn.setAttribute('aria-expanded','false');}
}
function openBriefingMenu(taskId,triggerEl){
  const t=(data?.tasks||[]).find(x=>x.id===taskId);
  if(!t)return;
  const existing=document.getElementById('apBriefingMenu');
  if(existing&&existing.dataset.taskId===taskId){closeBriefingMenu();return;}
  closeBriefingMenu();
  closeItemMenu();
  closeOrgMenu();
  closeSessionMenu();
  closeAutopilotMenu();
  if(typeof closeMsgActionsMenu==='function')closeMsgActionsMenu();
  closeAgentPlusMenu();
  closeOrgViewMenu();
  if(typeof closeOverviewPopover==='function')closeOverviewPopover();
  const avail=engineAvailability();
  const eng=typeof resolveTaskEngine==='function'?resolveTaskEngine(t,avail):'auto';
  const canArch=['done','blocked','paused','waiting'].includes(t.status);
  const isLiveTask=['running','queued','publishing','remote'].includes(t.status);
  const items=[];
  if(t.status==='done'){
    items.push(`<button type="button" class="ap-org-menu-item" role="menuitem" data-cmd="copy" data-key="${esc(t.id)}">${ICONS.copy}<span>复制正文</span></button>`);
    items.push(`<button type="button" class="ap-org-menu-item" role="menuitem" data-cmd="officetaskaction" data-key="feedback:${esc(t.id)}">${ICONS.feedback}<span>记反馈</span></button>`);
  }
  items.push(`<button type="button" class="ap-org-menu-item" role="menuitem" data-cmd="uploadartifact" data-key="${esc(t.id)}">${ICONS.folder}<span>上传文件到本任务目录</span></button>`);
  if(['antigravity','codex','claude','deepseek'].includes(eng)){
    items.push(`<button type="button" class="ap-org-menu-item" role="menuitem" data-cmd="browserpool" data-key="${esc(eng)}">${ICONS.laptop}<span>专属浏览器实时接管</span></button>`);
  }
  if(['blocked','waiting'].includes(t.status)&&!t.release){
    items.push(`<button type="button" class="ap-org-menu-item is-stop" role="menuitem" data-cmd="stoptask" data-key="${esc(t.id)}">${ICONS.stopCircle}<span>停止此运行（保留产物）</span></button>`);
  }
  if(canArch){
    items.push(`<button type="button" class="ap-org-menu-item" role="menuitem" data-cmd="archive" data-key="task:${esc(t.id)}">${ICONS.archive}<span>归档任务</span></button>`);
  }
  items.push(`<div class="ap-org-menu-sep" role="separator"></div>`);
  items.push(`<button type="button" class="ap-org-menu-item is-danger" role="menuitem" data-cmd="deleteitem" data-key="task:${esc(t.id)}">${ICONS.trash}<span>${isLiveTask?'中止并删除任务':'删除任务'}</span></button>`);
  const isDarkMenu=document.documentElement.getAttribute('data-theme')==='dark'||Boolean(triggerEl?.closest?.('.skin-codex,.theme-atc,.office-page.is-fullscreen'));
  const menu=document.createElement('div');
  menu.id='apBriefingMenu';
  menu.className='ap-org-menu'+(isDarkMenu?' is-dark':'');
  menu.setAttribute('role','menu');
  menu.dataset.taskId=taskId;
  menu.innerHTML=items.join('');
  document.body.appendChild(menu);
  const btn=triggerEl||document.querySelector('#officeBriefingBubble [data-cmd="briefingmenu"]');
  if(btn){btn.classList.add('is-active');btn.setAttribute('aria-expanded','true');}
  const rect=btn?zoomedRect(btn):{left:900,right:932,top:72,bottom:102};
  const {w:vw,h:vh}=zoomedViewport();
  const mw=menu.offsetWidth||210,mh=menu.offsetHeight||200;
  const left=Math.max(8,Math.min(vw-mw-8,Math.round(rect.right-mw)));
  const top=(rect.bottom+6+mh>vh)?Math.max(8,Math.round(rect.top-mh-6)):Math.round(rect.bottom+6);
  menu.style.left=left+'px';
  menu.style.top=top+'px';
}

let _msgMenuScrollCleanup=null;
function closeMsgActionsMenu(){
  if(_msgMenuScrollCleanup){_msgMenuScrollCleanup();_msgMenuScrollCleanup=null;}
  const m=document.getElementById('apMsgActionsMenu');
  if(m)m.remove();
  document.querySelectorAll('[data-cmd="msgmoremenu"]').forEach(btn=>{
    btn.classList.remove('is-active');
    btn.setAttribute('aria-expanded','false');
  });
}
function openMsgActionsMenu(rawKey,triggerEl){
  const parts=String(rawKey||'').split(':');
  const taskId=String(parts[0]||sessionTarget?.id||'').trim();
  const roundNo=Math.max(1,Number(parts[1]||1)||1);
  if(!taskId)return;
  const menuKey=`${taskId}:${roundNo}`;
  const existing=document.getElementById('apMsgActionsMenu');
  if(existing&&existing.dataset.menuKey===menuKey){closeMsgActionsMenu();return;}
  closeMsgActionsMenu();
  closeItemMenu();
  closeOrgMenu();
  closeSessionMenu();
  closeAutopilotMenu();
  closeBriefingMenu();
  closeAgentPlusMenu();
  closeOrgViewMenu();
  if(typeof closeOverviewPopover==='function')closeOverviewPopover();
  if(typeof closeApPicker==='function')closeApPicker();
  if(typeof hideApActionTooltip==='function')hideApActionTooltip();
  if(typeof hideApTooltip==='function')hideApTooltip();
  const detailObj=sessionTaskDetail?.id===taskId?sessionTaskDetail:null;
  const taskObj=(data?.tasks||[]).find(x=>x.id===taskId)||detailObj;
  const hasTrace=Boolean(detailObj?.delivery||taskObj?.delivery||(detailObj?.steps||[]).length||(detailObj?.events||[]).length);
  const items=[
    `<button type="button" class="ap-org-menu-item" role="menuitem" data-cmd="forkturn" data-key="${esc(taskId)}:${roundNo}">${ICONS.fork}<span>从此节点开新分支</span></button>`,
    `<button type="button" class="ap-org-menu-item" role="menuitem" data-cmd="download" data-key="${esc(taskId)}">${ICONS.download}<span>${appUiText('下载')} .md</span></button>`,
    ...(hasTrace?[`<button type="button" class="ap-org-menu-item" role="menuitem" data-cmd="sessiontrace" data-key="${esc(taskId)}">${ICONS.clock}<span>执行过程与依据校验</span></button>`]:[]),
    `<button type="button" class="ap-org-menu-item" role="menuitem" data-cmd="uploadartifact" data-key="${esc(taskId)}">${ICONS.folder}<span>上传文件到任务目录</span></button>`,
    `<button type="button" class="ap-org-menu-item" role="menuitem" data-cmd="schedfromsession" data-key="task:${esc(taskId)}">${ICONS.calendarCheck}<span>关联定时任务</span></button>`,
  ];
  const isDarkMenu=document.documentElement.getAttribute('data-theme')==='dark'||Boolean(triggerEl?.closest?.('.skin-codex'));
  const menu=document.createElement('div');
  menu.id='apMsgActionsMenu';
  menu.className='ap-org-menu ap-msg-actions-menu'+(isDarkMenu?' is-dark':'');
  menu.setAttribute('role','menu');
  menu.dataset.menuKey=menuKey;
  menu.innerHTML=items.join('');
  document.body.appendChild(menu);
  const btn=triggerEl||document.querySelector(`.session-msg-actions [data-cmd="msgmoremenu"][data-key="${CSS.escape(menuKey)}"]`);
  if(btn){btn.classList.add('is-active');btn.setAttribute('aria-expanded','true');}
  const rect=btn?zoomedRect(btn):{left:220,right:242,top:520,bottom:542};
  const {w:vw,h:vh}=zoomedViewport();
  const mw=menu.offsetWidth||204,mh=menu.offsetHeight||168;
  const left=Math.max(8,Math.min(vw-mw-8,Math.round(rect.left-6)));
  const top=(rect.bottom+6+mh<=vh-8)?Math.round(rect.bottom+6):Math.max(8,Math.round(rect.top-mh-6));
  menu.style.left=left+'px';
  menu.style.top=top+'px';
  const scrollEl=btn?.closest?.('.session-scroll');
  if(scrollEl){
    const onScroll=()=>closeMsgActionsMenu();
    scrollEl.addEventListener('scroll',onScroll,{passive:true,once:true});
    _msgMenuScrollCleanup=()=>scrollEl.removeEventListener('scroll',onScroll);
  }
}

function closeAgentPlusMenu(){
  const m=document.getElementById('apAgentPlusMenu');
  if(m)m.remove();
  document.querySelectorAll('[data-cmd="agentplus"],[data-cmd="composerctx"]').forEach(btn=>{
    btn.classList.remove('is-active');
    btn.setAttribute('aria-expanded','false');
  });
}

function _composerScopeMeta(scope){
  const s=String(scope||'agent').trim()||'agent';
  if(s==='followup'){
    const f=document.getElementById('sessionFollowupForm');
    const tid=f?.dataset?.originTask||sessionTarget?.id||'';
    const task=data?.tasks?.find(x=>x.id===tid);
    return {scope:'followup',inputId:'sessionFollowupInput',fileId:'sessionFollowupFile',taskId:tid,line:f?.dataset?.originLine||task?.line||line||defaultFallbackLine()};
  }
  if(s==='supplement'){
    const f=document.getElementById('officeComposerForm');
    const tid=f?.dataset?.taskId||sessionTarget?.id||'';
    const task=data?.tasks?.find(x=>x.id===tid);
    return {scope:'supplement',inputId:'officeComposerInput',fileId:'sessionSupplementFile',taskId:tid,line:f?.dataset?.taskLine||task?.line||line||defaultFallbackLine()};
  }
  if(s==='omni'){
    const lid=typeof activeOmniLine==='function'?activeOmniLine():(line||defaultFallbackLine());
    return {scope:'omni',inputId:'officeOmniInput',fileId:'officeOmniFile',taskId:'',line:lid};
  }
  if(s==='briefing'){
    const f=document.getElementById('officeBriefingReplyForm');
    const tid=f?.dataset?.taskId||(typeof officeState!=='undefined'?officeState.briefingTaskId:'')||'';
    const task=data?.tasks?.find(x=>x.id===tid);
    return {scope:'briefing',inputId:'officeBriefingReplyInput',fileId:'officeBriefingFile',taskId:tid,line:f?.dataset?.taskLine||task?.line||line||defaultFallbackLine()};
  }
  const explicit=(page==='bot'||page==='today')
    ?_botComposerUploadLine()
    :((activeThread?.line!==undefined&&activeThread?.line!==null)?String(activeThread.line):String(line||''));
  const scopeKey=String(document.getElementById('agentInput')?.dataset?.draftScope||(typeof resolveActiveAgentDraftScope==='function'?resolveActiveAgentDraftScope():'')).trim();
  return {scope:'agent',inputId:'agentInput',fileId:'agentImageFile',taskId:'',scopeKey,line:explicit||defaultFallbackLine()};
}

function _isAttachableBrowserUrl(rawUrl){
  const u=String(rawUrl||'').trim();
  if(!u||!/^https?:\/\//i.test(u))return false;
  if(/^https?:\/\/(?:127\.0\.0\.1|localhost)(?::\d+)?\/?(?:$|[?#])/i.test(u))return false;
  return true;
}

function _activeBrowserPageInfoSync(){
  const natState=(typeof _apLiveNativeState!=='undefined'&&_apLiveNativeState&&Array.isArray(_apLiveNativeState.tabs)&&_apLiveNativeState.tabs.length)
    ?_apLiveNativeState
    :(typeof window!=='undefined'&&window._apLiveNativeState&&Array.isArray(window._apLiveNativeState.tabs)?window._apLiveNativeState:null);
  if(natState){
    const act=natState.tabs.find(t=>t&&t.id===natState.activeTabId)||natState.tabs[0];
    if(act&&_isAttachableBrowserUrl(act.url)){
      let host='';
      try{host=new URL(act.url).hostname.replace(/^www\./,'');}catch{}
      return {url:act.url,title:String(act.title||host||act.url).trim(),host,slot:'__native__'};
    }
  }
  const slots=Array.isArray(data?.browser_pool?.slots)?data.browser_pool.slots:[];
  for(const sl of slots){
    if(!sl||!sl.running)continue;
    const tabs=Array.isArray(sl.tabs)?sl.tabs:[];
    const act=tabs.find(t=>t&&t.active&&_isAttachableBrowserUrl(t.url))||tabs.find(t=>t&&_isAttachableBrowserUrl(t.url));
    if(act){
      let host='';
      try{host=new URL(act.url).hostname.replace(/^www\./,'');}catch{}
      return {url:act.url,title:String(act.title||host||act.url).trim(),host,slot:sl.slot||'shared'};
    }
  }
  return null;
}

async function _activeBrowserPageInfo(){
  const syncHit=_activeBrowserPageInfoSync();
  if(syncHit)return syncHit;
  if(typeof window!=='undefined'&&window.apliotNative?.isNative&&typeof window.apliotNative.browserState==='function'){
    try{
      const st=await window.apliotNative.browserState();
      const tabs=Array.isArray(st?.tabs)?st.tabs:[];
      const act=tabs.find(t=>t&&t.id===st.activeTabId)||tabs[0];
      if(act&&_isAttachableBrowserUrl(act.url)){
        let host='';
        try{host=new URL(act.url).hostname.replace(/^www\./,'');}catch{}
        return {url:act.url,title:String(act.title||host||act.url).trim(),host,slot:'__native__'};
      }
    }catch{}
  }
  return null;
}

function _attachFolderContext(scope,rawPath){
  const clean=String(rawPath||'').trim();
  if(!clean)return false;
  const meta=_composerScopeMeta(scope);
  const parts=clean.replace(/[\\/]+$/,'').split(/[\\/]/).filter(Boolean);
  const label=parts[parts.length-1]||clean;
  if(typeof attachFolderItemsToComposer==='function'){
    attachFolderItemsToComposer(meta.scope,[{path:clean,name:label}],{taskId:meta.taskId,scopeKey:meta.scopeKey||'',focusId:meta.inputId});
    return true;
  }
  if(typeof addComposerCtxItem==='function'){
    const added=addComposerCtxItem(meta.scope,{kind:'folder',label,path:clean},meta.scopeKey||meta.taskId);
    render();
    document.getElementById(meta.inputId)?.focus({preventScroll:true});
    toast(added?`已添加文件夹：${label}`:`文件夹已在上下文中：${label}`);
    return true;
  }
  return false;
}

function _openWebFolderContextModal(scope){
  const meta=_composerScopeMeta(scope);
  const candidates=[];
  const seen=new Set();
  for(const l of (data?.lines||[])){
    const rp=String(l?.context?.root_path||l?.context?.managed_root_path||'').trim();
    if(rp&&!seen.has(rp)){
      seen.add(rp);
      candidates.push({name:l.name||l.id,path:rp,active:l.id===meta.line});
    }
  }
  const listHtml=candidates.length
    ?`<div class="ctx-folder-quick">
        <div class="ctx-folder-quick-head">已绑定的项目目录</div>
        <div class="ctx-folder-quick-list">
          ${candidates.map(c=>`<button type="button" class="ctx-folder-pick-row ${c.active?'is-cur':''}" data-cmd="ctxpickfolderpath" data-key="${esc(meta.scope)}::${esc(c.path)}">${ICONS.folder}<span class="ctx-folder-pick-main"><strong class="truncate">${esc(c.name)}</strong><small class="mono truncate">${esc(c.path)}</small></span></button>`).join('')}
        </div>
      </div>`
    :'';
  show('添加文件夹上下文',`
    <form id="ctxFolderPickForm" data-ctx-scope="${esc(meta.scope)}" class="ctx-folder-form">
      ${listHtml}
      <label>本地文件夹路径
        <input id="ctxFolderPathInput" name="folder_path" placeholder="/Users/.../my-project" autocomplete="off" required autofocus>
      </label>
      <div class="hint">提交消息时会随上下文附带该目录路径，供执行 Agent 直接读取分析。</div>
      <div class="form-foot">
        <button type="button" class="btn-ghost" data-cmd="closemodal">${appUiText('取消')}</button>
        <button type="submit" class="primary">添加目录</button>
      </div>
    </form>
  `,{compact:true});
}

async function _handleComposerCtxAction(scope,action){
  const meta=_composerScopeMeta(scope);
  closeAgentPlusMenu();
  if(meta.scope==='omni'){
    document.getElementById('officeOmniDock')?.classList.add('is-focused');
  }
  if(action==='files'){
    const inp=document.getElementById(meta.fileId);
    if(inp){inp.value='';inp.click();}
    return;
  }
  if(action==='folder'){
    if(typeof window!=='undefined'&&window.apliotNative?.isNative&&window.apliotNative?.capabilities?.pickDirectory&&typeof window.apliotNative.pickDirectory==='function'){
      try{
        const res=await window.apliotNative.pickDirectory('选择要添加的文件夹');
        if(res&&res.ok&&res.path){
          _attachFolderContext(meta.scope,res.path);
        }
      }catch(err){
        toast(err?.message||'打开目录选择器失败');
      }
      return;
    }
    _openWebFolderContextModal(meta.scope);
    return;
  }
  if(action==='mentions'){
    const el=document.getElementById(meta.inputId);
    if(el&&typeof window.openComposerAtMention==='function'){
      window.openComposerAtMention(el);
    }else if(el){
      el.focus({preventScroll:true});
    }
    return;
  }
  if(action==='actions'){
    const el=document.getElementById(meta.inputId);
    if(!el)return;
    el.focus({preventScroll:true});
    const val=String(el.value||'');
    const pos=typeof el.selectionStart==='number'?el.selectionStart:val.length;
    const before=val.slice(0,pos);
    const after=val.slice(pos);
    if(!before.trim()){
      el.value='/'+after;
      try{el.setSelectionRange(1,1);}catch{}
    }else{
      const needSpace=!/[\s(（\[【]$/.test(before);
      const ins=needSpace?' /':'/';
      el.value=before+ins+after;
      const np=pos+ins.length;
      try{el.setSelectionRange(np,np);}catch{}
    }
    el.dispatchEvent(new Event('input',{bubbles:true}));
    if(!document.getElementById('apSlashPopover')&&el.value.trim()){
      const cur=String(el.value||'');
      if(!cur.startsWith('/')){
        el.value='/'+cur;
        try{el.setSelectionRange(1,1);}catch{}
        el.dispatchEvent(new Event('input',{bubbles:true}));
      }
    }
    return;
  }
  if(action==='browser'){
    const activePage=await _activeBrowserPageInfo();
    if(activePage&&typeof addComposerCtxItem==='function'){
      const added=addComposerCtxItem(meta.scope,{
        kind:'browser',
        label:activePage.title||activePage.host||activePage.url,
        url:activePage.url,
        title:activePage.title,
        host:activePage.host,
      },meta.scopeKey||meta.taskId);
      render();
      document.getElementById(meta.inputId)?.focus({preventScroll:true});
      toast(added?`已附带当前浏览器页面：${activePage.title||activePage.host}`:'该浏览器页面已在上下文中');
      return;
    }
    if(typeof openBrowserLive==='function'){
      await openBrowserLive('');
      toast('已打开 Veeco 浏览器，打开页面后可再次点 + 附带当前页');
    }else if(typeof openBrowserLiveModal==='function'){
      await openBrowserLiveModal('antigravity');
    }else{
      toast('浏览器面板当前不可用');
    }
  }
}

function openAgentPlusMenu(triggerEl,scope='agent'){
  const cleanScope=String(scope||'agent').trim()||'agent';
  const existing=document.getElementById('apAgentPlusMenu');
  if(existing&&existing.dataset.scope===cleanScope){closeAgentPlusMenu();return;}
  closeAgentPlusMenu();
  closeItemMenu();
  closeOrgMenu();
  closeSessionMenu();
  closeAutopilotMenu();
  closeBriefingMenu();
  if(typeof closeMsgActionsMenu==='function')closeMsgActionsMenu();
  if(typeof closeOverviewPopover==='function')closeOverviewPopover();
  if(typeof closeApPicker==='function')closeApPicker();
  if(typeof hideApTooltip==='function')hideApTooltip();
  if(cleanScope==='omni'){
    document.getElementById('officeOmniDock')?.classList.add('is-focused');
  }
  const activeBrowser=_activeBrowserPageInfoSync();
  const browserBadge=activeBrowser?'当前页':appUiText('打开');
  const items=[];
  const isBotPlus=(page==='bot'||page==='today')&&cleanScope==='agent';
  const isMobPlus=typeof isMobileViewport==='function'&&isMobileViewport();
  if(isBotPlus){
    if(isMobPlus){
      items.push(`<button type="button" class="ap-org-menu-item ap-ctx-item" role="menuitem" data-cmd="mpickmedia" data-key="camera">${ICONS.camera}<span>拍照与录像</span></button>`);
    }
    const goalComposer=Boolean(triggerEl?.closest?.('form[data-goal-id],form[data-goal-start]'));
    items.push(`<button type="button" class="ap-org-menu-item ap-ctx-item" role="menuitem" data-cmd="ctxaction" data-key="agent:files">${ICONS.paperclip}<span>${goalComposer?VeecoCanvas.lang('上传图片','Upload images'):isMobPlus?'相册与文件':'上传图片或文件'}</span>${isMobPlus?'':'<em class="ap-ctx-item-badge">⌘U</em>'}</button>`);
    items.push(`<button type="button" class="ap-org-menu-item ap-ctx-item" role="menuitem" data-cmd="ctxaction" data-key="agent:mentions">${ICONS.atSign}<span>引用知识库</span><em class="ap-ctx-item-badge">@</em></button>`);
    items.push(`<button type="button" class="ap-org-menu-item ap-ctx-item" role="menuitem" data-cmd="ctxaction" data-key="agent:actions">${ICONS.slashBox}<span>快捷指令</span><em class="ap-ctx-item-badge">/</em></button>`);
    if(isMobPlus){
      const execBtn=document.querySelector('#agentForm [data-picker-trigger="agentExecAgent"]');
      const rawExecLbl=String(execBtn?.textContent||'').replace(/\s+/g,' ').trim()||appUiText('自动调度');
      items.push(`<div class="ap-org-menu-sep" role="separator"></div>`);
      items.push(`<button type="button" class="ap-org-menu-item ap-ctx-item" role="menuitem" data-cmd="botmobexecpicker" data-key="">${ICONS.cpu||ICONS.spark}<span>模型与推理档位</span><em class="ap-ctx-item-badge truncate">${esc(rawExecLbl.slice(0,18))}</em></button>`);
    }
  }else{
  items.push(`<div class="ap-ctx-menu-head">添加上下文</div>`);
  items.push(`<button type="button" class="ap-org-menu-item ap-ctx-item" role="menuitem" data-cmd="ctxaction" data-key="${esc(cleanScope)}:files">${ICONS.paperclip}<span>文件、图片与视频</span></button>`);
  items.push(`<button type="button" class="ap-org-menu-item ap-ctx-item" role="menuitem" data-cmd="ctxaction" data-key="${esc(cleanScope)}:folder">${ICONS.folder}<span>文件夹</span></button>`);
  items.push(`<button type="button" class="ap-org-menu-item ap-ctx-item" role="menuitem" data-cmd="ctxaction" data-key="${esc(cleanScope)}:mentions">${ICONS.atSign}<span>引用</span></button>`);
  items.push(`<button type="button" class="ap-org-menu-item ap-ctx-item" role="menuitem" data-cmd="ctxaction" data-key="${esc(cleanScope)}:actions">${ICONS.slashBox}<span>快捷指令</span></button>`);
  items.push(`<button type="button" class="ap-org-menu-item ap-ctx-item" role="menuitem" data-cmd="ctxaction" data-key="${esc(cleanScope)}:browser">${ICONS.globe}<span>${appUiText('浏览器')}</span><em class="ap-ctx-item-badge ${activeBrowser?'is-live':''}">${esc(browserBadge)}</em></button>`);
  if(cleanScope==='agent'){
    const g=groups();
    const hasThread=Boolean(activeThread?.id&&!activeThread.isDraft);
    items.push(`<div class="ap-org-menu-sep" role="separator"></div>`);
    items.push(`<button type="button" class="ap-org-menu-item" role="menuitem" data-cmd="new" data-key="">${ICONS.compose}<span>表单交办</span></button>`);
    items.push(`<button type="button" class="ap-org-menu-item" role="menuitem" data-cmd="${hasThread?'schedfromsession':'schednew'}" data-key="${hasThread?'thread:'+esc(activeThread.id):''}">${ICONS.calendarCheck}<span>${hasThread?'关联定时任务':appUiText('新建定时任务')}</span></button>`);
    items.push(`<div class="ap-org-menu-sep" role="separator"></div>`);
    items.push(`<button type="button" class="ap-org-menu-item" role="menuitem" data-cmd="summon" data-key="candidates">${ICONS.inbox}<span>待我确认 (${g.candidates.length})</span></button>`);
    items.push(`<button type="button" class="ap-org-menu-item" role="menuitem" data-cmd="summon" data-key="blocked">${ICONS.alert}<span>例外停靠 (${g.blocked.length})</span></button>`);
    items.push(`<button type="button" class="ap-org-menu-item" role="menuitem" data-cmd="summon" data-key="done">${ICONS.check}<span>${appUiText('已交付')} (${g.done.length})</span></button>`);
    items.push(`<div class="ap-org-menu-sep desktop-only" role="separator"></div>`);
    items.push(`<button type="button" class="ap-org-menu-item desktop-only" role="menuitem" data-cmd="tbrightpanel" data-key="">${ICONS.sidebar}<span>项目上下文面板</span></button>`);
  }
  }
  const isDarkMenu=document.documentElement.getAttribute('data-theme')==='dark'||Boolean(triggerEl?.closest?.('.skin-codex,.theme-atc,.office-page.is-fullscreen'));
  const menu=document.createElement('div');
  menu.id='apAgentPlusMenu';
  menu.dataset.scope=cleanScope;
  menu.className='ap-org-menu ap-agent-plus-menu ap-ctx-popover'+(isDarkMenu?' is-dark':'');
  menu.setAttribute('role','menu');
  menu.setAttribute('aria-label','添加上下文');
  menu.innerHTML=items.join('');
  const fsEl=document.fullscreenElement;
  const host=(fsEl&&triggerEl&&fsEl.contains(triggerEl))?fsEl:document.body;
  host.appendChild(menu);
  const btn=triggerEl||document.querySelector(cleanScope==='agent'?'[data-cmd="agentplus"]':`[data-cmd="composerctx"][data-key="${CSS.escape(cleanScope)}"]`);
  if(btn){btn.classList.add('is-active');btn.setAttribute('aria-expanded','true');}
  const positionMenu=()=>{
    if(!menu.isConnected)return;
    const rect=btn?zoomedRect(btn):{left:180,right:210,top:620,bottom:650};
    const {w:vw,h:vh}=zoomedViewport();
    const mw=menu.offsetWidth||216,mh=menu.offsetHeight||220;
    const left=Math.max(8,Math.min(vw-mw-8,Math.round(rect.left)));
    const top=(rect.top-mh-8>=8)?Math.round(rect.top-mh-8):Math.min(vh-mh-8,Math.round(rect.bottom+8));
    menu.style.left=left+'px';
    menu.style.top=top+'px';
  };
  positionMenu();
  if(cleanScope==='omni'&&typeof requestAnimationFrame==='function'){
    let frames=0;
    const track=()=>{if(!menu.isConnected||++frames>12)return;positionMenu();requestAnimationFrame(track);};
    requestAnimationFrame(track);
  }
}

const LINE_IMP_SRC_LABELS={antigravity:'Antigravity',codex:'Codex',claude:'Claude Code'};
let lineModalState={tab:'manual',loading:false,items:[],error:'',selected:new Set(),query:'',defaultAgent:'',defaultModelParams:{}};
function filteredDiscoveredProjects(){
  const items=lineModalState.items||[];
  const tokens=String(lineModalState.query||'').trim().toLowerCase().split(/\s+/).filter(Boolean);
  if(!tokens.length)return items;
  return items.filter(it=>{
    const srcs=(it.sources||[]).map(s=>`${s} ${LINE_IMP_SRC_LABELS[s]||s}`).join(' ');
    const hay=`${it.name||''} ${it.root_path||''} ${it.git_branch||''} ${srcs}`.toLowerCase();
    return tokens.every(tok=>hay.includes(tok));
  });
}
async function loadDiscoveredProjects(){
  lineModalState.loading=true;
  lineModalState.error='';
  renderLineImportPanel();
  try{
    const res=await api('/api/line/discover');
    lineModalState.items=Array.isArray(res?.items)?res.items:[];
    const validPaths=new Set(lineModalState.items.filter(it=>!it.already_imported).map(it=>it.root_path));
    lineModalState.selected=new Set([...lineModalState.selected].filter(p=>validPaths.has(p)));
  }catch(err){
    lineModalState.error=err?.message||'扫描本地项目失败';
    lineModalState.items=[];
  }finally{
    lineModalState.loading=false;
    renderLineImportPanel();
  }
}
function renderLineImportPanel(opts={}){
  const host=document.getElementById('lineImportPanel');
  if(!host)return;
  if(lineModalState.loading){
    host.innerHTML='<div class="line-imp-state is-compact"><span class="lw-health-spin" aria-hidden="true"><i></i><i></i><i></i><i></i></span><span>正在从 Claude Code、Codex 与 Antigravity 读取本地项目…</span></div>';
    return;
  }
  if(lineModalState.error){
    host.innerHTML=`<div class="line-imp-state is-err">${esc(lineModalState.error)}</div>`+
      `<div class="modal-actions line-imp-foot"><button type="button" class="btn-ghost btn-sm" data-cmd="refreshdiscover">${appUiText('重新扫描')}</button><span></span></div>`;
    return;
  }
  const items=lineModalState.items||[];
  if(!items.length){
    host.innerHTML=`<div class="line-imp-state">暂未在本机 Claude Code、Codex 或 Antigravity 中发现可导入项目目录。<br><small>也可直接切回「${appUiText('新建项目')}」或在新会话中直接提及项目路径。</small></div>`+
      `<div class="modal-actions line-imp-foot"><button type="button" class="btn-ghost btn-sm" data-cmd="refreshdiscover">${appUiText('重新扫描')}</button><span></span></div>`;
    return;
  }
  const prevList=host.querySelector('.line-imp-list');
  const prevScroll=opts?.resetScroll?0:(prevList?prevList.scrollTop:0);
  if(!host.querySelector('.line-imp-toolbar')){
    host.innerHTML=
      `<div class="line-imp-toolbar">
        <div class="line-imp-search-wrap">
          <span class="line-imp-search-ico" aria-hidden="true">${ICONS.search}</span>
          <input id="lineImpSearch" type="text" autocomplete="off" spellcheck="false" placeholder="搜索项目名、路径、分支或来源（如 codex / claude）…" value="${esc(lineModalState.query||'')}">
          <button type="button" class="line-imp-search-clear" data-cmd="clearimpsearch" aria-label="${appUiText('清空搜索')}" ${lineModalState.query?'':'hidden'}>×</button>
        </div>
        <div class="line-imp-meta" id="lineImpMeta"></div>
      </div>
      <div id="lineImpListHost"></div>
      <div class="modal-actions line-imp-foot" id="lineImpFoot"></div>`;
  }
  const searchEl=host.querySelector('#lineImpSearch');
  if(searchEl&&document.activeElement!==searchEl&&searchEl.value!==String(lineModalState.query||'')){
    searchEl.value=String(lineModalState.query||'');
  }
  const clearBtn=host.querySelector('.line-imp-search-clear');
  if(clearBtn)clearBtn.hidden=!String(lineModalState.query||'').trim();

  const filtered=filteredDiscoveredProjects();
  const selectableVis=filtered.filter(it=>!it.already_imported);
  const allVisChecked=selectableVis.length>0&&selectableVis.every(it=>lineModalState.selected.has(it.root_path));
  const selCount=items.filter(it=>!it.already_imported&&lineModalState.selected.has(it.root_path)).length;
  const hasQuery=Boolean(String(lineModalState.query||'').trim());

  const metaEl=host.querySelector('#lineImpMeta');
  if(metaEl){
    const countLabel=hasQuery?`匹配 ${filtered.length} / ${items.length}`:`共 ${items.length} 个项目`;
    metaEl.innerHTML=
      `<span class="line-imp-count">${countLabel}</span>`+
      (selectableVis.length?`<button type="button" class="line-imp-meta-btn" data-cmd="toggleimpall">${allVisChecked?'取消当前':'全选当前'}</button>`:'')+
      (selCount?`<button type="button" class="line-imp-meta-btn" data-cmd="clearimpsel">${appUiText('清空')} (${selCount})</button>`:'');
  }

  const listHost=host.querySelector('#lineImpListHost');
  if(listHost){
    if(!filtered.length){
      listHost.innerHTML=`<div class="line-imp-state is-compact">未找到匹配「${esc(lineModalState.query)}」的项目<button type="button" class="line-imp-inline-reset" data-cmd="clearimpsearch">清空筛选</button></div>`;
    }else{
      listHost.innerHTML=`<div class="line-imp-list">${filtered.map(it=>{
        const imported=Boolean(it.already_imported);
        const checked=!imported&&lineModalState.selected.has(it.root_path);
        const tags=(it.sources||[]).map(s=>`<span class="line-imp-src">${esc(LINE_IMP_SRC_LABELS[s]||s)}</span>`).join('');
        const br=it.git_branch?`<span class="line-imp-br" title="${esc(it.git_branch)}">${esc(it.git_branch)}</span>`:'';
        return `<label class="line-imp-row ${imported?'is-imported':''} ${checked?'is-checked':''}">
          <input type="checkbox" class="check line-imp-check" data-imp-path="${esc(it.root_path)}" ${checked?'checked':''} ${imported?'disabled':''}>
          <div class="line-imp-main">
            <div class="line-imp-top">
              <strong class="truncate" title="${esc(it.name)}">${esc(it.name)}</strong>
              ${br}
              ${tags}
              ${imported?'<span class="line-imp-done">已导入</span>':''}
            </div>
            <small class="line-imp-path truncate" title="${esc(it.root_path)}">${esc(it.root_path)}</small>
          </div>
        </label>`;
      }).join('')}</div>`;
      const nextList=listHost.querySelector('.line-imp-list');
      if(nextList&&prevScroll>0)nextList.scrollTop=prevScroll;
    }
  }

  const footEl=host.querySelector('#lineImpFoot');
  if(footEl){
    footEl.innerHTML=
      `<div class="line-imp-foot-l">
        <button type="button" class="btn-ghost btn-sm" data-cmd="refreshdiscover">${appUiText('重新扫描')}</button>
        ${selCount?`<span class="line-imp-foot-hint">已选 ${selCount} 项</span>`:''}
      </div>
      <button type="button" class="primary" data-cmd="importprojects" ${selCount?'':'disabled'}>${selCount?`导入所选项目 (${selCount})`:'请选择要导入的项目'}</button>`;
  }
}
function openLineModal(existingLine=null,initialTab='manual'){
  const isEdit=Boolean(existingLine&&existingLine.id);
  const ctx=existingLine?.context||{};
  const canPick=Boolean(typeof window!=='undefined'&&window.apliotNative?.capabilities?.pickDirectory);
  const branchChip=ctx.root_path
    ?(ctx.path_exists
      ?(ctx.git_branch?`<span class="pill-status pill-ok"><i class="pill-dot"></i>分支 ${esc(ctx.git_branch)}</span>`:'<span class="pill-status pill-muted">已绑定目录</span>')
      :'<span class="pill-status pill-warn"><i class="pill-dot"></i>目录暂不可达</span>')
    :'<span class="pill-status pill-muted">Veeco 自动维护工作区（无需配置）</span>';
  const docsChips=Array.isArray(ctx.doc_files)&&ctx.doc_files.length
    ?`<div class="line-ctx-docs">${ctx.doc_files.map(d=>`<span class="chip">${esc(d.name)}</span>`).join('')}</div>`
    :'';
  const metaHeader=isEdit
    ?`<div class="line-ctx-meta"><div class="line-ctx-meta-top">${branchChip}<button type="button" class="btn-sm btn-ghost" data-cmd="openlinekb" data-key="${esc(existingLine.id)}">${appUiText('知识库')}</button></div>${docsChips}</div>`
    :'';
  const activeTab=(!isEdit&&initialTab==='import')?'import':'manual';
  lineModalState.tab=activeTab;
  lineModalState.query='';
  lineModalState.selected=new Set();
  lineModalState.defaultAgent=String(ctx.default_agent||'').trim().toLowerCase();
  lineModalState.defaultModelParams=(typeof compactClientModelParams==='function'&&lineModalState.defaultAgent)
    ?compactClientModelParams(ctx.default_model_params||{})
    :{};
  const tabBar=!isEdit
    ?`<div class="lw-wizard-tabs line-modal-tabs" role="tablist" aria-label="项目创建方式">
        <button type="button" role="tab" aria-selected="${activeTab==='manual'?'true':'false'}" class="lw-wizard-tab ${activeTab==='manual'?'is-active':''}" data-cmd="linemodaltab" data-key="manual">${appUiText('新建项目')}</button>
        <button type="button" role="tab" aria-selected="${activeTab==='import'?'true':'false'}" class="lw-wizard-tab ${activeTab==='import'?'is-active':''}" data-cmd="linemodaltab" data-key="import">从 Claude / Codex / Antigravity 导入</button>
      </div>`
    :'';
  const dirRow=`<label>本地项目目录（选填，不填则由 Veeco 自动维护）<div class="dir-input-row"><input name="root_path" value="${esc(ctx.root_path||'')}" placeholder="/Users/.../my-project（也可直接在会话中提及路径）">${canPick?'<button type="button" class="btn-sm" data-cmd="picklinedir">选择目录</button>':''}</div></label>`;
  const defModelPickerHtml=(typeof renderExecCascadePicker==='function')
    ?renderExecCascadePicker({
      id:'lineDefaultExec',
      name:'default_agent',
      scope:'line-modal-default',
      title:'项目默认模型',
      ariaLabel:'选择项目默认模型',
      agentId:lineModalState.defaultAgent||'none',
      modelParams:lineModalState.defaultModelParams,
      includeNone:true,
      noneLabel:'跟随全局（未指定）',
      allowOfflineCli:true,
      useLogos:true,
      extraClass:'line-default-model-picker',
      btnClass:'line-default-model-btn',
    })
    :select('项目默认模型','default_agent',[['','跟随全局（未指定）'],...agentPairs]);
  const defModelRow=`<div class="line-default-model-field">`+
    `<span class="line-default-model-label">${appUiText('默认模型')}</span>`+
    `<div class="line-default-model-row">${defModelPickerHtml}`+
      `<button type="button" id="lineDefaultClearBtn" class="btn-ghost btn-sm line-default-model-clear" data-cmd="clearlinedefault"${lineModalState.defaultAgent?'':' hidden'}>恢复跟随全局</button>`+
    `</div>`+
    `<p class="line-default-model-hint">仅作用于本项目新会话；在会话内临时切换模型只影响当前会话，不改变项目默认也不影响其他项目。</p>`+
  `</div>`;
  const modePicker=select('目录并发策略','git_mode',[
    ['direct','默认并发（推荐 · 多工位并行执行）'],
    ['serial','安全串行（同目录研发依次排队）'],
    ['readonly','仅只读参考（不改写本地目录）'],
  ]);
  const autoDocsCheck=`<label class="checkline"><input class="check" type="checkbox" name="auto_docs" ${ctx.auto_docs===false?'':'checked'}><span>自动加载根目录规范（AGENTS.md / CLAUDE.md / README.md）</span></label>`;
  const instField=field('项目补充规则（选填）','instructions',ctx.instructions||'',true,false,'例如：修改前先运行单元测试，回答使用中文…');
  const profileField=field('项目定位（可选，供总 Bot 区分项目）','routing_brief',ctx.routing_brief||'',false,false,'一句话说明负责的产品和业务，请勿填入隐私或凭据');
  const advHtml=`<details class="line-ctx-adv"><summary>高级规则（默认并发，按需填写）</summary><div class="line-ctx-adv-body">${modePicker}${autoDocsCheck}${instField}</div></details>`;
  const formHtml=form('lineform',field('项目名称','name',existingLine?.name||'',false,false,'例如：veeco、产品研发（选目录可自动命名）')+dirRow+profileField+defModelRow+advHtml,isEdit?appUiText('保存设置'):appUiText('创建'),{compact:true});
  const manualPane=`<div id="lineManualPane" ${activeTab==='import'?'hidden':''}>${metaHeader}${formHtml}</div>`;
  const importPane=!isEdit?`<div id="lineImportPanel" class="line-imp-panel" ${activeTab==='import'?'':'hidden'}></div>`:'';
  const title=isEdit?`项目设置 · ${existingLine.name}`:'新建或导入项目';
  show(title,tabBar+manualPane+importPane,{lineModal:true,importMode:activeTab==='import'});
  const f=$('#lineform');
  if(f){
    if(isEdit)f.dataset.lineId=existingLine.id;
    if(isEdit&&existingLine.id!=='personal'){
      const acts=f.querySelector('.modal-actions');
      if(acts){
        acts.insertAdjacentHTML('afterbegin',`<button type="button" class="btn-ghost btn-danger-ghost modal-act-left" data-cmd="deleteorg" data-key="${esc(existingLine.id)}">删除项目</button>`);
      }
    }
    setVal('git_mode',ctx.git_mode||'direct');
  }
  if(activeTab==='import')loadDiscoveredProjects().then(()=>setTimeout(()=>document.getElementById('lineImpSearch')?.focus(),20));
  else setTimeout(()=>modal.querySelector('[name=name]')?.focus(),30);
}
function setVal(name,value){const el=modal.querySelector('[name="'+name+'"]');if(el){el.value=value;if(el.tagName==='SELECT'&&typeof syncApPickerButton==='function')syncApPickerButton(el);else if(el.type==='hidden'&&el.closest?.('.ap-date-picker')&&typeof syncApDateButton==='function')syncApDateButton(el);}}
const targetName=id=>data.targets.find(t=>t.id===id)?.name||'本工作台';
function editCandidate(c){
  show('编辑候选',form('editform',org(c.line)+field('任务名称','title',c.title)+field('交办内容或原文','body',c.body,true)+
    select('交付流程','flow',Object.entries(flows))+field('验收条件','criteria',c.criteria,true)+
    select('执行者','agent',agentPairs)+select('验收者','reviewer',agentPairs)+
    select('授权交付目标','target',[['','本工作台'],...data.targets.filter(t=>t.line===c.line).map(t=>[t.id,t.name])]),appUiText('保存修改')));
  const f=$('#editform');f.dataset.key=c.id;f.dataset.version=c.version;
  for(const name of ['flow','agent','reviewer','target'])setVal(name,c[name]||'');
}
function _localDateInputValue(ts){
  const d=ts?new Date(ts*1000):new Date(Date.now()+86400000);
  const y=d.getFullYear(),m=String(d.getMonth()+1).padStart(2,'0'),day=String(d.getDate()).padStart(2,'0');
  return `${y}-${m}-${day}`;
}
function _localTimeInputValue(ts,fallback='09:00'){
  if(!ts)return fallback;
  const d=new Date(ts*1000);
  return `${String(d.getHours()).padStart(2,'0')}:${String(d.getMinutes()).padStart(2,'0')}`;
}
function _schedulePickerRow(label,controlHtml,rowId='',extraCls=''){
  return `<div class="sched-rule-row ${extraCls}" ${rowId?`data-sched-row="${esc(rowId)}"`:''}>`+
    `<span class="sched-rule-label">${esc(label)}</span>`+
    `<div class="sched-rule-ctrl">${controlHtml}</div>`+
  `</div>`;
}
function openScheduleModal(opts={}){
  const sched=opts.schedule||null;
  const preset=opts.preset||null;
  const isEdit=Boolean(sched);
  const sKind=sched?(sched.session_kind||''):(opts.sessionKind||'');
  const sId=sched?(sched.session_id||''):(opts.sessionId||'');
  const sTitle=sched?(sched.session_title||''):(opts.sessionTitle||'');
  const initLine=sched?.line||opts.line||line||defaultFallbackLine();
  const initRepeat=sched?.repeat_kind||preset?.repeat_kind||'daily';
  const initTime=sched?.time_of_day||preset?.time_of_day||(initRepeat==='once'?_localTimeInputValue(sched?.run_at):'09:00');
  const initOnceDate=sched?.run_at?_localDateInputValue(sched.run_at):_localDateInputValue(0);
  const initOnceTime=sched?.run_at?_localTimeInputValue(sched.run_at,'09:00'):'09:00';
  const initHourMin=String(Number((sched?.time_of_day||'00:00').split(':')[1]||0));
  const initInterval=String(sched?.interval_hours||1);
  const initWeekday=String(sched?.weekday||preset?.weekday||1);
  const initDom=String(sched?.day_of_month||1);
  const initCron=sched?.cron_expr||'0 * * * *';
  const initTz=sched?.timezone||Intl.DateTimeFormat().resolvedOptions().timeZone||'Asia/Shanghai';
  const initAgent=sched?.agent||opts.agent||'auto';
  const initConfirm=sched?.confirm_mode||'auto';
  const initSessMode=sched?.session_mode||'followup';
  const initTitle=sched?.title||preset?.title||'';
  const initInst=sched?.instructions||preset?.instructions||'';

  const schedAgentPairs=[
    ...agentPairs,
    ...enabledModelAgentEntries().map(p=>[p.agent_id,`${p.label} · ${p.model}`]),
  ];
  const inlineSelect=(name,label,pairs)=>richPicker({
    id:'apSel_sched_'+name,name,title:label,ariaLabel:label,layout:'compact',align:'right',
    extraClass:'select-pill-inline select-pill-ghost sched-inline-picker',btnClass:'sched-picker-btn',
    options:pairs.map(([v,t])=>({value:String(v),label:String(t)})),
  });

  const sLinkLabel=sKind==='goal'?'所属专项':(sKind==='workflow'?'关联流程':'关联会话');
  const linkedBanner=(sKind&&sId)
    ?`<div class="sched-linked-banner" data-sched-linked="1">
        <span class="sched-linked-ico" aria-hidden="true">${ICONS.link}</span>
        <span class="sched-linked-text truncate">${sLinkLabel} · ${esc(sTitle||sId)}</span>
        <button type="button" class="btn-ghost btn-sm" data-cmd="schedunlink">取消关联</button>
      </div>`
    :'';

  const ruleCard=`<div class="sched-rule-card">
    ${_schedulePickerRow('重复',inlineSelect('repeat_kind','重复周期',[
      ['once','一次性'],['hourly','每小时'],['daily','每天'],['weekly',appUiText('每周')],['monthly',appUiText('每月')],['custom','自定义 Cron'],
    ]))}
    ${_schedulePickerRow('日期',typeof richDatePicker==='function'
      ?richDatePicker({id:'apDate_sched_once_date',name:'once_date',title:'执行日期',ariaLabel:'执行日期',value:initOnceDate,placeholder:'选择日期',align:'right',clearable:false,extraClass:'sched-inline-date',btnClass:'sched-date-btn'})
      :`<input class="sched-native-dt" type="date" name="once_date" value="${esc(initOnceDate)}">`,'once_date')}
    ${_schedulePickerRow(appUiText('时间'),`<input class="sched-native-dt" type="time" name="once_time" value="${esc(initOnceTime)}">`,'once_time')}
    ${_schedulePickerRow('频率',inlineSelect('interval_hours','每小时间隔',[['1','每 1 小时'],['2','每 2 小时'],['3','每 3 小时'],['4','每 4 小时'],['6','每 6 小时'],['8','每 8 小时'],['12','每 12 小时']]),'hourly_iv')}
    ${_schedulePickerRow('触发分钟',inlineSelect('hourly_minute','每小时触发分钟',[['0',':00 整点'],['15',':15'],['30',':30'],['45',':45']]),'hourly_min')}
    ${_schedulePickerRow('星期',inlineSelect('weekday','每周执行日',[['1','周一'],['2','周二'],['3','周三'],['4','周四'],['5','周五'],['6','周六'],['7','周日']]),'weekly_wd')}
    ${_schedulePickerRow('每月日期',inlineSelect('day_of_month','每月执行日',Array.from({length:31},(_,i)=>[String(i+1),`每月 ${i+1} 日`])),'monthly_dom')}
    ${_schedulePickerRow(appUiText('时间'),`<input class="sched-native-dt" type="time" name="time_of_day" value="${esc(initTime)}">`,'time_of_day')}
    ${_schedulePickerRow('Cron 表达式',`<input class="sched-cron-inp mono" name="cron_expr" value="${esc(initCron)}" placeholder="0 9 * * 1-5">`,'cron')}
  </div>`;

  const advHtml=`<details class="sched-adv">
    <summary>高级设置</summary>
    <div class="sched-adv-body">
      ${select('所属项目','line',linePairs())}
      ${select('执行引擎','agent',schedAgentPairs)}
      ${select('触发方式','confirm_mode',[['auto','到期自动执行（推荐）'],['pending','先进入待确认列表']])}
      <div class="sched-sess-mode-wrap" data-sched-row="session_mode" ${sKind==='task'?'':'hidden'}>
        ${select('会话关联方式','session_mode',[['followup','在当前会话继续追问推进'],['new_task','每次触发新建独立任务']])}
      </div>
      ${field('执行时区','timezone',initTz,false,false,'例如：Asia/Shanghai')}
    </div>
  </details>`;

  const footerHtml=isEdit
    ?`<div class="modal-actions sched-modal-actions">
        <button type="button" class="btn-danger-ghost modal-act-left" data-cmd="scheddelete" data-key="${esc(sched.id)}">${appUiText('删除')}</button>
        <div class="sched-modal-actions-r">
          ${sched.status!=='completed'?`<button type="button" class="btn-ghost" data-cmd="schedtoggle" data-key="${esc(sched.id)}">${sched.status==='active'?appUiText('暂停'):appUiText('恢复')}</button>`:''}
          <button type="submit" class="primary">${appUiText('保存')}</button>
        </div>
      </div>`
    :`<div class="modal-actions">
        <button type="button" class="btn-ghost" data-close-modal="1">${appUiText('取消')}</button>
        <button type="submit" class="primary">${appUiText('创建')}</button>
      </div>`;

  const formHtml=`<form id="schedform" class="sched-form">
    ${linkedBanner}
    <label class="sched-title-field"><input name="title" value="${esc(initTitle)}" placeholder="任务名称（选填，留空将根据指令自动生成）"></label>
    <label class="sched-inst-field"><textarea name="instructions" rows="4" required placeholder="输入每次到点自动执行的任务指令…">${esc(initInst)}</textarea></label>
    ${ruleCard}
    ${advHtml}
    ${footerHtml}
  </form>`;

  show(isEdit?'编辑定时任务':appUiText('新建定时任务'),formHtml,{compact:true});
  const f=$('#schedform');
  if(!f)return;
  f.dataset.key=sched?.id||'';
  f.dataset.version=sched?.version||0;
  f.dataset.request=crypto.randomUUID();
  f.dataset.sessionKind=sKind;
  f.dataset.sessionId=sId;
  const inGoalDetail=Boolean(typeof botState!=='undefined'&&botState.rightMode==='goal'&&(page==='bot'||page==='today'));
  f.dataset.fromSession=(opts.fromSession||page==='session'||page==='agent'||inGoalDetail)?'1':'';

  setVal('repeat_kind',initRepeat);
  setVal('interval_hours',initInterval);
  setVal('hourly_minute',initHourMin);
  setVal('weekday',initWeekday);
  setVal('day_of_month',initDom);
  setVal('line',initLine);
  setVal('agent',initAgent);
  setVal('confirm_mode',initConfirm);
  setVal('session_mode',initSessMode);

  function syncRows(){
    const rk=f.elements.repeat_kind?.value||'daily';
    const showRow=(id,cond)=>{const el=f.querySelector(`[data-sched-row="${id}"]`);if(el)el.hidden=!cond;};
    showRow('once_date',rk==='once');
    showRow('once_time',rk==='once');
    showRow('hourly_iv',rk==='hourly');
    showRow('hourly_min',rk==='hourly');
    showRow('weekly_wd',rk==='weekly');
    showRow('monthly_dom',rk==='monthly');
    showRow('time_of_day',['daily','weekly','monthly'].includes(rk));
    showRow('cron',rk==='custom');
    showRow('session_mode',f.dataset.sessionKind==='task');
  }
  f.elements.repeat_kind.onchange=syncRows;
  syncRows();
  if(typeof syncAllApPickers==='function')syncAllApPickers(modal);
  setTimeout(()=>{
    const targetEl=isEdit?f.elements.title:f.elements.instructions;
    targetEl?.focus();
  },30);
}
let detailRequest=0;
async function showTask(id){
  const peer=activePeerId;
  const key=JSON.stringify([peer,id]);
  if(showTask.pending===key)return;
  const seq=++detailRequest;
  showTask.pending=key;
  toast('正在加载任务详情…');
  let t;
  try{t=await api('/api/task/'+encodeURIComponent(id));}
  catch{
    if(seq===detailRequest&&peer===activePeerId)toast('详情加载失败，请重新点击任务重试');
    return;
  }finally{if(showTask.pending===key)showTask.pending='';}
  if(seq!==detailRequest||peer!==activePeerId)return;
  if(modal.open)modal.close();
  if(typeof officeState!=='undefined')officeState.theaterOpen=false;
  if(!detailId)detailReturn=page==='agent'?'agent':(page==='today'?tab:page);
  if(detailId!==id)readerPanel='body';
  detailId=id;canvasTask=null;editingTask=t;page='today';
  tab=t.delivery?'done':t.status==='blocked'?'blocked':'active';
  render();resetPageScroll();
}
async function openCanvas(id){
  const t=await api('/api/task/'+id);
  canvasTask=t;editingTask=t;page='agent';render();
}
function leaveDetail(){
  detailRequest++;showTask.pending='';detailId='';if(!canvasTask)editingTask=null;
}
async function accepted(items){
  const needAgent=items.some(it=>{
    const cand=data?.candidates?.find(x=>x.id===it.id);
    return cand&&cand.flow!=='archive';
  });
  if(needAgent&&typeof ensureAgentReadyForAction==='function'){
    if(!ensureAgentReadyForAction('确认并派工前，请先开启至少 1 个本机 Agent',()=>accepted(items)))return;
  }
  await api('/api/confirm',{items:items.map(c=>({id:c.id,version:c.version,prediction:c.prediction,signal:c.signal}))});
  selected.clear();close();tab='active';data=await api('/api/state');
  if(page==='office'&&items.length===1&&typeof selectOfficeItem==='function')selectOfficeItem('task',items[0].id);
  else if((page==='bot'||page==='today')&&items.length===1&&typeof handleBotCommand==='function'){
    await handleBotCommand('botopentaskdetail',items[0].id,{dataset:{kind:'task'}});
    if(typeof loadBotWorkspace==='function')loadBotWorkspace(true,{quiet:true});
  }
  else if(page==='session'&&items.length===1)await openSession('task',items[0].id);
  else if(items.length===1)await showTask(items[0].id);
  else render();
  toast('已确认派工');
}
async function stopTaskById(tid){
  const targetId=String(tid||'').trim();
  if(!targetId)return;
  const fresh=await api('/api/task/'+targetId);
  if(fresh.status==='done'||fresh.status==='paused'){
    data=await api('/api/state');
    if(sessionTarget?.id===targetId||sessionTaskDetail?.id===targetId)sessionTaskDetail=fresh;
    if(typeof officeState!=='undefined'&&officeState.taskDetail?.id===targetId)officeState.taskDetail=fresh;
    if(editingTask?.id===targetId)editingTask=fresh;
    if((page==='bot'||page==='today')&&typeof loadBotWorkspace==='function'){
      loadBotWorkspace(true,{keepSelection:true,quiet:true});
      if(typeof botState!=='undefined'&&botState.selectedMatterId&&typeof loadBotMatterDetail==='function'){
        loadBotMatterDetail(botState.selectedMatterId,botState.selectedNodeId,false);
      }
    }
    if(page!=='office'||typeof patchOfficeInPlace!=='function'||!patchOfficeInPlace())render();
    return;
  }
  await api('/api/task/action',{id:targetId,revision:fresh.revision,action:'stop'});
  data=await api('/api/state');
  const updated=await api('/api/task/'+targetId);
  if(sessionTarget?.id===targetId||sessionTaskDetail?.id===targetId)sessionTaskDetail=updated;
  if(typeof officeState!=='undefined'&&officeState.taskDetail?.id===targetId)officeState.taskDetail=updated;
  if(editingTask?.id===targetId)editingTask=updated;
  if(canvasTask?.id===targetId)canvasTask=updated;
  if((page==='bot'||page==='today')&&typeof loadBotWorkspace==='function'){
    loadBotWorkspace(true,{keepSelection:true,quiet:true});
    if(typeof botState!=='undefined'&&botState.selectedMatterId&&typeof loadBotMatterDetail==='function'){
      loadBotMatterDetail(botState.selectedMatterId,botState.selectedNodeId,false);
    }
  }
  if(page!=='office'||typeof patchOfficeInPlace!=='function'||!patchOfficeInPlace())render();
  toast('已停止任务执行');
  scheduleNextRefresh();
}
async function taskAction(action,extra={}){
  const id=editingTask.id;
  await api('/api/task/action',{id,revision:editingTask.revision,action,...extra});
  data=await api('/api/state');
  if(detailId){await showTask(id);}
  else if(page==='session'){const t=await api('/api/task/'+id);editingTask=t;sessionTaskDetail=t;close();render();}
  else if(page==='office'){const t=await api('/api/task/'+id);editingTask=t;if(typeof officeState!=='undefined')officeState.taskDetail=t;close();render();}
  else if(canvasTask?.id===id){const t=await api('/api/task/'+id);canvasTask=t;editingTask=t;close();render();}
  else if((page==='bot'||page==='today')&&typeof refreshBotMatterDetailIfActive==='function'){
    const [t]=await Promise.all([
      api('/api/task/'+id).catch(()=>null),
      refreshBotMatterDetailIfActive(id,{quiet:false,silent:true,refreshWorkspace:true}),
    ]);
    if(t){
      editingTask=t;
      if(sessionTarget?.id===id||sessionTaskDetail?.id===id||(typeof getBotEmbeddedTaskId==='function'&&getBotEmbeddedTaskId()===id))sessionTaskDetail=t;
    }
    close();render();
  }
  else{close();render();}
}
const _TASK_DRAFT_STORAGE_PREFIX='veeco_task_draft:';
const _TASK_DRAFTS_LS_KEY='veeco_task_drafts.v1';
const _AGENT_SCOPE_DRAFTS_LS_KEY='veeco_agent_scope_drafts.v1';
const _DRAFT_STORE_MAX_KEYS=40;
function _saveBoundedDraftMap(storageKey,entryKey,text){
  const all=_loadJsonStorage(storageKey,{});
  const val=String(text||'');
  if(val.trim()){
    all[entryKey]={text:val,updatedAt:Date.now()};
  }else{
    delete all[entryKey];
  }
  const entries=Object.entries(all).filter(([,v])=>v&&typeof v==='object'&&String(v.text||'').trim());
  entries.sort((a,b)=>(Number(b[1].updatedAt)||0)-(Number(a[1].updatedAt)||0));
  const out={};
  for(const [k,v] of entries.slice(0,_DRAFT_STORE_MAX_KEYS))out[k]=v;
  try{
    if(Object.keys(out).length)localStorage.setItem(storageKey,JSON.stringify(out));
    else localStorage.removeItem(storageKey);
  }catch{}
}
const draftEdits=new Map();
function composerPeer(){return typeof activePeerId==='undefined'?'':activePeerId;}
function taskDraftKey(tid){
  return !tid?'':composerPeer()?JSON.stringify([composerPeer(),tid]):String(tid);
}
function captureSubmission(tid,scope='supplement',scopeKey=tid){
  const peer=composerPeer(),key=taskDraftKey(tid);
  const id={supplement:'officeComposerInput',briefing:'officeBriefingReplyInput',
    followup:'sessionFollowupInput',agent:'agentInput'}[scope];
  const box=document.getElementById(id),value=box?.value;
  const generation=draftEdits.get(key);
  const agentKey=scope==='agent'?taskDraftKey(scopeKey):null;
  const edited=agentKey?agentDraftEdits.get(agentKey):null;
  const att=typeof getComposerAttBucket==='function'?getComposerAttBucket(scope,scopeKey):null;
  const ctx=typeof getComposerCtxBucket==='function'?getComposerCtxBucket(scope,scopeKey):null;
  const items=new Set([...(att?.items||[]),...(ctx?.items||[])]);
  const same=()=>{
    const current=document.getElementById(id);
    const owner=current?.form?.dataset;
    return peer===composerPeer() && (!agentKey||edited===agentDraftEdits.get(agentKey)) && draftEdits.get(key)===generation &&
      (current===box||owner?.taskId===tid||owner?.originTask===tid) &&
      (!owner?.taskId||owner.taskId===tid)&&(!owner?.originTask||owner.originTask===tid)&&
      current?.value===value;
  };
  return {peer,same,commit(){
    for(const bucket of [att,ctx]){
      if(bucket?.items)bucket.items=bucket.items.filter(item=>!items.has(item));
    }
    if(typeof persistComposerAttBuckets==='function')persistComposerAttBuckets();
    if(typeof persistComposerCtxBuckets==='function')persistComposerCtxBuckets();
    if(peer!==composerPeer()){
      if(scope!=='agent'&&draftEdits.get(key)===generation){
        _saveBoundedDraftMap(_TASK_DRAFTS_LS_KEY,key,'');
        try{sessionStorage.removeItem(_TASK_DRAFT_STORAGE_PREFIX+key);}catch{}
      }
      return false;
    }
    if(draftEdits.get(key)!==generation)return false;
    const current=document.getElementById(id);
    const unchanged=same();
    if(unchanged&&current){
      current.value='';
      syncComposerTextareaHeight(current,{keepScrollPinned:false});
      if(scope==='briefing'&&typeof officeState!=='undefined')officeState.briefingReplyDraft='';
    }
    if(scope!=='agent'&&String(loadTaskComposerDraft(tid)).trim()===String(value||'').trim())clearTaskComposerDraft(tid);
    if(scope==='agent'&&unchanged&&scopeKey)clearAgentScopeDraft(scopeKey);
    return unchanged;
  }};
}
function saveTaskComposerDraft(tid,text){
  const id=taskDraftKey(tid);
  if(!id)return;
  const val=String(text||'');
  if(loadTaskComposerDraft(tid)!==val)draftEdits.set(id,(draftEdits.get(id)||0)+1);
  _saveBoundedDraftMap(_TASK_DRAFTS_LS_KEY,id,val);
  try{
    if(val.trim())sessionStorage.setItem(_TASK_DRAFT_STORAGE_PREFIX+id,val);
    else sessionStorage.removeItem(_TASK_DRAFT_STORAGE_PREFIX+id);
  }catch{}
}
function loadTaskComposerDraft(tid){
  const id=taskDraftKey(tid);
  if(!id)return '';
  try{
    const all=_loadJsonStorage(_TASK_DRAFTS_LS_KEY,{});
    const rec=all[id];
    if(rec&&typeof rec==='object'&&typeof rec.text==='string')return rec.text;
  }catch{}
  try{return String(sessionStorage.getItem(_TASK_DRAFT_STORAGE_PREFIX+id)||'');}catch{return '';}
}
function clearTaskComposerDraft(tid){
  const id=taskDraftKey(tid);
  if(!id)return;
  _saveBoundedDraftMap(_TASK_DRAFTS_LS_KEY,id,'');
  try{sessionStorage.removeItem(_TASK_DRAFT_STORAGE_PREFIX+id);}catch{}
}
function saveAgentScopeDraft(scopeKey,text){
  const sk=taskDraftKey(String(scopeKey||'').trim());
  if(!sk)return;
  _saveBoundedDraftMap(_AGENT_SCOPE_DRAFTS_LS_KEY,sk,text);
}
function loadAgentScopeDraft(scopeKey){
  const sk=taskDraftKey(String(scopeKey||'').trim());
  if(!sk)return '';
  try{
    const all=_loadJsonStorage(_AGENT_SCOPE_DRAFTS_LS_KEY,{});
    const rec=all[sk];
    if(rec&&typeof rec==='object'&&typeof rec.text==='string')return rec.text;
  }catch{}
  return '';
}
function clearAgentScopeDraft(scopeKey){
  const sk=taskDraftKey(String(scopeKey||'').trim());
  if(!sk)return;
  _saveBoundedDraftMap(_AGENT_SCOPE_DRAFTS_LS_KEY,sk,'');
}
function isTaskResumable(t){
  if(!t||!['blocked','paused','waiting'].includes(t.status))return false;
  if(t.status==='waiting'&&(t.reason==='plan_confirm'||t.reason==='agent_question'))return false;
  return true;
}
async function submitOfficeSupplement(tid,rawText,opts={}){
  const atts=Array.isArray(opts?.attachments)?opts.attachments:[];
  const ctxScope=opts?.ctxScope||'supplement';
  const ctxScopeKey=String(opts?.ctxScopeKey||tid||'');
  const rawTrim=String(rawText||'').trim();
  const supRefTaskIds=opts?.skipCtxAppend?[]:(typeof getComposerTaskRefIds==='function'?getComposerTaskRefIds(ctxScope,ctxScopeKey):[]);
  const mergedTrim=opts?.skipCtxAppend?rawTrim:(typeof appendComposerCtxToText==='function'?appendComposerCtxToText(rawTrim,ctxScope,ctxScopeKey):rawTrim);
  if(!tid)return {ok:false};
  if(!mergedTrim&&!atts.length){
    const peer=composerPeer();
    const t=await api('/api/task/'+tid);
    if(peer!==composerPeer())return {ok:false};
    if(t.status==='waiting'&&t.reason==='plan_confirm'){
      toast('请先在上方方案确认卡中点击「批准并执行」，或输入修订意见');
      return {ok:false};
    }
    if(t.status==='waiting'&&t.reason==='agent_question'){
      toast('请先回答上方提问卡，或在下方输入答复内容');
      return {ok:false};
    }
    if(!isTaskResumable(t)){
      toast(opts?.emptyToast||'请输入要补充的材料或添加上下文');
      return {ok:false};
    }
    const verifyReceipt=t.release?.state==='checking';
    await api('/api/task/action',{id:tid,revision:t.revision,action:'resume'});
    if(typeof liveTaskStreams!=='undefined')liveTaskStreams.delete(tid);
    if(peer!==composerPeer())return {ok:true};
    const refreshed=await Promise.all([api('/api/state'),api('/api/task/'+tid)]).catch(()=>null);
    if(peer!==composerPeer())return {ok:true};
    if(!refreshed){toast('已恢复执行，详情刷新失败');return {ok:true};}
    const [state,fresh]=refreshed;
    data=state;
    if(typeof officeState!=='undefined')officeState.taskDetail=fresh;
    if(sessionTarget?.id===tid||sessionTaskDetail?.id===tid||((page==='bot'||page==='today')&&typeof getBotEmbeddedTaskId==='function'&&getBotEmbeddedTaskId()===tid))sessionTaskDetail=fresh;
    if(editingTask?.id===tid)editingTask=fresh;
    if(page==='session'){
      sessionTab='process';
      render();
      scrollSessionPane(true);
    }else if(page==='bot'||page==='today'){
      if(typeof loadBotWorkspace==='function')loadBotWorkspace(true,{keepSelection:true,quiet:true});
      if(typeof botState!=='undefined'&&botState.selectedMatterId&&typeof loadBotMatterDetail==='function'){
        loadBotMatterDetail(botState.selectedMatterId,botState.selectedNodeId,false);
      }
      render();
      scrollSessionPane(true);
    }else if(page!=='office'||typeof patchOfficeInPlace!=='function'||!patchOfficeInPlace()){
      render();
    }
    toast(verifyReceipt?'已重新发起回执核对':'已恢复任务执行');
    scheduleNextRefresh();
    return {ok:true,mode:'resume'};
  }
  const text=mergedTrim||(typeof defaultAttachmentPrompt==='function'?defaultAttachmentPrompt(atts,'supplement'):'结合附带文件与图片补充处理');
  const snapshot=captureSubmission(tid,ctxScope,ctxScopeKey);
  const t=await api('/api/task/'+tid);
  if(snapshot.peer!==composerPeer())throw new Error('设备已切换，未发送');
  const attIds=atts.map(a=>a.id).filter(Boolean);
  const actRes=await api('/api/task/action',{id:tid,revision:t.revision,action:'material',body:text,...(attIds.length?{attachment_ids:attIds}:{}),...(supRefTaskIds.length?{referenced_task_ids:supRefTaskIds}:{})});
  const finalized=Boolean(actRes?.finalized),interrupted=Boolean(actRes?.interrupted);
  snapshot.commit();
  let resumed=false;
  if(snapshot.peer!==composerPeer())return {ok:true};
  if(!finalized&&['blocked','paused','waiting'].includes(t.status)){
    try{
      const t2=await api('/api/task/'+tid);
      if(snapshot.peer!==composerPeer())return {ok:true};
      if(['blocked','paused','waiting'].includes(t2.status)){
        await api('/api/task/action',{id:tid,revision:t2.revision,action:'resume'});
        resumed=true;
      }
    }catch{toast('补充已收到，恢复执行失败，请单独重试恢复');return {ok:true};}
  }
  if(snapshot.peer!==composerPeer())return {ok:true};
  if((resumed||interrupted||finalized)&&typeof liveTaskStreams!=='undefined')liveTaskStreams.delete(tid);
  try{
    const [state,fresh]=await Promise.all([api('/api/state'),api('/api/task/'+tid)]);
    if(snapshot.peer!==composerPeer())return {ok:true};
    data=state;
    if(typeof officeState!=='undefined'&&officeState.taskDetail?.id===tid)officeState.taskDetail=fresh;
    if(page==='session'?sessionTarget?.id===tid:typeof getBotEmbeddedTaskId==='function'&&getBotEmbeddedTaskId()===tid)sessionTaskDetail=fresh;
    if(editingTask?.id===tid)editingTask=fresh;
  }catch{toast('已发送，详情刷新失败，请刷新重试');return {ok:true};}
  if(page==='session'){
    sessionTab='process';
    render();
    scrollSessionPane(true);
  }else if(page==='bot'||page==='today'){
    if(typeof loadBotWorkspace==='function')loadBotWorkspace(true,{keepSelection:true,quiet:true});
    if(typeof botState!=='undefined'&&botState.selectedMatterId&&typeof loadBotMatterDetail==='function'){
      loadBotMatterDetail(botState.selectedMatterId,botState.selectedNodeId,false);
    }
    render();
    scrollSessionPane(true);
  }else if(page!=='office'||typeof patchOfficeInPlace!=='function'||!patchOfficeInPlace()){
    render();
  }
  toast(finalized?(actRes?.status==='publishing'?'已保留当前结果，等待授权目标交付':'已保留当前结果并完成交付'):(interrupted?'已顶掉上一轮并带着补充内容重新执行':(resumed?'已补充材料并恢复执行':'已补充材料到当前任务')));
  scheduleNextRefresh();
  return {ok:true,mode:finalized?'finalized':(resumed?'material_resume':'material')};
}
async function refreshCliModelsForPopover(aid,{silent=false}={}){
  const cleanAid=String(aid||'').trim().toLowerCase();
  if(!cleanAid||cleanAid==='auto')return;
  if(typeof _apMparamsRefreshing!=='undefined'){
    if(_apMparamsRefreshing.has(cleanAid))return;
    _apMparamsRefreshing.add(cleanAid);
  }
  if(typeof refreshModelParamsPopoverInPlace==='function')refreshModelParamsPopoverInPlace();
  try{
    const r=await api('/api/providers/cli-models',{agent:cleanAid});
    if(r?.state)data=r.state;
    if(typeof workflowHubState!=='undefined'&&Array.isArray(workflowHubState?.ob?.discovery?.builtin_agents)){
      const cliFresh=(r?.state?.providers?.cli_agents||[]).find(x=>x&&x.id===cleanAid);
      const nextModels=Array.isArray(r?.models)?r.models:(Array.isArray(cliFresh?.models)?cliFresh.models:null);
      if(nextModels){
        const dc=workflowHubState.ob.discovery.builtin_agents.find(x=>x&&x.id===cleanAid);
        if(dc)dc.models=nextModels;
      }
    }
    if(typeof _apMparamsRefreshing!=='undefined')_apMparamsRefreshing.delete(cleanAid);
    if(document.getElementById('apPopover')?.classList.contains('is-exec-cascade')&&typeof refreshExecCascadePopoverInPlace==='function'){
      refreshExecCascadePopoverInPlace();
    }else if(document.getElementById('apModelParamsPopover')&&typeof refreshModelParamsPopoverInPlace==='function'){
      refreshModelParamsPopoverInPlace();
    }else if(modal.open&&document.getElementById('launchWizardBody')&&typeof renderLaunchWizardBody==='function'){
      renderLaunchWizardBody();
    }else{
      render();
    }
    if(!silent)toast(`已识别 ${names[cleanAid]||cleanAid} 可用模型 (${Array.isArray(r?.models)?r.models.length:0})`);
  }catch(err){
    if(typeof _apMparamsRefreshing!=='undefined')_apMparamsRefreshing.delete(cleanAid);
    if(document.getElementById('apPopover')?.classList.contains('is-exec-cascade')&&typeof refreshExecCascadePopoverInPlace==='function')refreshExecCascadePopoverInPlace();
    else if(document.getElementById('apModelParamsPopover')&&typeof refreshModelParamsPopoverInPlace==='function')refreshModelParamsPopoverInPlace();
    if(!silent)toast(err?.message||'识别本地 CLI 模型失败');
  }
}
async function command(cmd,key,triggerEl=null){
  if(typeof handleMobileCommand==='function'&&await handleMobileCommand(cmd,key))return;
  if(!['toggletheme','settheme','bubbleskin','togglesbsec','toggleorg','moreorg','togglearchived','martexpand','openmparams','mparamset','mparamreset','mparamsavedefault','mparamrefresh'].includes(cmd)&&typeof closeMobileOverlays==='function'){
    closeMobileOverlays(true);
  }
  if(!['openmparams','mparamset','mparamreset','mparamsavedefault','mparamrefresh'].includes(cmd)&&typeof closeModelParamsPopover==='function')closeModelParamsPopover();
  if(cmd!=='artifacts'&&typeof closeOverviewPopover==='function')closeOverviewPopover();
  if(!['taskisland','taskislandclose','taskislandjump','taskislandackone','taskislandmarkall','taskislandstopdm','togglenotchpet'].includes(cmd)&&typeof closeTaskIslandPopover==='function')closeTaskIslandPopover();
  if(!['togglesettingsmenu','sqmtoggleflyout','sqmcheckupdate','togglenotchpet','toggletheme','settheme','bubbleskin'].includes(cmd)&&typeof closeSettingsQuickMenu==='function')closeSettingsQuickMenu();
  if(cmd!=='itemmenu')closeItemMenu();
  if(cmd!=='sessionmenu')closeSessionMenu();
  if(cmd!=='autopilotmenu')closeAutopilotMenu();
  if(cmd!=='briefingmenu')closeBriefingMenu();
  if(cmd!=='msgmoremenu')closeMsgActionsMenu();
  if(cmd!=='agentplus'&&cmd!=='composerctx')closeAgentPlusMenu();
  if(cmd!=='orgviewmenu'&&cmd!=='sbviewsub')closeOrgViewMenu();
  const c=data?.candidates.find(x=>x.id===key);
  if(typeof handleMyWorkflowsCmd==='function'&&handleMyWorkflowsCmd(cmd,key))return;
  switch(cmd){
    case 'workflows':return command('page','schedules');
    case 'closemodal':close();break;
    case 'openmparams':{if(typeof openModelParamsPopover==='function')openModelParamsPopover(triggerEl);break;}
    case 'mparamrefresh':{
      const targetAid=key||(typeof resolveModelParamsContext==='function'?resolveModelParamsContext(_apMparamsAgent||'auto').targetAgent:'');
      await refreshCliModelsForPopover(targetAid,{silent:false});
      break;}
    case 'mparamset':{
      const pop=document.getElementById('apModelParamsPopover');
      const scope=pop?.dataset.scope||_apMparamsScope||'agent';
      const agentId=pop?.dataset.agent||_apMparamsAgent||'auto';
      const [field,...rest]=String(key||'').split(':'),val=rest.join(':');
      if(field&&typeof getModelParamsForScope==='function'){
        const cur=getModelParamsForScope(scope);
        const ctx=typeof resolveModelParamsContext==='function'?resolveModelParamsContext(agentId):null;
        const families=typeof groupModelFamilies==='function'?groupModelFamilies(ctx?.models):[];
        if(field==='family'){
          const fam=families.find(f=>f.key===val&&f.mode==='variant');
          if(fam){
            const curHit=typeof findFamilyForModelId==='function'?findFamilyForModelId(families,cur.model):null;
            const targetEffort=curHit?.variant?.effort||cur.effort||ctx?.defaults?.effort||'';
            const picked=fam.variants.find(v=>v.effort===targetEffort)||fam.variants[0];
            cur.model=picked?picked.id:fam.defaultVariantId;
            cur.effort='';
          }
        }else if(field==='variant'){
          cur.model=val;
          cur.effort='';
        }else if(['model','effort','speed','context_window'].includes(field)){
          cur[field]=val;
          if(field==='model'){
            const hit=typeof findFamilyForModelId==='function'?findFamilyForModelId(families,val):null;
            if(hit?.family?.efforts?.length&&cur.effort&&!hit.family.efforts.includes(cur.effort)){
              cur.effort='';
            }
          }
        }
        setModelParamsForScope(scope,cur);
        if(typeof refreshModelParamsPopoverInPlace==='function')refreshModelParamsPopoverInPlace();
      }
      break;}
    case 'mparamreset':{
      const pop=document.getElementById('apModelParamsPopover');
      const scope=pop?.dataset.scope||_apMparamsScope||'agent';
      if(typeof setModelParamsForScope==='function'){
        setModelParamsForScope(scope,emptyModelParams());
        if(typeof refreshModelParamsPopoverInPlace==='function')refreshModelParamsPopoverInPlace();
      }
      toast('已恢复当前参数为默认');
      break;}
    case 'mparamsavedefault':{
      const pop=document.getElementById('apModelParamsPopover');
      const scope=pop?.dataset.scope||_apMparamsScope||'agent';
      const agentId=pop?.dataset.agent||_apMparamsAgent||'auto';
      const ctx=typeof resolveModelParamsContext==='function'?resolveModelParamsContext(agentId):null;
      if(!ctx||!ctx.canSaveDefault)break;
      const cur=getModelParamsForScope(scope);
      const effModel=cur.model||ctx.defaults.model;
      const families=typeof groupModelFamilies==='function'?groupModelFamilies(ctx.models):[];
      const hit=typeof findFamilyForModelId==='function'?findFamilyForModelId(families,effModel):null;
      const effEffort=hit?.family?.mode==='variant'?'':(cur.effort||ctx.defaults.effort);
      const effSpeed=cur.speed||ctx.defaults.speed;
      const supportsCtx=ctx.isProvider||(Array.isArray(ctx.capabilities?.context_windows)&&ctx.capabilities.context_windows.length>0);
      const effCtx=supportsCtx?(cur.context_window||ctx.defaults.context_window):'';
      let r=null;
      if(ctx.isProvider){
        r=await api('/api/providers/save',{id:ctx.providerId,model:effModel,effort:effEffort,speed:effSpeed,context_window:effCtx,enabled:true,set_active:false});
      }else{
        r=await api('/api/providers/cli',{agent:ctx.targetAgent,model:effModel,effort:effEffort,speed:effSpeed,...(supportsCtx?{context_window:effCtx}:{})});
      }
      if(r?.state)data=r.state;
      setModelParamsForScope(scope,emptyModelParams());
      if(typeof refreshModelParamsPopoverInPlace==='function')refreshModelParamsPopoverInPlace();
      toast(`已将当前配置设为 ${ctx.targetLabel} 默认`);
      break;}
    case 'toggleclispeed':{
      const aid=String(key||'').trim().toLowerCase();
      if(!aid)break;
      const curCli=(data?.providers?.cli_agents||[]).find(c=>c&&c.id===aid)||(data?.providers?.custom_agents||[]).find(c=>c&&c.id===aid);
      const effCurSpd=curCli?.speed||curCli?.local_default_speed||'';
      const nextSpd=effCurSpd==='fast'?'standard':'fast';
      const r=await api('/api/providers/cli',{agent:aid,speed:nextSpd});
      data=r.state;
      if(modal.open&&document.getElementById('launchWizardBody')&&typeof renderLaunchWizardBody==='function')renderLaunchWizardBody();
      else render();
      const lbl=typeof agentDisplayLabel==='function'?agentDisplayLabel(aid):(names[aid]||aid);
      toast(nextSpd==='fast'?`${lbl} 已开启 1.5× 加速`:`${lbl} 已切回标准速度`);
      break;}
    case 'togglesbsec':{if(typeof toggleSbSection==='function'){toggleSbSection(key);render();}break;}
    case 'togglepin':{
      closeOrgMenu();closeItemMenu();closeSessionMenu();
      if(typeof hideApTooltip==='function')hideApTooltip();
      const [pkind,...rest]=String(key||'').split(':'),pid=rest.join(':');
      if(!pkind||!pid)break;
      const cur=pkind==='line'
        ?(data?.lines||[]).find(x=>x.id===pid)
        :(pkind==='thread'
          ?(data?.agent_threads||[]).find(x=>x.id===pid)
          :(pkind==='candidate'?(data?.candidates||[]).find(x=>x.id===pid):(data?.tasks||[]).find(x=>x.id===pid)));
      const willPin=!Boolean(cur?.pinned_at);
      const res=await api('/api/pin',{kind:pkind,id:pid,pinned:willPin});
      data=res.state||await api('/api/state');
      if(pkind==='thread'&&activeThread?.id===pid)activeThread.pinned_at=res.pinned_at||0;
      if(pkind==='task'&&sessionTaskDetail?.id===pid)sessionTaskDetail.pinned_at=res.pinned_at||0;
      if(willPin&&typeof collapsedSbSections!=='undefined'&&collapsedSbSections.has('pinned')){
        collapsedSbSections.delete('pinned');
        if(typeof saveCollapsedSbSections==='function')saveCollapsedSbSections();
      }
      if(typeof syncBotPinFromEntity==='function')syncBotPinFromEntity(pkind,pid,res.pinned_at||0);
      render();
      toast(willPin?appUiText('已置顶'):'已取消置顶');
      break;}
    case 'itemmenu':{openItemMenu(key,triggerEl);break;}
    case 'copyitemtitle':{
      closeItemMenu();
      const found=findSidebarItem(key);
      const txt=String(found?.item?.title||'').trim();
      if(!txt)break;
      try{await navigator.clipboard.writeText(txt);}catch(_){}
      toast('已复制标题');
      break;}
    case 'agentplus':{openAgentPlusMenu(triggerEl,'agent');break;}
    case 'mobexecpicker':
    case 'apmobexecpicker':
    case 'botmobexecpicker':{
      closeAgentPlusMenu();
      const execBtn=document.querySelector('#agentForm [data-picker-trigger="agentExecAgent"]');
      if(execBtn&&typeof openExecCascadePopover==='function')openExecCascadePopover(execBtn);
      break;}
    case 'composerctx':{openAgentPlusMenu(triggerEl,key||'followup');break;}
    case 'ctxaction':{
      const [cScope,...cRest]=String(key||'').split(':');
      await _handleComposerCtxAction(cScope||'agent',cRest.join(':'));
      break;}
    case 'ctxpickfolderpath':{
      const sepIdx=String(key||'').indexOf('::');
      if(sepIdx>0){
        const cScope=key.slice(0,sepIdx);
        const cPath=key.slice(sepIdx+2);
        close();
        _attachFolderContext(cScope,cPath);
      }
      break;}
    case 'opentaskref':{
      const refTid=String(key||'').trim();
      if(!refTid)break;
      if(typeof hideTaskRefHoverCard==='function')hideTaskRefHoverCard(true);
      const existsTask=(data?.tasks||[]).find(x=>x&&x.id===refTid);
      const existsCand=!existsTask&&(data?.candidates||[]).find(x=>x&&x.id===refTid);
      const kind=existsCand?'candidate':'task';
      if((page==='bot'||page==='today')&&typeof handleBotCommand==='function'){
        await handleBotCommand('botopentaskdetail',refTid,{dataset:{kind}});
      }else if(typeof openSession==='function'){
        await openSession(kind,refTid,{traceReason:'opentaskref'});
      }
      break;}
    case 'openfolderctx':{
      const folderPath=String(key||'').trim();
      if(!folderPath)break;
      if(window.apliotNative?.capabilities?.revealInFolder&&typeof window.apliotNative.revealInFolder==='function'){
        try{await window.apliotNative.revealInFolder(folderPath);break;}catch{}
      }
      if(navigator.clipboard?.writeText){
        try{await navigator.clipboard.writeText(folderPath);toast(`已复制目录路径：${folderPath}`);break;}catch{}
      }
      toast(folderPath);
      break;}
    case 'orgviewmenu':{openOrgViewMenu(triggerEl);break;}
    case 'taskhistory':{
      if(typeof setBotRecentSessionsOpen==='function')setBotRecentSessionsOpen(!taskHistoryOpen);
      else{
        taskHistoryOpen=!taskHistoryOpen;
        try{localStorage.setItem('veeco.taskHistory.bot',taskHistoryOpen?'1':'0');}catch{}
      }
      render();
      const list=$('#botTaskList');
      if(list)list.scrollTop=0;
      break;
    }
    case 'taskhistorymore':{
      const firstNewIndex=taskHistoryLimit;
      taskHistoryLimit+=TASK_HISTORY_PAGE_SIZE;
      render();
      document.querySelectorAll('#botRecentTasks .bot-recent-item')[firstNewIndex]?.focus();
      break;
    }
    case 'sbviewtoggleview':{
      sbView.groupBy=sbView.groupBy==='flat'?'project':'flat';
      saveSbView();
      closeOrgViewMenu();
      if(typeof hideApTooltip==='function')hideApTooltip();
      const sc=document.querySelector('#sidebar .sb-tree-scroll');
      if(sc)sc.scrollTop=0;
      shell({skipTitlebar:true});
      break;
    }
    case 'sbviewsub':{const row=triggerEl?.closest?.('[data-submenu]');if(row)openOrgViewSubmenu(row.dataset.submenu,row);break;}
    case 'sbviewset':{
      const rawKey=String(key||'');
      const sep=rawKey.indexOf(':');
      const field=sep>=0?rawKey.slice(0,sep):'';
      const val=sep>=0?rawKey.slice(sep+1):'';
      if(field&&Object.hasOwn(SB_VIEW_DEFAULTS,field)&&(val||field==='projectFilter')){
        sbView[field]=val;
        saveSbView();
        closeOrgViewMenu();
        render();
      }
      break;
    }
    case 'sbviewtoggle':{
      if(key==='archivedOnly'){sbView.archivedOnly=!sbView.archivedOnly;saveSbView();closeOrgViewMenu();render();}
      break;
    }
    case 'sbcollapseall':{(data?.lines||[]).forEach(l=>{manualOrgToggle.add(l.id);collapsedOrgs.add(l.id);});closeOrgViewMenu();render();break;}
    case 'sbexpandall':{collapsedOrgs.clear();(data?.lines||[]).forEach(l=>manualOrgToggle.add(l.id));closeOrgViewMenu();render();break;}
    case 'sbviewreset':{
      resetSbView();
      closeOrgViewMenu();
      render();
      break;
    }
    case 'togglenotchpet':{
      const next=!(data?.notch_pet?.enabled!==false);
      const r=await api('/api/notch/config',{enabled:next});
      if(data)data.notch_pet={...(data.notch_pet||{}),enabled:Boolean(r.enabled),auto_expand:r.auto_expand!==false};
      if(window.apliotNative?.setNotchPet)window.apliotNative.setNotchPet(Boolean(r.enabled)).catch(()=>{});
      render();
      if(document.getElementById('apTaskIslandPopover'))refreshTaskIslandPopoverInPlace();
      toast(r.enabled?'已开启刘海屏 Agent 桌宠':'已隐藏刘海屏 Agent 桌宠');
      break;}
    case 'togglenotchautoexpand':{
      const next=!(data?.notch_pet?.auto_expand!==false);
      const r=await api('/api/notch/config',{auto_expand:next});
      if(data)data.notch_pet={...(data.notch_pet||{}),enabled:r.enabled!==false,auto_expand:Boolean(r.auto_expand)};
      if(window.apliotNative?.setNotchConfig)window.apliotNative.setNotchConfig({auto_expand:Boolean(r.auto_expand)}).catch(()=>{});
      else if(window.apliotNative?.refreshNotch)window.apliotNative.refreshNotch().catch(()=>{});
      render();
      toast(r.auto_expand?'已开启新消息与任务完成自动展开':'已关闭灵动岛自动展开');
      break;}
    case 'toggletheme':{const next=currentTheme()==='dark'?'light':'dark';applyTheme(next);render();toast(next==='dark'?'已切换暗色皮肤':'已切回浅色模式');break;}
    case 'settheme':{const next=key==='dark'?'dark':'light';applyTheme(next);render();toast(appUiText(next==='dark'?'已切换暗色模式':'已切换浅色模式'));break;}
    case 'bubbleskin':{applyBubbleSkin(key||'auto');render();break;}
    case 'sessionmenu':{openSessionMenu(triggerEl);break;}
    case 'sessiontrace':{
      closeSessionMenu();
      closeAutopilotMenu();
      closeMsgActionsMenu();
      const tid=String(key||sessionTarget?.id||'').trim();
      let detailObj=(sessionTaskDetail&&(!tid||sessionTaskDetail.id===tid))?sessionTaskDetail:null;
      if(!detailObj&&tid){
        try{detailObj=await api('/api/task/'+tid);}catch{detailObj=null;}
      }
      const taskObj=(data?.tasks||[]).find(x=>x.id===(tid||detailObj?.id))||detailObj;
      if(!detailObj||(!detailObj.delivery&&!(detailObj.steps||[]).length&&!(detailObj.events||[]).length)){
        toast('暂无执行与验收过程记录');
        break;
      }
      const bodyHtml=typeof renderSessionTraceModalHtml==='function'
        ?renderSessionTraceModalHtml(taskObj||detailObj,detailObj)
        :'<p class="hint">暂无执行与验收过程记录。</p>';
      show('执行过程与依据校验',bodyHtml,{traceModal:true});
      modal.dataset.traceTask=String(taskObj?.id||detailObj?.id||tid||'');
      break;}
    case 'opendebug':{
      if(typeof openDebugPanel==='function')openDebugPanel(key||'');
      break;}
    case 'debugrefresh':{
      if(typeof loadDebugOverview==='function')await loadDebugOverview({silent:false});
      break;}
    case 'debugselect':{
      if(typeof loadDebugTaskDetail==='function'&&key)await loadDebugTaskDetail(key,{silent:false});
      break;}
    case 'debugcopy':{
      const payload=(typeof debugPanelState!=='undefined'&&debugPanelState.taskDetail)
        ?debugPanelState.taskDetail
        :(typeof debugPanelState!=='undefined'?debugPanelState.overview:null);
      if(!payload){toast('暂无可复制的诊断数据');break;}
      try{
        await navigator.clipboard.writeText(JSON.stringify(payload,null,2));
        toast('✓ 已复制诊断 JSON 到剪贴板');
      }catch{
        toast('复制失败，请检查浏览器剪贴板权限');
      }
      break;}
    case 'togglesettingsmenu':{toggleSettingsQuickMenu(triggerEl);break;}
    case 'sqmtoggleflyout':{
      clearTimeout(_sqmFlyoutTimer);
      _sqmFlyoutTimer=0;
      if(!_sqmFlyoutOpen){
        _sqmFlyoutOpen=true;
        _sqmFlyoutPinned=true;
        _sqmHoverSuppressed=false;
      }else if(!_sqmFlyoutPinned){
        _sqmFlyoutPinned=true;
        _sqmHoverSuppressed=false;
      }else{
        _sqmFlyoutOpen=false;
        _sqmFlyoutPinned=false;
        _sqmHoverSuppressed=true;
      }
      refreshSettingsQuickMenuInPlace();
      break;}
    case 'sqmcheckupdate':{
      if(typeof window!=='undefined'&&window.VeecoAppUpdate?.checkNow){
        refreshSettingsQuickMenuInPlace();
        try{await window.VeecoAppUpdate.checkNow();}catch{}
        refreshSettingsQuickMenuInPlace();
      }
      break;}
    case 'sqmopenupdatemodal':{
      closeSettingsQuickMenu();
      if(typeof window!=='undefined'&&window.VeecoAppUpdate?.openModal){
        window.VeecoAppUpdate.openModal({refreshCheck:true});
      }
      break;}
    case 'opensettings':{
      closeSessionMenu();
  closeAutopilotMenu();
      if(modal.open)close();
      if(key==='set-sec-routing:new'&&typeof openRoutingProfileModal==='function'){
        openRoutingProfileModal();
        break;
      }
      let scrollRouting=false;
      const nextSec=key?(typeof normalizeSettingsSection==='function'?normalizeSettingsSection(key):key):'';
      if(nextSec==='set-sec-routing'){
        settingsSection='set-sec-routing';
        scrollRouting=true;
      }else if(nextSec){
        settingsSection=nextSec;
      }
      if(typeof isMobileViewport==='function'&&isMobileViewport()){
        settingsOpen=false;
        if(typeof officeState!=='undefined')officeState.theaterOpen=false;
        canvasTask=null;leaveDetail();page='settings';render();resetPageScroll();
      }else{
        settingsOpen=true;
        if(!settingsSection)settingsSection='set-sec-ai';
        render();
      }
      closeHostSwitcherPopover();
      if(typeof maybeAutoSyncCliLogins==='function')maybeAutoSyncCliLogins(false);
      if(settingsSection==='set-sec-usage'&&typeof loadUsageSummary==='function'){
        loadUsageSummary(usageViewState.days,usageViewState.line);
      }
      if(settingsSection==='set-sec-skills'&&typeof loadSkills==='function'){
        loadSkills(false);
      }
      if(settingsSection==='set-sec-models'&&typeof refreshLocalModelDiscovery==='function'){
        refreshLocalModelDiscovery(false);
      }
      if(settingsSection==='set-sec-devices'&&typeof loadDevicesSecurityState==='function'){
        loadDevicesSecurityState(true);
      }
      if(scrollRouting){
        document.querySelector('#settingsModalRoot .lw-routing-box,.settings-page .lw-routing-box')?.scrollIntoView({behavior:'auto',block:'start'});
      }
      break;}
    case 'editroutingprofile':{
      closeSessionMenu();
  closeAutopilotMenu();
      if(typeof openRoutingProfileModal==='function'){
        openRoutingProfileModal({profileId:key});
      }
      break;}
    case 'closesettings':{
      settingsOpen=false;
      const sm=document.getElementById('settingsModalRoot');
      if(sm){sm.hidden=true;sm.innerHTML='';}
      if(data)render();
      else await refresh(true).catch(()=>{});
      break;}
    case 'togglesidebar':{setSidebarCollapsed(false);break;}
    case 'togglefullscreen':{window.apliotNative?.toggleFullScreen?.().catch?.(()=>{});break;}
    case 'navback':{if(settingsOpen){settingsOpen=false;const sm=document.getElementById('settingsModalRoot');if(sm){sm.hidden=true;sm.innerHTML='';}if(data)render();break;}await navigateHistory(-1);break;}
    case 'navforward':{await navigateHistory(1);break;}
    case 'tbofficeomni':{
      if((page==='office'||page==='skins')&&typeof officeState!=='undefined'){
        page='office';
        if(officeState.briefingTaskId&&typeof closeOfficeBriefing==='function')closeOfficeBriefing();
        officeState.omniCollapsed=!officeState.omniCollapsed;
        render();
      }else{
        assignment();
      }
      break;
    }
    case 'tbofficedrawer':{
      if((page==='office'||page==='skins')&&typeof officeState!=='undefined'){
        page='office';
        const opening=officeState.drawerCollapsed?!officeState.floatDrawerOpen:false;
        if(opening&&typeof setCtxPanelOpen==='function'&&isCtxPanelOpen())setCtxPanelOpen(false);
        if(officeState.drawerCollapsed)officeState.floatDrawerOpen=!officeState.floatDrawerOpen;
        else{officeState.drawerCollapsed=true;officeState.floatDrawerOpen=false;}
        render();
      }
      break;
    }
    case 'tbrightpanel':{
      const next=!isCtxPanelOpen();
      setCtxPanelOpen(next);
      if(next&&page==='office'&&typeof officeState!=='undefined'){
        officeState.drawerCollapsed=true;officeState.floatDrawerOpen=false;
      }
      render();
      if(next){
        if(typeof ctxPanelMode!=='undefined'&&ctxPanelMode==='browser'&&typeof ctxBrowserOpen!=='undefined'&&ctxBrowserOpen&&typeof resumeInlineBrowserView==='function'){
          resumeInlineBrowserView();
        }
        const scopeLine=typeof resolveActiveProjectLine==='function'?resolveActiveProjectLine():(line||'');
        ensureProjectArtifacts(scopeLine,true).catch(()=>{});
        if(scopeLine)ensureLineContextDetail(scopeLine).catch(()=>{});
      }
      break;
    }
    case 'tbctxmax':{
      if(typeof setCtxMaximized==='function'&&typeof isCtxMaximized==='function'){
        setCtxMaximized(!isCtxMaximized());
        if(typeof refreshContextSideHead==='function')refreshContextSideHead();
      }
      break;
    }
    case 'ctxfilewrap':{
      const next=!(typeof ctxFileWrap==='boolean'?ctxFileWrap:true);
      ctxFileWrap=next;
      try{localStorage.setItem('apliot.filePreviewWrap.v1',next?'1':'0');}catch{}
      const pane=document.getElementById('ctxPaneFile');
      const pre=pane?.querySelector?.('.ctx-code-pre');
      if(pre)pre.classList.toggle('is-wrap',next);
      const btn=pane?.querySelector?.('[data-cmd="ctxfilewrap"]');
      if(btn){
        btn.classList.toggle('is-active',next);
        btn.setAttribute('aria-pressed',next?'true':'false');
        btn.dataset.tip=next?'关闭自动换行':'开启自动换行';
      }
      break;
    }
    case 'ctxfilerefresh':{
      if(ctxFilePreview?.isWorkspaceFile&&ctxFilePreview.line&&ctxFilePreview.relPath){
        await openWorkspaceFilePreviewInline(ctxFilePreview.line,ctxFilePreview.relPath,{
          lineStart:ctxFilePreview.lineStart||0,
          lineEnd:ctxFilePreview.lineEnd||0,
        });
      }
      break;
    }
    case 'ctxpanel':{
      closeOverviewPopover();
      setCtxPanelOpen(true);
      if(page==='office'&&typeof officeState!=='undefined'){
        officeState.drawerCollapsed=true;officeState.floatDrawerOpen=false;
      }
      if(typeof setCtxPanelMode==='function')setCtxPanelMode('home');
      render();
      const scopeLine=typeof resolveActiveProjectLine==='function'?resolveActiveProjectLine():(line||'');
      await ensureProjectArtifacts(scopeLine,true);
      if(scopeLine)await ensureLineContextDetail(scopeLine);
      if(key==='files')document.getElementById('ctxSecFiles')?.scrollIntoView({block:'start'});
      else if(key==='tasks')document.getElementById('ctxSecTasks')?.scrollIntoView({block:'start'});
      break;
    }
    case 'jump':jump();break;
    case 'closemodal':close();break;
    case 'readerpanel':readerPanel=key==='audit'?'audit':'body';render();break;
    case 'mode':settingsOpen=false;await switchMainMode(key);break;
    case 'browserpool':{
      closeOverviewPopover();
      if(typeof openBrowserLive==='function')await openBrowserLive(key||'');
      else if(typeof openBrowserLiveModal==='function')await openBrowserLiveModal(key||'');
      break;
    }
    case 'browserscope':{
      const nextScope=String(key||'shared').trim().toLowerCase()==='line'?'line':'shared';
      try{
        const res=await api('/api/ui/prefs',{browser_slot_scope:nextScope});
        const applied=res?.ui_prefs?.browser_slot_scope||nextScope;
        if(res?.state){
          data=res.state;
          render();
        }else{
          if(data?.ui_prefs)data.ui_prefs.browser_slot_scope=applied;
          if(data?.browser_pool)data.browser_pool.slot_scope=applied;
          await refresh(true);
        }
        toast(applied==='shared'?'已切换：任务默认走右栏内置共享浏览器':'已切换：任务按项目隔离独立无头浏览器');
      }catch(err){
        toast(err?.message||'切换浏览器模式失败');
      }
      break;
    }
    case 'takeoverlive':{
      const [slot,...rest]=String(key||'').split(':');
      const tid=rest.join(':');
      const taskObj=tid?(data?.tasks||[]).find(x=>x.id===tid):null;
      const targetSlot=slot||taskObj?.takeover?.slot||'shared';
      if(typeof openBrowserLiveModal==='function'){
        await openBrowserLiveModal(targetSlot,tid?{taskId:tid,taskTitle:taskObj?.title||'',slot:targetSlot,blockedUrl:taskObj?.takeover?.blocked_url||''}:null);
      }
      break;
    }
    case 'takeovervisible':{
      const [slot]=String(key||'').split(':');
      const targetSlot=slot||'shared';
      await api('/api/browser/action',{slot:targetSlot,action:'visible'});
      await refresh(true);
      toast('已弹出 '+targetSlot+' 独立 Chrome 窗口，完成验证后点「我已完成，继续执行」');
      break;
    }
    case 'takeoverresume':{
      const tid=String(key||'').trim();
      if(tid)await submitOfficeSupplement(tid,'已完成专属浏览器人工验证/登录，请基于当前已放行的浏览器状态继续执行。');
      break;
    }
    case 'grantlocalbrowser':{
      const [tid,...domParts]=String(key||'').split(':');
      if(domParts.length>1&&(domParts[domParts.length-1]==='task_once'||domParts[domParts.length-1]==='remember_line')){
        domParts.pop();
      }
      const dom=domParts.join(':').trim();
      if(!tid)break;
      const tCur=(data?.tasks||[]).find(x=>x.id===tid);
      await api('/api/task/browser-grant',{
        id:tid,
        domain:dom,
        remember_in_line:triggerEl?.dataset?.remember==='1',
        ...(tCur?.revision!==undefined?{revision:tCur.revision}:{}),
      });
      await refresh(true);
      if(typeof refreshBotMatterDetailIfActive==='function')refreshBotMatterDetailIfActive(tid,{quiet:false,refreshWorkspace:true});
      toast(`已授权本任务通过受控本地浏览器访问 ${dom||'目标站点'}，正在恢复执行`);
      break;
    }
    case 'hostswitcher':{
      toggleHostSwitcherPopover(triggerEl);
      break;
    }
    case 'switchpeer':{
      await switchActivePeer(key);
      break;
    }
    case 'peerjumpitem':{
      const [pid,pkind,...idRest]=String(key||'').split(':');
      const iid=idRest.join(':');
      await switchActivePeer(pid);
      if(iid&&typeof openSession==='function'){
        await openSession(pkind||'task',iid);
      }
      break;
    }
    case 'connectpeer':{
      await openConnectPeerModal(key||'');
      break;
    }
    case 'scopedpairmodal':{
      await openScopedPairModal();
      break;
    }
    case 'removepeer':{
      if(!key)break;
      await api('/api/peers/remove',{id:key,revoke_inbound_sessions:true},{localHost:true});
      if(activePeerId===key){
        await switchActivePeer('');
      }else{
        await refreshPeersOverviewInBg(true);
        await refresh(true);
      }
      toast('已解除与该电脑的互联并吊销对应访问会话');
      break;
    }
    case 'discoverlanpeers':{
      await loadDevicesSecurityState(true,{discoverLan:true});
      toast(lanDiscoveredPeers.length?`已发现 ${lanDiscoveredPeers.length} 台局域网 Veeco 电脑`:'暂未在当前局域网发现其他未配对 Veeco 电脑');
      break;
    }
    case 'browserauthadd':{
      const domInp=document.getElementById('browserAuthDomainInput');
      const lineSel=document.getElementById('browserAuthLinePicker');
      const domVal=String(domInp?.value||'').trim();
      const lineVal=String(lineSel?.value||'personal').trim()||'personal';
      if(!domVal){toast('请输入要加入白名单的网站域名（如 github.com）');domInp?.focus();break;}
      const pol=await api('/api/browser/auth-policy/save',{line:lineVal,domain:domVal,channel:'ext_bridge'},{localHost:true});
      browserAuthPolicyState={
        ...browserAuthPolicyState,
        loaded:true,
        global_default_mode:String(pol?.global_default_mode||browserAuthPolicyState.global_default_mode),
        rules:Array.isArray(pol?.rules)?pol.rules:[],
        probe:pol?.probe||browserAuthPolicyState.probe,
      };
      if(domInp)domInp.value='';
      render();
      toast(`已在「${lineName(lineVal)}」记住本地浏览器授权域名 ${pol?.rule?.domain||domVal}`);
      break;
    }
    case 'browserauthdel':{
      const [bLine,...ridParts]=String(key||'').split(':');
      const rid=ridParts.join(':');
      if(!bLine||!rid)break;
      const pol=await api('/api/browser/auth-policy/delete',{line:bLine,id:rid},{localHost:true});
      browserAuthPolicyState={
        ...browserAuthPolicyState,
        loaded:true,
        rules:Array.isArray(pol?.rules)?pol.rules:[],
      };
      render();
      toast('已移除该域名白名单规则');
      break;
    }
    case 'browserextguide':{
      browserAuthPolicyState={...browserAuthPolicyState,guideOpen:!browserAuthPolicyState.guideOpen};
      render();
      break;
    }
    case 'browserextreveal':{
      const extDir=String(browserAuthPolicyState?.probe?.extension_dir||'').trim();
      if(window.apliotNative?.isNative&&extDir){
        await window.apliotNative.revealInFolder(extDir);
      }else{
        await api('/api/browser/ext/reveal',{},{localHost:true});
      }
      toast('已在 Finder 中定位扩展目录');
      break;
    }
    case 'browserauthprobe':{
      await loadDevicesSecurityState(true);
      toast(browserAuthPolicyState?.probe?.ext_connected?'扩展桥已连接就绪':'暂未检测到扩展连接，请确认已在浏览器加载扩展');
      break;
    }
    case 'setdevicename':{
      const curName=peersOverviewState.self?.display_name||localHostTerminal?.device_name||data?.terminal?.device_name||'';
      show('修改本机互联显示名称',form('deviceNameForm',field('本机名称','display_name',curName,true,false,'如：Mengtao 的 MacBook Pro'),appUiText('保存'),{compact:true}),{compact:true});
      const df=document.getElementById('deviceNameForm');
      if(df){
        df.addEventListener('submit',async ev=>{
          ev.preventDefault();
          ev.stopPropagation();
          const v=String(df.elements.display_name?.value||'').trim();
          if(!v)return;
          const r=await api('/api/device/identity',{display_name:v},{localHost:true});
          if(r?.terminal)localHostTerminal=r.terminal;
          if(r?.identity)peersOverviewState.self=r.identity;
          close();
          await refresh(true);
          toast('已更新本机多端互联显示名称');
        });
      }
      break;
    }
    case 'session':{
      settingsOpen=false;
      const targetAnchor=String(triggerEl?.dataset?.jumpAnchor||'').trim();
      const [sk,...rest]=String(key||'').split(':'),sid=rest.join(':');
      const sLine=(data?.tasks||[]).find(x=>x.id===sid)?.line||(data?.candidates||[]).find(x=>x.id===sid)?.line||'';
      for(const k of [...expandedOrgLists])if(k!=='__archived__'&&k!=='__recents__'&&k!=='__flat__'&&k!==sLine)expandedOrgLists.delete(k);
      await openSession(sk,sid,targetAnchor?{targetAnchor}:{});
      break;
    }
    case 'briefingmenu':{openBriefingMenu(key,triggerEl);break;}
    case 'msgmoremenu':{openMsgActionsMenu(key,triggerEl);break;}
    case 'toggleorg':{
      const wasOpen=triggerEl?.getAttribute('aria-expanded')==='true';
      manualOrgToggle.add(key);
      if(wasOpen)collapsedOrgs.add(key);
      else collapsedOrgs.delete(key);
      render();
      break;
    }
    case 'moreorg':{
      if(expandedOrgLists.has(key)){
        expandedOrgLists.delete(key);
      }else{
        if(key!=='__archived__'&&key!=='__recents__'){
          for(const k of [...expandedOrgLists])if(k!=='__archived__'&&k!=='__recents__')expandedOrgLists.delete(k);
        }
        expandedOrgLists.add(key);
      }
      render();
      break;
    }
    case 'togglearchived':showArchived=!showArchived;render();break;
    case 'archive':case 'unarchive':{
      const [akind,...rest]=String(key||'').split(':'),aid=rest.join(':');
      if(!akind||!aid)break;
      const willArchive=cmd==='archive';
      const finishArchiveUI=async()=>{
        data=await api('/api/state');
        if(willArchive){
          selected.delete(aid);
          clearLastChatViewIfMatches({id:aid});
          if(detailId===aid)leaveDetail();
          if(canvasTask?.id===aid)canvasTask=null;
          if(page==='session'&&sessionTarget?.id===aid){sessionTarget=null;sessionTaskDetail=null;editingTask=null;page=(typeof isMobileViewport==='function'&&isMobileViewport())?'mhome':'agent';if(page==='agent'){await ensureActiveThread(false,false);if(!activeThread)activeThread=makeDraftThread(line);}}
          if(page==='agent'&&activeThread?.id===aid){activeThread=null;await ensureActiveThread(false,false);if(!activeThread){if(typeof isMobileViewport==='function'&&isMobileViewport())page='mhome';else activeThread=makeDraftThread(line);}}
          else if(activeThread?.id===aid){activeThread=null;}
          if(typeof officeState!=='undefined'){
            if(officeState.briefingTaskId===aid)officeState.briefingTaskId='';
            if(officeState.selected?.id===aid){officeState.selected=null;officeState.taskDetail=null;officeState.floatDrawerOpen=false;}
          }
          render();toast('已归档并隐藏，可在左侧底部「已归档」恢复');
        }else{
          if(akind==='thread'&&activeThread?.id===aid)activeThread=await api('/api/agent/thread/'+aid);
          if(akind==='task'&&sessionTaskDetail?.id===aid){sessionTaskDetail=await api('/api/task/'+aid);if(page==='session')editingTask=sessionTaskDetail;}
          const hasArch=scoped(data.tasks).some(t=>t.archived_at)||scoped(data.candidates).some(c=>c.archived_at)||(data.agent_threads||[]).some(t=>t.archived_at&&(!line||!t.line||t.line===line));
          if(!hasArch)showArchived=false;
          render();toast('已恢复显示');
        }
      };
      try{
        await api('/api/archive',{kind:akind,id:aid,archived:willArchive});
        await finishArchiveUI();
      }catch(err){
        if(willArchive&&err?.status===409&&err?.data?.code==='active_daemons'){
          const runDms=err.data.running_daemons||[];
          veecoConfirmArchiveWithDaemons(runDms,{
            onKeepArchive:async()=>{await api('/api/archive',{kind:akind,id:aid,archived:true,force:true});await finishArchiveUI();},
            onStopAllAndArchive:async()=>{await api('/api/archive',{kind:akind,id:aid,archived:true,force:true});await finishArchiveUI();},
          });
        }else{
          throw err;
        }
      }
      break;}
    case 'quoteturn':{
      const [qTid,qRoundRaw,qRoleRaw]=String(key||'').split(':');
      const rno=Number(qRoundRaw||0);
      if(!qTid||!rno)break;
      const role=qRoleRaw==='user'?'user':'assistant';
      const detail=(sessionTaskDetail&&sessionTaskDetail.id===qTid)?sessionTaskDetail:null;
      const turns=Array.isArray(detail?.turns)?detail.turns:[];
      const uTurn=turns.find(tr=>tr.role==='user'&&Number(tr.round)===rno)||null;
      const aTurn=turns.find(tr=>tr.role==='assistant'&&Number(tr.round)===rno)||null;
      const uClean=String(typeof stripSystemContextFooter==='function'?stripSystemContextFooter(uTurn?.text||''):(uTurn?.text||'')).replace(/\s+/g,' ').trim();
      const aClean=String(aTurn?.text||'').replace(/[#*`>\n\r]+/g,' ').replace(/\s+/g,' ').trim();
      const excerpt=(role==='user'?(uClean||aClean):(aClean||uClean)).slice(0,260);
      const title=uClean?uClean.slice(0,60):`第 ${rno} 轮`;
      const hasFollowup=Boolean(document.getElementById('sessionFollowupForm'));
      const scope=hasFollowup?'followup':'supplement';
      if(typeof addComposerCtxItem==='function'){
        const added=addComposerCtxItem(scope,{
          kind:'quote',
          round:rno,
          role,
          title,
          label:`第 ${rno} 轮 · ${title}`,
          excerpt,
          anchor:`ses-r-${rno}`,
        },qTid);
        if(typeof syncComposerAttStripDom==='function')syncComposerAttStripDom(scope,qTid);
        toast(added?`已引用第 ${rno} 轮`:`第 ${rno} 轮已在引用列表`);
      }
      const inp=document.getElementById(hasFollowup?'sessionFollowupInput':'officeComposerInput');
      if(inp)inp.focus();
      break;
    }
    case 'copyturn':{
      const [cTid,cRoundRaw]=String(key||'').split(':');
      const rno=Number(cRoundRaw||0);
      const detail=(sessionTaskDetail&&sessionTaskDetail.id===cTid)?sessionTaskDetail:null;
      const aTurn=(detail?.turns||[]).find(tr=>tr.role==='assistant'&&Number(tr.round)===rno);
      const txt=String(aTurn?.text||'').trim();
      if(txt&&navigator.clipboard?.writeText){
        navigator.clipboard.writeText(txt).then(()=>toast(`已复制第 ${rno} 轮正文`)).catch(()=>toast('复制失败'));
      }
      break;
    }
    case 'forkturn':{
      const [fTid,fRoundRaw]=String(key||'').split(':');
      const rno=Number(fRoundRaw||0);
      if(!fTid||!rno)break;
      try{
        const res=await api('/api/task/fork',{id:fTid,round:rno});
        if(typeof _stateEtag!=='undefined')_stateEtag='';
        data=await fetchAppState({lite:true});
        if((page==='bot'||page==='today')&&typeof handleBotCommand==='function'){
          await handleBotCommand('botopentaskdetail',res.id,{dataset:{kind:'task'}});
        }else{
          await openSession('task',res.id);
        }
        toast(`已从第 ${rno} 轮开新分支（仅保留至此节点上下文）`);
        requestAnimationFrame(()=>{document.getElementById('sessionFollowupInput')?.focus();});
      }catch(err){
        toast(err?.message||'创建分支失败');
      }
      break;
    }
    case 'acktask':{
      if(!key)break;
      const ackTask=data?.tasks?.find(x=>x.id===key);
      await api('/api/task/ack',{id:key,acked:true,verify:true,verify_source:'manual'});
      if(typeof _stateEtag!=='undefined')_stateEtag='';
      notifyNativeNotchRefresh();
      data=await api('/api/state');
      if(typeof loadBotWorkspace==='function'&&typeof botState!=='undefined'&&botState.loaded){
        loadBotWorkspace(true,{quiet:true});
      }
      if(page==='session'&&sessionTaskDetail?.id===key){
        sessionTaskDetail=await api('/api/task/'+key);
        editingTask=sessionTaskDetail;
      }else if(detailId===key){
        editingTask=await api('/api/task/'+key);
      }
      if(page==='office'&&typeof officeState!=='undefined'){
        if(officeState.briefingTaskId===key&&typeof animateCloseOfficeBriefing==='function'){
          await animateCloseOfficeBriefing(true,ackTask);
        }else if(officeState.briefingTaskId===key){
          officeState.briefingTaskId='';
        }
        if(officeState.selected?.id===key){
          if(typeof isFloatInspector==='function'&&isFloatInspector()){
            officeState.selected=null;officeState.taskDetail=null;officeState.floatDrawerOpen=false;
          }else{
            officeState.taskDetail=await api('/api/task/'+key);
          }
        }
      }
      render();toast('✓ 已标为已读');
      break;}
    case 'ackall':{
      const ids=groups(page==='today'?todayScopeLine():undefined).done.filter(t=>!t.acked_at).map(t=>t.id);
      if(!ids.length)break;
      await api('/api/task/ack',{ids,acked:true,verify:true,verify_source:'manual'});
      if(typeof _stateEtag!=='undefined')_stateEtag='';
      notifyNativeNotchRefresh();
      data=await api('/api/state');
      if(typeof loadBotWorkspace==='function'&&typeof botState!=='undefined'&&botState.loaded){
        loadBotWorkspace(true,{quiet:true});
      }
      if(typeof officeState!=='undefined'){
        if(ids.includes(officeState.briefingTaskId))officeState.briefingTaskId='';
        if(officeState.selected&&ids.includes(officeState.selected.id)){
          officeState.selected=null;officeState.taskDetail=null;officeState.floatDrawerOpen=false;
        }
      }
      render();toast('✓ 已全部标为已读');
      break;}
    case 'theateropen':if(typeof selectOfficeItem==='function')selectOfficeItem('task',key,true);break;
    case 'newthread':{
      flushActiveNewChatDraft();
      autoAckActiveViewTask(true);
      if(typeof setCtxMaximized==='function')setCtxMaximized(false);
      settingsOpen=false;
      const useBotSingleEntry=(key!=='direct')&&(data?.bot?.single_entry!==false)&&(typeof botView==='function');
      if(useBotSingleEntry){
        const wasOnBotWithMsgs=page==='bot'&&typeof botState!=='undefined'&&Array.isArray(botState.thread?.messages)&&botState.thread.messages.length>0;
        sessionTarget=null;canvasTask=null;leaveDetail();page='bot';
        if(typeof botState!=='undefined'){
          if(line)botState.dispatchLine=line;
          botState.rightMode='chat';
          botState.selectedMatterId='';
          botState.selectedNodeId='';
          botState.activeDetail=null;
        }
        render();
        if(wasOnBotWithMsgs&&typeof handleBotCommand==='function'){
          handleBotCommand('botnewchat','');
        }else{
          if(typeof ensureBotThread==='function')ensureBotThread(false);
          if(typeof loadBotOverview==='function')loadBotOverview(true);
        }
        document.getElementById('agentInput')?.focus();
        break;
      }
      const alreadySameDraft=Boolean(page==='agent'&&activeThread?.isDraft&&(activeThread.line||'')===(line||''));
      if(!alreadySameDraft){
        activeThread=makeDraftThread(line);
      }
      sessionTarget=null;canvasTask=null;leaveDetail();page='agent';
      if(!alreadySameDraft)render();
      document.getElementById('agentInput')?.focus();break;
    }
    case 'thread':{
      flushActiveNewChatDraft();
      if(typeof setCtxMaximized==='function')setCtxMaximized(false);
      settingsOpen=false;
      if(typeof mobileCodexState!=='undefined')mobileCodexState.drawerOpen=false;
      const targetMsgId=String(triggerEl?.dataset?.jumpMsg||'').trim();
      if(modal.open)close();
      const thMeta=(data?.agent_threads||[]).find(x=>String(x.id)===String(key||''));
      if(line&&thMeta?.line&&thMeta.line!==line){line=thMeta.line;if(typeof resetOfficeDraftOnOrgSwitch==='function')resetOfficeDraftOnOrgSwitch();}
      const instantMatched=typeof syncSidebarActiveSelection==='function'&&syncSidebarActiveSelection('thread',String(key||''));
      const t=await api('/api/agent/thread/'+key);
      let collapsedAny=false;
      for(const k of [...expandedOrgLists])if(k!=='__archived__'&&k!=='__recents__'&&k!=='__flat__'&&k!==(t.line||'')){expandedOrgLists.delete(k);collapsedAny=true;}
      if(line&&t?.line&&t.line!==line){line=t.line;if(typeof resetOfficeDraftOnOrgSwitch==='function')resetOfficeDraftOnOrgSwitch();}
      activeThread=t;sessionTarget={kind:'thread',id:t.id};canvasTask=null;leaveDetail();page='agent';render({syncSidebarOnly:instantMatched&&!collapsedAny});
      if(targetMsgId&&typeof jumpToChatMessage==='function'){
        requestAnimationFrame(()=>{
          if(!jumpToChatMessage(targetMsgId,'chatScroll'))scrollChatBottom();
        });
      }else{
        scrollChatBottom();
      }
      break;
    }
    case 'prompt':await sendAgentMessage(key);break;
    case 'canvas':await openCanvas(key);break;
    case 'closecanvas':canvasTask=null;if(!detailId)editingTask=null;render();break;
    case 'summon':return command('tab',key);
    case 'org':{
      const headEl=triggerEl?.closest?.('.sb-org-head');
      const toggleEl=headEl?.querySelector?.('.sb-org-toggle');
      const wasOpen=toggleEl?toggleEl.getAttribute('aria-expanded')==='true':true;
      if(headEl&&key&&line===key){
        manualOrgToggle.add(key);
        if(wasOpen)collapsedOrgs.add(key);
        else collapsedOrgs.delete(key);
        render();
        break;
      }
      if(headEl&&key&&!wasOpen){
        manualOrgToggle.add(key);
        collapsedOrgs.delete(key);
      }
      flushActiveNewChatDraft();
      line=key;focusedId='';canvasTask=null;leaveDetail();selected.clear();if(typeof setCtxMaximized==='function')setCtxMaximized(false);if(typeof resetOfficeDraftOnOrgSwitch==='function')resetOfficeDraftOnOrgSwitch();
      if(page==='today'){todayLineFilter=key;}
      for(const k of [...expandedOrgLists])if(k!=='__archived__'&&k!=='__recents__'&&k!==key)expandedOrgLists.delete(k);
      if(page==='session'&&line){
        const curItem=data?.tasks?.find(x=>x.id===sessionTarget?.id)||data?.candidates?.find(x=>x.id===sessionTarget?.id);
        if(curItem&&curItem.line!==line){sessionTarget=null;sessionTaskDetail=null;page='agent';}
      }
      if(page==='agent'){
        if(activeThread?.isDraft){activeThread=makeDraftThread(line,activeThread.model,{execMode:activeThread.execMode,execEnv:activeThread.execEnv});}
        else{activeThread=null;await ensureActiveThread(true,false);if(!activeThread)activeThread=makeDraftThread(line);}
      }
      render();break;}
    case 'diyopen':
      if(modal.open)close();
      if(page==='office'&&typeof officeState!=='undefined'&&officeState.diyMode&&typeof exitDiyMode==='function'){exitDiyMode();break;}
      page='office';if(typeof enterDiyMode==='function')enterDiyMode();break;
    case 'diystation':if(modal.open)close();page='office';if(typeof enterDiyMode==='function'){officeState.diyTab='stations';if(key)officeState.diyEditStation=key;enterDiyMode();}break;
    case 'diydesk':if(modal.open)close();page='office';if(typeof enterDiyMode==='function'){officeState.diyTab='profiles';officeState.diyEditProfile=key||'codex';enterDiyMode();}break;
    case 'ceobatchconfirm':{
      const targetLine=key||line||defaultFallbackLine();
      const batch=scoped(data.candidates).filter(c=>(!targetLine||c.line===targetLine)&&!(data.weekly_packets||[]).some(p=>p.candidate===c.id));
      if(!batch.length){toast('当前没有可批量确认的非周报候选');break;}
      if(batch.some(c=>c.flow!=='archive')&&typeof ensureAgentReadyForAction==='function'){
        if(!ensureAgentReadyForAction('批量确认并派发前，请先开启至少 1 个本机 Agent',()=>command('ceobatchconfirm',key)))return;
      }
      await api('/api/confirm',{items:batch.map(x=>({id:x.id,version:x.version}))});
      selected.clear();close();data=await api('/api/state');
      if(typeof selectOfficeItem==='function')selectOfficeItem('task',batch[0].id);else render();
      toast(`✓ 已批量确认并派发 ${batch.length} 项任务`);
      break;}
    case 'officeassign':assignment(null,key);break;
    case 'officedispatch':{const [id,v]=key.split('@');if(previousMaterial.has(id)&&!modal.open){const current=data.candidates.find(x=>x.id===id);if(current)materialSheet(current);break;}
      const curCand=data.candidates.find(x=>x.id===id);
      if(curCand&&curCand.flow!=='archive'&&typeof ensureAgentReadyForAction==='function'){
        if(!ensureAgentReadyForAction('确认并派工前，请先开启至少 1 个本机 Agent',()=>command('officedispatch',key)))return;
      }
      try{await api('/api/confirm',{items:[{id,version:Number(v)}]});selected.clear();close();data=await api('/api/state');if(typeof selectOfficeItem==='function')selectOfficeItem('task',id);else render();toast('已确认派工');}
      catch(err){if(err.status!==409)throw err;close();await refresh();const fresh=data.candidates.find(x=>x.id===id);if(fresh)materialSheet(fresh);toast('材料已更新，请核对最新范围');}break;}
    case 'officetaskaction':{const [act,tid]=key.split(':');const t=await api('/api/task/'+tid);editingTask=t;if(typeof officeState!=='undefined')officeState.taskDetail=t;if(['pause','resume'].includes(act))await taskAction(act);else await command(act,tid);break;}
    case 'backdetail':{const back=detailReturn||'agent';leaveDetail();if(Object.hasOwn(menus,back))page=back;else{page='today';tab=back;}render();resetPageScroll();break;}
    case 'materials':if(c)materialSheet(c);else toast('材料已更新，请返回工作台');break;
    case 'evidence':{
      const [id,version,index]=key.split('@'),current=data.candidates.find(x=>x.id===id);
      if(!current||current.version!==Number(version)){toast('材料已更新，请重新选取线索');break;}
      const topic=issuePreview(linesOf(current)).find(x=>x.index===Number(index));
      if(topic)materialSheet(current,topic);
      break;}
    case 'dispatch':{const [id,v]=key.split('@');if(previousMaterial.has(id)&&!modal.open){const current=data.candidates.find(x=>x.id===id);if(current)materialSheet(current);break;}try{await accepted([{id,version:Number(v)}]);}
      catch(err){if(err.status!==409)throw err;close();await refresh();const fresh=data.candidates.find(x=>x.id===id);if(fresh)materialSheet(fresh);toast('材料已更新，请核对最新范围');}break;}
    case 'desktoplogin':await api('/api/desktop/session',{});await refresh();break;
    case 'reload':await refresh();break;
    case 'mobilemenu':show('工作视图',select('当前组织线','orgMenu',[['','全部组织线'],...linePairs()])+button('新建组织线','line')+button(appUiText('刷新'),'menurefresh'));setVal('orgMenu',page==='today'?todayScopeLine():line);modal.querySelector('[name=orgMenu]').onchange=e=>{close();command('org',e.target.value);};break;
    case 'menurefresh':close();await refresh();break;
    case 'focus':focusedId=key;tab='candidates';page='today';canvasTask=null;leaveDetail();if(modal.open)close();render();resetPageScroll();break;
    case 'assignnext':{const body=$('#assignform').elements.body;if(!body.value.trim()){body.reportValidity();body.focus();break;}modal.classList.add('review-step');modal.scrollTop=0;break;}
    case 'assignback':modal.classList.remove('review-step');break;
    case 'copy':{const tid=key||editingTask?.id;const botTl=(typeof botState!=='undefined'&&botState.activeDetail?.task_live?.task_id===tid&&botState.activeDetail.task_live.result_summary)?botState.activeDetail.task_live:null;const doc=editingTask?.id===tid&&editingTask.delivery?editingTask:(sessionTaskDetail?.id===tid&&sessionTaskDetail.delivery?sessionTaskDetail:(typeof officeState!=='undefined'&&officeState.taskDetail?.id===tid&&officeState.taskDetail.delivery?officeState.taskDetail:(botTl?{delivery:{body:botTl.result_summary}}:await api('/api/task/'+tid))));await navigator.clipboard.writeText(doc.delivery.body);toast('已复制交付正文');break;}
    case 'schednew':openScheduleModal({line:line||defaultFallbackLine()});break;
    case 'schedpreset':{
      const p=(typeof SCHEDULE_PRESETS!=='undefined'?SCHEDULE_PRESETS:[]).find(x=>x.id===key);
      openScheduleModal({preset:p,line:line||defaultFallbackLine()});
      break;}
    case 'schedfromsession':{
      const raw=String(key||'');
      const [sKind,sId]=raw.includes(':')?raw.split(':',2):['',''];
      let sTitle='',sLine=line||defaultFallbackLine(),sAgent='auto';
      if(sKind==='task'&&sId){
        const tObj=(data?.tasks||[]).find(x=>x.id===sId)||(sessionTaskDetail?.id===sId?sessionTaskDetail:null)||(editingTask?.id===sId?editingTask:null);
        sTitle=tObj?.title||'任务会话';
        sLine=tObj?.line||sLine;
        sAgent=tObj?.agent||'auto';
      }else if(sKind==='goal'&&sId){
        const gObj=(typeof _bgtGetGoal==='function'?_bgtGetGoal(sId):null)||(data?.goals||[]).find(x=>x.id===sId);
        sTitle=gObj?.title||'专项';
        sLine=gObj?.line||sLine;
      }else if(sKind==='thread'&&sId){
        const thObj=(data?.agent_threads||[]).find(x=>x.id===sId)||(activeThread?.id===sId?activeThread:null);
        sTitle=thObj?.title||'对话会话';
        sLine=thObj?.line||sLine;
        sAgent=(typeof resolveThreadExecState==='function'&&thObj)
          ?resolveThreadExecState(thObj,data?.agent_core,Boolean(thObj.isDraft||!thObj.id)).agent
          :(thObj?.execAgent||thObj?.exec_agent||'auto');
      }
      openScheduleModal({sessionKind:sKind,sessionId:sId,sessionTitle:sTitle,line:sLine,agent:sAgent,fromSession:true});
      break;}
    case 'schedselect':selectedScheduleId=key;page='schedules';render();break;
    case 'schedopen':selectedScheduleId=key;page='schedules';canvasTask=null;leaveDetail();if(modal.open)close();render();resetPageScroll();break;
    case 'schededit':{
      const sched=(data?.schedules||[]).find(x=>x.id===key);
      if(!sched)throw Error('定时任务不存在，请刷新');
      openScheduleModal({schedule:sched});
      break;}
    case 'schedtoggle':{
      const sched=(data?.schedules||[]).find(x=>x.id===key);
      if(!sched)throw Error('定时任务不存在，请刷新');
      const nextStatus=sched.status==='active'?'paused':'active';
      await api('/api/schedule/toggle',{id:sched.id,version:sched.version,status:nextStatus});
      if(modal.open)close();
      await refresh();
      toast(nextStatus==='paused'?'已暂停定时任务':'已恢复定时任务');
      break;}
    case 'schedrunnow':{
      const res=await api('/api/schedule/run_now',{id:key});
      await refresh();
      toast(res?.task_id?'已立即触发执行':'已触发定时任务');
      break;}
    case 'scheddelete':{
      const sched=(data?.schedules||[]).find(x=>x.id===key);
      if(!sched)throw Error('定时任务不存在，请刷新');
      show('删除定时任务',hint(sched.title)+hint('已触发生成的历史任务与记录将保留。')+`<div class="modal-actions"><button type="button" class="btn-ghost" data-close-modal="1">${appUiText('取消')}</button>`+button(appUiText('确认删除'),'scheddeleteconfirm',sched.id,'primary')+'</div>',{compact:true});
      break;}
    case 'scheddeleteconfirm':{
      await api('/api/schedule/delete',{id:key});
      if(selectedScheduleId===key)selectedScheduleId='';
      close();
      await refresh();
      toast('定时任务已删除');
      break;}
    case 'schedunlink':{
      const sf=$('#schedform');
      if(sf){
        sf.dataset.sessionKind='';
        sf.dataset.sessionId='';
        sf.querySelector('[data-sched-linked]')?.remove();
        const sm=sf.querySelector('[data-sched-row="session_mode"]');
        if(sm)sm.hidden=true;
      }
      break;}
    case 'schedupgrade':{
      const res=await api('/api/schedule/upgrade-workflow',{id:key});
      if(Array.isArray(res?.items))data.my_workflows=res.items;
      if(Array.isArray(res?.schedules))data.schedules=res.schedules;
      page='workflow';
      if(typeof myWorkflowsState!=='undefined'){
        myWorkflowsState.surface='my';
        myWorkflowsState.viewMode='canvas';
        if(res?.workflow){
          myWorkflowsState.activeId=res.workflow.id;
          myWorkflowsState.draft=JSON.parse(JSON.stringify(res.workflow));
          myWorkflowsState.dirty=false;
        }
      }
      render();
      resetPageScroll();
      toast('已升级为自定义流程，并保留原定时触发');
      break;}
    case 'tasksaveworkflow':{
      closeSessionMenu();
  closeAutopilotMenu();
      const res=await api('/api/my-workflows/from-task',{task_id:key});
      if(Array.isArray(res?.items))data.my_workflows=res.items;
      page='workflow';
      if(typeof myWorkflowsState!=='undefined'){
        myWorkflowsState.surface='my';
        myWorkflowsState.viewMode='canvas';
        if(res?.workflow){
          myWorkflowsState.activeId=res.workflow.id;
          myWorkflowsState.draft=JSON.parse(JSON.stringify(res.workflow));
          myWorkflowsState.dirty=false;
        }
      }
      render();
      resetPageScroll();
      toast('已将本次任务沉淀为自定义流程');
      break;}
    case 'autopilotmenu':{
      openAutopilotMenu(triggerEl);
      break;}
    case 'autopilotmode':{
      closeAutopilotMenu();
      const nextMode=key==='full_auto'?'full_auto':'checkpoint';
      const res=await api('/api/workflow/hub/autopilot',{autopilot_mode:nextMode});
      if(res?.workflow_hub)data.workflow_hub=res.workflow_hub;
      if(res?.autopilot_digest)data.autopilot_digest=res.autopilot_digest;
      render();
      toast(nextMode==='full_auto'?'已切换为「全自动托管」':'已切换为「关键点确认」');
      break;}
    case 'mwopenhub':{
      closeAutopilotMenu();
      page='workflow';
      if(typeof myWorkflowsState!=='undefined')myWorkflowsState.surface='system_hub';
      render();
      resetPageScroll();
      break;}
    case 'mwopenworkflow':
    case 'mwopengate':{
      page='workflow';
      if(typeof myWorkflowsState!=='undefined'){
        myWorkflowsState.surface='my';
        myWorkflowsState.viewMode=cmd==='mwopengate'?'runs':'canvas';
      }
      if(typeof _mwSelectWorkflow==='function')_mwSelectWorkflow(key);
      else render();
      resetPageScroll();
      break;}
    case 'todowfgateapprove':
    case 'todowfgatereject':{
      const [rid,rev]=String(key||'').split(':');
      const decision=cmd==='todowfgateapprove'?'approve':'reject';
      const res=await api('/api/my-workflows/run/decide',{run_id:rid,revision:Number(rev||1),decision,comment:''});
      if(Array.isArray(res?.items))data.my_workflows=res.items;
      if(Array.isArray(res?.pending_workflow_gates))data.pending_workflow_gates=res.pending_workflow_gates;
      if(res?.autopilot_digest)data.autopilot_digest=res.autopilot_digest;
      render();
      toast(decision==='approve'?'已放行该流程并继续执行':'已打回该审核节点');
      break;}
    case 'page':{
      flushActiveNewChatDraft();
      if(typeof setCtxMaximized==='function')setCtxMaximized(false);
      if(modal.open)close();
      if(key==='usage'){
        settingsSection='set-sec-usage';
        if(typeof isMobileViewport==='function'&&isMobileViewport()){
          settingsOpen=false;
          if(typeof officeState!=='undefined')officeState.theaterOpen=false;
          canvasTask=null;leaveDetail();page='settings';render();resetPageScroll();
        }else{
          settingsOpen=true;
          render();
        }
        if(typeof loadUsageSummary==='function')loadUsageSummary(usageViewState.days,usageViewState.line);
        break;
      }
      if(key==='skills'){
        settingsSection='set-sec-skills';
        if(typeof isMobileViewport==='function'&&isMobileViewport()){
          settingsOpen=false;
          if(typeof officeState!=='undefined')officeState.theaterOpen=false;
          canvasTask=null;leaveDetail();page='settings';render();resetPageScroll();
        }else{
          settingsOpen=true;
          render();
        }
        if(typeof loadSkills==='function')loadSkills(true);
        break;
      }
      if(key==='knowledge'){
        settingsSection='set-sec-knowledge';
        if(typeof isMobileViewport==='function'&&isMobileViewport()){
          settingsOpen=false;
          if(typeof officeState!=='undefined')officeState.theaterOpen=false;
          canvasTask=null;leaveDetail();page='settings';render();resetPageScroll();
        }else{
          settingsOpen=true;
          render();
        }
        break;
      }
      if(key==='settings'&&!(typeof isMobileViewport==='function'&&isMobileViewport())){
        if(!settingsOpen)settingsSection='set-sec-ai';
        settingsOpen=true;
        render();
        if(settingsSection==='set-sec-usage'&&typeof loadUsageSummary==='function')loadUsageSummary(usageViewState.days,usageViewState.line);
        if(settingsSection==='set-sec-skills'&&typeof loadSkills==='function')loadSkills(false);
        if(typeof maybeAutoSyncCliLogins==='function')maybeAutoSyncCliLogins(false);
        break;
      }
      settingsOpen=false;
      if(key==='skins'&&page==='skins'&&!triggerEl?.closest?.('.mc-drawer')){
        page='office';render();break;
      }
      if(typeof officeState!=='undefined'){
        officeState.theaterOpen=false;
        if(key==='skins'){
          officeState.diyMode=false;
          officeState.previewSkin=null;
          officeState.fullStage=false;
          if(document.fullscreenElement)document.exitFullscreen().catch(()=>{});
        }
      }
      canvasTask=null;leaveDetail();
      if(key==='agent'){
        await restoreLastChatView({allowSamePageNoop:true});
        break;
      }
      const resolvedKey=(key==='today'&&typeof botView==='function')?'bot':key;
      page=resolvedKey;
      if(resolvedKey==='bot'){
        if(typeof ensureBotThread==='function')ensureBotThread(false);
        if(typeof loadBotOverview==='function')loadBotOverview(true);
      }
      if(resolvedKey==='today')tab='all';
      if(resolvedKey==='team'&&typeof loadTeamOverview==='function')loadTeamOverview(false);
      if(resolvedKey==='settings'&&normalizeSettingsSection?.(settingsSection)==='set-sec-usage'&&typeof loadUsageSummary==='function')loadUsageSummary(usageViewState.days,usageViewState.line);
      if(resolvedKey==='settings'&&normalizeSettingsSection?.(settingsSection)==='set-sec-skills'&&typeof loadSkills==='function')loadSkills(false);
      render();resetPageScroll();
      break;}
    case 'tab':{settingsOpen=false;canvasTask=null;leaveDetail();
      if(typeof botView==='function'&&typeof botState!=='undefined'){
        page='bot';
        botState.bucket=key==='active'?'in_progress':(key==='done'?'completed':'action_required');
        botState.viewMode='kanban';
        render();
        if(typeof ensureBotThread==='function')ensureBotThread(false);
        if(typeof loadBotOverview==='function')loadBotOverview(true);
        refresh(true);break;
      }
      page='today';tab=key;selected.clear();
      const item=key==='active'&&groups(todayScopeLine()).active[0];
      if(item)await showTask(item.id);else render();
      refresh(true);break;}
    case 'resumetask':{
      if(!key)break;
      const fresh=await api('/api/task/'+key);
      await api('/api/task/action',{id:key,revision:fresh.revision,action:'resume'});
      if(typeof liveTaskStreams!=='undefined')liveTaskStreams.delete(key);
      data=await api('/api/state');
      if(editingTask?.id===key)editingTask=await api('/api/task/'+key);
      if(typeof refreshBotMatterDetailIfActive==='function')refreshBotMatterDetailIfActive(key,{quiet:false,refreshWorkspace:true});
      render();
      toast(/回执|核实|核对|发布/.test(fresh.reason||'')?'已重新发起回执核对':'已恢复任务执行');
      scheduleNextRefresh();
      break;}
    case 'retrystage':{
      if(!key)break;
      const [tid,observedStage,observedRevision,...parts]=String(key).split(':');
      const runner=parts.join(':').trim();
      const stage=Number(observedStage), revision=Number(observedRevision);
      if(!tid||!observedStage||!observedRevision||!Number.isInteger(stage)||!Number.isInteger(revision))throw Error('当前节点信息失效，请刷新后重试');
      const fresh=await api('/api/task/'+tid);
      if(fresh.status!=='blocked'||Number(fresh.stage)!==stage||Number(fresh.revision)!==revision)throw Error('当前节点状态已变化，请刷新后重试');
      await api('/api/task/action',{id:tid,revision,expected_stage:stage,action:'retry_stage',...(runner?{runner}:{})});
      if(typeof liveTaskStreams!=='undefined')liveTaskStreams.delete(tid);
      data=await api('/api/state');
      if(editingTask?.id===tid)editingTask=await api('/api/task/'+tid);
      if(typeof refreshBotMatterDetailIfActive==='function')refreshBotMatterDetailIfActive(tid,{quiet:false,refreshWorkspace:true});
      render();toast('已恢复当前受阻节点，前序产物与阶段计划保留');
      scheduleNextRefresh();break;}
    case 'retryreview':{
      if(!key)break;
      const [tid,observedStage,observedRevision,...parts]=String(key).split(':');
      const altRunner=parts.join(':').trim();
      const stage=Number(observedStage), revision=Number(observedRevision);
      if(!tid||!observedStage||!observedRevision||!Number.isInteger(stage)||!Number.isInteger(revision))throw Error('当前验收节点信息失效，请刷新');
      const fresh=await api('/api/task/'+tid);
      if(fresh.status!=='blocked'||Number(fresh.stage)!==stage||Number(fresh.revision)!==revision)throw Error('当前验收节点状态已变化，请刷新');
      const payload={id:tid,revision,expected_stage:stage,action:'retry_review',...(altRunner?{runner:altRunner}:{})};
      await api('/api/task/action',payload);
      if(typeof liveTaskStreams!=='undefined')liveTaskStreams.delete(tid);
      data=await api('/api/state');
      if(editingTask?.id===tid)editingTask=await api('/api/task/'+tid);
      if(typeof refreshBotMatterDetailIfActive==='function')refreshBotMatterDetailIfActive(tid,{quiet:false,refreshWorkspace:true});
      render();
      const altLbl=altRunner&&typeof agentDisplayLabel==='function'?agentDisplayLabel(altRunner):altRunner;
      toast(altRunner?`已切换至 ${altLbl} 仅重试验收节点`:'已重新入队仅重试验收节点');
      scheduleNextRefresh();
      break;}
    case 'line':if(typeof closeApPicker==='function')closeApPicker();closeOrgViewMenu();openLineModal(null);break;
    case 'linecfg':{closeOrgMenu();const targetLine=data.lines.find(l=>l.id===key);if(!targetLine)throw Error('项目不存在，请刷新');openLineModal(targetLine);break;}
    case 'clearlinedefault':{
      lineModalState.defaultAgent='';
      lineModalState.defaultModelParams={};
      const trig=document.querySelector('[data-picker-trigger="lineDefaultExec"]');
      if(trig&&typeof syncExecCascadeTrigger==='function'){
        syncExecCascadeTrigger(trig,'none',typeof emptyModelParams==='function'?emptyModelParams():{});
      }
      const clrBtn=document.getElementById('lineDefaultClearBtn');
      if(clrBtn)clrBtn.hidden=true;
      break;}
    case 'orgmenu':{openOrgMenu(key,triggerEl);break;}
    case 'orgnewthread':{
      flushActiveNewChatDraft();
      closeOrgMenu();
      if(modal.open)close();
      if(!key)break;
      line=key;
      collapsedOrgs.delete(key);
      if(typeof officeState!=='undefined')officeState.theaterOpen=false;
      const useBotSingleEntry=(data?.bot?.single_entry!==false)&&(typeof botView==='function');
      if(useBotSingleEntry){
        sessionTarget=null;canvasTask=null;leaveDetail();page='bot';
        if(typeof botState!=='undefined'){
          botState.dispatchLine=key;
          botState.line=key;
          botState.softLinePrefDismissed=false;
          if(typeof _botSaveMemberViewPref==='function')_botSaveMemberViewPref(botState.activeBotId);
          botState.rightMode='chat';
          botState.selectedMatterId='';
          botState.selectedNodeId='';
          botState.activeDetail=null;
        }
        render();resetPageScroll();
        if(typeof ensureBotThread==='function')ensureBotThread(false);
        if(typeof loadBotOverview==='function')loadBotOverview(true);
        setTimeout(()=>document.getElementById('agentInput')?.focus(),20);
        break;
      }
      const alreadySameDraft=Boolean(page==='agent'&&activeThread?.isDraft&&(activeThread.line||'')===key);
      sessionTarget=null;canvasTask=null;leaveDetail();page='agent';
      if(!alreadySameDraft){
        activeThread=makeDraftThread(key);
        render();resetPageScroll();
      }
      setTimeout(()=>document.getElementById('agentInput')?.focus(),20);
      break;}
    case 'copyorgname':{
      closeOrgMenu();
      const targetLine=data.lines.find(l=>l.id===key);
      if(!targetLine)break;
      await navigator.clipboard.writeText(targetLine.name);
      toast('已复制项目名称：'+targetLine.name);
      break;}
    case 'renameorg':{
      closeOrgMenu();
      const targetLine=data?.lines?.find(l=>l.id===key);
      if(!targetLine){toast('项目不存在，请刷新');break;}
      openRenameModal('line',targetLine.id,targetLine.name,'重命名项目','输入新的项目名称…',60);
      break;}
    case 'renameitem':{
      closeItemMenu();
      closeSessionMenu();
  closeAutopilotMenu();
      const found=findSidebarItem(key);
      if(!found){toast('该条目不存在或已删除');break;}
      const {kind,id,item}=found;
      const modalTitle=kind==='thread'?'重命名会话':(kind==='candidate'?'重命名待确认项':'重命名任务');
      openRenameModal(kind,id,item.title||'',modalTitle,'输入新的名称…',kind==='thread'?120:180);
      break;}
    case 'revealorgdir':{
      closeOrgMenu();
      const targetLine=data.lines.find(l=>l.id===key);
      const dirPath=targetLine?.context?.root_path||targetLine?.context?.managed_root_path||'';
      if(!dirPath){toast('暂无目录路径');break;}
      if(window.apliotNative?.revealInFolder){
        await window.apliotNative.revealInFolder(dirPath);
      }else{
        await navigator.clipboard.writeText(dirPath);
        toast('已复制目录路径：'+dirPath);
      }
      break;}
    case 'deleteorg':{
      closeOrgMenu();
      const targetLine=data.lines.find(l=>l.id===key);
      if(!targetLine)break;
      if(targetLine.id==='personal'){toast('默认项目「个人工作」不可删除');break;}
      const lineTasks=(data?.tasks||[]).filter(t=>t.line===targetLine.id);
      const liveCount=lineTasks.filter(t=>['running','queued','publishing','remote'].includes(t.status)).length;
      const lineThreads=(data?.agent_threads||[]).filter(t=>t.line===targetLine.id).length;
      const warnParts=[];
      if(liveCount)warnParts.push(`将立即中止 ${liveCount} 个进行中任务`);
      if(lineTasks.length||lineThreads)warnParts.push(`清理 ${lineTasks.length} 条任务与 ${lineThreads} 条会话记录`);
      const detailTxt=warnParts.length?warnParts.join('，')+'。':'';
      show('删除项目',hint(`确认永久删除项目「${targetLine.name}」？${detailTxt}本地硬盘目录不会被删除，此操作不可撤销。`)+
        `<div class="modal-actions"><button type="button" class="btn-ghost" data-close-modal="1">${appUiText('取消')}</button>${button(appUiText('确认删除'),'deleteorgconfirm',targetLine.id,'btn-danger')}</div>`,{compact:true});
      break;}
    case 'deleteorgconfirm':{
      const res=await api('/api/line/delete',{line:key,force:true});
      data=res.state;
      if(line===key)line='';
      if(todayLineFilter===key)todayLineFilter='';
      clearLastChatViewIfMatches({lineId:key});
      collapsedOrgs.delete(key);
      expandedOrgLists.delete(key);
      manualOrgToggle.delete(key);
      if(detailId&&!(data.tasks||[]).some(x=>x.id===detailId))leaveDetail();
      if(canvasTask&&!(data.tasks||[]).some(x=>x.id===canvasTask.id))canvasTask=null;
      if(sessionTarget?.id&&!(data.tasks||[]).some(x=>x.id===sessionTarget.id)&&!(data.candidates||[]).some(x=>x.id===sessionTarget.id)){
        sessionTarget=null;sessionTaskDetail=null;editingTask=null;
        if(page==='session')page=(typeof isMobileViewport==='function'&&isMobileViewport())?'mhome':'bot';
      }
      if(typeof officeState!=='undefined'){
        if(officeState.omniLine===key)officeState.omniLine=null;
        if(officeState.briefingTaskId&&!(data.tasks||[]).some(x=>x.id===officeState.briefingTaskId))officeState.briefingTaskId='';
        if(officeState.selected?.id&&!(data.tasks||[]).some(x=>x.id===officeState.selected.id)&&!(data.candidates||[]).some(x=>x.id===officeState.selected.id)){
          officeState.selected=null;officeState.taskDetail=null;officeState.floatDrawerOpen=false;
        }
      }
      if(activeThread?.line===key|| (activeThread?.id&&!(data.agent_threads||[]).some(x=>x.id===activeThread.id))){
        activeThread=makeDraftThread(line);
      }
      close();render();
      toast('已删除项目：'+(res.name||key));
      break;}
    case 'deleteitem':{
      closeOrgMenu();
      closeSessionMenu();
  closeAutopilotMenu();
      closeBriefingMenu();
      const [dkind,...rest]=String(key||'').split(':'),did=rest.join(':');
      if(!dkind||!did)break;
      const item=dkind==='thread'
        ?(data?.agent_threads||[]).find(x=>x.id===did)
        :(dkind==='candidate'
          ?(data?.candidates||[]).find(x=>x.id===did)
          :(data?.tasks||[]).find(x=>x.id===did));
      if(!item){toast('该条目不存在或已删除');break;}
      const isLive=dkind==='task'&&['running','queued','publishing','remote'].includes(item.status);
      const labelKind=dkind==='thread'?appUiText('会话'):(dkind==='candidate'?'待确认项':appUiText('任务'));
      const warnTxt=isLive?'该任务正在推进中，确认后将立即中止并永久删除，不可撤销。':'删除后将清除相关记录，不可撤销（本地项目目录文件不会被删除）。';
      show(`删除${labelKind}`,hint(`确认删除${labelKind}「${item.title||did}」？${warnTxt}`)+
        `<div class="modal-actions"><button type="button" class="btn-ghost" data-close-modal="1">${appUiText('取消')}</button>${button(isLive?'中止并删除':appUiText('确认删除'),'deleteitemconfirm',`${dkind}:${did}`,'btn-danger')}</div>`,{compact:true});
      break;}
    case 'deleteitemconfirm':{
      const [dkind,...rest]=String(key||'').split(':'),did=rest.join(':');
      if(!dkind||!did)break;
      const res=await api('/api/item/delete',{kind:dkind,id:did});
      data=res.state;
      selected.delete(did);
      clearLastChatViewIfMatches({id:did});
      if(detailId===did)leaveDetail();
      if(canvasTask?.id===did)canvasTask=null;
      if(editingTask?.id===did)editingTask=null;
      if(sessionTarget?.id===did){
        sessionTarget=null;sessionTaskDetail=null;
        if(page==='session')page=(typeof isMobileViewport==='function'&&isMobileViewport())?'mhome':'bot';
      }
      if(activeThread?.id===did){
        activeThread=null;
        if(page==='agent'){
          await ensureActiveThread(false,false);
          if(!activeThread)activeThread=makeDraftThread(line);
        }
      }
      if(typeof officeState!=='undefined'){
        if(officeState.briefingTaskId===did)officeState.briefingTaskId='';
        if(officeState.selected?.id===did){
          officeState.selected=null;officeState.taskDetail=null;officeState.floatDrawerOpen=false;officeState.theaterOpen=false;
        }
      }
      const hasArch=scoped(data.tasks).some(t=>t.archived_at)||scoped(data.candidates).some(c=>c.archived_at)||(data.agent_threads||[]).some(t=>t.archived_at&&(!line||!t.line||t.line===line));
      if(!hasArch)showArchived=false;
      close();render();
      toast(res.was_active?'已中止并删除任务':(dkind==='thread'?'已删除会话':(dkind==='candidate'?'已删除待确认项':'已删除任务')));
      break;}
    case 'linemodaltab':{
      const nextTab=key==='import'?'import':'manual';
      lineModalState.tab=nextTab;
      modal.classList.toggle('is-import',nextTab==='import');
      const man=document.getElementById('lineManualPane');
      const imp=document.getElementById('lineImportPanel');
      if(man)man.hidden=nextTab==='import';
      if(imp)imp.hidden=nextTab!=='import';
      modal.querySelectorAll('.line-modal-tabs .lw-wizard-tab').forEach(btn=>{
        const on=btn.dataset.key===nextTab;
        btn.classList.toggle('is-active',on);
        btn.setAttribute('aria-selected',on?'true':'false');
      });
      if(nextTab==='import'){
        await loadDiscoveredProjects();
        setTimeout(()=>document.getElementById('lineImpSearch')?.focus(),20);
      }else{
        setTimeout(()=>modal.querySelector('#lineform [name=name]')?.focus(),20);
      }
      break;}
    case 'clearimpsearch':{
      lineModalState.query='';
      const inp=document.getElementById('lineImpSearch');
      if(inp){inp.value='';inp.focus();}
      renderLineImportPanel({resetScroll:true});
      break;}
    case 'toggleimpall':{
      const vis=filteredDiscoveredProjects().filter(it=>!it.already_imported);
      const allOn=vis.length>0&&vis.every(it=>lineModalState.selected.has(it.root_path));
      for(const it of vis){
        if(allOn)lineModalState.selected.delete(it.root_path);
        else lineModalState.selected.add(it.root_path);
      }
      renderLineImportPanel();
      break;}
    case 'clearimpsel':{
      lineModalState.selected.clear();
      renderLineImportPanel();
      break;}
    case 'refreshdiscover':{await loadDiscoveredProjects();break;}
    case 'importprojects':{
      const picked=(lineModalState.items||[]).filter(it=>!it.already_imported&&lineModalState.selected.has(it.root_path))
        .map(it=>({root_path:it.root_path,name:it.name}));
      if(!picked.length){toast('请至少选择一个项目');break;}
      const res=await api('/api/line/import',{items:picked});
      data=res.state;
      const importedCount=res.imported?.length||0;
      const firstImportedId=res.imported?.[0]?.id||'';
      if(firstImportedId){
        line=firstImportedId;
        collapsedOrgs.delete(line);
        if(typeof officeState!=='undefined')officeState.omniLine=line;
      }
      const botSync=typeof syncBotAfterLineMutation==='function'
        ?syncBotAfterLineMutation({createdLineId:firstImportedId})
        :{switched:false,boundLocked:false};
      close();render();
      toast(botSync?.boundLocked
        ?`已导入 ${importedCount} 个项目 · 当前 Bot 仅显示绑定项目，切到「全部 Bot」或主 Bot 可查看`
        :`已导入 ${importedCount} 个项目`);
      break;}
    case 'openlinekb':{if(key)line=key;close();page='knowledge';render();resetPageScroll();break;}
    case 'picklinedir':{
      if(!window.apliotNative?.pickDirectory){toast('请在桌面端使用目录选择器，或直接粘贴目录路径');break;}
      const res=await window.apliotNative.pickDirectory('选择项目根目录');
      if(res?.ok&&res.path){
        const pathEl=modal.querySelector('#lineform [name="root_path"]');
        const nameEl=modal.querySelector('#lineform [name="name"]');
        if(pathEl)pathEl.value=res.path;
        if(nameEl&&!String(nameEl.value||'').trim()){
          const seg=res.path.replace(/\/+$/,'').split('/').pop()||'';
          if(seg)nameEl.value=seg;
        }
      }
      break;}
    case 'goal':if(typeof openGoalNewModal==='function')openGoalNewModal(line);break;
    case 'goaldirectsave':{
      const formEl=document.getElementById('goalProposeIntentForm');
      if(!formEl)break;
      const fd=new FormData(formEl);
      const intent=String(fd.get('intent')||'').trim();
      if(!intent){toast('请填写一句话目标');formEl.querySelector('[name=intent]')?.focus();break;}
      const targetLine=String(fd.get('line')||line||defaultFallbackLine());
      const due=String(fd.get('due')||'').trim();
      const firstLine=intent.split(/\r?\n/)[0].trim();
      await api('/api/goal',{line:targetLine,title:firstLine.slice(0,180),metric:intent.slice(0,1000),due});
      data=await api('/api/state');
      close();
      page='projects';
      render();
      toast('已保存目标');
      break;
    }
    case 'goaldetail':if(typeof openGoalDetailModal==='function')await openGoalDetailModal(key);break;
    case 'goaledit':if(typeof openGoalEditModal==='function')await openGoalEditModal(key);break;
    case 'goalaction':{
      const [act,gid]=String(key||'').split(':');
      if(act&&gid&&typeof runGoalAction==='function')await runGoalAction(act,gid);
      break;
    }
    case 'goalreopen':if(typeof runGoalAction==='function')await runGoalAction('reopen',key);break;
    case 'new':assignment();break;
    case 'goalplan':await api('/api/goal/plan',{id:key});page='today';tab='candidates';await refresh();toast('已接收目标拆解请求');break;
    case 'newgoal':assignment(data.goals.find(g=>g.id===key));break;
    case 'edit':editCandidate(c);break;
    case 'candidate':show('确认任务范围',chips(lineName(c.line),flows[c.flow])+'<h2>'+esc(c.title)+'</h2><pre>'+esc(c.body)+'</pre><h3>验收条件</h3>'+hint(c.criteria)+hint('执行 · '+(c.flow==='archive'?appUiText('本机'):names[c.agent]+' / '+names[c.reviewer])+'　交付 · '+targetName(c.target))+button('确认并录入','single',c.id,'primary'));modal.dataset.version=c.version;{const past=data.patterns.find(x=>x.line===c.line&&x.flow===c.flow);if(past)modal.querySelector('[data-cmd=single]').insertAdjacentHTML('beforebegin',hint('同线同类任务近 30 天交付 '+past.total+' 项，曾返工 '+past.reworked+' 项。'));}modal.querySelector('[data-cmd=single]').insertAdjacentHTML('beforebegin','<details><summary>记录我的判断（可选）</summary>'+select('预计验收','prediction',[['',appUiText('跳过')],['一次通过','一次通过'],['需要返工','需要返工']])+field('我关注的信号','signal','',false,false)+'</details>');break;
    case 'single':await accepted([{id:key,version:Number(modal.dataset.version),prediction:modal.querySelector('[name=prediction]').value,signal:modal.querySelector('[name=signal]').value}]);break;
    case 'batch':{const items=data.candidates.filter(c=>selected.has(c.id));if(new Set(items.map(c=>c.line)).size!==1)throw Error('请勾选同一组织线的候选');show('确认所选范围',items.map(c=>'<div class="block"><b>'+esc(c.title)+'</b>'+hint(c.criteria)+hint('交付 · '+targetName(c.target))+'</div>').join('')+button('确认并录入 '+items.length+' 项','commitbatch','','primary'));modal.dataset.batch=JSON.stringify(items.map(c=>({id:c.id,version:c.version})));break;}
    case 'commitbatch':await accepted(JSON.parse(modal.dataset.batch));break;
    case 'ignore':
    case 'botdismisscand':{
      if(!c)break;
      await api('/api/candidate/ignore',{id:key,version:c.version});
      selected.delete(key);
      if(page==='session'&&sessionTarget?.id===key){sessionTarget=null;page=(typeof isMobileViewport==='function'&&isMobileViewport())?'mhome':'bot';}
      const activeCandFp='cand:'+String(key||'').trim();
      const matchedMat=(typeof botState!=='undefined'&&botState.selectedMatterId&&Array.isArray(botState.workspace?.matters))
        ?botState.workspace.matters.find(m=>m&&m.id===botState.selectedMatterId)
        :null;
      const isViewingIgnoredCand=typeof botState!=='undefined'&&(
        botState.selectedTaskId===key
        ||String(botState.activeDetail?.matter?.source_fingerprint||'')===activeCandFp
        ||String(matchedMat?.source_fingerprint||'')===activeCandFp
      );
      if((page==='bot'||page==='today')&&isViewingIgnoredCand){
        botState.rightMode='chat';
        botState.selectedTaskId='';
        botState.selectedTaskKind='task';
        botState.selectedMatterId='';
        botState.activeDetail=null;
      }
      await refresh();
      if((page==='bot'||page==='today')&&typeof loadBotWorkspace==='function')await loadBotWorkspace(true,{fresh:true,quiet:true});
      break;
    }
    case 'botconfirmcand':{
      if(!c)break;
      const ver=Number(triggerEl?.dataset?.ver||c.version||1);
      await accepted([{id:key,version:ver}]);
      break;
    }
    case 'reporthistory':
    case 'amendacceptance':{
      const peer=activePeerId;
      const t=sessionTaskDetail?.id===key?sessionTaskDetail:await api('/api/task/'+encodeURIComponent(key));
      if(activePeerId!==peer)return;
      if(cmd==='reporthistory'){
        const turns=(t.turns||[]).filter(turn=>turn.role==='assistant'&&turn.text);
        const reports=turns.map(turn=>`<details open><summary>第 ${Number(turn.round)} 轮 · ${esc(turn.agent||'')}</summary>
          <pre class="task-report-text">${esc(turn.text)}</pre></details>`).join('');
        const files=(t.artifacts||[]).map(file=>`<button type="button" class="chip" data-cmd="ctxpreviewartifact" data-peer-id="${esc(peer)}" data-key="${esc(file.id)}">第 ${Number(file.round)} 轮 · ${esc(file.name)}</button>`).join('');
        show('完整交付与文件',files+reports+(t.delivery?.body&&!turns.some(x=>x.text===t.delivery.body)?
          `<pre class="task-report-text">${esc(t.delivery.body)}</pre>`:''));
        break;
      }
      const version=t.acceptance?.version||0;
      const choices=(t.phases||[]).map((name,i)=>['独立验收','验收','测试与验收','核对原文'].includes(name)||t.stage_specs?.[i]?.role==='review'?'':
        `<label><input type="radio" name="affectedStage" value="${i}"> ${esc(name)}</label>`).join('');
      show('增补验收 · v'+version+' → v'+(version+1),`
        <details><summary>原目标与现有验收条件</summary><pre class="task-report-text">${esc(t.acceptance?.original?.body||t.turns?.[0]?.text||t.body)}
${esc(t.criteria||'')}</pre></details>
        <fieldset><legend>受影响阶段</legend>${choices}</fieldset>
        <label>新增条件与证据要求<textarea id="extraCriterion" maxlength="1200" rows="4"></textarea></label>
        <p>确认后更新正式条件。已完成且可独立复验的任务只重验受影响阶段，其他任务等待后续验收，不打断当前执行。</p>
        <button type="button" class="primary" id="confirmCriterion">确认增补</button>`);
      const buttonEl=modal.querySelector('#confirmCriterion');
      buttonEl.onclick=async()=>{
        const stage=modal.querySelector('[name=affectedStage]:checked');
        const condition=modal.querySelector('#extraCriterion').value.trim();
        if(!stage||!condition){toast('请选择阶段并填写条件');return;}
        if(peer!==activePeerId){close();return;}
        buttonEl.disabled=true;
        try{
          const result=await api('/api/task/acceptance',{id:key,confirmed:true,condition,
            stage:Number(stage.value),base_version:version,revision:t.revision});
          if(peer!==activePeerId||!buttonEl.isConnected)return;
          close();
          toast(result.queued?'已更新验收条件，独立复验已排队':'已更新验收条件，等待后续独立验收');
          await fetchSessionTaskDetail(key,true);
        }catch(e){buttonEl.disabled=false;toast(e.message);}
      };
      break;
    }
    case 'retrytaskdetail':await fetchSessionTaskDetail(key,true);break;
    case 'task':await showTask(key);break;
    case 'pause':case 'resume':await taskAction(cmd);break;
    case 'stoptask':await stopTaskById(key||editingTask?.id||sessionTarget?.id);break;
    case 'stopchat':
      currentComposerFlight()?.controller?.abort();
      if(agentChatAbort){agentChatAbort.abort();agentChatAbort=null;}
      isChatSending=false;
      if(typeof clearBotThinkingState==='function')clearBotThinkingState();
      render();
      toast('已停止回复');
      break;
    case 'stopline':{
      closeOrgMenu();
      const res=await api('/api/line/stop',{line:key});
      if(res?.state)data=res.state;
      else data=await api('/api/state');
      const activeTid=sessionTarget?.id||(typeof officeState!=='undefined'?officeState.taskDetail?.id:'')||editingTask?.id;
      if(activeTid&&(res?.stopped_task_ids||[]).includes(activeTid)){
        try{
          const fresh=await api('/api/task/'+activeTid);
          if(sessionTarget?.id===activeTid)sessionTaskDetail=fresh;
          if(typeof officeState!=='undefined'&&officeState.taskDetail?.id===activeTid)officeState.taskDetail=fresh;
          if(editingTask?.id===activeTid)editingTask=fresh;
        }catch{}
      }
      if(page!=='office'||typeof patchOfficeInPlace!=='function'||!patchOfficeInPlace())render();
      toast(res?.count?`已停止 ${res.count} 项运行中任务`:'该项目当前没有进行中任务');
      scheduleNextRefresh();
      break;
    }
    case 'priority':show('调整优先级',form('priorityform',select(appUiText('优先级'),'priority',[[2,appUiText('高')],[1,'普通'],[0,appUiText('低')]]),appUiText('保存'),{compact:true}),{compact:true});setVal('priority',editingTask.priority);break;
    case 'wait':{
      const wt=editingTask||sessionTaskDetail;
      if(!wt)break;
      editingTask=wt;
      show('等待条件',form('waitform',select('唤醒来源','source',[['','按时间复查'],...data.sources.filter(s=>s.line===wt.line&&s.enabled).map(s=>[s.id,s.name])])+'<label>复查时间<input name="date" type="datetime-local"></label>'+hint('来源更新需包含此任务标识 [task:'+wt.id+']。'),'保存并等待',{compact:true}),{compact:true});
      break;}
    case 'material':show('补充任务资料',form('materialform',field('资料正文','body','',true),'保存资料',{compact:true}),{compact:true});break;
    case 'reference':{
      const rt=editingTask||sessionTaskDetail;
      if(!rt)break;
      editingTask=rt;
      show('授权本任务引用',form('referenceform',select('选择具体笔记','note',data.notes.map(n=>[n.id,lineName(n.line)+' · '+n.body.split('\n')[0]])),'引用此笔记',{compact:true}),{compact:true});
      break;}
    case 'download':{
      const targetTask=(editingTask?.delivery?editingTask:null)||(sessionTaskDetail?.delivery?sessionTaskDetail:null)||(key?await api('/api/task/'+key):null);
      if(!targetTask?.delivery?.body){toast('暂无可下载的交付正文');break;}
      const blob=URL.createObjectURL(new Blob([targetTask.delivery.body],{type:'text/plain;charset=utf-8'}));
      const a=document.createElement('a');a.href=blob;a.download=(targetTask.title||'delivery')+'.md';a.click();
      setTimeout(()=>URL.revokeObjectURL(blob),2000);
      break;
    }
    case 'feedback':{
      const targetTask=(editingTask?.id?editingTask:null)||(sessionTaskDetail?.id?sessionTaskDetail:null)||(key?await api('/api/task/'+key):null);
      if(!targetTask){toast('未找到对应任务');break;}
      editingTask=targetTask;
      show('使用反馈',form('feedbackform',select('结果','rating',[['useful','可直接使用'],['revise','需要修订']])+field('下次同类任务应注意什么','lesson',targetTask.feedback?.lesson||'',true,false),'保存反馈',{compact:true}),{compact:true});
      break;
    }
    case 'disabletip':{
      await api('/api/tip/disable',{id:key});
      await refresh();
      if(modal.open&&modal.classList.contains('session-trace-dialog')&&typeof renderSessionTraceModalHtml==='function'){
        const traceTid=String(modal.dataset.traceTask||sessionTarget?.id||'').trim();
        let traceDetail=(sessionTaskDetail&&(!traceTid||sessionTaskDetail.id===traceTid))?sessionTaskDetail:null;
        if(!traceDetail&&traceTid){try{traceDetail=await api('/api/task/'+traceTid);}catch{traceDetail=null;}}
        const traceTask=(data?.tasks||[]).find(x=>x.id===(traceTid||traceDetail?.id))||traceDetail;
        if(traceDetail){
          $('#modalBody').innerHTML=renderSessionTraceModalHtml(traceTask||traceDetail,traceDetail)+'<div class="feedback error" role="alert"></div>';
        }
      }
      toast('已停用该条历史避坑规则');
      break;
    }
    case 'queuecompose':{
      const qTid=String(key||'').trim();
      const box=document.getElementById('officeComposerInput')||document.getElementById('officeBriefingReplyInput');
      const qScope=box?.id==='officeBriefingReplyInput'?'briefing':'supplement';
      const rawQText=String(box?.value||'').trim();
      const qText=typeof appendComposerCtxToText==='function'?appendComposerCtxToText(rawQText,qScope,qTid):rawQText;
      const qAttBucket=typeof getComposerAttBucket==='function'?getComposerAttBucket(qScope,qTid):null;
      const qAttIds=(qAttBucket?.items||[]).map(a=>a?.id).filter(Boolean);
      if(!qText&&!qAttIds.length){toast('请先在输入框填写要排队追加的指令');box?.focus();break;}
      const finalQText=qText||(typeof defaultAttachmentPrompt==='function'?defaultAttachmentPrompt(qAttBucket?.items||[],'followup'):'结合附带文件与图片继续处理');
      const snapshot=captureSubmission(qTid,qScope);
      await api('/api/task/queue/add',{id:qTid,text:finalQText,...(qAttIds.length?{attachment_ids:qAttIds}:{})});
      snapshot.commit();
      if(snapshot.peer!==composerPeer())break;
      const refreshed=await Promise.all([api('/api/state'),api('/api/task/'+qTid)]).catch(()=>null);
      if(snapshot.peer!==composerPeer())break;
      if(!refreshed){toast('已加入排队，详情刷新失败，请刷新查看');break;}
      const [state,fresh]=refreshed;
      data=state;
      if(sessionTarget?.id===qTid||sessionTaskDetail?.id===qTid||((page==='bot'||page==='today')&&typeof getBotEmbeddedTaskId==='function'&&getBotEmbeddedTaskId()===qTid))sessionTaskDetail=fresh;
      if(typeof officeState!=='undefined'&&officeState.taskDetail?.id===qTid)officeState.taskDetail=fresh;
      if(editingTask?.id===qTid)editingTask=fresh;
      render();toast('已加入排队指令，可随时编辑或撤回');
      break;
    }
    case 'queuetoggle':{
      const qTid=String(key||'').trim();
      if(typeof toggleTaskQueueCollapsed==='function')toggleTaskQueueCollapsed(qTid);
      render();
      break;
    }
    case 'queuesteer':{
      const [qTid,qMsgId]=String(key||'').split(':',2);
      const tObj=(sessionTaskDetail?.id===qTid&&sessionTaskDetail)||(officeState?.taskDetail?.id===qTid&&officeState.taskDetail)||data?.tasks?.find(x=>x.id===qTid);
      const item=(tObj?.queued_messages||[]).find(x=>x.id===qMsgId);
      if(!qTid||!item)break;
      if(!window._apQueueSteerBusy)window._apQueueSteerBusy=new Set();
      const peer=composerPeer();
      const lockKey=JSON.stringify([peer,qTid,qMsgId]);
      if(window._apQueueSteerBusy.has(lockKey))break;
      window._apQueueSteerBusy.add(lockKey);
      let committed=false;
      try{
        const steerRes=await api('/api/task/queue/steer',{
          id:qTid,
          msg_id:qMsgId,
          ...(Number.isInteger(tObj?.revision)?{revision:tObj.revision}:{}),
        });
        committed=true;
        if(composerPeer()!==peer)break;
        if(steerRes?.interrupted||steerRes?.finalized){
          if(typeof liveTaskStreams!=='undefined')liveTaskStreams.delete(qTid);
          if(_taskStreamTid===qTid&&typeof closeTaskEventStream==='function')closeTaskEventStream();
          clearWorkStreamOpen(qTid);
        }
        const [state,fresh]=await Promise.all([api('/api/state'),api('/api/task/'+qTid)]);
        if(composerPeer()!==peer)break;
        data=state;
        if(fresh){
          if(sessionTarget?.id===qTid||sessionTaskDetail?.id===qTid||((page==='bot'||page==='today')&&typeof getBotEmbeddedTaskId==='function'&&getBotEmbeddedTaskId()===qTid))sessionTaskDetail=fresh;
          if(typeof officeState!=='undefined'&&officeState.taskDetail?.id===qTid)officeState.taskDetail=fresh;
          if(editingTask?.id===qTid)editingTask=fresh;
        }
        if((page==='bot'||page==='today')&&typeof loadBotWorkspace==='function')loadBotWorkspace(true,{keepSelection:true,quiet:true});
        render();
        toast(steerRes?.interrupted?'已立即插队注入并重新执行':(steerRes?.appended?'已直接追加至待执行任务':'已提交插队指令'));
        scheduleNextRefresh();
      }catch(err){
        if(composerPeer()===peer)toast(committed?'已提交插话，详情刷新失败，请刷新查看':err?.message||'立即插话失败，队列指令已保留');
      }finally{
        window._apQueueSteerBusy.delete(lockKey);
      }
      break;
    }
    case 'queueedit':{
      const [qTid,qMsgId]=String(key||'').split(':',2);
      const tObj=(sessionTaskDetail?.id===qTid&&sessionTaskDetail)||(officeState?.taskDetail?.id===qTid&&officeState.taskDetail)||data?.tasks?.find(x=>x.id===qTid);
      const item=(tObj?.queued_messages||[]).find(x=>x.id===qMsgId);
      if(!item)break;
      show('编辑排队指令',form('queueeditform',field('追加指令正文','text',item.text,true),appUiText('保存修改'),{compact:true}),{compact:true});
      modal.dataset.queueTarget=JSON.stringify({id:qTid,msg_id:qMsgId});
      break;
    }
    case 'queuedel':{
      const [qTid,qMsgId]=String(key||'').split(':',2);
      await api('/api/task/queue/delete',{id:qTid,msg_id:qMsgId});
      data=await api('/api/state');
      const fresh=await api('/api/task/'+qTid);
      if(sessionTarget?.id===qTid||sessionTaskDetail?.id===qTid||((page==='bot'||page==='today')&&typeof getBotEmbeddedTaskId==='function'&&getBotEmbeddedTaskId()===qTid))sessionTaskDetail=fresh;
      if(typeof officeState!=='undefined'&&officeState.taskDetail?.id===qTid)officeState.taskDetail=fresh;
      if(editingTask?.id===qTid)editingTask=fresh;
      render();toast('已撤回该排队指令');
      break;
    }
    case 'ctxcompact':{
      await api('/api/session/compact',{kind:'task',id:key});
      const fresh=await api('/api/task/'+key);
      if(sessionTarget?.id===key)sessionTaskDetail=fresh;
      if(typeof officeState!=='undefined'&&officeState.taskDetail?.id===key)officeState.taskDetail=fresh;
      data=await api('/api/state');
      render();toast('已压缩历史轮次以节省上下文');
      break;
    }
    case 'ctxagentchip':{
      const ctx=String(key||'knowledge');
      const promptTxt=String(triggerEl?.dataset?.prompt||'').trim();
      ctxAgentDockState.drafts[ctx]=promptTxt;
      const inp=document.getElementById('ctxAgentInput_'+ctx);
      if(inp){inp.value=promptTxt;syncComposerTextareaHeight(inp,{keepScrollPinned:false});inp.focus();inp.setSelectionRange(promptTxt.length,promptTxt.length);}
      else render();
      break;
    }
    case 'ctxagenttoggle':{
      const ctx=String(key||'knowledge');
      ctxAgentDockState.open[ctx]=!ctxAgentDockState.open[ctx];
      render();
      break;
    }
    case 'ctxagentnew':{
      const ctx=String(key||'knowledge');
      delete ctxAgentDockState.threads[ctx];
      ctxAgentDockState.open[ctx]=false;
      ctxAgentDockState.drafts[ctx]='';
      render();
      break;
    }
    case 'ctxagentopen':{
      const ctx=String(key||'knowledge');
      const th=ctxAgentDockState.threads[ctx];
      if(th?.id){
        activeThread=await api('/api/agent/thread/'+th.id);
        page='agent';
        render();
        scrollChatBottom();
      }
      break;
    }
    case 'proposaltmode':{
      const [pid,mode]=String(key||'').split(':');
      if(pid&&mode){
        ctxAgentDockState.proposalOv[pid]={...(ctxAgentDockState.proposalOv[pid]||{}),trigger_mode:mode};
        render();
      }
      break;
    }
    case 'proposalwrite':{
      const pid=String(key||'');
      const prop=data?.agent_proposals?.[pid];
      if(pid&&prop){
        const curOv=ctxAgentDockState.proposalOv[pid]||{};
        const curVal=curOv.writable!==undefined?Boolean(curOv.writable):Boolean(prop.payload?.writable);
        ctxAgentDockState.proposalOv[pid]={...curOv,writable:!curVal};
        render();
      }
      break;
    }
    case 'proposalconfirm':{
      const pid=String(key||'');
      const ov={...(ctxAgentDockState.proposalOv[pid]||{})};
      const locIn=document.querySelector(`.proposal-locator-in[data-proposal-id="${CSS.escape(pid)}"]`);
      if(locIn)ov.locator=String(locIn.value||'').trim();
      const res=await api('/api/agent/proposal/confirm',{id:pid,overrides:ov});
      if(res?.state)data=res.state;
      delete ctxAgentDockState.proposalOv[pid];
      render();
      const k=res?.proposal?.kind;
      toast(k==='knowledge_proposal'?'已接入知识库并开始同步':(k==='goal_proposal'?'已立项并启动首个里程碑':(k==='mcp_tool_proposal'?'已确认并执行 MCP 写操作':'已创建定时任务')));
      break;
    }
    case 'proposaldismiss':{
      const pid=String(key||'');
      const res=await api('/api/agent/proposal/dismiss',{id:pid});
      if(res?.state)data=res.state;
      delete ctxAgentDockState.proposalOv[pid];
      render();
      toast('已取消该提案');
      break;
    }
    case 'proposalshareline':{
      const [pid,flag]=String(key||'').split(':');
      if(pid){
        ctxAgentDockState.proposalOv[pid]={...(ctxAgentDockState.proposalOv[pid]||{}),share_in_line:flag==='1',trigger_mode:'explicit_only'};
        render();
      }
      break;
    }
    case 'kbtogglelineshare':{
      const s=(data.knowledge_sources||[]).find(x=>x.id===key);
      if(!s)break;
      const lineShared=Array.isArray(data?.knowledge_bindings?.lines?.[s.line])&&data.knowledge_bindings.lines[s.line].includes(s.id);
      await api('/api/knowledge/bind',{scope_kind:'line',scope_id:s.line,source_id:s.id,action:lineShared?'unbind':'bind'});
      await refresh();
      toast(lineShared?'已取消项目共享（保留 @ 引用）':'已在当前项目开启共享');
      break;
    }
    case 'kbunbind':{
      const parts=String(key||'').split('|');
      const [sk,sid,srcId]=(parts[0]||'').split(':');
      if(sk&&sid&&srcId){
        await api('/api/knowledge/bind',{scope_kind:sk,scope_id:sid,source_id:srcId,action:'unbind'});
        if(parts[1]){
          const [sk2,sid2]=parts[1].split(':');
          if(sk2&&sid2)await api('/api/knowledge/bind',{scope_kind:sk2,scope_id:sid2,source_id:srcId,action:'unbind'});
        }
        await refresh();
        toast('已取消知识库引用');
      }
      break;
    }
    case 'kbcyclemode':{
      const s=(data.knowledge_sources||[]).find(x=>x.id===key);
      if(!s)break;
      const order=['on_demand','always_attach','explicit_only'];
      const curIdx=order.indexOf(s.trigger_mode||'on_demand');
      const nextMode=order[(curIdx+1)%order.length];
      await api('/api/knowledge/policy',{id:s.id,version:s.version,trigger_mode:nextMode});
      await refresh();
      const lbl={on_demand:'按需检索',always_attach:'常驻参考',explicit_only:'仅 @ 引用'}[nextMode];
      toast('触发策略已切换为：'+lbl);
      break;
    }
    case 'usagedays':{
      const d=Number(key||30);
      if(Number.isFinite(d)&&d>0)await loadUsageSummary(d,usageViewState.line);
      break;
    }
    case 'usagequotarefresh':{
      await refreshAgentQuotas(key||'');
      break;
    }
    case 'usagepricing':{
      show('自定义模型费率（USD / 1M tokens）',form('usagepricingform',
        field('模型标识（如 gpt-5 / claude-sonnet-4）','model','gpt-5')+
        field('输入单价 ($)','input','2.50')+
        field('输出单价 ($)','output','10.00')+
        field('缓存命中单价 ($)','cache_read','0.625'),
        '保存费率',{compact:true}),{compact:true});
      break;
    }
    case 'tabgrant':{
      show('单标签页显式授权（Opt-In）',form('tabgrantform',
        select('授权组织线','line_id',linePairs())+
        field('Chrome 标签页 ID','tab_id','101')+
        field('网页地址 (http/https)','url','https://example.com')+
        hint('仅授权这一标签页的只读摘要，默认仍使用隔离浏览器池。'),
        '生成一次性授权',{compact:true}),{compact:true});
      setVal('line_id',line||defaultFallbackLine());
      break;
    }
    case 'tabrevoke':{
      await api('/api/tab-bridge/revoke',{grant_id:key});
      await refresh();toast('已收回单标签页授权');
      break;
    }
    case 'rscreenstart':{
      await api('/api/remote-screen/start',{line:line||defaultFallbackLine(),mode:'window',ttl_seconds:120});
      await refresh();toast('已开启按需单窗接管（120s 无操作自动断流）');
      break;
    }
    case 'rscreenstop':{
      await api('/api/remote-screen/stop',{session_id:key});
      await refresh();toast('已停止远程桌面接管');
      break;
    }
    case 'sshnew':{
      show('添加远程 SSH 执行节点',form('sshnodeform',
        select('所属组织线','line',linePairs())+
        field('节点名称','name','linux-worker-01')+
        field('SSH 主机地址','host','10.0.0.12')+
        field('SSH 用户名','user','deploy',false,false)+
        field('端口','port','22')+
        field('远程工作目录','workdir','~/workspace')+
        field('执行命令模板','cmd_template','codex exec -'),
        '保存节点',{compact:true}),{compact:true});
      setVal('line',line||defaultFallbackLine());
      break;
    }
    case 'sshtest':{
      const res=await api('/api/ssh/nodes/test',{id:key});
      await refresh();
      toast(res?.node?.last_status==='ok'?`节点连通：${res.node.platform||'SSH OK'}`:`连通失败：${res?.node?.last_error||'请检查 SSH 免密配置'}`);
      break;
    }
    case 'sshsync':{
      const res=await api('/api/ssh/nodes/sync-skills',{id:key});
      toast(`已同步 ${Number(res?.count||0)} 个组织线 Skill 到远程节点`);
      break;
    }
    case 'sshdel':{
      await api('/api/ssh/nodes/delete',{id:key});
      await refresh();toast('已移除 SSH 节点');
      break;
    }
    case 'relaytunnelcfg':{
      const res=await api('/api/mobile/relay');
      const rt=res?.relay||{};
      const regions=(rt.regions||[]).filter(code=>['CN','US'].includes(code));
      const custom=rt.is_custom_relay?String(rt.custom_relay_url||''):'';
      const current=custom?'custom':rt.region;
      const status=appUiText(!rt.enabled?'已停用':rt.connected?'已连接':rt.last_error?'重连中':'连接中');
      const choices=regions.map(code=>[code,code]).concat([['custom',appUiText('自定义')]]);
      const regionPicker=rt.managed?hint(appUiText('中继由环境变量管理')):
        (regions.length?select(appUiText('中继区域'),'region',choices):'')+
        '<div id="relayCustomField">'+field(appUiText('自托管地址'),'relay_base_url',custom,false,false,'https://…')+'</div>';
      show(appUiText('Veeco 云中继设置'),form('relaytunnelform',
        select(appUiText('云中继'),'enabled',[['1',appUiText('开启')],['0',appUiText('停用')]])+
        regionPicker+
        hint([status,regions.includes(current)?current:custom?appUiText('自定义'):''].filter(Boolean).join(' · '))+
        hint(appUiText('切换区域后，请用手机重新扫码连接。')),
        appUiText('保存并应用'),{compact:true}),{compact:true});
      setVal('enabled',rt.enabled?'1':'0');
      const rf=document.getElementById('relaytunnelform');
      const picker=rf.elements.namedItem('region');
      if(picker){
        setVal('region',current);
        const syncCustom=()=>{
          const showCustom=picker.value==='custom';
          rf.querySelector('#relayCustomField').hidden=!showCustom;
          rf.elements.namedItem('relay_base_url').disabled=!showCustom;
        };
        picker.addEventListener('change',syncCustom);
        syncCustom();
      }
      break;
    }
    case 'relaycfg':{
      const rc=data?.remote_relay||{};
      show('移动推送与可选自托管中继',form('relaycfgform',
        select('启用状态','enabled',[['0','仅局域网 / Tailscale 直连'],['1','启用 HTTPS 推送与可选中继']])+
        field('设备名称','device_label',rc.device_label||'Veeco Mobile')+
        field('推送 Webhook 地址 (https://)','push_webhook_url',rc.push_webhook_url||'',false,false)+
        field('自托管加密中继地址（选填 https://）','relay_url',rc.relay_url||'',false,false)+
        hint('仅发送状态摘要，绝不向外推送私有群正文或凭据。'),
        '保存配置',{compact:true}),{compact:true});
      setVal('enabled',rc.enabled?'1':'0');
      break;
    }
    case 'relaytest':{
      const res=await api('/api/remote/relay/test',{title:'Veeco 移动端测试通知'});
      toast(res?.sent?'测试推送已发送':'当前未配置有效推送地址');
      break;
    }
    case 'learning':show('调度与反馈学习',data.lines.map(l=>'<div class="row"><span>'+esc(l.name)+'</span>'+button(l.learn?appUiText('停用'):appUiText('启用'),'learn',l.id)+'</div>').join('')+hint('仅影响本组织线的自动调度和同类任务反馈。明确指定的执行者始终优先。'),{compact:true});break;
    case 'learn':{const l=data.lines.find(x=>x.id===key);await api('/api/learn',{line:key,previous:l.learn,enabled:!l.learn});close();await refresh();break;}
    case 'sharing':show('共享技术方法',data.lines.map(l=>'<div class="row"><span>'+esc(l.name)+'</span>'+button(l.share?'停用共享':'开启共享','share',l.id)+'</div>').join('')+hint('可共享范围为通过内置验证的通用方法。项目原文和线内笔记保留在原组织线。'),{compact:true});break;
    case 'share':{const l=data.lines.find(x=>x.id===key);await api('/api/share',{line:key,previous:l.share,enabled:!l.share});close();await refresh();break;}
    case 'kbadd':show(appUiText('添加知识源'),form('kbform',select('组织线','line',linePairs())+field('知识源名称','name')+
      select('文档类型','provider',Object.entries(kbProviders))+field('文件名、文档 ID 或链接','locator')+
      select('使用方式','access',[['read','只读上下文'],['append','读取并向此文档追加线内新经验']])+
      hint('本地文件来自对应组织线的知识目录。开启回写后，该文档的读者可见新增经验。'),'保存知识源'));setVal('line',line||defaultFallbackLine());break;
    case 'kbremove':case 'kbwritable':case 'kbenabled':case 'kbrefresh':{
      const s=data.knowledge_sources.find(x=>x.id===key),action=cmd.slice(2);
      const change={id:key,version:s.version,value:!s[action]};
      if(action==='remove'||(action==='writable'&&!s.writable)){
        show(action==='remove'?'移除知识源':'允许经验回写',hint(lineName(s.line)+' · '+s.name+' · '+s.locator)+
          hint(action==='remove'?'移除绑定并清理工作台缓存，原文保留。':'之后交付产生的线内经验将追加到此文档，所有文档读者可见。')+
          `<div class="modal-actions"><button type="button" class="btn-ghost" data-close-modal="1">${appUiText('取消')}</button>`+button(appUiText('确认'),'kbcommit','','primary')+'</div>',{compact:true});modal.dataset.kb=JSON.stringify({action,change});break;
      }
      await api('/api/knowledge/'+action,change);await refresh();break;}
    case 'kbcommit':{const v=JSON.parse(modal.dataset.kb);await api('/api/knowledge/'+v.action,v.change);close();await refresh();break;}
    case 'skillopen':{if(typeof openSkillDetailModal==='function')await openSkillDetailModal(key);break;}
    case 'skilltoggle':{if(typeof toggleSkillEnabled==='function')await toggleSkillEnabled(key);break;}
    case 'skillnew':{if(typeof openCreateSkillModal==='function')openCreateSkillModal();break;}
    case 'skillrefresh':{if(typeof loadSkills==='function')await loadSkills(true);break;}
    case 'skillopenmigrate':{if(typeof openSkillMigrateModal==='function')await openSkillMigrateModal();break;}
    case 'skillmigratequick':{if(typeof runQuickSkillMigrate==='function')await runQuickSkillMigrate();break;}
    case 'skillblocksynclocal':{if(typeof runBlockingSkillSyncModal==='function')await runBlockingSkillSyncModal();break;}
    case 'skillsyncall':{if(typeof openBatchSyncModal==='function')openBatchSyncModal();break;}
    case 'skillsync':{if(typeof syncSingleSkillAgent==='function')await syncSingleSkillAgent(key,'sync');break;}
    case 'skillunsync':{if(typeof syncSingleSkillAgent==='function')await syncSingleSkillAgent(key,'unsync');break;}
    case 'skilldelete':{
      if(typeof skillsState!=='undefined'&&skillsState.detail){
        skillsState.deleteConfirmId=key;
        $('#modalBody').innerHTML=renderSkillDetailModalHtml(skillsState.detail)+'<div class="feedback error" role="alert"></div>';
      }
      break;
    }
    case 'skilldeletecancel':{
      if(typeof skillsState!=='undefined'&&skillsState.detail){
        skillsState.deleteConfirmId='';
        $('#modalBody').innerHTML=renderSkillDetailModalHtml(skillsState.detail)+'<div class="feedback error" role="alert"></div>';
      }
      break;
    }
    case 'skilldeleteconfirm':{if(typeof deleteSkillById==='function')await deleteSkillById(key);break;}
    case 'skillfilteragent':{
      if(typeof skillsState!=='undefined'){
        skillsState.agent=key||'all';skillsState.limit=80;
        render();
      }
      break;
    }
    case 'skillresetfilter':{
      if(typeof skillsState!=='undefined'){
        skillsState.scope='all';skillsState.agent='all';skillsState.query='';skillsState.limit=80;
        render();
      }
      break;
    }
    case 'skillmore':{
      if(typeof skillsState!=='undefined'){
        skillsState.limit=(skillsState.limit||80)+80;
        const reg=document.getElementById('skillsListRegion');
        if(reg&&typeof renderSkillsListHtml==='function')reg.innerHTML=renderSkillsListHtml();
      }
      break;
    }
    case 'weeklybind':show('绑定周报群',form('weeklyform',select('组织线','line',linePairs())+field('完整群名或会话 ID','group')+
      field('周报时区','zone',Intl.DateTimeFormat().resolvedOptions().timeZone||'America/New_York')+
      hint('首次采集最近 24 小时内属于本周的群消息，之后持续更新。周报只交付到工作台。'),'绑定并收集'));setVal('line',line||defaultFallbackLine());break;
    case 'source':show('绑定来源',form('sourceform',select('组织线','line',linePairs())+field('来源名称','name')+select('接收方式','kind',[['dingtalk','钉钉群/会话通道'],['webhook','限定范围的 Webhook'],['imap','IMAP 邮箱文件夹'],['wechat','微信桥接输入'],['okr','OKR 桥接输入']])+field('范围标识（会话 ID 或邮箱文件夹）','scope'),'创建来源'));setVal('line',line||defaultFallbackLine());break;
    case 'imsource':show('绑定飞书会话',form('imform',select('组织线','line',linePairs())+field('来源名称','name')+field('飞书会话 ID（oc_ 开头）','scope')+
      hint('使用本机已登录的 lark-cli 轮询该会话，新消息进入所选组织线的待确认，不会向群内发送内容。'),'绑定会话'));setVal('line',line||defaultFallbackLine());break;
    case 'verifyagent':{const r=await api('/api/agent/verify',{});data=r.state;render();toast((r.test?.provider?r.test.provider+' ':'DeepSeek ')+'接口连通正常');break;}
    case 'settingsjump':{
      if(key==='set-sec-team'){
        settingsOpen=false;page='team';render();
        if(typeof loadTeamOverview==='function')loadTeamOverview(false);
        break;
      }
      settingsSection=typeof normalizeSettingsSection==='function'?normalizeSettingsSection(key):(key||'set-sec-ai');
      render();
      if(settingsSection==='set-sec-usage'&&typeof loadUsageSummary==='function'){
        loadUsageSummary(usageViewState.days,usageViewState.line);
      }
      if(settingsSection==='set-sec-skills'&&typeof loadSkills==='function'){
        loadSkills(false);
      }
      if(settingsSection==='set-sec-models'&&typeof refreshLocalModelDiscovery==='function'){
        refreshLocalModelDiscovery(false);
      }
      if(settingsSection==='set-sec-devices'&&typeof loadDevicesSecurityState==='function'){
        loadDevicesSecurityState(true);
      }
      const sc=document.querySelector('#settingsModalRoot .set-pane-scroll, .settings-page .set-pane-scroll');
      if(sc)sc.scrollTop=0;
      break;}
    case 'launchwizard':{if(typeof openLaunchWizard==='function')openLaunchWizard(Number(key||(data?.onboarding?.completed?1:(data?.onboarding?.step||1))));break;}
    case 'wizardstep':{
      const st=Math.max(1,Math.min(2,Number(key||1)));
      if(st===2&&typeof hasEnabledCliAgent==='function'&&!hasEnabledCliAgent()){
        toast('请先开启至少 1 个本机 Agent 或独立模型');
        break;
      }
      if(typeof onboardingUi!=='undefined')onboardingUi.step=st;
      api('/api/onboarding',{step:st}).then(r=>{if(r?.onboarding&&data)data.onboarding=r.onboarding;}).catch(()=>{});
      if(typeof renderLaunchWizardBody==='function')renderLaunchWizardBody();
      break;}
    case 'wizardtab':{
      if(typeof onboardingUi!=='undefined'){
        onboardingUi.step1Tab=key==='model'?'model':'cli';
        onboardingUi.modelFormOpen=false;
      }
      if(typeof renderLaunchWizardBody==='function')renderLaunchWizardBody();
      if(key==='model'&&typeof refreshLocalModelDiscovery==='function'){
        refreshLocalModelDiscovery(false);
      }
      break;}
    case 'scanlocalmodels':{
      if(typeof refreshLocalModelDiscovery==='function'){
        await refreshLocalModelDiscovery(true,{notify:true});
      }
      break;}
    case 'quickconnectlocalmodel':{
      const preset=String(key||'').trim().toLowerCase();
      const runtimes=Array.isArray(onboardingUi?.scanResult?.local_models)?onboardingUi.scanResult.local_models:[];
      const lm=runtimes.find(x=>String(x?.preset||'').toLowerCase()===preset);
      if(!lm){
        if(typeof refreshLocalModelDiscovery==='function')await refreshLocalModelDiscovery(true,{notify:true});
        break;
      }
      const models=Array.isArray(lm.models)?lm.models.filter(Boolean):[];
      const selEl=document.getElementById(`smartLocalModel_${preset}`);
      const chosenModel=String(selEl?.value||onboardingUi?.selectedLocalModels?.[preset]||models[0]||'').trim();
      if(!chosenModel){
        await command('connectlocalruntime',preset);
        break;
      }
      const keyEl=document.getElementById(`smartLocalKey_${preset}`);
      const inlineKey=String(keyEl?.value||'').trim();
      const needsKey=Boolean(lm.auth_required||onboardingUi?.quickConnectNeedsKeyPreset===preset);
      const configuredItems=(Array.isArray(data?.providers?.items)?data.providers.items:[]).filter(p=>p&&p.manually_configured);
      const matched=typeof findConfiguredMatchForLocalRuntime==='function'?findConfiguredMatchForLocalRuntime(lm,configuredItems):null;
      if(!matched&&needsKey&&!inlineKey){
        if(typeof onboardingUi!=='undefined'){
          onboardingUi.quickConnectNeedsKeyPreset=preset;
          onboardingUi.quickConnectError={preset,msg:'请先填写该本机服务的 API Key'};
        }
        render();
        document.getElementById(`smartLocalKey_${preset}`)?.focus();
        toast('请先填写本地 API Key');
        break;
      }
      const otherModels=models.filter(m=>m&&m!==chosenModel).slice(0,12);
      const payload=matched
        ? {
            id:matched.id,
            base_url:lm.base_url,
            model:matched.model||chosenModel,
            pinned_models:Array.from(new Set([...(Array.isArray(matched.pinned_models)?matched.pinned_models:[]),...models].filter(m=>m&&m!==(matched.model||chosenModel)))).slice(0,16),
            enabled:true,
            worker_enabled:true,
            set_active:false,
          }
        : {
            create_custom:true,
            slug:lm.preset||preset||'local',
            label:lm.label||'本机模型',
            protocol:lm.protocol||'openai',
            base_url:lm.base_url,
            model:chosenModel,
            pinned_models:otherModels,
            key_optional:!needsKey&&!inlineKey,
            ...(inlineKey?{api_key:inlineKey}:{}),
            enabled:true,
            worker_enabled:true,
            set_active:false,
          };
      if(typeof onboardingUi!=='undefined'){
        onboardingUi.quickConnectingPreset=preset;
        onboardingUi.quickConnectError=null;
      }
      if(modal.open&&document.getElementById('agentOnboardBody')&&typeof renderAgentOnboardModal==='function'){
        document.getElementById('agentOnboardBody').outerHTML=renderAgentOnboardModal();
        if(typeof syncAllApPickers==='function')syncAllApPickers(modal);
      }
      if(modal.open&&document.getElementById('launchWizardBody')&&typeof renderLaunchWizardBody==='function')renderLaunchWizardBody();
      else render();
      try{
        const saved=await api('/api/providers/save',payload);
        data=saved.state;
        const realPid=matched?.id||saved.providers?.saved_id||saved.providers?.selected||'';
        if(matched){
          if(typeof onboardingUi!=='undefined'){
            onboardingUi.quickConnectNeedsKeyPreset='';
            onboardingUi.quickConnectError=null;
          }
          toast(`✓ 已同步 ${lm.label} 模型列表（共 ${models.length} 个模型）`);
        }else if(realPid){
          try{
            const tested=await api('/api/providers/test',{id:realPid});
            data=tested.state;
            if(typeof onboardingUi!=='undefined'){
              onboardingUi.quickConnectNeedsKeyPreset='';
              onboardingUi.quickConnectError=null;
              onboardingUi.lastTestInfo={provider:tested.provider,model:tested.model,ms:tested.ms};
            }
            const extraNote=otherModels.length?`（并挂载其余 ${otherModels.length} 个模型）`:'';
            toast(`✓ 已一键接入 ${lm.label} · ${chosenModel}${extraNote} (${tested.ms}ms)`);
          }catch(testErr){
            const msg=String(testErr?.message||testErr||'');
            if(/401|403|unauth|api.?key|鉴权|密钥/i.test(msg)){
              if(typeof onboardingUi!=='undefined'){
                onboardingUi.quickConnectNeedsKeyPreset=preset;
                onboardingUi.quickConnectError={preset,msg:'服务要求验证 API Key，请在上方填入后重试'};
              }
              toast('连接已保存，但服务需要 API Key 才能推理');
            }else{
              if(typeof onboardingUi!=='undefined'){
                onboardingUi.quickConnectNeedsKeyPreset='';
                onboardingUi.quickConnectError=null;
              }
              toast(`已一键接入 ${lm.label} · ${chosenModel}（首次加载模型可能稍慢，可随时点击测试连通）`);
            }
          }
        }
      }catch(saveErr){
        const msg=String(saveErr?.message||saveErr||'一键接入失败');
        if(typeof onboardingUi!=='undefined')onboardingUi.quickConnectError={preset,msg};
        fail(saveErr);
      }finally{
        if(typeof onboardingUi!=='undefined')onboardingUi.quickConnectingPreset='';
        if(modal.open&&document.getElementById('agentOnboardBody')&&typeof renderAgentOnboardModal==='function'){
          document.getElementById('agentOnboardBody').outerHTML=renderAgentOnboardModal();
          if(typeof syncAllApPickers==='function')syncAllApPickers(modal);
        }
        if(modal.open&&document.getElementById('launchWizardBody')&&typeof renderLaunchWizardBody==='function')renderLaunchWizardBody();
        else render();
      }
      break;}
    case 'pickstandalonemodel':{
      const mid=String(key||'').trim();
      if(!mid)break;
      const inp=document.getElementById('standaloneModelInput');
      if(inp)inp.value=mid;
      if(typeof onboardingUi!=='undefined'&&onboardingUi.newConnectionDraft){
        onboardingUi.newConnectionDraft.default_model=mid;
      }
      document.querySelectorAll('#settingsModalRoot .lw-quick-model-chips .rc-preset-btn, #launchWizardBody .lw-quick-model-chips .rc-preset-btn').forEach(btn=>{
        btn.classList.toggle('is-saved',btn.dataset.key===mid);
      });
      break;}
    case 'openmodelform':{
      if(typeof onboardingUi!=='undefined'){
        onboardingUi.modelFormOpen=true;
        onboardingUi.newConnectionDraft=null;
        onboardingUi.draftPinnedModels=null;
        onboardingUi.customContextOpen=false;
        onboardingUi.lastTestInfo=null;
      }
      if(modal.open&&document.getElementById('launchWizardBody')&&typeof renderLaunchWizardBody==='function')renderLaunchWizardBody();
      else render();
      requestAnimationFrame(()=>document.querySelector('#settingsModalRoot .lw-model-form, .settings-page .lw-model-form, #launchWizardBody .lw-model-form')?.scrollIntoView({behavior:'auto',block:'nearest'}));
      break;}
    case 'closemodelform':{
      if(typeof onboardingUi!=='undefined'){
        onboardingUi._scanGen=(onboardingUi._scanGen||0)+1;
        onboardingUi.modelFormOpen=false;
        onboardingUi.newConnectionDraft=null;
        onboardingUi.draftPinnedModels=null;
        onboardingUi.customContextOpen=false;
        onboardingUi.lastTestInfo=null;
      }
      if(modal.open&&document.getElementById('launchWizardBody')&&typeof renderLaunchWizardBody==='function')renderLaunchWizardBody();
      else render();
      break;}
    case 'connectlocalruntime':{
      const runtimes=Array.isArray(onboardingUi?.scanResult?.local_models)?onboardingUi.scanResult.local_models:[];
      const presets=Array.isArray(data?.providers?.gateway_presets)?data.providers.gateway_presets:[];
      const lm=runtimes.find(x=>x.preset===key)||presets.find(x=>x.id===key);
      if(typeof onboardingUi!=='undefined'){
        const firstModel=(Array.isArray(lm?.models)&&lm.models[0])||lm?.default_model||'local-model';
        onboardingUi.step1Tab='model';
        onboardingUi.modelFormOpen=true;
        onboardingUi.newConnectionDraft={
          id:lm?.preset||lm?.id||key||'local',
          slug:lm?.preset||lm?.slug||key||'local',
          label:lm?.label||(key==='omlx'?'本机 oMLX':'本机 Ollama'),
          protocol:'openai',
          base_url:lm?.base_url||(key==='omlx'?'http://127.0.0.1:8000/v1':'http://127.0.0.1:11434/v1'),
          default_model:firstModel,
          models:Array.isArray(lm?.models)?lm.models.slice():[],
          key_optional:lm?Boolean(lm.key_optional):true,
          hint:lm?.auth_required?'检测到该本地服务开启了鉴权，请填入本地 API Key 后保存':'本机免 Key 连接，已自动预填地址与探测到的模型',
        };
        onboardingUi.draftPinnedModels=[];
        onboardingUi.lastTestInfo=null;
      }
      if(modal.open&&document.getElementById('agentOnboardBody')){close();settingsOpen=true;settingsSection='set-sec-models';}
      if(modal.open&&document.getElementById('launchWizardBody')&&typeof renderLaunchWizardBody==='function')renderLaunchWizardBody();
      else{if(!modal.open){settingsOpen=true;settingsSection='set-sec-models';}render();}
      document.getElementById('standaloneBaseUrl')?.focus({preventScroll:false});
      break;}
    case 'wizardselectprovider':{
      if(typeof onboardingUi!=='undefined'){onboardingUi.selectedProvider=key||'openai';onboardingUi.newConnectionDraft=null;onboardingUi.draftPinnedModels=null;onboardingUi.customContextOpen=false;onboardingUi.lastTestInfo=null;}
      if(modal.open&&document.getElementById('launchWizardBody')&&typeof renderLaunchWizardBody==='function')renderLaunchWizardBody();
      else render();
      break;}
    case 'editmodelprovider':{
      if(typeof onboardingUi!=='undefined'){onboardingUi.modelFormOpen=true;onboardingUi.selectedProvider=key||'openai';onboardingUi.newConnectionDraft=null;onboardingUi.draftPinnedModels=null;onboardingUi.customContextOpen=false;onboardingUi.lastTestInfo=null;}
      if(modal.open&&document.getElementById('launchWizardBody')&&typeof renderLaunchWizardBody==='function')renderLaunchWizardBody();
      else render();
      requestAnimationFrame(()=>document.querySelector('#settingsModalRoot .lw-model-form, .settings-page .lw-model-form, #launchWizardBody .lw-model-form')?.scrollIntoView({behavior:'auto',block:'nearest'}));
      document.getElementById('standaloneModelInput')?.focus({preventScroll:true});
      break;}
    case 'startnewmodelconn':{
      const presets=Array.isArray(data?.providers?.gateway_presets)?data.providers.gateway_presets:[];
      const runtimes=Array.isArray(onboardingUi?.scanResult?.local_models)?onboardingUi.scanResult.local_models:[];
      const liveLocal=runtimes.find(x=>x&&x.preset===key);
      const gp=presets.find(x=>x.id===key)||presets[0]||{id:'gateway',slug:'gateway',label:'自定义连接',protocol:'openai',base_url:'https://api.openai.com/v1',default_model:'gpt-4o-mini',key_optional:false,hint:''};
      const nextDraft=liveLocal
        ? {
            ...gp,
            base_url:liveLocal.base_url||gp.base_url,
            default_model:(Array.isArray(liveLocal.models)&&liveLocal.models[0])||gp.default_model,
            models:Array.isArray(liveLocal.models)?liveLocal.models.slice():[],
            key_optional:Boolean(liveLocal.key_optional),
            hint:liveLocal.running
              ?(liveLocal.auth_required?'已自动识别活跃端口，该服务开启了鉴权，请填写本地 API Key':'已自动识别本机活跃端口与模型列表，可直接保存')
              :gp.hint,
          }
        : {...gp};
      if(typeof onboardingUi!=='undefined'){
        onboardingUi.modelFormOpen=true;
        onboardingUi.newConnectionDraft=nextDraft;
        onboardingUi.draftPinnedModels=[];
        onboardingUi.customContextOpen=false;
        onboardingUi.lastTestInfo=null;
      }
      if(modal.open&&document.getElementById('agentOnboardBody')){close();settingsOpen=true;settingsSection='set-sec-models';}
      if(modal.open&&document.getElementById('launchWizardBody')&&typeof renderLaunchWizardBody==='function')renderLaunchWizardBody();
      else render();
      requestAnimationFrame(()=>document.querySelector('#settingsModalRoot .lw-model-form, .settings-page .lw-model-form, #launchWizardBody .lw-model-form')?.scrollIntoView({behavior:'auto',block:'nearest'}));
      document.getElementById('standaloneBaseUrl')?.focus({preventScroll:true});
      break;}
    case 'addpinnedmodel':{
      const pid=key||(typeof activeWizardProviderId==='function'?activeWizardProviderId():'openai');
      const inp=document.getElementById('standalonePinInput');
      const raw=String(inp?.value||'').trim();
      if(!raw){toast('请先输入要挂载的模型 ID');inp?.focus();break;}
      const added=raw.split(/[,\n\s]+/).map(x=>x.trim()).filter(x=>x&&x.length<=120);
      if(!added.length){toast('模型 ID 格式无效');inp?.focus();break;}
      const curItem=(data?.providers?.items||[]).find(x=>x.id===pid);
      const baseList=Array.isArray(onboardingUi.draftPinnedModels)?[...onboardingUi.draftPinnedModels]:(Array.isArray(curItem?.pinned_models)?[...curItem.pinned_models]:[]);
      let changed=0;
      for(const mid of added){
        if(!baseList.includes(mid)){baseList.push(mid);changed++;}
      }
      onboardingUi.draftPinnedModels=baseList;
      if(inp)inp.value='';
      if(curItem&&curItem.ready&&pid!=='__new__'&&changed>0){
        const r=await api('/api/providers/save',{id:pid,pinned_models:baseList,set_active:false});
        data=r.state;
        onboardingUi.draftPinnedModels=null;
      }
      if(modal.open&&document.getElementById('launchWizardBody')&&typeof renderLaunchWizardBody==='function')renderLaunchWizardBody();
      else render();
      toast(changed?`已添加 ${changed} 个画布模型`:'输入模型已在挂载列表中');
      break;}
    case 'fetchprovidermodels':{
      const pid=key||(typeof activeWizardProviderId==='function'?activeWizardProviderId():'openai');
      const formData=typeof readProviderFormPayload==='function'?readProviderFormPayload(pid):{id:pid};
      const res=await api('/api/providers/models/fetch',{id:pid==='__new__'?'':pid,base_url:formData.base_url||'',api_key:formData.api_key||'',protocol:formData.protocol||'openai'});
      const fetchedList=Array.isArray(res.models)?res.models.filter(Boolean):[];
      const curModel=String(formData.model||'').trim();
      const shouldAutoPick=fetchedList.length>0&&(!curModel||curModel==='local-model'||(pid==='__new__'&&!fetchedList.includes(curModel)));
      if(onboardingUi.newConnectionDraft&&fetchedList.length){
        onboardingUi.newConnectionDraft.models=fetchedList;
        if(shouldAutoPick)onboardingUi.newConnectionDraft.default_model=fetchedList[0];
      }
      if(res.state)data=res.state;
      render();
      if(shouldAutoPick){
        const inp=document.getElementById('standaloneModelInput');
        if(inp)inp.value=fetchedList[0];
      }
      toast(fetchedList.length?`已拉取 ${fetchedList.length} 个可用模型${shouldAutoPick?`（已自动选中 ${fetchedList[0]}）`:''}`:'拉取成功，但服务端未返回模型列表');
      break;}
    case 'togglepinnedmodel':{
      const sepIdx=String(key||'').indexOf('::');
      if(sepIdx<0)break;
      const pid=key.slice(0,sepIdx);
      const mid=key.slice(sepIdx+2);
      if(!mid)break;
      const curItem=(data?.providers?.items||[]).find(x=>x.id===pid);
      const baseList=Array.isArray(onboardingUi.draftPinnedModels)?[...onboardingUi.draftPinnedModels]:(Array.isArray(curItem?.pinned_models)?[...curItem.pinned_models]:[]);
      const idx=baseList.indexOf(mid);
      if(idx>=0)baseList.splice(idx,1);
      else baseList.push(mid);
      onboardingUi.draftPinnedModels=baseList;
      if(curItem&&curItem.ready&&pid!=='__new__'){
        const r=await api('/api/providers/save',{id:pid,pinned_models:baseList,set_active:false});
        data=r.state;
        onboardingUi.draftPinnedModels=null;
        toast(idx>=0?`已从画布移除 ${mid}`:`已将 ${mid} 加入画布胶囊`);
      }
      render();
      break;}
    case 'togglemodelworker':{
      const [pid,flag]=String(key||'').split(':');
      if(!pid)break;
      const on=flag==='1';
      const r=await api('/api/providers/save',{id:pid,enabled:on,worker_enabled:on,set_active:false});
      data=r.state;
      if(modal.open&&document.getElementById('launchWizardBody')&&typeof renderLaunchWizardBody==='function')renderLaunchWizardBody();
      else render();
      toast(on?`已启用 ${agentDisplayLabel('model:'+pid)}`:`已停用 ${agentDisplayLabel('model:'+pid)}（不再派工或作为后台调度模型）`);
      break;}
    case 'refreshclimodels':{
      const aid=key||'antigravity';
      const r=await api('/api/providers/cli-models',{agent:aid});
      data=r.state;
      if(document.getElementById('apModelParamsPopover')&&typeof refreshModelParamsPopoverInPlace==='function')refreshModelParamsPopoverInPlace();
      if(modal.open&&document.getElementById('launchWizardBody')&&typeof renderLaunchWizardBody==='function')renderLaunchWizardBody();
      else render();
      const lbl=typeof agentDisplayLabel==='function'?agentDisplayLabel(aid):(names[aid]||aid);
      toast(`已刷新 ${lbl} 可用模型列表 (${Array.isArray(r.models)?r.models.length:0})`);
      break;}
    case 'saveclimodelcustom':{
      const aid=key||'';
      if(!aid)break;
      const inp=document.getElementById('cliModelCustomInput_'+aid);
      const val=String(inp?.value||'').trim();
      if(!val){toast('请输入模型 ID');inp?.focus();break;}
      const r=await api('/api/providers/cli',{agent:aid,model:val});
      data=r.state;
      if(typeof onboardingUi!=='undefined')onboardingUi.customCliModelAgent='';
      if(modal.open&&document.getElementById('launchWizardBody')&&typeof renderLaunchWizardBody==='function')renderLaunchWizardBody();
      else render();
      const lbl=typeof agentDisplayLabel==='function'?agentDisplayLabel(aid):(names[aid]||aid);
      toast(`${lbl} 已切换为 ${val}`);
      break;}
    case 'cancelclimodelcustom':{
      if(typeof onboardingUi!=='undefined')onboardingUi.customCliModelAgent='';
      if(modal.open&&document.getElementById('launchWizardBody')&&typeof renderLaunchWizardBody==='function')renderLaunchWizardBody();
      else render();
      break;}
    case 'wizardaddline':{
      const inp=document.getElementById('wizardLineInput');
      const nameVal=String(inp?.value||'').trim();
      if(!nameVal){toast('请先输入业务线名称');inp?.focus();break;}
      await api('/api/line',{name:nameVal});
      data=await api('/api/state');
      if(inp)inp.value='';
      if(typeof renderLaunchWizardBody==='function')renderLaunchWizardBody();
      toast('已添加业务线：'+nameVal);
      break;}
    case 'wizarddismiss':{
      const r=await api('/api/onboarding',{dismissed:true,step:typeof onboardingUi!=='undefined'?onboardingUi.step:1});
      data=r.state;close();render();toast('已暂存引导，随时可在「接入与设置」或 ⌘K 重新打开');
      break;}
    case 'wizardfinish':{
      const r=await api('/api/onboarding',{completed:true,dismissed:false,step:2});
      data=r.state;close();page='agent';await ensureActiveThread(false,false);if(!activeThread)activeThread=makeDraftThread(line);render();toast('欢迎来到 Veeco 工作台！');
      break;}
    case 'wizardgatecontinue':{
      if(typeof hasEnabledCliAgent==='function'&&!hasEnabledCliAgent()){
        toast('请先开启至少 1 个本机 Agent 或独立模型');
        break;
      }
      const r=await api('/api/onboarding',{completed:true,dismissed:false,step:2});
      data=r.state;
      const cb=typeof onboardingUi!=='undefined'?onboardingUi.onGateReady:null;
      if(typeof onboardingUi!=='undefined'){onboardingUi.gateMode=false;onboardingUi.gateReason='';onboardingUi.onGateReady=null;}
      close();render();
      if(typeof cb==='function')await cb();
      break;}
    case 'wizardsample':{
      const r=await api('/api/onboarding',{completed:true,dismissed:false,step:4,create_sample_candidate:true,line:line||'personal'});
      data=r.state;close();page='bot';
      render();
      toast('已生成示例待确认事项，核对后点击「确认并派工 →」即可');
      break;}
    case 'saveprovider':case 'saveprovideronly':case 'activateprovider':{
      const pid=key||(typeof activeWizardProviderId==='function'?activeWizardProviderId():'openai');
      const formData=typeof readProviderFormPayload==='function'?readProviderFormPayload(pid):{id:pid};
      const savePayload={...formData,enabled:true,worker_enabled:true};
      if(cmd==='activateprovider')savePayload.set_active=true;
      else if(cmd==='saveprovideronly')savePayload.set_active=false;
      const r=await api('/api/providers/save',savePayload);
      data=r.state;
      if(typeof onboardingUi!=='undefined'){
        onboardingUi._scanGen=(onboardingUi._scanGen||0)+1;
        onboardingUi.modelFormOpen=false;
        onboardingUi.newConnectionDraft=null;
        onboardingUi.draftPinnedModels=null;
        onboardingUi.customContextOpen=false;
        if(r.providers?.saved_id||r.providers?.selected)onboardingUi.selectedProvider=r.providers.saved_id||r.providers.selected;
      }
      if(modal.open&&document.getElementById('launchWizardBody')&&typeof renderLaunchWizardBody==='function')renderLaunchWizardBody();
      else render();
      toast(cmd==='activateprovider'?'已设为当前默认 AI 大脑':(cmd==='saveprovideronly'?'模型配置已保存':'模型配置已保存并启用'));
      break;}
    case 'testprovider':{
      const pid=key||(typeof activeWizardProviderId==='function'?activeWizardProviderId():'openai');
      const formData=typeof readProviderFormPayload==='function'?readProviderFormPayload(pid):{id:pid};
      const saved=await api('/api/providers/save',{...formData,enabled:true,set_active:false});
      data=saved.state;
      const realPid=saved.providers?.saved_id||saved.providers?.selected||(pid==='__new__'?'':pid);
      if(typeof onboardingUi!=='undefined'){
        onboardingUi.newConnectionDraft=null;
        onboardingUi.draftPinnedModels=null;
        if(realPid)onboardingUi.selectedProvider=realPid;
      }
      const tested=await api('/api/providers/test',{id:realPid});
      data=tested.state;
      if(typeof onboardingUi!=='undefined')onboardingUi.lastTestInfo={provider:tested.provider,model:tested.model,ms:tested.ms};
      if(modal.open&&document.getElementById('launchWizardBody')&&typeof renderLaunchWizardBody==='function')renderLaunchWizardBody();
      else render();
      toast(`✓ 连通测试通过 (${tested.ms}ms)`);
      break;}
    case 'deleteprovider':{
      const pid=key||(typeof activeWizardProviderId==='function'?activeWizardProviderId():'openai');
      if(pid==='__new__'){if(typeof onboardingUi!=='undefined')onboardingUi.newConnectionDraft=null;render();break;}
      const r=await api('/api/providers/delete',{id:pid});
      data=r.state;
      if(typeof onboardingUi!=='undefined'){onboardingUi.lastTestInfo=null;onboardingUi.selectedProvider='openai';onboardingUi.draftPinnedModels=null;}
      if(modal.open&&document.getElementById('launchWizardBody')&&typeof renderLaunchWizardBody==='function')renderLaunchWizardBody();
      else render();
      toast('已清除模型连接配置');
      break;}
    case 'togglecliagent':{
      const [aid,flag]=String(key||'').split(':');
      if(!aid)break;
      const enabled=flag==='1';
      await api('/api/providers/cli',{agent:aid,enabled});
      data=await api('/api/state');
      if(modal.open&&document.getElementById('agentOnboardBody')&&typeof renderAgentOnboardModal==='function'){
        document.getElementById('agentOnboardBody').outerHTML=renderAgentOnboardModal();
        if(typeof syncAllApPickers==='function')syncAllApPickers(modal);
      }
      if(modal.open&&document.getElementById('launchWizardBody')&&typeof renderLaunchWizardBody==='function')renderLaunchWizardBody();
      else render();
      toast(enabled?`已启用 ${names[aid]||aid}`:`已停用 ${names[aid]||aid}`);
      break;}
    case 'togglecliworker':{
      const nextVal=!Boolean(data?.providers?.deepseek_worker_enabled);
      const r=await api('/api/providers/cli',{deepseek_worker:nextVal});
      data=r.state;
      if(modal.open&&document.getElementById('launchWizardBody')&&typeof renderLaunchWizardBody==='function')renderLaunchWizardBody();
      else render();
      toast(nextVal?'已启用 DeepSeek 后台执行工位':'已停用 DeepSeek 后台执行工位');
      break;}
    case 'mcptoggleisolate':{
      const curPol=data?.mcp_hub?.policy||{isolate_cli_mcp:true,passthrough_native_cli:false};
      const curIso=curPol.isolate_cli_mcp!==false&&!curPol.passthrough_native_cli;
      const nextIso=!curIso;
      const r=await api('/api/mcp/policy',{isolate_cli_mcp:nextIso,passthrough_native_cli:!nextIso});
      data=r.state;
      render();
      toast(nextIso?'已开启 Veeco MCP Hub 统一收敛与 CLI 隔离':'已切换为透传本机 CLI 原生 MCP 配置');
      break;}
    case 'mcpfilter':{
      if(typeof mcpHubUi!=='undefined'){
        mcpHubUi.filter=['all','enabled','attention'].includes(key)?key:'all';
      }
      render();
      break;}
    case 'mcpdiscover':{
      if(typeof mcpHubUi!=='undefined')mcpHubUi.discovering=true;
      render();
      try{
        const r=await api('/api/mcp/discover',{});
        data=r.state;
        const addedN=(r.discovered_added||[]).length;
        toast(addedN?`新发现 ${addedN} 个本机 CLI MCP（默认关闭，可按需授权启用）`:'扫描完成，未发现新增本机 MCP');
      }finally{
        if(typeof mcpHubUi!=='undefined')mcpHubUi.discovering=false;
        render();
      }
      break;}
    case 'mcpopenform':{
      if(typeof mcpHubUi!=='undefined'){
        mcpHubUi.editingId='';
        mcpHubUi.draft=_mcpDefaultDraft(null);
        mcpHubUi.formOpen=true;
      }
      render();
      break;}
    case 'mcpcloseform':{
      if(typeof mcpHubUi!=='undefined'){
        mcpHubUi.formOpen=false;
        mcpHubUi.editingId='';
        mcpHubUi.draft=null;
      }
      render();
      break;}
    case 'mcpedit':{
      const srv=(data?.mcp_hub?.servers||[]).find(x=>x.id===key);
      if(!srv)break;
      if(typeof mcpHubUi!=='undefined'){
        mcpHubUi.editingId=srv.id;
        mcpHubUi.draft=_mcpDefaultDraft(srv);
        mcpHubUi.formOpen=true;
      }
      render();
      break;}
    case 'mcptoggleline':{
      if(typeof mcpHubUi==='undefined'||!mcpHubUi.draft)break;
      const formEl=document.getElementById('mcpServerForm');
      if(formEl)syncMcpFormDraft(formEl);
      const curLines=Array.isArray(mcpHubUi.draft.lines)?[...mcpHubUi.draft.lines]:[];
      const idx=curLines.indexOf(key);
      if(idx>=0)curLines.splice(idx,1);else if(key)curLines.push(key);
      mcpHubUi.draft.lines=curLines;
      render();
      break;}
    case 'mcptoggle':{
      const [sid,flag]=String(key||'').split(':');
      if(!sid)break;
      const enabled=flag==='1';
      const r=await api('/api/mcp/toggle',{id:sid,enabled});
      data=r.state;
      render();
      toast(enabled?`已启用 MCP：${sid}`:`已停用 MCP：${sid}`);
      break;}
    case 'mcpprobe':{
      if(!key)break;
      if(typeof mcpHubUi!=='undefined')mcpHubUi.busyId=key;
      render();
      try{
        const r=await api('/api/mcp/probe',{id:key});
        data=r.state;
        if(r.ok)toast(`✓ ${key} 连通正常（${r.ms}ms）`);
        else if(r.health_status==='auth_required')toast(`${key} 需要配置认证 Token（HTTP 401/403）`,'warn');
        else toast(`${key} 检测异常：${r.error||'连接失败'}`,'warn');
      }finally{
        if(typeof mcpHubUi!=='undefined')mcpHubUi.busyId='';
        render();
      }
      break;}
    case 'mcpprobeall':{
      if(typeof mcpHubUi!=='undefined')mcpHubUi.probingAll=true;
      render();
      try{
        const r=await api('/api/mcp/probe',{enabled_only:false});
        data=r.state;
        const okN=(r.results||[]).filter(x=>x.ok).length;
        const totN=(r.results||[]).length;
        toast(totN?`MCP 巡检完成：${okN}/${totN} 健康可用`:'暂无可巡检的 MCP 服务');
      }finally{
        if(typeof mcpHubUi!=='undefined')mcpHubUi.probingAll=false;
        render();
      }
      break;}
    case 'mcpdelete':{
      if(!key)break;
      const r=await api('/api/mcp/delete',{id:key});
      data=r.state;
      if(typeof mcpHubUi!=='undefined'&&mcpHubUi.editingId===key){
        mcpHubUi.formOpen=false;mcpHubUi.editingId='';mcpHubUi.draft=null;
      }
      render();
      toast(`已移除 MCP：${key}`);
      break;}
    case 'rescanproviders':{
      if(modal.open&&document.getElementById('launchWizardBody')&&typeof triggerWizardAgentScan==='function'){
        await triggerWizardAgentScan(true);
      }else{
        const reqDeleteSeq=customAgentDeleteSeq;
        const [st,sc]=await Promise.all([
          api('/api/state'),
          api('/api/providers/agents/custom',{action:'scan'}).catch(()=>null),
        ]);
        data=sanitizeCustomAgentState(st,reqDeleteSeq!==customAgentDeleteSeq);
        if(sc&&typeof onboardingUi!=='undefined')onboardingUi.scanResult=sc;
        render();
      }
      toast('已重新扫描本机 Agent 与推理引擎');
      break;}
    case 'setroutingmode':{
      const modeVal=key==='role'?'role':'auto';
      const r=await api('/api/providers/routing',{mode:modeVal});
      data=r.state;
      if(window._routingUiState)window._routingUiState.armedAgent='';
      render();
      toast(modeVal==='role'?'已切换为分工画布':'已切换为智能调度');
      break;}
    case 'setroutingstrategy':{
      const stratVal=['quality','balanced','fast'].includes(key)?key:'balanced';
      const r=await api('/api/providers/routing',{strategy:stratVal});
      data=r.state;
      render();
      toast('已切换智能调度档位');
      break;}
    case 'saveroutingnl':{
      const fsInp=document.getElementById('routingFsNlPref');
      const nlInp=(window._routingUiState?.fullscreen&&fsInp)?fsInp:(document.getElementById('routingNlPref')||fsInp);
      const nlText=String(nlInp?.value||'').trim();
      const r=await api('/api/providers/routing',{nl_preference:nlText});
      data=r.state;
      render();
      toast(nlText?'已保存自然语言调度偏好':'已清空自然语言偏好');
      break;}
    case 'simulaterouting':{
      const fsSim=document.getElementById('routingFsSimInput');
      const inp=(window._routingUiState?.fullscreen&&fsSim)?fsSim:(document.getElementById('routingSimInput')||fsSim);
      const simText=String(key||inp?.value||'').trim()||'帮我调研并生成周报';
      if(window._routingUiState){window._routingUiState.simText=simText;window._routingUiState.simBusy=true;}
      try{
        const profId=(!window._routingUiState?.creatingProfile&&window._routingUiState?.editingProfileId)?window._routingUiState.editingProfileId:'';
        const res=await api('/api/providers/routing/simulate',{text:simText,line:line||'personal',...(profId?{profile_id:profId}:{})});
        if(window._routingUiState)window._routingUiState.simResult=res;
      }finally{
        if(window._routingUiState)window._routingUiState.simBusy=false;
      }
      render();
      break;}
    case 'newroutingprofile':
    case 'newroutingprofilemodal':{
      if(typeof openRoutingProfileModal==='function'&&!window._routingUiState?.fullscreen){
        openRoutingProfileModal();
        break;
      }
      if(window._routingUiState){
        window._routingUiState.creatingProfile=true;
        window._routingUiState.editingProfileId='';
        window._routingUiState.profileNameDraft='';
        window._routingUiState.profileKind=(data?.providers?.routing?.mode==='auto')?'auto':'pipeline';
        window._routingUiState.composeItems=[];
      }
      render();
      document.getElementById('routingProfileName')?.focus();
      break;}
    case 'newskilldispatchprofile':{
      if(typeof openRoutingProfileModal==='function'){
        openRoutingProfileModal({kind:'skill_dispatch'});
      }
      break;}
    case 'newroutingprofilepreset':{
      if(typeof openRoutingProfileModal==='function'){
        openRoutingProfileModal({preset:key});
      }
      break;}
    case 'newcompositeprofile':{
      const profs=data?.providers?.routing?.profiles||[];
      if(!profs.length){toast('请先创建至少 1 套基础调度策略');break;}
      if(typeof openRoutingProfileModal==='function'&&!window._routingUiState?.fullscreen){
        openRoutingProfileModal({kind:'composite'});
        break;
      }
      if(window._routingUiState){
        window._routingUiState.creatingProfile=true;
        window._routingUiState.editingProfileId='';
        window._routingUiState.profileNameDraft='';
        window._routingUiState.profileKind='composite';
        window._routingUiState.composeMode='route';
        window._routingUiState.composeItems=profs.slice(0,2).map((p,i)=>({profile_id:p.id,domain:i===0?'code':'any',condition:'',label:''}));
      }
      render();
      document.getElementById('routingProfileName')?.focus();
      break;}
    case 'rpmapplypreset':{
      if(typeof applyRoutingProfileModalPreset==='function')applyRoutingProfileModalPreset(key);
      break;}
    case 'moveagentorder':{
      const [aid,deltaStr]=String(key||'').split(':');
      const delta=Number(deltaStr||0);
      if(!aid||!delta)break;
      const curList=(data?.providers?.cli_agents||[]).filter(c=>c&&c.enabled).map(c=>c.id);
      const baseOrder=Array.isArray(data?.providers?.agent_order)&&data.providers.agent_order.length
        ?[...data.providers.agent_order]
        :[...curList];
      for(const id of curList)if(!baseOrder.includes(id))baseOrder.push(id);
      const enabledOrdered=baseOrder.filter(id=>curList.includes(id));
      const idx=enabledOrdered.indexOf(aid);
      const nextIdx=idx+delta;
      if(idx<0||nextIdx<0||nextIdx>=enabledOrdered.length)break;
      const [moved]=enabledOrdered.splice(idx,1);
      enabledOrdered.splice(nextIdx,0,moved);
      const rest=baseOrder.filter(id=>!enabledOrdered.includes(id));
      const r=await api('/api/providers/routing',{agent_order:[...enabledOrdered,...rest]});
      data=r.state||data;
      render();
      toast('已调整默认 Agent 优先级');
      break;}
    case 'rpmsetkind':{
      const st=window._routingProfileModalState;
      if(!st)break;
      st.kind=['skill_dispatch','orchestrator','pipeline','auto','composite'].includes(key)?key:'orchestrator';
      if(st.kind==='skill_dispatch'){
        if(typeof _ensureSkillDispatchSeeded==='function')_ensureSkillDispatchSeeded(st);
        if(typeof _loadLocalSkillsForRoutingModal==='function')_loadLocalSkillsForRoutingModal();
      }
      if(st.kind==='composite'&&(!Array.isArray(st.composeItems)||!st.composeItems.length)){
        const other=(data?.providers?.routing?.profiles||[]).filter(p=>p&&p.id!==st.editingId);
        st.composeItems=other.slice(0,2).map((p,i)=>({profile_id:p.id,domain:i===0?'code':'any',condition:'',label:''}));
      }
      if(typeof renderRoutingProfileModalBody==='function')renderRoutingProfileModalBody();
      break;}
    case 'rpmsetthinking':{
      const st=window._routingProfileModalState;
      const idx=Number(key);
      if(!st||Number.isNaN(idx)||!Array.isArray(st.modelPool)||!st.modelPool[idx])break;
      const picked=st.modelPool[idx];
      st.thinkingModel=picked.agent;
      st.thinkingModelParams={...(picked.model_params||{})};
      if(typeof renderRoutingProfileModalBody==='function')renderRoutingProfileModalBody();
      break;}
    case 'rpmrmpoolitem':{
      const st=window._routingProfileModalState;
      const idx=Number(key);
      if(!st||Number.isNaN(idx)||!Array.isArray(st.modelPool)||st.modelPool.length<=1||!st.modelPool[idx])break;
      const removed=st.modelPool[idx];
      st.modelPool=st.modelPool.filter((_,i)=>i!==idx);
      const rk=typeof _rpmPoolKey==='function'?_rpmPoolKey(removed.agent,removed.model_params):removed.agent;
      const tk=typeof _rpmPoolKey==='function'?_rpmPoolKey(st.thinkingModel,st.thinkingModelParams):st.thinkingModel;
      if(rk===tk&&st.modelPool.length){
        st.thinkingModel=st.modelPool[0].agent;
        st.thinkingModelParams={...(st.modelPool[0].model_params||{})};
      }
      if(typeof renderRoutingProfileModalBody==='function')renderRoutingProfileModalBody();
      break;}
    case 'rpmquickaddpool':{
      const st=window._routingProfileModalState;
      const aid=String(key||'').trim();
      if(!st||!aid)break;
      const pool=Array.isArray(st.modelPool)?st.modelPool:[];
      if(pool.length>=16){toast('模型集合最多支持 16 个模型');break;}
      if(!pool.some(m=>m.agent===aid&&(!m.model_params||!Object.keys(m.model_params).length))){
        pool.push({id:`mp_${Date.now().toString(36).slice(-5)}`,agent:aid,model_params:{},note:''});
        st.modelPool=pool;
        if(typeof renderRoutingProfileModalBody==='function')renderRoutingProfileModalBody();
      }
      break;}
    case 'rpmresetdispatchskill':{
      const st=window._routingProfileModalState;
      if(!st)break;
      st.dispatchSkill=typeof _defaultDispatchSkillTemplate==='function'?_defaultDispatchSkillTemplate():'';
      st.dispatchSkillSlug='';
      st.previewTemplateKey='';
      if(typeof renderRoutingProfileModalBody==='function')renderRoutingProfileModalBody();
      toast('已恢复默认调度 Skill 模板');
      break;}
    case 'rpmpreviewskilltpl':{
      const st=window._routingProfileModalState;
      if(!st)break;
      const skillEl=document.getElementById('rpmDispatchSkill');
      if(skillEl){
        st.dispatchSkill=skillEl.value;
        st._lastSelStart=skillEl.selectionStart;
        st._lastSelEnd=skillEl.selectionEnd;
        st._lastScrollTop=skillEl.scrollTop;
      }
      st.previewTemplateKey=st.previewTemplateKey===key?'':String(key||'');
      if(typeof renderRoutingProfileModalBody==='function')renderRoutingProfileModalBody();
      if(!st.previewTemplateKey){
        const ed=document.getElementById('rpmDispatchSkill');
        if(ed){
          if(typeof st._lastScrollTop==='number')ed.scrollTop=st._lastScrollTop;
          ed.focus({preventScroll:true});
          if(typeof st._lastSelStart==='number')try{ed.setSelectionRange(st._lastSelStart,st._lastSelEnd??st._lastSelStart);}catch{}
        }
      }
      break;}
    case 'rpmcloseskilltpl':{
      const st=window._routingProfileModalState;
      if(!st)break;
      st.previewTemplateKey='';
      if(typeof renderRoutingProfileModalBody==='function')renderRoutingProfileModalBody();
      const ed=document.getElementById('rpmDispatchSkill');
      if(ed){
        if(typeof st._lastScrollTop==='number')ed.scrollTop=st._lastScrollTop;
        ed.focus({preventScroll:true});
        if(typeof st._lastSelStart==='number')try{ed.setSelectionRange(st._lastSelStart,st._lastSelEnd??st._lastSelStart);}catch{}
      }
      break;}
    case 'rpmapplyskilltpl':{
      const st=window._routingProfileModalState;
      const tpl=typeof _getDispatchSkillTemplate==='function'?_getDispatchSkillTemplate(key):null;
      if(!st||!tpl)break;
      st.dispatchSkill=tpl.body;
      st.dispatchSkillSlug='';
      st.previewTemplateKey='';
      st.modalSkillView='edit';
      if(!String(st.name||'').trim()&&tpl.defaultName)st.name=tpl.defaultName;
      if(typeof renderRoutingProfileModalBody==='function')renderRoutingProfileModalBody();
      document.getElementById('rpmDispatchSkill')?.focus({preventScroll:true});
      toast(`已应用模板「${tpl.label}」`);
      break;}
    case 'rpmappendskilltpl':{
      const st=window._routingProfileModalState;
      const tpl=typeof _getDispatchSkillTemplate==='function'?_getDispatchSkillTemplate(key):null;
      if(!st||!tpl)break;
      const skillEl=document.getElementById('rpmDispatchSkill');
      const cur=String(skillEl?skillEl.value:(st.dispatchSkill||'')).trim();
      st.dispatchSkill=(cur?(cur+'\n\n'+tpl.body):tpl.body).slice(0,12000);
      st.previewTemplateKey='';
      st.modalSkillView='edit';
      if(typeof renderRoutingProfileModalBody==='function')renderRoutingProfileModalBody();
      const ed=document.getElementById('rpmDispatchSkill');
      if(ed){ed.scrollTop=ed.scrollHeight;ed.focus({preventScroll:true});}
      toast(`已追加模板「${tpl.label}」`);
      break;}
    case 'rpmsetmodalskillview':{
      const st=window._routingProfileModalState;
      if(!st)break;
      const skillEl=document.getElementById('rpmDispatchSkill');
      if(skillEl){
        st.dispatchSkill=skillEl.value;
        st._lastSelStart=skillEl.selectionStart;
        st._lastSelEnd=skillEl.selectionEnd;
        st._lastScrollTop=skillEl.scrollTop;
      }
      st.previewTemplateKey='';
      st.modalSkillView=key==='preview'?'preview':'edit';
      if(typeof renderRoutingProfileModalBody==='function')renderRoutingProfileModalBody();
      if(st.modalSkillView==='edit'){
        const ed=document.getElementById('rpmDispatchSkill');
        if(ed){
          if(typeof st._lastScrollTop==='number')ed.scrollTop=st._lastScrollTop;
          ed.focus({preventScroll:true});
          if(typeof st._lastSelStart==='number')try{ed.setSelectionRange(st._lastSelStart,st._lastSelEnd??st._lastSelStart);}catch{}
        }
      }
      break;}
    case 'rpmtogglefssidebar':{
      const st=window._routingProfileModalState;
      if(!st)break;
      const skillEl=document.getElementById('rpmDispatchSkill');
      if(skillEl)st.dispatchSkill=skillEl.value;
      st.skillFsSidebarOpen=!(st.skillFsSidebarOpen!==false);
      if(typeof renderRoutingProfileModalBody==='function')renderRoutingProfileModalBody();
      break;}
    case 'rpmmdformat':{
      _rpmApplyMdAction(key);
      break;}
    case 'rpminsertmodelref':{
      const idx=Number(key);
      if(!Number.isNaN(idx))_rpmInsertModelRef(idx);
      break;}
    case 'rpmtoggleskillfs':{
      const st=window._routingProfileModalState;
      if(!st)break;
      const skillEl=document.getElementById('rpmDispatchSkill');
      if(skillEl){
        st.dispatchSkill=skillEl.value;
        st._lastSelStart=skillEl.selectionStart;
        st._lastSelEnd=skillEl.selectionEnd;
      }
      const nameEl=document.getElementById('routingProfileName');
      if(nameEl)st.name=nameEl.value;
      st.skillFullscreen=!st.skillFullscreen;
      if(typeof closeApPicker==='function')closeApPicker();
    if(typeof closeSettingsQuickMenu==='function')closeSettingsQuickMenu();
      if(typeof renderRoutingProfileModalBody==='function')renderRoutingProfileModalBody();
      const ed=document.getElementById('rpmDispatchSkill');
      if(ed){
        ed.focus({preventScroll:true});
        if(typeof st._lastSelStart==='number')try{ed.setSelectionRange(st._lastSelStart,st._lastSelEnd??st._lastSelStart);}catch{}
      }
      break;}
    case 'rpmsetskillfsview':{
      const st=window._routingProfileModalState;
      if(!st)break;
      const skillEl=document.getElementById('rpmDispatchSkill');
      if(skillEl)st.dispatchSkill=skillEl.value;
      st.skillFsView=['edit','split','preview'].includes(key)?key:'split';
      if(typeof renderRoutingProfileModalBody==='function')renderRoutingProfileModalBody();
      if(st.skillFsView!=='preview')document.getElementById('rpmDispatchSkill')?.focus({preventScroll:true});
      break;}
    case 'rpmsyncdispatchskill':{
      const st=window._routingProfileModalState;
      if(!st)break;
      const skillEl=document.getElementById('rpmDispatchSkill');
      const bodyTxt=String(skillEl?skillEl.value:(st.dispatchSkill||'')).trim();
      if(!bodyTxt){toast('请先填写调度 Skill 内容');skillEl?.focus();break;}
      const nameEl=document.getElementById('routingProfileName');
      const profName=String(nameEl?nameEl.value:(st.name||'')).trim()||'自定义调度';
      const rawSlug=st.dispatchSkillSlug||('dispatch-'+profName.toLowerCase().replace(/[^a-z0-9]+/g,'-').replace(/^-+|-+$/g,'')||'dispatch-skill-'+Date.now().toString(36).slice(-4));
      const cleanSlug=rawSlug.replace(/[^a-z0-9_-]/g,'').slice(0,48)||('dispatch-skill-'+Date.now().toString(36).slice(-4));
      try{
        const existingSkill=(st.localSkills||[]).find(s=>s&&s.slug===cleanSlug&&s.scope==='global');
        if(existingSkill){
          await api('/api/skills/update',{
            id:existingSkill.id,
            name:`${profName} 调度 Skill`,
            description:`Veeco 自定义调度策略「${profName}」使用的调度 Skill`,
            body:bodyTxt,
          });
          st.dispatchSkillSlug=cleanSlug;
          toast(`已同步更新本地 Skill「${cleanSlug}」`);
        }else{
          const created=await api('/api/skills/create',{
            scope:'global',
            slug:cleanSlug,
            name:`${profName} 调度 Skill`,
            description:`Veeco 自定义调度策略「${profName}」使用的调度 Skill`,
            body:bodyTxt,
            sync_targets:['agents','codex','claude','antigravity'],
          });
          st.dispatchSkillSlug=created?.slug||cleanSlug;
          st.localSkillsLoaded=false;
          if(typeof _loadLocalSkillsForRoutingModal==='function')_loadLocalSkillsForRoutingModal();
          toast(`已保存至本机 Skill 库「${st.dispatchSkillSlug}」`);
        }
        if(typeof renderRoutingProfileModalBody==='function')renderRoutingProfileModalBody();
      }catch(err){
        toast(err?.message||'同步到本机 Skill 库失败');
      }
      break;}
    case 'rpmsetstrategy':{
      const st=window._routingProfileModalState;
      if(!st)break;
      st.strategy=['quality','balanced','fast'].includes(key)?key:'balanced';
      if(typeof renderRoutingProfileModalBody==='function')renderRoutingProfileModalBody();
      break;}
    case 'rpmaddstage':{
      const st=window._routingProfileModalState;
      if(!st||!Array.isArray(st.stages)||st.stages.length>=8)break;
      const newId='st_'+Math.random().toString(36).slice(2,8);
      st.stages.push({id:newId,name:`环节 ${st.stages.length+1}`,role:'execute',role_label:'执行',duty:'',agent:'auto',model_params:{}});
      st.editingStageId=newId;
      if(typeof renderRoutingProfileModalBody==='function')renderRoutingProfileModalBody();
      break;}
    case 'rpmremovestage':{
      const st=window._routingProfileModalState;
      if(!st||!Array.isArray(st.stages)||st.stages.length<=1)break;
      st.stages=st.stages.filter(s=>s.id!==key);
      if(st.editingStageId===key)st.editingStageId='';
      if(typeof renderRoutingProfileModalBody==='function')renderRoutingProfileModalBody();
      break;}
    case 'rpmtogglestageedit':{
      const st=window._routingProfileModalState;
      if(!st)break;
      st.editingStageId=st.editingStageId===key?'':key;
      if(typeof renderRoutingProfileModalBody==='function')renderRoutingProfileModalBody();
      break;}
    case 'rpmsetstagerole':{
      const st=window._routingProfileModalState;
      if(!st)break;
      const [sid,rk]=String(key||'').split(':');
      const stage=(st.stages||[]).find(s=>s.id===sid);
      if(stage&&['plan','execute','review'].includes(rk)){
        stage.role=rk;
        stage.role_label=rk==='plan'?'思考':(rk==='review'?'验收':appUiText('执行'));
      }
      if(typeof renderRoutingProfileModalBody==='function')renderRoutingProfileModalBody();
      break;}
    case 'rpmtogglebriefplan':{
      const st=window._routingProfileModalState;
      if(!st)break;
      st.briefPlan=!st.briefPlan;
      if(typeof renderRoutingProfileModalBody==='function')renderRoutingProfileModalBody();
      break;}
    case 'rpmsetcomposemode':{
      const st=window._routingProfileModalState;
      if(!st)break;
      st.composeMode=key==='chain'?'chain':'route';
      if(typeof renderRoutingProfileModalBody==='function')renderRoutingProfileModalBody();
      break;}
    case 'rpmaddcompose':{
      const st=window._routingProfileModalState;
      if(!st)break;
      const other=(data?.providers?.routing?.profiles||[]).filter(p=>p&&p.id!==st.editingId);
      if(!other.length||st.composeItems.length>=8)break;
      st.composeItems.push({profile_id:other[0].id,domain:'any',condition:'',label:''});
      if(typeof renderRoutingProfileModalBody==='function')renderRoutingProfileModalBody();
      break;}
    case 'rpmrmcompose':{
      const st=window._routingProfileModalState;
      const idx=Number(key);
      if(!st||Number.isNaN(idx))break;
      st.composeItems=(st.composeItems||[]).filter((_,i)=>i!==idx);
      if(typeof renderRoutingProfileModalBody==='function')renderRoutingProfileModalBody();
      break;}
    case 'rpmmovecompose':{
      const st=window._routingProfileModalState;
      const [idxStr,deltaStr]=String(key||'').split(':');
      const idx=Number(idxStr),delta=Number(deltaStr);
      if(!st||Number.isNaN(idx)||Number.isNaN(delta))break;
      const items=[...(st.composeItems||[])];
      const nextIdx=idx+delta;
      if(idx<0||nextIdx<0||nextIdx>=items.length)break;
      const [it]=items.splice(idx,1);
      items.splice(nextIdx,0,it);
      st.composeItems=items;
      if(typeof renderRoutingProfileModalBody==='function')renderRoutingProfileModalBody();
      break;}
    case 'saveroutingprofilemodal':{
      const st=window._routingProfileModalState;
      if(!st)break;
      const nameInp=document.getElementById('routingProfileName');
      const nameVal=String(nameInp?.value??st.name??'').trim();
      if(!nameVal){toast('请输入策略名称');nameInp?.focus();break;}
      const nlInp=document.getElementById('rpmNlPref');
      if(nlInp)st.nlPreference=String(nlInp.value||'').trim();
      const skillInp=document.getElementById('rpmDispatchSkill');
      if(skillInp)st.dispatchSkill=String(skillInp.value||'');
      let payload=null;
      if(st.kind==='skill_dispatch'){
        const poolItems=(st.modelPool||[]).map((m,idx)=>({
          id:m.id||`mp_${idx+1}`,
          agent:m.agent,
          model_params:m.model_params||{},
          note:String(m.note||'').trim(),
        })).filter(m=>m.agent&&m.agent!=='auto'&&m.agent!=='none');
        if(!poolItems.length){toast('请至少在模型集合中添加 1 个模型');break;}
        const thinkAgent=(st.thinkingModel&&st.thinkingModel!=='auto')?st.thinkingModel:poolItems[0].agent;
        const thinkParams=(st.thinkingModel&&st.thinkingModel!=='auto')?(st.thinkingModelParams||{}):(poolItems[0].model_params||{});
        payload={
          ...(st.editingId?{id:st.editingId}:{}),
          name:nameVal,
          kind:'skill_dispatch',
          brief_plan:st.briefPlan!==false,
          thinking_model:thinkAgent,
          thinking_model_params:thinkParams,
          model_pool:poolItems,
          dispatch_skill:String(st.dispatchSkill||'').trim(),
          dispatch_skill_slug:String(st.dispatchSkillSlug||'').trim(),
        };
      }else if(st.kind==='composite'){
        const items=(st.composeItems||[]).map((it,i)=>{
          const condEl=document.getElementById(`rpmCompCond_${i}`);
          return {...it,condition:String(condEl?condEl.value:(it.condition||'')).trim()};
        });
        if(!items.length){toast('请至少添加 1 个子策略');break;}
        payload={
          ...(st.editingId?{id:st.editingId}:{}),
          name:nameVal,
          kind:'composite',
          compose_mode:st.composeMode==='chain'?'chain':'route',
          compose_items:items,
        };
      }else if(st.kind==='orchestrator'){
        const orch=st.orchestrator||'auto';
        const exec=st.executor||'auto';
        payload={
          ...(st.editingId?{id:st.editingId}:{}),
          name:nameVal,
          kind:'orchestrator',
          mode:'role',
          strategy:'balanced',
          nl_preference:'',
          brief_plan:st.briefPlan!==false,
          orchestrator:orch,
          orchestrator_params:st.orchestratorParams||{},
          planner:orch,
          executor:exec,
          executor_params:st.executorParams||{},
          executor_fallback:st.executorFallback||'auto',
          executor_fallback_params:st.executorFallbackParams||{},
          reviewer:orch,
        };
      }else if(st.kind==='auto'){
        payload={
          ...(st.editingId?{id:st.editingId}:{}),
          name:nameVal,
          kind:'auto',
          mode:'auto',
          strategy:['quality','balanced','fast'].includes(st.strategy)?st.strategy:'balanced',
          nl_preference:st.nlPreference||'',
          brief_plan:st.briefPlan!==false,
        };
      }else{
        const cleanStages=(st.stages||[]).map((s,idx)=>({
          id:s.id||`st_${idx+1}`,
          name:String(s.name||'').trim()||`环节 ${idx+1}`,
          role:['plan','execute','review'].includes(s.role)?s.role:'execute',
          role_label:String(s.role_label||'').trim()||(s.role==='plan'?'思考':(s.role==='review'?'验收':'执行')),
          duty:String(s.duty||'').trim(),
          agent:s.agent||'auto',
          model_params:s.model_params||{},
        }));
        const planStage=cleanStages.find(s=>s.role==='plan')||cleanStages[0];
        const execStage=cleanStages.find(s=>s.role==='execute')||cleanStages[Math.min(1,cleanStages.length-1)];
        const revStage=cleanStages.find(s=>s.role==='review')||cleanStages[cleanStages.length-1];
        payload={
          ...(st.editingId?{id:st.editingId}:{}),
          name:nameVal,
          kind:'pipeline',
          mode:'role',
          strategy:'balanced',
          nl_preference:'',
          brief_plan:st.briefPlan!==false,
          planner:planStage?.agent||'auto',
          executor:execStage?.agent||'auto',
          executor_fallback:st.executorFallback||'auto',
          executor_fallback_params:st.executorFallbackParams||{},
          reviewer:revStage?.agent||'auto',
          stages:cleanStages,
        };
      }
      const applyTarget=st.applyTarget;
      const r=await api('/api/providers/routing',{save_profile:payload});
      data=r.state;
      const savedList=data?.providers?.routing?.profiles||[];
      const saved=(st.editingId&&savedList.find(p=>p.id===st.editingId))||savedList.find(p=>p.name===nameVal)||savedList[savedList.length-1];
      close();
      render();
      if(applyTarget&&applyTarget.scope&&saved?.id&&typeof commitExecCascadeSelection==='function'){
        const trigEl=applyTarget.triggerId?document.querySelector(`[data-picker-trigger="${CSS.escape(applyTarget.triggerId)}"]`):null;
        await commitExecCascadeSelection({
          scope:applyTarget.scope,
          taskId:applyTarget.taskId||'',
          threadId:applyTarget.threadId||'',
          routingSlot:'',
          agent:'route:'+saved.id,
          modelParams:typeof emptyModelParams==='function'?emptyModelParams():{},
          triggerEl:trigEl,
          keepOpen:false,
        });
        toast(`已保存并切换为「${nameVal}」`);
      }else{
        toast(`已保存调度策略「${nameVal}」`);
      }
      break;}
    case 'selectroutingprofile':{
      const pr=(data?.providers?.routing?.profiles||[]).find(x=>x&&x.id===key);
      if(!pr)break;
      if(window._routingUiState){
        window._routingUiState.creatingProfile=false;
        window._routingUiState.editingProfileId=pr.id;
        window._routingUiState.profileNameDraft=pr.name;
        window._routingUiState.profileKind=pr.kind||'pipeline';
        window._routingUiState.composeMode=pr.compose_mode||'route';
        window._routingUiState.composeItems=(pr.compose_items||[]).map(it=>({...it}));
      }
      if(pr.kind!=='composite'){
        const r=await api('/api/providers/routing',{
          mode:pr.mode,
          strategy:pr.strategy,
          nl_preference:pr.nl_preference,
          brief_plan:pr.brief_plan,
          executor_fallback:pr.executor_fallback||'auto',
          executor_fallback_params:pr.executor_fallback_params||{},
          lane_overrides:pr.lane_overrides,
          lane_override_params:pr.lane_override_params||{},
          ...(pr.mode==='role'?{stages:pr.stages}:{}),
        });
        data=r.state;
      }
      render();
      break;}
    case 'cancelroutingprofile':{
      if(window._routingUiState){
        window._routingUiState.creatingProfile=false;
        window._routingUiState.editingProfileId='';
        window._routingUiState.profileNameDraft='';
        window._routingUiState.profileKind=(data?.providers?.routing?.mode==='auto')?'auto':'pipeline';
      }
      render();
      break;}
    case 'setcomposemode':{
      if(window._routingUiState){
        window._routingUiState.composeMode=(key==='chain')?'chain':'route';
      }
      render();
      break;}
    case 'addcomposeitem':{
      const editingId=window._routingUiState?.editingProfileId||'';
      const profs=(data?.providers?.routing?.profiles||[]).filter(p=>p&&p.id!==editingId);
      if(!profs.length||!window._routingUiState)break;
      const items=Array.isArray(window._routingUiState.composeItems)?[...window._routingUiState.composeItems]:[];
      if(items.length>=8)break;
      items.push({profile_id:profs[0].id,domain:'any',condition:'',label:''});
      window._routingUiState.composeItems=items;
      render();
      break;}
    case 'rmcomposeitem':{
      const idx=Number(key);
      if(!window._routingUiState||Number.isNaN(idx))break;
      window._routingUiState.composeItems=(window._routingUiState.composeItems||[]).filter((_,i)=>i!==idx);
      render();
      break;}
    case 'movecomposeitem':{
      const [idxStr,deltaStr]=String(key||'').split(':');
      const idx=Number(idxStr),delta=Number(deltaStr);
      if(!window._routingUiState||Number.isNaN(idx)||Number.isNaN(delta))break;
      const items=[...(window._routingUiState.composeItems||[])];
      const nextIdx=idx+delta;
      if(idx<0||nextIdx<0||nextIdx>=items.length)break;
      const [it]=items.splice(idx,1);
      items.splice(nextIdx,0,it);
      window._routingUiState.composeItems=items;
      render();
      break;}
    case 'saveroutingprofile':{
      const uiSt=window._routingUiState;
      const nameInp=document.getElementById('routingProfileName');
      const nameVal=String(nameInp?.value??uiSt?.profileNameDraft??'').trim();
      if(!nameVal){toast('请输入调度策略名称');nameInp?.focus();break;}
      const curR=data?.providers?.routing||{};
      const isComposite=uiSt?.profileKind==='composite';
      const payload=isComposite
        ?{
            ...(uiSt?.editingProfileId&&!uiSt?.creatingProfile?{id:uiSt.editingProfileId}:{}),
            name:nameVal,
            kind:'composite',
            compose_mode:uiSt.composeMode==='chain'?'chain':'route',
            compose_items:(uiSt.composeItems||[]).map((it,i)=>{
              const condEl=document.getElementById(`rcCompCond_${i}`);
              return {...it,condition:String(condEl?condEl.value:(it.condition||'')).trim()};
            }),
          }
        :{
            ...(uiSt?.editingProfileId&&!uiSt?.creatingProfile?{id:uiSt.editingProfileId}:{}),
            name:nameVal,
            kind:curR.mode==='auto'?'auto':'pipeline',
            mode:curR.mode==='auto'?'auto':'role',
            strategy:curR.strategy||'balanced',
            nl_preference:curR.nl_preference||'',
            brief_plan:curR.brief_plan!==false,
            lane_overrides:curR.lane_overrides||{},
            lane_override_params:curR.lane_override_params||{},
            planner:curR.planner||'auto',
            executor:curR.executor||'auto',
            executor_fallback:curR.executor_fallback||'auto',
            executor_fallback_params:curR.executor_fallback_params||{},
            reviewer:curR.reviewer||'auto',
            stages:curR.stages||[],
          };
      const r=await api('/api/providers/routing',{save_profile:payload});
      data=r.state;
      const savedList=data?.providers?.routing?.profiles||[];
      const saved=savedList.find(p=>p.name===nameVal)||savedList[savedList.length-1];
      if(uiSt){
        uiSt.creatingProfile=false;
        uiSt.editingProfileId=saved?.id||'';
        uiSt.profileNameDraft=saved?.name||nameVal;
      }
      render();
      toast(`已保存调度策略「${nameVal}」`);
      break;}
    case 'deleteroutingprofile':{
      if(!key)break;
      const r=await api('/api/providers/routing',{delete_profile:key});
      data=r.state;
      if(window._routingUiState){
        window._routingUiState.creatingProfile=false;
        window._routingUiState.editingProfileId='';
        window._routingUiState.profileNameDraft='';
        window._routingUiState.profileKind=(data?.providers?.routing?.mode==='auto')?'auto':'pipeline';
      }
      if(modal.open&&modal.classList.contains('routing-profile-modal'))close();
      render();
      toast('已删除自定义调度策略');
      break;}
    case 'openroutingfullscreen':{
      if(window._routingUiState){
        window._routingUiState.fullscreen=true;
        window._routingUiState.armedAgent='';
        const stages=data?.providers?.routing?.stages||[];
        if(!window._routingUiState.selectedStageId&&stages.length)window._routingUiState.selectedStageId=stages[0].id;
      }
      render();
      break;}
    case 'closeroutingfullscreen':{
      if(window._routingUiState){
        window._routingUiState.fullscreen=false;
        window._routingUiState.armedAgent='';
      }
      render();
      break;}
    case 'selectroutingstage':{
      if(window._routingUiState){
        if(window._routingUiState.fullscreen){
          window._routingUiState.selectedStageId=key||'';
        }else{
          window._routingUiState.selectedStageId=window._routingUiState.selectedStageId===key?'':(key||'');
        }
      }
      render();
      break;}
    case 'addroutingstage':
    case 'addroutingstageat':{
      const stages=(data?.providers?.routing?.stages||[]).map(s=>({...s}));
      if(!stages.length){
        const rPol=data?.providers?.routing||{};
        stages.push(
          {id:'planner',name:'思考 / 规划',role:'plan',duty:'调研上下文、拆解方案与前置风险点',agent:rPol.planner||'auto'},
          {id:'executor',name:'执行 / 交付',role:'execute',duty:'写代码、跑命令、操作工具与生成交付物',agent:rPol.executor||'auto'},
          {id:'reviewer',name:'验收 / 复核',role:'review',duty:'独立核验交付结果与验收标准是否达标',agent:rPol.reviewer||'auto'}
        );
      }
      if(stages.length>=8){toast('流水线最多支持 8 个环节');break;}
      const sid='stage_'+Date.now().toString(36).slice(-5);
      const newStage={id:sid,name:'自定义环节',role:'execute',duty:'执行本阶段指定工作并在完成后交接下游',agent:'auto'};
      const insertAt=cmd==='addroutingstageat'&&key!==''&&!Number.isNaN(Number(key))
        ?Math.max(0,Math.min(stages.length,Number(key)))
        :stages.length;
      stages.splice(insertAt,0,newStage);
      const r=await api('/api/providers/routing',{mode:'role',stages});
      data=r.state;
      if(window._routingUiState)window._routingUiState.selectedStageId=sid;
      render();
      toast('已添加环节，可自由调整名称与职能');
      break;}
    case 'removeroutingstage':{
      const stages=(data?.providers?.routing?.stages||[]).map(s=>({...s})).filter(s=>s.id!==key);
      if(!stages.length){toast('流水线至少保留 1 个环节');break;}
      const r=await api('/api/providers/routing',{mode:'role',stages});
      data=r.state;
      if(window._routingUiState&&window._routingUiState.selectedStageId===key){
        window._routingUiState.selectedStageId=window._routingUiState.fullscreen?(stages[0]?.id||''):'';
      }
      render();
      toast('已删除环节');
      break;}
    case 'moveroutingstage':{
      const [sid,dirStr]=String(key||'').split(':');
      const delta=Number(dirStr||0);
      const stages=(data?.providers?.routing?.stages||[]).map(s=>({...s}));
      const idx=stages.findIndex(s=>s.id===sid);
      const nextIdx=idx+delta;
      if(idx<0||nextIdx<0||nextIdx>=stages.length)break;
      const [item]=stages.splice(idx,1);
      stages.splice(nextIdx,0,item);
      const r=await api('/api/providers/routing',{mode:'role',stages});
      data=r.state;
      render();
      toast('已调整环节顺序');
      break;}
    case 'setroutingstagerole':{
      const [sid,roleVal]=String(key||'').split(':');
      if(!['plan','execute','review'].includes(roleVal))break;
      const stages=(data?.providers?.routing?.stages||[]).map(s=>({...s}));
      const st=stages.find(s=>s.id===sid);
      if(!st)break;
      st.role=roleVal;
      const r=await api('/api/providers/routing',{mode:'role',stages});
      data=r.state;
      render();
      toast('已更新环节职能');
      break;}
    case 'applyroutingstagepreset':{
      const [sid,presetKey]=String(key||'').split(':');
      const preset=(typeof ROUTING_STAGE_PRESETS!=='undefined'?ROUTING_STAGE_PRESETS:[]).find(p=>p.key===presetKey);
      if(!preset)break;
      const stages=(data?.providers?.routing?.stages||[]).map(s=>({...s}));
      const st=stages.find(s=>s.id===sid);
      if(!st)break;
      st.name=preset.name;
      st.role=preset.role;
      st.duty=preset.duty;
      const r=await api('/api/providers/routing',{mode:'role',stages});
      data=r.state;
      render();
      toast('已套用「'+preset.name+'」');
      break;}
    case 'savestageinspector':{
      const sid=String(key||window._routingUiState?.selectedStageId||'');
      const isFs=Boolean(window._routingUiState?.fullscreen);
      const nameEl=document.getElementById(isFs?'rcFsStageNameInput':'rcStageNameInput')||document.getElementById('rcFsStageNameInput')||document.getElementById('rcStageNameInput');
      const roleLblEl=document.getElementById(isFs?'rcFsStageRoleLabelInput':'rcStageRoleLabelInput')||document.getElementById('rcFsStageRoleLabelInput')||document.getElementById('rcStageRoleLabelInput');
      const dutyEl=document.getElementById(isFs?'rcFsStageDutyInput':'rcStageDutyInput')||document.getElementById('rcFsStageDutyInput')||document.getElementById('rcStageDutyInput');
      const newName=String(nameEl?.value||'').trim();
      const newRoleLbl=String(roleLblEl?.value||'').trim();
      const newDuty=String(dutyEl?.value||'').trim();
      if(!newName){toast('环节名称不能为空');break;}
      const stages=(data?.providers?.routing?.stages||[]).map(s=>({...s}));
      const st=stages.find(s=>s.id===sid);
      if(!st)break;
      st.name=newName;
      if(newRoleLbl)st.role_label=newRoleLbl;
      st.duty=newDuty;
      const r=await api('/api/providers/routing',{mode:'role',stages});
      data=r.state;
      render();
      toast('已保存环节设置');
      break;}
    case 'savecustomrole':{
      const sid=String(key||window._routingUiState?.selectedStageId||'');
      const isFs=Boolean(window._routingUiState?.fullscreen);
      const roleLblEl=document.getElementById(isFs?'rcFsStageRoleLabelInput':'rcStageRoleLabelInput')||document.getElementById('rcFsStageRoleLabelInput')||document.getElementById('rcStageRoleLabelInput');
      const nameEl=document.getElementById(isFs?'rcFsStageNameInput':'rcStageNameInput')||document.getElementById('rcFsStageNameInput')||document.getElementById('rcStageNameInput');
      const dutyEl=document.getElementById(isFs?'rcFsStageDutyInput':'rcStageDutyInput')||document.getElementById('rcFsStageDutyInput')||document.getElementById('rcStageDutyInput');
      const st=(data?.providers?.routing?.stages||[]).find(s=>s.id===sid);
      const label=String(roleLblEl?.value||nameEl?.value||st?.role_label||st?.name||'').trim();
      if(!label){toast('请填写职能标签');break;}
      const role=st?.role||'execute';
      const duty=String(dutyEl?.value??st?.duty??'').trim();
      const r=await api('/api/providers/routing',{save_role:{label,role,duty}});
      data=r.state;
      render();
      toast(`已保存常用职能「${label}」`);
      break;}
    case 'applycustomrole':{
      const [sid,rid]=String(key||'').split(':');
      const cr=(data?.providers?.routing?.custom_roles||[]).find(x=>x.id===rid);
      if(!cr)break;
      const stages=(data?.providers?.routing?.stages||[]).map(s=>({...s}));
      const st=stages.find(s=>s.id===sid);
      if(!st)break;
      st.role=cr.role||'execute';
      st.role_label=cr.label;
      if(cr.duty)st.duty=cr.duty;
      const r=await api('/api/providers/routing',{mode:'role',stages});
      data=r.state;
      render();
      toast(`已套用职能「${cr.label}」`);
      break;}
    case 'deletecustomrole':{
      if(!key)break;
      const r=await api('/api/providers/routing',{delete_role:key});
      data=r.state;
      render();
      toast('已移除自定义职能');
      break;}
    case 'resetroutingstages':{
      const r=await api('/api/providers/routing',{mode:'role',reset_stages:true});
      data=r.state;
      if(window._routingUiState)window._routingUiState.selectedStageId=window._routingUiState.fullscreen?(data?.providers?.routing?.stages?.[0]?.id||''):'';
      render();
      toast('已恢复默认 3 环节流水线');
      break;}
    case 'openagentonboard':{
      if(typeof openAgentOnboardModal==='function')openAgentOnboardModal(key||'scan');
      break;}
    case 'agentonboardtab':{
      if(typeof onboardingUi!=='undefined'){
        onboardingUi.onboardTab=key||'scan';
        const bEl=document.getElementById('agentOnboardBody');
        if(bEl&&typeof renderAgentOnboardModal==='function'){bEl.outerHTML=renderAgentOnboardModal();if(typeof syncAllApPickers==='function')syncAllApPickers(modal);}
        if(onboardingUi.onboardTab==='scan'&&!onboardingUi.agentsScanned)await command('scanlocalagents','');
        else if(onboardingUi.onboardTab==='external'&&!onboardingUi.onboardingKit)await command('refreshonboardkit','');
        else if(onboardingUi.onboardTab==='manual')requestAnimationFrame(()=>document.getElementById('onboardCliKeyword')?.focus());
      }
      break;}
    case 'scanlocalagents':{
      if(typeof onboardingUi!=='undefined')onboardingUi.scanBusy=true;
      const b0=document.getElementById('agentOnboardBody');
      if(b0&&typeof renderAgentOnboardModal==='function')b0.outerHTML=renderAgentOnboardModal();
      try{
        const res=await api('/api/providers/agents/custom',{action:'scan'});
        if(typeof onboardingUi!=='undefined'){
          onboardingUi.scanResult=res;
          onboardingUi.agentsScanned=true;
          onboardingUi.localModelsScanned=true;
        }
      }finally{
        if(typeof onboardingUi!=='undefined')onboardingUi.scanBusy=false;
      }
      const b1=document.getElementById('agentOnboardBody');
      if(b1&&typeof renderAgentOnboardModal==='function'){b1.outerHTML=renderAgentOnboardModal();if(typeof syncAllApPickers==='function')syncAllApPickers(modal);}
      break;}
    case 'dispatchagentscan':{
      const res=await api('/api/providers/agents/custom',{action:'dispatch_scan'});
      data=res.state;
      close();
      render();
      toast(`已派发给 ${names[res.item?.agent]||res.item?.agent||'内置 Agent'} 扫描本机`);
      break;}
    case 'addscannedagent':{
      const found=(onboardingUi.scanResult?.agents||[]).find(a=>a.slug===key);
      if(!found)break;
      const res=await api('/api/providers/cli',{detected_presets:[found.slug]});
      if(!res.providers?.enabled_custom_agents?.includes(found.id))throw new Error('CLI 尚未启用，请重新检测');
      if(typeof onboardingUi!=='undefined'&&onboardingUi.deletedAgentIds instanceof Set){
        if(found.id)onboardingUi.deletedAgentIds.delete(found.id);
        if(res.item?.id)onboardingUi.deletedAgentIds.delete(res.item.id);
      }
      data=sanitizeCustomAgentState(res.state);
      if(onboardingUi.scanResult)found.already_added=true;
      const bEl=document.getElementById('agentOnboardBody');
      if(bEl&&typeof renderAgentOnboardModal==='function'){bEl.outerHTML=renderAgentOnboardModal();if(typeof syncAllApPickers==='function')syncAllApPickers(modal);}
      if(modal.open&&document.getElementById('launchWizardBody')&&typeof renderLaunchWizardBody==='function')renderLaunchWizardBody();
      else render();
      toast(`已启用 ${found.name}`);
      break;}
    case 'refreshonboardkit':{
      const kit=await api('/api/providers/agents/onboarding-kit?rotate=1');
      if(typeof onboardingUi!=='undefined')onboardingUi.onboardingKit=kit;
      const bEl=document.getElementById('agentOnboardBody');
      if(bEl&&typeof renderAgentOnboardModal==='function'){bEl.outerHTML=renderAgentOnboardModal();if(typeof syncAllApPickers==='function')syncAllApPickers(modal);}
      toast('已生成新的 15 分钟接入令牌');
      break;}
    case 'installconnectskill':{
      const res=await api('/api/providers/agents/custom',{action:'install_skill'});
      data=res.state;
      render();
      toast(res.item?.skill?.already_exists?'veeco-connect Skill 已存在':'已安装 veeco-connect Skill 到本机工作台');
      break;}
    case 'copyonboardprompt':{
      const txt=String(document.getElementById('onboardPromptBox')?.value||onboardingUi.onboardingKit?.prompt_text||'');
      if(!txt)break;
      try{await navigator.clipboard.writeText(txt);}catch{}
      toast('已复制外部 Agent 接入 Prompt');
      break;}
    case 'toggleonboardcap':{
      if(typeof onboardingUi!=='undefined'){
        const curCaps=Array.isArray(onboardingUi.onboardCaps)?[...onboardingUi.onboardCaps]:[];
        const idx=curCaps.indexOf(key);
        if(idx>=0&&curCaps.length>1)curCaps.splice(idx,1);
        else if(idx<0)curCaps.push(key);
        onboardingUi.onboardCaps=curCaps;
        document.querySelectorAll('#agentOnboardBody [data-cmd="toggleonboardcap"]').forEach(btn=>{
          const k=btn.getAttribute('data-key')||'';
          btn.classList.toggle('is-saved',curCaps.includes(k));
        });
      }
      break;}
    case 'infercustomcli':{
      const kw=String(key||document.getElementById('onboardCliKeyword')?.value||'').trim();
      if(!kw){toast('请先输入 CLI 关键字，如 aider / kimi / goose');document.getElementById('onboardCliKeyword')?.focus();break;}
      if(typeof onboardingUi!=='undefined'){
        onboardingUi.inferKeyword=kw;
        onboardingUi.inferBusy=true;
        onboardingUi.inferAdvOpen=Boolean(document.getElementById('onboardAdvFold')?.open);
      }
      const b0=document.getElementById('agentOnboardBody');
      if(b0&&typeof renderAgentOnboardModal==='function')b0.outerHTML=renderAgentOnboardModal();
      try{
        const res=await api('/api/providers/agents/custom',{action:'infer',keyword:kw});
        if(typeof onboardingUi!=='undefined'){
          onboardingUi.inferResult=res;
          if(Array.isArray(res?.draft?.capabilities)&&res.draft.capabilities.length){
            onboardingUi.onboardCaps=[...res.draft.capabilities];
          }
        }
      }finally{
        if(typeof onboardingUi!=='undefined')onboardingUi.inferBusy=false;
      }
      const b1=document.getElementById('agentOnboardBody');
      if(b1&&typeof renderAgentOnboardModal==='function'){b1.outerHTML=renderAgentOnboardModal();if(typeof syncAllApPickers==='function')syncAllApPickers(modal);}
      break;}
    case 'savemanualcustomagent':{
      const infDraft=typeof onboardingUi!=='undefined'?onboardingUi.inferResult?.draft:null;
      const nameVal=String(document.getElementById('onboardAgentName')?.value||infDraft?.name||'').trim();
      const slugVal=String(document.getElementById('onboardAgentSlug')?.value||infDraft?.slug||'').trim();
      const cmdVal=String(document.getElementById('onboardAgentCmd')?.value||infDraft?.command||'').trim();
      const argsRaw=document.getElementById('onboardAgentArgs')?.value;
      const argsVal=String(argsRaw!==undefined?argsRaw:(Array.isArray(infDraft?.args)?infDraft.args.join(' '):'')).trim();
      const modeVal=String(document.getElementById('onboardAgentMode')?.value||infDraft?.prompt_mode||'arg').trim();
      const descVal=String(document.getElementById('onboardAgentDesc')?.value||infDraft?.description||'').trim();
      if(!nameVal||!cmdVal){toast('请先输入 CLI 关键字点「智能识别」，或在高级参数填写名称与命令');break;}
      const res=await api('/api/providers/agents/custom',{
        action:'save',
        slug:slugVal||nameVal,
        name:nameVal,
        command:cmdVal,
        args:argsVal?argsVal.split(/\s+/):[],
        prompt_mode:modeVal,
        capabilities:onboardingUi.onboardCaps||infDraft?.capabilities||['code','analysis'],
        description:descVal,
        source:'manual',
        enabled:true,
      });
      if(typeof onboardingUi!=='undefined'){
        if(onboardingUi.deletedAgentIds instanceof Set&&res.item?.id)onboardingUi.deletedAgentIds.delete(res.item.id);
        onboardingUi.inferKeyword='';
        onboardingUi.inferResult=null;
        onboardingUi.inferAdvOpen=false;
      }
      data=sanitizeCustomAgentState(res.state);
      close();
      render();
      toast(`✓ 已接入并启用「${nameVal}」`);
      break;}
    case 'approvecustomagent':{
      if(typeof onboardingUi!=='undefined'&&onboardingUi.deletedAgentIds instanceof Set){
        onboardingUi.deletedAgentIds.delete(key);
      }
      const res=await api('/api/providers/agents/custom',{action:'approve',id:key});
      data=sanitizeCustomAgentState(res.state);
      if(modal.open&&document.getElementById('agentOnboardBody')&&typeof renderAgentOnboardModal==='function'){
        document.getElementById('agentOnboardBody').outerHTML=renderAgentOnboardModal();
        if(typeof syncAllApPickers==='function')syncAllApPickers(modal);
      }
      render();
      toast('已确认并启用该 Agent');
      break;}
    case 'togglecustomagent':{
      const [aid,flag]=String(key||'').split(':');
      const res=await api('/api/providers/agents/custom',{action:'toggle',id:aid,enabled:flag==='1'});
      data=sanitizeCustomAgentState(res.state);
      if(modal.open&&document.getElementById('agentOnboardBody')&&typeof renderAgentOnboardModal==='function'){
        document.getElementById('agentOnboardBody').outerHTML=renderAgentOnboardModal();
        if(typeof syncAllApPickers==='function')syncAllApPickers(modal);
      }
      render();
      toast(flag==='1'?'已启用自定义 Agent':'已停用自定义 Agent');
      break;}
    case 'testcustomagent':{
      const reqDeleteSeq=customAgentDeleteSeq;
      if(typeof onboardingUi!=='undefined'){
        if(!(onboardingUi.checkingAgentIds instanceof Set))onboardingUi.checkingAgentIds=new Set();
        onboardingUi.checkingAgentIds.add(key);
        render();
      }
      try{
        const res=await api('/api/providers/agents/custom',{action:'test',id:key});
        if(res.state)data=sanitizeCustomAgentState(res.state,reqDeleteSeq!==customAgentDeleteSeq);
        const wasDeleted=typeof onboardingUi!=='undefined'&&((onboardingUi.deletingAgentIds instanceof Set&&onboardingUi.deletingAgentIds.has(key))||(onboardingUi.deletedAgentIds instanceof Set&&onboardingUi.deletedAgentIds.has(key)));
        if(!wasDeleted){
          if(res.ok)toast(`✓ ${res.name||''} 检查正常 (${(Number(res.ms||0)/1000).toFixed(1)}s)`);
          else toast(`${res.name||''} 检查异常：${res.health_summary||res.error||'请检查配置'}`);
        }
      }finally{
        if(typeof onboardingUi!=='undefined'&&onboardingUi.checkingAgentIds instanceof Set){
          onboardingUi.checkingAgentIds.delete(key);
        }
        render();
      }
      break;}
    case 'checkallcustomagents':{
      const cliTargets=(data?.providers?.cli_agents||[]).filter(c=>c&&c.installed).map(c=>c.id);
      const customTargets=(data?.providers?.custom_agents||[]).filter(c=>c&&c.status==='active').map(c=>c.id);
      const allIds=[...cliTargets,...customTargets];
      if(!allIds.length){toast('暂无需要检查的 Agent');break;}
      if(typeof onboardingUi!=='undefined'){
        if(!(onboardingUi.checkingAgentIds instanceof Set))onboardingUi.checkingAgentIds=new Set();
        onboardingUi.checkAllBusy=true;
        allIds.forEach(id=>onboardingUi.checkingAgentIds.add(id));
        render();
      }
      let okCnt=0,badCnt=0;
      try{
        const queue=[...allIds];
        const worker=async()=>{
          while(queue.length){
            const aid=queue.shift();
            if(!aid)continue;
            const isRemoved=typeof onboardingUi!=='undefined'&&((onboardingUi.deletingAgentIds instanceof Set&&onboardingUi.deletingAgentIds.has(aid))||(onboardingUi.deletedAgentIds instanceof Set&&onboardingUi.deletedAgentIds.has(aid)));
            if(isRemoved){
              if(onboardingUi.checkingAgentIds instanceof Set)onboardingUi.checkingAgentIds.delete(aid);
              continue;
            }
            const reqDeleteSeq=customAgentDeleteSeq;
            try{
              const res=await api('/api/providers/agents/custom',{action:'test',id:aid});
              if(res.state)data=sanitizeCustomAgentState(res.state,reqDeleteSeq!==customAgentDeleteSeq);
              if(res.ok)okCnt++;else badCnt++;
            }catch(_){
              const goneNow=typeof onboardingUi!=='undefined'&&((onboardingUi.deletingAgentIds instanceof Set&&onboardingUi.deletingAgentIds.has(aid))||(onboardingUi.deletedAgentIds instanceof Set&&onboardingUi.deletedAgentIds.has(aid)));
              if(!goneNow)badCnt++;
            }finally{
              if(typeof onboardingUi!=='undefined'&&onboardingUi.checkingAgentIds instanceof Set){
                onboardingUi.checkingAgentIds.delete(aid);
              }
              render();
            }
          }
        };
        await Promise.all(Array.from({length:Math.min(4,allIds.length)},()=>worker()));
        if(badCnt===0)toast(`✓ 健康检查完成：全部 ${okCnt} 个正常`);
        else toast(`健康检查完成：${okCnt} 个正常，${badCnt} 个异常`);
      }finally{
        if(typeof onboardingUi!=='undefined'){
          onboardingUi.checkAllBusy=false;
          if(onboardingUi.checkingAgentIds instanceof Set)allIds.forEach(id=>onboardingUi.checkingAgentIds.delete(id));
        }
        render();
      }
      break;}
    case 'repaircustomagent':{
      const reqDeleteSeq=customAgentDeleteSeq;
      if(typeof onboardingUi!=='undefined'){onboardingUi.repairingAgentId=key;render();}
      try{
        const res=await api('/api/providers/agents/custom',{action:'repair',id:key});
        if(res.state)data=sanitizeCustomAgentState(res.state,reqDeleteSeq!==customAgentDeleteSeq);
        const tr=res.test_result||{};
        if(res.ok)toast(`✓ 修复完成并已验通 (${(Number(tr.ms||0)/1000).toFixed(1)}s)`);
        else toast(`已执行修复，复检提示：${tr.health_summary||tr.error||'请检查终端输出'}`);
      }finally{
        if(typeof onboardingUi!=='undefined')onboardingUi.repairingAgentId='';
        render();
      }
      break;}
    case 'logincustomagent':{
      const res=await api('/api/providers/agents/custom',{action:'open_login',id:key});
      const cmd=String(res.command||'').trim();
      if(cmd&&navigator.clipboard?.writeText){navigator.clipboard.writeText(cmd).catch(()=>{});}
      if(typeof armPendingCliLoginSync==='function')armPendingCliLoginSync(key);
      if(res.opened)toast(`已在终端打开「${cmd}」，完成登录后将自动同步状态`);
      else if(cmd)toast(`已复制登录命令「${cmd}」，在终端完成登录后将自动同步状态`);
      break;}
    case 'copyagentfix':{
      const ca=(data?.providers?.custom_agents||[]).find(x=>x&&x.id===key)
        ||(data?.providers?.cli_agents||[]).find(x=>x&&x.id===key);
      const cmd=String(ca?.fix_command||'').trim();
      if(!cmd){toast('暂无可复制的命令');break;}
      if(navigator.clipboard?.writeText){await navigator.clipboard.writeText(cmd).catch(()=>{});}
      toast(`已复制命令：${cmd}`);
      break;}
    case 'disableunhealthyagents':{
      const res=await api('/api/providers/agents/custom',{action:'disable_unhealthy'});
      if(res.state)data=sanitizeCustomAgentState(res.state);
      render();
      toast(`已停用 ${Number(res.disabled_count||0)} 个异常 Agent`);
      break;}
    case 'deletecustomagent':{
      if(!key)break;
      if(typeof onboardingUi!=='undefined'){
        if(!(onboardingUi.deletingAgentIds instanceof Set))onboardingUi.deletingAgentIds=new Set();
        if(!(onboardingUi.deletedAgentIds instanceof Set))onboardingUi.deletedAgentIds=new Set();
        if(onboardingUi.deletingAgentIds.has(key))break;
        onboardingUi.deletingAgentIds.add(key);
        onboardingUi.deletedAgentIds.add(key);
        if(onboardingUi.checkingAgentIds instanceof Set)onboardingUi.checkingAgentIds.delete(key);
      }
      customAgentDeleteSeq++;
      const prevCustom=Array.isArray(data?.providers?.custom_agents)?[...data.providers.custom_agents]:null;
      const prevEnabled=Array.isArray(data?.providers?.enabled_custom_agents)?[...data.providers.enabled_custom_agents]:null;
      const removedItem=prevCustom?.find(x=>x&&x.id===key)||null;
      if(data?.providers&&prevCustom){
        data.providers.custom_agents=prevCustom.filter(x=>x&&x.id!==key);
        if(prevEnabled)data.providers.enabled_custom_agents=prevEnabled.filter(id=>id!==key);
      }
      if(typeof onboardingUi!=='undefined'&&Array.isArray(onboardingUi.scanResult?.agents)){
        const hit=onboardingUi.scanResult.agents.find(a=>a&&a.id===key);
        if(hit){hit.already_added=false;hit.enabled=false;hit.status='discovered';}
      }
      render();
      try{
        const res=await api('/api/providers/agents/custom',{action:'delete',id:key});
        if(typeof onboardingUi!=='undefined'&&onboardingUi.deletingAgentIds instanceof Set){
          onboardingUi.deletingAgentIds.delete(key);
        }
        if(res.state)data=sanitizeCustomAgentState(res.state);
        render();
        toast(`已移除 ${removedItem?.name||'自定义 Agent'}`);
      }catch(err){
        if(typeof onboardingUi!=='undefined'){
          if(onboardingUi.deletingAgentIds instanceof Set)onboardingUi.deletingAgentIds.delete(key);
          if(onboardingUi.deletedAgentIds instanceof Set)onboardingUi.deletedAgentIds.delete(key);
        }
        if(data?.providers&&prevCustom){
          data.providers.custom_agents=prevCustom;
          if(prevEnabled)data.providers.enabled_custom_agents=prevEnabled;
        }
        render();
        throw err;
      }
      break;}
    case 'settingssec':{
      if(key==='set-sec-team'){
        settingsOpen=false;page='team';render();
        if(typeof loadTeamOverview==='function')loadTeamOverview(false);
        break;
      }
      if(key){
        settingsSection=typeof normalizeSettingsSection==='function'?normalizeSettingsSection(key):key;
        if(!isMobileViewport?.())settingsOpen=true;else page='settings';
        render();
        if(settingsSection==='set-sec-usage'&&typeof loadUsageSummary==='function')loadUsageSummary(usageViewState.days,usageViewState.line);
        if(settingsSection==='set-sec-skills'&&typeof loadSkills==='function')loadSkills(false);
      }
      break;}
    case 'toggleroutingbriefplan':{
      const nextVal=!(data?.providers?.routing?.brief_plan!==false);
      const r=await api('/api/providers/routing',{brief_plan:nextVal});
      data=r.state;
      render();
      toast(nextVal?'短任务将先经思考规划':'短任务已改回直奔执行');
      break;}
    case 'toggle':{const s=data.sources.find(x=>x.id===key);await api('/api/source/toggle',{id:key,previous:s.enabled,enabled:!s.enabled});await refresh();break;}
    case 'connectmobile':case 'pairdevice':await openConnectMobileModal();break;
    case 'revoke':await api('/api/device/revoke',{id:key});await refresh();break;
    case 'cleanupdevicesconfirm':{
      const otherCnt=(data?.devices||[]).filter(d=>!d.current).length;
      if(!otherCnt){toast('当前没有其他已配对设备');break;}
      show('清理其他已配对设备',hint(`将断开除当前设备外的全部 ${otherCnt} 台已配对设备（含冗余重复记录）。对方如需继续访问需重新扫码配对。`)+'<div class="modal-actions"><button type="button" class="btn-ghost" data-close-modal="1">取消</button>'+button('确认断开全部其他设备','cleanupdevices','all_other','primary')+'</div>');
      break;}
    case 'cleanupdevices':{
      if(window._cleanupDevicesBusy)break;
      window._cleanupDevicesBusy=true;
      try{
        const mode=String(key||'stale_desktop').trim().toLowerCase()||'stale_desktop';
        const r=await api('/api/device/cleanup',mode==='stale_desktop'?{}:{mode});
        if(mode==='all_other'&&modal?.open)close();
        data=await api('/api/state');render();
        const cnt=Number(r.removed||0);
        const msg=mode==='duplicates'
          ?`已清理 ${cnt} 条冗余终端记录`
          :(mode==='all_other'?`已断开 ${cnt} 台其他设备`:`已清理 ${cnt} 条旧桌面会话`);
        toast(msg);
      }finally{window._cleanupDevicesBusy=false;}
      break;}
    case 'logout':await api('/api/logout',{});sessionStorage.removeItem('candidateDraft');try{localStorage.removeItem(NAV_STATE_KEY);}catch{}login();break;
    case 'artifacts':await toggleOverviewPopover(triggerEl);break;
    case 'taskisland':await toggleTaskIslandPopover(triggerEl);break;
    case 'taskislandclose':closeTaskIslandPopover();break;
    case 'taskislandjump':await jumpToTaskIslandItem(key,triggerEl?.dataset?.islandKind||'task');break;
    case 'taskislandackone':{
      if(key){
        autoAckDeliveredTask(key);
        notifyNativeNotchRefresh();
        if(typeof renderAppTitlebar==='function')renderAppTitlebar();
        refreshTaskIslandPopoverInPlace();
      }
      break;}
    case 'taskislandmarkall':await markAllTaskIslandRead();break;
    case 'taskislandstopdm':{
      const did=String(triggerEl?.dataset?.daemon||'').trim();
      const lbl=String(triggerEl?.dataset?.label||did).trim();
      const pid=Number(triggerEl?.dataset?.pid||0);
      const bad=triggerEl?.dataset?.health==='bad';
      if(!did)break;
      const doStop=async()=>{
        await api(`/api/daemons/${encodeURIComponent(did)}/stop`,{reason:'stopped_by_user'});
        toast(`已停止常驻进程「${lbl}」`);
        await refresh(true);
        if(typeof renderAppTitlebar==='function')renderAppTitlebar();
        refreshTaskIslandPopoverInPlace();
      };
      if(typeof window.veecoConfirmStopDaemons==='function'){
        window.veecoConfirmStopDaemons([{id:did,label:lbl,pid,health_ok:!bad}],{title:'确认停服务',onConfirm:doStop});
      }else{
        await doStop();
      }
      break;}
    case 'togglesubagentdetail':{
      const tid=String(triggerEl?.dataset?.task||'').trim();
      const sid=String(triggerEl?.dataset?.sub||'').trim();
      if(!tid||!sid)break;
      const k=`${tid}:${sid}`;
      if(_openSubagentDetailIds.has(k)){
        _openSubagentDetailIds.delete(k);
        render();
      }else{
        _openSubagentDetailIds.add(k);
        const existing=_subagentTimelinesCache.get(k);
        if(!existing||!Array.isArray(existing.timeline)){
          _subagentTimelinesCache.set(k,{loading:true,timeline:null,fetchedAt:Date.now()});
        }
        render();
        const tObj=(data?.tasks||[]).find(x=>x&&x.id===tid)||{id:tid,status:'running',updated:Date.now()};
        _maybeFetchTaskSubagents(tid,tObj,{force:true,subId:sid});
      }
      break;}
    case 'taskbackground':await openTaskBackground(key);break;
    case 'previewartifact':await openArtifactPreviewModal(key,null,triggerEl?.dataset?.peerId??activePeerId);break;
    case 'ctxpreviewartifact':await openArtifactPreviewInline(key,triggerEl?.dataset?.peerId??activePeerId);break;
    case 'ctxpreviewwsfile':await openWorkspaceFilePreviewInline(triggerEl?.dataset?.line||resolveActiveProjectLine(),key||'');break;
    case 'ctxpreviewsrc':await openSourceFilePreview(triggerEl?.dataset?.srcPath||key||'',Number(triggerEl?.dataset?.lineStart||0),Number(triggerEl?.dataset?.lineEnd||0),triggerEl?.dataset?.line||'',{nativeOpen:triggerEl?.dataset?.nativeOpen==='1',triggerEl});break;
    case 'togglewstree':await toggleWorkspaceTreeDir(triggerEl?.dataset?.line||resolveActiveProjectLine(),key||'');break;
    case 'refreshwstree':{
      const lid=String(key||triggerEl?.dataset?.line||resolveActiveProjectLine()||'').trim();
      if(lid){
        ctxTreeCache.delete(lid);
        ctxWsSearchCache.clear();
        await ensureWorkspaceTreeDir(lid,'',true);
        const expSet=ctxTreeExpanded.get(lid);
        if(expSet){
          for(const d of [...expSet])await ensureWorkspaceTreeDir(lid,d,true);
        }
      }
      break;
    }
    case 'openctxartifacts':{
      if(typeof ctxFilesTab!=='undefined')ctxFilesTab='artifacts';
      if(typeof setCtxPanelOpen==='function'&&!isCtxPanelOpen())setCtxPanelOpen(true);
      if(typeof renderContextSidePanel==='function')renderContextSidePanel();
      if(typeof setCtxPanelMode==='function')setCtxPanelMode('home');
      const curL=resolveActiveProjectLine();
      if(typeof ensureProjectArtifacts==='function')await ensureProjectArtifacts(curL,true);
      if(typeof refreshContextSideDynamic==='function')refreshContextSideDynamic();
      const sec=document.getElementById('ctxSecFiles');
      if(sec)sec.scrollIntoView({behavior:'smooth',block:'start'});
      break;
    }
    case 'toggleturnchanges':{
      const cKey=String(key||'').trim();
      if(!cKey||typeof expandedTurnChanges==='undefined')break;
      if(expandedTurnChanges.has(cKey))expandedTurnChanges.delete(cKey);
      else expandedTurnChanges.add(cKey);
      const cardEl=triggerEl?.closest?.('.cf-chg-card');
      const tid=cardEl?.dataset?.chgTask||cKey.split(':r')[0]||'';
      const rno=Number(cardEl?.dataset?.chgRound||0)||undefined;
      const botTlDetail=(typeof botState!=='undefined'&&botState.activeDetail?.task_live?.task_id===tid)?{id:tid,turn_changes:botState.activeDetail.task_live.turn_changes||[]}:null;
      const detailObj=(sessionTaskDetail?.id===tid)?sessionTaskDetail:((typeof officeState!=='undefined'&&officeState.taskDetail?.id===tid)?officeState.taskDetail:botTlDetail);
      const tObj=(data?.tasks||[]).find(x=>x.id===tid)||detailObj;
      if(cardEl&&detailObj&&typeof renderTurnChangesCard==='function'){
        const freshHtml=renderTurnChangesCard(tObj,detailObj,rno?{round:rno}:{});
        if(freshHtml){
          const tpl=document.createElement('template');
          tpl.innerHTML=freshHtml.trim();
          const nextNode=tpl.content.firstElementChild;
          if(nextNode)cardEl.replaceWith(nextNode);
        }
      }else{
        render();
      }
      break;
    }
    case 'openctxreview':{
      const rStr=String(triggerEl?.dataset?.round||'').trim();
      await openTurnChangeReview(key,rStr,'');
      break;
    }
    case 'openctxreviewfile':{
      const rStr=String(triggerEl?.dataset?.round||'').trim();
      const pStr=String(triggerEl?.dataset?.path||'').trim();
      await openTurnChangeReview(key,rStr,pStr);
      break;
    }
    case 'switchreviewround':{
      const rStr=String(triggerEl?.dataset?.round||'').trim();
      await openTurnChangeReview(key,rStr,'');
      break;
    }
    case 'openlinegitdiff':{
      const subAttr=triggerEl?.dataset?.gitSubrepo;
      await openLineGitDiffReview(key,{refreshGit:false,...(subAttr!==undefined?{subrepo:subAttr}:{})});
      break;
    }
    case 'refreshgitdiff':{
      const targetLine=String(key||ctxReviewState?.line||'').trim();
      const targetSub=ctxReviewState?.subrepo!==undefined?String(ctxReviewState.subrepo||''):undefined;
      if(targetLine)await openLineGitDiffReview(targetLine,{refreshGit:true,...(targetSub!==undefined?{subrepo:targetSub}:{})});
      break;
    }
    case 'togglereviewfile':{
      const fPath=String(key||'').trim();
      if(!ctxReviewState||!fPath)break;
      if(!(ctxReviewState.collapsedFiles instanceof Set))ctxReviewState.collapsedFiles=new Set();
      if(ctxReviewState.collapsedFiles.has(fPath))ctxReviewState.collapsedFiles.delete(fPath);
      else ctxReviewState.collapsedFiles.add(fPath);
      ctxReviewState.focusPath='';
      renderCtxReviewPane();
      break;
    }
    case 'togglereviewwrap':{
      const nextWrap=!getCtxReviewWrapPref();
      try{localStorage.setItem('apliot_rev_wrap',nextWrap?'1':'0');}catch(_){}
      const isMob=Boolean(typeof isMobileViewport==='function'&&isMobileViewport());
      const host=isMob?document.getElementById('ctxMobileReviewHost'):document.getElementById('ctxPaneReview');
      const wrapEl=host?.querySelector('.ctx-rev-wrap');
      if(wrapEl){
        wrapEl.classList.toggle('is-nowrap',!nextWrap);
        if(nextWrap){
          wrapEl.querySelectorAll('.ctx-rev-diff').forEach(el=>{el.scrollLeft=0;});
        }
        const btn=wrapEl.querySelector('[data-cmd="togglereviewwrap"]');
        if(btn){
          btn.textContent=nextWrap?'不换行':'自动换行';
          btn.setAttribute('aria-pressed',nextWrap?'true':'false');
          btn.title=nextWrap?'当前自动换行，点击切换为单行横向滚动':'当前单行横向滚动，点击切换为自动换行';
        }
      }else{
        renderCtxReviewPane();
      }
      break;
    }
    case 'togglereviewall':{
      if(!ctxReviewState||!ctxReviewState.data)break;
      const files=Array.isArray(ctxReviewState.data.files)?ctxReviewState.data.files:[];
      if(!(ctxReviewState.collapsedFiles instanceof Set))ctxReviewState.collapsedFiles=new Set();
      if(key==='collapse'){
        for(const f of files){if(f?.path)ctxReviewState.collapsedFiles.add(f.path);}
      }else{
        ctxReviewState.collapsedFiles.clear();
      }
      ctxReviewState.focusPath='';
      renderCtxReviewPane();
      break;
    }
    case 'imgpreview':openImageLightbox(key,triggerEl?.dataset?.caption||'图片预览',triggerEl);break;
    case 'vidpreview':openVideoLightbox(key,triggerEl?.dataset?.caption||'视频预览',triggerEl?.dataset?.poster||'');break;
    case 'deleteartifact':{
      if(activePeerId){toast('请在原设备管理产物，远端预览为只读');break;}
      const res=await api('/api/artifact/delete',{id:key});
      const tid=res.task||modal.dataset.artifactTask||'';
      artLibScope=null;
      if(typeof ctxFilePreview!=='undefined'&&ctxFilePreview?.id===key&&typeof closeCtxPaneTab==='function'){
        closeCtxPaneTab('file');
      }
      data=await api('/api/state');
      if(tid){
        const fresh=await api('/api/task/'+tid).catch(()=>null);
        if(fresh){
          if(typeof officeState!=='undefined'&&officeState.taskDetail?.id===tid)officeState.taskDetail=fresh;
          if(sessionTaskDetail?.id===tid)sessionTaskDetail=fresh;
          if(editingTask?.id===tid)editingTask=fresh;
        }
      }
      if(modal.open)close();
      render();toast('已删除产物文件');break;
    }
    case 'uploadartifact':{
      pendingArtifactTaskId=key;
      const inp=document.getElementById('apArtifactUploadInput');
      if(inp){inp.value='';inp.click();}
      break;
    }
    case 'revealworkspace':{
      if(activePeerId){toast('远端任务文件请预览或下载副本');break;}
      const tid=key;
      let wsDir=(typeof officeState!=='undefined'&&officeState.taskDetail?.id===tid&&officeState.taskDetail.workspace_dir)
        ||(sessionTaskDetail?.id===tid&&sessionTaskDetail.workspace_dir)||'';
      if(!wsDir&&tid){const res=await api('/api/task/'+tid+'/artifacts');wsDir=res.workspace_dir||'';}
      if(wsDir&&window.apliotNative?.isNative)await window.apliotNative.revealInFolder(wsDir);
      break;
    }
    case 'nativereveal':if(key&&!activePeerId&&window.apliotNative?.isNative)await window.apliotNative.revealInFolder(key);break;
    case 'nativeopen':if(key&&!activePeerId&&window.apliotNative?.isNative)await window.apliotNative.openPath(key);break;
    case 'nativequicklook':if(key&&!activePeerId&&window.apliotNative?.isNative)await window.apliotNative.quickLook(key);break;
    case 'jumpcollabtask':{
      if(modal.open)close();
      if(page==='office'&&typeof selectOfficeItem==='function')selectOfficeItem('task',key);
      else await openSession('task',key);
      break;
    }
    case 'ceotab':{
      if(typeof officeState!=='undefined'){
        officeState.ceoTab=['dispatch','channels','goals'].includes(key)?key:'dispatch';
        if(officeState.ceoTab==='channels'&&typeof fetchFeishuAuthStatus==='function'){
          fetchFeishuAuthStatus(true);
        }
        render();
      }
      break;
    }
    case 'feishuoauthstart':{
      if(typeof officeState!=='undefined')officeState.feishuFeedback=null;
      const res=await api('/api/im/feishu/auth',{mode:'user_oauth_start'});
      if(typeof officeState!=='undefined'){
        if(res.ok&&res.verification_url){
          officeState.feishuPendingOAuth=res;
          toast('请使用本人飞书扫码授权');
        }else{
          const msg=res.error||'无法发起飞书扫码授权';
          officeState.feishuFeedback={ok:false,message:msg,at:Date.now()};
          toast(msg);
        }
        render();
      }
      break;
    }
    case 'feishuoauthcomplete':{
      const devCode=typeof officeState!=='undefined'?officeState.feishuPendingOAuth?.device_code:'';
      if(!devCode){toast('请先点击个人飞书扫码授权');break;}
      const res=await api('/api/im/feishu/auth',{mode:'user_oauth_complete',device_code:devCode});
      if(typeof officeState!=='undefined'){
        if(res.ok){
          officeState.feishuPendingOAuth=null;
          officeState.feishuAuth=res.status||officeState.feishuAuth;
          officeState.feishuAuthCheckedAt=Date.now();
          officeState.feishuFeedback={ok:true,message:'飞书个人隔离认证已完成',at:Date.now()};
          toast('✓ 飞书个人隔离认证已完成');
        }else{
          const msg=res.error||'尚未完成扫码授权';
          officeState.feishuFeedback={ok:false,message:msg,at:Date.now()};
          toast(msg);
        }
        render();
      }
      break;
    }
    case 'feishuapptoggle':{
      if(typeof officeState!=='undefined'){
        officeState.feishuAppOpen=!officeState.feishuAppOpen;
        render();
      }
      break;
    }
    case 'feishutest':{
      if(typeof officeState!=='undefined'&&officeState.feishuTestBusy)break;
      if(typeof officeState!=='undefined'){
        officeState.feishuTestBusy=true;
        render();
      }
      try{
        const res=await api('/api/im/feishu/auth',{mode:'test'});
        const msg=res.message||res.error||(res.ok?'飞书连通测试通过':'飞书尚未完成认证');
        if(typeof officeState!=='undefined'){
          if(res.status){
            officeState.feishuAuth=res.status;
            officeState.feishuAuthCheckedAt=Date.now();
          }
          officeState.feishuFeedback={ok:Boolean(res.ok),message:msg,at:Date.now()};
        }
        toast(res.ok?('✓ '+msg):msg);
      }catch(err){
        const msg=err?.message||'飞书连通测试失败';
        if(typeof officeState!=='undefined'){
          officeState.feishuFeedback={ok:false,message:msg,at:Date.now()};
        }
        toast(msg);
      }finally{
        if(typeof officeState!=='undefined')officeState.feishuTestBusy=false;
        render();
      }
      break;
    }
    case 'feishuclearapp':{
      const res=await api('/api/im/feishu/auth',{mode:'clear_app'});
      if(typeof officeState!=='undefined'){
        officeState.feishuAuth=res.status||null;
        officeState.feishuAuthCheckedAt=Date.now();
        officeState.feishuAppOpen=false;
        officeState.feishuFeedback={ok:true,message:'已清除本机自建应用凭证',at:Date.now()};
      }
      toast('已清除本机自建应用凭证');
      render();
      break;
    }
    case 'ceoplanreset':{
      if(typeof officeState!=='undefined'){
        officeState.ceoChannelPlan=null;
        render();
      }
      break;
    }
    case 'ceoplanapply':{
      const plan=typeof officeState!=='undefined'?officeState.ceoChannelPlan:null;
      const planForm=document.getElementById('ceoChannelPlanForm');
      if(!plan||!Array.isArray(plan.actions)||!planForm)break;
      const pickedIdx=[...planForm.querySelectorAll('input[name="pick"]:checked')].map(el=>Number(el.value)).filter(n=>Number.isInteger(n)&&n>=0&&n<plan.actions.length);
      if(!pickedIdx.length){toast('请至少勾选一条配置项');break;}
      const picked=pickedIdx.map(idx=>plan.actions[idx]);
      const targetLine=line||defaultFallbackLine();
      const res=await api('/api/ceo/channel-apply',{actions:picked,line:targetLine});
      if(typeof officeState!=='undefined'){
        officeState.ceoChannelPlan=null;
        officeState.ceoChannelDraft='';
      }
      data=await api('/api/state');
      render();
      const skipN=(res.skipped||[]).length;
      toast(skipN?`✓ 已生效 ${res.count} 项配置，跳过 ${skipN} 项`:`✓ 已生效 ${res.count} 项配置`);
      scheduleNextRefresh();
      break;
    }
    case 'ceogoalplan':{
      if(!key)break;
      await api('/api/goal/plan',{id:key});
      data=await api('/api/state');
      if(typeof officeState!=='undefined')officeState.ceoTab='dispatch';
      render();
      toast('已将目标拆解为待拍板候选');
      scheduleNextRefresh();
      break;
    }
    default:{
      if(typeof handleBotCommand==='function'&&cmd.startsWith('bot')){
        await handleBotCommand(cmd,key,triggerEl);
      }else if(typeof handleWorkflowHubCommand==='function'&&cmd.startsWith('wf')){
        await handleWorkflowHubCommand(cmd,key);
      }else if(typeof handleTeamCommand==='function'&&(cmd.startsWith('team')||cmd.startsWith('fproxy')||cmd.startsWith('fkb'))){
        await handleTeamCommand(cmd,key,triggerEl);
      }
      break;
    }
  }
}
function fail(e){const box=modal.open?modal.querySelector('.feedback'):$('#pair .error');if(box)box.textContent=e.message;else toast(e.message);if(e.status===409&&editingTask){const id=editingTask.id;showTask(id).then(()=>toast('已刷新任务，请核对最新状态'));}}
const COMPOSER_AUTOGROW_SELECTOR='#botDispatchInput,#sessionFollowupInput,#officeComposerInput,#agentInput,#officeBriefingReplyInput,#officeOmniInput,#mcComposeInput,#todoDispatchInput,#ceoDispatchInput,#stationQuickInput,textarea.ctx-agent-input,textarea.wf-omni-input';
function syncComposerScrollFade(el){
  if(!el||el.tagName!=='TEXTAREA'||!el.isConnected)return;
  const host=el.closest?.('.kb-mention-wrap')||el;
  const overflows=el.style.overflowY==='auto'&&(el.scrollHeight-el.clientHeight)>2;
  if(!overflows){
    host.classList.remove('ap-ta-scroll-top','ap-ta-scroll-bottom');
    return;
  }
  const topFade=el.scrollTop>3;
  const botFade=(el.scrollHeight-el.scrollTop-el.clientHeight)>3;
  host.classList.toggle('ap-ta-scroll-top',topFade);
  host.classList.toggle('ap-ta-scroll-bottom',botFade);
}
function syncComposerTextareaHeight(el,opts={}){
  if(!el||el.tagName!=='TEXTAREA'||!el.isConnected)return;
  if(!el.matches?.(COMPOSER_AUTOGROW_SELECTOR))return;
  if(typeof syncKbMentionBackdrop==='function'&&el.matches('textarea[data-kb-mention="1"]')){
    syncKbMentionBackdrop(el);
  }
  if(!el.clientWidth&&!el.offsetWidth)return;
  const cs=window.getComputedStyle(el);
  const borderY=(cs.boxSizing==='border-box')
    ?((parseFloat(cs.borderTopWidth)||0)+(parseFloat(cs.borderBottomWidth)||0))
    :0;
  const padY=(cs.boxSizing==='border-box')
    ?((parseFloat(cs.paddingTop)||0)+(parseFloat(cs.paddingBottom)||0))
    :0;
  const rowsAttr=Math.max(1,parseInt(el.getAttribute('rows'),10)||1);
  const lineH=parseFloat(cs.lineHeight)||((parseFloat(cs.fontSize)||15)*1.5);
  const rowsMinH=rowsAttr>1?Math.ceil(rowsAttr*lineH+padY+borderY):0;
  const minH=Math.max(24,parseFloat(cs.minHeight)||46,rowsMinH);
  const parsedMax=parseFloat(cs.maxHeight);
  const maxH=(Number.isFinite(parsedMax)&&parsedMax>minH)?parsedMax:268;
  if(!el.value){
    el.style.height='';
    el.style.overflowY='hidden';
    if(el.scrollTop)el.scrollTop=0;
    syncComposerScrollFade(el);
    if(typeof syncKbMentionBackdrop==='function'&&el.matches('textarea[data-kb-mention="1"]')){
      syncKbMentionBackdrop(el);
    }
    return;
  }
  const prevH=el.offsetHeight||minH;
  const prevScrollTop=el.scrollTop||0;
  const atEnd=document.activeElement===el
    &&el.selectionStart===el.value.length
    &&el.selectionEnd===el.value.length;
  // Fast-path: single-line typing that fits comfortably within minH skips the
  // destructive height:0px collapse->reflow->expand double layout on every keystroke.
  const hasNewlineFast=el.value.includes('\n');
  if(!hasNewlineFast&&prevH<=minH+1&&el.scrollHeight<=el.clientHeight+1){
    if(el.style.overflowY!=='hidden')el.style.overflowY='hidden';
    if(el.scrollTop)el.scrollTop=0;
    syncComposerScrollFade(el);
    if(typeof syncKbMentionBackdrop==='function'&&el.matches('textarea[data-kb-mention="1"]')){
      syncKbMentionBackdrop(el);
    }
    return;
  }
  el.style.overflowY='hidden';
  el.style.height='0px';
  const rawH=el.scrollHeight+borderY;
  const targetH=Math.ceil(Math.min(maxH,Math.max(minH,rawH)));
  const overflows=rawH>maxH+1;
  el.style.height=targetH+'px';
  el.style.overflowY=overflows?'auto':'hidden';
  if(overflows){
    el.scrollTop=atEnd?el.scrollHeight:prevScrollTop;
  }else if(el.scrollTop){
    el.scrollTop=0;
  }
  syncComposerScrollFade(el);
  const deltaH=targetH-prevH;
  if(deltaH>0&&opts.keepScrollPinned!==false){
    const scrollPane=el.closest('.session-workspace')?.querySelector('.session-scroll')
      ||el.closest('.agent-stage')?.querySelector('.chat-scroll')
      ||el.closest('#officeBriefingBubble')?.querySelector('.briefing-body')
      ||el.closest('.bot-v4-main')?.querySelector('.bot-v4-stream-scroll')
      ||el.closest('.bot-page')?.querySelector('.bot-feed-scroll')
      ||el.closest('.mc-page')?.querySelector('.mc-feed-scroll');
    if(scrollPane){
      const isChatPane=scrollPane.id==='chatScroll'||Boolean(scrollPane.matches?.('[data-chat-scroll="1"]'));
      const isStreamPane=scrollPane.id==='sessionScroll'||Boolean(scrollPane.matches?.('#officeBriefingBubble .briefing-body'));
      const userLockedUp=(isChatPane&&typeof _chatUserScrolledUp!=='undefined'&&_chatUserScrolledUp)
        ||(isStreamPane&&typeof _streamUserScrolledUp!=='undefined'&&_streamUserScrolledUp);
      const distBottom=scrollPane.scrollHeight-scrollPane.scrollTop-scrollPane.clientHeight;
      if(!userLockedUp&&distBottom<80)scrollPane.scrollTop+=deltaH;
    }
  }
  if(typeof syncKbMentionBackdrop==='function'&&el.matches('textarea[data-kb-mention="1"]')){
    syncKbMentionBackdrop(el);
  }
}
document.addEventListener('scroll',e=>{
  const t=e.target;
  if(t?.tagName==='TEXTAREA'&&t.matches?.(COMPOSER_AUTOGROW_SELECTOR)){
    syncComposerScrollFade(t);
  }
},true);
function syncAllComposerTextareaHeights(rootEl,opts={}){
  const scope=rootEl||document;
  scope.querySelectorAll?.(COMPOSER_AUTOGROW_SELECTOR).forEach(el=>syncComposerTextareaHeight(el,opts));
}
let _composerResizeRaf=0;
function scheduleComposerAutoGrowSync(){
  if(_composerResizeRaf)return;
  _composerResizeRaf=window.requestAnimationFrame(()=>{
    _composerResizeRaf=0;
    syncAllComposerTextareaHeights(document,{keepScrollPinned:false});
  });
}
window.addEventListener('resize',scheduleComposerAutoGrowSync,{passive:true});
if(typeof ResizeObserver==='function'&&typeof root!=='undefined'&&root){
  let _lastRootW=root.clientWidth||0;
  const _composerRootRo=new ResizeObserver(entries=>{
    const w=Math.round(entries[0]?.contentRect?.width||0);
    if(Math.abs(w-_lastRootW)>=2){
      _lastRootW=w;
      scheduleComposerAutoGrowSync();
    }
  });
  _composerRootRo.observe(root);
}
document.addEventListener('input',e=>{
  if(e.target?.id==='lineImpSearch'){
    lineModalState.query=e.target.value||'';
    renderLineImportPanel({resetScroll:true});
    return;
  }
  if(e.target?.id==='ceoAgenticChannelInput'&&typeof officeState!=='undefined'){
    officeState.ceoChannelDraft=e.target.value;
  }
  if(e.target?.matches?.(COMPOSER_AUTOGROW_SELECTOR)){
    syncComposerTextareaHeight(e.target);
  }
});
document.addEventListener('click',async e=>{
  if(e.target.closest?.('[data-close-modal="1"]')){
    close();
    return;
  }
  const imageCopy=e.target.closest?.('[data-image-copy]');
  if(imageCopy){
    await copyPreviewImage(imageCopy.closest('.image-copy-wrap')?.querySelector('img'));
    return;
  }
  const rawImgLink=e.target.closest?.('a[href]');
  if(rawImgLink&&!rawImgLink.hasAttribute('download')&&!rawImgLink.closest('#modal .img-lb-acts')){
    const href=rawImgLink.getAttribute('href')||'';
    const hasImg=Boolean(rawImgLink.querySelector('img'));
    const isProxyUpload=/^\/api\/peers\/[^/?#]+\/proxy\/api\/office\/upload\//.test(href);
    const isProxyArt=/^\/api\/peers\/[^/?#]+\/proxy\/api\/artifact\//.test(href);
    if(href.startsWith('/api/office/upload/')||isProxyUpload||(hasImg&&(href.startsWith('/api/artifact/')||isProxyArt))){
      e.preventDefault();
      openImageLightbox(href,rawImgLink.getAttribute('title')||rawImgLink.querySelector('img')?.getAttribute('alt')||'图片预览',rawImgLink);
      return;
    }
  }
  if(!e.defaultPrevented&&e.button===0&&!e.altKey&&rawImgLink&&!rawImgLink.hasAttribute('download')&&rawImgLink.dataset.linkPolicy!=='native'){
    const rawHref=String(rawImgLink.getAttribute('href')||'').trim();
    if(rawHref&&!rawHref.startsWith('#')){
      let parsedUrl=null;
      try{parsedUrl=new URL(rawImgLink.href,window.location.href);}catch{}
      if(parsedUrl&&(parsedUrl.protocol==='http:'||parsedUrl.protocol==='https:')){
        const isSameRoot=typeof window.isWorkbenchSameOriginRoot==='function'&&window.isWorkbenchSameOriginRoot(parsedUrl);
        const isWbDownload=typeof window.isWorkbenchDownloadHref==='function'&&window.isWorkbenchDownloadHref(parsedUrl);
        const mob=typeof isMobileViewport==='function'&&isMobileViewport();
        if(!isSameRoot&&!isWbDownload&&!mob){
          const wantExternal=rawImgLink.dataset.linkPolicy==='external'||Boolean(e.metaKey||e.ctrlKey);
          if(wantExternal){
            if(window.apliotNative?.isNative&&typeof window.apliotNative.openExternal==='function'){
              e.preventDefault();
              window.apliotNative.openExternal(parsedUrl.href).catch(()=>{});
              return;
            }
          }else if(typeof window.openWorkbenchLink==='function'){
            e.preventDefault();
            window.openWorkbenchLink(parsedUrl.href,{external:false,newTab:true,reuseBlank:true});
            return;
          }
        }
      }
    }
  }
  const ceoPromptBtn=e.target.closest?.('[data-ceo-prompt]');
  if(ceoPromptBtn){
    const snippet=String(ceoPromptBtn.dataset.ceoPrompt||'').trim();
    const box=document.getElementById('ceoAgenticChannelInput');
    if(box&&snippet){
      const cur=box.value.trim();
      const nextVal=cur?(cur.includes(snippet)?cur:`${cur}\n${snippet}`):snippet;
      box.value=nextVal;
      if(typeof officeState!=='undefined')officeState.ceoChannelDraft=nextVal;
      box.focus();
    }
    return;
  }
  const copyValBtn=e.target.closest?.('[data-copy-val]');
  if(copyValBtn){
    const val=String(copyValBtn.dataset.copyVal||'');
    if(val&&navigator.clipboard?.writeText){
      navigator.clipboard.writeText(val).then(()=>toast('已复制到剪贴板')).catch(()=>toast('复制失败'));
    }
    return;
  }
  const copyCodeBtn=e.target.closest?.('[data-copy-code]');
  if(copyCodeBtn){
    const box=copyCodeBtn.closest('.md-code-card, .md-diff-card, #ctxPaneFile');
    const codeLines=box?.querySelectorAll?.('.code-line');
    const body=box?.querySelector('pre, .md-diff-body');
    const txt=(codeLines&&codeLines.length)
      ?[...codeLines].map(el=>el.textContent||'').join('\n')
      :((box?.id==='ctxPaneFile'&&typeof ctxFilePreview?.res?.content==='string')
        ?ctxFilePreview.res.content
        :(body?.innerText??body?.textContent??''));
    if(txt&&navigator.clipboard?.writeText){
      navigator.clipboard.writeText(txt).then(()=>toast('已复制代码')).catch(()=>toast('复制失败'));
    }
    return;
  }
  const ovPill=e.target.closest?.('[data-ov-art-kind]');
  if(ovPill){
    ovArtKind=ovPill.dataset.ovArtKind||'';
    for(const el of document.querySelectorAll('#apOverviewPopover [data-ov-art-kind]')){
      el.classList.toggle('is-active',(el.dataset.ovArtKind||'')===ovArtKind);
    }
    refreshOverviewArtifactRows();
    return;
  }
  const ctxFilesSegBtn=e.target.closest?.('[data-ctx-files-tab]');
  if(ctxFilesSegBtn){
    const nextTab=ctxFilesSegBtn.dataset.ctxFilesTab||'workspace';
    if(typeof ctxFilesTab!=='undefined')ctxFilesTab=nextTab;
    if(typeof refreshContextSideDynamic==='function')refreshContextSideDynamic();
    const curL=resolveActiveProjectLine();
    if(nextTab==='workspace'&&curL&&typeof ensureWorkspaceTreeDir==='function'){
      ensureWorkspaceTreeDir(curL,'').catch(()=>{});
    }else if(nextTab==='artifacts'&&typeof ensureProjectArtifacts==='function'){
      ensureProjectArtifacts(curL).catch(()=>{});
    }
    return;
  }
  const ctxFileModeBtn=e.target.closest?.('[data-ctx-file-mode]');
  if(ctxFileModeBtn){
    const nextMode=ctxFileModeBtn.dataset.ctxFileMode==='raw'?'raw':'preview';
    if(typeof ctxFileViewMode!=='undefined')ctxFileViewMode=nextMode;
    if(ctxFilePreview?.res)renderInlineFilePreviewPane(ctxFilePreview.res,ctxFilePreview.id,{lineStart:ctxFilePreview.lineStart||0,lineEnd:ctxFilePreview.lineEnd||0});
    return;
  }
  const modalFileModeBtn=e.target.closest?.('[data-modal-file-mode]');
  if(modalFileModeBtn&&_modalArtifactState){
    _modalArtifactState.mode=modalFileModeBtn.dataset.modalFileMode==='raw'?'raw':'preview';
    renderArtifactModalView(_modalArtifactState);
    return;
  }
  const ctxPill=e.target.closest?.('[data-ctx-art-kind]');
  if(ctxPill){
    ctxArtKind=ctxPill.dataset.ctxArtKind||'';
    if(typeof refreshContextSideDynamic==='function')refreshContextSideDynamic();
    return;
  }
  const ctxCloseTab=e.target.closest?.('[data-ctx-close-tab]');
  if(ctxCloseTab){
    e.stopPropagation();
    if(typeof closeCtxPaneTab==='function')closeCtxPaneTab(ctxCloseTab.dataset.ctxCloseTab||'');
    return;
  }
  const ctxTab=e.target.closest?.('[data-ctx-tab]');
  if(ctxTab){
    if(typeof setCtxPanelMode==='function')setCtxPanelMode(ctxTab.dataset.ctxTab||'home');
    return;
  }
  const ctxExp=e.target.closest?.('[data-ctx-expand]');
  if(ctxExp){
    const which=ctxExp.dataset.ctxExpand;
    if(which==='tasks'&&typeof ctxTasksExpanded!=='undefined')ctxTasksExpanded=!ctxTasksExpanded;
    else if(which==='files'&&typeof ctxFilesExpanded!=='undefined')ctxFilesExpanded=!ctxFilesExpanded;
    if(typeof refreshContextSideDynamic==='function')refreshContextSideDynamic();
    return;
  }
  if(e.target.closest?.('[data-picker-trigger],.wf-node-agent-picker'))return;
  let b=e.target.closest('[data-cmd]');
  if(!b){
    const mRow=e.target.closest?.('#botTaskPanel .bot-matter-row[data-matter]');
    if(mRow)b=mRow.querySelector(':scope > .bot-matter-main[data-cmd="botselectmatter"]');
    const rRow=!b?e.target.closest?.('#botTaskPanel .bot-recent-row'):null;
    if(rRow)b=rRow.querySelector(':scope > .bot-recent-item[data-cmd]');
  }
  if(!b)return;b.disabled=true;try{await command(b.dataset.cmd,b.dataset.key,b);}catch(err){fail(err);}finally{b.disabled=false;}
});
document.getElementById('sidebar')?.addEventListener('contextmenu',e=>{
  const orgHead=e.target.closest?.('.sb-org-head');
  if(orgHead){
    const lid=orgHead.querySelector?.('[data-cmd="orgmenu"]')?.dataset.key||orgHead.querySelector?.('[data-cmd="org"]')?.dataset.key;
    if(lid){e.preventDefault();openOrgMenu(lid,orgHead.querySelector?.('[data-cmd="orgmenu"]')||orgHead);}
    return;
  }
  const treeRow=e.target.closest?.('.sb-tree-row');
  if(treeRow){
    const itemKey=treeRow.querySelector?.('[data-cmd="itemmenu"]')?.dataset.key;
    if(itemKey){e.preventDefault();openItemMenu(itemKey,treeRow.querySelector?.('[data-cmd="itemmenu"]')||treeRow);}
  }
});
document.addEventListener('pointerdown',e=>{
  const imageMenu=document.getElementById('apImageCopyMenu');
  if(imageMenu&&!imageMenu.contains(e.target))closeImageCopyMenu();
  const itemMenu=document.getElementById('apItemMenu');
  if(itemMenu&&!itemMenu.contains(e.target)&&!e.target.closest?.('[data-cmd="itemmenu"]'))closeItemMenu();
  const orgMenu=document.getElementById('apOrgMenu');
  if(orgMenu&&!orgMenu.contains(e.target)&&!e.target.closest?.('[data-cmd="orgmenu"]'))closeOrgMenu();
  const sesMenu=document.getElementById('apSessionMenu');
  if(sesMenu&&!sesMenu.contains(e.target)&&!e.target.closest?.('[data-cmd="sessionmenu"]'))closeSessionMenu();
  const apMenu=document.getElementById('apAutopilotMenu');
  if(apMenu&&!apMenu.contains(e.target)&&!e.target.closest?.('[data-cmd="autopilotmenu"]'))closeAutopilotMenu();
  const briefMenu=document.getElementById('apBriefingMenu');
  if(briefMenu&&!briefMenu.contains(e.target)&&!e.target.closest?.('[data-cmd="briefingmenu"]'))closeBriefingMenu();
  const msgMenu=document.getElementById('apMsgActionsMenu');
  if(msgMenu&&!msgMenu.contains(e.target)&&!e.target.closest?.('[data-cmd="msgmoremenu"]'))closeMsgActionsMenu();
  const plusMenu=document.getElementById('apAgentPlusMenu');
  if(plusMenu&&!plusMenu.contains(e.target)&&!e.target.closest?.('[data-cmd="agentplus"],[data-cmd="composerctx"]'))closeAgentPlusMenu();
  const viewMenu=document.getElementById('apOrgViewMenu');
  const viewSub=document.getElementById('apOrgViewSubmenu');
  if(viewMenu&&!viewMenu.contains(e.target)&&!(viewSub&&viewSub.contains(e.target))&&!e.target.closest?.('[data-cmd="orgviewmenu"]'))closeOrgViewMenu();
  const pop=document.getElementById('apOverviewPopover');
  if(pop&&!pop.contains(e.target)&&!e.target.closest?.('[data-cmd="artifacts"]'))closeOverviewPopover();
  const tiPop=document.getElementById('apTaskIslandPopover');
  if(tiPop&&!tiPop.contains(e.target)&&!e.target.closest?.('[data-cmd="taskisland"]'))closeTaskIslandPopover();
  const sqmPop=document.getElementById('apSettingsQuickMenu');
  if(sqmPop&&!sqmPop.contains(e.target)&&!e.target.closest?.('[data-cmd="togglesettingsmenu"]'))closeSettingsQuickMenu();
  const mpPop=document.getElementById('apModelParamsPopover');
  if(mpPop&&!mpPop.contains(e.target)&&!e.target.closest?.('[data-cmd="openmparams"]')&&typeof closeModelParamsPopover==='function')closeModelParamsPopover();
},true);
window.addEventListener('resize',()=>{
  closeImageCopyMenu();
  closeItemMenu();
  closeOrgMenu();
  closeSessionMenu();
  closeAutopilotMenu();
  closeBriefingMenu();
  closeMsgActionsMenu();
  closeAgentPlusMenu();
  closeOrgViewMenu();
  if(typeof closeModelParamsPopover==='function')closeModelParamsPopover();
  const pop=document.getElementById('apOverviewPopover');
  if(pop)closeOverviewPopover();
  const tiPop=document.getElementById('apTaskIslandPopover');
  if(tiPop)closeTaskIslandPopover();
  const sqmPop=document.getElementById('apSettingsQuickMenu');
  if(sqmPop)closeSettingsQuickMenu();
});
document.addEventListener('keydown',e=>{
  if(e.key==='Escape'&&modal.open&&modal.dataset.blockingSync==='1'){
    e.preventDefault();
    e.stopImmediatePropagation();
    return;
  }
  if(e.key==='Escape'&&!window.isImeEnter?.(e)){
    if(closeImageCopyMenu()){
      e.preventDefault();
      e.stopImmediatePropagation();
      return;
    }
    const hadMenu=Boolean(document.getElementById('apModelParamsPopover')||document.getElementById('apItemMenu')||document.getElementById('apOrgMenu')||document.getElementById('apSessionMenu')||document.getElementById('apAutopilotMenu')||document.getElementById('apBriefingMenu')||document.getElementById('apMsgActionsMenu')||document.getElementById('apAgentPlusMenu')||document.getElementById('apOrgViewMenu'));
    if(typeof closeModelParamsPopover==='function')closeModelParamsPopover();
    closeItemMenu();closeOrgMenu();closeSessionMenu();closeAutopilotMenu();closeBriefingMenu();closeMsgActionsMenu();closeAgentPlusMenu();closeOrgViewMenu();
    if(hadMenu){e.preventDefault();e.stopImmediatePropagation();}
  }
});
document.addEventListener('change',async e=>{
  if(e.target.classList?.contains('line-imp-check')){
    const rp=String(e.target.dataset.impPath||'');
    const it=(lineModalState.items||[]).find(x=>x.root_path===rp);
    if(it&&!it.already_imported){
      if(e.target.checked)lineModalState.selected.add(it.root_path);
      else lineModalState.selected.delete(it.root_path);
      renderLineImportPanel();
    }
    return;
  }
  if(e.target.id==='apArtifactUploadInput'){
    const file=e.target.files?.[0],tid=pendingArtifactTaskId;
    pendingArtifactTaskId='';
    if(!file||!tid)return;
    if(file.size>10*1024*1024){toast('单个文件不能超过 10MB');return;}
    try{
      const b64=await new Promise((resolve,reject)=>{const r=new FileReader();r.onload=()=>resolve(String(r.result||''));r.onerror=()=>reject(new Error('读取文件失败'));r.readAsDataURL(file);});
      await api('/api/artifact/upload',{task:tid,filename:file.name||'upload.bin',data_base64:b64});
      artLibScope=null;
      data=await api('/api/state');
      const fresh=await api('/api/task/'+tid);
      if(typeof officeState!=='undefined'&&officeState.taskDetail?.id===tid)officeState.taskDetail=fresh;
      if(sessionTaskDetail?.id===tid)sessionTaskDetail=fresh;
      if(editingTask?.id===tid)editingTask=fresh;
      if(page==='office'&&typeof patchOfficeInPlace==='function'&&patchOfficeInPlace()){}else{render();}
      toast('已上传文件：'+file.name);
    }catch(err){toast(err?.message||'文件上传失败');}
    e.target.value='';
    return;
  }
  if(e.target.id==='sessionFollowupMode'||e.target.id==='sessionActiveMode'){
    const mode=e.target.value||'turbo';
    const formEl=e.target.closest('form');
    const tid=formEl?.dataset?.originTask||formEl?.dataset?.taskId||sessionTarget?.id||'';
    if(tid&&typeof sessionModeByTask==='object'&&sessionModeByTask)sessionModeByTask[tid]=mode;
    const modeWrap=e.target.closest('.select-pill');
    if(modeWrap){modeWrap.classList.remove('mode-turbo','mode-plan','mode-computer_use','mode-review','mode-sandbox');modeWrap.classList.add('mode-'+mode);}
    const modeBtn=modeWrap?.querySelector('.ap-picker-btn');
    if(modeBtn){modeBtn.classList.remove('mode-turbo','mode-plan','mode-computer_use','mode-review','mode-sandbox');modeBtn.classList.add('mode-'+mode);}
    const agentSel=document.getElementById(e.target.id==='sessionActiveMode'?'sessionActiveAgent':'sessionFollowupAgent');
    if(agentSel){
      const isCu=mode==='computer_use';
      for(const opt of agentSel.options){
        const baseOff=opt.dataset.baseDisabled==='1';
        opt.disabled=baseOff||(isCu&&typeof isComputerUseSupported==='function'&&!isComputerUseSupported(opt.value));
      }
      if(agentSel.selectedOptions[0]?.disabled){agentSel.value='auto';}
      if(typeof syncApPickerButton==='function')syncApPickerButton(agentSel);
    }
    if(typeof syncApPickerButton==='function')syncApPickerButton(e.target);
    return;
  }
  const routingSlotMap={routingPlanner:'planner',routingExecutor:'executor',routingFallback:'executor_fallback',routingFsFallback:'executor_fallback',routingReviewer:'reviewer'};
  if(routingSlotMap[e.target.id]){
    try{
      const r=await api('/api/providers/routing',{[routingSlotMap[e.target.id]]:e.target.value});
      data=r.state;
      render();
      toast('调度策略已更新');
    }catch(err){
      fail(err);
    }
    return;
  }
  if(e.target.id&&(e.target.id.startsWith('routingStagePicker_')||e.target.id.startsWith('routingFsStagePicker_'))){
    const sid=e.target.id.replace(/^routing(?:Fs)?StagePicker_/,'');
    try{
      const stages=(data?.providers?.routing?.stages||[]).map(s=>({...s}));
      const st=stages.find(s=>s.id===sid);
      if(st){
        st.agent=e.target.value;
        const r=await api('/api/providers/routing',{mode:'role',stages});
        data=r.state;
        render();
        toast('已更新环节执行引擎');
      }
    }catch(err){
      fail(err);
    }
    return;
  }
  if(e.target.id==='routingInspectorAgent'||e.target.id==='routingFsInspectorAgent'){
    const box=e.target.closest?.('[data-rc-inspector-id]');
    const sid=box?.dataset?.rcInspectorId||window._routingUiState?.selectedStageId||'';
    try{
      const stages=(data?.providers?.routing?.stages||[]).map(s=>({...s}));
      const st=stages.find(s=>s.id===sid);
      if(st){
        st.agent=e.target.value;
        const r=await api('/api/providers/routing',{mode:'role',stages});
        data=r.state;
        render();
        toast('已更新环节执行引擎');
      }
    }catch(err){
      fail(err);
    }
    return;
  }
  if(e.target.id==='rpmSkillImportPicker'){
    const skillId=String(e.target.value||'').trim();
    if(skillId&&window._routingProfileModalState){
      try{
        const detail=await api('/api/skills/detail?id='+encodeURIComponent(skillId));
        const bodyTxt=String(detail?.body||detail?.raw||'').trim();
        if(bodyTxt){
          window._routingProfileModalState.dispatchSkill=bodyTxt;
          window._routingProfileModalState.dispatchSkillSlug=String(detail?.slug||'').trim();
          if(typeof renderRoutingProfileModalBody==='function')renderRoutingProfileModalBody();
          toast(`已导入 Skill「${detail?.name||detail?.slug||skillId}」`);
        }else{
          toast('该 Skill 正文为空');
        }
      }catch(err){
        toast(err?.message||'读取 Skill 失败');
      }
    }
    return;
  }
  if(e.target.id&&e.target.id.startsWith('rpmCompProf_')){
    const idx=Number(e.target.id.slice('rpmCompProf_'.length));
    if(window._routingProfileModalState&&Array.isArray(window._routingProfileModalState.composeItems)&&window._routingProfileModalState.composeItems[idx]){
      window._routingProfileModalState.composeItems[idx].profile_id=String(e.target.value||'');
    }
    return;
  }
  if(e.target.id&&e.target.id.startsWith('rpmCompDom_')){
    const idx=Number(e.target.id.slice('rpmCompDom_'.length));
    if(window._routingProfileModalState&&Array.isArray(window._routingProfileModalState.composeItems)&&window._routingProfileModalState.composeItems[idx]){
      window._routingProfileModalState.composeItems[idx].domain=String(e.target.value||'any');
    }
    return;
  }
  if(e.target.id&&e.target.id.startsWith('rcCompProf_')){
    const idx=Number(e.target.id.slice('rcCompProf_'.length));
    if(window._routingUiState&&Array.isArray(window._routingUiState.composeItems)&&window._routingUiState.composeItems[idx]){
      window._routingUiState.composeItems[idx].profile_id=String(e.target.value||'');
    }
    return;
  }
  if(e.target.id&&e.target.id.startsWith('rcCompDom_')){
    const idx=Number(e.target.id.slice('rcCompDom_'.length));
    if(window._routingUiState&&Array.isArray(window._routingUiState.composeItems)&&window._routingUiState.composeItems[idx]){
      window._routingUiState.composeItems[idx].domain=String(e.target.value||'any');
    }
    return;
  }
  const routingLaneMap={
    routingLaneComputerUse:'computer_use',routingLaneCode:'code',routingLaneAnalysis:'analysis',routingLaneQuick:'quick',
    routingFsLaneComputerUse:'computer_use',routingFsLaneCode:'code',routingFsLaneAnalysis:'analysis',routingFsLaneQuick:'quick',
  };
  if(routingLaneMap[e.target.id]){
    try{
      if(window._routingUiState)window._routingUiState.lanesOpen=true;
      const r=await api('/api/providers/routing',{lane_overrides:{[routingLaneMap[e.target.id]]:e.target.value}});
      data=r.state;
      render();
      toast('通道特派已更新');
    }catch(err){
      fail(err);
    }
    return;
  }
  if(e.target.id&&e.target.id.startsWith('cliModel_')){
    const aid=e.target.id.slice('cliModel_'.length);
    let val=String(e.target.value||'');
    if(val==='__custom__'){
      if(typeof onboardingUi!=='undefined')onboardingUi.customCliModelAgent=aid;
      if(modal.open&&document.getElementById('launchWizardBody')&&typeof renderLaunchWizardBody==='function')renderLaunchWizardBody();
      else render();
      document.getElementById('cliModelCustomInput_'+aid)?.focus();
      return;
    }
    try{
      if(typeof onboardingUi!=='undefined'&&onboardingUi.customCliModelAgent===aid)onboardingUi.customCliModelAgent='';
      const payload={agent:aid};
      const cliEntry=(data?.providers?.cli_agents||[]).find(c=>c&&c.id===aid)||(data?.providers?.custom_agents||[]).find(c=>c&&c.id===aid);
      const families=typeof groupModelFamilies==='function'?groupModelFamilies(cliEntry?.models):[];
      if(val.startsWith('family:')){
        const famKey=val.slice('family:'.length);
        const fam=families.find(f=>f.key===famKey&&f.mode==='variant');
        if(fam){
          const curHit=typeof findFamilyForModelId==='function'?findFamilyForModelId(families,cliEntry?.model):null;
          const prefEff=curHit?.variant?.effort||cliEntry?.effort||'';
          const picked=fam.variants.find(v=>v.effort===prefEff)||fam.variants[0];
          val=picked?picked.id:fam.defaultVariantId;
          payload.effort='';
        }
      }else if(val&&cliEntry?.effort){
        const hit=typeof findFamilyForModelId==='function'?findFamilyForModelId(families,val):null;
        if(hit?.family?.efforts?.length&&!hit.family.efforts.includes(cliEntry.effort))payload.effort='';
      }
      payload.model=val;
      const r=await api('/api/providers/cli',payload);
      data=r.state;
      if(modal.open&&document.getElementById('launchWizardBody')&&typeof renderLaunchWizardBody==='function')renderLaunchWizardBody();
      else render();
      const lbl=typeof agentDisplayLabel==='function'?agentDisplayLabel(aid):(names[aid]||aid);
      toast(val?`${lbl} 运行模型已设为 ${val}`:`${lbl} 已恢复默认模型`);
    }catch(err){
      fail(err);
    }
    return;
  }
  if(e.target.id&&e.target.id.startsWith('cliEffort_')){
    const aid=e.target.id.slice('cliEffort_'.length);
    const chosenEffort=String(e.target.value||'');
    try{
      const cliEntry=(data?.providers?.cli_agents||[]).find(c=>c&&c.id===aid)||(data?.providers?.custom_agents||[]).find(c=>c&&c.id===aid);
      const families=typeof groupModelFamilies==='function'?groupModelFamilies(cliEntry?.models):[];
      const effModelId=cliEntry?.model||cliEntry?.local_default_model||(families[0]?(families[0].mode==='variant'?families[0].defaultVariantId:families[0].id):'');
      const hit=typeof findFamilyForModelId==='function'?findFamilyForModelId(families,effModelId):null;
      const payload={agent:aid};
      if(hit?.family?.mode==='variant'){
        const picked=hit.family.variants.find(v=>v.effort===chosenEffort)||hit.family.variants[0];
        payload.model=picked?picked.id:effModelId;
        payload.effort='';
      }else{
        payload.effort=chosenEffort;
      }
      const r=await api('/api/providers/cli',payload);
      data=r.state;
      if(modal.open&&document.getElementById('launchWizardBody')&&typeof renderLaunchWizardBody==='function')renderLaunchWizardBody();
      else render();
      const lbl=typeof agentDisplayLabel==='function'?agentDisplayLabel(aid):(names[aid]||aid);
      toast(`${lbl} 默认思考深度已更新`);
    }catch(err){fail(err);}
    return;
  }
  if(e.target.id&&e.target.id.startsWith('cliCtx_')){
    const aid=e.target.id.slice('cliCtx_'.length);
    try{
      const r=await api('/api/providers/cli',{agent:aid,context_window:String(e.target.value||'')});
      data=r.state;
      if(modal.open&&document.getElementById('launchWizardBody')&&typeof renderLaunchWizardBody==='function')renderLaunchWizardBody();
      else render();
      const lbl=typeof agentDisplayLabel==='function'?agentDisplayLabel(aid):(names[aid]||aid);
      toast(`${lbl} 默认上下文长度已更新`);
    }catch(err){fail(err);}
    return;
  }
  if(e.target.id==='sessionFollowupModelRuntime'){
    const tid=e.target.closest('form')?.dataset?.originTask||sessionTarget?.id||'';
    const originTask=data?.tasks?.find(x=>x.id===tid);
    const taskForFollow=(sessionTaskDetail?.id===tid?sessionTaskDetail:originTask)||originTask;
    const followExec=(typeof resolveSessionFollowupExecState==='function')
      ?resolveSessionFollowupExecState(taskForFollow)
      :{agent:taskForFollow?.agent||'auto',params:taskForFollow?.model_params||{}};
    const nextAc=e.target.value==='core'?'on':'off';
    const baseP=typeof normalizeClientModelParams==='function'?normalizeClientModelParams(followExec.params):{};
    const nextParams={...baseP,agent_core:nextAc};
    if(typeof setSessionFollowupExecState==='function'){
      setSessionFollowupExecState(tid,followExec.agent,nextParams,{touched:true});
    }
    render();
    toast(nextAc==='on'?'本轮已开启 Agent Core 调度':'本轮已切换为模型直连对话');
    return;
  }
  if(e.target.id==='sessionActiveModelRuntime'){
    const tid=e.target.closest('form')?.dataset?.taskId||sessionTarget?.id||'';
    if(!tid)return;
    const nextAc=e.target.value==='core'?'on':'off';
    try{
      let cur=(sessionTaskDetail?.id===tid&&sessionTaskDetail)||data?.tasks?.find(x=>x.id===tid);
      if(!cur||typeof cur.revision!=='number')cur=await api('/api/task/'+tid);
      const baseP=typeof normalizeClientModelParams==='function'?normalizeClientModelParams(cur.model_params):{};
      const nextParams=typeof compactClientModelParams==='function'?compactClientModelParams({...baseP,agent_core:nextAc}):{...baseP,agent_core:nextAc};
      await api('/api/task/action',{id:tid,action:'config',agent:cur.agent,model_params:nextParams,revision:cur.revision});
      data=await fetchAppState({lite:true});
      const fresh=await api('/api/task/'+tid);
      if(typeof officeState!=='undefined'&&officeState.taskDetail?.id===tid)officeState.taskDetail=fresh;
      if(sessionTaskDetail?.id===tid)sessionTaskDetail=fresh;
      if(editingTask?.id===tid)editingTask=fresh;
      render();
      toast(nextAc==='on'?'已开启 Agent Core 调度':'已切换为模型直连对话');
    }catch(err){toast(err?.message||'切换运行模式失败');}
    return;
  }
  if(e.target.id==='sessionFollowupAgent'){
    const nextAgent=String(e.target.value||'auto');
    if(typeof setSessionFollowupExecState==='function'){
      setSessionFollowupExecState(sessionTarget?.id||'',nextAgent,emptyModelParams(),{touched:true});
    }else{
      if(typeof sessionFollowupAgentVal!=='undefined')sessionFollowupAgentVal=nextAgent;
      if(typeof sessionFollowupParams!=='undefined')sessionFollowupParams=emptyModelParams();
    }
    render();
    return;
  }
  if(e.target.id==='standaloneProviderPicker'){
    const nextPid=e.target.value||'openai';
    if(typeof onboardingUi!=='undefined'){
      if(nextPid==='__new_custom__'){
        onboardingUi.newConnectionDraft={
          id:'custom_blank',
          slug:'gateway',
          label:'自定义连接',
          protocol:'openai',
          base_url:'',
          default_model:'',
          key_optional:false,
          hint:'自由填写任意兼容端点、模型 ID、上下文与协议参数',
        };
        onboardingUi.selectedProvider='';
      }else{
        if(nextPid!=='__new__')onboardingUi.newConnectionDraft=null;
        onboardingUi.selectedProvider=nextPid==='__new__'?'':nextPid;
      }
      onboardingUi.draftPinnedModels=null;
      onboardingUi.customContextOpen=false;
      onboardingUi.lastTestInfo=null;
    }
    if(modal.open&&document.getElementById('launchWizardBody')&&typeof renderLaunchWizardBody==='function')renderLaunchWizardBody();
    else render();
    if(nextPid==='__new_custom__')document.getElementById('standaloneConnLabel')?.focus({preventScroll:true});
    return;
  }
  if(e.target.id==='standaloneConnProtocol'){
    if(typeof onboardingUi!=='undefined'&&onboardingUi.newConnectionDraft){
      onboardingUi.newConnectionDraft.protocol=String(e.target.value||'openai').toLowerCase();
    }
    if(typeof syncApPickerButton==='function')syncApPickerButton(e.target);
    return;
  }
  if(e.target.id==='standaloneContext'){
    const val=String(e.target.value||'');
    if(typeof onboardingUi!=='undefined'){
      const wasOpen=Boolean(onboardingUi.customContextOpen||document.getElementById('standaloneContextCustom'));
      onboardingUi.customContextOpen=(val==='__custom__');
      if(onboardingUi.customContextOpen||wasOpen){
        if(modal.open&&document.getElementById('launchWizardBody')&&typeof renderLaunchWizardBody==='function')renderLaunchWizardBody();
        else render();
        if(onboardingUi.customContextOpen)document.getElementById('standaloneContextCustom')?.focus({preventScroll:true});
      }
    }
    if(typeof syncApPickerButton==='function')syncApPickerButton(e.target);
    return;
  }
  if(e.target.id&&e.target.id.startsWith('smartLocalModel_')){
    const preset=e.target.id.slice('smartLocalModel_'.length);
    if(typeof onboardingUi!=='undefined'){
      onboardingUi.selectedLocalModels={...(onboardingUi.selectedLocalModels||{}),[preset]:String(e.target.value||'')};
    }
    if(typeof syncApPickerButton==='function')syncApPickerButton(e.target);
    return;
  }
  if(e.target.id==='standaloneModelPreset'){
    const inp=document.getElementById('standaloneModelInput');
    if(inp&&e.target.value){inp.value=e.target.value;}
    if(typeof syncApPickerButton==='function')syncApPickerButton(e.target);
    return;
  }
  if(e.target.id==='usageLinePicker'){
    const nextLine=String(e.target.value||'');
    if(typeof loadUsageSummary==='function')loadUsageSummary(usageViewState.days,nextLine);
    return;
  }
  if(e.target.id==='dbgFlowFilter'&&typeof debugPanelState!=='undefined'){
    debugPanelState.flowFilter=String(e.target.value||'');
    if(typeof loadDebugOverview==='function')loadDebugOverview({silent:false});
    return;
  }
  if(e.target.id==='dbgStatusFilter'&&typeof debugPanelState!=='undefined'){
    debugPanelState.statusFilter=String(e.target.value||'');
    if(typeof loadDebugOverview==='function')loadDebugOverview({silent:false});
    return;
  }
  if(['mcpTransportPicker','mcpScopePicker','mcpAccessPicker','mcpLoadPicker'].includes(e.target.id)){
    const formEl=document.getElementById('mcpServerForm');
    if(formEl&&typeof syncMcpFormDraft==='function')syncMcpFormDraft(formEl);
    if(typeof mcpHubUi!=='undefined'&&mcpHubUi.draft){
      if(e.target.id==='mcpTransportPicker')mcpHubUi.draft.transport=e.target.value||'http';
      if(e.target.id==='mcpScopePicker')mcpHubUi.draft.scope=e.target.value||'global';
      if(e.target.id==='mcpAccessPicker')mcpHubUi.draft.access_mode=e.target.value||'confirm_write';
      if(e.target.id==='mcpLoadPicker')mcpHubUi.draft.load_policy=e.target.value||'always';
      render();
    }
    return;
  }
  if(['uiLocalePicker','wizardLocalePicker','mobileLocalePicker'].includes(e.target.id)){
    try{
      const nextLoc=e.target.value||'zh-CN';
      const r=await api('/api/ui/prefs',{locale:nextLoc});
      if(typeof ApliotI18n!=='undefined')ApliotI18n.setLocale(nextLoc);
      data=r.state;
      render();
      if (document.getElementById('launchWizardBody')) {
        if (!onboardingUi.gateMode) $('#modalTitle').textContent=appUiText('欢迎使用 Veeco');
        renderLaunchWizardBody();
      }
      const locLabel=nextLoc==='en'?'English':'简体中文';
      toast(typeof t==='function'?t('settings.languageUpdated',{label:locLabel},`界面语言已切换为 ${locLabel}`):`界面语言已切换为 ${locLabel}`);
    }catch(err){
      fail(err);
    }
    return;
  }
  if(e.target.dataset.check){if(e.target.checked)selected.add(e.target.dataset.check);else selected.delete(e.target.dataset.check);render();}
});
document.addEventListener('input',e=>{
  if(e.target?.id==='mcpSearchInput'){
    if(typeof mcpHubUi!=='undefined')mcpHubUi.query=String(e.target.value||'');
    const mount=document.getElementById('mcpListMount');
    if(mount&&typeof renderMcpServerListHtml==='function'){
      mount.innerHTML=renderMcpServerListHtml(Array.isArray(data?.mcp_hub?.servers)?data.mcp_hub.servers:[]);
    }
    return;
  }
  if(e.target?.classList?.contains('ctx-agent-input')){
    const ctx=e.target.closest('.ctx-agent-form')?.dataset?.ctxPage||'';
    if(ctx)ctxAgentDockState.drafts[ctx]=e.target.value;
    return;
  }
  if(e.target?.classList?.contains('proposal-locator-in')){
    const pid=e.target.dataset.proposalId||'';
    if(pid)ctxAgentDockState.proposalOv[pid]={...(ctxAgentDockState.proposalOv[pid]||{}),locator:e.target.value};
  }
});
document.addEventListener('keydown',e=>{
  if((e.metaKey||e.ctrlKey)&&e.shiftKey&&(e.key==='D'||e.key==='d')){
    e.preventDefault();
    if(page==='debug'){
      if(typeof navigateHistory==='function'&&canNavBack())navigateHistory(-1);
      else{page='agent';render();}
    }else if(typeof openDebugPanel==='function'){
      const curTid=(page==='session'&&sessionTarget?.kind==='task')?sessionTarget.id:'';
      openDebugPanel(curTid);
    }
    return;
  }
  if(e.target?.classList?.contains('ctx-agent-input')&&e.key==='Enter'&&!e.shiftKey&&!e.isComposing){
    e.preventDefault();
    const formEl=e.target.closest('.ctx-agent-form');
    const ctx=formEl?.dataset?.ctxPage||'knowledge';
    sendContextualAgentTurn(ctx,e.target.value);
  }
});
function syncMcpFormDraft(formEl){
  if(!formEl||typeof mcpHubUi==='undefined'||!mcpHubUi.draft)return;
  const d=mcpHubUi.draft;
  const g=n=>formEl.elements[n]?String(formEl.elements[n].value||''):null;
  if(g('name')!==null)d.name=g('name');
  if(g('transport')!==null)d.transport=g('transport')||'http';
  if(g('url')!==null)d.url=g('url');
  if(g('bearer_token')!==null)d.bearer_token=g('bearer_token');
  if(g('bearer_token_env_var')!==null)d.bearer_token_env_var=g('bearer_token_env_var');
  if(g('command')!==null)d.command=g('command');
  if(g('args')!==null)d.args=g('args');
  if(g('cwd')!==null)d.cwd=g('cwd');
  if(g('env_text')!==null)d.env_text=g('env_text');
  if(g('scope')!==null)d.scope=g('scope')||'global';
  if(g('access_mode')!==null)d.access_mode=g('access_mode')||'confirm_write';
  if(g('load_policy')!==null)d.load_policy=g('load_policy')||'always';
}
document.addEventListener('submit',async e=>{
  const f=e.target;
  e.preventDefault();
  if(['scopedPairGenForm','connectPeerForm','deviceNameForm'].includes(f.id))return;
  if(f.id==='mcpServerForm'){
    try{
      syncMcpFormDraft(f);
      const d=mcpHubUi.draft||_mcpDefaultDraft();
      const envObj={};
      for(const line of String(d.env_text||'').split('\n')){
        const idx=line.indexOf('=');
        if(idx>0){
          const k=line.slice(0,idx).trim();
          const v=line.slice(idx+1).trim();
          if(k&&v)envObj[k]=v;
        }
      }
      const payload={
        id:d.id||'',
        name:String(d.name||'').trim(),
        transport:d.transport||'http',
        url:String(d.url||'').trim(),
        bearer_token:String(d.bearer_token||'').trim(),
        bearer_token_env_var:String(d.bearer_token_env_var||'').trim(),
        command:String(d.command||'').trim(),
        args:String(d.args||'').trim(),
        cwd:String(d.cwd||'').trim(),
        env:envObj,
        scope:d.scope||'global',
        lines:d.scope==='lines'?(d.lines||[]):[],
        access_mode:d.access_mode||'confirm_write',
        load_policy:d.load_policy||'always',
        enabled:d.id?Boolean(d.enabled):true,
      };
      const r=await api('/api/mcp/save',payload);
      data=r.state;
      mcpHubUi.formOpen=false;
      mcpHubUi.editingId='';
      mcpHubUi.draft=null;
      render();
      toast(`已保存 MCP 配置：${r.server?.name||payload.name}`);
    }catch(err){fail(err);}
    return;
  }
  if(f.classList?.contains('ctx-agent-form')){
    const ctx=f.dataset.ctxPage||'knowledge';
    const raw=String(f.elements.message?.value||'').trim();
    if(raw)await sendContextualAgentTurn(ctx,raw);
    return;
  }
  if(f.id==='ctxFolderPickForm'){
    const fp=String(f.elements.folder_path?.value||'').trim();
    const sc=f.dataset.ctxScope||'agent';
    if(!fp){toast('请输入本地文件夹路径');return;}
    close();
    _attachFolderContext(sc,fp);
    return;
  }
  if(f.id==='agentForm'){
    const isBotForm=Boolean(f.dataset?.botComposer==='1'||page==='bot'||page==='today');
    const agentScopeKey=String(f.querySelector('#agentInput')?.dataset?.draftScope||(typeof resolveActiveAgentDraftScope==='function'?resolveActiveAgentDraftScope({isBot:isBotForm}):'')).trim();
    const agentBucket=typeof getComposerAttBucket==='function'?getComposerAttBucket('agent',agentScopeKey):{items:[],uploading:false};
    if(agentBucket.uploading)return;
    const agentAtts=[...(agentBucket.items||[])];
    const agentCtx=typeof getComposerCtxItems==='function'?getComposerCtxItems('agent',agentScopeKey):[];
    const rawMsg=String(f.elements.message?.value||'').trim();
    if(!rawMsg&&!agentAtts.length&&!agentCtx.length){document.getElementById('agentInput')?.focus();return;}
    if(f.dataset.goalStart){
      await startGoalConversation(f);
      return;
    }
    if(f.dataset.goalId){
      await handleBotGoalCommand('botgoalpmsend',f.dataset.goalId,f);
      return;
    }
    if(isBotForm&&typeof botState!=='undefined'&&botState.rightMode==='chat'&&(!hasEnabledCliAgent()||botState.ob?.simMode==='empty')&&typeof focusBotInlineOnboardingForDraft==='function'){
      if(focusBotInlineOnboardingForDraft(rawMsg,{scopeKey:agentScopeKey}))return;
    }
    if(isBotForm){
      const goalSlashMatch=!agentAtts.length&&rawMsg.match(/^\/goal(?:\s+([\s\S]*))?$/i);
      if(goalSlashMatch&&typeof botGoalsStartSlashGoal==='function'){
        const inpEl=f.querySelector('#agentInput');
        if(inpEl){
          inpEl.value='';
          if(typeof syncKbMentionBackdrop==='function')syncKbMentionBackdrop(inpEl);
          if(typeof syncComposerTextareaHeight==='function')syncComposerTextareaHeight(inpEl,{keepScrollPinned:false});
        }
        if(agentScopeKey&&typeof clearAgentScopeDraft==='function')clearAgentScopeDraft(agentScopeKey);
        if(typeof botState!=='undefined')botState.draftInput='';
        if(typeof closeSlashPopover==='function')closeSlashPopover();
        const gLine=(typeof botState!=='undefined'&&String(botState.line||'').trim())||line||'personal';
        await botGoalsStartSlashGoal(String(goalSlashMatch[1]||'').trim(),gLine);
        return;
      }
      const isBotQueueOrSteer=/^\/(?:queue|steer)(?:\s|$)/i.test(rawMsg);
      if(isBotQueueOrSteer&&typeof dispatchSlashCommand==='function'){
        const pinnedId=(typeof botState!=='undefined'&&botState.rightMode==='chat')?String(botState.followupTaskId||'').trim():'';
        const focusedNodeTid=(!pinnedId&&typeof buildBotFocusedContextPayload==='function')?String(buildBotFocusedContextPayload()?.linked_task_id||'').trim():'';
        const explicitTid=pinnedId||focusedNodeTid;
        const explicitTask=explicitTid?(data?.tasks||[]).find(x=>x&&x.id===explicitTid):null;
        if(explicitTask&&['running','queued','publishing','remote'].includes(explicitTask.status)){
          if(f.dataset.slashBusy)return;
          f.dataset.slashBusy='1';
          try{
            const peerBeforeUpload=composerPeer();
            const inputVersion=agentDraftEdits.get(taskDraftKey(agentScopeKey));
            const resolvedAttIds=agentAtts.length&&typeof _botTaskAttachmentIds==='function'
              ?await _botTaskAttachmentIds(agentAtts,explicitTask.line)
              :agentAtts.map(a=>a?.id).filter(Boolean);
            if(peerBeforeUpload!==composerPeer()||inputVersion!==agentDraftEdits.get(taskDraftKey(agentScopeKey))){
              toast('设备或输入已变化，指令未发送');return;
            }
            const resolvedAtts=resolvedAttIds.map(id=>({id}));
            const sendingBotId=String(botState?.activeBotId||'master').trim()||'master';
            await dispatchSlashCommand(rawMsg,{
              source:'botAgent',inputId:'agentInput',line:explicitTask.line,
              taskId:explicitTask.id,scopeKey:agentScopeKey,ctxScope:'agent',
              attachments:resolvedAtts,sessionTitle:explicitTask.title||'',
              noFallbackScan:true,
              onSuccess:()=>{
                if(agentScopeKey&&typeof clearAgentScopeDraft==='function')clearAgentScopeDraft(agentScopeKey);
                if(typeof botState!=='undefined'){
                  botState.draftInput='';
                  if(botState.followupTaskId===explicitTask.id){
                    botState.followupTaskId='';
                    if(typeof _botSaveMemberViewPref==='function')_botSaveMemberViewPref(sendingBotId);
                  }
                }
              },
            });
          }catch(err){
            toast(err?.message||'发送指令失败');
          }finally{
            delete f.dataset.slashBusy;
          }
          return;
        }
      }
      await sendAgentMessage(f.elements.message?.value,{
        attachments:agentAtts,isBot:true,botExec:resolveBotComposerExec(f.dataset.botExecKey),scopeKey:agentScopeKey,
      });
      return;
    }
    const targetThread=activeThread;
    const isDraft=!targetThread||targetThread.isDraft||!targetThread.id;
    const curExecAgent=resolveThreadExecState(targetThread,data?.agent_core||{},isDraft).agent;
    const willDispatchTask=curExecAgent!=='chat'&&(isDraft||!curExecAgent.startsWith('model:'));
    if(rawMsg&&!agentAtts.length&&typeof dispatchSlashCommand==='function'){
      const tLine=activeThread?.line?String(activeThread.line):(line||defaultFallbackLine());
      if(await dispatchSlashCommand(rawMsg,{
        source:'agent',inputId:'agentInput',line:tLine,
        threadId:(!willDispatchTask&&targetThread?.id)?targetThread.id:'',
        agent:curExecAgent,
        sessionTitle:targetThread?.title||'',
      }))return;
    }
    if(willDispatchTask){
      let refOpts={attachments:agentAtts,isBot:false,scopeKey:agentScopeKey};
      if(!isDraft&&targetThread){
        const msgs=targetThread.messages||[];
        const lastAsst=[...msgs].reverse().find(m=>m.role==='assistant'&&m.content);
        refOpts={attachments:agentAtts,scopeKey:agentScopeKey,refTitle:targetThread.title||'原会话',refSummary:lastAsst?String(lastAsst.content).slice(0,260):''};
      }
      await dispatchNewSessionTask(f.elements.message?.value,refOpts);
    }else{
      await sendAgentMessage(f.elements.message?.value,{attachments:agentAtts,scopeKey:agentScopeKey});
    }
    return;
  }
  if(f.id==='sessionFollowupForm'){
    const originId=f.dataset.originTask||'';
    const followBucket=typeof getComposerAttBucket==='function'?getComposerAttBucket('followup',originId):{items:[],uploading:false};
    const followKey=taskDraftKey(originId);
    if(followupFlights.has(followKey)){toast('正在发送中，请稍候');return;}
    if(followBucket.uploading){toast('附件上传中，请稍候再发送');return;}
    const followAtts=[...(followBucket.items||[])];
    const splitCtx=typeof splitComposerQuoteItems==='function'?splitComposerQuoteItems('followup',originId):{quotes:[],others:[]};
    const followQuotes=splitCtx.quotes||[];
    const followRefTaskIds=(splitCtx.others||[]).filter(x=>x&&x.kind==='task_ref'&&x.taskId).map(x=>String(x.taskId));
    const rawText=String(f.elements.body?.value||'').trim();
    if(rawText&&originId)saveTaskComposerDraft(originId,rawText);
    const snapshot=captureSubmission(originId,'followup');
    const sameOrigin=()=>snapshot.peer===composerPeer()&&
      (page==='session'?sessionTarget?.id===originId:getBotEmbeddedTaskId()===originId);
    const mergedText=typeof appendComposerCtxToText==='function'?appendComposerCtxToText(rawText,'followup',originId,{excludeQuotes:true}):rawText;
    if(!mergedText&&!followAtts.length&&!followQuotes.length){toast('请输入追问、后续任务要求或添加上下文');document.getElementById('sessionFollowupInput')?.focus();return;}
    const raw=mergedText||(followQuotes.length?`继续围绕第 ${followQuotes[0].round} 轮内容展开`:(typeof defaultAttachmentPrompt==='function'?defaultAttachmentPrompt(followAtts,'followup'):'结合附带文件与图片继续处理'));
    const originLine=f.dataset.originLine||line||defaultFallbackLine();
    const originTask=data.tasks.find(x=>x.id===originId);
    const taskForFollow=(sessionTaskDetail?.id===originId?sessionTaskDetail:originTask)||originTask;
    const rawSelectAgent=document.getElementById('sessionFollowupAgent')?.value||'';
    const followExec=(typeof resolveSessionFollowupExecState==='function')
      ?resolveSessionFollowupExecState(taskForFollow,rawSelectAgent)
      :{agent:rawSelectAgent||'auto',params:(typeof normalizeClientModelParams==='function'?normalizeClientModelParams(taskForFollow?.model_params):{})};
    const chosenAgent=followExec.agent||'auto';
    const chosenFollowParams=typeof compactClientModelParams==='function'?compactClientModelParams(followExec.params):{};
    const isFollowDirectOnly=chosenAgent.startsWith('model:')&&(typeof resolveModelAgentCoreEnabled==='function'?!resolveModelAgentCoreEnabled(chosenAgent,followExec.params):true);
    const mode=isFollowDirectOnly?'turbo':(document.getElementById('sessionFollowupMode')?.value||'turbo');
    const revNow=sessionTaskDetail?.id===originId?sessionTaskDetail.revision:originTask?.revision;
    const isFollowQueueOrSteer=/^\/(?:queue|steer)(?:\s|$)/i.test(rawText);
    if(rawText&&(!followAtts.length||isFollowQueueOrSteer)&&typeof dispatchSlashCommand==='function'){
      if(await dispatchSlashCommand(rawText,{
        source:'sessionFollowup',inputId:'sessionFollowupInput',line:originLine,
        taskId:originId,followupTaskId:(originTask&&originTask.flow!=='archive')?originId:'',
        agent:chosenAgent,revision:revNow,sessionTitle:originTask?.title||'',
        attachments:followAtts,scopeKey:originId,

      }))return;
    }
    const isPlan=mode==='plan';
    const execMode=mode==='sandbox'?'sandbox':(mode==='computer_use'?'computer_use':'full');
    const run=mode!=='review';
    const flow=isPlan?'brief':((originTask?.flow&&originTask.flow!=='archive')?'auto':'brief');
    if(run&&flow!=='archive'&&typeof ensureAgentReadyForAction==='function'){
      if(!ensureAgentReadyForAction('继续追问并派发执行前，请先开启至少 1 个本机 Agent',()=>{$('#sessionFollowupForm')?.requestSubmit();}))return;
    }
    const attIds=followAtts.map(a=>a.id).filter(Boolean);
    let followSucceeded=false;
    if(originTask?.status==='done'&&!originTask.acked_at&&!(run&&originTask.flow!=='archive')){
      autoAckDeliveredTask(originId);
    }
    if(snapshot.peer!==composerPeer()||followupFlights.has(followKey))return;
    followupFlights.add(followKey);
    const submitBtn=f.querySelector('button[type="submit"]');
    if(submitBtn)submitBtn.disabled=true;
    f.classList.add('is-sending');
    try{
      if(run&&originTask&&originTask.flow!=='archive'){
        const rev=sessionTaskDetail?.id===originId?sessionTaskDetail.revision:originTask.revision;
        const res=await api('/api/task/followup',{
          id:originId,prompt:raw,exec_mode:execMode,plan_mode:isPlan,agent:chosenAgent,
          model_params:chosenFollowParams,
          ...(attIds.length?{attachment_ids:attIds}:{}),
          ...(followQuotes.length?{quotes:followQuotes}:{}),
          ...(followRefTaskIds.length?{referenced_task_ids:followRefTaskIds}:{}),
          revision:rev,
        });
        followSucceeded=true;
        snapshot.commit();
        if(snapshot.peer!==composerPeer())return;
        if(typeof liveTaskStreams!=='undefined')liveTaskStreams.delete(originId);
        if(_taskStreamTid===originId&&typeof closeTaskEventStream==='function')closeTaskEventStream();
        autoAckRecent.delete(originId);
        if(typeof _stateEtag!=='undefined')_stateEtag='';
        notifyNativeNotchRefresh();
        clearWorkStreamOpen(originId);
        const nextState=await fetchAppState({lite:true});
        if(!sameOrigin())return;
        data=nextState;
        sessionTab='process';
        if(page==='bot'||page==='today'){
          const [fresh]=await Promise.all([
            api('/api/task/'+originId).catch(()=>null),
            typeof refreshBotMatterDetailIfActive==='function'
              ?refreshBotMatterDetailIfActive(originId,{quiet:false,silent:true,refreshWorkspace:true})
              :Promise.resolve(null),
          ]);
          if(snapshot.peer!==composerPeer()||getBotEmbeddedTaskId()!==originId)return;
          if(fresh){
            sessionTaskDetail=fresh;
            editingTask=fresh;
          }
          if(typeof refreshBotMatterDetailIfActive!=='function'){
            if(typeof loadBotWorkspace==='function')loadBotWorkspace(true,{keepSelection:true,quiet:true});
            if(typeof botState!=='undefined'&&botState.selectedMatterId&&typeof loadBotMatterDetail==='function'){
              loadBotMatterDetail(botState.selectedMatterId,botState.selectedNodeId,false,{quiet:false});
            }
          }
          render();
          scrollSessionPane(true);
        }else{
          await openSession('task',originId);
        }
        scheduleNextRefresh();
      }else{
        const digest=sessionTaskDetail?.id===originId&&sessionTaskDetail.delivery?.body
          ?(typeof extractResultDigest==='function'?extractResultDigest(sessionTaskDetail.delivery.body):null)
          :null;
        const refSummary=digest?.headline||originTask?.delivery_excerpt||'';
        const fullBody=originTask
          ?`${raw}\n\n---\n延续参考任务：${originTask.title}${refSummary?`\n前序核心结论：${String(refSummary).slice(0,300)}`:''}`
          :raw;
        const firstLine=(rawText||raw).split(/\r?\n/)[0].replace(/^[#*\-\s]+/,'').trim();
        const title=(firstLine.length>36?firstLine.slice(0,35)+'…':firstLine)||'延续任务';
        const criteria=typeof defaultOfficeCriteria==='function'?defaultOfficeCriteria(flow):'核心结论直观清晰，注明依据与待验证事项';
        const submitted=await api(run?'/api/candidate/run':'/api/candidate',{
          line:originLine,title,body:fullBody,flow,criteria,agent:chosenAgent,
          exec_mode:execMode,plan_mode:isPlan,model_params:chosenFollowParams,
          ...(attIds.length?{attachments:attIds}:{}),
          ...(followRefTaskIds.length?{referenced_task_ids:followRefTaskIds}:{}),
          target:'',request_id:crypto.randomUUID(),
        });
        followSucceeded=true;
        snapshot.commit();
        if(snapshot.peer!==composerPeer())return;
        const nextState=await fetchAppState({lite:true});
        if(!sameOrigin())return;
        data=nextState;
        if((page==='bot'||page==='today')&&typeof handleBotCommand==='function'){
          await handleBotCommand('botopentaskdetail',submitted.id,{dataset:{kind:run?'task':'candidate'}});
        }else{
          await openSession(run?'task':'candidate',submitted.id);
        }
        toast(isPlan?'已进入 Plan 只读调研':(run?'已下发后续任务':'已加入待确认'));
        scheduleNextRefresh();
      }
    }catch(err){toast(followSucceeded?'已发送，详情刷新失败':err.message||'提交追问失败');}
    finally{
      followupFlights.delete(followKey);
      f.classList.remove('is-sending');
      if(submitBtn&&submitBtn.isConnected)submitBtn.disabled=false;
      if(followSucceeded&&sameOrigin())render();
      if(!followSucceeded&&snapshot.same()){
        if(rawText&&originId)saveTaskComposerDraft(originId,rawText);
        render();
        if(rawText){
          const box=document.getElementById('sessionFollowupInput')||document.getElementById('officeComposerInput');
          if(box&&!box.value){
            box.value=rawText;
            syncComposerTextareaHeight(box,{keepScrollPinned:false});
          }
        }
      }
    }
    return;
  }
  if(f.id==='officeComposerForm'){
    const curTid=f.dataset.taskId||'';
    const supBucket=typeof getComposerAttBucket==='function'?getComposerAttBucket('supplement',curTid):{items:[],uploading:false};
    if(f.dataset.busy){toast('正在发送中，请稍候');return;}
    if(supBucket.uploading){toast('附件上传中，请稍候再发送');return;}
    const supAtts=[...(supBucket.items||[])];
    const rawSup=String(f.elements.body?.value||'').trim();
    if(rawSup&&curTid)saveTaskComposerDraft(curTid,rawSup);
    const original=captureSubmission(curTid);
    const curTask=data?.tasks?.find(x=>x.id===curTid);
    const isQueueOrSteer=/^\/(?:queue|steer)(?:\s|$)/i.test(rawSup);
    if(rawSup&&(!supAtts.length||isQueueOrSteer)&&typeof dispatchSlashCommand==='function'){
      if(await dispatchSlashCommand(rawSup,{
        source:'sessionSupplement',inputId:'officeComposerInput',
        line:curTask?.line||line||defaultFallbackLine(),taskId:curTid,sessionTitle:curTask?.title||'',
        attachments:supAtts,
      }))return;
    }
    const btns=f.querySelectorAll('button:not([disabled])');
    f.dataset.busy='1';btns.forEach(b=>b.disabled=true);
    let supOk=false;
    try{
      const r=await submitOfficeSupplement(curTid,f.elements.body?.value,{attachments:supAtts});
      supOk=Boolean(r?.ok);
    }catch(err){toast(err.message||'提交失败');}
    finally{
      delete f.dataset.busy;btns.forEach(b=>b.disabled=false);
      if(!supOk&&rawSup&&original.same()){
        if(curTid)saveTaskComposerDraft(curTid,rawSup);
        const box=document.getElementById('officeComposerInput')||document.getElementById('sessionFollowupInput');
        if(box&&!box.value){
          box.value=rawSup;
          syncComposerTextareaHeight(box,{keepScrollPinned:false});
        }
      }
    }
    return;
  }
  if(f.id==='officeBriefingReplyForm'){
    if(f.dataset.busy)return;
    const tid=f.dataset.taskId||'',status=f.dataset.taskStatus||'',originLine=f.dataset.taskLine||line||defaultFallbackLine();
    const bAttBucket=typeof getComposerAttBucket==='function'?getComposerAttBucket('briefing',tid):null;
    const bAtts=bAttBucket?.items?.length?[...bAttBucket.items]:(typeof officeState!=='undefined'?(officeState.briefingAttachments||[]):[]);
    const rawText=String(f.elements.body?.value??(typeof officeState!=='undefined'?officeState.briefingReplyDraft:'')??'').trim();
    if(rawText&&tid)saveTaskComposerDraft(tid,rawText);
    const snapshot=captureSubmission(tid,'briefing');
    let sent=false;
    const bRefTaskIds=typeof getComposerTaskRefIds==='function'?getComposerTaskRefIds('briefing',tid):[];
    const mergedText=typeof appendComposerCtxToText==='function'?appendComposerCtxToText(rawText,'briefing',tid):rawText;
    const originTask=data.tasks.find(x=>x.id===tid);
    const detailTask=(typeof officeState!=='undefined'&&officeState.taskDetail?.id===tid)?officeState.taskDetail:originTask;
    const liveStatus=originTask?.status||status||detailTask?.status||'';
    const liveTask=(detailTask||originTask)?{...(detailTask||{}),...(originTask||{}),...(liveStatus?{status:liveStatus}:{})}:{status:liveStatus};
    const canEmptyResume=liveStatus!=='done'&&isTaskResumable(liveTask);
    if(!mergedText&&!bAtts.length&&!canEmptyResume){
      const waitRsn=liveTask?.reason||'';
      if(liveTask?.status==='waiting'&&waitRsn==='plan_confirm'){toast('请先在上方方案确认卡中点击「批准并执行」，或输入修订意见');return;}
      if(liveTask?.status==='waiting'&&waitRsn==='agent_question'){toast('请先回答上方提问卡，或在下方输入答复内容');return;}
      toast('请输入回复、后续指令或添加上下文');document.getElementById('officeBriefingReplyInput')?.focus();return;
    }
    const raw=mergedText||(bAtts.length?(typeof defaultAttachmentPrompt==='function'?defaultAttachmentPrompt(bAtts,'followup'):'结合附带文件与图片继续处理'):'');
    const revNow=detailTask?.revision??originTask?.revision;
    const isBriefQueueOrSteer=/^\/(?:queue|steer)(?:\s|$)/i.test(rawText);
    if(rawText&&(!bAtts.length||isBriefQueueOrSteer)&&typeof dispatchSlashCommand==='function'){
      if(await dispatchSlashCommand(rawText,{
        source:'officeBriefing',inputId:'officeBriefingReplyInput',line:originLine,
        taskId:tid,followupTaskId:(liveStatus==='done'&&originTask&&originTask.flow!=='archive')?tid:'',
        agent:detailTask?.agent||originTask?.agent||'',
        revision:revNow,sessionTitle:originTask?.title||'',
        attachments:bAtts,
      }))return;
    }else if(rawText&&typeof recordRecentSkillsFromText==='function'){
      recordRecentSkillsFromText(rawText,originLine);
    }
    const btns=f.querySelectorAll('button:not([disabled])');
    f.dataset.busy='1';btns.forEach(b=>b.disabled=true);
    try{
      if(liveStatus==='done'){
        const replyMode=(typeof officeState!=='undefined'&&officeState.briefingReplyMode)||'turbo';
        const isPlan=replyMode==='plan';
        const run=replyMode!=='review';
        const execMode=replyMode==='sandbox'?'sandbox':(replyMode==='computer_use'?'computer_use':'full');
        if(run&&originTask?.flow!=='archive'&&typeof ensureAgentReadyForAction==='function'){
          if(!ensureAgentReadyForAction('继续执行前，请先开启至少 1 个本机 Agent',()=>{$('#officeBriefingReplyForm')?.requestSubmit();}))return;
        }
        if(run&&originTask&&originTask.flow!=='archive'){
          const srcAgent=detailTask?.agent||originTask.agent||'auto';
          const cuSafeAgent=execMode==='computer_use'&&typeof isComputerUseSupported==='function'&&!isComputerUseSupported(srcAgent)?'auto':'';
          const followAgent=cuSafeAgent||srcAgent||'auto';
          const followParams=cuSafeAgent?{}:(typeof compactClientModelParams==='function'?compactClientModelParams(detailTask?.model_params??originTask.model_params):{});
          const rev=detailTask?.revision??originTask.revision;
          const res=await api('/api/task/followup',{
            id:tid,prompt:raw,exec_mode:execMode,plan_mode:isPlan,agent:followAgent,
            model_params:followParams,attachment_ids:bAtts.map(a=>a.id),
            ...(bRefTaskIds.length?{referenced_task_ids:bRefTaskIds}:{}),
            revision:rev,
          });
          sent=true;
          snapshot.commit();
          if(snapshot.peer!==composerPeer())return;
          clearWorkStreamOpen(tid);
          const [state,fresh]=await Promise.all([api('/api/state'),api('/api/task/'+tid)]);
          if(snapshot.peer!==composerPeer())return;
          data=state;
          if(officeState.briefingTaskId===tid)officeState.taskDetail=fresh;
          if(page!=='office'||typeof patchOfficeInPlace!=='function'||!patchOfficeInPlace())render();
          toast(isPlan?`第 ${res.round} 轮已进入 Plan 只读调研`:(execMode==='computer_use'?`已在当前任务继续第 ${res.round} 轮（授权操作电脑）`:`已在当前任务继续第 ${res.round} 轮追问`));
          scheduleNextRefresh();
        }else{
          const rawOrigAgent=String(detailTask?.agent||originTask?.agent||'auto').trim().toLowerCase();
          const agentParam=(rawOrigAgent&&rawOrigAgent!=='local')?rawOrigAgent:'auto';
          const followParams=typeof compactClientModelParams==='function'?compactClientModelParams(detailTask?.model_params??originTask?.model_params):{};
          const flow=isPlan?'brief':((originTask?.flow&&originTask.flow!=='archive')?'auto':'brief');
          const digest=(typeof officeState!=='undefined'&&officeState.taskDetail?.id===tid&&officeState.taskDetail.delivery?.body&&typeof extractResultDigest==='function')
            ?extractResultDigest(officeState.taskDetail.delivery.body):null;
          const refSummary=digest?.headline||originTask?.delivery_excerpt||'';
          const fullBody=originTask?`${raw}\n\n---\n延续参考任务：${originTask.title}${refSummary?`\n前序核心结论：${String(refSummary).slice(0,260)}`:''}`:raw;
          const firstLine=raw.split(/\r?\n/)[0].replace(/^[#*\-\s]+/,'').trim();
          const title=(firstLine.length>36?firstLine.slice(0,35)+'…':firstLine)||'后续跟进';
          const criteria=typeof defaultOfficeCriteria==='function'?defaultOfficeCriteria(flow):'核心结论直观清晰，注明依据与待验证事项';
          const submitted=await api(run?'/api/candidate/run':'/api/candidate',{
            line:originLine,title,body:fullBody,flow,criteria,agent:agentParam,reviewer:'auto',
            exec_mode:execMode,plan_mode:isPlan,model_params:followParams,attachments:bAtts.map(a=>a.id),
            ...(bRefTaskIds.length?{referenced_task_ids:bRefTaskIds}:{}),
            target:'',request_id:crypto.randomUUID(),
          });
          sent=true;
          snapshot.commit();
          if(snapshot.peer!==composerPeer())return;
          const updated=await api('/api/state');
          if(snapshot.peer!==composerPeer())return;
          data=updated;
          if(officeState.briefingTaskId===tid)officeState.selected={kind:run?'task':'candidate',id:submitted.id};
          render();toast(isPlan?'已进入 Plan 只读调研':(replyMode==='review'?'已加入待确认，可在 Veeco Bot 拍板':replyMode==='sandbox'?'已以离线沙盒下发给员工继续处理':'已下发给员工继续处理'));
          scheduleNextRefresh();
        }
      }else{
        if(rawText&&tid)saveTaskComposerDraft(tid,rawText);
        const supRes=await submitOfficeSupplement(tid,raw,{attachments:bAtts,ctxScope:'briefing',skipCtxAppend:true,emptyToast:'请输入回复、后续指令或添加上下文'});
        if(!supRes?.ok)return;
        scheduleNextRefresh();
      }
    }catch(err){
      toast(sent?'已发送，详情刷新失败':err.message||'发送失败');
    }
    finally{delete f.dataset.busy;btns.forEach(b=>b.disabled=false);}
    return;
  }
  if(f.id==='officeOmniForm'){
    if(typeof officeState==='undefined'||officeState.omniBusy||officeState.omniUploading)return;
    const atts=officeState.omniAttachments||[];
    const rawBody=String(f.elements.body?.value??officeState.omniDraft??'').trim();
    const mergedBody=typeof appendComposerCtxToText==='function'?appendComposerCtxToText(rawBody,'omni'):rawBody;
    if(!mergedBody&&!atts.length){document.getElementById('officeOmniDock')?.classList.add('is-focused');toast('请输入指令或添加上下文');document.getElementById('officeOmniInput')?.focus();return;}
    const targetLine=typeof activeOmniLine==='function'?activeOmniLine():(line||defaultFallbackLine());
    const chosenAgent=officeState.omniAgent||'auto';
    if(rawBody&&!atts.length&&!(typeof getComposerCtxItems==='function'&&getComposerCtxItems('omni').length)&&typeof dispatchSlashCommand==='function'){
      if(await dispatchSlashCommand(rawBody,{
        source:'officeOmni',inputId:'officeOmniInput',line:targetLine,
        agent:chosenAgent==='local'?'auto':chosenAgent,
      }))return;
    }else if(rawBody&&typeof recordRecentSkillsFromText==='function'){
      recordRecentSkillsFromText(rawBody,targetLine);
    }
    const omniRefTaskIds=typeof getComposerTaskRefIds==='function'?getComposerTaskRefIds('omni'):[];
    const omniFirstRef=typeof getComposerCtxItems==='function'?getComposerCtxItems('omni').find(x=>x&&x.kind==='task_ref'&&x.taskId):null;
    const body=mergedBody||(typeof defaultAttachmentPrompt==='function'?defaultAttachmentPrompt(atts,'analyze'):'分析所附文件与图片内容并给出结论');
    const titleSrc=rawBody||(omniFirstRef?`结合「${omniFirstRef.title||omniFirstRef.tag}」继续推进`:body);
    const firstLine=titleSrc.split(/\r?\n/)[0].replace(/^[#*\-\s]+/,'').trim();
    const title=(firstLine.length>36?firstLine.slice(0,35)+'…':firstLine)||'办公室快捷指令';
    const mode=officeState.omniMode||'turbo';
    const isPlan=mode==='plan'&&chosenAgent!=='local';
    const flow=chosenAgent==='local'?'archive':(isPlan?'brief':'auto');
    const agent=chosenAgent==='local'?'auto':chosenAgent;
    const env=officeState.omniEnv||'local';
    const execMode=mode==='sandbox'?'sandbox':((env==='computer_use'||mode==='computer_use')&&!isPlan?'computer_use':'full');
    const run=mode!=='review';
    if(run&&flow!=='archive'&&typeof ensureAgentReadyForAction==='function'){
      if(!ensureAgentReadyForAction('向工位派发任务前，请先开启至少 1 个本机 Agent',()=>{$('#officeOmniForm')?.requestSubmit();}))return;
    }
    const criteria=flow==='archive'?'内容与原始输入完全一致':'';
    officeState.omniBusy=true;render();
    try{
      const reqId=officeState.omniDraftKey||crypto.randomUUID();
      const submitted=await api(run?'/api/candidate/run':'/api/candidate',{
        line:targetLine,title,body,flow,criteria,agent,
        exec_mode:execMode,plan_mode:isPlan,model_params:typeof compactClientModelParams==='function'?compactClientModelParams(officeState.omniParams):{},
        attachments:atts.map(a=>a.id),
        ...(omniRefTaskIds.length?{referenced_task_ids:omniRefTaskIds}:{}),
        target:'',request_id:reqId,
      });
      officeState.omniDraft='';
      officeState.omniAttachments=[];
      if(typeof clearComposerCtxItems==='function')clearComposerCtxItems('omni');
      officeState.omniDraftKey=crypto.randomUUID();
      data=await api('/api/state');
      const omniProjDef=getProjectDefaultExec(targetLine);
      if(omniProjDef&&isExecAgentSelectable(omniProjDef.agent)){
        officeState.omniAgent=omniProjDef.agent;
        officeState.omniParams={...omniProjDef.params};
      }
      officeState.selected={kind:run?'task':'candidate',id:submitted.id};
      if(submitted.merged||isPlan){
        officeState.briefingTaskId=submitted.id;
        officeState.taskDetail=null;
      }
      if(typeof isFloatInspector==='function'&&isFloatInspector())officeState.floatDrawerOpen=false;
      render();
      toast(isPlan?'已进入 Plan 只读规划，方案就绪后将弹出确认表单':(mode==='review'?'已收集到 CEO 待审批清单':execMode==='computer_use'?'已授权本机操作派工 · 仅分配支持电脑操控的员工':mode==='sandbox'?'已派工（离线沙盒）· 点击高亮工位查看进展':'已直接派工 · 员工正在前往工位'));
      scheduleNextRefresh();
    }catch(err){toast(err.message||'下发失败');}
    finally{officeState.omniBusy=false;render();}
    return;
  }
  if(f.id==='ceoDispatchForm'){
    if(f.dataset.busy)return;
    const d=Object.fromEntries(new FormData(f));
    const rawBody=String(d.body||'').trim();
    if(!rawBody){toast('请输入要收集整理并下发的事项');f.elements.body?.focus();return;}
    const targetLine=d.line||line||defaultFallbackLine();
    const run=e.submitter?.value!=='draft';
    if(run&&typeof dispatchSlashCommand==='function'){
      if(await dispatchSlashCommand(rawBody,{
        source:'ceoDispatch',inputId:'ceoDispatchInput',line:targetLine,
        agent:(d.agent||'auto'),
      }))return;
    }else if(typeof recordRecentSkillsFromText==='function'){
      recordRecentSkillsFromText(rawBody,targetLine);
    }
    const firstLine=rawBody.split(/\r?\n/)[0].replace(/^[#*\-\s]+/,'').trim();
    const title=(d.title||'').trim()||(firstLine.length>36?firstLine.slice(0,35)+'…':firstLine)||'CEO 交办事项';
    const flow=d.flow||'auto';
    const criteria=(d.criteria||'').trim()||(flow==='archive'?'内容与原始输入完全一致':'');
    if(run&&flow!=='archive'&&typeof ensureAgentReadyForAction==='function'){
      if(!ensureAgentReadyForAction('拍板下发到工位前，请先开启至少 1 个本机 Agent',()=>{$('#ceoDispatchForm')?.requestSubmit();}))return;
    }
    const btns=f.querySelectorAll('button:not([disabled])');
    f.dataset.busy='1';btns.forEach(b=>b.disabled=true);
    try{
      const reqId=typeof officeState!=='undefined'&&officeState.ceoDraftKey?officeState.ceoDraftKey:crypto.randomUUID();
      const submitted=await api(run?'/api/candidate/run':'/api/candidate',{
        line:targetLine,title,body:rawBody,flow,criteria,
        agent:flow==='archive'?'auto':(d.agent||'auto'),
        reviewer:flow==='archive'?'auto':(d.reviewer||'auto'),
        target:'',request_id:reqId,
      });
      if(typeof officeState!=='undefined')officeState.ceoDraftKey=crypto.randomUUID();
      const box=document.getElementById('ceoDispatchInput');
      if(box){box.value='';syncComposerTextareaHeight(box,{keepScrollPinned:false});}
      data=await api('/api/state');
      if(typeof selectOfficeItem==='function')selectOfficeItem(run?'task':'candidate',submitted.id);
      else render();
      toast(run?'CEO 已拍板并下发到工位':'已收集整理到 CEO 待拍板清单');
    }catch(err){toast(err.message||'提交失败');}
    finally{delete f.dataset.busy;btns.forEach(b=>b.disabled=false);}
    return;
  }
  if(f.id==='todoDispatchForm'){
    if(f.dataset.busy)return;
    const d=Object.fromEntries(new FormData(f));
    const rawBody=String(d.body||'').trim();
    if(!rawBody){toast('请输入现在要交办或待拍板的事项');f.elements.body?.focus();return;}
    const targetLine=d.line||line||defaultFallbackLine();
    const chosenAgent=d.agent||'auto';
    const run=e.submitter?.value!=='draft';
    if(run&&typeof dispatchSlashCommand==='function'){
      if(await dispatchSlashCommand(rawBody,{
        source:'todoDispatch',inputId:'todoDispatchInput',line:targetLine,
        agent:chosenAgent,
      }))return;
    }else if(typeof recordRecentSkillsFromText==='function'){
      recordRecentSkillsFromText(rawBody,targetLine);
    }
    const firstLine=rawBody.split(/\r?\n/)[0].replace(/^[#*\-\s]+/,'').trim();
    const title=(firstLine.length>36?firstLine.slice(0,35)+'…':firstLine)||'待办交办';
    if(run&&typeof ensureAgentReadyForAction==='function'){
      if(!ensureAgentReadyForAction('立即派工前，请先开启至少 1 个本机 Agent',()=>{$('#todoDispatchForm')?.requestSubmit();}))return;
    }
    const btns=f.querySelectorAll('button:not([disabled])');
    f.dataset.busy='1';btns.forEach(b=>b.disabled=true);
    try{
      await api(run?'/api/candidate/run':'/api/candidate',{
        line:targetLine,title,body:rawBody,flow:'auto',criteria:'',
        agent:chosenAgent,target:'',request_id:crypto.randomUUID(),
      });
      const box=document.getElementById('todoDispatchInput');
      if(box){box.value='';syncComposerTextareaHeight(box,{keepScrollPinned:false});}
      data=await api('/api/state');
      if(!run&&!['all','candidates'].includes(tab))tab='all';
      render();
      toast(run?'已立即派工给 Agent':'已加入待拍板清单');
      scheduleNextRefresh();
    }catch(err){toast(err.message||'提交失败');}
    finally{delete f.dataset.busy;btns.forEach(b=>b.disabled=false);}
    return;
  }
  if(f.id==='stationQuickForm'){
    if(f.dataset.busy)return;
    const d=Object.fromEntries(new FormData(f));
    const rawBody=String(d.body||'').trim();
    if(!rawBody){toast('请输入要派发到此工位的任务内容');f.elements.body?.focus();return;}
    const targetLine=line||defaultFallbackLine();
    if(typeof dispatchSlashCommand==='function'){
      if(await dispatchSlashCommand(rawBody,{
        source:'stationQuick',inputId:'stationQuickInput',line:targetLine,
        agent:(d.agent||'auto'),
      }))return;
    }
    const firstLine=rawBody.split(/\r?\n/)[0].replace(/^[#*\-\s]+/,'').trim();
    const title=(firstLine.length>36?firstLine.slice(0,35)+'…':firstLine)||'工位直派任务';
    const flow=d.flow||'auto';
    const agent=flow==='archive'?'auto':(d.agent||'auto');
    const criteria=flow==='archive'?'内容与原始输入完全一致':'';
    const slotIdx=Number(f.dataset.slotIdx);
    if(flow!=='archive'&&typeof ensureAgentReadyForAction==='function'){
      if(!ensureAgentReadyForAction('派发工位任务前，请先开启至少 1 个本机 Agent',()=>{$('#stationQuickForm')?.requestSubmit();}))return;
    }
    const btns=f.querySelectorAll('button:not([disabled])');
    f.dataset.busy='1';btns.forEach(b=>b.disabled=true);
    try{
      const submitted=await api('/api/candidate/run',{
        line:targetLine,title,body:rawBody,flow,criteria,agent,
        target:'',request_id:crypto.randomUUID(),
      });
      if(typeof officeState!=='undefined'&&Number.isInteger(slotIdx)&&slotIdx>=0&&submitted?.id){
        officeState.seatMap=officeState.seatMap||{};
        officeState.seatMap[submitted.id]={slotIdx,engine:'',badgeNum:0,variant:0};
        if(typeof saveOfficeSeatMap==='function')saveOfficeSeatMap();
      }
      const box=document.getElementById('stationQuickInput');
      if(box){box.value='';syncComposerTextareaHeight(box,{keepScrollPinned:false});}
      data=await api('/api/state');
      if(typeof selectOfficeItem==='function')selectOfficeItem('task',submitted.id);
      else render();
      toast('✓ 已确认并直接派入当前工位');
      scheduleNextRefresh();
    }catch(err){toast(err.message||'派工失败');}
    finally{delete f.dataset.busy;btns.forEach(b=>b.disabled=false);}
    return;
  }
  if(f.id==='ceoAgenticChannelForm'){
    e.preventDefault();
    if(f.dataset.busy)return;
    const message=String(f.elements.message?.value||'').trim();
    if(!message){toast('请先输入通道或目标配置需求');return;}
    const btns=f.querySelectorAll('button');
    f.dataset.busy='1';btns.forEach(b=>b.disabled=true);
    try{
      const targetLine=String(f.elements.line?.value||line||defaultFallbackLine());
      const res=await api('/api/ceo/channel-plan',{message,line:targetLine});
      if(typeof officeState!=='undefined'){
        officeState.ceoChannelPlan=res;
        officeState.feishuAuth=res.feishu_auth||officeState.feishuAuth;
        officeState.ceoChannelDraft=message;
      }
      render();
      toast('已生成配置确认卡，请核对后点击确认生效');
    }catch(err){toast(err.message||'解析配置失败');}
    finally{delete f.dataset.busy;btns.forEach(b=>b.disabled=false);}
    return;
  }
  if(f.id==='ceoFeishuAppForm'){
    e.preventDefault();
    if(f.dataset.busy)return;
    const app_id=String(f.elements.app_id?.value||'').trim();
    const app_secret=String(f.elements.app_secret?.value||'').trim();
    const verify=Boolean(f.elements.verify?.checked);
    const btns=f.querySelectorAll('button');
    f.dataset.busy='1';btns.forEach(b=>b.disabled=true);
    try{
      const res=await api('/api/im/feishu/auth',{mode:'app_credentials',app_id,app_secret,verify});
      const msg=res.ok?(res.message||'已在本机 0600 隔离保存飞书凭证'):(res.error||'凭证校验失败');
      if(typeof officeState!=='undefined'){
        if(res.status){
          officeState.feishuAuth=res.status;
          officeState.feishuAuthCheckedAt=Date.now();
        }
        if(res.ok)officeState.feishuAppOpen=false;
        officeState.feishuFeedback={ok:Boolean(res.ok),message:msg,at:Date.now()};
      }
      toast(res.ok?('✓ '+msg):msg);
      render();
    }catch(err){
      const msg=err?.message||'保存飞书凭证失败';
      if(typeof officeState!=='undefined'){
        officeState.feishuFeedback={ok:false,message:msg,at:Date.now()};
      }
      toast(msg);
      render();
    }
    finally{delete f.dataset.busy;btns.forEach(b=>b.disabled=false);}
    return;
  }
  if(f.id==='ceoGoalForm'){
    e.preventDefault();
    if(f.dataset.busy)return;
    const title=String(f.elements.title?.value||'').trim();
    const metric=String(f.elements.metric?.value||'').trim()||title;
    if(!title){toast('请输入目标名称');return;}
    const btns=f.querySelectorAll('button');
    f.dataset.busy='1';btns.forEach(b=>b.disabled=true);
    try{
      const targetLine=String(f.elements.line?.value||line||defaultFallbackLine());
      await api('/api/goal',{line:targetLine,title,metric});
      data=await api('/api/state');
      if(f.elements.title)f.elements.title.value='';
      if(f.elements.metric)f.elements.metric.value='';
      render();
      toast('✓ 已发起专项');
      scheduleNextRefresh();
    }catch(err){toast(err.message||'发起专项失败');}
    finally{delete f.dataset.busy;btns.forEach(b=>b.disabled=false);}
    return;
  }
  if(f.dataset.busy)return;
  const d=Object.fromEntries(new FormData(f));
  const buttons=f.querySelectorAll('button:not([disabled])');
  f.dataset.busy='1';buttons.forEach(b=>b.disabled=true);
  try{
    if(f.id==='feedbackform'){await api('/api/feedback',{...d,id:editingTask.id,version:editingTask.feedback?.version||0});data=await api('/api/state');if(page==='session'){const fresh=await api('/api/task/'+editingTask.id);editingTask=fresh;sessionTaskDetail=fresh;close();render();}else if(page==='office'){const fresh=await api('/api/task/'+editingTask.id);editingTask=fresh;if(typeof officeState!=='undefined')officeState.taskDetail=fresh;close();render();}else{await showTask(editingTask.id);}toast('已保存使用反馈');return;}
    if(f.id==='pair'){await pair(d.code);return;}
    if(['priorityform','materialform','referenceform','waitform'].includes(f.id)){
      if(f.id==='waitform')d.wake=d.date?Math.floor(new Date(d.date).getTime()/1000):0;
      await taskAction(f.id.replace('form',''),d);return;
    }
    if(f.id==='assignform'){
      d.title=d.title?.trim()||f.elements.title.placeholder;
      d.criteria=d.criteria?.trim()||f.elements.criteria.placeholder;
      const run=e.submitter?.value==='run';
      const stayOffice=page==='office';
      const stayBot=page==='bot'||page==='today';
      const assignBotOwner=(stayBot&&typeof botState!=='undefined')?(String(botState.activeBotId||'master').trim()||'master'):'';
      const payloadWithOwner=assignBotOwner?{...d,owner_bot_id:assignBotOwner}:d;
      if(run&&d.flow!=='archive'&&typeof ensureAgentReadyForAction==='function'){
        const runPayload={...payloadWithOwner,request_id:draftKey};
        if(!ensureAgentReadyForAction('立即派工前，请先开启至少 1 个本机 Agent',async()=>{
          const submitted=await api('/api/candidate/run',runPayload);
          sessionStorage.removeItem('candidateDraft');leaveDetail();canvasTask=null;line=runPayload.line;
          data=await api('/api/state');
          if(stayOffice&&typeof selectOfficeItem==='function'){selectOfficeItem('task',submitted.id);toast('已确认派工');return;}
          if(stayBot||page==='bot'||page==='today'){render();if(typeof loadBotWorkspace==='function')loadBotWorkspace(true,{keepSelection:true,quiet:true});toast('已确认派工');return;}
          await openSession('task',submitted.id,{traceReason:'assignForm'});toast('已确认派工');
        }))return;
      }
      const submitted=await api(run?'/api/candidate/run':'/api/candidate',{...payloadWithOwner,request_id:draftKey});
      sessionStorage.removeItem('candidateDraft');leaveDetail();canvasTask=null;line=d.line;
      if(stayOffice&&typeof selectOfficeItem==='function'){close();data=await api('/api/state');selectOfficeItem(run?'task':'candidate',submitted.id);toast(run?'已确认派工':'已加入待确认');return;}
      if(stayBot||page==='bot'||page==='today'){close();data=await api('/api/state');render();if(typeof loadBotWorkspace==='function')loadBotWorkspace(true,{keepSelection:true,quiet:true});toast(run?'已确认派工':'已加入待确认');return;}
      if(run){close();data=await api('/api/state');await openSession('task',submitted.id,{traceReason:'assignForm'});toast('已确认派工');return;}
      page='agent';await ensureActiveThread(true,false);if(!activeThread)activeThread=makeDraftThread(line);toast('已加入待确认');
    }else if(f.id==='schedform'){
      const isEdit=Boolean(f.dataset.key);
      const payload={
        ...d,
        id:f.dataset.key||'',
        version:isEdit?Number(f.dataset.version||0):undefined,
        request_id:f.dataset.request||crypto.randomUUID(),
        session_kind:f.dataset.sessionKind||'',
        session_id:f.dataset.sessionId||'',
      };
      const saved=await api('/api/schedule/'+(isEdit?'edit':'create'),payload);
      data=await api('/api/state');
      const inGoalDetail=Boolean(typeof botState!=='undefined'&&botState.rightMode==='goal'&&(page==='bot'||page==='today'));
      const stayInSession=Boolean(f.dataset.fromSession==='1'&&(page==='session'||page==='agent'||inGoalDetail));
      close();
      if(stayInSession){
        render();
        if(inGoalDetail&&typeof loadBotGoalDetail==='function'&&typeof botGoalsState!=='undefined'&&botGoalsState.activeGoalId){
          loadBotGoalDetail(botGoalsState.activeGoalId,{silent:true});
        }
      }else{
        selectedScheduleId=saved.id||f.dataset.key||selectedScheduleId;
        leaveDetail();
        page='schedules';
        render();
      }
      toast(isEdit?'定时任务已更新':'定时任务已创建');
      return;
    }else if(f.id==='kbform'){await api('/api/knowledge/add',{...d,writable:d.access==='append'});line=d.line;}
    else if(f.id==='queueeditform'){
      const meta=JSON.parse(modal.dataset.queueTarget||'{}');
      await api('/api/task/queue/edit',{id:meta.id,msg_id:meta.msg_id,text:d.text});
      data=await api('/api/state');
      const fresh=await api('/api/task/'+meta.id);
      if(sessionTarget?.id===meta.id)sessionTaskDetail=fresh;
      if(typeof officeState!=='undefined'&&officeState.taskDetail?.id===meta.id)officeState.taskDetail=fresh;
      if(editingTask?.id===meta.id)editingTask=fresh;
      close();render();
      toast('已更新排队指令');
      return;
    }
    else if(f.id==='usagepricingform'){
      const mKey=String(d.model||'').trim();
      await api('/api/usage/pricing',{overrides:{[mKey]:{input:Number(d.input||0),output:Number(d.output||0),cache_read:Number(d.cache_read||0)}}});
      usageViewState.data=null;
      if(isUsageViewVisible()&&typeof loadUsageSummary==='function')loadUsageSummary(usageViewState.days,usageViewState.line);
      toast('已保存模型费率覆盖');
    }
    else if(f.id==='tabgrantform'){
      const gr=await api('/api/tab-bridge/grant',d);
      toast(`已签发单标签授权：${gr.origin} (token: ${String(gr.token||'').slice(0,8)}…)`);
    }
    else if(f.id==='sshnodeform'){
      await api('/api/ssh/nodes/save',{...d,port:Number(d.port||22)});
      toast('已添加远程 SSH 节点');
    }
    else if(f.id==='relaytunnelform'){
      const nextUrl=String(d.relay_base_url||'').trim();
      const payload={enabled:d.enabled==='1'};
      if(d.region && d.region!=='custom')payload.region=d.region;
      else if('relay_base_url' in d){
        if(d.region==='custom'&&!nextUrl)throw new Error(appUiText('请填写自托管地址'));
        payload.relay_base_url=nextUrl;
      }
      await api('/api/mobile/relay',payload);
      toast(appUiText('已更新 Veeco 云中继设置'));
      setTimeout(()=>openConnectMobileModal().catch(()=>{}),120);
    }
    else if(f.id==='relaycfgform'){
      await api('/api/remote/relay',{...d,enabled:d.enabled==='1'});
      toast('已保存移动推送与中继设置');
    }
    else if(['skillcreateform','skilleditform','skillbatchsyncform','skillmigrateform'].includes(f.id)){
      if(typeof handleSkillsFormSubmit==='function'&&await handleSkillsFormSubmit(f))return;
    }
    else if(f.id==='weeklyform'){await api('/api/im/weekly',d);line=d.line;page='today';tab='candidates';toast('已绑定，正在收集本周材料');}
    else if(f.id==='imform'){await api('/api/source',{...d,kind:'lark-poll'});line=d.line;}
    else if(f.id==='renameform'){
      const kind=String(f.dataset.kind||'').trim();
      const id=String(f.dataset.id||'').trim();
      const title=String(d.title||'').trim();
      if(!title){toast('请输入新名称');f.elements.title?.focus();return;}
      if(kind==='bot'){
        const res=await api(`/api/bot/group/members/${encodeURIComponent(id)}`,{name:title},{method:'PATCH'});
        if(res.bot_group&&botState.workspace)botState.workspace.bot_group=res.bot_group;
        close();render();
        document.querySelector('.bot-tb-pill')?.focus({preventScroll:true});
        toast('已重命名为：'+(res.member?.name||title));
        loadBotWorkspace(true);
        return;
      }
      const res=await api('/api/item/rename',{kind,id,title});
      data=res.state;
      if(kind==='line')ctxLineDetailCache.delete(id);
      if(kind==='thread'&&activeThread?.id===id)activeThread={...activeThread,title:res.title||title};
      if(sessionTaskDetail?.id===id)sessionTaskDetail={...sessionTaskDetail,title:res.title||title};
      if(editingTask?.id===id)editingTask={...editingTask,title:res.title||title};
      if(typeof officeState!=='undefined'&&officeState.taskDetail?.id===id)officeState.taskDetail={...officeState.taskDetail,title:res.title||title};
      close();render();
      toast('已重命名为：'+(res.title||title));
      return;
    }
    else if(f.id==='editform'){
      await api('/api/candidate/edit',{...d,id:f.dataset.key,version:Number(f.dataset.version)});
      close();await refresh();
      if((page==='bot'||page==='today')&&typeof loadBotWorkspace==='function')loadBotWorkspace(true,{keepSelection:true,quiet:true});
      return;
    }
    else if(f.id==='lineform'){
      const autoDocs=Boolean(f.elements.auto_docs?.checked);
      const rawDefAgent=String(lineModalState.defaultAgent||'').trim().toLowerCase();
      const cleanDefAgent=(rawDefAgent&&rawDefAgent!=='none')?rawDefAgent:'';
      const cleanDefParams=(cleanDefAgent&&typeof compactClientModelParams==='function')
        ?compactClientModelParams(lineModalState.defaultModelParams)
        :{};
      const payload={
        name:String(d.name||'').trim(),
        root_path:String(d.root_path||'').trim(),
        git_mode:String(d.git_mode||'direct').trim()||'direct',
        instructions:String(d.instructions||'').trim(),
        routing_brief:String(d.routing_brief||'').trim(),
        auto_docs:autoDocs,
        default_agent:cleanDefAgent,
        default_model_params:cleanDefParams,
      };
      if(d.default_flow!==undefined)payload.default_flow=String(d.default_flow||'').trim();
      const isEdit=Boolean(f.dataset.lineId);
      let savedLineId='';
      if(isEdit){
        savedLineId=f.dataset.lineId;
        await api('/api/line/context',{...payload,line:savedLineId});
        ctxLineDetailCache.delete(savedLineId);
        line=savedLineId;
        toast('✓ 已保存项目设置');
      }else{
        if(!payload.name&&!payload.root_path){
          const nameInput=f.elements.name;
          if(nameInput){nameInput.focus();}
          throw Error('请填写项目名称或绑定本地目录');
        }
        const created=await api('/api/line',payload);
        savedLineId=created.id;
        line=created.id;
        if(typeof officeState!=='undefined'){
          officeState.omniLine=created.id;
        }
      }
      close();await refresh();
      const botSync=typeof syncBotAfterLineMutation==='function'
        ?syncBotAfterLineMutation({createdLineId:isEdit?'':savedLineId})
        :{switched:false,boundLocked:false};
      if(!isEdit){
        toast(botSync?.boundLocked
          ?'✓ 已创建项目 · 当前 Bot 仅显示绑定项目，切到「全部 Bot」或主 Bot 可查看'
          :'✓ 已创建项目');
      }
      if(savedLineId){
        const savedDef=getProjectDefaultExec(savedLineId);
        if(activeThread?.isDraft&&(activeThread.line||'')===savedLineId&&!activeThread._modelTouched){
          activeThread=makeDraftThread(savedLineId,activeThread.model,{
            execMode:activeThread.execMode,
            execEnv:activeThread.execEnv,
            draftText:activeThread.draftText,
            ignoreSavedDraft:!String(activeThread.draftText||'').trim(),
          });
        }
        if(typeof officeState!=='undefined'){
          const curOmniLine=typeof selectedOmniLine==='function'?selectedOmniLine():(officeState.omniLine||line||'');
          if(curOmniLine===savedLineId&&savedDef&&isExecAgentSelectable(savedDef.agent)){
            officeState.omniAgent=savedDef.agent;
            officeState.omniParams={...savedDef.params};
          }
        }
        render();
      }
      return;
    }
    else if(f.id==='goalform'){await api('/api/goal',d);line=d.line;}
    else if(f.id==='sourceform'){const s=await api('/api/source',d);show('来源已创建',hint('来源 ID')+'<pre>'+esc(s.id)+'</pre>'+hint('接收路径与一次性显示的 Bearer 令牌')+'<pre>/in/'+esc(s.id)+'\n'+esc(s.token)+'</pre>'+hint('只授予该来源提交数据的权限。主动轮询按接入说明配置账号。'));return;}
    close();await refresh();
  }catch(err){fail(err);}finally{delete f.dataset.busy;buttons.forEach(b=>b.disabled=false);}
});
const _refBtn=$('#refresh');if(_refBtn)_refBtn.onclick=()=>refresh();
(async()=>{
  const params=new URLSearchParams(location.hash.slice(1));
  const desktop=params.get('desktop');
  const code=desktop||params.get('pair');
  if(!code){
    let initialState=null;
    if(onMacLoopback){
      try{initialState=await fetchAppState({lite:false,useEtag:false});}
      catch(e){if(e.status===401){try{await api('/api/desktop/session',{});}catch{login();return;}}}
    }
    await refresh(false,initialState?{preloadedState:initialState}:{});
    try{
      const qsp=new URLSearchParams(location.search||'');
      const hsp=new URLSearchParams((location.hash||'').replace(/^#/,''));
      const wantDebug=qsp.get('debug')==='1'||qsp.get('page')==='debug'||location.hash==='#debug'||hsp.get('page')==='debug';
      if(wantDebug&&typeof openDebugPanel==='function'){
        openDebugPanel(qsp.get('task')||hsp.get('task')||'');
      }
    }catch{}
    setTimeout(()=>{if(typeof loadSkills==='function')loadSkills(false);},120);
    maybeBootstrapProgressiveOnboarding();
    return;
  }
  history.replaceState({},'',location.pathname);
  try{
    if(desktop){
      try{
        const pre=await fetchAppState({lite:false,useEtag:false});
        await refresh(false,pre?{preloadedState:pre}:{});
        setTimeout(()=>{if(typeof loadSkills==='function')loadSkills(false);},120);
        maybeBootstrapProgressiveOnboarding();
        return;
      }catch(e){if(e.status!==401)throw e;}
    }
    await pair(code);
    setTimeout(()=>{if(typeof loadSkills==='function')loadSkills(false);},120);
    maybeBootstrapProgressiveOnboarding();
  }catch(e){login();fail(e);}
})();
let _progressiveObBootstrapBusy=false;
async function maybeBootstrapProgressiveOnboarding(){
  if(_progressiveObBootstrapBusy||!data?.onboarding)return;
  const ob=data.onboarding;
  const prov=data.providers||{};
  if(ob.completed||ob.dismissed)return;
  if(!ob.cli_bootstrapped&&!prov.any_ai_ready){
    _progressiveObBootstrapBusy=true;
    try{
      const res=await api('/api/onboarding',{auto_bootstrap:true,probe_local_models:true});
      if(res?.state)data=res.state;
      else if(res?.onboarding)data.onboarding=res.onboarding;
      if(Array.isArray(res?.local_models)){
        if(typeof botState!=='undefined'&&botState.ob){
          botState.ob.localModels=res.local_models;
          botState.ob.localProbed=true;
        }
        if(typeof onboardingUi!=='undefined'){
          const prev=onboardingUi.scanResult&&typeof onboardingUi.scanResult==='object'?onboardingUi.scanResult:{agents:[],env_hints:[]};
          onboardingUi.scanResult={...prev,local_models:res.local_models};
          onboardingUi.localModelsScanned=true;
        }
      }
      render({quietPoll:true});
    }catch{}finally{_progressiveObBootstrapBusy=false;}
    return;
  }
  if(!prov.any_ai_ready&&typeof botState!=='undefined'&&botState.ob&&!botState.ob.localProbed){
    _progressiveObBootstrapBusy=true;
    try{
      const res=await api('/api/providers/agents/custom',{action:'scan_local_models'});
      const list=Array.isArray(res?.local_models)?res.local_models:[];
      botState.ob.localModels=list;
      botState.ob.localProbed=true;
      if(typeof onboardingUi!=='undefined'){
        const prev=onboardingUi.scanResult&&typeof onboardingUi.scanResult==='object'?onboardingUi.scanResult:{agents:[],env_hints:[]};
        onboardingUi.scanResult={...prev,local_models:list};
        onboardingUi.localModelsScanned=true;
      }
      render({quietPoll:true});
    }catch{}finally{_progressiveObBootstrapBusy=false;}
  }
}
function fmtLiveDur(sec){
  const s=Math.max(0,Math.round(sec));
  return s<60?s+'s':Math.floor(s/60)+'m '+String(s%60).padStart(2,'0')+'s';
}
function updateLiveClocks(){
  if(document.hidden||document.documentElement.classList.contains('is-win-bg'))return;
  if(!data?.tasks?.some(t=>!t.archived_at&&['queued','running','waiting','publishing'].includes(t.status)))return;
  const nowS=Math.floor(Date.now()/1000);
  for(const el of document.querySelectorAll('[data-live-elapsed]')){
    const ts=Number(el.dataset.liveElapsed||0);
    if(ts>0){
      const nextTxt=el.dataset.compact==='1'?fmtLiveDur(nowS-ts):('已进行 '+fmtLiveDur(nowS-ts));
      if(el.textContent!==nextTxt)el.textContent=nextTxt;
    }
  }
  for(const el of document.querySelectorAll('[data-live-wake]')){
    const wake=Number(el.dataset.liveWake||0);
    const nextTxt=el.dataset.compact==='1'
      ?(wake>nowS?(fmtLiveDur(wake-nowS)+' 后重试'):'即将重试…')
      :(wake>nowS?('将在 '+fmtLiveDur(wake-nowS)+' 后重试'):'即将自动重试…');
    if(el.textContent!==nextTxt)el.textContent=nextTxt;
  }
}
setInterval(updateLiveClocks,1000);
document.addEventListener('click',e=>{
  const btn=e.target.closest?.('[data-work-toggle]');
  if(!btn)return;
  const wrap=btn.closest('.cf-work-stream');
  const details=wrap?.querySelector('details.cf-work-details');
  if(!details)return;
  details.open=!details.open;
  const wid=details.dataset.workId;
  if(wid&&typeof openWorkStreams!=='undefined'){
    if(details.open)openWorkStreams.add(wid);
    else openWorkStreams.delete(wid);
  }
  syncTurnRailForElement(details);
});
document.addEventListener('change',async e=>{
  const sel=e.target;
  if(sel?.id==='todoScopeLine'){
    todayLineFilter=String(sel.value||'');
    render();
    return;
  }
  if(sel?.id==='agentEnv'){
    const val=String(sel.value||'local');
    if(val==='__browser_pool__'){
      sel.value=activeThread?.execEnv||'local';
      if(typeof syncApPickerButton==='function')syncApPickerButton(sel);
      if(typeof openBrowserLiveModal==='function')await openBrowserLiveModal('antigravity');
      return;
    }
    const isBotPage=(page==='bot'||page==='today')&&typeof botState!=='undefined';
    if(isBotPage&&botState.thread)activeThread=botState.thread;
    if(!activeThread)activeThread=makeDraftThread(isBotPage?(botState.dispatchLine||''):line);
    const nextMode=(val==='computer_use'&&activeThread.execMode==='sandbox')?'turbo':activeThread.execMode;
    activeThread={...activeThread,execEnv:val,execMode:nextMode};
    if(isBotPage)botState.thread=activeThread;
    if(activeThread.isDraft)saveNewChatDraft(activeThread.line||'',{execEnv:val,execMode:nextMode});
    render();
    return;
  }
  if(sel?.id==='agentLine'){
    const nextLine=String(sel.value||'');
    if(nextLine==='__new_project__'){
      sel.value=(page==='bot'||page==='today')?(botState?.dispatchLine||''):(activeThread?.line??line??'');
      if(typeof syncApPickerButton==='function')syncApPickerButton(sel);
      openLineModal(null);
      return;
    }
    if((page==='bot'||page==='today')&&typeof botState!=='undefined'){
      botState.dispatchLine=nextLine;
      render();
      return;
    }
    const prevLine=activeThread?.isDraft?(activeThread.line||''):(line||'');
    const curInputText=activeThread?.isDraft?String(document.getElementById('agentInput')?.value??activeThread.draftText??''):'';
    if(activeThread?.isDraft)flushActiveNewChatDraft();
    line=nextLine;
    if(activeThread?.isDraft){
      const prevExecAgent=activeThread.execAgent||'';
      const prevExecParams=activeThread.execParams||null;
      const prevDraftScope='draft:'+_draftLineKey(prevLine);
      const nextDraftScope='draft:'+_draftLineKey(nextLine);
      const targetSaved=readNewChatDraft(nextLine);
      const targetHasAtts=typeof getComposerAttBucket==='function'&&(getComposerAttBucket('agent',nextDraftScope).items?.length>0);
      const targetHasCtx=typeof getComposerCtxItems==='function'&&(getComposerCtxItems('agent',nextDraftScope).length>0);
      const keepTyped=Boolean(curInputText.trim()&&!targetSaved.text.trim());
      if(keepTyped){
        clearNewChatDraftText(prevLine);
        saveNewChatDraft(nextLine,{text:curInputText});
        const oldInp=document.getElementById('agentInput');
        if(oldInp&&oldInp.dataset)oldInp.dataset.draftScope=nextDraftScope;
      }
      if(!targetSaved.text.trim()&&!targetHasAtts&&!targetHasCtx&&typeof moveComposerDraftScope==='function'){
        moveComposerDraftScope(prevDraftScope,nextDraftScope,nextLine);
      }
      const preserveModel=Boolean(activeThread._modelTouched);
      const targetProjDef=getProjectDefaultExec(nextLine);
      activeThread=makeDraftThread(nextLine,activeThread.model,{
        ...(preserveModel?{execAgent:activeThread.execAgent,execParams:activeThread.execParams,_modelTouched:true}:{}),
        execMode:activeThread.execMode,
        execEnv:activeThread.execEnv,
        ...(keepTyped?{draftText:curInputText}:{}),
      });
      if(preserveModel&&activeThread.execAgent){
        saveNewChatDraft(nextLine,{execAgent:activeThread.execAgent,execParams:activeThread.execParams});
        if(!targetProjDef){
          recordLastExecSelection(nextLine,activeThread.execAgent,activeThread.execParams);
        }else if(!isSameExecConfig(activeThread.execAgent,activeThread.execParams,targetProjDef.agent,targetProjDef.params)){
          const defLbl=typeof formatExecCascadeTrigger==='function'
            ?formatExecCascadeTrigger(targetProjDef.agent,targetProjDef.params,{compact:true}).label
            :targetProjDef.agent;
          toast(`已保留本次所选模型（${targetProjDef.lineName} 默认：${defLbl}）`);
        }
      }else if(targetProjDef&&isExecAgentSelectable(targetProjDef.agent)&&!isSameExecConfig(prevExecAgent,prevExecParams,activeThread.execAgent,activeThread.execParams)){
        const defLbl=typeof formatExecCascadeTrigger==='function'
          ?formatExecCascadeTrigger(targetProjDef.agent,targetProjDef.params,{compact:true}).label
          :targetProjDef.agent;
        toast(`已切至「${targetProjDef.lineName}」默认模型：${defLbl}`);
      }
      render();
    }else{
      await command('org',nextLine);
    }
    return;
  }
  if(sel?.id==='agentGitMode'){
    const targetLineId=activeThread?.line||line||'';
    const activeObj=targetLineId?(data?.lines||[]).find(l=>l.id===targetLineId):null;
    const prevMode=activeObj?.context?.git_mode||'direct';
    const val=String(sel.value||'direct');
    if(val==='__line_cfg__'){
      sel.value=prevMode;
      if(typeof syncApPickerButton==='function')syncApPickerButton(sel);
      if(activeObj)openLineModal(activeObj);
      return;
    }
    if(!activeObj?.context?.root_path||!['direct','serial','readonly'].includes(val))return;
    try{
      const res=await api('/api/line/context',{line:activeObj.id,root_path:activeObj.context.root_path,git_mode:val});
      if(res?.context)activeObj.context={...activeObj.context,...res.context};
      ctxLineDetailCache.delete(activeObj.id);
      data=await api('/api/state');
      render();
      toast(val==='serial'?'已切换为串行保护模式':(val==='readonly'?'已切换为仅只读访问':'已切换为直接执行'));
    }catch(err){
      sel.value=prevMode;
      if(typeof syncApPickerButton==='function')syncApPickerButton(sel);
      toast(err?.message||'切换目录模式失败');
    }
    return;
  }
  if(sel?.id==='agentExecAgent'){
    const isBotPage=(page==='bot'||page==='today')&&typeof botState!=='undefined';
    if(isBotPage&&botState.thread)activeThread=botState.thread;
    if(!activeThread)activeThread=makeDraftThread(isBotPage?(botState.dispatchLine||''):line);
    const prevAgent=String(activeThread.execAgent||activeThread.exec_agent||'').trim().toLowerCase();
    const nextAgent=String(sel.value||'auto');
    const nextParams=activeThread.execParams
      ?{...activeThread.execParams,model:'',...(prevAgent!==nextAgent?{agent_core:''}:{})}
      :emptyModelParams();
    activeThread={...activeThread,execAgent:nextAgent,execParams:nextParams,_modelTouched:true};
    if(isBotPage)botState.thread=activeThread;
    recordLastExecSelection(isBotPage?(botState.dispatchLine||''):(activeThread.line||line||''),nextAgent,nextParams);
    if(activeThread.isDraft)saveNewChatDraft(activeThread.line||'',{execAgent:nextAgent,execParams:nextParams});
    render();
    return;
  }
  if(sel?.id==='agentModelRuntime'){
    const isBotPage=(page==='bot'||page==='today')&&typeof botState!=='undefined';
    if(isBotPage&&botState.thread)activeThread=botState.thread;
    if(!activeThread)activeThread=makeDraftThread(isBotPage?(botState.dispatchLine||''):line);
    const isDraft=!isBotPage&&(!activeThread.id||Boolean(activeThread.isDraft));
    const resolved=(typeof resolveThreadExecState==='function')
      ?resolveThreadExecState(activeThread,data?.agent_core,isDraft)
      :{agent:activeThread.execAgent||activeThread.exec_agent||'auto',params:activeThread.execParams||{}};
    const curAgent=resolved.agent||'auto';
    const nextAc=sel.value==='core'?'on':'off';
    const baseP=typeof normalizeClientModelParams==='function'?normalizeClientModelParams(resolved.params):{};
    const nextParams={...baseP,agent_core:nextAc};
    const compactP=typeof compactClientModelParams==='function'?compactClientModelParams(nextParams):nextParams;
    const targetLineId=isBotPage?(botState.dispatchLine||''):(activeThread.line||line||'');
    activeThread={...activeThread,execAgent:curAgent,execParams:nextParams,exec_agent:curAgent,exec_params:compactP,_modelTouched:true};
    if(isBotPage)botState.thread=activeThread;
    recordLastExecSelection(targetLineId,curAgent,compactP);
    if(!isDraft&&activeThread.id){
      const thEntry=(data?.agent_threads||[]).find(t=>t&&t.id===activeThread.id);
      if(thEntry){thEntry.exec_agent=curAgent;thEntry.exec_params=compactP;}
      api('/api/agent/thread/exec',{thread_id:activeThread.id,agent:curAgent,model_params:compactP}).catch(()=>{});
    }else if(!isBotPage){
      saveNewChatDraft(activeThread.line||'',{execAgent:curAgent,execParams:compactP});
    }
    render();
    toast(nextAc==='on'?'已开启 Agent Core 调度':'已切换为模型直连对话');
    return;
  }
  if(sel?.id==='botApprovalMode'){
    if(typeof setBotApprovalMode==='function')setBotApprovalMode(sel.value||'turbo');
    return;
  }
  if(sel?.id==='agentExecMode'){
    const isBotPage=(page==='bot'||page==='today')&&typeof botState!=='undefined';
    if(isBotPage&&botState.thread)activeThread=botState.thread;
    if(!activeThread)activeThread=makeDraftThread(isBotPage?(botState.dispatchLine||''):line);
    const nextMode=String(sel.value||'turbo');
    const nextEnv=(nextMode==='sandbox'&&activeThread.execEnv==='computer_use')?'local':activeThread.execEnv;
    activeThread={...activeThread,execMode:nextMode,execEnv:nextEnv};
    if(isBotPage)botState.thread=activeThread;
    if(activeThread.isDraft)saveNewChatDraft(activeThread.line||'',{execMode:nextMode,execEnv:nextEnv});
    render();
    return;
  }
  if(sel?.id==='agentModel'){
    if(activeThread?.isDraft){
      const nextModel=String(sel.value||'').trim();
      if(nextModel)activeThread={...activeThread,model:nextModel};
    }
    return;
  }
  if(!sel||!['briefingPrioritySelect','sessionPrioritySelect'].includes(sel.id))return;
  const tid=sel.closest('form')?.dataset.taskId
    ||(typeof officeState!=='undefined'&&officeState.briefingTaskId)
    ||sessionTarget?.id
    ||editingTask?.id;
  if(!tid)return;
  const prio=Number(sel.value);
  const prevPrio=Number(data?.tasks?.find(x=>x.id===tid)?.priority??editingTask?.priority??1);
  try{
    const cur=(officeState?.taskDetail?.id===tid&&officeState.taskDetail)
      ||(sessionTaskDetail?.id===tid&&sessionTaskDetail)
      ||(editingTask?.id===tid&&editingTask)
      ||data?.tasks?.find(x=>x.id===tid);
    await api('/api/task/action',{id:tid,action:'priority',priority:prio,revision:cur?.revision});
    const bumpedRev=Number(cur?.revision||1)+1;
    for(const ref of [officeState?.taskDetail,sessionTaskDetail,editingTask,data?.tasks?.find(x=>x.id===tid)]){
      if(ref&&ref.id===tid){ref.priority=prio;if(typeof ref.revision==='number')ref.revision=bumpedRev;}
    }
    data=await api('/api/state');
    const fresh=await api('/api/task/'+tid);
    if(typeof officeState!=='undefined'&&officeState.taskDetail?.id===tid)officeState.taskDetail=fresh;
    if(sessionTaskDetail?.id===tid)sessionTaskDetail=fresh;
    if(editingTask?.id===tid)editingTask=fresh;
    if(page==='office'&&typeof patchOfficeInPlace==='function'&&patchOfficeInPlace()){}else{render();}
    toast('优先级已切换为 '+({2:appUiText('高'),1:'普通',0:appUiText('低')}[prio]||'普通'));
  }catch(err){
    sel.value=String(prevPrio);
    if(typeof syncApPickerButton==='function')syncApPickerButton(sel);
    toast(err?.message||'调整优先级失败');
  }
});
document.addEventListener('input',e=>{
  if(e.target?.id==='agentInput'){
    const txt=String(e.target.value||'');
    const ds=String(e.target.dataset?.draftScope||'').trim();
    const wasSending=composerSendingSnapshot();
    agentDraftEdits.set(taskDraftKey(ds),Symbol());
    if(wasSending){
      const stop=document.getElementById('agentStop');
      if(stop&&stop.form===e.target.form){
        stop.type='submit';
        stop.removeAttribute('data-cmd');
        stop.id='agentSend';
        stop.className='composer-send-btn';
        stop.textContent='发送';
        stop.title='发送新输入';
        stop.setAttribute('aria-label','发送新输入');
      }
    }
    if(ds.startsWith('bot:')){
      saveAgentScopeDraft(ds,txt);
      if(ds==='bot:global'&&typeof botState!=='undefined')botState.draftInput=txt;
    }else if(ds.startsWith('thread:')){
      saveAgentScopeDraft(ds,txt);
    }else if(ds.startsWith('draft:')){
      const dLine=ds.slice(6);
      const normLine=dLine==='__global__'?'':dLine;
      if(activeThread?.isDraft)activeThread.draftText=txt;
      saveNewChatDraft(normLine,{text:txt});
    }else if(activeThread?.isDraft){
      activeThread.draftText=txt;
      saveNewChatDraft(activeThread.line||'',{text:txt});
    }
  }
  if(e.target?.id==='officeComposerInput'){
    const f=e.target.closest('form');
    const curTid=f?.dataset?.taskId||(typeof sessionTarget!=='undefined'?sessionTarget?.id:'')||'';
    const supAttLen=typeof getComposerAttBucket==='function'?(getComposerAttBucket('supplement',curTid).items?.length||0):0;
    const supCtxLen=typeof getComposerCtxItems==='function'?getComposerCtxItems('supplement',curTid).length:0;
    if(f)f.classList.toggle('has-draft',Boolean(e.target.value.trim()||supAttLen||supCtxLen));
    if(curTid)saveTaskComposerDraft(curTid,e.target.value);
  }
  if(e.target?.id==='sessionFollowupInput'){
    const f=e.target.closest('form');
    const curTid=f?.dataset?.originTask||(typeof sessionTarget!=='undefined'?sessionTarget?.id:'')||'';
    if(curTid)saveTaskComposerDraft(curTid,e.target.value);
  }
  if(e.target?.id==='officeBriefingReplyInput'){
    const f=e.target.closest('form');
    const curTid=f?.dataset?.taskId||(typeof officeState!=='undefined'?officeState.briefingTaskId:'')||'';
    if(curTid)saveTaskComposerDraft(curTid,e.target.value);
  }
  if(e.target?.id==='routingProfileName'){
    if(window._routingUiState)window._routingUiState.profileNameDraft=e.target.value;
    if(window._routingProfileModalState)window._routingProfileModalState.name=e.target.value;
  }
  if(e.target?.id==='rpmNlPref'&&window._routingProfileModalState){
    window._routingProfileModalState.nlPreference=e.target.value;
  }
  if(e.target?.id==='rpmDispatchSkill'&&window._routingProfileModalState){
    const val=e.target.value;
    window._routingProfileModalState.dispatchSkill=val;
    _rpmSyncSkillCounterAndPreview(val);
  }
  if(e.target?.dataset?.rpmPoolIdx!==undefined&&window._routingProfileModalState){
    const pIdx=Number(e.target.dataset.rpmPoolIdx);
    if(!Number.isNaN(pIdx)&&Array.isArray(window._routingProfileModalState.modelPool)&&window._routingProfileModalState.modelPool[pIdx]){
      window._routingProfileModalState.modelPool[pIdx].note=e.target.value;
    }
  }
  if(e.target?.dataset?.rpmStageId&&window._routingProfileModalState){
    const sid=e.target.dataset.rpmStageId;
    const fld=e.target.dataset.rpmStageField;
    const stage=(window._routingProfileModalState.stages||[]).find(s=>s&&s.id===sid);
    if(stage&&(fld==='name'||fld==='duty')){
      stage[fld]=e.target.value;
      if(fld==='name'){
        const rowTitle=e.target.closest('.rpm-stage-item')?.querySelector('.rpm-stage-lead strong');
        if(rowTitle)rowTitle.textContent=e.target.value.trim()||'环节';
      }
    }
  }
  if(e.target?.id&&e.target.id.startsWith('rpmCompCond_')&&window._routingProfileModalState){
    const idx=Number(e.target.id.slice('rpmCompCond_'.length));
    if(Array.isArray(window._routingProfileModalState.composeItems)&&window._routingProfileModalState.composeItems[idx]){
      window._routingProfileModalState.composeItems[idx].condition=e.target.value;
    }
  }
  if(e.target?.id&&e.target.id.startsWith('rcCompCond_')&&window._routingUiState){
    const idx=Number(e.target.id.slice('rcCompCond_'.length));
    if(Array.isArray(window._routingUiState.composeItems)&&window._routingUiState.composeItems[idx]){
      window._routingUiState.composeItems[idx].condition=e.target.value;
    }
  }
});
document.addEventListener('toggle',e=>{
  const det=e.target;
  if(det?.id==='routingAdvFold'&&window._routingUiState){
    window._routingUiState.advOpen=Boolean(det.open);
    return;
  }
  if(det?.id==='rpmAdvFold'&&window._routingProfileModalState){
    window._routingProfileModalState.advOpen=Boolean(det.open);
    return;
  }
  if(det?.classList?.contains('cf-step-cmd')){
    const ckey=det.dataset.stepCmdKey;
    if(ckey&&typeof openStepCmdKeys!=='undefined'){
      if(det.open)openStepCmdKeys.add(ckey);
      else openStepCmdKeys.delete(ckey);
    }
    return;
  }
  if(!det?.classList?.contains('cf-work-details'))return;
  const wid=det.dataset.workId;
  if(wid&&typeof openWorkStreams!=='undefined'){
    if(det.open)openWorkStreams.add(wid);
    else openWorkStreams.delete(wid);
  }
  syncTurnRailForElement(det);
},true);
document.addEventListener('wheel',e=>{
  const chatSc=e.target?.closest?.('#chatScroll, .bot-v4-stream-scroll[data-chat-scroll="1"]');
  if(chatSc){
    if(e.deltaY<0){
      _chatUserScrolledUp=true;
      cancelChatBottomPin();
    }else if(e.deltaY>0&&(chatSc.scrollHeight-chatSc.scrollTop-chatSc.clientHeight)<=24){
      _chatUserScrolledUp=false;
    }
  }
  const sc=e.target?.closest?.('#sessionScroll, #officeBriefingBubble .briefing-body');
  if(!sc)return;
  if(data&&!document.hidden)autoAckActiveViewTask(true);
  if(e.deltaY<0){
    _streamUserScrolledUp=true;
    cancelSessionBottomPin();
  }else if(e.deltaY>0&&(sc.scrollHeight-sc.scrollTop-sc.clientHeight)<=32)_streamUserScrolledUp=false;
},{passive:true});
document.addEventListener('scroll',e=>{
  const sc=e.target;
  if(!sc||typeof sc.matches!=='function')return;
  if(sc.matches('#chatScroll, .bot-v4-stream-scroll[data-chat-scroll="1"]')){
    const distFromBottom=sc.scrollHeight-sc.scrollTop-sc.clientHeight;
    if(Date.now()<_chatProgrammaticScrollUntil){
      const t=_chatProgrammaticTarget;
      const matchesTarget=!t
        ?distFromBottom<=24
        :((!t.el||t.el===sc)&&(t.toBottom?distFromBottom<=24:(typeof t.top==='number'&&Math.abs(sc.scrollTop-t.top)<=8)));
      if(matchesTarget)return;
    }
    if(distFromBottom<=24)_chatUserScrolledUp=false;
    else{
      _chatUserScrolledUp=true;
      cancelChatBottomPin();
    }
    return;
  }
  if(!sc.matches('#sessionScroll, #officeBriefingBubble .briefing-body'))return;
  const distFromBottom=sc.scrollHeight-sc.scrollTop-sc.clientHeight;
  if(Date.now()<_streamProgrammaticScrollUntil){
    const t=_streamProgrammaticTarget;
    const matchesTarget=!t
      ?distFromBottom<=32
      :((!t.el||t.el===sc)&&(t.toBottom?distFromBottom<=32:(typeof t.top==='number'&&Math.abs(sc.scrollTop-t.top)<=8)));
    if(matchesTarget)return;
  }
  if(distFromBottom<=32)_streamUserScrolledUp=false;
  else{
    _streamUserScrolledUp=true;
    cancelSessionBottomPin();
  }
},true);
const _pendingCliLoginIds=new Map();
const _autoAuthRecheckAt=new Map();
const _autoAuthInFlight=new Set();
let _cliLoginSyncTimer=0;
function _schedulePendingCliLoginPoll(){
  clearTimeout(_cliLoginSyncTimer);
  _cliLoginSyncTimer=0;
  const nowMs=Date.now();
  for(const [id,exp] of _pendingCliLoginIds.entries()){
    if(nowMs>exp)_pendingCliLoginIds.delete(id);
  }
  if(!_pendingCliLoginIds.size)return;
  _cliLoginSyncTimer=setTimeout(async()=>{
    try{if(!document.hidden)await maybeAutoSyncCliLogins(true);}finally{_schedulePendingCliLoginPoll();}
  },4500);
}
function armPendingCliLoginSync(agentId){
  const clean=String(agentId||'').trim();
  if(!clean)return;
  _pendingCliLoginIds.set(clean,Date.now()+240000);
  _autoAuthRecheckAt.delete(clean);
  _schedulePendingCliLoginPoll();
}
async function maybeAutoSyncCliLogins(onlyPending=false){
  if(!data||document.hidden)return;
  const nowMs=Date.now();
  const candidates=[];
  for(const [id,exp] of _pendingCliLoginIds.entries()){
    if(nowMs>exp){_pendingCliLoginIds.delete(id);continue;}
    candidates.push(id);
  }
  if(!onlyPending&&(settingsOpen||page==='settings'||(modal.open&&document.getElementById('launchWizardBody')))){
    for(const ca of (data?.providers?.custom_agents||[])){
      if(ca&&ca.enabled&&ca.health_status==='auth_required'&&!candidates.includes(ca.id))candidates.push(ca.id);
    }
    for(const cli of (data?.providers?.cli_agents||[])){
      if(cli&&cli.enabled&&cli.health_status==='auth_required'&&!candidates.includes(cli.id))candidates.push(cli.id);
    }
  }
  if(!candidates.length)return;
  for(const aid of candidates){
    if(_autoAuthInFlight.has(aid))continue;
    const isExplicit=_pendingCliLoginIds.has(aid);
    const lastAt=_autoAuthRecheckAt.get(aid)||0;
    if(nowMs-lastAt<(isExplicit?3500:25000))continue;
    _autoAuthRecheckAt.set(aid,nowMs);
    _autoAuthInFlight.add(aid);
    const reqDeleteSeq=customAgentDeleteSeq;
    try{
      const res=await api('/api/providers/agents/custom',{action:'test',id:aid});
      if(res?.state)data=sanitizeCustomAgentState(res.state,reqDeleteSeq!==customAgentDeleteSeq);
      if(res?.ok){
        _pendingCliLoginIds.delete(aid);
        if(modal.open&&document.getElementById('launchWizardBody')&&typeof renderLaunchWizardBody==='function')renderLaunchWizardBody();
        render();
        toast(`✓ ${res.name||aid} 登录已自动同步，状态正常`);
      }
    }catch{}finally{
      _autoAuthInFlight.delete(aid);
    }
  }
}
window.onVeecoWindowVisible=()=>{
  updateLiveClocks();
  scheduleNextRefresh();
  if(data&&!currentComposerFlight()&&(Date.now()-_lastStateFetchAt)>2000){
    refresh(true);
  }
};
document.addEventListener('visibilitychange',()=>{
  document.documentElement.classList.toggle('is-win-bg',document.hidden);
  scheduleNextRefresh();
  if(!document.hidden){
    window.resumeOfficeLoopIfNeeded?.();
    updateLiveClocks();
    if(data){
      autoAckActiveViewTask();
      maybeAutoSyncCliLogins(false);
      if(!currentComposerFlight()&&(Date.now()-_lastStateFetchAt)>2000){
        refresh(true);
      }
    }
  }
});
window.addEventListener('focus',()=>{
  document.documentElement.classList.remove('is-win-unfocused');
  syncNativeActiveView();
  scheduleNextRefresh();
  if(data){
    autoAckActiveViewTask();
    maybeAutoSyncCliLogins(false);
    if(!currentComposerFlight()&&(Date.now()-_lastStateFetchAt)>2000){
      refresh(true);
    }
  }
});
window.addEventListener('blur',()=>{
  document.documentElement.classList.add('is-win-unfocused');
  syncNativeActiveView();
  scheduleNextRefresh();
});
document.addEventListener('keydown',()=>{
  if(data&&!document.hidden)autoAckActiveViewTask(true);
},{passive:true});
document.addEventListener('focusin',e=>{
  if(data&&!document.hidden&&e.target?.matches?.('#sessionFollowupInput,#officeComposerInput,#officeBriefingReplyInput')){
    autoAckActiveViewTask(true);
  }
},{passive:true});
document.addEventListener('click',()=>{
  if(data&&!document.hidden)setTimeout(()=>{if(data&&!document.hidden)autoAckActiveViewTask();},0);
},{passive:true});
function scheduleNextRefresh(){
  clearTimeout(pollTimer);
  const isBg=document.hidden||document.documentElement.classList.contains('is-win-bg');
  const isUnfocused=typeof document.hasFocus==='function'&&!document.hasFocus();
  const hasActive=Boolean(data?.tasks?.some(t=>!t.archived_at&&['queued','running','publishing'].includes(t.status)));
  const hasLiveSse=Boolean(_taskStreamES&&_taskStreamES.readyState===1);
  const delayMs=isBg
    ?15000
    :(isUnfocused
      ?(hasActive?5000:15000)
      :(hasActive?(hasLiveSse?3000:2000):10000));
  pollTimer=setTimeout(async()=>{
    try{
      const bgNow=document.hidden||document.documentElement.classList.contains('is-win-bg');
      if(!bgNow&&(!modal.open||modal.dataset.material)&&data&&!selected.size&&!currentComposerFlight())await refresh(true);
    }finally{scheduleNextRefresh();}
  },delayMs);
}
scheduleNextRefresh();

let _imeCompositionTarget=null;
let _imeEndedAt=0;
document.addEventListener('compositionstart',e=>{_imeCompositionTarget=e.target;},true);
document.addEventListener('compositionend',e=>{
  if(_imeCompositionTarget===e.target)_imeCompositionTarget=null;
  _imeEndedAt=performance.now();
  flushDeferredInteractionRender();
},true);
document.addEventListener('focusout',e=>{
  if(_imeCompositionTarget!==e.target)return;
  _imeCompositionTarget=null;
  flushDeferredInteractionRender();
},true);
window.isImeEnter=function isImeEnter(e){
  if(!e)return false;
  if((_imeCompositionTarget&&_imeCompositionTarget===e.target)||e.isComposing||e.keyCode===229||e.which===229||e.key==='Process')return true;
  // macOS WebKit/Safari fires compositionend right before the confirming Enter keydown.
  if(_imeEndedAt&&(performance.now()-_imeEndedAt)<1){
    if(e.key==='Enter')e.preventDefault();
    return true;
  }
  return false;
};

document.addEventListener('keydown',e=>{
  if(typeof isSlashMenuSelectable==='function'&&isSlashMenuSelectable()&&e.target?.matches?.('textarea[data-slash-input="1"]'))return;
  if(tryAcceptFollowupTabSuggestion(e.target,e))return;
  if(e.target?.id==='agentInput'&&e.key==='Enter'&&!e.shiftKey&&!window.isImeEnter(e)){
    e.preventDefault();$('#agentForm')?.requestSubmit();return;
  }
  if(e.target?.id==='officeComposerInput'&&e.key==='Enter'&&!e.shiftKey&&!window.isImeEnter(e)){
    e.preventDefault();$('#officeComposerForm')?.requestSubmit();return;
  }
  if(e.target?.id==='sessionFollowupInput'&&e.key==='Enter'&&!e.shiftKey&&!window.isImeEnter(e)){
    e.preventDefault();$('#sessionFollowupForm')?.requestSubmit();return;
  }
  if(e.target?.id==='officeBriefingReplyInput'&&e.key==='Enter'&&!e.shiftKey&&!window.isImeEnter(e)){
    e.preventDefault();$('#officeBriefingReplyForm')?.requestSubmit();return;
  }
  if(e.target?.closest?.('#officeOmniDock')){
    if(e.target.id==='officeOmniInput'&&e.key==='Enter'&&!e.shiftKey&&!window.isImeEnter(e)){
      e.preventDefault();$('#officeOmniForm')?.requestSubmit();return;
    }
    if(e.key==='Escape'&&!window.isImeEnter(e)){
      e.preventDefault();
      if(typeof officeState!=='undefined')officeState.omniFocused=false;
      e.target.blur();
      return;
    }
  }
  if(e.target?.id==='ceoDispatchInput'&&(e.metaKey||e.ctrlKey)&&e.key==='Enter'&&!window.isImeEnter(e)){
    e.preventDefault();$('#ceoDispatchForm')?.requestSubmit();return;
  }
  if(e.target?.id==='todoDispatchInput'&&(e.metaKey||e.ctrlKey)&&e.key==='Enter'&&!window.isImeEnter(e)){
    e.preventDefault();$('#todoDispatchForm')?.requestSubmit();return;
  }
  if(e.target?.id==='stationQuickInput'&&(e.metaKey||e.ctrlKey||!e.shiftKey)&&e.key==='Enter'&&!window.isImeEnter(e)){
    e.preventDefault();$('#stationQuickForm')?.requestSubmit();return;
  }
  if(e.target?.id==='standalonePinInput'&&e.key==='Enter'&&!window.isImeEnter(e)){
    e.preventDefault();document.querySelector('[data-cmd="addpinnedmodel"]')?.click();return;
  }
  if(e.target?.id==='onboardCliKeyword'&&e.key==='Enter'&&!window.isImeEnter(e)){
    e.preventDefault();command('infercustomcli','');return;
  }
  if(e.key==='Escape'&&!modal.open&&document.getElementById('apSettingsQuickMenu')&&!window.isImeEnter(e)){
    e.preventDefault();
    closeSettingsQuickMenu();
    return;
  }
  if(e.key==='Escape'&&document.getElementById('apTaskIslandPopover')&&!window.isImeEnter(e)){
    e.preventDefault();
    closeTaskIslandPopover();
    return;
  }
  if(e.key==='Escape'&&document.getElementById('apOverviewPopover')&&!window.isImeEnter(e)){
    e.preventDefault();
    closeOverviewPopover();
    return;
  }
  if(e.target?.id==='rpmDispatchSkill'&&modal.open&&modal.classList.contains('routing-profile-modal')){
    const ta=e.target;
    const mod=e.metaKey||e.ctrlKey;
    if(mod&&!e.altKey&&!e.shiftKey&&e.key.toLowerCase()==='b'){
      e.preventDefault();_rpmApplyMdAction('bold');return;
    }
    if(mod&&!e.altKey&&!e.shiftKey&&e.key.toLowerCase()==='e'){
      e.preventDefault();_rpmApplyMdAction('code');return;
    }
    if(e.key==='Tab'&&!mod&&!e.altKey&&!window.isImeEnter(e)){
      e.preventDefault();
      const val=ta.value;
      const start=ta.selectionStart??0;
      const end=ta.selectionEnd??start;
      const lineStart=val.lastIndexOf('\n',Math.max(0,start-1))+1;
      const selText=val.slice(start,end);
      if(selText.includes('\n')||e.shiftKey){
        const lineEndIdx=val.indexOf('\n',end);
        const blockEnd=lineEndIdx<0?val.length:lineEndIdx;
        const block=val.slice(lineStart,blockEnd);
        const lines=block.split('\n');
        const nextLines=e.shiftKey
          ?lines.map(ln=>ln.replace(/^ {1,2}|^\t/,''))
          :lines.map(ln=>'  '+ln);
        const replaced=nextLines.join('\n');
        ta.setSelectionRange(lineStart,blockEnd);
        _rpmExecInsertText(ta,replaced,0,replaced.length);
      }else{
        _rpmExecInsertText(ta,'  ');
      }
      return;
    }
    if(e.key==='Enter'&&!mod&&!e.altKey&&!e.shiftKey&&!window.isImeEnter(e)){
      const val=ta.value;
      const start=ta.selectionStart??0;
      const end=ta.selectionEnd??start;
      if(start===end){
        const lineStart=val.lastIndexOf('\n',Math.max(0,start-1))+1;
        const beforeCaret=val.slice(lineStart,start);
        const m=beforeCaret.match(/^(\s*)([-*+]\s+\[[ xX]\]\s+|[-*+]\s+|(\d+)\.\s+)(.*)$/);
        if(m){
          e.preventDefault();
          const indent=m[1]||'';
          const marker=m[2]||'';
          const numStr=m[3];
          const rest=m[4]||'';
          if(!rest.trim()&&val.slice(start,val.indexOf('\n',start)<0?val.length:val.indexOf('\n',start)).trim()===''){
            ta.setSelectionRange(lineStart,start);
            _rpmExecInsertText(ta,'');
          }else{
            let nextMarker=marker;
            if(numStr)nextMarker=`${Number(numStr)+1}. `;
            else if(/^[-*+]\s+\[[ xX]\]\s+$/.test(marker))nextMarker=marker.replace(/\[[ xX]\]/,'[ ]');
            _rpmExecInsertText(ta,`\n${indent}${nextMarker}`);
          }
          return;
        }
      }
    }
  }
  if(modal.open&&modal.classList.contains('routing-profile-modal')&&(e.metaKey||e.ctrlKey)&&!e.altKey&&e.key==='Enter'&&!window.isImeEnter(e)){
    e.preventDefault();
    command('saveroutingprofilemodal','');
    return;
  }
  if(e.key==='Escape'&&modal.open&&!window.isImeEnter(e)){
    e.preventDefault();
    if(document.getElementById('apPopover')&&typeof closeApPicker==='function'){
      closeApPicker();
      return;
    }
    if(modal.classList.contains('routing-profile-modal')&&window._routingProfileModalState?.previewTemplateKey){
      const st=window._routingProfileModalState;
      st.previewTemplateKey='';
      if(typeof renderRoutingProfileModalBody==='function')renderRoutingProfileModalBody();
      const ed=document.getElementById('rpmDispatchSkill');
      if(ed){
        if(typeof st._lastScrollTop==='number')ed.scrollTop=st._lastScrollTop;
        ed.focus({preventScroll:true});
        if(typeof st._lastSelStart==='number')try{ed.setSelectionRange(st._lastSelStart,st._lastSelEnd??st._lastSelStart);}catch{}
      }
      return;
    }
    if(modal.classList.contains('is-skill-fullscreen')&&window._routingProfileModalState?.skillFullscreen){
      const ed=document.getElementById('rpmDispatchSkill');
      if(ed)window._routingProfileModalState.dispatchSkill=ed.value;
      window._routingProfileModalState.skillFullscreen=false;
      if(typeof renderRoutingProfileModalBody==='function')renderRoutingProfileModalBody();
      document.getElementById('rpmDispatchSkill')?.focus({preventScroll:true});
      return;
    }
    close();
    return;
  }
  if(e.key==='Escape'&&!modal.open&&!window.isImeEnter(e)&&typeof workflowHubState!=='undefined'&&workflowHubState.ob?.open&&!document.getElementById('apPopover')&&!document.getElementById('apModelParamsPopover')&&!document.getElementById('apItemMenu')&&!document.getElementById('apOrgMenu')&&!document.getElementById('apSessionMenu')){
    e.preventDefault();
    if(workflowHubState.ob.fullscreen){
      workflowHubState.ob.fullscreen=false;
      workflowHubState.ob.vpInited=false;
      if(typeof renderWorkflowOnboardingOverlay==='function')renderWorkflowOnboardingOverlay();
      return;
    }
    if(typeof closeWorkflowOnboarding==='function')closeWorkflowOnboarding();
    return;
  }
  if(e.key==='Escape'&&!modal.open&&!window.isImeEnter(e)&&page==='workflow'&&typeof workflowHubState!=='undefined'&&workflowHubState.fullscreen&&!document.getElementById('apPopover')&&!document.getElementById('apModelParamsPopover')&&!document.getElementById('apItemMenu')&&!document.getElementById('apOrgMenu')&&!document.getElementById('apSessionMenu')){
    e.preventDefault();
    workflowHubState.fullscreen=false;
    workflowHubState.vpInited=false;
    render();
    return;
  }
  if(e.key==='Escape'&&!modal.open&&!window.isImeEnter(e)&&window._routingUiState?.fullscreen&&!document.getElementById('apPopover')&&!document.getElementById('apModelParamsPopover')&&!document.getElementById('apItemMenu')&&!document.getElementById('apOrgMenu')&&!document.getElementById('apSessionMenu')){
    e.preventDefault();
    window._routingUiState.fullscreen=false;
    render();
    return;
  }
  if(e.key==='Escape'&&!modal.open&&!window.isImeEnter(e)&&settingsOpen&&!document.getElementById('apPopover')&&!document.getElementById('apModelParamsPopover')&&!document.getElementById('apItemMenu')&&!document.getElementById('apOrgMenu')&&!document.getElementById('apSessionMenu')){
    e.preventDefault();
    settingsOpen=false;
    render();
    return;
  }
  if(e.key==='Escape'&&!modal.open&&!window.isImeEnter(e)&&page==='skins'&&!document.getElementById('apPopover')&&!document.getElementById('apModelParamsPopover')&&!document.getElementById('apItemMenu')&&!document.getElementById('apOrgMenu')&&!document.getElementById('apSessionMenu')){
    e.preventDefault();page='bot';render();return;
  }
  if(e.key==='Escape'&&!modal.open&&!window.isImeEnter(e)&&page==='office'&&typeof officeState!=='undefined'){
    if(officeState.theaterOpen){e.preventDefault();officeState.theaterOpen=false;render();return;}
    if(officeState.briefingTaskId&&typeof closeOfficeBriefing==='function'){e.preventDefault();closeOfficeBriefing();return;}
    if(officeState.diyMode&&typeof exitDiyMode==='function'){e.preventDefault();exitDiyMode();return;}
    if(officeState.previewSkin){e.preventDefault();officeState.previewSkin=null;render();return;}
    if((officeState.fullStage||officeState.drawerCollapsed)&&officeState.floatDrawerOpen){
      e.preventDefault();officeState.floatDrawerOpen=false;render();return;
    }
    if(officeState.fullStage||document.fullscreenElement){
      // Esc dismisses in-page overlays/inputs only — never exit full-screen mode on Esc.
      e.preventDefault();
      return;
    }
  }
  if(e.target?.closest?.('#apBrowserOverlay')||e.target?.closest?.('#ctxPaneBrowser')){
    if(e.key==='Escape'&&!window.isImeEnter(e)){
      if(document.getElementById('apLiveMenu')&&typeof closeBrowserLiveMenu==='function'){
        e.preventDefault();closeBrowserLiveMenu();return;
      }
      if(document.getElementById('apBrowserOverlay'))return;
    }
    if(!['INPUT','TEXTAREA','SELECT'].includes(e.target?.tagName)&&e.target?.id!=='apLiveViewportWrap'){
      // Let browser viewport own Escape/keys without triggering page-level Esc/Space/f shortcuts
    }
    if(e.target?.closest?.('#apLiveViewportWrap')||['apLiveUrlInput','apLiveTextInput','apLiveImeProxy'].includes(e.target?.id)){
      if(!(e.metaKey||e.ctrlKey))return;
      const _lk=e.key.toLowerCase();
      if(!(_lk==='k'||_lk===','||_lk==='n'||(_lk==='b'&&e.shiftKey)))return;
    }
  }
  if(e.key==='Escape'&&!modal.open&&!window.isImeEnter(e)&&page==='session'){
    const tag=e.target?.tagName;
    if(['INPUT','TEXTAREA','SELECT'].includes(tag)){
      e.preventDefault();e.target.blur();return;
    }
    return;
  }
  if(e.key==='Escape'&&!modal.open&&!window.isImeEnter(e)&&document.fullscreenElement){
    e.preventDefault();
    return;
  }
  if(!modal.open&&page==='office'&&typeof officeState!=='undefined'&&!officeState.theaterOpen&&!officeState.briefingTaskId){
    const tag=e.target?.tagName;
    if(!['INPUT','TEXTAREA','SELECT'].includes(tag)&&!e.target?.isContentEditable&&!e.metaKey&&!e.ctrlKey&&!e.altKey){
      if(e.code==='Space'){e.preventDefault();if(officeState.viewport)officeState.viewport.spaceDown=true;return;}
      if((e.key==='='||e.key==='+')&&typeof zoomOfficeBy==='function'){e.preventDefault();zoomOfficeBy(1.2);return;}
      if((e.key==='-'||e.key==='_')&&typeof zoomOfficeBy==='function'){e.preventDefault();zoomOfficeBy(1/1.2);return;}
      if(e.key==='0'&&typeof resetOfficeViewport==='function'){e.preventDefault();resetOfficeViewport(false);return;}
    }
  }
  if(!modal.open&&page==='office'&&typeof toggleOfficeFullscreen==='function'&&typeof officeState!=='undefined'&&!officeState.theaterOpen&&!e.metaKey&&!e.ctrlKey&&!e.altKey&&e.key.toLowerCase()==='f'){
    const tag=e.target?.tagName;
    if(!['INPUT','TEXTAREA','SELECT'].includes(tag)&&!e.target?.isContentEditable){
      e.preventDefault();
      toggleOfficeFullscreen();
      return;
    }
  }
  if(!modal.open&&page==='office'&&typeof officeState!=='undefined'&&officeState.diyMode){
    const tag=e.target?.tagName;
    const inText=['INPUT','TEXTAREA','SELECT'].includes(tag)||e.target?.isContentEditable;
    if(!inText&&(e.metaKey||e.ctrlKey)&&!e.altKey&&e.key.toLowerCase()==='z'){
      e.preventDefault();
      if(e.shiftKey){if(typeof redoDiy==='function')redoDiy();}
      else{if(typeof undoDiy==='function')undoDiy();}
      return;
    }
    if(!inText&&!e.metaKey&&!e.ctrlKey&&!e.altKey&&(e.key==='Delete'||e.key==='Backspace')){
      if(officeState.diyTab==='decor'&&officeState.diySelectedDecorId&&officeState.diyDraft){
        e.preventDefault();
        if(typeof pushDiyUndo==='function')pushDiyUndo();
        officeState.diyDraft.decor=(officeState.diyDraft.decor||[]).filter(d=>d.id!==officeState.diySelectedDecorId);
        officeState.diySelectedDecorId='';
        render();
        return;
      }
    }
  }
  if(data&&!modal.open&&(e.metaKey||e.ctrlKey)&&!e.altKey&&!['INPUT','TEXTAREA','SELECT'].includes(e.target?.tagName)&&!e.target?.isContentEditable){
    const k=e.key.toLowerCase();
    if(k==='b'&&e.shiftKey){e.preventDefault();command('tbrightpanel','');return;}
    if(e.key==='['){e.preventDefault();navigateHistory(-1);return;}
    if(e.key===']'){e.preventDefault();navigateHistory(1);return;}
  }
  const _newSessKeyLow=(e.key||'').toLowerCase();
  if(data&&!e.altKey&&!e.shiftKey&&!e.repeat&&!e.isComposing&&!window.isImeEnter(e)&&(_newSessKeyLow==='n'||(_newSessKeyLow==='process'&&e.code==='KeyN'))){
    const isMacPlat=typeof navigator!=='undefined'&&/Mac|iPhone|iPad|iPod/i.test(navigator.platform||navigator.userAgent||'');
    const wantsNewSession=isMacPlat?(e.metaKey&&!e.ctrlKey):((e.ctrlKey||e.metaKey)&&!(e.ctrlKey&&e.metaKey));
    if(wantsNewSession){
      e.preventDefault();
      if(typeof window.onVeecoNewSessionShortcut==='function')window.onVeecoNewSessionShortcut({source:'keydown'});
      return;
    }
  }
  if(data&&(e.metaKey||e.ctrlKey)&&e.key.toLowerCase()==='k'){e.preventDefault();closeSettingsQuickMenu();if(!modal.open)jump();}
  if(data&&(e.metaKey||e.ctrlKey)&&e.key===','&&!e.altKey){e.preventDefault();closeSettingsQuickMenu();if(!modal.open){if(typeof isMobileViewport==='function'&&isMobileViewport()){command('page','settings');}else{settingsOpen=!settingsOpen;if(settingsOpen&&!settingsSection)settingsSection='set-sec-ai';render();const _sec=normalizeSettingsSection?.(settingsSection);if(settingsOpen&&_sec==='set-sec-usage'&&typeof loadUsageSummary==='function')loadUsageSummary(usageViewState.days,usageViewState.line);if(settingsOpen&&_sec==='set-sec-skills'&&typeof loadSkills==='function')loadSkills(false);}}}
});
document.addEventListener('keyup',e=>{
  if(e.code==='Space'&&typeof officeState!=='undefined'&&officeState.viewport)officeState.viewport.spaceDown=false;
});
{
  let _lastNewSessionShortcutAt=0;
  window.onVeecoNewSessionShortcut=function onVeecoNewSessionShortcut(){
    if(!data)return false;
    const nowTs=Date.now();
    if(nowTs-_lastNewSessionShortcutAt<140)return false;
    const hasBlockingModal=Boolean(modal.open||document.querySelector('dialog[open]')||document.querySelector('.bot-create-modal')||document.getElementById('apImageLightbox'));
    if(hasBlockingModal)return false;
    _lastNewSessionShortcutAt=nowTs;
    if(typeof closeApPicker==='function')closeApPicker();
    if(typeof closeSettingsQuickMenu==='function')closeSettingsQuickMenu();
    if(typeof closeModelParamsPopover==='function')closeModelParamsPopover();
    if(typeof closeOverviewPopover==='function')closeOverviewPopover();
    if(typeof hideBotHoverCard==='function')hideBotHoverCard(true);
    if(typeof hideApPreviewCard==='function')hideApPreviewCard();
    const useBotSingle=(data?.bot?.single_entry!==false)&&(typeof botView==='function')&&(typeof handleBotCommand==='function');
    if((page==='bot'||page==='today')&&typeof handleBotCommand==='function'){
      if(settingsOpen)settingsOpen=false;
      Promise.resolve(handleBotCommand('botnewchat','')).then(ok=>{if(ok!==false&&typeof toast==='function')toast('已开启新会话');});
    }else if(page==='agent'&&!settingsOpen){
      Promise.resolve(command('newthread','direct')).then(()=>{if(typeof toast==='function')toast('已开启新会话');});
    }else if(useBotSingle){
      flushActiveNewChatDraft();
      autoAckActiveViewTask(true);
      if(typeof setCtxMaximized==='function')setCtxMaximized(false);
      settingsOpen=false;
      sessionTarget=null;canvasTask=null;leaveDetail();page='bot';
      if(typeof botState!=='undefined'&&line)botState.dispatchLine=line;
      Promise.resolve(handleBotCommand('botnewchat','')).then(ok=>{if(ok!==false&&typeof toast==='function')toast('已开启新会话');});
    }else{
      Promise.resolve(command('newthread','')).then(()=>{if(typeof toast==='function')toast('已开启新会话');});
    }
    return true;
  };
}
{
  let _rcDragAgent='';
  async function _assignRoutingDrop(target,agentId){
    if(!target||!agentId)return;
    try{
      let r=null;
      if(target.startsWith('stage:')){
        const sid=target.slice(6);
        const stages=(data?.providers?.routing?.stages||[]).map(s=>({...s}));
        const st=stages.find(s=>s.id===sid);
        if(st){
          st.agent=agentId;
          st.model_params={};
          r=await api('/api/providers/routing',{mode:'role',stages});
        }else if(['planner','executor','reviewer'].includes(sid)){
          r=await api('/api/providers/routing',{mode:'role',[sid]:agentId});
        }
      }else if(target==='executor_fallback'){
        r=await api('/api/providers/routing',{mode:'role',executor_fallback:agentId,executor_fallback_params:{}});
      }else{
        r=await api('/api/providers/routing',{mode:'role',[target]:agentId});
      }
      if(!r)return;
      data=r.state;
      if(window._routingUiState)window._routingUiState.armedAgent='';
      render();
      toast('已指派到流水线节点');
    }catch(err){
      fail(err);
    }
  }
  document.addEventListener('click',e=>{
    const chip=e.target.closest?.('[data-rc-chip]');
    if(chip){
      const id=chip.dataset.rcChip||'';
      if(window._routingUiState){
        window._routingUiState.armedAgent=window._routingUiState.armedAgent===id?'':id;
      }
      render();
      return;
    }
    const dropNode=e.target.closest?.('[data-rc-drop]');
    if(dropNode&&window._routingUiState?.armedAgent&&!e.target.closest?.('.select-pill,button,input,textarea')){
      _assignRoutingDrop(dropNode.dataset.rcDrop,window._routingUiState.armedAgent);
      return;
    }
    if(dropNode&&window._routingUiState?.fullscreen&&dropNode.dataset.rcStageId&&!e.target.closest?.('button,.select-pill,input,textarea')){
      window._routingUiState.selectedStageId=dropNode.dataset.rcStageId;
      render();
    }
  });
  document.addEventListener('dragstart',e=>{
    const chip=e.target.closest?.('[data-rc-chip]');
    if(!chip)return;
    _rcDragAgent=chip.dataset.rcChip||'';
    chip.classList.add('is-dragging');
    if(e.dataTransfer){
      e.dataTransfer.effectAllowed='copyMove';
      e.dataTransfer.setData('text/plain',_rcDragAgent);
    }
  });
  document.addEventListener('dragend',e=>{
    const chip=e.target.closest?.('[data-rc-chip]');
    if(chip)chip.classList.remove('is-dragging');
    _rcDragAgent='';
    document.querySelectorAll('[data-rc-drop].is-drop-over').forEach(el=>el.classList.remove('is-drop-over'));
  });
  document.addEventListener('dragover',e=>{
    const node=e.target.closest?.('[data-rc-drop]');
    if(!node)return;
    e.preventDefault();
    if(e.dataTransfer)e.dataTransfer.dropEffect='copy';
    node.classList.add('is-drop-over');
  });
  document.addEventListener('dragleave',e=>{
    const node=e.target.closest?.('[data-rc-drop]');
    if(node&&!node.contains(e.relatedTarget))node.classList.remove('is-drop-over');
  });
  document.addEventListener('drop',e=>{
    const node=e.target.closest?.('[data-rc-drop]');
    if(!node)return;
    e.preventDefault();
    node.classList.remove('is-drop-over');
    const aid=_rcDragAgent||e.dataTransfer?.getData('text/plain')||'';
    _rcDragAgent='';
    if(aid)_assignRoutingDrop(node.dataset.rcDrop,aid);
  });
  document.addEventListener('input',e=>{
    if((e.target?.id==='routingSimInput'||e.target?.id==='routingFsSimInput')&&window._routingUiState){
      window._routingUiState.simText=e.target.value;
    }
  });
  document.addEventListener('keydown',e=>{
    if((e.target?.id==='routingSimInput'||e.target?.id==='routingFsSimInput')&&e.key==='Enter'&&!window.isImeEnter?.(e)){
      e.preventDefault();
      command('simulaterouting','');
    }
    if((e.target?.id==='rcStageNameInput'||e.target?.id==='rcFsStageNameInput')&&e.key==='Enter'&&!window.isImeEnter?.(e)){
      e.preventDefault();
      command('savestageinspector',e.target.dataset?.rcStageId||'');
    }
  });
  document.addEventListener('toggle',e=>{
    if(e.target?.classList?.contains('rc-lanes-fold')&&window._routingUiState){
      window._routingUiState.lanesOpen=Boolean(e.target.open);
    }
  },true);
}

(function initSidebarOverlayScrollbar(){
  const sc=document.querySelector('#sidebar .sb-tree-scroll');
  const rail=document.getElementById('sbOverlayRail');
  const thumb=document.getElementById('sbOverlayThumb');
  if(!sc||!rail||!thumb)return;

  let hideTimer=0;
  let syncRaf=0;
  let dragState=null;

  function sync(){
    const clientH=sc.clientHeight;
    const scrollH=sc.scrollHeight;
    rail.style.top=sc.offsetTop+'px';
    rail.style.height=clientH+'px';
    const overflow=scrollH-clientH;
    if(overflow<=1||clientH<=0){
      rail.classList.remove('is-overflow','is-scrolling');
      thumb.style.height='0px';
      thumb.style.transform='translateY(0px)';
      return;
    }
    rail.classList.add('is-overflow');
    const thumbH=Math.max(28,Math.min(clientH,Math.round((clientH/scrollH)*clientH)));
    const maxTop=Math.max(0,clientH-thumbH);
    const ratio=Math.max(0,Math.min(1,sc.scrollTop/overflow));
    const thumbTop=Math.round(ratio*maxTop);
    thumb.style.height=thumbH+'px';
    thumb.style.transform='translateY('+thumbTop+'px)';
  }

  function scheduleSync(){
    if(syncRaf)return;
    syncRaf=requestAnimationFrame(()=>{
      syncRaf=0;
      sync();
    });
  }

  sc.addEventListener('scroll',()=>{
    sync();
    rail.classList.add('is-scrolling');
    clearTimeout(hideTimer);
    hideTimer=setTimeout(()=>{rail.classList.remove('is-scrolling');},750);
  },{passive:true});

  thumb.addEventListener('pointerdown',e=>{
    if(e.button!==0)return;
    const overflow=sc.scrollHeight-sc.clientHeight;
    if(overflow<=1)return;
    e.preventDefault();
    e.stopPropagation();
    const thumbH=thumb.offsetHeight||28;
    const trackSpan=Math.max(1,sc.clientHeight-thumbH);
    dragState={startY:e.clientY,startTop:sc.scrollTop,overflow,trackSpan};
    rail.classList.add('is-dragging');
    try{thumb.setPointerCapture(e.pointerId);}catch{}
  });

  thumb.addEventListener('pointermove',e=>{
    if(!dragState)return;
    const dy=e.clientY-dragState.startY;
    sc.scrollTop=dragState.startTop+(dy/dragState.trackSpan)*dragState.overflow;
  });

  function stopDrag(e){
    if(!dragState)return;
    dragState=null;
    rail.classList.remove('is-dragging');
    try{if(e?.pointerId!==undefined)thumb.releasePointerCapture(e.pointerId);}catch{}
  }
  thumb.addEventListener('pointerup',stopDrag);
  thumb.addEventListener('pointercancel',stopDrag);

  if(typeof ResizeObserver==='function'){
    new ResizeObserver(scheduleSync).observe(sc);
  }
  if(typeof MutationObserver==='function'){
    new MutationObserver(scheduleSync).observe(sc,{childList:true,subtree:true});
  }
  window.addEventListener('resize',scheduleSync,{passive:true});
  window.syncSidebarOverlayScrollbar=sync;
  scheduleSync();
})();

// Codex-style Floating Window Zoom HUD (top-right: 100% − + Reset)
(()=>{
  const hud=document.getElementById('appZoomHud');
  if(!hud)return;
  const WEB_STEPS=[50,67,75,80,90,100,110,125,150,175,200];
  let zoomPercent=100;
  let hideTimer=null;
  let hovered=false;
  const hasNativeZoom=()=>Boolean(window.apliotNative?.capabilities?.pageZoom&&typeof window.apliotNative?.setZoom==='function');

  function renderHud(){
    const pct=Math.max(50,Math.min(200,Math.round(Number(zoomPercent)||100)));
    const isDefault=pct===100;
    const atMin=pct<=50;
    const atMax=pct>=200;
    hud.innerHTML=`<span class="app-zoom-pct">${pct}%</span>`+
      `<button type="button" class="app-zoom-btn" data-zoom-op="out" aria-label="${appUiText('缩小')}" title="${appUiText('缩小')} (⌘-)" ${atMin?'disabled':''}>−</button>`+
      `<button type="button" class="app-zoom-btn" data-zoom-op="in" aria-label="${appUiText('放大')}" title="${appUiText('放大')} (⌘+)" ${atMax?'disabled':''}>+</button>`+
      `<button type="button" class="app-zoom-reset" data-zoom-op="reset" aria-label="${appUiText('重置为 100%')}" title="${appUiText('实际大小')} (⌘0)" ${isDefault?'disabled':''}>Reset</button>`;
  }

  function clearHideTimer(){
    if(hideTimer){clearTimeout(hideTimer);hideTimer=null;}
  }

  function scheduleHide(delayMs=2600){
    clearHideTimer();
    if(hovered)return;
    hideTimer=setTimeout(()=>{
      hideTimer=null;
      if(hovered)return;
      hud.classList.remove('is-visible');
      setTimeout(()=>{
        if(!hud.classList.contains('is-visible')){
          hud.hidden=true;
          try{if(typeof hud.hidePopover==='function'&&hud.matches(':popover-open'))hud.hidePopover();}catch{}
        }
      },180);
    },delayMs);
  }

  function syncZoomDataset(pct){
    const snapped=WEB_STEPS.reduce((best,s)=>Math.abs(s-pct)<Math.abs(best-pct)?s:best,100);
    if(snapped===100)delete document.documentElement.dataset.zoomPct;
    else document.documentElement.dataset.zoomPct=String(snapped);
  }

  function showHud(pct,{silent=false,delayMs=2600}={}){
    if(Number.isFinite(Number(pct))&&Number(pct)>0)zoomPercent=Math.round(Number(pct));
    syncZoomDataset(zoomPercent);
    renderHud();
    if(silent)return;
    hud.hidden=false;
    try{
      if(typeof hud.showPopover==='function'){
        if(hud.matches(':popover-open'))hud.hidePopover();
        hud.showPopover();
      }
    }catch{}
    requestAnimationFrame(()=>hud.classList.add('is-visible'));
    scheduleHide(delayMs);
  }

  function applyWebZoom(op){
    let next=zoomPercent;
    if(op==='reset'){
      next=100;
    }else if(op==='in'){
      next=WEB_STEPS.find(s=>s>zoomPercent)||200;
    }else if(op==='out'){
      next=[...WEB_STEPS].reverse().find(s=>s<zoomPercent)||50;
    }
    zoomPercent=next;
    if(next===100)delete document.documentElement.dataset.webZoom;
    else document.documentElement.dataset.webZoom=String(next);
    showHud(next);
  }

  async function triggerZoom(op){
    if(hasNativeZoom()){
      try{
        const res=await window.apliotNative.setZoom(op);
        if(res&&Number.isFinite(Number(res.percent)))showHud(res.percent);
      }catch{}
      return;
    }
    applyWebZoom(op);
  }

  hud.addEventListener('mouseenter',()=>{hovered=true;clearHideTimer();});
  hud.addEventListener('mouseleave',()=>{hovered=false;scheduleHide(1400);});
  hud.addEventListener('click',e=>{
    const btn=e.target.closest?.('[data-zoom-op]');
    if(!btn||btn.disabled)return;
    e.stopPropagation();
    triggerZoom(btn.dataset.zoomOp);
  });

  window.onVeecoPageZoom=payload=>{
    if(!payload)return;
    const pct=Number.isFinite(Number(payload.percent))
      ?Math.round(Number(payload.percent))
      :Math.round((Number(payload.factor)||1)*100);
    showHud(pct,{silent:Boolean(payload.silent),delayMs:payload.silent?0:(pct!==100?3200:2200)});
    if(typeof syncNativeEmbeddedBrowserFrame==='function'){
      requestAnimationFrame(()=>syncNativeEmbeddedBrowserFrame({immediate:true}));
    }
  };

  if(hasNativeZoom()&&typeof window.apliotNative?.getZoom==='function'){
    window.apliotNative.getZoom().then(res=>{
      if(!res||!Number.isFinite(Number(res.percent)))return;
      const pct=Math.round(Number(res.percent));
      showHud(pct,{silent:pct===100,delayMs:3800});
    }).catch(()=>{});
  }else{
    let lastDpr=window.devicePixelRatio||1;
    const baseDpr=lastDpr;
    window.addEventListener('keydown',e=>{
      const mod=e.metaKey&&!e.ctrlKey&&!e.altKey;
      if(!mod)return;
      if(e.key==='='||e.key==='+'){e.preventDefault();applyWebZoom('in');}
      else if(e.key==='-'||e.key==='_'){e.preventDefault();applyWebZoom('out');}
      else if(e.key==='0'){e.preventDefault();applyWebZoom('reset');}
    });
    window.addEventListener('resize',()=>{
      const cur=window.devicePixelRatio||1;
      if(Math.abs(cur-lastDpr)>0.02){
        lastDpr=cur;
        const est=Math.round((cur/baseDpr)*100);
        if(est>=50&&est<=200)showHud(est);
      }
    },{passive:true});
  }
})();

// Unified image paste, drag-drop, file-picker, and remove handlers for Agent / Session / Theater chat composers.
(function initUnifiedChatImagePaste(){
  function resolveComposerMeta(targetEl){
    const el=targetEl instanceof Element?targetEl:null;
    const form=el?.closest?.('#agentForm,#sessionFollowupForm,#officeComposerForm');
    if(form){
      if(form.id==='agentForm'){
        const explicit=(page==='bot'||page==='today')
          ?_botComposerUploadLine()
          :((activeThread?.line!==undefined&&activeThread?.line!==null)?String(activeThread.line):String(line||''));
        const scopeKey=String(form.querySelector('#agentInput')?.dataset?.draftScope||(typeof resolveActiveAgentDraftScope==='function'?resolveActiveAgentDraftScope():'')).trim();
        return {scope:'agent',line:explicit||defaultFallbackLine(),taskId:'',scopeKey,focusId:'agentInput',form};
      }
      if(form.id==='sessionFollowupForm'){
        const tid=form.dataset.originTask||sessionTarget?.id||'';
        const task=data?.tasks?.find(x=>x.id===tid);
        return {scope:'followup',line:form.dataset.originLine||task?.line||line||defaultFallbackLine(),taskId:tid,focusId:'sessionFollowupInput',form};
      }
      if(form.id==='officeComposerForm'){
        const tid=form.dataset.taskId||sessionTarget?.id||'';
        const task=data?.tasks?.find(x=>x.id===tid);
        return {scope:'supplement',line:form.dataset.taskLine||task?.line||line||defaultFallbackLine(),taskId:tid,focusId:'officeComposerInput',form};
      }
    }
    // Fallback when user hits Cmd+V with focus on page body (not inside another input or open modal)
    const tag=el?.tagName;
    if(tag==='INPUT'||tag==='TEXTAREA'||tag==='SELECT'||el?.isContentEditable)return null;
    if(typeof modal!=='undefined'&&modal?.open)return null;
    if(typeof settingsOpen!=='undefined'&&settingsOpen)return null;
    if(page==='agent'||page==='bot'||page==='today'){
      const f=document.getElementById('agentForm');
      if(f)return resolveComposerMeta(f);
    }
    if(page==='session'){
      const f=document.getElementById('sessionFollowupForm')||document.getElementById('officeComposerForm');
      if(f)return resolveComposerMeta(f);
    }
    if(page==='office'){
      const f=document.getElementById('officeComposerForm');
      if(f)return resolveComposerMeta(f);
    }
    return null;
  }

  document.addEventListener('click',e=>{
    const pick=e.target?.closest?.('[data-composer-pick]');
    if(pick){
      const scope=pick.dataset.composerPick;
      closeAgentPlusMenu();
      const inputId=scope==='agent'?'agentImageFile':(scope==='followup'?'sessionFollowupFile':'sessionSupplementFile');
      const inp=document.getElementById(inputId);
      if(inp){inp.value='';inp.click();}
      return;
    }
    const rm=e.target?.closest?.('[data-composer-att-rm]');
    if(rm){
      e.preventDefault();
      e.stopPropagation();
      const scope=rm.dataset.composerAttRm;
      const aid=rm.dataset.attId;
      const scopeKey=rm.closest('[data-composer-att-strip]')?.dataset?.composerScopeKey||'';
      if(scope&&aid&&typeof removeComposerAttachment==='function')removeComposerAttachment(scope,aid,scopeKey);
      return;
    }
    const rmCtx=e.target?.closest?.('[data-composer-ctx-rm]');
    if(rmCtx){
      e.preventDefault();
      e.stopPropagation();
      const scope=rmCtx.dataset.composerCtxRm;
      const cid=rmCtx.dataset.ctxId;
      const scopeKey=rmCtx.closest('[data-composer-att-strip]')?.dataset?.composerScopeKey||'';
      if(scope&&cid&&typeof removeComposerCtxItem==='function')removeComposerCtxItem(scope,cid,scopeKey);
      return;
    }
    const turnJump=e.target?.closest?.('[data-turn-jump]');
    if(turnJump){
      e.preventDefault();
      const anchor=String(turnJump.dataset.turnJump||'').trim();
      if(anchor&&typeof jumpToTurnAnchor==='function')jumpToTurnAnchor(anchor,'sessionScroll');
    }
  });

  (function initSelectionQuoteBar(){
    if(typeof document==='undefined')return;
    let barEl=null;
    let pending=null;
    function hideBar(){
      pending=null;
      if(barEl)barEl.classList.remove('is-open');
    }
    function ensureBar(){
      if(barEl&&barEl.isConnected)return barEl;
      barEl=document.createElement('div');
      barEl.id='apQuoteSelectionBar';
      barEl.className='ap-quote-sel-bar';
      barEl.setAttribute('role','toolbar');
      barEl.setAttribute('aria-label','选中文本引用');
      barEl.innerHTML=`<button type="button" class="ap-quote-sel-btn" data-quote-sel-act="1">${ICONS.quoteReply}<span>引用追问</span></button>`;
      barEl.addEventListener('mousedown',e=>{
        e.preventDefault();
        e.stopPropagation();
      });
      barEl.addEventListener('click',e=>{
        const btn=e.target?.closest?.('[data-quote-sel-act]');
        if(!btn||!pending)return;
        const info=pending;
        hideBar();
        try{window.getSelection()?.removeAllRanges();}catch{}
        const hasFollowup=Boolean(document.getElementById('sessionFollowupForm'));
        const scope=hasFollowup?'followup':'supplement';
        if(typeof addComposerCtxItem==='function'){
          addComposerCtxItem(scope,{
            kind:'quote',
            round:info.round,
            role:info.role,
            title:info.title,
            label:`第 ${info.round} 轮 · ${info.excerpt.slice(0,48)}`,
            excerpt:info.excerpt,
            anchor:`ses-r-${info.round}`,
          },info.taskId);
          if(typeof syncComposerAttStripDom==='function')syncComposerAttStripDom(scope,info.taskId);
          toast(`已引用第 ${info.round} 轮选段`);
        }
        const inp=document.getElementById(hasFollowup?'sessionFollowupInput':'officeComposerInput');
        if(inp)inp.focus();
      });
      document.body.appendChild(barEl);
      return barEl;
    }
    function evaluateSelection(){
      const scrollEl=document.getElementById('sessionScroll');
      const tid=scrollEl?.dataset?.taskId||'';
      if(!scrollEl||!tid){hideBar();return;}
      const sel=window.getSelection?.();
      if(!sel||sel.isCollapsed||sel.rangeCount<1){hideBar();return;}
      const rawTxt=String(sel.toString()||'').replace(/\s+/g,' ').trim();
      if(rawTxt.length<2){hideBar();return;}
      const range=sel.getRangeAt(0);
      const common=range.commonAncestorContainer;
      const hostEl=(common&&common.nodeType===1?common:common?.parentElement)||null;
      if(!hostEl||!scrollEl.contains(hostEl)){hideBar();return;}
      const msgZone=hostEl.closest('.cf-prose, .theater-msg-body, .cf-user-pill');
      if(!msgZone){hideBar();return;}
      const roundHost=msgZone.closest('[data-turn-round], [data-turn-anchor^="ses-r-"]');
      let rno=Number(roundHost?.dataset?.turnRound||0);
      if(!rno&&roundHost?.dataset?.turnAnchor){
        const m=String(roundHost.dataset.turnAnchor).match(/^ses-r-(\d+)$/);
        if(m)rno=Number(m[1]);
      }
      if(!rno)rno=1;
      const role=msgZone.classList.contains('cf-user-pill')?'user':'assistant';
      const rect=range.getBoundingClientRect();
      if(!rect||(!rect.width&&!rect.height)){hideBar();return;}
      const el=ensureBar();
      pending={taskId:tid,round:rno,role,excerpt:rawTxt.slice(0,600),title:`第 ${rno} 轮选段`};
      el.classList.add('is-open');
      const bw=el.offsetWidth||104;
      const bh=el.offsetHeight||32;
      const vw=window.innerWidth||1200;
      const left=Math.max(10,Math.min(vw-bw-10,Math.round(rect.left+rect.width/2-bw/2)));
      const top=rect.top>bh+14?Math.round(rect.top-bh-8):Math.round(rect.bottom+8);
      el.style.left=left+'px';
      el.style.top=top+'px';
    }
    document.addEventListener('mouseup',()=>{setTimeout(evaluateSelection,10);});
    document.addEventListener('keyup',e=>{if(e.key==='Escape'){hideBar();return;}if(e.shiftKey)setTimeout(evaluateSelection,10);});
    document.addEventListener('scroll',hideBar,true);
    document.addEventListener('mousedown',e=>{if(barEl&&!barEl.contains(e.target))hideBar();});
  })();

  document.addEventListener('change',e=>{
    const t=e.target;
    if(!t)return;
    if(t.id==='browserAuthDefaultModePicker'){
      const modeVal=String(t.value||'ask_on_auth_wall').trim();
      api('/api/browser/auth-policy/save',{global_default_mode:modeVal},{localHost:true}).then(res=>{
        browserAuthPolicyState.global_default_mode=String(res?.global_default_mode||modeVal);
        if(Array.isArray(res?.rules))browserAuthPolicyState.rules=res.rules;
        toast('已更新默认浏览器登录态策略');
        if((settingsOpen||page==='settings')&&typeof render==='function')render();
      }).catch(err=>{
        toast(err?.message||'保存策略失败');
      });
      return;
    }
    if(t.id==='browserAuthLinePicker'){
      browserAuthPolicyState.selectedLine=String(t.value||'personal').trim()||'personal';
      return;
    }
    if(t.id==='agentImageFile'){
      if(t.files?.length&&typeof uploadComposerImageFiles==='function'){
        const meta=resolveComposerMeta(document.getElementById('agentForm'));
        if(meta)uploadComposerImageFiles(t.files,meta.scope,meta);
      }
      t.value='';
      return;
    }
    if(t.id==='sessionFollowupFile'){
      if(t.files?.length&&typeof uploadComposerImageFiles==='function'){
        const meta=resolveComposerMeta(document.getElementById('sessionFollowupForm'));
        if(meta)uploadComposerImageFiles(t.files,meta.scope,meta);
      }
      t.value='';
      return;
    }
    if(t.id==='sessionSupplementFile'){
      if(t.files?.length&&typeof uploadComposerImageFiles==='function'){
        const meta=resolveComposerMeta(document.getElementById('officeComposerForm'));
        if(meta)uploadComposerImageFiles(t.files,meta.scope,meta);
      }
      t.value='';
    }
  });

  document.addEventListener('paste',e=>{
    const meta=resolveComposerMeta(e.target);
    if(!meta)return;
    if(typeof handleComposerPasteEvent==='function'){
      handleComposerPasteEvent(e,{
        ...meta,
        targetEl:e.target instanceof Element?e.target:null,
        uploadFilesFn:files=>uploadComposerImageFiles(files,meta.scope,meta),
      });
      return;
    }
    if(typeof extractClipboardImageFiles!=='function'||typeof uploadComposerImageFiles!=='function')return;
    const files=extractClipboardImageFiles(e.clipboardData);
    if(!files.length)return;
    e.preventDefault();
    uploadComposerImageFiles(files,meta.scope,meta);
  });

  document.addEventListener('dragover',e=>{
    const form=e.target?.closest?.('#agentForm,#sessionFollowupForm,#officeComposerForm');
    if(!form)return;
    const types=Array.from(e.dataTransfer?.types||[]);
    if(types.includes('Files')||types.includes('text/uri-list')){
      e.preventDefault();
      form.classList.add('is-dragover');
    }
  });

  document.addEventListener('dragleave',e=>{
    const form=e.target?.closest?.('#agentForm,#sessionFollowupForm,#officeComposerForm');
    if(form&&!form.contains(e.relatedTarget))form.classList.remove('is-dragover');
  });

  document.addEventListener('drop',e=>{
    const form=e.target?.closest?.('#agentForm,#sessionFollowupForm,#officeComposerForm');
    if(!form)return;
    form.classList.remove('is-dragover');
    const meta=resolveComposerMeta(form);
    if(!meta)return;
    if(typeof handleComposerDropEvent==='function'){
      handleComposerDropEvent(e,{
        ...meta,
        uploadFilesFn:files=>uploadComposerImageFiles(files,meta.scope,meta),
      });
      return;
    }
    if(typeof extractDropImageFiles!=='function'||typeof uploadComposerImageFiles!=='function')return;
    const files=extractDropImageFiles(e.dataTransfer);
    if(!files.length)return;
    e.preventDefault();
    uploadComposerImageFiles(files,meta.scope,meta);
  });
})();

(()=>{
  let lastSessions=[];
  let lastPolicy={allow_view:true,allow_control:true,local_yield:true};
  let busy=false;

  function removeBanner(){
    const el=document.getElementById('apLiveStageDesktopBanner');
    if(el)el.remove();
  }

  function renderBanner(summary){
    const count=Number(summary?.active_count||0);
    const sessions=Array.isArray(summary?.sessions)?summary.sessions:[];
    const policy=summary?.policy||{allow_view:true,allow_control:true,local_yield:true};
    lastSessions=sessions;
    lastPolicy=policy;
    if(count<=0||!sessions.length){
      removeBanner();
      return;
    }
    const host=document.getElementById('workspace')||document.body;
    if(!host)return;
    let bar=document.getElementById('apLiveStageDesktopBanner');
    if(!bar){
      bar=document.createElement('div');
      bar.id='apLiveStageDesktopBanner';
      bar.className='ap-ls-desktop-banner';
      bar.setAttribute('role','status');
      bar.setAttribute('aria-live','polite');
      bar.innerHTML=
        '<span class="ap-ls-dot" aria-hidden="true"></span>'
        +'<span class="ap-ls-label"></span>'
        +'<button type="button" class="ap-ls-btn" data-ls-act="toggle-control"></button>'
        +'<button type="button" class="ap-ls-btn is-danger" data-ls-act="disconnect">断开</button>';
      bar.addEventListener('click',async ev=>{
        const btn=ev.target?.closest?.('button[data-ls-act]');
        if(!btn||busy)return;
        const act=btn.dataset.lsAct;
        busy=true;
        try{
          if(act==='toggle-control'){
            const nextCtrl=!lastPolicy.allow_control;
            const res=await api('/api/live-stage/policy',{allow_control:nextCtrl});
            if(res)renderBanner(res);
          }else if(act==='disconnect'){
            await Promise.allSettled(
              lastSessions.map(s=>s?.session_id?api('/api/live-stage/stop',{session_id:s.session_id}):Promise.resolve())
            );
            removeBanner();
          }
        }catch{}
        finally{busy=false;}
      });
      host.appendChild(bar);
    }
    const first=sessions[0]||{};
    const title=String(first.window_title||((first.mode==='window')?'单窗口':'全屏桌面')).slice(0,28);
    const dot=bar.querySelector('.ap-ls-dot');
    const label=bar.querySelector('.ap-ls-label');
    const toggleBtn=bar.querySelector('button[data-ls-act="toggle-control"]');
    const allowCtrl=policy.allow_control!==false;
    if(dot)dot.classList.toggle('is-paused',!allowCtrl);
    if(label){
      label.textContent=(allowCtrl?'手机正在控屏 · ':'手机正在观看 · ')+title;
    }
    if(toggleBtn){
      toggleBtn.textContent=allowCtrl?'暂停控屏':'恢复控屏';
    }
  }

  async function pollLiveStageDesktopBanner(){
    if(document.hidden||window.innerWidth<720)return;
    if(typeof activePeerId!=='undefined'&&activePeerId)return;
    try{
      const res=await fetch('/api/live-stage/status',{credentials:'same-origin'});
      if(!res.ok){
        removeBanner();
        return;
      }
      const data=await res.json();
      renderBanner(data);
    }catch{}
  }

  setTimeout(pollLiveStageDesktopBanner,1800);
  setInterval(pollLiveStageDesktopBanner,5000);
  document.addEventListener('visibilitychange',()=>{
    if(!document.hidden)pollLiveStageDesktopBanner();
  });
})();
