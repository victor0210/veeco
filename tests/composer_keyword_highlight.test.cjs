'use strict';

const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');

function createFrontendBox() {
  const ctx = {
    window: null,
    esc: s => String(s ?? '').replace(/[&<>"']/g, m => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[m]),
    atob: globalThis.atob,
    File: globalThis.File,
    Event: globalThis.Event,
    data: {
      lines: [
        { id: 'veeco', name: 'veeco', context: { root_path: '/Users/demo/veeco' } },
        { id: 'other', name: 'other', context: {} },
      ],
      tasks: [
        { id: 't_ref_1', title: '重构输入框高亮块', line: 'veeco', status: 'done' },
      ],
      knowledge_sources: [
        { id: 'kb1', name: '产品规范库', enabled: true },
        { id: 'kb2', name: '禁用旧库', enabled: false },
      ],
    },
    skillsState: {
      loaded: true,
      items: [
        { id: 's1', slug: 'veeco-dev-skill', name: 'veeco-dev-skill', scope: 'project', line: 'veeco', enabled: true, broken: false },
        { id: 's2', slug: 'other-line-skill', name: 'other-line-skill', scope: 'project', line: 'other', enabled: true, broken: false },
        { id: 's3', slug: 'browser-qa', name: 'browser-qa', scope: 'global', enabled: true, broken: false },
        { id: 's4', slug: 'disabled-skill', name: 'disabled-skill', scope: 'global', enabled: false, broken: false },
      ],
      recent: [
        { id: 's5', slug: 'recent-helper' },
      ],
    },
    line: 'veeco',
  };
  ctx.window = ctx;
  const box = vm.createContext(ctx);
  vm.runInContext(fs.readFileSync(path.join(__dirname, '../static/views.js'), 'utf8'), box);
  vm.runInContext(fs.readFileSync(path.join(__dirname, '../static/slash_plan.js'), 'utf8'), box);
  vm.runInContext(fs.readFileSync(path.join(__dirname, '../static/agent.js'), 'utf8'), box);
  box.AP_SLASH_COMMANDS = box.window.AP_SLASH_COMMANDS;
  return box;
}

test('highlights leading built-in slash mode and Vixi pulse commands as semantic blocks', () => {
  const box = createFrontendBox();

  // Exact user scenario: standalone "/goal" in composer before typing trailing text
  assert.equal(
    box.formatKbMentionsHtml('/goal', { mode: 'backdrop', lineId: 'veeco' }),
    '<mark class="kb-mention-hl is-slash-cmd is-open-left is-open-right" data-hl="/goal">/goal</mark>',
  );

  // Leading "/goal " with trailing space and CJK text (with or without ASCII space)
  assert.equal(
    box.formatKbMentionsHtml('/goal 本周完成 v0.3.0', { mode: 'backdrop', lineId: 'veeco' }),
    '<mark class="kb-mention-hl is-slash-cmd is-open-left" data-hl="/goal">/goal</mark> 本周完成 v0.3.0',
  );
  assert.equal(
    box.formatKbMentionsHtml('/goal本周完成 v0.3.0', { mode: 'backdrop', lineId: 'veeco' }),
    '<mark class="kb-mention-hl is-slash-cmd is-open-left is-tight-right" data-hl="/goal">/goal</mark>本周完成 v0.3.0',
  );

  // /stop uses danger tone; Vixi pulse commands (/goals, /today, /pulse) highlight too
  assert.equal(
    box.formatKbMentionsHtml('/stop', { mode: 'backdrop', lineId: 'veeco' }),
    '<mark class="kb-mention-hl is-slash-danger is-open-left is-open-right" data-hl="/stop">/stop</mark>',
  );
  assert.equal(
    box.formatKbMentionsHtml('/goals', { mode: 'backdrop', lineId: 'veeco' }),
    '<mark class="kb-mention-hl is-slash-cmd is-open-left is-open-right" data-hl="/goals">/goals</mark>',
  );
  assert.equal(
    box.formatKbMentionsHtml('/goals', { mode: 'pill', lineId: 'veeco' }),
    '<span class="kb-mention-pill is-slash-cmd">/goals</span>',
  );

  // Incomplete typing "/go" does not prematurely highlight until valid command
  assert.equal(
    box.formatKbMentionsHtml('/go', { mode: 'backdrop', lineId: 'veeco' }),
    '/go',
  );
});

test('highlights eligible global, project-line, and recent skills while scoping out other project lines', () => {
  const box = createFrontendBox();

  assert.equal(
    box.formatKbMentionsHtml('请按 /veeco-dev-skill 与 /browser-qa 执行，顺便用 /recent-helper', { mode: 'backdrop', lineId: 'veeco' }),
    '请按 <mark class="kb-mention-hl is-slash-skill" data-hl="/veeco-dev-skill">/veeco-dev-skill</mark> 与 <mark class="kb-mention-hl is-slash-skill" data-hl="/browser-qa">/browser-qa</mark> 执行，顺便用 <mark class="kb-mention-hl is-slash-skill is-open-right" data-hl="/recent-helper">/recent-helper</mark>',
  );

  // Project skill bound to line "other" and disabled global skill do not highlight in line "veeco" composer
  assert.equal(
    box.formatKbMentionsHtml('/other-line-skill /disabled-skill', { mode: 'backdrop', lineId: 'veeco' }),
    '/other-line-skill /disabled-skill',
  );
});

test('highlights @knowledge, @file paths, @任务, and #taskN and applies adjacency classes without false positives', () => {
  const box = createFrontendBox();

  // Single-space adjacent tokens receive is-adj-right / is-adj-left so solid pills maintain clean gaps
  assert.equal(
    box.formatKbMentionsHtml('/plan @产品规范库 @static/agent.js #task1\n', { mode: 'backdrop', lineId: 'veeco' }),
    '<mark class="kb-mention-hl is-slash-cmd is-open-left is-adj-right" data-hl="/plan">/plan</mark> ' +
    '<mark class="kb-mention-hl is-kb-mention is-adj-left is-adj-right" data-hl="@产品规范库">@产品规范库</mark> ' +
    '<mark class="kb-mention-hl is-at-file is-adj-left is-adj-right" data-hl="@static/agent.js">@static/agent.js</mark> ' +
    '<mark class="kb-mention-hl is-task-ref is-adj-left is-open-right" data-hl="#task1">#task1</mark>\n\u200b',
  );

  // Zero false positives on URLs, filesystem paths, emails, or mid-sentence built-in mode names
  const plain = '访问 https://example.com/goal 查看 /Users/demo/project ，联系 dev@example.com 或提一下 /goal 模式';
  assert.equal(
    box.formatKbMentionsHtml(plain, { mode: 'backdrop', lineId: 'veeco' }),
    plain,
  );
});

test('formatUserTextWithTaskRefs keeps interactive #task buttons and respects leading-only slash position', () => {
  const box = createFrontendBox();

  // Leading #task1 followed by /goal should NOT treat mid-sentence /goal as leading slash command
  const afterTaskHtml = box.formatUserTextWithTaskRefs(
    '#task1 里提到的 /goal 逻辑请参考 @产品规范库',
    [{ tag: '#task1', taskId: 't_ref_1', title: '重构输入框高亮块' }],
  );
  assert.match(afterTaskHtml, /class="cf-task-ref-inline"[^>]*>#task1<\/button>/);
  assert.doesNotMatch(afterTaskHtml, /is-slash-cmd/);
  assert.match(afterTaskHtml, /<span class="kb-mention-pill is-kb-mention">@产品规范库<\/span>/);
});
