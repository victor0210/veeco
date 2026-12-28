'use strict';
const {test}=require('node:test');
const assert=require('node:assert/strict');
const vm=require('node:vm');
const fs=require('node:fs');
const {randomUUID}=require('node:crypto');
const source=fs.readFileSync(require('node:path').join(__dirname,'../static/app.js'),'utf8');
const js=source.slice(source.indexOf('const pendingWrites='),source.indexOf('async function apiTransport('));
const endpoints=[
  ['/api/agent/chat',{message:'fixture',thread_id:'thread'}],
  ['/api/task/action',{id:'task',action:'material',body:'fixture'}],
  ['/api/task/followup',{id:'task',prompt:'fixture'}],
  ['/api/task/queue/add',{id:'task',text:'fixture'}],
  ['/api/task/queue/steer',{id:'task',msg_id:'item'}],
  ['/api/candidate/run',{title:'fixture',request_id:'create'}],
];
function client(transport,storage=new Map()){
  const ctx={activePeerId:'mini',toast(){},crypto:{randomUUID},setTimeout:f=>f(),
    sessionStorage:{getItem:k=>storage.get(k),setItem:(k,v)=>storage.set(k,v)},apiTransport:transport};
  vm.runInNewContext(js,ctx);
  return ctx;
}
for(const [path,payload] of endpoints){
  test(path+' duplicate click + lost ack + switch device',async()=>{
    const calls=[];
    const c=client(async(url,body,opts)=>{
      calls.push([url,body.request_id,opts.peerId]);
      if(url===path)throw Error('lost ack');
      return {status:'accepted',result:{id:'original'}};
    });
    const first=c.api(path,payload),second=c.api(path,payload);
    c.activePeerId='air';
    assert.equal((await first).id,'original');
    assert.equal((await second).id,'original');
    assert.ok(calls[0][1]);
    assert.deepEqual(calls,[[path,calls[0][1],'mini'],['/api/send/receipt',calls[0][1],'mini']]);
  });
  test(path+' retry after reload uses original ID and revision',async()=>{
    const writes=[],storage=new Map();
    const transport=async(url,body)=>{
      if(url!==path)return {status:'missing'};
      writes.push(body);
      if(writes.length===1)throw Error('timeout');
      return {id:'ok'};
    };
    await assert.rejects(client(transport,storage).api(path,{...payload,revision:2}),/核对/);
    await client(transport,storage).api(path,{...payload,revision:3});
    assert.equal(writes.length,2);
    assert.equal(writes[0].request_id,writes[1].request_id);
    assert.equal(writes[1].revision,2);
  });
  test(path+' pending or unreachable peer never blindly replays',async()=>{
    let writes=0;
    const c=client(async url=>{
      if(url!==path)return {status:'pending'};
      writes++;throw Error('disconnected');
    });
    await assert.rejects(c.api(path,payload),/核对/);
    await assert.rejects(c.api(path,payload),/核对/);
    assert.equal(writes,1);
  });
}

const ackSource=source.slice(source.indexOf('  const acknowledgeDraft=()=>'),source.indexOf('  const commitAttachments=',source.indexOf('  const acknowledgeDraft=()=>')));
for(const scenario of ['accepted','edited','retyped','peer','other-thread','button']){
  test('chat draft acknowledgement '+scenario,()=>{
    const input={value:scenario==='edited'?'next':'sent',dataset:{draftScope:'thread:a'}};
    let saved=input.value;
    const ctx={input,document:{getElementById:()=>input},fromButton:scenario==='button',
      activePeerId:scenario==='peer'?'air':'mini',sendPeer:'mini',isBotMode:false,
      activeThread:{id:scenario==='other-thread'?'b':'a'},optimisticThread:{id:'a'},creatingNew:false,
      agentScopeKey:'thread:a',draftKey:'k',agentDraftEdits:new Map([['k',['edited','retyped'].includes(scenario)?2:1]]),
      editAtSend:1,snapshot:'sent',rawMsg:'sent',loadAgentScopeDraft:()=>saved,
      clearAgentScopeDraft:()=>{saved='';},syncComposerTextareaHeight(){},
      _AGENT_SCOPE_DRAFTS_LS_KEY:'drafts',_loadJsonStorage:()=>({k:{text:saved}}),
      _saveBoundedDraftMap:(key,id,value)=>{assert.equal(id,'k');saved=value;}};
    vm.runInNewContext(ackSource+'\nacknowledgeDraft();',ctx);
    assert.equal(input.value,scenario==='accepted'?'':scenario==='edited'?'next':'sent');
    assert.equal(saved,['accepted','peer','other-thread'].includes(scenario)?'':input.value);
  });
}

test('C069 legacy server without receipt support never repeats an ambiguous write',async()=>{
  let writes=0;
  const c=client(async path=>{
    if(path==='/api/send/receipt')throw Object.assign(Error('legacy'),{status:404});
    writes++;throw Error('timeout');
  });
  for(let i=0;i<2;i++)await assert.rejects(c.api('/api/task/followup',{id:'A',prompt:'msg'}),/核对/);
  assert.equal(writes,1);
});
