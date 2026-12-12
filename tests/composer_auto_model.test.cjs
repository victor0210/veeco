'use strict';

const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

test('automatic task picker shows the running engine model and never selects a catalog entry by position', () => {
  const codex = { id: 'codex', label: 'Codex', local_default_model: 'gpt-example',
    models: [{ id: 'gpt-example', label: 'GPT Example' }, { id: 'catalog-only', label: 'Catalog only' }] };
  const providers = { cli_agents: [codex], default_engine: { agent: 'claude', label: 'Claude Code' },
    routing: { mode: 'role', effective: true } };
  const box = vm.createContext({ data: { providers } });
  vm.runInContext(fs.readFileSync(path.join(__dirname, '../static/views.js'), 'utf8'), box);
  const options = { composer: true, useLogos: true, runningAgent: 'codex' };
  const format = params => box.formatExecCascadeTrigger('auto', params, options);
  assert.equal(format({}).primaryLabel, 'GPT Example');
  assert.match(format({}).metaLabel, /自动/);
  assert.match(format({model:'catalog-only'}).primaryLabel, /Catalog only/i);
  options.runningParams = {model:'catalog-only'};
  assert.match(format({}).primaryLabel, /Catalog only/i);
  assert.match(box.formatExecCascadeTrigger('codex', {}, options).primaryLabel, /Catalog only/i);
  assert.equal(box.formatExecCascadeTrigger('codex', {model:'gpt-example'}, options).primaryLabel, 'GPT Example');
  delete options.runningParams;
  codex.local_default_model = '';
  assert.equal(format({}).primaryLabel, 'Codex');
  assert.match(format({}).metaLabel, /默认模型/);
  options.runningAgent = '';
  assert.equal(format({}).label, '自动调度');
});
