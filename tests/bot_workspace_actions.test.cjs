'use strict';

const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

function chat() {
  const source = name => fs.readFileSync(path.join(__dirname, '..', 'static', name), 'utf8');
  const ctx = vm.createContext({ data: {}, activePeerId: '', crypto:require('node:crypto') });
  vm.runInContext(source('bot.js'), ctx);
  const app = source('app.js');
  vm.runInContext(app.slice(app.indexOf('const agentDraftEdits='),
    app.indexOf('async function dispatchNewSessionTask(')), ctx);
  const input = { value: '尚未发出的草稿' };
  const calls = [], cleared = [];
  Object.assign(ctx, {
    taskDraftKey: id=>id, loadAgentScopeDraft: ()=>'', page: 'bot', activeThread: null, isChatSending: false, agentChatAbort: null, _chatUserScrolledUp: false,
    document: { getElementById: id => id === 'agentInput' ? input : null },
    resolveBotComposerExec: () => ({ agent: 'codex', params: {} }),
    setBotThinkingPhase: undefined, clearBotThinkingState: undefined, loadBotWorkspace: undefined,
    loadBotOverview: undefined, render() {}, scrollChatBottom() {}, trackMaterials() {}, syncComposerTextareaHeight() {},
    _botIsNarrow: () => false, _getActiveBotMember: () => ({ name: 'Vixi', id: 'master', is_master: true }),
    _getBotGroupMembers: () => [], _isBotThinkingMatch: () => false, _syncBotWorkMotionTicker() {},
    _resolveBotWorkMotionState: () => ({}), _renderBotMascot: () => '', _applyBotDesktopTitlebar() {},
    _resolveBotOnboardingViewState: () => ({ mode: 'ready' }),
    _renderBotInlineOnboardingHtml: () => '', _renderPillComposerDockHtml: () => '',
    getComposerCtxItems: () => [{ kind: 'task_ref', taskId: 'unsent' }],
    appendComposerCtxToText: text => text + ' 草稿引用',
    clearComposerCtxItems() { cleared.push('context'); },
    clearComposerAttachments() { cleared.push('attachments'); },
    toast(msg) { throw new Error(msg); },
    async api(endpoint, body) {
      calls.push({ endpoint, body });
      return { thread: { id: 'demo' }, state: {} };
    },
  });
  const bot = vm.runInContext('botState', ctx);
  bot.thread = { id: 'demo' };
  bot.draftInput = input.value;
  const html = ctx._renderFreeChatRightHtml();
  const buttons = Array.from(html.matchAll(/<button [^>]*data-cmd="botquickpulse"[^>]*>/g), ([tag]) => ({
    dataset: { pulse: tag.match(/data-pulse="([^"]+)"/)[1],
      workspaceAction: tag.match(/data-workspace-action="([^"]+)"/)[1] },
  }));
  const start = app.indexOf("  if(f.id==='agentForm'){");
  const end = app.indexOf("  if(f.id==='sessionFollowupForm'){", start);
  const submit = vm.runInContext(`(async f => { ${app.slice(start, end)} })`, ctx);
  const submitBot = text => submit({
    id: 'agentForm', dataset: { botComposer: '1' }, querySelector: () => input,
    elements: { message: { value: text } },
  });
  return { ctx, bot, input, buttons, calls, cleared, submitBot };
}

test('model metadata leaves no row in current or historical Bot replies', () => {
  const { ctx } = chat();
  const msg = { role: 'assistant', content: '正文保留 o3-mini', created: 1234567890 };
  for (const isMob of [false, true]) {
    for (const isHistory of [false, true]) {
      const options = { activeBot: { name: 'Vixi' }, botAvHtml: '', keyPrefix: 'chat', isMob, isHistory };
      const render = data => ctx._renderBotChatMsgHtml(data, 0, options);
      const plain = render(msg);
      assert.match(plain, /正文保留 o3-mini/);
      assert.doesNotMatch(plain, /bot-reply-model/);
      for (const runtime of ['provider-direct', 'deepseek-direct', 'codex-deepseek', 'cli-light:codex']) {
        assert.equal(render({ ...msg, runtime, model: 'o3-mini' }), plain);
      }
    }
  }
});

test('welcome shortcuts send distinct actions and readable questions without consuming the draft', async () => {
  const { ctx, bot, input, buttons, calls, cleared } = chat();
  assert.deepEqual(buttons.map(b => b.dataset.workspaceAction), ['pulse', 'projects', 'today']);
  for (const button of buttons) {
    await ctx.handleBotCommand('botquickpulse', '', button);
    const { endpoint, body } = calls.at(-1);
    assert.equal(endpoint, '/api/agent/chat');
    assert.equal(body.workspace_action, button.dataset.workspaceAction);
    assert.equal(body.message, button.dataset.pulse);
    assert.ok(!body.message.startsWith('/'));
    assert.equal(body.referenced_task_ids, undefined);
  }
  assert.equal(calls.length, 3);
  assert.deepEqual(cleared, []);
  assert.equal(input.value, '尚未发出的草稿');
  assert.equal(bot.draftInput, input.value);
});

test('typing a shortcut question or slash command sends no implicit workspace action', async () => {
  const { ctx, buttons, calls, submitBot } = chat();
  ctx.hasEnabledCliAgent = () => true;
  ctx.dispatchSlashCommand = () => assert.fail('Bot input invoked a local command');
  for (const text of [buttons[0].dataset.pulse, '/today', '/goal 讨论一下', '/stop', '刚才第二点呢']) {
    await submitBot(text);
    const body = calls.at(-1).body;
    assert.equal(calls.at(-1).endpoint, '/api/agent/chat');
    assert.equal(body.message, text + ' 草稿引用');
    assert.equal(body.workspace_action, undefined);
    assert.equal(body.referenced_task_ids[0], 'unsent');
  }
});

test('an image alone does not send generated filler as a user instruction', async () => {
  const { ctx, calls } = chat();
  ctx.getComposerCtxItems = () => [];
  ctx.appendComposerCtxToText = text => text;
  await ctx.sendAgentMessage('', { isBot: true, attachments: [{ id: 'photo' }] });
  assert.equal(calls[0].body.message, '');
  assert.equal(calls[0].body.attachment_ids[0], 'photo');
});

function pinned(mode = 'chat') {
  const setup = chat();
  const { ctx, bot, calls } = setup;
  bot.followupTaskId = 'pinned';
  bot.dispatchLine = 'personal';
  ctx.data.tasks = [{ id: 'pinned', title: '库存检查', line: 'project', revision: 7 }];
  Object.assign(ctx, {
    hasEnabledCliAgent: () => true,
    compactClientModelParams: value => ({ ...value }),
    liveTaskStreams: new Map(), autoAckRecent: new Map(), _taskStreamTid: '',
    clearWorkStreamOpen() {}, notifyNativeNotchRefresh() {},
    async api(endpoint, body) {
      calls.push({ endpoint, body });
      return { thread: { id: 'demo' }, state: ctx.data, followup: { task_id: 'pinned', mode } };
    },
  });
  return setup;
}

test('selected task conversations go through secretary with scope, revision and explicit execution settings', async () => {
  for (const mode of ['chat', 'queued', 'followup']) {
    const { ctx, bot, calls, submitBot } = pinned(mode);
    bot.thread.execMode = 'sandbox';
    ctx.resolveBotComposerExec = () => ({ agent: 'codex', turn: {}, params: { model: 'chosen' } });
    ctx.getComposerAttBucket = () => ({ items: [{ id: 'photo', line: 'project' }] });
    await submitBot('补充第一项');
    assert.deepEqual(calls.map(c => c.endpoint), ['/api/agent/chat']);
    const body = calls[0].body;
    assert.equal(body.line, 'project');
    assert.equal(body.referenced_task_ids[0], 'unsent');
    assert.equal(body.attachment_ids[0], 'photo');
    assert.deepEqual(JSON.parse(JSON.stringify(body.focused_context)), {
      focus_kind: 'task', linked_task_id: 'pinned', line: 'project', title: '库存检查',
      revision: 7, exec_mode: 'sandbox', plan_mode: false,
      override_agent: 'codex', override_params: { model: 'chosen' },
    });
    assert.equal(bot.followupTaskId, '');
    assert.equal(bot.memberViewPrefs.master.followupTaskId, '');
  }
});

test('quick-answer defaults do not change the task model and plan mode stays explicit', async () => {
  const { ctx, bot, calls, submitBot } = pinned();
  bot.thread.execMode = 'plan';
  ctx.resolveBotComposerExec = () => ({ agent: 'claude', quickRule: {}, saved: {}, params: { model: 'brief' } });
  await submitBot('这一步可以解释一下吗');
  assert.equal(calls[0].body.cli_agent, 'claude');
  const focus = calls[0].body.focused_context;
  assert.equal(focus.plan_mode, true);
  assert.equal(focus.override_agent, undefined);
  assert.equal(focus.override_params, undefined);
});

test('failed task turn preserves target, draft, attachments and references without retrying', async () => {
  for (const mode of ['failed', 'http']) {
    const { ctx, bot, calls, submitBot, input } = pinned(mode);
    const bucket = { items: [{ id: 'photo', line: 'project' }] };
    const refs = { items: [] };
    ctx.toast = () => {};
    ctx.getComposerAttBucket = () => bucket;
    ctx.getComposerCtxBucket = () => refs;
    ctx.clearComposerAttachments = () => { bucket.items = []; };
    ctx.clearComposerCtxItems = () => { refs.items = []; };
    if (mode === 'http') ctx.api = async endpoint => {
      calls.push({ endpoint });
      throw new Error('retry after refresh');
    };
    await submitBot('补充第一项');
    assert.deepEqual(calls.map(c => c.endpoint), ['/api/agent/chat']);
    assert.equal(input.value, '补充第一项');
    assert.equal(bot.followupTaskId, 'pinned');
    assert.equal(bucket.items[0].id, 'photo');
    assert.equal(refs.items[0].taskId, 'unsent');
  }
});

test('pinned task rejects a conflicting Bot binding or foreign upload before chat', async () => {
  for (const conflict of ['member', 'upload']) {
    const { ctx, bot, calls, submitBot } = pinned();
    let warn = '';
    ctx.toast = text => { warn = text; };
    if (conflict === 'member') ctx._getActiveBotMember = () => ({ line: 'different', is_master: false });
    else ctx.getComposerAttBucket = () => ({ items: [{ id: 'photo', line: 'different' }] });
    await submitBot('补充要求');
    assert.ok(warn);
    assert.equal(calls.length, 0);
    assert.equal(bot.followupTaskId, 'pinned');
  }
});

test('explicit escalation and pending onboarding both go through secretary chat', async () => {
  const { ctx, bot, calls, input } = chat();
  ctx.dispatchNewSessionTask = () => assert.fail('Bot skipped model review');
  await ctx.handleBotCommand('botpulseescalate', '', { dataset: { prompt: '库存检查' } });
  assert.equal(calls[0].endpoint, '/api/agent/chat');
  assert.match(calls[0].body.message, /库存检查/);
  assert.equal(calls[0].body.referenced_task_ids, undefined);
  assert.equal(input.value, '尚未发出的草稿');
  bot.ob.pendingAutoSend = { rawMsg: '提交首次消息', scopeKey: 'pending' };
  ctx.getComposerAttBucket = () => ({ items: [{ id: 'first-image' }] });
  await ctx._flushBotOnboardingPendingAutoSend();
  assert.equal(calls[1].endpoint, '/api/agent/chat');
  assert.equal(calls[1].body.attachment_ids[0], 'first-image');
});

test('a revised draft has one action card per conversation and keeps every reply', () => {
  const { ctx } = chat();
  const card = { kind: 'candidate', id: 'draft' };
  const revision = { ...card, draft_revision: true };
  const other = { kind: 'candidate', id: 'other' };
  const messages = [[card, other], [revision], [revision]].map((cards, i) =>
    ({ role: 'assistant', content: 'turn '+i, cards }));
  const before = JSON.stringify(messages);
  const view = ctx._botLatestDraftCards(messages);
  assert.deepEqual(view.map(m => m.content), ['turn 0', 'turn 1', 'turn 2']);
  assert.deepEqual(view.map(m => m.cards), [[other], [], [revision]]);
  assert.equal(JSON.stringify(messages), before);
  assert.deepEqual(ctx._botLatestDraftCards(messages.slice(0, 1))[0].cards, [card, other]);
});

test('one pending action per task leaves all turns and unrelated cards intact', () => {
  const { ctx } = chat();
  ctx.data = { tasks: [{ id: 'blocked', status: 'blocked' }, { id: 'other', status: 'running' }] };
  const original = { kind: 'task', id: 'blocked' };
  const other = { kind: 'task', id: 'other' };
  const latest = { ...original, passive: true };
  const messages = [[original, other], [{ ...original, kind: 'bot_task', attention: 'agent_question' }], [latest, other]]
    .map((cards, i) => ({ role: 'assistant', content: String(i), cards }));
  const view = ctx._botLatestDraftCards(messages);
  assert.deepEqual(view.map(m => m.content), ['0','1','2']);
  assert.deepEqual(view.map(m => m.cards), [[other], [], [latest, other]]);
  assert.equal(messages[0].cards.length, 2);
});

test('new Bot work keeps the explicitly selected or saved composer engine', async () => {
  for (const key of ['turn', 'quickRule', 'fallback']) {
    const { ctx, calls, submitBot } = chat();
    ctx.resolveBotComposerExec = () => ({ agent: 'antigravity', [key]: {},
      params: {model: 'gemini-pro-orchestrator-neon', effort: 'high'} });
    ctx.compactClientModelParams = x => x;
    ctx.hasEnabledCliAgent = () => true;
    await submitBot('Test the selected model');
    const payload = calls.find(c => c.endpoint === '/api/agent/chat').body;
    assert.equal(payload.inherit_project_exec, key === 'fallback');
    assert.equal(payload.cli_agent, 'antigravity');
    assert.equal(payload.model_params.model, 'gemini-pro-orchestrator-neon');
    assert.equal(payload.model_params.effort, 'high');
  }
});

test('refresh failure retains cached delivery and exposes retry without a render loop',()=>{
  const {ctx}=chat();
  const fetch=()=>assert.fail('unexpected auto retry');
  fetch.failed=JSON.stringify(['','A']);
  Object.assign(ctx,{fetchSessionTaskDetail:fetch,sessionTaskDetail:{id:'A',status:'done',body:'cached report'},
    renderTaskCoreConversation:(t,d)=>({t,streamBody:d.body,composerHtml:'',qaDockHtml:''}),
    _botLineNameById:()=>'',_renderBotDaemonStripHtml:()=>'',_renderBotDetailVerifyBadgeHtml:()=>''});
  const render=()=>ctx._renderBotEmbeddedCoreShellHtml({taskId:'A'});
  assert.match(render(),/cached report/);
  assert.match(render(),/retrytaskdetail/);
  ctx.sessionTaskDetail=null;
  assert.match(render(),/retrytaskdetail/);
  assert.doesNotMatch(render(),/cached report/);
});

test('different devices and threads send concurrently, duplicate clicks join only their own request',async()=>{
  const {ctx,bot}=chat();
  const calls=[],pending=[];
  ctx.toast=()=>{};
  ctx.api=async(path,payload,opts)=>{
    calls.push([opts.peerId,payload.thread_id]);
    await new Promise(r=>pending.push(r));
    return {thread:{id:payload.thread_id},state:{peer:opts.peerId}};
  };
  const send=()=>ctx.sendAgentMessage('msg',{isBot:true});
  const a=send(),again=send();
  ctx.activePeerId='air';
  const b=send();
  bot.thread={id:'other'};bot.memberThreads={master:bot.thread};
  const c=send();
  await new Promise(setImmediate);
  assert.deepEqual(calls,[['','demo'],['air','demo'],['air','other']]);
  for(const done of pending.reverse())done();
  await Promise.all([a,again,b,c]);
  assert.equal(bot.thread.id,'other');
  assert.equal(ctx.data.peer,'air');
});

test('same thread allows a new edit generation and ignores stale completions',async()=>{
  const {ctx,input,bot}=chat();
  const pending=[];
  ctx.api=(path,payload,opts)=>new Promise(resolve=>pending.push({resolve,opts}));
  const send=()=>ctx.sendAgentMessage('same',{isBot:true,scopeKey:'bot:global'});
  input.value='same';
  const one=send();
  vm.runInContext("agentDraftEdits.set('bot:global',Symbol())",ctx);
  const two=send(),duplicate=send();
  assert.equal(pending.length,2);
  assert.ok(pending[1].opts.operation);
  for(const index of [1,0]){
    pending[index].resolve({thread:{id:'demo',index},state:{index}});
    await new Promise(setImmediate);
  }
  await Promise.all([one,two,duplicate]);
  assert.equal(bot.thread.index,1);
  assert.equal(ctx.data.index,1);
});

test('deferred thread lookup stays on the original peer and binds a successful first send', async()=>{
  const {ctx,bot}=chat();
  bot.thread=null;bot.threadLoaded=false;bot.memberThreads={};
  ctx.toast=()=>{};
  let resolveOld;
  ctx.api=()=>new Promise(r=>{resolveOld=r;});
  const old=ctx.ensureBotThread(true,'master');
  ctx.activePeerId='mini';
  resolveOld({thread:{id:'old',messages:[]}});
  assert.equal(await old,null);
  assert.equal(bot.thread,null);
  ctx.ensureBotThread=async()=>bot.thread=bot.memberThreads.master={id:'first'};
  ctx.api=async()=>({thread:{id:'first',messages:[{content:'delivered'}]},state:{complete:true}});
  await ctx.sendAgentMessage('first',{isBot:true});
  assert.equal(ctx.data.complete,true);
  assert.equal(ctx.currentComposerFlight(),undefined);
});

test('sendAgentMessage clears composer input immediately while pending, restores on error, and keeps mid-flight typing', async () => {
  for (const scenario of ['pending-ok', 'pending-fail', 'pending-retyped']) {
    const { ctx, input } = chat();
    ctx.toast = () => {};
    ctx.saveAgentScopeDraft = () => {};
    let resolveReq, rejectReq;
    ctx.api = () => new Promise((res, rej) => { resolveReq = res; rejectReq = rej; });
    input.value = 'vmeg-core';
    const promise = ctx.sendAgentMessage('vmeg-core', { isBot: true, scopeKey: 'bot:global' });
    // Cleared immediately while request is still in flight
    assert.equal(input.value, '');
    if (scenario === 'pending-retyped') {
      input.value = '下一句草稿';
      vm.runInContext("agentDraftEdits.set('bot:global', Symbol())", ctx);
      rejectReq(new Error('network error'));
      await promise;
      assert.equal(input.value, '下一句草稿');
    } else if (scenario === 'pending-fail') {
      rejectReq(new Error('network error'));
      await promise;
      assert.equal(input.value, 'vmeg-core');
    } else {
      resolveReq({ thread: { id: 'demo', messages: [] }, state: { ok: true } });
      await promise;
      assert.equal(input.value, '');
    }
  }
});
