import fs from 'node:fs';
import vm from 'node:vm';
import assert from 'node:assert/strict';
import {randomUUID} from 'node:crypto';
const s=fs.readFileSync('static/app.js','utf8');
function part(a,b){const i=s.indexOf(a),j=s.indexOf(b,i+1);assert(i>=0&&j>i);return s.slice(i,j)}
const script=part('function _loadJsonStorage','function _saveJsonStorage')+
 part('const _TASK_DRAFT_STORAGE_PREFIX','function isTaskResumable')+
 part('const pendingWrites=','async function apiTransport(')+
 part('const agentDraftEdits=','function _buildAttentionDigest')+
 part('async function submitOfficeSupplement','async function refreshCliModelsForPopover')+
 'async function submit(f){'+part("if(f.id==='sessionFollowupForm'){","if(f.id==='officeBriefingReplyForm'){")+'}'+
 'async function queue(cmd,key){switch(cmd){'+part("case 'queuecompose':","case 'queueedit':")+'}}'+
 'function edited(){agentDraftEdits.set(taskDraftKey("thread:A"),Symbol());}';
function storage(){const map=new Map();return {getItem:k=>map.get(k),setItem:(k,v)=>map.set(k,v),removeItem:k=>map.delete(k)}}
const paths=['agent/chat','candidate/run','task/followup','task/action','task/queue/add','task/queue/steer'];
const noop=()=>{};
async function check(group,n){
 const path='/api/'+paths[group],agent=group<2,steer=group===5;
 const task={id:'A',flow:'quick',status:'running',revision:1,queued_messages:[{id:'queued'}]};
 const state={tasks:[task]},thread={id:'A',line:'personal',messages:[]};
 const att={items:[{id:'old'}]},refs={items:[{kind:'task_ref',taskId:'ref'}]};
 const inputId=agent?'agentInput':group===2?'sessionFollowupInput':'officeComposerInput';
 const form={id:group===2?'sessionFollowupForm':'officeComposerForm',dataset:{originTask:'A',taskId:'A'},classList:{add:noop,remove:noop},querySelector:()=>null,querySelectorAll:()=>[],elements:{}};
 let box={id:inputId,form,dataset:{draftScope:'thread:A'},value:steer?'independent':'sent'};
 form.elements.body=box;
 let committed=0,queries=0,ids=[],alerts=[],stage=0,release;
 const wait=new Promise(r=>release=r);
 const localStorage=storage(),sessionStorage=storage();
 const result={id:'A',thread,state,interrupted:false};
 const transport=async(url,body,opts)=>{
   if(url==='/api/send/receipt'){
     queries++;assert.equal(opts.peerId,'mini');assert.equal(body.request_id,ids[0]);
     if(n===11&&!stage)throw Error('offline');
     return committed?{status:'accepted',result}:{status:'missing'};
   }
   if(url===path){
     ids.push(body.request_id);assert.equal(opts.peerId,'mini');
     await wait;
     if(n===2)throw Object.assign(Error('rejected'),{status:409});
     if(n===4&&!stage)throw Error('timeout');
     committed++;
     if(n===3||n===11)throw Error('response lost');
     return result;
   }
   if(url==='/api/state'){if(n===10)throw Error('refresh failed');return state;}
   if(url==='/api/task/A')return task;
   throw Error('unexpected '+url);
 };
 function client(){
   const ctx={document:{getElementById:id=>id===inputId?box:null},window:{},localStorage,sessionStorage,apiTransport:transport,
     crypto:{randomUUID},activePeerId:'mini',setTimeout:fn=>fn(),page:agent?'agent':'session',data:state,activeThread:thread,line:'personal',
     sessionTarget:{kind:'task',id:'A'},sessionTaskDetail:task,sessionTab:'',editingTask:null,officeState:{},autoAckRecent:new Set(),
     _taskStreamTid:'',_chatUserScrolledUp:false,render:noop,scrollChatBottom:noop,scrollSessionPane:noop,clearWorkStreamOpen:noop,
     scheduleNextRefresh:noop,syncComposerTextareaHeight:noop,notifyNativeNotchRefresh:noop,recordLastExecSelection:noop,
     clearNewChatDraftAfterSend:noop,saveNewChatDraft:noop,toast:m=>alerts.push(m),getComposerAttBucket:()=>att,
     getComposerCtxBucket:()=>refs,getComposerCtxItems:()=>refs.items,trackMaterials:()=>{if(n===10)throw Error('refresh failed')},
     openSession:noop,fetchAppState:()=>transport('/api/state'),_stateEtag:'',_lastRenderedStateEtag:'',refresh:async()=>{}};
   vm.runInNewContext(script,ctx);
   return ctx;
 }
 let c=client();
 function save(){if(agent){c.edited();c.saveAgentScopeDraft('thread:A',box.value)}else c.saveTaskComposerDraft('A',box.value)}
 save();
 const send=async()=>{
   try{
    const opts={scopeKey:'thread:A',attachments:[...att.items]};
    if(agent)return await c[group?'dispatchNewSessionTask':'sendAgentMessage']('sent',opts);
    if(group<=3)return await c.submit({...form,dataset:{...form.dataset}});
    await c.queue(steer?'queuesteer':'queuecompose',steer?'A:queued':'A');
   }catch(e){if(!/rejected|核对/.test(e.message))throw e;alerts.push(e.message)}
 };
 const ops=[send()];
 if(n===5)ops.push(send(),send());
 await new Promise(setImmediate);
 assert.ok(ids.length,'no write '+alerts.join());
 if(n===1){box={...box};form.elements.body=box}
 if(n===6){box.value='next';save();att.items.push({id:'next'})}
 if(n===7){box.value='';save();box.value='sent';save()}
 if(n===8||n===9){
   if(n===9)c.activePeerId='air';
   else {c.activeThread={id:'B',line:'personal'};c.sessionTarget={id:'B'};c.sessionTaskDetail={id:'B'}}
   box={...box,form:{dataset:{taskId:'B',originTask:'B'}},value:'other',dataset:{draftScope:n===9?'thread:A':'thread:B'}};
   if(n===9)save();
 }
 release();await Promise.all(ops);
 if(n===4||n===11){stage=1;c=client();await send()}
 const expected=[8,9].includes(n)?'other':n===6?'next':n===7?'sent':steer?'independent':n===2?'sent':'';
 const draft=agent?c.loadAgentScopeDraft('thread:A'):c.loadTaskComposerDraft('A');
 assert.equal(box.value,expected,JSON.stringify({value:box.value,expected,alerts}));
 if(n!==8)assert.equal(draft,expected,'stored draft mismatch '+draft);
 if(n===8)assert.equal(draft,steer?'independent':'');
 if(!steer&&n!==2){
   assert.ok(!att.items.some(x=>x.id==='old'),'submitted attachment not removed');
   assert.ok(!refs.items.some(x=>x.taskId==='ref'),'submitted reference not removed');
 }
 if(n===1){const reloaded=client();assert.equal(agent?reloaded.loadAgentScopeDraft('thread:A'):reloaded.loadTaskComposerDraft('A'),expected)}

 if(n===2){assert.equal(att.items[0].id,'old');assert.equal(refs.items[0].taskId,'ref');assert.ok(alerts.some(x=>x.includes('rejected')))}
 if(n===6)assert.ok(att.items.some(x=>x.id==='next'));
 if(n===10)assert.ok(alerts.some(x=>x.includes('刷新失败')),JSON.stringify(alerts));
 if([3,4,11].includes(n))assert.ok(queries);
 assert.equal(committed,n===2?0:1);assert.equal(ids.length,n===4?2:1);assert.equal(new Set(ids).size,1);assert.ok(ids[0]);
 return {path,ids,committed,queries,value:box.value,draft,attachments:att.items.map(x=>x.id),refs:refs.items.map(x=>x.taskId),alerts};
}
for(let group=0;group<6;group++)for(let n=1;n<=11;n++){
 const id='C'+String(group*11+n).padStart(3,'0');
 try{console.log(JSON.stringify({id,pass:true,...await check(group,n)}))}
 catch(e){process.exitCode=1;console.log(JSON.stringify({id,pass:false,error:e.stack.slice(0,420)}))}
}
