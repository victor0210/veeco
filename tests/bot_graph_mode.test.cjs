'use strict';

const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const source = fs.readFileSync(path.join(__dirname, '..', 'static', 'bot_graph.js'), 'utf8');

function loadGraph(localStorage) {
  const ctx = vm.createContext({ localStorage });
  vm.runInContext(source, ctx);
  return ctx;
}

test('a matter remembers both explicit graph modes across reloads, independent of viewport and siblings', () => {
  const entries = new Map();
  const storage = { getItem: key => entries.get(key), setItem: (key, value) => entries.set(key, value) };
  let graph = loadGraph(storage);
  assert.equal(graph.getBotGraphMode('a'), 'compact');
  assert.equal(graph.getBotGraphMode('a', true), 'collapsed');
  graph.setBotGraphMode('a', 'collapsed');
  graph.setBotGraphMode('b', 'compact');
  graph.setBotGraphMode('a', 'panoramic');
  assert.equal(graph.getBotGraphMode('a'), 'panoramic');

  graph = loadGraph(storage);
  assert.equal(graph.getBotGraphMode('a'), 'collapsed');
  assert.equal(graph.getBotGraphMode('b', true), 'compact');
  assert.equal(graph.getBotGraphMode('c'), 'compact');
  graph.setBotGraphMode('a', 'compact');
  assert.equal(loadGraph(storage).getBotGraphMode('a', true), 'compact');
});

test('invalid preferences use responsive defaults and blocked storage retains in-page controls', () => {
  const invalid = loadGraph({ getItem: () => 'panoramic' });
  assert.equal(invalid.getBotGraphMode('a'), 'compact');
  assert.equal(invalid.getBotGraphMode('a', true), 'collapsed');
  const denied = () => { throw new Error('Storage unavailable'); };
  const graph = loadGraph({ getItem: denied, setItem: denied });
  assert.equal(graph.getBotGraphMode('a'), 'compact');
  graph.setBotGraphMode('a', 'collapsed');
  graph.setBotGraphMode('a', 'panoramic');
  graph.setBotGraphMode('a', 'compact');
  assert.equal(graph.getBotGraphMode('a'), 'collapsed');
  graph.setBotGraphMode('a', 'compact');
  assert.equal(graph.getBotGraphMode('a', true), 'compact');
});
