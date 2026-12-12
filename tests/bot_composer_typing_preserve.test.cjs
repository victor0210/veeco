'use strict';

const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');

const ROOT = path.join(__dirname, '..');

test('renderStandardAgentComposerHtml preserves Bot scoped draft even before initial Bot thread ID loads', () => {
  const drafts = new Map([['bot:global', '123231 打字草稿不丢失']]);
  const ctx = {
    window: null,
    esc: s => String(s ?? '').replace(/[&<>"']/g, m => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[m]),
    ICONS: { plus: '+', stop: '■', send: '↑', laptop: '💻', logo: 'V' },
    CHAT_FILE_ACCEPT: 'image/*',
    isChatSending: true,
    line: '',
    botState: { activeBotId: 'master', rightMode: 'chat', draftInput: '123231 打字草稿不丢失' },
    data: {
      lines: [{ id: 'veeco', name: 'veeco', context: { root_path: '/Users/demo/veeco' } }],
      tasks: [],
      candidates: [],
      knowledge_sources: [],
      agent_core: { default_model: 'deepseek-chat' },
    },
    groups: () => ({ candidates: [], blocked: [] }),
    loadAgentScopeDraft: sk => drafts.get(sk) || '',
    resolveBotComposerExec: () => ({ agent: 'antigravity', params: { model: 'gemini-4-carbon', effort: 'high' } }),
    richPicker: opts => `<div class="select-pill is-custom-picker"><select id="${opts.id}" class="sr-only"></select><button type="button" class="ap-picker-btn"></button></div>`,
  };
  ctx.window = ctx;
  const box = vm.createContext(ctx);
  vm.runInContext(fs.readFileSync(path.join(ROOT, 'static/views.js'), 'utf8'), box);
  vm.runInContext(fs.readFileSync(path.join(ROOT, 'static/agent.js'), 'utf8'), box);

  const html = box.renderStandardAgentComposerHtml({
    isBot: true,
    variant: 'pill',
    thread: { id: '', line: '', title: 'Vixi', messages: [] },
    botExecKey: 'thread:master',
  });
  assert.match(html, /data-draft-scope="bot:global"/);
  assert.match(html, />123231 打字草稿不丢失<\/textarea>/);

  // Even when a matter was previously selected, global chat & rules modes must never bleed into bot:matter:*
  ctx.botState.selectedMatterId = 'mat_prev_123';
  ctx.botState.activeDetail = { matter: { id: 'mat_prev_123' } };
  ctx.botState.rightMode = 'chat';
  assert.equal(box.resolveActiveAgentDraftScope({ isBot: true }), 'bot:global');
  assert.equal(box.resolveActiveAgentDraftScope({ isBot: true, matterId: '' }), 'bot:global');
  ctx.botState.rightMode = 'rules';
  assert.equal(box.resolveActiveAgentDraftScope({ isBot: true }), 'bot:rules');
  ctx.botState.rightMode = 'matter';
  assert.equal(box.resolveActiveAgentDraftScope({ isBot: true }), 'bot:matter:mat_prev_123');
  assert.equal(box.resolveActiveAgentDraftScope({ isBot: true, matterId: '', mode: 'global' }), 'bot:global');

  // Typing '/', '@', or '#' without valid keyword spans must return [] / escaped text without ReferenceError
  assert.deepEqual(Array.from(box._collectComposerKeywordSpans('123/456 user@example.com #notatask', { mode: 'backdrop' })), []);
  assert.equal(
    box.formatKbMentionsHtml('http://127.0.0.1:8765/api\n', { mode: 'backdrop' }),
    'http://127.0.0.1:8765/api\n\u200b',
  );
});

test('dispatchNewSessionTask and render() never wipe live #agentInput typing during async status transitions', () => {
  const appSrc = fs.readFileSync(path.join(ROOT, 'static/app.js'), 'utf8');
  const viewsSrc = fs.readFileSync(path.join(ROOT, 'static/views.js'), 'utf8');
  const botSrc = fs.readFileSync(path.join(ROOT, 'static/bot.js'), 'utf8');

  // 1. dispatchNewSessionTask must not clear #agentInput after await api('/api/candidate/run')
  const dispatchStart = appSrc.indexOf('async function dispatchNewSessionTask(');
  const dispatchEnd = appSrc.indexOf('function _buildAttentionDigest(', dispatchStart);
  assert.ok(dispatchStart > 0 && dispatchEnd > dispatchStart);
  const dispatchBody = appSrc.slice(dispatchStart, dispatchEnd);
  const afterCandidateSubmit = dispatchBody.slice(dispatchBody.indexOf("'/api/candidate/run'"));
  assert.ok(
    !afterCandidateSubmit.includes("curInp.value=''") && !afterCandidateSubmit.includes('curInp.value = ""'),
    'dispatchNewSessionTask must not clear #agentInput after /api/candidate/run completes',
  );
  assert.match(
    dispatchBody,
    /if\(!opts\?\._skipOptimisticAppend\)\{\s*const input=document\.getElementById\('agentInput'\);/,
    'initial #agentInput clear must be skipped on route-choice continuation (_skipOptimisticAppend)',
  );

  // 2. views.js render() must save & restore #agentInput drafts even while isChatSending is true
  assert.ok(
    !viewsSrc.includes('if(oldAgentInput&&draftScope&&!isChatSending)'),
    'render() must not skip saving #agentInput draft while isChatSending is true',
  );
  assert.ok(
    !viewsSrc.includes('if(input&&!isChatSending&&'),
    'render() must not skip restoring #agentInput draft while isChatSending is true',
  );

  // 3. bot.js must surgically patch .bot-v4-composer-dock around .kb-mention-wrap and call clearAgentScopeDraft
  assert.ok(
    botSrc.includes("curRow?.querySelector(':scope > .kb-mention-wrap')"),
    '_botPatchElInPlace must preserve live .kb-mention-wrap / #agentInput across status updates',
  );
  assert.ok(
    !botSrc.includes('clearAgentComposerDraft'),
    'handleBotRulesQuickInput must use clearAgentScopeDraft instead of undefined clearAgentComposerDraft',
  );
});
