'use strict';

const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const source = name => fs.readFileSync(path.join(__dirname, '..', 'static', name), 'utf8');

function workspace(saved) {
  const prefs = new Map([['apliot_locale', saved]]);
  const ctx = vm.createContext({
    localStorage: {getItem: k => prefs.get(k), setItem: (k,v) => prefs.set(k,v)},
    document: {documentElement: {}, querySelectorAll: () => []}
  });
  vm.runInContext(source('i18n.js'), ctx);
  return ctx;
}

test('display labels follow saved and server preferences, leaving unknown text alone', () => {
  const { ApliotI18n: lang, document } = workspace('en');
  assert.equal(document.documentElement.lang, 'en');
  assert.equal(lang.label('执行中'), 'Running');
  assert.equal(lang.label('项目计划-测试'), '项目计划-测试');
  assert.equal(lang.label('constructor'), 'constructor');
  lang.syncFromServer('zh-CN');
  assert.equal(lang.label('执行中'), '执行中');
  assert.equal(document.documentElement.lang, 'zh-CN');
  lang.setLocale('en');
  assert.equal(lang.t('settings.languageUpdated', {label:'English'}), 'Language switched to English');
  assert.equal(lang.t('not.defined', {}, 'Visible fallback'), 'Visible fallback');
  assert.equal(lang.resolveLocale('unsupported'), 'zh-CN');
});

test('translated status badges follow task state without changing a user title', () => {
  const ctx = workspace('en');
  const app = source('app.js');
  vm.runInContext(app.slice(0,app.indexOf('function extractTaskSummaryFallback')),ctx);
  const task = {title:'已完成',status:'waiting',reason:'agent_question'};
  assert.equal(ctx.getTaskStatusLabel(task), 'Needs answer');
  assert.equal(ctx.getTaskStatusLabel({...task,status:'done',background_activity:{state:'live'}}), 'Tracking');
  ctx.ApliotI18n.setLocale('zh-CN');
  assert.equal(ctx.getTaskStatusLabel(task), '等你回答');
  assert.equal(task.title, '已完成');
});

test('annotation language is explicitly selected and defaults to Chinese', () => {
  const {buildAnnotatorScript} = require('../desktop/electron/annotator_inject.js');
  const run = locale => {
    const elements = [];
    const make = () => {
      const el = {style:{},classList:{add(){},remove(){}},append(){},setAttribute(){},addEventListener(){}};
      elements.push(el);
      return el;
    };
    const document = {createElement:make,documentElement:{appendChild(){}},addEventListener(){}};
    const window = {addEventListener(){}};
    const code = buildAnnotatorScript('demo',locale);
    vm.runInNewContext(code,{document,window});
    return elements.find(e=>e.id==='veecoAnnInput').placeholder;
  };
  assert.equal(run('en'),'Add a note…');
  assert.equal(run(undefined),'添加批注…');
});

test('history cards localize counters and tooltips, preserving project, title and delivery text', () => {
  const ctx = workspace('en');
  ctx.data = {lines:[{id:'project',name:'已完成'}, {id:'personal',name:'个人工作'}]};
  delete ctx.document;
  vm.runInContext(source('bot.js'), ctx);
  const app = source('app.js');
  vm.runInContext(app.slice(0,app.indexOf('function extractTaskSummaryFallback')),ctx);
  const task = {id:'case1',line:'project',title:'发票审核',status:'done',flow:'build',
    changed_files_count:2,turns_count:12, queued_messages:[{text:'已完成'}]};
  ctx.extractTaskSummaryFallback = () => ({headline:'用户的原始结果',bullets:[]});
  const html = () => ctx._renderBotTaskFollowupHtml(task,null,false,{});
  task.line_routing = {signals: [{kind:'thread_continuity'}],reason:'承接上文正在讨论的项目'};
  const en = html();
  assert.match(en,/Based on this conversation/);
  assert.doesNotMatch(en,/承接上文/);
  assert.equal(task.line_routing.reason,'承接上文正在讨论的项目');
  for (const word of ['12 turns', '2 files changed', 'View results', 'View task details', 'Project: 已完成', '发票审核', '用户的原始结果']) {
    assert.ok(en.includes(word),word);
  }
  assert.doesNotMatch(en,/个文件|轮对话|所属项目|向秘书追问|查看成果|条追加指令/);
  task.changed_files_count = 1;
  assert.match(html(),/1 file changed/);
  ctx.ApliotI18n.setLocale('zh-CN');
  assert.match(html(),/改动 1 个文件/);
  assert.match(html(),/12 轮/);
  ctx.ApliotI18n.setLocale('en');
  task.line = 'personal';
  assert.match(html(),/Project: Personal/);
  assert.equal(task.title,'发票审核');
});

test('task filters retain stable identifiers when the interface language changes', () => {
  const ctx = workspace('en');
  delete ctx.document;
  vm.runInContext(source('bot.js'), ctx);
  const filters = () => {
    const {primaryOpts, subCandidates} = ctx._buildBotFilterMenuOptions({
      todo: 1, tracking: 1, todo_decision: 1, tracking_running: 1,
    });
    return [...primaryOpts, ...subCandidates];
  };
  const en = filters();
  assert.ok(en.some(x=>x.label==='All tasks'));
  ctx.ApliotI18n.setLocale('zh-CN');
  const zh = filters();
  assert.ok(zh.some(x=>x.label==='全部任务'));
  const ids = list=>list.map(x=>[x.tab,x.sub,x.count]);
  assert.deepEqual(ids(en),ids(zh));
});
