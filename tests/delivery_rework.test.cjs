'use strict';
const {test}=require('node:test');
const assert=require('node:assert/strict');
const vm=require('node:vm');
const file=name=>require('node:fs').readFileSync(require('node:path').join(__dirname,'../static/'+name+'.js'),'utf8');
const app=file('app'),slash=file('slash_plan'),agent=file('agent');
function slice(src,start,stop){
  const a=src.indexOf(start),b=src.indexOf(stop,a+1);
  assert.ok(a>=0&&b>a,start);return src.slice(a,b);
}
const logic=slice(app,'function _loadJsonStorage','function _saveJsonStorage')+
  slice(app,'const _TASK_DRAFT_STORAGE_PREFIX','async function refreshCliModelsForPopover')+
  'async function submit(f){'+slice(app,"if(f.id==='officeBriefingReplyForm'){","if(f.id==='officeOmniForm'){")+'}'+
  'async function command(cmd,ctx,arg){'+slice(slash,"if (cmd === 'queue')","if (cmd === 'stop')")+
  slice(slash,"if (cmd === 'plan')","const firstLine = arg.split")+'}}';
function harness(){
  const task={id:'A',status:'running',line:'personal',revision:1,flow:'quick'};
  const box={value:'sent',form:{dataset:{taskId:'A'}}},alerts=[],calls=[];
  const ctx={box,task,calls,alerts,data:{tasks:[task]},officeState:{taskDetail:task},line:'personal',page:'office',
    activePeerId:'mini',sessionTarget:null,editingTask:null,sessionTaskDetail:task,_apQueueCollapsedTasks:new Set(),
    document:{getElementById:()=>box},render(){},scheduleNextRefresh(){},syncComposerTextareaHeight(){},toast:m=>alerts.push(m),
    api:async(path,body)=>{
      if(path==='/api/task/A')return task;
      if(path==='/api/state')throw Error('offline');
      calls.push([path,body.action]);return {};
    }};
  vm.runInNewContext(logic,ctx);
  return ctx;
}
for(const cmd of ['plan','queue','steer']){
  test('C073 /'+cmd+' refresh failure follows a single committed write',async()=>{
    const c=harness();
    await c.command(cmd,{taskId:'A',followupTaskId:'A',source:'officeBriefing'},'sent');
    assert.equal(c.calls.length,1);
    assert.equal(c.box.value,'');
    assert.match(c.alerts.at(-1),/已.*刷新失败/);
  });
}
test('C073 briefing keeps acknowledgement on refresh error',async()=>{
  const c=harness();c.task.status='done';
  await c.submit({id:'officeBriefingReplyForm',dataset:{taskId:'A'},elements:{body:c.box},querySelectorAll:()=>[]});
  assert.equal(c.calls.length,1);
  assert.equal(c.box.value,'');
  assert.match(c.alerts.at(-1),/已发送.*刷新失败/);
});
test('C071 retry only resume and preserve new typing',async()=>{
  const c=harness();c.task.status='paused';
  const api=c.api;
  c.api=async(path,payload)=>{
    if(payload?.action==='resume'){
      c.calls.push([path,'resume']);
      if(c.calls.length===2)throw Error('resume rejected');
      c.box.value='new';return {};
    }
    return api(path,payload);
  };
  await c.submitOfficeSupplement('A','sent');
  assert.equal(c.box.value,'');
  assert.match(c.alerts.at(-1),/恢复执行失败/);
  await c.submitOfficeSupplement('A','');
  assert.deepEqual(c.calls.map(x=>x[1]),['material','resume','resume']);
  assert.equal(c.box.value,'new');
});
test('C087 waiting and approval states preserve complete history entry',()=>{
  const c={data:{},esc:String};
  vm.runInNewContext(slice(agent,'function renderDeliveryHistory','function renderTaskCoreConversation'),c);
  for(const [reason,label] of [['plan_confirm','需要你确认方案'],['agent_question','需要你回答问题'],['peer_inquiry:agent','无需操作']]){
    const html=c.renderDeliveryHistory({id:'A',status:'waiting',reason},{turns:[{role:'assistant',text:'report'}]});
    assert.ok(html.includes(label));assert.match(html,/reporthistory/);
  }
});
test('same bot and task ids on different devices have independent attachment and reference buckets',()=>{
  const c={activePeerId:'mini'};
  vm.runInNewContext(slice(app,'function composerPeer','function captureSubmission')+
    slice(file('views'),'function resolveComposerBucketKey','function _hydrateComposerStoresOnce'),c);
  for(const [scope,key] of [['agent','bot:global'],['agent','thread:A'],['supplement','A']]){
    c.activePeerId='mini';
    const mini=c.resolveComposerBucketKey(scope,key);
    assert.equal(c.resolveComposerBucketKey(scope,mini),mini);
    c.activePeerId='air';
    assert.notEqual(c.resolveComposerBucketKey(scope,key),mini);
  }
});
