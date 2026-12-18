'use strict';

const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.join(__dirname, '..');

function loadBotEnv() {
  const botSrc = fs.readFileSync(path.join(ROOT, 'static/bot.js'), 'utf8');
  const graphSrc = fs.readFileSync(path.join(ROOT, 'static/bot_graph.js'), 'utf8');
  const storage = new Map();
  const apiCalls = [];
  let renderCount = 0;
  let lastRenderOpts = null;
  const timers = [];
  const esInstances = [];

  class FakeEventSource {
    constructor(url) {
      this.url = url;
      this.listeners = new Map();
      this.closed = false;
      esInstances.push(this);
    }
    addEventListener(type, fn) {
      if (!this.listeners.has(type)) this.listeners.set(type, []);
      this.listeners.get(type).push(fn);
    }
    emit(type, payload = {}) {
      for (const fn of this.listeners.get(type) || []) fn({ data: JSON.stringify(payload) });
    }
    close() { this.closed = true; }
  }

  const ctx = {
    window: null,
    page: 'bot',
    data: { tasks: [] },
    localStorage: {
      getItem: k => (storage.has(k) ? storage.get(k) : null),
      setItem: (k, v) => storage.set(k, String(v)),
    },
    EventSource: FakeEventSource,
    setTimeout: (fn, ms) => {
      const id = timers.length + 1;
      timers.push({ id, fn, ms, cleared: false });
      return id;
    },
    clearTimeout: id => {
      const t = timers.find(x => x.id === id);
      if (t) t.cleared = true;
    },
    api: async url => {
      apiCalls.push(url);
      if (url.startsWith('/api/bot/matters/m1')) {
        return {
          matter: { id: 'm1', bucket: 'tracking', source_fingerprint: 'task:t1' },
          graph: {
            is_multi_task: true,
            default_focus_node_id: 'n0',
            nodes: [
              { id: 'n0', stage_idx: 0, status: 'running', linked_task_id: 't1', error_summary: '' },
              { id: 'n1', stage_idx: 1, status: 'waiting', linked_task_id: 't1', error_summary: '' },
            ],
            edges: [{ src_node_id: 'n0', dst_node_id: 'n1' }],
          },
          focused_node_live: { linked_task_id: 't1', live_active: true },
        };
      }
      return { matters: [] };
    },
    render: opts => { renderCount += 1; lastRenderOpts = opts || null; },
    toast: () => {},
  };
  ctx.window = ctx;
  vm.createContext(ctx);
  vm.runInContext(graphSrc, ctx);
  vm.runInContext(botSrc, ctx);
  return {
    ctx,
    bot: vm.runInContext('botState', ctx),
    apiCalls,
    esInstances,
    timers,
    getRenderCount: () => renderCount,
    getLastRenderOpts: () => lastRenderOpts,
    flushTimers: () => {
      for (const t of timers.splice(0)) {
        if (!t.cleared) t.fn();
      }
    },
  };
}

test('refreshBotMatterDetailIfActive targets only matching active matter and preserves collapsed graph mode', async () => {
  const { ctx, bot, apiCalls, getRenderCount } = loadBotEnv();
  let wsCalls = 0;
  ctx.loadBotWorkspace = () => { wsCalls += 1; return Promise.resolve(); };
  ctx.setBotGraphMode('m1', 'collapsed');
  bot.rightMode = 'tracking';
  bot.selectedMatterId = 'm1';
  bot.selectedNodeId = 'n0';
  bot.activeDetail = {
    matter: { id: 'm1', bucket: 'tracking' },
    graph: {
      is_multi_task: true,
      nodes: [
        { id: 'n0', stage_idx: 0, status: 'blocked', linked_task_id: 't1', error_summary: 'agent_question' },
        { id: 'n1', stage_idx: 1, status: 'waiting', linked_task_id: 't1', error_summary: '' },
      ],
    },
    focused_node_live: { linked_task_id: 't1' },
  };

  // Unrelated task must not trigger matter detail reload.
  const skipped = await ctx.refreshBotMatterDetailIfActive('t_other', { quiet: false, refreshWorkspace: false });
  assert.equal(skipped, null);
  assert.equal(apiCalls.length, 0);

  // Off bot/today page must not trigger reload.
  ctx.page = 'settings';
  const offPage = await ctx.refreshBotMatterDetailIfActive('t1', { quiet: false, refreshWorkspace: true });
  assert.equal(offPage, null);
  assert.equal(wsCalls, 0);

  // Matching task reloads active detail with silent=true without wiping collapsed graph mode.
  ctx.page = 'bot';
  const updated = await ctx.refreshBotMatterDetailIfActive('t1', { quiet: false, silent: true, refreshWorkspace: true });
  assert.equal(wsCalls, 1);
  assert.equal(apiCalls.length, 1);
  assert.equal(updated.graph.nodes[0].status, 'running');
  assert.equal(getRenderCount(), 0);
  assert.equal(ctx.getBotGraphMode('m1'), 'collapsed');
});

test('syncBotGraphDriftFromTasks detects single/multi-stage drift and deduplicates repeated polls', () => {
  const { ctx, bot, apiCalls } = loadBotEnv();
  bot.rightMode = 'tracking';
  bot.selectedMatterId = 'm1';
  bot.selectedNodeId = 'n0';
  bot.activeDetail = {
    matter: { id: 'm1', bucket: 'tracking' },
    graph: {
      is_multi_task: true,
      nodes: [
        { id: 'n0', stage_idx: 0, status: 'blocked', linked_task_id: 't1' },
        { id: 'n1', stage_idx: 1, status: 'waiting', linked_task_id: 't1' },
      ],
    },
  };

  // While task is still waiting+agent_question, node status matches -> no drift.
  assert.equal(ctx.syncBotGraphDriftFromTasks([{ id: 't1', status: 'waiting', reason: 'agent_question', stage: 0 }]), false);
  assert.equal(apiCalls.length, 0);

  // Task resumes to running -> drift triggers exactly once for the same signature.
  const runningTasks = [{ id: 't1', status: 'running', reason: '', stage: 0 }];
  assert.equal(ctx.syncBotGraphDriftFromTasks(runningTasks), true);
  assert.equal(apiCalls.length, 1);
  assert.equal(ctx.syncBotGraphDriftFromTasks(runningTasks), false);
  assert.equal(apiCalls.length, 1);

  // Task changes to done -> new signature triggers reload again.
  assert.equal(ctx.syncBotGraphDriftFromTasks([{ id: 't1', status: 'done', reason: '', stage: 1 }]), true);
  assert.equal(apiCalls.length, 2);
});

test('graph-stream SSE reloads matter detail on node_update, node_interject, and graph_snapshot with debounce', () => {
  const { ctx, bot, apiCalls, esInstances, flushTimers } = loadBotEnv();
  let wsCalls = 0;
  ctx.loadBotWorkspace = () => { wsCalls += 1; return Promise.resolve(); };
  bot.rightMode = 'tracking';
  bot.selectedMatterId = 'm1';
  bot.selectedNodeId = 'n0';
  bot.activeDetail = {
    matter: { id: 'm1', bucket: 'tracking' },
    graph: { is_multi_task: true, nodes: [{ id: 'n0', status: 'blocked', linked_task_id: 't1' }] },
  };

  ctx._syncBotStreams();
  const gs = esInstances.find(e => e.url.includes('/graph-stream'));
  assert.ok(gs, 'Expected EventSource for /graph-stream');

  gs.emit('node_update', { task_id: 't1' });
  gs.emit('graph_snapshot', { matter_id: 'm1' });
  gs.emit('node_interject', { node_id: 'n0' });
  assert.equal(apiCalls.length, 0);

  flushTimers();
  assert.equal(apiCalls.length, 1);
  assert.equal(wsCalls, 1);
});

test('quietPoll preserves focused session-composer while updating .bot-core-composer-above pill', () => {
  const { ctx } = loadBotEnv();
  const fakeTextarea = { tagName: 'TEXTAREA', id: 'officeComposerInput', value: 'typing...' };
  const fakeForm = { id: 'officeComposerForm', dataset: { taskId: 't1' } };
  const curAbove = {
    innerHTML: '<span class="bot-inline-node-pill is-danger">调研</span>',
    contains: () => false,
    removed: false,
    remove() { this.removed = true; },
  };
  const nextAbove = {
    innerHTML: '<span class="bot-inline-node-pill">调研</span>',
    cloneNode() { return { innerHTML: this.innerHTML, contains: () => false }; },
  };
  const curComposer = {
    innerHTML: 'old',
    _botDockTemplateHtml: 'old',
    firstChild: curAbove,
    classList: { contains: c => c === 'session-composer' },
    contains: el => el === fakeTextarea,
    querySelector: sel => {
      if (sel === '#sessionFollowupForm, #officeComposerForm') return fakeForm;
      if (sel === ':scope > .bot-core-composer-above') return curAbove;
      return null;
    },
    insertBefore() {},
  };
  const nextComposer = {
    innerHTML: 'new',
    classList: { contains: c => c === 'session-composer' },
    querySelector: sel => {
      if (sel === '#sessionFollowupForm, #officeComposerForm') return fakeForm;
      if (sel === ':scope > .bot-core-composer-above') return nextAbove;
      return null;
    },
  };
  ctx.document = {
    activeElement: fakeTextarea,
    getElementById: () => null,
  };
  const patchCtx = { quietPoll: true, composerPreserved: false, graphDirty: false };
  const out = ctx._botPatchElInPlace(curComposer, nextComposer, patchCtx);
  assert.equal(out, curComposer);
  assert.equal(patchCtx.composerPreserved, true);
  assert.equal(curAbove.innerHTML, nextAbove.innerHTML);
  assert.equal(fakeTextarea.value, 'typing...');
  assert.equal(curComposer._botDockTemplateHtml, 'old');
});

test('question answer, plan confirm, and followup handlers invoke refreshBotMatterDetailIfActive without silent stale render', () => {
  const slashSrc = fs.readFileSync(path.join(ROOT, 'static/slash_plan.js'), 'utf8');
  const appSrc = fs.readFileSync(path.join(ROOT, 'static/app.js'), 'utf8');

  for (const marker of ["'/api/task/question/answer'", "'/api/task/plan/confirm'", "'/api/task/followup'"]) {
    const idx = slashSrc.indexOf(marker);
    assert.ok(idx > 0, `Missing ${marker} in slash_plan.js`);
    const slice = slashSrc.slice(idx, idx + 700);
    assert.match(slice, /refreshBotMatterDetailIfActive\(/, `${marker} must refresh active Bot matter detail`);
  }

  const followIdx = appSrc.indexOf("const res=await api('/api/task/followup',{");
  assert.ok(followIdx > 0);
  const followSlice = appSrc.slice(followIdx, followIdx + 2200);
  assert.match(followSlice, /refreshBotMatterDetailIfActive\(originId,\{quiet:false,silent:true,refreshWorkspace:true\}\)/);
  assert.doesNotMatch(followSlice, /loadBotMatterDetail\(botState\.selectedMatterId,botState\.selectedNodeId,true,\{quiet:true\}\)/);
  assert.match(appSrc, /syncBotGraphDriftFromTasks\(data\.tasks\)/);
});
