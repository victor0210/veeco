'use strict';
const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs'), vm=require('node:vm'),path=require('node:path');
const file=n=>fs.readFileSync(path.join(__dirname,'../static',n+'.js'),'utf8');
const app=file('app'),native=file('native_bridge');
function slice(src,a,b){const i=src.indexOf(a),j=src.indexOf(b,i+1);assert(i>=0&&j>i,a);return src.slice(i,j);}
const common=slice(app,'function isLocalOnlyApiPath','function getActivePeerRecord')+
             slice(app,'function bindArtifactPreviewSource','function buildArtifactPreviewBodyHtml');
const inline=slice(app,'async function openArtifactPreviewInline','// Match the decimal GB');
const notify=slice(app,'function notifyNativeTaskTransitions','\nif(typeof window');
function testContext(){
  const c={activePeerId:'mini',artifactPreviewSequence:0,ctxFilePreview:null,ctxFileViewMode:'',URLSearchParams,
    peersOverviewState:{lastAt:Date.now(),loaded:true},artLibItems:[],sessionTaskDetail:null,
    document:{hidden:true,getElementById:()=>null},page:'bot',esc:String,api:async()=>null,
    rendered:[],renderInlineFilePreviewPane(r){c.rendered.push(r)},toast:()=>{},window:{apliotNative:{isNative:true}},
    nativeNotificationKeys:new Set(),_buildAttentionDigest:()=>'',notifyNativeNotchRefresh:()=>{}};
  vm.runInNewContext(common+inline+notify,c);
  return c;
}
const fixture=(content='hello')=>({meta:{id:'same',name:'board.md',download_url:'/api/artifact/same/raw?download=1',abs_path:'/Users/mini/board.md'},kind:'markdown',content});
test('remote artifact captures source for raw and download on switch, local keeps native path',()=>{
  const c=testContext(),r=c.bindArtifactPreviewSource(fixture(),'mini');
  c.activePeerId='air';
  assert.equal(r.meta.download_url,'/api/peers/mini/proxy/api/artifact/same/raw?download=1');
  assert.equal(r.meta.abs_path,undefined);
  const local=c.bindArtifactPreviewSource(fixture(),'');
  assert.equal(local.meta.download_url,'/api/artifact/same/raw?download=1');
  assert.equal(local.meta.abs_path,'/Users/mini/board.md');
});
test('same artifact id late response from previous device is ignored; active response retains source',async()=>{
  const c=testContext(),releases=[];
  c.api=(url,payload,opts)=>new Promise(resolve=>releases.push({resolve,opts}));
  const a=c.openArtifactPreviewInline('same');
  c.activePeerId='air';
  const b=c.openArtifactPreviewInline('same');
  assert.equal(releases[0].opts.peerId,'mini');
  assert.equal(releases[1].opts.peerId,'air');
  releases[1].resolve(fixture('air output'));await b;
  releases[0].resolve(fixture('mini stale'));await a;
  assert.equal(c.rendered.length,1);
  assert.equal(c.ctxFilePreview.res.content,'air output');
  assert.match(c.ctxFilePreview.res.meta.download_url,/\/peers\/air\//);
});
test('late response same device same id cannot overwrite newer response',async()=>{
  const c=testContext(),releases=[];
  c.api=()=>new Promise(resolve=>releases.push(resolve));
  const a=c.openArtifactPreviewInline('same'),b=c.openArtifactPreviewInline('same');
  releases[1](fixture('new'));await b;releases[0](fixture('old'));await a;
  assert.equal(c.rendered.length,1);assert.equal(c.ctxFilePreview.res.content,'new');
});
test('failed remote preview explicitly displays error and never opens local path',async()=>{
  const c=testContext();
  c.api=async()=>{throw Error('403 forbidden')};
  await c.openArtifactPreviewInline('same');
  assert.match(c.ctxFilePreview.error,/403/);assert.equal(c.rendered.length,0);
});
test('timeout, denial, stale cached online and current online are distinct',()=>{
  const c=testContext();
  const p={status:'online',checked_at:Date.now()/1000};
  assert.equal(c.peerReachability(p).status,'online');
  assert.equal(c.peerReachability({...p,status:'timeout'}).status,'timeout');
  assert.equal(c.peerReachability({...p,status:'unauthorized'}).status,'unauthorized');
  assert.equal(c.peerReachability({...p,status:'unreachable'}).status,'unreachable');
  assert.equal(c.peerReachability({...p,checked_at:Date.now()/1000-31}).status,'stale');
  c.peersOverviewState.failed=true;
  assert.equal(c.peerReachability(p).status,'stale');
  assert.notEqual(c.peerReachability(p).dot,'is-ok');
});
test('notification dedupe includes source, kind, task id, revision and status',async()=>{
  const c=testContext(),calls=[];
  c.window.apliotNative.notify=async(...x)=>calls.push(x);
  const previous={tasks:[{id:'same',status:'running'}]},
        next={tasks:[{id:'same',status:'done',revision:7,title:'same title'}]};
  c.notifyNativeTaskTransitions(previous,next,'mini');c.notifyNativeTaskTransitions(previous,next,'mini');
  c.notifyNativeTaskTransitions(previous,next,'air');
  c.notifyNativeTaskTransitions(previous,{tasks:[{...next.tasks[0],revision:8}]},'air');
  assert.equal(calls.length,3);assert.equal(calls[0][3].peerId,'mini');assert.equal(calls[1][3].peerId,'air');
  assert.equal(calls[2][3].revision,'8');
});
test('click old remote notification while viewing same-id task on local opens original device only',async()=>{
  const opened=[],messages=[],apiCalls=[];
  const ctx={activePeerId:'',loadedStatePeer:'',data:{tasks:[{id:'same'}]},
    window:{},console,refresh:async()=>{},
    toast:m=>messages.push(m),api:async(p,_b,o)=>{apiCalls.push(o.peerId);return {id:'same'}},
    async switchActivePeer(peer){ctx.activePeerId=peer;ctx.loadedStatePeer=peer;return true;},
    async openTaskInBotWorkspace(kind,id){opened.push([ctx.activePeerId,kind,id]);return true;}};
  vm.runInNewContext(slice(native,'  window.__apliotNativeNavigateTask =','\n  window.__apliotNative'),ctx);
  await ctx.window.__apliotNativeNavigateTask('same','task','mini','7');
  assert.deepEqual(opened,[['mini','task','same']]);
  assert.deepEqual(apiCalls,['mini']);
  ctx.switchActivePeer=async()=>false;
  await ctx.window.__apliotNativeNavigateTask('same','task','air','7');
  assert.equal(opened.length,1);assert.match(messages.at(-1),/原设备/);
});

test('registered audio renders real controls and source-fixed URL; markdown uses renderer',()=>{
  const c=testContext();
  c.renderOfficeRichText=(flow,md)=>{assert.equal(flow,'brief');assert.equal(md,'# Result');return '<h1>Result</h1>';};
  c.formatBytes=String;
  vm.runInNewContext(slice(app,'function buildArtifactPreviewBodyHtml','let _ctxWsSearchTimer'),c);
  const audio=c.bindArtifactPreviewSource({kind:'audio',meta:{name:'silence.wav',raw_url:'/api/artifact/same/raw'},url:'/api/artifact/same/raw'},'mini');
  c.activePeerId='air';
  const html=c.buildArtifactPreviewBodyHtml(audio);
  assert.match(html,/<audio[^>]*controls[^>]*src="\/api\/peers\/mini\/proxy\/api\/artifact\/same\/raw"/);
  assert.doesNotMatch(html,/autoplay|file:\/\//);
  const md=c.buildArtifactPreviewBodyHtml({kind:'markdown',meta:{},content:'# Result'});
  assert.match(md,/<h1>Result<\/h1>/);
});

test('html preview uses sandboxed iframe and peerAssetUrl; video uses controls',()=>{
  const c=testContext();
  c.formatBytes=String;
  vm.runInNewContext(slice(app,'function buildArtifactPreviewBodyHtml','let _ctxWsSearchTimer'),c);
  const htmlArt=c.bindArtifactPreviewSource({
    kind:'html',
    preview_url:'/api/artifact/h1/html-preview',
    meta:{id:'h1',name:'comparison.html',preview_url:'/api/artifact/h1/html-preview',download_url:'/api/artifact/h1/raw?download=1'},
  },'mini');
  c.activePeerId='air';
  const rendered=c.buildArtifactPreviewBodyHtml(htmlArt);
  assert.match(rendered,/<iframe[^>]*sandbox=""[^>]*src="\/api\/peers\/mini\/proxy\/api\/artifact\/h1\/html-preview"/);
  assert.equal(htmlArt.meta.download_url,'/api/peers/mini/proxy/api/artifact/h1/raw?download=1');
  const vidArt=c.bindArtifactPreviewSource({
    kind:'video',
    url:'/api/artifact/v1/raw',
    meta:{id:'v1',name:'clip.mp4',raw_url:'/api/artifact/v1/raw'},
  },'mini');
  const vHtml=c.buildArtifactPreviewBodyHtml(vidArt);
  assert.match(vHtml,/<video[^>]*controls[^>]*src="\/api\/peers\/mini\/proxy\/api\/artifact\/v1\/raw"/);
});

test('relative markdown link resolves via task artifact-resolve and never falls back on unbound remote',async()=>{
  const calls=[],toasts=[],opened=[];
  const c=testContext();
  c.activePeerId='mini';
  c._srcPreviewSeq=0;
  c.data={lines:[{id:'veeco',context:{root_path:''}}]};
  c.resolveActiveProjectLine=()=>'veeco';
  c.toast=m=>toasts.push(m);
  c.openArtifactPreviewInline=async(id,peer)=>{opened.push(['inline',id,peer]);};
  c.openArtifactPreviewModal=async(id,act,peer)=>{opened.push(['modal',id,peer]);};
  c.openWorkspaceFilePreviewInline=async()=>{throw new Error('must not call workspace preview');};
  c.api=async(url,_b,opts)=>{calls.push([url,opts?.peerId]);return {ok:true,artifact:{id:'wav1'}};};
  vm.runInNewContext(slice(app,'async function openSourceFilePreview','function getCtxReviewWrapPref'),c);
  const trig={closest:sel=>sel==='dialog.art-modal'?{dataset:{artifactTask:'t1',artifactPeer:'mini',artifactRelPath:'docs/report.md',artifactRound:'1',artifactId:'rep1'}}:null};
  await c.openSourceFilePreview('../samples/silence.wav',0,0,'veeco',{triggerEl:trig});
  assert.equal(calls.length,1);
  assert.match(calls[0][0],/\/api\/task\/t1\/artifact-resolve\?/);
  assert.match(calls[0][0],/path=..%2Fsamples%2Fsilence\.wav/);
  assert.equal(calls[0][1],'mini');
  assert.deepEqual(opened,[['modal','wav1','mini']]);
  // 409 error stops cleanly with toast and no workspace fallback
  c.api=async()=>{const e=new Error('存在多个同名产物');e.status=409;throw e;};
  await c.openSourceFilePreview('dup.wav',0,0,'veeco',{triggerEl:trig});
  assert.equal(toasts.at(-1),'存在多个同名产物');
});

test('views parseLocalSourceRef allows ../ and audio/video extensions only in explicit markdown links',()=>{
  const viewsSrc=file('views');
  const ctx={WEB_TLDS:new Set(['ai','io','com','org','net','app']),data:{lines:[]}};
  vm.runInNewContext(slice(viewsSrc,'const LOCAL_SRC_EXTS=','function renderSourceFileChip'),ctx);
  assert.equal(ctx.parseLocalSourceRef('../samples/silence.wav',{allowRelative:true,requireDir:false}),null);
  const ok=ctx.parseLocalSourceRef('../samples/silence.wav',{allowRelative:true,requireDir:false,allowParentRel:true});
  assert.equal(ok.fileName,'silence.wav');
  const okEnc=ctx.parseLocalSourceRef('samples/%E9%9F%B3%E9%A2%91.mp4',{allowRelative:true,requireDir:false,allowParentRel:true});
  assert.equal(okEnc.fileName,'音频.mp4');
  assert.equal(ctx.parseLocalSourceRef('%6aavascript:alert(1)',{allowRelative:true,requireDir:false,allowParentRel:true}),null);
});
